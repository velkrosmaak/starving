/* Starving service worker: offline app shell + resilient list loading. */
const VERSION = 'starving-20270101a';
const STATIC_CACHE = `static-${VERSION}`;
const PAGE_CACHE = `pages-${VERSION}`;
const APP_SHELL = [
  '/',
  '/static/app.css?v=20270101a',
  '/static/offline.js?v=20270101a',
  '/static/live.js?v=20270101a',
  '/static/autocomplete.js?v=20270101a',
  '/static/manifest.webmanifest',
  '/static/icon.svg',
];

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(STATIC_CACHE);
    await cache.addAll(APP_SHELL.map((url) => new Request(url, { cache: 'reload' })));
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys
      .filter((k) => ![STATIC_CACHE, PAGE_CACHE].includes(k))
      .map((k) => caches.delete(k)));
    await self.clients.claim();
  })());
});

async function networkFirst(request, cacheName, fallbackUrl) {
  const cache = await caches.open(cacheName);
  try {
    const response = await fetch(request);
    if (response && response.ok) {
      cache.put(request, response.clone());
    }
    return response;
  } catch (_) {
    const cached = await cache.match(request, { ignoreSearch: false });
    if (cached) return cached;
    if (fallbackUrl) {
      const fallback = await cache.match(fallbackUrl, { ignoreSearch: true });
      if (fallback) return fallback;
    }
    throw _;
  }
}

async function staleWhileRevalidate(request, cacheName) {
  const cache = await caches.open(cacheName);
  const cached = await cache.match(request, { ignoreSearch: false });
  const fetchPromise = fetch(request).then((response) => {
    if (response && response.ok) cache.put(request, response.clone());
    return response;
  }).catch(() => null);
  return cached || (await fetchPromise) || new Response('', { status: 504, statusText: 'Offline' });
}

self.addEventListener('push', (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (_) {
    data = { title: 'Starving', body: event.data ? event.data.text() : 'Shopping list updated' };
  }
  const title = data.title || 'Starving';
  const options = {
    body: data.body || 'Shopping list updated',
    icon: '/static/icon.svg',
    badge: '/static/icon.svg',
    tag: data.tag || 'starving-update',
    data: { url: data.url || '/' },
    renotify: false,
  };
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const targetUrl = (event.notification.data && event.notification.data.url) || '/';
  event.waitUntil((async () => {
    const allClients = await clients.matchAll({ type: 'window', includeUncontrolled: true });
    for (const client of allClients) {
      if ('focus' in client) {
        await client.focus();
        if ('navigate' in client) {
          try { await client.navigate(targetUrl); } catch (_) {}
        }
        return;
      }
    }
    if (clients.openWindow) await clients.openWindow(targetUrl);
  })());
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // API list state: network first, fall back to cached state for offline UI refresh.
  if (url.pathname === '/api/list/state') {
    event.respondWith(networkFirst(request, PAGE_CACHE, '/api/list/state'));
    return;
  }

  // Static assets: cache-first/stale-while-revalidate.
  if (url.pathname.startsWith('/static/')) {
    event.respondWith(staleWhileRevalidate(request, STATIC_CACHE));
    return;
  }

  // App pages (list/login): network first so we see fresh data when online,
  // but fall back to cached page when offline in the supermarket.
  if (request.mode === 'navigate' || url.pathname === '/' || url.pathname === '/login') {
    event.respondWith((async () => {
      try {
        return await networkFirst(request, PAGE_CACHE, '/');
      } catch (_) {
        const cache = await caches.open(PAGE_CACHE);
        const cached = await cache.match('/', { ignoreSearch: true });
        if (cached) return cached;
        return new Response(
          '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Starving offline</title><body style="font-family:system-ui;padding:24px;max-width:40rem;margin:0 auto;line-height:1.5"><h1>You\'re offline</h1><p>Starving can\'t load right now. Reconnect and open it once, then it will be available offline for supermarket trips.</p></body>',
          { headers: { 'Content-Type': 'text/html; charset=utf-8' } }
        );
      }
    })());
    return;
  }
});
