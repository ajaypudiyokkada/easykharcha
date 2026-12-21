from django.conf import settings
from django.db import models

from businesses.models import Business
from counts.models import StockCount
from invoices.models import StoredImage
from stock.models import StockItem


class CountImportSource(models.TextChoices):
    PHOTO = "photo", "photo"
    EXCEL = "excel", "excel"


class CountImportStatus(models.TextChoices):
    QUEUED = "queued", "queued"
    READING = "reading", "reading"
    NEEDS_MAPPING = "needs_mapping", "needs_mapping"
    READY = "ready", "ready"
    FAILED = "failed", "failed"
    ABANDONED = "abandoned", "abandoned"
    # Set by the confirm step (SC-5); read here by the SAME_PHOTO / POSSIBLE_DUPLICATE_SHEET checks.
    CONFIRMED = "confirmed", "confirmed"


class StockCountImport(models.Model):
    """One uploaded stock-count sheet being read (Step 79, SC-3). Same pattern as InvoiceImport (not
    generalised). It only ever holds a DRAFT of what the sheet says: no count is created, nothing is
    matched to the owner's items. A PHOTO is a StoredImage in the private store, read by the AI
    worker. An Excel/CSV file is parsed inside the upload request and NEVER stored: only the parsed
    rows live in `draft` (so the column mapping can be re-applied without a re-upload)."""

    business = models.ForeignKey(
        Business, on_delete=models.CASCADE, related_name="stock_count_imports"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="stock_count_imports"
    )
    source = models.CharField(max_length=8, choices=CountImportSource.choices)
    status = models.CharField(
        max_length=14, choices=CountImportStatus.choices, default=CountImportStatus.QUEUED
    )
    # NOT_READABLE, DAILY_LIMIT, AI_UNAVAILABLE, AI_PROVIDER_ERROR, AI_SCHEMA_INVALID, TIMEOUT, ...
    error_code = models.CharField(max_length=40, blank=True, default="")
    # For NOT_READABLE: blurred / cropped / not_a_sheet / nothing_found.
    error_reason = models.CharField(max_length=20, blank=True, default="")
    # sha256 of the ORIGINAL uploaded bytes (a photo, or the Excel/CSV file that was then thrown away).
    file_sha256 = models.CharField(max_length=64, blank=True, default="", db_index=True)
    image = models.ForeignKey(
        StoredImage,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="stock_count_imports",
    )
    # Pages 2, 3... of a sheet photographed in several pictures (StoredImage ids, in page order); `image`
    # is page 1. Empty for a one-photo sheet and for Excel/CSV.
    extra_image_ids = models.JSONField(default=list, blank=True)
    # AI_FAKE only: which canned sheet reading to return (one name per page, comma separated).
    fixture = models.CharField(max_length=40, blank=True, default="")
    draft = models.JSONField(null=True, blank=True)
    model_used = models.CharField(max_length=60, blank=True, default="")
    # Set by the confirm step (SC-5): the count this import became, and a hash of the sheet's
    # normalised names and quantities, so a second import of the same sheet is recognised.
    confirmed_count = models.ForeignKey(
        StockCount, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    sheet_signature = models.CharField(max_length=64, blank=True, default="", db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    heartbeat = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    abandoned_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-id")

    def __str__(self) -> str:
        return f"{self.source} count import {self.id} ({self.status})"


class StockItemAliasKind(models.TextChoices):
    ITEM = "item", "Item"
    NOT_ITEM = "not_item", "Not an item"


class StockItemAlias(models.Model):
    """A count-sheet name the owner has settled once, so the next import resolves it without asking:
    "this name is that stock item" or "this is not an item". Only READ by matching (Step 81); it is
    written by the confirm step (SC-5), never by the AI and never by matching. `normalized_alias`
    comes from invoices.normalize.normalize_name."""

    business = models.ForeignKey(
        Business, on_delete=models.CASCADE, related_name="stock_item_aliases"
    )
    normalized_alias = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=StockItemAliasKind.choices)
    stock_item = models.ForeignKey(
        StockItem, on_delete=models.CASCADE, null=True, blank=True, related_name="aliases"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["business", "normalized_alias"], name="unique_stock_item_alias"
            )
        ]

    def __str__(self) -> str:
        return f"{self.normalized_alias} -> {self.stock_item_id or 'not an item'}"


class CountUnitWord(models.Model):
    """What this business means by a unit word on its count sheets ("PC" = pack). Asked once per word on
    the review of a photographed sheet, then pre-filled (and still changeable) on the next one. Written
    only by the confirm step, from what the owner chose."""

    business = models.ForeignKey(
        Business, on_delete=models.CASCADE, related_name="count_unit_words"
    )
    word = models.CharField(max_length=20)
    unit = models.CharField(max_length=10)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["business", "word"], name="unique_count_unit_word")
        ]

    def __str__(self) -> str:
        return f"{self.word} = {self.unit}"
