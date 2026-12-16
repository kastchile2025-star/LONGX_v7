"""Empresas que están siendo compradas, para no tomar por oportunidad un precio que ya fijó el comprador.

Con un acuerdo firmado la acción se mueve cerca de la oferta: aunque valga más según las leyes de Buffett, quien compra hoy
recibe lo pactado. Tres pasos:

    1. El índice de formularios de la SEC (un archivo por trimestre) dice qué empresas presentaron documentos de fusión.
    2. Su contrato (informe 8-K, punto 1.01) dice de quién son las acciones compradas y a qué precio. Así se separa a la
       comprada de la compradora, que presenta casi los mismos formularios.
    3. Los precios: en una compra en efectivo quedan casi fijos. Sirve de aviso cuando falta el documento.

El resultado queda en datos/oportunidades/acuerdos.json. Uso: python acuerdos.py (revisa todo; la primera vez, unos minutos)."""

import gzip
import html
import json
import logging
import re
import time
import urllib.error
import urllib.request

import pandas as pd

import oportunidades as op
from archivos import reemplazo

ARCHIVO = op.CARPETA / "acuerdos.json"
INDICE = op.CARPETA / "formularios_sec.parquet"
URL_INDICE = "https://www.sec.gov/Archives/edgar/full-index/{}/QTR{}/form.gz"
TRIMESTRES = 3          # trimestres del índice que se miran: cubre lo que tarda casi toda compra en cerrarse
MESES_CONTRATO = 24     # antigüedad máxima del contrato de una empresa con documentos recientes o precio fijo
MAX_CONTRATOS = 4       # contratos que se leen por empresa, del más nuevo al más antiguo
DIAS_ANUNCIO = 45       # un aviso a los accionistas junto a un 8-K cuenta como posible anuncio durante estos días
POR_VEZ = 25            # empresas que se revisan como máximo al abrir el panel
PAUSA = 0.35            # segundos entre consultas a la SEC
FIJO = 0.006            # desviación diaria de 20 días bajo la que un precio está «casi fijo» (Verizon ronda 0,011)
RANGO_OFERTA = (0.8, 1.35)   # oferta / precio fuera de este rango: la compra se cayó, o se leyó otra cifra
COMPRADA = {"SC 14D9", "SC14D9C"}   # solo los presenta la empresa que recibe la oferta
FUSION = {"PREM14A", "DEFM14A", "PREM14C", "DEFM14C", "SC 13E3", "SC TO-T"} | COMPRADA
AVISO = {"DEFA14A", "425", "SC TO-C"} | COMPRADA
# Lo que va entre el nombre y su apodo: «CrowdStrike Holdings, Inc., a Delaware corporation (“Parent”)»
RAZON_SOCIAL = r"[^“(,;]{0,40}(?:, (?:Inc|Ltd|LLC|L\.P|N\.V|S\.A)\.?)?(?:, an? [^“(,;]{3,50})?"
CADA_ACCION = re.compile(r"\b[Ee]ach (?:(?:issued|outstanding|and|then|validly|common|ordinary) )*[Ss]hares?\b")
AJENA = re.compile(r"\bof (?!Common|Capital|Class|Delaware)[A-Z][\w&.’'-]+[^.]{0,40}? (?:[Cc]ommon|[Cc]apital|[Cc]lass|[Ss]tock|[Ss]hares?)\b|"
                   r"\b(?:stock|shares?)(?:, [^,]{0,60})?,? of (?!Common|Capital|Class|Delaware)[A-Z]")
DOLARES = re.compile(r"\$ ?(\d[\d,]*(?:\.\d+)?)(?![\d,.]*\d| ?(?:million|billion))")
RENGLON = re.compile(r"(.+?)\s{2,}.+?\s{2,}(\d+)\s+(\d{4}-\d\d-\d\d)\s+\S+\s*$")


# ------------------------------------------------------------------------------
# Índice de formularios
# ------------------------------------------------------------------------------
def leer_indice(renglones):
    """DataFrame (forma, cik, fecha) con los formularios de fusión, los avisos a accionistas y los 8-K."""
    utiles = FUSION | AVISO | {"8-K"}
    filas = [m.groups() for m in map(RENGLON.match, renglones) if m and m.group(1) in utiles]
    t = pd.DataFrame(filas, columns=["forma", "cik", "fecha"])
    return t.assign(cik=t["cik"].astype(int), fecha=pd.to_datetime(t["fecha"])).drop_duplicates()


def _trimestre(anio, trimestre):
    pedido = urllib.request.Request(URL_INDICE.format(anio, trimestre), headers={"User-Agent": op.AGENTE_SEC})
    with urllib.request.urlopen(pedido, timeout=60) as r:
        return leer_indice(gzip.decompress(r.read()).decode("latin-1").splitlines())


def indice(hoy):
    """Los últimos trimestres. De los ya guardados se vuelve a bajar solo el actual, y el anterior al comenzar uno nuevo."""
    guardado = pd.read_parquet(INDICE) if INDICE.is_file() else None
    periodos = [hoy.to_period("Q") - i for i in range(TRIMESTRES)]
    partes = []
    for p in periodos:
        parte = guardado[guardado["fecha"].dt.to_period("Q") == p] if guardado is not None else None
        completa = parte is not None and len(parte) and p != periodos[0] and (
            guardado["fecha"].max().to_period("Q") > p)
        if not completa:
            try:
                parte = _trimestre(p.year, p.quarter)
            except urllib.error.HTTPError as e:
                if p != periodos[0] or e.code not in (403, 404):   # el primer día de un trimestre aún no hay archivo
                    raise
        if parte is not None:
            partes.append(parte)
    t = pd.concat(partes, ignore_index=True)
    with reemplazo(INDICE) as (temporal,):
        t.to_parquet(temporal)
    return t


# ------------------------------------------------------------------------------
# Lectura del contrato
# ------------------------------------------------------------------------------
def texto_plano(pagina):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", pagina))).replace("“ ", "“").replace(" ”", "”")


def leer_contrato(texto, empresa):
    """{papel, efectivo, acciones} según lo que recibe cada acción: papel «comprada» o «compradora», dólares por acción y si
    además (o solo) paga con acciones de la compradora. None si el texto no lo dice."""
    nombre = re.sub(r"^The\s+", "", empresa).split()[0].strip(",.")
    for m in re.finditer(r"right to receive", texto):
        previo = texto[max(0, m.start() - 1300):m.start()]
        cada = list(CADA_ACCION.finditer(previo))
        if not cada:
            continue
        tramo = re.split(r"\(other than|\boutstanding\b(?! share)", previo[cada[-1].start():])[0]
        if re.search(rf"\b{re.escape(nombre)}\b{RAZON_SOCIAL} \(“(?:Parent|Buyer|Purchaser|Acquiror|Acquirer)”", texto):
            papel = "compradora"
        elif (re.search(r"of the Company\b|\bCompany(?:[’']s)? (?:[Cc]ommon |[Oo]rdinary )?(?:[Ss]tock|[Ss]hares?)\b", tramo)
                or re.search(rf"\bof {re.escape(nombre)}\b", tramo, re.I)):
            papel = "comprada"
        else:   # «cada acción de Apellis…» en el informe de Biogen; sin nombre, son las acciones propias
            papel = "compradora" if AJENA.search(tramo) else "comprada"
        pago = re.sub(r"par value (?:of )?\$ ?[\d.,]*\d|\$ ?[\d.,]*\d par value", "", texto[m.end():m.end() + 420])
        efectivo = DOLARES.search(pago)
        if not efectivo and "Offer Price" in pago:
            efectivo = re.search(r"\$ ?(\d[\d,]*\.\d\d)[^.]{0,120}Offer Price", texto)
        return {"papel": papel, "efectivo": float(efectivo.group(1).replace(",", "")) if efectivo else None,
                "acciones": bool(re.search(r"\d\.\d{3,5}\b|\bnumber of (?:[\w,-]+ ){0,4}shares\b|Exchange Ratio|"
                                           r"\(1\) share\b", pago[:190].split(". ")[0]))}
    return None


def _bajar(url):
    time.sleep(PAUSA)
    return op._bajar(url, op.AGENTE_SEC).decode("utf-8", "replace")


def revisar(cik, empresa, desde, bajar=_bajar):
    """El acuerdo de una empresa según la SEC: {papel, efectivo, acciones, fecha, enlace, estado}; papel None si no hay."""
    r = json.loads(bajar(f"https://data.sec.gov/submissions/CIK{cik:010d}.json"))["filings"]["recent"]
    t = pd.DataFrame({k: r[k] for k in ("filingDate", "form", "items", "accessionNumber", "primaryDocument")})
    t["filingDate"] = pd.to_datetime(t["filingDate"])
    t = t[t["filingDate"] >= desde]
    formas, informes = set(t["form"]), t[t["form"].eq("8-K")]
    avisos = t.loc[t["form"].isin(AVISO), "filingDate"].unique()
    cerca = informes["filingDate"].map(lambda d: any(abs(d - a) <= pd.Timedelta(days=1) for a in avisos)).astype(bool)
    firmas = informes[informes["items"].str.contains("1.01", regex=False)].sort_values("filingDate", ascending=False)
    contratos = [firmas[cerca[firmas.index]]]
    if formas & FUSION:   # hay compras que no avisan a los accionistas el mismo día
        contratos.append(firmas[~cerca[firmas.index]])

    def pagina(x):
        enlace = f"https://www.sec.gov/Archives/edgar/data/{cik}/{x.accessionNumber.replace('-', '')}/{x.primaryDocument}"
        return enlace, texto_plano(bajar(enlace))

    for x in pd.concat([c.head(MAX_CONTRATOS) for c in contratos]).itertuples():
        enlace, texto = pagina(x)
        dato = leer_contrato(texto, empresa) if re.search(r"\b[Mm]erger\b", texto) else None
        if dato is None:
            continue
        oferta = set(t.loc[t["filingDate"].between(x.filingDate, x.filingDate + pd.Timedelta(days=120)), "form"])
        if oferta & COMPRADA:
            dato["papel"] = "comprada"
        elif "SC TO-T" in oferta:
            dato["papel"] = "compradora"
        dato.update(fecha=f"{x.filingDate:%Y-%m-%d}", enlace=enlace, estado="en curso")
        despues = informes[informes["filingDate"] > x.filingDate]
        puntos = despues["items"].str
        cierre = puntos.contains("2.01", regex=False) & puntos.contains(r"3\.01|5\.01")   # se completó y cambió de dueño
        if dato["papel"] == "comprada" and cierre.any():
            dato["estado"] = "cerrado"
        elif dato["papel"] == "comprada":
            for fin in despues[puntos.contains("1.02", regex=False)].itertuples():
                punto = pagina(fin)[1].partition("1.02")[2][:900]   # también se informa ahí el término de un préstamo
                if re.search(r"Merger Agreement|Plan of Merger", punto):
                    dato["estado"] = "terminado"
        return dato
    return {"papel": None}


# ------------------------------------------------------------------------------
# Qué empresas revisar
# ------------------------------------------------------------------------------
def precio_fijo(cierres):
    """Tickers cuyo precio casi no se mueve desde hace 20 ruedas."""
    cambios = cierres.tail(21).pct_change(fill_method=None)
    desviacion = cambios.std()[cambios.notna().sum() >= 15]
    return set(desviacion.index[(desviacion > 0) & (desviacion < FIJO)])


def candidatas(formularios, ciks_fijos, hoy):
    """{cik: sello} de las empresas por revisar, primero las de precio fijo. El sello es la fecha de su último formulario:
    si no cambia, lo leído antes sigue valiendo."""
    f = formularios
    fusion = set(f.loc[f["forma"].isin(FUSION), "cik"])
    recientes = f[f["fecha"] >= hoy - pd.Timedelta(days=DIAS_ANUNCIO)]
    avisos = recientes.loc[recientes["forma"].isin(AVISO), ["cik", "fecha"]].drop_duplicates()
    informes = recientes.loc[recientes["forma"].eq("8-K"), ["cik", "fecha"]].drop_duplicates()
    juntos = avisos.merge(informes, on="cik", suffixes=("", "_8k"))
    anuncio = set(juntos.loc[(juntos["fecha"] - juntos["fecha_8k"]).abs() <= pd.Timedelta(days=1), "cik"])
    ultimo = f.groupby("cik")["fecha"].max()
    orden = [*ciks_fijos, *sorted(fusion - set(ciks_fijos)), *sorted(anuncio - fusion - set(ciks_fijos))]
    return {int(c): f"{ultimo[c]:%Y-%m-%d}" if c in ultimo.index else "" for c in orden}


def leer():
    """{cik: acuerdo} de la última revisión."""
    if not ARCHIVO.is_file():
        return {}
    return {int(k): v for k, v in json.loads(ARCHIVO.read_text(encoding="utf-8"))["empresas"].items()}


def al_dia(hoy=None):
    """True si hoy ya se revisaron todas las empresas con documentos nuevos."""
    if not ARCHIVO.is_file():
        return False
    d = json.loads(ARCHIVO.read_text(encoding="utf-8"))
    return d["pendientes"] == 0 and d["fecha"] == f"{pd.Timestamp(hoy or pd.Timestamp.today()):%Y-%m-%d}"


def actualizar(empresas, cierres, maximo=None, hoy=None, progreso=None):
    """Revisa las empresas con documentos nuevos. Si la SEC deja de responder, guarda lo leído y sigue la próxima vez.
    Devuelve cuántas quedaron por revisar."""
    hoy = pd.Timestamp(hoy or pd.Timestamp.today()).normalize()
    nombres = empresas.drop_duplicates("cik").set_index("cik")["empresa"]
    cik_de = empresas.drop_duplicates("ticker").set_index("ticker")["cik"]
    formularios = indice(hoy)
    formularios = formularios[formularios["cik"].isin(nombres.index)]
    fijos = list(dict.fromkeys(cik_de[t] for t in sorted(precio_fijo(cierres)) if t in cik_de.index))
    sellos = candidatas(formularios, fijos, hoy)
    guardados = {c: d for c, d in leer().items() if c in sellos}
    pendientes = [c for c, s in sellos.items() if guardados.get(c, {}).get("sello") != s]
    turno = pendientes if maximo is None else pendientes[:maximo]
    hechos = 0
    for i, cik in enumerate(turno):
        if progreso:
            progreso(i, len(turno), nombres[cik])
        try:
            guardados[cik] = revisar(cik, nombres[cik], hoy - pd.DateOffset(months=MESES_CONTRATO)) | {"sello": sellos[cik]}
            hechos += 1
        except (OSError, ValueError, KeyError) as error:
            logging.getLogger(__name__).info("Acuerdo de %s sin revisar: %s", nombres[cik], error)
            if isinstance(error, urllib.error.HTTPError) and error.code in (403, 429):
                break   # la SEC pide una pausa: no se insiste
    with reemplazo(ARCHIVO) as (temporal,):
        temporal.write_text(json.dumps({"fecha": f"{hoy:%Y-%m-%d}", "pendientes": len(pendientes) - hechos,
                                        "empresas": guardados}, ensure_ascii=False, indent=1),
                            encoding="utf-8")
    return len(pendientes) - hechos


# ------------------------------------------------------------------------------
# Lo que se muestra
# ------------------------------------------------------------------------------
def _dolares(x):
    return f"US${x:,.2f}"


def vigente(acuerdo, precio=None, fijo=False):
    """{corto, largo, firme, enlace} para mostrar, o None. `firme` es True si el contrato confirma que la empresa será
    comprada; con solo el precio casi fijo queda «por confirmar»."""
    a = acuerdo or {}
    efectivo, acciones = a.get("efectivo"), a.get("acciones")
    cotiza = precio is not None and pd.notna(precio) and precio > 0
    if a.get("papel") == "comprada" and a["estado"] == "cerrado":
        if efectivo and not acciones and (not cotiza or abs(efectivo / precio - 1) < 0.03):
            return {"corto": "Ya comprada", "firme": True, "enlace": a["enlace"],
                    "largo": f"Su compra a {_dolares(efectivo)} en efectivo por acción ya se cerró y dejó de cotizar. El precio "
                             "guardado es el último que tuvo."}
        return None   # con pago en acciones, la empresa que sigue cotizando puede ser la combinada
    if a.get("papel") == "comprada" and a["estado"] == "en curso":
        caida = (efectivo and not acciones and cotiza and not RANGO_OFERTA[0] <= efectivo / precio <= RANGO_OFERTA[1])
        if not caida:
            fecha = f"{pd.Timestamp(a['fecha']):%d-%m-%Y}"
            if efectivo and not acciones:
                corto = f"{_dolares(efectivo)} en efectivo"
                largo = f"El {fecha} informó un acuerdo para ser comprada a {corto} por acción"
                largo += f", {efectivo / precio - 1:+.1%} frente al precio actual." if cotiza else "."
            else:
                corto = "Efectivo y acciones" if efectivo and acciones else "Pago en acciones" if acciones else "En trámite"
                pago = {"Efectivo y acciones": ", con pago en efectivo y acciones de la compradora",
                        "Pago en acciones": ", con pago en acciones de la compradora"}.get(corto, "")
                largo = f"El {fecha} informó un acuerdo para ser comprada o fusionada{pago}."
            return {"corto": corto, "firme": True, "enlace": a["enlace"],
                    "largo": largo + " Si la compra se cierra, recibes lo pactado y no el valor calculado: el margen de "
                                     "seguridad no se puede aprovechar."}
    if fijo and a.get("papel") != "compradora":
        return {"corto": "Por confirmar", "firme": False, "enlace": a.get("enlace"),
                "largo": "Su precio casi no se mueve desde hace 20 ruedas. Suele pasar cuando hay una compra acordada: revisa "
                         "las noticias de la empresa antes de tomar en serio su margen de seguridad."}
    return None


def marcar(r, acuerdos, fijos):
    """La evaluación con las columnas `acuerdo` (texto corto, vacío si no hay) y `comprada` (True si está confirmado)."""
    estados = [vigente(acuerdos.get(int(c)), p, t in fijos) for t, c, p in zip(r["ticker"], r["cik"], r["precio"])]
    return r.assign(acuerdo=[e["corto"] if e else "" for e in estados], comprada=[bool(e and e["firme"]) for e in estados])


if __name__ == "__main__":
    import empresas_extra as ex
    import indices_empresas as ix
    import panel_criterios as cr

    _, todas = ix.reunir(op.cargar(), cr.fuentes_fuera(ix.marcas(), ex.marca()))
    faltan = actualizar(todas[0], todas[2],
                        progreso=lambda i, n, t: print(f"\r{i + 1} de {n}: {t[:40]:40}", end="", flush=True))
    print(f"\nListo. Quedaron {faltan} empresas por revisar.")
