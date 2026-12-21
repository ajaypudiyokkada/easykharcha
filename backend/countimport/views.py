"""Import stock count, part 1 (Step 79, SC-3): upload one count sheet (a photo, or an .xlsx / .csv),
read it, hand back a draft. Nothing here creates a count or touches the owner's stock items. Needs the
`counts.import` permission (Owner and Manager)."""

import hashlib

from django.conf import settings
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import APIException
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ai import limits
from audit.log import log_action
from businesses.models import Business
from businesses.permissions import require_permission
from businesses.plans import consume_ai_photos
from counts.serializers import StockCountSerializer
from invoices.images import ImageTooLarge, InvalidImage, absolute_path, delete_file, store_image
from invoices.models import StoredImage, StoredImageKind

from .confirm import confirm_import
from .evaluate import evaluate_import
from .jobs import process_stock_count_import
from .matching import match_draft_lines
from .models import CountImportSource, CountImportStatus, StockCountImport
from .sheets import (
    MAX_SHEET_FILE_BYTES,
    CountImportError,
    apply_mapping,
    build_template,
    first_draft,
    read_file,
    too_big,
    wrong_file_type,
)

MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_PHOTOS = 8  # pictures of one sheet in one import
_PHOTO_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
_SHEET_EXTENSIONS = (".xlsx", ".csv")
PERMISSION = "counts.import"


class PhotoNotAvailable(APIException):
    status_code = 404
    default_detail = "There is no photo for this import."
    default_code = "NO_PHOTO"


class PhotoRemoved(APIException):
    status_code = 404
    default_detail = "This sheet photo was removed."
    default_code = "PHOTO_REMOVED"


class TooManyPhotos(APIException):
    status_code = 400
    default_detail = f"Add up to {MAX_PHOTOS} photos of a sheet at a time."
    default_code = "TOO_MANY_PHOTOS"


def too_many_photos() -> APIException:
    return TooManyPhotos()


def _is_photo(upload) -> bool:
    name = (upload.name or "").lower()
    return name.endswith(_PHOTO_EXTENSIONS) or (upload.content_type or "").startswith("image/")


def _payload(imp: StockCountImport, user) -> dict:
    image = imp.image
    pages = _page_stored_images(imp)
    data = {
        "id": imp.id,
        "source": imp.source,
        "status": imp.status,
        "error_code": imp.error_code,
        "error_reason": imp.error_reason,
        "created_at": imp.created_at.isoformat(),
        "started_at": imp.started_at.isoformat() if imp.started_at else None,
        "heartbeat": imp.heartbeat.isoformat() if imp.heartbeat else None,
        "finished_at": imp.finished_at.isoformat() if imp.finished_at else None,
        "photo_available": image is not None and image.removed_at is None,
        "photo_removed": image is not None and image.removed_at is not None,
        "photo_count": len(pages),
        "confirmed_count_id": imp.confirmed_count_id,
    }
    if imp.draft is not None and imp.status in (
        CountImportStatus.NEEDS_MAPPING,
        CountImportStatus.READY,
    ):
        # Keys starting with "_" hold the parsed rows kept for re-mapping: never sent to the app.
        data["draft"] = {k: v for k, v in imp.draft.items() if not k.startswith("_")}
    if imp.status == CountImportStatus.READY and imp.draft:
        # Per-line states, the summary and the sheet checks are worked out now (stateless), against
        # the stock items and counts that exist now: the same function the confirm step will use.
        result = evaluate_import(imp, imp.business, user)
        data["draft"].update(
            lines=result["lines"],
            summary=result["summary"],
            checks=result["checks"],
            count_date=result["count_date"],
            count_type=result["count_type"],
        )
    return data


def _get_import(business, import_id) -> StockCountImport:
    return get_object_or_404(
        StockCountImport.objects.select_related("image"), id=import_id, business=business
    )


def _page_stored_images(imp: StockCountImport) -> list:
    """The stored photos of this import in page order (page 1 is `image`)."""
    ids = [i for i in [imp.image_id, *(imp.extra_image_ids or [])] if i]
    if not ids:
        return []
    by_id = {img.id: img for img in StoredImage.objects.filter(id__in=ids, business=imp.business)}
    return [by_id[i] for i in ids if i in by_id]


class StockCountImportCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, PERMISSION)

        uploads = request.FILES.getlist("file")
        if not uploads:
            raise wrong_file_type()
        first = uploads[0]
        name = (first.name or "").lower()
        if name.endswith(_SHEET_EXTENSIONS):
            if len(uploads) > 1:  # an Excel/CSV file is one file; photos are the many-page case
                raise wrong_file_type()
            return self._sheet(request, business, first)
        if all(_is_photo(upload) for upload in uploads):
            if len(uploads) > MAX_PHOTOS:
                raise too_many_photos()
            return self._photo(request, business, uploads)
        raise wrong_file_type()

    def _sheet(self, request, business, upload):
        """Excel / CSV: parsed right here, no AI, no cap. The file is read from memory and dropped:
        it is never written to disk; only the parsed rows go into the draft."""
        if upload.size > MAX_SHEET_FILE_BYTES:
            raise too_big()
        data = upload.read()
        kind, sheets = read_file(data, upload.name)
        now = timezone.now()
        imp = StockCountImport.objects.create(
            business=business,
            created_by=request.user,
            source=CountImportSource.EXCEL,
            status=CountImportStatus.NEEDS_MAPPING,
            file_sha256=hashlib.sha256(data).hexdigest(),
            draft=first_draft(kind, sheets),
            finished_at=now,
            heartbeat=now,
        )
        log_action(
            user=request.user,
            action="stock_count_import.create",
            business=business,
            import_id=imp.id,
            source="excel",
            file_type=kind,
        )
        return Response(_payload(imp, request.user), status=201)

    def _photo(self, request, business, uploads):
        if any(upload.size > MAX_PHOTO_BYTES for upload in uploads):
            raise too_big()
        # Its own daily bucket: over it, the import is created already failed (nothing stored/read).
        if not limits.check_daily_stock_count_limit(business.id):
            imp = StockCountImport.objects.create(
                business=business,
                created_by=request.user,
                source=CountImportSource.PHOTO,
                status=CountImportStatus.FAILED,
                error_code="DAILY_LIMIT",
                finished_at=timezone.now(),
            )
            return Response(_payload(imp, request.user), status=202)
        # Pricing step 1: every picture read is one photo against the plan's monthly allowance.
        consume_ai_photos(business, len(uploads))
        stored_images = []
        try:
            for upload in uploads:
                stored_images.append(
                    store_image(
                        business=business,
                        user=request.user,
                        kind=StoredImageKind.STOCK_COUNT_SHEET,
                        upload=upload,
                    )
                )
        except ImageTooLarge:
            raise too_big() from None
        except InvalidImage:
            raise wrong_file_type() from None
        fixture = ""
        if settings.AI_FAKE:
            fixture = str(request.data.get("fixture", "")).strip()[:120]
        # One page: the photo's own hash (so the same photo is recognised later). Several pages: a hash
        # of all the page hashes in order.
        sha = (
            stored_images[0].sha256
            if len(stored_images) == 1
            else hashlib.sha256("".join(i.sha256 for i in stored_images).encode()).hexdigest()
        )
        imp = StockCountImport.objects.create(
            business=business,
            created_by=request.user,
            source=CountImportSource.PHOTO,
            image=stored_images[0],
            extra_image_ids=[i.id for i in stored_images[1:]],
            file_sha256=sha,
            fixture=fixture,
        )
        log_action(
            user=request.user,
            action="stock_count_import.create",
            business=business,
            import_id=imp.id,
            source="photo",
            pages=len(stored_images),
        )
        if settings.AI_FAKE:
            process_stock_count_import(imp.id)
            imp = _get_import(business, imp.id)
        return Response(_payload(imp, request.user), status=202)


class StockCountImportDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id, import_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, PERMISSION)
        return Response(_payload(_get_import(business, import_id), request.user))

    def delete(self, request, business_id, import_id):
        """Abandons an import: its draft is dropped and its photo deleted. Repeating it is fine."""
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, PERMISSION)
        imp = _get_import(business, import_id)
        if imp.status != CountImportStatus.ABANDONED:
            now = timezone.now()
            for stored in _page_stored_images(imp):
                if stored.removed_at is None:
                    delete_file(stored)
                    stored.removed_at = now
                    stored.save(update_fields=["removed_at"])
            imp.status = CountImportStatus.ABANDONED
            imp.abandoned_at = now
            imp.draft = None
            imp.save(update_fields=["status", "abandoned_at", "draft"])
            log_action(
                user=request.user,
                action="stock_count_import.abandon",
                business=business,
                import_id=imp.id,
            )
        return Response(status=204)


class StockCountImportMappingView(APIView):
    """POST {sheet, header_row, columns: {name, quantity, unit?, category?}}: applies the column
    mapping to the rows already parsed from the Excel/CSV file (no re-upload) and returns the ready
    draft. A column is a 0-based index, a letter ("B") or its heading text."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, import_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, PERMISSION)
        imp = _get_import(business, import_id)
        if imp.source != CountImportSource.EXCEL or imp.status not in (
            CountImportStatus.NEEDS_MAPPING,
            CountImportStatus.READY,
        ):
            raise CountImportError(
                "WRONG_STATE", "This import has no columns to choose.", status_code=409
            )
        imp.draft = apply_mapping(imp.draft, request.data)
        # An Excel/CSV draft is matched to the owner's stock items once its columns are known.
        match_draft_lines(business, imp.draft["lines"])
        imp.status = CountImportStatus.READY
        imp.finished_at = timezone.now()
        imp.save(update_fields=["draft", "status", "finished_at"])
        return Response(_payload(imp, request.user))


class StockCountImportEvaluateView(APIView):
    """POST {count_date?, count_type?, lines: [{line_id, decision, stock_item_id?, new_item?, quantity?,
    unit?, pack_size_base_qty?}]}: the recomputed line states, summary and sheet checks after the
    owner's picks and edits. Saves nothing. A new_item decision needs the Owner."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, import_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, PERMISSION)
        imp = _get_import(business, import_id)
        if imp.status != CountImportStatus.READY or not imp.draft:
            raise CountImportError(
                "WRONG_STATE", "This import is not ready to check yet.", status_code=409
            )
        result = evaluate_import(
            imp,
            business,
            request.user,
            count_date=request.data.get("count_date"),
            count_type=request.data.get("count_type"),
            decisions=request.data.get("lines"),
            unit_words=request.data.get("unit_words"),
        )
        return Response(result)


class StockCountImportConfirmView(APIView):
    """POST {idempotency_key, count_date, count_type, add_anyway?, lines: [{line_id, decision: item |
    new_item | skip, stock_item_id?, new_item?, quantity, unit, pack_size_base_qty?, update_pack_size?,
    confirm_unusual?, remember?}], listed_twice: [{stock_item_id, mode}]}: saves the sheet as a count.
    201 with the count; 200 when the same key is sent again (the original count, nothing new saved)."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, import_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, PERMISSION)
        result = confirm_import(business, request.user, import_id, request.data)
        data = {
            **StockCountSerializer(result.count).data,
            "import_id": import_id,
            "new_items_created": result.new_items,
            "items_counted": result.lines_counted,
            "sheet_lines_skipped": result.sheet_lines_skipped,
        }
        return Response(data, status=201 if result.created else 200)


class StockCountImportPhotoView(APIView):
    """Streams the stored sheet photo to Owner/Manager of this business, through Django only (never
    /media), uncached."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id, import_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, PERMISSION)
        imp = _get_import(business, import_id)
        pages = _page_stored_images(imp)
        try:
            page = int(request.query_params.get("page", 1))
        except (TypeError, ValueError):
            page = 1
        image = pages[page - 1] if 1 <= page <= len(pages) else imp.image
        if image is None:
            raise (
                PhotoRemoved() if imp.status == CountImportStatus.ABANDONED else PhotoNotAvailable()
            )
        if image.removed_at is not None:
            raise PhotoRemoved()
        try:
            handle = absolute_path(image).open("rb")
        except (FileNotFoundError, ValueError, OSError):
            raise PhotoRemoved() from None
        response = FileResponse(handle, content_type="image/jpeg")
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class StockCountTemplateView(APIView):
    """GET: an .xlsx built on request (never stored) with this business's own active items listed."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, PERMISSION)
        response = HttpResponse(
            build_template(business),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = 'attachment; filename="EasyKharcha-stock-count.xlsx"'
        response["Cache-Control"] = "private, no-store"
        return response
