// =============================================================================
// Academy Guinéenne — Service Worker Offline (Guinea Edition)
// =============================================================================
// Strategy:
//   - Static assets (JS/CSS/fonts/images): Cache-First (serve from cache, update in background)
//   - Navigation (HTML): Network-First with offline fallback to the cached app shell
//   - API calls (/api/..., backend host): NEVER intercepted — pass through to network
//
// This SW solves the "Failed to fetch" error from previous Workbox implementation
// by explicitly excluding all API traffic. Offline data sync is handled at the
// application layer via IndexedDB (Dexie). The SW only manages the app shell.
//
// v5 (FINAL99 V15, essai hors connexion réel du 2026-12-16) :
//   - le repli hors ligne ne fonctionnait jamais : `caches.match(a) || caches.match(b)`
//     teste une Promise (toujours vraie), donc la page de secours n'était jamais
//     servie (ERR_FAILED à l'ouverture sans réseau) ;
//   - au premier passage, les fichiers de l'application étaient chargés AVANT que
//     le SW ne contrôle la page et n'étaient jamais mis en cache : ils sont
//     désormais pré-chargés à l'installation (fichiers cités par index.html) et
//     la page envoie la liste de ceux déjà chargés (message CACHE_URLS).
// =============================================================================

const CACHE_NAME = "schoolflow-offline-v5";
const SHELL_CACHE = "schoolflow-shell-v5";
const SHELL_KEY = "/";

// API patterns to NEVER intercept — always pass through to network
const API_PATTERNS = [
  /\/api\/v1\//,
  /localhost:8000/,
  /\.onrender\.com/,
  /\.railway\.app/,
  /\.fly\.dev/,
  /\/api-proxy\//,
];

function isApiRequest(url) {
  try {
    if (new URL(url).pathname.startsWith("/api/")) return true;
  } catch {
    return true; // URL illisible : ne pas intercepter
  }
  return API_PATTERNS.some((pattern) => pattern.test(url));
}

function isSameOrigin(url) {
  try {
    return new URL(url).origin === self.location.origin;
  } catch {
    return false;
  }
}

function isStaticAsset(url) {
  // Vite build output: /assets/vendor-xxx-[hash].js, /assets/index-[hash].css, etc.
  return (
    /\/assets\/.*\.(js|css|woff2?|ttf|eot)/.test(url) ||
    /\.(png|jpg|jpeg|svg|ico|webp|gif)(\?.*)?$/.test(url)
  );
}

/** Met en cache les URL statiques same-origin absentes du cache. Chaque échec
 * est isolé (un fichier manquant n'empêche pas les autres). */
async function cacheStaticUrls(urls) {
  const cache = await caches.open(CACHE_NAME);
  const wanted = [...new Set(urls)].filter(
    (u) => isSameOrigin(u) && isStaticAsset(u) && !isApiRequest(u)
  );
  await Promise.allSettled(
    wanted.map(async (u) => {
      if (await cache.match(u)) return;
      const response = await fetch(u, { credentials: "same-origin" });
      if (response.ok) await cache.put(u, response);
    })
  );
}

/** Fichiers cités par index.html (scripts, styles, préchargements). */
function assetUrlsFromHtml(html) {
  const urls = [];
  const re = /(?:src|href)="(\/assets\/[^"]+)"/g;
  let m;
  while ((m = re.exec(html)) !== null) {
    urls.push(new URL(m[1], self.location.origin).href);
  }
  return urls;
}

// ── Install: cache the app shell and the files index.html references ─────────
self.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      try {
        const response = await fetch(SHELL_KEY, { cache: "no-store" });
        if (response.ok) {
          const html = await response.clone().text();
          const shell = await caches.open(SHELL_CACHE);
          await shell.put(SHELL_KEY, response);
          await cacheStaticUrls(assetUrlsFromHtml(html));
        }
      } catch {
        // Hors ligne à l'installation : le cache se remplira à la visite suivante.
      }
      await self.skipWaiting();
    })()
  );
});

// ── Activate: remove old caches ───────────────────────────────────────────────
self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((k) => k !== CACHE_NAME && k !== SHELL_CACHE)
            .map((k) => caches.delete(k))
        )
      )
      .then(() => self.clients.claim())
  );
});

/** Réponse de secours hors ligne : la page demandée si elle est en cache,
 * sinon le shell de l'application (SPA : même index.html pour toutes les
 * routes), sinon une page minimale explicite — jamais une réponse vide. */
async function offlineNavigationResponse(request) {
  const cached =
    (await caches.match(request)) ||
    (await caches.match(SHELL_KEY)) ||
    (await caches.match("/index.html"));
  if (cached) return cached;
  return new Response(
    "<!doctype html><meta charset=utf-8><title>Hors connexion</title>" +
      "<p>Pas de connexion, et l'application n'a pas encore été ouverte en ligne sur cet appareil.</p>",
    { status: 503, headers: { "Content-Type": "text/html; charset=utf-8" } }
  );
}

// ── Fetch: route requests ─────────────────────────────────────────────────────
self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = request.url;

  // ── 1. Skip non-GET, cross-origin and API calls entirely ──────────────────
  if (request.method !== "GET" || isApiRequest(url) || !isSameOrigin(url)) {
    return; // Let browser handle normally
  }

  // ── 2. Navigation requests (HTML pages) ───────────────────────────────────
  // Network-first: fresh HTML when online; the SPA shell is refreshed under a
  // single key so the cache does not grow with every visited route.
  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request)
        .then((response) => {
          const type = response.headers.get("content-type") || "";
          if (response.ok && type.includes("text/html")) {
            const clone = response.clone();
            caches.open(SHELL_CACHE).then((cache) => cache.put(SHELL_KEY, clone));
          }
          return response;
        })
        .catch(() => offlineNavigationResponse(request))
    );
    return;
  }

  // ── 3. Static assets: Cache-First ─────────────────────────────────────────
  // Hashed assets (immutable) → serve from cache immediately
  // Non-hashed assets → revalidate in background
  if (isStaticAsset(url)) {
    event.respondWith(
      caches.match(request).then((cached) => {
        if (cached) {
          // Has a hash in filename → truly immutable, serve directly
          if (/\/assets\/.*-[a-zA-Z0-9_-]{8,}\./.test(url)) {
            return cached;
          }
          // No hash → revalidate in background (stale-while-revalidate)
          fetch(request)
            .then((response) => {
              if (response.ok) {
                const clone = response.clone();
                caches.open(CACHE_NAME).then((cache) => cache.put(request, clone));
              }
            })
            .catch(() => {});
          return cached; // Return cached immediately, update in background
        }

        // Not cached: fetch and store
        return fetch(request).then((response) => {
          if (response.ok) {
            const clone = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, clone));
          }
          return response;
        });
      })
    );
    return;
  }

  // ── 4. Everything else: Network-only ──────────────────────────────────────
  // Don't cache dynamic content (unknown patterns, WebSocket upgrades, etc.)
});

// ── Message: force update / cache files already loaded by the page ───────────
self.addEventListener("message", (event) => {
  const data = event.data;
  if (!data) return;
  if (data.type === "SKIP_WAITING") {
    self.skipWaiting();
  }
  if (data.type === "CLEAR_CACHE") {
    caches.keys().then((keys) => Promise.all(keys.map((k) => caches.delete(k))));
  }
  // Fichiers chargés avant que le SW ne contrôle la page (premier passage) :
  // sans cela, ils ne seraient jamais disponibles hors ligne.
  if (data.type === "CACHE_URLS" && Array.isArray(data.urls)) {
    const urls = data.urls.filter((u) => typeof u === "string").slice(0, 500);
    event.waitUntil(cacheStaticUrls(urls));
  }
});
