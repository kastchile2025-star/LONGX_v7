"""Las pruebas de Buffett aplicadas a las posiciones del portafolio."""

from concurrent.futures import ThreadPoolExecutor
import time

import pandas as pd
import streamlit as st

import empresas_extra as ex
import indices_empresas as ix
import oportunidades as op

AYUDA = ("Cuántas de las 7 pruebas de calidad del libro pasa la empresa (4 en bancos y aseguradoras), con las mismas reglas de "
         "Empresas → Oportunidades. Mide el negocio, no si el precio conviene. No aplica a fondos.")
DIA = 24 * 3600


@st.cache_data(max_entries=2, show_spinner="Aplicando las pruebas de Buffett…")
def medianas(marca):
    """{sector: margen neto mediano} de las empresas del S&P 500. `marca` cambia cuando se actualizan los datos."""
    datos = op.cargar()
    r = op.evaluar(datos, (datos[2].ffill().iloc[-1], datos[3].iloc[:0]), 0.10)
    return r.dropna(subset="margen_sector").groupby("sector")["margen_sector"].first().to_dict()


@st.cache_data(max_entries=2, show_spinner=False)
def _datos(marca):
    return op.cargar()


@st.cache_resource(max_entries=1, show_spinner=False)
def fuentes_fuera(marcas_indices, marca_extra):
    fuentes = [(indice, ix.cargar(indice)) for indice, _ in marcas_indices]
    if marca_extra is not None:
        fuentes.append((ix.OTRAS, ex.cargar()))
    return fuentes


@st.cache_resource
def _descargados():
    return {}


@st.cache_data(ttl="15m", max_entries=16, show_spinner="Buscando los informes de las empresas fuera del S&P 500…")
def _fuera(tickers):
    """{ticker: op.fuera_del_indice()}. Cada descarga sirve un día; si una falla queda la anterior y se reintenta al vencer
    esta caché."""
    guardados = _descargados()

    def consultar(ticker):
        hora, dato = guardados.get(ticker, (0, None))
        if time.time() - hora > DIA:
            try:
                dato = op.fuera_del_indice(ticker)
                guardados[ticker] = (time.time(), dato)
            except Exception:
                pass
        return ticker, dato

    with ThreadPoolExecutor(max_workers=4) as grupo:
        return dict(grupo.map(consultar, tickers))


def buscar(tickers):
    """{ticker: {"tipo", "datos"}} de los que no están en el S&P 500, con la forma de op.fuera_del_indice(): de los datos
    guardados o, si no están ahí, de internet. None si la fuente no respondió."""
    encontrados = {}
    faltan = set(tickers)
    if not faltan:
        return encontrados
    for _, (empresas, anual, cierres, splits) in fuentes_fuera(ix.marcas(), ex.marca()):
        for _, e in empresas[empresas["ticker"].isin(faltan)].iterrows():
            propios = cierres[[e["ticker"]]] if e["ticker"] in cierres else cierres[[]].assign(**{e["ticker"]: float("nan")})
            encontrados[e["ticker"]] = {"tipo": "empresa", "datos": (
                empresas[empresas["ticker"] == e["ticker"]], anual[anual["cik"] == e["cik"]], propios,
                splits[splits["ticker"] == e["ticker"]])}
        faltan.difference_update(encontrados)
        if not faltan:
            return encontrados
    return encontrados | _fuera(tuple(sorted(faltan)))


def evaluar(datos, precios, tasa, crecimiento_max, crecimiento_final, margen_exigido, marca):
    """op.evaluar() de unas pocas empresas con sus precios de hoy, frente a las medianas del S&P 500."""
    hoy = datos[2].ffill().iloc[-1].dropna()
    for ticker in datos[0]["ticker"]:
        if precios.get(ticker) is not None:
            hoy.loc[ticker] = precios[ticker]
    return op.evaluar(datos, (hoy, datos[3].iloc[:0]), tasa, crecimiento_max, crecimiento_final, margen_exigido,
                      margen_sector=medianas(marca))


def _fila(f):
    total = op.CALIDAD_FINANCIERAS if f["financiera"] else op.CALIDAD
    if not f["medibles"]:
        return dict(texto="Sin medir", falla=f["nota"], calidad=None)
    reprobadas, sin_dato = ([op.PRUEBAS[p][0] for p in total if f[p] is valor] for valor in (False, None))
    sin_medir = len(sin_dato)
    margen = f.get("margen_seguridad")
    return dict(texto=f"{f['calidad']} de {len(total)}" + (f" · {sin_medir} sin medir" if sin_medir else ""),
                falla=(", ".join(reprobadas) or "Ninguna") + (f". Sin medir: {', '.join(sin_dato)}" if sin_dato else ""),
                calidad=int(f["calidad"]),
                margen=float(margen) if pd.notna(margen) else None, compra=f["compra"] is True, financiera=bool(f["financiera"]))


def medir(precios, tasa, crecimiento_max, crecimiento_final, margen_exigido):
    """{ticker: texto, falla, calidad, margen, compra} de cada posición. `precios`: {ticker: precio o None}."""
    marca = op.CARPETA.joinpath("anual.parquet").stat().st_mtime
    empresas, anual, cierres, splits = _datos(marca)
    propias = empresas[empresas["ticker"].isin(list(precios))]
    grupos = []
    if len(propias):
        grupos.append((propias, anual[anual["cik"].isin(propias["cik"])], cierres, splits))
    resultado = {}
    otros = tuple(sorted(set(precios) - set(propias["ticker"])))
    for ticker, dato in buscar(otros).items():
        if dato is None:
            resultado[ticker] = dict(texto="Sin datos", falla="La fuente no respondió; se reintenta en 15 minutos.", calidad=None)
        elif dato["tipo"] == "fondo":
            resultado[ticker] = dict(texto="No aplica (fondo)", falla="Las pruebas son para empresas.", calidad=None, fondo=True)
        elif dato["datos"] is None:
            resultado[ticker] = dict(texto="Sin medir", falla="No está registrada en la SEC.", calidad=None)
        else:
            grupos.append(dato["datos"])
    for datos in grupos:
        r = evaluar(datos, precios, tasa, crecimiento_max, crecimiento_final, margen_exigido, marca)
        resultado.update({f["ticker"]: _fila(f) for _, f in r.iterrows()})
    return resultado


def _lista(tickers):
    return tickers[0] if len(tickers) == 1 else f"{', '.join(tickers[:-1])} y {tickers[-1]}"


def resumen(criterios, margen_exigido):
    """Frase con cuántas empresas pasan el filtro de calidad y cuántas, además, el de precio."""
    medidas = {t: c for t, c in criterios.items() if c["calidad"] is not None and not c["financiera"]}
    bancos = sorted(t for t, c in criterios.items() if c.get("financiera"))
    fondos = sorted(t for t, c in criterios.items() if c.get("fondo"))
    frases = []
    if medidas:
        # El mismo corte de Oportunidades: 6 de 7
        buenas = sorted(t for t, c in medidas.items() if c["calidad"] >= 6)
        baratas = [t for t in buenas if medidas[t]["compra"]]
        n = len(medidas)
        frases.append(f"**Criterios de Buffett:** {len(buenas) or 'ninguna'} de {n} empresa{'s' * (n > 1)} "
                      f"pasa{'n' * (len(buenas) > 1)} 6 o 7 pruebas" + (f" ({_lista(buenas)})" if buenas else "") + ".")
        if buenas:
            frases.append(f"Con el precio al menos {margen_exigido:.0%} bajo su valor calculado: ".replace("%", " %")
                          + (_lista(baratas) if baratas else "ninguna") + ".")
    if bancos:
        frases.append(f"{_lista(bancos)}: financiera{'s' * (len(bancos) > 1)}, con 4 pruebas.")
    if fondos:
        frases.append(f"{_lista(fondos)}: fondo{'s' * (len(fondos) > 1)}, no se mide{'n' * (len(fondos) > 1)}.")
    return " ".join(frases)
