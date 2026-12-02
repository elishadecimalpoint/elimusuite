from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()


@register.filter
def money(value):
    """1234.5 -> 1,234.50 ; negatives in brackets (accounting style)."""
    try:
        v = Decimal(str(value or 0)).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError):
        return value
    s = f'{abs(v):,.2f}'
    return f'({s})' if v < 0 else s


@register.filter
def sub(a, b):
    try:
        return Decimal(str(a or 0)) - Decimal(str(b or 0))
    except (InvalidOperation, ValueError):
        return ''


@register.filter
def kind(value):
    """'money' for Decimal, 'date' for dates, 'num' for other numbers, else ''."""
    import datetime
    if isinstance(value, Decimal):
        return 'money'
    if isinstance(value, (datetime.date, datetime.datetime)):
        return 'date'
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return 'num'
    return ''
