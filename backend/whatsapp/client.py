"""The WhatsApp Cloud API (Meta) calls. Settings come from the environment only (WA_TOKEN,
WA_PHONE_NUMBER_ID, WA_WABA_ID); the token is never logged or put in an error message.

Uses the standard library so nothing new needs installing. Tests replace `post_json` / `get_json`."""

import json
import logging
import urllib.error
import urllib.request

from django.conf import settings

logger = logging.getLogger(__name__)

GRAPH = "https://graph.facebook.com/v21.0"
TEMPLATE_NAME = "ek_bill"
BILL_URL_BASE = "https://app.easykharcha.com/bill/"
TIMEOUT_SECONDS = 15

BODY_TEXT = "Thank you for visiting {{1}}. Your bill {{2}} for ₹{{3}} is ready."


class WhatsAppError(Exception):
    """A call to Meta failed. `retry` is True for a network problem or a 5xx (worth trying again);
    `message` is safe to store and show (never contains the token)."""

    def __init__(self, message: str, *, retry: bool = False):
        super().__init__(message)
        self.message = message
        self.retry = retry


def is_configured() -> bool:
    return bool(settings.WA_TOKEN and settings.WA_PHONE_NUMBER_ID)


def _request(method: str, url: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Authorization", f"Bearer {settings.WA_TOKEN}")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            return json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        reason = _error_text(error)
        raise WhatsAppError(reason, retry=error.code >= 500 or error.code == 429) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise WhatsAppError("Could not reach WhatsApp.", retry=True) from None
    except ValueError:
        raise WhatsAppError("WhatsApp sent an unreadable answer.", retry=True) from None


def _error_text(error: urllib.error.HTTPError) -> str:
    try:
        body = json.loads(error.read().decode("utf-8"))
        info = body.get("error", {})
        text = info.get("error_user_msg") or info.get("message") or ""
        code = info.get("code")
        return f"WhatsApp refused it ({code}): {text}"[:280]
    except Exception:  # noqa: BLE001 - an unreadable error body still gives a usable message
        return f"WhatsApp refused it (HTTP {error.code})."


def post_json(url: str, payload: dict) -> dict:
    return _request("POST", url, payload)


def get_json(url: str) -> dict:
    return _request("GET", url)


def _text_param(value: str) -> dict:
    # Template parameters can't hold new lines, tabs or runs of spaces.
    return {"type": "text", "text": " ".join(str(value).split())[:60] or "-"}


def send_bill_message(*, to: str, business_name: str, number: str, amount: str, token: str) -> str:
    """Sends the ek_bill template. `to` is 91XXXXXXXXXX. Returns Meta's message id."""
    if not is_configured():
        raise WhatsAppError("WhatsApp is not set up on the server.")
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "template",
        "template": {
            "name": TEMPLATE_NAME,
            "language": {"code": "en"},
            "components": [
                {
                    "type": "body",
                    "parameters": [
                        _text_param(business_name),
                        _text_param(number),
                        _text_param(amount),
                    ],
                },
                {
                    "type": "button",
                    "sub_type": "url",
                    "index": "0",
                    "parameters": [{"type": "text", "text": token}],
                },
            ],
        },
    }
    answer = post_json(f"{GRAPH}/{settings.WA_PHONE_NUMBER_ID}/messages", payload)
    messages = answer.get("messages") or []
    if not messages or not messages[0].get("id"):
        raise WhatsAppError("WhatsApp did not accept the message.")
    return str(messages[0]["id"])


def template_definition() -> dict:
    return {
        "name": TEMPLATE_NAME,
        "language": "en",
        "category": "UTILITY",
        "components": [
            {
                "type": "BODY",
                "text": BODY_TEXT,
                "example": {"body_text": [["The Barn", "INV-0001", "450"]]},
            },
            {
                "type": "BUTTONS",
                "buttons": [
                    {
                        "type": "URL",
                        "text": "View bill",
                        "url": BILL_URL_BASE + "{{1}}",
                        "example": [BILL_URL_BASE + "Qk3vT9exampletoken"],
                    }
                ],
            },
        ],
    }


def submit_template() -> dict:
    if not (settings.WA_TOKEN and settings.WA_WABA_ID):
        raise WhatsAppError("Set WA_TOKEN and WA_WABA_ID first.")
    return post_json(f"{GRAPH}/{settings.WA_WABA_ID}/message_templates", template_definition())


def template_status() -> list[dict]:
    if not (settings.WA_TOKEN and settings.WA_WABA_ID):
        raise WhatsAppError("Set WA_TOKEN and WA_WABA_ID first.")
    answer = get_json(
        f"{GRAPH}/{settings.WA_WABA_ID}/message_templates?name={TEMPLATE_NAME}"
        "&fields=name,status,category,language,rejected_reason"
    )
    return answer.get("data", [])
