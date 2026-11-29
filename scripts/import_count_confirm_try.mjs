#!/usr/bin/env node
/**
 * Dev helper (Step SC-8): walks the Import stock count confirm steps in a real browser at 390px with
 * NO AI cost. Needs the backend (:8000) with AI_FAKE=true and the Expo web app (:8081) running.
 *
 * Covers: photo import to success from Counts (date warning for an old sheet date, Today chip, confirm,
 * success, View count, photo thumbnail and viewer, history chips); the same from the onboarding
 * Starting stock step ending with onboarding complete; a forced network failure on confirm (mocked)
 * then Try again with the SAME key ending with exactly ONE count; COUNT_EXISTS block; a duplicate sheet
 * needing Add anyway; a refused (422) line marked in the review; photo removed / file-import states
 * (count detail mocked); a manual count still works. The review itself was covered in SC-7, so the
 * owner's decisions are written to the device the way the review writes them (the screen reads them).
 * Screenshots go to docs/screens/step85/.
 *
 * Run with:  node scripts/import_count_confirm_try.mjs
 */

import { existsSync, mkdirSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer-core';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const APP = process.env.APP_URL ?? 'http://localhost:8081';
const API = process.env.API_URL ?? 'http://127.0.0.1:8000/api/v1';
const SAMPLE = path.join(ROOT, 'docs', 'images', 'ek_logo_icon.png');
const SHOTS = path.join(ROOT, 'docs', 'screens', 'step85');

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

async function uploadSheet(businessId, token, fixture) {
  const form = new FormData();
  form.append('fixture', fixture);
  form.append('file', new Blob([await readFile(SAMPLE)], { type: 'image/png' }), 'sheet.png');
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
    const seen = (await text(page)).replace(/\s+/g, ' ').slice(0, 500);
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

async function clickStarts(page, prefix) {
  const deadline = Date.now() + 30_000;
  while (Date.now() < deadline) {
    const handles = await page.$$(`::-p-xpath(//*[starts-with(normalize-space(text()),"${prefix}")])`);
    for (const handle of handles) {
      if (await handle.isVisible()) {
        await handle.scrollIntoView();
        await handle.click();
        return;
      }
    }
    await sleep(250);
  }
  throw new Error(`No visible "${prefix}…" to click at ${page.url()}`);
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

/** Writes the owner's review decisions the way the review screen keeps them on the device: the chosen
 * lines become new items (or an existing item), every other line is skipped. */
async function writeReview(page, importId, lines, picks) {
  const choices = {};
  for (const line of lines) {
    const pick = picks[line.name_as_written];
    choices[line.line_id] = pick ?? { decision: 'skip' };
  }
  await page.evaluate(
    (id, state) => localStorage.setItem(`easykharcha.count_review.${id}`, JSON.stringify(state)),
    importId,
    { choices, listedTwice: {} },
  );
}

const newItem = (name, unit) => ({ decision: 'new_item', newItem: { name, unit, category: null } });

/** Photo import from the Import screen, as the owner does it (the canned reading is the default one). */
async function photoImport(page) {
  await clickText(page, 'Photo of a sheet');
  await waitForText(page, 'Choose photo');
  const [chooser] = await Promise.all([page.waitForFileChooser(), clickText(page, 'Choose photo')]);
  await chooser.accept([SAMPLE]);
  await waitForText(page, 'Use this photo');
  await clickText(page, 'Use this photo');
  await waitForText(page, 'Check your sheet', 120_000);
}

async function linesOfCurrentImport(page, businessId, token) {
  const importId = Number(await page.evaluate((b) => localStorage.getItem(`easykharcha.count_import.${b}`), businessId));
  const imp = await api('GET', `/businesses/${businessId}/stock-count-imports/${importId}/`, null, token);
  return { importId, lines: imp.draft.lines };
}

/** An earlier count made through the API (an import dated yesterday), so the owner's next count is not
 * their first one: no "Starting stock" framing, and the Opening / Closing chooser is shown. */
async function seedEarlierCount(businessId, token) {
  const seed = await uploadSheet(businessId, token, 'mostly_new');
  const parts = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date(Date.now() - 864e5));
  const lines = seed.draft.lines.map((line) =>
    line.name_as_written === 'Dragon Fruit'
      ? { line_id: line.line_id, decision: 'new_item', new_item: { name: 'Dragon Fruit', unit: 'kg', category: null } }
      : { line_id: line.line_id, decision: 'skip' },
  );
  await api(
    'POST',
    `/businesses/${businessId}/stock-count-imports/${seed.id}/confirm/`,
    { idempotency_key: `seed-${Date.now()}`, count_date: parts, count_type: 'opening', lines, listed_twice: [] },
    token,
  );
}

const PICKS = {
  Onion: newItem('Onion', 'kg'),
  Tomato: newItem('Tomato', 'kg'),
  Eggs: newItem('Eggs', 'tray'),
};

async function main() {
  mkdirSync(SHOTS, { recursive: true });
  const browser = await puppeteer.launch({ executablePath: findChrome(), headless: true });
  try {
    // ===== 1. Photo import to success from Counts =====
    const owner = await newOwner('Confirm Try', [{ name: 'Salt', unit: 'kg' }]);
    await seedEarlierCount(owner.businessId, owner.access);
    const page = await browser.newPage();
    await page.setViewport({ width: 390, height: 844 });
    await signIn(page, owner.access, owner.refresh, '/counts');
    await waitForText(page, 'Import count', 120_000);
    await clickText(page, 'Import count');
    await waitForText(page, 'Photo of a sheet');
    await photoImport(page);
    const first = await linesOfCurrentImport(page, owner.businessId, owner.access);
    await writeReview(page, first.importId, first.lines, PICKS);
    await page.goto(`${APP}/import-count?returnTo=counts`, { waitUntil: 'domcontentloaded' });
    await waitForText(page, 'Check your sheet', 120_000);
    await sleep(2500);
    await shot(page, '01-review-ready');
    await clickText(page, 'Continue');
    await waitForText(page, 'Count details');
    await sleep(1500);
    let body = await text(page);
    expect(body.includes('This count is more than 7 days old'), 'an old sheet date shows the "more than 7 days old" note');
    expect(body.includes('Count date') && body.includes('Opening') && body.includes('Closing'), 'the date and the Opening / Closing chooser are shown');
    expect(!/\bAI\b|Claude|Anthropic/.test(body) && !body.includes('Show success'), 'no vendor, "AI" or prototype wording');
    await shot(page, '02-details-old-date');
    await clickText(page, 'Today');
    await clickText(page, 'Opening');
    await sleep(1500);
    expect(!(await text(page)).includes('more than 7 days old'), 'choosing Today removes the old-date note');
    await shot(page, '03-details-today');
    await clickText(page, 'Continue');
    await waitForText(page, 'Save this count?');
    body = await text(page);
    expect(body.includes('Items in this count') && body.includes('New items to add'), 'the confirm screen shows the summary');
    expect(body.includes('Skipped lines') && body.includes('partly saved'), 'skipped lines show the partly-saved note');
    expect(/Not on this sheet\s+\d+ uncounted/.test(body) || body.includes('uncounted'), 'items not on the sheet stay uncounted');
    await shot(page, '04-confirm');
    await clickStarts(page, 'Save count for');
    await waitForText(page, 'Count saved', 60_000);
    body = await text(page);
    expect(body.includes('Imported from a sheet') && body.includes('Counted items') && body.includes('New items added'), 'success shows the imported badge and numbers');
    await shot(page, '05-success');
    const history1 = await api('GET', `/businesses/${owner.businessId}/counts/history/`, null, owner.access);
    expect(history1.length === 2 && history1[0].source === 'imported' && history1[0].partly_saved, 'exactly one new imported, partly saved count exists (plus the earlier one)');
    await clickText(page, 'View count');
    await waitForText(page, 'Your sheet photo');
    await sleep(1500);
    body = await text(page);
    expect(body.includes('Imported from a sheet') && body.includes('Partly saved') && body.includes('Items not counted'), 'the count detail shows source, partly saved and items not counted');
    await shot(page, '06-detail-photo');
    const thumb = await page.$('img[alt="Photo of the imported sheet"]');
    expect(Boolean(thumb), 'the sheet photo thumbnail is shown');
    await thumb.click();
    await sleep(1200);
    expect(Boolean(await page.$('img[alt="Photo of the imported sheet"]')), 'the photo viewer opens');
    await shot(page, '07-photo-viewer');
    await clickText(page, 'Close');
    await page.goto(`${APP}/counts`, { waitUntil: 'domcontentloaded' });
    await waitForText(page, 'Imported');
    body = await text(page);
    expect(body.includes('Imported') && body.includes('Photo'), 'the counts history shows the Imported chip and the photo indicator');
    await shot(page, '08-history');

    // ===== 2. COUNT_EXISTS block, then a duplicate sheet needing Add anyway =====
    const second = await uploadSheet(owner.businessId, owner.access, 'handwritten_sheet');
    const onion = (await api('GET', `/businesses/${owner.businessId}/stock-items/`, null, owner.access)).find((i) => i.name === 'Onion');
    await page.goto(`${APP}/`, { waitUntil: 'domcontentloaded' });
    await writeReview(page, second.id, second.draft.lines, { Onion: { decision: 'item', stockItemId: onion.id } });
    // The screen's own upload remembers the import on the device; this one came through the API.
    await page.evaluate((b, i) => localStorage.setItem(`easykharcha.count_import.${b}`, String(i)), owner.businessId, second.id);
    await page.goto(`${APP}/import-count-done?importId=${second.id}&returnTo=counts`, { waitUntil: 'domcontentloaded' });
    await waitForText(page, 'Count details', 120_000);
    await clickText(page, 'Today');
    await clickText(page, 'Opening');
    await sleep(1800);
    body = await text(page);
    expect(/A count already exists for .*Pick another date or type\./.test(body), 'a count for that date and type blocks with "A count already exists…"');
    expect(body.includes('View that count'), 'the block links to that count');
    await shot(page, '09-count-exists');
    await clickText(page, 'Closing');
    await sleep(1800);
    expect(!(await text(page)).includes('A count already exists'), 'another type clears the block');
    await clickText(page, 'Continue');
    await waitForText(page, 'Save this count?');
    body = await text(page);
    expect(body.includes('Check before you add it again') && body.includes('Add anyway'), 'a duplicate sheet shows its warning and "Add anyway"');
    expect(body.includes('View earlier count'), 'the warning links to the earlier count');
    await shot(page, '10-duplicate-sheet');
    const saveDisabled = await page.evaluate(() =>
      [...document.querySelectorAll('[role="button"],button')].some(
        (el) => el.textContent.startsWith('Save count for') && el.getAttribute('aria-disabled') === 'true',
      ),
    );
    expect(saveDisabled, 'Save stays disabled until "Add anyway" is ticked');

    // ===== 3. A refused (422) line is marked; then a network failure, then Try again with the SAME key =====
    await page.setRequestInterception(true);
    const refuse = (request) => {
      if (request.method() === 'POST' && request.url().includes('/confirm/')) {
        return request.respond({
          status: 422,
          headers: { 'access-control-allow-origin': '*', 'content-type': 'application/json' },
          body: JSON.stringify({
            error: { code: 'COUNT_VALIDATION_ERROR', message: 'Some lines need fixing.' },
            row_errors: [{ row: 0, line_id: second.draft.lines[0].line_id, field: 'unit', message: 'Choose the unit this was counted in.' }],
          }),
        });
      }
      return request.continue();
    };
    page.on('request', refuse);
    await clickText(page, 'Add anyway');
    await clickStarts(page, 'Save count for');
    await waitForText(page, 'Check your sheet', 60_000);
    await sleep(1500);
    body = await text(page);
    expect(body.includes('Choose the unit this was counted in.') && body.includes('Some lines need fixing'), 'a refused line comes back marked in the review');
    await shot(page, '12-row-error-review');
    page.off('request', refuse);

    const keys = [];
    let aborted = false;
    page.on('request', (request) => {
      if (request.method() === 'POST' && request.url().includes('/confirm/')) {
        try {
          keys.push(JSON.parse(request.postData()).idempotency_key);
        } catch {
          // ignore
        }
        if (!aborted) {
          aborted = true;
          return request.abort('failed');
        }
      }
      return request.continue();
    });
    await page.goto(`${APP}/import-count-done?importId=${second.id}&returnTo=counts`, { waitUntil: 'domcontentloaded' });
    await waitForText(page, 'Count details', 120_000);
    await sleep(1500);
    await clickText(page, 'Continue');
    await waitForText(page, 'Save this count?');
    await clickText(page, 'Add anyway');
    await clickStarts(page, 'Save count for');
    await waitForText(page, "We couldn't save the count");
    body = await text(page);
    expect(body.includes('Nothing was saved. Try again.'), 'a network failure shows "We couldn\'t save the count. Nothing was saved. Try again."');
    await shot(page, '11-save-failed');
    await clickText(page, 'Try again');
    await waitForText(page, 'Count saved', 60_000);
    expect(keys.length === 2 && keys[0] === keys[1], `Try again re-sends the SAME idempotency key (${keys.length} calls)`);
    const history2 = await api('GET', `/businesses/${owner.businessId}/counts/history/`, null, owner.access);
    expect(history2.length === 3, `exactly ONE new count was made by the failed-then-retried save (now ${history2.length} counts)`);
    await page.setRequestInterception(false);

    // ===== 5. Count detail states (the count detail mocked) =====
    const countId = history1[0].id;
    const real = await api('GET', `/businesses/${owner.businessId}/counts/${countId}/`, null, owner.access);
    const detailPage = await browser.newPage();
    await detailPage.setViewport({ width: 390, height: 844 });
    let photoState = 'removed';
    await detailPage.setRequestInterception(true);
    detailPage.on('request', (request) => {
      const url = request.url();
      if (request.method() === 'GET' && url.endsWith(`/counts/${countId}/`)) {
        return request.respond({
          status: 200,
          headers: { 'access-control-allow-origin': '*', 'content-type': 'application/json' },
          body: JSON.stringify({ ...real, photo_state: photoState }),
        });
      }
      return request.continue();
    });
    await signIn(detailPage, owner.access, owner.refresh, `/counts/${countId}`);
    await waitForText(detailPage, 'The photo of this sheet has been removed', 120_000);
    await shot(detailPage, '13-detail-photo-removed');
    expect(true, 'a removed photo shows "The photo of this sheet has been removed"');
    photoState = 'none';
    await detailPage.reload({ waitUntil: 'domcontentloaded' });
    await waitForText(detailPage, 'Imported from a file. The file is not kept.', 60_000);
    await shot(detailPage, '14-detail-excel');
    expect(true, 'an Excel import shows "Imported from a file. The file is not kept."');
    await detailPage.close();

    // ===== 6. The same from the onboarding Starting stock step =====
    const fresh = await newOwner('Onboard Try', []);
    const page2 = await browser.newPage();
    await page2.setViewport({ width: 390, height: 844 });
    await signIn(page2, fresh.access, fresh.refresh, '/count');
    await waitForText(page2, 'Import instead of counting by hand', 120_000);
    await shot(page2, '20-starting-stock');
    await clickText(page2, 'Import instead of counting by hand');
    await waitForText(page2, 'Photo of a sheet');
    await photoImport(page2);
    const onboarding = await linesOfCurrentImport(page2, fresh.businessId, fresh.access);
    await writeReview(page2, onboarding.importId, onboarding.lines, PICKS);
    await page2.goto(`${APP}/import-count?returnTo=count`, { waitUntil: 'domcontentloaded' });
    await waitForText(page2, 'Check your sheet', 120_000);
    await sleep(2500);
    await clickText(page2, 'Continue');
    await waitForText(page2, 'Count details');
    await sleep(1500);
    body = await text(page2);
    expect(body.includes('Starting stock') && !body.includes('Closing'), 'a first count shows "Starting stock" with no Opening / Closing chooser');
    await shot(page2, '21-details-starting');
    await clickText(page2, 'Today');
    await sleep(1200);
    await clickText(page2, 'Continue');
    await waitForText(page2, 'Save this count?');
    await clickStarts(page2, 'Save count for');
    await waitForText(page2, 'Starting stock saved', 60_000);
    body = await text(page2);
    expect(body.includes('Continue to Home') && body.includes('View count'), 'onboarding success has "Continue to Home" and "View count"');
    await shot(page2, '22-onboarding-success');
    await sleep(1500);
    const me = await api('GET', '/me/', null, fresh.access);
    expect(Boolean(me.businesses[0].onboarding_completed_at), 'onboarding is complete after the starting stock import');
    await clickText(page2, 'Continue to Home');
    await sleep(2500);
    expect(!page2.url().includes('/count') || page2.url().includes('/home'), `Continue to Home lands on Home (${page2.url()})`);
    await shot(page2, '23-home-after-onboarding');

    // ===== 7. A manual count still works =====
    const manual = await newOwner('Manual Try', [
      { name: 'Salt', unit: 'kg' },
      { name: 'Sugar', unit: 'kg' },
    ]);
    const page3 = await browser.newPage();
    await page3.setViewport({ width: 390, height: 844 });
    await signIn(page3, manual.access, manual.refresh, '/count');
    await waitForText(page3, 'Starting stock', 120_000);
    await sleep(1500);
    const input = await page3.$('input[aria-label*="Salt"]');
    await input.scrollIntoView();
    await input.click();
    await input.type('4');
    await sleep(500);
    await clickText(page3, 'Save count');
    await waitForText(page3, 'Count saved', 60_000);
    expect(true, 'a manual count still saves');
    await shot(page3, '30-manual-count-saved');

    console.log('Done. The count details, confirm, saving, success, history and photo ran in the browser.');
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
