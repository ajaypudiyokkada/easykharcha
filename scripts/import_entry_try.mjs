#!/usr/bin/env node
/**
 * Dev helper (Step 86): the Import count entry on the count screens, in a real browser (390px, plus
 * 320 and 360 for the "above the fold" checks). Needs the backend (:8000) and the Expo web app (:8081).
 *
 * Covers: Starting stock for an Owner (both cards visible without scrolling, Count manually first);
 * the progress-warning dialog when choosing Import count after counting by hand; a Manager sees only
 * the Import card; the Counts screen has "Import count" as a primary button on top (visible at 320,
 * 360 and 390); a Helper sees no import option; a manual count still works end to end.
 * Screenshots go to docs/screens/step86/.
 *
 * Run with:  node scripts/import_entry_try.mjs
 */

import { existsSync, mkdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer-core';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const APP = process.env.APP_URL ?? 'http://localhost:8081';
const API = process.env.API_URL ?? 'http://127.0.0.1:8000/api/v1';
const SHOTS = path.join(ROOT, 'docs', 'screens', 'step86');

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

async function visibleHandle(page, label) {
  const handles = await page.$$(`::-p-xpath(//*[normalize-space(text())="${label}"])`);
  for (const handle of handles) if (await handle.isVisible()) return handle;
  return null;
}

async function clickText(page, label) {
  const deadline = Date.now() + 30_000;
  while (Date.now() < deadline) {
    const handle = await visibleHandle(page, label);
    if (handle) {
      await handle.scrollIntoView();
      await handle.click();
      return;
    }
    await sleep(250);
  }
  throw new Error(`No visible "${label}" to click at ${page.url()}`);
}

/** Is the element with this exact text fully inside the first screen (no scrolling)? */
async function aboveFold(page, label) {
  const handle = await visibleHandle(page, label);
  if (!handle) return false;
  const box = await handle.boundingBox();
  const height = page.viewport().height;
  return Boolean(box) && box.y >= 0 && box.y + box.height <= height;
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

async function teamMember(owner, name, role) {
  const mobile = '8' + String(Math.floor(Math.random() * 1e9)).padStart(9, '0');
  // A Helper signs in with a PIN, a Manager with a password.
  const secret = role === 'helper' ? '482915' : `Kharcha${Math.floor(Math.random() * 9000 + 1000)}!`;
  await api('POST', `/businesses/${owner.businessId}/team/`, { name, mobile, role, secret }, owner.access);
  return api('POST', '/auth/login/', { mobile, secret });
}

async function main() {
  mkdirSync(SHOTS, { recursive: true });
  const owner = await newOwner('Entry Try', [
    { name: 'Salt', unit: 'kg' },
    { name: 'Sugar', unit: 'kg' },
  ]);
  const manager = await teamMember(owner, 'Entry Manager', 'manager');
  const helper = await teamMember(owner, 'Entry Helper', 'helper');
  const browser = await puppeteer.launch({ executablePath: findChrome(), headless: true });
  try {
    const page = await browser.newPage();
    await page.setViewport({ width: 390, height: 844 });

    // --- Starting stock, Owner ---
    await signIn(page, owner.access, owner.refresh, '/count');
    await waitForText(page, 'Starting stock', 120_000);
    await sleep(1500);
    let body = await text(page);
    expect(body.indexOf('Count manually') !== -1 && body.indexOf('Count manually') < body.indexOf('Import count'), '"Count manually" comes first, then "Import count"');
    expect(body.includes('From a photo of a sheet, or an Excel/CSV file'), 'Import count has its one-line description');
    expect(body.includes('Fastest for a few items'), 'a business with a few items gets the "Fastest for a few items" tag');
    expect(!body.includes('Import instead of counting by hand'), 'the old buried button is gone');
    expect(!/\bAI\b|Claude|Anthropic/.test(body), 'no vendor or "AI" wording');
    for (const width of [320, 360, 390]) {
      await page.setViewport({ width, height: 700 });
      await sleep(600);
      expect((await aboveFold(page, 'Count manually')) && (await aboveFold(page, 'Import count')), `both cards are visible without scrolling at ${width}px`);
    }
    await page.setViewport({ width: 390, height: 844 });
    await sleep(600);
    expect(body.includes('Salt') || (await text(page)).includes('Salt'), 'the item list opens below the cards');
    await shot(page, '01-starting-stock-owner');

    // --- progress warning ---
    const input = await page.$('input[aria-label*="Salt"]');
    await input.scrollIntoView();
    await input.click();
    await input.type('4');
    await sleep(800);
    await page.evaluate(() => window.scrollTo(0, 0));
    await clickText(page, 'Import count');
    await waitForText(page, "You've counted 1 item by hand. Importing will not use them. Continue?");
    expect(true, 'choosing Import count after counting by hand asks before leaving');
    await shot(page, '02-progress-warning');
    await clickText(page, 'Keep counting');
    await sleep(600);
    expect((await text(page)).includes('Salt'), 'Keep counting leaves the count as it was');
    await page.evaluate(() => window.scrollTo(0, 0));
    await clickText(page, 'Import count');
    await waitForText(page, "You've counted");
    await clickText(page, 'Continue');
    await waitForText(page, 'Photo of a sheet');
    expect(page.url().includes('/import-count'), 'Continue opens the import flow');

    // --- Manager ---
    const mPage = await (await browser.createBrowserContext()).newPage();
    await mPage.setViewport({ width: 390, height: 844 });
    await signIn(mPage, manager.access, manager.refresh, '/count');
    await waitForText(mPage, 'Import count', 120_000);
    await sleep(1000);
    body = await text(mPage);
    expect(!body.includes('Count manually') && !body.includes('Save count'), 'a Manager sees only the Import count card');
    await shot(mPage, '03-manager-import-only');

    // --- Counts screen ---
    for (const width of [320, 360, 390]) {
      await page.setViewport({ width, height: 700 });
      await page.goto(`${APP}/counts`, { waitUntil: 'domcontentloaded' });
      await waitForText(page, 'Import count', 120_000);
      await sleep(800);
      expect(await aboveFold(page, 'Import count'), `"Import count" is visible without scrolling on Counts at ${width}px`);
    }
    await page.setViewport({ width: 390, height: 844 });
    await shot(page, '04-counts-import-top');

    // --- Helper ---
    const hPage = await (await browser.createBrowserContext()).newPage();
    await hPage.setViewport({ width: 390, height: 844 });
    await signIn(hPage, helper.access, helper.refresh, '/count');
    await sleep(4000);
    body = await text(hPage);
    expect(!body.includes('Import count') && !body.includes('Count manually'), 'a Helper sees no import option');
    await shot(hPage, '05-helper-no-import');

    // --- a manual count still works ---
    const manual = await newOwner('Manual Entry', [{ name: 'Salt', unit: 'kg' }]);
    const mc = await (await browser.createBrowserContext()).newPage();
    await mc.setViewport({ width: 390, height: 844 });
    await signIn(mc, manual.access, manual.refresh, '/count');
    await waitForText(mc, 'Count manually', 120_000);
    await sleep(1000);
    const field = await mc.$('input[aria-label*="Salt"]');
    await field.scrollIntoView();
    await field.click();
    await field.type('3');
    await sleep(500);
    await clickText(mc, 'Save count');
    await waitForText(mc, 'Count saved', 60_000);
    expect(true, 'a manual count still saves end to end');
    await shot(mc, '06-manual-count-saved');
    console.log('Done. The import entry ran in the browser.');
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
