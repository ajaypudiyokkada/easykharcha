"""Step EK-3: after the menu is read and bases are found (base_discovery.discover_bases), this
proposes (1) which dishes to set up first, (2) one recipe per dish FAMILY (dishes that share a
recipe shape, e.g. "all Manchurian-style starters"), and (3) the ingredient list those recipes and
bases need, matched to the owner's existing stock items or proposed as new. Backend only — nothing
here writes to StockItem/SellItem/Recipe, see suggest_setup's docstring. All AI output passes through
schemas.py validation and this module's own sanity rules before being trusted; nothing is invented
that wasn't in the dish list or a sector's own knowledge library."""

import hashlib
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from decimal import Decimal

from django.conf import settings

from . import limits
from .base_discovery import _word_tokens, discover_bases
from .classification import classify_dishes
from .exceptions import AiDailyLimitReached, AiUnavailable
from .ingredient_names import display_name, name_words, split_note
from .knowledge import load_library
from .matching import match_stock_item, normalise, stock_items_by_normalised_name, unit_family
from .models import AiFamilyRecipeCache, AiUsageKind
from .prompts import FAMILY_RECIPE_PROMPT_VERSION
from .provider import compose_family_recipe as provider_compose_family_recipe
from .provider import merge_ingredients as provider_merge_ingredients
from .provider import pick_best_sellers as provider_pick_best_sellers
from .provider.errors import AiProviderCallError, AiSchemaError

logger = logging.getLogger(__name__)

# Step EK-4a2: a menu with many distinct recipe shapes makes one family-recipe call each (up to
# MAX_FAMILIES_PER_MENU) — real-run testing found a single transient provider failure (429/529/
# timeout, past provider/base.py's own retry+fallback) anywhere in that loop aborted the whole run,
# throwing away every already-cached family. A failed family is skipped instead (its dishes end up
# with no main item, same shape as a dish the model legitimately gave none), and only a genuinely
# broken run (more than this fraction of families failing) still fails outright.
MAX_FAMILY_FAILURE_RATIO = 0.20

# Step EK-3b Fix B: raised from 25 — a family-recipe call costs about Rs 0.2, so the real limit is
# how many genuinely distinct recipe shapes a menu has, not AI spend. _merge_small_families still
# merges same-type families first whenever the cap is actually hit.
MAX_FAMILIES_PER_MENU = 60
# How many family AI calls run at once during setup (each is an HTTP call, so threads are enough).
MAX_PARALLEL_FAMILY_CALLS = 4

# A dish that names one of these must include it (and it is the main item). Used only when the AI
# left it out: (display name, unit, a plain per-portion amount). Owners check every amount anyway.
_DISH_NAMED_DEFAULTS = (
    ("Chicken", "g", 120.0),
    ("Paneer", "g", 80.0),
    ("Mutton", "g", 120.0),
    ("Fish", "g", 120.0),
    ("Prawn", "g", 100.0),
    ("Egg", "pieces", 1.0),
    ("Potato", "g", 100.0),
    ("Noodles", "g", 150.0),
    ("Rice", "g", 150.0),
    ("Curd", "g", 100.0),
    ("Cheese", "g", 30.0),
    ("Mushroom", "g", 80.0),
    ("Gobi", "g", 100.0),
    ("Corn", "g", 50.0),
    ("Tofu", "g", 80.0),
)


def _dish_named_ingredient(dish_name: str, shared: list[dict], excluded_keys: set[str]):
    """The ingredient a dish's own name promises ("Noodles" for Hakka Noodles, "Curd" for Curd Rice):
    ("shared", line) when the family's shared lists already have it, ("default", (name, unit, qty))
    when they don't, or None. A base-covered ingredient never counts."""
    dish_words = name_words(dish_name)
    best = None
    for line in shared:
        words = name_words(line["name"])
        if words and words <= dish_words and (best is None or len(words) > len(best[0])):
            best = (words, line)
    if best is not None:
        return "shared", best[1]
    for name, unit, qty in _DISH_NAMED_DEFAULTS:
        words = name_words(name)
        if words <= dish_words and _merge_key(name) not in excluded_keys:
            return "default", (name, unit, qty)
    return None


def _ensure_dish_ingredients(
    members: list[dict],
    ingredients: list[dict],
    minor_ingredients: list[dict],
    excluded_keys: set[str],
    flags: list[str],
    corrections: list[str],
) -> None:
    """After the AI answers: a dish named for an ingredient must use it, and it should be the main
    item. Fills an empty main from the matching line (or a default), and adds a missing one. A shared
    line is only moved into the main item when the family has one dish — otherwise it would leave
    the other dishes without it."""
    single = len(members) == 1
    for member in members:
        named = _dish_named_ingredient(
            member["dish_name"], ingredients + minor_ingredients, excluded_keys
        )
        if named is None:
            continue
        kind, found = named
        main = member["main_item_name"]
        label = found["name"] if kind == "shared" else found[0]
        if main and name_words(label) <= name_words(main):
            continue  # the main item already is it
        if kind == "shared":
            if main or not single:
                continue  # already in the recipe through the shared list
            for bucket in (ingredients, minor_ingredients):
                if found in bucket:
                    bucket.remove(found)
            member.update(
                main_item_name=found["name"],
                main_item_unit=found["unit"],
                qty=float(found["amount"]),
            )
            corrections.append(f'"{member["dish_name"]}": {found["name"]} set as its main item')
            continue
        name, unit, qty = found
        if not main:
            member.update(main_item_name=name, main_item_unit=unit, qty=qty)
            corrections.append(f'"{member["dish_name"]}": {name} set as its main item')
        elif single:
            ingredients.append(
                {
                    "name": name,
                    "amount": qty,
                    "unit": unit,
                    "role": "main",
                    "confidence": 0.5,
                    "matched_stock_name": None,
                }
            )
            corrections.append(f'"{member["dish_name"]}": {name} added')
        else:
            flags.append(f'check this: "{member["dish_name"]}" has no {name} in its recipe')


MIN_BEST_SELLERS = 8
MAX_BEST_SELLERS = 12
MIN_BEST_SELLER_CATEGORIES = 4

# A dish's classify_dishes `type` (ai/knowledge/dish_types.json) rolled up into the coarser grouping
# the best-seller picker and the family composer both show the owner — every type not listed here
# (or an empty/unknown one) falls back to "other".
_CATEGORY_BY_TYPE = {
    "fried_starter_tossed": "starter",
    "fried_starter_dry": "starter",
    "plain_fried_snack": "starter",
    "dry_masala_fry": "starter",
    "grilled_tandoori": "starter",
    "veg_starter_snack": "starter",
    "soup": "starter",
    "salad": "starter",
    "gravy_nonveg": "main",
    "gravy_veg": "main",
    "gravy_makhani": "main",
    "gravy_chinese": "main",
    "gravy_thai": "main",
    "butter_garlic": "main",
    "dal": "main",
    "rice_plain": "rice_bread",
    "rice_fried": "rice_bread",
    "noodles": "rice_bread",
    "bread_dough": "rice_bread",
    "bread_maida": "rice_bread",
    "beverage": "drink",
    "dessert": "dessert",
}

# Step EK-3b Fix C: these ranges are deliberately generous — a real whole-item portion (a whole
# tandoori chicken, a big thali rice mound) can legitimately be large; the point is only to catch a
# genuinely broken number (e.g. 50,000 g), never a real-but-big one (e.g. 1,000 g).
_MIN_QTY_BY_UNIT = {"g": 5.0, "ml": 5.0, "pieces": 1.0}
_MAX_QTY_BY_UNIT = {"g": 1500.0, "ml": 1000.0, "pieces": 20.0}
_DEFAULT_QTY_BY_UNIT = {"g": 150.0, "ml": 150.0, "pieces": 1.0}

# Step EK-3b Fix A: a dish named with one of these must never get a meat/fish/prawn main item, and
# the other way round — a mismatch (whichever side the model got wrong) is dropped, never trusted.
_VEG_MARKERS = {"veg", "egg", "paneer", "gobi", "mushroom"}
_PROTEIN_MARKERS = {"chicken", "fish", "pork", "mutton", "prawn"}

# Step EK-3d Fix D: a dish explicitly named "Mixed" (e.g. "Mixed Fried Rice") uses several proteins
# at once in a real kitchen — a single main item the model may have given it (e.g. "Chicken") is
# always wrong and dropped, but silently, never through _main_item_mismatch's flagged path, since
# this isn't an ambiguous veg/protein mismatch to report — it's an expected, understood case.
_MIXED_MARKERS = {"mixed"}


def _has_marker(text: str, markers: set[str]) -> bool:
    norm = normalise(text)
    return any(re.search(rf"\b{re.escape(m)}\b", norm) for m in markers)


def _main_item_mismatch(dish_name: str, main_item_name: str) -> bool:
    if not main_item_name:
        return False
    dish_is_veg = _has_marker(dish_name, _VEG_MARKERS)
    dish_is_protein = _has_marker(dish_name, _PROTEIN_MARKERS)
    item_is_veg = _has_marker(main_item_name, _VEG_MARKERS)
    item_is_protein = _has_marker(main_item_name, _PROTEIN_MARKERS)
    return (dish_is_veg and item_is_protein) or (dish_is_protein and item_is_veg)


# Prep-descriptor words stripped before merging two ingredient names as "the same thing" (Onion vs
# Onion Chopped) — never strips a word that changes what the ingredient actually is.
_DESCRIPTOR_WORDS = {
    "chopped",
    "sliced",
    "diced",
    "minced",
    "crushed",
    "grated",
    "julienned",
    "cubed",
    "fresh",
    "whole",
    "ground",
    "paste",
}

# Step EK-3b Fix E: a short, reviewed, whole-word keyword table (not substring matching — "cabbage"
# must never match "bag", see _keyword_hit below) across four categories. Step EK-3c: _guess_low_
# stock_category now checks dry_staples BEFORE perishable/fresh_semi (packaging still checked first
# of all) — a processed/dried form (coconut OIL, tomato SAUCE, coriander POWDER, bread CRUMBS) must
# win over the fresh ingredient it's made from, which the old perishable/fresh_semi-first order got
# backwards (real-run bug: coconut oil and tomato sauce both came out fresh_semi).
_PERISHABLE_KEYWORDS = {
    "meat",
    "chicken",
    "mutton",
    "pork",
    "bacon",
    "sausage",
    "sausages",
    "fish",
    "prawn",
    "egg",
    "milk",
    "curd",
    "yogurt",
    "paneer",
    "cream",
    "butter",
    "ginger",
    "garlic",
    "bread",
    "coriander",
    "mint",
    "lettuce",
    "capsicum",
    "gobi",
    "mushroom",
    "lemon",
    "curry leaves",
    "spinach",
    "babycorn",
    "baby corn",
    "broccoli",
    "cucumber",
    "banana",
    "watermelon",
    "water melon",
    "pineapple",
    "fruit",
    "chilli",
    "peas",
    "corn",
    "vegetable",
    "vegetables",
}
_FRESH_SEMI_KEYWORDS = {"carrot", "cabbage", "onion", "potato", "coconut", "tomato"}
_DRY_STAPLE_KEYWORDS = {
    "rice",
    "atta",
    "maida",
    "cornflour",
    "sugar",
    "salt",
    "oil",
    "vinegar",
    "sauce",
    "spice",
    "masala",
    "flour",
    "lentil",
    "dal",
    "besan",
    "sooji",
    "tea",
    "coffee",
    "powder",
    "extract",
    "essence",
    "crumbs",
    "ketchup",
}
_PACKAGING_KEYWORDS = {"box", "bag", "napkin", "foil", "container", "cleaning", "tissue", "wrap"}


def _keyword_hit(norm: str, keywords: set[str]) -> bool:
    """Whole-word match only — Fix E's real bug was substring matching (e.g. "cabbage" matching the
    packaging keyword "bag" mid-word, "ginger"/"garlic"/"carrot" never being in any perishable/fresh
    list at all and silently falling through to dry_staples)."""
    return any(re.search(rf"\b{re.escape(kw)}\b", norm) for kw in keywords)


def category_for_type(dish_type: str) -> str:
    return _CATEGORY_BY_TYPE.get(dish_type, "other")


def _keyword_score(name_norm: str, keywords: list[str]) -> int:
    return sum(1 for kw in keywords if kw in name_norm)


def _shortlist(dishes: list[dict], classifications: dict[str, dict], library: dict) -> list[dict]:
    """Library-keyword-ranked candidates, grouped by category, used to build the one small AI call's
    input — never the whole menu, to keep that call cheap."""
    keywords = library.get("popular_keywords", [])
    by_category: dict[str, list[tuple[int, dict]]] = {}
    for dish in dishes:
        info = classifications.get(normalise(dish["name"]), {})
        category = category_for_type(info.get("type", ""))
        score = _keyword_score(normalise(dish["name"]), keywords) * 10 + int(
            info.get("confidence", 0) * 10
        )
        by_category.setdefault(category, []).append((score, dish))

    shortlist = []
    for category, scored in by_category.items():
        scored.sort(key=lambda pair: -pair[0])
        for _score, dish in scored[:8]:
            shortlist.append({"name": dish["name"], "category": category})
    return shortlist


def pick_best_sellers(
    dishes: list[dict],
    classifications: dict[str, dict],
    sector: str,
    business=None,
    *,
    pick_fn=None,
) -> dict:
    """Returns {"best_sellers": [{"name", "category", "reason"}], "usage": [...]}. Library-keyword
    scoring builds the shortlist, one AI call narrows it down; any pick the model returns that isn't
    an exact (normalised) match to a real dish in the shortlist is dropped (F: never invent a dish).
    If the survivors don't reach MIN_BEST_SELLERS or MIN_BEST_SELLER_CATEGORIES, the gap is filled
    deterministically from the same ranked shortlist, round-robin by category."""
    library = load_library(sector)
    shortlist = _shortlist(dishes, classifications, library)
    shortlist_by_norm = {normalise(item["name"]): item for item in shortlist}
    usage: list[dict] = []
    picks: list[dict] = []
    seen: set[str] = set()

    can_call_ai = bool(shortlist) and (business is None or not limits.monthly_cost_cap_exceeded())
    if can_call_ai:
        pick = pick_fn or provider_pick_best_sellers
        try:
            result = pick(shortlist, sector)
        except (AiProviderCallError, AiSchemaError) as exc:
            # The deterministic round-robin fill below covers the gap the same way it covers a
            # model that simply didn't pick enough — a failed call here must not fail the run.
            logger.warning(
                "ai_best_sellers_failed exc_type=%s msg=%s", type(exc).__name__, str(exc)[:500]
            )
            result = None
        if result is not None:
            usage.append(
                {
                    "model": result.model,
                    "input_tokens": result.input_tokens,
                    "output_tokens": result.output_tokens,
                    "used_fallback": result.used_fallback,
                }
            )
            if business is not None:
                limits.record_usage(
                    business=business,
                    kind=AiUsageKind.SETUP_BEST_SELLERS,
                    model=result.model,
                    input_tokens=result.input_tokens,
                    output_tokens=result.output_tokens,
                )
            for raw_pick in result.data["picks"]:
                key = normalise(raw_pick["name"])
                if key not in shortlist_by_norm or key in seen:
                    continue
                seen.add(key)
                picks.append(
                    {
                        "name": shortlist_by_norm[key]["name"],
                        "category": shortlist_by_norm[key]["category"],
                        "reason": raw_pick.get("reason", ""),
                    }
                )

    categories_covered = {p["category"] for p in picks}
    if len(picks) < MIN_BEST_SELLERS or len(categories_covered) < MIN_BEST_SELLER_CATEGORIES:
        remaining_by_category: dict[str, list[dict]] = {}
        for item in shortlist:
            if normalise(item["name"]) in seen:
                continue
            remaining_by_category.setdefault(item["category"], []).append(item)
        while len(picks) < MAX_BEST_SELLERS and any(remaining_by_category.values()):
            for category in list(remaining_by_category):
                bucket = remaining_by_category[category]
                if not bucket:
                    del remaining_by_category[category]
                    continue
                item = bucket.pop(0)
                picks.append(
                    {
                        "name": item["name"],
                        "category": item["category"],
                        "reason": "a commonly popular dish",
                    }
                )
                seen.add(normalise(item["name"]))
                if len(picks) >= MAX_BEST_SELLERS:
                    break

    return {"best_sellers": picks[:MAX_BEST_SELLERS], "usage": usage}


def _family_key_for(dish: dict, classification: dict) -> tuple[str, str]:
    """(type, family-or-type) — grouping key for build_families. A dish with no family tag from
    classify_dishes groups by its type alone (e.g. every "rice_fried" dish is one family even with
    no specific style tag)."""
    dish_type = classification.get("type", "other")
    family_tag = classification.get("family") or dish_type
    return dish_type, family_tag


def _family_label(family_tag: str) -> str:
    return f"{family_tag.title()} family"


def _family_outliers(dish_names: list[str]) -> set[str]:
    """Step EK-3d Fix E: finds any dish in a (type, family_tag) group that doesn't actually share the
    group's own majority "signature" word(s) with the rest — the real-run bug was an AI family tag
    ("prawn pepper") loosely applied to dishes that share only ONE of its two words (Golden Fry Prawns
    has "prawn" but not "pepper") or none at all (Fish Fingers, Crispy Corn). Needs the GROUP's own
    member names to agree on a signature, never the tag text itself (a tag like "south indian" may
    never appear verbatim in any dish name at all, so matching against the tag itself would wrongly
    reject perfectly good groupings). Only runs on groups of 3+ — too few members to tell a genuine
    majority signature from coincidence otherwise, so a 1-2 dish family is always left alone."""
    if len(dish_names) < 3:
        return set()
    word_sets = [_word_tokens(n) for n in dish_names]
    word_counts: dict[str, int] = {}
    for words in word_sets:
        for word in words:
            if len(word) >= 3:
                word_counts[word] = word_counts.get(word, 0) + 1
    threshold = (len(dish_names) + 1) // 2
    signature = {word for word, count in word_counts.items() if count >= threshold}
    if not signature:
        return set()
    outliers = {
        name for name, words in zip(dish_names, word_sets, strict=True) if not signature <= words
    }
    if len(outliers) > len(dish_names) // 2:
        return set()  # the "signature" itself is actually the minority — don't trust it
    return outliers


def build_families(dishes: list[dict], classifications: dict[str, dict]) -> list[dict]:
    """Groups dishes sharing a recipe shape (same classify_dishes family tag, or the same type when
    there's no tag) into families. Step EK-3d Fix E: any dish that's an outlier against its own
    group's majority word signature (_family_outliers) is pulled out into a fallback bucket instead
    (a starter-type orphan becomes "Fried starters"; any other type becomes "<Category> family")
    rather than trusting a sloppy AI-reported grouping. Any two families that still end up sharing one
    display name (the same tag reached from two different dish types) are merged into one. Returns
    [{"name", "type", "dishes": [names]}], ordered by family size descending (largest families first —
    the ones most worth the owner's attention)."""
    groups: dict[tuple[str, str], list[str]] = {}
    for dish in dishes:
        info = classifications.get(normalise(dish["name"]), {"type": "other", "family": ""})
        key = _family_key_for(dish, info)
        groups.setdefault(key, []).append(dish["name"])

    fallback: dict[str, list[str]] = {}
    cleaned_groups: dict[tuple[str, str], list[str]] = {}
    for (dish_type, family_tag), names in groups.items():
        outliers = _family_outliers(names)
        kept_names = [n for n in names if n not in outliers]
        if kept_names:
            cleaned_groups[(dish_type, family_tag)] = kept_names
        for name in outliers:
            category = category_for_type(dish_type)
            label = "Fried starters" if category == "starter" else f"{category.title()} family"
            fallback.setdefault(label, []).append(name)
    groups = cleaned_groups

    name_counts: dict[str, int] = {}
    for _dish_type, family_tag in groups:
        label = _family_label(family_tag)
        name_counts[label] = name_counts.get(label, 0) + 1

    families: list[dict] = []
    for (dish_type, family_tag), names in groups.items():
        label = _family_label(family_tag)
        if name_counts[label] > 1:
            label = f"{label} ({category_for_type(dish_type)})"
        families.append({"name": label, "type": dish_type, "dishes": names})
    for label, names in fallback.items():
        families.append({"name": label, "type": "other", "dishes": names})

    # Fix E: unique names — any two families still sharing one display name (a suffix collision, or a
    # fallback bucket matching an already-named family) are merged into one, dish lists unioned.
    merged: dict[str, dict] = {}
    order: list[str] = []
    for family in families:
        if family["name"] in merged:
            merged[family["name"]]["dishes"] += family["dishes"]
        else:
            merged[family["name"]] = family
            order.append(family["name"])
    families = [merged[name] for name in order]
    families.sort(key=lambda f: -len(f["dishes"]))
    return families


def _merge_small_families(families: list[dict], cap: int) -> list[dict]:
    """Over the cap: exhausts every possible same-`type` merge FIRST (so every merged "family" still
    shares one real recipe shape), one smallest-pair at a time across the whole list — not just
    relative to whichever family happens to be globally smallest, which could force a premature
    cross-type merge while an unrelated same-type pair elsewhere was still available. Only once no
    two remaining families share a type does it fall back to merging the smallest families overall,
    regardless of type, as a last resort to reach the cap."""
    families = [dict(f) for f in families]

    def _merge_smallest_pair(same_type_only: bool) -> bool:
        families.sort(key=lambda f: len(f["dishes"]))
        for smallest in families:
            match = next(
                (
                    f
                    for f in families
                    if f is not smallest and (not same_type_only or f["type"] == smallest["type"])
                ),
                None,
            )
            if match is not None:
                match["dishes"] = match["dishes"] + smallest["dishes"]
                families.remove(smallest)
                return True
        return False

    while len(families) > cap and _merge_smallest_pair(same_type_only=True):
        pass
    while len(families) > cap and _merge_smallest_pair(same_type_only=False):
        pass

    families.sort(key=lambda f: -len(f["dishes"]))
    return families


def _sanitise_main_item_qty(name: str, unit: str, qty: float) -> tuple[str, float, str | None]:
    """Returns (unit, qty, correction_message_or_None). Fix C: qty<=0 is handled by the caller before
    this is ever called — 0 means "not used", never an error. Only a genuinely implausible NONZERO
    amount for its unit falls back to the library default, and every fallback is reported in
    corrections — never silently. Eggs are always tracked in pieces, whatever unit the model gave."""
    if _has_marker(name, {"egg"}):
        unit = "pieces"
    low = _MIN_QTY_BY_UNIT.get(unit, 0.0)
    high = _MAX_QTY_BY_UNIT.get(unit, float("inf"))
    if low <= qty <= high:
        return unit, qty, None
    default = _DEFAULT_QTY_BY_UNIT.get(unit, qty)
    return (
        unit,
        default,
        f"{name}: {qty:g} {unit} per portion looked wrong, used the default {default:g} instead",
    )


_SOY_SAUCE_VARIANTS = {"dark soy sauce", "light soy sauce"}

# Tap water is never a stock item (nobody buys it): dropped from every suggested recipe. Bottled water
# is a real stock item, but only a "Water bottle" dish sells it, so it stays only there.
_TAP_WATER = {
    "water",
    "hot water",
    "cold water",
    "warm water",
    "lukewarm water",
    "tap water",
    "drinking water",
    "boiled water",
    "filtered water",
    "chilled water",
    "ice water",
    "normal water",
    "plain water",
}
_BOTTLED_WATER = {"bottled water", "water bottle", "packaged water", "mineral water"}
_PROTEIN_WORDS = {"chicken", "mutton", "lamb", "fish", "prawn", "paneer", "beef", "pork", "tofu"}
# Frying oil: only what a plate absorbs (about 10-20 ml) counts, never the fryer's volume.
OIL_MAX_PER_PORTION = 20.0
OIL_PER_PORTION = 15.0
# A single snack plate rarely holds more main protein than this; above it the amount is flagged.
PROTEIN_CHECK_ABOVE_G = 250.0


def _plain_name(name: str) -> str:
    return normalise(split_note(name)[0] or name)


def is_tap_water(name: str) -> bool:
    return _plain_name(name) in _TAP_WATER


def _is_oil(name: str) -> bool:
    words = _plain_name(name).split()
    return bool(words) and words[-1] == "oil"


def _is_protein(name: str) -> bool:
    return bool(set(_plain_name(name).split()) & _PROTEIN_WORDS)


def sanitise_family_lines(
    dish_names: list[str],
    members: list[dict],
    ingredients: list[dict],
    minor_ingredients: list[dict],
    corrections: list[str],
    flags: list[str],
) -> tuple[list[dict], list[dict]]:
    """A deterministic pass over what the model suggested, so owners never see: tap water as an
    ingredient, a fryer's worth of oil per plate, or an implausible main protein without a warning.
    Changes copies (the cached model reply stays as it came). A line whose amount was changed or looks
    large carries `check_amount: True` so the screen can say "Check this amount"."""
    sells_bottled_water = any(
        phrase in _plain_name(dish) for dish in dish_names for phrase in _BOTTLED_WATER
    )

    def keep(ing: dict) -> bool:
        name = _plain_name(ing["name"])
        if name in _TAP_WATER:
            return False
        return not (name in _BOTTLED_WATER and not sells_bottled_water)

    def fix(ing: dict) -> dict:
        if _is_oil(ing["name"]) and ing.get("unit") in ("ml", "g"):
            amount = float(ing.get("amount") or 0)
            if amount > OIL_MAX_PER_PORTION:
                corrections.append(
                    f"{ing['name']}: {amount:g} {ing['unit']} per portion is the fryer, not the "
                    f"plate; counted {OIL_PER_PORTION:g} {ing['unit']}"
                )
                return {**ing, "amount": OIL_PER_PORTION, "check_amount": True}
        return ing

    clean = [fix(ing) for ing in ingredients if keep(ing)]
    clean_minor = [fix(ing) for ing in minor_ingredients if keep(ing)]

    for member in members:
        name = member.get("main_item_name") or ""
        if name and _plain_name(name) in _TAP_WATER:
            member.update({"main_item_name": "", "main_item_unit": "", "qty": 0.0})
        elif (
            name
            and member.get("main_item_unit") == "g"
            and member.get("qty", 0) > PROTEIN_CHECK_ABOVE_G
            and _is_protein(name)
        ):
            member["check_amount"] = True
            flags.append(
                f'check this amount: "{member["dish_name"]}" has {member["qty"]:g} g of {name} '
                "per portion"
            )
    return clean, clean_minor


def _base_ingredient_names_for_family(family_dishes: list[str], bases: list[dict]) -> list[str]:
    """Every raw ingredient name already covered by a base used by any dish in this family — the
    family recipe call must not repeat these (F: recipes for dishes using a base must not repeat the
    base's own ingredients). Step EK-3d: a base already carrying Dark/Light soy sauce also excludes a
    generic "Soy sauce" the family call might separately suggest — "Soy sauce" itself stays a real,
    separate stock item when nothing already covers it, it just shouldn't be added a second time on
    top of a base that already has a specific soy sauce."""
    family_dishes_norm = {normalise(name) for name in family_dishes}
    names: set[str] = set()
    for base in bases:
        used_by_this_family = any(
            normalise(use["dish"]) in family_dishes_norm for use in base["used_by"]
        )
        if used_by_this_family:
            names.update(ing["name"] for ing in base["batch_ingredients"])
    if any(normalise(n) in _SOY_SAUCE_VARIANTS for n in names):
        names.add("Soy sauce")
    return sorted(names)


def _family_cache_key(sector: str, family_name: str, member_dish_names: list[str]) -> str:
    normalised = sorted({normalise(name) for name in member_dish_names})
    raw = normalise(family_name) + "|" + "|".join(normalised)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def compose_family_recipes(
    families: list[dict],
    bases: list[dict],
    business_type: str,
    stock_items: list[tuple[str, str]],
    business=None,
    *,
    compose_fn=None,
    on_progress=None,
) -> dict:
    """One AI call per family (cached by (sector, family-members-hash) so a repeated family on a
    repeat run never pays twice), returning [{"name", "type", "dishes", "portion_label", "members":
    [{"dish_name", "main_item_name", "main_item_unit", "qty"}, ...], "bases_used": [...],
    "ingredients": [...], "minor_ingredients": [...], "excluded_base_ingredients": [...],
    "corrections": [...], "flags": [...], "ai_failed": bool}]. Fix A: every family dish gets its own
    members entry — a family's "main item" is only a label, each member can use a different one (or
    none: empty main_item_name/0 qty). Caps at MAX_FAMILIES_PER_MENU, merging the smallest families
    first. `bases` is base_discovery.discover_bases's own result — used only to look up each family's
    already-known base-grams-per-portion (deterministic, never asked of the model again) and which
    ingredient names to tell the model not to repeat (and to strip out again afterward, in case the
    model repeats one anyway — Fix D's final pass). Step EK-4a2: `on_progress`, when given, is called
    once per family (cached or not) so a caller (ai/jobs.py) can refresh a long run's heartbeat;
    `ai_failed` families count toward the returned "incomplete" flag — see MAX_FAMILY_FAILURE_RATIO
    for when that instead fails the whole call."""
    capped = _merge_small_families(families, MAX_FAMILIES_PER_MENU)
    sector = business_type

    if business is not None and capped:
        if limits.monthly_cost_cap_exceeded():
            raise AiUnavailable()
        if not limits.check_daily_setup_limit(business.id, len(capped)):
            raise AiDailyLimitReached()

    compose = compose_fn or provider_compose_family_recipe
    results = []
    usage: list[dict] = []

    base_grams_by_dish_and_base: dict[str, list[dict]] = {}
    for base in bases:
        for use in base["used_by"]:
            base_grams_by_dish_and_base.setdefault(normalise(use["dish"]), []).append(
                {
                    "base": base["name"],
                    "grams_per_portion": use["grams_per_portion"],
                }
            )

    failed_family_count = 0

    # Cache lookups first (database), then the uncached families' AI calls run side by side (HTTP
    # only, at most MAX_PARALLEL_FAMILY_CALLS at a time), then everything is processed in order.
    prepared = []
    for family in capped:
        excluded = _base_ingredient_names_for_family(family["dishes"], bases)
        cache_key = _family_cache_key(sector, family["name"], family["dishes"])
        cached = AiFamilyRecipeCache.objects.filter(
            sector=sector, family_hash=cache_key, prompt_version=FAMILY_RECIPE_PROMPT_VERSION
        ).first()
        prepared.append((excluded, cache_key, cached))

    def _timed_compose(family, excluded):
        started = time.monotonic()
        try:
            return compose(family["name"], family["dishes"], business_type, stock_items, excluded)
        finally:
            logger.info(
                "ek_setup.ai_call family=%s dishes=%s seconds=%.1f",
                family["name"],
                len(family["dishes"]),
                time.monotonic() - started,
            )

    outcomes: dict[int, tuple[str, object]] = {}
    to_call = [i for i, (_e, _k, cached) in enumerate(prepared) if cached is None]
    started_all = time.monotonic()
    if to_call:
        with ThreadPoolExecutor(max_workers=MAX_PARALLEL_FAMILY_CALLS) as pool:
            futures = {pool.submit(_timed_compose, capped[i], prepared[i][0]): i for i in to_call}
            for future in as_completed(futures):
                if on_progress is not None:
                    on_progress()
                try:
                    outcomes[futures[future]] = ("ok", future.result())
                except (AiProviderCallError, AiSchemaError) as exc:
                    outcomes[futures[future]] = ("failed", exc)
        logger.info(
            "ek_setup.ai_calls families=%s seconds=%.1f",
            len(to_call),
            time.monotonic() - started_all,
        )

    for index, family in enumerate(capped):
        if on_progress is not None:
            on_progress()
        excluded, cache_key, cached = prepared[index]
        excluded_keys = {_merge_key(n) for n in excluded}
        call_failed = False
        if cached:
            recipe = cached.result
        else:
            status, payload = outcomes[index]
            try:
                if status == "failed":
                    raise payload
                result = payload
            except (AiProviderCallError, AiSchemaError) as exc:
                # provider/base.py's run_with_fallback has already retried the same model once and
                # tried the fallback model — this is a genuinely failed family, not a transient blip.
                # Skip it rather than lose every other family's already-cached work.
                logger.warning(
                    "ai_family_recipe_failed family=%s dish_count=%s exc_type=%s msg=%s",
                    family["name"],
                    len(family["dishes"]),
                    type(exc).__name__,
                    str(exc)[:500],
                )
                call_failed = True
                failed_family_count += 1
                recipe = {}
            else:
                usage.append(
                    {
                        "model": result.model,
                        "input_tokens": result.input_tokens,
                        "output_tokens": result.output_tokens,
                        "used_fallback": result.used_fallback,
                    }
                )
                if business is not None:
                    limits.record_usage(
                        business=business,
                        kind=AiUsageKind.SETUP_FAMILY_RECIPE,
                        model=result.model,
                        input_tokens=result.input_tokens,
                        output_tokens=result.output_tokens,
                    )
                recipe = result.data
                AiFamilyRecipeCache.objects.update_or_create(
                    sector=sector,
                    family_hash=cache_key,
                    prompt_version=FAMILY_RECIPE_PROMPT_VERSION,
                    defaults={"result": recipe},
                )

        corrections: list[str] = []
        flags: list[str] = []
        if call_failed:
            flags.append(
                f'"{family["name"]}": no AI recipe suggestion — check this (no suggestion yet)'
            )
        family_dish_norms = {normalise(d) for d in family["dishes"]}
        seen_members: set[str] = set()
        members = []
        for member in recipe.get("members", []):
            dish_name = member["dish_name"]
            dish_norm = normalise(dish_name)
            if dish_norm not in family_dish_norms or dish_norm in seen_members:
                continue  # never trust a member name the family doesn't actually contain, or a repeat
            seen_members.add(dish_norm)

            main_name = member.get("main_item_name") or ""
            main_unit = member.get("main_item_unit") or "g"
            main_qty = member.get("main_item_qty") or 0.0

            if main_name and main_qty > 0 and _has_marker(dish_name, _MIXED_MARKERS):
                main_name, main_qty = "", 0.0
            elif main_name and main_qty > 0 and _main_item_mismatch(dish_name, main_name):
                flags.append(
                    f'check this: "{dish_name}" was given "{main_name}" as its main item, which '
                    "looks like the wrong veg/non-veg match — dropped"
                )
                main_name, main_qty = "", 0.0

            if not main_name or main_qty <= 0:
                members.append(
                    {"dish_name": dish_name, "main_item_name": "", "main_item_unit": "", "qty": 0.0}
                )
                continue

            fixed_unit, fixed_qty, correction = _sanitise_main_item_qty(
                main_name, main_unit, main_qty
            )
            if correction:
                corrections.append(correction)
            members.append(
                {
                    "dish_name": dish_name,
                    "main_item_name": main_name,
                    "main_item_unit": fixed_unit,
                    "qty": fixed_qty,
                }
            )

        # Fix A: never silently drop a member dish the model's response forgot about — record it as
        # having no main item rather than inventing one.
        for dish_name in family["dishes"]:
            if normalise(dish_name) not in seen_members:
                members.append(
                    {"dish_name": dish_name, "main_item_name": "", "main_item_unit": "", "qty": 0.0}
                )

        bases_used = {}
        for dish_name in family["dishes"]:
            for entry in base_grams_by_dish_and_base.get(normalise(dish_name), []):
                bases_used.setdefault(entry["base"], entry["grams_per_portion"])

        # Fix D: a final deterministic pass — never trust the model to have actually left base-covered
        # ingredients out, even though it was told to.
        ingredients = [
            ing
            for ing in recipe.get("ingredients", [])
            if _merge_key(ing["name"]) not in excluded_keys
        ]
        minor_ingredients = [
            ing
            for ing in recipe.get("minor_ingredients", [])
            if _merge_key(ing["name"]) not in excluded_keys
        ]

        ingredients, minor_ingredients = sanitise_family_lines(
            family["dishes"], members, ingredients, minor_ingredients, corrections, flags
        )
        _ensure_dish_ingredients(
            members, ingredients, minor_ingredients, excluded_keys, flags, corrections
        )

        results.append(
            {
                "name": family["name"],
                "type": family["type"],
                "dishes": family["dishes"],
                "portion_label": recipe.get("portion_label", ""),
                "members": members,
                "bases_used": [
                    {"base": name, "grams_per_portion": g} for name, g in bases_used.items()
                ],
                "ingredients": ingredients,
                "minor_ingredients": minor_ingredients,
                "excluded_base_ingredients": excluded,
                "corrections": corrections,
                "flags": flags,
                "ai_failed": call_failed,
            }
        )

    if capped and failed_family_count / len(capped) > MAX_FAMILY_FAILURE_RATIO:
        raise AiProviderCallError(
            f"{failed_family_count}/{len(capped)} family recipe calls failed "
            f"(over {int(MAX_FAMILY_FAILURE_RATIO * 100)}%)"
        )

    return {"families": results, "usage": usage, "incomplete": failed_family_count > 0}


def _merge_key(name: str) -> str:
    """Onion / Onions / Onion Chopped all collapse to the same key — strips a trailing plural 's'
    (len > 3, so "Peas"/"Oil" aren't mangled) and any prep-descriptor word, then normalises."""
    norm = normalise(name)
    words = [w for w in norm.split() if w not in _DESCRIPTOR_WORDS]
    words = [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words]
    return " ".join(sorted(words)) or norm


def _guess_low_stock_category(name: str) -> str:
    norm = normalise(name)
    if _keyword_hit(norm, _PACKAGING_KEYWORDS):
        return "packaging_cleaning"
    if _keyword_hit(norm, _DRY_STAPLE_KEYWORDS):
        return "dry_staples"
    if _keyword_hit(norm, _PERISHABLE_KEYWORDS):
        return "perishable"
    if _keyword_hit(norm, _FRESH_SEMI_KEYWORDS):
        return "fresh_semi"
    return "dry_staples"


def _unit_family_guess(unit: str) -> str:
    return unit_family(unit)


# Step EK-3b Fix D: strips a bracketed or comma-trailing descriptor, e.g. "Capsicum (green ...)" or
# "Cabbage, shredded" -> "Capsicum"/"Cabbage".
_BRACKETED = re.compile(r"\s*\([^()]*\)\s*")
_COMMA_DESCRIPTOR = re.compile(r"\s*,.*$")
_COOKED = re.compile(r"\bcooked\b")


def _strip_descriptors(name: str) -> str:
    return split_note(name)[0] or name


def _is_cooked_derived(name: str) -> bool:
    """A dish/family's own ingredient list sometimes names the COOKED form of something a base
    already produces (e.g. "Cooked basmati rice", "Basmati rice (cooked base)") — that's the base's
    own output, not a raw ingredient to buy, so it's dropped entirely rather than proposed as a new
    stock item. Checked on the raw name, before bracket-stripping, since the giveaway word is
    sometimes only inside the bracket."""
    norm = normalise(name)
    return bool(_COOKED.search(norm)) and "rice" in norm


def _build_alias_lookup(sector: str) -> dict[str, str]:
    """normalised alias phrase -> canonical display name, from the sector's own knowledge library
    (e.g. "capsicum"/"bell pepper"/"green capsicum" all -> "Capsicum"). A sector with no library (or
    no aliases) returns an empty lookup — canonicalisation becomes a no-op, never an error."""
    aliases = load_library(sector).get("ingredient_aliases", {})
    lookup: dict[str, str] = {}
    for canonical, variants in aliases.items():
        for variant in variants:
            lookup[normalise(variant)] = canonical
    return lookup


def _canonical_ingredient_name(name: str, alias_lookup: dict[str, str]) -> str:
    """Fix D: merges near-duplicate ingredient names (capsicum/bell pepper, black pepper variants,
    cumin/jeera, cooking/refined/vegetable oil, case/plural/bracket/comma-descriptor differences) to
    one canonical display name via the sector's alias table — deliberately narrow phrases only in
    the general (substring) lookup, so e.g. "oil" alone never substring-matches inside "Coconut oil"/
    "Mustard oil" and sweeps them in too. A bare "Oil" with nothing else in the name (the real-world
    case: a model naming plain frying oil, not a specialty oil) is the one EXACT-match-only
    exception, checked before the substring pass can ever see it."""
    cleaned = _strip_descriptors(name)
    norm = normalise(cleaned)
    if norm == "oil":
        return "Cooking oil"
    # Step EK-3d Fix F: "rice" = "Basmati rice", but EXACT-match only, like "oil" above — the real-run
    # bug this is a rerun of was a substring "rice" alias wrongly swallowing "Rice flour" too (whole-
    # word "rice" is genuinely inside "rice flour"). Bare "rice" alone never is, so this is safe.
    if norm == "rice":
        return "Basmati rice"
    if norm in alias_lookup:
        return alias_lookup[norm]
    for phrase in sorted(alias_lookup, key=len, reverse=True):
        if re.search(rf"\b{re.escape(phrase)}\b", norm):
            return alias_lookup[phrase]
    return display_name(name)


# Step EK-3c Fix D: never a stock item — Water/Ice are consumed in the kitchen but nobody buys them
# as a tracked ingredient. Checked on the descriptor-stripped, normalised name so "Ice cubes"/"Ice,
# crushed" are caught the same as a bare "Ice" (never confused with "Ice cream", a real stock item —
# the sector's never-merge list keeps the two apart during merging too).
_EXCLUDED_NON_STOCK_ITEMS = {"water", "ice", "ice cubes", "ice cube"}


def _is_excluded_non_stock_item(name: str) -> bool:
    return normalise(_strip_descriptors(name)) in _EXCLUDED_NON_STOCK_ITEMS


def _never_merge_pairs(sector: str) -> list[tuple[str, str]]:
    return [(normalise(a), normalise(b)) for a, b in load_library(sector).get("never_merge", [])]


def _phrase_in(norm: str, phrase: str) -> bool:
    return bool(re.search(rf"\b{re.escape(phrase)}\b", norm))


def _pair_side(norm: str, left: str, right: str) -> str | None:
    """Which side of a never-merge pair this normalised name belongs to — checks the LONGER phrase
    first, since a shorter phrase can be a genuine word inside the longer one without meaning the
    same thing (e.g. "ice" is a real word inside "Vanilla ice cream", which is still an ice-cream
    item, not a conflict with the "ice cream"/"ice" pair — checking "ice cream" first resolves it to
    that side before the shorter "ice" ever gets a chance to wrongly also match)."""
    long_phrase, long_side, short_phrase, short_side = (
        (left, "left", right, "right")
        if len(left) >= len(right)
        else (right, "right", left, "left")
    )
    if _phrase_in(norm, long_phrase):
        return long_side
    if _phrase_in(norm, short_phrase):
        return short_side
    return None


def _never_merge_conflict(
    name_a: str, name_b: str, never_merge_pairs: list[tuple[str, str]]
) -> bool:
    norm_a = normalise(_strip_descriptors(name_a))
    norm_b = normalise(_strip_descriptors(name_b))
    for left, right in never_merge_pairs:
        side_a = _pair_side(norm_a, left, right)
        side_b = _pair_side(norm_b, left, right)
        if side_a and side_b and side_a != side_b:
            return True
    return False


def _group_is_safe(
    member_names: list[str], unit_by_name: dict[str, str], never_merge_pairs: list[tuple[str, str]]
) -> bool:
    """A proposed merge group is trusted only when every member shares one unit family (g/ml/pieces —
    never e.g. a g item merged with a pieces item) and no two members conflict on the sector's
    never-merge list (e.g. "rice flour" and "rice" are never the same purchasable item)."""
    units = {unit_by_name[name] for name in member_names if name in unit_by_name}
    if len({_unit_family_guess(u) for u in units}) > 1:
        return False
    for i, name_a in enumerate(member_names):
        for name_b in member_names[i + 1 :]:
            if _never_merge_conflict(name_a, name_b, never_merge_pairs):
                return False
    return True


def _merge_ingredient_entries(
    raw: dict[str, dict], business, sector: str, *, merge_fn=None
) -> tuple[dict[str, dict], list[dict], list[dict]]:
    """Step EK-3c: one cheap AI call over the already alias-merged entries groups genuine remaining
    near-duplicates (e.g. Gram flour/Besan, Aloo/Potato) into one purchasable item and tags every
    final item with a low-stock category. A proposed group is applied only when _group_is_safe passes
    — an unsafe or partly-unrecognised group is rejected and every one of its members stays its own
    separate entry, still carrying the AI's own category guess (categorisation doesn't depend on the
    merge being trusted). An entry the call never mentions (call skipped or failed) is left completely
    untouched, falling back to the keyword table alone. Returns (new_raw, merges_log, usage) —
    merges_log lists only the merges actually applied, for a step/real-run proof to print."""
    entries = list(raw.items())
    if not entries:
        return raw, [], []

    name_to_key = {entry["display_name"]: key for key, entry in entries}
    unit_by_name = {entry["display_name"]: entry["unit"] for _key, entry in entries}
    never_merge_pairs = _never_merge_pairs(sector)

    can_call_ai = business is None or not limits.monthly_cost_cap_exceeded()
    groups: list[dict] = []
    usage: list[dict] = []
    if can_call_ai:
        merge = merge_fn or provider_merge_ingredients
        items = [
            {"name": entry["display_name"], "unit_family": _unit_family_guess(entry["unit"])}
            for _key, entry in entries
        ]
        try:
            result = merge(items)
        except (AiProviderCallError, AiSchemaError) as exc:
            # Same contract as an entry the call never mentions — every item stays its own entry,
            # keyword-categorised below, rather than failing the whole run over one merge call.
            logger.warning(
                "ai_merge_ingredients_failed exc_type=%s msg=%s", type(exc).__name__, str(exc)[:500]
            )
            result = None
        if result is not None:
            usage.append(
                {
                    "model": result.model,
                    "input_tokens": result.input_tokens,
                    "output_tokens": result.output_tokens,
                    "used_fallback": result.used_fallback,
                }
            )
            if business is not None:
                limits.record_usage(
                    business=business,
                    kind=AiUsageKind.SETUP_INGREDIENT_MERGE,
                    model=result.model,
                    input_tokens=result.input_tokens,
                    output_tokens=result.output_tokens,
                )
            groups = result.data.get("groups", [])

    new_raw: dict[str, dict] = {}
    merges_log: list[dict] = []
    seen_names: set[str] = set()

    for group in groups:
        # Never trust a member name the resolver doesn't actually have, or a repeat across groups.
        members = [m for m in group.get("members", []) if m in name_to_key and m not in seen_names]
        if not members:
            continue
        category = group.get("category", "dry_staples")
        if len(members) >= 2 and _group_is_safe(members, unit_by_name, never_merge_pairs):
            canonical = group.get("canonical_name") or members[0]
            used_in: set = set()
            for name in members:
                used_in |= raw[name_to_key[name]]["used_in"]
            new_raw[_merge_key(canonical)] = {
                "display_name": canonical,
                "unit": unit_by_name[members[0]],
                "used_in": used_in,
                "ai_category": category,
            }
            merges_log.append({"canonical_name": canonical, "members": members})
        else:
            # Singleton, or an unsafe group split back into its separate original entries — each
            # still gets the AI's own category guess, only the merge itself is distrusted.
            for name in members:
                new_raw[name_to_key[name]] = {**raw[name_to_key[name]], "ai_category": category}
        seen_names.update(members)

    for key, entry in raw.items():
        if entry["display_name"] not in seen_names:
            new_raw[key] = entry

    return new_raw, merges_log, usage


def resolve_ingredients(
    family_results: list[dict], bases: list[dict], business=None, sector: str = "", *, merge_fn=None
) -> dict:
    """Collects every ingredient across the family recipes' per-member main items + shared
    ingredients + minor_ingredients, plus every base's own batch ingredients, canonicalises and
    merges near-duplicate names (Fix D), excludes Water/Ice (never a stock item), runs them through
    one AI merge+categorise call (Step EK-3c, _merge_ingredient_entries), and matches each final
    ingredient to an existing StockItem (fuzzy, business-scoped) or proposes it as new. Returns
    {"matched": [...], "new": [...], "merges": [...], "excluded": [...]}; every matched/new entry
    carries `used_in` (dish/base names)."""
    alias_lookup = _build_alias_lookup(sector)
    raw: dict[str, dict] = {}  # merge key -> {"display_name", "unit", "used_in": set()}
    excluded: set[str] = set()

    def _add(name: str, unit: str, used_in: str) -> None:
        if not name or _is_cooked_derived(name):
            return
        canonical = _canonical_ingredient_name(name, alias_lookup)
        if _is_excluded_non_stock_item(canonical):
            excluded.add(canonical)
            return
        if _has_marker(canonical, {"egg"}):
            unit = "pieces"  # eggs are always tracked in pieces, whatever unit the source gave
        key = _merge_key(canonical)
        entry = raw.setdefault(key, {"display_name": canonical, "unit": unit, "used_in": set()})
        entry["used_in"].add(used_in)
        # Prefer the shorter/cleaner display name once we have a choice between variants.
        if len(canonical) < len(entry["display_name"]):
            entry["display_name"] = canonical

    for family in family_results:
        dish_label = family["name"]
        for member in family["members"]:
            if member["qty"] and member["main_item_name"]:
                _add(member["main_item_name"], member["main_item_unit"], dish_label)
        for ing in family["ingredients"]:
            _add(ing["name"], ing["unit"], dish_label)
        for ing in family["minor_ingredients"]:
            _add(ing["name"], ing["unit"], dish_label)

    for base in bases:
        base_label = f"base: {base['name']}"
        for ing in base["batch_ingredients"]:
            _add(ing["name"], ing["unit"], base_label)

    raw, merges, merge_usage = _merge_ingredient_entries(raw, business, sector, merge_fn=merge_fn)

    stock_by_norm = stock_items_by_normalised_name(business) if business is not None else {}

    matched = []
    new = []
    for entry in raw.values():
        used_in = sorted(entry["used_in"])
        match = match_stock_item(stock_by_norm, entry["display_name"]) if stock_by_norm else None
        if match:
            stock_id, stock_name, stock_unit = match
            matched.append(
                {
                    "stock_item_id": stock_id,
                    "stock_item_name": stock_name,
                    "matched_from": entry["display_name"],
                    "used_in": used_in,
                }
            )
        else:
            # Fix E's keyword table overrides the AI's own category guess for the "obvious" cases
            # (anything it has a specific perishable/fresh_semi/packaging rule for); the AI's guess is
            # used only for the dry_staples catch-all, and only when the call actually ran.
            keyword_guess = _guess_low_stock_category(entry["display_name"])
            category = (
                keyword_guess
                if keyword_guess != "dry_staples"
                else entry.get("ai_category") or keyword_guess
            )
            new.append(
                {
                    "name": entry["display_name"],
                    "unit_family": _unit_family_guess(entry["unit"]),
                    "pack_size": None,
                    "low_stock_category": category,
                    "used_in": used_in,
                }
            )

    matched.sort(key=lambda m: m["stock_item_name"])
    new.sort(key=lambda n: n["name"])
    return {
        "matched": matched,
        "new": new,
        "matched_count": len(matched),
        "new_count": len(new),
        "merges": merges,
        "excluded": sorted(excluded),
        "usage": merge_usage,
    }


def suggest_setup(
    dishes: list[dict],
    sector: str,
    business=None,
    *,
    classify_fn=None,
    pick_fn=None,
    compose_fn=None,
    merge_fn=None,
    menu_scan=None,
    on_progress=None,
) -> dict:
    """The one orchestrator entry point for Step EK-3. `dishes` must already be expanded
    (base_discovery.expand_dish_options + apply_groups), same contract as discover_bases. Returns
    {"best_sellers", "families", "bases", "ingredients", "cost_summary", "incomplete"} and, when
    `menu_scan` is given, also saves it onto menu_scan.result["setup"] so a later step (EK-4) can
    read it from there. Never writes to StockItem/SellItem/Recipe/Base — those only happen once the
    owner confirms, in a later step. Step EK-4a2: `on_progress`, when given, is called after each
    major stage and once per family recipe call — ai/jobs.py uses it to refresh EkSetupRun.heartbeat
    so the worker's stuck-job sweep (10 minutes since the last heartbeat) doesn't kill a run that's
    still genuinely making progress through a menu with many distinct recipe families."""

    def _progress(stage: str = "") -> None:
        if on_progress is not None:
            on_progress(stage) if stage else on_progress()

    # discover_bases does its own daily/monthly limit gating around the (only) real classify call —
    # call it FIRST so classify_dishes below (same dish set) is always a cache hit, never a second
    # ungated call.
    bases_data = discover_bases(dishes, sector, [], business=business, classify_fn=classify_fn)
    bases = bases_data["bases"]
    _progress()
    classifications, classify_usage = classify_dishes(dishes, sector, classify_fn=classify_fn)
    _progress()

    stock_items: list[tuple[str, str]] = []
    if business is not None:
        stock_items = [
            (name, unit_family(unit))
            for _id, name, unit in business.stock_items.filter(active=True).values_list(
                "id", "name", "unit"
            )
        ]

    _progress("best_sellers")
    best_sellers_data = pick_best_sellers(
        dishes, classifications, sector, business, pick_fn=pick_fn
    )
    _progress()
    families = build_families(dishes, classifications)
    _progress("recipes")
    family_data = compose_family_recipes(
        families, bases, sector, stock_items, business, compose_fn=compose_fn, on_progress=_progress
    )
    _progress("ingredients")
    ingredients = resolve_ingredients(
        family_data["families"], bases, business, sector=sector, merge_fn=merge_fn
    )
    _progress()

    all_usage = (
        classify_usage
        + bases_data["usage"]
        + best_sellers_data["usage"]
        + family_data["usage"]
        + ingredients["usage"]
    )
    total_input = sum(u["input_tokens"] for u in all_usage)
    total_output = sum(u["output_tokens"] for u in all_usage)
    est_cost_usd = (
        Decimal(total_input) / Decimal(1_000_000) * settings.AI_PRICE_IN_PER_MTOK
        + Decimal(total_output) / Decimal(1_000_000) * settings.AI_PRICE_OUT_PER_MTOK
    )

    result = {
        "best_sellers": best_sellers_data["best_sellers"],
        "families": family_data["families"],
        "bases": bases,
        "ingredients": ingredients,
        "cost_summary": {
            "calls": len(all_usage),
            "input_tokens": total_input,
            "output_tokens": total_output,
            "est_cost_usd": str(est_cost_usd),
        },
        "incomplete": family_data.get("incomplete", False),
    }

    if menu_scan is not None:
        menu_scan.result = {**(menu_scan.result or {}), "setup": result}
        menu_scan.save(update_fields=["result"])

    return result
