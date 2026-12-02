#!/usr/bin/env node
/**
 * Pins the greeting hours of mobile/src/greeting.ts at every boundary, in the business time zone
 * (Asia/Kolkata), with fixed instants, and proves the device's own zone makes no difference.
 * Run with:  node scripts/check_greeting.mjs
 */

import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(path.join(__dirname, "..", "mobile", "package.json"));
const ts = require("typescript");

const file = path.join(__dirname, "..", "mobile", "src", "greeting.ts");
const { outputText } = ts.transpileModule(readFileSync(file, "utf-8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2019 },
});
const module = { exports: {} };
vm.runInThisContext(`(function (exports, require, module) { ${outputText}\n})`)(
  module.exports,
  require,
  module,
);
const { greetingPeriod } = module.exports;

// India is UTC+05:30, so 04:59 IST is 23:29 UTC the day before.
const ist = (hhmm) => {
  const [h, m] = hhmm.split(":").map(Number);
  const minutes = h * 60 + m - 330;
  const utc = (minutes + 1440) % 1440;
  return new Date(Date.UTC(2026, 5, minutes < 0 ? 1 : 2, Math.floor(utc / 60), utc % 60));
};

const cases = [
  ["00:00", "hello"],
  ["04:59", "hello"],
  ["05:00", "morning"],
  ["11:27", "morning"], // the reported case: 11:27 am must not be "evening"
  ["11:59", "morning"],
  ["12:00", "afternoon"],
  ["16:59", "afternoon"],
  ["17:00", "evening"],
  ["20:59", "evening"],
  ["21:00", "hello"],
  ["23:59", "hello"],
];

let failed = 0;
for (const [time, expected] of cases) {
  const got = greetingPeriod("Asia/Kolkata", ist(time));
  if (got !== expected) {
    failed += 1;
    console.error(`FAIL ${time} IST: expected ${expected}, got ${got}`);
  }
}

// The same instant in another zone gives that zone's greeting: the zone argument decides, not the
// machine running this. 15:30 IST is 10:00 UTC.
const instant = ist("15:30");
if (greetingPeriod("Asia/Kolkata", instant) !== "afternoon" || greetingPeriod("UTC", instant) !== "morning") {
  failed += 1;
  console.error("FAIL: the time zone argument is not what decides the greeting");
}
if (failed) process.exit(1);
console.log(`check_greeting: ${cases.length + 1} cases match the thresholds in Asia/Kolkata.`);
