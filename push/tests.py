"""Inscrição (subscribe/unsubscribe), SSRF, troca de conta, logout e a
notificação desligada sem as chaves VAPID."""

from __future__ import annotations

import json

from django.test import override_settings
from django.urls import reverse

from .envio import endpoint_permitido
from .models import PushSubscription
from .testing import (
    ENDPOINT_FCM,
    INSCRICAO,
    PRIVADA,
    PUBLICA,
    PushTestCase,
    com_vapid,
    criar_usuario,
    inscrever,
    sem_vapid,
)


def _post(client, nome, dados):
    return client.post(reverse(nome), json.dumps(dados), content_type="application/json")


@com_vapid
class SubscribeTests(PushTestCase):
    def setUp(self):
        super().setUp()
        self.usuario = criar_usuario()
        self.client.force_login(self.usuario)

    def test_grava_a_inscricao(self):
        r = _post(self.client, "push:subscribe", INSCRICAO)
        self.assertEqual(r.status_code, 201)
        sub = PushSubscription.objects.get()
        self.assertEqual(sub.usuario, self.usuario)
        self.assertEqual(sub.endpoint, ENDPOINT_FCM)
        self.assertEqual(sub.auth, INSCRICAO["keys"]["auth"])

    def test_reenviar_atualiza_sem_duplicar(self):
        _post(self.client, "push:subscribe", INSCRICAO)
        outra = {**INSCRICAO, "keys": {**INSCRICAO["keys"], "auth": "novo"}}
        r = _post(self.client, "push:subscribe", outra)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(PushSubscription.objects.get().auth, "novo")

    def test_exige_login(self):
        self.client.logout()
        r = _post(self.client, "push:subscribe", INSCRICAO)
        self.assertEqual(r.status_code, 302)
        self.assertFalse(PushSubscription.objects.exists())

    def test_exige_csrf(self):
        from django.test import Client

        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.usuario)
        r = _post(cliente, "push:subscribe", INSCRICAO)
        self.assertEqual(r.status_code, 403)

    def test_corpo_invalido(self):
        for corpo in ({}, {"endpoint": ENDPOINT_FCM}, {"endpoint": ENDPOINT_FCM, "keys": "x"}, []):
            r = _post(self.client, "push:subscribe", corpo)
            self.assertEqual(r.status_code, 400, corpo)
        r = self.client.post(
            reverse("push:subscribe"), "{nao é json", content_type="application/json"
        )
        self.assertEqual(r.status_code, 400)

    def test_visitante_nao_inscreve(self):
        visitante = criar_usuario("visita", is_visitante=True)
        self.client.force_login(visitante)
        r = _post(self.client, "push:subscribe", INSCRICAO)
        self.assertEqual(r.status_code, 403)

    def test_teto_de_aparelhos(self):
        with override_settings(PUSH_MAX_DISPOSITIVOS=2):
            for i in range(3):
                _post(
                    self.client, "push:subscribe", {**INSCRICAO, "endpoint": f"{ENDPOINT_FCM}{i}"}
                )
        restantes = set(PushSubscription.objects.values_list("endpoint", flat=True))
        self.assertEqual(restantes, {f"{ENDPOINT_FCM}1", f"{ENDPOINT_FCM}2"})


@com_vapid
class SsrfTests(PushTestCase):
    """O servidor faz POST no endpoint que o navegador mandou: só https e só
    push services conhecidos."""

    PERMITIDOS = (
        "https://fcm.googleapis.com/fcm/send/x",
        "https://updates.push.services.mozilla.com/wpush/v2/x",
        "https://web.push.apple.com/QGx",
        "https://wns2-par02p.notify.windows.com/w/?token=x",
        "https://android.googleapis.com/gcm/send/x",
    )
    RECUSADOS = (
        "http://fcm.googleapis.com/fcm/send/x",  # sem TLS
        "https://localhost/x",
        "https://127.0.0.1/x",
        "https://169.254.169.254/latest/meta-data/",
        "http://localhost:6379/",
        "https://fcm.googleapis.com.evil.com/x",  # sufixo enganoso
        "https://evilfcm.googleapis.com.br/x",
        "https://notfcm.googleapis.com@evil.com/x",  # userinfo
        "https://user:senha@fcm.googleapis.com/x",
        "https://fcm.googleapis.com:8443/x",  # porta estranha
        "https://fcm.googleapis.com:abc/x",  # porta inválida
        "file:///etc/passwd",
        "javascript:alert(1)",
        "",
        None,
        123,
    )

    def test_regra(self):
        for url in self.PERMITIDOS:
            self.assertTrue(endpoint_permitido(url), url)
        for url in self.RECUSADOS:
            self.assertFalse(endpoint_permitido(url), url)

    def test_view_recusa_host_desconhecido(self):
        self.client.force_login(criar_usuario())
        for url in (
            "https://169.254.169.254/x",
            "http://localhost:6379/",
            "https://exemplo.com/push",
        ):
            r = _post(self.client, "push:subscribe", {**INSCRICAO, "endpoint": url})
            self.assertEqual(r.status_code, 400, url)
        self.assertFalse(PushSubscription.objects.exists())


@com_vapid
class TrocaDeContaTests(PushTestCase):
    def test_mesmo_endpoint_com_outra_conta_muda_de_dono(self):
        ana, bia = criar_usuario("ana"), criar_usuario("bia")
        inscrever(ana)
        self.client.force_login(bia)
        r = _post(self.client, "push:subscribe", INSCRICAO)
        self.assertEqual(r.status_code, 200)
        sub = PushSubscription.objects.get()
        self.assertEqual(sub.usuario, bia)
        self.assertFalse(ana.push_subscriptions.exists())

    def test_logout_tira_a_inscricao_deste_navegador(self):
        ana = criar_usuario("ana")
        self.client.force_login(ana)
        _post(self.client, "push:subscribe", INSCRICAO)
        inscrever(ana, endpoint="https://fcm.googleapis.com/fcm/send/outro-aparelho")

        self.client.post(reverse("logout"))

        restantes = list(PushSubscription.objects.values_list("endpoint", flat=True))
        self.assertEqual(restantes, ["https://fcm.googleapis.com/fcm/send/outro-aparelho"])

    def test_logout_sem_inscricao_nao_quebra(self):
        self.client.force_login(criar_usuario())
        r = self.client.post(reverse("logout"))
        self.assertEqual(r.status_code, 302)


@com_vapid
class UnsubscribeTests(PushTestCase):
    def test_apaga_so_a_propria(self):
        ana, bia = criar_usuario("ana"), criar_usuario("bia")
        inscrever(bia)
        self.client.force_login(ana)
        r = _post(self.client, "push:unsubscribe", {"endpoint": ENDPOINT_FCM})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["removidas"], 0)
        self.assertTrue(PushSubscription.objects.exists())

        self.client.force_login(bia)
        r = _post(self.client, "push:unsubscribe", {"endpoint": ENDPOINT_FCM})
        self.assertEqual(r.json()["removidas"], 1)
        self.assertFalse(PushSubscription.objects.exists())

    def test_sem_endpoint(self):
        self.client.force_login(criar_usuario())
        self.assertEqual(_post(self.client, "push:unsubscribe", {}).status_code, 400)


@sem_vapid
class DesligadoSemVapidTests(PushTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(criar_usuario())

    def test_rotas_de_notificacao_respondem_404(self):
        self.assertEqual(_post(self.client, "push:subscribe", INSCRICAO).status_code, 404)
        self.assertEqual(
            _post(self.client, "push:unsubscribe", {"endpoint": ENDPOINT_FCM}).status_code, 404
        )
        r = _post(self.client, "push:resposta", {"token": "x", "texto": "almoço 32"})
        self.assertEqual(r.status_code, 404)
        self.assertFalse(PushSubscription.objects.exists())

    def test_sem_botao_nem_config(self):
        painel = self.client.get(reverse("carteira:painel")).content.decode()
        self.assertNotIn("lembretes-config", painel)
        dialogo = self.client.get(reverse("push:preferencias")).content.decode()
        self.assertNotIn("data-lembretes-ativar", dialogo)
        self.assertIn("Indisponível nesta instalação", dialogo)

    def test_service_worker_continua_valido(self):
        corpo = self.client.get("/sw.js").content.decode()
        self.assertNotIn("{%", corpo)
        self.assertIn('addEventListener("push"', corpo)


@com_vapid
class TelasTests(PushTestCase):
    def setUp(self):
        super().setUp()
        self.usuario = criar_usuario()
        self.client.force_login(self.usuario)

    def test_config_no_layout_com_a_chave_publica(self):
        painel = self.client.get(reverse("carteira:painel")).content.decode()
        self.assertIn('id="lembretes-config"', painel)
        self.assertIn(f'data-vapid-public-key="{PUBLICA}"', painel)
        self.assertIn("js/lembretes.js", painel)
        self.assertIn("css/lembretes.css", painel)

    def test_chave_privada_nunca_vai_para_a_pagina(self):
        for url in (
            reverse("carteira:painel"),
            reverse("push:preferencias"),
            reverse("push:responder"),
        ):
            self.assertNotIn(PRIVADA, self.client.get(url).content.decode(), url)

    def test_dialogo_tem_o_botao_e_nao_pede_permissao_sozinho(self):
        dialogo = self.client.get(reverse("push:preferencias")).content.decode()
        self.assertIn("data-lembretes-ativar", dialogo)
        self.assertIn("Ativar lembretes", dialogo)
        self.assertIn("iOS 16.4", dialogo)
        self.assertNotIn("requestPermission", dialogo)
        self.assertNotIn("style=", dialogo)

    def test_tela_de_resposta_rapida(self):
        r = self.client.get(reverse("push:responder"))
        self.assertEqual(r.status_code, 200)
        corpo = r.content.decode()
        self.assertIn("data-responder-foco", corpo)
        self.assertIn(reverse("bot:console"), corpo)

    def test_tela_de_resposta_exige_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("push:responder")).status_code, 302)

    def test_menu_lembretes_some_para_visitante(self):
        self.assertIn(
            ">Lembretes</a>", self.client.get(reverse("carteira:painel")).content.decode()
        )
        self.client.force_login(criar_usuario("visita", is_visitante=True))
        self.assertNotIn(
            ">Lembretes</a>", self.client.get(reverse("carteira:painel")).content.decode()
        )


class GerarChavesTests(PushTestCase):
    def test_imprime_par_utilizavel(self):
        from io import StringIO

        from django.core.management import call_command
        from py_vapid import Vapid02

        saida = StringIO()
        call_command("gerar_chaves_vapid", stdout=saida)
        linhas = dict(linha.split("=", 1) for linha in saida.getvalue().split())
        self.assertEqual(set(linhas), {"VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY"})
        vapid = Vapid02.from_string(linhas["VAPID_PRIVATE_KEY"])
        self.assertIsNotNone(vapid.private_key)
        self.assertEqual(len(linhas["VAPID_PUBLIC_KEY"]), 87)  # 65 bytes em base64url


class ServiceWorkerPushTests(PushTestCase):
    """Os handlers de push no /sw.js (o comportamento real fica no e2e)."""

    def setUp(self):
        super().setUp()
        self.corpo = self.client.get("/sw.js").content.decode()

    def test_handlers_e_rotas_resolvidas(self):
        self.assertNotIn("{%", self.corpo)
        self.assertIn('addEventListener("push"', self.corpo)
        self.assertIn('addEventListener("notificationclick"', self.corpo)
        self.assertIn(f'const RESPOSTA_URL = "{reverse("push:resposta")}"', self.corpo)
        self.assertIn(f'const RESPONDER_URL = "{reverse("push:responder")}"', self.corpo)

    def test_resposta_inline_e_fallback(self):
        self.assertIn("event.reply", self.corpo)
        self.assertIn('credentials: "same-origin"', self.corpo)
        self.assertIn("event.waitUntil", self.corpo)
        self.assertIn("clients.matchAll", self.corpo)
        # falha da resposta inline nunca é silenciosa
        self.assertIn("Esse lembrete expirou", self.corpo)
        self.assertIn("Sem conexão agora", self.corpo)
