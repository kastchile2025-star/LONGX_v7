"""
Empresas de NYSE y Nasdaq que no están en el S&P 500, para medirlas con las mismas pruebas de oportunidades.py.

    .venv\\Scripts\\python.exe empresas_extra.py      # descarga o renueva los datos (unos 15 minutos)

Entran las que valen más de MINIMO según el buscador de Yahoo Finance. Los datos quedan en datos/oportunidades/otras/,
separados de los del S&P 500: la estrategia y las medianas de cada sector siguen saliendo solo del índice.
"""
import datetime as dt
import io
import json
import threading
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd

import oportunidades as op
from archivos import reemplazo
from datos_yahoo import yf

MINIMO = 1e9   # valor de mercado en dólares
BOLSAS = ("NMS", "NGM", "NCM", "NYQ", "ASE")   # Nasdaq (tres segmentos), NYSE y NYSE American
PAGINA = 250
LOTE = 150     # tickers por consulta de precios
RITMO = 0.35   # segundos entre empresas: la SEC frena las descargas largas aunque respeten su máximo de 10 por segundo
FRENOS = 12    # respuestas 403 o 429 con que se detiene la descarga
VIGENCIA = 3   # días que sirve lo que alcanzó a bajar una descarga interrumpida
# Los índices de empresas medianas y pequeñas de S&P dan el sector GICS, el mismo que usa el S&P 500
LISTAS_GICS = ("https://en.wikipedia.org/wiki/List_of_S%26P_400_companies",
               "https://en.wikipedia.org/wiki/List_of_S%26P_600_companies")


def _archivos():
    return {n: op.CARPETA / "otras" / f"{n}.parquet" for n in ("empresas", "anual", "cierres", "splits")}


def _reintentar(consulta, intentos=3):
    for i in range(intentos):
        try:
            return consulta()
        except Exception:
            if i == intentos - 1:
                raise
            time.sleep(5 * (i + 1))


def _buscar(*filtros):
    """Todas las respuestas del buscador de Yahoo para las acciones de BOLSAS que valen más de MINIMO."""
    q = yf.EquityQuery
    consulta = q("and", [q("eq", ["region", "us"]), q("is-in", ["exchange", *BOLSAS]), q("gt", ["intradaymarketcap", MINIMO]),
                         *(q("eq", list(f)) for f in filtros)])
    filas = []
    while True:
        r = _reintentar(lambda: yf.screen(consulta, size=PAGINA, offset=len(filas), sortField="intradaymarketcap", sortAsc=False))
        filas += r["quotes"]
        if len(r["quotes"]) < PAGINA:
            return [x for x in filas if x.get("quoteType") == "EQUITY" and x.get("currency") == "USD"]


def cotizadas():
    """ticker (índice), empresa, precio, cap y desde (primer día en bolsa) de las acciones que valen más de MINIMO."""
    t = pd.DataFrame([{"ticker": x["symbol"], "empresa": x.get("longName") or x.get("shortName") or x["symbol"],
                       "precio": x.get("regularMarketPrice"), "cap": x.get("marketCap"),
                       "hora": x.get("regularMarketTime")} for x in _buscar()])
    if t.empty:
        raise ValueError("El buscador de Yahoo Finance no devolvió empresas.")
    return t.dropna(subset=["precio", "cap"]).drop_duplicates("ticker").set_index("ticker")


def _clasificacion(progreso):
    """{ticker: (sector GICS, industria)}: de las listas de S&P y, para las demás, del buscador de Yahoo."""
    industrias = yf.EquityQuery("eq", ["region", "us"]).valid_values["industry"]
    pares = [(s, i) for s, lista in industrias.items() for i in sorted(lista)]
    clases = {}
    with ThreadPoolExecutor(max_workers=4) as grupo:
        tareas = {grupo.submit(_buscar, ("sector", s), ("industry", i)): (s, i) for s, i in pares}
        for n, t in enumerate(as_completed(tareas)):
            s, i = tareas[t]
            progreso(n, len(pares), f"Industria {i}")
            for x in t.result():
                clases[x["symbol"]] = (op.SECTORES_YAHOO.get(s, s), op.INDUSTRIAS_YAHOO.get(i, i))
    for url in LISTAS_GICS:
        try:
            tablas = pd.read_html(io.StringIO(op._bajar(url, op.AGENTE_WEB).decode("utf-8")))
            t = next(x for x in tablas if {"Symbol", "GICS Sector", "GICS Sub-Industry"} <= set(x.columns))
            clases.update({s.replace(".", "-"): (a, b) for s, a, b in
                           zip(t["Symbol"], t["GICS Sector"], t["GICS Sub-Industry"])})
        except (OSError, ValueError, StopIteration):
            pass   # queda la clasificación de Yahoo
    return clases


def universo(progreso=lambda i, n, t: None):
    """ticker, empresa, sector, industria, cik, cap_yahoo y cap_precio de las empresas que no están en el S&P 500. De las que
    tienen varias acciones en bolsa queda la que la SEC pone primero."""
    t = cotizadas()
    registro = {}
    for orden, x in enumerate(json.loads(op._bajar(op.TICKERS_SEC, op.AGENTE_SEC)).values()):
        registro.setdefault(x["ticker"], (orden, int(x["cik_str"])))
    t = t[t.index.isin(registro)].assign(orden=lambda x: [registro[k][0] for k in x.index],
                                         cik=lambda x: [registro[k][1] for k in x.index])
    t = t[~t["cik"].isin(op.universo()["cik"])].sort_values("orden").drop_duplicates("cik")
    clases = _clasificacion(progreso)
    t["sector"] = [clases.get(k, ("Sin clasificar", ""))[0] for k in t.index]
    t["industria"] = [clases.get(k, ("", "Sin clasificar"))[1] for k in t.index]
    t = t.rename(columns={"cap": "cap_yahoo", "precio": "cap_precio"}).sort_values("cap_yahoo", ascending=False)
    return t.reset_index()[["ticker", "empresa", "sector", "industria", "cik", "cap_yahoo", "cap_precio"]]


class Frenada(ValueError):
    """La SEC está limitando las consultas: hay que esperar, no insistir."""


def _parcial():
    """(estados por cik, motivo por cik) de una descarga interrumpida hace poco."""
    anual, motivos = (op.CARPETA / "otras" / f"parcial_{n}.parquet" for n in ("anual", "motivos"))
    if not (anual.exists() and motivos.exists()) or time.time() - anual.stat().st_mtime > VIGENCIA * 24 * 3600:
        return {}, {}
    m = pd.read_parquet(motivos)
    return dict(tuple(pd.read_parquet(anual).groupby("cik"))), dict(zip(m["cik"], m["motivo"]))


def _guardar_parcial(tablas, motivos):
    if not tablas:
        return
    carpeta = op.CARPETA / "otras"
    with reemplazo(carpeta / "parcial_anual.parquet", carpeta / "parcial_motivos.parquet") as (anual, texto):
        pd.concat(tablas.values(), ignore_index=True).to_parquet(anual)
        pd.DataFrame({"cik": list(motivos), "motivo": list(motivos.values())}).astype({"cik": "int64", "motivo": str}).to_parquet(texto)


def _estados(empresas, progreso):
    """(estados por cik, motivo por cik de las que no tienen, errores). Guarda lo avanzado y lanza Frenada si la SEC limita."""
    tablas, motivos = _parcial()
    errores, frenos = {}, []
    turno, ultimo = threading.Lock(), [0.0]

    def bajar(e):
        if len(frenos) >= FRENOS:
            raise Frenada
        with turno:
            time.sleep(max(0.0, ultimo[0] + RITMO - time.monotonic()))
            ultimo[0] = time.monotonic()
        try:
            return op._tabla_empresa(e)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return pd.DataFrame()   # la SEC no tiene sus datos: no es una falla de la descarga
            if error.code in (403, 429):
                frenos.append(e.ticker)
            raise

    faltan = [e for e in empresas if e.cik not in tablas and e.cik not in motivos]
    with ThreadPoolExecutor(max_workers=4) as grupo:
        tareas = {grupo.submit(bajar, e): e for e in faltan}
        for i, t in enumerate(as_completed(tareas)):
            e = tareas[t]
            progreso(i, len(tareas), f"Estados financieros de {e.empresa}")
            try:
                tabla = t.result()
            except Frenada:
                continue
            except Exception as error:
                errores[e.cik] = f"{e.ticker}: {error}"
                continue
            if tabla.empty:
                motivos[e.cik] = tabla.attrs.get("motivo") or "La SEC no tiene sus estados financieros en formato de datos."
            else:
                tabla.attrs.clear()
                tablas[e.cik] = tabla.assign(cik=e.cik)
    _guardar_parcial(tablas, motivos)
    if len(frenos) >= FRENOS:
        raise Frenada(f"La SEC está limitando las consultas. Se alcanzaron a bajar {len(tablas) + len(motivos)} de "
                      f"{len(empresas)} empresas y quedaron guardadas: espera al menos 15 minutos y vuelve a intentarlo para "
                      "continuar desde ahí.")
    return tablas, motivos, errores


def _precios(tickers, progreso):
    inicio = dt.date.today() - dt.timedelta(days=round(365.25 * (op.ANIOS + 2)))
    cierres, splits = [], []
    for i in range(0, len(tickers), LOTE):
        progreso(i, len(tickers), "Precios de Yahoo Finance")
        try:
            c, s = _reintentar(lambda: op._precios(tickers[i:i + LOTE], inicio))
        except Exception:
            continue   # el total de empresas sin precio se revisa al final
        cierres.append(c)
        splits.append(s)
    if not cierres:
        raise ValueError("Yahoo Finance no devolvió precios.")
    return pd.concat(cierres, axis=1).sort_index(), pd.concat(splits, ignore_index=True)


def actualizar(progreso=None):
    """Descarga todo y devuelve la lista de errores. Como en op.actualizar(), si una empresa falla quedan sus datos
    anteriores, y si fallan demasiadas lanza ValueError sin tocar la copia. Si se corta, la próxima vez sigue desde ahí."""
    aviso = progreso or (lambda i, n, t: None)
    aviso(0, 1, "Lista de empresas")
    empresas = universo(aviso)
    por_bajar = [e for e in empresas.itertuples() if e.sector not in op.SECTORES_EXCLUIDOS]
    tablas, motivos, fallas = _estados(por_bajar, aviso)
    if not tablas or len(fallas) > op.FALLAS_MAX * len(por_bajar):
        raise ValueError(f"La SEC no respondió para {len(fallas)} de {len(por_bajar)} empresas ({next(iter(fallas.values()), '')}). "
                         "Se conserva la copia anterior.")
    guardadas = dict(tuple(cargar()[1].groupby("cik"))) if disponible() else {}
    errores = []
    for cik, texto in fallas.items():
        if cik in guardadas:
            tablas[cik] = guardadas[cik]
            texto += " (se conservan sus datos anteriores)"
        else:
            motivos[cik] = "La SEC no respondió en la última descarga."
        errores.append(texto)
    vigentes = set(empresas["cik"])   # una descarga parcial puede traer alguna que ya salió de la lista
    tablas = [t for cik, t in tablas.items() if cik in vigentes]
    empresas["motivo"] = empresas["cik"].map(motivos).fillna("")
    # Con menos de 5 años no hay pruebas: su precio se consulta al abrir la ficha
    medibles = {t["cik"].iloc[0] for t in tablas if len(t) >= 5}
    tickers = empresas.loc[empresas["cik"].isin(medibles), "ticker"].tolist()
    cierres, splits = _precios(tickers, aviso)
    sin_precio = sorted(set(tickers) - set(cierres.columns))
    if len(sin_precio) > op.FALLAS_MAX * len(tickers):
        raise ValueError(f"Yahoo Finance no devolvió precios para {len(sin_precio)} de {len(tickers)} empresas. "
                         "Se conserva la copia anterior.")
    if sin_precio:
        errores.append("Sin precios en Yahoo: " + ", ".join(sin_precio))
    finales = {"empresas": empresas.assign(actualizado=f"{dt.date.today()}"), "anual": pd.concat(tablas, ignore_index=True),
               "cierres": cierres, "splits": splits}
    archivos = _archivos()
    with reemplazo(*(archivos[n] for n in finales)) as temporales:
        for tabla, temporal in zip(finales.values(), temporales):
            tabla.to_parquet(temporal)
    for a in (op.CARPETA / "otras").glob("parcial_*.parquet"):
        a.unlink()
    return errores


def disponible():
    return all(a.exists() for a in _archivos().values())


def marca():
    """Cambia cuando se renuevan los datos; None si no se han descargado."""
    return _archivos()["anual"].stat().st_mtime if disponible() else None


def cargar():
    """(empresas, anual, cierres, splits) guardados por actualizar()."""
    return tuple(pd.read_parquet(a) for a in _archivos().values())


def precios(empresas, cierres, hoy=None):
    """Precio de cada empresa. `hoy` es cotizadas(); sin él, o si una empresa dividió o emitió acciones desde la copia, queda
    el precio guardado, que corresponde a las acciones guardadas."""
    ultimo = empresas.set_index("ticker")["cap_precio"].astype(float)
    ultimo.update(cierres.ffill().iloc[-1].dropna())
    if hoy is not None:
        antes = empresas.set_index("ticker").eval("cap_yahoo / cap_precio")
        acciones = (hoy["cap"] / hoy["precio"]).reindex(antes.index)
        ultimo.update(hoy["precio"].reindex(antes.index)[(acciones / antes - 1).abs() < 0.2])
    return ultimo


if __name__ == "__main__":
    inicio = time.time()
    avisos = actualizar(lambda i, n, t: print(f"[{i + 1}/{n}] {t}", flush=True))
    print(f"\nListo en {(time.time() - inicio) / 60:.0f} minutos. Datos en {op.CARPETA / 'otras'}.")
    for a in avisos:
        print("  Aviso ·", a)
