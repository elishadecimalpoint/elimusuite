from decimal import Decimal, InvalidOperation

from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from school.access_control import permission_required
from school.simple_page import page
from . import forecast
from .charts import chart


@permission_required('finance.view')
def cashflow_forecast(request):
    try:
        months = int(request.GET.get('months') or 6)
    except ValueError:
        months = 6
    try:
        opening = Decimal((request.GET.get('opening') or '0').replace(',', ''))
    except InvalidOperation:
        opening = Decimal('0')
    f = forecast.build(timezone.localdate(), months, opening)
    rows = f['rows']
    k = lambda v: f'{v:,.0f}'
    tone = lambda v: '#15803d' if v >= 0 else '#dc2626'
    form = format_html('<form method="get" class="d-flex flex-wrap gap-2 align-items-end mb-3"><div><label class="form-label small fw-semibold">Months ahead</label>'
                       '<select class="form-select" name="months">{}</select></div><div><label class="form-label small fw-semibold">Cash and bank balance today (KES, optional)</label>'
                       '<input class="form-control" name="opening" value="{}" inputmode="decimal" placeholder="0"></div><button class="btn btn-soft">Update</button></form>',
                       mark_safe(''.join(format_html('<option value="{}" {}>{} months</option>', n, 'selected' if n == len(rows) else '', n) for n in (3, 6, 9, 12))), (request.GET.get('opening') or ''))
    notes = []
    if f['fallback']:
        notes.append('The school has under three months of payment history, so there is no collection pattern yet. Half of today\'s outstanding balances is spread over the next three months. Treat the income figures as a rough guide.')
    else:
        notes.append(f'Income follows the same months last year, adjusted by {f["growth"]:.2f} (the last three months compared with the same three a year earlier).')
    if f['capped']:
        notes.append('The pattern would have collected more than is still owed plus last year\'s billing, so income was scaled down to that limit.')
    if not f['run']:
        notes.append('No payroll run found, so payroll is shown as zero.')
    else:
        notes.append(f'Payroll uses the latest run ({f["run"].label}): gross pay plus the employer\'s NSSF and housing levy, repeated every month.')
    notes.append('Other spending is the monthly average of recorded expenses over the last six months. Large one-off costs (new buildings, buses) are not predicted.')
    warn = format_html('<div class="alert alert-warning" style="border-radius:14px"><b>This is an estimate, not a promise.</b> It is built from past collections and today\'s balances. Real income depends on when parents pay, so check it against your cashbook.</div>')
    labels = [r['label'] for r in rows]
    g = chart(labels, [('Expected fee income', [float(r['income']) for r in rows], '#0f766e'), ('Payroll and spending', [float(r['out']) for r in rows], '#f59e0b')],
              line=('Running cash', [float(r['cash']) for r in rows], '#1d4ed8'), fmt='{:,.0f}', height=300)
    table = {'headers': ['Month', 'Fee income (expected)', 'Pessimistic', 'Optimistic', 'Payroll', 'Other spending', 'Net', 'Running cash'], 'numeric': {1, 2, 3, 4, 5, 6, 7},
             'rows': [[r['label'], k(r['income']), k(r['low']), k(r['high']), k(r['payroll']), k(r['other']), format_html('<b style="color:{}">{}</b>', tone(r['net']), k(r['net'])),
                       format_html('<b style="color:{}">{}</b>', tone(r['cash']), k(r['cash']))] for r in rows]}
    kpis = [('Owed by parents now (KES)', k(f['owed']), '#b45309'), (f'Expected income, {len(rows)} months', k(f['total_income']), '#0f766e'), ('Payroll per month', k(f['payroll'])), ('Other spending per month', k(f['other'])),
            ('Net over the period', k(f['total_income'] - f['total_out']), tone(f['total_income'] - f['total_out']))]
    method = format_html('<div class="es-card es-card-body"><b>How this estimate is made</b><ul class="mb-0 mt-2">{}</ul></div>', mark_safe(''.join(format_html('<li>{}</li>', n) for n in notes)))
    return page(request, kicker='Accounts', title='Cash-flow forecast', intro='Month-by-month fee income against payroll and other spending, estimated from your balances and past collections.', kpis=kpis,
                extra_html=warn + form, after_html=g, table=table, side_html=method)
