"""O que o lembrete de gastos diz, no push e no Telegram.

Mesma regra de voz de carteira/vozes.py: o texto não passa por modelo nenhum,
então a Dracma precisa existir aqui também, e a escolha é DETERMINÍSTICA (a
chave da pessoa decide onde ela começa e o dia anda dali), nunca sorteio.

Do que falar vem de push/ganchos.py (o contexto da pessoa: conta vencendo,
limite, ritmo do mês, feriado...), as frases moram em push/frases.py, e aqui
fica a montagem: o fato, às vezes um segundo fato ou uma pitada de mito
(sempre DEPOIS do dado), e no fim o convite para responder.

PRIVACIDADE POR CANAL (mudou em dezembro de 2026, a pedido do dono do
produto; antes a regra era "nada de valor nem categoria" nos dois canais):

- Telegram: pode citar categoria, valor em R$ e percentual, como os alertas de
  limite que o bot já mandava. A pessoa escolheu conversar ali.
- Push: aparece na tela bloqueada, então é DISCRETO por padrão. Categoria e
  percentual relativo podem; R$, saldo e descrição de lançamento, não. A
  opção "Mostrar valores na notificação" (PreferenciaLembrete.mostrar_valores,
  desligada por padrão) libera o R$ pelo campo {quanto} das frases.

Nos dois, só entra o que a pessoa pode ver no painel: o "só eu" de outra
pessoa do espaço nunca influencia nem aparece (ver push/contexto.py).
"""

from __future__ import annotations

from carteira.tasks import _dinheiro as dinheiro
from carteira.vozes import escolher

from . import frases

ALMOCO = "almoco"
NOITE = "noite"
PERIODOS = (ALMOCO, NOITE)

TELEGRAM = "telegram"
PUSH = "push"

# A bandeja do Android corta por volta disto; o título, bem antes.
LIMITE_TITULO = 40
LIMITE_CORPO = 120
# Nome de categoria comprido não pode empurrar o resto da frase para fora.
LIMITE_NOME_PUSH = 20
NOMES = ("cat", "quem", "desc")

TITULO_PUSH = {ALMOCO: "Hora do almoço", NOITE: "Fechando o dia"}


# Abre aspas tipográficas: é como toda frase de exemplo (“almoço 32”) começa.
ABRE_ASPAS = "\u201c"


def _rodar(tabela, ctx, chave: str, periodo: str) -> str:
    """Uma frase da tabela: estável no dia, andando a cada dia."""
    return escolher(tabela, f"lembrete:{ctx.usuario_id}:{chave}:{periodo}", ctx.hoje.toordinal())


def curto(texto: str, limite: int = LIMITE_NOME_PUSH) -> str:
    return texto if len(texto) <= limite else texto[: limite - 1].rstrip() + "…"


def _campos_telegram(gancho) -> dict:
    return {**gancho.fatos, **{k: dinheiro(v) for k, v in gancho.valores.items()}}


def _campos_push(gancho, mostrar_valores: bool) -> dict:
    """Sem os campos de dinheiro: uma frase de push que tentasse usá-los
    quebraria no `format`, e o teste de frases pega isso."""
    campos = {k: curto(v) if k in NOMES else v for k, v in gancho.fatos.items()}
    quanto = ""
    if mostrar_valores and gancho.quanto:
        rotulo = f"{gancho.rotulo_quanto}: " if gancho.rotulo_quanto else ""
        quanto = f" ({rotulo}{dinheiro(gancho.quanto)})"
    campos["quanto"] = quanto
    return campos


def _convite(tabela_especial, tabela_padrao, gancho, ctx, periodo, ja_dito: str = "") -> str:
    """O fecho da mensagem. Se o texto antes dele já deu um exemplo entre aspas
    (ex.: a dica do novato com “almoço 32”), o fecho não traz outro: dois
    exemplos na mesma mensagem soam repetidos."""
    convites = tabela_especial.get(gancho.codigo, tabela_padrao)
    if ABRE_ASPAS in ja_dito:
        sem_exemplo = tuple(c for c in convites if ABRE_ASPAS not in c)
        convites = sem_exemplo or convites
    return _rodar(convites, ctx, f"{gancho.codigo}:convite", periodo)


def mensagem_telegram(ganchos, ctx, periodo: str) -> str:
    """Texto puro (sem Markdown), de uma a três frases: o fato principal, um
    segundo fato OU um mito, e o convite."""
    principal = ganchos[0]
    partes = [
        _rodar(frases.TELEGRAM[principal.tabela], ctx, principal.tabela, periodo).format(
            **_campos_telegram(principal)
        )
    ]
    if len(ganchos) > 1:
        extra = ganchos[1]
        partes.append(
            _rodar(frases.COMPLEMENTO[extra.codigo], ctx, f"{extra.codigo}:extra", periodo).format(
                **_campos_telegram(extra)
            )
        )
    else:
        mitos = frases.MITOS_ESPECIAIS.get(principal.codigo, frases.MITOS)
        partes.append(_rodar(mitos, ctx, f"{principal.codigo}:mito", periodo))
    partes.append(
        _convite(
            frases.CONVITE_TELEGRAM_ESPECIAL,
            frases.CONVITE_TELEGRAM,
            principal,
            ctx,
            periodo,
            ja_dito=" ".join(partes),
        )
    )
    return " ".join(p for p in partes if p)


def mensagem_push(ganchos, ctx, periodo: str) -> tuple[str, str]:
    """(título, corpo) da notificação, só com o gancho principal."""
    gancho = ganchos[0]
    convite = _convite(frases.CONVITE_PUSH_ESPECIAL, frases.CONVITE_PUSH, gancho, ctx, periodo)
    tabela = frases.PUSH.get(gancho.tabela) or frases.PUSH[gancho.codigo]
    corpo = ""
    for mostrar in (ctx.mostrar_valores, False):
        campos = _campos_push(gancho, mostrar)
        corpo = f"{_rodar(tabela, ctx, gancho.tabela, periodo).format(**campos)} {convite}"
        if len(corpo) <= LIMITE_CORPO:
            break
    titulo = TITULO_PUSH[periodo]
    if gancho.codigo in frases.TITULO:
        candidato = _rodar(frases.TITULO[gancho.codigo], ctx, f"{gancho.codigo}:titulo", periodo)
        candidato = candidato.format(**_campos_push(gancho, False))
        titulo = candidato if len(candidato) <= LIMITE_TITULO else titulo
    return titulo, curto(corpo, LIMITE_CORPO)


def resumo_da_resposta(texto: str, limite: int = 180) -> str:
    """A resposta da assistente cabendo na notificação: sem markdown e cortada
    numa palavra inteira, com reticências."""
    limpo = " ".join(texto.replace("*", "").replace("_", "").replace("`", "").split())
    if len(limpo) <= limite:
        return limpo
    corte = limpo[: limite - 1].rsplit(" ", 1)[0].rstrip(",;:.")
    return corte + "…"
