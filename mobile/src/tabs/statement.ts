import type { TabDetail } from '../api/tabs';
import { formatBusinessDay, formatDate, formatRupees } from '../format';

const MODE: Record<string, string> = {
  cash: 'Cash',
  upi: 'UPI',
  card: 'Card',
  bank_transfer: 'Bank transfer',
};

/** One consolidated statement of a tab: every bill, every payment and the balance, as plain text
 * (WhatsApp share, and the same lines go to the receipt printer). */
export function buildStatementLines(businessName: string, tab: TabDetail): string[] {
  const guest = tab.guest;
  const lines = [
    businessName,
    `Statement ${tab.number}`,
    `${guest.name}${guest.room_ref ? ` (${guest.room_ref})` : ''}`,
    '',
    'Bills',
    ...tab.invoices.map(
      (inv) => `${formatBusinessDay(inv.sale_date)}  ${inv.number}  ${formatRupees(inv.total)}`,
    ),
    '',
    `Billed: ${formatRupees(tab.billed)}`,
  ];
  if (tab.payments.length > 0) {
    lines.push('', 'Payments');
    for (const p of tab.payments) {
      lines.push(
        `${formatDate(p.created_at, 'Asia/Kolkata')}  ${MODE[p.mode] ?? p.mode}  ${formatRupees(p.amount)}${
          p.reference ? `  ref ${p.reference}` : ''
        }`,
      );
    }
  }
  lines.push(`Paid: ${formatRupees(tab.paid)}`, `Balance: ${formatRupees(tab.balance)}`);
  return lines;
}

export function buildReceiptLines(
  businessName: string,
  tab: TabDetail,
  amount: string,
  mode: string,
): string[] {
  return [
    businessName,
    `Receipt for ${tab.number}`,
    `${tab.guest.name}${tab.guest.room_ref ? ` (${tab.guest.room_ref})` : ''}`,
    '',
    `Received ${formatRupees(amount)} by ${MODE[mode] ?? mode}`,
    `Balance on tab: ${formatRupees(tab.balance)}`,
  ];
}
