import json
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from PIL import Image
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.log import jsonable, log_action

from .access import owner_access_or_403
from .creation import create_business
from .exceptions import BusinessLimitReached, InvalidLogoFile, ItemsDecisionNeeded
from .gst import template_for
from .models import (
    ONBOARDING_STEPS,
    SKIPPABLE_ONBOARDING_STEPS,
    Access,
    Business,
    OnboardingProgress,
    OnboardingStepStatus,
)
from .permissions import require_permission
from .sector_change import remove_items_for_sector_change
from .serializers import (
    BusinessCreateSerializer,
    BusinessSerializer,
    BusinessUpdateSerializer,
    OnboardingStepSerializer,
    OnboardingUpdateSerializer,
)

LOGO_SIZE = 512
STARTER_PACKS_PATH = Path(__file__).resolve().parent / "starter_packs.json"


@lru_cache
def _load_starter_packs() -> dict:
    return json.loads(STARTER_PACKS_PATH.read_text(encoding="utf-8"))


class BusinessCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        count = Access.objects.filter(user=request.user).count()
        if count >= settings.MAX_BUSINESSES_PER_USER:
            raise BusinessLimitReached()

        serializer = BusinessCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        business = create_business(user=request.user, **serializer.validated_data)
        return Response(BusinessSerializer(business, context={"request": request}).data, status=201)


class BusinessUpdateView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "business.manage")

        serializer = BusinessUpdateSerializer(business, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        items_action = data.get("items_action")

        # Changing the sector while stock/sell items already exist needs an explicit keep-or-remove
        # choice first (see docs/STATUS.md Step 21d) — same 409-then-resubmit-with-a-flag shape as
        # counts' NeedsConfirmation. No items, or the type isn't actually changing: nothing to ask.
        type_changing = "business_type" in data and data["business_type"] != business.business_type
        if type_changing and items_action not in ("keep", "remove"):
            stock_names = list(business.stock_items.order_by("name").values_list("name", flat=True))
            sell_names = list(business.sell_items.order_by("name").values_list("name", flat=True))
            if stock_names or sell_names:
                raise ItemsDecisionNeeded(stock_names, sell_names)

        # Only real model fields — "dismiss_checklist" and "items_action" are write-only virtual
        # fields with no matching attribute on Business, so they're naturally excluded here.
        changed = [f for f in data if hasattr(business, f)]
        before = {f: jsonable(getattr(business, f)) for f in changed}
        items_summary = None
        with transaction.atomic():
            serializer.save()
            if type_changing and items_action == "remove":
                items_summary = remove_items_for_sector_change(business)
        after = {f: jsonable(getattr(business, f)) for f in changed}

        log_action(
            user=request.user,
            action="business.update",
            business=business,
            before=before,
            after=after,
        )
        if type_changing:
            log_action(
                user=request.user,
                action="business.sector_change",
                business=business,
                from_type=before.get("business_type"),
                to_type=after.get("business_type"),
                items_action=items_action or "keep",
                items_summary=items_summary,
            )

        response_data = BusinessSerializer(business, context={"request": request}).data
        if items_summary is not None:
            response_data["items_summary"] = items_summary
        return Response(response_data)


class BusinessLogoView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        owner_access_or_403(business, request.user)

        upload = request.FILES.get("logo")
        if not upload:
            raise ValidationError({"logo": "Choose a PNG or JPG file."})
        if upload.size > settings.MAX_LOGO_UPLOAD_BYTES:
            raise InvalidLogoFile()

        # The file type is checked by actually decoding it with Pillow — never by trusting the
        # filename extension or the browser-supplied Content-Type, either of which a bad actor (or
        # an honest mistake, like a renamed .svg) can get wrong. Caught broadly on purpose: anything
        # Pillow doesn't like about this upload (truncated, wrong format, a decompression-bomb sized
        # image, ...) should end in the same plain "that's not a usable file" response, not a 500.
        try:
            image = Image.open(upload)
            image.verify()
            upload.seek(0)
            image = Image.open(upload)
            if image.format not in ("PNG", "JPEG"):
                raise InvalidLogoFile()
            image.load()
        except InvalidLogoFile:
            raise
        except Exception as exc:
            raise InvalidLogoFile() from exc

        image = image.convert("RGBA" if image.format == "PNG" else "RGB")
        width, height = image.size
        side = min(width, height)
        left, top = (width - side) // 2, (height - side) // 2
        image = image.crop((left, top, left + side, top + side)).resize((LOGO_SIZE, LOGO_SIZE))

        buffer = BytesIO()
        image.save(buffer, format="PNG")
        business.logo.save(f"{business.id}.png", ContentFile(buffer.getvalue()), save=True)

        log_action(user=request.user, action="business.logo_upload", business=business)
        return Response(BusinessSerializer(business, context={"request": request}).data)


class OnboardingListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        owner_access_or_403(business, request.user)
        rows = business.onboarding_progress.all()
        return Response({"steps": OnboardingStepSerializer(rows, many=True).data})


class OnboardingStepView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, business_id, step):
        if step not in ONBOARDING_STEPS:
            raise Http404()
        business = get_object_or_404(Business, id=business_id)
        owner_access_or_403(business, request.user)

        serializer = OnboardingUpdateSerializer(data=request.data, context={"step": step})
        serializer.is_valid(raise_exception=True)
        progress, _ = OnboardingProgress.objects.update_or_create(
            business=business, step=step, defaults={"status": serializer.validated_data["status"]}
        )
        log_action(
            user=request.user,
            action="onboarding.step_update",
            business=business,
            step=step,
            status=progress.status,
        )
        return Response(OnboardingStepSerializer(progress).data)


class BusinessTypeListView(APIView):
    """Public (signup runs before login): the business types offered to new signups."""

    permission_classes = [AllowAny]
    authentication_classes: list = []

    def get(self, request):
        from .models import BusinessTypeOption

        rows = BusinessTypeOption.objects.filter(active=True)
        return Response([{"key": r.key, "label": r.label, "has_stay": r.has_stay} for r in rows])


class StarterPackView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_type):
        pack = _load_starter_packs().get(template_for(business_type))
        if pack is None:
            raise Http404()
        return Response(pack)


class OnboardingCompleteView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        owner_access_or_403(business, request.user)

        progress = {p.step: p.status for p in business.onboarding_progress.all()}
        steps_1_2_done = progress.get(1) == OnboardingStepStatus.DONE and progress.get(2) == (
            OnboardingStepStatus.DONE
        )
        steps_3_6_ok = all(
            progress.get(step) in (OnboardingStepStatus.DONE, OnboardingStepStatus.SKIPPED)
            for step in SKIPPABLE_ONBOARDING_STEPS
        )
        if steps_1_2_done and steps_3_6_ok and not business.onboarding_completed_at:
            business.onboarding_completed_at = timezone.now()
            business.save(update_fields=["onboarding_completed_at"])
            # Counts: the shelves and the daily list start from what setup produced.
            from stock.count_lists import assign_daily_items
            from stock.storage_areas import assign_missing_areas

            assign_missing_areas(business)
            assign_daily_items(business)
            log_action(user=request.user, action="onboarding.complete", business=business)

        return Response(BusinessSerializer(business, context={"request": request}).data)
