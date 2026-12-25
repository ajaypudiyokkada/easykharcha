"""Counts setup: the daily list (C1) and the storage areas (C2). Owner and Manager (`stockitems.manage`)."""

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.log import log_action
from businesses.models import Business
from businesses.permissions import require_permission

from .count_lists import mark_daily_list_edited, suggest_daily_items
from .models import CountFrequency, StockItem, StorageArea
from .storage_areas import OTHER, assign_missing_areas


def _gate(request, business_id) -> Business:
    business = get_object_or_404(Business, id=business_id)
    require_permission(business, request.user, "stockitems.manage")
    return business


def _gate_settings(request, business_id) -> Business:
    """The daily-items picker also switches the counting mode, so it stays with the owner even when
    Managers may edit the menu."""
    business = get_object_or_404(Business, id=business_id)
    require_permission(business, request.user, "settings.manage")
    return business


def _area_rows(business):
    return [
        {"id": a.id, "name": a.name, "order": a.order, "items": a.items.filter(active=True).count()}
        for a in business.storage_areas.order_by("order", "id")
    ]


class DailyCountItemsView(APIView):
    """GET returns every active item with whether it is on the daily list now, plus EK's suggestion
    (`suggested_ids`) for the picker to pre-tick; nothing is saved.
    POST {"daily_ids": [...]} saves exactly those items as daily and every other active item as weekly,
    and switches the business to the short daily list (count_mode "short") in the same save. Choosing
    "A short daily list" in settings changes nothing until this is saved."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = _gate_settings(request, business_id)
        return Response(
            {
                "suggested_ids": suggest_daily_items(business),
                "saved_by_owner": bool(business.settings.daily_list_edited_at),
            }
        )

    def post(self, request, business_id):
        business = _gate_settings(request, business_id)
        ids = request.data.get("daily_ids")
        if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
            raise ValidationError({"daily_ids": "Send the items to count every day."})
        owned = set(business.stock_items.filter(id__in=ids).values_list("id", flat=True))
        with transaction.atomic():
            business.stock_items.filter(active=True).update(count_frequency=CountFrequency.WEEKLY)
            StockItem.objects.filter(id__in=owned).update(count_frequency=CountFrequency.DAILY)
            mark_daily_list_edited(business)
            settings = business.settings
            settings.count_mode = "short"
            settings.save(update_fields=["count_mode"])
        log_action(
            user=request.user, action="count_list.update", business=business, daily=len(owned)
        )
        return Response({"daily": len(owned)})


class StorageAreaListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = _gate(request, business_id)
        assign_missing_areas(business)
        return Response({"areas": _area_rows(business)})

    def post(self, request, business_id):
        business = _gate(request, business_id)
        name = str(request.data.get("name") or "").strip()[:40]
        if not name:
            raise ValidationError({"name": "Enter a name."})
        if business.storage_areas.filter(name__iexact=name).exists():
            raise ValidationError({"name": "You already have a shelf with this name."})
        last = business.storage_areas.order_by("-order").first()
        StorageArea.objects.create(
            business=business, name=name, order=(last.order + 1) if last else 0
        )
        return Response({"areas": _area_rows(business)}, status=201)


class StorageAreaDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, business_id, area_id):
        business = _gate(request, business_id)
        area = get_object_or_404(business.storage_areas, id=area_id)
        name = str(request.data.get("name") or "").strip()[:40]
        if not name:
            raise ValidationError({"name": "Enter a name."})
        if business.storage_areas.exclude(id=area.id).filter(name__iexact=name).exists():
            raise ValidationError({"name": "You already have a shelf with this name."})
        area.name = name
        area.save(update_fields=["name"])
        return Response({"areas": _area_rows(business)})

    def delete(self, request, business_id, area_id):
        """Items on a deleted shelf move to Other (made again if it is gone)."""
        business = _gate(request, business_id)
        area = get_object_or_404(business.storage_areas, id=area_id)
        if area.name.lower() == OTHER.lower():
            raise ValidationError({"area": "The Other shelf stays: it catches everything else."})
        other = business.storage_areas.filter(
            name__iexact=OTHER
        ).first() or StorageArea.objects.create(business=business, name=OTHER, order=999)
        area.items.update(storage_area=other)
        area.delete()
        return Response({"areas": _area_rows(business)})


class StorageAreaOrderView(APIView):
    """POST {"ids": [...]}: the walking order of the shelves."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = _gate(request, business_id)
        ids = request.data.get("ids")
        mine = {a.id: a for a in business.storage_areas.all()}
        if not isinstance(ids, list) or set(ids) != set(mine) or len(ids) != len(mine):
            raise ValidationError({"ids": "Send every shelf once, in the order to walk them."})
        with transaction.atomic():
            for order, area_id in enumerate(ids):
                StorageArea.objects.filter(id=area_id).update(order=order)
        return Response({"areas": _area_rows(business)})


class StockItemsStorageAreaView(APIView):
    """POST {"ids": [...], "area": id}: put several items on one shelf."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = _gate(request, business_id)
        ids = request.data.get("ids")
        if not isinstance(ids, list) or not ids or not all(isinstance(i, int) for i in ids):
            raise ValidationError({"ids": "Choose the items."})
        area = get_object_or_404(business.storage_areas, id=request.data.get("area"))
        moved = business.stock_items.filter(id__in=ids).update(
            storage_area=area, storage_area_by_owner=True
        )
        return Response({"moved": moved, "areas": _area_rows(business)})
