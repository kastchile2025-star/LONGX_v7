"""Presentación en PDF de las empresas del último corte registrado de LongX."""

from pathlib import Path
from textwrap import fill

import matplotlib.dates as mdates
import pandas as pd
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure

import analistas as an
import estrategia as es
import nombres_es
import oportunidades as op

FONDO, TINTA, SUAVE, AZUL, VERDE = "#f7f8fc", "#152339", "#52647a", "#165dbe", "#007d72"
CARPETA_PRESENTACIONES = Path(__file__).resolve().parent / "salidas"


def ruta_presentacion(fecha):
    return CARPETA_PRESENTACIONES / f"longx-empresas-{fecha:%Y-%m-%d}.pdf"


def diapositiva(apartado, titulo, subtitulo):
    fig = Figure(figsize=(16, 9), facecolor=FONDO)
    fig.text(.055, .943, apartado, fontsize=12, weight="bold", color=AZUL)
    fig.text(.055, .870, titulo, fontsize=34, weight="bold", color=TINTA)
    fig.text(.056, .817, subtitulo, fontsize=13, color=SUAVE)
    return fig


def texto(fig, x, y, contenido, tamano=13, ancho=57, **estilo):
    return fig.text(x, y, fill(contenido, ancho), fontsize=tamano, va="top", color=TINTA,
                    linespacing=1.36, parse_math=False, **estilo)


def etiqueta(fig, x, y, contenido):
    fig.text(x, y, contenido, fontsize=10, color=SUAVE, weight="bold", va="top", parse_math=False)


def monto(x):
    return f"US${x:,.2f}" if pd.notna(x) else "—"


def cierre_y_valor(fila, precio):
    cierre = precio.get(fila.cierre_datos)
    valor = cierre / (1 - fila.margen_seguridad) if pd.notna(cierre) and fila.margen_seguridad < 1 else None
    return cierre, valor


def notas_del_corte(ticker, fecha, splits):
    ultimo_split = splits.loc[splits["fecha"].le(fecha), "fecha"].max()
    notas = an.vigentes(an.notas_documentadas(ticker, fecha), hoy=fecha, desde=ultimo_split)
    return notas.sort_values("fecha", ascending=False).head(2)


def datos_del_corte(datos, fecha, cierre):
    empresas, anual, precios, splits = datos
    return empresas, anual[anual["fin"].le(fecha)], precios.loc[:cierre], splits[splits["fecha"].le(cierre)]


def evaluar_corte(datos):
    _, _, precios, splits = datos
    return op.evaluar(datos, (precios.iloc[-1], splits.iloc[:0]), es.TASA, es.CRECIMIENTO_MAX,
                      es.CRECIMIENTO_FINAL, es.MARGEN).set_index("ticker")


def motivo_corte(fila, evaluacion=None):
    razon = f"Aprobó {fila.calidad} pruebas y cumplió el margen mínimo del {es.MARGEN:.0%}."
    if evaluacion is not None and pd.notna(evaluacion.get("margen_seguridad")) \
            and abs(evaluacion["margen_seguridad"] - fila.margen_seguridad) < .0001:
        fallas = [op.PRUEBAS[p][0] for p in op.CALIDAD if evaluacion[p] is False]
        if fallas:
            razon += " Quedó pendiente «" + "», «".join(fallas) + "»."
    return razon


def resumen(pdf, elegidas, empresas, fecha):
    fig = diapositiva("LONGX  /  ESTRATEGIA", "Empresas seleccionadas",
                      f"Corte del {fecha:%d-%m-%Y} · Cierres al {elegidas.cierre_datos.max():%d-%m-%Y}")
    ax = fig.add_axes([.10, .29, .47, .44], facecolor=FONDO)
    filas = elegidas.iloc[::-1]
    barras = ax.barh(filas["ticker"], filas["margen_seguridad"] * 100, color=AZUL, height=.54)
    ax.bar_label(barras, labels=[f"{x:.1%}" for x in filas["margen_seguridad"]], padding=8, color=TINTA, fontsize=11)
    ax.axvline(es.MARGEN * 100, color=SUAVE, ls="--", label="Umbral del 25 %")
    ax.set(xlim=(0, max(75, filas["margen_seguridad"].max() * 100 + 12)),
           xlabel="Margen de seguridad del modelo (%)")
    ax.legend(frameon=False, loc="lower right")
    for lado in ("top", "right", "left"):
        ax.spines[lado].set_visible(False)
    ax.tick_params(length=0, labelsize=11)
    etiqueta(fig, .635, .716, "SELECCIÓN SIMULADA")
    for i, fila in enumerate(elegidas.itertuples()):
        nombre = empresas.at[fila.ticker, "empresa"] if fila.ticker in empresas.index else fila.ticker
        texto(fig, .635, .673 - i * .052, f"{fila.ticker}   {nombre} · {fila.calidad}/7", 13, 60)
    texto(fig, .635, .333, f"Peso objetivo del {es.PESO:.0%} por empresa. Efectivo objetivo del "
          f"{1 - len(elegidas) * es.PESO:.0%}.", 13, 42)
    texto(fig, .056, .180, "El filtro exige al menos seis pruebas aprobadas de siete medibles y un margen de seguridad "
          "de al menos 25 %. El modelo descuenta los flujos al 10 % con un crecimiento inicial máximo de 10 % y "
          "terminal de 3 %. Las notas de analistas se muestran como contexto.", 12, 138)
    etiqueta(fig, .056, .067, "Fuente · Corte registrado y datos locales de LongX · Simulación")
    pdf.savefig(fig)


def ficha(pdf, fila, empresa, h, precio, perfil, notas, evaluacion):
    nombre = empresa.empresa if empresa is not None else fila.ticker
    fig = diapositiva(f"LONGX  /  {fila.ticker}", nombre, nombres_es.sector(fila.sector))
    texto(fig, .056, .775, perfil.get("negocio", f"Industria según LongX · {nombres_es.industria(getattr(empresa, 'industria', None)) or nombres_es.sector(fila.sector)}."),
          14, 123)
    if not h.empty:
        anual = h.iloc[-1]
        ventas = f"US${anual.ingresos / 1e9:,.2f} mil millones" if pd.notna(anual.ingresos) else "—"
        utilidad = f"US${anual.utilidad / 1e9:,.2f} mil millones" if pd.notna(anual.utilidad) else "—"
        etiqueta(fig, .056, .704, f"Ejercicio al {anual.fin:%d-%m-%Y}   ·   Ventas {ventas}   ·   Utilidad neta {utilidad}")
    cierre, valor = cierre_y_valor(fila, precio)
    for x, rotulo, dato in zip((.056, .30, .54, .77), ("CIERRE DEL CORTE", "VALOR ESTIMADO LONGX",
                                                       "MARGEN DE SEGURIDAD", "PRUEBAS APROBADAS"),
                               (monto(cierre), monto(valor), f"{fila.margen_seguridad:.1%}", f"{fila.calidad}/7")):
        etiqueta(fig, x, .674, rotulo)
        texto(fig, x, .643, dato, 21, weight="bold")

    cotizacion = fig.add_axes([.10, .367, .44, .19], facecolor=FONDO)
    etiqueta(fig, .056, .589, "PRECIO · USD POR ACCIÓN · ÚLTIMOS 24 MESES")
    if not precio.empty:
        p = precio.loc[fila.cierre_datos - pd.DateOffset(years=2):]
        cotizacion.plot(p.index, p, color=AZUL, lw=1.9)
        cotizacion.xaxis.set_major_locator(mdates.MonthLocator(interval=4))
        cotizacion.xaxis.set_major_formatter(mdates.DateFormatter("%m/%Y"))

    utilidad = fig.add_axes([.10, .110, .44, .16], facecolor=FONDO)
    etiqueta(fig, .056, .306, "UTILIDAD Y GANANCIAS DEL DUEÑO · MILES DE MILLONES DE USD")
    if not h.empty:
        utilidad.plot(h["fin"].dt.year, h["utilidad"] / 1e9, "o-", color=AZUL, label="Utilidad neta", lw=1.75)
        utilidad.plot(h["fin"].dt.year, h["dueno"] / 1e9, "s--", color=VERDE, label="Ganancias del dueño", lw=1.6)
        utilidad.set_xticks(h["fin"].dt.year.unique())
        utilidad.legend(frameon=False, fontsize=9, ncol=2, loc="best")
    for ax in (cotizacion, utilidad):
        ax.spines[["top", "right"]].set_visible(False)
        ax.tick_params(labelsize=10, colors=SUAVE)
        ax.grid(axis="y", alpha=.22)

    etiqueta(fig, .585, .589, "POR QUÉ ENTRÓ")
    texto(fig, .585, .560, motivo_corte(fila, evaluacion), 12, 58)
    etiqueta(fig, .585, .458, "QUÉ VIGILAR")
    texto(fig, .585, .429, perfil.get("riesgo", "Revisar los factores de riesgo del último informe anual."), 12, 59)
    etiqueta(fig, .585, .335, "EVENTO DE LA EMPRESA")
    texto(fig, .585, .306, perfil.get("evento", "Consulta los hechos relevantes de la SEC en la ficha de LongX."),
          12, 59, url=perfil.get("enlace"))
    etiqueta(fig, .585, .225, "NOTAS PÚBLICAS DE ANALISTAS")
    if notas.empty:
        texto(fig, .585, .195, "Sin nota documentada en el corte de la presentación.", 12, 60)
    for i, nota in enumerate(notas.itertuples()):
        previo = f"{monto(nota.objetivo_previo)} → " if pd.notna(nota.objetivo_previo) else ""
        texto(fig, .585, .195 - .053 * i, f"{nota.fecha:%d-%m-%Y} · {nota.firma} · {previo}{monto(nota.objetivo)}",
              11, 64, url=nota.enlace)
    if len(notas) == 1 and notas.iloc[0]["firma"] != "JP Morgan":
        texto(fig, .585, .148, "Sin objetivo de JP Morgan verificado para este corte.", 10, 64)

    fig.text(.056, .039, f"LongX · Cierre {fila.cierre_datos:%d-%m-%Y} · Precio ajustado por splits · Estados anuales (SEC)",
             fontsize=9, color=SUAVE)
    if perfil:
        fig.text(.585, .039, "Abrir fuente empresarial", fontsize=9, color=AZUL,
                 url=perfil.get("enlace_negocio", perfil["enlace"]))
    pdf.savefig(fig)


def generar():
    cortes = es.cortes_locales()
    if cortes.empty:
        raise ValueError("Registra un corte para generar la presentación.")
    fecha = cortes["fecha"].max()
    elegidas = es.elegir(cortes[cortes["fecha"].eq(fecha)])
    if elegidas.empty:
        raise ValueError("El último corte no tiene empresas seleccionadas.")
    perfiles = an.empresas_documentadas()["perfiles"]
    datos = datos_del_corte(op.cargar(), fecha, elegidas["cierre_datos"].max())
    empresas, anual, precios, splits = datos
    empresas = empresas.set_index("ticker")
    detalle = evaluar_corte(datos)
    destino = ruta_presentacion(fecha)
    destino.parent.mkdir(parents=True, exist_ok=True)
    with PdfPages(destino, metadata={"Title": "LongX · Empresas seleccionadas", "Subject": "Selección simulada"}) as pdf:
        resumen(pdf, elegidas, empresas, fecha)
        for fila in elegidas.itertuples():
            empresa = empresas.loc[fila.ticker] if fila.ticker in empresas.index else None
            precio = precios.get(fila.ticker, pd.Series(dtype=float)).loc[:fila.cierre_datos].dropna()
            eventos_split = splits[splits["ticker"].eq(fila.ticker)]
            h = op.historia(anual[anual["cik"].eq(empresa.cik)], eventos_split, precio).tail(5) if empresa is not None else pd.DataFrame()
            notas = notas_del_corte(fila.ticker, fecha, eventos_split)
            evaluacion = detalle.loc[fila.ticker] if fila.ticker in detalle.index else None
            ficha(pdf, fila, empresa, h, precio, perfiles.get(fila.ticker, {}), notas, evaluacion)
    return destino


if __name__ == "__main__":
    print(generar())
