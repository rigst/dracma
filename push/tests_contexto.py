"""Lembrete contextual: os fatos coletados, os ganchos, a prioridade e o texto.

Os fatos saem do banco de verdade (push/contexto.py); a escolha e o texto são
testados também com `Contexto` montado à mão, que é o jeito barato de cobrir
cada combinação.
"""

from __future__ import annotations

import dataclasses
import json
import re
from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

import requests
from django.db import connection
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from bot.canais.fake import FakeCanal
from carteira import services
from carteira.models import Alerta, Limite, TipoTransacao, Transacao

from . import contexto, frases, ganchos, tasks, textos
from .contexto import ContaPendente, Contexto, Ganho, LimiteVisto
from .ganchos import Gancho
from .models import PreferenciaLembrete
from .testing import QUINTA, ComBanco, com_vapid, conectar_telegram, inscrever, momento

Canal = PreferenciaLembrete.Canal


def codigos(ctx, periodo=textos.NOITE) -> list[str]:
    return [g.codigo for g in ganchos.candidatos(ctx, periodo)]


# -- fatos do contexto ---------------------------------------------------------


class NovatoTests(ComBanco):
    def test_sem_historico_so_onboarding(self):
        self.ana.date_joined = timezone.now()
        self.ana.save()
        ctx = contexto.coletar(self.ana)
        self.assertTrue(ctx.novato)
        lista = codigos(ctx)
        self.assertIn("novato_zero", lista)
        for estatistico in ("ritmo_acima", "ritmo_abaixo", "categoria_faltando", "maior_categoria"):
            self.assertNotIn(estatistico, lista)

    def test_poucos_lancamentos_ainda_e_novato(self):
        for dia in range(1, 5):
            self.gasto("10", QUINTA.replace(day=dia))
        ctx = self.coletar()
        self.assertTrue(ctx.novato)
        self.assertIn("novato", codigos(ctx))
        self.assertIsNone(ctx.ritmo)


class RitmoTests(ComBanco):
    def test_acima_da_media_ate_o_mesmo_dia(self):
        self.historico()
        # Gasto grande no dia 25 dos meses anteriores NÃO entra: hoje é dia 15.
        for mes in (7, 8, 9):
            self.gasto("5000", date(2026, mes, 25))
        for dia in (2, 5, 8, 11):
            self.gasto("375", QUINTA.replace(day=dia))

        ctx = self.coletar()
        self.assertEqual(ctx.media_mes, Decimal("1000.00"))
        self.assertEqual(ctx.gasto_mes, Decimal("1500"))
        self.assertEqual(ctx.ritmo, 50)
        self.assertIn("ritmo_acima", codigos(ctx))

    def test_abaixo(self):
        self.historico()
        self.gasto("300", QUINTA.replace(day=3))
        self.assertIn("ritmo_abaixo", codigos(self.coletar()))

    def test_comeco_do_mes_nao_compara_ritmo(self):
        self.historico()
        self.gasto("3000", QUINTA.replace(day=2))
        ctx = self.coletar(QUINTA.replace(day=6))
        self.assertGreater(ctx.ritmo, 25)
        self.assertNotIn("ritmo_acima", codigos(ctx))

    def test_perto_da_media_nao_vira_gancho(self):
        self.historico()
        for dia in (2, 5, 8, 11):
            self.gasto("260", QUINTA.replace(day=dia))
        ctx = self.coletar()
        self.assertEqual(ctx.ritmo, 4)
        self.assertNotIn("ritmo_acima", codigos(ctx))

    def test_um_mes_so_de_historico_nao_tem_media(self):
        for dia in range(1, 12):
            self.gasto("100", date(2026, 9, dia))
        self.gasto("2000", QUINTA.replace(day=2))
        ctx = self.coletar()
        self.assertIsNone(ctx.media_mes)
        self.assertNotIn("ritmo_acima", codigos(ctx))


class CategoriaFaltandoTests(ComBanco):
    def _quintas(self, quantas, categoria="Alimentação"):
        for semana in range(1, quantas + 1):
            self.gasto("32", QUINTA - timedelta(weeks=semana), categoria=categoria)

    def test_padrao_forte_sem_lancamento_hoje(self):
        self.historico()
        self._quintas(3)
        ctx = self.coletar()
        self.assertEqual((ctx.categoria_faltando, ctx.vezes_faltando), ("Alimentação", 3))
        gancho = next(
            g for g in ganchos.candidatos(ctx, "noite") if g.codigo == "categoria_faltando"
        )
        self.assertEqual(gancho.fatos["semana"], "quinta")

    def test_ja_lancou_hoje(self):
        self.historico()
        self._quintas(4)
        self.gasto("30", QUINTA, categoria="Alimentação")
        self.assertIsNone(self.coletar().categoria_faltando)

    def test_padrao_fraco(self):
        self.historico()
        self._quintas(2)
        self.assertIsNone(self.coletar().categoria_faltando)

    def test_sem_semanas_de_historico(self):
        # Dez lançamentos, mas todos nas últimas três semanas.
        for dia in range(1, 11):
            self.gasto("20", QUINTA - timedelta(days=dia))
        self.assertIsNone(self.coletar().categoria_faltando)

    def test_padrao_de_outra_pessoa_nao_conta(self):
        self.historico()
        for semana in range(1, 5):
            self.gasto(
                "40",
                QUINTA - timedelta(weeks=semana),
                categoria="Delivery",
                autor=self.bia,
                compartilhada=True,
            )
        self.assertIsNone(self.coletar().categoria_faltando)


class SilencioTests(ComBanco):
    def test_dias_sem_lancar(self):
        self.historico()
        self.gasto("10", QUINTA - timedelta(days=3))
        ctx = self.coletar()
        self.assertEqual(ctx.dias_sem_lancar, 3)
        gancho = next(g for g in ganchos.candidatos(ctx, "noite") if g.codigo == "silencio")
        self.assertEqual(gancho.fatos["dias"], 3)

    def test_silencio_longo_passa_a_frente_da_epoca(self):
        self.historico(date(2026, 12, 21))
        self.gasto("10", date(2026, 12, 16))
        ctx = self.coletar(date(2026, 12, 21))
        self.assertEqual(ctx.dias_sem_lancar, 5)
        lista = codigos(ctx)
        self.assertLess(lista.index("silencio"), lista.index("epoca_natal"))

    def test_lancou_hoje_nao_tem_silencio(self):
        self.historico()
        self.gasto("10", QUINTA, criada=momento(QUINTA, 9))
        ctx = self.coletar()
        self.assertEqual(ctx.dias_sem_lancar, 0)
        self.assertNotIn("silencio", codigos(ctx))

    def test_previsto_do_recorrente_nao_conta_como_lancamento(self):
        self.historico()
        services.criar_recorrente(
            espaco=self.espaco, descricao="Aluguel", valor="1500", dia_do_mes=20, autor=self.ana
        )
        services.projetar_recorrentes(self.espaco, QUINTA)
        ctx = self.coletar()
        self.assertEqual(ctx.lancados_hoje, 0)


class DiaTests(ComBanco):
    def test_contagem_pela_data_em_que_digitou(self):
        self.gasto("30", QUINTA - timedelta(days=1), criada=momento(QUINTA, 9))
        self.gasto("20", QUINTA, criada=momento(QUINTA, 10))
        ctx = self.coletar()
        self.assertEqual(ctx.lancados_hoje, 2)
        self.assertEqual(ctx.gasto_hoje, Decimal("20"))

    def test_ultima_hora(self):
        self.gasto("20", QUINTA, criada=momento(QUINTA, 12, 0))
        self.assertTrue(self.coletar(hora=12).lancou_ultima_hora)
        self.assertFalse(self.coletar(hora=20).lancou_ultima_hora)


class MaiorCategoriaTests(ComBanco):
    def test_so_entre_as_variaveis(self):
        self.historico()
        self.gasto("1800", QUINTA.replace(day=5), categoria="Moradia")
        self.gasto("200", QUINTA.replace(day=6), categoria="Lazer")
        nome, total, percentual = self.coletar().maior_categoria
        self.assertEqual((nome, total, percentual), ("Lazer", Decimal("200.00"), 10))


class VisibilidadeTests(ComBanco):
    """O "só eu" da Bia nunca entra no lembrete da Ana; o rateio usa a fatia."""

    def test_so_eu_de_outra_pessoa_nao_influencia(self):
        self.historico()
        antes = self.coletar()
        self.gasto(
            "9999.99", QUINTA, categoria="Viagem secreta", autor=self.bia, descricao="Surpresa"
        )
        depois = self.coletar()
        self.assertEqual(dataclasses.replace(depois, agora=antes.agora), antes)
        mensagens = [
            textos.mensagem_telegram(ganchos.escolher_ganchos(depois, "noite"), depois, "noite"),
            " ".join(
                textos.mensagem_push(ganchos.escolher_ganchos(depois, "noite"), depois, "noite")
            ),
        ]
        for texto in mensagens:
            for proibido in ("Viagem", "9.999", "9999", "Surpresa"):
                self.assertNotIn(proibido, texto)

    def test_rateio_usa_a_fatia(self):
        self.gasto("300", QUINTA, autor=self.bia, compartilhada=True)
        ctx = self.coletar()
        self.assertEqual(ctx.gasto_hoje, Decimal("150.00"))
        self.assertEqual(ctx.gasto_mes, Decimal("150.00"))

    def test_compartilhado_de_outra_pessoa_hoje(self):
        self.gasto("80", QUINTA, categoria="Mercado", autor=self.bia, compartilhada=True)
        self.gasto("50", QUINTA, categoria="Lazer", autor=self.bia)  # só dela
        ctx = self.coletar()
        self.assertEqual(ctx.compartilhados_hoje, 1)
        self.assertEqual((ctx.quem_compartilhou, ctx.categoria_compartilhada), ("Bia", "Mercado"))
        self.assertIn("compartilhado", codigos(ctx))

    def test_limite_nao_ve_o_so_eu_de_outra_pessoa(self):
        Limite.objects.create(
            espaco=self.espaco, categoria=self.espaco.categorias.get(nome="Lazer"), valor=100
        )
        self.gasto("500", QUINTA, categoria="Lazer", autor=self.bia)
        self.assertEqual(self.coletar().limites, ())


class LimiteTests(ComBanco):
    def setUp(self):
        super().setUp()
        self.historico()
        self.mercado = self.espaco.categorias.get(nome="Mercado")
        self.limite = Limite.objects.create(espaco=self.espaco, categoria=self.mercado, valor=500)

    def test_perto(self):
        self.gasto("450", QUINTA)
        ctx = self.coletar()
        (visto,) = ctx.limites
        self.assertEqual((visto.nome, visto.percentual, visto.estourado), ("Mercado", 90, False))
        gancho = ganchos.escolher_ganchos(ctx, "almoco")[0]
        self.assertEqual((gancho.codigo, gancho.prioridade), ("limite_perto", 90))

    def test_estourado(self):
        self.gasto("650", QUINTA)
        self.assertEqual(
            ganchos.escolher_ganchos(self.coletar(), "almoco")[0].codigo, "limite_estourado"
        )

    def test_bate_com_o_consumo_do_painel(self):
        self.gasto("300", QUINTA, autor=self.bia, compartilhada=True)
        self.gasto("320", QUINTA)
        self.gasto("999", QUINTA, autor=self.bia)  # só dela
        temporario = Limite.objects.create(
            espaco=self.espaco,
            categoria=self.mercado,
            valor=400,
            inicio=QUINTA - timedelta(days=40),
            fim=QUINTA + timedelta(days=5),
        )
        ctx = self.coletar()
        por_valor = {v.valor: v.gasto for v in ctx.limites}
        for limite in (self.limite, temporario):
            painel = services.consumo_do_limite(limite, QUINTA, usuario=self.ana)
            self.assertEqual(por_valor[limite.valor], painel["gasto"])

    def test_alerta_de_hoje_vira_referencia_leve(self):
        self.gasto("450", QUINTA)
        Alerta.objects.create(
            espaco=self.espaco,
            tipo=Alerta.Tipo.LIMITE_PROXIMO,
            chave=f"limite:{self.limite.pk}:{self.ana.pk}",
            referencia="2026-10",
        )
        Alerta.objects.update(enviado_em=momento(QUINTA, 11))
        gancho = ganchos.escolher_ganchos(self.coletar(), "noite")[0]
        self.assertEqual((gancho.codigo, gancho.prioridade), ("limite_leve", 90))

    def test_alerta_de_outro_dia_desce_de_prioridade(self):
        self.gasto("450", QUINTA)
        Alerta.objects.create(
            espaco=self.espaco,
            tipo=Alerta.Tipo.LIMITE_PROXIMO,
            chave=f"limite:{self.limite.pk}:{self.ana.pk}",
            referencia="2026-10",
        )
        Alerta.objects.update(enviado_em=momento(QUINTA - timedelta(days=2), 11))
        gancho = next(
            g for g in ganchos.candidatos(self.coletar(), "noite") if "limite" in g.codigo
        )
        self.assertEqual((gancho.codigo, gancho.prioridade), ("limite_perto", 52))

    def test_alerta_adiado_nao_conta_como_avisado(self):
        self.gasto("450", QUINTA)
        Alerta.objects.create(
            espaco=self.espaco,
            tipo=Alerta.Tipo.LIMITE_PROXIMO,
            chave=f"limite:{self.limite.pk}:{self.ana.pk}",
            referencia="2026-10",
            adiado=True,
        )
        self.assertEqual(
            ganchos.escolher_ganchos(self.coletar(), "noite")[0].codigo, "limite_perto"
        )


class PendenciasTests(ComBanco):
    def test_conta_vencendo_so_a_noite(self):
        self.historico()
        self.gasto("120", QUINTA, categoria="Contas de casa", descricao="Luz", pago=False)
        ctx = self.coletar()
        self.assertEqual(ctx.contas, (ContaPendente("Luz", "Contas de casa", "hoje"),))
        self.assertEqual(ganchos.escolher_ganchos(ctx, "noite")[0].codigo, "conta")
        self.assertNotIn("conta", codigos(ctx, "almoco"))

    def test_conta_paga_some(self):
        self.historico()
        self.gasto("120", QUINTA + timedelta(days=1), categoria="Contas de casa", pago=True)
        self.assertEqual(self.coletar().contas, ())

    def test_conta_so_eu_de_outra_pessoa_nao_aparece(self):
        self.gasto("120", QUINTA, autor=self.bia, pago=False, descricao="Psicóloga")
        self.assertEqual(self.coletar().contas, ())

    def _salario(self):
        services.criar_recorrente(
            espaco=self.espaco,
            descricao="Salário",
            valor="5000",
            dia_do_mes=QUINTA.day,
            tipo=TipoTransacao.RECEITA,
            autor=self.ana,
        )
        Transacao.objects.all().delete()
        from carteira.models import Recorrente

        Recorrente.objects.update(inicio=QUINTA.replace(day=1))
        services.projetar_recorrentes(self.espaco, QUINTA)
        return Transacao.objects.get(tipo=TipoTransacao.RECEITA, data=QUINTA)

    def test_dia_de_salario(self):
        self._salario()
        ctx = self.coletar()
        self.assertEqual(ctx.ganho_hoje, Ganho("Salário", Decimal("5000.00"), recebido=False))
        self.assertIn("salario_previsto", codigos(ctx))

    def test_salario_recebido(self):
        prevista = self._salario()
        Transacao.objects.filter(pk=prevista.pk).update(pago=True, prevista=False)
        self.assertIn("salario_recebido", codigos(self.coletar()))

    def test_receita_avulsa_nao_e_salario(self):
        self.gasto("80", QUINTA, tipo=TipoTransacao.RECEITA, categoria="Reembolso")
        self.assertIsNone(self.coletar().ganho_hoje)


class CalendarioNoContextoTests(ComBanco):
    def test_feriado_vespera_epoca(self):
        self.assertIn("vespera", codigos(self.coletar(date(2026, 12, 24))))
        self.assertIn("feriado", codigos(self.coletar(date(2026, 12, 25))))
        self.assertIn("epoca_natal", codigos(self.coletar(date(2026, 12, 21))))
        self.assertIn("semana_segunda", codigos(self.coletar(date(2026, 12, 21))))

    def test_fim_de_mes_com_e_sem_projecao(self):
        ctx = self.coletar(date(2026, 10, 29))
        gancho = next(g for g in ganchos.candidatos(ctx, "noite") if g.codigo == "fim_de_mes")
        self.assertEqual(gancho.tabela, "fim_de_mes")
        self.assertEqual(gancho.fatos["fim"], "Faltam 2 dias pro mês acabar")

        self.historico(date(2026, 10, 29))
        self.gasto("2900", date(2026, 10, 3))
        ctx = self.coletar(date(2026, 10, 29))
        gancho = next(g for g in ganchos.candidatos(ctx, "noite") if g.codigo == "fim_de_mes")
        self.assertEqual(gancho.tabela, "fim_de_mes_projecao")
        self.assertEqual(gancho.valores["projecao"], Decimal("3100.00"))

    def test_ultimo_dia(self):
        gancho = next(
            g
            for g in ganchos.candidatos(self.coletar(date(2026, 10, 31)), "noite")
            if g.codigo == "fim_de_mes"
        )
        self.assertEqual(gancho.fatos["fim"], "Hoje é o último dia do mês")

    def test_inicio_de_mes_lembra_o_anterior(self):
        self.historico(date(2026, 11, 3))
        ctx = self.coletar(date(2026, 11, 3))
        gancho = next(g for g in ganchos.candidatos(ctx, "noite") if g.codigo == "inicio_de_mes")
        self.assertEqual(gancho.tabela, "inicio_de_mes_passado")
        self.assertEqual(gancho.valores["passado"], Decimal("1000"))
        self.assertEqual(gancho.fatos["anterior"], "outubro")


# -- escolha, com Contexto montado à mão --------------------------------------


def ctx_puro(**campos) -> Contexto:
    base = {"usuario_id": 7, "agora": momento(QUINTA), "novato": False, "total_lancamentos": 50}
    return Contexto(**{**base, **campos})


CHEIO = {
    "contas": (ContaPendente("Luz", "Contas de casa", "hoje"),),
    "limites": (LimiteVisto("Mercado", Decimal("500"), Decimal("620"), 124, True),),
    "ganho_hoje": Ganho("Salário", Decimal("5000"), recebido=False),
    "categoria_faltando": "Alimentação",
    "vezes_faltando": 4,
    "gasto_mes": Decimal("1500"),
    "media_mes": Decimal("1000"),
    "dias_sem_lancar": 3,
    "compartilhados_hoje": 2,
    "quem_compartilhou": "Bia",
    "categoria_compartilhada": "Mercado",
}


class PrioridadeTests(SimpleTestCase):
    def test_ordem(self):
        # 2026-12-24: véspera de Natal, quinta-feira.
        ctx = ctx_puro(agora=momento(date(2026, 12, 24)), **CHEIO)
        self.assertEqual(
            codigos(ctx),
            [
                "conta",
                "limite_estourado",
                "salario_previsto",
                "categoria_faltando",
                "ritmo_acima",
                "vespera",
                "compartilhado",
                "silencio",
                "generico",
            ],
        )

    def test_fim_de_mes_acima_de_feriado_e_abaixo_de_ritmo(self):
        # 2026-12-30: fim de mês e época de réveillon.
        ctx = ctx_puro(
            agora=momento(date(2026, 12, 30)), gasto_mes=Decimal("1500"), media_mes=Decimal("1000")
        )
        lista = codigos(ctx)
        self.assertLess(lista.index("ritmo_acima"), lista.index("fim_de_mes"))
        self.assertLess(lista.index("fim_de_mes"), lista.index("epoca_reveillon"))

    def test_no_almoco_conta_nao_abre(self):
        ctx = ctx_puro(**CHEIO)
        self.assertEqual(ganchos.escolher_ganchos(ctx, "almoco")[0].codigo, "limite_estourado")

    def test_complemento_de_outro_eixo(self):
        ctx = ctx_puro(**{**CHEIO, "contas": ()})
        principal, extra = ganchos.escolher_ganchos(ctx, "noite")
        self.assertEqual(principal.codigo, "limite_estourado")
        self.assertNotEqual(extra.eixo, principal.eixo)
        self.assertEqual(extra.codigo, "compartilhado")

    def test_maximo_dois(self):
        self.assertLessEqual(len(ganchos.escolher_ganchos(ctx_puro(**CHEIO), "noite")), 2)


class AntiRepeticaoTests(SimpleTestCase):
    def test_nao_repete_o_principal(self):
        ctx = ctx_puro(**CHEIO, ultimos_ganchos=("conta",))
        self.assertEqual(ganchos.escolher_ganchos(ctx, "noite")[0].codigo, "limite_estourado")

    def test_usado_ha_pouco_fica_cansado(self):
        # Abriu o penúltimo envio: vai para depois até do genérico.
        ctx = ctx_puro(limites=CHEIO["limites"], ultimos_ganchos=("silencio", "limite_estourado"))
        self.assertEqual(ganchos.escolher_ganchos(ctx, "noite")[0].codigo, "generico")

    def test_conta_tem_prazo_e_nao_cansa(self):
        ctx = ctx_puro(**CHEIO, ultimos_ganchos=("silencio", "conta"))
        self.assertEqual(ganchos.escolher_ganchos(ctx, "noite")[0].codigo, "conta")

    def test_limite_estourado_nao_domina_o_mes(self):
        """Simula um mês de envios com o mesmo limite estourado o tempo todo."""
        ultimos: tuple[str, ...] = ()
        abertos = []
        for i in range(30):
            ctx = ctx_puro(
                agora=momento(date(2026, 10, 1) + timedelta(days=i)),
                limites=CHEIO["limites"],
                ultimos_ganchos=ultimos,
            )
            for periodo in textos.PERIODOS:
                codigo = ganchos.escolher_ganchos(ctx, periodo)[0].codigo
                abertos.append(codigo)
                ultimos = (codigo, *ultimos)[: tasks.MEMORIA_GANCHOS]
                ctx = dataclasses.replace(ctx, ultimos_ganchos=ultimos)
        self.assertLessEqual(abertos.count("limite_estourado"), len(abertos) // 4)
        self.assertGreater(abertos.count("limite_estourado"), 0)

    def test_generico_pode_repetir(self):
        ctx = ctx_puro(ultimos_ganchos=("generico",))
        self.assertEqual(ganchos.escolher_ganchos(ctx, "noite")[0].codigo, "generico")


# -- texto e privacidade -------------------------------------------------------

DINHEIRO = re.compile(r"R\$|\d+,\d{2}")


class PrivacidadeDoTextoTests(SimpleTestCase):
    def setUp(self):
        self.ctx = ctx_puro(
            limites=(LimiteVisto("Mercado", Decimal("1000"), Decimal("1234.56"), 123, True),)
        )
        self.escolha = ganchos.escolher_ganchos(self.ctx, "almoco")
        self.assertEqual(self.escolha[0].codigo, "limite_estourado")

    def test_push_discreto_sem_valor(self):
        titulo, corpo = textos.mensagem_push(self.escolha, self.ctx, "almoco")
        texto = f"{titulo} {corpo}"
        self.assertNotRegex(texto, DINHEIRO)
        for proibido in ("1234", "1.234", "1000", "1.000"):
            self.assertNotIn(proibido, texto)
        self.assertIn("Mercado", texto)
        self.assertIn("123%", texto)

    def test_push_com_valores_ligado(self):
        ctx = dataclasses.replace(self.ctx, mostrar_valores=True)
        _, corpo = textos.mensagem_push(self.escolha, ctx, "almoco")
        self.assertIn("R$ 1.234,56", corpo)

    def test_telegram_tem_valor(self):
        texto = textos.mensagem_telegram(self.escolha, self.ctx, "almoco")
        self.assertIn("R$", texto)
        self.assertIn("Mercado", texto)

    def test_conta_no_push_nao_mostra_a_descricao(self):
        ctx = ctx_puro(contas=(ContaPendente("Psicóloga", "Saúde", "amanhã"),))
        escolha = ganchos.escolher_ganchos(ctx, "noite")
        self.assertNotIn("Psicóloga", " ".join(textos.mensagem_push(escolha, ctx, "noite")))
        self.assertIn("Psicóloga", textos.mensagem_telegram(escolha, ctx, "noite"))

    def test_compartilhado_no_push_nao_mostra_o_nome(self):
        ctx = ctx_puro(
            compartilhados_hoje=1, quem_compartilhou="Bia", categoria_compartilhada="Mercado"
        )
        escolha = [g for g in ganchos.candidatos(ctx, "noite") if g.codigo == "compartilhado"]
        self.assertNotIn("Bia", " ".join(textos.mensagem_push(escolha, ctx, "noite")))


def _pior_gancho(tabela: str) -> Gancho:
    """O gancho da tabela com os campos no tamanho máximo que podem ter."""
    fatos = {
        "cat": "Categoria com nome bem comprido demais",
        "desc": "Descrição comprida de um lançamento qualquer",
        "alvo": "a conta de " + textos.curto("Categoria com nome bem comprido"),
        "quem": "Maria Eduarda Albuquerque",
        "quando": "amanhã",
        "pct": 999,
        "n": 99,
        "dias": 99,
        "dia": 31,
        "vezes": 4,
        "freq": "em 3 das últimas 4",
        "lancs": "99 lançamentos",
        "coisas": "99 coisas",
        "gastos": "99 gastos",
        "semana": "segunda",
        "Toda": "Toda",
        "Nas": "Nas",
        "fim": "Faltam 3 dias pro mês acabar",
        "mes": "fevereiro",
        "Mes": "Fevereiro",
        "anterior": "fevereiro",
        "Anterior": "Fevereiro",
        "feriado": "Confraternização Universal",
    }
    caro = Decimal("99999.99")
    valores = dict.fromkeys(
        ("valor", "gasto", "teto", "restante", "media", "projecao", "passado"), caro
    )
    return Gancho(
        tabela.removesuffix("_projecao").removesuffix("_passado"),
        1,
        "dia",
        fatos,
        valores,
        quanto=caro,
        rotulo_quanto="fevereiro",
        texto=tabela,
    )


class FrasesTests(SimpleTestCase):
    def test_tres_frases_por_gancho_e_canal(self):
        for nome, tabela in {**frases.TELEGRAM, **frases.PUSH, **frases.COMPLEMENTO}.items():
            with self.subTest(nome=nome):
                self.assertGreaterEqual(len(tabela), 3)
        for nome in frases.TELEGRAM:
            with self.subTest(nome=nome):
                self.assertTrue(nome in frases.PUSH or nome.rsplit("_", 1)[0] in frases.PUSH)

    def test_push_cabe_na_bandeja_no_pior_caso(self):
        convites = set(frases.CONVITE_PUSH).union(*frases.CONVITE_PUSH_ESPECIAL.values())
        for nome, tabela in frases.PUSH.items():
            gancho = _pior_gancho(nome)
            for mostrar in (False, True):
                campos = textos._campos_push(gancho, mostrar)
                for frase in tabela:
                    for convite in convites:
                        corpo = f"{frase.format(**campos)} {convite}"
                        with self.subTest(frase=frase, convite=convite):
                            self.assertLessEqual(len(corpo), textos.LIMITE_CORPO, corpo)

    def test_push_nunca_usa_campo_de_dinheiro(self):
        for nome, tabela in frases.PUSH.items():
            campos = textos._campos_push(_pior_gancho(nome), mostrar_valores=False)
            for frase in tabela:
                with self.subTest(frase=frase):
                    texto = frase.format(**campos)  # KeyError se pedir {valor} & cia.
                    self.assertNotRegex(texto, DINHEIRO)

    def test_titulos_cabem(self):
        for nome, titulos in frases.TITULO.items():
            campos = textos._campos_push(_pior_gancho(nome), False)
            for titulo in titulos:
                with self.subTest(titulo=titulo):
                    self.assertLessEqual(len(titulo.format(**campos)), textos.LIMITE_TITULO)

    def test_telegram_formata_e_e_texto_puro(self):
        for tabelas in (frases.TELEGRAM, frases.COMPLEMENTO):
            for nome, tabela in tabelas.items():
                campos = textos._campos_telegram(_pior_gancho(nome))
                for frase in tabela:
                    with self.subTest(frase=frase):
                        texto = frase.format(**campos)
                        self.assertNotRegex(texto, r"[*_`\[]")

    def test_toda_mensagem_termina_convidando(self):
        convites_tg = set(frases.CONVITE_TELEGRAM).union(*frases.CONVITE_TELEGRAM_ESPECIAL.values())
        convites_push = set(frases.CONVITE_PUSH).union(*frases.CONVITE_PUSH_ESPECIAL.values())
        dias = [QUINTA + timedelta(days=i) for i in range(80)]
        for dia in dias:
            ctx = ctx_puro(agora=momento(dia), **CHEIO)
            for periodo in textos.PERIODOS:
                escolha = ganchos.escolher_ganchos(ctx, periodo)
                tg = textos.mensagem_telegram(escolha, ctx, periodo)
                _, corpo = textos.mensagem_push(escolha, ctx, periodo)
                with self.subTest(dia=dia, periodo=periodo):
                    self.assertTrue(any(tg.endswith(c) for c in convites_tg), tg)
                    self.assertTrue(any(corpo.endswith(c) for c in convites_push), corpo)

    def test_plural_certo(self):
        um = ctx_puro(lancados_hoje=1)
        tres = ctx_puro(lancados_hoje=3)
        for dia in range(6):
            for ctx in (um, tres):
                ctx = dataclasses.replace(ctx, agora=momento(QUINTA + timedelta(days=dia)))
                escolha = [ganchos._generico(ctx, "noite")]
                texto = textos.mensagem_telegram(escolha, ctx, "noite")
                texto += " ".join(textos.mensagem_push(escolha, ctx, "noite"))
                self.assertNotIn("(s)", texto)
                self.assertNotIn("1 lançamentos", texto)
                self.assertNotIn("3 lançamento ", texto)

    def test_rotacao_deterministica_e_variada(self):
        ctx = ctx_puro()
        escolha = ganchos.escolher_ganchos(ctx, "noite")
        dias = [
            dataclasses.replace(ctx, agora=momento(QUINTA + timedelta(days=i))) for i in range(6)
        ]
        primeira = [textos.mensagem_telegram(escolha, c, "noite") for c in dias]
        self.assertEqual(primeira, [textos.mensagem_telegram(escolha, c, "noite") for c in dias])
        self.assertGreater(len(set(primeira)), 3)

    def test_mito_vem_depois_do_dado(self):
        ctx = ctx_puro(limites=CHEIO["limites"])
        for i in range(12):
            dia = dataclasses.replace(ctx, agora=momento(QUINTA + timedelta(days=i)))
            texto = textos.mensagem_telegram(ganchos.escolher_ganchos(dia, "noite"), dia, "noite")
            for mito in frases.MITOS_ESPECIAIS["limite_estourado"]:
                if mito in texto:
                    self.assertLess(texto.index("Mercado"), texto.index(mito))


# -- a task, de ponta a ponta --------------------------------------------------


@com_vapid
class TaskContextualTests(ComBanco):
    def setUp(self):
        super().setUp()
        self.canal = FakeCanal()
        mock.patch("bot.envio.obter_canal", return_value=self.canal).start()
        self.webpush = mock.patch("push.envio.webpush").start()
        self.addCleanup(mock.patch.stopall)
        conectar_telegram(self.ana)
        inscrever(self.ana)
        PreferenciaLembrete.objects.create(usuario=self.ana, canal=Canal.AMBOS)
        self.historico(timezone.localdate())

    def _push(self):
        return json.loads(self.webpush.call_args.kwargs["data"])

    def test_pula_o_almoco_se_lancou_na_ultima_hora(self):
        self.gasto("20", timezone.localdate(), criada=timezone.now() - timedelta(minutes=20))
        with self.assertLogs("push.tasks", "INFO") as logs:
            self.assertEqual(tasks.lembrar_gastos("almoco"), 0)
        self.assertIn("pulado", logs.output[0])
        self.assertEqual(self.canal.enviadas, [])
        self.webpush.assert_not_called()
        # À noite sai normalmente.
        self.assertEqual(tasks.lembrar_gastos("noite"), 1)

    def test_grava_o_gancho_e_nao_repete(self):
        mercado = self.espaco.categorias.get(nome="Mercado")
        Limite.objects.create(espaco=self.espaco, categoria=mercado, valor=100)
        self.gasto("95", timezone.localdate(), criada=timezone.now() - timedelta(hours=5))
        tasks.lembrar_gastos("almoco")
        self.assertEqual(PreferenciaLembrete.de(self.ana).ultimos_ganchos, ["limite_perto"])
        self.assertIn("Mercado", self.canal.ultimo_texto)

        tasks.lembrar_gastos("noite")
        ultimos = PreferenciaLembrete.de(self.ana).ultimos_ganchos
        self.assertEqual(len(ultimos), 2)
        self.assertNotEqual(ultimos[0], "limite_perto")

    def test_push_discreto_e_com_valores(self):
        mercado = self.espaco.categorias.get(nome="Mercado")
        Limite.objects.create(espaco=self.espaco, categoria=mercado, valor=1000)
        self.gasto("1234.56", timezone.localdate(), criada=timezone.now() - timedelta(hours=5))

        tasks.lembrar_gastos("almoco")
        push = json.dumps(self._push(), ensure_ascii=False)
        self.assertNotIn("R$", push)
        self.assertNotIn("1.234", push)
        self.assertIn("R$ 1.234,56", self.canal.ultimo_texto)

        PreferenciaLembrete.objects.filter(usuario=self.ana).update(
            mostrar_valores=True, ultimos_ganchos=[]
        )
        tasks.lembrar_gastos("noite")
        self.assertIn("R$ 1.234,56", self._push()["body"])

    def test_nao_entregue_nao_grava_gancho(self):
        self.canal.bloquear = True
        self.webpush.side_effect = requests.ConnectionError("fora do ar")
        with self.assertLogs("push", "WARNING"):
            tasks.lembrar_gastos("noite")
        self.assertEqual(PreferenciaLembrete.de(self.ana).ultimos_ganchos, [])


class ConsultasTests(ComBanco):
    """Número FIXO de consultas por pessoa, cresça o histórico o quanto crescer."""

    def _preparar(self, por_mes):
        self.historico(por_mes=por_mes)
        mercado = self.espaco.categorias.get(nome="Mercado")
        Limite.objects.create(espaco=self.espaco, categoria=mercado, valor=100)
        Limite.objects.create(espaco=self.espaco, categoria=None, valor=50, rotulo="Geral")
        self.gasto("300", QUINTA, autor=self.bia, compartilhada=True)
        self.gasto("90", QUINTA, pago=False)

    def _contar(self):
        with CaptureQueriesContext(connection) as consultas:
            ctx = self.coletar()
            ganchos.escolher_ganchos(ctx, "noite")
        return len(consultas)

    def test_coletar_em_numero_fixo(self):
        self._preparar(por_mes=2)
        poucas = self._contar()
        for dia in range(1, 29):
            for para_tras in (1, 2, 3):
                self.gasto("7", date(2026, 10 - para_tras, dia), categoria="Delivery")
        self.assertLessEqual(poucas, contexto.MAX_CONSULTAS)
        self.assertEqual(self._contar(), poucas)

    def test_com_django_assert(self):
        self._preparar(por_mes=4)
        with self.assertNumQueries(contexto.MAX_CONSULTAS):
            self.coletar()


class ExemploRepetidoTests(SimpleTestCase):
    """A dica do novato já traz “almoço 32”: o fecho não pode trazer outro
    exemplo entre aspas na mesma mensagem (visto em produção, 21/12/2026)."""

    def test_no_maximo_um_exemplo_por_mensagem(self):
        base = ctx_puro(novato=True, total_lancamentos=5)
        for dia in range(60):
            ctx = dataclasses.replace(base, agora=momento(QUINTA + timedelta(days=dia)))
            for periodo in textos.PERIODOS:
                texto = textos.mensagem_telegram(
                    ganchos.escolher_ganchos(ctx, periodo), ctx, periodo
                )
                with self.subTest(dia=dia, periodo=periodo):
                    self.assertLessEqual(texto.count("\u201calmoço 32"), 1, texto)
