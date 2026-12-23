#!/usr/bin/env node
/**
 * Landing check: the home page (landing/index.html, variant B) and /b/ (landing/b/index.html, variant A).
 *  - every local image, favicon, asset and link the two pages reference is served with 200 (a real
 *    static server over landing/, the same paths nginx serves);
 *  - the sign-up and log-in buttons point at https://app.easykharcha.com (A's localhost defaults are
 *    swapped by the Dockerfile's sed, which is applied here the same way before checking);
 *  - the home page carries the favicon links and og: tags; /b/ is covered by the nginx noindex rule;
 *  - both pages are screenshotted at 375px and 1366px, with no sideways scroll and every image decoded.
 * Run with:  node scripts/check_landing.mjs   (set CHROME_PATH for a non-standard Chrome)
 * Needs no Docker. Screenshots go to a temporary folder (printed at the end), not into the repo.
 */

import { existsSync, mkdirSync, mkdtempSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer-core';

import { startLandingServer } from './lib/landing_server.mjs';

const ROOT = join(fileURLToPath(new URL('.', import.meta.url)), '..');
const PORT = 18082;
const APP_URL = 'https://app.easykharcha.com';
const PAGES = [
  { name: 'home', url: '/', file: 'landing/index.html', tag: 'b' },
  { name: 'b', url: '/b/', file: 'landing/b/index.html', tag: 'a' },
];
const failures = [];
const fail = (message) => failures.push(message);

function chromePath() {
  const found = [
    'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
    'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
    'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  ].find((p) => existsSync(p));
  const path = process.env.CHROME_PATH ?? found;
  if (!path) throw new Error('No Chrome or Edge found: set CHROME_PATH.');
  return path;
}

/** The local URLs a page refers to: src, href, srcset and css url(...). */
function localRefs(html, pageUrl) {
  const refs = new Set();
  const add = (raw) => {
    const value = raw.trim().split(/\s+/)[0];
    if (!value || /^(https?:|mailto:|tel:|javascript:|data:|#|\/\/)/.test(value)) return;
    // An unfilled placeholder such as [TERMS URL] (page A's footer, from before): not a file.
    if (value.startsWith('[')) {
      console.log(`note: placeholder link ${value} on ${pageUrl}`);
      return;
    }
    refs.add(new URL(value.split('#')[0], `http://x${pageUrl}`).pathname);
  };
  for (const m of html.matchAll(/\b(?:src|href)="([^"]*)"/g)) add(m[1]);
  for (const m of html.matchAll(/\bsrcset="([^"]*)"/g)) m[1].split(',').forEach(add);
  for (const m of html.matchAll(/url\(\s*['"]?([^'")]+)['"]?\s*\)/g)) add(m[1]);
  refs.delete('');
  return [...refs];
}

// What the Dockerfile does to the pages that still have localhost links.
const built = (file) =>
  readFileSync(join(ROOT, file), 'utf8').replaceAll('http://localhost:8081', APP_URL);

for (const page of PAGES) {
  const html = built(page.file);
  if (html.includes('localhost')) fail(`${page.name}: still has a localhost URL after the build sed`);
  const buttons = [...html.matchAll(/(?:href="|SIGNUP_URL = ")(https:\/\/app\.easykharcha\.com\/signup[^"]*)/g)];
  if (buttons.length === 0) fail(`${page.name}: no sign-up link to ${APP_URL}`);
  for (const [, url] of buttons) {
    if (!url.endsWith(`?v=${page.tag}`)) fail(`${page.name}: sign-up link ${url} is not tagged ?v=${page.tag}`);
  }
  if (!html.includes(`${APP_URL}/login`)) fail(`${page.name}: no log-in link to ${APP_URL}/login`);
  if (!/privacy/.test(html)) fail(`${page.name}: no privacy link`);
}

const home = readFileSync(join(ROOT, 'landing/index.html'), 'utf8');
for (const needle of [
  'rel="icon" type="image/png" sizes="32x32" href="/assets/favicon-32.png"',
  'rel="icon" type="image/png" sizes="48x48" href="/assets/favicon-48.png"',
  'property="og:title"',
  'property="og:description"',
  'property="og:image"',
  'property="og:url" content="https://easykharcha.com/"',
]) {
  if (!home.includes(needle)) fail(`home: head is missing ${needle}`);
}
if (/\/b\/img\//.test(home)) fail('home: still refers to /b/img/');

// The nginx noindex rule covers /b/ and not /.
const conf = readFileSync(join(ROOT, 'landing/default.conf.template'), 'utf8');
const rule = conf.match(/~\^(\/b\(\/\|\$\|\\\?\)) "noindex"/);
if (!rule) fail('nginx: the /b/ noindex rule is missing');
else {
  const re = new RegExp('^/b(/|$|\\?)');
  if (!re.test('/b/') || !re.test('/b') || re.test('/') || re.test('/img/new-order.jpg')) {
    fail('nginx: the noindex pattern does not cover /b/ only');
  }
}

const server = startLandingServer(PORT);
const base = `http://127.0.0.1:${PORT}`;
const shots = join(mkdtempSync(join(tmpdir(), 'landing_check-')), 'shots');
mkdirSync(shots);
let browser;
try {
  for (const page of PAGES) {
    const home200 = await fetch(base + page.url);
    if (home200.status !== 200) fail(`${page.name}: ${page.url} answered ${home200.status}`);
    const html = readFileSync(join(ROOT, page.file), 'utf8');
    for (const ref of localRefs(html, page.url)) {
      const response = await fetch(base + ref);
      if (response.status !== 200) fail(`${page.name}: ${ref} answered ${response.status}`);
    }
  }

  browser = await puppeteer.launch({ executablePath: chromePath(), headless: 'new', args: ['--no-sandbox'] });
  for (const page of PAGES) {
    for (const [label, width, height] of [['375', 375, 800], ['1366', 1366, 768]]) {
      const tab = await browser.newPage();
      await tab.setViewport({ width, height });
      await tab.goto(base + page.url, { waitUntil: 'networkidle2', timeout: 30000 }).catch(() => {});
      const info = await tab.evaluate(() => ({
        overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
        broken: [...document.images].filter((i) => i.complete && i.naturalWidth === 0).map((i) => i.src),
      }));
      if (info.overflow) fail(`${page.name} @${label}px: sideways scroll`);
      for (const src of info.broken) fail(`${page.name} @${label}px: image did not load: ${src}`);
      await tab.screenshot({ path: join(shots, `${page.name}-${label}.png`), fullPage: false });
      await tab.close();
    }
  }
} finally {
  await browser?.close();
  server.close();
}

if (failures.length) {
  console.error('check_landing FAILED:\n' + failures.map((f) => `  - ${f}`).join('\n'));
  process.exit(1);
}
console.log(`check_landing ok (screenshots: ${shots})`);
