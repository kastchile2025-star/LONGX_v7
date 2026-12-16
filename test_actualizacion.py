"""Pruebas de la revisión diaria, las novedades y sus avisos. No usan internet ni los datos guardados."""
import datetime as dt
import tempfile
import unittest
import urllib.error
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

import actualizacion as ac
import graham as gr
import novedades as nv
import oportunidades as op
import panel_novedades as pn
import tarea_windows as tw

INDICE = """Description:           Master Index of EDGAR Dissemination Feed by Form Type
Last Data Received:    December 15, 2026

Form Type   Company Name                                                  CIK         Date Filed  File Name
---------------------------------------------------------------------------------------------------------------
10-Q             ORACLE CORP                                                   1341439     2026-12-15  edgar/data/1341439/0001193125-26-497485.txt
10-Q             ORACLE CORP                                                   1341439     2026-09-11  edgar/data/1341439/0001193125-26-000001.txt
NT 10-K          ORACLE CORP                                                   1341439     2026-12-14  edgar/data/1341439/0001193125-26-000002.txt
4                ORACLE CORP                                                   1341439     2026-12-15  edgar/data/1341439/0001193125-26-000003.txt
8-K              OTHER INC                                                     99          2026-12-15  edgar/data/99/0000000099-26-000004.txt
"""


def cifra(inicio, fin, valor, accn="a", forma="10-Q", filed="2026-11-05"):
    return ({"start": inicio} if inicio else {}) | {"end": fin, "val": valor, "accn": accn, "form": forma, "filed": filed}


def hechos(**conceptos):
    return {"facts": {"us-gaap": {c: {"units": {"USD": v}} for c, v in conceptos.items()}}}


def foto(**cambios):
    f = {"ticker": "AAA", "cik": 1, "empresa": "Empresa A", "precio": 70.0, "financiera": False, "calidad": 6, "medibles": 7,
         **dict.fromkeys(op.CALIDAD, True), "dolar": False, "compra": True, "valor_accion": 100.0, "margen_seguridad": 0.30,
         "deuda_anios": 2.1, "roe_medio": 0.25, "acuerdo": "", "comprada": False, "graham": 5, "graham_medibles": 7,
         "graham_total": 7, **dict.fromkeys(gr.CLAVES, True), "g_per": False, "g_contable": False}
    return ac.fotografiar(pd.DataFrame([f | cambios]))


class ConBase(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.carpeta = Path(carpeta.name)
        for objeto, nombre, valor in ((nv, "CARPETA", self.carpeta), (nv, "ARCHIVO", self.carpeta / "n.sqlite"),
                                      (ac, "CANDADO", self.carpeta / "en_curso")):
            p = patch.object(objeto, nombre, valor)
            p.start()
            self.addCleanup(p.stop)


def novedad(**cambios):
    return {"fecha": f"{dt.date.today()}", "cik": 1, "ticker": "AAA", "empresa": "Empresa A", "tipo": "Informe",
            "importancia": nv.ALTA, "titulo": "Presentó su informe", "clave": "x"} | cambios


class Novedades(ConBase):
    def test_una_novedad_no_se_repite_y_su_texto_se_renueva(self):
        self.assertEqual(nv.agregar([novedad()]), 1)
        self.assertEqual(nv.agregar([novedad(detalle="ya llegaron las cifras")]), 0)
        self.assertEqual(nv.leer(7)["detalle"].tolist(), ["ya llegaron las cifras"])

    def test_solo_se_avisa_una_vez_lo_importante_y_propio(self):
        nv.agregar([novedad(), novedad(clave="y", importancia=nv.MEDIA), novedad(clave="z", ticker="BBB"),
                    novedad(clave="v", fecha=f"{dt.date.today() - dt.timedelta(days=9)}")])
        t = nv.por_avisar({"AAA"})
        self.assertEqual(t["clave"].tolist(), ["x"])
        nv.marcar_avisadas(t["id"])
        self.assertTrue(nv.por_avisar({"AAA"}).empty)

    def test_documentos_pendientes_se_retoman(self):
        d = {"acceso": "1-26-1", "cik": 5, "forma": "10-Q", "fecha": "2026-12-15"}
        nv.guardar_documentos([d], pendiente=True)
        self.assertEqual(nv.documentos("2026-12-01"), (set(), [d]))
        nv.guardar_documentos([d], pendiente=False)
        self.assertEqual(nv.documentos("2026-12-01"), ({("1-26-1", 5)}, []))

    def test_importancia_de_un_8k(self):
        self.assertEqual(nv.hecho("5.07,9.01"), ("Votación de los accionistas", "", nv.BAJA))
        titulo, resto, importancia = nv.hecho("5.07,2.02,4.02,9.01")
        self.assertEqual(resto, "Votación de los accionistas")
        self.assertEqual(importancia, nv.ALTA)
        self.assertTrue(titulo.startswith("Sus estados financieros anteriores"))   # lo más grave va primero

    def test_una_sola_revision_a_la_vez(self):
        self.assertFalse(ac.en_curso())
        with ac.candado() as primera, ac.candado() as segunda:
            self.assertTrue(primera)
            self.assertFalse(segunda)
        self.assertFalse(ac.en_curso())


class Trimestre(unittest.TestCase):
    def test_compara_con_el_mismo_trimestre_del_anio_anterior(self):
        t = op.trimestre(hechos(
            Revenues=[cifra("2025-07-01", "2025-09-30", 100e6), cifra("2026-07-01", "2026-09-30", 80e6),
                      cifra("2026-01-01", "2026-09-30", 300e6)],   # lo acumulado del año no es un trimestre
            NetIncomeLoss=[cifra("2025-07-01", "2025-09-30", 10e6), cifra("2026-07-01", "2026-09-30", -5e6)],
            LongTermDebtNoncurrent=[cifra(None, "2025-09-30", 80e6), cifra(None, "2026-09-30", 120e6)]))
        self.assertEqual((t["cierre"], t["ingresos"], t["ingresos_antes"], t["deuda_antes"]), ("2026-09-30", 80e6, 100e6, 80e6))
        self.assertEqual(nv.alertas(t), ["ventas −20 %", "pasó de ganar a perder", "deuda +50 %"])
        self.assertEqual(nv.alertas(t, financiera=True), ["ventas −20 %", "pasó de ganar a perder"])
        self.assertIn("Trimestre al 30-09-2026: ventas US$80 M (−20 % en un año)", nv.frase_trimestre(t))
        self.assertIn("utilidad neta −US$5 M (un año antes, US$10 M)", nv.frase_trimestre(t))
        self.assertNotIn("deuda +50 %", nv.alertas(t | {"ingresos": 900e6}))   # US$40 M más no pesan ante esas ventas

    def test_ventas_con_etiqueta_abandonada_no_se_mezclan(self):
        t = op.trimestre(hechos(Revenues=[cifra("2019-07-01", "2019-09-30", 100e6)],
                                NetIncomeLoss=[cifra("2026-07-01", "2026-09-30", 5e6)]))
        self.assertEqual((t["cierre"], t["ingresos"], t["utilidad"]), ("2026-09-30", None, 5e6))

    def test_sin_trimestres(self):
        self.assertEqual(op.trimestre({}), {})

    def test_desde_una_perdida_no_hay_porcentaje(self):
        t = dict.fromkeys(nv.CAMPOS_TRIMESTRE) | {"cierre": "2026-09-30", "utilidad": 5e6, "utilidad_antes": -2e6}
        self.assertEqual(nv.alertas(t), [])
        self.assertIn("un año antes, −US$2 M", nv.frase_trimestre(t))


class Sec(unittest.TestCase):
    def setUp(self):
        ac._sec.frenada, ac._sec.ultimo = False, 0.0
        self.addCleanup(setattr, ac._sec, "frenada", False)

    def test_lee_solo_los_documentos_que_interesan(self):
        filas = ac.leer_indice(INDICE, {1341439}, "2026-12-10")
        self.assertEqual([(f["forma"], f["acceso"]) for f in filas],
                         [("10-Q", "0001193125-26-497485"), ("NT 10-K", "0001193125-26-000002")])
        self.assertEqual(ac.ultimo_dia(INDICE), "2026-12-15")

    def test_no_insiste_cuando_la_sec_pide_una_pausa(self):
        llamadas = []

        def falla():
            llamadas.append(1)
            raise urllib.error.HTTPError("https://www.sec.gov", 429, "Too Many Requests", {}, None)

        with patch.object(ac, "RITMO", 0):
            for _ in range(3):
                with self.assertRaises(ac.Frenada):
                    ac._consultar_sec(falla)
        self.assertEqual(len(llamadas), 1)

    def test_novedad_de_cada_documento(self):
        d = {"forma": "8-K", "fecha": "2026-12-15", "cik": 7, "acceso": "1-26-9", "documento": "a.htm"}
        e = {"ticker": "AAA", "empresa": "Empresa A"}
        self.assertEqual(ac.novedad_documento(d, e, True, "2.02")["importancia"], nv.ALTA)
        self.assertEqual(ac.novedad_documento(d, e, False, "2.02")["importancia"], nv.MEDIA)
        self.assertIn("anteriores ya no son confiables", ac.novedad_documento(d, e, False, "4.02")["titulo"])
        n = ac.novedad_documento(d | {"forma": "NT 10-Q"}, e, False)
        self.assertEqual((n["titulo"], n["importancia"]), ("No alcanza a presentar a tiempo su informe trimestral", nv.ALTA))
        self.assertEqual(n["enlace"], "https://www.sec.gov/Archives/edgar/data/7/1269/a.htm")


class Precios(unittest.TestCase):
    def setUp(self):
        self.dias = pd.bdate_range("2026-12-07", periods=8)
        self.viejos = pd.DataFrame({"A": [10.0, 11, 12, 13, 14], "B": [20.0, 21, 22, 23, 24]}, index=self.dias[:5])

    def test_agrega_sesiones_y_reemplaza_la_que_quedo_a_medias(self):
        nuevos = pd.DataFrame({"A": [12.0, 13, 14.5, 15, 16], "B": [22.0, 23, 24, 25, 26]}, index=self.dias[2:7])
        t, distintos = ac.unir_cierres(self.viejos, nuevos)
        self.assertEqual(distintos, [])
        self.assertEqual(t["A"].tolist(), [10, 11, 12, 13, 14.5, 15, 16])

    def test_una_division_obliga_a_bajar_toda_la_historia(self):
        nuevos = pd.DataFrame({"A": [6.0, 6.5, 7, 7.5], "B": [22.0, 23, 24, 25]}, index=self.dias[2:6])
        self.assertEqual(ac.unir_cierres(self.viejos, nuevos)[1], ["A"])

    def test_sin_cotizacion_nueva_queda_la_anterior(self):
        nuevos = pd.DataFrame({"A": [13.0, 14, 15]}, index=self.dias[3:6])   # B dejó de cotizar
        t, distintos = ac.unir_cierres(self.viejos, nuevos)
        self.assertEqual((distintos, t["B"].dropna().iloc[-1], len(t)), ([], 24, 6))

    def test_un_dia_sin_cerrar_no_se_guarda(self):
        def en(hora):
            return ac.ultima_sesion_cerrada(pd.Timestamp(f"2026-12-16 {hora}", tz="America/New_York"))
        self.assertEqual(en("15:00"), pd.Timestamp("2026-12-15"))
        self.assertEqual(en("17:05"), pd.Timestamp("2026-12-16"))

    def test_movimiento_fuerte_y_precio_objetivo(self):
        cierres = pd.DataFrame({"A": [100.0, 91.0], "B": [50.0, 50.5]}, index=self.dias[:2])
        e = {t: {"cik": 1, "ticker": t, "empresa": t} for t in "AB"}
        n = ac.novedades_precio(cierres, e, {"A": "Portafolio", "B": "Mi lista", "FONDO": "Portafolio"},
                                {"A": {"precio_objetivo": 95.0}, "B": {"precio_objetivo": None}})
        self.assertEqual([x["titulo"] for x in n], ["Bajó 9,0 % en un día", "Llegó a tu precio objetivo de US$95.00"])


class Datos(unittest.TestCase):
    def grupo(self):
        empresas = pd.DataFrame({"ticker": ["A", "B"], "empresa": ["a", "b"], "sector": "Industrials", "industria": "x",
                                 "cik": [1, 2], "cap_yahoo": [1e9, 2e9], "cap_precio": [10.0, 20.0], "actualizado": "2026-12-15"})
        anual = pd.DataFrame({"fin": pd.to_datetime(["2024-12-31", "2024-12-31"]), "utilidad": [1.0, 2.0], "cik": [1, 2]})
        cierres = pd.DataFrame({"A": [10.0], "B": [20.0]}, index=pd.to_datetime(["2026-12-15"]))
        splits = pd.DataFrame({"fecha": pd.to_datetime(["2020-01-01"]), "ticker": ["B"], "ratio": [2.0]})
        return SimpleNamespace(nombre="S&P 500", cambio=False, empresas=empresas, anual=anual, cierres=cierres, splits=splits)

    def test_reemplaza_solo_la_empresa_con_informe_nuevo(self):
        g = self.grupo()
        ac.poner_estados(g, 1, pd.DataFrame({"fin": pd.to_datetime(["2024-12-31", "2025-12-31"]), "utilidad": [1.0, 3.0]}),
                         (3.5, dt.date(2026, 9, 30)))
        self.assertEqual(g.anual[g.anual["cik"] == 1]["utilidad"].tolist(), [1, 3])
        self.assertEqual(g.anual[g.anual["cik"] == 2]["utilidad"].tolist(), [2])
        self.assertEqual(g.empresas["utilidad_12m"].tolist()[0], 3.5)

    def test_una_descarga_vacia_no_borra_lo_guardado(self):
        g = self.grupo()
        ac.poner_estados(g, 1, pd.DataFrame(), (None, None))
        self.assertEqual(len(g.anual), 2)

    def test_integrantes_que_entran_y_salen(self):
        g = self.grupo()
        universo = pd.DataFrame({"ticker": ["A", "C"], "empresa": ["a nueva", "c"], "sector": "Industrials", "industria": "x",
                                 "cik": [1, 3]})
        estados = (pd.DataFrame({"fin": pd.to_datetime(["2025-12-31"]), "utilidad": [9.0]}), (None, None))
        with self.assertRaises(ValueError):   # la mitad de la lista de una vez es un error de la fuente
            ac.poner_integrantes(g, universo, lambda e: estados)
        relleno = pd.DataFrame({"ticker": [f"T{i}" for i in range(30)], "empresa": "t", "sector": "x", "industria": "x",
                                "cik": range(100, 130)})
        g.empresas = pd.concat([g.empresas, relleno], ignore_index=True)
        entran, salen = ac.poner_integrantes(g, pd.concat([universo, relleno]), lambda e: estados)
        self.assertEqual((entran, salen[0]["ticker"].tolist(), salen[3]["ratio"].tolist()), ({3}, ["B"], [2.0]))
        self.assertEqual(g.empresas.set_index("cik").loc[1, ["empresa", "cap_yahoo"]].tolist(), ["a nueva", 1e9])
        self.assertEqual((g.anual["cik"].tolist(), list(g.cierres)), ([1, 3], ["A"]))

    def test_balance_nuevo_para_graham(self):
        fin = f"{dt.date.today() - dt.timedelta(days=60)}"
        viejos = pd.DataFrame({"cik": [1, 2], "end": pd.to_datetime([fin, fin]), "activo_corriente": [1.0, 2.0],
                               "pasivo_corriente": [1.0, 2.0], "activos": [1.0, 2.0]})
        t = ac.poner_balance(1, hechos(AssetsCurrent=[cifra(None, fin, 50)], Assets=[cifra(None, fin, 90)]), viejos).set_index("cik")
        self.assertEqual((t.loc[1, "activo_corriente"], t.loc[1, "activos"], t.loc[2, "activos"]), (50, 90, 2))


class Cambios(unittest.TestCase):
    INFORME = {1: "su informe anual (10-K) del 15-12-2026"}

    def comparar(self, ahora, informes=None, propias=(), antes=None):
        return ac.comparar(foto() if antes is None else antes, ahora, informes or {}, set(propias), "2026-12-16")

    def test_sin_cambios_no_hay_novedades(self):
        self.assertEqual(self.comparar(foto(), self.INFORME, ["AAA"]), [])

    def test_informe_que_empeora_una_prueba(self):
        n = {x["tipo"]: x for x in self.comparar(foto(deuda=False, deuda_anios=3.4, calidad=5), self.INFORME, ["AAA"])}
        self.assertEqual(n["Oportunidades"]["titulo"], "Sale de Oportunidades")
        b = n["Buffett y Graham"]
        self.assertEqual((b["titulo"], b["importancia"]), ("Buffett: de 6 a 5 pruebas", nv.ALTA))
        self.assertIn("Deja de cumplir: Poca deuda (2,1 → 3,4 años de utilidad).", b["detalle"])
        self.assertIn("10-K", b["detalle"])

    def test_el_vaiven_del_precio_solo_interesa_en_las_propias(self):
        ahora = foto(g_per=True, graham=6)
        self.assertEqual(self.comparar(ahora), [])
        n = self.comparar(ahora, propias=["AAA"])
        self.assertEqual([x["titulo"] for x in n], ["Graham: de 5 a 6 criterios"])
        self.assertIn("cambió el precio", n[0]["detalle"])

    def test_entra_por_precio_aunque_no_sea_propia(self):
        n = self.comparar(foto(), antes=foto(compra=False, margen_seguridad=0.2))
        self.assertEqual([(x["titulo"], x["importancia"]) for x in n], [("Entra a Oportunidades", nv.MEDIA)])
        self.assertIn("margen de seguridad de 30 %", n[0]["detalle"])

    def test_compra_por_otra_empresa(self):
        n = self.comparar(foto(comprada=True, acuerdo="US$90.00 en efectivo"))
        self.assertEqual([x["titulo"] for x in n], ["Otra empresa la está comprando"])

    def test_un_dato_que_falta_no_cuenta_como_prueba_perdida(self):
        self.assertEqual(self.comparar(foto(dueno=None), self.INFORME, ["AAA"]), [])

    def test_resumen_antes_y_despues(self):
        f, g = foto().to_dict("records")[0], foto(calidad=7, valor_accion=112.0).to_dict("records")[0]
        self.assertEqual(ac.antes_y_despues(f, g), "Buffett: 6 → 7; Graham: sigue en 5; valor calculado: US$100.00 → US$112.00.")


class Windows(unittest.TestCase):
    def test_el_aviso_escapa_los_textos(self):
        x = ET.fromstring(tw.xml_aviso("LongX: 1 <novedad>", ["AT&T: \"algo\""], "http://localhost:8501/inversion?seccion=a&b=c"))
        self.assertEqual([t.text for t in x.iter("text")], ["LongX: 1 <novedad>", "AT&T: \"algo\""])
        self.assertEqual(x.get("launch"), "http://localhost:8501/inversion?seccion=a&b=c")

    def test_hora_invalida(self):
        with patch.object(tw, "_powershell") as ps:
            for hora in ("25:00", "8", "08:00; calc", None):
                with self.assertRaises(ValueError):
                    tw.programar(hora)
            ps.assert_not_called()
            tw.programar("08:00")
            self.assertEqual(ps.call_args.kwargs["LONGX_HORA"], "08:00")


class Panel(unittest.TestCase):
    def test_tabla_de_trimestres_pone_primero_las_alertas(self):
        fotos = pd.concat([foto(), foto(ticker="BBB", cik=2, empresa="Empresa B"), foto(ticker="CCC", cik=3)])
        base = dict.fromkeys(nv.CAMPOS_TRIMESTRE) | {"cierre": "2026-09-30", "ingresos": 100e6, "ingresos_antes": 100e6}
        t = pn.tabla_trimestres(fotos, pd.DataFrame([base, base | {"ingresos": 50e6}], index=[1, 2]))
        self.assertEqual(t["ticker"].tolist(), ["BBB", "AAA"])
        self.assertEqual(t["alerta"].tolist(), ["ventas −50 %", "Sin alertas"])

    def test_el_texto_ajeno_no_cambia_el_formato(self):
        self.assertEqual(pn._md("[x](y) $5 *a* :red[z]"), r"\[x\](y) \$5 \*a\* \:red\[z\]")


if __name__ == "__main__":
    unittest.main()
