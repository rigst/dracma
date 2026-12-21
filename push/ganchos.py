"""Do que o lembrete fala: os ganchos candidatos e a escolha do melhor.

Regras, e não IA, de propósito: é barato (roda para todo mundo duas vezes por
dia), dá para testar caso a caso, e num app financeiro não existe o risco de
um modelo inventar um número. Cada detector olha o `Contexto` e devolve um
`Gancho` (ou nada); o texto de cada um mora em push/frases.py.

Prioridade, da mais alta para a mais baixa (o número é o que ordena):

    100 conta vencendo e ainda em aberto (só à noite: de manhã o lembrete de
        vencimento das 9h acabou de sair, e repetir seria ruído)
     90 limite estourado ou perto (e mais leve se o alerta saiu hoje)
     80 dia de salário (previsto ou já recebido)
     70 categoria de costume que não apareceu hoje
     60 ritmo do mês muito fora da média (25% ou mais)
     55 pessoa nova (começo de conversa, no lugar da estatística)
     52 limite cujo alerta já saiu em outro dia (segue valendo, mas não manda)
     50 fim de mês / início de mês
     42 feriado hoje, 41 véspera, 40 época do ano
     45 silêncio longo (4 dias ou mais sem lançar nada)
     35 outra pessoa do espaço lançou gasto da casa hoje
     30 silêncio (2 ou 3 dias sem lançar nada)
     15 dia da semana (segunda, sexta, sábado, domingo)
      0 genérico (o lembrete de antes, pela contagem do dia)

Anti-repetição, em dois degraus: o principal nunca é o mesmo gancho do envio
anterior da mesma pessoa (o genérico é a exceção, porque ele é o que sobra), e o
que abriu algum dos últimos envios (tasks.MEMORIA_GANCHOS, três dias) fica
"cansado" e vai para depois do genérico, a não ser que tenha prazo (conta,
salário). Assim um limite estourado volta a abrir o lembrete a cada três ou
quatro dias, e não um sim, outro não, o mês inteiro. No Telegram entra
um segundo fato curto, de outro eixo (dia, mês, calendário), quando houver:
"o fato do dia e o fato do mês" lado a lado.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from .contexto import PADRAO_SEMANAS, Contexto
from .textos import NOITE, curto

# Eixos: o complemento precisa ser de outro, senão diz duas vezes a mesma coisa.
DIA, MES, CALENDARIO, CONTA = "dia", "mes", "calendario", "conta"

RITMO_FORA = 25
RITMO_DESDE_O_DIA = 7
SILENCIO_DIAS = 2
SILENCIO_LONGO = 4
FIM_DE_MES_DIAS = 3  # dias restantes: do dia 28 em diante num mês de 31
INICIO_DE_MES_DIAS = 3
DIAS_DA_SEMANA = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")
MESES = (
    "janeiro",
    "fevereiro",
    "março",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
)
GENERICO = "generico"
# Têm prazo de um ou dois dias: podem abrir de novo mesmo tendo aberto há
# pouco (só não dois envios seguidos). "Vence amanhã" à noite e "vence hoje"
# na noite seguinte são os dois avisos certos.
INSISTENTES = frozenset({"conta", "salario_previsto", "salario_recebido"})


def _plural(n: int, singular: str, plural: str) -> str:
    return f"{n} {singular if n == 1 else plural}"


@dataclass(frozen=True)
class Gancho:
    codigo: str
    prioridade: int
    eixo: str
    # Campos do texto sem dinheiro (podem ir para a tela bloqueada).
    fatos: dict = field(default_factory=dict)
    # Valores em R$: só Telegram, ou push com "mostrar valores".
    valores: dict = field(default_factory=dict)
    # O valor que o push mostra entre parênteses quando a pessoa permitiu.
    quanto: Decimal | None = None
    # O que o {quanto} é, quando não for óbvio: " (projeção: R$ 3.200,00)".
    rotulo_quanto: str = ""
    # Tabela de frases, quando o mesmo gancho tem variações (com e sem dado).
    texto: str = ""
    # Pode entrar como segundo fato, no Telegram.
    complemento: bool = False
    # Só existe como complemento, nunca abre a mensagem.
    so_complemento: bool = False

    @property
    def tabela(self) -> str:
        return self.texto or self.codigo


def _conta(ctx: Contexto, periodo: str):
    if periodo != NOITE or not ctx.contas:
        return None
    conta = ctx.contas[0]
    # A descrição ("Psicóloga") diz mais que a categoria: só vai pro Telegram.
    alvo = f"a conta de {curto(conta.categoria)}" if conta.categoria else "uma conta"
    return Gancho(
        "conta",
        100,
        CONTA,
        fatos={"desc": conta.descricao, "alvo": alvo, "quando": conta.quando},
    )


def _limite(ctx: Contexto, periodo: str):
    if not ctx.limites:
        return None
    lim = ctx.limites[0]
    fatos = {"cat": lim.nome, "pct": lim.percentual}
    valores = {"gasto": lim.gasto, "teto": lim.valor, "restante": abs(lim.restante)}
    if lim.alertado_hoje:
        return Gancho("limite_leve", 90, MES, fatos, valores, quanto=lim.gasto)
    codigo = "limite_estourado" if lim.estourado else "limite_perto"
    prioridade = 52 if lim.alertado_antes else 90
    return Gancho(codigo, prioridade, MES, fatos, valores, quanto=lim.gasto)


def _salario(ctx: Contexto, periodo: str):
    ganho = ctx.ganho_hoje
    if ganho is None:
        return None
    codigo = "salario_recebido" if ganho.recebido else "salario_previsto"
    return Gancho(
        codigo, 80, MES, {"desc": ganho.descricao}, {"valor": ganho.valor}, quanto=ganho.valor
    )


def _faltando(ctx: Contexto, periodo: str):
    if not ctx.categoria_faltando:
        return None
    dia = ctx.hoje.weekday()
    masculino = dia >= 5  # sábado e domingo
    return Gancho(
        "categoria_faltando",
        70,
        DIA,
        {
            "cat": ctx.categoria_faltando,
            "semana": DIAS_DA_SEMANA[dia],
            "vezes": ctx.vezes_faltando,
            "freq": (
                f"nas últimas {PADRAO_SEMANAS}"
                if ctx.vezes_faltando >= PADRAO_SEMANAS
                else f"em {ctx.vezes_faltando} das últimas {PADRAO_SEMANAS}"
            ),
            "Toda": "Todo" if masculino else "Toda",
            "Nas": "Nos" if masculino else "Nas",
        },
    )


def _ritmo(ctx: Contexto, periodo: str):
    ritmo = ctx.ritmo
    # Nos primeiros dias, um aluguel adiantado ou atrasado vira 80% "fora".
    if ritmo is None or abs(ritmo) < RITMO_FORA or ctx.hoje.day < RITMO_DESDE_O_DIA:
        return None
    return Gancho(
        "ritmo_acima" if ritmo > 0 else "ritmo_abaixo",
        60,
        MES,
        {"pct": abs(ritmo), "dia": ctx.hoje.day},
        {"gasto": ctx.gasto_mes, "media": ctx.media_mes},
        quanto=ctx.gasto_mes,
        rotulo_quanto="no mês",
        complemento=True,
    )


def _novato(ctx: Contexto, periodo: str):
    if not ctx.novato:
        return None
    n = ctx.total_lancamentos
    fatos = {"n": n, "lancs": _plural(n, "lançamento", "lançamentos")}
    return Gancho("novato" if n else "novato_zero", 55, DIA, fatos)


def _fim_ou_inicio(ctx: Contexto, periodo: str):
    hoje = ctx.hoje
    if ctx.dias_restantes <= FIM_DE_MES_DIAS:
        restam = ctx.dias_restantes
        fim = (
            "Hoje é o último dia do mês"
            if restam == 0
            else (
                "Falta 1 dia pro mês acabar"
                if restam == 1
                else f"Faltam {restam} dias pro mês acabar"
            )
        )
        projecao = ctx.projecao
        return Gancho(
            "fim_de_mes",
            50,
            CALENDARIO,
            {"fim": fim},
            {"projecao": projecao, "gasto": ctx.gasto_mes} if projecao else {},
            quanto=projecao,
            rotulo_quanto="projeção",
            texto="fim_de_mes_projecao" if projecao else "fim_de_mes",
        )
    if hoje.day <= INICIO_DE_MES_DIAS:
        passado = ctx.gasto_mes_passado if not ctx.novato else None
        mes, anterior = MESES[hoje.month - 1], MESES[(hoje.month - 2) % 12]
        return Gancho(
            "inicio_de_mes",
            50,
            CALENDARIO,
            {
                "mes": mes,
                "Mes": mes.capitalize(),
                "anterior": anterior,
                "Anterior": anterior.capitalize(),
            },
            {"passado": passado} if passado else {},
            quanto=passado,
            rotulo_quanto=anterior,
            texto="inicio_de_mes_passado" if passado else "inicio_de_mes",
        )
    return None


def _calendario(ctx: Contexto, periodo: str):
    if ctx.feriado:
        return Gancho("feriado", 42, CALENDARIO, {"feriado": ctx.feriado})
    if ctx.vespera:
        return Gancho("vespera", 41, CALENDARIO, {"feriado": ctx.vespera})
    if ctx.epoca:
        return Gancho(f"epoca_{ctx.epoca}", 40, CALENDARIO)
    return None


def _compartilhado(ctx: Contexto, periodo: str):
    if not ctx.compartilhados_hoje:
        return None
    return Gancho(
        "compartilhado",
        35,
        DIA,
        {
            "n": ctx.compartilhados_hoje,
            "gastos": _plural(ctx.compartilhados_hoje, "gasto", "gastos"),
            "lancs": _plural(ctx.compartilhados_hoje, "lançamento", "lançamentos"),
            "quem": ctx.quem_compartilhou or "Alguém do espaço",
            "cat": ctx.categoria_compartilhada,
        },
        complemento=True,
    )


def _silencio(ctx: Contexto, periodo: str):
    dias = ctx.dias_sem_lancar
    if dias is None or dias < SILENCIO_DIAS or ctx.lancados_hoje:
        return None
    # Silêncio longo passa à frente do feriado e da época: falar de presente
    # de Natal a quem sumiu há quase uma semana é falar sozinho.
    prioridade = 45 if dias >= SILENCIO_LONGO else 30
    return Gancho("silencio", prioridade, DIA, {"dias": dias})


def _semana(ctx: Contexto, periodo: str):
    codigo = {0: "semana_segunda", 4: "semana_sexta", 5: "semana_sabado", 6: "semana_domingo"}
    dia = ctx.hoje.weekday()
    return Gancho(codigo[dia], 15, CALENDARIO) if dia in codigo else None


def _resumo_do_dia(ctx: Contexto, periodo: str):
    if not ctx.gasto_hoje:
        return None
    return Gancho(
        "resumo_dia",
        10,
        DIA,
        {"n": len(ctx.categorias_hoje), "cat": ctx.categorias_hoje[0]},
        {"valor": ctx.gasto_hoje},
        complemento=True,
        so_complemento=True,
    )


def _maior_categoria(ctx: Contexto, periodo: str):
    if ctx.novato or not ctx.maior_categoria or ctx.hoje.day < 5:
        return None
    nome, total, percentual = ctx.maior_categoria
    return Gancho(
        "maior_categoria",
        12,
        MES,
        {"cat": nome, "pct": percentual},
        {"valor": total},
        complemento=True,
        so_complemento=True,
    )


def _generico(ctx: Contexto, periodo: str):
    n = ctx.lancados_hoje
    fatos = {
        "n": n,
        "lancs": _plural(n, "lançamento", "lançamentos"),
        "coisas": _plural(n, "coisa", "coisas"),
    }
    return Gancho(GENERICO, 0, DIA, fatos, texto=f"generico_{'com' if n else 'sem'}_{periodo}")


DETECTORES = (
    _conta,
    _limite,
    _salario,
    _faltando,
    _ritmo,
    _novato,
    _fim_ou_inicio,
    _calendario,
    _compartilhado,
    _silencio,
    _semana,
    _resumo_do_dia,
    _maior_categoria,
    _generico,
)


def candidatos(ctx: Contexto, periodo: str) -> list[Gancho]:
    """Todos os ganchos que valem agora, do mais forte ao mais fraco."""
    achados = [g for g in (detector(ctx, periodo) for detector in DETECTORES) if g]
    return sorted(achados, key=lambda g: -g.prioridade)


def _cansado(gancho: Gancho, ctx: Contexto) -> bool:
    """Abriu algum dos últimos envios e não é dos que têm prazo. Cansado vai
    para depois até do genérico: sem isso, um limite estourado no dia 3
    abriria um lembrete sim, outro não, até o fim do mês."""
    return (
        gancho.codigo in ctx.ultimos_ganchos
        and gancho.codigo not in INSISTENTES
        and gancho.codigo != GENERICO
    )


def escolher_ganchos(ctx: Contexto, periodo: str) -> list[Gancho]:
    """O principal e, se houver, um complemento de outro eixo (máximo dois)."""
    lista = candidatos(ctx, periodo)
    anterior = ctx.ultimos_ganchos[0] if ctx.ultimos_ganchos else None
    abre = sorted(
        (
            g
            for g in lista
            if not g.so_complemento and (g.codigo != anterior or g.codigo == GENERICO)
        ),
        key=lambda g: (_cansado(g, ctx), -g.prioridade),
    )
    principal = abre[0]
    complemento = next(
        (g for g in lista if g.complemento and g.eixo != principal.eixo and g is not principal),
        None,
    )
    return [principal, complemento] if complemento else [principal]
