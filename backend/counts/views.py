from datetime import datetime, time, timedelta
from decimal import Decimal
from urllib.parse import quote
from zoneinfo import ZoneInfo

from django.db.models import F, Sum
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from alerts.service import open_alerts
from audit.log import log_action
from businesses.access import owner_access_or_403
from businesses.models import Access, Business
from businesses.permissions import access_or_403, permissions_for, require_permission
from countimport.models import StockCountImport
from invoices.images import absolute_path
from stock.storage_areas import assign_missing_areas
from wastage.models import WastageEntry

from .business_day import business_date_for
from .count_list import LIST_FULL, list_info
from .fix import check_fixable, fix_lines
from .gap import lines_with_gap
from .models import CountLine, CountLineState, CountType, OpeningSkip, StockCount
from .moved import moved_since
from .prefill import count_prefill
from .serializers import CountCreateSerializer, StockCountSerializer
from .service import clean_idempotency_key, create_count
from .today_status import status_for


class SheetPhotoMissing(APIException):
    status_code = 404
    default_detail = "This count has no sheet photo."
    default_code = "NO_PHOTO"


class SheetPhotoRemoved(APIException):
    status_code = 404
    default_detail = "This sheet photo was removed."
    default_code = "PHOTO_REMOVED"


def _sheet_image(count):
    """The stored photo of the sheet this count was imported from, or None (manual / Excel counts)."""
    imp = (
        StockCountImport.objects.filter(confirmed_count=count, image__isnull=False)
        .select_related("image")
        .first()
    )
    return imp.image if imp else None


def photo_state(image) -> str:
    if image is None:
        return "none"
    return "removed" if image.removed_at is not None else "available"


class CountFormView(APIView):
    """The blind form: active stock items with id, name, unit and the unit-conversion fields
    (unit_family, pack_size_base_qty) QuantityInput needs to offer kg/L/tonne/pack entry units.
    Nothing else — no last count, no expected, no prices, no usual values — enforced here by simply
    never selecting those fields, not by hiding them client-side."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        access = require_permission(business, request.user, "counts.create")

        count_type = request.query_params.get("type")
        if count_type not in (CountType.OPENING, CountType.CLOSING):
            raise ValidationError({"type": "Choose opening or closing."})

        assign_missing_areas(
            business
        )  # a new item gets its guessed shelf the first time it is counted
        areas = [
            {"id": a.id, "name": a.name, "order": a.order}
            for a in business.storage_areas.order_by("order", "id")
        ]
        items = list(
            business.stock_items.filter(active=True)
            .order_by("name")
            .values(
                "id",
                "name",
                "unit",
                "unit_family",
                "pack_size_base_qty",
                "pack_name",
                "group",
                "count_frequency",
                "storage_area_id",
            )
        )
        # The category is only for grouping rows. A person who can review counts (Owner, Manager)
        # also gets the item's last counted quantity as a quiet hint; a counter (Head chef, Helper)
        # still never sees it, so a staff count stays blind.
        sees_last = "counts.review" in permissions_for(access)
        for item in items:
            item["last_qty"] = None
        if sees_last and items:
            wanted = {item["id"]: item for item in items}
            lines = (
                CountLine.objects.filter(
                    stock_item_id__in=wanted,
                    state=CountLineState.COUNTED,
                    counted_qty__isnull=False,
                )
                .order_by("-count__submitted_at", "-id")
                .values("stock_item_id", "counted_qty")
            )
            seen: set[int] = set()
            for line in lines:
                if line["stock_item_id"] in seen:
                    continue
                seen.add(line["stock_item_id"])
                wanted[line["stock_item_id"]]["last_qty"] = format(
                    line["counted_qty"].normalize(), "f"
                )

        # Every count form starts from the previous physical count, minus wastage since (anyone who
        # can count sees it). Sales and purchases never appear here: expected stock is the owner's.
        prefill_info = None
        prefill = count_prefill(
            business, count_type, business_date_for(business), [i["id"] for i in items]
        )
        for item in items:
            row = prefill.rows[item["id"]] if prefill else None
            item["prefill_qty"] = (
                format(row.quantity.normalize(), "f") if row and row.quantity is not None else None
            )
            item["prefill_wastage"] = (
                format(row.wastage.normalize(), "f") if row and row.wastage else None
            )
            item["prefill_source"] = row.source if row else None
        # C3: what moved since each row's own source count (sold, bought, wasted), so the form can show
        # those first and fold the rest into "Same as before".
        since = {
            item["id"]: datetime.fromisoformat(item["prefill_source"]["submitted_at"])
            if item["prefill_source"]
            else None
            for item in items
        }
        moved = moved_since(business, items, since)
        for item in items:
            item["moved"] = moved.get(item["id"])
        if prefill is not None:
            source = prefill.source
            prefill_info = {
                "source_count_id": source.id if source else None,
                "source_type": source.count_type if source else None,
                "source_at": source.submitted_at.isoformat() if source else None,
                "source_by": (source.counted_by.name if source and source.counted_by else ""),
            }
        business_date = business_date_for(business)
        daily = sum(1 for i in items if i["count_frequency"] == "daily")
        return Response(
            {
                "items": items,
                "prefill": prefill_info,
                "areas": areas,
                "list": list_info(business, business_date, daily, len(items)),
            }
        )


class CountListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "counts.review")

        business_date = request.query_params.get("date") or business_date_for(business).isoformat()
        counts = (
            StockCount.objects.filter(business=business, business_date=business_date)
            .select_related("counted_by")
            .prefetch_related("lines")
        )

        results = []
        for count in counts:
            lines = list(count.lines.all())
            results.append(
                {
                    **StockCountSerializer(count).data,
                    "items_counted": sum(
                        1 for line in lines if line.state == CountLineState.COUNTED
                    ),
                    "items_skipped": sum(
                        1 for line in lines if line.state == CountLineState.SKIPPED
                    ),
                    "items_not_sure": sum(
                        1 for line in lines if line.state == CountLineState.NOT_SURE
                    ),
                    "flagged_gaps": sum(
                        1 for line in lines_with_gap(business, count) if line["flagged"]
                    ),
                }
            )
        return Response(results)

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "counts.create")

        header = CountCreateSerializer(data=request.data)
        header.is_valid(raise_exception=True)
        if header.validated_data["type"] == CountType.SPOT:
            raise ValidationError({"type": "A spot check is saved from its own screen."})
        result = create_count(
            business,
            request.user,
            count_type=header.validated_data["type"],
            raw_lines=request.data.get("lines"),
            confirm_ids=set(header.validated_data["confirm_ids"]),
            count_date=header.validated_data.get("count_date"),
            idempotency_key=clean_idempotency_key(header.validated_data.get("idempotency_key")),
            close_early=request.data.get("close_early") is True,
            count_list=request.data.get("list") or LIST_FULL,
        )
        return Response(
            {**StockCountSerializer(result.count).data, "date_is_old": result.date_is_old},
            status=201 if result.created else 200,
        )


class CountHistoryView(APIView):
    """Every count of the business, newest first, across all dates (the "latest count" list at
    counts/ is unchanged)."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "counts.review")
        counts = list(
            StockCount.objects.filter(business=business)
            .prefetch_related("lines")
            .order_by("-business_date", "-id")
        )
        images = {
            imp.confirmed_count_id: imp.image
            for imp in StockCountImport.objects.filter(
                business=business, confirmed_count__isnull=False, image__isnull=False
            ).select_related("image")
        }
        results = []
        for count in counts:
            lines = list(count.lines.all())
            state = photo_state(images.get(count.id))
            results.append(
                {
                    "id": count.id,
                    "count_type": count.count_type,
                    "business_date": count.business_date,
                    "source": count.source,
                    "partly_saved": count.partly_saved,
                    "items_counted": sum(1 for x in lines if x.state == CountLineState.COUNTED),
                    "items_skipped": sum(1 for x in lines if x.state == CountLineState.SKIPPED),
                    "has_photo": state == "available",
                    "photo_removed": state == "removed",
                }
            )
        return Response(results)


class CountSheetPhotoView(APIView):
    """Streams the photo a count was imported from (Owner/Manager of this business only, through
    Django, never /media, uncached)."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id, count_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "counts.review")
        count = get_object_or_404(StockCount, id=count_id, business=business)
        image = _sheet_image(count)
        if image is None:
            raise SheetPhotoMissing()
        if image.removed_at is not None:
            raise SheetPhotoRemoved()
        try:
            handle = absolute_path(image).open("rb")
        except (FileNotFoundError, ValueError, OSError):
            raise SheetPhotoRemoved() from None
        response = FileResponse(handle, content_type="image/jpeg")
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class CountDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id, count_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "counts.review")
        count = get_object_or_404(
            StockCount.objects.select_related("counted_by"), id=count_id, business=business
        )
        result_lines = lines_with_gap(business, count)

        # Step 14: a gap-flagged line surfaces first, then not-sure/confirmed-unusual, then the rest.
        def sort_key(line):
            if line["flagged"]:
                return 0
            if line["state"] == CountLineState.NOT_SURE or line["confirmed_unusual"]:
                return 1
            return 2

        result_lines.sort(key=sort_key)

        not_counted = list(
            count.lines.filter(state=CountLineState.SKIPPED)
            .select_related("stock_item")
            .order_by("stock_item__name")
        )
        return Response(
            {
                **StockCountSerializer(count).data,
                "photo_state": photo_state(_sheet_image(count)),
                "items_not_counted": [
                    {"stock_item": x.stock_item_id, "name": x.stock_item.name} for x in not_counted
                ],
                "lines": result_lines,
            }
        )


class CountLinesView(APIView):
    """Fix a number. GET: the lines of one of today's counts (for the owner or whoever did it). PATCH
    {lines: [{stock_item, counted_qty, entry_unit}], confirm_ids}: edit single lines, with the same
    unusual-value and big-drop checks as saving. Past days can't be edited."""

    permission_classes = [IsAuthenticated]

    def _count(self, request, business_id, count_id):
        business = get_object_or_404(Business, id=business_id)
        access = access_or_403(business, request.user)
        count = get_object_or_404(StockCount, id=count_id, business=business)
        check_fixable(business, request.user, count, access)
        return business, count

    def get(self, request, business_id, count_id):
        business, count = self._count(request, business_id, count_id)
        rows = [
            {
                "stock_item": line.stock_item_id,
                "name": line.stock_item.name,
                "unit": line.stock_item.unit,
                "unit_family": line.stock_item.unit_family,
                "pack_size_base_qty": line.stock_item.pack_size_base_qty,
                "pack_name": line.stock_item.pack_name,
                "state": line.state,
                "counted_qty": line.counted_qty,
            }
            for line in count.lines.select_related("stock_item").order_by("stock_item__name")
        ]
        return Response({"id": count.id, "count_type": count.count_type, "lines": rows})

    def patch(self, request, business_id, count_id):
        business, count = self._count(request, business_id, count_id)
        confirm_ids = {i for i in (request.data.get("confirm_ids") or []) if isinstance(i, int)}
        changed = fix_lines(
            business, request.user, count, request.data.get("lines"), confirm_ids, timezone.now()
        )
        return Response({"changed": changed})


class SkipOpeningView(APIView):
    """Owner only: "Skip opening today". The closing count may then be done without an opening count
    for this business day. The app asks the owner to confirm before calling this."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        owner_access_or_403(business, request.user)
        business_date = business_date_for(business)
        if StockCount.objects.filter(
            business=business, count_type=CountType.OPENING, business_date=business_date
        ).exists():
            raise ValidationError({"detail": "Today's opening count is already done."})
        _, created = OpeningSkip.objects.get_or_create(
            business=business, business_date=business_date, defaults={"skipped_by": request.user}
        )
        if created:
            log_action(
                user=request.user,
                action="count.skip_opening",
                business=business,
                business_date=business_date.isoformat(),
            )
        return Response({"skipped": True}, status=201 if created else 200)


class CountRemindView(APIView):
    """Owner only. Returns a prepared wa.me link and message — never the mobile number as its own
    field, even though the link itself necessarily embeds it (that's how a wa.me link works)."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        owner_access_or_403(business, request.user)

        count_type = request.data.get("type")
        if count_type not in CountType.values:
            raise ValidationError({"type": "Choose opening or closing."})
        user_id = request.data.get("user_id")
        access = (
            Access.objects.filter(business=business, user_id=user_id).select_related("user").first()
        )
        if access is None:
            raise Http404()

        name = access.user.name or "there"
        label = CountType(count_type).label.lower()
        message = (
            f"Hi {name}, the {label} stock count is still pending. Please complete it when you can."
        )
        wa_link = f"https://wa.me/91{access.user.mobile}?text={quote(message)}"

        log_action(
            user=request.user,
            action="count.remind",
            business=business,
            access_id=access.id,
            count_type=count_type,
        )
        return Response({"wa_link": wa_link, "message": message})


class TodayView(APIView):
    """One role-shaped snapshot of "today" — opening/closing count status (Step 23b's
    today_status.status_for), and how many wastage entries exist. No money anywhere in this
    response except wastage_value_today, and only for a role with wastage.view_value."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        access = access_or_403(business, request.user)
        permissions = permissions_for(access)

        now = timezone.now()
        today_status = status_for(business, now)
        business_date = today_status["business_date"]

        def day_bounds():
            # The business day itself runs day_starts_hour -> day_starts_hour, not midnight ->
            # midnight — business_date already accounts for the shift, so the window anchored to
            # it must too, or "today" wastage near midnight would land in the wrong bucket.
            tz = ZoneInfo(business.timezone)
            start = datetime.combine(
                business_date, time(hour=business.settings.day_starts_hour), tzinfo=tz
            )
            return start, start + timedelta(days=1)

        start, end = day_bounds()
        wastage_qs = WastageEntry.objects.filter(
            business=business, is_deleted=False, recorded_at__gte=start, recorded_at__lt=end
        )
        if "wastage.view_own" in permissions and "wastage.view_all" not in permissions:
            wastage_qs = wastage_qs.filter(recorded_by=request.user)

        data = {
            "opening": today_status["opening"],
            "closing": today_status["closing"],
            "next_action": today_status["next_action"],
            "is_first_count": today_status["is_first_count"],
            "wastage_entries_today": wastage_qs.count(),
        }

        # Today screen: the money value of today's wastage, only for a role that may see wastage values.
        if "wastage.view_value" in permissions:
            value = wastage_qs.filter(unit_cost_at_entry__isnull=False).aggregate(
                total=Sum(F("quantity") * F("unit_cost_at_entry"))
            )["total"]
            data["wastage_value_today"] = str((value or Decimal("0")).quantize(Decimal("0.01")))

        # Team-wide counted-item progress — gated separately from counts.create: Head chef can see
        # how the team as a whole is doing, Helper only ever sees their own task.
        if "counts.status" in permissions:
            counted_item_ids = set(
                CountLine.objects.filter(
                    count__business=business,
                    count__business_date=business_date,
                    state=CountLineState.COUNTED,
                ).values_list("stock_item_id", flat=True)
            )
            data["team_progress"] = {
                "counted": len(counted_item_ids),
                "total": business.stock_items.filter(active=True).count(),
            }

        # Step 15: Owner/Manager only, same as the Alerts screen itself.
        if "alerts.view" in permissions:
            data["alerts_count"] = len(open_alerts(business, access.role))

        return Response(data)


class CountsTodayStatusView(APIView):
    """Step 23b: the focused opening/closing status the Count screen drives itself from — no
    wastage/alerts/team numbers, no stock quantities, just locked/due/late/done and next_action.
    Open to counts.create or counts.review, the two permissions that between them cover every role
    that can ever see a count."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        access = access_or_403(business, request.user)
        if not permissions_for(access) & {"counts.create", "counts.review"}:
            raise PermissionDenied()

        return Response(status_for(business))
