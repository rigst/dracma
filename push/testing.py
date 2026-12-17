"""Apoio comum aos testes do app (não é coletado: não casa com tests*.py)."""

from __future__ import annotations

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import Espaco, Usuario
from bot.models import ContaTelegram

from .management.commands.gerar_chaves_vapid import gerar_par
from .models import PushSubscription

PUBLICA, PRIVADA = gerar_par()
ENDPOINT_FCM = "https://fcm.googleapis.com/fcm/send/abc123"
# Valores fictícios e de baixa entropia: os testes não cifram nada com eles.
P256DH = "chave-publica-do-navegador"
AUTH = "segredo-de-teste"
INSCRICAO: dict = {"endpoint": ENDPOINT_FCM, "keys": {"p256dh": P256DH, "auth": AUTH}}

com_vapid = override_settings(
    VAPID_PUBLIC_KEY=PUBLICA, VAPID_PRIVATE_KEY=PRIVADA, VAPID_CLAIMS_EMAIL="dono@exemplo.com"
)
sem_vapid = override_settings(VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY="")


def criar_usuario(nome="ana", **extra) -> Usuario:
    # Sem senha: os testes entram com force_login.
    return Usuario.objects.create_user(
        username=nome,
        email=f"{nome}@exemplo.com",
        espaco=Espaco.objects.create(nome="Casa"),
        **extra,
    )


def inscrever(usuario, endpoint=ENDPOINT_FCM) -> PushSubscription:
    return PushSubscription.objects.create(
        usuario=usuario, endpoint=endpoint, p256dh=P256DH, auth=AUTH
    )


def conectar_telegram(usuario, chat_id=987654321, bloqueado=False) -> ContaTelegram:
    agora = timezone.now()
    return ContaTelegram.objects.create(
        chat_id=chat_id,
        usuario=usuario,
        verificado_em=agora,
        bloqueado_em=agora if bloqueado else None,
    )


class PushTestCase(TestCase):
    """Cache limpo a cada teste: nonce, limite de mensagens e a trava do
    lembrete por período moram nele."""

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
