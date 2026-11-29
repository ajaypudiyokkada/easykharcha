import type { Business, OnboardingStepStatus } from '../api/business';
import type { RequestOptions } from '../api/client';

// Steps 1-2 (business info, brand) can only ever be 'done'; 3-6 (buy/sell/team/settings) can be
// 'skipped' — mirrors backend/businesses/models.py's SKIPPABLE_ONBOARDING_STEPS.
const SKIPPABLE_ONBOARDING_STEPS = new Set([3, 4, 5, 6]);

/** The starting-stock count has no wizard slot of its own — it's reached mid-detour on the quick
 * path, or from Home's first-count nudge on the DIY path. Once it's submitted during onboarding,
 * nothing else advances the wizard past it, so a business that closes the app right after finishing
 * the count (rather than right after the quick-path EK apply) would otherwise keep resuming at
 * /count forever. Finish whatever onboarding steps are still open (sensible defaults rather than
 * forcing the owner back through brand/team/settings — they stay reachable via Settings, same as
 * any other skipped step) and complete onboarding, so a reload lands on Home instead. Best-effort:
 * a returning user with onboarding still incomplete simply resumes the wizard as before. */
export async function finishOnboardingAfterStartingStock(
  business: Business,
  authedFetch: <T>(path: string, options?: RequestOptions) => Promise<T>,
): Promise<void> {
  const progress = new Map(business.onboarding.map((step) => [step.step, step.status]));
  for (let step = 1; step <= 6; step += 1) {
    if ((progress.get(step) ?? 'todo') !== 'todo') continue;
    const status: OnboardingStepStatus = SKIPPABLE_ONBOARDING_STEPS.has(step) ? 'skipped' : 'done';
    await authedFetch(`/businesses/${business.id}/onboarding/${step}/`, {
      method: 'PATCH',
      body: { status },
    });
  }
  await authedFetch(`/businesses/${business.id}/onboarding/complete/`, { method: 'POST' });
}
