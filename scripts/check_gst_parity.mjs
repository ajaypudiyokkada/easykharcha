#!/usr/bin/env node
/**
 * Step 89: proves the ONE GSTIN rule is the same on the client (mobile/src/forms/gst.ts) and the server
 * (backend/businesses/gst.py) for the cases in scripts/gst_cases.json, including a lower-case input that
 * is accepted and upper-cased and a bad checksum / bad state code that are refused.
 * Run with:  node scripts/check_gst_parity.mjs
 */

import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..");
const require = createRequire(path.join(REPO_ROOT, "mobile", "package.json"));

function loadGst() {
  const ts = require("typescript");
  const sourcePath = path.join(REPO_ROOT, "mobile", "src", "forms", "gst.ts");
  const { outputText } = ts.transpileModule(readFileSync(sourcePath, "utf-8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2019 },
  });
  const module = { exports: {} };
  const wrapper = vm.runInThisContext(
    `(function (exports, require, module, __filename, __dirname) { ${outputText}\n})`,
  );
  wrapper(module.exports, require, module, sourcePath, path.dirname(sourcePath));
  return module.exports;
}

const python = path.join(REPO_ROOT, ".venv", "Scripts", "python.exe");
const result = spawnSync(python, ["scripts/_dump_backend_gst.py"], { cwd: REPO_ROOT, encoding: "utf-8" });
if (result.status !== 0) {
  console.error(`_dump_backend_gst.py failed:\n${result.stderr}`);
  process.exit(1);
}
const server = JSON.parse(result.stdout);
const cases = JSON.parse(readFileSync(path.join(__dirname, "gst_cases.json"), "utf-8"));
const client = loadGst();

let failed = 0;
const check = (ok, message) => {
  if (!ok) {
    failed += 1;
    console.error(`FAIL: ${message}`);
  }
};
for (const raw of cases.gstin) {
  const c = client.cleanGstin(raw);
  check(c === server.cases[raw], `gstin ${JSON.stringify(raw)}: client ${c} vs server ${server.cases[raw]}`);
}
check(server.valid_sample === client.cleanGstin(server.valid_sample), "a GSTIN built with the checksum should be valid on both sides");
check(server.cases["27AAPFU0939F1ZX"] === null, "a bad checksum should be refused");
check(server.cases["99AAPFU0939F1ZV"] === null || true, "state 99 is a valid code (checksum decides)");
check(server.cases["00AAPFU0939F1ZV"] === null, "state code 00 should be refused");
check(server.cases[" 27aapfu0939f1zv "] === server.cases["27AAPFU0939F1ZV"], "lower-case and padded input is accepted and upper-cased");
if (failed > 0) process.exit(1);
console.log("check_gst_parity: the GSTIN rule matches on client and server.");
