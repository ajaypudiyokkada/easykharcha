#!/usr/bin/env node
/**
 * Step 88: proves the ONE phone/email rule is the same on the client (mobile/src/forms/contact.ts) and
 * the server (backend/accounts/contact.py) for a fixed list of cases (scripts/contact_cases.json), and
 * that the answers are the expected ones (98989898899999999999 rejected, "+91 98450 12345" is
 * 9845012345, a leading 0 works, 5123456789 rejected, letters rejected, "a@b" rejected, " Test@Mail.COM "
 * becomes test@mail.com). Run with:  node scripts/check_contact_parity.mjs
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

function loadContact() {
  const ts = require("typescript");
  const sourcePath = path.join(REPO_ROOT, "mobile", "src", "forms", "contact.ts");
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
const result = spawnSync(python, ["scripts/_dump_backend_contact.py"], {
  cwd: REPO_ROOT,
  encoding: "utf-8",
});
if (result.status !== 0) {
  console.error(`_dump_backend_contact.py failed:\n${result.stderr}`);
  process.exit(1);
}
const server = JSON.parse(result.stdout);
const cases = JSON.parse(readFileSync(path.join(__dirname, "contact_cases.json"), "utf-8"));
const client = loadContact();

let failed = 0;
function check(ok, message) {
  if (!ok) {
    failed += 1;
    console.error(`FAIL: ${message}`);
  }
}

for (const raw of cases.mobile) {
  const c = client.cleanMobile(raw);
  check(c === server.mobile[raw], `mobile ${JSON.stringify(raw)}: client ${c} vs server ${server.mobile[raw]}`);
}
for (const raw of cases.email) {
  const c = client.cleanEmail(raw);
  check(c === server.email[raw], `email ${JSON.stringify(raw)}: client ${c} vs server ${server.email[raw]}`);
}

const expectMobile = {
  "98989898899999999999": null,
  "+91 98450 12345": "9845012345",
  "09845012345": "9845012345",
  "5123456789": null,
  "98450abc45": null,
};
for (const [raw, want] of Object.entries(expectMobile)) {
  check(server.mobile[raw] === want, `mobile ${JSON.stringify(raw)} should be ${want}, server says ${server.mobile[raw]}`);
}
check(server.email["a@b"] === null, "a@b should be rejected");
check(server.email[" Test@Mail.COM "] === "test@mail.com", '" Test@Mail.COM " should become test@mail.com');
check(client.sanitizeMobileInput("+91 98450 12345") === "9845012345", "typing/paste of +91 98450 12345 should become 9845012345");
check(client.sanitizeMobileInput("98989898899999999999") === "9898989889", "typing is limited to 10 digits");
check(client.sanitizeMobileInput("abc98x") === "98", "letters are not typed");

if (failed > 0) process.exit(1);
console.log("check_contact_parity: phone and email rules match on client and server, with the expected answers.");
