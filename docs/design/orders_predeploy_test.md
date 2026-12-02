# Orders, Kitchen, Floor and Tables: pre-deploy test round (Step 7)

Scope: everything merged since commit `a3a2c75` (the last confirmed deploy). Throwaway data only. No
secrets in this file. Nothing here changed a feature. One small fix was made (see "Fixed").

## A. Backend

### A1. Migrations (since a3a2c75), in order

| # | App | Migration |
|---|-----|-----------|
| 1 | businesses | `0012_business_types_gst` |
| 2 | businesses | `0013_seed_business_types_gst` (seeds the GST rules, effective 22 Sep 2025) |
| 3 | businesses | `0014_businesssettings_require_payment_proof` |
| 4 | businesses | `0015_orders_foundation` (kitchen/orders settings, `Access.can_use_kitchen`) |
| 5 | businesses | `0016_floor_and_service` (the Service staff role) |
| 6 | invoices | `0008_gst_invoice_fields` |
| 7 | orders | `0001_orders_foundation` |
| 8 | orders | `0002_tokens_and_items` |
| 9 | orders | `0003_dining_tables` |
| 10 | orders | `0004_floor_and_service` |
| 11 | sales | `0003_sale_entry_group` |

Results:
- Fresh database: all migrations apply cleanly. PASS.
- Upgrade path: a database built with the code at `a3a2c75`, holding a business, an item and a paid
  invoice, then migrated with the current code. All 11 apply; the old invoice keeps its number
  (`EK_<id>_INV-000001`), total, paid status, document type and its one sales row; the new settings
  default correctly (Kitchen off, bill token on, 10/20 minutes); the Owner's kitchen flag is false.
  PASS.
- Copy of the current dev database: `migrate` has nothing to apply; `check` clean. PASS.
- `makemigrations --check`: no changes. PASS.

### A2. Token numbering under parallel requests
- **Postgres 16: NOT TESTED.** No Docker, `psql` or Postgres is installed on this machine. The row-lock
  path (`select_for_update` on the token counter row) is therefore unproven on Postgres. It follows the
  same pattern as the invoice number sequence, which already runs in production.
- On SQLite (a throwaway file database, 20 threads, `scripts/predeploy_parallel.py`): 20 parallel
  prepaid orders gave token numbers 1 to 20, all unique, no errors. This proves the logic and SQLite's
  write lock only.
- Recommended after deploy: place several orders quickly from two phones and check no two tokens share
  a number.

### A3 and A4. API behaviour (`python manage.py test orders`, 27 tests: 12 new in `orders/test_predeploy.py`)
All pass. Covered:
- Invoice through the refactored core: customer bill, replay by key, void, numbers `INV-000001`,
  `INV-000002`; totals; sales rows (before tax); optional proof (UPI without proof allowed, refused when
  the setting is on, accepted with a proof); tax invoice (5% on 200 gives 10.00 tax, total 210.00, GST
  number `INV/...`, sales row 200.00); bill of supply (`BOS/...`, no tax). Sales daily summary and
  by-invoice are correct, and a voided invoice drops out.
- Orders: Kitchen off gives the plain 403 message on every order, kitchen, floor, tables and order-read
  endpoint; prepaid cash and UPI; Unpaid refused; `mode=open` refused; bad payment mode refused; GST
  order total equals the invoice (210.00); a disagreeing client total is refused and nothing is written;
  replay with the same key returns the first result with one invoice, one token, one order; a failure
  inside the token step rolls back the invoice, order, items and sales and burns no number.
- Tables: bulk add 12, repeat skips 12, name uniqueness ignoring case, rename, deactivate, order with a
  table (label is the table name), takeaway with a table refused, inactive table refused, Owner-only
  writes (a Manager can read).
- Kitchen: close twice (second reports who closed it), Undo as Head chef within 60 seconds and refused
  after, reopen as Manager, Helper without the flag refused on every kitchen and floor endpoint, open
  count, closed-today average.
- Floor: deliver (refused before Done), deliver twice is safe, undeliver window (deliverer 60 seconds,
  Owner any time), Service staff can view and deliver but cannot create an invoice, place an order, list
  invoices or read settings, and has no kitchen access without the flag; reopening a token clears
  delivered.
- `?open_tokens=1` returns only invoices with an open token; a plain invoice has no order fields.
- Void leaves the order Closed and its token Open.
- Order read endpoint: Owner, Manager, Head chef (flag) and Service staff can read; a Helper without the
  flag cannot; an unknown order is 404.
- Admin "delete business" still works with orders, tokens and tables present.

Observation, not a blocker: `sales/day/` returns `sales_total` as `"200"` where an invoice total is
`"200.00"` (the app formats it, so nothing shows wrongly).

### A5. Service worker
`mobile/public/sw.js` never caches `/api/` or `/media/` (`isNeverCached`), only same-origin GETs for the
app shell. `scripts/check_sw_fetch.mjs` (part of `npm run check`) passes. An old Kitchen board cannot be
served from cache; offline, the board keeps the last list in memory with a banner.

## B. Browser pass (one pass, localhost, throwaway business, phone 390px and tablet 1180px)
Script: `scripts/predeploy_browser.mjs` (seed and clean-up: `scripts/predeploy_seed.py`).

**34 checks, 34 passed** on the final run, no page errors. Earlier runs found the three problems listed
under "Fixed". Covered:

- Orders & Kitchen settings; Tables: add 12 at once, add "Bar 1", repeat adds skip the 12 existing.
- Record sales hub offers New order (Kitchen on).
- New order: order type chips first, Dine-in shows the Table dropdown with "No table" at the top, item
  with the optional note, payment step without Unpaid, success screen (token, table name, "Payment
  complete", all five buttons), exit and Done go to the hub and browser back never returns to payment.
  Dine-in with "No table" gives the label Counter. Takeaway shows "Name (optional)" with the
  placeholder "e.g. Rahul". Dine-in with no tables set up shows "Table or name" with "e.g. Table 4".
  The payment-proof section is not shown while the setting is off (order and Create invoice).
- Kitchen slip print view: business name, T-001, table name, DINE-IN, items as "1 × Tea", no prices,
  `@page` 58mm. (Browser print dialog opened; no physical printer was used.)
- Kitchen board (tablet): oldest first, chips, Done then Undo, Done as Head chef, offline banner keeps
  tokens and recovers, 26 tokens give a 4-column compact grid (phone: one column).
- Phone: the "done · Undo" message sits above the tab bar and Undo works (see Fixed 1).
- Floor as Service staff: entry in the bar, no Kitchen entry, Ready group, Delivered / Handed over,
  Undo, the "An order is ready" banner and the badge on another screen.
- Nav: Owner and Manager see Kitchen and Floor in More; Head chef (flag) sees Kitchen only; Service
  staff sees Floor only; a Helper without the flag sees neither. Service staff cannot place an order or
  an invoice (403) and the New order screen shows nothing to submit.
- Token chips and the Open tokens filter in Recent invoices; Sales by invoice with label and chips
  (Daily summary unchanged); invoice detail with the order line, Reprint slip, Close token and Reopen
  token; the token line on the printed bill and on the WhatsApp text with the setting on, and gone with
  it off; the void note.
- Create invoice (item, Paid, UPI, review, create) works as before.
- Kitchen tokens off: Kitchen and Floor entries, the Open tokens filter, the chips and the New order
  card all disappear.
- Signup page: the consent tick ticks and stays ticked (seen in a screenshot), and the GST toggle block
  is present.

**Service staff Home screen (reported as asked):** it shows the normal "Today" Home for a limited role:
"Good evening, <name>. Here's what needs your attention today. Today's counts are done. My entries
today. Only entries you made today. Nothing recorded yet today." The bottom bar has Today and Floor
(with the ready count). Nothing breaks, but the stock-count and wastage wording is meaningless to
front-of-house staff. Suggest a simple Floor-first Home for this role later.

**Not covered in the browser:** typing a GSTIN and creating a GST invoice through the screens (GST
invoices are covered by the API tests above, and the GST signup block was only checked for presence);
a physical 58mm printer; Postgres; a real phone.

### Fixed (very small, found by this round)
1. **Undo hidden behind the tab bar on a phone.** On the Kitchen board and the Floor, the bottom
   message ("T-061 done · Undo") was drawn behind the phone's bottom tab bar, so Undo could not be
   tapped (it hit the "Floor" tab instead). Now lifted above the bar on narrow screens
   (`mobile/app/kitchen/index.tsx`, `mobile/app/floor/index.tsx`). Verified by the phone Undo check.
2. **Compact Kitchen cards (25 or more tokens, 4 columns on a tablet):** the token number wrapped
   ("T-" over "002") and the timer chip ran off the card. The timer now drops under the number
   (`mobile/app/kitchen/index.tsx`). Checked in a screenshot.
3. **Kitchen slip quantity:** it printed "1.000 × Tea". Now "1 × Tea" (`mobile/src/orders/useSlipPrinter.ts`).

### Notes for the team (not fixed)
- The dev backend that was already running had stale code (the order read endpoint returned 404). It
  was restarted for this round. Deploys rebuild images, so this does not affect production.
- Login rate limits: 5 PIN logins per mobile per 15 minutes can be hit by repeated manual testing. The
  browser pass mints tokens for its throwaway accounts instead.
- Time shown on the Kitchen board follows `age_seconds` from the server, so a wrong phone clock is
  harmless (checked in the code, not changed).

## C. Wording
Searched the new strings (orders, kitchen, floor, tables, settings) and screens for vendor or technology
words and "AI". No "AI", API, server, database or vendor names appear on any new screen. Notes:
- `WhatsApp` appears on the existing "Send on WhatsApp" button (a product name, existing behaviour).
- "Printing the slip works from a web browser." says "web browser": a technology word. Suggest
  "Printing the slip works on the web version." Not changed.
- The New order screen reuses the invoice screens' item pieces, so the item sheet shows
  **"Add to Invoice"** and the list heading says **"Items to bill"** inside an order. Suggest
  "Add to order". Not changed (shared component).
- The word "token" is used as the business term (Kitchen tokens, T-042); it is intentional.

## D. Deploy checklist
Server path: `/opt/easykharcha/app`. Rollback point: the commit currently deployed, `a3a2c75`.
No new environment lines are needed for this release (orders, tables and the Floor read no new
variables). Keep `AI_FAKE` off in production.

```bash
cd /opt/easykharcha/app

# 1. Note the rollback point (expected: a3a2c75)
git rev-parse --short HEAD

# 2. Make the scripts executable, then back up the database BEFORE pulling
chmod +x deploy.sh deploy/backup.sh
./deploy/backup.sh

# 3. Pull exactly main, no merge commits
git pull --ff-only origin main

# 4. A pull can reset the executable bit
chmod +x deploy.sh deploy/backup.sh

# 5. Deploy, keeping a log
./deploy.sh 2>&1 | tee /tmp/deploy-$(date +%F-%H%M).log

# 6. Check the services are up
docker compose -f docker-compose.prod.yml --env-file deploy/.env.production ps

# 7. Check no migration is pending (exit code 0 means none)
docker compose -f docker-compose.prod.yml --env-file deploy/.env.production exec -T backend \
  python manage.py migrate --check && echo "no pending migrations"

# 8. AI_FAKE must be off: this must print 0
grep -c '^AI_FAKE=true' deploy/.env.production
```

Migrations that will apply on the server (in order): businesses 0012, 0013, 0014, 0015, 0016;
invoices 0008; orders 0001, 0002, 0003, 0004; sales 0003. If the server has already applied some of
the earlier ones, `migrate` simply skips them.

Rollback (only if needed): `git reset --hard a3a2c75`, rebuild and `up -d` as in `deploy/README.md`.
The migrations above are additive and are not reversed automatically; restore the backup from step 2
if the database itself must go back.

After deploying:
1. Create a test business, switch Kitchen tokens on in Settings, then try it end to end: add tables,
   place a prepaid cash order, see it on the Kitchen board, mark it Done, deliver it on the Floor,
   print the kitchen slip, send the bill, void the invoice.
2. In the admin, open every GstRule and check `effective_from` is on or before 22 September 2025
   (the seed uses 22 Sep 2025 for all 5 rules, checked here on the dev database).
3. On a real phone, open the signup page and tap the consent tick: it must tick and stay ticked.
