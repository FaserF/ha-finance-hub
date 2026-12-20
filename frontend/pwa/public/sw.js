/* Lightweight scope-safe Service Worker for Finance & Banking Hub Standalone PWA. */
const CACHE_NAME = "finance-hub-pwa-v1";

self.addEventListener("install", (event) => {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))),
    ).then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.pathname.startsWith("/api/finance_hub/pwa/rpc") || url.pathname.startsWith("/api/finance_hub/pwa/session") || url.pathname.startsWith("/oauth2/")) {
    return;
  }
  if (url.pathname.startsWith("/api/finance_hub/static/")) {
    event.respondWith(
      caches.open(CACHE_NAME).then((cache) =>
        cache.match(req).then((cached) =>
          cached || fetch(req).then((res) => {
            if (res.ok) cache.put(req, res.clone());
            return res;
          }),
        ),
      ),
    );
  }
});
