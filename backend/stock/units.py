"""Step U1b-1: the one shared unit-family/base-unit module — used today by the base-unit backfill
migration and `ai/matching.py`, and from U1b-2 onward by every quantity-entry screen's serializer
(purchases/counts/wastage/recipe rows) to convert a typed kg/L/tonne/pack amount down to the stock
item's stored base unit before it's saved. Nothing here talks to the database — pure lookups/maths
only, so a migration can import it safely without depending on app state at a particular point in
history (the backfill migration keeps its own frozen copy of the mapping instead, since a migration
must never change behaviour if this module changes later — see that migration's docstring)."""

from dataclasses import dataclass
from decimal import Decimal


class UnitFamily:
    WEIGHT = "weight"
    VOLUME = "volume"
    COUNT = "count"

    CHOICES = [
        (WEIGHT, "Weight"),
        (VOLUME, "Volume"),
        (COUNT, "Count"),
    ]


# Every stock Unit (stock.models.Unit) mapped to the family it belongs to. `kg`/`L`/`tonne` are
# entry-only aliases for the weight/volume families (a StockItem's own `unit` is never one of them
# once the base-unit migration has run) — they still need an entry here so a purchase/count/
# wastage/recipe entry screen can convert a typed "25 kg" against an item whose stored unit is "g".
# `bottle` is a count-family pack unit (Decision 5 — U1b-1 report): a business counts bottles as
# discrete pieces; `StockItem.pack_size_base_qty` may record one bottle's liquid size (e.g. 750 ml)
# for display only, never for base-unit maths. Every other label (piece/pack/dozen/m/sheet/roll/
# set/box/bag/tray) has no sibling unit and stays its own one-member count family, same as today.
UNIT_FAMILY = {
    "kg": UnitFamily.WEIGHT,
    "g": UnitFamily.WEIGHT,
    "tonne": UnitFamily.WEIGHT,
    "L": UnitFamily.VOLUME,
    "ml": UnitFamily.VOLUME,
}

# The one stored base unit for a convertible family — count has none (a count item's own unit,
# whatever it is, is already its base unit).
BASE_UNIT_FOR_FAMILY = {
    UnitFamily.WEIGHT: "g",
    UnitFamily.VOLUME: "ml",
}

# "How many base units is one of these" — only entry-only aliases need a factor; a stock item's own
# base unit (g, ml, or any count label) never does, since no conversion happens for it.
ENTRY_UNIT_TO_BASE_FACTOR = {
    "kg": Decimal("1000"),
    "tonne": Decimal("1000000"),
    "L": Decimal("1000"),
}


def unit_family(unit: str) -> str:
    return UNIT_FAMILY.get(unit, UnitFamily.COUNT)


def base_unit_for(unit: str) -> str:
    """The base unit `unit` ultimately stores as — itself, unless it's an entry-only alias."""
    family = unit_family(unit)
    return BASE_UNIT_FOR_FAMILY.get(family, unit)


# Step U1b-2: generic "packaged" entry-unit labels — a business typing a purchase/count/wastage/
# recipe quantity in packets/bags/tins/bottles/boxes rather than the item's own base unit. Only
# meaningful for a weight/volume item that has set `StockItem.pack_size_base_qty`; never applied to
# a count-family item (Decision 5, U1a report — a "bottle" stock item counts bottles as pieces, its
# own pack_size_base_qty if any is display-only, never base-unit maths).
#
# Step 77 (SC-2): `tray` joins the set, and a COUNT item can now take a pack size too — "30 eggs per
# tray", "12 boxes per packet" — so a sheet that says "2 trays" converts to 60 pieces. A tin is a pack
# of weight or volume (15 L). The one exception: a count item whose own unit is `bottle` keeps its
# pack size as display-only (Decision 5 — it records the liquid size, not a count), so it takes no
# pack entry units.
PACK_ENTRY_UNITS = frozenset(
    {"packet", "bag", "tin", "bottle", "box", "tray", "crate", "case", "carton", "pack"}
)

# Setup UX step 2: the names an owner can give an item's pack.
PACK_NAMES = ("crate", "box", "case", "carton", "pack")

# A weight/volume item's own base unit plus every entry-only alias that converts cleanly to it —
# the one table `entry_units_for` draws from before layering on pack units. Count-family items have
# no entry here: their only entry unit is the item's own `unit`, handled as the fallback below.
_FAMILY_ENTRY_FACTORS = {
    UnitFamily.WEIGHT: {"g": Decimal("1"), "kg": Decimal("1000"), "tonne": Decimal("1000000")},
    UnitFamily.VOLUME: {"ml": Decimal("1"), "L": Decimal("1000")},
}

# Base-unit storage precision (Decision 4, U1a report — kept at 3dp, unchanged) and the per-base-
# unit price precision (Decision 1 — widened to 4dp in U1b-1).
QUANTITY_QUANTUM = Decimal("0.001")
PRICE_QUANTUM = Decimal("0.0001")
# How far a stored amount displays as its major unit (1,000 g -> kg, 1,000 ml -> L) and back.
MAJOR_UNIT_FOR_FAMILY = {UnitFamily.WEIGHT: "kg", UnitFamily.VOLUME: "L"}
MAJOR_UNIT_FACTOR = Decimal("1000")


class UnitEntryError(ValueError):
    """A typed entry unit doesn't apply to this stock item — wrong family, or a pack unit with no
    pack size set yet. Pure Python, not a DRF exception: each app's view/serializer turns this into
    its own row-numbered validation error, same split as every other cross-row check in this repo."""


def entry_units_for(stock_item) -> dict[str, Decimal]:
    """Every entry unit this stock item accepts, mapped to its "how many base units is one of
    these" factor. A count-family item (and any weight/volume item with no pack size set) only ever
    accepts its own unit, factor 1."""
    factors = dict(_FAMILY_ENTRY_FACTORS.get(stock_item.unit_family, {}))
    if not factors:
        # Count family: its own unit, plus pack units when a pack size is set. Setup UX step 2: a
        # bottle item takes them too (1 crate = 24 bottles); its old display-only pack sizes were
        # cleared by stock migration 0016 so they can never multiply stock.
        factors = {stock_item.unit: Decimal("1")}
        if stock_item.pack_size_base_qty:
            for pack_unit in PACK_ENTRY_UNITS - {stock_item.unit}:
                factors[pack_unit] = stock_item.pack_size_base_qty
        return factors
    if stock_item.pack_size_base_qty:
        for pack_unit in PACK_ENTRY_UNITS:
            factors[pack_unit] = stock_item.pack_size_base_qty
    return factors


def _unit_error_message(unit: str, stock_item) -> str:
    if unit in PACK_ENTRY_UNITS and not stock_item.pack_size_base_qty:
        return "Set this item's pack size before entering crates/packs/trays/packets/bags/tins."
    allowed = ", ".join(sorted(entry_units_for(stock_item)))
    return f"Enter this item's quantity in one of: {allowed}."


def convert_entry_quantity(quantity: Decimal, entry_unit: str | None, stock_item) -> Decimal:
    """A typed quantity, in `entry_unit` (None means "already the item's own base unit" — the
    pre-U1b-2 behaviour, so an old caller that never sends an entry unit keeps working unchanged),
    converted down to the stock item's base unit. Raises UnitEntryError for a unit this item
    doesn't accept (wrong family, or a pack unit with no pack size)."""
    unit = entry_unit or stock_item.unit
    factors = entry_units_for(stock_item)
    if unit not in factors:
        raise UnitEntryError(_unit_error_message(unit, stock_item))
    return (quantity * factors[unit]).quantize(QUANTITY_QUANTUM)


def convert_entry_price(
    price_per_entry_unit: Decimal, entry_unit: str | None, stock_item
) -> Decimal:
    """ "Rs 280 per kg" -> price per base unit (e.g. per gram), same entry-unit rules and errors as
    convert_entry_quantity."""
    unit = entry_unit or stock_item.unit
    factors = entry_units_for(stock_item)
    if unit not in factors:
        raise UnitEntryError(_unit_error_message(unit, stock_item))
    return (price_per_entry_unit / factors[unit]).quantize(PRICE_QUANTUM)


@dataclass(frozen=True)
class BaseConversion:
    """What `convert_to_base` returns: `ok` with the base quantity, `needs_pack_size` (a tray/packet/
    tin... typed for an item with no pack size yet — the review asks the owner for one), or
    `wrong_unit` (a unit this item can't take at all)."""

    status: str
    quantity: Decimal | None = None
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def convert_to_base(stock_item, quantity: Decimal, unit: str | None) -> BaseConversion:
    """A typed quantity in `unit` -> the item's base quantity, never raising: the import review needs
    to show "needs pack size" next to a line instead of failing the whole sheet. Same rules and
    arithmetic as `convert_entry_quantity` (it is called, not copied)."""
    try:
        return BaseConversion("ok", convert_entry_quantity(quantity, unit, stock_item))
    except UnitEntryError as exc:
        chosen = unit or stock_item.unit
        if chosen in PACK_ENTRY_UNITS and not stock_item.pack_size_base_qty:
            return BaseConversion("needs_pack_size", None, str(exc))
        return BaseConversion("wrong_unit", None, str(exc))


def _trim(value: Decimal, places: int = 2) -> Decimal:
    """Up to 2 decimals, whole numbers shown without a trailing '.00'/'.X0' — e.g. 3.2, not 3.20;
    999, not 999.00. Decimal.normalize() is deliberately avoided: it can fall back to exponential
    notation (e.g. Decimal('999.00').normalize() == Decimal('9.99E+2')), which is fine for maths but
    wrong to hand back as a display string."""
    quantized = value.quantize(Decimal(1).scaleb(-places))
    if quantized == 0 and value != 0:
        # A small amount never shows as 0 (0.005 pack, 0.0004 kg): keep three decimals, at least 0.001.
        quantized = max(value.quantize(Decimal("0.001")), Decimal("0.001"))
    if quantized == quantized.to_integral():
        return quantized.quantize(Decimal(1))
    for shorter in range(1, places):
        cut = quantized.quantize(Decimal(1).scaleb(-shorter))
        if quantized == cut:
            return cut
    return quantized


def display_quantity(base_qty: Decimal, unit: str) -> tuple[Decimal, str]:
    """A stored base-unit amount rolled up for display: >=1,000 g/ml shows as kg/L (up to 2
    decimals), otherwise the plain base number — whole numbers wherever possible either way."""
    family = unit_family(unit)
    major_unit = MAJOR_UNIT_FOR_FAMILY.get(family)
    if major_unit is not None and base_qty >= MAJOR_UNIT_FACTOR:
        return _trim(base_qty / MAJOR_UNIT_FACTOR), major_unit
    # Packs and pieces are small fractions of a whole: up to three decimals (0.005 pack).
    return _trim(base_qty, 3 if major_unit is None else 2), unit


def display_price_per_major_unit(base_price: Decimal | None, unit: str) -> Decimal | None:
    """The owner-facing price — always per kg/L for a weight/volume item, unchanged for anything
    else — never what's actually stored (price per base unit) or typed."""
    if base_price is None:
        return None
    family = unit_family(unit)
    if family in (UnitFamily.WEIGHT, UnitFamily.VOLUME):
        return (base_price * MAJOR_UNIT_FACTOR).quantize(Decimal("0.01"))
    return base_price.quantize(Decimal("0.01"))


def display_quantities(
    values: dict[str, Decimal | None], unit: str
) -> tuple[dict[str, Decimal | None], str]:
    """Several related stored base-unit quantities for the same item (gap vs expected, wasted vs
    bought, ...), rolled up onto one shared display unit so a UI showing them side by side never
    mixes g and kg — the unit is picked from whichever of them is biggest, same 1,000+ threshold as
    display_quantity."""
    family = unit_family(unit)
    major_unit = MAJOR_UNIT_FOR_FAMILY.get(family)
    biggest = max((abs(v) for v in values.values() if v is not None), default=Decimal("0"))
    if major_unit is not None and biggest >= MAJOR_UNIT_FACTOR:
        converted = {
            k: (_trim(v / MAJOR_UNIT_FACTOR) if v is not None else None) for k, v in values.items()
        }
        return converted, major_unit
    return {k: (_trim(v) if v is not None else None) for k, v in values.items()}, unit


def report_group_key(unit: str) -> str:
    """The bucket a report sums multiple stock items' quantities under: weight/volume units are
    fungible across every item (all stored as g, all as ml), so they share one family bucket; any
    other unit (piece, box, dozen, ...) has no sibling to convert into (see UNIT_FAMILY above), so
    it stays its own one-member bucket, keyed by itself."""
    family = unit_family(unit)
    return family if family in (UnitFamily.WEIGHT, UnitFamily.VOLUME) else unit


def report_group_base_unit(group_key: str) -> str:
    """The representative unit a `report_group_key` bucket should display through — the family's
    base unit for weight/volume, or the bucket's own (one-member) unit otherwise."""
    return BASE_UNIT_FOR_FAMILY.get(group_key, group_key)
