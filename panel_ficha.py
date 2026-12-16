"""Portada de empresa, presentación del corte y posición en las carteras de LongX."""

import logging
from datetime import datetime
from functools import partial
from io import BytesIO
from urllib.parse import quote

import pandas as pd
import streamlit as st
from matplotlib.backends.backend_pdf import PdfPages

import analistas as an
import estrategia as es
import graficos_interactivos as gi
import nombres_es
import oportunidades as op
import portafolio as pf
import presentacion_empresas as pres
import traduccion
from datos_yahoo import yf
from panel_portafolio_edicion import clp

NOMBRES_CARTERAS = {"informada": "Cartera informada", "original": "Portafolio original"}


@st.cache_data(ttl="20m", max_entries=40, show_spinner=False)
def precios_ficha(ticker):
    try:
        activo = yf.Ticker(ticker)
        historia = activo.history(period="2y", interval="1d", auto_adjust=False, timeout=5, raise_errors=True)
        if activo.history_metadata.get("currency") == "USD":
            precios = historia["Close"].dropna()
            return precios.set_axis(precios.index.tz_localize(None).normalize()).sort_index()
    except Exception:
        # El proveedor puede fallar para símbolos nuevos o fuera de cobertura.
        pass
    return pd.Series(dtype=float)


@st.cache_data(max_entries=4, show_spinner=False)
def _evaluacion_corte(_datos, fecha, cierre, marca):
    return pres.evaluar_corte(pres.datos_del_corte(_datos, fecha, cierre))


def _corte(f, datos):
    if datos is None:
        return None
    cortes = es.cortes_locales()
    if cortes.empty:
        return None
    fecha = cortes["fecha"].max()
    elegidas = es.elegir(cortes[cortes["fecha"].eq(fecha)]).set_index("ticker", drop=False)
    if f.ticker not in elegidas.index:
        return None
    fila = elegidas.loc[f.ticker]
    _, anual, precios, splits = pres.datos_del_corte(datos, fecha, fila.cierre_datos)
    precio = precios.get(f.ticker, pd.Series(dtype=float)).dropna()
    if precio.empty or pd.isna(precio.get(fila.cierre_datos)):
        return None
    splits_t = splits[splits["ticker"].eq(f.ticker)]
    h = op.historia(anual[anual["cik"].eq(f.cik)], splits_t, precio, bool(f.financiera))
    marca = (op.CARPETA / "anual.parquet").stat().st_mtime
    detalle = _evaluacion_corte(datos, fecha, fila.cierre_datos, marca)
    evaluacion = detalle.loc[f.ticker] if f.ticker in detalle.index else None
    return fila, h, precio, pres.notas_del_corte(f.ticker, fecha, splits_t), evaluacion


def _pdf(fila, f, h, precios, perfil, notas, evaluacion):
    archivo = BytesIO()
    with PdfPages(archivo, metadata={"Title": f"LongX · {f.empresa}"}) as pdf:
        pres.ficha(pdf, fila, f, h.tail(5), precios, perfil, notas, evaluacion)
    return archivo.getvalue()


def _texto(texto):
    return str(texto).replace("$", r"\$")


def _bloque(titulo, contenido, enlace=None):
    st.markdown(f"**{titulo.upper()}**")
    fuente = f" [Fuente original]({enlace})" if enlace else ""
    st.markdown(_texto(contenido) + fuente)


@st.cache_data(ttl="1h", max_entries=300, show_spinner="Buscando la descripción de la empresa…")
def _descripcion_yahoo(ticker):
    try:
        descripcion = yf.Ticker(ticker).info.get("longBusinessSummary")
    except Exception as error:
        logging.getLogger(__name__).info("Descripción de %s no disponible: %s", ticker, error)
        return ""
    return descripcion.strip() if isinstance(descripcion, str) else ""


@st.cache_resource(show_spinner=False)
def _traductor():
    return traduccion.cargar()


@st.cache_data(ttl="7d", max_entries=600, show_spinner="Traduciendo la descripción al español…")
def _descripcion_espanol(original):
    return _traductor()(original)


def _mostrar_resumen_externo(f):
    original = _descripcion_yahoo(f.ticker)
    descripcion = ""
    if original:
        try:
            descripcion = _descripcion_espanol(original)
        except Exception as error:
            logging.getLogger(__name__).info("Traducción de %s no disponible: %s", f.ticker, error)
    if descripcion:
        st.markdown(_texto(descripcion))
        st.caption(f"Traducción automática al español · [Yahoo Finance](https://finance.yahoo.com/quote/{quote(f.ticker, safe='')}/profile/)")
        return

    cik = f.get("cik")
    if pd.notna(cik):
        st.caption(f"Descripción en español pendiente · [Consultar informes de la empresa en la SEC](https://www.sec.gov/edgar/browse/?CIK={int(cik)})")
    else:
        st.caption("Descripción en español pendiente de actualización.")


def _mostrar_negocio(f, perfil):
    st.markdown("**A qué se dedica**")
    negocio = perfil.get("negocio")
    if not negocio:
        _mostrar_resumen_externo(f)
        return

    st.markdown(_texto(negocio))
    campos = (("Quiénes le compran", "clientes"), ("Cómo genera ingresos", "ingresos"))
    detalles = [(titulo, perfil[clave]) for titulo, clave in campos if perfil.get(clave)]
    if detalles:
        with st.grid(2, gap="medium"):
            for titulo, contenido in detalles:
                st.markdown(f"**{titulo}**\n\n{_texto(contenido)}")
    fuente = perfil.get("enlace_negocio") or perfil.get("enlace")
    if fuente:
        st.caption(f"[{perfil.get('fuente_negocio', 'Abrir fuente empresarial')}]({fuente})")
    if not detalles and pd.notna(f.get("cik")):
        mas = st.expander("Más sobre el negocio", key=f"ficha_negocio_{f.ticker}", on_change="rerun")
        if mas.open:
            with mas:
                _mostrar_resumen_externo(f)


def _motivo_modelo(f, margen):
    if not f.medibles:
        return f.get("nota") or "El filtro de calidad está disponible para las empresas cubiertas por LongX."
    pruebas = op.CALIDAD_FINANCIERAS if f.financiera else op.CALIDAD
    calidad = f"Aprobó {f.calidad} de {len(pruebas)} pruebas del filtro."
    ms = f.get("margen_seguridad")
    if pd.notna(ms):
        estado = "Alcanza el margen exigido" if ms >= margen / 100 else "Queda por debajo del margen exigido"
        calidad += f" {estado} del {margen}%."
    return calidad


def portada(f, h, precios, tema, *, datos=None, margen=25, posicion=None):
    perfil = an.empresas_documentadas()["perfiles"].get(f.ticker, {})
    corte = _corte(f, datos)
    if corte is not None:
        fila, h, precios, notas, evaluacion = corte
        precio, valor = pres.cierre_y_valor(fila, precios)
        margen_seguridad, aprobadas = fila.margen_seguridad, f"{fila.calidad}/{fila.medibles}"
        titulo_precio = "CIERRE DEL CORTE"
        motivo = pres.motivo_corte(fila, evaluacion)
        fecha = f"Corte registrado el {fila.fecha:%d-%m-%Y} · Cierre al {fila.cierre_datos:%d-%m-%Y}"
    else:
        precio, valor, margen_seguridad = f.get("precio"), f.get("valor_accion"), f.get("margen_seguridad")
        if pd.isna(precio) and not precios.empty:
            precio = precios.iloc[-1]
        total = len(op.CALIDAD_FINANCIERAS if f.financiera else op.CALIDAD)
        aprobadas = f"{f.calidad}/{total}" if f.medibles else "—"
        titulo_precio = "PRECIO DE REFERENCIA"
        motivo = _motivo_modelo(f, margen)
        notas = an.notas_documentadas(f.ticker).sort_values("fecha", ascending=False).head(2)
        fecha = (f"Serie al {precios.index[-1]:%d-%m-%Y}" if not precios.empty else "")
    notas = notas.copy()
    if not notas.empty:
        notas["fecha"] = pd.to_datetime(notas["fecha"])

    color_fondo = pres.FONDO if tema == "light" else "#182233"
    tinta = pres.TINTA if tema == "light" else "#eaf0f9"
    acento = pres.AZUL if tema == "light" else "#8dbbff"
    st.html(f"""<style>
    .st-key-ficha_portada {{
        background: {color_fondo};
        border-radius: .8rem;
        padding: clamp(1rem, 3vw, 2.1rem);
        color: {tinta};
    }}
    .st-key-ficha_portada h2 {{ color: {tinta}; font-weight: 750; font-size: clamp(1.9rem, 4vw, 2.85rem); }}
    .st-key-ficha_identidad strong {{ color: {acento}; letter-spacing: .05em; }}
    </style>""")
    with st.container(key="ficha_portada", gap="small"):
        with st.container(key="ficha_identidad", gap="xxsmall"):
            st.markdown(f"**LONGX / {f.ticker}**")
            st.header(f.empresa, anchor=False)
            sector = nombres_es.sector(f.sector)
            st.caption(" · ".join(x for x in (sector, f.get("indice")) if isinstance(x, str) and x))
        _mostrar_negocio(f, perfil)
        if not h.empty:
            anual = h.iloc[-1]
            ventas = f"{pres.monto(anual.ingresos / 1e9)} mil millones" if pd.notna(anual.ingresos) else "—"
            utilidad = f"{pres.monto(anual.utilidad / 1e9)} mil millones" if pd.notna(anual.utilidad) else "—"
            st.caption(_texto(f"Ejercicio al {anual.fin:%d-%m-%Y} · Ventas {ventas} · Utilidad neta {utilidad}"))
        with st.grid(4):
            st.metric(titulo_precio, pres.monto(precio))
            st.metric("VALOR ESTIMADO LONGX", pres.monto(valor))
            st.metric("MARGEN DE SEGURIDAD", f"{margen_seguridad:.1%}" if pd.notna(margen_seguridad) else "—")
            st.metric("PRUEBAS DE BUFFETT", aprobadas)
        izquierda, derecha = st.columns([1.65, 1], gap="large")
        with izquierda:
            st.markdown("**PRECIO POR ACCIÓN · USD · ÚLTIMOS 24 MESES**")
            precios = precios.dropna()
            if not precios.empty:
                eje = precios.loc[precios.index[-1] - pd.DateOffset(years=2):]
                opcion, alt = gi.ficha_precio(eje, tema)
                st.echarts_chart(opcion, height=197, key=f"ficha_portada_precio_{f.ticker}", alt=alt)
            else:
                st.caption("Historial de precios pendiente de actualización.")
            if not h.empty and h["utilidad"].notna().any():
                con_dueno = not f.financiera and h["dueno"].notna().any()
                titulo = "UTILIDAD Y GANANCIAS DEL DUEÑO" if con_dueno else "UTILIDAD NETA"
                st.markdown(f"**{titulo} · MILES DE MILLONES DE USD**")
                opcion, alt = gi.empresa_ganancias(h.tail(5), tema, con_dueno=con_dueno, lineas=True)
                st.echarts_chart(opcion, height=177, key=f"ficha_portada_ganancias_{f.ticker}", alt=alt)
        with derecha:
            _bloque("Por qué entró al corte" if corte is not None else "Lectura del filtro", motivo)
            if perfil.get("riesgo"):
                _bloque("Qué vigilar", perfil["riesgo"])
            if perfil.get("evento"):
                _bloque("Evento de la empresa", perfil["evento"], perfil.get("enlace"))
            if not notas.empty:
                st.markdown("**NOTAS PÚBLICAS DE ANALISTAS**")
                for nota in notas.itertuples():
                    previo = f"{pres.monto(nota.objetivo_previo)} → " if pd.notna(nota.objetivo_previo) else ""
                    st.markdown(_texto(f"{nota.fecha:%d-%m-%Y} · {nota.firma} · {previo}{pres.monto(nota.objetivo)}")
                                + f" · [{nota.fuente}]({nota.enlace})")
        if fecha:
            alcance = " · Precio ajustado por splits · Estados anuales SEC" if not h.empty else " · Precios diarios"
            st.caption(fecha + alcance)
        if corte is not None:
            st.download_button("Descargar ficha PDF", partial(_pdf, fila, f, h, precios, perfil, notas, evaluacion),
                               f"longx-{f.ticker.lower()}-{fila.fecha:%Y-%m-%d}.pdf", mime="application/pdf",
                               on_click="ignore", key=f"ficha_pdf_{f.ticker}", icon=":material/picture_as_pdf:")
    mostrar_posiciones(f.ticker, f.get("precio"), posicion)


def mostrar_posiciones(ticker, referencia, posicion_actual):
    posiciones = []
    for cuenta, archivo in (("informada", pf.ARCHIVO_CARTERA), ("original", pf.ARCHIVO)):
        if not archivo.is_file():
            continue
        saldo, movs = pf.leer(cuenta)
        propios = [m for m in movs if m["ticker"] == ticker]
        if not propios:
            continue
        p = pf.calcular(saldo, movs)[1].get(ticker)
        cfg = pf.ajustes(cuenta)
        posiciones.append((cuenta, propios, p, cfg.get("fx")))
    if not posiciones:
        return
    st.subheader("Tu posición", anchor=False)
    for cuenta, propios, p, tasa in posiciones:
        with st.container(border=True):
            st.markdown(f"**{NOMBRES_CARTERAS[cuenta]}**")
            actual = posicion_actual if posicion_actual and posicion_actual["cuenta"] == cuenta else None
            fx = actual["fx"] if actual else tasa
            if not fx:
                otra = "original" if cuenta == "informada" else "informada"
                ruta = pf.ARCHIVO if otra == "original" else pf.ARCHIVO_CARTERA
                fx = pf.ajustes(otra).get("fx") if ruta.is_file() else None
            if p:
                valor = actual["valor"] if actual else None
                if actual is None and pd.notna(referencia):
                    valor = p["acciones"] * referencia
                completo = not any(m["pendiente"] for m in propios)
                resultado = (valor - p["costo"] + p["realizado"] + p["dividendos"]
                             if valor is not None and completo else None)
                a, b, c, d = st.columns(4)
                a.metric("Participaciones", f"{p['acciones']:,.9f}".rstrip("0").rstrip("."))
                for col, nombre, importe in ((b, "Costo registrado", p["costo"]), (c, "Valor", valor),
                                              (d, "Resultado total", resultado)):
                    col.metric(nombre, pres.monto(importe))
                    if fx and importe is not None:
                        col.caption(clp(importe * fx))
                if actual and actual.get("ponderacion") is not None:
                    st.caption(f"Ponderación en la cartera · {actual['ponderacion']:.1%}")
                if actual is None and valor is not None:
                    st.caption("Valor calculado con el precio de referencia de esta ficha.")
            with st.expander("Operaciones de esta posición"):
                tabla = pd.DataFrame([
                    {"fecha": datetime.fromisoformat(m["fecha"]).astimezone(pf.LOCAL).strftime("%d-%m-%Y"),
                     "operacion": pf.descripcion(m), "importe": pf.importe_neto(m),
                     "cantidad": None if m["operacion"] == pf.DIVISION else m["acciones"] or None,
                     "estado": "Pendiente" if m["pendiente"] else "Registrada"}
                    for m in reversed(propios)])
                st.dataframe(tabla, hide_index=True, column_config={
                    "fecha": "Fecha", "operacion": "Operación", "cantidad": "Participaciones", "estado": "Estado",
                    "importe": st.column_config.NumberColumn("Importe USD", format="dollar"),
                }, alt=f"Historial de operaciones de {ticker} en {NOMBRES_CARTERAS[cuenta]}")
