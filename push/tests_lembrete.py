"""Canal do lembrete, a task das 12h30/20h30, o texto e a preferência.

O texto contextual (ganchos, privacidade por canal) tem testes próprios em
push/tests_contexto.py; aqui ficam o canal, a task e o lembrete genérico.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, time, timedelta
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase
from django.urls import reverse
from django.utils import timezone

from bot.canais.fake import FakeCanal
from carteira import services
from carteira.models import Limite, Transacao

from . import canais, frases, ganchos, tasks, textos
from .canais import PUSH, TELEGRAM, decidir
from .contexto import Contexto
from .models import PreferenciaLembrete
from .testing import PushTestCase, com_vapid, conectar_telegram, criar_usuario, inscrever, sem_vapid

Canal = PreferenciaLembrete.Canal


class DecidirTests(SimpleTestCase):
    """A regra pura, combinação por combinação."""

    def test_tabela(self):
        casos = [
            # preferência, telegram ativo, push ativo, esperado
            (Canal.AUTOMATICO, True, False, [TELEGRAM]),
            (Canal.AUTOMATICO, False, True, [PUSH]),
            (Canal.AUTOMATICO, True, True, [TELEGRAM]),  # nunca duplicado
            (Canal.AUTOMATICO, False, False, []),
            (Canal.TELEGRAM, True, True, [TELEGRAM]),
            (Canal.TELEGRAM, False, True, []),  # explícito não cai no outro
            (Canal.PUSH, True, True, [PUSH]),
            (Canal.PUSH, True, False, []),
            (Canal.AMBOS, True, True, [TELEGRAM, PUSH]),
            (Canal.AMBOS, False, True, [PUSH]),
            (Canal.AMBOS, True, False, [TELEGRAM]),
            (Canal.AMBOS, False, False, []),
            (Canal.DESLIGADO, True, True, []),
        ]
        for preferencia, telegram, push, esperado in casos:
            with self.subTest(preferencia=preferencia, telegram=telegram, push=push):
                self.assertEqual(decidir(preferencia, telegram, push), esperado)


@com_vapid
class CanaisDoLembreteTests(PushTestCase):
    def setUp(self):
        super().setUp()
        self.usuario = criar_usuario()

    def _preferir(self, canal):
        PreferenciaLembrete.objects.update_or_create(
            usuario=self.usuario, defaults={"canal": canal}
        )

    def test_so_telegram(self):
        conectar_telegram(self.usuario)
        self.assertEqual(canais.canais_do_lembrete(self.usuario), [TELEGRAM])

    def test_so_push(self):
        inscrever(self.usuario)
        self.assertEqual(canais.canais_do_lembrete(self.usuario), [PUSH])

    def test_os_dois_no_automatico_vai_so_pelo_telegram(self):
        conectar_telegram(self.usuario)
        inscrever(self.usuario)
        self.assertEqual(canais.canais_do_lembrete(self.usuario), [TELEGRAM])

    def test_nenhum(self):
        self.assertEqual(canais.canais_do_lembrete(self.usuario), [])

    def test_telegram_bloqueado_cai_no_push(self):
        conectar_telegram(self.usuario, bloqueado=True)
        inscrever(self.usuario)
        self.assertEqual(canais.canais_do_lembrete(self.usuario), [PUSH])

    def test_telegram_nao_verificado_nao_conta(self):
        conta = conectar_telegram(self.usuario)
        conta.verificado_em = None
        conta.save()
        self.assertEqual(canais.canais_do_lembrete(self.usuario), [])

    def test_preferencia_explicita(self):
        conectar_telegram(self.usuario)
        inscrever(self.usuario)
        self._preferir(Canal.PUSH)
        self.assertEqual(canais.canais_do_lembrete(self.usuario), [PUSH])
        self._preferir(Canal.AMBOS)
        self.assertEqual(canais.canais_do_lembrete(self.usuario), [TELEGRAM, PUSH])

    def test_desligado(self):
        conectar_telegram(self.usuario)
        self._preferir(Canal.DESLIGADO)
        self.assertEqual(canais.canais_do_lembrete(self.usuario), [])

    def test_push_sem_vapid_nao_conta(self):
        inscrever(self.usuario)
        with sem_vapid:
            self.assertEqual(canais.canais_do_lembrete(self.usuario), [])

    def test_visitante_nunca(self):
        visitante = criar_usuario("visita", is_visitante=True)
        conectar_telegram(visitante, chat_id=1)
        self.assertEqual(canais.canais_do_lembrete(visitante), [])

    def test_problema_para_o_aviso(self):
        self.assertEqual(canais.situacao(self.usuario).problema, "nenhum")
        self._preferir(Canal.DESLIGADO)
        self.assertEqual(canais.situacao(self.usuario).problema, "")
        self._preferir(Canal.TELEGRAM)
        inscrever(self.usuario)
        self.assertEqual(canais.situacao(self.usuario).problema, "escolhido")
        self._preferir(Canal.AUTOMATICO)
        self.assertEqual(canais.situacao(self.usuario).problema, "")


@com_vapid
class LembrarGastosTests(PushTestCase):
    def setUp(self):
        super().setUp()
        self.canal = FakeCanal()
        patch = mock.patch("bot.envio.obter_canal", return_value=self.canal)
        patch.start()
        self.addCleanup(patch.stop)
        self.webpush = mock.patch("push.envio.webpush").start()
        self.addCleanup(mock.patch.stopall)

    def _payloads(self):
        return [json.loads(c.kwargs["data"]) for c in self.webpush.call_args_list]

    def test_manda_pelo_canal_de_cada_um(self):
        ana, bia, caio = criar_usuario("ana"), criar_usuario("bia"), criar_usuario("caio")
        conectar_telegram(ana)
        inscrever(bia)
        # caio não tem canal nenhum

        alcancados = tasks.lembrar_gastos("almoco")

        self.assertEqual(alcancados, 2)
        self.assertEqual(len(self.canal.enviadas), 1)
        self.assertEqual(self.canal.enviadas[0]["destino"], "987654321")
        payloads = self._payloads()
        self.assertEqual(len(payloads), 1)
        self.assertEqual(payloads[0]["tag"], "dracma-lembrete-almoco")
        del caio

    def test_respeita_desligado(self):
        ana = criar_usuario("ana")
        conectar_telegram(ana)
        inscrever(ana)
        PreferenciaLembrete.objects.create(usuario=ana, canal=Canal.DESLIGADO)
        self.assertEqual(tasks.lembrar_gastos("noite"), 0)
        self.assertEqual(self.canal.enviadas, [])
        self.webpush.assert_not_called()

    def test_os_dois_quando_escolhido(self):
        ana = criar_usuario("ana")
        conectar_telegram(ana)
        inscrever(ana)
        PreferenciaLembrete.objects.create(usuario=ana, canal=Canal.AMBOS)
        tasks.lembrar_gastos("noite")
        self.assertEqual(len(self.canal.enviadas), 1)
        self.assertEqual(len(self._payloads()), 1)

    def test_nao_repete_no_mesmo_periodo(self):
        conectar_telegram(criar_usuario("ana"))
        tasks.lembrar_gastos("almoco")
        tasks.lembrar_gastos("almoco")
        self.assertEqual(len(self.canal.enviadas), 1)
        tasks.lembrar_gastos("noite")
        self.assertEqual(len(self.canal.enviadas), 2)

    def test_automatico_com_bot_bloqueado_agora_cai_no_push(self):
        ana = criar_usuario("ana")
        conectar_telegram(ana)
        inscrever(ana)
        self.canal.bloquear = True
        self.assertEqual(tasks.lembrar_gastos("almoco"), 1)
        self.assertEqual(len(self._payloads()), 1)
        self.assertIsNotNone(ana.contas_telegram.get().bloqueado_em)

    def test_payload_do_push(self):
        inscrever(criar_usuario("ana"))
        tasks.lembrar_gastos("noite")
        (dados,) = self._payloads()
        # Conta nova e caderno vazio: o gancho é o de começo de conversa.
        self.assertIn(dados["title"], frases.TITULO["novato_zero"])
        self.assertEqual(dados["tag"], "dracma-lembrete-noite")
        self.assertIs(dados["renotify"], False)
        self.assertEqual([a["action"] for a in dados["actions"]], ["responder", "abrir"])
        self.assertTrue(dados["data"]["token"])
        self.assertEqual(dados["url"], reverse("push:responder"))

    def test_periodo_desconhecido(self):
        conectar_telegram(criar_usuario("ana"))
        with self.assertLogs("push.tasks", "WARNING"):
            self.assertEqual(tasks.lembrar_gastos("madrugada"), 0)
        self.assertEqual(self.canal.enviadas, [])

    def test_push_discreto_e_telegram_com_valor(self):
        # Regra nova (dez/2026): o Telegram cita categoria e R$; o push cita
        # categoria e percentual, mas nunca R$ nem a descrição do lançamento.
        ana = criar_usuario("ana")
        inscrever(ana)
        conectar_telegram(ana)
        PreferenciaLembrete.objects.create(usuario=ana, canal=Canal.AMBOS)
        mercado = services.achar_categoria(ana.espaco, "Mercado")
        Limite.objects.create(espaco=ana.espaco, categoria=mercado, valor=1000)
        for valor in ("1234.56", "987.65"):
            services.registrar_transacao(
                espaco=ana.espaco,
                valor=valor,
                descricao="Compra secreta",
                categoria="Mercado",
                autor=ana,
            )
        Transacao.objects.update(criada_em=timezone.now() - timedelta(hours=3))

        tasks.lembrar_gastos("noite")

        telegram = self.canal.ultimo_texto
        push = json.dumps(self._payloads()[0], ensure_ascii=False)
        self.assertIn("Mercado", telegram)
        self.assertIn("R$ 2.222,21", telegram)
        self.assertIn("Mercado", push)
        self.assertIn("222%", push)
        for proibido in ("1234", "1.234", "987", "2.222", "R$", "saldo", "Compra secreta"):
            self.assertNotIn(proibido, push)
        self.assertNotIn("Compra secreta", telegram)


class TextosTests(SimpleTestCase):
    """O lembrete genérico (quando nenhum gancho de contexto vale), que é o
    texto de antes: varia por período e pela contagem de lançamentos do dia."""

    DIA = date(2026, 12, 17)

    def _generico(self, periodo, n, dia=DIA, usuario_id=1):
        agora = timezone.make_aware(datetime.combine(dia, time(12, 30)))
        ctx = Contexto(usuario_id=usuario_id, agora=agora, lancados_hoje=n, novato=False)
        return [ganchos._generico(ctx, periodo)], ctx

    def test_varia_por_periodo_e_contexto(self):
        almoco = textos.mensagem_push(*self._generico(textos.ALMOCO, 0), textos.ALMOCO)
        noite = textos.mensagem_push(*self._generico(textos.NOITE, 0), textos.NOITE)
        self.assertEqual(
            (almoco[0], noite[0]), (textos.TITULO_PUSH["almoco"], textos.TITULO_PUSH["noite"])
        )
        sem = noite[1]
        com = textos.mensagem_push(*self._generico(textos.NOITE, 3), textos.NOITE)[1]
        self.assertTrue(any(sem.startswith(f) for f in frases.PUSH["generico_sem_noite"]))
        self.assertIn("3", com)
        tg_sem = textos.mensagem_telegram(*self._generico(textos.ALMOCO, 0), textos.ALMOCO)
        tg_com = textos.mensagem_telegram(*self._generico(textos.ALMOCO, 2), textos.ALMOCO)
        self.assertTrue(any(tg_sem.startswith(f) for f in frases.TELEGRAM["generico_sem_almoco"]))
        self.assertIn("2", tg_com)

    def test_varia_entre_dias_de_forma_deterministica(self):
        dias = [self.DIA + timedelta(days=i) for i in range(6)]

        def corpos():
            return [
                textos.mensagem_push(*self._generico(textos.NOITE, 0, d, 7), textos.NOITE)[1]
                for d in dias
            ]

        primeira = corpos()
        self.assertGreater(len(set(primeira)), 1)
        self.assertEqual(primeira, corpos())

    def test_nenhum_modelo_de_push_tem_dinheiro(self):
        # Regra nova: o Telegram pode ter R$; o push, só pelo {quanto} opcional.
        for nome, tabela in frases.PUSH.items():
            for frase in tabela:
                with self.subTest(nome=nome, frase=frase):
                    self.assertNotRegex(frase, r"R\$|saldo|\d+[,.]\d{2}")
                    campos = set(re.findall(r"\{(\w+)\}", frase))
                    self.assertEqual(campos & {"valor", "gasto", "teto", "restante"}, set())

    def test_push_cabe_na_bandeja(self):
        for periodo in textos.PERIODOS:
            for n in (0, 99):
                for i in range(6):
                    escolha, ctx = self._generico(periodo, n, self.DIA + timedelta(days=i))
                    titulo, corpo = textos.mensagem_push(escolha, ctx, periodo)
                    self.assertLessEqual(len(corpo), textos.LIMITE_CORPO, corpo)
                    self.assertLessEqual(len(titulo), textos.LIMITE_TITULO, titulo)

    def test_resumo_da_resposta(self):
        self.assertEqual(textos.resumo_da_resposta("*Anotado* `almoço`"), "Anotado almoço")
        longo = "palavra " * 60
        resumo = textos.resumo_da_resposta(longo)
        self.assertLessEqual(len(resumo), 180)
        self.assertTrue(resumo.endswith("…"))


class AgendaTests(SimpleTestCase):
    def test_beat_tem_os_dois_horarios(self):
        agenda = settings.CELERY_BEAT_SCHEDULE
        almoco = agenda["lembrar-gastos-almoco"]
        noite = agenda["lembrar-gastos-noite"]
        self.assertEqual(almoco["task"], "push.tasks.lembrar_gastos")
        self.assertEqual(almoco["kwargs"], {"periodo": "almoco"})
        self.assertEqual(noite["kwargs"], {"periodo": "noite"})
        self.assertEqual((almoco["schedule"].hour, almoco["schedule"].minute), ({12}, {30}))
        self.assertEqual((noite["schedule"].hour, noite["schedule"].minute), ({20}, {30}))
        self.assertEqual(settings.CELERY_TIMEZONE, "America/Sao_Paulo")

    def test_horario_torto_derruba(self):
        from config.settings.base import _crontab_hhmm

        self.assertEqual(_crontab_hhmm(" 7:05 ").hour, {7})
        with self.assertRaises(ValueError):
            _crontab_hhmm("meio-dia")


@com_vapid
class PreferenciaPortalTests(PushTestCase):
    def setUp(self):
        super().setUp()
        self.usuario = criar_usuario()
        self.client.force_login(self.usuario)

    def _salvar(self, canal):
        return self.client.post(reverse("push:preferencias"), {"canal": canal})

    def test_padrao_automatico(self):
        corpo = self.client.get(reverse("push:preferencias")).content.decode()
        self.assertRegex(corpo, r'value="automatico"[^>]*checked')

    def test_liga_e_desliga(self):
        r = self._salvar(Canal.DESLIGADO)
        self.assertContains(r, "Preferência salva")
        self.assertEqual(PreferenciaLembrete.de(self.usuario).canal, Canal.DESLIGADO)
        self._salvar(Canal.AUTOMATICO)
        self.assertEqual(PreferenciaLembrete.de(self.usuario).canal, Canal.AUTOMATICO)

    def test_canal_indisponivel_aparece_desabilitado_com_atalho(self):
        corpo = self.client.get(reverse("push:preferencias")).content.decode()
        self.assertRegex(corpo, r'value="telegram"[^>]*disabled')
        self.assertRegex(corpo, r'value="ambos"[^>]*disabled')
        self.assertIn(reverse("bot:conectar"), corpo)

    def test_nao_aceita_canal_indisponivel(self):
        r = self._salvar(Canal.TELEGRAM)
        self.assertContains(r, "ainda não está ativo")
        self.assertFalse(PreferenciaLembrete.objects.exists())

    def test_aceita_canal_conectado(self):
        conectar_telegram(self.usuario)
        self._salvar(Canal.TELEGRAM)
        self.assertEqual(PreferenciaLembrete.de(self.usuario).canal, Canal.TELEGRAM)

    def test_mostrar_valores(self):
        corpo = self.client.get(reverse("push:preferencias")).content.decode()
        self.assertRegex(corpo, r'type="checkbox" name="mostrar_valores"(?![^>]*checked)')
        self.assertIn("Mostrar valores na notificação", corpo)
        self.client.post(
            reverse("push:preferencias"), {"canal": Canal.AUTOMATICO, "mostrar_valores": "on"}
        )
        self.assertTrue(PreferenciaLembrete.de(self.usuario).mostrar_valores)
        corpo = self.client.get(reverse("push:preferencias")).content.decode()
        self.assertRegex(corpo, r'name="mostrar_valores"[^>]*checked')
        # Desmarcar (checkbox ausente do POST) desliga.
        self._salvar(Canal.AUTOMATICO)
        self.assertFalse(PreferenciaLembrete.de(self.usuario).mostrar_valores)

    def test_mantem_escolha_que_deixou_de_funcionar(self):
        PreferenciaLembrete.objects.create(usuario=self.usuario, canal=Canal.TELEGRAM)
        r = self._salvar(Canal.TELEGRAM)
        self.assertContains(r, "Preferência salva")


@com_vapid
class AvisoDoPainelTests(PushTestCase):
    def setUp(self):
        super().setUp()
        self.usuario = criar_usuario()
        self.client.force_login(self.usuario)

    def _painel(self):
        return self.client.get(reverse("carteira:painel")).content.decode()

    def test_sem_canal_mostra_aviso_com_os_dois_atalhos(self):
        corpo = self._painel()
        self.assertIn("lembrete-aviso", corpo)
        self.assertIn("conecte o Telegram ou ative as notificações", corpo)
        self.assertIn(reverse("bot:conectar"), corpo)
        self.assertIn(reverse("push:preferencias"), corpo)

    def test_sem_vapid_nao_oferece_notificacao(self):
        with sem_vapid:
            corpo = self._painel()
        self.assertIn("conecte o Telegram.", corpo)
        self.assertNotIn("Ativar notificações", corpo)

    def test_com_canal_nao_mostra(self):
        conectar_telegram(self.usuario)
        self.assertNotIn('class="lembrete-aviso"', self._painel())

    def test_desligado_nao_mostra(self):
        PreferenciaLembrete.objects.create(usuario=self.usuario, canal=Canal.DESLIGADO)
        self.assertNotIn('class="lembrete-aviso"', self._painel())

    def test_canal_escolhido_parou(self):
        conectar_telegram(self.usuario, bloqueado=True)
        inscrever(self.usuario)
        PreferenciaLembrete.objects.create(usuario=self.usuario, canal=Canal.TELEGRAM)
        self.assertIn("não está funcionando agora", self._painel())

    def test_fechar_some_e_volta_depois(self):
        r = self.client.post(reverse("push:dispensar_aviso"))
        self.assertEqual(r.status_code, 200)
        self.assertNotIn('class="lembrete-aviso"', self._painel())
        PreferenciaLembrete.objects.filter(usuario=self.usuario).update(
            aviso_dispensado_em=timezone.now() - timedelta(days=8)
        )
        self.assertIn('class="lembrete-aviso"', self._painel())
