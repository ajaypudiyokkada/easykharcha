#!/usr/bin/env node
/**
 * Pins the payment-lines rules of mobile/src/invoices/splitPayment.ts: quick cash buttons, change,
 * adding a line for the amount still to pay, equal split with the rounding on the last line, and how
 * extra paid becomes a tip or cash to give back. Run with:  node scripts/check_payment_lines.mjs
 */

import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const mobile = path.join(__dirname, "..", "mobile");
const require = createRequire(path.join(mobile, "package.json"));
const ts = require("typescript");

const cache = new Map();
function load(rel) {
  if (cache.has(rel)) return cache.get(rel).exports;
  const { outputText } = ts.transpileModule(readFileSync(path.join(mobile, "src", rel), "utf-8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2019 },
  });
  const module = { exports: {} };
  cache.set(rel, module);
  const local = (name) => (name === "./money" ? load("invoices/money.ts") : require(name));
  vm.runInThisContext(`(function (exports, require, module) { ${outputText}\n})`)(module.exports, local, module);
  return module.exports;
}

const p = load("invoices/splitPayment.ts");

let failed = 0;
function expect(label, actual, wanted) {
  const a = JSON.stringify(actual);
  const w = JSON.stringify(wanted);
  if (a !== w) {
    failed += 1;
    console.error(`FAIL ${label}\n  got    ${a}\n  wanted ${w}`);
  }
}

const TOTAL = 63500; // Rs 635
const line = (mode, amount, extra = {}) => ({ ...p.emptyLine(mode, amount), ...extra });

// quick cash buttons round UP to the next note
expect("exact", p.quickReceived(30000, "exact"), 30000);
expect("100 rounds up", p.quickReceived(30500, 100), 40000);
expect("200 rounds up", p.quickReceived(30000, 200), 40000);
expect("200 exact multiple stays", p.quickReceived(40000, 200), 40000);
expect("200 rounds up 2", p.quickReceived(30100, 200), 40000);
expect("500 rounds up", p.quickReceived(63500, 500), 100000);
expect("small amount still a full note", p.quickReceived(4000, 500), 50000);

// change
expect("change 500 on 300", p.changePaise(line("cash", "300", { received: "500" })), 20000);
expect("no change when blank", p.changePaise(line("cash", "300")), 0);
expect("never negative", p.changePaise(line("cash", "300", { received: "200" })), 0);
expect("a digital line can have change too", p.changePaise(line("upi", "300", { received: "500" })), 20000);

// start, add another for what is still to pay, remove goes back to the whole bill
let s = p.startSplit(TOTAL);
expect("starts as one line for the bill", [s.lines.length, s.lines[0].amount, s.lines[0].mode], [1, "635", ""]);
s = { ...s, lines: [{ ...s.lines[0], mode: "cash", amount: "300" }] };
expect("still to pay", p.stillPaise(TOTAL, s), 33500);
s = p.addLine(TOTAL, s);
expect("added line is UPI for the rest", [s.lines[1].mode, s.lines[1].amount], ["upi", "335"]);
expect("now fully paid", p.isFullyPaid(TOTAL, s), true);
const back = p.removeLine(TOTAL, s, s.lines[1].key);
expect("removing leaves one line paying the whole bill", [back.lines.length, back.lines[0].amount], [1, "635"]);

// equal split: rounding on the last
const eq = p.splitEqually(10000, 3);
expect("equal split of 100 by 3", eq.lines.map((l) => l.amount), ["33.33", "33.33", "33.34"]);
expect("named Person 1..N", eq.lines.map((l) => l.payer), ["Person 1", "Person 2", "Person 3"]);
expect("equal split adds up", p.isFullyPaid(10000, eq), true);
expect("split is clamped to 2..10", [p.splitEqually(1000, 1).lines.length, p.splitEqually(1000, 99).lines.length], [2, 10]);

// extra paid: tip, or cash back
const over = {
  lines: [line("upi", "500"), line("cash", "200", { received: "200" })],
  tip: null,
};
expect("extra", p.extraPaise(TOTAL, over), 6500);
const asTip = p.extraAsTip(TOTAL, over);
expect("tip trims the last line", asTip.lines.map((l) => l.amount), ["500", "135"]);
expect("tip is the extra, in the last line's mode", asTip.tip, { amount: "65", mode: "cash" });
expect("tip leaves the bill fully paid", p.isFullyPaid(TOTAL, asTip), true);
const asChange = p.extraAsChange(TOTAL, over);
expect("change trims the cash line", asChange.lines.map((l) => l.amount), ["500", "135"]);
expect("change keeps the cash received", asChange.lines[1].received, "200");
expect("so change to return is the extra", p.changePaise(asChange.lines[1]), 6500);
expect("change is not a tip", asChange.tip, null);
const shortCash = { lines: [line("cash", "635", { received: "500" })], tip: null };
expect("received less than the amount is flagged", p.receivedShort(shortCash.lines[0]), true);
expect("only what was received counts as paid", p.paidPaise(shortCash), 50000);
expect("so the bill is not fully paid", p.isFullyPaid(TOTAL, shortCash), false);
expect("received equal to the amount is fine", p.receivedShort(line("cash", "635", { received: "635" })), false);
// Step F-a: UPI 400 on a 360 bill, the amount stays locked at the bill total.
const upi400 = { lines: [line("upi", "360", { received: "400" })], tip: null };
expect("UPI 400 on a 360 bill: still fully paid", p.isFullyPaid(36000, upi400), true);
expect("UPI 400 on a 360 bill: change 40", p.changePaise(upi400.lines[0]), 4000);
expect("Return as cash: the body carries amount 360 and received 400", p.paymentBody(upi400).lines[0], { mode: "upi", amount: "360", cash_received: "400" });
const upiTip = p.lineExtraAsTip(upi400, upi400.lines[0].key);
expect("Tip: the extra 40 becomes the tip", upiTip.tip, { amount: "40", mode: "upi" });
expect("Tip: the line goes back to what it pays", [upiTip.lines[0].amount, p.changePaise(upiTip.lines[0])], ["360", 0]);
expect("Tip on a line with no extra changes nothing", p.lineExtraAsTip({ lines: [line("upi", "360")], tip: null }, "x") !== null, true);
const noCash = { lines: [line("upi", "700")], tip: null };
const digital = p.extraAsChange(TOTAL, noCash);
expect("digital overpay: amount trimmed to the bill", digital.lines[0].amount, "635");
expect("digital overpay: received is what was paid", digital.lines[0].received, "700");
expect("digital overpay: change is the extra", p.changePaise(digital.lines[0]), 6500);
expect("digital overpay: body", p.paymentBody(digital).lines[0], { mode: "upi", amount: "635", cash_received: "700" });
expect("no line big enough to take the extra", p.extraAsChange(10000, { lines: [line("upi", "50"), line("upi", "60")], tip: null }) !== null, true);
expect("card tip is recorded as UPI", p.extraAsTip(TOTAL, { lines: [line("card", "700")], tip: null }).tip.mode, "upi");

// body for the server
const body = p.paymentBody({
  lines: [line("cash", "300", { received: "500", payer: " Asha " }), line("upi", "335", { proofId: 7 })],
  tip: { amount: "40", mode: "upi" },
});
expect("body", body, {
  lines: [
    { mode: "cash", amount: "300", cash_received: "500", payer_name: "Asha" },
    { mode: "upi", amount: "335", proof_id: 7 },
  ],
  tip: { amount: "40", mode: "upi" },
});
expect("no tip when zero", p.paymentBody({ lines: [line("cash", "635")], tip: { amount: "0", mode: "cash" } }).tip, undefined);

// validation
const words = {
  modeRequired: "mode", amountRequired: "amount", receivedLess: "received", proofRequired: "proof",
  payerTooLong: "payer", stillToPay: (x) => `still ${x}`, extraPaid: (x) => `extra ${x}`,
};
const bad = { lines: [line("", "300"), line("cash", "300", { received: "100" }), line("upi", "35")], tip: null };
const errs = p.validateSplit(TOTAL, bad, true, words);
expect("line errors", Object.values(errs.lines).map((r) => Object.keys(r)), [["mode"], ["received"], ["proof"]]);
expect("a short received counts only what was received", errs.total, "still 20000");
expect("fine", p.hasSplitErrors(p.validateSplit(TOTAL, { lines: [line("cash", "635", { received: "700" })], tip: null }, true, words)), false);

// Step P2: a bill that may be saved part paid does not need to be fully paid, but never more
const partial = { lines: [line("cash", "300")], tip: null };
expect("part paid is an error when a balance is not allowed", p.validateSplit(TOTAL, partial, false, words).total, "still 33500");
expect("part paid is fine when a balance is allowed", p.hasSplitErrors(p.validateSplit(TOTAL, partial, false, words, true)), false);
expect("more than the total is still an error", p.validateSplit(TOTAL, { lines: [line("cash", "700")], tip: null }, false, words, true).total, "extra 6500");

if (failed) process.exit(1);
console.log("payment lines: OK");
