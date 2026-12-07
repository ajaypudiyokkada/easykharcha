#!/usr/bin/env node
/**
 * Pins the tap-to-add search order (short code, then initials, then name text) and the category
 * order (saved order first, unknown groups after, A to Z). Run with:  node scripts/check_tap_search.mjs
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
  const file = path.join(mobile, "src", rel);
  const { outputText } = ts.transpileModule(readFileSync(file, "utf-8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2019 },
  });
  const module = { exports: {} };
  cache.set(rel, module);
  const local = (name) => {
    if (name === "../invoices/searchRank") return load("invoices/searchRank.ts");
    return require(name);
  };
  vm.runInThisContext(`(function (exports, require, module) { ${outputText}\n})`)(
    module.exports,
    local,
    module,
  );
  return module.exports;
}

const { tapSearch } = load("orders/tapSearch.ts");
const { orderCategories } = load("orders/categoryOrder.ts");

let failed = 0;
function expect(label, actual, wanted) {
  const a = JSON.stringify(actual);
  const w = JSON.stringify(wanted);
  if (a !== w) {
    failed += 1;
    console.error(`FAIL ${label}\n  got    ${a}\n  wanted ${w}`);
  }
}

const item = (id, name, short_code = "") => ({ id, name, short_code, active: true });
const items = [
  item(1, "Cb Special Tea"), // name text starts with "cb"
  item(2, "Chicken Bbq"), // initials "cb"
  item(3, "Paneer Tikka", "cb"), // short code "cb"
  item(4, "Water Bottle"),
];
const names = (list) => list.map((i) => i.name);

expect("code, then initials, then name text", names(tapSearch(items, "cb")), [
  "Paneer Tikka",
  "Chicken Bbq",
  "Cb Special Tea",
]);
expect("initials", names(tapSearch(items, "wb")), ["Water Bottle"]);
expect("code is case-blind", names(tapSearch(items, " CB "))[0], "Paneer Tikka");
expect("a partial code is not a code match", names(tapSearch([item(5, "Zed", "cbx")], "cb")), []);
expect("empty query", tapSearch(items, "  "), []);

const cats = ["Drinks", "Mains", "Starters", "Zesty", "Other"].map((title) => ({ title }));
expect(
  "saved order first, unknown groups after in their A-Z order, Other last",
  orderCategories(cats, ["starters", "Drinks", "Gone"]).map((c) => c.title),
  ["Starters", "Drinks", "Mains", "Zesty", "Other"],
);
expect(
  "no saved order changes nothing",
  orderCategories(cats, []).map((c) => c.title),
  ["Drinks", "Mains", "Starters", "Zesty", "Other"],
);

if (failed) process.exit(1);
console.log("tap search and category order: OK");
