#!/usr/bin/env node
/**
 * Regression check (Step S5): the menu scan review screen's "Add N dishes". A scan result of 33 dishes
 * in 6 groups (so every group starts collapsed), with names containing slashes, a group called
 * "Takeaway Charges" and ONE dish with no price, is served to the real review screen in a real
 * browser (only the scan-result GET is mocked; the save goes to the real backend).
 *
 *   Phase 1: tap "Add 33 dishes" with the unpriced dish still in. The owner must be told exactly what
 *            is wrong (which dish needs a price), the group holding it must be opened, and NO save
 *            request may have been sent. (The bug: a vague "Something went wrong" over collapsed groups.)
 *   Phase 2: give that dish a price and tap again. A save request MUST be sent, must succeed, and the
 *            screen must go on to the next step with no error banner.
 *
 * Needs the backend (:8000, AI_FAKE not required) and the Expo web app (:8081) running.
 * Run with:  node scripts/menu_review_flow.mjs
 */

import { existsSync } from "node:fs";
import puppeteer from "puppeteer-core";

const APP = process.env.APP_URL ?? "http://localhost:8081";
const API = process.env.API_URL ?? "http://127.0.0.1:8000/api/v1";
const ORIGIN = new URL(APP).origin;
const SCAN_ID = 1;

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

const dish = (name, price) => ({
  name,
  price,
  confidence: 0.95,
  kind: "dish",
  note: "",
  variants: [],
  existing: false,
});

/** 33 dishes, 6 groups; "Mayo Dip" has no price. */
function scanResult() {
  const names = (prefix, count, price) =>
    Array.from({ length: count }, (_, i) =>
      dish(`${prefix} ${i + 1}`, price + i),
    );
  return {
    id: SCAN_ID,
    status: "done",
    is_menu: true,
    sections: [
      { name: "Small Bites", dishes: names("Bite", 8, 80) },
      { name: "Momos", dishes: names("Momo", 7, 120) },
      { name: "MMT Signature", dishes: names("Signature", 6, 220) },
      {
        name: "Rolls / Wraps",
        dishes: [
          dish("Paneer Roll / Wrap", 140),
          dish("Egg Roll / Wrap", 110),
          dish("Chicken Roll / Wrap", 160),
          dish("Veg Roll", 100),
          dish("Mutton Roll / Wrap", 200),
          dish("Combo Roll/Wrap", 180),
        ],
      },
      {
        name: "Dips",
        dishes: [
          dish("Mayo Dip", null),
          dish("Spicy Dip", 20),
          dish("Mint Dip", 20),
        ],
      },
      {
        name: "Takeaway Charges",
        dishes: [
          dish("Parcel Charge", 10),
          dish("Packing Charge / Box", 15),
          dish("Delivery Charge", 30),
        ],
      },
    ],
  };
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

async function main() {
  const mobile = "9" + String(Math.floor(Math.random() * 1e9)).padStart(9, "0");
  const password = `Kharcha${Math.floor(Math.random() * 9000 + 1000)}!`;
  await api("POST", "/auth/signup/", {
    name: "Menu Try",
    business_name: "Menu Try Biz",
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

  const browser = await puppeteer.launch({
    executablePath: findChrome(),
    headless: true,
  });
  try {
    const page = await browser.newPage();
    await page.setViewport({ width: 1100, height: 900 });
    const saves = [];
    const consoleErrors = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    const cors = {
      "Access-Control-Allow-Origin": ORIGIN,
      "Access-Control-Allow-Headers": "authorization, content-type",
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    };
    await page.setRequestInterception(true);
    page.on("request", (request) => {
      const url = request.url();
      if (
        url.includes(`/ai/menu-scans/${SCAN_ID}/`) &&
        !url.includes("ek-setup")
      ) {
        if (request.method() === "OPTIONS") {
          request.respond({ status: 204, headers: cors });
        } else {
          request.respond({
            status: 200,
            headers: { ...cors, "Content-Type": "application/json" },
            body: JSON.stringify(scanResult()),
          });
        }
        return;
      }
      if (url.includes("/sell-items/bulk/") && request.method() === "POST")
        saves.push(url);
      request.continue();
    });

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
    await page.goto(
      `${APP}/menu-scan/review?businessId=${businessId}&scanId=${SCAN_ID}&returnTo=onboarding`,
      {
        waitUntil: "domcontentloaded",
        timeout: 120_000,
      },
    );
    await waitForText(page, "Add 33", 120_000);
    expect(true, "the review screen shows the 33 scanned dishes");
    let body = await text(page);
    expect(
      body.includes("Small Bites") && body.includes("Takeaway Charges"),
      "all 6 groups are listed",
    );
    expect(
      !body.includes("Mayo Dip"),
      "the groups start collapsed (so a problem inside one is hidden)",
    );

    // --- phase 1: an unpriced dish ---
    const addButton = await page.waitForSelector(
      '::-p-xpath(//*[starts-with(normalize-space(text()), "Add 33")])',
    );
    await addButton.click();
    await waitForText(page, "selling price", 15_000);
    body = await text(page);
    expect(
      body.includes("Mayo Dip"),
      "the banner names the dish that needs a price, and its group was opened",
    );
    expect(
      body.includes("Enter a selling price."),
      "the dish row itself shows the problem",
    );
    expect(
      !body.includes("Something went wrong"),
      'no vague "Something went wrong"',
    );
    expect(
      saves.length === 0,
      "no save request was sent while a dish had no price",
    );

    // --- phase 2: price it and add ---
    const priceInput = await page.waitForSelector(
      'input[aria-label^="Selling price"][aria-label$="Mayo Dip"]',
    );
    await priceInput.click({ clickCount: 3 });
    await priceInput.type("25");
    const again = await page.waitForSelector(
      '::-p-xpath(//*[starts-with(normalize-space(text()), "Add 33")])',
    );
    await again.click();
    await page
      .waitForFunction(() => location.pathname.startsWith("/menu-scan/ek"), {
        timeout: 30_000,
      })
      .catch(() => {});
    body = await text(page);
    expect(
      saves.length === 1,
      "the save request (sell-items/bulk) was sent exactly once",
    );
    expect(
      !body.includes("Something went wrong") &&
        !body.includes("Can't reach EasyKharcha"),
      "the screen shows no error after the save",
    );
    expect(
      page.url().includes("/menu-scan/ek"),
      "it moved on to the next step",
    );
    const items = await api(
      "GET",
      `/businesses/${businessId}/sell-items/`,
      null,
      access,
    );
    expect(
      items.length === 33,
      `all 33 dishes were really saved (found ${items.length})`,
    );
    expect(
      items.some((i) => i.name === "Paneer Roll / Wrap") &&
        items.some((i) => i.group === "Takeaway Charges"),
      "names with slashes and the Takeaway Charges group were accepted",
    );
    console.log(
      "Done. Review to Add dishes works with an unpriced dish in a collapsed group.",
    );
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err.message);
  process.exitCode = 1;
});
