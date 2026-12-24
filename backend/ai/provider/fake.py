"""AI_FAKE=true — deterministic canned results, used by tests/dev and CI, never the real API. Runs
its canned responses through the exact same parse/validate/fallback harness (base.run_with_fallback)
the real provider uses, so a deliberately malformed canned response exercises the same rejection
path a bad real-model response would. Token counts (2,500 in / 1,200 out for a menu scan, 800/300
for a recipe call) are realistic-sized so AiUsage.est_cost_usd and the monthly cap behave the same
as they would against the real API. Markers drive the smoke suite's edge cases:

- A file (menu scan) or dish name (recipe suggestion) containing "FORCE_BAD_SCHEMA" fails schema
  validation on the first attempt and succeeds on the fallback — proves the fallback path.
- "FORCE_BAD_SCHEMA_PERSISTENT" fails on both attempts — proves the "both attempts invalid" path.
- A menu scan file containing "NOT_A_MENU" returns is_menu=false.
- A menu scan file containing "FORCE_MAX_TOKENS" returns a valid-but-truncated result (stop reason
  max_tokens) — proves the incomplete-scan path (ai/jobs.py).
- A menu scan file containing "FORCE_MANY_DISHES" returns a large canned menu (200 dishes), used by
  the smoke suite to prove a long menu isn't silently cut short.
- A menu scan file containing "FORCE_PRICE_VARIANTS" returns a dish whose variants are plain prices
  — proves schemas.py's variant validator strips them rather than passing them through.
- A menu scan file containing "FORCE_SLASH_VARIANT" returns a dish like "Gobi Manchurian/65" with
  variants on both sides of the slash — proves the short bare-number side ("65", a dish style, not
  a price) survives schemas.py's variant validator.
- A recipe-suggestion dish name containing "FORCE_NAME_ALIAS" returns the dish keyed "name" instead
  of "dish_name" on the first attempt — proves schemas.py accepts "name" as an alias instead of
  burning a fallback-model retry on it.
- A menu scan file containing "FORCE_PREFIX_GROUP" returns a "Chicken" heading with variants
  ["Manchurian", "Chilli", "Pepper", "Lemon"], variant_position "prefix" — proves
  base_discovery.expand_dish_options builds "Chicken Manchurian" etc (heading first).
- "FORCE_SUFFIX_GROUP" returns a "Manchurian" heading with variants ["Gobi", "Paneer", "Babycorn",
  "Mushroom"], variant_position "suffix" — proves expand_dish_options builds "Gobi Manchurian" etc
  (heading last), never leaving a bare "Manchurian" dish in the expanded output.
- "FORCE_TWO_PRICE_GROUP" returns a "Sweetcorn Soup" row with variants ["Veg", "Chicken"] priced
  [120, 150] via variant_prices — proves expand_dish_options gives each expanded dish its own price.
- "FORCE_BARE_GROUP" (Step EK-2b) returns a BROKEN first pass: a bare "Manchurian" dish with no
  variants at all, standing alone — the designed-menu failure mode the dedicated group pass exists
  to fix. extract_menu_groups for this marker returns the correct group (heading "Manchurian",
  dishes "Gobi Manchurian"/"Paneer Manchurian") — proves base_discovery.apply_groups drops the bare
  "Manchurian" leftover and adds the group's own final dish names instead.
- "FORCE_DOUBLE_EXPANDED_GROUP" (Step EK-2c) returns a first pass that ALREADY expanded a "Manchurian"
  heading via its own inline variants (producing "Gobi Manchurian"/"Paneer Manchurian" itself,
  correctly) — extract_menu_groups for this marker finds the SAME heading independently (dishes
  "Gobi Manchurian"/"Paneer Manchurian" again). Proves apply_groups' one-source-of-truth rule: the
  group pass's own dishes win, the first pass's matching expansion is dropped, not duplicated.
- "FORCE_CHOICE_FRAGMENT_GROUP" (Step EK-2c) returns a first pass with 3 bare choice-word dishes
  ("Veg", "Egg", "Mixed" — no heading, no variants) plus one unrelated dish ("Something Else"),
  mimicking a real Kavan bug: the main pass misread a "Fried Rice/Noodles" price table's column
  labels as standalone dishes. extract_menu_groups for this marker correctly finds the whole group
  (8 final dishes: Fried Rice/Noodles x Veg/Egg/Chicken/Mixed) — proves base_discovery.apply_groups's
  _is_choice_fragment drops the 3 bare fragments (never a real dish on their own) while leaving
  "Something Else" alone.
- A family name containing "FORCE_PROVIDER_ERROR" (Step EK-4a2) always raises AiProviderCallError,
  every attempt — proves recipe_composer.compose_family_recipes skips a family that genuinely never
  succeeds (after the retry+fallback in provider/base.py) rather than failing the whole setup run.
"""

from django.conf import settings

from invoices.normalize import normalize_name, similarity

from ..count_schema import SheetReading, StockMatchResult
from ..invoice_schema import BillMatchResult, InvoiceExtractionResult
from ..schemas import (
    BestSellersResult,
    DishClassificationResult,
    FamilyRecipeSuggestion,
    GroupExtractionResult,
    IngredientMergeResult,
    MenuExtractionResult,
    RecipeSuggestionsResult,
)
from .base import AiCallResult, run_with_fallback
from .count_fixtures import DEFAULT_FIXTURE as DEFAULT_COUNT_FIXTURE
from .count_fixtures import FIXTURES as COUNT_FIXTURES
from .errors import AiProviderCallError
from .invoice_fixtures import DEFAULT_FIXTURE, FIXTURES

_FAKE_MODEL = "fake-ai-model"
_MENU_INPUT_TOKENS = 2500
_MENU_OUTPUT_TOKENS = 1200
_RECIPE_INPUT_TOKENS = 800
_RECIPE_OUTPUT_TOKENS = 300
_KITCHEN_INPUT_TOKENS = 600
_KITCHEN_OUTPUT_TOKENS = 400
_BEST_SELLER_INPUT_TOKENS = 500
_BEST_SELLER_OUTPUT_TOKENS = 250
_FAMILY_RECIPE_INPUT_TOKENS = 500
_FAMILY_RECIPE_OUTPUT_TOKENS = 300
_MERGE_INPUT_TOKENS = 400
_MERGE_OUTPUT_TOKENS = 250

# Dish-name keyword -> (type, family) — a stand-in for the real model's judgement, just enough to
# exercise classify-then-map end to end without a network call. Checked in order, first match wins.
_KEYWORD_TYPES = [
    (("manchurian gravy", "chilli gravy"), "gravy_chinese", "chinese gravy"),
    (("manchurian", "chilli", "schezwan", "noodles"), "fried_starter_tossed", "manchurian"),
    (("tandoori", "grill", "kebab", "kabab"), "grilled_tandoori", "tandoori"),
    (
        ("65", "fry", "crispy", "lollipop", "pakoda", "finger", "cutlet"),
        "fried_starter_dry",
        "fried",
    ),
    (("makhani", "butter chicken", "butter paneer", "malai"), "gravy_makhani", "makhani"),
    (("mutton", "lamb"), "gravy_nonveg", "mutton"),
    # Checked before the generic "curry"/"masala"/"kadai" catch-all below, so a veg dish that
    # happens to also say "curry" (e.g. "Paneer Curry") lands on gravy_veg, not gravy_nonveg.
    (("paneer", "veg kurma", "vegetable curry"), "gravy_veg", "veg curry"),
    (("chicken curry", "curry", "masala", "kadai"), "gravy_nonveg", "curry"),
    (("fried rice",), "rice_fried", "fried rice"),
    (("rice",), "rice_plain", "plain rice"),
    (("paratha",), "bread_dough", "paratha"),
    (("roti", "chapathi", "naan"), "bread_dough", "chapathi"),
    (("soup",), "soup", "soup"),
]


def extract_menu(files: list[dict], business_type: str) -> AiCallResult:
    blobs = [file["data"] for file in files]
    force_bad = any(b"FORCE_BAD_SCHEMA" in blob for blob in blobs)
    force_bad_persistent = any(b"FORCE_BAD_SCHEMA_PERSISTENT" in blob for blob in blobs)
    force_max_tokens = any(b"FORCE_MAX_TOKENS" in blob for blob in blobs)
    force_many_dishes = any(b"FORCE_MANY_DISHES" in blob for blob in blobs)
    force_price_variants = any(b"FORCE_PRICE_VARIANTS" in blob for blob in blobs)
    force_slash_variant = any(b"FORCE_SLASH_VARIANT" in blob for blob in blobs)
    force_prefix_group = any(b"FORCE_PREFIX_GROUP" in blob for blob in blobs)
    force_suffix_group = any(b"FORCE_SUFFIX_GROUP" in blob for blob in blobs)
    force_two_price_group = any(b"FORCE_TWO_PRICE_GROUP" in blob for blob in blobs)
    force_bare_group = any(b"FORCE_BARE_GROUP" in blob for blob in blobs)
    force_double_expanded_group = any(b"FORCE_DOUBLE_EXPANDED_GROUP" in blob for blob in blobs)
    force_choice_fragment_group = any(b"FORCE_CHOICE_FRAGMENT_GROUP" in blob for blob in blobs)
    is_menu = not any(b"NOT_A_MENU" in blob for blob in blobs)

    def get_raw(attempt: int, model: str) -> tuple[dict, str, int, int, bool]:
        if force_bad_persistent or (force_bad and attempt == 0):
            return (
                {"is_menu": "not-a-boolean"},
                model,
                _MENU_INPUT_TOKENS,
                _MENU_OUTPUT_TOKENS,
                False,
            )
        if not is_menu:
            return (
                {"is_menu": False, "sections": []},
                model,
                _MENU_INPUT_TOKENS,
                _MENU_OUTPUT_TOKENS,
                False,
            )
        if force_price_variants:
            dishes = [
                {
                    "name": "Chicken Lollipop / Drums of Heaven",
                    "price": 300,
                    "confidence": 0.9,
                    "variants": ["300", "Rs 320"],
                }
            ]
            return (
                {"is_menu": True, "sections": [{"name": "Menu", "dishes": dishes}]},
                model,
                _MENU_INPUT_TOKENS,
                _MENU_OUTPUT_TOKENS,
                False,
            )
        if force_slash_variant:
            dishes = [
                {
                    "name": "Gobi Manchurian/65",
                    "price": 180,
                    "confidence": 0.9,
                    "note": "has options",
                    "variants": ["Manchurian", "65"],
                }
            ]
            return (
                {"is_menu": True, "sections": [{"name": "Menu", "dishes": dishes}]},
                model,
                _MENU_INPUT_TOKENS,
                _MENU_OUTPUT_TOKENS,
                False,
            )
        if force_prefix_group:
            dishes = [
                {
                    "name": "Chicken",
                    "price": 290,
                    "confidence": 0.9,
                    "note": "has options",
                    "variants": ["Manchurian", "Chilli", "Pepper", "Lemon"],
                    "variant_position": "prefix",
                }
            ]
            return (
                {"is_menu": True, "sections": [{"name": "Menu", "dishes": dishes}]},
                model,
                _MENU_INPUT_TOKENS,
                _MENU_OUTPUT_TOKENS,
                False,
            )
        if force_suffix_group:
            dishes = [
                {
                    "name": "Manchurian",
                    "price": 270,
                    "confidence": 0.9,
                    "note": "has options",
                    "variants": ["Gobi", "Paneer", "Babycorn", "Mushroom"],
                    "variant_position": "suffix",
                }
            ]
            return (
                {"is_menu": True, "sections": [{"name": "Menu", "dishes": dishes}]},
                model,
                _MENU_INPUT_TOKENS,
                _MENU_OUTPUT_TOKENS,
                False,
            )
        if force_two_price_group:
            dishes = [
                {
                    "name": "Sweetcorn Soup",
                    "price": 120,
                    "confidence": 0.9,
                    "note": "has options",
                    "variants": ["Veg", "Chicken"],
                    "variant_position": "prefix",
                    "variant_prices": [120, 150],
                }
            ]
            return (
                {"is_menu": True, "sections": [{"name": "Menu", "dishes": dishes}]},
                model,
                _MENU_INPUT_TOKENS,
                _MENU_OUTPUT_TOKENS,
                False,
            )
        if force_bare_group:
            dishes = [{"name": "Manchurian", "price": 270, "confidence": 0.9}]
            return (
                {"is_menu": True, "sections": [{"name": "Menu", "dishes": dishes}]},
                model,
                _MENU_INPUT_TOKENS,
                _MENU_OUTPUT_TOKENS,
                False,
            )
        if force_double_expanded_group:
            dishes = [
                {
                    "name": "Manchurian",
                    "price": 270,
                    "confidence": 0.9,
                    "note": "has options",
                    "variants": ["Gobi", "Paneer"],
                    "variant_position": "suffix",
                }
            ]
            return (
                {"is_menu": True, "sections": [{"name": "Menu", "dishes": dishes}]},
                model,
                _MENU_INPUT_TOKENS,
                _MENU_OUTPUT_TOKENS,
                False,
            )
        if force_choice_fragment_group:
            dishes = [
                {"name": "Veg", "price": 150, "confidence": 0.9},
                {"name": "Egg", "price": 170, "confidence": 0.9},
                {"name": "Mixed", "price": 200, "confidence": 0.9},
                {"name": "Something Else", "price": 120, "confidence": 0.9},
            ]
            return (
                {"is_menu": True, "sections": [{"name": "Menu", "dishes": dishes}]},
                model,
                _MENU_INPUT_TOKENS,
                _MENU_OUTPUT_TOKENS,
                False,
            )
        if force_many_dishes:
            dishes = [
                {"name": f"Fake Dish {i}", "price": 100 + i, "confidence": 0.9}
                for i in range(1, 201)
            ]
            return (
                {"is_menu": True, "sections": [{"name": "Menu", "dishes": dishes}]},
                model,
                _MENU_INPUT_TOKENS,
                _MENU_OUTPUT_TOKENS,
                False,
            )
        dishes = [
            {"name": "Fake Dish 1", "price": 110, "confidence": 0.95},
            {"name": "Fake Dish 2", "price": 120, "confidence": 0.95},
            {
                "name": "Fake Dish 3 (Veg/Chicken)",
                "price": 130,
                "confidence": 0.8,
                "note": "has options",
                "variants": ["Veg", "Chicken"],
            },
            {
                "name": "Extra Cheese",
                "price": 30,
                "confidence": 0.9,
                "kind": "addon",
            },
        ]
        return (
            {"is_menu": True, "sections": [{"name": "Menu", "dishes": dishes}]},
            model,
            _MENU_INPUT_TOKENS,
            _MENU_OUTPUT_TOKENS,
            force_max_tokens,
        )

    return run_with_fallback(
        primary_model=settings.AI_MODEL_MENU,
        fallback_model=settings.AI_MODEL_FALLBACK,
        get_raw=get_raw,
        parse=lambda raw: MenuExtractionResult.model_validate(raw).sanitized(),
    )


_INVOICE_INPUT_TOKENS = 1500
_INVOICE_OUTPUT_TOKENS = 600


def extract_invoice(files: list[dict], fixture: str = "") -> AiCallResult:
    """A canned bill reading chosen by `fixture` (invoice_fixtures.FIXTURES); an unknown name falls
    back to the default one. Goes through the same schema/fallback harness as a real answer."""
    raw = FIXTURES.get(fixture or DEFAULT_FIXTURE, FIXTURES[DEFAULT_FIXTURE])

    def get_raw(attempt: int, model: str) -> tuple[dict, str, int, int, bool]:
        return raw, model, _INVOICE_INPUT_TOKENS, _INVOICE_OUTPUT_TOKENS, False

    return run_with_fallback(
        primary_model=_FAKE_MODEL,
        fallback_model=_FAKE_MODEL,
        get_raw=get_raw,
        parse=lambda payload: InvoiceExtractionResult.model_validate(payload).sanitized(),
        stage="invoice_read",
    )


_FAKE_MATCH_THRESHOLD = 0.5


def parse_recipe_speech(text: str, dish_names: list[str], stock_names: list[str]) -> AiCallResult:
    """The fake reads the text with the plain rules in ai/speech.py (Hindi number words included)."""
    from ai.speech import fake_parse

    return AiCallResult(data=fake_parse(text), model="fake", input_tokens=0, output_tokens=0)


def match_bill_lines(lines: list[dict], items: list[dict]) -> AiCallResult:
    """The fake picks, deterministically, the owner's item most similar to each line when that is
    above 0.5, else null. A line named with FORCE_AI_MATCH_ERROR makes the whole call fail on every
    attempt: proves a failed match call leaves the import ready. A line named FORCE_FOREIGN_ID makes
    it answer an id that isn't in the owner's list: proves that id is dropped."""
    if any("FORCE_AI_MATCH_ERROR" in line["name"] for line in lines):
        raise AiProviderCallError("forced match failure", exc_type="ForcedFailure")
    valid_ids = {item["id"] for item in items}
    line_ids = {line["line_id"] for line in lines}
    normalised = [(item["id"], normalize_name(item["name"])) for item in items]

    def get_raw(attempt: int, model: str) -> tuple[dict, str, int, int, bool]:
        matches = []
        for line in lines:
            if "FORCE_FOREIGN_ID" in line["name"]:
                matches.append(
                    {"line_id": line["line_id"], "sell_item_id": 987654321, "confidence": 0.99}
                )
                continue
            wanted = normalize_name(line["name"])
            scored = [(similarity(wanted, name), item_id) for item_id, name in normalised]
            best = max(scored, default=(0.0, None))
            if best[1] is not None and best[0] > _FAKE_MATCH_THRESHOLD:
                matches.append(
                    {"line_id": line["line_id"], "sell_item_id": best[1], "confidence": best[0]}
                )
            else:
                matches.append({"line_id": line["line_id"], "sell_item_id": None, "confidence": 0})
        return {"matches": matches}, model, 400, 150, False

    return run_with_fallback(
        primary_model=_FAKE_MODEL,
        fallback_model=_FAKE_MODEL,
        get_raw=get_raw,
        parse=lambda payload: BillMatchResult.model_validate(payload).sanitized(
            valid_ids, line_ids
        ),
        stage="invoice_match",
    )


def extract_menu_groups(files: list[dict], business_type: str) -> AiCallResult:
    blobs = [file["data"] for file in files]
    force_bare_group = any(b"FORCE_BARE_GROUP" in blob for blob in blobs)
    force_double_expanded_group = any(b"FORCE_DOUBLE_EXPANDED_GROUP" in blob for blob in blobs)
    force_choice_fragment_group = any(b"FORCE_CHOICE_FRAGMENT_GROUP" in blob for blob in blobs)

    def get_raw(_attempt: int, model: str) -> tuple[dict, str, int, int, bool]:
        groups = []
        if force_bare_group or force_double_expanded_group:
            groups = [
                {
                    "heading": "Manchurian",
                    "dishes": [{"name": "Gobi Manchurian"}, {"name": "Paneer Manchurian"}],
                }
            ]
        elif force_choice_fragment_group:
            groups = [
                {
                    "heading": "Fried Rice/Noodles",
                    "dishes": [
                        {"name": "Fried Rice Veg", "price": 150},
                        {"name": "Fried Rice Egg", "price": 170},
                        {"name": "Fried Rice Chicken", "price": 190},
                        {"name": "Fried Rice Mixed", "price": 200},
                        {"name": "Noodles Veg", "price": 150},
                        {"name": "Noodles Egg", "price": 170},
                        {"name": "Noodles Chicken", "price": 190},
                        {"name": "Noodles Mixed", "price": 200},
                    ],
                }
            ]
        return ({"groups": groups}, model, _KITCHEN_INPUT_TOKENS, _KITCHEN_OUTPUT_TOKENS, False)

    return run_with_fallback(
        primary_model=settings.AI_MODEL_MENU,
        fallback_model=settings.AI_MODEL_FALLBACK,
        get_raw=get_raw,
        parse=lambda raw: GroupExtractionResult.model_validate(raw).sanitized(),
    )


def suggest_recipes(
    dish_names: list[str], business_type: str, stock_items: list[tuple[str, str]]
) -> AiCallResult:
    force_bad_persistent = any("FORCE_BAD_SCHEMA_PERSISTENT" in name for name in dish_names)
    force_bad = force_bad_persistent or any("FORCE_BAD_SCHEMA" in name for name in dish_names)
    force_name_alias = any("FORCE_NAME_ALIAS" in name for name in dish_names)
    default_match = stock_items[0][0] if stock_items else None

    def get_raw(attempt: int, model: str) -> tuple[dict, str, int, int, bool]:
        if force_bad_persistent or (force_bad and attempt == 0):
            # Missing the required dish_name field — genuinely invalid, not just sparse.
            return (
                {"dishes": [{"portion_label": "bad"}]},
                model,
                _RECIPE_INPUT_TOKENS,
                _RECIPE_OUTPUT_TOKENS,
                False,
            )
        name_key = "name" if force_name_alias else "dish_name"
        result_dishes = [
            {
                name_key: name,
                "portion_label": "1 plate",
                "ingredients": [
                    {
                        "name": default_match or "Rice",
                        "amount": 50.0 + (len(name) % 150),
                        "unit": "g",
                        "role": "main",
                        "confidence": 0.85,
                        "matched_stock_name": default_match,
                    }
                ],
                "minor_ingredients": [
                    {
                        "name": "Salt",
                        "amount": 1.5,
                        "unit": "g",
                        "role": "auxiliary",
                        "confidence": 0.6,
                        "matched_stock_name": None,
                    }
                ],
            }
            for name in dish_names
        ]
        return {"dishes": result_dishes}, model, _RECIPE_INPUT_TOKENS, _RECIPE_OUTPUT_TOKENS, False

    return run_with_fallback(
        primary_model=settings.AI_MODEL_RECIPE,
        fallback_model=settings.AI_MODEL_FALLBACK,
        get_raw=get_raw,
        parse=lambda raw: RecipeSuggestionsResult.model_validate(raw).model_dump(),
    )


def classify_dishes(dish_names: list[str], sector: str, dish_types: list[str]) -> AiCallResult:
    dishes = []
    for name in dish_names:
        name_lower = name.lower()
        dish_type, family = "other", ""
        for keywords, candidate_type, candidate_family in _KEYWORD_TYPES:
            if candidate_type not in dish_types:
                continue
            if any(keyword in name_lower for keyword in keywords):
                dish_type, family = candidate_type, candidate_family
                break
        dishes.append({"name": name, "type": dish_type, "family": family, "confidence": 0.85})

    def get_raw(_attempt: int, model: str) -> tuple[dict, str, int, int, bool]:
        return ({"dishes": dishes}, model, _KITCHEN_INPUT_TOKENS, _KITCHEN_OUTPUT_TOKENS, False)

    return run_with_fallback(
        primary_model=settings.AI_MODEL_KITCHEN,
        fallback_model=settings.AI_MODEL_FALLBACK,
        get_raw=get_raw,
        parse=lambda raw: DishClassificationResult.model_validate(raw).model_dump(),
    )


def pick_best_sellers(shortlist: list[dict], business_type: str) -> AiCallResult:
    """Picks every shortlist entry whose name doesn't contain FORCE_DROP_ME (proves the orchestrator
    fills gaps deterministically when the model under-picks), capped at 12, round-robin by category
    so more than one category survives even from a lopsided shortlist."""
    by_category: dict[str, list[dict]] = {}
    for item in shortlist:
        if "FORCE_DROP_ME" in item["name"]:
            continue
        by_category.setdefault(item["category"], []).append(item)

    picks = []
    while len(picks) < 12 and any(by_category.values()):
        for category in list(by_category):
            bucket = by_category[category]
            if bucket:
                item = bucket.pop(0)
                picks.append({"name": item["name"], "reason": f"a popular {category} choice"})
            else:
                del by_category[category]
            if len(picks) >= 12:
                break

    def get_raw(_attempt: int, model: str) -> tuple[dict, str, int, int, bool]:
        return (
            {"picks": picks},
            model,
            _BEST_SELLER_INPUT_TOKENS,
            _BEST_SELLER_OUTPUT_TOKENS,
            False,
        )

    return run_with_fallback(
        primary_model=settings.AI_MODEL_KITCHEN,
        fallback_model=settings.AI_MODEL_FALLBACK,
        get_raw=get_raw,
        parse=lambda raw: BestSellersResult.model_validate(raw).model_dump(),
    )


_PROTEIN_WORDS = ["chicken", "mutton", "fish", "prawn", "pork"]
_VEG_MAIN_WORDS = ["gobi", "paneer", "mushroom"]


def compose_family_recipe(
    family_name: str,
    member_dish_names: list[str],
    business_type: str,
    stock_items: list[tuple[str, str]],
    excluded_ingredient_names: list[str],
) -> AiCallResult:
    """Step EK-3b Fix A: derives each member's OWN main item from its own dish name — a protein word
    (chicken/mutton/fish/prawn/pork) gets that protein at a realistic weight; "egg" gets Egg
    deliberately given in g (proves recipe_composer forces eggs to pieces); a veg word (gobi/paneer/
    mushroom) gets that item; a dish with none of these (e.g. "Veg Fried Rice") gets no main item at
    all (name "", qty 0) — proves a dish genuinely having no single defining ingredient is left
    alone, not invented. "FORCE_SILLY_QTY" in family_name gives the first member an implausible
    50,000 g qty (proves the sanity fallback-and-flag). "FORCE_FULL_QTY" gives the first member a
    real but large 1,000 g qty (proves a genuinely big portion, like a whole tandoori chicken, is
    accepted, not corrected). "FORCE_MISMATCH" gives every member a Chicken main item regardless of
    its own name (proves the veg/protein mismatch guard drops it and flags "check this").
    Step EK-4a2: "FORCE_PROVIDER_ERROR" in family_name always raises AiProviderCallError (every
    attempt, primary and fallback alike) — proves recipe_composer.compose_family_recipes skips a
    family that genuinely never succeeds instead of failing the whole run."""
    if "FORCE_PROVIDER_ERROR" in family_name:

        def get_raw(_attempt: int, model: str) -> tuple[dict, str, int, int, bool]:
            raise AiProviderCallError(
                "simulated provider failure", status_code=529, exc_type="Overloaded"
            )

        return run_with_fallback(
            primary_model=settings.AI_MODEL_RECIPE,
            fallback_model=settings.AI_MODEL_FALLBACK,
            get_raw=get_raw,
            parse=lambda raw: FamilyRecipeSuggestion.model_validate(raw).model_dump(),
            stage="family_recipe",
            label=family_name,
        )

    default_match = stock_items[0][0] if stock_items else None
    force_silly = "FORCE_SILLY_QTY" in family_name
    force_full = "FORCE_FULL_QTY" in family_name
    force_mismatch = "FORCE_MISMATCH" in family_name
    excluded_norm = {name.lower() for name in excluded_ingredient_names}

    members = []
    for index, dish_name in enumerate(member_dish_names):
        lower = dish_name.lower()
        protein = next((w for w in _PROTEIN_WORDS if w in lower), None)
        if force_mismatch:
            main_name, unit, qty = "Chicken", "g", 180.0
        elif protein:
            qty = 180.0
            if index == 0 and force_silly:
                qty = 50000.0
            elif index == 0 and force_full:
                qty = 1000.0
            main_name, unit = protein.title(), "g"
        elif "egg" in lower:
            main_name, unit, qty = "Egg", "g", 2.0
        else:
            veg = next((w for w in _VEG_MAIN_WORDS if w in lower), None)
            if veg:
                main_name, unit, qty = veg.title(), "g", 150.0
            else:
                main_name, unit, qty = "", "g", 0.0
        members.append(
            {
                "dish_name": dish_name,
                "main_item_name": main_name,
                "main_item_unit": unit,
                "main_item_qty": qty,
            }
        )

    ingredients = []
    if "ginger" not in excluded_norm:
        ingredients.append(
            {
                "name": "Ginger",
                "amount": 15.0,
                "unit": "g",
                "role": "auxiliary",
                "confidence": 0.7,
                "matched_stock_name": default_match,
            }
        )

    def get_raw(_attempt: int, model: str) -> tuple[dict, str, int, int, bool]:
        return (
            {
                "portion_label": "1 plate",
                "members": members,
                "ingredients": ingredients,
                "minor_ingredients": [
                    {
                        "name": "Salt",
                        "amount": 1.0,
                        "unit": "g",
                        "role": "auxiliary",
                        "confidence": 0.6,
                        "matched_stock_name": None,
                    }
                ],
            },
            model,
            _FAMILY_RECIPE_INPUT_TOKENS,
            _FAMILY_RECIPE_OUTPUT_TOKENS,
            False,
        )

    return run_with_fallback(
        primary_model=settings.AI_MODEL_RECIPE,
        fallback_model=settings.AI_MODEL_FALLBACK,
        get_raw=get_raw,
        parse=lambda raw: FamilyRecipeSuggestion.model_validate(raw).model_dump(),
    )


def merge_ingredients(items: list[dict]) -> AiCallResult:
    """Deterministic stand-in for the real model: never merges on its own — each name becomes its own
    singleton group, category always "dry_staples". recipe_composer's own whole-word keyword table
    overrides the obvious categories regardless (same "deterministic rule first" pattern used
    everywhere else in this module), so a wrong guess here never reaches the owner uncorrected; tests
    that need to exercise an actual proposed merge pass their own merge_fn, same as compose_fn/pick_fn
    elsewhere in recipe_composer.py."""
    groups = [
        {"canonical_name": item["name"], "members": [item["name"]], "category": "dry_staples"}
        for item in items
    ]

    def get_raw(_attempt: int, model: str) -> tuple[dict, str, int, int, bool]:
        return ({"groups": groups}, model, _MERGE_INPUT_TOKENS, _MERGE_OUTPUT_TOKENS, False)

    return run_with_fallback(
        primary_model=settings.AI_MODEL_KITCHEN,
        fallback_model=settings.AI_MODEL_FALLBACK,
        get_raw=get_raw,
        parse=lambda raw: IngredientMergeResult.model_validate(raw).model_dump(),
    )


def extract_count_sheet(files: list[dict], fixture: str = "") -> AiCallResult:
    """A canned stock-count sheet reading (count_fixtures.FIXTURES) chosen by `fixture`; an unknown
    name falls back to the settings default. Same schema/fallback harness as a real answer."""
    name = fixture or getattr(settings, "AI_FAKE_STOCK_FIXTURE", DEFAULT_COUNT_FIXTURE)
    raw = COUNT_FIXTURES.get(name, COUNT_FIXTURES[DEFAULT_COUNT_FIXTURE])

    def get_raw(attempt: int, model: str) -> tuple[dict, str, int, int, bool]:
        return raw, model, 1500, 700, False

    return run_with_fallback(
        primary_model=_FAKE_MODEL,
        fallback_model=_FAKE_MODEL,
        get_raw=get_raw,
        parse=lambda payload: SheetReading.model_validate(payload).sanitized(),
        stage="stock_count_read",
    )


_FAKE_STOCK_MATCH_THRESHOLD = 0.7


def match_stock_lines(lines: list[dict], items: list[dict]) -> AiCallResult:
    """Deterministic, never calls the API: for each line the owner's most similar item when above 0.5,
    above 0.7, else null. A line named FORCE_AI_MATCH_ERROR fails the whole call (proves a failed call leaves the
    lines unmatched); FORCE_FOREIGN_ID answers an id outside the list (proves it is dropped)."""
    if any("FORCE_AI_MATCH_ERROR" in line["name"] for line in lines):
        raise AiProviderCallError("forced match failure", exc_type="ForcedFailure")
    valid_ids = {item["id"] for item in items}
    line_ids = {line["line_id"] for line in lines}
    normalised = [(item["id"], normalize_name(item["name"])) for item in items]

    def get_raw(attempt: int, model: str) -> tuple[dict, str, int, int, bool]:
        matches = []
        for line in lines:
            if "FORCE_FOREIGN_ID" in line["name"]:
                matches.append(
                    {"line_id": line["line_id"], "stock_item_id": 987654321, "confidence": 0.99}
                )
                continue
            wanted = normalize_name(line["name"])
            best = max(((similarity(wanted, n), i) for i, n in normalised), default=(0.0, None))
            if best[1] is not None and best[0] > _FAKE_STOCK_MATCH_THRESHOLD:
                matches.append(
                    {"line_id": line["line_id"], "stock_item_id": best[1], "confidence": best[0]}
                )
            else:
                matches.append({"line_id": line["line_id"], "stock_item_id": None, "confidence": 0})
        return {"matches": matches}, model, 400, 150, False

    return run_with_fallback(
        primary_model=_FAKE_MODEL,
        fallback_model=_FAKE_MODEL,
        get_raw=get_raw,
        parse=lambda payload: StockMatchResult.model_validate(payload).sanitized(
            valid_ids, line_ids
        ),
        stage="stock_count_match",
    )
