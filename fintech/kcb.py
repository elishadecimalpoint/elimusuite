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
    digits = re.sub(r"\\D", "", str(raw or ""))
    if digits.startswith("0") and len(digits) == 10:
        digits = "254" + digits[1:]
    elif len(digits) == 9 and digits.startswith(("7", "1")):
        digits = "254" + digits
    if not re.fullmatch(r"254[17]\\d{8}", digits):
        raise KCBError("Enter a valid Kenyan mobile number, e.g. 0712 345 678.")
    return digits


def stk_push(channel, *, student, phone, amount, callback_url, user=None):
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
    if not channel.active or not channel.api_enabled:
        raise KCBError("KCB API is not enabled for this account.")
    endpoint = getattr(settings, "KCB_STK_URL", "")
    if not endpoint:
        raise KCBError("KCB STK endpoint is not configured. Obtain the approved URL from KCB.")
    if not callback_url or not str(callback_url).startswith("https://"):
        raise KCBError("A publicly reachable HTTPS callback URL is required.")
    if not channel.merchant_code:
        raise KCBError("Enter the KCB organisation short code in bank settings.")
    org_pass_key = channel.get_secret("api_key")
    if not channel.paybill or not org_pass_key:
        raise KCBError("Configure the KCB shared shortcode in the bank paybill field and the KCB organisation passkey in the API key field.")
    phone = normalise_phone(phone)
    try:
        amount = Decimal(str(amount)).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        raise KCBError("Enter a valid payment amount.")
    if amount <= 0:
        raise KCBError("Payment amount must be greater than zero.")

    token = access_token(channel)
    body = {
        "phoneNumber": phone,
        "amount": str(amount),
        "invoiceNumber": str(student.admission_number)[:60],
        "sharedShortCode": channel.paybill,
        "orgShortCode": channel.merchant_code,
        "orgPassKey": org_pass_key,
        "transactionDescription": "School fees",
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
    req = StkPushRequest.objects.create(
        student=student,
        phone=phone,
        amount=amount,
        merchant_request_id=str(result.get("requestId") or result.get("MerchantRequestID") or "")[:60],
        checkout_request_id=str(result.get("transactionReference") or result.get("CheckoutRequestID") or "")[:60],
        status="PENDING",
        result_desc=str(result.get("message") or result.get("ResponseDescription") or "KCB STK request submitted.")[:255],
        requested_by=user,
    )
    return req, result
