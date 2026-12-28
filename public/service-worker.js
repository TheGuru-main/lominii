const CACHE_NAME = 'lominii-v16-landing-offline';
const STATIC_ASSETS = [
  '/',
  '/index.html',
  '/manifest.json',
  '/icons/icon-192.png',
  '/icons/icon-512.png',
  '/icons/icon-maskable-512.png',
  '/css/common.css',
  '/css/landing.css',
  '/css/dashboard.css',
  '/css/search.css',
  '/css/settings.css',
  '/css/footer.css',
  '/css/lominii-keyboard.css',
  '/css/modal.css',
  '/css/profile.css',
  '/css/games.css',
  '/css/quran.css',
  '/css/lomimail-registration.css',
  '/css/scrapingbee.css',
  '/js/api.js',
  '/js/common.js',
  '/js/landing.js',
  '/js/search.js',
  '/js/settings.js',
  '/js/profile.js',
  '/js/quran.js',
  '/js/lominii-keyboard.js',
  '/js/google-signin.js',
  '/js/lomimail-registration.js',
  '/js/scrapingbee.js',
  '/js/newsnotificationmanager.js',
];

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE_NAME);
    await Promise.all(STATIC_ASSETS.map(async (url) => {
      try {
        const res = await fetch(url, { cache: 'no-store' });
        if (res.ok) await cache.put(url, res);
      } catch (_) {}
    }));
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)));
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (req.headers.has('Authorization') || url.pathname.startsWith('/api/') || url.pathname.startsWith('/auth/')) return;

  event.respondWith((async () => {
    const cache = await caches.open(CACHE_NAME);
    try {
      const fresh = await fetch(req, { cache: 'no-store' });
      if (fresh && fresh.ok && fresh.type === 'basic') {
        cache.put(req, fresh.clone()).catch(() => {});
      }
      return fresh;
    } catch (_) {
      const cached = await cache.match(req) || await cache.match(url.pathname);
      if (cached) return cached;
      // query-string CSS/JS: try path without search
      if (url.search) {
        const bare = await cache.match(url.pathname);
        if (bare) return bare;
      }
      if (req.mode === 'navigate') {
        const fallback = await cache.match('/index.html') || await cache.match('/');
        if (fallback) return fallback;
      }
      return new Response('Offline', { status: 503, headers: { 'Content-Type': 'text/plain' } });
    }
  })());
});
