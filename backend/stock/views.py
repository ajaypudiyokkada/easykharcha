from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count, OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.log import jsonable, log_action
from businesses.access import owner_access_or_403
from businesses.models import Business
from businesses.permissions import (
    access_or_403,
    note_menu_edit_use,
    permissions_for,
    require_permission,
)
from businesses.plans import check_recipe_room
from counts.gap import unit_costs_for
from counts.models import CountLine, CountLineState
from purchases.models import Purchase, PurchaseLine
from purchases.serializers import PurchaseSerializer

from . import size_groups
from .bought import COUNT_FAMILY, make_bought, mark_many_bought, stock_item_for
from .consumables import guess_consumable
from .dish_delete import delete_dish, delete_unused_inactive, with_in_use
from .exceptions import (
    BaseInUse,
    BulkValidationError,
    ShortCodeTaken,
    StockItemHasHistory,
    StockItemInUse,
    StockItemUnitLocked,
    TooManyRows,
)
from .history import attach_history_reasons, history_reasons, reasons_sentence
from .low_stock import default_category_for, low_stock_rows
from .models import (
    Base,
    BaseIngredient,
    ItemKind,
    RecipeStatus,
    SellItem,
    SellItemBase,
    SellItemIngredient,
    StockItem,
)
from .on_hand import attach_on_hand
from .serializers import (
    LOW_STOCK_THRESHOLD_FIELDS,
    BaseCreateSerializer,
    BaseSerializer,
    BaseUpdateSerializer,
    BaseUsageLinkRowSerializer,
    MarkBoughtSerializer,
    SellItemCreateSerializer,
    SellItemRowSerializer,
    SellItemSerializer,
    SellItemUpdateSerializer,
    StockItemRowSerializer,
    StockItemSerializer,
    StockItemUpdateSerializer,
)
from .units import (
    UnitEntryError,
    convert_entry_quantity,
    display_price_per_major_unit,
    display_quantities,
    unit_family,
)

PRICE_HISTORY_POINTS = 12
RECENT_PURCHASES = 5


def _with_last_purchase_info(queryset):
    """Annotates each stock item with its latest (most recent, not-deleted) purchase line's unit
    price and purchase date — None for an item that's never been bought."""
    latest_line = PurchaseLine.objects.filter(
        stock_item=OuterRef("pk"), purchase__is_deleted=False
    ).order_by("-purchase__purchase_date_time", "-id")
    return queryset.annotate(
        last_unit_price=Subquery(latest_line.values("unit_price")[:1]),
        last_purchased_at=Subquery(latest_line.values("purchase__purchase_date_time")[:1]),
    )


def _with_last_count_info(queryset):
    """Annotates each stock item with its latest *counted* (not skipped) line's quantity and the
    count's submission time — None for an item that's never been counted. Deliberately no "on hand"
    estimate here — that needs usage math this step doesn't build yet."""
    latest_line = CountLine.objects.filter(
        stock_item=OuterRef("pk"), state=CountLineState.COUNTED
    ).order_by("-count__submitted_at", "-id")
    return queryset.annotate(
        last_counted_qty=Subquery(latest_line.values("counted_qty")[:1]),
        last_counted_at=Subquery(latest_line.values("count__submitted_at")[:1]),
    )


def _group_resolver(queryset) -> dict[str, str]:
    """Seeds a lowercase-group -> canonical-casing map from this business's existing rows (of this
    same item type) once per request. `_canonical_group` both reads *and writes* this same dict as
    it resolves each row, so two differently-cased spellings of a brand-new group *within the same
    bulk call* still fold together — querying the database per row wouldn't catch that, since
    nothing in the batch is actually saved until the loop finishes."""
    return {
        group.lower(): group
        for group in queryset.exclude(group="").values_list("group", flat=True).distinct()
    }


def _canonical_group(seen_groups: dict[str, str], typed_group: str) -> str:
    """Case-insensitive match against `seen_groups` (existing rows, plus every group already
    resolved earlier in this same request) — typing "dairy" when "Dairy" exists (on disk or
    earlier in this same batch) groups the item under the existing "Dairy" heading instead of
    splitting into a second, differently-cased one. Blank stays blank ("Ungrouped")."""
    if not typed_group:
        return ""
    canonical = seen_groups.setdefault(typed_group.lower(), typed_group)
    return canonical


def _row_errors_from(row_number: int, errors: dict) -> list[dict]:
    flattened = []
    for field, messages in errors.items():
        message = messages[0] if isinstance(messages, list) else messages
        flattened.append({"row": row_number, "field": field, "message": str(message)})
    return flattened


def _rows_from_request(request) -> list:
    rows = request.data.get("items")
    if not isinstance(rows, list) or not rows:
        raise ValidationError({"items": "Add at least one item."})
    if len(rows) > settings.MAX_BULK_ROWS:
        raise TooManyRows(settings.MAX_BULK_ROWS)
    return rows


class StockItemListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "stock.view")
        # Settings' "What you buy" screen needs inactive items too (to show and reactivate them);
        # every other caller of this list only ever wants the active ones, unchanged from before.
        base = (
            business.stock_items.all()
            if request.query_params.get("include_inactive")
            else business.stock_items.filter(active=True)
        )
        in_dishes = (
            SellItemIngredient.objects.filter(stock_item=OuterRef("pk"))
            .order_by()
            .values("stock_item")
            .annotate(n=Count("sell_item", distinct=True))
            .values("n")
        )
        base = base.annotate(used_in_dishes=Coalesce(Subquery(in_dishes), 0))
        items = attach_on_hand(
            _with_last_count_info(_with_last_purchase_info(base)), business=business
        )
        attach_history_reasons(items)
        return Response(StockItemSerializer(items, many=True).data)


class StockItemDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id, item_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "stock.view")
        item = get_object_or_404(
            _with_last_count_info(
                _with_last_purchase_info(business.stock_items.filter(active=True))
            ),
            id=item_id,
        )
        attach_on_hand([item], business=business)

        price_points = list(
            PurchaseLine.objects.filter(stock_item=item, purchase__is_deleted=False)
            .order_by("-purchase__purchase_date_time", "-id")[:PRICE_HISTORY_POINTS]
            .values("purchase__purchase_date_time", "unit_price")
        )
        price_points.reverse()  # oldest first, for charting left-to-right

        recent_purchases = (
            Purchase.objects.filter(lines__stock_item=item, is_deleted=False)
            .distinct()
            .order_by("-purchase_date_time")[:RECENT_PURCHASES]
        )

        return Response(
            {
                **StockItemSerializer(item).data,
                "price_points": [
                    {
                        "date": point["purchase__purchase_date_time"],
                        # Step U1b-3a: rolled up per kg/L same as last_unit_price_per_major_unit —
                        # the stored figure is per g/ml, meaningless to chart or take away from
                        # directly once purchases can be typed in kg/L.
                        "unit_price": str(
                            display_price_per_major_unit(point["unit_price"], item.unit)
                        ),
                    }
                    for point in price_points
                ],
                "recent_purchases": PurchaseSerializer(recent_purchases, many=True).data,
            }
        )

    def patch(self, request, business_id, item_id):
        business = get_object_or_404(Business, id=business_id)
        access = access_or_403(business, request.user)
        perms = permissions_for(access)
        item = get_object_or_404(
            _with_last_count_info(_with_last_purchase_info(business.stock_items)), id=item_id
        )

        serializer = StockItemUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # Step 41b1b3a: the three threshold fields are gated on a narrower permission (Manager has
        # it, the rest of this endpoint's fields it doesn't) — a request touching either group
        # without the matching permission is refused outright, same "all or nothing" shape as any
        # other permission check here.
        requested_fields = set(data.keys())
        if (
            requested_fields & LOW_STOCK_THRESHOLD_FIELDS
            and "stockitems.thresholds_manage" not in perms
        ):
            raise PermissionDenied()
        if requested_fields - LOW_STOCK_THRESHOLD_FIELDS:
            if "stockitems.manage" not in perms:
                raise PermissionDenied()
            note_menu_edit_use(access, "stockitems.manage")

        if "name" in data:
            clash = business.stock_items.exclude(id=item.id).filter(name__iexact=data["name"])
            if clash.exists():
                raise ValidationError({"name": "An item with this name already exists."})

        if data.get("group"):
            data["group"] = _canonical_group(
                _group_resolver(business.stock_items.exclude(id=item.id)), data["group"]
            )

        # Step U1b-2: the lock is on the *family* a history-bearing item belongs to, not the raw
        # entry unit typed this time — re-picking "kg" on an item already stored in g is a no-op,
        # not a lock violation, since `_resolve_unit_and_family` already rewrote `data["unit"]` to
        # the base unit and `data["unit_family"]` to its family before this check runs.
        if "unit_family" in data and data["unit_family"] != item.unit_family:
            # Decision 3 (U1b-1 report): broadened from purchase/count to also cover wastage and
            # sale (recipe-usage) history — any of the four means some past row's quantity is
            # already meaningless the moment the unit's family changes under it.
            reasons = history_reasons(item)
            if reasons:
                raise StockItemUnitLocked(reasons_sentence(reasons), reasons)

        if data.get("active") is False and item.active:
            blocking = list(
                SellItem.objects.filter(ingredients__stock_item=item, active=True)
                .distinct()
                .values_list("name", flat=True)
            )
            if blocking:
                raise StockItemInUse(blocking)

        if "storage_area" in data:
            area_id = data.pop("storage_area")
            if area_id is not None and not business.storage_areas.filter(id=area_id).exists():
                raise ValidationError({"storage_area": "Choose a shelf from this business."})
            data["storage_area_id"] = area_id
            data["storage_area_by_owner"] = True

        changed = sorted(data.keys())
        before = {f: jsonable(getattr(item, f)) for f in changed}
        for field, value in data.items():
            setattr(item, field, value)
        item.save()
        if "count_frequency" in data and before.get("count_frequency") != item.count_frequency:
            from .count_lists import mark_daily_list_edited

            mark_daily_list_edited(business)  # a hand-edited daily list is never re-picked
        after = {f: jsonable(getattr(item, f)) for f in changed}

        log_action(
            user=request.user,
            action="stock_item.update",
            business=business,
            item_id=item.id,
            before=before,
            after=after,
        )
        if "active" in data and before.get("active") != after.get("active"):
            log_action(
                user=request.user,
                action="stock_item.hide" if not item.active else "stock_item.unhide",
                business=business,
                item_id=item.id,
            )
        return Response(StockItemSerializer(item).data)

    def delete(self, request, business_id, item_id):
        """Owner only. Refused (409 STOCK_ITEM_HAS_HISTORY) when the item has real history;
        otherwise removes it together with its not-counted lines and its recipe/batch links."""
        business = get_object_or_404(Business, id=business_id)
        owner_access_or_403(business, request.user)
        item = get_object_or_404(business.stock_items, id=item_id)
        summary = delete_stock_item(business, item, request.user)
        return Response(summary)


def delete_stock_item(business, item, user) -> dict:
    """The one delete rule, shared by the single and the multi-select delete. Raises
    StockItemHasHistory when the item has real history (nothing is changed then)."""
    with transaction.atomic():
        reasons = history_reasons(item)
        if reasons:
            raise StockItemHasHistory(reasons_sentence(reasons), reasons)
        dish_ids = list(
            SellItemIngredient.objects.filter(stock_item=item).values_list(
                "sell_item_id", flat=True
            )
        )
        dishes = len(set(dish_ids))
        item_id, name = item.id, item.name
        # Not-counted lines are not history; they would otherwise block the delete (PROTECT).
        CountLine.objects.filter(stock_item=item).delete()
        SellItemIngredient.objects.filter(stock_item=item).delete()
        BaseIngredient.objects.filter(stock_item=item).delete()
        # A dish left with no ingredient and no batch has no recipe any more.
        for sell_item in SellItem.objects.filter(id__in=set(dish_ids)):
            if not sell_item.ingredients.exists() and not sell_item.bases.exists():
                sell_item.recipe_status = RecipeStatus.NONE
                sell_item.save(update_fields=["recipe_status"])
        item.delete()
    log_action(
        user=user,
        action="stock_item.delete",
        business=business,
        item_id=item_id,
        name=name,
        removed_from_dishes=dishes,
    )
    return {"deleted": True, "removed_from_dishes": dishes}


class StockItemBulkDeleteView(APIView):
    """Owner only. Deletes every item that has no real history; the rest are returned as `refused`
    (with their reasons) so the screen can offer to hide them."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        owner_access_or_403(business, request.user)
        ids = request.data.get("ids")
        if (
            not isinstance(ids, list)
            or not ids
            or not all(isinstance(i, int) for i in ids)
            or len(ids) > settings.MAX_BULK_ROWS
        ):
            raise ValidationError({"ids": "Choose the items to delete."})
        deleted, refused = [], []
        for item in business.stock_items.filter(id__in=ids):
            item_id, item_name = item.id, item.name  # delete() clears the instance's id
            try:
                delete_stock_item(business, item, request.user)
                deleted.append(item_id)
            except StockItemHasHistory as exc:
                refused.append({"id": item_id, "name": item_name, "reasons": exc.extra["reasons"]})
        return Response({"deleted": deleted, "refused": refused})


class StockItemBulkCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        owner_access_or_403(business, request.user)
        rows = _rows_from_request(request)

        # A starter-pack picker sends its whole tick list in one call, and re-running it (e.g. the
        # owner goes back and forward in setup, or reopens "Add from starter list") would otherwise
        # hard-fail on whatever it already added last time — skip_existing makes that call
        # idempotent by quietly dropping already-there rows instead of erroring the whole batch.
        skip_existing = bool(request.data.get("skip_existing"))

        existing_by_key = {item.name.lower(): item for item in business.stock_items.all()}
        existing_names = set(existing_by_key)
        seen_groups = _group_resolver(business.stock_items)
        seen_in_call: set[str] = set()
        row_errors: list[dict] = []
        # One entry per accepted row, in row order: ("new", data) or ("restore", turned-off item).
        planned: list[tuple[str, object]] = []

        for index, row in enumerate(rows, start=1):
            serializer = StockItemRowSerializer(data=row)
            if not serializer.is_valid():
                row_errors.extend(_row_errors_from(index, serializer.errors))
                continue
            data = serializer.validated_data
            key = data["name"].lower()
            old = existing_by_key.get(key)
            if old is not None and not old.active and key not in seen_in_call and not skip_existing:
                # A turned-off item still owns the name. Bring it back (same id and history) rather
                # than failing the add — unless the owner picked a different kind of unit.
                if unit_family(data["unit"]) != old.unit_family:
                    row_errors.append(
                        {
                            "row": index,
                            "field": "name",
                            "code": "hidden_unit_mismatch",
                            "message": (
                                f"An old {old.name} exists with unit {old.get_unit_display()} "
                                "— use it, or rename this one."
                            ),
                            "existing_item_id": old.id,
                            "existing_unit": old.unit,
                        }
                    )
                    continue
                seen_in_call.add(key)
                planned.append(("restore", old))
                continue
            if key in existing_names or key in seen_in_call:
                if skip_existing:
                    continue
                message = (
                    "An item with this name already exists."
                    if key in existing_names
                    else "Duplicate name in this list."
                )
                row_errors.append({"row": index, "field": "name", "message": message})
                continue
            seen_in_call.add(key)
            data["group"] = _canonical_group(seen_groups, data["group"])
            data["low_stock_category"] = default_category_for(data["goes_off"])
            planned.append(("new", data))

        if row_errors:
            raise BulkValidationError(row_errors)

        results: list[StockItem] = []
        with transaction.atomic():
            for kind, data in planned:
                if kind == "new" and "is_consumable" not in data:
                    data["is_consumable"] = guess_consumable(data["name"])
            new_items = [
                StockItem(business=business, created_by=request.user, **data)
                for kind, data in planned
                if kind == "new"
            ]
            StockItem.objects.bulk_create(new_items)
            new_iter = iter(new_items)
            for kind, value in planned:
                if kind == "new":
                    results.append(next(new_iter))
                else:
                    value.active = True
                    value.save(update_fields=["active"])
                    value.restored = True
                    results.append(value)

        log_action(
            user=request.user,
            action="stock_item.bulk_create",
            business=business,
            count=len(new_items),
        )
        return Response(StockItemSerializer(results, many=True).data, status=201)


def _with_ingredients(queryset):
    return queryset.prefetch_related("ingredients__stock_item", "bases__base")


def _linkable_stock_items(business) -> dict[int, StockItem]:
    """Active stock items this business can pick as a dish's ingredient. A "shared" item (oil, salt,
    packaging) can be picked too: the flag only says the owner doesn't plan to track it per dish."""
    return {item.id: item for item in business.stock_items.filter(active=True)}


def _resolve_ingredient_rows(
    rows: list[dict], stock_items_by_id: dict[int, StockItem]
) -> list[tuple[StockItem, Decimal]]:
    resolved = []
    for row in rows:
        stock_item = stock_items_by_id.get(row["stock_item"])
        if stock_item is None:
            raise ValidationError({"ingredients": "Choose active stock items from this business."})
        try:
            quantity = convert_entry_quantity(row["quantity"], row.get("entry_unit"), stock_item)
        except UnitEntryError as exc:
            raise ValidationError({"ingredients": str(exc)}) from exc
        resolved.append((stock_item, quantity))
    return resolved


def _linkable_bases(business) -> dict[int, Base]:
    return {base.id: base for base in business.bases.filter(active=True)}


def _resolve_base_rows(
    rows: list[dict], bases_by_id: dict[int, Base]
) -> list[tuple[Base, Decimal]]:
    resolved = []
    for row in rows:
        base = bases_by_id.get(row["base"])
        if base is None:
            raise ValidationError({"bases": "Choose a base from this business."})
        resolved.append((base, row["quantity"]))
    return resolved


def check_short_code_free(business, code: str, exclude_id: int | None = None) -> None:
    """A short code is unique within the business (blank is always fine)."""
    if not code:
        return
    clash = business.sell_items.filter(short_code=code, active=True)
    if exclude_id is not None:
        clash = clash.exclude(id=exclude_id)
    other = clash.first()
    if other is not None:
        raise ShortCodeTaken(code, other.name)


def ordered_groups(business) -> list[str]:
    """Every category name this business uses, in the Owner's order: listed names first (only the
    ones still in use), then the rest A to Z with Other (the blank group) left to the screens."""
    from .group_order import order_groups

    used = {g for g in business.sell_items.values_list("group", flat=True) if g}
    return order_groups(used, business.settings.menu_group_order)


class SellItemGroupOrderView(APIView):
    """GET the categories in their current order; PUT {order: [...]} to save the Owner's order."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")
        return Response({"order": ordered_groups(business)})

    def put(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")
        order = request.data.get("order")
        if not isinstance(order, list) or not all(isinstance(g, str) for g in order):
            raise ValidationError({"order": "Send the categories as a list."})
        row = business.settings
        row.menu_group_order = [g.strip() for g in order if g.strip()][:200]
        row.save(update_fields=["menu_group_order"])
        return Response({"order": ordered_groups(business)})


def has_main_item(ingredient_rows, base_rows) -> bool:
    """At least one main item: a stock item that is not a kitchen consumable, or a batch recipe."""
    return bool(base_rows) or any(not stock_item.is_consumable for stock_item, _ in ingredient_rows)


def _item_fields(data: dict) -> dict:
    """A bulk row's own SellItem fields (its bought-only keys are for the stock item)."""
    return {
        key: value for key, value in data.items() if key not in {"item_kind", "unit", "unit_family"}
    }


def _create_bought_item(business, user, data: dict) -> SellItem:
    """One menu-scan row marked "Bought": the item, its stock item (an existing same-name one is
    reused) and the 1:1 line, so it needs no recipe."""
    bought = {k: data[k] for k in ("unit", "unit_family") if k in data}
    stock_item = stock_item_for(business, user, data["name"], data["group"], bought)
    item = SellItem.objects.create(
        business=business,
        created_by=user,
        item_kind=ItemKind.BOUGHT,
        recipe_status=RecipeStatus.CONFIRMED,
        **_item_fields(data),
    )
    SellItemIngredient.objects.create(sell_item=item, stock_item=stock_item, quantity=Decimal("1"))
    return item


def _stock_item_for_bought(business, user, data: dict, bought: dict) -> StockItem:
    """The stock item a "sell as bought" item is 1:1 with: an existing one the owner chose to link
    to, or a new one with the same name, the chosen unit and the item's group (one sold = one unit
    used, so the recipe line is always quantity 1)."""
    if bought.get("stock_item"):
        existing = business.stock_items.filter(id=bought["stock_item"], active=True).first()
        if existing is None:
            raise ValidationError({"bought": "Choose a stock item from this business."})
        return existing
    clash = business.stock_items.filter(name__iexact=data["name"]).exists()
    if clash:
        raise ValidationError({"name": "A stock item with this name already exists."})
    seen = _group_resolver(business.stock_items)
    return StockItem.objects.create(
        business=business,
        created_by=user,
        name=data["name"],
        unit=bought["unit"],
        unit_family=bought["unit_family"],
        pack_size_base_qty=bought.get("pack_size_base_qty"),
        pack_name=bought.get("pack_name", "pack"),
        usual_price=bought.get("usual_price"),
        group=_canonical_group(seen, data.get("group", "")),
        low_stock_category=default_category_for(False),
    )


class SellItemListView(APIView):
    """Settings' "What you sell" (Owner, `sellitems.manage`, can ask for inactive items too) and the
    Record sales sheet (Owner/Manager, `sales.view`/`sales.create`, active items only) both read
    this — a plain permission-string OR, same pattern as TodayView's wastage.view_all/view_own."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        access = access_or_403(business, request.user)
        permissions = permissions_for(access)
        can_manage = "sellitems.manage" in permissions
        can_record_sales = bool({"sales.view", "sales.create", "orders.open"} & permissions)
        if not (can_manage or can_record_sales):
            raise PermissionDenied()

        include_inactive = can_manage and request.query_params.get("include_inactive")
        items = (
            business.sell_items.all()
            if include_inactive
            else business.sell_items.filter(active=True)
        )
        if include_inactive:
            items = with_in_use(items)  # lets the screen offer Delete on dishes never sold
        return Response(SellItemSerializer(_with_ingredients(items), many=True).data)

    def post(self, request, business_id):
        """The manual dish form's single-item create (Step 22a) — name, group, portion label and at
        least one real ingredient. Always lands at recipe_status=confirmed; a plain name+price+group
        dish with no recipe yet is sell-items/bulk/'s job instead."""
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")

        serializer = SellItemCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if business.sell_items.filter(name__iexact=data["name"], active=True).exists():
            raise ValidationError({"name": "An item with this name already exists."})
        check_short_code_free(business, data["short_code"])
        check_recipe_room(business)  # Pricing step 1: a new recipe needs room under the plan

        bought = data.pop("bought", None)
        ingredient_rows = _resolve_ingredient_rows(
            data.pop("ingredients"), _linkable_stock_items(business)
        )
        base_rows = _resolve_base_rows(data.pop("bases"), _linkable_bases(business))
        data["group"] = _canonical_group(_group_resolver(business.sell_items), data["group"])
        # A dish saved with no ingredients is allowed: it shows "Recipe needed" until one is added.
        data["recipe_status"] = (
            RecipeStatus.CONFIRMED
            if has_main_item(ingredient_rows, base_rows)
            else RecipeStatus.NONE
        )

        try:
            with transaction.atomic():
                if bought is not None:
                    stock_item = _stock_item_for_bought(business, request.user, data, bought)
                    ingredient_rows = [(stock_item, Decimal("1"))]
                    data["recipe_status"] = RecipeStatus.CONFIRMED
                item = SellItem.objects.create(business=business, created_by=request.user, **data)
                SellItemIngredient.objects.bulk_create(
                    SellItemIngredient(sell_item=item, stock_item=stock_item, quantity=quantity)
                    for stock_item, quantity in ingredient_rows
                )
                SellItemBase.objects.bulk_create(
                    SellItemBase(sell_item=item, base=base, quantity=quantity)
                    for base, quantity in base_rows
                )
        except IntegrityError:
            # Two saves at once took the same code: the database constraint refused the second.
            check_short_code_free(business, data.get("short_code", ""))
            raise

        log_action(
            user=request.user,
            action="sell_item.create",
            business=business,
            item_id=item.id,
            ingredient_count=len(ingredient_rows),
            base_count=len(base_rows),
        )
        item = _with_ingredients(business.sell_items).get(id=item.id)
        return Response(SellItemSerializer(item).data, status=201)


class SellItemBulkCreateView(APIView):
    """Creates dishes WITHOUT ingredients (Step 22a) — name, price, group and an optional portion
    label only, always recipe_status=none. The wizard and starter-pack sell items use this for
    quick setup; a dish's recipe is added afterward via SellItemListView.post's manual dish form (or
    a future AI/scan flow — see docs/MAP.md)."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        owner_access_or_403(business, request.user)
        rows = _rows_from_request(request)

        # Same idempotency escape hatch as StockItemBulkCreateView's skip_existing — lets a caller
        # (a future AI/scan flow re-running its own batch) repeat itself without erroring on names
        # it already created last time.
        skip_existing = bool(request.data.get("skip_existing"))

        # A turned-off dish does not own its name any more.
        existing_names = {
            name.lower()
            for name in business.sell_items.filter(active=True).values_list("name", flat=True)
        }
        seen_groups = _group_resolver(business.sell_items)
        seen_in_call: set[str] = set()
        row_errors: list[dict] = []
        cleaned = []

        for index, row in enumerate(rows, start=1):
            serializer = SellItemRowSerializer(data=row)
            if not serializer.is_valid():
                row_errors.extend(_row_errors_from(index, serializer.errors))
                continue
            data = serializer.validated_data

            key = data["name"].lower()
            if key in existing_names or key in seen_in_call:
                if skip_existing:
                    continue
                message = (
                    "An item with this name already exists."
                    if key in existing_names
                    else "Duplicate name in this list."
                )
                row_errors.append({"row": index, "field": "name", "message": message})
                continue
            seen_in_call.add(key)
            if data["item_kind"] == ItemKind.BOUGHT:
                # Sold as bought reuses a same-name stock item, which must be counted one by one.
                same_name = business.stock_items.filter(name__iexact=data["name"]).first()
                if same_name is not None and same_name.unit_family != COUNT_FAMILY:
                    row_errors.append(
                        {
                            "row": index,
                            "field": "name",
                            "message": (
                                f"{same_name.name} is stocked by {same_name.unit}, so it can't be "
                                "sold one at a time."
                            ),
                        }
                    )
                    continue
            data["group"] = _canonical_group(seen_groups, data["group"])
            cleaned.append(data)

        if row_errors:
            raise BulkValidationError(row_errors)

        with transaction.atomic():
            made = [
                SellItem(business=business, created_by=request.user, **_item_fields(data))
                for data in cleaned
                if data["item_kind"] != ItemKind.BOUGHT
            ]
            SellItem.objects.bulk_create(made)
            made_by_name = {item.name.lower(): item for item in made}
            created = []
            for data in cleaned:
                if data["item_kind"] != ItemKind.BOUGHT:
                    created.append(made_by_name[data["name"].lower()])
                    continue
                created.append(_create_bought_item(business, request.user, data))

        log_action(
            user=request.user, action="sell_item.bulk_create", business=business, count=len(created)
        )
        return Response(SellItemSerializer(created, many=True).data, status=201)


class SellItemDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, business_id, item_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")
        item = get_object_or_404(business.sell_items, id=item_id)

        serializer = SellItemUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # Names and short codes are owned by ACTIVE dishes only. This dish takes part when it is (or is
        # being turned) active; a turned-off dish can be renamed freely.
        will_be_active = data.get("active", item.active)
        name_after = data.get("name", item.name)
        if will_be_active and ("name" in data or data.get("active") is True):
            clash = business.sell_items.exclude(id=item.id).filter(
                name__iexact=name_after, active=True
            )
            if clash.exists():
                raise ValidationError(
                    {
                        "name": (
                            "An item with this name already exists."
                            if item.active
                            else "An active dish already has this name. Rename or delete one of them."
                        )
                    }
                )

        if will_be_active and ("short_code" in data or data.get("active") is True):
            check_short_code_free(
                business, data.get("short_code", item.short_code), exclude_id=item.id
            )

        if data.get("group"):
            data["group"] = _canonical_group(
                _group_resolver(business.sell_items.exclude(id=item.id)), data["group"]
            )

        # Editing a dish goes through the same form as creating one — present at all means "save
        # this recipe", so it fully replaces that kind's rows and re-confirms, same as create.
        new_kind = data.pop("item_kind", None)
        bought_spec = data.pop("bought", None)
        remove_recipe = data.pop("remove_recipe", False)
        to_bought = new_kind == ItemKind.BOUGHT and item.item_kind != ItemKind.BOUGHT
        to_made = new_kind == ItemKind.MADE and item.item_kind == ItemKind.BOUGHT
        if to_made:
            # Bought -> made keeps the stock item: its 1:1 line already is the first ingredient.
            data["item_kind"] = ItemKind.MADE
        if to_bought or (item.item_kind == ItemKind.BOUGHT and not to_made):
            # A sold-as-bought item's one recipe line is fixed (1 sold = 1 unit used).
            data.pop("ingredients", None)
            data.pop("bases", None)
        if (
            "ingredients" in data or "bases" in data
        ) and item.recipe_status != RecipeStatus.CONFIRMED:
            check_recipe_room(business)  # a dish getting its first recipe counts as a new one
        ingredient_rows = None
        if "ingredients" in data:
            ingredient_rows = _resolve_ingredient_rows(
                data.pop("ingredients"), _linkable_stock_items(business)
            )
        base_rows = None
        if "bases" in data:
            base_rows = _resolve_base_rows(data.pop("bases"), _linkable_bases(business))

        # Step 42b1c1: a dish needs at least one real line (ingredient or base) total — checked
        # here, once both replacements (if any) are resolved, against whichever side wasn't sent
        # this time (its existing row count stands).
        # A dish is set up once it has one main item; salt, spices, oil and the like do not count.
        final_ingredient_count = (
            sum(1 for stock_item, _ in ingredient_rows if not stock_item.is_consumable)
            if ingredient_rows is not None
            else item.ingredients.filter(stock_item__is_consumable=False).count()
        )
        final_base_count = len(base_rows) if base_rows is not None else item.bases.count()
        if ingredient_rows is not None or base_rows is not None:
            # Saving a dish with no lines is allowed: it goes back to "Recipe needed".
            data["recipe_status"] = (
                RecipeStatus.CONFIRMED
                if final_ingredient_count + final_base_count > 0
                else RecipeStatus.NONE
            )

        changed = sorted(data.keys())
        before = {f: jsonable(getattr(item, f)) for f in changed}
        for field, value in data.items():
            setattr(item, field, value)
        try:
            with transaction.atomic():
                if to_bought:
                    # The checks run first, so a refusal leaves the dish exactly as it was.
                    make_bought(
                        business,
                        request.user,
                        item,
                        name=name_after,
                        bought=bought_spec,
                        remove_recipe=remove_recipe,
                    )
                    changed = sorted({*changed, "item_kind"})
                    before.update({"item_kind": "made"})
                item.save()
        except IntegrityError:
            check_short_code_free(business, data.get("short_code", ""), exclude_id=item.id)
            raise
        after = {f: jsonable(getattr(item, f)) for f in changed}

        if ingredient_rows is not None:
            with transaction.atomic():
                item.ingredients.all().delete()
                SellItemIngredient.objects.bulk_create(
                    SellItemIngredient(sell_item=item, stock_item=stock_item, quantity=quantity)
                    for stock_item, quantity in ingredient_rows
                )
        if base_rows is not None:
            with transaction.atomic():
                item.bases.all().delete()
                SellItemBase.objects.bulk_create(
                    SellItemBase(sell_item=item, base=base, quantity=quantity)
                    for base, quantity in base_rows
                )
        if ingredient_rows is not None or base_rows is not None:
            # Sizes of one dish follow the size the owner set; a size edited by hand stops following.
            size_groups.after_recipe_edit(item)

        log_action(
            user=request.user,
            action="sell_item.update",
            business=business,
            item_id=item.id,
            before=before,
            after=after,
        )
        item = _with_ingredients(business.sell_items).get(id=item.id)
        return Response(SellItemSerializer(item).data)

    def delete(self, request, business_id, item_id):
        """Delete a dish that has never been sold (Owner/Manager). 409 when it has sales."""
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")
        get_object_or_404(business.sell_items, id=item_id)
        dish = delete_dish(business, item_id)
        log_action(
            user=request.user,
            action="sell_item.delete",
            business=business,
            item_id=item_id,
            name=dish.name,
        )
        return Response(status=204)


class SellItemMarkBoughtView(APIView):
    """Switch several dishes to "sold as bought" at once (the What-you-sell list's Select mode).
    Each is linked to the same-name stock item or gets a new one (piece); an item that cannot
    switch is returned under `skipped` with the reason while the rest still go through."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")
        serializer = MarkBoughtSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ids = serializer.validated_data["ids"]
        items = list(business.sell_items.filter(id__in=ids).order_by("id"))
        marked, skipped = mark_many_bought(
            business,
            request.user,
            items,
            remove_recipe=serializer.validated_data["remove_recipe"],
        )
        if marked:
            log_action(
                user=request.user,
                action="sell_item.mark_bought",
                business=business,
                count=len(marked),
                item_ids=[item.id for item in marked][:50],
            )
        fresh = _with_ingredients(business.sell_items.filter(id__in=[i.id for i in marked]))
        return Response({"marked": SellItemSerializer(fresh, many=True).data, "skipped": skipped})


class SellItemDeleteUnusedView(APIView):
    """Delete every turned-off dish that has never been sold, in one go."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")
        gone = delete_unused_inactive(business)
        if gone:
            log_action(
                user=request.user,
                action="sell_item.delete_unused",
                business=business,
                count=len(gone),
                names=[name for _id, name in gone][:50],
            )
        return Response({"deleted": len(gone)})


class LowStockListView(APIView):
    """Step 41b1b3a: every active stock item below its effective low-stock threshold, doubling as
    the shopping list (`suggested_order_qty` per row), grouped by stock group. `stock.low_stock_view`
    (Head chef, in addition to Owner/Manager) sees quantities/thresholds only; a caller who can also
    manage thresholds or view alerts additionally sees each row's shortfall value in ₹."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        access = access_or_403(business, request.user)
        perms = permissions_for(access)
        can_see_money = "stockitems.thresholds_manage" in perms or "alerts.view" in perms
        if not (can_see_money or "stock.low_stock_view" in perms):
            raise PermissionDenied()

        grouped: dict[str, list] = {}
        results = []
        rows = low_stock_rows(business)
        costs = unit_costs_for([row["stock_item"] for row in rows]) if can_see_money else {}
        for row in rows:
            item = row["stock_item"]
            display, display_unit = display_quantities(
                {
                    "estimated_stock_now": row["estimate"],
                    "threshold": row["threshold"],
                    "suggested_order_qty": row["suggested_order_qty"],
                },
                item.unit,
            )
            entry = {
                "stock_item": item.id,
                "name": item.name,
                "group": item.group,
                "unit": display_unit,
                "estimated_stock_now": display["estimated_stock_now"],
                "threshold": display["threshold"],
                "suggested_order_qty": display["suggested_order_qty"],
                "is_estimate": row["is_estimate"],
                "coverage_pct": row["coverage_pct"],
                "partly_unconfirmed": row["partly_unconfirmed"],
            }
            if can_see_money:
                unit_cost = costs.get(item.id)
                entry["shortfall_value"] = (
                    (row["suggested_order_qty"] * unit_cost) if unit_cost is not None else None
                )
            results.append(entry)
            grouped.setdefault(item.group or "Ungrouped", []).append(entry)

        return Response({"results": results, "grouped": grouped})


def _with_base_detail(queryset):
    return queryset.prefetch_related("ingredients__stock_item", "used_in__sell_item")


def _resolve_base_ingredient_rows(
    rows: list[dict], stock_items_by_id: dict[int, StockItem]
) -> list[tuple[StockItem, Decimal]]:
    resolved = []
    for row in rows:
        stock_item = stock_items_by_id.get(row["stock_item"])
        if stock_item is None:
            raise ValidationError({"ingredients": "Choose active stock items from this business."})
        resolved.append((stock_item, row["quantity"]))
    return resolved


class BaseListView(APIView):
    """Settings' "Things you make in batches" — Step 42b1c1 (docs/BASES_PLAN.md secs 1-2, 5, 8.4).
    Owner-only, same as `sellitems.manage` (a base is a recipe concept, not a stock-item one)."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")
        bases = _with_base_detail(business.bases.filter(active=True))
        return Response(BaseSerializer(bases, many=True).data)

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")

        serializer = BaseCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if business.bases.filter(name__iexact=data["name"]).exists():
            raise ValidationError({"name": "A base with this name already exists."})

        ingredient_rows = _resolve_base_ingredient_rows(
            data.pop("ingredients"), _linkable_stock_items(business)
        )

        with transaction.atomic():
            base = Base.objects.create(business=business, created_by=request.user, **data)
            BaseIngredient.objects.bulk_create(
                BaseIngredient(base=base, stock_item=stock_item, quantity_per_1000=quantity)
                for stock_item, quantity in ingredient_rows
            )

        log_action(
            user=request.user,
            action="base.create",
            business=business,
            base_id=base.id,
            ingredient_count=len(ingredient_rows),
        )
        base = _with_base_detail(business.bases).get(id=base.id)
        return Response(BaseSerializer(base).data, status=201)


class BaseDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id, base_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")
        base = get_object_or_404(_with_base_detail(business.bases), id=base_id)
        return Response(BaseSerializer(base).data)

    def patch(self, request, business_id, base_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")
        base = get_object_or_404(business.bases, id=base_id)

        serializer = BaseUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if "name" in data:
            clash = business.bases.exclude(id=base.id).filter(name__iexact=data["name"])
            if clash.exists():
                raise ValidationError({"name": "A base with this name already exists."})

        ingredient_rows = None
        if "ingredients" in data:
            ingredient_rows = _resolve_base_ingredient_rows(
                data.pop("ingredients"), _linkable_stock_items(business)
            )

        changed = sorted(data.keys())
        before = {f: jsonable(getattr(base, f)) for f in changed}
        for field, value in data.items():
            setattr(base, field, value)
        base.save()
        after = {f: jsonable(getattr(base, f)) for f in changed}

        if ingredient_rows is not None:
            with transaction.atomic():
                base.ingredients.all().delete()
                BaseIngredient.objects.bulk_create(
                    BaseIngredient(base=base, stock_item=stock_item, quantity_per_1000=quantity)
                    for stock_item, quantity in ingredient_rows
                )

        log_action(
            user=request.user,
            action="base.update",
            business=business,
            base_id=base.id,
            before=before,
            after=after,
        )
        base = _with_base_detail(business.bases).get(id=base.id)
        return Response(BaseSerializer(base).data)

    def delete(self, request, business_id, base_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")
        base = get_object_or_404(_with_base_detail(business.bases), id=base_id)

        used_in = list(base.used_in.all())
        if used_in and not request.data.get("confirm_unlink"):
            raise BaseInUse([link.sell_item.name for link in used_in])

        with transaction.atomic():
            SellItemBase.objects.filter(base=base).delete()
            base.delete()

        log_action(
            user=request.user,
            action="base.delete",
            business=business,
            base_id=base_id,
            unlinked_from=[link.sell_item_id for link in used_in],
        )
        return Response(status=204)


class BaseUsedInView(APIView):
    """A base's own "Used in" section — full replace of exactly this base's SellItemBase rows
    (which dishes use it, and how many grams/ml per portion), leaving every other base/ingredient
    on each dish untouched. The dish-side alternative (PATCH sell-items/<id>/'s `bases`) replaces a
    whole dish's base rows instead — both write the same table, just scoped differently."""

    permission_classes = [IsAuthenticated]

    def put(self, request, business_id, base_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")
        base = get_object_or_404(business.bases, id=base_id)

        links = request.data.get("links")
        if not isinstance(links, list):
            raise ValidationError({"links": "Send a list of {sell_item, quantity} rows."})

        row_serializer = BaseUsageLinkRowSerializer(data=links, many=True)
        row_serializer.is_valid(raise_exception=True)
        rows = row_serializer.validated_data

        sell_items_by_id = {item.id: item for item in business.sell_items.filter(active=True)}
        resolved = []
        for row in rows:
            sell_item = sell_items_by_id.get(row["sell_item"])
            if sell_item is None:
                raise ValidationError({"links": "Choose an active dish from this business."})
            resolved.append((sell_item, row["quantity"]))

        with transaction.atomic():
            SellItemBase.objects.filter(base=base).delete()
            SellItemBase.objects.bulk_create(
                SellItemBase(sell_item=sell_item, base=base, quantity=quantity)
                for sell_item, quantity in resolved
            )
            for sell_item, _quantity in resolved:
                if sell_item.recipe_status == RecipeStatus.NONE:
                    sell_item.recipe_status = RecipeStatus.CONFIRMED
                    sell_item.save(update_fields=["recipe_status"])

        log_action(
            user=request.user,
            action="base.used_in_update",
            business=business,
            base_id=base.id,
            dish_count=len(resolved),
        )
        base = _with_base_detail(business.bases).get(id=base.id)
        return Response(BaseSerializer(base).data)
