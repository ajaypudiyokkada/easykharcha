"""Step 6d: one order with its tokens and their items, for the kitchen slip and the invoice screen.
Same Kitchen-tokens-off 403 as every other order endpoint."""

from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from businesses.models import Business
from businesses.permissions import access_or_403, permissions_for

from .models import Order, OrderItemStatus
from .views import _require_kitchen_on


class OrderDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id, order_id):
        business = get_object_or_404(Business, id=business_id)
        access = access_or_403(business, request.user)
        if not {"sales.create", "kitchen.use", "floor.view"} & permissions_for(access):
            raise PermissionDenied()
        _require_kitchen_on(business)
        order = get_object_or_404(
            Order.objects.select_related("invoice").prefetch_related("tokens__items"),
            id=order_id,
            business=business,
        )
        return Response(
            {
                "id": order.id,
                "label": order.label,
                "order_type": order.order_type,
                "status": order.status,
                "invoice_id": order.invoice_id,
                "invoice_number": order.invoice.number if order.invoice else None,
                "slip_size": business.settings.kitchen_slip_size,
                "tokens": [
                    {
                        "id": token.id,
                        "display": token.display,
                        "status": token.status,
                        "is_addon": token.is_addon,
                        "delivered": token.delivered_at is not None,
                        "created_at": token.created_at.isoformat(),
                        "items": [
                            {
                                "name": item.name,
                                "quantity": str(item.quantity),
                                "note": item.note,
                            }
                            for item in token.items.all()
                            if item.status == OrderItemStatus.ACTIVE
                        ],
                    }
                    for token in order.tokens.all()
                ],
            }
        )
