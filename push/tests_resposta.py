"""Resposta direta na notificação: token assinado, a view do service worker
e a task que passa o texto à assistente e devolve a confirmação."""

from __future__ import annotations

import json
from unittest import mock

from django.core import signing
from django.test import Client, override_settings
from django.urls import reverse

from ai.agente import SemQuota

from . import tasks, token
from .testing import PushTestCase, com_vapid, criar_usuario, inscrever


class TokenTests(PushTestCase):
    def test_valido(self):
        usuario_id, nonce = token.validar(token.emitir(42))
        self.assertEqual(usuario_id, 42)
        self.assertTrue(nonce)

    def test_nonce_diferente_a_cada_emissao(self):
        self.assertNotEqual(token.validar(token.emitir(1))[1], token.validar(token.emitir(1))[1])

    def test_expirado(self):
        valor = token.emitir(42)
        with override_settings(PUSH_RESPOSTA_VALIDADE_S=-1), self.assertRaises(token.TokenExpirado):
            token.validar(valor)

    def test_adulterado(self):
        valor = token.emitir(42)
        for ruim in (valor[:-2] + "xx", valor.replace(valor[0], "Z", 1), "", None, 42):
            with self.subTest(ruim=ruim), self.assertRaises(token.TokenInvalido):
                token.validar(ruim)

    def test_outro_salt_nao_serve(self):
        with self.assertRaises(token.TokenInvalido):
            token.validar(signing.dumps({"u": 42, "n": "abc"}))

    def test_formato_errado_mesmo_assinado(self):
        for dados in ({"u": "42", "n": "x"}, {"u": 42}, [42, "x"]):
            with self.subTest(dados=dados), self.assertRaises(token.TokenInvalido):
                token.validar(signing.dumps(dados, salt=token.SALT))

    def test_validade_de_18h(self):
        from django.conf import settings

        self.assertEqual(settings.PUSH_RESPOSTA_VALIDADE_S, 18 * 3600)

    def test_nonce_vale_uma_vez(self):
        self.assertTrue(token.consumir_nonce("n1"))
        self.assertFalse(token.consumir_nonce("n1"))


@com_vapid
class RespostaViewTests(PushTestCase):
    def setUp(self):
        super().setUp()
        self.usuario = criar_usuario()
        # O service worker não manda CSRF: o cliente o exige para provar que
        # a view não depende dele.
        self.cliente = Client(enforce_csrf_checks=True)
        self.task = mock.patch("push.views.responder_pela_notificacao").start()
        self.addCleanup(mock.patch.stopall)

    def _responder(self, texto="almoço 32", valor_token=None, **extra):
        corpo = {"token": valor_token or token.emitir(self.usuario.pk), "texto": texto, **extra}
        return self.cliente.post(
            reverse("push:resposta"), json.dumps(corpo), content_type="application/json"
        )

    def test_202_e_enfileira(self):
        r = self._responder()
        self.assertEqual(r.status_code, 202)
        self.task.delay.assert_called_once_with(self.usuario.pk, "almoço 32")

    def test_nao_usa_a_sessao(self):
        outra = criar_usuario("bia")
        self.cliente.force_login(outra)
        self._responder()
        self.task.delay.assert_called_once_with(self.usuario.pk, "almoço 32")

    def test_expirado(self):
        valor = token.emitir(self.usuario.pk)
        with override_settings(PUSH_RESPOSTA_VALIDADE_S=-1):
            r = self._responder(valor_token=valor)
        self.assertEqual(r.status_code, 401)
        self.task.delay.assert_not_called()

    def test_adulterado(self):
        r = self._responder(valor_token=token.emitir(self.usuario.pk)[:-3] + "abc")
        self.assertEqual(r.status_code, 403)
        self.task.delay.assert_not_called()

    def test_sem_token(self):
        r = self.cliente.post(
            reverse("push:resposta"), json.dumps({"texto": "oi"}), content_type="application/json"
        )
        self.assertEqual(r.status_code, 403)

    def test_reutilizado(self):
        valor = token.emitir(self.usuario.pk)
        self.assertEqual(self._responder(valor_token=valor).status_code, 202)
        self.assertEqual(self._responder(valor_token=valor).status_code, 409)
        self.assertEqual(self.task.delay.call_count, 1)

    def test_texto_grande_truncado(self):
        from django.conf import settings

        self._responder(texto="a" * (settings.AI_MAX_CHARS_MENSAGEM + 500))
        enviado = self.task.delay.call_args.args[1]
        self.assertEqual(len(enviado), settings.AI_MAX_CHARS_MENSAGEM)

    def test_corpo_gigante_recusado(self):
        r = self._responder(texto="a" * 20000)
        self.assertEqual(r.status_code, 413)
        self.task.delay.assert_not_called()

    def test_texto_vazio(self):
        for vazio in ("", "   ", None, 123):
            with self.subTest(vazio=vazio):
                self.assertEqual(self._responder(texto=vazio).status_code, 400)
        self.task.delay.assert_not_called()

    def test_vazio_nao_gasta_o_nonce(self):
        valor = token.emitir(self.usuario.pk)
        self._responder(texto="", valor_token=valor)
        self.assertEqual(self._responder(valor_token=valor).status_code, 202)

    def test_usuario_inativo(self):
        self.usuario.is_active = False
        self.usuario.save()
        self.assertEqual(self._responder().status_code, 403)

    def test_rate_limit_por_usuario(self):
        with override_settings(AI_LIMITE_MENSAGENS=2):
            codigos = [self._responder(texto=f"gasto {i}").status_code for i in range(3)]
            outra = criar_usuario("bia")
            r = self._responder(valor_token=token.emitir(outra.pk))
        self.assertEqual(codigos, [202, 202, 429])
        self.assertEqual(r.status_code, 202)

    def test_so_post(self):
        self.assertEqual(self.cliente.get(reverse("push:resposta")).status_code, 405)

    def test_json_invalido(self):
        r = self.cliente.post(reverse("push:resposta"), "{x", content_type="application/json")
        self.assertEqual(r.status_code, 403)


@com_vapid
class ResponderPelaNotificacaoTests(PushTestCase):
    def setUp(self):
        super().setUp()
        self.usuario = criar_usuario()
        inscrever(self.usuario)
        self.webpush = mock.patch("push.envio.webpush").start()
        self.addCleanup(mock.patch.stopall)

    def _payload(self):
        return json.loads(self.webpush.call_args.kwargs["data"])

    def test_chama_conversar_e_confirma(self):
        resposta = mock.Mock(texto="Anotei *almoço*, R$ 32,00 em Alimentação. " + "detalhe " * 40)
        with mock.patch("bot.console.conversar", return_value=(mock.Mock(), resposta)) as conversar:
            self.assertTrue(tasks.responder_pela_notificacao(self.usuario.pk, "almoço 32"))
        conversar.assert_called_once_with(self.usuario, "almoço 32")
        dados = self._payload()
        self.assertEqual(dados["tag"], tasks.TAG_RESPOSTA)
        self.assertTrue(dados["body"].startswith("Anotei almoço"))
        self.assertLessEqual(len(dados["body"]), 180)
        self.assertTrue(dados["data"]["token"])  # a confirmação também aceita resposta

    def test_fica_no_historico_do_console(self):
        from bot.models import Mensagem

        with mock.patch(
            "bot.console.responder", return_value=mock.Mock(texto="Anotado!", turno=[])
        ):
            tasks.responder_pela_notificacao(self.usuario.pk, "uber 18")
        textos = list(Mensagem.objects.filter(usuario=self.usuario).values_list("texto", flat=True))
        self.assertEqual(textos, ["uber 18", "Anotado!"])

    def test_sem_quota_vira_mensagem_amigavel(self):
        with mock.patch("bot.console.responder", side_effect=SemQuota()):
            tasks.responder_pela_notificacao(self.usuario.pk, "almoço 32")
        corpo = self._payload()["body"]
        self.assertIn("cota", corpo)
        self.assertNotIn("SemQuota", corpo)

    def test_usuario_sumiu(self):
        with mock.patch("bot.console.conversar") as conversar:
            self.assertFalse(tasks.responder_pela_notificacao(999999, "oi"))
        conversar.assert_not_called()

    def test_sem_aparelho_so_registra(self):
        self.usuario.push_subscriptions.all().delete()
        with mock.patch(
            "bot.console.responder", return_value=mock.Mock(texto="Anotado!", turno=[])
        ):
            self.assertFalse(tasks.responder_pela_notificacao(self.usuario.pk, "uber 18"))
        self.webpush.assert_not_called()
