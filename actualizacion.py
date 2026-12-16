"""
Revisión diaria: pregunta a la SEC qué empresas presentaron algo nuevo y actualiza solo esas.

    .venv\\Scripts\\python.exe actualizacion.py                     # revisa ahora (un par de minutos en un día normal)
    .venv\\Scripts\\python.exe actualizacion.py --programar 08:00   # la deja programada todos los días en Windows
    .venv\\Scripts\\python.exe actualizacion.py --quitar            # quita la tarea programada

Pasos: lista de documentos de la SEC → estados financieros y balances de las empresas con informes nuevos → cierres, splits
y valor de mercado de todas → integrantes de los índices → acuerdos de compra → evaluación y comparación con la anterior →
noticias → aviso en Windows. Las novedades quedan en datos/novedades/ (novedades.py).

Si una fuente falla, quedan los datos anteriores y lo pendiente se retoma en la revisión siguiente. La SEC publica su lista
con un día de atraso: las empresas propias y las oportunidades se consultan además una por una, para verlas el mismo día.
"""
import argparse
import datetime as dt
import json
import logging
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import warnings
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from types import SimpleNamespace

import numpy as np
import pandas as pd

import acuerdos as ac
import analistas as an
import empresas_extra as ex
import estrategia as es
import graham as gr
import indices_empresas as ix
import lista
import novedades as nv
import oportunidades as op
import tarea_windows as tw
from archivos import reemplazo
from datos_yahoo import yf

FOTO = nv.CARPETA / "foto.parquet"          # la última evaluación: contra ella se comparan los cambios
AVANCE = nv.CARPETA / "avance.json"
CANDADO = nv.CARPETA / "en_curso"
REGISTRO = nv.CARPETA / "registro.txt"
INICIO = nv.CARPETA / "inicio.json"         # lo importante de la semana, para la página de inicio
TABLAS = ("empresas", "anual", "cierres", "splits")

INFORMES = {"10-K": "informe anual (10-K)", "10-KT": "informe anual de transición (10-KT)",
            "10-K/A": "corrección de su informe anual (10-K/A)", "10-Q": "informe trimestral (10-Q)",
            "10-Q/A": "corrección de su informe trimestral (10-Q/A)"}
EXTRANJEROS = {"20-F": "informe anual de empresa extranjera (20-F)", "40-F": "informe anual de empresa canadiense (40-F)"}
ATRASOS = {"NT 10-K": "informe anual", "NT 10-Q": "informe trimestral"}
FORMAS = {*INFORMES, *EXTRANJEROS, *ATRASOS, "8-K", "8-K/A"}
FORMAS_PROPIAS = FORMAS | {"6-K"}           # los comunicados de las extranjeras solo se siguen en las empresas propias
RENGLON = re.compile(r"(\S.*?)\s{2,}.+?\s{2,}(\d+)\s+(\d{4}-\d\d-\d\d)\s+edgar/data/\d+/([\d-]+)\.txt\s*$")

RITMO = 0.3            # segundos entre consultas a la SEC, que frena las descargas largas
DIAS_REPASO = 5        # días ya revisados que se vuelven a mirar en la lista de la SEC, por si agregó algo tarde
DIAS_PRIMERA = 7       # hasta dónde mira atrás la primera revisión
DIAS_PRIMERA_PROPIAS = 30
DIAS_PENDIENTE = 10    # un informe cuyas cifras no aparecen en la base de datos de la SEC se deja de buscar
MAX_HECHOS = 400       # empresas cuyos 8-K se leen por revisión: el peor día de 2026 fueron 346
MAX_NUEVAS = 15        # empresas que se agregan por revisión a «Otras cotizadas»
LOTE = 300             # tickers por consulta de cierres
MOVIMIENTO = 0.08      # variación de un día que merece una novedad en las empresas propias
DIAS_NOTICIAS = 3
NOTICIAS_POR_EMPRESA = 3
GRUPO_NOTICIAS = 8     # empresas por consulta a Google News
PRECIO = {"dolar": "el precio", "g_per": "el precio", "g_contable": "el precio", "margen": "la mediana de su sector"}


class Frenada(OSError):
    """La SEC pide una pausa: no se insiste y lo que falta queda para la próxima revisión."""


# ------------------------------------------------------------------------------
# Avance y candado
# ------------------------------------------------------------------------------
@contextmanager
def candado():
    """Una sola revisión a la vez, aunque coincidan la tarea de Windows y el botón del panel. El sistema operativo suelta el
    candado si el programa se cierra, así que no queda trabado."""
    nv.CARPETA.mkdir(parents=True, exist_ok=True)
    with CANDADO.open("a+") as archivo:
        archivo.seek(0)
        try:
            if sys.platform == "win32":
                import msvcrt
                msvcrt.locking(archivo.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(archivo, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            if sys.platform == "win32":
                archivo.seek(0)
                msvcrt.locking(archivo.fileno(), msvcrt.LK_UNLCK, 1)


def en_curso():
    if not CANDADO.is_file():
        return False
    with candado() as libre:
        return not libre


def avance():
    """{"parte": 0 a 1, "texto"} de la revisión en curso."""
    try:
        return json.loads(AVANCE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"parte": 0.0, "texto": "Preparando la revisión"}


class _Avance:
    """Anota el paso en que va la revisión, para el panel y la consola."""
    PASOS = 9

    def __init__(self):
        self.paso, self.nombre, self.ultimo = -1, "", 0.0

    def nuevo(self, nombre):
        self.paso, self.nombre, self.ultimo = self.paso + 1, nombre, 0.0
        logging.info(nombre)
        self(0, 1)

    def __call__(self, i, n, texto=""):
        if time.monotonic() - self.ultimo < 1:
            return
        self.ultimo = time.monotonic()
        parte = min((self.paso + min(i / max(n, 1), 1)) / self.PASOS, 1.0)
        try:
            AVANCE.write_text(json.dumps({"parte": parte, "texto": f"{self.nombre}{f' · {texto}' if texto else ''}"},
                                         ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass   # el panel lo estaba leyendo: se anota en el siguiente


# ------------------------------------------------------------------------------
# SEC
# ------------------------------------------------------------------------------
_sec = SimpleNamespace(ultimo=0.0, frenada=False)


def _consultar_sec(consulta):
    """Una consulta a la SEC, sin reintentos. Con un 403 o un 429 no se le pide nada más en esta revisión."""
    if _sec.frenada:
        raise Frenada("La SEC pidió una pausa.")
    time.sleep(max(0.0, _sec.ultimo + RITMO - time.monotonic()))
    _sec.ultimo = time.monotonic()
    try:
        return consulta()
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            _sec.frenada = True
            raise Frenada(f"La SEC pidió una pausa (código {e.code}).") from e
        raise


def leer_indice(texto, ciks, desde):
    """Documentos de esas empresas en la lista de la SEC, desde esa fecha."""
    filas = []
    for m in map(RENGLON.match, texto.splitlines()):
        if m and m[1] in FORMAS and m[3] >= desde and int(m[2]) in ciks:
            filas.append({"forma": m[1], "cik": int(m[2]), "fecha": m[3], "acceso": m[4]})
    return filas


def ultimo_dia(texto):
    """Último día que incluye la lista, en formato año-mes-día."""
    m = re.search(r"^Last Data Received:\s*(.+?)\s*$", texto, re.MULTILINE)
    return f"{pd.Timestamp(m[1]):%Y-%m-%d}" if m else None


def documentos_sec(ciks, desde, hoy):
    """(documentos, último día revisado) de la lista de la SEC."""
    filas, hasta = [], None
    for p in pd.period_range(pd.Timestamp(desde).to_period("Q"), hoy.to_period("Q")):
        try:
            datos = _consultar_sec(lambda: op._bajar(ac.URL_INDICE.format(p.year, p.quarter), op.AGENTE_SEC, intentos=1))
        except (Frenada, urllib.error.HTTPError) as e:
            causa = e.__cause__ if isinstance(e, Frenada) else e
            if p == hoy.to_period("Q") and hoy.day_of_year - p.start_time.day_of_year < 4 and getattr(causa, "code", 0) in (403, 404):
                _sec.frenada = False   # los primeros días de un trimestre todavía no hay archivo: no es un freno
                continue
            raise
        texto = datos.decode("latin-1")
        filas += leer_indice(texto, ciks, desde)
        hasta = ultimo_dia(texto) or hasta
    return filas, hasta


def presentaciones(cik):
    """Últimos documentos de una empresa, con los puntos de cada 8-K y su archivo principal."""
    r = json.loads(_consultar_sec(lambda: op._bajar(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", op.AGENTE_SEC,
                                                    intentos=1)))["filings"]["recent"]
    return [{"acceso": a, "forma": f, "fecha": d, "puntos": i, "documento": p, "cik": cik} for a, f, d, i, p in
            zip(r["accessionNumber"], r["form"], r["filingDate"], r["items"], r["primaryDocument"])]


def enlace(d):
    carpeta = f"https://www.sec.gov/Archives/edgar/data/{d['cik']}/{d['acceso'].replace('-', '')}"
    return f"{carpeta}/{d['documento']}" if d.get("documento") else f"{carpeta}/{d['acceso']}-index.htm"


def novedad_documento(d, empresa, propia, puntos=""):
    """La novedad de un documento que no trae cifras que medir."""
    forma, detalle = d["forma"], ""
    if forma in ("8-K", "8-K/A"):
        titulo, resto, importancia = nv.hecho(puntos)
        detalle = f"También: {resto}." if resto else ""
        if propia and "2.02" in puntos:
            importancia = nv.ALTA
        if forma.endswith("/A"):
            titulo = f"Corrige un comunicado anterior: {titulo}"
        tipo = "Hecho relevante"
        if "4.02" in puntos:
            detalle = ("La empresa avisó que no hay que confiar en cifras que ya había publicado. Los números que usa LongX salen "
                       f"de esos informes: espera la corrección antes de decidir. {detalle}").strip()
    elif forma in ATRASOS:
        tipo, titulo, importancia = "Hecho relevante", f"No alcanza a presentar a tiempo su {ATRASOS[forma]}", nv.ALTA
        detalle = "La empresa pidió más plazo a la SEC. El documento explica el motivo."
    elif forma == "6-K":
        tipo, titulo, importancia = "Hecho relevante", "Comunicado de empresa extranjera (6-K)", nv.BAJA
    else:
        tipo, titulo, importancia = "Informe", f"Presentó su {EXTRANJEROS[forma]}", nv.MEDIA if propia else nv.BAJA
        detalle = "LongX no mide estos informes: usan otras normas contables y muchas veces otra moneda."
    return {"fecha": d["fecha"], "cik": d["cik"], **empresa, "tipo": tipo, "importancia": importancia, "titulo": titulo,
            "detalle": detalle, "enlace": enlace(d), "clave": f"sec-{d['acceso']}-{d['cik']}"}


# ------------------------------------------------------------------------------
# Datos guardados
# ------------------------------------------------------------------------------
def grupos():
    """Las copias de datos descargadas: el S&P 500, los otros índices y «Otras cotizadas»."""
    archivos = {ix.SP500: op._ARCHIVOS} if op.disponible() else {}
    archivos |= {i: dict(zip(ix.ARCHIVOS, ix._archivos(i))) for i, _ in ix.marcas()}
    if ex.disponible():
        archivos[ix.OTRAS] = ex._archivos()
    return [SimpleNamespace(nombre=n, archivos=a, cambio=False, **{t: pd.read_parquet(a[t]) for t in TABLAS})
            for n, a in archivos.items()]


def _con_paciencia(escribir, intentos=8):
    """En Windows no se puede reemplazar un archivo mientras el panel lo está leyendo: se espera un momento."""
    for i in range(intentos):
        try:
            return escribir()
        except PermissionError:
            if i == intentos - 1:
                raise
            time.sleep(1 + i)


def guardar(g):
    def escribir():
        with reemplazo(*(g.archivos[t] for t in TABLAS)) as temporales:
            for t, temporal in zip(TABLAS, temporales):
                getattr(g, t).to_parquet(temporal)
    _con_paciencia(escribir)
    g.cambio = False


def tablas(g):
    return g.empresas, g.anual, g.cierres, g.splits


def poner_estados(g, cik, tabla, reciente):
    """Reemplaza los estados financieros de una empresa en un grupo. Una tabla vacía no borra lo que había."""
    e = g.empresas["cik"] == cik
    if not e.any():
        return
    if tabla.empty:
        if "motivo" in g.empresas and not (g.anual["cik"] == cik).any():
            g.empresas.loc[e, "motivo"] = tabla.attrs.get("motivo", "")
        return
    limpia = tabla.assign(cik=cik)
    limpia.attrs.clear()
    g.anual = pd.concat([g.anual[g.anual["cik"] != cik], limpia], ignore_index=True)
    if "motivo" in g.empresas:
        g.empresas.loc[e, "motivo"] = ""
    if "utilidad_12m" not in g.empresas:
        g.empresas = g.empresas.assign(utilidad_12m=np.nan, fin_12m=pd.NaT)
    g.empresas.loc[e, "utilidad_12m"] = reciente[0] if reciente[0] is not None else np.nan
    g.empresas.loc[e, "fin_12m"] = pd.to_datetime(reciente[1]) if reciente[1] is not None else pd.NaT
    g.cambio = True


def poner_balance(cik, hechos, balances):
    """Los balances de la empresa en la tabla de Graham, con las cifras recién presentadas."""
    gaap, limite = hechos.get("facts", {}).get("us-gaap", {}), f"{dt.date.today() - dt.timedelta(days=800)}"
    filas = {}
    for columna, concepto in gr.CONCEPTOS.items():
        for x in sorted(gaap.get(concepto, {}).get("units", {}).get("USD", []), key=lambda x: x["filed"]):
            if x["end"] >= limite:
                filas.setdefault(x["end"], {})[columna] = float(x["val"])
    if not filas:
        return balances
    nuevos = pd.DataFrame([{"cik": cik, "end": pd.Timestamp(f), **v} for f, v in filas.items()]).reindex(columns=balances.columns)
    viejos = balances[(balances["cik"] == cik) & ~balances["end"].isin(nuevos["end"])]
    return pd.concat([balances[balances["cik"] != cik], viejos, nuevos.astype(balances.dtypes.to_dict())], ignore_index=True)


# ------------------------------------------------------------------------------
# Precios
# ------------------------------------------------------------------------------
def ultima_sesion_cerrada(ahora=None):
    """Día de Nueva York hasta el que los cierres son definitivos (desde las 17 h se toma el del mismo día)."""
    ahora = ahora or pd.Timestamp.now(tz="America/New_York")
    return (ahora if ahora.hour >= 17 else ahora - pd.Timedelta(days=1)).tz_localize(None).normalize()


def unir_cierres(viejos, nuevos):
    """(cierres con las sesiones nuevas, tickers cuyos precios ya no coinciden). Si una acción se dividió, Yahoo cambia toda su
    historia: esos precios no se pueden mezclar y hay que volver a bajarlos completos."""
    ultima = viejos.index[-1]   # pudo guardarse con el mercado abierto: no sirve para comparar y se reemplaza
    nuevos = nuevos.reindex(columns=viejos.columns)
    comunes = viejos.index[:-1].intersection(nuevos.index)
    razon = (nuevos.loc[comunes] / viejos.loc[comunes] - 1).abs().max()
    distintos = list(razon.index[razon > 0.005])
    cola = nuevos.loc[ultima:].combine_first(viejos.iloc[[-1]])
    return pd.concat([viejos.iloc[:-1], cola]), distintos


def _bajar_cierres(tickers, inicio, aviso, texto, lote):
    cierres, splits, hasta = [], [], ultima_sesion_cerrada()
    for i in range(0, len(tickers), lote):
        aviso(i, len(tickers), texto)
        try:
            c, s = op._precios(tickers[i:i + lote], inicio)
        except Exception as e:
            logging.warning("Cierres sin renovar para %d empresas: %s", len(tickers[i:i + lote]), e)
            continue
        cierres.append(c.loc[:hasta])
        splits.append(s[s["fecha"] <= hasta])
    if not cierres:
        return pd.DataFrame(), pd.DataFrame(columns=["fecha", "ticker", "ratio"])
    return pd.concat(cierres, axis=1).sort_index(), pd.concat(splits, ignore_index=True)


def actualizar_cierres(todos, aviso):
    """Agrega las sesiones nuevas a cada grupo y baja completos los precios de las empresas nuevas o divididas.
    Devuelve (tickers bajados completos, avisos)."""
    tickers = sorted({t for g in todos for t in g.cierres.columns})
    inicio = min(g.cierres.index[-1] for g in todos).date() - dt.timedelta(days=12)
    recientes, splits = _bajar_cierres(tickers, inicio, aviso, "cierres", LOTE)
    avisos = []
    if len(recientes.columns) < 0.5 * len(tickers):
        return set(), ["Yahoo Finance no devolvió los cierres: siguen los anteriores."]
    completos = set()
    for g in todos:
        g.cierres, distintos = unir_cierres(g.cierres, recientes)
        g.splits = pd.concat([g.splits, splits[splits["ticker"].isin(g.cierres.columns)]]).drop_duplicates(
            ["ticker", "fecha"], ignore_index=True)
        anios = g.anual.groupby("cik").size()
        medibles = g.empresas.loc[g.empresas["cik"].map(anios).fillna(0) >= 5, "ticker"]
        completos |= set(distintos) | (set(medibles) - set(g.cierres.columns))
        g.cambio = True
    if len(completos) > max(100, 0.1 * len(tickers)):
        return set(), [f"Los precios de {len(completos)} empresas no coinciden con los guardados. Renueva sus datos con el botón "
                       "«Actualizar datos» de Empresas."]
    if completos:
        desde = dt.date.today() - dt.timedelta(days=round(365.25 * (op.ANIOS + 2)))
        historia, splits = _bajar_cierres(sorted(completos), desde, aviso, "historias completas", 100)
        for g in todos:
            propios = [t for t in historia.columns if t in set(g.empresas["ticker"])]
            if propios:
                indice = g.cierres.index.union(historia.index)
                g.cierres = pd.concat([g.cierres.drop(columns=propios, errors="ignore").reindex(indice),
                                       historia[propios].reindex(indice)], axis=1)
                g.splits = pd.concat([g.splits[~g.splits["ticker"].isin(propios)], splits[splits["ticker"].isin(propios)]],
                                     ignore_index=True)
    return completos, avisos


def _valor_de_mercado(ticker):
    try:
        i = yf.Ticker(ticker).fast_info
        return ticker, float(i["marketCap"]), float(i["lastPrice"])
    except Exception:
        return ticker, np.nan, np.nan


def actualizar_capitalizacion(todos, urgentes, cotizadas, aviso, dia):
    """Valor de mercado de las empresas con informe o precios nuevos y de una séptima parte de las demás: en una semana pasan
    todas. Las de «Otras cotizadas» salen juntas del buscador de Yahoo."""
    turno = set()
    for g in todos:
        if g.nombre != ix.OTRAS:
            toca = g.empresas["ticker"].isin(urgentes) | (g.empresas["cik"] % 7 == dia % 7) | g.empresas["cap_yahoo"].isna()
            turno |= set(g.empresas.loc[toca, "ticker"])
    valores = {}
    with ThreadPoolExecutor(max_workers=6) as hilos:
        for i, (t, cap, precio) in enumerate(hilos.map(_valor_de_mercado, sorted(turno))):
            aviso(i, len(turno), "valor de mercado")
            if cap > 0 and precio > 0:
                valores[t] = (cap, precio)
    for g in todos:
        propios = dict(valores)
        if g.nombre == ix.OTRAS and cotizadas is not None:
            propios = {t: (x.cap, x.precio) for t, x in zip(cotizadas.index, cotizadas.itertuples())}
        toca = g.empresas["ticker"].isin(propios)
        g.empresas.loc[toca, "cap_yahoo"] = [propios[t][0] for t in g.empresas.loc[toca, "ticker"]]
        g.empresas.loc[toca, "cap_precio"] = [propios[t][1] for t in g.empresas.loc[toca, "ticker"]]
        g.cambio = True


# ------------------------------------------------------------------------------
# Integrantes de los índices y empresas nuevas en la bolsa
# ------------------------------------------------------------------------------
def _sumar(g, datos):
    """Agrega a un grupo las cuatro tablas de una empresa."""
    empresas, anual, cierres, splits = datos
    g.empresas = pd.concat([g.empresas, empresas.reindex(columns=g.empresas.columns)], ignore_index=True)
    if "motivo" in g.empresas:
        g.empresas["motivo"] = g.empresas["motivo"].fillna("")
    if len(anual):
        g.anual = pd.concat([g.anual, anual], ignore_index=True)
        nuevos = cierres.loc[:, ~cierres.columns.isin(g.cierres.columns)]
        g.cierres = pd.concat([g.cierres, nuevos.reindex(g.cierres.index.union(nuevos.index))], axis=1).sort_index()
        g.splits = pd.concat([g.splits, splits], ignore_index=True).drop_duplicates(["ticker", "fecha"], ignore_index=True)
    g.cambio = True


def _quitar(g, ciks):
    """Saca empresas de un grupo y devuelve sus cuatro tablas."""
    fuera = g.empresas[g.empresas["cik"].isin(ciks)]
    tickers = set(fuera["ticker"])
    salen = (fuera, g.anual[g.anual["cik"].isin(ciks)], g.cierres.loc[:, g.cierres.columns.isin(tickers)],
             g.splits[g.splits["ticker"].isin(tickers)])
    g.empresas = g.empresas[~g.empresas["cik"].isin(ciks)].reset_index(drop=True)
    g.anual = g.anual[~g.anual["cik"].isin(ciks)].reset_index(drop=True)
    g.cierres = g.cierres.loc[:, ~g.cierres.columns.isin(tickers)]
    g.splits = g.splits[~g.splits["ticker"].isin(tickers)].reset_index(drop=True)
    g.cambio = True
    return salen


def poner_integrantes(g, universo, buscar_estados):
    """Ajusta un grupo a la lista vigente de su índice. Devuelve (ciks que entran, tablas de las que salen)."""
    propios, vigentes = set(g.empresas["cik"]), set(universo["cik"])
    entran, salen = vigentes - propios, propios - vigentes
    if len(entran) + len(salen) > 0.1 * len(propios):
        raise ValueError(f"La lista de {g.nombre} cambió demasiado de una vez ({len(entran)} entran y {len(salen)} salen).")
    tablas_salen = _quitar(g, salen) if salen else None
    # Nombre, ticker y sector según la lista; lo demás, lo que ya se tenía
    otras = [c for c in g.empresas.columns if c not in universo.columns or c == "cik"]
    g.empresas = universo.merge(g.empresas[otras], on="cik", how="left").reindex(columns=g.empresas.columns)
    for cik in entran:
        e = next(universo[universo["cik"] == cik].itertuples())
        tabla, reciente = buscar_estados(e)
        poner_estados(g, cik, tabla, reciente)
    g.cambio = g.cambio or bool(entran or salen)
    return entran, tablas_salen


# ------------------------------------------------------------------------------
# Evaluación y cambios
# ------------------------------------------------------------------------------
_COLUMNAS_FOTO = ["ticker", "cik", "empresa", "precio", "financiera", "calidad", "medibles", *op.CALIDAD, "compra", "valor_accion",
                  "margen_seguridad", "deuda_anios", "roe_medio", "acuerdo", "comprada", "graham", "graham_medibles",
                  "graham_total", *gr.CLAVES]


def evaluar(todos):
    """La misma evaluación de Oportunidades, con los supuestos de fábrica y los últimos cierres guardados."""
    base = next(g for g in todos if g.nombre == ix.SP500)
    try:
        tasa = op.tasa_descuento()[0]
    except (OSError, ValueError):
        tasa = es.TASA
    supuestos = (tasa, es.CRECIMIENTO_MAX, es.CRECIMIENTO_FINAL, es.MARGEN)
    r = op.evaluar(tablas(base), (base.cierres.ffill().iloc[-1], base.splits.iloc[:0]), *supuestos)
    otras, todas = ix.reunir(tablas(base), [(g.nombre, tablas(g)) for g in todos if g is not base])
    if otras is not None:
        medianas = r.dropna(subset="margen_sector").groupby("sector")["margen_sector"].first().to_dict()
        fuera = op.evaluar(otras, (ex.precios(otras[0], otras[2]), otras[3].iloc[:0]), *supuestos, margen_sector=medianas)
        r = pd.concat([r, fuera], ignore_index=True).astype({p: object for p in op.CALIDAD + ["compra"]})
    r = ac.marcar(r, ac.leer(), ac.precio_fijo(todas[2]))
    return (gr.medir(r, gr.fundamentos(todas, *gr.cargar())) if gr.disponible() else r), todas


def fotografiar(r):
    f = r.reindex(columns=_COLUMNAS_FOTO).copy()
    for c in (*op.CALIDAD, "compra", *gr.CLAVES):
        f[c] = pd.array([None if v is None or pd.isna(v) else bool(v) for v in f[c]], dtype="boolean")
    return f


def _si(v):
    """True, False o None si falta el dato: al leer la tabla, lo que falta puede llegar como None, NaN o NA."""
    return None if pd.isna(v) else bool(v)


def es_oportunidad(f):
    return not f["financiera"] and f["calidad"] >= 6 and _si(f["compra"]) is True and not f["comprada"]


def _nombre(prueba):
    return op.PRUEBAS[prueba][0] if prueba in op.PRUEBAS else gr.CRITERIOS[prueba]["nombre"]


def _cifra(f, g, prueba):
    """Cómo se movió la medida de una prueba, cuando se puede decir corto."""
    if prueba == "deuda" and pd.notna(f["deuda_anios"]) and pd.notna(g["deuda_anios"]) and np.isfinite(g["deuda_anios"]):
        return f" ({f['deuda_anios']:.1f} → {g['deuda_anios']:.1f} años de utilidad)".replace(".", ",")
    if prueba == "roe" and pd.notna(f["roe_medio"]) and pd.notna(g["roe_medio"]):
        return f" (promedio {f['roe_medio']:.0%} → {g['roe_medio']:.0%})".replace("%", " %")
    return ""


def _dolares(x):
    return f"US${x:,.2f}"


def _pruebas(f, g, claves):
    """Textos «Deja de cumplir…» y «Ahora cumple…», y las pruebas que cambiaron."""
    pierde = [c for c in claves if _si(f[c]) is True and _si(g[c]) is False]
    gana = [c for c in claves if _si(f[c]) is False and _si(g[c]) is True]
    textos = []
    for verbo, lista_ in (("Deja de cumplir", pierde), ("Ahora cumple", gana)):
        if lista_:
            textos.append(f"{verbo}: {', '.join(_nombre(c) + _cifra(f, g, c) for c in lista_)}.")
    return textos, pierde, gana


def comparar(antes, ahora, informes, propias, fecha):
    """Novedades que salen de comparar dos evaluaciones. `informes`: {cik: texto del informe nuevo}. De las empresas sin
    informe nuevo y que no son propias solo interesa si entran o salen de Oportunidades: lo demás es el vaivén del precio."""
    previas = {f["cik"]: f for f in antes.to_dict("records")}
    salida = []
    for g in ahora.to_dict("records"):
        f = previas.get(g["cik"])
        if f is None or not f["medibles"] or not g["medibles"]:
            continue
        propia, informe = g["ticker"] in propias, informes.get(g["cik"])
        base = {"fecha": fecha, "cik": g["cik"], "ticker": g["ticker"], "empresa": g["empresa"]}
        if g["comprada"] and not f["comprada"]:
            salida.append({**base, "tipo": "Oportunidades", "importancia": nv.ALTA, "titulo": "Otra empresa la está comprando",
                           "detalle": f"Acuerdo: {g['acuerdo']}. Su precio sigue a la oferta y deja de contar como oportunidad.",
                           "clave": f"compra-{g['cik']}-{fecha[:7]}"})
        era, es_hoy = es_oportunidad(f), es_oportunidad(g)
        if era != es_hoy and not g["comprada"] and not f["comprada"]:
            detalle = [f"Pruebas de Buffett: {f['calidad']} → {g['calidad']}." if f["calidad"] != g["calidad"] else
                       f"Pasa {g['calidad']} pruebas de Buffett."]
            if pd.notna(g["margen_seguridad"]):
                detalle.append(f"Cuesta {_dolares(g['precio'])} y su valor calculado es {_dolares(g['valor_accion'])}: margen de "
                               + f"seguridad de {g['margen_seguridad']:.0%}.".replace("%", " %"))
            detalle.append(f"Motivo: {informe}." if informe else "Motivo: el cambio de precio." if f["calidad"] == g["calidad"] else "")
            salida.append({**base, "tipo": "Oportunidades", "importancia": nv.ALTA if propia else nv.MEDIA,
                           "titulo": "Entra a Oportunidades" if es_hoy else "Sale de Oportunidades",
                           "detalle": " ".join(x for x in detalle if x),
                           "clave": f"oportunidad-{g['cik']}-{es_hoy}-{fecha[:7]}"})
        if not (informe or propia):
            continue
        # Sin informe nuevo, una prueba que va y vuelve con el precio se cuenta una vez al mes
        sello = fecha if informe else fecha[:7]
        for autor, claves, total_f, total_g in (
                ("Buffett", op.CALIDAD, f["calidad"], g["calidad"]),
                ("Graham", gr.CLAVES, f["graham"], g["graham"])):
            textos, pierde, gana = _pruebas(f, g, claves)
            if not textos:
                continue
            motivo = informe or "cambió " + " y ".join(dict.fromkeys(PRECIO.get(c, "un dato de la empresa") for c in pierde + gana))
            cosa = "pruebas" if autor == "Buffett" else "criterios"
            salida.append({**base, "tipo": "Buffett y Graham",
                           "importancia": nv.ALTA if propia and informe and pierde else nv.MEDIA if propia or informe else nv.BAJA,
                           "titulo": f"{autor}: de {int(total_f)} a {int(total_g)} {cosa}" if total_f != total_g else
                           f"{autor}: cambian {cosa}, sigue en {int(total_g)}",
                           "detalle": " ".join([*textos, f"Motivo: {motivo}."]),
                           "clave": f"{autor}-{g['cik']}-{'-'.join(pierde)}-{'-'.join(gana)}-{sello}"})
    return salida


def antes_y_despues(f, g):
    """Resumen de una empresa antes y después de su informe anual."""
    if g is None:
        return "No está entre las empresas que LongX mide (los fondos no se miden)."
    if not g["medibles"]:
        return "LongX todavía no puede medirla con las pruebas de Buffett."
    if f is None or not f["medibles"]:
        return f"Pasa {int(g['calidad'])} pruebas de Buffett."
    partes = []
    for nombre, c in (("Buffett", "calidad"), ("Graham", "graham")):
        if pd.notna(g[c]) and pd.notna(f[c]):
            partes.append(f"{nombre}: {int(f[c])} → {int(g[c])}" if f[c] != g[c] else f"{nombre}: sigue en {int(g[c])}")
    if pd.notna(f["valor_accion"]) and pd.notna(g["valor_accion"]):
        cambio = nv.cambio(g["valor_accion"], f["valor_accion"])
        partes.append(f"valor calculado: {_dolares(f['valor_accion'])} → {_dolares(g['valor_accion'])}"
                      if cambio is not None and abs(cambio) >= 0.005 else f"valor calculado: sigue en {_dolares(g['valor_accion'])}")
    return "; ".join(partes) + "."


# ------------------------------------------------------------------------------
# Precios y noticias de las empresas propias
# ------------------------------------------------------------------------------
def novedades_precio(cierres, empresas, propias, seguidas):
    """Movimientos fuertes de la última sesión y precios objetivo alcanzados. `seguidas` es lista.leer()."""
    salida = []
    for t in propias:
        if t not in cierres or t not in empresas:
            continue
        s = cierres[t].dropna()
        if len(s) < 2:
            continue
        fecha, precio, cambio = f"{s.index[-1]:%Y-%m-%d}", s.iloc[-1], s.iloc[-1] / s.iloc[-2] - 1
        base = {"fecha": fecha, **empresas[t], "tipo": "Precio"}
        if abs(cambio) >= MOVIMIENTO:
            salida.append({**base, "importancia": nv.ALTA,
                           "titulo": f"{'Subió' if cambio > 0 else 'Bajó'} {abs(cambio):.1%} en un día".replace(".", ",").replace("%", " %"),
                           "detalle": f"Cerró en {_dolares(precio)}; el cierre anterior fue {_dolares(s.iloc[-2])}.",
                           "clave": f"precio-{t}-{fecha}"})
        objetivo = (seguidas.get(t) or {}).get("precio_objetivo")
        if objetivo and precio <= objetivo < s.iloc[-2]:
            salida.append({**base, "importancia": nv.ALTA, "titulo": f"Llegó a tu precio objetivo de {_dolares(objetivo)}",
                           "detalle": f"Cerró en {_dolares(precio)}.", "clave": f"objetivo-{t}-{fecha}"})
    return salida


def titulares_en_espanol(empresas, aviso):
    """Titulares recientes de la prensa en español. Con pocas consultas de varias empresas: Google las limita."""
    nombres, filas = list(dict.fromkeys(an.nombre_corto(e["empresa"]) for e in empresas)), []
    for i in range(0, len(nombres), GRUPO_NOTICIAS):
        aviso(i, 2 * len(nombres), "prensa en español")
        if i:
            time.sleep(6)
        consulta = f"({' OR '.join(chr(34) + n + chr(34) for n in nombres[i:i + GRUPO_NOTICIAS])}) when:{DIAS_NOTICIAS}d"
        url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
            {"q": consulta, "hl": "es-419", "gl": "US", "ceid": "US:es-419"})
        for x in ET.fromstring(op._bajar(url, "Mozilla/5.0", intentos=1)).findall(".//item"):
            medio = x.findtext("source") or ""
            fecha = pd.to_datetime(x.findtext("pubDate"), utc=True, errors="coerce")
            if pd.notna(fecha) and str(x.findtext("link")).startswith("https://"):
                filas.append({"fecha": pd.Timestamp(fecha.tz_convert(an.NUEVA_YORK).date()), "medio": medio or "Google News",
                              "enlace": x.findtext("link"), "titular": re.sub(r"\s+", " ", x.findtext("title") or "")
                              .removesuffix(f" - {medio}").strip()})
    return pd.DataFrame(filas, columns=an.COLUMNAS_TITULARES)


def novedades_prensa(empresas, aviso):
    """Noticias de los últimos días: primero la prensa en español y, si no hay, la de Yahoo Finance en inglés."""
    avisos, salida = [], []
    try:
        espanol = titulares_en_espanol(empresas, aviso)
    except (OSError, ET.ParseError) as e:
        logging.info("Google News no disponible: %s", e)
        avisos.append("Google News limitó las consultas: las noticias de hoy vienen de Yahoo Finance, en inglés.")
        espanol = pd.DataFrame(columns=an.COLUMNAS_TITULARES)
    desde = pd.Timestamp.today().normalize() - pd.Timedelta(days=DIAS_NOTICIAS)
    for i, e in enumerate(empresas):
        aviso(len(empresas) + i, 2 * len(empresas), f"noticias de {e['empresa']}")
        partes, idioma = an.noticias([espanol], e["ticker"], e["empresa"]), ""
        if partes.empty:
            try:
                partes, idioma = an.noticias([an.titulares_yahoo(e["ticker"])], e["ticker"], e["empresa"]), " · en inglés"
            except Exception as error:
                logging.info("Noticias de %s no disponibles: %s", e["ticker"], error)
                continue
        for x in partes[partes["fecha"] >= desde].head(NOTICIAS_POR_EMPRESA).itertuples():
            salida.append({"fecha": f"{x.fecha:%Y-%m-%d}", **e, "tipo": "Noticia", "importancia": nv.BAJA, "titulo": x.titular,
                           "detalle": f"{x.medio}{idioma}", "enlace": x.enlace,
                           "clave": f"noticia-{e['ticker']}-{an._llano(x.titular)[:120]}"})
    return salida, avisos


# ------------------------------------------------------------------------------
# La revisión
# ------------------------------------------------------------------------------
def revisar(avisar=True):
    """Hace la revisión completa y devuelve su resumen. Lanza ValueError si todavía no se descargan los datos."""
    if not op.disponible():
        raise ValueError("Primero descarga los datos en Inversión → Empresas.")
    inicio, hoy, aviso, avisos = time.time(), pd.Timestamp.today().normalize(), _Avance(), []
    fecha, _sec.frenada = f"{hoy:%Y-%m-%d}", False
    aviso.nuevo("Leyendo los datos guardados")
    todos = grupos()
    primera = not FOTO.is_file()
    if primera:
        foto = fotografiar(evaluar(todos)[0])
    else:
        foto = pd.read_parquet(FOTO)
    propias = nv.propias()
    quien = {int(e.cik): {"ticker": e.ticker, "empresa": e.empresa} for g in reversed(todos) for e in g.empresas.itertuples()}
    de_ticker = {e["ticker"]: {"cik": c, **e} for c, e in quien.items()}
    candidatas = {f["ticker"] for f in foto.to_dict("records") if es_oportunidad(f)}
    faltan = [t for t in propias if t not in de_ticker]
    if faltan:   # empresas propias que no están entre las descargadas (los fondos tampoco: no presentan estos informes)
        try:
            registro = json.loads(_consultar_sec(lambda: op._bajar(op.TICKERS_SEC, op.AGENTE_SEC, intentos=1))).values()
            for x in registro:
                if x["ticker"] in faltan:
                    quien.setdefault(int(x["cik_str"]), {"ticker": x["ticker"], "empresa": x["title"].title()})
                    de_ticker.setdefault(x["ticker"], {"cik": int(x["cik_str"]), **quien[int(x["cik_str"])]})
        except OSError as e:
            avisos.append(f"No se pudo identificar a {', '.join(faltan)} en la SEC: {e}")
    cerca = [de_ticker[t] for t in dict.fromkeys([*propias, *sorted(candidatas)]) if t in de_ticker]

    # 1. Qué se presentó
    aviso.nuevo("Buscando documentos nuevos en la SEC")
    ultimo = nv.estado("indice_hasta")
    desde = f"{(pd.Timestamp(ultimo) - pd.Timedelta(days=DIAS_REPASO) if ultimo else hoy - pd.Timedelta(days=DIAS_PRIMERA)):%Y-%m-%d}"
    desde_propias = min(desde, f"{hoy - pd.Timedelta(days=DIAS_PRIMERA_PROPIAS):%Y-%m-%d}") if not ultimo else desde
    hechos_antes, pendientes = nv.documentos(desde_propias)
    nuevos = {(d["acceso"], d["cik"]): d for d in pendientes if d["cik"] in quien}
    indice_listo, hasta, detalles = False, ultimo, {}
    try:
        filas, dia = documentos_sec(set(quien), desde, hoy)
        nuevos |= {(d["acceso"], d["cik"]): d for d in filas if (d["acceso"], d["cik"]) not in hechos_antes}
        indice_listo, hasta = True, dia or ultimo
    except OSError as e:
        avisos.append(f"La lista de documentos de la SEC no respondió: {e}")
    for i, e in enumerate(cerca):
        aviso(i, len(cerca), e["empresa"])
        try:
            for d in presentaciones(e["cik"]):
                clave = (d["acceso"], d["cik"])
                detalles[clave] = d
                if d["fecha"] >= desde_propias and d["forma"] in FORMAS_PROPIAS and clave not in hechos_antes:
                    nuevos[clave] = d
        except Frenada:
            break
        except (OSError, KeyError, ValueError) as error:
            logging.info("Documentos de %s sin revisar: %s", e["empresa"], error)

    # 2. Informes con cifras
    aviso.nuevo("Actualizando estados financieros y balances")
    con_cifras, textos, trimestres = {}, [], nv.trimestres()
    for d in nuevos.values():
        if d["forma"] in INFORMES:
            con_cifras.setdefault(d["cik"], []).append(d)
    sin_trimestre = [e["cik"] for e in cerca if e["cik"] not in trimestres.index and e["cik"] not in con_cifras]
    balances = pd.read_parquet(gr.BALANCES) if gr.disponible() else None
    informes, medidos, listos, esperan = {}, set(), [], []
    trabajo = [*sorted(con_cifras, key=lambda c: quien[c]["ticker"] not in propias), *sin_trimestre]   # las propias primero
    for i, cik in enumerate(trabajo):
        aviso(i, len(trabajo), quien[cik]["empresa"])
        docs = con_cifras.get(cik, [])
        try:
            hechos = _consultar_sec(lambda: op._hechos(cik, intentos=1))
        except Frenada:
            esperan += [d for c in trabajo[i:] for d in con_cifras.get(c, [])]
            break
        except (OSError, ValueError) as error:
            if getattr(error, "code", None) != 404:   # 404: la empresa no publica sus cifras como datos
                esperan += docs
                logging.info("Cifras de %s sin actualizar: %s", quien[cik]["empresa"], error)
                continue
            hechos = {}
        nv.guardar_trimestre(cik, op.trimestre(hechos))
        if not docs:
            continue
        presentes = {x.get("accn") for t in hechos.get("facts", {}).values() for c in t.values() for u in c["units"].values() for x in u}
        for d in docs:
            # Las correcciones muchas veces no traen cifras: no se esperan
            llego = d["acceso"] in presentes or d["forma"].endswith("/A") or not hechos
            vencio = (hoy - pd.Timestamp(d["fecha"])).days > DIAS_PENDIENTE
            (listos if llego or vencio else esperan).append(d)
        if hechos:
            for g in todos:
                e = g.empresas[g.empresas["cik"] == cik]
                if len(e):
                    tabla = op._tabla_empresa(next(e.itertuples()), hechos)
                    poner_estados(g, cik, tabla, tabla.attrs.pop("ultimos_12_meses", (None, None)))
                    medidos.add(cik)
            if balances is not None:
                balances = poner_balance(cik, hechos, balances)
            mejor = max(docs, key=lambda d: (d["forma"].startswith("10-K"), d["fecha"]))
            informes[cik] = f"su {INFORMES[mejor['forma']]} del {pd.Timestamp(mejor['fecha']):%d-%m-%Y}"
    trimestres = nv.trimestres()

    # 3. Integrantes de los índices y empresas nuevas
    aviso.nuevo("Revisando los índices y las empresas nuevas")
    salidas = []

    def buscar_estados(e):
        try:
            hechos = _consultar_sec(lambda: op._hechos(int(e.cik), intentos=1))
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
            hechos = {}   # todavía no publica sus cifras como datos
        tabla = op._tabla_empresa(e, hechos)
        return tabla, tabla.attrs.pop("ultimos_12_meses", (None, None))

    integrantes_listos = False
    for g in todos:
        if g.nombre == ix.OTRAS:
            continue
        previo = tablas(g)
        try:
            universo = op.universo() if g.nombre == ix.SP500 else ix.universo(g.nombre)
            entran, salen = poner_integrantes(g, universo, buscar_estados)
        except (OSError, ValueError, KeyError) as error:
            g.empresas, g.anual, g.cierres, g.splits = previo
            avisos.append(f"Integrantes de {g.nombre} sin revisar: {error}")
            continue
        integrantes_listos = integrantes_listos or g.nombre == ix.SP500
        for cik in entran:
            e = g.empresas[g.empresas["cik"] == cik].iloc[0]
            quien[cik] = {"ticker": e["ticker"], "empresa": e["empresa"]}
            textos.append((cik, f"Entra al {g.nombre}"))
        if salen is not None:
            salidas.append(salen)
            textos += [(int(c), f"Sale del {g.nombre}") for c in salen[0]["cik"]]
    otras = next((g for g in todos if g.nombre == ix.OTRAS), None)
    cotizadas, agregadas = None, []
    if otras is not None:
        for salen in salidas:   # las que salen de un índice se siguen midiendo entre las otras cotizadas
            for e in salen[0].itertuples():
                if not any((g.empresas["cik"] == e.cik).any() for g in todos):
                    _sumar(otras, (salen[0][salen[0]["cik"] == e.cik], salen[1][salen[1]["cik"] == e.cik],
                                   salen[2].loc[:, salen[2].columns == e.ticker], salen[3][salen[3]["ticker"] == e.ticker]))
        try:
            cotizadas = ex.cotizadas()
            agregadas = _empresas_nuevas(todos, otras, cotizadas, aviso)
        except Exception as error:
            avisos.append(f"Empresas nuevas en la bolsa sin revisar: {error}")

    # 4. Precios
    aviso.nuevo("Actualizando precios")
    completos, mas = actualizar_cierres(todos, aviso)
    avisos += mas
    urgentes = completos | {quien[c]["ticker"] for c in medidos}
    actualizar_capitalizacion(todos, urgentes, cotizadas, aviso, hoy.day_of_year)
    al_dia = indice_listo and not _sec.frenada and not mas
    for g in todos:
        if al_dia and (g.nombre == ix.OTRAS or integrantes_listos):
            g.empresas["actualizado"] = fecha
        guardar(g)
    if balances is not None and medidos:
        def escribir():
            with reemplazo(gr.BALANCES) as (temporal,):
                balances.to_parquet(temporal)
        _con_paciencia(escribir)
    if gr.disponible():
        try:
            _dividendos(todos, aviso)
        except Exception as error:
            avisos.append(f"Dividendos sin renovar: {error}")

    # 5. Acuerdos de compra
    aviso.nuevo("Revisando acuerdos de compra")
    if not ac.al_dia() and not _sec.frenada:
        _, todas = ix.reunir(tablas(todos[0]), [(g.nombre, tablas(g)) for g in todos[1:]])
        try:
            ac.actualizar(todas[0], todas[2], progreso=aviso)
        except (OSError, ValueError) as error:
            avisos.append(f"Acuerdos de compra sin revisar: {error}")

    # 6. Qué cambió
    aviso.nuevo("Comparando con la revisión anterior")
    r, todas = evaluar(todos)
    ahora = fotografiar(r)
    antes_de, despues_de = ({f["cik"]: f for f in x.to_dict("records")} for x in (foto, ahora))
    salida = comparar(foto, ahora, informes, propias, fecha)
    for cik, texto in textos:
        salida.append({"fecha": fecha, "cik": cik, **quien[cik], "tipo": "Bolsa", "titulo": texto,
                       "importancia": nv.ALTA if quien[cik]["ticker"] in propias else nv.BAJA,
                       "clave": f"indice-{cik}-{texto}-{fecha[:7]}"})
    for d in [*listos, *esperan]:
        cik, e = d["cik"], quien[d["cik"]]
        propia, f, g = e["ticker"] in propias, antes_de.get(cik), despues_de.get(cik)
        trimestral, importancia = d["forma"].startswith("10-Q"), nv.MEDIA if propia else nv.BAJA
        titulo, detalle = f"Presentó su {INFORMES[d['forma']]}", ""
        if d in esperan:
            detalle = "Sus cifras todavía no están en la base de datos de la SEC. LongX las buscará en la próxima revisión."
        elif trimestral and cik in trimestres.index:
            t = trimestres.loc[cik]
            senales = nv.alertas(t, bool(f and f["financiera"]))
            detalle = nv.frase_trimestre(t)
            if senales:
                titulo += f": {', '.join(senales)}"
                importancia = nv.ALTA if propia else nv.MEDIA
        elif not trimestral:
            detalle = antes_y_despues(f, g)
            if g is None:
                importancia = nv.BAJA
        salida.append({"fecha": d["fecha"], "cik": cik, **e, "tipo": "Informe", "importancia": importancia, "titulo": titulo,
                       "detalle": detalle, "enlace": enlace(detalles.get((d["acceso"], cik), d)), "clave": f"sec-{d['acceso']}-{cik}"})

    # 7. Hechos relevantes
    aviso.nuevo("Leyendo los hechos relevantes")
    sueltos = [d for d in nuevos.values() if d["forma"] not in INFORMES]
    con_puntos = [d for d in sueltos if d["forma"].startswith("8-K") and (d["acceso"], d["cik"]) not in detalles]
    por_leer = list(dict.fromkeys(d["cik"] for d in con_puntos))
    for i, cik in enumerate(por_leer[:MAX_HECHOS]):
        aviso(i, len(por_leer), quien[cik]["empresa"])
        try:
            detalles |= {(d["acceso"], d["cik"]): d for d in presentaciones(cik)}
        except Frenada:
            break
        except (OSError, KeyError, ValueError) as error:
            logging.info("Hechos relevantes de %s sin leer: %s", quien[cik]["empresa"], error)
    for d in sueltos:
        completo = detalles.get((d["acceso"], d["cik"]))
        vencio = (hoy - pd.Timestamp(d["fecha"])).days > DIAS_PENDIENTE
        if completo is None and d["forma"].startswith("8-K") and not vencio:
            esperan.append(d)
            continue
        e = quien[d["cik"]]
        salida.append(novedad_documento(completo or d, e, e["ticker"] in propias, (completo or {}).get("puntos", "")))
        listos.append(d)
    salida += novedades_precio(todas[2], de_ticker, propias, lista.leer())
    agregadas_total = nv.agregar(salida)
    nv.guardar_documentos(listos, pendiente=False)
    nv.guardar_documentos(esperan, pendiente=True)
    with reemplazo(FOTO) as (temporal,):
        ahora.to_parquet(temporal)
    nv.guardar_estado(indice_hasta=hasta)

    # 8. Prensa
    aviso.nuevo("Buscando noticias")
    oportunidades = {f["ticker"] for f in ahora.to_dict("records") if es_oportunidad(f)}
    con_prensa = [de_ticker[t] for t in dict.fromkeys([*propias, *sorted(oportunidades)]) if t in de_ticker]
    prensa, mas = novedades_prensa(con_prensa, aviso)
    agregadas_total += nv.agregar(prensa)
    avisos += mas
    nv.limpiar()
    if _sec.frenada:
        avisos.append("La SEC pidió una pausa: lo que faltó se retoma en la próxima revisión.")
    resumen = {"termino": dt.datetime.now().isoformat(timespec="seconds"), "minutos": round((time.time() - inicio) / 60, 1),
               "sec_hasta": hasta, "informes": len(informes), "documentos": len(listos), "pendientes": len(esperan),
               "novedades": agregadas_total, "agregadas": agregadas, "cierre": f"{todas[2].index[-1]:%Y-%m-%d}", "avisos": avisos}
    nv.guardar_estado(resumen=resumen)
    semana = nv.leer(7)
    semana = semana[semana["ticker"].isin(propias) & (semana["importancia"] == nv.ALTA)]
    INICIO.write_text(json.dumps({"fecha": resumen["termino"], "novedades": [
        {"fecha": f"{x.fecha:%Y-%m-%d}", "empresa": x.empresa, "titulo": x.titulo} for x in semana.itertuples()]},
        ensure_ascii=False), encoding="utf-8")
    if avisar:
        _avisar(propias)
    return resumen


def _empresas_nuevas(todos, otras, cotizadas, aviso):
    """Suma a «Otras cotizadas» las que superaron el tamaño mínimo o salieron a la bolsa desde la última descarga."""
    tickers, ciks = ({x for g in todos for x in g.empresas[c]} for c in ("ticker", "cik"))
    registro = {}
    for x in json.loads(_consultar_sec(lambda: op._bajar(op.TICKERS_SEC, op.AGENTE_SEC, intentos=1))).values():
        registro.setdefault(x["ticker"], int(x["cik_str"]))
    nuevas, vistos = [], set(ciks)
    for t in registro:   # en el orden de la SEC: de una empresa con varias acciones queda la principal
        if t in cotizadas.index and t not in tickers and registro[t] not in vistos:
            vistos.add(registro[t])
            nuevas.append(t)
    agregadas = []
    for i, t in enumerate(nuevas[:MAX_NUEVAS]):
        aviso(i, len(nuevas[:MAX_NUEVAS]), t)
        try:
            dato = _consultar_sec(lambda: op.fuera_del_indice(t))
        except Frenada:
            break
        except Exception as error:
            logging.info("%s no se pudo agregar: %s", t, error)
            continue
        if dato["datos"] is not None:
            _sumar(otras, dato["datos"])
            agregadas.append(t)
    return agregadas


def _dividendos(todos, aviso):
    """Renueva las rachas de dividendos una vez al mes y busca las de las empresas nuevas."""
    tickers = sorted({t for g in todos for t in g.empresas["ticker"]})
    if time.time() - gr.DIVIDENDOS.stat().st_mtime > gr.DIAS * 86400:
        gr.actualizar_dividendos(tickers, aviso)
        return
    guardados = pd.read_parquet(gr.DIVIDENDOS)
    medibles = {t for g in todos for t in g.cierres.columns}
    faltan = [t for t in tickers if t in medibles and t not in set(guardados["ticker"])]
    vistos = nv.estado("sin_dividendos", [])   # Yahoo no devuelve algunas: no se piden todos los días
    faltan = [t for t in faltan if t not in vistos]
    if faltan:
        nuevos = gr.bajar_dividendos(faltan)
        nv.guardar_estado(sin_dividendos=sorted({*vistos, *(set(faltan) - set(nuevos["ticker"]))}))
        if len(nuevos):
            antes = gr.DIVIDENDOS.stat()
            with reemplazo(gr.DIVIDENDOS) as (temporal,):
                pd.concat([guardados, nuevos], ignore_index=True).to_parquet(temporal)
            os.utime(gr.DIVIDENDOS, (antes.st_atime, antes.st_mtime + 1))   # la renovación mensual cuenta desde la completa


def _avisar(propias):
    """Un solo aviso de Windows con lo importante de las empresas propias."""
    t = nv.por_avisar(set(propias))
    if t.empty:
        return
    renglones = [f"{x.ticker}: {x.titulo}" for x in t.itertuples()]
    titulo = f"LongX: {len(t)} novedad{'es' * (len(t) > 1)} importante{'s' * (len(t) > 1)} en tus empresas"
    if tw.notificar(titulo, renglones[:3] + ([f"y {len(renglones) - 3} más"] if len(renglones) > 3 else [])):
        nv.marcar_avisadas(t["id"])


def _esperar_red(minutos=5):
    """Al encender el equipo, la tarea puede partir antes que la conexión."""
    for _ in range(minutos * 6):
        try:
            socket.create_connection(("www.sec.gov", 443), timeout=10).close()
            return
        except OSError:
            time.sleep(10)
    raise OSError("No hay conexión a internet.")


def main():
    p = argparse.ArgumentParser(description="Revisión diaria de las empresas.")
    p.add_argument("--programar", metavar="HH:MM", help="deja la revisión programada todos los días a esa hora en Windows")
    p.add_argument("--quitar", action="store_true", help="quita la tarea programada")
    p.add_argument("--sin-aviso", action="store_true", help="no muestra la notificación de Windows")
    a = p.parse_args()
    if a.programar or a.quitar:
        tw.programar(a.programar) if a.programar else tw.quitar()
        print(f"Revisión programada todos los días a las {a.programar}." if a.programar else "Tarea quitada.")
        return 0
    nv.CARPETA.mkdir(parents=True, exist_ok=True)
    if REGISTRO.is_file() and REGISTRO.stat().st_size > 500_000:
        REGISTRO.write_text(REGISTRO.read_text(encoding="utf-8", errors="replace")[-100_000:], encoding="utf-8")
    salidas = [logging.FileHandler(REGISTRO, encoding="utf-8")]
    if sys.stdout is None:   # pythonw no tiene consola, y algunas bibliotecas escriben en ella
        sys.stdout = sys.stderr = REGISTRO.open("a", encoding="utf-8")
    else:
        salidas.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%d-%m-%Y %H:%M:%S", handlers=salidas)
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    warnings.filterwarnings("ignore", "invalid value encountered", RuntimeWarning)   # medidas con datos vacíos
    with candado() as libre:
        if not libre:
            logging.info("Ya hay una revisión en curso.")
            return 0
        AVANCE.unlink(missing_ok=True)
        try:
            _esperar_red()
            resumen = revisar(avisar=not a.sin_aviso)
        except Exception as error:
            logging.exception("La revisión no terminó")
            nv.guardar_estado(falla={"fecha": dt.datetime.now().isoformat(timespec="seconds"), "motivo": str(error)[:300]})
            return 1
        nv.guardar_estado(falla=None)
    logging.info("Lista en %s minutos: %d informes, %d novedades y %d documentos pendientes.", resumen["minutos"],
                 resumen["informes"], resumen["novedades"], resumen["pendientes"])
    for x in resumen["avisos"]:
        logging.info("Aviso: %s", x)
    return 0


if __name__ == "__main__":
    sys.exit(main())
