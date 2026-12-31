const CACHE_NAME = 'lominii-v18-hitl-serp-general';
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
  '/js/performSearch.js',
  '/js/settings.js',
  '/js/profile.js',
  '/js/quran.js',
  '/js/lominii-keyboard.js',
  '/js/google-signin.js',
  '/js/lomimail-registration.js',
  '/js/scrapingbee.js',
  '/js/newsnotificationmanager.js'
];

self.addEventListener('install', function (event) {
  event.waitUntil((async function () {
    var cache = await caches.open(CACHE_NAME);
    await Promise.all(STATIC_ASSETS.map(async function (url) {
      try {
        var res = await fetch(url, { cache: 'no-store' });
        if (res.ok) await cache.put(url, res);
      } catch (e) {}
    }));
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', function (event) {
  event.waitUntil((async function () {
    var keys = await caches.keys();
    await Promise.all(keys.filter(function (k) {
      return k !== CACHE_NAME;
    }).map(function (k) {
      return caches.delete(k);
    }));
    await self.clients.claim();
  })());
});

self.addEventListener('message', function (event) {
  if (event.data && event.data.type === 'SKIP_WAITING') {
    self.skipWaiting();
  }
});

self.addEventListener('fetch', function (event) {
  var req = event.request;
  if (req.method !== 'GET') return;

  var url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (req.headers.has('Authorization')) return;
  if (url.pathname.indexOf('/api/') === 0) return;
  if (url.pathname.indexOf('/auth/') === 0) return;

  event.respondWith((async function () {
    var cache = await caches.open(CACHE_NAME);
    try {
      var fresh = await fetch(req, { cache: 'no-store' });
      if (fresh && fresh.ok && fresh.type === 'basic') {
        cache.put(req, fresh.clone()).catch(function () {});
      }
      return fresh;
    } catch (err) {
      var cached = await cache.match(req);
      if (!cached) cached = await cache.match(url.pathname);
      if (cached) return cached;
      if (req.mode === 'navigate') {
        var fallback = await cache.match('/index.html');
        if (!fallback) fallback = await cache.match('/');
        if (fallback) return fallback;
      }
      return new Response('Offline', {
        status: 503,
        headers: { 'Content-Type': 'text/plain' }
      });
    }
  })());
});
