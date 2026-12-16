"""
Valuación y rendimiento de largo plazo del S&P 500 para la página Inversión.

Fuentes, sin claves ni registro:
    Robert Shiller (shillerdata.com)  precio, dividendos, utilidades, IPC, bono a 10 años y CAPE mensuales desde 1871
    FRED                              acciones de empresas no financieras (NCBEILQ027S) y PIB (GDP), trimestrales

Los datos quedan en datos/mercado/ (fuera de git) y se renuevan cada DIAS_CACHE días; si la fuente no responde, se usa
la última copia. Los precios de Shiller son promedios de cada mes, no cierres: suavizan las caídas de pocos días.

    .venv\\Scripts\\python.exe mercado.py      # renueva los datos y muestra un resumen
"""
import io
import re
import time
import urllib.request
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import pandas as pd

CARPETA = Path(__file__).resolve().parent / "datos" / "mercado"
AGENTE = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
SITIO_SHILLER = "https://shillerdata.com/"
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={}"
TESORO = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
          "daily-treasury-rates.csv/{anio}/all?type=daily_treasury_yield_curve&field_tdr_date_value={anio}&_format=csv")
DIAS_CACHE = 7
HORIZONTES = (1, 3, 5, 10, 15, 20, 30)   # años
GRUPOS_CAPE = 5


# ------------------------------------------------------------------------------
# Descarga
# ------------------------------------------------------------------------------
def _bajar(url, agente=None, intentos=3, timeout=60):
    """Contenido de una URL. `agente` solo para los sitios que lo necesitan: FRED no responde si se le envía el de un
    navegador."""
    pedido = urllib.request.Request(url, headers={"User-Agent": agente} if agente else {})
    for i in range(intentos):
        try:
            with urllib.request.urlopen(pedido, timeout=timeout) as r:
                return r.read()
        except OSError:
            if i == intentos - 1:
                raise
            time.sleep(3 * (i + 1))


def _con_cache(nombre, bajar, dias=DIAS_CACHE):
    """(datos, aviso): la copia guardada si es reciente; si no, la descarga, o la copia vieja si la descarga falla."""
    archivo = CARPETA / f"{nombre}.parquet"
    if archivo.exists() and time.time() - archivo.stat().st_mtime < dias * 86400:
        return pd.read_parquet(archivo), None
    try:
        datos = bajar()
    except Exception as e:
        if archivo.exists():
            fecha = pd.Timestamp(archivo.stat().st_mtime, unit="s")
            return pd.read_parquet(archivo), f"No se pudo renovar ({e}); se usa la copia del {fecha:%d-%m-%Y}."
        raise
    CARPETA.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=CARPETA, delete=False) as temporal:
        pendiente = Path(temporal.name)
    try:
        datos.to_parquet(pendiente)
        pendiente.replace(archivo)
    finally:
        pendiente.unlink(missing_ok=True)
    return datos, None


def _leer_shiller(contenido):
    """Hoja Data del Excel de Shiller: una fila por mes, con los datos que usa la página."""
    t = pd.read_excel(io.BytesIO(contenido), sheet_name="Data", header=None, engine="calamine")
    fila = next(i for i in range(20) if str(t.iat[i, 0]).strip() == "Date")
    rotulos = [str(x).strip() for x in t.iloc[fila]]
    columnas = {"P": "precio", "D": "dividendo", "E": "utilidad", "CPI": "ipc", "Rate GS10": "bono", "CAPE": "cape"}
    t = t.iloc[fila + 1:, [0] + [rotulos.index(c) for c in columnas]].set_axis(["fecha", *columnas.values()], axis=1)
    t = t.apply(pd.to_numeric, errors="coerce").dropna(subset=["fecha", "precio", "ipc"])
    # 2026.1 es octubre de 2026: la fecha es año.mes con dos decimales
    t.index = pd.DatetimeIndex([pd.Timestamp(int(f"{f:.2f}"[:4]), int(f"{f:.2f}"[5:]), 1) for f in t.pop("fecha")], name="mes")
    esperado = pd.date_range(t.index[0], t.index[-1], freq="MS")
    if len(t) < 1800 or not t.index.equals(esperado):
        raise ValueError("el archivo de Shiller no tiene el formato esperado")
    return t


def _bajar_shiller():
    pagina = _bajar(SITIO_SHILLER, AGENTE).decode("utf-8", "replace")
    enlace = re.search(r'(?:https?:)?//[^"\'\s<>]+/ie_data\.xls[^"\'\s<>]*', pagina)
    if enlace is None:
        raise ValueError("no se encontró ie_data.xls en shillerdata.com")
    url = enlace[0].replace("&amp;", "&")
    return _leer_shiller(_bajar("https:" + url if url.startswith("//") else url, AGENTE))


def _bajar_buffett():
    """Valor de las acciones de empresas no financieras de EE. UU. dividido por el PIB, por trimestre."""
    series = []
    for s in ("NCBEILQ027S", "GDP"):
        x = pd.read_csv(io.BytesIO(_bajar(FRED.format(s))), index_col=0, parse_dates=True).iloc[:, 0]
        series.append(pd.to_numeric(x, errors="coerce").rename(s))
    t = pd.concat(series, axis=1).dropna()
    return pd.DataFrame({"indicador": t["NCBEILQ027S"] / 1000 / t["GDP"]}).rename_axis("trimestre")   # millones / miles de M


def shiller():
    """(datos mensuales con los índices acumulados, aviso o None)."""
    t, aviso = _con_cache("shiller", _bajar_shiller)
    return acumular(t), aviso


def indicador_buffett():
    return _con_cache("buffett", _bajar_buffett)


def _bajar_bono_10_anios():
    hoy = pd.Timestamp.today().normalize()
    desde = hoy - pd.Timedelta(days=7)
    fuentes = [(TESORO.format(anio=hoy.year), "10 Yr", "%m/%d/%Y"),
               (FRED.format("DGS10") + f"&cosd={desde:%Y-%m-%d}", "DGS10", "%Y-%m-%d")]
    if desde.year != hoy.year:
        fuentes.append((TESORO.format(anio=desde.year), "10 Yr", "%m/%d/%Y"))
    for url, columna, formato in fuentes:
        try:
            tabla = pd.read_csv(io.BytesIO(_bajar(url, intentos=1, timeout=8)), index_col=0)
            bono = pd.to_numeric(tabla[columna], errors="coerce").rename("bono") / 100
            bono.index = pd.to_datetime(bono.index, format=formato, errors="coerce")
            bono = bono[bono.index.notna()].sort_index().loc[desde:hoy].dropna()
            if not bono.empty:
                return bono.to_frame()
        except (OSError, ValueError, KeyError):
            continue
    raise ValueError("El Tesoro y FRED no devolvieron un rendimiento reciente a 10 años.")


def bono_10_anios():
    """Último rendimiento oficial disponible y fecha, con respaldo local de hasta siete días."""
    datos, _ = _con_cache("bono_10_anios", _bajar_bono_10_anios, dias=0.5)
    fecha = datos.index[-1]
    if (pd.Timestamp.today().normalize() - fecha).days > 7:
        raise ValueError("El último rendimiento guardado del Tesoro a 10 años tiene más de siete días.")
    return float(datos["bono"].iloc[-1]), fecha


# ------------------------------------------------------------------------------
# Cálculos
# ------------------------------------------------------------------------------
def acumular(t):
    """Agrega el valor acumulado de 1 invertido al inicio: `nominal`, con dividendos reinvertidos, y `real`, además
    descontada la inflación. Los dividendos de los últimos meses todavía no están publicados: se usa el último."""
    t = t.copy()
    dividendo = t["dividendo"].ffill() / 12   # Shiller publica el dividendo anual de cada mes
    t["nominal"] = ((t["precio"] + dividendo) / t["precio"].shift(1)).fillna(1).cumprod()
    t["real"] = t["nominal"] / (t["ipc"] / t["ipc"].iloc[0])
    return t


def anualizado(serie, anios):
    """Rendimiento anual compuesto de los `anios` siguientes a cada mes."""
    return ((serie.shift(-12 * anios) / serie) ** (1 / anios) - 1).dropna()


def valuacion(t):
    """Medidas del último mes: CAPE, su lugar en la historia, y el rendimiento de las acciones frente a los bonos."""
    cape = t["cape"].dropna()
    inflacion10 = (t["ipc"] / t["ipc"].shift(120)) ** (1 / 10) - 1
    rend_acciones = 1 / cape
    rend_bono = (t["bono"] / 100 - inflacion10).reindex(cape.index)
    ventaja = (rend_acciones - rend_bono).dropna()
    return dict(mes=cape.index[-1], cape=cape.iloc[-1], media=cape.mean(), mediana=cape.median(),
                percentil=(cape < cape.iloc[-1]).mean(), maximo=cape.max(), f_maximo=cape.idxmax(),
                rend_acciones=rend_acciones.iloc[-1], rend_bono=rend_bono.iloc[-1], bono=t["bono"].iloc[-1] / 100,
                inflacion10=inflacion10.iloc[-1], ventaja=ventaja.iloc[-1], ventaja_mediana=ventaja.median(),
                ventaja_percentil=(ventaja < ventaja.iloc[-1]).mean())


def rendimiento_por_cape(t, anios=10, grupos=GRUPOS_CAPE):
    """Qué rindió el índice (real, con dividendos) en los `anios` siguientes, según el CAPE de partida. Los meses se
    reparten en grupos del mismo tamaño, del CAPE más bajo al más alto."""
    d = pd.DataFrame({"cape": t["cape"], "rend": anualizado(t["real"], anios)}).dropna()
    d["grupo"], cortes = pd.qcut(d["cape"], grupos, labels=False, retbins=True)
    r = d.groupby("grupo")["rend"].agg(Meses="size", Mediana="median", Peor="min", Mejor="max",
                                       **{"Pierde": lambda x: (x < 0).mean()})
    r.insert(0, "Desde", cortes[:-1])
    r.insert(1, "Hasta", cortes[1:])
    actual = t["cape"].dropna().iloc[-1]
    r["actual"] = [(i == 0 or actual > a) and (i == grupos - 1 or actual <= b)
                   for i, (a, b) in enumerate(zip(cortes[:-1], cortes[1:]))]
    return r.reset_index(drop=True), d


def plazos(t, desde=None, horizontes=HORIZONTES):
    """Para cada plazo: en qué proporción de los meses de partida se ganó a la inflación, y el rendimiento real anual."""
    real = t["real"] if desde is None else t["real"].loc[desde:]
    filas = []
    for a in horizontes:
        r = anualizado(real, a)
        if len(r) < 12:
            continue
        filas.append({"Años": a, "Gana": (r > 0).mean(), "Peor": r.min(), "Partida del peor": r.idxmin(),
                      "Mediana": r.median(), "Mejor": r.max(), "Casos": len(r)})
    return pd.DataFrame(filas)


def tir_anual(flujos, final):
    """Tasa anual que iguala los aportes mensuales `flujos` (al inicio de cada mes) con el valor `final`."""
    n = len(flujos)
    meses = np.arange(n - 1, -1, -1)
    bajo, alto = -0.2, 0.2   # tasa mensual
    for _ in range(100):
        medio = (bajo + alto) / 2
        if (flujos * (1 + medio) ** meses).sum() < final:
            bajo = medio
        else:
            alto = medio
    return (1 + medio) ** 12 - 1


def simular(t, inicio, monto, aporte, comision=0.0):
    """Inversión en el índice con dividendos reinvertidos: `monto` el primer mes y `aporte` cada mes siguiente, menos una
    `comision` anual sobre el saldo. Devuelve una fila por mes: aportado, saldo, saldo sin comisión y saldo en dólares
    de hoy (todo en dólares de cada mes, salvo el último)."""
    d = t.loc[inicio:]
    factor = (d["nominal"] / d["nominal"].shift(1)).fillna(1).to_numpy()
    costo = (1 - comision) ** (1 / 12)
    flujos = np.full(len(d), float(aporte))
    flujos[0] = monto
    saldo, bruto = np.zeros(len(d)), np.zeros(len(d))
    s = b = 0.0
    for i in range(len(d)):
        s = s * factor[i] * (costo if i else 1) + flujos[i]
        b = b * factor[i] + flujos[i]
        saldo[i], bruto[i] = s, b
    a_hoy = (d["ipc"].iloc[-1] / d["ipc"]).to_numpy()
    r = pd.DataFrame({"aportado": flujos.cumsum(), "saldo": saldo, "sin_comision": bruto, "saldo_hoy": saldo * a_hoy,
                      "aportado_hoy": (flujos * a_hoy).cumsum()}, index=d.index)
    r.attrs["tir"] = tir_anual(flujos, saldo[-1]) if len(d) > 1 and flujos.sum() > 0 else np.nan
    r.attrs["tir_real"] = tir_anual(flujos * a_hoy, saldo[-1]) if len(d) > 1 and flujos.sum() > 0 else np.nan
    return r


if __name__ == "__main__":
    for archivo in CARPETA.glob("*.parquet"):
        archivo.unlink()
    datos, _ = shiller()
    v = valuacion(datos)
    print(f"Shiller: {len(datos)} meses, {datos.index[0]:%m-%Y} a {datos.index[-1]:%m-%Y}. CAPE {v['cape']:.1f} "
          f"(más alto que el {v['percentil']:.0%} de los meses; mediana {v['mediana']:.1f}).")
    b, _ = indicador_buffett()
    print(f"Acciones / PIB: {b['indicador'].iloc[-1]:.0%} en el trimestre de {b.index[-1]:%m-%Y}.")
    print(plazos(datos).to_string(index=False))
