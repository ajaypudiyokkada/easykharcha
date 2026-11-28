#!/usr/bin/env node
/**
 * Browser pass (Step 78): the Edit stock item sheet at PHONE width. An item with no history shows
 * "Delete item" and its confirm dialog (with "Used in N dishes"); an item with a purchase shows the
 * Hide item text instead, and the unit-locked banner names the real reason. Checks that the buttons
 * and the confirm dialog sit inside the 390px-wide screen. Saves screenshots to docs/screens/step78/.
 *
 * Needs the backend (:8000) and the Expo web app (:8081) running. Run: node scripts/stock_delete_ui.mjs
 */

import { existsSync, mkdirSync } from "node:fs";
import puppeteer from "puppeteer-core";

const APP = process.env.APP_URL ?? "http://localhost:8081";
const API = process.env.API_URL ?? "http://127.0.0.1:8000/api/v1";
const ORIGIN = new URL(APP).origin;
const SHOTS = new URL(
  "../docs/screens/step78/",
  import.meta.url,
).pathname.replace(/^\/([A-Za-z]:)/, "$1");

function findChrome() {
  const found = [
    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
  ].find((p) => existsSync(p));
  const chosen = process.env.CHROME_PATH ?? found;
  if (!chosen) throw new Error("No Chrome or Edge found; set CHROME_PATH.");
  return chosen;
}

async function api(method, route, body, token) {
  const response = await fetch(`${API}${route}`, {
    method,
    headers: {
      "Content-Type": "application/json",
      Origin: ORIGIN,
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok)
    throw new Error(
      `${method} ${route} -> ${response.status} ${JSON.stringify(data)}`,
    );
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
    await page.waitForFunction(
      (t) => document.body.innerText.includes(t),
      { timeout },
      wanted,
    );
  } catch {
    const seen = (await text(page)).replace(/\s+/g, " ").slice(0, 300);
    throw new Error(
      `Never saw "${wanted}" at ${page.url()}. The page said: ${seen}`,
    );
  }
}

/** True when the element whose text starts with `label` is fully inside the 390px viewport. */
async function fits(page, label) {
  return page.evaluate((wanted) => {
    const nodes = [...document.querySelectorAll("div,span,h1,h2,h3,h4,p")].filter(
      (n) => n.children.length === 0 && n.textContent.trim().startsWith(wanted),
    );
    const node = nodes[nodes.length - 1];
    if (!node) return false;
    const box = node.getBoundingClientRect();
    return box.left >= 0 && box.right <= window.innerWidth;
  }, label);
}

async function main() {
  mkdirSync(SHOTS, { recursive: true });
  const mobile = "9" + String(Math.floor(Math.random() * 1e9)).padStart(9, "0");
  const password = `Kharcha${Math.floor(Math.random() * 9000 + 1000)}!`;
  await api("POST", "/auth/signup/", {
    name: "Delete Try",
    business_name: "Delete Try Biz",
    mobile,
    password,
    consent: true,
  });
  const { access, refresh } = await api("POST", "/auth/login/", {
    mobile,
    secret: password,
  });
  const me = await api("GET", "/me/", null, access);
  const businessId = me.businesses[0].id;
  await api(
    "PATCH",
    `/businesses/${businessId}/`,
    { business_type: "cloud_kitchen", city: "Pune" },
    access,
  ).catch(() => {});
  const created = await api(
    "POST",
    `/businesses/${businessId}/stock-items/bulk/`,
    {
      items: [
        { name: "Black pepper", unit: "g" },
        { name: "Basmati rice", unit: "g" },
      ],
    },
    access,
  );
  const pepper = created.find((i) => i.name === "Black pepper").id;
  const rice = created.find((i) => i.name === "Basmati rice").id;
  await api(
    "POST",
    `/businesses/${businessId}/sell-items/`,
    {
      name: "Pepper Chicken",
      selling_price: "120",
      ingredients: [{ stock_item: pepper, quantity: "5" }],
    },
    access,
  );
  await api(
    "POST",
    `/businesses/${businessId}/purchases/`,
    {
      supplier_name: "Market",
      purchase_date_time: new Date().toISOString(),
      lines: [
        { stock_item: rice, quantity: "10", unit_price: "1", line_total: "10" },
      ],
    },
    access,
  );

  const browser = await puppeteer.launch({
    executablePath: findChrome(),
    headless: true,
  });
  try {
    const page = await browser.newPage();
    await page.setViewport({ width: 390, height: 780, isMobile: true });
    await page.goto(`${APP}/`, {
      waitUntil: "domcontentloaded",
      timeout: 120_000,
    });
    await page.evaluate(
      (a, r) => {
        localStorage.setItem("easykharcha.access", a);
        localStorage.setItem("easykharcha.refresh", r);
      },
      access,
      refresh,
    );
    await page.goto(`${APP}/settings/stock`, {
      waitUntil: "domcontentloaded",
      timeout: 120_000,
    });
    await waitForText(page, "Black pepper", 120_000);

    // 1. no history: Delete item + confirm sheet
    await (await page.waitForSelector('[aria-label="Black pepper"]')).click();
    await waitForText(page, "Delete item");
    let body = await text(page);
    expect(
      !body.includes("history, so its unit"),
      "no 'unit can't be changed' banner on an item with no history",
    );
    expect(
      await fits(page, "Delete item"),
      "the Delete item button fits inside the phone screen",
    );
    await page.screenshot({ path: `${SHOTS}edit-no-history.png` });
    await (
      await page.waitForSelector(
        '::-p-xpath(//*[normalize-space(text())="Delete item"])',
      )
    ).click();
    await waitForText(page, "Delete Black pepper?");
    await new Promise((resolve) => setTimeout(resolve, 900)); // let the fade finish
    body = await text(page);
    expect(
      body.includes("Used in 1 dish. It will be removed from it."),
      "the confirm says it is used in 1 dish",
    );
    await page.screenshot({ path: `${SHOTS}confirm-delete.png` });
    expect(
      await fits(page, "Delete Black pepper?"),
      "the confirm dialog fits inside the phone screen",
    );
    await page.screenshot({ path: `${SHOTS}confirm-delete.png` });
    await (
      await page.waitForSelector(
        '::-p-xpath(//*[normalize-space(text())="Delete"])',
      )
    ).click();
    await page.waitForFunction(
      () => !document.body.innerText.includes("Black pepper"),
      { timeout: 20_000 },
    );
    expect(true, "Black pepper is gone from the list after Delete");

    // 2. real history: Hide item, with the reason text
    await (await page.waitForSelector('[aria-label="Basmati rice"]')).click();
    await waitForText(page, "Hide item");
    body = await text(page);
    expect(
      body.includes("This item has purchases, so its unit can't be changed."),
      "the lock banner names the real reason (purchases)",
    );
    expect(
      body.includes("can't be deleted. Hide it"),
      "the Hide explanation is shown",
    );
    expect(
      !body.includes("Delete item"),
      "no Delete item button for an item with history",
    );
    expect(
      await fits(page, "Hide item"),
      "the Hide item button fits inside the phone screen",
    );
    await page.screenshot({ path: `${SHOTS}edit-with-history.png` });
    await (
      await page.waitForSelector(
        '::-p-xpath(//*[normalize-space(text())="Hide item"])',
      )
    ).click();
    await page.waitForFunction(
      () => !document.body.innerText.includes("Basmati rice"),
      { timeout: 20_000 },
    );
    await waitForText(page, "Show hidden items (1)");
    await (
      await page.waitForSelector(
        '::-p-xpath(//*[starts-with(normalize-space(text()),"Show hidden items")])',
      )
    ).click();
    await waitForText(page, "Basmati rice");
    expect(true, "the hidden item returns under 'Show hidden items'");
    console.log("Done. Delete / hide fit and work at phone width.");
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err.message);
  process.exitCode = 1;
});
