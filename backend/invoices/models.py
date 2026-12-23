import secrets

from django.conf import settings
from django.db import models

from businesses.models import Business
from sales.models import Sale
from stock.models import SellItem


def new_public_token() -> str:
    """A random, unguessable token for the public bill page (43 URL-safe characters)."""
    return secrets.token_urlsafe(32)


class WaStatus(models.TextChoices):
    """Where an automatic WhatsApp bill is. Blank = none was asked for."""

    QUEUED = "queued", "Queued"
    SENT = "sent", "Sent"
    DELIVERED = "delivered", "Delivered"
    READ = "read", "Read"
    FAILED = "failed", "Failed"


class InvoiceSource(models.TextChoices):
    CREATED = "created", "Created"
    IMPORTED = "imported", "Imported"


class InvoiceLineKind(models.TextChoices):
    ITEM = "item", "Item"
    NOT_ITEM = "not_item", "Not an item"
    SKIPPED = "skipped", "Skipped"


class InvoiceStatus(models.TextChoices):
    POSTED = "posted", "Posted"
    VOID = "void", "Void"


class PaymentStatus(models.TextChoices):
    UNPAID = "unpaid", "Unpaid"
    PAID = "paid", "Paid"
    # Step P2: some payment lines, adding up to less than the total (the rest is a balance due).
    PART_PAID = "part_paid", "Part paid"
    # Guest tabs: billed to a guest's tab, nothing paid yet.
    ON_TAB = "on_tab", "On tab"


class PaymentMode(models.TextChoices):
    CASH = "cash", "Cash"
    UPI = "upi", "UPI"
    CARD = "card", "Card"
    BANK_TRANSFER = "bank_transfer", "Bank transfer"


class StoredImageKind(models.TextChoices):
    PAYMENT_PROOF = "payment_proof", "Payment proof"
    IMPORTED_BILL = "imported_bill", "Imported bill"
    STOCK_COUNT_SHEET = "stock_count_sheet", "Stock count sheet"


class StoredImage(models.Model):
    """A photo kept in PRIVATE_MEDIA_ROOT (never the public MEDIA_ROOT): a payment proof now, an
    imported bill photo later. The file is the compressed, EXIF-stripped copy; `sha256` is of the
    ORIGINAL upload so the same photo is recognised even though it's re-encoded. `uploaded_at` is the
    retention clock; the purge sets `removed_at` and deletes the file but keeps this row. `attached`
    turns true once an invoice uses it (and stays true), so a never-used upload can be cleaned up
    after a day without touching anything an invoice ever referenced."""

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="stored_images")
    kind = models.CharField(max_length=20, choices=StoredImageKind.choices)
    # Relative to PRIVATE_MEDIA_ROOT, a random name we chose, never the client's file name.
    path = models.CharField(max_length=120)
    sha256 = models.CharField(max_length=64, db_index=True)
    size = models.PositiveIntegerField()
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)
    removed_at = models.DateTimeField(null=True, blank=True)
    attached = models.BooleanField(default=False)

    class Meta:
        ordering = ("-uploaded_at", "-id")

    def __str__(self) -> str:
        return f"{self.kind} {self.id} (business {self.business_id})"


class DocumentType(models.TextChoices):
    CUSTOMER_BILL = "customer_bill", "Customer bill"
    TAX_INVOICE = "tax_invoice", "Tax invoice"
    BILL_OF_SUPPLY = "bill_of_supply", "Bill of supply"


class GstInvoiceSequence(models.Model):
    """Step 90: the GST-compliant number series: one row per business, document type and financial year
    (1 April to 31 March). Locked with select_for_update in the same transaction as the invoice, so
    numbers are consecutive with no gaps and a voided invoice's number is never handed out again."""

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="gst_sequences")
    document_type = models.CharField(max_length=14, choices=DocumentType.choices)
    financial_year = models.CharField(max_length=5)  # "26-27"
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["business", "document_type", "financial_year"],
                name="unique_gst_sequence",
            )
        ]


class InvoiceSequence(models.Model):
    """One row per business holding the last number handed out. Locked with select_for_update inside
    the same transaction that saves the invoice (invoices/service.py), so a failed save rolls the
    counter back too — no gaps — and two concurrent saves can't read the same value — no duplicates."""

    business = models.OneToOneField(Business, on_delete=models.CASCADE, related_name="invoice_seq")
    last_number = models.PositiveIntegerField(default=0)

    def __str__(self) -> str:
        return f"Invoice sequence for business {self.business_id}: {self.last_number}"


class Invoice(models.Model):
    """A customer bill made inside EasyKharcha (not a tax invoice). Saving it also records the sale:
    each InvoiceLine owns its own Sale row. Voiding soft-deletes those rows; the number is kept."""

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="invoices")
    number = models.CharField(max_length=40)
    sequence_no = models.PositiveIntegerField()
    source = models.CharField(
        max_length=10, choices=InvoiceSource.choices, default=InvoiceSource.CREATED
    )
    status = models.CharField(
        max_length=10, choices=InvoiceStatus.choices, default=InvoiceStatus.POSTED
    )
    sale_date = models.DateField()
    customer_name = models.CharField(max_length=120, blank=True, default="")
    customer_phone = models.CharField(max_length=15, blank=True, default="")
    # Amounts before tax; tax is a flat rate ADDED ON TOP (set per business, off by default).
    subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    tax_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=12, decimal_places=2)
    # Client-generated; a retried save with the same key returns the first invoice, never a second.
    idempotency_key = models.CharField(max_length=64, null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="invoices_created"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    voided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="invoices_voided",
    )
    voided_at = models.DateTimeField(null=True, blank=True)
    void_reason = models.CharField(max_length=200, blank=True, default="")
    # Payment is a label on the invoice only: it never changes sales or stock maths. Step P1: the
    # payment lines (InvoicePayment) are the truth; `payment_mode` and `proof` below are legacy columns,
    # still readable, no longer written (the API derives the mode from the lines).
    # Guest tabs: the tab this bill sits on (null for an ordinary bill), and what has been paid on it.
    tab = models.ForeignKey(
        "tabs.Tab", on_delete=models.SET_NULL, null=True, blank=True, related_name="invoices"
    )
    amount_paid = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    payment_status = models.CharField(
        max_length=10, choices=PaymentStatus.choices, default=PaymentStatus.UNPAID
    )
    payment_mode = models.CharField(
        max_length=20, choices=PaymentMode.choices, blank=True, default=""
    )
    paid_at = models.DateTimeField(null=True, blank=True)
    paid_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="invoices_paid",
    )
    # Step P1: a tip, kept OUT of the total, the tax, the numbering, the printed bill and the WhatsApp
    # text. Revenue never includes it. Who paid how much lives in InvoicePayment.
    tip_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tip_mode = models.CharField(max_length=20, choices=PaymentMode.choices, blank=True, default="")
    proof = models.ForeignKey(
        StoredImage, on_delete=models.SET_NULL, null=True, blank=True, related_name="invoices"
    )
    # --- imported bills only (source "imported"); a created invoice leaves these empty ---
    # The date the bill itself carried (the owner may confirm a different sale_date).
    bill_date = models.DateField(null=True, blank=True)
    bill_number_printed = models.CharField(max_length=40, blank=True, default="")
    bill_date_printed = models.CharField(max_length=40, blank=True, default="")
    # The numbers as printed on the bill. subtotal/tax_amount/total above are copies of these.
    printed_items_total = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    discount_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tax_lines = models.JSONField(default=list, blank=True)
    # Step 90: what kind of document this is, its GST-compliant number (<= 16 characters, separate
    # from the internal `number`) and a snapshot of the seller and the tax, so a later rate or profile
    # change never alters an old invoice.
    document_type = models.CharField(
        max_length=14, choices=DocumentType.choices, default=DocumentType.CUSTOMER_BILL
    )
    gst_number = models.CharField(max_length=16, blank=True, default="")
    seller_name = models.CharField(max_length=120, blank=True, default="")
    seller_gstin = models.CharField(max_length=20, blank=True, default="")
    seller_state_code = models.CharField(max_length=2, blank=True, default="")
    seller_address = models.CharField(max_length=240, blank=True, default="")
    tax_summary = models.JSONField(default=list, blank=True)
    legal_note = models.CharField(max_length=200, blank=True, default="")
    round_off = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    # True when the owner left some bill lines out ("skip").
    partly_recorded = models.BooleanField(default=False)
    # The public bill page link (app.easykharcha.com/bill/<token>) and the automatic WhatsApp send.
    public_token = models.CharField(
        max_length=64, unique=True, default=new_public_token, editable=False
    )
    wa_status = models.CharField(
        max_length=10, choices=WaStatus.choices, blank=True, default="", db_index=True
    )
    wa_message_id = models.CharField(max_length=120, blank=True, default="", db_index=True)
    wa_error = models.CharField(max_length=300, blank=True, default="")
    wa_attempts = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ("-sequence_no",)
        constraints = [
            models.UniqueConstraint(fields=["business", "number"], name="unique_invoice_number"),
            models.UniqueConstraint(
                fields=["business", "sequence_no"], name="unique_invoice_sequence_no"
            ),
            # NULLs never collide, so invoices saved without a key are unaffected.
            models.UniqueConstraint(
                fields=["business", "idempotency_key"], name="unique_invoice_idempotency_key"
            ),
            models.UniqueConstraint(
                fields=["business", "document_type", "gst_number"],
                condition=~models.Q(gst_number=""),
                name="unique_invoice_gst_number",
            ),
        ]

    def __str__(self) -> str:
        return self.number


class InvoicePayment(models.Model):
    """One payment line of an invoice (Step P1): how much of the bill was paid, by which mode, and by
    whom. The lines of a paid invoice add up exactly to its total. A cash line may record the cash
    handed over; `change_given` is always computed on the server (never negative) and comes from the
    drawer. The proof photo follows the same rules and private storage as before."""

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="payments")
    mode = models.CharField(max_length=20, choices=PaymentMode.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    cash_received = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    change_given = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    payer_name = models.CharField(max_length=40, blank=True, default="")
    proof = models.ForeignKey(
        StoredImage, on_delete=models.SET_NULL, null=True, blank=True, related_name="payment_lines"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="invoice_payments_created",
    )
    # Step P2: sent by Record payment so a retry of the same attempt never adds a second line.
    idempotency_key = models.CharField(max_length=64, null=True, blank=True)

    class Meta:
        ordering = ("id",)
        constraints = [
            models.UniqueConstraint(
                fields=["invoice", "idempotency_key"], name="unique_payment_line_key"
            )
        ]

    def __str__(self) -> str:
        return f"{self.mode} {self.amount} on {self.invoice_id}"


class InvoiceLine(models.Model):
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="lines")
    # What this line is: an item sold (has a Sale), a charge/packing line that is not an item, or a
    # line the owner chose to leave out. Only "item" lines have a sell_item and a Sale.
    kind = models.CharField(
        max_length=10, choices=InvoiceLineKind.choices, default=InvoiceLineKind.ITEM
    )
    sell_item = models.ForeignKey(
        SellItem, on_delete=models.PROTECT, null=True, blank=True, related_name="invoice_lines"
    )
    # The item's name when the bill was made — a later rename never rewrites a printed bill.
    name = models.CharField(max_length=120)
    # Imported lines: the name exactly as printed on the bill.
    name_as_printed = models.CharField(max_length=120, blank=True, default="")
    # Null only on an imported line whose number was not read.
    quantity = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    rate = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    # As printed / entered (before any share of a bill discount).
    amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    # What was recorded as the sale: `amount` minus this line's share of the bill discount. Null for a
    # line that was not recorded.
    recorded_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    # This line's own Sale row (many Sale rows per item per date are allowed, so nothing is merged).
    sale = models.OneToOneField(
        Sale, on_delete=models.PROTECT, null=True, blank=True, related_name="invoice_line"
    )
    position = models.PositiveSmallIntegerField(default=0)
    # Step 90: the GST rate and SAC code this line was billed at (null on a customer bill).
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    sac_code = models.CharField(max_length=10, blank=True, default="")

    class Meta:
        ordering = ("position", "id")

    def __str__(self) -> str:
        return f"{self.quantity} x {self.name}"


class ImportStatus(models.TextChoices):
    QUEUED = "queued", "queued"
    READING = "reading", "reading"
    READY = "ready", "ready"
    FAILED = "failed", "failed"
    ABANDONED = "abandoned", "abandoned"
    CONFIRMED = "confirmed", "confirmed"


class InvoiceImport(models.Model):
    """One uploaded bill (from another billing system) being read by the AI worker (Step S4a). It
    only ever holds a DRAFT: nothing here posts a sale or creates an invoice, the owner confirms in a
    later step. The photo (images only) is a StoredImage in the private store; a PDF is read from a
    temp file that is deleted right after the job and is never kept."""

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="invoice_imports")
    status = models.CharField(
        max_length=10, choices=ImportStatus.choices, default=ImportStatus.QUEUED
    )
    # NOT_READABLE, DAILY_LIMIT, AI_UNAVAILABLE, AI_PROVIDER_ERROR, AI_SCHEMA_INVALID, TIMEOUT, ...
    error_code = models.CharField(max_length=40, blank=True, default="")
    # For NOT_READABLE: blurred / cropped / not_a_bill / nothing_found.
    error_reason = models.CharField(max_length=20, blank=True, default="")
    image = models.ForeignKey(
        StoredImage, on_delete=models.SET_NULL, null=True, blank=True, related_name="imports"
    )
    media_type = models.CharField(max_length=30, blank=True, default="")
    # sha256 of the ORIGINAL uploaded bytes (image or PDF).
    file_sha256 = models.CharField(max_length=64, db_index=True)
    # Sub-folder of settings.AI_TEMP_ROOT holding a PDF until the job ends; blank for an image.
    temp_dir = models.CharField(max_length=64, blank=True, default="")
    # AI_FAKE only: which canned bill reading to return.
    fixture = models.CharField(max_length=40, blank=True, default="")
    draft = models.JSONField(null=True, blank=True)
    model_used = models.CharField(max_length=60, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="invoice_imports"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    heartbeat = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    abandoned_at = models.DateTimeField(null=True, blank=True)
    # Set when the owner confirms: the invoice this bill became. The stored photo stays reachable
    # through it (invoices/<id>/bill-photo/).
    invoice = models.OneToOneField(
        Invoice, on_delete=models.SET_NULL, null=True, blank=True, related_name="invoice_import"
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-id")

    def __str__(self) -> str:
        return f"Invoice import {self.id} ({self.status}) for business {self.business_id}"


class AliasKind(models.TextChoices):
    ITEM = "item", "Item"
    NOT_ITEM = "not_item", "Not an item"


class SellItemAlias(models.Model):
    """A bill line name the owner has settled once, so the next import resolves it without asking:
    either "this name is that item you sell" or "this is not an item" (a parcel or service charge).
    Created only when the owner ticks "Remember this match" in the confirm step (Step S4c), never by
    the AI and never by matching. `normalized_alias` comes from normalize.normalize_name."""

    business = models.ForeignKey(
        Business, on_delete=models.CASCADE, related_name="sell_item_aliases"
    )
    normalized_alias = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=AliasKind.choices)
    sell_item = models.ForeignKey(
        SellItem, on_delete=models.CASCADE, null=True, blank=True, related_name="aliases"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["business", "normalized_alias"], name="unique_sell_item_alias"
            )
        ]

    def __str__(self) -> str:
        return f"{self.normalized_alias} -> {self.kind}"
