"""Bearer-token authentication and the per-request school/permission context for the mobile API."""
import hashlib
import json
import secrets
from datetime import timedelta
from functools import wraps

from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from school.access_control import permissions_for_membership, request_has_permission
from school.models import SchoolProfile, SchoolMembership, Student, Guardian
from school.tenant import set_current_school_id, reset_current_school_id
from .models import ApiToken, ApiReplay

TOKEN_DAYS = 60


class ApiError(Exception):
    def __init__(self, message, status=400, **extra):
        super().__init__(message)
        self.status, self.extra = status, extra


def hash_key(key):
    return hashlib.sha256(key.encode()).hexdigest()


def issue_token(user, device=''):
    key = 'es_' + secrets.token_urlsafe(32)
    now = timezone.now()
    ApiToken.objects.create(user=user, key_hash=hash_key(key), prefix=key[:10], device=(device or '')[:120],
                            expires_at=now + timedelta(days=TOKEN_DAYS), verified_at=now)
    return key


def reverify_due(tok):
    """True when this device must confirm a fresh SMS code before continuing (per the school's sign-in rules)."""
    from django.core.cache import cache
    from safeguard import twofactor
    if not twofactor.sms_configured():
        return False
    key = f'mfa-app:{tok.user_id}'
    cached = cache.get(key)
    if cached is None:
        interval = twofactor.interval_for(tok.user, app=True)
        phone = twofactor.phone_for(tok.user) if interval is not None else ''
        cached = interval if (interval is not None and phone) else -1
        cache.set(key, cached, 120)
    if cached < 0:
        return False
    since = tok.verified_at or tok.created_at
    return (timezone.now() - since).total_seconds() > cached


def token_from(request):
    head = request.headers.get('Authorization', '')
    if not head.startswith('Bearer '):
        return None
    key = head[7:].strip()
    if not key.startswith('es_') or len(key) > 120:
        return None
    tok = ApiToken.objects.select_related('user').filter(key_hash=hash_key(key), revoked=False).first()
    if not tok or tok.expires_at < timezone.now() or not tok.user.is_active:
        return None
    now = timezone.now()
    if not tok.last_used_at or (now - tok.last_used_at) > timedelta(minutes=10):
        tok.last_used_at = now
        tok.expires_at = now + timedelta(days=TOKEN_DAYS)  # sliding expiry while the app is in use
        tok.save(update_fields=['last_used_at', 'expires_at'])
    return tok


def schools_for(user):
    """[(school, membership or None, kind)] the user may open: staff memberships, else linked parent/learner records."""
    if user.is_superuser:
        return [(s, None, 'staff') for s in SchoolProfile.objects.filter(status='ACTIVE').order_by('name')]
    ms = list(SchoolMembership.objects.filter(user=user, is_active=True, school__status='ACTIVE').select_related('school').prefetch_related('roles').order_by('school__name'))
    if ms:
        return [(m.school, m, 'staff') for m in ms]
    if SchoolMembership.objects.filter(user=user).exists():
        return []  # disabled membership revokes access
    out = []
    sid = Student.all_objects.filter(user=user).values_list('school_id', flat=True).first()
    gid = Guardian.all_objects.filter(user=user).values_list('school_id', flat=True).first()
    for pk, kind in ((gid, 'parent'), (sid, 'learner')):
        if pk and not any(s.pk == pk for s, _, _ in out):
            s = SchoolProfile.objects.filter(pk=pk, status='ACTIVE').first()
            if s:
                out.append((s, None, kind))
    return out


def body(request):
    if not request.body:
        return {}
    try:
        data = json.loads(request.body)
    except ValueError:
        raise ApiError('The request body is not valid JSON.')
    if not isinstance(data, (dict, list)):
        raise ApiError('The request body must be a JSON object.')
    return data


def api(perm=None, methods=('GET',), auth=True, school=True, fresh=True):
    """Wraps a view: JSON errors, bearer auth, school + tenant context, permission check."""
    def deco(fn):
        @csrf_exempt
        @wraps(fn)
        def view(request, *args, **kwargs):
            if request.method not in methods:
                return JsonResponse({'error': 'Method not allowed.'}, status=405)
            token = None
            try:
                if auth:
                    tok = token_from(request)
                    if not tok:
                        return JsonResponse({'error': 'Please sign in again.', 'code': 'auth'}, status=401)
                    request.user, request.api_token = tok.user, tok
                    if fresh and reverify_due(tok):
                        return JsonResponse({'error': 'For your security, confirm it is you with the code we send by SMS.', 'code': 'reverify'}, status=401)
                    if school:
                        _bind_school(request, tok)
                        token = set_current_school_id(request.current_school.pk)
                        if perm and not request_has_permission(request, perm):
                            return JsonResponse({'error': 'You do not have permission for this.', 'code': 'forbidden'}, status=403)
                resp = fn(request, *args, **kwargs)
                return resp if hasattr(resp, 'status_code') else JsonResponse(resp, safe=False)
            except ApiError as e:
                return JsonResponse({'error': str(e), **e.extra}, status=e.status)
            except ValidationError as e:
                return JsonResponse({'error': ' '.join(e.messages)}, status=400)
            finally:
                if token is not None:
                    reset_current_school_id(token)
        return view
    return deco


def _bind_school(request, tok):
    options = schools_for(request.user)
    if not options:
        raise ApiError('Your account is not linked to an active school.', 403, code='no_school')
    wanted = request.headers.get('X-School-Id') or tok.school_id
    pick = next(((s, m, k) for s, m, k in options if str(s.pk) == str(wanted)), None) or options[0]
    s, m, kind = pick
    request.current_school, request.school_membership, request.app_kind = s, m, kind
    request.portal_user = kind in ('parent', 'learner')
    if request.user.is_superuser:
        request.school_permissions = {'*'}
    elif m is not None:
        request.school_permissions = permissions_for_membership(m)
    else:
        request.school_permissions = {'portal.view'}


def replay(request, client_id, compute):
    """Run compute() once per client_id; return the stored answer on retries."""
    cid = str(client_id or '').strip()[:64]
    if not cid:
        return compute()
    old = ApiReplay.objects.filter(user=request.user, school_id=request.current_school.pk, client_id=cid).first()
    if old:
        return old.response
    out = compute()
    ApiReplay.objects.get_or_create(user=request.user, school_id=request.current_school.pk, client_id=cid, defaults={'response': out})
    return out


def page_args(request, default=30):
    try:
        page = max(1, int(request.GET.get('page', 1)))
        size = min(100, max(1, int(request.GET.get('size', default))))
    except ValueError:
        page, size = 1, default
    return page, size
