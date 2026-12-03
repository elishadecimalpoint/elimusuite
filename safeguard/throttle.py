"""Slows down password guessing: after 8 wrong passwords for one username from one address, sign-in is refused
for 15 minutes. Shared by the website sign-in and the mobile app."""
from django.core.cache import cache

LIMIT = 8
WINDOW = 15 * 60


def client_ip(request):
    return (request.META.get('HTTP_X_FORWARDED_FOR') or request.META.get('REMOTE_ADDR') or '').split(',')[0].strip()


def _key(request, username):
    return f'login-fail:{(username or "").strip().lower()[:150]}:{client_ip(request)}'


def locked(request, username):
    return cache.get(_key(request, username), 0) >= LIMIT


def failed(request, username):
    key = _key(request, username)
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, WINDOW)


def reset(request, username):
    cache.delete(_key(request, username))


MESSAGE = 'Too many wrong passwords. For your security, wait 15 minutes and try again.'
