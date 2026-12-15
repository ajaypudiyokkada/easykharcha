"""Floor areas ("Main", "1st floor", "Roof top"...) and where a table sits in an area's grid.
Same Kitchen-tokens-off 403 as every order endpoint. An area is deleted only while it has no tables;
the Owner sets them up in Orders & Kitchen settings."""

from django.db import transaction
from django.db.models import Max
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.log import log_action
from businesses.models import Business
from businesses.permissions import access_or_403, permissions_for, require_permission

from .exceptions import OrderRuleError
from .models import Area, DiningTable, TableShape
from .views import _require_kitchen_on

NAME_MAX = 30
MAX_AREAS = 12
GRID_COLUMNS = 6
MAX_ROW = 19
MAX_COL = 11
MAX_SEATS = 99
DUPLICATE = "An area with this name already exists."
TAKEN = "That spot is already used by another table."


def serialize_table(table: DiningTable) -> dict:
    return {
        "id": table.id,
        "name": table.name,
        "sort_order": table.sort_order,
        "is_active": table.is_active,
        "area": table.area_id,
        "row": table.row,
        "col": table.col,
        "seats": table.seats,
        "shape": table.shape,
    }


def serialize_area(area: Area, tables=None) -> dict:
    body = {"id": area.id, "name": area.name, "sort_order": area.sort_order}
    if tables is not None:
        body["tables"] = [serialize_table(t) for t in tables]
    return body


def clean_area_name(raw) -> str:
    name = " ".join(str(raw or "").split())
    if not name:
        raise OrderRuleError("Enter a name for the area.")
    if len(name) > NAME_MAX:
        raise OrderRuleError(f"Keep the area name to {NAME_MAX} characters or fewer.")
    return name


def ensure_default_area(business: Business) -> Area:
    """The business's first area, creating "Main" when it has none yet."""
    area = Area.objects.filter(business=business).first()
    if area is None:
        area = Area.objects.create(business=business, name="Main", sort_order=0)
    return area


def active_tables(area: Area):
    return DiningTable.objects.filter(area=area, is_active=True)


def next_free_cell(area: Area, taken: set | None = None) -> tuple[int, int]:
    """The first empty cell reading left to right, top to bottom."""
    used = taken if taken is not None else {(t.row, t.col) for t in active_tables(area)}
    for index in range((MAX_ROW + 1) * GRID_COLUMNS):
        cell = (index // GRID_COLUMNS, index % GRID_COLUMNS)
        if cell not in used:
            return cell
    raise OrderRuleError("This area is full. Add another area.")


def clean_cell(raw_row, raw_col) -> tuple[int, int]:
    try:
        row, col = int(raw_row), int(raw_col)
    except (TypeError, ValueError):
        raise OrderRuleError("Use whole numbers for the row and column.") from None
    if not (0 <= row <= MAX_ROW and 0 <= col <= MAX_COL):
        raise OrderRuleError(f"Use a row up to {MAX_ROW + 1} and a column up to {MAX_COL + 1}.")
    return row, col


def check_cell_free(area: Area, row: int, col: int, exclude_id: int | None = None) -> None:
    clash = active_tables(area).filter(row=row, col=col)
    if exclude_id is not None:
        clash = clash.exclude(id=exclude_id)
    if clash.exists():
        raise OrderRuleError(TAKEN)


def clean_seats(raw) -> int | None:
    if raw in (None, ""):
        return None
    try:
        seats = int(raw)
    except (TypeError, ValueError):
        raise OrderRuleError("Use a whole number of seats.") from None
    if not 1 <= seats <= MAX_SEATS:
        raise OrderRuleError(f"Seats can be 1 to {MAX_SEATS}.")
    return seats


def clean_shape(raw) -> str:
    if raw not in TableShape.values:
        raise OrderRuleError("Choose square or round.")
    return raw


def area_for(business: Business, raw) -> Area:
    try:
        area = Area.objects.filter(business=business, id=int(raw)).first()
    except (TypeError, ValueError):
        area = None
    if area is None:
        raise OrderRuleError("Choose an area from the list.")
    return area


class AreaListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        access = access_or_403(business, request.user)
        allowed = {"settings.manage", "sales.create", "kitchen.use", "orders.open", "floor.view"}
        if not allowed & permissions_for(access):
            raise PermissionDenied()
        _require_kitchen_on(business)
        if "settings.manage" in permissions_for(access):
            ensure_default_area(business)
        rows = [
            serialize_area(area, active_tables(area).order_by("row", "col", "id"))
            for area in Area.objects.filter(business=business)
        ]
        return Response(rows)

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "settings.manage")
        _require_kitchen_on(business)
        name = clean_area_name(request.data.get("name"))
        with transaction.atomic():
            if Area.objects.filter(business=business).count() >= MAX_AREAS:
                raise OrderRuleError(f"You can have up to {MAX_AREAS} areas.")
            if (
                Area.objects.filter(business=business)
                .annotate(lower=Lower("name"))
                .filter(lower=name.lower())
                .exists()
            ):
                raise OrderRuleError(DUPLICATE)
            top = Area.objects.filter(business=business).aggregate(m=Max("sort_order"))["m"]
            area = Area.objects.create(
                business=business, name=name, sort_order=0 if top is None else top + 1
            )
            log_action(user=request.user, action="areas.add", business=business, area_id=area.id)
        return Response(serialize_area(area, []), status=201)


class AreaDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def _area(self, request, business_id, area_id) -> tuple[Business, Area]:
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "settings.manage")
        _require_kitchen_on(business)
        return business, get_object_or_404(Area, id=area_id, business=business)

    def patch(self, request, business_id, area_id):
        business, area = self._area(request, business_id, area_id)
        data = request.data
        with transaction.atomic():
            if "name" in data:
                name = clean_area_name(data.get("name"))
                clash = (
                    Area.objects.filter(business=business)
                    .annotate(lower=Lower("name"))
                    .filter(lower=name.lower())
                    .exclude(id=area.id)
                    .exists()
                )
                if clash:
                    raise OrderRuleError(DUPLICATE)
                area.name = name
                area.save(update_fields=["name"])
            move = data.get("move")
            if move is not None:
                if move not in ("up", "down"):
                    raise OrderRuleError("Move an area up or down.")
                ordered = list(Area.objects.filter(business=business))
                at = ordered.index(next(a for a in ordered if a.id == area.id))
                to = at - 1 if move == "up" else at + 1
                if 0 <= to < len(ordered):
                    ordered[at], ordered[to] = ordered[to], ordered[at]
                for index, row in enumerate(ordered):
                    if row.sort_order != index:
                        Area.objects.filter(id=row.id).update(sort_order=index)
            log_action(user=request.user, action="areas.update", business=business, area_id=area.id)
        area.refresh_from_db()
        return Response(serialize_area(area))

    def delete(self, request, business_id, area_id):
        business, area = self._area(request, business_id, area_id)
        if active_tables(area).exists():
            raise OrderRuleError("Move or remove this area's tables before deleting it.")
        with transaction.atomic():
            DiningTable.objects.filter(area=area).update(area=None)
            area.delete()
            log_action(user=request.user, action="areas.delete", business=business)
        return Response(status=204)
