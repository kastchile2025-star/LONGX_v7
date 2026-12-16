"""Reglas, registro y simulación de la cartera de acciones de LongX."""

import argparse
import io
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
import pandas as pd
from scipy.optimize import brentq

import oportunidades as op

CARPETA = Path(__file__).resolve().parent / "datos" / "estrategia"
CORTES = CARPETA / "cortes"
PRECIOS = CARPETA / "precios.csv"
BAJAS = CARPETA / "bajas.csv"   # empresas que dejaron de cotizar, registradas a mano
REFERENCIA = "^SP500TR"
TASA = 0.10
CRECIMIENTO_MAX = 0.10
CRECIMIENTO_FINAL = 0.03
CRECIMIENTO_PRUDENTE = 0.05   # para ver si la selección resiste; no es parte de las reglas
VECES_ATIPICA = 1.5
MARGEN = 0.25
COSTO = 0.001
PESO = 0.10
MAX_POSICIONES = 10
MAX_SECTOR = 3
CAMPOS_CORTE = ["fecha", "cierre_datos", "ticker", "sector", "calidad", "medibles", "margen_seguridad", "apta"]
CAMPOS_PRECIO = ["fecha", "ticker", "ajustado", "baja"]
CAMPOS_BAJA = ["fecha", "ticker", "ajustado"]
SESIONES_ATRASO = 3   # Yahoo puede publicar tarde un cierre: hasta aquí se espera; más, es que dejó de cotizar
CAMPOS_DIARIO = ["fecha", "estrategia", "referencia", "efectivo", "posiciones", "rotacion", "costo"]
CAMPOS_OPERACION = ["fecha_corte", "fecha", "ticker", "tipo", "negociado", "costo"]
REGLAS = (
    f"Acciones con al menos 6 pruebas aprobadas de 7 medibles y margen de seguridad de al menos {MARGEN:.0%}. "
    f"La valoración usa una tasa del {TASA:.0%}, crecimiento inicial de hasta {CRECIMIENTO_MAX:.0%} "
    f"y crecimiento terminal del {CRECIMIENTO_FINAL:.0%}. "
    f"Se eligen hasta {MAX_POSICIONES} empresas por margen de seguridad, calidad y ticker, "
    f"con peso de {PESO:.0%} por posición y máximo de {MAX_SECTOR} por sector al rebalancear. "
    f"Se ejecuta al cierre de la sesión siguiente a cada corte mensual, con {COSTO:.1%} de costo "
    "sobre cada compra y venta. El resto queda en efectivo con retorno cero. "
    "Si falta un corte mensual, se mantienen las posiciones. Se reinvierten dividendos y se omiten impuestos."
)


def hoy_mercado():
    return pd.Timestamp.now(tz="America/New_York").tz_localize(None).normalize()


def leer_csv(archivo, campos):
    tabla = pd.read_csv(archivo, dtype={"fecha": "string", "ticker": "string"}, keep_default_na=False)
    faltan = set(campos) - set(tabla)
    if faltan:
        raise ValueError(f"Columnas requeridas: {', '.join(sorted(faltan))}.")
    tabla = tabla.loc[:, campos].copy()
    tabla["fecha"] = pd.to_datetime(tabla["fecha"], format="%Y-%m-%d")
    tabla["ticker"] = tabla["ticker"].str.strip().str.upper()
    if tabla.empty or tabla["fecha"].isna().any() or tabla["ticker"].eq("").any():
        raise ValueError("Cada fila necesita una fecha válida y un identificador de la acción o del índice.")
    if tabla.duplicated(["fecha", "ticker"]).any():
        raise ValueError("Hay más de una fila para la misma fecha y el mismo identificador.")
    return tabla


def _booleano(serie):
    valor = serie.astype(str).str.lower().map({"true": True, "false": False, "1": True, "0": False})
    if valor.isna().any():
        raise ValueError(f"La columna {serie.name} solo admite 0 o 1.")
    return valor.astype(bool)


def leer_cortes(archivo):
    cortes = leer_csv(archivo, CAMPOS_CORTE)
    cortes["cierre_datos"] = pd.to_datetime(cortes["cierre_datos"], format="%Y-%m-%d")
    if cortes["cierre_datos"].isna().any() or cortes["cierre_datos"].gt(cortes["fecha"]).any():
        raise ValueError("Cada cierre de datos debe estar disponible en la fecha de su corte.")
    for c in ("calidad", "medibles"):
        valores = pd.to_numeric(cortes[c], errors="raise")
        if not (valores.between(0, 7) & valores.mod(1).eq(0)).all():
            raise ValueError(f"La columna {c} debe contener enteros de 0 a 7.")
        cortes[c] = valores.astype(int)
    if (cortes["calidad"] > cortes["medibles"]).any():
        raise ValueError("Las pruebas aprobadas no pueden superar las medibles.")
    cortes["margen_seguridad"] = pd.to_numeric(cortes["margen_seguridad"].replace("", np.nan), errors="raise")
    cortes["apta"] = _booleano(cortes["apta"])
    fechas = pd.DatetimeIndex(cortes["fecha"].unique())
    if fechas.to_period("M").duplicated().any():
        raise ValueError("Debe haber un solo corte por mes.")
    if (fechas > hoy_mercado()).any():
        raise ValueError("Hay cortes con fechas futuras.")
    if cortes["ticker"].eq(REFERENCIA).any() or cortes["sector"].str.strip().eq("").any():
        raise ValueError("Los cortes requieren acciones con sector. El índice va en el archivo de precios.")
    if not np.isfinite(cortes["margen_seguridad"].dropna()).all() or cortes["margen_seguridad"].gt(1).any():
        raise ValueError("El margen de seguridad debe expresarse como decimal y ser menor o igual a 1.")
    return cortes.sort_values(["fecha", "ticker"], ignore_index=True)


def leer_precios(archivo):
    precios = leer_csv(archivo, CAMPOS_PRECIO)
    precios["ajustado"] = pd.to_numeric(precios["ajustado"], errors="raise")
    precios["baja"] = _booleano(precios["baja"])
    invalidos = precios["ajustado"].lt(0) | (~precios["baja"] & precios["ajustado"].eq(0))
    if invalidos.any() or not np.isfinite(precios["ajustado"]).all():
        raise ValueError("Se requieren precios ajustados positivos, salvo cero para una baja sin recuperación.")
    referencia = precios["ticker"].eq(REFERENCIA)
    if not referencia.any() or precios.loc[referencia, "baja"].any():
        raise ValueError(f"El archivo requiere la serie diaria de retorno total {REFERENCIA}, sin bajas.")
    if precios["fecha"].gt(hoy_mercado()).any():
        raise ValueError("El archivo contiene cotizaciones de fechas futuras.")
    if not precios["fecha"].isin(precios.loc[referencia, "fecha"]).all():
        raise ValueError("Falta un cierre del índice para al menos una sesión del archivo de precios.")
    bajas = precios.loc[precios["baja"]]
    ultimos = precios.groupby("ticker")["fecha"].max()
    if not bajas["fecha"].eq(bajas["ticker"].map(ultimos)).all():
        raise ValueError("La baja de un identificador debe ser su última cotización en el archivo.")
    return precios.sort_values(["fecha", "ticker"], ignore_index=True)


def cortes_locales():
    archivos = sorted(CORTES.glob("*.csv"))
    if not archivos:
        return pd.DataFrame(columns=CAMPOS_CORTE)
    return pd.concat([leer_cortes(f) for f in archivos], ignore_index=True)


def _escribir_csv(tabla, destino, reemplazar):
    destino.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destino.parent, delete=False) as archivo:
        temporal = Path(archivo.name)
    try:
        tabla.to_csv(temporal, index=False, date_format="%Y-%m-%d")
        if reemplazar:
            temporal.replace(destino)
        else:
            os.link(temporal, destino)
    finally:
        temporal.unlink(missing_ok=True)


def capturar():
    hoy = hoy_mercado()
    destino = CORTES / f"{hoy:%Y-%m}.csv"
    if destino.exists():
        return destino, False
    if not op.disponible():
        raise ValueError("Primero descarga los datos en Empresas → Oportunidades.")
    datos = op.cargar()
    empresas, _, cierres, splits = datos
    cierres = cierres.loc[cierres.index < hoy]
    if cierres.empty or (hoy - cierres.index[-1]).days > 4:
        raise ValueError("Actualiza los datos de empresas. Se necesita un cierre completo de los últimos cuatro días.")
    actualizado = pd.to_datetime(empresas["actualizado"], errors="coerce")
    if not actualizado.between(hoy - pd.Timedelta(days=7), hoy).all():
        raise ValueError("Actualiza los estados financieros y la composición del índice antes de registrar el corte.")
    # Usar un cierre de la misma sesión para todos y excluir splits de sesiones posteriores al cierre.
    splits = splits.loc[splits["fecha"] <= cierres.index[-1]]
    datos = empresas, datos[1], cierres, splits
    r = op.evaluar(datos, (cierres.iloc[-1], splits.iloc[:0]), TASA, CRECIMIENTO_MAX, CRECIMIENTO_FINAL, MARGEN)
    cambio = r.get("cambio", pd.Series(np.nan, index=r.index))
    cap_disponible = r["ticker"].map(empresas.set_index("ticker")["cap_yahoo"]).gt(0)
    if "margen_seguridad" not in r:
        r["margen_seguridad"] = np.nan
    r["apta"] = ~r["financiera"] & r["precio"].gt(0) & cambio.isna() & cap_disponible
    r["fecha"] = hoy
    r["cierre_datos"] = cierres.index[-1]
    try:
        _escribir_csv(r[CAMPOS_CORTE], destino, reemplazar=False)
    except FileExistsError:
        return destino, False
    return destino, True


def elegir(corte):
    candidatos = corte[corte["apta"] & corte["medibles"].eq(7) & corte["calidad"].ge(6)
                       & corte["margen_seguridad"].ge(MARGEN)]
    ranking = candidatos.sort_values(["margen_seguridad", "calidad", "ticker"], ascending=[False, False, True])
    return ranking[ranking.groupby("sector").cumcount() < MAX_SECTOR].head(MAX_POSICIONES)


def resistencia(datos, elegidas):
    """Margen de seguridad de las elegidas con supuestos más exigentes, al cierre de su corte. Es informativo: no cambia
    la selección.

    sin_atipicas   la utilidad de cada uno de los últimos 3 años se limita a 1,5 veces su margen neto mediano: una venta
                   de negocios o un beneficio fiscal no se repiten todos los años
    prudente       crecimiento inicial de hasta 5 %, en vez de 10 %
    cambio_12m     utilidad de los últimos 12 meses (10-Q) frente a la del último informe anual"""
    empresas, anual, cierres, splits = datos
    cierre = elegidas["cierre_datos"].max()
    empresas = empresas[empresas["ticker"].isin(elegidas["ticker"])]
    anual = anual[anual["cik"].isin(empresas["cik"]) & anual["fin"].le(cierre)]
    cierres, splits = cierres.loc[:cierre], splits[splits["fecha"].le(cierre)]
    if empresas.empty or cierres.empty:
        return pd.DataFrame(columns=["ticker", "sin_atipicas", "prudente", "cambio_12m", "fin_12m"])

    def limitar(g):
        g = g.sort_values("fin").copy()
        mediana = (g["utilidad"] / g["ingresos"]).tail(op.ANIOS).median()
        if mediana > 0:
            ultimos = g.index[-3:]
            tope = g.loc[ultimos, "ingresos"] * mediana * VECES_ATIPICA
            g.loc[ultimos, "utilidad"] = g.loc[ultimos, "utilidad"].where(~(g.loc[ultimos, "utilidad"] > tope), tope)
        return g

    def margen(anual, crecimiento):
        r = op.evaluar((empresas, anual, cierres, splits), (cierres.ffill().iloc[-1], splits.iloc[:0]), TASA, crecimiento,
                       CRECIMIENTO_FINAL, MARGEN).set_index("ticker")
        return r["margen_seguridad"] if "margen_seguridad" in r else pd.Series(np.nan, index=r.index)

    limitada = pd.concat([limitar(g) for _, g in anual.groupby("cik")]) if len(anual) else anual
    tabla = pd.DataFrame({"sin_atipicas": margen(limitada, CRECIMIENTO_MAX), "prudente": margen(anual, CRECIMIENTO_PRUDENTE)})
    ultima = anual.sort_values("fin").groupby("cik")["utilidad"].last()
    e = empresas.set_index("ticker")
    base = e["cik"].map(ultima)
    tabla["cambio_12m"] = (e["utilidad_12m"] / base - 1).where(base > 0) if "utilidad_12m" in e else np.nan
    tabla["fin_12m"] = e["fin_12m"] if "fin_12m" in e else pd.NaT
    return tabla.reindex(elegidas["ticker"]).rename_axis("ticker").reset_index()


def leer_bajas():
    if not BAJAS.exists():
        return pd.DataFrame({"fecha": pd.Series(dtype="datetime64[ns]"), "ticker": pd.Series(dtype=str),
                             "ajustado": pd.Series(dtype=float)})
    bajas = leer_csv(BAJAS, CAMPOS_BAJA)
    bajas["ajustado"] = pd.to_numeric(bajas["ajustado"], errors="raise")
    return bajas


def registrar_baja(ticker, fecha, valor):
    """Anota que una empresa dejó de cotizar y lo que se recibió por acción (0 si no se recuperó nada)."""
    fecha = pd.Timestamp(fecha).normalize()
    if not np.isfinite(valor) or valor < 0:
        raise ValueError("Ingresa el monto recibido por acción, o cero si no se recuperó nada.")
    if fecha > hoy_mercado():
        raise ValueError("La fecha de la baja no puede ser futura.")
    if fecha.weekday() >= 5:
        raise ValueError("Ingresa un día hábil: el último en que cotizó o en que se pagó la acción.")
    bajas = leer_bajas()
    nueva = pd.DataFrame([{"fecha": fecha, "ticker": ticker, "ajustado": float(valor)}])
    _escribir_csv(pd.concat([bajas[bajas["ticker"].ne(ticker)], nueva], ignore_index=True), BAJAS, reemplazar=True)


def quitar_baja(ticker):
    bajas = leer_bajas()
    _escribir_csv(bajas[bajas["ticker"].ne(ticker)], BAJAS, reemplazar=True) if len(bajas) > 1 else BAJAS.unlink(missing_ok=True)


def _series_guardadas():
    """{ticker: cierres} de la descarga anterior y, para lo que falte, de los datos de Oportunidades."""
    series = {}
    archivo = op.CARPETA / "cierres.parquet"
    if archivo.exists():
        cierres = pd.read_parquet(archivo)
        series = {t: cierres[t].dropna() for t in cierres}
    if PRECIOS.exists():
        anterior = leer_precios(PRECIOS)
        series |= {t: g.set_index("fecha")["ajustado"] for t, g in anterior[~anterior["baja"]].groupby("ticker")}
    return series


def _con_baja(serie, baja, sesiones):
    """Cierres hasta la baja. Entre el último conocido y la baja se repite el último; la última sesión lleva lo recibido."""
    cumplida = baja.fecha <= sesiones[-1]
    sesiones = sesiones[sesiones <= baja.fecha]
    if serie.empty or sesiones.empty:
        return serie.iloc[:0]
    completa = serie[serie.index <= sesiones[-1]]
    completa = completa.reindex(completa.index.union(sesiones)).ffill().dropna()
    if cumplida:   # si la baja es posterior al último cierre descargado, se anota en la próxima actualización
        completa.loc[sesiones[-1]] = baja.ajustado
    return completa.sort_index()


def actualizar_precios(cortes):
    from datos_yahoo import yf

    if cortes.empty:
        raise ValueError("Registra un corte antes de descargar sus precios.")
    tickers = {REFERENCIA}
    for _, corte in cortes.groupby("fecha"):
        tickers.update(elegir(corte)["ticker"])
    inicio = cortes["fecha"].min() - pd.Timedelta(days=7)
    raw = yf.download(sorted(tickers), start=inicio.date(), end=hoy_mercado().date(),
                      auto_adjust=False, progress=False, timeout=12)
    if raw.empty or REFERENCIA not in raw["Close"] or raw["Close"][REFERENCIA].dropna().empty:
        raise ValueError("Yahoo Finance no entregó el índice de retorno total. Se conserva el archivo previo.")
    ajustados = raw["Adj Close"].drop(columns=REFERENCIA, errors="ignore").copy()
    ajustados[REFERENCIA] = raw["Close"][REFERENCIA]
    ajustados.index = pd.to_datetime(ajustados.index).tz_localize(None)
    sesiones = ajustados[REFERENCIA].dropna().index
    bajas = {b.ticker: b for b in leer_bajas().itertuples() if b.ticker in tickers}
    guardadas, series = _series_guardadas(), {}
    for t in tickers:
        bajada = ajustados[t].dropna() if t in ajustados else pd.Series(dtype=float)
        # Si Yahoo ya no tiene la empresa, sirven los cierres que se habían guardado
        serie = bajada if len(bajada) else guardadas.get(t, bajada)
        serie = _con_baja(serie, bajas[t], sesiones) if t in bajas else serie
        series[t] = serie[serie.index.isin(sesiones)]
    if PRECIOS.exists() and leer_precios(PRECIOS)["fecha"].max() > sesiones[-1]:
        raise ValueError("La descarga contiene menos sesiones recientes que el archivo local.")
    # Las del último corte siguen en cartera y necesitan un cierre en cada sesión; también las del anterior, si el último
    # todavía no se ejecuta
    fechas = sorted(cortes["fecha"].unique())
    en_cartera = fechas[-2:] if (sesiones > fechas[-1]).sum() <= 1 else fechas[-1:]
    vigentes = sorted(set().union(*(elegir(cortes[cortes["fecha"].eq(f)])["ticker"] for f in en_cartera)))
    atraso = {t: int((sesiones > series[t].index[-1]).sum()) if len(series[t]) else len(sesiones)
              for t in vigentes if t not in bajas}
    sin_cotizar = sorted(t for t, n in atraso.items() if n > SESIONES_ATRASO)
    if sin_cotizar:
        raise ValueError(f"Yahoo Finance no tiene cierres recientes de {', '.join(sin_cotizar)}. Si dejó de cotizar (por "
                         "compra, fusión o quiebra), regístralo en «Empresas que dejaron de cotizar». "
                         "Se conserva el archivo previo.")
    if atrasadas := max(atraso.values(), default=0):   # un cierre publicado tarde: se llega hasta la última sesión completa
        sesiones = sesiones[:-atrasadas]
    tabla = pd.concat([s[s.index.isin(sesiones)].rename("ajustado").rename_axis("fecha").reset_index().assign(ticker=t, baja=0)
                       for t, s in series.items() if len(s)], ignore_index=True)
    for t, b in bajas.items():
        if len(series[t]) and b.fecha <= sesiones[-1]:
            tabla.loc[tabla["ticker"].eq(t) & tabla["fecha"].eq(series[t].index[-1]), "baja"] = 1
    tabla = tabla[CAMPOS_PRECIO]
    tabla = leer_precios(io.StringIO(tabla.to_csv(index=False, date_format="%Y-%m-%d")))
    simular(cortes, tabla)
    _escribir_csv(tabla, PRECIOS, reemplazar=True)
    return tabla


def simular(cortes, precios):
    """Devuelve patrimonio diario y operaciones, en unidades de capital inicial."""
    if cortes.empty or precios.empty:
        return pd.DataFrame(columns=CAMPOS_DIARIO).set_index("fecha"), pd.DataFrame(columns=CAMPOS_OPERACION)
    precios_baja = precios.loc[precios["baja"]].groupby("fecha")["ticker"].agg(tuple).to_dict()
    precios = precios.pivot(index="fecha", columns="ticker", values="ajustado").sort_index()
    indice = precios[REFERENCIA].dropna()
    cortes_ejecutables = {}
    for fecha, corte in cortes.groupby("fecha", sort=True):
        siguiente = indice.index.searchsorted(fecha, side="right")
        if siguiente < len(indice):
            if siguiente == 0:
                raise ValueError(f"Incluye un cierre del índice en el corte del {fecha:%d-%m-%Y} o antes.")
            sesion = indice.index[siguiente]
            if sesion in cortes_ejecutables:
                raise ValueError(f"Dos cortes coinciden en la sesión {sesion:%d-%m-%Y}. Revisa el calendario de precios.")
            cortes_ejecutables[sesion] = fecha, elegir(corte)["ticker"].tolist()

    diario, operaciones = [], []
    if not cortes_ejecutables:
        return pd.DataFrame(columns=CAMPOS_DIARIO).set_index("fecha"), pd.DataFrame(columns=CAMPOS_OPERACION)
    inicio = min(cortes_ejecutables)
    activos = pd.Series(dtype=float)  # participaciones en unidades de precio ajustado
    de_baja = {t for f, tickers in precios_baja.items() if f < inicio for t in tickers}
    efectivo = 1.0
    for fecha, precio in precios.loc[inicio:].iterrows():
        corte, objetivo = cortes_ejecutables.get(fecha, (None, []))
        objetivo = [t for t in objetivo if t not in de_baja]   # dejó de cotizar entre el corte y su ejecución
        requeridos = activos.index.union(objetivo, sort=False)
        cotizacion = precio.reindex(requeridos)
        sin_precio = cotizacion[cotizacion.isna()].index.tolist()
        if sin_precio:
            raise ValueError(f"Faltan cierres ajustados del {fecha:%d-%m-%Y} para {', '.join(sin_precio)}.")
        valor = activos.mul(cotizacion.reindex(activos.index))
        bajas = precios_baja.get(fecha, ())
        de_baja.update(bajas)
        for ticker in bajas:
            if ticker in valor:
                liquidado = valor.pop(ticker)
                efectivo += liquidado
                activos.pop(ticker)
                operaciones.append({"fecha_corte": None, "fecha": fecha, "ticker": ticker,
                                    "tipo": "Baja", "negociado": -liquidado, "costo": 0.0})
            if ticker in objetivo:
                objetivo.remove(ticker)

        patrimonio = efectivo + valor.sum()
        costo = rotacion = 0.0
        if corte is not None and patrimonio > 0:
            universo = valor.index.union(objetivo, sort=False)
            anterior = valor.reindex(universo, fill_value=0.0)
            pesos = pd.Series(PESO, index=objetivo).reindex(universo, fill_value=0.0)
            neto = brentq(lambda nav: nav + COSTO * (pesos * nav - anterior).abs().sum() - patrimonio,
                          0.0, patrimonio)
            destino = pesos * neto
            negociado = destino - anterior
            costo = COSTO * negociado.abs().sum()
            rotacion = negociado.abs().sum() / patrimonio
            efectivo = neto - destino.sum()
            activos = destino.reindex(objetivo) / cotizacion.reindex(objetivo)
            patrimonio = neto
            for t, monto in negociado.items():
                if abs(monto) > 1e-12:
                    operaciones.append({"fecha_corte": corte, "fecha": fecha, "ticker": t,
                                        "tipo": "Compra" if monto > 0 else "Venta", "negociado": monto,
                                        "costo": abs(monto) * COSTO})
        diario.append({"fecha": fecha, "estrategia": patrimonio, "referencia": indice[fecha] / indice[inicio],
                       "efectivo": efectivo, "posiciones": len(activos), "rotacion": rotacion, "costo": costo})
    return pd.DataFrame(diario, columns=CAMPOS_DIARIO).set_index("fecha"), pd.DataFrame(operaciones, columns=CAMPOS_OPERACION)


def metricas(diario):
    columnas = ["estrategia", "referencia"]
    if diario.empty:
        return pd.DataFrame(columns=columnas)
    niveles = diario[columnas]
    dias = (niveles.index[-1] - niveles.index[0]).days
    final = niveles.iloc[-1]
    resumen = {"Retorno neto del período": final.to_numpy() - 1,
               "Retorno anualizado": final.to_numpy() ** (365.25 / dias) - 1 if dias >= 365 else [np.nan, np.nan],
               "Caída máxima": (niveles / niveles.cummax().clip(lower=1) - 1).min().to_numpy(),
               "Rotación acumulada": [diario["rotacion"].sum(), 0.0],
               "Costos sobre el capital inicial": [diario["costo"].sum(), 0.0]}
    return pd.DataFrame.from_dict(resumen, orient="index", columns=columnas)


def informe(cortes, precios, origen):
    diario, operaciones = simular(cortes, precios)
    seleccion = pd.concat([elegir(c) for _, c in cortes.groupby("fecha")], ignore_index=True)
    meses = pd.period_range(cortes["fecha"].min(), diario.index[-1], freq="M") if not diario.empty else []
    fechas_corte = set(cortes["fecha"].dt.to_period("M"))
    faltantes = [str(mes) for mes in meses[:-1] if mes not in fechas_corte]
    metodologia = {"version": 1, "origen_cortes": origen, "referencia": REFERENCIA, "reglas": REGLAS,
                   "meses_cerrados_sin_corte": faltantes, "sesiones_evaluadas": len(diario),
                   "estado": "sin ejecución" if diario.empty else "en seguimiento"}
    salida = io.BytesIO()
    with ZipFile(salida, "w", ZIP_DEFLATED) as zip_:
        for nombre, tabla, index in [("cortes", cortes, False), ("precios", precios, False),
                                     ("seleccion", seleccion, False), ("diario", diario, True),
                                     ("metricas", metricas(diario), True), ("operaciones", operaciones, False)]:
            zip_.writestr(f"{nombre}.csv", tabla.to_csv(index=index, date_format="%Y-%m-%d").encode("utf-8-sig"))
        zip_.writestr("metodologia.json", json.dumps(metodologia, ensure_ascii=False, indent=2))
    return diario, operaciones, metodologia, salida.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("accion", choices=("capturar", "actualizar", "informe"))
    parser.add_argument("--cortes", type=Path, help="CSV histórico con cortes calculados a la fecha indicada.")
    parser.add_argument("--precios", type=Path, help="CSV histórico de cierres ajustados y de ^SP500TR.")
    parser.add_argument("--salida", type=Path, default=CARPETA / "informe.zip")
    args = parser.parse_args()
    if bool(args.cortes) != bool(args.precios) or (args.cortes and args.accion != "informe"):
        parser.error("Usa --cortes y --precios juntos con informe.")
    try:
        if args.accion == "capturar":
            path, nuevo = capturar()
            print(f"{'Corte registrado' if nuevo else 'Corte ya registrado'}: {path}")
            return
        cortes = leer_cortes(args.cortes) if args.cortes else cortes_locales()
        if cortes.empty:
            raise ValueError("Primero registra un corte con capturar.")
        if args.accion == "actualizar":
            precios = actualizar_precios(cortes)
            print(f"Precios hasta {precios['fecha'].max():%Y-%m-%d}: {PRECIOS}")
            return
        archivo = args.precios or PRECIOS
        precios = leer_precios(archivo) if archivo.exists() or args.precios else pd.DataFrame(columns=CAMPOS_PRECIO)
        diario, _, meta, paquete = informe(cortes, precios, "importado" if args.cortes else "registro local")
        args.salida.parent.mkdir(parents=True, exist_ok=True)
        args.salida.write_bytes(paquete)
        print(f"{args.salida} | {meta['estado']} | {len(diario)} sesiones evaluadas")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
