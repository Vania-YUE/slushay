// Vite supplies the release-specific cache name and exact public file list.
const { cacheName, files } = __SLUSHAY_SHELL__;

self.addEventListener('install', event => {
  event.waitUntil((async () => {
    const cache = await caches.open(cacheName);
    await cache.addAll(files.map(path => new Request(path, { cache: 'reload' })));
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    const old = (await caches.keys()).filter(key => key.startsWith('slushay-shell-') && key !== cacheName);
    await Promise.all(old.map(key => caches.delete(key)));
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', event => {
  const req = event.request;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin || req.method !== 'GET' || req.headers.has('Authorization')) return;
  if (req.mode === 'navigate' && (url.pathname === '/' || url.pathname === '/index.html')) {
    event.respondWith(fetch(req, { cache: 'no-store' }).catch(async () => (await caches.open(cacheName)).match('/')));
  } else if (files.includes(url.pathname) && url.pathname !== '/' && !url.search) {
    event.respondWith(caches.open(cacheName).then(async cache => (await cache.match(req)) || fetch(req)));
  }
});
