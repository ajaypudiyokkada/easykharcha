#!/usr/bin/env node
/**
 * Step L2: pins New order's column rule (mobile/src/orders/orderLayout.ts): the layout follows the
 * width the content really has (window minus the 240px side menu from 840px up).
 * Run with:  node scripts/check_order_layout.mjs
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
function load(rel) {
  if (cache.has(rel)) return cache.get(rel).exports;
  const { outputText } = ts.transpileModule(readFileSync(path.join(SRC, `${rel}.ts`), "utf-8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2019 },
  });
  const module = { exports: {} };
  cache.set(rel, module);
  const localRequire = (id) => {
    if (id.startsWith("../ui/")) return load("ui/" + id.slice(6));
    return id.startsWith("./") ? load(path.posix.join(path.posix.dirname(rel), id.slice(2))) : require(id);
  };
  vm.runInThisContext(`(function (exports, require, module) { ${outputText}\n})`)(
    module.exports,
    localRequire,
    module,
  );
  return module.exports;
}

const { orderLayoutFor, contentWidthFor, shellHasSideMenu, ORDER_PANEL_TWO, ORDER_SEARCH_MIN } =
  load("orders/orderLayout");

const failures = [];
function expect(label, got, want) {
  if (got !== want) failures.push(`${label}: got ${JSON.stringify(got)}, wanted ${JSON.stringify(want)}`);
}

// By content width.
expect("content 600", orderLayoutFor(600), "phone");
expect("content 699", orderLayoutFor(699), "phone");
expect("content 700", orderLayoutFor(700), "two");
expect("content 760", orderLayoutFor(760), "two");
expect("content 920", orderLayoutFor(920), "two");
expect("content 999", orderLayoutFor(999), "two");
expect("content 1000", orderLayoutFor(1000), "three");
expect("content 1126", orderLayoutFor(1126), "three");

// From the window: the side menu (240px) shows from 840px up and takes its width.
expect("window 800 has no menu", shellHasSideMenu(800), false);
expect("window 840 has the menu", shellHasSideMenu(840), true);
expect("window 800 content", contentWidthFor(800), 800);
expect("window 1366 content", contentWidthFor(1366), 1126);
expect("window 1366 layout", orderLayoutFor(contentWidthFor(1366)), "three");
expect("window 920 (menu shown) is the phone layout, not a sliver", orderLayoutFor(contentWidthFor(920)), "phone");
expect("window 1160 layout", orderLayoutFor(contentWidthFor(1160)), "two");
expect("window 390 layout", orderLayoutFor(contentWidthFor(390)), "phone");

// Two columns at their narrowest: the items area (content - 2x16 padding - 24 gap - panel) must hold the
// search box minimum.
const itemsAt700 = 700 - 32 - 24 - ORDER_PANEL_TWO;
if (itemsAt700 < ORDER_SEARCH_MIN) failures.push(`two-column items area at 700 is ${itemsAt700}, under the ${ORDER_SEARCH_MIN} search minimum`);

if (failures.length) {
  console.error("check_order_layout FAILED:\n" + failures.join("\n"));
  process.exit(1);
}
console.log("check_order_layout: phone <700, two 700-999, three 1000+ of the content width (window minus the side menu).");
