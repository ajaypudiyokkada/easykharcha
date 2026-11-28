# Import Stock Count — audit (Step SC-audit, read-only)

Read from the code on `main` at the start of this step. Nothing in the app was changed. Design
reference: `docs/design/easykharcha_import_stock_count_corrected.html` (44 screens, read first).

## A. Counts

- **Models** — `counts/models.py`: `StockCount` (business, `count_type`, `business_date`, `counted_by`,
  `submitted_at` auto, `deadline_at`, `is_late`, `minutes_late`, `missing_opening`) and `CountLine`
  (count, stock_item, `counted_qty` Decimal(10,3) nullable, `state` counted|skipped|not_sure,
  `confirmed_unusual`). Unique `(count, stock_item)`.
- **Create** — `CountListCreateView.post` (`counts/views.py`), `POST businesses/<id>/counts/`, body
  `{type, lines[{stock_item, state, counted_qty, entry_unit}], confirm_ids}`. One transaction
  (`StockCount.create` + `CountLine.bulk_create`), then `log_action("count.create")`.
- **Types today: only `opening` and `closing`** (`CountType`). There is no starting/spot type. "Starting
  stock" is just the business's first-ever count (`has_any_count` false), which the app frames as
  starting stock; it is saved as an `opening`. Opening and closing feed gap maths in `counts/gap.py`:
  `gap_window` runs from the previous count (an opening counts from its own date, a closing from the
  day after) to this one, and sums sales x recipes. A count with no previous count is
  `not_comparable / no_previous_count`.
- **Date: the create endpoint has no date field.** It always uses `business_date_for(business, now)`
  (now shifted by `day_starts_hour`). `submitted_at` is the real time. Gap maths uses `submitted_at`'s
  plain local date, not `business_date`. **A count for a chosen past date cannot be created today.**
- **"Not counted" today = a present line with `state=skipped`, `counted_qty=null`.** The create
  endpoint also *requires* a line for every active stock item ("Every stock item must be counted or
  skipped"), so the first-count screen sends untouched items as skipped. Never zero. Imports can reuse
  this exactly: lines not on the sheet become `skipped`. `gap.py`/`lines_with_gap` only use `COUNTED`.
- **Two counts per date:** one per `(business, count_type, date)` (DB unique constraint
  `unique_count_per_business_type_date` + `DuplicateCount` 409). So a business can have one opening and
  one closing per date, never two openings. The design's "A count for 28 Nov already exists - Importing
  adds a new count" is **impossible with today's constraint** (see Q1).
- **Closing needs an opening first** (`OpeningRequired`) unless the opening was missed.
- **Unusual guard:** `_is_unusual` (>3x the higher of the last 5 counted values or 7 days of purchases;
  needs a previous count; never for zero). Unusual lines raise 409 `needs_confirmation` with item ids;
  the client re-sends `confirm_ids`.
- **Idempotency: none on counts** (the duplicate-type-per-date constraint is the only guard). Invoice
  confirm has `idempotency_key`; counts do not.
- **Audit/permissions:** audit action `count.create` (`audit/log.py`). Permissions (`businesses/
  permissions.py`): `counts.create` = Owner (all), Head chef, Helper; `counts.review` = Owner, Manager.
  **Manager has `counts.review` but NOT `counts.create`**, so a Manager cannot create a count today.
  The brief says "Owners/Managers will import": that needs a decision (Q2).
- **Onboarding starting-stock count:** `mobile/app/count.tsx`. When `today.is_first_count` and the
  business has no `onboarding_completed_at`, after a successful save the **client** runs
  `finishOnboardingAfterStartingStock` (PATCH remaining wizard steps done/skipped, then `POST
  onboarding/complete/`). **Onboarding completion is client-driven, not server-side**, so an imported
  first count must trigger the same client call (or the server must do it in the confirm).
- **Counts list:** `GET counts/` returns only one date (default today), not history. The design's "Recent
  counts" list needs a history endpoint (H).

## B. Stock items

- **`StockItem`** (`stock/models.py`): name (<=120, unique per business case-insensitive), `unit`
  (choices: kg g L ml piece pack dozen tonne m sheet roll set box bag tray bottle), `unit_family`
  (weight/volume/count, derived), `pack_size_base_qty` (Decimal 10,3 nullable), usual_price, supplier,
  shared, goes_off, shelf_life_days, `group` (<=40, the "category" shown in lists), `low_stock_category`
  (perishable / fresh_semi / dry_staples / packaging_cleaning), low-stock overrides, active,
  `ek_key`, created_by.
- **Create:** only `POST stock-items/bulk/` (`StockItemBulkCreateView`, `skip_existing` option, cap
  `MAX_BULK_ROWS` 500, all-or-nothing row errors). **It is Owner-only** (`owner_access_or_403`). There is
  no single-item create endpoint. Required per row: `name`, `unit`. `low_stock_category` is NOT accepted
  on create (only PATCH with `stockitems.thresholds_manage`); `goes_off` true needs `shelf_life_days`.
  New items default to `dry_staples`.
- **Existing matching code:** (1) `ai/matching.py` - `normalise`, `match_stock_item`: exact normalised
  or `difflib` cutoff 0.82; recipe-only. (2) `invoices/normalize.py` - `normalize_name`, `similarity`
  (token-aware, word-order tolerant): the better tool, no models, reusable as is. (3)
  `invoices/import_matching.py::match_lines` - the tier ladder (remembered alias -> exact -> fuzzy >=0.92
  and 0.05 clear -> 0.6-0.92 check_match + <=3 alternatives -> one AI call for the rest); it is written
  against `SellItem`/`SellItemAlias`, so it needs a `StockItem` variant (the logic is parametrisable,
  the queries and the AI prompt are not). (4) `ai/recipe_composer.py`: `_canonical_ingredient_name` +
  `_build_alias_lookup` (alias table from `ai/knowledge/<sector>.json` `ingredient_aliases`),
  `never_merge` pairs (`_never_merge_pairs`/`_never_merge_conflict`), and `_guess_low_stock_category`
  (keyword-based; **private**, would need to be made public). **Only `restaurant_cafe.json` exists**
  (12 alias groups, 13 never_merge pairs); every other sector gets an empty library, so aliases and
  never_merge protect only restaurants today. "Looks like Tomato" = tier 2 fuzzy suggestion, reusable.

## C. Units

- **Backend** `stock/units.py` / **mobile** `src/units.ts` (parity checked by `check_units_parity`).
  Families: weight (g base; kg, tonne entry), volume (ml base; L entry), count (own unit, no
  conversion). Stored value is always the base unit.
- **Packets/bags/tins/bottles/boxes:** `PACK_ENTRY_UNITS = {packet, bag, tin, bottle, box}`. They
  convert only for a weight/volume item that has `pack_size_base_qty` (`entry_units_for`,
  `convert_entry_quantity`); otherwise `UnitEntryError` "Set this item's pack size before entering...".
- **Remembered size already exists per item:** `StockItem.pack_size_base_qty` (never locked by
  history, editable by PATCH). Nothing needs a new table for "remember the size": the confirm step
  writes it onto the item.
- **Gaps:** (a) **`tray` is not an entry unit** (not in `PACK_ENTRY_UNITS`) and "eggs in a tray" is a
  count-family conversion (1 tray = 30 pieces) that no code supports; (b) **`packet` and `tin` are entry
  units but not `Unit` choices** (an item cannot *be* in tins; it can be bought/counted in them if it
  has a size); (c) **one pack size per item**, so an item sold as both 1 kg and 5 kg packets cannot be
  remembered twice; (d) a count-family item (eggs in pieces, "packets" of cups) cannot take a pack size
  at all (`entry_units_for` returns only its own unit): the design's "Packing boxes: counted in
  packets, sheet says pieces" case is not supported.

## D. AI layer (generalise or copy?)

- **Reusable as is:** `StoredImage` (+ `images.py`: Pillow validate, EXIF strip, 1600 px q70 JPEG,
  private random name, sha256 of the original), `ai/files.py` temp storage, `purge.py` retention
  (`INVOICE_IMAGE_RETENTION_DAYS`, unattached cleanup after `INVOICE_PROOF_UNATTACHED_HOURS`),
  `ai/limits.record_usage`/`monthly_cost_cap_exceeded`/`_hit_n`, the `run_ai_jobs` loop (needs one more
  job type + stuck recovery), `provider/__init__` dispatch + AI_FAKE fixtures pattern.
- **Copy and adapt (do not generalise `InvoiceImport`):** `InvoiceImport` is bill-shaped (invoice
  FK, bill photo purge language, `ImportStatus` shared enum). Add a sibling `StockCountImport` with the
  same status machine rather than a polymorphic table; `process_invoice_import` is ~100 lines and its
  skeleton (load files, cap, extract, record_usage, readability, duplicates, match, checks, finish)
  copies cleanly. Add `StoredImageKind.COUNT_SHEET`, `AiUsageKind.COUNT_READ` / `COUNT_MATCH`, a
  `check_daily_count_read_limit` bucket (`COUNT_IMPORT_DAILY_CAP`, default 30), `provider.extract_
  count_sheet`, a new pydantic `count_schema.py` and prompt (`COUNT_PROMPT_VERSION`).
- **Purge catch:** `purge_expired_images` abandons stale imports of the invoice table only and treats
  `attached=False` photos older than 24 h as deletable; the count photo must be set `attached=True` at
  confirm and the stale-import rule extended to the new table.
- **Handwriting issues the prompt/schema must handle** (none handled today; the invoice prompt is
  bill-only): fractions (2½, 2 1/2, ¼); mixed units (1 kg 200 g, 1.5 kg); crossed-out lines
  (return as `struck_through` and ignore, never count); section headings (use as a hint for
  category/group, never a line); ticks/dashes/"--" meaning none vs blank; commas as decimals (2,5);
  English/Hindi/Kannada names (keep as written, never transliterate - same rule as menu scan), Hindi
  numerals (०-९); "dz", "pkt", "bori", "tin", "kg." abbreviations; the same item listed twice;
  quantity with no unit; total/summary lines and dates. The model must not do maths (sum "1 kg 200 g");
  the server parses and sums parts from `{qty, unit}` pairs.

## E. Excel / CSV

- **Installed:** only **`openpyxl 3.1.5` is present in the dev Python and it is NOT in
  `requirements.txt`** (so production would not have it: add it, pinned). `pandas` and `xlrd` are not
  installed (do not add pandas: heavy, and ~150 MB on a 2 GB server). `csv` is stdlib.
- **Recommended:** `.xlsx` via `openpyxl.load_workbook(read_only=True, data_only=True)` (cached values,
  never evaluates formulas); `.csv` via stdlib `csv`; **refuse `.xls`** (needs xlrd, old binary format,
  more attack surface) and **`.xlsm`/`.xlsb`** with a clear message ("Save it as .xlsx or .csv").
- **Safe limits:** file <= 2 MB (10 MB is the existing image cap, far too big for a count sheet); 5,000
  rows and 30 columns read per sheet; first 5 sheets listed; reject zip bombs by checking the sum of
  uncompressed member sizes (`zipfile.ZipFile.infolist()`) <= 20 MB before opening; read-only mode keeps
  memory low; ignore hidden sheets and merged cells beyond the grid; cell text trimmed to 120 chars;
  formulas: read cached values only (a formula with no cached value = empty cell, flagged); strip a
  leading `=`, `+`, `-`, `@` from names only if the file is ever echoed back as a CSV (we never
  write user text into a file, so no CSV-injection exposure on export).
- **CSV encoding:** try UTF-8 with BOM (`utf-8-sig`), then UTF-8, then `cp1252` (Excel for Windows);
  sniff the delimiter among `,` `;` `\t` with `csv.Sniffer` limited to the first 4 KB (Indian Excel often
  uses `;`). No new library needed (no chardet).
- **Template download:** build with openpyxl at request time (`GET stock-count-imports/template/`,
  no storage, no AI): sheet "Stock Count" with headings Item / Quantity / Unit / Category (optional),
  the business's own active items pre-listed (name + unit) so the owner only types quantities, plus a
  second "How to fill" sheet. Return as an attachment with `Cache-Control: no-store`. A static empty
  template is the fallback.
- **Parsing is deterministic and synchronous** (no queue, no AI, no cap): the column-mapping screen
  (`isc-map`, `isc-map-missing`) needs the first rows and sheet list *before* the job, so the flow is
  upload -> `GET` preview (sheets, headers, first 5 rows, guessed mapping) -> `POST` with the mapping.

## F. Mobile / PWA

- **Counts screens:** `mobile/app/count.tsx` (597 lines; the blind form, `QuantityInput`, unusual
  guard dialog, first-count framing, onboarding finish), `app/counts/index.tsx` (today's counts for
  Owner/Manager, remind sheet), `app/counts/[id].tsx` (detail with gaps). Draft persistence
  `src/screens/countDraftStorage.ts` (localStorage on web / SecureStore native, keyed by business +
  type; no secrets). Onboarding step is the same `/count` screen (first count) reached from `menu-scan/
  ek.tsx`/`done.tsx`/Home nudge.
- **File picking:** `src/forms/filePicker.ts::pickFiles({accept, multiple, capture})` is web-only and
  already takes any `accept`, so `.xlsx,.csv` works with no change; `forms/menuFileValidation.ts::
  resizeImageForUpload` for photos.
- **Reusable straight from Import Invoice:** the stage-machine pattern of `app/import-invoice.tsx`
  (start -> preview -> upload -> reading with polling/slow/stuck -> failed-by-code -> review -> success),
  `src/invoices/importStore.ts` (persisted draft + idempotency key), `usePhotoUrl.tsx` (token blob
  fetch of a private photo), `DateField.tsx`, `PickItemSheet.tsx` (pick an item), the Banner/Sheet kit,
  `GroupedList`, `QuantityInput` (unit chips from `entryUnitsFor`).
- **To build new:** the choice screen, column-mapping screen, count-review line cards (Matched / Check /
  New / Unmatched / Needs attention), add-new-item sheet, confirm screen, counts history list and a count
  detail "imported" variant. `app/counts/[id].tsx` has no photo support today. `app/counts/index.tsx`
  must become a history list (see A).

## G. Sanity checks

- **Existing:** only `_is_unusual` (counts/views.py), relative to the item's own history/purchases
  (needs one earlier count). No absolute ranges anywhere, so "500 kg of garam masala" on a brand-new
  item (no baseline, the usual import case) is **not** caught today.
- **Baseline is available:** `CountLine` of the last COUNTED value per item
  (`order_by("-count__submitted_at")`), same query `_is_unusual` runs. Plan: `import_checks`
  equivalent returns `check_quantity` with the last count and the 3x rule when a baseline exists; when
  not, an absolute guard by unit family (e.g. > 1,000 kg, > 1,000 L, > 10,000 pieces) with the same
  "Check this" state. Never auto-corrects. Reuse `counts/config.py` constants.

## H. Design gaps (HTML vs backend) and what the design misses

State / need -> what is missing:
1. **Count type chooser** (known): the HTML shows "Closing" labels but no chooser. `StockCount` only has
   opening/closing, no "starting"/"spot".
2. **Count date picker** (`isc-date`, old/future/missing): create has no date (A). Backend change.
3. **"A count for this date already exists - add another"** (`isc-date-existing`): blocked by the unique
   constraint (A, Q1).
4. **Add new item with category** (`isc-add-new`, `isc-add-all`): bulk create is Owner-only, has no
   `low_stock_category`, and the sheet's `Vegetables/Spices/Other` are `group` values, not
   low-stock categories (two different fields; design shows only one).
5. **Liquid units and tins in the add-new sheet** (known): the sheet lists g/kg/pieces/packets/bags only;
   `Unit` has no packet/tin; needs ml/L, tin, tray.
6. **Pack size remembered** (known; `isc-review-fixes` "How much is in one tin?"): `pack_size_base_qty`
   exists but only for weight/volume, one per item; count-family packs (tray of eggs, packets of boxes)
   unsupported (C).
7. **Save failed state** (known): none in the design. Also missing: partial-save/conflict, offline,
   idempotent retry ("saved already").
8. **Excel column mapping** (`isc-map*`): needs the preview endpoint (E). Not shown: wrong header row,
   units column holding things like "kg/bag", multiple sheets with different data, empty sheet,
   >5,000 rows, blank quantity vs 0.
9. **Counts history list** with "Imported from a sheet" and "30 items counted - 3 new items"
   (`isc-counts-list`): `GET counts/` is one date, has no source/new-item count. New fields needed.
10. **Count detail with photo / removed / Excel** (`isc-count-detail-*`): `StockCountSerializer` has no
    `source`, photo flag or `partly_saved`; needs a private photo stream endpoint and "photo removed".
11. **Review summary numbers** (Lines read / Matched / To check / New) and "12 items not on this sheet"
    -> computed from the draft + active items; trivial server-side.
12. **Listed twice** (`isc-review-fixes` Tomato): draft needs a `duplicate_of` check and a merge/choose
    UI; the design does not say if two lines for one item add up or the owner picks one.
13. **Low confidence / "Check this: 500 g"** (`lowconf`): needs `LOW_CONFIDENCE` + quantity check (G).
14. **"This item is counted in packets - sheet says pieces"** (Packing boxes): needs a unit-mismatch
    check; today a unit not accepted by the item is a `UnitEntryError`.
15. **Duplicate sheet banner** (`isc-confirm-duplicate`): need same-photo / same-sheet-signature
    detection (proposal 2). Excel: no stored file, so signature only.
16. **First count vs onboarding success** (`isc-success-onboarding`): the client-side finish (A) must run.
17. **Not in the design at all:** Hindi/Kannada names on screen; photo with several pages or a long sheet
    over two photos (one photo only per the design: say so); a line the owner wants to mark "counted 0"
    on purpose (distinct from not counted: the design has no way to enter a real zero from an import
    review, only skip); an "unreadable quantity" line state; no permission-denied view for Manager (Q2);
    a Back-from-review warning that unsaved edits are lost (the draft survives in `importStore`);
    the "Removed after N days" copy needs the real `INVOICE_IMAGE_RETENTION_DAYS`.

## Proposal (text only, no code)

### 1. Data model

- **`StockCountImport`** (`counts/` app): business, created_by, `source` photo|excel, `status`
  queued|reading|ready|failed|abandoned|confirmed, error_code/error_reason, `image` -> `StoredImage`
  (kind `count_sheet`, photos only), `file_sha256` (photo: of the original; excel: of the file bytes,
  not stored), `sheet_signature` (sha256 of the normalised `name|qty|unit` rows, sorted), `draft` JSON
  (`count_date` + printed text, `lines[{line_id, name_as_written, qty, unit, struck, confidence, flags,
  match{state,source,stock_item_id,suggestion,alternatives}, new_item_suggestion{unit, group,
  low_stock_category}, needs_pack_size}]`, `checks[]`), heartbeat/started/finished/abandoned, model_used,
  `count` OneToOne -> `StockCount` once confirmed, `confirmed_at`, `idempotency_key`.
  Excel parsing runs in the request (no queue); its draft is written straight to `ready`.
- **`StockItemAlias`** (business, `normalized_alias`, `kind` item|not_item, `stock_item` nullable,
  unique `(business, normalized_alias)`): same shape as `SellItemAlias`, written at confirm
  (`remember`). Hindi/Kannada aliases land here too. Optional `never_same` (pair) deferred.
- **Remembered pack sizes:** no new table: write `StockItem.pack_size_base_qty` at confirm when the
  owner gave a size (weight/volume only). Needs the C-gap decision for count packs (Q4).
- **Imported count link:** add to `StockCount`: `source` manual|imported_photo|imported_excel,
  `import` reverse OneToOne (`count_import`), `partly_saved` boolean (some lines skipped), and a nullable
  `count_date_override` is NOT needed if `business_date` becomes settable by the import path only. The
  photo is reached through `count.count_import.image` (private stream, owner/manager, 404
  `NO_PHOTO`/`PHOTO_REMOVED`, same as invoices). `CountLine` unchanged (absent sheet items =
  `skipped`).
- **New items in the same transaction:** confirm runs ONE `transaction.atomic()`: lock the import
  (`select_for_update`), re-validate every line decision, create new `StockItem` rows (reusing the bulk
  serializer rules; sets `low_stock_category` directly because the confirm is Owner-only), save any
  `pack_size_base_qty`, create the `StockCount` + all `CountLine`s (including `skipped` for every
  other active item, since the existing endpoint rule demands a line for each), write aliases, attach
  the photo, mark the import confirmed, one `log_action("count.import_confirm")` with the new item ids.
  The count creation logic in `CountListCreateView.post` must first be extracted into a
  `counts/service.py::create_count(...)` shared by both (like `sales/service.py` for invoices).
  An item created by the import is never silent: the owner chose "Add" per line or "Add all N".

### 2. Duplicate detection and existing-count warning

- **Same photo:** `file_sha256` equals an earlier READY/CONFIRMED count import of the same business ->
  warn `SAME_PHOTO` (data: count id, date). Hard block only if the earlier one was confirmed into a
  live count and the new count date is the same date; otherwise `add_anyway`.
- **Same sheet signature (photo re-taken, Excel re-uploaded):** same normalised rows and quantities as
  an earlier confirmed import -> `SAME_SHEET`, `add_anyway` required. Computed on the matched lines so
  it survives a different photo of the same page.
- **Existing count for the date:** for the chosen date and type, `GET` check at the date step and again
  at confirm: `COUNT_EXISTS_FOR_DATE` with the existing count's id/source. Given the unique constraint,
  the default is **replace is not allowed; block** until Q1 is decided (the design's "add another"
  needs the constraint relaxed or a new type).

### 3. Build order (45-minute steps)

1. **SC-1 backend: count service + date.** Extract `create_count` to `counts/service.py`, add an optional
   `business_date` (past/today only) + `source` to the model, migration, smoke. No UI. *(Decides Q1/Q2.)*
2. **SC-2 backend: Excel/CSV read.** `openpyxl` pin, `counts/sheet_parse.py` (limits, encodings, sheets,
   preview + column mapping), template download, `StockCountImport` model + create/detail/abandon
   endpoints, smoke with fixtures.
3. **SC-3 backend: photo read.** `count_schema.py`, prompt, `provider.extract_count_sheet`, fake
   fixtures (fractions, crossed-out, Hindi), job + worker, `COUNT_IMPORT_DAILY_CAP`, `COUNT_READ`
   usage, `StoredImage` kind + purge hookup.
4. **SC-4 backend: matching and checks.** `StockItemAlias`, stock-item `match_lines` variant (tiers,
   never_merge, one AI call), new-item suggestions (unit, `group`, `low_stock_category` via the made-public
   guesser), `import_checks` (date, unit mismatch, needs pack size, listed twice, quantity sanity,
   low confidence), duplicate detection.
5. **SC-5 backend: confirm.** `POST .../confirm/` (idempotency key, per-line decision
   match|new|skip, pack sizes, aliases, one transaction, audit), `GET` count history/detail fields,
   private photo endpoint, smoke for each rule.
6. **SC-6 screens A:** choice, photo start/preview/reading/failed/limit, Excel start + mapping, store/
   resume, entry points (onboarding link, Counts button), strings, flow script (`--only` one scenario).
7. **SC-7 screens B:** date step, review (cards, filters, edit line, pick item, add-new, add-all),
   confirm/saving/success/onboarding finish, counts history + detail (photo viewer, removed, Excel), a flow
   scenario, responsive screen.

### 4. Questions for AP (recommended default first)

1. **Existing count for the same date and type?** The database allows one per date+type, and the design
   says "importing adds a new count". Default: **block with "A count for 28 Nov already exists"**, and
   offer a different date or type; keep the one-per-date rule (gap maths assumes it).
2. **Who may import?** Manager has `counts.review` but not `counts.create`, and adding new stock items is
   Owner-only. Default: **import needs Owner for new items; Manager and Head chef can import but only
   into existing items** (lines for new items show "Ask the owner to add this"), which means a new
   permission `counts.import` granted to Owner/Manager rather than reusing `counts.create`.
3. **Count type for an import?** Only opening/closing exist. Default: **chooser Opening/Closing**, with
   "Starting stock" = opening for the first-ever count; no new "spot" type this round.
4. **Packs for count-family items and trays (eggs, packing boxes)?** Default: **extend the pack size to
   count items** (`pack_size_base_qty` = pieces per tray/packet), add tray/packet/tin as entry units with
   a unit-parity update; otherwise force the owner to type pieces.
5. **How is an item "counted 0" entered?** Default: **a line with `0` on the sheet is a real zero;
   a missing or blank line is "not counted"**; the review shows "Counted 0" distinctly, and the app never
   turns missing into zero.

Also for the build (no answer needed now): add `openpyxl` to `requirements.txt` pinned; make
`_guess_low_stock_category` public; extend the `purge_invoice_images` job instead of adding a second one.
