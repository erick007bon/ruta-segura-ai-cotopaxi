const CACHE_STATIC = "ruta-segura-static-v5";
const CACHE_DATA = "ruta-segura-data-v5";

const PRECACHE_STATIC = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=5",
  "/static/app.js?v=5",
  "/static/cotopaxi-bg.webp",
  "/static/icon-coe.svg"
];

const PRECACHE_DATA = [
  "/api/mapa-datos",
  "/api/cupos",
  "/api/health"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    Promise.all([
      caches.open(CACHE_STATIC).then((cache) => Promise.allSettled(PRECACHE_STATIC.map((u) => cache.add(u)))),
      caches.open(CACHE_DATA).then((cache) => Promise.allSettled(PRECACHE_DATA.map((u) => cache.add(u)))),
    ])
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys
          .filter((k) => k !== CACHE_STATIC && k !== CACHE_DATA)
          .map((k) => caches.delete(k))
      )
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // Datos geográficos y cupos: Network-First con respaldo offline en CACHE_DATA
  if (
    url.pathname === "/api/mapa-datos" ||
    url.pathname === "/api/cupos" ||
    url.pathname === "/api/health" ||
    url.pathname === "/api/buscar-familiar" ||
    url.pathname === "/api/bloqueos"
  ) {
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res.ok) {
            const copy = res.clone();
            caches.open(CACHE_DATA).then((c) => c.put(req, copy));
          }
          return res;
        })
        .catch(() => caches.match(req, { cacheName: CACHE_DATA }))
    );
    return;
  }

  // Documento raíz: Network-First para evitar mezcla de HTML viejo con CSS/JS nuevos
  if (url.pathname === "/") {
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res.ok) {
            const copy = res.clone();
            caches.open(CACHE_STATIC).then((c) => c.put(req, copy));
          }
          return res;
        })
        .catch(() => caches.match(req, { cacheName: CACHE_STATIC }))
    );
    return;
  }

  // Estáticos versionados y manifest: Stale-While-Revalidate + fallback offline
  if (url.pathname.startsWith("/static/") || url.pathname === "/manifest.json") {
    event.respondWith(
      caches.match(req, { cacheName: CACHE_STATIC }).then((cached) => {
        const fetched = fetch(req)
          .then((res) => {
            if (res.ok) {
              const copy = res.clone();
              caches.open(CACHE_STATIC).then((c) => c.put(req, copy));
            }
            return res;
          })
          .catch(() => cached);
        return cached || fetched;
      })
    );
  }
});
