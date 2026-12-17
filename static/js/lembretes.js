/* Notificação do app para o lembrete de gastos (Web Push padrão, VAPID).

   Arquivo próprio, e não parte do pwa.js: instalar o app e receber
   notificação são permissões diferentes do navegador, com regras próprias.

   - O pedido de permissão (Notification.requestPermission) só acontece no
     clique em "Ativar lembretes", dentro do diálogo "Lembretes", depois do
     texto que explica o que vem. Nunca sozinho, nunca na primeira tela.
   - O diálogo chega por HTMX: o estado do bloco #lembretes-push (ativo,
     inativo, iPhone sem instalar, bloqueado, sem suporte) é decidido aqui a
     cada vez que ele entra na tela.
   - Troca de conta no mesmo aparelho: o logout tira a inscrição do servidor
     (push/signals.py). Ao entrar de novo, o aparelho só se reapresenta
     sozinho se foi ESTA conta que ativou nele (localStorage); outra conta
     precisa ativar com o próprio clique.

   A chave pública VAPID e as rotas vêm do #lembretes-config (base.html), que
   só existe com a notificação configurada no servidor. */

// Tela de resposta rápida (/push/responder/): quem chega pela notificação
// veio para digitar, então a caixa já recebe o foco. Fora do bloco de baixo
// porque vale também sem a notificação configurada (iPhone, Firefox).
(() => {
  document.querySelector("[data-responder-foco]")?.focus();
})();

(() => {
  const config = document.getElementById("lembretes-config");
  if (!config) return;

  const { vapidPublicKey, usuario, urlSubscribe, urlUnsubscribe, urlPreferencias } = config.dataset;
  const CHAVE_DONO = "lembretes_push_usuario";
  const CHAVE_SINCRONIZADO = "lembretes_push_sincronizado";

  const ler = (store, chave) => {
    try {
      return store.getItem(chave);
    } catch {
      return null; // navegação privada
    }
  };
  const gravar = (store, chave, valor) => {
    try {
      if (valor === null) store.removeItem(chave);
      else store.setItem(chave, valor);
    } catch {
      /* navegação privada: só não lembra */
    }
  };

  const suporta = "serviceWorker" in navigator && "PushManager" in globalThis && "Notification" in globalThis;
  const ehIOS = /iPad|iPhone|iPod/.test(navigator.userAgent)
    || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const instalado = globalThis.matchMedia?.("(display-mode: standalone)").matches || navigator.standalone === true;

  // A applicationServerKey vai como bytes; a chave chega em base64url.
  const base64UrlParaBytes = (texto) => {
    const base64 = (texto + "=".repeat((4 - (texto.length % 4)) % 4))
      .replaceAll("-", "+")
      .replaceAll("_", "/");
    return Uint8Array.from(atob(base64), (c) => c.codePointAt(0));
  };
  const chaveServidor = base64UrlParaBytes(vapidPublicKey);

  const csrf = () => document.querySelector("[name=csrfmiddlewaretoken]")?.value || "";
  const postar = (url, corpo) => fetch(url, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRFToken": csrf() },
    body: JSON.stringify(corpo),
  });

  // Confere o tipo também: com a sessão vencida, o fetch segue o redirect
  // para o login e devolve HTML com 200.
  const registrarNoServidor = async (inscricao) => {
    const r = await postar(urlSubscribe, inscricao.toJSON());
    const ok = r.ok && (r.headers.get("Content-Type") || "").includes("application/json");
    if (ok) gravar(sessionStorage, CHAVE_SINCRONIZADO, usuario);
    return ok;
  };

  const mesmaChave = (inscricao) => {
    const usada = inscricao.options?.applicationServerKey;
    if (!usada) return true; // navegador que não expõe a chave: assume a atual
    const bytes = new Uint8Array(usada);
    return bytes.length === chaveServidor.length && bytes.every((b, i) => b === chaveServidor[i]);
  };

  const inscricaoAtual = async () => {
    const registro = await navigator.serviceWorker.getRegistration();
    return registro ? registro.pushManager.getSubscription() : null;
  };

  const ativar = async () => {
    const permissao = await Notification.requestPermission();
    if (permissao !== "granted") return permissao === "denied" ? "negado" : "inativo";
    let inscricao = null;
    try {
      const registro = await navigator.serviceWorker.ready;
      inscricao = await registro.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: chaveServidor,
      });
      if (await registrarNoServidor(inscricao)) {
        gravar(localStorage, CHAVE_DONO, usuario);
        return "ativo";
      }
    } catch {
      /* falha de rede ou do push service */
    }
    // Inscrição que o servidor não conhece não recebe nada: desfaz.
    await inscricao?.unsubscribe().catch(() => {});
    return "erro";
  };

  const desativar = async () => {
    const inscricao = await inscricaoAtual();
    if (inscricao) {
      await postar(urlUnsubscribe, { endpoint: inscricao.endpoint }).catch(() => {});
      await inscricao.unsubscribe().catch(() => {});
    }
    gravar(localStorage, CHAVE_DONO, null);
    gravar(sessionStorage, CHAVE_SINCRONIZADO, null);
  };

  const estadoDoAparelho = async () => {
    if (!suporta) return ehIOS && !instalado ? "ios-instalar" : "sem-suporte";
    if (Notification.permission === "denied") return "negado";
    const inscricao = await inscricaoAtual();
    const minha = inscricao && mesmaChave(inscricao) && ler(localStorage, CHAVE_DONO) === usuario;
    return minha && Notification.permission === "granted" ? "ativo" : "inativo";
  };

  const mostrar = (bloco, estado) => {
    bloco.querySelectorAll("[data-estado]").forEach((el) => {
      el.hidden = el.dataset.estado !== estado;
    });
  };

  // Recarrega o diálogo: com a notificação ligada ou desligada, as opções
  // de canal disponíveis mudam.
  const recarregarDialogo = () => {
    globalThis.htmx?.ajax("GET", urlPreferencias, { target: "#dialogo-corpo" });
  };

  const prepararBloco = async (bloco) => {
    mostrar(bloco, await estadoDoAparelho().catch(() => "sem-suporte"));
    bloco.querySelector("[data-lembretes-ativar]")?.addEventListener("click", async (e) => {
      e.currentTarget.disabled = true;
      const estado = await ativar().catch(() => "erro");
      if (estado === "ativo") recarregarDialogo();
      else mostrar(bloco, estado);
    });
    bloco.querySelector("[data-lembretes-desativar]")?.addEventListener("click", async (e) => {
      e.currentTarget.disabled = true;
      await desativar().catch(() => {});
      recarregarDialogo();
    });
  };

  document.body.addEventListener("htmx:afterSwap", (evento) => {
    const bloco = evento.detail.target.querySelector?.("#lembretes-push");
    if (bloco) prepararBloco(bloco).catch(() => mostrar(bloco, "erro"));
  });

  // Saindo da conta: o servidor apaga a inscrição; a marca de "já mandei
  // nesta aba" também sai, para o próximo login desta conta reinscrever.
  document.addEventListener("submit", (evento) => {
    if (evento.target.matches?.("[data-logout]")) gravar(sessionStorage, CHAVE_SINCRONIZADO, null);
  });

  // Aparelho que ESTA conta ativou: reapresenta a inscrição uma vez por aba,
  // para o caso de o servidor tê-la apagado (logout, troca de conta).
  const sincronizar = async () => {
    if (!suporta || Notification.permission !== "granted") return;
    if (ler(localStorage, CHAVE_DONO) !== usuario) return;
    if (ler(sessionStorage, CHAVE_SINCRONIZADO) === usuario) return;
    const inscricao = await inscricaoAtual();
    if (!inscricao) return;
    if (mesmaChave(inscricao)) {
      await registrarNoServidor(inscricao);
      return;
    }
    // Inscrita com um par VAPID que não vale mais: nunca mais recebe nada.
    await desativar();
  };
  sincronizar().catch(() => {});
})();
