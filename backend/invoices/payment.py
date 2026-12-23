"""Paying an invoice. Paid/Unpaid is a label on the invoice; it never touches sales or stock maths
(those read Sale rows, which payment never writes).

Step P1: a paid invoice has payment LINES (InvoicePayment): one or more, each with a mode, the amount
it pays of the bill, and optionally who paid and (cash) how much was handed over. Step P2: the lines may
add up to LESS than the total (Part paid: the rest is a balance due, which needs the customer's name
and phone) and never to more; more lines can be added later with `record_payment`. Fully paid means
the lines equal the total. A tip may ride along; it is never part of the total, the tax, the numbering
or the printed bill. The old single mode is still accepted as a body (`{"mode", "proof_id"}`: one line
for the whole total), so older clients keep working. The legacy `Invoice.payment_mode` and
`Invoice.proof` columns are no longer written.

A proof photo is optional for upi/card/bank transfer (required on every such line when the Owner turns
on require_payment_proof) and never sent for cash. It is uploaded first (POST payment-proofs/, stored
unattached) and then claimed here, inside the same transaction that marks the invoice paid, so a
failed save claims nothing."""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.utils import timezone

from audit.log import log_action
from businesses.models import Business
from whatsapp.service import queue_bill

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
        # "Received" is what was handed over or paid on this line. Any extra over the amount is change
        # given back in cash from the drawer, whatever the mode (a UPI line may be paid 700 for a 635
        # bill: received 700, amount 635, change 65).
        received = _money(raw.get("cash_received"))
        if received is None:
            fail("cash_received", "Enter the amount received.")
            return None
        if amount is not None and received < amount:
            fail("cash_received", "The amount received can't be less than the amount.")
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


def paid_total(invoice: Invoice) -> Decimal:
    return sum((p.amount for p in invoice.payments.all()), ZERO)


def balance_due(invoice: Invoice) -> Decimal:
    """What is still owed. A void invoice owes nothing (its lines are kept for the record)."""
    if invoice.status == InvoiceStatus.VOID:
        return ZERO
    return max(invoice.total - paid_total(invoice), ZERO)


def _set_status_from_lines(invoice: Invoice, user) -> None:
    """Paid when the lines equal the total, Part paid when they are less (and there is at least
    one), Unpaid when there are none. Saves the status fields."""
    paid = paid_total(invoice)
    invoice.amount_paid = paid
    if paid >= invoice.total:
        invoice.payment_status = PaymentStatus.PAID
        if invoice.paid_at is None:
            invoice.paid_at = timezone.now()
            invoice.paid_by = user
    elif paid > ZERO:
        invoice.payment_status = PaymentStatus.PART_PAID
        invoice.paid_at = None
        invoice.paid_by = None
    else:
        # A bill on a guest's tab with nothing paid yet is "On tab", not plain unpaid.
        invoice.payment_status = PaymentStatus.ON_TAB if invoice.tab_id else PaymentStatus.UNPAID
        invoice.paid_at = None
        invoice.paid_by = None
    invoice.save(update_fields=["payment_status", "paid_at", "paid_by", "amount_paid"])


def _check_balance_needs_customer(invoice: Invoice) -> None:
    missing = {}
    if not invoice.customer_name.strip():
        missing["customer_name"] = "Add the customer's name for a balance due."
    if not invoice.customer_phone:
        missing["customer_phone"] = "Add the customer's phone for a balance due."
    if missing:
        raise InvoiceValidationError(missing)


def write_payment_lines(
    *, invoice: Invoice, business: Business, user, payment: dict, allow_balance: bool = True
) -> None:
    """Creates the lines (and the tip) for a new invoice. Call inside the transaction that creates
    the invoice: a refusal rolls everything back. The lines may be less than the total (a balance due,
    which needs the customer's name and phone) but never more. A prepaid order passes
    `allow_balance=False`: it must be paid in full."""
    lines = payment["lines"]
    amounts = [line["amount"] if line["amount"] is not None else invoice.total for line in lines]
    paid = sum(amounts, ZERO)
    if paid > invoice.total:
        raise InvoiceValidationError(
            {"payments": f"The payments can't be more than the bill total of ₹{invoice.total}."}
        )
    if paid < invoice.total:
        if not allow_balance:
            raise InvoiceValidationError(
                {"payments": f"The payments must add up to the bill total of ₹{invoice.total}."}
            )
        _check_balance_needs_customer(invoice)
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
    _set_status_from_lines(invoice, user)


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


def refuse_if_on_tab(invoice: Invoice) -> None:
    """A bill that sits on a guest's tab is paid through the tab, never on its own."""
    if invoice.tab_id and invoice.payment_status != PaymentStatus.PAID:
        raise InvoiceValidationError({"tab": "This bill is part of a tab. Pay it from the tab."})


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
        refuse_if_on_tab(locked)
        if locked.payment_status == PaymentStatus.PAID:
            if legacy and derived_mode(locked) == mode:
                return locked, False
            raise InvoicePaymentConflict()
        if locked.payment_status == PaymentStatus.PART_PAID:
            # The old one-tap "mark as paid" settles what is still owed, with the chosen mode.
            if not legacy:
                raise InvoicePaymentConflict()
            line = {
                "mode": mode,
                "amount": str(balance_due(locked)),
                "proof_id": raw.get("proof_id"),
            }
            _append_line(locked, business, user, {"lines": [line]}, key=None)
            log_paid(user=user, invoice=locked)
            return locked, True
        payment, errors = parse_payment(business, raw)
        if errors or payment is None:
            raise InvoiceValidationError(
                errors or {"payment_mode": "Choose how the customer paid."}
            )
        for field, value in paid_fields(business, user, payment).items():
            setattr(locked, field, value)
        locked.save(update_fields=["payment_status", "paid_at", "paid_by"])
        # "Mark as paid" settles the whole bill; part payments go through Record payment.
        write_payment_lines(
            invoice=locked, business=business, user=user, payment=payment, allow_balance=False
        )
    log_paid(user=user, invoice=locked)
    queue_bill(locked)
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
        if locked.payment_status == PaymentStatus.UNPAID:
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


def _append_line(invoice: Invoice, business: Business, user, raw: dict, key: str | None) -> None:
    """Adds ONE payment line to an existing invoice (call inside a transaction with the invoice
    locked). It can't be more than the balance due; the status follows the lines."""
    payment, errors = parse_payment(business, raw)
    if errors or payment is None:
        raise InvoiceValidationError(errors or {"payments": "Add the payment details."})
    line = payment["lines"][0]
    balance = balance_due(invoice)
    if line["amount"] > balance:
        raise InvoiceValidationError(
            {"amount": f"The amount can't be more than the balance due of ₹{balance}."}
        )
    proof = claim_proof(business, line["proof_id"]) if line["proof_id"] else None
    received = line["cash_received"]
    InvoicePayment.objects.create(
        invoice=invoice,
        mode=line["mode"],
        amount=line["amount"],
        cash_received=received,
        change_given=max(received - line["amount"], ZERO) if received is not None else ZERO,
        payer_name=line["payer_name"],
        proof=proof,
        created_by=user,
        idempotency_key=key,
    )
    _set_status_from_lines(invoice, user)


def record_payment(*, invoice: Invoice, user, raw, key: str | None = None) -> tuple[Invoice, bool]:
    """Step P2: Record payment on an invoice that still has a balance. One line (the same rules as at
    creation: mode, amount, optional cash received, payer, proof), never more than the balance due.
    The same `key` twice adds the line once. Returns (invoice, added)."""
    if not isinstance(raw, dict):
        raise InvoiceValidationError({"payment_mode": "Choose how the customer paid."})
    business = invoice.business
    key = (key or "").strip() or None
    body = {"lines": [{k: v for k, v in raw.items() if k not in ("tip", "idempotency_key")}]}
    try:
        with transaction.atomic():
            locked = Invoice.objects.select_for_update().get(id=invoice.id)
            if key and InvoicePayment.objects.filter(invoice=locked, idempotency_key=key).exists():
                return locked, False
            if locked.status == InvoiceStatus.VOID:
                raise InvoiceValidationError({"status": "A void invoice can't take a payment."})
            refuse_if_on_tab(locked)
            if balance_due(locked) <= ZERO:
                raise InvoiceValidationError({"payments": "This invoice has no balance due."})
            _append_line(locked, business, user, body, key)
    except IntegrityError:
        # A second request with the same key won the race: the line is there once.
        again = Invoice.objects.get(id=invoice.id)
        if key and InvoicePayment.objects.filter(invoice=again, idempotency_key=key).exists():
            return again, False
        raise
    log_action(
        user=user,
        action="invoice.payment_recorded",
        business=business,
        invoice_id=locked.id,
        number=locked.number,
        status=locked.payment_status,
        balance_due=str(balance_due(locked)),
    )
    queue_bill(locked)
    return locked, True
