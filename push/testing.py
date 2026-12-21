"""Apoio comum aos testes do app (não é coletado: não casa com tests*.py)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import Espaco, Usuario
from bot.models import ContaTelegram
from carteira import services
from carteira.models import Origem, Transacao
from carteira.seeds import semear_categorias

from . import contexto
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


# Quinta-feira comum de outubro: sem feriado, sem época, longe da virada do mês.
QUINTA = date(2026, 10, 15)


def momento(dia: date, hora: int = 20, minuto: int = 30) -> datetime:
    return timezone.make_aware(datetime.combine(dia, time(hora, minuto)))


class ComBanco(PushTestCase):
    """Ana, com conta antiga, num espaço que ela divide com a Bia."""

    def setUp(self):
        super().setUp()
        self.espaco = Espaco.objects.create(nome="Casa")
        semear_categorias(self.espaco)
        self.ana = Usuario.objects.create_user(
            username="ana", email="ana@exemplo.com", first_name="Ana", espaco=self.espaco
        )
        self.ana.date_joined = timezone.now() - timedelta(days=400)
        self.ana.save()
        self.bia = Usuario.objects.create_user(
            username="bia", email="bia@exemplo.com", first_name="Bia", espaco=self.espaco
        )

    def gasto(self, valor, dia, categoria="Mercado", autor=None, criada=None, **extra):
        transacao = services.registrar_transacao(
            espaco=self.espaco,
            valor=valor,
            descricao=extra.pop("descricao", "Compra"),
            categoria=categoria,
            data_lancamento=dia,
            autor=autor or self.ana,
            origem=Origem.TEXTO,
            **extra,
        )
        Transacao.objects.filter(pk=transacao.pk).update(criada_em=criada or momento(dia, 12, 0))
        return transacao

    def historico(self, hoje=QUINTA, por_mes=4, valor="250"):
        """Três meses anteriores com `por_mes` gastos nos dias 2, 5, 8, 11."""
        for para_tras in (1, 2, 3):
            indice = hoje.year * 12 + hoje.month - 1 - para_tras
            for dia in (2, 5, 8, 11)[:por_mes]:
                self.gasto(valor, date(indice // 12, indice % 12 + 1, dia))

    def coletar(self, dia=QUINTA, hora=20, usuario=None):
        return contexto.coletar(usuario or self.ana, momento(dia, hora))
