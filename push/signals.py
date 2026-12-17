"""Logout tira a inscrição deste navegador da conta que está saindo.

O endpoint é do navegador: sem isto, quem sai e empresta o aparelho continua
recebendo o lembrete (e o token de resposta) na tela de outra pessoa. A sessão
guarda o endpoint desde o subscribe (push/views.py), e o sinal roda ANTES do
`flush` da sessão. Se a próxima conta ativar a notificação, o mesmo endpoint
volta para ela pelo subscribe.
"""

from django.contrib.auth.signals import user_logged_out
from django.dispatch import receiver

from .models import PushSubscription

SESSAO_ENDPOINT = "push_endpoint"


@receiver(user_logged_out, dispatch_uid="push_remove_inscricao_no_logout")
def remover_inscricao_no_logout(sender, request, user, **kwargs):
    if user is None or request is None:
        return
    endpoint = request.session.get(SESSAO_ENDPOINT)
    if endpoint:
        PushSubscription.objects.filter(usuario=user, endpoint=endpoint).delete()
