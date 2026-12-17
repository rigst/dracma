"""Cadastro pelo Telegram: do `/start c_<token>` ao "aceito"."""

from __future__ import annotations

import threading
import unittest
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from accounts.models import Usuario
from accounts.tasks import cleanup_expired_visitors
from bot import onboarding
from bot.canais.fake import FakeCanal
from bot.models import CodigoPareamento, ContaTelegram, Mensagem
from bot.tasks import processar_mensagem
from carteira.models import Categoria
from convites import fluxo
from convites.contas import ConviteIndisponivel, criar_conta
from convites.models import CadastroPendente, Convite
from legal.models import AceiteLegal, DocumentoLegal, OrigemAceite, TipoDocumento


def publicar(tipo, versao="1.0", corpo="Texto"):
    doc = DocumentoLegal.objects.create(
        tipo=tipo, versao=versao, titulo=f"{tipo} {versao}", corpo_md=corpo
    )
    doc.publicar()
    return doc


class Conversa:
    """Uma conversa do Telegram sem vínculo, mandando mensagens pela task real."""

    def __init__(self, canal, chat_id=555000111, username="ana_tg", primeiro_nome="Ana"):
        self.canal = canal
        self.conta = ContaTelegram.objects.create(
            chat_id=chat_id, username=username, primeiro_nome=primeiro_nome
        )
        self._seq = 0

    def manda(self, texto):
        self._seq += 1
        mensagem = Mensagem.objects.create(
            conta=self.conta,
            canal="fake",
            direcao=Mensagem.Direcao.ENTRADA,
            id_externo=f"{self.conta.chat_id}:{self._seq}",
            texto=texto,
        )
        processar_mensagem(mensagem.pk)
        self.conta.refresh_from_db()
        mensagem.refresh_from_db()
        return mensagem


@override_settings(
    TELEGRAM_SIGNUP_ENABLED=True,
    TELEGRAM_BOT_USERNAME="dracma_bot",
    SITE_URL="https://dracma.exemplo",
)
class BaseCadastro(TestCase):
    def setUp(self):
        cache.clear()
        self.canal = FakeCanal()
        patch = mock.patch("bot.tasks.obter_canal", return_value=self.canal)
        patch.start()
        self.addCleanup(patch.stop)
        self.termos = publicar(TipoDocumento.TERMOS)
        self.privacidade = publicar(TipoDocumento.PRIVACIDADE)
        self.convite = Convite.objects.create(nota="pra Ana")
        self.conversa = Conversa(self.canal)

    def textos(self):
        return [e["texto"] for e in self.canal.enviadas]


class ConviteValidoTest(BaseCadastro):
    def test_start_mostra_termos_e_nao_cria_nada(self):
        self.conversa.manda(f"/start {self.convite.payload}")

        texto = self.canal.ultimo_texto
        self.assertIn("Oi, Ana!", texto)
        self.assertIn("https://dracma.exemplo/termos/", texto)
        self.assertIn("https://dracma.exemplo/privacidade/", texto)
        self.assertIn("aceito", texto)
        self.assertNotIn("*", texto)  # texto puro, sem Markdown
        self.assertFalse(Usuario.objects.exists())
        self.assertTrue(CadastroPendente.objects.filter(conta=self.conversa.conta).exists())
        self.assertIsNone(self.conversa.conta.usuario)

    def test_aceito_cria_usuario_espaco_aceite_vinculo_e_consome_convite(self):
        self.conversa.manda(f"/start {self.convite.payload}")
        aceite = self.conversa.manda("Aceito!")

        usuario = Usuario.objects.get()
        conta = self.conversa.conta
        self.assertEqual(conta.usuario, usuario)
        self.assertIsNotNone(conta.verificado_em)
        self.assertIsNone(conta.bloqueado_em)
        self.assertTrue(conta.vinculado)

        self.assertEqual(usuario.first_name, "Ana")
        self.assertEqual(usuario.username, "ana_tg")
        self.assertFalse(usuario.has_usable_password())
        self.assertFalse(usuario.is_visitante)
        self.assertTrue(usuario.email.endswith("@telegram.invalid"))
        self.assertIsNotNone(usuario.espaco)
        self.assertTrue(Categoria.objects.filter(espaco=usuario.espaco).exists())

        aceites = AceiteLegal.objects.filter(usuario=usuario)
        self.assertEqual({a.documento_id for a in aceites}, {self.termos.pk, self.privacidade.pk})
        self.assertTrue(all(a.origem == OrigemAceite.TELEGRAM for a in aceites))
        evidencia = aceites[0].evidencia
        self.assertEqual(evidencia["chat_id"], conta.chat_id)
        self.assertEqual(evidencia["texto"], "Aceito!")
        self.assertIn("termos", evidencia["versoes_vigentes"])

        self.convite.refresh_from_db()
        self.assertEqual(self.convite.usos, 1)
        self.assertEqual(list(self.convite.cadastrados.all()), [usuario])
        self.assertFalse(CadastroPendente.objects.exists())

        # O roteiro de primeiros passos começa, igual ao do pareamento.
        self.assertEqual(self.canal.ultimo_texto, onboarding.BOAS_VINDAS)
        self.assertEqual(conta.onboarding_etapa, onboarding.CONECTADO)
        self.assertEqual(aceite.status, Mensagem.Status.RESPONDIDA)
        self.assertEqual(aceite.usuario, usuario)

    def test_quota_de_conta_normal_e_fora_da_limpeza_de_visitantes(self):
        self.conversa.manda(f"/start {self.convite.payload}")
        self.conversa.manda("aceito")
        usuario = Usuario.objects.get()
        Usuario.objects.filter(pk=usuario.pk).update(
            ultimo_acesso=timezone.now() - timedelta(days=365)
        )
        usuario.refresh_from_db()

        with override_settings(QUOTA_TOKENS_DEFAULT=123, QUOTA_TOKENS_VISITOR=7):
            self.assertEqual(usuario.quota_tokens, 123)
        cleanup_expired_visitors()
        self.assertTrue(Usuario.objects.filter(pk=usuario.pk).exists())

    def test_sem_aceite_nao_cria_nada_e_lembra(self):
        self.conversa.manda(f"/start {self.convite.payload}")
        self.conversa.manda("oi, o que é isso?")
        self.conversa.manda("não aceito")

        self.assertFalse(Usuario.objects.exists())
        self.assertIn("responda “aceito”", self.canal.ultimo_texto)
        self.convite.refresh_from_db()
        self.assertEqual(self.convite.usos, 0)

    def test_username_repetido_ganha_sufixo(self):
        Usuario.objects.create_user(username="ana_tg", email="outra@exemplo.com", password="x")
        self.conversa.manda(f"/start {self.convite.payload}")
        self.conversa.manda("aceito")
        novo = self.conversa.conta.usuario
        self.assertTrue(novo.username.startswith("ana_tg_"))

    def test_sem_username_usa_o_primeiro_nome(self):
        conversa = Conversa(self.canal, chat_id=42, username="", primeiro_nome="José Júnior")
        conversa.manda(f"/start {self.convite.payload}")
        conversa.manda("aceito")
        self.assertEqual(conversa.conta.usuario.username, "jose_junior")

    def test_pendente_expirado_pede_o_link_de_novo(self):
        self.conversa.manda(f"/start {self.convite.payload}")
        CadastroPendente.objects.update(expira_em=timezone.now() - timedelta(minutes=1))
        self.conversa.manda("aceito")

        self.assertEqual(self.canal.ultimo_texto, fluxo.PRAZO_PASSOU)
        self.assertFalse(Usuario.objects.exists())
        self.assertFalse(CadastroPendente.objects.exists())

    def test_termos_mudaram_entre_start_e_aceito(self):
        self.conversa.manda(f"/start {self.convite.payload}")
        publicar(TipoDocumento.TERMOS, versao="2.0", corpo="Texto novo")
        self.conversa.manda("aceito")

        self.assertFalse(Usuario.objects.exists())
        self.assertIn("atualizados", self.canal.ultimo_texto)

        # O segundo "aceito" vale para a versão nova, que agora foi mostrada.
        self.conversa.manda("aceito")
        usuario = Usuario.objects.get()
        self.assertTrue(
            AceiteLegal.objects.filter(usuario=usuario, documento__versao="2.0").exists()
        )


class ConviteInvalidoTest(BaseCadastro):
    def _confere_nada_criado(self):
        self.assertEqual(self.canal.ultimo_texto, fluxo.CONVITE_INVALIDO)
        self.assertFalse(Usuario.objects.exists())
        self.assertFalse(CadastroPendente.objects.exists())

    def test_esgotado(self):
        Convite.objects.filter(pk=self.convite.pk).update(usos=1)
        self.conversa.manda(f"/start {self.convite.payload}")
        self._confere_nada_criado()

    def test_expirado(self):
        Convite.objects.filter(pk=self.convite.pk).update(
            expira_em=timezone.now() - timedelta(seconds=1)
        )
        self.conversa.manda(f"/start {self.convite.payload}")
        self._confere_nada_criado()

    def test_inativo(self):
        Convite.objects.filter(pk=self.convite.pk).update(ativo=False)
        self.conversa.manda(f"/start {self.convite.payload}")
        self._confere_nada_criado()

    def test_inexistente(self):
        self.conversa.manda("/start c_naoexisteessetokenaqui")
        self._confere_nada_criado()

    def test_payload_acima_de_64_caracteres(self):
        self.conversa.manda("/start c_" + "a" * 63)
        self._confere_nada_criado()

    def test_payload_com_caractere_fora_do_alfabeto(self):
        self.conversa.manda("/start c_abc$%def")
        self._confere_nada_criado()

    def test_esgotou_entre_o_start_e_o_aceito(self):
        self.conversa.manda(f"/start {self.convite.payload}")
        Convite.objects.filter(pk=self.convite.pk).update(ativo=False)
        self.conversa.manda("aceito")
        self._confere_nada_criado()


class UsosConcorrentesTest(BaseCadastro):
    def test_dois_aceites_no_limite_so_um_entra(self):
        outra = Conversa(self.canal, chat_id=777, username="bia", primeiro_nome="Bia")
        self.conversa.manda(f"/start {self.convite.payload}")
        outra.manda(f"/start {self.convite.payload}")

        self.conversa.manda("aceito")
        outra.manda("aceito")

        self.convite.refresh_from_db()
        self.assertEqual(self.convite.usos, 1)
        self.assertEqual(Usuario.objects.count(), 1)
        self.assertIsNone(outra.conta.usuario)
        self.assertEqual(self.canal.ultimo_texto, fluxo.CONVITE_INVALIDO)

    def test_convite_de_varios_usos(self):
        Convite.objects.filter(pk=self.convite.pk).update(usos_maximos=2)
        outra = Conversa(self.canal, chat_id=777, username="bia", primeiro_nome="Bia")
        for conversa in (self.conversa, outra):
            conversa.manda(f"/start {self.convite.payload}")
            conversa.manda("aceito")

        self.convite.refresh_from_db()
        self.assertEqual(self.convite.usos, 2)
        self.assertEqual(Usuario.objects.count(), 2)

    def test_criar_conta_recusa_convite_esgotado(self):
        Convite.objects.filter(pk=self.convite.pk).update(usos=1)
        with self.assertRaises(ConviteIndisponivel):
            criar_conta(self.conversa.conta.pk, self.convite.pk, evidencia={})
        self.assertFalse(Usuario.objects.exists())


class ContaJaVinculadaTest(BaseCadastro):
    def test_conversa_vinculada_que_abre_convite_so_e_avisada(self):
        dono = Usuario.objects.create_user(username="dono", email="d@exemplo.com", password="x")
        ContaTelegram.objects.filter(pk=self.conversa.conta.pk).update(
            usuario=dono, verificado_em=timezone.now()
        )
        self.conversa.conta.refresh_from_db()

        self.conversa.manda(f"/start {self.convite.payload}")

        self.assertIn("já está conectado", self.canal.ultimo_texto)
        self.assertEqual(Usuario.objects.count(), 1)
        self.convite.refresh_from_db()
        self.assertEqual(self.convite.usos, 0)


class PareamentoContinuaTest(BaseCadastro):
    """Com a flag ligada, o pareamento de quem já tem conta segue igual."""

    def setUp(self):
        super().setUp()
        self.dono = Usuario.objects.create_user(
            username="dono", email="d@exemplo.com", password="x"
        )

    def test_start_sem_payload_manda_convite_de_pareamento(self):
        self.conversa.manda("/start")
        self.assertEqual(self.canal.ultimo_texto, onboarding.texto_convite())

    def test_codigo_de_6_digitos_pareia(self):
        codigo = onboarding.gerar_codigo(self.dono)
        self.conversa.manda(codigo.codigo)
        self.assertEqual(self.conversa.conta.usuario, self.dono)

    def test_codigo_de_6_digitos_pareia_mesmo_com_convite_pendente(self):
        self.conversa.manda(f"/start {self.convite.payload}")
        codigo = onboarding.gerar_codigo(self.dono)
        self.conversa.manda(codigo.codigo)
        self.assertEqual(self.conversa.conta.usuario, self.dono)

    def test_token_de_pareamento_que_comeca_com_c_underscore(self):
        CodigoPareamento.objects.create(
            usuario=self.dono,
            token="c_parecidocomconvite",
            expira_em=timezone.now() + timedelta(minutes=5),
        )
        self.conversa.manda("/start c_parecidocomconvite")
        self.assertEqual(self.conversa.conta.usuario, self.dono)


@override_settings(TELEGRAM_SIGNUP_ENABLED=False)
class FlagDesligadaTest(BaseCadastro):
    def test_convite_valido_cai_no_pareamento_como_antes(self):
        self.conversa.manda(f"/start {self.convite.payload}")

        self.assertEqual(self.canal.ultimo_texto, onboarding.texto_convite())
        self.assertFalse(Usuario.objects.exists())
        self.assertFalse(CadastroPendente.objects.exists())

    def test_aceito_solto_nao_cria_conta(self):
        self.conversa.manda("aceito")
        self.assertEqual(self.canal.ultimo_texto, onboarding.texto_convite())
        self.assertFalse(Usuario.objects.exists())


class LimiteDeTentativasTest(BaseCadastro):
    def test_rajada_de_convites_e_barrada(self):
        for _ in range(fluxo.LIMITE_TENTATIVAS):
            self.conversa.manda("/start c_chute")
        self.assertEqual(self.canal.ultimo_texto, fluxo.CONVITE_INVALIDO)

        # Nem um convite válido passa enquanto a janela não fecha.
        self.conversa.manda(f"/start {self.convite.payload}")
        self.assertEqual(self.canal.ultimo_texto, fluxo.MUITAS_TENTATIVAS)
        self.assertFalse(CadastroPendente.objects.exists())

    def test_limite_e_por_conversa(self):
        for _ in range(fluxo.LIMITE_TENTATIVAS + 1):
            self.conversa.manda("/start c_chute")
        outra = Conversa(self.canal, chat_id=777)
        outra.manda(f"/start {self.convite.payload}")
        self.assertIn("Oi, Ana!", self.canal.ultimo_texto)


@override_settings(TELEGRAM_BOT_USERNAME="@dracma_bot")
class LinkDoConviteTest(TestCase):
    def test_link_cabe_no_limite_do_start(self):
        convite = Convite.objects.create()
        link = convite.link()
        self.assertTrue(link.startswith("https://t.me/dracma_bot?start=c_"))
        payload = link.split("start=", 1)[1]
        self.assertLessEqual(len(payload), 64)
        self.assertRegex(payload, r"^[A-Za-z0-9_-]+$")


@unittest.skipUnless(connection.vendor == "postgresql", "select_for_update só trava no Postgres")
@override_settings(TELEGRAM_SIGNUP_ENABLED=True)
class AceitesSimultaneosTest(TransactionTestCase):
    """Dois aceites ao mesmo tempo, de verdade, contra um convite de um uso.

    No SQLite o `select_for_update` não faz nada, por isso o teste só roda no
    Postgres (o da CI); a versão sequencial está em `UsosConcorrentesTest`.
    """

    def test_lock_impede_estourar_usos_maximos(self):
        convite = Convite.objects.create(usos_maximos=1)
        contas = [ContaTelegram.objects.create(chat_id=900 + i) for i in range(2)]
        barreira = threading.Barrier(2)
        resultados = []

        def aceitar(conta):
            try:
                barreira.wait()
                criar_conta(conta.pk, convite.pk, evidencia={})
                resultados.append("ok")
            except ConviteIndisponivel:
                resultados.append("esgotado")
            finally:
                connection.close()

        threads = [threading.Thread(target=aceitar, args=(c,)) for c in contas]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        convite.refresh_from_db()
        self.assertEqual(sorted(resultados), ["esgotado", "ok"])
        self.assertEqual(convite.usos, 1)
        self.assertEqual(Usuario.objects.count(), 1)
