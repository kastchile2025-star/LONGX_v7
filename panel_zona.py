"""Sección «Zona de compra» de la página BTC: gráfico con Fibonacci y seguimiento de la señal (zona_compra.py)."""
import http.client
import logging

import pandas as pd
import streamlit as st

import graficos_interactivos as gi
import zona_compra as zc

ERRORES = (OSError, ValueError, KeyError, IndexError, http.client.HTTPException)
VISTAS = {"1d": "Desde 2023 · diario", "4h": "Últimos 4 meses · 4 horas"}


def _ahora():
    return pd.Timestamp.now(tz="UTC").tz_localize(None)


@st.cache_data(ttl="26h", max_entries=6, show_spinner="Descargando las velas de BTC…")
def _historia(intervalo, desde, hasta):
    """Velas terminadas antes de `hasta`: se bajan una vez por día."""
    velas = zc.descargar(intervalo, desde)
    return velas[velas.index < hasta]


@st.cache_data(ttl=55, max_entries=6, show_spinner=False)
def _recientes(intervalo, desde):
    return zc.descargar(intervalo, desde)


def _velas(intervalo, desde):
    hoy = f"{_ahora():%Y-%m-%d}"
    velas = zc.unir(_historia(intervalo, desde, hoy), _recientes(intervalo, hoy))
    if velas.empty:
        raise ValueError("Binance no devolvió velas")
    return velas


def _parametros():
    ss = st.session_state
    return (float(ss.get("zona_base") or zc.BASE),
            (float(ss.get("zona_desde") or zc.ZONA[0]), float(ss.get("zona_hasta") or zc.ZONA[1])), ss.get("zona_vigilar"))


def _ajustes():
    base, zona, _ = _parametros()
    with st.popover(f"Niveles: ${zona[0]:,.0f} – ${zona[1]:,.0f}", icon=":material/tune:"):
        c = st.columns(2)
        for col, texto, clave, valor in ((c[0], "Zona desde (US$)", "zona_desde", zc.ZONA[0]),
                                         (c[1], "Zona hasta (US$)", "zona_hasta", zc.ZONA[1]),
                                         (c[0], "Piso del Fibonacci (US$)", "zona_base", zc.BASE)):
            col.number_input(texto, min_value=1_000, max_value=1_000_000, value=valor, step=100, key=clave,
                             persist_state="session")
        c[1].date_input("Vigilar desde", value=None, format="DD/MM/YYYY", key="zona_vigilar", persist_state="session",
                        help="En blanco, desde el máximo histórico. Elige una fecha para empezar de cero después de una "
                             "señal que ya terminó.")


def _mensaje(r, precio):
    """(función de Streamlit, icono, texto) según la etapa de la señal."""
    bajo, alto = r["zona"]
    p, n = r["plan"], zc.HORAS_CONFIRMA
    if r["estado"] == "espera":
        return st.info, "hourglass_empty", (f"**Sin señal: esperando la zona.** BTC está en ${precio:,.0f} y tendría que caer "
                                            f"{1 - alto / precio:.1%} para llegar a ${alto:,.0f}. Puede rebotar sin tocarla.")
    if r["estado"] == "zona":
        perforo = f" Perforó la zona: marcó ${r['minimo']:,.0f}." if r["minimo"] < bajo else ""
        return st.warning, "visibility", (f"**En la zona, sin señal todavía.**{perforo} Falta un cierre de 4 horas sobre "
                                          f"${alto:,.0f} y {n} horas sin un mínimo nuevo.")
    if r["estado"] == "recupero":
        return st.warning, "timer", (f"**Recuperó ${alto:,.0f}, sin confirmar.** Se confirma si no baja de ${r['minimo']:,.0f} y "
                                     f"una vela de 4 horas cierra sobre ${alto:,.0f} desde el "
                                     f"{zc.confirma_desde(r):%d-%m-%Y %H:%M} UTC.")
    if r["estado"] == "confirmada":
        texto = (f"**Señal confirmada el {r['confirmada']:%d-%m-%Y %H:%M} UTC** en ${p['entrada']:,.0f}. Stop en "
                 f"${p['stop']:,.0f} (−{p['riesgo']:.1%}).")
        if r["alcanzados"]:
            texto += f" Ya alcanzó {len(r['alcanzados'])} de {len(p['objetivos'])} objetivos."
        if not p["objetivos"] or p["objetivos"][0][2] < 1:
            texto += " El primer objetivo rinde menos que lo arriesgado: la entrada quedó lejos de la zona."
        return st.success, "check_circle", texto
    if r["estado"] == "objetivo":
        return st.success, "flag", f"**Señal terminada: llegó a todos los objetivos** el {r['cierre']:%d-%m-%Y}."
    if r["estado"] == "stop":
        logro = f" Antes alcanzó {len(r['alcanzados'])} objetivo." if r["alcanzados"] else ""
        return st.error, "block", (f"**Señal anulada: tocó el stop** de ${p['stop']:,.0f} el {r['cierre']:%d-%m-%Y}.{logro} Para "
                                   "empezar de nuevo, cambia «Vigilar desde» en los niveles.")
    return st.info, "event_busy", (f"**Señal vencida:** pasaron {zc.DIAS_VIGENCIA} días desde que tocó la zona "
                                   f"({r['toque']:%d-%m-%Y}) sin confirmarse. Para empezar de nuevo, cambia «Vigilar desde».")


def _avisar_cambio(r):
    """Notificación cuando la señal cambia de etapa con la página abierta."""
    clave = (r["estado"], r["zona"])
    antes = st.session_state.get("zona_estado")
    st.session_state["zona_estado"] = clave
    textos = {"zona": "BTC entró en tu zona de compra", "recupero": "BTC recuperó la zona: falta confirmar",
              "confirmada": "Señal de compra confirmada", "stop": "La señal tocó el stop",
              "objetivo": "La señal llegó a todos los objetivos"}
    if antes is not None and antes[1] == r["zona"] and antes[0] != r["estado"] and r["estado"] in textos:
        st.toast(f"**{textos[r['estado']]}**", icon=":material/notifications_active:", duration="infinite")


@st.fragment(run_every=60)
def _seguimiento(tema):
    base, zona, vigilar = _parametros()
    try:
        diario = _velas("1d", zc.DESDE_GRAFICO)
        desde = diario["Máximo"].idxmax()
        v4 = _velas("4h", f"{desde:%Y-%m-%d}")
        v1 = _velas("1h", f"{_ahora() - pd.Timedelta(days=15):%Y-%m-%d}")
    except ERRORES as error:
        logging.getLogger(__name__).info("Velas de Binance no disponibles: %s", error)
        st.caption("Sin conexión con Binance: la zona de compra se vuelve a consultar en un minuto.")
        return
    try:
        r = zc.evaluar(v4, _ahora(), base, zona, vigilar)
    except ValueError as error:
        st.error(str(error))
        return
    precio = float(v4["Cierre"].iloc[-1])
    _avisar_cambio(r)
    tipo, icono, texto = _mensaje(r, precio)
    tipo(texto.replace("$", r"\$"), icon=f":material/{icono}:")

    p, fija = r["plan"], r["confirmada"] is not None
    k = st.container(horizontal=True, vertical_alignment="distribute")
    neutro = dict(delta_color="off", delta_arrow="off", border=True)
    k.metric("Entrada" if fija else "Entrada estimada", f"${p['entrada']:,.0f}", f"{p['entrada'] / precio - 1:+.1%} vs. ahora", **neutro)
    k.metric("Stop" if fija else "Stop estimado", f"${p['stop']:,.0f}", f"arriesga {p['riesgo']:.1%}",
             help=f"{zc.MARGEN_STOP:.0%} bajo el mínimo" + ("." if r["minimo"] is not None else
                  " que marque en la zona. Por ahora se calcula con el piso de la zona."), **neutro)
    for i, (_, valor, veces) in enumerate(p["objetivos"], 1):
        k.metric(f"Objetivo {i}", f"${valor:,.0f}", f"{veces:.1f} veces lo arriesgado", **neutro)
    rsi4, rsi1d = zc.rsi(v4["Cierre"]).iloc[-1], zc.rsi(diario["Cierre"]).iloc[-1]
    div = zc.divergencia(v1)
    cuando = f" Ahora, entre los mínimos del {div[0]:%d-%m %H:%M} y el {div[1]:%d-%m %H:%M} UTC." if div else ""
    k.metric("RSI 4 h · diario", f"{rsi4:.0f} · {rsi1d:.0f}", f"divergencia en 1 h: {'sí' if div else 'no'}",
             help="Bajo 30 es sobreventa. Hay divergencia cuando el precio marca un mínimo más bajo y el RSI, uno más alto, en "
                  f"las últimas 48 horas.{cuando} Es una ayuda, no un requisito: en las pruebas apareció en 22 de 28 casos y "
                  "esos no rindieron mejor.", **neutro)

    vista = st.segmented_control("Vista del gráfico", list(VISTAS), default="1d", required=True, format_func=VISTAS.get,
                                 key="zona_vista", persist_state="session", label_visibility="collapsed")
    velas = diario if vista == "1d" else v4.loc[v4.index[-1] - pd.Timedelta(days=120):]
    opcion, alt = gi.zona_btc(velas, r, tema, "diario" if vista == "1d" else "4 horas")
    st.echarts_chart(opcion, height=540, key=f"zona_grafico_{vista}", alt=alt)
    st.caption(f"BTCUSDT en Binance, horas en UTC; se renueva cada minuto. Fibonacci entre \\${base:,.0f} (1) y el máximo de "
               f"\\${r['maximo']:,.0f} del {r['f_maximo']:%d-%m-%Y} (0).")


def seccion(tema):
    st.subheader("Zona de compra de BTC")
    st.caption("Sigue tu plan: esperar el precio en la zona, que la recupere y que aguante antes de comprar.")
    _ajustes()
    _seguimiento(tema)
    with st.expander("Cómo funciona la señal y qué tan confiable es"):
        st.markdown(
            f"1. **Zona:** BTC toca o perfora la zona de Fibonacci 0,88 – 0,90.\n"
            f"2. **Recupera:** una vela de 4 horas cierra sobre la zona.\n"
            f"3. **Confirma:** cierra sobre la zona y lleva {zc.HORAS_CONFIRMA} horas sin un mínimo nuevo. Tiene "
            f"{zc.DIAS_VIGENCIA} días para lograrlo.\n"
            f"4. **Stop:** {zc.MARGEN_STOP:.0%} bajo el mínimo. **Objetivos:** niveles 0,786 y 0,75.\n\n"
            "**Historial (Binance, 2017 a diciembre de 2026).** Se buscaron las veces que BTC perforó su mínimo de 60, 90 o "
            "180 días y lo recuperó. Con esta confirmación y este stop, entre 54 % y 88 % ganó el doble de lo arriesgado antes "
            "de tocar el stop; comprando en el primer cierre y con el stop pegado al mínimo, entre 28 % y 38 %. Hay que "
            "acertar más de 33 % para no perder.\n\n"
            "Son pocos casos, de 8 a 32 según el plazo y la variante, y los porcentajes más altos salen de solo 8. Esa prueba no usó el "
            "Fibonacci ni estos objetivos. Sirve como orientación, no como garantía ni recomendación de compra.")
