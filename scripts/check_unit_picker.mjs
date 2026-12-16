#!/usr/bin/env node
/**
 * Setup flow fix 1: the unit picker's kind chips (Count / Weight / Volume). Tapping a kind must stick
 * even though the current unit (kg) still belongs to the old kind; a change of the unit itself (a name
 * guess, an item loading) moves the kind. Run with:  node scripts/check_unit_picker.mjs
 */
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "mobile", "src");
const require = createRequire(path.join(SRC, "..", "package.json"));
const ts = require("typescript");
const { outputText } = ts.transpileModule(readFileSync(path.join(SRC, "units.ts"), "utf-8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2019 },
});
const mod = { exports: {} };
vm.runInThisContext(`(function (exports, require, module) { ${outputText}\n})`)(mod.exports, require, mod);
const { nextPickerFamily } = mod.exports;

const cases = [
  ["tap Count while unit is kg (weight)", nextPickerFamily("count", "weight", "weight"), "count"],
  ["tap Volume while unit is kg", nextPickerFamily("volume", "weight", "weight"), "volume"],
  ["name guess changes unit to a count unit", nextPickerFamily("weight", "weight", "count"), "count"],
  ["item loads with its unit", nextPickerFamily(null, null, "volume"), "volume"],
  ["no unit yet, nothing chosen", nextPickerFamily(null, null, null), null],
  ["unit cleared keeps the chosen kind", nextPickerFamily("count", "count", null), "count"],
];
let bad = 0;
for (const [name, got, want] of cases) {
  if (got !== want) { bad++; console.error(`FAIL ${name}: got ${got}, want ${want}`); }
}
if (bad) process.exit(1);
console.log(`check_unit_picker: ${cases.length} cases ok`);
