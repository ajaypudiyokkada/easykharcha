"""Step 1: the Orders and Kitchen Tokens add-on, foundation. Only Order exists so far; its items,
tokens and the token counter come in the next step. Nothing here is reachable from an endpoint yet."""

from django.conf import settings
from django.db import models

from businesses.models import Business
from invoices.models import Invoice


class OrderType(models.TextChoices):
    DINE_IN = "dine_in", "Dine-in"
    TAKEAWAY = "takeaway", "Takeaway"
    DELIVERY = "delivery", "Delivery"


class OrderMode(models.TextChoices):
    OPEN = "open", "Open"
    PREPAID = "prepaid", "Prepaid"


class OrderStatus(models.TextChoices):
    OPEN = "open", "Open"
    CLOSED = "closed", "Closed"
    CANCELLED = "cancelled", "Cancelled"


class Order(models.Model):
    """One customer order: a table, a counter sale or a delivery. A prepaid order is paid and closed
    at once. At most one invoice per order; voiding that invoice leaves the order Closed."""

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="orders")
    label = models.CharField(max_length=60, blank=True, default="")
    order_type = models.CharField(max_length=10, choices=OrderType.choices)
    mode = models.CharField(max_length=10, choices=OrderMode.choices)
    status = models.CharField(max_length=10, choices=OrderStatus.choices, default=OrderStatus.OPEN)
    invoice = models.OneToOneField(
        Invoice, on_delete=models.PROTECT, null=True, blank=True, related_name="order"
    )
    opened_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    opened_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="orders_opened"
    )
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders_closed",
    )
    cancel_reason = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        ordering = ("-opened_at", "-id")
        indexes = [models.Index(fields=["business", "status", "-opened_at"])]

    def __str__(self) -> str:
        return f"Order {self.id} ({self.status})"
