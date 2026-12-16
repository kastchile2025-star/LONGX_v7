"""Página "Inversión": el S&P 500 (precio, valuación, plazos e historia), las empresas (buscador de oportunidades, comparador
y lista de seguimiento), Warren Buffett (sus leyes, casos del libro, y los resultados, cartas e informes de Berkshire
Hathaway), Benjamin Graham (sus 7 criterios), el portafolio y las novedades de cada día."""
import logging
import re
from types import SimpleNamespace

import pandas as pd
import streamlit as st

import acuerdos as ac
import analistas as an
import berkshire as bk
import casos
import empresas_extra as ex
import graficos_interactivos as gi
import graham as gr
import indices_empresas as ix
import leyes as lw
import lista as ls
import mercado as mk
import modelo_btc_macro as mb
import nombres_es
import oportunidades as op
import panel_analistas as pa
import panel_criterios as cr
import panel_estrategia as pe
import panel_ficha as fc
import panel_graham as pg
import panel_novedades as pn
import panel_portafolio as pp
import sp500

TEMA = st.context.theme.type or "light"
PERIODOS = {"1 año": 1, "5 años": 5, "10 años": 10, "Todo": None}

st.title("Inversión")
seccion = st.segmented_control("Sección", ["S&P 500", "Empresas", "Warren Buffett", "Benjamin Graham", "Portafolio",
                                           "Novedades"],
                               default="S&P 500", required=True, key="seccion", bind="query-params", label_visibility="collapsed")


# ------------------------------------------------------------------------------
# S&P 500
# ------------------------------------------------------------------------------
@st.cache_data(ttl="15m", show_spinner="Descargando el S&P 500…")
def cargar_sp500():
    return sp500.descargar(), sp500.descargar_vix()


def seccion_sp500():
    try:
        h, vix = cargar_sp500()
    except Exception as e:
        st.error(f"No se pudieron descargar los datos del S&P 500: {e}", icon=":material/cloud_off:")
        st.button("Reintentar", icon=":material/refresh:")
        return
    k = sp500.indicadores(h)
    st.caption(f"Cierres diarios de Yahoo Finance (^GSPC) hasta el {k['fecha']:%d-%m-%Y}; se renuevan cada 15 minutos y, "
               "con el mercado abierto, el último valor es el precio en curso. El índice no incluye dividendos.")

    with st.grid(3):
        st.metric("S&P 500", f"{k['cierre']:,.0f}", f"{k['dia']:+.2%} en el día", border=True, height="stretch",
                  chart_data=h["Cierre"].iloc[-90:], chart_type="area", help="Gráfico: últimas 90 sesiones.")
        st.metric(f"En {k['fecha'].year}", f"{k['anio']:+.1%}", f"{k['meses12']:+.1%} en 12 meses", border=True,
                  height="stretch")
        st.metric("Desde el máximo", f"{k['caida']:.1%}", f"máximo {k['maximo']:,.0f} el {k['f_maximo']:%d-%m-%Y}",
                  delta_color="off", delta_arrow="off", border=True, height="stretch")
        st.metric("Cruce SMA50 / SMA200", "Muerte" if k["muerte"] else "Dorado", f"desde el {k['f_cruce']:%d-%m-%Y}",
                  delta_color="off", delta_arrow="off", border=True, height="stretch",
                  help="Dorado: la media de 50 días está sobre la de 200. Muerte: está debajo.")
        st.metric("Frente a la SMA200", f"{k['vs_larga']:+.1%}",
                  "sobre la media de 200 días" if k["vs_larga"] > 0 else "bajo la media de 200 días",
                  delta_color="off", delta_arrow="off", border=True, height="stretch")
        st.metric("Volatilidad (30 sesiones)", f"{k['volatilidad']:.0%}",
                  f"VIX {vix.iloc[-1]:.1f}" if vix is not None else "VIX no disponible",
                  delta_color="off", delta_arrow="off", border=True, height="stretch",
                  help="Volatilidad realizada, anualizada. El VIX es la que el mercado de opciones espera a 30 días.")

    tab_precio, tab_caro, tab_plazos, tab_historia = st.tabs(
        ["Precio y tendencia", "¿Está caro?", "Plazos y simulador", "Historia"], key="sp_tabs", on_change="rerun")
    if tab_precio.open:
        with tab_precio:
            sp_precio(h)
    if tab_caro.open:
        with tab_caro:
            sp_valuacion()
    if tab_plazos.open:
        with tab_plazos:
            sp_plazos()
            sp_simulador()
    if tab_historia.open:
        with tab_historia:
            sp_historia(h, k)


def sp_precio(h):
    c = st.container(horizontal=True, vertical_alignment="center", horizontal_alignment="distribute")
    c.subheader("Precio y tendencia")
    periodo = c.segmented_control("Periodo", list(PERIODOS), default="5 años", required=True, key="sp_periodo",
                                  persist_state="session", label_visibility="collapsed")
    anios = PERIODOS[periodo]
    vista = h if anios is None else h.loc[h.index[-1] - pd.DateOffset(years=anios):]
    log = anios is None or anios >= 10
    st.space("small")   # la barra de herramientas del gráfico aparece encima de él: que no tape los controles
    opcion, alt = gi.sp500_precio(vista, TEMA, log=log)
    st.echarts_chart(opcion, height=480, key="sp_precio", alt=alt)
    st.caption(f"Franjas rojas: periodos en cruce de la muerte (SMA{mb.SMA_CORTA} bajo SMA{mb.SMA_LARGA})."
               + (" Escala logarítmica: la misma distancia vertical es el mismo cambio porcentual." if log else ""))
    st.markdown("**Distancia al máximo histórico**")
    opcion, alt = gi.sp500_caida(vista, TEMA)
    st.echarts_chart(opcion, height=260, key="sp_caida", alt=alt)


def sp_historia(h, k):
    st.subheader("Rendimiento por año")
    rend = sp500.rendimiento_anual(h)
    opcion, alt = gi.sp500_anual(rend, TEMA)
    st.echarts_chart(opcion, height=340, key="sp_anual", alt=alt)
    cerrados = rend.iloc[:-1]
    st.caption(f"{(cerrados > 0).mean():.0%} de los {len(cerrados)} años completos terminó al alza, con una mediana de "
               f"{cerrados.median():+.1%}. La barra de {rend.index[-1]} va hasta el {k['fecha']:%d-%m-%Y}. Sin dividendos.")

    st.subheader("Mercados bajistas")
    bajistas = sp500.mercados_bajistas(h)
    fecha = st.column_config.DateColumn(format="DD-MM-YYYY")
    st.dataframe(bajistas.assign(Caída=bajistas["Caída"] * 100), hide_index=True, height="content",
                 column_config={"Máximo": fecha, "Mínimo": fecha, "Recuperación": fecha,
                                "Caída": st.column_config.NumberColumn(format="%.1f %%")},
                 alt=f"{len(bajistas)} caídas de 20 % o más del S&P 500 desde 1954")
    st.caption(f"Caídas de {sp500.BAJISTA:.0%} o más desde un máximo histórico, con precios de cierre, desde 1954 (cuando el índice superó "
               "el máximo de 1929; hasta 1957 tenía 90 empresas). "
               "«Días hasta recuperar» cuenta desde el mínimo hasta volver al máximo anterior.")


@st.cache_data(ttl="6h", show_spinner="Descargando la historia del mercado desde 1871…")
def datos_mercado():
    return mk.shiller()


@st.cache_data(ttl="6h", show_spinner="Descargando el valor de las acciones y el PIB…")
def datos_buffett():
    return mk.indicador_buffett()


def historia_mercado():
    """Datos de Shiller, o None con un aviso si no se pueden leer."""
    try:
        t, aviso = datos_mercado()
    except Exception as e:
        st.error(f"No se pudo descargar la historia del mercado (shillerdata.com): {e}", icon=":material/cloud_off:")
        st.button("Reintentar", icon=":material/refresh:", key="mk_reintentar")
        return None
    if aviso:
        st.warning(aviso, icon=":material/cloud_off:")
    return t


def sp_valuacion():
    t = historia_mercado()
    if t is None:
        return
    v = mk.valuacion(t)
    r, detalle = mk.rendimiento_por_cape(t)
    hoy = r[r["actual"]].iloc[0]
    try:
        b, aviso = datos_buffett()
        b = b["indicador"]
        if aviso:
            st.warning(aviso, icon=":material/cloud_off:")
    except Exception as e:
        b = None
        st.warning(f"No se pudo descargar el indicador de acciones sobre PIB (FRED): {e}", icon=":material/cloud_off:")
    with st.grid(4):
        st.metric("CAPE", f"{v['cape']:.1f}", f"mediana histórica: {v['mediana']:.1f}", delta_color="off",
                  delta_arrow="off", border=True, height="stretch",
                  help="Precio dividido por el promedio de las utilidades de los últimos 10 años, descontada la inflación "
                       "(Robert Shiller). Promediar 10 años evita que un año muy bueno o muy malo engañe.")
        st.metric("Más caro que", f"{v['percentil']:.0%}", f"de los meses desde {t['cape'].dropna().index[0]:%Y}",
                  delta_color="off", delta_arrow="off", border=True, height="stretch",
                  help=f"Según el CAPE. El máximo fue {v['maximo']:.1f}, en {v['f_maximo']:%m-%Y}.")
        st.metric("Acciones / PIB", f"{b.iloc[-1]:.0%}" if b is not None else "—",
                  f"mediana desde {b.index[0]:%Y}: {b.median():.0%}" if b is not None else None, delta_color="off",
                  delta_arrow="off", border=True, height="stretch",
                  help="Se conoce como «indicador Buffett»: en 2001 dijo en la revista Fortune que era probablemente la "
                       "mejor medida única de la valuación del mercado. Aquí: acciones de empresas no financieras sobre "
                       "el PIB (FRED).")
        st.metric("Ventaja sobre los bonos", f"{v['ventaja'] * 100:+.1f} pp",
                  f"mediana histórica: {v['ventaja_mediana'] * 100:+.1f} pp",
                  delta_color="off", delta_arrow="off", border=True, height="stretch",
                  help=f"Rendimiento de las acciones (1 / CAPE = {v['rend_acciones']:.1%}) menos el del bono a 10 años "
                       f"descontada la inflación de la última década ({v['rend_bono']:.1%}).")

    st.subheader("¿Qué pasó después de comprar a cada precio?")
    opcion, alt = gi.rendimiento_cape(r, 10, TEMA)
    st.echarts_chart(opcion, height=340, key="mk_cape_rend", alt=alt)
    st.markdown(f"Con un CAPE en el grupo del de hoy ({hoy['Desde']:.0f} a {hoy['Hasta']:.0f}), los 10 años siguientes "
                f"rindieron una mediana de **{hoy['Mediana']:.1%} al año** sobre la inflación, y en {hoy['Pierde']:.0%} de "
                f"los casos se perdió poder de compra. Con el CAPE más bajo la mediana fue {r['Mediana'].iloc[0]:.1%}.")
    altos = detalle[detalle["cape"] >= v["cape"] * 0.9]
    if 0 < len(altos) < 120:
        st.warning(f"Ese grupo mezcla precios muy distintos. Solo {len(altos)} meses con 10 años posteriores conocidos "
                   f"tuvieron un CAPE de {v['cape'] * 0.9:.0f} o más, entre {altos.index[0]:%m-%Y} y "
                   f"{altos.index[-1]:%m-%Y}, y rindieron una mediana de {altos['rend'].median():+.1%} al año. Son muy pocos "
                   "episodios para tomarlo como una regla.", icon=":material/info:")
    st.caption("Cada mes desde 1881 es un punto de partida, repartidos en cinco grupos iguales. Rendimiento anual con "
               "dividendos y sin inflación. Los periodos de 10 años se superponen: hay unas 14 décadas independientes. El "
               "CAPE dice poco sobre el próximo año y no sirve para adivinar caídas.")
    st.subheader("CAPE desde 1881")
    opcion, alt = gi.cape_historia(t["cape"].dropna(), v["mediana"], TEMA)
    st.echarts_chart(opcion, height=340, key="mk_cape", alt=alt)
    if b is not None:
        st.subheader("Valor de las acciones sobre el PIB")
        opcion, alt = gi.buffett_historia(b, TEMA)
        st.echarts_chart(opcion, height=320, key="mk_buffett", alt=alt)
        st.caption("Las grandes empresas ganan hoy una parte mayor en el extranjero que hace décadas, y eso sube este "
                   "indicador sin que el mercado esté más caro. Conviene mirarlo junto con el CAPE.")


def sp_plazos():
    t = historia_mercado()
    if t is None:
        return
    c = st.container(horizontal=True, vertical_alignment="center", horizontal_alignment="distribute")
    c.subheader("¿Cuántos años hay que quedarse?")
    desde = c.segmented_control("Desde", ["1871", "1950"], default="1871", required=True, key="mk_desde",
                                persist_state="session", format_func=lambda x: f"Desde {x}", label_visibility="collapsed")
    pl = mk.plazos(t, f"{desde}-01-01")
    opcion, alt = gi.plazos_gana(pl, TEMA)
    st.echarts_chart(opcion, height=280, key="mk_plazos", alt=alt)
    porcentaje = st.column_config.NumberColumn(format="%.1f %%")
    vista = pl.assign(**{x: pl[x] * 100 for x in ("Gana", "Peor", "Mediana", "Mejor")})
    st.dataframe(vista, hide_index=True, height="content",
                 column_order=["Años", "Gana", "Peor", "Partida del peor", "Mediana", "Mejor"],
                 column_config={"Gana": st.column_config.NumberColumn("Le ganó a la inflación", format="%.1f %%"),
                                "Peor": porcentaje, "Mediana": porcentaje, "Mejor": porcentaje,
                                "Partida del peor": st.column_config.DateColumn(format="MM-YYYY")},
                 alt="Rendimiento real anual del S&P 500 por plazo: peor, mediana y mejor caso")
    st.caption("Rendimiento anual compuesto con dividendos reinvertidos, descontada la inflación y sin comisiones ni "
               "impuestos, según el mes de compra. Datos de Robert Shiller: precios promedio de cada mes; antes de 1957 "
               "el índice tenía menos empresas.")


def sp_simulador():
    t = historia_mercado()
    if t is None:
        return
    st.subheader("¿Cuánto tendrías hoy?")
    ultimo = int(t.index[-1].year)
    with st.container(horizontal=True, vertical_alignment="bottom"):
        anio = st.number_input("Año de inicio", 1871, ultimo - 1, ultimo - 20, key="sim_anio", persist_state="session")
        monto = st.number_input("Monto inicial (US$)", 0, 10_000_000, 1_000, step=500, key="sim_monto",
                                persist_state="session")
        aporte = st.number_input("Aporte mensual (US$)", 0, 100_000, 100, step=50, key="sim_aporte",
                                 persist_state="session")
        comision = st.number_input("Comisión anual del fondo (%)", 0.0, 5.0, 0.03, step=0.1, format="%.2f",
                                   key="sim_comision", persist_state="session",
                                   help="Los fondos indexados al S&P 500 más baratos cobran unos 0,03 %; muchos fondos "
                                        "activos, cerca de 1 %.")
    if monto + aporte == 0:
        st.info("Escribe un monto inicial o un aporte mensual.", icon=":material/edit:")
        return
    r = mk.simular(t, f"{anio}-01-01", monto, aporte, comision / 100)
    u = r.iloc[-1]
    costo = u["sin_comision"] - u["saldo"]
    with st.grid(4):
        st.metric("Saldo hoy", f"US${u['saldo']:,.0f}", f"aportaste US${u['aportado']:,.0f}", delta_color="off",
                  delta_arrow="off", border=True, height="stretch")
        st.metric("Rendimiento anual", f"{r.attrs['tir']:.1%}", f"{r.attrs['tir_real']:+.1%} sobre la inflación",
                  delta_color="off", delta_arrow="off", border=True, height="stretch",
                  help="Tasa que iguala todos tus aportes con el saldo de hoy (TIR).")
        st.metric("Ganancia en poder de compra", f"US${u['saldo'] - u['aportado_hoy']:,.0f}",
                  f"tus aportes valen US${u['aportado_hoy']:,.0f} de hoy", delta_color="off", delta_arrow="off",
                  border=True, height="stretch")
        st.metric("Costo de la comisión", f"US${costo:,.0f}",
                  f"{costo / u['sin_comision']:.1%} de lo que tendrías sin ella",
                  delta_color="off", delta_arrow="off", border=True, height="stretch")
    opcion, alt = gi.simulacion(r, costo > 0.02 * u["sin_comision"], TEMA)   # con menos, las dos líneas se tapan
    st.echarts_chart(opcion, height=380, key="sim_grafico", alt=alt)
    valor = t["nominal"].loc[f"{anio}-01-01":]
    caida = valor / valor.cummax() - 1
    st.caption(f"Desde enero de {anio}, con dividendos reinvertidos y sin impuestos. En ese periodo el índice llegó a caer "
               f"{abs(caida.min()):.0%} desde su máximo (mínimo en {caida.idxmin():%m-%Y}, con promedios mensuales). Los "
               "fondos indexados existen desde los años setenta: antes es una reconstrucción. El pasado no garantiza lo que "
               "viene.")


# ------------------------------------------------------------------------------
# Warren Buffett
# ------------------------------------------------------------------------------
def descargar_berkshire():
    with st.status("Descargando los documentos de Berkshire (unos minutos la primera vez)…", expanded=True) as estado:
        barra = st.progress(0.0)
        nuevos, errores = bk.actualizar(lambda i, n, t: barra.progress(i / n, text=f"{t} ({i + 1} de {n})"))
        barra.progress(1.0, text="Listo")
        for e in errores:
            st.warning(e)
        estado.update(label=f"{len(nuevos)} documentos nuevos" + (f" y {len(errores)} errores" if errores else ""),
                      state="error" if errores else "complete")
    return errores


def seccion_buffett():
    if not bk.disponible():
        st.info("Todavía no está la base de datos de Berkshire en este equipo. Se descargan las cartas a los accionistas "
                "desde 1977 y los informes anuales desde 1995 del sitio oficial.", icon=":material/database:")
        if st.button("Descargar informes y cartas", type="primary", icon=":material/download:") \
                and not descargar_berkshire():
            st.rerun()
        return

    docs, res, tot = bk.documentos(), bk.resultados(), bk.resumen()
    docs = docs[~gr.es_de_graham(docs["titulo"])].reset_index(drop=True)   # tiene su propia sección
    cartas, informes, libros = (docs[docs["tipo"] == t] for t in ("carta", "informe", "libro"))
    st.caption(f"Fuente: berkshirehathaway.com. {len(cartas)} cartas a los accionistas ({cartas['anio'].min()}–"
               f"{cartas['anio'].max()}) y {len(informes)} informes anuales ({informes['anio'].min()}–"
               f"{informes['anio'].max()})" + (f", más {', '.join(libros['titulo'])}" if len(libros) else "")
               + f". Warren Buffett escribió las cartas hasta la de {bk.ULTIMA_CARTA_BUFFETT}; la siguiente la firma "
               "Greg Abel.")

    comp, total = tot.loc["compuesta"], tot.loc["total"]
    gana = (res["berkshire"] > res["sp500"]).sum()
    with st.grid(3):
        st.metric(f"Berkshire, ganancia anual compuesta {comp['periodo']}", f"{comp['berkshire']:.1f} %",
                  f"S&P 500 con dividendos: {comp['sp500']:.1f} %", delta_color="off", delta_arrow="off", border=True,
                  height="stretch")
        st.metric(f"Ganancia total {total['periodo']}", f"{total['berkshire']:,.0f} %",
                  f"S&P 500 con dividendos: {total['sp500']:,.0f} %", delta_color="off", delta_arrow="off", border=True,
                  height="stretch")
        st.metric("Años en que superó al S&P 500", f"{gana} de {len(res)}", f"{gana / len(res):.0%} de los años",
                  delta_color="off", delta_arrow="off", border=True, height="stretch")

    tab_leyes, tab_casos, tab_buscar, tab_res, tab_docs = st.tabs(
        ["Leyes de Buffett", "Casos del libro", "Buscar en los documentos", "Berkshire vs. S&P 500", "Documentos"],
        key="bk_tabs", on_change="rerun")
    if tab_leyes.open:
        with tab_leyes:
            seccion_leyes()
    if tab_casos.open:
        with tab_casos:
            seccion_casos()
    if tab_buscar.open:
        with tab_buscar:
            buscador(docs)
    if tab_res.open:
        with tab_res:
            berkshire_vs_sp500(res, informes)
    if tab_docs.open:
        with tab_docs:
            biblioteca(docs)


def berkshire_vs_sp500(res, informes):
    st.markdown("**Valor de US\\$1 invertido a fines de 1964**")
    opcion, alt = gi.berkshire_crecimiento(res, TEMA)
    st.echarts_chart(opcion, height=420, key="bk_crecimiento", alt=alt)
    st.caption("Escala logarítmica. Se acumula el cambio anual publicado, que viene redondeado a un decimal: el valor "
               "final puede diferir un poco de la ganancia total oficial.")
    st.markdown("**Diferencia de cada año**")
    opcion, alt = gi.berkshire_diferencia(res, TEMA)
    st.echarts_chart(opcion, height=340, key="bk_diferencia", alt=alt)
    st.caption("Cambio del precio de la acción de Berkshire menos el del S&P 500 con dividendos, en puntos "
               f"porcentuales. Tabla oficial del informe anual {informes['anio'].max()}.")


def buscador(docs):
    tipos = [t for t in ("carta", "informe", "libro") if (docs["tipo"] == t).any()]
    nombres = {"carta": "Cartas", "informe": "Informes", "libro": "Libro"}
    c = st.columns([3, 1.4, 2], vertical_alignment="bottom")
    texto = c[0].text_input("Buscar (los documentos están en inglés)", key="bk_texto", persist_state="session",
                            placeholder='Por ejemplo: float, "margin of safety", "economic moat"',
                            help="Con varias palabras, tienen que estar todas en la misma página. Entre comillas se "
                                 "busca la frase exacta. Encuentra también variantes (invest, investing, invested).")
    tipo = c[1].segmented_control("En", tipos, default="carta", required=True, key="bk_tipo",
                                  persist_state="session", format_func=nombres.get)
    anios = docs.loc[docs["tipo"] == tipo, "anio"]
    lo, hi = int(anios.min()), int(anios.max())
    if lo < hi:
        desde, hasta = c[2].slider("Años", lo, hi, (lo, hi), key=f"bk_anios_{tipo}", persist_state="session")
    else:   # el libro es un solo documento: no hay años que elegir
        desde = hasta = lo
        c[2].caption(", ".join(docs.loc[docs["tipo"] == tipo, "titulo"]))
    if not texto.strip():
        st.caption("Escribe un tema para ver qué decían las cartas, los informes o el libro sobre él.")
        return
    filas, total, por_anio = bk.buscar(texto, tipo, desde, hasta)
    if not total:
        st.info("No hay resultados. Prueba con menos palabras, en inglés, o amplía los años.",
                icon=":material/search_off:")
        return
    unidad = "página" if total == 1 else "páginas"
    if desde < hasta:
        st.markdown(f"**{total} {unidad}** en {len(por_anio)} de {hasta - desde + 1} años"
                    + (f"; se muestran las {len(filas)} más relevantes" if total > len(filas) else ""))
        opcion, alt = gi.menciones(por_anio, desde, hasta, TEMA)
        st.echarts_chart(opcion, height=160, key="bk_menciones", alt=alt)
    else:
        st.markdown(f"**{total} {unidad}**" + (f"; se muestran las {len(filas)} más relevantes"
                                               if total > len(filas) else ""))
    for f in filas.itertuples():
        with st.container(border=True):
            pag = "" if pd.isna(f.pagina) else f", página {int(f.pagina)} del PDF"
            if pd.isna(f.url) or not f.url:
                st.markdown(f"**{f.titulo}**{pag} · copia local en Documentos")
            else:
                enlace = f.url if pd.isna(f.pagina) else f"{f.url}#page={int(f.pagina)}"
                st.markdown(f"**{f.titulo}**{pag} · [abrir original]({enlace})")
            st.markdown(bk.extracto_md(f.extracto))


def biblioteca(docs):
    oficiales = docs[docs["tipo"].isin(["carta", "informe"])]
    vista = oficiales.pivot(index="anio", columns="tipo", values="url").sort_index(ascending=False).reset_index()
    st.dataframe(vista, hide_index=True, height=360,
                 column_order=["anio", "carta", "informe"],
                 column_config={"anio": st.column_config.NumberColumn("Año", format="%d"),
                                "carta": st.column_config.LinkColumn("Carta a los accionistas", display_text="Abrir carta"),
                                "informe": st.column_config.LinkColumn("Informe anual", display_text="Abrir informe")},
                 alt="Enlaces oficiales a cada carta e informe anual de Berkshire por año")
    st.caption("Los enlaces abren el original en berkshirehathaway.com, que no publica informes completos anteriores a "
               f"{bk.PRIMER_INFORME}. La copia local está en datos/berkshire/.")
    libros = docs[docs["tipo"] == "libro"]
    if len(libros):
        st.markdown("**Libros** (solo en este equipo, en datos/berkshire/libros/): "
                    + "; ".join(f"{t.titulo}, {int(t.num_paginas)} páginas" for t in libros.itertuples()))
    c = st.container(horizontal=True, vertical_alignment="bottom")
    i = c.selectbox("Copia local", docs.index, format_func=lambda n: docs.at[n, "titulo"], key="bk_copia")
    archivo = bk.CARPETA / docs.at[i, "archivo"]
    if archivo.exists():
        nombre = archivo.name if docs.at[i, "tipo"] == "libro" else f"berkshire_{docs.at[i, 'tipo']}_{archivo.name}"
        c.download_button("Guardar copia", archivo.read_bytes(), icon=":material/download:", file_name=nombre)
    if c.button("Buscar documentos nuevos", icon=":material/refresh:",
                help="Descarga las cartas e informes que falten. El informe de cada año sale a fines de febrero."):
        descargar_berkshire()
    st.caption("Para agregar otro libro en PDF a la base: `.venv\\Scripts\\python.exe berkshire.py --libro "
               "\"ruta.pdf\" --titulo \"Título\" --anio 2005`")


# ------------------------------------------------------------------------------
# Leyes de Warren Buffett
# ------------------------------------------------------------------------------
@st.cache_data(show_spinner=False)
def citas_ubicadas(marca):
    """Página y enlace de cada cita (se recalcula si cambia la base de datos)."""
    return lw.ubicar()


def _cita_md(texto):
    return texto.replace("$", "\\$").replace("*", "\\*")


def seccion_leyes():
    ubic = citas_ubicadas(bk.DB.stat().st_mtime)
    total = sum(len(ley["evidencia"]) for ley in lw.LEYES)
    c = st.container(horizontal=True, vertical_alignment="center", horizontal_alignment="distribute")
    c.markdown(f"**{len(lw.LEYES)} leyes** sacadas de las cartas de Buffett a los accionistas (1977–2024) y de *The "
               "Warren Buffett Way* (Hagstrom, 2005).")
    nombres = {k: v[0] for k, v in op.PRUEBAS.items()}
    c.download_button("Descargar en Markdown", lw.markdown(nombres), file_name="leyes_de_warren_buffett.md",
                      icon=":material/download:", mime="text/markdown")
    st.caption(f"Cómo se armaron: búsquedas de texto completo en las cartas, los informes y el libro, y lectura de los "
               "pasajes encontrados y de los capítulos centrales del libro (los 12 principios y la cartera "
               f"concentrada); no es una lectura completa de cada documento. {len(ubic)} de las {total} citas están "
               "comprobadas textuales en su documento; cada una enlaza a su original. Las traducciones son propias.")
    n = 0
    for grupo in lw.GRUPOS:
        st.subheader(grupo, anchor=False)
        for ley in (x for x in lw.LEYES if x["grupo"] == grupo):
            n += 1
            medida = " :material/query_stats:" if ley["pruebas"] else ""
            with st.expander(f"**{n}. {ley['titulo']}**{medida}", expanded=n == 1):
                st.markdown(ley["idea"])
                for i, ev in enumerate(ley["evidencia"]):
                    u = ubic.get((lw.LEYES.index(ley) + 1, i))
                    ref, url = lw.referencia(ev, u), lw.enlace(u)
                    fuente = f"[{ref}]({url})" if url else ref
                    st.markdown(f"> “{_cita_md(ev['cita'])}”  \n> — {fuente}")
                    st.caption(ev["es"])
                pg.raiz_en_graham(ley["titulo"])
                if ley["pruebas"]:
                    pruebas = ", ".join(f"«{op.PRUEBAS[p][0]}»" for p in ley["pruebas"])
                    st.markdown(f":material/query_stats: **Se mide en Empresas → Oportunidades:** {pruebas}.")
                st.markdown("**Preguntas para revisar a mano**\n" + "\n".join(f"- {q}" for q in ley["preguntas"]))
    st.caption(":material/query_stats: la ley tiene una prueba automática en Empresas → Oportunidades.")


# ------------------------------------------------------------------------------
# Casos del libro
# ------------------------------------------------------------------------------
def seccion_casos():
    st.markdown("Cinco compras de Buffett con las cifras del capítulo 8 de *The Warren Buffett Way*. Mueve los supuestos "
                "para ver cuánto cambia el valor y qué margen de seguridad tenía.")
    nombre = st.segmented_control("Caso", [x["nombre"] for x in casos.CASOS], default=casos.CASOS[0]["nombre"],
                                  required=True, key="caso", persist_state="session", label_visibility="collapsed")
    x = next(x for x in casos.CASOS if x["nombre"] == nombre)
    st.subheader(f"{x['nombre']}, {x['anio']}", anchor=False)
    st.markdown(x["idea"])
    with st.container(horizontal=True, gap="large"):
        crec = st.slider("Crecimiento en los primeros 10 años", 0, 20, round(x["crecimiento"] * 100), format="%d %%",
                         key=f"caso_crec_{nombre}")
        final = st.slider("Crecimiento después", 0, 5, round(x["final"] * 100), format="%d %%", key=f"caso_final_{nombre}")
        tasa = st.slider("Tasa de descuento", 6.0, 15.0, round(x["tasa"] * 100, 2), step=0.01, format="%.2f %%",
                         key=f"caso_tasa_{nombre}", help="El libro parte de la del bono del Tesoro a largo plazo de ese año.")
    valor = op.valor_dos_etapas(x["base"], crec / 100, tasa / 100, final / 100)
    margen = 1 - x["precio"] / valor
    with st.grid(4):
        st.metric("Ganancias de partida", f"US${x['base']:,.1f} M", x["tipo_base"], delta_color="off", delta_arrow="off",
                  border=True, height="stretch")
        st.metric("Precio", f"US${x['precio']:,.0f} M", x["tipo_precio"], delta_color="off", delta_arrow="off",
                  border=True, height="stretch")
        st.metric("Valor con estos supuestos", f"US${valor:,.0f} M", f"{valor / x['precio']:.1f} veces el precio",
                  delta_color="off", delta_arrow="off", border=True, height="stretch")
        st.metric("Margen de seguridad", f"{margen:.0%}",
                  "precio bajo su valor" if margen > 0 else "precio sobre su valor", delta_color="off",
                  delta_arrow="off", border=True, height="stretch")
    crecimientos = sorted({0.0, 0.03, 0.05, 0.08, 0.10, 0.12, 0.15, crec / 100})
    opcion, alt = gi.caso_valor(crecimientos, [op.valor_dos_etapas(x["base"], g, tasa / 100, final / 100)
                                               for g in crecimientos], x["precio"], TEMA)
    st.echarts_chart(opcion, height=320, key="caso_grafico", alt=alt)
    st.success(x["leccion"].replace("$", "\\$"), icon=":material/lightbulb:")
    with st.expander("¿La fórmula de este panel da lo mismo que el libro?"):
        st.dataframe(pd.DataFrame([{"Crecimiento": g * 100, "Valor en el libro": v, "Valor con la fórmula del panel": pn,
                                    "Diferencia": (pn / v - 1) * 100} for g, v, pn in casos.comparar(x)]),
                     hide_index=True, height="content",
                     column_config={"Crecimiento": st.column_config.NumberColumn(format="%.0f %%"),
                                    "Valor en el libro": st.column_config.NumberColumn(format="$%,.0f M"),
                                    "Valor con la fórmula del panel": st.column_config.NumberColumn(format="$%,.0f M"),
                                    "Diferencia": st.column_config.NumberColumn(format="%+.1f %%")},
                     alt="Valor del libro y de la fórmula del panel para cada crecimiento")
        st.caption("El libro redondea sus cifras y, cuando el crecimiento es constante, no hace crecer el primer año: por "
                   "eso el panel da hasta 5 % más en esos casos.")
    st.caption(f"Fuente: The Warren Buffett Way (Hagstrom, 2005), páginas {x['paginas']} del PDF. Millones de dólares de la "
               "época.")


# ------------------------------------------------------------------------------
# Empresas: oportunidades, comparador y lista de seguimiento
# ------------------------------------------------------------------------------
@st.cache_data(max_entries=2, show_spinner="Leyendo los datos de las empresas…")
def datos_oportunidades(marca):
    """`marca` es la fecha de modificación de los datos: si se descargan de nuevo, se vuelven a leer."""
    return op.cargar()


@st.cache_resource(max_entries=1, show_spinner="Leyendo los datos de las empresas…")
def datos_reunidos(marca, marcas_indices, marca_extra):
    """Datos fuera del S&P 500 y datos de todas las empresas, compartidos entre sesiones."""
    return ix.reunir(datos_oportunidades(marca), cr.fuentes_fuera(marcas_indices, marca_extra))


@st.cache_data(ttl="1h", show_spinner="Consultando cotizaciones de Yahoo Finance…")
def cotizadas_hoy():
    try:
        return ex.cotizadas()
    except Exception as error:   # sin el buscador de Yahoo quedan los precios guardados
        logging.getLogger(__name__).info("Buscador de Yahoo Finance no disponible: %s", error)
        return None


@st.cache_data(ttl="1h", show_spinner="Consultando cotizaciones de Yahoo Finance…")
def precios_de_hoy(tickers, desde):
    try:
        return op.precios_hoy(tickers, desde)
    except (OSError, ValueError) as error:
        logging.getLogger(__name__).info("Cotizaciones de Yahoo Finance no disponibles: %s", error)
        return None


@st.cache_data(ttl="12h", max_entries=2, show_spinner="Revisando en la SEC qué empresas están siendo compradas…")
def acuerdos_de_compra(_empresas, _cierres, sello):
    """({cik: acuerdo}, tickers con el precio casi fijo). Si la SEC no responde, vale la última revisión guardada."""
    if not ac.al_dia():
        try:
            ac.actualizar(_empresas, _cierres, maximo=ac.POR_VEZ)
        except (OSError, ValueError) as error:
            logging.getLogger(__name__).info("Acuerdos de compra sin renovar: %s", error)
    return ac.leer(), ac.precio_fijo(_cierres)


@st.cache_data(ttl="12h", show_spinner=False)
def tasa_de_descuento():
    return op.tasa_descuento()


@st.cache_data(max_entries=12, show_spinner="Aplicando las leyes a cada empresa…")
def evaluacion(_datos, cotizaciones, marca, tasa, crecimiento_max, crecimiento_final, margen, margen_sector=None):
    """`marca` renueva la evaluación cuando cambia la copia de los estados financieros."""
    return op.evaluar(_datos, cotizaciones, tasa, crecimiento_max, crecimiento_final, margen, margen_sector)


def descargar_oportunidades(fuente=op, indice=None):
    if pn.ac.en_curso():   # escribe los mismos archivos
        st.warning("La revisión diaria está actualizando estos datos. Espera a que termine: la ves en Novedades.",
                   icon=":material/hourglass_top:")
        return False
    if indice is None:
        titulo = "S&P 500" if fuente is op else ix.OTRAS
        actualizar, disponible = fuente.actualizar, fuente.disponible
    else:
        titulo = indice
        actualizar = lambda progreso: ix.actualizar(indice, progreso)
        disponible = lambda: ix.marca(indice) is not None
    with st.status(f"Descargando datos de {titulo}…", expanded=True) as estado:
        barra = st.progress(0.0)
        try:
            errores = actualizar(lambda i, n, t: barra.progress(min(i / n, 1.0), text=f"{t} ({i + 1} de {n})"))
        except (OSError, ValueError) as error:
            logging.getLogger(__name__).warning("Actualización de empresas interrumpida: %s", error)
            estado.update(label="Actualización pendiente", state="error")
            mensaje = "La fuente de datos no respondió correctamente. Intenta actualizar de nuevo más tarde."
            if disponible():
                mensaje = "La actualización quedó pendiente. Sigue disponible la copia guardada de empresas."
            if isinstance(error, ValueError):
                mensaje += f" Motivo: {error}"
            st.warning(mensaje, icon=":material/cloud_off:")
            return False
        if gr.disponible():   # los informes nuevos traen balances nuevos
            try:
                gr.actualizar_balances(lambda i, n, t: barra.progress(i / n, text=t))
            except (OSError, ValueError) as error:
                logging.getLogger(__name__).info("Balances para los criterios de Graham sin renovar: %s", error)
        barra.progress(1.0, text="Listo")
        if errores:
            with st.expander(f"{len(errores)} avisos"):
                st.markdown("\n".join(f"- {e}" for e in errores))
        estado.update(label="Datos descargados", state="complete")
    datos_oportunidades.clear()
    datos_reunidos.clear()
    precios_de_hoy.clear()
    cotizadas_hoy.clear()
    return True


SI_NO = {True: "✔ Sí", False: "✘ No", None: "—"}
VISTAS = {"Oportunidades": "6 o 7 pruebas de calidad y margen de seguridad",
          "Alta calidad": "6 o 7 pruebas, a cualquier precio",
          "Financieras": "bancos, aseguradoras y gestoras, con 4 pruebas",
          "Todas": "todas las del grupo elegido, con el motivo si no se evaluó"}


def seccion_empresas():
    tab_op, tab_comp, tab_lista, tab_estrategia = st.tabs(["Oportunidades", "Comparar", "Mi lista", "Estrategia"],
                                                        key="emp_tabs", on_change="rerun")
    if tab_estrategia.open:
        with tab_estrategia:
            pe.seccion(TEMA)
        return
    if not op.disponible():
        st.info("Para analizar empresas hacen falta 10 años de estados financieros de las empresas del S&P 500 (de "
                "la SEC) y sus precios (de Yahoo Finance). La descarga tarda 2 o 3 minutos.", icon=":material/database:")
        if st.button("Descargar datos", type="primary", icon=":material/download:", key="op_descargar") and descargar_oportunidades():
            st.rerun()
        return
    if tab_op.open:
        with tab_op:
            seccion_oportunidades()
    if tab_comp.open:
        with tab_comp:
            seccion_comparar()
    if tab_lista.open:
        with tab_lista:
            seccion_lista()


def evaluar_hoy():
    """Evaluación de todas las empresas con los precios de hoy y los supuestos elegidos en Oportunidades. `indice` son los
    datos del S&P 500 y `datos`, los de todas; la columna `sp500` de `r` dice cuáles están en el índice."""
    crec, final, margen = (st.session_state.get(k, v) for k, v in (("op_crec", 10), ("op_final", 3), ("op_margen", 25)))
    marca = op.CARPETA.joinpath("anual.parquet").stat().st_mtime
    datos = datos_oportunidades(marca)
    empresas, _, cierres, splits_guardados = datos
    fecha_copia = cierres.index[-1]
    guardados = cierres.ffill().iloc[-1].dropna()
    nuevos = precios_de_hoy(tuple(empresas["ticker"]), fecha_copia.date())
    if nuevos is None or nuevos[1] < fecha_copia:
        precio, fecha_precio, splits = guardados, fecha_copia, splits_guardados.iloc[:0]
        st.caption(f"Precios de la copia guardada al {fecha_copia:%d-%m-%Y}. Actualización de Yahoo Finance pendiente.")
        st.button("Reintentar cotizaciones", key="op_reintentar_precios", on_click=precios_de_hoy.clear,
                  icon=":material/refresh:")
    else:
        vigentes, fecha_precio, splits = nuevos
        precio = vigentes.combine_first(guardados)
        faltan = len(precio) - len(vigentes)
        if faltan:
            st.caption(f"{len(vigentes)} cotizaciones al {fecha_precio:%d-%m-%Y} y {faltan} de la copia guardada "
                       f"al {fecha_copia:%d-%m-%Y}.")
        else:
            st.caption(f"Cotizaciones del S&P 500 al {fecha_precio:%d-%m-%Y}.")
    bono = None
    try:
        tasa, bono, fecha_bono = tasa_de_descuento()
        texto_tasa = (f"Bono del Tesoro a 10 años al {fecha_bono:%d-%m-%Y} · {bono:.2%}"
                      + (", bajo 7 %: se descuenta a 10 %, como Buffett" if bono < 0.07 else
                         ": se descuenta a esa tasa, como Buffett") + " (libro, p. 149 del PDF).")
    except (OSError, ValueError):
        tasa, texto_tasa = 0.10, "Tasa de descuento de referencia del 10 % mientras se actualiza el dato del bono a 10 años."
    supuestos = (tasa, crec / 100, final / 100, margen / 100)
    r = evaluacion(datos, (precio, splits), marca, *supuestos).assign(sp500=True, indice=ix.SP500)
    marcas_indices, marca_extra = ix.marcas(), ex.marca()
    otras, todas = datos_reunidos(marca, marcas_indices, marca_extra)
    if otras is not None:
        empresas_fuera, _, cierres_fuera, _ = otras
        hoy = cotizadas_hoy() if marca_extra is not None else None
        if hoy is None:
            st.caption(f"Precios fuera del S&P 500 según las copias guardadas hasta el {cierres_fuera.index[-1]:%d-%m-%Y}.")
        sello = ("fuera", marca, marcas_indices, marca_extra)
        extra = evaluacion(otras, (ex.precios(empresas_fuera, cierres_fuera, hoy), splits.iloc[:0]), sello,
                           *supuestos, margen_sector=cr.medianas(marca))
        extra = extra.assign(sp500=False, indice=extra["ticker"].map(empresas_fuera.set_index("ticker")["indice"]))
        r = pd.concat([r, extra], ignore_index=True).astype({p: object for p in op.CALIDAD + ["compra"]})
    acuerdos, fijos = acuerdos_de_compra(todas[0], todas[2], (marca, marcas_indices, marca_extra))
    r = pg.agregar(ac.marcar(r, acuerdos, fijos), todas, (marca, marcas_indices, marca_extra))
    return SimpleNamespace(r=r, indice=datos, datos=todas, empresas=empresas, splits=splits, fecha=pd.Timestamp(fecha_precio), tasa=tasa,
                           bono=bono, texto_tasa=texto_tasa, crec=crec, final=final, margen=margen)


def evaluar_para_graham():
    """La misma evaluación de Oportunidades, o None si todavía no se descargan los datos de las empresas."""
    if op.disponible():
        return evaluar_hoy()
    st.info("Para medir empresas, descarga antes los datos en Empresas.", icon=":material/database:")


def rotulos_empresas(r):
    """{ticker: «Empresa (TICKER)»}, en orden alfabético."""
    e = r.sort_values("empresa")
    return {t: f"{n} ({t})" for t, n in zip(e["ticker"], e["empresa"])}


def texto_calidad(f):
    """«6 de 7», o «3 de 4» en las financieras."""
    if not f.medibles:
        return "Sin medir"
    return f"{f.calidad} de {len(op.CALIDAD_FINANCIERAS if f.financiera else op.CALIDAD)}"


def seccion_oportunidades():
    with st.container(horizontal=True, gap="large"):
        st.slider("Crecimiento máximo en los primeros 10 años", 0, 15, 10, format="%d %%", key="op_crec",
                  persist_state="session",
                  help="Se usa el crecimiento histórico de las ganancias del dueño, con este tope. El libro "
                       "valoró Coca-Cola (1988) con 15 % y 12 %.")
        st.slider("Crecimiento después, para siempre", 0, 5, 3, format="%d %%", key="op_final",
                  persist_state="session",
                  help="El libro usó 5 %. Un valor más bajo es más prudente; tiene que quedar bajo la tasa "
                       "de descuento.")
        st.slider("Margen de seguridad exigido", 0, 50, 25, step=5, format="%d %%", key="op_margen",
                  persist_state="session", help="El libro pone como ejemplo 25 % (comprar a 75 % del valor).")
    ev = evaluar_hoy()
    margen = ev.margen
    st.caption(ev.texto_tasa)
    r = ev.r
    if (~r["sp500"]).any():
        universos = set(r["indice"])
        disponibles = [i for i in (ix.SP500, *ix.INDICES, ix.OTRAS) if i in universos]
        grupo = st.selectbox("Universo de empresas", ["Todas", "Fuera del S&P 500", *disponibles],
                             key="op_universo", persist_state="session",
                             help="Otras cotizadas reúne acciones de NYSE y Nasdaq de la lista ampliada de Yahoo Finance.")
        if grupo == "Fuera del S&P 500":
            r = r[~r["sp500"]]
        elif grupo != "Todas":
            r = r[r["indice"] == grupo]

    medidas = r[r["medibles"] > 0]
    generales, financieras = medidas[~medidas["financiera"]], medidas[medidas["financiera"]]
    calidad = generales[generales["calidad"] >= 6]
    buenas = calidad[calidad["compra"] == True]   # noqa: E712 (la columna tiene True, False y None)
    en_compra, buenas = buenas[buenas["comprada"]], buenas[~buenas["comprada"]]
    with st.grid(4):
        st.metric("Empresas evaluadas", f"{len(medidas):,}".replace(",", "."),
                  f"de {len(r):,} en el universo · {len(financieras)} financieras".replace(",", "."),
                  delta_color="off", delta_arrow="off", border=True, height="stretch",
                  help="Quedan fuera las inmobiliarias, las que no tienen 5 años de datos y las extranjeras que no "
                       "presentan el informe 10-K. Los bancos, aseguradoras y "
                       "gestoras se miden aparte, con 4 pruebas.")
        st.metric("Pasan las 7 pruebas de calidad", int((generales["calidad"] == 7).sum()), border=True,
                  height="stretch")
        st.metric("Con 6 o 7 pruebas de calidad", len(calidad), border=True, height="stretch")
        st.metric("Y además con margen de seguridad", len(buenas), f"≥ {margen} % bajo su valor calculado",
                  delta_color="off", delta_arrow="off", border=True, height="stretch")

    c = st.container(horizontal=True, vertical_alignment="bottom")
    ver = c.segmented_control("Mostrar", list(VISTAS), default="Oportunidades", required=True, key="op_ver",
                              persist_state="session", help=". ".join(f"{k}: {v}" for k, v in VISTAS.items()) + ".")
    sectores = c.multiselect("Sector", sorted(r["sector"].unique(), key=nombres_es.sector), key="op_sectores",
                             persist_state="session", format_func=nombres_es.sector, placeholder="Todos los sectores")
    rotulos = rotulos_empresas(ev.r)
    directa = c.selectbox("Ir a una empresa", list(rotulos), index=None, key="op_directa",
                          format_func=lambda t: rotulos.get(t, t), accept_new_options=True, placeholder="Nombre o ticker",
                          help="Busca en todas las empresas. Si no aparece, escribe su ticker y presiona Enter: se consulta en "
                               "la SEC y Yahoo Finance.")
    pe.descargar_presentacion(key="op_presentacion")
    if directa in rotulos:
        ficha(ev.r[ev.r["ticker"] == directa].iloc[0], ev)
    elif directa:
        ficha_suelta(directa.strip().upper().replace(".", "-"), ev)
    else:
        if ver == "Oportunidades" and len(en_compra):
            nombres = ", ".join(f"**{f.empresa}** ({f.acuerdo})" for f in en_compra.itertuples()).replace("$", r"\$")
            st.info(f"Cumple el filtro, pero otra empresa la está comprando: {nombres}. Ese acuerdo ya fija su precio, así que no "
                    "cuenta como oportunidad. Sigue en «Alta calidad».", icon=":material/handshake:")
        tabla_oportunidades({"Oportunidades": buenas, "Alta calidad": calidad, "Financieras": financieras, "Todas": r}[ver],
                            ver, sectores, ev)
    limites_oportunidades()


def tabla_oportunidades(vista, ver, sectores, ev):
    """Tabla de la vista elegida, con una acción para abrir la ficha de cada empresa."""
    if sectores:
        vista = vista[vista["sector"].isin(sectores)]
    vista = vista.sort_values(["calidad", "margen_seguridad"], ascending=False, na_position="last").reset_index(drop=True)
    if vista.empty:
        st.info("Ninguna empresa cumple con estos filtros. Prueba con «Alta calidad» o con otro margen de seguridad.",
                icon=":material/filter_alt_off:")
        return
    bancos = ver == "Financieras"
    clave_ficha = f"op_abrir_ficha_{ver}"
    tabla = vista.assign(**{p: vista[p].map(SI_NO) for p in op.CALIDAD},
                         sector=vista["sector"].map(nombres_es.sector), industria=vista["industria"].map(nombres_es.industria),
                         abrir_ficha=":material/analytics: Abrir",
                         calidad_txt=[texto_calidad(f) for f in vista.itertuples()])
    con_graham = "graham" in vista
    if con_graham:
        tabla["graham_txt"] = [gr.texto(f) for _, f in vista.iterrows()]
    columnas = {
        "abrir_ficha": st.column_config.ButtonColumn("Ficha", width=110, pinned=True, type="primary", key=clave_ficha,
                                                     help="Abre una ventana con la ficha de la empresa."),
        "empresa": st.column_config.TextColumn("Empresa", pinned=True),
        "ticker": st.column_config.TextColumn("Ticker"),
        "indice": st.column_config.TextColumn("Universo"),
        "sector": st.column_config.TextColumn("Sector"),
        "industria": st.column_config.TextColumn("Industria"),
        "calidad_txt": st.column_config.TextColumn("Calidad (Buffett)", help="Pruebas de calidad de Buffett aprobadas."),
        "graham_txt": st.column_config.TextColumn("Criterios (Graham)", help=pg.AYUDA),
        "margen_seguridad": st.column_config.NumberColumn("Margen de seguridad", format="percent",
                                                          help="1 − precio / valor calculado por acción."),
        "acuerdo": st.column_config.TextColumn(
            "Compra acordada", help="La empresa firmó un acuerdo para ser comprada: su precio sigue a la oferta y el margen de "
                                    "seguridad no se puede aprovechar. «Por confirmar»: el precio casi no se mueve desde hace "
                                    "20 ruedas, pero no se encontró el contrato."),
        "precio": st.column_config.NumberColumn("Precio", format="dollar"),
        "valor_accion": st.column_config.NumberColumn("Valor por acción", format="dollar"),
        "precio_maximo": st.column_config.NumberColumn("Precio máximo de compra", format="dollar",
                                                       help=f"Valor por acción con {ev.margen} % de descuento."),
        "crecimiento_implicito": st.column_config.NumberColumn(
            "Crecimiento que descuenta", format="percent",
            help="Cuánto tendrían que crecer al año las ganancias del dueño durante 10 años para justificar el precio."),
        "crecimiento_historico": st.column_config.NumberColumn("Crecimiento histórico", format="percent",
                                                               help="De las ganancias del dueño, por año."),
        "precio_utilidad": st.column_config.NumberColumn("Precio / utilidad", format="%.1f",
                                                         help="Con la utilidad promedio de los últimos 3 años."),
        "roe_medio": st.column_config.NumberColumn("ROE promedio", format="percent"),
        **{p: st.column_config.TextColumn(op.PRUEBAS[p][0], help=op.PRUEBAS[p][1]) for p in op.CALIDAD},
        "nota": st.column_config.TextColumn("Nota", width="large"),
    }
    orden = (["abrir_ficha", "empresa", "ticker", "industria" if bancos else "sector", "calidad_txt", "margen_seguridad", "precio",
              "valor_accion", "precio_maximo"]
             + (["precio_utilidad", "roe_medio", *op.CALIDAD_FINANCIERAS] if bancos else
                ["crecimiento_implicito", "crecimiento_historico", "precio_utilidad", *op.CALIDAD])
             + (["nota"] if (vista["nota"] != "").any() else []))
    orden.insert(3, "indice")
    if con_graham:
        orden.insert(orden.index("margen_seguridad") + 1, "graham_txt")
    if (vista["acuerdo"] != "").any():
        orden.insert(orden.index("margen_seguridad") + 1, "acuerdo")
    if bancos:
        st.info("Su valor es la utilidad promedio dividida por la tasa de descuento, **sin crecimiento**: así valora el "
                "libro a Wells Fargo. Es un piso prudente, y pocas cotizan por debajo.", icon=":material/account_balance:")
    st.dataframe(tabla, hide_index=True, column_order=orden, column_config=columnas,
                 height="content" if len(tabla) <= 12 else 460, key=f"op_tabla_{ver}",
                 alt=f"{len(tabla)} empresas con sus pruebas de las leyes de Buffett")
    st.caption("Cotizaciones de Yahoo Finance e informes 10-K de la SEC.")
    clic = st.session_state.get(clave_ficha)
    if clic is not None and 0 <= clic.row < len(vista):
        ventana_empresa(vista.iloc[clic.row], ev)


@st.dialog("Ficha de empresa", width=1320)
def ventana_empresa(empresa, evaluacion_actual):
    ficha(empresa, evaluacion_actual)


def criterios_posiciones(precios):
    """(pruebas de cada posición, margen exigido), con los supuestos elegidos en Oportunidades."""
    if not op.disponible():
        return {}, None
    try:
        tasa = tasa_de_descuento()[0]
    except (OSError, ValueError):
        tasa = 0.10
    crec, final, margen = (st.session_state.get(k, v) / 100 for k, v in (("op_crec", 10), ("op_final", 3), ("op_margen", 25)))
    return cr.medir(precios, tasa, crec, final, margen), margen


def evaluar_una(ticker, datos, precio=None, fecha=None):
    """(fila evaluada, contexto de la ficha) de una empresa fuera del S&P 500, con los supuestos elegidos."""
    marca = op.CARPETA.joinpath("anual.parquet").stat().st_mtime
    try:
        tasa, bono, _ = tasa_de_descuento()
    except (OSError, ValueError):
        tasa, bono = 0.10, None
    crec, final, margen = (st.session_state.get(k, v) for k, v in (("op_crec", 10), ("op_final", 3), ("op_margen", 25)))
    if precio is None and not datos[2][ticker].notna().any():
        recientes = fc.precios_ficha(ticker)
        precio = recientes.iloc[-1] if len(recientes) else None
    f = cr.evaluar(datos, {ticker: precio}, tasa, crec / 100, final / 100, margen / 100, marca).iloc[0]
    return f, SimpleNamespace(datos=datos, indice=datos_oportunidades(marca), splits=datos[3].iloc[:0], tasa=tasa, bono=bono,
                              margen=margen, final=final,
                              fecha=pd.Timestamp(fecha or datos[2].index[-1]).tz_localize(None))


def ficha_suelta(ticker, ev):
    """Ficha de un ticker que no está entre las empresas descargadas."""
    mismo = ev.r[ev.r["ticker"] == ticker]
    if len(mismo):   # lo escribió en minúsculas o con punto
        ficha(mismo.iloc[0], ev)
        return
    dato = cr.buscar((ticker,))[ticker]
    if dato is None:
        st.warning(f"No se encontró «{ticker}» en Yahoo Finance, o la fuente no respondió. Escribe el ticker de la bolsa, "
                   "por ejemplo SPCX; se puede reintentar en 15 minutos.", icon=":material/search_off:")
    elif dato["tipo"] == "fondo":
        st.info(f"{ticker} es un fondo: las pruebas de Buffett son para empresas.", icon=":material/info:")
    elif dato["datos"] is None:
        st.info(f"{ticker} no está registrada en la SEC, así que no hay informes que medir.", icon=":material/info:")
    else:
        ficha(*evaluar_una(ticker, dato["datos"]))


@st.dialog("Ficha de la posición", width=1320)
def ventana_posicion(ticker, posicion):
    precio, fecha, _ = posicion["cotizacion"]
    if op.disponible():
        marca = op.CARPETA.joinpath("anual.parquet").stat().st_mtime
        datos = datos_oportunidades(marca)
        empresas, _, cierres, splits = datos
        if empresas["ticker"].eq(ticker).any():
            precios = cierres.ffill().iloc[-1].dropna()
            if precio is not None:
                precios.loc[ticker] = precio
            recientes = splits.iloc[:0]
            try:
                tasa, bono, _ = tasa_de_descuento()
            except (OSError, ValueError):
                tasa, bono = 0.10, None
            crec, final, margen = (st.session_state.get(k, v) for k, v in
                                   (("op_crec", 10), ("op_final", 3), ("op_margen", 25)))
            resultado = evaluacion(datos, (precios, recientes), marca, tasa, crec / 100, final / 100, margen / 100)
            ev = SimpleNamespace(datos=datos, indice=datos, splits=recientes, tasa=tasa, bono=bono, margen=margen, final=final,
                                 fecha=pd.Timestamp(fecha or cierres.index[-1]).tz_localize(None))
            ficha(resultado[resultado["ticker"].eq(ticker)].iloc[0], ev, posicion=posicion)
            return
        dato = cr.buscar((ticker,))[ticker]
        if dato and dato["datos"] is not None:
            ficha(*evaluar_una(ticker, dato["datos"], precio, fecha), posicion=posicion)
            return
        nota = ("Es un fondo: las pruebas de Buffett son para empresas." if dato and dato["tipo"] == "fondo" else
                "No se encontraron sus informes en la SEC.")
    else:
        nota = "Para medir esta empresa, descarga antes los datos en Empresas."
    perfil = an.empresas_documentadas()["perfiles"].get(ticker, {})
    f = pd.Series(dict(ticker=ticker, empresa=perfil.get("nombre", ticker),
                       sector=perfil.get("sector", "Instrumento de tu cartera"),
                       precio=precio, medibles=0, financiera=False,
                       nota=nota))
    fc.portada(f, pd.DataFrame(), fc.precios_ficha(ticker), TEMA, posicion=posicion)


def limites_oportunidades():
    with st.expander("Actualizar datos de empresas"):
        origen = st.selectbox("Universo para actualizar", [ix.SP500, *ix.INDICES, ix.OTRAS], key="op_fuente_actualizar",
                              help="Descarga estados financieros y precios. Cada actualización puede tardar varios minutos.")
        if st.button("Actualizar datos", icon=":material/refresh:", key="op_renovar"):
            if origen == ix.SP500:
                actualizado = descargar_oportunidades()
            elif origen == ix.OTRAS:
                actualizado = descargar_oportunidades(ex)
            else:
                actualizado = descargar_oportunidades(indice=origen)
            if actualizado:
                st.rerun()
    with st.expander("Qué mide cada prueba de Buffett y sus límites"):
        st.markdown("\n".join(f"- **{v[0]}:** {v[1]}" for v in op.PRUEBAS.values()))
        st.markdown(
            "- **Criterios (Graham):** la columna es informativa y no decide qué aparece aquí. Sus 7 criterios están en la "
            "sección Benjamin Graham.\n"
            "- **Ganancias del dueño** = utilidad neta + depreciación y amortización − inversión en activos fijos. "
            "Se resta toda la inversión, no solo la de mantenimiento (que los informes no separan): es una cifra "
            "prudente para las empresas que crecen. No descuenta el capital de trabajo.\n"
            "- **Valor:** las ganancias del dueño (promedio de los últimos 3 años) crecen 10 años al ritmo histórico "
            "con el tope elegido, y después al crecimiento final para siempre; todo se descuenta a la tasa de arriba.\n"
            "- **Poca deuda:** el umbral de 3 años de utilidad es un criterio propio; Buffett pedía «poca o ninguna "
            "deuda» sin dar un número.\n"
            "- **Financieras:** en los bancos, aseguradoras y gestoras la deuda es materia prima y no hay ganancias del "
            "dueño, así que solo se miden 4 pruebas. Los medios de pago, las bolsas y los corredores de seguros (Visa, "
            "Moody's, Aon) se miden como las demás. Las inmobiliarias quedan fuera.\n"
            "- **Fuera del S&P 500:** se miden con las mismas pruebas y frente a la misma mediana de sector, la del índice. "
            "El sector de muchas lo asigna Yahoo Finance, que no siempre coincide con el oficial (GICS). Las más chicas "
            "tienen más errores en sus datos: revisa el 10-K antes de confiar en un margen muy alto. La Estrategia sigue "
            "eligiendo solo entre las del S&P 500.\n"
            "- Las empresas con patrimonio negativo (por recompras) no tienen ROE medible.\n"
            "- **Crecimiento que descuenta:** la misma fórmula al revés. Si el precio exige crecer mucho más de lo que la "
            "empresa creció, el mercado ya pagó un futuro muy bueno.\n"
            "- **Compra acordada:** sale de los contratos informados a la SEC (8-K) y se revisa una vez al día. Las empresas "
            "que están siendo compradas no cuentan como oportunidad. Puede faltar alguna, sobre todo extranjeras o fusiones "
            "entre iguales, y un acuerdo puede caerse.\n"
            "- **Nota de cambio:** si las acciones según Yahoo difieren más de 25 % de las del último informe, hubo una "
            "fusión, escisión o emisión, y las cifras antiguas no representan a la empresa de hoy.\n"
            "- Los datos vienen de lo que cada empresa etiqueta en sus informes (XBRL) y pueden tener errores o "
            "faltar años. Antes de decidir, revisa las cifras en el informe 10-K.\n"
            "- Las empresas cíclicas (constructoras, materias primas) pueden verse baratas en la cima de su ciclo.")


def _nombre_corto(empresa):
    return re.sub(r",?\s+(Inc\.?|Incorporated|Corporation|Corp\.?|Company|Co\.|plc|Ltd\.?|N\.V\.|Holdings?|Group|"
                  r"& Co\.)$", "", empresa).strip()


def historia_empresa(f, ev):
    """Últimos años de la empresa con sus medidas derivadas."""
    _, anual, cierres, splits = ev.datos
    splits_t = pd.concat([splits, ev.splits]).drop_duplicates(["ticker", "fecha"])
    splits_t = splits_t[splits_t["ticker"] == f.ticker]
    return op.historia(anual[anual["cik"] == f.cik], splits_t, cierres.get(f.ticker), bool(f.financiera)).tail(op.ANIOS)


def boton_lista(f):
    if f.ticker in ls.leer():
        st.caption(":material/bookmark_added: Está en tu lista (pestaña Mi lista).")
    else:
        st.button("Agregar a mi lista", icon=":material/bookmark_add:", key=f"lista_agregar_{f.ticker}",
                  on_click=ls.agregar, args=(f.ticker, f.empresa, float(f.precio) if pd.notna(f.precio) else None))


def aviso_de_compra(f, ev):
    """Aviso en la ficha si la empresa está siendo comprada. Usa la última revisión: no consulta a la SEC."""
    e = ac.vigente(ac.leer().get(int(f.cik)), f.get("precio"), f.ticker in ac.precio_fijo(ev.datos[2].filter([f.ticker])))
    if e:
        enlace = f" [Ver el informe en la SEC]({e['enlace']})" if e["enlace"] else ""
        st.warning(e["largo"].replace("$", r"\$") + enlace, icon=":material/handshake:")


def ficha(f, ev, *, posicion=None):
    f = pg.completar(f, ev.datos)
    resumen, analisis = st.tabs(["Resumen", "Análisis actualizado"], key=f"ficha_vistas_{f.ticker}", on_change="rerun")
    if resumen.open:
        with resumen:
            h = historia_empresa(f, ev)
            cierres = ev.datos[2].get(f.ticker, pd.Series(dtype=float)).dropna()
            if cierres.empty:
                cierres = fc.precios_ficha(f.ticker)
            aviso_de_compra(f, ev)
            fc.portada(f, h, cierres, TEMA, datos=ev.indice, margen=ev.margen, posicion=posicion)
            pg.linea_ficha(f)
            pn.bloque_ficha(f)
            boton_lista(f)
    if analisis.open:
        with analisis:
            analisis_ficha(f, ev)


def analisis_ficha(f, ev):
    margen = ev.margen
    st.subheader(f"{f.empresa} ({f.ticker})", anchor=False)
    edgar = f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={int(f.cik)}&type=10-K"
    rubro = f"{nombres_es.sector(f.sector)} · {nombres_es.industria(f.industria)}"
    st.caption(f"{rubro} · último año fiscal cerrado el {pd.Timestamp(f.ultimo_anio):%d-%m-%Y} · "
               f"[informes 10-K en la SEC]({edgar})" if pd.notna(f.get("ultimo_anio")) else rubro)
    if f.nota:
        (st.warning if pd.notna(f.get("cambio")) else st.info)(f.nota, icon=":material/info:")
    if f.medibles == 0:
        pa.mostrar(f.ticker, f.empresa, int(f.cik), TEMA, f.precio)
        return
    h = historia_empresa(f, ev)

    with st.grid(4):
        st.metric("Precio", f"US${f.precio:,.2f}" if pd.notna(f.precio) else "—",
                  f"valor calculado US${f.valor_accion:,.2f}" if pd.notna(f.get("valor_accion")) else "sin valor",
                  delta_color="off", delta_arrow="off", border=True, height="stretch")
        ms = f.get("margen_seguridad")
        st.metric("Margen de seguridad", f"{ms:.0%}" if pd.notna(ms) else "—",
                  f"compra hasta US${f.precio_maximo:,.2f}" if pd.notna(f.get("precio_maximo")) else None,
                  delta_color="off", delta_arrow="off", border=True, height="stretch")
        st.metric("ROE promedio", f"{f.roe_medio:.0%}" if pd.notna(f.get("roe_medio")) else "—",
                  f"mínimo {f.roe_minimo:.0%}" if pd.notna(f.get("roe_minimo")) else None,
                  delta_color="off", delta_arrow="off", border=True, height="stretch")
        if pd.notna(f.get("rendimiento")):
            rinde = f"rinden {f.rendimiento:.1%} sobre el precio" + (f" (bono: {ev.bono:.1%})" if ev.bono else "")
        else:
            rinde = "promedio de los últimos 3 años"
        st.metric("Utilidad neta" if f.financiera else "Ganancias del dueño",
                  (f"{'−' if f.base_valor < 0 else ''}US${abs(f.base_valor) / 1e9:,.1f} mil M"
                   if pd.notna(f.get("base_valor")) else "—"), rinde, delta_color="off",
                  delta_arrow="off", border=True, height="stretch",
                  help="Promedio de los últimos 3 años. El rendimiento se compara con el del bono del Tesoro a 10 años.")

    izq, der = st.columns(2)
    with izq:
        st.markdown("**Retorno sobre el patrimonio**")
        opcion, alt = gi.empresa_roe(h, TEMA)
        st.echarts_chart(opcion, height=300, key="op_roe", alt=alt)
    with der:
        st.markdown("**Utilidad neta**" if f.financiera else "**Utilidad neta y ganancias del dueño**")
        opcion, alt = gi.empresa_ganancias(h, TEMA, con_dueno=not f.financiera)
        st.echarts_chart(opcion, height=300, key="op_ganancias", alt=alt)
    cierre = ev.datos[2].get(f.ticker)
    if cierre is not None and cierre.notna().any():
        st.markdown("**Precio frente al valor calculado**")
        opcion, alt = gi.empresa_precio(cierre, f.get("valor_accion"), f.get("precio_maximo"), TEMA)
        st.echarts_chart(opcion, height=320, key="op_precio", alt=alt)
        st.caption("Precio ajustado por splits, sin dividendos. Las líneas son el valor y el precio máximo de compra de hoy, "
                   "no los que tenía en cada fecha.")
    bloque_bancos = st.container()   # se llena al final: consulta internet y lo demás no tiene que esperarlo

    detalle = {
        "ganancias": f"{int((h['utilidad'] > 0).sum())} de {len(h)} años con utilidad",
        "roe": (f"promedio {f.roe_medio:.0%}, mínimo {f.roe_minimo:.0%}" if pd.notna(f.get("roe_medio"))
                else "patrimonio negativo o sin dato"),
        "margen": (f"{f.margen_medio:.1%} frente a {f.margen_sector:.1%} de su sector"
                   if pd.notna(f.get("margen_medio")) else "sin dato de ventas"),
        "deuda": (f"{f.deuda_anios:.1f} años de utilidad" if pd.notna(f.get("deuda_anios")) else "sin dato de deuda"),
        "dueno": ("positivas todos los años y crecientes" if f.dueno is True else
                  "negativas algún año o sin crecer" if f.dueno is False else "sin datos suficientes"),
        "dolar": (f"US${f.dolar_por_dolar:,.2f} de valor por cada US$1 retenido desde {int(f.dolar_desde)}"
                  if pd.notna(f.get("dolar_por_dolar")) else
                  "repartió todo lo que ganó" if pd.notna(f.get("retenido")) else "sin datos suficientes"),
        "acciones": (f"{f.acciones_cambio:+.0%} acciones en el periodo" if pd.notna(f.get("acciones_cambio"))
                     else "sin datos suficientes"),
        "compra": (f"{f.margen_seguridad:.0%} bajo el valor calculado (se exige {margen} %)"
                   if pd.notna(f.get("margen_seguridad")) else "sin valor calculado"),
    }
    # Cada prueba remite a la ley más específica que la usa (la que tiene menos pruebas)
    pruebas = (op.CALIDAD_FINANCIERAS if f.financiera else op.CALIDAD) + ["compra"]
    ley_de = {p: min((len(ley["pruebas"]), n) for n, ley in enumerate(lw.LEYES, 1) if p in ley["pruebas"])[1]
              for p in pruebas}
    st.markdown("**Pruebas de Warren Buffett**")
    st.table({f"{SI_NO.get(f[p], '—')} · {op.PRUEBAS[p][0]}": f"{detalle[p]} (ley {ley_de[p]})"
              for p in pruebas}, border="horizontal")

    if f.financiera and pd.notna(f.get("valor_accion")):
        st.markdown(
            f"**Cómo se calculó el valor.** Utilidad promedio de los últimos 3 años, US\\${f.base_valor / 1e9:,.2f} mil "
            f"millones, dividida por {ev.tasa:.1%} y sin crecimiento, como el libro valora a Wells Fargo: "
            f"US\\${f.valor_total / 1e9:,.0f} mil millones, US\\${f.valor_accion:,.2f} por acción. Hoy el mercado la "
            f"valora en US\\${f.valor_mercado / 1e9:,.0f} mil millones.")
    elif pd.notna(f.get("valor_accion")):
        st.markdown(
            f"**Cómo se calculó el valor.** Ganancias del dueño de US\\${f.dueno_ultimo / 1e9:,.2f} mil millones "
            f"(promedio de los últimos 3 años) que crecen {f.crecimiento_usado:.1%} al año durante 10 años (crecieron "
            f"{f.crecimiento_historico:.1%} al año en el periodo) y después al crecimiento final para siempre, "
            f"descontadas a la tasa indicada arriba: US\\${f.valor_total / 1e9:,.0f} mil millones, US\\${f.valor_accion:,.2f} "
            f"por acción. Hoy el mercado la valora en US\\${f.valor_mercado / 1e9:,.0f} mil millones.")
        que_descuenta(f, ev)

    pg.bloque_ficha(f)

    with st.expander("Preguntas para revisar a mano (las leyes de Buffett que los números no miden)"):
        for n, ley in enumerate(lw.LEYES, 1):
            if not ley["pruebas"]:
                st.markdown(f"**{n}. {ley['titulo']}**\n" + "\n".join(f"- {q}" for q in ley["preguntas"]))

    nombre = _nombre_corto(f.empresa)
    filas, total, por_anio = (bk.buscar(f'"{nombre}"', "carta", 1977, 2100, limite=3) if bk.disponible()
                              else (None, 0, None))
    if total:
        anios = ", ".join(str(a) for a in por_anio.index[:12]) + ("…" if len(por_anio) > 12 else "")
        with st.expander(f"«{nombre}» aparece en {total} páginas de las cartas de Berkshire ({anios})"):
            st.caption("Búsqueda por nombre: puede incluir menciones de otra cosa con el mismo nombre.")
            for x in filas.itertuples():
                st.markdown(f"**{x.titulo}** · {bk.extracto_md(x.extracto)}")

    splits = pd.concat([ev.datos[3], ev.splits])
    with bloque_bancos:
        pa.mostrar(f.ticker, f.empresa, int(f.cik), TEMA, f.precio, f.get("valor_accion"),
                   splits.loc[splits["ticker"] == f.ticker, "fecha"].max())


def que_descuenta(f, ev):
    """El crecimiento que justifica el precio, y el valor por acción con otros supuestos."""
    st.markdown("**¿Qué crecimiento descuenta el precio?**")
    implicito, historico = f.get("crecimiento_implicito"), f.crecimiento_historico
    if pd.isna(implicito):
        st.markdown("Ni con 100 % de crecimiento anual durante 10 años se justifica el precio de hoy.")
    else:
        juicio = ("Es menos de lo que creció: el mercado espera que empeore, o no la está mirando."
                  if implicito < historico - 0.02 else
                  "Es más de lo que creció: el precio ya incluye un futuro mejor que su historia."
                  if implicito > historico + 0.02 else "Es parecido a lo que creció.")
        st.markdown(f"Para valer lo que cuesta hoy, sus ganancias del dueño tendrían que crecer **{implicito:.1%} al año** "
                    f"durante 10 años. En el periodo crecieron {historico:.1%} al año. {juicio}")
    st.markdown("**Valor por acción con otros supuestos**")
    crecimientos = sorted({0.0, 0.03, 0.05, 0.08, 0.10, 0.12, 0.15, round(f.crecimiento_usado, 3)})
    tasas = sorted({0.08, 0.09, 0.10, 0.12, round(ev.tasa, 4)})
    t = op.sensibilidad(f.base_valor, f.acciones_hoy, ev.final / 100, crecimientos, tasas)
    limite = f.precio / (1 - ev.margen / 100)   # valor desde el que el precio de hoy tiene el margen exigido
    marcas = t.map(lambda v: ("✔ " if v >= limite else "≈ " if v >= f.precio else "✘ ") + f"US${v:,.2f}")
    marcas.index = [f"Crece {g:.1%}" + (" (usado)" if abs(g - f.crecimiento_usado) < 6e-4 else "") for g in crecimientos]
    marcas.columns = [f"Tasa {x:.1%}" + (" (usada)" if abs(x - ev.tasa) < 1e-4 else "") for x in tasas]
    st.dataframe(marcas, height="content", alt="Valor por acción para cada crecimiento y tasa de descuento")
    st.caption(f"Con US\\${f.precio:,.2f} por acción: ✔ tiene el margen de seguridad exigido ({ev.margen} %); ≈ vale más que "
               f"el precio, pero sin ese margen; ✘ vale menos. Crecimiento posterior: {ev.final} %. Si solo hay ✔ con los "
               "supuestos más optimistas, el margen de seguridad no es real.")


# ------------------------------------------------------------------------------
# Comparador
# ------------------------------------------------------------------------------
MAX_COMPARAR = 5
MEDIDAS = [("Sector", "sector", "{}"), ("Precio", "precio", "US${:,.2f}"),
           ("Valor de mercado (miles de millones)", "mercado_mm", "US${:,.0f}"),
           ("Valor por acción", "valor_accion", "US${:,.2f}"), ("Margen de seguridad", "margen_seguridad", "{:.0%}"),
           ("Precio máximo de compra", "precio_maximo", "US${:,.2f}"),
           ("Crecimiento que descuenta el precio", "crecimiento_implicito", "{:.1%}"),
           ("Crecimiento histórico", "crecimiento_historico", "{:.1%}"),
           ("Precio / utilidad (3 años)", "precio_utilidad", "{:.1f}"), ("ROE promedio", "roe_medio", "{:.0%}"),
           ("Margen neto promedio", "margen_medio", "{:.1%}"), ("Deuda (años de utilidad)", "deuda_anios", "{:.1f}"),
           ("Valor creado por US$1 retenido", "dolar_por_dolar", "US${:,.2f}"),
           ("Cambio en acciones", "acciones_cambio", "{:+.0%}")]


def seccion_comparar():
    ev = evaluar_hoy()
    r = ev.r.assign(mercado_mm=ev.r["valor_mercado"] / 1e9, sector=ev.r["sector"].map(nombres_es.sector))
    rotulos = rotulos_empresas(r[r["medibles"] > 0])
    guardadas = [t for t in ls.leer() if t in rotulos]
    mejores = r[~r["financiera"] & r["sp500"]].sort_values(["calidad", "margen_seguridad"], ascending=False)["ticker"].tolist()
    elegidas = st.multiselect(f"Empresas (hasta {MAX_COMPARAR})", list(rotulos),
                              default=(guardadas if len(guardadas) > 1 else mejores[:3])[:MAX_COMPARAR],
                              format_func=rotulos.get, max_selections=MAX_COMPARAR, key="comp_empresas",
                              persist_state="session", placeholder="Nombre o ticker")
    if len(elegidas) < 2:
        st.info("Elige al menos dos empresas.", icon=":material/compare_arrows:")
        return
    st.caption(f"Valor calculado con crecimiento de hasta {ev.crec} % por 10 años, {ev.final} % después y {ev.margen} % de "
               "margen de seguridad. Se cambian en Oportunidades.")
    filas = {t: r[r["ticker"] == t].iloc[0] for t in elegidas}
    tabla = pd.DataFrame({t: {"Calidad (Buffett)": texto_calidad(f)}
                          | ({"Criterios (Graham)": gr.texto(f)} if "graham" in f else {})
                          | {n: fmt.format(f[k]) if pd.notna(f.get(k)) else "—" for n, k, fmt in MEDIDAS}
                          | {op.PRUEBAS[p][0]: SI_NO.get(f[p], "—") for p in op.CALIDAD}
                          for t, f in filas.items()})
    st.dataframe(tabla, height="content", alt=f"Comparación de {', '.join(elegidas)}")
    for t, f in filas.items():
        if pd.notna(f.get("cambio")):
            st.warning(f"**{t}:** {f.nota}", icon=":material/info:")
        if f.acuerdo:
            st.warning(f"**{t}:** compra acordada · {f.acuerdo}. El detalle está en su ficha.".replace("$", r"\$"),
                       icon=":material/handshake:")

    izq, der = st.columns(2)
    with izq:
        st.markdown("**Retorno sobre el patrimonio**")
        opcion, alt = gi.comparar_roe({t: historia_empresa(f, ev) for t, f in filas.items()}, TEMA)
        st.echarts_chart(opcion, height=340, key="comp_roe", alt=alt)
    cierres = ev.datos[2]
    cierres = cierres.loc[cierres.index[-1] - pd.DateOffset(years=10):, [t for t in elegidas if t in cierres]]
    with der:
        st.markdown("**Precio, con base 100 al inicio**")
        opcion, alt = gi.comparar_precio(cierres, TEMA)
        st.echarts_chart(opcion, height=340, key="comp_precio", alt=alt)
    st.caption("El precio no incluye dividendos; parte hace 10 años o cuando empezó a cotizar la más nueva. Las empresas con "
               "patrimonio negativo no tienen ROE, y uno muy alto puede venir de recompras que achican el patrimonio.")


# ------------------------------------------------------------------------------
# Lista de seguimiento
# ------------------------------------------------------------------------------
def seccion_lista():
    ev = evaluar_hoy()
    rotulos = rotulos_empresas(ev.r)
    mias = ls.leer()
    c = st.container(horizontal=True, vertical_alignment="bottom")
    nueva = c.selectbox("Agregar una empresa", [t for t in rotulos if t not in mias], index=None, format_func=rotulos.get,
                        key=f"lista_nueva_{len(mias)}", placeholder="Nombre o ticker")
    if c.button("Agregar", icon=":material/bookmark_add:", type="primary", disabled=nueva is None, key="lista_boton"):
        f = ev.r[ev.r["ticker"] == nueva].iloc[0]
        ls.agregar(nueva, f.empresa, float(f.precio) if pd.notna(f.precio) else None)
        st.rerun()
    if not mias:
        st.info("Tu lista está vacía. Agrega una empresa aquí o desde su ficha en Oportunidades: podrás fijar tu precio "
                "objetivo, escribir notas y opinar sobre cada ley.", icon=":material/bookmark:")
        return

    filas = []
    for t, m in mias.items():
        x = ev.r[ev.r["ticker"] == t]
        f = x.iloc[0] if len(x) else None   # si salió del índice queda tu registro, sin precio
        precio = f.precio if f is not None else None
        objetivo = m["precio_objetivo"] or (f.get("precio_maximo") if f is not None else None)
        completo = pd.notna(precio) and pd.notna(objetivo)
        a_favor, en_contra, total = ls.avance(m)
        filas.append({"ticker": t, "Empresa": m["empresa"], "Ticker": t,
                      "Estado": ("Compra acordada" if f is not None and f.comprada else "—" if not completo else
                                 "✔ En precio" if precio <= objetivo else "Esperar"),
                      "Precio": precio, "Precio objetivo": objetivo,
                      "Origen": "tuyo" if m["precio_objetivo"] else "calculado" if pd.notna(objetivo) else "—",
                      "Falta que baje": max(0.0, 1 - objetivo / precio) if completo else None,
                      "Calidad": texto_calidad(f) if f is not None else "—",
                      "Tus leyes": f"{a_favor} a favor, {en_contra} en contra, {total - a_favor - en_contra} pendientes",
                      "Desde que la agregaste": (precio / m["precio_inicial"] - 1 if pd.notna(precio) and m["precio_inicial"]
                                                 else None),
                      "Agregada": pd.Timestamp(m["agregada"])})
    tabla = pd.DataFrame(filas)
    en_precio = tabla.loc[tabla["Estado"] == "✔ En precio", "Empresa"].tolist()
    if en_precio:
        st.success(f"En tu precio objetivo o por debajo: {', '.join(en_precio)}.", icon=":material/notifications_active:")
    dolar, pct = st.column_config.NumberColumn(format="dollar"), st.column_config.NumberColumn(format="percent")
    evento = st.dataframe(tabla, hide_index=True, height="content", on_select="rerun", selection_mode="single-row",
                          key="lista_tabla", column_order=[x for x in tabla.columns if x != "ticker"],
                          column_config={"Precio": dolar, "Precio objetivo": dolar, "Falta que baje": pct,
                                         "Desde que la agregaste": pct, "Empresa": st.column_config.TextColumn(pinned=True),
                                         "Agregada": st.column_config.DateColumn(format="DD-MM-YYYY")},
                          alt=f"{len(tabla)} empresas en tu lista de seguimiento")
    st.caption(f"Precios al {ev.fecha:%d-%m-%Y}. Si no fijas un precio objetivo, se usa el máximo de compra calculado. La lista "
               "se guarda en datos/lista/lista.json, solo en este equipo.")
    filas = evento.selection.rows
    if filas and filas[0] < len(tabla):
        editar_lista(tabla.iloc[filas[0]]["ticker"], mias, ev)
    else:
        st.info("Elige una empresa en la tabla para escribir tus notas y opinar sobre las leyes.", icon=":material/touch_app:")


def editar_lista(t, mias, ev):
    m = mias[t]
    x = ev.r[ev.r["ticker"] == t]
    f = x.iloc[0] if len(x) else None
    maximo = f.get("precio_maximo") if f is not None else None
    st.subheader(m["empresa"], anchor=False)
    with st.form(f"lista_form_{t}"):
        objetivo = st.number_input("Tu precio objetivo (US$)", min_value=0.0, value=m["precio_objetivo"], step=1.0,
                                   placeholder="Vacío: se usa el calculado", key=f"lista_objetivo_{t}",
                                   help=f"El máximo de compra calculado es US\\${maximo:,.2f}." if pd.notna(maximo) else None)
        nota = st.text_area("Por qué te interesa y qué te haría cambiar de opinión", m["nota"], height=120,
                            key=f"lista_nota_{t}",
                            help="Escribirlo antes de comprar ayuda a reconocer después si fue un error (ley 16).")
        st.markdown("**Tu opinión sobre cada ley**")
        respuestas = {}
        for grupo in dict.fromkeys(ley["grupo"] for _, ley in ls.LEYES):
            st.caption(grupo)
            for n, ley in (y for y in ls.LEYES if y[1]["grupo"] == grupo):
                previa = m["leyes"].get(ley["titulo"], {})
                icono = {"A favor": "✔", "En contra": "✘"}.get(previa.get("opinion"), "○")
                medidas = [p for p in ley["pruebas"] if p in op.CALIDAD + ["compra"]]
                with st.expander(f"{icono} {n}. {ley['titulo']}"):
                    st.markdown("\n".join(f"- {q}" for q in ley["preguntas"]))
                    if f is not None and medidas:
                        st.caption("Prueba automática: " + "; ".join(f"{op.PRUEBAS[p][0]}: {SI_NO.get(f[p], '—')}"
                                                                     for p in medidas).replace("$", "\\$"))
                    opinion = st.radio("Opinión", ls.OPINIONES, horizontal=True, label_visibility="collapsed",
                                       index=ls.OPINIONES.index(previa.get("opinion", "Pendiente")),
                                       key=f"lista_opinion_{t}_{n}")
                    texto = st.text_input("Por qué", previa.get("nota", ""), key=f"lista_porque_{t}_{n}")
                respuestas[ley["titulo"]] = {"opinion": opinion, "nota": texto}
        if st.form_submit_button("Guardar", type="primary", icon=":material/save:"):
            ls.guardar(t, precio_objetivo=objetivo or None, nota=nota,
                       leyes={k: v for k, v in respuestas.items() if v["opinion"] != "Pendiente" or v["nota"]})
            st.toast("Guardado", icon=":material/check:")
            st.rerun()
    if st.button("Quitar de mi lista", icon=":material/delete:", key=f"lista_quitar_{t}",
                 help="Borra también tus notas y opiniones sobre esta empresa."):
        ls.quitar(t)
        st.rerun()


if seccion == "S&P 500":
    seccion_sp500()
elif seccion == "Empresas":
    seccion_empresas()
elif seccion == "Benjamin Graham":
    pg.seccion(evaluar_para_graham, ventana_empresa)
elif seccion == "Portafolio":
    pp.seccion(abrir_ficha=ventana_posicion, medir=criterios_posiciones)
elif seccion == "Novedades":
    pn.seccion(evaluar_para_graham, ventana_empresa)
else:
    seccion_buffett()
