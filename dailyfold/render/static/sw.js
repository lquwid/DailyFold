/* The Daily Fold service worker: the latest edition and its pictures stay readable offline. */
const VERSION = "df-__BUILD__";
const SHELL = ["./", "./assets/fold.css?v=__ASSETV__", "./assets/fold.js?v=__ASSETV__", "./manifest.webmanifest", "./assets/icons/icon-192.png"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(VERSION).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k.startsWith("df-") && k !== VERSION).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

async function networkFirst(request) {
  const cache = await caches.open(VERSION);
  try {
    const response = await fetch(request);
    if (response.ok) cache.put(request, response.clone());
    return response;
  } catch {
    return (await cache.match(request)) || (await cache.match("./")) || Response.error();
  }
}

async function cacheFirst(request) {
  const cache = await caches.open(VERSION);
  const hit = await cache.match(request);
  if (hit) return hit;
  const response = await fetch(request);
  if (response.ok || response.type === "opaque") cache.put(request, response.clone());
  return response;
}

async function staleWhileRevalidate(request) {
  const cache = await caches.open(VERSION);
  const hit = await cache.match(request);
  const refresh = fetch(request).then((response) => {
    if (response.ok) cache.put(request, response.clone());
    return response;
  }).catch(() => hit);
  return hit || refresh;
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (request.mode === "navigate") { event.respondWith(networkFirst(request)); return; }
  if (url.origin === self.location.origin) {
    event.respondWith(url.pathname.includes("/media/") ? cacheFirst(request) : staleWhileRevalidate(request));
    return;
  }
  if (/(^|\.)fonts\.(googleapis|gstatic)\.com$|^unpkg\.com$/.test(url.hostname)) {
    event.respondWith(cacheFirst(request));
  }
  // Radar tiles and APIs go straight to the network so the live map is never stale.
});
