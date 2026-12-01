# Orders and Kitchen Tokens: Step 0 audit (read-only)

Findings from reading the code. Nothing was changed, run or started. Paths are repo-relative.

## 1. Invoice creation

- **Flow.** `POST businesses/<id>/invoices/` (`invoices/views.py`, `sales.create`) calls
  `invoices/service.py::create_invoice(business, user, data)`. `data` is the raw request body.
- **Validation.** `InvoiceCreateSerializer` checks the header. `_clean_lines` checks each line and
  recomputes `amount = qty x rate`. `parse_payment` checks the payment. GST is resolved from
  `BusinessSettings` (`businesses/gst.py::resolve_gst_rate`). Tax is computed per business setting.
  All of it is checked before any write.
- **One transaction.** Yes. A single `transaction.atomic()` takes the `InvoiceSequence` row
  (`select_for_update`) and the GST sequence row when GST is on. It then creates the `Invoice`, calls
  `sales.service.record_sales` (one `Sale` per line) and bulk-creates the `InvoiceLine` rows. A failure
  rolls back everything, including the number. Idempotency is a unique `(business, idempotency_key)`,
  with an `IntegrityError` fallback that returns the winner.
- **Callable from another service.** Yes in principle, because `atomic()` nests as a savepoint. In
  practice the function takes the raw request dict and runs its own serializers, and the audit log and
  `log_paid` run after the atomic block. For an Order it needs a small refactor: split out
  `create_invoice_from_lines(business, user, lines, header, payment, key)` that runs inside the
  caller's transaction, and make the audit calls happen on commit (`transaction.on_commit`). The HTTP
  path then calls the same function.
- **Input.** `lines[{sell_item, quantity, rate?, amount?}]` (rate defaults to `SellItem.selling_price`),
  `sale_date?`, `customer_name?`, `customer_phone?`, `payment?{mode, proof_id?}`, `idempotency_key`,
  optional client totals that are checked against the server's. There is **no discount** (refused),
  no per-line notes and no per-line tax mode. Tax mode comes from settings: tax invoice, bill of supply
  or customer bill.
- **What breaks if built from an Order's items.**
  - An item that was deactivated since it was added to the order: `_clean_lines` only accepts active
    sell items, so settlement can fail.
  - A rate that was edited on the order line: `rate` is accepted and `amount` is recomputed, so this
    is fine.
  - Item notes: there is nowhere to put them on an invoice line today.
  - Day boundary: `sale_date` must not be in the future. An order opened late at night and settled
    after midnight needs a rule (see risks).
  - GST gets settled at settlement time, not order time. That is correct, but it means the order total
    shown earlier can differ from the invoice total when tax is on.

## 2. Data model (proposal)

New app `orders/`. Every row has `business` (FK, PROTECT, indexed). User FKs use `SET_NULL`, as
`Invoice.created_by` does today.

```
Order
  business FK; number (per-business, optional, shown to staff)
  label CharField(80) free text ("Table 4")
  order_type: dine_in | takeaway | delivery
  status: open | closed | cancelled
  invoice OneToOne(Invoice, null, PROTECT, related_name="order")   # set at settlement
  opened_at, opened_by FK(User)
  closed_at, closed_by FK(User)             # = settled, or cancelled
  cancelled_at, cancelled_by, cancel_reason
  idempotency_key (unique with business)    # same pattern as Invoice
  created_via: counter_prepaid | open_order

OrderItem
  order FK; sell_item FK(SET_NULL, null)    # keep the row if the dish is later removed
  name (snapshot), rate (snapshot), quantity Decimal(10,3), notes CharField(200)
  position; added_by FK(User); added_at; token FK(Token, null)   # which token carried it
  removed_at, removed_by                    # soft-remove, so a token's history stays true

Token
  business FK; order FK
  business_date Date                        # local date (Asia/Kolkata), taken in the same transaction
  daily_no PositiveInteger                  # shown as "T-042"
  unique(business, business_date, daily_no)
  kind: first | add_on
  status: open | done | cancelled           # "Closed" shown to staff as "Done"
  created_at, created_by
  closed_at, closed_by                      # who marked it Done
  cancelled_at, cancelled_by

TokenItem
  token FK; order_item FK(PROTECT)
  name, quantity, notes                     # snapshot, so edits to the order never rewrite a token

OrderChangeNotice   (Phase 2)
  token FK; order FK; kind: item_removed | qty_changed | note_changed | order_cancelled
  detail JSON (before/after, small); created_at, created_by
  seen_at, seen_by                          # kitchen acknowledges
```

- **Snapshots.** `name`, `rate` and `notes` are copied onto OrderItem and TokenItem, the same pattern
  `InvoiceLine.name` already uses.
- **Daily counter.** New `TokenSequence(business, business_date, last_number)` with a unique constraint
  on `(business, business_date)`. It follows the existing `InvoiceSequence` and `GstInvoiceSequence`
  pattern: `get_or_create`, then `select_for_update().get()`, then +1, all inside the transaction that
  creates the token. Postgres serialises on the row lock, so two simultaneous requests get different
  numbers. The first token of the day races on `get_or_create`; the unique constraint plus a retry on
  `IntegrityError` covers that. The date comes from `sales.service.business_today(business)`, so it
  resets at local midnight. It does NOT use `day_starts_hour`, which is a counts-only shift. Ask the
  owner whether a late-night kitchen wants a different day start.
- **Timestamps.** Order: `opened_at`, `closed_at`. Token: `created_at`, `closed_at`, `closed_by`.
  Invoice already has its own `created_at` and `paid_at`.

## 3. Settings and permissions

- **Settings.** `BusinessSettings` (`businesses/models.py`, one row per business) already holds the
  invoice and GST fields and `require_payment_proof`. Add there: `kitchen_tokens_enabled`,
  `open_orders_enabled`, `default_order_mode`, `show_token_on_bill`, and wait-time limits
  (`token_wait_warn_minutes`, `token_wait_late_minutes`). Each is a migration plus a serializer field.
  Edits go through a new `orders-settings/` endpoint (Owner, `settings.manage`), mirroring
  `invoice-settings/`.
- **Team and roles.** `businesses.Access(user, business, role)`, roles owner/manager/head_chef/helper.
  `businesses/permissions.py` maps role to a fixed permission set. `require_permission` looks the
  access row up fresh on every call, and `MeView` returns `sorted(permissions_for(role))`
  (`businesses/serializers.py:224`).
- **Per-person "Can use the Kitchen board".** Roles are fixed tables today, so a per-person flag does
  not fit as is. Proposal: add `Access.can_use_kitchen` (BooleanField, default False). Make
  `permissions_for` take the access row (`permissions_for(access)`) and add `kitchen.use` when the flag
  is set and the add-on is on. The Owner always has it. `MeView` and `require_permission` already
  build the set from the access row, so only these two call sites plus `team.py` (lines 88 and similar)
  change. The team add and edit endpoints get the flag. The mobile app keeps using `can(permissions,
  'kitchen.use')`.
- **Who can create invoices today.** `sales.create`: Owner and Manager. Head chef and Helper cannot.
  Orders need new permissions: `orders.create` (counter staff) and `orders.settle`. Decide whether a
  Helper may take an order without seeing sales.

## 4. Mobile navigation

- **Bottom nav.** `mobile/src/ui/AppShell.tsx`. `navItems(strings.nav, limited)` returns `primary`
  (phone tab bar) and `more` (a "More" sheet on phones, the side nav at 840px and up). Each item has an
  optional `permission` string or array, filtered by `hasNavPermission`. `isLimitedRole` (no
  `stock.view` and no `purchases.view`) switches Head chef and Helper to a two-item bar (Today,
  Wastage). Gotcha: the Kitchen board would have to be added to this limited branch too.
- **Per-person items and a badge.** Per-person visibility works by giving the item `permission:
  'kitchen.use'`. There is no badge support: `NavItem` has no count field. Add an optional `badge`
  number prop and render it in the tab and side-nav item. The count needs a data source (see 5). The
  app has no shared data store: each screen fetches with `api()` and local state.
- **Reuse for New order.** The Create invoice screen is `mobile/app/invoices/new.tsx`. Reusable as is:
  `AddItemSheet.tsx` (dish search, quantity, rate), `InvoiceItemsCard.tsx`, `PaymentPicker.tsx` (with
  `useRequireProof`), `money.ts` (client totals, with parity script), `validate.ts` and
  `refusal.ts`. Not reusable as is: the page itself (customer phone, date, review stage and idempotency
  draft are woven into one 400-line component). Step 1 should extract a `useBillDraft` hook and the
  review body into shared pieces rather than copying them. `AddItemSheet` needs an optional notes
  field.

## 5. Refresh

- **How data loads today.** Plain `api()` fetch wrapper (`src/api/client.ts`) with per-screen
  `useEffect` and local state. No data library (no react-query or swr), no websocket, no SSE, no push.
  The only polling is a `setInterval` on the import screens (`import-invoice.tsx`, `import-count.tsx`),
  which poll every 2 to 3 seconds while reading.
- **Simplest safe board refresh.** Poll `GET kitchen/tokens/?status=open&since=<cursor>` every 4 to 5
  seconds, only while the screen is focused and the browser tab is visible (stop on
  `visibilitychange` and on blur). Return a small payload with a `version` or `max(updated_at)`, and
  support `If-None-Match` or a `changed: false` reply to save bandwidth. This fits Django on Postgres
  without new infrastructure. Server-sent events would work later but need ASGI and a proxy that does
  not buffer.
- **Badge on other screens.** One `useKitchenCount` hook plus a small shared store, so a single poll
  (about 10 to 15 seconds, using `GET kitchen/summary/` that returns only open and late counts) feeds
  the nav badge. It runs only for people with `kitchen.use`. It pauses when the tab is hidden.
- **Service worker.** `mobile/public/sw.js` never caches `/api/` or `/media/` and only caches
  same-origin GETs for the app shell (hashed assets, cache-first; page navigations network-first).
  So an old board's data cannot be served from cache. Offline, `api()` refuses writes
  (`src/api/client.ts`), and a read fails and shows an error. The board must show "Offline: last
  updated hh:mm" and must NOT keep showing old tokens as if current. Keep the last good payload in
  component state only, with a visible stale banner.

## 6. Print and share

- **What exists.** `src/invoices/billText.ts` is the one bill text builder: `buildBillText` (WhatsApp
  text), `buildBillLines` and `buildReceiptLines` (32-column receipt). `InvoiceActions.tsx` has Send on
  WhatsApp (`https://wa.me/<number>?text=`) and Print, which calls `print.ts::printReceipt` (a
  print-only box and `window.print()`). There is no PDF and no native share sheet (`navigator.share` is
  not used).
- **Where the token goes.** In `billText.ts`, add an optional `token?: string` ("T-042") to
  `BillInvoice` and emit a line in `buildBillLines`, which both WhatsApp and the receipt use.
  `scripts/check_bill_text.mjs` pins the output and is part of `npm run check`; it needs new cases. The
  invoice response must carry the token(s) (`order.tokens[]`) when `show_token_on_bill` is on.
- **Kitchen slip.** A separate printable token slip is not requested. If wanted later, it reuses
  `print.ts`.

## 7. Existing screens and endpoints to touch in Phase 1

- **Backend.**
  - `invoices/service.py` (extract the shared core, see 1)
  - `invoices/serializers.py` (the invoice response gains `order_id`, `token_labels`)
  - `invoices/views.py` (list filter or an `order` field)
  - `businesses/models.py` (settings fields, `Access.can_use_kitchen`)
  - `businesses/permissions.py`
  - `businesses/team.py` and the team serializers
  - `businesses/serializers.py` (settings, `MeView`)
  - `businesses/urls.py` (settings endpoint)
  - `sales/orders.py` (the order card could show the token and order label)
  - `config/urls.py` (new `orders/` app), `audit/` actions
- **Mobile.**
  - `src/ui/AppShell.tsx` (nav item and badge)
  - `app/invoices/index.tsx` (Recent invoices: token or order badge)
  - `app/invoices/[id].tsx` and `InvoiceBody.tsx` (order and token info, void warning)
  - `app/invoices/new.tsx` (success screen: show token)
  - `src/invoices/billText.ts`
  - `app/sales.tsx` and `src/sales/OrderCard.tsx` (show the order label and token chip)
  - `app/team/[id].tsx` and `app/team/index.tsx` (Kitchen flag)
  - `app/invoices/settings.tsx` or a new Orders and Kitchen settings screen (Bill settings is
    Owner-only and GST-heavy, so a separate screen is cleaner)
  - `src/strings.ts`, `docs/MAP.md`
- **Tests and fixtures likely affected.**
  - `scripts/smoke.py` (47 checks; invoice and team checks, plus the `/me` permission set)
  - `scripts/check_bill_text.mjs`
  - `scripts/check_invoice_totals_parity.mjs`
  - `scripts/flow.mjs` team scenarios
  - the `permissions_for` signature change affects every caller (about 5)
  - the migration check (`makemigrations --check`)

## 8. Void

- **Today.** `invoices/service.py::void_invoice` locks the invoice, soft-deletes its `Sale` rows
  (`is_deleted`), sets status void with voided by, at and reason, and logs `invoice.void`. It is
  idempotent. Invoice numbers are not reused. Sales and daily reports drop the voided rows by themselves.
- **Can an Order and its tokens stay untouched?** Yes. Nothing in `void_invoice` references any other
  table, and the proposed `Order.invoice` link is a plain OneToOne with no cascade, so the order stays
  `closed` and its tokens stay as they are. Nothing blocks this.
- **What to add.** The void sheet shows a warning when the invoice has an order: "This order and its
  kitchen tokens stay as they are." The order screen shows "Invoice voided" next to the closed order.
  Re-billing the same order after a void is out of scope, and `OneToOne` would block it. Decide this
  before Phase 2.

## 9. Risks (biggest first)

1. **The invoice service is built around a raw HTTP body.** Calling it from an Order flow without
   copying it needs a refactor of the most important money path (GST numbering, idempotency, payment
   proof claim). A mistake here breaks bills. Mitigation: extract carefully, keep one code path, and
   protect it with the existing smoke and parity checks.
2. **Permissions are role tables, and the app has no per-person flag.** `can_use_kitchen` changes
   `permissions_for` for every caller, and the limited-role nav branch (Head chef and Helper) ignores
   per-item permissions. It is easy to leave a path that shows or hides the board wrongly. The server
   check must be the source of truth.
3. **Day boundary and daily numbering.** Token numbers reset at local midnight, but invoices use
   `sale_date <= today` and `day_starts_hour` is a different concept for counts. An open order that
   crosses midnight, a settled-next-day order, and a token created at 00:01 for a 23:59 order all need
   explicit rules, or the Sales and Reports numbers drift.
4. **Real-time expectations on a polling app.** Owners will expect the board to feel live. With a
   4 to 5 second poll on a free-tier-sized backend, many open tabs add steady load. A stale or offline
   board can make the kitchen miss food. Needs a stale banner, a pause when hidden, and a cheap
   "changed?" endpoint.
5. **"Every order is an Order record" vs the existing manual flows.** Record sales (manual) and Create
   invoice already exist and are separate on purpose. A prepaid counter sale would create
   Order + Invoice + Token in one transaction, but old invoices and manual sales have no Order. Sales
   by invoice, reports and the invoice list must treat "no order" as normal. Also, invoice lines have
   no notes and no discount, so an Order with item notes or a discount cannot be represented on the
   invoice unchanged.

Smaller surprises: `Sale.source` only has manual and invoice (an order-created sale is still
`invoice`); the invoice list and Sales screen pass through a masked phone and no customer name; and
`sell_item` must be active at settlement.

## Proposed Phase 1 build order

1. **Invoice core refactor.** Extract `create_invoice_from_lines` (runs in the caller's transaction).
   No behaviour change, and the smoke and parity checks stay green.
2. **Settings and permissions.** `BusinessSettings` fields, `Access.can_use_kitchen`, `kitchen.use`
   and `orders.*` permissions, an Orders and Kitchen settings screen, and the team member toggle.
3. **Orders models and counter flow API.** Models above, `TokenSequence`, and prepaid
   `POST orders/` creating Order + Invoice + Token in one transaction, with idempotency.
4. **New order screen.** Extract shared bill-draft pieces from `invoices/new.tsx`, add the notes field
   to `AddItemSheet`, and add the order type chips. Prepaid only.
5. **Kitchen board.** `kitchen/tokens/` list, mark Done, polling, stale banner, nav item and badge.
6. **Bill and screens.** Token on the bill (`show_token_on_bill`), invoice and Sales chips, the void
   warning, `docs/MAP.md`, `docs/STATUS.md`, and new smoke checks.

## Questions for the owner

- Token day boundary: calendar midnight, or the business's own day start?
- May a Helper or Head chef take orders (`orders.create`), or only Owner and Manager?
- After a void, may the same order be billed again, or is it closed for good?
