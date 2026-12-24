from django.conf import settings
from django.db import models

from businesses.models import Business
from stock.models import StockItem


class CountType(models.TextChoices):
    OPENING = "opening", "Opening"
    CLOSING = "closing", "Closing"
    # C4: a few items counted blind in the middle of the day. Never the source of a later opening or
    # closing form; it does update each item's latest physical count (on hand, low stock).
    SPOT = "spot", "Spot check"


class CountSource(models.TextChoices):
    MANUAL = "manual", "Manual"
    IMPORTED = "imported", "Imported"


class StockCount(models.Model):
    """One submission (opening or closing) for one business on one business-local calendar date.
    Create-only for Helper and Head chef — there's no edit or delete here, by design: a blind count
    can't be changed after the fact, only reviewed."""

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="stock_counts")
    count_type = models.CharField(max_length=10, choices=CountType.choices)
    business_date = models.DateField()
    counted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="stock_counts_recorded"
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    deadline_at = models.DateTimeField()
    is_late = models.BooleanField(default=False)
    minutes_late = models.PositiveIntegerField(default=0)
    # Step 23b: true only for a closing count recorded when its business date had no opening count
    # and the opening was already missed (deadline passed, or already past closing_count_hour) —
    # never set for an opening count.
    missing_opening = models.BooleanField(default=False)
    # Step SC-1: how the count was made, and whether an import left some sheet lines out.
    source = models.CharField(
        max_length=10, choices=CountSource.choices, default=CountSource.MANUAL
    )
    partly_saved = models.BooleanField(default=False)
    # Optional client-sent key: a replay of the same key returns the original count.
    idempotency_key = models.CharField(max_length=64, null=True, blank=True)

    class Meta:
        ordering = ("-business_date", "-submitted_at")
        constraints = [
            models.UniqueConstraint(
                fields=["business", "count_type", "business_date"],
                # One opening and one closing a day; spot checks can be several.
                condition=~models.Q(count_type="spot"),
                name="unique_count_per_business_type_date",
            ),
            models.UniqueConstraint(
                fields=["business", "idempotency_key"],
                condition=models.Q(idempotency_key__isnull=False),
                name="unique_count_idempotency_key",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.count_type} count for business {self.business_id} on {self.business_date}"


class CountLineState(models.TextChoices):
    COUNTED = "counted", "Counted"
    SKIPPED = "skipped", "Skipped"
    NOT_SURE = "not_sure", "Not sure"


class CountLine(models.Model):
    count = models.ForeignKey(StockCount, on_delete=models.CASCADE, related_name="lines")
    stock_item = models.ForeignKey(StockItem, on_delete=models.PROTECT, related_name="count_lines")
    counted_qty = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    state = models.CharField(max_length=10, choices=CountLineState.choices)
    # True once the person has been asked "is this really N?" and confirmed it — lets a resubmit
    # with the same unusual value through without asking again.
    confirmed_unusual = models.BooleanField(default=False)
    # True for a row left at the value the count form started it at (the previous count, minus
    # wastage). It is still a normal counted line everywhere; the gap report just says "not recounted".
    prefilled = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["count", "stock_item"], name="unique_count_line_per_item"
            )
        ]
        # "The latest counted line of this item" — asked for every item on every stock screen.
        indexes = [models.Index(fields=["stock_item", "state"], name="countline_item_state_idx")]

    def __str__(self) -> str:
        return f"{self.stock_item_id} on count {self.count_id}: {self.state}"


class OpeningSkip(models.Model):
    """The owner chose "Skip opening today": the closing count may be done for this business day
    without an opening count. One per business day."""

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="opening_skips")
    business_date = models.DateField()
    skipped_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="opening_skips"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["business", "business_date"], name="unique_opening_skip_per_day"
            )
        ]

    def __str__(self) -> str:
        return f"Opening skipped for business {self.business_id} on {self.business_date}"


class CountLineEdit(models.Model):
    """ "Fix a number": one change to a line of today's count — what it was, what it became, who and when."""

    line = models.ForeignKey(CountLine, on_delete=models.CASCADE, related_name="edits")
    old_qty = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    new_qty = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    edited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="count_line_edits"
    )
    edited_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"line {self.line_id}: {self.old_qty} -> {self.new_qty}"


class SpotCheck(models.Model):
    """C4: one planned spot check: the items EK picked for today's n-th check, until it is done or
    expires at closing time. `count` is the StockCount (type spot) once it has been done."""

    business = models.ForeignKey(
        "businesses.Business", on_delete=models.CASCADE, related_name="spot_checks"
    )
    business_date = models.DateField()
    number = models.PositiveSmallIntegerField(default=1)
    item_ids = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    count = models.OneToOneField(
        StockCount, null=True, blank=True, on_delete=models.SET_NULL, related_name="spot_check"
    )

    class Meta:
        ordering = ("-business_date", "-number")
        constraints = [
            models.UniqueConstraint(
                fields=["business", "business_date", "number"], name="unique_spot_check_per_day"
            )
        ]

    def __str__(self) -> str:
        return f"Spot check {self.number} on {self.business_date}"
