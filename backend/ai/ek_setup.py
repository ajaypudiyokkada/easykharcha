"""Step EK-4a: turns recipe_composer.suggest_setup's internal result into the owner-facing shape
EkSetupDetailView returns, and builds suggest_setup's own dish input from the business's current
(confirmed, edited, un-deleted) sell items — see EkSetupRun's docstring for why that's the input
instead of re-reading the original scan. Nothing here calls the AI provider or touches the
database beyond reading SellItem/StockItem rows; ai/jobs.py's process_ek_setup_run is the only
caller."""

import re
from decimal import Decimal

from stock.units import display_quantity

from .ingredient_names import display_name, match_key, split_note
from .matching import normalise, unit_family
from .models import EkSetupRun

_SLUG_NON_WORD = re.compile(r"[^a-z0-9]+")


def _slugify(text: str, used: set[str]) -> str:
    base = _SLUG_NON_WORD.sub("-", text.lower()).strip("-") or "item"
    slug = base
    suffix = 2
    while slug in used:
        slug = f"{base}-{suffix}"
        suffix += 1
    used.add(slug)
    return slug


def build_dish_input(business, scan=None) -> tuple[list[dict], dict[str, int]]:
    """The owner's confirmed dish list: every active SellItem on this business right now — a
    deleted dish was never created or is deactivated, so it's already absent; an edited dish shows
    its current (edited) name. Items sold as bought have no recipe to suggest, so they are left
    out. Returns (dishes for suggest_setup, dish_id by normalised name)."""
    rows = business.sell_items.filter(active=True).exclude(item_kind="bought")
    # A "Suggest recipes with AI" run started later from What you sell covers only the dishes the
    # owner picked (kept on its scan row); a run after a menu scan covers every dish, as before.
    picked = ((scan.result or {}).get("ek_dish_ids") if scan is not None else None) or None
    if picked:
        rows = rows.filter(id__in=picked)
    rows = rows.values_list("id", "name")
    dish_id_by_norm = {normalise(name): dish_id for dish_id, name in rows}
    dishes = [{"name": name} for _dish_id, name in rows]
    return dishes, dish_id_by_norm


def _display(qty, unit: str) -> dict:
    display_qty, display_unit = display_quantity(Decimal(str(qty)), unit)
    return {"display_qty": str(display_qty), "display_unit": display_unit}


_INTERNAL_SUFFIX = re.compile(r"\s*\([a-z0-9_]+\)\s*$")


def owner_family_name(name: str) -> str:
    """ "Chicken Roll family (rice_bread)" -> "Chicken Roll family": a family's internal key (the dish
    type that told two same-named families apart) is never shown to an owner."""
    return _INTERNAL_SUFFIX.sub("", name).strip() or name


def _dish_ref(name: str, dish_id_by_norm: dict[str, int]) -> dict:
    return {"dish_id": dish_id_by_norm.get(normalise(name)), "name": name}


def _unique_family_name(name: str, shown: set[str]) -> str:
    """Two families can lose their internal suffix and end up with the same name: number the later."""
    candidate, number = name, 2
    while candidate in shown:
        candidate = f"{name} {number}"
        number += 1
    shown.add(candidate)
    return candidate


def build_owner_result(raw: dict, dish_id_by_norm: dict[str, int], business=None) -> dict:
    """raw is suggest_setup's own return shape. Maps every dish name back to the owner's own
    dish_id, formats every quantity through stock/units.py's shared display helpers, and drops
    anything cost/model/vendor-related — never exposed to the owner. `business` looks a matched
    ingredient's own unit/low-stock category up (ai.matching's g/ml/pieces vocabulary, same as a
    "new" ingredient's own unit_family, not stock/units.py's weight/volume/count one) — optional
    only so this stays easy to call from a script/test with no business in hand."""
    used_keys: set[str] = set()

    matched_stock_info: dict[int, tuple[str, str]] = {}
    matched_ids = [entry["stock_item_id"] for entry in raw["ingredients"]["matched"]]
    if business is not None and matched_ids:
        matched_stock_info = {
            row_id: (unit_family(unit), category)
            for row_id, unit, category in business.stock_items.filter(
                id__in=matched_ids
            ).values_list("id", "unit", "low_stock_category")
        }

    # Every line name is shown as the stock item it is linked to (and written plainly): the prep note
    # ("sliced") moves to `note`, and `written_as` carries the name EK used when it differs from the
    # linked item's own name, so the owner can see "Maida (you call it Refined Flour)".
    name_by_key: dict[str, str] = {}
    for entry in raw["ingredients"]["matched"]:
        name_by_key[match_key(entry["stock_item_name"])] = entry["stock_item_name"]
    for entry in raw["ingredients"]["new"]:
        name_by_key.setdefault(match_key(entry["name"]), entry["name"])

    def _resolve_line(raw_name: str) -> dict:
        plain, note = split_note(raw_name)
        written = display_name(raw_name)
        linked = name_by_key.get(match_key(plain), written)
        return {
            "name": linked,
            "note": note,
            "written_as": written if normalise(written) != normalise(linked) else "",
        }

    best_sellers = [
        {
            "key": _slugify(pick["name"], used_keys),
            **_dish_ref(pick["name"], dish_id_by_norm),
            "reason": pick.get("reason", ""),
            "preselected": True,
        }
        for pick in raw["best_sellers"]
    ]

    bases = []
    for base in raw["bases"]:
        bases.append(
            {
                "key": _slugify(base["name"], used_keys),
                "name": base["name"],
                "kind": base.get("type", ""),
                "per_1000_formula": [
                    {**_resolve_line(ing["name"]), **_display(ing["qty"], ing["unit"])}
                    for ing in base["batch_ingredients"]
                ],
                "dishes": [
                    {
                        **_dish_ref(use["dish"], dish_id_by_norm),
                        "portion_display": "{display_qty} {display_unit}".format(
                            **_display(use["grams_per_portion"], "g")
                        ),
                    }
                    for use in base["used_by"]
                ],
            }
        )

    families = []
    shown_names: set[str] = set()
    dishes_without_suggestion = []
    for family in raw["families"]:
        if family.get("ai_failed"):
            dishes_without_suggestion.extend(
                _dish_ref(name, dish_id_by_norm) for name in family["dishes"]
            )
        members = []
        for member in family["members"]:
            qty_display = ""
            if member["main_item_name"] and member["qty"]:
                d = _display(member["qty"], member["main_item_unit"])
                qty_display = f"{d['display_qty']} {d['display_unit']}"
            main_line = _resolve_line(member["main_item_name"]) if member["main_item_name"] else {}
            members.append(
                {
                    **_dish_ref(member["dish_name"], dish_id_by_norm),
                    "main_item": main_line.get("name", ""),
                    "main_note": main_line.get("note", ""),
                    "main_written_as": main_line.get("written_as", ""),
                    "qty_display": qty_display,
                    "check_amount": bool(member.get("check_amount")),
                }
            )
        other_ingredients = [
            {
                **_resolve_line(ing["name"]),
                **_display(ing["amount"], ing["unit"]),
                "check_amount": bool(ing.get("check_amount")),
            }
            for ing in (family["ingredients"] + family["minor_ingredients"])
        ]
        families.append(
            {
                "key": _slugify(family["name"], used_keys),
                "name": _unique_family_name(owner_family_name(family["name"]), shown_names),
                "members": members,
                "bases_used": [
                    {
                        "base": use["base"],
                        "portion_display": "{display_qty} {display_unit}".format(
                            **_display(use["grams_per_portion"], "g")
                        ),
                    }
                    for use in family["bases_used"]
                ],
                "other_ingredients": other_ingredients,
            }
        )

    ingredients = []
    for entry in raw["ingredients"]["matched"]:
        fam, category = matched_stock_info.get(entry["stock_item_id"], ("", ""))
        ingredients.append(
            {
                "key": _slugify(entry["stock_item_name"], used_keys),
                "name": entry["stock_item_name"],
                "unit_family": fam,
                "low_stock_category": category,
                "matched_item_id": entry["stock_item_id"],
                "used_in": entry["used_in"],
            }
        )
    for entry in raw["ingredients"]["new"]:
        ingredients.append(
            {
                "key": _slugify(entry["name"], used_keys),
                "name": entry["name"],
                "unit_family": entry["unit_family"],
                "low_stock_category": entry["low_stock_category"],
                "matched_item_id": None,
                "used_in": entry["used_in"],
            }
        )

    return {
        "best_sellers": best_sellers,
        "bases": bases,
        "families": families,
        "ingredients": ingredients,
        "estimate_note": "Every quantity here is an estimate — check it before you rely on it.",
        "incomplete": raw.get("incomplete", False),
        "dishes_without_suggestion": dishes_without_suggestion,
    }


def save_cost_summary(run: EkSetupRun, cost_summary: dict) -> None:
    run.call_count = cost_summary["calls"]
    run.input_tokens = cost_summary["input_tokens"]
    run.output_tokens = cost_summary["output_tokens"]
    run.est_cost_usd = Decimal(cost_summary["est_cost_usd"])
