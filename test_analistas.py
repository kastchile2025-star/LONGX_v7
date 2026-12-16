"""Pruebas de las notas de los bancos y los hechos relevantes. No usan internet."""
import datetime as dt
import json
import unittest
from unittest.mock import patch

import pandas as pd
import streamlit as st
from streamlit.testing.v1 import AppTest

import analistas as an
import graficos_interactivos as gi
import panel_analistas as pa

HOY = pd.Timestamp("2026-12-15")


def nota(fecha, firma, objetivo, previo=None, equivale="Mantener", fuente="Yahoo Finance"):
    return {"fecha": pd.Timestamp(fecha), "firma": firma, "accion": "Mantiene", "calificacion": "Neutral",
            "equivale": equivale, "objetivo": objetivo, "objetivo_previo": previo, "fuente": fuente, "enlace": "https://x"}


def notas(*filas):
    return pd.DataFrame(filas, columns=an.COLUMNAS_NOTAS)


class TitularesTest(unittest.TestCase):
    def leer(self, titulo, ticker="HUBB", empresa="Hubbell Incorporated"):
        return an.leer_titular(titulo, ticker, empresa)

    def test_formatos_reales(self):
        casos = [
            ("Wells Fargo maintains Hubbell at Equal-Weight, lowers price target to $463 from $525", "HUBB",
             "Hubbell Incorporated", ("Wells Fargo", "Mantiene", "Mantener", 463, 525)),
            ("JP Morgan upgrades Hubbell to Overweight from Neutral, raises price target to $542 from $470", "HUBB",
             "Hubbell Incorporated", ("JP Morgan", "Sube la calificación", "Comprar", 542, 470)),
            ("J.P. Morgan Maintains Hubbell(HUBB.US) With Hold Rating, Cuts Target Price to $470", "HUBB",
             "Hubbell Incorporated", ("JP Morgan", "Mantiene", "Mantener", 470, None)),
            ("Wells Fargo Maintains PulteGroup(PHM.US) With Buy Rating, Maintains Target Price $155", "PHM", "PulteGroup",
             ("Wells Fargo", "Mantiene", "Comprar", 155, None)),
            ("BTIG reiterates Buy on Nike stock, keeps $50 price target", "NKE", "Nike, Inc.",
             ("BTIG", "Reitera", "Comprar", 50, None)),
            ("Nike price target lowered to $35 from $38 at JPMorgan", "NKE", "Nike, Inc.",
             ("JP Morgan", "Cambia el precio objetivo", None, 35, 38)),
            ("Nike stock price target lowered by UBS to $33 on weak sales momentum", "NKE", "Nike, Inc.",
             ("UBS", "Cambia el precio objetivo", None, 33, None)),
        ]
        for titulo, ticker, empresa, esperado in casos:
            with self.subTest(titulo):
                x = self.leer(titulo, ticker, empresa)
                self.assertEqual((x["firma"], x["accion"], x["equivale"], x["objetivo"], x["objetivo_previo"]), esperado)

    def test_ignora_lo_que_no_es_la_nota_de_un_banco_sobre_la_empresa(self):
        for titulo in ("PulteGroup, Inc. Stock 12‑Month Price Target Cut to $134.19, Implies 8% Upside",
                       "Weekly Recap: Gumbs named president and COO and Morgan Stanley lowers target",
                       "Wells Fargo maintains Eaton at Overweight, lowers price target to $463 from $525",   # otra empresa
                       "Wells Fargo maintains Hubbell at Wonderful, lowers price target to $463 from $525",
                       "Cantor Fitzgerald Cut Its Nike Target to $33 From $38. Is Even That Too Generous?"):
            with self.subTest(titulo):
                self.assertIsNone(self.leer(titulo))

    def test_nombre_unico_de_cada_banco(self):
        self.assertEqual({an.firma(x) for x in ("JP Morgan", "J.P. Morgan", "JPMorgan", "JPMorgan Chase & Co.")},
                         {"JP Morgan"})
        self.assertEqual({an.firma(x) for x in ("B of A Securities", "BofA", "Bank of America")}, {"Bank of America"})
        self.assertEqual({an.firma("Truist"), an.firma("Truist Securities")}, {"Truist"})
        self.assertEqual(an.firma("Loop Capital"), "Loop Capital")

    def test_noticias_sin_repetidos_ni_paginas_automaticas(self):
        t = pd.DataFrame([(HOY, titulo, "Medio", "https://x") for titulo in (
            "Hubbell Names Gregory Gumbs President and COO", "Hubbell names Gregory Gumbs president and COO",
            "Hubbell Inc (HUBB) Stock Forecasts", "Emerson Has Been Raising Dividends",
            "JP Morgan upgrades Hubbell to Overweight from Neutral, raises price target to $542 from $470")],
            columns=an.COLUMNAS_TITULARES)
        self.assertEqual(list(an.noticias([t, t], "HUBB", "Hubbell Incorporated")["titular"]),
                         ["Hubbell Names Gregory Gumbs President and COO"])
        self.assertTrue(an.noticias([], "HUBB", "Hubbell").empty)


class NotasTest(unittest.TestCase):
    def test_la_misma_nota_en_dos_fuentes_cuenta_una_vez(self):
        yahoo = notas(nota("2026-11-11", "JP Morgan", 470, 486), nota("2026-10-28", "JP Morgan", 470, 485))
        prensa = notas(nota("2026-11-12", "JP Morgan", 470, fuente="Moomoo"),
                       nota("2026-12-09", "JP Morgan", 542, fuente="Moomoo"),
                       nota("2026-12-07", "JP Morgan", 542, 470, "Comprar", "TradingView"))
        t = an.unir_notas(yahoo, prensa)
        self.assertEqual(list(zip(t["objetivo"], t["fuente"])),
                         [(542, "TradingView"), (470, "Yahoo Finance"), (470, "Yahoo Finance")])

    def test_sirve_con_una_sola_fuente_o_ninguna(self):
        una = notas(nota("2026-12-07", "UBS", 100))
        for a, b in ((una, pd.DataFrame()), (pd.DataFrame(), una)):
            self.assertEqual(len(an.unir_notas(a, b)), 1)
        self.assertEqual(list(an.unir_notas(pd.DataFrame(), pd.DataFrame()).columns), an.COLUMNAS_NOTAS)

    def test_vigentes_la_ultima_de_cada_banco_en_un_anio_y_tras_el_split(self):
        t = notas(nota("2026-12-07", "JP Morgan", 542), nota("2026-11-11", "JP Morgan", 470),
                  nota("2026-06-01", "UBS", 900), nota("2025-12-01", "Baird", 700), nota("2026-12-01", "BMO", None))
        self.assertEqual(list(an.vigentes(t, HOY)["firma"]), ["UBS", "JP Morgan"])
        self.assertEqual(list(an.vigentes(t, HOY, desde="2026-07-01")["firma"]), ["JP Morgan"])
        self.assertEqual(len(an.vigentes(t, HOY, desde=pd.NaT)), 2)

    def test_yahoo_escribe_cero_cuando_no_hay_objetivo(self):
        t = pd.DataFrame({"Firm": ["J.P. Morgan"], "ToGrade": ["Neutral"], "FromGrade": [""], "Action": ["init"],
                          "currentPriceTarget": [100.0], "priorPriceTarget": [0.0]},
                         index=pd.DatetimeIndex(["2026-12-07 14:00"], name="GradeDate"))
        with patch.object(an.yf, "Ticker") as ticker:
            ticker.return_value.upgrades_downgrades = t
            x = an.notas_yahoo("AAA").iloc[0]
        self.assertEqual((x.firma, x.accion, x.objetivo, x.fecha),
                         ("JP Morgan", "Inicia cobertura", 100, HOY - pd.Timedelta(days=8)))
        self.assertTrue(pd.isna(x.objetivo_previo))

    def test_grafico_con_nota_sin_calificacion(self):
        t = an.vigentes(notas(nota("2026-12-07", "JP Morgan", 35, equivale=None), nota("2026-12-01", "UBS", 33)), HOY)
        for equivale in (None, float("nan")):
            t.loc[t["firma"] == "JP Morgan", "equivale"] = equivale
            opcion, alt = gi.empresa_objetivos(t, 34.5, 46.0, "light")
            self.assertEqual([s["name"] for s in opcion["series"]], ["Mantener", "Sin calificación"])
            self.assertIn("JP Morgan $35 (sin calificación)", alt)
            self.assertLess(opcion["xAxis"]["min"], 33)
            self.assertGreater(opcion["xAxis"]["max"], 46)
        gi.empresa_objetivos(t, None, None, "dark")


class FuentesTest(unittest.TestCase):
    def test_hechos_relevantes(self):
        hoy = pd.Timestamp.today().normalize()
        recientes = {"form": ["8-K", "10-Q", "8-K", "8-K"], "items": ["5.02,9.01", "", "2.02,9.01", "2.02"],
                     "filingDate": [f"{hoy - pd.Timedelta(days=d):%Y-%m-%d}" for d in (11, 20, 49, 500)],
                     "accessionNumber": ["0000048898-26-000100", "b", "c-1", "d"],
                     "primaryDocument": ["hubb.htm", "b.htm", "c.htm", "d.htm"]}
        with patch.object(an.op, "_bajar", return_value=json.dumps({"filings": {"recent": recientes}}).encode()):
            t = an.eventos(48898)
        self.assertEqual(list(t["evento"]), ["Cambio de directivos o consejeros", "Publica resultados"])
        self.assertEqual(t["enlace"][0], "https://www.sec.gov/Archives/edgar/data/48898/000004889826000100/hubb.htm")

    def test_consenso_con_datos_que_faltan(self):
        with patch.object(an.yf, "Ticker") as ticker:
            y = ticker.return_value
            y.analyst_price_targets, y.recommendations, y.calendar = {}, None, {"Earnings Date": [dt.date(2020, 1, 1)]}
            c = an.consenso("AAA")
        self.assertTrue(all(v is None for v in c.values()), c)

    def test_el_bloque_sigue_si_falla_una_fuente(self):
        st.cache_data.clear()

        def guion():
            import panel_analistas as pa
            pa.mostrar("HUBB", "Hubbell Incorporated", 48898, "light", 423.76, 382.52)

        consenso = {"precio": 420.0, "medio": 532.15, "bajo": 488.0, "alto": 600.0, "comprar": 9, "mantener": 6, "vender": 0,
                    "resultados": dt.date(2027, 2, 2), "upa_esperada": 5.22, "ex_dividendo": None}
        hoy = pd.Timestamp.today().normalize()
        with patch.multiple(pa.an, notas_yahoo=lambda t: notas(nota(hoy, "JP Morgan", 542, 470, "Comprar")),
                            consenso=lambda t: consenso, eventos=lambda c: pd.DataFrame(columns=an.COLUMNAS_EVENTOS),
                            resultados=lambda t: pd.DataFrame(), titulares_yahoo=lambda t: pd.DataFrame(),
                            titulares_google=lambda t, e: (_ for _ in ()).throw(OSError("429"))):
            app = AppTest.from_function(guion).run(timeout=60)
            self.assertFalse(app.exception)
            self.assertTrue(any("Google News" in c.value for c in app.caption))
            self.assertEqual([m.value for m in app.metric],
                             ["US$532.15", "US$488 – 600", "9 de 15", "02-02-2027"])
        with patch.multiple(pa.an, **{f: (lambda *a: (_ for _ in ()).throw(OSError("sin red"))) for f in (
                "notas_yahoo", "consenso", "eventos", "resultados", "titulares_yahoo", "titulares_google")}):
            st.cache_data.clear()
            app = AppTest.from_function(guion).run(timeout=60)
            self.assertFalse(app.exception)
            self.assertEqual({m.value for m in app.metric}, {"—"})
            self.assertTrue(any("JP Morgan" in c.value and "542.00" in c.value for c in app.caption))
            app.selectbox(key="an_banco_HUBB").select("JP Morgan").run(timeout=60)
            self.assertFalse(app.exception)


if __name__ == "__main__":
    unittest.main()
