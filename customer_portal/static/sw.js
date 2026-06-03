// E-TukTukGo Customer PWA Service Worker
const CACHE = 'etg-customer-v1';
const STATIC = [
  '/',
  '/static/css/style.css',
  '/static/js/i18n.js',
  '/static/manifest.json',
  '/static/icons/icon-192.png',
  'https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.0/css/all.min.css',
];

// Install — cache static assets
self.addEventListener('install', e => {
  e.waitUntil(
    caches.open(CACHE)
      .then(c => c.addAll(STATIC.filter(u => !u.startsWith('http') || u.includes('cloudflare'))))
      .catch(() => {})  // don't fail install if some assets miss
  );
  self.skipWaiting();
});

// Activate — clean old caches
self.addEventListener('activate', e => {
  e.waitUntil(
    caches.keys().then(keys =>
      Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k)))
    )
  );
  self.clients.claim();
});

// Fetch — network first, fallback to cache
self.addEventListener('fetch', e => {
  // Skip non-GET, Razorpay, and API calls
  if (e.request.method !== 'GET') return;
  const url = e.request.url;
  if (url.includes('razorpay') || url.includes('/api/') || url.includes('/payment/')) return;

  e.respondWith(
    fetch(e.request)
      .then(resp => {
        if (resp && resp.status === 200) {
          const clone = resp.clone();
          caches.open(CACHE).then(c => c.put(e.request, clone)).catch(() => {});
        }
        return resp;
      })
      .catch(() => caches.match(e.request))
  );
});
