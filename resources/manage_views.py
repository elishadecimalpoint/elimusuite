"""Managing the library: platform owner (superuser) runs the shared library; schools manage their own uploads."""
import os
from datetime import timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from academics.forms import StyledModelForm, ALLOWED_UPLOADS
from school.models import SchoolProfile
from .access import access_summary, can_manage_school_resources, is_library_admin
from .models import (Collection, ResourceFile, MembershipPlan, Membership, MembershipPayment, SchoolLicence, LibrarySettings,
                     DownloadLog, TYPE_CHOICES, LEVELS)
from .views import _ctx

User = get_user_model()
MAX_FILE_MB = 500
RESOURCE_UPLOADS = ALLOWED_UPLOADS | {'.zip', '.rtf', '.odp', '.ods'}


def _require_manager(request):
    if not request.user.is_authenticated:
        raise PermissionDenied
    if not (is_library_admin(request.user) or can_manage_school_resources(request)):
        raise PermissionDenied


def _require_admin(request):
    if not is_library_admin(request.user):
        raise PermissionDenied


def _managed(request):
    if is_library_admin(request.user):
        return Collection.objects.all()
    return Collection.objects.filter(school=request.current_school)


class CollectionForm(StyledModelForm):
    class Meta:
        model = Collection
        fields = ['title', 'rtype', 'level', 'year', 'term', 'subject', 'summary', 'description', 'access', 'featured', 'published', 'shared']
        widgets = {'description': forms.Textarea(attrs={'rows': 4})}

    def __init__(self, *a, admin=False, **kw):
        super().__init__(*a, **kw)
        if not admin:
            for f in ('access', 'featured'):
                self.fields.pop(f)


class MultiFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultiFileField(forms.FileField):
    widget = MultiFileInput

    def clean(self, data, initial=None):
        single = super().clean
        if isinstance(data, (list, tuple)):
            return [single(d, initial) for d in data if d]
        return [single(data, initial)] if data else []


class AddFilesForm(forms.Form):
    files = MultiFileField(required=False, label='Upload files', help_text=f'Select one or many. PDF, Word, Excel, PowerPoint, images or ZIP, up to {MAX_FILE_MB} MB each.')
    subject = forms.CharField(max_length=80, required=False, help_text='Applies to the files uploaded now (optional).')
    kind = forms.ChoiceField(choices=ResourceFile.KIND, initial='NOTES')
    link_title = forms.CharField(max_length=200, required=False, label='…or add a link: title')
    link_url = forms.URLField(required=False, label='Link URL')

    def clean_files(self):
        files = self.cleaned_data.get('files') or []
        for f in files:
            if os.path.splitext(f.name)[1].lower() not in RESOURCE_UPLOADS:
                raise forms.ValidationError(f'{f.name}: file type not allowed.')
            if f.size > MAX_FILE_MB * 1024 * 1024:
                raise forms.ValidationError(f'{f.name}: larger than {MAX_FILE_MB} MB.')
        return files

    def clean(self):
        d = super().clean()
        if bool(d.get('link_title')) != bool(d.get('link_url')):
            raise forms.ValidationError('Give both a title and a URL for a link.')
        return d


def _nice_title(name):
    base = os.path.splitext(os.path.basename(name))[0]
    return base.replace('_', ' ').replace('-', ' ').strip()[:200] or 'File'


def manage_home(request):
    _require_manager(request)
    qs = _managed(request).annotate(nfiles=Count('files'), downloads=Sum('files__download_count'))
    scope = request.GET.get('scope', '')
    if scope == 'platform':
        qs = qs.filter(school__isnull=True)
    elif scope == 'schools':
        qs = qs.filter(school__isnull=False)
    for key in ('rtype', 'level'):
        if request.GET.get(key):
            qs = qs.filter(**{key: request.GET[key]})
    q = (request.GET.get('q') or '').strip()
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(subject__icontains=q))
    page = Paginator(qs.order_by('-updated_at'), 40).get_page(request.GET.get('page'))
    stats = None
    if is_library_admin(request.user):
        now = timezone.now()
        stats = {
            'collections': Collection.objects.filter(school__isnull=True).count(),
            'files': ResourceFile.objects.filter(collection__school__isnull=True).count(),
            'members': Membership.objects.filter(starts_at__lte=now, expires_at__gt=now).values('user').distinct().count(),
            'revenue_30': Membership.objects.filter(created_at__gte=now - timedelta(days=30), source='MPESA').aggregate(t=Sum('amount'))['t'] or 0,
            'downloads_30': DownloadLog.objects.filter(at__gte=now - timedelta(days=30)).count(),
            'licences': SchoolLicence.objects.filter(expires_on__gte=timezone.localdate()).count(),
        }
    return render(request, 'resources/manage_home.html', _ctx(request, page=page, stats=stats, scope=scope, q=q, type_choices=TYPE_CHOICES,
                                                               levels=LEVELS, is_admin=is_library_admin(request.user)))


def collection_edit(request, pk=None):
    _require_manager(request)
    admin = is_library_admin(request.user)
    obj = get_object_or_404(_managed(request), pk=pk) if pk else None
    form = CollectionForm(request.POST or None, instance=obj, admin=admin, prefix='c')
    files_form = AddFilesForm(request.POST or None, request.FILES or None, prefix='f')
    if request.method == 'POST' and request.POST.get('action') == 'delete_file' and obj:
        f = get_object_or_404(ResourceFile, pk=request.POST.get('file'), collection=obj)
        if f.file:
            f.file.delete(save=False)
        f.delete()
        messages.success(request, 'File removed.')
        return redirect('resource_manage_edit', pk=obj.pk)
    if request.method == 'POST' and request.POST.get('action') == 'delete_collection' and obj:
        for f in obj.files.all():
            if f.file:
                f.file.delete(save=False)
        obj.delete()
        messages.success(request, 'Collection deleted.')
        return redirect('resource_manage')
    if request.method == 'POST' and form.is_valid() and files_form.is_valid():
        c = form.save(commit=False)
        if not obj:
            c.created_by = request.user
            if not admin or request.POST.get('scope') == 'school':
                c.school = request.current_school
            if not admin:
                c.access = 'FREE'  # school collections are visible to that school only, no membership needed
        c.save()
        start = c.files.count()
        added = 0
        for i, up in enumerate(files_form.cleaned_data['files']):
            ResourceFile.objects.create(collection=c, title=_nice_title(up.name), subject=files_form.cleaned_data['subject'],
                                        kind=files_form.cleaned_data['kind'], file=up, size=up.size, order=start + i)
            added += 1
        if files_form.cleaned_data.get('link_url'):
            ResourceFile.objects.create(collection=c, title=files_form.cleaned_data['link_title'], subject=files_form.cleaned_data['subject'],
                                        kind=files_form.cleaned_data['kind'], external_url=files_form.cleaned_data['link_url'], order=start + added)
            added += 1
        # inline edits of existing file titles / subjects
        for f in c.files.all():
            t = request.POST.get(f'title_{f.pk}')
            if t is not None:
                f.title = t.strip()[:200] or f.title
                f.subject = (request.POST.get(f'subject_{f.pk}') or '').strip()[:80]
                f.kind = request.POST.get(f'kind_{f.pk}') or f.kind
                f.free_preview = bool(request.POST.get(f'free_{f.pk}'))
                f.save(update_fields=['title', 'subject', 'kind', 'free_preview', 'updated_at'])
        messages.success(request, f'Saved “{c.title}”' + (f' with {added} new file(s).' if added else '.'))
        return redirect('resource_manage_edit', pk=c.pk)
    return render(request, 'resources/manage_edit.html', _ctx(request, form=form, files_form=files_form, obj=obj, is_admin=admin,
                                                               kinds=ResourceFile.KIND, files=obj.files.all() if obj else []))


# ------------------------------------------------------------------ platform admin: members, licences, plans, settings
class GrantForm(forms.Form):
    username = forms.CharField(label='Username or email')
    plan = forms.ModelChoiceField(queryset=MembershipPlan.objects.all())
    phone = forms.CharField(max_length=15, required=False)
    receipt = forms.CharField(label='M-Pesa code (if paid)', max_length=20, required=False)
    notes = forms.CharField(max_length=200, required=False)


class LicenceForm(StyledModelForm):
    class Meta:
        model = SchoolLicence
        fields = ['school', 'starts_on', 'expires_on', 'amount', 'notes']
        widgets = {'starts_on': forms.DateInput(attrs={'type': 'date'}), 'expires_on': forms.DateInput(attrs={'type': 'date'})}


class PlanForm(StyledModelForm):
    class Meta:
        model = MembershipPlan
        fields = ['name', 'days', 'price', 'active', 'highlight', 'order']


class SettingsForm(StyledModelForm):
    consumer_key = forms.CharField(required=False, widget=forms.PasswordInput(render_value=False), help_text='Leave blank to keep the saved value.')
    consumer_secret = forms.CharField(required=False, widget=forms.PasswordInput(render_value=False))
    passkey = forms.CharField(required=False, widget=forms.PasswordInput(render_value=False))

    class Meta:
        model = LibrarySettings
        fields = ['library_name', 'tagline', 'free_membership', 'free_for_school_staff', 'whatsapp', 'support_email', 'environment', 'shortcode', 'shortcode_type', 'store_number', 'mpesa_active']

    def save(self, commit=True):
        obj = super().save(commit=False)
        for f in ('consumer_key', 'consumer_secret', 'passkey'):
            obj.set_secret(f, self.cleaned_data.get(f))
        if commit:
            obj.save()
        return obj


def members(request):
    _require_admin(request)
    tab = request.GET.get('tab', 'members')
    grant = GrantForm(request.POST or None, prefix='g')
    lic = LicenceForm(request.POST or None, prefix='l', initial={'expires_on': timezone.localdate() + timedelta(days=365)})
    lic.fields['school'].queryset = SchoolProfile.objects.filter(status='ACTIVE').order_by('name')
    plan_form = PlanForm(request.POST or None, prefix='p')
    cfg = LibrarySettings.load()
    settings_form = SettingsForm(request.POST or None, instance=cfg, prefix='s')
    action = request.POST.get('action')
    if request.method == 'POST':
        if action == 'grant' and grant.is_valid():
            ident = grant.cleaned_data['username'].strip()
            user = User.objects.filter(Q(username__iexact=ident) | Q(email__iexact=ident)).first()
            if not user:
                messages.error(request, f'No user “{ident}”. Ask them to create an account on the join page first.')
            else:
                m = Membership.grant(user, grant.cleaned_data['plan'], phone=grant.cleaned_data['phone'], receipt=grant.cleaned_data['receipt'].upper(),
                                     source='MANUAL', recorded_by=request.user, notes=grant.cleaned_data['notes'])
                messages.success(request, f'{user.username} now has access until {timezone.localtime(m.expires_at):%d %b %Y %H:%M}.')
            return redirect('resource_members')
        if action == 'revoke':
            m = get_object_or_404(Membership, pk=request.POST.get('membership'))
            m.expires_at = timezone.now()
            m.save(update_fields=['expires_at', 'updated_at'])
            messages.success(request, 'Membership ended.')
            return redirect('resource_members')
        if action == 'licence' and lic.is_valid():
            lic.save()
            messages.success(request, 'School licence saved. Everyone in that school now has member access.')
            return redirect(f'{request.path}?tab=licences')
        if action == 'plan':
            plan = MembershipPlan.objects.filter(pk=request.POST.get('plan_id')).first()
            pf = PlanForm(request.POST, prefix='p', instance=plan)
            if pf.is_valid():
                pf.save()
                messages.success(request, 'Plan saved.')
            else:
                messages.error(request, 'Check the plan details.')
            return redirect(f'{request.path}?tab=plans')
        if action == 'settings' and settings_form.is_valid():
            settings_form.save()
            messages.success(request, 'Library settings saved.')
            return redirect(f'{request.path}?tab=settings')
    now = timezone.now()
    q = (request.GET.get('q') or '').strip()
    ms = Membership.objects.select_related('user', 'plan').order_by('-created_at')
    if q:
        ms = ms.filter(Q(user__username__icontains=q) | Q(user__email__icontains=q) | Q(phone__icontains=q) | Q(mpesa_receipt__icontains=q))
    from django.conf import settings as dj
    from django.urls import reverse
    base = getattr(dj, 'PUBLIC_BASE_URL', '') or request.build_absolute_uri('/')[:-1]
    return render(request, 'resources/members.html', _ctx(
        request, tab=tab, grant=grant, lic=lic, plan_form=plan_form, settings_form=settings_form,
        memberships=Paginator(ms, 50).get_page(request.GET.get('page')), now=now,
        payments=MembershipPayment.objects.select_related('user', 'plan')[:50], licences=SchoolLicence.objects.select_related('school'),
        all_plans=MembershipPlan.objects.all(), callback_url=base.rstrip('/') + reverse('resource_mpesa_callback', args=[cfg.callback_token]),
        top_files=ResourceFile.objects.order_by('-download_count').select_related('collection')[:15]))
