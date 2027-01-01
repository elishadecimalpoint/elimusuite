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
