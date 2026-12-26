const CACHE_NAME = "quaddrop-oau-v20";
const SHELL_ASSETS = ["/", "/leaderboard", "/leaderboard.html", "/app", "/app.html", "/safety.html", "/landing.css", "/motion.js", "/install.js", "/fonts/archivo.woff2", "/img/mark.svg", "/img/weave.svg", "/img/meet.svg", "/img/campus.svg", "/img/weave-texture.webp", "/icons/icon-192.png", "/icons/icon-512.png", "/styles.css", "/app.js", "/qr.js", "/icon.svg", "/manifest.webmanifest"];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL_ASSETS)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (url.pathname.startsWith("/api/") || event.request.method !== "GET") {
    return;
  }
  event.respondWith(
    fetch(event.request)
      .then((res) => {
        const clone = res.clone();
        caches.open(CACHE_NAME).then((cache) => cache.put(event.request, clone));
        return res;
      })
      .catch(() => caches.match(event.request))
  );
});
