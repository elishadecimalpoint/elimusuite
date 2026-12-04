"""One consistent page layout for the operations modules (boarding, welfare, stores, bursaries, groups, payroll extras).

Views pass plain data; the template renders the header, tabs, KPI tiles, a table and an optional side form."""
from django import forms
from django.shortcuts import render
from django.urls import reverse, NoReverseMatch
from django.utils.html import conditional_escape, escapejs, format_html
from django.utils.safestring import mark_safe


def style(form):
    for f in form.fields.values():
        w = f.widget
        if isinstance(w, forms.CheckboxInput):
            w.attrs['class'] = 'form-check-input'
        elif isinstance(w, (forms.Select, forms.SelectMultiple)):
            w.attrs['class'] = 'form-select'
        else:
            w.attrs.setdefault('class', 'form-control')
        if isinstance(w, forms.Textarea):
            w.attrs.setdefault('rows', 3)
    return form


class DateInput(forms.DateInput):
    input_type = 'date'


class DateTimeInput(forms.DateTimeInput):
    input_type = 'datetime-local'

    def __init__(self, *a, **kw):
        kw.setdefault('format', '%Y-%m-%dT%H:%M')
        super().__init__(*a, **kw)


def badge(text, tone='muted'):
    colours = {'ok': '#15803d', 'warn': '#b45309', 'bad': '#dc2626', 'info': '#2563eb', 'muted': '#6b7280'}
    c = colours.get(tone, tone)
    return format_html('<span class="es-badge" style="background:{}1a;color:{};border:1px solid {}40;padding:1px 8px;border-radius:999px;font-size:12px;font-weight:650;white-space:nowrap">{}</span>', c, c, c, text)


def link(url, text, cls=''):
    return format_html('<a href="{}" class="{}">{}</a>', url, cls, text)


def button(url, text, cls='btn btn-soft btn-sm'):
    return format_html('<a href="{}" class="{}">{}</a>', url, cls, text)


def post_button(url, text, csrf, cls='btn btn-soft btn-sm', confirm='', fields=None):
    hidden = ''.join(format_html('<input type="hidden" name="{}" value="{}">', k, v) for k, v in (fields or {}).items())
    onsubmit = format_html(' onsubmit="return confirm(\'{}\')"', escapejs(confirm)) if confirm else ''
    return format_html('<form method="post" action="{}" class="d-inline"{}><input type="hidden" name="csrfmiddlewaretoken" value="{}">{}<button class="{}">{}</button></form>',
                       url, onsubmit, csrf, mark_safe(hidden) if hidden else '', cls, text)


def money(v):
    try:
        return f'{float(v or 0):,.2f}'
    except (TypeError, ValueError):
        return '—'


def tabs(items, active):
    out = []
    for name, label in items:
        try:
            url = reverse(name) if isinstance(name, str) and '/' not in name else name
        except NoReverseMatch:
            continue
        out.append({'url': url, 'label': label, 'on': name == active})
    return out


def page(request, *, kicker, title, intro='', nav=None, active='', kpis=None, table=None, tables=None, form=None, form_title='',
         form_submit='Save', form_action='', form_note='', side_html='', actions=None, extra_html='', after_html='', topbar=None, multipart=False,
         form_hidden=None):
    """table = {'headers': [...], 'rows': [[...]], 'numeric': {i,...}, 'empty': '...', 'title': ''}"""
    # Text slots are escaped unless the caller passes a SafeString (format_html / mark_safe), so learner or staff
    # names typed into the system can never run as code in someone else's browser.
    intro, form_note = conditional_escape(intro), conditional_escape(form_note)
    tables = tables or ([table] if table else [])
    for t in tables:
        t.setdefault('numeric', set())
        t['rows_ctx'] = [[{'v': c, 'n': i in t['numeric']} for i, c in enumerate(r)] for r in t.get('rows', [])]
        t['head_ctx'] = [{'v': h, 'n': i in t['numeric']} for i, h in enumerate(t.get('headers', []))]
    return render(request, 'school/simple_page.html', {
        'sp_kicker': kicker, 'sp_title': title, 'sp_intro': intro, 'sp_tabs': tabs(nav or [], active), 'sp_kpis': kpis or [],
        'sp_tables': tables, 'sp_form': form, 'sp_form_title': form_title, 'sp_form_submit': form_submit, 'sp_form_action': form_action,
        'sp_form_note': form_note, 'sp_side': side_html, 'sp_actions': actions or [], 'sp_extra': extra_html, 'sp_after': after_html,
        'sp_topbar': topbar or kicker, 'sp_multipart': multipart, 'sp_hidden': form_hidden or {},
    })
