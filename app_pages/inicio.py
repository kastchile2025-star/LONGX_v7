"""Página de inicio: elegir qué analizar. No descarga nada, para que abra al instante."""
import streamlit as st

st.title("LongX")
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
