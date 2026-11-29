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

from .matching import match_draft_lines
from .models import CountImportStatus, StockCountImport
from .sheets import draft_counts, lines_from_reading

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


def _run(imp: StockCountImport) -> None:
    if monthly_cost_cap_exceeded():
        _fail(imp, "AI_UNAVAILABLE")
        return
    try:
        data = absolute_path(imp.image).read_bytes() if imp.image_id else None
    except (FileNotFoundError, ValueError, OSError):
        data = None
    if data is None:
        _fail(imp, "FILE_MISSING")
        return

    try:
        result = extract_count_sheet([{"media_type": "image/jpeg", "data": data}], imp.fixture)
    except AiProviderCallError:
        _fail(imp, "AI_PROVIDER_ERROR")
        return
    except AiSchemaError:
        _fail(imp, "AI_SCHEMA_INVALID")
        return

    record_usage(
        business=imp.business,
        kind=AiUsageKind.STOCK_COUNT_READ,
        model=result.model,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
    )

    reading = result.data
    readability = reading["readability"]
    if not readability["ok"]:
        _fail(imp, "NOT_READABLE", reason=readability["reason"], model=result.model)
        return
    lines, dropped = lines_from_reading(reading["lines"])
    if not lines:
        _fail(imp, "NOT_READABLE", reason="nothing_found", model=result.model)
        return
    # Matching is a suggestion; a failed AI call inside it never fails the import.
    match_draft_lines(imp.business, lines)
    draft = {
        "source": "photo",
        "lines": lines,
        "sheet_date": reading["sheet_date"],
        "sheet_date_printed": reading["sheet_date_printed"],
        "counts": draft_counts(lines, dropped),
    }
    _finish(imp, CountImportStatus.READY, draft=draft, model=result.model)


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
