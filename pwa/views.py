"""Service worker, manifest e página offline do PWA.

Os três são renderizados por template, e não servidos como estáticos, porque
em produção os arquivos de /static/ têm hash no nome (ManifestStaticFilesStorage):
o `{% static %}` é o que resolve a URL certa do precache e dos ícones.

O service worker e o manifest não dependem de quem está logado, por isso usam
`render_to_string` sem o request: sem context processor, nenhum dado da sessão
chega ao contexto.
"""

from django.http import HttpResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_GET


# O service worker TEM que vir da raiz. O escopo máximo de um SW é a pasta de
# onde o arquivo é servido: em /static/sw.js ele só controlaria /static/*,
# nunca as páginas do app, e o Chrome não ofereceria instalar. O cabeçalho
# Service-Worker-Allowed contornaria isso, mas pede config no nginx; a rota no
# Django é mais simples e fica versionada aqui, então o cabeçalho não é usado.
#
# O content_type é obrigatório: o navegador recusa registrar SW servido como
# text/html. E o no-cache faz o navegador conferir a versão nova a cada
# visita, em vez de rodar um SW velho até o cache HTTP expirar.
@require_GET
@cache_control(no_cache=True)
def service_worker(request):
    return HttpResponse(render_to_string("pwa/sw.js"), content_type="application/javascript")


# O nginx de produção (1.24) não mapeia a extensão .webmanifest e mandaria o
# arquivo como application/octet-stream se ele estivesse em /static/.
@require_GET
@cache_control(no_cache=True)
def manifest(request):
    return HttpResponse(
        render_to_string("pwa/manifest.webmanifest"),
        content_type="application/manifest+json",
    )


# Pré-cacheada pelo service worker sem cookie (credentials "omit"), então a
# cópia guardada é sempre a anônima: nada de nome, saldo ou token de sessão.
@require_GET
def offline(request):
    return render(request, "pwa/offline.html")
