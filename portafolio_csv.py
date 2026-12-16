"""Formato de intercambio de operaciones del portafolio."""

import csv
from io import StringIO

import portafolio as pf

ENCABEZADO = ("fecha", "operacion", "ticker", "acciones", "precio_usd", "comision_usd",
              "importe", "moneda", "tipo_cambio", "referencia", "pendiente")
REQUERIDOS = {"fecha", "operacion", "importe"}
_OPERACIONES = {o.casefold(): o for o in pf.OPERACIONES} | {"division": pf.DIVISION}


def _numero(texto):
    return float(texto.replace(",", ".")) if texto else None


def cargar(contenido):
    texto = contenido.decode("utf-8-sig")
    primera = next((linea for linea in texto.splitlines() if linea.strip()), "")
    separador = ";" if ";" in primera else ","
    lector = csv.DictReader(StringIO(texto.lstrip("\r\n"), newline=""), delimiter=separador, strict=True)
    movimientos = []
    try:
        campos = [c.strip().lower() for c in (lector.fieldnames or [])]
        if len(campos) != len(set(campos)) or not REQUERIDOS <= set(campos) or set(campos) - set(ENCABEZADO):
            raise ValueError("El encabezado del CSV debe seguir la plantilla de LongX.")
        lector.fieldnames = campos
        for fila in lector:
            if None in fila or None in fila.values():
                raise ValueError("El número de columnas difiere del encabezado.")
            fila = {c: v.strip() for c, v in fila.items()}
            if not any(fila.values()):
                continue
            operacion = _OPERACIONES.get(fila["operacion"].casefold())
            if not fila["fecha"] or operacion is None:
                raise ValueError("Indica una fecha en formato AAAA-MM-DD y un tipo de operación de la plantilla.")
            pendiente = fila.get("pendiente", "")
            if pendiente not in ("", "0", "1"):
                raise ValueError("La columna pendiente acepta 0 o 1.")
            movimiento = pf.preparar_movimiento(
                operacion, fila.get("ticker", "").upper(), _numero(fila.get("acciones")),
                _numero(fila.get("precio_usd")), _numero(fila.get("comision_usd")) or 0.0,
                fecha=fila["fecha"], importe=_numero(fila["importe"]), moneda=fila.get("moneda", "").upper() or "USD",
                tipo_cambio=_numero(fila.get("tipo_cambio")), referencia=fila.get("referencia"), pendiente=pendiente == "1",
            )
            movimientos.append(movimiento)
    except (ValueError, csv.Error) as error:
        raise ValueError(f"Fila {lector.line_num} del CSV · {error}") from error
    if not movimientos:
        raise ValueError("El CSV no contiene operaciones.")
    return movimientos


def exportar(movimientos):
    archivo = StringIO(newline="")
    escritor = csv.writer(archivo, delimiter=";")
    escritor.writerow(ENCABEZADO)
    for m in movimientos:
        importe = m["importe_origen"] if m["moneda"] == "CLP" else m["importe"]
        escritor.writerow((m["fecha"], m["operacion"], m["ticker"], m["acciones"], m["precio"], m["comision"],
                           importe, m["moneda"], m["tipo_cambio"], m["referencia"], m["pendiente"]))
    return archivo.getvalue().encode("utf-8-sig")
