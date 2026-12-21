"""Feriados nacionais e épocas do ano (push/calendario.py)."""

from __future__ import annotations

from datetime import date

from django.test import SimpleTestCase

from . import calendario


class PascoaTests(SimpleTestCase):
    def test_datas_reais(self):
        # Conferidas no calendário litúrgico de cada ano.
        reais = {
            1961: date(1961, 4, 2),
            2000: date(2000, 4, 23),
            2008: date(2008, 3, 23),
            2011: date(2011, 4, 24),
            2019: date(2019, 4, 21),
            2024: date(2024, 3, 31),
            2025: date(2025, 4, 20),
            2026: date(2026, 4, 5),
            2027: date(2027, 3, 28),
            2038: date(2038, 4, 25),
        }
        for ano, esperado in reais.items():
            with self.subTest(ano=ano):
                self.assertEqual(calendario.pascoa(ano), esperado)
                self.assertEqual(calendario.pascoa(ano).weekday(), calendario.DOMINGO)


class FeriadosTests(SimpleTestCase):
    def test_moveis(self):
        casos = {
            date(2026, 2, 16): "Carnaval",
            date(2026, 2, 17): "Carnaval",
            date(2025, 3, 4): "Carnaval",
            date(2026, 4, 3): "Sexta-feira Santa",
            date(2026, 6, 4): "Corpus Christi",
            date(2025, 6, 19): "Corpus Christi",
            date(2027, 5, 27): "Corpus Christi",
        }
        for dia, nome in casos.items():
            with self.subTest(dia=dia):
                self.assertEqual(calendario.feriado(dia), nome)

    def test_fixos(self):
        self.assertEqual(calendario.feriado(date(2026, 12, 25)), "Natal")
        self.assertEqual(calendario.feriado(date(2026, 11, 20)), "Dia da Consciência Negra")
        self.assertEqual(calendario.feriado(date(2027, 4, 21)), "Tiradentes")
        self.assertIsNone(calendario.feriado(date(2026, 12, 21)))
        self.assertIsNone(calendario.feriado(date(2026, 2, 18)))  # quarta de cinzas

    def test_vespera(self):
        self.assertEqual(calendario.vespera_de(date(2026, 12, 24)), "Natal")
        self.assertEqual(calendario.vespera_de(date(2026, 2, 15)), "Carnaval")
        self.assertEqual(calendario.vespera_de(date(2026, 12, 31)), "Confraternização Universal")
        self.assertEqual(calendario.vespera_de(date(2026, 6, 3)), "Corpus Christi")
        self.assertIsNone(calendario.vespera_de(date(2026, 12, 22)))


class DatasComemorativasTests(SimpleTestCase):
    def test_black_friday(self):
        self.assertEqual(calendario.black_friday(2024), date(2024, 11, 29))
        self.assertEqual(calendario.black_friday(2025), date(2025, 11, 28))
        self.assertEqual(calendario.black_friday(2026), date(2026, 11, 27))
        self.assertEqual(calendario.black_friday(2027), date(2027, 11, 26))

    def test_maes_e_pais(self):
        self.assertEqual(calendario.dia_das_maes(2025), date(2025, 5, 11))
        self.assertEqual(calendario.dia_das_maes(2026), date(2026, 5, 10))
        self.assertEqual(calendario.dia_dos_pais(2025), date(2025, 8, 10))
        self.assertEqual(calendario.dia_dos_pais(2026), date(2026, 8, 9))


class EpocaTests(SimpleTestCase):
    def test_janelas(self):
        casos = {
            date(2026, 12, 21): "natal",
            date(2026, 12, 28): "reveillon",
            date(2027, 1, 10): "janeiro",
            date(2026, 11, 25): "black_friday",
            date(2026, 11, 22): None,
            date(2026, 5, 8): "maes",
            date(2026, 5, 11): None,
            # Semana do Dia dos Pais ganha da volta às aulas.
            date(2026, 8, 5): "pais",
            date(2026, 7, 28): "volta_aulas",
            date(2026, 2, 10): "volta_aulas",
            date(2026, 3, 10): None,
        }
        for dia, esperado in casos.items():
            with self.subTest(dia=dia):
                self.assertEqual(calendario.epoca(dia), esperado)
