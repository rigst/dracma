"""Peças do lembrete que entram em templates de outros apps.

- `aviso_lembrete`: o aviso discreto do painel quando o lembrete não tem por
  onde sair (nenhum canal ativo, ou o canal escolhido parou de funcionar).
- `lembretes_config`: os dados que static/js/lembretes.js precisa em toda
  página (chave VAPID, rotas), para reinscrever o aparelho depois de um login.
"""

from __future__ import annotations

from datetime import timedelta

from django import template
from django.conf import settings
from django.utils import timezone

from .. import canais
from ..envio import push_configurado
from ..models import PreferenciaLembrete

register = template.Library()

# Fechado, o aviso fica calado por este tempo e volta se o problema seguir:
# lembrete que não chega a lugar nenhum não pode virar silêncio para sempre.
DIAS_AVISO = 7


def _logado(usuario) -> bool:
    return bool(usuario and usuario.is_authenticated and not usuario.is_visitante)


@register.inclusion_tag("push/_aviso.html", takes_context=True)
def aviso_lembrete(context):
    usuario = context.get("user")
    if not _logado(usuario):
        return {"problema": ""}
    dispensado = PreferenciaLembrete.de(usuario).aviso_dispensado_em
    if dispensado and timezone.now() - dispensado < timedelta(days=DIAS_AVISO):
        return {"problema": ""}
    situacao = canais.situacao(usuario)
    return {
        "problema": situacao.problema,
        "situacao": situacao,
        "csrf_token": context.get("csrf_token"),
    }


@register.inclusion_tag("push/_config.html", takes_context=True)
def lembretes_config(context):
    usuario = context.get("user")
    ligado = _logado(usuario) and push_configurado()
    return {
        "ligado": ligado,
        "usuario_id": usuario.pk if ligado else "",
        "vapid_public_key": settings.VAPID_PUBLIC_KEY if ligado else "",
    }
