#!/usr/bin/env node
/**
 * Pins the count save's unusual-value check:
 *  - every flagged item is asked about in turn, and the save happens once, after the last answer;
 *  - "Let me fix it" forgets this round's answers, so the next save asks about every flagged item again;
 *  - small pack fractions never display as 0 ("0.005 pack").
 * Run with:  node scripts/check_count_guard.mjs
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
function loadFile(file) {
  if (cache.has(file)) return cache.get(file).exports;
  const { outputText } = ts.transpileModule(readFileSync(file, "utf-8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2019 },
  });
  const module = { exports: {} };
  cache.set(file, module);
  const localRequire = (id) => {
    if (id.startsWith(".")) return loadFile(path.resolve(path.dirname(file), id) + ".ts");
    return require(id);
  };
  vm.runInThisContext(`(function (exports, require, module) { ${outputText}\n})`)(
    module.exports,
    localRequire,
    module,
  );
  return module.exports;
}

const { startRound, confirmCurrent, cancelRound } = loadFile(path.join(SRC, "count", "guard.ts"));
const { displayQuantity } = loadFile(path.join(SRC, "units.ts"));

const failures = [];
function expect(label, got, want) {
  const a = JSON.stringify(got);
  const b = JSON.stringify(want);
  if (a !== b) failures.push(`${label}: got ${a}, wanted ${b}`);
}

// Three flagged items: asked one after the other, saved once after the last answer.
let round = startRound([7, 8, 9], new Set());
expect("asks about all three", round.queue, [7, 8, 9]);
let step = confirmCurrent(round);
expect("after the first: two left, not saving yet", [step.queue, step.save], [[8, 9], false]);
step = confirmCurrent(step);
expect("after the second: one left", [step.queue, step.save], [[9], false]);
step = confirmCurrent(step);
expect("after the third: save", [step.queue, step.save], [[], true]);
expect("all three answers are sent together", [...step.confirmed].sort(), [7, 8, 9]);

// "Let me fix it" after one "Yes": nothing is kept, and the next save asks about every item again.
step = confirmCurrent(startRound([7, 8], new Set()));
const cancelled = cancelRound();
expect("cancel forgets the answers", [...cancelled.confirmed], []);
expect("cancel empties the queue", cancelled.queue, []);
expect(
  "the next save asks about both again",
  startRound([7, 8], cancelled.confirmed).queue,
  [7, 8],
);

// Answers already given are not asked twice within a round.
expect("already answered is skipped", startRound([7, 8], new Set([7])).queue, [8]);

// Small fractions of a pack or piece.
expect("0.005 pack", displayQuantity(0.005, "pack"), [0.005, "pack"]);
expect("never 0", displayQuantity(0.0004, "pack"), [0.001, "pack"]);
expect("a piece fraction", displayQuantity(0.5, "piece"), [0.5, "piece"]);
expect("whole pack", displayQuantity(3, "pack"), [3, "pack"]);
expect("zero stays zero", displayQuantity(0, "pack"), [0, "pack"]);
expect("kg keeps two decimals", displayQuantity(1234, "g"), [1.23, "kg"]);

if (failures.length) {
  console.error("check_count_guard FAILED:\n" + failures.map((f) => "  - " + f).join("\n"));
  process.exit(1);
}
console.log("check_count_guard ok");
