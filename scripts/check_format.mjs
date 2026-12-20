#!/usr/bin/env node
/**
 * Step Q5: pins mobile/src/format.ts's formatRupees (Indian grouping, no decimals for whole amounts)
 * and formatSoldQty (whole numbers without decimals, at most 2 places, never "3.000").
 * Run with:  node scripts/check_format.mjs
 * Loads the real format.ts and units.ts (transpiled in memory), like check_bill_text.mjs.
 */

import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.resolve(__dirname, "..", "mobile", "src");
const require = createRequire(path.join(SRC, "..", "package.json"));
const ts = require("typescript");

const cache = new Map();
function load(name) {
  if (cache.has(name)) return cache.get(name).exports;
  const file = path.join(SRC, `${name}.ts`);
  const { outputText } = ts.transpileModule(readFileSync(file, "utf-8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2019 },
  });
  const module = { exports: {} };
  cache.set(name, module);
  const localRequire = (id) => (id.startsWith("./") ? load(id.slice(2)) : require(id));
  vm.runInThisContext(`(function (exports, require, module) { ${outputText}\n})`)(
    module.exports,
    localRequire,
    module,
  );
  return module.exports;
}

const { formatRupees, formatSoldQty, formatQtyPlural, formatBusinessDay } = load("format");
const { plural } = load("plural");

const failures = [];
function expect(label, got, want) {
  if (got !== want) failures.push(`${label}: got ${JSON.stringify(got)}, wanted ${JSON.stringify(want)}`);
}

// Money: ₹, Indian grouping, no decimals when whole, two when not.
expect("lakh grouping", formatRupees("123450"), "₹1,23,450");
expect("lakh grouping from a number", formatRupees(123450), "₹1,23,450");
expect("crore grouping", formatRupees("12345678"), "₹1,23,45,678");
expect("whole amount, API string", formatRupees("1280.00"), "₹1,280");
expect("paise shown", formatRupees("12.5"), "₹12.50");
expect("paise shown, API string", formatRupees("1280.50"), "₹1,280.50");
expect("zero", formatRupees("0.00"), "₹0");
expect("not a number", formatRupees("abc"), "₹0");

// Sold quantities: never "3.000".
expect("whole number", formatSoldQty(3), "3");
expect("API string with three decimals", formatSoldQty("3.000"), "3");
expect("one decimal", formatSoldQty(2.5), "2.5");
expect("two decimals at most", formatSoldQty(0.333), "0.33");
expect("trailing zeros trimmed", formatSoldQty("1.500"), "1.5");
expect("thousands grouped", formatSoldQty("1234.5"), "1,234.5");
expect("not a number", formatSoldQty("abc"), "0");
for (const value of [3, "3.000", "7.000", 12]) {
  if (formatSoldQty(value).includes(".")) failures.push(`formatSoldQty(${value}) must have no decimals`);
}

// Quantities with a unit agree with the number: "40 pieces", "1 can", "1.5 kg".
expect("plural pieces", formatQtyPlural(40, "piece"), "40 pieces");
expect("singular can", formatQtyPlural(1, "can"), "1 can");
expect("plural cans", formatQtyPlural("48", "can"), "48 cans");
expect("never counted", formatQtyPlural(null, "piece"), "—");

// One singular/plural rule, and "pieces" never goes with 1.
expect("plural 1 dish", plural(1, "dish", "dishes"), "1 dish");
expect("plural 2 dishes", plural(2, "dish", "dishes"), "2 dishes");
expect("plural default s", plural(3, "item"), "3 items");
expect("1 piece", formatQtyPlural(1, "pieces"), "1 piece");
expect("40 pieces", formatQtyPlural(40, "piece"), "40 pieces");

// Dates: no year in the current year, a year otherwise.
const thisYear = new Date().getFullYear();
expect("date this year", formatBusinessDay(`${thisYear}-12-20`), "20 Dec");
expect("date other year", formatBusinessDay(`${thisYear - 1}-12-20`), `20 Dec ${thisYear - 1}`);

if (failures.length) {
  console.error("check_format FAILED:\n" + failures.join("\n"));
  process.exit(1);
}
console.log("check_format: formatRupees and formatSoldQty match the rules (Indian grouping, no 3-decimal quantities).");
