"""Step 79 (SC-3): `parse_quantity` — the ONE function that turns what a person wrote ("2", "2.5", "2½",
"1/2", "1 kg 200 g", "१,२००") into a number, used for both Excel/CSV cells and handwritten-sheet
quantity text. Pure Python, no database. It never guesses: anything ambiguous or unreadable gives a
value of None and a flag the review screen can show.

Flags:
  not_counted    blank or "-": nobody counted it (the review marks it, it is NOT zero)
  ambiguous      digits that can mean more than one thing ("2-3", "5 or 6", "1/2/3")
  unreadable     no number could be read
  negative       a minus sign: never a real count
  decimal_comma  "2,5" read as 2.5 (a comma with 1-2 digits after it is a decimal comma in India)
A real zero ("0", "nil", "none") is value 0 with no flags."""

import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

_ZERO_WORDS = {"nil", "nill", "none", "zero"}
_BLANK_MARKS = {"", "-", "--", "---", "–", "—", "_", "/", "x"}
_UNICODE_FRACTIONS = {
    "½": "1/2",
    "¼": "1/4",
    "¾": "3/4",
    "⅓": "1/3",
    "⅔": "2/3",
    "⅛": "1/8",
    "⅜": "3/8",
    "⅝": "5/8",
    "⅞": "7/8",
}

# A number token: "2 1/2", "1/2", "1,20,000.5", "2,5", "2.5", "2". Longest/most specific first.
_NUMBER = (
    r"\d+\s+\d+/\d+"
    r"|\d+/\d+"
    r"|\d{1,3}(?:,\d{2,3})+(?:\.\d+)?"
    r"|\d+,\d{1,2}(?!\d)"
    r"|\d+(?:\.\d+)?"
)
_UNIT = r"[^\s\d.,/\-]+\.?"
_SINGLE = re.compile(rf"^({_NUMBER})\s*({_UNIT})?$")
_MIXED = re.compile(rf"^({_NUMBER})\s*({_UNIT})\s*({_NUMBER})\s*({_UNIT})$")

# Known spellings -> the app's unit labels, and (family, size in the family's smallest unit) so
# "1 kg 200 g" can be added up. Anything else keeps the person's own unit word.
_UNIT_NAMES = {
    "kg": "kg", "kgs": "kg", "kilo": "kg", "kilos": "kg", "kilogram": "kg", "kilograms": "kg",
    "किलो": "kg", "ಕೆಜಿ": "kg",
    "g": "g", "gm": "g", "gms": "g", "gram": "g", "grams": "g", "gr": "g", "ग्राम": "g",
    "l": "L", "lt": "L", "ltr": "L", "ltrs": "L", "litre": "L", "litres": "L", "liter": "L",
    "liters": "L", "लीटर": "L",
    "ml": "ml", "mls": "ml",
    "p": "piece", "pc": "piece", "pcs": "piece", "piece": "piece", "pieces": "piece", "no": "piece",
    "nos": "piece", "number": "piece",
    "dz": "dozen", "dzn": "dozen", "dozen": "dozen", "doz": "dozen",
    "pact": "packet", "pkt": "packet", "pkts": "packet", "pack": "packet", "packs": "packet",
    "packet": "packet", "packets": "packet",
    "tray": "tray", "trays": "tray",
}  # fmt: skip
_UNIT_SIZE = {"kg": ("weight", Decimal(1000)), "g": ("weight", Decimal(1)),
              "L": ("volume", Decimal(1000)), "ml": ("volume", Decimal(1))}  # fmt: skip


@dataclass
class QuantityParse:
    value: Decimal | None
    unit: str | None = None  # the unit written with the number, in the app's labels when known
    flags: list[str] = field(default_factory=list)
    unit_raw: str | None = (
        None  # the unit word exactly as written ("Pc", "Pact"), before normalising
    )


def _digits_to_ascii(text: str) -> str:
    """Devanagari, Kannada and other decimal digits -> 0-9."""
    return "".join(
        str(unicodedata.digit(ch)) if ch.isdigit() and not ch.isascii() else ch for ch in text
    )


def _canonical_unit(raw: str) -> str:
    word = raw.strip().rstrip(".").lower()
    return _UNIT_NAMES.get(word, word)


def normalize_unit(raw: str | None) -> str:
    """p/pc/pcs/nos/piece(s) -> piece, pact/pkt/pack/packet -> packet, gm/gms/gram(s) -> g,
    kg/kgs/kilo -> kg, ltr/litre/l -> L, ml stays; any other word is kept as written (lower-cased)."""
    return _canonical_unit(raw) if raw and raw.strip() else ""


# A dot straight after the number and before a unit letter, with no digit after it: "1.P", "1. Pc".
_DOT_UNIT = re.compile(r"^(\d+)\s*\.\s*(?=[^\s\d.,/\-])")


def _number_value(token: str, flags: list[str]) -> Decimal | None:
    token = token.strip()
    try:
        if " " in token:
            whole, fraction = token.split(None, 1)
            numerator, denominator = fraction.split("/")
            if Decimal(denominator) == 0:
                return None
            return Decimal(whole) + Decimal(numerator) / Decimal(denominator)
        if "/" in token:
            numerator, denominator = token.split("/")
            if Decimal(denominator) == 0:
                return None
            return Decimal(numerator) / Decimal(denominator)
        if re.fullmatch(r"\d+,\d{1,2}", token):
            flags.append("decimal_comma")
            return Decimal(token.replace(",", "."))
        return Decimal(token.replace(",", ""))
    except (InvalidOperation, ValueError, ZeroDivisionError):
        return None


def _quantized(value: Decimal) -> Decimal:
    value = value.quantize(Decimal("0.001"))
    return value.quantize(Decimal(1)) if value == value.to_integral() else value.normalize()


def parse_quantity(text) -> QuantityParse:
    """See the module docstring. `text` may be a str, a number, or None."""
    if text is None:
        return QuantityParse(None, None, ["not_counted"])
    if isinstance(text, bool):
        return QuantityParse(None, None, ["unreadable"])
    if isinstance(text, int | float | Decimal):
        number = Decimal(str(text))
        if number < 0:
            return QuantityParse(None, None, ["negative"])
        return QuantityParse(_quantized(number))
    raw = _digits_to_ascii(str(text)).strip().lower()
    for symbol, replacement in _UNICODE_FRACTIONS.items():
        raw = re.sub(rf"(\d)\s*{symbol}", rf"\1 {replacement}", raw).replace(symbol, replacement)
    raw = re.sub(r"\s+", " ", raw)
    if _DOT_UNIT.match(raw):
        # "1.P" is the number 1 followed by a unit, not a decimal point: read it, but keep it on the
        # review's "check this" list.
        result = _parse_clean(_DOT_UNIT.sub(r"\1 ", raw, count=1))
        if result.value is not None:
            result.flags.append("check_quantity")
        return result
    return _parse_clean(raw)


def _parse_clean(raw: str) -> QuantityParse:
    if raw in _BLANK_MARKS:
        return QuantityParse(None, None, ["not_counted"])
    if raw in _ZERO_WORDS:
        return QuantityParse(Decimal(0))
    if raw.startswith("-") or raw.startswith("−"):
        return QuantityParse(None, None, ["negative"])

    mixed = _MIXED.match(raw)
    if mixed:
        first_n, first_u, second_n, second_u = mixed.groups()
        unit_a, unit_b = _canonical_unit(first_u), _canonical_unit(second_u)
        size_a, size_b = _UNIT_SIZE.get(unit_a), _UNIT_SIZE.get(unit_b)
        if size_a and size_b and size_a[0] == size_b[0] and size_a[1] > size_b[1]:
            flags: list[str] = []
            a, b = _number_value(first_n, flags), _number_value(second_n, flags)
            if a is not None and b is not None:
                return QuantityParse(
                    _quantized(a + b * size_b[1] / size_a[1]), unit_a, flags, first_u.rstrip(".")
                )
        return QuantityParse(None, None, ["ambiguous"])

    single = _SINGLE.match(raw)
    if single:
        flags = []
        value = _number_value(single.group(1), flags)
        if value is None:
            return QuantityParse(None, None, ["unreadable"])
        unit_word = single.group(2).rstrip(".") if single.group(2) else None
        unit = _canonical_unit(unit_word) if unit_word else None
        return QuantityParse(_quantized(value), unit, flags, unit_word)

    return QuantityParse(None, None, ["ambiguous" if re.search(r"\d", raw) else "unreadable"])


# Photo sheets: only a unit that cannot mean two things is filled in. "PC", "pcs", "nos", "pkt" or no
# unit at all could be a piece, a pack, a bottle... so the owner is asked once per written word.
CLEAR_UNITS = frozenset({"kg", "g", "L", "ml"})
NO_UNIT_WORD = "(none)"


def is_clear_unit(unit: str | None) -> bool:
    return (unit or "") in CLEAR_UNITS


def unit_word_key(raw: str | None) -> str:
    """The key the owner's answer to "what does PC mean?" is stored under: the unit word as written,
    lower-cased ("PC" and "Pc" are one word); NO_UNIT_WORD when the line has no unit at all."""
    word = re.sub(r"\s+", " ", str(raw or "")).strip().rstrip(".").lower()
    return word[:20] if word else NO_UNIT_WORD
