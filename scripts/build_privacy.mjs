// Builds landing/privacy.html from docs/legal/privacy-policy.md (the source of truth).
// Run: node scripts/build_privacy.mjs   (npm run build:privacy). The policy uses only "# ", "## ",
// "- " lines and plain paragraphs, so this converts just those.
import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';

const root = join(fileURLToPath(new URL('.', import.meta.url)), '..');
const md = readFileSync(join(root, 'docs', 'legal', 'privacy-policy.md'), 'utf8').replace(/\r\n/g, '\n');

const esc = (s) =>
  s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/([\w.+-]+@[\w-]+\.[\w.]+)/g, '<a href="mailto:$1">$1</a>');

const out = [];
let list = false;
const closeList = () => {
  if (list) out.push('</ul>');
  list = false;
};
for (const raw of md.split('\n')) {
  const line = raw.trimEnd();
  if (line === '') {
    closeList();
  } else if (line.startsWith('# ')) {
    closeList();
    out.push(`<h1>${esc(line.slice(2))}</h1>`);
  } else if (line.startsWith('## ')) {
    closeList();
    out.push(`<h2>${esc(line.slice(3))}</h2>`);
  } else if (line.startsWith('- ')) {
    if (!list) out.push('<ul>');
    list = true;
    out.push(`<li>${esc(line.slice(2))}</li>`);
  } else {
    closeList();
    out.push(`<p>${esc(line)}</p>`);
  }
}
closeList();

const page = readFileSync(join(root, 'landing', 'privacy.template.html'), 'utf8').replace(
  '<!-- POLICY -->',
  out.join('\n      '),
);
writeFileSync(join(root, 'landing', 'privacy.html'), page);
console.log('landing/privacy.html built from docs/legal/privacy-policy.md');
