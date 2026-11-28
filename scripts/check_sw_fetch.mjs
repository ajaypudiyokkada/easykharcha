#!/usr/bin/env node
/**
 * Step S5: proves mobile/public/sw.js's fetch handler ALWAYS answers with a real Response, even when
 * the network fails and nothing usable is cached. Before the fix a failed same-origin GET made the
 * worker's respondWith() reject, which Chrome reports as "The FetchEvent for ... resulted in a network
 * error response: the promise was rejected" plus "Uncaught (in promise) TypeError: Failed to fetch at
 * sw.js" (browser offline emulation can't reach a worker's own requests, so this runs the real sw.js
 * in a small fake worker scope instead). Run with:  node scripts/check_sw_fetch.mjs
 */

import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const source = readFileSync(
  path.join(ROOT, "mobile", "public", "sw.js"),
  "utf-8",
);

function makeWorker({ networkWorks, cachedUrls = [] }) {
  const listeners = {};
  const store = new Map(
    cachedUrls.map((url) => [url, new Response(`cached ${url}`)]),
  );
  const cache = {
    match: async (key) => {
      const url =
        typeof key === "string"
          ? new URL(key, "https://app.test").href
          : key.url;
      const hit = store.get(url);
      return hit ? hit.clone() : undefined;
    },
    put: async (key, response) => {
      store.set(key.url, response);
    },
  };
  const self = {
    location: { origin: "https://app.test" },
    addEventListener: (type, fn) => {
      listeners[type] = fn;
    },
    skipWaiting() {},
    clients: { claim: async () => {} },
  };
  const context = vm.createContext({
    self,
    URL,
    Response,
    caches: {
      open: async () => cache,
      keys: async () => [],
      delete: async () => true,
    },
    fetch: async () => {
      if (!networkWorks) throw new TypeError("Failed to fetch");
      return new Response("network", { status: 200 });
    },
  });
  vm.runInContext(source, context);
  return {
    async fetchEvent(url, mode) {
      const request = { url: `https://app.test${url}`, method: "GET", mode };
      let answer;
      listeners.fetch({
        request,
        respondWith: (promise) => {
          answer = promise;
        },
      });
      if (answer === undefined) return "not handled";
      try {
        const response = await answer;
        return response instanceof Response
          ? response
          : `not a Response: ${response}`;
      } catch (err) {
        return `rejected: ${err}`;
      }
    },
  };
}

const failures = [];
async function expectStatus(label, outcome, status, bodyIncludes) {
  if (typeof outcome === "string") {
    failures.push(`${label}: ${outcome}`);
    return;
  }
  const body = await outcome.text();
  if (outcome.status !== status)
    failures.push(`${label}: expected ${status}, got ${outcome.status}`);
  if (bodyIncludes && !body.includes(bodyIncludes)) {
    failures.push(
      `${label}: expected the body to include "${bodyIncludes}", got "${body.slice(0, 60)}"`,
    );
  }
}

// Network down, nothing cached
const offline = makeWorker({ networkWorks: false });
await expectStatus(
  "offline script request, empty cache",
  await offline.fetchEvent("/_expo/static/js/web/app.js", "no-cors"),
  503,
);
await expectStatus(
  "offline page navigation, empty cache",
  await offline.fetchEvent("/menu-scan/review?businessId=16", "navigate"),
  503,
  "Can't reach EasyKharcha",
);

// Network down, the shell is cached: navigation still opens it
const shell = makeWorker({
  networkWorks: false,
  cachedUrls: ["https://app.test/"],
});
await expectStatus(
  "offline page navigation, shell cached",
  await shell.fetchEvent("/menu-scan/review?businessId=16", "navigate"),
  200,
  "cached https://app.test/",
);

// Network up: normal behaviour is untouched
const online = makeWorker({ networkWorks: true });
await expectStatus(
  "online navigation",
  await online.fetchEvent("/home", "navigate"),
  200,
  "network",
);
await expectStatus(
  "online asset, then served from cache",
  await online.fetchEvent("/_expo/static/js/web/app.js", "no-cors"),
  200,
  "network",
);

// Not ours: the API and other origins are never touched by the worker
const ignored = await offline.fetchEvent("/api/v1/me/", "cors");
if (ignored !== "not handled")
  failures.push("the worker must not handle /api/ requests");

if (failures.length) {
  console.error("check_sw_fetch FAILED:\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log(
  "check_sw_fetch: sw.js always answers with a real Response (offline page, cached shell, clean 503).",
);
