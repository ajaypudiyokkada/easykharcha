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
  created_at: string;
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
  default_order_mode: 'open' | 'prepaid' | 'ask';
  show_token_on_bill: boolean;
  wait_amber_minutes: number;
  wait_red_minutes: number;
};
