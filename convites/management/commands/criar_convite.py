"""Gera um convite de cadastro pelo Telegram e imprime o link."""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from convites.models import Convite


class Command(BaseCommand):
    help = "Cria um convite de cadastro pelo Telegram e imprime o link t.me."

    def add_arguments(self, parser):
        parser.add_argument("--nota", default="", help='Lembrete livre, ex.: "pra Ana".')
        parser.add_argument("--usos", type=int, default=1, help="Quantas contas o link cria.")
        parser.add_argument("--dias", type=int, default=None, help="Validade em dias.")

    def handle(self, *args, nota, usos, dias, **options):
        if usos < 1:
            raise CommandError("--usos precisa ser pelo menos 1.")
        if dias is not None and dias < 1:
            raise CommandError("--dias precisa ser pelo menos 1.")
        if not (settings.TELEGRAM_BOT_USERNAME or "").strip().lstrip("@"):
            raise CommandError("TELEGRAM_BOT_USERNAME vazio: sem ele não há link para montar.")

        convite = Convite.objects.create(
            nota=nota[:120],
            usos_maximos=usos,
            expira_em=timezone.now() + timedelta(days=dias) if dias else None,
        )
        if not settings.TELEGRAM_SIGNUP_ENABLED:
            self.stderr.write(
                "Atenção: TELEGRAM_SIGNUP_ENABLED está desligado; o link não abre nada."
            )
        self.stdout.write(convite.link())
