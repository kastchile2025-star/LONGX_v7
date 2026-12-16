"""Formularios de edición del portafolio."""
from datetime import date, datetime
import re
import sqlite3

import pandas as pd
import streamlit as st

import portafolio as pf

ERRORES = (ValueError, OSError, sqlite3.Error)
PALETA = ("#2563eb", "#0f9c86", "#8b5cf6", "#df7828", "#d54f75", "#0891b2", "#5d951d", "#ad6812")


def clp(n):
    return "—" if n is None else f"CLP ${n:,.0f}".replace(",", ".")


def color(ticker, posiciones):
    return "#61758d" if ticker == "Efectivo" else PALETA[list(posiciones).index(ticker) % len(PALETA)]


def editar_ajustes(cuenta, inicial, cfg, fx_referencia):
    cambio_actual = cfg.get("fx") or fx_referencia
    saldo_clp_guardado = cfg.get("saldo_inicial_clp")
    if saldo_clp_guardado is None and inicial is not None and cambio_actual:
        saldo_clp_guardado = round(inicial * cambio_actual)
    saldo_formateado = f"{saldo_clp_guardado:,.0f}".replace(",", ".") if saldo_clp_guardado is not None else ""
    with st.expander("Saldo, balance y tipo de cambio", expanded=True):
        with st.form(f"portafolio_ajustes_{cuenta}"):
            a, b, c = st.columns(3)
            saldo_ingresado = a.text_input("Saldo inicial (CLP)", value=saldo_formateado, placeholder="Ej. 1.000.000",
                                          help="Al editar el saldo se guarda su equivalente en USD con el tipo de cambio de ese momento.")
            if inicial is not None:
                a.caption(f"Equivalente registrado en USD · US${inicial:,.2f}")
            fx = b.number_input("CLP por 1 USD", min_value=0.01, value=cfg.get("fx"), step=1.0,
                                placeholder=f"Compartido: {fx_referencia:,.2f}" if fx_referencia else None,
                                help="Puedes dejarlo en blanco para usar el tipo de cambio registrado en la otra cartera.")
            efectivo = c.number_input("Efectivo actual informado USD", min_value=0.0, value=cfg.get("efectivo"), step=10.0,
                                       help="El saldo en este momento, o al cierre de la fecha del balance si es anterior. "
                                            "Las operaciones posteriores lo suman o lo restan.")
            a, b, c = st.columns(3)
            usd = a.number_input("Balance informado USD", min_value=0.0, value=cfg.get("balance_usd"), step=10.0)
            pesos = b.number_input("Balance informado CLP", min_value=0.0, value=cfg.get("balance_clp"), step=1000.0)
            fecha = c.date_input("Fecha del balance", value=date.fromisoformat(cfg["fecha"]) if cfg.get("fecha") else None)
            a, b, c = st.columns(3)
            abierto = a.number_input("Resultado abierto informado USD", value=cfg.get("abierto"), step=1.0)
            realizado = b.number_input("Resultado realizado informado USD", value=cfg.get("realizado"), step=1.0)
            dividendos = c.number_input("Dividendos informados USD", min_value=0.0, value=cfg.get("dividendos"), step=1.0)
            a, b, _ = st.columns(3)
            abierto_pct = a.number_input("Variación abierta informada %", value=cfg.get("abierto_pct"), step=0.01)
            realizado_pct = b.number_input("Variación realizada informada %", value=cfg.get("realizado_pct"), step=0.01)
            if st.form_submit_button("Guardar ajustes", type="primary"):
                try:
                    texto = saldo_ingresado.strip()
                    if texto and not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+)", texto):
                        raise ValueError("Ingresa el saldo inicial en pesos enteros. Por ejemplo, 1.000.000.")
                    saldo_clp = int(texto.replace(".", "")) if texto else None
                    valores = dict(fx=fx, efectivo=efectivo, balance_usd=usd, balance_clp=pesos,
                                   fecha=fecha.isoformat() if fecha else None, abierto=abierto,
                                   realizado=realizado, dividendos=dividendos,
                                   abierto_pct=abierto_pct, realizado_pct=realizado_pct)
                    valores["efectivo_al"] = pf.momento_del_efectivo(efectivo, valores["fecha"], cfg)
                    saldo_usd = inicial
                    if saldo_clp != saldo_clp_guardado:
                        cambio = fx or fx_referencia
                        if saldo_clp and not cambio:
                            raise ValueError("Ingresa el tipo de cambio CLP por 1 USD para guardar el saldo inicial.")
                        saldo_usd = saldo_clp / cambio if cambio and saldo_clp is not None else saldo_clp
                        valores["saldo_inicial_clp"] = saldo_clp
                    pf.guardar_configuracion(cuenta, saldo_usd, valores)
                    st.rerun()
                except ERRORES as error:
                    st.error(str(error))


def editar_valoracion(cuenta, posiciones, cfg, base_ponderacion):
    with st.expander("Ponderación, valor y colores"):
        ticker = st.selectbox("Empresa o efectivo", [*posiciones, "Efectivo"], key=f"portafolio_valorar_{cuenta}")
        previo = cfg.get(f"posicion:{ticker}", {})
        modos = ["Automático", "Valor total USD", "Ponderación %"]
        if ticker != "Efectivo":
            modos.insert(1, "Precio por acción USD")
        modo = st.selectbox("Valorar por", modos, index=modos.index(previo.get("modo", "Automático")),
                            key=f"portafolio_modo_{cuenta}_{ticker}")
        with st.form(f"portafolio_valor_{cuenta}_{ticker}_{modo}"):
            valor = None
            if modo != "Automático":
                valor = st.number_input(modo, min_value=0.0, max_value=100.0 if modo == "Ponderación %" else None,
                                        value=previo.get("valor") if previo.get("modo") == modo else None,
                                        help="Se aplica al balance informado o al saldo inicial en USD."
                                        if modo == "Ponderación %" else None)
            tono = st.color_picker("Color en el gráfico", previo.get("color") or color(ticker, posiciones))
            if st.form_submit_button("Guardar valoración", type="primary"):
                if modo == "Ponderación %" and not base_ponderacion:
                    st.error("Ingresa un balance informado o un saldo inicial para aplicar una ponderación.")
                elif modo != "Automático" and valor is None:
                    st.error("Ingresa el valor de la posición.")
                else:
                    try:
                        pf.guardar_ajustes(cuenta, {f"posicion:{ticker}": dict(modo=modo, valor=valor, color=tono)})
                        st.rerun()
                    except ERRORES as error:
                        st.error(str(error))


def historial(cuenta, movimientos, fx):
    if not movimientos:
        st.info("Aún no hay operaciones registradas.")
        return
    ordenados = movimientos[::-1]
    tabla = pd.DataFrame(ordenados)
    tabla["estado"] = tabla["pendiente"].map({0: "Registrado", 1: "Por completar"})
    tabla["importe_usd"] = [pf.importe_neto(m) for m in ordenados]
    sin_acciones = tabla["operacion"].isin({*pf.SIN_ACCIONES, pf.DIVISION}) | (tabla["pendiente"].eq(1) & tabla["acciones"].eq(0))
    tabla.loc[sin_acciones, ["acciones", "precio"]] = None
    tabla["operacion"] = [pf.descripcion(m) for m in ordenados]
    tabla["fecha"] = pd.to_datetime(tabla["fecha"], utc=True).dt.tz_convert(pf.LOCAL).dt.strftime("%d-%m-%Y %H:%M")
    tabla["gestionar"] = [[":material/edit: Editar", ":material/delete: Eliminar"] for _ in ordenados]
    detalles = st.toggle("Ver detalle de operaciones", key=f"movimientos_detalle_{cuenta}")
    columnas = ["ticker", "fecha", "operacion", "acciones", "importe_usd"]
    dinero = {"importe_usd": st.column_config.NumberColumn("Importe USD", format="dollar"),
              "precio": st.column_config.NumberColumn("Precio USD", format="dollar"),
              "comision": st.column_config.NumberColumn("Comisión USD", format="dollar")}
    tasas = pd.to_numeric(tabla["tipo_cambio"])
    if fx:
        tasas = tasas.fillna(fx)
    if tasas.notna().any():
        campos = ("importe", "precio", "comision") if detalles else ("importe",)
        for campo in campos:
            origen = "importe_usd" if campo == "importe" else campo
            tabla[f"{campo}_clp"] = (tabla[origen] * tasas).round()
            dinero[f"{campo}_clp"] = st.column_config.NumberColumn(f"{dinero[origen]['label'].replace('USD', 'CLP')}",
                                                                 format="localized")
        pesos_originales = pd.to_numeric(tabla["importe_origen"])
        tabla["importe_clp"] = pesos_originales.fillna(tabla["importe_clp"])
        columnas.append("importe_clp")
    if detalles:
        columnas.extend(["precio", "comision", "moneda", "tipo_cambio", "referencia"])
        if tasas.notna().any():
            columnas.extend(["precio_clp", "comision_clp"])
    if tabla["pendiente"].any() or detalles:
        columnas.append("estado")
    clave = f"gestionar_movimiento_{cuenta}"
    st.dataframe(
        tabla, hide_index=True, column_order=["gestionar", *columnas],
        column_config={**dinero, "ticker": st.column_config.TextColumn("Símbolo", pinned=True),
                       "fecha": "Fecha de ejecución", "operacion": "Tipo", "acciones": "Acciones", "estado": "Estado",
                       "gestionar": st.column_config.ButtonColumn("Acciones del historial", key=clave, pinned=True)},
        alt="Historial de operaciones, aportes y retiros con acciones para editar o eliminar",
    )
    clic = st.session_state.get(clave)
    if clic is not None and 0 <= clic.row < len(ordenados):
        movimiento = ordenados[clic.row]
        if clic.label.endswith("Editar"):
            _editar_movimiento(cuenta, movimiento)
        elif clic.label.endswith("Eliminar"):
            confirmar_eliminacion(cuenta, [movimiento])


@st.dialog("Eliminar del registro")
def confirmar_eliminacion(cuenta, movimientos, elegir_posicion=False):
    ticker = None
    if elegir_posicion:
        ticker = st.selectbox("Posición", sorted({m["ticker"] for m in movimientos if m["ticker"]}), index=None,
                              placeholder="Elige un símbolo")
        if ticker is None:
            return
        seleccionados = [m for m in movimientos if m["ticker"] == ticker]
        n = len(seleccionados)
        texto = f"Se eliminará 1 operación de **{ticker}**." if n == 1 else f"Se eliminarán {n} operaciones de **{ticker}**."
    else:
        seleccionados = movimientos
        m = seleccionados[0]
        fecha = datetime.fromisoformat(m["fecha"]).astimezone(pf.LOCAL)
        detalle = f" de {m['ticker']}" if m["ticker"] else ""
        texto = f"Se eliminará **{m['operacion']}{detalle}** del {fecha:%d-%m-%Y %H:%M}."
    st.markdown(texto)
    st.caption("El efectivo, las participaciones y los resultados se recalcularán a partir de las operaciones restantes.")
    cancelar, eliminar = st.columns(2)
    if cancelar.button("Cancelar", width="stretch"):
        st.rerun()
    if eliminar.button("Confirmar eliminación", type="primary", icon=":material/delete:", width="stretch"):
        try:
            pf.eliminar_movimientos(cuenta, seleccionados, ticker=ticker)
        except ERRORES as error:
            st.error(str(error))
        else:
            st.rerun()


@st.dialog("Editar operación", width="large")
def _editar_movimiento(cuenta, m):
    original = datetime.fromisoformat(m["fecha"]).astimezone(pf.LOCAL)
    a, b = st.columns(2)
    operacion = a.selectbox("Tipo", pf.OPERACIONES, index=pf.OPERACIONES.index(m["operacion"]))
    dividir = operacion == pf.DIVISION
    moneda = "USD" if dividir else b.selectbox("Moneda del importe", ("USD", "CLP"), index=int(m["moneda"] == "CLP"))
    with st.form(f"portfolio_editar_mov_{cuenta}_{m['id']}_{operacion}_{moneda}"):
        a, b, c = st.columns(3)
        fecha = a.date_input("Fecha", original.date())
        hora = b.time_input("Hora", original.time(), step=60)
        ticker = "" if operacion in pf.FLUJOS else c.text_input("Símbolo", m["ticker"])
        acciones, precio, comision = 0.0, 0.0, 0.0
        importe, cambio, referencia = None, None, m["referencia"]
        if dividir:
            acciones = st.number_input("Acciones que quedan por cada una que tenías", min_value=0.0, format="%.6f",
                                       value=m["acciones"] if m["operacion"] == pf.DIVISION else 2.0)
        elif operacion not in pf.SIN_ACCIONES:
            a, b, c = st.columns(3)
            acciones = a.number_input("Acciones", value=m["acciones"] or None, min_value=0.0, format="%.10f")
            precio = b.number_input("Precio USD por acción", value=m["precio"] or None, min_value=0.0, format="%.6f")
            comision = c.number_input("Comisión USD", value=m["comision"], min_value=0.0)
        if not dividir:
            a, b, c = st.columns(3)
            importe_previo = m["importe_origen"] if moneda == "CLP" else m["importe"]
            importe = a.number_input(f"Importe neto {moneda}", value=importe_previo, min_value=0.0)
            cambio = b.number_input("CLP por 1 USD", value=m["tipo_cambio"], min_value=0.01)
            referencia = c.text_input("Referencia del corredor", m["referencia"] or "")
        pendiente = st.checkbox("Mantener pendiente de completar", value=bool(m["pendiente"]))
        if st.form_submit_button("Guardar movimiento", type="primary"):
            try:
                if not precio and importe and acciones and operacion not in pf.SIN_ACCIONES:
                    equivalente = importe / cambio if moneda == "CLP" and cambio else importe
                    precio = (equivalente - comision if operacion == "Compra" else equivalente + comision) / acciones
                pf.registrar(operacion, ticker.strip().upper(), acciones, precio, comision, cuenta=cuenta,
                             fecha=datetime.combine(fecha, hora).isoformat(), importe=importe,
                             pendiente=pendiente, movimiento_id=m["id"], moneda=moneda, tipo_cambio=cambio,
                             referencia=referencia)
                st.rerun()
            except ERRORES as error:
                st.error(str(error))
