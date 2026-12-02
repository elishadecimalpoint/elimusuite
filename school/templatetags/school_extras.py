from django import template
register=template.Library()
@register.filter
def get_attr(obj,name):
    value=getattr(obj,name,'')
    if callable(value):
        try: value=value()
        except TypeError: return ''
    if isinstance(value,bool): return 'Yes' if value else 'No'
    if value is None: return '—'
    if hasattr(value,'strftime'): return value.strftime('%d %b %Y')
    return value
