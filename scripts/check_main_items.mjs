#!/usr/bin/env node
/**
 * Pins the "main items" rule for a recipe: the three costliest lines are the main items, every other
 * line (and any consumable) sits under "Other items" and is kept, a line just added stays visible, and
 * the "Add a pack size" hint is shown once. Uses the Crispy Chicken Roll recipe from Brew & Bites.
 * Run with:  node scripts/check_main_items.mjs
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

const { splitMainItems } = loadFile(path.join(SRC, "recipes", "mainItems.ts"));
const { rowCost } = loadFile(path.join(SRC, "forms", "plateCost.ts"));
const { strings } = loadFile(path.join(SRC, "strings.ts"));

const failures = [];
function expect(label, got, want) {
  const a = JSON.stringify(got);
  const b = JSON.stringify(want);
  if (a !== b) failures.push(`${label}: got ${a}, wanted ${b}`);
}

// name, unit, price per base unit (null = no price yet), consumable, amount
const SHEET = [
  ["Chicken", "g", 0.2, false, "120"],
  ["Paratha", "piece", 12, false, "1"],
  ["Cabbage", "g", 0.03, false, "30"],
  ["Onion", "g", 0.04, false, "20"],
  ["Mayonnaise", "g", 0.2, false, "25"],
  ["Maida", "g", 0.05, false, "20"],
  ["Bread crumbs", "g", 0.15, false, "30"],
  ["Cooking oil", "ml", 0.12, true, "15"],
  ["Garlic powder", "g", 0.6, true, "2"],
  ["Water", "ml", null, true, "50"],
];
const items = new Map(
  SHEET.map(([name, unit, price, consumable], id) => [
    name,
    {
      id,
      name,
      unit,
      unit_family: unit === "piece" ? "count" : unit === "ml" ? "volume" : "weight",
      last_unit_price: price === null ? null : String(price),
      usual_price: null,
      is_consumable: consumable,
      pack_size_base_qty: null,
    },
  ]),
);
const rows = SHEET.map(([name, , , , amount]) => ({ name, amount, entryUnit: null }));
const entries = (list) =>
  list.map((row) => {
    const item = items.get(row.name);
    return { row, consumable: item.is_consumable, cost: rowCost({ ...row, stockItemId: item.id }, item) };
  });

const split = splitMainItems(entries(rows));
expect("three main items by cost", split.main.map((r) => r.name), ["Chicken", "Paratha", "Mayonnaise"]);
expect("everything else is under Other items", split.other.length, 7);
expect("other keeps the cheaper lines and the consumables", split.other.map((r) => r.name), [
  "Cabbage", "Onion", "Maida", "Bread crumbs", "Cooking oil", "Garlic powder", "Water",
]);
expect("the heading says how many", strings.mainItems.otherItems(split.other.length), "Other items (7)");
expect("nothing is deleted", split.main.length + split.other.length, rows.length);

// Water and oil never become main items, even when they would be the costliest line.
const onlyStaples = splitMainItems(entries(rows.filter((r) => items.get(r.name).is_consumable)));
expect("consumables are never main items", onlyStaples.main.length, 0);

// No prices at all: the order the lines came in decides.
const unpriced = splitMainItems(
  rows
    .filter((r) => !items.get(r.name).is_consumable)
    .map((row) => ({ row, consumable: false, cost: null })),
);
expect("no prices: the order given", unpriced.main.map((r) => r.name), ["Chicken", "Paratha", "Cabbage"]);

// A line that was just added (no amount yet) stays visible, so it never vanishes while it is filled in.
const withFresh = splitMainItems([
  ...entries(rows.slice(0, 3)),
  { row: { name: "Added now", amount: "" }, consumable: false, cost: null, fresh: true },
]);
expect("a new line stays visible", withFresh.main.some((r) => r.name === "Added now"), true);
expect("and still at most three main items", withFresh.main.length, 3);

// The hint is a single string the editor shows once under the list (not a per-line prop any more).
expect("pack hint text exists", typeof strings.dishForm.missingPackSizeHint, "string");

if (failures.length) {
  console.error(failures.join("\n"));
  process.exit(1);
}
console.log("main items check: ok");
