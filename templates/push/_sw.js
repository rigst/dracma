{% load static %}/* ---- Notificação do app (push/envio.py monta o JSON) --------------------

   push              → mostra a notificação. Com userVisibleOnly, cada push
                       PRECISA virar notificação, senão o navegador mostra a
                       dele e pode revogar a permissão: conteúdo fora do
                       formato vira uma notificação genérica.
   notificationclick → com texto digitado na própria notificação (Chrome
                       Android e Windows entregam em event.reply), manda
                       para /push/resposta/ com o token assinado que veio no
                       push. Sem texto (clique no corpo, "Abrir", iPhone,
                       Firefox), abre a tela de resposta rápida, focando uma
                       janela do app que já esteja aberta.

   A resposta inline que falha (token vencido, sem rede) NUNCA some calada:
   vira uma notificação curta pedindo para abrir o app. */
const RESPOSTA_URL = "{% url 'push:resposta' %}";
const RESPONDER_URL = "{% url 'push:responder' %}";
const ICONE = "{% static 'img/icon-192.png' %}";
const TAG_RESPOSTA = "dracma-resposta";

self.addEventListener("push", (event) => {
  let dados = {};
  try {
    dados = event.data ? event.data.json() : {};
  } catch {
    dados = {};
  }
  const extra = dados.data && typeof dados.data === "object" ? dados.data : {};
  event.waitUntil(
    self.registration.showNotification(dados.title || "Dracma", {
      body: dados.body || "",
      icon: dados.icon || ICONE,
      badge: ICONE,
      tag: dados.tag || "dracma",
      renotify: false,
      actions: Array.isArray(dados.actions) ? dados.actions : [],
      data: { ...extra, url: dados.url || RESPONDER_URL },
    })
  );
});

// Só URL do próprio site: o payload nunca abre link externo.
const urlDoApp = (url) => {
  const destino = new URL(url || RESPONDER_URL, self.location.origin);
  return destino.origin === self.location.origin
    ? destino
    : new URL(RESPONDER_URL, self.location.origin);
};

const abrirApp = async (url) => {
  const destino = urlDoApp(url);
  const janelas = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
  const mesma = janelas.find((j) => j.url === destino.href);
  if (mesma) return mesma.focus();
  const qualquer = janelas.find((j) => "navigate" in j);
  if (qualquer) {
    try {
      const focada = await qualquer.focus();
      return await focada.navigate(destino.href);
    } catch {
      /* janela fora do controle do SW: abre outra */
    }
  }
  return self.clients.openWindow(destino.href);
};

const avisar = (corpo) => self.registration.showNotification("Dracma", {
  body: corpo,
  icon: ICONE,
  badge: ICONE,
  tag: TAG_RESPOSTA,
  renotify: false,
  data: { url: RESPONDER_URL },
});

const FALHAS = {
  401: "Esse lembrete expirou. Toque aqui pra mandar pelo app.",
  409: "Essa notificação já foi respondida. Toque aqui pra mandar outra coisa.",
  429: "Muitas mensagens seguidas. Espera um minutinho e toca aqui pra mandar.",
};

const responderInline = async (token, texto) => {
  let r;
  try {
    r = await fetch(RESPOSTA_URL, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token, texto }),
    });
  } catch {
    return avisar("Sem conexão agora. Toque aqui pra mandar pelo app quando a rede voltar.");
  }
  if (r.status === 202) {
    // A resposta da Dracma chega como outra notificação, com esta mesma tag:
    // substitui este "anotando" em vez de empilhar.
    return avisar("Recebi, já te respondo.");
  }
  return avisar(FALHAS[r.status] || "Não consegui anotar. Toque aqui pra mandar pelo app.");
};

self.addEventListener("notificationclick", (event) => {
  const notificacao = event.notification;
  notificacao.close();
  const dados = notificacao.data || {};
  const texto = (event.reply || "").trim();
  if (event.action === "responder" && texto) {
    event.waitUntil(
      dados.token
        ? responderInline(dados.token, texto)
        : avisar("Não consegui anotar. Toque aqui pra mandar pelo app.")
    );
    return;
  }
  event.waitUntil(abrirApp(dados.url));
});
