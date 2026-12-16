"""
Lo que dicen los bancos sobre una empresa y lo que le ha pasado: precios objetivo y calificaciones, próximos
resultados, hechos relevantes presentados a la SEC y titulares. Sin claves.

Fuentes:
- Yahoo Finance: historial de notas de los bancos, consenso, estimaciones, resultados y titulares. Las notas nuevas
  pueden tardar días en aparecer.
- Titulares de Google News (RSS): completan las notas de los últimos 60 días. Solo se leen los que siguen el formato
  fijo de los avisos de cambio de precio objetivo ("Wells Fargo maintains Hubbell at Equal-Weight, lowers price target
  to $463 from $525"); los demás se ignoran, para no atribuir a un banco algo que no dijo.
- SEC EDGAR: formularios 8-K, con los que la empresa informa de hechos relevantes.

Es información de terceros: no entra en las pruebas, ni en el valor calculado, ni en la estrategia.
"""
import datetime as dt
import email.utils
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

import oportunidades as op
from datos_yahoo import yf

COLUMNAS_NOTAS = ["fecha", "firma", "accion", "calificacion", "equivale", "objetivo", "objetivo_previo", "fuente",
                  "enlace"]
COLUMNAS_EVENTOS = ["fecha", "evento", "enlace"]
COLUMNAS_TITULARES = ["fecha", "titular", "medio", "enlace"]
NUEVA_YORK = ZoneInfo("America/New_York")
DIAS_VIGENTE = 365   # un precio objetivo es a 12 meses: los más antiguos ya vencieron
ARCHIVO_EMPRESAS = Path(__file__).resolve().parent / "presentacion" / "empresas.json"

ACCIONES = {"up": "Sube la calificación", "down": "Baja la calificación", "init": "Inicia cobertura",
            "reit": "Reitera", "main": "Mantiene"}

# Cada banco con su propia escala; aquí, a qué equivale
EQUIVALE = {
    "Comprar": {"buy", "strong buy", "conviction buy", "outperform", "overweight", "positive", "accumulate", "add",
                "sector outperform", "market outperform", "outperformer", "top pick", "moderate buy"},
    "Mantener": {"hold", "neutral", "equal weight", "market perform", "sector perform", "peer perform", "perform",
                 "in line", "sector weight", "mixed", "fair value", "sector performer"},
    "Vender": {"sell", "strong sell", "underperform", "underweight", "reduce", "negative", "sector underperform",
               "underperformer"},
}

# Un mismo banco aparece escrito de varias formas según la fuente
FIRMAS = {
    "jp morgan": "JP Morgan", "jpmorgan": "JP Morgan", "jpmorgan chase": "JP Morgan", "j p morgan": "JP Morgan",
    "b of a": "Bank of America", "bofa": "Bank of America", "bank of america": "Bank of America",
    "citi": "Citigroup", "citigroup": "Citigroup", "rbc": "RBC Capital", "bmo": "BMO Capital",
    "cowen": "TD Cowen", "td cowen": "TD Cowen", "robert w baird": "Baird", "baird": "Baird",
    "evercore": "Evercore ISI", "evercore isi": "Evercore ISI", "bernstein": "Bernstein",
    "bernstein socgen": "Bernstein", "sanford c bernstein": "Bernstein", "keybanc": "KeyBanc", "ubs": "UBS",
    "hsbc": "HSBC", "goldman": "Goldman Sachs", "da davidson": "DA Davidson", "d a davidson": "DA Davidson",
    "raymond james financial": "Raymond James", "stifel nicolaus": "Stifel", "scotia": "Scotiabank",
}
_SOBRA = re.compile(r"\b(securities|group|capital markets|capital|markets|and company|company|co|inc|llc|plc|corp)\b")

# Códigos de los 8-K. El 9.01 (anexos) acompaña a casi todos y no dice nada
CODIGOS_8K = {
    "1.01": "Firma un acuerdo importante", "1.02": "Termina un acuerdo importante", "1.03": "Quiebra o intervención",
    "1.05": "Incidente de ciberseguridad", "2.01": "Completa una compra o venta de activos",
    "2.02": "Publica resultados", "2.03": "Contrae deuda u otra obligación", "2.04": "Se adelanta el pago de una deuda",
    "2.05": "Reestructuración o despidos", "2.06": "Pérdida de valor de activos",
    "3.01": "Aviso de exclusión de bolsa", "3.02": "Emite acciones sin registro",
    "3.03": "Cambian los derechos de los accionistas", "4.01": "Cambia de auditor",
    "4.02": "Sus estados financieros anteriores ya no son confiables", "5.01": "Cambia el control de la empresa",
    "5.02": "Cambio de directivos o consejeros", "5.03": "Cambia sus estatutos o su año fiscal",
    "5.05": "Cambia su código de ética", "5.07": "Votación de los accionistas", "5.08": "Propuestas de consejeros",
    "7.01": "Comunicado o presentación a inversionistas", "8.01": "Otro hecho relevante",
}


# ------------------------------------------------------------------------------
# Nombres
# ------------------------------------------------------------------------------
def _llano(texto):
    return re.sub(r"[^a-z0-9]+", " ", str(texto).lower()).strip()


def firma(nombre):
    """Nombre único de un banco: «J.P. Morgan», «JPMorgan» y «JP Morgan» son el mismo."""
    llano = _llano(nombre)
    corto = re.sub(r"\s+", " ", _SOBRA.sub(" ", llano)).strip()
    return (FIRMAS.get(llano) or FIRMAS.get(corto)
            or re.sub(r"\s+(Securities|Group|Capital Markets|& Co\.?|LLC|Inc\.?|Corp\.?)$", "", str(nombre).strip()))


def equivale(calificacion):
    llano = _llano(calificacion)
    return next((grupo for grupo, nombres in EQUIVALE.items() if llano in nombres), None)


def empresas_documentadas():
    """Ficha de investigación local, con un enlace por hecho o nota de analista."""
    return json.loads(ARCHIVO_EMPRESAS.read_text(encoding="utf-8"))


def notas_documentadas(ticker, hoy=None):
    limite = pd.Timestamp(hoy or dt.date.today()).normalize()
    filas = []
    for nota in empresas_documentadas()["notas"]:
        fecha = pd.Timestamp(nota["fecha"])
        if nota["ticker"] == ticker and limite - pd.Timedelta(days=DIAS_VIGENTE) <= fecha <= limite:
            filas.append(dict(nota, fecha=fecha, equivale=equivale(nota["calificacion"])))
    return pd.DataFrame(filas, columns=COLUMNAS_NOTAS)


def nombre_corto(empresa):
    """«Hubbell Incorporated» → «Hubbell»; «Alphabet Inc. (Class A)» → «Alphabet»."""
    corto = re.sub(r"\s*\(.*?\)", "", empresa)
    return re.sub(r"[,&]?\s+(Incorporated|Inc\.?|Corporation|Corp\.?|Company|Co\.|plc|Ltd\.?|N\.V\.|& Co\.?)$", "",
                  corto.removeprefix("The ")).strip(" ,&")


# ------------------------------------------------------------------------------
# Notas de los bancos
# ------------------------------------------------------------------------------
def notas_yahoo(ticker):
    t = yf.Ticker(ticker).upgrades_downgrades
    if t is None or t.empty:
        return pd.DataFrame(columns=COLUMNAS_NOTAS)
    t = t.reset_index()
    objetivo, previo = (pd.to_numeric(t[c], errors="coerce").where(lambda x: x > 0) if c in t else pd.NA
                        for c in ("currentPriceTarget", "priorPriceTarget"))   # Yahoo escribe 0 cuando no hay
    notas = pd.DataFrame({
        "fecha": pd.to_datetime(t["GradeDate"]).dt.tz_localize(None).dt.normalize(), "firma": t["Firm"].map(firma),
        "accion": t["Action"].map(ACCIONES).fillna("Mantiene"), "calificacion": t["ToGrade"].replace("", None),
        "equivale": t["ToGrade"].map(equivale), "objetivo": objetivo, "objetivo_previo": previo,
        "fuente": "Yahoo Finance", "enlace": f"https://finance.yahoo.com/quote/{ticker}/analysis/"})
    return notas[COLUMNAS_NOTAS]


_MONTO = r"\$\s?(?P<{}>\d[\d,]*(?:\.\d+)?)"
_FORMATOS = [
    # JP Morgan upgrades Hubbell to Overweight from Neutral, raises price target to $542 from $470
    re.compile(r"^(?P<firma>.+?) (?P<verbo>maintains|reiterates|upgrades|downgrades|reinstates|resumes|initiates|"
               r"assumes)(?: coverage (?:on|of))? (?P<empresa>.+?) (?:at|to|with) (?:an? )?(?P<nota>[A-Za-z][A-Za-z \-]*?)"
               r"(?: rating)?(?: from (?P<nota_previa>[A-Za-z][A-Za-z \-]*?))?,? (?:and )?(?:raises|lowers|keeps|cuts|"
               r"sets|maintains|announces|with)(?: an?)? price target (?:to |at |of )?" + _MONTO.format("objetivo")
               + r"(?: from " + _MONTO.format("previo") + r")?$", re.IGNORECASE),
    # Wells Fargo Maintains PulteGroup(PHM.US) With Buy Rating, Maintains Target Price $155
    re.compile(r"^(?P<firma>.+?) (?P<verbo>Maintains|Reiterates|Upgrades|Downgrades|Initiates)(?: Coverage on)? "
               r"(?P<empresa>.+?)\s?\([A-Z.\-]+\.US\) (?:With|to) (?P<nota>[A-Za-z][A-Za-z \-]*?)(?: Rating)?, "
               r"(?:Cuts|Raises|Maintains|Announces|Sets) Target Price (?:to |at )?" + _MONTO.format("objetivo") + r"$",
               re.IGNORECASE),
    # BTIG reiterates Buy on Nike stock, keeps $50 price target
    re.compile(r"^(?P<firma>.+?) (?P<verbo>reiterates|maintains) (?P<nota>[A-Za-z][A-Za-z \-]*?)(?: rating)? on "
               r"(?P<empresa>.+?)(?: stock)?, (?:keeps|with|maintains) " + _MONTO.format("objetivo")
               + r" (?:stock )?price target$", re.IGNORECASE),
    # Nike price target lowered to $35 from $38 at JPMorgan · Nike stock price target lowered by UBS to $33 on weak sales
    # Estos no dicen la calificación
    re.compile(r"^(?P<empresa>.+?)(?: stock)? price target (?:raised|lowered|cut|increased) to " + _MONTO.format("objetivo")
               + r" from " + _MONTO.format("previo") + r" (?:at|by) (?P<firma>[^,;:]+)$", re.IGNORECASE),
    re.compile(r"^(?P<empresa>.+?)(?: stock)? price target (?:raised|lowered|cut|increased) by (?P<firma>[^,;:$]+?) to "
               + _MONTO.format("objetivo") + r"(?: (?:from " + _MONTO.format("previo") + r"|on .+))?$", re.IGNORECASE),
]
_VERBOS = {"upgrades": "up", "downgrades": "down", "initiates": "init", "assumes": "init", "reiterates": "reit"}


def leer_titular(titulo, ticker, empresa):
    """Nota de un banco a partir de un titular, o None si no sigue uno de los formatos conocidos o es de otra empresa."""
    for formato in _FORMATOS:
        m = formato.match(titulo)
        if not m:
            continue
        x = m.groupdict()
        propia = re.search(rf"\b{re.escape(ticker.replace('-', '.'))}\b", m.group(0).replace("-", "."))
        if not (propia or _llano(x["empresa"]).startswith(_llano(nombre_corto(empresa)))):
            return None
        nota = x.get("nota")
        if nota and equivale(nota) is None:
            return None
        return {"firma": firma(x["firma"]), "calificacion": nota, "equivale": equivale(nota) if nota else None,
                "accion": ACCIONES[_VERBOS.get(x["verbo"].lower(), "main")] if nota else "Cambia el precio objetivo",
                "objetivo": float(x["objetivo"].replace(",", "")),
                "objetivo_previo": float(x["previo"].replace(",", "")) if x.get("previo") else None}
    return None


def titulares_google(ticker, empresa, dias=60):
    """Titulares de los últimos días que mencionan a la empresa y hablan de su precio objetivo."""
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": f'{nombre_corto(empresa)} {ticker} "price target" when:{dias}d', "hl": "en-US", "gl": "US", "ceid": "US:en"})
    filas = []
    # Un solo intento: si Google limita las consultas, insistir lo empeora
    for x in ET.fromstring(op._bajar(url, "Mozilla/5.0", intentos=1)).findall(".//item"):
        medio = x.findtext("source") or ""
        fecha = email.utils.parsedate_to_datetime(x.findtext("pubDate")).astimezone(NUEVA_YORK)
        filas.append({"fecha": pd.Timestamp(fecha.date()), "medio": medio or "Google News", "enlace": x.findtext("link"),
                      "titular": re.sub(r"\s+", " ", x.findtext("title") or "").removesuffix(f" - {medio}").strip()})
    return pd.DataFrame(filas, columns=COLUMNAS_TITULARES)


def notas_de_titulares(titulares, ticker, empresa):
    filas = [{"fecha": x.fecha, **nota, "fuente": x.medio, "enlace": x.enlace} for x in titulares.itertuples()
             if (nota := leer_titular(x.titular, ticker, empresa))]
    return pd.DataFrame(filas, columns=COLUMNAS_NOTAS)


def unir_notas(yahoo, titulares, dias=10):
    """Notas de las dos fuentes, de la más nueva a la más antigua. Si un banco repite el mismo precio objetivo en pocos
    días es la misma nota contada dos veces: queda la de Yahoo y, entre titulares, la que dice la
    calificación y el precio anterior."""
    partes = [t.assign(orden=n) for n, t in enumerate((yahoo, titulares)) if not t.empty]
    if not partes:
        return pd.DataFrame(columns=COLUMNAS_NOTAS)
    todas = pd.concat(partes, ignore_index=True) if len(partes) > 1 else partes[0].reset_index(drop=True)
    for c in ("objetivo", "objetivo_previo"):
        todas[c] = pd.to_numeric(todas[c], errors="coerce")
    todas["sin_previo"], todas["sin_nota"] = todas["objetivo_previo"].isna(), todas["equivale"].isna()
    quedan = []
    for x in todas.sort_values(["orden", "sin_nota", "sin_previo", "fecha"],
                               ascending=[True, True, True, False]).itertuples():
        # Dentro de Yahoo no se descarta nada: dos notas suyas son dos notas
        repetida = x.orden and any(y.firma == x.firma and y.objetivo == x.objetivo
                                    and abs((y.fecha - x.fecha).days) <= dias for y in quedan)
        if not repetida:
            quedan.append(x)
    return (todas.loc[[x.Index for x in quedan], COLUMNAS_NOTAS]
            .sort_values(["fecha", "firma"], ascending=[False, True]).reset_index(drop=True))


def vigentes(notas, hoy=None, desde=None):
    """La última nota con precio objetivo de cada banco, de los últimos 12 meses. `desde` deja fuera las anteriores a un
    split, porque su precio objetivo está en acciones de otro tamaño."""
    fecha = pd.Timestamp(hoy or dt.date.today()).normalize()
    limite = fecha - pd.Timedelta(days=DIAS_VIGENTE)
    if desde is not None and pd.notna(desde):
        limite = max(limite, pd.Timestamp(desde))
    n = notas[notas["objetivo"].notna() & notas["fecha"].between(limite, fecha)]
    return (n.sort_values("fecha", ascending=False, kind="stable").drop_duplicates("firma")
            .sort_values("objetivo", ascending=False).reset_index(drop=True))


# ------------------------------------------------------------------------------
# Consenso, resultados, hechos relevantes y titulares
# ------------------------------------------------------------------------------
def _numero(x):
    x = pd.to_numeric(x, errors="coerce")
    return float(x) if pd.notna(x) else None


def consenso(ticker):
    """Precio objetivo medio y rango, cuántos recomiendan comprar, mantener o vender, y lo que se espera de los próximos
    resultados. Lo que Yahoo no tenga queda en None."""
    y = yf.Ticker(ticker)
    precios = y.analyst_price_targets or {}
    salida = {"precio": _numero(precios.get("current")), "medio": _numero(precios.get("mean")),
              "bajo": _numero(precios.get("low")), "alto": _numero(precios.get("high")),
              "comprar": None, "mantener": None, "vender": None}
    rec = y.recommendations
    if rec is not None and not rec.empty:
        x = rec.iloc[0]   # el mes en curso
        salida.update(comprar=int(x["strongBuy"] + x["buy"]), mantener=int(x["hold"]),
                      vender=int(x["sell"] + x["strongSell"]))
    cal = y.calendar or {}
    hoy = dt.date.today()
    fechas = sorted(f for f in cal.get("Earnings Date") or [] if f >= hoy)
    exdiv = cal.get("Ex-Dividend Date")
    salida.update(resultados=fechas[0] if fechas else None, upa_esperada=_numero(cal.get("Earnings Average")),
                  ex_dividendo=exdiv if exdiv and exdiv >= hoy else None)
    return salida


def resultados(ticker, limite=8):
    """Utilidad por acción esperada y publicada en los últimos trimestres."""
    t = yf.Ticker(ticker).get_earnings_dates(limit=limite + 4)
    columnas = ["fecha", "esperada", "publicada", "sorpresa"]
    if t is None or t.empty:
        return pd.DataFrame(columns=columnas)
    t = t.reset_index().rename(columns={"Earnings Date": "fecha", "EPS Estimate": "esperada",
                                        "Reported EPS": "publicada"}).dropna(subset=["publicada"])
    t["fecha"] = pd.to_datetime(t["fecha"]).dt.tz_localize(None).dt.normalize()
    t["sorpresa"] = (t["publicada"] - t["esperada"]) / t["esperada"].abs().where(lambda x: x > 0)
    return t.sort_values("fecha", ascending=False).head(limite)[columnas].reset_index(drop=True)


def eventos(cik, dias=365):
    """Hechos relevantes (8-K) que la empresa presentó a la SEC, con enlace al documento."""
    x = json.loads(op._bajar(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json", op.AGENTE_SEC))
    r = pd.DataFrame(x["filings"]["recent"])
    r = r[r["form"].isin(["8-K", "8-K/A"])] if not r.empty else r
    if r.empty:
        return pd.DataFrame(columns=COLUMNAS_EVENTOS)
    r = r.assign(fecha=pd.to_datetime(r["filingDate"]))
    r = r[r["fecha"] >= pd.Timestamp.today().normalize() - pd.Timedelta(days=dias)]
    filas = []
    for e in r.itertuples():
        codigos = [c.strip() for c in str(e.items).split(",") if c.strip() and c.strip() != "9.01"]
        textos = list(dict.fromkeys(CODIGOS_8K.get(c, f"Hecho relevante (código {c})") for c in codigos))
        filas.append({"fecha": e.fecha, "evento": " · ".join(textos) or "Hecho relevante",
                      "enlace": f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
                                f"{e.accessionNumber.replace('-', '')}/{e.primaryDocument}"})
    return pd.DataFrame(filas, columns=COLUMNAS_EVENTOS).sort_values("fecha", ascending=False).reset_index(drop=True)


def titulares_yahoo(ticker):
    filas = []
    for x in yf.Ticker(ticker).news or []:
        c = x.get("content") or {}
        enlace = (c.get("canonicalUrl") or {}).get("url") or (c.get("clickThroughUrl") or {}).get("url") or ""
        fecha = pd.to_datetime(c.get("pubDate"), utc=True, errors="coerce")
        if c.get("title") and enlace.startswith("https://") and pd.notna(fecha):
            filas.append({"fecha": pd.Timestamp(fecha.tz_convert(NUEVA_YORK).date()), "titular": c["title"],
                          "medio": (c.get("provider") or {}).get("displayName") or "", "enlace": enlace})
    return pd.DataFrame(filas, columns=COLUMNAS_TITULARES)


# Páginas de cifras que se renuevan solas, no noticias
_RUIDO = re.compile(r"stock forecasts?\b|price prediction|stock price forecast|forecast and price target|stock news today|"
                    r"12.month price target (?:cut|raised|lowered)", re.IGNORECASE)


def noticias(partes, ticker, empresa, limite=12):
    """Titulares que nombran a la empresa, sin repetidos ni las notas que ya salen en la tabla de los bancos."""
    partes = [p for p in partes if not p.empty]
    if not partes:
        return pd.DataFrame(columns=COLUMNAS_TITULARES)
    t = pd.concat(partes, ignore_index=True)
    nombre = _llano(nombre_corto(empresa))
    # El ticker en mayúsculas y entero: «A» o «T» sueltas también son palabras, así que esos van solo por el nombre
    sigla = re.compile(rf"\b{re.escape(ticker.split('-')[0])}\b") if len(ticker.split("-")[0]) > 2 else None
    t = t[[(f" {nombre} " in f" {_llano(x)} " or bool(sigla and sigla.search(x))) and not _RUIDO.search(x)
           and leer_titular(x, ticker, empresa) is None for x in t["titular"]]]
    return (t.assign(_clave=t["titular"].map(_llano)).sort_values("fecha", ascending=False, kind="stable")
            .drop_duplicates("_clave").head(limite)[COLUMNAS_TITULARES].reset_index(drop=True))
