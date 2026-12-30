"""Business rules for payment plans, funds and leases (ledger postings use school.gl_services)."""
import calendar
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Sum

from school.gl_services import _post, account, account_for_cash, expense_account, D as ZERO
from school.models import Payment, PaymentAllocation, FeeCharge

TWO = Decimal('0.01')


def q(x):
    return Decimal(x).quantize(TWO, rounding=ROUND_HALF_UP)


def add_months(d, n):
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def student_balance(student):
    charged = student.fee_charges.exclude(fee_item__name__in=['Transport', 'Others']).aggregate(v=Sum('amount'))['v'] or ZERO
    paid = (PaymentAllocation.objects.filter(charge__student=student, payment__status='ACTIVE').exclude(charge__fee_item__name__in=['Transport', 'Others'])
            .aggregate(v=Sum('amount'))['v'] or ZERO)
    return q(charged - paid)


def oldest_overdue_date(student, today):
    """Date the oldest still-unpaid fee became due (charge due date, else the end of its term), or None if nothing is overdue."""
    best = None
    for c in student.fee_charges.exclude(fee_item__name__in=['Transport', 'Others']).select_related('term'):
        paid = c.allocations.filter(payment__status='ACTIVE').aggregate(v=Sum('amount'))['v'] or ZERO
        if c.amount - paid <= 0:
            continue
        due = c.due_date or (c.term.end_date if c.term_id else None)
        if due and due < today and (best is None or due < best):
            best = due
    return best


# ------------------------------------------------------------------ payment plans
def build_schedule(total, count, start, frequency):
    total, count = q(total), int(count)
    each = q(total / count)
    rows = []
    for i in range(count):
        if frequency == 'WEEKLY':
            due = start + timedelta(days=7 * i)
        elif frequency == 'FORTNIGHTLY':
            due = start + timedelta(days=14 * i)
        else:
            due = add_months(start, i)
        amt = each if i < count - 1 else total - each * (count - 1)
        rows.append((i + 1, due, amt))
    return rows


def plan_progress(plan, today):
    """Allocate payments received since the plan was agreed to the instalments in order."""
    paid = Payment.objects.filter(student=plan.student, status='ACTIVE', payment_date__gte=plan.created_on).aggregate(v=Sum('amount'))['v'] or ZERO
    remaining, out = paid, []
    for inst in plan.schedule.all():
        covered = min(remaining, inst.amount)
        remaining -= covered
        state = 'PAID' if covered >= inst.amount else ('OVERDUE' if inst.due_date < today else 'DUE')
        out.append({'inst': inst, 'covered': q(covered), 'state': state})
    total_paid = min(paid, plan.total_amount)
    return {'paid': q(total_paid), 'rows': out, 'outstanding': q(plan.total_amount - total_paid),
            'behind': any(r['state'] == 'OVERDUE' for r in out), 'done': total_paid >= plan.total_amount}


# ------------------------------------------------------------------ funds
def post_fund_transaction(tx, user=None):
    if tx.kind in ('TRANSFER_IN', 'TRANSFER_OUT'):
        return None   # an internal designation between funds: no change to the school's bank or ledger totals
    cash = account_for_cash(tx.method)
    if tx.kind == 'IN':
        income = account('4300', 'Donations and fund contributions', 'INCOME')
        lines = [(cash, tx.amount, ZERO, tx.description), (income, ZERO, tx.amount, f'Fund: {tx.fund.name}')]
    else:
        exp = expense_account(tx.category or tx.description)
        lines = [(exp, tx.amount, ZERO, f'{tx.description} (fund: {tx.fund.name})'), (cash, ZERO, tx.amount, 'Paid from fund')]
    return _post('FUND', f'FUND-{tx.pk}', tx.date, f'Fund {tx.fund.name}: {tx.description}', lines, user)


# ------------------------------------------------------------------ leases
PERIOD_MONTHS = {'MONTHLY': 1, 'TERMLY': 4, 'ANNUAL': 12}
PERIODS_PER_YEAR = {'MONTHLY': 12, 'TERMLY': 3, 'ANNUAL': 1}


def lease_periods(lease):
    months = PERIOD_MONTHS[lease.frequency]
    n, d = 0, lease.start_date
    while d <= lease.end_date:
        n += 1
        d = add_months(lease.start_date, months * n)
    return max(n, 1)


def build_lease_lines(lease):
    """Payment schedule. For finance leases: present value of the payments (paid at period end) and the interest/principal split."""
    months, n = PERIOD_MONTHS[lease.frequency], lease_periods(lease)
    rate = (lease.discount_rate / Decimal(100)) / PERIODS_PER_YEAR[lease.frequency]
    pv = q(lease.payment * n) if rate == 0 else q(lease.payment * (1 - (1 + rate) ** -n) / rate)
    balance, lines = pv, []
    for i in range(1, n + 1):
        due = add_months(lease.start_date, months * i) if lease.kind == 'FINANCE' else add_months(lease.start_date, months * (i - 1))
        if lease.kind == 'FINANCE':
            interest = q(balance * rate)
            pay = lease.payment if i < n else q(balance + interest)
            principal = q(pay - interest)
            balance = q(balance - principal)
            lines.append(dict(number=i, due_date=due, payment=pay, interest=interest, principal=principal, closing_balance=balance))
        else:
            lines.append(dict(number=i, due_date=due, payment=lease.payment, interest=ZERO, principal=ZERO, closing_balance=ZERO))
    return pv, lines


def recognise_finance_lease(lease, user=None):
    asset = account('1560', 'Assets held under finance lease', 'ASSET')
    liability = account('2510', 'Finance lease liability', 'LIABILITY')
    return _post('LEASE', f'LEASE-{lease.pk}-START', lease.start_date, f'Finance lease recognised: {lease.asset}',
                 [(asset, lease.present_value, ZERO, lease.asset), (liability, ZERO, lease.present_value, f'Lease from {lease.counterparty}')], user)


def post_lease_payment(line, user=None):
    lease, cash = line.lease, account_for_cash(line.method or 'BANK')
    ref = f'LEASE-{lease.pk}-{line.number}'
    if lease.role == 'LESSOR':
        income = account('4160', 'Rental income', 'INCOME')
        lines = [(cash, line.payment, ZERO, f'Rent from {lease.counterparty}'), (income, ZERO, line.payment, lease.asset)]
    elif lease.kind == 'FINANCE':
        liability = account('2510', 'Finance lease liability', 'LIABILITY')
        interest = account('5810', 'Finance lease interest', 'EXPENSE')
        lines = [(liability, line.principal, ZERO, 'Lease principal repaid')]
        if line.interest > 0:
            lines.append((interest, line.interest, ZERO, 'Lease interest'))
        lines.append((cash, ZERO, line.payment, f'Paid to {lease.counterparty}'))
    else:
        rent = account('5450', 'Rent and lease payments', 'EXPENSE')
        lines = [(rent, line.payment, ZERO, lease.asset), (cash, ZERO, line.payment, f'Paid to {lease.counterparty}')]
    return _post('LEASE', ref, line.paid_on, f'Lease payment {lease.asset} #{line.number}', lines, user)
