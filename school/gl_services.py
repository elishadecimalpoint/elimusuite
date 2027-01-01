"""Idempotent, atomic general-ledger posting helpers for esedu.

Account codes follow the starter chart created by `seed_finance_accounts`. Schools
must review mappings with their accountant before using the ledger for statutory reports.
"""
from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from .models import LedgerAccount, JournalEntry, JournalLine

D = Decimal('0.00')

class LedgerPostingError(Exception):
    pass

def account(code, name, kind):
    obj, _ = LedgerAccount.objects.get_or_create(code=code, defaults={'name': name, 'account_type': kind, 'system_account': True, 'active': True})
    if not obj.active:
        raise LedgerPostingError(f'Ledger account {code} ({obj.name}) is inactive.')
    return obj

def account_for_cash(method):
    if method in ('CASH', 'PETTY_CASH'):
        return account('1000', 'Cash on hand', 'ASSET')
    if method == 'MPESA':
        return account('1020', 'M-Pesa collection account', 'ASSET')
    if method == 'BURSARY':
        return account('5600', 'Bursaries and fee waivers', 'EXPENSE')
    return account('1010', 'Bank current account', 'ASSET')

VEHICLE_COST_ACCOUNTS = {
    'FUEL': ('5510', 'Vehicle fuel and oil'),
    'REPAIR': ('5520', 'Vehicle repairs and maintenance'),
    'SERVICE': ('5520', 'Vehicle repairs and maintenance'),
    'TYRES': ('5520', 'Vehicle repairs and maintenance'),
    'INSURANCE': ('5530', 'Vehicle insurance, licences and permits'),
    'LICENCE': ('5530', 'Vehicle insurance, licences and permits'),
    'PARKING': ('5500', 'Transport expenses'),
    'OTHER': ('5500', 'Transport expenses'),
}

def expense_account(category, vehicle_cost_type=''):
    if vehicle_cost_type in VEHICLE_COST_ACCOUNTS:
        code, name = VEHICLE_COST_ACCOUNTS[vehicle_cost_type]
        return account(code, name, 'EXPENSE')
    value = (category or '').lower()
    if any(x in value for x in ('salar', 'staff', 'wage', 'payroll', 'nssf', 'nhif', 'shif', 'paye')): code, name = '5000', 'Staff costs and salaries'
    elif any(x in value for x in ('teach', 'book', 'stationery', 'learning', 'exam')): code, name = '5100', 'Teaching and learning materials'
    elif any(x in value for x in ('electric', 'water', 'internet', 'utility')): code, name = '5200', 'Utilities'
    elif any(x in value for x in ('repair', 'maintenance')): code, name = '5300', 'Repairs and maintenance'
    elif any(x in value for x in ('library', 'ict', 'computer', 'software')): code, name = '5400', 'Library and ICT resources'
    elif any(x in value for x in ('transport', 'fuel', 'vehicle')): code, name = '5500', 'Transport expenses'
    else: code, name = '5600', 'Administration expenses'
    return account(code, name, 'EXPENSE')

def _post(source_type, source_reference, date, description, lines, user=None):
    """Create a posted, balanced journal once per source type/reference."""
    existing = JournalEntry.objects.filter(source_type=source_type, source_reference=str(source_reference), status='POSTED').first()
    if existing:
        changed=[]
        if user and not existing.created_by_id: existing.created_by=user; changed.append('created_by')
        if user and not existing.posted_by_id: existing.posted_by=user; changed.append('posted_by')
        if changed: existing.save(update_fields=changed + ['updated_at'])
        return existing
    debit_total = sum((Decimal(str(x[1])) for x in lines if Decimal(str(x[1])) > 0), D)
    credit_total = sum((Decimal(str(x[2])) for x in lines if Decimal(str(x[2])) > 0), D)
    if debit_total <= 0 or debit_total != credit_total:
        raise LedgerPostingError(f'Posting is not balanced (debits {debit_total}, credits {credit_total}).')
    with transaction.atomic():
        existing = JournalEntry.objects.filter(source_type=source_type, source_reference=str(source_reference), status='POSTED').first()
        if existing:
            changed=[]
            if user and not existing.created_by_id: existing.created_by=user; changed.append('created_by')
            if user and not existing.posted_by_id: existing.posted_by=user; changed.append('posted_by')
            if changed: existing.save(update_fields=changed + ['updated_at'])
            return existing
        number = f'GL-{source_type[:5].upper()}-{source_reference}'[:50]
        # Ensure uniqueness even if a reference contains awkward characters.
        if JournalEntry.objects.filter(entry_number=number).exists(): number = f'{number}-{timezone.now():%H%M%S%f}'[:50]
        entry = JournalEntry.objects.create(entry_number=number, entry_date=date or timezone.localdate(), description=description[:240], source_type=source_type, source_reference=str(source_reference), status='DRAFT', created_by=user)
        for acct, debit, credit, memo in lines:
            JournalLine.objects.create(entry=entry, account=acct, debit=Decimal(str(debit)), credit=Decimal(str(credit)), description=(memo or description)[:240])
        entry.status='POSTED'; entry.posted_by=user; entry.posted_at=timezone.now(); entry.save(update_fields=['status','posted_by','posted_at','updated_at'])
        return entry

def post_fee_charge(charge, user=None):
    income = account('4000', 'Tuition and school fees income', 'INCOME')
    receivable = account('1100', 'School fees receivable', 'ASSET')
    return _post('FEE_ASSESSMENT', f'CHARGE-{charge.pk}', charge.created_at.date() if charge.created_at else timezone.localdate(), f'Fee assessment: {charge.student} / {charge.fee_item}', [(receivable, charge.amount, D, 'Recognise fees receivable'), (income, D, charge.amount, 'Recognise school fee income')], user)

def reverse_fee_charge(charge, user=None):
    """Post an auditable reversing journal for a fee assessment before its charge is removed."""
    original = JournalEntry.objects.filter(
        source_type='FEE_ASSESSMENT',
        source_reference=f'CHARGE-{charge.pk}',
        status='POSTED',
    ).first()
    if not original:
        return None
    reference = f'CHARGE-{charge.pk}'
    existing = JournalEntry.objects.filter(
        source_type='FEE_ASSESSMENT_REVERSAL',
        source_reference=reference,
        status='POSTED',
    ).first()
    if existing:
        return existing
    lines = [
        (line.account, line.credit, line.debit, f'Reversal of fee charge {charge.pk}')
        for line in original.lines.select_related('account').all()
    ]
    entry = _post(
        'FEE_ASSESSMENT_REVERSAL',
        reference,
        timezone.localdate(),
        f'Reversal of fee assessment for {charge.student} / {charge.fee_item}',
        lines,
        user,
    )
    entry.reversal_of = original
    entry.save(update_fields=['reversal_of', 'updated_at'])
    return entry


def post_payment(payment, user=None):
    cash = account_for_cash(payment.method)
    receivable = account('1100', 'School fees receivable', 'ASSET')
    return _post('FEE_RECEIPT', payment.receipt_number, payment.payment_date, f'Fee receipt {payment.receipt_number}', [(cash, payment.amount, D, f'{payment.get_method_display()} received'), (receivable, D, payment.amount, 'Reduce fees receivable / record student credit')], user)

def reverse_payment(payment, user=None):
    original = JournalEntry.objects.filter(source_type='FEE_RECEIPT', source_reference=payment.receipt_number, status='POSTED').first()
    if not original: return None
    ref = f'REVERSAL-{payment.receipt_number}'
    if JournalEntry.objects.filter(source_type='RECEIPT_REVERSAL', source_reference=ref, status='POSTED').exists():
        return JournalEntry.objects.get(source_type='RECEIPT_REVERSAL', source_reference=ref, status='POSTED')
    lines=[]
    for line in original.lines.select_related('account').all():
        lines.append((line.account, line.credit, line.debit, f'Reversal of {payment.receipt_number}'))
    entry = _post('RECEIPT_REVERSAL', ref, timezone.localdate(), f'Reversal of receipt {payment.receipt_number}: {payment.reversal_reason}', lines, user)
    # Keep the original posted journal in the ledger; the posted reversing entry offsets it.
    return entry

def post_expense(expense, user=None):
    exp = expense_account(expense.category, getattr(expense, 'vehicle_cost_type', '') or '')
    method = getattr(expense, 'payment_method', 'BANK') or 'BANK'
    cash = account_for_cash(method)
    return _post('EXPENSE', f'EXP-{expense.pk}', expense.date, f'Expense: {expense.category} — {expense.description}', [(exp, expense.amount, D, expense.description), (cash, D, expense.amount, f'Paid by {expense.get_payment_method_display() if hasattr(expense, "get_payment_method_display") else method}')], user)

def post_voucher_payment(voucher, user=None):
    cash = account_for_cash(voucher.method)
    if voucher.supplier_invoice_id and voucher.supplier_invoice.status == 'POSTED':
        debit_account = account('2000', 'Suppliers payable', 'LIABILITY')
        memo = f'Settle supplier invoice {voucher.supplier_invoice.invoice_number}'
    else:
        # A voucher without a posted invoice is treated as a direct expense payment.
        debit_account = expense_account(voucher.description)
        memo = 'Direct expense payment (no posted supplier invoice linked)'
    return _post('VOUCHER_PAYMENT', voucher.voucher_number, voucher.voucher_date, f'Payment voucher {voucher.voucher_number}: {voucher.description}', [(debit_account, voucher.amount, D, memo), (cash, D, voucher.amount, f'Paid by {voucher.get_method_display()}')], user)

def post_petty_cash(txn, user=None):
    petty = account('1000', 'Cash on hand', 'ASSET')
    if txn.direction == 'OUT':
        exp=expense_account(txn.category)
        lines=[(exp,txn.amount,D,txn.description),(petty,D,txn.amount,'Petty cash paid out')]
    else:
        bank=account('1010','Bank current account','ASSET')
        lines=[(petty,txn.amount,D,'Petty cash replenishment'),(bank,D,txn.amount,'Transfer from bank')]
    return _post('PETTY_CASH', f'PC-{txn.pk}', txn.date, f'Petty cash {txn.direction}: {txn.description}', lines, user)

def post_supplier_invoice(invoice, user=None):
    expense=expense_account(invoice.category)
    payable=account('2000','Suppliers payable','LIABILITY')
    return _post('SUPPLIER_INVOICE', invoice.invoice_number, invoice.invoice_date, f'Supplier invoice {invoice.invoice_number}: {invoice.description}', [(expense,invoice.amount,D,invoice.description),(payable,D,invoice.amount,'Recognise amount owed to supplier')], user)

def post_cashbook_adjustment(adjustment, user=None):
    cash=account('1010','Bank current account','ASSET')
    if adjustment.direction == 'IN':
        counterpart=account('4100','Other school income','INCOME')
        lines=[(cash,adjustment.amount,D,adjustment.description),(counterpart,D,adjustment.amount,'Cashbook adjustment income')]
    else:
        counterpart=account('5600','Administration expenses','EXPENSE')
        lines=[(counterpart,adjustment.amount,D,adjustment.description),(cash,D,adjustment.amount,'Cashbook adjustment outflow')]
    return _post('CASHBOOK_ADJUSTMENT',f'ADJ-{adjustment.pk}',adjustment.date, f'Cashbook adjustment: {adjustment.description}', lines, user)


def post_vehicle_income(income, user=None):
    """Dr cash / M-Pesa / bank, Cr Vehicle hire and transport income (exchange revenue)."""
    cash = account_for_cash(income.payment_method)
    revenue = account('4150', 'Vehicle hire and transport income', 'INCOME')
    return _post('VEHICLE_INCOME', f'VI-{income.pk}', income.date,
                 f'Vehicle income {income.vehicle.registration}: {income.description}',
                 [(cash, income.amount, D, f'{income.get_payment_method_display()} received'),
                  (revenue, D, income.amount, f'{income.get_income_type_display()} — {income.vehicle.registration}')], user)
