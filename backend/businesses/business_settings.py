from decimal import Decimal

from django.conf import settings as django_settings
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.log import jsonable, log_action

from .access import owner_access_or_403
from .models import Business, BusinessSettings
from .permissions import require_permission
from .plans import PlanLimitReached, require_feature, whatsapp_bill_limit

KITCHEN_SWITCHES = ("kitchen_tokens_enabled", "open_orders_enabled")

FIELDS = (
    "day_starts_hour",
    "count_deadline_hour",
    "closing_count_hour",
    "target_cost_pct",
    "wastage_alert_pct",
    "rate_creep_pct",
    "gap_alert_pct",
    "expiry_warn_days",
    "kitchen_tokens_enabled",
    "open_orders_enabled",
    "default_order_mode",
    "show_token_on_bill",
    "guest_tabs_enabled",
    "whatsapp_auto_bills",
    "wait_amber_minutes",
    "wait_red_minutes",
    "weekly_count_day",
    "count_mode",
    "managers_edit_menu",
    "spot_checks_enabled",
    "spot_check_items",
    "spot_checks_per_day",
)


def defaults_for_new_business() -> dict:
    """Used when a Business (and its one-row BusinessSettings) is created."""
    return dict(django_settings.BUSINESS_SETTINGS_DEFAULTS)


def _range(field: str) -> tuple[int, int]:
    return django_settings.BUSINESS_SETTINGS_RANGES[field]


class BusinessSettingsSerializer(serializers.ModelSerializer):
    # Declared explicitly (not left to ModelSerializer's auto-generated fields) so the valid range
    # for each one comes from settings.BUSINESS_SETTINGS_RANGES, the same source of truth the report
    # and defaults_for_new_business() use, rather than being hardcoded a second time here.
    day_starts_hour = serializers.IntegerField(
        min_value=_range("day_starts_hour")[0], max_value=_range("day_starts_hour")[1]
    )
    count_deadline_hour = serializers.IntegerField(
        min_value=_range("count_deadline_hour")[0], max_value=_range("count_deadline_hour")[1]
    )
    closing_count_hour = serializers.IntegerField(
        min_value=_range("closing_count_hour")[0], max_value=_range("closing_count_hour")[1]
    )
    target_cost_pct = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=Decimal(_range("target_cost_pct")[0]),
        max_value=Decimal(_range("target_cost_pct")[1]),
    )
    wastage_alert_pct = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=Decimal(_range("wastage_alert_pct")[0]),
        max_value=Decimal(_range("wastage_alert_pct")[1]),
    )
    rate_creep_pct = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=Decimal(_range("rate_creep_pct")[0]),
        max_value=Decimal(_range("rate_creep_pct")[1]),
    )
    gap_alert_pct = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=Decimal(_range("gap_alert_pct")[0]),
        max_value=Decimal(_range("gap_alert_pct")[1]),
    )
    expiry_warn_days = serializers.IntegerField(
        min_value=_range("expiry_warn_days")[0], max_value=_range("expiry_warn_days")[1]
    )

    wait_amber_minutes = serializers.IntegerField(min_value=1, max_value=240)
    wait_red_minutes = serializers.IntegerField(min_value=1, max_value=240)
    weekly_count_day = serializers.IntegerField(min_value=0, max_value=6)
    count_mode = serializers.ChoiceField(choices=["full", "short"])
    spot_check_items = serializers.IntegerField(min_value=3, max_value=5)
    spot_checks_per_day = serializers.IntegerField(min_value=1, max_value=3)

    def validate(self, attrs):
        current = self.instance
        amber = attrs.get("wait_amber_minutes", getattr(current, "wait_amber_minutes", None))
        red = attrs.get("wait_red_minutes", getattr(current, "wait_red_minutes", None))
        if amber is not None and red is not None and red <= amber:
            raise serializers.ValidationError({"wait_red_minutes": "Red must be later than amber."})
        return attrs

    whatsapp_available = serializers.SerializerMethodField()

    def get_whatsapp_available(self, obj) -> bool:
        return whatsapp_bill_limit(obj.business) > 0

    class Meta:
        model = BusinessSettings
        fields = (*FIELDS, "whatsapp_available")
        read_only_fields = ("whatsapp_available",)


class BusinessSettingsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "settings.manage")
        return Response(BusinessSettingsSerializer(business.settings).data)

    def patch(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        # The Guest tabs switch alone can also be changed by a Manager.
        only_tabs = set(request.data.keys()) == {"guest_tabs_enabled"}
        require_permission(
            business, request.user, "tabs.manage" if only_tabs else "settings.manage"
        )

        settings_row = business.settings
        serializer = BusinessSettingsSerializer(settings_row, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        # Pricing step 1: turning the Kitchen add-on on needs a plan that includes it (turning it off
        # always works, and a saved switch stays as it is after a downgrade).
        if any(serializer.validated_data.get(f) for f in KITCHEN_SWITCHES):
            require_feature(business, "kitchen", "Kitchen tokens, Floor and tables")
        # Automatic WhatsApp bills: the Owner's switch, and only on a plan that includes it.
        if "whatsapp_auto_bills" in serializer.validated_data:
            owner_access_or_403(business, request.user)
            if serializer.validated_data["whatsapp_auto_bills"] and not whatsapp_bill_limit(
                business
            ):
                raise PlanLimitReached(
                    "Automatic WhatsApp bills aren't included in your plan. Talk to sales."
                )
        changed = list(serializer.validated_data.keys())
        before = {f: jsonable(getattr(settings_row, f)) for f in changed}
        serializer.save()
        after = {f: jsonable(getattr(settings_row, f)) for f in changed}
        log_action(
            user=request.user,
            action="business_settings.update",
            business=business,
            before=before,
            after=after,
        )
        return Response(serializer.data)
