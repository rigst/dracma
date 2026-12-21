"""Inscrições de notificação do app e a preferência de lembrete.

O app se chama `push` porque o grosso dele é a notificação do navegador
(inscrição, envio, resposta inline). O lembrete de gastos também sai pelo
Telegram, mas por `bot.envio.notificar`, que já existia: daqui só sai a regra
de QUAL canal usar (push/canais.py).
"""

from __future__ import annotations

from django.conf import settings
from django.db import models


class PushSubscription(models.Model):
    """Um navegador/aparelho inscrito para receber notificação.

    Os campos são os do `PushSubscription.toJSON()` do navegador. Uma pessoa
    pode ter vários (celular, notebook); o envio mora em push/envio.py.
    """

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="push_subscriptions",
        verbose_name="usuário",
    )
    # URL do push service (FCM, Mozilla, Apple…) exclusiva deste navegador.
    # Única no banco inteiro: o endpoint é do NAVEGADOR, não da pessoa, e o
    # mesmo aparelho com duas contas não pode receber o lembrete das duas.
    # Sem teto curto: as da Apple e da Microsoft passam de 400 caracteres.
    endpoint = models.URLField("endpoint", max_length=1000, unique=True)
    # Chave pública ECDH (P-256) do navegador e segredo de autenticação, em
    # base64url: cifram o conteúdo de ponta a ponta.
    p256dh = models.CharField("chave p256dh", max_length=200)
    auth = models.CharField("segredo auth", max_length=100)
    # Só para reconhecer o aparelho no admin ("Chrome no Android").
    user_agent = models.CharField("user agent", max_length=300, blank=True)
    criada_em = models.DateTimeField("criada em", auto_now_add=True)
    ultimo_envio_em = models.DateTimeField("último envio em", null=True, blank=True)

    class Meta:
        verbose_name = "inscrição de notificação"
        verbose_name_plural = "inscrições de notificação"

    def __str__(self) -> str:
        return f"Notificação de {self.usuario} ({self.criada_em:%d/%m/%Y})"

    def como_subscription_info(self) -> dict:
        """No formato que o pywebpush espera (o mesmo do toJSON do navegador)."""
        return {"endpoint": self.endpoint, "keys": {"p256dh": self.p256dh, "auth": self.auth}}


class PreferenciaLembrete(models.Model):
    """Por onde a pessoa quer o lembrete de anotar os gastos.

    Model próprio, e não campo no `Usuario`: o lembrete é deste app, e o
    `Usuario` não precisa ganhar migration a cada opção nova. Quem nunca abriu
    a tela não tem linha, e vale o AUTOMATICO (ver `de`).
    """

    class Canal(models.TextChoices):
        AUTOMATICO = "automatico", "Automático"
        TELEGRAM = "telegram", "Telegram"
        PUSH = "push", "Notificação do app"
        AMBOS = "ambos", "Os dois"
        DESLIGADO = "desligado", "Desligado"

    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="preferencia_lembrete",
        verbose_name="usuário",
    )
    canal = models.CharField("canal", max_length=12, choices=Canal, default=Canal.AUTOMATICO)
    # Quando a pessoa fechou o aviso de "nenhum canal ativo" no painel.
    aviso_dispensado_em = models.DateTimeField("aviso dispensado em", null=True, blank=True)
    # A notificação aparece na tela bloqueada: sem esta opção ela cita
    # categoria e percentual, mas nunca R$ (ver push/textos.py).
    mostrar_valores = models.BooleanField("mostrar valores na notificação", default=False)
    # Códigos dos últimos ganchos usados, o mais recente primeiro. Só para o
    # lembrete não abrir duas vezes seguidas pelo mesmo assunto.
    ultimos_ganchos = models.JSONField("últimos ganchos", default=list, blank=True)
    atualizada_em = models.DateTimeField("atualizada em", auto_now=True)

    class Meta:
        verbose_name = "preferência de lembrete"
        verbose_name_plural = "preferências de lembrete"

    def __str__(self) -> str:
        return f"{self.usuario}: {self.get_canal_display()}"

    @classmethod
    def de(cls, usuario) -> PreferenciaLembrete:
        """A preferência gravada, ou a padrão (não salva) para quem não tem."""
        # Consulta direta, e não `usuario.preferencia_lembrete`: o Django
        # guarda o resultado (inclusive o "não existe") na instância, e a
        # preferência salva no meio do request ficaria invisível.
        return cls.objects.filter(usuario=usuario).first() or cls(usuario=usuario)
