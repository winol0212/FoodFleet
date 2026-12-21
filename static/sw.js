// FoodFleet service worker.
// Strategy: static assets are stale-while-revalidate; page navigations are
// network-first (never serve stale HTML) with an offline fallback page.
var CACHE = 'foodfleet-v1';
var STATIC_ASSETS = [
  '/static/style.css',
  '/static/app.js',
  '/static/icon.svg',
  '/manifest.webmanifest',
  '/offline'
];

self.addEventListener('install', function (event) {
  event.waitUntil(
    caches.open(CACHE)
      .then(function (cache) { return cache.addAll(STATIC_ASSETS); })
      .then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener('activate', function (event) {
  event.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys
        .filter(function (key) { return key !== CACHE; })
        .map(function (key) { return caches.delete(key); }));
    }).then(function () { return self.clients.claim(); })
  );
});

self.addEventListener('fetch', function (event) {
  var request = event.request;
  if (request.method !== 'GET') return;
  var url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  if (request.mode === 'navigate') {
    // Network-first for pages; offline page only when the network fails.
    event.respondWith(
      fetch(request).catch(function () {
        return caches.match('/offline');
      })
    );
    return;
  }

  if (url.pathname.indexOf('/static/') === 0 ||
      url.pathname === '/manifest.webmanifest') {
    event.respondWith(
      caches.match(request).then(function (cached) {
        var network = fetch(request).then(function (response) {
          if (response && response.ok) {
            var copy = response.clone();
            caches.open(CACHE).then(function (cache) {
              cache.put(request, copy);
            });
          }
          return response;
        }).catch(function () { return cached; });
        return cached || network;
      })
    );
  }
});
