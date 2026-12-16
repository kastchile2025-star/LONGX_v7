"""Bloque del panel con lo que dicen los bancos de una empresa y lo que le ha pasado (analistas.py)."""
import logging
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import streamlit as st

import analistas as an
import graficos_interactivos as gi

FUENTES = {"notas_yahoo": "las notas de los bancos (Yahoo)", "google": "los titulares recientes (Google News)",
           "consenso": "el consenso (Yahoo)", "resultados": "los resultados trimestrales (Yahoo)",
           "eventos": "los hechos relevantes (SEC)", "noticias": "las noticias (Yahoo)"}


@st.cache_data(ttl="6h", max_entries=600, show_spinner=False)
def _consultar(fuente, ticker, empresa, cik):
    """Una fuente de una empresa. Si falla, el error sale de aquí y no se guarda: la próxima vez se vuelve a pedir."""
    return {"notas_yahoo": lambda: an.notas_yahoo(ticker), "google": lambda: an.titulares_google(ticker, empresa),
            "consenso": lambda: an.consenso(ticker), "resultados": lambda: an.resultados(ticker),
            "eventos": lambda: an.eventos(cik), "noticias": lambda: an.titulares_yahoo(ticker)}[fuente]()


def _intentar(fuente, ticker, empresa, cik):
    try:
        return _consultar(fuente, ticker, empresa, cik)
    except Exception as error:   # una fuente caída, o que cambió de formato, no debe tumbar la ficha
        logging.getLogger(__name__).warning("%s de %s no disponible: %s", fuente, ticker, error)
        return None


def _md(texto):
    return str(texto).replace("$", "\\$")


def resumen(empresas):
    """Precio objetivo medio y próximos resultados de varias empresas (DataFrame con ticker, empresa y cik)."""
    with ThreadPoolExecutor(4) as ejecutor:
        datos = list(ejecutor.map(_consenso_o_nada, empresas["ticker"]))
    return pd.DataFrame({"ticker": empresas["ticker"].to_numpy(), "objetivo_medio": [d.get("medio") for d in datos],
                         "potencial": [d["medio"] / d["precio"] - 1 if d.get("medio") and d.get("precio") else None
                                       for d in datos],
                         "resultados": [d.get("resultados") for d in datos]})


def _consenso_o_nada(ticker):
    try:
        return an.consenso(ticker)
    except Exception as error:
        logging.getLogger(__name__).warning("Consenso de %s no disponible: %s", ticker, error)
        return {}


def mostrar(ticker, empresa, cik, tema, precio=None, valor=None, ultimo_split=None):
    """Precios objetivo, calificaciones, próximos resultados, hechos relevantes y noticias de una empresa."""
    st.markdown("**Qué dicen los bancos y qué ha pasado**")
    with st.spinner("Consultando notas de los bancos y hechos relevantes…"):
        d = {f: _intentar(f, ticker, empresa, cik) for f in FUENTES}
    caidas = [texto for f, texto in FUENTES.items() if d[f] is None]
    if caidas:
        st.caption(f":material/cloud_off: No se pudo consultar {', '.join(caidas)}. Lo demás está completo.")
    vacio = pd.DataFrame()
    prensa = an.notas_de_titulares(d["google"], ticker, empresa) if d["google"] is not None else vacio
    notas = an.unir_notas(d["notas_yahoo"] if d["notas_yahoo"] is not None else vacio,
                          an.unir_notas(an.notas_documentadas(ticker), prensa))
    noticias = an.noticias([d[f] for f in ("google", "noticias") if d[f] is not None], ticker, empresa)
    c = d["consenso"] or {}
    precio = precio if pd.notna(precio) else c.get("precio")
    actuales = an.vigentes(notas, desde=ultimo_split)
    jpm = actuales[actuales["firma"].eq("JP Morgan")]
    if not jpm.empty:
        nota = jpm.iloc[0]
        anterior = f" frente a US${nota.objetivo_previo:,.2f} antes" if pd.notna(nota.objetivo_previo) else ""
        nota_texto = f" · {nota.calificacion}" if pd.notna(nota.calificacion) else ""
        st.caption(f"**JP Morgan** · Objetivo US${nota.objetivo:,.2f}{anterior}{nota_texto} · "
                   f"{nota.fecha:%d-%m-%Y} · [{_md(nota.fuente)}]({nota.enlace})")
    else:
        st.caption("Sin objetivo de JP Morgan en las fuentes consultadas para esta empresa.")

    with st.grid(4):
        medio = c.get("medio")
        st.metric("Precio objetivo medio", f"US${medio:,.2f}" if medio else "—",
                  f"{medio / precio - 1:+.0%} frente al precio" if medio and precio else None, delta_color="off",
                  delta_arrow="off", border=True, height="stretch", help="Consenso de Yahoo Finance, a 12 meses.")
        st.metric("Rango", f"US${c['bajo']:,.0f} – {c['alto']:,.0f}" if c.get("bajo") and c.get("alto") else "—",
                  "del más bajo al más alto", delta_color="off", delta_arrow="off", border=True, height="stretch")
        hay = c.get("comprar") is not None
        st.metric("Recomiendan comprar", f"{c['comprar']} de {c['comprar'] + c['mantener'] + c['vender']}" if hay else "—",
                  f"{c['mantener']} mantener, {c['vender']} vender" if hay else None, delta_color="off",
                  delta_arrow="off", border=True, height="stretch")
        st.metric("Próximos resultados", f"{c['resultados']:%d-%m-%Y}" if c.get("resultados") else "—",
                  f"se esperan US${c['upa_esperada']:,.2f} por acción" if c.get("upa_esperada") else None,
                  delta_color="off", delta_arrow="off", border=True, height="stretch",
                  help="Fecha según Yahoo Finance; puede ser estimada hasta que la empresa la confirme.")

    if not actuales.empty:
        opcion, alt = gi.empresa_objetivos(actuales, precio, valor, tema)
        st.echarts_chart(opcion, height=112 + 28 * min(len(actuales), gi.MAX_BANCOS), key=f"an_objetivos_{ticker}", alt=alt)
        st.caption("Última nota de cada banco en 12 meses. Es su opinión, no un dato: no entra en las pruebas, ni en el "
                   "valor calculado, ni en la estrategia.")

    t_notas, t_eventos, t_noticias, t_resultados = st.tabs(
        ["Notas de los bancos", "Hechos relevantes (SEC)", "Noticias", "Resultados y expectativas"],
        key=f"an_tabs_{ticker}")
    fecha = st.column_config.DateColumn("Fecha", format="DD-MM-YYYY")
    enlace = st.column_config.LinkColumn("Enlace", display_text="Abrir")
    with t_notas:
        if notas.empty:
            st.caption("Sin notas de bancos para esta empresa.")
        else:
            firmas = sorted(notas["firma"].dropna().unique(), key=lambda f: (f != "JP Morgan", f))
            banco = st.selectbox("Filtrar por banco", ["Todos", *firmas], key=f"an_banco_{ticker}")
            filtradas = notas if banco == "Todos" else notas[notas["firma"].eq(banco)]
            vista = filtradas.head(40).assign(cambio=lambda x: x["objetivo"] / x["objetivo_previo"] - 1)
            st.dataframe(vista[["fecha", "firma", "accion", "calificacion", "equivale", "objetivo_previo", "objetivo",
                                "cambio", "fuente", "enlace"]], hide_index=True, height=320, placeholder="—",
                         alt=f"Notas de los bancos sobre {empresa}, de la más nueva a la más antigua",
                         column_config={"fecha": fecha, "firma": "Banco", "accion": "Qué hizo",
                                        "calificacion": "Calificación", "equivale": "Equivale a",
                                        "objetivo_previo": st.column_config.NumberColumn("Objetivo anterior",
                                                                                         format="dollar"),
                                        "objetivo": st.column_config.NumberColumn("Precio objetivo", format="dollar"),
                                        "cambio": st.column_config.NumberColumn("Cambio", format="percent"),
                                        "fuente": "Fuente", "enlace": enlace})
            st.caption("Yahoo tarda en publicar las notas nuevas: las de los últimos 60 días se completan con titulares de "
                       "prensa, y aun así puede faltar alguna. Antes de decidir por una de ellas, ábrela.")
    with t_eventos:
        perfil = an.empresas_documentadas()["perfiles"].get(ticker)
        if perfil and perfil.get("evento"):
            st.caption(f"{_md(perfil['evento'])} · [Fuente original]({perfil['enlace']})")
        if c.get("ex_dividendo"):
            st.caption(f"Próxima fecha exdividendo según Yahoo Finance · {c['ex_dividendo']:%d-%m-%Y}")
        if d["eventos"] is None or d["eventos"].empty:
            st.caption("Sin hechos relevantes en los últimos 12 meses.")
        else:
            st.dataframe(d["eventos"], hide_index=True, height="content" if len(d["eventos"]) <= 10 else 380,
                         alt=f"Hechos relevantes que {empresa} informó a la SEC en los últimos 12 meses",
                         column_config={"fecha": fecha, "evento": st.column_config.TextColumn("Qué informó", width="large"),
                                        "enlace": enlace})
            st.caption("Formularios 8-K de los últimos 12 meses. El enlace abre el documento original, en inglés.")
    with t_noticias:
        if noticias.empty:
            st.caption("Sin noticias recientes que nombren a la empresa.")
        for x in noticias.itertuples():
            titular = _md(x.titular).replace("[", "\\[").replace("]", "\\]")
            st.markdown(f"{x.fecha:%d-%m-%Y} · [{titular}]({x.enlace}) · {_md(x.medio)}")
    with t_resultados:
        r = d["resultados"]
        if r is None or r.empty:
            st.caption("Sin resultados trimestrales en Yahoo Finance.")
        else:
            st.dataframe(r, hide_index=True, height="content",
                         alt=f"Utilidad por acción esperada y publicada por {empresa} en los últimos trimestres",
                         column_config={"fecha": fecha,
                                        "esperada": st.column_config.NumberColumn("Se esperaba", format="dollar"),
                                        "publicada": st.column_config.NumberColumn("Publicó", format="dollar"),
                                        "sorpresa": st.column_config.NumberColumn("Sorpresa", format="percent")})
            st.caption("Utilidad por acción ajustada, frente al promedio que esperaban los analistas.")
