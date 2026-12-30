"""Cash-flow forecast: an ESTIMATE of fee income, payroll and other spending for the coming months.

How the estimate is made (also shown on the page):
* Fee income: what the school actually collected in the same calendar month a year ago, adjusted by how the last three months compare with the same three
  months a year earlier (kept between 0.7 and 1.3). Collections can never exceed what is still owed plus what was billed in the same months last year, so
  the forecast is scaled down if it would.  Pessimistic = 85% of expected, optimistic = 110%.
* With under three months of payment history the school has no pattern yet, so half of today's outstanding balances is spread over the next three months.
* Payroll: the cost of the latest payroll run (gross pay plus the employer's NSSF and housing levy), repeated every month.
* Other spending: the monthly average of recorded expenses over the last six months.
"""
import calendar
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Sum

from payroll.models import Payslip, PayrollRun
from school.models import Expense, FeeCharge, Payment, Student, Term


def _add_months(d, n):
    m = d.month - 1 + n
    return date(d.year + m // 12, m % 12 + 1, 1)


def _month_totals(qs, field, amount='amount'):
    out = defaultdict(Decimal)
    for d, a in qs.values_list(field, amount):
        out[(d.year, d.month)] += Decimal(a or 0)
    return out


def outstanding():
    charges = dict(Student.objects.filter(status='ACTIVE').values_list('pk').annotate(t=Sum('fee_charges__amount')))
    paid = dict(Student.objects.filter(status='ACTIVE', payments__status='ACTIVE').values_list('pk').annotate(t=Sum('payments__amount')))
    return sum((b for b in (Decimal(charges.get(pk) or 0) - Decimal(paid.get(pk) or 0) for pk in charges) if b > 0), Decimal('0'))


def build(today, months=6, opening=Decimal('0')):
    first = today.replace(day=1)
    months = max(3, min(int(months), 12))
    hist_from = _add_months(first, -24)
    pays = _month_totals(Payment.objects.filter(status='ACTIVE', payment_date__gte=hist_from, payment_date__lt=first), 'payment_date')
    last12 = [_add_months(first, -i) for i in range(1, 13)]
    nonzero = sum(1 for d in last12 if pays.get((d.year, d.month)))
    recent3 = [_add_months(first, -i) for i in (1, 2, 3)]
    prior3 = [_add_months(first, -i) for i in (13, 14, 15)]
    r, p = sum(pays.get((d.year, d.month), 0) for d in recent3), sum(pays.get((d.year, d.month), 0) for d in prior3)
    growth = float(min(max(r / p, Decimal('0.7')), Decimal('1.3'))) if p and r else 1.0
    owed = outstanding()
    # what was billed in each calendar month a year ago (by the start of the term it belongs to)
    billed = defaultdict(Decimal)
    for term in Term.objects.filter(start_date__gte=_add_months(first, -13), start_date__lt=_add_months(first, -1)):
        billed[term.start_date.month] += Decimal(FeeCharge.objects.filter(term=term).aggregate(t=Sum('amount'))['t'] or 0)
    # payroll: employer cost of the latest run
    run = PayrollRun.objects.order_by('-year', '-month').first()
    payroll = Decimal('0')
    if run:
        for s in Payslip.objects.filter(run=run):
            payroll += s.gross + s.employer_nssf + s.employer_housing_levy
    six_from = _add_months(first, -6)
    exp = _month_totals(Expense.objects.filter(date__gte=six_from, date__lt=first), 'date')
    other = (sum(exp.values()) / Decimal(6)) if exp else Decimal('0')

    fallback = nonzero < 3
    future = [_add_months(first, i) for i in range(months)]
    raw = []
    for i, d in enumerate(future):
        if fallback:
            raw.append(owed * Decimal('0.5') / 3 if i < 3 else Decimal('0'))
        else:
            raw.append(pays.get((d.year - 1, d.month), Decimal('0')) * Decimal(str(growth)))
    capacity = owed + sum((billed.get(d.month, Decimal('0')) for d in future), Decimal('0'))
    total_raw = sum(raw, Decimal('0'))
    scale = (capacity / total_raw) if total_raw > capacity > 0 else Decimal('1')
    capped = total_raw > capacity
    rows, run_cash = [], Decimal(opening)
    for d, base in zip(future, raw):
        inc = (base * scale).quantize(Decimal('1'))
        out = (payroll + other).quantize(Decimal('1'))
        net = inc - out
        run_cash += net
        rows.append({'label': f'{calendar.month_abbr[d.month]} {d.year}', 'income': inc, 'low': (inc * Decimal('0.85')).quantize(Decimal('1')), 'high': (inc * Decimal('1.10')).quantize(Decimal('1')),
                     'payroll': payroll.quantize(Decimal('1')), 'other': other.quantize(Decimal('1')), 'out': out, 'net': net, 'cash': run_cash.quantize(Decimal('1'))})
    return {'rows': rows, 'owed': owed, 'growth': growth, 'fallback': fallback, 'capped': capped, 'payroll': payroll, 'other': other, 'run': run, 'history_months': nonzero,
            'total_income': sum((r['income'] for r in rows), Decimal('0')), 'total_out': sum((r['out'] for r in rows), Decimal('0'))}
