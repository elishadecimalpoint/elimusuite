"""Membership payments through the platform's own M-Pesa (Daraja STK push)."""
import base64
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from fintech.mpesa import MpesaError, normalise_phone, access_token, _http, BASE
from .models import LibrarySettings, MembershipPayment, Membership


def stk_push_membership(user, plan, phone, callback_url):
    cfg = LibrarySettings.load()
    if not cfg.mpesa_active or not cfg.shortcode:
        raise MpesaError('Online M-Pesa payment is not switched on yet. Please pay through WhatsApp support.')
    passkey = cfg.get_secret('passkey')
    if not passkey:
        raise MpesaError('The Lipa na M-Pesa passkey is not set.')
    phone = normalise_phone(phone)
    amount = int(Decimal(plan.price).quantize(Decimal('1')))
    business = cfg.store_number if cfg.shortcode_type == 'TILL' and cfg.store_number else cfg.shortcode
    ts = timezone.localtime().strftime('%Y%m%d%H%M%S')
    password = base64.b64encode(f'{business}{passkey}{ts}'.encode()).decode()
    pay = MembershipPayment.objects.create(user=user, plan=plan, phone=phone, amount=plan.price)
    body = {
        'BusinessShortCode': business, 'Password': password, 'Timestamp': ts,
        'TransactionType': 'CustomerBuyGoodsOnline' if cfg.shortcode_type == 'TILL' else 'CustomerPayBillOnline',
        'Amount': amount, 'PartyA': phone, 'PartyB': cfg.shortcode, 'PhoneNumber': phone, 'CallBackURL': callback_url,
        'AccountReference': (user.username or 'MEMBER')[:12], 'TransactionDesc': 'Membership',
    }
    try:
        data = _http('POST', f'{BASE[cfg.environment]}/mpesa/stkpush/v1/processrequest', {'Authorization': f'Bearer {access_token(cfg)}'}, body)
    except MpesaError as exc:
        pay.status, pay.result_desc = 'ERROR', str(exc)[:255]
        pay.save(update_fields=['status', 'result_desc', 'updated_at'])
        raise
    if str(data.get('ResponseCode')) != '0':
        pay.status, pay.result_desc = 'ERROR', (data.get('errorMessage') or data.get('ResponseDescription') or 'Rejected')[:255]
        pay.save(update_fields=['status', 'result_desc', 'updated_at'])
        raise MpesaError(pay.result_desc)
    pay.merchant_request_id = data.get('MerchantRequestID', '')
    pay.checkout_request_id = data.get('CheckoutRequestID', '')
    pay.result_desc = data.get('CustomerMessage', '')[:255]
    pay.save(update_fields=['merchant_request_id', 'checkout_request_id', 'result_desc', 'updated_at'])
    return pay


@transaction.atomic
def handle_callback(payload):
    """Process a Daraja STK callback. Idempotent: duplicate callbacks change nothing."""
    cb = (payload.get('Body') or {}).get('stkCallback') or {}
    pay = MembershipPayment.objects.select_for_update().filter(checkout_request_id=cb.get('CheckoutRequestID', '')).first()
    if not pay or pay.status != 'PENDING':
        return pay
    pay.result_code, pay.result_desc = str(cb.get('ResultCode', '')), str(cb.get('ResultDesc', ''))[:255]
    if pay.result_code != '0':
        pay.status = 'FAILED'
        pay.save(update_fields=['status', 'result_code', 'result_desc', 'updated_at'])
        return pay
    items = {i.get('Name'): i.get('Value') for i in (cb.get('CallbackMetadata') or {}).get('Item', [])}
    receipt = str(items.get('MpesaReceiptNumber') or '')
    paid = Decimal(str(items.get('Amount') or 0))
    if not receipt or paid < pay.amount:
        pay.status, pay.result_desc = 'FAILED', 'Amount or receipt missing from M-Pesa callback.'
        pay.save(update_fields=['status', 'result_desc', 'updated_at'])
        return pay
    if Membership.objects.filter(mpesa_receipt=receipt).exists():
        pay.status, pay.mpesa_receipt = 'SUCCESS', receipt
        pay.save(update_fields=['status', 'mpesa_receipt', 'updated_at'])
        return pay
    pay.membership = Membership.grant(pay.user, pay.plan, amount=paid, phone=str(items.get('PhoneNumber') or pay.phone), receipt=receipt)
    pay.status, pay.mpesa_receipt = 'SUCCESS', receipt
    pay.save(update_fields=['status', 'mpesa_receipt', 'membership', 'result_code', 'result_desc', 'updated_at'])
    return pay
