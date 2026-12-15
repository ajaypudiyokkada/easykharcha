"""Popular items for the New order screen: this business's top sellers by quantity over the last 30
days. Read-only, from the sales rows (invoices and manual entries; a voided invoice's rows are already
gone). Same permission as placing an order."""

from datetime import timedelta

from django.db.models import Sum
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from businesses.models import Business
from businesses.permissions import access_or_403, permissions_for
from sales.models import Sale
from sales.service import business_today
from stock.views import ordered_groups

POPULAR_DAYS = 30
POPULAR_LIMIT = 12


class PopularItemsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, business_id):
        business = get_object_or_404(Business, id=business_id)
        access = access_or_403(business, request.user)
        if not {"sales.create", "orders.open"} & permissions_for(access):
            raise PermissionDenied()
        since = business_today(business) - timedelta(days=POPULAR_DAYS)
        rows = (
            Sale.objects.filter(
                business=business,
                is_deleted=False,
                business_date__gte=since,
                sell_item__active=True,
            )
            .values("sell_item_id")
            .annotate(total=Sum("quantity"))
            .order_by("-total", "sell_item_id")[:POPULAR_LIMIT]
        )
        return Response(
            {
                "item_ids": [row["sell_item_id"] for row in rows],
                "group_order": ordered_groups(business),
            }
        )
