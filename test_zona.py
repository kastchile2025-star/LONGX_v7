"""Pruebas de la señal de la zona de compra de BTC. No usan internet."""
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
import streamlit as st
from streamlit.testing.v1 import AppTest

import graficos_interactivos as gi
import zona_compra as zc

T0 = pd.Timestamp("2026-12-01")


def velas(cierres, minimos=None, paso="4h", inicio=T0):
    """Velas con esos cierres; el mínimo es el menor entre apertura y cierre, salvo en las posiciones de `minimos`."""
    c = pd.Series(cierres, dtype=float)
    a = c.shift(1).fillna(c.iloc[0])
    v = pd.DataFrame({"Apertura": a, "Máximo": np.maximum(a, c), "Mínimo": np.minimum(a, c), "Cierre": c})
    for i, x in (minimos or {}).items():
        v.loc[i, "Mínimo"] = x
    v.index = pd.date_range(inicio, periods=len(v), freq=paso, name="Fecha")
    return v


def evaluar(cierres, minimos=None, en_curso=False, **kw):
    v = velas([126_000, 60_000, *cierres], minimos)
    return zc.evaluar(v, v.index[-1] + pd.Timedelta(hours=2 if en_curso else 4), **kw), v


class SenalTest(unittest.TestCase):
    def test_niveles_del_grafico(self):
        fib = zc.niveles(24_800, 126_200)
        self.assertAlmostEqual(fib[0.75], 50_150)
        self.assertAlmostEqual((126_200 - 37_000) / (126_200 - 24_800), 0.88, places=2)

    def test_espera_hasta_tocar_la_zona(self):
        r, _ = evaluar([50_000, 43_400])
        self.assertEqual((r["estado"], r["toque"]), ("espera", None))
        self.assertAlmostEqual(r["plan"]["stop"], 35_000 * 0.97)
        self.assertEqual([f for f, *_ in r["plan"]["objetivos"]], [0.786, 0.75])

    def test_tocar_sin_recuperar_no_basta_y_un_cierre_en_curso_no_cuenta(self):
        self.assertEqual(evaluar([40_000, 36_000])[0]["estado"], "zona")
        self.assertEqual(evaluar([40_000, 36_000, 37_500], en_curso=True)[0]["estado"], "zona")
        self.assertEqual(evaluar([40_000, 36_000, 37_500])[0]["estado"], "recupero")

    def test_confirma_a_las_48_horas_del_ultimo_minimo(self):
        # El mínimo (34.000) va en la vela 4 y la confirmación, al cierre de la vela que completa 48 horas desde ella
        cierres = [40_000, 36_000, 35_000] + [37_500] * 10
        r, _ = evaluar(cierres, {4: 34_000})
        self.assertEqual(r["estado"], "recupero")
        r, v = evaluar(cierres + [37_600], {4: 34_000})
        self.assertEqual(r["estado"], "confirmada")
        self.assertEqual(r["confirmada"], zc.confirma_desde(r))
        self.assertEqual(r["confirmada"], v.index[4] + pd.Timedelta(hours=48))
        self.assertEqual((r["plan"]["entrada"], r["plan"]["stop"]), (37_600, 34_000 * 0.97))

    def test_un_minimo_nuevo_o_perder_la_zona_reinicia_la_cuenta(self):
        cierres = [40_000, 36_000, 35_000] + [37_500] * 11
        r, _ = evaluar(cierres, {4: 34_000, 10: 33_500})
        self.assertEqual((r["estado"], r["minimo"]), ("recupero", 33_500))
        r, _ = evaluar([*cierres[:-1], 36_800], {4: 34_000})
        self.assertEqual((r["estado"], r["recupero"]), ("zona", None))

    def test_resultado_de_la_senal(self):
        base = [40_000, 36_000, 35_000] + [37_500] * 11
        self.assertEqual(evaluar([*base, 47_000], {4: 34_000})[0]["alcanzados"], [0.786])
        self.assertEqual(evaluar([*base, 47_000, 51_000], {4: 34_000})[0]["estado"], "objetivo")
        r, _ = evaluar([*base, 47_000, 32_000, 60_000], {4: 34_000})
        self.assertEqual((r["estado"], r["alcanzados"]), ("stop", [0.786]))
        # En la misma vela se supone primero el stop
        self.assertEqual(evaluar([*base, 51_000], {4: 34_000, 16: 30_000})[0]["estado"], "stop")

    def test_vence_a_los_30_dias_y_se_puede_empezar_de_nuevo(self):
        r, v = evaluar([36_000] * 190)
        self.assertEqual(r["estado"], "vencida")
        self.assertEqual(evaluar([36_000] * 190, desde=v.index[-3])[0]["estado"], "zona")

    def test_rechaza_niveles_sin_sentido(self):
        for kw in ({"zona": (37_000, 35_000)}, {"base": 36_000}, {"zona": (130_000, 140_000)}):
            with self.assertRaises(ValueError):
                evaluar([50_000], **kw)

    def test_divergencia(self):
        rebote = [*np.linspace(50_000, 42_000, 20), *np.linspace(42_300, 45_000, 12)]
        suave = [*np.linspace(44_800, 41_800, 24), *np.linspace(42_000, 43_000, 8)]
        a, b = zc.divergencia(velas(rebote + suave, paso="1h"))
        self.assertLess(a, b)
        self.assertIsNone(zc.divergencia(velas(np.linspace(50_000, 60_000, 80), paso="1h")))


class PanelZonaTest(unittest.TestCase):
    def setUp(self):
        st.cache_data.clear()

    def _app(self):
        return AppTest.from_string("import panel_zona\npanel_zona.seccion('light')", default_timeout=60)

    def test_muestra_la_etapa_y_el_grafico(self):
        ahora = pd.Timestamp.now(tz="UTC").tz_localize(None)

        def descargar(intervalo, desde, timeout=8):
            paso = zc.VELA[intervalo]
            n = int(pd.Timedelta(days=40) / paso)
            v = velas(np.linspace(126_000, 43_400, n), paso=paso, inicio=ahora.floor(paso) - paso * (n - 1))
            return v.loc[desde:]
        for vista in ("1d", "4h"):
            with patch.object(zc, "descargar", side_effect=descargar):
                app = self._app()
                app.session_state["zona_vista"] = vista
                app.run()
            self.assertFalse(app.exception)
            self.assertIn("esperando la zona", app.info[0].value)
            self.assertIn("$37,000", {m.label: m.value for m in app.metric}["Entrada estimada"])

    def test_sin_conexion_lo_dice(self):
        with patch.object(zc, "descargar", side_effect=OSError("sin red")):
            app = self._app().run()
        self.assertFalse(app.exception)
        self.assertTrue(any("Sin conexión con Binance" in c.value for c in app.caption))

    def test_el_eje_incluye_el_stop_y_los_objetivos(self):
        r, v = evaluar([45_000] * 30)
        opcion, alt = gi.zona_btc(v.iloc[5:], r, "dark", "4 horas")
        self.assertLess(opcion["yAxis"]["min"], r["plan"]["stop"])
        self.assertGreater(opcion["yAxis"]["max"], r["niveles"][0.75])
        self.assertIn("zona de compra", alt)


if __name__ == "__main__":
    unittest.main()
