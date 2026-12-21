"""Deleting a dish (sell item) that has never been sold. A dish with an invoice line, a sale entry or
an order line is history and can only be turned off. Everything else about it goes with it: its recipe
lines, its batch links and the import name mappings (all cascade)."""

from django.db import transaction
from django.db.models import Exists, OuterRef

from .exceptions import SellItemHasSales
from .models import SellItem


def with_in_use(queryset):
    """Annotate `in_use`: the dish is referenced by an invoice line (tab bills are invoices too), a
    sale entry or an order line."""
    from invoices.models import InvoiceLine  # lazy: invoices imports stock
    from orders.models import OrderItem
    from sales.models import Sale

    return queryset.annotate(
        in_use=Exists(InvoiceLine.objects.filter(sell_item=OuterRef("pk")))
        | Exists(Sale.objects.filter(sell_item=OuterRef("pk")))
        | Exists(OrderItem.objects.filter(sell_item=OuterRef("pk")))
    )


def delete_dish(business, item_id: int) -> SellItem:
    """Delete one dish, or raise SellItemHasSales. Returns the (now deleted) dish for the audit log."""
    with transaction.atomic():
        locked = with_in_use(SellItem.objects.select_for_update(of=("self",))).get(
            id=item_id, business=business
        )
        if locked.in_use:
            raise SellItemHasSales()
        locked.delete()
    return locked


def delete_unused_inactive(business) -> list[tuple[int, str]]:
    """Delete every turned-off dish that has never been sold. Returns (id, name) of each."""
    gone: list[tuple[int, str]] = []
    with transaction.atomic():
        rows = with_in_use(
            SellItem.objects.select_for_update(of=("self",)).filter(business=business, active=False)
        )
        for row in rows:
            if not row.in_use:
                gone.append((row.id, row.name))
                row.delete()
    return gone
