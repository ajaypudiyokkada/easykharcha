"""C4 spot checks over HTTP: the check that is due now (GET) and saving it (POST). Counters see only
the item, its shelf, an empty input and the unit: no starting value and no last count."""

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.log import log_action
from businesses.models import Business
from businesses.permissions import require_permission
from stock.storage_areas import assign_missing_areas
from stock.units import UnitEntryError, convert_entry_quantity

from .models import CountLine, CountLineState, CountType, SpotCheck, StockCount
from .serializers import CountLineRowSerializer
from .spot import current_check


def _payload(business, check: SpotCheck) -> dict:
    assign_missing_areas(business)  # a shelf name on every row, even before the first count
    items = {
        i.id: i
        for i in business.stock_items.filter(id__in=check.item_ids).select_related("storage_area")
    }
    return {
        "id": check.id,
        "number": check.number,
        "expires_at": check.expires_at.isoformat(),
        "items": [
            {
                "id": item.id,
                "name": item.name,
                "unit": item.unit,
                "unit_family": item.unit_family,
                "pack_size_base_qty": item.pack_size_base_qty,
                "pack_name": item.pack_name,
                "area": item.storage_area.name if item.storage_area_id else "",
            }
            for item_id in check.item_ids
            if (item := items.get(item_id))
        ],
    }


class SpotCheckView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "counts.create")
        enabled = business.settings.spot_checks_enabled
        check = current_check(business) if enabled else None
        return Response({"enabled": enabled, "check": _payload(business, check) if check else None})

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "counts.create")
        check = get_object_or_404(SpotCheck, id=request.data.get("check_id"), business=business)
        now = timezone.now()
        if check.count_id is not None:
            raise ValidationError({"check_id": "This spot check is already done."})
        if check.expires_at <= now:
            raise ValidationError({"check_id": "This spot check has expired."})
        raw = request.data.get("lines")
        if not isinstance(raw, list):
            raise ValidationError({"lines": "Count every item."})

        items = {i.id: i for i in business.stock_items.filter(id__in=check.item_ids)}
        cleaned = {}
        for number, row in enumerate(raw, start=1):
            serializer = CountLineRowSerializer(data={**row, "state": CountLineState.COUNTED})
            if not serializer.is_valid():
                raise ValidationError({"lines": f"Row {number}: check the amount."})
            data = serializer.validated_data
            item = items.get(data["stock_item"])
            if item is None or item.id in cleaned or data.get("counted_qty") is None:
                raise ValidationError(
                    {"lines": f"Row {number}: count each item on the check once."}
                )
            try:
                cleaned[item.id] = convert_entry_quantity(
                    data["counted_qty"], data.get("entry_unit"), item
                )
            except UnitEntryError as exc:
                raise ValidationError({"lines": str(exc)}) from exc
        if set(cleaned) != set(check.item_ids) & set(items):
            raise ValidationError({"lines": "Count every item on the check."})

        with transaction.atomic():
            count = StockCount.objects.create(
                business=business,
                count_type=CountType.SPOT,
                business_date=check.business_date,
                counted_by=request.user,
                deadline_at=check.expires_at,
            )
            CountLine.objects.bulk_create(
                CountLine(
                    count=count,
                    stock_item=items[item_id],
                    counted_qty=qty,
                    state=CountLineState.COUNTED,
                )
                for item_id, qty in cleaned.items()
            )
            check.count = count
            check.save(update_fields=["count"])
        log_action(
            user=request.user,
            action="count.spot",
            business=business,
            count_id=count.id,
            items=len(cleaned),
        )
        return Response({"count_id": count.id}, status=201)
