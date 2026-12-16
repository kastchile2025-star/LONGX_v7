"""Listas y copias de datos del S&P MidCap 400 y S&P SmallCap 600."""
import io
import json

import pandas as pd

import empresas_extra as ex
import oportunidades as op

SP500 = "S&P 500"
OTRAS = "Otras cotizadas"
INDICES = {
    "S&P MidCap 400": ("sp400", 400, ex.LISTAS_GICS[0]),
    "S&P SmallCap 600": ("sp600", 600, ex.LISTAS_GICS[1]),
}
ARCHIVOS = ("empresas", "anual", "cierres", "splits")


def universo(indice):
    _, integrantes, url = INDICES[indice]
    tablas = pd.read_html(io.StringIO(op._bajar(url, op.AGENTE_WEB).decode("utf-8")))
    columnas = {"Symbol": "ticker", "Security": "empresa", "GICS Sector": "sector", "GICS Sub-Industry": "industria"}
    tabla = next((t for t in tablas if columnas.keys() <= set(t.columns)), None)
    if tabla is None:
        raise ValueError(f"No se pudo leer la lista de {indice}.")
    empresas = tabla[list(columnas)].rename(columns=columnas)
    empresas["ticker"] = empresas["ticker"].str.strip().str.replace(".", "-", regex=False)
    if "CIK" in tabla:
        empresas["cik"] = pd.to_numeric(tabla["CIK"], errors="coerce")
    else:
        registro = json.loads(op._bajar(op.TICKERS_SEC, op.AGENTE_SEC))
        empresas["cik"] = empresas["ticker"].map({x["ticker"].replace(".", "-"): x["cik_str"] for x in registro.values()})
    empresas = empresas.dropna(subset=["ticker", "cik"]).drop_duplicates("cik").drop_duplicates("ticker")
    if len(empresas) < 0.9 * integrantes:
        raise ValueError(f"Solo se identificaron {len(empresas)} integrantes de {indice}. Se conserva la copia anterior.")
    return empresas.astype({"cik": int})


def _archivos(indice):
    carpeta = op.CARPETA / INDICES[indice][0]
    return tuple(carpeta / f"{n}.parquet" for n in ARCHIVOS)


def marca(indice):
    archivos = _archivos(indice)
    return tuple(a.stat().st_mtime_ns for a in archivos) if all(a.is_file() for a in archivos) else None


def marcas():
    return tuple((indice, sello) for indice in INDICES if (sello := marca(indice)) is not None)


def actualizar(indice, progreso=None):
    return op.actualizar(progreso, obtener_universo=lambda: universo(indice), carpeta=_archivos(indice)[0].parent)


def cargar(indice):
    return tuple(pd.read_parquet(a) for a in _archivos(indice))


def reunir(indice_base, fuentes):
    """Devuelve los datos fuera del S&P 500 y los totales, dando prioridad al primer grupo de cada emisor."""
    empresas_base = indice_base[0]
    tickers, ciks = set(empresas_base["ticker"]), set(empresas_base["cik"])
    grupos = []
    for indice, (empresas, anual, cierres, splits) in fuentes:
        fuera = empresas[~empresas["cik"].isin(ciks) & ~empresas["ticker"].isin(tickers)]
        fuera = fuera.drop_duplicates("cik").drop_duplicates("ticker").assign(indice=indice)
        if fuera.empty:
            continue
        tickers.update(fuera["ticker"])
        ciks.update(fuera["cik"])
        grupos.append((fuera, anual[anual["cik"].isin(fuera["cik"])], cierres.loc[:, cierres.columns.isin(fuera["ticker"])],
                       splits[splits["ticker"].isin(fuera["ticker"])]))
    if not grupos:
        return None, indice_base
    otras = _concatenar(grupos)
    return otras, _concatenar((indice_base, otras))


def _concatenar(grupos):
    return tuple(pd.concat(tablas, axis=eje, ignore_index=eje == 0, sort=eje == 1)
                 for tablas, eje in zip(zip(*grupos), (0, 0, 1, 0)))
