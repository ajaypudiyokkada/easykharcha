from datetime import date

from django.db.models import Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.log import jsonable, log_action
from businesses.access import owner_access_or_403
from businesses.gst import resolve_gst_rate
from businesses.models import Business
from businesses.permissions import access_or_403, permissions_for, require_permission
from businesses.plans import plan_def
from sales.service import business_today

from .exceptions import InvoiceValidationError, ProofNotAvailable, ProofRemoved
from .images import absolute_path, store_image
from .import_views import PhotoNotAvailable, PhotoRemoved
from .models import (
    Invoice,
    InvoiceSource,
    InvoiceStatus,
    PaymentStatus,
    StoredImage,
    StoredImageKind,
)
from .payment import attach_proof, first_proof, mark_paid, mark_unpaid, record_payment
from .serializers import GST_FIELDS, InvoiceSerializer, InvoiceSettingsSerializer
from .service import COMPOSITION_NOTE, create_invoice, void_invoice

PAGE_SIZE = 50
SETTINGS_FIELDS = tuple(InvoiceSettingsSerializer().fields)


class InvoiceListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sales.create")
        qs = (
            Invoice.objects.filter(business=business)
            .select_related("business", "invoice_import__image", "order")
            .prefetch_related("lines", "order__tokens", "payments__proof")
        )
        params = request.query_params
        if params.get("source"):
            if params["source"] not in InvoiceSource.values:
                raise InvoiceValidationError({"source": "Use created or imported."})
            qs = qs.filter(source=params["source"])
        if params.get("payment_status"):
            if params["payment_status"] not in PaymentStatus.values:
                raise InvoiceValidationError({"payment_status": "Use paid, part_paid or unpaid."})
            qs = qs.filter(payment_status=params["payment_status"])
        if params.get("dues") == "1":
            # Step P2: bills that still owe something (unpaid or part paid), not void.
            qs = qs.filter(
                status=InvoiceStatus.POSTED,
                payment_status__in=[
                    PaymentStatus.UNPAID,
                    PaymentStatus.PART_PAID,
                    PaymentStatus.ON_TAB,
                ],
            )
        query = (params.get("q") or "").strip()
        if query:
            # Search bills: invoice number, customer name or mobile, or the guest's room.
            qs = qs.filter(
                Q(number__icontains=query)
                | Q(customer_name__icontains=query)
                | Q(customer_phone__icontains=query)
                | Q(tab__guest__name__icontains=query)
                | Q(tab__guest__mobile__icontains=query)
                | Q(tab__guest__room_ref__icontains=query)
            )
        if params.get("status"):
            if params["status"] not in InvoiceStatus.values:
                raise InvoiceValidationError({"status": "Use posted or void."})
            qs = qs.filter(status=params["status"])
        if params.get("open_tokens") == "1":
            # Step 2: only invoices whose order still has a token in the kitchen.
            qs = qs.filter(order__tokens__status="open").distinct()
        for param, lookup in (
            ("date", "sale_date"),
            ("date_from", "sale_date__gte"),
            ("date_to", "sale_date__lte"),
        ):
            if params.get(param):
                try:
                    qs = qs.filter(**{lookup: date.fromisoformat(params[param])})
                except ValueError:
                    raise InvoiceValidationError({param: "Use a date like 2026-11-20."}) from None
        paginator = PageNumberPagination()
        paginator.page_size = PAGE_SIZE
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(InvoiceSerializer(page, many=True).data)

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sales.create")
        invoice, created = create_invoice(business=business, user=request.user, data=request.data)
        return Response(InvoiceSerializer(invoice).data, status=201 if created else 200)


class InvoiceDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id, iid):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sales.create")
        invoice = get_object_or_404(Invoice, id=iid, business=business)
        return Response(InvoiceSerializer(invoice).data)


class InvoiceVoidView(APIView):
    """Owner-only (`sales.delete` is held by the Owner alone). The reason is optional. Voiding an
    already-void invoice just returns it (200)."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, iid):
        business = get_object_or_404(Business, id=business_id)
        invoice = get_object_or_404(Invoice, id=iid, business=business)
        if invoice.tab_id and invoice.payment_status == PaymentStatus.ON_TAB:
            # An unpaid bill on a guest's tab can be voided by the Owner or Manager.
            require_permission(business, request.user, "tabs.manage")
        else:
            require_permission(business, request.user, "sales.delete")
        reason = str(request.data.get("reason", "")).strip()
        if len(reason) > 200:
            raise InvoiceValidationError({"reason": "Keep the reason under 200 characters."})
        voided = void_invoice(invoice=invoice, user=request.user, reason=reason)
        return Response(InvoiceSerializer(voided).data)


class InvoiceSettingsView(APIView):
    """Flat tax on/off + rate, and the optional bill header text. Anyone who can create an invoice
    (Owner, Manager: `sales.create`) can READ these, since the bill form needs the tax rate; only
    the Owner (`settings.manage`) can change them."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        access = access_or_403(business, request.user)
        if not {"sales.create", "orders.open"} & permissions_for(access):
            raise PermissionDenied()
        return Response(self._data(business.settings))

    def patch(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "settings.manage")
        serializer = InvoiceSettingsSerializer(
            data=request.data,
            partial=True,
            context={
                "current_bill_phone": business.settings.bill_phone,
                "current": business.settings,
            },
        )
        serializer.is_valid(raise_exception=True)
        # GST details are the Owner's to change.
        if any(f in request.data for f in ("bill_gstin", *GST_FIELDS)):
            owner_access_or_403(business, request.user)
        row = business.settings
        changed = list(serializer.validated_data)
        before = {f: jsonable(getattr(row, f)) for f in changed}
        for field, value in serializer.validated_data.items():
            setattr(row, field, value)
        row.save(update_fields=changed)
        log_action(
            user=request.user,
            action="invoice_settings.update",
            business=business,
            before=before,
            after={f: jsonable(getattr(row, f)) for f in changed},
        )
        return Response(self._data(row))

    @staticmethod
    def _data(row) -> dict:
        data = dict(InvoiceSettingsSerializer({f: getattr(row, f) for f in SETTINGS_FIELDS}).data)
        data.update(gst_preview(row))
        # Read-only here (Owner changes it in Orders & Kitchen settings): lets a Manager's New order
        # entry know whether the add-on is on.
        # Off on a plan without the add-on, whatever the saved switch says (Pricing step 1).
        data["kitchen_tokens_enabled"] = (
            row.kitchen_tokens_enabled and plan_def(row.business).kitchen
        )
        data["show_token_on_bill"] = row.show_token_on_bill
        data["guest_tabs_enabled"] = row.guest_tabs_enabled
        # The billing screens ask for the customer phone a little differently when bills go out on WhatsApp.
        data["whatsapp_auto_bills"] = row.whatsapp_auto_bills
        # New order reads how an order starts: Prepaid, Open order or Ask every time.
        data["open_orders_enabled"] = row.open_orders_enabled
        data["default_order_mode"] = row.default_order_mode
        return data


class PaymentProofUploadView(APIView):
    """Uploads a payment proof photo (multipart field "image"). It is stored unattached; an invoice
    claims it when it is created as paid or marked paid. Unclaimed proofs are purged after a day."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sales.create")
        upload = request.FILES.get("image")
        if upload is None:
            raise InvoiceValidationError({"image": "Please choose a photo."})
        stored = store_image(
            business=business,
            user=request.user,
            kind=StoredImageKind.PAYMENT_PROOF,
            upload=upload,
        )
        already_used = StoredImage.objects.filter(
            business=business, sha256=stored.sha256, invoices__isnull=False
        ).exists()
        return Response({"proof_id": stored.id, "proof_already_used": already_used}, status=201)


class InvoiceProofView(APIView):
    """Streams the payment proof, only to Owner/Manager of this invoice's business. Served through
    Django, never from the public /media path; the response must not be cached."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id, iid):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sales.create")
        invoice = get_object_or_404(
            Invoice.objects.prefetch_related("payments__proof"), id=iid, business=business
        )
        wanted = request.query_params.get("payment")
        if wanted:
            line = next((p for p in invoice.payments.all() if str(p.id) == wanted), None)
            proof = line.proof if line is not None else None
        else:
            proof = first_proof(invoice)
        if proof is None:
            raise ProofNotAvailable()
        if proof.removed_at is not None:
            raise ProofRemoved()
        try:
            handle = absolute_path(proof).open("rb")
        except (FileNotFoundError, ValueError, OSError):
            raise ProofRemoved() from None
        response = FileResponse(handle, content_type="image/jpeg")
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    def post(self, request, business_id, iid):
        """Step 95: attach a proof (an id from payment-proofs/) to a paid invoice that has none."""
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sales.create")
        invoice = get_object_or_404(
            Invoice.objects.select_related("business").prefetch_related("payments__proof"),
            id=iid,
            business=business,
        )
        updated = attach_proof(
            invoice=invoice, user=request.user, proof_id=request.data.get("proof_id")
        )
        return Response(InvoiceSerializer(updated).data)


class InvoiceMarkPaidView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, iid):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sales.create")
        invoice = get_object_or_404(
            Invoice.objects.select_related("business").prefetch_related("payments__proof"),
            id=iid,
            business=business,
        )
        paid, _changed = mark_paid(invoice=invoice, user=request.user, raw=request.data)
        return Response(InvoiceSerializer(paid).data)


class InvoicePaymentsView(APIView):
    """Step P2: Record payment. POST one payment line (mode, amount, optional cash_received,
    payer_name, proof_id, idempotency_key) on an invoice that still has a balance due. Same
    permission as creating an invoice; never more than the balance."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, iid):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sales.create")
        invoice = get_object_or_404(
            Invoice.objects.select_related("business"), id=iid, business=business
        )
        updated, added = record_payment(
            invoice=invoice,
            user=request.user,
            raw=request.data,
            key=request.data.get("idempotency_key") if hasattr(request.data, "get") else None,
        )
        updated = Invoice.objects.prefetch_related("payments__proof", "lines").get(id=updated.id)
        return Response(InvoiceSerializer(updated).data, status=201 if added else 200)


class InvoiceMarkUnpaidView(APIView):
    """Owner only (`sales.delete`), for correcting a mistake."""

    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, iid):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sales.delete")
        invoice = get_object_or_404(
            Invoice.objects.select_related("business").prefetch_related("payments__proof"),
            id=iid,
            business=business,
        )
        unpaid, _changed = mark_unpaid(invoice=invoice, user=request.user)
        return Response(InvoiceSerializer(unpaid).data)


class InvoiceBillPhotoView(APIView):
    """The stored photo of the bill an imported invoice came from. Owner/Manager of this business,
    through Django only (never /media), uncached. A created invoice, or an import that was a PDF,
    has none; after retention it is "removed"."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id, iid):
        business = get_object_or_404(Business, id=business_id)
        require_permission(business, request.user, "sales.create")
        invoice = get_object_or_404(
            Invoice.objects.select_related("invoice_import__image"), id=iid, business=business
        )
        record = getattr(invoice, "invoice_import", None)
        image = record.image if record is not None else None
        if image is None:
            raise PhotoNotAvailable()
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


def gst_preview(row) -> dict:
    """What a client needs to preview totals: which kind of document a new bill will be, today's
    resolved food rate, the composition wording and the seller's legal details. The server stays the
    judge of the final numbers."""
    business = row.business
    if not row.gst_enabled:
        mode, rate = "off", None
    elif row.gst_composition:
        mode, rate = "bill_of_supply", None
    else:
        mode = "tax_invoice"
        resolved = resolve_gst_rate(business, "food", None, business_today(business))
        rate = resolved["rate_percent"]
    return {
        "gst_mode": mode,
        "gst_food_rate": str(rate) if rate is not None else None,
        "composition_note": COMPOSITION_NOTE if mode == "bill_of_supply" else "",
        "seller": {
            "name": row.gst_registered_name,
            "gstin": row.bill_gstin,
            "state_code": row.gst_state_code,
            "address": row.bill_address,
        },
    }
