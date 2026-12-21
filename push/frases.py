"""As frases de cada gancho do lembrete (push/ganchos.py), por canal.

Só dados: quem escolhe e monta é push/textos.py. Três tabelas por gancho, com
pelo menos três frases cada, para a rotação diária de `escolher` ter por onde
andar:

- TELEGRAM: pode citar R$ ({valor}, {gasto}, {teto}, {restante}, {media},
  {projecao}, {passado}). Uma frase, sem Markdown.
- PUSH: tela bloqueada. NUNCA usa os campos de dinheiro; o único jeito de um
  valor entrar é o {quanto}, que sai vazio a não ser que a pessoa tenha
  ligado "Mostrar valores na notificação". Escreva a frase de modo que ela
  fique certa com e sem ele.
- TITULO: título do push, até 40 caracteres.

O convite para responder e a pitada de mitologia NÃO entram aqui: textos.py
põe os dois no fim, nessa ordem (o dado primeiro, o mito depois, o convite por
último), como manda carteira/vozes.py.
"""

from __future__ import annotations

from carteira import vozes

# -- convites (sempre o fim da mensagem) --------------------------------------

RESPONDE = "Responde aqui."

CONVITE_TELEGRAM = (
    "Me conta que eu anoto.",
    "Responde aqui com o que gastou.",
    "Me manda do jeito que vier, tipo “almoço 32”, que eu anoto.",
    "É só responder aqui, um gasto por mensagem ou tudo junto.",
)

CONVITE_PUSH = ("Me conta?", RESPONDE, "Me conta que eu anoto.")

CONVITE_TELEGRAM_ESPECIAL = {
    "conta": (
        "Se já pagou, me conta que eu dou baixa.",
        "Já pagou? Responde aqui que eu marco.",
        "Me avisa quando pagar que eu dou baixa.",
    ),
    "salario_previsto": (
        "Caiu? Me conta que eu marco como recebido.",
        "Quando entrar, responde aqui que eu registro.",
        "Se já caiu, me avisa que eu dou baixa.",
    ),
    "novato_zero": (
        "É só responder aqui.",
        "Me conta e eu anoto.",
        "Responde aqui quando quiser.",
    ),
}

CONVITE_PUSH_ESPECIAL = {
    "conta": ("Já pagou? Me conta.", RESPONDE, "Me avisa?"),
    "salario_previsto": ("Caiu? Me conta.", RESPONDE, "Me avisa?"),
}

# -- mitologia (às vezes: as vazias são os dias sem) --------------------------

MITOS = (
    "",
    "Mnemósine, a deusa da memória, aprovaria.",
    "",
    "Hermes, deus dos comerciantes, anotaria na hora.",
    "",
    "Ariadne não largava o fio, e o caderno também não.",
)

MITOS_ESPECIAIS = {
    "conta": ("",),
    "limite_leve": ("",),
    "limite_estourado": vozes.ESTOUROU,
    "limite_perto": vozes.PERTO,
    "ritmo_abaixo": vozes.MES_NO_AZUL,
    "ritmo_acima": ("", "Ícaro também achou que dava pra subir mais um pouco.", ""),
    "salario_recebido": ("", "Midas ficaria de olho no destino dele.", ""),
}

# -- genérico (o lembrete de antes, pela contagem do dia) ---------------------

TELEGRAM: dict[str, tuple[str, ...]] = {
    "generico_sem_almoco": (
        "Hora do almoço por aqui. 🍽️ Já saiu algum dinheiro hoje?",
        "Meio do dia, e o caderno ainda está em branco.",
        "Hora do almoço. Café, almoço, transporte: o que já rolou hoje?",
    ),
    "generico_sem_noite": (
        "Fechando o dia. 🌙 Como foi?",
        "Dia chegando ao fim, e o caderno ainda não viu nada de hoje.",
        "Noite chegando. Teve algum gasto hoje?",
    ),
    "generico_com_almoco": (
        "Hora do almoço. Já tenho {lancs} de hoje no caderno.",
        "Meio do dia, {lancs} no caderno.",
        "Até agora, {lancs} hoje. Faltou algo da manhã?",
    ),
    "generico_com_noite": (
        "Fechando o dia: você já lançou {coisas} hoje. 👏",
        "Dia quase no fim e {lancs} no caderno.",
        "Hoje já tem {lancs}. Ficou algo de fora?",
    ),
    # -- contas e limites --
    "conta": (
        "{desc} vence {quando} e ainda aparece em aberto aqui.",
        "Pelo meu caderno, {desc} vence {quando} e ainda não foi marcado como pago.",
        "Ficou pendente: {desc}, com vencimento {quando}.",
    ),
    "limite_estourado": (
        "Você passou do limite de {cat}: {gasto} de {teto} ({pct}%).",
        "{cat} estourou o teto do mês: {pct}%, {restante} acima de {teto}.",
        "O limite de {cat} ficou para trás: {gasto} contra {teto}.",
    ),
    "limite_perto": (
        "{cat} já está em {pct}% do limite: sobram {restante} de {teto}.",
        "Atenção em {cat}: {gasto} de {teto} ({pct}%).",
        "O limite de {cat} chegou a {pct}%, restam {restante}.",
    ),
    "limite_leve": (
        "Sobre o aviso de hoje: {cat} segue em {pct}% do limite.",
        "Aquele alerta de {cat} continua valendo ({pct}%), sem drama.",
        "{cat} segue em {pct}% do limite, como avisei mais cedo.",
    ),
    # -- dinheiro entrando --
    "salario_previsto": (
        "Dia de receber: {desc}, {valor} previstos pra hoje.",
        "Pelo calendário, entra hoje: {desc} ({valor}).",
        "Previsto pra hoje: {desc}, {valor}.",
    ),
    "salario_recebido": (
        "Já entrou hoje: {desc}, {valor} no caderno.",
        "Entrada registrada: {desc}, {valor}. Bom dia pra separar o que já tem destino.",
        "Caiu hoje: {desc}, {valor}.",
    ),
    # -- hábitos e ritmo --
    "categoria_faltando": (
        "{Toda} {semana} costuma ter {cat} no caderno, e hoje ainda não apareceu.",
        "{cat} apareceu {freq} {semana}s, e hoje nada por enquanto.",
        "{Nas} últimas {semana}s teve {cat} quase sempre. Hoje passou batido ou ainda vem?",
    ),
    "ritmo_acima": (
        "Até o dia {dia}, o mês soma {gasto}, {pct}% acima da sua média no mesmo ponto ({media}).",
        "O mês está correndo {pct}% acima do costume: {gasto} contra {media} "
        "na média até o dia {dia}.",
        "Ritmo puxado: {pct}% acima da média pra esta altura do mês ({gasto} até agora).",
    ),
    "ritmo_abaixo": (
        "Até o dia {dia}, o mês soma {gasto}, {pct}% abaixo da sua média ({media}).",
        "Mês {pct}% abaixo do costume pra esta altura ({gasto} até agora). "
        "Economia de verdade ou gasto sem anotar?",
        "O ritmo do mês está {pct}% abaixo da média: {gasto} contra {media}.",
    ),
    # -- pessoa nova --
    "novato_zero": (
        "Seu caderno ainda está em branco. Pode começar pelo mais simples, tipo “café 6”.",
        "Primeiro lançamento é o mais fácil: escreve do jeito que falaria, tipo “mercado 87”.",
        "Ainda não anotei nada seu. Experimenta mandar o último gasto, tipo “uber 18”.",
    ),
    "novato": (
        "Você já tem {lancs} no caderno. Com mais uns dias eu começo "
        "a mostrar pra onde o dinheiro vai.",
        "Dica: dá pra mandar vários de uma vez, um por linha, tipo “almoço 32” e “uber 18”.",
        "Dica: “ontem gastei 50 no mercado” também funciona, eu ajusto a data.",
    ),
    # -- calendário --
    "fim_de_mes": (
        "{fim}. Bom momento pra conferir se ficou algum gasto de fora.",
        "{fim}: o que entrar no caderno agora fecha o retrato do mês.",
        "{fim}. Fechar o mês com tudo anotado deixa o próximo bem mais fácil.",
    ),
    "fim_de_mes_projecao": (
        "{fim}: no ritmo de agora, ele fecha perto de {projecao}.",
        "{fim}, com {gasto} até aqui e projeção de {projecao}.",
        "{fim}. Pelo ritmo, o mês fecha em torno de {projecao}, e ainda dá tempo de ajustar.",
    ),
    "inicio_de_mes": (
        "Mês novo, caderno limpo: {mes} começou.",
        "Começo de {mes}. Os primeiros lançamentos já dizem muito do mês.",
        "{Mes} chegou. Quem anota desde o primeiro dia chega no fim sem susto.",
    ),
    "inicio_de_mes_passado": (
        "Mês novo, caderno limpo. {Anterior} fechou em {passado}; vamos ver como {mes} se sai.",
        "Começo de {mes}: {anterior} terminou com {passado} em gastos.",
        "Virou o mês. Pra referência, {anterior} fechou em {passado}.",
    ),
    "feriado": (
        "Hoje é {feriado}. Feriado costuma ter passeio, comida fora ou estrada.",
        "{feriado} hoje. Dia de folga também é dia de gasto diferente do normal.",
        "Feriado de {feriado}: o bolso também sai de casa.",
    ),
    "vespera": (
        "Amanhã é {feriado}. Véspera de feriado costuma ter mercado, estrada ou happy hour.",
        "Véspera de {feriado}: se já teve compra pro feriado, vale anotar agora.",
        "{feriado} é amanhã. Quem anota antes chega no feriado sabendo quanto pode.",
    ),
    "epoca_natal": (
        "Dezembro é mês de presente, festa e 13º. Anotar agora evita a surpresa de janeiro.",
        "Temporada de presentes: cada lembrancinha anotada hoje é uma fatura sem susto depois.",
        "Época de 13º e de amigo secreto. O dinheiro extra rende mais quando a gente "
        "vê pra onde ele vai.",
    ),
    "epoca_reveillon": (
        "Entre o Natal e o Ano-Novo os gastos se espalham. Anotar agora deixa janeiro "
        "começar limpo.",
        "Semana de réveillon: viagem, ceia e roupa branca contam também.",
        "Fim de ano é festa, e a fatura de janeiro lembra de tudo. Melhor o caderno lembrar antes.",
    ),
    "epoca_janeiro": (
        "Janeiro é mês de IPVA, IPTU e material escolar, além da fatura das festas.",
        "Começo de ano pesa: IPVA, IPTU, matrícula, e a fatura de dezembro chegando.",
        "Janeiro tem conta de ano inteiro. Anotar cada uma ajuda a ver o tamanho do mês.",
    ),
    "epoca_black_friday": (
        "Semana de Black Friday. Desconto bom é o que estava na lista antes da promoção.",
        "Black Friday chegando: compra parcelada também entra no caderno, parcela por parcela.",
        "Promoção pra todo lado nesta semana. Anotar na hora ajuda a separar oportunidade "
        "de impulso.",
    ),
    "epoca_maes": (
        "Época de Dia das Mães: presente, almoço fora e flores também entram no caderno.",
        "Semana do Dia das Mães. O presente também merece um lugar no caderno.",
        "Dia das Mães à vista. Combinar um valor antes ajuda o presente a não virar susto.",
    ),
    "epoca_pais": (
        "Época de Dia dos Pais: presente, churrasco e almoço fora também entram no caderno.",
        "Semana do Dia dos Pais. O presente também merece um lugar no caderno.",
        "Dia dos Pais à vista. Combinar um valor antes ajuda o presente a não virar susto.",
    ),
    "epoca_volta_aulas": (
        "Volta às aulas: material, uniforme e mensalidade costumam chegar juntos.",
        "Época de lista de material. Vale anotar item por item ou a compra inteira.",
        "Aulas voltando: transporte, lanche e material entram no mês.",
    ),
    # -- espaço compartilhado e silêncio --
    "compartilhado": (
        "{quem} lançou {gastos} da casa hoje, de {cat}.",
        "Hoje {quem} já registrou {gastos} da casa ({cat}).",
        "Da casa, hoje: {lancs} de {quem}, em {cat}. E os seus?",
    ),
    "silencio": (
        "Faz {dias} dias que o caderno não vê nada. Foram dias sem gasto ou ficou coisa "
        "pra anotar?",
        "{dias} dias sem lançamento por aqui. Dá pra anotar tudo de uma vez, eu organizo as datas.",
        "O caderno está quieto há {dias} dias. Se teve gasto, “ontem 40 no mercado” já resolve.",
    ),
    # -- dia da semana --
    "semana_segunda": (
        "Segunda-feira, semana recomeçando. Bom dia pra deixar o caderno em dia desde cedo.",
        "Semana nova: o que entrar hoje já dá o tom dos próximos dias.",
        "Segunda é dia de retomada. Ficou algo do fim de semana sem anotar?",
    ),
    "semana_sexta": (
        "Sexta-feira: dia clássico de happy hour e delivery.",
        "Sextou. Lazer também é gasto, e anotado ele cabe melhor no mês.",
        "Fim de semana começando. Delivery e saídas costumam aparecer agora.",
    ),
    "semana_sabado": (
        "Sábado é dia de feira, passeio e comida fora.",
        "Fim de semana rolando: saída, mercado, presente de aniversário?",
        "Sábado costuma ter gasto miúdo espalhado: café, estacionamento, sorvete.",
    ),
    "semana_domingo": (
        "Domingo, a semana fechando. Bom momento pra conferir se ficou algo de fora.",
        "Domingo de almoço em família ou pizza à noite? Tudo cabe no caderno.",
        "Último dia da semana: anotar agora deixa a segunda mais leve.",
    ),
}

# Segundo fato da mensagem do Telegram (o "fato do mês" ao lado do "do dia").
COMPLEMENTO: dict[str, tuple[str, ...]] = {
    "resumo_dia": (
        "Hoje já tem {valor} no caderno, a maior parte em {cat}.",
        "Até agora, o dia soma {valor} ({cat} na frente).",
        "O dia já tem {valor} anotados, puxados por {cat}.",
    ),
    "maior_categoria": (
        "No mês, {cat} é o que mais pesa: {pct}% ({valor}).",
        "Do mês até aqui, {cat} lidera com {valor}, {pct}% do total.",
        "{cat} segue na frente no mês: {valor} ({pct}%).",
    ),
    "ritmo_acima": (
        "No mês, o ritmo está {pct}% acima do seu costume.",
        "E o mês anda {pct}% acima da média pra esta altura.",
        "O mês, por sinal, corre {pct}% acima do normal.",
    ),
    "ritmo_abaixo": (
        "No mês, o ritmo está {pct}% abaixo do seu costume.",
        "E o mês anda {pct}% abaixo da média pra esta altura.",
        "O mês, por sinal, corre {pct}% abaixo do normal.",
    ),
    "compartilhado": (
        "E {quem} já lançou {gastos} da casa hoje.",
        "Ah, {quem} registrou {gastos} da casa hoje.",
        "Da casa, {quem} já anotou {n} hoje.",
    ),
}

PUSH: dict[str, tuple[str, ...]] = {
    "generico_sem_almoco": (
        "O que já saiu do bolso hoje?",
        "Café, almoço, transporte… o que rolou até agora?",
        "Meio do dia: bom momento pra anotar o que rolou.",
    ),
    "generico_sem_noite": (
        "O que rolou hoje?",
        "Antes de dormir: teve algum gasto hoje?",
        "Dia fechado? Teve gasto hoje?",
    ),
    "generico_com_almoco": (
        "Já anotei {n} hoje. Mais alguma coisa?",
        "{n} no caderno até agora. Faltou algo da manhã?",
        "Hoje já tem {lancs}. Algo mais?",
    ),
    "generico_com_noite": (
        "Hoje já tem {lancs}. Mais alguma coisa pra fechar o dia?",
        "{lancs} hoje. Ficou algo de fora?",
        "{lancs} hoje. Fechou o dia?",
    ),
    "conta": (
        "Em aberto: {alvo} vence {quando}.",
        "Pelo caderno, {alvo} vence {quando} e ainda não foi paga.",
        "Lembrete da noite: {alvo} vence {quando} e segue sem baixa.",
    ),
    "limite_estourado": (
        "{cat} passou do limite do mês: {pct}%{quanto}.",
        "O teto de {cat} ficou para trás: {pct}%{quanto}.",
        "Limite de {cat} estourado, em {pct}%{quanto}.",
    ),
    "limite_perto": (
        "{cat} já está em {pct}% do limite do mês{quanto}.",
        "Atenção em {cat}: {pct}% do limite usado{quanto}.",
        "O limite de {cat} chegou a {pct}%{quanto}.",
    ),
    "limite_leve": (
        "{cat} segue em {pct}% do limite, como avisei hoje.",
        "Aquele aviso de {cat} continua valendo: {pct}%.",
        "Sem drama: {cat} segue em {pct}% do limite.",
    ),
    "salario_previsto": (
        "Hoje tem entrada prevista no seu caderno{quanto}.",
        "Dia de dinheiro entrar: tem ganho previsto pra hoje{quanto}.",
        "Pelo calendário, cai um ganho hoje{quanto}.",
    ),
    "salario_recebido": (
        "Entrada de hoje registrada{quanto}. Bom dia pra separar as contas.",
        "O ganho de hoje já está no caderno{quanto}.",
        "Dinheiro entrou hoje{quanto}: que tal separar o que tem destino?",
    ),
    "categoria_faltando": (
        "{Toda} {semana} costuma ter {cat}, e hoje ainda não apareceu.",
        "{cat} apareceu {freq} {semana}s. E hoje?",
        "{Nas} últimas {semana}s quase sempre teve {cat}. Hoje passou batido?",
    ),
    "ritmo_acima": (
        "O mês está {pct}% acima da sua média pra esta altura{quanto}.",
        "Ritmo puxado: {pct}% acima do costume até o dia {dia}{quanto}.",
        "Até o dia {dia}, gastos {pct}% acima da média dos últimos meses{quanto}.",
    ),
    "ritmo_abaixo": (
        "Mês {pct}% abaixo da sua média pra esta altura{quanto}.",
        "O ritmo do mês está {pct}% abaixo do costume{quanto}. Ficou algo sem anotar?",
        "Até o dia {dia}, gastos {pct}% abaixo da média dos últimos meses{quanto}.",
    ),
    "novato_zero": (
        "Seu caderno ainda está em branco. Que tal começar com o último gasto?",
        "Primeiro lançamento: escreve do jeito que falaria, tipo “mercado 87”.",
        "Começa pelo simples: “café 6” já vira lançamento.",
    ),
    "novato": (
        "{lancs} até agora. Mais uns dias e eu mostro pra onde vai o dinheiro.",
        "Dica: dá pra mandar vários gastos de uma vez, um por linha.",
        "Dica: “ontem gastei 50 no mercado” funciona, eu ajusto a data.",
    ),
    # Com e sem projeção: o {quanto} leva o número quando a pessoa permitiu.
    "fim_de_mes": (
        "{fim}{quanto}. Ficou algum gasto de fora?",
        "{fim}{quanto}: bom momento pra completar o caderno.",
        "{fim}{quanto}. Tudo anotado?",
    ),
    "inicio_de_mes": (
        "Mês novo, caderno limpo{quanto}.",
        "Começo de {mes}{quanto}: bom momento pra anotar desde o primeiro gasto.",
        "{Mes} começou{quanto}. Página em branco no caderno.",
    ),
    "feriado": (
        "Hoje é {feriado}. Rolou passeio, comida fora, estrada?",
        "Feriado de {feriado}: o bolso também sai de casa.",
        "{feriado} hoje. Dia de folga costuma ter gasto diferente.",
    ),
    "vespera": (
        "Amanhã é {feriado}. Já teve compra pro feriado?",
        "Véspera de {feriado}: mercado, estrada, happy hour?",
        "{feriado} é amanhã. Bom momento pra anotar o que já saiu.",
    ),
    "epoca_natal": (
        "Época de presentes e 13º: anotar agora evita susto em janeiro.",
        "Temporada de presentes. Já entrou alguma lembrancinha hoje?",
        "Amigo secreto, ceia, presentes: dezembro gosta de gastar.",
    ),
    "epoca_reveillon": (
        "Semana de réveillon: viagem, ceia e roupa branca contam também.",
        "Entre o Natal e o Ano-Novo, o caderno agradece cada gasto anotado.",
        "Janeiro vai lembrar de tudo. Melhor anotar antes.",
    ),
    "epoca_janeiro": (
        "Janeiro: IPVA, IPTU, material escolar e a fatura das festas.",
        "Mês de conta de ano inteiro. Já anotou o IPVA e o IPTU?",
        "A fatura das festas chegou? Janeiro pede caderno em dia.",
    ),
    "epoca_black_friday": (
        "Semana de Black Friday: comprou algo? O parcelado entra também.",
        "Desconto bom é o que estava na lista antes da promoção.",
        "Promoção pra todo lado. Anotar na hora segura o impulso.",
    ),
    "epoca_maes": (
        "Época de Dia das Mães: presente, flores e almoço fora contam.",
        "O presente do Dia das Mães também merece um lugar no caderno.",
        "Dia das Mães: combinar um valor antes evita susto.",
    ),
    "epoca_pais": (
        "Época de Dia dos Pais: presente, churrasco e almoço fora contam.",
        "O presente do Dia dos Pais também merece um lugar no caderno.",
        "Dia dos Pais: combinar um valor antes evita susto.",
    ),
    "epoca_volta_aulas": (
        "Volta às aulas: material, uniforme e mensalidade chegando.",
        "Época de lista de material. Já comprou alguma coisa?",
        "Aulas voltando: lanche, transporte e material também contam.",
    ),
    # Sem nome: quem vê a tela bloqueada não precisa saber quem lançou.
    "compartilhado": (
        "Hoje entrou gasto da casa no caderno ({cat}). E os seus?",
        "A casa já tem {lancs} hoje ({cat}). Faltou algum seu?",
        "Hoje teve gasto compartilhado no caderno ({cat}). E você?",
    ),
    "silencio": (
        "Faz {dias} dias que o caderno não vê nada. Tudo tranquilo?",
        "{dias} dias sem lançamento. Dá pra anotar tudo de uma vez.",
        "Caderno quieto há {dias} dias. Ficou algo pra anotar?",
    ),
    "semana_segunda": (
        "Semana recomeçando. Ficou algo do fim de semana sem anotar?",
        "Segunda-feira: o que entrar hoje dá o tom da semana.",
        "Semana nova, caderno em dia?",
    ),
    "semana_sexta": (
        "Sextou: happy hour, delivery, cinema?",
        "Sexta-feira, dia clássico de delivery.",
        "Fim de semana começando. Lazer também é gasto.",
    ),
    "semana_sabado": (
        "Sábado: feira, passeio, comida fora?",
        "Fim de semana rolando. Teve saída ou mercado?",
        "Gasto miúdo de sábado também conta: café, estacionamento.",
    ),
    "semana_domingo": (
        "Semana fechando. Ficou algo de fora?",
        "Domingo: almoço fora ou pizza à noite?",
        "Último dia da semana. Anotar agora deixa a segunda leve.",
    ),
}

TITULO: dict[str, tuple[str, ...]] = {
    "conta": ("Conta vence {quando}", "Conta em aberto", "Já pagou?"),
    "limite_estourado": ("Limite de {cat}", "{cat} passou do teto", "Limite estourado"),
    "limite_perto": ("Limite de {cat}", "{cat} em {pct}%", "Olho no limite"),
    "limite_leve": ("Ainda sobre {cat}", "Lembrete leve", "Só um toque"),
    "salario_previsto": ("Dia de receber?", "Entrada prevista hoje", "Dia de dinheiro entrar"),
    "salario_recebido": ("Entrou dinheiro", "Dia de receber", "Ganho registrado"),
    "categoria_faltando": ("Faltou {cat}?", "Costume de {semana}", "Hoje sem {cat}?"),
    "ritmo_acima": ("Mês acelerado", "Ritmo acima da média", "Olho no ritmo do mês"),
    "ritmo_abaixo": ("Mês no azul", "Ritmo abaixo da média", "Mês tranquilo"),
    "novato_zero": ("Bora começar?", "Caderno em branco", "Primeiro lançamento"),
    "novato": ("Dica da Dracma", "Seu caderno cresce", "Pega o jeito"),
    "fim_de_mes": ("Mês acabando", "Reta final do mês", "Fechando o mês"),
    "inicio_de_mes": ("Mês novo", "Começou {mes}", "Caderno limpo"),
    "feriado": ("Feriado de {feriado}", "Bom feriado", "Dia de folga"),
    "vespera": ("Amanhã é {feriado}", "Véspera de feriado", "Feriado chegando"),
    "epoca_natal": ("Clima de Natal", "Dezembro chegou", "Temporada de presentes"),
    "epoca_reveillon": ("Semana de réveillon", "Fim de ano", "Ano-Novo chegando"),
    "epoca_janeiro": ("Contas de janeiro", "Janeiro pesado", "Começo de ano"),
    "epoca_black_friday": ("Black Friday", "Semana de promoções", "Olho na Black Friday"),
    "epoca_maes": ("Dia das Mães", "Presente à vista", "Semana especial"),
    "epoca_pais": ("Dia dos Pais", "Presente à vista", "Semana especial"),
    "epoca_volta_aulas": ("Volta às aulas", "Lista de material", "Aulas voltando"),
    "compartilhado": ("Gasto da casa", "Movimento na casa", "Caderno da casa"),
    "silencio": ("Caderno quieto", "Faz {dias} dias", "Sentiu falta?"),
    "semana_segunda": ("Semana nova", "Segunda-feira", "Retomada"),
    "semana_sexta": ("Sextou", "Sexta-feira", "Fim de semana chegando"),
    "semana_sabado": ("Sábado", "Fim de semana", "Dia de passeio"),
    "semana_domingo": ("Domingo", "Semana fechando", "Fim de semana"),
}
