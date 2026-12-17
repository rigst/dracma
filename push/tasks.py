"""Lembrete de gastos (2x por dia) e a resposta que chega pela notificação."""

from __future__ import annotations

import logging

from celery import shared_task
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db.models import Q
from django.utils import timezone

from . import canais, envio, textos
from .models import PreferenciaLembrete

logger = logging.getLogger(__name__)

TAG_RESPOSTA = "dracma-resposta"


def tag_do_lembrete(periodo: str) -> str:
    return f"dracma-lembrete-{periodo}"


def lancamentos_de_hoje(usuario) -> int:
    """Quantos lançamentos a pessoa fez hoje (pela data em que DIGITOU, não a
    data do gasto: "ontem gastei 30" anotado hoje conta como trabalho de hoje)."""
    from carteira.models import Transacao

    return Transacao.objects.filter(autor=usuario, criada_em__date=timezone.localdate()).count()


def _candidatos():
    """Quem pode ter algum canal: conversa do Telegram que alcança ou alguma
    inscrição de push. A decisão fina é de `canais.canais_do_lembrete`."""
    alcancavel = Q(
        contas_telegram__verificado_em__isnull=False, contas_telegram__bloqueado_em__isnull=True
    )
    return (
        get_user_model()
        .objects.filter(is_active=True, is_visitante=False)
        .filter(alcancavel | Q(push_subscriptions__isnull=False))
        .exclude(preferencia_lembrete__canal=PreferenciaLembrete.Canal.DESLIGADO)
        .distinct()
        .order_by("pk")
    )


@shared_task
def lembrar_gastos(periodo: str) -> int:
    """Manda o lembrete do período a quem quer receber. Devolve quantas
    pessoas foram alcançadas por algum canal."""
    if periodo not in textos.PERIODOS:
        logger.warning("lembrar_gastos: período desconhecido %r", periodo)
        return 0

    hoje = timezone.localdate()
    alcancados = 0
    for usuario in _candidatos():
        # Beat reiniciado ou task reenfileirada no mesmo período: a chave
        # segura o segundo envio do mesmo lembrete no mesmo dia.
        if not cache.add(f"lembrete:{usuario.pk}:{hoje:%Y-%m-%d}:{periodo}", 1, 20 * 3600):
            continue
        alcancados += int(_lembrar(usuario, periodo, hoje))
    return alcancados


def _lembrar(usuario, periodo: str, hoje) -> bool:
    escolhidos = canais.canais_do_lembrete(usuario)
    if not escolhidos:
        return False

    n = lancamentos_de_hoje(usuario)
    entregue = False
    for canal in escolhidos:
        entregue = _enviar_por(canal, usuario, periodo, n, hoje) or entregue

    # Automático com o Telegram falhando agora (bloqueou o bot nesta rodada):
    # cai na notificação na mesma hora, em vez de deixar o lembrete para trás.
    automatico = PreferenciaLembrete.de(usuario).canal == PreferenciaLembrete.Canal.AUTOMATICO
    if not entregue and automatico and escolhidos == [canais.TELEGRAM]:
        if canais.push_ativo(usuario):
            entregue = _enviar_por(canais.PUSH, usuario, periodo, n, hoje)
    return entregue


def _enviar_por(canal: str, usuario, periodo: str, n: int, hoje) -> bool:
    if canal == canais.TELEGRAM:
        from bot.envio import notificar

        conta = canais.conta_telegram(usuario)
        if conta is None:
            return False
        alcancou, _ = notificar(conta, textos.texto_telegram(usuario.pk, periodo, n, hoje))
        return alcancou

    titulo, corpo = textos.texto_push(usuario.pk, periodo, n, hoje)
    return envio.enviar_ao_usuario(
        usuario, envio.payload(titulo, corpo, tag_do_lembrete(periodo), responder=True)
    )


@shared_task
def responder_pela_notificacao(usuario_id: int, texto: str) -> bool:
    """A resposta digitada na notificação vira uma rodada do console.

    Pelo console, e não por um caminho próprio: mesmo agente, mesmas
    ferramentas, e a conversa fica no histórico do painel. A resposta da
    assistente volta como outra notificação, que também aceita resposta.
    `conversar` já transforma o SemQuota e qualquer falha do agente em texto
    para a pessoa, então aqui não há exceção a tratar.
    """
    from bot.console import conversar

    usuario = get_user_model().objects.filter(pk=usuario_id, is_active=True).first()
    if usuario is None:
        return False

    _, resposta = conversar(usuario, texto)
    dados = envio.payload(
        "Dracma",
        textos.resumo_da_resposta(resposta.texto),
        TAG_RESPOSTA,
        responder=True,
    )
    entregue = envio.enviar_ao_usuario(usuario, dados)
    if not entregue:
        logger.info("Resposta da notificação sem aparelho para avisar (usuário %s)", usuario_id)
    return entregue
