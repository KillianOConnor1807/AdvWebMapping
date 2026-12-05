{% load static %}// ------------------------------------------------------------
// service worker
// ------------------------------------------------------------

// the service worker for the gym finder pwa (served by dashboard/pwa.py at /sw.js).
// caching strategy, by kind of request:
//   - /static/ files ........ cache-first (file names are content-hashed, so they never go stale)
//   - /api/ get requests .... network-first, falling back to the last saved response when offline
//   - page navigations ...... network-first, falling back to the last visited copy, then /offline/
//   - map tiles ............. cache-first, only tiles the user has already viewed (capped)
//   - bootstrap/leaflet/fonts stale-while-revalidate
// never cached: admin, login, api writes. logging in or out clears the saved pages, so another
// person using the same device cannot be shown someone else's signed-in page

// ------------------------------------------------------------
// caches
// ------------------------------------------------------------

// the version number from pwa.py
const VERSION = '{{ version }}';
const SHELL = 'gf-shell-' + VERSION;   // app shell, replaced when version changes
const PAGES = 'gf-pages';              // last visited html pages
const DATA = 'gf-data';                // geojson from /api/
const TILES = 'gf-tiles';              // map tiles
const CDN = 'gf-cdn';                  // third-party css/js/fonts
// every cache this version uses; any others are old and get deleted
const KEEP = [SHELL, PAGES, DATA, TILES, CDN];

// how many entries each cache may hold before the oldest are dropped
const LIMITS = { [DATA]: 60, [TILES]: 400, [CDN]: 40, [PAGES]: 20 };
// saved as soon as the worker installs, so the offline page always works
const PRECACHE = [
    '/offline/',
    '{% static "css/theme.css" %}',
    '{% static "js/pwa.js" %}',
    '{% static "icons/icon-192.png" %}',
    '{% static "icons/icon-512.png" %}',
];
// other sites we load bootstrap, leaflet and fonts from
const CDN_HOSTS = ['cdn.jsdelivr.net', 'unpkg.com', 'fonts.googleapis.com', 'fonts.gstatic.com'];
// pages that must always come fresh from the server
const NEVER_CACHE = ['/admin/', '/accounts/', '/api-auth/'];

// ------------------------------------------------------------
// install and activate
// ------------------------------------------------------------

// install: save the app shell, then take over without waiting for old tabs to close
self.addEventListener('install', (event) => {
    event.waitUntil(
        caches.open(SHELL).then((cache) => cache.addAll(PRECACHE)).then(() => self.skipWaiting())
    );
});

// activate: delete caches from older versions and start controlling open pages
self.addEventListener('activate', (event) => {
    event.waitUntil(
        caches.keys()
            .then((names) => Promise.all(names.filter((n) => !KEEP.includes(n)).map((n) => caches.delete(n))))
            .then(() => self.clients.claim())
    );
});

// ------------------------------------------------------------
// handling requests
// ------------------------------------------------------------

// every request the page makes comes through here, and is answered from the network or a cache
self.addEventListener('fetch', (event) => {
    const request = event.request;
    const url = new URL(request.url);
    const sameOrigin = url.origin === self.location.origin;

    if (request.method !== 'GET') {
        // signing in or out changes who the saved pages belong to, so forget them.
        if (sameOrigin && url.pathname.startsWith('/accounts/')) {
            event.respondWith(fetch(request).then(async (response) => {
                await caches.delete(PAGES);
                return response;
            }));
        }
        return;  // everything else (api writes etc.) goes straight to the network
    }

    // our own site: pick a strategy by path
    if (sameOrigin) {
        if (NEVER_CACHE.some((prefix) => url.pathname.startsWith(prefix))) return;
        if (url.pathname.startsWith('/static/')) {
            event.respondWith(cacheFirst(request, SHELL));
        } else if (url.pathname.startsWith('/api/')) {
            event.respondWith(networkFirst(request, DATA, 4000, apiOffline));
        } else if (request.mode === 'navigate') {
            event.respondWith(networkFirst(request, PAGES, 5000, pageOffline));
        }
    // map tiles from openstreetmap
    } else if (url.hostname.endsWith('tile.openstreetmap.org')) {
        event.respondWith(cacheFirst(request, TILES));
    // bootstrap, leaflet and fonts
    } else if (CDN_HOSTS.includes(url.hostname)) {
        event.respondWith(staleWhileRevalidate(request, CDN));
    }
});

// ------------------------------------------------------------
// helpers
// ------------------------------------------------------------

// whether a response is worth saving
function cacheable(response) {
    // opaque responses (status 0) are what <img> tiles and no-cors assets return; they are fine to keep.
    return response && (response.ok || response.type === 'opaque');
}

// drops the oldest entries once a cache is over its limit
async function trim(cacheName) {
    const cache = await caches.open(cacheName);
    const keys = await cache.keys();
    const excess = keys.length - (LIMITS[cacheName] || 50);
    for (let i = 0; i < excess; i++) await cache.delete(keys[i]);  // oldest first
}

// saves a copy of a response, then hands the response back
async function store(cacheName, request, response) {
    if (!cacheable(response)) return response;
    const cache = await caches.open(cacheName);
    await cache.put(request, response.clone());
    trim(cacheName);
    return response;
}

// use the saved copy if there is one, otherwise fetch and save it
async function cacheFirst(request, cacheName) {
    const cached = await caches.match(request);
    if (cached) return cached;
    const response = await fetch(request);
    return store(cacheName, request, response);
}

// answer straight away from the saved copy, and fetch a fresh one in the background for next time
async function staleWhileRevalidate(request, cacheName) {
    const cache = await caches.open(cacheName);
    const cached = await cache.match(request);
    const refresh = fetch(request).then((response) => store(cacheName, request, response)).catch(() => cached);
    return cached || refresh;
}

// try the network; if it is slow (weak signal) or down, use the saved copy.
async function networkFirst(request, cacheName, timeoutMs, offlineResponse) {
    const network = fetch(request).then((response) => store(cacheName, request, response));
    network.catch(() => {});  // a late failure after we already answered is not an error
    const timer = new Promise((resolve) => setTimeout(() => resolve(null), timeoutMs));
    try {
        const winner = await Promise.race([network, timer]);
        if (winner) return winner;
    } catch (error) { /* offline: fall through to the saved copy */ }

    const cached = await (await caches.open(cacheName)).match(request);
    if (cached) return cached;
    try {
        return await network;      // slow but alive and nothing saved: keep waiting for it
    } catch (error) {
        return offlineResponse(request);
    }
}

// the answer to an api request when offline with nothing saved
function apiOffline() {
    // same error shape as the rest of the api (see api/exceptions.py)
    return new Response(
        JSON.stringify({ error: 'You are offline and this data has not been saved yet.', code: 'offline' }),
        { status: 503, headers: { 'Content-Type': 'application/json' } }
    );
}

// the answer to a page request when offline with nothing saved: the offline page
async function pageOffline() {
    return (await caches.match('/offline/')) || new Response('You are offline.', { status: 503 });
}
