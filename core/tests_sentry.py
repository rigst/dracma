"""Sentry em produção: sobe sem recolher dado pessoal e avisa quando não sobe."""

import importlib
import sys
from unittest import mock

import sentry_sdk
from django.test import SimpleTestCase

MODULO = "config.settings.production"
AMBIENTE = {
    "SECRET_KEY": "chave-de-teste-longa-o-suficiente-0a1b2c3d4e5f",
    "ALLOWED_HOSTS": "exemplo.com",
    "DB_NAME": "dracma",
    "DB_USER": "dracma",
    "DB_PASSWORD": "-",
    "SENTRY_DSN": "https://token@sentry.exemplo/1",
}


def carregar():
    """Importa as settings de produção do zero, sem deixá-las carregadas."""
    with mock.patch.dict("os.environ", AMBIENTE):
        sys.modules.pop(MODULO, None)
        try:
            return importlib.import_module(MODULO)
        finally:
            sys.modules.pop(MODULO, None)


class SentryTests(SimpleTestCase):
    def test_nao_recolhe_dado_pessoal(self):
        with mock.patch.object(sentry_sdk, "init") as init:
            carregar()
        coleta = init.call_args.kwargs["data_collection"]
        self.assertFalse(coleta["user_info"])
        self.assertFalse(coleta["stack_frame_variables"])
        self.assertEqual(coleta["http_bodies"], [])
        for campo in ("cookies", "url_query_params"):
            self.assertEqual(coleta[campo], {"mode": "off"})

    def test_falha_ao_iniciar_avisa_e_nao_derruba_o_app(self):
        with mock.patch.object(sentry_sdk, "init", side_effect=TypeError("opção")):
            with self.assertLogs(MODULO, level="WARNING") as registro:
                carregar()
        self.assertIn("Sentry não iniciou", registro.output[0])
