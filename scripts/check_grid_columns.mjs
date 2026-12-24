#!/usr/bin/env node
/**
 * Pins the recipe grid's columns: only items that are a main item (the three costliest lines) in at
 * least one visible dish, at most 12, most used first; added columns always stay; consumables never.
 * Uses a 55-item business like Brew & Bites, where the old rule gave about 55 columns.
 * Run with:  node scripts/check_grid_columns.mjs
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

const { gridColumnIds, MAX_GRID_COLUMNS } = loadFile(path.join(SRC, "recipes", "gridColumns.ts"));

const failures = [];
function expect(label, got, want) {
  const a = JSON.stringify(got);
  const b = JSON.stringify(want);
  if (a !== b) failures.push(`${label}: got ${a}, wanted ${b}`);
}

// 55 stock items, 40 dishes; each dish uses 6 items (so only 3 are "main"), with Chicken (id 1) and
// Paratha (id 2) the costliest in most of them. Ids 50-55 are consumables.
const item = (id, cost, consumable = false) => ({
  stockId: id,
  name: `Item ${String(id).padStart(2, "0")}`,
  consumable,
  cost,
});
const dishes = [];
for (let d = 0; d < 40; d++) {
  const lines = [item(1, 30), item(2, 12)];
  for (let k = 0; k < 4; k++) lines.push(item(3 + ((d * 4 + k) % 46), 5 - k)); // ids 3..48, cheaper
  lines.push(item(50 + (d % 6), 20, true)); // a consumable, never a column however costly
  dishes.push({ id: d, lines });
}

const columns = gridColumnIds(dishes);
expect("at most 12 columns", columns.length <= MAX_GRID_COLUMNS, true);
expect("the costliest, most used items lead", columns.slice(0, 2), [1, 2]);
expect("a consumable is never a column", columns.some((id) => id >= 50), false);
expect("it is far fewer than the 55 items the old rule gave", columns.length < 55, true);

// Items cheaper than a dish's three main lines are not columns just for being on the recipe.
const small = gridColumnIds([{ id: 1, lines: [item(1, 9), item(2, 8), item(3, 7), item(4, 1)] }]);
expect("only the three costliest lines of a dish", small, [1, 2, 3]);

// Added columns always stay, after the automatic ones, without repeating.
const added = gridColumnIds(dishes, [4, 1, 49]);
expect("added columns are kept", added.includes(49) && added.includes(4), true);
expect("an added column is not repeated", added.filter((id) => id === 1).length, 1);
expect("automatic columns come first", added.slice(0, columns.length), columns);

// No dishes visible (a filter with no match): no automatic columns, only the added ones.
expect("no visible dishes", gridColumnIds([], [7]), [7]);

if (failures.length) {
  console.error(failures.join("\n"));
  process.exit(1);
}
console.log("grid columns check: ok");
