"""Criação da conta de quem aceitou um convite no Telegram.

Tudo numa transação só: usuário, espaço, aceite, vínculo da conversa e o uso do
convite. Uma conta sem aceite registrado, ou um convite que não contou o uso,
é exatamente o tipo de estado que ninguém percebe até dar problema.
"""

from __future__ import annotations

import re
import secrets

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from accounts.espacos import preparar_espaco
from legal.models import OrigemAceite
from legal.services import registrar_aceite_fora_do_navegador

from .models import DOMINIO_SEM_EMAIL, CadastroPendente, Convite

ALFABETO_SUFIXO = "abcdefghijkmnpqrstuvwxyz23456789"


class ConviteIndisponivel(Exception):
    """O convite esgotou, expirou ou foi desativado entre o /start e o aceite."""


class ConversaJaVinculada(Exception):
    """Dois "aceito" seguidos: o primeiro já criou a conta."""


def _base_username(conta) -> str:
    # O @ do Telegram é o melhor palpite de como a pessoa quer ser chamada; o
    # primeiro nome vem depois. `slugify` tira acento e espaço, e o resto do
    # que o validador do Django não aceita sai na regex.
    bruto = conta.username or conta.primeiro_nome or ""
    base = re.sub(r"[^a-z0-9_]", "", slugify(bruto).replace("-", "_"))
    return base[:30] or "pessoa"


def _username_livre(conta) -> str:
    modelo = get_user_model()
    base = _base_username(conta)
    candidato = base
    while (
        modelo.objects.filter(username__iexact=candidato).exists()
        or modelo.objects.filter(email__iexact=f"{candidato}@{DOMINIO_SEM_EMAIL}").exists()
    ):
        sufixo = "".join(secrets.choice(ALFABETO_SUFIXO) for _ in range(4))
        candidato = f"{base}_{sufixo}"
    return candidato


@transaction.atomic
def criar_conta(conta_id: int, convite_id: int, *, evidencia: dict):
    """Cria o usuário, vincula a conversa e consome um uso do convite.

    Os dois `select_for_update` são o que impede dois aceites simultâneos de
    passarem dos `usos_maximos`: o segundo espera o primeiro terminar e então
    lê o contador já atualizado. A conversa também é travada, para um "aceito"
    repetido não criar duas contas para a mesma pessoa.
    """
    from bot.models import ContaTelegram

    conta = ContaTelegram.objects.select_for_update().get(pk=conta_id)
    if conta.usuario_id is not None:
        raise ConversaJaVinculada()

    convite = Convite.objects.select_for_update().get(pk=convite_id)
    if not convite.valido():
        raise ConviteIndisponivel()

    username = _username_livre(conta)
    usuario = get_user_model()(
        username=username,
        email=f"{username}@{DOMINIO_SEM_EMAIL}",
        first_name=(conta.primeiro_nome or "")[:150],
    )
    # Sem senha: a entrada no portal é pelo link mágico do `/portal`, até a
    # pessoa escolher e-mail e senha na tela de acesso.
    usuario.set_unusable_password()
    usuario.save()
    preparar_espaco(usuario)

    registrar_aceite_fora_do_navegador(
        usuario=usuario, origem=OrigemAceite.TELEGRAM, evidencia=evidencia
    )

    agora = timezone.now()
    conta.usuario = usuario
    conta.verificado_em = agora
    conta.bloqueado_em = None
    conta.save(update_fields=["usuario", "verificado_em", "bloqueado_em"])

    convite.usos += 1
    convite.save(update_fields=["usos"])
    convite.cadastrados.add(usuario)

    CadastroPendente.objects.filter(conta=conta).delete()
    return usuario
