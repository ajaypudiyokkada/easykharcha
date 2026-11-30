#!/usr/bin/env node
/**
 * Dev helper (Step 88): Create invoice in a real browser at 360 and 390px. Needs the backend (:8000)
 * and the Expo web app (:8081) running.
 *
 * Covers: the customer phone field limited to 10 digits with the shared error message; the Add item
 * sheet opening collapsed; searching; adding with the quantity starting at 0 ("Add to Invoice" disabled
 * at 0); the row switching to "Qty N on the bill" with Modify / Remove; Modify and Remove; the footer
 * total matching the invoice total; a long menu (130 dishes) staying virtualised; the number of taps to
 * add 5 different items. Screenshots go to docs/screens/step88/.
 *
 * Run with:  node scripts/invoice_add_items_try.mjs
 */

import { existsSync, mkdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer-core';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const APP = process.env.APP_URL ?? 'http://localhost:8081';
const API = process.env.API_URL ?? 'http://127.0.0.1:8000/api/v1';
const SHOTS = path.join(ROOT, 'docs', 'screens', 'step88');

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
let taps = 0;

async function waitForText(page, wanted, timeout = 60_000) {
  try {
    await page.waitForFunction((t) => document.body.innerText.includes(t), { timeout }, wanted);
  } catch {
    const seen = (await text(page)).replace(/\s+/g, ' ').slice(0, 500);
    throw new Error(`Never saw "${wanted}" at ${page.url()}. The page said: ${seen}`);
  }
}

async function visible(page, xpath) {
  for (const handle of await page.$$(`::-p-xpath(${xpath})`)) if (await handle.isVisible()) return handle;
  return null;
}

async function tapText(page, label, counted = true) {
  const deadline = Date.now() + 30_000;
  while (Date.now() < deadline) {
    const handle = await visible(page, `//*[normalize-space(text())="${label}"]`);
    if (handle) {
      await handle.scrollIntoView();
      await handle.click();
      if (counted) taps += 1;
      await sleep(250);
      return;
    }
    await sleep(250);
  }
  throw new Error(`No visible "${label}" at ${page.url()}`);
}

async function tapLabel(page, label, counted = true) {
  const deadline = Date.now() + 30_000;
  while (Date.now() < deadline) {
    const handle = await visible(page, `//*[@aria-label="${label}"]`);
    if (handle) {
      await handle.scrollIntoView();
      await handle.click();
      if (counted) taps += 1;
      await sleep(250);
      return;
    }
    await sleep(250);
  }
  throw new Error(`No visible control "${label}" at ${page.url()}`);
}

/** Taps the "More" (+) button that sits in the same dish row as the named dish's quantity box. */
async function tapPlus(page, dish) {
  const marked = await page.evaluate((name) => {
    document.querySelectorAll('[data-try]').forEach((el) => el.removeAttribute('data-try'));
    const input = [...document.querySelectorAll(`input[aria-label="Quantity for ${name}"]`)].find(
      (el) => el.getClientRects().length > 0,
    );
    if (!input) return false;
    let node = input.parentElement;
    for (let i = 0; i < 5 && node; i += 1) {
      const plus = node.querySelector('[aria-label="More"]');
      if (plus) {
        plus.setAttribute('data-try', '1');
        return true;
      }
      node = node.parentElement;
    }
    return false;
  }, dish);
  if (!marked) throw new Error(`No quantity stepper for ${dish}`);
  const handle = await page.$('[data-try="1"]');
  await handle.scrollIntoView();
  await handle.click();
  taps += 1;
  await sleep(250);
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

async function newOwner(label, dishes) {
  const mobile = '9' + String(Math.floor(Math.random() * 1e9)).padStart(9, '0');
  const password = `Kharcha${Math.floor(Math.random() * 9000 + 1000)}!`;
  await api('POST', '/auth/signup/', { name: label, business_name: `${label} Biz`, mobile, password, consent: true });
  const { access, refresh } = await api('POST', '/auth/login/', { mobile, secret: password });
  const me = await api('GET', '/me/', null, access);
  const businessId = me.businesses[0].id;
  await api('PATCH', `/businesses/${businessId}/`, { business_type: 'cloud_kitchen', city: 'Pune' }, access).catch(() => {});
  for (let i = 0; i < dishes.length; i += 40) {
    await api('POST', `/businesses/${businessId}/sell-items/bulk/`, { items: dishes.slice(i, i + 40) }, access);
  }
  return { access, refresh, businessId };
}

async function main() {
  mkdirSync(SHOTS, { recursive: true });
  const dishes = [
    ...['Veg Momos', 'Chicken Momos', 'Paneer Momos', 'Cheese Momos', 'Fried Momos', 'Tandoori Momos'].map((name, i) => ({ name, selling_price: String(80 + i * 10), group: 'Momos' })),
    ...['Cola', 'Lemon Soda', 'Cold Coffee', 'Mango Shake'].map((name, i) => ({ name, selling_price: String(40 + i * 15), group: 'Drinks' })),
    { name: 'Special Plate', selling_price: '199' },
    { name: 'Spring Roll', selling_price: '70' },
  ];
  const owner = await newOwner('Add Items Try', dishes);
  const browser = await puppeteer.launch({ executablePath: findChrome(), headless: true });
  try {
    for (const width of [390, 360]) {
      // A fresh browser profile per width, so the draft from the other width is not restored.
      const page = await (await browser.createBrowserContext()).newPage();
      await page.setViewport({ width, height: 800 });
      await signIn(page, owner.access, owner.refresh, '/invoices/new');
      await waitForText(page, 'Add item', 120_000);
      await sleep(1500);

      // --- the phone field ---
      const phone = await page.$('input[aria-label="Customer phone number (optional)"]');
      await phone.click();
      await phone.type('98989898899999999999');
      const typed = await page.evaluate((el) => el.value, phone);
      expect(typed.length === 10, `${width}px: the customer phone holds at most 10 digits (typed 20, kept "${typed}")`);
      await phone.click({ clickCount: 3 });
      await page.keyboard.press('Backspace');
      await phone.type('5123456789');
      await page.keyboard.press('Tab');
      await sleep(400);
      expect((await text(page)).includes('Enter a valid 10-digit mobile number'), `${width}px: a number starting with 5 shows "Enter a valid 10-digit mobile number"`);
      await shot(page, `${width}-01-phone-error`);
      await phone.click({ clickCount: 3 });
      await page.keyboard.press('Backspace');
      // A paste arrives as one change event, not key by key.
      await page.evaluate((el) => {
        const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
        setter.call(el, '+91 98450 12345');
        el.dispatchEvent(new Event('input', { bubbles: true }));
      }, phone);
      expect((await page.evaluate((el) => el.value, phone)) === '9845012345', `${width}px: pasting "+91 98450 12345" gives 9845012345`);

      // --- the sheet opens collapsed ---
      taps = 0;
      await tapText(page, 'Add item');
      await waitForText(page, 'Momos (6)');
      let body = await text(page);
      expect(body.includes('Drinks (4)') && body.includes('Other (2)'), `${width}px: the sheet opens with collapsed categories (Momos (6), Drinks (4), Other (2))`);
      expect(!body.includes('Veg Momos'), `${width}px: no dish rows are drawn until a category opens or something is typed`);
      await shot(page, `${width}-02-collapsed`);

      // --- search ---
      const search = await visible(page, '//input[@aria-label="Search items"]');
      await search.type('mom');
      await sleep(500);
      body = await text(page);
      expect(body.includes('Veg Momos') && body.includes('Momos') && !body.includes('Cola'), `${width}px: typing shows matching dishes with their category`);
      await shot(page, `${width}-03-search`);
      await search.click({ clickCount: 3 });
      await page.keyboard.press('Backspace');
      await sleep(400);
      expect(!(await text(page)).includes('Veg Momos'), `${width}px: clearing the search returns to the collapsed list`);

      // --- add five different items ---
      taps = 1; // the Add item tap
      await tapText(page, 'Momos (6)');
      const first = 'Veg Momos';
      const qty = await visible(page, `//input[@aria-label="Quantity for ${first}"]`);
      expect((await page.evaluate((el) => el.value, qty)) === '0', `${width}px: the quantity starts at 0`);
      const disabled = await page.evaluate(() => {
        const el = document.querySelector('[aria-label="Add to Invoice Veg Momos"]');
        return el?.getAttribute('aria-disabled') === 'true';
      });
      expect(disabled, `${width}px: "Add to Invoice" is disabled while the quantity is 0`);
      await shot(page, `${width}-04-qty-zero`);
      for (const dish of ['Veg Momos', 'Chicken Momos', 'Paneer Momos', 'Cheese Momos', 'Fried Momos']) {
        await tapPlus(page, dish);
        await tapLabel(page, `Add to Invoice ${dish}`);
      }
      body = await text(page);
      expect((body.match(/Qty 1 on the bill/g) ?? []).length === 5, `${width}px: five rows now say "Qty 1 on the bill"`);
      expect(body.includes('Modify') && body.includes('Remove') && !body.includes('Add to Invoice Veg Momos'), `${width}px: an item on the bill shows Modify and Remove, not Add`);
      expect(body.includes('Momos (6) · 5 added'), `${width}px: the category header counts what is added ("Momos (6) · 5 added")`);
      const footer = body.match(/5 items · ₹[\d,]+(?:\.\d+)?/)?.[0];
      expect(Boolean(footer), `${width}px: the footer shows "N items · total" (${footer})`);
      await shot(page, `${width}-05-modify-remove`);

      const addTaps = taps + 1; // + the Done tap
      // --- Modify and Remove ---
      await tapLabel(page, 'Modify Veg Momos', false);
      await tapPlus(page, 'Veg Momos');
      await tapLabel(page, 'Update Veg Momos', false);
      expect((await text(page)).includes('Qty 2 on the bill'), `${width}px: Modify then Update changes the quantity to 2`);
      await tapLabel(page, 'Remove Fried Momos', false);
      body = await text(page);
      expect(body.includes('4 items'), `${width}px: Remove takes the item off the bill in one tap (${body.match(/\d items · ₹[\d,.]+/)?.[0]})`);

      // --- the footer total matches the invoice total ---
      const footerNow = (await text(page)).match(/4 items · (₹[\d,]+(?:\.\d+)?)/)?.[1];
      await tapText(page, 'Done', false);
      await sleep(600);
      body = await text(page);
      expect(Boolean(footerNow) && body.includes(footerNow), `${width}px: the footer total ${footerNow} matches the invoice's own total`);
      console.log(`${width}px: taps to add 5 different items (open, expand, + and Add for each, Done) = ${addTaps}`);
      await shot(page, `${width}-06-invoice-after`);
      await page.close();
    }

    // --- a long menu ---
    const big = [];
    for (let i = 1; i <= 130; i += 1) big.push({ name: `Dish ${String(i).padStart(3, '0')}`, selling_price: String(50 + (i % 20)), group: 'Big menu' });
    const heavy = await newOwner('Long Menu Try', big);
    const page = await browser.newPage();
    await page.setViewport({ width: 360, height: 800 });
    await signIn(page, heavy.access, heavy.refresh, '/invoices/new');
    await waitForText(page, 'Add item', 120_000);
    await sleep(1200);
    await tapText(page, 'Add item', false);
    await waitForText(page, 'Big menu (130)');
    await tapText(page, 'Big menu (130)', false);
    await sleep(800);
    const rendered = await page.evaluate(() => document.querySelectorAll('input[aria-label^="Quantity for Dish"]').length);
    expect(rendered > 0 && rendered < 70, `a 130-dish category draws only the rows near the screen (${rendered} of 130 in the page)`);
    await shot(page, '360-10-long-menu-top');
    // A real scroll gesture over the list.
    await page.mouse.move(180, 450);
    for (let i = 0; i < 25; i += 1) {
      await page.mouse.wheel({ deltaY: 700 });
      await sleep(120);
    }
    await sleep(800);
    const lastSeen = await text(page);
    console.log('visible dishes after scrolling:', (lastSeen.match(/Dish \d{3}/g) ?? []).slice(0, 3), '...', (lastSeen.match(/Dish \d{3}/g) ?? []).slice(-2));
    expect(lastSeen.includes('Dish 130') || lastSeen.includes('Dish 12'), 'scrolling the long menu reaches the later dishes');
    await shot(page, '360-11-long-menu-scrolled');
    console.log('Done. The phone field and the Add item sheet ran in the browser.');
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
