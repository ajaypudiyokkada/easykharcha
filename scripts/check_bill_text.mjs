#!/usr/bin/env node
/**
 * Step S3d: pins the exact output of mobile/src/invoices/billText.ts (the WhatsApp text and the
 * 32-column receipt) against the prototype's example, and checks the "only when set / only when tax
 * was charged" rules. Run with:  node scripts/check_bill_text.mjs
 * Loads the real billText.ts and money.ts (transpiled in memory), like check_units_parity.mjs.
 */

import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.resolve(__dirname, "..", "mobile", "src", "invoices");
const require = createRequire(path.join(SRC, "..", "..", "package.json"));
const ts = require("typescript");

const cache = new Map();
function load(name) {
  if (cache.has(name)) return cache.get(name).exports;
  const file = path.join(SRC, `${name}.ts`);
  const { outputText } = ts.transpileModule(readFileSync(file, "utf-8"), {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2019,
    },
  });
  const module = { exports: {} };
  cache.set(name, module);
  const localRequire = (id) =>
    id.startsWith("./") ? load(id.slice(2)) : id.startsWith("../") ? load(id) : require(id);
  vm.runInThisContext(
    `(function (exports, require, module) { ${outputText}\n})`,
  )(module.exports, localRequire, module);
  return module.exports;
}

const { buildBillText, buildReceiptLines } = load("billText");

const full = {
  name: "MY BUSINESS",
  address: "12 MG Road, Bengaluru 560001",
  phone: "080 4123 4567",
  gstin: "29ABCDE1234F1Z5",
};
const invoice = {
  number: "EK_12_INV-000041",
  sale_date: "2026-11-20",
  subtotal: "680.00",
  tax_rate: "5.00",
  tax_amount: "34.00",
  total: "714.00",
  payment_status: "paid",
  payment_mode: "upi",
  lines: [
    {
      name: "Chicken Fried Rice",
      quantity: "1.000",
      rate: "220.00",
      amount: "220.00",
    },
    {
      name: "Chilli Prawn",
      quantity: "1.000",
      rate: "400.00",
      amount: "400.00",
    },
    { name: "Water Bottle", quantity: "3.000", rate: "20.00", amount: "60.00" },
  ],
};

const failures = [];
function expect(label, got, want) {
  if (got !== want)
    failures.push(`${label}:\n--- got ---\n${got}\n--- want ---\n${want}`);
}

expect(
  "WhatsApp text with tax (the prototype example)",
  buildBillText(full, invoice),
  [
    "MY BUSINESS",
    "12 MG Road, Bengaluru 560001",
    "080 4123 4567",
    "GSTIN: 29ABCDE1234F1Z5",
    "Invoice: EK_12_INV-000041",
    "Date: 20 Nov 2026",
    "Chicken Fried Rice",
    "1 × ₹220 = ₹220",
    "Chilli Prawn",
    "1 × ₹400 = ₹400",
    "Water Bottle",
    "3 × ₹20 = ₹60",
    "Subtotal: ₹680",
    "Tax 5%: ₹34",
    "Total: ₹714",
    "Payment: Paid by UPI",
    "Thank you.",
  ].join("\n"),
);

const noTax = {
  ...invoice,
  subtotal: "680.00",
  tax_rate: "0.00",
  tax_amount: "0.00",
  total: "680.00",
  payment_status: "unpaid",
  payment_mode: "",
};
const bare = { name: "Shop", address: "", phone: " ", gstin: "" };
expect(
  "no tax rows and no empty header lines when nothing is set / no tax was charged",
  buildBillText(bare, noTax),
  [
    "Shop",
    "Invoice: EK_12_INV-000041",
    "Date: 20 Nov 2026",
    "Chicken Fried Rice",
    "1 × ₹220 = ₹220",
    "Chilli Prawn",
    "1 × ₹400 = ₹400",
    "Water Bottle",
    "3 × ₹20 = ₹60",
    "Total: ₹680",
    "Payment: Unpaid",
    "Thank you.",
  ].join("\n"),
);

const paiseInvoice = {
  ...noTax,
  total: "12.50",
  lines: [{ name: "Tea", quantity: "2.500", rate: "5.00", amount: "12.50" }],
};
expect(
  "paise and fractional quantity",
  buildBillText(bare, paiseInvoice).split("\n")[4],
  "2.5 × ₹5 = ₹12.50",
);

for (const [label, inv] of [
  ["with tax", invoice],
  ["no tax", noTax],
]) {
  const rows = buildReceiptLines(full, inv);
  const tooWide = rows.filter((r) => r.length > 32);
  if (tooWide.length)
    failures.push(
      `receipt (${label}) has rows wider than 32: ${JSON.stringify(tooWide)}`,
    );
  if (
    !rows.some(
      (r) =>
        r.startsWith("TOTAL") &&
        r.endsWith(label === "no tax" ? "₹680" : "₹714"),
    )
  ) {
    failures.push(`receipt (${label}) is missing its TOTAL row`);
  }
  if (rows.some((r) => r.startsWith("Subtotal")) !== (label === "with tax")) {
    failures.push(
      `receipt (${label}): Subtotal row should show only when tax was charged`,
    );
  }
}

for (const [mode, word] of [
  ["cash", "cash"],
  ["card", "card"],
  ["bank_transfer", "bank transfer"],
]) {
  const text = buildBillText(bare, { ...invoice, payment_mode: mode });
  if (!text.includes(`Payment: Paid by ${word}\nThank you.`)) {
    failures.push(`payment line for ${mode} should read "Paid by ${word}" just before "Thank you."`);
  }
}
if (!buildReceiptLines(full, invoice).some((r) => r === "Payment: Paid by UPI")) {
  failures.push("the receipt should carry the payment line");
}

if (/tax invoice/i.test(buildBillText(full, invoice)))
  failures.push('the bill must never say "tax invoice"');

// Step 91: a GST document reads seller, title, number/date, items, taxable, CGST, SGST, total, SAC.
const gstInvoice = {
  ...invoice,
  document_type: "tax_invoice",
  gst_number: "INV/26-27/000001",
  seller_name: "Gst Biz Pvt Ltd",
  seller_gstin: "29ABCDE1234F1ZW",
  seller_address: "1 Main Road",
  subtotal: "1000.00",
  tax_amount: "50.00",
  total: "1050.00",
  tax_summary: [{ rate: "5.00", taxable: "1000.00", cgst: "25.00", sgst: "25.00" }],
  lines: invoice.lines.map((l) => ({ ...l, sac_code: "996331" })),
};
const gstText = buildBillText(full, gstInvoice);
const order = ["Gst Biz Pvt Ltd", "GSTIN:", "1 Main Road", "TAX INVOICE", "INV/26-27/000001", "Taxable value", "CGST 2.5%", "SGST 2.5%", "Total:", "SAC 996331"];
let at = -1;
for (const part of order) {
  const next = gstText.indexOf(part, at + 1);
  if (next < 0 || next < at) failures.push(`GST text is missing or misordered: ${part}`);
  else at = next;
}
const bos = buildBillText(full, { ...gstInvoice, document_type: "bill_of_supply", tax_summary: [], legal_note: "" });
if (!bos.includes("BILL OF SUPPLY") || !bos.includes("Composition taxable person"))
  failures.push("a bill of supply needs its title and the composition wording");

// Step P1/P2: payment lines on the bill. Never "split", never the tip; received/change on the print only.
const splitLines = [
  { mode: "cash", amount: "300.00", cash_received: "500.00", change_given: "200.00" },
  { mode: "upi", amount: "335.00", cash_received: null, change_given: "0.00" },
];
const splitInvoice = { ...invoice, payment_status: "paid", payment_mode: "split", payments: splitLines, tip_amount: "40.00" };
const splitText = buildBillText(bare, splitInvoice);
if (!splitText.includes("Paid: Cash ₹300, UPI ₹335\nThank you."))
  failures.push("split bill should read 'Paid: Cash ₹300, UPI ₹335'");
if (/split/i.test(splitText) || /tip/i.test(splitText) || splitText.includes("received"))
  failures.push("the WhatsApp text must not say split, tip or received");
const splitReceipt = buildReceiptLines(bare, splitInvoice, 80).join("\n");
if (!splitReceipt.includes("Cash ₹300 (received ₹500, change ₹200)"))
  failures.push("the printed bill should show received and change on the cash line");
if (/split/i.test(splitReceipt) || /tip/i.test(splitReceipt))
  failures.push("the printed bill must not say split or tip");
const partInvoice = {
  ...invoice,
  payment_status: "part_paid",
  payment_mode: "cash",
  paid_total: "300.00",
  balance_due: "335.00",
  payments: [splitLines[0]],
};
if (!buildBillText(bare, partInvoice).includes("Paid: Cash ₹300\nBalance due ₹335\nThank you."))
  failures.push("a part-paid bill should end 'Paid: Cash ₹300 / Balance due ₹335'");
const oneLine = buildBillText(bare, {
  ...invoice,
  payments: [{ mode: "upi", amount: "283.50", cash_received: null, change_given: "0.00" }],
});
if (!oneLine.includes("Payment: Paid by UPI\nThank you.")) failures.push("a single payment line keeps 'Paid by UPI'");

if (failures.length) {
  console.error("check_bill_text FAILED:\n" + failures.join("\n\n"));
  process.exit(1);
}
console.log(
  "check_bill_text: WhatsApp text and receipt layout match the prototype (payment line included).",
);
