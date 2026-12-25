#!/usr/bin/env node
/**
 * Display check: opens the main screens at phone (375px) and laptop (1366px) widths in a real browser
 * and reports horizontal overflow, text that is cut off and unexpected redirects (a deep link or a
 * reload must open the screen, not bounce to Home). It starts its OWN backend on a temporary database
 * (seeded by scripts/display_seed.py, never the real one) and the Expo web dev server, and stops what
 * it started. Screenshots go to a temporary folder (printed at the end), not into the repo.
 *
 * Run with:  node scripts/display_check.mjs            (set CHROME_PATH for a non-standard Chrome)
 */

import { spawn, spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer-core';

const ROOT = join(fileURLToPath(new URL('.', import.meta.url)), '..');
const BACKEND_DIR = join(ROOT, 'backend');
const MOBILE_DIR = join(ROOT, 'mobile');
const PYTHON = join(ROOT, '.venv', 'Scripts', 'python.exe');
const APP = 'http://localhost:8081';
const API = 'http://127.0.0.1:8000/api/v1';
const WORK = mkdtempSync(join(tmpdir(), 'display_check-'));
const SHOTS = join(WORK, 'shots');
mkdirSync(SHOTS);
const DB_URL = `sqlite:///${join(WORK, 'check.sqlite3').replaceAll('\\', '/')}`;
const ENV = { ...process.env, DATABASE_URL: DB_URL, DJANGO_SETTINGS_MODULE: 'config.settings' };
// Six different items: Popular has two; the rest come from their categories.
const SIX_ITEMS = [
  'Add Butter naan',
  'Add Paneer tikka',
  'Mains',
  'Add Chicken biryani',
  'Drinks',
  'Add Mango lassi',
  'Add Masala chai',
  'Desserts',
  'Add Gulab jamun',
];
const SIZES = [
  { name: '375', width: 375, height: 800 },
  { name: '1366', width: 1366, height: 768 },
  // DISPLAY_320=1 adds the smallest phone width.
  // DISPLAY_1000=1 adds a small laptop window.
  ...(process.env.DISPLAY_1000 ? [{ name: '1000', width: 1000, height: 700 }] : []),
  // DISPLAY_TABLET=1 adds the two tablet sizes (landscape and portrait).
  ...(process.env.DISPLAY_TABLET
    ? [
        { name: '1280x800', width: 1280, height: 800 },
        { name: '800x1280', width: 800, height: 1280 },
      ]
    : []),
  // DISPLAY_LAPTOPS=1 adds the two laptop windows the recipe grid is checked at.
  ...(process.env.DISPLAY_LAPTOPS
    ? [
        { name: '1366x800', width: 1366, height: 800 },
        { name: '1280x720', width: 1280, height: 720 },
      ]
    : []),
  ...(process.env.DISPLAY_320 ? [{ name: '320', width: 320, height: 700 }] : []),
];

const children = [];
function start(cmd, args, opts) {
  const child = spawn(cmd, args, { ...opts, stdio: ['ignore', 'pipe', 'pipe'] });
  child.stdout.on('data', () => {});
  child.stderr.on('data', () => {});
  children.push(child);
  return child;
}
function stopAll() {
  for (const child of children) {
    if (child.pid) spawnSync('taskkill', ['/PID', String(child.pid), '/T', '/F'], { stdio: 'ignore' });
  }
}
process.on('exit', stopAll);

function py(args) {
  const res = spawnSync(PYTHON, args, { cwd: BACKEND_DIR, env: ENV, encoding: 'utf-8' });
  if (res.status !== 0) throw new Error(`python ${args.join(' ')} failed:\n${res.stdout}\n${res.stderr}`);
  return res.stdout;
}

async function waitFor(url, label, ms = 240_000) {
  const until = Date.now() + ms;
  while (Date.now() < until) {
    try {
      const res = await fetch(url);
      if (res.status < 500) return;
    } catch {
      /* not up yet */
    }
    await new Promise((r) => setTimeout(r, 1500));
  }
  throw new Error(`${label} did not start`);
}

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

/** What is wrong on the page right now: sideways overflow, elements past the right edge, cut text. */
async function inspect(page) {
  return page.evaluate(() => {
    const vw = window.innerWidth;
    const doc = document.documentElement;
    const out = { scrollW: doc.scrollWidth, vw, past: [], clipped: [] };
    for (const el of document.querySelectorAll('body *')) {
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) continue;
      const style = getComputedStyle(el);
      if (style.visibility === 'hidden' || style.display === 'none') continue;
      const text = (el.innerText || '').trim().slice(0, 40);
      // A chip row meant to scroll sideways (LAYOUT.md) may run past the edge inside its own scroller.
      let inScroller = false;
      for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
        const ox = getComputedStyle(p).overflowX;
        if ((ox === 'auto' || ox === 'scroll') && p.scrollWidth > p.clientWidth + 1) {
          inScroller = true;
          break;
        }
      }
      if (!inScroller && r.right > vw + 1 && out.past.length < 6) out.past.push(`${text || el.tagName} (right ${Math.round(r.right)})`);
      const scrollable = ['hidden', 'clip'].includes(style.overflowX);
      if (scrollable && el.scrollWidth > el.clientWidth + 1 && text && out.clipped.length < 6) {
        out.clipped.push(`${text} (${el.scrollWidth}>${el.clientWidth})`);
      }
    }
    return out;
  });
}

async function main() {
  if (!existsSync(PYTHON)) throw new Error('no .venv');
  console.log(`work folder: ${WORK}`);
  py(['manage.py', 'migrate', '--noinput']);
  const seedOut = py(['manage.py', 'shell', '-c', `exec(open(r'${join(ROOT, 'scripts', 'display_seed.py')}', encoding='utf-8').read())`]);
  const seeded = seedOut.match(/SEED OK (\d+) (\d+)/);
  if (!seeded) throw new Error(`seed failed:\n${seedOut}`);
  const orderId = seeded[2];
  const scans = seedOut.match(/SCANS (\d+) (\d+) (\d+)/);
  const reviewScan = scans?.[1];
  const tabId = seedOut.match(/TAB (\d+)/)?.[1];
  const countImportId = seedOut.match(/COUNTIMPORT (\d+)/)?.[1];
  const billToken = seedOut.match(/BILLTOKEN (\S+)/)?.[1];
  const ekScan = scans?.[2];
  const ekDoneScan = scans?.[3];

  start(PYTHON, ['manage.py', 'runserver', '127.0.0.1:8000', '--noreload'], { cwd: BACKEND_DIR, env: ENV });
  await waitFor(`${API}/health/`, 'backend');
  start('npx.cmd', ['expo', 'start', '--web', '--port', '8081'], { cwd: MOBILE_DIR, shell: true, env: { ...process.env, CI: '1' } });
  await waitFor(APP, 'Expo web');

  const login = await (await fetch(`${API}/auth/login/`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(
      process.env.DISPLAY_AS === 'chef'
        ? { mobile: '9100009998', secret: '4829' }
        : { mobile: '9100009999', secret: 'Disp-Check-1' },
    ),
  })).json();
  const access = login.access ?? login.tokens?.access;
  const refresh = login.refresh ?? login.tokens?.refresh;
  if (!access) throw new Error(`login failed: ${JSON.stringify(login).slice(0, 200)}`);
  const me = await (await fetch(`${API}/me/`, { headers: { authorization: `Bearer ${access}` } })).json();
  const bid = me.businesses[0].id;
  const invoices = await (await fetch(`${API}/businesses/${bid}/invoices/`, { headers: { authorization: `Bearer ${access}` } })).json();
  const invoiceId = (invoices.results ?? invoices)[0]?.id;

  // DISPLAY_ONLY=count (comma list of route names) runs just those routes and no sheets.
  const only = (process.env.DISPLAY_ONLY ?? '').split(',').filter(Boolean);
  const routes = [
    ['home', '/home'],
    ['sales', '/sales'],
    ['stock', '/stock'],
    ['stock-purchases', '/stock?filter=purchases'],
    ['wastage', '/wastage'],
    ['reports', '/reports'],
    ['floor', '/floor'],
    ['kitchen', '/kitchen'],
    ['order', `/orders/${orderId}`],
    ['order-new', '/orders/new'],
    ['invoice-new', '/invoices/new'],
    ['take-payment', `/orders/new?orderId=${orderId}&settle=1`],
    ['count', '/count'],
    // Counts made easy: a spot check (blind) and the three Counting settings screens.
    ['spot-check', '/spot-check'],
    ['settings-counting', '/settings/counting'],
    ['settings-daily-items', '/settings/daily-items'],
    ['settings-storage-areas', '/settings/storage-areas'],
    // A read sheet waiting for review: the app resumes the import it has saved on the device.
    ...(countImportId ? [['count-import', '/import-count', { [`easykharcha.count_import.${bid}`]: countImportId }]] : []),
    ...(tabId ? [['tabs', '/tabs'], ['tab', `/tabs/${tabId}`]] : []),
    ['what-you-buy', '/settings/stock'],
    ['what-you-sell', '/settings/sell'],
    // Recipes made easy: best sellers (R2), one dish per card (R3), sizes from one dish (R4).
    ['recipes-best-sellers', '/recipes/best-sellers?returnTo=settings'],
    ['recipes-card', '/recipes/card?ids=1,2,3&returnTo=settings'],
    ['recipes-card-long', '/recipes/card?ids=2&returnTo=settings'],
    ['recipes-sizes', '/recipes/sizes'],
    ['recipes-grid', '/recipes/grid'],
    ...(reviewScan ? [['menu-review', `/menu-scan/review?businessId=${bid}&scanId=${reviewScan}&returnTo=settings`]] : []),
    ...(ekScan ? [['ek-progress', `/menu-scan/ek?businessId=${bid}&scanId=${ekScan}&returnTo=settings`]] : []),
    ['settings', '/settings'],
    ['team', '/team'],
    ['settings-floor', '/settings/floor'],
    ['orders-kitchen', '/settings/orders-kitchen'],
    ['plan', '/settings/plan'],
    ...(invoiceId ? [['invoice', `/invoices/${invoiceId}`]] : []),
    // The customer's bill from the WhatsApp link: public, no sign-in needed (the check is signed in anyway).
    ...(billToken ? [['public-bill', `/bill/${billToken}`]] : []),
  ];

  const routesToRun = only.length ? routes.filter(([name]) => only.includes(name)) : routes;
  const browser = await puppeteer.launch({ executablePath: chromePath(), headless: 'new', args: ['--no-sandbox'] });
  const problems = [];
  try {
    for (const size of SIZES) {
      for (const [name, path, store] of routesToRun) {
        const page = await browser.newPage();
        await page.setViewport({ width: size.width, height: size.height });
        await page.evaluateOnNewDocument((a, r, st) => {
          // The EK setup draft is kept in localStorage and pages share it: start each from scratch.
          for (const k of Object.keys(localStorage)) if (/ek.?setup|invoice_draft/i.test(k)) localStorage.removeItem(k);
          localStorage.setItem('easykharcha.access', a);
          localStorage.setItem('easykharcha.refresh', r);
          for (const [k, v] of Object.entries(st || {})) localStorage.setItem(k, v);
        }, access, refresh, store);
        // A fresh load of the URL is the deep link / reload test.
        await page.goto(`${APP}${path}`, { waitUntil: 'networkidle2', timeout: 120_000 }).catch(() => {});
        await new Promise((r) => setTimeout(r, 2500));
        const landed = await page.evaluate(() => location.pathname + location.search);
        const info = await inspect(page);
        await page.screenshot({ path: join(SHOTS, `${name}-${size.name}.png`), fullPage: false });
        const issues = [];
        if (landed.split('?')[0] !== path.split('?')[0]) issues.push(`redirected to ${landed}`);
        if (info.scrollW > info.vw + 1) issues.push(`sideways scroll (${info.scrollW} > ${info.vw})`);
        if (info.past.length) issues.push(`past the edge: ${info.past.join('; ')}`);
        if (info.clipped.length) issues.push(`cut text: ${info.clipped.join('; ')}`);
        console.log(`${issues.length ? 'ISSUE' : 'ok   '} ${size.name}px ${path}${issues.length ? ' :: ' + issues.join(' | ') : ''}`);
        if (issues.length) problems.push(`${size.name}px ${path}: ${issues.join(' | ')}`);
        await page.close();
      }
    }
    // Sheets and modals are not reachable by URL: open the ones the recent UI work touches and inspect
    // them the same way. Each step is [page path, what to click (aria-label prefix), name].
    // DISPLAY_SHEETS=order runs only the sheet steps whose name contains it (with DISPLAY_ONLY=none).
    const sheetFilter = process.env.DISPLAY_SHEETS ?? '';
    const allSheetSteps = only.length && !sheetFilter ? [] : [
      { name: 'floor-table-sheet', path: '/floor', clicks: ['Table 1,'] },
      { name: 'floor-cancel-sheet', path: '/floor', clicks: ['Table 1,', 'Cancel or reduce'] },
      { name: 'stock-add-sheet', path: '/settings/stock', clicks: ['Add stock item'] },
      { name: 'purchase-sheet', path: '/stock', clicks: ['Record purchase'] },
      { name: 'sell-add-sheet', path: '/settings/sell', clicks: ['Add item'] },
      // Counts made easy (run with DISPLAY_COUNT_STATE=opening): the full weekly list, the folded
      // "Same as before" group opened, another shelf, and the Next button.
      // The owner chose the short daily list: the weekly day and the picker row appear.
      { name: 'grid-category', path: '/recipes/grid', clicks: ['Category'] },
      { name: 'grid-add-column', path: '/recipes/grid', clicks: ['+ Add column'] },
      { name: 'counting-short', path: '/settings/counting', clicks: ['A short daily list'] },
      { name: 'count-weekly', path: '/count', clicks: ['Weekly'] },
      { name: 'count-same-shown', path: '/count', clicks: ['Same as before'] },
      { name: 'count-other-shelf', path: '/count', clicks: ['Dry store'] },
      { name: 'count-next-shelf', path: '/count', clicks: ['Next:'] },
      // R4 after linking: the sticky "Save all N sizes" button, with Back inside the page.
      { name: 'recipes-sizes-linked', path: '/recipes/sizes', clicks: ['?Link them'] },
      // R6 Say it: the sheet, then what EK understood from a typed sentence (the fake parser answers).
      { name: 'recipes-say-sheet', path: '/recipes/card?ids=1,2,3&returnTo=settings', clicks: ['Say the recipe'] },
      {
        name: 'recipes-say-understood',
        path: '/recipes/card?ids=1,2,3&returnTo=settings',
        clicks: ['Say the recipe', '=You said|Butter naan mein ek flour, pachas gram paneer, aur do gram salt', 'Understand it'],
      },
      { name: 'recipes-card-pick', path: '/recipes/card?ids=1,2,3&returnTo=settings', clicks: ['+ Something else'] },
      // "Suggest recipes with AI" later, from What you sell: the picker of dishes that need a recipe.
      { name: 'suggest-recipes-sheet', path: '/settings/sell', clicks: ['Suggest recipes with AI'] },
      // Bought-in items: the Edit item switch, the "Remove its recipe?" ask, and Select mode.
      { name: 'bought-edit-sheet', path: '/settings/sell', clicks: ['Desserts', 'Gulab jamun'] },
      { name: 'bought-edit-switch', path: '/settings/sell', clicks: ['Desserts', 'Gulab jamun', 'Sold as bought'] },
      {
        name: 'bought-remove-recipe-confirm',
        path: '/settings/sell',
        clicks: ['Breads', 'Butter naan', 'Sold as bought', 'Save item'],
      },
      {
        name: 'bought-select-mode',
        path: '/settings/sell',
        clicks: ['Select', 'Desserts', 'Gulab jamun', 'Drinks', 'Mango lassi'],
      },
      {
        name: 'bought-mark-confirm',
        path: '/settings/sell',
        clicks: ['Select', 'Desserts', 'Gulab jamun', 'Drinks', 'Mango lassi', 'Mark as sold as bought'],
      },
      // Turned-off dishes that were never sold: Delete on each row, Delete all unused on top, confirm.
      { name: 'sell-inactive-list', path: '/settings/sell', clicks: ['=Search items|thali'] },
      {
        name: 'sell-inactive-delete-confirm',
        path: '/settings/sell',
        clicks: ['=Search items|thali', 'Delete all unused inactive dishes (1)'],
      },
      { name: 'add-to-tab-sheet', path: `/orders/new?orderId=${orderId}&settle=1`, clicks: ['Add to tab'] },
      { name: 'tab-pay-part-sheet', path: `/tabs/${tabId}`, clicks: ['Pay part'] },
      { name: 'tab-settle-sheet', path: `/tabs/${tabId}`, clicks: ['Settle full'] },
      // UPI: only the payment proof photo (marked required) is asked for, no reference number.
      { name: 'tab-settle-upi-sheet', path: `/tabs/${tabId}`, clicks: ['Settle full', 'UPI'] },
      { name: 'order-cancel-sheet', path: `/orders/${orderId}`, clicks: ['Cancel or reduce'] },
      // The order screen with items (a leading "?" skips a click when the control isn't there).
      { name: 'order-table-1item', path: '/orders/new', clicks: ['Add Butter naan'] },
      { name: 'order-table-long', path: '/orders/new', clicks: Array(60).fill('Add Butter naan') },
      // Guest tabs: Sales search results with their badges, and the success screen after Add to tab.
      { name: 'tabs-sales-search', path: '/sales', clicks: ['On tab'] },
      {
        name: 'tabs-added-success',
        path: '/orders/new',
        clicks: ['Add Butter naan', 'Take payment', 'Add to tab', 'Asha Verma'],
      },
      // Barn fixes: Check recipes steps and the Edit dish "Add a stock item" form.
      ...(ekDoneScan
        ? [
            // The seeded run has no batches, so the screen opens on Check recipes.
            // Batches (none seeded) -> Which dishes -> Check recipes -> summary.
            ['ek-dishes', ['Continue']],
            ['ek-recipes', ['Continue', 'Continue']],
            ['ek-recipes-main', ['Continue', 'Continue', '+ Add main item']],
            ['ek-summary', ['Continue', 'Continue', 'Continue']],
          ].map(([name, clicks]) => ({
            name,
            path: `/menu-scan/ek?businessId=${bid}&scanId=${ekDoneScan}&returnTo=settings`,
            clicks,
          }))
        : []),
      {
        name: 'sell-dish-shared-picker',
        path: '/settings/sell',
        clicks: ['Add item', 'We make it', '+ Add ingredient'],
      },
      { name: 'stock-form-shared', path: '/settings/stock', clicks: ['?More options'] },
      {
        name: 'sell-dish-restored',
        path: '/settings/sell',
        clicks: [
          'Add item', 'We make it', '+ Add ingredient', '+ Add a new item',
          '=Name|Coffee powder', '!Weight', '!Add item',
        ],
      },
      {
        name: 'stock-bought-in',
        path: '/settings/stock',
        clicks: ['=Name|Pav', '!Count'],
      },
      {
        name: 'sell-dish-add-stock',
        path: '/settings/sell',
        clicks: ['Add item', 'We make it', '+ Add ingredient', '+ Add a new item'],
      },
      { name: 'order-table-6items', path: '/orders/new', clicks: SIX_ITEMS },
      // The "Sent to the kitchen" screen (Done returns to where the order started).
      {
        name: 'order-sent-done',
        path: '/orders/new?returnTo=sales',
        clicks: ['Add Butter naan', 'Send to kitchen'],
      },
      // Create invoice uses the New order layout: 1, 6 and 60 items, Paid (payment sheet), and a save.
      { name: 'invoice-new-1item', path: '/invoices/new', clicks: ['Add Butter naan'] },
      { name: 'invoice-new-6items', path: '/invoices/new', clicks: SIX_ITEMS },
      { name: 'invoice-new-long', path: '/invoices/new', clicks: Array(60).fill('Add Butter naan') },
      { name: 'invoice-new-paid', path: '/invoices/new', clicks: ['Add Butter naan', '?Bill details', 'Paid'] },
      { name: 'invoice-new-saved', path: '/invoices/new', clicks: ['Add Butter naan', 'Save invoice'] },
      {
        name: 'order-counter-6items',
        path: '/orders/new',
        clicks: ['?Order type and table', 'Takeaway', '?Done', ...SIX_ITEMS],
      },
      {
        name: 'order-counter-1item',
        path: '/orders/new',
        clicks: ['?Order type and table', 'Takeaway', '?Done', 'Add Butter naan'],
      },
      {
        name: 'order-counter-long',
        path: '/orders/new',
        clicks: ['?Order type and table', 'Takeaway', '?Done', ...Array(60).fill('Add Butter naan')],
      },
    ];
    const sheetSteps = allSheetSteps.filter((step) => sheetFilter.split(',').some((f) => step.name.includes(f)));
    for (const size of SIZES) {
      for (const step of sheetSteps) {
        const page = await browser.newPage();
        await page.setViewport({ width: size.width, height: size.height });
        await page.evaluateOnNewDocument((a, r) => {
          for (const k of Object.keys(localStorage)) if (/ek.?setup|invoice_draft/i.test(k)) localStorage.removeItem(k);
          localStorage.setItem('easykharcha.access', a);
          localStorage.setItem('easykharcha.refresh', r);
        }, access, refresh);
        await page.goto(`${APP}${step.path}`, { waitUntil: 'networkidle2', timeout: 120_000 }).catch(() => {});
        await new Promise((r) => setTimeout(r, 2500));
        let opened = true;
        for (const rawLabel of step.clicks) {
          // "?label" = optional click; "!label" = the LAST visible match (a form below another);
          // "=label|text" = type text into the LAST visible field whose label starts with `label`.
          const typing = rawLabel.startsWith('=');
          const [typedLabel, typedText] = typing ? rawLabel.slice(1).split('|') : [];
          const optional = rawLabel.startsWith('?');
          const last = rawLabel.startsWith('!') || typing;
          const label = typing ? typedLabel : optional || last ? rawLabel.slice(1) : rawLabel;
          const handle = await page.evaluateHandle((prefix, wantLast) => {
            const visible = (el) => el.getBoundingClientRect().width > 0;
            const pick = (list) => (wantLast ? list[list.length - 1] : list[0]);
            const byLabel = pick(
              [...document.querySelectorAll('[aria-label]')].filter(
                (el) => el.getAttribute('aria-label').startsWith(prefix) && visible(el),
              ),
            );
            if (byLabel) return byLabel;
            // A button with visible text only (no aria-label): match its text.
            return (
              pick(
                [...document.querySelectorAll('[role="button"],[role="radio"]')].filter(
                  (el) => (el.textContent ?? '').trim().startsWith(prefix) && visible(el),
                ),
              ) ?? null
            );
          }, label, last);
          const el = handle.asElement();
          if (!el) {
            if (optional) continue;
            opened = false;
            break;
          }
          await el.click();
          if (typing) await page.keyboard.type(typedText ?? '');
          await new Promise((r) => setTimeout(r, step.clicks.length > 10 ? 150 : step.path.includes('/menu-scan/ek') ? 3000 : 1200));
        }
        const issues = [];
        if (!opened) issues.push('could not open it (control not found)');
        const info = await inspect(page);
        await page.screenshot({ path: join(SHOTS, `${step.name}-${size.name}.png`), fullPage: false });
        if (info.scrollW > info.vw + 1) issues.push(`sideways scroll (${info.scrollW} > ${info.vw})`);
        if (info.past.length) issues.push(`past the edge: ${info.past.join('; ')}`);
        if (info.clipped.length) issues.push(`cut text: ${info.clipped.join('; ')}`);
        console.log(`${issues.length ? 'ISSUE' : 'ok   '} ${size.name}px [sheet] ${step.name}${issues.length ? ' :: ' + issues.join(' | ') : ''}`);
        if (issues.length) problems.push(`${size.name}px ${step.name}: ${issues.join(' | ')}`);
        await page.close();
      }
    }
  } finally {
    await browser.close();
  }
  console.log(`\nscreenshots: ${SHOTS}`);
  console.log(problems.length ? `\n${problems.length} screen(s) with issues` : '\nno issues found');
}

main()
  .catch((err) => {
    console.error(err.message ?? err);
    process.exitCode = 1;
  })
  .finally(() => {
    stopAll();
  });
