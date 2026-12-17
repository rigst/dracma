"""O que o lembrete de gastos diz, no push e no Telegram.

Mesma regra de voz de carteira/vozes.py: o texto não passa por modelo nenhum,
então a Dracma precisa existir aqui também, e a escolha é DETERMINÍSTICA (a
chave da pessoa decide onde ela começa e o dia anda dali), nunca sorteio.

E uma regra que é só deste arquivo: NADA de valor, saldo ou categoria. A
notificação aparece na tela bloqueada, e o Telegram também mostra a prévia da
mensagem nela. O único número que entra é a contagem de lançamentos do dia,
que não diz quanto ninguém gastou.

Dois eixos de variação: o período (almoço ou fechamento do dia) e se a pessoa
já lançou alguma coisa hoje. Já lançou: "mais alguma coisa?". Não lançou: "o
que rolou hoje?".
"""

from __future__ import annotations

from carteira.vozes import escolher

ALMOCO = "almoco"
NOITE = "noite"
PERIODOS = (ALMOCO, NOITE)

# -- push: curto, cabe na bandeja sem cortar ---------------------------------

TITULO_PUSH = {ALMOCO: "Hora do almoço", NOITE: "Fechando o dia"}

PUSH_SEM_LANCAMENTO = {
    ALMOCO: (
        "O que já saiu do bolso hoje? Responde aqui mesmo.",
        "Café, almoço, transporte… conta pra mim que eu anoto.",
        "Meio do dia: bom momento pra anotar o que rolou até agora.",
    ),
    NOITE: (
        "O que rolou hoje? Me conta que eu registro.",
        "Antes de dormir: teve algum gasto hoje?",
        "Dia fechado? Responde com o que gastou e eu anoto.",
    ),
}

PUSH_COM_LANCAMENTO = {
    ALMOCO: (
        "Já anotei {n} hoje. Mais alguma coisa?",
        "{n} no caderno até agora. Faltou algo da manhã?",
    ),
    NOITE: (
        "Já são {n} hoje. Mais alguma coisa pra fechar o dia?",
        "{n} anotado(s) hoje. Ficou algo de fora?",
    ),
}

# -- Telegram: um pouco mais de conversa, com a pitada de mito ---------------

TELEGRAM_SEM_LANCAMENTO = {
    ALMOCO: (
        "Hora do almoço por aqui. 🍽️ Já saiu algum dinheiro hoje? "
        "Me manda do jeito que vier, tipo “almoço 32” ou “uber 18”, que eu anoto.",
        "Meio do dia, e o caderno ainda está em branco. "
        "Hermes era o deus dos viajantes e também dos comerciantes: "
        "conta o que gastou até agora que eu registro.",
    ),
    NOITE: (
        "Fechando o dia. 🌙 Como foi? Se teve gasto, me conta que eu anoto, "
        "um por mensagem ou tudo junto.",
        "Penélope desfazia o bordado de noite; a gente só confere o dia. "
        "Teve algum gasto hoje? Me manda que eu registro.",
    ),
}

TELEGRAM_COM_LANCAMENTO = {
    ALMOCO: (
        "Hora do almoço. Já tenho {n} lançamento(s) seu(s) hoje. "
        "Mais alguma coisa da manhã pra anotar?",
        "Meio do dia, {n} lançamento(s) no caderno. "
        "Ariadne não largava o fio: faltou alguma coisa?",
    ),
    NOITE: (
        "Fechando o dia: você já lançou {n} coisa(s) hoje. 👏 Ficou algo de fora?",
        "Dia quase no fim e {n} lançamento(s) anotado(s). "
        "Mais alguma coisa antes de Hipnos chegar?",
    ),
}


def _frase(tabela_sem, tabela_com, periodo, usuario_id, n, dia) -> str:
    tabela = tabela_com if n else tabela_sem
    modelo = escolher(tabela[periodo], f"lembrete:{usuario_id}:{periodo}", dia.toordinal())
    return modelo.format(n=n)


def texto_push(usuario_id: int, periodo: str, n: int, dia) -> tuple[str, str]:
    """(título, corpo) da notificação."""
    corpo = _frase(PUSH_SEM_LANCAMENTO, PUSH_COM_LANCAMENTO, periodo, usuario_id, n, dia)
    return TITULO_PUSH[periodo], corpo


def texto_telegram(usuario_id: int, periodo: str, n: int, dia) -> str:
    return _frase(TELEGRAM_SEM_LANCAMENTO, TELEGRAM_COM_LANCAMENTO, periodo, usuario_id, n, dia)


def resumo_da_resposta(texto: str, limite: int = 180) -> str:
    """A resposta da assistente cabendo na notificação: sem markdown e cortada
    numa palavra inteira, com reticências."""
    limpo = " ".join(texto.replace("*", "").replace("_", "").replace("`", "").split())
    if len(limpo) <= limite:
        return limpo
    corte = limpo[: limite - 1].rsplit(" ", 1)[0].rstrip(",;:.")
    return corte + "…"
