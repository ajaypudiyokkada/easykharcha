from django.conf import settings
from django.db import models

from businesses.models import Business
from stock.models import SellItem


class SaleSource(models.TextChoices):
    MANUAL = "manual", "Manual"
    INVOICE = "invoice", "Invoice"


class Sale(models.Model):
    """One sell item's units sold on one business-local calendar date. Soft-deleted, never
    hard-deleted, same as a Purchase or a WastageEntry. `source` is "manual", or "invoice" for a row
    made by saving an Invoice (invoices/service.py)."""

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="sales")
    sell_item = models.ForeignKey(SellItem, on_delete=models.PROTECT, related_name="sales")
    business_date = models.DateField()
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    source = models.CharField(max_length=10, choices=SaleSource.choices, default=SaleSource.MANUAL)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="sales_recorded"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    # Step 93: rows written by ONE manual "Record sales" save share an entry_group (old rows: null).
    entry_group = models.UUIDField(null=True, blank=True, db_index=True)
    is_deleted = models.BooleanField(default=False)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sales_deleted",
    )
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-business_date", "-created_at", "-id")
        indexes = [
            # Units of a dish sold since a count (by when a bill was made) and per business day.
            models.Index(fields=["business", "sell_item", "created_at"], name="sale_dish_time_idx"),
            models.Index(fields=["business", "business_date"], name="sale_business_date_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.quantity} of sell item {self.sell_item_id} sold on {self.business_date}"
