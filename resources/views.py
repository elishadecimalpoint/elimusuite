"""Public resource library, membership sign-up / renewal, M-Pesa callback and account recovery."""
import hmac
import json
from collections import OrderedDict, defaultdict

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, F, Q
from django.http import FileResponse, Http404, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from fintech.mpesa import MpesaError, normalise_phone
from school.usernames import clean_email_username, LABEL as USERNAME_LABEL
from .access import access_summary, visible_collections, can_download, can_manage_school_resources
from .models import (Collection, ResourceFile, MembershipPlan, Membership, MembershipPayment, LibrarySettings, DownloadLog,
                     TYPES, TYPE_INFO, TYPE_CHOICES, LEVEL_GROUPS, LEVEL_LABEL, LEVELS, TERMS)
from .payments import stk_push_membership, handle_callback

User = get_user_model()
NAV_TYPES = ['EXAM', 'NOTES', 'GUIDE', 'LESSON_PLAN', 'SCHEME', 'TOPICAL', 'MOCK', 'PAST_PAPER']
LEVEL_ORDER = {code: i for i, (code, _) in enumerate(LEVELS)}


def _ctx(request, **extra):
    """Shared layout context: settings, access state and the type → level navigation menu."""
    cfg = LibrarySettings.load()
    acc = access_summary(request)
    qs = visible_collections(request)
    pairs = qs.values('rtype', 'level').annotate(n=Count('id'))
    by_type = defaultdict(list)
    for p in pairs:
        by_type[p['rtype']].append(p['level'])
    nav = []
    for code in NAV_TYPES:
        levels = sorted(set(by_type.get(code, [])), key=lambda l: LEVEL_ORDER.get(l, 99))
        nav.append({'code': code, 'name': TYPE_INFO[code]['name'], 'levels': [(l, LEVEL_LABEL[l]) for l in levels]})
    more = [TYPE_INFO[c] for c, *_ in TYPES if c not in NAV_TYPES and by_type.get(c)]
    ctx = {'lib': cfg, 'acc': acc, 'nav_types': nav, 'nav_more': more, 'plans': MembershipPlan.objects.filter(active=True),
           'can_manage': acc['admin'] or can_manage_school_resources(request), 'in_school': bool(getattr(request, 'current_school', None))}
    ctx.update(extra)
    return ctx


# ------------------------------------------------------------------ home
def home(request):
    qs = visible_collections(request)
    latest_year = qs.order_by('-year').values_list('year', flat=True).first() or timezone.localdate().year
    current = qs.filter(year__gte=latest_year - 1)
    find = []
    for code, name, short, blurb in TYPES:
        items = list(current.filter(rtype=code).values('level').annotate(n=Count('id')))
        if not items:
            continue
        items.sort(key=lambda r: LEVEL_ORDER.get(r['level'], 99))
        find.append({'code': code, 'name': name, 'blurb': blurb, 'year': latest_year,
                     'levels': [{'code': r['level'], 'label': LEVEL_LABEL[r['level']], 'n': r['n']} for r in items]})
    directory = []
    for gcode, glabel, lvls in LEVEL_GROUPS:
        codes = [c for c, _ in lvls]
        group_qs = qs.filter(level__in=codes)
        if not group_qs.exists():
            continue
        levels = []
        for code, label in lvls:
            cols = list(group_qs.filter(level=code, year__gte=latest_year - 1).order_by('rtype', '-year', 'title')[:14])
            if cols:
                levels.append({'code': code, 'label': label, 'collections': cols})
        archives = OrderedDict()
        for c in group_qs.filter(year__lt=latest_year - 1).order_by('-year', 'title')[:80]:
            archives.setdefault(c.year, []).append(c)
        directory.append({'code': gcode, 'label': glabel, 'levels': levels, 'archives': list(archives.items()), 'total': group_qs.count()})
    popular = list(qs.filter(featured=True).order_by('-updated_at')[:8])
    if len(popular) < 4:
        popular += [c for c in qs.order_by('-view_count')[:8] if c not in popular][:8 - len(popular)]
    return render(request, 'resources/home.html', _ctx(
        request, find=find, directory=directory, popular=popular, recent=qs.order_by('-updated_at')[:10],
        latest_year=latest_year, total=qs.count(), file_total=ResourceFile.objects.filter(collection__in=qs).count(),
        school_collections=qs.filter(school__isnull=False).order_by('-updated_at')[:6] if access_summary(request)['schools'] else []))


# ------------------------------------------------------------------ browse & search
def browse(request, rtype=None, level=None):
    qs = visible_collections(request).annotate(nfiles=Count('files'))
    rtype = rtype or request.GET.get('type') or ''
    level = level or request.GET.get('level') or ''
    q = (request.GET.get('q') or '').strip()
    year, term, subject = request.GET.get('year') or '', request.GET.get('term') or '', (request.GET.get('subject') or '').strip()
    if rtype:
        if rtype not in TYPE_INFO:
            raise Http404
        qs = qs.filter(rtype=rtype)
    if level:
        if level not in LEVEL_LABEL:
            raise Http404
        qs = qs.filter(level=level)
    if year.isdigit():
        qs = qs.filter(year=int(year))
    if term.isdigit():
        qs = qs.filter(term=int(term))
    if subject:
        qs = qs.filter(Q(subject__icontains=subject) | Q(files__subject__icontains=subject)).distinct()
    file_hits = []
    if q:
        words = q.split()
        cond = Q()
        for w in words:
            cond &= (Q(title__icontains=w) | Q(summary__icontains=w) | Q(subject__icontains=w) | Q(description__icontains=w) | Q(files__title__icontains=w))
        qs = qs.filter(cond).distinct()
    years = visible_collections(request).values_list('year', flat=True).distinct().order_by('-year')
    page = Paginator(qs.order_by('-year', 'rtype', 'level', 'title'), 30).get_page(request.GET.get('page'))
    heading = ' '.join(x for x in [LEVEL_LABEL.get(level, ''), TYPE_INFO[rtype]['name'] if rtype else 'resources'] if x)
    if q:
        heading = f'Results for “{q}”'
    return render(request, 'resources/browse.html', _ctx(
        request, page=page, rtype=rtype, level=level, q=q, year=year, term=term, subject=subject, heading=heading[:1].upper() + heading[1:],
        type_choices=TYPE_CHOICES, level_groups=LEVEL_GROUPS, years=list(years), terms=TERMS, type_info=TYPE_INFO.get(rtype)))


def collection(request, slug):
    c = get_object_or_404(visible_collections(request), slug=slug)
    Collection.objects.filter(pk=c.pk).update(view_count=F('view_count') + 1)
    acc = access_summary(request)
    files = list(c.files.all())
    for f in files:
        f.allowed = can_download(request, f)
    groups = OrderedDict()
    for f in files:
        groups.setdefault(f.subject or 'Files', []).append(f)
    related = visible_collections(request).filter(level=c.level).exclude(pk=c.pk).order_by('-year', 'rtype')[:8]
    same_type = visible_collections(request).filter(rtype=c.rtype).exclude(pk=c.pk).order_by('-year', 'level')[:8]
    locked = c.access == 'MEMBERS' and not c.school_id and not acc['member']
    return render(request, 'resources/collection.html', _ctx(request, c=c, groups=groups, nfiles=len(files), related=related,
                                                              same_type=same_type, locked=locked))


def download(request, pk):
    f = get_object_or_404(ResourceFile.objects.select_related('collection'), pk=pk)
    if not visible_collections(request).filter(pk=f.collection_id).exists():
        raise Http404
    if not can_download(request, f):
        messages.info(request, 'This file is for members. Choose a plan or log in to download it.')
        return redirect(f"{reverse('resource_join')}?next={f.collection.get_absolute_url()}")
    ResourceFile.objects.filter(pk=f.pk).update(download_count=F('download_count') + 1)
    DownloadLog.objects.create(file=f, user=request.user if request.user.is_authenticated else None, ip=request.META.get('REMOTE_ADDR'))
    if f.external_url and not f.file:
        return HttpResponseRedirect(f.external_url)
    if not f.file:
        raise Http404
    try:
        handle = f.file.open('rb')
    except FileNotFoundError:
        raise Http404
    import os
    resp = FileResponse(handle, as_attachment=True, filename=f'{f.title[:80]}{os.path.splitext(f.file.name)[1]}')
    resp['Cache-Control'] = 'private, no-store'
    resp['X-Content-Type-Options'] = 'nosniff'
    return resp


# ------------------------------------------------------------------ membership
class JoinForm(forms.Form):
    plan = forms.ModelChoiceField(queryset=MembershipPlan.objects.filter(active=True), widget=forms.RadioSelect, empty_label=None)
    phone = forms.CharField(label='M-Pesa phone number', max_length=15, widget=forms.TextInput(attrs={'placeholder': '0712 345 678', 'inputmode': 'tel'}))
    full_name = forms.CharField(max_length=120, required=False)
    username = forms.CharField(max_length=150, required=False, label=USERNAME_LABEL, widget=forms.EmailInput)
    email = forms.EmailField(required=False)
    password = forms.CharField(widget=forms.PasswordInput, required=False)

    def __init__(self, *a, user=None, **kw):
        self.user = user
        super().__init__(*a, **kw)
        if user and user.is_authenticated:
            for f in ('full_name', 'username', 'email', 'password'):
                del self.fields[f]
        else:
            for f in ('full_name', 'username', 'password'):
                self.fields[f].required = True

    def clean_phone(self):
        try:
            return normalise_phone(self.cleaned_data['phone'])
        except MpesaError as exc:
            raise forms.ValidationError(str(exc))

    def clean_username(self):
        u = (self.cleaned_data.get('username') or '').strip()
        u = clean_email_username(u) if u else ''
        if u and User.objects.filter(Q(username__iexact=u) | Q(email__iexact=u)).exists():
            raise forms.ValidationError('That username is taken. If it is yours, log in first and then renew.')
        return u

    def clean_password(self):
        p = self.cleaned_data.get('password')
        if p:
            try:
                validate_password(p)
            except ValidationError as exc:
                raise forms.ValidationError(list(exc.messages))
        return p


class FreeJoinForm(forms.Form):
    full_name = forms.CharField(max_length=120)
    username = forms.CharField(max_length=150, label=USERNAME_LABEL, widget=forms.EmailInput)
    phone = forms.CharField(label='Phone number (optional)', max_length=15, required=False, widget=forms.TextInput(attrs={'inputmode': 'tel'}))
    email = forms.EmailField(required=False)
    password = forms.CharField(widget=forms.PasswordInput)

    def clean_username(self):
        u = clean_email_username(self.cleaned_data['username'])
        if User.objects.filter(Q(username__iexact=u) | Q(email__iexact=u)).exists():
            raise forms.ValidationError('That username is taken. If it is yours, log in instead.')
        return u

    def clean_password(self):
        p = self.cleaned_data['password']
        try:
            validate_password(p)
        except ValidationError as exc:
            raise forms.ValidationError(list(exc.messages))
        return p


def join(request):
    cfg = LibrarySettings.load()
    if cfg.free_membership:
        nxt = request.GET.get('next') or reverse('resource_home')
        if not nxt.startswith('/'):
            nxt = reverse('resource_home')
        if request.user.is_authenticated:
            messages.success(request, 'Your account already has free access to every resource.')
            return redirect(nxt)
        form = FreeJoinForm(request.POST or None)
        if request.method == 'POST' and form.is_valid():
            cd = form.cleaned_data
            first, _, last = cd['full_name'].partition(' ')
            user = User.objects.create_user(cd['username'], email=cd.get('email') or cd['username'], password=cd['password'], first_name=first[:30], last_name=last[:150])
            login(request, user, backend='django.contrib.auth.backends.ModelBackend')
            messages.success(request, 'Welcome! Your free account is ready: you can download every resource.')
            return redirect(nxt)
        return render(request, 'resources/join.html', _ctx(request, form=form, free=True, next=request.GET.get('next', '')))
    initial = {}
    plan_id = request.GET.get('plan')
    if plan_id:
        initial['plan'] = plan_id
    current = Membership.current_for(request.user)
    form = JoinForm(request.POST or None, user=request.user, initial=initial)
    if request.method == 'POST' and form.is_valid():
        user = request.user
        if not user.is_authenticated:
            first, _, last = form.cleaned_data['full_name'].partition(' ')
            user = User.objects.create_user(form.cleaned_data['username'], email=form.cleaned_data.get('email') or form.cleaned_data['username'],
                                            password=form.cleaned_data['password'], first_name=first[:30], last_name=last[:150])
            login(request, user, backend='django.contrib.auth.backends.ModelBackend')
        cfg = LibrarySettings.load()
        callback = request.build_absolute_uri(reverse('resource_mpesa_callback', args=[cfg.callback_token]))
        from django.conf import settings as dj
        if getattr(dj, 'PUBLIC_BASE_URL', ''):
            callback = dj.PUBLIC_BASE_URL.rstrip('/') + reverse('resource_mpesa_callback', args=[cfg.callback_token])
        try:
            pay = stk_push_membership(user, form.cleaned_data['plan'], form.cleaned_data['phone'], callback)
        except MpesaError as exc:
            messages.error(request, str(exc))
            return redirect('resource_account')
        request.session['resource_next'] = request.GET.get('next') or ''
        return redirect('resource_payment', pk=pay.pk)
    return render(request, 'resources/join.html', _ctx(request, form=form, current=current, next=request.GET.get('next', '')))


def payment(request, pk):
    if not request.user.is_authenticated:
        return redirect('login')
    pay = get_object_or_404(MembershipPayment, pk=pk, user=request.user)
    if request.GET.get('format') == 'json':
        return JsonResponse({'status': pay.status, 'message': pay.get_status_display(), 'desc': pay.result_desc,
                             'expires': pay.membership.expires_at.strftime('%d %b %Y %H:%M') if pay.membership else ''})
    return render(request, 'resources/payment.html', _ctx(request, pay=pay, next=request.session.get('resource_next') or reverse('resource_home')))


@csrf_exempt
@require_POST
def mpesa_callback(request, token):
    cfg = LibrarySettings.load()
    if not hmac.compare_digest(str(token), str(cfg.callback_token)):
        raise Http404
    try:
        payload = json.loads(request.body.decode() or '{}')
    except ValueError:
        return JsonResponse({'ResultCode': 1, 'ResultDesc': 'Bad JSON'})
    handle_callback(payload)
    return JsonResponse({'ResultCode': 0, 'ResultDesc': 'Accepted'})


def account(request):
    if not request.user.is_authenticated:
        return redirect(f"{reverse('login')}?next={reverse('resource_account')}")
    acc = access_summary(request)
    return render(request, 'resources/account.html', _ctx(
        request, history=Membership.objects.filter(user=request.user)[:20], payments=MembershipPayment.objects.filter(user=request.user)[:10],
        downloads=DownloadLog.objects.filter(user=request.user).select_related('file__collection').order_by('-at')[:10]))


class RecoverForm(forms.Form):
    phone = forms.CharField(label='Phone number you paid with', max_length=15)
    receipt = forms.CharField(label='M-Pesa code (e.g. TKL3ABC12X)', max_length=20)


class NewPasswordForm(forms.Form):
    password1 = forms.CharField(label='New password', widget=forms.PasswordInput)
    password2 = forms.CharField(label='Repeat new password', widget=forms.PasswordInput)

    def clean(self):
        d = super().clean()
        if d.get('password1') != d.get('password2'):
            raise forms.ValidationError('The passwords do not match.')
        if d.get('password1'):
            try:
                validate_password(d['password1'])
            except ValidationError as exc:
                raise forms.ValidationError(list(exc.messages))
        return d


def _recoverable(user):
    """Only plain Repository member accounts can be recovered with an M-Pesa code. Staff, parents, learners and the
    platform owner must reset through their school (or the owner's own email), never through a payment receipt."""
    from school.models import SchoolMembership, Guardian, Student
    if not user or not user.is_active or user.is_superuser or user.is_staff:
        return False
    if SchoolMembership.objects.filter(user=user).exists():
        return False
    if Guardian.all_objects.filter(user=user).exists() or Student.all_objects.filter(user=user).exists():
        return False
    return True


RECOVER_LIMIT = 5
RECOVER_WINDOW = 60 * 60


def recover(request):
    """Account recovery with the phone number and M-Pesa code of a membership payment."""
    from safeguard import throttle
    uid = request.session.get('resource_recover_uid')
    if uid and request.GET.get('restart'):
        request.session.pop('resource_recover_uid', None)
        uid = None
    if uid:
        user = get_object_or_404(User, pk=uid)
        if not _recoverable(user):
            request.session.pop('resource_recover_uid', None)
            raise Http404
        form = NewPasswordForm(request.POST or None)
        if request.method == 'POST' and form.is_valid():
            user.set_password(form.cleaned_data['password1'])
            user.save(update_fields=['password'])
            request.session.pop('resource_recover_uid', None)
            login(request, user, backend='django.contrib.auth.backends.ModelBackend')
            messages.success(request, f'Password changed. You are logged in as {user.username}.')
            return redirect('resource_account')
        return render(request, 'resources/recover.html', _ctx(request, form=form, found=user))
    form = RecoverForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            phone = normalise_phone(form.cleaned_data['phone'])
        except MpesaError:
            phone = ''
        # Limits kept on the server (per address and per phone), so clearing cookies does not give more tries.
        ip_key, phone_key = f'recover-ip:{throttle.client_ip(request)}', f'recover-phone:{phone}'
        if throttle.count(ip_key) >= RECOVER_LIMIT or (phone and throttle.count(phone_key) >= RECOVER_LIMIT):
            messages.error(request, 'Too many attempts. Wait an hour or contact support on WhatsApp.')
            return redirect('resource_recover')
        throttle.hit(ip_key, RECOVER_WINDOW)
        if phone:
            throttle.hit(phone_key, RECOVER_WINDOW)
        receipt = form.cleaned_data['receipt'].strip().upper()
        m = Membership.objects.filter(mpesa_receipt__iexact=receipt, phone=phone).select_related('user').first() if phone else None
        if m and not _recoverable(m.user):
            messages.error(request, 'This account cannot be recovered here. Staff, parent and learner accounts reset their password through the school.')
            return redirect('resource_recover')
        if m:
            request.session['resource_recover_uid'] = m.user_id
            messages.success(request, f'Found your account: {m.user.username}. Set a new password below.')
            return redirect('resource_recover')
        messages.error(request, 'No membership payment matches that phone number and M-Pesa code.')
    return render(request, 'resources/recover.html', _ctx(request, form=form))


def password_change(request):
    from django.contrib.auth import update_session_auth_hash
    from django.contrib.auth.forms import PasswordChangeForm
    if not request.user.is_authenticated:
        return redirect('login')
    form = PasswordChangeForm(request.user, request.POST or None)
    for f in form.fields.values():
        f.widget.attrs['class'] = 'form-control'
    if request.method == 'POST' and form.is_valid():
        update_session_auth_hash(request, form.save())
        messages.success(request, 'Password changed.')
        return redirect('resource_account')
    return render(request, 'resources/recover.html', _ctx(request, form=form, found=request.user, change=True))
