"""O comando `prever_lembretes`: mostra tudo e não grava nada."""

from __future__ import annotations

from io import StringIO

from django.core.management import CommandError, call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext

from .models import PreferenciaLembrete
from .testing import QUINTA, ComBanco


class PreverLembretesTests(ComBanco):
    def test_mostra_e_nao_grava(self):
        self.historico()
        self.gasto("90", QUINTA, pago=False, descricao="Luz", categoria="Contas de casa")
        PreferenciaLembrete.objects.create(usuario=self.ana, ultimos_ganchos=["silencio"])
        saida = StringIO()
        with CaptureQueriesContext(connection) as consultas:
            call_command(
                "prever_lembretes", "--usuario", "ana", "--data", "2026-10-15", stdout=saida
            )
        escritas = [
            q["sql"]
            for q in consultas
            if q["sql"].split()[0].upper() in {"INSERT", "UPDATE", "DELETE"}
        ]
        self.assertEqual(escritas, [])
        self.assertEqual(PreferenciaLembrete.de(self.ana).ultimos_ganchos, ["silencio"])
        texto = saida.getvalue()
        for trecho in (
            "Contexto:",
            "Candidatos:",
            "100 conta",
            "Escolha: conta",
            "Push",
            "Telegram:",
        ):
            self.assertIn(trecho, texto)
        self.assertIn("almoco", texto)
        self.assertIn("noite", texto)

    def test_por_id_e_periodo(self):
        saida = StringIO()
        call_command(
            "prever_lembretes", "--usuario", str(self.ana.pk), "--periodo", "almoco", stdout=saida
        )
        self.assertIn("almoco", saida.getvalue())
        self.assertNotIn("· noite", saida.getvalue())

    def test_erros(self):
        with self.assertRaises(CommandError):
            call_command("prever_lembretes", "--usuario", "ninguem", stdout=StringIO())
        with self.assertRaises(CommandError):
            call_command(
                "prever_lembretes", "--usuario", "ana", "--data", "15/10", stdout=StringIO()
            )
