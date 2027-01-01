"""Bank payment notifications (IPN) for KCB Buni, Equity Jenga, Co-op Bank Connect and other banks with callback APIs.

Every bank sends a slightly different JSON body. `normalise` reads the fields we need using each bank's known field
names first, then common aliases, so a school can point any bank's IPN at its esedu URL. The bank's own
documentation and the school's contract decide the exact payload; check one real notification in the log after go-live.
"""
import hashlib
import hmac
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.utils import timezone

from school.funds import split_reference
from school.models import AuditEvent
from .models import BankTransaction
from .mpesa import match_student, current_term

ALIASES = {
    'reference': ['transactionReference', 'TransactionId', 'transactionId', 'transactionID', 'reference', 'TransID', 'bankReference',
                  'MessageReference', 'ftReference', 'transaction_id', 'TranRef'],
    'amount': ['transactionAmount', 'amount', 'Amount', 'TransAmount', 'TransactionAmount', 'paidAmount', 'orderAmount', 'CreditAmount'],
    'bill_ref': ['billNumber', 'customerReference', 'BillRefNumber', 'billRefNumber', 'accountReference', 'CustMemoLine1', 'PaymentRef',
                 'Narration', 'narration', 'additionalInfo', 'remarks', 'reference2', 'customer_reference'],
    'payer_name': ['customerName', 'name', 'CustomerName', 'payerName', 'FirstName', 'senderName'],
    'payer_phone': ['customerMobileNumber', 'mobileNumber', 'MSISDN', 'msisdn', 'phoneNumber', 'PhoneNumber'],
    'time': ['timestamp', 'date', 'TransTime', 'transactionDate', 'MessageDateTime', 'TransactionDate', 'valueDate'],
    'mode': ['paymentMode', 'channelCode', 'channel', 'TransactionType', 'transactionType'],
}
# Bank-specific nesting: Equity Jenga IPN uses {"customer": {...}, "transaction": {...}, "bank": {...}}
NESTED = ['transaction', 'customer', 'bank', 'data', 'Body', 'body', 'payload', 'notification']


class BankError(Exception):
    pass


def _flatten(payload):
    flat = {}
    if isinstance(payload, dict):
        for k, v in payload.items():
            if isinstance(v, dict) and k in NESTED:
                for k2, v2 in v.items():
                    if not isinstance(v2, (dict, list)):
                        flat.setdefault(k2, v2)
                        flat.setdefault(f'{k}.{k2}', v2)
            elif not isinstance(v, (dict, list)):
                flat.setdefault(k, v)
    return flat


def _pick(flat, key, prefer=()):
    for name in list(prefer) + ALIASES[key]:
        v = flat.get(name)
        if v not in (None, ''):
            return v
    return ''


def _time(value):
    if not value:
        return timezone.now()
    s = str(value).strip()
    for fmt in ('%Y-%m-%dT%H:%M:%S.%fZ', '%Y-%m-%dT%H:%M:%SZ', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M:%S', '%Y%m%d%H%M%S', '%Y-%m-%d', '%d/%m/%Y %H:%M:%S', '%d-%m-%Y'):
        try:
            dt = datetime.strptime(s[:26], fmt)
            return timezone.make_aware(dt) if timezone.is_naive(dt) else dt
        except ValueError:
            continue
    return timezone.now()


def normalise(bank, payload):
    if not isinstance(payload, dict):
        raise BankError('Notification body must be a JSON object.')
    flat = _flatten(payload)
    if bank == 'KCB':
        currency = str(flat.get('currency') or '').strip().upper()
        if currency != 'KES':
            raise BankError(f'KCB notification currency must be KES; received {currency or "no currency"}.')
        if not flat.get('timestamp'):
            raise BankError('KCB notification is missing its transaction timestamp.')
    prefer = {'EQUITY': {'reference': ['transaction.reference', 'bank.reference'], 'bill_ref': ['transaction.billNumber', 'customer.reference'],
                         'amount': ['transaction.amount'], 'payer_name': ['customer.name'], 'payer_phone': ['customer.mobileNumber'], 'time': ['transaction.date']},
              'KCB': {'reference': ['transactionReference'], 'bill_ref': ['customerReference'], 'amount': ['transactionAmount']},
              'COOP': {'reference': ['TransactionId', 'MessageReference'], 'bill_ref': ['PaymentRef', 'CustMemoLine1', 'Narration'], 'amount': ['Amount']}}.get(bank, {})
    out = {k: _pick(flat, k, prefer.get(k, ())) for k in ALIASES}
    status = str(flat.get('transaction.status') or flat.get('status') or flat.get('Status') or '').upper()
    if status and status not in ('SUCCESS', 'SUCCESSFUL', 'COMPLETED', '0', 'OK', 'APPROVED', 'CREDIT', 'C'):
        raise BankError(f'Notification status is {status}; nothing to receipt.')
    try:
        out['amount'] = Decimal(str(out['amount']).replace(',', '')).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError):
        raise BankError('No valid amount in the notification.')
    if out['amount'] <= 0:
        raise BankError('Amount must be positive.')
    if not out['reference']:
        raise BankError('No transaction reference in the notification.')
    out['reference'] = str(out['reference'])[:60]
    out['time'] = _time(out['time'])
    out['bill_ref'] = str(out['bill_ref'])[:80]
    return out


def student_ref(bill_ref, account_number=''):
    """Parents write e.g. '0123456789#EA/2026/014' or 'EA2026014' or 'Fees EA/2026/014'. Return the learner part."""
    ref = (bill_ref or '').strip()
    if '#' in ref:
        ref = ref.split('#', 1)[1]
    if account_number and ref.replace(' ', '').startswith(account_number):
        ref = ref.replace(' ', '')[len(account_number):]
    ref = re.sub(r'^(SCHOOL\s*)?FEES?\s*[:\-]?\s*', '', ref, flags=re.I)
    return ref.strip(' -:')


def verify_signature(channel, request):
    """Optional shared secret: header X-Signature = HMAC-SHA256(secret, raw body) or X-IPN-Secret = secret."""
    secret = channel.get_secret('ipn_secret')
    if not secret:
        # KCB callbacks must never be accepted without an agreed verification secret.
        # Obtain KCB's actual signing contract before enabling production notifications.
        return channel.bank != 'KCB'
    if channel.bank == 'KCB':
        # KCB's signing/canonicalisation contract is not established by the supplied spec.
        # Accept only an explicitly provisioned shared-secret header until KCB confirms otherwise.
        return hmac.compare_digest(request.headers.get('X-IPN-Secret', ''), secret)
    sig = request.headers.get('X-Signature') or request.headers.get('X-Hub-Signature-256') or ''
    if sig:
        mac = hmac.new(secret.encode(), request.body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig.replace('sha256=', '').lower(), mac)
    return hmac.compare_digest(request.headers.get('X-IPN-Secret', ''), secret)


@transaction.atomic
def receipt(txn, student, user=None):
    from school.finance_views import make_receipt_number, allocate_payment_oldest_first
    from school.gl_services import post_payment
    from school.models import Payment
    txn = BankTransaction.objects.select_for_update().get(pk=txn.pk)
    if txn.payment_id:
        return txn.payment
    if Payment.objects.filter(method='BANK', reference=txn.reference, status='ACTIVE').exists():
        txn.status, txn.note = 'DUPLICATE', 'A receipt with this bank reference already exists.'
        txn.save(update_fields=['status', 'note', 'updated_at'])
        return None
    term = current_term(timezone.localtime(txn.trans_time).date())
    if not term:
        txn.student, txn.note = student, 'No academic term is set up.'
        txn.save(update_fields=['student', 'note', 'updated_at'])
        return None
    bank = txn.channel.get_bank_display() if txn.channel else 'Bank'
    fund = txn.channel.purpose if txn.channel else 'FEES'
    if fund == 'FEES':
        fund = split_reference(student_ref(txn.bill_ref, txn.channel.account_number if txn.channel else ''))[0]
    payment = Payment.objects.create(student=student, term=term, fund=fund, receipt_number=make_receipt_number(), amount=txn.amount,
                                     payment_date=timezone.localtime(txn.trans_time).date(), method='BANK', reference=txn.reference,
                                     received_by=user, notes=f'{bank} payment from {txn.payer_name or txn.payer_phone or "payer"}'.strip())
    post_payment(payment, user)
    allocate_payment_oldest_first(payment)
    txn.student, txn.payment, txn.status, txn.matched_by = student, payment, 'RECEIPTED', user
    txn.save(update_fields=['student', 'payment', 'status', 'matched_by', 'updated_at'])
    AuditEvent.objects.create(user=user, action='BANK_RECEIPT', model_name='Payment', object_reference=payment.receipt_number,
                              details=f'{bank} {txn.reference} KSh {txn.amount} → {student.admission_number}')
    return payment


def handle_ipn(channel, payload):
    data = normalise(channel.bank, payload)
    try:
        with transaction.atomic():
            txn = BankTransaction.objects.create(channel=channel, reference=data['reference'], amount=data['amount'], trans_time=data['time'],
                                                 payer_name=str(data['payer_name'])[:120], payer_phone=str(data['payer_phone'])[:20],
                                                 bill_ref=data['bill_ref'], mode=str(data['mode'])[:40], raw=payload)
    except IntegrityError:
        return BankTransaction.objects.get(reference=data['reference']), False
    bill_ref = data['bill_ref']
    if channel.bank == 'KCB' and channel.kcb_bill_account:
        compact = re.sub(r'\\s+', '', bill_ref)
        paybill = (channel.paybill or '').strip()
        bill_account = channel.kcb_bill_account.strip()
        if paybill and compact.startswith(paybill):
            compact = compact[len(paybill):].lstrip('-#:/')
        if compact.startswith(bill_account):
            compact = compact[len(bill_account):].lstrip('-#:/')
        bill_ref = compact
    student = match_student(student_ref(bill_ref, channel.account_number))
    if student and channel.auto_receipt:
        receipt(txn, student)
        txn.refresh_from_db()
    elif student:
        txn.student = student
        txn.save(update_fields=['student', 'updated_at'])
    return txn, True
