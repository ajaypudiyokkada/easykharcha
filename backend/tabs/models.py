"""Guest tabs: pay-later bills for homestay / resort guests, settled later in one or more payments.

A guest has at most one open tab. Bills saved on a tab are ordinary invoices (`Invoice.tab`), unpaid
until a tab payment is allocated to them, oldest first, as ordinary `InvoicePayment` lines — so the
invoice balance, status and the day's collections by mode all keep working unchanged."""

from django.conf import settings
from django.db import models

from businesses.models import Business
from invoices.models import Invoice, PaymentMode, StoredImage


class Guest(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="guests")
    name = models.CharField(max_length=120)
    mobile = models.CharField(max_length=15, blank=True, default="")
    room_ref = models.CharField(max_length=40, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return self.name


class TabStatus(models.TextChoices):
    OPEN = "open", "Open"
    CLOSED = "closed", "Closed"


class Tab(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="tabs")
    guest = models.ForeignKey(Guest, on_delete=models.PROTECT, related_name="tabs")
    sequence_no = models.PositiveIntegerField()
    number = models.CharField(max_length=20)  # TAB-0001, per business
    status = models.CharField(max_length=10, choices=TabStatus.choices, default=TabStatus.OPEN)
    opened_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("opened_at", "id")
        constraints = [
            models.UniqueConstraint(fields=["business", "number"], name="unique_tab_number"),
            models.UniqueConstraint(
                fields=["guest"],
                condition=models.Q(status="open"),
                name="one_open_tab_per_guest",
            ),
        ]

    def __str__(self) -> str:
        return self.number


class TabPayment(models.Model):
    tab = models.ForeignKey(Tab, on_delete=models.CASCADE, related_name="payments")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    mode = models.CharField(max_length=20, choices=PaymentMode.choices)
    reference = models.CharField(max_length=60, blank=True, default="")
    proof = models.ForeignKey(
        StoredImage, on_delete=models.SET_NULL, null=True, blank=True, related_name="tab_payments"
    )
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("created_at", "id")


class TabPaymentAllocation(models.Model):
    tab_payment = models.ForeignKey(
        TabPayment, on_delete=models.CASCADE, related_name="allocations"
    )
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="tab_allocations")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
