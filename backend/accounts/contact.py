"""The ONE phone and email rule for the whole app (mirrored by mobile/src/forms/contact.ts).

Mobile: Indian, digits only. Spaces, dashes and brackets are stripped, and a leading +91, 91 (on 12
digits) or 0 (on 11 digits) is dropped, so "+91 98450 12345" is 9845012345. Exactly 10 digits, the
first 6 to 9.

Email: trimmed, no spaces, exactly one @, a dot in the domain, at most 254 characters; saved in
lower case.

Existing stored values are never re-checked here: login accepts what is stored, and only a value
that is being SET goes through these."""

import re

from rest_framework import serializers

MOBILE_MESSAGE = "Enter a valid 10-digit mobile number"
EMAIL_MESSAGE = "Enter a valid email address"

_MOBILE = re.compile(r"^[6-9][0-9]{9}$")
_EMAIL_LOCAL = re.compile(r"^[^\s@]+$")
_EMAIL_DOMAIN = re.compile(r"^[^\s@.]+(\.[^\s@.]+)+$")
EMAIL_MAX = 254


def clean_mobile(raw) -> str | None:
    """The 10 digits, or None when `raw` is not a valid Indian mobile number."""
    digits = re.sub(r"[\s\-()]", "", str(raw or ""))
    if digits.startswith("+91"):
        digits = digits[3:]
    elif len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits if _MOBILE.match(digits) else None


def clean_email(raw) -> str | None:
    """The trimmed, lower-case address, or None when it is not valid."""
    value = str(raw or "").strip().lower()
    if not value or len(value) > EMAIL_MAX or value.count("@") != 1:
        return None
    local, domain = value.split("@")
    if not _EMAIL_LOCAL.match(local) or not _EMAIL_DOMAIN.match(domain):
        return None
    return value


class MobileField(serializers.CharField):
    """A mobile number sent in any common way, saved as the 10 digits."""

    def __init__(self, **kwargs):
        kwargs.setdefault("max_length", 30)
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        text = super().to_internal_value(data)
        cleaned = clean_mobile(text)
        if cleaned is None:
            raise serializers.ValidationError(MOBILE_MESSAGE)
        return cleaned


class EmailAddressField(serializers.CharField):
    """An optional email address, saved lower-case."""

    def __init__(self, **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("allow_blank", True)
        kwargs.setdefault("max_length", EMAIL_MAX)
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        text = super().to_internal_value(data)
        if text == "":
            return ""
        cleaned = clean_email(text)
        if cleaned is None:
            raise serializers.ValidationError(EMAIL_MESSAGE)
        return cleaned
