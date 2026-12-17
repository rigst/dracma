"""Por qual canal sai o lembrete de cada pessoa.

Dois canais: o Telegram (pela conversa vinculada, com `bot.envio.notificar`) e
a notificação do app (push). A pessoa escolhe no portal; o padrão é o
AUTOMATICO, que usa o Telegram se ele estiver ativo e, senão, a notificação.
Nunca os dois no automático: o mesmo lembrete em dois lugares é ruído.

`decidir` é a regra pura (só recebe booleanos) e é o que os testes cobrem
combinação por combinação; `canais_do_lembrete` só a alimenta com o banco.
"""

from __future__ import annotations

from dataclasses import dataclass

from .envio import push_configurado
from .models import PreferenciaLembrete

TELEGRAM = "telegram"
PUSH = "push"

Canal = PreferenciaLembrete.Canal


def decidir(preferencia: str, telegram: bool, push: bool) -> list[str]:
    """Canais em que o lembrete deve sair, em ordem de prioridade.

    - AUTOMATICO: o Telegram se ativo, senão a notificação, senão nada.
    - TELEGRAM / PUSH: só o escolhido. Se ele deixou de funcionar, não cai
      no outro calado: a pessoa escolheu, e o portal mostra o aviso.
    - AMBOS: os que estiverem ativos (um morto não segura o outro).
    - DESLIGADO: nada.
    """
    ativos = {TELEGRAM: telegram, PUSH: push}
    if preferencia == Canal.AUTOMATICO:
        primeiro = next((c for c in (TELEGRAM, PUSH) if ativos[c]), None)
        return [primeiro] if primeiro else []
    if preferencia == Canal.TELEGRAM:
        return [TELEGRAM] if telegram else []
    if preferencia == Canal.PUSH:
        return [PUSH] if push else []
    if preferencia == Canal.AMBOS:
        return [c for c in (TELEGRAM, PUSH) if ativos[c]]
    return []


def conta_telegram(usuario):
    """A conversa do Telegram que alcança a pessoa: vinculada e sem bloqueio."""
    return (
        usuario.contas_telegram.filter(verificado_em__isnull=False, bloqueado_em__isnull=True)
        .order_by("-verificado_em")
        .first()
    )


def push_ativo(usuario) -> bool:
    return push_configurado() and usuario.push_subscriptions.exists()


def canais_do_lembrete(usuario) -> list[str]:
    if usuario.is_visitante or not usuario.is_active:
        return []
    preferencia = PreferenciaLembrete.de(usuario).canal
    return decidir(preferencia, conta_telegram(usuario) is not None, push_ativo(usuario))


@dataclass(frozen=True)
class Situacao:
    """O que o portal precisa para desenhar a escolha e o aviso."""

    preferencia: str
    telegram: bool
    push: bool
    push_disponivel: bool
    canais: tuple[str, ...]

    @property
    def problema(self) -> str:
        """Texto vazio quando está tudo certo; senão o motivo do aviso no painel.

        - "nenhum": a pessoa quer lembrete e não tem canal nenhum ativo.
        - "escolhido": escolheu um canal (ou os dois) e falta algum.
        """
        if self.preferencia == Canal.DESLIGADO:
            return ""
        if not (self.telegram or self.push):
            return "nenhum"
        faltando: dict[str, bool] = {
            Canal.TELEGRAM: not self.telegram,
            Canal.PUSH: not self.push,
            Canal.AMBOS: not (self.telegram and self.push),
        }
        return "escolhido" if faltando.get(self.preferencia, False) else ""


def situacao(usuario) -> Situacao:
    preferencia = PreferenciaLembrete.de(usuario).canal
    telegram = conta_telegram(usuario) is not None
    push = push_ativo(usuario)
    return Situacao(
        preferencia=preferencia,
        telegram=telegram,
        push=push,
        push_disponivel=push_configurado(),
        canais=tuple(decidir(preferencia, telegram, push)),
    )
