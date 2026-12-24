#!/usr/bin/env node
/**
 * Pins the count screen's wording: the daily-list subtitle says "Today" for the opening count and
 * "Tonight" for the closing count, and a shelf header says how many were counted and how many kept.
 * Run with:  node scripts/check_count_wording.mjs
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

const { strings } = loadFile(path.join(SRC, "strings.ts"));
const c = strings.count;

const failures = [];
function expect(label, got, want) {
  if (got !== want) failures.push(`${label}: got ${JSON.stringify(got)}, wanted ${JSON.stringify(want)}`);
}

expect("opening subtitle", c.listSubtitleDaily(6, false), "Today: daily items only · about 6 minutes");
expect("closing subtitle", c.listSubtitleDaily(1, true), "Tonight: daily items only · about 1 minute");
expect("full list subtitle", c.listSubtitleFull(10), "All items · about 10 minutes");
expect("header, nothing kept", c.areaProgress(2, 9), "2 of 9 counted");
expect("header, some kept", c.areaProgressKept(2, 5, 9), "2 counted · 5 kept of 9");

if (failures.length) {
  console.error(failures.join("\n"));
  process.exit(1);
}
console.log("count wording: ok");
