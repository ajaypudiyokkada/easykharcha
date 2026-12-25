"""Recipes made easy: the best-sellers list (R2) and size groups (R4) over HTTP. Owner and Manager
(`sellitems.manage`), like every recipe write."""

from decimal import Decimal

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.log import log_action
from businesses.models import Business
from businesses.permissions import access_or_403, permissions_for, require_permission

from . import size_groups
from .best_sellers import best_sellers_for
from .models import (
    ItemKind,
    RecipeStatus,
    SellItem,
    SellItemIngredient,
    SizeGroup,
    SizeGroupMember,
    StockItem,
)
from .serializers import IngredientRowSerializer, _validate_ingredient_rows
from .views import _linkable_stock_items, _resolve_ingredient_rows


def _gate(request, business_id) -> Business:
    business = get_object_or_404(Business, id=business_id)
    require_permission(business, request.user, "sellitems.manage")
    return business


class BestSellersView(APIView):
    """GET: the top 10 made-here dishes by 30-day sales (or the scan's best sellers, or menu order)
    and which of them already have a recipe."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        return Response(best_sellers_for(_gate(request, business_id)))


def _member_rows(business, raw) -> list[dict]:
    if not isinstance(raw, list) or len(raw) < 2:
        raise ValidationError({"members": "A group needs at least two sizes."})
    dishes = {d.id: d for d in business.sell_items.filter(active=True)}
    rows, seen = [], set()
    for entry in raw:
        try:
            dish_id = int(entry["sell_item"])
            factor = Decimal(str(entry["factor"]))
        except (KeyError, TypeError, ValueError, ArithmeticError):
            raise ValidationError(
                {"members": "Each size needs a dish and a size number."}
            ) from None
        if dish_id not in dishes or dish_id in seen:
            raise ValidationError({"members": "Choose each dish from this business once."})
        if factor <= 0 or factor > Decimal("100000"):
            raise ValidationError({"members": "A size number must be more than 0."})
        if SizeGroupMember.objects.filter(sell_item_id=dish_id).exists():
            raise ValidationError({"members": f"{dishes[dish_id].name} is already in a group."})
        count = entry.get("count")
        rows.append(
            {
                "sell_item": dish_id,
                "factor": factor,
                "count": Decimal(str(count)) if count not in (None, "") else None,
            }
        )
        seen.add(dish_id)
    return rows


class SizeGroupListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = _gate(request, business_id)
        groups = business.size_groups.prefetch_related("members__sell_item")
        return Response(
            {
                "groups": [size_groups.serialize_group(g) for g in groups],
                "suggestions": size_groups.detect(business),
            }
        )

    def post(self, request, business_id):
        """Confirm a suggestion (or a hand-made group): link these dishes as sizes of one dish."""
        business = _gate(request, business_id)
        name = str(request.data.get("name") or "").strip()
        if not name:
            raise ValidationError({"name": "Enter a name for the group."})
        rows = _member_rows(business, request.data.get("members"))
        base_id = request.data.get("base")
        if base_id not in {row["sell_item"] for row in rows}:
            raise ValidationError({"base": "Choose which size you will set."})
        group = size_groups.create_group(
            business, name[:120], str(request.data.get("unit_word") or "")[:30], rows, base_id
        )
        log_action(
            user=request.user,
            action="size_group.create",
            business=business,
            group_id=group.id,
            sizes=len(rows),
        )
        return Response(size_groups.serialize_group(group), status=201)


def _group_for(business, group_id) -> SizeGroup:
    return get_object_or_404(business.size_groups, id=group_id)


class SizeGroupDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id, group_id):
        business = _gate(request, business_id)
        return Response(size_groups.serialize_group(_group_for(business, group_id)))

    def patch(self, request, business_id, group_id):
        """Rename, change a size's number, or choose a different base size."""
        business = _gate(request, business_id)
        group = _group_for(business, group_id)
        with transaction.atomic():
            name = request.data.get("name")
            if name is not None:
                group.name = str(name).strip()[:120] or group.name
                group.save(update_fields=["name"])
            for entry in request.data.get("members") or []:
                member = get_object_or_404(group.members, sell_item_id=entry.get("sell_item"))
                try:
                    factor = Decimal(str(entry["factor"]))
                except (KeyError, ArithmeticError):
                    raise ValidationError({"members": "Enter the size number."}) from None
                if factor <= 0:
                    raise ValidationError({"members": "A size number must be more than 0."})
                member.factor = factor
                member.save(update_fields=["factor"])
            base_id = request.data.get("base")
            if base_id is not None:
                new_base = get_object_or_404(group.members, sell_item_id=base_id)
                group.members.filter(is_base=True).update(is_base=False)
                new_base.is_base = True
                new_base.save(update_fields=["is_base"])
            size_groups.apply_to_members(group)
        return Response(size_groups.serialize_group(group))

    def delete(self, request, business_id, group_id):
        """Unlink the sizes: every dish keeps the recipe it has now."""
        business = _gate(request, business_id)
        _group_for(business, group_id).delete()
        return Response(status=204)


class SizeGroupRecipeView(APIView):
    """ "Save all N sizes": the base size's recipe, plus any size the owner set by hand. Every other
    size is worked out from the base."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, group_id):
        business = _gate(request, business_id)
        group = _group_for(business, group_id)
        linkable = _linkable_stock_items(business)

        def resolve(raw):
            serializer = IngredientRowSerializer(data=raw, many=True)
            serializer.is_valid(raise_exception=True)
            rows = _validate_ingredient_rows(serializer.validated_data, required=False)
            return _resolve_ingredient_rows(rows, linkable)

        base_rows = resolve(request.data.get("base") or [])
        overrides = {}
        for entry in request.data.get("members") or []:
            overrides[int(entry["sell_item"])] = resolve(entry.get("ingredients") or [])

        members = {m.sell_item_id: m for m in group.members.select_related("sell_item")}
        with transaction.atomic():
            base = next(m for m in members.values() if m.is_base)
            self._write(base.sell_item, base_rows)
            for dish_id, rows in overrides.items():
                member = members.get(dish_id)
                if member is None or member.is_base:
                    continue
                self._write(member.sell_item, rows)
                member.is_manual = True
                member.save(update_fields=["is_manual"])
            size_groups.apply_to_members(group)
        log_action(
            user=request.user,
            action="size_group.recipe",
            business=business,
            group_id=group.id,
            sizes=len(members),
        )
        return Response(size_groups.serialize_group(group))

    @staticmethod
    def _write(item, rows) -> None:
        item.ingredients.all().delete()
        SellItemIngredient.objects.bulk_create(
            SellItemIngredient(sell_item=item, stock_item=stock_item, quantity=quantity)
            for stock_item, quantity in rows
        )
        item.recipe_status = (
            RecipeStatus.CONFIRMED
            if any(not stock_item.is_consumable for stock_item, _ in rows) or item.bases.exists()
            else RecipeStatus.NONE
        )
        item.save(update_fields=["recipe_status"])


class RecipesBulkView(APIView):
    """The recipe grid's "Save N recipes": several dishes' recipes in one call, all or nothing.

    Body: a list (or {"recipes": [...]}) of {"sell_item": id, "lines": [{"stock_item": id,
    "quantity": "120"}]}. `quantity` is in the stock item's own unit (g, ml, pieces), or typed in an
    `entry_unit` like the single editor. Each dish's lines replace its main items; the kitchen
    consumable lines it already has (salt, spices, oil...) are kept unless the lines name them.
    Validated like the single editor (stock items from this business, each used once, positive
    amounts). Sizes of one dish: a size typed by hand becomes manual, then a changed base size
    updates the automatic sizes."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = _gate(request, business_id)
        recipes = request.data.get("recipes") if isinstance(request.data, dict) else request.data
        if not isinstance(recipes, list) or not recipes:
            raise ValidationError({"recipes": "Send at least one recipe."})
        if len(recipes) > 200:
            raise ValidationError({"recipes": "Send up to 200 recipes at a time."})
        linkable = _linkable_stock_items(business)
        dishes = {
            d.id: d for d in business.sell_items.filter(active=True).exclude(item_kind="bought")
        }

        resolved = []  # (dish, rows)
        seen = set()
        for number, entry in enumerate(recipes, start=1):
            try:
                dish = dishes[int(entry["sell_item"])]
            except (KeyError, TypeError, ValueError):
                raise ValidationError(
                    {"recipes": f"Recipe {number}: choose a dish made here."}
                ) from None
            if dish.id in seen:
                raise ValidationError({"recipes": f"{dish.name} is in the list twice."})
            seen.add(dish.id)
            serializer = IngredientRowSerializer(data=entry.get("lines") or [], many=True)
            if not serializer.is_valid():
                raise ValidationError({"recipes": f"{dish.name}: check the amounts."})
            rows = _validate_ingredient_rows(serializer.validated_data, required=False)
            try:
                resolved.append((dish, _resolve_ingredient_rows(rows, linkable)))
            except ValidationError as exc:
                raise ValidationError({"recipes": f"{dish.name}: {_first_message(exc)}"}) from None

        with transaction.atomic():
            for dish, rows in resolved:
                named = {stock_item.id for stock_item, _ in rows}
                kept = [
                    (line.stock_item, line.quantity)
                    for line in dish.ingredients.select_related("stock_item")
                    if line.stock_item.is_consumable and line.stock_item_id not in named
                ]
                dish.ingredients.all().delete()
                SellItemIngredient.objects.bulk_create(
                    SellItemIngredient(sell_item=dish, stock_item=stock_item, quantity=quantity)
                    for stock_item, quantity in [*rows, *kept]
                )
                has_main = any(not s.is_consumable for s, _ in rows) or dish.bases.exists()
                dish.recipe_status = RecipeStatus.CONFIRMED if has_main else RecipeStatus.NONE
                dish.save(update_fields=["recipe_status"])
            # A size typed by hand stops following its base; then each base updates what still follows.
            members = {
                m.sell_item_id: m
                for m in SizeGroupMember.objects.filter(sell_item__in=[d for d, _ in resolved])
            }
            for dish, _rows in resolved:
                member = members.get(dish.id)
                if member is not None and not member.is_base and not member.is_manual:
                    member.is_manual = True
                    member.save(update_fields=["is_manual"])
            for dish, _rows in resolved:
                member = members.get(dish.id)
                if member is not None and member.is_base:
                    size_groups.apply_to_members(member.group)
        log_action(
            user=request.user,
            action="sell_item.recipes_bulk",
            business=business,
            count=len(resolved),
        )
        return Response({"saved": len(resolved)})


def _first_message(exc: ValidationError) -> str:
    detail = exc.detail
    if isinstance(detail, dict):
        detail = next(iter(detail.values()), "")
    while isinstance(detail, list) and detail:
        detail = detail[0]
    return str(detail) or "check the amounts."


class RecipeGridView(APIView):
    """R5: everything the recipe grid needs in one call — the made-here dishes with their lines and
    saved cost, every stock item they could use (with prices), the size groups, and which items have
    no price. A fixed number of queries, whatever the size of the menu."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = _gate(request, business_id)
        from .views import _with_last_purchase_info

        dishes = list(
            SellItem.objects.filter(business=business, active=True)
            .exclude(item_kind=ItemKind.BOUGHT)
            .prefetch_related("ingredients")
            .order_by("group", "name")
        )
        stock = list(
            _with_last_purchase_info(StockItem.objects.filter(business=business, active=True))
        )
        by_id = {item.id: item for item in stock}

        def unit_price(item):
            price = item.last_unit_price if item.last_unit_price is not None else item.usual_price
            return price

        out, missing = [], set()
        for dish in dishes:
            lines, total, unknown = [], Decimal("0"), []
            for line in dish.ingredients.all():
                item = by_id.get(line.stock_item_id)
                lines.append({"stock_item": line.stock_item_id, "quantity": str(line.quantity)})
                if item is None or item.is_consumable:
                    continue
                price = unit_price(item)
                if price is None:
                    unknown.append(item.name)
                    missing.add(item.id)
                else:
                    total += line.quantity * price
            selling = dish.selling_price or Decimal("0")
            out.append(
                {
                    "id": dish.id,
                    "name": dish.name,
                    "group": dish.group,
                    "selling_price": str(dish.selling_price),
                    "recipe_status": dish.recipe_status,
                    "lines": lines,
                    "cost": None if unknown else str(total.quantize(Decimal("0.01"))),
                    "cost_pct": round(total / selling * 100)
                    if selling > 0 and not unknown
                    else None,
                    "missing_prices": unknown,
                }
            )
        groups = business.size_groups.prefetch_related("members__sell_item")
        permissions = permissions_for(access_or_403(business, request.user))
        return Response(
            {
                "dishes": out,
                "stock": [
                    {
                        "id": item.id,
                        "name": item.name,
                        "unit": item.unit,
                        "unit_family": item.unit_family,
                        "is_consumable": item.is_consumable,
                        "usual_price": None if item.usual_price is None else str(item.usual_price),
                        "last_unit_price": (
                            None if item.last_unit_price is None else str(item.last_unit_price)
                        ),
                        "pack_size_base_qty": (
                            None
                            if item.pack_size_base_qty is None
                            else str(item.pack_size_base_qty)
                        ),
                        "pack_name": item.pack_name,
                    }
                    for item in stock
                ],
                "size_groups": [size_groups.serialize_group(g) for g in groups],
                "missing_price_items": sorted(missing),
                "can_edit_prices": "stockitems.manage" in permissions,
            }
        )
