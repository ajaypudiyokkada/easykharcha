"""Reads one photographed stock-count sheet (Step 79, SC-3). Run inline by the upload view under
AI_FAKE (so dev and the smoke suite need no worker) and by the run_ai_jobs poll loop otherwise. It only
ever writes a DRAFT onto the StockCountImport: no count is created and nothing is matched to the
owner's items. The model never does any maths: the server parses the quantity text."""

import logging

from django.utils import timezone

from ai.limits import monthly_cost_cap_exceeded, record_usage
from ai.models import AiUsageKind
from ai.provider import extract_count_sheet
from ai.provider.errors import AiProviderCallError, AiSchemaError
from invoices.images import absolute_path
from invoices.models import StoredImage

from .matching import match_draft_lines
from .models import CountImportStatus, StockCountImport
from .sheets import draft_counts, lines_from_reading, merge_page_readings

logger = logging.getLogger(__name__)


def process_stock_count_import(import_id: int) -> None:
    imp = StockCountImport.objects.select_related("business", "image").get(id=import_id)
    if imp.status not in (CountImportStatus.QUEUED, CountImportStatus.READING):
        return
    now = timezone.now()
    StockCountImport.objects.filter(id=imp.id).update(
        status=CountImportStatus.READING, started_at=now, heartbeat=now
    )
    imp.status = CountImportStatus.READING
    _run(imp)


def _page_images(imp: StockCountImport) -> list:
    """The stored photos of this sheet in page order: `image` is page 1, then the extra pages."""
    ids = [i for i in [imp.image_id, *(imp.extra_image_ids or [])] if i]
    by_id = {img.id: img for img in StoredImage.objects.filter(id__in=ids, business=imp.business)}
    return [by_id[i] for i in ids if i in by_id]


def _page_bytes(stored) -> bytes | None:
    try:
        return absolute_path(stored).read_bytes()
    except (FileNotFoundError, ValueError, OSError):
        return None


def _run(imp: StockCountImport) -> None:
    if monthly_cost_cap_exceeded():
        _fail(imp, "AI_UNAVAILABLE")
        return
    pages = _page_images(imp)
    datas = [_page_bytes(stored) for stored in pages]
    if not pages or any(data is None for data in datas):
        _fail(imp, "FILE_MISSING")
        return

    # One read per photo, in page order (the fake provider takes one canned reading per page, from a
    # comma separated fixture name). Pages are merged below.
    fixtures = [f.strip() for f in (imp.fixture or "").split(",")]
    readings: list[dict] = []
    unreadable: list[int] = []
    first_reason = ""
    model = ""
    for index, data in enumerate(datas):
        fixture = fixtures[index] if index < len(fixtures) else (fixtures[-1] if fixtures else "")
        try:
            result = extract_count_sheet([{"media_type": "image/jpeg", "data": data}], fixture)
        except AiProviderCallError:
            _fail(imp, "AI_PROVIDER_ERROR")
            return
        except AiSchemaError:
            _fail(imp, "AI_SCHEMA_INVALID")
            return
        model = result.model
        record_usage(
            business=imp.business,
            kind=AiUsageKind.STOCK_COUNT_READ,
            model=result.model,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        )
        reading = result.data
        if not reading["readability"]["ok"]:
            unreadable.append(index + 1)
            first_reason = first_reason or reading["readability"]["reason"]
            continue
        readings.append(reading)

    if not readings:
        _fail(imp, "NOT_READABLE", reason=first_reason, model=model)
        return
    merged = merge_page_readings(readings)
    lines, dropped = lines_from_reading(merged)
    if not lines:
        _fail(imp, "NOT_READABLE", reason="nothing_found", model=model)
        return
    # Matching is a suggestion; a failed AI call inside it never fails the import.
    match_draft_lines(imp.business, lines)
    counts = draft_counts(lines, dropped)
    counts["duplicates_dropped"] = sum(len(r["lines"]) for r in readings) - len(merged)
    draft = {
        "source": "photo",
        "lines": lines,
        # The first date written on any page.
        "sheet_date": next((r["sheet_date"] for r in readings if r["sheet_date"]), None),
        "sheet_date_printed": next(
            (r["sheet_date_printed"] for r in readings if r["sheet_date_printed"]), None
        ),
        "counts": counts,
        "pages": {"total": len(pages), "unreadable": unreadable},
    }
    _finish(imp, CountImportStatus.READY, draft=draft, model=model)


def _fail(imp: StockCountImport, code: str, *, reason: str = "", model: str = "") -> None:
    _finish(imp, CountImportStatus.FAILED, error_code=code, error_reason=reason, model=model)


def _finish(imp: StockCountImport, status: str, **fields) -> None:
    """Only moves a job that is still READING: an owner who abandoned it meanwhile keeps that."""
    now = timezone.now()
    StockCountImport.objects.filter(id=imp.id, status=CountImportStatus.READING).update(
        status=status,
        finished_at=now,
        heartbeat=now,
        draft=fields.get("draft"),
        error_code=fields.get("error_code", ""),
        error_reason=fields.get("error_reason", ""),
        model_used=fields.get("model", ""),
    )
