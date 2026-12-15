"""Telas do portal para quem veio pelo Telegram: entrar pelo link e definir senha."""

from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from . import portal
from .forms import DefinirAcessoForm

PAINEL = "carteira:painel"


@require_http_methods(["GET", "POST"])
def entrar(request):
    """Link mágico do `/portal`. O GET só mostra o botão; quem entra é o POST.

    O token vem na query string, e não no caminho, porque o Django registra o
    caminho de toda resposta 4xx no log. Pela mesma razão o link vencido
    responde 200 com o aviso, e não 404 ou 410.
    """
    if not settings.TELEGRAM_SIGNUP_ENABLED:
        raise Http404()

    token = request.POST.get("t") if request.method == "POST" else request.GET.get("t")
    token = token or ""

    if request.method == "POST":
        usuario = portal.consumir(token)
        if usuario is not None:
            login(request, usuario, backend="django.contrib.auth.backends.ModelBackend")
            return redirect(PAINEL)
        valido = False
    else:
        valido = portal.link_valido(token)

    return render(request, "convites/entrar.html", {"valido": valido, "token": token})


@login_required
@require_http_methods(["GET", "POST"])
def acesso(request):
    """E-mail e senha para quem só entrava pelo link do Telegram.

    Quem já tem senha não tem nada a fazer aqui: trocar senha é pelo "esqueci
    a senha", que já existe.
    """
    if request.user.has_usable_password():
        return redirect(PAINEL)

    form = DefinirAcessoForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        usuario = form.save()
        # Sem isto a sessão atual cai: o Django invalida as sessões quando o
        # hash da senha muda.
        update_session_auth_hash(request, usuario)
        messages.success(request, "Pronto: agora você também entra com e-mail e senha.")
        return redirect(PAINEL)

    return render(request, "convites/acesso.html", {"form": form})
