"""Os fatos que o lembrete conhece sobre a vida financeira de uma pessoa.

`coletar(usuario, agora)` só LÊ o banco e devolve um `Contexto` imutável; quem
decide o que dizer é push/ganchos.py, e quem escreve é push/textos.py. Separar
assim deixa o `prever_lembretes` mostrar o contexto sem enviar nem gravar nada.

Duas regras herdadas do painel, e é por elas que as consultas passam por
`services.visiveis_para` e `services.com_minha_parte` em vez de filtros
próprios:

- Visibilidade: entra o compartilhado e o que é da própria pessoa, nunca o
  "só eu" de outra pessoa do espaço.
- Rateio: o que conta é a FATIA dela no gasto dividido, não o valor cheio.

Desempenho: a task roda para todo mundo duas vezes por dia, então o número de
consultas por pessoa é fixo (seis no máximo, ver `coletar`). O histórico vem
AGREGADO por dia e categoria, e todo o resto (média dos meses, padrão da
semana, consumo de limite) é conta em Python sobre essas linhas.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import Count, Max, Min, Q, Sum
from django.utils import timezone

from carteira import services
from carteira.models import Alerta, Limite, Origem, TipoTransacao, Transacao

from . import calendario
from .models import PreferenciaLembrete

ZERO = Decimal("0")
CENTAVO = Decimal("0.01")

# Abaixo disto a pessoa é "nova": estatística sem base vira palpite, e no lugar
# dela entram os ganchos de começo de conversa.
MIN_LANCAMENTOS = 10
MIN_DIAS_DE_CONTA = 14
# Padrão da semana: a categoria apareceu nesse dia da semana em pelo menos
# PADRAO_MIN das últimas PADRAO_SEMANAS semanas.
PADRAO_SEMANAS = 4
PADRAO_MIN = 3
# Média do mês: precisa de pelo menos dois dos três meses anteriores com gasto.
MESES_MEDIA = 3
MIN_MESES_MEDIA = 2
# Teto de consultas de `coletar`, qualquer que seja o tamanho do histórico.
MAX_CONSULTAS = 6


@dataclass(frozen=True)
class LimiteVisto:
    nome: str
    valor: Decimal
    gasto: Decimal
    percentual: int
    estourado: bool
    # O alerta de `carteira.tasks.verificar_limites` deste estado (perto ou
    # estourado) já saiu hoje / em outro dia deste período.
    alertado_hoje: bool = False
    alertado_antes: bool = False

    @property
    def restante(self) -> Decimal:
        return self.valor - self.gasto


@dataclass(frozen=True)
class ContaPendente:
    descricao: str
    categoria: str
    quando: str  # "hoje" ou "amanhã"


@dataclass(frozen=True)
class Ganho:
    descricao: str
    valor: Decimal
    recebido: bool


@dataclass(frozen=True)
class Contexto:
    usuario_id: int
    agora: datetime
    # -- dia
    lancados_hoje: int = 0
    lancou_ultima_hora: bool = False
    gasto_hoje: Decimal = ZERO
    categorias_hoje: tuple[str, ...] = ()
    categoria_faltando: str | None = None
    vezes_faltando: int = 0
    dias_sem_lancar: int | None = None
    # gasto compartilhado que OUTRA pessoa do espaço lançou com data de hoje
    compartilhados_hoje: int = 0
    quem_compartilhou: str = ""
    categoria_compartilhada: str = ""
    # -- mês
    gasto_mes: Decimal = ZERO
    media_mes: Decimal | None = None
    gasto_mes_passado: Decimal | None = None
    maior_categoria: tuple[str, Decimal, int] | None = None
    limites: tuple[LimiteVisto, ...] = ()
    ganho_hoje: Ganho | None = None
    contas: tuple[ContaPendente, ...] = ()
    # -- pessoa
    total_lancamentos: int = 0
    novato: bool = True
    mostrar_valores: bool = False
    ultimos_ganchos: tuple[str, ...] = ()

    @property
    def hoje(self) -> date:
        return timezone.localtime(self.agora).date()

    @property
    def dias_no_mes(self) -> int:
        return calendar.monthrange(self.hoje.year, self.hoje.month)[1]

    @property
    def dias_restantes(self) -> int:
        return self.dias_no_mes - self.hoje.day

    @property
    def feriado(self) -> str | None:
        return calendario.feriado(self.hoje)

    @property
    def vespera(self) -> str | None:
        return calendario.vespera_de(self.hoje)

    @property
    def epoca(self) -> str | None:
        return calendario.epoca(self.hoje)

    @property
    def ritmo(self) -> int | None:
        """Quanto o mês está acima (+) ou abaixo (-) da média dos meses
        anteriores no mesmo dia, em %. None sem base para comparar."""
        if self.novato or not self.media_mes:
            return None
        return round((self.gasto_mes / self.media_mes - 1) * 100)

    @property
    def projecao(self) -> Decimal | None:
        """Fechamento do mês no ritmo atual (linear). Só com histórico."""
        if self.novato or not self.gasto_mes:
            return None
        return (self.gasto_mes / self.hoje.day * self.dias_no_mes).quantize(Decimal("0.01"))


@dataclass(frozen=True)
class _Linha:
    """Uma linha do histórico agregado de despesas realizadas: dia ×
    categoria × quem lançou."""

    data: date
    categoria_id: int | None
    categoria: str
    compartilhada: bool
    autor_id: int | None
    autor: str
    total: Decimal
    n: int
    fixa: bool = False


def _mes(referencia: date, para_tras: int) -> tuple[date, date]:
    indice = referencia.year * 12 + referencia.month - 1 - para_tras
    return services.limites_do_mes(date(indice // 12, indice % 12 + 1, 1))


def _soma(linhas, inicio: date, fim: date, categoria_id=None) -> Decimal:
    return sum(
        (
            linha.total
            for linha in linhas
            if inicio <= linha.data <= fim
            and (categoria_id is None or linha.categoria_id == categoria_id)
        ),
        ZERO,
    )


def coletar(usuario, agora: datetime | None = None) -> Contexto:
    """Os fatos de `usuario` no instante `agora` (padrão: agora mesmo).

    Consultas, sempre as mesmas: preferência, autoria, limites, histórico
    agregado, pendências de hoje/amanhã e, só se algum limite passou do
    ponto de alerta, os alertas já enviados.
    """
    agora = agora or timezone.now()
    hoje = timezone.localtime(agora).date()

    preferencia = PreferenciaLembrete.de(usuario)
    autoria = _autoria(usuario, agora, hoje)
    novato = (
        autoria["total"] < MIN_LANCAMENTOS
        or (hoje - timezone.localtime(usuario.date_joined).date()).days < MIN_DIAS_DE_CONTA
    )

    limites = list(
        Limite.objects.filter(espaco_id=usuario.espaco_id, ativo=True).select_related("categoria")
    )
    linhas = _historico(usuario, agora, hoje, limites)
    vistos = _limites_vistos(usuario, hoje, limites, linhas)

    do_dia = _do_dia(usuario, hoje, linhas)
    faltando, vezes = (None, 0) if novato else _categoria_faltando(usuario, hoje, linhas, autoria)
    ultima = autoria["ultima"]

    return Contexto(
        usuario_id=usuario.pk,
        agora=agora,
        lancados_hoje=autoria["hoje"],
        lancou_ultima_hora=bool(autoria["hora"]),
        categoria_faltando=faltando,
        vezes_faltando=vezes,
        dias_sem_lancar=(hoje - timezone.localtime(ultima).date()).days if ultima else None,
        **do_dia,
        **_do_mes(hoje, linhas),
        limites=tuple(vistos),
        **_pendencias(usuario, hoje),
        total_lancamentos=autoria["total"],
        novato=novato,
        mostrar_valores=preferencia.mostrar_valores,
        ultimos_ganchos=tuple(preferencia.ultimos_ganchos or ()),
    )


def _autoria(usuario, agora: datetime, hoje: date) -> dict:
    """O que a pessoa DIGITOU: contagem pela data de criação, não do gasto
    ("ontem gastei 30" anotado hoje é trabalho de hoje). As previstas que o
    recorrente materializa não contam: ninguém digitou aquilo."""
    inicio_do_dia = timezone.make_aware(datetime.combine(hoje, time.min))
    return (
        Transacao.objects.filter(espaco_id=usuario.espaco_id, autor=usuario, criada_em__lte=agora)
        .exclude(origem=Origem.RECORRENTE)
        .aggregate(
            total=Count("id"),
            ultima=Max("criada_em"),
            primeira_data=Min("data"),
            hoje=Count("id", filter=Q(criada_em__gte=inicio_do_dia)),
            hora=Count("id", filter=Q(criada_em__gte=agora - timedelta(hours=1))),
        )
    )


def _historico(usuario, agora: datetime, hoje: date, limites) -> list[_Linha]:
    """Despesas realizadas, agregadas por dia e categoria, desde o começo do
    terceiro mês anterior até o fim do mês (ou da janela de algum limite
    temporário, para o consumo dele bater com `services.consumo_do_limite`)."""
    inicio = _mes(hoje, MESES_MEDIA)[0]
    fim = services.limites_do_mes(hoje)[1]
    for limite in limites:
        if limite.temporario and limite.inicio and limite.fim:
            inicio, fim = min(inicio, limite.inicio), max(fim, limite.fim)

    consulta = Transacao.objects.filter(
        espaco_id=usuario.espaco_id,
        tipo=TipoTransacao.DESPESA,
        prevista=False,
        data__gte=inicio,
        data__lte=fim,
        # Em produção não muda nada; no `prever_lembretes` com data passada,
        # esconde o que só foi digitado depois daquele instante.
        criada_em__lte=agora,
    )
    agregado = (
        services.com_minha_parte(services.visiveis_para(consulta, usuario), usuario)
        .values(
            "data",
            "categoria_id",
            "categoria__nome",
            "categoria__fixa",
            "compartilhada",
            "autor_id",
            "autor__first_name",
            "autor__username",
        )
        .annotate(total=Sum("minha_parte"), n=Count("id"))
        .order_by()
    )
    return [
        _Linha(
            data=linha["data"],
            categoria_id=linha["categoria_id"],
            categoria=linha["categoria__nome"] or "Sem categoria",
            compartilhada=linha["compartilhada"],
            autor_id=linha["autor_id"],
            autor=linha["autor__first_name"] or linha["autor__username"] or "",
            total=(linha["total"] or ZERO).quantize(CENTAVO),
            n=linha["n"],
            fixa=bool(linha["categoria__fixa"]),
        )
        for linha in agregado
    ]


def _do_dia(usuario, hoje: date, linhas) -> dict:
    de_hoje = [linha for linha in linhas if linha.data == hoje]
    por_categoria: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for linha in de_hoje:
        por_categoria[linha.categoria] += linha.total
    dos_outros = [
        linha for linha in de_hoje if linha.compartilhada and linha.autor_id != usuario.pk
    ]
    return {
        "gasto_hoje": sum(por_categoria.values(), ZERO),
        "categorias_hoje": tuple(sorted(por_categoria, key=lambda c: -por_categoria[c])),
        "compartilhados_hoje": sum(linha.n for linha in dos_outros),
        "quem_compartilhou": dos_outros[0].autor if dos_outros else "",
        "categoria_compartilhada": dos_outros[0].categoria if dos_outros else "",
    }


def _do_mes(hoje: date, linhas) -> dict:
    inicio, _ = services.limites_do_mes(hoje)
    gasto_mes = _soma(linhas, inicio, hoje)

    # Média dos meses anteriores ATÉ O MESMO DIA: comparar o dia 10 com o mês
    # fechado faria todo começo de mês parecer econômico.
    anteriores = []
    for para_tras in range(1, MESES_MEDIA + 1):
        ini, fim = _mes(hoje, para_tras)
        if _soma(linhas, ini, fim):
            anteriores.append(_soma(linhas, ini, ini.replace(day=min(hoje.day, fim.day))))
    media = (
        (sum(anteriores, ZERO) / len(anteriores)).quantize(Decimal("0.01"))
        if len(anteriores) >= MIN_MESES_MEDIA
        else None
    )

    passado_ini, passado_fim = _mes(hoje, 1)
    passado = _soma(linhas, passado_ini, passado_fim)

    # Só as variáveis: "aluguel é o que mais pesa" não conta nada de novo.
    por_categoria: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for linha in linhas:
        if inicio <= linha.data <= hoje and not linha.fixa:
            por_categoria[linha.categoria] += linha.total
    maior = None
    if por_categoria and gasto_mes:
        nome = max(por_categoria, key=lambda c: (por_categoria[c], c))
        maior = (nome, por_categoria[nome], int(por_categoria[nome] / gasto_mes * 100))

    return {
        "gasto_mes": gasto_mes,
        "media_mes": media,
        "gasto_mes_passado": passado or None,
        "maior_categoria": maior,
    }


def _categoria_faltando(usuario, hoje: date, linhas, autoria) -> tuple[str | None, int]:
    """A categoria que a pessoa costuma lançar neste dia da semana e que
    ainda não apareceu hoje. Só com padrão forte e histórico de semanas."""
    primeira = autoria["primeira_data"]
    if primeira is None or primeira > hoje - timedelta(weeks=PADRAO_SEMANAS):
        return None, 0
    semanas = {hoje - timedelta(weeks=k) for k in range(1, PADRAO_SEMANAS + 1)}
    dias_por_categoria: dict[str, set[date]] = defaultdict(set)
    hoje_tem = set()
    for linha in linhas:
        if linha.autor_id != usuario.pk:
            continue
        if linha.data in semanas:
            dias_por_categoria[linha.categoria].add(linha.data)
        elif linha.data == hoje:
            hoje_tem.add(linha.categoria)
    fortes = [
        (len(dias), nome)
        for nome, dias in dias_por_categoria.items()
        if len(dias) >= PADRAO_MIN and nome not in hoje_tem
    ]
    if not fortes:
        return None, 0
    vezes, nome = max(fortes)
    return nome, vezes


def _consumo(limite, hoje: date, linhas) -> tuple:
    """(limite, gasto, percentual) pelos olhos da pessoa, com a mesma janela
    de `services.consumo_do_limite`: o temporário conta do início ao fim, o
    mensal conta o mês. Sem categoria, é o teto geral e soma todas."""
    inicio, fim = limite.inicio, limite.fim
    if not (limite.temporario and inicio and fim):
        inicio, fim = services.limites_do_mes(hoje)
    gasto = _soma(linhas, inicio, fim, limite.categoria_id)
    return limite, gasto, int(gasto / limite.valor * 100) if limite.valor else 0


def _limites_vistos(usuario, hoje: date, limites, linhas) -> list[LimiteVisto]:
    """Os limites que passaram do ponto de alerta, e se o alerta de
    `carteira.tasks.verificar_limites` já saiu para a pessoa."""
    perto = [
        (limite, gasto, percentual)
        for limite, gasto, percentual in (_consumo(limite, hoje, linhas) for limite in limites)
        if percentual >= settings.LIMITE_ALERTA_PERCENTUAL
    ]
    if not perto:
        return []

    enviados = _alertas_de_limite(usuario, [limite for limite, _, _ in perto])
    vistos = []
    for limite, gasto, percentual in perto:
        estourado = gasto > limite.valor
        tipo = Alerta.Tipo.LIMITE_ESTOURADO if estourado else Alerta.Tipo.LIMITE_PROXIMO
        datas = [
            timezone.localtime(a["enviado_em"]).date()
            for a in enviados[(f"limite:{limite.pk}:{usuario.pk}", tipo)]
            if limite.temporario or a["referencia"] == f"{hoje:%Y-%m}"
        ]
        vistos.append(
            LimiteVisto(
                nome=limite.categoria.nome if limite.categoria else (limite.rotulo or "Geral"),
                valor=limite.valor,
                gasto=gasto,
                percentual=percentual,
                estourado=estourado,
                alertado_hoje=hoje in datas,
                alertado_antes=any(d < hoje for d in datas),
            )
        )
    # O mais grave primeiro: estourado, depois o de maior percentual.
    return sorted(vistos, key=lambda v: (not v.estourado, -v.percentual, v.nome))


def _alertas_de_limite(usuario, limites) -> dict:
    """Alertas de limite que de fato saíram para a pessoa, por (chave, tipo).
    Mesmas chave e referência de `carteira.tasks._avisar_limite`."""
    enviados = defaultdict(list)
    for alerta in Alerta.objects.filter(
        espaco_id=usuario.espaco_id,
        chave__in=[f"limite:{limite.pk}:{usuario.pk}" for limite in limites],
        tipo__in=[Alerta.Tipo.LIMITE_PROXIMO, Alerta.Tipo.LIMITE_ESTOURADO],
        adiado=False,
    ).values("chave", "tipo", "referencia", "enviado_em"):
        enviados[(alerta["chave"], alerta["tipo"])].append(alerta)
    return enviados


def _pendencias(usuario, hoje: date) -> dict:
    """Conta a pagar vencendo hoje/amanhã e o ganho (salário) de hoje."""
    amanha = hoje + timedelta(days=1)
    consulta = Transacao.objects.filter(
        espaco_id=usuario.espaco_id, data__in=[hoje, amanha]
    ).filter(Q(tipo=TipoTransacao.DESPESA, pago=False) | Q(tipo=TipoTransacao.RECEITA, data=hoje))
    linhas = (
        services.com_minha_parte(services.visiveis_para(consulta, usuario), usuario)
        .values("tipo", "descricao", "categoria__nome", "data", "prevista", "origem", "minha_parte")
        .order_by("data", "pk")
    )
    contas, previstos, recebidos, avulsos = [], [], [], []
    for linha in linhas:
        if linha["tipo"] == TipoTransacao.DESPESA:
            contas.append(
                ContaPendente(
                    descricao=linha["descricao"],
                    categoria=linha["categoria__nome"] or "",
                    quando="hoje" if linha["data"] == hoje else "amanhã",
                )
            )
            continue
        ganho = Ganho(linha["descricao"], linha["minha_parte"], recebido=not linha["prevista"])
        if linha["origem"] != Origem.RECORRENTE:
            avulsos.append(ganho)
        elif linha["prevista"]:
            previstos.append(ganho)
        else:
            recebidos.append(ganho)  # a prevista que a pessoa marcou como recebida
    # Só ganho RECORRENTE vira assunto. Um avulso no mesmo dia de uma prevista
    # é a pessoa lançando à mão o que caiu, com a prevista ficando para trás.
    if previstos and avulsos:
        recebidos.append(avulsos[0])
    escolhidos = recebidos or previstos
    return {"contas": tuple(contas), "ganho_hoje": escolhidos[0] if escolhidos else None}
