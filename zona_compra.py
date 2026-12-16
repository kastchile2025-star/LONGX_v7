"""
Señal de compra de BTC en la zona de retroceso de Fibonacci 0,88 – 0,90 (US$35.000 – 37.000).

Los niveles van del doble piso de junio y septiembre de 2023 (1) al máximo histórico (0). La señal avanza por etapas, con
velas de 4 horas ya cerradas:

    espera       el precio todavía no toca la zona
    zona         la tocó o la perforó, sin cerrar por encima
    recupero     cerró sobre la zona, pero el último mínimo tiene menos de 48 horas
    confirmada   cierra sobre la zona y lleva 48 horas sin un mínimo nuevo: entrada, stop y objetivos quedan fijos
    vencida      pasaron 30 días desde el primer toque sin confirmarse
    stop / objetivo   cómo terminó una señal confirmada

Velas de Binance (BTCUSDT), sin clave. Es un seguimiento de una regla, no una recomendación de compra.
"""
import json
import urllib.request

import numpy as np
import pandas as pd

URL = "https://data-api.binance.vision/api/v3/klines"
ZONA = (35_000, 37_000)
BASE = 24_800                        # mínimo del doble piso (15-06-2023), nivel 1 del Fibonacci
DESDE_GRAFICO = "2023-01-01"
HORAS_CONFIRMA = 48
DIAS_VIGENCIA = 30
MARGEN_STOP = 0.03                   # el stop va este % bajo el mínimo del episodio
FIBOS = (0, 0.382, 0.5, 0.618, 0.75, 0.786, 1)
OBJETIVOS = (0.786, 0.75)
VELA = {"1h": pd.Timedelta(hours=1), "4h": pd.Timedelta(hours=4), "1d": pd.Timedelta(days=1)}
COLUMNAS = ["Apertura", "Máximo", "Mínimo", "Cierre"]


def descargar(intervalo, desde, timeout=8):
    """Velas desde `desde` (hora de apertura en UTC, sin zona). La última suele estar en curso."""
    inicio, filas = int(pd.Timestamp(desde).timestamp() * 1000), []
    while True:
        with urllib.request.urlopen(f"{URL}?symbol=BTCUSDT&interval={intervalo}&limit=1000&startTime={inicio}",
                                    timeout=timeout) as r:
            tanda = json.loads(r.read())
        filas += tanda
        if len(tanda) < 1000:
            break
        inicio = tanda[-1][0] + int(VELA[intervalo].total_seconds() * 1000)
    velas = pd.DataFrame([[float(x) for x in f[1:5]] for f in filas], columns=COLUMNAS,
                         index=pd.to_datetime([f[0] for f in filas], unit="ms"))
    return velas.rename_axis("Fecha").astype(float)


def unir(historia, recientes):
    velas = pd.concat([historia, recientes])
    return velas[~velas.index.duplicated(keep="last")].sort_index()


def niveles(base, maximo, fibos=FIBOS):
    """{nivel: precio} del retroceso entre el máximo (0) y la base (1)."""
    return {f: maximo - f * (maximo - base) for f in fibos}


def rsi(cierre, n=14):
    cambio = cierre.diff()
    sube = cambio.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    baja = (-cambio).clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + sube / baja)


def divergencia(velas, ventana=48, atras=120, k=3):
    """(primer mínimo, segundo mínimo) de la divergencia alcista más reciente, o None: el precio marca un mínimo más bajo
    en las últimas `ventana` velas y el RSI, uno más alto. Un mínimo cuenta cuando ya pasaron `k` velas después de él."""
    v = velas.assign(rsi=rsi(velas["Cierre"])).iloc[-(ventana + atras):]
    pivotes = v.index[v["Mínimo"].eq(v["Mínimo"].rolling(2 * k + 1, center=True).min())]
    for b in pivotes[pivotes >= v.index[-min(ventana, len(v))]][::-1]:
        for a in pivotes[pivotes < b][::-1]:
            if v["Mínimo"][b] < v["Mínimo"][a] and v["rsi"][b] > v["rsi"][a] + 2 and v["rsi"][a] < 35:
                return a, b
    return None


def _plan(entrada, minimo, fib):
    stop = minimo * (1 - MARGEN_STOP)
    riesgo = entrada - stop
    metas = [(f, fib[f], (fib[f] - entrada) / riesgo) for f in OBJETIVOS if fib[f] > entrada]
    return {"entrada": entrada, "stop": stop, "riesgo": riesgo / entrada, "objetivos": metas}


def evaluar(velas, ahora, base=BASE, zona=ZONA, desde=None):
    """Estado de la señal con velas de 4 horas. `desde` es el momento en que empieza la vigilancia (por defecto, el máximo).

    Devuelve estado, los momentos de cada etapa, el mínimo del episodio, el plan (estimado hasta que se confirma) y los
    niveles. Los cierres cuentan solo en velas terminadas; los mínimos, también en la vela en curso."""
    if not base < zona[0] < zona[1]:
        raise ValueError("La zona debe ir de menor a mayor y quedar sobre el piso del Fibonacci.")
    maximo, f_maximo = float(velas["Máximo"].max()), velas["Máximo"].idxmax()
    if maximo <= zona[1]:
        raise ValueError("La zona debe quedar bajo el máximo.")
    fib = niveles(base, maximo)
    v = velas.loc[max(pd.Timestamp(desde), velas.index[0]) if desde is not None else f_maximo:]
    r = {"estado": "espera", "toque": None, "minimo": None, "f_minimo": None, "recupero": None, "confirmada": None,
         "cierre": None, "maximo": maximo, "f_maximo": f_maximo, "niveles": fib, "zona": zona, "alcanzados": []}
    for f, x in v.iterrows():
        fin = f + VELA["4h"]
        if r["estado"] == "confirmada":
            if x["Mínimo"] <= r["plan"]["stop"]:   # con las dos cosas en la misma vela, se supone primero el stop
                r.update(estado="stop", cierre=f)
                break
            for nivel, precio, _ in r["plan"]["objetivos"]:
                if x["Máximo"] >= precio and nivel not in r["alcanzados"]:
                    r["alcanzados"].append(nivel)
            if r["alcanzados"] and len(r["alcanzados"]) == len(r["plan"]["objetivos"]):
                r.update(estado="objetivo", cierre=f)
                break
            continue
        if r["toque"] is None:
            if x["Mínimo"] > zona[1]:
                continue
            r.update(estado="zona", toque=f, minimo=x["Mínimo"], f_minimo=f)
        elif f - r["toque"] > pd.Timedelta(days=DIAS_VIGENCIA):
            r.update(estado="vencida", cierre=f)
            break
        if x["Mínimo"] < r["minimo"]:
            r.update(minimo=x["Mínimo"], f_minimo=f)
        if fin > ahora:
            continue
        if x["Cierre"] <= zona[1]:
            r.update(estado="zona", recupero=None)
            continue
        r["recupero"] = r["recupero"] or fin
        r["estado"] = "recupero"
        if fin - r["f_minimo"] >= pd.Timedelta(hours=HORAS_CONFIRMA):
            r.update(estado="confirmada", confirmada=fin, plan=_plan(float(x["Cierre"]), r["minimo"], fib))
    if "plan" not in r:   # estimación: entrada en el borde de la zona y stop bajo el mínimo, o bajo el piso de la zona
        r["plan"] = _plan(float(zona[1]), min(r["minimo"] or np.inf, zona[0]), fib)
    return r


def confirma_desde(r):
    """Hora en que se cumplen las 48 horas sin un mínimo nuevo, si el precio no marca otro antes."""
    return r["f_minimo"] + pd.Timedelta(hours=HORAS_CONFIRMA) if r["f_minimo"] is not None else None
