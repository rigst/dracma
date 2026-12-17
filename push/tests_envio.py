"""Envio pelo push service: payload, inscrição morta, falhas e o token por
aparelho. O `webpush` é sempre mockado."""

from __future__ import annotations

import json
from unittest import mock

import requests
from pywebpush import WebPushException

from . import envio, token
from .models import PushSubscription
from .testing import PRIVADA, PushTestCase, com_vapid, criar_usuario, inscrever, sem_vapid


def _falha(status):
    resposta = mock.Mock(status_code=status)
    return WebPushException(f"push service respondeu {status}", response=resposta)


@com_vapid
class EnviarTests(PushTestCase):
    def setUp(self):
        super().setUp()
        self.usuario = criar_usuario()
        self.sub = inscrever(self.usuario)

    def _enviar(self, dados=None, **kwargs):
        with mock.patch("push.envio.webpush", **kwargs) as webpush:
            ok = envio.enviar(self.sub, dados or envio.payload("t", "c", "tag"))
        return ok, webpush

    def test_assina_com_a_chave_e_contato(self):
        ok, webpush = self._enviar()
        self.assertTrue(ok)
        chamada = webpush.call_args.kwargs
        self.assertEqual(chamada["vapid_private_key"], PRIVADA)
        self.assertEqual(chamada["vapid_claims"], {"sub": "mailto:dono@exemplo.com"})
        self.assertEqual(chamada["subscription_info"]["endpoint"], self.sub.endpoint)
        self.assertGreater(chamada["ttl"], 0)
        self.sub.refresh_from_db()
        self.assertIsNotNone(self.sub.ultimo_envio_em)

    def test_payload_com_resposta_leva_token_do_proprio_usuario(self):
        _, webpush = self._enviar(envio.payload("Oi", "corpo", "tag-x", responder=True))
        dados = json.loads(webpush.call_args.kwargs["data"])
        self.assertEqual(dados["tag"], "tag-x")
        self.assertIs(dados["renotify"], False)
        self.assertEqual([a["action"] for a in dados["actions"]], ["responder", "abrir"])
        self.assertEqual(dados["actions"][0]["type"], "text")
        self.assertEqual(dados["actions"][0]["placeholder"], "ex.: almoço 32")
        usuario_id, _ = token.validar(dados["data"]["token"])
        self.assertEqual(usuario_id, self.usuario.pk)

    def test_payload_sem_resposta_nao_leva_token(self):
        _, webpush = self._enviar()
        self.assertNotIn("token", json.loads(webpush.call_args.kwargs["data"])["data"])

    def test_um_token_por_aparelho(self):
        inscrever(self.usuario, endpoint="https://web.push.apple.com/outro")
        with mock.patch("push.envio.webpush") as webpush:
            envio.enviar_ao_usuario(self.usuario, envio.payload("t", "c", "tag", responder=True))
        tokens = {json.loads(c.kwargs["data"])["data"]["token"] for c in webpush.call_args_list}
        self.assertEqual(len(tokens), 2)

    def test_404_e_410_apagam_a_inscricao(self):
        for status in (404, 410):
            with self.subTest(status=status):
                self.sub = inscrever(
                    self.usuario, endpoint=f"https://fcm.googleapis.com/fcm/send/{status}"
                )
                ok, _ = self._enviar(side_effect=_falha(status))
                self.assertFalse(ok)
                self.assertFalse(PushSubscription.objects.filter(pk=self.sub.pk).exists())

    def test_outra_falha_mantem_a_inscricao(self):
        with self.assertLogs("push.envio", "WARNING"):
            ok, _ = self._enviar(side_effect=_falha(500))
        self.assertFalse(ok)
        self.assertTrue(PushSubscription.objects.filter(pk=self.sub.pk).exists())

    def test_rede_fora_nao_levanta(self):
        with self.assertLogs("push.envio", "WARNING"):
            ok, _ = self._enviar(side_effect=requests.ConnectionError("sem rede"))
        self.assertFalse(ok)

    def test_endpoint_suspeito_no_banco_nao_recebe(self):
        PushSubscription.objects.filter(pk=self.sub.pk).update(endpoint="https://169.254.169.254/x")
        self.sub.refresh_from_db()
        with self.assertLogs("push.envio", "WARNING"):
            ok, webpush = self._enviar()
        self.assertFalse(ok)
        webpush.assert_not_called()

    def test_um_aparelho_com_falha_nao_impede_o_outro(self):
        inscrever(self.usuario, endpoint="https://web.push.apple.com/outro")
        with mock.patch("push.envio.webpush", side_effect=[_falha(410), None]):
            self.assertTrue(envio.enviar_ao_usuario(self.usuario, envio.payload("t", "c", "tag")))
        self.assertEqual(self.usuario.push_subscriptions.count(), 1)


@sem_vapid
class SemVapidTests(PushTestCase):
    def test_nao_envia(self):
        sub = inscrever(criar_usuario())
        with mock.patch("push.envio.webpush") as webpush:
            self.assertFalse(envio.enviar(sub, envio.payload("t", "c", "tag")))
        webpush.assert_not_called()
