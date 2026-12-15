"""Step 1: the Orders and Kitchen Tokens add-on, foundation. Only Order exists so far; its items,
tokens and the token counter come in the next step. Nothing here is reachable from an endpoint yet."""

from django.conf import settings
from django.db import models
from django.db.models.functions import Lower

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


class Area(models.Model):
    """A part of the floor ("Main", "1st floor", "Roof top", "Garden"). Tables belong to one. Deleted
    only while it has no tables."""

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="areas")
    name = models.CharField(max_length=30)
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("sort_order", "id")
        constraints = [
            models.UniqueConstraint(Lower("name"), "business", name="unique_area_name_per_business")
        ]

    def __str__(self) -> str:
        return self.name


class TableShape(models.TextChoices):
    SQUARE = "square", "Square"
    ROUND = "round", "Round"


class DiningTable(models.Model):
    """A table (or any named spot: "Bar 1", "Patio") the Owner set up once. New order's dine-in picker
    lists the active ones. Never deleted, only deactivated, so nothing that points at it breaks."""

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="dining_tables")
    name = models.CharField(max_length=30)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # Floor layout: the area it sits in and its cell in that area's grid (row, column from 0). The
    # shape is for display only.
    area = models.ForeignKey(
        Area, on_delete=models.SET_NULL, null=True, blank=True, related_name="tables"
    )
    row = models.PositiveSmallIntegerField(default=0)
    col = models.PositiveSmallIntegerField(default=0)
    seats = models.PositiveSmallIntegerField(null=True, blank=True)
    shape = models.CharField(max_length=6, choices=TableShape.choices, default=TableShape.SQUARE)

    class Meta:
        ordering = ("sort_order", "id")
        constraints = [
            models.UniqueConstraint(
                Lower("name"), "business", name="unique_dining_table_name_per_business"
            )
        ]

    def __str__(self) -> str:
        return self.name


class Order(models.Model):
    """One customer order: a table, a counter sale or a delivery. A prepaid order is paid and closed
    at once. At most one invoice per order; voiding that invoice leaves the order Closed."""

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="orders")
    label = models.CharField(max_length=60, blank=True, default="")
    # The table it was placed for, if any. `label` stays the text snapshot shown everywhere, so a
    # renamed or removed table never rewrites history.
    table = models.ForeignKey(
        DiningTable, on_delete=models.SET_NULL, null=True, blank=True, related_name="orders"
    )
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
    # Open orders: a retry of the same "Send to kitchen" tap never makes a second order.
    idempotency_key = models.CharField(max_length=64, null=True, blank=True)
    # Floor: set when the running bill was printed; cleared when items are added afterwards.
    bill_printed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-opened_at", "-id")
        indexes = [models.Index(fields=["business", "status", "-opened_at"])]
        constraints = [
            models.UniqueConstraint(
                fields=["business", "idempotency_key"],
                condition=models.Q(idempotency_key__isnull=False),
                name="unique_order_idempotency_key",
            )
        ]

    def __str__(self) -> str:
        return f"Order {self.id} ({self.status})"


class TokenStatus(models.TextChoices):
    OPEN = "open", "Open"
    CLOSED = "closed", "Closed"  # the Kitchen screen says "Done"
    CANCELLED = "cancelled", "Cancelled"


def format_token(number: int) -> str:
    """T-042; zero padded to 3 digits and simply longer past 999 (T-1000)."""
    return f"T-{number:03d}"


class Token(models.Model):
    """A batch of items sent to the kitchen. `number` restarts every business day (see
    orders/service.py::next_token_number); shown as T-042. One order can have many tokens;
    `is_addon` marks one raised after the first."""

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="tokens")
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="tokens")
    number = models.PositiveIntegerField()
    business_day = models.DateField()
    status = models.CharField(max_length=10, choices=TokenStatus.choices, default=TokenStatus.OPEN)
    is_addon = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="tokens_created"
    )
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tokens_closed",
    )
    # Front of house: set when the finished (closed) token reaches the customer.
    delivered_at = models.DateTimeField(null=True, blank=True)
    delivered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tokens_delivered",
    )
    # Add-on tokens: a retry of the same "Send to kitchen" tap never makes a second token.
    idempotency_key = models.CharField(max_length=64, null=True, blank=True)

    class Meta:
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["business", "business_day", "number"], name="unique_token_number_per_day"
            ),
            models.UniqueConstraint(
                fields=["business", "idempotency_key"],
                condition=models.Q(idempotency_key__isnull=False),
                name="unique_token_idempotency_key",
            ),
        ]
        indexes = [models.Index(fields=["business", "status"])]

    @property
    def display(self) -> str:
        return format_token(self.number)

    def __str__(self) -> str:
        return self.display


class TokenSequence(models.Model):
    """The per-business, per-business-day counter. Row-locked (select_for_update) while a token takes
    its number, the same pattern as InvoiceSequence."""

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="token_sequences")
    business_day = models.DateField()
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["business", "business_day"], name="unique_token_sequence_per_day"
            )
        ]


class OrderItemStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    CANCELLED = "cancelled", "Cancelled"


class OrderItem(models.Model):
    """One line on an order. name and rate are snapshots, so a later menu edit never changes it.
    `token` is empty until the item is sent to the kitchen; it is the only link between items and
    tokens (there is no separate TokenItem)."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    sell_item = models.ForeignKey(
        "stock.SellItem", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    name = models.CharField(max_length=120)
    rate = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    note = models.CharField(max_length=120, blank=True, default="")
    status = models.CharField(
        max_length=10, choices=OrderItemStatus.choices, default=OrderItemStatus.ACTIVE
    )
    token = models.ForeignKey(
        Token, on_delete=models.SET_NULL, null=True, blank=True, related_name="items"
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True, default="")
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_items_cancelled",
    )

    class Meta:
        ordering = ("id",)


class KitchenNotice(models.Model):
    """A short "Cancelled: 1 x Paneer tikka (T-012)" line on the Kitchen board that a cook can dismiss.
    Only raised while the token is still being cooked; the cancelled item itself is kept on the order
    with its reason, who and when."""

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="kitchen_notices")
    token = models.ForeignKey(Token, on_delete=models.CASCADE, related_name="notices")
    text = models.CharField(max_length=200)
    # The small second line: "T-004 · Table 1 · Customer changed mind".
    detail = models.CharField(max_length=300, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    dismissed_at = models.DateTimeField(null=True, blank=True)
    dismissed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="kitchen_notices_dismissed",
    )

    class Meta:
        ordering = ("created_at", "id")
        indexes = [models.Index(fields=["business", "dismissed_at"])]
