// E-TukTukGo Driver PWA Service Worker
const CACHE = 'etg-driver-v1';
const STATIC = [
  '/dashboard/',
  '/static/js/i18n.js',
  '/static/manifest.json',
  '/static/icons/icon-192.png',
];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(STATIC)).catch(() => {}));
  self.skipWaiting();
});

self.addEventListener('activate', e => {
  e.waitUntil(
    caches.keys().then(keys =>
      Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', e => {
  if (e.request.method !== 'GET') return;
  const url = e.request.url;
  // Always network-first for dashboard (live data)
  if (url.includes('/dashboard/api/') || url.includes('/rides/')) return;

  e.respondWith(
    fetch(e.request)
      .then(resp => {
        if (resp && resp.status === 200) {
          caches.open(CACHE).then(c => c.put(e.request, resp.clone())).catch(() => {});
        }
        return resp;
      })
      .catch(() => caches.match(e.request))
  );
});
