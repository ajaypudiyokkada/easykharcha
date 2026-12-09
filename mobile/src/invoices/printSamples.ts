import {
  buildBillDocument,
  buildReceiptLines,
  type BillBusiness,
  type BillInvoice,
} from './billText';
import {
  printBillDocument,
  printReceipt,
  printSlip,
  ROLL_COLUMNS,
  type BillSize,
  type SlipData,
  type SlipSize,
} from './print';

/** Made-up content for the "Print a test page" button and the live previews: never a real order. */
export function sampleBusiness(name: string): BillBusiness {
  return {
    name: name || 'Your Business',
    address: '12 Market Road, Your City',
    phone: '',
    gstin: '',
  };
}

export const SAMPLE_INVOICE: BillInvoice = {
  number: 'INV-000123',
  sale_date: '2026-01-15',
  subtotal: '270.00',
  tax_rate: '5.00',
  tax_amount: '13.50',
  total: '283.50',
  payment_status: 'paid',
  payment_mode: 'cash',
  payments: [{ mode: 'cash', amount: '283.50', cash_received: '500.00', change_given: '216.50' }],
  order_line: 'Order: Table 4 · Token T-042',
  lines: [
    { name: 'Chicken Biryani', quantity: '1', rate: '180.00', amount: '180.00' },
    { name: 'Masala Tea', quantity: '2', rate: '30.00', amount: '60.00' },
    { name: 'Water Bottle', quantity: '1', rate: '30.00', amount: '30.00' },
  ],
};

export function sampleSlip(businessName: string): SlipData {
  return {
    business: businessName || 'Your Business',
    token: 'T-042',
    label: 'Table 4',
    time: '1:15 pm',
    typeText: 'DINE-IN',
    addonText: null,
    items: [
      { quantity: '1', name: 'Chicken Biryani', note: 'Less spicy' },
      { quantity: '2', name: 'Masala Tea', note: '' },
    ],
  };
}

export function sampleReceiptLines(businessName: string, size: '58' | '80'): string[] {
  return buildReceiptLines(sampleBusiness(businessName), SAMPLE_INVOICE, ROLL_COLUMNS[size]);
}

export function sampleBillDocument(businessName: string) {
  return buildBillDocument(sampleBusiness(businessName), SAMPLE_INVOICE);
}

/** Prints a sample Kitchen slip, then a sample Bill, each at its own chosen size. Web only. */
export function printTestPages(businessName: string, slip: SlipSize, bill: BillSize): boolean {
  if (!printSlip(sampleSlip(businessName), slip)) return false;
  if (bill === 'a4' || bill === 'a5') {
    return printBillDocument(sampleBillDocument(businessName), bill);
  }
  return printReceipt(sampleReceiptLines(businessName, bill), bill);
}
