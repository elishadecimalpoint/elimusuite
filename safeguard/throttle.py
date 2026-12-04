"""Rate limits shared by the website, the mobile app and account recovery.

Counters live in the database (RateCounter), so all server processes share them and they survive restarts.

Sign-in: after 10 wrong passwords for one username (from anywhere), or 50 from one address, sign-in is refused for
15 minutes. The per-username limit cannot be dodged by changing address; the per-address limit stops one machine
spraying many usernames."""
import os
from datetime import timedelta

from django.db import transaction
from django.db.models import F
from django.utils import timezone

USER_LIMIT = 8
IP_LIMIT = 50
WINDOW = 15 * 60
LIMIT = USER_LIMIT  # older name

MESSAGE = 'Too many wrong passwords. For your security, wait 15 minutes and try again.'


def client_ip(request):
    """The caller's address as seen by our own proxy.

    X-Forwarded-For is a list the client can pre-fill, so only the entries added by our proxies can be trusted: with
    TRUSTED_PROXY_HOPS=1 (default — Render, or nginx in front of gunicorn) that is the last entry. Set it to 0 when
    gunicorn faces the internet directly."""
    try:
        hops = max(0, int(os.environ.get('TRUSTED_PROXY_HOPS', '1')))
    except ValueError:
        hops = 1
    forwarded = [p.strip() for p in request.META.get('HTTP_X_FORWARDED_FOR', '').split(',') if p.strip()]
    if hops and forwarded:
        return forwarded[-hops] if len(forwarded) >= hops else forwarded[0]
    return (request.META.get('REMOTE_ADDR') or '').strip()


# ------------------------------------------------------------------ generic counters
def _model():
    from .models import RateCounter
    return RateCounter


def count(key):
    row = _model().objects.filter(key=key[:200], expires_at__gt=timezone.now()).values_list('count', flat=True).first()
    return row or 0


def hit(key, window=WINDOW):
    """Add one to the counter (starting a fresh window if the old one ran out) and return the new total."""
    RateCounter = _model()
    key = key[:200]
    now = timezone.now()
    with transaction.atomic():
        row, created = RateCounter.objects.select_for_update().get_or_create(key=key, defaults={'count': 1, 'expires_at': now + timedelta(seconds=window)})
        if created:
            return 1
        if row.expires_at <= now:
            row.count, row.expires_at = 1, now + timedelta(seconds=window)
            row.save(update_fields=['count', 'expires_at'])
            return 1
        RateCounter.objects.filter(pk=row.pk).update(count=F('count') + 1)
        return row.count + 1


def clear(key):
    _model().objects.filter(key=key[:200]).delete()


def prune():
    """Delete expired counters (called by the nightly jobs)."""
    return _model().objects.filter(expires_at__lte=timezone.now()).delete()[0]


# ------------------------------------------------------------------ sign-in
def _user_key(username):
    return f'login-user:{(username or "").strip().lower()[:150]}'


def _ip_key(request):
    return f'login-ip:{client_ip(request)}'


def locked(request, username):
    return count(_user_key(username)) >= USER_LIMIT or count(_ip_key(request)) >= IP_LIMIT


def failed(request, username):
    hit(_user_key(username))
    hit(_ip_key(request))


def reset(request, username):
    clear(_user_key(username))
