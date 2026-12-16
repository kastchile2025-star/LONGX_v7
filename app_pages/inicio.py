"""Página de inicio: elegir qué analizar. No descarga nada, para que abra al instante."""
import datetime as dt
import json
from pathlib import Path

import streamlit as st

RESUMEN = Path(__file__).resolve().parents[1] / "datos" / "novedades" / "inicio.json"   # lo escribe la revisión diaria


def novedades_importantes():
    """Lo importante en las empresas propias según la última revisión, si es de esta semana."""
    try:
        r = json.loads(RESUMEN.read_text(encoding="utf-8"))
        if r["novedades"] and (dt.datetime.now() - dt.datetime.fromisoformat(r["fecha"])).days < 7:
            return r
    except (OSError, ValueError, KeyError):
        return None


st.title("LongX")
if (importantes := novedades_importantes()):
    with st.container(border=True, gap="small"):
        n = len(importantes["novedades"])
        st.markdown(f":material/notifications: **{n} novedad{'es' * (n > 1)} importante{'s' * (n > 1)} en tus empresas** en los "
                    "últimos 7 días")
        for x in importantes["novedades"][:4]:
            st.text(f"{dt.date.fromisoformat(x['fecha']):%d-%m-%Y} · {x['empresa']}: {x['titulo']}")
        if st.button(f"Ver las {n}" if n > 4 else "Ver el detalle", icon=":material/arrow_forward:", key="ir_novedades"):
            st.switch_page("app_pages/inversion.py", query_params={"seccion": "Novedades"})
st.markdown("¿Qué quieres analizar?")

inversion, btc = st.columns(2)
with inversion.container(border=True, height="stretch"):
    st.subheader("Inversión", icon=":material/trending_up:", anchor=False)
    st.markdown("**S&P 500:** precio, si está caro frente a su historia, cuántos años conviene quedarse y un simulador de "
                "aportes.  \n"
                "**Empresas:** las de la bolsa de EE. UU. que cumplen las leyes de Buffett, comparador y tu lista de seguimiento.  \n"
                "**Warren Buffett:** sus leyes, casos reales del libro *The Warren Buffett Way*, resultados de Berkshire y "
                "buscador en sus cartas, informes y el libro.")
    with st.container(horizontal=True):
        if st.button("S&P 500", type="primary", icon=":material/show_chart:", key="ir_sp500"):
            st.switch_page("app_pages/inversion.py", query_params={"seccion": "S&P 500"})
        if st.button("Empresas", type="primary", icon=":material/query_stats:", key="ir_empresas"):
            st.switch_page("app_pages/inversion.py", query_params={"seccion": "Empresas"})
        if st.button("Warren Buffett", type="primary", icon=":material/menu_book:", key="ir_buffett"):
            st.switch_page("app_pages/inversion.py", query_params={"seccion": "Warren Buffett"})
with btc.container(border=True, height="stretch"):
    st.subheader("BTC", icon=":material/currency_bitcoin:", anchor=False)
    st.markdown("Bitcoin frente a la Fed, el Tesoro y la liquidez: proyección a 12 meses, precio en vivo y "
                "comparación con 2022.  \nLa primera carga del día tarda 1 o 2 minutos.")
    if st.button("BTC", type="primary", icon=":material/currency_bitcoin:", key="ir_btc"):
        st.switch_page("app_pages/btc.py")
