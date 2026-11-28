// EasyKharcha service worker — registered only in production builds (see
// src/pwa/registerServiceWorker.ts). CACHE_VERSION's placeholder is replaced with the build
// timestamp by scripts/patch_web_shell.mjs on every `npm run build:web`, so every deploy produces a
// byte-different sw.js — without that, a browser has no way to notice a new version is available at
// all, since it only checks for an update by re-fetching sw.js and diffing the bytes.
const CACHE_VERSION = '__EK_BUILD_VERSION__';
const CACHE_NAME = `easykharcha-shell-${CACHE_VERSION}`;

// Never cached, regardless of method: the backend API, anything auth-related, and uploaded media
// (business logos) — all of it needs to be live, not a stale snapshot.
function isNeverCached(url) {
  return url.pathname.startsWith('/api/') || url.pathname.startsWith('/media/');
}

// What a request gets when the network failed AND nothing usable is cached. A page navigation gets a
// small readable page with a "Try again" button; anything else (a script, an icon) gets a plain 503.
// Either way the fetch event ALWAYS answers with a real Response: a rejected respondWith() shows up as
// "The FetchEvent ... resulted in a network error response" and "Uncaught (in promise) TypeError:
// Failed to fetch" and can leave the app half loaded.
const OFFLINE_PAGE =
  '<!doctype html><html lang="en"><head><meta charset="utf-8">' +
  '<meta name="viewport" content="width=device-width,initial-scale=1"><title>EasyKharcha</title></head>' +
  '<body style="font-family:system-ui,sans-serif;max-width:420px;margin:15vh auto;padding:0 20px;color:#22312E">' +
  '<h1 style="font-size:22px">Can\'t reach EasyKharcha</h1>' +
  '<p>Check your internet connection, then try again. Nothing you entered has been lost.</p>' +
  '<button onclick="location.reload()" style="font-size:17px;padding:12px 20px;border:0;border-radius:999px;' +
  'background:#1F6F63;color:#fff">Try again</button></body></html>';

function fallbackResponse(request) {
  if (request.mode === 'navigate') {
    return new Response(OFFLINE_PAGE, {
      status: 503,
      headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' },
    });
  }
  return new Response('', {
    status: 503,
    statusText: 'Offline',
    headers: { 'Cache-Control': 'no-store' },
  });
}

// A cache write that fails (storage full, an odd response) must never break the request it belongs to.
function putQuietly(cache, request, response) {
  return cache.put(request, response).catch(() => {});
}

self.addEventListener('install', () => {
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((key) => key !== CACHE_NAME).map((key) => caches.delete(key))),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  // Only GET is ever cached or served from cache — every write always goes straight to the network,
  // untouched by this worker (and the app itself already refuses to send one at all while offline;
  // see src/api/client.ts).
  if (request.method !== 'GET') return;

  const url = new URL(request.url);
  // Same-origin only — this also means the landing page can never be touched by this worker: it's
  // served from a different origin (a different port in dev, a different domain in production), a
  // page this service worker has no scope over and was never asked to fetch or cache.
  if (url.origin !== self.location.origin || isNeverCached(url)) return;

  event.respondWith(
    (async () => {
      const cache = await caches.open(CACHE_NAME);
      const cached = await cache.match(request);

      if (request.mode === 'navigate') {
        // Network-first for the HTML shell itself, so a logged-in user always sees the latest
        // build when online; falls back to whatever shell is cached (or the cached "/") when not.
        try {
          const response = await fetch(request);
          if (response.ok) await putQuietly(cache, request, response.clone());
          return response;
        } catch {
          return (
            (await cache.match(request)) ||
            (await cache.match('/')) ||
            cached ||
            fallbackResponse(request)
          );
        }
      }

      // Cache-first for everything else same-origin (hashed JS/CSS bundles, bundled fonts, icons) —
      // their filenames change when their content does, so a cache hit is always still correct.
      if (cached) return cached;
      try {
        const response = await fetch(request);
        if (response.ok) await putQuietly(cache, request, response.clone());
        return response;
      } catch {
        return fallbackResponse(request);
      }
    })().catch(() => fallbackResponse(request)),
  );
});
