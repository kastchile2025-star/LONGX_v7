import unittest

import pandas as pd

import indices_empresas as ix


def datos(tickers, ciks):
    empresas = pd.DataFrame({"ticker": tickers, "cik": ciks})
    anual = pd.DataFrame({"cik": ciks})
    fecha = pd.to_datetime(["2026-12-15"])
    cierres = pd.DataFrame(20.0, index=fecha, columns=tickers)
    splits = pd.DataFrame({"ticker": tickers})
    return empresas, anual, cierres, splits


class IndicesTest(unittest.TestCase):
    def test_conserva_el_primer_universo_y_filtra_las_cuatro_tablas(self):
        medio, pequeno = ix.INDICES
        base = datos(["BASE"], [1])
        fuentes = [(medio, datos(["NUEVO", "MED"], [1, 2])),
                   (pequeno, datos(["MED", "PEQ"], [3, 4])),
                   (ix.OTRAS, datos(["PEQB", "OTRA"], [4, 5]))]

        fuera, todas = ix.reunir(base, fuentes)

        self.assertEqual(fuera[0].set_index("ticker")["indice"].to_dict(), {"MED": medio, "PEQ": pequeno, "OTRA": ix.OTRAS})
        self.assertEqual(todas[0]["ticker"].tolist(), ["BASE", "MED", "PEQ", "OTRA"])
        self.assertEqual(todas[1]["cik"].tolist(), [1, 2, 4, 5])
        self.assertEqual(todas[2].columns.tolist(), ["BASE", "MED", "PEQ", "OTRA"])
        self.assertEqual(todas[3]["ticker"].tolist(), ["BASE", "MED", "PEQ", "OTRA"])
