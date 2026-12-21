"""O calendário que o lembrete enxerga: feriados nacionais e épocas do ano.

Sem dependência nova: os feriados fixos são uma tabela, e os móveis saem da
Páscoa, calculada pelo algoritmo de Meeus/Jones/Butcher (gregoriano, vale para
qualquer ano depois de 1583). Carnaval e Corpus Christi são ponto facultativo
na lei federal, mas entram aqui porque é assim que o país vive esses dias: o
gasto muda igual.

As épocas são janelas em que o bolso costuma ter assunto próprio (presentes em
dezembro, IPVA em janeiro, Black Friday). Cada uma tem um código, e o texto
mora em push/frases.py.
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import cache

FIXOS: dict[tuple[int, int], str] = {
    (1, 1): "Confraternização Universal",
    (4, 21): "Tiradentes",
    (5, 1): "Dia do Trabalho",
    (9, 7): "Independência",
    (10, 12): "Nossa Senhora Aparecida",
    (11, 2): "Finados",
    (11, 15): "Proclamação da República",
    # Nacional desde a Lei 14.759/2023.
    (11, 20): "Dia da Consciência Negra",
    (12, 25): "Natal",
}

DOMINGO = 6
SEXTA = 4


def pascoa(ano: int) -> date:
    """Domingo de Páscoa (Meeus/Jones/Butcher). Os nomes das variáveis são os
    do algoritmo publicado, para dar pra conferir linha a linha."""
    a = ano % 19
    b, c = divmod(ano, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    el = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * el) // 451
    mes, dia = divmod(h + el - 7 * m + 114, 31)
    return date(ano, mes, dia + 1)


@cache
def feriados(ano: int) -> dict[date, str]:
    """Feriados nacionais do ano, fixos e móveis."""
    tabela = {date(ano, mes, dia): nome for (mes, dia), nome in FIXOS.items()}
    p = pascoa(ano)
    tabela[p - timedelta(days=48)] = "Carnaval"
    tabela[p - timedelta(days=47)] = "Carnaval"
    tabela[p - timedelta(days=2)] = "Sexta-feira Santa"
    tabela[p] = "Páscoa"
    tabela[p + timedelta(days=60)] = "Corpus Christi"
    return tabela


def feriado(dia: date) -> str | None:
    return feriados(dia.year).get(dia)


def vespera_de(dia: date) -> str | None:
    """O feriado de amanhã, se hoje for a véspera dele."""
    return feriado(dia + timedelta(days=1))


def _enesimo(ano: int, mes: int, dia_semana: int, n: int) -> date:
    primeiro = date(ano, mes, 1)
    deslocamento = (dia_semana - primeiro.weekday()) % 7
    return primeiro + timedelta(days=deslocamento + 7 * (n - 1))


def dia_das_maes(ano: int) -> date:
    """Segundo domingo de maio."""
    return _enesimo(ano, 5, DOMINGO, 2)


def dia_dos_pais(ano: int) -> date:
    """Segundo domingo de agosto."""
    return _enesimo(ano, 8, DOMINGO, 2)


def black_friday(ano: int) -> date:
    """Última sexta-feira de novembro."""
    ultimo = date(ano, 11, 30)
    return ultimo - timedelta(days=(ultimo.weekday() - SEXTA) % 7)


def _na_semana_de(dia: date, alvo: date) -> bool:
    """Do sexto dia antes até o próprio dia: a semana em que se compra."""
    return alvo - timedelta(days=6) <= dia <= alvo


def epoca(dia: date) -> str | None:
    """Código da época do ano, ou None. As datas comemorativas vêm antes das
    janelas largas: na semana do Dia dos Pais, é dele que se fala."""
    ano = dia.year
    if _na_semana_de(dia, dia_das_maes(ano)):
        return "maes"
    if _na_semana_de(dia, dia_dos_pais(ano)):
        return "pais"
    if black_friday(ano) - timedelta(days=4) <= dia <= black_friday(ano):
        return "black_friday"
    janelas = (
        ((12, 1), (12, 23), "natal"),
        ((12, 26), (12, 31), "reveillon"),
        ((1, 2), (1, 31), "janeiro"),
        ((2, 1), (2, 15), "volta_aulas"),
        ((7, 25), (8, 5), "volta_aulas"),
    )
    for (mes_ini, dia_ini), (mes_fim, dia_fim), codigo in janelas:
        if date(ano, mes_ini, dia_ini) <= dia <= date(ano, mes_fim, dia_fim):
            return codigo
    return None
