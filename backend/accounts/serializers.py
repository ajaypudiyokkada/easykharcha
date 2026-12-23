from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from accounts.contact import EmailAddressField, MobileField, clean_mobile
from accounts.models import User
from businesses.gst import GSTIN_MESSAGE, clean_gstin
from businesses.types import active_type_keys


def validate_password_rules(password: str, mobile: str, name: str) -> None:
    """Shared with businesses/team.py — a Manager's temporary password follows the same policy a
    sign-up password does."""
    try:
        validate_password(password)
    except DjangoValidationError as exc:
        raise serializers.ValidationError({"password": exc.messages}) from exc
    if password == mobile or (name and password.lower() == name.strip().lower()):
        raise serializers.ValidationError(
            {"password": ["Password cannot be the same as your mobile number or name."]}
        )


class SignupSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    # Step F2: collected once, here, and used as the new Business's name — the onboarding wizard
    # never asks for it again (see accounts/views.py's SignupView and businesses/creation.py).
    business_name = serializers.CharField(max_length=120)
    mobile = MobileField()
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    email = EmailAddressField(default="")
    consent = serializers.BooleanField()
    # Step 89: optional business type and GST details at signup (all can be set later).
    business_type = serializers.CharField(
        max_length=32, required=False, allow_blank=True, default=""
    )
    gst_enabled = serializers.BooleanField(required=False, default=False)
    gst_registered_name = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    gstin = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    gst_composition = serializers.BooleanField(required=False, default=False)
    gst_specified_premises = serializers.BooleanField(required=False, default=False)
    utm_source = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    utm_medium = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    utm_campaign = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    # A/B test of the landing page: only "a" or "b" is kept, anything else becomes blank.
    signup_variant = serializers.CharField(
        max_length=20, required=False, allow_blank=True, default=""
    )
    # Which plan the signup link asked about (?plan=growth|pro): only a hint for sales.
    plan_interest = serializers.CharField(
        max_length=20, required=False, allow_blank=True, default=""
    )
    # Honeypot — hidden on the real form, so only a bot fills it in. The view checks this field
    # before anything else and short-circuits to a fake success; it is never saved anywhere.
    website = serializers.CharField(required=False, allow_blank=True, default="")

    def validate_plan_interest(self, value: str) -> str:
        value = value.strip().lower()
        return value if value in ("growth", "pro") else ""

    def validate_signup_variant(self, value: str) -> str:
        value = value.strip().lower()
        return value if value in ("a", "b") else ""

    def validate_consent(self, value: bool) -> bool:
        if not value:
            raise serializers.ValidationError("Consent is required.")
        return value

    def validate_business_type(self, value: str) -> str:
        if value and value not in active_type_keys():
            raise serializers.ValidationError("Choose one of the business types shown.")
        return value

    def validate(self, attrs: dict) -> dict:
        validate_password_rules(attrs["password"], attrs["mobile"], attrs.get("name", ""))
        if attrs.get("gst_enabled"):
            errors = {}
            gstin = clean_gstin(attrs.get("gstin"))
            if gstin is None:
                errors["gstin"] = GSTIN_MESSAGE
            if not attrs.get("gst_registered_name", "").strip():
                errors["gst_registered_name"] = "Enter the registered business name"
            if errors:
                raise serializers.ValidationError(errors)
            attrs["gstin"] = gstin
        return attrs


class LoginSerializer(serializers.Serializer):
    # Lenient on purpose: a pasted "+91 98450 12345" works, and anything stored in another shape
    # still goes through as typed (nobody is locked out by the stricter sign-up rule).
    mobile = serializers.CharField(max_length=30)
    secret = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate_mobile(self, value: str) -> str:
        return clean_mobile(value) or value.strip()


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField()


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("id", "name", "mobile", "email")
