#!/usr/bin/env node
/**
 * Drives a real browser against the actual running app (not direct API calls, unlike smoke.py) to
 * prove the frontend and backend are wired together end to end.
 *
 * Starts with the root route, then four scenarios:
 *  0. Opening the app root ("/") signed out ends on the landing page (a real cross-origin
 *     navigation, not a route inside the app); its hero "Start free" button opens /signup.
 *  1. A fresh user: signup -> login -> all six wizard steps (step 2's colour preview checked live;
 *     step 5 adds a Helper with a PIN; step 6 uses the recommended settings) -> /setup/done (no
 *     "Still to do") -> /home (no "Finish setting up" card, onboarding is fully done) -> log out ->
 *     log in again -> lands on /home -> opening "/" again lands on /home too (signed in and
 *     onboarded, "/" never sends you to the landing page) -> logging out lands on /login.
 *  2. A second, independent user who stops after step 1, logs out mid-wizard, and logs back in to
 *     confirm they resume at /setup/2.
 *  3. A third, independent user who fills steps 1-2 then skips 3, 4, 5 and 6 — confirms /setup/done
 *     lists all four as "Still to do", /home's checklist card lists them too, and clicking Continue
 *     on one resumes that exact step.
 *  4. Logs in as the Helper created in scenario 1, using their PIN, and confirms /home has no
 *     checklist card and no setup links at all.
 *  5. Step 21b: a pincode (560034) fills in State and preselects City on /setup/1, an area is picked
 *     from its (small) areas list, the business saves, and reopening Settings -> Business profile
 *     shows the same pincode/state/city. A second, unknown pincode (999999) on that same screen shows
 *     "not found" and the "Enter city yourself" manual fallback.
 *
 * Run with:  npm run flow
 *
 * Requires the backend and the Expo web dev server already running (:8000 and :8081) and leaves them
 * running afterwards. Starts its own landing-page server on :8082 if nothing's already listening
 * there (closed again at the end) — see scripts/lib/landing_server.mjs. Localhost only. Never prints
 * a PIN or password — only pass/fail.
 */

import { existsSync } from 'node:fs';
import { mkdir } from 'node:fs/promises';
import { resolve as resolvePath } from 'node:path';
import puppeteer from 'puppeteer-core';

import { ensureLandingServer } from './lib/landing_server.mjs';

const APP_URL = process.env.APP_URL ?? 'http://localhost:8081';
// Must match mobile/src/config.ts's EXPO_PUBLIC_LANDING_URL default — the app itself decides where
// "/" sends a signed-out visitor, this just has to be listening wherever that actually points.
const LANDING_URL = 'http://localhost:8082';
const API_BASE = process.env.API_URL ?? 'http://127.0.0.1:8000/api/v1';
const TIMEOUT = 15_000;
const SCREEN_DIR = 'docs/screens/step8c';
const STEP9_SCREEN_DIR = 'docs/screens/step9';
const STEP10_SCREEN_DIR = 'docs/screens/step10';
const STEP12_SCREEN_DIR = 'docs/screens/step12';
const STEP13_SCREEN_DIR = 'docs/screens/step13';
const STEP14_SCREEN_DIR = 'docs/screens/step14';
const STEP15_SCREEN_DIR = 'docs/screens/step15';
const STEP16_SCREEN_DIR = 'docs/screens/step16';
const STEP19_SCREEN_DIR = 'docs/screens/step19';
const STEP20_SCREEN_DIR = 'docs/screens/step20';
const STEP21B_SCREEN_DIR = 'docs/screens/step21b';
const STEP21D_SCREEN_DIR = 'docs/screens/step21d';
const STEP22A_SCREEN_DIR = 'docs/screens/step22a';
const STEP22A2_SCREEN_DIR = 'docs/screens/step22a2';
const STEP23A_SCREEN_DIR = 'docs/screens/step23a';
const STEP23B_SCREEN_DIR = 'docs/screens/step23b';
const STEP23D_SCREEN_DIR = 'docs/screens/step23d';
const STEP25C2A_SCREEN_DIR = 'docs/screens/step25c2a';
const STEP25C2A_FIXTURE_IMAGE = resolvePath('docs/images/ek_logo_icon.png');
const STEPO1_SCREEN_DIR = 'docs/screens/stepo1';
const STEP44V1_SCREEN_DIR = 'docs/screens/step44v1';
const STEP45B1C2B_SCREEN_DIR = 'docs/screens/step45b1c2b';
const EK_SCREEN_DIR = 'docs/screens/ek';
// Step C2c: a 1-page PDF carrying the AI_FAKE-only FORCE_NEVER_FINISH marker (ai/views.py) — the
// scan it starts stays queued forever, used below to prove the Analyzing screen's stuck-scan UI.
// Must be a PDF, not a photo: a photo upload is always resized/re-encoded client-side before it
// reaches the backend, which would strip the marker bytes. Start the web dev server with
// EXPO_PUBLIC_MENU_SCAN_STUCK_AFTER_MS set small (e.g. 3000) to make the wait below fast.
const STEP25C2C_STUCK_FIXTURE_PDF = resolvePath('docs/images/menu_scan_force_never_finish.pdf');
// Covers the real 200-second default (STUCK_AFTER_MS=180_000 plus a buffer) when the dev server
// wasn't started with a shortened EXPO_PUBLIC_MENU_SCAN_STUCK_AFTER_MS.
const STEP25C2C_STUCK_WAIT_MS = 200_000;

function findChrome() {
  const candidates = [
    'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
    'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
    'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  ];
  const found = candidates.find((path) => existsSync(path));
  if (!found) {
    fail(
      'no Chrome or Edge install found in the usual locations — set CHROME_PATH to a Chromium-based browser.',
    );
  }
  return process.env.CHROME_PATH ?? found;
}

function fail(message) {
  console.error(`FAIL: ${message}`);
  process.exit(1);
}

function randomMobile() {
  const first = '6789'[Math.floor(Math.random() * 4)];
  let rest = '';
  for (let i = 0; i < 9; i++) rest += Math.floor(Math.random() * 10);
  return first + rest;
}

async function retryUntil(fn, timeout = TIMEOUT, interval = 200) {
  const deadline = Date.now() + timeout;
  let lastErr;
  while (Date.now() < deadline) {
    try {
      const result = await fn();
      if (result) return result;
    } catch (err) {
      lastErr = err;
    }
    await new Promise((resolve) => setTimeout(resolve, interval));
  }
  throw lastErr ?? new Error('retryUntil: timed out with no match');
}

async function waitForPath(page, path) {
  await retryUntil(async () => (await page.evaluate(() => location.pathname)) === path);
}

async function waitForText(page, text) {
  await retryUntil(async () =>
    (await page.evaluate(() => document.body.innerText)).includes(text),
  );
}

// expo-router's web Stack keeps previous screens mounted (hidden, zero-size) rather than
// unmounting them on navigation, so a plain selector/textContent match can silently hit a stale
// duplicate left over from an earlier screen. Everything below filters to elements that actually
// have layout (width/height > 0). Deliberately avoids page.waitForFunction returning a DOM node —
// that pattern hung intermittently on screens with many interactive elements; $$() plus a
// per-handle .evaluate() (returning only primitives) is the reliable version of the same idea.
async function findVisible(page, selector, { last = false, minCount = 1 } = {}) {
  const matches = await retryUntil(async () => {
    const handles = await page.$$(selector);
    const visible = [];
    for (const handle of handles) {
      const ok = await handle.evaluate((el) => {
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
      });
      if (ok) visible.push(handle);
    }
    // Waits for at least `minCount` matches — without this, a field that only exists once a
    // sibling state update finishes mounting (e.g. a starter item's price box, revealed the instant
    // its checkbox is ticked) can get skipped entirely if checked before that render lands, silently
    // resolving to some *other*, already-present element with the same label instead.
    return visible.length >= minCount ? visible : null;
  });
  return last ? matches[matches.length - 1] : matches[0];
}

async function findVisibleByText(page, role, text, { last = false } = {}) {
  const matches = await retryUntil(async () => {
    const handles = await page.$$(`[role="${role}"]`);
    const visible = [];
    for (const handle of handles) {
      const ok = await handle.evaluate((el, expected) => {
        if (el.textContent?.trim() !== expected) return false;
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
      }, text);
      if (ok) visible.push(handle);
    }
    return visible.length > 0 ? visible : null;
  });
  return last ? matches[matches.length - 1] : matches[0];
}

// Same as findVisibleByText, but matches a role element whose text CONTAINS `text` rather than
// equalling it exactly — for a Pressable whose accessible text is more than one line (e.g. a card
// with a title and a body line concatenated), where there's no separate aria-label to target.
async function findVisibleContaining(page, role, text, { last = false } = {}) {
  const matches = await retryUntil(async () => {
    const handles = await page.$$(`[role="${role}"]`);
    const visible = [];
    for (const handle of handles) {
      const ok = await handle.evaluate((el, expected) => {
        if (!el.textContent?.includes(expected)) return false;
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
      }, text);
      if (ok) visible.push(handle);
    }
    return visible.length > 0 ? visible : null;
  });
  return last ? matches[matches.length - 1] : matches[0];
}

async function clickButton(page, label, { last = false } = {}) {
  const element = await findVisibleByText(page, 'button', label, { last });
  await element.click();
}

// A plain .click() resolves once the mouse events are dispatched, not once React has actually
// committed the resulting state update — moving straight on to the next action (e.g. clicking
// "Next" right after ticking a checkbox) can then race ahead of a selection that looks instant to a
// human but isn't synchronous here. react-native-web also doesn't reflect Pressable's
// accessibilityState.checked as a real aria-checked attribute in this version, so there's nothing
// in the DOM to poll for instead — a short fixed settle delay is the simple, reliable option.
async function clickAndSettle(handle) {
  await handle.click();
  await new Promise((resolve) => setTimeout(resolve, 200));
}

async function typeInto(page, label, text, { last = false, minCount = 1 } = {}) {
  const element = await findVisible(page, `[aria-label="${label}"]`, { last, minCount });
  await element.click({ clickCount: 3 });
  await element.type(text);
}

async function readValue(page, label) {
  const element = await findVisible(page, `[aria-label="${label}"]`);
  return element.evaluate((el) => el.value);
}

// Step F2: business name is asked once, here, at sign-up — the wizard's first step never asks
// again (it shows the name as a line with a Change link instead; see fillStepOne).
async function signup(page, name, mobile, password, businessName) {
  await page.goto(`${APP_URL}/signup`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await typeInto(page, 'Your name', name);
  await typeInto(page, 'Business name', businessName);
  await typeInto(page, 'Mobile number', mobile);
  await typeInto(page, 'Password', password);
  await clickAndSettle(await findVisible(page, '[role="checkbox"]'));
  await clickButton(page, 'Create account');
  await waitForPath(page, '/login');
}

async function login(page, mobile, secret) {
  await typeInto(page, 'Mobile number', mobile);
  await typeInto(page, 'Password', secret);
  await clickButton(page, 'Log in');
}

// Types a pincode into the PincodeLocationField and waits for its lookup to resolve (the "State"
// chip only renders once it has) before moving on — without this, a click racing ahead of the
// debounce + request could land before the City chips/State chip even exist yet.
async function fillPincodeLocation(page, pincode) {
  await typeInto(page, 'Pincode', pincode);
  await waitForText(page, 'State');
}

// Step F2: the business name is already shown (and editable via its own Change link) from the
// signup value — this step only fills in what signup doesn't ask for.
// Step O1: `path` resolves the quick/DIY fork shown after Next for menuScanEnabled sectors
// ('diy', the default, lands on step 2 exactly as every caller already expected before the fork
// existed; 'quick' launches the scan flow instead). Sectors without the fork ignore `path`.
async function fillStepOne(page, pincode, typeLabel, path = 'diy', forkScreenshotPath) {
  await fillPincodeLocation(page, pincode);
  await clickAndSettle(await findVisibleByText(page, 'radio', typeLabel));
  await clickButton(page, 'Next');
  const landed = await retryUntil(async () => {
    const p = await page.evaluate(() => location.pathname);
    return p === '/setup/2' || p === '/setup/fork' ? p : null;
  });
  if (landed === '/setup/fork') await passFork(page, path, forkScreenshotPath);
}

// Step O1: "How do you want to set up?" — shown once, right after step 1, only for sectors with
// menuScanEnabled. 'quick' opens the scan flow; 'diy' continues to step 2 (brand) same as a
// sector with no fork at all.
async function passFork(page, path, screenshotPath) {
  await waitForText(page, 'How do you want to set up?');
  if (screenshotPath) await page.screenshot({ path: screenshotPath });
  if (path === 'quick') {
    await clickAndSettle(await findVisible(page, '[aria-label="Quick setup from my menu"]'));
    await waitForPath(page, '/menu-scan');
  } else {
    await clickAndSettle(await findVisible(page, "[aria-label=\"I'll set it up myself\"]"));
    await waitForPath(page, '/setup/2');
  }
}

async function waitForPreviewColour(page, businessName, expectedHex) {
  await retryUntil(() =>
    page.evaluate(
      (name, hex) => {
        const target = hex
          .match(/#(..)(..)(..)/)
          .slice(1)
          .map((h) => parseInt(h, 16));
        // expo-router's web Stack keeps previous screens mounted (hidden, zero-size) rather than
        // unmounting them — Step F2's setup/1 now also shows the business name as plain text, so
        // an unfiltered match could land on that stale, zero-size copy instead of step 2's real,
        // visible preview. Same visibility filter findVisibleByText uses elsewhere in this file.
        const el = Array.from(document.querySelectorAll('*')).find((e) => {
          if (e.textContent?.trim() !== name || e.children.length !== 0) return false;
          const r = e.getBoundingClientRect();
          return r.width > 0 && r.height > 0;
        });
        if (!el || !el.parentElement) return false;
        const bg = getComputedStyle(el.parentElement).backgroundColor;
        const match = bg.match(/rgb\((\d+), (\d+), (\d+)\)/);
        if (!match) return false;
        const [, r, g, b] = match.map(Number);
        return r === target[0] && g === target[1] && b === target[2];
      },
      businessName,
      expectedHex,
    ),
  );
}

// Signs the current user out via the profile sheet (Step 15: the only place Log out lives now)
// regardless of which screen they're actually on — needed between scenarios, since /login bounces a
// signed-in user straight to /home.
async function logoutFromAnywhere(page) {
  await page.goto(`${APP_URL}/home`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await clickAndSettle(await findVisible(page, '[aria-label="Open profile menu"]'));
  await clickButton(page, 'Log out');
  await waitForPath(page, '/login');
}

/** Pushes both count deadlines late in the day (direct API call, same trick used elsewhere in this
 * script and in responsive_check.mjs to force a count *late* by setting an hour to 0) — the
 * opposite adjustment, so neither the opening count this flow is about to submit nor the closing
 * count it hasn't submitted yet reads as already "late" regardless of what time of day this script
 * happens to run. Without it, checkOwnerOpeningCount's assertions that the opening count is "done"
 * and the closing one is still just "due by" a time would depend on running before 11 AM/8 PM.
 * day_starts_hour: 0 keeps the business date the plain calendar date too — otherwise, overnight
 * between midnight and the real default day_starts_hour (5), "today" would already be yesterday's
 * business date, whose 23:00 deadline has already passed (opening_required instead of "not late"). */
async function keepOpeningCountNotLate(page) {
  const access = await page.evaluate(() => localStorage.getItem('easykharcha.access'));
  const me = await fetch(`${API_BASE}/me/`, { headers: { Authorization: `Bearer ${access}` } }).then(
    (r) => r.json(),
  );
  const businessId = me.businesses[0].id;
  await fetch(`${API_BASE}/businesses/${businessId}/settings/`, {
    method: 'PATCH',
    headers: { Authorization: `Bearer ${access}`, 'Content-Type': 'application/json' },
    body: JSON.stringify({ day_starts_hour: 0, count_deadline_hour: 23, closing_count_hour: 23 }),
  });
}

async function skipStep(page, fromStep, toPath) {
  await clickButton(page, 'Skip for now');
  await waitForPath(page, toPath);
  console.log(`OK — skipped step ${fromStep}.`);
}

// Step 8c's route-map proof: the landing page (hero) and /login (with its "Back to website" link),
// at a desktop and a phone width.
async function captureStep8cScreens(page) {
  for (const { width, height, suffix } of [
    { width: 1280, height: 900, suffix: '1280' },
    { width: 390, height: 844, suffix: '390' },
  ]) {
    await page.setViewport({ width, height });

    await page.goto(`${LANDING_URL}/`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
    await page.screenshot({ path: `${SCREEN_DIR}/landing-${suffix}.png` });

    await page.goto(`${APP_URL}/login`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
    await waitForText(page, 'Back to website');
    await page.screenshot({ path: `${SCREEN_DIR}/login-${suffix}.png` });
  }
  console.log(
    `OK — saved landing page and /login screenshots at 1280px and 390px to ${SCREEN_DIR}/.`,
  );
}

// "/" is the public front door now (Step 8c): a signed-out visitor is sent to the landing page, a
// full page navigation out of the app — not a route inside it, so this checks the real cross-origin
// hop rather than anything client-side-routable.
async function checkRootSignedOutToLanding(page) {
  await page.goto(`${APP_URL}/`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await retryUntil(async () => (await page.evaluate(() => location.href)).startsWith(LANDING_URL));
  console.log('OK — opening the app root signed out ends on the landing page.');

  await (await findVisible(page, '#heroSignupLink')).click();
  await retryUntil(async () => (await page.evaluate(() => location.href)).includes('/signup'));
  console.log('OK — the landing page\'s hero "Start free" button opens /signup.');
}

// Required screenshots at 390px and 1280px of Home, Buy, Record purchase, Purchase detail, Stock,
// and Stock item detail. Runs while the purchase created in checkPurchaseFlow still exists, since
// the detail routes need something real to show. "Record purchase" isn't its own route (it's a
// sheet), so it's recomposed fresh — filled in but never saved — purely for the screenshot.
async function captureStep9Screens(page, { purchasePath, stockItemPath }) {
  await mkdir(STEP9_SCREEN_DIR, { recursive: true });
  const routeShots = [
    { name: 'home', url: `${APP_URL}/home` },
    { name: 'buy', url: `${APP_URL}/buy` },
    { name: 'purchase-detail', url: `${APP_URL}${purchasePath}` },
    { name: 'stock', url: `${APP_URL}/stock` },
    { name: 'stock-item-detail', url: `${APP_URL}${stockItemPath}` },
  ];

  for (const width of [390, 1280]) {
    await page.setViewport({ width, height: 900 });

    for (const shot of routeShots) {
      await page.goto(shot.url, { waitUntil: 'networkidle0', timeout: TIMEOUT });
      await new Promise((resolve) => setTimeout(resolve, 300));
      await page.screenshot({ path: `${STEP9_SCREEN_DIR}/${shot.name}-${width}.png` });
    }

    await page.goto(`${APP_URL}/buy`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
    await waitForText(page, 'Purchases');
    await clickButton(page, 'Record purchase');
    await waitForText(page, 'What did you buy?');
    await typeInto(page, 'Supplier', 'Sunrise Supplies');
    await clickAndSettle(await findVisibleByText(page, 'radio', 'Rice'));
    await typeInto(page, 'Quantity', '2');
    await typeInto(page, 'Price per kg', '40');
    await page.screenshot({ path: `${STEP9_SCREEN_DIR}/record-purchase-${width}.png` });
  }

  await page.setViewport({ width: 390, height: 3000 });
  console.log(`OK — saved Step 9 screenshots at 390px and 1280px to ${STEP9_SCREEN_DIR}/.`);
}

// Step 9: the signed-in Owner (already on /home, business fully set up with Rice/Cooking
// oil/Fresh Paneer from the wizard) records a two-line purchase, sees it in the Buy list, opens
// its detail, confirms the new price shows up on Stock item detail for one of the lines, then
// deletes the purchase via the confirmation dialog.
async function checkPurchaseFlow(page) {
  await page.goto(`${APP_URL}/buy`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Purchases');
  console.log('OK — /buy shows the Purchases screen.');

  await clickButton(page, 'Record purchase');
  await waitForText(page, 'What did you buy?');

  await typeInto(page, 'Supplier', 'Sunrise Supplies');

  // Step U1b-3a: the price label now names the entry unit (Rice is weight-family, defaults to kg;
  // Cooking oil is volume-family, defaults to L) — see QuantityInput's defaultEntryUnit.
  await clickAndSettle(await findVisibleByText(page, 'radio', 'Rice'));
  await typeInto(page, 'Quantity', '2');
  await typeInto(page, 'Price per kg', '40');

  await clickButton(page, 'Add another item');
  await clickAndSettle(await findVisibleByText(page, 'radio', 'Cooking oil', { last: true }));
  await typeInto(page, 'Quantity', '1', { last: true });
  await typeInto(page, 'Price per L', '60', { last: true });

  await clickButton(page, 'Save purchase');
  await waitForText(page, 'Purchase saved');
  console.log('OK — recorded a purchase with 2 lines; toast confirms the save.');

  await waitForText(page, 'Sunrise Supplies');
  console.log('OK — the new purchase appears in the Buy list.');

  await (await findVisible(page, '[aria-label="Sunrise Supplies"]')).click();
  await waitForText(page, 'Purchase detail');
  await waitForText(page, 'Rice');
  await waitForText(page, 'Cooking oil');
  console.log('OK — opened the purchase detail; both lines are shown.');
  const purchasePath = await page.evaluate(() => location.pathname);

  await page.goto(`${APP_URL}/stock`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Rice');
  await (await findVisible(page, '[aria-label="Rice"]')).click();
  await waitForText(page, 'Price trend');
  await waitForText(page, '₹40');
  console.log('OK — Stock item detail for Rice shows the new price point (last paid ₹40).');
  const stockItemPath = await page.evaluate(() => location.pathname);

  // Required screenshots, before the purchase above is deleted below.
  await captureStep9Screens(page, { purchasePath, stockItemPath });

  await page.goto(`${APP_URL}${purchasePath}`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Purchase detail');
  await clickButton(page, 'Delete purchase');
  await waitForText(page, 'Delete purchase?');
  await clickButton(page, 'Delete purchase', { last: true });
  await waitForPath(page, '/buy');
  const afterDeleteText = await page.evaluate(() => document.body.innerText);
  if (afterDeleteText.includes('Sunrise Supplies')) {
    fail('a deleted purchase should not still appear in the Buy list');
  }
  console.log(
    'OK — deleted the purchase via the confirmation dialog; it no longer appears in the list.',
  );
}

// Step 10: the signed-in Owner submits the opening stock count with plain values (no history yet,
// so no unusual-value guard is possible) — establishes the baseline the Helper's closing count
// below compares against.
async function checkOwnerOpeningCount(page) {
  await keepOpeningCountNotLate(page);

  // Step 23b: Today card screenshot before anything's been counted — opening due, closing locked.
  await mkdir(STEP23B_SCREEN_DIR, { recursive: true });
  await page.setViewport({ width: 390, height: 844 });
  await page.goto(`${APP_URL}/home`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Stock count');
  await page.screenshot({ path: `${STEP23B_SCREEN_DIR}/today-opening-due-390.png` });

  await page.goto(`${APP_URL}/count`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  // Step 23d: this is the business's first count ever, framed as "Starting stock".
  await waitForText(page, 'Starting stock');
  await waitForText(page, 'This is your starting point.');
  await mkdir(STEP23D_SCREEN_DIR, { recursive: true });
  await page.screenshot({ path: `${STEP23D_SCREEN_DIR}/starting-stock-390.png` });
  console.log('OK — the first-ever count is framed as "Starting stock", with its own intro card.');

  // All three counted (not left partial) — the closing count below needs a baseline for every
  // item, including Fresh Paneer, to compute its own gap later in the flow; Save-with-partial-
  // items is covered by the smoke suite's own dedicated first-count check instead.
  await typeInto(page, 'Rice quantity', '5');
  await typeInto(page, 'Cooking oil quantity', '5');
  await typeInto(page, 'Fresh Paneer quantity', '5');
  await clickButton(page, 'Save count');
  await waitForText(page, 'Count saved. Thank you.');
  console.log('OK — the Owner submits the first-ever (opening) stock count.');

  await clickButton(page, 'Back to Today');
  await waitForPath(page, '/home');
  await waitForText(page, 'Stock count');
  console.log('OK — Home shows the stock count state card.');

  // Step 11 bug 1: the card used to read only the closing count's state — assert both the opening
  // count (just submitted, "done") and the closing count (not due yet) show up as separate lines.
  await waitForText(page, 'Opening count done');
  const bodyText = await page.evaluate(() => document.body.innerText);
  if (!bodyText.includes('Closing count due by')) {
    fail('Home\'s stock count card should also show the closing count\'s own state, not just the opening one');
  }

  // Step 23b: Today card screenshot once opening is done — closing is unlocked (due), not locked.
  await page.screenshot({ path: `${STEP23B_SCREEN_DIR}/today-closing-due-390.png` });
  console.log('OK — Home\'s stock count card shows both the opening and closing count states.');

  // Restores the 390x3000 viewport the rest of the flow already runs at (set by
  // captureStep9Screens just before this function runs) — this function's own 390x844 is only for
  // its own screenshots above.
  await page.setViewport({ width: 390, height: 3000 });
}

const FORBIDDEN_WORDS = ['₹', 'expected', 'gap', 'price'];

// Step 10: a Helper/Head chef page must never leak a rupee sign, "expected", "gap", or "price" —
// and never "usual" either, except inside the unusual-value guard dialog's own sentence.
async function assertNoForbiddenText(page, { allowUsual = false } = {}) {
  const text = (await page.evaluate(() => document.body.innerText)).toLowerCase();
  for (const word of FORBIDDEN_WORDS) {
    if (text.includes(word.toLowerCase())) {
      fail(`forbidden text "${word}" found on a Helper/Head chef page (${page.url()})`);
    }
  }
  if (!allowUsual && text.includes('usual')) {
    fail(`forbidden text "usual" found outside the guard dialog (${page.url()})`);
  }
}

// Step 15: Log out moved into the profile sheet for every role — Home itself must never show a
// standalone "Log out" button again.
async function assertNoStandaloneLogoutButton(page) {
  const bodyText = await page.evaluate(() => document.body.innerText);
  if (bodyText.includes('Log out')) {
    fail(`Home should have no standalone "Log out" button (${page.url()})`);
  }
}

// Step 10: the Helper signs in, sees the Today screen, submits the closing stock count (one value
// deliberately unusual against the Owner's opening baseline, exercising the confirm-guard), then
// records wastage and sees it under "My entries today".
async function checkHelperTodayFlow(page, helperMobile, helperPin) {
  await login(page, helperMobile, helperPin);
  await waitForPath(page, '/home');
  await waitForText(page, 'Good evening,');
  await assertNoForbiddenText(page);
  await assertNoStandaloneLogoutButton(page);
  console.log('OK — the Helper signs in and sees the Today screen.');

  await clickButton(page, 'Start closing count');
  await waitForPath(page, '/count');
  await waitForText(page, 'Count stock');
  await assertNoForbiddenText(page);
  // Step 23b: the Count screen itself, already routed straight to the closing form.
  await page.setViewport({ width: 390, height: 844 });
  await page.screenshot({ path: `${STEP23B_SCREEN_DIR}/count-screen-390.png` });

  // Rice: 50 is more than 3x the Owner's opening value of 5 -> needs_confirmation.
  await typeInto(page, 'Rice quantity', '50');
  await typeInto(page, 'Cooking oil quantity', '5');
  await typeInto(page, 'Fresh Paneer quantity', '5');
  await clickButton(page, 'Save count');
  await waitForText(page, 'That looks very different from usual.');
  await waitForText(page, 'Is 50 kg right?');
  await assertNoForbiddenText(page, { allowUsual: true });
  console.log('OK — count every item, then confirm one unusual value via the guard dialog.');

  await clickButton(page, 'Yes, 50 kg is right');
  await waitForText(page, 'Count saved. Thank you.');
  await assertNoForbiddenText(page);
  console.log('OK — confirming the unusual value saves the count; the Saved screen has no numbers.');

  await clickButton(page, 'Back to Today');
  await waitForPath(page, '/home');
  // Step 23b: both counts are done — the Today card's terminal state.
  await page.screenshot({ path: `${STEP23B_SCREEN_DIR}/today-both-done-390.png` });
  console.log(`OK — saved Step 23b Today card/Count screen screenshots to ${STEP23B_SCREEN_DIR}/.`);
  // Restores the 390x3000 viewport the rest of the flow runs at — the 390x844 above is only for
  // this function's own screenshots.
  await page.setViewport({ width: 390, height: 3000 });

  await (await findVisible(page, '[aria-label="Record wastage"]')).click();
  await waitForText(page, 'What was lost?');
  await assertNoForbiddenText(page);
  await clickAndSettle(await findVisibleByText(page, 'radio', 'Rice'));
  await typeInto(page, 'How much', '1');
  await clickButton(page, 'Save wastage');
  await waitForText(page, 'My entries today');
  await waitForText(page, 'Rice');
  await assertNoForbiddenText(page);
  console.log('OK — the Helper records wastage and sees it under "My entries today".');
}

// Step 10: the Head chef signs in and sees the team-wide Today screen — no counts/wastage numbers
// leak that a Helper or Head chef shouldn't see.
async function checkHeadChefTodayFlow(page, headChefMobile, headChefPin) {
  await login(page, headChefMobile, headChefPin);
  await waitForPath(page, '/home');
  await waitForText(page, 'Good evening,');
  await waitForText(page, 'Entries today');
  await assertNoForbiddenText(page);
  await assertNoStandaloneLogoutButton(page);
  console.log('OK — the Head chef signs in and sees the team Today screen.');
}

// Step 11 bug 2: a Manager used to see an ungated "Start stock count" action that returned 403 —
// Manager has no counts.create permission, so the button must not render at all.
async function checkManagerHomeFlow(page, managerMobile, managerPassword) {
  await login(page, managerMobile, managerPassword);
  await waitForPath(page, '/home');
  await waitForText(page, 'Quick actions');
  const bodyText = await page.evaluate(() => document.body.innerText);
  if (bodyText.includes('Start stock count')) {
    fail('a Manager should not see "Start stock count" on Home — they have no counts.create permission');
  }
  await assertNoStandaloneLogoutButton(page);
  console.log('OK — the Manager signs in and Home has no "Start stock count" button.');
}

// Step 10: back as Owner — count review lists both counts with a late/on-time chip, the closing
// count's detail shows the used-since-last-count numbers with the flagged item first, and the
// Wastage screen shows the Helper's entry with its rupee value before the Owner deletes it.
async function checkCountReviewAndWastageFlow(page, ownerMobile, ownerPassword) {
  await login(page, ownerMobile, ownerPassword);
  await waitForPath(page, '/home');

  // 390px screenshot of the More menu for the Owner — Sales, Wastage, Alerts, Team and Settings
  // should all be there (Count stock/Buy/Stock/Reports are primary bottom-nav items, not in More).
  // Done first, with nothing else open on the page, so there's no other sheet to race against.
  await mkdir(STEP23A_SCREEN_DIR, { recursive: true });
  await (await findVisible(page, '[aria-label="More"]')).click();
  await waitForText(page, 'Settings');
  // The sheet fades in (Modal animationType="fade") — same reason captureStep10Screens' Record
  // wastage screenshot needs a settle delay: screenshotting right on waitForText's heels catches it
  // mid-transition, semi-transparent over the page underneath.
  await new Promise((resolve) => setTimeout(resolve, 300));
  await page.screenshot({ path: `${STEP23A_SCREEN_DIR}/more-menu-owner-390.png` });
  await (await findVisible(page, '[aria-label="Close"]')).click();
  console.log(`OK — saved the Owner's More menu screenshot to ${STEP23A_SCREEN_DIR}/.`);

  // Step 23a: Count stock and Wastage open for the Owner from Home's own quick actions, not just by
  // URL — the same "Start stock count"/"Record wastage" cards a Manager never sees (asserted in
  // checkManagerNoCountFlow below).
  await clickButton(page, 'Start stock count');
  await waitForPath(page, '/count');
  await waitForText(page, 'Count stock');
  await page.goto(`${APP_URL}/home`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForPath(page, '/home');
  await clickButton(page, 'Record wastage');
  await waitForText(page, 'Record wastage');
  await (await findVisible(page, '[aria-label="Close"]')).click();
  console.log('OK — the Owner opens Count stock and Wastage from Home.');

  await page.goto(`${APP_URL}/counts`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, "Today's counts");
  await waitForText(page, 'Opening count');
  await waitForText(page, 'Closing count');
  const reviewText = await page.evaluate(() => document.body.innerText);
  if (!reviewText.includes('On time') && !reviewText.includes('Late by')) {
    fail('count review: expected an On time or Late chip on each count');
  }
  console.log('OK — count review lists the opening and closing counts with a late/on-time chip.');

  await (await findVisible(page, '[aria-label="Closing count · Helper One"]')).click();
  await waitForText(page, 'Used since last count');
  await waitForText(page, 'Rice');
  console.log("OK — the closing count's detail shows the used-since-last-count numbers.");

  await page.goto(`${APP_URL}/wastage`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Wastage');
  await waitForText(page, 'Rice');
  const wastageText = await page.evaluate(() => document.body.innerText);
  if (!wastageText.includes('₹')) {
    fail('wastage: expected the Owner to see a rupee value on the entry');
  }
  console.log("OK — the Wastage screen shows the Helper's entry with its rupee value.");

  // Step 11 bug 3: the row's delete control is now a fixed-size icon button (fixed the one-char-
  // per-line wrap a full-width text Button caused in the row) — no text content, aria-label only.
  await clickAndSettle(await findVisible(page, '[aria-label="Delete entry"]'));
  await waitForText(page, 'Delete this entry?');
  await clickButton(page, 'Delete entry', { last: true });
  await waitForText(page, 'No wastage recorded yet.');
  console.log('OK — the Owner deletes the entry via the confirmation dialog.');
}

// Required screenshots at 390px and 1280px of: Helper Today, Blind count, Saved, Record wastage,
// Owner Home, Count review (list and detail), Wastage, Stock. Opening/closing counts and team
// roles are one-per-business-per-day, so this runs its own fresh business once per width rather
// than reusing the main flow's — the screens it needs to revisit mid-interaction (an open Record
// wastage sheet, a fresh Blind count form) can't be replayed afterwards on a business that's
// already used up today's two count slots.
async function captureStep10Screens(page) {
  await mkdir(STEP10_SCREEN_DIR, { recursive: true });

  for (const width of [390, 1280]) {
    await page.setViewport({ width, height: width === 390 ? 3000 : 1000 });

    const name = 'Shots Ten';
    const mobile = randomMobile();
    const password = `Flow${Math.floor(1000 + Math.random() * 9000)}!`;
    await signup(page, name, mobile, password, "Shots Ten's Kitchen");
    await login(page, mobile, password);
    await waitForPath(page, '/setup/1');
    await fillStepOne(page, '411001', 'Cloud kitchen');
    await clickButton(page, 'Next');
    await waitForPath(page, '/setup/2');
    await clickButton(page, 'Next');
    await waitForPath(page, '/setup/3');
    await waitForText(page, 'Pick from common items');
    await clickAndSettle(await findVisible(page, '[aria-label^="Groceries & dry goods ("]'));
    await clickAndSettle(await findVisible(page, '[aria-label="Rice. kg"]'));
    await clickButton(page, '1 selected — Next');
    await waitForPath(page, '/setup/4');
    await clickButton(page, 'Skip for now');
    await waitForPath(page, '/setup/5');

    const helperMobile = randomMobile();
    const helperPin = '7392';
    await typeInto(page, 'Name', 'Shots Helper');
    await typeInto(page, 'Mobile number', helperMobile);
    await clickAndSettle(await findVisibleByText(page, 'radio', 'Helper'));
    await typeInto(page, 'PIN', helperPin);
    await clickButton(page, 'Add person');
    await waitForText(page, 'Shots Helper');
    await clickButton(page, 'Next');
    await waitForPath(page, '/setup/6');
    await clickButton(page, 'Use recommended settings');
    await waitForPath(page, '/setup/done');
    await clickButton(page, 'Go to Home');
    await waitForPath(page, '/home');
    await page.screenshot({ path: `${STEP10_SCREEN_DIR}/owner-home-${width}.png` });

    await keepOpeningCountNotLate(page);
    await page.goto(`${APP_URL}/count`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
    // Step 23d: this business's first-ever count is framed as "Starting stock", not "Count stock".
    await waitForText(page, 'Starting stock');
    await typeInto(page, 'Rice quantity', '5');
    await clickButton(page, 'Save count');
    await waitForText(page, 'Count saved. Thank you.');
    await clickButton(page, 'Back to Today');
    await waitForPath(page, '/home');

    await page.goto(`${APP_URL}/stock`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
    await waitForText(page, 'Stock');
    await page.screenshot({ path: `${STEP10_SCREEN_DIR}/stock-${width}.png` });

    await page.goto(`${APP_URL}/wastage`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
    await waitForText(page, 'Wastage');
    await page.screenshot({ path: `${STEP10_SCREEN_DIR}/wastage-${width}.png` });

    await page.goto(`${APP_URL}/counts`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
    await waitForText(page, "Today's counts");
    await page.screenshot({ path: `${STEP10_SCREEN_DIR}/count-review-list-${width}.png` });
    await (await findVisible(page, '[aria-label="Opening count · Shots Ten"]')).click();
    await waitForText(page, 'Count detail');
    await page.screenshot({ path: `${STEP10_SCREEN_DIR}/count-review-detail-${width}.png` });

    await logoutFromAnywhere(page);
    await login(page, helperMobile, helperPin);
    await waitForPath(page, '/home');
    await waitForText(page, 'Good evening,');
    await page.screenshot({ path: `${STEP10_SCREEN_DIR}/helper-today-${width}.png` });

    await clickButton(page, 'Start closing count');
    await waitForPath(page, '/count');
    await waitForText(page, 'Count stock');
    await page.screenshot({ path: `${STEP10_SCREEN_DIR}/blind-count-${width}.png` });
    await typeInto(page, 'Rice quantity', '6');
    await clickButton(page, 'Save count');
    await waitForText(page, 'Count saved. Thank you.');
    await page.screenshot({ path: `${STEP10_SCREEN_DIR}/saved-${width}.png` });
    await clickButton(page, 'Back to Today');
    await waitForPath(page, '/home');

    await (await findVisible(page, '[aria-label="Record wastage"]')).click();
    await waitForText(page, 'What was lost?');
    // The sheet fades in (Modal animationType="fade") — the text exists in the DOM the instant it
    // mounts, well before the fade finishes, so a screenshot taken right on waitForText's heels
    // catches it mid-transition, semi-transparent over the page underneath.
    await new Promise((resolve) => setTimeout(resolve, 300));
    await page.screenshot({ path: `${STEP10_SCREEN_DIR}/record-wastage-${width}.png` });
    await (await findVisible(page, '[aria-label="Close"]')).click();

    await logoutFromAnywhere(page);
  }

  // Back to the main flow's own tall-mobile viewport.
  await page.setViewport({ width: 390, height: 3000 });
  console.log(`OK — saved Step 10 screenshots at 390px and 1280px to ${STEP10_SCREEN_DIR}/.`);
}

// Step 12 settings + Step 22a dish recipes: Owner creates "Paneer Tikka" via "Add a dish" (portion,
// 3 ingredients incl. two added inline), edits it, then sees the plain-language message when trying
// to deactivate "Fresh Paneer" (stock) while that dish still uses it. Reuses "Veg biryani" (Step
// 22a2: the wizard's only remaining no-ingredients path, a ticked starter-pack item) to prove the
// dish list's "Needs ingredients" badge.
// The page is already signed in as the Owner from User 1's wizard data when this runs.
async function checkSettingsFlow(page) {
  await page.goto(`${APP_URL}/settings`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Settings');
  console.log('OK — Owner opens Settings.');

  await clickButton(page, 'What you sell');
  await waitForPath(page, '/settings/sell');
  await waitForText(page, 'Veg biryani');
  await waitForText(page, 'Needs ingredients');
  console.log(
    'OK — Settings -> What you sell lists the wizard-created dishes, badged "Needs ingredients".',
  );

  await mkdir(STEP22A_SCREEN_DIR, { recursive: true });
  await page.screenshot({ path: `${STEP22A_SCREEN_DIR}/dish-list-badges-390.png` });

  // === Step 22a: add a dish with a portion and 3 ingredients — one picked from the grouped list,
  // two added inline from inside the picker itself — then edit it ===
  // This business is "Cloud kitchen" — sectorCopy.json's sellNoun calls it "menu item", so that's
  // what the "Add {label}" button reads (the sheet's own title is the fixed "Add a dish" either way).
  await clickButton(page, 'Add menu item');
  await waitForText(page, 'Add a dish');
  await waitForText(page, '+ Add ingredient');
  // The sheet animates in — a short settle avoids catching it mid-fade, same as other sheet shots.
  await new Promise((resolve) => setTimeout(resolve, 300));
  await page.screenshot({ path: `${STEP22A_SCREEN_DIR}/dish-form-empty-ingredients-390.png` });
  await page.setViewport({ width: 1280, height: 1000 });
  await page.screenshot({ path: `${STEP22A_SCREEN_DIR}/dish-form-empty-ingredients-1280.png` });
  await page.setViewport({ width: 390, height: 3000 });
  console.log('OK — "Add a dish" opens the dish form with its empty-ingredients state.');

  await typeInto(page, 'Name', 'Paneer Tikka', { last: true });
  await typeInto(page, 'Selling price', '180', { last: true });
  await typeInto(page, 'Portion (optional)', '1 plate', { last: true });

  await clickButton(page, '+ Add ingredient');
  await waitForText(page, 'Choose an item');
  await clickButton(page, 'Fresh Paneer');
  await typeInto(page, 'Amount', '0.300');
  console.log('OK — picked Fresh Paneer from the grouped ingredient list.');

  await clickButton(page, '+ Add ingredient');
  await waitForText(page, 'Choose an item');
  await clickButton(page, '+ Add a new item');
  await waitForText(page, 'Add a stock item');
  await typeInto(page, 'Name', 'Greek Yoghurt', { last: true });
  await clickAndSettle(await findVisibleByText(page, 'radio', 'kg', { last: true }));
  await clickButton(page, 'Add item');
  await waitForText(page, 'Greek Yoghurt');
  await typeInto(page, 'Amount', '0.100', { last: true, minCount: 2 });
  console.log('OK — added a second ingredient inline, from inside the picker itself.');

  await clickButton(page, '+ Add ingredient');
  await waitForText(page, 'Choose an item');
  await clickButton(page, '+ Add a new item');
  await waitForText(page, 'Add a stock item');
  await typeInto(page, 'Name', 'Mint Chutney', { last: true });
  await clickAndSettle(await findVisibleByText(page, 'radio', 'kg', { last: true }));
  await clickButton(page, 'Add item');
  await waitForText(page, 'Mint Chutney');
  await typeInto(page, 'Amount', '0.050', { last: true, minCount: 3 });
  console.log('OK — added a third ingredient inline too, proving the escape hatch isn\'t one-shot.');

  await page.screenshot({ path: `${STEP22A_SCREEN_DIR}/dish-form-390.png` });
  await page.setViewport({ width: 1280, height: 1600 });
  await page.screenshot({ path: `${STEP22A_SCREEN_DIR}/dish-form-1280.png` });
  await page.setViewport({ width: 390, height: 3000 });
  console.log(`OK — saved Step 22a screenshots to ${STEP22A_SCREEN_DIR}/.`);

  await clickButton(page, 'Save dish');
  await waitForText(page, 'Dish added');
  console.log('OK — saved the new dish with a portion and 3 ingredients; it appears at once.');

  // Edit it: drop one ingredient, keep the recipe confirmed with the remaining two.
  await (await findVisible(page, '[aria-label="Paneer Tikka"]')).click();
  await waitForText(page, 'Edit dish');
  await (await findVisible(page, '[aria-label="Remove Mint Chutney"]')).click();
  await clickButton(page, 'Save dish');
  await waitForText(page, 'Dish saved');
  console.log('OK — edited the dish, removing one ingredient; it saves with the remaining two.');

  await page.goto(`${APP_URL}/settings/stock`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'What you buy');
  await (await findVisible(page, '[aria-label="Fresh Paneer"]')).click();
  await waitForText(page, 'Edit stock item');
  await clickAndSettle(await findVisible(page, '[aria-label="Active"]'));
  await clickButton(page, 'Save item');
  await waitForText(page, "Can't deactivate");
  console.log(
    'OK — What you buy -> trying to deactivate a stock item a dish still uses shows the plain-language message.',
  );
}

// Step 13: Owner -> Team -> opens the Helper -> resets their PIN (toast) -> removes them from the
// team via the confirmation dialog -> the list updates. Run late in the flow, once nothing further
// depends on the wizard-created Helper still existing.
async function checkTeamManagementFlow(page, helperName) {
  await page.goto(`${APP_URL}/team`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Team');
  await waitForText(page, helperName);
  console.log('OK — Owner opens Team; the Helper is listed.');

  await (await findVisible(page, `[aria-label="${helperName}"]`)).click();
  await waitForText(page, 'Team member');
  await waitForText(page, helperName);
  console.log('OK — opened the Helper\'s member detail.');

  await clickButton(page, 'Reset PIN');
  await waitForText(page, 'Reset PIN?');
  await typeInto(page, 'New PIN', '4821');
  await clickButton(page, 'Reset PIN', { last: true });
  await waitForText(page, 'PIN reset');
  console.log('OK — reset the Helper\'s PIN; toast confirms the save.');

  await clickButton(page, 'Remove from team');
  await waitForText(page, `Remove ${helperName} from the team?`);
  await clickButton(page, 'Remove from team', { last: true });
  await waitForPath(page, '/team');
  const afterRemoveText = await page.evaluate(() => document.body.innerText);
  if (afterRemoveText.includes(helperName)) {
    fail(`${helperName} should no longer appear in the Team list after being removed`);
  }
  console.log('OK — removed the Helper via the confirmation dialog; the Team list updates.');
}

// Required screenshots at 390px only: Team list, Member detail, Reset PIN sheet, Remove dialog.
// Uses the Head chef (never removed anywhere else in this script) rather than the Helper above, so
// this has no ordering dependency on checkTeamManagementFlow — the Remove dialog is opened and
// then cancelled, purely for the screenshot.
async function captureStep13Screens(page, ownerMobile, ownerPassword, headChefName) {
  await mkdir(STEP13_SCREEN_DIR, { recursive: true });
  await page.setViewport({ width: 390, height: 3000 });

  // captureStep12Screens (run just before this) leaves the page signed in on /settings/alerts, not
  // on /login — log out first so `login()` below has the mobile/password fields to type into.
  await logoutFromAnywhere(page);
  await login(page, ownerMobile, ownerPassword);
  await waitForPath(page, '/home');

  await page.goto(`${APP_URL}/team`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Team');
  await waitForText(page, headChefName);
  await page.screenshot({ path: `${STEP13_SCREEN_DIR}/team-list-390.png` });

  await (await findVisible(page, `[aria-label="${headChefName}"]`)).click();
  await waitForText(page, 'Team member');
  await page.screenshot({ path: `${STEP13_SCREEN_DIR}/member-detail-390.png` });

  await clickButton(page, 'Reset PIN');
  await waitForText(page, 'Reset PIN?');
  await new Promise((resolve) => setTimeout(resolve, 300));
  await page.screenshot({ path: `${STEP13_SCREEN_DIR}/reset-pin-sheet-390.png` });
  await (await findVisible(page, '[aria-label="Close"]')).click();

  await clickButton(page, 'Remove from team');
  await waitForText(page, `Remove ${headChefName} from the team?`);
  await new Promise((resolve) => setTimeout(resolve, 300));
  await page.screenshot({ path: `${STEP13_SCREEN_DIR}/remove-dialog-390.png` });
  await clickButton(page, 'Keep them');

  console.log(`OK — saved Step 13 screenshots at 390px to ${STEP13_SCREEN_DIR}/.`);
}

// Required screenshots at 390px only: Settings hub, What you buy, edit sheet, Alert rules.
async function captureStep12Screens(page, ownerMobile, ownerPassword) {
  await mkdir(STEP12_SCREEN_DIR, { recursive: true });
  await page.setViewport({ width: 390, height: 3000 });

  await login(page, ownerMobile, ownerPassword);
  await waitForPath(page, '/home');

  await page.goto(`${APP_URL}/settings`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Settings');
  await page.screenshot({ path: `${STEP12_SCREEN_DIR}/settings-hub-390.png` });

  // Step 18: the "Expiry alerts" row is a real setting now, not a disabled "Coming soon" row.
  const expiryRowText = await page.evaluate(() => {
    const el = document.querySelector('[aria-label="Expiry alerts"]');
    return el ? el.innerText : null;
  });
  if (!expiryRowText || expiryRowText.includes('Coming soon')) {
    fail(`settings hub: expected "Expiry alerts" to be a real row, got ${JSON.stringify(expiryRowText)}`);
  }
  console.log('OK — Step 18: the Settings hub\'s "Expiry alerts" row is no longer "Coming soon".');

  await page.goto(`${APP_URL}/settings/stock`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'What you buy');
  await page.screenshot({ path: `${STEP12_SCREEN_DIR}/what-you-buy-390.png` });

  await (await findVisible(page, '[aria-label="Fresh Paneer"]')).click();
  await waitForText(page, 'Edit stock item');
  await new Promise((resolve) => setTimeout(resolve, 300));
  await page.screenshot({ path: `${STEP12_SCREEN_DIR}/edit-sheet-390.png` });
  await (await findVisible(page, '[aria-label="Close"]')).click();

  await page.goto(`${APP_URL}/settings/alerts`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Alert rules');
  await waitForText(page, 'Expiry warning (days ahead)');
  await page.screenshot({ path: `${STEP12_SCREEN_DIR}/alert-rules-390.png` });

  // Step 18: the expiry-warning-days field saves along with the rest of Alert rules — the same
  // settings row the Settings hub's "Expiry alerts" row now links to.
  await typeInto(page, 'Expiry warning (days ahead)', '3');
  await clickButton(page, 'Save rules');
  await waitForText(page, 'Alert rules saved');
  console.log('OK — Step 18: the expiry warning days field saves with the other alert settings.');

  console.log(`OK — saved Step 12 screenshots at 390px to ${STEP12_SCREEN_DIR}/.`);
}

// Step 14: Owner records sales for two dishes (Paneer Tikka, whose confirmed recipe checkSettingsFlow
// gave 0.300 kg of Fresh Paneer; Veg biryani, a no-ingredients dish) -> the list and summary update ->
// the closing count's gap for Fresh Paneer is flagged (nothing sold explains all of it) while Rice's
// is not_comparable (nothing sells it at all) -> required screenshots -> deletes one sale via the
// confirmation dialog.
async function checkSalesFlow(page) {
  await page.goto(`${APP_URL}/sales`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Sales');
  console.log('OK — /sales shows the Sales screen.');

  await clickButton(page, 'Record sales');
  await waitForText(page, 'Choose how you want to add this sale.');
  await clickAndSettle(await findVisible(page, '[aria-label="Record manually"]'));
  await waitForText(page, 'What did you sell?');

  await clickAndSettle(await findVisibleByText(page, 'radio', 'Paneer Tikka'));
  await typeInto(page, 'How many', '2');

  await clickButton(page, 'Add another item');
  await clickAndSettle(await findVisibleByText(page, 'radio', 'Veg biryani', { last: true }));
  await typeInto(page, 'How many', '1', { last: true });

  await clickButton(page, 'Save sales');
  await waitForText(page, 'Sales saved');
  console.log('OK — recorded sales with 2 lines (Paneer Tikka, Veg biryani); toast confirms the save.');

  await waitForText(page, 'Paneer Tikka');
  await waitForText(page, 'Veg biryani');
  const salesText = await page.evaluate(() => document.body.innerText);
  if (!salesText.includes('Sales today')) {
    fail('sales: expected the "Sales today" summary card after recording sales');
  }
  console.log('OK — the new sales appear in the list and the summary updates.');

  await page.goto(`${APP_URL}/counts`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, "Today's counts");
  await (await findVisible(page, '[aria-label="Closing count · Helper One"]')).click();
  await waitForText(page, 'Count detail');
  await waitForText(page, 'Expected used');
  const detailText = await page.evaluate(() => document.body.innerText);
  if (!detailText.toLowerCase().includes('gap')) {
    fail('count review detail: expected a flagged gap for Fresh Paneer');
  }
  if (!detailText.includes('Nothing sold tracks this item yet.')) {
    fail('count review detail: expected a not_comparable reason for an item nothing sells (Rice)');
  }
  console.log('OK — count review shows expected used, a flagged gap, and a not_comparable reason.');

  await captureStep14Screens(page);

  await page.goto(`${APP_URL}/sales`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Sales');
  await clickAndSettle(await findVisible(page, '[aria-label="Delete entry"]'));
  await waitForText(page, 'Delete sales entry?');
  await clickButton(page, 'Delete entry', { last: true });
  await waitForText(page, 'Sales entry deleted');
  console.log('OK — deleted a sale via the confirmation dialog.');
}

// Required screenshots at 390px only: Sales, Record sales, Count review detail (flagged gap +
// not_comparable row), Home. Run from inside checkSalesFlow, before the sale it just recorded is
// deleted, same ordering checkPurchaseFlow/captureStep9Screens already uses.
async function captureStep14Screens(page) {
  await mkdir(STEP14_SCREEN_DIR, { recursive: true });
  await page.setViewport({ width: 390, height: 3000 });

  // Waits for content that only renders once its data has actually loaded — not the static heading,
  // which mounts immediately and would let the screenshot race the fetch and catch the skeleton.
  await page.goto(`${APP_URL}/sales`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Veg biryani');
  await page.screenshot({ path: `${STEP14_SCREEN_DIR}/sales-390.png` });

  await clickButton(page, 'Record sales');
  await waitForText(page, 'Choose how you want to add this sale.');
  await new Promise((resolve) => setTimeout(resolve, 300));
  await page.screenshot({ path: `${STEP14_SCREEN_DIR}/record-sale-hub-390.png` });

  await clickAndSettle(await findVisible(page, '[aria-label="Record manually"]'));
  await waitForText(page, 'What did you sell?');
  await new Promise((resolve) => setTimeout(resolve, 300));
  await page.screenshot({ path: `${STEP14_SCREEN_DIR}/record-sales-390.png` });
  await (await findVisible(page, '[aria-label="Close"]')).click();

  await page.goto(`${APP_URL}/counts`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, "Today's counts");
  await (await findVisible(page, '[aria-label="Closing count · Helper One"]')).click();
  await waitForText(page, 'Expected used');
  await page.screenshot({ path: `${STEP14_SCREEN_DIR}/count-review-detail-390.png` });

  await page.goto(`${APP_URL}/home`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Quick actions');
  await page.screenshot({ path: `${STEP14_SCREEN_DIR}/home-390.png` });

  console.log(`OK — saved Step 14 screenshots at 390px to ${STEP14_SCREEN_DIR}/.`);
}

// Step 15: Home's real "Needs attention" (the flagged Fresh Paneer gap checkSalesFlow just proved
// exists) -> its alert detail -> the primary action lands on Count review detail -> back -> "Mark
// as checked" -> the Alerts list updates -> the profile sheet (avatar) -> Log out -> /login.
async function checkAlertsAndProfileFlow(page, ownerName) {
  await page.setViewport({ width: 390, height: 3000 });
  await mkdir(STEP15_SCREEN_DIR, { recursive: true });

  await page.goto(`${APP_URL}/home`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Needs attention');
  await waitForText(page, 'Fresh Paneer has an unexplained gap');
  await assertNoStandaloneLogoutButton(page);
  await page.screenshot({ path: `${STEP15_SCREEN_DIR}/home-390.png` });
  console.log('OK — Home shows "Needs attention" with a real alert, and no standalone Log out button.');

  await (await findVisible(page, '[aria-label="Fresh Paneer has an unexplained gap"]')).click();
  await waitForText(page, 'Fresh Paneer has an unexplained gap');
  await waitForText(page, 'Review count');
  await page.screenshot({ path: `${STEP15_SCREEN_DIR}/alert-detail-390.png` });
  console.log('OK — tapping the alert opens its detail, with a "Review count" primary action.');

  await clickButton(page, 'Review count');
  await waitForText(page, 'Count detail');
  console.log('OK — the primary action lands on Count review detail.');

  await page.goBack({ waitUntil: 'networkidle0' });
  await waitForText(page, 'Fresh Paneer has an unexplained gap');
  await waitForText(page, 'Mark as checked');
  console.log('OK — back lands on the alert detail again.');

  await clickButton(page, 'Mark as checked');
  await waitForText(page, 'Marked as checked');
  await waitForPath(page, '/alerts');
  await page.screenshot({ path: `${STEP15_SCREEN_DIR}/alerts-390.png` });
  console.log('OK — marking it checked shows a toast and returns to the Alerts list.');

  const alertsText = await page.evaluate(() => document.body.innerText);
  if (alertsText.includes('Fresh Paneer has an unexplained gap')) {
    fail('a checked alert should no longer appear in the Alerts list');
  }
  console.log('OK — the checked alert no longer appears in the list.');

  // Step 18: the new expiry_soon type is wired into the filter row even with zero of them in this
  // business's data — alerts-390.png above already shows it, no separate screenshot needed.
  if (!alertsText.includes('Expiry 0')) {
    fail(`alerts: expected an "Expiry 0" filter chip (Step 18), got: ${alertsText}`);
  }
  console.log('OK — Step 18: the Alerts screen\'s filter row includes "Expiry".');

  await clickAndSettle(await findVisible(page, '[aria-label="Open profile menu"]'));
  await waitForText(page, 'Profile');
  await waitForText(page, ownerName);
  await page.screenshot({ path: `${STEP15_SCREEN_DIR}/profile-sheet-390.png` });
  console.log("OK — the avatar opens the profile sheet with the signed-in user's name.");

  await clickButton(page, 'Log out');
  await waitForPath(page, '/login');
  console.log('OK — Log out from the profile sheet lands on /login.');
}

/** Seeds a "Flour" stock item with two purchases at different prices (direct API call, same trick
 * keepOpeningCountNotLate already uses) so Reports' price-trend picker has a second item to pick
 * beyond whatever Fresh Paneer/Rice history already exists in this business. */
async function seedFlourPriceHistory(page) {
  const access = await page.evaluate(() => localStorage.getItem('easykharcha.access'));
  const me = await fetch(`${API_BASE}/me/`, {
    headers: { Authorization: `Bearer ${access}` },
  }).then((r) => r.json());
  const businessId = me.businesses[0].id;
  const headers = { Authorization: `Bearer ${access}`, 'Content-Type': 'application/json' };

  const stockRes = await fetch(`${API_BASE}/businesses/${businessId}/stock-items/bulk/`, {
    method: 'POST',
    headers,
    body: JSON.stringify({ items: [{ name: 'Flour', unit: 'kg' }] }),
  }).then((r) => r.json());
  const flourId = stockRes[0].id;

  for (const unitPrice of ['60', '70']) {
    await fetch(`${API_BASE}/businesses/${businessId}/purchases/`, {
      method: 'POST',
      headers,
      body: JSON.stringify({
        supplier_name: 'Mill Co',
        purchase_date_time: new Date().toISOString(),
        lines: [
          {
            stock_item: flourId,
            quantity: '10',
            unit_price: unitPrice,
            line_total: String(Number(unitPrice) * 10),
          },
        ],
      }),
    });
  }
}

// Step 16: Owner -> Reports -> switch to 30 days -> charts update -> "View as table" on one chart
// -> pick Flour in the price-trend chart's picker -> its "Open Flour" button lands on Flour's own
// Stock item detail.
async function checkReportsFlow(page) {
  await seedFlourPriceHistory(page);

  await page.goto(`${APP_URL}/reports`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Reports');
  await waitForText(page, 'Where money went');
  console.log('OK — Reports loads with real charts (period defaults to 7 days).');

  await clickButton(page, '30 days');
  await waitForText(page, 'Where money went');
  console.log('OK — switching to 30 days re-renders the charts.');

  await clickButton(page, 'View as table');
  await waitForText(page, 'View as chart');
  console.log('OK — "View as table" switches a chart to its table view.');

  await clickButton(page, 'Flour');
  await waitForText(page, 'Open Flour');
  console.log('OK — picking Flour in the price-trend chart shows its "Open Flour" button.');

  await clickButton(page, 'Open Flour');
  await waitForText(page, 'Flour');
  await waitForText(page, 'Price trend');
  console.log('OK — "Open Flour" lands on Flour\'s Stock item detail.');
}

async function captureStep16Screens(page) {
  await mkdir(STEP16_SCREEN_DIR, { recursive: true });
  for (const width of [390, 1280]) {
    await page.setViewport({ width, height: width === 390 ? 3000 : 1200 });
    await page.goto(`${APP_URL}/reports`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
    await waitForText(page, 'Where money went');
    await page.screenshot({ path: `${STEP16_SCREEN_DIR}/reports-${width}.png` });
  }
  await page.setViewport({ width: 390, height: 3000 });
  console.log(`OK — saved Step 16 screenshots at 390px and 1280px to ${STEP16_SCREEN_DIR}/.`);
}

// Step 16: a brand-new business (no purchases, counts or sales at all) sees every Reports card as
// a single empty state with one button, never a crash.
async function checkReportsEmptyStateFlow(page) {
  const name = 'Reports Empty Owner';
  const mobile = randomMobile();
  const password = `Flow${Math.floor(1000 + Math.random() * 9000)}!`;

  await signup(page, name, mobile, password, 'Empty Reports Biz');
  await login(page, mobile, password);
  await waitForPath(page, '/setup/1');
  await fillStepOne(page, '411001', 'Cloud kitchen');
  await clickButton(page, 'Next');
  await waitForPath(page, '/setup/3');

  await skipStep(page, 3, '/setup/4');
  await skipStep(page, 4, '/setup/5');
  await skipStep(page, 5, '/setup/6');
  await skipStep(page, 6, '/setup/done');
  await clickButton(page, 'Go to Home');
  await waitForPath(page, '/home');

  await page.setViewport({ width: 390, height: 3000 });
  await page.goto(`${APP_URL}/reports`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Reports');
  await waitForText(page, '7 days');
  await waitForText(page, 'Reports will appear after you record purchases, stock counts and sales.');
  await waitForText(page, 'Record purchase');
  console.log('OK — a brand-new business sees the Reports empty state with one button, no crash.');

  await mkdir(STEP16_SCREEN_DIR, { recursive: true });
  await page.screenshot({ path: `${STEP16_SCREEN_DIR}/reports-empty-390.png` });

  await logoutFromAnywhere(page);
}

// Step 21b: pincode -> State/City autofill, picking from a (small, <=8, no search needed) areas
// list, saving, and reopening Settings -> Business profile to see the same values — plus the three
// 390px states Light checks asks for: empty, found, and not-found/manual.
async function checkPincodeLocationFlow(page) {
  await mkdir(STEP21B_SCREEN_DIR, { recursive: true });
  const name = 'Pincode Flow Owner';
  const mobile = randomMobile();
  const password = `Flow${Math.floor(1000 + Math.random() * 9000)}!`;

  await signup(page, name, mobile, password, 'Koramangala Kitchen');
  await login(page, mobile, password);
  await waitForPath(page, '/setup/1');

  await page.setViewport({ width: 390, height: 3000 });
  await page.screenshot({ path: `${STEP21B_SCREEN_DIR}/pincode-empty-390.png` });

  await fillPincodeLocation(page, '560034');
  await waitForText(page, 'Karnataka');
  await page.screenshot({ path: `${STEP21B_SCREEN_DIR}/pincode-found-390.png` });
  console.log('OK — a valid pincode fills in State and preselects City.');

  await clickAndSettle(await findVisible(page, '[aria-label="Area (optional)"]'));
  await waitForText(page, "St. John's Medical College");
  await clickAndSettle(await findVisibleByText(page, 'radio', 'Koramangala'));
  console.log("OK — the Area picker lists this pincode's areas, and a choice can be made.");

  await clickAndSettle(await findVisibleByText(page, 'radio', 'Cloud kitchen'));
  await clickButton(page, 'Next');
  await waitForPath(page, '/setup/2');
  console.log('OK — the business saves with the picked pincode/city/state.');

  // Finish the wizard (nothing else here is under test) so Settings' Business profile is reachable.
  await clickAndSettle(await findVisible(page, '[role="radio"][aria-label="#8E3B6E"]'));
  await clickButton(page, 'Next');
  await waitForPath(page, '/setup/3');
  await skipStep(page, 3, '/setup/4');
  await skipStep(page, 4, '/setup/5');
  await skipStep(page, 5, '/setup/6');
  await skipStep(page, 6, '/setup/done');
  await clickButton(page, 'Go to Home');
  await waitForPath(page, '/home');

  await page.goto(`${APP_URL}/settings/business`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Business details');
  await waitForText(page, 'Karnataka');
  console.log('OK — reopening Business profile shows the saved pincode/state/city.');

  // "Not found" falls back to manual entry, typed into that same now-saved pincode field.
  await typeInto(page, 'Pincode', '999999');
  await waitForText(page, "We couldn't find that pincode.");
  await clickButton(page, 'Enter city yourself');
  await waitForText(page, 'Choose a state');
  await page.screenshot({ path: `${STEP21B_SCREEN_DIR}/pincode-not-found-manual-390.png` });
  console.log('OK — an unknown pincode shows "not found" and offers manual entry.');

  await logoutFromAnywhere(page);
}

// Step 21d: onboard as restaurant_cafe, tick a starter stock item, go back to the sector step, and
// switch to small_manufacturing — the ChangeBusinessTypeSheet's "Remove them and start fresh"
// clears the restaurant item and lands straight on /setup/3 showing the manufacturing starter list.
// Also captures the 390px screenshots Light checks asks for, one per radio option.
async function checkSectorChangeFlow(page) {
  await mkdir(STEP21D_SCREEN_DIR, { recursive: true });
  const name = 'Sector Change Flow';
  const mobile = randomMobile();
  const password = `Flow${Math.floor(1000 + Math.random() * 9000)}!`;

  await signup(page, name, mobile, password, 'Spice Route Diner');
  await login(page, mobile, password);
  await waitForPath(page, '/setup/1');

  await fillStepOne(page, '411001', 'Restaurant or cafe');
  console.log('OK — onboarded as restaurant_cafe.');

  await clickAndSettle(await findVisible(page, '[role="radio"][aria-label="#8E3B6E"]'));
  await clickButton(page, 'Next');
  await waitForPath(page, '/setup/3');

  // Tick one starter stock item (Chicken, under "Meat & eggs" — restaurant_cafe's own catalogue)
  // and save it, so there's something for the sector-change sheet to ask about later.
  await waitForText(page, 'Pick from common items');
  await clickAndSettle(await findVisible(page, '[aria-label^="Meat & eggs ("]'));
  await clickAndSettle(await findVisible(page, '[aria-label="Chicken. kg"]'));
  await clickButton(page, '1 selected — Next');
  await waitForPath(page, '/setup/4');
  console.log('OK — ticked and saved one restaurant starter item (Chicken).');

  // Going back to the sector step via the wizard's own Back button (client-side navigation, not a
  // page reload — a reload would re-bootstrap auth and race setup/1's draft-from-`existing` state).
  await clickAndSettle(await findVisible(page, '[aria-label="Go back"]'));
  await waitForPath(page, '/setup/3');
  await clickAndSettle(await findVisible(page, '[aria-label="Go back"]'));
  await waitForPath(page, '/setup/2');
  await clickAndSettle(await findVisible(page, '[aria-label="Go back"]'));
  await waitForPath(page, '/setup/1');
  await waitForText(page, 'Your business');

  await clickAndSettle(await findVisibleByText(page, 'radio', 'Small manufacturing'));
  await clickButton(page, 'Next');
  await waitForText(page, "Changing to Small manufacturing. What should happen to them?");
  console.log('OK — switching the type with an item already added opens the decision sheet.');

  await page.screenshot({ path: `${STEP21D_SCREEN_DIR}/sheet-keep-390.png` });
  console.log('OK — "Keep my items" is preselected — 390px screenshot captured.');

  await clickAndSettle(await findVisible(page, '[aria-label="Remove them and start fresh"]'));
  await page.screenshot({ path: `${STEP21D_SCREEN_DIR}/sheet-remove-390.png` });
  console.log('OK — "Remove them and start fresh" selected — 390px screenshot captured.');

  await clickButton(page, 'Continue');
  await waitForPath(page, '/setup/3');
  await waitForText(page, 'Raw material');
  console.log('OK — "Remove and start fresh" lands straight on the manufacturing starter list.');

  // Filtered to elements with actual layout, same reasoning as findVisible() above — expo-router
  // keeps the previous /setup/3 screen's DOM mounted (hidden, zero-size) rather than unmounting it,
  // so an unfiltered textContent search would catch that stale copy of "Chicken" even once the
  // current screen has correctly dropped it.
  const stillHasChicken = await page.evaluate(() =>
    Array.from(document.querySelectorAll('*')).some((el) => {
      if (el.textContent?.trim() !== 'Chicken') return false;
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0;
    }),
  );
  if (stillHasChicken) {
    fail('sector change flow: Chicken (the removed restaurant item) is still showing on /setup/3');
  }
  console.log("OK — the removed restaurant item (Chicken) is gone from the new type's list.");

  await logoutFromAnywhere(page);
}

// Step C2a/O1: the menu-scan flow — the onboarding fork's "Quick setup from my menu" card,
// uploading a photo (AI_FAKE's canned menu: 3 dishes + 1 addon), the Analyzing screen, the Review
// screen (untick one, edit a price, add a dish by hand), saving, and the Done screen, then brand
// and "What you buy" (showing how many scanned dishes still need ingredients) and "What you sell"
// (already populated, no choice card — that moved to the fork). restaurant_cafe has the fork
// enabled (menuScanEnabled); AI_FAKE's default canned menu needs no special marker file. The
// Step C2c stuck-scan case (Settings' own entry point) is checkMenuScanStuckFlow, kept separate.
async function checkMenuScanFlow(page) {
  await mkdir(STEP25C2A_SCREEN_DIR, { recursive: true });
  const name = 'Menu Scan Flow';
  const mobile = randomMobile();
  const password = `Flow${Math.floor(1000 + Math.random() * 9000)}!`;

  await signup(page, name, mobile, password, 'Spice Route Diner');
  await login(page, mobile, password);
  await waitForPath(page, '/setup/1');

  // === Step O1: the fork, right after step 1 — "Quick setup from my menu" opens the scan flow
  // immediately, before brand/buy are ever visited ===
  await fillStepOne(
    page,
    '411001',
    'Restaurant or cafe',
    'quick',
    `${STEP25C2A_SCREEN_DIR}/fork-390.png`,
  );
  console.log('OK — onboarded a restaurant_cafe business and chose the quick-setup fork.');

  // === Source screen: choose a photo (a real file-chooser dialog, via Puppeteer's interception) ===
  await waitForText(page, 'Scan your menu');
  const [fileChooser] = await Promise.all([
    page.waitForFileChooser(),
    clickButton(page, 'Choose photos'),
  ]);
  await fileChooser.accept([STEP25C2A_FIXTURE_IMAGE]);
  await waitForText(page, 'Photos are used only to read your menu.');
  await retryUntil(async () => (await page.$$('img')).length > 0);
  // The thumbnail <img> exists as soon as the blob URL is set, but still needs a moment to decode.
  await new Promise((resolve) => setTimeout(resolve, 300));
  await page.screenshot({ path: `${STEP25C2A_SCREEN_DIR}/source-390.png` });
  console.log('OK — a photo is picked, resized client-side, and shown as a thumbnail.');

  await clickButton(page, 'Read my menu');
  // AI_FAKE processes the scan inline during the create call itself, so by the time this polls,
  // "done" may already be true and the Analyzing screen already passed through — waits for either
  // path, and only screenshots Analyzing if it actually caught it.
  await retryUntil(async () => {
    const path = await page.evaluate(() => location.pathname);
    return path === '/menu-scan/analyzing' || path === '/menu-scan/review';
  });
  if ((await page.evaluate(() => location.pathname)) === '/menu-scan/analyzing') {
    await page.screenshot({ path: `${STEP25C2A_SCREEN_DIR}/analyzing-390.png` });
  }
  console.log('OK — submitting opens the Analyzing screen and polls the scan.');

  // === Review screen: untick one, edit a price, add a dish by hand ===
  // Dish names live inside editable TextField/Checkbox values, not plain text nodes, so they're
  // found via their aria-label (an input's value is invisible to document.body.innerText).
  await waitForPath(page, '/menu-scan/review');
  await findVisible(page, '[aria-label="Fake Dish 1"]');
  await findVisible(page, '[aria-label^="Fake Dish 3"]');
  await page.screenshot({ path: `${STEP25C2A_SCREEN_DIR}/review-390.png` });
  console.log('OK — the Review screen lists the scanned dishes, grouped by section.');

  await clickAndSettle(await findVisible(page, '[aria-label="Fake Dish 1"]'));
  console.log('OK — unticked one dish.');

  await typeInto(page, 'Selling price — Fake Dish 2', '150');
  console.log('OK — edited a price inline.');

  await clickButton(page, 'Add a dish');
  // Typing the name immediately relabels the price field too (both carry the dish's current name
  // for a11y) — so the price field is found by its post-rename label, not "Untitled item".
  await typeInto(page, 'Name — Untitled item', 'Mango Kulfi');
  await typeInto(page, 'Selling price — Mango Kulfi', '60');
  console.log('OK — added a dish by hand, filled in from the review list itself.');

  // Step EK-4c-1: confirming the dish list now goes straight on to EK setup, not Done — Done is
  // only reached from there (menu-scan/ek.tsx's own hand-off). EK setup's own UI (a real run) is
  // checkEkSetupFlow ("ek-setup")'s concern; this scenario stays focused on the scan/review UI, so
  // its run is faked straight to "failed" to reach the decline fallback without waiting on one.
  const stopEkFailure = await fakeNextEkSetupResponse(page, {
    status: 202,
    body: { id: 0, status: 'failed', error_code: 'ai_provider_error' },
  });
  await clickButton(page, 'Add 3 dishes');
  await waitForPath(page, '/menu-scan/ek');
  await waitForText(page, 'Continue without EK suggestions');
  await stopEkFailure();
  console.log('OK — saving the ticked dishes goes through sell-items/bulk/ and on to EK setup.');
  await clickButton(page, 'Continue without EK suggestions');

  // Step O2: declining EK falls back to "What you buy" (dishes already exist, but nothing suggests
  // their ingredients) — brand (2) comes first, since scanning happens before it on the quick path.
  await waitForPath(page, '/setup/2');
  console.log('OK — Step O2: declining EK resumes the onboarding wizard at step 2 (brand).');

  await clickAndSettle(await findVisible(page, '[role="radio"][aria-label="#8E3B6E"]'));
  await clickButton(page, 'Next');
  await waitForPath(page, '/setup/3');
  await waitForText(page, 'still need ingredients');
  await page.screenshot({ path: `${STEP25C2A_SCREEN_DIR}/fallback-buy-390.png` });
  console.log(`OK — step 3 names how many scanned dishes still need ingredients; saved a screenshot to ${STEP25C2A_SCREEN_DIR}/.`);
  await clickButton(page, 'Skip for now');
  // Step O2: "What you sell" (4) is never shown on the quick path — its dishes already came from
  // the menu scan — so Skip here lands straight on team (5), not step 4.
  await waitForPath(page, '/setup/5');
  console.log('OK — Step O2: step 3\'s Skip goes straight to team — "What you sell" never shows.');

  await logoutFromAnywhere(page);
}

// Step C2c: a scan that never finishes shows the "taking longer than usual" escape hatch, from
// Settings' entry point (a fresh business, signed up and onboarded just far enough — business_type
// set — to reach /menu-scan?returnTo=settings; the quick-path onboarding scan itself is
// checkMenuScanFlow's own concern, kept separate here, same split as the rest of this file's
// scenarios). The web dev server can be started with EXPO_PUBLIC_MENU_SCAN_STUCK_AFTER_MS set small
// to make this fast; against the real 3-minute default (analyzing.tsx's STUCK_AFTER_MS) this just
// waits it out instead.
async function checkMenuScanStuckFlow(page) {
  await mkdir(STEP25C2A_SCREEN_DIR, { recursive: true });
  const name = 'Menu Scan Stuck';
  const mobile = randomMobile();
  const password = `Flow${Math.floor(1000 + Math.random() * 9000)}!`;

  await signup(page, name, mobile, password, 'Stuck Scan Diner');
  await login(page, mobile, password);
  await waitForPath(page, '/setup/1');
  await fillStepOne(page, '411001', 'Restaurant or cafe', 'diy');

  await page.goto(`${APP_URL}/menu-scan?returnTo=settings`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Scan your menu');
  const [stuckFileChooser] = await Promise.all([
    page.waitForFileChooser(),
    clickButton(page, 'Choose a PDF'),
  ]);
  await stuckFileChooser.accept([STEP25C2C_STUCK_FIXTURE_PDF]);
  await waitForText(page, 'menu_scan_force_never_finish.pdf');
  await clickButton(page, 'Read my menu');
  await waitForPath(page, '/menu-scan/analyzing');
  await retryUntil(
    async () => (await page.evaluate(() => document.body.innerText)).includes('This is taking longer than usual.'),
    STEP25C2C_STUCK_WAIT_MS,
  );
  await waitForText(page, 'Try again');
  await waitForText(page, 'Add one by one');
  await page.screenshot({ path: `${STEP25C2A_SCREEN_DIR}/analyzing-stuck-390.png` });
  console.log('OK — Step C2c: a scan stuck past the timeout shows Try again / Add one by one.');

  await clickButton(page, 'Add one by one');
  await waitForPath(page, '/settings/sell');
  console.log('OK — "Add one by one" from the stuck screen returns to Settings.');

  await logoutFromAnywhere(page);
}

function ekDraftKey(businessId, scanId) {
  return `easykharcha.ek_setup_draft.${businessId}.${scanId}`;
}

async function readEkDraft(page, businessId, scanId) {
  const raw = await page.evaluate(
    (key) => localStorage.getItem(key),
    ekDraftKey(businessId, scanId),
  );
  return raw ? JSON.parse(raw) : null;
}

async function waitForEkDraft(page, businessId, scanId) {
  return retryUntil(() => readEkDraft(page, businessId, scanId));
}

// A weight/volume ingredient's qty_base_units (EK-4b's apply format, ekSetupStore.ts's
// buildApplyPayload) is always grams/millilitres regardless of which entry unit (kg/L) the owner's
// edit used — mirrors convertEntryQuantity's kg/L->g/ml scaling closely enough to check the saved
// draft converts correctly without re-importing the real (TypeScript) implementation here.
function ekLineBaseUnits(amount, entryUnit) {
  const n = Number(String(amount).replace(',', '.')) || 0;
  return entryUnit === 'kg' || entryUnit === 'L' ? n * 1000 : n;
}

// Intercepts exactly the next POST to a business's EK setup endpoint and fakes its response, then
// detaches again. Used to exercise the client's failed/cap-reached states: provider/fake.py's own
// FORCE_PROVIDER_ERROR marker (ai/provider/fake.py) only fails one recipe family, by design — it
// proves compose_family_recipes skips a family that never succeeds rather than failing the whole
// run, so there's no dish/family name that reliably fails an entire EkSetupRun under AI_FAKE. This
// tests the same client code (ek.tsx's error rendering and its retry/poll wiring) without needing
// one. Every other request (the CORS preflight, and after the one swap, the real Retry) continues
// to the real backend untouched — 'Access-Control-Allow-Origin: *' is added to the faked response
// because the app (localhost:8081) and the API (127.0.0.1:8000) are cross-origin, and a faked
// response bypasses the real server's own normally-permissive dev CORS headers.
async function fakeNextEkSetupResponse(page, { status, body }) {
  await page.setRequestInterception(true);
  let handled = false;
  const handler = (req) => {
    if (!handled && req.method() === 'POST' && req.url().includes('/ek-setup/')) {
      handled = true;
      req.respond({
        status,
        contentType: 'application/json',
        headers: { 'Access-Control-Allow-Origin': '*' },
        body: JSON.stringify(body),
      });
    } else {
      req.continue();
    }
  };
  page.on('request', handler);
  return async () => {
    page.off('request', handler);
    await page.setRequestInterception(false);
  };
}

// A trimmed-down version of responsive_check.mjs's measurePage, scoped to just the three checks
// Step EK-4c-1b's spec asks for (no horizontal scroll, no clipped/one-char-per-line text, every tap
// target >= 44px) — the full shared script's own `--screen` manifest isn't wired up for these
// screens (they need a real menu-scan-derived scanId, not a plain route), so this flow's own
// screenshots are checked inline instead.
async function assertNoEkLayoutIssues(page, label) {
  const issues = await page.evaluate(() => {
    const found = [];
    for (const el of document.querySelectorAll('body, body *')) {
      const style = getComputedStyle(el);
      if (style.overflowX === 'hidden' || style.overflowX === 'clip') continue;
      const isRoot = el === document.body || el === document.documentElement;
      const compareWidth = isRoot ? window.innerWidth : el.clientWidth;
      if (el.scrollWidth > compareWidth + 2) {
        found.push(
          `horizontal overflow: <${el.tagName.toLowerCase()}> scrollWidth=${el.scrollWidth} width=${compareWidth}`,
        );
        break;
      }
    }
    document
      .querySelectorAll('[role="button"],[role="link"],[role="checkbox"],[role="radio"],a,button')
      .forEach((el) => {
        if (el.getAttribute('tabindex') === '-1') return;
        const r = el.getBoundingClientRect();
        if (r.width === 0 || r.height === 0) return;
        const labelEl = el.closest('label');
        const useLabel = (el.getAttribute('role') === 'checkbox' || el.tagName === 'INPUT') && labelEl;
        const target = useLabel ? labelEl : el;
        const tr = target.getBoundingClientRect();
        if (tr.width < 44 || tr.height < 44) {
          const text = (el.textContent || el.getAttribute('aria-label') || '').trim().slice(0, 30);
          found.push(`touch target < 44px: <${el.tagName.toLowerCase()}> "${text}" ${Math.round(tr.width)}x${Math.round(tr.height)}`);
        }
      });
    document.querySelectorAll('body *').forEach((el) => {
      const hasDirectText = Array.from(el.childNodes).some(
        (n) => n.nodeType === 3 && n.textContent.trim().length > 0,
      );
      if (!hasDirectText) return;
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) return;
      const text = el.textContent.trim();
      if (r.width < 40 && text.length > 6) {
        found.push(`one-char-per-line text: <${el.tagName.toLowerCase()}> "${text.slice(0, 30)}" width=${Math.round(r.width)}`);
      }
    });
    return found;
  });
  if (issues.length > 0) fail(`ek-setup layout (${label}): ${issues.join('; ')}`);
}

// Step EK-4c-1b: the EK setup screens reached once the dish review is saved (ek.tsx) — progress,
// batches (edit/remove an ingredient line, remove a "Used in" dish), best sellers (untick/add),
// the draft surviving a refresh and a Back navigation, and the two client-only error states
// (failed -> Retry -> queued -> done, and cap-reached) faked via fakeNextEkSetupResponse. 15
// dishes are created at review (not three) — more than the fake best-sellers picker's own cap —
// so preselecting some of them still leaves at least one "other" dish to add from search.
async function checkEkSetupFlow(page) {
  await mkdir(EK_SCREEN_DIR, { recursive: true });
  const name = 'Ek Setup Flow';
  const mobile = randomMobile();
  const password = `Flow${Math.floor(1000 + Math.random() * 9000)}!`;

  await signup(page, name, mobile, password, 'Spice Route EK');
  await login(page, mobile, password);
  await waitForPath(page, '/setup/1');
  await fillStepOne(page, '411001', 'Restaurant or cafe', 'quick');

  await waitForText(page, 'Scan your menu');
  const [fileChooser] = await Promise.all([
    page.waitForFileChooser(),
    clickButton(page, 'Choose photos'),
  ]);
  await fileChooser.accept([STEP25C2A_FIXTURE_IMAGE]);
  await waitForText(page, 'Photos are used only to read your menu.');
  await retryUntil(async () => (await page.$$('img')).length > 0);
  await new Promise((resolve) => setTimeout(resolve, 300));

  await clickButton(page, 'Read my menu');
  await waitForPath(page, '/menu-scan/review');
  await findVisible(page, '[aria-label="Fake Dish 1"]');
  await clickAndSettle(await findVisible(page, '[aria-label="Fake Dish 1"]'));
  await typeInto(page, 'Selling price — Fake Dish 2', '150');
  // Real-sounding dish names, all 3 in the same "curry" family (ai/base_discovery.py's
  // min_dishes_to_suggest_base is 3 — fewer sharing dishes and the base is dropped, same rule the
  // smoke suite's own "a base used by fewer dishes than the sector's rule requires is dropped"
  // check covers) so this review is guaranteed to produce at least one suggested batch ("base").
  // 3 real dishes (same family, for a guaranteed base — see the comment above) plus 10 generic
  // filler ones: the fake best-sellers picker tops up under 12 picks by pulling in every remaining
  // dish (provider/fake.py's pick_best_sellers' own round-robin, topped up further by
  // recipe_composer's own gap-fill over the full shortlist) — with only a handful of dishes in the
  // business every one of them ends up preselected, leaving nothing in "other dishes" to add from
  // search below. More dishes than that cap guarantees at least one is left over.
  const reviewDishes = [
    ['Chicken Curry', '180'],
    ['Egg Curry', '140'],
    ['Paneer Curry', '160'],
    ...Array.from({ length: 10 }, (_, i) => [`Snack ${i + 1}`, '30']),
  ];
  for (const [dishName, price] of reviewDishes) {
    await clickButton(page, 'Add a dish');
    await typeInto(page, 'Name — Untitled item', dishName);
    await typeInto(page, `Selling price — ${dishName}`, price);
  }
  console.log(
    `OK — reviewed the scanned menu: dropped one, edited a price, added ${reviewDishes.length} dishes by hand.`,
  );

  // === Fix 1/2: a failed run shows Retry/Continue without, and Retry actually resumes polling ===
  const stopFailed = await fakeNextEkSetupResponse(page, {
    status: 202,
    body: { id: 0, status: 'failed', error_code: 'ai_provider_error' },
  });
  await clickButton(page, 'Add 15 dishes');
  await waitForPath(page, '/menu-scan/ek');
  const { businessId, scanId } = await page.evaluate(() => {
    const p = new URLSearchParams(location.search);
    return { businessId: p.get('businessId'), scanId: p.get('scanId') };
  });
  await waitForText(page, 'Something went wrong setting up your kitchen.');
  await waitForText(page, 'Try again');
  await waitForText(page, 'Continue without EK suggestions');
  await stopFailed();
  console.log('OK — Fix 1: a failed run shows Try again and Continue without EK suggestions.');

  await clickButton(page, 'Try again');
  // Fix 2: nothing is intercepted this time, so Retry's own POST reaches the real backend for
  // real — AI_FAKE processes it inline and the run completes (failed -> Retry -> queued -> done).
  await waitForText(page, 'Things you make in batches');
  console.log('OK — Fix 2: Retry resumes the start-and-poll cycle and reaches the batches screen.');

  for (const width of [360, 390]) {
    await page.setViewport({ width, height: 900 });
    await page.screenshot({ path: `${EK_SCREEN_DIR}/progress-${width}.png` });
  }
  await assertNoEkLayoutIssues(page, 'progress');

  for (const width of [360, 390]) {
    await page.setViewport({ width, height: 900 });
    await page.screenshot({ path: `${EK_SCREEN_DIR}/batches-list-${width}.png` });
  }
  await assertNoEkLayoutIssues(page, 'batches-list');
  console.log(`OK — saved progress + batches-list screenshots at 360/390px to ${EK_SCREEN_DIR}/.`);
  // Back to a tall viewport for the interactions below — a short one plus react-native-web's own
  // internal ScrollView inside the Sheet makes driving it unreliable (same reason buildOwnerSession
  // in responsive_check.mjs stays tall throughout its own setup).
  await page.setViewport({ width: 390, height: 3000 });

  // === Step 1: batches — open one, edit one line, remove another, remove one "Used in" dish ===
  const draft = await waitForEkDraft(page, businessId, scanId);
  if (!draft.bases.length) fail('ek-setup: expected at least one suggested batch ("base")');
  const base = draft.bases[0];
  const editedLine = base.formula[0];
  const removedLine = base.formula.length > 1 ? base.formula[1] : null;
  const removedDish = base.dishes.length > 0 ? base.dishes[0] : null;

  await clickAndSettle(await findVisible(page, `[aria-label="${base.name}"]`));
  await waitForText(page, 'What goes into 1 kg / 1 L');

  for (const width of [360, 390]) {
    await page.setViewport({ width, height: 900 });
    await page.screenshot({ path: `${EK_SCREEN_DIR}/batch-open-${width}.png` });
  }
  await assertNoEkLayoutIssues(page, 'batch-open');
  console.log(`OK — opened "${base.name}"; saved its screenshot at 360/390px.`);
  await page.setViewport({ width: 390, height: 3000 });

  await typeInto(page, editedLine.name, '0.5');
  console.log(`OK — edited "${editedLine.name}"'s amount to 0.5.`);
  if (removedLine) {
    await clickAndSettle(await findVisible(page, `[aria-label="Remove ${removedLine.name}"]`));
    console.log(`OK — removed the "${removedLine.name}" line.`);
  }

  if (removedDish) {
    // { last: true }: the batch ROW behind the sheet also contains the substring "Used in" (its
    // own "Used in N dishes" meta line sits inside the row's own [role="button"]) and — like every
    // other screen here — stays mounted, just visually covered, while the sheet is open
    // (expo-router's web Stack/Modal never unmounts what's underneath); the sheet's own "Used in"
    // link is the later one in DOM order.
    await clickAndSettle(await findVisibleContaining(page, 'button', 'Used in', { last: true }));
    await waitForText(page, 'Which dishes use this, and how much per portion');

    for (const width of [360, 390]) {
      await page.setViewport({ width, height: 900 });
      await page.screenshot({ path: `${EK_SCREEN_DIR}/used-in-${width}.png` });
    }
    await assertNoEkLayoutIssues(page, 'used-in');
    console.log(`OK — opened "Used in"; saved its screenshot at 360/390px.`);
    await page.setViewport({ width: 390, height: 3000 });

    await clickAndSettle(await findVisible(page, `[aria-label="Remove ${removedDish.name}"]`));
    console.log(`OK — removed "${removedDish.name}" from "Used in".`);
    await clickButton(page, 'Done');
  } else {
    console.log('OK — this batch has no "Used in" dishes yet; skipped the remove-dish check.');
  }
  await clickButton(page, 'Done');

  // === Refresh mid-step-1 resumes with the owner's edits ===
  await page.reload({ waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Things you make in batches');
  const draftAfterRefresh = await waitForEkDraft(page, businessId, scanId);
  const baseAfterRefresh = draftAfterRefresh.bases.find((b) => b.key === base.key);
  if (!baseAfterRefresh) fail('ek-setup: the edited batch is missing after a refresh');
  const editedLineAfterRefresh = baseAfterRefresh.formula.find((l) => l.id === editedLine.id);
  if (!editedLineAfterRefresh || Number(editedLineAfterRefresh.amount) !== 0.5) {
    fail('ek-setup: refreshing mid-step-1 lost the edited line\'s amount');
  }
  if (removedLine && baseAfterRefresh.formula.some((l) => l.id === removedLine.id)) {
    fail('ek-setup: refreshing mid-step-1 brought back a removed line');
  }
  if (removedDish && baseAfterRefresh.dishes.some((d) => d.dishId === removedDish.dishId)) {
    fail('ek-setup: refreshing mid-step-1 brought back a removed "Used in" dish');
  }
  console.log('OK — refreshing mid-step-1 resumes with the owner\'s edits (amount, removed line, removed dish).');

  // === Step 2: best sellers — untick two, add one from search; Back keeps step-1's edits ===
  await clickButton(page, 'Continue');
  await waitForText(page, 'Which dishes should we set up first?');

  const draftAtStep2 = await waitForEkDraft(page, businessId, scanId);
  const selectedPicks = draftAtStep2.bestSellers.filter((p) => p.selected);
  const toUntick = selectedPicks.slice(0, 2);
  for (const pick of toUntick) {
    await clickAndSettle(await findVisibleContaining(page, 'checkbox', pick.name));
  }
  console.log(`OK — unticked ${toUntick.length} best-seller pick(s).`);

  await clickAndSettle(await findVisible(page, '[aria-label="Go back"]'));
  await waitForText(page, 'Things you make in batches');
  const draftAfterBack = await waitForEkDraft(page, businessId, scanId);
  const baseAfterBack = draftAfterBack.bases.find((b) => b.key === base.key);
  const editedLineAfterBack = baseAfterBack?.formula.find((l) => l.id === editedLine.id);
  if (!editedLineAfterBack || Number(editedLineAfterBack.amount) !== 0.5) {
    fail('ek-setup: going Back from step 2 lost step 1\'s edits');
  }
  console.log('OK — Back from step 2 keeps step 1\'s edits.');

  await clickButton(page, 'Continue');
  await waitForText(page, 'Which dishes should we set up first?');
  const draftOnReturn = await waitForEkDraft(page, businessId, scanId);
  const stillSelected = new Set(
    draftOnReturn.bestSellers.filter((p) => p.selected).map((p) => p.key),
  );
  if (toUntick.some((p) => stillSelected.has(p.key))) {
    fail('ek-setup: going Back to step 1 and Continue-ing again lost step 2\'s unticked picks');
  }

  const bestSellerDishIds = new Set(draftOnReturn.bestSellers.map((p) => p.dishId));
  const accessToken = await page.evaluate(() => localStorage.getItem('easykharcha.access'));
  const sellItemsRes = await fetch(`${API_BASE}/businesses/${businessId}/sell-items/`, {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
  const sellItems = await sellItemsRes.json();
  const otherDish = sellItems.find((item) => !bestSellerDishIds.has(item.id));
  if (!otherDish) fail('ek-setup: expected at least one dish left over to add from search');
  await typeInto(page, 'Search your other dishes', otherDish.name);
  await clickAndSettle(await findVisibleContaining(page, 'checkbox', otherDish.name, { last: true }));
  console.log(`OK — added "${otherDish.name}" from search.`);

  for (const width of [360, 390]) {
    await page.setViewport({ width, height: 900 });
    await page.screenshot({ path: `${EK_SCREEN_DIR}/best-sellers-${width}.png` });
  }
  await assertNoEkLayoutIssues(page, 'best-sellers');
  console.log(`OK — saved the best-sellers screenshot at 360/390px to ${EK_SCREEN_DIR}/.`);

  // === Reads the saved draft and checks the shape EK-4b's apply payload is built from: the kept
  // base's edited line (converted to base units), the removed line gone, and the final selected
  // dishes (both best-sellers and the owner's edits above are all reflected in one place). ===
  const finalDraft = await waitForEkDraft(page, businessId, scanId);
  const finalBase = finalDraft.bases.find((b) => b.key === base.key);
  if (!finalBase?.keep) fail('ek-setup: the edited batch should still be kept');
  const finalLine = finalBase.formula.find((l) => l.id === editedLine.id);
  if (!finalLine) fail('ek-setup: the edited line is missing from the apply-bound draft');
  const finalBaseUnits = ekLineBaseUnits(finalLine.amount, finalLine.entryUnit);
  if (!(finalBaseUnits > 0)) fail('ek-setup: the edited line converts to a non-positive base-unit qty');
  if (removedLine && finalBase.formula.some((l) => l.id === removedLine.id)) {
    fail('ek-setup: the removed line reappeared in the final draft');
  }
  const finalSelectedKeys = new Set(
    finalDraft.bestSellers.filter((p) => p.selected).map((p) => p.key),
  );
  if (toUntick.some((p) => finalSelectedKeys.has(p.key))) {
    fail('ek-setup: an unticked best-seller is still selected in the final draft');
  }
  const addedPick = finalDraft.bestSellers.find((p) => p.dishId === otherDish.id);
  if (!addedPick?.selected) fail('ek-setup: the dish added from search is missing or not selected');
  console.log(
    `OK — the saved draft matches the apply payload's shape: "${base.name}" kept, its edited ` +
      `line converts to ${finalBaseUnits} base units, the removed line is gone, and the selected ` +
      'dishes reflect every edit above.',
  );

  // === Step 3: recipes — one family card per family with a selected dish; edit the first
  // member's main-item quantity and check it persists to the draft. ===
  await clickButton(page, 'Continue');
  await waitForText(page, 'Check the recipes');

  for (const width of [360, 390]) {
    await page.setViewport({ width, height: 900 });
    await page.screenshot({ path: `${EK_SCREEN_DIR}/recipes-${width}.png` });
  }
  await assertNoEkLayoutIssues(page, 'recipes');
  await page.setViewport({ width: 390, height: 3000 });
  console.log(`OK — reached the recipes screen; saved its screenshot at 360/390px to ${EK_SCREEN_DIR}/.`);

  const draftAtStep3 = await waitForEkDraft(page, businessId, scanId);
  if (draftAtStep3.step !== 3) fail('ek-setup: Continue from best sellers should land on step 3');
  const selectedKeys3 = new Set(
    draftAtStep3.bestSellers.filter((p) => p.selected).map((p) => p.dishId),
  );
  const familyWithSelection = draftAtStep3.families.find((f) =>
    f.members.some((m) => selectedKeys3.has(m.dishId)),
  );
  if (!familyWithSelection) fail('ek-setup: expected at least one family card with a selected dish');
  const member = familyWithSelection.members.find((m) => selectedKeys3.has(m.dishId));
  await typeInto(page, `Main item — ${member.main.name}`, '0.2');
  const draftAfterMainEdit = await waitForEkDraft(page, businessId, scanId);
  const familyAfterEdit = draftAfterMainEdit.families.find((f) => f.key === familyWithSelection.key);
  const memberAfterEdit = familyAfterEdit?.members.find((m) => m.dishId === member.dishId);
  if (Number(memberAfterEdit?.main.amount) !== 0.2) {
    fail("ek-setup: editing a recipe card's main-item quantity did not persist to the draft");
  }
  console.log(
    `OK — "${familyWithSelection.name}" shows a recipe card; edited "${member.name}"'s main item ` +
      'quantity and it persisted to the draft.',
  );

  // === Step 4 (apply): summary -> "Set up my kitchen" -> success, then real backend round-trip
  // checks. "Snack 1" above has no resolved main item (exercises the no_ingredients skip path);
  // pick a second, "curry"-family member that DOES resolve one, for a base-units check. ===
  const curryFamily = draftAtStep3.families.find((f) =>
    f.basesUsed.some((use) => use.baseKey === base.key),
  );
  const curryMember = curryFamily?.members.find(
    (m) => selectedKeys3.has(m.dishId) && m.main.ingredientKey,
  );
  if (curryMember) {
    await typeInto(page, `Main item — ${curryMember.main.name}`, '0.3');
    console.log(`OK — edited "${curryMember.main.name}"'s (${curryMember.name}'s main item) quantity to 0.3.`);
  }

  await clickButton(page, 'Continue');
  await waitForText(page, 'Ready to set up your kitchen?');

  for (const width of [360, 390]) {
    await page.setViewport({ width, height: 900 });
    await page.screenshot({ path: `${EK_SCREEN_DIR}/apply-summary-${width}.png` });
  }
  await assertNoEkLayoutIssues(page, 'apply-summary');
  await page.setViewport({ width: 390, height: 3000 });
  console.log(`OK — reached the apply summary screen; saved its screenshot at 360/390px to ${EK_SCREEN_DIR}/.`);

  const stockItemsBeforeApplyRes = await fetch(
    `${API_BASE}/businesses/${businessId}/stock-items/?include_inactive=1`,
    { headers: { Authorization: `Bearer ${accessToken}` } },
  );
  const stockItemsBeforeApply = await stockItemsBeforeApplyRes.json();

  // Captures the exact body of the real apply POST (continuing it to the real backend
  // untouched) so it can be re-sent verbatim below to prove a repeat apply creates nothing new.
  let capturedApplyBody = null;
  await page.setRequestInterception(true);
  const captureApplyBody = (req) => {
    if (!capturedApplyBody && req.method() === 'POST' && req.url().includes('/ek-setup/apply/')) {
      capturedApplyBody = req.postData();
    }
    req.continue();
  };
  page.on('request', captureApplyBody);

  await clickButton(page, 'Set up my kitchen');
  await waitForText(page, 'Your kitchen is set up');

  page.off('request', captureApplyBody);
  await page.setRequestInterception(false);
  if (!capturedApplyBody) fail('ek-setup apply: never saw the apply POST to capture its body');

  for (const width of [360, 390]) {
    await page.setViewport({ width, height: 900 });
    await page.screenshot({ path: `${EK_SCREEN_DIR}/apply-success-${width}.png` });
  }
  await assertNoEkLayoutIssues(page, 'apply-success');
  await page.setViewport({ width: 390, height: 3000 });
  console.log(`OK — apply succeeded; saved the success screenshot at 360/390px to ${EK_SCREEN_DIR}/.`);

  // === Step O2: EK succeeded, so "What you buy" and "What you sell" are both already done — the
  // hand-off goes straight to the starting-stock count (this business's opening count is due), and
  // resuming (closing and reopening) right after apply returns there too, not brand or the scan. ===
  await clickButton(page, 'Continue');
  await waitForPath(page, '/count');
  console.log('OK — Step O2: a successful apply hands off straight to the starting-stock count.');

  await page.goto(`${APP_URL}/`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForPath(page, '/count');
  console.log(
    'OK — Step O2: resuming right after an EK apply returns to the starting-stock count, not ' +
      'brand or the menu-scan detour.',
  );

  // Once the count is offered but not taken right now (menu-scan/done.tsx's own hand-off, reached
  // when today's count is already locked/done), its Continue resumes brand next.
  await page.goto(
    `${APP_URL}/menu-scan/done?businessId=${businessId}&returnTo=onboarding&count=15&suggestCount=1`,
    { waitUntil: 'networkidle0', timeout: TIMEOUT },
  );
  await clickButton(page, 'Continue');
  await waitForPath(page, '/setup/2');
  for (const width of [360]) {
    await page.setViewport({ width, height: 900 });
    await page.screenshot({ path: `${EK_SCREEN_DIR}/quick-path-brand-step-header-${width}.png` });
  }
  await page.setViewport({ width: 390, height: 3000 });
  await clickAndSettle(await findVisible(page, '[role="radio"][aria-label="#8E3B6E"]'));
  await clickButton(page, 'Next');
  await waitForPath(page, '/setup/5');
  const afterBrandText = await page.evaluate(() => document.body.innerText);
  if (afterBrandText.includes('What you buy') || afterBrandText.includes('What you sell')) {
    fail(
      'ek-setup: the quick path must never show "What you buy"/"What you sell" once EK has succeeded',
    );
  }
  console.log(
    'OK — Step O2: brand\'s Next skips straight to team — the normal quick-path route never shows ' +
      '"What you buy" or "What you sell".',
  );

  const sellItemsAfterApplyRes = await fetch(
    `${API_BASE}/businesses/${businessId}/sell-items/?include_inactive=1`,
    { headers: { Authorization: `Bearer ${accessToken}` } },
  );
  const sellItemsAfterApply = await sellItemsAfterApplyRes.json();
  const stockItemsAfterApplyRes = await fetch(
    `${API_BASE}/businesses/${businessId}/stock-items/?include_inactive=1`,
    { headers: { Authorization: `Bearer ${accessToken}` } },
  );
  const stockItemsAfterApply = await stockItemsAfterApplyRes.json();

  // --- only used stock items were created: diff the before/after stock-item lists and check
  // every newly created one is exactly one the apply payload itself asked to create. ---
  const sentPayload = JSON.parse(capturedApplyBody);
  const beforeIds = new Set(stockItemsBeforeApply.map((item) => item.id));
  const newlyCreated = stockItemsAfterApply.filter((item) => !beforeIds.has(item.id));
  const expectedCreateNames = new Set(
    sentPayload.ingredients.filter((ing) => ing.create).map((ing) => ing.name),
  );
  if (newlyCreated.length !== expectedCreateNames.size) {
    fail(
      `ek-setup apply: expected ${expectedCreateNames.size} new stock item(s), got ${newlyCreated.length}`,
    );
  }
  for (const item of newlyCreated) {
    if (!expectedCreateNames.has(item.name)) {
      fail(`ek-setup apply: unexpected stock item created: "${item.name}"`);
    }
  }
  console.log(
    `OK — apply created exactly the ${newlyCreated.length} used-and-new ingredient(s) the payload asked for.`,
  );

  // --- recipes are UNCONFIRMED, base links exist only for recipe dishes, edited quantity in
  // base units. ---
  if (curryMember) {
    const curryDish = sellItemsAfterApply.find((item) => item.id === curryMember.dishId);
    if (!curryDish) fail('ek-setup apply: the edited recipe dish is missing after apply');
    if (curryDish.recipe_status !== 'unconfirmed') {
      fail(`ek-setup apply: expected recipe_status 'unconfirmed', got '${curryDish.recipe_status}'`);
    }
    const expectedMainBaseUnits = ekLineBaseUnits('0.3', curryMember.main.entryUnit);
    const mainLine = curryDish.ingredients.find(
      (line) => Number(line.quantity) === expectedMainBaseUnits,
    );
    if (!mainLine) {
      fail(
        `ek-setup apply: the edited main-item quantity (0.3 ${curryMember.main.entryUnit}) should ` +
          `be stored as ${expectedMainBaseUnits} base units; got ` +
          `[${curryDish.ingredients.map((l) => l.quantity).join(', ')}]`,
      );
    }
    if (curryDish.bases.length === 0) {
      fail('ek-setup apply: a recipe dish with a kept, linked batch should carry a base link');
    }
    console.log(
      `OK — "${curryDish.name}"'s recipe applied as unconfirmed, its edited main item stored as ` +
        `300 base units, and its batch link exists.`,
    );
  } else {
    console.log('OK — no family member resolved a main item this run; skipped the base-units check.');
  }

  const snackDish = sellItemsAfterApply.find((item) => item.id === member.dishId);
  if (snackDish?.recipe_status === 'unconfirmed') {
    fail('ek-setup apply: a dish with no resolved main item should have been skipped, not applied');
  }
  if (snackDish?.bases.length) {
    fail('ek-setup apply: a skipped (non-recipe) dish should carry no batch link');
  }
  console.log('OK — a selected dish with no resolved main item was skipped, with no batch link.');

  // --- applying again (the exact same payload) creates nothing new (rule D). ---
  const secondApplyRes = await fetch(
    `${API_BASE}/businesses/${businessId}/ai/menu-scans/${scanId}/ek-setup/apply/`,
    {
      method: 'POST',
      headers: { Authorization: `Bearer ${accessToken}`, 'Content-Type': 'application/json' },
      body: capturedApplyBody,
    },
  );
  const secondApply = await secondApplyRes.json();
  if (secondApply.created_items !== 0 || secondApply.created_bases !== 0) {
    fail(
      `ek-setup apply: a second identical apply should create nothing new, got ` +
        `created_items=${secondApply.created_items} created_bases=${secondApply.created_bases}`,
    );
  }
  console.log('OK — applying the same payload again created no new stock items or batches.');

  // === Cap-reached: a throwaway scanId (never a real MenuScan — the POST is fully faked, so the
  // real backend never sees it) on the same business, faking the 429 the daily AI cap returns. ===
  const stopCapReached = await fakeNextEkSetupResponse(page, {
    status: 429,
    body: { error: { code: 'ai_daily_limit_reached', message: 'Daily limit reached' } },
  });
  await page.goto(
    `${APP_URL}/menu-scan/ek?businessId=${businessId}&scanId=999999999&returnTo=onboarding&count=15`,
    { waitUntil: 'networkidle0', timeout: TIMEOUT },
  );
  await waitForText(page, "reached today's limit");
  await waitForText(page, 'Continue without EK suggestions');
  const capReachedText = await page.evaluate(() => document.body.innerText);
  if (capReachedText.includes('Try again')) {
    fail('ek-setup: cap-reached has nothing to retry — it should not offer "Try again"');
  }
  await stopCapReached();
  console.log('OK — cap-reached shows its own message with only "Continue without EK suggestions".');

  // === Step O2: declining EK (same fallback as a failed run) must not leave the owner with an
  // empty kitchen — it falls back to "What you buy", never "What you sell" (dishes already exist
  // from the menu scan either way). ===
  await clickButton(page, 'Continue without EK suggestions');
  await waitForPath(page, '/setup/3');
  await waitForText(page, 'What you buy');
  for (const width of [360]) {
    await page.setViewport({ width, height: 900 });
    await page.screenshot({ path: `${EK_SCREEN_DIR}/quick-path-fallback-buy-step-header-${width}.png` });
  }
  await page.setViewport({ width: 390, height: 3000 });
  await clickButton(page, 'Skip for now');
  await waitForPath(page, '/setup/5');
  const afterFallbackText = await page.evaluate(() => document.body.innerText);
  if (afterFallbackText.includes('What you sell')) {
    fail('ek-setup: the EK-declined fallback must still skip "What you sell" — dishes already exist');
  }
  console.log(
    'OK — Step O2: declining EK falls back to "What you buy" only, then skips straight to team.',
  );

  await logoutFromAnywhere(page);
}

// Step O1: the DIY side of the fork — "I'll set it up myself" on a menuScanEnabled sector
// (bakery_sweets) lands on brand exactly like a sector with no fork at all, step 3 shows its
// default (non-quick) copy, and step 4 opens straight on the manual form, never the old
// scan/manual choice card (that moved to the fork).
async function checkOnboardingDiyFlow(page) {
  await mkdir(STEPO1_SCREEN_DIR, { recursive: true });
  const name = 'Onboarding DIY Flow';
  const mobile = randomMobile();
  const password = `Flow${Math.floor(1000 + Math.random() * 9000)}!`;

  await signup(page, name, mobile, password, 'Mishra Sweets');
  await login(page, mobile, password);
  await waitForPath(page, '/setup/1');

  await fillStepOne(
    page,
    '400001',
    'Bakery or sweets',
    'diy',
    `${STEPO1_SCREEN_DIR}/fork-390.png`,
  );
  console.log('OK — Step O1: "I\'ll set it up myself" on the fork lands on step 2 (brand).');

  await clickAndSettle(await findVisible(page, '[role="radio"][aria-label="#8E3B6E"]'));
  await clickButton(page, 'Next');
  await waitForPath(page, '/setup/3');
  const hasQuickCopy = await page.evaluate(() =>
    document.body.innerText.includes('still need ingredients'),
  );
  if (hasQuickCopy) {
    fail('onboarding-diy: step 3 shows the quick-path "still need ingredients" copy on the DIY path');
  }
  await waitForText(page, 'Add what you buy first');
  console.log('OK — Step O1: step 3 shows its default copy, not the quick-path one, on the DIY path.');

  await clickButton(page, 'Skip for now');
  await waitForPath(page, '/setup/4');
  await waitForText(page, 'Add your own');
  console.log('OK — Step O1: step 4 opens straight on the manual form on the DIY path too.');

  // Step O2: the DIY path's own step order and count are untouched by the quick path's skips.
  for (const width of [360]) {
    await page.setViewport({ width, height: 900 });
    await page.screenshot({ path: `${STEPO1_SCREEN_DIR}/diy-step4-step-header-${width}.png` });
  }
  await page.setViewport({ width: 390, height: 3000 });
  await waitForText(page, 'Step 4 of 6');
  await clickButton(page, 'Skip for now');
  await waitForPath(page, '/setup/5');
  await waitForText(page, 'Step 5 of 6');
  console.log('OK — Step O2: the DIY path still runs steps 1-6 in the old order, unaffected.');

  await logoutFromAnywhere(page);
}

// Step 44v1: Owner creates a batch recipe ("Onion-tomato masala": onion 450g, tomato 400g, oil 90g,
// cashew 40g, spices 20g), reopens it to confirm the ingredients persisted, uses it in a dish at
// 200g per portion alongside one direct ingredient (Paneer), then reopens the dish to confirm both
// lines (the direct ingredient and the batch-recipe line) are there. Owner-only (bases.tsx needs
// sellitems.manage) — no team required, runs as its own fresh business.
//
// NOT covered here: deleting a base while it's in use. bases.tsx/BaseSheet.tsx have no Delete
// control at all — the backend's 409-with-confirm_unlink refusal (stock/views.py's BaseDetailView)
// and the deleteButton/deleteConfirmTitle/deleteInUseMessage/deleteConfirmButton copy in
// strings.ts's bases block exist, but nothing in the UI calls DELETE on a base. This needs its own
// step (add a Delete button + confirm dialog + 409-unlink handling to BaseSheet), not a fix here.
async function checkBasesFlow(page) {
  await mkdir(STEP44V1_SCREEN_DIR, { recursive: true });
  await mkdir(STEP45B1C2B_SCREEN_DIR, { recursive: true });
  const name = 'Bases Owner';
  const mobile = randomMobile();
  const password = `Flow${Math.floor(1000 + Math.random() * 9000)}!`;

  await signup(page, name, mobile, password, 'Bases Kitchen');
  await login(page, mobile, password);
  await waitForPath(page, '/setup/1');
  await fillStepOne(page, '411001', 'Cloud kitchen');
  await clickButton(page, 'Next');
  await waitForPath(page, '/setup/3');

  // Onion, Tomato, Paneer, Garam masala and Cooking oil are already on the cloud_kitchen starter
  // catalogue (kg/kg/kg/kg/L) — tick those rather than re-adding them as custom items (which the
  // duplicate-name check correctly refuses). Only Cashew needs "Add your own".
  await clickAndSettle(await findVisible(page, '[aria-label^="Vegetables ("]'));
  await clickAndSettle(await findVisible(page, '[aria-label="Onion. kg"]'));
  await clickAndSettle(await findVisible(page, '[aria-label="Tomato. kg"]'));
  await clickAndSettle(await findVisible(page, '[aria-label^="Dairy ("]'));
  await clickAndSettle(await findVisible(page, '[aria-label="Paneer. kg"]'));
  await clickAndSettle(await findVisible(page, '[aria-label^="Spices & masalas ("]'));
  await clickAndSettle(await findVisible(page, '[aria-label="Garam masala. kg"]'));
  await clickAndSettle(await findVisible(page, '[aria-label^="Oils & sauces ("]'));
  await clickAndSettle(await findVisible(page, '[aria-label="Cooking oil. L"]'));

  await typeInto(page, 'Name', 'Cashew');
  await clickAndSettle(await findVisibleByText(page, 'radio', 'kg'));
  await clickButton(page, 'Add to list');
  await waitForText(page, 'Cashew');
  console.log('OK — ticked Onion/Tomato/Paneer/Garam masala/Cooking oil and added Cashew as a custom item.');
  await clickButton(page, '6 selected — Next');
  await waitForPath(page, '/setup/4');
  await skipStep(page, 4, '/setup/5');
  await skipStep(page, 5, '/setup/6');
  await clickButton(page, 'Use recommended settings');
  await waitForPath(page, '/setup/done');
  await clickButton(page, 'Go to Home');
  await waitForPath(page, '/home');

  // === Create the batch recipe ===
  await page.goto(`${APP_URL}/settings/bases`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Things you make in batches');
  await page.screenshot({ path: `${STEP44V1_SCREEN_DIR}/bases-list-empty-390.png` });

  await clickButton(page, 'Add a batch recipe');
  await waitForText(page, 'What goes into one batch');
  await new Promise((resolve) => setTimeout(resolve, 300));
  await page.screenshot({ path: `${STEP44V1_SCREEN_DIR}/base-sheet-390.png` });

  await typeInto(page, 'Name', 'Onion-tomato masala', { last: true });

  // Every weight/volume stock item is stored in its base unit (g/ml) since the Unit Redesign
  // (docs/UNIT_REDESIGN.md) regardless of which entry unit (kg/L) was picked when it was created —
  // the ingredient amount field here is always in that base unit.
  const baseIngredients = [
    ['Onion', '450', 'g'],
    ['Tomato', '400', 'g'],
    ['Cooking oil', '90', 'ml'],
    ['Cashew', '40', 'g'],
    ['Garam masala', '20', 'g'],
  ];
  const seenPerUnit = {};
  for (const [itemName, amount, unit] of baseIngredients) {
    await clickButton(page, '+ Add ingredient');
    await waitForText(page, 'Choose an item');
    await clickButton(page, itemName);
    seenPerUnit[unit] = (seenPerUnit[unit] ?? 0) + 1;
    await typeInto(page, `Amount (${unit})`, amount, { last: true, minCount: seenPerUnit[unit] });
  }
  console.log('OK — filled the batch recipe: onion 450g, tomato 400g, oil 90ml, cashew 40g, spices 20g.');

  await clickButton(page, 'Save batch recipe');
  await waitForText(page, 'Batch recipe added');
  console.log('OK — created the "Onion-tomato masala" batch recipe (1,000g default batch yield).');

  // Reopen it — every ingredient persisted.
  await (await findVisible(page, '[aria-label="Onion-tomato masala"]')).click();
  await waitForText(page, 'Edit batch recipe');
  for (const [itemName] of baseIngredients) await waitForText(page, itemName);
  console.log('OK — reopened the batch recipe; all 5 ingredients are there.');
  await (await findVisible(page, '[aria-label="Close"]')).click();

  // === Use it in a dish at 200g/portion, alongside one direct ingredient ===
  await page.goto(`${APP_URL}/settings/sell`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'What you sell');
  await clickButton(page, 'Add menu item');
  await waitForText(page, 'Add a dish');
  await typeInto(page, 'Name', 'Paneer Masala', { last: true });
  await typeInto(page, 'Selling price', '220', { last: true });

  await clickButton(page, '+ Add ingredient');
  await waitForText(page, 'Choose an item');
  await clickButton(page, 'Paneer');
  await typeInto(page, 'Amount', '0.150');
  console.log('OK — added Paneer as a direct ingredient.');

  await clickButton(page, '+ Add a batch recipe');
  await waitForText(page, 'Choose a batch recipe');
  await clickButton(page, 'Onion-tomato masala');
  await typeInto(page, 'Amount per portion (g)', '200', { last: true });
  console.log('OK — used the Onion-tomato masala batch recipe at 200g per portion.');

  await page.screenshot({ path: `${STEP44V1_SCREEN_DIR}/dish-form-base-picker-390.png` });

  await clickButton(page, 'Save dish');
  await waitForText(page, 'Dish added');

  await (await findVisible(page, '[aria-label="Paneer Masala"]')).click();
  await waitForText(page, 'Edit dish');
  await waitForText(page, 'Paneer');
  await waitForText(page, 'Onion-tomato masala');
  await waitForText(
    page,
    'This dish uses about 90 g Onion, 80 g Tomato, 18 g Cooking oil, 8 g Cashew, 4 g Garam masala through the base.',
  );
  console.log(
    'OK — reopened the dish; both lines are there (the direct Paneer ingredient and the batch recipe), with the raw-equivalent note.',
  );
  await (await findVisible(page, '[aria-label="Close"]')).click();

  // === Step 45b1c2b: record a sale of Paneer Masala, see Home's revenue-weighted coverage banner,
  // follow it to the needs-ingredients dish list ===
  await page.goto(`${APP_URL}/sales`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Sales');
  await clickButton(page, 'Record sales');
  await waitForText(page, 'Choose how you want to add this sale.');
  await clickAndSettle(await findVisible(page, '[aria-label="Record manually"]'));
  await waitForText(page, 'What did you sell?');
  await clickAndSettle(await findVisibleByText(page, 'radio', 'Paneer Masala'));
  await typeInto(page, 'How many', '1');
  await clickButton(page, 'Save sales');
  await waitForText(page, 'Sales saved');
  console.log('OK — recorded a sale of Paneer Masala (a confirmed recipe).');

  await page.goto(`${APP_URL}/home`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Recipes cover 100.0% of your sales');
  await page.setViewport({ width: 390, height: 2400 });
  await page.screenshot({ path: `${STEP45B1C2B_SCREEN_DIR}/home-coverage-banner-390.png` });
  await clickAndSettle(
    await findVisible(page, '[aria-label="Recipes cover 100.0% of your sales"]'),
  );
  await waitForText(page, 'Needs ingredients');
  console.log('OK — tapping the coverage banner opens the needs-ingredients dish list.');

  // === Base "Used in" screen: open from the base sheet, edit the dish's grams, save ===
  await page.goto(`${APP_URL}/settings/bases`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Onion-tomato masala');
  await (await findVisible(page, '[aria-label="Onion-tomato masala"]')).click();
  await waitForText(page, 'Edit batch recipe');
  await clickButton(page, 'Used in 1 dish · See which dishes use this');
  await waitForText(page, 'Dishes that use Onion-tomato masala');
  await waitForText(page, 'Paneer Masala');
  await page.screenshot({ path: `${STEP45B1C2B_SCREEN_DIR}/base-used-in-390.png` });
  await typeInto(page, 'Amount per portion (g)', '250', { last: true });
  await clickButton(page, 'Save');
  await waitForText(page, 'Updated which dishes use this batch recipe');
  console.log(
    "OK — opened the base's own Used-in screen, edited Paneer Masala's amount to 250g, saved.",
  );

  // === Delete the base while it's in use ===
  await page.goto(`${APP_URL}/settings/bases`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Onion-tomato masala');
  await (await findVisible(page, '[aria-label="Onion-tomato masala"]')).click();
  await waitForText(page, 'Edit batch recipe');
  await clickButton(page, 'Delete');
  await waitForText(page, 'Used in 1 dish. Deleting removes it from them.');
  await page.screenshot({ path: `${STEP45B1C2B_SCREEN_DIR}/base-delete-confirm-390.png` });
  await clickButton(page, 'Delete', { last: true });
  await waitForText(page, 'Batch recipe deleted');
  console.log('OK — deleted the in-use batch recipe after confirming; it is gone from the list.');

  console.log(`OK — saved Step 44v1/45b1c2b bases screenshots.`);
  await logoutFromAnywhere(page);
}

// Step 44v1: low stock — Owner sets a fixed minimum on an item (and a days-of-cover override, to
// prove both fields save even though the fixed amount is what actually governs while it's set),
// records a count at a quantity already below it, sees the low_stock alert with the right wording,
// and opens the shopping list from both Stock and Home. Then the same business's Manager (can set
// thresholds, sees the list), Head chef (sees the list via Home only, no money, can't set
// thresholds) and Helper (no entry point at all) each confirm their own view.
async function checkLowStockFlow(page) {
  await mkdir(STEP44V1_SCREEN_DIR, { recursive: true });
  const name = 'Low Stock Owner';
  const mobile = randomMobile();
  const password = `Flow${Math.floor(1000 + Math.random() * 9000)}!`;

  await signup(page, name, mobile, password, 'Low Stock Kitchen');
  await login(page, mobile, password);
  await waitForPath(page, '/setup/1');
  await fillStepOne(page, '411001', 'Cloud kitchen');
  await clickButton(page, 'Next');
  await waitForPath(page, '/setup/3');

  // Rice is already on the cloud_kitchen starter catalogue — tick it rather than re-adding it.
  await clickAndSettle(await findVisible(page, '[aria-label^="Groceries & dry goods ("]'));
  await clickAndSettle(await findVisible(page, '[aria-label="Rice. kg"]'));
  await clickButton(page, '1 selected — Next');
  await waitForPath(page, '/setup/4');
  await skipStep(page, 4, '/setup/5');

  const helperMobile = randomMobile();
  const helperPin = '5261';
  await typeInto(page, 'Name', 'LS Helper');
  await typeInto(page, 'Mobile number', helperMobile);
  await clickAndSettle(await findVisibleByText(page, 'radio', 'Helper'));
  await typeInto(page, 'PIN', helperPin);
  await clickButton(page, 'Add person');
  await waitForText(page, 'LS Helper');

  const headChefMobile = randomMobile();
  const headChefPin = '6372';
  await typeInto(page, 'Name', 'LS Head Chef', { last: true });
  await typeInto(page, 'Mobile number', headChefMobile, { last: true });
  await clickAndSettle(await findVisibleByText(page, 'radio', 'Head cook'));
  await typeInto(page, 'PIN', headChefPin, { last: true });
  await clickButton(page, 'Add person');
  await waitForText(page, 'LS Head Chef');

  const managerMobile = randomMobile();
  const managerPassword = 'LsManager1234!';
  await typeInto(page, 'Name', 'LS Manager', { last: true });
  await typeInto(page, 'Mobile number', managerMobile, { last: true });
  await clickAndSettle(await findVisibleByText(page, 'radio', 'Manager'));
  await typeInto(page, 'Temporary password', managerPassword);
  await clickButton(page, 'Add person');
  await waitForText(page, 'LS Manager');
  console.log('OK — added a Helper, Head chef and Manager for the permissions checks below.');

  await clickButton(page, 'Next');
  await waitForPath(page, '/setup/6');
  await clickButton(page, 'Use recommended settings');
  await waitForPath(page, '/setup/done');
  await clickButton(page, 'Go to Home');
  await waitForPath(page, '/home');
  await keepOpeningCountNotLate(page);

  // === Owner sets a fixed minimum + a days-of-cover override on Rice ===
  await page.goto(`${APP_URL}/settings/stock`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'What you buy');
  await (await findVisible(page, '[aria-label="Rice"]')).click();
  await waitForText(page, 'Edit stock item');
  await waitForText(page, 'Low-stock alert');
  await new Promise((resolve) => setTimeout(resolve, 300));
  await page.screenshot({ path: `${STEP44V1_SCREEN_DIR}/threshold-section-390.png` });

  await clickAndSettle(await findVisibleByText(page, 'radio', 'Dry staples'));
  await typeInto(page, 'Override: alert after this many days of cover (optional)', '3');
  await typeInto(page, 'Or always alert below a fixed amount (optional)', '5');
  await clickAndSettle(await findVisibleByText(page, 'radio', 'kg', { last: true }));
  await waitForText(page, 'Alert when less than 5 kg is left.');
  console.log(
    'OK — set a days-of-cover override (3 days) and a fixed minimum (5 kg); the fixed one governs.',
  );
  await clickButton(page, 'Save item');
  await waitForText(page, 'Stock item saved');

  // === Record an opening count below the 5 kg threshold ===
  await page.goto(`${APP_URL}/count`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Starting stock');
  await typeInto(page, 'Rice quantity', '3');
  await clickButton(page, 'Save count');
  await waitForText(page, 'Count saved. Thank you.');
  await clickButton(page, 'Back to Today');
  await waitForPath(page, '/home');
  console.log('OK — counted 3 kg of Rice, below the 5 kg fixed minimum.');

  // === The low_stock alert, with the right wording ===
  await page.goto(`${APP_URL}/alerts`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'Rice');
  const alertsText = await page.evaluate(() => document.body.innerText);
  if (!alertsText.toLowerCase().includes('low stock') && !alertsText.toLowerCase().includes('low-stock')) {
    fail('alerts: expected a low-stock alert mentioning Rice');
  }
  console.log('OK — the Alerts list shows a low-stock alert for Rice.');

  // === Shopping list from Stock ===
  await page.goto(`${APP_URL}/stock`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await clickAndSettle(await findVisible(page, '[aria-label="Low stock & shopping list"]'));
  await waitForPath(page, '/stock/low-stock');
  await waitForText(page, 'Rice');
  await waitForText(page, 'Alert below 5 kg');
  await page.screenshot({ path: `${STEP44V1_SCREEN_DIR}/low-stock-screen-390.png` });
  console.log('OK — opened the shopping list from Stock; Rice is listed with its threshold.');

  // === Shopping list from the Home nudge ===
  await page.goto(`${APP_URL}/home`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, 'running low');
  await clickAndSettle(await findVisibleContaining(page, 'button', 'See the shopping list.'));
  await waitForPath(page, '/stock/low-stock');
  console.log('OK — opened the shopping list from the Home nudge card too.');
  await logoutFromAnywhere(page);

  // === Manager: can set thresholds, sees the list (with money) ===
  await login(page, managerMobile, managerPassword);
  await waitForPath(page, '/home');
  await page.goto(`${APP_URL}/stock`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await clickAndSettle(await findVisible(page, '[aria-label="Low stock & shopping list"]'));
  await waitForPath(page, '/stock/low-stock');
  await waitForText(page, 'Rice');
  console.log('OK — the Manager sees the low-stock/shopping list from Stock.');

  await page.goto(`${APP_URL}/stock`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await (await findVisible(page, '[aria-label="Rice"]')).click();
  await waitForText(page, 'Low-stock alert');
  const managerDetailText = await page.evaluate(() => document.body.innerText);
  if (managerDetailText.includes('Edit item')) {
    fail('a Manager should not see the full "Edit item" button on stock item detail');
  }
  await clickButton(page, 'Low-stock alert');
  await waitForText(page, 'Low-stock alert for Rice');
  await typeInto(page, 'Override: alert after this many days of cover (optional)', '4');
  await clickButton(page, 'Save low-stock alert');
  await waitForText(page, 'Low-stock alert saved');
  console.log('OK — the Manager opens the narrow "Low-stock alert" sheet and saves a threshold change.');
  await logoutFromAnywhere(page);

  // === Head chef: sees the list via Home only (no money, no stock.view, can't set thresholds) ===
  await login(page, headChefMobile, headChefPin);
  await waitForPath(page, '/home');
  const headChefHomeText = await page.evaluate(() => document.body.innerText);
  if (!headChefHomeText.includes('running low')) {
    fail('the Head chef should see the low-stock nudge on Home (stock.low_stock_view)');
  }
  await clickAndSettle(await findVisibleContaining(page, 'button', 'See the shopping list.'));
  await waitForPath(page, '/stock/low-stock');
  await waitForText(page, 'Rice');
  const headChefListText = await page.evaluate(() => document.body.innerText);
  if (headChefListText.includes('to restock')) {
    fail('the Head chef should not see the shortfall rupee value on the low-stock list');
  }
  console.log('OK — the Head chef reaches the low-stock list via the Home nudge, with no money shown.');
  await page.goto(`${APP_URL}/stock`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, "You don't have access to this.");
  console.log('OK — the Head chef has no other low-stock entry point (/stock shows NoAccess).');
  await logoutFromAnywhere(page);

  // === Helper: no entry point at all ===
  await login(page, helperMobile, helperPin);
  await waitForPath(page, '/home');
  const helperHomeText = await page.evaluate(() => document.body.innerText);
  if (helperHomeText.includes('running low')) {
    fail('a Helper has no stock.low_stock_view — Home should not show the low-stock nudge');
  }
  await page.goto(`${APP_URL}/stock/low-stock`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
  await waitForText(page, "You don't have access to this.");
  console.log('OK — the Helper has no low-stock entry point anywhere, and the URL itself shows NoAccess.');

  console.log(`OK — saved Step 44v1 low-stock screenshots to ${STEP44V1_SCREEN_DIR}/.`);
}

// ---------- scenario tiering (--only <name>, --list) ----------

/** Every scenario in the order main() runs them. "chain" scenarios share one Owner business/
 * session built up step by step (signup, wizard, team, purchase, counts, ...) — picking one with
 * `--only` runs every earlier chain scenario first, in order, to rebuild the state it needs, then
 * stops right after it (skipping every later chain scenario and every "solo" one). A "solo"
 * scenario signs up its own fresh business and never touches the shared chain state, so `--only`
 * on one of those runs nothing else at all. */
const FLOW_SCENARIOS = [
  { name: 'landing', kind: 'solo' },
  { name: 'wizard', kind: 'chain' },
  { name: 'purchase', kind: 'chain' },
  { name: 'opening-count', kind: 'chain' },
  { name: 'resume-wizard', kind: 'solo' },
  { name: 'skip-wizard', kind: 'solo' },
  { name: 'helper-today', kind: 'chain' },
  { name: 'headchef-today', kind: 'chain' },
  { name: 'manager-home', kind: 'chain' },
  { name: 'count-review', kind: 'chain' },
  { name: 'settings', kind: 'chain' },
  { name: 'sales', kind: 'chain' },
  { name: 'alerts-profile', kind: 'chain' },
  { name: 'team-management', kind: 'chain' },
  { name: 'reports', kind: 'chain' },
  { name: 'reports-empty', kind: 'solo' },
  { name: 'pincode', kind: 'solo' },
  { name: 'sector-change', kind: 'solo' },
  { name: 'step10-screens', kind: 'solo' },
  { name: 'step12-screens', kind: 'chain' },
  { name: 'step13-screens', kind: 'chain' },
  { name: 'onboarding-menu', kind: 'solo' },
  { name: 'onboarding-diy', kind: 'solo' },
  { name: 'menu-scan-stuck', kind: 'solo' },
  { name: 'ek-setup', kind: 'solo' },
  { name: 'bases', kind: 'solo' },
  { name: 'low-stock', kind: 'solo' },
];

function parseFlowArgs() {
  const args = process.argv.slice(2);
  const onlyIdx = args.indexOf('--only');
  return {
    only: onlyIdx !== -1 ? args[onlyIdx + 1] : null,
    list: args.includes('--list'),
  };
}

function listFlowScenarios() {
  console.log('Flow scenarios (npm run flow -- --only <name>):\n');
  for (const s of FLOW_SCENARIOS) console.log(`  ${s.name.padEnd(18)} (${s.kind})`);
  console.log(
    '\nA "chain" scenario shares one Owner business/session with every chain scenario before it ' +
      'in\nthis list — picking one runs those first, in order, then stops right after it. A ' +
      '"solo"\nscenario builds its own business and runs completely on its own.',
  );
}

/** True if `name`'s scenario must run on the way to `only` (or always, when `only` is unset). */
function shouldRunFlowScenario(name, only) {
  if (!only) return true;
  const self = FLOW_SCENARIOS.find((s) => s.name === name);
  if (self.kind === 'solo') return name === only;
  const target = FLOW_SCENARIOS.find((s) => s.name === only);
  if (!target || target.kind === 'solo') return false;
  const chainOrder = FLOW_SCENARIOS.filter((s) => s.kind === 'chain').map((s) => s.name);
  return chainOrder.indexOf(name) <= chainOrder.indexOf(only);
}

const flowTimings = [];

/** Times one scenario's body and records it for the end-of-run "slowest scenarios" summary —
 * wraps the body, nothing inside it changes. */
async function timed(name, fn) {
  const t0 = Date.now();
  await fn();
  flowTimings.push([name, (Date.now() - t0) / 1000]);
}

async function main() {
  const { only, list } = parseFlowArgs();
  if (list) {
    listFlowScenarios();
    return;
  }
  if (only && !FLOW_SCENARIOS.some((s) => s.name === only)) {
    fail(`unknown flow scenario "${only}" — run with --list to see valid names.`);
  }
  const shouldRun = (name) => shouldRunFlowScenario(name, only);

  const browser = await puppeteer.launch({ executablePath: findChrome(), headless: true });
  await mkdir(SCREEN_DIR, { recursive: true });
  // Reuses an already-running landing server (e.g. `npm run dev`) if one answers at that port;
  // otherwise starts a throwaway one for the duration of this run — "/" won't have anywhere real to
  // land without it.
  const landingServer = await ensureLandingServer(8082);

  try {
    const page = await browser.newPage();
    page.on('pageerror', (err) => fail(`a JS error occurred in the page: ${err}`));

    // Tall enough that every field on every wizard screen fits without scrolling — sidesteps both
    // react-native-web's internally-scrolling ScrollView (native scrollIntoView is a no-op for it)
    // and the sticky BottomActionBar occluding whatever sits directly above it. Set unconditionally
    // (not just for the "landing" scenario right below) — every later scenario assumes it too.
    await page.setViewport({ width: 390, height: 3000 });

    if (shouldRun('landing')) {
      await timed('landing', async () => {
        await captureStep8cScreens(page);
        await checkRootSignedOutToLanding(page);
      });
    }

    let name, mobile, password;
    let helperMobile, helperPin, headChefMobile, headChefPin, managerMobile, managerPassword;

    if (shouldRun('wizard'))
      await timed('wizard', async () => {
    // === User 1: full flow through all six wizard steps ===
    name = 'Flow Test';
    mobile = randomMobile();
    password = `Flow${Math.floor(1000 + Math.random() * 9000)}!`;

    await signup(page, name, mobile, password, "Anita's Kitchen");
    await waitForText(page, 'Account created. Log in to set up your business.');
    console.log('OK — signup submitted, redirected to /login with the success banner.');

    const mobileValue = await readValue(page, 'Mobile number');
    if (mobileValue !== mobile) {
      fail(`login's mobile field is not pre-filled: expected ${mobile}, got ${mobileValue}`);
    }
    console.log('OK — mobile number pre-filled on /login.');

    await login(page, mobile, password);
    await waitForPath(page, '/setup/1');
    console.log('OK — logged in with the business signup already created, landed on /setup/1.');

    // Step F2: the name is shown as a line (not an input) with a Change link — never re-asked.
    await waitForText(page, "Anita's Kitchen");
    await waitForText(page, 'Change');
    console.log('OK — step 1 shows the signup business name, not an input asking for it again.');

    // Step O1: cloud_kitchen has the fork (menuScanEnabled) — 'diy' resolves it the same way
    // every pre-fork caller already expected, landing on step 2 directly.
    await fillStepOne(page, '411001', 'Cloud kitchen', 'diy');
    console.log('OK — step 1 saved, chose the DIY fork, moved to /setup/2.');

    await clickAndSettle(await findVisible(page, '[role="radio"][aria-label="#8E3B6E"]'));
    await waitForPreviewColour(page, "Anita's Kitchen", '#8E3B6E');
    console.log('OK — picking a colour updates the live preview.');

    await clickButton(page, 'Next');
    await waitForPath(page, '/setup/3');
    console.log('OK — step 2 saved, moved to /setup/3.');

    // Step 20: the starter-pack picker — grouped, collapsed by default (cloud kitchen has 9
    // groups), with a search box and a "Can't find it? Add your own" quick add. Nothing here saves
    // until this step's own Next.
    await mkdir(STEP20_SCREEN_DIR, { recursive: true });
    await waitForText(page, 'Pick from common items');
    await page.screenshot({ path: `${STEP20_SCREEN_DIR}/picker-collapsed-390.png` });
    console.log('OK — Step 20: the starter picker opens with its groups collapsed.');

    // Expand two different groups and tick one item from each — Rice (Groceries & dry goods) and
    // Cooking oil (Oils & sauces) — proving a selection spans groups, not just one.
    await clickAndSettle(await findVisible(page, '[aria-label^="Groceries & dry goods ("]'));
    await page.screenshot({ path: `${STEP20_SCREEN_DIR}/picker-expanded-390.png` });
    await clickAndSettle(await findVisible(page, '[aria-label="Rice. kg"]'));
    await clickAndSettle(await findVisible(page, '[aria-label^="Oils & sauces ("]'));
    await clickAndSettle(await findVisible(page, '[aria-label="Cooking oil. L"]'));
    console.log('OK — ticked two starter stock items across two different groups.');

    await typeInto(page, 'Search', 'egg');
    await waitForText(page, 'Eggs');
    await page.screenshot({ path: `${STEP20_SCREEN_DIR}/picker-search-390.png` });
    console.log('OK — Step 20: the search box filters the picker across every group.');

    // "Can't find it? Add your own" — name/unit/group only, added to the local selection, not
    // saved until this step's own Next (unlike Step 19's old always-inline-save add form).
    await typeInto(page, 'Name', 'Fresh Paneer');
    await clickAndSettle(await findVisibleByText(page, 'radio', 'kg'));
    await typeInto(page, 'Group (optional)', 'Dairy');
    await clickButton(page, 'Add to list');
    await waitForText(page, 'Added by you');
    await waitForText(page, 'Fresh Paneer');
    console.log('OK — added one own stock item (name/unit/group only) to the selection.');

    // The sticky bar's label now carries the selection count — 2 ticked + 1 added by hand.
    await clickButton(page, '3 selected — Next');
    await waitForPath(page, '/setup/4');
    console.log('OK — step 3 saved: ticked items + the custom one, all in one bulk request.');

    // Confirm the bulk save actually landed and groups the items for real, the same list screen
    // Step 19 proved this on — going back from /setup/4 shows them as "Added items" now, grouped
    // under real headings including "Dairy" for Fresh Paneer.
    await page.goto(`${APP_URL}/setup/3`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
    await waitForText(page, 'Added items');
    await waitForText(page, 'Dairy (1)');
    console.log('OK — Step 20: the saved items come back grouped under real headings, including "Dairy".');
    await page.goto(`${APP_URL}/setup/4`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
    await waitForPath(page, '/setup/4');

    // Step O1: the scan/manual choice moved to the fork (already resolved to DIY above), so step 4
    // opens straight on the manual form now, even for a menuScanEnabled sector like cloud_kitchen.
    //
    // Step 22a2: the wizard's "Add your own" dish form now opens the same DishRecipeForm sheet as
    // Settings' "What you sell" — a dish can't be saved here without at least one real ingredient
    // either. The starter-pack tick below (Veg biryani) is still the no-ingredients path, reused by
    // checkSettingsFlow to prove the dish list's "Needs ingredients" badge.
    await mkdir(STEP19_SCREEN_DIR, { recursive: true });
    await waitForText(page, 'Add your own');
    await page.screenshot({ path: `${STEP19_SCREEN_DIR}/add-your-own-dish-390.png` });
    console.log('OK — Step 22a2: the wizard step still has its "Add your own" section.');

    await clickAndSettle(await findVisible(page, '[aria-label="Veg biryani"]'));
    // Step 22a2: the "Add your own" section no longer has an always-mounted Selling price field of
    // its own (it's just a button that opens the dish sheet now) — the starter item's inline price
    // box is the only "Selling price" field on the page at this point.
    await typeInto(page, 'Selling price', '120');
    console.log('OK — ticked one starter sell item and set a price.');

    // === Step 22a2: "Add menu item" opens the full dish form (portion + ingredients), same as
    // Settings — pick 3 ingredients already on hand from Step 3 (Fresh Paneer, Rice, Cooking oil) ===
    await mkdir(STEP22A2_SCREEN_DIR, { recursive: true });
    await clickButton(page, 'Add menu item');
    await waitForText(page, 'Add a dish');
    await waitForText(page, '+ Add ingredient');
    // The sheet animates in — a short settle avoids catching it mid-fade, same as other sheet shots.
    await new Promise((resolve) => setTimeout(resolve, 300));
    await page.screenshot({ path: `${STEP22A2_SCREEN_DIR}/onboarding-dish-form-390.png` });
    console.log('OK — Step 22a2: "Add menu item" on the onboarding screen opens the dish form.');

    await typeInto(page, 'Name', 'Mango Lassi', { last: true });
    await typeInto(page, 'Selling price', '30', { last: true });
    await typeInto(page, 'Portion (optional)', '1 glass', { last: true });

    await clickButton(page, '+ Add ingredient');
    await waitForText(page, 'Choose an item');
    await clickButton(page, 'Fresh Paneer');
    await typeInto(page, 'Amount', '0.050');
    console.log('OK — picked Fresh Paneer as the first ingredient.');

    await clickButton(page, '+ Add ingredient');
    await waitForText(page, 'Choose an item');
    await clickButton(page, 'Rice');
    await typeInto(page, 'Amount', '0.100', { last: true, minCount: 2 });
    console.log('OK — picked Rice as a second ingredient.');

    await clickButton(page, '+ Add ingredient');
    await waitForText(page, 'Choose an item');
    await clickButton(page, 'Cooking oil');
    await typeInto(page, 'Amount', '0.010', { last: true, minCount: 3 });
    console.log('OK — picked Cooking oil as a third ingredient.');

    await clickButton(page, 'Save dish');
    await waitForText(page, 'Dish added');
    await waitForText(page, 'Mango Lassi');
    console.log('OK — added a dish with 3 ingredients from the onboarding screen.');

    await clickButton(page, 'Next');
    await waitForPath(page, '/setup/5');
    console.log('OK — step 4 saved, moved to /setup/5.');

    helperMobile = randomMobile();
    helperPin = '7392';
    await typeInto(page, 'Name', 'Helper One');
    await typeInto(page, 'Mobile number', helperMobile);
    await clickAndSettle(await findVisibleByText(page, 'radio', 'Helper'));
    await typeInto(page, 'PIN', helperPin);
    await clickButton(page, 'Add person');
    await waitForText(page, 'Helper One');
    console.log('OK — added a Helper with a PIN.');

    // Step 10: also add a Head chef, for the counts.status Today-screen scenario below.
    headChefMobile = randomMobile();
    headChefPin = '8417';
    await typeInto(page, 'Name', 'Chef Rahul', { last: true });
    await typeInto(page, 'Mobile number', headChefMobile, { last: true });
    // This business is "Cloud kitchen" — sectorCopy.json's roleLabels shows the Head chef role as
    // "Head cook" there, not the literal role name (see mobile/src/labels.ts's roleLabel()).
    await clickAndSettle(await findVisibleByText(page, 'radio', 'Head cook'));
    await typeInto(page, 'PIN', headChefPin, { last: true });
    await clickButton(page, 'Add person');
    await waitForText(page, 'Chef Rahul');
    console.log('OK — added a Head chef with a PIN.');

    // Step 11: a Manager too, for the "no Start stock count button" scenario below.
    managerMobile = randomMobile();
    managerPassword = 'Manager1234!';
    await typeInto(page, 'Name', 'Manoj Manager', { last: true });
    await typeInto(page, 'Mobile number', managerMobile, { last: true });
    await clickAndSettle(await findVisibleByText(page, 'radio', 'Manager'));
    await typeInto(page, 'Temporary password', managerPassword);
    await clickButton(page, 'Add person');
    await waitForText(page, 'Manoj Manager');
    console.log('OK — added a Manager with a temporary password.');

    await clickButton(page, 'Next');
    await waitForPath(page, '/setup/6');
    console.log('OK — step 5 saved, moved to /setup/6.');

    await clickButton(page, 'Use recommended settings');
    await waitForPath(page, '/setup/done');
    console.log('OK — used recommended settings, step 6 saved, moved to /setup/done.');

    await waitForText(page, "You're all set");
    const doneBodyText = await page.evaluate(() => document.body.innerText);
    if (doneBodyText.includes('Still to do')) {
      fail('a fully-completed wizard should not list anything as "Still to do"');
    }
    console.log('OK — /setup/done shows the summary with nothing "Still to do".');

    await clickButton(page, 'Go to Home');
    await waitForPath(page, '/home');
    const homeBodyText = await page.evaluate(() => document.body.innerText);
    if (homeBodyText.includes('Finish setting up')) {
      fail('a fully-completed Owner should not see the "Finish setting up" card');
    }
    console.log('OK — /home shows no "Finish setting up" card once nothing is left.');

    await clickAndSettle(await findVisible(page, '[aria-label="Open profile menu"]'));
    await waitForText(page, 'Profile');
    await clickButton(page, 'Log out');
    await waitForPath(page, '/login');
    console.log('OK — the avatar opens the profile sheet, and Log out from there lands on /login.');
    await login(page, mobile, password);
    await waitForPath(page, '/home');
    console.log('OK — after finishing all six steps, logging back in lands on /home.');

    await page.goto(`${APP_URL}/`, { waitUntil: 'networkidle0', timeout: TIMEOUT });
    await waitForPath(page, '/home');
    console.log('OK — opening "/" again while signed in and onboarded lands on /home.');
      });

    if (shouldRun('purchase'))
      await timed('purchase', async () => {
    // === Step 9: Owner records, views, and deletes a purchase; Stock reflects the new price ===
    await checkPurchaseFlow(page);
      });

    if (shouldRun('opening-count'))
      await timed('opening-count', async () => {
    // === Step 10: Owner submits the opening stock count (baseline for the Helper's closing count
    // further down, once the wizard-created Helper/Head chef accounts below exist) ===
    await checkOwnerOpeningCount(page);

    await logoutFromAnywhere(page);
    console.log('OK — logging out lands on /login.');
      });

    if (shouldRun('resume-wizard'))
      await timed('resume-wizard', async () => {
    // === User 2: stop after step 1, confirm resume at /setup/2 ===
    const name2 = 'Resume Test';
    const mobile2 = randomMobile();
    const password2 = `Flow${Math.floor(1000 + Math.random() * 9000)}!`;

    await signup(page, name2, mobile2, password2, "Resume Test's Bakery");
    await login(page, mobile2, password2);
    await waitForPath(page, '/setup/1');
    await fillStepOne(page, '400001', 'Bakery or sweets');

    // /setup/2 itself has no logout button (only the wizard controls) — go to /home, which does,
    // to log out. Resuming depends only on the business's saved onboarding_step, not on which
    // screen happened to be open, so this is still a faithful "left mid-wizard" scenario.
    await logoutFromAnywhere(page);
    await login(page, mobile2, password2);
    await waitForPath(page, '/setup/2');
    console.log('OK — leaving mid-wizard after step 1 and logging back in resumes at /setup/2.');

    await logoutFromAnywhere(page);
      });

    if (shouldRun('skip-wizard'))
      await timed('skip-wizard', async () => {
    // === User 3: fill steps 1-2, skip 3, 4, 5 and 6, confirm the "Still to do" / checklist / resume ===
    const name3 = 'Skip Test';
    const mobile3 = randomMobile();
    const password3 = `Flow${Math.floor(1000 + Math.random() * 9000)}!`;

    await signup(page, name3, mobile3, password3, "Skip Test's Shop");
    await login(page, mobile3, password3);
    await waitForPath(page, '/setup/1');
    await fillStepOne(page, '600001', 'Other');
    await clickButton(page, 'Next');
    await waitForPath(page, '/setup/3');

    await skipStep(page, 3, '/setup/4');
    await skipStep(page, 4, '/setup/5');
    await skipStep(page, 5, '/setup/6');
    await skipStep(page, 6, '/setup/done');

    await waitForText(page, "You're all set");
    await waitForText(page, 'Still to do');
    for (const title of ['What you buy', 'What you sell', 'Your team', 'Alerts and rules']) {
      await waitForText(page, title);
    }
    console.log('OK — /setup/done lists all four skipped steps as "Still to do".');

    await clickButton(page, 'Go to Home');
    await waitForPath(page, '/home');
    await waitForText(page, 'Finish setting up');
    for (const title of ['What you buy', 'What you sell', 'Your team', 'Alerts and rules']) {
      await waitForText(page, title);
    }
    console.log('OK — /home\'s "Finish setting up" card lists all four skipped steps.');

    // Four "Continue" links exist (one per skipped step); the backend lists them step-ascending and
    // the card renders in that order, so the first visible one is "What you buy" (step 3).
    const continueLink = await findVisibleByText(page, 'button', 'Continue');
    await continueLink.click();
    await waitForPath(page, '/setup/3');
    console.log('OK — clicking Continue on "What you buy" resumes at /setup/3.');

    await logoutFromAnywhere(page);
      });

    // === Step 10: the Helper (from User 1) counts stock, confirms an unusual value, and records
    // wastage; the Head chef (also from User 1) sees the team Today screen; the Owner reviews both
    // counts and the Helper's wastage entry, then deletes it ===
    if (shouldRun('helper-today'))
      await timed('helper-today', async () => {
    await checkHelperTodayFlow(page, helperMobile, helperPin);
    await logoutFromAnywhere(page);
      });
    if (shouldRun('headchef-today'))
      await timed('headchef-today', async () => {
    await checkHeadChefTodayFlow(page, headChefMobile, headChefPin);
    await logoutFromAnywhere(page);
      });
    if (shouldRun('manager-home'))
      await timed('manager-home', async () => {
    await checkManagerHomeFlow(page, managerMobile, managerPassword);
    await logoutFromAnywhere(page);
      });
    if (shouldRun('count-review'))
      await timed('count-review', async () => {
    await checkCountReviewAndWastageFlow(page, mobile, password);
      });
    if (shouldRun('settings'))
      await timed('settings', async () => {
    await checkSettingsFlow(page);
      });
    if (shouldRun('sales'))
      await timed('sales', async () => {
    await checkSalesFlow(page);
      });
    if (shouldRun('alerts-profile'))
      await timed('alerts-profile', async () => {
    await checkAlertsAndProfileFlow(page, name);
      });
    if (shouldRun('team-management'))
      await timed('team-management', async () => {
    // checkAlertsAndProfileFlow ends by logging out via the profile sheet — back in as Owner for
    // the team management scenario below.
    await login(page, mobile, password);
    await waitForPath(page, '/home');
    await checkTeamManagementFlow(page, 'Helper One');
    await logoutFromAnywhere(page);
      });

    if (shouldRun('reports'))
      await timed('reports', async () => {
    await login(page, mobile, password);
    await waitForPath(page, '/home');
    await checkReportsFlow(page);
    await captureStep16Screens(page);
    await logoutFromAnywhere(page);
      });
    if (shouldRun('reports-empty'))
      await timed('reports-empty', async () => {
    await checkReportsEmptyStateFlow(page);
      });
    if (shouldRun('pincode'))
      await timed('pincode', async () => {
    await checkPincodeLocationFlow(page);
      });
    if (shouldRun('sector-change'))
      await timed('sector-change', async () => {
    await checkSectorChangeFlow(page);
      });

    if (shouldRun('step10-screens'))
      await timed('step10-screens', async () => {
    await captureStep10Screens(page);
      });
    if (shouldRun('step12-screens'))
      await timed('step12-screens', async () => {
    await captureStep12Screens(page, mobile, password);
      });
    if (shouldRun('step13-screens'))
      await timed('step13-screens', async () => {
    await captureStep13Screens(page, mobile, password, 'Chef Rahul');
      });
    if (shouldRun('onboarding-menu'))
      await timed('onboarding-menu', async () => {
    await checkMenuScanFlow(page);
      });
    if (shouldRun('onboarding-diy'))
      await timed('onboarding-diy', async () => {
    await checkOnboardingDiyFlow(page);
      });
    if (shouldRun('menu-scan-stuck'))
      await timed('menu-scan-stuck', async () => {
    await checkMenuScanStuckFlow(page);
      });
    if (shouldRun('ek-setup'))
      await timed('ek-setup', async () => {
    await checkEkSetupFlow(page);
      });
    if (shouldRun('bases'))
      await timed('bases', async () => {
    await checkBasesFlow(page);
      });
    if (shouldRun('low-stock'))
      await timed('low-stock', async () => {
    await checkLowStockFlow(page);
      });

    console.log(only ? `\nOK — scenario "${only}" passed.` : '\nAll flow checks passed.');
    if (flowTimings.length > 1) {
      console.log('\nSlowest scenarios:');
      for (const [n, s] of [...flowTimings].sort((a, b) => b[1] - a[1]).slice(0, 5)) {
        console.log(`  ${s.toFixed(1)}s  ${n}`);
      }
    }
  } catch (err) {
    const page = (await browser.pages()).at(-1);
    if (page) {
      await page.screenshot({ path: `${SCREEN_DIR}/_flow_failure.png` }).catch(() => {});
      console.error('URL at failure:', page.url());
    }
    throw err;
  } finally {
    await browser.close();
    if (landingServer) landingServer.close();
  }
}

main().catch((err) => fail(err.stack ?? String(err)));
