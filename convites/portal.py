"""Do Telegram para o portal: o link mágico do `/portal`.

Quem nasceu no Telegram não tem senha, e é melhor assim do que inventar uma que
a pessoa nunca vai lembrar. Para abrir o portal ela pede `/portal` e recebe um
link que entra direto, de uso único e com 15 minutos de vida.

O token só existe na mensagem do Telegram: o banco guarda o hash, e o link
leva a uma tela com um botão "Entrar" (POST). Um GET que consumisse o link
seria gasto por qualquer coisa que abrisse a URL antes da pessoa: prévia de
link, antivírus de e-mail, o navegador adiantando a página.
"""

from __future__ import annotations

import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from accounts.limites import excedeu_limite
from bot import envio
from bot.models import Mensagem

from .models import LinkPortal, resumo_token

logger = logging.getLogger(__name__)

VALIDADE_LINK = timedelta(minutes=15)

COMANDOS = {"/portal", "portal"}

# Pedidos de link por conversa e por hora. Cada um vira uma linha no banco e
# uma credencial no ar; ninguém precisa de mais que isto.
LIMITE_PEDIDOS = 5
JANELA_PEDIDOS_S = 3600

LINK = """\
Aqui está seu link pro portal 🔐

{url}

Ele entra direto na sua conta, vale por 15 minutos e só funciona uma vez. Não \
encaminhe pra ninguém.\
"""

NAO_VERIFICADA = (
    "Esta conversa ainda não está verificada, então não consigo abrir o portal por aqui 😕"
)

MUITOS_PEDIDOS = "Já mandei vários links agora há pouco. Usa o último, ou espera um pouco."

TRECHO_DICA = "{url}\n(esse link entra direto e vale 15 minutos; depois, me manda /portal)"


def tratar(mensagem: Mensagem, conta, canal) -> bool:
    """True se a mensagem era o `/portal` e já foi respondida."""
    if not settings.TELEGRAM_SIGNUP_ENABLED:
        return False
    if (mensagem.conteudo or "").strip().lower() not in COMANDOS:
        return False

    if not conta.vinculado:
        texto = NAO_VERIFICADA
    elif excedeu_limite(f"portal:{conta.chat_id}", LIMITE_PEDIDOS, JANELA_PEDIDOS_S):
        texto = MUITOS_PEDIDOS
    else:
        texto = LINK.format(url=gerar_url(conta))

    envio.responder(conta, texto, canal=canal)
    Mensagem.objects.filter(pk=mensagem.pk).update(status=Mensagem.Status.RESPONDIDA)
    return True


def gerar_url(conta) -> str:
    """URL absoluta de entrada para o dono desta conversa. Só conta verificada."""
    if not conta.vinculado:
        raise ValueError("conversa sem vínculo verificado")
    token = secrets.token_urlsafe(32)
    LinkPortal.objects.create(
        usuario_id=conta.usuario_id,
        conta=conta,
        token_hash=resumo_token(token),
        expira_em=timezone.now() + VALIDADE_LINK,
    )
    base = (settings.SITE_URL or "").rstrip("/")
    return f"{base}{reverse('convites:entrar')}?t={token}"


def trecho_dica(conta) -> str | None:
    """O link da dica do portal no roteiro, para quem não tem senha.

    Quem veio pelo convite não tem como entrar com o link comum do painel: ele
    cairia na tela de login pedindo uma senha que não existe.
    """
    usuario = conta.usuario
    if not settings.TELEGRAM_SIGNUP_ENABLED or usuario is None or not conta.vinculado:
        return None
    if usuario.has_usable_password():
        return None
    return TRECHO_DICA.format(url=gerar_url(conta))


def _vigentes(token: str):
    return LinkPortal.objects.filter(
        token_hash=resumo_token(token or ""),
        usado_em__isnull=True,
        expira_em__gt=timezone.now(),
    )


def link_valido(token: str) -> bool:
    """Sem consumir: é o que a tela do botão "Entrar" consulta."""
    return _vigentes(token).exists()


@transaction.atomic
def consumir(token: str):
    """O usuário do link, que deixa de valer na mesma operação; ou None.

    O `update` condicional é o que faz o uso ser único mesmo com dois cliques
    ao mesmo tempo: só um deles muda a linha, e o outro vê zero atualizadas.
    """
    link = _vigentes(token).select_related("usuario", "conta").first()
    if link is None:
        return None
    if not _vigentes(token).filter(pk=link.pk).update(usado_em=timezone.now()):
        return None

    usuario, conta = link.usuario, link.conta
    if not usuario.is_active or not conta.vinculado or conta.usuario_id != usuario.pk:
        logger.info("Link do portal recusado: conversa %s não está mais vinculada.", conta.pk)
        return None
    return usuario
