// Keeps the app shell on the device, so Embron opens at once and can say so when the laptop is unreachable.
const CACHE = 'embron-shell-8';
const SHELL = ['/', '/app.css', '/app.js', '/lib.js', '/stl.js', '/core.js', '/voice.js', '/mic.js', '/icon-192.png',
  '/fonts/sofia-sans-latin-wght-normal.woff2', '/fonts/sofia-sans-cyrillic-wght-normal.woff2', '/fonts/sofia-sans-condensed-latin-wght-normal.woff2'];
self.addEventListener('install', e => { self.skipWaiting(); e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL))); });
self.addEventListener('activate', e => e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => clients.claim())));
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin || !SHELL.includes(u.pathname)) return;
  e.respondWith(fetch(e.request).then(r => {
    if (r.ok) { const copy = r.clone(); caches.open(CACHE).then(c => c.put(u.pathname, copy)); }
    return r;
  }).catch(() => caches.match(u.pathname)));
});
