"""Mostra o que o lembrete diria a uma pessoa, sem enviar e sem gravar nada.

    python manage.py prever_lembretes --usuario ana --data 2026-12-28 --periodo noite

Imprime o contexto coletado, os ganchos candidatos com a prioridade de cada
um, a escolha (com o anti-repetição de verdade, lido da preferência) e os
textos finais do push e do Telegram. Só leitura: nem o anti-repetição é
atualizado, então dá para rodar quantas vezes quiser contra o banco real.
"""

from __future__ import annotations

import dataclasses
from datetime import date, datetime, time

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from push import contexto, ganchos, textos


def _horario(periodo: str) -> time:
    """O horário em que o beat dispara o lembrete deste período."""
    horarios = {
        textos.ALMOCO: settings.LEMBRETE_GASTOS_ALMOCO,
        textos.NOITE: settings.LEMBRETE_GASTOS_NOITE,
    }
    hora, minuto = horarios[periodo].strip().split(":")
    return time(int(hora), int(minuto))


class Command(BaseCommand):
    help = "Prevê o lembrete de gastos de uma pessoa (não envia nem grava nada)."

    def add_arguments(self, parser):
        parser.add_argument("--usuario", required=True, help="id ou username")
        parser.add_argument("--data", help="AAAA-MM-DD (padrão: hoje)")
        parser.add_argument("--periodo", choices=textos.PERIODOS, help="padrão: os dois")

    def handle(self, *args, **opcoes):
        usuario = self._usuario(opcoes["usuario"])
        try:
            dia = date.fromisoformat(opcoes["data"]) if opcoes["data"] else timezone.localdate()
        except ValueError as exc:
            raise CommandError("Data no formato AAAA-MM-DD.") from exc

        for periodo in [opcoes["periodo"]] if opcoes["periodo"] else textos.PERIODOS:
            agora = timezone.make_aware(datetime.combine(dia, _horario(periodo)))
            self._prever(usuario, agora, periodo)

    def _usuario(self, alvo: str):
        modelo = get_user_model()
        filtro = {"pk": int(alvo)} if alvo.isdigit() else {"username": alvo}
        usuario = modelo.objects.filter(**filtro).first()
        if usuario is None:
            raise CommandError(f"Usuário {alvo!r} não encontrado.")
        return usuario

    def _prever(self, usuario, agora, periodo: str) -> None:
        ctx = contexto.coletar(usuario, agora)
        escrever = self.stdout.write
        escrever(self.style.MIGRATE_HEADING(f"== {usuario} · {agora:%Y-%m-%d %H:%M} · {periodo}"))
        escrever("Contexto:")
        for campo in dataclasses.fields(ctx):
            escrever(f"  {campo.name}: {getattr(ctx, campo.name)!r}")
        for nome in ("feriado", "vespera", "epoca", "ritmo", "projecao", "dias_restantes"):
            escrever(f"  {nome}: {getattr(ctx, nome)!r}")

        if periodo == textos.ALMOCO and ctx.lancou_ultima_hora:
            escrever(
                self.style.WARNING("Lançou na última hora: o lembrete do almoço seria PULADO.")
            )

        escrever("Candidatos:")
        for gancho in ganchos.candidatos(ctx, periodo):
            marca = " (só complemento)" if gancho.so_complemento else ""
            escrever(f"  {gancho.prioridade:>3} {gancho.codigo} [{gancho.eixo}]{marca}")

        escolha = ganchos.escolher_ganchos(ctx, periodo)
        escrever("Escolha: " + " + ".join(g.codigo for g in escolha))
        titulo, corpo = textos.mensagem_push(escolha, ctx, periodo)
        escrever(f"Push ({'com' if ctx.mostrar_valores else 'sem'} valores):")
        escrever(f"  {titulo}")
        escrever(f"  {corpo}")
        if not ctx.mostrar_valores:
            com_valores = dataclasses.replace(ctx, mostrar_valores=True)
            escrever(
                f"Push (se ligar valores): {textos.mensagem_push(escolha, com_valores, periodo)[1]}"
            )
        escrever("Telegram:")
        escrever(f"  {textos.mensagem_telegram(escolha, ctx, periodo)}")
        escrever("")
