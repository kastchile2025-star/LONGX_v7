"""Pruebas del modelo de BTC y de su página. No usan internet: las descargas se reemplazan por datos sintéticos."""
import datetime as dt
import http.client
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import matplotlib

matplotlib.use("Agg")
import numpy as np
import pandas as pd
import streamlit as st
from scipy.signal import lfilter
from streamlit.testing.v1 import AppTest

import modelo_btc_macro as mb
import zona_compra as zc
from archivos import reemplazo

HOY = pd.Timestamp("2026-12-15")
# Cierres reales de los futuros de fondos federales (ZQ), del mes de la próxima reunión a diciembre de 2027
ZQ_2_DIC = [95.9275, 95.825, 95.665, 95.575, 95.47, 95.385, 95.31, 95.275, 95.25, 95.24, 95.23, 95.245, 95.27]
ZQ_15_DIC = [95.83, 95.645, 95.56, 95.465, 95.39, 95.34, 95.32, 95.32, 95.33, 95.345, 95.385, 95.445]
TASAS_FED = {"2010-01-01": 0.25, "2015-12-17": 0.5, "2016-12-15": 0.75, "2017-06-15": 1.25, "2018-06-14": 2.0,
             "2018-12-20": 2.5, "2019-08-01": 2.25, "2019-10-31": 1.75, "2020-03-16": 0.25, "2022-03-17": 0.5,
             "2022-06-16": 1.75, "2022-09-22": 3.25, "2022-12-15": 4.5, "2023-07-27": 5.5, "2024-09-19": 5.0,
             "2024-12-19": 4.5, "2025-12-11": 3.75, "2026-10-29": 4.0, "2026-12-10": 4.25}


def tasas_de_futuros(cierres, desde):
    return pd.Series(100 - np.array(cierres), index=pd.date_range(desde, periods=len(cierres), freq="MS"))


def series_sinteticas():
    """Series con el calendario y el atraso de publicación de las reales, hasta HOY. BTC sigue un ciclo de 4 años."""
    rng = np.random.default_rng(7)
    dias = pd.date_range("2012-01-01", HOY, freq="D")
    habiles = dias[dias.day_of_week < 5]

    def ruido(n, persistencia, paso):
        return lfilter([1], [1, -persistencia], rng.normal(0, paso, n))

    meses = (dias - pd.Timestamp("2012-11-28")).days / 30.44
    ln_btc = 5 + 0.045 * meses + 0.9 * np.cos(2 * np.pi * (meses - 17.5) / 47) + ruido(len(dias), 0.98, 0.03)
    techo = pd.Series({pd.Timestamp(k): v for k, v in TASAS_FED.items()}).reindex(dias, method="ffill")
    fed = techo.reindex(habiles)
    mensual = pd.date_range("2012-01-01", "2026-11-01", freq="MS")
    return {
        "BTC-USD": pd.Series(np.exp(ln_btc), index=dias),
        "DX-Y.NYB": pd.Series(95 * np.exp(ruido(len(habiles), 0.995, 0.004)), index=habiles),
        "^MOVE": pd.Series(90 * np.exp(ruido(len(habiles), 0.97, 0.04)), index=habiles),
        "DGS2": fed + 0.2 + ruido(len(habiles), 0.99, 0.04),
        "DGS5": 0.7 * fed + 1.2 + ruido(len(habiles), 0.99, 0.04),
        "DGS10": 0.5 * fed + 2.0 + ruido(len(habiles), 0.99, 0.04),
        "DFEDTARU": techo,
        "DFF": (techo - 0.11).loc[:HOY - pd.Timedelta(days=4)],
        "FEDFUNDS": (techo - 0.12).resample("MS").mean().loc[:"2026-11-01"],
        "M2SL": pd.Series(10_000 * np.exp(0.005 * np.arange(len(mensual)) + ruido(len(mensual), 0.5, 0.002)),
                          index=mensual).loc[:"2026-10-01"],     # el de noviembre se publica a fines de diciembre
    }


def reemplazar_descargas(series, carpeta):
    """Sustituye todo lo que sale a internet y las rutas donde la página guarda archivos."""
    flujos = pd.Series(np.random.default_rng(8).normal(100, 250, 800), index=pd.bdate_range("2024-01-11", periods=800))
    return patch.multiple(
        mb, hoy_utc=lambda: HOY, get_fred=lambda s: series[s].rename(s),
        get_yf_close=lambda ticker, nombre, inicio: series[ticker].loc[inicio:].rename(nombre),
        get_fechas_ipc=lambda hoy: pd.date_range(mb.START_DATE, hoy, freq="MS") + pd.Timedelta(days=11),
        get_flujos_etf=lambda hoy: flujos,
        fedwatch_automatico=lambda hoy: {"pct": {-25: 0.0, 0: 13.0, 25: 87.0, 50: 0.0}, "fecha": HOY, "prob_alzas": 0.87,
                                         "reunion": pd.Timestamp("2027-01-27")},
        precio_en_vivo=lambda: None, precio_intradia=lambda intervalo="4h": None, minimo_intradia=lambda: None,
        precio_exchange=lambda: None, BASE_DIR=carpeta, REGISTRO_CSV=carpeta / "seguimiento" / "proyecciones.csv",
        FIJADA_CSV=carpeta / "seguimiento" / "fijada.csv", SEGUIMIENTO_CSV=carpeta / "seguimiento" / "diario.csv")


class FedWatchTest(unittest.TestCase):
    def test_recupera_las_tasas_que_generaron_los_futuros(self):
        reuniones = pd.DatetimeIndex(["2027-01-27", "2027-03-17", "2027-04-28"])
        dias = pd.date_range("2027-01-01", "2027-05-31")
        tasa = pd.Series(4.14, index=dias)
        for reunion, nivel in zip(reuniones, (4.30, 4.50, 4.40)):
            tasa[dias > reunion] = nivel          # la tasa nueva rige desde el día siguiente a la reunión
        r = mb.probabilidades_futuros(tasa.resample("MS").mean(), 4.14, reuniones)
        np.testing.assert_allclose(r["niveles"], [4.30, 4.50, 4.40])
        self.assertAlmostEqual(r["pct"][0], 36)
        self.assertAlmostEqual(r["pct"][25], 64)
        self.assertAlmostEqual(r["prob_alzas"], 0.7616)      # 0,64·0,8 + (0,64·0,2 + 0,36·0,8)·0,6

    def test_coincide_con_lo_que_mostraba_cme(self):
        """El 02-12-2026, CME FedWatch daba 0: 2 %, +25: 93 %, +50: 5 % para la reunión de diciembre (+25,75 pb)."""
        reuniones = mb.FOMC_FECHAS[mb.FOMC_FECHAS >= "2026-12-02"]
        r = mb.probabilidades_futuros(tasas_de_futuros(ZQ_2_DIC, "2026-12-01"), 3.89, reuniones)
        self.assertAlmostEqual(sum(pb * p / 100 for pb, p in r["pct"].items()), 25.75, delta=0.5)

    def test_un_recorte_esperado_da_probabilidades_negativas_en_pb(self):
        reparto = mb._reparto(-0.10)
        self.assertEqual(list(reparto), [-25, 0])
        self.assertAlmostEqual(reparto[-25], 0.4)

    def test_faltan_futuros(self):
        with self.assertRaisesRegex(ValueError, "faltan futuros"):
            mb.probabilidades_futuros(tasas_de_futuros(ZQ_15_DIC[:3], "2027-01-01"), 4.14, mb.FOMC_FECHAS[-8:])

    def _automatico(self, hoy, cierres=ZQ_15_DIC, desde="2027-01-01", fin_techo=None):
        meses = pd.date_range(desde, periods=len(cierres), freq="MS")
        tickers = [f"ZQ{mb.MESES_FUTUROS[x.month - 1]}{x:%y}.CBT" for x in meses]
        datos = pd.DataFrame([cierres], index=[hoy], columns=pd.MultiIndex.from_product([["Close"], tickers]))
        fred = {k: s.loc[:fin_techo or hoy] for k, s in series_sinteticas().items() if k in ("DFEDTARU", "DFF")}
        with patch.object(mb, "get_fred", side_effect=fred.get), patch.object(mb.yf, "download", return_value=datos):
            return mb.fedwatch_automatico(hoy)

    def test_automatico(self):
        r = self._automatico(HOY)
        self.assertEqual(r["reunion"], pd.Timestamp("2027-01-27"))
        self.assertAlmostEqual(r["inicio"], 4.14)
        self.assertAlmostEqual(r["pct"][25], 87, delta=0.2)
        self.assertAlmostEqual(r["prob_alzas"], 0.872, delta=0.002)
        self.assertEqual(list(r["pct"]), [-25, 0, 25, 50])

    def test_automatico_con_un_recorte_grande(self):
        dias = pd.date_range("2027-01-01", "2027-12-31")
        tasa = pd.Series(np.where(dias > "2027-01-27", 3.79, 4.14), index=dias)       # un recorte de 35 pb
        r = self._automatico(HOY, cierres=list(100 - tasa.resample("MS").mean()))
        self.assertEqual(list(r["pct"]), [-50, -25, 0, 25, 50])
        self.assertAlmostEqual(r["pct"][-50], 40)
        self.assertAlmostEqual(r["prob_alzas"], 0)

    def test_automatico_avisa_si_falta_un_vencimiento(self):
        with self.assertRaisesRegex(ValueError, "12-2027"):
            self._automatico(HOY, cierres=ZQ_15_DIC[:-1])

    def test_automatico_no_usa_la_tasa_vieja_tras_una_reunion(self):
        """El día después de una reunión, FRED puede no tener todavía la tasa nueva."""
        with self.assertRaisesRegex(ValueError, "09-12-2026"):
            self._automatico(pd.Timestamp("2026-12-10"), fin_techo="2026-12-09")

    def test_aviso_de_reunion_pasada(self):
        args = SimpleNamespace(fedwatch="0:2,25:98", fecha_fedwatch="2026-12-02", prob_alzas_2027=None)
        _, e_dr, _, proxima, avisos = mb.preparar_fedwatch(args, HOY)
        self.assertAlmostEqual(e_dr, 0.245)
        self.assertEqual(proxima, pd.Timestamp("2027-01-27"))
        self.assertTrue(any("ya pasó" in a for a in avisos))


class DescargasTest(unittest.TestCase):
    def setUp(self):
        sin_esperas = patch.object(mb.time, "sleep")
        sin_esperas.start()
        self.addCleanup(sin_esperas.stop)

    def test_fred_reintenta_si_se_corta(self):
        csv = io.BytesIO(b"observation_date,DGS10\n2026-12-11,4.86\n2026-12-14,.\n")
        with patch.object(mb.urllib.request, "urlopen", side_effect=[http.client.IncompleteRead(b""), csv]) as abrir:
            serie = mb.get_fred("DGS10")
        self.assertEqual((abrir.call_count, serie.name), (2, "DGS10"))
        self.assertEqual(serie.dropna().to_dict(), {pd.Timestamp("2026-12-11"): 4.86})

    def test_fred_explica_que_no_hay_datos(self):
        with patch.object(mb.urllib.request, "urlopen", side_effect=lambda *a, **k: io.BytesIO(b"<html>error</html>")):
            with self.assertRaisesRegex(ValueError, "FRED no devolvió la serie DGS10"):
                mb.get_fred("DGS10")

    def test_yahoo_reintenta_si_llega_vacio(self):
        datos = pd.DataFrame([[45_697.0]], index=pd.DatetimeIndex(["2026-12-14"]),
                             columns=pd.MultiIndex.from_tuples([("Close", "BTC-USD")]))
        with patch.object(mb.yf, "download", side_effect=[pd.DataFrame(), datos]) as bajar:
            serie = mb.get_yf_close("BTC-USD", "BTC", "2026-01-01")
        self.assertEqual((bajar.call_count, serie.name, serie.iloc[0]), (2, "BTC", 45_697.0))
        with patch.object(mb.yf, "download", return_value=pd.DataFrame()):
            with self.assertRaisesRegex(ValueError, "no devolvió datos de BTC-USD"):
                mb.get_yf_close("BTC-USD", "BTC", "2026-01-01")


class ModelosTest(unittest.TestCase):
    def test_m2_pendiente_sigue_su_tendencia(self):
        meses = pd.date_range("2026-06-30", periods=6, freq="ME")
        m2 = pd.Series(100 * 1.01 ** np.array([0, 1, 2, 3, 4, 4]), index=meses)     # noviembre repite octubre
        completo, pendiente = mb.completar_m2(m2, "2026-10-01")
        self.assertEqual(pendiente.tolist(), [False] * 5 + [True])
        np.testing.assert_allclose(completo, 100 * 1.01 ** np.arange(6))

    def test_m2_publicado_no_cambia(self):
        m2 = pd.Series([100.0, 103.0, 104.0], index=pd.date_range("2026-08-31", periods=3, freq="ME"))
        completo, pendiente = mb.completar_m2(m2, "2026-10-01")
        self.assertFalse(pendiente.any())
        np.testing.assert_allclose(completo, m2)

    def test_efecto_de_los_flujos(self):
        ecm = {"p": 1, "ardl": SimpleNamespace(params={"ln_btc.L1": 0.5})}
        etf = {"usar": True, "media": 1.0, "predictivo": SimpleNamespace(params={"flujo_bn_L1": 0.1})}
        np.testing.assert_allclose(mb.efecto_etf(etf, ecm, [1, 1, 1]), 0)                    # flujo normal: no mueve nada
        np.testing.assert_allclose(mb.efecto_etf(etf, ecm, [2, 1, 1]), [0.1, 0.05, 0.025])   # un impulso se diluye
        np.testing.assert_allclose(mb.efecto_etf({**etf, "usar": False}, ecm, [9, 9]), 0)

    def test_escenario_cercano(self):
        self.assertIsNone(mb.escenario_cercano({"Base": -0.300, "Alcista": -0.299, "Bajista": -0.301}))
        self.assertEqual(mb.escenario_cercano({"Base": -0.30, "Alcista": -0.60, "Bajista": 0.05}), "Bajista")

    def test_precision_frente_a_no_usar_modelo(self):
        ancla = pd.Timestamp("2026-01-31")
        meses = pd.date_range(ancla, periods=13, freq="ME")
        m = pd.DataFrame({"BTC": 100.0}, index=meses)         # el precio no se mueve
        proyeccion = pd.Series(np.linspace(100, 160, 13), index=meses)
        resultado = {"proy": {"Base": proyeccion, "Alcista": proyeccion * 1.2, "Bajista": proyeccion * 0.8},
                     "sigma": pd.Series(0.2, index=meses), "macro_real": None}
        prec = mb.precision_backtest({ancla: resultado}, m)
        self.assertTrue((prec["Error sin modelo"] == 0).all())
        self.assertIn("38%, frente a 0%", mb.advertencia_precision(prec))
        self.assertIsNone(mb.advertencia_precision(prec.assign(**{"Error sin modelo": 0.5})))
        self.assertIsNone(mb.advertencia_precision(prec[prec["Horizonte"] < 12]))


class ArchivosTest(unittest.TestCase):
    def setUp(self):
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.carpeta = Path(temporal.name)

    def test_si_falla_la_escritura_queda_lo_anterior(self):
        destinos = [self.carpeta / "a.csv", self.carpeta / "b.csv"]
        for d in destinos:
            d.write_text("antes")
        with self.assertRaises(OSError), reemplazo(*destinos) as temporales:
            temporales[0].write_text("a medias")
            raise OSError("disco lleno")
        self.assertEqual([d.read_text() for d in destinos], ["antes", "antes"])
        with reemplazo(*destinos) as temporales:
            for t in temporales:
                t.write_text("después")
        self.assertEqual([d.read_text() for d in destinos], ["después", "después"])
        self.assertEqual(len(list(self.carpeta.iterdir())), 2)       # no quedan temporales

    def test_registro_y_proyeccion_fijada(self):
        meses = pd.date_range("2026-11-30", periods=13, freq="ME")
        sigma = pd.Series(np.linspace(0, 0.5, 13), index=meses)

        def proy(nivel):
            return {k: pd.Series(nivel + 10.0 * i, index=meses) for i, k in enumerate(mb.ESCENARIOS)}
        with patch.multiple(mb, REGISTRO_CSV=self.carpeta / "r.csv", FIJADA_CSV=self.carpeta / "f.csv"):
            self.assertIsNone(mb.leer_fijada())
            mb.guardar_registro(HOY, proy(100), sigma, "0:100.0000", 0.5, HOY)
            mb.guardar_registro(HOY, proy(200), sigma, "0:100.0000", 0.5, HOY)                # la última del día gana
            mb.guardar_registro(HOY + pd.Timedelta(days=1), proy(300), sigma, "0:100.0000", 0.5, HOY)
            registro = mb.leer_registro()
            self.assertEqual(len(registro), 2 * 3 * 13)
            guardada, _, primera = mb.proyeccion_registrada(registro, meses[0])
            self.assertEqual((primera, guardada["Base (FedWatch)"].iloc[0]), (HOY, 200))
            mb.fijar_proyeccion(HOY, proy(100), sigma, "0:100.0000", 0.5, HOY)
            fijada = mb.leer_fijada()
        self.assertEqual(list(fijada["proy"]), list(mb.ESCENARIOS))
        np.testing.assert_allclose(fijada["sigma"], sigma, atol=1e-5)


class PaginaTest(unittest.TestCase):
    """La página completa, con los modelos de verdad sobre datos sintéticos (tarda unos segundos la primera vez)."""
    @classmethod
    def setUpClass(cls):
        cls.series = series_sinteticas()
        st.cache_resource.clear()

    def setUp(self):
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.carpeta = Path(temporal.name)
        st.cache_data.clear()
        descargas = reemplazar_descargas(self.series, self.carpeta)
        descargas.start()
        self.addCleanup(descargas.stop)
        self.enterContext(patch.object(zc, "descargar", side_effect=OSError("sin red")))
        self.app = AppTest.from_file("app_pages/btc.py", default_timeout=300)

    def _metricas(self):
        return {x.label: x.value for x in self.app.metric}

    def test_probabilidades_automaticas(self):
        self.app.run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self._metricas()["Cambio esperado (FedWatch)"], "+22 pb")
        # Streamlit elige la flecha y el color por el primer carácter: sin el signo, una baja sale verde y hacia arriba
        for x in self.app.metric:
            if x.delta and x.proto.direction != x.proto.MetricDirection.NONE:
                self.assertIn(x.delta[0], "+-", x.label)
        self.assertTrue(any("El M2 de 11-2026 todavía no se publica" in c.value for c in self.app.caption))
        fijada = mb.leer_fijada()
        self.assertEqual(fijada["fecha_calculo"], HOY)
        self.assertEqual(len(mb.leer_registro()), 3 * 13)
        # Las tablas conservan los números aunque falten datos: con texto se ordenarían alfabéticamente
        errores = next(t.value for t in self.app.dataframe if "12 m" in t.value.columns)
        self.assertTrue(errores.isna().any().any())
        self.assertTrue(all(pd.api.types.is_numeric_dtype(x) for x in errores.dtypes))

    def test_probabilidades_de_una_reunion_pasada_no_se_guardan(self):
        self.app.session_state["fw_origen"] = "Manuales"
        self.app.session_state["fw_fecha"] = dt.date(2026, 12, 2)
        self.app.run()
        self.assertFalse(self.app.exception)
        self.assertFalse(mb.FIJADA_CSV.exists() or mb.REGISTRO_CSV.exists())
        avisos = [a.value for a in self.app.warning]
        self.assertTrue(any(a.startswith("Las probabilidades FedWatch tienen 13 días") for a in avisos))
        self.assertTrue(any("09-12-2026, que ya pasó" in a for a in avisos))
        self.assertEqual([n.value for n in self.app.number_input if n.key.startswith("fwp")], [0, 13, 87, 0])

    def test_sin_futuros_usa_las_manuales(self):
        with patch.object(mb, "fedwatch_automatico", side_effect=ValueError("Yahoo no responde")):
            self.app.run()
        self.assertFalse(self.app.exception)
        self.assertTrue(any("Yahoo no responde" in a.value for a in self.app.warning))
        self.assertEqual([n.value for n in self.app.number_input if n.key.startswith("fwp")],
                         list(mb.FEDWATCH_PCT.values()))

    def test_si_falla_la_descarga_lo_explica(self):
        st.cache_resource.clear()
        with patch.object(mb, "get_yf_close", side_effect=ValueError("Yahoo Finance no devolvió datos de BTC-USD")), \
                self.assertLogs(level="ERROR"):
            self.app.run()
        self.assertFalse(self.app.exception)
        self.assertIn("no devolvió datos de BTC-USD", self.app.error[0].value)
        self.assertIn("Reintentar", [b.label for b in self.app.button])

    def test_la_banda_no_usa_datos_posteriores_al_ancla(self):
        d, m, fechas_ipc, *_ = mb.construir_datos(HOY)
        ancla = m.index[-1]
        self.assertEqual(ancla, pd.Timestamp("2026-11-30"))
        fechas = pd.date_range(ancla, periods=13, freq="ME")
        with self.assertRaisesRegex(ValueError, "posteriores al ancla"):
            mb.bandas_garch(mb.modelo_garch(d, fechas_ipc), fechas)
        sigma = mb.bandas_garch(mb.modelo_garch(d.loc[:ancla], fechas_ipc[fechas_ipc <= ancla]), fechas)
        self.assertEqual(sigma.iloc[0], 0)
        self.assertTrue(sigma.is_monotonic_increasing)


if __name__ == "__main__":
    unittest.main()
