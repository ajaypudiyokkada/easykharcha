import type { TableState } from '../api/floorDashboard';
import { colours } from '../theme/tokens';
import type { IconName } from '../ui';

/** How each table state looks: an icon and a colour. The label always comes with it (colour is
 * never the only signal). */
export const STATE_STYLE: Record<TableState, { icon: IconName; colour: string }> = {
  free: { icon: 'plus', colour: colours.muted },
  ordering: { icon: 'info', colour: colours.muted },
  preparing: { icon: 'clock', colour: colours.warning },
  ready: { icon: 'success', colour: colours.success },
  served: { icon: 'floor', colour: colours.primary },
  bill_printed: { icon: 'invoice', colour: colours.text },
};

/** Minutes an order has been open, from the server's seconds plus time passed since we loaded. */
export function minutesOpen(openSeconds: number, receivedAt: number | null, now: number): number {
  const extra = receivedAt === null ? 0 : Math.max(0, (now - receivedAt) / 1000);
  return Math.floor((openSeconds + extra) / 60);
}
