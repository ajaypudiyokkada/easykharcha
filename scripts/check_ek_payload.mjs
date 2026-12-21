#!/usr/bin/env node
/**
 * Pins how the menu-scan setup (Check recipes) turns a draft into the apply payload:
 *  - a brand-new ingredient the AI named but did not list is still sent, with create: true;
 *  - an ingredient that matches an existing stock item is create: false + existing_item_id;
 *  - a dish with no main item still sends its other ingredients.
 * Run with:  node scripts/check_ek_payload.mjs
 * Loads the real ekSetupStore.ts and units.ts (transpiled in memory), stubbing react-native/expo.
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

const { draftFromResult, buildApplyPayload, blankAmountLines } = loadFile(path.join(SRC, "screens", "ekSetupStore.ts"));

const failures = [];
function expect(label, got, want) {
  const a = JSON.stringify(got);
  const b = JSON.stringify(want);
  if (a !== b) failures.push(`${label}: got ${a}, wanted ${b}`);
}

const ing = (key, name, family, matched = null) => ({
  key,
  name,
  unit_family: family,
  low_stock_category: "dry_staples",
  matched_item_id: matched,
  used_in: [],
});
const line = (name, qty, unit) => ({ name, display_qty: qty, display_unit: unit });

const result = {
  best_sellers: [
    { key: "vanilla-milkshake", dish_id: 1, name: "Vanilla Milkshake", reason: "", preselected: true },
    { key: "lemon-tea", dish_id: 2, name: "Lemon Tea", reason: "", preselected: true },
  ],
  bases: [],
  // Vanilla ice cream and Ice cubes are NOT in the AI's ingredient list.
  ingredients: [
    ing("milk", "Milk", "ml", 10),
    ing("sugar", "Sugar", "g", 11),
    ing("tea-leaves", "Tea leaves", "g"),
  ],
  families: [
    {
      key: "milkshake",
      name: "Milkshake",
      members: [{ dish_id: 1, name: "Vanilla Milkshake", main_item: "Milk", qty_display: "200 ml" }],
      bases_used: [],
      other_ingredients: [
        line("Sugar", "10", "g"),
        line("Vanilla ice cream", "2", "pieces"),
        line("Ice cubes", "50", "g"),
      ],
    },
    {
      key: "tea",
      name: "Tea",
      // No main item: the AI left it empty.
      members: [{ dish_id: 2, name: "Lemon Tea", main_item: "", qty_display: "" }],
      bases_used: [],
      other_ingredients: [line("Tea leaves", "3", "g"), line("Sugar", "10", "g")],
    },
  ],
  dishes_without_suggestion: [],
  estimate_note: "",
};

const draft = draftFromResult(result);
const payload = buildApplyPayload(draft);

const byName = (n) => payload.ingredients.find((i) => i.name === n);
expect("new ingredient Vanilla ice cream is sent", Boolean(byName("Vanilla ice cream")), true);
expect("Vanilla ice cream is create:true", byName("Vanilla ice cream")?.create, true);
expect("Vanilla ice cream unit", byName("Vanilla ice cream")?.unit_family, "pieces");
expect("Ice cubes is create:true", byName("Ice cubes")?.create, true);
expect("existing Milk is create:false", byName("Milk")?.create, false);
expect("existing Milk keeps its id", byName("Milk")?.existing_item_id, 10);

const shake = payload.recipes.find((r) => r.dish_id === 1);
const shakeKeys = (shake.others ?? []).map((o) => o.ingredient_key);
expect("milkshake sends 3 lines in total", (shake.main ? 1 : 0) + shakeKeys.length, 4);
expect("milkshake others include the new items", shakeKeys.includes(byName("Ice cubes").key), true);

const tea = payload.recipes.find((r) => r.dish_id === 2);
expect("no-main dish has no main", tea.main, undefined);
expect("no-main dish still sends its others", (tea.others ?? []).length, 2);

// Main item repeated under "other ingredients" is merged into the main (amounts summed).
const dupResult = {
  ...result,
  best_sellers: [{ key: "shake", dish_id: 5, name: "Chocolate Milkshake", reason: "", preselected: true }],
  families: [
    {
      key: "shakes",
      name: "Shakes",
      members: [{ dish_id: 5, name: "Chocolate Milkshake", main_item: "Milk", qty_display: "200 ml" }],
      bases_used: [],
      other_ingredients: [line("Milk", "50", "ml"), line("Sugar", "10", "g"), line("Ice", "", "g")],
    },
  ],
};
const dupDraft = draftFromResult(dupResult);
const dupPayload = buildApplyPayload(dupDraft);
const shakeRecipe = dupPayload.recipes[0];
expect("duplicate main folded into main", shakeRecipe.main.qty, "250");
expect("duplicate removed from others", (shakeRecipe.others ?? []).length, 2);
expect("merge noted", dupDraft.mergedNames, ["Milk"]);
expect("blank amount found", blankAmountLines(dupDraft), ["Ice"]);

// A prep note and a differing name travel with the recipe line; the note is sent, not put in a name.
const noteResult = {
  ...result,
  best_sellers: [{ key: "shake", dish_id: 5, name: "Chocolate Milkshake", reason: "", preselected: true }],
  families: [
    {
      key: "shakes",
      name: "Shakes",
      members: [{ dish_id: 5, name: "Chocolate Milkshake", main_item: "Milk", main_note: "chilled", qty_display: "200 ml" }],
      bases_used: [],
      other_ingredients: [{ ...line("Sugar", "10", "g"), note: "fine", written_as: "Cane sugar" }],
    },
  ],
};
const noteDraft = draftFromResult(noteResult);
const noteRecipe = buildApplyPayload(noteDraft).recipes[0];
expect("main note sent", noteRecipe.main.note, "chilled");
expect("other note sent", noteRecipe.others[0].note, "fine");
expect("written-as kept for the hint", noteDraft.families[0].otherIngredients[0].writtenAs, "Cane sugar");
expect("no note, no key", "note" in (dupPayload.recipes[0].main ?? {}), false);

if (failures.length) {
  console.error("check_ek_payload FAILED:\n- " + failures.join("\n- "));
  process.exit(1);
}
console.log("check_ek_payload ok");
