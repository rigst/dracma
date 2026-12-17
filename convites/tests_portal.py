"""Do Telegram para o portal: `/portal`, o link mágico e a tela de senha."""

from __future__ import annotations

import logging
from datetime import timedelta
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Usuario
from bot import onboarding
from bot.canais.fake import FakeCanal
from bot.models import ContaTelegram, Mensagem
from bot.tasks import processar_mensagem
from convites import portal
from convites.models import LinkPortal

SENHA = "Uma-senha-boa-2026"


def token_da_url(url: str) -> str:
    return parse_qs(urlsplit(url).query)["t"][0]


@override_settings(TELEGRAM_SIGNUP_ENABLED=True, SITE_URL="https://dracma.exemplo")
class BasePortal(TestCase):
    def setUp(self):
        cache.clear()
        self.canal = FakeCanal()
        patch = mock.patch("bot.tasks.obter_canal", return_value=self.canal)
        patch.start()
        self.addCleanup(patch.stop)
        self.usuario = Usuario(username="ana", email="ana@telegram.invalid", first_name="Ana")
        self.usuario.set_unusable_password()
        self.usuario.save()
        self.conta = ContaTelegram.objects.create(
            chat_id=123, usuario=self.usuario, verificado_em=timezone.now()
        )
        self._seq = 0

    def manda(self, texto):
        self._seq += 1
        mensagem = Mensagem.objects.create(
            conta=self.conta,
            usuario=self.usuario,
            canal="fake",
            direcao=Mensagem.Direcao.ENTRADA,
            id_externo=f"123:{self._seq}",
            texto=texto,
        )
        processar_mensagem(mensagem.pk)
        mensagem.refresh_from_db()
        return mensagem

    def pedir_link(self) -> str:
        with mock.patch("bot.tasks.responder") as agente:
            self.manda("/portal")
        agente.assert_not_called()
        linhas = [linha for linha in self.canal.ultimo_texto.splitlines() if "http" in linha]
        return linhas[0].strip()


class ComandoPortalTest(BasePortal):
    def test_portal_responde_com_link_sem_passar_pelo_agente(self):
        url = self.pedir_link()
        self.assertTrue(url.startswith("https://dracma.exemplo/acesso/entrar/?t="))
        self.assertIn("15 minutos", self.canal.ultimo_texto)

        link = LinkPortal.objects.get()
        self.assertEqual(link.usuario, self.usuario)
        # Só o hash vai ao banco.
        self.assertNotEqual(link.token_hash, token_da_url(url))

    def test_aceita_palavra_sem_barra_e_maiuscula(self):
        with mock.patch("bot.tasks.responder") as agente:
            self.manda("Portal")
        agente.assert_not_called()
        self.assertEqual(LinkPortal.objects.count(), 1)

    def test_conta_nao_verificada_nao_recebe_link(self):
        ContaTelegram.objects.filter(pk=self.conta.pk).update(verificado_em=None)
        self.conta.refresh_from_db()
        with mock.patch("bot.tasks.responder"):
            self.manda("/portal")
        self.assertEqual(self.canal.ultimo_texto, portal.NAO_VERIFICADA)
        self.assertFalse(LinkPortal.objects.exists())

    def test_rajada_de_pedidos_e_barrada(self):
        for _ in range(portal.LIMITE_PEDIDOS):
            self.pedir_link()
        with mock.patch("bot.tasks.responder"):
            self.manda("/portal")
        self.assertEqual(self.canal.ultimo_texto, portal.MUITOS_PEDIDOS)
        self.assertEqual(LinkPortal.objects.count(), portal.LIMITE_PEDIDOS)

    @override_settings(TELEGRAM_SIGNUP_ENABLED=False)
    def test_flag_desligada_portal_vai_para_o_agente(self):
        with mock.patch("bot.tasks.responder") as agente:
            agente.return_value = mock.Mock(texto="oi", turno=None, ferramentas_usadas=[])
            self.manda("/portal")
        agente.assert_called_once()
        self.assertFalse(LinkPortal.objects.exists())

    def test_token_nao_aparece_no_log(self):
        with self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger("convites").debug("marcador")
            url = self.pedir_link()
            self.client.post(reverse("convites:entrar"), {"t": token_da_url(url)})
        self.assertNotIn(token_da_url(url), "\n".join(logs.output))


class LinkMagicoTest(BasePortal):
    def test_get_mostra_botao_e_nao_consome(self):
        url = self.pedir_link()
        resposta = self.client.get(url)
        self.assertContains(resposta, "Entrar")
        self.assertIsNone(LinkPortal.objects.get().usado_em)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_post_loga_e_leva_ao_painel_uma_vez_so(self):
        token = token_da_url(self.pedir_link())
        resposta = self.client.post(reverse("convites:entrar"), {"t": token})
        self.assertRedirects(resposta, reverse("carteira:painel"), fetch_redirect_response=False)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.usuario.pk)

        # Segunda vez, em outro navegador: não entra.
        outro = self.client_class()
        resposta = outro.post(reverse("convites:entrar"), {"t": token})
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Link expirado")
        self.assertNotIn("_auth_user_id", outro.session)

    def test_link_vencido_nao_entra(self):
        token = token_da_url(self.pedir_link())
        LinkPortal.objects.update(expira_em=timezone.now() - timedelta(seconds=1))
        resposta = self.client.post(reverse("convites:entrar"), {"t": token})
        self.assertContains(resposta, "Link expirado")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_link_vence_em_15_minutos(self):
        self.pedir_link()
        link = LinkPortal.objects.get()
        self.assertAlmostEqual((link.expira_em - link.criado_em).total_seconds(), 15 * 60, delta=5)

    def test_conversa_desconectada_depois_do_pedido_nao_entra(self):
        token = token_da_url(self.pedir_link())
        ContaTelegram.objects.filter(pk=self.conta.pk).update(usuario=None, verificado_em=None)
        resposta = self.client.post(reverse("convites:entrar"), {"t": token})
        self.assertContains(resposta, "Link expirado")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_token_inventado(self):
        resposta = self.client.post(reverse("convites:entrar"), {"t": "chute"})
        self.assertContains(resposta, "Link expirado")

    def test_gerar_url_recusa_conta_nao_verificada(self):
        self.conta.verificado_em = None
        with self.assertRaises(ValueError):
            portal.gerar_url(self.conta)

    @override_settings(TELEGRAM_SIGNUP_ENABLED=False)
    def test_flag_desligada_rota_some(self):
        self.assertEqual(self.client.get(reverse("convites:entrar")).status_code, 404)


class DicaDoPortalTest(BasePortal):
    def test_quem_nao_tem_senha_recebe_link_magico_na_dica(self):
        self.conta.onboarding_etapa = onboarding.PRIMEIRO_LANCAMENTO
        onboarding.avancar(self.conta, canal=self.canal)
        self.assertIn("/acesso/entrar/?t=", self.canal.ultimo_texto)
        self.assertEqual(LinkPortal.objects.count(), 1)

    def test_quem_tem_senha_recebe_o_link_do_painel(self):
        self.usuario.set_password(SENHA)
        self.usuario.save()
        self.conta.onboarding_etapa = onboarding.PRIMEIRO_LANCAMENTO
        onboarding.avancar(self.conta, canal=self.canal)
        self.assertIn("https://dracma.exemplo/\n", self.canal.ultimo_texto)
        self.assertFalse(LinkPortal.objects.exists())


class DefinirAcessoTest(BasePortal):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.usuario)

    def test_menu_mostra_senha_para_quem_nao_tem(self):
        resposta = self.client.get(reverse("convites:acesso"))
        self.assertContains(resposta, "Entrar também com senha")

    def test_define_email_e_senha_e_continua_logado(self):
        resposta = self.client.post(
            reverse("convites:acesso"),
            {"email": "Ana@Exemplo.com", "new_password1": SENHA, "new_password2": SENHA},
        )
        self.assertRedirects(resposta, reverse("carteira:painel"), fetch_redirect_response=False)
        self.usuario.refresh_from_db()
        self.assertEqual(self.usuario.email, "ana@exemplo.com")
        self.assertTrue(self.usuario.check_password(SENHA))
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.usuario.pk)

    def test_email_ja_usado_e_recusado(self):
        Usuario.objects.create_user(username="bia", email="bia@exemplo.com", password="x")
        resposta = self.client.post(
            reverse("convites:acesso"),
            {"email": "bia@exemplo.com", "new_password1": SENHA, "new_password2": SENHA},
        )
        self.assertContains(resposta, "Já existe uma conta com este e-mail.")

    def test_quem_ja_tem_senha_volta_ao_painel(self):
        self.usuario.set_password(SENHA)
        self.usuario.save()
        self.client.force_login(self.usuario)
        resposta = self.client.get(reverse("convites:acesso"))
        self.assertRedirects(resposta, reverse("carteira:painel"), fetch_redirect_response=False)
