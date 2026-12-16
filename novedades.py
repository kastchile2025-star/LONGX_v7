"""
Registro de novedades de las empresas: qué cambió, cuándo y qué tan importante es. Lo llena actualizacion.py y lo muestra
panel_novedades.py. Se guarda en datos/novedades/novedades.sqlite, solo en este equipo (fuera de git).
"""
import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

import pandas as pd

import analistas as an
import lista
import oportunidades as op
import portafolio as pf

CARPETA = Path(__file__).resolve().parent / "datos" / "novedades"
ARCHIVO = CARPETA / "novedades.sqlite"
ALTA, MEDIA, BAJA = 3, 2, 1
IMPORTANCIA = {ALTA: "Alta", MEDIA: "Media", BAJA: "Baja"}
TIPOS = {"Informe": "informes anuales y trimestrales presentados a la SEC",
         "Buffett y Graham": "cambios en las pruebas de cada uno",
         "Oportunidades": "empresas que entran o salen del filtro, o que otra va a comprar",
         "Hecho relevante": "comunicados 8-K y avisos de atraso presentados a la SEC",
         "Precio": "movimientos fuertes y precios objetivo de tu lista",
         "Bolsa": "entradas y salidas de los índices",
         "Noticia": "prensa sobre tus empresas y las oportunidades"}
# Cuánto importa cada punto de un 8-K; los que no están son de importancia baja
PUNTOS_8K = {**dict.fromkeys(("1.03", "1.05", "2.04", "2.06", "3.01", "4.02", "5.01"), ALTA),
             **dict.fromkeys(("1.01", "1.02", "2.01", "2.02", "2.05", "4.01", "5.02"), MEDIA)}
# Desde aquí un trimestre merece un aviso, frente al mismo trimestre del año anterior
CAIDA_VENTAS, CAIDA_UTILIDAD, ALZA_DEUDA = -0.10, -0.25, 0.25
DEUDA_RELEVANTE = 0.10   # y el aumento de deuda debe ser al menos esta parte de las ventas de un año
CAMPOS = ("fecha", "cik", "ticker", "empresa", "tipo", "importancia", "titulo", "detalle", "enlace", "clave")
CAMPOS_TRIMESTRE = ("cierre", "presentado", "ingresos", "ingresos_antes", "utilidad", "utilidad_antes", "deuda", "deuda_antes")


@contextmanager
def _base():
    ARCHIVO.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(ARCHIVO, timeout=20)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS novedades (
            id INTEGER PRIMARY KEY, fecha TEXT NOT NULL, creada TEXT NOT NULL DEFAULT (datetime('now', 'localtime')), cik INTEGER,
            ticker TEXT NOT NULL, empresa TEXT NOT NULL, tipo TEXT NOT NULL, importancia INTEGER NOT NULL, titulo TEXT NOT NULL,
            detalle TEXT NOT NULL, enlace TEXT NOT NULL, clave TEXT NOT NULL UNIQUE, avisada INTEGER NOT NULL DEFAULT 0)""")
        db.execute("CREATE INDEX IF NOT EXISTS por_ticker ON novedades(ticker, fecha)")
        db.execute("CREATE TABLE IF NOT EXISTS estado (clave TEXT PRIMARY KEY, valor TEXT NOT NULL)")
        # Cada documento de la SEC se procesa una vez. Los pendientes se reintentan en la revisión siguiente
        db.execute("""CREATE TABLE IF NOT EXISTS documentos (acceso TEXT NOT NULL, cik INTEGER NOT NULL, forma TEXT NOT NULL,
            fecha TEXT NOT NULL, pendiente INTEGER NOT NULL, PRIMARY KEY (acceso, cik))""")
        db.execute(f"CREATE TABLE IF NOT EXISTS trimestres (cik INTEGER PRIMARY KEY, {', '.join(CAMPOS_TRIMESTRE)})")
        yield db


# ------------------------------------------------------------------------------
# Estado
# ------------------------------------------------------------------------------
def estado(clave, defecto=None):
    if not ARCHIVO.is_file():
        return defecto
    with _base() as db:
        fila = db.execute("SELECT valor FROM estado WHERE clave = ?", (clave,)).fetchone()
    return json.loads(fila[0]) if fila else defecto


def guardar_estado(**valores):
    with _base() as db:
        db.executemany("INSERT OR REPLACE INTO estado VALUES (?, ?)",
                       [(c, json.dumps(v, ensure_ascii=False)) for c, v in valores.items()])


def documentos(desde):
    """({(acceso, cik)} ya procesados, [documentos pendientes])."""
    with _base() as db:
        hechos = {tuple(x) for x in db.execute("SELECT acceso, cik FROM documentos WHERE fecha >= ? AND NOT pendiente", (desde,))}
        faltan = [dict(zip(("acceso", "cik", "forma", "fecha"), x)) for x in
                  db.execute("SELECT acceso, cik, forma, fecha FROM documentos WHERE pendiente")]
    return hechos, faltan


def guardar_documentos(filas, pendiente):
    with _base() as db:
        db.executemany("INSERT OR REPLACE INTO documentos VALUES (?, ?, ?, ?, ?)",
                       [(x["acceso"], int(x["cik"]), x["forma"], x["fecha"], int(pendiente)) for x in filas])


# ------------------------------------------------------------------------------
# Novedades
# ------------------------------------------------------------------------------
def agregar(novedades):
    """Guarda las novedades. `clave` identifica cada una: si ya estaba, se renueva su texto y no se repite."""
    filas = [tuple({"detalle": "", "enlace": "", "cik": None, **n}[c] for c in CAMPOS) for n in novedades]
    with _base() as db:
        antes = db.execute("SELECT count(*) FROM novedades").fetchone()[0]
        db.executemany(f"""INSERT INTO novedades ({', '.join(CAMPOS)}) VALUES ({', '.join('?' * len(CAMPOS))})
            ON CONFLICT(clave) DO UPDATE SET titulo = excluded.titulo, detalle = excluded.detalle,
            importancia = excluded.importancia, enlace = excluded.enlace""", filas)
        return db.execute("SELECT count(*) FROM novedades").fetchone()[0] - antes


def leer(dias=30, ticker=None, hoy=None):
    """Novedades de los últimos días, de la más nueva a la más antigua y, en cada día, de la más a la menos importante."""
    columnas = ["id", "creada", "avisada", *CAMPOS]
    if not ARCHIVO.is_file():
        return pd.DataFrame(columns=columnas)
    desde = (pd.Timestamp(hoy or pd.Timestamp.today()).normalize() - pd.Timedelta(days=dias)).strftime("%Y-%m-%d")
    consulta = f"SELECT {', '.join(columnas)} FROM novedades WHERE fecha >= ?" + (" AND ticker = ?" if ticker else "")
    with _base() as db:
        t = pd.DataFrame(db.execute(consulta + " ORDER BY fecha DESC, importancia DESC, id DESC",
                                    (desde, ticker) if ticker else (desde,)).fetchall(), columns=columnas)
    return t.assign(fecha=pd.to_datetime(t["fecha"]))


def por_avisar(tickers, dias=3):
    """Las importantes de esas empresas que todavía no se avisaron."""
    t = leer(dias)
    return t[t["ticker"].isin(tickers) & (t["importancia"] == ALTA) & (t["avisada"] == 0)]


def marcar_avisadas(ids):
    with _base() as db:
        db.executemany("UPDATE novedades SET avisada = 1 WHERE id = ?", [(int(i),) for i in ids])


def limpiar(dias=400):
    """Borra lo menos importante de hace más de un año, para que el archivo no crezca sin fin."""
    limite = (pd.Timestamp.today() - pd.Timedelta(days=dias)).strftime("%Y-%m-%d")
    with _base() as db:
        db.execute("DELETE FROM novedades WHERE fecha < ? AND importancia = ?", (limite, BAJA))
        db.execute("DELETE FROM documentos WHERE fecha < ?", (limite,))


# ------------------------------------------------------------------------------
# Empresas propias
# ------------------------------------------------------------------------------
def propias():
    """{ticker: «Portafolio», «Mi lista» o «Portafolio y Mi lista»}. De cada cartera, solo lo que tiene acciones hoy."""
    origen = {}
    for cuenta, archivo in (("original", pf.ARCHIVO), ("informada", pf.ARCHIVO_CARTERA)):
        if archivo.is_file():
            try:
                posiciones = pf.calcular(*pf.leer(cuenta))[1]
            except (ValueError, sqlite3.Error):
                continue   # una operación mal ingresada no detiene la revisión de las demás empresas
            origen.update({t: "Portafolio" for t, p in posiciones.items() if t and p["acciones"] > pf.EPS})
    for t in lista.leer():
        origen[t] = "Portafolio y Mi lista" if t in origen else "Mi lista"
    return origen


# ------------------------------------------------------------------------------
# Trimestres: la alerta temprana entre un informe anual y el siguiente
# ------------------------------------------------------------------------------
def guardar_trimestre(cik, t):
    if t:
        with _base() as db:
            db.execute(f"INSERT OR REPLACE INTO trimestres VALUES ({', '.join('?' * (len(CAMPOS_TRIMESTRE) + 1))})",
                       (int(cik), *(t[c] for c in CAMPOS_TRIMESTRE)))


def trimestres():
    """Último trimestre guardado de cada empresa, con el cik como índice."""
    if not ARCHIVO.is_file():
        return pd.DataFrame(columns=CAMPOS_TRIMESTRE, index=pd.Index([], name="cik"))
    with _base() as db:
        return pd.DataFrame(db.execute("SELECT * FROM trimestres").fetchall(), columns=["cik", *CAMPOS_TRIMESTRE]).set_index("cik")


def cambio(hoy, antes):
    """Variación, o None si falta un dato o si el de partida no es positivo: de una pérdida no se calcula un porcentaje."""
    return hoy / antes - 1 if pd.notna(hoy) and pd.notna(antes) and antes > 0 else None


def porcentaje(x):
    return f"{x:+.0%}".replace("-", "−").replace("%", " %")


def alertas(t, financiera=False):
    """Señales de deterioro del último trimestre frente al mismo del año anterior."""
    salida = []
    ventas, utilidad, deuda = (cambio(t[c], t[f"{c}_antes"]) for c in ("ingresos", "utilidad", "deuda"))
    if ventas is not None and ventas <= CAIDA_VENTAS:
        salida.append(f"ventas {porcentaje(ventas)}")
    if utilidad is not None:
        if t["utilidad"] < 0:
            salida.append("pasó de ganar a perder")
        elif utilidad <= CAIDA_UTILIDAD:
            salida.append(f"utilidad {porcentaje(utilidad)}")
    # Desde una deuda mínima, cualquier préstamo es un alza enorme: el aumento también debe pesar frente a las ventas
    pesa = pd.isna(t["ingresos"]) or (deuda is not None and t["deuda"] - t["deuda_antes"] >= DEUDA_RELEVANTE * 4 * t["ingresos"])
    if not financiera and deuda is not None and deuda >= ALZA_DEUDA and pesa:
        salida.append(f"deuda {porcentaje(deuda)}")
    return salida


def frase_trimestre(t):
    """«Trimestre al 30-11-2026: ventas US$17.000 M (+6 % en un año), …»"""
    partes = []
    for clave, nombre in (("ingresos", "ventas"), ("utilidad", "utilidad neta"), ("deuda", "deuda de largo plazo")):
        if pd.isna(t[clave]):
            continue
        texto = f"{nombre} {op.millones(t[clave])}"
        antes = t[f"{clave}_antes"]
        if pd.notna(antes) and (antes < 0 or t[clave] < 0 or t[clave] > 10 * antes > 0):   # el porcentaje no diría nada
            texto += f" (un año antes, {op.millones(antes)})"
        elif (c := cambio(t[clave], antes)) is not None:
            texto += f" ({porcentaje(c)} en un año)"
        partes.append(texto)
    return f"Trimestre al {pd.Timestamp(t['cierre']):%d-%m-%Y}: {', '.join(partes)}." if partes else ""


# ------------------------------------------------------------------------------
# Hechos relevantes
# ------------------------------------------------------------------------------
def hecho(codigos):
    """(título, lo demás que trata, importancia) de un 8-K a partir de sus puntos («2.02,9.01»). El 9.01 son los anexos."""
    puntos = [c.strip() for c in str(codigos).split(",") if c.strip() and c.strip() != "9.01"]
    puntos.sort(key=lambda c: -PUNTOS_8K.get(c, BAJA))
    textos = list(dict.fromkeys(an.CODIGOS_8K.get(c, f"Hecho relevante (punto {c})") for c in puntos))
    return (" · ".join(textos[:2]) or "Hecho relevante", "; ".join(textos[2:]),
            max([PUNTOS_8K.get(c, BAJA) for c in puntos], default=BAJA))
