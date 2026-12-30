"""Three separate accounts per learner: main school fees, transport, and Others (optional charges).

Transport and Others are the charges under the fee items of those names. Money counts towards one of them when it is
allocated to such a charge, or is the unused part of a receipt taken for it. Everything else is school fees."""
import re
from decimal import Decimal

from django.db.models import Sum

TRANSPORT_ITEM = 'Transport'
OTHERS_ITEM = 'Others'
FEES, TRANSPORT, OTHERS = 'FEES', 'TRANSPORT', 'OTHERS'
FUNDS = [(FEES, 'School fees'), (TRANSPORT, 'Transport'), (OTHERS, 'Others')]
SEPARATE = {TRANSPORT: TRANSPORT_ITEM, OTHERS: OTHERS_ITEM}
PREFIX = {FEES: '', TRANSPORT: 'T-', OTHERS: 'O-'}
ZERO = Decimal('0')


def fund_of_item(name):
    return next((fund for fund, item in SEPARATE.items() if item == name), FEES)


def charges_for(qs, fund):
    """Limit a FeeCharge queryset to the charges this kind of money may pay."""
    if fund in SEPARATE:
        return qs.filter(fee_item__name=SEPARATE[fund])
    return qs.exclude(fee_item__name__in=SEPARATE.values())


def _by_student(qs, key, field='amount'):
    return {r[key]: r['t'] or ZERO for r in qs.order_by().values(key).annotate(t=Sum(field))}


def balances(student_ids=None, term=None):
    """{student_id: {'fees': {charged, paid, balance}, 'transport': {...}, 'others': {...}}}"""
    from .models import FeeCharge, Payment, PaymentAllocation
    charges = FeeCharge.objects.all()
    payments = Payment.objects.filter(status='ACTIVE')
    allocations = PaymentAllocation.objects.filter(payment__status='ACTIVE')
    if student_ids is not None:
        charges, payments = charges.filter(student_id__in=student_ids), payments.filter(student_id__in=student_ids)
        allocations = allocations.filter(payment__student_id__in=student_ids)
    if term is not None:
        charges, payments = charges.filter(term=term), payments.filter(term=term)
        allocations = allocations.filter(payment__term=term)
    billed = _by_student(charges, 'student_id')
    paid = _by_student(payments, 'student_id')
    separate = {}
    for fund, item in SEPARATE.items():
        receipts = _by_student(payments.filter(fund=fund), 'student_id')
        used = _by_student(allocations.filter(payment__fund=fund), 'payment__student_id')
        allocated = _by_student(allocations.filter(charge__fee_item__name=item), 'payment__student_id')
        separate[fund.lower()] = (_by_student(charges.filter(fee_item__name=item), 'student_id'), allocated, receipts, used)
    ids = set(billed) | set(paid) if student_ids is None else set(student_ids)
    out = {}
    for pk in ids:
        row, fees_charged, fees_paid = {}, billed.get(pk, ZERO), paid.get(pk, ZERO)
        for key, (charged, allocated, receipts, used) in separate.items():
            c = charged.get(pk, ZERO)
            p = allocated.get(pk, ZERO) + receipts.get(pk, ZERO) - used.get(pk, ZERO)
            row[key] = {'charged': c, 'paid': p, 'balance': c - p}
            fees_charged, fees_paid = fees_charged - c, fees_paid - p
        row['fees'] = {'charged': fees_charged, 'paid': fees_paid, 'balance': fees_charged - fees_paid}
        out[pk] = row
    return out


def account(student, term=None):
    return balances([student.pk], term)[student.pk]


def fees_balance(student):
    return account(student)['fees']['balance']


def split_reference(ref):
    """'T-ADM/2026/0150' is transport and 'O-ADM/2026/0150' is Others, for ADM/2026/0150. Returns (fund, admission part)."""
    m = re.match(r'^\s*([TO])\s*[-#]\s*(.+)$', ref or '', flags=re.I)
    if not m:
        return FEES, (ref or '').strip()
    return (TRANSPORT if m.group(1).upper() == 'T' else OTHERS), m.group(2).strip()
