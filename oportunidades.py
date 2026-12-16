"""
Buscador de oportunidades: aplica a las empresas del S&P 500 las leyes de Warren Buffett que se pueden medir con
números (leyes.py) y calcula su valor con las ganancias del dueño descontadas, como en The Warren Buffett Way.

    .venv\\Scripts\\python.exe oportunidades.py      # descarga o renueva los datos (unos minutos)

Fuentes, sin claves ni registro:
    Wikipedia                 lista de empresas del S&P 500, con sector GICS y número CIK de la SEC
    SEC EDGAR (companyfacts)  estados financieros anuales de los informes 10-K (XBRL)
    Yahoo Finance             precios diarios y divisiones de acciones (splits)
    FRED                      rendimiento del bono del Tesoro a 10 años (DGS10), para la tasa de descuento

Los datos quedan en datos/oportunidades/ (fuera de git). Es un filtro para decidir qué estudiar, no una
recomendación de compra: lo que no se mide con números (entender el negocio, el foso, la honestidad de los
directivos) hay que revisarlo a mano con las preguntas de cada ley.
"""
import datetime as dt
import gzip
import io
import json
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pandas as pd

import mercado as mk
from archivos import reemplazo
from datos_yahoo import yf

CARPETA = Path(__file__).resolve().parent / "datos" / "oportunidades"
# La SEC pide identificar el programa; no se envían datos personales
AGENTE_SEC = "LongX-research/1.0"
AGENTE_WEB = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
LISTA_SP500 = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
ANIOS = 10                       # años de historia que se evalúan
SECTORES_EXCLUIDOS = ("Real Estate",)   # su depreciación no es un gasto real: las ganancias del dueño no se miden igual
# En las financieras (bancos, aseguradoras, gestoras) la deuda es materia prima y no hay ganancias del dueño: se miden
# con menos pruebas y se valoran por su utilidad, como Wells Fargo en el libro. Estas industrias del mismo sector son
# empresas de servicios (Visa, Moody's, Aon) y se miden como las demás.
SECTOR_FINANCIERO = "Financials"
FINANCIERAS_DE_SERVICIOS = ("Transaction & Payment Processing Services", "Financial Exchanges & Data", "Insurance Brokers")
# Sectores de Yahoo Finance con su nombre GICS, para las empresas que no están en el S&P 500
SECTORES_YAHOO = {"Technology": "Information Technology", "Healthcare": "Health Care", "Financial Services": "Financials",
                  "Consumer Cyclical": "Consumer Discretionary", "Consumer Defensive": "Consumer Staples",
                  "Basic Materials": "Materials"}
INDUSTRIAS_YAHOO = {"Financial Data & Stock Exchanges": "Financial Exchanges & Data", "Insurance Brokers": "Insurance Brokers"}
TICKERS_SEC = "https://www.sec.gov/files/company_tickers.json"
NOTAS = {"BRK-B": "Su utilidad neta incluye las ganancias no realizadas de su cartera de acciones, que suben y bajan con la "
                  "bolsa: Buffett pedía mirar la utilidad operativa."}
# Empresas que cambiaron de número CIK al reorganizarse: su historia sigue en la SEC con el número anterior
CIK_ANTERIORES = {2115436: 34088,    # ExxonMobil (2026)
                  2012383: 1364742,  # BlackRock (2024)
                  1841666: 6769,     # APA, antes Apache (2021)
                  1835632: 1058057,  # Marvell (2021)
                  1811074: 97517,    # Texas Pacific Land (2021)
                  1996862: 1144519}  # Bunge (2023)

# Concepto XBRL de cada dato, en orden de preferencia: las empresas cambian de concepto con los años. En una tupla
# se suma el primero más los demás que estén (Alliant y EOG reparten su inversión en dos). Tipos:
#   "flujo"  dato del año (estado de resultados o de flujos); para cada año, el primer concepto que esté
#   "saldo"  dato del balance al cierre del año; igual que el anterior
#   "mayor"  el mayor de los conceptos: cada empresa etiqueta la deuda a su manera (PulteGroup usa LongTermDebt para una
#            partida menor y NotesPayable para sus bonos)
#   "uno"    un solo concepto para toda la serie: las acciones diluidas y las emitidas no se pueden comparar entre sí
CONCEPTOS = {
    "ingresos": ("flujo", ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                           "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet",
                           "SalesRevenueGoodsNet"]),
    "utilidad": ("flujo", ["NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss"]),
    "dya": ("flujo", ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
                      "DepreciationAmortizationAndAccretionNet", "Depreciation",
                      "CostOfGoodsAndServicesSoldDepreciationAndAmortization"]),
    "capex": ("flujo", ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
                        "PaymentsToExploreAndDevelopOilAndGasProperties",
                        ("PaymentsToAcquireOilAndGasPropertyAndEquipment", "PaymentsToAcquireOtherPropertyPlantAndEquipment"),
                        "PaymentsForProceedsFromProductiveAssets", "PaymentsForCapitalImprovements",
                        ("PaymentsToAcquireOtherPropertyPlantAndEquipment", "PaymentsToAcquireOtherProductiveAssets"),
                        "PaymentsToAcquireOtherProductiveAssets"]),
    "dividendos": ("flujo", ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock", "PaymentsOfOrdinaryDividends"]),
    "recompras": ("flujo", ["PaymentsForRepurchaseOfCommonStock"]),
    "acciones": ("uno", ["WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfSharesOutstandingBasic",
                         "CommonStockSharesOutstanding"]),
    "patrimonio": ("saldo", ["StockholdersEquity",
                             "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"]),
    "deuda": ("mayor", ["LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations", "LongTermDebt",
                        "SeniorNotes", "NotesPayable"]),
}

# Pruebas automáticas: clave -> (nombre corto, qué mide). Las leyes las citan por la clave.
PRUEBAS = {
    "ganancias": ("Ganó todos los años", "Utilidad neta positiva en cada uno de los últimos años."),
    "roe": ("ROE ≥ 20 %, nunca < 15 %",
            "Retorno sobre el patrimonio al inicio de cada año: promedio de 20 % o más y ningún año bajo 15 % "
            "(la prueba de la carta de 1987)."),
    "margen": ("Margen sobre su sector", "Margen neto promedio igual o mayor que la mediana de su sector GICS en "
                                         "el S&P 500."),
    "deuda": ("Poca deuda", "Deuda de largo plazo menor o igual a 3 años de utilidad neta (promedio de los últimos 3)."),
    "dueno": ("Ganancias del dueño crecen", "Ganancias del dueño positivas todos los años y mayores al final que al "
                                            "principio (promedios de 3 años)."),
    "dolar": ("US$1 retenido → US$1 de valor", "El valor de mercado subió al menos lo que la empresa retuvo (utilidad "
                                               "menos dividendos) en el periodo."),
    "acciones": ("No diluye", "Hoy hay igual o menos acciones que al inicio del periodo (ajustado por splits)."),
    "valor": ("Valor calculado", "Ganancias del dueño descontadas en dos etapas, como en el libro."),
    "compra": ("Margen de seguridad", "El precio está bajo el valor calculado, con el descuento exigido."),
}
FALLAS_MAX = 0.10   # con más empresas sin respuesta que esto, la descarga se descarta y queda la copia anterior

CALIDAD = ["ganancias", "roe", "margen", "deuda", "dueno", "dolar", "acciones"]
CALIDAD_FINANCIERAS = ["ganancias", "roe", "dolar", "acciones"]

_ARCHIVOS = {n: CARPETA / f"{n}.parquet" for n in ("empresas", "anual", "cierres", "splits")}


# ------------------------------------------------------------------------------
# Descarga
# ------------------------------------------------------------------------------
_turno = threading.Lock()
_ultimo = [0.0]


def _bajar(url, agente, intentos=3):
    """Contenido de una URL (descomprime gzip). Con la SEC espacia las consultas: pide menos de 10 por segundo."""
    for i in range(intentos):
        if "sec.gov" in url:
            with _turno:
                espera = _ultimo[0] + 0.15 - time.monotonic()
                if espera > 0:
                    time.sleep(espera)
                _ultimo[0] = time.monotonic()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": agente, "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=60) as r:
                datos = r.read()
            return gzip.decompress(datos) if datos[:2] == b"\x1f\x8b" else datos
        except urllib.error.HTTPError as e:
            if e.code == 404 or i == intentos - 1:
                raise
        except OSError:
            if i == intentos - 1:
                raise
        time.sleep(2 * (i + 1))


def universo():
    """Empresas del S&P 500: ticker (formato Yahoo), empresa, sector, industria, cik. Una fila por empresa: de las que
    tienen dos clases de acciones (GOOGL y GOOG) queda la primera."""
    tablas = pd.read_html(io.StringIO(_bajar(LISTA_SP500, AGENTE_WEB).decode("utf-8")))
    t = next(x for x in tablas if {"Symbol", "Security", "GICS Sector", "CIK"} <= set(x.columns))
    t = pd.DataFrame({"ticker": t["Symbol"].str.replace(".", "-", regex=False), "empresa": t["Security"],
                      "sector": t["GICS Sector"], "industria": t["GICS Sub-Industry"], "cik": t["CIK"].astype(int)})
    return t.drop_duplicates("cik").reset_index(drop=True)


def _serie(gaap, nombre, tipo):
    """{fin del año fiscal: (valor, fecha de presentación)} de un concepto en los informes 10-K. De cada año queda la
    presentación más reciente. Con una tupla de conceptos, el primero más los demás que estén ese año."""
    if isinstance(nombre, tuple):
        partes = [_serie(gaap, n, tipo) for n in nombre]
        return {fin: (sum(p[fin][0] for p in partes if fin in p), max(p[fin][1] for p in partes if fin in p))
                for fin in partes[0]}
    serie = {}
    unidades = gaap.get(nombre, {}).get("units", {})
    for x in unidades.get("USD") or unidades.get("shares") or []:
        if x.get("form") not in ("10-K", "10-K/A"):
            continue
        if "start" in x:
            dias = (dt.date.fromisoformat(x["end"]) - dt.date.fromisoformat(x["start"])).days
            if not 350 <= dias <= 380:   # años de 52 o 53 semanas incluidos; fuera los trimestres
                continue
        elif tipo == "flujo":
            continue
        if x["end"] not in serie or x["filed"] > serie[x["end"]][1]:
            serie[x["end"]] = (x["val"], x["filed"])
    return serie


def _anual(hechos):
    """Tabla anual (una fila por cierre de año fiscal) con los datos de CONCEPTOS, de los informes 10-K."""
    gaap = hechos.get("facts", {}).get("us-gaap", {})
    series = {clave: [_serie(gaap, n, tipo) for n in nombres] for clave, (tipo, nombres) in CONCEPTOS.items()}
    fines = sorted(set().union(*series["utilidad"]))   # los cierres de año fiscal salen de la utilidad
    if not fines:
        return pd.DataFrame()
    columnas = {}
    for clave, (tipo, _) in CONCEPTOS.items():
        candidatas = series[clave]
        if tipo == "uno":
            # El concepto preferido, salvo que no llegue a los últimos dos años o cubra menos de 5 (Alphabet informa las
            # acciones diluidas solo desde 2022): entonces, el que cubra más años
            recientes = fines[-ANIOS:]
            cubre = [sum(f in s for f in recientes) if any(f in s for f in recientes[-2:]) else 0 for s in candidatas]
            elegida = next((s for s, n in zip(candidatas, cubre) if n >= min(5, len(recientes))),
                           candidatas[int(np.argmax(cubre))])
            candidatas = [elegida]
        valores = {}
        for fin in fines:
            hay = [s[fin] for s in candidatas if fin in s]
            if hay:
                valores[fin] = max(hay) if tipo == "mayor" else hay[0]
        columnas[clave] = pd.Series({f: v[0] for f, v in valores.items()}, dtype=float).reindex(fines)
        if clave == "acciones":
            columnas["acciones_presentadas"] = pd.Series({f: v[1] for f, v in valores.items()}, dtype=object).reindex(fines)
    tabla = pd.DataFrame(columnas)
    # Algunas empresas etiquetan la cantidad de acciones en millones (McDonald's: 741.3): ninguna del índice tiene
    # menos de un millón de acciones
    tabla["acciones"] = tabla["acciones"].where(tabla["acciones"] >= 1e6, tabla["acciones"] * 1e6)
    tabla.index = pd.to_datetime(tabla.index)
    tabla = tabla.sort_index().rename_axis("fin").reset_index()
    # Un mismo año puede venir con dos cierres a pocos días (Deere: 30 y 31 de octubre): se unen en uno
    anio = (tabla["fin"].diff().dt.days > 20).cumsum()
    return tabla.groupby(anio).last().reset_index(drop=True) if anio.nunique() < len(tabla) else tabla


def _ultimos_12_meses(hechos):
    """(utilidad neta de los últimos 12 meses, cierre del trimestre) según el último 10-Q, o (None, None) si no hay uno
    posterior al último informe anual: año fiscal + lo que va del año nuevo - el mismo tramo del año anterior."""
    gaap = hechos.get("facts", {}).get("us-gaap", {})
    for nombre in CONCEPTOS["utilidad"][1]:
        datos = []
        for x in gaap.get(nombre, {}).get("units", {}).get("USD", []):
            if "start" in x and x.get("form") in ("10-K", "10-K/A", "10-Q", "10-Q/A"):
                ini, fin = dt.date.fromisoformat(x["start"]), dt.date.fromisoformat(x["end"])
                datos.append((fin, (fin - ini).days, x["filed"], ini, x["val"], x["form"][:4]))
        anuales = [x for x in datos if x[5] == "10-K" and 350 <= x[1] <= 380]
        if not anuales:
            continue
        anual = max(anuales)
        # Lo acumulado desde que empezó el año fiscal en curso: de las cifras del último trimestre, la de más días
        curso = [x for x in datos if x[5] == "10-Q" and x[0] > anual[0] and abs((x[3] - anual[0]).days) <= 7]
        if not curso:
            return None, None
        ultimo = max(curso)
        previos = [x for x in datos if abs((ultimo[0] - x[0]).days - 364) <= 8 and abs(x[1] - ultimo[1]) <= 8]
        if not previos:
            return None, None
        return float(anual[4] + ultimo[4] - max(previos, key=lambda x: x[2])[4]), ultimo[0]
    return None, None


def _fecha(dia):
    return f"{dt.date.fromisoformat(dia):%d-%m-%Y}"


def millones(x):
    return f"{'−' if x < 0 else ''}US${abs(x) / 1e6:,.0f} M".replace(",", ".")


def trimestre(hechos):
    """Último trimestre informado frente al mismo del año anterior: cierre, presentado, ingresos, utilidad y deuda, con su
    valor de un año antes en `*_antes`. Lo que falte queda en None. Vacío si no hay ninguno.

    El cuarto trimestre no tiene informe propio: después del 10-K, el último sigue siendo el tercero."""
    gaap, salida = hechos.get("facts", {}).get("us-gaap", {}), {}
    for clave in ("ingresos", "utilidad"):
        series = []
        for concepto in CONCEPTOS[clave][1]:
            serie = {}
            for x in gaap.get(concepto, {}).get("units", {}).get("USD", []):
                if "start" in x and 80 <= (dt.date.fromisoformat(x["end"]) - dt.date.fromisoformat(x["start"])).days <= 100:
                    if x["end"] not in serie or x["filed"] >= serie[x["end"]][1]:
                        serie[x["end"]] = (float(x["val"]), x["filed"])
            if serie:
                series.append(serie)
        if not series:
            continue
        serie = max(series, key=max)
        fin = max(serie)
        if salida.setdefault("cierre", fin) != fin:
            if fin < salida["cierre"]:
                continue
            salida = {"cierre": fin}   # las ventas con una etiqueta que la empresa dejó de usar: vale lo más nuevo
        salida[clave] = serie[fin][0]
        salida[f"{clave}_antes"] = next((v for f, (v, _) in serie.items() if _un_anio_antes(f, fin)), None)
        salida["presentado"] = max([serie[fin][1], *filter(None, [salida.get("presentado")])])
    if not salida:
        return {}
    # La deuda de hoy y la de hace un año se comparan con el mismo concepto
    pares = []
    for concepto in CONCEPTOS["deuda"][1]:
        saldos = {x["end"]: float(x["val"]) for x in gaap.get(concepto, {}).get("units", {}).get("USD", [])}
        if salida["cierre"] in saldos:
            antes = next((v for f, v in saldos.items() if _un_anio_antes(f, salida["cierre"])), None)
            pares.append((antes is not None, saldos[salida["cierre"]], antes))
    if pares:
        _, salida["deuda"], salida["deuda_antes"] = max(pares, key=lambda x: x[:2])
    return {c: salida.get(c) for c in ("cierre", "presentado", "ingresos", "ingresos_antes", "utilidad", "utilidad_antes",
                                       "deuda", "deuda_antes")}


def _un_anio_antes(fecha, fin):
    return abs((dt.date.fromisoformat(fin) - dt.date.fromisoformat(fecha)).days - 365) <= 8


def _ultimo_trimestre(gaap):
    """Frase con las ventas y la utilidad del último trimestre informado y las del mismo trimestre del año anterior."""
    partes, cierre = [], None
    for clave, nombre in (("ingresos", "ventas"), ("utilidad", "utilidad neta")):
        series = []
        for concepto in CONCEPTOS[clave][1]:
            serie = {}
            for x in gaap.get(concepto, {}).get("units", {}).get("USD", []):
                if "start" in x and 80 <= (dt.date.fromisoformat(x["end"]) - dt.date.fromisoformat(x["start"])).days <= 100:
                    serie[x["end"]] = x["val"]
            if serie:
                series.append(serie)
        if not series:
            continue
        serie = max(series, key=max)
        fin = max(serie)
        if cierre not in (None, fin):
            continue
        cierre = fin
        antes = next((v for f, v in serie.items()
                      if abs((dt.date.fromisoformat(fin) - dt.date.fromisoformat(f)).days - 365) <= 8), None)
        partes.append(f"{nombre} {millones(serie[fin])}" + (f" ({millones(antes)} un año antes)" if antes is not None else ""))
    return f"Último trimestre, al {_fecha(cierre)}: {' y '.join(partes)}." if partes else ""


def motivo_sin_anuales(hechos):
    """Por qué una empresa no tiene estados financieros anuales que medir, según los datos de la SEC."""
    taxonomias = hechos.get("facts", {})
    formularios = {x.get("form", "") for t in taxonomias.values() for c in t.values() for u in c["units"].values() for x in u}
    for anual in ("20-F", "40-F"):
        if anual in formularios:
            return (f"Empresa extranjera: presenta el informe {anual} en vez del 10-K, muchas veces en otra moneda y con otras "
                    "normas contables. Por ahora LongX no lo mide.")
    if "10-Q" in formularios and "10-K" not in formularios:
        return ("Empresa nueva en la bolsa: solo ha presentado informes trimestrales. Las pruebas necesitan al menos 5 años de "
                "informes anuales (10-K). " + _ultimo_trimestre(taxonomias.get("us-gaap", {}))).strip()
    return "La SEC no tiene sus estados financieros anuales en dólares y en el formato que usan las pruebas."


def _hechos(cik, intentos=3):
    """Datos XBRL de una empresa. Si se reorganizó, se suman los informes de su número CIK anterior presentados antes del
    primer 10-K con el número nuevo: la empresa anterior puede seguir informando después, pero ya como filial (Apache)."""
    def bajar(n):
        return json.loads(_bajar(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{n:010d}.json", AGENTE_SEC, intentos))
    hechos = bajar(cik)
    if cik in CIK_ANTERIORES:
        propios = hechos.setdefault("facts", {}).setdefault("us-gaap", {})
        corte = min((x["filed"] for v in propios.values() for datos in v["units"].values() for x in datos
                     if x.get("form") == "10-K"), default="9999")
        for nombre, v in bajar(CIK_ANTERIORES[cik])["facts"]["us-gaap"].items():
            unidades = propios.setdefault(nombre, {"units": {}})["units"]
            for u, datos in v["units"].items():
                unidades[u] = [x for x in datos if x["filed"] < corte] + unidades.get(u, [])
    return hechos


def _completar_acciones(tabla, ticker):
    """Acciones en circulación según Yahoo Finance para las pocas empresas que no las informan en un concepto común
    (Visa, Constellation, Berkshire): el último dato anterior a cada cierre de año fiscal."""
    sf = yf.Ticker(ticker).get_shares_full(start=f"{tabla['fin'].iloc[-ANIOS:].iloc[0] - pd.DateOffset(months=6):%Y-%m-%d}")
    if sf is None or not len(sf):
        return tabla
    sf = sf.groupby(pd.to_datetime(sf.index).tz_localize(None).normalize()).last().sort_index()
    fechas = [sf.index[sf.index <= f + pd.Timedelta(days=45)] for f in tabla["fin"]]
    fechas = [x[-1] if len(x) and x[-1] >= f - pd.Timedelta(days=200) else None for x, f in zip(fechas, tabla["fin"])]
    return tabla.assign(acciones=[float(sf[x]) if x is not None else np.nan for x in fechas],
                        acciones_presentadas=[f"{x:%Y-%m-%d}" if x is not None else None for x in fechas])


def _tabla_empresa(e, hechos=None):
    """Tabla anual de una empresa de universo(), con las correcciones que dependen de ella. `hechos` evita otra descarga."""
    hechos = _hechos(e.cik) if hechos is None else hechos
    tabla = _anual(hechos)
    if tabla.empty:
        tabla.attrs["motivo"] = motivo_sin_anuales(hechos)
        return tabla
    tabla.attrs["ultimos_12_meses"] = _ultimos_12_meses(hechos)
    if tabla["acciones"].tail(2).isna().all():
        try:
            tabla = _completar_acciones(tabla, e.ticker)
        except Exception:
            pass   # sin acciones no hay valor por acción, pero el resto de las pruebas sirve
    # Una eléctrica invierte más de lo que deprecia. En los años en que lo etiquetado es mucho menos (AEP, Entergy) es una
    # partida suelta y no la inversión total: mejor sin dato que con unas ganancias del dueño infladas
    if e.sector == "Utilities":
        tabla["capex"] = tabla["capex"].where(~(tabla["capex"] < 0.3 * tabla["dya"]))
    return tabla


def _precios(tickers, inicio):
    """(cierres diarios, divisiones de acciones) de Yahoo Finance. Los cierres vienen ajustados por splits pero no
    por dividendos."""
    raw = yf.download(tickers, start=inicio, auto_adjust=False, actions=True, progress=False, threads=8, timeout=8)
    if raw is None or raw.empty or "Close" not in raw:
        raise ValueError("Yahoo Finance no devolvió cotizaciones.")
    cierres = raw["Close"].where(np.isfinite(raw["Close"]) & raw["Close"].gt(0)).dropna(how="all", axis=1)
    if cierres.empty:
        raise ValueError("Yahoo Finance no devolvió cierres válidos.")
    if "Stock Splits" not in raw:
        raise ValueError("Yahoo Finance devolvió cotizaciones sin datos de divisiones de acciones.")
    acciones = raw["Stock Splits"].reindex_like(cierres)
    # Cada cierre válido debe venir con el dato de splits. Yahoo indica cero en las sesiones sin eventos.
    completos = (acciones.notna() | cierres.isna()).all(axis=0)
    cierres = cierres.loc[:, completos].dropna(how="all").sort_index()
    if cierres.empty:
        raise ValueError("Yahoo Finance no devolvió cierres con datos de divisiones de acciones.")
    acciones = acciones.reindex(columns=cierres.columns)
    cierres.index = pd.to_datetime(cierres.index).tz_localize(None)
    sp = (acciones.where(acciones.gt(0)).rename_axis(index="fecha", columns="ticker")
          .stack(future_stack=True).dropna().rename("ratio").reset_index())
    sp["fecha"] = pd.to_datetime(sp["fecha"]).dt.tz_localize(None)
    return cierres, sp


def _capitalizacion(ticker):
    try:
        return float(yf.Ticker(ticker).fast_info["marketCap"])
    except Exception:
        return np.nan


def actualizar(progreso=None, *, obtener_universo=None, carpeta=None):
    """Descarga todo (unos minutos) y devuelve la lista de errores. `progreso(hechos, total, texto)` es opcional.

    Si una empresa falla, conserva sus estados financieros de la copia anterior. Si fallan demasiadas, lanza ValueError sin
    tocar la copia: una fuente caída no debe reemplazar datos buenos."""
    destino = CARPETA if carpeta is None else carpeta
    archivos = _ARCHIVOS if carpeta is None else {n: destino / a.name for n, a in _ARCHIVOS.items()}
    destino.mkdir(parents=True, exist_ok=True)
    aviso = progreso or (lambda i, n, t: None)
    aviso(0, 1, "Lista de empresas")
    empresas = (obtener_universo or universo)()
    errores, tablas, fallas, recientes = [], [], [], {}
    guardadas, recientes_guardados = {}, {}
    if all(a.exists() for a in archivos.values()):
        previas, anual = (pd.read_parquet(archivos[n]) for n in ("empresas", "anual"))
        guardadas = dict(tuple(anual.groupby("cik")))
        if "utilidad_12m" in previas:
            recientes_guardados = {e.cik: (e.utilidad_12m, e.fin_12m) for e in previas.itertuples()}
    with ThreadPoolExecutor(max_workers=4) as grupo:
        tareas = {grupo.submit(_tabla_empresa, e): e for e in empresas.itertuples()}
        for i, t in enumerate(as_completed(tareas)):
            e = tareas[t]
            aviso(i, len(tareas), f"Estados financieros de {e.empresa}")
            try:
                tabla = t.result()
                if tabla.empty:
                    errores.append(f"{e.ticker}: todavía no presenta un informe anual (10-K) en la SEC")
                else:
                    recientes[e.cik] = tabla.attrs.pop("ultimos_12_meses", (None, None))
                    tablas.append(tabla.assign(cik=e.cik))
            except Exception as ex:
                fallas.append(e.ticker)
                texto = f"{e.ticker}: {ex}"
                if e.cik in guardadas:
                    tablas.append(guardadas[e.cik])
                    recientes[e.cik] = recientes_guardados.get(e.cik, (None, None))
                    texto += " (se conservan sus datos anteriores)"
                errores.append(texto)
    if not tablas or len(fallas) > FALLAS_MAX * len(empresas):
        raise ValueError(f"La SEC no respondió para {len(fallas)} de {len(empresas)} empresas. Se conserva la copia anterior.")
    aviso(len(empresas), len(empresas) + 1, "Precios y splits de Yahoo Finance")
    inicio = dt.date.today() - dt.timedelta(days=round(365.25 * (ANIOS + 2)))
    cierres, splits = _precios(empresas["ticker"].tolist(), inicio)
    sin_precio = sorted(set(empresas["ticker"]) - set(cierres.columns))
    if len(sin_precio) > FALLAS_MAX * len(empresas):
        raise ValueError(f"Yahoo Finance no devolvió precios para {len(sin_precio)} de {len(empresas)} empresas. "
                         "Se conserva la copia anterior.")
    if sin_precio:
        errores.append("Sin precios en Yahoo: " + ", ".join(sin_precio))
    aviso(len(empresas), len(empresas) + 1, "Valor de mercado según Yahoo Finance")
    with ThreadPoolExecutor(max_workers=6) as grupo:
        empresas["cap_yahoo"] = list(grupo.map(_capitalizacion, empresas["ticker"]))
    # Sin este dato una empresa no entra a la estrategia: si falta en muchas, el corte del mes saldría vacío o incompleto
    sin_cap = int(empresas["cap_yahoo"].isna().sum())
    if sin_cap > FALLAS_MAX * len(empresas):
        raise ValueError(f"Yahoo Finance no devolvió el valor de mercado de {sin_cap} de {len(empresas)} empresas. "
                         "Se conserva la copia anterior.")
    empresas["utilidad_12m"] = [recientes.get(c, (None, None))[0] for c in empresas["cik"]]
    empresas["utilidad_12m"] = empresas["utilidad_12m"].astype(float)
    empresas["fin_12m"] = pd.to_datetime([recientes.get(c, (None, None))[1] for c in empresas["cik"]])
    empresas["cap_precio"] = empresas["ticker"].map(cierres.ffill().iloc[-1])   # el precio con que se compara
    finales = {"empresas": empresas.assign(actualizado=f"{dt.date.today()}"), "anual": pd.concat(tablas, ignore_index=True),
               "cierres": cierres, "splits": splits}
    with reemplazo(*(archivos[n] for n in finales)) as temporales:   # los cuatro juntos: son de la misma descarga
        for tabla, temporal in zip(finales.values(), temporales):
            tabla.to_parquet(temporal)
    return errores


def fuera_del_indice(ticker):
    """Datos de un ticker que no está en universo(), para medirlo con las mismas pruebas: {"tipo": "empresa" o "fondo",
    "datos": las cuatro tablas de cargar() solo con esa empresa, o None si no está registrada en la SEC}."""
    info = yf.Ticker(ticker).info or {}
    if not info.get("quoteType"):
        raise ValueError(f"Yahoo Finance no devolvió datos de {ticker}.")
    if info["quoteType"] != "EQUITY":
        return {"tipo": "fondo", "datos": None}
    registro = json.loads(_bajar(TICKERS_SEC, AGENTE_SEC))
    cik = next((x["cik_str"] for x in registro.values() if x["ticker"] == ticker), None)
    if cik is None:
        return {"tipo": "empresa", "datos": None}
    sector, industria = info.get("sector") or "", info.get("industry") or ""
    empresas = pd.DataFrame([{"ticker": ticker, "empresa": info.get("longName") or ticker,
                              "sector": SECTORES_YAHOO.get(sector, sector),
                              "industria": INDUSTRIAS_YAHOO.get(industria, industria), "cik": int(cik)}])
    try:
        tabla = _tabla_empresa(next(empresas.itertuples()))
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        tabla = pd.DataFrame()
    empresas["motivo"] = tabla.attrs.pop("motivo", "")
    tabla.attrs.clear()
    if tabla.empty:   # sin informes anuales: las mismas columnas, sin filas
        tabla = pd.DataFrame({"fin": pd.to_datetime([]), **{c: pd.Series(dtype=float) for c in CONCEPTOS},
                              "acciones_presentadas": pd.Series(dtype=object)})
    cierres, splits = _precios([ticker], dt.date.today() - dt.timedelta(days=round(365.25 * (ANIOS + 2))))
    empresas["cap_yahoo"] = _capitalizacion(ticker)
    empresas["cap_precio"] = cierres[ticker].dropna().iloc[-1]
    return {"tipo": "empresa", "datos": (empresas, tabla.assign(cik=int(cik)), cierres, splits)}


# ------------------------------------------------------------------------------
# Lectura
# ------------------------------------------------------------------------------
def disponible():
    return all(a.exists() for a in _ARCHIVOS.values())


def cargar():
    """(empresas, anual, cierres, splits) guardados por actualizar()."""
    return tuple(pd.read_parquet(_ARCHIVOS[n]) for n in ("empresas", "anual", "cierres", "splits"))


def precios_hoy(tickers, desde):
    """Cotizaciones de la última sesión de Yahoo y splits de los tickers con precio en esa sesión."""
    cierres, splits = _precios(list(tickers), desde - dt.timedelta(days=7))
    precios = cierres.iloc[-1].dropna()
    return precios, cierres.index[-1], splits[splits["ticker"].isin(precios.index)]


def tasa_descuento():
    """(tasa, rendimiento del bono a 10 años, fecha). La regla del libro (p. 149 del PDF): la tasa del bono del
    Tesoro, salvo que rinda menos de 7 %; entonces 10 %."""
    bono, fecha = mk.bono_10_anios()
    return (0.10 if bono < 0.07 else bono), bono, fecha


# ------------------------------------------------------------------------------
# Evaluación
# ------------------------------------------------------------------------------
def valor_dos_etapas(base, crecimiento, tasa, crecimiento_final, anios=10):
    """Valor presente de las ganancias del dueño: `anios` años creciendo a `crecimiento` y después, para siempre,
    a `crecimiento_final` (modelo de dos etapas del libro, tabla 8.1)."""
    flujos = base * (1 + crecimiento) ** np.arange(1, anios + 1)
    descuento = (1 + tasa) ** np.arange(1, anios + 1)
    residual = flujos[-1] * (1 + crecimiento_final) / (tasa - crecimiento_final)
    return float((flujos / descuento).sum() + residual / descuento[-1])


def crecimiento_implicito(valor_mercado, base, tasa, crecimiento_final, anios=10):
    """Crecimiento anual de las ganancias del dueño durante `anios` años que justifica el precio actual: el modelo de dos
    etapas al revés. None si la base no es positiva o si haría falta más de 100 % al año."""
    if not (base > 0 and valor_mercado > 0):
        return None
    bajo, alto = -0.5, 1.0
    if valor_dos_etapas(base, alto, tasa, crecimiento_final, anios) < valor_mercado:
        return None
    for _ in range(60):
        medio = (bajo + alto) / 2
        if valor_dos_etapas(base, medio, tasa, crecimiento_final, anios) < valor_mercado:
            bajo = medio
        else:
            alto = medio
    return alto


def sensibilidad(base, acciones, crecimiento_final, crecimientos, tasas):
    """Valor por acción para cada crecimiento (filas) y tasa de descuento (columnas)."""
    return pd.DataFrame({t: [valor_dos_etapas(base, g, t, crecimiento_final) / acciones for g in crecimientos]
                         for t in tasas}, index=crecimientos)


def _factor_split(splits_t, desde):
    """Multiplicador para llevar una cantidad de acciones informada en la fecha `desde` a la base de hoy."""
    return float(splits_t.loc[splits_t["fecha"] > desde, "ratio"].prod()) if len(splits_t) else 1.0


def historia(anual_e, splits_t, cierres_t=None, financiera=False, acciones_yahoo=None):
    """Serie anual de una empresa con las medidas derivadas (ROE, margen, ganancias del dueño, acciones ajustadas).
    `acciones_yahoo` son las acciones de hoy según Yahoo; solo sirven para reconocer la escala de las informadas."""
    h = anual_e.sort_values("fin").reset_index(drop=True).copy()
    h["patrimonio_inicio"] = h["patrimonio"].shift(1).fillna(h["patrimonio"])
    h["roe"] = np.where(h["patrimonio_inicio"] > 0, h["utilidad"] / h["patrimonio_inicio"], np.nan)
    h["margen"] = h["utilidad"] / h["ingresos"]
    h["dueno"] = h["utilidad"] + h["dya"] - h["capex"]
    h["retenido"] = h["utilidad"] - h["dividendos"].fillna(0)
    hoy = pd.Series([a * _factor_split(splits_t, pd.Timestamp(f)) if a > 0 and pd.notna(f) else np.nan
                     for a, f in zip(h["acciones"], h["acciones_presentadas"])], dtype=float)
    # Algunos años vienen etiquetados en miles o en millones (ConocoPhillips, Garmin): ya ajustada por splits, la
    # cantidad de acciones no cambia 100 veces en pocos años, así que se corrige a la potencia de mil más cercana
    salto = np.log10(hoy.median() / hoy)
    hoy = pd.Series(np.where(salto.abs() >= 2, hoy * 10.0 ** (np.round(salto / 3) * 3), hoy))
    # Si la mayoría de los años venía mal, todos quedan mal por igual: la escala de la empresa se decide con el valor
    # de mercado frente a las ventas, que en empresas reales va de ~0,07 a ~70 veces (centro: 2,2). Los bancos etiquetan
    # como ventas solo una parte de sus ingresos, así que en las financieras se compara con el patrimonio (centro: 1,5)
    if acciones_yahoo is not None and acciones_yahoo > 0 and hoy.notna().any():
        # Las empresas que casi no venden (IonQ, AST SpaceMobile) valen miles de veces sus ventas: ahí esa comparación falla
        veces = np.log10(acciones_yahoo / hoy.dropna().iloc[-1])
        hoy = hoy * 10.0 ** (np.round(veces / 3) * 3)
    elif cierres_t is not None:
        precio = cierres_t.dropna().reindex(h["fin"], method="ffill", tolerance=pd.Timedelta(days=10)).to_numpy()
        base, centro = (h["patrimonio"], 1.5) if financiera else (h["ingresos"], 2.2)
        veces = np.log10(precio * hoy / base.where(base > 0)).replace([np.inf, -np.inf], np.nan).median()
        if pd.notna(veces):
            hoy = hoy * 10.0 ** (np.round((np.log10(centro) - veces) / 3) * 3)
    h["acciones_hoy"] = hoy
    return h


def es_financiera(sector, industria):
    return sector == SECTOR_FINANCIERO and industria not in FINANCIERAS_DE_SERVICIOS


def evaluar(datos, hoy, tasa, crecimiento_max=0.10, crecimiento_final=0.03, margen_exigido=0.25,
            margen_sector=None):
    """Una fila por empresa con las medidas, el resultado de cada prueba (True, False o None si no se puede medir),
    el valor calculado y el margen de seguridad. `hoy` es (precio por ticker, splits recientes).
    `margen_sector` es la mediana de cada sector; hace falta si `datos` trae solo algunas empresas."""
    empresas, anual, cierres, splits = datos
    precio_hoy, splits_nuevos = hoy
    splits = pd.concat([splits, splits_nuevos]).drop_duplicates(["ticker", "fecha"])
    por_cik = dict(tuple(anual.groupby("cik")))
    por_ticker = dict(tuple(splits.groupby("ticker")))
    sin_splits = splits.iloc[0:0]
    limite = pd.Timestamp.today() - pd.DateOffset(months=21)   # sin 10-K en ese plazo, los datos están viejos
    filas = []
    for e in empresas.itertuples():
        fila = {"ticker": e.ticker, "empresa": e.empresa, "sector": e.sector, "industria": e.industria,
                "cik": e.cik, "precio": precio_hoy.get(e.ticker, np.nan), "nota": NOTAS.get(e.ticker, ""),
                "financiera": es_financiera(e.sector, e.industria)}
        filas.append(fila)
        if e.sector in SECTORES_EXCLUIDOS:
            fila["nota"] = "Sector inmobiliario: estas pruebas no aplican."
            continue
        if e.cik not in por_cik:
            fila["nota"] = getattr(e, "motivo", "") or "Empresa nueva: todavía no presenta un informe anual en la SEC."
            continue
        cap = getattr(e, "cap_yahoo", np.nan) / getattr(e, "cap_precio", np.nan)   # acciones según Yahoo
        h = historia(por_cik[e.cik], por_ticker.get(e.ticker, sin_splits), cierres.get(e.ticker), fila["financiera"], cap)
        if h["fin"].iloc[-1] < limite:
            fila["nota"] = "Su último informe anual tiene más de un año y medio."
            continue
        v = h.tail(ANIOS).reset_index(drop=True)
        fila.update(anios=len(v), ultimo_anio=v["fin"].iloc[-1])
        if len(v) < 5:
            fila["nota"] = "Menos de 5 años de historia en la SEC."
            continue
        evaluar_empresa(fila, v, cierres.get(e.ticker), tasa, crecimiento_max, crecimiento_final, margen_exigido)
        # Si las acciones del último informe no explican el valor de mercado de hoy, la empresa cambió: los números viejos
        # no la representan (tras una escisión parece una ganga falsa)
        if pd.notna(cap) and "acciones_hoy" in fila and abs(np.log(cap / fila["acciones_hoy"])) > np.log(1.25):
            fila["cambio"] = cap / fila["acciones_hoy"] - 1
            fila["nota"] = (f"Cambió desde su último informe anual: Yahoo calcula {abs(fila['cambio']):.0%} "
                            f"{'más' if fila['cambio'] > 0 else 'menos'} acciones. Revisa si hubo fusión, escisión o emisión "
                            "antes de usar estas cifras." + (" " + fila["nota"] if fila["nota"] else ""))
    r = pd.DataFrame(filas)
    # Margen frente a la mediana de su sector, entre las empresas evaluadas
    if "margen_medio" not in r:   # con pocas empresas puede que ninguna lo tenga
        r["margen_medio"] = np.nan
    r["margen_sector"] = (r.groupby("sector")["margen_medio"].transform("median") if margen_sector is None else
                          r["sector"].map(margen_sector))
    r["margen"] = np.where(r["margen_medio"].notna() & r["margen_sector"].notna(), r["margen_medio"] >= r["margen_sector"], None)
    for p in CALIDAD + ["compra"]:
        r[p] = r[p].astype(object).where(r[p].notna(), None) if p in r else None
    r["calidad"] = r[CALIDAD].apply(lambda x: sum(v is True for v in x), axis=1)
    r["medibles"] = r[CALIDAD].apply(lambda x: sum(v is not None for v in x), axis=1)
    return r


def evaluar_empresa(fila, v, cierres_t, tasa, crecimiento_max, crecimiento_final, margen_exigido):
    """Completa `fila` con las medidas de la historia `v` (últimos años) de una empresa. Las financieras no se miden por
    margen, deuda ni ganancias del dueño, y su valor es la utilidad dividida por la tasa, sin crecimiento: así valora el
    libro a Wells Fargo (p. 154 del PDF)."""
    financiera = fila["financiera"]
    u = v["utilidad"]
    fila["ganancias"] = bool((u > 0).all()) if u.notna().all() else None

    if (v["patrimonio_inicio"] > 0).all():
        fila["roe_medio"], fila["roe_minimo"] = v["roe"].mean(), v["roe"].min()
        fila["roe"] = bool(fila["roe_medio"] >= 0.20 and fila["roe_minimo"] >= 0.15)
    else:
        fila["roe"] = None
        fila["nota"] = "Patrimonio negativo en algún año (suele ser por recompras): el ROE no se puede medir."

    if not financiera and v["margen"].notna().sum() >= len(v) * 0.7:
        fila["margen_medio"] = v["margen"].mean()

    u3 = u.tail(3).mean()
    deuda = v["deuda"].dropna()
    if not financiera and len(deuda) and deuda.index[-1] >= len(v) - 2:
        # Sin deuda no hay nada que pagar, aunque la empresa pierda dinero
        fila["deuda_anios"] = 0.0 if deuda.iloc[-1] == 0 else deuda.iloc[-1] / u3 if u3 > 0 else np.inf
        fila["deuda"] = bool(fila["deuda_anios"] <= 3)
    else:
        fila["deuda"] = None

    # Ganancias del dueño: hacen falta 5 años (algunas empresas usan conceptos propios en los años antiguos)
    d = v["dueno"].dropna()
    if financiera:
        fila["dueno"] = None
        if u3 > 0:
            fila["base_valor"], fila["crecimiento_usado"], fila["valor_total"] = u3, 0.0, u3 / tasa
    elif len(d) >= 5:
        ini, fin = d.head(3).mean(), d.tail(3).mean()
        fila["dueno_ultimo"] = fila["base_valor"] = fin
        fila["dueno"] = bool((d > 0).all() and fin > ini)
        if fin > 0:
            anios = d.index[-2] - d.index[1]   # entre los centros de los dos promedios de 3 años
            crec = (fin / ini) ** (1 / anios) - 1 if ini > 0 else 0.0
            fila["crecimiento_historico"] = crec
            fila["crecimiento_usado"] = float(np.clip(crec, 0, crecimiento_max))
            fila["valor_total"] = valor_dos_etapas(fin, fila["crecimiento_usado"], tasa, crecimiento_final)
    else:
        fila["dueno"] = None

    # Acciones: primer y último año con dato, si están separados por 4 años o más y el último es reciente
    acciones = v["acciones_hoy"].dropna()
    fila["acciones"] = fila["dolar"] = None
    if len(acciones) < 2 or acciones.index[-1] < len(v) - 2:
        return
    if acciones.index[-1] - acciones.index[0] >= 4:
        fila["acciones_cambio"] = acciones.iloc[-1] / acciones.iloc[0] - 1
        fila["acciones"] = bool(fila["acciones_cambio"] <= 0.01)
    if pd.isna(fila["precio"]):
        return
    fila["acciones_hoy"] = acciones.iloc[-1]
    fila["valor_mercado"] = fila["precio"] * acciones.iloc[-1]
    if u3 > 0:
        fila["precio_utilidad"] = fila["valor_mercado"] / u3
    if fila.get("base_valor", 0) > 0:
        fila["rendimiento"] = fila["base_valor"] / fila["valor_mercado"]
        if not financiera:
            fila["crecimiento_implicito"] = crecimiento_implicito(fila["valor_mercado"], fila["base_valor"], tasa,
                                                                  crecimiento_final)

    # Regla del dólar: valor de mercado al cierre del primer año con acciones contra hoy, frente a lo retenido
    # (utilidad menos dividendos) en los años siguientes
    i0 = acciones.index[0]
    precio_inicio = cierres_t.loc[:v["fin"].iloc[i0]].dropna() if cierres_t is not None else []
    if len(v) - 1 - i0 >= 4 and len(precio_inicio):
        retenido = v["retenido"].iloc[i0 + 1:].sum()
        fila["retenido"], fila["dolar_desde"] = retenido, v["fin"].iloc[i0].year
        if retenido > 0:
            aumento = fila["valor_mercado"] - precio_inicio.iloc[-1] * acciones.iloc[0]
            fila["dolar_por_dolar"] = aumento / retenido
            fila["dolar"] = bool(fila["dolar_por_dolar"] >= 1)

    if "valor_total" in fila:
        fila["valor_accion"] = fila["valor_total"] / acciones.iloc[-1]
        fila["precio_maximo"] = fila["valor_accion"] * (1 - margen_exigido)
        fila["margen_seguridad"] = 1 - fila["precio"] / fila["valor_accion"]
        fila["compra"] = bool(fila["margen_seguridad"] >= margen_exigido)


if __name__ == "__main__":
    errores = actualizar(lambda i, n, t: print(f"[{i + 1}/{n}] {t}", flush=True))
    print(f"\nListo. Datos en {CARPETA}.")
    for e in errores:
        print("  Error ·", e)
