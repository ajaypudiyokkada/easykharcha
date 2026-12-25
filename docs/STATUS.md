# Status

All 8 build steps are done. This lists what each step shipped, and — separately — what's explicitly
not built yet.

## Built

- **Step 1 — Foundation.** Django + DRF backend, Expo + expo-router + react-native-web frontend, one
  health endpoint, one screen that proves the frontend can reach it.
- **Step 2 — Design system.** Colour/spacing/radius/type tokens (`mobile/src/theme/tokens.ts`), the
  component kit (`Button`, `TextField`, `Banner`, `Card`, `Toggle`, `Checkbox`, `Screen`, etc.), bundled
  Poppins/Nunito Sans fonts, the `/dev/kit` screen.
- **Step 3 — Accounts.** Signup, login, logout, access/refresh token auth, the `User` model, rate
  limiting on auth endpoints.
- **Step 4 — Business setup, steps 1–2.** Create a business (name, city, type), brand colour with a
  contrast-safe preview, logo upload.
- **Step 5 — Business setup, steps 3–4.** Starter stock items + custom stock items (step 3), starter
  sell items + custom sell items linked to stock (step 4), bulk save with per-row validation errors.
- **Step 6 — Business setup, step 5 (team).** Add team members (Manager/Helper) by mobile number, PIN
  login for team members, role-based access (403/404 on endpoints a role shouldn't reach).
- **Step 7 — Business setup, step 6 (alerts) and completion.** Wastage/price-rise alert thresholds,
  "Use recommended settings", `/setup/done` and `/home` summaries, resuming a skipped wizard step.
- **Step 8 — Installable app shell (PWA) and offline message.** Web manifest + generated icons (192,
  512, maskable 512, apple-touch-icon), a hand-written service worker that caches the app shell and
  bundled fonts (never the API, auth, or uploaded media), an update-available banner with no forced
  reload, an offline hook + persistent offline banner, every write blocked while offline with no
  request sent, the auth bootstrap check treating "offline" as distinct from "signed out" (stored
  tokens are kept), safe-area padding, a friendly 404 screen, a production build
  (`npm run build:web` / `npm run serve:web`) and an automated `npm run pwa-check`.
- **Step 8b — Stitch everything together.** `/` is now the real app (loading screen, then routes to
  `/login` or wherever a signed-in user belongs) instead of the Step 1 health check, which moved to
  `/dev/health` (dev builds only). The landing page's "Start free" and new "Log in" buttons point at
  the real app. `npm run dev` starts the backend, the app and a landing-page server together. Fixed a
  layout bug found while checking this at desktop widths: `BottomActionBar` (the sticky "Next"/"Log
  in"/etc. bar) was pinned flush to the left edge above 480px instead of staying in the centred column
  — `Screen.tsx`'s `barWrap` had `left`, `right` and `maxWidth` all set at once, which is
  over-constrained and resolves flush-left, not centred. See the route map below.
- **Step 8c — Landing page is the public front door.** `/` no longer shows `/login` for a signed-out
  web visitor — it sends them to the landing page instead, a full page navigation out of the app
  (`EXPO_PUBLIC_LANDING_URL`, defaults to `http://localhost:8082`; native still goes straight to
  `/login`, since there's no landing page there). `/login` and `/signup` both gained a quiet "Back to
  website" link (web only). The redirect itself is offline-safe: if the device has no network, a
  retry screen shows instead of handing the browser off to a dead navigation (reusing the same
  `OfflineRetry` component the root layout's auth check already used). `npm run dev` now prints the
  landing URL first. `landing/index.html` itself was not touched this step — only Step 8b's changes
  are in it (verified against git history; see the Step 8c commit message for the diff).
- **Step 8d — Mobile-first responsive design.** Audited every screen at seven widths (320–1920px;
  see `docs/RESPONSIVE_AUDIT.md`) and fixed everything found: a CSS grid overflow in the landing
  page's "who it's for" tiles at 320px, half a dozen sub-44px touch targets (nav/footer links, quiet
  text links, colour/unit/role chips), the landing page showing no wordmark at all on phones, and
  every app screen using the same flat 480px-wide column regardless of viewport (a thin strip on a
  big screen above ~600px). Screens now get purpose-built widths — auth 440px, wizard 640px (steps 2
  and 5 show their preview/role-info panel beside the form at 1024px+), home 720px — and stock/sell/
  team lists go two columns at 900px+. `npm run dev` now also prints this machine's LAN address (the
  backend binds `0.0.0.0`; the app's API base URL and the backend's dev CORS config both key off the
  requesting origin, nothing hardcoded) for testing on a real phone. New `npm run responsive` check.
- **Step 9 — Inner app shell, permissions, Stock and Buy (purchases).** A real permission system
  (`backend/businesses/permissions.py` — see "Permission table" below) replacing the old Owner-only
  checks for the endpoints this step touches. New: `Supplier`, `Purchase`, `PurchaseLine` models,
  soft-deleted purchases, audit-logged before/after on every edit. New screens: the app shell (bottom
  nav on phones, side menu from 840px), Home's real "Bought today"/"Last 7 days" cards, Buy (the
  purchase list + record-purchase sheet), Stock (list with last price paid), Stock item detail (price
  history chart + last 5 purchases). Counts, wastage, sales, reports and alerts are not built yet —
  see "Not built yet". Head chef and Helper get a placeholder Home; nothing else is built for them.
- **Step 10 — Stock counts (blind) and wastage.** Head chef and Helper now have real jobs instead of
  a placeholder Home: a Today screen (two big actions, the next deadline, today's entries), a blind
  stock count (`StockCount`/`CountLine` — id/name/unit only, no last count, no expected, no prices;
  the server never sends those fields, rather than the client hiding them), and wastage
  (`WastageEntry`, soft-deleted, audit-logged). An unusually high count value (more than 3x the
  item's recent history or last week's purchases, and only once there's at least one earlier count)
  needs a plain confirm-or-fix dialog before it saves — never showing a number the person didn't type
  themselves. Owner/Manager get Count review (who counted, late or on time, and — once there's an
  earlier count to compare against — bought/wasted/used since then; still no "expected" or "gap"
  field) and a real Wastage screen (today/7-day totals, Owner-only delete). `BusinessSettings` gained
  `closing_count_hour` (default 20) alongside the existing `count_deadline_hour` (default 11, now the
  *opening* deadline). Stock gained "last counted". New shared screen states used everywhere:
  `EmptyState`, `ReadError` (the Step 9 "couldn't load this" component, same thing), `SkeletonList`,
  `NoAccess` (a route guard now shows this instead of silently redirecting), and a session-expired
  dialog on a failed token refresh. Sales, reports and alerts are still not built — see "Not built
  yet".
- **Step 12 — Edit stock items and items sold, Settings screens.** PATCH on stock items and sell
  items (rename, re-price, toggle shared/goes-off, `uses_qty` on a sell item, deactivate — never a
  hard delete); a unit change is refused once the item has a purchase or count, and deactivating a
  stock item is refused while an active sell item still uses it, naming it in the message. New
  permissions `stockitems.manage`/`sellitems.manage`/`business.manage` (Owner only), all writes
  audit-logged with before/after values. New Settings hub and five screens (Business details,
  Brand, What you buy, What you sell, Alert rules), sharing one form component each with the setup
  wizard (`StockItemForm`/`SellItemForm`/`BusinessForm`/`BrandForm`). Stock item detail gained an
  "Edit item" button for the Owner.
- **Step 13 — Team screen, member detail, reset PIN or password.** New `POST team/<id>/reset-secret/`
  (Owner-only, blacklists the member's refresh tokens, clears lockout, never logs the secret); role
  changes between Helper/Head chef are free, crossing the Manager boundary needs a new secret in the
  same PATCH. New `team.view` permission (Manager, list/detail only). `GET team/` now returns
  `last_login_at`/`added_at`. New Team list and member detail screens, replacing the Team stub.
- **Step 14 — Sales (manual) and the stock gap.** New `Sale` model (one row per sell item per
  business date, soft-deleted), `GET/POST sales/` + `DELETE sales/<id>/` with a summary; new
  `sales.view`/`sales.create`/`sales.delete` permissions — see the note below. `GET counts/<id>/`
  lines gained `expected_used`/`gap_qty`/`gap_value`/`gap_status`/`gap_reason` for Owner/Manager
  only, comparing sales against each sell item's `uses_qty`; a line is `flagged` past the new
  `gap_alert_pct` setting (default 10%), and flagged lines surface first in both the list and
  detail. New Sales screen (replacing its ComingSoon stub), Record sales sheet, Count review gap
  display, and a real Home Sales card/stat/quick action plus a setup nudge when `uses_qty` is
  missing. `login_per_ip`'s dev rate limit raised 30 -> 50 for the larger smoke suite.
- **Step 15 — Alerts, and a profile menu.** New `alerts` app: `compute_alerts`/`open_alerts`
  (count_late, price_rise, wastage_high, gap_flagged — computed on read, nothing scheduled),
  `AlertCheck` (hides an alert until its key changes), `GET/POST alerts/`, new `alerts.view`/
  `alerts.check` permissions (Owner/Manager), `GET today/` gained `alerts_count`. Step 14's gap math
  moved to `counts/gap.py` so both counts and alerts share it. New real Alerts screen (filter chips)
  and Alert detail (numbers, primary next action, "Mark as checked"), replacing the ComingSoon stub.
  Home's one-off "Closing count is late" card replaced by a real "Needs attention" (top 4 alerts).
  New profile sheet (avatar/user block -> name, role, business, Switch business, Account placeholder,
  Log out) is now the only place Log out lives — removed from Home for every role.
- **Step 16 — Reports and trends.** New `reports` app: `GET reports/summary/?period=` (one call, six
  blocks — money_went, used_vs_expected, wastage_trend, price_trend, sales_vs_cost, biggest_gaps),
  new `reports.view` permission (Owner/Manager), reusing `counts.gap.lines_with_gap` for every gap
  figure rather than a third implementation. New `BarChart`/`LineChart` (react-native-svg + d3-scale/
  d3-shape/d3-array, 10 small DOM-free packages, ~0.9MB unpacked source; `build:web`'s bundle is
  3.45MB raw / ~608KB gzipped with charts included, no isolated before/after diff taken) alongside
  the existing `PriceChart`. Real Reports screen (period chips, six cards) replaces the ComingSoon
  stub; Home's Money section gained a "Reports" link onto the 7-day period. A 12px axis-tick text
  exemption added to `scripts/responsive_check.mjs`, matching the landing-mockup one. `signup_per_ip`
  raised 20 -> 30 for the larger smoke suite.
- **Step 18 — Expiry alerts.** New `expiry_soon` alert type: for an active, `goes_off` stock item
  with `shelf_life_days` set, a newest-first FIFO walk against the latest count estimates which
  purchase batch is still on hand, flagged danger/warning against the new per-business
  `expiry_warn_days` setting (default 2). Settings hub's "Expiry alerts" row and the landing page's
  matching "coming soon" label are both real now — no other "coming soon" label touched.
- **Step 19 — Item setup: clearer, instant, groupable, robust.** New `StockItem.group`/
  `SellItem.group` (free text, case-insensitively canonicalised per business). The sell-item form's
  "uses" picker explains itself, is searchable/grouped, and can add a brand-new stock item inline
  without leaving the form. Adding a stock/sell item (wizard or Settings) now saves instantly
  (optimistic, rolled back on failure) instead of batching to one submit; Settings' old add-sheet is
  edit-only now, matching the wizard's always-inline add form. Client+server validation tightened
  (shelf life required once "goes off" is on, `uses_qty` must be a real positive number, comma-
  decimals and whitespace-only names rejected) — see `forms/validate*.ts` and `stock/serializers.py`.
  The "goes off" toggle itself was later renamed "Perishable item" in the UI (same field/behaviour).
- **Step 20 — Grouped starter-stock catalogue.** `backend/businesses/starter_packs.json`'s
  `stock_items` now carry `group`/`goes_off`/`shelf_life_days` for all 9 business types (no model
  change — `StockItem` already had these from Step 19). New `StarterStockPicker` (collapsible
  groups, per-group "N of M" + Select all, search, inline "Add your own") replaces setup/3's flat
  tick-list and is also reachable from Settings' "What you buy" ("Add from starter list" sheet).
  Nothing saves until Continue/Next — one bulk request, with a new `skip_existing` flag on
  `stock-items/bulk/` that quietly drops already-there rows instead of erroring the batch, so
  repeating the same picker selection is a no-op. Steps 4–6 of the wizard are unchanged.
- **Step 21a — Django admin for support.** Platform-staff only, unrelated to business roles: `User`
  gained `is_staff`/`is_superuser` (`PermissionsMixin`, default `False`); `businesses/permissions.py`
  never looks at them. Admin lives at env `ADMIN_URL_PATH` (default `manage-ek/`, not `/admin/`),
  behind its own login rate limit (`config/admin_security.py`). Registered: users, businesses,
  access (memberships/roles), stock/sell items, alert checks — editable, no secrets shown, user/
  business delete disabled; counts, purchases, sales, wastage and the audit log are read-only
  (create-only/append-only by design). See `deploy/README.md` for creating/resetting the first admin.
- **Step 21b — Static files refreshed on every deploy.** `entrypoint.sh` now runs `collectstatic
  --noinput` on every container start (not just image build), so the shared `static_files` volume
  Caddy serves `/static/*` from always matches the running build. `deploy.sh` checks
  `https://api.easykharcha.com/static/admin/css/base.css` returns 200 right after the backend's own
  healthcheck passes.
- **Step 21c — Admin password change.** `accounts/admin.py`'s `UserAdmin` adds a "Change password"
  link (reimplementing `django.contrib.auth.admin.UserAdmin`'s own mechanism, since that class is
  tied to `auth.User`'s fields) so a superuser can reset a locked-out/forgotten-password user's
  password from the admin — no hash shown, change logged in the admin log like any other edit.
- **Step 21d — Pincode-based city selection.** New `geo` app: India's ~19K pincodes / ~155K
  pincode-area rows (`load_pincodes`, idempotent, `--if-empty` on every container start),
  `GET geo/pincode/<code>/`. `Business` gained `pincode`/`state`/`country` (kept `city`); create/
  update now cross-checks pincode against city/state unless `manual_location` is set. New
  `PincodeLocationField` (Country fixed, Pincode -> State/City/Area, "Enter city yourself" fallback)
  replaces free-text City in setup step 1 and Settings' Business profile; an existing city-only
  business shows an "Add pincode" prompt instead of a forced change.
- **Step 22 — Sector-aware wording and units.** New `mobile/src/sectorCopy.(json|ts)`: one config
  keyed by all 9 business types for every sector-varying string (stock/sell nouns, placeholders,
  group suggestions, the "uses" picker label/help, shared/goes-off toggle wording, count/wastage
  help) and unit list (`allowedUnits`/`defaultUnit`); `labels.ts` now wraps it, and Head-chef is
  "Head cook" for food types, "Production lead" for small_manufacturing, "Supervisor" otherwise.
  `StockItemForm`/`SellItemForm`/`StarterStockPicker` take a `businessType` prop; unit chips show
  the type's own list first behind a "More units" disclosure, and the goes-off toggle hides under
  "More options" for types that don't default to perishable. `stock.Unit` gained 10 pure-label
  choices (no conversion exists between any unit, so gap maths is unaffected). New
  `scripts/check_sector_copy.py` (in `npm run check`) fails on food wording outside food types or a
  starter-catalogue unit missing from its type's `allowedUnits`.
- **Step 23 — Business-type change asks what to do with existing items.** `BusinessUpdateView`
  PATCH: a `business_type` change with stock/sell items already on the business and no
  `items_action` returns 409 `items_decision_needed` (`businesses/exceptions.py`'s
  `ItemsDecisionNeeded`, item names + counts) instead of silently saving, same shape as counts'
  `NeedsConfirmation`. `items_action: "keep"` just changes the type; `"remove"`
  (`businesses/sector_change.py`) deletes items with no history (purchases/counts/wastage/sales)
  and not still a dish's ingredient, keeping and reporting the rest; one transaction, two
  audit-log actions (`business.update`, `business.sector_change`). New `ChangeBusinessTypeSheet`
  (setup/1 and Settings' Business profile) shows the sheet every time; "Remove" jumps straight to
  the new type's starter list.
- **Step 22a — Dishes carry a portion and multi-ingredient recipe.** Replaced `SellItem`'s single
  `main_stock_item`/`uses_qty` with `SellItemIngredient` (one row per ingredient, qty always in the
  stock item's own unit) plus `portion_label` and `recipe_status` (none/unconfirmed/confirmed);
  existing linked sell items migrated straight to `confirmed`, everything else to `none`. New
  `POST sell-items/` (single dish create with ingredients, always confirmed — a dish needs >=1);
  `sell-items/bulk/` stays ingredients-free (recipe_status=none) and gained `skip_existing`.
  `counts/gap.py`'s `uses_not_set` reason became `recipe_not_confirmed` (names the dish(es)); gap
  maths, Reports' `sales_vs_cost` and sector-change's "still in use" check all now go through
  ingredients and only trust `confirmed` recipes. New `DishRecipeForm` (name/portion/group/
  multi-ingredient picker with a grouped+searchable list, inline "add a new item", and a g<->kg/
  ml<->L client-side unit-conversion hint — `mobile/src/forms/unitConversion.ts`, the app's only
  unit conversion, purely at entry time) drives Settings' "Add {label}"/edit sheet (Step 22a2 also
  wires onboarding into it). Settings' dish list shows "Needs ingredients"/"Estimate - confirm"
  badges; Home gained an owner-only "Add ingredients to N dishes" nudge
  (`?filter=needs_ingredients` on Settings' dish list), replacing the old uses_qty nudge.
- **Step 23a — Owner can do everything.** `ALL_PERMISSIONS` in `backend/businesses/permissions.py`
  is now the single registry every permission string must come from; the Owner's set is computed
  as `ALL_PERMISSIONS`, not hand-listed, so it automatically carries `counts.status` and
  `wastage.view_own` too (it didn't before) — `GET today/`'s team-progress block, previously
  Head-chef-only, now also shows for the Owner. Manager/Head chef/Helper unchanged.
  `scripts/smoke.py`'s new `check_permission_table` fails if the Owner ever drifts from
  `ALL_PERMISSIONS`, and prints the role table.
- **Step 23b — Daily workflow: opening count, then closing count.** New `day_starts_hour` setting
  (default 5): a count's business date is now the local date of (count time minus this), computed
  once in `counts/business_day.py`, used only by counts and the `opening_late`/`closing_late`
  alerts (Step 23b's split of `count_late`) — sales/wastage/reports/purchases keep the plain
  calendar date. A closing needs an opening first unless it was missed (deadline passed, or the
  closing window already started), else 409 `opening_required`; a missed-opening closing saves with
  `missing_opening: true`. New `GET counts/today/` (`today_status.status_for`, shared with `today/`)
  exposes locked/due/late/done + `next_action`, driving a real two-row Today card on Home and
  routing `/count` straight to whichever count is next.
- **Step 23d — First-ever count: "Starting stock".** A business's first count ever (`counts/
  business_day.py`'s `has_any_count`) is always an opening, stored through the same API/rules as
  Step 23b, but never late and Save enables at 1+ item counted (the rest submit as skipped, same
  "every item addressed" server rule). `opening_late`/`closing_late` don't fire until a first count
  exists. `/count` frames it "Starting stock" with an intro card; Home gets a matching Owner-only
  nudge. Fixed a pre-existing bug found while on this: `counts/gap.py`'s gap window matched sales by
  each count's shifted `business_date` instead of its plain local calendar date, which could miss a
  late-night count's same-night sales once day_starts_hour was non-zero.
- **Step 23e — Test tiering.** `smoke.py --area <name>` (repeatable), `flow.mjs --only <scenario>`,
  `responsive_check.mjs --screen <name>` (both `--list`-able) — each runs only its own checks plus
  the minimum shared setup; default (no flag) is unchanged, full behaviour. New `npm run verify`
  (check + a smoke area), `verify:ui` (+ one flow scenario + one screen), `verify:full` (everything,
  user-run before deploys — see CLAUDE.md's tiers). Fixed a pre-existing bug: `responsive_check.mjs`'s
  `buildOwnerSession` still expected "Count stock" (Step 23d renamed it "Starting stock"). Found but
  didn't fix (pre-existing, confirmed against the untouched original, unrelated to this step): the
  full default `npm run flow` fails reproducibly in this dev environment right after landing's
  hero-link click, immediately followed by wizard's own fresh `/signup` navigation.
- **Step C1 — AI backend for menu reading and recipe suggestions.** New `ai` app: `POST
  businesses/<id>/ai/menu-scans/` (1-6 images or one PDF, processed by the `worker` service so it
  never blocks a web request — inline when `AI_FAKE`, true by default in dev/tests) and `POST
  .../ai/recipe-suggestions/` (max 15 dishes/call), both `sellitems.manage`. One swappable provider
  seam (`ai/provider/`) behind a forced tool call + pydantic schema validation, a fallback model on a
  schema-invalid result, prompt caching, and a 60s timeout; a shared `AiRecipeCache` (generic
  ingredients only, never business data) skips the API on a repeat dish name. Per-business daily caps
  (scans/pages/recipe-dishes) and a whole-deployment monthly cost cap (503 `ai_unavailable` once
  reached); `AiUsage` tracks every real call's cost, read-only in the admin. New `scripts/ai_try_menu.py`
  for trying real menus by hand; `docs/PRIVACY_NOTES.md` for the future privacy page. Found but
  didn't fix (pre-existing, confirmed against `--area alerts` alone on the untouched `alerts` app,
  unrelated to this step): `check_alerts_flow` reliably fails today (2026-10-23) with an unexpected
  `wastage_high` alert where `gap_flagged` was expected — looks like a date-boundary issue in the gap
  math, not anything this step touched.
- **Step 22a2 — Every manual dish create/edit goes through DishRecipeForm.** Onboarding's "What you
  sell" (setup/4) now opens the same `SellItemSheet`/`DishRecipeForm` as Settings instead of the old
  ingredients-free `SellItemForm` + `sell-items/bulk/` quick-add; `SellItemForm.tsx`/
  `validateSellItem.ts` deleted (no longer used anywhere). `SellItemSheet` now takes an explicit
  `business` prop rather than assuming `businesses[0]`, since onboarding's business isn't always
  that. `sell-items/` (single create) and its PATCH already required >=1 ingredient since Step 22a,
  so no backend change was needed; `sell-items/bulk/` stays ingredients-free, still used by the
  starter-pack tick list.
- **Step C1b — AI cost-maths fix, prompt tuning, no silent truncation.** Fixed a real crash
  (`ai_try_menu.py` mixed `float` into `settings.AI_PRICE_*`'s `Decimal`, which `ai/limits.py` was
  already doing correctly) and gave the fake provider realistic token counts (2,500 in/1,200 out) so
  `AiUsage.est_cost_usd`/the monthly cap behave like the real API. `ExtractedDish` gained
  `kind` (dish/addon), `note` ("has options"/"two names"), `variants`; `DishRecipeSuggestion` split
  into `ingredients` (max 7) and `minor_ingredients` (salt/pepper/water/<2g spice); confidence/prompt
  wording tuned; `temperature=0`, `RECIPE_PROMPT_VERSION` bumped (now part of `AiRecipeCache`'s
  key) to invalidate stale cache rows. A PDF menu is now read ~3 pages per call (`ai/jobs.py`'s
  `_chunk_pdf`) and merged/deduped (`schemas.merge_menu_results`); the dish cap is 400, and a
  max_tokens stop or a cap hit sets `MenuScan.result.incomplete` instead of returning a silent
  partial list — never exposed in the 10-page/10MB upload limits, which are unchanged.
- **Step C1c — Real-API call fix.** `anthropic_provider.py`'s `temperature=0` kwarg crashed every
  real call (`anthropic` 2.x's `Messages.create` dropped it; `tools`/`tool_choice`/`system`/
  `cache_control`/document+image blocks are all unaffected) — removed, no behaviour change since
  the tool-call schema already forces consistency. New `check_ai_provider_signature` (no network/
  key) in `verify --area ai` checks every real-provider kwarg against the installed SDK's
  `Messages.create` signature, so an SDK upgrade like this one fails fast next time.
- **Step C1d — one real pipeline, chunk-overflow recovery, prompt fixes.** New `ai/extraction.py`'s
  `run_menu_extraction` (chunk, call, merge, incomplete) is now used by both `ai/jobs.py` and
  `scripts/ai_try_menu.py` (previously bypassed chunking entirely, so a 10-page PDF overflowed in one
  call and returned 0 dishes); a chunk that stops at max_tokens is retried one page at a time before
  giving up, only marking `incomplete` if a single page still overflows. Confidence prompt now anchors
  0.95/0.8/below 0.75 instead of drifting to one value; variants must be names (schemas.py rejects
  price-like strings as a backstop) and empty dish fields are omitted to shrink output. Script now
  writes UTF-8 and prints chunk/cost breakdown. Proved against real menus: a 1-image menu (44 dishes,
  1 call, ~$0.009) and `_private/menus/fomomenu.pdf` (8 pages, 3 chunks, 193 dishes, no truncation,
  ~$0.052, correctly resolved "Chicken Lollipop / Drums of Heaven" to `note: "two names"` with no
  variants). Found but didn't fix (pre-existing, out of this step's scope): `ai_try_menu.py`'s recipe-
  suggestion call fails against the real API — `AI_MODEL_FALLBACK`'s configured model rejects a forced
  `tool_choice`, unrelated to menu extraction.
- **Step C1e — fallback-model call fix.** The real validation failure that triggers the fallback was
  Haiku occasionally naming a recipe dish `name` instead of the required `dish_name` for some dishes
  in a batch — a model slip the fallback retry exists for, not a prompt/schema bug (now logged, no raw
  content, by `base.run_with_fallback` when it happens). The actual crash was the fallback call itself:
  `claude-sonnet-5-5` defaults to adaptive thinking and rejects a forced `tool_choice`. New
  `anthropic_provider.tool_choice_for_model` (`_MODELS_REQUIRING_AUTO_TOOL_CHOICE`) gives that model
  `{"type": "auto"}` plus a system line forcing the tool, retried once if no `tool_use` block comes
  back; every other model keeps the forced `tool_choice`. `check_ai_provider_signature` now also
  asserts `AI_MODEL_FALLBACK` never gets a forced `tool_choice` and `AI_MODEL_MENU` still does.
  New smoke case proves a recipe suggestion that fails validation once recovers via the fallback
  model (previously only the menu-scan path had this case). Proved against real menus:
  `fomomenu.pdf` (193 dishes, no truncation, ~$0.052) with its recipe batch genuinely hitting the
  Haiku slip above and recovering on `claude-sonnet-5-5` (~$0.008); `menu1.jpeg` run a second time
  with `AI_MODEL_MENU`/`AI_MODEL_RECIPE` forced to `claude-sonnet-5-5` to prove that model works
  end-to-end as a primary, not just as a fallback.
- **Step C2a — Menu upload UI: scan/upload, analyze, review, save.** Two backend fixes first:
  `DishRecipeSuggestion.dish_name` now accepts a `name` alias (no fallback-model retry for Haiku's
  occasional slip), and `schemas.py`'s variant validator keeps a short bare number on one side of a
  slash (e.g. "Gobi Manchurian/65" — a dish style) while still stripping real prices. New
  `sectorCopy`'s `menuScanEnabled`/`menuNoun` (food + homestay types only) gates a choice screen
  ("Scan or upload" vs "Add one by one") on onboarding's "What you sell" and a new "Add from menu"
  button on Settings' sell-items screen. New `/menu-scan` route group (source: camera/gallery/PDF
  picker with client-side resize; analyzing: polls with backoff; review: editable grouped dish list,
  tick/edit/delete/add, section rename, skip-existing, incomplete-scan "add another photo"; done)
  all saving through the existing `sell-items/bulk/` endpoint (section name -> `group`). Recipes/
  ingredients and best-sellers are not in this step — see Not built yet.

- **Step F1 — Admin can delete test users and businesses.** `UserAdmin.has_delete_permission` is now
  superuser-only (never the caller's own account, never the last active superuser — enforced again in
  `delete_queryset` for the bulk "Delete selected" action, since Django only checks permission once
  for that). Deleting a user who owns a business still correctly fails on `Business.created_by`'s
  existing `PROTECT` (no raw DB error — Django's admin shows it); `get_deleted_objects` now also warns
  and points at the new `Business` admin action first. New `BusinessAdmin.delete_business_and_data`
  (superuser-only, a two-step confirm page with per-business counts) deletes a business and
  everything under it in PROTECT-safe order (Sale, WastageEntry, StockCount, Purchase, SellItem, then
  StockItem, then the Business itself — Access/OnboardingProgress/BusinessSettings/AlertCheck/
  MenuScan/AiUsage all cascade), one transaction, one `admin.business_delete` audit-log line (business
  name, owner email, counts) per business; `Business`/ledger models stay undeletable from their own
  admin pages otherwise. No model `on_delete` behaviour changed. New `verify --area admin` /
  `check_admin_delete_flow` (django.test.Client against the dev DB, no live-server HTTP needed) proves
  all of the above, including the last-superuser case via a rolled-back transaction so no real
  account is ever touched.

- **Step F2 — The business name is asked once, at sign-up.** `SignupSerializer` gained
  `business_name`; `SignupView` now creates the Business in the same transaction as the User, with
  only its name (`business_type`/`city` now `blank=True`, filled in by the wizard) — new
  `businesses/creation.py`'s `create_business` is shared with `BusinessCreateView`. Onboarding step 1
  shows the name as a line with a Change link (inline edit); `BusinessForm`'s name field only renders
  for the true fallback case (older account, invite, or a business that somehow has no name yet).
  Always a PATCH on the existing business, never a second create. Fixed a pre-existing race while on
  this: `setup/1.tsx`'s draft state hydrated from `existing` only once at mount, which could capture
  nothing if a post-login redirect landed before AuthContext's businesses fetch had committed —
  invisible before (every field was blank right after signup); now re-hydrates via `useLayoutEffect`.

- **Step C2c — Worker container fix + stuck-scan handling.** Production bug: `backend/entrypoint.sh`
  ignored any command it was given and always ran gunicorn, so the `worker` service (meant to run
  `manage.py run_ai_jobs`) actually ran a second gunicorn and never processed scans — they stayed
  `queued` forever. Fixed: `exec "$@"` when a command is passed, gunicorn only as the no-args default;
  `RUN_SETUP=0` on the worker (docker-compose.prod.yml) skips migrate/load_pincodes/collectstatic
  there, and it now `depends_on` the backend's healthcheck too, so only one container ever migrates.
  `run_ai_jobs`: a per-job try/except marks a crashing job failed (`worker_error`) instead of killing
  the loop, a heartbeat log every 5 minutes, start/per-job result logging (ids/status only, never menu
  content), and the stuck-`reading`-job recovery window is now 10 minutes (was 2). New Django admin
  (superuser-only, read-only): `MenuScanAdmin` (id/business/status/created/finished/error/page_count);
  `AiUsageAdmin` gained the same superuser gate. Mobile: `analyzing.tsx` now shows "This is taking
  longer than usual" with Try again/Add one by one once a scan is still queued/reading past
  `STUCK_AFTER_MS` (3 minutes, `EXPO_PUBLIC_MENU_SCAN_STUCK_AFTER_MS`-overridable for tests) — polling
  continues underneath in case it finishes right after. New `ai/views.py` AI_FAKE-only
  `FORCE_NEVER_FINISH` marker (a scan that stays queued forever) backs a new stuck-scan check appended
  to `flow.mjs`'s `menu-scan` scenario; new `npm run check:entrypoint` unit-tests the entrypoint fix
  without Docker. Verified by `npm run check` + `npm run verify -- --area ai` (both green) and the new
  `check:entrypoint` unit test — **the `verify:ui` stuck-scan browser run was started but stopped
  before it finished** (it waits out a real ~3-minute timeout against the shared dev server) and was
  never confirmed end to end; `analyzing.tsx`'s stuck-UI branch and the `flow.mjs`/fixture-PDF check
  are unverified in a live browser as of this step. Found but didn't fix (pre-existing, confirmed on
  untouched `main` too, unrelated to this step): `check_ai_flow`'s own `owner_access` user hits the
  3-business cap partway through (`AI Incomplete Biz` create gets 422 `BUSINESS_LIMIT_REACHED`) — the
  smoke test itself creates one business too many for one user.

- **Step F3 — Show/hide on every password and PIN field.** `PasswordField.tsx` gained `mode`
  (`'password'`/`'pin'`) and `resetSignal` props, replacing three separate inline PIN show/hide
  copies (`TeamAddSheet`, `ChangeRoleSheet`, `ResetSecretSheet` now all use it); PIN mode drops the
  strength meter and forces the numeric keypad. The owner login screen's password field had no
  show/hide at all before this step — now uses the same component (`showStrength={false}`, since an
  existing password isn't being chosen). `resetSignal` (a sheet's `visible` prop, or a new per-screen
  submit counter on `login.tsx`/`signup.tsx`) re-hides the value once the sheet closes/reopens or the
  form is submitted. No backend change; signup has no confirm-password field to extend.

- **Step F4 — Configurable bulk-row cap.** `stock-items/bulk/`/`sell-items/bulk/`'s per-request row
  cap was a hardcoded 100 (`stock/views.py`'s old `MAX_BULK_ROWS`); a scanned menu with more dishes
  than that failed "Add N dishes" with a generic error, since the review screen didn't recognise
  `TOO_MANY_ROWS`. Now `settings.MAX_BULK_ROWS` (env `MAX_BULK_ROWS`, default 500), and
  `TooManyRows`'s message names the actual configured cap instead of a hardcoded "100". No frontend
  change — the review screen still has no batching or a specific message for this error, just a
  much higher ceiling before it's hit.

- **Step U1b-1 — Base units, backend foundation (docs/UNIT_REDESIGN.md).** Every weight stock item's
  base unit is now `g`, every volume item's `ml` — new `stock/units.py` (`UnitFamily`,
  `unit_family()`), `StockItem.unit_family` (locked by history same as `unit`, once there's a
  purchase/count/wastage/sale row — broadened from the old purchase/count-only check) and
  `pack_size_base_qty` (never locked). `usual_price`/`PurchaseLine.unit_price`/`WastageEntry.
  unit_cost_at_entry` widened 2dp->4dp (12 digits) — a per-base-unit price now, not per-kg/L.
  Migrations `0006_base_units`/`0007_backfill_base_units` rebased all 766 dev stock items (533 kg,
  199 L) and their purchase/count/wastage/ingredient rows, reversibly; tested on a DB copy first,
  proven against the real Milk example (22,500 ml used, 2,500 ml gap, ₹160, 12.5%) and a kg-bought/
  gram-used item via `manage.py verify_u1b1_base_units`, both through the real `counts/gap.py` with
  zero logic changes there, confirming the audit's "gap maths is unit-agnostic" finding. `ai/
  matching.py`'s `bottle` moved out of the `ml` family (Decision 5: a pack-of-pieces count unit now).
  `kg`/`L`/`tonne` still work as *creatable* `StockItem.unit` values for now — U1b-2 narrows entry
  and adds the shared conversion screens; no app screen was touched this step. See that migration's
  docstring for its one known gap: a tonne-origin item (none in dev data) would reverse as kg-scale.
- **Step U1b-2 — Entry units and shared conversion, backend only.** Purchases, counts, wastage and
  recipe-ingredient rows now accept an optional entry unit (kg/L/tonne, or a packet/bag/tin/bottle/
  box backed by the new `StockItem.pack_size_base_qty`) and convert to the item's base unit
  server-side (`stock/units.py`'s `convert_entry_quantity`/`convert_entry_price`); stock-item
  create/edit resolves a chosen unit into its base + `unit_family` automatically, and the unit lock
  now keys off the derived family. Read responses add a rolled-up `display_quantity`/`display_unit`
  and an owner-facing price per kg/L. **U1b-2 backend done; frontend module, sector unit lists and
  screens remain (U1b-3). Do not deploy until U1b-3.**
- **Step U1b-3a — Shared unit module + Record purchase.** `mobile/src/units.ts` promotes the old
  ingredient-only `unitConversion.ts` into one shared mirror of `backend/stock/units.py`, checked by
  a new `check:units-parity` script (transpiles units.ts, diffs it against the real backend tables,
  plus the 3,200 g/999 g/1,000 ml rounding cases). New `forms/QuantityInput.tsx` (amount + unit
  chips from `entryUnitsFor`, a missing-pack-size hint) is wired into `RecordPurchaseSheet` only;
  `stock/[id].tsx` and the stock bulk-create/list serializer now show `*_price_per_major_unit`
  (kg/L), not the raw per-g/ml figure.
- **Step U1b-3b-1 — Remaining entry screens.** Count entry (`app/count.tsx`, opening/closing/
  starting stock), `RecordWastageSheet` and `DishRecipeForm` all now use `QuantityInput` + send
  `entry_unit`; `counts/form/` adds `unit_family`/`pack_size_base_qty` for this. Old ingredient-only
  `forms/unitConversion.ts` deleted. `StockItemForm` groups unit chips into Weight/Volume/Count, adds
  a pack-size field, and shows a lock message (`StockItem.unit_locked`, new) once an item has
  history. **U1b-3b-2 still owes**: stock/sell lists, reports, home, alerts and admin screens'
  display-unit formatting.
- **Step U1b-3b-2 (backend half only) — Report/alert/admin display-unit fixes.** Fixed the real bug:
  `reports/service.py`'s wastage trend grouped quantities by each stock item's own raw unit (`g`/`ml`
  post-migration, previously read as the old `kg`/`L`), so mixed-family totals and `verify --area
  reports`'s own assertion (still checking for a `"L"` key) were wrong; now `quantity_by_family`
  (`stock/units.py`'s new `report_group_key`/`display_quantities`) sums weight/volume into one
  fungible bucket each with `base_qty`/`display_qty`/`display_unit`, every other unit its own bucket.
  `alerts/service.py`'s wastage_high/gap_flagged/expiry_soon detail text and `numbers` and
  price_rise's prices now go through `display_quantity(ies)`/`display_price_per_major_unit` instead
  of raw base numbers/per-gram prices; same for `reports/service.py`'s used_vs_expected/biggest_gaps.
  Django admin (`StockItemAdmin`, `PurchaseLineInline`, `WastageEntryAdmin`, `CountLineInline`) gained
  display-converted columns alongside the raw stored ones. New `scripts/smoke.py` check builds
  wastage entries with `entry_unit: "kg"`/`"L"` and asserts the report's family rollup (2 kg -> 2,000
  g, 1.2 L -> 1,200 ml). **Still owed** (not done this step, ran out of time): Part 2's mobile screen
  sweep — stock/sell/dish lists, purchases/wastage/count history, counts review (backend
  `counts/gap.py`'s own `CountDetailView` output is also still raw base units, untouched), home cards,
  the AI review screens, Settings/team screens. See the branch's own commit for exact scope.

- **Step O1 — Onboarding fork: quick setup from a menu scan, or DIY.** New `setup/fork.tsx`, "How
  do you want to set up?", shown once right after step 1 for menuScanEnabled sectors only (new
  `Business.onboarding_path` — `""`/`quick`/`diy` — persists the choice so a reload or "Save and
  continue later" resumes at the fork). Quick launches `/menu-scan` directly, before brand/buy are
  visited, then continues brand→buy (now showing how many scanned dishes still need ingredients)→
  sell (already populated); DIY continues to brand exactly as before. The old scan-vs-manual choice
  card on `setup/4.tsx` (step 4) is gone — that screen always opens on the list+form now. No other
  step was reordered or renumbered; existing businesses already past step 2 with no path saved
  default to DIY silently. `flow.mjs`'s `onboarding-menu`/`onboarding-diy` scenarios (`npm run flow
  -- --only <name>`) cover both paths; `menu-scan-stuck` is the old Step C2c stuck-scan case, split
  out since it's unrelated to this fork (kept, still unconfirmed in a live browser as of Step C2c).
- **Step U2b1b1/b2 — Bases engine (docs/BASES_PLAN.md).** b1: `gap.py`'s all-or-nothing
  `not_confirmed` check replaced by a coverage split (confirmed vs unconfirmed expected usage;
  `>=70%` real/alert-eligible with widened tolerance, `40-70%` indicative, `<40%`
  `low_recipe_coverage`); Home's `recipe_coverage_pct` added (revenue-weighted, separate from the
  per-ingredient figure). b2: new `stock.Base`/`BaseIngredient`/`SellItemBase` models (migration
  0008, additive, no backfill) and `stock/base_expansion.py`'s one-level expansion — a dish's
  per-portion stock usage now folds in both its direct `SellItemIngredient` rows and, via any base
  it uses, that base's `BaseIngredient` formula scaled by `SellItemBase.quantity`; both sum if a
  stock item is reached both ways. Wired into `gap.py`'s coverage split in place of the old direct-
  only query. No API/CRUD or screens yet — a base can only be created via the ORM/admin shell so
  far; next is Step 3 (low-stock thresholds/alerts) per the plan's sub-step split.
- **Step 41b1b3a — Low-stock thresholds, estimate, alert and shopping list (backend only, no
  screens, docs/BASES_PLAN.md sec 8.3).** `StockItem` gained `low_stock_category` (perishable=1/
  fresh_semi=3/dry_staples=7/packaging_cleaning=14 days of cover, new rows default from `goes_off`),
  `low_stock_days_override`, `low_stock_fixed_qty` (migrations 0009-0010, additive + a `goes_off`
  backfill). New `stock/low_stock.py`: `estimated_stock_now` (last count + bought − wasted −
  confirmed-recipe expected usage since, `None` if never counted), `effective_threshold` (fixed
  qty vs days-of-cover × 14-day average usage), `low_stock_rows` (shared by the alert and the list).
  New `low_stock` alert type (daily-keyed, no money in its text) and `GET businesses/<id>/stock/
  low-stock/` (shopping list, `suggested_order_qty`, grouped by stock group; shortfall ₹ shown only
  to a caller who can already see money). New permissions `stockitems.thresholds_manage` (Owner/
  Manager) and `stock.low_stock_view` (+ Head chef); the existing stock-item PATCH now checks
  threshold fields against the former, every other field against `stockitems.manage` as before.
  New `check_low_stock_flow` (areas `stock`/`alerts`).
- **Step 42b1c1 — Bases API and screens: manual create, edit, map to dishes (docs/BASES_PLAN.md
  secs 1-2, 5, 8.4).** `Base` gained `batch_yield_qty` (default 1,000; migration 0011) — every
  ingredient quantity is defined against this batch size, not a hardcoded 1,000 (`base_expansion.py`
  now divides by it). New `GET/POST businesses/<id>/bases/`, `GET/PATCH/DELETE .../bases/<id>/`
  (full-replace ingredients on edit, like a dish's own), `PUT .../bases/<id>/used-in/` (a base's own
  full-replace dish-link list) — all Owner-only (`sellitems.manage`). Deleting an in-use base is
  refused (409, naming the dishes) unless `confirm_unlink: true`, which unlinks it from every dish
  first. `SellItemCreateSerializer`/`UpdateSerializer` gained an optional `bases: [{base, quantity}]`
  array alongside `ingredients` — a dish needs at least one real line between the two now, not
  ingredients alone. New Settings screen "Things you make in batches" (list + add/edit sheet,
  `BaseRecipeForm`/`BaseSheet`) and a "use a batch recipe" section in `DishRecipeForm` (wired into
  Settings' "What you sell" only — `setup/4.tsx`'s onboarding dish form doesn't pass `bases` yet,
  so its picker stays hidden there). New `check_bases_flow` (area `stock`) proves the Chicken Curry
  example (1,000 g batch, 200 g/portion, 10 sold → 900 g onion expected) through a real count.
  **Still owed**: the base's own "Used in" picker screen (API exists, no UI yet — dish-side linking
  covers the core flow), the dish view's raw-equivalent note ("uses about 90 g onion through the
  base"), recipe-card base-line styling beyond the edit form, `setup/4.tsx` wiring, and the
  `verify:ui` browser flow (no `flow.mjs` scenario was added this step — ran out of time).
- **Step 43b1c2a — Low-stock screens, the estimate fix, bases' own `verify:ui` flow still owed
  (docs/BASES_PLAN.md secs 3-5, 8.3).** `stock/low_stock.py`'s `estimated_stock_now` now subtracts
  ALL recipes' expected usage (confirmed and unconfirmed/suggested), not confirmed-only — ignoring
  an unreviewed recipe's usage overstated available stock, the unsafe direction; a new
  `partly_unconfirmed` flag (not hidden) says when some of that subtraction rests on an unconfirmed
  recipe, threaded through `low_stock_rows`, `LowStockListView` and the `low_stock` alert's `detail`/
  `numbers`. Loss-alert coverage rules (`counts/gap.py`) are unchanged — only the stock estimate
  itself. New smoke case (`check_low_stock_flow`) proves it with a direct-SQL `recipe_status`
  flip (same pattern `_ai_sql_write` already uses — no API path to `unconfirmed` exists yet).
  New mobile: `StockItemForm`'s low-stock threshold section (category chips, optional override
  days, optional fixed minimum via `QuantityInput`, an "Alert when..." plain-words summary),
  visible only with `canManageThresholds`; `StockItemSheet` gained a `mode: 'thresholds'` that
  renders the section alone and PATCHes only those three fields — a Manager's own entry point
  (`stock/[id].tsx`'s new "Low-stock alert" button), separate from the Owner's full "Edit item"
  sheet (which now folds the section in too). New `GET stock/low-stock/` screen
  (`app/stock/low-stock.tsx`, grouped list, estimate/threshold/suggested order, shortfall ₹ only
  when the row carries it, "based on suggested recipes" note when `partly_unconfirmed`) reachable
  from the Stock list (Owner/Manager) and a Home nudge card (Owner/Manager via `OwnerHome`, Head
  chef via `TodayHome` — Helper has no `stock.low_stock_view` so sees neither). `low_stock` was
  missing from the mobile `AlertType` union and the Alerts screen's filter chips/icon/number-row
  mapping entirely (Step 41b1b3a only built the backend half) — added. **Still owed**: the
  `verify:ui` browser flow for both this step's screens and Step 42b1c1's bases screens (bases
  list, base sheet, dish form's base picker) — no `flow.mjs` scenario or `responsive_check.mjs`
  screen entries exist for either yet; ran out of time. Also still owed from Step 42b1c1: the
  base's own "Used in" screen, the dish raw-equivalent note, `setup/4.tsx`'s bases wiring. Also
  still owed from this step: closing-count leftover entry, Home's revenue-weighted coverage
  banner (docs/BASES_PLAN.md secs 5, 8.4's Screens sub-step).

- **Step 44v1 — Browser verification for bases and low-stock (390px + responsive audit), no new
  features.** Proved Step 42b1c1's bases screens and Step 43b1c2a's low-stock screens in a real
  browser for the first time (`flow.mjs`'s new `bases` and `low-stock` scenarios, both solo), and
  found/fixed three real bugs along the way — none of them in this step's own screens:
  - **`permissions.py`'s Manager role was missing `stock.low_stock_view`**, even though this table
    and `MAP.md` both already documented Manager as `yes` — Manager could set thresholds
    (`stockitems.thresholds_manage`) but the "Low stock & shopping list" link never rendered for
    them on Stock, and the list/Home-nudge entry points were unreachable. Added the permission
    string to `_LOWER_ROLE_PERMISSIONS[MANAGER]`; `smoke.py --area permissions`'s role-table dump
    now shows it.
  - **`flow.mjs`'s wizard scenario shadowed its own `helperMobile`/`helperPin`/`headChefMobile`/
    `headChefPin`/`managerMobile`/`managerPassword` variables** — declared with `const` inside the
    wizard's own block instead of assigning the outer `let`s (unlike `name`/`mobile`/`password`,
    which correctly assign without `const` just above them), so every later chain scenario that
    logs in as the Helper/Head chef/Manager (`helper-today`, `headchef-today`, `manager-home`, and
    everything chained after them) crashed logging in with `undefined` credentials. This had
    nothing to do with bases or low-stock — found only because this step needed those same role
    credentials for its own low-stock-permissions check, and `--only manager-home` reliably
    crashed before the fix.
  - **The signup rate limiter tripped repeatedly during this step's repeated local runs** (bases
    and low-stock both sign up a fresh Owner, low-stock adds 3 more team accounts). Made
    `signup_per_ip` configurable (`RATE_LIMIT_SIGNUP_PER_IP` env var, default unchanged at 32/hour)
    and set it high when starting the backend for this kind of verification session — e.g.
    `$env:RATE_LIMIT_SIGNUP_PER_IP=1000; npm run dev` (PowerShell) before a `flow`/`verify:ui` run
    that signs up more than a handful of accounts on one dev IP.
  Flows run: bases (create "Onion-tomato masala" — onion 450g/tomato 400g/oil 90ml/cashew 40g/
  garam masala 20g against the cloud_kitchen starter catalogue's own kg/L items, which store in
  base units regardless of entry unit — reopen it, use it in a dish at 200g/portion alongside one
  direct ingredient, reopen the dish and see both lines); low-stock (Owner sets a 3-day override
  and a 5kg fixed minimum on Rice, counts 3kg, sees the `low_stock` alert and the shopping list
  from both Stock and the Home nudge; Manager sees the list and uses the narrow "Low-stock alert"
  sheet; Head chef reaches the list via the Home nudge only, with no shortfall value and no
  `/stock` access; Helper has no entry point anywhere); `onboarding-diy` and `onboarding-menu`
  regression, both still green. **Not done**: the 320-1280px responsive audit for the 5 screens
  this step was asked to cover (bases list, base sheet, dish form's base picker, the threshold
  section, the low-stock screen) — ran out of time; no `responsive_check.mjs --screen` entries
  were added. **Also found, not fixed (needs its own step, not a small fix)**: deleting a base
  while it's in use has no UI at all — `bases.tsx`/`BaseSheet.tsx` never call `DELETE
  .../bases/<id>/`, even though the backend's 409-with-`confirm_unlink` refusal and the
  `deleteButton`/`deleteConfirmTitle`/`deleteInUseMessage`/`deleteConfirmButton` copy in
  `strings.ts` already exist for it.

- **Step 45b1c2b — Base delete UI, the base's own Used-in screen, the dish-form raw-equivalent
  note, Home's coverage banner, and the 320-1280px responsive audit Step 44v1 owed.** `BaseSheet`
  gained a Delete button (Owner-only, in-use or not) wired to the existing `DELETE
  .../bases/<id>/` 409-then-`confirm_unlink` endpoint, with a "Used in N dishes. Deleting removes
  it from them." confirm dialog when in use. New `settings/bases/[id].tsx` ("Used in") lists the
  dishes using a base (search/add via `PUT .../bases/<id>/used-in/`, edit grams, remove a dish);
  `settings/bases.tsx` moved to `settings/bases/index.tsx` to make room for it. `DishRecipeForm`
  shows a raw-equivalent note under each base line ("This dish uses about 90 g Onion, 80 g
  Tomato, ... through the base"), computed client-side from the base's own formula (mirrors
  `base_expansion.py`'s contribution math, nothing sent to the server). Home gained a "Recipes
  cover X% of your sales" banner (Owner/Manager via `reports.view`, reusing
  `reports/summary/?period=30d`'s existing `recipe_coverage_pct` — no new backend endpoint),
  tapping it opens `/settings/sell?filter=needs_ingredients` (not revenue-sorted — reusing the
  existing needs-ingredients filter was judged enough for this step rather than adding a new
  sorted-by-revenue read). `flow.mjs`'s `bases` scenario extended to cover delete-while-in-use,
  the Used-in screen, the raw-equivalent note and the coverage banner; `responsive_check.mjs`
  gained `settings-bases`, `base-used-in`, `stock-low-stock` routes and a `sheet-edit-base` sheet,
  plus `buildOwnerSession` now also creates a base, links it to a dish, and sets a stock item's
  low-stock threshold — all 6 screens this step covers (bases list, base sheet, base Used-in,
  dish form's base picker via `sheet-edit-sell-item`, the threshold section via
  `sheet-edit-stock-item`, `stock-low-stock`) pass clean at every width. **Still owed**:
  `setup/4.tsx`'s own dish form still doesn't pass `bases` (pre-existing gap, not this step's
  scope); the coverage banner's destination list isn't sorted by revenue.

- **Step EK-1 — Knowledge library + base-discovery skill (backend only, docs/BASES_PLAN.md).** New
  `backend/ai/knowledge/` (plain `<sector>.json` files — restaurant_cafe ships 8 base templates,
  portion defaults, and rules; any other sector falls back to an empty-but-same-shape library) and
  `ai/base_discovery.py`: `expand_dish_options` (deterministic, e.g. "Chicken (Manchurian/Chilli)" ->
  2 dishes) and `discover_bases` (library-first model call via new `AI_MODEL_KITCHEN`, cached by
  sector + dish-name-set hash, deterministic `sanity_check` afterward drops a base under the min-
  dishes rule and flags — never silently fixes — an off formula or implausible per-portion amount).
  New `scripts/ai_try_kitchen.py`, proved against real menus: Kavan found 5 bases (onion-tomato
  masala 8 dishes, Indo-Chinese sauce 10, frying batter 14, cooked rice 8, atta dough 6; correctly
  no makhani or ginger-garlic); FOMO (199 dishes after expansion) found 6, including makhani (4
  dishes — genuinely used there, unlike Kavan). The first prompt draft under-enumerated (found only
  1 base on a 100+ dish menu) until told explicitly to go through every template rather than stop
  after the first good match; also bumped `_MAX_TOKENS_KITCHEN` 4000->8000 after it silently returned
  zero bases (a max_tokens truncation that still parsed as valid-but-empty — the result's `usage.
  truncated` flag now surfaces this to the caller, same gap scanning's `incomplete` flag covers for
  menu reading). No endpoint/screen yet — EK-2/EK-3 own the confirm-and-create-real-Base flow.

- **Step EK-2 — Grouped-line extraction fix + classify-then-map (backend only, docs/BASES_PLAN.md).**
  Fixed a real pre-existing bug first: `check_ai_flow`'s own `owner_access` user was created via
  `signup_and_login` (which, Step F2, already auto-creates 1 business) and then explicitly created 3
  more, hitting the 3-business-per-user cap on the 4th — `npm run verify -- --area ai` had been
  unable to complete since Step C1 shipped. Fixed by reusing `chunk_business_id` where its own daily
  scan cap allowed, and a fresh signup (its own untouched business/cap) for the two checks that
  didn't fit. `schemas.ExtractedDish` gained `variant_position`("prefix"/"suffix")/`variant_prices` —
  the menu prompt now also recognises a heading-plus-separate-choices group (e.g. a "MANCHURIAN"
  heading over "Gobi/Paneer/Babycorn/Mushroom", or two price columns like a Veg/Chicken soup), never
  just a bare heading dish; `base_discovery.expand_dish_options` rewritten to build real dish names
  (and per-variant prices) from these fields instead of re-parsing the name string with its own regex.
  Replaced EK-1's free-form "ask the model for the whole base mapping" with classify-then-map: new
  `classification.py`'s `classify_dishes` has the model pick only a type (from `knowledge/
  dish_types.json`'s fixed taxonomy) + a family tag per dish, batched ~60/call and cached per dish
  name (`AiDishTypeCache`, reusable across menus/businesses in the same sector, unlike the per-menu
  `AiKitchenBaseCache`); `base_discovery.map_bases_from_classification` then looks the base and grams/
  ml per portion up deterministically from the sector's new `type_rules` (`family_overrides` for
  e.g. mutton 220g vs the type's 200g default) — the model never invents a formula or quantity anymore.
  `sanity_check`'s formula check now only flags OVER-yield (water removed from every template formula,
  noted in each template's own `notes` instead, so under-filling is expected, not an error).
  `used_by` rows carry a `family` tag so the owner can act on "all N Manchurian-type dishes" as a
  group (flagged as a simplification vs. true nested grouping — ran out of time for that). Real-run
  results (`scripts/ai_try_kitchen.py`, ~$0.16 total for both menus this step): FOMO (192 dishes, no
  bare-heading names) hit its sauce-base (38 vs ≥28 target) and batter (37 vs ≥28) targets and got
  fried rice right at 280g vs plain rice at 250g, but kept a 3rd makhani dish (Malai Paneer) the task
  expected classified elsewhere — only 2 genuine butter-style dishes, not 3. **Kavan missed its
  targets**: extraction returned 100 dishes (target ≥130, down from EK-1's 102-103) and — despite the
  new prompt and schema support, proved working via smoke tests and on FOMO — this real run still
  returned bare "Manchurian"/"Chilli"/"Pepper" dishes with no heading/variants structure at all
  (sauce base 18 vs ≥25 target, batter 24 vs ≥30), suggesting the model didn't recognise that
  specific menu's group layout rather than a schema/code bug. EK-3 should retry Kavan a few times to
  see if this is call-to-call variance or a layout the prompt genuinely doesn't cover, and decide
  whether a nested used_by grouping (vs. the flat `family` tag) is worth doing before the confirm
  screen.

- **Step EK-2d — A dish can use two bases (batter + sauce).** A dish got exactly one type before,
  so Chicken Chilli (battered AND sauce-tossed) could only map to batter OR sauce — the model's own
  pick swung wildly run to run (Kavan batter 14-20, FOMO batter 11-15/sauce 44-54, see EK-2c below).
  `DishClassification` gained an optional model-reported `secondary_type`; new deterministic
  `restaurant_cafe.json.rules.two_base_starter_rule` + `base_discovery._secondary_types_for` ADD
  whichever of fried_starter_dry/fried_starter_tossed isn't already the primary type to a dish naming
  both a protein/veg (chicken/fish/prawn/paneer/gobi/mushroom/baby corn) and a frying style (chilli/
  manchurian/65/pepper/lollipop/wings/finger/pakoda/fry) — model-independent, so run-to-run variance
  on this split can't starve either base; never touches a dish whose primary type already has no base
  (fries/nuts/mutton-fry/tandoori/soups/Thai unaffected). `map_bases_from_classification`'s new
  `add_mapping` dedups so a dish is never double-listed within the same base. New golden smoke case:
  Chicken Chilli/Gobi Manchurian/Prawn Pepper map to both batter and sauce; fries/soup/Thai curry map
  to neither. Real-run proof (`scripts/ai_try_kitchen.py`, 1 run each, ~$0.20 total): Kavan batter 40/
  sauce 45 (target 28-45/28-55 ✓), FOMO batter 41/sauce 54 (✓, right at the sauce ceiling), 0
  duplicates and 0 bare headings both menus, no fries/soup/Thai dish in any base either menu.
- **Step EK-3 — Recipe composer + ingredient resolver (backend only, docs/BASES_PLAN.md).** New
  `ai/recipe_composer.py`: `pick_best_sellers` (library-keyword-ranked shortlist, one AI call,
  deterministic category spread from each dish's own classify_dishes type, gaps filled from the
  ranked shortlist if the model under-picks); `build_families`/`compose_family_recipes` (one AI call
  per family of dishes sharing a recipe shape, capped at 25/menu — `_merge_small_families` exhausts
  same-`type` merges before ever merging across types; base grams/ml per portion are looked up
  deterministically, never asked of the model; a family recipe never repeats its base's own
  ingredients; an implausible quantity falls back to a flat default, flagged in `corrections`); new
  `AiFamilyRecipeCache` (per sector + family-members-hash, like `AiKitchenBaseCache`). `resolve_
  ingredients` merges near-duplicate names (Onion/Onions/Onion Chopped), matches the business's own
  stock items (fuzzy), and proposes new ones with a unit family and low-stock category guess, each
  carrying `used_in`. `suggest_setup(dishes, sector, business=None, menu_scan=None)` is the one
  orchestrator, optionally saving onto `MenuScan.result["setup"]`; writes nothing to StockItem/
  SellItem/Base — EK-4 owns applying it. `scripts/ai_try_kitchen.py --setup` real-run proof (2 runs
  each after fixing a same-type-merge bug found on the first Kavan run): Kavan 10 best sellers/5
  categories, 25 families, 93 ingredients (target ≤90, missed by 3), ~Rs 7.66; FOMO 10/5 categories,
  25 families, 89 ingredients, ~Rs 8.22 — both well under the Rs 15/menu cost target.
- **Step EK-3b — Per-member main items, 0-is-not-an-error, ingredient aliases, low-stock keyword
  fix.** Real EK-3 runs found families merged nonsensically and sharing one wrong main item (Gobi
  Pepper got Chicken's qty), 0 treated as an error (veg dishes got a phantom default protein), a real
  1,000 g tandoori chicken rejected, duplicate ingredients (capsicum/bell pepper, cooking/refined
  oil, Cooked rice listed as a buyable item), and cabbage/ginger/garlic mis-bucketed by substring
  keyword matching. Fixed: `FamilyRecipeSuggestion.members` — every family dish gets its own
  main_item_name/unit/qty (0/empty = genuinely not used, never defaulted; a veg name given a meat
  main item, or the reverse, is dropped and flagged `"check this"`); cap raised 25->60 (merging still
  exhausts same-type pairs first); a sector `ingredient_aliases` table (knowledge JSON) canonicalises
  near-duplicates and drops a cooked-derived name (the base already covers it); low-stock category
  now whole-word keyword matching, 4 reviewed buckets. Real-run proof (`ai_try_kitchen.py --setup`):
  Kavan 60 families, 95 ingredients (target 40-85, missed by 10), 0 corrections/flags, ~Rs 4.39; FOMO
  60 families, 118 ingredients (missed, target scaled for the old 25-cap), 0 corrections/flags, ~Rs
  21.85 (missed — 56 family calls alone at ~Rs 0.27/call consume the whole Rs 15 budget on a
  114-family raw menu; the cap-60 instruction and the Rs 15 target are in direct tension on a dense
  menu, not something this step's code can reconcile). **Not done** (scope cut for the 45-minute
  limit): drink sub-typing, the merge-only-same-bases-and-main-item-pattern restriction, the
  re-ask-once-on-mismatch flow (drops and flags instead), and dish-list source-line tracking (only a
  repeated-word safety net was added to `base_discovery.dedup_dishes`).
- **Step EK-3d — Dish list leftovers, family names, final aliases.** Real runs (setup3) found: (1)
  first-pass dishes surviving next to the group pass's own dishes for the same table — a whole garbled
  blob ("Fried Rice/Noodles Veg/Egg/Chicken/Mixed (...)") and, more commonly, a first-pass dish keeping
  the heading's own compound slash text ("Fried Rice/Noodles Chicken") beside the group's two clean
  dishes ("Fried Rice Chicken" + "Noodles Chicken"); word-order duplicates ("Manchurian Gobi" surviving
  over the group's "Gobi Manchurian"); (2) a variant already inside its own heading glued on a second
  time ("... Drums of Heaven"), and a repeated 2-word phrase ("Masala Fry Masala Fry"); (3) a bare
  heading-only dish beside its own Veg/Chicken sibling (bare "Sweetcorn Soup"); (4) a "Mixed" dish
  wrongly given a single protein as its main item; (5) duplicate family display names (two dish types
  sharing one AI family tag) and misleading groupings (Fish Fingers/Golden Fry Prawns landing in a
  "Prawn Pepper family" on the strength of sharing only one of its two words); (6) 6 more duplicate
  ingredient names (turmeric/turmeric powder, hung curd/curd, tomato sauce/ketchup, rice/basmati rice,
  chilled milk/milk, vanilla ice cream/ice cream). Fixed: `base_discovery._is_blob_leftover` drops both
  leftover shapes (whole-blob and compound-heading-residue, the latter needed stripping a real
  parenthetical like "Mixed (Egg, Chicken, Pork, ...)" before comparing tokens); `apply_groups` also
  drops a first-pass dish whose `_dedup_key` matches a group dish (word-order ties now always resolve
  to the group's name); `expand_dish_options` drops a variant already contained in its own heading;
  `_drop_repeated_word` now collapses a repeated 2-word phrase, not just a single word; new
  `_resolve_slash_name` keeps a lone "A / B" as one dish — collapsed to the fuller half + a "check
  this" note when the two sides share a real word (two styles of one dish, e.g. "Fish Masala Fry /
  Tava Fry" -> "Fish Masala Fry"), kept combined and unflagged when they share nothing (two names for
  one dish, e.g. "Chicken Lollipop / Drums of Heaven"); new `_drop_bare_duplicates` drops a bare dish
  beside a sibling adding exactly one option word (veg/nonveg/chicken/egg/mixed/prawn/red/green);
  `compose_family_recipes` drops a "Mixed" dish's main item silently (not through the flagged mismatch
  path — this is expected, not ambiguous); `build_families`'s new `_family_outliers` pulls a dish out
  of a group it doesn't share the group's own majority word signature with (3+ member groups only —
  too few to tell a real signature from noise otherwise) into a type-based fallback bucket ("Fried
  starters" for starter types), and any two families still sharing one display name are merged; 6 new
  `restaurant_cafe.json` aliases (bare "rice"→"Basmati rice" kept EXACT-match only, like the existing
  "oil" case, to avoid re-introducing the EK-3c "Rice flour" bug) plus `never_merge` protection for
  Kashmiri red chilli vs red chilli powder and soy sauce variants, and a base already carrying
  Dark/Light soy sauce now also excludes a generic "Soy sauce" from its family's own ingredients (not
  one of the lettered fixes, a Finding 5 clarification). Found and fixed one bug outside the finding
  list during the real-proof polish pass: `ai_try_kitchen.py`'s own `raw_dishes` construction was
  silently dropping `variant_position`/`variant_prices` before they ever reached
  `expand_dish_options`, undermining Fix B's "no separate prices" check for every real run through that
  script. Real-run proof (`ai_try_kitchen.py --setup`, `_private/kavan_setup4.txt`/`fomo_setup4.txt`):
  Kavan 135 dishes (target 125-140), FOMO 204 (target 190-215); both 0 duplicate family names, 0
  leftover "Fried Rice/Noodles <type>" dishes, 0 repeated-phrase names, 0 bare-vs-specific pairs, 0
  family-level flags, all 6 alias pairs merged; cost Kavan ~Rs 5.94, FOMO ~Rs 10.14 (well under the
  Rs 30 target). Missed on both (pre-existing EK-3c target, not in this step's scope): the 40-85
  distinct-ingredient range — Kavan 89, FOMO 112, a dense real menu's genuine raw ingredient count.
  **Not done** (scope cut for the 45-minute limit): true per-menu-line source-line IDs (apply_groups
  still matches by name/token overlap, not a model-tagged line id — the same gap EK-3b already
  deferred); re-running the merge/categorise AI call to account for the newly-split "Fried starters"
  fallback family's own ingredients separately from its old misleading family (ingredients still
  resolve fine, just via whichever family the dish ends up in).
- **Step EK-3c — Ingredient merging, low-stock category fixes, a real spice list.** Real runs found a
  bad alias ("rice" wrongly merged Rice flour into Basmati rice), 15 duplicate names still listed
  separately, several categories wrong (coconut oil/tomato sauce fresh_semi, coriander powder/bread
  crumbs perishable, babycorn/pork/watermelon/etc. dry_staples), Water/Ice/Ice cubes listed as stock
  items, and the curry base's generic "Spices 20g" an owner can't buy. Fixed: removed the bad alias
  and added a sector `never_merge` list (rice flour≠rice, chilli powder≠green chilli/chilli sauce,
  lemon≠lemon juice, coconut≠coconut milk/oil, cream≠cream cheese, chicken≠chicken wings, ice
  cream≠ice); one new `AI_MODEL_KITCHEN` call (`provider.merge_ingredients`) groups remaining
  duplicates and tags every item's category, applied only when `_group_is_safe` (same unit family, no
  never-merge conflict) — real-run testing found the first `_MAX_TOKENS_MERGE` (3000) silently
  truncated to zero groups on a ~100-item menu (the schema's safe empty-list default masked it),
  raised to 8000; `_guess_low_stock_category` now checks dry_staples before perishable/fresh_semi (a
  processed form must win over the fresh thing it's made from) plus an expanded keyword table; Water/
  Ice/Ice cubes excluded entirely from the ingredient list; the onion-tomato masala formula's "Spices"
  split into garam masala/coriander powder/turmeric/red chilli powder (still 20g). Real-run proof
  (`ai_try_kitchen.py --setup`): Kavan 91 ingredients (was 95), 3 merges, 0 Water/Ice, Rice flour
  still separate, ~Rs 5.89; FOMO 114 (was 118), 5 merges, ~Rs 12.65 — the merge call itself costs well
  under Rs 3/menu (family recipes were all cache hits); missed the 40-85 distinct-ingredient target on
  both (unrelated pre-existing target, a dense real menu genuinely has this many raw ingredients).
  **Not done** (scope cut for the 40-minute limit): quantity summation across a merged group (no
  existing code path tracks per-ingredient quantities at all, so there was nothing to sum); the merge
  call isn't itself cached, so it re-runs (and finds a slightly different, always-safe set of merges)
  on every call.
- **Step EK-2c — Remove duplicate expansion, fix names/splits, refine types.** Two real bugs fixed:
  (1) the first pass's own inline-variant expansion and the dedicated group pass could both expand
  the same heading, producing duplicates/garbled names ("Gobi Manchurian/65 65") — `apply_groups` is
  now the single source of truth (drops the first pass's matching expansion, drops a leftover bare
  choice-word fragment from the same table like "Veg" beside "Fried Rice Veg", then `dedup_dishes`
  merges anything still duplicated by word order/casing); `expand_dish_options` drops a self-duplicate
  variant. (2) The group pass's prefix/suffix label was unreliable (wrong word order) — it now returns
  each group's own final dish names directly, letting it enumerate a two-axis table ("Fried Rice/
  Noodles" x "Veg/Egg/Chicken/Mixed") as 8 real dishes in one pass. New no-base types
  (`plain_fried_snack`/`dry_masala_fry`/`gravy_thai`/`butter_garlic`/`bread_maida`) plus
  `restaurant_cafe.json`'s `keyword_type_overrides`, applied deterministically after classification
  so the model can't misplace malai/naan-kulcha/Thai-curry/butter-garlic/fries/mutton-fry dishes.
  Real-run proof (`scripts/ai_try_kitchen.py`, 2 runs each, ~$0.36 total): Kavan 140/140 dishes
  (target 125-145 ✓), FOMO 207/205 (target 195-215 ✓), 0 duplicates and 0 bare headings every run,
  no makhani base either menu, Thai curries confirmed off the Indian curry base on FOMO (it has no
  naan/kulcha/fries dishes to exercise those rules — covered by new smoke fixtures instead). **Missed
  target, not fixed**: sauce-base/batter split — Kavan run 1 sauce 38/batter 14, run 2 (after
  retuning `CLASSIFY_SYSTEM_PROMPT`'s wet/dry wording) sauce 31/batter 20; FOMO run 1 sauce 54/
  batter 11, run 2 sauce 44/batter 15 — target was 28-38 each. Both of this step's two allowed design
  attempts went into this; the model keeps funnelling most Indo-Chinese starters into the sauce-coated
  type over the dry one even after the prompt clarified the distinction, which prior steps (EK-2/
  EK-2b) also saw swing wildly run to run on the same menu — likely inherent model variance on this
  specific split, not a code bug, but not confirmed. Next step should try a few more real runs before
  touching the prompt again, or accept the split as a soft target.
- **Step EK-2b — Grouped-line extraction works on designed menus (Kavan).** Attempt A (of the task's
  two allowed): a dedicated second pass (`extract_menu_groups`/`GROUP_SYSTEM_PROMPT`, new
  `ai/schemas.ExtractedGroup`) re-reads the same file(s), focused only on heading-plus-choices
  groups — fixes the real failure: a designed, multi-column menu (headings/choices/prices on separate
  lines) still left a bare "Manchurian"-style dish with no variants from the combined EK-2 pass alone.
  New `base_discovery.apply_groups(dishes, groups)` drops that bare leftover and adds the real
  combined dish(es) via the existing `expand_dish_options`; wired into `extraction.
  run_menu_extraction` itself (one extra AiUsage row per page-chunk — `check_ai_flow`'s chunk/retry
  call-count assertions updated to match, new `FORCE_BARE_GROUP` smoke case proves `apply_groups`).
  Real-run results (`scripts/ai_try_kitchen.py`): Kavan, 3 runs — 168/172/169 dishes (target >=125),
  0 bare heading dishes every run, sauce base 59 dishes/batter 41 dishes (both well past the >=25/
  >=30 target). FOMO regression (1 run): 225 dishes, 0 bare headings, sauce 43/batter 42 (both past
  the >=28 target); makhani still maps 3 dishes (target <=2) — Malai Paneer is the extra one, the
  same pre-existing classifier quirk EK-2 already found ("malai" groups it with butter-chicken/
  paneer-butter-masala under `gravy_makhani`), unrelated to and unchanged by this step. Total real-run
  cost ~$0.24 across all 4 runs. `npm run verify -- --area ai`'s own "python" isn't the project venv
  in this shell — ran `.venv/Scripts/python.exe scripts/smoke.py --area ai` directly instead
  (pre-existing environment quirk, confirmed unrelated to this step).

## Permission table

`backend/businesses/permissions.py` is the one place roles map to permission strings — every
business-scoped endpoint checks a permission, never a role name directly. Step 23a: the Owner's
column is `ALL_PERMISSIONS` computed, not hand-listed — restrictions only apply to the three roles
below it, and a permission added for any of them reaches the Owner automatically. Manager/Head
chef/Helper are still a draft, a decision for the product owner to review, not decided unilaterally:

| Permission | Owner | Manager | Head chef | Helper |
|---|---|---|---|---|
| `purchases.view` | yes | yes | no | no |
| `purchases.create` | yes | yes | no | no |
| `purchases.edit` | yes | no | no | no |
| `purchases.delete` | yes | no | no | no |
| `stock.view` | yes | yes | no | no |
| `team.manage` | yes | no | no | no |
| `team.view` | yes | yes | no | no |
| `settings.manage` | yes | no | no | no |
| `stockitems.manage` | yes | no | no | no |
| `stockitems.thresholds_manage` | yes | yes | no | no |
| `stock.low_stock_view` | yes | yes | yes | no |
| `sellitems.manage` | yes | no | no | no |
| `business.manage` | yes | no | no | no |
| `counts.create` | yes | no | yes | yes |
| `counts.review` | yes | yes | no | no |
| `counts.status` | yes | no | yes | no |
| `wastage.create` | yes | no | yes | yes |
| `wastage.view_all` | yes | yes | yes | no |
| `wastage.view_own` | yes | no | no | yes |
| `wastage.view_value` | yes | yes | no | no |
| `wastage.delete` | yes | no | no | no |
| `sales.view` | yes | yes | no | no |
| `sales.create` | yes | yes | no | no |
| `sales.delete` | yes | no | no | no |

Notes for the product owner, not decided unilaterally:
- **Manager has `counts.review` but not `counts.create`, and `wastage.view_all`/`wastage.view_value`
  but not `wastage.create`** — matches the design (Manager oversees, doesn't do the daily physical
  jobs). Worth confirming that's actually the intended split and not just what the design happened to
  show.
- **`counts.status` (team-wide "X of Y items counted today") is Head-chef- and Owner-only, not
  Manager** — Helper's Today screen only ever shows their own task, never team-wide numbers. This is
  a real, deliberate distinction from `counts.create` (which Head chef and Helper both have), not an
  oversight.
- **The late-count reminder (`POST counts/remind/`) is hardcoded Owner-only on the server** — there's
  no permission string for it, the same way `team.manage`/`settings.manage` writes already were
  before this table existed. Worth deciding if that should become a real permission instead.
- **Settings** gained `closing_count_hour` (default 20, i.e. 8 PM) alongside the existing
  `count_deadline_hour` (default 11 AM, now specifically the *opening* count's deadline) — both still
  Owner-only to view or change.
- **Step 14: `sales.view`/`sales.create` given to Manager, `sales.delete` kept Owner-only** —
  mirrors the purchases split (Manager records, Owner is the only one who can undo a record), not
  something decided unilaterally. Head chef and Helper get neither: sales recording was built as an
  Owner/Manager job, the same way counts/wastage were built as a Head-chef/Helper job — worth
  confirming that's the intended shape, not just what was easiest to build.

## Route map

Every screen, how it's reached, and where it leads. `/dev/kit` and `/dev/health` are intentionally not
linked from the live app — developer-only tools, reachable only by typing the URL, and they redirect to
`/` outside a development build.

| Screen | Route | Reached from | Leads to |
|---|---|---|---|
| Dispatcher (no UI) | `/` | Typing the URL | Loading screen, then: signed in → wherever `nextRouteAfterAuth` says (`/home`, `/setup/<n>`, or `/setup/done`); signed out on web → the landing page (`EXPO_PUBLIC_LANDING_URL`, a full page navigation out of the app); signed out on native → `/login`. Offline with no stored session → a retry screen, not a dead navigation. |
| Log in | `/login` | The landing page's "Log in"; "New here? Create an account" on `/signup` | On success, wherever `nextRouteAfterAuth` says; "New here?" → `/signup`; "Back to website" (web only) → the landing page |
| Create account | `/signup` | The landing page's "Start free" (hero, nav, sticky); "New here?" on `/login` | On success → `/login` (prefilled, with a banner); "Already have an account?" → `/login`; "Back to website" (web only) → the landing page |
| Home | `/home` | Post-login/signup once onboarded; "Go to Home" on `/setup/done`; "Save and finish later" on any setup step | "Continue" on a skipped step in the checklist → `/setup/<n>`; "Log out" → `/login` |
| Setup steps 1–6 | `/setup/1` … `/setup/6` | `nextRouteAfterAuth` resuming a wizard in progress; Next/Back between steps; `/home`'s "Finish setting up" checklist | Next step, previous step, `/home` ("finish later"), or `/setup/done` after step 6 |
| Setup done | `/setup/done` | Finishing or skipping step 6 | "Go to Home" → `/home`; "Add today's opening stock" is disabled with a "Coming soon" label (stock tracking isn't built yet — see Not built yet) |
| Component kit (dev) | `/dev/kit` | Typing the URL in a dev build | Not part of the real app's navigation |
| Health check (dev) | `/dev/health` | Typing the URL in a dev build | Not part of the real app's navigation |
| Not found | any unknown path | A bad or stale link | "Go to Home" → `/home` |

**Dead ends found:** the root route itself — `/` showed the Step 1 health screen with nothing that led
into the app, and the landing page's signup buttons only scrolled to its own lead-capture form instead
of reaching the real app. Both are fixed above. Nothing else goes nowhere: the signup screen's
Privacy/Terms text and `/setup/done`'s opening-stock button are both deliberately inert, not broken, and
both say so in the UI.

## Not built yet

- **OTP provider** — signup/login use a password/PIN only; no SMS OTP integration.
- **Forgot password** — no reset flow of any kind.
- **Forced change on first login** — `must_change_password` is set and cleared by the Owner's
  add/reset/role-change flows, but nothing in the login flow actually prompts a Manager to change it.
- **Account screen** — no screen to change your own password, or to request account deletion.
- **Logo delete** — a business logo can be uploaded and replaced, but not removed back to no logo.
- **Per-process rate limiting across multiple workers** — the current rate limiter is in-process memory;
  it needs a shared cache (e.g. Redis) before running behind more than one worker process.
- **Privacy / terms URLs** — not set, so the signup consent checkbox shows "Privacy policy" and
  "Terms" as plain muted text, not a link (`mobile/src/config.ts`'s `LegalLink` already degrades to
  this on purpose rather than linking to a placeholder — set `EXPO_PUBLIC_PRIVACY_URL` /
  `EXPO_PUBLIC_TERMS_URL` once real pages exist).
- **A legacy/ code reuse plan** — `legacy/` (the earlier multi-tenant restaurant SaaS build) is kept
  intact and untouched; nothing in the current app reads from or depends on it, and no decision has
  been made about reusing any of its code. Do not delete it.
- **Account screen's "Switch business"** — the profile sheet's picker only reorders the signed-in
  user's own `businesses` list client-side (so the rest of the app treats the chosen one as current);
  there's no dedicated multi-business management screen.
- **Sales file upload (Petpooja)** — Step 14 deliberately built manual sales entry only, no upload
  button or upload screen; a later step may add bulk/file-based sales import.
- **AI/scan recipe estimation — guided ingredients flow.** Step C2a built the menu upload/review/
  save screens (dishes only, no ingredients — `recipe_status: none`). `RecipeStatus.UNCONFIRMED` and
  `DishRecipeForm`'s `stepLabel`/`onSkip` card-flow props exist as extension points but nothing
  creates or drives the recipe-suggestions call or a guided per-dish ingredients flow yet — Step C2b,
  which also owns best-sellers.

- **Step EK-4a — EK setup runs as a real job, backend only.** New `EkSetupRun` (one per MenuScan,
  OneToOne), `POST`/`GET businesses/<id>/ai/menu-scans/<scan_id>/ek-setup/` (Owner-only, same
  monthly cap and `AI_DAILY_SCANS_PER_BUSINESS` bucket as menu scans; a second POST returns the
  existing run, never a second AI call). Input is the business's own current active sell items (an
  owner's edit/deletion is respected with no FK back to the scan needed); `ai/ek_setup.py` maps
  `suggest_setup`'s result to dish ids and formats every quantity via `stock/units.py` — never cost,
  model names or vendor wording. `run_ai_jobs` now also polls EkSetupRun (same heartbeat/10-minute
  stuck-`running` recovery/per-job try-except as MenuScan). New `scripts/ai_try_ek_setup.py` (real
  key, HTTP end to end: scan, confirm dishes, start+poll EK setup). Proved via `verify --area ai`'s
  new `check_ek_setup_flow` (AI_FAKE).
- **Step EK-4a2 — fixed the real-key `ai_provider_error`/`timeout` failures.** Two causes: `heartbeat`
  was only set once at job start, so the worker's 10-minute stuck sweep killed a run genuinely still
  working through a real menu's many family calls; and a single transient provider failure (429/529/
  timeout) anywhere in those calls aborted the whole run. Fixed: `suggest_setup`'s `on_progress`
  refreshes the heartbeat per stage/family; `provider/base.py` retries a provider-call failure once
  (backoff) before the fallback model, logging stage/model/exception/status; a family that still
  fails is skipped (flagged "check this", not invented), failing the run only past 20% of families
  failing; best-sellers/merge degrade to their existing deterministic fallback instead of raising.
  New `EkSetupRun.error_detail`, result's `incomplete`/`dishes_without_suggestion`. Proved via
  `check_recipe_composer_flow`'s new 3-of-20 failure scenario (`FORCE_PROVIDER_ERROR`) and a real-key
  run on `_private/menus/kavan.pdf` (104 dishes): 101s total, 60 families, 0 unmapped, incomplete:
  false, ~$0.18 spend.
- **Step EK-4b — apply the owner's confirmed EK setup, backend only.** New `POST
  businesses/<id>/ai/menu-scans/<scan_id>/ek-setup/apply/` (Owner-only, run must be DONE);
  `ai/ek_apply.py` creates StockItem/Base/SellItem rows for the owner's final payload in one
  transaction — only ingredients a kept, dish-linked base or a selected recipe actually uses; a base
  only if a recipe created in the same call links to it; a dish's recipe as `RecipeStatus.
  UNCONFIRMED`, never touching one already `CONFIRMED` (skipped + reported). New `ek_key`
  (StockItem/Base/SellItem) scopes idempotency to one run — a repeat call creates nothing new, only
  replaces its own still-unconfirmed rows; a name clash or other DB error rolls the whole call back
  (400, never a raw 500). New `EkSetupRun.applied_at`/`applied_by`. Response reuses `reports.service.
  _recipe_coverage_pct`. Proved via `verify --area ai`'s new `check_ek_setup_apply_flow` (the exact
  chicken-curry base-formula regression from the brief) and `scripts/ek_apply_local_proof.py` against
  the real `kavan.pdf` run already in the local DB (42 items, 5 bases, 19 recipes applied; idempotent
  on replay).
- **Step EK-4c-1/1b — the EK setup client screens.** `mobile/app/menu-scan/ek.tsx` (reached from
  `review.tsx` after dishes are confirmed): progress, "Things you make in batches" (keep/remove a
  base, edit/add/remove its lines via `QuantityInput`, "Used in" dish checklist), "Which dishes
  should we set up first?" (best sellers). `src/screens/ekSetupStore.ts` holds the owner's edits
  (persisted, resumes after refresh) and builds EK-4b's apply payload — not called yet. 1b fixed two
  bugs: the progress screen only adds a soft "taking longer" line past `EXPO_PUBLIC_EK_SETUP_
  SLOW_AFTER_MS` (60s) and only offers Retry/Continue-without past `..._STUCK_AFTER_MS` (6 min, was
  wrongly 60s); Retry now re-runs the whole start-and-poll effect (an `attempt` counter in its deps)
  instead of its own separate POST, so it actually resumes polling after a failure. New `flow.mjs`
  `ek-setup` scenario (`verify:ui`) drives the full screen set incl. the failed/cap-reached states.
- **Step EK-4c-2 (part, recipe cards only) — "Check the recipes" screen.** `ek.tsx` step 3: one card
  per family with a selected dish (tick/untick a member, edit its main item's qty, the family's
  shared batches-used portions and other ingredients — add/remove, same picker as a base's formula);
  a selected dish with no family gets a gentle note instead. `ekSetupStore.ts` gained `EkFamilyDraft`
  + mutators, `draftFromResult` now builds `families`, `buildApplyPayload`'s recipes carry
  `main`/`bases`/`others` per EK-4b's shape. Best sellers' Continue now goes to step 3.
  `flow.mjs`'s `ek-setup` scenario extended to cover the new screen.
- **Step EK-4c-2 (part 2) — apply, success and hand-off.** `ek.tsx`'s `ApplyStep` (reached via local
  `showApply` state, not a numbered step): summary ("N dishes, N batches, N ingredients") + "Set up
  my kitchen" (`POST .../ek-setup/apply/`), then success (counts, skipped items with plain reasons,
  an estimate note) or a retryable error, draft untouched either way until success. On success:
  clears the saved draft, seeds `ekAppliedCoverageStorage` (`home.tsx` reads it once — a just-
  applied recipe is UNCONFIRMED, so the live reports-based coverage banner wouldn't show it yet),
  then hands off to `/count` if today's opening count is still due, else `menu-scan/done.tsx` (new
  `?suggestCount=1` adds a prominent "Count your starting stock" button there). `flow.mjs`'s
  `ek-setup` scenario extended: summary/success screenshots, a real apply round-trip (only-used
  items created, recipes UNCONFIRMED, edited qty in base units, repeat-apply creates nothing new).
  Step 4 "Ingredients EK found" (review/rename/remove before the summary) still isn't built — out of
  time this step.
- **Step O2 — the quick path skips the DIY steps it already answered.** A successful EK apply now
  marks onboarding steps 3 ("What you buy") and 4 ("What you sell") `done` and brand's own Next
  skips straight to team when 3 is already done; a failed/declined EK setup instead falls back to
  step 3 only (never 4 — dishes already exist). `routing.ts`'s `nextRouteAfterAuth` resumes mid-scan
  at `/menu-scan` and, via a reused step-4 marker, at `/count` right after an apply; new
  `wizardStepDisplay` gives the quick path its own shorter "Step n of m" (4, or 5 if the buy
  fallback ran) instead of the DIY wizard's fixed 6. Home/`setup/done.tsx`'s "still to do" list is
  unaffected (these are marked `done`, not `skipped`).
- **Step O2b — finish the menu path.** Closed Step O2's known gap: `count.tsx`'s `submit` now finishes
  onboarding right after a first-ever ("starting stock") count succeeds, if it isn't already complete
  — any still-`todo` step (1-2 forced `done`, 3-6 `skipped`, same statuses Settings' own skip buttons
  use) then `onboarding/complete/`, best-effort or a reload just resumes the wizard as before — so a
  business that closes the app only after finishing the count (quick path) no longer resumes at
  `/count` again; "Go to Home" lands on a real, complete Home for both the quick and DIY paths.
- **Step S2 — "Record a sale" hub, front end only.** New `mobile/app/record-sale.tsx` (Owner/Manager,
  `sales.create`): Record manually (opens the unchanged manual flow) · Import invoice/Create invoice/Upload daily sales
  report, each "Coming soon" (badge + a sheet pointing back at Record manually, no
  navigation). Home's quick action and Sales' own button now route here (`?returnTo=home|sales`)
  instead of opening `RecordSalesSheet` directly; back and a successful save both return to whichever
  screen opened it (a `?saved=sales` flag triggers that screen's own existing toast/reload, since
  expo-router's web Stack doesn't remount on the way back). No footer note — the manual flow saves
  immediately with no review/confirm step, so the design's "nothing is added yet" copy would be untrue.
  The "single surviving option skips the hub" rule has no role to trigger it today (every role with
  `sales.create` is Owner/Manager, neither `isLimitedRole`), so it's left undone rather than guessed at.
- **Step S3a — hub v2 + invoice decisions.** `record-sale.tsx` retitled "Record sales"; two sections
  ("ADD ONE SALE": Record manually, Import invoice (was "Scan invoice"), Create invoice · OR · "ADD A
  FULL DAY": Upload daily sales report). Only Record manually is live; the rest stay "Coming soon".
  Strings in `strings.ts` `saleHub`. AP's six invoice decisions are appended to `docs/design/invoice_audit.md`.
- **Step S3b — Create Invoice backend.** New `invoices` app per `docs/design/invoice_audit.md`. `Sale` allows many rows per item+date, so each line owns its own new Sale (source `invoice`, amount before tax); void soft-deletes exactly those rows. Number `EK_<business id>_INV-000001` from a per-business `InvoiceSequence` locked in the same transaction as the save (no gaps, no dupes); `Idempotency` key returns the first invoice on a retry. Tax is a flat rate added on top, off by default (`BusinessSettings.invoice_*`). Dev SQLite now uses `transaction_mode=IMMEDIATE` so concurrent saves queue. Smoke: `--area invoices`. No mobile, AI or images yet.
- **Step S3b-fix.** Sale writing now lives in `sales/service.py` (`validate_lines`, `record_sales`, `business_today`), called by both the manual flow and `invoices/service.py`. Invoice errors are 400 with `field_errors`/`row_errors`; phone stored `+91XXXXXXXXXX`; client amount/totals are checked, never trusted; `date_is_old` (>7 days); list filters `status`/`date`/`date_from`/`date_to`; void reason is optional and a repeat void returns 200; list/detail need `sales.create`. One audit entry per invoice (`invoice.create`/`invoice.void`). `.gitignore` now covers logs and SQLite backups.
- **Step S3c — Create invoice screens + invoice settings.** Hub's Create invoice card is live (`/invoices/new`, `?returnTo=home|sales`); Import invoice and the daily report stay Coming soon. Form -> review -> success/already-created; totals in whole paise matching the backend (new `check:invoice-parity` is part of `npm run check`); draft and one idempotency key kept on the device until created or cancelled; 400 field/row errors mapped to fields; any other failure shows a plain banner + Try again with the same key. `GET invoice-settings/` now readable by `sales.create`. Not built (next step): Recent invoices (a Coming soon sheet), WhatsApp/Print, invoice detail/void screens. Not checked by eye in a browser.
- **Step S3d — invoice manage.** Recent invoices, invoice detail, Owner-only void (reason optional, Send/Print hidden once void), WhatsApp send (wa.me with +91 number; with no saved phone a sheet asks for one, used for that send only, not saved) and browser print of a 58mm receipt, all from one bill text builder that reads address/phone/GSTIN from invoice settings at send/print time. Success and already-created screens got the same two buttons. No backend change (the list already returns lines, so item count = lines). Not checked by eye in a browser. Printing needs the web app.
- **Step S3c-fix — Add item quantity + full invoice preview.** Add item sheet: each row has a - qty + stepper (whole numbers, default 1; the bill's own rule, though the manual sale sheet also allows decimals) and an Add button; adding an item already on the bill adds to its line; the sheet stays open, rows show "On bill: N" and Done reads "Done (N items)". Success and already-created screens now show the whole invoice through one `src/invoices/InvoiceBody.tsx`, shared with invoice detail (replaces `InvoiceItemsCard`). Not checked by eye in a browser.
- **Step S3f — payment screens.** Create invoice form has a Payment card (Unpaid default; Paid needs Cash/UPI/Card/Bank transfer and, for non-cash, a proof photo uploaded straight away; Review is blocked with "Add the payment proof to continue." until it is there); the review screen shows the payment row; invoice screens show a Paid/Unpaid pill, View payment proof (fetched with the token into a full-screen viewer), "Proof photo removed" and the same-photo warning; detail has Mark as paid and (Owner) Mark as unpaid; Recent invoices has Paid/Unpaid pills and a payment filter; WhatsApp/print bill text carries the payment line. Payment is never described as affecting sales or stock. Not checked by eye in a browser (an uploaded photo's thumbnail is only shown in the session it was picked; after a reload the draft shows "Photo added" because only the proof id is kept).
- **Step S4a — Import invoice: upload + read (backend).** One bill per upload (JPEG/PNG/WebP or a PDF up to 3 pages / 10 MB). Images are compressed and kept privately (same pipeline and retention as payment proofs); a PDF is read but never stored. A worker job (like menu scan) returns a DRAFT with the printed bill number, date (printed + ISO, day-first), lines, items total, discounts, tax lines, round off, grand total, payment mode, reprint flag and per-field confidence; customer name/phone/address and the restaurant's GSTIN are excluded by prompt and schema. Unreadable bills fail `NOT_READABLE` with a reason. Own daily cap `INVOICE_IMPORT_DAILY_CAP` (default 30; separate from menu scans), `AiUsage` kind `invoice_read`, same-photo warning, stale unconfirmed imports abandoned by the purge. Checks: `--area invoice_import` (AI_FAKE only). **To add by hand to the example env files (names only): `INVOICE_IMPORT_DAILY_CAP=30` and `AI_MODEL_INVOICE=claude-haiku-5-5`.** Matching, duplicate-bill/total checks and confirm/post are the next step.
- **Step S4b — Import invoice: matching + checks (draft only).** After the read, each bill line gets a match (remembered alias, charge word / not-an-item, exact, fuzzy, then one AI call for the rest whose pick is always "check this match") and the draft gets a `checks` list (date missing/future/old, bill number, line amount, items and grand totals added up from the printed numbers with tolerances (never recomputing tax), reprint, low confidence, zero match). New `SellItemAlias` table (created by the confirm step later). `scripts/ai_try_invoice.py` gained `--model` and `--business <id>` (read-only matching against that business's items). Checks: `--area invoice_import`. **To add by hand to the example env files (names only): `AI_MODEL_INVOICE_MATCH` (defaults to `AI_MODEL_INVOICE`; also `INVOICE_IMPORT_DAILY_CAP=30`, `AI_MODEL_INVOICE=claude-haiku-5-5` from Step S4a if not yet added).** Confirm/post is the next step.
- **Step S4c — Import invoice: confirm + post (backend).** `POST .../invoice-imports/<id>/confirm/` turns the owner's per-line decisions into an `imported` invoice (same EK_<id>_INV- sequence, printed totals kept, bill discount shared across the recorded lines so sales add up to items total minus discount) and one Sale per item line, all in one transaction using only the server's draft. Duplicate bill / possible duplicate / same photo are detected (on read and again at confirm) and need `add_anyway`; payment uses the Create invoice rules; "Remember this match" writes `SellItemAlias`. Invoices gained source, printed fields, partly-recorded and line kinds (not_item / skipped lines have no sale); list `?source=` and `invoices/<id>/bill-photo/`. LOW_CONFIDENCE now ignores values that were not reported. Checks: `--area invoice_import`. Not covered: a forced late failure inside the transaction (early failures and simultaneous confirms are tested; the atomic block covers the rest).
- **Step S4d — Import invoice screens, part 1 (photo to success).** The hub's Import invoice card is live and opens `/import-invoice`: pick or take a photo (resized to ~1600px) or choose a PDF, preview, upload, wait while the bill is read (resumes after a reload), then review it (date, bill number, photo viewer, each line's match with Confirm / Change / Pick the item / Not an item / Skip, printed totals, warnings from the server's checks, duplicate and partial ticks) and confirm. Success shows the full invoice with a "From a bill" badge (and "Partly recorded"); no WhatsApp/print. Not in this part: the payment card, imported invoices in Recent invoices / detail, "View earlier invoice" links. Not checked by eye in a browser.
- **Step S4e — Import invoice screens, part 2.** Review has the optional Payment card; duplicate and same-photo banners link to the earlier invoice (Back returns to the saved review); Recent invoices shows imported rows (From a bill, printed bill number, N of M items, Partly recorded) with a source filter; imported invoice detail shows the printed bill number/date, a "Not recorded" audit section and the bill photo (or "Photo removed"). Dev switch: env `AI_FAKE_DEFAULT_FIXTURE` (default `fomo_14753`; only with AI_FAKE on) so the UI can run the whole import with no AI cost; `node scripts/import_ui_try.mjs` ran the whole flow in a real browser (signup, 4 items, choose photo, review, confirm, success, Recent invoices, detail): passed. **Add by hand to the example env files (names only): `AI_FAKE_DEFAULT_FIXTURE=fomo_14753`** (with `AI_MODEL_INVOICE_MATCH`, `INVOICE_IMPORT_DAILY_CAP`, `AI_MODEL_INVOICE` if not yet there).
- **Step S4f — bill reading hardening.** Prompt version 2: "Taxable value", "Net amount", "Sub total", "Total before tax" and similar are not tax lines. Server guard in `ai/invoice_schema.py` drops any tax line whose normalised label is one of those (label only, never the amount) and logs how many. `AI_MODEL_INVOICE` now defaults to `claude-sonnet-5-5` (so does `AI_MODEL_INVOICE_MATCH`; env still overrides). New fixtures `spice_taxable_value` and `retail_tax_inclusive`.

## Parked

- Retail-style bills whose line amounts include tax (e.g. 1 x 450 printed as 472.50) are recorded at the printed line amount, so sales may be slightly high by the tax. The reading flags these lines (LINE_AMOUNT_MISMATCH) and the items total (TOTAL_MISMATCH) but the amounts are not adjusted. Not fixed yet.
- **Bill batch runner.** `scripts/ai_try_invoice_batch.py` reads every bill in `_private/bills/` with the real extraction once per model (default claude-haiku-5-5 and claude-sonnet-5-5; `--models` changes them) and writes one readable report, `_private/bill_read_<timestamp>.txt`, with each bill's reading, cost in rupees and seconds. Run from the repo folder: `.venv\Scripts\python.exe scriptsi_try_invoice_batch.py`. Not run by Claude (needs the real key).
- **Step S5-fix — "Add N dishes" appeared to do nothing (menu scan review).** Root cause: a scanned dish with no price is blocked on the screen (no request is sent), but with 6 groups every group starts collapsed, so the owner saw only a vague "Something went wrong" and never the row it was about; reproduced in a browser on the old code. Fixed: the banner now names the dish ("2 items need a selling price, starting with ..."), the groups holding a problem are opened (`GroupedList` `expand`), server rejections / not-Owner (403) / offline get their own messages, and the real error is always logged to the console. `sw.js` also could reject its fetch event ("Failed to fetch at sw.js", seen in the console); it now always answers with a real Response (cached shell, a small "Can't reach EasyKharcha" page, or a clean 503). Hosting check: `mobile/nginx.conf` already serves `/sw.js`, `/manifest.json` and `index.html` with no-cache (hashed `/_expo/static` immutable), so a deploy can't leave a stale worker or shell. Checks: `node scripts/menu_review_flow.mjs` (review -> Add dishes in a real browser; fails if no save request is made or an error shows), `npm run check:sw` (part of `npm run check`), smoke `check_menu_save_flow` (area `ai`). Open question for AP: should a dish with no price be allowed (e.g. 0)? Today the Owner must price or untick it.

## Step 78 — Delete / hide stock items; honest "unit can't be changed"

- Cause: `unit_locked` counted ANY count line (incl. not-counted ones from the starting-stock count) and ANY recipe link (a menu read creates those). `stock/history.py` now defines real history only: a purchase, a counted quantity, a wastage entry, or a recorded sale of a dish using the item. Unit-lock message names the true reasons (`history_reasons` in the API). `DELETE stock-items/<id>/` (Owner; 409 `STOCK_ITEM_HAS_HISTORY` with reasons) removes the item with its not-counted lines and recipe/batch links; hide/unhide = the existing `active` flag, audited as `stock_item.hide/unhide`; `POST stock-items/bulk-delete/` exists (Owner, returns deleted + refused). Edit sheet: Delete item (confirm; "Used in N dishes") or Hide item text; list: "Show hidden items". Multi-select UI NOT built. `scripts/stock_delete_ui.mjs` = phone-width browser pass; smoke `check_stock_item_delete_flow` (area stock; `SMOKE_API_URL` env now overrides the API address).

## Step SC-1 — Count foundations (backend only)

- `counts/service.py` `create_count` is now the one place a count is made (the manual endpoint calls it, responses unchanged apart from added `source`, `partly_saved`, `date_is_old`). Optional `count_date` (future 400, >7 days old allowed + `date_is_old`, never late), optional `idempotency_key` (replay 200), `COUNT_EXISTS` 409 with `existing_count` (replaces the unused `DUPLICATE_COUNT`), `StockCount.source/partly_saved/idempotency_key` (migration 0003), permission `counts.import` (Owner + Manager; the table is code, so existing businesses get it at once), audit records source and count date, `openpyxl==3.1.5` pinned (installs via requirements-prod.txt). Smoke: `check_count_foundations` (area counts). No new quantity rules.
## Step SC-audit — Import Stock Count audit (read-only)

- `docs/design/stock_import_audit.md`: answers A-H from the code, proposed data model, duplicate rules, a 7-step build order and 5 open questions. No app code changed. Key facts: counts have no date field and one per date+type; Manager cannot create counts; stock-item create is Owner-only; openpyxl is installed locally but missing from requirements.txt.

## Step SC-2 — Units, pack sizes, sanity limits, new items (backend only)

- Guard (`counts/service.py` `is_unusual`): the 3x rule is skipped when the item's latest earlier count was 0 or there is none; new fixed limits in `counts/config.py` `ABSOLUTE_LIMIT_BASE_QTY` (weight 500 kg, volume 500 L, pieces 5000, base units) need the same confirmation; `exceeds_absolute_limit(item, base_qty)` is reusable by the import review.
- Units (`stock/units.py`): `tray` is a pack entry unit; a COUNT item with `pack_size_base_qty` accepts tray/packet/tin/bag/box (30 eggs per tray) except a `bottle` item (its size stays display-only); `convert_to_base(item, qty, unit)` -> `BaseConversion` (`ok` / `needs_pack_size` / `wrong_unit`, never raises), built on `convert_entry_quantity`. `mobile/src/units.ts` mirrors (constants + same entry rules).
- `stock/services.py`: `remember_pack_size` (saved / same / differs; never overwrites) and `create_stock_items(business, items, user)` (Owner only, normalised-name duplicate returns the existing item, category guessed like EK setup, 422 row errors). Bulk endpoint untouched. Smoke `check_count_units` (area counts). No migration. Not built: any endpoint or screen for these.

## Step SC-3 — Import stock count: read and parse (backend only)

- New app `countimport/`: model `StockCountImport` (source photo|excel; status queued|reading|needs_mapping|ready|failed|abandoned; photo = `StoredImage` kind `stock_count_sheet`, same retention/unattached purge, stale imports abandoned by `purge_expired_images`; Excel/CSV never stored, only parsed rows in `draft["_sheets"]`). Permission `counts.import`. Endpoints under `businesses/<id>/`: `POST stock-count-imports/` (multipart `file`; photo 10 MB -> 202, worker or inline under AI_FAKE; .xlsx/.csv 2 MB -> 201 `needs_mapping`), `GET/DELETE stock-count-imports/<id>/`, `POST .../mapping/` `{sheet, header_row (1-based), columns:{name, quantity, unit?, category?}}` (a column = 0-based index, letter or heading), `GET .../photo/`, `GET stock-count-template/` (.xlsx built on request, the business's active items in column A). Errors: WRONG_FILE_TYPE, TOO_BIG, TOO_MANY_ROWS (>500), MISSING_COLUMNS, NOTHING_FOUND, NOT_READABLE (+`error_reason` blurred|cropped|not_a_sheet|nothing_found), DAILY_LIMIT, TIMEOUT.
- `quantity.py` `parse_quantity(text)` -> `QuantityParse(value, unit, flags)`; flags not_counted (blank/-), ambiguous, unreadable, negative, decimal_comma; 0/nil/none = real zero.
- **Draft shape** (`draft` in GET when status needs_mapping|ready): excel needs_mapping: `{source, file_type, sheets[], sheet, header_row, guessed_mapping{name,quantity,unit?,category?}, mapping_confident, preview[first 5 rows], sheet_previews{}}`; ready (both sources): `{source, lines:[{line_id, name_as_written, name_english?, quantity (number|null), unit_as_written, section?, flags[], confidence}], sheet_date?, counts:{read, not_counted, needs_check, dropped}}` (+ excel: sheet, header_row, columns, sheets). Line flags: not_counted, ambiguous, unreadable, negative, decimal_comma, crossed_out, low_confidence (<0.6), listed_twice. No matching yet.
- Photo read: `ai/count_prompts.py` (prompt v1), `ai/count_schema.py` (server guard drops Total/Sheet/Kitchen-type lines), provider `extract_count_sheet`, env `AI_MODEL_STOCK_COUNT` (claude-sonnet-5-5), `STOCK_COUNT_IMPORT_DAILY_CAP` (30), `AI_FAKE_STOCK_FIXTURE` (handwritten_sheet; fixtures also `unreadable`, `empty`), AiUsage kind `stock_count_read`; `run_ai_jobs` picks up queued sheets. Try real sheets: `python scripts/ai_try_stock_sheet.py photo.jpg [--model] [--business]` (writes `_private/`). Smoke `check_stock_count_import_read` (area counts); `python scripts/migrate_copy_check.py` proves migrations on a copy of the dev DB.

## Step SC-3b — Stock sheet read fix (backend only, no migration)

- Cause: the model put the unit inside `quantity_text` and left `unit_as_written` empty with unit confidence 0.5, and the draft took the minimum of name, quantity and unit confidence, so all 29 lines of a real sheet got `low_confidence`. Now line `confidence` = lower of name and quantity confidence; unit confidence counts only for a unit in its own field AND below 0.5; `low_confidence` only when a quantity is present and confidence < 0.7. Prompt v2 (unit in its own field when written; unit confidence is about readability only).
- Draft lines now carry normalised `unit_as_written` (p/pc/pcs/nos/piece -> piece, pact/pkt/pack/packet -> packet, gm/gram -> g, kg/kilo -> kg, ltr/litre/l -> L, ml, tray) plus `unit_as_written_raw` (also for Excel/CSV). `parse_quantity("1.P")` / `"1. Pc"` = 1 + unit with flag `check_quantity`; new flag `fractional_count` (non-whole piece/packet/tray). Fake fixture `fomo_sheet` (29 lines, shape of the real read; names beyond the ones shared are stand-ins). Smoke: `check_stock_count_import_read` extended.

## Step SC-4 — Stock count import: matching, new-item suggestions, checks (backend only)

- Models (`countimport` migration 0002; ai 0013): `StockItemAlias` (business, normalized_alias, kind item|not_item, stock_item null, created_by, created/updated; unique per business+alias; only READ here, written at confirm in SC-5); `StockCountImport` gained status `confirmed`, `confirmed_count`, `sheet_signature` (set by SC-5; read by the duplicate checks). AiUsage kind `stock_count_match`, env `AI_MODEL_STOCK_COUNT_MATCH` (falls back to AI_MODEL_STOCK_COUNT).
- `countimport/matching.py` `match_draft_lines`: alias -> exact -> fuzzy (invoice thresholds 0.92 + 0.05 margin = matched; 0.6-0.92 or tie = check_match + <=3 alternatives) -> ONE AI call (always check_match, foreign ids dropped, failure = unresolved) -> `new_item` with `suggested_new_item {name, unit, low_stock_category}` (EK category guess). Both `name_as_written` and `name_english` tried. Qualifier rule: bracket words and size tokens must be equal for a sure match; a clash caps below matched and sets `variant_differs` (still check_match, plus a new-item suggestion). EK never-merge pairs respected. Photo: matched in the job; Excel/CSV: when the mapping is applied.
- `countimport/evaluate.py` `evaluate_import` (stateless; the GET of a ready import and the new `POST .../<id>/evaluate/` call it; SC-5 confirm will too). Body `{count_date?, count_type?, lines:[{line_id, decision item|new_item|skip|uncounted, stock_item_id?, new_item?{name,unit,category}, quantity?, unit?, pack_size_base_qty?}]}`; new_item needs the Owner (403). Line: `match{status matched|check_match|new_item|unmatched, how alias|exact|fuzzy|ai, stock_item_id, alternatives}`, `suggested_new_item{..., can_add, message}` (Manager: "The owner must add this item."), `decision`, `resolved_stock_item_id`, `unit_state` ok|needs_quantity|needs_pack_size|unit_mismatch|missing_unit (+`base_quantity`, `unit_suggestion`), `flags`: unusual_quantity (3x guard + SC-2 absolute limits), fractional_count, check_quantity, listed_twice (+`listed_twice_with`), pack_size_differs, variant_differs, new_item_name_exists. check_match lines are unit-checked against the suggested item. Response also has `summary {lines_read, matched, to_check, new, needs_quantity, skipped, not_on_sheet{count, first_names}}` (items not on the sheet stay uncounted, never zero) and `checks [{code, severity, data}]`: block DATE_FUTURE, COUNT_EXISTS(count_id); warn DATE_OLD, SAME_PHOTO / POSSIBLE_DUPLICATE_SHEET (need add_anyway), MANY_UNMATCHED; info NO_SHEET_DATE, FIRST_COUNT. Smoke `check_stock_count_import_match` (area counts); fake fixtures `match_sheet`, `mostly_new`.

## Step SC-5 — Stock count import: confirm + count history (backend only, no migration)

- `POST businesses/<id>/stock-count-imports/<id>/confirm/` (`counts.import`; `countimport/confirm.py`). Body `{idempotency_key, count_date, count_type opening|closing, add_anyway?, lines:[{line_id, decision item|new_item|skip, stock_item_id?, new_item?{name,unit,category}, quantity?, unit?, pack_size_base_qty?, update_pack_size?, confirm_unusual?, remember?}], listed_twice:[{stock_item_id, mode add_together|keep_last}]}`. Runs SC-4 `evaluate_import` on the submitted decisions (server is the judge); every sheet line needs a decision; unit_state must be ok; block checks refuse (COUNT_EXISTS 409 + `existing_count`, future date 400); SAME_PHOTO / POSSIBLE_DUPLICATE_SHEET -> 409 `ADD_ANYWAY_REQUIRED` unless `add_anyway`; unusual needs `confirm_unusual`; listed twice needs a mode; new_item = Owner (Manager 403). Duplicate new-item names or a name that already exists -> 422.
- One transaction: `create_stock_items` -> `create_count` (source imported, partly_saved = any sheet line skipped, key, date) -> pack size (`remember_pack_size`; a differing saved size only changes with `update_pack_size`; weight/volume items only) -> `StockItemAlias` for `remember` (skip -> `not_item`) -> photo `attached` -> import `confirmed` + `confirmed_count` + `sheet_signature` (now the sheet as READ, `draft_signature`) -> audit `count.create`, `stock_item.create`, `stock_count_import.confirm`. Items not on the sheet are saved as skipped lines, never zero. 201; same key = 200 original; 409 IMPORT_NOT_READY / IMPORT_ALREADY_CONFIRMED / COUNT_EXISTS; 422 `row_errors` with `line_id`.
- Counts: `GET counts/history/` (all dates: id, count_type, business_date, source, partly_saved, items_counted/skipped, has_photo, photo_removed; old `counts/` unchanged), detail adds `photo_state` none|available|removed + `items_not_counted`, `GET counts/<id>/sheet-photo/` (counts.review, no-store; 404 NO_PHOTO / PHOTO_REMOVED). Purge and admin business-delete already cover `stock_count_sheet` images (generic StoredImage). Smoke `check_stock_count_import_confirm` (area counts).

## Step SC-6 — Import stock count screens, part 1 (mobile/PWA)

- Route `app/import-count.tsx` (`counts.import`; `?returnTo=count|counts`), one stage machine like Import invoice: choice (Photo of a sheet / Excel or CSV file / Download the template) -> photo (tips, camera or gallery, preview Retake / Use this photo) or file (.xlsx/.csv, 2 MB) -> upload `POST stock-count-imports/` -> Excel: `needs_mapping` -> `src/countImport/MappingStage.tsx` (sheet picker, first sheet preselected, heading toggle, Name/Quantity/Unit/Category selects from the guess, 5-row preview, quick confirm when `mapping_confident`, missing-columns state; Continue = `POST .../mapping/`) -> reading (poll 2 s, slow note 30 s, "taking too long" 3 min with Try again) -> ready. Failures: not readable per reason with Retake photo, nothing found, daily limit, too many rows, wrong type, too big, upload failed ("Nothing was saved. Try again.").
- `src/countImport/ReadyStage.tsx` is the placeholder "N lines read" + Back; part 2 replaces it with the review (same props, same route). Leaving (Back, Cancel, Stop) DELETEs the import; the in-flight import id is kept on the device (`importStore.ts`, try/catch) so a reload resumes. Template download fetches with the token and saves a blob. Strings in `strings.importCount` (no vendor or "AI" wording; no prototype-only controls).
- Entry points: `count.tsx` "Import instead of counting by hand" (first count only), `counts/index.tsx` "Import count"; both only with `counts.import` (Owner, Manager). `api/countImports.ts` types. Backend: smoke `check_stock_count_import_confirm` now proves all-or-nothing (forced alias failure after the item, count and pack size were written leaves nothing; the same key then confirms).
- Browser pass `node scripts/import_count_ui_try.mjs` (390 px, backend AI_FAKE): entries, photo -> "11 lines read", template download -> mapping -> "4 lines read", wrong-file failure, Manager sees the entry and a Helper does not; screenshots in `docs/screens/step83/`. Responsive manifest has `import-count` (`npm run responsive -- --screen import-count`).

## Step SC-7 — Import stock count screens, part 2: the review (mobile/PWA)

- `src/countImport/ReviewStage.tsx` replaces the "N lines read" placeholder (same route `import-count`). The SERVER is the judge: choices (`ReviewState`: per-line decision item|new_item|skip, typed quantity/unit/pack size, remember, confirm_unusual, update_pack_size, plus listed-twice mode per item) live in client state and on the device (`reviewStore.ts`, try/catch); after every change (debounced 350 ms) they go to `POST .../evaluate/` (`review.ts` `toPayload`) and the cards show what comes back. An edit alone never accepts a suggestion (for an undecided line the typed text stays on the client). Types in `api/countReview.ts`.
- Screen: summary strip, All / To check / New / Matched chips, "N items are not on this sheet and stay uncounted" (expandable names, never zero), `LineCard.tsx` per line (Looks like X Yes/Change + remember tick; Add as new item (Owner) / "Ask the owner to add this" (Manager); Pick an item; Skip/Undo; quantity + unit always editable; inline fixes for needs_quantity, missing_unit, unit_mismatch, needs_pack_size (+ remember), pack_size_differs (use new / keep saved -> update_pack_size), unusual_quantity ("This is right" -> confirm_unusual), listed_twice (add together / keep last), fractional/check_quantity notes, low-confidence badge). Bottom bar "N lines need attention" until nothing blocks, then Continue -> placeholder route `import-count-done` ("Review done"; SC-8 replaces it; choices stay in `reviewStore`). No stock items yet: "All N items are new" + "Add all N new items" (confirmation sheet).
- Sheets: `PickStockItemSheet.tsx` (server's closest matches first, searchable active items, Add as new item, Skip this line), `AddNewItemSheet.tsx` (name, unit chips g kg ml L piece pack dozen + More units tray/bottle/box/bag, low-stock category chips; a duplicate name comes back from the server as `new_item_name_exists`). Nothing is created until confirm.
- Small fix: failure screens hide "Count by hand" without `counts.create` (a Manager).
- Checks: `node scripts/import_count_review_try.mjs` (390 px, backend AI_FAKE, `match_sheet`/`fomo_sheet`; the Part 1 states that never rendered are shown with mocked API answers: taking too long, too big, too many rows, daily limit, four not-readable reasons); screenshots `docs/screens/step84/`. Responsive manifest: `review-count` (7 widths), `sheet-count-pick`, `sheet-count-add-new`.
- Step 7b: the `sheet-count-pick` responsive failure was a script flaw (this owner has no check-match line, so no "Change" button; the script now clicks "Pick an item"). Pick sheet now checked at all seven widths; browser pass 04b (pick sheet, Skip this line) passes.
- New dev-only `DEV_RELAX_THROTTLES` (settings.py): with DEBUG on and the flag set in local backend/.env, per-IP signup/login limits become 1000. Ignored when DEBUG is off; in no production/example env file.

## Step SC-8 — Import stock count screens, part 3: date/type, confirm, success, history, photo (mobile/PWA)

- `import-count-done` (route kept) now runs `countImport/ConfirmFlow.tsx`: Count details (date: sheet date or today in India time, Today chip + picker, DATE_OLD note, DATE_FUTURE and COUNT_EXISTS blocks with a link, NO_SHEET_DATE asks "Use <date>"; type Opening/Closing, or "Starting stock" on FIRST_COUNT) -> Confirm (summary, partly-saved note, SAME_PHOTO / POSSIBLE_DUPLICATE_SHEET with link + Add anyway) -> Saving -> Save failed / Success. Every date/type change calls evaluate (server is the judge); confirm body = `review.ts` `toConfirmLines`.
- ONE idempotency key per import, kept on the device (`confirmStore.ts`) and reused by Try again (201 and 200 = success). 409 IMPORT_ALREADY_CONFIRMED -> success (backend import payload gained `confirmed_count_id`); 409 COUNT_EXISTS / ADD_ANYWAY -> back with the server's checks; 422 row_errors -> review with those lines marked (`rowErrorStore`); 403 -> "Ask the owner to add the new items."
- Starting stock success calls `finishOnboardingAfterStartingStock` (moved to `screens/finishOnboarding.ts`, shared with `count.tsx`).
- Counts list also loads `counts/history/` (Imported/Manual, Partly saved, Photo chips; late/remind still on recent rows). Count detail: source, partly saved, not-counted list, sheet photo (thumbnail -> `PhotoModal`, now tap-to-zoom, with sheet wording), removed / file-import states.
- Checks: `npm run check`, `verify --area counts` pass; responsive `count-details`, `count-confirm`, `count-success`, `count-detail-imported` pass at all 7 widths; `node scripts/import_count_confirm_try.mjs` passes at 390px (screenshots `docs/screens/step85/`). `verify --area stock` / `invoice_import` hit the dev 429s (not run to completion).

## Step 86 — Import count first on the count screens

- Starting stock (first count): under the title, two cards (`countImport/EntryCard.tsx`, drawn like the Record a sale hub): "Count manually" (tagged "Fastest for a few items" only with 1-10 stock items) then "Import count"; the item list stays below. Import after counting by hand asks first ("You have counted N items by hand..."); the hand count is kept. A Manager sees only the Import card (`/count` no longer says no-access to a role with counts.import); a Helper sees no import option.
- Counts: "Import count" is now the primary button at the top; "Review biggest gaps" became secondary. The old "Import instead of counting by hand" button is gone. Import flow unchanged.
- Checks: `npm run check`; responsive `count` and `counts` at 7 widths; `node scripts/import_entry_try.mjs` (390px; cards and the Counts button above the fold at 320/360/390; screenshots `docs/screens/step86/`).

## Step 87 — Better stock-sheet matching and editable names

- Matching (`countimport/matching.py`): an item whose words are all in the line while the line has extra words ("Chicken" for "Chiken Tika") is never the "Looks like"; it stays only as a pick-list alternative and the line defaults to a new item (words match with typos/plurals). Qualifier rule, "Tomatoes"->Tomato and "Chiken wigns"->Chicken Wings (check_match) unchanged. Check matches carry `remember_default` (on only for fuzzy >= 0.85; off for weaker and AI picks).
- Edit name: evaluate and confirm accept an optional per-line `name` (no decision needed); `rematch_name` re-runs alias/exact/fuzzy only (no AI), the card shows the edited name as the reading, and a new item gets that name. The as-written name stays recorded and is what the alias is remembered under.
- Mobile: corrected name as the card title with "Written on the sheet: ...", "Edit name" on every line (`EditNameSheet.tsx`), "Type a different name" at the top of the pick sheet, Remember tick starts from `remember_default`.
- Checks: `npm run check`, `verify --area counts` (new smoke `check_stock_count_import_name_edit`, also `--area count_names`), no migration; `node scripts/import_count_names_try.mjs` at 390px (screenshots `docs/screens/step87/`). `check_count_units` now uses the server business date (it failed when this machine was a day ahead of the server around midnight).

## Step 88 — Shared phone/email validation and a faster Add item sheet (Create invoice)

- One rule, client and server (`mobile/src/forms/contact.ts`, `backend/accounts/contact.py`; proved equal by `check:contact-parity`, in `npm run check`): mobile = digits, +91/91/0 stripped, 10 digits, first 6-9; email = trimmed, lower-case, one @, dotted domain, <= 254. `MobileField` (typing limited to 10 digits, paste cleaned, error on blur) and `EmailField` are used by signup, login, team add (sheet and wizard), invoice customer phone, the send-bill phone sheet and bill settings phone. Server: signup/team mobile, signup email, invoice customer phone (+91 form), bill phone (only a CHANGED value is checked). Login accepts stored values and pasted +91 forms. Customer name max 80. `python scripts/count_invalid_contacts.py` counts existing records that would fail (local dev DB: 0).
- Add item sheet (`invoices/AddItemSheet.tsx`, Create invoice only): collapsed categories ("Momos (6) - 2 added", Other, or first letter), search that draws dishes only once typed (starts-with first, light typo tolerance, category shown, max 30), stepper from 0 with "Add to Invoice", "Qty N on the bill" + Modify (Update/Cancel) / Remove, sticky "N items - total" footer using the bill total, virtualised FlatList. Not done: the Popular group (Part 3).
- Checks: `npm run check`; verify invoices/onboarding/permissions + new `--area contact`; responsive `invoice-create` and `sheet-add-item` at 7 widths; `node scripts/invoice_add_items_try.mjs` (360 and 390; 13 taps to add 5 different items from one category).

## Step 88 follow-up — compact bill lines, testing policy

- Create invoice "Items to bill": compact ~90px cards (name + amount, then -/qty/+ x rate, trash; "Removed. Undo" for 5 s). Import-invoice review untouched. Popular group skipped.
- CLAUDE.md: new "Testing and cost policy" (basic checks only, no browser/verify runs unless AP asks); two private scripts git-ignored; stage by explicit path only.

## Step 89 — Admin-controlled business types and GST rates, optional GST at signup

- New admin-editable tables `BusinessTypeOption` (public `GET business-types/`, active only for new signups; existing types kept as inactive rows) and `GstRule` (food 5%, specified premises 18%, stay 0/5/18% by nightly rate); `businesses/gst.py` has the GSTIN check (format, state, checksum; parity-checked) and `resolve_gst_rate` (not called yet). GST profile on BusinessSettings reuses `bill_gstin` as the GSTIN; signup and Bill settings have the optional GST block.
- Run `python manage.py migrate` (0012, 0013) before using the app. Flat `invoice_tax_*` is unchanged; when `gst_enabled` is on, Step 13 should use the GST rate and ignore the flat rate.

## Step 90 — GST on created invoices (backend only)

- Created invoices have three modes from the GST profile: off (flat tax, customer bill, unchanged), tax_invoice (GST from `GstRule`, flat tax ignored, CGST/SGST halves per rate group) and bill_of_supply (composition: no tax, composition wording). Errors `GST_RATE_MISSING` and `GST_SETUP_INCOMPLETE`; imported invoices untouched.
- GST number INV/26-27/000001 or BOS/26-27/000001 (<= 16 characters) per business, type and financial year (`GstInvoiceSequence`, locked in the invoice transaction); seller, tax summary and per-line rate/SAC snapshotted; invoice-settings GET adds `gst_mode`, `gst_food_rate`, `composition_note`, `seller`. Migration invoices 0008 (run `migrate`); smoke `--area gst` (in-process, migrated DB).

## Step 91 — GST on invoices, screens

- Create invoice shows Taxable value / CGST / SGST / Invoice total (tax invoice, from `gst_food_rate` via `invoices/gstMath.ts`, parity-checked by `check:gst-math`) or the composition wording (Bill of Supply); errors GST_SETUP_INCOMPLETE (button to Bill settings) and GST_RATE_MISSING. Detail, success and Recent list show the GST number, seller, tax summary, SAC, document chip and "Cancelled"; WhatsApp text and 58mm print have a GST layout (`billText.ts`, pinned in `check_bill_text`).
- Bill settings shows "GST is on" (flat tax hidden) when `gst_mode` is not off. GST-off bills and imported invoices are unchanged.

## Step 93 — optional payment proof, honest errors (invoice-level Sales NOT started)

- Proof is optional for upi/card/bank transfer; new Owner-only `BusinessSettings.require_payment_proof` (default off, migration 0014, in `invoice-settings/`) brings back "required" on create, mark-paid and import confirm (`payment.parse_payment`). Toggle on Bill settings.
- 4xx refusals show the server's reason, no Try again (`mobile/src/invoices/refusal.ts`: `refusalMessage`, `failureMessage`); same-body retries reuse the idempotency key, a changed body gets a new one. Bill settings no longer blames the internet for a server error. `scripts/check_proof_rules.py` proves the rules.

## Step 93 part 3 — Sales at order level

- `GET sales/day/?date=` (`sales/orders.py`): summary + one row per dish with its contributing orders + orders (one card per invoice, voided ones left out, or per manual save via `Sale.entry_group`, migration sales 0003; old rows group by user + minute); `POST sales/orders/delete/` removes a manual entry atomically. Invoices are never deleted from Sales.
- Sales screen: Daily summary (default, per dish, "in N orders", tap to expand, contributions open the invoice) | By invoice toggle, `src/sales/OrderCard.tsx`, "Before tax" caption, whole-number quantities via `formatSoldQty`, 720px column.

## Step 95 — proof hidden unless required, add proof later, clear everywhere

- `PaymentPicker` renders the proof section only when `require_payment_proof` is ON (loading/failed = OFF). Paid non-cash invoice with no proof: detail screen shows "Add proof photo" (`AddProofAction.tsx`, `POST invoices/<iid>/payment-proof/`, `payment.attach_proof`, audit `invoice.proof_attached`). `clearable` is on every search TextField. No migration.

## Orders add-on Step 1 (backend foundation)
`create_invoice_from_lines` split out of `invoices/service.py` (no behaviour change); 6 add-on fields on `BusinessSettings` (Owner via `settings/`); `Access.can_use_kitchen` + `kitchen.use` (Owner/Manager always; `permissions_for` now takes the access row); new `orders` app with `Order` only. Prompt was cut off at "OrderItem: order, sell_item": OrderItem/Token/TokenItem/token counter NOT built. No unit tests exist; smoke not run (policy).

## Orders add-on Step 1, part 2 (tokens)
`orders`: `Token`, `OrderItem` (points at its Token, no TokenItem), `TokenSequence` (counter row per business day, day via `day_starts_hour`); `orders/service.py` `next_token_number`, `create_token_for_order`, `close_token`, `reopen_token` (Owner/Manager). Tests: `manage.py test orders` (6 pass).
**Next deploy migrations:** businesses 0015, orders 0001, orders 0002 (plus any still unapplied: businesses 0012-0014, invoices 0008, sales 0003).

## Orders add-on Step 2 (prepaid flow, backend)
`POST businesses/<id>/orders/prepaid/` (sales.create; one transaction: Order+items+Token+invoice via `create_invoice_from_lines`, order closed; replay by idempotency key). Kitchen (kitchen.use): `kitchen/tokens/?status=open`, `kitchen/count/`, `kitchen/tokens/<id>/close|reopen/`, `kitchen/tokens/closed-today/`. All need `kitchen_tokens_enabled` (403 `KITCHEN_OFF`). Invoice list/detail and sales by-invoice rows gain `order_id`, `order_label`, `tokens`; `?open_tokens=1`. `reopen_token` blocked only when the order is cancelled. Tests: `manage.py test orders` (10). No new migrations.

## Orders add-on Step 3 (settings + team screens, mobile)
`/settings/orders-kitchen` (Owner; row under Bill settings in the hub, hub rows gained an optional subtitle): Kitchen tokens, Open orders (disabled, Coming soon), token on bill, amber/red minutes. Team member screen: "Can use the Kitchen board" (Owner only; locked ON for Owner/Manager; hidden with a note when Kitchen tokens is off). Shared `Toggle` gained `disabled`. No nav, no Kitchen entry.

## Orders add-on Step 4 (New order, payment, success; mobile)
`/orders/new` (entry: a "New order" card on the Record sales hub, only when Kitchen tokens is on). Shared with Create invoice via new `src/invoices/billParts.tsx` (LineCard, TotalsBlock, SummaryRow, lineAmount, plainRate moved out of `invoices/new.tsx`; LineCard gained an optional note). Recent labels/type in `src/orders/prefs.ts`. Backend: prepaid now accepts customer_name/phone and client totals; invoice-settings GET also returns `kitchen_tokens_enabled`.

## Orders add-on Step 5 (Kitchen board, nav, badge)
`/kitchen` board (5 s refresh, minute timers from `age_seconds`, optimistic Done + 6 s Undo) and `/kitchen/closed`. Nav: Kitchen in the Head chef/Helper bar; for Owner/Manager it is first in More (badge on the More tab) / the side menu. Badge from `kitchen/count/` every 10 s while visible (also tells Kitchen on/off), "New kitchen order" banner and tab title count in `src/kitchen/kitchenStore.ts`. Backend: `reopen_token` also lets the closer undo within 60 s (1 test). `sw.js` never caches `/api/`.

## Orders add-on Step 6a (tables)
Backend: `DiningTable` + `Order.table` (migration `orders 0003_dining_tables`); `GET/POST tables/`, `PATCH tables/<id>/` (Owner writes; Kitchen-off 403); prepaid accepts `table` (dine-in only, its name becomes the label) and returns `order_label`. Mobile: Tables section in Orders & Kitchen settings (`src/orders/TablesSection.tsx`); New order shows type chips first, then a Table dropdown (`TablePickerSheet`, shared Sheet) for dine-in with tables, else the name field. Tests: `manage.py test orders` (12). Next deploy adds orders 0003.

## Orders add-on Step 6b
New order: placeholder follows the order type ("e.g. Rahul" for takeaway/delivery); the "Order placed" screen has a back arrow and a Done button that replace the history entry with the Record sales hub. The invoice success screen already has a Done exit; unchanged.

## Orders add-on Step 6c (Floor, delivered, Service staff)
Backend: `Token.delivered_at/by` (`orders 0004_floor_and_service`), new role `Access.role = service` ("Service staff", `businesses 0016_floor_and_service`; roles are the `AccessRole` choices + the table in `businesses/permissions.py`), permissions `floor.view`/`orders.deliver` (Owner, Manager, anyone with `sales.create`; Service staff gets just those two, kitchen.use via the flag). `floor/`, `floor/count/`, `floor/tokens/<id>/deliver|undeliver/`. Mobile: `/floor` screen, Floor nav entry + ready badge + "An order is ready" banner, Service staff on the team screens. Token chips ("Delivered") not built: no token chips exist yet; the payloads carry `delivered`/`delivered_at`. Tests: `manage.py test orders` (13). Next deploy adds businesses 0016, orders 0003, 0004.

## Orders add-on Step 6d (slip, bill token, chips)
`GET orders/<id>/`; kitchen slip (`printSlip` in `src/invoices/print.ts`, 58mm, from New order success and "Reprint slip" in invoice detail); "Order: Table 4 · Token T-042" line in all four bill builders (`billText.ts`, set by `InvoiceActions` when `show_token_on_bill`); token chips + Open tokens filter in Recent invoices, Sales by invoice and invoice detail (Owner/Manager Close/Reopen; reopen now also clears delivered); void note. **Migrations to deploy (last confirmed deploy not recorded here):** businesses 0012-0016, invoices 0008, sales 0003, orders 0001-0004.

## Step 6e: desktop side menu
The wide-screen side menu is now a fixed top block (logo, business, account), a list that scrolls on its own, and Settings pinned at the bottom, so nothing is cut off at any window height. Cause: the menu was a plain column with no scrolling, so the last items (Settings) fell below the window once Kitchen and Floor were added. The side list and the phone More list come from the same items, so none were missing.
## Step 7 (pre-deploy test round)
Results and the deploy checklist: `docs/design/orders_predeploy_test.md`. Backend 27 `orders` tests pass; browser pass 34/34; Postgres not testable here. Three small fixes: Undo hidden behind the phone tab bar, compact Kitchen cards, slip quantity. Migrations to deploy: businesses 0012-0016, invoices 0008, orders 0001-0004, sales 0003.

## Service staff home
Service staff land on the Floor after login, at the app root and on any Today/Home link; their menu is Floor (+ Kitchen with the flag), no Today. The Today count card and "My entries" list now show only to people who can count / see wastage entries (the card came from a refused `today/` request, so it rendered empty rows); Head chef and Helper are unchanged.
## Fix: greeting
The Today and Home greetings were fixed text ("Good evening" always, "Hello" on the owner home), with no clock at all. Now `mobile/src/greeting.ts` picks Good morning 5:00-11:59, afternoon 12:00-16:59, evening 17:00-20:59, else Hello, from the business time zone (Intl, default Asia/Kolkata). Pinned by `scripts/check_greeting.mjs` (in `npm run check`). Not changed: `RecordPurchaseSheet` default date/time uses the device clock; `businesses/gst.py` (`date.today()` fallback) and `ai/ek_apply.py` use the server's date.
## Fix: team PIN login
One login page ("Log in", "Password or PIN", generic "Mobile number or password or PIN is not right."). Cause: adding a number that already had an account (for example someone removed and added again) kept their old login and silently ignored the PIN the Owner typed. Now an account with no business gets the new PIN/password; an account in another business, or platform staff, keeps its own login (`keeps_own_login` in the response). A number in two businesses gets a business picker right after login. Tests: `manage.py test accounts.test_team_pin_login`.

## Home: Sales card and number formats
Home's Sales card now reads `sales/day/` (the same call as the Sales Daily summary): total in rupees, "N invoices · N items" (manual entries counted too), unpaid part when above zero, "No sales yet today", tap opens Sales. The old "3.000 sold today" card is gone. `formatRupees` is the one money formatter: Indian grouping, no decimals when whole, two otherwise. The Reports "biggest gaps" quantity now uses the shared quantity helper. Test: `sales.test_day_summary`.

## F1: Tap to add on New order
New order shows item tiles (one tap adds), "Next tap adds" x1-x5, Undo last, and search by name or word initials ("cb"); wide screens get categories | tiles | order. Popular comes from `GET orders/popular/` (top 12 by quantity, 30 days, needs `sales.create`). Test: `orders.test_popular`.

F1b: on a phone New order is now search, one chip row, Next tap adds and 2-column tiles, with a sticky "N items · total" bar and the order in a bottom sheet; order type and table moved into a small sheet; Undo last only shows when there is something to undo.

## F2: Menu fields for fast punching
Menu items get an optional short code (up to 6 letters/digits, unique per business) and a food type (Veg, Non-veg, Egg, Not set); the Owner can order the categories (Settings > What you sell > Order the categories). Tiles show the code and the food mark; a one-time tip and toast explain "tap again". Migrations: stock 0013, businesses 0017. Tests: `stock.test_menu_fast_fields`, `npm run check:tap-search`.

Tap tip: the "tap an item again" banner now stays until the user presses its x; the first-tap toast stays about 6 seconds.
Fix: a menu item short code already used by another item is refused with "Code 'ac' is already used by <name>." shown under the Short code field (sheet stays open); the database constraint is the backstop. `scripts/short_code_report.py` lists any duplicates in dev data (none found). Tests: `stock.test_menu_fast_fields`.
## F3: Print sizes
Settings > Printing: Kitchen slip 58/80 mm (default 80), Bill 58/80 mm or A5/A4 (default 80), and an auto-open print step for a new token. Rolls use `@page` at the roll width with auto height; A5/A4 print a document layout. Migration businesses 0018. Tests: `invoices.test_print_settings`.

F3 fix: rolls now lay out at 32 characters per line (58 mm) and 48 (80 mm) with the same 9.4px type; kitchen items 12px (token 48px); previews drawn at the same characters per line.

Floor fix: order cards on Floor are plain content (the status pill and card no longer open the invoice); only Delivered/Handed over and Undo can be tapped.

## P1: Payment lines
A paid invoice now has payment lines (`InvoicePayment`): mode, amount, cash received/change, payer, proof; the lines add up to the total. Tip kept out of total/tax/bill. Take payment and Create invoice show one card per line (split equally, extra as tip or cash back); invoice detail lists the lines; Sales shows Cash kept and Tips (not revenue). Migrations invoices 0009 (schema) and 0010 (one line for every old paid invoice). Legacy `payment_mode`/`proof` columns are no longer written (the API derives the mode). Tests: `invoices.test_payment_lines`, `npm run check:payment-lines`.

## P2: Balance due
A bill can be saved part paid (needs customer name and phone); status Paid / Part paid / Unpaid follows the payment lines and `balance_due` is exposed. `POST invoices/<id>/payments/` records a payment (never above the balance, idempotent by key). Sales shows Dues outstanding (revenue unchanged; collected money counts on the day each line was recorded); Dues filter on Recent invoices and Sales By invoice; printed bill and WhatsApp text show "Paid X · Balance due Y". Migration invoices 0011. Tests: `invoices.test_balance_due`.

P2 follow-up: bill and WhatsApp text list the payment lines ("Paid: Cash X, UPI Y", "Balance due X"; received/change on the print only, never the tip or "split"); Return as cash works for a digital overpay (received 700, amount 635, change 65) and Cash kept = cash received minus all change; Mark as paid uses the same multi-line payment card as Record payment.

## L1: Layout guidelines
docs/design/LAYOUT.md + layout_audit.md added; CLAUDE.md points at it. Invoice detail rebuilt as the reference: two panels on desktop (items left, info/payments/tip + pinned actions right), one column with sticky primary action and More on phone, status chip once. `Screen` gained `fit` (no page scroll on desktop).

## Q1-Q5: quick fixes
Setup step 5 adds a typed-but-not-added person on Next (or blocks with what is missing + Skip this person); New order button on Home and a New order menu entry when Kitchen tokens are on; done screen lost its Coming soon button; default order mode picker (only Prepaid selectable); `scripts/check_format.mjs` pins formatRupees/formatSoldQty.

## F-a/b/c: small fixes
Every payment line can take a Received amount (digital: "+ Customer paid more?") with the Tip / Return as cash prompt; Home count rows say "missed (was due 11:00 am)" after the deadline (`src/countStatus.ts`); mode radios have names and disabled state; New order highlights in the desktop menu.

## L2: New order beside the side menu
New order picks three / two / phone columns from the content width (window minus the 240px menu): three from 1000, two from 700, phone below. Two = category chips above the tiles + a 320px order panel; the search box keeps 240px. `scripts/check_order_layout.mjs`.

## L2 batch 1: work screens by content width
Create invoice, Recent invoices, invoice detail and owner Home use `contentWidthFor` (two panels / list panel / two columns from content 760, `WORK_TWO_PANEL_MIN`); from 840px they sit in the side-menu shell. Payment card `twoPerRow`; status chip shows only the status. Phone unchanged. Audit rows updated.

## L2b: Take payment layout
New order's Take payment screen: shell visible, two panels from content 760 (order + customer | totals, payment, pinned button). `useKitchenOn` keeps the last known value so New order does not vanish from the menu while loading.

## Q7: Privacy policy
Policy text in `docs/legal/privacy-policy.md`; `npm run build:privacy` builds `landing/privacy.html` (served at /privacy). Landing and app link https://easykharcha.com/privacy; Settings has a Privacy policy link.

## A/B step 1: landing variant B
New landing page in `landing/b/` (served at /b/, review only, nobody sent there). Its Start free goes to /signup?v=b, Log in to /login. The current page (A) now sends Start free to /signup?v=a. Google Fonts link kept on B until the self-hosted fonts land.

## A/B step 2: split and signup variant
Landing nginx splits "/" 50/50 (A=landing/index.html, B=landing/b) behind `AB_SPLIT` (ships `off`); signup stores `Business.signup_variant`; `deploy/ab_report.sh` reports. See `docs/ops/ab-test.md`. Not run against real nginx here.
- Setup UX 1: one Add item sheet (sell as bought / we make it), Count/Weight/Volume unit picker, optional recipes ("Recipe needed"), can/packet units, form error scroll. Backend: SellItem.item_kind (migration stock 0014). No browser pass.

## Pricing step 1: plans and limits
FREE / GROWTH / PRO in `businesses/plans.py` (one place); Business plan fields + monthly usage; new signups get a 3-month GROWTH trial that drops to FREE. Gates: AI photos, team, recipes, alerts, reports range, Kitchen. Settings > Your plan. No payment.
- Setup UX 2: pack name on stock items (crate/box/case/carton/pack), bottles take packs (old display-only bottle pack sizes cleared, migration 0016), Buy screen: item search + 8 recent, crates/cans toggle, unit in Quantity label, date picker. No browser pass.
- UX 1 (Today): Owner/Manager Home is four blocks (Sales, Stock, Wastage, Reports) + alerts strip, 2x2 on a laptop; bar is Today / Sales / Stock / Wastage / Reports, avatar opens More; Sales has one New bill button; Stock tab has chips (All / Low / Purchases / Shopping list) and on-hand per item (last count + purchases since); /buy redirects to Stock. Backend: stock_on_hand on stock-items, wastage_value_today on today/. No browser pass.
- Orders Phase 2: open orders (pay later) with several per table, Add-on tokens, cancel/reduce a sent item or the whole order (reason, who, when; kitchen notice), Bill & pay through the invoice core (warns on tokens still cooking), Running orders on Sales and Home. Order mode setting live (Prepaid / Open / Ask). New orders.open/cancel/settle permissions, per-person Can take payment. Migrations orders 0005, businesses 0021. No browser pass.
- Floor step: areas (Area model, existing tables moved to "Main", migration orders 0006), tables get a grid cell / seats / shape, Floor setup grid in Orders & Kitchen settings, new Floor dashboard (area tabs, table cards with Free/Ordering/Preparing/Ready/Served/Bill printed, counter strip, table sheet with Add items / Mark delivered / Print bill / Bill & pay / Cancel order, 10 s refresh). New order from a free table. No browser pass.
- Fixes after #109/#110: Cancel or reduce no longer fails on PostgreSQL (FOR UPDATE with an outer join), also in the Floor sheet; Kitchen board shows earlier-day tokens in their own dated section; Add several tables per area; round/full-name/fixed-size Floor cards; reactivated tables take a free cell; open-order wording. No browser pass.
- Display fixes: Kitchen cancelled notice card (text + detail, newest first, migration orders 0007), Floor and Floor setup grids fit the width, deep links to /orders/<id> no longer bounce to Home, laptop two-column Sales/Stock/Wastage/Reports, green outline + red danger buttons (no purple), Home placeholders, Settings › Floor setup. Checked in a browser at 375 and 1366px with scripts/display_check.mjs.
- Setup flow fixes: unit kind chips (Count/Weight/Volume) now stick; dish names wrap in menu-scan review; batches Kept/Removed state; "Kitchen setup: n of 4"; no tonne chip; EK progress lines from a real run stage (ai 0014); stronger family-recipe prompt (v3); EK-created stock items get a group; /count title neutral when done. Checked with display_check.
- Order screen: no pay-type popup; with Ask every time the bar ends with Send to kitchen + Take payment (table: send first, counter: pay first).
- Guest tabs (switch in Orders & Kitchen): Guest/Tab/TabPayment models (tabs app, migrations tabs 0001, invoices 0012-0013, businesses 0022), Add to tab on Take payment and Bill & pay, Open tabs list and Tab screen with Settle full / Pay part (oldest bill first), visible bill search on Sales. display_check opens the new screens and sheets.
- Order bar: Send to kitchen always left, Take payment right (style follows order type), equal height; laptop panel pins total + buttons.
- Laptop order screen: panel runs full height; compact one-row items (tap to open Rate/note/Remove).
- Guest tabs polish: Added-to-tab success text, Part paid left, proof thumbnails (Owner/Manager), search badges, durations.
- Barn fixes: ek-setup apply links same-named ingredients (case/space-insensitive) and skips a bad dish instead of failing; Add stock item shows a duplicate-name error with "Use existing item"; Check recipes matches typed names, guesses units, "Main item: not set", "Already set up"; unit kind pre-selects g/ml/piece; stable group chips.
- Barn fixes 2: a turned-off stock item with the same name is brought back (not a 422); "Bought in" starts at Loose for every unit kind; Kitchen/Floor badge polling stops once the add-on is off. See PR.
- Shared ("Don't track per dish") stock items can now be dish/batch ingredients and are no longer hidden from pickers; toggle reworded. See PR.
- Setup apply fix: new ingredients sent with create:true, dishes with no main item keep their lines, new dishes pre-ticked under 'New dishes', 'Last counted' plural. Check: check_ek_payload.mjs.
- Create invoice rebuilt on the New order layout (tiles + Items to bill panel, pinned Save invoice/Cancel); no review step; Record sales hub wording; shared OrderBar.
- Setup apply: duplicate ingredient in a dish merges, blank amounts blocked in Check recipes and dropped server-side, skipped reason says why, 'New dishes' first.
- Consistency: one date style (20 Dec / 20 Dec 2025), shared plural + unitFor helpers, menu-scan review dead end, batches only when a ticked dish uses them (removed ones not suggested again).
- **Kitchen setup: one name per ingredient.** Plain names (prep notes go on the recipe line, new `SellItemIngredient.note`), alias-aware matching to existing and turned-off items (`ai/ingredient_names.py`), prompt v5, Check recipes shows "X (you call it Y)", step 1 says when no batches. `manage.py merge_duplicate_stock` is a dry-run cleanup for business 25 only.
- **Kitchen setup polish.** Check recipes: title = stock name, grey note under it ("EK suggested X" only without a note), duplicates say "X was listed twice — combined" on the line. Dishes keep the ingredient they are named for (main item), prompt v6, family AI calls run 4 at a time with timing logs.
- **Count sheet photo fixes.** Several photos per import read in page order (exact repeats dropped); only kg/g/L/ml units are taken as written, "PC"/no unit is asked once per word (remembered per business, `CountUnitWord`); brands kept; suggestions only for the same product (`same_product`); lines on one item add up ("3 lines add up to 126"); pack size can be saved or used once; new items take the chosen unit.
- Count import confirm hardening: server errors now log a traceback to stdout and answer JSON `server_error`; confirm refuses oversize quantities/pack sizes and unforeseen save errors per sheet (422) instead of a 500; review sends identical /evaluate/ calls once. Tests: `countimport/test_confirm_shapes.py`.
- Count import confirm 500 on Postgres: the import row lock now uses FOR UPDATE OF self (also invoice import). CI runs the full backend suite on Postgres; locally `npm run test:postgres` (needs Docker).
- Dishes: delete never-sold dishes (DELETE sell-items/<id>/, delete-unused/); a turned-off dish no longer owns its name or short code (migration stock 0018); Home counts only active dishes, "Check N recipes" for EK estimates.
- Manager role now has counts.create and wastage.create (counts review/import already). Deleting counts/wastage, deadlines and alert rules stay owner-only. Take payment: no kitchen line when kitchen is off; typed order name prefills Customer name.
- Manager training fixes: count asks about every flagged item and sends all confirm_ids; Floor link on Home; order Done returns to Home/Floor/Sales; dine-in default label; closing count past its time reads "is late".
- Opening count starts from the last closing count (minus wastage, plus purchases since; owner/manager only); small pack fractions never show as 0; count check asks about every flagged item; opening past its time reads "is late".
- Opening count first: counts/today/ next_action stays opening until it is done (or the owner skips it: counts/skip-opening/); stock on hand = last count + purchases - wastage - usage; Stock list: bought-only note, Count link, no "Not bought yet"; Home Stock card always shown.
- Per-item last count: opening prefill = each item's latest count (any kind) + purchases - wastage since; bought-only on hand = purchases - usage - wastage; pack chip no longer shown twice.
- Count chain: every count form starts from the previous count minus wastage (opening from last closing, closing from today's opening); prefilled rows flagged; big-drop check; Fix a number (today only, audited); closing before its time asks; bill sales timed by created_at in expected stock and the gap.
- Landing swap: B is now the home page (landing/index.html, ?v=b, img/), A is /b/ (landing/b/index.html, ?v=a); AB_SPLIT=off serves B, on splits 50/50 with A; scripts/check_landing.mjs.
- Landing pricing: Free / Growth / Pro cards with a Monthly-Yearly toggle (landing/index.html), FAQ cost answer; check_landing.mjs covers toggle, order and plan links.
- Landing: no sideways scroll at any width 320–1440px (hero phone clipped, header and a grid fixed); check_landing sweeps every 20px.
- Landing pricing: 3-in-a-row from 768px; phones get a snap carousel centred on Growth with tabs and dots. Free card drops "per outlet, + GST". (check_landing covers swipe, tabs, keys)
- Sales WhatsApp contact is now +91 88674 64747 (plans.py, landing footer); the old number is the Cloud API bill sender only.
- WhatsApp bills (Meta Cloud API): public /bill/<token> page, worker sends the ek_bill template, webhook updates wa_status.
  Owner switch in Orders & Kitchen; Growth/Pro or admin override; counts against whatsapp_bills. See docs/ops/whatsapp.md.
- No Free plan: Growth/Pro only, 3-month Growth trial -> 7-day grace -> read-only (402 on writes), admin Mark as paid, sales emails via worker.
  Landing shows two plans; app has a billing banner, status on Your plan and a trial screen at the end of signup. See docs/ops/billing.md.
- Bought-in items: an existing dish can be switched Made here <-> Sold as bought (Edit sheet), several at once (What you sell > Select), and the menu scan
  suggests Bought for ready-made items. Bought items link 1:1 to a same-name stock item, need no recipe, and cost/count like any stock item.
- Follow-ups: count tests run on a frozen clock (21:00 IST, plus a 00:30 case); landing buttons say Start free trial; grace text for ended paid plans; whatsapp_override removed.
- Performance: stock figures, gap alerts, stock list and reports are batched (about a tenth of the queries) and cached 60 s per business; gunicorn 3x4 threads;
  slow requests logged as JSON. Tab payments on UPI/card/bank need a proof photo only (no reference number). See docs/ops/performance.md.
- Menu scan: AI recipes are now optional (switch on the review screen, off by default; stored as MenuScan.ai_recipes), options (e.g. 4/6/12 pieces) become one dish each,
  and EK suggestions drop tap water, cap frying oil, flag big proteins and merge near-duplicate ingredient names. Later: What you sell > Suggest recipes with AI.
- Recipes made easy: recipes list main items only (salt, spices, oil, sauces, water are kitchen consumables, tracked from purchases and shown on Reports); best sellers screen (top 10 by 30-day
  sales), one dish per card, and sizes from one dish (set one size, EK works the rest). AI suggestions are main items only, max 3.
- Recipes part 2: laptop recipe grid (What you sell > Grid view, one save for the changed dishes), "Say the recipe" (browser speech or typing, EK parses it,
  owner confirms; counts as 1 AI use), finished foods never auto-marked as staples, sizes screen has a sticky Save all.
- Counts made easy: daily vs weekly item lists (weekly day lists all), count by shelf with "Next: <shelf>", moved items first and "Same as before" folded, blind spot checks
  (Home card, Reports list), Settings > Counting. Recipe grid columns are now the top-3-by-cost items only (max 12). Spot counts never feed the next opening/closing.
- Gap after midnight + shared cache: the closing-count gap's "sales missing" check now walks business days (a 00:30 count belongs to the day before; bills use the business day of their time). Backend and worker share the stock cache through the `ek_cache` volume at /var/cache/easykharcha.
  AP step after deploy: set `CACHE_LOCATION=/var/cache/easykharcha` in deploy/.env.production. Tests run at six fake clock times.
- Spot checks no longer depend on the time of day: a closing time before the business day starts (1 am) is now on the next calendar day, and a bill rung up before the day began no longer starts today's spot-check clock.
  The count tests run on a frozen clock (21:00 IST) with new cases at 22:59, 23:30, 00:30, 04:50 and 05:10; the full suite passes at 21:00, 23:30 and 00:30.
- Daily count list re-picked: score = shelf value + 14-day recipe use (money, or dishes x sales when unpriced) + boost for proteins, frozen ready items, canned/bottled drinks and bread; consumables never; best-seller main items always; 8 to 15 items. A list the owner edited is never re-picked (`daily_list_edited_at`).
  Shelf guesses fixed (spices/powders and onion/potato to Dry store, patty/nuggets/momo/fries to Freezer, fruit to Fridge); items placed by hand keep their shelf. Opening says "Today", closing "Tonight"; shelf header "N counted · M kept of T". `daily_list_report` is read-only.
- Counts: the owner chooses. New setting `count_mode` ("full" default for every business, existing and new; "short" = daily list on ordinary days, everything on the weekly day). EK never switches it and no longer auto-picks the daily list at setup or in migrations; the picker screen pre-ticks EK's suggestion the first time and saves only when the owner taps Save (GET suggestion, POST daily_ids; "auto" removed).
  Full mode ignores count_frequency in the count form, the save check and spot checks; subtitle "All items · about N minutes", no Daily/Weekly toggle. Settings › Counting has "What do you count every day?"; short mode shows the weekly day and "Pick daily items" (search, shelf groups, "N daily · M weekly"). Migration businesses/0029.
- Recipe grid matches R5: one call `GET recipes/grid/` (7 queries; dishes, lines, saved cost, stock prices, size groups, missing prices); 76x36 cells (filled/empty/changed colours), sticky header + dish/cost columns, one 48px row each, header bar with Add column and Save N recipes, Category dropdown, tooltips, skeleton loading. Set a missing price from the grid ("—" or the header "₹?"): saves the stock item's usual price per kg/L/piece/pack, never a purchase.
  Owner only: Managers have neither sellitems.manage nor stockitems.manage, so they cannot open the grid or set a price (flagged). Counting: choosing "A short daily list" no longer saves; saving the picker sets the list and count_mode=short together; "Everything" saves at once.
- Managers can edit menu, recipes and stock items, if the owner turns it on (Team › switch, `BusinessSettings.managers_edit_menu`, off by default). `permissions_for` adds sellitems.manage + stockitems.manage to Managers at check time only (nothing copied; off removes access at once); other roles unaffected. Daily-items picker, counting/spot settings, team, plan, business details and deleting items with history stay owner-only. A Manager's successful writes under the switch add an audit row `manager.menu_edit` (who, method, path, when) via `businesses/menu_audit.py`.
  App: settings hub, What you buy/sell, batches and Storage areas open for Managers with the switch (nav and rows from /me/ permissions). Migration businesses/0030. Tests `businesses/test_managers_edit_menu.py`.
