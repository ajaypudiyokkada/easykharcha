export type OnboardingStepStatus = 'todo' | 'done' | 'skipped';

export type OnboardingStep = {
  step: number;
  status: OnboardingStepStatus;
};

export type Business = {
  id: number;
  name: string;
  business_type: string;
  city: string;
  pincode: string;
  state: string;
  country: string;
  tagline: string;
  primary_colour: string;
  logo: string | null;
  timezone: string;
  currency: string;
  onboarding_step: number;
  /** Step O1: 'quick' or 'diy' once chosen at the "How do you want to set up?" fork (between steps
   * 1 and 2, menuScanEnabled sectors only) — "" until then. */
  onboarding_path: 'quick' | 'diy' | '';
  onboarding_completed_at: string | null;
  onboarding: OnboardingStep[];
  skipped_steps: number[];
  /** The signed-in user's own role on this business — not always Owner, now that team members can
   * log in too. Null only if the serializer had no request context (never happens via authedFetch). */
  role: string | null;
  /** What the signed-in user is allowed to do on this business — e.g. `"purchases.edit"`. Empty for
   * a role nothing's been built for yet (Head chef, Helper). See `can()` in `src/auth/permissions.ts`
   * and `backend/businesses/permissions.py`, the one place these strings are defined. */
  permissions: string[];
  checklist_dismissed_at: string | null;
  /** Pricing step 1: the plan, its limits and this month's usage (backend/businesses/plans.py). */
  plan: PlanSummary;
  created_at: string;
};

export type PlanKey = 'growth' | 'pro';

export type BillingStatus = 'trial' | 'pending_payment' | 'paid' | 'grace' | 'read_only';

/** Where the account stands on payment (backend/businesses/billing.py). */
export type BillingInfo = {
  status: BillingStatus;
  label: string;
  pending_payment: boolean;
  /** When the trial or paid period ends; null = no end. */
  ends_at: string | null;
  paid_until: string | null;
  days_left: number | null;
  /** When grace ends and the account turns read-only. */
  grace_ends_at: string | null;
  read_only: boolean;
  /** What ended: a trial, or a paid plan whose paid-until date passed. */
  ended_kind: 'trial' | 'paid';
  banner: 'trial_ending' | 'grace' | 'read_only' | null;
};

export type PlanSummary = {
  plan: PlanKey;
  label: string;
  price_tier: 'launch' | 'regular';
  monthly_price: number;
  yearly_price: number;
  is_trial: boolean;
  started_at: string | null;
  /** When a trial (or any dated plan) ends; null = no end. */
  ends_at: string | null;
  limits: {
    /** Days of reports shown; null = full reports. */
    report_days: number | null;
    /** People besides the Owner; null = unlimited. */
    team_members: number | null;
    ai_photos: number;
    alerts: boolean;
    recipe_dishes: number | null;
    whatsapp_bills: number;
    kitchen: boolean;
  };
  usage: { ai_photos_used: number; whatsapp_bills_sent: number; resets_on: string };
  contact_whatsapp: string;
  contact_email: string;
  billing: BillingInfo;
};

export type BusinessSettings = {
  day_starts_hour: number;
  count_deadline_hour: number;
  closing_count_hour: number;
  target_cost_pct: string;
  wastage_alert_pct: string;
  rate_creep_pct: string;
  gap_alert_pct: string;
  expiry_warn_days: number;
  /** Orders & Kitchen add-on (Step 3). */
  kitchen_tokens_enabled: boolean;
  open_orders_enabled: boolean;
  guest_tabs_enabled: boolean;
  whatsapp_auto_bills?: boolean;
  /** Read-only: the plan allows automatic WhatsApp bills. */
  whatsapp_available?: boolean;
  default_order_mode: 'open' | 'prepaid' | 'ask';
  show_token_on_bill: boolean;
  wait_amber_minutes: number;
  wait_red_minutes: number;
  /** 0 Monday ... 6 Sunday: the day opening and closing list every item. */
  weekly_count_day: number;
  /** What a count lists: every item (default) or the owner's short daily list. */
  count_mode: 'full' | 'short';
  /** Owner's switch: Managers may edit the menu, recipes and stock items. */
  managers_edit_menu: boolean;
  spot_checks_enabled: boolean;
  /** 3-5 items in one spot check. */
  spot_check_items: number;
  /** How many spot checks a day (1-3). */
  spot_checks_per_day: number;
};
