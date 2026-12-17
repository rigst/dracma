"""Rotas do lembrete e da notificação do app.

Três grupos:
- inscrição (subscribe/unsubscribe): JSON, sessão + X-CSRFToken, consumidos
  por static/js/lembretes.js;
- resposta direta na notificação: POST do service worker, autenticado pelo
  token assinado (ver `resposta`);
- telas do portal: preferência de canal (diálogo), aviso do painel e a tela
  de resposta rápida para onde a notificação leva.
"""

from __future__ import annotations

import json
import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from accounts.limites import excedeu_limite
from bot.console import historico

from . import canais, token
from .envio import endpoint_permitido, push_configurado
from .forms import PreferenciaForm
from .models import PreferenciaLembrete, PushSubscription
from .signals import SESSAO_ENDPOINT
from .tasks import responder_pela_notificacao

logger = logging.getLogger(__name__)

# Corpo de resposta acima disto nem é lido como JSON: o texto útil tem no
# máximo AI_MAX_CHARS_MENSAGEM, e o token, uns 120 caracteres.
FOLGA_CORPO = 2048


def _exige_push_ligado():
    if not push_configurado():
        raise Http404("Notificação desativada.")


def _json_do_corpo(request):
    try:
        dados = json.loads(request.body)
    except ValueError:  # JSON inválido e UnicodeDecodeError são ValueError
        return None
    return dados if isinstance(dados, dict) else None


def _texto(valor, campo):
    """O valor, se for texto não vazio que caiba no campo do model; senão None."""
    limite = getattr(PushSubscription._meta.get_field(campo), "max_length", None) or 0
    if isinstance(valor, str) and 0 < len(valor) <= limite:
        return valor
    return None


# -- inscrição --------------------------------------------------------------


@login_required
@require_POST
def subscribe(request):
    """Grava (ou atualiza) a inscrição que o navegador devolveu em
    `pushManager.subscribe()`: o JSON do `PushSubscription.toJSON()`."""
    _exige_push_ligado()
    if request.user.is_visitante:
        # A conta de visitante expira em horas; lembrete para ela não chega
        # a valer, e o envio já a ignora (canais.canais_do_lembrete).
        return JsonResponse({"erro": "Crie sua conta para receber lembretes."}, status=403)
    dados = _json_do_corpo(request) or {}
    chaves = dados.get("keys")
    if not isinstance(chaves, dict):
        chaves = {}
    endpoint = _texto(dados.get("endpoint"), "endpoint")
    p256dh = _texto(chaves.get("p256dh"), "p256dh")
    auth = _texto(chaves.get("auth"), "auth")
    if not (endpoint and p256dh and auth):
        return JsonResponse({"erro": "Inscrição inválida."}, status=400)
    if not endpoint_permitido(endpoint):
        return JsonResponse({"erro": "Serviço de notificação não reconhecido."}, status=400)

    with transaction.atomic():
        # O endpoint é do NAVEGADOR, não da pessoa: aparecendo agora com outra
        # conta (trocou de login no mesmo aparelho), a inscrição muda de dono,
        # senão o lembrete de um chegaria na tela do outro, com o token de
        # resposta do primeiro.
        _, criada = PushSubscription.objects.update_or_create(
            endpoint=endpoint,
            defaults={
                "usuario": request.user,
                "p256dh": p256dh,
                "auth": auth,
                "user_agent": request.headers.get("User-Agent", "")[:300],
            },
        )
        excedentes = list(
            PushSubscription.objects.filter(usuario=request.user)
            .order_by("-criada_em", "-pk")
            .values_list("pk", flat=True)[settings.PUSH_MAX_DISPOSITIVOS :]
        )
        if excedentes:
            PushSubscription.objects.filter(pk__in=excedentes).delete()

    request.session[SESSAO_ENDPOINT] = endpoint
    return JsonResponse({"ok": True}, status=201 if criada else 200)


@login_required
@require_POST
def unsubscribe(request):
    """Apaga a inscrição deste navegador. Idempotente: endpoint que não existe
    (ou que é de outra conta) responde ok do mesmo jeito, sem apagar nada."""
    _exige_push_ligado()
    endpoint = _texto((_json_do_corpo(request) or {}).get("endpoint"), "endpoint")
    if not endpoint:
        return JsonResponse({"erro": "Informe o endpoint."}, status=400)
    removidas, _ = PushSubscription.objects.filter(usuario=request.user, endpoint=endpoint).delete()
    request.session.pop(SESSAO_ENDPOINT, None)
    return JsonResponse({"ok": True, "removidas": removidas})


# -- resposta direta na notificação ------------------------------------------


# csrf_exempt de propósito, e é seguro: quem autentica este POST é o token
# assinado que viaja DENTRO da notificação (push/token.py), não a sessão. O
# service worker não tem DOM para ler o cookie de CSRF, e a sessão pode já ter
# vencido quando a pessoa responde. A view NÃO olha request.user: mesmo que o
# pedido chegue com cookie (credentials "same-origin"), quem decide a conta é
# o token. Um site alheio que forjasse o POST não teria o que aproveitar: sem
# o token, é 403.
@csrf_exempt
@require_POST
def resposta(request):
    _exige_push_ligado()
    if len(request.body) > settings.AI_MAX_CHARS_MENSAGEM * 4 + FOLGA_CORPO:
        return JsonResponse({"erro": "grande"}, status=413)
    dados = _json_do_corpo(request) or {}

    try:
        usuario_id, nonce = token.validar(dados.get("token"))
    except token.TokenExpirado:
        return JsonResponse({"erro": "expirado"}, status=401)
    except token.TokenInvalido:
        return JsonResponse({"erro": "token"}, status=403)

    texto = dados.get("texto")
    texto = texto.strip()[: settings.AI_MAX_CHARS_MENSAGEM] if isinstance(texto, str) else ""
    if not texto:
        return JsonResponse({"erro": "vazio"}, status=400)

    usuario = get_user_model().objects.filter(pk=usuario_id, is_active=True).first()
    if usuario is None:
        return JsonResponse({"erro": "token"}, status=403)
    if not token.consumir_nonce(nonce):
        return JsonResponse({"erro": "usado"}, status=409)
    # Mesmo balde do console: a notificação não é um atalho para passar do
    # limite de mensagens ao agente.
    if excedeu_limite(f"console:{usuario.pk}", settings.AI_LIMITE_MENSAGENS, settings.AI_JANELA_S):
        return JsonResponse({"erro": "devagar"}, status=429)

    # 202 na hora: o agente leva segundos, e o service worker tem pouco tempo
    # de vida depois do clique. A resposta dela volta como outra notificação.
    responder_pela_notificacao.delay(usuario.pk, texto)
    return JsonResponse({"ok": True}, status=202)


# -- telas do portal ----------------------------------------------------------


@login_required
@require_GET
def responder(request):
    """Resposta rápida: para onde a notificação leva quando não há campo de
    texto nela (iPhone, Firefox) ou quando a pessoa toca no corpo. É o console
    do painel, só que sozinho na tela e com a caixa já focada."""
    contexto = {
        "falas": historico(request.user, limite=6),
        "max_chars": settings.AI_MAX_CHARS_MENSAGEM,
    }
    return render(request, "push/responder.html", contexto)


@login_required
@require_http_methods(["GET", "POST"])
def preferencias(request):
    """Diálogo da escolha de canal, aberto pelo menu "Lembretes"."""
    preferencia = PreferenciaLembrete.de(request.user)
    situacao = canais.situacao(request.user)
    salvo = False
    if request.method == "POST":
        form = PreferenciaForm(request.POST, instance=preferencia, situacao=situacao)
        if form.is_valid():
            form.save()
            situacao = canais.situacao(request.user)
            salvo = True
    else:
        form = PreferenciaForm(instance=preferencia, situacao=situacao)
    contexto = {"form": form, "situacao": situacao, "salvo": salvo, **_contexto_push()}
    return render(request, "push/_preferencias.html", contexto)


@login_required
@require_POST
def dispensar_aviso(request):
    """Fecha o aviso de "nenhum canal ativo" do painel. Volta sozinho depois
    de DIAS_AVISO dias (ver templatetags/lembretes.py)."""
    preferencia = PreferenciaLembrete.de(request.user)
    preferencia.aviso_dispensado_em = timezone.now()
    preferencia.save()
    return HttpResponse("")


def _contexto_push() -> dict:
    return {
        "push_configurado": push_configurado(),
        "horarios": (settings.LEMBRETE_GASTOS_ALMOCO, settings.LEMBRETE_GASTOS_NOITE),
    }
