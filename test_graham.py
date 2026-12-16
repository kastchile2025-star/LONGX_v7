"""Criterios de Benjamin Graham, sin internet."""

import datetime as dt
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import pandas as pd

import graham as gr
import leyes as lw
import oportunidades as op

HOY = pd.Timestamp("2026-12-16")
CIERRES = pd.date_range("2016-12-31", periods=10, freq="YE")


def empresa(sector="Industrials", industria="Machinery", utilidad=100.0, balance=(900, 300, 2000), dividendo=2005, anios=10, **anual):
    """Los datos de una empresa que cumple los 7 criterios a US$10 por acción. Montos en millones de dólares."""
    utilidades = np.linspace(utilidad * 0.5, utilidad, anios) if np.isscalar(utilidad) else np.array(utilidad, float)
    fines = CIERRES[-anios:]
    tabla = pd.DataFrame({"fin": fines, "utilidad": utilidades * 1e6, **{c: np.nan for c in ("dya", "capex", "dividendos", "recompras")},
                          "ingresos": 1000e6, "patrimonio": 800e6, "deuda": 200e6, "acciones": 100e6,
                          "acciones_presentadas": [f"{f:%Y-%m-%d}" for f in fines], "cik": 1})
    for columna, valor in anual.items():
        tabla[columna] = valor
    empresas = pd.DataFrame([{"ticker": "X", "empresa": "Equis", "sector": sector, "industria": industria, "cik": 1,
                              "cap_yahoo": 1000e6, "cap_precio": 10.0}])
    cierres = pd.DataFrame({"X": 10.0}, index=pd.date_range("2015-01-01", HOY, freq="MS"))
    splits = pd.DataFrame({"ticker": pd.Series(dtype=object), "fecha": pd.Series(dtype="datetime64[ns]"), "ratio": pd.Series(dtype=float)})
    corriente, pasivo, activos = (x * 1e6 for x in balance)
    balances = pd.DataFrame([{"cik": 1, "end": CIERRES[-1], "activo_corriente": corriente, "pasivo_corriente": pasivo, "activos": activos}])
    dividendos = pd.DataFrame([{"ticker": "X", "desde": dividendo, "ultimo": pd.Timestamp("2026-11-01") if dividendo else pd.NaT}])
    return (empresas, tabla, cierres, splits), balances, dividendos


def medir(caso, precio=10.0, **extra):
    datos, balances, dividendos = caso
    fila = {"ticker": "X", "sector": datos[0]["sector"].iloc[0], "precio": precio, "medibles": 7, "calidad": 3,
            "financiera": op.es_financiera(datos[0]["sector"].iloc[0], datos[0]["industria"].iloc[0])} | extra
    return gr.medir(pd.DataFrame([fila]), gr.fundamentos(datos, balances, dividendos, HOY)).iloc[0]


class Criterios(unittest.TestCase):
    def test_una_empresa_que_cumple_los_siete(self):
        f = medir(empresa())
        self.assertEqual({c: f[c] for c in gr.CLAVES}, dict.fromkeys(gr.CLAVES, True))
        self.assertEqual(gr.texto(f), "7 de 7")
        self.assertNotIn("sin dato", " ".join(gr.detalle(f).values()))

    def test_tamano_con_la_inflacion_desde_1972(self):
        self.assertTrue(medir(empresa(ingresos=811e6))["g_tamano"])
        self.assertFalse(medir(empresa(ingresos=809e6))["g_tamano"])
        self.assertIsNone(medir(empresa(ingresos=np.nan))["g_tamano"])
        self.assertTrue(medir(empresa("Utilities", ingresos=100e6))["g_tamano"])   # ahí cuentan los activos

    def test_finanzas_dos_a_uno_y_deuda_bajo_el_capital_de_trabajo(self):
        self.assertTrue(medir(empresa(balance=(600, 300, 2000)))["g_finanzas"])
        self.assertFalse(medir(empresa(balance=(599, 300, 2000)))["g_finanzas"])
        self.assertTrue(medir(empresa(deuda=600e6))["g_finanzas"])
        self.assertFalse(medir(empresa(deuda=601e6))["g_finanzas"])

    def test_sin_deuda_informada_se_acota_con_el_pasivo(self):
        # Activos 1.400 − patrimonio 800 − pasivo corriente 300 = 300 de pasivo no corriente, menos que los 600 de capital
        self.assertTrue(medir(empresa(deuda=np.nan, balance=(900, 300, 1400)))["g_finanzas"])
        self.assertIsNone(medir(empresa(deuda=np.nan, balance=(900, 300, 2000)))["g_finanzas"])

    def test_el_detalle_dice_que_tamano_se_miro(self):
        self.assertIn("de ventas", gr.detalle(medir(empresa()))["g_tamano"])
        self.assertIn("de activos", gr.detalle(medir(empresa("Utilities")))["g_tamano"])

    def test_servicios_publicos_comparan_la_deuda_con_el_patrimonio(self):
        self.assertTrue(medir(empresa("Utilities", deuda=1600e6, balance=(100, 300, 4000)))["g_finanzas"])
        self.assertFalse(medir(empresa("Utilities", deuda=1601e6, balance=(100, 300, 4000)))["g_finanzas"])

    def test_financieras_se_miden_con_seis(self):
        f = medir(empresa("Financials", "Regional Banks"))
        self.assertIsNone(f["g_finanzas"])
        self.assertEqual(gr.texto(f), "6 de 6")

    def test_ganancias_en_los_diez_anios(self):
        self.assertFalse(medir(empresa(utilidad=[50, 60, 70, -1, 80, 90, 90, 100, 100, 100]))["g_ganancias"])
        self.assertIsNone(medir(empresa(anios=8))["g_ganancias"])
        self.assertFalse(medir(empresa(utilidad=[50, -1, 70, 80, 90, 90, 100, 100], anios=8))["g_ganancias"])

    def test_crecimiento_de_un_tercio_entre_promedios_de_tres_anios(self):
        self.assertTrue(medir(empresa(utilidad=[75] * 3 + [80] * 4 + [100] * 3))["g_crecimiento"])
        self.assertFalse(medir(empresa(utilidad=[76] * 3 + [80] * 4 + [100] * 3))["g_crecimiento"])
        perdia = medir(empresa(utilidad=[-10] * 3 + [80] * 4 + [100] * 3))
        self.assertIsNone(perdia["g_crecimiento"])
        self.assertIn("pérdidas", gr.detalle(perdia)["g_crecimiento"])

    def test_dividendos_de_veinte_anios(self):
        self.assertTrue(medir(empresa(dividendo=2007))["g_dividendos"])
        self.assertFalse(medir(empresa(dividendo=2008))["g_dividendos"])
        f = medir(empresa(dividendo=None))
        self.assertFalse(f["g_dividendos"])
        self.assertEqual(gr.detalle(f)["g_dividendos"], "no paga dividendos")

    def test_precio_frente_a_ganancias_y_patrimonio(self):
        caso = empresa(utilidad=[50] * 7 + [100] * 3)   # US$1 de ganancia y US$8 de patrimonio por acción
        self.assertTrue(medir(caso, 15.0)["g_per"])
        self.assertFalse(medir(caso, 15.1)["g_per"])
        self.assertTrue(medir(caso, 13.4)["g_contable"])    # 13,4 × 1,675 = 22,4
        self.assertFalse(medir(caso, 13.5)["g_contable"])   # 13,5 × 1,6875 = 22,8

    def test_el_precio_maximo_es_el_ultimo_que_cumple_los_dos(self):
        for patrimonio in (300e6, 800e6, 3000e6):
            caso = empresa(utilidad=[50] * 7 + [100] * 3, patrimonio=patrimonio)
            tope = medir(caso)["graham_precio"]
            justo, pasado = medir(caso, tope * 0.999), medir(caso, tope * 1.001)
            self.assertTrue(justo["g_per"] and justo["g_contable"])
            self.assertFalse(pasado["g_per"] and pasado["g_contable"])

    def test_con_perdidas_o_patrimonio_negativo_no_hay_precio_que_sirva(self):
        f = medir(empresa(utilidad=[50] * 7 + [-100] * 3))
        self.assertFalse(f["g_per"])
        self.assertTrue(pd.isna(f["graham_precio"]))
        f = medir(empresa(patrimonio=-800e6))
        self.assertFalse(f["g_contable"])
        self.assertEqual(gr.detalle(f)["g_contable"], "patrimonio negativo")

    def test_si_la_empresa_cambio_no_se_mide_su_precio(self):
        f = medir(empresa(), cambio=0.4)
        self.assertIsNone(f["g_per"])
        self.assertIsNone(f["g_contable"])
        self.assertEqual(gr.texto(f), "5 de 7 · 2 sin dato")

    def test_no_toca_las_pruebas_de_buffett(self):
        f = medir(empresa(), roe=False, deuda=True)
        self.assertEqual((f["calidad"], f["roe"], f["deuda"]), (3, False, True))

    def test_una_empresa_sin_medir(self):
        self.assertEqual(gr.texto(medir(empresa(), medibles=0)), "Sin medir")


class Datos(unittest.TestCase):
    def test_la_racha_se_corta_en_el_anio_sin_pago(self):
        pagos = [pd.Timestamp(f"{a}-06-01") for a in (2005, 2006, 2012, 2013, 2014)]
        self.assertEqual(gr.racha(pagos), (2012, pd.Timestamp("2014-06-01")))
        self.assertEqual(gr.racha([]), (None, None))

    def test_trimestres_terminados(self):
        t = gr._trimestres(dt.date(2026, 12, 16))
        self.assertEqual((t[0], t[-1], len(t)), ((2024, 4), (2026, 3), 8))
        self.assertEqual(gr._trimestres(dt.date(2027, 1, 2))[-1], (2026, 4))

    def test_balances_incompletos_no_reemplazan_la_copia(self):
        poco = json.dumps({"data": [{"cik": 1, "end": "2025-12-31", "val": 5}]}).encode()
        with TemporaryDirectory() as carpeta, patch.object(gr, "BALANCES", Path(carpeta) / "b.parquet"), \
                patch.object(op, "_bajar", return_value=poco):
            gr.BALANCES.write_bytes(b"copia anterior")
            with self.assertRaises(ValueError):
                gr.actualizar_balances()
            self.assertEqual(gr.BALANCES.read_bytes(), b"copia anterior")

    def test_dividendos_conservan_lo_que_yahoo_no_devuelve(self):
        nuevos = pd.DataFrame({"ticker": ["A", "B"], "desde": [2010.0, 2012.0], "ultimo": [HOY, HOY]})
        with TemporaryDirectory() as carpeta, patch.object(gr, "DIVIDENDOS", Path(carpeta) / "d.parquet"), \
                patch.object(gr, "bajar_dividendos", return_value=nuevos):
            pd.DataFrame({"ticker": ["A", "C"], "desde": [2000.0, 2001.0], "ultimo": [HOY, HOY]}).to_parquet(gr.DIVIDENDOS)
            gr.actualizar_dividendos(["A", "B", "C"])
            guardado = pd.read_parquet(gr.DIVIDENDOS).set_index("ticker")["desde"].to_dict()
        self.assertEqual(guardado, {"A": 2010.0, "B": 2012.0, "C": 2001.0})


class Textos(unittest.TestCase):
    def test_cada_idea_remite_a_una_ley_de_buffett_que_existe(self):
        titulos = {ley["titulo"] for ley in lw.LEYES}
        self.assertEqual([i["ley"] for i in gr.IDEAS if i["ley"] not in titulos], [])

    def test_las_claves_no_chocan_con_las_de_buffett(self):
        self.assertFalse(set(gr.CLAVES) & (set(op.PRUEBAS) | {"calidad", "medibles"}))

    def test_las_citas_estan_textuales_en_su_pagina(self):
        faltan = gr.verificar()
        if faltan is None:
            self.skipTest("el libro no está en este equipo")
        self.assertEqual(faltan, [])


if __name__ == "__main__":
    unittest.main()
