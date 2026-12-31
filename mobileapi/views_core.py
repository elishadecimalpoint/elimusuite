"""Sign-in, profile, notices and the bridge into the full web system."""
import time

from django.contrib.auth import authenticate, login as session_login
from django.core import signing
from django.db.models import Q
from django.http import HttpResponseRedirect
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme

from school.access_control import PERMISSIONS, ROLE_SPECS
from school.navigation import build_sections
from school.models import Announcement, Guardian, Student, StaffMember
from school.usernames import stored_username
from .auth import api, body, issue_token, schools_for, ApiError, token_from

CHALLENGE_SALT = 'elimusuite.api.2fa'
APP_MIN_VERSION = 1


def _token_reply(user, device):
    return {'token': issue_token(user, device), 'user': {'id': user.pk, 'username': user.username, 'name': user.get_full_name() or user.username}}


@api(methods=('POST',), auth=False, school=False)
def login(request):
    data = body(request)
    username = str(data.get('username', '')).strip()[:150]
    password = str(data.get('password', ''))
    device = str(data.get('device', ''))[:120]
    if not username or not password:
        raise ApiError('Enter your username and password.')
    from safeguard import throttle
    if throttle.locked(request, username):
        raise ApiError(throttle.MESSAGE, 429)
    user = authenticate(request, username=stored_username(username), password=password)
    if user is None or not user.is_active:
        throttle.failed(request, username)
        raise ApiError('Wrong username or password.', 401)
    throttle.reset(request, username)
    if not schools_for(user) and not user.is_superuser:
        raise ApiError('Your account is not linked to an active school. Contact your school administrator.', 403)
    from safeguard import twofactor
    required, phone = twofactor.needs_code(user)
    if required:
        twofactor.send_code(user, phone)
        challenge = signing.dumps({'u': user.pk, 'd': device, 't': int(time.time())}, salt=CHALLENGE_SALT)
        return {'two_factor': True, 'challenge': challenge, 'phone_hint': twofactor.hint(phone), 'minutes': twofactor.CODE_MINUTES}
    return _token_reply(user, device)


@api(methods=('POST',), auth=False, school=False)
def verify(request):
    data = body(request)
    try:
        info = signing.loads(str(data.get('challenge', '')), salt=CHALLENGE_SALT, max_age=600)
    except signing.BadSignature:
        raise ApiError('This sign-in has expired. Sign in again.', 401)
    from django.contrib.auth import get_user_model
    from safeguard import twofactor
    user = get_user_model().objects.filter(pk=info.get('u'), is_active=True).first()
    if not user:
        raise ApiError('Sign in again.', 401)
    if data.get('resend'):
        phone = twofactor.staff_phone(user)
        if phone:
            sent, msg = twofactor.send_code(user, phone)
            if not sent:
                raise ApiError(msg, 429, code='slow_down')
        return {'sent': True}
    ok, msg = twofactor.check(user, str(data.get('code', '')))
    if not ok:
        raise ApiError(msg, 400)
    return _token_reply(user, info.get('d', ''))


@api(methods=('POST',), school=False, fresh=False)
def reverify(request):
    """Step 1 of a periodic re-check: send a code to the user's phone."""
    from safeguard import twofactor
    phone = twofactor.phone_for(request.user)
    if not phone:
        raise ApiError('No phone is recorded for your account. Ask the school administrator to add one.', 400)
    sent, msg = twofactor.send_code(request.user, phone)
    if not sent:
        raise ApiError(msg, 429, code='slow_down')
    return {'sent': True, 'phone_hint': twofactor.hint(phone), 'minutes': twofactor.CODE_MINUTES}


@api(methods=('POST',), school=False, fresh=False)
def reverify_confirm(request):
    from safeguard import twofactor
    ok, msg = twofactor.check(request.user, str(body(request).get('code', '')))
    if not ok:
        raise ApiError(msg, 400)
    request.api_token.verified_at = timezone.now()
    request.api_token.save(update_fields=['verified_at'])
    return {'ok': True}


@api(methods=('POST',), school=False, fresh=False)
def logout(request):
    request.api_token.revoked = True
    request.api_token.save(update_fields=['revoked'])
    return {'ok': True}


def _features(request):
    p = lambda code: request.user.is_superuser or code in request.school_permissions  # noqa: E731
    kind = request.app_kind
    return {
        'teaching': p('attendance.manage') or p('exams.marks'),
        'attendance': p('attendance.manage'),
        'marks': p('exams.marks'),
        'timetable': p('timetable.view') or kind in ('parent', 'learner'),
        'gate': p('gate.manage'),
        'library': p('library.manage'),
        'dashboard': p('dashboard.view') and kind == 'staff',
        'learners': p('students.view'),
        'finance': p('finance.view'),
        'record_payment': p('finance.manage'),
        'family': kind in ('parent', 'learner'),
        'notices': True,
    }


def _security(request):
    from safeguard import twofactor
    on = twofactor.sms_configured() and bool(twofactor.phone_for(request.user))
    interval = twofactor.interval_for(request.user, app=True) if on else None
    return {'sms_codes': on and interval is not None, 'recheck': twofactor.describe(interval) if on else 'not needed',
            'transaction_codes': bool(twofactor.stepup_phone(request.user, request.current_school))}


@api()
def me(request):
    u, s = request.user, request.current_school
    roles = []
    if request.school_membership is not None:
        roles = [r.name for r in request.school_membership.roles.all()]
    elif request.app_kind == 'parent':
        roles = ['Parent / guardian']
    elif request.app_kind == 'learner':
        roles = ['Learner']
    elif u.is_superuser:
        roles = ['Platform owner']
    staff = StaffMember.objects.filter(user=u).first()
    return {
        'user': {'id': u.pk, 'username': u.username, 'name': u.get_full_name() or (staff.full_name if staff else u.username), 'email': u.email},
        'kind': request.app_kind, 'roles': roles,
        'school': {'id': s.pk, 'name': s.name, 'code': getattr(s, 'code', '') or '', 'motto': getattr(s, 'motto', '') or ''},
        'schools': [{'id': x.pk, 'name': x.name} for x, _, _ in schools_for(u)],
        'features': _features(request),
        'permissions': sorted(request.school_permissions) if not u.is_superuser else ['*'],
        'support': {'whatsapp': '+254728907096', 'phone': '+254728907096'},
        'min_app_version': APP_MIN_VERSION,
        'security': _security(request),
        'server_time': timezone.now().isoformat(),
    }


@api(methods=('POST',))
def select_school(request):
    data = body(request)
    sid = data.get('school_id')
    if not any(str(s.pk) == str(sid) for s, _, _ in schools_for(request.user)):
        raise ApiError('You are not a member of that school.', 403)
    request.api_token.school_id = int(sid)
    request.api_token.save(update_fields=['school_id'])
    return {'ok': True}


@api()
def notices(request):
    items = []
    g = Guardian.objects.filter(user=request.user).first()
    if g:
        from parentcomms.models import NoticeRecipient
        for r in NoticeRecipient.objects.filter(guardian=g, notice__by_portal=True).select_related('notice', 'student').order_by('-created_at')[:60]:
            items.append({'id': f'n{r.pk}', 'title': r.notice.title, 'body': r.body, 'date': r.created_at.isoformat(),
                          'learner': r.student.first_name if r.student else '', 'unread': r.read_at is None})
        NoticeRecipient.objects.filter(guardian=g, read_at__isnull=True).update(read_at=timezone.now())
    from parentcomms.models import NoticeTag
    for t in NoticeTag.objects.filter(user=request.user).select_related('notice').order_by('-created_at')[:40]:
        n = t.notice
        items.append({'id': f't{t.pk}', 'title': n.title, 'body': n.info_text or '', 'date': t.created_at.isoformat(),
                      'venue': n.venue or '', 'unread': t.acknowledged_at is None})
    audience = ['ALL'] + (['PARENTS'] if request.app_kind == 'parent' else ['STUDENTS'] if request.app_kind == 'learner' else ['STAFF'])
    now = timezone.now()
    for a in Announcement.objects.filter(audience__in=audience, publish_from__lte=now).filter(Q(publish_until__isnull=True) | Q(publish_until__gte=now)).order_by('-publish_from')[:30]:
        items.append({'id': f'a{a.pk}', 'title': a.title, 'body': a.message, 'date': a.publish_from.isoformat(), 'unread': False})
    items.sort(key=lambda x: x['date'], reverse=True)
    return {'items': items[:100]}


@api()
def menu(request):
    """The website's staff menu (same sections, same permission rules), for the app's drop-down lists."""
    if request.app_kind != 'staff':
        return {'sections': []}
    flags = {f'can_{code.replace(".", "_")}': request.user.is_superuser or code in request.school_permissions for code, _ in PERMISSIONS}
    return {'sections': [{'key': s['key'], 'title': s['title'],
                          'entries': [{k: e[k] for k in ('heading', 'label', 'url') if k in e} for e in s['entries']]}
                         for s in build_sections(request.user, flags, '')]}


@api(school=False)
def web_session(request):
    """Opens the full web system inside the app without a second sign-in: the bearer token becomes a browser session."""
    nxt = request.GET.get('next') or '/'
    if not url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()) or not nxt.startswith('/'):
        nxt = '/'
    session_login(request, request.user, backend='django.contrib.auth.backends.ModelBackend')
    if request.api_token.school_id:
        request.session['active_school_id'] = request.api_token.school_id
    wanted = request.headers.get('X-School-Id')
    if wanted and wanted.isdigit() and any(str(s.pk) == wanted for s, _, _ in schools_for(request.user)):
        request.session['active_school_id'] = int(wanted)
    return HttpResponseRedirect(nxt)
