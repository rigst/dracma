{% load static %}/* Service worker do Dracma: só o necessário para o app ser instalável.

   - install  → pré-cacheia o shell estático (CSS, JS, fontes, ícones) e a
                página offline.
   - /static/ → cache-first para o que está no PRECACHE; o resto vai à rede
                e NÃO é guardado.
   - navegação → network-first; sem rede, a página offline.
   - resto     → passa direto para a rede (inclusive os pedidos do htmx).

   A notificação do app (push, notificationclick) mora em
   templates/push/_sw.js, incluído no fim.

   HTML nunca é guardado. O painel tem saldo, lançamentos e contas: dado
   financeiro privado, que não pode ficar no aparelho nem vazar para quem
   usar o mesmo navegador depois. A única página no cache é a offline, que é
   buscada sem cookie e por isso sai anônima.

   Por que este arquivo é servido em /sw.js e não em /static/: ver
   pwa/views.py. */
const VERSAO = "v1";
const CACHE = "dracma-shell-" + VERSAO;
const OFFLINE_URL = "{% url 'pwa:offline' %}";

const PRECACHE = [
  OFFLINE_URL,
  "{% static 'css/app.css' %}",
  "{% static 'css/pwa.css' %}",
  "{% static 'js/app.js' %}",
  "{% static 'js/htmx.min.js' %}",
  "{% static 'js/pwa.js' %}",
  "{% static 'fonts/cormorant-garamond-500.woff2' %}",
  "{% static 'fonts/cormorant-garamond-600.woff2' %}",
  "{% static 'fonts/cormorant-garamond-700.woff2' %}",
  "{% static 'img/favicon.svg' %}",
  "{% static 'img/icon-192.png' %}",
  "{% static 'img/apple-touch-icon-180.png' %}",
];

self.addEventListener("install", (event) => {
  // credentials "omit": com o cookie da sessão a página offline viria com o
  // menu de quem estava logado na instalação.
  const pedidos = PRECACHE.map((url) => new Request(url, { credentials: "omit" }));
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.addAll(pedidos))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  // Apaga as versões anteriores (só as do Dracma: outro SW da mesma origem,
  // se houver um dia, cuida das dele).
  event.waitUntil(
    caches.keys()
      .then((nomes) => Promise.all(
        nomes
          .filter((nome) => nome.startsWith("dracma-") && nome !== CACHE)
          .map((nome) => caches.delete(nome))
      ))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  if (url.pathname.startsWith("/static/")) {
    event.respondWith(
      caches.match(req, { cacheName: CACHE }).then((hit) => hit || fetch(req))
    );
    return;
  }

  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req).catch(() => caches.match(OFFLINE_URL, { cacheName: CACHE }))
    );
  }
});

{% include "push/_sw.js" %}
