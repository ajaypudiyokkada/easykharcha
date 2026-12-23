#!/usr/bin/env node
/**
 * Landing check: the home page (landing/index.html, variant B) and /b/ (landing/b/index.html, variant A).
 *  - every local image, favicon, asset and link the two pages reference is served with 200 (a real
 *    static server over landing/, the same paths nginx serves);
 *  - the sign-up and log-in buttons point at https://app.easykharcha.com (A's localhost defaults are
 *    swapped by the Dockerfile's sed, which is applied here the same way before checking);
 *  - the home page carries the favicon links and og: tags; /b/ is covered by the nginx noindex rule;
 *  - both pages are screenshotted at 375px and 1366px, with no sideways scroll and every image decoded;
 *  - the home page's pricing: Monthly by default, the toggle switches every price (and shows "2 months
 *    free"), the three cards sit side by side on a laptop and stack with Growth first on a phone, and the
 *    buttons go to https://app.easykharcha.com/signup?v=b&plan=growth|pro.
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
    // Tagged ?v=a / ?v=b, and on the pricing buttons also &plan=growth|pro (there is no Free plan).
    if (!new RegExp(`\\?v=${page.tag}(&amp;plan=(growth|pro))?$`).test(url)) {
      fail(`${page.name}: sign-up link ${url} is not tagged ?v=${page.tag}`);
    }
  }
  if (!html.includes(`${APP_URL}/login`)) fail(`${page.name}: no log-in link to ${APP_URL}/login`);
  if (!/privacy/.test(html)) fail(`${page.name}: no privacy link`);
  if (/plan=free/.test(html)) fail(`${page.name}: a link still offers the Free plan`);
}

const home = readFileSync(join(ROOT, 'landing/index.html'), 'utf8');
// No Free plan anywhere in the pricing section, its note or the cost FAQ.
{
  const pricing = home.slice(home.indexOf('id="pricing"'), home.indexOf('id="faq"'));
  const faq = home.match(/What does it cost\?<\/summary><p[^>]*>([^<]*)</)?.[1] ?? '';
  if (/\bFree\b|Free forever|move to Free/.test(pricing.replace(/<[^>]+>/g, ' '))) fail('home: the pricing section still mentions Free');
  if (/\bFree\b/.test(faq) || !faq.includes('Every restaurant starts with 3 months free.')) fail(`home: the cost FAQ answer is wrong: ${faq}`);
  if (!pricing.includes('Every restaurant starts with 3 months free. No card needed. Our team contacts you before the trial ends.')) fail('home: the note under the cards is wrong');
}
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

/** The phone carousel: Growth centred on load, 15% peeks, swipe/tabs/keys move one card. */
async function checkCarousel(tab, where, width) {
  const state = () =>
    tab.evaluate(() => {
      const list = document.getElementById('pcList');
      const lr = list.getBoundingClientRect();
      const card = (id) => document.getElementById(id).getBoundingClientRect();
      const centre = (r) => Math.round(r.left + r.width / 2);
      const g = card('planGrowth');
      return {
        growthOff: Math.abs(centre(g) - window.innerWidth / 2),
        growthShare: g.width / window.innerWidth,
        rightPeek: Math.round(window.innerWidth - card('planPro').left),
        selected: [...document.querySelectorAll('.ptabs [role=tab]')].map((t) => t.getAttribute('aria-selected') === 'true').indexOf(true),
        dot: [...document.querySelectorAll('#pDots button')].map((d) => d.getAttribute('aria-current') === 'true').indexOf(true),
        active: [...document.querySelectorAll('.pcard')].map((c) => c.classList.contains('pactive')).indexOf(true),
        heights: [...document.querySelectorAll('.pcard')].map((c) => Math.round(c.offsetHeight)),
        listH: Math.round(lr.height),
        innerScroll: list.scrollHeight > list.clientHeight + 1,
        pageOverflow: document.documentElement.scrollWidth > window.innerWidth + 1,
      };
    });
  const settle = () => new Promise((r) => setTimeout(r, 700));
  await tab.evaluate(() => document.getElementById('pricing').scrollIntoView({ behavior: 'instant', block: 'start' }));
  await settle();
  let st = await state();
  if (st.growthOff > 3) fail(`${where}: Growth is not centred on load (off by ${st.growthOff}px)`);
  if (Math.abs(st.growthShare - 0.7) > 0.02) fail(`${where}: a card is ${Math.round(st.growthShare * 100)}% of the screen, wanted 70%`);
  const wantPeek = width * 0.15;
  if (st.rightPeek < wantPeek * 0.6 || st.rightPeek > wantPeek * 1.2) fail(`${where}: Pro peeks ${st.rightPeek}px, wanted about ${Math.round(wantPeek)}px`);
  if (st.selected !== 0 || st.dot !== 0 || st.active !== 0) fail(`${where}: Growth is not the active plan on load (${st.selected}/${st.dot}/${st.active})`);
  if (new Set(st.heights).size > 1) fail(`${where}: cards are not the same height (${st.heights})`);
  if (st.pageOverflow) fail(`${where}: page-level sideways scroll`);
  await tab.screenshot({ path: join(shots, `home-pricing-carousel-${width}.png`), fullPage: false });

  await tab.click('#tabPro');
  await settle();
  st = await state();
  if (st.selected !== 1 || st.dot !== 1 || st.growthOff < 100) fail(`${where}: the Pro tab did not move to Pro (${st.selected}/${st.dot})`);
  await tab.click('#tabGrowth');
  await settle();
  st = await state();
  if (st.selected !== 0 || st.growthOff > 3) fail(`${where}: the Growth tab did not bring Growth back to the centre (${st.selected})`);

  await tab.focus('#pcList');
  await tab.keyboard.press('ArrowRight');
  await settle();
  if ((await state()).selected !== 1) fail(`${where}: ArrowRight did not move to Pro`);
  await tab.keyboard.press('ArrowRight');
  await settle();
  if ((await state()).selected !== 1) fail(`${where}: ArrowRight went past the last card`);
  await tab.keyboard.press('ArrowLeft');
  await settle();
  if ((await state()).selected !== 0) fail(`${where}: ArrowLeft did not move back to Growth`);

  // a real swipe: drag the list one card to the left
  const box = await tab.evaluate(() => { const r = document.getElementById('pcList').getBoundingClientRect(); return { x: r.left, y: r.top + r.height / 2 }; });
  const cdp = await tab.createCDPSession();
  const y = Math.max(box.y, 120);
  const touch = (type, x) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' ? [] : [{ x, y }] });
  await touch('touchStart', Math.round(width * 0.7));
  for (let i = 1; i <= 12; i++) {
    await touch('touchMove', Math.round(width * 0.7 - (width * 0.4 * i) / 12));
    await new Promise((r) => setTimeout(r, 16));
  }
  await touch('touchEnd', 0);
  await settle();
  const after = await state();
  if (after.selected !== 1) fail(`${where}: a swipe left did not move to Pro (${after.selected})`);

  // tapping a peeking card brings it to the centre
  await tab.evaluate(() => document.getElementById('planGrowth').click());
  await settle();
  if ((await state()).selected !== 0) fail(`${where}: tapping a peeking card did not centre it`);

  // back to Growth for the toggle check
  await tab.click('#tabGrowth');
  await settle();
}

/** The pricing section of the home page, at one width. */
async function checkPricing(tab, label, width) {
  const read = () =>
    tab.evaluate(() => {
      const text = (sel) => document.querySelector(sel)?.textContent.replace(/\s+/g, ' ').trim();
      const box = (id) => document.getElementById(id).getBoundingClientRect();
      return {
        growth: text('#planGrowth .pamt') + text('#planGrowth .pper'),
        growthOld: text('#planGrowth s'),
        pro: text('#planPro .pamt') + text('#planPro .pper'),
        proOld: text('#planPro s'),
        noFreeCard: !document.getElementById('planFree') && !document.getElementById('tabFree'),
        pricingText: document.getElementById('pricing').innerText,
        twoFree: getComputedStyle(document.getElementById('pTwoFree')).display !== 'none',
        pressed: document.getElementById('pMonthly').getAttribute('aria-pressed'),
        links: ['growth', 'pro'].map((p) => {
          const a = document.querySelector(`[data-plan="${p}"]`);
          return [a.href, a.textContent.trim()];
        }),
        tops: [box('planGrowth').top, box('planPro').top].map(Math.round),
        lefts: [box('planGrowth').left, box('planPro').left].map(Math.round),
        tabsShown: getComputedStyle(document.querySelector('.ptabs')).display !== 'none',
        overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
      };
    });
  const where = `home @${label}px pricing`;
  const expect = (name, got, want) => {
    if (JSON.stringify(got) !== JSON.stringify(want)) fail(`${where}: ${name} is ${JSON.stringify(got)}, wanted ${JSON.stringify(want)}`);
  };
  const monthly = await read();
  expect('Monthly is selected first', monthly.pressed, 'true');
  expect('no Free card or tab', monthly.noFreeCard, true);
  if (/\bFree\b/.test(monthly.pricingText)) fail(`${where}: the pricing section still says Free`);
  expect('Growth monthly', monthly.growth, '₹500/month');
  expect('Growth regular price', monthly.growthOld, '₹799');
  expect('Pro monthly', monthly.pro, '₹1,000/month');
  expect('Pro regular price', monthly.proOld, '₹1,499');
  expect('"2 months free" hidden on Monthly', monthly.twoFree, false);
  expect('buttons', monthly.links, [
    ['https://app.easykharcha.com/signup?v=b&plan=growth', 'Start 3 months free'],
    ['https://app.easykharcha.com/signup?v=b&plan=pro', 'Start 3 months free'],
  ]);
  if (width >= 768) {
    // Growth sits a little higher than Pro, side by side, Growth on the left
    if (monthly.tops[0] > monthly.tops[1] || monthly.tops[1] - monthly.tops[0] > 24) {
      fail(`${where}: Growth and Pro are not side by side with Growth slightly raised (${monthly.tops})`);
    }
    if (!(monthly.lefts[0] < monthly.lefts[1])) fail(`${where}: cards are not in the order Growth, Pro (${monthly.lefts})`);
    if (monthly.tabsShown) fail(`${where}: plan tabs show on a wide screen`);
  } else {
    await checkCarousel(tab, where, width);
  }
  await tab.evaluate(() => document.getElementById('pricing').scrollIntoView({ behavior: 'instant', block: 'start' }));
  await tab.screenshot({ path: join(shots, `home-pricing-monthly-${label}.png`), fullPage: false });

  await tab.click('#pYearly');
  const yearly = await read();
  expect('Growth yearly', yearly.growth, '₹4,999/year');
  expect('Growth regular yearly', yearly.growthOld, '₹7,999');
  expect('Pro yearly', yearly.pro, '₹9,999/year');
  expect('Pro regular yearly', yearly.proOld, '₹14,999');
  expect('"2 months free" shown on Yearly', yearly.twoFree, true);
  if (yearly.overflow) {
    const wide = await tab.evaluate(() =>
      [...document.querySelectorAll('#pricing *')]
        .filter((e) => e.getBoundingClientRect().right > window.innerWidth + 1)
        .slice(0, 3)
        .map((e) => `${e.tagName}.${e.className || e.id} right=${Math.round(e.getBoundingClientRect().right)}`),
    );
    if (wide.length) fail(`${where}: sideways scroll on Yearly (${wide.join(', ')})`);
  }
  await tab.screenshot({ path: join(shots, `home-pricing-yearly-${label}.png`), fullPage: false });

  await tab.click('#pMonthly');
  expect('back to Monthly', (await read()).growth, '₹500/month');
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
    // The sales WhatsApp number (the old +91 95358 76464 is the Cloud API sender and can't take chats).
    if (/95358[ -]?76464|9535876464/.test(html)) fail(`${page.name}: the old WhatsApp number is still on the page`);
    if (page.name === 'home') {
      const link = html.match(/<a href="(https:\/\/wa\.me\/[^"]+)"[^>]*>([^<]*)<\/a>/);
      if (!link || link[1] !== 'https://wa.me/918867464747' || link[2].trim() !== 'WhatsApp +91 88674 64747') {
        fail(`home: the footer WhatsApp link is ${link ? `${link[1]} "${link[2]}"` : 'missing'}, wanted wa.me/918867464747 "WhatsApp +91 88674 64747"`);
      }
    }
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
  // No page-level sideways scroll at any width, on both pages.
  for (const page of PAGES) {
    const tab = await browser.newPage();
    for (let width = 320; width <= 1440; width += 20) {
      await tab.setViewport({ width, height: 800 });
      await tab.goto(base + page.url, { waitUntil: 'load', timeout: 30000 }).catch(() => {});
      const over = await tab.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      if (over > 0) {
        const wide = await tab.evaluate(() =>
          [...document.querySelectorAll('body *')]
            .filter((e) => e.getBoundingClientRect().right > window.innerWidth + 1 && !e.closest('#pcList'))
            .slice(0, 3)
            .map((e) => `${e.tagName}.${e.className || e.id} "${e.textContent.trim().slice(0, 30)}" w=${Math.round(e.getBoundingClientRect().width)}`),
        );
        fail(`${page.name} @${width}px: page scrolls sideways by ${over}px (${wide.join(', ')})`);
      }
    }
    await tab.close();
  }
  for (const width of [375, 414, 768, 1024, 1366]) {
    const tab = await browser.newPage();
    await tab.setViewport({ width, height: 800, hasTouch: width < 768, isMobile: width < 768 });
    await tab.goto(base + '/', { waitUntil: 'networkidle2', timeout: 30000 }).catch(() => {});
    await checkPricing(tab, String(width), width);
    await tab.close();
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
