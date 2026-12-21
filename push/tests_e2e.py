"""Ponta a ponta do botão "Ativar lembretes": permissão concedida, inscrição
gravada no servidor, estado visível e o desligar.

O push service de verdade (FCM) não é alcançável do runner de CI, e o
`pushManager.subscribe` do Chromium headless falha sem ele. Por isso o
`PushManager` é trocado por um dublê no `add_init_script`: o que se prova aqui
é o nosso lado (pedido de permissão no clique, JS, CSRF, view, banco), não o
do Google. A entrega real fica para a conferência no celular (corpo da PR).

    pytest -m e2e push/tests_e2e.py
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from django.conf import settings as django_settings
from django.test import Client

from accounts.models import Espaco, Usuario
from carteira.seeds import semear_categorias

from .models import PreferenciaLembrete, PushSubscription
from .testing import INSCRICAO, PRIVADA, PUBLICA

if TYPE_CHECKING:
    from playwright.sync_api import Page

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

ENDPOINT_E2E = "https://fcm.googleapis.com/fcm/send/e2e-teste"

# A inscrição do dublê entra como JSON, antes do script.
DUBLE_PUSH_MANAGER = (
    "const INSCRICAO_E2E = "
    + json.dumps({"endpoint": ENDPOINT_E2E, "keys": INSCRICAO["keys"]})
    + """;
(() => {
  if (!("PushManager" in globalThis)) return;
  let atual = null;
  const inscricao = {
    endpoint: INSCRICAO_E2E.endpoint,
    options: {},
    toJSON: () => INSCRICAO_E2E,
    unsubscribe: async () => { atual = null; return true; },
  };
  PushManager.prototype.subscribe = async function () { atual = inscricao; return inscricao; };
  PushManager.prototype.getSubscription = async function () { return atual; };
})();
"""
)


def expect(alvo):
    """`playwright.sync_api.expect`, importado só quando o teste roda."""
    from playwright.sync_api import expect as _expect

    return _expect(alvo)


@pytest.fixture
def vapid(settings):
    settings.VAPID_PUBLIC_KEY = PUBLICA
    settings.VAPID_PRIVATE_KEY = PRIVADA


@pytest.fixture
def page(playwright):
    """Página num Chromium próprio, no headless NOVO (channel "chromium").

    O `page` padrão do pytest-playwright usa o chromium-headless-shell, em que
    `Notification.permission` fica "denied" mesmo depois do
    `grant_permissions` (o `permissions.query` diz "granted", mas a API de
    notificação não existe de fato nele). O `playwright install chromium` do
    CI já traz os dois binários.
    """
    navegador = playwright.chromium.launch(channel="chromium")
    contexto = navegador.new_context()
    yield contexto.new_page()
    contexto.close()
    navegador.close()


@pytest.fixture
def logado(page: Page, live_server):
    espaco = Espaco.objects.create(nome="Casa")
    semear_categorias(espaco)
    usuario = Usuario.objects.create_user(username="ana", espaco=espaco)
    cliente = Client()
    cliente.force_login(usuario)
    sessao = cliente.cookies[django_settings.SESSION_COOKIE_NAME].value
    page.context.add_cookies(
        [{"name": django_settings.SESSION_COOKIE_NAME, "value": sessao, "url": live_server.url}]
    )
    return usuario


def test_ativar_e_desativar_lembretes(live_server, page: Page, vapid, logado):
    erros: list[str] = []
    page.on("pageerror", lambda e: erros.append(str(e)))
    page.context.grant_permissions(["notifications"], origin=live_server.url)
    page.add_init_script(DUBLE_PUSH_MANAGER)

    page.goto(f"{live_server.url}/")
    page.evaluate("() => navigator.serviceWorker.ready")
    page.get_by_role("link", name="Lembretes").click()

    ativar = page.get_by_role("button", name="Ativar lembretes")
    expect(ativar).to_be_visible()
    ativar.click()

    expect(page.get_by_text("Notificações ativas neste aparelho.")).to_be_visible()
    sub = PushSubscription.objects.get()
    assert (sub.usuario, sub.endpoint) == (logado, ENDPOINT_E2E)
    # Com a notificação ativa, a opção "Notificação do app" deixa de estar
    # desabilitada no diálogo recarregado.
    expect(page.locator("#canal-push")).to_be_enabled()

    page.get_by_role("button", name="Desativar neste aparelho").click()
    expect(page.get_by_role("button", name="Ativar lembretes")).to_be_visible()
    assert not PushSubscription.objects.exists()
    assert erros == []


def test_permissao_negada_mostra_como_liberar(live_server, page: Page, vapid, logado):
    page.add_init_script(DUBLE_PUSH_MANAGER)
    page.add_init_script(
        "Object.defineProperty(Notification, 'permission', { get: () => 'denied' });"
    )
    page.goto(f"{live_server.url}/")
    page.evaluate("() => navigator.serviceWorker.ready")
    page.get_by_role("link", name="Lembretes").click()
    expect(page.get_by_text("As notificações estão bloqueadas")).to_be_visible()
    expect(page.get_by_role("button", name="Ativar lembretes")).to_be_hidden()


def test_mostrar_valores_na_notificacao(live_server, page: Page, vapid, logado):
    page.goto(f"{live_server.url}/")
    page.get_by_role("link", name="Lembretes").click()

    caixa = page.get_by_label("Mostrar valores na notificação")
    expect(caixa).not_to_be_checked()
    caixa.check()
    page.get_by_role("button", name="Salvar").click()

    expect(page.get_by_text("Preferência salva.")).to_be_visible()
    expect(page.get_by_label("Mostrar valores na notificação")).to_be_checked()
    assert PreferenciaLembrete.de(logado).mostrar_valores is True
