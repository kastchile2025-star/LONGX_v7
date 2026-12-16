"""Empresas fuera del S&P 500: descarga interrumpida, precios y motivos."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import urllib.error

import pandas as pd

import empresas_extra as ex
import oportunidades as op


class ExtraTest(unittest.TestCase):
    def setUp(self):
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.enterContext(patch.multiple(op, CARPETA=Path(temporal.name)))
        self.enterContext(patch.multiple(ex, RITMO=0.0))
        self.universo = pd.DataFrame({"ticker": [f"T{i}" for i in range(40)], "empresa": "X", "sector": "Industrials",
                                      "industria": "X", "cik": range(40), "cap_yahoo": 2e9, "cap_precio": 10.0})

    def actualizar(self, estados):
        def precios(tickers, inicio):
            return (pd.DataFrame(10.0, index=pd.bdate_range("2026-12-01", periods=3), columns=tickers),
                    pd.DataFrame({"fecha": pd.to_datetime([]), "ticker": pd.Series(dtype=str), "ratio": pd.Series(dtype=float)}))
        with patch.object(ex, "universo", lambda aviso: self.universo.copy()), \
                patch.multiple(op, _tabla_empresa=estados, _precios=precios):
            return ex.actualizar()

    @staticmethod
    def estados(e):
        return pd.DataFrame({"fin": pd.date_range("2020-12-31", periods=6, freq="YE"), "utilidad": 1.0})

    def test_si_la_sec_frena_se_detiene_y_despues_continua(self):
        pedidas = []

        def frenada(e):
            pedidas.append(e.cik)
            if e.cik >= 10:
                raise urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None)
            return self.estados(e)
        with self.assertRaisesRegex(ValueError, "10 de 40"):
            self.actualizar(frenada)
        self.assertLess(len(pedidas), 30)   # no insiste con las que faltan
        self.assertFalse(ex.disponible())

        pedidas.clear()

        def normal(e):
            pedidas.append(e.cik)
            return self.estados(e)
        self.assertEqual(self.actualizar(normal), [])
        self.assertEqual(sorted(pedidas), list(range(10, 40)))
        self.assertEqual(ex.cargar()[1]["cik"].nunique(), 40)
        self.assertEqual(list((op.CARPETA / "otras").glob("parcial_*")), [])

    def test_empresa_sin_informes_anuales_queda_con_su_motivo(self):
        def estados(e):
            if e.cik == 3:
                raise urllib.error.HTTPError("u", 404, "Not Found", {}, None)
            if e.cik == 4:
                tabla = pd.DataFrame()
                tabla.attrs["motivo"] = "Empresa nueva"
                return tabla
            return self.estados(e)
        self.assertEqual(self.actualizar(estados), [])
        motivo = ex.cargar()[0].set_index("ticker")["motivo"]
        self.assertIn("SEC", motivo["T3"])
        self.assertEqual((motivo["T4"], motivo["T5"]), ("Empresa nueva", ""))

    def test_precio_de_hoy_salvo_que_cambien_las_acciones(self):
        empresas = pd.DataFrame({"ticker": ["A", "B", "C"], "cap_yahoo": [1000.0] * 3, "cap_precio": [10.0] * 3})
        cierres = pd.DataFrame({"A": [11.0], "B": [11.0]}, index=pd.to_datetime(["2026-12-15"]))
        hoy = pd.DataFrame({"precio": [12.0, 6.0], "cap": [1200.0, 1200.0]}, index=["A", "B"])   # B dividió 2 por 1
        self.assertEqual(ex.precios(empresas, cierres, hoy).to_dict(), {"A": 12.0, "B": 11.0, "C": 10.0})
        self.assertEqual(ex.precios(empresas, cierres).to_dict(), {"A": 11.0, "B": 11.0, "C": 10.0})


class EscalaTest(unittest.TestCase):
    def test_empresa_casi_sin_ventas_no_cambia_de_escala(self):
        fines = pd.date_range("2021-12-31", periods=5, freq="YE")
        anual = pd.DataFrame({"fin": fines, "ingresos": 1e6, "utilidad": -1e8, "dya": 0.0, "capex": 0.0, "dividendos": 0.0,
                              "recompras": 0.0, "acciones": 300e6, "acciones_presentadas": "2026-02-20", "patrimonio": 1e9,
                              "deuda": 0.0})
        sin_splits = pd.DataFrame({"fecha": pd.to_datetime([]), "ratio": []})
        cierres = pd.Series(40.0, index=pd.bdate_range("2021-01-01", "2026-12-15"))   # vale 12.000 veces sus ventas
        self.assertEqual(op.historia(anual, sin_splits, cierres, acciones_yahoo=340e6)["acciones_hoy"].iloc[-1], 300e6)
        # Y si el informe viene en miles, se corrige
        miles = anual.assign(acciones=300e3)
        self.assertAlmostEqual(op.historia(miles, sin_splits, cierres, acciones_yahoo=340e6)["acciones_hoy"].iloc[-1], 300e6)


class MotivoTest(unittest.TestCase):
    @staticmethod
    def dato(inicio, fin, valor, formulario="10-Q"):
        return {"start": inicio, "end": fin, "val": valor, "form": formulario, "filed": fin}

    def test_empresa_nueva_muestra_su_ultimo_trimestre(self):
        def concepto(*datos):
            return {"units": {"USD": list(datos)}}
        gaap = {"Revenues": concepto(self.dato("2025-07-01", "2025-09-30", 5576e6), self.dato("2026-07-01", "2026-09-30", 14575e6),
                                     self.dato("2026-01-01", "2026-09-30", 27083e6)),
                "NetIncomeLoss": concepto(self.dato("2026-07-01", "2026-09-30", -4e6))}
        texto = op.motivo_sin_anuales({"facts": {"us-gaap": gaap}})
        self.assertIn("ventas US$14.575 M (US$5.576 M un año antes) y utilidad neta −US$4 M.", texto)
        self.assertIn("30-09-2026", texto)

    def test_empresa_extranjera(self):
        hechos = {"facts": {"ifrs-full": {"Revenue": {"units": {"TWD": [self.dato("2025-01-01", "2025-12-31", 1, "20-F")]}}}}}
        self.assertIn("20-F", op.motivo_sin_anuales(hechos))


if __name__ == "__main__":
    unittest.main()
