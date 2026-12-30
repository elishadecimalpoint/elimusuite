"""Sign-in names: every new account uses a complete email address as its username."""
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

LABEL = 'Username (email address)'


def clean_email_username(value):
    """Return the address in lower case, or raise if it is not a complete email address."""
    value = (value or '').strip().lower()
    try:
        validate_email(value)
        if '.' not in value.rsplit('@', 1)[-1]:
            raise ValidationError('')
    except ValidationError:
        raise ValidationError('Enter a complete email address, for example mary@school.ac.ke.')
    return value


def stored_username(typed):
    """Let an email username be typed in any case at sign-in. Older non-email usernames are untouched."""
    typed = typed or ''
    if '@' not in typed:
        return typed
    users = get_user_model().objects
    if users.filter(username=typed).exists():
        return typed
    matches = list(users.filter(username__iexact=typed.strip()).values_list('username', flat=True)[:2])
    return matches[0] if len(matches) == 1 else typed
