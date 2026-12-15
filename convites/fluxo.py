"""Cadastro pelo Telegram: a conversa de quem chegou por um link de convite.

Três passos, todos aqui:

1. `/start c_<token>` com convite válido: o bot se apresenta e manda os links
   dos Termos e da Privacidade, pedindo um "aceito". Nada é criado ainda; fica
   só um `CadastroPendente` com prazo.
2. "aceito": nasce a conta (ver `convites.contas`) e começa o roteiro de
   primeiros passos de `bot.onboarding`, o mesmo de quem pareou pelo portal.
3. Qualquer outra coisa enquanto pende: o bot lembra o que falta.

Só conversa SEM vínculo passa por aqui; quem já tem conta e abre um convite
cai no `/start` de quem já está conectado, em `bot.tasks`. O aceite é por
texto, e não por botão, porque o webhook não recebe `callback_query`.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from datetime import timedelta

from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from accounts.limites import excedeu_limite
from bot import envio, onboarding
from bot.models import CodigoPareamento, Mensagem
from bot.webhook import comando_start
from legal.services import documentos_vigentes

from .contas import ConversaJaVinculada, ConviteIndisponivel, criar_conta
from .models import LIMITE_PAYLOAD, PREFIXO_PAYLOAD, CadastroPendente, Convite

logger = logging.getLogger(__name__)

# Quanto tempo o "aceito" vale depois do /start. Folgado de propósito: a
# pessoa pode ir ler os termos com calma, e o convite em si continua sendo
# conferido de novo no aceite.
VALIDADE_PENDENTE = timedelta(days=1)

# Tentativas de convite por conversa e por hora. Sem isso dá para chutar token
# por script; o espaço de busca já é enorme, isto tira até a vontade.
LIMITE_TENTATIVAS = 5
JANELA_TENTATIVAS_S = 3600

TOKEN_VALIDO = re.compile(r"^[A-Za-z0-9_-]+$")

ACEITES = {"aceito", "eu aceito", "aceito os termos", "sim aceito", "aceito sim"}

APRESENTACAO = """\
Oi{nome}! Eu sou a Dracma 💜

Alguém te convidou pra cuidar do seu dinheiro comigo. Você me conta seus \
gastos por mensagem, áudio ou foto do comprovante, e eu organizo tudo e te \
aviso antes de estourar o orçamento.

Antes de eu criar sua conta, dá uma olhada nos termos:

Termos de uso: {termos}
Privacidade: {privacidade}

Se estiver de acordo, me responde “aceito” que eu preparo tudo por aqui mesmo 👇\
"""

LEMBRETE = """\
Pra eu criar sua conta, preciso que você responda “aceito” 🙂

Termos de uso: {termos}
Privacidade: {privacidade}\
"""

TERMOS_MUDARAM = "Os termos foram atualizados desde que te mandei. Dá uma olhada na versão nova:"

CONVITE_INVALIDO = (
    "Esse convite não vale mais 😕 Pede um novo pra quem te mandou o link, que eu te espero aqui."
)

PRAZO_PASSOU = (
    "O prazo pra aceitar esse convite passou 😕 Toca no link de novo que eu te mostro os termos."
)

MUITAS_TENTATIVAS = "Muitas tentativas por aqui. Espera um pouco e tenta de novo, tá?"


def tratar(mensagem: Mensagem, conta, canal) -> bool:
    """True se a mensagem era do cadastro por convite e já foi respondida.

    False devolve a mensagem ao pareamento, que segue igual ao de sempre:
    `/start` sem payload, token de pareamento e código de 6 dígitos.
    """
    if not settings.TELEGRAM_SIGNUP_ENABLED:
        return False

    texto = (mensagem.conteudo or "").strip()
    payload = comando_start(texto)

    if payload and payload.startswith(PREFIXO_PAYLOAD) and not _e_pareamento(payload):
        _abrir(mensagem, conta, canal, payload[len(PREFIXO_PAYLOAD) :])
        return True

    pendente = CadastroPendente.objects.filter(conta=conta).select_related("convite").first()
    if pendente is None or payload is not None or texto.isdigit():
        return False

    if _normalizar(texto) in ACEITES:
        _aceitar(mensagem, conta, canal, pendente)
    else:
        _enviar(mensagem, conta, canal, LEMBRETE.format(**_links()), Mensagem.Status.RESPONDIDA)
    return True


def _e_pareamento(payload: str) -> bool:
    return CodigoPareamento.objects.filter(token=payload).exists()


def _abrir(mensagem, conta, canal, token: str) -> None:
    if excedeu_limite(f"convite:{conta.chat_id}", LIMITE_TENTATIVAS, JANELA_TENTATIVAS_S):
        _enviar(mensagem, conta, canal, MUITAS_TENTATIVAS, Mensagem.Status.IGNORADA)
        return

    convite = _convite_valido(token)
    if convite is None:
        _enviar(mensagem, conta, canal, CONVITE_INVALIDO, Mensagem.Status.IGNORADA)
        return

    CadastroPendente.objects.update_or_create(
        conta=conta,
        defaults={
            "convite": convite,
            "versoes": _versoes(),
            "expira_em": timezone.now() + VALIDADE_PENDENTE,
        },
    )
    _enviar(mensagem, conta, canal, _apresentacao(conta), Mensagem.Status.RESPONDIDA)


def _convite_valido(token: str) -> Convite | None:
    # O Telegram nunca entrega payload fora do formato, mas o `/start` pode
    # ser digitado à mão: o que não caberia num link de verdade nem consulta.
    if len(PREFIXO_PAYLOAD) + len(token) > LIMITE_PAYLOAD or not TOKEN_VALIDO.match(token):
        return None
    convite = Convite.objects.filter(token=token).first()
    if convite is None or not convite.valido():
        return None
    return convite


def _aceitar(mensagem, conta, canal, pendente: CadastroPendente) -> None:
    if pendente.expira_em <= timezone.now():
        pendente.delete()
        _enviar(mensagem, conta, canal, PRAZO_PASSOU, Mensagem.Status.IGNORADA)
        return

    versoes = _versoes()
    if pendente.versoes != versoes:
        CadastroPendente.objects.filter(pk=pendente.pk).update(versoes=versoes)
        texto = f"{TERMOS_MUDARAM}\n\n{LEMBRETE.format(**_links())}"
        _enviar(mensagem, conta, canal, texto, Mensagem.Status.RESPONDIDA)
        return

    try:
        criar_conta(conta.pk, pendente.convite_id, evidencia=_evidencia(mensagem, conta))
    except ConviteIndisponivel:
        pendente.delete()
        _enviar(mensagem, conta, canal, CONVITE_INVALIDO, Mensagem.Status.IGNORADA)
        return
    except ConversaJaVinculada:
        logger.info("Conversa %s já vinculada no aceite; nada a criar.", conta.pk)
        Mensagem.objects.filter(pk=mensagem.pk).update(status=Mensagem.Status.IGNORADA)
        return

    # O envio fica FORA da transação de `criar_conta`: uma mensagem que saiu
    # para o Telegram não volta atrás se o commit falhar.
    conta.refresh_from_db()
    Mensagem.objects.filter(pk=mensagem.pk).update(
        usuario=conta.usuario, status=Mensagem.Status.RESPONDIDA
    )
    onboarding.avancar(conta, canal=canal)


def _enviar(mensagem, conta, canal, texto: str, status: str) -> None:
    envio.responder(conta, texto, canal=canal)
    Mensagem.objects.filter(pk=mensagem.pk).update(status=status)


def _normalizar(texto: str) -> str:
    """Caixa, acento e pontuação fora: “Aceito!” vale, “não aceito” não."""
    sem_acento = unicodedata.normalize("NFKD", texto.lower())
    sem_acento = "".join(c for c in sem_acento if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z ]", " ", sem_acento).split())


def _links() -> dict[str, str]:
    base = (settings.SITE_URL or "").rstrip("/")
    return {
        "termos": f"{base}{reverse('termos')}",
        "privacidade": f"{base}{reverse('privacidade')}",
    }


def _apresentacao(conta) -> str:
    nome = f", {conta.primeiro_nome}" if conta.primeiro_nome else ""
    return APRESENTACAO.format(nome=nome, **_links())


def _versoes() -> dict[str, str]:
    return {tipo: doc.sha256 for tipo, doc in documentos_vigentes().items()}


def _evidencia(mensagem, conta) -> dict:
    """A prova do aceite que o canal oferece: quem, onde e com que palavras."""
    return {
        "canal": "telegram",
        "chat_id": conta.chat_id,
        "username": conta.username,
        "primeiro_nome": conta.primeiro_nome,
        "mensagem_id_externo": mensagem.id_externo or "",
        "texto": (mensagem.conteudo or "")[:200],
        "links": _links(),
    }
