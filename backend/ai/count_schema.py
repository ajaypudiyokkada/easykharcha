"""What one photographed stock-count sheet is allowed to look like after the model has read it
(Step 79, SC-3). The model copies what is written and does NO maths: quantities stay as the text the
person wrote ("1 kg 200 g", "2½"); the server parses them (countimport/quantity.py). Unknown keys are
dropped, so anything extra the model returns never reaches the stored draft."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .invoice_schema import _clamp, _clean_text, _iso_or_none, parse_bill_date

MAX_LINES = 300


class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Readability(_Base):
    ok: bool = True
    reason: Literal["", "blurred", "cropped", "not_a_sheet", "nothing_found"] = ""

    @field_validator("reason", mode="before")
    @classmethod
    def _reason(cls, value):
        return value if value in ("blurred", "cropped", "not_a_sheet", "nothing_found") else ""


class SheetLine(_Base):
    name_as_written: str = ""
    name_english: str | None = None
    quantity_text: str = ""
    unit_as_written: str = ""
    section: str | None = None
    crossed_out: bool = False
    confidence: dict[str, float] = Field(default_factory=dict)

    @field_validator("name_as_written", mode="before")
    @classmethod
    def _name(cls, value):
        return _clean_text(value, 120)

    @field_validator("name_english", "section", mode="before")
    @classmethod
    def _optional_text(cls, value):
        return _clean_text(value, 120) or None

    @field_validator("quantity_text", mode="before")
    @classmethod
    def _quantity_text(cls, value):
        return _clean_text(value, 60)

    @field_validator("unit_as_written", mode="before")
    @classmethod
    def _unit(cls, value):
        return _clean_text(value, 30)

    @field_validator("crossed_out", mode="before")
    @classmethod
    def _crossed(cls, value):
        return value is True

    @field_validator("confidence", mode="before")
    @classmethod
    def _confidence(cls, value):
        if not isinstance(value, dict):
            return {}
        return {
            key: _clamp(score)
            for key, score in value.items()
            if key in ("name", "quantity", "unit")
        }


class SheetReading(_Base):
    readability: Readability = Field(default_factory=Readability)
    sheet_date_printed: str | None = None
    sheet_date: str | None = None
    lines: list[SheetLine] = Field(default_factory=list)

    def sanitized(self) -> dict:
        printed = _clean_text(self.sheet_date_printed, 40) or None
        parsed = _iso_or_none(self.sheet_date) or parse_bill_date(printed)
        lines = [
            {
                "name_as_written": line.name_as_written,
                "name_english": line.name_english,
                "quantity_text": line.quantity_text,
                "unit_as_written": line.unit_as_written,
                "section": line.section,
                "crossed_out": line.crossed_out,
                "confidence": line.confidence,
            }
            for line in self.lines[:MAX_LINES]
            if line.name_as_written
        ]
        return {
            "readability": {"ok": self.readability.ok, "reason": self.readability.reason},
            "sheet_date_printed": printed,
            "sheet_date": parsed.isoformat() if parsed else None,
            "lines": lines,
        }


_WORD = re.compile(r"[^\w\s]", flags=re.UNICODE)
# Names that are a total / heading / page label, never a stock item. Compared on the normalised name.
_NOT_ITEM_NAMES = {
    "total", "grand total", "sub total", "subtotal", "sheet", "page", "kitchen", "store", "date",
    "name", "item", "items", "item name", "sl no", "s no", "sr no", "no", "qty", "quantity",
    "unit", "stock", "stock count", "opening stock", "closing stock", "signature", "checked by",
}  # fmt: skip
_NOT_ITEM_PATTERNS = (
    re.compile(r"^(sheet|page|pg)\s*\d*$"),
    re.compile(r"^(grand\s+|sub\s*)?total\b"),
    re.compile(r"^(date|dt)\b"),
    re.compile(r"^(checked|counted|verified|signed)\s+by\b"),
)


def looks_like_non_item(name: str) -> bool:
    """The server guard: a line named like a total, page label or heading is not a stock item."""
    norm = re.sub(r"\s+", " ", _WORD.sub(" ", name.lower())).strip()
    if not norm:
        return True
    return norm in _NOT_ITEM_NAMES or any(p.match(norm) for p in _NOT_ITEM_PATTERNS)
