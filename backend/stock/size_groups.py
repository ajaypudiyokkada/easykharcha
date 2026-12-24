"""R4 "Sizes from one dish": finding dishes that are sizes of one dish, and keeping their recipes in
step with the one size the owner sets.

Detection works from the dish names alone (an option from a menu scan becomes a dish named "<dish>
<option>", so it is found the same way):
  - a number plus an optional unit or word that differs only: "Buffalo Wings 4 Wings / 6 Wings /
    12 Wings", "Cola 250 ml / 500 ml" (the factor is the number),
  - Half / Full (0.5 / 1),
  - Small / Regular / Large (0.75 / 1 / 1.25).
Nothing is linked until the owner confirms a suggestion."""

import re
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction

from .models import (
    RecipeStatus,
    SellItem,
    SellItemBase,
    SellItemIngredient,
    SizeGroup,
    SizeGroupMember,
)

THREE = Decimal("0.001")
ONE = Decimal("1")

_NUMBER = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*([A-Za-z]+)?")
# Sizes that are not proportional to the number (a pizza's inches), so never suggested.
_NOT_PROPORTIONAL = {"inch", "in", "cm", "mm"}
_UNIT_ALIASES = {
    "pc": "piece",
    "pcs": "piece",
    "piece": "piece",
    "pieces": "piece",
    "gm": "g",
    "gms": "g",
    "gram": "g",
    "grams": "g",
    "ltr": "l",
    "litre": "l",
    "liter": "l",
}
# For a numbered size these units are the amount itself: no "per wing" line.
_MEASURES = {"g", "kg", "ml", "l", "oz", "piece"}
_WORD_FACTORS = {
    "half": Decimal("0.5"),
    "full": Decimal("1"),
    "small": Decimal("0.75"),
    "regular": Decimal("1"),
    "medium": Decimal("1"),
    "large": Decimal("1.25"),
    "mini": Decimal("0.5"),
}
_WORD = re.compile(r"\b(half|full|small|regular|medium|large|mini)\b", re.IGNORECASE)


def _clean_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _tidy(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[()\-,]+", " ", text)).strip()


def _singular(word: str) -> str:
    word = word.lower()
    word = _UNIT_ALIASES.get(word, word)
    return word[:-1] if len(word) > 3 and word.endswith("s") else word


def _numbered(name: str):
    """(group key, display name, number, unit word) for "Buffalo Wings 6 Wings", else None."""
    matches = list(_NUMBER.finditer(name))
    if not matches:
        return None
    match = matches[-1]
    number = Decimal(match.group(1))
    word = match.group(2) or ""
    unit = _singular(word) if word else ""
    if unit in _NOT_PROPORTIONAL or number <= 0:
        return None
    display = _tidy(name[: match.start()] + " " + name[match.end() :])
    key = _clean_key(display)
    if not key:
        return None
    return key, display, number, unit


def detect(business) -> list[dict]:
    """Suggested groups among dishes not already in one (each needs two or more different sizes)."""
    dishes = list(
        business.sell_items.filter(active=True, size_member__isnull=True).exclude(
            item_kind="bought"
        )
    )
    used: set[int] = set()
    suggestions: list[dict] = []

    numbered: dict[tuple[str, str], list] = defaultdict(list)
    for dish in dishes:
        found = _numbered(dish.name)
        if found:
            key, display, number, unit = found
            numbered[(key, unit)].append((dish, display, number))
    for (_key, unit), rows in numbered.items():
        if len({number for _dish, _display, number in rows}) < 2:
            continue
        rows.sort(key=lambda row: row[2])
        base_number = rows[0][2]
        counted = unit not in _MEASURES and unit != ""
        suggestions.append(
            {
                "name": rows[0][1],
                "unit_word": unit if counted else "",
                "source": "numbers",
                "members": [
                    {
                        "sell_item": dish.id,
                        "name": dish.name,
                        "factor": str(number),
                        "count": str(number) if counted else None,
                        "is_base": number == base_number,
                    }
                    for dish, _display, number in rows
                ],
            }
        )
        used.update(dish.id for dish, _d, _n in rows)

    worded: dict[str, list] = defaultdict(list)
    for dish in dishes:
        if dish.id in used:
            continue
        match = _WORD.search(dish.name)
        if not match:
            continue
        display = _tidy(dish.name[: match.start()] + " " + dish.name[match.end() :])
        key = _clean_key(display)
        if key:
            worded[key].append((dish, display, _WORD_FACTORS[match.group(1).lower()]))
    # A name that is another dish's name plus a size word ("Cafe Latte" next to "Cafe Latte Large") is
    # that dish's regular size.
    plain = {
        _clean_key(dish.name): dish
        for dish in dishes
        if dish.id not in used and not _WORD.search(dish.name) and _clean_key(dish.name)
    }
    for key, rows in worded.items():
        has_regular = any(factor == ONE for _d, _n, factor in rows)
        if not has_regular and key in plain:
            rows.append((plain[key], plain[key].name, ONE))
    for _key, rows in worded.items():
        if len({factor for _dish, _display, factor in rows}) < 2:
            continue
        rows.sort(key=lambda row: row[2])
        base_factor = ONE if any(f == ONE for _d, _n, f in rows) else rows[-1][2]
        base_taken = False
        members = []
        for dish, _display, factor in rows:
            is_base = factor == base_factor and not base_taken
            base_taken = base_taken or is_base
            members.append(
                {
                    "sell_item": dish.id,
                    "name": dish.name,
                    "factor": str(factor),
                    "count": None,
                    "is_base": is_base,
                }
            )
        suggestions.append(
            {"name": rows[0][1], "unit_word": "", "source": "words", "members": members}
        )
    suggestions.sort(key=lambda g: g["name"])
    return suggestions


def _scaled(quantity: Decimal, ratio: Decimal) -> Decimal:
    return (quantity * ratio).quantize(THREE, rounding=ROUND_HALF_UP)


def _has_main(item: SellItem) -> bool:
    return item.ingredients.filter(stock_item__is_consumable=False).exists() or item.bases.exists()


def _set_recipe_status(item: SellItem) -> None:
    status = RecipeStatus.CONFIRMED if _has_main(item) else RecipeStatus.NONE
    if item.recipe_status != status:
        item.recipe_status = status
        item.save(update_fields=["recipe_status"])


def apply_to_members(group: SizeGroup) -> None:
    """Rewrite every automatic size from the base: each line's amount times (this size / base size).
    A size set by hand (`is_manual`) is left exactly as it is."""
    members = list(group.members.select_related("sell_item"))
    base = next((m for m in members if m.is_base), None)
    if base is None or base.factor <= 0:
        return
    lines = list(base.sell_item.ingredients.select_related("stock_item"))
    bases = list(base.sell_item.bases.all())
    for member in members:
        if member.is_base or member.is_manual:
            continue
        ratio = member.factor / base.factor
        item = member.sell_item
        item.ingredients.all().delete()
        item.bases.all().delete()
        SellItemIngredient.objects.bulk_create(
            SellItemIngredient(
                sell_item=item, stock_item=line.stock_item, quantity=_scaled(line.quantity, ratio)
            )
            for line in lines
        )
        SellItemBase.objects.bulk_create(
            SellItemBase(sell_item=item, base=use.base, quantity=_scaled(use.quantity, ratio))
            for use in bases
        )
        _set_recipe_status(item)


def after_recipe_edit(item: SellItem) -> None:
    """A recipe was saved on `item`. The base: its automatic sizes follow. Any other size: it was set
    by hand, so it stops following the base."""
    member = SizeGroupMember.objects.filter(sell_item=item).select_related("group").first()
    if member is None:
        return
    if member.is_base:
        apply_to_members(member.group)
    elif not member.is_manual:
        member.is_manual = True
        member.save(update_fields=["is_manual"])


@transaction.atomic
def create_group(
    business, name: str, unit_word: str, members: list[dict], base_id: int
) -> SizeGroup:
    group = SizeGroup.objects.create(business=business, name=name, unit_word=unit_word)
    SizeGroupMember.objects.bulk_create(
        SizeGroupMember(
            group=group,
            sell_item_id=row["sell_item"],
            factor=row["factor"],
            count=row.get("count"),
            is_base=row["sell_item"] == base_id,
        )
        for row in members
    )
    apply_to_members(group)
    return group


def serialize_group(group: SizeGroup) -> dict:
    from .units import display_quantity

    members = list(group.members.select_related("sell_item").order_by("factor", "id"))
    base = next((m for m in members if m.is_base), None)

    def line(ingredient, per: Decimal = ONE) -> dict:
        quantity = ingredient.quantity / per
        shown, unit = display_quantity(quantity, ingredient.stock_item.unit)
        return {
            "stock_item": ingredient.stock_item_id,
            "name": ingredient.stock_item.name,
            "unit": ingredient.stock_item.unit,
            "quantity": str(quantity),
            "display_quantity": str(shown),
            "display_unit": unit,
            "is_consumable": ingredient.stock_item.is_consumable,
        }

    rows = []
    for member in members:
        item = member.sell_item
        lines = list(item.ingredients.select_related("stock_item"))
        rows.append(
            {
                "sell_item": item.id,
                "name": item.name,
                "selling_price": str(item.selling_price),
                "factor": str(member.factor),
                "count": str(member.count) if member.count is not None else None,
                "is_base": member.is_base,
                "is_manual": member.is_manual,
                "recipe_status": item.recipe_status,
                "ingredients": [line(i) for i in lines],
            }
        )
    per_unit = []
    if base is not None and base.count and base.count > 0:
        per_unit = [
            line(i, base.count) for i in base.sell_item.ingredients.select_related("stock_item")
        ]
    return {
        "id": group.id,
        "name": group.name,
        "unit_word": group.unit_word,
        "members": rows,
        "per_unit": per_unit,
    }
