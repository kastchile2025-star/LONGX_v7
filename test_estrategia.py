import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pandas as pd

import estrategia as es


class EstrategiaTest(unittest.TestCase):
    def setUp(self):
        self.cortes = es.leer_cortes(io.StringIO(
            "fecha,cierre_datos,ticker,sector,calidad,medibles,margen_seguridad,apta\n"
            "2024-01-31,2024-01-31,A,Tecnología,7,7,0.50,1\n"
            "2024-01-31,2024-01-31,B,Energía,6,6,0.50,1\n"
            "2024-02-29,2024-02-29,B,Energía,7,7,0.30,1\n"))
        self.precios = es.leer_precios(io.StringIO(
            "fecha,ticker,ajustado,baja\n"
            "2024-01-31,^SP500TR,50,0\n2024-01-31,A,50,0\n"
            "2024-02-01,^SP500TR,100,0\n2024-02-01,A,100,0\n"
            "2024-02-02,^SP500TR,105,0\n2024-02-02,A,110,0\n"
            "2024-03-01,^SP500TR,110,0\n2024-03-01,A,0,1\n2024-03-01,B,20,0\n"
            "2024-03-04,^SP500TR,112,0\n2024-03-04,B,21,0\n"))

    def test_ejecucion_posterior_al_corte_con_costos_y_baja(self):
        diario, operaciones, metadata, archivo = es.informe(self.cortes, self.precios, "prueba")
        self.assertEqual(diario.index[0], pd.Timestamp("2024-02-01"))
        self.assertAlmostEqual(diario["estrategia"].iloc[0], 1 / 1.0001)
        self.assertAlmostEqual(diario["estrategia"].iloc[1], 1.01 / 1.0001)
        self.assertAlmostEqual(diario["referencia"].iloc[-1], 1.12)
        self.assertEqual(operaciones["tipo"].tolist(), ["Compra", "Baja", "Compra"])
        self.assertEqual(operaciones["ticker"].tolist(), ["A", "A", "B"])
        self.assertEqual(metadata["sesiones_evaluadas"], 4)
        self.assertTrue(archivo.startswith(b"PK"))
        self.assertTrue(es.metricas(diario).loc["Retorno anualizado"].isna().all())

    def test_rechaza_cierre_faltante_de_una_posicion(self):
        omitir = self.precios["ticker"].eq("A") & self.precios["fecha"].eq(pd.Timestamp("2024-02-02"))
        with self.assertRaisesRegex(ValueError, "02-02-2024 para A"):
            es.simular(self.cortes, self.precios.loc[~omitir])

    def test_corte_sin_sesion_posterior_queda_pendiente(self):
        precios = self.precios[self.precios["fecha"].eq(pd.Timestamp("2024-01-31"))]
        diario, _, metadata, _ = es.informe(self.cortes, precios, "prueba")
        self.assertTrue(diario.empty)
        self.assertEqual(metadata["estado"], "sin ejecución")


class BajasTest(unittest.TestCase):
    """Una elegida que deja de cotizar no debe detener el seguimiento de las demás."""
    def setUp(self):
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        carpeta = Path(temporal.name)
        self.enterContext(patch.multiple(es, CARPETA=carpeta, PRECIOS=carpeta / "precios.csv", BAJAS=carpeta / "bajas.csv"))
        self.enterContext(patch.object(es.op, "CARPETA", carpeta))
        self.cortes = es.leer_cortes(io.StringIO(
            "fecha,cierre_datos,ticker,sector,calidad,medibles,margen_seguridad,apta\n"
            "2024-01-31,2024-01-31,A,Tecnología,7,7,0.50,1\n"
            "2024-01-31,2024-01-31,B,Energía,7,7,0.40,1\n"))
        self.sesiones = pd.bdate_range("2024-01-29", "2024-02-16")

    def descargar(self, hasta=None, **cierres):
        """Actualiza con una respuesta de Yahoo simulada: {ticker: cierres} sobre las primeras sesiones."""
        tabla = pd.DataFrame({t: pd.Series(v, index=self.sesiones[:len(v)]) for t, v in cierres.items()})
        tabla[es.REFERENCIA] = pd.Series(100.0, index=self.sesiones)
        tabla = tabla.iloc[:hasta]
        with patch("datos_yahoo.yf.download", return_value=pd.concat({"Close": tabla, "Adj Close": tabla}, axis=1)):
            return es.actualizar_precios(self.cortes)

    def test_baja_registrada_pasa_a_efectivo_y_el_seguimiento_continua(self):
        todas = len(self.sesiones)
        self.descargar(hasta=8, A=[50.0] * todas, B=[20.0] * todas)
        previo = es.PRECIOS.read_bytes()
        with self.assertRaisesRegex(ValueError, "recientes de A"):
            self.descargar(B=[20.0] * todas)
        self.assertEqual(es.PRECIOS.read_bytes(), previo)
        es.registrar_baja("A", "2024-02-12", 60.0)
        for _ in range(2):   # se puede volver a actualizar después de la baja
            precios = self.descargar(B=[20.0] * todas)
        diario, operaciones, _, _ = es.informe(self.cortes, precios, "prueba")
        self.assertEqual(diario.index[-1], self.sesiones[-1])
        self.assertEqual(operaciones["tipo"].tolist(), ["Compra", "Compra", "Baja"])
        self.assertAlmostEqual(diario["estrategia"].iloc[-1] / diario["estrategia"].iloc[0], 1.02)
        self.assertEqual(diario["posiciones"].iloc[-1], 1)
        es.quitar_baja("A")
        self.assertTrue(es.leer_bajas().empty)

    def test_baja_entre_el_corte_y_la_ejecucion(self):
        es.registrar_baja("A", "2024-01-31", 60.0)
        precios = self.descargar(A=[50.0] * 3, B=[20.0] * len(self.sesiones))
        _, operaciones, _, _ = es.informe(self.cortes, precios, "prueba")
        self.assertEqual(operaciones["ticker"].tolist(), ["B"])

    def test_un_cierre_atrasado_no_detiene_la_actualizacion(self):
        todas = len(self.sesiones)
        precios = self.descargar(A=[50.0] * (todas - 1), B=[20.0] * todas)
        self.assertEqual(precios["fecha"].max(), self.sesiones[-2])
        self.assertFalse(precios["baja"].any())


class ResistenciaTest(unittest.TestCase):
    def test_una_ganancia_que_no_se_repite_baja_el_margen(self):
        n = 10
        hoy = pd.Timestamp.today().normalize()   # evaluar() descarta las empresas con informes antiguos
        fines = pd.DatetimeIndex([hoy - pd.DateOffset(years=i, months=6) for i in range(n)][::-1])
        anual = pd.DataFrame({"fin": fines, "ingresos": 1000.0, "utilidad": [100.0] * (n - 2) + [700.0, 100.0], "dya": 10.0,
                              "capex": 10.0, "dividendos": 0.0, "patrimonio": 400.0, "deuda": 0.0, "acciones": 10e6,
                              "acciones_presentadas": [f"{f:%Y-%m-%d}" for f in fines]})
        for c in ("ingresos", "utilidad", "dya", "capex", "patrimonio"):
            anual[c] *= 1e6
        datos = (pd.DataFrame({"ticker": ["A", "B"], "empresa": ["A", "B"], "sector": "Industrials", "industria": "X",
                               "cik": [1, 2], "utilidad_12m": [50e6, float("nan")],
                               "fin_12m": [hoy, pd.NaT]}),
                 pd.concat([anual.assign(cik=1), anual.assign(cik=2, utilidad=100e6)], ignore_index=True),
                 pd.DataFrame(100.0, index=pd.bdate_range(end=hoy, periods=3200), columns=["A", "B"]),
                 pd.DataFrame({"fecha": pd.to_datetime([]), "ticker": [], "ratio": []}))
        elegidas = pd.DataFrame({"ticker": ["A", "B"], "cierre_datos": hoy})
        r = es.resistencia(datos, elegidas).set_index("ticker")
        self.assertLess(r.sin_atipicas["A"], r.prudente["A"])
        self.assertAlmostEqual(r.sin_atipicas["B"], r.prudente["B"])   # sin crecimiento ni atípicas, da lo mismo
        self.assertAlmostEqual(r.cambio_12m["A"], -0.5)
        self.assertTrue(pd.isna(r.cambio_12m["B"]))


if __name__ == "__main__":
    unittest.main()
