"""Step 6a: the business's tables, set up once by the Owner. Same Kitchen-tokens-off 403 as every
other order endpoint. Tables are deactivated, never deleted."""

from django.db import IntegrityError, transaction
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
from .models import DiningTable
from .views import _require_kitchen_on

NAME_MAX = 30
MAX_TABLES = 100
MAX_GENERATE = 100
PREFIX_MAX = 24
DUPLICATE = "A table with this name already exists."


def serialize_table(table: DiningTable) -> dict:
    return {
        "id": table.id,
        "name": table.name,
        "sort_order": table.sort_order,
        "is_active": table.is_active,
    }


def _clean_name(raw) -> str:
    name = " ".join(str(raw or "").split())
    if not name:
        raise OrderRuleError("Enter a name for the table.")
    if len(name) > NAME_MAX:
        raise OrderRuleError(f"Keep the table name to {NAME_MAX} characters or fewer.")
    return name


def _active_count(business: Business) -> int:
    return DiningTable.objects.filter(business=business, is_active=True).count()


def _next_sort(business: Business) -> int:
    top = DiningTable.objects.filter(business=business).aggregate(m=Max("sort_order"))["m"]
    return 0 if top is None else top + 1


class DiningTableListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        access = access_or_403(business, request.user)
        if not {"sales.create", "kitchen.use", "orders.open"} & permissions_for(access):
            raise PermissionDenied()
        _require_kitchen_on(business)
        tables = DiningTable.objects.filter(business=business, is_active=True)
        return Response([serialize_table(t) for t in tables])

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "settings.manage")
        _require_kitchen_on(business)
        data = request.data
        with transaction.atomic():
            if data.get("name") not in (None, ""):
                names = [_clean_name(data.get("name"))]
                many = False
            else:
                try:
                    count = int(data.get("count"))
                except (TypeError, ValueError):
                    raise OrderRuleError("Enter how many tables to add.") from None
                if not 1 <= count <= MAX_GENERATE:
                    raise OrderRuleError(f"Add between 1 and {MAX_GENERATE} tables at a time.")
                prefix = " ".join(str(data.get("prefix") or "Table").split())
                if len(prefix) > PREFIX_MAX:
                    raise OrderRuleError("Keep the prefix shorter.")
                names = [f"{prefix} {n}" for n in range(1, count + 1)]
                if any(len(name) > NAME_MAX for name in names):
                    raise OrderRuleError("Keep the prefix shorter.")
                many = True

            taken = {
                name.lower()
                for name in DiningTable.objects.filter(business=business).values_list(
                    "name", flat=True
                )
            }
            fresh = [name for name in names if name.lower() not in taken]
            skipped = len(names) - len(fresh)
            if not many and skipped:
                raise OrderRuleError(DUPLICATE)
            if _active_count(business) + len(fresh) > MAX_TABLES:
                raise OrderRuleError(f"You can have up to {MAX_TABLES} tables.")
            order = _next_sort(business)
            try:
                created = DiningTable.objects.bulk_create(
                    [
                        DiningTable(business=business, name=name, sort_order=order + i)
                        for i, name in enumerate(fresh)
                    ]
                )
            except IntegrityError:
                raise OrderRuleError(DUPLICATE) from None
            log_action(
                user=request.user,
                action="tables.add",
                business=business,
                added=len(created),
                skipped=skipped,
            )
        tables = DiningTable.objects.filter(business=business, is_active=True)
        return Response(
            {
                "added": len(created),
                "skipped": skipped,
                "tables": [serialize_table(t) for t in tables],
            },
            status=201,
        )


class DiningTableDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, business_id, table_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "settings.manage")
        _require_kitchen_on(business)
        table = get_object_or_404(DiningTable, id=table_id, business=business)
        data = request.data
        fields = []
        if "name" in data:
            name = _clean_name(data.get("name"))
            clash = (
                DiningTable.objects.filter(business=business)
                .annotate(lower=Lower("name"))
                .filter(lower=name.lower())
                .exclude(id=table.id)
                .exists()
            )
            if clash:
                raise OrderRuleError(DUPLICATE)
            table.name = name
            fields.append("name")
        if "sort_order" in data:
            try:
                table.sort_order = int(data["sort_order"])
            except (TypeError, ValueError):
                raise OrderRuleError("Use a whole number for the position.") from None
            if table.sort_order < 0:
                raise OrderRuleError("Use a whole number for the position.")
            fields.append("sort_order")
        if "is_active" in data:
            if not isinstance(data["is_active"], bool):
                raise OrderRuleError("Choose active or removed.")
            if data["is_active"] and not table.is_active and _active_count(business) >= MAX_TABLES:
                raise OrderRuleError(f"You can have up to {MAX_TABLES} tables.")
            table.is_active = data["is_active"]
            fields.append("is_active")
        if fields:
            table.save(update_fields=fields)
            log_action(
                user=request.user,
                action="tables.update",
                business=business,
                table_id=table.id,
                fields=fields,
            )
        return Response(serialize_table(table))
