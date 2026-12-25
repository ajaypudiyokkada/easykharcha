from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models

hex_colour_validator = RegexValidator(
    r"^#[0-9A-Fa-f]{6}$", "Enter a 6-digit hex colour, e.g. #1F6F63."
)


# Only Growth and Pro are ever offered. "free" is kept as a plan key in businesses/plans.py only so
# old rows and migrations load; nothing can pick it.
PLAN_CHOICES = [("growth", "Growth"), ("pro", "Pro")]
BILLING_STATUS_CHOICES = [
    ("trial", "Trial"),
    ("pending_payment", "Pending payment"),
    ("paid", "Paid"),
    ("grace", "Grace (7 days)"),
    ("read_only", "Read-only"),
]
PRICE_TIER_CHOICES = [("launch", "Launch"), ("regular", "Regular")]


class OnboardingPath(models.TextChoices):
    QUICK = "quick", "Quick setup from menu"
    DIY = "diy", "Set up myself"


class BusinessType(models.TextChoices):
    RESTAURANT_CAFE = "restaurant_cafe", "Restaurant or cafe"
    CLOUD_KITCHEN = "cloud_kitchen", "Cloud kitchen"
    BAKERY_SWEETS = "bakery_sweets", "Bakery or sweets"
    TIFFIN_CATERING = "tiffin_catering", "Tiffin or catering"
    HOMESTAY = "homestay", "Homestay"
    SMALL_MANUFACTURING = "small_manufacturing", "Small manufacturing"
    HOME_BUSINESS = "home_business", "Home business"
    PACK_REPACK_SHOP = "pack_repack_shop", "Shop that packs or repacks"
    OTHER = "other", "Other"


class BusinessTypeOption(models.Model):
    """Step 89: the business types offered at signup, editable in the Django admin (no release needed).
    `active` = shown to new signups; inactive rows exist so existing businesses keep working."""

    key = models.SlugField(max_length=32, unique=True)
    label = models.CharField(max_length=80)
    active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=100)
    # Which ingredient / sector list the type uses (a key the app already knows).
    ingredient_template = models.CharField(max_length=32, default="restaurant_cafe")
    has_stay = models.BooleanField(default=False)
    notes = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self) -> str:
        return self.label


class GstTaxClass(models.TextChoices):
    FOOD = "food", "Food / restaurant service"
    STAY = "stay", "Accommodation"


class GstRule(models.Model):
    """Step 89: the GST rate table, editable in the Django admin so a rate change needs no release.
    Read by businesses/gst.py's resolve_gst_rate. Always confirm rates with an accountant."""

    business_type = models.CharField(
        max_length=32, blank=True, default="", help_text="Blank = applies to every business type."
    )
    tax_class = models.CharField(max_length=10, choices=GstTaxClass.choices)
    # Stay slabs, per night. Bounds are optional; each has an inclusive/exclusive switch.
    min_unit_rate = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    min_inclusive = models.BooleanField(default=True)
    max_unit_rate = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    max_inclusive = models.BooleanField(default=False)
    rate_percent = models.DecimalField(max_digits=5, decimal_places=2)
    itc_allowed = models.BooleanField(default=False, help_text="Information only.")
    sac_code = models.CharField(max_length=10, blank=True, default="")
    # Food only: used only when the business is flagged as a specified premises.
    requires_specified_premises = models.BooleanField(default=False)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    note = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["tax_class", "business_type", "min_unit_rate", "-effective_from"]

    def __str__(self) -> str:
        return f"{self.tax_class} {self.rate_percent}% ({self.business_type or 'all types'})"


class Business(models.Model):
    name = models.CharField(max_length=120)
    # Blank until the onboarding wizard's first step fills them in — Step F2 creates the Business
    # itself at signup, with only its name known yet.
    # A key of BusinessTypeOption (the admin-controlled list). No `choices` here: existing businesses
    # keep whatever type they have even when it is no longer offered at signup.
    business_type = models.CharField(max_length=32, blank=True, default="")
    city = models.CharField(max_length=120, blank=True, default="")
    pincode = models.CharField(max_length=6, blank=True)
    state = models.CharField(max_length=64, blank=True)
    country = models.CharField(max_length=2, default="IN")
    tagline = models.CharField(max_length=160, blank=True)
    primary_colour = models.CharField(
        max_length=7, default="#1F6F63", validators=[hex_colour_validator]
    )
    logo = models.ImageField(upload_to="business_logos/", blank=True, null=True)
    timezone = models.CharField(max_length=64, default="Asia/Kolkata")
    currency = models.CharField(max_length=8, default="INR")
    onboarding_step = models.PositiveSmallIntegerField(default=1)
    # A/B test of the landing page: "a" or "b" from the ?v= the signup link carried, else blank.
    signup_variant = models.CharField(max_length=1, blank=True, default="")
    # Pricing step 1 (businesses/plans.py). No payment yet: an admin sets these by hand; a new signup
    # gets a three-month GROWTH trial. plan_ends_at blank = no end.
    plan = models.CharField(max_length=10, choices=PLAN_CHOICES, default="growth")
    price_tier = models.CharField(max_length=10, choices=PRICE_TIER_CHOICES, default="launch")
    plan_started_at = models.DateTimeField(null=True, blank=True)
    plan_ends_at = models.DateTimeField(null=True, blank=True)
    is_trial = models.BooleanField(default=False)
    # Billing (businesses/billing.py). No payment gateway: sales collects payment and an admin marks the
    # business paid. trial/pending_payment end at plan_ends_at; paid ends at paid_until (blank = never).
    # After the end: grace for 7 days (everything works, a banner shows), then read_only.
    billing_status = models.CharField(
        max_length=16, choices=BILLING_STATUS_CHOICES, default="trial", db_index=True
    )
    paid_until = models.DateField(null=True, blank=True)
    payment_note = models.TextField(blank=True, default="")
    # When the trial or paid period actually ended (the moment grace started counting).
    period_ended_at = models.DateTimeField(null=True, blank=True)
    # Which plan the signup link asked about (?plan=growth|pro). Only a hint for sales.
    plan_interest = models.CharField(max_length=10, blank=True, default="")
    # Step O1: which way the owner chose at the "How do you want to set up?" fork (between steps 1
    # and 2, shown only for menuScanEnabled sectors) — "" until chosen, so a reload or "Save and
    # continue later" resumes at the fork itself rather than silently picking a path.
    onboarding_path = models.CharField(
        max_length=10, choices=OnboardingPath.choices, blank=True, default=""
    )
    onboarding_completed_at = models.DateTimeField(null=True, blank=True)
    # The Owner dismissed /home's "Finish setting up" card — recorded here, not on the device, so it
    # stays dismissed on another phone or after a reinstall too.
    checklist_dismissed_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="businesses_created"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("created_at",)

    def __str__(self) -> str:
        return self.name


class OrderMode(models.TextChoices):
    """default_order_mode: how New order starts. `ask` = the person chooses each time."""

    OPEN = "open", "Open"
    PREPAID = "prepaid", "Prepaid"
    ASK = "ask", "Ask"


class AccessRole(models.TextChoices):
    OWNER = "owner", "Owner"
    MANAGER = "manager", "Manager"
    HEAD_CHEF = "head_chef", "Head chef"
    HELPER = "helper", "Helper"
    SERVICE = "service", "Service staff"


TEAM_ROLES = frozenset(
    {AccessRole.MANAGER, AccessRole.HEAD_CHEF, AccessRole.HELPER, AccessRole.SERVICE}
)
PIN_ROLES = frozenset({AccessRole.HEAD_CHEF, AccessRole.HELPER, AccessRole.SERVICE})


class Access(models.Model):
    """A user's role on a business. Looked up fresh on every request — never cached in a token, so
    a role change (or removal) takes effect on the very next request."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="business_access"
    )
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="access")
    role = models.CharField(max_length=20, choices=AccessRole.choices, default=AccessRole.OWNER)
    created_at = models.DateTimeField(auto_now_add=True)
    # Step 1: granted by the Owner. Owner and Manager have the Kitchen board regardless.
    can_use_kitchen = models.BooleanField(default=False)
    # Open orders: lets this person (Service staff) cancel a sent item or order and bill and take
    # payment. Owner and Manager always can. Off by default.
    can_take_payment = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "business"], name="unique_user_business_access")
        ]

    def __str__(self) -> str:
        return f"{self.user_id} as {self.role} on {self.business_id}"


ONBOARDING_STEPS = range(1, 7)
SKIPPABLE_ONBOARDING_STEPS = frozenset(range(3, 7))


class OnboardingStepStatus(models.TextChoices):
    TODO = "todo", "To do"
    DONE = "done", "Done"
    SKIPPED = "skipped", "Skipped"


class OnboardingProgress(models.Model):
    """One row per wizard step (1-6) per business — created up front when the business is, so a
    status is always available for every step without special-casing "not started yet"."""

    business = models.ForeignKey(
        Business, on_delete=models.CASCADE, related_name="onboarding_progress"
    )
    step = models.PositiveSmallIntegerField()
    status = models.CharField(
        max_length=10, choices=OnboardingStepStatus.choices, default=OnboardingStepStatus.TODO
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("step",)
        constraints = [
            models.UniqueConstraint(fields=["business", "step"], name="unique_business_step")
        ]

    def __str__(self) -> str:
        return f"{self.business_id} step {self.step}: {self.status}"


class BusinessSettings(models.Model):
    """One row per business, created alongside it. Defaults and valid ranges live in
    settings.BUSINESS_SETTINGS_DEFAULTS / BUSINESS_SETTINGS_RANGES, not hardcoded here, so the
    report and the validation share one source of truth."""

    business = models.OneToOneField(Business, on_delete=models.CASCADE, related_name="settings")
    # Step 23b: the hour (0-12) the business day starts at — the business date of a count is the
    # local date of (count time minus this many hours), so a closing count just after midnight
    # still belongs to the previous business date for a business that runs past midnight.
    day_starts_hour = models.PositiveSmallIntegerField()
    # How late in the day (hour, 0-23) the opening stock count can still be logged.
    count_deadline_hour = models.PositiveSmallIntegerField()
    # Same, for the closing stock count (default 20, meaning 8 PM).
    closing_count_hour = models.PositiveSmallIntegerField()
    target_cost_pct = models.DecimalField(max_digits=5, decimal_places=2)
    wastage_alert_pct = models.DecimalField(max_digits=5, decimal_places=2)
    rate_creep_pct = models.DecimalField(max_digits=5, decimal_places=2)
    # Step 14: how far used_since_last_count may diverge from sales-expected usage (as a % of
    # expected_used) before a stock gap line is flagged in count review.
    gap_alert_pct = models.DecimalField(max_digits=5, decimal_places=2)
    # Step 18: how many days ahead of an estimated expiry date alerts/service.py's expiry_soon alert
    # starts warning (0 days or past = danger instead).
    expiry_warn_days = models.PositiveSmallIntegerField()
    # Customer bills (invoices app) — a simple flat tax rate ADDED ON TOP of prices, off by default.
    # Address/phone/GSTIN are optional text printed on the bill; none is validated or used in maths.
    invoice_tax_enabled = models.BooleanField(default=False)
    invoice_tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    bill_address = models.CharField(max_length=240, blank=True, default="")
    bill_phone = models.CharField(max_length=20, blank=True, default="")
    # Step 89: the GST profile. `bill_gstin` above IS the business's GSTIN (reused, not duplicated).
    gst_enabled = models.BooleanField(default=False)
    gst_registered_name = models.CharField(max_length=120, blank=True, default="")
    gst_state_code = models.CharField(max_length=2, blank=True, default="")
    gst_composition = models.BooleanField(default=False)
    gst_specified_premises = models.BooleanField(default=False)
    bill_gstin = models.CharField(max_length=20, blank=True, default="")
    # Step 93: Owner-only. Off = a proof photo is optional for upi/card/bank transfer; on = required.
    require_payment_proof = models.BooleanField(default=False)
    # Step 1 (Orders and Kitchen Tokens add-on). Both switches off = the add-on does nothing.
    # Step F2: the Owner's order for the menu's category names (the free-text `group`). Names not
    # listed go after these, A to Z, with Other last. Not part of the settings endpoint.
    menu_group_order = models.JSONField(default=list, blank=True)
    kitchen_tokens_enabled = models.BooleanField(default=False)
    open_orders_enabled = models.BooleanField(default=False)
    default_order_mode = models.CharField(
        max_length=10, choices=OrderMode.choices, default=OrderMode.PREPAID
    )
    show_token_on_bill = models.BooleanField(default=True)
    # Guest tabs (homestays, resorts): pay-later bills on a guest's tab. Off hides everything.
    guest_tabs_enabled = models.BooleanField(default=False)
    # Send each bill to the customer's WhatsApp automatically (Meta Cloud API), when a phone was given.
    whatsapp_auto_bills = models.BooleanField(default=False)
    # Step F3: print sizes. The Kitchen slip prints on a 58 or 80 mm roll; the Bill on a roll or on A5/A4.
    kitchen_slip_size = models.CharField(
        max_length=4, choices=[("58", "58 mm"), ("80", "80 mm")], default="80"
    )
    bill_print_size = models.CharField(
        max_length=4,
        choices=[("58", "58 mm"), ("80", "80 mm"), ("a5", "A5"), ("a4", "A4")],
        default="80",
    )
    auto_print_token = models.BooleanField(default=False)
    wait_amber_minutes = models.PositiveSmallIntegerField(default=10)
    wait_red_minutes = models.PositiveSmallIntegerField(default=20)
    # C1: the day (0 Monday ... 6 Sunday) when opening and closing list every item, not just the daily ones.
    weekly_count_day = models.PositiveSmallIntegerField(default=6)
    # Owner's switch: Managers get sellitems.manage and stockitems.manage (businesses/permissions.py,
    # computed at check time, never copied onto a user).
    managers_edit_menu = models.BooleanField(default=False)
    # Counts: "full" lists every item in every count; "short" lists the daily items on ordinary days
    # and everything on the weekly day. Only the owner changes it; EK never does.
    count_mode = models.CharField(
        max_length=5, choices=[("full", "Full"), ("short", "Short")], default="full"
    )
    # Set when the owner saves the daily list by hand.
    daily_list_edited_at = models.DateTimeField(null=True, blank=True)
    # C4: spot checks on/off, items per check (3-5) and how many a day.
    spot_checks_enabled = models.BooleanField(default=True)
    spot_check_items = models.PositiveSmallIntegerField(default=4)
    spot_checks_per_day = models.PositiveSmallIntegerField(default=1)

    def __str__(self) -> str:
        return f"Settings for {self.business_id}"


class BusinessUsage(models.Model):
    """What a business has used in one calendar month (its own time zone): AI photo readings, and the
    automatic WhatsApp bills sent."""

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="usage")
    month = models.DateField(help_text="First day of the month.")
    ai_photos_used = models.PositiveIntegerField(default=0)
    whatsapp_bills_sent = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["business", "month"], name="unique_usage_per_month")
        ]
        ordering = ("-month",)

    def __str__(self) -> str:
        return f"{self.business_id} {self.month:%Y-%m}"


class OutboxEmail(models.Model):
    """An email waiting for the background worker (never sent inside a request). Status: queued, sent,
    skipped (email isn't configured on this server) or failed."""

    to = models.CharField(max_length=254)
    subject = models.CharField(max_length=200)
    body = models.TextField()
    status = models.CharField(max_length=10, default="queued", db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    error = models.CharField(max_length=300, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("id",)

    def __str__(self) -> str:
        return f"{self.status}: {self.subject}"
