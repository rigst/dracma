"""Envio de notificação via Web Push padrão (VAPID), sem serviço intermediário.

O servidor assina cada envio com a chave privada VAPID e cifra o conteúdo com
as chaves da inscrição; quem entrega é o push service do próprio navegador
(FCM no Chrome, Mozilla no Firefox, Apple no Safari). O que chega ao service
worker (templates/push/_sw.js, evento "push") é o JSON montado em `payload`.

Aqui fica só a infraestrutura. Quem decide QUANDO e O QUE mandar são as tasks
(push/tasks.py).
"""

from __future__ import annotations

import json
import logging
from urllib.parse import urlsplit

import requests
from django.conf import settings
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone
from pywebpush import WebPushException, webpush

from . import token
from .models import PushSubscription

logger = logging.getLogger(__name__)

# O push service apagou a inscrição e passa a responder isto: 404 (Chrome) ou
# 410 Gone (padrão). Tentar de novo não adianta, o navegador desinscreveu.
STATUS_INSCRICAO_MORTA = (404, 410)

# Quanto tempo o push service guarda a mensagem com o aparelho desligado. O
# padrão do pywebpush é 0 (some se não entregar na hora); mais que umas horas
# e o lembrete do almoço chegaria no jantar.
TTL_PADRAO_S = 4 * 3600
TIMEOUT_S = 10

# As duas ações da notificação. A "responder" com type "text" vira um campo de
# texto dentro da notificação no Chrome (Android 68+ e Windows); onde não há
# campo, ela aparece como botão e abre a tela de resposta rápida.
ACAO_RESPONDER = {
    "action": "responder",
    "type": "text",
    "title": "Responder",
    "placeholder": "ex.: almoço 32",
}
ACAO_ABRIR = {"action": "abrir", "title": "Abrir"}


def push_configurado() -> bool:
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def endpoint_permitido(endpoint) -> bool:
    """Só https e só para os push services conhecidos (PUSH_HOSTS_PERMITIDOS):
    o servidor faz POST nessa URL, e ela vem do cliente."""
    if not isinstance(endpoint, str):
        return False
    try:
        partes = urlsplit(endpoint)
        porta = partes.port
    except ValueError:
        return False
    host = (partes.hostname or "").lower()
    if partes.scheme != "https" or not host or porta not in (None, 443):
        return False
    if partes.username or partes.password:
        return False
    return any(host == h or host.endswith("." + h) for h in settings.PUSH_HOSTS_PERMITIDOS)


def payload(titulo: str, corpo: str, tag: str, *, responder: bool = False, url: str = "") -> dict:
    """O JSON que o service worker recebe, já no formato do showNotification.

    Sem o token aqui: ele é por aparelho e entra em `enviar` (um token só para
    dois aparelhos deixaria a resposta do segundo cair no nonce já usado).
    """
    dados = {
        "title": titulo,
        "body": corpo,
        # Tag fixa por assunto: o lembrete novo SUBSTITUI o anterior que ainda
        # esteja na bandeja, em vez de empilhar; renotify falso faz a troca
        # sem tocar de novo.
        "tag": tag,
        "renotify": False,
        "icon": static("img/icon-192.png"),
        "url": url or reverse("push:responder"),
        "actions": [ACAO_RESPONDER, ACAO_ABRIR] if responder else [],
        "data": {},
    }
    return dados


def enviar(subscription: PushSubscription, dados: dict, ttl: int = TTL_PADRAO_S) -> bool:
    """Manda para UM aparelho. Devolve True se o push service aceitou.

    Nunca levanta por falha de entrega: quem chama é um laço sobre muita
    gente, e um aparelho com problema não pode parar os outros. Inscrição
    morta (404/410) é apagada aqui mesmo.
    """
    if not push_configurado():
        logger.info("push: VAPID ausente; nada enviado")
        return False
    if not endpoint_permitido(subscription.endpoint):
        # Não deveria existir (a view recusa), mas o envio não confia no banco.
        logger.warning("push: endpoint fora dos push services conhecidos (id=%s)", subscription.pk)
        return False

    conteudo = {**dados, "data": dict(dados.get("data") or {})}
    if any(a.get("action") == "responder" for a in conteudo.get("actions", [])):
        conteudo["data"]["token"] = token.emitir(subscription.usuario_id)

    try:
        webpush(
            subscription_info=subscription.como_subscription_info(),
            data=json.dumps(conteudo),
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims=_claims(),
            ttl=ttl,
            timeout=TIMEOUT_S,
        )
    except WebPushException as exc:
        status = exc.status_code
        if status in STATUS_INSCRICAO_MORTA:
            PushSubscription.objects.filter(pk=subscription.pk).delete()
            logger.info(
                "push: inscrição morta removida (id=%s, status=%s)", subscription.pk, status
            )
        else:
            logger.warning("push: falha ao enviar (id=%s): %s", subscription.pk, exc)
        return False
    except requests.RequestException as exc:
        logger.warning("push: push service inacessível (id=%s): %s", subscription.pk, exc)
        return False

    PushSubscription.objects.filter(pk=subscription.pk).update(ultimo_envio_em=timezone.now())
    return True


def enviar_ao_usuario(usuario, dados: dict) -> bool:
    """Manda para todos os aparelhos da pessoa. True se algum aceitou."""
    # Laço, e não any(...) direto: o any pararia no primeiro aparelho que
    # aceitasse, e os outros ficariam sem o lembrete.
    entregue = False
    for subscription in usuario.push_subscriptions.all():
        entregue = enviar(subscription, dados) or entregue
    return entregue


def _claims() -> dict:
    contato = settings.VAPID_CLAIMS_EMAIL
    return {"sub": f"mailto:{contato}" if contato else settings.SITE_URL}
