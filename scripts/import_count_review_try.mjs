#!/usr/bin/env node
/**
 * Dev helper (Step SC-7): walks the Import stock count REVIEW in a real browser at 390px with NO AI
 * cost. Needs the backend (:8000) with AI_FAKE=true and the Expo web app (:8081) running. Signs up a
 * fresh owner, gives them the stock items the canned `match_sheet` reading is matched against, reads
 * that sheet through the API (the upload may name a fixture; the screen's own upload does not), then
 * opens the app: it resumes the import from the device, so the review is what the screen shows.
 *
 * Covers: the summary strip, a check match accepted, "Sprite (Bottle)" kept apart from
 * "Sprite (Canned)" (added as a new item through the sheet), Tea powder in ml (unit mismatch, fixed),
 * a needs-pack-size line fixed with a size, a listed-twice line resolved, an unusual quantity ticked,
 * Continue -> "Review done"; a Manager sees "Ask the owner to add this"; a business with no stock
 * items sees "All N items are new" and the add-all sheet; then, with API responses mocked in the
 * browser, the Part 1 states that were never rendered (taking too long, too big, too many rows,
 * daily limit, the four not-readable reasons). Screenshots go to docs/screens/step84/.
 *
 * Run with:  node scripts/import_count_review_try.mjs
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
const SHOTS = path.join(ROOT, 'docs', 'screens', 'step84');
const WORK = path.join(os.tmpdir(), `ek-count-review-${Date.now()}`);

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

const CORS = {
  'access-control-allow-origin': '*',
  'access-control-allow-headers': '*',
  'access-control-allow-methods': '*',
};

/** Answers the import API from the browser with canned JSON (no backend change). */
async function mockImportApi(page, handlers) {
  await page.setRequestInterception(true);
  page.on('request', (request) => {
    const url = request.url();
    if (!url.includes('/stock-count-imports/')) return request.continue();
    if (request.method() === 'OPTIONS') return request.respond({ status: 204, headers: CORS });
    const key = `${request.method()} ${/\/stock-count-imports\/\d+\//.test(url) ? 'one' : 'list'}`;
    const handler = handlers[key];
    if (!handler) return request.continue();
    const { status, body } = handler();
    return request.respond({
      status,
      headers: { ...CORS, 'content-type': 'application/json' },
      body: body === null ? '' : JSON.stringify(body),
    });
  });
}

async function main() {
  mkdirSync(SHOTS, { recursive: true });
  mkdirSync(WORK, { recursive: true });
  const owner = await newOwner('Review Try', [
    { name: 'Chicken Tikka', unit: 'kg' },
    { name: 'Sprite (Canned)', unit: 'piece' },
    { name: 'Water (1L)', unit: 'piece' },
    { name: 'Fast up (Orange)', unit: 'piece' },
    { name: 'Tea Powder', unit: 'g' },
    { name: 'Sugar', unit: 'kg' },
    { name: 'Salt', unit: 'kg' },
    { name: 'Unmentioned Thing', unit: 'piece' },
  ]);
  const managerMobile = '8' + String(Math.floor(Math.random() * 1e9)).padStart(9, '0');
  const managerSecret = `Kharcha${Math.floor(Math.random() * 9000 + 1000)}!`;
  await api('POST', `/businesses/${owner.businessId}/team/`, { name: 'Review Manager', mobile: managerMobile, role: 'manager', secret: managerSecret }, owner.access);
  const manager = await api('POST', '/auth/login/', { mobile: managerMobile, secret: managerSecret });
  console.log(`Signed up an owner (business ${owner.businessId}) with 8 stock items and a Manager.`);

  const browser = await puppeteer.launch({ executablePath: findChrome(), headless: true });
  try {
    const page = await browser.newPage();
    await page.setViewport({ width: 390, height: 844 });

    // --- the review ---
    const imp = await uploadSheet(owner.businessId, owner.access, 'match_sheet');
    await openImport(page, owner.access, owner.refresh, owner.businessId, imp.id);
    await waitForText(page, 'Check your sheet', 120_000);
    await sleep(1500);
    let body = await text(page);
    expect(body.includes('Lines read') && body.includes('To check') && body.includes('Needs quantity'), 'the summary strip is shown');
    expect(/\d+ lines? need attention/.test(body), 'the bottom bar says how many lines need attention');
    expect(/items? (is|are) not on this sheet/.test(body) && body.includes('never saved as zero'), 'the not-on-this-sheet banner is shown');
    expect(!/\bAI\b|Claude|Anthropic/.test(body) && !body.includes('Show review'), 'no vendor, "AI" or prototype wording');
    await shot(page, '01-review-top');

    await clickText(page, 'To check');
    await sleep(500);
    await shot(page, '02-filter-to-check');
    await clickText(page, 'All');

    // a check match accepted
    await clickIn(page, 'Chiken Tika', 'Yes');
    await clickIn(page, 'Tika Chkn', 'Yes');
    body = await text(page);
    expect(body.includes('Matched to Chicken Tikka'), 'a check match is accepted with Yes');
    await shot(page, '03-check-match-accepted');

    // Sprite (Bottle) stays apart from Sprite (Canned): different-variant warning, then a new item
    body = await text(page);
    expect(body.includes('The size or type on the sheet is different'), '"Sprite (Bottle)" is flagged as a different variant, not accepted');
    await clickIn(page, 'Sprite (Bottle)', 'Add as new item');
    await waitForText(page, 'Add a new item');
    await shot(page, '04-add-new-sheet');
    await clickText(page, 'Use this item');
    await sleep(1500);
    body = await text(page);
    expect(body.includes('New item: Sprite (Bottle) (piece)'), 'Sprite (Bottle) becomes its own new item through the sheet');

    // Zorbian Dust: new item too; Water (0.5L): skipped
    await clickIn(page, 'Zorbian Dust', 'Add as new item');
    await waitForText(page, 'Add a new item');
    await clickText(page, 'Use this item');
    await sleep(1500);
    await clickIn(page, 'Water (0.5L)', 'Change');
    await waitForText(page, 'Which of your stock items is this?');
    await shot(page, '04b-pick-sheet');
    expect((await text(page)).includes('Closest matches') && (await text(page)).includes('Skip this line'), 'the pick sheet lists the closest matches, all items, and Skip this line');
    await clickText(page, 'Skip this line');
    await sleep(1300);
    body = await text(page);
    expect(body.includes('Skipped. This line will not be counted.'), 'a line can be skipped');

    // Tea powder in ml: unit mismatch, fixed with the g chip
    body = await text(page);
    expect(body.includes('You wrote ml but this item is counted in g'), 'Tea powder in ml shows the unit mismatch');
    await shot(page, '05-unit-mismatch');
    await clickIn(page, 'Tea powder', 'g');
    body = await text(page);
    expect(!body.includes('You wrote ml but this item is counted in g'), 'choosing g fixes the mismatch');

    // Salt in pieces: needs a pack size
    expect(body.includes('= how many g?'), 'Salt in pieces asks "1 piece = how many g?"');
    await shot(page, '06-needs-pack-size');
    const [packInput] = await page.$$(`::-p-xpath(//*[contains(text(),"how many")]/following::input[1])`);
    await packInput.scrollIntoView();
    await packInput.click();
    await packInput.type('500');
    await sleep(1500);
    body = await text(page);
    expect(!body.includes('= how many g?'), 'a pack size of 500 fixes the Salt line');

    // listed twice (Sugar, and Chicken Tikka)
    expect(body.includes('This item is on the sheet twice.'), 'an item on two lines is flagged listed twice');
    await clickIn(page, 'Sugar', 'Add them together', 0);
    await clickIn(page, 'Chiken Tika', 'Keep the last one', 0);
    await shot(page, '07-listed-twice');

    // unusual quantity: 900 kg of sugar
    await typeIn(page, 'Sugar', '900', 0);
    body = await text(page);
    expect(body.includes('Check this: 900'), 'an unusual quantity asks "Check this: 900 kg"');
    await shot(page, '08-unusual');
    await clickIn(page, 'Sugar', 'This is right', 0);

    body = await text(page);
    const bar = body.match(/\d+ lines? needs? attention|Continue/g) ?? [];
    await shot(page, '09-ready-to-continue');
    expect(bar.includes('Continue'), `nothing blocks any more: the bar says Continue (saw ${bar.join(', ')})`);
    await clickText(page, 'Continue');
    await waitForText(page, 'Review done');
    await shot(page, '10-review-done');
    expect(true, 'Continue goes to the "Review done" placeholder');

    // --- a Manager is told to ask the owner ---
    const imp2 = await uploadSheet(owner.businessId, owner.access, 'match_sheet');
    await openImport(page, manager.access, manager.refresh, owner.businessId, imp2.id);
    await waitForText(page, 'Check your sheet', 120_000);
    await sleep(1500);
    body = await text(page);
    expect(body.includes('Ask the owner to add this'), 'a Manager sees "Ask the owner to add this"');
    expect(!body.includes('Add as new item'), 'a Manager is not offered "Add as new item"');
    await shot(page, '11-manager-ask-owner');

    // --- no stock items yet: "All N items are new" ---
    const empty = await newOwner('Empty Try', []);
    const imp3 = await uploadSheet(empty.businessId, empty.access, 'fomo_sheet');
    await openImport(page, empty.access, empty.refresh, empty.businessId, imp3.id);
    await waitForText(page, 'items are new', 120_000);
    body = await text(page);
    expect(/All \d+ items are new/.test(body), `a business with no stock items sees "${body.match(/All \d+ items are new/)?.[0]}"`);
    await shot(page, '12-all-new');
    await clickText(page, body.match(/Add all \d+ new items/)[0]);
    await waitForText(page, 'Add these new items?');
    await shot(page, '13-add-all-sheet');
    await clickText(page, 'Add them');
    await sleep(2000);
    body = await text(page);
    expect(body.includes('New item:'), 'Add all marks every line as a new item');
    await shot(page, '14-all-added');

    // --- the Part 1 states, with the API mocked in the browser ---
    const ownerPage = await browser.newPage();
    await ownerPage.setViewport({ width: 390, height: 844 });
    let reply = null;
    await mockImportApi(ownerPage, {
      'POST list': () => reply,
      'GET one': () =>
        reply
          ? { status: 200, body: reply.body }
          : { status: 404, body: { error: { code: 'not_found', message: 'Not found.' } } },
      'DELETE one': () => ({ status: 204, body: null }),
    });
    await signIn(ownerPage, owner.access, owner.refresh, '/import-count?returnTo=counts');
    await waitForText(ownerPage, 'Photo of a sheet', 120_000);

    async function uploadPhoto() {
      await clickText(ownerPage, 'Photo of a sheet');
      await waitForText(ownerPage, 'Choose photo');
      const [chooser] = await Promise.all([ownerPage.waitForFileChooser(), clickText(ownerPage, 'Choose photo')]);
      await chooser.accept([SAMPLE]);
      await waitForText(ownerPage, 'Use this photo');
      await clickText(ownerPage, 'Use this photo');
    }
    async function uploadFile() {
      const file = path.join(WORK, 'list.xlsx');
      writeFileSync(file, 'x');
      await clickText(ownerPage, 'Excel or CSV file');
      await waitForText(ownerPage, 'Choose file');
      const [chooser] = await Promise.all([ownerPage.waitForFileChooser(), clickText(ownerPage, 'Choose file')]);
      await chooser.accept([file]);
    }
    async function backToChoice() {
      await ownerPage.goto(`${APP}/import-count?returnTo=counts`, { waitUntil: 'domcontentloaded' });
      await waitForText(ownerPage, 'Photo of a sheet', 120_000);
    }
    const failed = (code, reason = '') => ({
      status: 202,
      body: { id: 999, source: 'photo', status: 'failed', error_code: code, error_reason: reason, created_at: new Date().toISOString() },
    });

    reply = { status: 400, body: { error: { code: 'TOO_BIG', message: 'too big' } } };
    await uploadPhoto();
    await waitForText(ownerPage, 'This photo is too big');
    await shot(ownerPage, '20-too-big');
    expect(true, 'the server "too big" answer shows the too-big screen');

    await backToChoice();
    reply = { status: 400, body: { error: { code: 'TOO_MANY_ROWS', message: 'rows' } } };
    await uploadFile();
    await waitForText(ownerPage, 'This file has too many rows');
    await shot(ownerPage, '21-too-many-rows');
    expect(true, 'too many rows shows its screen');

    await backToChoice();
    reply = failed('DAILY_LIMIT');
    await uploadPhoto();
    await waitForText(ownerPage, 'You have reached today');
    await shot(ownerPage, '22-daily-limit');
    expect((await text(ownerPage)).includes('enter the count by hand or try tomorrow'), 'the daily limit screen is shown');

    for (const reason of ['blurred', 'cropped', 'not_a_sheet', 'nothing_found']) {
      await backToChoice();
      reply = failed('NOT_READABLE', reason);
      await uploadPhoto();
      await waitForText(ownerPage, 'We could not read this sheet');
      expect((await text(ownerPage)).includes('Retake photo'), `not readable (${reason}) has its own tip and "Retake photo"`);
      await shot(ownerPage, `23-not-readable-${reason}`);
    }

    await backToChoice();
    reply = {
      status: 202,
      body: {
        id: 998,
        source: 'photo',
        status: 'reading',
        error_code: '',
        error_reason: '',
        created_at: new Date(Date.now() - 4 * 60_000).toISOString(),
      },
    };
    await uploadPhoto();
    await waitForText(ownerPage, 'This is taking too long.');
    await shot(ownerPage, '24-taking-too-long');
    expect((await text(ownerPage)).includes('Try again'), 'after 3 minutes: "This is taking too long" with Try again');

    console.log('Done. The review and the Part 1 states ran in the browser.');
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err.message);
  process.exitCode = 1;
});
