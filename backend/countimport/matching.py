"""Step 81 (SC-4): matching each line of a count-sheet draft to one of the owner's stock items. The
result is a SUGGESTION stored in the draft: the owner confirms in a later step and nothing is created
here. Same ladder and thresholds as the bill import (invoices/import_matching.py), with a qualifier rule.

Order, stopping at the first hit per line (both `name_as_written` and `name_english` are tried):
  a. a remembered alias (StockItemAlias)           -> matched, how "alias"
  b. the exact normalised name of an item          -> matched, how "exact"
  c. fuzzy similarity: a clear, unambiguous >= 0.92 -> matched, how "fuzzy";
                       0.6 to 0.92, or a near tie   -> check_match with the best item + <= 3 alternatives
  d. everything still unresolved goes to the AI in ONE call; its pick is ALWAYS check_match, how "ai"
  e. otherwise                                      -> new_item (with a suggested new item) / unmatched

QUALIFIER RULE: bracketed words and size tokens must be equal for a sure match ("Sprite (Bottle)" vs
"Sprite (Canned)", "Water (1L)" vs "Water (0.5L)"): a mismatch caps the score below the matched
threshold, so it is at best check_match (flag `variant_differs`). The EK never-merge list for the
business type is respected too. A failed AI call never fails the import: those lines stay unresolved.

WORD RULE (Step 87): an item whose words are all in the line while the line has extra words ("Chicken"
for "Chiken Tika") is a poor match: it is never the "Looks like" suggestion, only an alternative in the
pick list, and the line becomes a new-item suggestion. Words match with typos ("chiken" ~ "chicken")."""

import logging
import re
from decimal import Decimal

from ai.ingredient_names import _singular_word
from ai.limits import record_usage
from ai.models import AiUsageKind
from ai.provider import match_stock_lines
from ai.provider.errors import AiProviderCallError, AiSchemaError
from invoices.import_matching import (
    ALTERNATIVE_MIN_SCORE,
    CHECK_SCORE,
    CLOSE_MARGIN,
    CLOSE_SCORE,
    MAX_ALTERNATIVES,
)
from invoices.normalize import normalize_name, similarity
from stock.models import Unit
from stock.services import suggest_low_stock_category

from .models import StockItemAlias, StockItemAliasKind
from .quantity import normalize_unit

logger = logging.getLogger(__name__)

WORD_MATCH = 0.75  # two words count as the same word from this similarity (typos, plurals)
VARIANT_CAP = 0.91  # just under CLOSE_SCORE: a different variant is never a sure match
NEVER_MERGE_SCORE = 0.3  # below even the alternatives list
SAME_PRODUCT_FLOOR = 0.75  # the same product named with a size or pack is at least a "Looks like"

_BRACKET = re.compile(r"[\(\[]([^\)\]]*)[\)\]]")
_SIZE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(kgs?|gms?|grams?|g|ml|ltrs?|litres?|liters?|l|pcs?|packs?)\b"
)
_SIZE_UNIT = {
    "kg": "kg", "kgs": "kg", "g": "g", "gm": "g", "gms": "g", "gram": "g", "grams": "g",
    "ml": "ml", "l": "l", "ltr": "l", "ltrs": "l", "litre": "l", "litres": "l", "liter": "l",
    "liters": "l", "pc": "pc", "pcs": "pc", "pack": "pack", "packs": "pack",
}  # fmt: skip


def qualifiers(name: str) -> frozenset[str]:
    """The words in brackets plus every size token ("1L", "0.5L", "500g") in a name."""
    lowered = str(name or "").lower()
    tokens: set[str] = set()
    for inner in _BRACKET.findall(lowered):
        tokens.update(normalize_name(_SIZE.sub(" ", inner)).split())
    for number, unit in _SIZE.findall(lowered):
        tokens.add(format(Decimal(number).normalize(), "f") + _SIZE_UNIT[unit])
    return frozenset(tokens)


def _never_merge_pairs(business) -> list:
    from ai.recipe_composer import _never_merge_pairs

    return _never_merge_pairs(business.business_type)


def _never_merge_conflict(a: str, b: str, pairs: list) -> bool:
    if not pairs:
        return False
    from ai.recipe_composer import _never_merge_conflict as conflict

    return conflict(a, b, pairs)


# Words that only say how a thing is packed or sold. "Water (1L)" and "Water bottle" are one product;
# "Sprite bottle" and "Water bottle" are not, even though both end in "bottle".
_PACKING_WORDS = frozenset(
    {
        "bottle", "can", "canned", "tin", "pack", "packet", "pkt", "box", "carton", "crate", "jar",
        "sachet", "pouch", "pc", "pcs", "piece", "nos", "loose", "and", "of", "the", "with", "for",
    }
)  # fmt: skip


def product_words(name: str) -> list[str]:
    """What the product IS: its singular words with bracketed text, sizes and packing words taken out
    ("Water (1L)" -> [water], "Tea Powder" -> [tea, powder], "Coca Cola (Canned)" -> [coca, cola]).
    A name made only of packing words keeps them."""
    lowered = _SIZE.sub(" ", _BRACKET.sub(" ", str(name or "").lower()))
    words = [_singular_word(w) for w in normalize_name(lowered).split()]
    core = [w for w in words if w not in _PACKING_WORDS]
    return core or words


def same_product(a: str, b: str) -> bool:
    """Is this the same THING, not just a similar name? Tea powder is not Coffee powder, BBQ sauce is
    not Soy sauce, Nacho cheese sauce is not a Cheese slice, Fast&Up Orange is not Pulpy Orange. The
    words that make up the product must all be on both sides (a typo still counts: coffe ~ coffee)."""
    words_a, words_b = product_words(a), product_words(b)
    if not words_a or not words_b:
        return False
    return _covered(words_a, words_b) and _covered(words_b, words_a)


def _ref(item: dict, score: float | None = None) -> dict:
    ref = {"stock_item_id": item["id"], "name": item["name"]}
    if score is not None:
        ref["score"] = round(score, 3)
    return ref


def _match(status, how=None, *, item=None, score=None, alternatives=None, variant=False) -> dict:
    match = {
        "status": status,
        "how": how,
        "stock_item_id": item["id"] if item else None,
        "stock_item_name": item["name"] if item else None,
        "score": round(score, 3) if score is not None else None,
        "alternatives": alternatives or [],
    }
    if variant:
        match["variant_differs"] = True
    if status == "check_match":
        # Whether "Remember this match" starts ticked: only for a close fuzzy match, never for an AI
        # pick or a weak one (the owner can always switch it).
        match["remember_default"] = bool(how == "fuzzy" and score is not None and score >= 0.85)
    return match


def _same_word(a: str, b: str) -> bool:
    if a == b or similarity(a, b) >= WORD_MATCH:
        return True
    return min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a))


def _covered(words: list[str], others: list[str]) -> bool:
    return all(any(_same_word(w, o) for o in others) for w in words)


def word_relation(line_name: str, item_norm: str) -> str:
    """equal | line_more (every item word is in the line, which has extra words) | item_more | other."""
    # Brackets, sizes and packing words are not part of what the product IS (see product_words).
    line_words = product_words(line_name)
    item_words = [w for w in item_norm.split() if w not in _PACKING_WORDS] or item_norm.split()
    if not line_words or not item_words:
        return "other"
    item_in_line = _covered(item_words, line_words)
    line_in_item = _covered(line_words, item_words)
    if item_in_line and line_in_item:
        return "equal"
    if item_in_line:
        return "line_more"
    if line_in_item:
        return "item_more"
    return "other"


def _candidate_names(line: dict) -> list[str]:
    names = [line.get("name_as_written") or "", line.get("name_english") or ""]
    seen, out = set(), []
    for name in names:
        key = normalize_name(name)
        if key and key not in seen:
            seen.add(key)
            out.append(name)
    return out


def _scored(name: str, items: list[dict], pairs: list) -> list[tuple[float, bool, dict]]:
    """[(adjusted score, same qualifiers, item)] best first."""
    norm = normalize_name(name)
    quals = qualifiers(name)
    rows = []
    for item in items:
        raw = similarity(norm, item["norm"])
        if _never_merge_conflict(name, item["name"], pairs) or not same_product(name, item["name"]):
            rows.append((NEVER_MERGE_SCORE, False, item))
            continue
        # The same product with only a size or pack in the name ("Water (1L)" ~ "Water bottle") is
        # worth a "Looks like", never a sure match (the variant rule below caps it).
        raw = max(raw, SAME_PRODUCT_FLOOR)
        same = quals == item["quals"]
        rows.append((raw if same else min(raw, VARIANT_CAP), same, item))
    rows.sort(key=lambda r: -r[0])
    return rows


def _first_pass(line: dict, items: list[dict], aliases: dict, pairs: list):
    """Steps a to c. Returns (match, scored rows for the AI step's alternatives); match is None when
    the line is still unresolved."""
    names = _candidate_names(line)
    by_id = {item["id"]: item for item in items}
    if not names:
        return _match("unmatched"), []
    for name in names:  # a. remembered alias
        alias = aliases.get(normalize_name(name))
        if alias is None:
            continue
        if alias.kind == StockItemAliasKind.ITEM and alias.stock_item_id in by_id:
            return _match("matched", "alias", item=by_id[alias.stock_item_id], score=1.0), []
        if alias.kind == StockItemAliasKind.NOT_ITEM:
            return _match("unmatched", "alias"), []
    for name in names:  # b. exact normalised name
        norm = normalize_name(name)
        for item in items:
            if item["norm"] == norm:
                return _match("matched", "exact", item=item, score=1.0), []

    best_rows: list[tuple[float, bool, dict]] = []
    best_name = names[0]
    for name in names:  # c. fuzzy: the better of the two names
        rows = _scored(name, items, pairs)
        if rows and (not best_rows or rows[0][0] > best_rows[0][0]):
            best_rows, best_name = rows, name
    if not best_rows:
        return None, []
    best_score, best_same, best = best_rows[0]
    second_score = best_rows[1][0] if len(best_rows) > 1 else 0.0
    others = [
        _ref(item, score) for score, _same, item in best_rows[1:] if score >= ALTERNATIVE_MIN_SCORE
    ][:MAX_ALTERNATIVES]
    if best_score >= CHECK_SCORE and word_relation(best_name, best["norm"]) == "line_more":
        # The line is more specific than the item: not a "Looks like", only a pick-list alternative.
        listed = [_ref(best, best_score)] + others
        return _match("unmatched", alternatives=listed[: MAX_ALTERNATIVES + 1]), best_rows
    if best_score >= CLOSE_SCORE and best_score - second_score >= CLOSE_MARGIN and best_same:
        return _match("matched", "fuzzy", item=best, score=best_score), best_rows
    if best_score >= CHECK_SCORE:
        return (
            _match(
                "check_match",
                "fuzzy",
                item=best,
                score=best_score,
                alternatives=others,
                variant=not best_same,
            ),
            best_rows,
        )
    return None, best_rows


def _tidy(name: str) -> str:
    name = re.sub(r"\s+", " ", name or "").strip()
    return name.title() if name.islower() or name.isupper() else name


def _suggest_unit(written: str | None) -> str | None:
    unit = normalize_unit(written)
    if unit == "packet":
        unit = "pack"
    return unit if unit in Unit.values else None


def suggest_new_item(line: dict) -> dict | None:
    """What a new stock item for this line could look like (never created here): the English reading
    when the model was confident of one, else the name as written; the unit from the sheet; the
    low-stock category from the same keyword guess EK setup uses."""
    name = _tidy(line.get("name_english") or line.get("name_as_written") or "")
    if not name:
        return None
    return {
        "name": name,
        # An unclear written unit ("PC") is the owner's call, never a guess.
        "unit": _suggest_unit(line.get("unit_as_written"))
        if line.get("unit_clear", True)
        else None,
        "low_stock_category": suggest_low_stock_category(name),
    }


def match_draft_lines(business, lines: list[dict], *, provider=None, record: bool = True) -> None:
    """Adds `match` and `suggested_new_item` to each line dict, in place."""
    items = [
        {
            "id": item.id,
            "name": item.name,
            "norm": normalize_name(item.name),
            "quals": qualifiers(item.name),
        }
        for item in business.stock_items.filter(active=True)
    ]
    aliases = {a.normalized_alias: a for a in StockItemAlias.objects.filter(business=business)}
    pairs = _never_merge_pairs(business)

    unresolved: list[tuple[dict, list]] = []
    for line in lines:
        match, rows = _first_pass(line, items, aliases, pairs) if items else (None, [])
        line["suggested_new_item"] = None
        if match is None:
            unresolved.append((line, rows))
            line["match"] = _match("unmatched")
        else:
            line["match"] = match

    if unresolved and items:
        picks = _ask_ai(business, [ln for ln, _ in unresolved], provider, record, items)
        by_id = {item["id"]: item for item in items}
        for line, rows in unresolved:
            pick = picks.get(line["line_id"])
            if pick and pick["stock_item_id"] in by_id:
                item = by_id[pick["stock_item_id"]]
                if not any(same_product(n, item["name"]) for n in _candidate_names(line)):
                    continue  # the AI's pick is a different product: no suggestion
                same = any(qualifiers(n) == item["quals"] for n in _candidate_names(line))
                if any(
                    word_relation(n, item["norm"]) == "line_more" for n in _candidate_names(line)
                ):
                    line["match"] = _match(
                        "unmatched",
                        alternatives=[_ref(item)]
                        + [
                            _ref(other, score)
                            for score, _s, other in rows
                            if other["id"] != item["id"] and score >= ALTERNATIVE_MIN_SCORE
                        ][:MAX_ALTERNATIVES],
                    )
                    continue
                # An AI pick is never "matched": the owner always confirms it.
                line["match"] = _match(
                    "check_match",
                    "ai",
                    item=item,
                    score=pick["confidence"],
                    alternatives=[
                        _ref(other, score)
                        for score, _s, other in rows
                        if other["id"] != item["id"] and score >= ALTERNATIVE_MIN_SCORE
                    ][:MAX_ALTERNATIVES],
                    variant=not same,
                )

    for line in lines:
        status = line["match"]["status"]
        remembered_not_item = status == "unmatched" and line["match"]["how"] == "alias"
        if remembered_not_item:
            continue
        wants_suggestion = status == "unmatched" or line["match"].get("variant_differs")
        if wants_suggestion:
            suggestion = suggest_new_item(line)
            line["suggested_new_item"] = suggestion
            if status == "unmatched" and suggestion:
                line["match"]["status"] = "new_item"


def _ask_ai(business, lines: list[dict], provider, record: bool, items: list[dict]) -> dict:
    """ONE call for every unresolved line. Any failure just means no suggestions."""
    payload_lines = [
        {
            "line_id": ln["line_id"],
            "name": " / ".join(_candidate_names(ln)) or ln.get("name_as_written", ""),
        }
        for ln in lines
    ]
    payload_items = [{"id": i["id"], "name": i["name"]} for i in items]
    try:
        result = (provider or match_stock_lines)(payload_lines, payload_items)
    except (AiProviderCallError, AiSchemaError):
        logger.warning("stock count match call failed for business %s", business.id)
        return {}
    except Exception:  # noqa: BLE001 - matching is a bonus; it must never fail the import
        logger.exception("stock count match call crashed for business %s", business.id)
        return {}
    if record:
        record_usage(
            business=business,
            kind=AiUsageKind.STOCK_COUNT_MATCH,
            model=result.model,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        )
    return {m["line_id"]: m for m in result.data["matches"] if m["stock_item_id"] is not None}


def rematch_name(business, line: dict, name: str) -> dict:
    """The line as it is when the owner has corrected its name: matching re-run for that name only
    (remembered alias, exact, fuzzy; NO AI call), a new-item suggestion when nothing close is found.
    Returns a copy; the as-written name is kept as read (it is what an alias is remembered under)."""
    name = re.sub(r"\s+", " ", str(name or "")).strip()[:120]
    items = [
        {
            "id": item.id,
            "name": item.name,
            "norm": normalize_name(item.name),
            "quals": qualifiers(item.name),
        }
        for item in business.stock_items.filter(active=True)
    ]
    aliases = {a.normalized_alias: a for a in StockItemAlias.objects.filter(business=business)}
    probe = {"line_id": line["line_id"], "name_as_written": name, "unit_as_written": ""}
    match, _rows = (
        _first_pass(probe, items, aliases, _never_merge_pairs(business)) if items else (None, [])
    )
    if match is None:
        match = _match("unmatched")
    out = {**line, "name_english": name, "name_edited": True, "match": match}
    out["suggested_new_item"] = None
    remembered_not_item = match["status"] == "unmatched" and match["how"] == "alias"
    if not remembered_not_item and (match["status"] == "unmatched" or match.get("variant_differs")):
        suggestion = suggest_new_item({**line, "name_english": name, "name_as_written": name})
        out["suggested_new_item"] = suggestion
        if match["status"] == "unmatched" and suggestion:
            out["match"] = {**match, "status": "new_item"}
    return out
