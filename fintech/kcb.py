"""KCB Buni OAuth support.

The UAT token URL is the one published in the supplied KCB STK Push specification.
Production URLs are deliberately supplied through deployment settings because the
production endpoint must be confirmed by KCB during onboarding.
"""
import base64
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings
from django.db import transaction

from .models import BankChannel


class KCBError(Exception):
    pass


KCB_UAT_TOKEN_URL = "https://uat.buni.kcbgroup.com/token?grant_type=client_credentials"


def token_url(channel):
    if channel.environment == "sandbox":
        return getattr(settings, "KCB_UAT_TOKEN_URL", KCB_UAT_TOKEN_URL)
    url = getattr(settings, "KCB_TOKEN_URL", "")
    if not url:
        raise KCBError(
            "KCB production token URL is not configured. Obtain the approved URL from KCB."
        )
    return url


def access_token(channel):
    """Obtain a short-lived KCB Buni OAuth client-credentials token."""
    if channel.bank != "KCB":
        raise KCBError("KCB credentials can only be used with a KCB bank channel.")
    if not channel.active or not channel.api_enabled:
        raise KCBError("KCB API notifications are not enabled for this bank channel.")

    client_id = channel.get_secret("consumer_key")
    client_secret = channel.get_secret("consumer_secret")
    if not client_id or not client_secret:
        raise KCBError("Enter the KCB client ID and client secret in bank settings.")

    basic = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    request = Request(
        token_url(channel),
        method="GET",
        headers={
            "Authorization": f"Basic {basic}",
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    try:
        with urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode() or "{}")
    except HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:300]
        raise KCBError(f"KCB OAuth returned HTTP {exc.code}: {detail}") from exc
    except (URLError, TimeoutError) as exc:
        raise KCBError(f"Could not reach KCB OAuth: {exc}") from exc
    except (ValueError, UnicodeDecodeError) as exc:
        raise KCBError("KCB OAuth returned an invalid JSON response.") from exc

    access = payload.get("access_token")
    if not access:
        raise KCBError("KCB OAuth response did not contain an access token.")
    return access


def normalise_phone(raw):
    """Return a Kenyan mobile number in international format for KCB."""
    import re
    digits = re.sub(r"\D", "", str(raw or ""))
    if digits.startswith("0") and len(digits) == 10:
        digits = "254" + digits[1:]
    elif len(digits) == 9 and digits.startswith(("7", "1")):
        digits = "254" + digits
    if not re.fullmatch(r"254[17]\d{8}", digits):
        raise KCBError("Enter a valid Kenyan mobile number, e.g. 0712 345 678.")
    return digits


def stk_push(channel, *, student, phone, amount, callback_url, fund='FEES', user=None):
    """Submit a KCB Buni STK request using the documented request field names.

    The STK endpoint is intentionally required from deployment settings because
    the supplied specification did not establish an approved endpoint URL.
    """
    from decimal import Decimal, InvalidOperation
    from urllib.request import Request, urlopen
    from django.db import transaction
    from .models import StkPushRequest

    if channel.bank != "KCB":
        raise KCBError("Select a KCB bank channel.")
    from school.funds import PREFIX
    fund = str(fund or "FEES").upper()
    if fund not in PREFIX:
        raise KCBError("Select a valid payment category.")
    if channel.purpose != fund:
        raise KCBError("Select the KCB channel configured for this payment category.")
    expected_bill_accounts = {"FEES": "8074935", "TRANSPORT": "8074997"}
    bill_account = (channel.kcb_bill_account or "").strip()
    if fund in expected_bill_accounts and bill_account != expected_bill_accounts[fund]:
        raise KCBError(f"Configure KCB bill account {expected_bill_accounts[fund]} for {fund.lower()} on this channel.")
    if fund == "OTHERS" and not bill_account:
        raise KCBError("Configure the KCB bill account identifier for Others before accepting this payment.")
    if str(channel.paybill).strip() != "522533":
        raise KCBError("Configure the shared KCB Paybill as 522533.")
    if not channel.active or not channel.api_enabled:
        raise KCBError("KCB API is not enabled for this account.")
    endpoint = getattr(settings, "KCB_STK_URL", "")
    if not endpoint:
        raise KCBError("KCB STK endpoint is not configured. Obtain the approved URL from KCB.")
    if not callback_url or not str(callback_url).startswith("https://"):
        raise KCBError("A publicly reachable HTTPS callback URL is required.")
    if not channel.paybill:
        raise KCBError("Enter the KCB shared shortcode provided by KCB in the bank paybill field.")
    org_pass_key = channel.get_secret("api_key")
    phone = normalise_phone(phone)
    try:
        amount = Decimal(str(amount)).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        raise KCBError("Enter a valid payment amount.")
    if amount <= 0:
        raise KCBError("Payment amount must be greater than zero.")

    token = access_token(channel)
    account_reference = f"{PREFIX[fund]}{student.admission_number}"
    body = {
        "phoneNumber": phone,
        "amount": str(amount),
        "invoiceNumber": f"{channel.paybill}-{bill_account}-{account_reference}"[:30],
        "sharedShortCode": True,
        "orgShortCode": channel.merchant_code or "",
        "orgPassKey": org_pass_key or "",
        "transactionDescription": {"FEES": "School fees", "TRANSPORT": "Transport", "OTHERS": "Other school payment"}[fund],
        "callbackUrl": callback_url,
    }
    request = Request(
        endpoint,
        data=json.dumps(body).encode(),
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode() or "{}")
    except HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:300]
        raise KCBError(f"KCB STK returned HTTP {exc.code}: {detail}") from exc
    except (URLError, TimeoutError) as exc:
        raise KCBError(f"Could not reach KCB STK service: {exc}") from exc
    except (ValueError, UnicodeDecodeError) as exc:
        raise KCBError("KCB STK returned an invalid JSON response.") from exc

    # KCB's response identifiers differ by product/onboarding profile. Persist only
    # documented identifiers if present; never mark the request as paid here.
    # KCB wraps the documented STK response identifiers inside "response".
    response = result.get("response") if isinstance(result.get("response"), dict) else result
    accepted = str(response.get("ResponseCode", result.get("statusCode", ""))) == "0"
    if not accepted:
        detail = response.get("ResponseDescription") or result.get("header", {}).get("statusDescription") or "KCB did not accept the STK request."
        raise KCBError(str(detail)[:255])
    merchant_id = str(response.get("MerchantRequestID") or "")[:60]
    checkout_id = str(response.get("CheckoutRequestID") or "")[:60]
    if not checkout_id:
        raise KCBError("KCB accepted the request but did not return a CheckoutRequestID; callback matching is unavailable.")
    req = StkPushRequest.objects.create(
        student=student, phone=phone, amount=amount, fund=fund,
        merchant_request_id=merchant_id, checkout_request_id=checkout_id,
        status="PENDING",
        result_desc=str(response.get("ResponseDescription") or "KCB STK request submitted.")[:255],
        requested_by=user,
    )
    return req, result


@transaction.atomic
def handle_stk_callback(channel, payload):
    """Process the KCB STK callback schema supplied in the KCB integration guide.

    The callback is correlated to the checkout ID issued by KCB. A successful
    callback must also contain a bank receipt and the exact requested amount.
    """
    from datetime import datetime
    from decimal import Decimal, InvalidOperation
    from django.db import IntegrityError, transaction
    from django.utils import timezone
    from .models import StkPushRequest, BankTransaction
    from . import banks

    body = payload.get("Body") if isinstance(payload, dict) else None
    callback = body.get("stkCallback") if isinstance(body, dict) else None
    if not isinstance(callback, dict):
        raise KCBError("KCB STK callback has an invalid Body.stkCallback structure.")
    checkout = str(callback.get("CheckoutRequestID") or "")[:60]
    if not checkout:
        raise KCBError("KCB STK callback is missing CheckoutRequestID.")
    req = StkPushRequest.objects.select_for_update().filter(checkout_request_id=checkout).select_related("student").first()
    if not req:
        raise KCBError("No pending KCB STK request matches this CheckoutRequestID.")
    # Correlate both identifiers where KCB supplies them. CheckoutRequestID is
    # the primary lookup key; MerchantRequestID is an additional consistency check.
    callback_merchant = str(callback.get("MerchantRequestID") or "")[:60]
    if req.merchant_request_id and callback_merchant and callback_merchant != req.merchant_request_id:
        raise KCBError("KCB callback MerchantRequestID does not match the submitted request.")
    if req.status != "PENDING":
        return req
    result_code = str(callback.get("ResultCode", ""))
    result_desc = str(callback.get("ResultDesc") or "")[:255]
    if result_code != "0":
        req.status, req.result_code, req.result_desc = "FAILED", result_code[:10], result_desc
        req.save(update_fields=["status", "result_code", "result_desc", "updated_at"])
        return req

    metadata = callback.get("CallbackMetadata") or {}
    items = metadata.get("Item") if isinstance(metadata, dict) else []
    values = {str(item.get("Name")): item.get("Value") for item in items or [] if isinstance(item, dict)}
    receipt_ref = str(values.get("MpesaReceiptNumber") or "")[:60]
    if not receipt_ref:
        raise KCBError("Successful KCB STK callback has no MpesaReceiptNumber.")
    try:
        paid_amount = Decimal(str(values.get("Amount")))
    except (InvalidOperation, TypeError, ValueError):
        raise KCBError("Successful KCB STK callback has no valid Amount.")
    if paid_amount.quantize(Decimal("0.01")) != req.amount:
        raise KCBError("KCB callback amount does not match the requested amount; manual review required.")
    phone = str(values.get("PhoneNumber") or req.phone)[:20]
    if values.get("PhoneNumber"):
        try:
            callback_phone = normalise_phone(phone)
            requested_phone = normalise_phone(req.phone)
        except KCBError:
            raise KCBError("KCB callback contains an invalid customer phone number.")
        if callback_phone != requested_phone:
            raise KCBError("KCB callback phone number does not match the submitted request.")
        phone = callback_phone
    when = timezone.now()
    raw_date = values.get("TransactionDate")
    if raw_date:
        try:
            when = timezone.make_aware(datetime.strptime(str(raw_date), "%Y%m%d%H%M%S"))
        except (ValueError, TypeError):
            raise KCBError("KCB callback contains an invalid TransactionDate.")

    try:
        with transaction.atomic():
            txn, created = BankTransaction.objects.get_or_create(
                reference=receipt_ref,
                defaults={"channel": channel, "amount": paid_amount, "trans_time": when,
                          "payer_phone": phone, "bill_ref": f"{'' if req.fund == 'FEES' else 'T-' if req.fund == 'TRANSPORT' else 'O-'}{req.student.admission_number}",
                          "mode": "KCB STK", "raw": payload},
            )
            if not created and (txn.amount != paid_amount or txn.channel_id != channel.pk):
                raise KCBError("KCB receipt reference already exists with conflicting transaction details.")
            receipt_pending = False
            if created and channel.auto_receipt:
                payment = banks.receipt(txn, req.student)
                receipt_pending = payment is None
            elif created:
                txn.student = req.student
                txn.save(update_fields=["student", "updated_at"])
                receipt_pending = True
            if receipt_pending:
                result_desc = (result_desc + " Payment confirmed; school receipt requires finance review.")[:255]
            req.status, req.result_code, req.result_desc, req.mpesa_receipt = "SUCCESS", result_code[:10], result_desc, receipt_ref[:30]
            req.save(update_fields=["status", "result_code", "result_desc", "mpesa_receipt", "updated_at"])
    except IntegrityError:
        raise KCBError("KCB receipt was received concurrently; verify the bank transaction before retrying.")
    return req
