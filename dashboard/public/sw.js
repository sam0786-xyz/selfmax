// Opens the app instantly from the Home Screen, even while the server is waking up.
// Only the app's own page, scripts, styles, fonts and icons are kept: never /v1 or /auth responses,
// so no personal data is stored here. The page is shown from the cache and refreshed in the
// background, so a new version appears on the next open.
const SHELL = "selfmax-shell-v1";
const STATIC = "selfmax-static-v1";

// The initial page and its scripts can finish loading before this worker takes control.
// Warm the cache from the static export so a first-session reload also works offline.
self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const response = await fetch("/", { cache: "reload" });
    if (!response.ok) throw new Error("Dashboard unavailable");
    const html = await response.clone().text();
    const assets = new Set(Array.from(html.matchAll(/(?:src|href)="(\/_next\/static\/[^"]+)"/g), (m) => m[1]));
    const cache = await caches.open(STATIC);
    await cache.addAll([...assets]);
    await (await caches.open(SHELL)).put("/", response);
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== SHELL && key !== STATIC).map((key) => caches.delete(key))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin) return;

  if (request.mode === "navigate" && url.pathname === "/") {
    event.respondWith(
      caches.open(SHELL).then(async (cache) => {
        const cached = await cache.match("/");
        const network = fetch(request)
          .then((response) => {
            if (response.ok) cache.put("/", response.clone());
            return response;
          })
          .catch(() => cached);
        if (cached) {
          event.waitUntil(network);
          return cached;
        }
        return network;
      }),
    );
    return;
  }

  if (url.pathname === "/training.jpg" || url.pathname.startsWith("/_next/static/") || /^\/(icon|apple-icon)\.png$/.test(url.pathname)) {
    event.respondWith(
      caches.open(STATIC).then(async (cache) => {
        const cached = await cache.match(request);
        if (cached) return cached;
        const response = await fetch(request);
        if (response.ok) cache.put(request, response.clone());
        return response;
      }),
    );
  }
});
