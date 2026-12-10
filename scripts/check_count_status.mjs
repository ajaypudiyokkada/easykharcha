#!/usr/bin/env node
/**
 * Step F-b: pins which phase a Home count row is in (mobile/src/countStatus.ts), so a deadline that
 * has passed never keeps reading "due by 11:00 am"; plus the business-time clock shown in "was due".
 * Run with:  node scripts/check_count_status.mjs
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
  const { outputText } = ts.transpileModule(readFileSync(path.join(SRC, `${name}.ts`), "utf-8"), {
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

const { countPhase } = load("countStatus");
const { formatTimeOnly } = load("format");

const failures = [];
function expect(label, got, want) {
  if (got !== want) failures.push(`${label}: got ${JSON.stringify(got)}, wanted ${JSON.stringify(want)}`);
}

// 11:00 am IST on 10 Dec 2026 is 05:30 UTC.
const due = "2026-12-10T05:30:00Z";
const before = Date.parse("2026-12-10T04:00:00Z");
const after = Date.parse("2026-12-10T06:00:00Z");

expect("before the deadline", countPhase("due", due, false, before), "due");
expect("past the deadline, not counted: missed", countPhase("late", due, false, after), "missed");
expect("done stays done, however late", countPhase("done", due, false, after), "done");
expect("closing locked stays locked", countPhase("locked", due, false, after), "locked");
expect("a first count before its time is due", countPhase("due", due, true, before), "due");
expect("a first count has no deadline: never missed", countPhase("due", due, true, after), "notDoneYet");

// The "was due" clock is the business's, not the device's.
expect("was due in business time", formatTimeOnly(due, "Asia/Kolkata").toLowerCase(), "11:00 am");

if (failures.length) {
  console.error("check_count_status FAILED:\n" + failures.join("\n"));
  process.exit(1);
}
console.log("check_count_status: missed, due, first-count and done phases are right; 'was due' uses business time.");
