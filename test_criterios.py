"""Las pruebas de Buffett en las posiciones del portafolio."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

import oportunidades as op
import panel_criterios as cr


def empresa(ticker, cik, utilidad, deuda=10e6, acciones=100e6):
    """Las cuatro tablas de op.cargar() con una empresa de 10 años."""
    fines = pd.date_range(end=f"{pd.Timestamp.today().year - 1}-12-31", periods=10, freq="YE")
    u = pd.Series(np.linspace(utilidad, utilidad * 2, 10))
    anual = pd.DataFrame({"fin": fines, "ingresos": 1e9, "utilidad": u, "dya": 1e6, "capex": 1e6, "dividendos": u * 0.9,
                          "recompras": 0.0, "acciones": acciones,
                          "acciones_presentadas": [f"{f + pd.Timedelta(days=50):%Y-%m-%d}" for f in fines],
                          "patrimonio": 300e6, "deuda": deuda, "cik": cik})
    dias = pd.bdate_range(fines[0] - pd.Timedelta(days=30), pd.Timestamp.today())
    cierres = pd.DataFrame({ticker: np.linspace(10, 30, len(dias))}, index=dias)
    tabla = pd.DataFrame([dict(ticker=ticker, empresa=ticker, sector="Information Technology", industria="Software", cik=cik)])
    return tabla, anual, cierres, pd.DataFrame({"fecha": pd.to_datetime([]), "ticker": [], "ratio": []})


class CriteriosTest(unittest.TestCase):
    def setUp(self):
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        carpeta = Path(temporal.name)
        self.datos = empresa("AAA", 1, 100e6)
        self.enterContext(patch.multiple(op, CARPETA=carpeta, _ARCHIVOS={n: carpeta / f"{n}.parquet" for n in op._ARCHIVOS}))
        for nombre, tabla in zip(("empresas", "anual", "cierres", "splits"), self.datos):
            tabla.to_parquet(carpeta / f"{nombre}.parquet")
        for f in (cr._datos, cr.medianas, cr._fuera, cr.fuentes_fuera, cr._descargados):
            f.clear()
            self.addCleanup(f.clear)

    def medir(self, precios):
        return cr.medir(precios, 0.10, 0.10, 0.03, 0.25)

    def test_da_lo_mismo_que_oportunidades(self):
        hoy = self.datos[2].iloc[-1].copy()
        hoy["AAA"] = 12.0
        f = op.evaluar(self.datos, (hoy, self.datos[3]), 0.10).iloc[0]
        c = self.medir({"AAA": 12.0})["AAA"]
        self.assertEqual((c["calidad"], c["compra"]), (f["calidad"], f["compra"]))
        self.assertAlmostEqual(c["margen"], f["margen_seguridad"])
        self.assertTrue(c["texto"].startswith(f"{f['calidad']} de 7"))

    def test_fuera_del_indice_se_compara_con_la_mediana_del_indice(self):
        # Su margen neto es menor que el del índice: comparada solo consigo misma lo habría pasado
        ajena = {"tipo": "empresa", "datos": empresa("ZZZ", 2, 70e6)}
        with patch.object(op, "fuera_del_indice", return_value=ajena):
            c = self.medir({"ZZZ": 12.0})["ZZZ"]
        self.assertIn(op.PRUEBAS["margen"][0], c["falla"])

    def test_empresa_con_perdidas(self):
        ajena = {"tipo": "empresa", "datos": empresa("ZZZ", 2, -50e6, deuda=0.0)}
        with patch.object(op, "fuera_del_indice", return_value=ajena):
            c = self.medir({"ZZZ": None})["ZZZ"]
        self.assertIn(op.PRUEBAS["ganancias"][0], c["falla"])
        self.assertNotIn(op.PRUEBAS["deuda"][0], c["falla"])   # no debe nada
        self.assertIsNone(c["margen"])

    def test_fondo_y_descarga_fallida(self):
        def fuente(ticker):
            if ticker == "FON":
                return {"tipo": "fondo", "datos": None}
            raise OSError("sin red")
        with patch.object(op, "fuera_del_indice", side_effect=fuente):
            r = self.medir({"FON": 10.0, "ZZZ": 5.0, "AAA": 1000.0})
        self.assertEqual(r["FON"]["texto"], "No aplica (fondo)")
        self.assertEqual(r["ZZZ"]["texto"], "Sin datos")
        self.assertFalse(r["AAA"]["compra"])
        self.assertIn("FON: fondo, no se mide.", cr.resumen(r, 0.25))

    def test_resumen(self):
        base = dict(financiera=False)
        r = {"A": dict(calidad=7, compra=False, **base), "B": dict(calidad=6, compra=True, **base),
             "C": dict(calidad=2, compra=True, **base)}
        texto = cr.resumen(r, 0.25)
        self.assertIn("2 de 3 empresas pasan 6 o 7 pruebas (A y B)", texto)
        self.assertIn("bajo su valor calculado: B.", texto)
        self.assertEqual(cr.resumen({}, 0.25), "")


if __name__ == "__main__":
    unittest.main()
