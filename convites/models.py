"""Convite de cadastro pelo Telegram e o link mágico de entrada no portal.

O cadastro pelo Telegram é uma porta FECHADA: toda conta nova gasta crédito da
API da Anthropic, então só entra quem recebeu um link de convite de alguém. O
link carrega o token no payload do `/start`, e o bot cuida do resto (termos,
conta, espaço) sem a pessoa precisar passar pelo site.
"""

from __future__ import annotations

import hashlib
import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone

# Prefixo do payload do `/start` que distingue convite de pareamento. O token
# de pareamento sai do `token_urlsafe` e também pode começar com "c_" (uma vez
# em 4 mil), por isso o fluxo confere o pareamento antes de tratar como convite.
PREFIXO_PAYLOAD = "c_"

# O Telegram aceita até 64 caracteres no payload do `/start`, só [A-Za-z0-9_-].
LIMITE_PAYLOAD = 64

# Onde as contas nascidas no Telegram guardam um e-mail que não existe. O campo
# é único no modelo de usuário, então vazio colidiria na segunda conta; `.invalid`
# é o domínio reservado (RFC 2606) que garante que nada sai para lá.
DOMINIO_SEM_EMAIL = "telegram.invalid"


def gerar_token_convite() -> str:
    """32 caracteres de [A-Za-z0-9_-]: com o prefixo, cabe folgado nos 64."""
    return secrets.token_urlsafe(24)


def resumo_token(token: str) -> str:
    """O que o banco guarda do link mágico: o hash, nunca o token."""
    return hashlib.sha256(token.encode()).hexdigest()


class Convite(models.Model):
    """Link que abre o cadastro pelo Telegram, para N pessoas."""

    token = models.CharField("token", max_length=43, unique=True, default=gerar_token_convite)
    nota = models.CharField(
        "nota", max_length=120, blank=True, help_text="Só para você lembrar: “pra Ana”."
    )
    usos_maximos = models.PositiveIntegerField("usos máximos", default=1)
    usos = models.PositiveIntegerField("usos", default=0)
    expira_em = models.DateTimeField("expira em", null=True, blank=True)
    ativo = models.BooleanField("ativo", default=True)
    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="convites_cadastro_criados",
        verbose_name="criado por",
    )
    criado_em = models.DateTimeField("criado em", auto_now_add=True)
    # Quem entrou por este convite. É o que responde "a Ana já entrou?" sem
    # precisar cruzar datas no log de mensagens.
    cadastrados = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="convite_de_cadastro",
        verbose_name="cadastrados",
    )

    class Meta:
        verbose_name = "convite de cadastro"
        verbose_name_plural = "convites de cadastro"

    def __str__(self) -> str:
        return self.nota or f"convite {self.pk}"

    def valido(self) -> bool:
        if not self.ativo or self.usos >= self.usos_maximos:
            return False
        return self.expira_em is None or timezone.now() < self.expira_em

    @property
    def payload(self) -> str:
        return f"{PREFIXO_PAYLOAD}{self.token}"

    def link(self) -> str:
        """Deep link `t.me/<bot>?start=c_<token>`, ou "" sem o @ do bot."""
        from bot.onboarding import link_telegram

        return link_telegram(self.payload)


class CadastroPendente(models.Model):
    """Conversa que abriu um convite e ainda não respondeu "aceito".

    Guardado no banco, e não em cache, porque a resposta pode vir horas depois
    (a pessoa vai ler os termos) e cair noutro worker. `versoes` são os hashes
    dos documentos mostrados: se mudarem até o "aceito", o aceite valeria para
    um texto que a pessoa não viu, e o bot manda os links de novo.
    """

    conta = models.OneToOneField(
        "bot.ContaTelegram", on_delete=models.CASCADE, related_name="cadastro_pendente"
    )
    convite = models.ForeignKey(Convite, on_delete=models.CASCADE, related_name="pendentes")
    versoes = models.JSONField("versões mostradas", default=dict, blank=True)
    criado_em = models.DateTimeField("criado em", auto_now_add=True)
    expira_em = models.DateTimeField("expira em")

    class Meta:
        verbose_name = "cadastro pendente"
        verbose_name_plural = "cadastros pendentes"

    def __str__(self) -> str:
        return f"{self.conta} · {self.convite}"


class LinkPortal(models.Model):
    """Link mágico de uso único que leva do Telegram ao portal já logado.

    Só o hash do token vai ao banco: quem lê um backup não ganha acesso a
    conta nenhuma nos 15 minutos de validade.
    """

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="links_portal"
    )
    # A conversa que pediu. Se ela for desconectada antes do uso, o link morre
    # junto: quem desconectou o Telegram não espera que um link velho de lá
    # ainda abra a conta.
    conta = models.ForeignKey(
        "bot.ContaTelegram", on_delete=models.CASCADE, related_name="links_portal"
    )
    token_hash = models.CharField("hash do token", max_length=64, unique=True)
    criado_em = models.DateTimeField("criado em", auto_now_add=True)
    expira_em = models.DateTimeField("expira em")
    usado_em = models.DateTimeField("usado em", null=True, blank=True)

    class Meta:
        verbose_name = "link de acesso ao portal"
        verbose_name_plural = "links de acesso ao portal"

    def __str__(self) -> str:
        return f"{self.usuario} · {self.criado_em:%d/%m/%Y %H:%M}"
