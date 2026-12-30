from django.utils.html import format_html
from django.utils.safestring import mark_safe

from school.access_control import permission_required
from school.simple_page import badge, link, page
from . import approvals


def _table(g):
    rows = []
    for i in g['items']:
        amount = f'KES {i["amount"]:,.0f}' if i['amount'] != '' else ''
        rows.append([i['what'], i['who'], amount, i['waiting'], badge(i['note'], 'warn') if i['note'] else '', link(i['url'], 'Review')])
    return {'title': f'{g["title"]} ({len(g["items"])})', 'headers': ['What', 'Who', 'Amount', 'Waiting', '', ''], 'rows': rows, 'empty': 'Nothing waiting.'}


@permission_required('approvals.view')
def approvals_inbox(request):
    groups, follow = approvals.gather(request)
    total = sum(len(g['items']) for g in groups)
    actionable = sum(1 for g in groups for i in g['items'] if not i['note'] or 'limit' not in i['note'])
    kpis = [('Waiting for you', actionable, '#b45309' if actionable else '#15803d')] + [(g['title'], len(g['items'])) for g in groups if g['items']][:5]
    tables = [_table(g) for g in groups if g['items']] + [_table(f) for f in follow if f['items']]
    intro = format_html('Everything that needs a decision, in one place. Open an item to approve or reject it there: the usual rules apply (approval limits, and nobody approves their own request). {}',
                        '' if groups else 'Your role has no approvals.')
    return page(request, kicker='Work', title='Approvals inbox', intro=intro, kpis=kpis, tables=tables or [{'title': 'All clear', 'headers': ['Nothing needs your decision right now.'], 'rows': []}])
