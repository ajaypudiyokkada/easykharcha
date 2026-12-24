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
from businesses.permissions import require_permission

from . import size_groups
from .best_sellers import best_sellers_for
from .models import RecipeStatus, SellItemIngredient, SizeGroup, SizeGroupMember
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
