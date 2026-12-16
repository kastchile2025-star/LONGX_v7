"""Detección de empresas que están siendo compradas, sin internet."""

import json
import unittest
import urllib.error
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import pandas as pd

import acuerdos as ac

EFECTIVO = ("Merger. At the Effective Time, each share of common stock, par value $0.01 per share, of the Company (other than "
            "shares owned by Parent) will be converted into the right to receive $205.00 in cash, without interest.")
HOY = pd.Timestamp("2026-12-16")


def sec(filas, paginas):
    """Una SEC de mentira: `filas` son (fecha, formulario, puntos) y `paginas` el texto del 8-K de cada fecha."""
    recientes = {"filingDate": [f for f, *_ in filas], "form": [x[1] for x in filas], "items": [x[2] for x in filas],
                 "accessionNumber": [f"{i:010d}-26-000001" for i in range(len(filas))],
                 "primaryDocument": [f"{f}.htm" for f, *_ in filas]}

    def bajar(url):
        return (json.dumps({"filings": {"recent": recientes}}) if "submissions" in url
                else paginas[url.rsplit("/", 1)[1].removesuffix(".htm")])
    return bajar


def revisar(filas, paginas, empresa="Acme Corp."):
    return ac.revisar(1, empresa, HOY - pd.DateOffset(months=24), sec(filas, paginas))


class Contrato(unittest.TestCase):
    def leer(self, texto, empresa="Acme Corp."):
        d = ac.leer_contrato(ac.texto_plano(texto), empresa)
        return d["papel"], d["efectivo"], d["acciones"]

    def test_la_comprada_y_el_pago_en_efectivo(self):
        self.assertEqual(self.leer(EFECTIVO), ("comprada", 205.0, False))

    def test_la_compradora_informa_las_acciones_de_la_otra(self):
        texto = ("each share of common stock, par value $0.01 per share, of Veeco (“Veeco Common Stock”), issued and outstanding "
                 "(other than shares owned by Acme) will be converted into the right to receive 0.3575 shares of Acme common stock")
        self.assertEqual(self.leer(texto), ("compradora", None, True))
        self.assertEqual(self.leer(texto, "Veeco Instruments Inc."), ("comprada", None, True))

    def test_la_compradora_definida_como_parent(self):
        texto = "Acme Holdings, Inc., a Delaware corporation (“Parent”), agreed to buy Beta, Inc. (the “Company”). " + EFECTIVO
        self.assertEqual(self.leer(texto)[0], "compradora")
        self.assertEqual(self.leer(texto, "Beta, Inc.")[0], "comprada")

    def test_efectivo_y_acciones_sin_confundir_el_valor_nominal(self):
        texto = ("each share of Acme common stock will be converted into the right to receive (i) $17.25 in cash and 0.0856 of a "
                 "share of common stock, par value $0.01 per share, of Beta")
        self.assertEqual(self.leer(texto), ("comprada", 17.25, True))


class Revision(unittest.TestCase):
    ANUNCIO = [("2026-10-05", "8-K", "1.01,9.01"), ("2026-10-05", "DEFA14A", "")]

    def test_anuncio_en_curso(self):
        d = revisar(self.ANUNCIO, {"2026-10-05": EFECTIVO})
        self.assertEqual((d["papel"], d["efectivo"], d["estado"], d["fecha"]), ("comprada", 205.0, "en curso", "2026-10-05"))

    def test_cerrado_si_cambio_de_dueno(self):
        filas = [("2026-12-01", "8-K", "2.01,3.01,5.01"), *self.ANUNCIO]
        self.assertEqual(revisar(filas, {"2026-10-05": EFECTIVO})["estado"], "cerrado")

    def test_terminado_solo_si_termina_el_contrato_de_fusion(self):
        filas = [("2026-12-01", "8-K", "1.02"), *self.ANUNCIO]
        prestamo = "Item 1.02 Termination of a Material Definitive Agreement. The term loan was repaid."
        fusion = "Item 1.02 Termination of a Material Definitive Agreement. The parties terminated the Merger Agreement."
        self.assertEqual(revisar(filas, {"2026-10-05": EFECTIVO, "2026-12-01": prestamo})["estado"], "en curso")
        self.assertEqual(revisar(filas, {"2026-10-05": EFECTIVO, "2026-12-01": fusion})["estado"], "terminado")

    def test_un_contrato_que_no_es_de_fusion_no_cuenta(self):
        self.assertIsNone(revisar(self.ANUNCIO, {"2026-10-05": "New credit facility."})["papel"])


class Candidatas(unittest.TestCase):
    def test_lee_el_indice_de_la_sec(self):
        t = ac.leer_indice(["Form Type   Company Name      CIK         Date Filed  File Name", "-" * 80,
                            "DEFM14A          PTC Inc.                 857005      2026-11-13  edgar/data/857005/x.txt    ",
                            "SC 14D9          ACME CORP  /DE/          12          2026-11-14  edgar/data/12/y.txt",
                            "10-K             OTRA                     13          2026-11-14  edgar/data/13/z.txt"])
        self.assertEqual(list(zip(t["forma"], t["cik"])), [("DEFM14A", 857005), ("SC 14D9", 12)])

    def test_prioridad_y_avisos_junto_a_un_8k(self):
        f = pd.DataFrame([("DEFM14A", 5, "2026-11-13"), ("DEFA14A", 7, "2026-12-10"), ("8-K", 7, "2026-12-10"),
                          ("DEFA14A", 8, "2026-12-10"), ("8-K", 9, "2026-12-10")], columns=["forma", "cik", "fecha"])
        sellos = ac.candidatas(f.assign(fecha=pd.to_datetime(f["fecha"])), [3], HOY)
        self.assertEqual(list(sellos), [3, 5, 7])
        self.assertEqual(sellos[5], "2026-11-13")

    def test_precio_fijo(self):
        rng = np.random.default_rng(1)
        c = pd.DataFrame({"FIJA": 212 * (1 + rng.normal(0, .001, 40)), "NORMAL": 100 * np.cumprod(1 + rng.normal(0, .015, 40)),
                          "SIN": np.nan}, index=pd.bdate_range("2026-10-01", periods=40))
        self.assertEqual(ac.precio_fijo(c), {"FIJA"})


class Actualizacion(unittest.TestCase):
    def test_se_detiene_si_la_sec_rechaza_y_no_repite_lo_leido(self):
        empresas = pd.DataFrame({"ticker": ["A", "B", "C"], "empresa": ["Aa", "Bb", "Cc"], "cik": [1, 2, 3]})
        formularios = pd.DataFrame({"forma": "DEFM14A", "cik": [1, 2, 3], "fecha": pd.Timestamp("2026-12-01")})
        cierres = pd.DataFrame({"A": [1.0, 2.0]}, index=pd.bdate_range("2026-12-01", periods=2))
        vistos, rechaza = [], [2]

        def revisar(cik, *_):
            vistos.append(cik)
            if cik in rechaza:
                raise urllib.error.HTTPError("", 403, "", None, None)
            return {"papel": None}

        with TemporaryDirectory() as d, patch.object(ac, "ARCHIVO", Path(d) / "a.json"), \
                patch.object(ac, "indice", lambda hoy: formularios), patch.object(ac, "revisar", revisar):
            self.assertEqual(ac.actualizar(empresas, cierres, hoy=HOY), 2)
            self.assertEqual(vistos, [1, 2])
            self.assertFalse(ac.al_dia(HOY))
            rechaza.clear()
            self.assertEqual(ac.actualizar(empresas, cierres, hoy=HOY), 0)
            self.assertEqual(vistos, [1, 2, 2, 3])
            self.assertTrue(ac.al_dia(HOY))


class Marca(unittest.TestCase):
    A = {"papel": "comprada", "efectivo": 212.0, "acciones": False, "estado": "en curso", "fecha": "2026-10-15", "enlace": "x"}

    def test_en_curso(self):
        e = ac.vigente(self.A, 212.5)
        self.assertTrue(e["firme"])
        self.assertEqual(e["corto"], "US$212.00 en efectivo")

    def test_la_compradora_y_el_acuerdo_terminado_no_se_marcan(self):
        self.assertIsNone(ac.vigente(self.A | {"papel": "compradora"}, 212.5, fijo=True))
        self.assertIsNone(ac.vigente(self.A | {"estado": "terminado"}, 180.0))

    def test_una_oferta_lejos_del_precio_no_se_toma_por_vigente(self):
        self.assertIsNone(ac.vigente(self.A, 100.0))

    def test_solo_precio_fijo_queda_por_confirmar(self):
        e = ac.vigente(None, 50.0, fijo=True)
        self.assertEqual((e["corto"], e["firme"]), ("Por confirmar", False))

    def test_ya_comprada(self):
        self.assertEqual(ac.vigente(self.A | {"estado": "cerrado"}, 211.9)["corto"], "Ya comprada")

    def test_columnas(self):
        r = pd.DataFrame({"ticker": ["PAG", "X"], "cik": [1, 2], "precio": [212.5, np.nan]})
        r = ac.marcar(r, {1: self.A}, set())
        self.assertEqual(r["comprada"].tolist(), [True, False])
        self.assertEqual(r["acuerdo"].tolist(), ["US$212.00 en efectivo", ""])


if __name__ == "__main__":
    unittest.main()
