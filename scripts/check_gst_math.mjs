#!/usr/bin/env node
/**
 * Step 91: pins the client GST maths (mobile/src/invoices/gstMath.ts) to the server's rule: each of
 * CGST and SGST = taxable x rate / 2 / 100 rounded half-up to 2 decimals. Run with:
 *   node scripts/check_gst_math.mjs
 */

import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..");
const require = createRequire(path.join(REPO_ROOT, "mobile", "package.json"));
const ts = require("typescript");

function load(rel) {
  const sourcePath = path.join(REPO_ROOT, "mobile", "src", "invoices", rel);
  const { outputText } = ts.transpileModule(readFileSync(sourcePath, "utf-8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2019 },
  });
  const module = { exports: {} };
  const wrapper = vm.runInThisContext(
    `(function (exports, require, module, __filename, __dirname) { ${outputText}\n})`,
  );
  const localRequire = (name) =>
    name === "./money" ? load("money.ts") : require(name);
  wrapper(module.exports, localRequire, module, sourcePath, path.dirname(sourcePath));
  return module.exports;
}

const { gstSplit } = load("gstMath.ts");
// [taxable paise, rate, expected CGST paise, expected total paise]
const CASES = [
  [100000, "5.00", 2500, 105000], // 1,000 at 5% -> 25.00 + 25.00, total 1,050.00
  [12345, "5.00", 309, 12963], // 123.45 -> 3.08625 each -> 3.09 (half-up)
  [10050, "5.00", 251, 10552], // 100.50 -> 2.5125 each -> 2.51
  [333, "18.00", 30, 393], // 3.33 -> 0.2997 each -> 0.30
  [1, "5.00", 0, 1], // 0.01 -> 0.00025 -> 0.00
  [10000, "2.50", 125, 10250],
];
let failed = 0;
for (const [taxable, rate, half, total] of CASES) {
  const got = gstSplit(taxable, rate);
  if (got.half !== half || got.total !== total) {
    failed += 1;
    console.error(`FAIL: ${taxable} paise at ${rate}% -> CGST ${got.half} total ${got.total}, expected ${half} / ${total}`);
  }
}
if (failed) process.exit(1);
console.log("check_gst_math: the client GST maths matches the server rounding.");
