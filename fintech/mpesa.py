"""Safaricom Daraja integration: OAuth, STK Push (Lipa na M-Pesa Online), C2B URL registration and
callback processing that turns confirmed payments into school fee receipts.

Every confirmed payment becomes a normal esedu `Payment` (method M-Pesa, reference = M-Pesa receipt),
allocated oldest-first and posted to the general ledger — exactly like a receipt typed by the bursar.
Processing is idempotent: the same M-Pesa receipt can never create two school receipts.
"""
import base64
import json
import re
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.db import IntegrityError, transaction
from django.utils import timezone

from school.funds import split_reference
from school.models import Student, Term, AuditEvent
from .models import MpesaConfig, MpesaTransaction, StkPushRequest

BASE = {'sandbox': 'https://sandbox.safaricom.co.ke', 'production': 'https://api.safaricom.co.ke'}


class MpesaError(Exception):
    pass


def normalise_phone(raw):
    digits = re.sub(r'\D', '', raw or '')
    if digits.startswith('0') and len(digits) == 10:
        digits = '254' + digits[1:]
    elif digits.startswith('7') or digits.startswith('1'):
        if len(digits) == 9:
            digits = '254' + digits
    if not re.fullmatch(r'254[17]\d{8}', digits):
        raise MpesaError('Enter a valid Safaricom number, e.g. 0712 345 678.')
    return digits


def _http(method, url, headers=None, body=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    req = Request(url, data=data, method=method, headers={'Content-Type': 'application/json', **(headers or {})})
    try:
        with urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode() or '{}')
    except HTTPError as exc:
        detail = exc.read().decode(errors='replace')[:400]
        raise MpesaError(f'Daraja returned HTTP {exc.code}: {detail}')
    except (URLError, TimeoutError) as exc:
        raise MpesaError(f'Could not reach Safaricom: {exc}')


def access_token(config):
    key, secret = config.get_secret('consumer_key'), config.get_secret('consumer_secret')
    if not key or not secret:
        raise MpesaError('Consumer key and secret are not set.')
    auth = base64.b64encode(f'{key}:{secret}'.encode()).decode()
    data = _http('GET', f'{BASE[config.environment]}/oauth/v1/generate?grant_type=client_credentials', {'Authorization': f'Basic {auth}'})
    token = data.get('access_token')
    if not token:
        raise MpesaError('Daraja did not return an access token. Check the consumer key and secret.')
    return token


def stk_push(config, *, student, phone, amount, callback_url, user=None):
    if not config.active or not config.stk_enabled:
        raise MpesaError('M-Pesa STK push is not enabled for this school.')
    passkey = config.get_secret('passkey')
    if not passkey:
        raise MpesaError('The Lipa na M-Pesa passkey is not set.')
    phone = normalise_phone(phone)
    try:
        amount = int(Decimal(str(amount)).quantize(Decimal('1')))
    except (InvalidOperation, ValueError):
        raise MpesaError('Enter a whole-shilling amount.')
    if amount < 1 or amount > 250000:
        raise MpesaError('Amount must be between KSh 1 and KSh 250,000.')
    business = config.store_number if config.shortcode_type == 'TILL' and config.store_number else config.shortcode
    ts = timezone.localtime().strftime('%Y%m%d%H%M%S')
    password = base64.b64encode(f'{business}{passkey}{ts}'.encode()).decode()
    req = StkPushRequest.objects.create(student=student, phone=phone, amount=amount, requested_by=user)
    body = {
        'BusinessShortCode': business, 'Password': password, 'Timestamp': ts,
        'TransactionType': 'CustomerBuyGoodsOnline' if config.shortcode_type == 'TILL' else 'CustomerPayBillOnline',
        'Amount': amount, 'PartyA': phone, 'PartyB': config.shortcode, 'PhoneNumber': phone,
        'CallBackURL': callback_url, 'AccountReference': student.admission_number[:12],
        'TransactionDesc': 'School fees'[:13],
    }
    try:
        data = _http('POST', f'{BASE[config.environment]}/mpesa/stkpush/v1/processrequest',
                     {'Authorization': f'Bearer {access_token(config)}'}, body)
    except MpesaError as exc:
        req.status, req.result_desc = 'ERROR', str(exc)[:255]
        req.save(update_fields=['status', 'result_desc', 'updated_at'])
        raise
    if str(data.get('ResponseCode')) != '0':
        req.status, req.result_desc = 'ERROR', (data.get('errorMessage') or data.get('ResponseDescription') or 'Rejected')[:255]
        req.save(update_fields=['status', 'result_desc', 'updated_at'])
        raise MpesaError(req.result_desc)
    req.merchant_request_id = data.get('MerchantRequestID', '')
    req.checkout_request_id = data.get('CheckoutRequestID', '')
    req.result_desc = data.get('CustomerMessage', '')[:255]
    req.save(update_fields=['merchant_request_id', 'checkout_request_id', 'result_desc', 'updated_at'])
    return req


def register_c2b_urls(config, confirmation_url, validation_url):
    version = 'v2' if config.environment == 'production' else 'v1'
    for shortcode in dict.fromkeys(filter(None, [config.shortcode, config.transport_shortcode, config.others_shortcode])):
        body = {'ShortCode': shortcode, 'ResponseType': 'Completed',
                'ConfirmationURL': confirmation_url, 'ValidationURL': validation_url}
        data = _http('POST', f'{BASE[config.environment]}/mpesa/c2b/{version}/registerurl',
                     {'Authorization': f'Bearer {access_token(config)}'}, body)
        if str(data.get('ResponseCode', '0')) not in ('0', '00000000'):
            raise MpesaError(data.get('ResponseDescription') or data.get('errorMessage') or 'Registration failed')
    config.urls_registered_at = timezone.now()
    config.save(update_fields=['urls_registered_at', 'updated_at'])
    return data


# ------------------------------------------------------------------ turning money into receipts
def match_student(bill_ref):
    ref = (bill_ref or '').strip().upper().replace(' ', '')
    if ref and split_reference(ref)[0] != 'FEES' and not Student.objects.filter(admission_number__iexact=ref).exists():
        ref = split_reference(ref)[1]
    if not ref:
        return None
    exact = Student.objects.filter(admission_number__iexact=ref).first()
    if exact:
        return exact
    # Parents often type admission numbers without slashes or prefixes, e.g. "0150" for "ADM/2026/0150".
    candidates = [s for s in Student.objects.filter(status='ACTIVE').only('pk', 'admission_number')
                  if re.sub(r'[^A-Z0-9]', '', s.admission_number.upper()) == re.sub(r'[^A-Z0-9]', '', ref)]
    if len(candidates) == 1:
        return candidates[0]
    tail = [s for s in Student.objects.filter(status='ACTIVE', admission_number__iendswith=ref).only('pk', 'admission_number')] if ref.isdigit() and len(ref) >= 3 else []
    return tail[0] if len(tail) == 1 else None


def current_term(on_date=None):
    d = on_date or timezone.localdate()
    return (Term.objects.filter(start_date__lte=d, end_date__gte=d).first() or Term.objects.filter(is_current=True).first()
            or Term.objects.filter(start_date__lte=d).order_by('-start_date').first() or Term.objects.order_by('-start_date').first())


@transaction.atomic
def receipt_transaction(txn, student, user=None):
    """Create the school receipt for an M-Pesa transaction (idempotent)."""
    from school.finance_views import make_receipt_number, allocate_payment_oldest_first
    from school.gl_services import post_payment
    from school.models import Payment
    txn = MpesaTransaction.objects.select_for_update().get(pk=txn.pk)
    if txn.payment_id:
        return txn.payment
    if Payment.objects.filter(method='MPESA', reference=txn.trans_id, status='ACTIVE').exists():
        txn.status, txn.note = 'DUPLICATE', 'A receipt with this M-Pesa reference already exists.'
        txn.save(update_fields=['status', 'note', 'updated_at'])
        return None
    term = current_term(timezone.localtime(txn.trans_time).date())
    if not term:
        txn.status, txn.student, txn.note = 'UNMATCHED', student, 'No academic term is set up; create terms, then match.'
        txn.save(update_fields=['status', 'student', 'note', 'updated_at'])
        return None
    config = MpesaConfig.objects.first()
    fund = split_reference(txn.bill_ref)[0]
    if student.admission_number.upper().startswith(('T-', 'O-')):
        fund = 'FEES'
    # A paybill used for one purpose only decides it; a shared one is decided by the T- or O- prefix.
    if config:
        own = [f for f, code in (('TRANSPORT', config.transport_shortcode), ('OTHERS', config.others_shortcode))
               if code and code != config.shortcode and code == txn.shortcode]
        if len(own) == 1:
            fund = own[0]
    payment = Payment.objects.create(
        student=student, term=term, fund=fund, receipt_number=make_receipt_number(), amount=txn.amount,
        payment_date=timezone.localtime(txn.trans_time).date(), method='MPESA', reference=txn.trans_id,
        received_by=user, notes=f'M-Pesa {txn.get_source_display()} from {txn.payer_name or txn.msisdn}'.strip())
    post_payment(payment, user)
    allocate_payment_oldest_first(payment)
    txn.student, txn.payment, txn.status, txn.matched_by = student, payment, 'RECEIPTED', user
    txn.save(update_fields=['student', 'payment', 'status', 'matched_by', 'updated_at'])
    AuditEvent.objects.create(user=user, action='MPESA_RECEIPT', model_name='Payment', object_reference=payment.receipt_number,
                              details=f'{txn.trans_id} KSh {txn.amount} → {student.admission_number}')
    return payment


def record_transaction(*, trans_id, amount, source, msisdn='', payer_name='', bill_ref='', shortcode='', trans_time=None, raw=None, auto_receipt=True, student=None):
    """Store an incoming payment once and receipt it when the learner can be identified."""
    try:
        amount = Decimal(str(amount)).quantize(Decimal('0.01'))
    except (InvalidOperation, TypeError):
        raise MpesaError('Invalid amount in callback.')
    if amount <= 0:
        raise MpesaError('Non-positive amount in callback.')
    try:
        with transaction.atomic():
            txn = MpesaTransaction.objects.create(
                trans_id=trans_id[:30], amount=amount, source=source, msisdn=msisdn[:20], payer_name=payer_name[:120],
                bill_ref=bill_ref[:60], shortcode=shortcode[:12], trans_time=trans_time or timezone.now(), raw=raw or {})
    except IntegrityError:
        return MpesaTransaction.objects.get(trans_id=trans_id[:30]), False
    student = student or match_student(bill_ref)
    if student and auto_receipt:
        receipt_transaction(txn, student)
        txn.refresh_from_db()
    elif student:
        txn.student = student
        txn.save(update_fields=['student', 'updated_at'])
    return txn, True


def parse_c2b_time(value):
    from datetime import datetime
    try:
        return timezone.make_aware(datetime.strptime(str(value), '%Y%m%d%H%M%S'))
    except (ValueError, TypeError):
        return timezone.now()


def handle_c2b_confirmation(config, payload):
    return record_transaction(
        trans_id=str(payload.get('TransID', '')), amount=payload.get('TransAmount'), source='C2B',
        msisdn=str(payload.get('MSISDN', '')), bill_ref=str(payload.get('BillRefNumber', '')),
        payer_name=' '.join(str(payload.get(k, '')) for k in ('FirstName', 'MiddleName', 'LastName')).strip(),
        shortcode=str(payload.get('BusinessShortCode', '')), trans_time=parse_c2b_time(payload.get('TransTime')),
        raw=payload, auto_receipt=config.auto_receipt)


def handle_stk_callback(config, payload):
    cb = (payload.get('Body') or {}).get('stkCallback') or {}
    checkout = cb.get('CheckoutRequestID', '')
    req = StkPushRequest.objects.filter(checkout_request_id=checkout).select_related('student').first()
    if not req:
        return None
    if req.status != 'PENDING':
        return req  # duplicate callback
    req.result_code, req.result_desc = str(cb.get('ResultCode', '')), str(cb.get('ResultDesc', ''))[:255]
    if req.result_code != '0':
        req.status = 'FAILED'
        req.save(update_fields=['status', 'result_code', 'result_desc', 'updated_at'])
        return req
    items = {i.get('Name'): i.get('Value') for i in (cb.get('CallbackMetadata') or {}).get('Item', [])}
    receipt = str(items.get('MpesaReceiptNumber') or '')
    if not receipt:
        req.status, req.result_desc = 'FAILED', 'Callback had no M-Pesa receipt number.'
        req.save(update_fields=['status', 'result_desc', 'updated_at'])
        return req
    txn, _created = record_transaction(trans_id=receipt, amount=items.get('Amount', req.amount), source='STK',
                                       msisdn=str(items.get('PhoneNumber', req.phone)), bill_ref=req.student.admission_number,
                                       trans_time=parse_c2b_time(items.get('TransactionDate')), raw=payload, student=req.student)
    req.status, req.mpesa_receipt, req.transaction = 'SUCCESS', receipt, txn
    req.save(update_fields=['status', 'result_code', 'result_desc', 'mpesa_receipt', 'transaction', 'updated_at'])
    return req


# ------------------------------------------------------------------ statement import (M-Pesa org portal CSV)
def import_mpesa_statement(rows, user=None):
    """Rows from the M-Pesa business portal statement (Receipt No., Completion Time, Paid In, Details/Other Party Info, A/C No.)."""
    created = matched = skipped = 0
    for row in rows:
        r = {k.strip().lower(): (v or '').strip() for k, v in row.items() if k}
        receipt = r.get('receipt no.') or r.get('receipt no') or r.get('receipt')
        paid_in = (r.get('paid in') or '').replace(',', '')
        if not receipt or not paid_in:
            skipped += 1
            continue
        try:
            amount = Decimal(paid_in)
        except InvalidOperation:
            skipped += 1
            continue
        if amount <= 0:
            skipped += 1
            continue
        from django.utils.dateparse import parse_datetime
        when = parse_datetime(r.get('completion time', '').replace('/', '-')) if r.get('completion time') else None
        if when and timezone.is_naive(when):
            when = timezone.make_aware(when)
        txn, was_new = record_transaction(trans_id=receipt, amount=amount, source='STATEMENT', bill_ref=r.get('a/c no.', r.get('account no.', '')),
                                          payer_name=r.get('other party info', r.get('details', ''))[:120], trans_time=when, raw=r)
        if was_new:
            created += 1
            matched += int(txn.status == 'RECEIPTED')
        else:
            skipped += 1
    return created, matched, skipped
