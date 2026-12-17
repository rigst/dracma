"""
Configurações base do Django, Dracma, assistente financeira no Telegram.
Compartilhadas entre development e production.
"""

import os
import sys
import tempfile
from pathlib import Path
from typing import Any

from celery.schedules import crontab
from dotenv import load_dotenv

# Carrega variáveis de ambiente do .env
load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent.parent

SECRET_KEY = os.getenv("SECRET_KEY", "django-insecure-dev-key-change-in-production")

DEBUG = os.getenv("DEBUG", "True").lower() in ("true", "1", "yes")

ALLOWED_HOSTS = [
    h.strip() for h in os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()
]


# Application definition

INSTALLED_APPS = [
    # O unfold precisa vir antes do admin: é assim que os templates dele
    # sobrescrevem os do django.contrib.admin.
    "unfold",
    "unfold.contrib.filters",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    # Apps do projeto
    "accounts",
    "core",
    "carteira",
    "bot",
    "ai",
    "legal",
    "convites",
    "pwa",
    "push",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Depois do Authentication (precisa de request.user) e antes do
    # VisitorExpiryMiddleware: nova versão dos termos bloqueia o uso até ser
    # aceita, inclusive para visitantes.
    "legal.middleware.AceiteObrigatorioMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    # Depois do MessageMiddleware: ao expirar a sessão do visitante ele grava um
    # aviso com messages, e antes daqui request._messages ainda não existe.
    "accounts.middleware.VisitorExpiryMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "accounts.context_processors.espaco_context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# O modelo de usuário é trocado desde a primeira migration: depois do primeiro
# migrate a troca exige cirurgia no banco.
AUTH_USER_MODEL = "accounts.Usuario"


# Password validation

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# Internationalization

LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True

# Com pt-br, o `floatformat` já troca o ponto decimal pela vírgula, mas o
# separador de milhar só aparece com isto ligado. Sem ele a saída é "1800,00" e
# a tentação é somar o `intcomma` do humanize, que usa a convenção INGLESA e
# produz "1,800,00". Ligado, `{{ v|floatformat:2 }}` sozinho dá "1.800,00".
USE_THOUSAND_SEPARATOR = True


# Static files

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# Media files
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# A suíte roda com `config.settings.development`, que herda o MEDIA_ROOT daqui
# e BASE_DIR é a própria árvore de produção. Esta guarda é a rede: quem
# esquecer o override_settings cai no tempdir em vez da mídia do servidor.
# A terceira condição cobre `python -m pytest`, onde o argv[0] é o
# `__main__.py` do pacote e o prefixo não bate.
IS_TEST = (
    "test" in sys.argv
    or Path(sys.argv[0]).name.startswith(("pytest", "py.test"))
    or "pytest" in sys.modules
)

if IS_TEST:
    MEDIA_ROOT = Path(tempfile.mkdtemp(prefix="dracma-test-media-"))


DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# Auth redirects
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "carteira:painel"
LOGOUT_REDIRECT_URL = "login"

SIGNUP_ENABLED = os.getenv("SIGNUP_ENABLED", "False").lower() in ("true", "1", "yes")
PASSWORD_RESET_TIMEOUT = int(os.getenv("PASSWORD_RESET_TIMEOUT", str(3 * 24 * 3600)))

# Expiração do visitante (horas de inatividade). O modo visitante é o que abre
# a demo pública do portfólio: qualquer pessoa usa o console do assistente sem
# estar na allowlist de 5 números do número de teste da Meta.
VISITOR_EXPIRY_HOURS = int(os.getenv("VISITOR_EXPIRY_HOURS", "48"))


# ==============================================================================
# Celery
# ==============================================================================

# Redis dividido por responsabilidade, com DBs EXCLUSIVOS deste app:
# 4=cache, 5=sessões, 6=broker/result do Celery.
#
# A alocação foi conferida contra o servidor em 14/09/2026 (`redis-cli INFO
# keyspace`): 0,1,2,3,9,10 já tinham chaves. Não reaproveitar um DB de outro
# app: um flush de cache lá derruba a fila daqui, e o estouro é silencioso.
CELERY_BROKER_URL = os.getenv(
    "CELERY_BROKER_URL", os.getenv("REDIS_URL", "redis://localhost:6379/6")
)
CELERY_RESULT_BACKEND = os.getenv(
    "CELERY_RESULT_BACKEND", os.getenv("REDIS_URL", "redis://localhost:6379/6")
)
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_TRACK_STARTED = True

# Horários do lembrete de gastos (HH:MM, Brasília); aparecem também no portal.
LEMBRETE_GASTOS_ALMOCO = os.getenv("LEMBRETE_GASTOS_ALMOCO", "12:30")
LEMBRETE_GASTOS_NOITE = os.getenv("LEMBRETE_GASTOS_NOITE", "20:30")


def _crontab_hhmm(valor: str) -> crontab:
    """Converte "12:30" no crontab diário às 12h30 (no CELERY_TIMEZONE). Valor torto
    derruba o boot em vez de agendar o lembrete para a hora errada calado."""
    hora, minuto = valor.strip().split(":")
    return crontab(hour=int(hora), minute=int(minuto))


CELERY_BEAT_SCHEDULE = {
    "cleanup-expired-visitors": {
        "task": "accounts.tasks.cleanup_expired_visitors",
        "schedule": int(os.getenv("CLEANUP_INTERVAL_MINUTES", "60")) * 60,
    },
    # Orçamento: consumo por categoria, avisa em 80% e em 100%.
    "verificar-limites": {
        "task": "carteira.tasks.verificar_limites",
        "schedule": crontab(minute=5),
    },
    # Planejamento: materializa as previstas do mês antes de qualquer consulta.
    "projetar-recorrentes": {
        "task": "carteira.tasks.projetar_recorrentes",
        "schedule": crontab(hour=0, minute=10),
    },
    # Lembrete de vencimento: hoje e amanhã.
    "lembrar-vencimentos": {
        "task": "carteira.tasks.lembrar_vencimentos",
        "schedule": crontab(hour=int(os.getenv("HORA_LEMBRETE", "9")), minute=0),
    },
    "resumo-semanal": {
        "task": "carteira.tasks.resumo_semanal",
        "schedule": crontab(day_of_week=1, hour=9, minute=30),
    },
    # Lembrete de anotar os gastos, pelo Telegram ou pela notificação do app
    # (push/tasks.py decide o canal de cada pessoa).
    "lembrar-gastos-almoco": {
        "task": "push.tasks.lembrar_gastos",
        "schedule": _crontab_hhmm(LEMBRETE_GASTOS_ALMOCO),
        "kwargs": {"periodo": "almoco"},
    },
    "lembrar-gastos-noite": {
        "task": "push.tasks.lembrar_gastos",
        "schedule": _crontab_hhmm(LEMBRETE_GASTOS_NOITE),
        "kwargs": {"periodo": "noite"},
    },
}

# A transcrição é pesada (ctranslate2 em CPU) e vai para uma fila própria,
# consumida por um worker dedicado (deploy/systemd/dracma_celery_midia.service),
# para não travar o atendimento das mensagens de texto na fila default.
CELERY_TASK_DEFAULT_QUEUE = "celery"
CELERY_TASK_ROUTES = {
    "bot.tasks.transcrever_audio": {"queue": "midia"},
}


# ==============================================================================
# E-mail
# ==============================================================================

EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
# Porta 587 → STARTTLS (EMAIL_USE_TLS). Porta 465 → SSL implícito (EMAIL_USE_SSL).
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "True").lower() in ("true", "1", "yes")
EMAIL_USE_SSL = os.getenv("EMAIL_USE_SSL", "False").lower() in ("true", "1", "yes")
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "Dracma <no-reply@dracma.stolben.com>")
SITE_URL = os.getenv("SITE_URL", "https://dracma.stolben.com")


# ==============================================================================
# IA (Anthropic / Claude)
# ==============================================================================

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")

# Um modelo só. O agente do Telegram é curto (1-2 iterações de tool use) e a
# alavanca de custo aqui é o prompt caching do prefixo estável + o `effort`,
# não a troca de modelo.
AI_MODEL = os.getenv("AI_MODEL", "claude-sonnet-5")

# `effort` é a primeira alavanca de custo dentro do mesmo modelo. Registrar um
# gasto é trabalho mecânico e roda em `low`; pergunta analítica ("dá pra
# comprar?", "onde posso cortar?") precisa de julgamento e sobe para `high`.
AI_EFFORT_REGISTRO = os.getenv("AI_EFFORT_REGISTRO", "low")
AI_EFFORT_ANALISE = os.getenv("AI_EFFORT_ANALISE", "high")

AI_MAX_TOKENS = int(os.getenv("AI_MAX_TOKENS", "4000"))

# Quantos turnos anteriores da conversa acompanham a mensagem. Teto do custo
# de contexto por chamada.
AI_HISTORICO_TURNOS = int(os.getenv("AI_HISTORICO_TURNOS", "10"))

# Teto de iterações do loop de tool use. O agente daqui resolve em 1-2; o teto
# existe para uma tool que erre em looping não queimar a quota do usuário.
AI_MAX_ITERACOES = int(os.getenv("AI_MAX_ITERACOES", "5"))

# Preços por 1M tokens (input, output) em USD, para a contabilidade de quota.
AI_PRICES = {
    "claude-opus-5": (5.0, 25.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-haiku-4-5": (1.0, 5.0),
}
# Fallback para um modelo fora do dicionário acima. Alinhado ao Sonnet 5, que
# é o padrão, se ficasse no preço do Opus, a quota de um modelo desconhecido
# seria consumida quase três vezes mais rápido do que o real.
AI_PRICE_INPUT_PER_MTOK = float(os.getenv("AI_PRICE_INPUT_PER_MTOK", "2.0"))
AI_PRICE_OUTPUT_PER_MTOK = float(os.getenv("AI_PRICE_OUTPUT_PER_MTOK", "10.0"))

# Quotas mensais (tokens). O visitante é anônimo e a demo é pública: sem um
# teto próprio, uma visita insistente queima a conta da API.
QUOTA_TOKENS_DEFAULT = int(os.getenv("QUOTA_TOKENS_DEFAULT", "2000000"))
QUOTA_TOKENS_VISITOR = int(os.getenv("QUOTA_TOKENS_VISITOR", "100000"))

# Rajada por número/sessão, em contador de cache.
AI_LIMITE_MENSAGENS = int(os.getenv("AI_LIMITE_MENSAGENS", "30"))
AI_JANELA_S = int(os.getenv("AI_JANELA_S", "600"))

# Teto do texto livre que entra no agente.
AI_MAX_CHARS_MENSAGEM = int(os.getenv("AI_MAX_CHARS_MENSAGEM", "2000"))


# ==============================================================================
# Transcrição de áudio (faster-whisper, local)
# ==============================================================================

# A API da Anthropic não aceita áudio: os áudios do Telegram passam por aqui
# antes de virar texto para o agente.
#
# O modelo é baixado uma vez e fica FORA da árvore do projeto, se ficasse em
# BASE_DIR, cada deploy limpo rebaixaria ~500 MB.
WHISPER_MODELO = os.getenv("WHISPER_MODELO", "small")
WHISPER_COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", "cpu")
WHISPER_CACHE_DIR = os.getenv("WHISPER_CACHE_DIR", "/var/lib/dracma/whisper")
WHISPER_IDIOMA = os.getenv("WHISPER_IDIOMA", "pt")
# Áudio mais longo que isto é recusado com uma mensagem, em vez de ocupar o
# worker da fila `midia` por minutos.
WHISPER_MAX_SEGUNDOS = int(os.getenv("WHISPER_MAX_SEGUNDOS", "180"))
FFMPEG_BIN = os.getenv("FFMPEG_BIN", "ffmpeg")


# ==============================================================================
# Telegram (Bot API)
# ==============================================================================

# Desligar aqui faz o webhook responder 404 e o envio virar no-op: dá para
# subir o código antes do bot existir, sem quebrar nada.
TELEGRAM_ENABLED = os.getenv("TELEGRAM_ENABLED", "False").lower() in ("true", "1", "yes")

# Token do BotFather, no formato "<id do bot>:<segredo>". É a credencial
# inteira do bot: quem a tem lê e escreve toda conversa.
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
# O @username do bot, sem o "@". Serve para montar o deep link t.me e o QR da
# tela de conexão; não é credencial e pode aparecer em página pública.
TELEGRAM_BOT_USERNAME = os.getenv("TELEGRAM_BOT_USERNAME", "")
# Segredo escolhido por nós e informado no setWebhook; o Telegram o repete em
# X-Telegram-Bot-Api-Secret-Token a cada POST. Como não há assinatura do corpo
# na Bot API, é ISTO que impede qualquer um que descubra a URL de injetar
# transação em conta alheia.
TELEGRAM_WEBHOOK_SECRET = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")

# Host da API. Configurável por causa do Bot API Server local, que é a saída
# para arquivos acima de 20 MB; contra a api.telegram.org o teto é da
# plataforma e não adianta aumentar o valor abaixo.
TELEGRAM_API_BASE = os.getenv("TELEGRAM_API_BASE", "https://api.telegram.org")

# Teto do download de mídia (bytes). O getFile da api.telegram.org não entrega
# nada acima de 20 MB, cortamos um pouco antes disso.
TELEGRAM_MAX_MIDIA_BYTES = int(os.getenv("TELEGRAM_MAX_MIDIA_BYTES", str(20 * 1024 * 1024)))

# Canal usado pelo app. `telegram` fala com a Bot API; `console` grava no banco
# e desenha no portal (é o que sustenta a demo pública e o desenvolvimento
# local sem túnel HTTPS).
CANAL_PADRAO = os.getenv("CANAL_PADRAO", "telegram" if TELEGRAM_ENABLED else "console")

# Cadastro pelo Telegram, por link de convite (app `convites`). Desligado, o
# `/start c_<token>` cai no pareamento como qualquer payload desconhecido, o
# `/portal` segue para o agente e a rota do link mágico responde 404. Porta
# fechada mesmo ligado: só entra quem tem um convite válido, porque cada conta
# nova gasta crédito da API.
TELEGRAM_SIGNUP_ENABLED = os.getenv("TELEGRAM_SIGNUP_ENABLED", "False").lower() in (
    "true",
    "1",
    "yes",
)


# ==============================================================================
# Notificação do app (Web Push padrão com VAPID, push/envio.py)
# ==============================================================================

# Par VAPID em base64url (`manage.py gerar_chaves_vapid`): a pública vai para o
# navegador, a privada assina cada envio. Sem as duas a notificação fica
# DESLIGADA (sem botão, /push/ em 404) e o lembrete sai só pelo Telegram.
VAPID_PUBLIC_KEY = os.getenv("VAPID_PUBLIC_KEY", "")
VAPID_PRIVATE_KEY = os.getenv("VAPID_PRIVATE_KEY", "")
# Contato que o protocolo exige no token VAPID (claim "sub"): o push service
# usa para avisar de abuso ou mudança. Vazio, cai no SITE_URL.
VAPID_CLAIMS_EMAIL = os.getenv("VAPID_CLAIMS_EMAIL", "")

# O servidor faz POST no endpoint que o NAVEGADOR mandou: preso a estes push
# services (host igual ou subdomínio, só https), senão um usuário cadastraria
# http://localhost:6379/ e usaria o worker como proxy (SSRF).
PUSH_HOSTS_PERMITIDOS = (
    "fcm.googleapis.com",  # Chrome, Edge novo, Samsung Internet, Opera
    "android.googleapis.com",  # endpoints antigos do Chrome
    "push.services.mozilla.com",  # Firefox
    "push.apple.com",  # Safari (macOS e iOS 16.4+ com o app instalado)
    "notify.windows.com",  # Edge legado / Windows
)
# Teto de aparelhos por pessoa: aparelho trocado não desinscreve o velho, e
# sem o teto cada lembrete iria para uma lista que só cresce.
PUSH_MAX_DISPOSITIVOS = int(os.getenv("PUSH_MAX_DISPOSITIVOS", "10"))
# Validade do token que a notificação carrega para a resposta inline: cobre o
# lembrete do almoço respondido de madrugada, e não muito mais que isso.
PUSH_RESPOSTA_VALIDADE_S = int(os.getenv("PUSH_RESPOSTA_VALIDADE_S", str(18 * 3600)))


# ==============================================================================
# Regras do domínio
# ==============================================================================

# Percentual do limite em que o primeiro aviso dispara (o segundo é no estouro).
LIMITE_ALERTA_PERCENTUAL = int(os.getenv("LIMITE_ALERTA_PERCENTUAL", "80"))
# Moeda padrão dos lançamentos.
MOEDA_PADRAO = os.getenv("MOEDA_PADRAO", "BRL")


UNFOLD = {
    "SITE_TITLE": "Dracma",
    "SITE_HEADER": "Dracma",
    "SITE_SUBHEADER": "Administração",
    "SHOW_HISTORY": True,
    "SHOW_VIEW_ON_SITE": False,
    "COLORS": {
        "primary": {
            "50": "245 243 255",
            "100": "237 233 254",
            "200": "221 214 254",
            "300": "196 181 253",
            "400": "167 139 250",
            "500": "139 92 246",
            "600": "124 58 237",
            "700": "109 40 217",
            "800": "91 33 182",
            "900": "76 29 149",
            "950": "46 16 101",
        },
    },
}

# Destino após o aceite nas telas do app `legal`.
LEGAL_REDIRECT_URL = "carteira:painel"
LEGAL_VISITOR_ACTION = "accounts:entrar_visitante"
LEGAL_VISITOR_EXTRA: dict[str, Any] = {}
# O webhook do Telegram não pode ser interceptado pelo middleware de
# re-aceite: um 302 ali vira falha de entrega e, repetida, o Telegram passa a
# espaçar os updates até o bot ficar mudo.
#
# As rotas do PWA pelo mesmo motivo: com 302 para o aceite, o navegador
# recusaria registrar o service worker (ou instalaria o redirecionamento no
# lugar da página offline) e o manifest deixaria de ser JSON. Nenhuma delas
# tem dado de usuário. O manifest e os ícones em /static/ já são livres.
LEGAL_ALLOWLIST_EXTRA = ("/bot/webhook/", "/sw.js", "/manifest.webmanifest", "/offline/")
