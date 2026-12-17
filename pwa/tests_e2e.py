"""Ponta a ponta do PWA: o service worker registra, o manifest carrega e o
convite de instalar respeita a terceira página.

Só o navegador prova isso: o teste de unidade vê o sw.js como texto, mas não
sabe se o `install` consegue pré-cachear tudo (uma URL quebrada no PRECACHE
derruba a instalação inteira) nem se o manifest é aceito.

Fica sob o marcador `e2e` (fora da suíte padrão pelo pytest.ini) e usa a
fixture `page` do pytest-playwright, que só o job `e2e` instala: por isso o
Playwright não é importado no topo do módulo. Na mão:

    pytest -m e2e pwa/tests_e2e.py
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from django.conf import settings
from django.test import Client

from accounts.models import Espaco, Usuario
from carteira.seeds import semear_categorias

if TYPE_CHECKING:
    from playwright.sync_api import Page

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def expect(alvo):
    """`playwright.sync_api.expect`, importado só quando o teste roda."""
    from playwright.sync_api import expect as _expect

    return _expect(alvo)


@pytest.fixture
def erros_js(page: Page):
    erros: list[str] = []
    page.on("pageerror", lambda e: erros.append(str(e)))
    page.on("console", lambda m: erros.append(m.text) if m.type == "error" else None)
    return erros


@pytest.fixture
def logado(page: Page, live_server):
    """Sessão de um usuário, posta direto no cookie (sem senha no teste)."""
    espaco = Espaco.objects.create(nome="Casa")
    semear_categorias(espaco)
    usuario = Usuario.objects.create_user(username="ana", espaco=espaco)
    cliente = Client()
    cliente.force_login(usuario)
    sessao = cliente.cookies[settings.SESSION_COOKIE_NAME].value
    page.context.add_cookies(
        [{"name": settings.SESSION_COOKIE_NAME, "value": sessao, "url": live_server.url}]
    )
    return usuario


def test_service_worker_registra_e_assume_a_raiz(live_server, page: Page, erros_js):
    page.goto(f"{live_server.url}/login/")
    # `ready` só resolve com o SW ativo, depois do install que pré-cacheia o
    # shell: se uma URL do PRECACHE desse 404, ele nunca resolveria.
    registro = page.evaluate(
        """async () => {
            const r = await navigator.serviceWorker.ready;
            return { scope: r.scope, script: r.active.scriptURL };
        }"""
    )
    assert registro == {"scope": f"{live_server.url}/", "script": f"{live_server.url}/sw.js"}

    caches = page.evaluate(
        """async () => {
            const nomes = await caches.keys();
            const cache = await caches.open(nomes.find((n) => n.startsWith("dracma-shell-")));
            return (await cache.keys()).map((r) => new URL(r.url).pathname);
        }"""
    )
    assert "/offline/" in caches
    assert all(url == "/offline/" or url.startswith("/static/") for url in caches)
    assert erros_js == []


def test_manifest_carrega_e_e_json_valido(live_server, page: Page, erros_js):
    page.goto(f"{live_server.url}/login/")
    manifest = page.evaluate(
        """async () => {
            const href = document.querySelector('link[rel="manifest"]').href;
            const resp = await fetch(href);
            return { tipo: resp.headers.get("content-type"), corpo: await resp.json() };
        }"""
    )
    assert manifest["tipo"] == "application/manifest+json"
    assert manifest["corpo"]["name"] == "Dracma"
    for icone in manifest["corpo"]["icons"]:
        resposta = page.request.get(f"{live_server.url}{icone['src']}")
        assert resposta.ok, icone["src"]
        assert resposta.headers["content-type"] == "image/png"
    assert erros_js == []


def test_offline_cai_na_pagina_offline(live_server, page: Page, logado, erros_js):
    page.goto(f"{live_server.url}/")
    page.evaluate("navigator.serviceWorker.ready")
    # Recarrega para a página passar a ser controlada pelo SW.
    page.reload()
    page.context.set_offline(True)
    try:
        page.goto(f"{live_server.url}/transacoes/")
        expect(page.get_by_role("heading", name="Sem conexão")).to_be_visible()
        # Nada do painel no cache: o saldo e o menu não aparecem.
        expect(page.get_by_role("navigation", name="Principal")).to_have_count(0)
    finally:
        page.context.set_offline(False)
    # O navegador registra a falha de rede da navegação no console.
    assert [e for e in erros_js if "ERR_INTERNET_DISCONNECTED" not in e] == []


def _dispara_prompt(page: Page) -> None:
    """O Chromium headless não dispara `beforeinstallprompt`: o teste faz isso."""
    page.evaluate(
        """() => {
            const e = new Event("beforeinstallprompt", { cancelable: true });
            e.prompt = () => { window.__promptChamado = true; };
            e.userChoice = Promise.resolve({ outcome: "dismissed" });
            window.dispatchEvent(e);
        }"""
    )


def test_convite_so_na_terceira_pagina_e_fechar_cala(live_server, page: Page, logado, erros_js):
    banner = page.locator("#pwa-banner")
    for _ in range(2):
        page.goto(f"{live_server.url}/")
        _dispara_prompt(page)
        expect(banner).to_be_hidden()

    page.goto(f"{live_server.url}/")
    _dispara_prompt(page)
    expect(banner).to_be_visible()
    expect(page.locator('[data-pwa-variante="prompt"]')).to_be_visible()

    page.get_by_role("button", name="Instalar").click()
    assert page.evaluate("window.__promptChamado") is True
    expect(banner).to_be_hidden()

    # Recusado no prompt do navegador: conta como dispensa.
    page.goto(f"{live_server.url}/")
    _dispara_prompt(page)
    expect(banner).to_be_hidden()
    assert page.evaluate("localStorage.getItem('pwa_banner_dispensado_em')")
    assert erros_js == []


# iPadOS 13+ no Safari: UA de Mac, mas com tela de toque.
UA_IPADOS = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.0 Safari/605.1.15"
)


def test_ipados_disfarcado_de_mac_ve_o_caminho_manual(live_server, page: Page, logado, erros_js):
    # O Chromium não tem `navigator.standalone` nem toque: o init script põe
    # os três como o Safari do iPad os mostra.
    page.add_init_script(
        f"""
        Object.defineProperty(navigator, "userAgent", {{ get: () => "{UA_IPADOS}" }});
        Object.defineProperty(navigator, "maxTouchPoints", {{ get: () => 5 }});
        Object.defineProperty(navigator, "standalone", {{ get: () => false }});
        """
    )
    banner = page.locator("#pwa-banner")
    for _ in range(3):
        page.goto(f"{live_server.url}/")
    expect(banner).to_be_visible()
    expect(page.locator('[data-pwa-variante="ios"]')).to_be_visible()
    expect(page.locator('[data-pwa-variante="prompt"]')).to_be_hidden()

    page.get_by_role("button", name="Agora não").click()
    expect(banner).to_be_hidden()
    page.goto(f"{live_server.url}/")
    expect(banner).to_be_hidden()
    assert erros_js == []
