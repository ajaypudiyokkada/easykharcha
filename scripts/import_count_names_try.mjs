#!/usr/bin/env node
/**
 * Dev helper (Step 87): the review's corrected names, "Written on the sheet", the Edit name sheet,
 * the pick sheet's "Type a different name", and the Remember default, in a real browser at 390px with
 * NO AI cost. Needs the backend (:8000) with AI_FAKE=true and the Expo web app (:8081) running.
 * Reads the canned `name_sheet` for a business with Chicken, Chicken Wings, Tomato and Sprite (Canned).
 * Screenshots go to docs/screens/step87/.
 *
 * Run with:  node scripts/import_count_names_try.mjs
 */

import { existsSync, mkdirSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer-core';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const APP = process.env.APP_URL ?? 'http://localhost:8081';
const API = process.env.API_URL ?? 'http://127.0.0.1:8000/api/v1';
const SAMPLE = path.join(ROOT, 'docs', 'images', 'ek_logo_icon.png');
const SHOTS = path.join(ROOT, 'docs', 'screens', 'step87');
const WORK = path.join(os.tmpdir(), `ek-count-names-${Date.now()}`);

function findChrome() {
  const found = [
    'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
    'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
    'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  ].find((p) => existsSync(p));
  const chosen = process.env.CHROME_PATH ?? found;
  if (!chosen) throw new Error('No Chrome or Edge found; set CHROME_PATH.');
  return chosen;
}

async function api(method, route, body, token) {
  const response = await fetch(`${API}${route}`, {
    method,
    headers: {
      'Content-Type': 'application/json',
      Origin: 'http://localhost:8081',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(`${method} ${route} -> ${response.status} ${JSON.stringify(data)}`);
  return data;
}

/** Reads a canned sheet through the API (the screen cannot name a fixture). */
async function uploadSheet(businessId, token, fixture) {
  const form = new FormData();
  form.append('fixture', fixture);
  form.append('file', new Blob([await (await import('node:fs/promises')).readFile(SAMPLE)], { type: 'image/png' }), 'sheet.png');
  const response = await fetch(`${API}/businesses/${businessId}/stock-count-imports/`, {
    method: 'POST',
    headers: { Origin: 'http://localhost:8081', Authorization: `Bearer ${token}` },
    body: form,
  });
  const data = await response.json();
  if (!response.ok || data.status !== 'ready') throw new Error(`upload ${fixture} -> ${response.status} ${JSON.stringify(data)}`);
  return data;
}

function expect(ok, message) {
  if (!ok) {
    console.error(`NOT AS EXPECTED: ${message}`);
    process.exitCode = 1;
    throw new Error(message);
  }
  console.log(`OK - ${message}`);
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const text = (page) => page.evaluate(() => document.body.innerText);

async function waitForText(page, wanted, timeout = 60_000) {
  try {
    await page.waitForFunction((t) => document.body.innerText.includes(t), { timeout }, wanted);
  } catch {
    const seen = (await text(page)).replace(/\s+/g, ' ').slice(0, 400);
    throw new Error(`Never saw "${wanted}" at ${page.url()}. The page said: ${seen}`);
  }
}

async function clickText(page, label) {
  const deadline = Date.now() + 30_000;
  while (Date.now() < deadline) {
    const handles = await page.$$(`::-p-xpath(//*[normalize-space(text())="${label}"])`);
    for (const handle of handles) {
      if (await handle.isVisible()) {
        await handle.scrollIntoView();
        await handle.click();
        return;
      }
    }
    await sleep(250);
  }
  throw new Error(`No visible "${label}" to click at ${page.url()}`);
}

/** Marks the first button text / input inside the card whose heading is `name` (nth such card). */
async function markIn(page, name, nth, kind, label) {
  const found = await page.evaluate(
    (cardName, n, what, wanted) => {
      document.querySelectorAll('[data-try]').forEach((el) => el.removeAttribute('data-try'));
      const visible = (el) => el.getClientRects().length > 0;
      const names = [...document.querySelectorAll('div,span')].filter(
        (el) => el.children.length === 0 && el.textContent.trim() === cardName && visible(el),
      );
      const start = names[n];
      if (!start) return false;
      let node = start.parentElement;
      for (let i = 0; i < 10 && node; i += 1) {
        const target =
          what === 'input'
            ? [...node.querySelectorAll('input')].find(visible)
            : [...node.querySelectorAll('div,span')].find(
                (el) => el.children.length === 0 && el.textContent.trim() === wanted && visible(el),
              );
        if (target) {
          target.setAttribute('data-try', '1');
          return true;
        }
        node = node.parentElement;
      }
      return false;
    },
    name,
    nth,
    kind,
    label,
  );
  if (!found) throw new Error(`Could not find ${kind} ${label ?? ''} in the card of "${name}"`);
}

async function clickIn(page, name, label, nth = 0) {
  await markIn(page, name, nth, 'text', label);
  const handle = await page.$('[data-try="1"]');
  await handle.scrollIntoView();
  await handle.click();
  await sleep(1300);
}

async function typeIn(page, name, value, nth = 0) {
  await markIn(page, name, nth, 'input');
  const handle = await page.$('[data-try="1"]');
  await handle.scrollIntoView();
  await handle.click({ clickCount: 3 });
  await page.keyboard.press('Backspace');
  await handle.type(value);
  await sleep(1300);
}

async function shot(page, name) {
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`) });
}

async function signIn(page, access, refresh, route) {
  await page.goto(`${APP}/`, { waitUntil: 'domcontentloaded', timeout: 120_000 });
  await page.evaluate(
    (a, r) => {
      localStorage.setItem('easykharcha.access', a);
      localStorage.setItem('easykharcha.refresh', r);
    },
    access,
    refresh,
  );
  await page.goto(`${APP}${route}`, { waitUntil: 'domcontentloaded', timeout: 120_000 });
}

/** Points the app at an in-flight import and opens the import route (it resumes from the device). */
async function openImport(page, access, refresh, businessId, importId) {
  await signIn(page, access, refresh, '/');
  await page.evaluate(
    (b, i) => {
      localStorage.setItem(`easykharcha.count_import.${b}`, String(i));
      localStorage.removeItem(`easykharcha.count_review.${i}`);
    },
    businessId,
    importId,
  );
  await page.goto(`${APP}/import-count?returnTo=counts`, { waitUntil: 'domcontentloaded', timeout: 120_000 });
}

async function newOwner(label, items) {
  const mobile = '9' + String(Math.floor(Math.random() * 1e9)).padStart(9, '0');
  const password = `Kharcha${Math.floor(Math.random() * 9000 + 1000)}!`;
  await api('POST', '/auth/signup/', { name: label, business_name: `${label} Biz`, mobile, password, consent: true });
  const { access, refresh } = await api('POST', '/auth/login/', { mobile, secret: password });
  const me = await api('GET', '/me/', null, access);
  const businessId = me.businesses[0].id;
  await api('PATCH', `/businesses/${businessId}/`, { business_type: 'cloud_kitchen', city: 'Pune' }, access).catch(() => {});
  if (items.length) await api('POST', `/businesses/${businessId}/stock-items/bulk/`, { items }, access);
  return { access, refresh, businessId };
}


async function main() {
  mkdirSync(SHOTS, { recursive: true });
  const owner = await newOwner('Names Try', [
    { name: 'Chicken', unit: 'kg' },
    { name: 'Chicken Wings', unit: 'kg' },
    { name: 'Tomato', unit: 'kg' },
    { name: 'Sprite (Canned)', unit: 'piece' },
  ]);
  const browser = await puppeteer.launch({ executablePath: findChrome(), headless: true });
  try {
    const page = await browser.newPage();
    await page.setViewport({ width: 390, height: 844 });
    const imp = await uploadSheet(owner.businessId, owner.access, 'name_sheet');
    await openImport(page, owner.access, owner.refresh, owner.businessId, imp.id);
    await waitForText(page, 'Check your sheet', 120_000);
    await sleep(1800);
    let body = await text(page);

    expect(body.includes('Chicken Tikka') && body.includes('Written on the sheet: Chiken Tika'), 'the card shows the corrected name with "Written on the sheet: Chiken Tika"');
    expect(!/Looks like Chicken(?! Wings)/.test(body), '"Chiken Tika" is not offered "Looks like Chicken"');
    await shot(page, '01-corrected-name');

    // a close match: Remember starts ticked; a weak one starts off
    expect(body.includes('Looks like Chicken Wings'), '"Chiken wigns" looks like Chicken Wings');
    const ticks = await page.evaluate(() =>
      [...document.querySelectorAll('[role="checkbox"]')].map((el) => String(Boolean(el.querySelector('svg')))),
    );
    expect(ticks.includes('true') && ticks.includes('false'), `Remember is ticked for a close match and off for a weak one (${ticks.join(',')})`);
    await shot(page, '02-remember-defaults');
    await clickIn(page, 'Chiken wigns', 'Yes');
    body = await text(page);
    expect(body.includes('Matched to Chicken Wings'), 'Yes on a close match accepts it');
    await shot(page, '03-yes-close-match');

    // Edit name: a weak match corrected to an exact item
    await clickIn(page, 'Chickn Wn', 'Edit name');
    await waitForText(page, 'Correct the name that was read');
    await shot(page, '04-edit-name-sheet');
    const [nameInput] = await page.$$('input[aria-label="Name"]');
    await nameInput.click({ clickCount: 3 });
    await page.keyboard.press('Backspace');
    await nameInput.type('Tomato');
    await clickText(page, 'Use this name');
    await sleep(2200);
    body = await text(page);
    expect(body.includes('Matched to Tomato') && body.includes('Written on the sheet: Chickn Wn'), 'an edited name is matched again and the card follows it');
    await shot(page, '05-edited-and-matched');

    // Edit name on a part-only line: it stays a new item, with the edited name
    await clickIn(page, 'Chicken Tikka', 'Edit name');
    await waitForText(page, 'Correct the name that was read');
    const [again] = await page.$$('input[aria-label="Name"]');
    await again.click({ clickCount: 3 });
    await page.keyboard.press('Backspace');
    await again.type('Chicken Tikka Masala');
    await clickText(page, 'Use this name');
    await sleep(2200);
    await clickIn(page, 'Chicken Tikka Masala', 'Add as new item');
    await waitForText(page, 'Add a new item');
    const nameValue = await page.$eval('input[aria-label="Item name"]', (el) => el.value);
    expect(nameValue === 'Chicken Tikka Masala', `the new item sheet starts with the edited name (${nameValue})`);
    await shot(page, '06-new-item-edited-name');
    await clickText(page, 'Cancel');

    // the pick sheet's shortcut
    await clickIn(page, 'Sprite (Bottle)', 'Pick an item');
    await waitForText(page, 'Which of your stock items is this?');
    await shot(page, '07-pick-type-different-name');
    expect((await text(page)).includes('Type a different name'), 'the pick sheet has "Type a different name"');
    await clickText(page, 'Type a different name');
    await waitForText(page, 'Correct the name that was read');
    expect(true, '"Type a different name" opens the Edit name sheet');
    console.log('Done. Corrected names, Edit name and the pick shortcut ran in the browser.');
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
