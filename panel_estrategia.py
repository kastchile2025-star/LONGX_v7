"""Seguimiento de la estrategia y evaluación con archivos históricos en Streamlit."""

import io

import pandas as pd
import streamlit as st

import estrategia as es
import graficos_interactivos as gi
import nombres_es
import oportunidades as op
import panel_analistas as pa
from presentacion_empresas import CARPETA_PRESENTACIONES, ruta_presentacion


@st.cache_data(max_entries=2, show_spinner="Calculando la estrategia y la referencia…")
def evaluar_archivos(cortes, precios):
    return es.informe(es.leer_cortes(io.BytesIO(cortes)), es.leer_precios(io.BytesIO(precios)), "importado")


@st.cache_data(ttl="6h", max_entries=4, show_spinner="Consultando el consenso de los analistas…")
def consenso_de(tickers):
    return pa.resumen(pd.DataFrame({"ticker": list(tickers)}))


def descargar_presentacion(*, key, fecha=None):
    if fecha is None:
        presentacion = max(CARPETA_PRESENTACIONES.glob("longx-empresas-????-??-??.pdf"), default=None)
    else:
        presentacion = ruta_presentacion(fecha)
    if presentacion is not None and presentacion.is_file():
        corte = presentacion.stem.removeprefix("longx-empresas-")
        st.download_button(f"Descargar presentación del corte {corte} (PDF)", presentacion.read_bytes(),
                           presentacion.name, mime="application/pdf", on_click="ignore",
                           icon=":material/slideshow:", key=key)


@st.cache_data(max_entries=4, show_spinner="Probando la selección con supuestos más exigentes…")
def _resistencia(elegidas, marca):
    """`marca` renueva el cálculo cuando cambian los datos de empresas."""
    return es.resistencia(op.cargar(), elegidas)


def mostrar_resistencia(elegidas):
    if not op.disponible():
        return
    r = _resistencia(elegidas, (op.CARPETA / "anual.parquet").stat().st_mtime)
    vista = elegidas[["ticker", "margen_seguridad"]].merge(r, on="ticker", how="left")

    def lectura(f):
        bajo = [texto for campo, texto in (("sin_atipicas", "sin ganancias atípicas"), ("prudente", "con menos crecimiento"))
                if pd.notna(f[campo]) and f[campo] < es.MARGEN]
        avisos = ["No llega al margen " + " ni ".join(bajo)] if bajo else []
        if not bajo and f["margen_seguridad"] < es.MARGEN + 0.01:
            avisos.append("pasa justo en el límite")
        if pd.notna(f["cambio_12m"]) and f["cambio_12m"] <= -0.15:
            avisos.append("pérdida reciente" if f["cambio_12m"] < -1 else "utilidad en baja")
        texto = "; ".join(avisos) or "Resiste"
        return texto[0].upper() + texto[1:]

    vista["lectura"] = vista.apply(lectura, axis=1)
    st.markdown("**¿Resiste la selección con supuestos más exigentes?**")
    porcentaje = lambda titulo, ayuda: st.column_config.NumberColumn(titulo, format="percent", help=ayuda)
    st.dataframe(vista.drop(columns="fin_12m"), hide_index=True, height="content", placeholder="—",
                 alt="Margen de seguridad de cada seleccionada con supuestos más exigentes",
                 column_config={"ticker": "Símbolo",
                                "margen_seguridad": porcentaje("Margen del corte", "El que se usó para elegir."),
                                "sin_atipicas": porcentaje(
                                    "Sin ganancias atípicas", "Limita la utilidad de los últimos tres años a 1,5 veces el "
                                    "margen neto habitual de la empresa. Detecta ventas de negocios y beneficios fiscales."),
                                "prudente": porcentaje(f"Crecimiento hasta {es.CRECIMIENTO_PRUDENTE:.0%}",
                                                       f"La regla admite hasta {es.CRECIMIENTO_MAX:.0%} anual."),
                                "cambio_12m": porcentaje("Cambio de utilidad", "Utilidad de los últimos 12 meses (informes "
                                                         "trimestrales) frente a la del último informe anual."),
                                "lectura": "Lectura"})
    nota = f"El margen exigido es del {es.MARGEN:.0%}. Esta tabla es informativa: no cambia las reglas ni la selección."
    if vista["cambio_12m"].isna().all():
        nota += " La utilidad de 12 meses aparece después de actualizar los datos en Oportunidades."
    st.caption(nota)


def mostrar_bajas(cortes):
    """Registro de empresas elegidas que dejaron de cotizar, para que el seguimiento pueda continuar."""
    bajas = es.leer_bajas()
    fechas = sorted(cortes["fecha"].unique())[-2:]
    tickers = sorted(set().union(*(es.elegir(cortes[cortes["fecha"].eq(f)])["ticker"] for f in fechas)) - set(bajas["ticker"]))
    with st.expander("Empresas que dejaron de cotizar" + (f" · {len(bajas)}" if len(bajas) else "")):
        st.caption("Si compran, fusionan o liquidan una empresa elegida, anota el último día y lo que se recibió por acción. "
                   "La simulación pasa ese monto a efectivo.")
        for b in bajas.itertuples():
            with st.container(horizontal=True, vertical_alignment="center"):
                st.markdown(f"**{b.ticker}** · {b.fecha:%d-%m-%Y} · US\\${b.ajustado:,.2f} por acción")
                if st.button("Quitar", key=f"estrategia_quitar_baja_{b.ticker}"):
                    es.quitar_baja(b.ticker)
                    st.rerun()
        with st.form("estrategia_baja", clear_on_submit=True):
            a, b, c = st.columns(3)
            ticker = a.selectbox("Empresa", tickers, index=None, placeholder="Elige un símbolo")
            dia = b.date_input("Último día", value=None, max_value=es.hoy_mercado().date(), format="DD/MM/YYYY")
            valor = c.number_input("Recibido por acción (USD)", min_value=0.0, value=None, step=0.01)
            if st.form_submit_button("Registrar baja"):
                if ticker is None or dia is None or valor is None:
                    st.error("Completa la empresa, el día y el monto. Usa cero si no se recuperó nada.")
                else:
                    es.registrar_baja(ticker, dia, valor)
                    st.session_state["estrategia_aviso"] = f"Baja de {ticker} registrada. Ahora pulsa «Actualizar cierres»."
                    st.rerun()


def mostrar_informe(informe, tema):
    diario, operaciones, meta, zip_ = informe
    if diario.empty:
        st.info("La comparación empieza al cierre de la primera sesión posterior al corte. "
                "Todavía no hay un cierre ejecutable en estos datos.")
    else:
        st.caption(f"{diario.index[0]:%d-%m-%Y} a {diario.index[-1]:%d-%m-%Y} · {len(diario):,} sesiones · USD")
        if meta["meses_cerrados_sin_corte"]:
            st.warning("Meses cerrados sin corte, durante los que se mantuvieron las posiciones: "
                       + ", ".join(meta["meses_cerrados_sin_corte"]))
        tabla = es.metricas(diario).rename(columns={"estrategia": "Estrategia", "referencia": "S&P 500 retorno total"})
        st.dataframe(tabla, column_config={c: st.column_config.NumberColumn(format="percent") for c in tabla},
                     alt="Retorno neto, caída máxima, rotación y costos para la estrategia y el índice")
        if pd.isna(tabla.iloc[1, 0]):
            st.caption("El retorno anualizado se muestra tras acumular al menos 365 días.")
        opcion, alt = gi.estrategia_vs_indice(diario, tema)
        st.echarts_chart(opcion, alt=alt, height=340, key="estrategia_curva")
        if not operaciones.empty:
            with st.expander("Operaciones simuladas"):
                st.caption("Los montos se expresan como proporción del capital inicial.")
                st.dataframe(operaciones, hide_index=True, alt="Compras, ventas y bajas con fecha y costo por operación",
                             column_config={"negociado": st.column_config.NumberColumn("Monto", format="percent"),
                                            "costo": st.column_config.NumberColumn("Costo", format="percent")})
    st.download_button("Descargar informe reproducible", zip_, "longx-estrategia.zip", "application/zip",
                       on_click="ignore", icon=":material/download:")


def mostrar_seguimiento(tema):
    destino = es.CORTES / f"{es.hoy_mercado():%Y-%m}.csv"
    acciones = st.container(horizontal=True)
    if acciones.button("Registrar corte del mes", key="estrategia_capturar", disabled=destino.exists(),
                       icon=":material/bookmark_add:"):
        with st.spinner("Aplicando las reglas al último cierre completo…"):
            es.capturar()
        st.rerun()
    cortes = es.cortes_locales()
    if cortes.empty:
        st.info("Registra el primer corte con los datos actualizados de Oportunidades.")
        return
    precios = es.leer_precios(es.PRECIOS) if es.PRECIOS.exists() else pd.DataFrame(columns=es.CAMPOS_PRECIO)
    if acciones.button("Actualizar cierres", key="estrategia_actualizar", icon=":material/refresh:"):
        try:
            with st.spinner("Descargando cierres ajustados y el índice de retorno total…"):
                precios = es.actualizar_precios(cortes)
        except (OSError, ValueError) as error:
            st.warning(str(error))

    if aviso := st.session_state.pop("estrategia_aviso", None):
        st.success(aviso)
    ultimo = cortes["fecha"].max()
    elegidas = es.elegir(cortes[cortes["fecha"].eq(ultimo)])
    st.subheader(f"Selección simulada del {ultimo:%d-%m-%Y}", anchor=False)
    st.caption(f"{len(elegidas)} posiciones propuestas · Efectivo objetivo {1 - len(elegidas) * es.PESO:.0%}")
    descargar_presentacion(key="estrategia_presentacion", fecha=ultimo)
    if not elegidas.empty:
        vista = (elegidas[["ticker", "sector", "calidad", "margen_seguridad"]]
                 .assign(peso=es.PESO, sector=elegidas["sector"].map(nombres_es.sector))
                 .merge(consenso_de(tuple(elegidas["ticker"])), on="ticker", how="left"))
        st.dataframe(vista, hide_index=True, height="content", alt="Empresas seleccionadas y peso objetivo del último corte",
                     column_config={"ticker": "Símbolo", "sector": "Sector", "calidad": "Pruebas aprobadas",
                                    "margen_seguridad": st.column_config.NumberColumn("Margen de seguridad", format="percent"),
                                    "peso": st.column_config.NumberColumn("Peso objetivo", format="percent"),
                                    "objetivo_medio": st.column_config.NumberColumn(
                                        "Objetivo de analistas", format="dollar", help="Precio objetivo medio a 12 meses."),
                                    "potencial": st.column_config.NumberColumn(
                                        "Frente al precio", format="percent", help="Objetivo medio sobre el precio de hoy."),
                                    "resultados": st.column_config.DateColumn("Próximos resultados", format="DD-MM-YYYY")})
        st.caption("Las tres últimas columnas son de los analistas (Yahoo Finance) y no influyen en la selección.")
        mostrar_resistencia(elegidas)
        bancos_de_elegidas(elegidas["ticker"], tema)
    mostrar_bajas(cortes)
    mostrar_informe(es.informe(cortes, precios, "registro local"), tema)


def bancos_de_elegidas(tickers, tema):
    """Notas de los bancos y hechos relevantes de la empresa elegida entre las seleccionadas."""
    if not op.disponible():
        return
    empresas = pd.read_parquet(op.CARPETA / "empresas.parquet").set_index("ticker")
    elegida = st.segmented_control("Ver bancos y eventos de", [t for t in tickers if t in empresas.index],
                                   key="estrategia_bancos", format_func=lambda t: f"{empresas.empresa[t]} ({t})")
    if elegida:
        pa.mostrar(elegida, empresas.empresa[elegida], int(empresas.cik[elegida]), tema)


def seccion(tema):
    st.subheader("Estrategia de calidad y valoración", anchor=False)
    modo = st.segmented_control("Modo de evaluación", ["Seguimiento", "Prueba histórica"], default="Seguimiento",
                                required=True, key="estrategia_modo")
    with st.expander("Reglas de la estrategia"):
        st.write(es.REGLAS)
    try:
        if modo == "Seguimiento":
            mostrar_seguimiento(tema)
            return
        st.caption("Usa el universo, los sectores y las cifras publicadas disponibles en cada fecha de corte. "
                   "Incluye precios de las empresas que salieron del índice y sus bajas efectivas.")
        archivos = st.columns(2)
        cortes = archivos[0].file_uploader("Cortes históricos", type="csv", key="estrategia_cortes_importados",
                                          help=", ".join(es.CAMPOS_CORTE))
        precios = archivos[1].file_uploader("Precios ajustados e índice", type="csv", key="estrategia_precios_importados",
                                           help=", ".join(es.CAMPOS_PRECIO))
        if cortes is not None and precios is not None:
            mostrar_informe(evaluar_archivos(cortes.getvalue(), precios.getvalue()), tema)
    except (OSError, ValueError) as error:
        st.error(str(error))
