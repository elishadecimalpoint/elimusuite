from django import template
from django.utils.html import format_html

from analytics.charts import grade_colors

register = template.Library()


@register.simple_tag
def gbadge(grade, order):
    if not grade:
        return ''
    col = grade_colors(list(order)).get(grade, '#64748b')
    return format_html('<span class="an-g" style="background:{}">{}</span>', col, grade)


@register.simple_tag
def dev(v):
    if v is None:
        return format_html('<span class="flat">–</span>')
    if v > 0:
        return format_html('<span class="up">▲ {}</span>', f'{v:.2f}')
    if v < 0:
        return format_html('<span class="down">▼ {}</span>', f'{abs(v):.2f}')
    return format_html('<span class="flat">0.00</span>')


@register.simple_tag
def poschange(v):
    if v is None:
        return format_html('<span class="flat">–</span>')
    if v > 0:
        return format_html('<span class="up">↑{}</span>', v)
    if v < 0:
        return format_html('<span class="down">↓{}</span>', abs(v))
    return format_html('<span class="flat">=</span>')


@register.filter
def mark_for(row, subject_id):
    m = row['marks'].get(subject_id)
    if m:
        return m
    sp = row.get('special', {}).get(subject_id)
    return {'special': sp} if sp else None


@register.filter
def getkey(d, k):
    try:
        return d.get(k)
    except AttributeError:
        return None


@register.filter
def heat(value, max_points):
    """Background colour for a mean-points cell: red (low) → green (high)."""
    try:
        r = float(value) / float(max_points)
    except (TypeError, ValueError, ZeroDivisionError):
        return ''
    r = max(0.0, min(1.0, r))
    hue = int(r * 120)
    return f'background:hsl({hue},70%,{88 - r * 8:.0f}%)'
