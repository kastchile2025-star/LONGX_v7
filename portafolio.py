"""Registro local de un portafolio en USD con costo promedio por posición."""

from contextlib import closing, contextmanager
from datetime import date, datetime, time, timezone
from math import isclose, isfinite
import json
from pathlib import Path
import re
import sqlite3
from zoneinfo import ZoneInfo

ARCHIVO = Path(__file__).resolve().parent / "datos" / "portafolio" / "portafolio.sqlite"
ARCHIVO_CARTERA = ARCHIVO.with_name("cartera_informada.sqlite")
EPS = 1e-8
LOCAL = ZoneInfo("America/Santiago")
CAMPOS_ANTERIORES = ("fecha", "operacion", "ticker", "acciones", "precio", "comision", "importe", "pendiente")
CAMPOS = (*CAMPOS_ANTERIORES, "moneda", "importe_origen", "tipo_cambio", "referencia")
DIVISION = "División"   # split: `acciones` guarda cuántas acciones quedan por cada una que había (2 en un 2 por 1)
OPERACIONES = ("Compra", "Venta", "Dividendo", "Aporte", "Retiro", DIVISION)
FLUJOS = {"Aporte": 1, "Retiro": -1}
SIN_ACCIONES = {"Dividendo", *FLUJOS}
_CAMPOS_SQL = ", ".join(CAMPOS)


def _orden(m):
    """Orden del historial. Una división rige desde la apertura: va antes que las demás operaciones de su mismo instante."""
    return m["fecha"], m["operacion"] != DIVISION, m["id"]


@contextmanager
def _base(cuenta="original"):
    archivo = ARCHIVO_CARTERA if cuenta == "informada" else ARCHIVO
    archivo.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(archivo, timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS saldo (id INTEGER PRIMARY KEY CHECK(id = 1), inicial REAL NOT NULL)")
        db.execute("""CREATE TABLE IF NOT EXISTS movimientos (
                    id INTEGER PRIMARY KEY, fecha TEXT NOT NULL, operacion TEXT NOT NULL, ticker TEXT NOT NULL,
                    acciones REAL NOT NULL, precio REAL NOT NULL, comision REAL NOT NULL)""")
        columnas = {r[1] for r in db.execute("PRAGMA table_info(movimientos)")}
        nuevos = {"importe": "REAL", "pendiente": "INTEGER NOT NULL DEFAULT 0",
                  "moneda": "TEXT NOT NULL DEFAULT 'USD'", "importe_origen": "REAL", "tipo_cambio": "REAL",
                  "referencia": "TEXT", "eliminado": "INTEGER NOT NULL DEFAULT 0"}
        for columna, tipo in nuevos.items():
            if columna not in columnas:
                db.execute(f"ALTER TABLE movimientos ADD COLUMN {columna} {tipo}")
        db.execute("CREATE TABLE IF NOT EXISTS ajustes (clave TEXT PRIMARY KEY, valor TEXT NOT NULL)")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS referencia_activa ON movimientos(referencia) "
                   "WHERE eliminado = 0 AND referencia IS NOT NULL")
        yield db


def _leer(db, *, todo=False):
    fila = db.execute("SELECT inicial FROM saldo WHERE id = 1").fetchone()
    campos = ("id", *CAMPOS, "eliminado") if todo else ("id", *CAMPOS)
    activos = "" if todo else "WHERE eliminado = 0"
    movimientos = db.execute(f"SELECT {', '.join(campos)} FROM movimientos {activos}")
    return fila[0] if fila else None, sorted((dict(zip(campos, m)) for m in movimientos), key=_orden)


def leer(cuenta="original"):
    with _base(cuenta) as db:
        return _leer(db)


def calcular(inicial, movimientos, *, validar=False):
    """Efectivo y posición por símbolo, incluyendo el resultado de ventas cerradas."""
    efectivo, posiciones = inicial or 0.0, {}
    for m in movimientos:
        if m.get("pendiente"):
            continue
        operacion = m["operacion"]
        importe = m.get("importe")
        if operacion in FLUJOS:
            efectivo += FLUJOS[operacion] * importe
        elif operacion == DIVISION:
            if m["ticker"] in posiciones:   # cambia la cantidad de acciones; el costo total y el efectivo siguen igual
                posiciones[m["ticker"]]["acciones"] *= m["acciones"]
        else:
            cantidad = m["acciones"]
            p = posiciones.setdefault(m["ticker"], {"acciones": 0.0, "costo": 0.0, "realizado": 0.0, "dividendos": 0.0})
            if operacion == "Compra":
                total = importe_neto(m)
                p["acciones"] += cantidad
                p["costo"] += total
                efectivo -= total
            elif operacion == "Dividendo":
                p["dividendos"] += importe
                efectivo += importe
            else:
                if not p["acciones"] or cantidad > p["acciones"] + EPS:
                    raise ValueError(f"La venta de {m['ticker']} del {m['fecha'][:10]} supera las acciones disponibles en esa fecha.")
                cantidad = min(cantidad, p["acciones"])
                costo_vendido = p["costo"] * cantidad / p["acciones"]
                total = importe if importe is not None else cantidad * m["precio"] - m["comision"]
                p["realizado"] += total - costo_vendido
                p["costo"] -= costo_vendido
                p["acciones"] -= cantidad
                efectivo += total
                if p["acciones"] <= EPS:
                    p["acciones"] = p["costo"] = 0.0
        if validar and inicial is not None and efectivo < -EPS:
            raise ValueError(f"El efectivo quedaría negativo el {m['fecha'][:10]}. Revisa el saldo inicial y los aportes.")
    return efectivo, posiciones


def descripcion(m):
    """Nombre de la operación para las tablas; en una división, con su proporción (2 por 1, 1 por 10)."""
    if m["operacion"] != DIVISION or not m["acciones"]:
        return m["operacion"]
    razon = m["acciones"]
    return f"{DIVISION} {razon:g} por 1" if razon >= 1 else f"{DIVISION} 1 por {1 / razon:g}"


def importe_neto(m):
    if m["operacion"] == DIVISION:
        return 0.0
    if m["importe"] is not None:
        return m["importe"]
    comision = -m["comision"] if m["operacion"] == "Venta" else m["comision"]
    return m["acciones"] * m["precio"] + comision


def aportes_netos(movimientos):
    return sum(FLUJOS[m["operacion"]] * m["importe"] for m in movimientos
               if m["operacion"] in FLUJOS and not m["pendiente"])


def efectivo_actual(inicial, movimientos, cfg):
    """(efectivo de hoy, momento al que corresponde el efectivo informado o None si sale solo del registro).

    El efectivo informado es una foto de un momento: las operaciones ejecutadas después lo mueven."""
    informado = cfg.get("efectivo")
    if informado is None:
        completo = inicial is not None and not any(m["pendiente"] for m in movimientos)
        return (calcular(inicial, movimientos)[0] if completo else None), None
    if cfg.get("efectivo_al"):
        momento = datetime.fromisoformat(cfg["efectivo_al"])
    elif cfg.get("fecha"):
        momento = datetime.combine(date.fromisoformat(cfg["fecha"]), time.max, LOCAL)
    else:
        return informado, None   # sin fecha no se sabe qué operaciones ya incluye
    antes = [m for m in movimientos if datetime.fromisoformat(m["fecha"]) <= momento]
    return informado + calcular(0.0, movimientos)[0] - calcular(0.0, antes)[0], momento


def momento_del_efectivo(efectivo, fecha, cfg):
    """Momento que se guarda junto al efectivo informado: ahora, o el final del día del balance si es anterior. Si no
    cambiaron el efectivo ni la fecha, se conserva el que había."""
    if efectivo is None:
        return None
    if cfg.get("efectivo_al") and efectivo == cfg.get("efectivo") and (fecha or None) == (cfg.get("fecha") or None):
        return cfg["efectivo_al"]
    ahora = datetime.now(LOCAL)
    if fecha and date.fromisoformat(fecha) < ahora.date():
        ahora = datetime.combine(date.fromisoformat(fecha), time.max, LOCAL)
    return ahora.isoformat(timespec="seconds")


def divisiones_sin_registrar(movimientos, splits, omitidas=()):
    """Divisiones de `splits` ({ticker: [(día, razón)]}) que afectan a acciones que ya tenías y que no están en el
    historial. Cada una: ticker, día, razón y acciones que había."""
    faltan = []
    for ticker, eventos in splits.items():
        propios = [m for m in movimientos if m["ticker"] == ticker and not m["pendiente"]]
        registradas = [dia_operacion(m) for m in propios if m["operacion"] == DIVISION]
        for dia, razon in eventos:
            if any(abs((dia - r).days) <= 5 for r in registradas) or f"{ticker}:{dia}" in omitidas:
                continue
            previas = calcular(None, [m for m in propios if dia_operacion(m) < dia])[1]
            acciones = previas.get(ticker, {}).get("acciones", 0.0)
            if acciones > EPS:
                faltan.append({"ticker": ticker, "dia": dia, "razon": razon, "acciones": acciones})
    return faltan


def guardar_saldo(inicial, cuenta="original"):
    guardar_configuracion(cuenta, inicial, {})


def guardar_configuracion(cuenta, inicial, valores):
    if inicial is not None and (not isfinite(inicial) or inicial < 0):
        raise ValueError("Ingresa un saldo inicial válido.")
    with _base(cuenta) as db:
        anterior, movimientos = _leer(db)
        calcular(inicial, movimientos, validar=True)
        if inicial is None:
            db.execute("DELETE FROM saldo WHERE id = 1")
        else:
            db.execute("INSERT INTO saldo (id, inicial) VALUES (1, ?) "
                       "ON CONFLICT(id) DO UPDATE SET inicial=excluded.inicial", (inicial,))
        if inicial != anterior and "saldo_inicial_clp" not in valores:
            valores = {**valores, "saldo_inicial_clp": None}
        _guardar_ajustes(db, valores)


def _normalizar_fecha(fecha):
    fecha = datetime.fromisoformat(fecha) if fecha else datetime.now(timezone.utc)
    if fecha.tzinfo is None:
        fecha = fecha.replace(tzinfo=LOCAL)
    if fecha.astimezone(LOCAL).date() > datetime.now(LOCAL).date():
        raise ValueError("La fecha de la operación no puede ser futura.")
    return fecha.astimezone(timezone.utc).isoformat(timespec="seconds")


def preparar_movimiento(operacion, ticker, acciones, precio, comision, *, fecha=None, importe=None,
                        pendiente=False, moneda="USD", tipo_cambio=None, referencia=None):
    acciones, precio = acciones or 0.0, precio or 0.0
    if (operacion not in OPERACIONES
            or (ticker != "" if operacion in FLUJOS else not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-=]{0,19}", ticker))
            or not all(isfinite(x) and x >= 0 for x in (acciones, precio, comision, acciones * precio))
            or (importe is not None and (not isfinite(importe) or importe <= 0))):
        raise ValueError("Revisa el símbolo, los importes y la comisión.")
    if operacion in SIN_ACCIONES and (acciones or precio or comision):
        raise ValueError("Los dividendos, aportes y retiros se registran por su importe neto.")
    if operacion == DIVISION:
        if acciones <= EPS or precio or comision or importe is not None or moneda != "USD":
            raise ValueError("Una división se registra solo con las acciones que recibes por cada una que tenías.")
    elif not pendiente and (importe is None if operacion in SIN_ACCIONES else acciones <= EPS or precio <= 0):
        raise ValueError("Completa los datos de la operación antes de incorporarla al cálculo.")
    if moneda not in ("USD", "CLP"):
        raise ValueError("Usa USD o CLP como moneda del importe.")
    if tipo_cambio is not None and (not isfinite(tipo_cambio) or tipo_cambio <= 0):
        raise ValueError("El tipo de cambio debe ser mayor que cero.")
    if moneda == "CLP" and (importe is None or tipo_cambio is None):
        raise ValueError("Para un importe en CLP indica el monto y el tipo de cambio de la operación.")
    referencia = (referencia or "").strip() or None
    if referencia and len(referencia) > 120:
        raise ValueError("La referencia debe tener hasta 120 caracteres.")
    if referencia and referencia[0] in "=+@-":
        raise ValueError("La referencia debe comenzar con una letra, un número u otro identificador simple.")
    usd = importe / tipo_cambio if moneda == "CLP" else importe
    if usd is not None and (not isfinite(usd) or usd <= 0):
        raise ValueError("El equivalente en USD debe ser un importe positivo.")
    return dict(zip(CAMPOS, (_normalizar_fecha(fecha), operacion, ticker, acciones, precio, comision, usd,
                             int(pendiente), moneda, importe if moneda == "CLP" else None, tipo_cambio, referencia)))


def registrar(operacion, ticker, acciones, precio, comision, *, cuenta="original", fecha=None, importe=None,
              movimiento_id=None, pendiente=False, moneda="USD", tipo_cambio=None, referencia=None):
    movimiento = preparar_movimiento(operacion, ticker, acciones, precio, comision, fecha=fecha, importe=importe,
                                     pendiente=pendiente, moneda=moneda, tipo_cambio=tipo_cambio, referencia=referencia)
    with _base(cuenta) as db:
        if movimiento_id is None:
            _insertar_nuevos(db, [movimiento])
        else:
            asignaciones = ", ".join(f"{c}=?" for c in CAMPOS)
            cursor = db.execute(f"UPDATE movimientos SET {asignaciones} WHERE id=? AND eliminado=0",
                                (*(movimiento[c] for c in CAMPOS), movimiento_id))
            if not cursor.rowcount:
                raise ValueError("La operación ya no está disponible.")
        inicial, movimientos = _leer(db)
        calcular(inicial, movimientos, validar=True)


def _insertar(db, filas):
    db.executemany("""INSERT INTO movimientos (fecha, operacion, ticker, acciones, precio, comision, importe, pendiente)
                      VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", filas)


def _insertar_nuevos(db, movimientos):
    marcas = ", ".join("?" for _ in CAMPOS)
    db.executemany(f"INSERT INTO movimientos ({_CAMPOS_SQL}) VALUES ({marcas})",
                   (tuple(m[c] for c in CAMPOS) for m in movimientos))


def dia_operacion(m):
    return datetime.fromisoformat(m["fecha"]).astimezone(LOCAL).date()


def _identidad(m):
    return (m["fecha"], m["operacion"], m["ticker"], round(m["acciones"], 9), round(m["precio"], 6),
            round(m["comision"], 4), round(importe_neto(m), 2), m["pendiente"])


def _clasificar_importacion(activos, lote):
    por_referencia = {m["referencia"]: m for m in activos if m.get("referencia")}
    por_dia = {}
    for m in activos:
        por_dia.setdefault((dia_operacion(m), m["operacion"], m["ticker"]), []).append(m)
    estados = []
    for nuevo in lote:
        ref = nuevo["referencia"]
        dia = (dia_operacion(nuevo), nuevo["operacion"], nuevo["ticker"])
        medianoche = _normalizar_fecha(dia[0].isoformat())
        anteriores = por_dia.setdefault(dia, [])
        por_ref = por_referencia.get(ref)
        compatibles = [m for m in anteriores if not (ref and m["referencia"] and ref != m["referencia"])]
        if por_ref is not None:
            estado = "Repetido" if _identidad(por_ref) == _identidad(nuevo) else "Referencia en conflicto"
        elif any(_identidad(m) == _identidad(nuevo) for m in compatibles):
            estado = "Repetido"
        elif any((m["pendiente"] or m["fecha"] == nuevo["fecha"] or
                  m["fecha"] == medianoche or nuevo["fecha"] == medianoche)
                 and isclose(importe_neto(m), importe_neto(nuevo), rel_tol=0.0, abs_tol=0.01) for m in compatibles):
            estado = "Posible duplicado"
        else:
            estado = "Nuevo"
            anteriores.append(nuevo)
            if ref is not None:
                por_referencia[ref] = nuevo
        estados.append(estado)
    return estados


def importar_operaciones(cuenta, lote, esperados=None):
    """Previsualiza el lote o incorpora en conjunto los movimientos nuevos confirmados."""
    with _base(cuenta) as db:
        inicial, activos = _leer(db)
        estados = _clasificar_importacion(activos, lote)
        if esperados is None:
            return estados
        if estados != esperados or any(e not in ("Nuevo", "Repetido") for e in estados):
            raise ValueError("El historial cambió o hay coincidencias por revisar. Verifica la vista previa del archivo.")
        _insertar_nuevos(db, [m for m, e in zip(lote, estados) if e == "Nuevo"])
        calcular(inicial, _leer(db)[1], validar=True)
        return estados


def eliminar_movimientos(cuenta, esperados, *, ticker=None):
    """Quita movimientos del registro y valida el historial en la misma transacción."""
    seleccion = {m["id"]: m for m in esperados}
    with _base(cuenta) as db:
        inicial, movimientos = _leer(db)
        objetivos = {m["id"]: m for m in movimientos
                     if (m["ticker"] == ticker if ticker is not None else m["id"] in seleccion)}
        if not seleccion or objetivos != seleccion:
            raise ValueError("El historial cambió. Vuelve a abrir la operación antes de eliminarla.")
        restantes = [m for m in movimientos if m["id"] not in seleccion]
        calcular(inicial, restantes, validar=True)
        db.executemany("UPDATE movimientos SET eliminado=1 WHERE id = ?", ((i,) for i in seleccion))
        sin_movimientos = {m["ticker"] for m in objetivos.values()} - {m["ticker"] for m in restantes}
        claves = [f"posicion:{t}" for t in sin_movimientos if t]
        cfg = _ajustes(db)
        _guardar_ajustes(db, {"ultima_eliminacion": {"ids": list(seleccion),
                                                    "ajustes": {c: cfg[c] for c in claves if c in cfg}}})
        db.executemany("DELETE FROM ajustes WHERE clave = ?", ((c,) for c in claves))


def deshacer_eliminacion(cuenta, esperada):
    with _base(cuenta) as db:
        cfg = _ajustes(db)
        if not esperada or cfg.get("ultima_eliminacion") != esperada:
            raise ValueError("La última eliminación cambió. Abre de nuevo el historial.")
        db.executemany("UPDATE movimientos SET eliminado=0 WHERE id = ? AND eliminado=1",
                       ((i,) for i in esperada["ids"]))
        calcular(*_leer(db), validar=True)
        _guardar_ajustes(db, {**{c: v for c, v in esperada["ajustes"].items() if c not in cfg},
                             "ultima_eliminacion": None})


def ajustes(cuenta):
    with _base(cuenta) as db:
        return _ajustes(db)


def _ajustes(db):
    return {clave: json.loads(valor) for clave, valor in db.execute("SELECT clave, valor FROM ajustes")}


def _guardar_ajustes(db, valores):
    db.executemany("INSERT INTO ajustes VALUES (?, ?) ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor",
                   [(clave, json.dumps(valor, allow_nan=False)) for clave, valor in valores.items()])


def guardar_ajustes(cuenta, valores):
    with _base(cuenta) as db:
        _guardar_ajustes(db, valores)


def _estado_respaldo(db, cuenta):
    saldo, movimientos = _leer(db, todo=True)
    datos = {"formato": "LongX", "version": 1, "cartera": cuenta, "saldo_inicial_usd": saldo,
             "movimientos": movimientos, "ajustes": _ajustes(db)}
    return json.dumps(datos, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False).encode("utf-8")


def respaldo(cuenta):
    with _base(cuenta) as db:
        return _estado_respaldo(db, cuenta)


def _validar_ajustes_respaldo(cfg, eliminados):
    if not isinstance(cfg, dict):
        raise ValueError("El respaldo no contiene ajustes válidos.")
    for clave in ("fx", "saldo_inicial_clp", "efectivo", "balance_usd", "balance_clp",
                  "abierto", "realizado", "dividendos", "abierto_pct", "realizado_pct"):
        valor = cfg.get(clave)
        if valor is not None and (type(valor) not in (int, float) or not isfinite(valor)):
            raise ValueError(f"El respaldo contiene un ajuste numérico inválido en {clave}.")
    if cfg.get("saldo_inicial_clp") is not None and (cfg["saldo_inicial_clp"] < 0
                                                     or not float(cfg["saldo_inicial_clp"]).is_integer()):
        raise ValueError("El saldo inicial en pesos del respaldo debe ser entero y positivo o cero.")
    for clave in ("efectivo", "balance_usd", "balance_clp", "dividendos"):
        if cfg.get(clave) is not None and cfg[clave] < 0:
            raise ValueError(f"El ajuste {clave} del respaldo no puede ser negativo.")
    if cfg.get("fx") is not None and cfg["fx"] < 0.01:
        raise ValueError("El tipo de cambio del respaldo no es válido.")
    if cfg.get("fecha"):
        date.fromisoformat(cfg["fecha"])
    if cfg.get("efectivo_al") and datetime.fromisoformat(cfg["efectivo_al"]).tzinfo is None:
        raise ValueError("El momento del efectivo informado en el respaldo no es válido.")
    ultima = cfg.get("ultima_eliminacion")
    valores = {k: v for k, v in cfg.items() if k.startswith("posicion:")}
    if ultima is not None:
        ids = ultima["ids"]
        if (not isinstance(ids, list) or not ids or len(ids) != len(set(ids)) or not set(ids) <= eliminados
                or not isinstance(ultima["ajustes"], dict) or any(not k.startswith("posicion:") for k in ultima["ajustes"])):
            raise ValueError("La última eliminación del respaldo no coincide con el historial.")
        valores.update(ultima["ajustes"])
    modos = ("Automático", "Precio por acción USD", "Valor total USD", "Ponderación %")
    for valoracion in valores.values():
        modo = valoracion.get("modo", "Automático")
        valor = valoracion.get("valor")
        color = valoracion.get("color")
        if (modo not in modos or (modo != "Automático" and
                (type(valor) not in (int, float) or not isfinite(valor) or valor < 0 or (modo == "Ponderación %" and valor > 100)))
                or (color and not re.fullmatch(r"#[0-9a-fA-F]{6}", color))):
            raise ValueError("Una valoración manual del respaldo no es válida.")


def leer_respaldo(contenido, cuenta):
    try:
        datos = json.loads(contenido)
        if not isinstance(datos, dict) or datos.get("formato") != "LongX" or datos.get("version") != 1:
            raise ValueError("Elige un respaldo JSON creado por LongX.")
        if datos.get("cartera") != cuenta:
            raise ValueError("Selecciona la cartera que corresponde a este respaldo.")
        saldo = datos["saldo_inicial_usd"]
        if saldo is not None and (type(saldo) not in (int, float) or not isfinite(saldo) or saldo < 0):
            raise ValueError("El respaldo tiene un saldo inicial inválido.")
        activos, normalizados, ids, eliminados, referencias = [], [], set(), set(), set()
        for m in datos["movimientos"]:
            id_m, eliminado, pendiente = m["id"], m["eliminado"], m["pendiente"]
            if (type(id_m) is not int or id_m <= 0 or id_m in ids or eliminado not in (0, 1) or pendiente not in (0, 1)
                    or not m["fecha"]):
                raise ValueError("El respaldo contiene identificadores o estados inválidos.")
            original = m["importe_origen"] if m["moneda"] == "CLP" else m["importe"]
            validado = preparar_movimiento(m["operacion"], m["ticker"], m["acciones"], m["precio"], m["comision"],
                                           fecha=m["fecha"], importe=original, pendiente=pendiente, moneda=m["moneda"],
                                           tipo_cambio=m["tipo_cambio"], referencia=m["referencia"])
            if validado["importe"] != m["importe"]:
                raise ValueError("El importe USD del respaldo difiere de la conversión registrada.")
            ids.add(id_m)
            normalizados.append(dict(id=id_m, eliminado=eliminado, **validado))
            if eliminado:
                eliminados.add(id_m)
            else:
                ref = validado["referencia"]
                if ref and ref in referencias:
                    raise ValueError("El respaldo contiene referencias duplicadas.")
                if ref:
                    referencias.add(ref)
                activos.append(dict(id=id_m, **validado))
        _validar_ajustes_respaldo(datos["ajustes"], eliminados)
        calcular(saldo, sorted(activos, key=_orden), validar=True)
        return dict(datos, movimientos=normalizados)
    except (TypeError, KeyError, AttributeError, OverflowError) as error:
        raise ValueError("El respaldo contiene datos incompletos o con un formato inválido.") from error


def restaurar_respaldo(cuenta, contenido, estado_actual):
    datos = leer_respaldo(contenido, cuenta)
    columnas = ("id", *CAMPOS, "eliminado")
    marcas = ", ".join("?" for _ in columnas)
    with _base(cuenta) as db:
        if _estado_respaldo(db, cuenta) != estado_actual:
            raise ValueError("La cartera cambió desde la vista previa. Verifica el respaldo nuevamente.")
        db.execute("DELETE FROM movimientos")
        db.execute("DELETE FROM saldo")
        db.execute("DELETE FROM ajustes")
        if datos["saldo_inicial_usd"] is not None:
            db.execute("INSERT INTO saldo (id, inicial) VALUES (1, ?)", (datos["saldo_inicial_usd"],))
        db.executemany(f"INSERT INTO movimientos ({', '.join(columnas)}) VALUES ({marcas})",
                       (tuple(m[c] for c in columnas) for m in datos["movimientos"]))
        _guardar_ajustes(db, datos["ajustes"])


def importar_cartera(movimientos, balance):
    """Importación única de las capturas, sin mezclar el registro anterior."""
    with _base("informada") as db:
        if db.execute("SELECT 1 FROM ajustes WHERE clave='capturas_importadas'").fetchone():
            return
        if _leer(db)[1]:
            raise ValueError("La cartera informada ya contiene movimientos.")
        _insertar(db, [(_normalizar_fecha(fecha), *datos) for fecha, *datos in movimientos])
        calcular(*_leer(db), validar=True)
        _guardar_ajustes(db, {**balance, "capturas_importadas": True})
