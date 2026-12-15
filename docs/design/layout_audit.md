# Layout audit against LAYOUT.md (Step L1)

Read-only, from the code (each screen's page wrapper, widths, sticky bar and breakpoint use). Nothing was opened in a browser, so row-level overflow inside a screen is not measured. Ordered by how often the screen is used. "Pattern" is the LAYOUT.md rule it breaks.

| Screen | Result | Reason |
| --- | --- | --- |
| New order (`orders/new`) | fix needed | Already desktop-aware (1280 wide, sticky bar) but the page still scrolls as a whole; tiles and the order panel should each scroll on their own (desktop 2, 6) |
| Take payment (payment card in New order / Create invoice) | fixed (L2, L2b) | New order's Take payment screen sits in the side-menu shell; from content 760: order and customer left, totals, payment lines and the main button pinned right, no page scroll; payment card `twoPerRow` in side panels; phone unchanged |
| Create invoice (`invoices/new`) | fixed (L2) | Desktop (content 760+): customer and items left, totals, payment and Review / Cancel pinned right, no page scroll; phone is unchanged (its sticky Save is still open) |
| Invoice detail (`invoices/[id]`) | pass (fixed in L1) | Two panels on desktop, sticky actions on phone, status chip once |
| Recent invoices (`invoices/index`) | fixed (L2) | Desktop: filters in one row, the list fills the height and scrolls in its panel, rows in a multi-column grid; phone is unchanged. Opening a row in a side panel is not done |
| Sales (`sales`) | fix needed | 720px column, whole page scrolls (desktop 1, 2, 3). Card layout inside not checked |
| Floor (`floor`) | fixed (Floor step) | Work width, area tabs, tables in their grid cells (2-3 per row on a phone, a list when wider) |
| Kitchen (`kitchen`) | pass | 1600px board, column grid; check that only the board scrolls |
| Stock count (`count`) | fix needed | 720px single column of long item rows; Save not pinned (desktop 1, 2, 5, 6) |
| Home (`home`) | fixed (L2) | Owner / Manager Today (UX 1): four blocks Sales / Stock / Wastage / Reports in a 2x2 grid from content 760, alerts strip below; one column on a phone. Staff Home not changed |
| Record a sale (`record-sale`) | fix needed | 480px column, form fields stacked one per row (desktop 1, 5) |
| Import a bill (`import-invoice`) | fix needed | 480px column for a review that wants two panels: photo / lines (desktop 1, 3) |
| Import a stock count (`import-count`) | fix needed | 480px column; same as above (desktop 1, 3) |
| Reports (`reports`) | fix needed | 720px column; charts and tables stacked (desktop 1, 7) |
| Stock list and item (`stock/*`) | fix needed | UX 1 added chips, on-hand and Purchases here; still a 720px column, list does not scroll inside a panel (desktop 4) |
| Purchases (`buy/*`) | fix needed | 720px column; same list pattern (desktop 1, 4) |
| Wastage (`wastage`) | fix needed | 720px form, fields one per row (desktop 5) |
| Count history (`counts/*`) | fix needed | 720px; list and detail should be list plus side panel (desktop 3, 4) |
| Alerts (`alerts/*`) | fix needed (low) | 720px list; fine to leave until lists get the shared list panel |
| Team (`team/*`) | fix needed (low) | 720px list and detail |
| Settings pages (`settings/*`, `invoices/settings`) | pass (low) | Form pages at 720px read well; short fields could pair up later |
| Menu scan (`menu-scan/*`) | fix needed (low) | 480px steps; the review step wants two panels |
| Setup wizard (`setup/*`) | pass | 640px steps with an aside from 1024px and a sticky action bar |
| Login and sign up | pass | 440px card with a sticky action bar |

## Top 5 fixes (by use and by effort)

1. **Take payment card**: two short fields per row on desktop and tablet, buttons side by side on one line, so the card fits without a tall stack (`PaymentLines.tsx`).
2. **New order**: on desktop let the tiles and the order panel scroll separately and the page stay still (`<Screen fit>` plus two panels, as on invoice detail).
3. **Create invoice**: widen to the work width, items left and customer / payment / Save in the side panel, sticky Save on phone.
4. **Recent invoices and Sales**: use the full width, filters in one row, the list scrolling inside its panel, a row opening its detail in the side panel.
5. **Floor**: lift the 900px cap and auto-fill the table cards by width.

Shared tool for all of these: `<Screen fit maxWidth={WORK_MAX_WIDTH}>` (desktop, no page scroll) plus the two-panel pattern in `invoices/[id].tsx`.
