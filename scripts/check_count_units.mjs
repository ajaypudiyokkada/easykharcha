#!/usr/bin/env node
/**
 * Pins the count-sheet import rules that live in the app:
 *  - a NEW item takes the unit the sheet clearly said, or the owner's answer for that word, and a line
 *    whose unit is still not clear gets none (it is never added);
 *  - "pack" and "packet" are one answer;
 *  - a line with an unclear unit still needs fixing before Continue.
 * Run with:  node scripts/check_count_units.mjs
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
    if (id === "react-native") return { Platform: { OS: "web" } };
    if (id === "expo-secure-store") return {};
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


const { newItemUnitFor, sameAnswer, attentionFor, toUnitWords, emptyState } = loadFile(
  path.join(SRC, "countImport", "review.ts"),
);

const failures = [];
function expect(label, got, want) {
  const a = JSON.stringify(got);
  const b = JSON.stringify(want);
  if (a !== b) failures.push(`${label}: got ${a}, wanted ${b}`);
}

const line = (over) => ({
  line_id: "l1",
  name_as_written: "BBQ Sauch",
  quantity: 6,
  unit_as_written: "",
  unit_clear: false,
  unit_word: "pc",
  match: { status: "new_item", alternatives: [] },
  suggested_new_item: { name: "BBQ Sauce", unit: null, low_stock_category: "dry_staples", can_add: true },
  decision: null,
  resolved_stock_item_id: null,
  flags: [],
  unit_state: "unit_not_clear",
  ...over,
});

// "6 PC": the unit is the owner's call.
expect("unclear unit: no unit, not added", newItemUnitFor(line({})), null);
expect(
  "answered for the word",
  newItemUnitFor(line({ unit_as_written: "bottle", unit_answered_by: "word", unit_state: "ok" })),
  "bottle",
);
expect(
  "answered for the line",
  newItemUnitFor(line({ unit_as_written: "can", unit_answered_by: "line", unit_state: "ok" })),
  "can",
);
expect(
  "a pack answer is a pack",
  newItemUnitFor(line({ unit_as_written: "packet", unit_answered_by: "word", unit_state: "ok" })),
  "pack",
);
// "100 ML" is clear: the server suggests the unit.
expect(
  "clear unit from the sheet",
  newItemUnitFor(
    line({
      unit_clear: true,
      unit_as_written: "ml",
      unit_state: null,
      suggested_new_item: { name: "Tea Powder", unit: "ml", low_stock_category: "dry_staples", can_add: true },
    }),
  ),
  "ml",
);

expect("pack = packet", sameAnswer("packet", "pack"), true);
expect("piece != pack", sameAnswer("piece", "pack"), false);
expect("no answer", sameAnswer(null, "pack"), false);

// A matched line with an unclear unit blocks Continue until it is answered.
const matched = line({ decision: "item", resolved_stock_item_id: 3, match: { status: "matched" } });
expect("unclear unit needs fixing", attentionFor(matched, undefined, {}), "fix");
expect(
  "answered line is fine",
  attentionFor({ ...matched, unit_state: "ok", unit_as_written: "packet" }, undefined, {}),
  null,
);
// Several lines on one item are added together: nothing to decide.
expect(
  "listed twice needs no choice",
  attentionFor({ ...matched, unit_state: "ok", flags: ["listed_twice"] }, undefined, {}),
  null,
);

const state = emptyState();
state.unitWords = { pc: "packet" };
expect("unit words are sent as they are", toUnitWords(state), { pc: "packet" });

if (failures.length) {
  console.error("check_count_units FAILED:\n- " + failures.join("\n- "));
  process.exit(1);
}
console.log("check_count_units ok");
