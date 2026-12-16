import datetime as dt
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

import mercado as mk
import oportunidades as op


class CotizacionesTest(unittest.TestCase):
    def setUp(self):
        self.fecha = dt.date(2026, 12, 14)
        self.sesiones = pd.date_range(end=self.fecha, periods=2)

    def test_respuesta_vacia_sin_columna_de_splits(self):
        columnas = pd.MultiIndex.from_tuples([("Close", "AAA")])
        respuesta = pd.DataFrame([[np.nan], [np.nan]], index=self.sesiones, columns=columnas)
        with patch.object(op.yf, "download", return_value=respuesta):
            with self.assertRaisesRegex(ValueError, "cierres válidos"):
                op.precios_hoy(["AAA"], self.fecha)

    def test_cotizacion_sin_datos_corporativos(self):
        columnas = pd.MultiIndex.from_tuples([("Close", "AAA")])
        respuesta = pd.DataFrame([[100.0], [101.0]], index=self.sesiones, columns=columnas)
        with patch.object(op.yf, "download", return_value=respuesta):
            with self.assertRaisesRegex(ValueError, "sin datos de divisiones"):
                op.precios_hoy(["AAA"], self.fecha)

    def test_cotizacion_parcial_usa_solo_la_ultima_sesion(self):
        columnas = pd.MultiIndex.from_product([["Close", "Stock Splits"], ["AAA", "BBB"]])
        respuesta = pd.DataFrame([[99.0, 15.0, 2.0, 3.0], [101.0, np.nan, 0.0, np.nan]],
                                 index=self.sesiones, columns=columnas)
        with patch.object(op.yf, "download", return_value=respuesta):
            precios, fecha, splits = op.precios_hoy(["AAA", "BBB"], self.fecha)
        self.assertEqual(precios.to_dict(), {"AAA": 101.0})
        self.assertEqual(fecha.date(), self.fecha)
        self.assertEqual(splits[["ticker", "ratio"]].values.tolist(), [["AAA", 2.0]])

    def test_fred_respalda_al_tesoro(self):
        hoy = pd.Timestamp.today().normalize()
        anterior = hoy - pd.Timedelta(days=1)
        csv = f"observation_date,DGS10\n{hoy:%Y-%m-%d},4.86\n{anterior:%Y-%m-%d},4.88\n".encode()
        with patch.object(mk, "_bajar", side_effect=[TimeoutError(), csv]) as bajar:
            tabla = mk._bajar_bono_10_anios()
        self.assertEqual(bajar.call_count, 2)
        self.assertEqual(tabla.index[-1], hoy)
        self.assertAlmostEqual(tabla["bono"].iloc[-1], 0.0486)


class DescargaTest(unittest.TestCase):
    """Una fuente caída no debe reemplazar los datos guardados."""
    def setUp(self):
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        carpeta = Path(temporal.name)
        self.enterContext(patch.multiple(op, CARPETA=carpeta,
                                         _ARCHIVOS={n: carpeta / f"{n}.parquet" for n in op._ARCHIVOS}))
        self.tickers = [f"T{i}" for i in range(20)]
        self.universo = pd.DataFrame({"ticker": self.tickers, "empresa": self.tickers, "sector": "Industrials",
                                      "industria": "X", "cik": range(20)})

    def actualizar(self, fallan=(), sin_precio=(), utilidad=1.0):
        def estados(e):
            if e.ticker in fallan:
                raise OSError("HTTP 429")
            tabla = pd.DataFrame({"fin": [pd.Timestamp("2025-12-31")], "utilidad": [utilidad]})
            tabla.attrs["ultimos_12_meses"] = (utilidad * 2, dt.date(2026, 9, 30))
            return tabla
        cierres = pd.DataFrame(10.0, index=pd.bdate_range("2026-12-01", periods=3),
                               columns=[t for t in self.tickers if t not in sin_precio])
        splits = pd.DataFrame({"fecha": pd.to_datetime([]), "ticker": pd.Series(dtype=str), "ratio": pd.Series(dtype=float)})
        with patch.multiple(op, universo=self.universo.copy, _tabla_empresa=estados, _capitalizacion=lambda t: 1e9,
                            _precios=lambda *a: (cierres, splits)):
            return op.actualizar()

    def test_falla_masiva_conserva_la_copia(self):
        self.actualizar()
        previo = {n: a.read_bytes() for n, a in op._ARCHIVOS.items()}
        with self.assertRaisesRegex(ValueError, "15 de 20"):
            self.actualizar(fallan=self.tickers[:15], utilidad=2.0)
        with self.assertRaisesRegex(ValueError, "Yahoo Finance no devolvió precios"):
            self.actualizar(sin_precio=self.tickers[:15], utilidad=2.0)
        self.assertEqual({n: a.read_bytes() for n, a in op._ARCHIVOS.items()}, previo)

    def test_falla_aislada_mantiene_los_datos_de_esa_empresa(self):
        self.actualizar()
        errores = self.actualizar(fallan=["T3"], utilidad=2.0)
        self.assertIn("se conservan", errores[0])
        empresas, anual, _, _ = op.cargar()
        utilidad = anual.set_index("cik")["utilidad"]
        self.assertEqual((len(utilidad), utilidad[3], utilidad[4]), (20, 1.0, 2.0))
        self.assertEqual(empresas.set_index("ticker")["utilidad_12m"][["T3", "T4"]].tolist(), [2.0, 4.0])

    def test_utilidad_de_los_ultimos_12_meses(self):
        def dato(inicio, fin, valor, formulario):
            return {"start": inicio, "end": fin, "val": valor, "form": formulario, "filed": fin}
        datos = [dato("2025-01-01", "2025-12-31", 100, "10-K"), dato("2025-01-01", "2025-09-30", 70, "10-Q"),
                 dato("2025-07-01", "2025-09-30", 25, "10-Q")]
        hechos = {"facts": {"us-gaap": {"NetIncomeLoss": {"units": {"USD": datos}}}}}
        self.assertEqual(op._ultimos_12_meses(hechos), (None, None))
        datos += [dato("2026-01-01", "2026-09-30", 40, "10-Q"), dato("2026-07-01", "2026-09-30", 5, "10-Q")]
        self.assertEqual(op._ultimos_12_meses(hechos), (70.0, dt.date(2026, 9, 30)))


if __name__ == "__main__":
    unittest.main()
