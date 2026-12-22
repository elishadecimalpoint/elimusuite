/* ElimuSuite service worker: caches the app shell only. Private pages are never stored on the device. */
const CACHE = 'elimusuite-v6';  // change this name whenever the design or scripts change: it clears every device's old copy
const SHELL = ['/static/school/offline.html', '/static/school/icons/icon-192.png'];
self.addEventListener('install', e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL))); self.skipWaiting(); });
self.addEventListener('activate', e => { e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))); self.clients.claim(); });
self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin === location.origin && url.pathname.startsWith('/static/')) {
    // Network first: always ask the server for the newest stylesheet or script (a quick 304 when nothing changed), and fall back to the saved copy only when offline.
    e.respondWith(fetch(req, { cache: 'no-cache' }).then(res => { if (res.ok) { const copy = res.clone(); caches.open(CACHE).then(c => c.put(req, copy)); } return res; }).catch(() => caches.match(req)));
    return;
  }
  if (req.mode === 'navigate') {
    e.respondWith(fetch(req).catch(() => caches.match('/static/school/offline.html')));
  }
});
