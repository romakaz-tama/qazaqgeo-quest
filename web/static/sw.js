/* Service worker — то, что делает QazaqGeo «устанавливаемым приложением» (PWA).
 *
 * Работает только по https или на localhost (так требуют браузеры).
 * - Оболочка (страница, стили, скрипт, значки) хранится в кэше: приложение открывается
 *   мгновенно и показывает понятное сообщение, если нет связи с сервером.
 * - Запросы /api/... всегда идут на сервер: ответы проверяет только Python.
 * - Фотографии кэшируются после первого просмотра.
 * Новая версия программы → новое имя кэша → старый кэш удаляется.
 */
const VERSION = "qazaqgeo-1.7";
const SHELL = ["/", "/index.html", "/style.css", "/i18n.js", "/app.js", "/manifest.webmanifest",
  "/icons/icon-192.png", "/icons/icon-512.png", "/icons/apple-touch-icon.png"];
const PHOTOS = "qazaqgeo-photos";

self.addEventListener("install", event => {
  event.waitUntil(caches.open(VERSION).then(cache => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", event => {
  event.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => k !== VERSION && k !== PHOTOS).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

const offlineJson = () => new Response(JSON.stringify({ error: "Нет связи с сервером. Проверьте интернет и попробуйте ещё раз." }),
  { status: 503, headers: { "Content-Type": "application/json; charset=utf-8" } });

self.addEventListener("fetch", event => {
  const req = event.request;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;                      // шрифты и прочее — как обычно
  if (url.pathname.startsWith("/api/") || url.pathname === "/healthz") {
    if (req.method === "GET") event.respondWith(fetch(req).catch(offlineJson));
    return;                                                        // POST не трогаем
  }
  if (req.method !== "GET") return;
  if (url.pathname.startsWith("/images/")) {                       // фото: сначала кэш
    event.respondWith(caches.open(PHOTOS).then(async cache => {
      const hit = await cache.match(req);
      if (hit) return hit;
      const res = await fetch(req);
      if (res.ok) cache.put(req, res.clone());
      return res;
    }));
    return;
  }
  // Оболочка: сначала сеть (чтобы сразу видеть обновления), без сети — из кэша
  event.respondWith(fetch(req).then(res => {
    if (res.ok) caches.open(VERSION).then(cache => cache.put(req, res.clone()));
    return res;
  }).catch(async () => (await caches.match(req)) || (await caches.match("/index.html"))));
});
