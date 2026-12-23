from datetime import timedelta
from decimal import Decimal

from rest_framework import serializers

from accounts.contact import MOBILE_MESSAGE, clean_mobile
from businesses.gst import GSTIN_MESSAGE, clean_gstin, state_code_of
from orders.info import order_info
from sales.service import business_today

from .models import Invoice, InvoiceLine, InvoicePayment
from .payment import balance_due, derived_mode, first_proof, paid_total

ZERO = Decimal("0")
MIN_QUANTITY = Decimal("0.001")
OLD_DATE_DAYS = 7


def normalise_indian_mobile(raw: str) -> str:
    """'98765 43210', '+91 98765-43210', '919876543210' and '09876543210' all become
    '+919876543210'. Anything else is rejected. The rule itself is accounts/contact.py's."""
    digits = clean_mobile(raw)
    if digits is None:
        raise serializers.ValidationError(MOBILE_MESSAGE)
    return f"+91{digits}"


class InvoiceLineInputSerializer(serializers.Serializer):
    """Format checks only; that the item belongs to this business and is active is checked in
    service.py. `rate` defaults to the item's selling price. `amount`, if sent, must equal
    quantity x rate (within 0.01): the server always computes it."""

    sell_item = serializers.IntegerField()
    quantity = serializers.DecimalField(max_digits=10, decimal_places=3, min_value=MIN_QUANTITY)
    rate = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False, allow_null=True, min_value=ZERO
    )
    amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True, min_value=ZERO
    )


class InvoiceCreateSerializer(serializers.Serializer):
    sale_date = serializers.DateField()
    customer_name = serializers.CharField(max_length=80, required=False, allow_blank=True)
    customer_phone = serializers.CharField(required=False, allow_blank=True, max_length=40)
    idempotency_key = serializers.CharField(max_length=64, required=False, allow_blank=True)
    # Optional client-side totals, only ever checked against the server's own (never trusted).
    subtotal = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True
    )
    tax_amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True
    )
    total = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True
    )

    def validate_customer_phone(self, value):
        value = value.strip()
        return normalise_indian_mobile(value) if value else ""


class InvoiceLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = InvoiceLine
        fields = (
            "id",
            "kind",
            "sell_item",
            "name",
            "name_as_printed",
            "quantity",
            "rate",
            "amount",
            "recorded_amount",
            "gst_rate",
            "sac_code",
            "sale",
        )


class InvoicePaymentSerializer(serializers.ModelSerializer):
    proof_available = serializers.SerializerMethodField()

    class Meta:
        model = InvoicePayment
        fields = (
            "id",
            "mode",
            "amount",
            "cash_received",
            "change_given",
            "payer_name",
            "created_at",
            "proof_available",
        )

    def get_proof_available(self, obj) -> bool:
        return obj.proof_id is not None and obj.proof.removed_at is None


class InvoiceSerializer(serializers.ModelSerializer):
    lines = InvoiceLineSerializer(many=True, read_only=True)
    payments = InvoicePaymentSerializer(many=True, read_only=True)
    payment_mode = serializers.SerializerMethodField()
    tab_info = serializers.SerializerMethodField()
    paid_total = serializers.SerializerMethodField()
    balance_due = serializers.SerializerMethodField()
    date_is_old = serializers.SerializerMethodField()
    proof_available = serializers.SerializerMethodField()
    proof_removed = serializers.SerializerMethodField()
    proof_already_used = serializers.SerializerMethodField()
    lines_recorded = serializers.SerializerMethodField()
    lines_total = serializers.SerializerMethodField()
    bill_photo_available = serializers.SerializerMethodField()
    bill_photo_removed = serializers.SerializerMethodField()
    order_id = serializers.SerializerMethodField()
    order_label = serializers.SerializerMethodField()
    tokens = serializers.SerializerMethodField()

    class Meta:
        model = Invoice
        fields = (
            "id",
            "number",
            "source",
            "status",
            "sale_date",
            "date_is_old",
            "customer_name",
            "customer_phone",
            "subtotal",
            "tax_rate",
            "tax_amount",
            "total",
            "created_at",
            "voided_at",
            "void_reason",
            "payment_status",
            "payment_mode",
            "tab_info",
            "payments",
            "paid_total",
            "balance_due",
            "tip_amount",
            "tip_mode",
            "paid_at",
            "proof_available",
            "proof_removed",
            "proof_already_used",
            "bill_number_printed",
            "bill_date_printed",
            "bill_date",
            "partly_recorded",
            "lines_recorded",
            "lines_total",
            "printed_items_total",
            "discount_total",
            "tax_lines",
            "round_off",
            "document_type",
            "gst_number",
            "seller_name",
            "seller_gstin",
            "seller_state_code",
            "seller_address",
            "tax_summary",
            "legal_note",
            "bill_photo_available",
            "bill_photo_removed",
            "order_id",
            "order_label",
            "tokens",
            "wa_status",
            "wa_error",
            "lines",
        )

    def get_order_id(self, obj):
        """Step 2: the order behind this invoice, or null (also for order_label and tokens)."""
        return order_info(obj)["order_id"]

    def get_order_label(self, obj):
        return order_info(obj)["order_label"]

    def get_tokens(self, obj) -> list:
        return order_info(obj)["tokens"]

    def get_lines_recorded(self, obj) -> int:
        """Lines that became a sale (kind item), out of lines_total."""
        return sum(1 for line in obj.lines.all() if line.kind == "item")

    def get_lines_total(self, obj) -> int:
        return len(obj.lines.all())

    def _import_image(self, obj):
        record = getattr(obj, "invoice_import", None)
        return record.image if record is not None else None

    def get_bill_photo_available(self, obj) -> bool:
        image = self._import_image(obj)
        return image is not None and image.removed_at is None

    def get_bill_photo_removed(self, obj) -> bool:
        image = self._import_image(obj)
        return image is not None and image.removed_at is not None

    def get_proof_available(self, obj) -> bool:
        """The proof image is still stored."""
        proof = first_proof(obj)
        return proof is not None and proof.removed_at is None

    def get_proof_removed(self, obj) -> bool:
        """There was a proof, but the retention period ended and it was purged."""
        proof = first_proof(obj)
        return proof is not None and proof.removed_at is not None

    def get_tab_info(self, obj):
        """Guest tabs: which tab this bill is on, and (once paid through it) when it was settled."""
        if not obj.tab_id:
            return None
        tab = obj.tab
        settled = None
        if obj.payment_status == "paid":
            last = obj.tab_allocations.order_by("-id").select_related("tab_payment").first()
            if last:
                settled = last.tab_payment.created_at.date().isoformat()
        return {
            "id": tab.id,
            "number": tab.number,
            "guest_name": tab.guest.name,
            "room_ref": tab.guest.room_ref,
            "settled_on": settled,
        }

    def get_paid_total(self, obj) -> str:
        return str(paid_total(obj).quantize(Decimal("0.01")))

    def get_balance_due(self, obj) -> str:
        """Total minus the payment lines (0 for a void invoice)."""
        return str(balance_due(obj).quantize(Decimal("0.01")))

    def get_payment_mode(self, obj) -> str:
        """Derived from the payment lines: the one mode, "split" when they differ, "" when unpaid."""
        return derived_mode(obj)

    def get_proof_already_used(self, obj) -> bool:
        """Warning only: the same photo (by hash of the original upload) is attached to another
        invoice of this business. Never blocks anything."""
        proof = first_proof(obj)
        if proof is None:
            return False
        return (
            InvoicePayment.objects.filter(
                invoice__business_id=obj.business_id, proof__sha256=proof.sha256
            )
            .exclude(invoice_id=obj.id)
            .exists()
        )

    def get_date_is_old(self, obj) -> bool:
        """True when the bill is dated more than 7 days back (still allowed; a nudge to double-check)."""
        return obj.sale_date < business_today(obj.business) - timedelta(days=OLD_DATE_DAYS)


GST_FIELDS = (
    "gst_enabled",
    "gst_registered_name",
    "gst_composition",
    "gst_specified_premises",
    "gst_state_code",
)


class InvoiceSettingsSerializer(serializers.Serializer):
    def validate_bill_gstin(self, value):
        value = value.strip().upper()
        # A GSTIN already saved (older free text) is left alone until it is changed.
        current = getattr(self.context.get("current"), "bill_gstin", None)
        if not value or value == current:
            return value
        cleaned = clean_gstin(value)
        if cleaned is None:
            raise serializers.ValidationError(GSTIN_MESSAGE)
        return cleaned

    def validate(self, attrs):
        current = self.context.get("current")

        def merged(name):
            if name in attrs:
                return attrs[name]
            return getattr(current, name, "" if name != "gst_enabled" else False)

        if "bill_gstin" in attrs:
            attrs["gst_state_code"] = (
                state_code_of(attrs["bill_gstin"])
                if attrs["bill_gstin"] and clean_gstin(attrs["bill_gstin"])
                else ""
            )
        if merged("gst_enabled"):
            errors = {}
            if clean_gstin(merged("bill_gstin")) is None:
                errors["bill_gstin"] = GSTIN_MESSAGE
            if not str(merged("gst_registered_name") or "").strip():
                errors["gst_registered_name"] = "Enter the registered business name"
            if errors:
                raise serializers.ValidationError(errors)
            attrs["gst_state_code"] = state_code_of(clean_gstin(merged("bill_gstin")))
        return attrs

    gst_enabled = serializers.BooleanField()
    gst_registered_name = serializers.CharField(max_length=120, allow_blank=True)
    gst_composition = serializers.BooleanField()
    gst_specified_premises = serializers.BooleanField()
    gst_state_code = serializers.CharField(read_only=True)

    def validate_bill_phone(self, value):
        value = value.strip()
        # A phone already saved keeps working untouched; only a CHANGED value goes through the rule.
        if not value or value == self.context.get("current_bill_phone"):
            return value
        digits = clean_mobile(value)
        if digits is None:
            raise serializers.ValidationError(MOBILE_MESSAGE)
        return digits

    invoice_tax_enabled = serializers.BooleanField()
    invoice_tax_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=ZERO, max_value=Decimal("100")
    )
    bill_address = serializers.CharField(max_length=240, allow_blank=True)
    bill_phone = serializers.CharField(max_length=40, allow_blank=True)
    bill_gstin = serializers.CharField(max_length=20, allow_blank=True)
    require_payment_proof = serializers.BooleanField()
    kitchen_slip_size = serializers.ChoiceField(choices=["58", "80"])
    bill_print_size = serializers.ChoiceField(choices=["58", "80", "a5", "a4"])
    auto_print_token = serializers.BooleanField()
