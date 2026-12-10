import { NAV_SIDE_BREAKPOINT, NAV_SIDE_WIDTH } from '../ui/constants';

/** Step L2: New order decides its columns from the width its content really has, not the window's:
 * from NAV_SIDE_BREAKPOINT up the app shell takes NAV_SIDE_WIDTH for the side menu. Pure, so a check
 * script can pin the breakpoints (scripts/check_order_layout.mjs).
 *   three : categories | tiles | order panel   (content width 1000 and up)
 *   two   : tiles with category chips above | order panel   (700 to 999)
 *   phone : one column, chips, 2-column tiles, sticky bottom bar   (below 700) */
export type OrderLayout = 'three' | 'two' | 'phone';

export const ORDER_THREE_MIN = 1000;
export const ORDER_TWO_MIN = 700;
export const ORDER_PANEL_THREE = 380;
export const ORDER_PANEL_TWO = 320;
/** The search box never gets less than this once the order panel sits beside the items. */
export const ORDER_SEARCH_MIN = 240;

/** True when the app shell shows its side menu at this window width. */
export const shellHasSideMenu = (windowWidth: number): boolean =>
  windowWidth >= NAV_SIDE_BREAKPOINT;

/** The width left for the screen's own content. */
export const contentWidthFor = (windowWidth: number): number =>
  shellHasSideMenu(windowWidth) ? windowWidth - NAV_SIDE_WIDTH : windowWidth;

export function orderLayoutFor(contentWidth: number): OrderLayout {
  if (contentWidth >= ORDER_THREE_MIN) return 'three';
  if (contentWidth >= ORDER_TWO_MIN) return 'two';
  return 'phone';
}

/** Step L2: work screens (invoice detail, Create invoice, Recent invoices) show two panels, or a
 * list that fills the height, only when the content is at least this wide; otherwise one column. */
export const WORK_TWO_PANEL_MIN = 760;
