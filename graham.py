"""
Los criterios de Benjamin Graham en El inversor inteligente: qué pide cada uno, con su cita y su página, y su medida en las
empresas de LongX. Son distintos de las pruebas de Warren Buffett (leyes.py y oportunidades.py) y no cambian ese filtro.

    .venv\\Scripts\\python.exe graham.py      # renueva balances y dividendos (unos minutos) y revisa las citas

Los 7 criterios son los del inversor defensivo (capítulo 14). Los estados financieros son los que ya descarga
oportunidades.py; aquí se agregan:
    SEC EDGAR (frames)   activo y pasivo corriente y activo total: una consulta trae a todas las empresas
    Yahoo Finance        meses con dividendo de los últimos 21 años
Quedan en datos/oportunidades/ (fuera de git). Las páginas son las del PDF de la edición de Deusto (2007), con los
comentarios de Jason Zweig. Lo que actualiza Zweig y lo que adapta LongX va aparte, para no atribuirlo a Graham.
"""
import datetime as dt
import json
import sqlite3
import time
import urllib.error
from contextlib import closing

import numpy as np
import pandas as pd

import berkshire as bk
import empresas_extra as ex
import indices_empresas as ix
import oportunidades as op
from archivos import reemplazo
from datos_yahoo import yf

TITULO_BASE = "El inversor inteligente (Benjamin Graham, con comentarios de Jason Zweig)"
ANIO_LIBRO = 2007
BALANCES = op.CARPETA / "graham_balances.parquet"
DIVIDENDOS = op.CARPETA / "graham_dividendos.parquet"
DIAS = 30                     # los balances se renuevan al mes
TRIMESTRES = 8                # cubre el último informe anual de cualquier empresa que LongX evalúa (21 meses)
CONCEPTOS = {"activo_corriente": "AssetsCurrent", "pasivo_corriente": "LiabilitiesCurrent", "activos": "Assets"}
URL_FRAMES = "https://data.sec.gov/api/xbrl/frames/us-gaap/{}/USD/CY{}Q{}I.json"

# Los mínimos de tamaño están en dólares de 1972. IPC de Estados Unidos: 41,8 de promedio en 1972 y 337,9 en diciembre de 2026
INFLACION = 8.1
VENTAS_MINIMAS = 100e6 * INFLACION
ACTIVOS_MINIMOS = 50e6 * INFLACION
ANIOS_DIVIDENDO = 20
PER_MAXIMO = 15
CONTABLE_MAXIMO = 1.5
PRODUCTO_MAXIMO = 22.5        # 15 × 1,5
SERVICIOS_PUBLICOS = "Utilities"

# "graham" es lo que pide el libro; "zweig", la actualización de su comentarista; "longx", la adaptación de este panel
CRITERIOS = {
    "g_tamano": {
        "nombre": "Tamaño suficiente", "pagina": 344,
        "graham": "Ventas de al menos US$100 millones al año; en las de servicios públicos, US$50 millones de activos (dólares de 1972).",
        "cita": "Nuestra idea consiste en excluir a las pequeñas empresas que pueden quedar sometidas a más vicisitudes que "
                "la media",
        "zweig": "Un valor total en bolsa de al menos US$2.000 millones (p. 368).",
        "longx": "Usa esas cifras con la inflación hasta hoy: US$810 millones de ventas o US$405 millones de activos. En las "
                 "financieras mira los activos."},
    "g_finanzas": {
        "nombre": "Finanzas sólidas", "pagina": 344,
        "graham": "Activo corriente de al menos 2 veces el pasivo corriente, y deuda de largo plazo no mayor que el capital de "
                  "trabajo. En las de servicios públicos, deuda de hasta 2 veces el patrimonio.",
        "cita": "el activo circulante debería ser por lo menos el doble que el pasivo circulante",
        "zweig": "Sigue sirviendo: a principios de 2003, unas 120 empresas del S&P 500 cumplían el 2 a 1 (p. 368).",
        "longx": "Se mide con el balance del último informe anual. No se aplica a las financieras, que no separan lo corriente."},
    "g_ganancias": {
        "nombre": "Ganancias estables", "pagina": 344,
        "graham": "Alguna ganancia en cada uno de los últimos 10 años.",
        "cita": "Haber obtenido un cierto beneficio atribuible al capital ordinario en cada uno de los diez últimos ejercicios.",
        "zweig": "Sigue válido: lo cumplía el 86 % del S&P 500 entre 1993 y 2002 (p. 370).",
        "longx": "Con menos de 10 informes anuales y sin pérdidas, queda «sin dato»."},
    "g_dividendos": {
        "nombre": "Dividendos sin interrupción", "pagina": 344,
        "graham": "Dividendos todos los años, sin faltar uno, por al menos 20 años.",
        "cita": "Haber llevado a cabo pagos de dividendos de manera ininterrumpida por lo menos durante los 20 últimos "
                "ejercicios.",
        "zweig": "A principios de 2003 lo cumplían al menos 255 empresas del S&P 500 (p. 370).",
        "longx": "Cuenta años calendario seguidos con algún pago, según Yahoo Finance. Una empresa que se separó de otra parte "
                 "de cero."},
    "g_crecimiento": {
        "nombre": "Ganancias que crecen", "pagina": 344,
        "graham": "La ganancia por acción subió al menos un tercio en 10 años, comparando el promedio de los 3 primeros con el de "
                  "los 3 últimos.",
        "cita": "Haber conseguido un incremento mínimo de un tercio, por lo menos, en el beneficio por acción",
        "zweig": "Le parece poco exigente y propone 50 % (p. 375).",
        "longx": "Esta edición dice «durante los tres últimos años», pero la página siguiente habla de la última década y Zweig "
                 "lo mide a diez años: parece una errata de la traducción, y se usan diez."},
    "g_per": {
        "nombre": "Precio moderado frente a las ganancias", "pagina": 344,
        "graham": "Precio de hasta 15 veces la ganancia promedio de los últimos 3 años.",
        "cita": "La cotización actual no debería ser un múltiplo de más de 15 veces el beneficio medio correspondiente a los "
                "tres últimos ejercicios.",
        "zweig": "Igual, y advierte que no se use la ganancia pronosticada para el año que viene (p. 375).",
        "longx": "Usa la cotización de hoy."},
    "g_contable": {
        "nombre": "Precio moderado frente al patrimonio", "pagina": 345,
        "graham": "Precio de hasta 1,5 veces el patrimonio por acción. Se acepta más si precio/ganancia × precio/patrimonio no "
                  "pasa de 22,5.",
        "cita": "el producto del multiplicador por el ratio de precio a valor contable no debería exceder de 22,5",
        "zweig": "El producto de 22,5 sigue sirviendo como primer filtro, aunque hoy buena parte del valor es intangible "
                 "(p. 375 y 376).",
        "longx": "Es el más difícil para las empresas que recompran muchas acciones o viven de su marca: su patrimonio es chico."},
}
CLAVES = list(CRITERIOS)
CLAVES_FINANCIERAS = [c for c in CLAVES if c != "g_finanzas"]   # el libro (p. 361) les aplica los mismos criterios de precio

# Otras reglas del libro que se explican, pero no se miden
REGLAS = [
    ("Inversor emprendedor", 385, "Para quien dedica más tiempo: precio bajo 10 veces las ganancias, activo corriente de 1,5 veces "
     "el pasivo corriente, deuda de hasta 110 % del capital de trabajo, sin pérdidas en 5 años, algún dividendo, más ganancia que "
     "unos 5 años antes y precio bajo 120 % de los activos tangibles netos."),
    ("Cuántas empresas", 122, "Entre 10 y 30, grandes, destacadas y con finanzas conservadoras."),
    ("Acciones y bonos", 96, "Nunca menos de 25 % ni más de 75 % en acciones; como punto de partida, mitad y mitad."),
    ("Precio de la cartera", 346, "La ganancia sobre el precio del conjunto debe rendir al menos lo que un bono de máxima categoría."),
    ("Fórmula de crecimiento", 293, "Valor = ganancia normal × (8,5 + 2 × crecimiento anual esperado). Graham advierte que esas "
     "proyecciones no son fiables, así que LongX no la usa para valorar."),
]

# Ideas de Graham y la ley de Buffett con la que se relacionan (por su título en leyes.py)
IDEAS = [
    {"titulo": "Invertir no es especular", "pagina": 25, "ley": "Calcula el valor: las ganancias futuras del dueño, descontadas",
     "cita": "Una operación de inversión es aquella que, después de realizar un análisis exhaustivo, promete la seguridad del "
             "principal y un adecuado rendimiento.",
     "coinciden": True, "texto": "Los dos exigen analizar antes de comprar. Graham parte de ganancias y activos ya demostrados; "
                                 "Buffett calcula lo que el negocio ganará."},
    {"titulo": "Una acción es parte de un negocio", "pagina": 514, "ley": "Compra negocios, no acciones",
     "cita": "La inversión es más inteligente cuanto más se parece a una operación empresarial.",
     "coinciden": True, "texto": "Es la base de las leyes de Buffett."},
    {"titulo": "Conoce tu negocio", "pagina": 514, "ley": "Quédate dentro de tu círculo de competencia",
     "cita": "conozca lo que está haciendo, conozca su negocio",
     "coinciden": True, "texto": "Graham lo pide para cualquier inversión; Buffett lo convierte en su círculo de competencia."},
    {"titulo": "El señor Mercado", "pagina": 203, "ley": "Aprovecha el miedo de los demás",
     "cita": "el Sr. Mercado se deja llevar por su entusiasmo o por sus temores, y el valor que le propone parece rayano en el "
             "absurdo",
     "coinciden": True, "texto": "La parábola es de Graham y Buffett la retoma en su carta de 1987: el precio del día está para "
                                 "usarlo, no para obedecerlo."},
    {"titulo": "Margen de seguridad", "pagina": 505, "ley": "Compra solo con margen de seguridad",
     "cita": "para destilar el secreto de la inversión sensata en tres palabras, nos atrevemos a proponer el lema MARGEN DE "
             "SEGURIDAD",
     "coinciden": True, "texto": "Graham lo busca en un precio bajo frente a las ganancias y el patrimonio; Buffett, frente al "
                                 "valor calculado."},
    {"titulo": "Hechos, no promesas", "pagina": 364, "ley": "Exige un historial probado, no promesas",
     "cita": "No estábamos dispuestos a aceptar las perspectivas y promesas del futuro como retribución por la falta de un valor "
             "suficiente en la mano en el momento actual.",
     "coinciden": True, "texto": "Los dos piden años de ganancias comprobadas."},
    {"titulo": "Lo mediocre sirve si está barato", "pagina": 512, "ley": "Mejor una empresa maravillosa a un precio justo",
     "cita": "un precio suficientemente bajo puede hacer que un valor de categoría mediocre se convierta en una buena "
             "oportunidad de inversión",
     "coinciden": False, "texto": "Aquí Buffett se apartó de Graham: prefiere pagar un precio justo por una empresa excelente."},
    {"titulo": "Diversificar", "pagina": 122, "ley": "Concentra en pocas buenas ideas y actúa poco",
     "cita": "un mínimo de 10 sociedades emisoras y un máximo de aproximadamente 30",
     "coinciden": False, "texto": "Graham protege al inversor con 10 a 30 empresas; Buffett prefiere entre cinco y diez para quien "
                                  "entiende de negocios."},
]
CITA_BUFFETT = {"pagina": 5, "cita": "era, con gran diferencia, el mejor libro sobre inversión que se había escrito en toda la historia"}

# (qué se compara, Graham, Buffett)
DIFERENCIAS = [
    ("Qué busca", "Una empresa sólida a un precio bajo", "Un negocio excelente a un precio razonable"),
    ("Precio", "Hasta 15 veces las ganancias y 1,5 veces el patrimonio", "Bajo el valor de sus ganancias futuras, con descuento"),
    ("Calidad", "Estabilidad: 10 años con ganancias y 20 con dividendos", "Rentabilidad: retorno sobre el patrimonio de 20 % o más"),
    ("Deuda", "No mayor que el capital de trabajo", "Poca o ninguna (aquí, hasta 3 años de utilidad)"),
    ("Dividendos", "Los exige", "No los exige: cada dólar retenido debe crear valor"),
    ("Crecimiento", "Pide poco y no paga por el que se promete", "Lo incluye en el valor"),
    ("Cuántas empresas", "De 10 a 30", "Pocas y bien conocidas"),
]


# ------------------------------------------------------------------------------
# Datos
# ------------------------------------------------------------------------------
def _trimestres(hoy=None):
    """Los últimos trimestres terminados, del más antiguo al más reciente: [(año, trimestre)]."""
    hoy = hoy or dt.date.today()
    actual = hoy.year * 4 + (hoy.month - 1) // 3
    return [(x // 4, x % 4 + 1) for x in range(actual - TRIMESTRES, actual)]


def actualizar_balances(progreso=None):
    """Activo y pasivo corriente y activo total de todas las empresas de la SEC en los últimos trimestres."""
    aviso = progreso or (lambda i, n, t: None)
    partes, pedidos = [], [(a, q, c) for a, q in _trimestres() for c in CONCEPTOS]
    for i, (anio, trimestre, clave) in enumerate(pedidos):
        aviso(i, len(pedidos), f"Balances del trimestre {trimestre} de {anio}")
        try:
            datos = json.loads(op._bajar(URL_FRAMES.format(CONCEPTOS[clave], anio, trimestre), op.AGENTE_SEC))["data"]
        except urllib.error.HTTPError as e:
            if e.code == 404:   # el trimestre más reciente puede no estar todavía
                continue
            raise
        partes.append(pd.DataFrame(datos)[["cik", "end", "val"]].assign(dato=clave))
    if not partes:
        raise ValueError("La SEC no devolvió balances.")
    t = pd.concat(partes).drop_duplicates(["cik", "end", "dato"], keep="last")
    if t["cik"].nunique() < 2000:
        raise ValueError("La SEC devolvió muy pocos balances. Se conserva la copia anterior.")
    t = t.pivot(index=["cik", "end"], columns="dato", values="val").reindex(columns=list(CONCEPTOS)).astype(float)
    t = t.rename_axis(columns=None).reset_index()
    t["end"] = pd.to_datetime(t["end"])
    op.CARPETA.mkdir(parents=True, exist_ok=True)
    with reemplazo(BALANCES) as (temporal,):
        t.to_parquet(temporal)


def racha(fechas):
    """(primer año de la racha, último pago): años calendario seguidos con algún dividendo, hacia atrás desde el último."""
    if not len(fechas):
        return None, None
    anios, ultimo = {f.year for f in fechas}, max(fechas)
    primero = ultimo.year
    while primero - 1 in anios:
        primero -= 1
    return primero, ultimo


def bajar_dividendos(tickers):
    """Tabla ticker, desde (primer año de la racha) y ultimo (último pago). Sin fila si Yahoo no devolvió la empresa; con
    `desde` vacío si no pagó en estos años."""
    raw = yf.download(list(tickers), start=f"{dt.date.today().year - ANIOS_DIVIDENDO - 1}-01-01", interval="1mo",
                      auto_adjust=False, actions=True, progress=False, threads=8, timeout=15)
    filas = []
    if raw is not None and not raw.empty and "Dividends" in raw:
        for t in raw["Close"].columns[raw["Close"].notna().any()]:
            pagos = raw["Dividends"][t]
            desde, ultimo = racha(list(pd.to_datetime(pagos.index[pagos > 0]).tz_localize(None)))
            filas.append({"ticker": t, "desde": desde, "ultimo": ultimo})
    return pd.DataFrame(filas, columns=["ticker", "desde", "ultimo"]).astype({"desde": float, "ultimo": "datetime64[ns]"})


def actualizar_dividendos(tickers, progreso=None, grupo=150):
    """Renueva las rachas de dividendos. De las que Yahoo no devuelve se conserva la copia anterior."""
    aviso, tickers, partes = progreso or (lambda i, n, t: None), sorted(set(tickers)), []
    for i in range(0, len(tickers), grupo):
        aviso(i, len(tickers), "Dividendos de 20 años, de Yahoo Finance")
        partes.append(bajar_dividendos(tickers[i:i + grupo]))
    nuevos = pd.concat(partes, ignore_index=True) if partes else pd.DataFrame({"ticker": []})
    if not len(nuevos) or len(nuevos) < 0.5 * len(tickers):
        raise ValueError("Yahoo Finance devolvió muy pocos dividendos. Se conserva la copia anterior.")
    if DIVIDENDOS.exists():
        previos = pd.read_parquet(DIVIDENDOS)
        nuevos = pd.concat([nuevos, previos[~previos["ticker"].isin(nuevos["ticker"])]], ignore_index=True)
    op.CARPETA.mkdir(parents=True, exist_ok=True)
    with reemplazo(DIVIDENDOS) as (temporal,):
        nuevos.to_parquet(temporal)


def disponible():
    return BALANCES.exists() and DIVIDENDOS.exists()


def al_dia():
    return disponible() and time.time() - min(a.stat().st_mtime for a in (BALANCES, DIVIDENDOS)) < DIAS * 86400


def marca():
    return tuple(a.stat().st_mtime_ns for a in (BALANCES, DIVIDENDOS)) if disponible() else None


def cargar():
    """(balances, dividendos) guardados."""
    return pd.read_parquet(BALANCES), pd.read_parquet(DIVIDENDOS)


def tickers():
    """Todos los tickers descargados, dentro y fuera del S&P 500."""
    fuentes = [op.cargar()[0]] if op.disponible() else []
    fuentes += [ix.cargar(i)[0] for i, _ in ix.marcas()] + ([ex.cargar()[0]] if ex.marca() is not None else [])
    return sorted({t for e in fuentes for t in e["ticker"]})


def actualizar(progreso=None):
    actualizar_balances(progreso)
    actualizar_dividendos(tickers(), progreso)


# ------------------------------------------------------------------------------
# Medición
# ------------------------------------------------------------------------------
def _balance(propios, fin):
    """Balance del cierre del último año fiscal, o None. Los cierres pueden diferir en unos días entre fuentes."""
    if propios is None:
        return None
    lejos = (propios["end"] - fin).abs()
    return propios.loc[lejos.idxmin()] if lejos.min() <= pd.Timedelta(days=20) else None


def _finanzas(f, servicios_publicos):
    """Criterio 2. Si la empresa no informa su deuda, se acota: no puede ser mayor que todo su pasivo no corriente."""
    deuda, patrimonio = f["deuda_lp"], f["patrimonio"]
    corriente, pasivo, activos = f["activo_corriente"], f["pasivo_corriente"], f["activos"]
    if servicios_publicos:
        if pd.isna(patrimonio):
            return None
        if pd.notna(deuda):
            return bool(deuda <= 2 * patrimonio)
        return True if activos - patrimonio <= 2 * patrimonio else None
    if pd.isna(corriente) or pd.isna(pasivo):
        return None
    if corriente < 2 * pasivo:
        return False
    if pd.notna(deuda):
        return bool(deuda <= corriente - pasivo)
    return True if activos - patrimonio - pasivo <= corriente - pasivo else None


def fundamentos(datos, balances, dividendos, hoy=None):
    """Una fila por empresa con los criterios que no dependen del precio, y las cifras para los que sí. `datos` son las
    tablas de op.cargar()."""
    empresas, anual, cierres, splits = datos
    hoy = pd.Timestamp(hoy or pd.Timestamp.today())
    por_cik, por_ticker = dict(tuple(anual.groupby("cik"))), dict(tuple(splits.groupby("ticker")))
    balance_de = dict(tuple(balances[balances["cik"].isin(empresas["cik"])].groupby("cik")))
    pagos = dividendos.drop_duplicates("ticker").set_index("ticker")
    filas = []
    for e in empresas.itertuples():
        if e.sector in op.SECTORES_EXCLUIDOS or e.cik not in por_cik:
            continue
        financiera = op.es_financiera(e.sector, e.industria)
        cap = getattr(e, "cap_yahoo", np.nan) / getattr(e, "cap_precio", np.nan)
        h = op.historia(por_cik[e.cik], por_ticker.get(e.ticker, splits.iloc[:0]), cierres.get(e.ticker), financiera, cap)
        v = h.tail(op.ANIOS).reset_index(drop=True)
        if len(v) < 5 or v["fin"].iloc[-1] < hoy - pd.DateOffset(months=21):
            continue
        ultimo = v.iloc[-1]
        b = _balance(balance_de.get(e.cik), ultimo["fin"])
        deuda = v["deuda"].iloc[-2:].dropna()
        f = {"ticker": e.ticker, "ventas": ultimo["ingresos"], "patrimonio": ultimo["patrimonio"],
             "deuda_lp": deuda.iloc[-1] if len(deuda) else np.nan,
             **{c: b[c] if b is not None else np.nan for c in CONCEPTOS}}
        servicios = e.sector == SERVICIOS_PUBLICOS
        f["por_activos"] = servicios or financiera
        medida, minimo = (f["activos"], ACTIVOS_MINIMOS) if f["por_activos"] else (f["ventas"], VENTAS_MINIMAS)
        f["g_tamano"] = None if pd.isna(medida) else bool(medida >= minimo)
        f["g_finanzas"] = None if financiera else _finanzas(f, servicios)

        utilidad = v["utilidad"]
        # Diez informes seguidos, sin años saltados
        completos = len(v) == op.ANIOS and (v["fin"].iloc[-1] - v["fin"].iloc[0]).days < 365.25 * (op.ANIOS - 0.5)
        f["con_ganancia"], f["anios_medidos"] = int((utilidad > 0).sum()), int(utilidad.notna().sum())
        f["g_ganancias"] = False if (utilidad <= 0).any() else True if completos and utilidad.notna().all() else None

        f["g_dividendos"] = None
        if e.ticker in pagos.index:
            desde, pago = pagos.loc[e.ticker, "desde"], pagos.loc[e.ticker, "ultimo"]
            vigente = pd.notna(pago) and hoy - pago <= pd.Timedelta(days=430)
            f["anios_dividendo"] = int(pago.year - desde + 1) if vigente else 0
            f["g_dividendos"] = f["anios_dividendo"] >= ANIOS_DIVIDENDO

        por_accion = utilidad / v["acciones_hoy"]
        f["g_crecimiento"] = None
        # A algunas les falta la cantidad de acciones de un año: bastan dos de los tres de cada punta
        if completos and por_accion.head(3).count() >= 2 and por_accion.tail(3).count() >= 2:
            antes, despues = por_accion.head(3).mean(), por_accion.tail(3).mean()
            if antes > 0:
                f["crecimiento_accion"] = despues / antes - 1
                f["g_crecimiento"] = bool(f["crecimiento_accion"] >= 1 / 3 - 1e-9)   # justo un tercio cumple
            else:   # de una pérdida no se calcula un porcentaje
                f["partio_perdiendo"] = True
                f["g_crecimiento"] = None if despues > 0 else False
        acciones = v["acciones_hoy"].dropna()
        f["utilidad_3"] = utilidad.tail(3).mean()
        f["acciones"] = acciones.iloc[-1] if len(acciones) and acciones.index[-1] >= len(v) - 2 else np.nan
        filas.append(f)
    return pd.DataFrame(filas) if filas else pd.DataFrame({"ticker": pd.Series(dtype=object)})


_CIFRAS = ["ventas", "activos", "activo_corriente", "pasivo_corriente", "deuda_lp", "patrimonio", "por_activos", "con_ganancia",
           "anios_medidos", "anios_dividendo", "crecimiento_accion", "partio_perdiendo", "utilidad_3"]
_SIN_PRECIO = [c for c in CLAVES if c not in ("g_per", "g_contable")]


def medir(r, base):
    """Agrega a la evaluación `r` (op.evaluar) los 7 criterios (True, False o None si falta el dato), las cifras con que se
    midieron (con prefijo `gr_`), cuántos cumple (`graham`), cuántos tienen dato (`graham_medibles`), cuántos le tocan
    (`graham_total`) y el precio máximo que permiten los criterios 6 y 7. No toca las pruebas de Buffett."""
    b = base.drop_duplicates("ticker").set_index("ticker").reindex(columns=[*_CIFRAS, "acciones", *_SIN_PRECIO])
    b = b.reindex(r["ticker"]).set_axis(r.index)
    medible = r["medibles"] > 0
    b = b.where(medible)
    # Tras una fusión o una escisión, las cifras por acción del último informe no se comparan con el precio de hoy
    estable = r["cambio"].isna() if "cambio" in r else pd.Series(True, index=r.index)
    acciones = pd.to_numeric(b["acciones"]).where(estable)
    precio = pd.to_numeric(r["precio"])
    ganancia, contable = pd.to_numeric(b["utilidad_3"]) / acciones, pd.to_numeric(b["patrimonio"]) / acciones
    per, veces = precio / ganancia, precio / contable
    barata = (ganancia > 0) & (per <= PER_MAXIMO)
    moderada = (contable > 0) & ((veces <= CONTABLE_MAXIMO) | ((ganancia > 0) & (per * veces <= PRODUCTO_MAXIMO)))
    r = r.assign(
        **{f"gr_{c}": b[c] for c in _CIFRAS}, gr_per=per.where(ganancia > 0), gr_contable=veces.where(contable > 0),
        **{c: b[c].astype(object).where(b[c].notna(), None) for c in _SIN_PRECIO},
        g_per=barata.astype(object).where(per.notna(), None),
        g_contable=moderada.astype(object).where(per.notna() & veces.notna(), None),
        graham_precio=np.minimum(PER_MAXIMO * ganancia, np.sqrt((PRODUCTO_MAXIMO * ganancia * contable).clip(lower=0)))
        .where((ganancia > 0) & (contable > 0)))
    r["graham"] = r[CLAVES].apply(lambda x: sum(v is True for v in x), axis=1)
    r["graham_medibles"] = r[CLAVES].apply(lambda x: sum(v is not None for v in x), axis=1)
    r["graham_total"] = np.where(r["financiera"].astype(bool), len(CLAVES_FINANCIERAS), len(CLAVES))
    return r


def claves(f):
    """Los criterios que le tocan a una empresa."""
    return CLAVES_FINANCIERAS if f["financiera"] else CLAVES


def texto(f):
    """«5 de 7», «5 de 7 · 1 sin dato» o «Sin medir»."""
    if not f["graham_medibles"]:
        return "Sin medir"
    faltan = int(f["graham_total"] - f["graham_medibles"])
    return f"{int(f['graham'])} de {int(f['graham_total'])}" + (f" · {faltan} sin dato" if faltan else "")


def _monto(x):
    signo, x = "−" if x < 0 else "", abs(x)
    return f"{signo}US${x / 1e9:,.1f} mil M" if x >= 1e9 else f"{signo}US${x / 1e6:,.0f} M"


def detalle(f):
    """{criterio: cifra de la empresa con que se midió}."""
    def hay(*nombres):
        return all(pd.notna(f.get(c)) for c in nombres)

    def es(nombre):
        return hay(nombre) and bool(f[nombre])

    medida, nombre = ("gr_activos", "de activos") if es("gr_por_activos") else ("gr_ventas", "de ventas")
    d = {"g_tamano": f"{_monto(f[medida])} {nombre}" if hay(medida) else "sin dato"}
    if f["sector"] == SERVICIOS_PUBLICOS:
        d["g_finanzas"] = (f"deuda de {f['gr_deuda_lp'] / f['gr_patrimonio']:.1f} veces el patrimonio"
                           if hay("gr_deuda_lp", "gr_patrimonio") and f["gr_patrimonio"] > 0 else "sin dato de deuda")
    elif hay("gr_activo_corriente", "gr_pasivo_corriente") and f["gr_pasivo_corriente"] > 0:
        d["g_finanzas"] = (f"activo corriente de {f['gr_activo_corriente'] / f['gr_pasivo_corriente']:.1f} veces el pasivo corriente; "
                           + (f"deuda de {_monto(f['gr_deuda_lp'])}" if hay("gr_deuda_lp") else "deuda sin informar")
                           + f" y capital de trabajo de {_monto(f['gr_activo_corriente'] - f['gr_pasivo_corriente'])}")
    else:
        d["g_finanzas"] = "su balance no separa lo corriente" if hay("gr_activos") else "sin balance"
    d["g_ganancias"] = (f"{int(f['gr_con_ganancia'])} de {int(f['gr_anios_medidos'])} años con ganancias"
                        if hay("gr_con_ganancia", "gr_anios_medidos") else "sin dato")
    anios = f.get("gr_anios_dividendo")
    d["g_dividendos"] = ("sin dato" if pd.isna(anios) else "no paga dividendos" if not anios else
                         f"{int(anios)} año{'s seguidos' if anios > 1 else ''}" + (" o más" if anios > ANIOS_DIVIDENDO else ""))
    d["g_crecimiento"] = (f"{f['gr_crecimiento_accion']:+.0%} por acción en 10 años" if hay("gr_crecimiento_accion") else
                          "empezó el periodo con pérdidas" if es("gr_partio_perdiendo") else
                          "sin 10 años comparables")
    d["g_per"] = (f"{f['gr_per']:,.1f} veces la ganancia promedio de 3 años" if hay("gr_per") else
                  "sin ganancias" if f["g_per"] is False else "sin dato")
    d["g_contable"] = (f"{f['gr_contable']:,.1f} veces el patrimonio"
                       + (f"; producto de {f['gr_per'] * f['gr_contable']:,.1f}" if hay("gr_per") else "")
                       if hay("gr_contable") else "patrimonio negativo" if f["g_contable"] is False else "sin dato")
    return d


# ------------------------------------------------------------------------------
# Citas
# ------------------------------------------------------------------------------
def citas():
    """[(dónde se usa, página, cita)] de todo lo que este módulo copia del libro."""
    return ([(c["nombre"], c["pagina"], c["cita"]) for c in CRITERIOS.values()]
            + [(i["titulo"], i["pagina"], i["cita"]) for i in IDEAS] + [("Buffett", CITA_BUFFETT["pagina"], CITA_BUFFETT["cita"])])


def es_de_graham(titulos):
    """Máscara de los documentos de la base que son el libro de Graham."""
    return titulos.str.contains("Benjamin Graham", regex=False)


def en_la_base():
    """Si el libro está en la base de este equipo."""
    if not bk.DB.exists():
        return False
    with closing(sqlite3.connect(bk.DB)) as con:
        return bool(con.execute("SELECT 1 FROM sqlite_master WHERE name = 'documentos'").fetchone()
                    and con.execute("SELECT 1 FROM documentos WHERE tipo = 'libro' AND titulo = ?", (TITULO_BASE,)).fetchone())


def verificar():
    """[(dónde se usa, página)] de las citas que no están textuales en su página, o None si el libro no está en este equipo."""
    from leyes import _normal

    if not en_la_base():
        return None
    with closing(sqlite3.connect(bk.DB)) as con:
        paginas = dict(con.execute("SELECT p.pagina, p.texto FROM paginas p JOIN documentos d ON d.id = p.doc_id "
                                   "WHERE d.tipo = 'libro' AND d.titulo = ?", (TITULO_BASE,)))
    return [(donde, n) for donde, n, cita in citas() if _normal(cita) not in _normal(paginas.get(n, ""))]


if __name__ == "__main__":
    actualizar(lambda i, n, t: print(f"[{i + 1}/{n}] {t}", flush=True))
    faltan = verificar()
    print("El libro no está en la base: las citas no se revisaron." if faltan is None else
          f"{len(citas())} citas, {len(citas()) - len(faltan)} textuales en su página." + "".join(f"\n  Falta: {f}" for f in faltan))
