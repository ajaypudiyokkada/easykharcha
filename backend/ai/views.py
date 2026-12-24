import logging
from uuid import uuid4

import pypdf
from django.conf import settings
from django.db import IntegrityError
from django.http import Http404
from django.shortcuts import get_object_or_404
from PIL import Image
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from businesses.models import Business
from businesses.permissions import require_permission
from businesses.plans import consume_ai_photos, refund_ai_photos
from stock.consumables import guess_consumable

from . import files as ai_files
from . import limits, prompts, speech
from .base_discovery import expand_dish_options
from .bought_hint import suggested_kind
from .ek_apply import apply_ek_setup
from .exceptions import (
    AiDailyLimitReached,
    AiProviderUnavailable,
    AiUnavailable,
    EkApplyInvalid,
    EkSetupNotDone,
    InvalidMenuFile,
)
from .jobs import process_ek_setup_run, process_menu_scan
from .matching import (
    existing_dish_names,
    match_stock_item,
    normalise,
    stock_items_by_normalised_name,
    unit_family,
)
from .models import (
    AiRecipeCache,
    AiUsageKind,
    EkSetupRun,
    EkSetupRunStatus,
    MenuScan,
    MenuScanStatus,
)
from .provider import parse_recipe_speech, suggest_recipes
from .provider.errors import AiProviderCallError, AiSchemaError
from .serializers import RecipeSuggestionRequestSerializer

MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 10
MAX_IMAGES_PER_SCAN = 6
_IMAGE_FORMAT_TO_MEDIA_TYPE = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
# AI_FAKE-only, like provider/fake.py's other FORCE_ markers — but handled here, not in fake.py,
# since it skips the inline process_menu_scan call entirely rather than changing what it returns.
# Leaves the scan QUEUED forever, for exercising the Analyzing screen's "taking longer than usual"
# UI (Step C2c). Only reliable via a PDF upload (docs/images/menu_scan_force_never_finish.pdf, made
# like scripts/smoke.py's make_pdf) — an image upload is always resized/re-encoded client-side
# (mobile/src/forms/menuFileValidation.ts) before it reaches here, which strips any marker bytes.
_FORCE_NEVER_FINISH = b"FORCE_NEVER_FINISH"


def _contains_marker(files_meta: list[dict], marker: bytes) -> bool:
    return any(marker in meta["data"] for meta in files_meta)


def _validate_image(upload) -> dict:
    if upload.size > MAX_IMAGE_BYTES:
        raise InvalidMenuFile()
    # Decoded with Pillow, never trusted from the filename or browser-supplied Content-Type — same
    # approach as businesses/views.py's logo upload.
    try:
        image = Image.open(upload)
        image.verify()
        upload.seek(0)
        image = Image.open(upload)
        if image.format not in _IMAGE_FORMAT_TO_MEDIA_TYPE:
            raise InvalidMenuFile()
        image.load()
        upload.seek(0)
    except InvalidMenuFile:
        raise
    except Exception as exc:
        raise InvalidMenuFile() from exc
    return {"media_type": _IMAGE_FORMAT_TO_MEDIA_TYPE[image.format], "data": upload.read()}


def _validate_pdf(upload) -> tuple[list[dict], int]:
    if upload.size > MAX_PDF_BYTES:
        raise InvalidMenuFile()
    header = upload.read(5)
    upload.seek(0)
    if header != b"%PDF-":
        raise InvalidMenuFile()
    try:
        page_count = len(pypdf.PdfReader(upload).pages)
    except Exception as exc:
        raise InvalidMenuFile() from exc
    if not (1 <= page_count <= MAX_PDF_PAGES):
        raise InvalidMenuFile()
    upload.seek(0)
    return [{"media_type": "application/pdf", "data": upload.read()}], page_count


logger = logging.getLogger(__name__)


class MenuScanCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")

        if limits.monthly_cost_cap_exceeded():
            raise AiUnavailable()

        images = request.FILES.getlist("images")
        pdf = request.FILES.get("pdf")
        if bool(images) == bool(pdf):
            raise InvalidMenuFile()

        if pdf:
            files_meta, page_count = _validate_pdf(pdf)
        else:
            if not (1 <= len(images) <= MAX_IMAGES_PER_SCAN):
                raise InvalidMenuFile()
            files_meta = [_validate_image(image) for image in images]
            page_count = len(images)

        if not limits.check_daily_scan_limit(business.id):
            raise AiDailyLimitReached()
        if not limits.check_daily_pages_limit(business.id, page_count):
            raise AiDailyLimitReached()
        # Pricing step 1: every page read is one photo against the plan's monthly allowance.
        consume_ai_photos(business, page_count)

        scan = MenuScan.objects.create(
            business=business,
            created_by=request.user,
            page_count=page_count,
            temp_dir=uuid4().hex,
        )
        ai_files.save_temp_files(scan.temp_dir, files_meta)

        if settings.AI_FAKE and not _contains_marker(files_meta, _FORCE_NEVER_FINISH):
            process_menu_scan(scan.id)
            scan.refresh_from_db()

        return Response({"id": scan.id, "status": scan.status}, status=202)


class MenuScanDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id, scan_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")
        scan = get_object_or_404(MenuScan, id=scan_id, business=business)

        data = {"id": scan.id, "status": scan.status, "ai_recipes": scan.ai_recipes}
        if scan.status == MenuScanStatus.DONE:
            data["is_menu"] = scan.result["is_menu"]
            data["sections"] = _review_sections(business, scan.result["sections"])
            if scan.result.get("incomplete"):
                data["incomplete"] = True
                data["message"] = (
                    "We may have missed some items. Please check the list or add another photo."
                )
        elif scan.status == MenuScanStatus.FAILED:
            data["error_code"] = scan.error_code
        return Response(data)

    def patch(self, request, business_id, scan_id):
        """The owner's "Let EK suggest recipes (AI)" choice from the review screen, kept on the scan."""
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")
        scan = get_object_or_404(MenuScan, id=scan_id, business=business)
        value = request.data.get("ai_recipes")
        if not isinstance(value, bool):
            raise ValidationError({"ai_recipes": "Send true or false."})
        scan.ai_recipes = value
        scan.save(update_fields=["ai_recipes"])
        return Response({"id": scan.id, "ai_recipes": scan.ai_recipes})


def _review_sections(business, sections: list[dict]) -> list[dict]:
    """The scan's sections as the review screen shows them: a dish that came with options (Chicken
    Wing: 4 / 6 / 12 pieces) becomes one row per option, named "<dish> <option>" (or "<option> <dish>"
    for a suffix heading) with that option's own price, so each can be priced and saved as its own
    dish. `existing` and the Bought suggestion are worked out per row from its final name."""
    existing = existing_dish_names(business)
    shaped = []
    for section in sections:
        rows = []
        for dish in expand_dish_options(section["dishes"]):
            row = dict(dish)
            if row.get("expanded_from"):
                row["variants"] = []
                row["variant_prices"] = None
            row["existing"] = normalise(row["name"]) in existing
            row["suggested_kind"] = suggested_kind(row["name"])
            rows.append(row)
        shaped.append({**section, "dishes": rows})
    return shaped


def _ek_setup_payload(run: EkSetupRun) -> dict:
    data = {"id": run.id, "status": run.status}
    if run.status in (EkSetupRunStatus.QUEUED, EkSetupRunStatus.RUNNING):
        data["stage"] = run.stage
    if run.status == EkSetupRunStatus.DONE:
        data.update(run.result)
    elif run.status == EkSetupRunStatus.FAILED:
        data["error_code"] = run.error
    return data


class EkSetupForDishesView(APIView):
    """ "Suggest recipes with AI" from What you sell, later: starts the same EK setup for only the
    dishes the owner picked (the ones with "Recipe needed"). It makes a scan row of its own to hang
    the run on (no photo, nothing to read), then the app opens the usual EK screens for it. The run
    itself is started, gated and limited by EkSetupView like any other."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")
        ids = request.data.get("dish_ids")
        if not isinstance(ids, list) or not ids or not all(isinstance(i, int) for i in ids):
            raise ValidationError({"dish_ids": "Choose at least one dish."})
        dishes = list(
            business.sell_items.filter(id__in=ids, active=True)
            .exclude(item_kind="bought")
            .values_list("id", flat=True)
        )
        if not dishes:
            raise ValidationError({"dish_ids": "Choose at least one dish that is made here."})
        scan = MenuScan.objects.create(
            business=business,
            created_by=request.user,
            status=MenuScanStatus.DONE,
            temp_dir="",
            ai_recipes=True,
            result={"is_menu": True, "sections": [], "ek_dish_ids": sorted(dishes)},
        )
        return Response({"scan_id": scan.id, "dishes": len(dishes)}, status=201)


class EkSetupView(APIView):
    """Step EK-4a: POST starts (or returns the existing) EK setup run for a menu scan, GET polls
    it — one URL, same Owner-only/cross-business gate as the menu scan itself."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, scan_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")
        scan = get_object_or_404(MenuScan, id=scan_id, business=business)

        existing = EkSetupRun.objects.filter(menu_scan=scan).first()
        if existing:
            return Response(_ek_setup_payload(existing), status=200)

        if limits.monthly_cost_cap_exceeded():
            raise AiUnavailable()
        # Shares the same daily bucket as menu scans (AI_DAILY_SCANS_PER_BUSINESS) — EK setup is
        # another heavy multi-call AI operation on this business, not a separate allowance.
        if not limits.check_daily_scan_limit(business.id):
            raise AiDailyLimitReached()

        run = EkSetupRun.objects.create(business=business, menu_scan=scan)
        if settings.AI_FAKE:
            process_ek_setup_run(run.id)
            run.refresh_from_db()

        return Response(_ek_setup_payload(run), status=202)

    def get(self, request, business_id, scan_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")
        scan = get_object_or_404(MenuScan, id=scan_id, business=business)
        run = get_object_or_404(EkSetupRun, menu_scan=scan)
        return Response(_ek_setup_payload(run))


class EkSetupApplyView(APIView):
    """Step EK-4b: POST applies the owner's confirmed choices from the EK setup screens — real
    StockItem/Base/SellItem writes, one transaction (see ek_apply.apply_ek_setup). Owner-only, same
    gate as the run itself; the run must already be DONE."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, scan_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")
        scan = get_object_or_404(MenuScan, id=scan_id, business=business)
        run = get_object_or_404(EkSetupRun, menu_scan=scan)

        if run.status != EkSetupRunStatus.DONE:
            raise EkSetupNotDone()

        try:
            result = apply_ek_setup(run, request.data, request.user)
        except IntegrityError:
            # Never show the raw database error: log it, answer in plain words. The whole call has
            # already rolled back (transaction.atomic in apply_ek_setup), so Try again is safe.
            logger.exception("ek_setup.apply failed for run %s", run.id)
            raise EkApplyInvalid(
                "We couldn't save everything because a name clashed with an item you already "
                "have. Nothing was changed. Please try again."
            ) from None
        return Response(result, status=200)


class RecipeFromSpeechView(APIView):
    """R6 "Say it": the owner says (or types) a recipe; EK answers with the dish and the lines it
    understood, matched to this business's own dishes and stock items. Nothing is saved or created:
    the app shows "EK understood" and the owner confirms. One reading counts as one AI use, the same
    counter as photo readings; at the limit the usual plan message comes back."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")
        text = str(request.data.get("text") or "").strip()
        if not text or len(text) > 1000:
            raise ValidationError({"text": "Say or type the recipe (up to 1000 characters)."})
        sell_item_id = request.data.get("sell_item_id")
        if sell_item_id is not None:
            if (
                not isinstance(sell_item_id, int)
                or not business.sell_items.filter(id=sell_item_id).exists()
            ):
                raise ValidationError({"sell_item_id": "Choose a dish from this business."})

        if limits.monthly_cost_cap_exceeded():
            raise AiUnavailable()
        consume_ai_photos(business)  # PlanLimitReached with the plan's own wording at the limit
        dish_names = list(
            business.sell_items.filter(active=True)
            .exclude(item_kind="bought")
            .values_list("name", flat=True)
        )
        stock_names = list(business.stock_items.filter(active=True).values_list("name", flat=True))
        try:
            result = parse_recipe_speech(text, dish_names, stock_names)
        except (AiProviderCallError, AiSchemaError) as exc:
            refund_ai_photos(business)
            raise AiProviderUnavailable() from exc
        limits.record_usage(
            business=business,
            kind=AiUsageKind.RECIPE_SPEECH,
            model=result.model,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        )
        return Response(speech.understand(business, result.data, sell_item_id))


class RecipeSuggestionView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sellitems.manage")

        serializer = RecipeSuggestionRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        dish_names = self._requested_dish_names(business, serializer.validated_data)

        if limits.monthly_cost_cap_exceeded():
            raise AiUnavailable()
        if not limits.check_daily_recipe_limit(business.id, len(dish_names)):
            raise AiDailyLimitReached()

        stock_by_norm = stock_items_by_normalised_name(business, include_inactive=False)
        suggestions_by_norm = self._cached_suggestions(business, dish_names)

        to_call = [name for name in dish_names if normalise(name) not in suggestions_by_norm]
        if to_call:
            stock_items = [(name, unit_family(unit)) for _id, name, unit in stock_by_norm.values()]
            try:
                result = suggest_recipes(to_call, business.business_type, stock_items)
            except (AiProviderCallError, AiSchemaError) as exc:
                raise AiProviderUnavailable() from exc

            limits.record_usage(
                business=business,
                kind=AiUsageKind.RECIPE_SUGGESTION,
                model=result.model,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
            )
            for dish in result.data["dishes"]:
                key = normalise(dish["dish_name"])
                suggestions_by_norm[key] = dish
                AiRecipeCache.objects.update_or_create(
                    dish_name_normalised=key,
                    business_type=business.business_type,
                    prompt_version=prompts.RECIPE_PROMPT_VERSION,
                    defaults={"result": dish},
                )

        return Response(
            {"dishes": self._build_response(dish_names, suggestions_by_norm, stock_by_norm)}
        )

    def _requested_dish_names(self, business, validated_data) -> list[str]:
        dish_ids = validated_data.get("dish_ids")
        if dish_ids:
            items = list(business.sell_items.filter(id__in=dish_ids).values_list("id", "name"))
            if len(items) != len(set(dish_ids)):
                raise Http404()
            return [name for _id, name in items]
        return [row["name"] for row in validated_data["dishes"]]

    def _cached_suggestions(self, business, dish_names: list[str]) -> dict:
        keys = {normalise(name) for name in dish_names}
        rows = AiRecipeCache.objects.filter(
            dish_name_normalised__in=keys,
            business_type=business.business_type,
            prompt_version=prompts.RECIPE_PROMPT_VERSION,
        )
        return {row.dish_name_normalised: row.result for row in rows}

    def _ingredient_rows(self, ingredients: list[dict], stock_by_norm) -> list[dict]:
        rows = []
        for ingredient in ingredients:
            match = match_stock_item(stock_by_norm, ingredient.get("matched_stock_name"))
            rows.append(
                {
                    "name": ingredient["name"],
                    "amount": ingredient["amount"],
                    "unit": ingredient["unit"],
                    "role": ingredient["role"],
                    "confidence": ingredient["confidence"],
                    "matched_stock_item_id": match[0] if match else None,
                    "suggested_group": "",
                    "suggested_unit": ingredient["unit"] if not match else "",
                }
            )
        return rows

    def _build_response(self, dish_names, suggestions_by_norm, stock_by_norm) -> list[dict]:
        response = []
        for name in dish_names:
            suggestion = suggestions_by_norm.get(
                normalise(name), {"portion_label": "", "ingredients": [], "minor_ingredients": []}
            )
            # Main items only: no salt, spices, oil, sauces or water; at most three as the recipe, the
            # next two offered as optional extras.
            rows = self._ingredient_rows(
                [
                    *suggestion.get("ingredients", []),
                    *suggestion.get("minor_ingredients", []),
                ],
                stock_by_norm,
            )
            rows = [row for row in rows if not guess_consumable(row["name"])]
            rows.sort(key=lambda row: row["role"] != "main")  # stable: main items first
            response.append(
                {
                    "dish_name": name,
                    "portion_label": suggestion.get("portion_label", ""),
                    "ingredients": rows[:3],
                    "minor_ingredients": [],
                    "extras": rows[3:5],
                }
            )
        return response
