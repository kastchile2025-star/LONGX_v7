"""Panel de posiciones, efectivo y resultados del portafolio local."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time
from math import isfinite

import pandas as pd
import streamlit as st

import estrategia as es
import oportunidades as op
import panel_criterios as cr
import panel_portafolio_archivos as ar
import panel_portafolio_edicion as ed
import portafolio as pf
from datos_yahoo import yf


def _consultar_precios(tickers, intervalo):
    def consultar(ticker):
        try:
            activo = yf.Ticker(ticker)
            precios = activo.history(period="5d", interval=intervalo, auto_adjust=False, timeout=5, raise_errors=True)
            cierres = precios["Close"].dropna()
            if not cierres.empty:
                moneda = activo.history_metadata.get("currency")
                if moneda and moneda != "USD":
                    return ticker, (None, None, moneda)
                precio = float(cierres.iloc[-1])
                if moneda == "USD" and isfinite(precio) and precio > 0:
                    instante = cierres.index[-1]
                    fecha = instante.date()
                    if intervalo == "1m" and instante.tz is not None:
                        fecha = instante.tz_convert(pf.LOCAL).to_pydatetime()
                    return ticker, (precio, fecha, "USD")
        except Exception:
            pass  # Los llamadores conservan las últimas cotizaciones disponibles.
        return ticker, None

    with ThreadPoolExecutor(max_workers=5) as executor:
        return dict(executor.map(consultar, tickers))


@st.cache_data(ttl="15m", show_spinner=False)
def cotizaciones(tickers, cierre_local):
    return {t: dato or cierre_local.get(t, (None, None, None))
            for t, dato in _consultar_precios(tickers, "1d").items()}


@st.cache_data(ttl=55, max_entries=64, show_spinner=False)
def _cotizaciones_por_minuto(tickers):
    precios = _consultar_precios(tickers, "1m")
    return precios, datetime.now(pf.LOCAL)


@st.cache_data(ttl="6h", max_entries=16, show_spinner="Revisando divisiones de acciones…")
def _divisiones_yahoo(desde):
    """{ticker: [(día, razón)]} de las divisiones de cada ticker desde su primera operación. `desde`: ((ticker, día), …)."""
    def consultar(par):
        ticker, dia = par
        try:
            s = yf.Ticker(ticker).history(start=dia.isoformat(), interval="1d", auto_adjust=False, actions=True, timeout=5,
                                          raise_errors=True)["Stock Splits"]
            return ticker, [(f.date(), float(x)) for f, x in s[s > 0].items()]
        except Exception:
            return ticker, None   # sin respuesta no hay aviso; se vuelve a consultar al vencer la caché

    with ThreadPoolExecutor(max_workers=5) as executor:
        return {t: eventos for t, eventos in executor.map(consultar, desde) if eventos}


def _avisar_divisiones(cuenta, movimientos, posiciones, cfg):
    """Ofrece registrar las divisiones posteriores a tus compras: sin ellas, el valor sale con las acciones de antes."""
    primeras = {}
    for m in movimientos:
        if posiciones.get(m["ticker"], {}).get("acciones") and not m["pendiente"]:
            primeras.setdefault(m["ticker"], pf.dia_operacion(m))
    if not primeras:
        return
    omitidas = cfg.get("divisiones_omitidas") or []
    for d in pf.divisiones_sin_registrar(movimientos, _divisiones_yahoo(tuple(sorted(primeras.items()))), omitidas):
        nombre = pf.descripcion({"operacion": pf.DIVISION, "acciones": d["razon"]}).lower()
        with st.container(border=True):
            st.markdown(f"**{d['ticker']}: {nombre} el {d['dia']:%d-%m-%Y} sin registrar.** Tenías {d['acciones']:,.6g} "
                        f"acciones y quedarían {d['acciones'] * d['razon']:,.6g}. Mientras no la registres, su valor y su "
                        "resultado no son correctos. Compárala con lo que muestra tu corredor: si ya anotaste las acciones "
                        "ajustadas, o fue una escisión, elige «No corresponde».")
            with st.container(horizontal=True):
                clave = f"{cuenta}_{d['ticker']}_{d['dia']}"
                registrar = st.button("Registrar división", type="primary", key=f"division_si_{clave}")
                omitir = st.button("No corresponde", key=f"division_no_{clave}")
        try:
            if registrar:
                pf.registrar(pf.DIVISION, d["ticker"], d["razon"], 0, 0, cuenta=cuenta, fecha=d["dia"].isoformat())
                st.rerun()
            if omitir:
                pf.guardar_ajustes(cuenta, {"divisiones_omitidas": [*omitidas, f"{d['ticker']}:{d['dia']}"]})
                st.rerun()
        except ed.ERRORES as error:
            st.error(str(error))


@st.cache_data(show_spinner=False)
def _cierres_guardados(archivo, marca):
    cierres = pd.read_parquet(archivo)
    return {ticker: (float(serie.iloc[-1]), serie.index[-1].date(), "USD")
            for ticker in cierres if not (serie := cierres[ticker].dropna()).empty}


def _seleccion():
    cortes = es.cortes_locales()
    return [] if cortes.empty else es.elegir(cortes[cortes["fecha"].eq(cortes["fecha"].max())])["ticker"].tolist()


def _monto(n):
    return "—" if n is None else f"US${n:,.2f}"


def _pesos(n, fx):
    return n * fx if n is not None and fx else None


@st.dialog("Registrar operación", width="large")
def _operar(cuenta, posiciones, guardados):
    abiertas = [ticker for ticker, p in posiciones.items() if p["acciones"] > 0]
    operacion = st.segmented_control("Operación", pf.OPERACIONES, default="Compra",
                                    required=True, key=f"portafolio_operacion_{cuenta}")
    if operacion in pf.FLUJOS:
        ticker = ""
    elif operacion in ("Venta", pf.DIVISION):
        ticker = st.selectbox("Posición en cartera", abiertas, index=None, key="portafolio_venta")
    else:
        opcion = st.selectbox("Empresas del último corte", ["Otro símbolo", *_seleccion()], index=None,
                              placeholder="Elige una empresa o ingresa otro símbolo", key="portafolio_compra")
        ticker = (st.text_input("Símbolo bursátil en USD", placeholder="Por ejemplo, MSFT",
                                key="portafolio_otro").strip().upper() if opcion == "Otro símbolo" else opcion)
    if not ticker and operacion not in pf.FLUJOS:
        return
    if len(ticker) > 20 or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-=" for c in ticker):
        st.error("Ingresa un símbolo bursátil válido.")
        return
    if operacion == pf.DIVISION:
        with st.form(f"portafolio_division_{cuenta}_{ticker}"):
            a, b = st.columns(2)
            dia = a.date_input("Primer día con las acciones nuevas", datetime.now(pf.LOCAL).date())
            razon = b.number_input("Acciones que quedan por cada una que tenías", min_value=0.0, value=2.0, format="%.6f",
                                   help="2 en una división 2 por 1; 0,1 en una agrupación de 10 acciones en 1.")
            st.caption("Cambia la cantidad de acciones. El costo total y el efectivo quedan igual.")
            if st.form_submit_button("Registrar división", type="primary"):
                try:
                    pf.registrar(operacion, ticker, razon, 0, 0, cuenta=cuenta, fecha=dia.isoformat())
                    st.rerun()
                except ed.ERRORES as error:
                    st.error(str(error))
        return
    if operacion in pf.SIN_ACCIONES:
        moneda = st.segmented_control("Moneda del importe", ("USD", "CLP"), default="USD", required=True)
        with st.form(f"portafolio_importe_{cuenta}_{operacion}_{ticker}_{moneda}"):
            a, b, c = st.columns(3)
            dia = a.date_input("Fecha de ejecución", datetime.now(pf.LOCAL).date())
            hora = b.time_input("Hora de ejecución", value="now", step=60)
            importe = c.number_input(f"Importe neto {moneda}", min_value=0.0, value=None, step=1.0 if moneda == "CLP" else 0.01)
            cambio = st.number_input("CLP por 1 USD de la operación", min_value=0.01, value=None) if moneda == "CLP" else None
            referencia = st.text_input("Referencia del corredor", max_chars=120)
            if st.form_submit_button(f"Registrar {operacion.lower()}", type="primary"):
                try:
                    pf.registrar(operacion, ticker, 0, 0, 0, cuenta=cuenta, fecha=datetime.combine(dia, hora).isoformat(),
                                 importe=importe, moneda=moneda, tipo_cambio=cambio, referencia=referencia)
                    st.rerun()
                except ed.ERRORES as error:
                    st.error(str(error))
        return
    sugerido, fecha, moneda = cotizaciones((ticker,), {ticker: guardados.get(ticker, (None, None, None))})[ticker]
    if moneda and moneda != "USD":
        st.info(f"{ticker} cotiza en {moneda}. Este portafolio registra instrumentos en USD.")
        return
    if fecha:
        st.caption(f"{ticker} · Cotización de referencia del {fecha:%d-%m-%Y}. Usa el precio de tu operación.")
    else:
        st.caption("Ingresa el precio de la operación en USD. El valor de mercado quedará pendiente hasta recibir una cotización.")
    with st.form(f"portafolio_orden_{cuenta}_{operacion}_{ticker}"):
        q, u, c = st.columns(3)
        cantidad = q.number_input("Acciones", min_value=0.0, value=1.0, step=0.1, format="%.10f")
        precio = u.number_input("Precio por acción (USD)", min_value=0.0, value=sugerido, step=0.1, format="%.4f")
        comision = c.number_input("Comisión (USD)", min_value=0.0, value=0.0, step=0.1, format="%.2f")
        a, b, c = st.columns(3)
        dia = a.date_input("Fecha de ejecución", date.today())
        hora = b.time_input("Hora de ejecución", value="now", step=60)
        importe = c.number_input("Importe neto USD", min_value=0.0, value=None, step=0.01,
                                 help="Opcional. Usa el importe del comprobante si el precio por acción está redondeado.")
        if st.form_submit_button(f"Registrar {operacion.lower()}", type="primary"):
            try:
                if precio is None:
                    raise ValueError("Ingresa el precio de la operación.")
                pf.registrar(operacion, ticker, cantidad, precio, comision, cuenta=cuenta,
                             fecha=f"{dia.isoformat()}T{hora.isoformat()}", importe=importe)
                st.rerun()
            except ed.ERRORES as error:
                st.error(str(error))


def _metrica(contenedor, nombre, usd, fx, *, clp=None, delta=None):
    with contenedor.container(border=True):
        st.metric(nombre, _monto(usd), delta)
        equivalente = clp if clp is not None else _pesos(usd, fx)
        if equivalente is not None:
            st.caption(ed.clp(equivalente))


def _variacion(n):
    return f"{n:+.2f}%" if n is not None else None


def _informado(cfg, fx):
    fecha = date.fromisoformat(cfg["fecha"]).strftime("%d-%m-%Y") if cfg.get("fecha") else None
    referencia = f"Tipo de cambio ingresado · {ed.clp(fx)} por US$1" if fx else None
    datos = [dato for dato in (fecha, referencia) if dato]
    if datos:
        st.caption(" · ".join(datos))
    a, b, c, d = st.columns(4)
    _metrica(a, "Balance total", cfg.get("balance_usd"), fx, clp=cfg.get("balance_clp"))
    _metrica(b, "Resultado no realizado", cfg.get("abierto"), fx, delta=_variacion(cfg.get("abierto_pct")))
    _metrica(c, "Resultado realizado", cfg.get("realizado"), fx, delta=_variacion(cfg.get("realizado_pct")))
    _metrica(d, "Dividendos", cfg.get("dividendos"), fx)


def _valor_manual(ajuste, balance, cantidad=0.0):
    modo, valor = ajuste.get("modo"), ajuste.get("valor")
    if valor is None:
        return None
    if modo == "Precio por acción USD":
        return valor * cantidad if cantidad > 0 else None
    if modo == "Ponderación %" and balance:
        return balance * valor / 100
    return valor if modo == "Valor total USD" else None


def _rendimiento(inicial, efectivo, posiciones, precios, cfg, pendientes, movimientos, cuenta, mostrar_fichas, medir=None):
    fx = cfg.get("fx")
    base_ponderacion = cfg.get("balance_usd") or inicial
    efectivo_manual = _valor_manual(cfg.get("posicion:Efectivo", {}), base_ponderacion)
    origen_efectivo = None
    if efectivo_manual is not None:
        efectivo = efectivo_manual
        origen_efectivo = "Efectivo: valor fijo de Ajustes → Ponderación, valor y colores. No cambia con las operaciones."
    elif cfg.get("efectivo") is not None:
        momento = cfg.get("efectivo_momento")
        origen_efectivo = (f"Efectivo: {_monto(cfg['efectivo'])} informados al {momento:%d-%m-%Y %H:%M}, más las operaciones "
                           "posteriores." if momento else
                           f"Efectivo: {_monto(cfg['efectivo'])} informados sin fecha. No incluye operaciones nuevas: guarda "
                           "de nuevo el saldo en Ajustes para que las sume o las reste.")
    filas = []
    for ticker, p in posiciones.items():
        precio, fecha, _ = precios.get(ticker, (None, None, None))
        cantidad = p["acciones"]
        valor = cantidad * precio if precio is not None else (0.0 if cantidad == 0 and ticker not in pendientes else None)
        ajuste = cfg.get(f"posicion:{ticker}", {})
        manual = _valor_manual(ajuste, base_ponderacion, cantidad)
        if manual is not None:
            valor, fecha = manual, None
            precio = valor / cantidad if cantidad and ticker not in pendientes else None
        abierto = valor - p["costo"] if valor is not None and ticker not in pendientes else None
        estado = "Movimientos pendientes" if ticker in pendientes else "Registrada"
        if manual is not None:
            estado += " · Valor manual"
        elif valor is None:
            estado += " · Sin cotización"
        hora = fecha.strftime("%H:%M") if isinstance(fecha, datetime) else None
        filas.append(dict(ticker=ticker, **p, precio=precio, fecha=fecha.date() if hora else fecha, hora=hora,
                          valor=valor, abierto=abierto, estado=estado,
                          resultado=abierto + p["realizado"] + p["dividendos"] if abierto is not None else None))
    realizadas = sum(p["realizado"] for p in posiciones.values())
    patrimonio = None
    if efectivo is not None and not pendientes and all(f["valor"] is not None for f in filas):
        patrimonio = efectivo + sum(f["valor"] for f in filas)
    aportes = pf.aportes_netos(movimientos)
    resultado = patrimonio - inicial - aportes if patrimonio is not None and inicial is not None else None
    valores = {f["ticker"]: f["valor"] for f in filas if f["valor"] and f["valor"] > 0}
    suma_posiciones = sum(valores.values()) if valores else None
    if efectivo is not None and efectivo > pf.EPS:
        valores["Efectivo"] = efectivo
    base = sum(valores.values())
    a, b, c, d = st.columns(4)
    if patrimonio is not None:
        _metrica(a, "Patrimonio", patrimonio, fx)
    else:
        _metrica(a, "Posiciones valorizadas", suma_posiciones, fx)
    _metrica(b, "Efectivo disponible", efectivo, fx)
    if resultado is None and all(cfg.get(k) is not None for k in ("abierto", "realizado", "dividendos")):
        informado = cfg["abierto"] + cfg["realizado"] + cfg["dividendos"]
        _metrica(c, "Resultado con dividendos informados", informado, fx)
    else:
        _metrica(c, "Ganancia o pérdida total", resultado, fx,
                 delta=f"{resultado / inicial:+.2%} sobre el saldo inicial"
                 if inicial and resultado is not None and not any(m["operacion"] in pf.FLUJOS for m in movimientos) else None)
    _metrica(d, "Resultado realizado", realizadas if not pendientes else None, fx)
    if origen_efectivo:
        st.caption(origen_efectivo.replace("$", r"\$"))
    if pendientes:
        faltan = ", ".join(sorted(t or "efectivo" for t in pendientes))
        st.info(f"Hay movimientos por completar en {faltan}. "
                "Su valoración automática cubre las acciones registradas y los resultados incompletos se dejan en blanco.")
    if base:
        _distribucion(valores, cfg, posiciones, fx, base)
    _conciliacion(cfg, inicial, movimientos, filas, patrimonio)
    if not filas:
        st.caption("Registra una compra en Operaciones para agregar una posición.")
        return
    st.subheader("Posiciones", anchor=False)
    detalles = st.toggle("Ver detalle de posiciones", key="portafolio_detalle")
    tabla = pd.DataFrame(filas)
    tabla["rentabilidad"] = pd.to_numeric(tabla["abierto"]) / tabla["costo"].where(tabla["costo"].gt(0))
    tabla["ponderacion"] = pd.to_numeric(tabla["valor"]) / base if base else None
    tabla.loc[tabla["ticker"].isin(pendientes), "realizado"] = None
    tabla["fecha"] = pd.to_datetime(tabla["fecha"])
    dinero = {}
    orden = ["ticker", "acciones", "ponderacion"]
    criterios, margen = medir({f["ticker"]: f["precio"] for f in filas if f["acciones"] > 0}) if medir else ({}, None)
    if criterios:
        for columna, campo in (("criterios", "texto"), ("falla", "falla"), ("margen", "margen")):
            tabla[columna] = [criterios.get(t, {}).get(campo) for t in tabla["ticker"]]
        tabla["margen"] = pd.to_numeric(tabla["margen"])
        orden.insert(1, "criterios")
    campos = {"valor": "Valor", "resultado": "Resultado"}
    if detalles:
        campos.update({"costo": "Costo", "precio": "Precio por acción", "abierto": "Resultado abierto",
                       "realizado": "Resultado realizado", "dividendos": "Dividendos"})
    for campo, nombre in campos.items():
        pesos = f"{campo}_clp"
        dinero[campo] = st.column_config.NumberColumn(f"{nombre} USD", format="dollar")
        orden.append(campo)
        if fx:
            tabla[pesos] = (pd.to_numeric(tabla[campo]) * fx).round()
            dinero[pesos] = st.column_config.NumberColumn(f"{nombre} CLP", format="localized")
            orden.append(pesos)
    if detalles:
        orden.extend(("rentabilidad", "fecha", "hora"))
        if criterios:
            orden[2:2] = ["falla", "margen"]
    if detalles or tabla["estado"].ne("Registrada").any():
        orden.append("estado")
    clave = f"portafolio_ficha_{cuenta}"
    if mostrar_fichas:
        tabla["ficha"] = ":material/analytics: Abrir"
        orden.insert(0, "ficha")
        dinero["ficha"] = st.column_config.ButtonColumn("Ficha", pinned=True, width=94, key=clave,
                                                       help="Ver el resumen de la empresa y tu posición.")
    st.dataframe(tabla, hide_index=True, height="content", placeholder="—",
                 column_order=orden, column_config={**dinero,
                                "ticker": st.column_config.TextColumn("Símbolo", pinned=True), "acciones": "Acciones",
                                "criterios": st.column_config.TextColumn("Criterios Buffett", help=cr.AYUDA),
                                "falla": st.column_config.TextColumn("Pruebas que no pasa", width="large"),
                                "margen": st.column_config.NumberColumn(
                                    "Margen de seguridad", format="percent",
                                    help="1 − precio / valor calculado por acción. Negativo: cotiza sobre ese valor."),
                                "estado": "Estado", "ponderacion": st.column_config.NumberColumn("Ponderación", format="percent"),
                                "fecha": st.column_config.DateColumn("Fecha de cotización", format="DD-MM-YYYY"),
                                "hora": "Hora de cotización (Chile)",
                                "rentabilidad": st.column_config.NumberColumn("Variación abierta", format="percent")},
                 alt="Valor, ponderación y resultado de las posiciones")
    if criterios:
        st.caption(cr.resumen(criterios, margen))
    clic = st.session_state.get(clave) if mostrar_fichas else None
    if clic is not None and 0 <= clic.row < len(filas):
        fila = filas[clic.row]
        ticker = fila["ticker"]
        ponderacion = fila["valor"] / base if base and fila["valor"] is not None else None
        st.session_state["portafolio_abrir_ficha"] = dict(cuenta=cuenta, ticker=ticker, fx=fx, valor=fila["valor"],
                                                        ponderacion=ponderacion,
                                                        cotizacion=precios.get(ticker, (None, None, None)))
        st.rerun()


def _conciliacion(cfg, inicial, movimientos, filas, patrimonio):
    fx = cfg.get("fx")
    campos = ("balance_usd", "balance_clp", "dividendos", "realizado", "efectivo", "abierto")
    if all(cfg.get(c) is None for c in campos):
        return
    fecha = date.fromisoformat(cfg["fecha"]) if cfg.get("fecha") else None
    corte = [m for m in movimientos if fecha is None or pf.dia_operacion(m) <= fecha]
    calculado, posiciones = pf.calcular(inicial, corte)
    hay_pendientes = any(m["pendiente"] for m in corte)
    efectivo = calculado if inicial is not None and not hay_pendientes else None
    momento = cfg.get("efectivo_momento")
    if efectivo is not None and momento is not None:   # se compara con el registro a la misma hora del saldo informado
        efectivo = pf.calcular(inicial, [m for m in corte if datetime.fromisoformat(m["fecha"]) <= momento])[0]
    fechadas = sum(f["acciones"] > 0 and f["fecha"] == fecha for f in filas)
    abiertas = sum(f["acciones"] > 0 for f in filas)
    valor_comparable = fecha == datetime.now(pf.LOCAL).date() and abiertas == fechadas and not hay_pendientes
    balance_usd = cfg.get("balance_usd")
    saldo_clp = cfg.get("balance_clp")
    if balance_usd is None and saldo_clp is not None and fx:
        balance_usd = saldo_clp / fx
    comparables = [
        ("Dividendos", cfg.get("dividendos"), sum(p["dividendos"] for p in posiciones.values())),
        ("Resultado realizado", cfg.get("realizado"), sum(p["realizado"] for p in posiciones.values())),
        ("Efectivo", cfg.get("efectivo"), efectivo),
        ("Patrimonio", balance_usd, patrimonio if valor_comparable else None),
        ("Resultado abierto", cfg.get("abierto"), sum(f["abierto"] or 0.0 for f in filas) if valor_comparable else None),
    ]
    tabla = []
    for titulo, informado, registrado in comparables:
        if informado is None and titulo != "Efectivo":
            continue
        diferencia = informado - registrado if informado is not None and registrado is not None else None
        en_pesos = _pesos(diferencia, fx)
        if titulo == "Patrimonio" and saldo_clp is not None and registrado is not None and fx:
            en_pesos = saldo_clp - registrado * fx
        tabla.append({"concepto": titulo, "informado": informado, "registro": registrado, "diferencia": diferencia,
                      "pesos": en_pesos})
    diferencias = sum(f["diferencia"] is not None and abs(f["diferencia"]) >= 0.005 for f in tabla)
    etiqueta = "Conciliación con el corredor"
    if diferencias:
        etiqueta += f" · Diferencias en {diferencias} {'concepto' if diferencias == 1 else 'conceptos'}"
    with st.expander(etiqueta):
        _informado(cfg, fx)
        st.dataframe(pd.DataFrame(tabla), hide_index=True, placeholder="—",
                     column_config={"concepto": "Concepto",
                                    "informado": st.column_config.NumberColumn("Corredor USD", format="dollar"),
                                    "registro": st.column_config.NumberColumn("Registro USD", format="dollar"),
                                    "diferencia": st.column_config.NumberColumn("Diferencia USD", format="dollar"),
                                    "pesos": st.column_config.NumberColumn("Diferencia CLP estimada", format="%.0f")},
                     alt="Diferencias entre el estado de cuenta y los movimientos registrados")
        st.caption("La diferencia se calcula como saldo informado menos saldo registrado.")
        if not valor_comparable and (balance_usd is not None or cfg.get("balance_clp") is not None):
            st.caption("El patrimonio se coteja cuando el estado de cuenta y las cotizaciones corresponden a la misma fecha.")
        if efectivo is None:
            st.caption("El efectivo del registro necesita saldo inicial, incluso cero si partiste con un aporte, y movimientos completos.")
        if hay_pendientes:
            st.caption("Los totales del registro se basan en los movimientos confirmados hasta el corte.")


def _distribucion(valores, cfg, posiciones, fx, base):
    st.subheader("Distribución del portafolio", anchor=False)
    moneda = st.segmented_control("Moneda del gráfico", ["USD", "CLP"], default="USD",
                                 required=True, key="portafolio_moneda") if fx else "USD"

    def montos(valor):
        usd, clp = _monto(valor), ed.clp(_pesos(valor, fx))
        if moneda == "CLP":
            return clp, usd
        return usd, clp if fx else ""

    total, secundario = montos(base)
    datos = []
    for ticker, valor in valores.items():
        ajuste = cfg.get(f"posicion:{ticker}", {})
        tono = ajuste.get("color") or ed.color(ticker, posiciones)
        detalle = "<br/>".join(texto for texto in montos(valor) if texto)
        datos.append({"name": ticker, "value": valor * fx if moneda == "CLP" else valor,
                      "tooltip": {"formatter": f"{{b}} · {{d}}%<br/>{detalle}"},
                      "itemStyle": {"color": tono, "borderWidth": 2}})
    st.echarts_chart({"tooltip": {"trigger": "item"},
                      "title": {"text": total, "subtext": secundario, "left": "center", "top": "38%",
                                "itemGap": 4, "textStyle": {"fontSize": 19}, "subtextStyle": {"fontSize": 13}},
                      "legend": {"type": "scroll", "bottom": 0},
                      "series": [{"type": "pie", "radius": ["49%", "76%"], "center": ["50%", "45%"],
                                  "selectedMode": "single", "data": datos, "percentPrecision": 2,
                                  "label": {"show": False}}]},
                     height=345, key="portafolio_torta",
                     alt=f"Distribución de las posiciones y el efectivo registrados por un total de {total}")


def _clave_cotizacion(dato):
    fecha = dato[1]
    return (fecha.date(), fecha.time()) if isinstance(fecha, datetime) else (fecha or date.min, time.min)


def _precio_mas_reciente(anterior, nuevo):
    if nuevo is None:
        return anterior
    if (anterior is None or nuevo[2] not in (None, "USD") or
            (nuevo[0] is not None and _clave_cotizacion(nuevo) >= _clave_cotizacion(anterior))):
        return nuevo
    return anterior


@st.fragment(run_every=60)
def _valorar_portafolio(inicial, efectivo, posiciones, cfg, pendientes, guardados, movimientos, cuenta, mostrar_fichas, medir=None):
    abiertas = tuple(t for t, p in posiciones.items() if p["acciones"] > 0)
    precios = {}
    if abiertas:
        nuevas, consulta = _cotizaciones_por_minuto(abiertas)
        recientes = st.session_state.get("portafolio_precios_recientes", {})
        for ticker in abiertas:
            anterior = _precio_mas_reciente(guardados.get(ticker), recientes.get(ticker))
            dato = _precio_mas_reciente(anterior, nuevas.get(ticker))
            if dato is not None:
                precios[ticker] = dato
        sin_precio = tuple(t for t in abiertas if t not in precios or
                           (precios[t][0] is not None and not isinstance(precios[t][1], datetime)))
        if sin_precio:
            for ticker, dato in cotizaciones(sin_precio, {t: guardados[t] for t in sin_precio if t in guardados}).items():
                precios[ticker] = _precio_mas_reciente(precios.get(ticker), dato)
        recientes.update(precios)
        st.session_state["portafolio_precios_recientes"] = recientes
        horas = [fecha for _, fecha, _ in precios.values() if isinstance(fecha, datetime)]
        detalle = f"Último dato intradía {max(horas):%d-%m-%Y %H:%M} (Chile)" if horas else "Sin datos intradía disponibles"
        st.caption(f"Actualización automática cada minuto · Consulta {consulta:%H:%M:%S} · {detalle}")
    _rendimiento(inicial, efectivo, posiciones, precios, cfg, pendientes, movimientos, cuenta, mostrar_fichas, medir)


def seccion(abrir_ficha=None, medir=None):
    """`medir({ticker: precio})` devuelve (resultado de panel_criterios.medir, margen exigido)."""
    st.subheader("Portafolio", anchor=False)
    cuentas = {"informada": "Cartera informada", "original": "Portafolio original"}
    selector, menu = st.columns(2)
    cuenta = selector.segmented_control("Cartera", list(cuentas), format_func=cuentas.__getitem__,
                                       default="informada" if pf.ARCHIVO_CARTERA.is_file() else "original",
                                       required=True, key="portafolio_cuenta")
    vista = menu.segmented_control("Vista", ["Resumen", "Operaciones", "Ajustes"], default="Resumen",
                                  required=True, key="portafolio_vista")
    inicial, movimientos = pf.leer(cuenta)
    cfg = pf.ajustes(cuenta)
    otra_cuenta, otro_archivo = ("informada", pf.ARCHIVO_CARTERA) if cuenta == "original" else ("original", pf.ARCHIVO)
    fx_referencia = pf.ajustes(otra_cuenta).get("fx") if otro_archivo.is_file() and (vista == "Ajustes" or not cfg.get("fx")) else None
    fx = cfg.get("fx") or fx_referencia
    posiciones = pf.calcular(inicial, movimientos)[1]
    pendientes = {m["ticker"] for m in movimientos if m["pendiente"]}
    efectivo, momento = pf.efectivo_actual(inicial, movimientos, cfg)
    for ticker in sorted(pendientes - posiciones.keys() - {""}):
        posiciones[ticker] = dict(acciones=0.0, costo=0.0, realizado=0.0, dividendos=0.0)
    if vista == "Ajustes":
        ed.editar_ajustes(cuenta, inicial, cfg, fx_referencia)
        ed.editar_valoracion(cuenta, posiciones, cfg, cfg.get("balance_usd") or inicial)
        return
    archivo = op.CARPETA / "cierres.parquet"
    guardados = _cierres_guardados(archivo, archivo.stat().st_mtime) if archivo.is_file() else {}
    if vista == "Operaciones":
        aviso = st.session_state.pop("portafolio_aviso", None)
        if aviso:
            st.success(aviso)
        with st.container(horizontal=True):
            registrar = st.button("Registrar operación", type="primary", icon=":material/add:")
            importar = st.button("Importar CSV", icon=":material/upload_file:")
            respaldo = st.button("Respaldo y exportación", icon=":material/save:")
            eliminar = st.button("Eliminar posición", icon=":material/delete:", disabled=not any(m["ticker"] for m in movimientos))
            deshacer = st.button("Deshacer eliminación", icon=":material/undo:") if cfg.get("ultima_eliminacion") else False
        if registrar:
            _operar(cuenta, posiciones, guardados)
        elif importar:
            ar.importar(cuenta)
        elif respaldo:
            st.session_state.pop(f"vista_previa_respaldo_{cuenta}", None)
            ar.archivos(cuenta, movimientos)
        elif eliminar:
            ed.confirmar_eliminacion(cuenta, movimientos, elegir_posicion=True)
        elif deshacer:
            try:
                pf.deshacer_eliminacion(cuenta, cfg["ultima_eliminacion"])
                st.session_state["portafolio_aviso"] = "Eliminación deshecha"
                st.rerun()
            except ed.ERRORES as error:
                st.error(str(error))
        ed.historial(cuenta, movimientos, fx)
        return
    _avisar_divisiones(cuenta, movimientos, posiciones, cfg)
    _valorar_portafolio(inicial, efectivo, posiciones, {**cfg, "fx": fx, "efectivo_momento": momento}, pendientes, guardados, movimientos,
                        cuenta, abrir_ficha is not None, medir)
    solicitud = st.session_state.pop("portafolio_abrir_ficha", None)
    if abrir_ficha is not None and solicitud and solicitud["cuenta"] == cuenta:
        abrir_ficha(solicitud["ticker"], solicitud)
