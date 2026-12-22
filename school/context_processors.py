"""Tenant-aware school identity and permission flags for shared templates."""
from .access_control import PERMISSIONS


def school_identity(request):
    user = getattr(request, 'user', None)
    school = getattr(request, 'current_school', None)
    fallback = {"name": "ElimuSuite", "school_type": "", "currency": "KES"}
    if school:
        identity = {"name": school.name, "school_type": school.school_type, "currency": school.currency}
    else:
        identity = fallback
    permissions = set(getattr(request, 'school_permissions', set()))
    if user and user.is_authenticated and user.is_superuser:
        permissions = {code for code, _label in PERMISSIONS}
    flags = {f'can_{code.replace(".", "_")}': code in permissions for code, _label in PERMISSIONS}
    trial = None
    if school and getattr(school, 'on_trial', False) and user and user.is_authenticated and not getattr(request, 'portal_user', False):
        trial = {'days_left': school.trial_days_left, 'ends': school.trial_ends_on}
    from django.conf import settings as dj
    wa = ''.join(ch for ch in getattr(dj, 'SUPPORT_WHATSAPP', '') if ch.isdigit())
    support = {'whatsapp': getattr(dj, 'SUPPORT_WHATSAPP', ''), 'phone': getattr(dj, 'SUPPORT_PHONE', ''),
               'wa_link': f'https://wa.me/{wa}' if wa else '', 'tel_link': 'tel:' + getattr(dj, 'SUPPORT_PHONE', '').replace(' ', '')}
    return {"school_identity": identity, "user_permissions": flags, "school_trial": trial, "support": support, "asset_version": getattr(dj, 'ASSET_VERSION', 'v6')}
