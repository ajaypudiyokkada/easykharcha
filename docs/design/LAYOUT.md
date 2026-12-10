# Layout guidelines

Breakpoints: phone <600px, tablet 600–899px, desktop ≥900px. Phone first, but never a phone-width column on desktop.

## Desktop

1. **Use the width.** Max-width container about 1100–1200px (`WORK_MAX_WIDTH`, 1180). No single narrow centred column.
2. **Fit the window.** On 1366×768 a typical record (a bill of up to about 8 items, a form, a list's first page) fits with no page scroll. If something must scroll, only one panel scrolls, never the whole page. (`<Screen fit>` turns page scroll off on desktop; the screen's panels own their scrolling.)
3. **Detail and work screens: two panels.** Main (wider): the content being read or worked on. Side (about 340–380px, sticky): summary, status, totals, actions.
4. **Lists.** Filters in one row; the list fills the height and scrolls inside its panel; a row may open its details in a side panel.
5. **Forms.** Short fields two per row, long fields full width; Save always visible.
6. **Actions.** Primary and secondary actions are never below the fold.
7. **Card grids** (tiles, tables, Floor, Kitchen): auto-fill columns by width.

## Phone

1. One column, compact spacing.
2. The primary action sits in a sticky bottom bar (`<Screen bottomBar>`); the others are small or under "More".
3. Chip rows scroll sideways in one line; never stretched or wrapped into tall blocks.
4. No fixed heights on content; no nested scroll except bottom sheets.

## All sizes

1. Say each thing once (no repeated status, totals or labels).
2. Status is one chip in the header.
3. Label and value on one line where it fits.
4. Summary rows only when they add information (e.g. Paid / Balance due only when part-paid).
5. Targets ≥44px, contrast 4.5:1, colour is never the only signal.
6. Text comes from `src/strings.ts`, EK terms only.

## Checks

In code, check 390px, 768px and 1366×768: no page scroll for the typical desktop case, no fixed-height overflow, actions visible.

## Reference example

Invoice detail (`mobile/app/invoices/[id].tsx`): desktop = items left (own scroll), side panel right with info, payments and tip, and its actions pinned at the bottom of the side panel; phone = one column, primary action in the sticky bar, the rest under More. Built from `InvoiceInfo`, `InvoicePayments`, `InvoiceItems` and `InvoiceStatusChip` in `src/invoices/InvoiceBody.tsx`.
