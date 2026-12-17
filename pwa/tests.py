"""PWA instalável: service worker na raiz, manifest, página offline e o head."""

from __future__ import annotations

import json
import pathlib
import re
import struct
from unittest.mock import patch

from django.conf import settings
from django.contrib.staticfiles import finders
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from accounts.models import Espaco, Usuario

NGINX = pathlib.Path(settings.BASE_DIR) / "deploy" / "nginx" / "dracma"


def _usuario(nome="ana"):
    # Sem senha: o teste entra com force_login.
    return Usuario.objects.create_user(username=nome, espaco=Espaco.objects.create(nome="Casa"))


def _caminho_estatico(url: str) -> str | None:
    return finders.find(url.removeprefix(settings.STATIC_URL))


# Tipos de cor do PNG com canal alfa (cinza+alfa e RGBA).
PNG_COM_ALFA = {4, 6}


def _png(caminho: str) -> tuple[int, int, int]:
    """Largura, altura e tipo de cor, lidos do cabeçalho IHDR (sem Pillow)."""
    dados = pathlib.Path(caminho).read_bytes()[:26]
    assert dados[:8] == b"\x89PNG\r\n\x1a\n", f"não é PNG: {caminho}"
    largura, altura = struct.unpack(">II", dados[16:24])
    return largura, altura, dados[25]


class ServiceWorkerTests(SimpleTestCase):
    def setUp(self):
        self.resposta = self.client.get("/sw.js")
        self.corpo = self.resposta.content.decode()

    def _lista(self, nome):
        inicio = self.corpo.index(f"const {nome} = [")
        return self.corpo[inicio : self.corpo.index("];", inicio)]

    def test_servido_da_raiz_como_javascript(self):
        self.assertEqual(reverse("pwa:sw"), "/sw.js")
        self.assertEqual(self.resposta.status_code, 200)
        self.assertEqual(self.resposta["Content-Type"], "application/javascript")

    def test_navegador_sempre_confere_a_versao(self):
        self.assertIn("no-cache", self.resposta["Cache-Control"])

    def test_template_resolvido(self):
        self.assertNotIn("{%", self.corpo)
        self.assertIn('const OFFLINE_URL = "/offline/"', self.corpo)

    def test_precache_so_tem_estaticos_e_a_pagina_offline(self):
        """Nada de HTML com dado de usuário: painel, lançamentos, console."""
        urls = re.findall(r'"([^"]+)"', self._lista("PRECACHE"))
        self.assertTrue(urls)
        for url in urls:
            with self.subTest(url=url):
                self.assertTrue(url.startswith(settings.STATIC_URL), url)
                self.assertIsNotNone(_caminho_estatico(url), f"estático ausente: {url}")
        self.assertIn("OFFLINE_URL", self._lista("PRECACHE"))
        self.assertNotIn(f'"{reverse("carteira:painel")}"', self.corpo)

    def test_navegacao_nunca_vai_para_o_cache(self):
        # Só o install escreve no cache; o fetch só lê.
        self.assertEqual(self.corpo.count("addAll("), 1)
        self.assertNotIn(".put(", self.corpo)
        self.assertIn('credentials: "omit"', self.corpo)

    def test_so_aceita_get(self):
        self.assertEqual(self.client.post("/sw.js").status_code, 405)


class ManifestTests(SimpleTestCase):
    def setUp(self):
        self.resposta = self.client.get(reverse("pwa:manifest"))
        self.manifest = json.loads(self.resposta.content)

    def test_servido_como_manifest(self):
        self.assertEqual(reverse("pwa:manifest"), "/manifest.webmanifest")
        self.assertEqual(self.resposta.status_code, 200)
        self.assertEqual(self.resposta["Content-Type"], "application/manifest+json")

    def test_campos_exigidos_para_instalar(self):
        m = self.manifest
        self.assertEqual(m["name"], "Dracma")
        self.assertTrue(m["short_name"])
        self.assertEqual(m["start_url"], "/")
        self.assertEqual(m["scope"], "/")
        self.assertEqual(m["display"], "standalone")
        self.assertEqual(m["lang"], "pt-BR")
        self.assertRegex(m["background_color"], r"^#[0-9a-fA-F]{6}$")
        self.assertRegex(m["theme_color"], r"^#[0-9a-fA-F]{6}$")

    def test_cores_vem_do_design_system(self):
        # O verniz negro do friso (--negro em static/css/app.css).
        css = (pathlib.Path(settings.BASE_DIR) / "static" / "css" / "app.css").read_text()
        negro = re.search(r"--negro:\s*(#[0-9a-fA-F]{6})", css).group(1)
        self.assertEqual(self.manifest["theme_color"], negro)
        self.assertEqual(self.manifest["background_color"], negro)

    def test_icones_existem_com_o_tamanho_declarado(self):
        vistos = set()
        for icone in self.manifest["icons"]:
            caminho = _caminho_estatico(icone["src"])
            self.assertIsNotNone(caminho, f"ícone ausente: {icone['src']}")
            largura, altura, _ = _png(caminho)
            self.assertEqual(f"{largura}x{altura}", icone["sizes"])
            vistos.add((icone["sizes"], icone.get("purpose", "any")))
        self.assertLessEqual(
            {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")}, vistos
        )

    def test_maskable_e_apple_touch_sao_opacos(self):
        # Canto transparente vira preto no iOS e borda branca no Android.
        for nome, lado in (
            ("img/icon-maskable-512.png", 512),
            ("img/apple-touch-icon-180.png", 180),
        ):
            with self.subTest(icone=nome):
                largura, altura, cor = _png(finders.find(nome))
                self.assertEqual((largura, altura), (lado, lado))
                self.assertNotIn(cor, PNG_COM_ALFA)


class PaginaOfflineTests(TestCase):
    def test_abre_sem_login(self):
        resposta = self.client.get(reverse("pwa:offline"))
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Sem conexão")
        self.assertContains(resposta, "data-pwa-recarregar")

    def test_nao_tem_menu_nem_botao_de_sair(self):
        # Mesmo logado: a página não mostra nada de quem está na sessão.
        self.client.force_login(_usuario())
        html = self.client.get(reverse("pwa:offline")).content.decode()
        self.assertNotIn('action="/logout/"', html)
        self.assertNotIn('aria-label="Principal"', html)


@patch("legal.middleware.precisa_reaceitar", return_value=True)
class AceitePendenteTests(TestCase):
    """O SW não pode levar 302 para a tela de aceite."""

    def setUp(self):
        self.client.force_login(_usuario())

    def test_rotas_do_pwa_passam(self, _pendente):
        for rota in ("pwa:sw", "pwa:manifest", "pwa:offline"):
            with self.subTest(rota=rota):
                self.assertEqual(self.client.get(reverse(rota)).status_code, 200)

    def test_o_resto_continua_barrado(self, _pendente):
        self.assertRedirects(
            self.client.get(reverse("carteira:painel")),
            reverse("legal:reaceite"),
            fetch_redirect_response=False,
        )

    def test_webhook_continua_na_allowlist(self, _pendente):
        self.assertIn("/bot/webhook/", settings.LEGAL_ALLOWLIST_EXTRA)


class HeadTests(TestCase):
    METAS = (
        '<link rel="manifest" href="/manifest.webmanifest">',
        '<meta name="theme-color" content="#17120e">',
        'rel="apple-touch-icon" sizes="180x180" href="/static/img/apple-touch-icon-180.png"',
        '<meta name="apple-mobile-web-app-capable" content="yes">',
        '<meta name="apple-mobile-web-app-title" content="Dracma">',
        '<meta name="apple-mobile-web-app-status-bar-style" content="black">',
        "/static/js/pwa.js",
        "/static/css/pwa.css",
    )

    def _confere(self, html):
        for meta in self.METAS:
            with self.subTest(meta=meta):
                self.assertIn(meta, html)

    def test_base_do_portal(self):
        self.client.force_login(_usuario())
        self._confere(self.client.get(reverse("carteira:painel")).content.decode())

    def test_base_do_portico(self):
        self._confere(self.client.get(reverse("login")).content.decode())

    def test_theme_color_bate_com_o_manifest(self):
        manifest = json.loads(self.client.get(reverse("pwa:manifest")).content)
        html = self.client.get(reverse("login")).content.decode()
        self.assertIn(f'name="theme-color" content="{manifest["theme_color"]}"', html)


class BannerTests(TestCase):
    def test_nasce_oculto_para_quem_esta_logado(self):
        self.client.force_login(_usuario())
        html = self.client.get(reverse("carteira:painel")).content.decode()
        self.assertRegex(html, r'<aside class="pwa-banner" id="pwa-banner"[^>]*\bhidden\b')
        for variante in ("ios", "firefox"):
            self.assertRegex(html, rf'data-pwa-variante="{variante}" hidden')
        self.assertIn("Adicionar à Tela de Início", html)
        self.assertIn("Adicionar aplicativo à tela inicial do dispositivo", html)

    def test_fechar_tem_classe_propria(self):
        self.client.force_login(_usuario())
        html = self.client.get(reverse("carteira:painel")).content.decode()
        self.assertIn('class="pwa-banner-fechar"', html)

    def test_visitante_anonimo_nao_recebe(self):
        html = self.client.get(reverse("login")).content.decode()
        self.assertNotIn('id="pwa-banner"', html)


class NginxTests(SimpleTestCase):
    """O CSP do nginx não pode barrar o service worker nem o manifest."""

    def test_csp_deixa_sw_e_manifest_com_o_default_self(self):
        texto = NGINX.read_text(encoding="utf-8")
        for csp in re.findall(r'add_header Content-Security-Policy "([^"]+)"', texto):
            with self.subTest(csp=csp[:40]):
                self.assertIn("default-src 'self'", csp)
                self.assertNotIn("worker-src", csp)
                self.assertNotIn("manifest-src", csp)
                self.assertIn("connect-src 'self'", csp)
