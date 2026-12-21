"""Server-side name matching — the model's matched_stock_name is only a hint (prompts.py asks for
it, but never trusts it); the actual stock-item link is always resolved here, normalised and fuzzy,
against this business's own stock items."""

import difflib
import re

from .ingredient_names import is_clean_name, match_key

_WHITESPACE = re.compile(r"\s+")

FUZZY_CUTOFF = 0.82

# Every stock Unit (stock/models.py) grouped into the three per-portion units a recipe ingredient
# can use (schemas.IngredientSuggestion) — recipe_messages tells the model which family a matched
# stock item belongs to, since the backend never converts between units itself.
# Step U1b-1 (Decision 5): `bottle` is a count-family pack unit now, not a volume one — a business
# counts bottles as discrete pieces, so it's deliberately absent here and falls through to the
# "pieces" default below, same as piece/dozen/sheet/etc.
_UNIT_FAMILY_BY_UNIT = {
    "kg": "g",
    "g": "g",
    "tonne": "g",
    "L": "ml",
    "ml": "ml",
}


def normalise(name: str) -> str:
    return _WHITESPACE.sub(" ", name.strip().lower())


def unit_family(unit: str) -> str:
    return _UNIT_FAMILY_BY_UNIT.get(unit, "pieces")


def existing_dish_names(business) -> set[str]:
    return {normalise(name) for name in business.sell_items.values_list("name", flat=True)}


def stock_items_by_normalised_name(
    business, include_inactive: bool = True
) -> dict[str, tuple[int, str, str]]:
    """Keyed by ingredient_names.match_key (case, plural, brackets and alias names all collapse), and
    turned-off items are included: a turned-off item still owns its name, so a recipe line links to
    it (apply turns it back on) instead of creating a twin. Active items win a key clash."""
    items = (
        business.stock_items.all() if include_inactive else business.stock_items.filter(active=True)
    )
    rows = items.values_list("id", "name", "unit", "active")
    # Later entries win a key clash: an active item beats a turned-off one, and an item named
    # plainly ("Green chilli") beats one with prep words ("Green chilli, chopped").
    ordered = sorted(rows, key=lambda r: (r[3], is_clean_name(r[1]), -r[0]))
    return {match_key(name): (item_id, name, unit) for item_id, name, unit, _active in ordered}


def match_stock_item(stock_by_norm: dict[str, tuple[int, str, str]], name_hint: str | None):
    """Returns (stock_item_id, stock_item_name, unit) for the best match, or None."""
    if not name_hint:
        return None
    key = match_key(name_hint)
    if key in stock_by_norm:
        return stock_by_norm[key]
    close = difflib.get_close_matches(key, stock_by_norm.keys(), n=1, cutoff=FUZZY_CUTOFF)
    return stock_by_norm[close[0]] if close else None
