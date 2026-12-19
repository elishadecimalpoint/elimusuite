"""Sidebar link tag: renders a link only if the URL exists and the user has access."""
from django import template
from django.urls import NoReverseMatch, reverse
from django.utils.html import format_html

register = template.Library()


@register.simple_tag(takes_context=True)
def navlink(context, url_name, label, icon, allowed=True, match=''):
    if not allowed:
        return ''
    try:
        url = reverse(url_name)
    except NoReverseMatch:
        return ''
    request = context.get('request')
    current = getattr(getattr(request, 'resolver_match', None), 'url_name', '') or ''
    prefixes = [p for p in (match or url_name).split(',') if p]
    active = any(current == p or (p.endswith('*') and current.startswith(p[:-1])) for p in prefixes)
    return format_html('<a href="{}" class="{}"><svg class="es-ico"><use href="#i-{}"/></svg><span>{}</span></a>',
                       url, 'active' if active else '', icon, label)


@register.simple_tag(takes_context=True)
def navgroup_open(context, match):
    request = context.get('request')
    current = getattr(getattr(request, 'resolver_match', None), 'url_name', '') or ''
    return 'open' if any(current == p or (p.endswith('*') and current.startswith(p[:-1])) for p in match.split(',') if p) else ''


@register.filter
def get_item(mapping, key):
    try:
        return mapping.get(key)
    except AttributeError:
        return None


@register.filter
def initials(value, n=2):
    words = [w for w in str(value or '').replace('-', ' ').split() if w[:1].isalnum()]
    return ''.join(w[0] for w in words[:int(n)]).upper() or '?'


@register.filter
def display_name(user, fallback=''):
    """Full name, else username, else fallback — safe when the user is missing (e.g. automatic M-Pesa receipts)."""
    if not user:
        return fallback
    return (user.get_full_name() if hasattr(user, 'get_full_name') else '') or getattr(user, 'username', '') or fallback


def wa_number(phone):
    """Kenyan phone → WhatsApp international digits (0712… → 254712…)."""
    d = ''.join(ch for ch in str(phone or '') if ch.isdigit())
    if d.startswith('0') and len(d) == 10:
        d = '254' + d[1:]
    elif len(d) == 9 and d[0] in '17':
        d = '254' + d
    return d


@register.simple_tag(takes_context=True)
def rc_whatsapp(context, card, phone=None):
    """wa.me link sharing a published report card (secure PDF link by verification code)."""
    from urllib.parse import quote
    from django.urls import reverse
    request = context.get('request')
    if not card or card.status != 'PUBLISHED' or not request:
        return ''
    url = request.build_absolute_uri(reverse('report_card_public_pdf', args=[card.verification_code]))
    school = getattr(card, 'school', None)
    text = (f"{school.name + ': ' if school else ''}{card.student.full_name}'s {card.term.name} report card — {url}  "
            f"(verify: {request.build_absolute_uri(reverse('report_card_verify', args=[card.verification_code]))})")
    if phone is None:
        g = card.student.guardians.exclude(phone='').first()
        phone = g.phone if g else ''
    num = wa_number(phone)
    return f"https://wa.me/{num}?text={quote(text)}" if num else f"https://wa.me/?text={quote(text)}"


@register.simple_tag(takes_context=True)
def nav_sections(context):
    """The staff navigation sections this user may see (see school/navigation.py)."""
    from school.navigation import build_sections
    request = context.get('request')
    current = getattr(getattr(request, 'resolver_match', None), 'url_name', '') or ''
    return build_sections(context['user'], context.get('user_permissions') or {}, current)
