/* Dracma como app instalável (PWA): registro do service worker, convite para
   instalar e o botão da página offline.

   O convite é um banner próprio, porque as plataformas não se parecem:
   - Chromium (Android e desktop): o navegador dispara `beforeinstallprompt`.
     Seguramos o evento (preventDefault) para ele não mostrar a barra dele na
     hora errada, e chamamos `prompt()` quando a pessoa toca "Instalar".
   - iOS/iPadOS (Safari): não existe prompt programático. O banner explica o
     caminho manual: Compartilhar, depois "Adicionar à Tela de Início".
   - Firefox Android: também não dispara `beforeinstallprompt` (é só do
     Chromium), mas instala o PWA pelo menu: Mais, depois "Adicionar
     aplicativo à tela inicial do dispositivo" (rótulo do pt-BR, string
     `browser_menu_add_app_to_homescreen` do Fenix). Firefox desktop fica de
     fora: só instala no Windows 143+, e o convite é para o celular.

   Quando aparece: nunca na primeira tela. Só a partir da TERCEIRA página
   aberta na mesma sessão da aba (contador em sessionStorage), sinal de que a
   pessoa está de fato usando o portal e não só caiu nele por um link.

   Fechar grava a data em localStorage e o convite fica calado por
   DIAS_SILENCIO dias. */

// Registro do service worker. Em /sw.js e não em /static/: ver pwa/views.py.
// Dentro de função porque o script é clássico, sem top-level await.
(() => {
  if (!("serviceWorker" in navigator)) return;
  navigator.serviceWorker.register("/sw.js").catch(() => {
    /* sem SW o portal funciona igual, só não instala nem mostra o offline */
  });
})();

// Página offline: tentar de novo, na mão ou quando a conexão voltar.
(() => {
  const botao = document.querySelector("[data-pwa-recarregar]");
  if (!botao) return;
  const recarregar = () => globalThis.location.reload();
  botao.addEventListener("click", recarregar);
  globalThis.addEventListener("online", recarregar);
})();

// Convite para instalar.
(() => {
  const banner = document.getElementById("pwa-banner");
  if (!banner) return;

  const CHAVE_DISPENSA = "pwa_banner_dispensado_em";
  const CHAVE_PAGINAS = "pwa_paginas_vistas";
  const PAGINAS_MINIMAS = 3;
  const DIAS_SILENCIO = 14;

  const ler = (store, chave) => {
    try {
      return store.getItem(chave);
    } catch {
      return null; // navegação privada
    }
  };
  const gravar = (store, chave, valor) => {
    try {
      store.setItem(chave, valor);
    } catch {
      /* navegação privada: o convite só não se lembra */
    }
  };
  const dispensar = () => gravar(localStorage, CHAVE_DISPENSA, String(Date.now()));

  // Já instalado (aberto pelo ícone): nada a oferecer.
  const standalone =
    globalThis.matchMedia?.("(display-mode: standalone)").matches ||
    navigator.standalone === true;
  if (standalone) return;

  const dispensadoEm = Number(ler(localStorage, CHAVE_DISPENSA)) || 0;
  if (Date.now() - dispensadoEm < DIAS_SILENCIO * 864e5) return;

  const paginas = (Number(ler(sessionStorage, CHAVE_PAGINAS)) || 0) + 1;
  gravar(sessionStorage, CHAVE_PAGINAS, String(paginas));
  const engajado = paginas >= PAGINAS_MINIMAS;

  const mostrar = (variante) => {
    banner.querySelectorAll("[data-pwa-variante]").forEach((el) => {
      el.hidden = el.dataset.pwaVariante !== variante;
    });
    banner.hidden = false;
  };
  const esconder = () => {
    banner.hidden = true;
  };

  banner.querySelector("[data-pwa-fechar]")?.addEventListener("click", () => {
    dispensar();
    esconder();
  });

  // Chromium.
  let eventoInstalar = null;
  globalThis.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    eventoInstalar = e;
    if (engajado) mostrar("prompt");
  });
  banner.querySelector("[data-pwa-instalar]")?.addEventListener("click", async () => {
    if (!eventoInstalar) return;
    esconder();
    eventoInstalar.prompt();
    const { outcome } = await eventoInstalar.userChoice;
    // O evento só vale uma vez; recusado, conta como dispensa.
    eventoInstalar = null;
    if (outcome !== "accepted") dispensar();
  });
  globalThis.addEventListener("appinstalled", esconder);

  if (!engajado) return;
  const ua = navigator.userAgent;

  // iOS/iPadOS. O iPadOS 13+ se apresenta como Mac ("Macintosh" no UA); o
  // toque múltiplo é o que o denuncia (Mac de verdade não tem tela de toque).
  // Pelo UA e não por `navigator.platform`, que está obsoleto.
  // `navigator.standalone` só existe no Safari do iOS: false quer dizer
  // "aberto no navegador, não pelo ícone".
  const ios = /iPad|iPhone|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
  if (ios && navigator.standalone === false) {
    mostrar("ios");
    return;
  }

  // Firefox Android. Forks do Fenix usam o mesmo UA e o mesmo menu. Navegador
  // Chromium que cite "Firefox" no UA fica de fora: nele vale o prompt.
  const firefoxAndroid = /Android/.test(ua) && /Firefox\/\d/.test(ua) && !/Chrom(e|ium)\//.test(ua);
  if (firefoxAndroid) mostrar("firefox");
})();
