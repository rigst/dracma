"""Criação de convites: o command `criar_convite` e a tela do admin."""

from __future__ import annotations

from io import StringIO

from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Usuario
from convites.models import Convite

SENHA = "Uma-senha-boa-2026"


@override_settings(TELEGRAM_BOT_USERNAME="dracma_bot", TELEGRAM_SIGNUP_ENABLED=True)
class CriarConviteCommandTest(TestCase):
    def test_imprime_o_link_e_grava_o_convite(self):
        saida = StringIO()
        call_command(
            "criar_convite", "--nota", "pra Ana", "--usos", "3", "--dias", "7", stdout=saida
        )

        convite = Convite.objects.get()
        self.assertEqual(saida.getvalue().strip(), convite.link())
        self.assertEqual(convite.nota, "pra Ana")
        self.assertEqual(convite.usos_maximos, 3)
        self.assertAlmostEqual(
            (convite.expira_em - timezone.now()).total_seconds(), 7 * 86400, delta=60
        )

    def test_sem_dias_nao_expira(self):
        call_command("criar_convite", stdout=StringIO())
        convite = Convite.objects.get()
        self.assertIsNone(convite.expira_em)
        self.assertEqual(convite.usos_maximos, 1)

    def test_usos_invalido(self):
        with self.assertRaises(CommandError):
            call_command("criar_convite", "--usos", "0", stdout=StringIO())

    @override_settings(TELEGRAM_BOT_USERNAME="")
    def test_sem_username_do_bot(self):
        with self.assertRaises(CommandError):
            call_command("criar_convite", stdout=StringIO())
        self.assertFalse(Convite.objects.exists())

    @override_settings(TELEGRAM_SIGNUP_ENABLED=False)
    def test_avisa_quando_a_flag_esta_desligada(self):
        erro = StringIO()
        call_command("criar_convite", stdout=StringIO(), stderr=erro)
        self.assertIn("TELEGRAM_SIGNUP_ENABLED", erro.getvalue())


class AdminConviteTest(TestCase):
    @override_settings(TELEGRAM_BOT_USERNAME="dracma_bot")
    def test_admin_mostra_link_e_qr(self):
        admin = Usuario.objects.create_superuser("adm", "adm@exemplo.com", SENHA)
        self.client.force_login(admin)
        convite = Convite.objects.create(nota="pra Ana")
        resposta = self.client.get(reverse("admin:convites_convite_change", args=[convite.pk]))
        self.assertContains(resposta, convite.link())
        self.assertContains(resposta, "<svg")

    def test_admin_grava_quem_criou(self):
        admin = Usuario.objects.create_superuser("adm", "adm@exemplo.com", SENHA)
        self.client.force_login(admin)
        self.client.post(
            reverse("admin:convites_convite_add"),
            {"nota": "pra Bia", "usos_maximos": 2, "ativo": "on"},
        )
        self.assertEqual(Convite.objects.get().criado_por, admin)
