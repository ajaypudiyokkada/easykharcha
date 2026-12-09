"""Paying an invoice. Paid/Unpaid is a label on the invoice; it never touches sales or stock maths
(those read Sale rows, which payment never writes).

Step P1: a paid invoice has payment LINES (InvoicePayment): one or more, each with a mode, the amount
it pays of the bill, and optionally who paid and (cash) how much was handed over. The lines add up to
the invoice total exactly. A tip may ride along; it is never part of the total, the tax, the numbering
or the printed bill. The old single mode is still accepted as a body (`{"mode", "proof_id"}`: one line
for the whole total), so older clients keep working. The legacy `Invoice.payment_mode` and
`Invoice.proof` columns are no longer written.

A proof photo is optional for upi/card/bank transfer (required on every such line when the Owner turns
on require_payment_proof) and never sent for cash. It is uploaded first (POST payment-proofs/, stored
unattached) and then claimed here, inside the same transaction that marks the invoice paid, so a
failed save claims nothing."""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from audit.log import log_action
from businesses.models import Business

from .exceptions import InvoicePaymentConflict, InvoiceValidationError
from .models import (
    Invoice,
    InvoicePayment,
    InvoiceStatus,
    PaymentMode,
    PaymentStatus,
    StoredImage,
    StoredImageKind,
)

_BAD_PROOF = "This proof photo can't be used. Please upload it again."
PAYER_MAX = 40
TWO = Decimal("0.01")
ZERO = Decimal("0")


def _proof_queryset(business: Business):
    return StoredImage.objects.filter(
        business=business,
        kind=StoredImageKind.PAYMENT_PROOF,
        attached=False,
        removed_at__isnull=True,
    )


def _money(raw) -> Decimal | None:
    """A non-negative amount with at most two decimals, or None when it is not one."""
    try:
        value = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError):
        return None
    if not value.is_finite() or value < 0 or value != value.quantize(TWO, rounding=ROUND_HALF_UP):
        return None
    return value.quantize(TWO)


def parse_mode(raw) -> tuple[str | None, dict]:
    """Just the mode of the old single-mode body, for callers that need it before anything else."""
    if not isinstance(raw, dict):
        return None, {"payment_mode": "Choose how the customer paid."}
    mode = str(raw.get("mode") or "").strip()
    if mode not in PaymentMode.values:
        return None, {"payment_mode": "Choose how the customer paid."}
    return mode, {}


def _parse_line(business: Business, raw, number: int, many: bool, errors: dict) -> dict | None:
    """One payment line. Messages carry "Payment 2:" when there is more than one line."""
    prefix = f"Payment {number}: " if many else ""

    def fail(key: str, message: str) -> None:
        errors.setdefault(key, prefix + message)

    if not isinstance(raw, dict):
        fail("payment_mode", "Choose how the customer paid.")
        return None
    mode = str(raw.get("mode") or "").strip()
    if mode not in PaymentMode.values:
        fail("payment_mode", "Choose how the customer paid.")
        return None
    legacy = "amount" not in raw
    amount = None
    if not legacy:
        amount = _money(raw.get("amount"))
        if amount is None or amount <= 0:
            fail("amount", "Enter the amount for the bill.")
            return None
    payer = str(raw.get("payer_name") or "").strip()
    if len(payer) > PAYER_MAX:
        fail("payer_name", f"The name can be up to {PAYER_MAX} characters.")
        return None

    received = None
    if raw.get("cash_received") not in (None, ""):
        if mode != PaymentMode.CASH:
            fail("cash_received", "Only a cash payment has cash received.")
            return None
        received = _money(raw.get("cash_received"))
        if received is None:
            fail("cash_received", "Enter the cash received.")
            return None
        if amount is not None and received < amount:
            fail("cash_received", "Cash received can't be less than the amount.")
            return None

    proof_id = raw.get("proof_id")
    has_proof = proof_id not in (None, "")
    proof_pk = None
    if mode == PaymentMode.CASH:
        if has_proof:
            fail("proof_id", "Cash payments do not need a proof photo.")
            return None
    elif not has_proof:
        if business.settings.require_payment_proof:
            fail("proof_id", "Add a photo of the payment proof.")
            return None
    else:
        try:
            proof_pk = int(proof_id)
        except (TypeError, ValueError):
            fail("proof_id", _BAD_PROOF)
            return None
        if not _proof_queryset(business).filter(id=proof_pk).exists():
            fail("proof_id", _BAD_PROOF)
            return None
    return {
        "mode": mode,
        "amount": amount,
        "cash_received": received,
        "payer_name": payer,
        "proof_id": proof_pk,
    }


def _parse_tip(raw, errors: dict) -> dict | None:
    if raw in (None, ""):
        return None
    if not isinstance(raw, dict):
        errors.setdefault("tip", "Enter the tip amount.")
        return None
    amount = _money(raw.get("amount") if raw.get("amount") not in (None, "") else "0")
    if amount is None:
        errors.setdefault("tip", "Enter the tip amount.")
        return None
    if amount == 0:
        return None
    mode = str(raw.get("mode") or "").strip()
    if mode not in PaymentMode.values:
        errors.setdefault("tip", "Choose how the tip was paid.")
        return None
    return {"amount": amount, "mode": mode}


def parse_payment(business: Business, raw) -> tuple[dict | None, dict]:
    """Returns ({"lines": [...], "tip": {...} | None}, {}) or (None, field_errors). `raw` None means
    "no payment" and is not an error here (the caller decides what that means). The new body is
    {"lines": [{mode, amount, cash_received?, payer_name?, proof_id?}], "tip": {amount, mode}?}; the
    old {"mode", "proof_id"} is one line for the whole total (amount None until the total is known)."""
    if raw is None:
        return None, {}
    if not isinstance(raw, dict):
        return None, {"payment_mode": "Choose how the customer paid."}
    errors: dict = {}
    if "lines" in raw:
        rows = raw.get("lines")
        if not isinstance(rows, list) or not rows:
            return None, {"payments": "Add at least one payment."}
        if len(rows) > 12:
            return None, {"payments": "That is too many payments for one bill."}
    else:
        rows = [raw]
    lines = []
    for index, row in enumerate(rows, start=1):
        line = _parse_line(business, row, index, len(rows) > 1, errors)
        if line is not None:
            lines.append(line)
    tip = _parse_tip(raw.get("tip"), errors) if "lines" in raw else None
    proofs = [line["proof_id"] for line in lines if line["proof_id"]]
    if len(proofs) != len(set(proofs)):
        errors.setdefault("proof_id", "Each payment needs its own proof photo.")
    if errors:
        return None, errors
    return {"lines": lines, "tip": tip}, {}


def claim_proof(business: Business, proof_id: int) -> StoredImage:
    """Locks and attaches the proof. Call inside transaction.atomic(); raises (rolling the whole
    save back) if it was used or removed since it was checked."""
    proof = _proof_queryset(business).select_for_update().filter(id=proof_id).first()
    if proof is None:
        raise InvoiceValidationError({"proof_id": _BAD_PROOF})
    proof.attached = True
    proof.save(update_fields=["attached"])
    return proof


def paid_fields(business: Business, user, payment: dict) -> dict:
    """The Invoice field values for a paid invoice. (The mode, amounts and proofs live on the payment
    lines: see `write_payment_lines`.)"""
    return {
        "payment_status": PaymentStatus.PAID,
        "paid_at": timezone.now(),
        "paid_by": user,
    }


def write_payment_lines(*, invoice: Invoice, business: Business, user, payment: dict) -> None:
    """Creates the lines (and the tip) for a paid invoice. Call inside the transaction that creates
    or pays the invoice: a refusal rolls everything back. The lines must add up to the total exactly."""
    lines = payment["lines"]
    amounts = [line["amount"] if line["amount"] is not None else invoice.total for line in lines]
    if sum(amounts, ZERO) != invoice.total:
        raise InvoiceValidationError(
            {"payments": f"The payments must add up to the bill total of ₹{invoice.total}."}
        )
    for line, amount in zip(lines, amounts, strict=True):
        proof = claim_proof(business, line["proof_id"]) if line["proof_id"] else None
        received = line["cash_received"]
        change = max(received - amount, ZERO) if received is not None else ZERO
        InvoicePayment.objects.create(
            invoice=invoice,
            mode=line["mode"],
            amount=amount,
            cash_received=received,
            change_given=change,
            payer_name=line["payer_name"],
            proof=proof,
            created_by=user,
        )
    tip = payment.get("tip")
    if tip:
        invoice.tip_amount = tip["amount"]
        invoice.tip_mode = tip["mode"]
        invoice.save(update_fields=["tip_amount", "tip_mode"])


def derived_mode(invoice: Invoice) -> str:
    """The one mode when every line used the same, "split" when they differ, "" with no lines."""
    modes = {p.mode for p in invoice.payments.all()}
    if not modes:
        return ""
    return next(iter(modes)) if len(modes) == 1 else "split"


def first_proof(invoice: Invoice) -> StoredImage | None:
    """The first payment line's proof photo, for the single-proof parts of the app."""
    for line in invoice.payments.all():
        if line.proof_id is not None:
            return line.proof
    return None


def log_paid(*, user, invoice: Invoice) -> None:
    log_action(
        user=user,
        action="invoice.paid",
        business=invoice.business,
        invoice_id=invoice.id,
        number=invoice.number,
        mode=derived_mode(invoice),
        lines=invoice.payments.count(),
        tip=str(invoice.tip_amount),
    )


def mark_paid(*, invoice: Invoice, user, raw) -> tuple[Invoice, bool]:
    """Returns (invoice, changed). Already paid the same single way: unchanged. Paid a different way:
    409. A void invoice can't be marked paid."""
    legacy = isinstance(raw, dict) and "lines" not in raw
    if legacy:
        mode, errors = parse_mode(raw)
        if errors:
            raise InvoiceValidationError(errors)
    business = invoice.business
    with transaction.atomic():
        locked = Invoice.objects.select_for_update().get(id=invoice.id)
        if locked.status == InvoiceStatus.VOID:
            raise InvoiceValidationError({"status": "A void invoice can't be marked paid."})
        if locked.payment_status == PaymentStatus.PAID:
            if legacy and derived_mode(locked) == mode:
                return locked, False
            raise InvoicePaymentConflict()
        payment, errors = parse_payment(business, raw)
        if errors or payment is None:
            raise InvoiceValidationError(
                errors or {"payment_mode": "Choose how the customer paid."}
            )
        for field, value in paid_fields(business, user, payment).items():
            setattr(locked, field, value)
        locked.save(update_fields=["payment_status", "paid_at", "paid_by"])
        write_payment_lines(invoice=locked, business=business, user=user, payment=payment)
    log_paid(user=user, invoice=locked)
    return locked, True


def mark_unpaid(*, invoice: Invoice, user) -> tuple[Invoice, bool]:
    """Owner correcting a mistake. The old proof images are NOT deleted: they stay (still counted as
    attached) until the retention period ends, as an audit trail. The payment lines and the tip go."""
    with transaction.atomic():
        locked = Invoice.objects.select_for_update().get(id=invoice.id)
        if locked.status == InvoiceStatus.VOID:
            raise InvoiceValidationError({"status": "A void invoice's payment can't be changed."})
        if locked.payment_status == PaymentStatus.UNPAID:
            return locked, False
        old_mode = derived_mode(locked)
        old_proof_ids = [p.proof_id for p in locked.payments.all() if p.proof_id]
        locked.payments.all().delete()
        locked.payment_status = PaymentStatus.UNPAID
        locked.payment_mode = ""
        locked.paid_at = None
        locked.paid_by = None
        locked.proof = None
        locked.tip_amount = ZERO
        locked.tip_mode = ""
        locked.save(
            update_fields=[
                "payment_status",
                "payment_mode",
                "paid_at",
                "paid_by",
                "proof",
                "tip_amount",
                "tip_mode",
            ]
        )
    log_action(
        user=user,
        action="invoice.unpaid",
        business=locked.business,
        invoice_id=locked.id,
        number=locked.number,
        old_mode=old_mode,
        old_proof_ids=old_proof_ids,
    )
    return locked, True


def attach_proof(*, invoice: Invoice, user, proof_id) -> Invoice:
    """Step 95: add the proof photo to a paid invoice's first non-cash line that has none yet. Same
    proof rules as everywhere else (the photo must be an unattached, unexpired upload of this
    business)."""
    business = invoice.business
    with transaction.atomic():
        locked = Invoice.objects.select_for_update().get(id=invoice.id)
        if locked.status == InvoiceStatus.VOID:
            raise InvoiceValidationError({"status": "A void invoice can't take a proof photo."})
        if locked.payment_status != PaymentStatus.PAID:
            raise InvoiceValidationError({"status": "Mark the invoice as paid first."})
        non_cash = locked.payments.exclude(mode=PaymentMode.CASH)
        if not non_cash.exists():
            raise InvoiceValidationError({"proof_id": "Cash payments do not need a proof photo."})
        line = non_cash.filter(proof__isnull=True).order_by("id").first()
        if line is None:
            raise InvoiceValidationError({"proof_id": "This invoice already has a proof photo."})
        if proof_id in (None, ""):
            raise InvoiceValidationError({"proof_id": "Add a photo of the payment proof."})
        try:
            proof_pk = int(proof_id)
        except (TypeError, ValueError):
            raise InvoiceValidationError({"proof_id": _BAD_PROOF}) from None
        line.proof = claim_proof(business, proof_pk)
        line.save(update_fields=["proof"])
    log_action(
        user=user,
        action="invoice.proof_attached",
        business=business,
        invoice_id=locked.id,
        number=locked.number,
        proof_id=line.proof_id,
    )
    return locked
