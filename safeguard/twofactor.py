"""Two-step sign-in: after the password, principals, bursars and administrators confirm a 6-digit code sent by SMS.

Only enforced when an SMS gateway (Africa's Talking) is configured and the user has a phone number on their staff
record — otherwise nobody could receive the code and users would be locked out."""
import hashlib
import hmac
import os
import secrets
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.utils import timezone

from school.models import SchoolMembership, StaffMember
from .models import TwoFactorPolicy, LoginCode

CODE_MINUTES = 5
MAX_ATTEMPTS = 5
TRUST_COOKIE = 'es_td'
TRUST_SALT = 'elimusuite.2fa.trust'


def sms_configured():
    return bool(os.environ.get('AT_USERNAME', '').strip() and os.environ.get('AT_API_KEY', '').strip())


def staff_phone(user):
    from .models import SignInPhone
    own = SignInPhone.objects.filter(user=user).values_list('phone', flat=True).first()
    if own and own.strip():
        return own.strip()
    sm = StaffMember.all_objects.filter(user=user).exclude(phone='').order_by('-active', 'id').first()
    return (sm.phone or '').strip() if sm else ''


def required_policy(user):
    """The strictest policy that applies to the user (or None)."""
    if not user or user.is_superuser:
        return None
    best = None
    for m in SchoolMembership.objects.filter(user=user, is_active=True, school__status='ACTIVE').select_related('school').prefetch_related('roles'):
        pol = TwoFactorPolicy.for_school(m.school)
        if pol.enabled and {r.code for r in m.roles.all()} & set(pol.role_codes or []):
            if best is None or pol.trust_days < best.trust_days:
                best = pol
    return best


def needs_code(user, request=None):
    """(policy, phone) when this sign-in must be confirmed by SMS, else (None, '')."""
    if not sms_configured():
        return None, ''
    pol = required_policy(user)
    if not pol:
        return None, ''
    phone = staff_phone(user)
    if not phone:
        return None, ''
    if request is not None and is_trusted(request, user):
        return None, ''
    return pol, phone


def _digest(code):
    return hmac.new(settings.SECRET_KEY.encode(), code.encode(), hashlib.sha256).hexdigest()


def hint(phone):
    d = ''.join(ch for ch in phone if ch.isdigit())
    return f'•••• {d[-3:]}' if len(d) >= 3 else '••••'


def issue(user, phone):
    from school.portal_services import send_sms
    from school.tenant import set_current_school_id, reset_current_school_id
    LoginCode.objects.filter(user=user, used=False).update(used=True)
    code = f'{secrets.randbelow(1_000_000):06d}'
    LoginCode.objects.create(user=user, code_hash=_digest(code), expires_at=timezone.now() + timedelta(minutes=CODE_MINUTES), phone_hint=hint(phone))
    school_id = SchoolMembership.objects.filter(user=user, is_active=True, school__status='ACTIVE').values_list('school_id', flat=True).first()
    token = set_current_school_id(school_id or -1)
    try:
        send_sms(recipient=phone, message=f'ElimuSuite sign-in code: {code}. It expires in {CODE_MINUTES} minutes. Never share this code with anyone.')
    finally:
        reset_current_school_id(token)
    return code


def check(user, code):
    """Returns (ok, message)."""
    code = ''.join(ch for ch in (code or '') if ch.isdigit())
    lc = LoginCode.objects.filter(user=user, used=False).first()
    if not lc or lc.expires_at < timezone.now():
        return False, 'The code has expired. Send a new code.'
    if lc.attempts >= MAX_ATTEMPTS:
        lc.used = True
        lc.save(update_fields=['used', 'updated_at'])
        return False, 'Too many wrong attempts. Sign in again to get a new code.'
    lc.attempts += 1
    if len(code) == 6 and hmac.compare_digest(lc.code_hash, _digest(code)):
        lc.used = True
        lc.save(update_fields=['attempts', 'used', 'updated_at'])
        return True, ''
    lc.save(update_fields=['attempts', 'updated_at'])
    left = MAX_ATTEMPTS - lc.attempts
    return False, f'That code is not correct. {left} attempt(s) left.' if left else 'Too many wrong attempts. Sign in again to get a new code.'


def _fingerprint(user):
    return hashlib.sha256((user.password or '').encode()).hexdigest()[:16]


def trust_value(user):
    return signing.dumps({'u': user.pk, 'f': _fingerprint(user)}, salt=TRUST_SALT)


def is_trusted(request, user):
    raw = request.COOKIES.get(TRUST_COOKIE)
    if not raw:
        return False
    pol = required_policy(user)
    days = pol.trust_days if pol else 30
    try:
        data = signing.loads(raw, salt=TRUST_SALT, max_age=days * 86400)
    except signing.BadSignature:
        return False
    return data.get('u') == user.pk and data.get('f') == _fingerprint(user)
