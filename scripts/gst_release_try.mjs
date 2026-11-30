#!/usr/bin/env node
/**
 * Step 14: pre-deploy browser pass for the GST release at 390px (a COPY of the dev database, AI_FAKE).
 * Needs a backend and the Expo web app; point it with APP_URL and API_URL (default :8081 / :8000).
 * Covers signup types and GST, Bill settings, Create invoice in three modes, numbering and void,
 * WhatsApp text and print content, the list and detail, the Add item sheet and compact cards, both GST
 * errors and a manual stock count. Run with:  node scripts/gst_release_try.mjs
 */

import { spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer-core';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const APP = process.env.APP_URL ?? 'http://localhost:8081';
const API = process.env.API_URL ?? 'http://127.0.0.1:8000/api/v1';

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

async function api(method, route, body, token, allowFail = false) {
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
  if (!response.ok && !allowFail) throw new Error(`${method} ${route} -> ${response.status} ${JSON.stringify(data)}`);
  return allowFail ? { status: response.status, data } : data;
}

let failures = 0;
function expect(ok, message) {
  if (ok) console.log(`OK - ${message}`);
  else {
    failures += 1;
    console.error(`NOT AS EXPECTED: ${message}`);
  }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const text = (page) => page.evaluate(() => document.body.innerText);

async function waitForText(page, wanted, timeout = 45_000) {
  try {
    await page.waitForFunction((t) => document.body.innerText.includes(t), { timeout }, wanted);
    return true;
  } catch {
    return false;
  }
}

async function visible(page, xpath) {
  for (const handle of await page.$$(`::-p-xpath(${xpath})`)) if (await handle.isVisible()) return handle;
  return null;
}

async function tapText(page, label) {
  const deadline = Date.now() + 20_000;
  while (Date.now() < deadline) {
    const handle = await visible(page, `//*[normalize-space(text())="${label}"]`);
    if (handle) {
      await handle.scrollIntoView();
      await handle.click();
      await sleep(250);
      return true;
    }
    await sleep(250);
  }
  return false;
}

async function tapLabel(page, label) {
  const deadline = Date.now() + 20_000;
  while (Date.now() < deadline) {
    const handle = await visible(page, `//*[@aria-label="${label}"]`);
    if (handle) {
      await handle.scrollIntoView();
      await handle.click();
      await sleep(250);
      return true;
    }
    await sleep(250);
  }
  return false;
}

async function typeInto(page, label, value) {
  const handle = await visible(page, `//input[@aria-label="${label}"]`);
  if (!handle) return false;
  await handle.click({ clickCount: 3 });
  await page.keyboard.press('Backspace');
  await handle.type(value);
  return true;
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

function gstinCheckChar(first14) {
  const alphabet = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ';
  let total = 0;
  for (let i = 0; i < first14.length; i += 1) {
    const product = alphabet.indexOf(first14[i]) * (i % 2 ? 2 : 1);
    total += Math.floor(product / 36) + (product % 36);
  }
  return alphabet[(36 - (total % 36)) % 36];
}
const makeGstin = (seed) => {
  const base = `29ABCDE${String(1000 + seed).slice(-4)}F1Z`;
  return base + gstinCheckChar(base);
};

async function newOwner(label, type = 'cloud_kitchen') {
  const mobile = '9' + String(Math.floor(Math.random() * 1e9)).padStart(9, '0');
  const password = `Kharcha${Math.floor(Math.random() * 9000 + 1000)}!`;
  await api('POST', '/auth/signup/', { name: label, business_name: `${label} Biz`, mobile, password, consent: true, business_type: type });
  const { access, refresh } = await api('POST', '/auth/login/', { mobile, secret: password });
  const me = await api('GET', '/me/', null, access);
  const businessId = me.businesses[0].id;
  await api('POST', `/businesses/${businessId}/sell-items/bulk/`, {
    items: [
      { name: 'Tea', selling_price: '120.50' },
      { name: 'Cake', selling_price: '33.33' },
    ],
  }, access);
  return { access, refresh, businessId, mobile, password };
}

const gstOn = (o, n, composition = false) =>
  api('PATCH', `/businesses/${o.businessId}/invoice-settings/`, {
    bill_gstin: makeGstin(n),
    gst_registered_name: `Release Biz ${n} Pvt Ltd`,
    gst_enabled: true,
    gst_composition: composition,
    bill_address: '1 Main Road, Pune',
    bill_phone: '9845012345',
  }, o.access);

const helper = (action, businessId = 0) =>
  spawnSync('python', ['scripts/gst_release_helper.py', action, String(businessId)], { cwd: ROOT, encoding: 'utf-8' });

/** Adds Tea x1 and Cake x3 through the Add item sheet, then returns to the form. */
async function addItems(page) {
  await tapText(page, 'Add item');
  for (const [name, taps] of [['Tea', 1], ['Cake', 3]]) {
    const search = await visible(page, '//input[@aria-label="Search items"]');
    await search.click({ clickCount: 3 });
    await page.keyboard.press('Backspace');
    await search.type(name);
    await sleep(400);
    for (let i = 0; i < taps; i += 1) await tapPlusFor(page, name);
    await tapLabel(page, `Add to Invoice ${name}`);
  }
  await tapText(page, 'Done');
  await sleep(500);
}

async function tapPlusFor(page, dish) {
  const marked = await page.evaluate((name) => {
    document.querySelectorAll('[data-try]').forEach((el) => el.removeAttribute('data-try'));
    const input = [...document.querySelectorAll(`input[aria-label="Quantity for ${name}"]`)].find((el) => el.getClientRects().length > 0);
    let node = input?.parentElement;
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
  if (!marked) return;
  const handle = await page.$('[data-try="1"]');
  await handle.click();
  await sleep(200);
}

async function createViaUi(page, phone = '9845012345') {
  await page.goto(`${APP}/invoices/new`, { waitUntil: 'domcontentloaded' });
  await waitForText(page, 'Add item', 90_000);
  await sleep(1500);
  await typeInto(page, 'Customer phone number (optional)', phone);
  await addItems(page);
  await tapText(page, 'Review invoice');
  await waitForText(page, 'Items');
  await sleep(800);
}

async function main() {
  const browser = await puppeteer.launch({ executablePath: findChrome(), headless: true });
  const newPage = async () => {
    const page = await (await browser.createBrowserContext()).newPage();
    await page.setViewport({ width: 390, height: 844 });
    await page.evaluateOnNewDocument(() => {
      window.__opened = [];
      window.open = (url) => {
        window.__opened.push(String(url));
        return null;
      };
      window.print = () => {
        window.__printed = document.getElementById('ek-print-root')?.textContent ?? '';
      };
    });
    return page;
  };
  try {
    // ===== a. signup =====
    const page = await newPage();
    page.on('response', async (r) => {
      if (r.url().includes('/auth/signup') && r.status() >= 400) console.log('signup answered', r.status(), (await r.text()).slice(0, 200));
    });
    await page.goto(`${APP}/signup`, { waitUntil: 'domcontentloaded', timeout: 120_000 });
    await waitForText(page, 'Create account', 90_000);
    await sleep(1200);
    let body = await text(page);
    expect(body.includes('Restaurant') && body.includes('Cafe') && body.includes('Cloud kitchen'), 'a: signup offers Restaurant, Cafe and Cloud kitchen');
    expect(!body.includes('Home stay') && !body.includes('Bakery'), 'a: Home stay and the retired types are not offered');
    expect(body.includes('Include GST for invoicing') && !body.includes('Registered business name'), 'a: the GST toggle is off by default');
    await typeInto(page, 'Your name', 'Gst Signup');
    await typeInto(page, 'Business name', 'Gst Signup Biz');
    const mobile = '9' + String(Math.floor(Math.random() * 1e9)).padStart(9, '0');
    await typeInto(page, 'Mobile number', mobile);
    await typeInto(page, 'Password', 'Kharcha4321!');
    await tapLabel(page, 'Include GST for invoicing');
    await sleep(400);
    expect((await text(page)).includes('Registered business name') && (await text(page)).includes('GSTIN'), 'a: turning GST on shows the registered name and GSTIN');
    await typeInto(page, 'GSTIN', 'BADGSTIN123');
    // The consent tick is the last checkbox on the page (the GST ticks come before it).
    const ticks = await page.$$('[role="checkbox"]');
    await ticks[ticks.length - 1].evaluate((el) => el.click());
    await tapText(page, 'Create account');
    await sleep(800);
    body = await text(page);
    expect(body.includes('Enter a valid GSTIN') && body.includes('Enter the registered business name'), 'a: a bad GSTIN and a missing registered name are refused');
    await typeInto(page, 'Registered business name', 'Gst Signup Pvt Ltd');
    await typeInto(page, 'GSTIN', makeGstin(77));
    await typeInto(page, 'Password', 'Kharcha4321!'); // the password field clears after a refused submit
    {
      // Tick the consent box only if it is not ticked (a ticked box draws a check mark).
      const boxes = await page.$$('[role="checkbox"]');
      const last = boxes[boxes.length - 1];
      if (!(await last.evaluate((el) => Boolean(el.querySelector('svg'))))) await last.evaluate((el) => el.click());
    }
    await tapText(page, 'Create account');
    await sleep(2500);
    if (!page.url().includes('/login')) console.log('signup page said:', (await text(page)).replace(/\s+/g, ' ').slice(-420));
    expect(page.url().includes('/login'), `a: a valid GSTIN and name create the account (${page.url()})`);
    const login = await api('POST', '/auth/login/', { mobile, secret: 'Kharcha4321!' }, null, true);
    expect(login.status === 200, 'a: login works for the new user');
    const oldUser = await newOwner('Old Login');
    await page.goto(`${APP}/login`, { waitUntil: 'domcontentloaded' });
    await waitForText(page, 'Log in');
    await typeInto(page, 'Mobile number', oldUser.mobile);
    await typeInto(page, 'Password', oldUser.password);
    await tapText(page, 'Log in');
    await sleep(3000);
    expect(!page.url().includes('/login'), 'a: login works through the screen for an existing user');

    // ===== b. Bill settings with GST on =====
    const b = await newOwner('Gst Regular');
    await gstOn(b, 1);
    const pb = await newPage();
    await signIn(pb, b.access, b.refresh, '/invoices/settings');
    await waitForText(pb, 'GST is on', 90_000);
    body = await text(pb);
    expect(body.includes('GST is on') && !body.includes('Add tax to bills'), 'b: Bill settings says GST is on and hides the flat-tax fields');
    const mgrMobile = '8' + String(Math.floor(Math.random() * 1e9)).padStart(9, '0');
    await api('POST', `/businesses/${b.businessId}/team/`, { name: 'Gst Manager', mobile: mgrMobile, role: 'manager', secret: 'Kharcha5555!' }, b.access);
    const mgr = await api('POST', '/auth/login/', { mobile: mgrMobile, secret: 'Kharcha5555!' });
    const mgrTry = await api('PATCH', `/businesses/${b.businessId}/invoice-settings/`, { gst_enabled: false }, mgr.access, true);
    expect(mgrTry.status === 403, `b: a Manager cannot change GST details (${mgrTry.status})`);

    // ===== c. Create invoice, three modes =====
    const a = await newOwner('Gst Off');
    await api('PATCH', `/businesses/${a.businessId}/invoice-settings/`, { invoice_tax_enabled: true, invoice_tax_rate: '5' }, a.access);
    const pa = await newPage();
    await signIn(pa, a.access, a.refresh, '/invoices/new');
    await createViaUi(pa);
    body = await text(pa);
    expect(body.includes('Tax 5%') && !body.includes('CGST') && !body.includes('Tax invoice'), 'c: GST off keeps the flat tax and no GST wording');
    await tapText(pa, 'Create invoice and add sale');
    await waitForText(pa, 'EK_', 30_000);
    const offList = await api('GET', `/businesses/${a.businessId}/invoices/`, null, a.access);
    const offInv = (offList.results ?? offList)[0];
    expect(offInv.document_type === 'customer_bill' && !offInv.gst_number && offInv.number.startsWith('EK_'), 'c: GST off makes a customer bill with only the EK number');

    // 220.49 taxable -> half = 5.51225 -> 5.51 each, total 231.51
    await createViaUi(pb);
    body = await text(pb);
    expect(body.includes('Tax invoice') && body.includes('Taxable value') && body.includes('CGST 2.5%') && body.includes('SGST 2.5%'), 'c: the review shows Tax invoice, Taxable value, CGST 2.5% and SGST 2.5%');
    expect(body.includes('₹220.49') && body.includes('₹5.51') && body.includes('₹231.51'), 'c: taxable ₹220.49, CGST/SGST ₹5.51 each and total ₹231.51 on the screen');
    await tapText(pb, 'Create invoice and add sale');
    expect(await waitForText(pb, 'INV/', 30_000), 'c: success shows the INV/ number');
    body = await text(pb);
    expect(body.includes('Ref EK_') && body.includes('GSTIN') && body.includes('SAC 996331'), 'c/d: the EK number stays as a reference; seller GSTIN and SAC are shown');
    const bList = await api('GET', `/businesses/${b.businessId}/invoices/`, null, b.access);
    const inv1 = (bList.results ?? bList)[0];
    expect(inv1.total === '231.51' && inv1.tax_summary[0].cgst === '5.51' && inv1.tax_summary[0].sgst === '5.51' && inv1.tax_summary[0].taxable === '220.49', `c: the server record matches the screen (${inv1.total})`);
    expect(/^INV\/\d\d-\d\d\/000001$/.test(inv1.gst_number) && inv1.gst_number.length <= 16, `d: the first number is ${inv1.gst_number}`);

    // d. second invoice, consecutive; void keeps the number
    const second = await api('POST', `/businesses/${b.businessId}/invoices/`, {
      sale_date: inv1.sale_date, idempotency_key: `rel-${Date.now()}`,
      lines: [{ sell_item: inv1.lines[0].sell_item, quantity: '2', rate: '120.50' }],
    }, b.access);
    expect(second.gst_number === inv1.gst_number.replace('000001', '000002'), `d: the next number is consecutive (${second.gst_number})`);
    await api('POST', `/businesses/${b.businessId}/invoices/${second.id}/void/`, { reason: 'release test' }, b.access);
    await pb.goto(`${APP}/invoices/${second.id}`, { waitUntil: 'domcontentloaded' });
    await waitForText(pb, second.gst_number, 60_000);
    body = await text(pb);
    expect(body.includes('Cancelled') && body.includes(second.gst_number), 'd: a voided GST invoice keeps its number and shows Cancelled');

    // e. WhatsApp text and print for the tax invoice
    await pb.goto(`${APP}/invoices/${inv1.id}`, { waitUntil: 'domcontentloaded' });
    await waitForText(pb, 'Send on WhatsApp', 60_000);
    await tapText(pb, 'Send on WhatsApp');
    await sleep(1500);
    const opened = await pb.evaluate(() => window.__opened);
    const waText = decodeURIComponent((opened.find((u) => u.includes('wa.me')) ?? '').split('text=')[1] ?? '');
    const order = ['Release Biz 1 Pvt Ltd', 'GSTIN:', '1 Main Road', 'TAX INVOICE', inv1.gst_number, 'Taxable value', 'CGST 2.5%', 'SGST 2.5%', 'Total:', 'SAC 996331'];
    let at = -1;
    let ordered = Boolean(waText);
    for (const part of order) {
      const next = waText.indexOf(part, at + 1);
      if (next < 0) ordered = false;
      else at = next;
    }
    expect(ordered, 'e: the WhatsApp text has the tax invoice fields in the Step 13b order');
    await tapText(pb, 'Print invoice');
    await sleep(800);
    const printed = await pb.evaluate(() => window.__printed ?? '');
    expect(printed.includes('TAX INVOICE') && printed.includes('CGST 2.5%') && printed.includes('SAC 996331') && printed.includes(inv1.gst_number), 'e: the print content has the GST layout');

    // composition -> Bill of Supply
    const c = await newOwner('Gst Composition');
    await gstOn(c, 2, true);
    const pc = await newPage();
    await signIn(pc, c.access, c.refresh, '/invoices/new');
    await createViaUi(pc);
    body = await text(pc);
    expect(body.includes('Bill of Supply') && !body.includes('CGST') && body.includes('Composition taxable person'), 'c: composition shows Bill of Supply, no tax and the wording');
    await tapText(pc, 'Create invoice and add sale');
    expect(await waitForText(pc, 'BOS/', 30_000), 'd: the composition bill gets a BOS/ number');
    const cList = await api('GET', `/businesses/${c.businessId}/invoices/`, null, c.access);
    const bos1 = (cList.results ?? cList)[0];
    expect(bos1.tax_amount === '0.00' && bos1.total === '220.49' && /^BOS\/\d\d-\d\d\/000001$/.test(bos1.gst_number), `c/d: no tax and a separate BOS series (${bos1.gst_number}, ${bos1.total})`);
    await tapText(pc, 'Send on WhatsApp').catch(() => undefined);
    await sleep(1200);
    const wa2 = decodeURIComponent(((await pc.evaluate(() => window.__opened)).find((u) => u.includes('wa.me')) ?? '').split('text=')[1] ?? '');
    expect(wa2.includes('BILL OF SUPPLY') && wa2.includes('Composition taxable person') && !wa2.includes('CGST'), 'e: the bill of supply text has its title and wording, no tax');

    // f. list and detail
    await pb.goto(`${APP}/invoices`, { waitUntil: 'domcontentloaded' });
    await waitForText(pb, inv1.gst_number, 60_000);
    body = await text(pb);
    expect(body.includes(inv1.gst_number) && body.includes('Tax invoice') && body.includes('Cancelled'), 'f: Recent invoices shows the GST number, the chip and Cancelled');
    await pa.goto(`${APP}/invoices`, { waitUntil: 'domcontentloaded' });
    await waitForText(pa, offInv.number, 60_000);
    expect((await text(pa)).includes(offInv.number), 'f: a non-GST invoice still lists its EK number');

    // g. Add item sheet, compact cards, phone validation with GST on
    await pb.goto(`${APP}/invoices/new`, { waitUntil: 'domcontentloaded' });
    await waitForText(pb, 'Add item', 90_000);
    await sleep(1200);
    await typeInto(pb, 'Customer phone number (optional)', '5123456789');
    await pb.keyboard.press('Tab');
    await sleep(300);
    expect((await text(pb)).includes('Enter a valid 10-digit mobile number'), 'g: the phone validation still works with GST on');
    await addItems(pb);
    await typeInto(pb, 'Rate Cake', '40');
    await sleep(400);
    expect((await text(pb)).includes('₹120'), 'g: editing the rate updates the line amount (3 x 40 = ₹120)');
    await tapLabel(pb, 'Remove item');
    expect((await text(pb)).includes('Removed.'), 'g: Remove shows "Removed." with Undo');
    await tapText(pb, 'Undo');
    await sleep(400);
    expect((await text(pb)).includes('Cake'), 'g: Undo puts the item back');

    // i. both errors
    const d = await newOwner('Gst Errors');
    await gstOn(d, 3);
    helper('break-setup', d.businessId);
    const pd = await newPage();
    await signIn(pd, d.access, d.refresh, '/invoices/new');
    await createViaUi(pd);
    await tapText(pd, 'Create invoice and add sale');
    const setupShown = await waitForText(pd, 'Add your GSTIN and registered name in Bill settings to create GST invoices.', 30_000);
    expect(setupShown && Boolean(await visible(pd, '//*[normalize-space(text())="Go to Bill settings"]')), 'i: GST_SETUP_INCOMPLETE shows its message and the Bill settings button');
    const e = await newOwner('Gst Rate');
    await gstOn(e, 4);
    helper('break-rate');
    const pe = await newPage();
    await signIn(pe, e.access, e.refresh, '/invoices/new');
    await pe.goto(`${APP}/invoices/new`, { waitUntil: 'domcontentloaded' });
    await waitForText(pe, 'Add item', 90_000);
    await sleep(1500);
    await addItems(pe);
    await tapText(pe, 'Review invoice');
    await sleep(800);
    await tapText(pe, 'Create invoice and add sale');
    expect(await waitForText(pe, 'No GST rate is set for this date. Please contact support.', 30_000), 'i: GST_RATE_MISSING shows its message');
    helper('restore-rate');

    // h. a manual stock count still saves
    const f = await newOwner('Count Try');
    await api('POST', `/businesses/${f.businessId}/stock-items/bulk/`, { items: [{ name: 'Salt', unit: 'kg' }] }, f.access);
    const pf = await newPage();
    await signIn(pf, f.access, f.refresh, '/count');
    await waitForText(pf, 'Count manually', 90_000);
    await sleep(1200);
    const salt = await visible(pf, '//input[contains(@aria-label,"Salt")]');
    await salt.click();
    await salt.type('3');
    await tapText(pf, 'Save count');
    expect(await waitForText(pf, 'Count saved', 30_000), 'h: a manual stock count still saves');
    const sale = await api('POST', `/businesses/${a.businessId}/sales/`, {
      sale_date: inv1.sale_date, lines: [{ sell_item: inv1.lines[0].sell_item, quantity: '1', amount: '10.00' }],
    }, a.access, true);
    console.log(`h: manual sales endpoint answered ${sale.status} (covered by the sales and invoice_import smoke areas)`);
  } finally {
    await browser.close();
  }
  if (failures > 0) {
    console.error(`${failures} check(s) not as expected.`);
    process.exitCode = 1;
  } else {
    console.log('Done. The GST release pass ran in the browser.');
  }
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
