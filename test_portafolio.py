"""Regresión de importación, conciliación de flujos, respaldo y cotizaciones."""

from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from panel_portafolio import _precio_mas_reciente
import portafolio as pf
import portafolio_csv as pc


class RegistroTest(unittest.TestCase):
    def setUp(self):
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        carpeta = Path(temporal.name)
        self.enterContext(patch.multiple(pf, ARCHIVO=carpeta / "original.sqlite",
                                         ARCHIVO_CARTERA=carpeta / "informada.sqlite"))

    def test_migra_operaciones_anteriores(self):
        with closing(sqlite3.connect(pf.ARCHIVO)) as db, db:
            db.execute("CREATE TABLE movimientos (id INTEGER PRIMARY KEY, fecha TEXT, operacion TEXT, ticker TEXT, "
                       "acciones REAL, precio REAL, comision REAL)")
            db.execute("INSERT INTO movimientos VALUES (1, '2025-09-12T16:06:00+00:00', 'Compra', 'AAA', 2, 100, 1)")
        inicial, movimientos = pf.leer()
        self.assertEqual(pf.calcular(inicial, movimientos)[1]["AAA"]["costo"], 201)
        self.assertEqual(movimientos[0]["moneda"], "USD")

    def test_importacion_atomica_y_repetible_con_aporte_en_pesos(self):
        pf.guardar_saldo(0.0)
        lote = pc.cargar(
            b"fecha;operacion;ticker;acciones;precio_usd;importe;moneda;tipo_cambio;referencia\n"
            b"2025-09-12T09:00;Aporte;;;;100000;CLP;1000;deposito-1\n"
            b"2025-09-12T10:30;Compra;AAA;2;30,5;61;USD;;orden-1\n"
            b"2025-09-12T14:00;Retiro;;;;10;USD;;retiro-1\n"
        )
        estados = pf.importar_operaciones("original", lote)
        self.assertEqual(estados, ["Nuevo"] * 3)
        self.assertEqual(pf.leer()[1], [])
        pf.importar_operaciones("original", lote, estados)
        inicial, movimientos = pf.leer()
        self.assertEqual(pf.calcular(inicial, movimientos)[0], 29)
        self.assertEqual(pf.aportes_netos(movimientos), 90)
        self.assertEqual(movimientos[0]["importe_origen"], 100000)
        self.assertEqual(pf.importar_operaciones("original", pc.cargar(pc.exportar(movimientos))), ["Repetido"] * 3)
        with self.assertRaises(ValueError):
            pf.importar_operaciones("original", lote, estados)
        venta = pf.preparar_movimiento("Venta", "AAA", 3, 50, 0, fecha="2025-10-01")
        dividendo = pf.preparar_movimiento("Dividendo", "AAA", 0, 0, 0, fecha="2025-09-14", importe=2)
        with self.assertRaisesRegex(ValueError, "supera las acciones"):
            pf.importar_operaciones("original", [dividendo, venta], ["Nuevo", "Nuevo"])
        self.assertEqual(pf.leer()[1], movimientos)

    def test_advierte_coincidencias_del_mismo_dia(self):
        pf.registrar("Compra", "AAA", 1, 45, 0, fecha="2025-09-12T10:30")
        sin_hora = pf.preparar_movimiento("Compra", "AAA", 1, 45, 0, fecha="2025-09-12", importe=45)
        self.assertEqual(pf.importar_operaciones("original", [sin_hora]), ["Posible duplicado"])

    def test_deshace_y_restaura_respaldo_por_cartera(self):
        pf.guardar_saldo(100)
        pf.registrar("Compra", "AAA", 1, 45, 0, fecha="2025-09-12", referencia="orden-1")
        pf.guardar_ajustes("original", {"fx": 1000, "posicion:AAA": {"color": "#123456"}})
        pf.guardar_saldo(200, "informada")
        compra = pf.leer()[1]
        pf.eliminar_movimientos("original", compra, ticker="AAA")
        eliminado = pf.respaldo("original")
        previa = pf.ajustes("original")["ultima_eliminacion"]
        pf.deshacer_eliminacion("original", previa)
        self.assertEqual(pf.leer()[1], compra)
        self.assertEqual(pf.ajustes("original")["posicion:AAA"]["color"], "#123456")
        actual = pf.respaldo("original")
        with self.assertRaisesRegex(ValueError, "corresponde"):
            pf.restaurar_respaldo("informada", eliminado, pf.respaldo("informada"))
        with self.assertRaisesRegex(ValueError, "cambió"):
            pf.restaurar_respaldo("original", eliminado, eliminado)
        pf.restaurar_respaldo("original", eliminado, actual)
        self.assertEqual(pf.respaldo("original"), eliminado)
        self.assertEqual(pf.leer("informada"), (200, []))


    def test_el_efectivo_informado_se_mueve_con_las_operaciones_posteriores(self):
        momento = datetime.now(pf.LOCAL) - timedelta(days=2)
        pf.guardar_configuracion("original", 1000.0, {"efectivo": 1000.0, "efectivo_al": momento.isoformat()})
        pf.registrar("Aporte", "", 0, 0, 0, importe=50, fecha=(momento - timedelta(days=1)).isoformat())
        self.assertEqual(pf.efectivo_actual(*pf.leer(), pf.ajustes("original"))[0], 1000)
        pf.registrar("Compra", "AAA", 5, 100, 0, fecha=(momento + timedelta(hours=1)).isoformat())
        efectivo, al = pf.efectivo_actual(*pf.leer(), pf.ajustes("original"))
        self.assertEqual((efectivo, al), (500, momento))
        # Sin saldo informado sale del registro, y sin fecha no se puede ajustar
        self.assertEqual(pf.efectivo_actual(*pf.leer(), {}), (550, None))
        self.assertEqual(pf.efectivo_actual(*pf.leer(), {"efectivo": 1000.0}), (1000, None))

    def test_el_momento_del_efectivo_cambia_solo_con_un_saldo_nuevo(self):
        ayer = datetime.now(pf.LOCAL).date() - timedelta(days=1)
        al = pf.momento_del_efectivo(100.0, ayer.isoformat(), {})
        self.assertEqual(datetime.fromisoformat(al).date(), ayer)
        cfg = {"efectivo": 100.0, "fecha": ayer.isoformat(), "efectivo_al": al}
        self.assertEqual(pf.momento_del_efectivo(100.0, ayer.isoformat(), cfg), al)
        self.assertNotEqual(pf.momento_del_efectivo(100.0, None, cfg), al)
        self.assertIsNone(pf.momento_del_efectivo(None, None, cfg))

    def test_division_conserva_el_costo_y_viaja_en_csv_y_respaldo(self):
        pf.guardar_saldo(2000)
        # La compra del mismo día ya es con las acciones nuevas, aunque se haya anotado antes que la división
        pf.registrar("Compra", "AAA", 10, 100, 0, fecha="2025-09-10")
        pf.registrar("Compra", "AAA", 2, 50, 0, fecha="2025-09-12")
        splits = {"AAA": [(date(2025, 9, 12), 2.0)], "BBB": [(date(2025, 9, 12), 2.0)]}
        falta = pf.divisiones_sin_registrar(pf.leer()[1], splits)
        self.assertEqual([(d["ticker"], d["acciones"]) for d in falta], [("AAA", 10)])
        self.assertEqual(pf.divisiones_sin_registrar(pf.leer()[1], splits, ["AAA:2025-09-12"]), [])
        pf.registrar(pf.DIVISION, "AAA", 2, 0, 0, fecha="2025-09-12")
        inicial, movimientos = pf.leer()
        efectivo, posiciones = pf.calcular(inicial, movimientos)
        self.assertEqual((efectivo, posiciones["AAA"]["acciones"], posiciones["AAA"]["costo"]), (900, 22, 1100))
        self.assertEqual(pf.divisiones_sin_registrar(movimientos, splits), [])
        lote = pc.cargar(pc.exportar(movimientos))
        self.assertEqual(pf.importar_operaciones("original", lote), ["Repetido"] * 3)
        estado = pf.respaldo("original")
        pf.restaurar_respaldo("original", estado, estado)
        self.assertEqual(pf.leer()[1], movimientos)
        self.assertEqual(pf.descripcion({"operacion": pf.DIVISION, "acciones": 0.1}), "División 1 por 10")
        with self.assertRaisesRegex(ValueError, "división"):
            pf.registrar(pf.DIVISION, "AAA", 2, 10, 0, fecha="2025-09-13")


class CotizacionesTest(unittest.TestCase):
    def test_conserva_el_precio_con_la_fecha_mas_reciente(self):
        hora = datetime(2026, 12, 16, 11, 30, tzinfo=pf.LOCAL)
        reciente = (20.0, hora, "USD")
        atrasada = (19.0, hora - timedelta(minutes=2), "USD")
        cierre = (21.0, hora.date(), "USD")
        manana = (22.0, date(2026, 12, 17), "USD")
        self.assertEqual(_precio_mas_reciente(reciente, atrasada), reciente)
        self.assertEqual(_precio_mas_reciente(reciente, None), reciente)
        self.assertEqual(_precio_mas_reciente(reciente, cierre), reciente)
        self.assertEqual(_precio_mas_reciente(reciente, manana), manana)


if __name__ == "__main__":
    unittest.main()
