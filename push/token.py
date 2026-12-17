"""Token da resposta direta na notificação.

O service worker não tem cookie de CSRF nem DOM, e a pessoa pode responder com
a sessão já vencida (o celular passou a noite com a notificação na tela). Por
isso quem autentica a resposta não é a sessão: é este token, que vai dentro da
notificação, assinado com a SECRET_KEY e com salt próprio (um token de outro
`signing.dumps` do projeto não serve aqui, nem vice-versa).

Ele carrega o id da pessoa e um nonce. O nonce vale UMA resposta: o token fica
salvo na notificação e no payload cifrado, e sem isto quem o capturasse
poderia lançar gastos na conta alheia em série até ele vencer.
"""

from __future__ import annotations

import secrets

from django.conf import settings
from django.core import signing
from django.core.cache import cache

SALT = "push.resposta.v1"


class TokenInvalido(Exception):
    """Assinatura errada, formato errado ou conteúdo adulterado."""


class TokenExpirado(TokenInvalido):
    """Assinatura certa, mas passou da validade."""


def emitir(usuario_id: int) -> str:
    return signing.dumps({"u": usuario_id, "n": secrets.token_urlsafe(12)}, salt=SALT)


def validar(valor) -> tuple[int, str]:
    """Devolve (usuario_id, nonce). Levanta TokenExpirado ou TokenInvalido."""
    if not isinstance(valor, str) or not valor:
        raise TokenInvalido("vazio")
    try:
        dados = signing.loads(valor, salt=SALT, max_age=settings.PUSH_RESPOSTA_VALIDADE_S)
    except signing.SignatureExpired as exc:
        raise TokenExpirado("vencido") from exc
    except signing.BadSignature as exc:
        raise TokenInvalido("assinatura") from exc
    if not isinstance(dados, dict):
        raise TokenInvalido("formato")
    usuario_id, nonce = dados.get("u"), dados.get("n")
    if not isinstance(usuario_id, int) or not isinstance(nonce, str) or not nonce:
        raise TokenInvalido("formato")
    return usuario_id, nonce


def consumir_nonce(nonce: str) -> bool:
    """True na primeira vez, False dali em diante.

    `cache.add` só grava se a chave não existe, e no Redis de produção isso é
    atômico: duas respostas simultâneas com o mesmo token não passam as duas.
    A chave vive um pouco mais que o token, então não some antes dele vencer.
    """
    return cache.add(f"push:nonce:{nonce}", 1, settings.PUSH_RESPOSTA_VALIDADE_S + 300)
