from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from businesses.models import Business
from businesses.permissions import access_or_403, permissions_for
from invoices.exceptions import InvoiceValidationError, ProofNotAvailable, ProofRemoved
from invoices.images import absolute_path
from invoices.models import InvoiceStatus
from invoices.payment import balance_due

from .models import Tab, TabStatus
from .service import live_invoices, record_tab_payment, search_open_guests, tabs_enabled, totals


def _business(request, business_id, *, any_of=("sales.create",)):
    business = get_object_or_404(Business, id=business_id)
    access = access_or_403(business, request.user)
    if not permissions_for(access).intersection(any_of):
        raise PermissionDenied()
    if not tabs_enabled(business):
        raise InvoiceValidationError({"tab": "Guest tabs are not turned on."})
    return business


def _tab_row(tab: Tab) -> dict:
    invoices = list(live_invoices(tab).prefetch_related("payments"))
    t = totals(tab)
    return {
        "id": tab.id,
        "number": tab.number,
        "status": tab.status,
        "guest": {
            "id": tab.guest_id,
            "name": tab.guest.name,
            "mobile": tab.guest.mobile,
            "room_ref": tab.guest.room_ref,
        },
        "bill_count": len(invoices),
        "oldest_bill_date": invoices[0].sale_date.isoformat() if invoices else None,
        "billed": str(t["billed"]),
        "paid": str(t["paid"]),
        "balance": str(t["balance"]),
        "opened_at": tab.opened_at.isoformat(),
    }


class TabListView(APIView):
    """Open tabs, oldest bill first, with the total owed across them."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = _business(request, business_id)
        tabs = Tab.objects.filter(business=business, status=TabStatus.OPEN).select_related("guest")
        rows = [_tab_row(tab) for tab in tabs]
        rows.sort(key=lambda r: (r["oldest_bill_date"] or "9999", r["id"]))
        owed = sum(float(r["balance"]) for r in rows)
        return Response({"count": len(rows), "balance": f"{owed:.2f}", "results": rows})


class TabGuestSearchView(APIView):
    """Guests with an open tab, for the "Whose tab?" sheet. Anyone who can bill may search."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = _business(request, business_id, any_of=("sales.create", "orders.settle"))
        out = []
        for guest in search_open_guests(business, request.query_params.get("q", "")):
            tab = guest.tabs.filter(status=TabStatus.OPEN).first()
            out.append(
                {
                    "id": guest.id,
                    "name": guest.name,
                    "mobile": guest.mobile,
                    "room_ref": guest.room_ref,
                    "tab_number": tab.number if tab else "",
                    "balance": str(totals(tab)["balance"]) if tab else "0",
                }
            )
        return Response({"results": out})


class TabDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id, tab_id):
        business = _business(request, business_id)
        tab = get_object_or_404(Tab.objects.select_related("guest"), id=tab_id, business=business)
        data = _tab_row(tab)
        data["invoices"] = [
            {
                "id": inv.id,
                "number": inv.number,
                "sale_date": inv.sale_date.isoformat(),
                "total": str(inv.total),
                "balance": str(balance_due(inv)),
                "payment_status": inv.payment_status,
            }
            for inv in tab.invoices.exclude(status=InvoiceStatus.VOID)
            .order_by("sale_date", "id")
            .prefetch_related("payments")
        ]
        data["payments"] = [
            {
                "id": p.id,
                "amount": str(p.amount),
                "mode": p.mode,
                "reference": p.reference,
                "created_at": p.created_at.isoformat(),
                "received_by": p.received_by.name if p.received_by else "",
                "proof_available": p.proof_id is not None,
            }
            for p in tab.payments.select_related("received_by")
        ]
        return Response(data)


class TabPaymentProofView(APIView):
    """Streams the proof photo of one tab payment, only to Owner/Manager. Served through Django and
    never cached, like an invoice's payment proof."""

    permission_classes = [IsAuthenticated]

    def get(self, request, business_id, tab_id, payment_id):
        business = _business(request, business_id, any_of=("tabs.manage",))
        tab = get_object_or_404(Tab, id=tab_id, business=business)
        payment = get_object_or_404(tab.payments.select_related("proof"), id=payment_id)
        proof = payment.proof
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


class TabPaymentView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, business_id, tab_id):
        business = _business(request, business_id)
        tab = get_object_or_404(Tab, id=tab_id, business=business)
        payment = record_tab_payment(tab=tab, user=request.user, raw=request.data)
        tab.refresh_from_db()
        data = TabDetailView().get(request, business_id, tab_id).data
        data["payment_id"] = payment.id
        return Response(data, status=201)
