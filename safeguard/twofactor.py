"""SMS codes for sign-in (multi-factor authentication) and for financial transactions.

Rules per school (School → Sign-in security), defaults:
  * Principal: a code at every sign-in, and again for every financial transaction.
  * Bursar: a code at most every 84 hours on a device (about twice a week).
  * Everyone else (staff, parents): a code once every 30 days on a device.

Codes are only required when an SMS gateway (Africa's Talking) is configured and the person has a phone on record —
otherwise nobody could receive the code and users would be locked out."""
import hashlib
import hmac
import os
import secrets
import time
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.utils import timezone

from school.models import Guardian, SchoolMembership, StaffMember, Student
from .models import TwoFactorPolicy, LoginCode

CODE_MINUTES = 5
MAX_ATTEMPTS = 5
TRUST_COOKIE = 'es_td'
TRUST_SALT = 'elimusuite.2fa.trust'
TRUST_COOKIE_DAYS = 45
OWNER_APP_SECONDS = 12 * 3600
SEND_GAP = 60          # seconds between two codes to one person
SEND_LIMIT = 8         # codes per person per hour


def sms_configured():
    return bool(os.environ.get('AT_USERNAME', '').strip() and os.environ.get('AT_API_KEY', '').strip())


def phone_for(user):
    """Where codes go: the login's own sign-in phone, else the linked staff record, else the linked parent record."""
    from .models import SignInPhone
    own = SignInPhone.objects.filter(user=user).values_list('phone', flat=True).first()
    if own and own.strip():
        return own.strip()
    if getattr(user, 'is_superuser', False):
        # The platform owner usually has no staff record; their phone comes from the environment.
        return os.environ.get('OWNER_SIGNIN_PHONE', '').strip()
    sm = StaffMember.all_objects.filter(user=user).exclude(phone='').order_by('-active', 'id').first()
    if sm:
        return (sm.phone or '').strip()
    g = Guardian.all_objects.filter(user=user).exclude(phone='').first()
    return (g.phone or '').strip() if g else ''


staff_phone = phone_for  # older name


def _role_rule(pol, codes, app):
    """Seconds between codes for someone with these role codes under this policy (0 = every time), or None."""
    if not pol.enabled:
        return None
    if codes & set(pol.always_roles or []):
        return pol.app_session_hours * 3600 if app else 0
    if codes & set(pol.frequent_roles or []):
        return pol.frequent_hours * 3600
    return pol.others_days * 86400 if pol.others_days else None


def interval_for(user, app=False):
    """Strictest interval across the user's schools: 0 = a code every sign-in; None = no code needed."""
    if not user:
        return None
    if user.is_superuser:
        # The platform owner controls every school: a code at every website sign-in, and every 12 hours in the app.
        return OWNER_APP_SECONDS if app else 0
    rules = []
    memberships = list(SchoolMembership.objects.filter(user=user, is_active=True, school__status='ACTIVE').select_related('school').prefetch_related('roles'))
    for m in memberships:
        r = _role_rule(TwoFactorPolicy.for_school(m.school), {x.code for x in m.roles.all()}, app)
        if r is not None:
            rules.append(r)
    if not memberships:  # parents and learners
        from school.models import SchoolProfile
        ids = set(Guardian.all_objects.filter(user=user).values_list('school_id', flat=True)) | set(Student.all_objects.filter(user=user).values_list('school_id', flat=True))
        for s in SchoolProfile.objects.filter(pk__in=ids, status='ACTIVE'):
            r = _role_rule(TwoFactorPolicy.for_school(s), set(), app)
            if r is not None:
                rules.append(r)
    return min(rules) if rules else None


def needs_code(user, request=None):
    """(True, phone) when this sign-in must be confirmed by SMS, else (False, '')."""
    if not sms_configured():
        return False, ''
    interval = interval_for(user)
    if interval is None:
        return False, ''
    phone = phone_for(user)
    if not phone:
        return False, ''
    if request is not None and is_trusted(request, user, interval):
        return False, ''
    return True, phone


def stepup_phone(user, school):
    """Phone to confirm a financial transaction with, when this user's role in this school requires it; else ''."""
    if not sms_configured() or not school or not user.is_authenticated or user.is_superuser:
        return ''
    pol = TwoFactorPolicy.for_school(school)
    if not pol.enabled or not pol.stepup_roles:
        return ''
    m = SchoolMembership.objects.filter(user=user, school=school, is_active=True).prefetch_related('roles').first()
    if not m or not ({r.code for r in m.roles.all()} & set(pol.stepup_roles)):
        return ''
    return phone_for(user)


def _digest(code):
    return hmac.new(settings.SECRET_KEY.encode(), code.encode(), hashlib.sha256).hexdigest()


def hint(phone):
    d = ''.join(ch for ch in phone if ch.isdigit())
    return f'•••• {d[-3:]}' if len(d) >= 3 else '••••'


def can_send(user):
    """(ok, message): limits how many codes one person can be sent, so nobody can run up the SMS bill or flood a phone."""
    from . import throttle
    recent = timezone.now() - timedelta(seconds=SEND_GAP)
    if LoginCode.objects.filter(user=user, used=False, expires_at__gt=timezone.now(), created_at__gt=recent).exists():
        return False, 'A code was sent less than a minute ago. Use that code, or wait a minute before asking for another.'
    if throttle.count(f'sms-hour:{user.pk}') >= SEND_LIMIT:
        return False, 'Too many codes sent. Try again in an hour.'
    return True, ''


def note_sent(user):
    from . import throttle
    throttle.hit(f'sms-hour:{user.pk}', 3600)


def issue(user, phone, purpose='sign-in'):
    from school.portal_services import send_sms
    from school.tenant import set_current_school_id, reset_current_school_id
    LoginCode.objects.filter(user=user, used=False).update(used=True)
    note_sent(user)
    code = f'{secrets.randbelow(1_000_000):06d}'
    LoginCode.objects.create(user=user, code_hash=_digest(code), expires_at=timezone.now() + timedelta(minutes=CODE_MINUTES), phone_hint=hint(phone))
    school_id = SchoolMembership.objects.filter(user=user, is_active=True, school__status='ACTIVE').values_list('school_id', flat=True).first()
    if school_id is None:
        school_id = Guardian.all_objects.filter(user=user).values_list('school_id', flat=True).first()
    token = set_current_school_id(school_id or -1)
    try:
        what = 'confirm this payment' if purpose == 'transaction' else 'sign in'
        send_sms(recipient=phone, message=f'ElimuSuite code to {what}: {code}. It expires in {CODE_MINUTES} minutes. Never share this code with anyone.')
    finally:
        reset_current_school_id(token)
    return code


def send_code(user, phone, purpose='sign-in'):
    """Send a new code unless this person was sent one too recently. (sent, message).

    When a send is held back, the code sent shortly before stays valid, so a normal sign-in still works."""
    ok, msg = can_send(user)
    if ok:
        issue(user, phone, purpose=purpose)
    return ok, msg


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
    return signing.dumps({'u': user.pk, 'f': _fingerprint(user), 't': int(time.time())}, salt=TRUST_SALT)


def is_trusted(request, user, interval=None):
    """A device remembered after a code; valid while younger than the user's interval (never for 'every sign-in' roles)."""
    if interval is None:
        interval = interval_for(user)
    if not interval:
        return False
    raw = request.COOKIES.get(TRUST_COOKIE)
    if not raw:
        return False
    try:
        data = signing.loads(raw, salt=TRUST_SALT, max_age=TRUST_COOKIE_DAYS * 86400)
    except signing.BadSignature:
        return False
    return data.get('u') == user.pk and data.get('f') == _fingerprint(user) and time.time() - data.get('t', 0) < interval


def describe(interval):
    if interval is None:
        return 'not needed'
    if interval == 0:
        return 'every sign-in'
    if interval < 86400 * 2:
        return f'every {interval // 3600} hours'
    return f'every {round(interval / 86400)} days'
