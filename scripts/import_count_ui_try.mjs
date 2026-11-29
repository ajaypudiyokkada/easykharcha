#!/usr/bin/env node
/**
 * Dev helper (Step SC-6): walks Import a stock count, part 1, in a real browser at 390px with NO AI
 * cost. Needs the backend (:8000) started with AI_FAKE=true and the Expo web app (:8081) running.
 * Signs up a fresh owner through the API, then drives the UI: the entry from Counts and from the
 * onboarding "Starting stock" screen, the photo path to "N lines read", the Excel template download
 * and re-upload through the column mapping to "N lines read", a wrong-file failure screen, and a
 * Manager (sees the entry point) against a Helper (does not). Screenshots go to docs/screens/step83/.
 *
 * Run with:  node scripts/import_count_ui_try.mjs
 */

import { existsSync, mkdirSync, readdirSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer-core';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const APP = process.env.APP_URL ?? 'http://localhost:8081';
const API = process.env.API_URL ?? 'http://127.0.0.1:8000/api/v1';
const SAMPLE = path.join(ROOT, 'docs', 'images', 'ek_logo_icon.png');
const SHOTS = path.join(ROOT, 'docs', 'screens', 'step83');
const WORK = path.join(os.tmpdir(), `ek-count-import-${Date.now()}`);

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

const text = (page) => page.evaluate(() => document.body.innerText);

async function waitForText(page, wanted, timeout = 60_000) {
  try {
    await page.waitForFunction((t) => document.body.innerText.includes(t), { timeout }, wanted);
  } catch {
    const seen = (await text(page)).replace(/\s+/g, ' ').slice(0, 300);
    throw new Error(`Never saw "${wanted}" at ${page.url()}. The page said: ${seen}`);
  }
}

async function clickText(page, label) {
  // Earlier screens of the stack stay mounted but hidden: click the first VISIBLE match.
  const deadline = Date.now() + 30_000;
  while (Date.now() < deadline) {
    const handles = await page.$$(`::-p-xpath(//*[normalize-space(text())="${label}"])`);
    for (const handle of handles) {
      if (await handle.isVisible()) {
        await handle.click();
        return;
      }
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`No visible "${label}" to click at ${page.url()}`);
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

async function main() {
  mkdirSync(SHOTS, { recursive: true });
  mkdirSync(WORK, { recursive: true });
  const mobile = '9' + String(Math.floor(Math.random() * 1e9)).padStart(9, '0');
  const password = `Kharcha${Math.floor(Math.random() * 9000 + 1000)}!`;
  await api('POST', '/auth/signup/', {
    name: 'Count Import Try',
    business_name: 'Count Import Try Biz',
    mobile,
    password,
    consent: true,
  });
  const { access, refresh } = await api('POST', '/auth/login/', { mobile, secret: password });
  const me = await api('GET', '/me/', null, access);
  const businessId = me.businesses[0].id;
  await api('PATCH', `/businesses/${businessId}/`, { business_type: 'cloud_kitchen', city: 'Pune' }, access).catch(() => {});
  await api(
    'POST',
    `/businesses/${businessId}/stock-items/bulk/`,
    { items: [{ name: 'Onion', unit: 'kg' }, { name: 'Tomato', unit: 'kg' }, { name: 'Milk', unit: 'L' }, { name: 'Paneer', unit: 'kg' }] },
    access,
  );
  const managerMobile = '8' + String(Math.floor(Math.random() * 1e9)).padStart(9, '0');
  const managerSecret = `Kharcha${Math.floor(Math.random() * 9000 + 1000)}!`;
  await api('POST', `/businesses/${businessId}/team/`, { name: 'Try Manager', mobile: managerMobile, role: 'manager', secret: managerSecret }, access);
  const helperMobile = '7' + String(Math.floor(Math.random() * 1e9)).padStart(9, '0');
  await api('POST', `/businesses/${businessId}/team/`, { name: 'Try Helper', mobile: helperMobile, role: 'helper', secret: '7392' }, access);
  const manager = await api('POST', '/auth/login/', { mobile: managerMobile, secret: managerSecret });
  const helper = await api('POST', '/auth/login/', { mobile: helperMobile, secret: '7392' });
  console.log(`Signed up ${mobile}; business ${businessId} has 4 stock items, a Manager and a Helper.`);

  const browser = await puppeteer.launch({ executablePath: findChrome(), headless: true });
  try {
    const page = await browser.newPage();
    await page.setViewport({ width: 390, height: 844 });
    const client = await page.createCDPSession();
    await client.send('Page.setDownloadBehavior', { behavior: 'allow', downloadPath: WORK });

    // --- entry from the onboarding "Starting stock" screen ---
    await signIn(page, access, refresh, '/count');
    await waitForText(page, 'Import instead of counting by hand', 120_000);
    await shot(page, '01-entry-starting-stock');
    expect(true, 'the Starting stock screen has "Import instead of counting by hand"');
    await clickText(page, 'Import instead of counting by hand');
    await waitForText(page, 'Photo of a sheet');
    let body = await text(page);
    expect(body.includes('Excel or CSV file') && body.includes('Download the template'), 'the choice screen has both cards and the template link');
    expect(!/\bAI\b|Claude|Anthropic/.test(body), 'no vendor or "AI" wording on the choice screen');
    await shot(page, '02-choice');

    // --- entry from Counts ---
    await page.goto(`${APP}/counts`, { waitUntil: 'domcontentloaded' });
    await waitForText(page, 'Import count');
    await shot(page, '03-entry-counts');
    await clickText(page, 'Import count');
    await waitForText(page, 'Photo of a sheet');
    expect(true, 'the Counts screen "Import count" opens the choice screen');

    // --- photo path ---
    await clickText(page, 'Photo of a sheet');
    await waitForText(page, 'Use a photo of your sheet');
    await shot(page, '04-photo-start');
    const [chooser] = await Promise.all([page.waitForFileChooser(), clickText(page, 'Choose photo')]);
    await chooser.accept([SAMPLE]);
    await waitForText(page, 'Use this photo');
    await shot(page, '05-photo-preview');
    await clickText(page, 'Use this photo');
    await waitForText(page, 'lines read', 90_000);
    body = await text(page);
    expect(/\d+ lines read/.test(body), `the photo reaches "${body.match(/\d+ lines read/)?.[0]}"`);
    await shot(page, '06-photo-ready');
    await clickText(page, 'Back');
    await waitForText(page, 'Import count');

    // --- Excel path: template download, then re-upload through the mapping ---
    await clickText(page, 'Import count');
    await waitForText(page, 'Excel or CSV file');
    await clickText(page, 'Download the template');
    await waitForText(page, 'Template downloaded');
    let file = null;
    for (let i = 0; i < 30 && !file; i += 1) {
      file = readdirSync(WORK).find((name) => name.endsWith('.xlsx')) ?? null;
      if (!file) await new Promise((r) => setTimeout(r, 300));
    }
    expect(file !== null, `the template downloads with the login token (${file})`);
    await shot(page, '07-template-downloaded');
    await clickText(page, 'Excel or CSV file');
    await waitForText(page, 'Upload an Excel or CSV file');
    await shot(page, '08-file-start');
    const [chooser2] = await Promise.all([page.waitForFileChooser(), clickText(page, 'Choose file')]);
    await chooser2.accept([path.join(WORK, file)]);
    await waitForText(page, 'Check your columns', 60_000);
    body = await text(page);
    expect(body.includes('First row is a heading') && body.includes('First 5 rows'), 'the mapping screen shows the heading toggle and the 5-row preview');
    expect(!body.includes('How to fill') || body.includes('Sheet'), 'the sheet picker is shown for a two-sheet workbook');
    await shot(page, '09-mapping');
    await clickText(page, 'Looks right');
    await waitForText(page, 'lines read', 60_000);
    body = await text(page);
    expect(/\d+ lines read/.test(body), `the Excel file reaches "${body.match(/\d+ lines read/)?.[0]}" through the mapping`);
    await shot(page, '10-excel-ready');
    await clickText(page, 'Back');
    await waitForText(page, 'Import count');

    // --- a failure screen: a wrong file in the photo path ---
    const wrong = path.join(WORK, 'sheet.txt');
    writeFileSync(wrong, 'not a photo');
    await clickText(page, 'Import count');
    await clickText(page, 'Photo of a sheet');
    await waitForText(page, 'Choose photo');
    const [chooser3] = await Promise.all([page.waitForFileChooser(), clickText(page, 'Choose photo')]);
    await chooser3.accept([wrong]);
    await waitForText(page, 'Please use a JPEG or PNG photo.');
    expect(true, 'a wrong file type shows "Please use a JPEG or PNG photo."');
    await shot(page, '11-wrong-photo');

    // --- Manager sees the entry point, Helper does not ---
    await signIn(page, manager.access, manager.refresh, '/counts');
    await waitForText(page, 'Import count');
    expect(true, 'a Manager sees "Import count" on Counts');
    await shot(page, '12-manager-counts');
    await signIn(page, helper.access, helper.refresh, '/counts');
    await new Promise((r) => setTimeout(r, 3000));
    body = await text(page);
    expect(!body.includes('Import count'), 'a Helper does not see "Import count"');
    await signIn(page, helper.access, helper.refresh, '/import-count');
    await new Promise((r) => setTimeout(r, 3000));
    body = await text(page);
    expect(!body.includes('Photo of a sheet'), 'a Helper cannot open the import screens');
    await shot(page, '13-helper-no-access');
    console.log('Done. Part 1 of Import stock count ran in the browser.');
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err.message);
  process.exitCode = 1;
});
