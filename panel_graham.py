"""Benjamin Graham en el panel: su sección, la tabla de empresas con sus 7 criterios y el bloque de la ficha. Todo lleva su
nombre para no confundirlo con las pruebas de Warren Buffett."""
import logging
from pathlib import Path

import pandas as pd
import streamlit as st

import berkshire as bk
import graham as gr
import leyes as lw
import nombres_es

SI_NO = {True: "✔ Sí", False: "✘ No", None: "—"}
AYUDA = ("Cuántos de los 7 criterios de Benjamin Graham (El inversor inteligente, capítulo 14) cumple la empresa; 6 en las "
         "financieras. Incluye dos de precio. Es aparte de las pruebas de Buffett y no cambia ese filtro.")
VISTAS = {"Cumplen todos": "7 de 7, o 6 de 6 en las financieras",
          "Les falta uno": "incumplen un criterio, o no se pudo medir",
          "Graham y Buffett": "5 o más criterios de Graham y 5 o más pruebas de Buffett (sin financieras, que solo tienen 4)",
          "Todas": "todas las medidas"}


def _md(texto):
    return texto.replace("$", "\\$").replace("*", "\\*")


# ------------------------------------------------------------------------------
# Medición, con caché
# ------------------------------------------------------------------------------
@st.cache_data(max_entries=2, persist="disk", show_spinner="Midiendo los criterios de Graham…")
def _fundamentos(_datos, sello):
    """`sello` cambia con los datos de las empresas, los de Graham y el propio módulo."""
    return gr.fundamentos(_datos, *gr.cargar())


def agregar(r, datos, marcas):
    """La evaluación `r` con los criterios de Graham, o igual que llegó si faltan sus datos."""
    if not gr.disponible():
        return r
    return gr.medir(r, _fundamentos(datos, (marcas, gr.marca(), Path(gr.__file__).stat().st_mtime_ns)))


@st.cache_data(ttl="1d", max_entries=40, show_spinner="Buscando sus dividendos…")
def _dividendos(ticker):
    return gr.bajar_dividendos([ticker])


def completar(f, datos):
    """La fila de una empresa con los criterios de Graham: sirve también para las que no están entre las descargadas."""
    if "graham" in f or not f["medibles"] or not gr.disponible():
        return f
    balances, dividendos = gr.cargar()
    if not dividendos["ticker"].eq(f["ticker"]).any():
        try:
            dividendos = _dividendos(f["ticker"])
        except (OSError, ValueError) as error:
            logging.getLogger(__name__).info("Dividendos de %s no disponibles: %s", f["ticker"], error)
    empresas, anual, cierres, splits = datos
    propia = empresas[empresas["ticker"] == f["ticker"]]
    base = gr.fundamentos((propia, anual[anual["cik"].isin(propia["cik"])], cierres, splits), balances, dividendos)
    return gr.medir(pd.DataFrame([f]), base).iloc[0]


# ------------------------------------------------------------------------------
# Ficha de una empresa
# ------------------------------------------------------------------------------
def bloque_ficha(f):
    st.markdown("**Criterios de Benjamin Graham** · *El inversor inteligente*, capítulo 14")
    if "graham" not in f or not f["graham_medibles"]:
        st.caption("Para medirlos, descarga los datos en la sección Benjamin Graham." if not gr.disponible() else
                   "No hay datos para medirlos en esta empresa.")
        return
    frase = f"Cumple **{gr.texto(f)}**."
    if pd.notna(f["graham_precio"]) and pd.notna(f["precio"]):
        frase += (f" Los dos criterios de precio se cumplen hasta US\\${f['graham_precio']:,.2f} por acción; hoy cotiza a "
                  f"US\\${f['precio']:,.2f}.")
    st.markdown(frase)
    cifras = gr.detalle(f)
    st.table({f"{SI_NO.get(f[c], '—')} · {n}. {gr.CRITERIOS[c]['nombre']}": _md(cifras[c])
              for n, c in enumerate(gr.CLAVES, 1) if c in gr.claves(f)}, border="horizontal")
    st.caption("Son de Graham, no de Buffett: piden solidez y un precio bajo frente a lo ya ganado, y no cambian el filtro de "
               "Oportunidades." + (" El criterio 2 no se aplica a las financieras." if f["financiera"] else ""))


def linea_ficha(f):
    """Una línea para el resumen de la ficha."""
    if "graham" in f and f["graham_medibles"]:
        st.caption(f"**Criterios de Benjamin Graham:** {gr.texto(f)}. El detalle está en «Análisis actualizado».")


def raiz_en_graham(titulo_ley):
    """Lo que dijo Graham sobre una ley de Buffett, dentro de su explicación."""
    for idea in (i for i in gr.IDEAS if i["ley"] == titulo_ley):
        st.markdown(f":material/history_edu: **{'Graham ya lo decía' if idea['coinciden'] else 'Graham pensaba distinto'}:** "
                    f"«{_md(idea['cita'])}» — *El inversor inteligente*, p. {idea['pagina']} del PDF. {idea['texto']}")


# ------------------------------------------------------------------------------
# Sección
# ------------------------------------------------------------------------------
def actualizar_datos():
    """Descarga balances y dividendos. Devuelve si terminó bien."""
    with st.status("Descargando los datos de Graham…", expanded=True) as estado:
        barra = st.progress(0.0)
        try:
            gr.actualizar(lambda i, n, t: barra.progress(min(i / n, 1.0), text=t))
        except (OSError, ValueError) as error:
            logging.getLogger(__name__).warning("Datos de Graham sin renovar: %s", error)
            estado.update(label="Actualización pendiente", state="error")
            st.warning("Una fuente no respondió. Se conservan los datos anteriores; intenta más tarde.",
                       icon=":material/cloud_off:")
            return False
        estado.update(label="Datos descargados", state="complete")
    return True


def seccion(evaluar, abrir_ficha):
    """`evaluar()` devuelve la evaluación de todas las empresas con los precios de hoy; `abrir_ficha(fila, evaluación)`."""
    st.caption("Benjamin Graham (1894–1976) fue profesor y jefe de Warren Buffett, que escribió sobre este libro: "
               f"«{gr.CITA_BUFFETT['cita']}» (prefacio, p. {gr.CITA_BUFFETT['pagina']} del PDF). Aquí todo es de Graham; las "
               "leyes de Buffett están en su propia sección.")
    nombres = ["Sus 7 criterios", "Empresas que los cumplen", "Graham y Buffett"] + (["Buscar en el libro"] if gr.en_la_base() else [])
    pestanas = st.tabs(nombres, key="gr_tabs", on_change="rerun")
    for pestana, mostrar in zip(pestanas, (_criterios, lambda: _empresas(evaluar, abrir_ficha), _comparacion, _buscador)):
        if pestana.open:
            with pestana:
                mostrar()


def _criterios():
    st.markdown("Son los que pide para el **inversor defensivo**, el que busca seguridad y poco trabajo (capítulo 14). Los cinco "
                "primeros miran la empresa; los dos últimos, el precio.")
    for n, c in enumerate(gr.CRITERIOS.values(), 1):
        with st.container(border=True):
            st.markdown(f"**Graham {n}. {c['nombre']}**  \n{_md(c['graham'])}")
            st.markdown(f"> «{_md(c['cita'])}»  \n> — *El inversor inteligente*, p. {c['pagina']} del PDF")
            st.caption(f"**Cómo lo mide LongX:** {_md(c['longx'])}  \n**Jason Zweig, comentarista (2003):** {_md(c['zweig'])}")
    st.subheader("Otras reglas de Graham", anchor=False)
    st.markdown("\n".join(f"- **{nombre}** (p. {pagina}): {_md(regla)}" for nombre, pagina, regla in gr.REGLAS))
    st.caption("Estas se explican, pero LongX no las mide. Las páginas son las del PDF de la edición de Deusto (2007).")


def _empresas(evaluar, abrir_ficha):
    if not gr.disponible():
        st.info("Faltan dos datos que pide Graham: los activos y pasivos corrientes (de la SEC) y 20 años de dividendos (de Yahoo "
                "Finance). La descarga tarda unos 3 minutos.", icon=":material/database:")
        if st.button("Descargar datos de Graham", type="primary", icon=":material/download:", key="gr_descargar") \
                and actualizar_datos():
            st.rerun()
        return
    ev = evaluar()
    if ev is None:
        return
    r = ev.r[ev.r["graham_medibles"] > 0]
    faltan = r["graham_total"] - r["graham"]
    grupos = {"Cumplen todos": r[faltan == 0], "Les falta uno": r[faltan == 1],
              "Graham y Buffett": r[(r["graham"] >= 5) & (r["calidad"] >= 5)], "Todas": r}
    with st.grid(4):
        for titulo, valor, nota in (
                ("Empresas medidas", len(r), f"{int(r['financiera'].sum())} financieras, con 6 criterios"),
                ("Cumplen todos", len(grupos["Cumplen todos"]), f"{int((faltan == 0)[~r['financiera'].astype(bool)].sum())} sin contar financieras"),
                ("Les falta uno", len(grupos["Les falta uno"]), None),
                ("5 o más de Graham y de Buffett", len(grupos["Graham y Buffett"]), None)):
            st.metric(titulo, f"{valor:,}".replace(",", "."), nota, delta_color="off", delta_arrow="off", border=True,
                      height="stretch")
    c = st.container(horizontal=True, vertical_alignment="bottom")
    ver = c.segmented_control("Mostrar", list(VISTAS), default="Cumplen todos", required=True, key="gr_ver",
                              persist_state="session", help=". ".join(f"{k}: {v}" for k, v in VISTAS.items()) + ".")
    tipo = c.segmented_control("Tipo", ["Todas", "Sin financieras", "Solo financieras"], default="Todas", required=True,
                               key="gr_tipo", persist_state="session")
    vista = grupos[ver]
    if tipo != "Todas":
        vista = vista[vista["financiera"].astype(bool) == (tipo == "Solo financieras")]
    vista = vista.assign(_falta=vista["graham_total"] - vista["graham"]).sort_values(
        ["_falta", "graham", "calidad", "gr_per"], ascending=[True, False, False, True], na_position="last").reset_index(drop=True)
    if vista.empty:
        st.info("Ninguna empresa cumple con este filtro.", icon=":material/filter_alt_off:")
    else:
        _tabla(vista, ver, ev, abrir_ficha)
    with st.expander("Límites y actualización"):
        st.markdown(
            "- Es un filtro para decidir qué estudiar, no una recomendación de compra. Graham pedía además repartir entre 10 y 30 "
            "empresas.\n"
            "- Los criterios de 1972 favorecen a los bancos, las aseguradoras y la industria tradicional, y castigan a las "
            "empresas cuyo valor está en marcas o programas.\n"
            "- «Sin dato» no cuenta como cumplido. Las inmobiliarias y las extranjeras que no presentan el informe 10-K no se "
            "miden.\n"
            "- Los balances son los del último informe anual en la SEC; los dividendos, de Yahoo Finance, que puede no tener los "
            "pagos anteriores a un cambio de ticker o una fusión.")
        fecha = pd.Timestamp(min(a.stat().st_mtime for a in (gr.BALANCES, gr.DIVIDENDOS)), unit="s")
        st.caption(f"Balances y dividendos descargados el {fecha:%d-%m-%Y}."
                   + ("" if gr.al_dia() else " Tienen más de un mes: conviene actualizarlos."))
        if st.button("Actualizar datos de Graham", icon=":material/refresh:", key="gr_renovar",
                     help="Tarda unos 3 minutos.") and actualizar_datos():
            st.rerun()


def _tabla(vista, ver, ev, abrir_ficha):
    clave = f"gr_abrir_{ver}"
    numero = st.column_config.NumberColumn
    tabla = vista.assign(**{c: vista[c].map(SI_NO).fillna("—") for c in gr.CLAVES}, abrir=":material/analytics: Abrir",
                         sector=vista["sector"].map(nombres_es.sector),
                         criterios=[gr.texto(f) for _, f in vista.iterrows()],
                         buffett=[f"{f.calidad} de {4 if f.financiera else 7}" for f in vista.itertuples()])
    orden = ["abrir", "empresa", "ticker", "indice", "sector", "criterios", "buffett", "precio", "graham_precio", "gr_per",
             "gr_contable", "gr_anios_dividendo", *gr.CLAVES]
    if (vista["acuerdo"] != "").any():
        orden.insert(7, "acuerdo")
    st.dataframe(
        tabla, hide_index=True, column_order=orden, height="content" if len(tabla) <= 12 else 460, key=f"gr_tabla_{ver}",
        column_config={
            "abrir": st.column_config.ButtonColumn("Ficha", width=110, pinned=True, type="primary", key=clave,
                                                   help="Abre una ventana con la ficha de la empresa."),
            "empresa": st.column_config.TextColumn("Empresa", pinned=True), "ticker": "Ticker", "indice": "Universo",
            "sector": "Sector", "criterios": st.column_config.TextColumn("Criterios de Graham", help=AYUDA),
            "buffett": st.column_config.TextColumn("Pruebas de Buffett", help="Las de calidad de Empresas → Oportunidades."),
            "acuerdo": st.column_config.TextColumn("Compra acordada", help="Otra empresa la está comprando: su precio sigue a la "
                                                                           "oferta."),
            "precio": numero("Precio", format="dollar"),
            "graham_precio": numero("Precio máximo de Graham", format="dollar",
                                    help="Hasta ese precio se cumplen los criterios 6 y 7."),
            "gr_per": numero("Precio / ganancia", format="%.1f", help="Con la ganancia promedio de 3 años."),
            "gr_contable": numero("Precio / patrimonio", format="%.1f"),
            "gr_anios_dividendo": numero("Años con dividendo", format="%d", help="Seguidos. Se cuentan hasta 22."),
            **{c: st.column_config.TextColumn(f"{n}. {x['nombre']}", help=_md(x["graham"]))
               for n, (c, x) in enumerate(gr.CRITERIOS.items(), 1)}},
        alt=f"{len(tabla)} empresas con los criterios de Benjamin Graham")
    clic = st.session_state.get(clave)
    if clic is not None and 0 <= clic.row < len(vista):
        abrir_ficha(vista.iloc[clic.row], ev)


def _comparacion():
    st.markdown("Buffett aprendió de Graham y después cambió una cosa: dejó de buscar lo barato para buscar lo excelente. Por eso "
                "es raro que una empresa destaque en los dos filtros, y conviene leerlos por separado.")
    st.dataframe(pd.DataFrame(gr.DIFERENCIAS, columns=["Qué se compara", "Benjamin Graham", "Warren Buffett"]), hide_index=True,
                 height="content", alt="Diferencias entre los criterios de Graham y los de Buffett")
    numeros = {ley["titulo"]: n for n, ley in enumerate(lw.LEYES, 1)}
    for coinciden, titulo in ((True, "En qué coinciden"), (False, "En qué difieren")):
        st.subheader(titulo, anchor=False)
        for idea in (i for i in gr.IDEAS if i["coinciden"] == coinciden):
            with st.container(border=True):
                st.markdown(f"**{idea['titulo']}**  \n> «{_md(idea['cita'])}»  \n> — Graham, p. {idea['pagina']} del PDF")
                st.markdown(f"**Ley {numeros[idea['ley']]} de Buffett:** {idea['ley']}. {idea['texto']}")


def _buscador():
    texto = st.text_input("Buscar en El inversor inteligente", key="gr_texto", persist_state="session",
                          placeholder='Por ejemplo: dividendos, "margen de seguridad", inflación',
                          help="Con varias palabras, tienen que estar todas en la misma página. Entre comillas se busca la frase "
                               "exacta. El libro está solo en este equipo.")
    if not texto.strip():
        return
    filas, total, _ = bk.buscar(texto, "libro", gr.ANIO_LIBRO, gr.ANIO_LIBRO)
    if not total:
        st.info("No hay resultados. Prueba con menos palabras.", icon=":material/search_off:")
        return
    st.markdown(f"**{total} página{'s' if total != 1 else ''}**"
                + (f"; se muestran las {len(filas)} más relevantes" if total > len(filas) else ""))
    for f in filas.itertuples():
        with st.container(border=True):
            st.markdown(f"**Página {int(f.pagina)} del PDF**  \n{bk.extracto_md(f.extracto)}")
