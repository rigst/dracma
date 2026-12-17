"""Rotas do PWA. Ficam na raiz do site, sem prefixo, por causa do escopo do
service worker (ver pwa/views.py)."""

from django.urls import path

from . import views

app_name = "pwa"

urlpatterns = [
    path("sw.js", views.service_worker, name="sw"),
    path("manifest.webmanifest", views.manifest, name="manifest"),
    path("offline/", views.offline, name="offline"),
]
