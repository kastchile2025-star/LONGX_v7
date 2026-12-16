"""
Lista de seguimiento personal de la página Inversión: las empresas que estás estudiando, con tu precio objetivo, tus notas
y tu opinión sobre cada ley de Buffett. Se guarda en datos/lista/lista.json, solo en este equipo (fuera de git).
"""
import datetime as dt
import json
import os
from pathlib import Path

import leyes as lw

ARCHIVO = Path(__file__).resolve().parent / "datos" / "lista" / "lista.json"
OPINIONES = ["A favor", "En contra", "Pendiente"]
# Las leyes sobre la empresa y su precio; las de conducta son sobre quien invierte, no sobre la empresa
LEYES = [(n, ley) for n, ley in enumerate(lw.LEYES, 1) if ley["grupo"] != "La conducta del inversor"]


def leer():
    """{ticker: {empresa, agregada, precio_inicial, precio_objetivo, nota, leyes: {título: {opinion, nota}}}}"""
    if not ARCHIVO.exists():
        return {}
    return json.loads(ARCHIVO.read_text(encoding="utf-8"))


def _guardar(lista):
    ARCHIVO.parent.mkdir(parents=True, exist_ok=True)
    temporal = ARCHIVO.with_suffix(".tmp")   # se reemplaza de una vez: un corte a mitad no deja la lista dañada
    temporal.write_text(json.dumps(lista, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporal, ARCHIVO)


def agregar(ticker, empresa, precio):
    lista = leer()
    if ticker not in lista:
        lista[ticker] = {"empresa": empresa, "agregada": f"{dt.date.today()}", "precio_inicial": precio,
                         "precio_objetivo": None, "nota": "", "leyes": {}}
        _guardar(lista)


def quitar(ticker):
    lista = leer()
    if lista.pop(ticker, None) is not None:
        _guardar(lista)


def guardar(ticker, **campos):
    lista = leer()
    lista[ticker].update(campos)
    _guardar(lista)


def avance(empresa):
    """(leyes a favor, en contra, total) según tus opiniones."""
    opiniones = [x.get("opinion") for x in empresa["leyes"].values()]
    return opiniones.count("A favor"), opiniones.count("En contra"), len(LEYES)
