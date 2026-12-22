#!/usr/bin/env node
/**
 * Pins the Stock list wording: a counted item shows its number, an item bought but never counted shows
 * what was bought with "Not counted yet. Add it to the next count.", one with neither says
 * "Not counted yet" and offers a Count link, and "Not bought yet" is gone.
 * Run with:  node scripts/check_stock_labels.mjs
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

const { onHandLabel, onHandHint, needsFirstCount } = loadFile(path.join(SRC, "stock", "onHand.ts"));
const { strings } = loadFile(path.join(SRC, "strings.ts"));

const failures = [];
function expect(label, got, want) {
  const a = JSON.stringify(got);
  const b = JSON.stringify(want);
  if (a !== b) failures.push(`${label}: got ${a}, wanted ${b}`);
}

// Counted: just the number (the server has already added purchases and taken off wastage and usage).
expect("counted", onHandLabel({ unit: "piece", stock_on_hand: "48", on_hand_basis: "counted" }), "48 pieces");
expect("counted: no hint", onHandHint({ unit: "piece", stock_on_hand: "48", on_hand_basis: "counted" }), null);

// Bought but never counted: the bought quantity, asking for it in the next count.
const bought = { unit: "g", stock_on_hand: "750", on_hand_basis: "bought_only" };
expect("bought only shows the bought quantity", onHandLabel(bought), "750 g");
expect("bought only asks for a count", onHandHint(bought), "Not counted yet. Add it to the next count.");
expect("bought only is not a first count", needsFirstCount(bought), false);

// Neither counted nor bought: Not counted yet, with a Count link.
const none = { unit: "g", stock_on_hand: null, on_hand_basis: "none" };
expect("neither", onHandLabel(none), "Not counted yet");
expect("neither offers Count", needsFirstCount(none), true);

// The old wording is gone.
expect("the old wording is gone", JSON.stringify(strings).includes("Not bought yet"), false);
expect("no neverPurchased string", "neverPurchased" in strings.stock, false);

if (failures.length) {
  console.error("check_stock_labels FAILED:\n" + failures.map((f) => "  - " + f).join("\n"));
  process.exit(1);
}
console.log("check_stock_labels ok");
