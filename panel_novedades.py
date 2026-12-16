"""La sección Novedades: qué cambió en las empresas, el último trimestre de las propias y la revisión diaria."""
import datetime as dt
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd
import streamlit as st

import actualizacion as ac
import novedades as nv
import oportunidades as op
import tarea_windows as tw

PROPIAS, OPORTUNIDADES, TODAS = "Mis empresas", "Oportunidades", "Todas"
POR_PAGINA = 30
COLOR = {nv.ALTA: "red", nv.MEDIA: "orange", nv.BAJA: "gray"}
ICONO = {"Informe": ":material/description:", "Buffett y Graham": ":material/rule:", "Oportunidades": ":material/savings:",
         "Hecho relevante": ":material/campaign:", "Precio": ":material/show_chart:", "Bolsa": ":material/account_balance:",
         "Noticia": ":material/newspaper:"}
DIAS_SEMANA = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")


def _md(texto):
    """El texto viene de empresas y medios: se muestra tal cual, sin que sus símbolos cambien el formato."""
    for c in "\\`*_[]<>#~$:":
        texto = texto.replace(c, "\\" + c)
    return texto


def _dia(fecha):
    return f"{DIAS_SEMANA[fecha.weekday()].capitalize()} {fecha.day} de {MESES[fecha.month - 1]}"


def _marca():
    return nv.ARCHIVO.stat().st_mtime_ns if nv.ARCHIVO.is_file() else 0


@st.cache_data(max_entries=8, show_spinner=False)
def _leer(dias, marca):
    return nv.leer(dias)


@st.cache_data(max_entries=1, show_spinner=False)
def _foto(marca):
    return pd.read_parquet(ac.FOTO)


@st.cache_data(ttl="10m", max_entries=1, show_spinner=False)
def _proxima():
    return tw.proxima()


# ------------------------------------------------------------------------------
# La revisión
# ------------------------------------------------------------------------------
def _revisar_ahora():
    """Parte en un proceso aparte: sigue aunque cambies de página o cierres el navegador."""
    subprocess.Popen([sys.executable, "actualizacion.py", "--sin-aviso"], cwd=Path(ac.__file__).parent, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    for _ in range(40):
        if ac.en_curso():
            return
        time.sleep(0.5)


@st.fragment(run_every=2)
def _siguiendo():
    if not ac.en_curso():
        st.rerun()
    a = ac.avance()
    st.progress(a["parte"], text=a["texto"])
    st.caption("Puedes seguir usando LongX: la revisión sigue aunque cambies de página.")


def _estado():
    if ac.en_curso():
        _siguiendo()
        return
    resumen, falla, proxima = nv.estado("resumen"), nv.estado("falla"), _proxima()
    c = st.container(horizontal=True, vertical_alignment="center")
    if resumen:
        termino = dt.datetime.fromisoformat(resumen["termino"])
        partes = [f"Última revisión: {termino:%d-%m-%Y a las %H:%M}"]
        if resumen["sec_hasta"]:
            partes.append(f"documentos de la SEC hasta el {pd.Timestamp(resumen['sec_hasta']):%d-%m-%Y}")
        partes.append(f"cierres al {pd.Timestamp(resumen['cierre']):%d-%m-%Y}")
    else:
        partes = ["Todavía no se hace la primera revisión: tarda entre 5 y 10 minutos"]
    if proxima:
        partes.append(f"próxima: {dt.datetime.fromisoformat(proxima):%d-%m-%Y a las %H:%M}")
    c.caption(" · ".join(partes) + ".")
    c.button("Revisar ahora", icon=":material/refresh:", key="nv_revisar", on_click=_revisar_ahora,
             help="Busca documentos nuevos en la SEC, precios y noticias. Un día normal tarda unos minutos.")
    if falla:
        st.warning(f"La revisión del {dt.datetime.fromisoformat(falla['fecha']):%d-%m-%Y a las %H:%M} no terminó: "
                   f"{_md(falla['motivo'])}. Se conservan los datos anteriores.", icon=":material/cloud_off:")
    elif resumen and resumen["avisos"]:
        with st.expander(f"{len(resumen['avisos'])} aviso{'s' * (len(resumen['avisos']) > 1)} de la última revisión"):
            st.markdown("\n".join(f"- {_md(x)}" for x in resumen["avisos"]))
    if not proxima and sys.platform == "win32":
        st.info("La revisión diaria no está programada en este equipo. Actívala en «Cómo funciona».", icon=":material/schedule:")


# ------------------------------------------------------------------------------
# Lista
# ------------------------------------------------------------------------------
def _renglon(x, propias, con_ficha=True):
    with st.container(border=True, gap="xxsmall"):
        arriba = st.container(horizontal=True, vertical_alignment="center", gap="small")
        if x.tipo != "Noticia":
            arriba.badge(nv.IMPORTANCIA[x.importancia], color=COLOR[x.importancia], help="Importancia")
        origen = f" · {propias[x.ticker]}" if x.ticker in propias else ""
        arriba.markdown(f"{ICONO[x.tipo]} **{_md(x.empresa)} ({x.ticker})** — {_md(x.titulo)}")
        if con_ficha:
            arriba.space("stretch")
            if arriba.button("Ficha", key=f"nv_ficha_{x.id}", type="tertiary", icon=":material/analytics:"):
                st.session_state["nv_abrir"] = x.ticker
        pie = _md(x.detalle)
        if x.enlace.startswith("https://"):
            pie += (" " if pie else "") + f"[{'Leer la noticia' if x.tipo == 'Noticia' else 'Ver el documento en la SEC'}]({x.enlace})"
        st.caption(pie + origen if pie else origen.removeprefix(" · "))


def _lista(t, propias, clave):
    """Novedades por día, de a POR_PAGINA."""
    if t.empty:
        st.info("No hay novedades con estos filtros.", icon=":material/check_circle:")
        return
    paginas = -(-len(t) // POR_PAGINA)
    pagina = st.pagination(paginas, key=f"nv_pagina_{clave}") if paginas > 1 else 1
    for fecha, dia in t.iloc[(pagina - 1) * POR_PAGINA:pagina * POR_PAGINA].groupby("fecha", sort=False):
        st.markdown(f"**{_dia(fecha)}**")
        for x in dia.itertuples():
            _renglon(x, propias)


def _elegir(propias, clave, con_periodo=True):
    """(tickers o None si son todas, días, fila de controles)."""
    c = st.container(horizontal=True, vertical_alignment="bottom")
    quien = c.segmented_control("Empresas", [PROPIAS, OPORTUNIDADES, TODAS], default=PROPIAS if propias else TODAS, required=True,
                                key=f"nv_quien_{clave}", help="Mis empresas son las de tu portafolio y tu lista.")
    dias = c.segmented_control("Periodo", [7, 30, 90], default=7, required=True, format_func=lambda d: f"{d} días",
                               key=f"nv_dias_{clave}") if con_periodo else None
    if quien == PROPIAS:
        return set(propias), dias, c
    if quien == OPORTUNIDADES:
        foto = _foto(ac.FOTO.stat().st_mtime_ns) if ac.FOTO.is_file() else pd.DataFrame()
        return {f["ticker"] for f in foto.to_dict("records") if ac.es_oportunidad(f)}, dias, c
    return None, dias, c


def _cambios(propias):
    tickers, dias, c = _elegir(propias, "cambios")
    tipos = c.multiselect("Tipo", [t for t in nv.TIPOS if t != "Noticia"], key="nv_tipos", placeholder="Todos los tipos",
                          help=". ".join(f"{k}: {v}" for k, v in nv.TIPOS.items() if k != "Noticia") + ".")
    importantes = c.toggle("Solo importantes", key="nv_importantes")
    t = _leer(dias, _marca())
    t = t[t["tipo"] != "Noticia"]
    if tickers is not None:
        t = t[t["ticker"].isin(tickers)]
    with st.grid(4):
        st.metric("Novedades", len(t), border=True)
        st.metric("Importantes", int((t["importancia"] == nv.ALTA).sum()), border=True)
        st.metric("Informes presentados", int((t["tipo"] == "Informe").sum()), border=True)
        st.metric("Cambios en Oportunidades", int((t["tipo"] == "Oportunidades").sum()), border=True)
    if tipos:
        t = t[t["tipo"].isin(tipos)]
    if importantes:
        t = t[t["importancia"] == nv.ALTA]
    _lista(t, propias, "cambios")


def _noticias(propias):
    st.caption("Prensa de los últimos días sobre tu portafolio, tu lista y las oportunidades. Son titulares de otros medios: LongX no "
               "los verifica.")
    tickers, dias, _ = _elegir(propias, "noticias")
    t = _leer(dias, _marca())
    t = t[t["tipo"] == "Noticia"]
    _lista(t if tickers is None else t[t["ticker"].isin(tickers)], propias, "noticias")


# ------------------------------------------------------------------------------
# Trimestres
# ------------------------------------------------------------------------------
def tabla_trimestres(foto, trimestres, tickers=None):
    """Último trimestre de cada empresa frente al mismo del año anterior, con sus alertas."""
    f = foto if tickers is None else foto[foto["ticker"].isin(tickers)]
    filas = []
    for e in f.itertuples():
        if e.cik not in trimestres.index:
            continue
        t = trimestres.loc[e.cik]
        senales = nv.alertas(t, bool(e.financiera))
        filas.append({"empresa": e.empresa, "ticker": e.ticker, "cierre": pd.Timestamp(t["cierre"]),
                      "alerta": ", ".join(senales) or "Sin alertas", "alertas": len(senales),
                      **{c: t[c] / 1e6 if pd.notna(t[c]) else None for c in ("ingresos", "utilidad", "deuda")},
                      **{f"{c}_cambio": nv.cambio(t[c], t[f"{c}_antes"]) if pd.notna(t[c]) and t[c] >= 0 else None
                         for c in ("ingresos", "utilidad", "deuda")}})
    columnas = ["empresa", "ticker", "cierre", "alerta", "alertas", "ingresos", "ingresos_cambio", "utilidad", "utilidad_cambio",
                "deuda", "deuda_cambio"]
    return pd.DataFrame(filas, columns=columnas).sort_values(["alertas", "empresa"], ascending=[False, True], ignore_index=True)


def _trimestres(propias):
    st.caption("Alerta temprana: las pruebas de Buffett y Graham usan informes anuales, así que un mal trimestre no las mueve. Aquí se "
               "compara el último trimestre informado con el mismo del año anterior. El cuarto trimestre no tiene informe propio: "
               "después del informe anual sigue apareciendo el tercero.")
    tickers, _, _ = _elegir(propias, "trimestres", con_periodo=False)
    if not ac.FOTO.is_file():
        st.info("Aparecerán después de la primera revisión.", icon=":material/schedule:")
        return
    t = tabla_trimestres(_foto(ac.FOTO.stat().st_mtime_ns), nv.trimestres(), tickers)
    if t.empty:
        st.info("Todavía no hay trimestres guardados de estas empresas. Los fondos y las empresas extranjeras no los presentan a la "
                "SEC en este formato.", icon=":material/info:")
        return
    monto = {c: st.column_config.NumberColumn(n, format="localized", help="Millones de dólares.") for c, n in
             (("ingresos", "Ventas, US$ M"), ("utilidad", "Utilidad neta, US$ M"), ("deuda", "Deuda, US$ M"))}
    cambios = {f"{c}_cambio": st.column_config.NumberColumn(n, format="percent", help="Frente al mismo trimestre del año anterior. Vacío "
                                                            "si falta un dato o si hubo pérdida en uno de los dos.")
               for c, n in (("ingresos", "Cambio ventas"), ("utilidad", "Cambio utilidad"), ("deuda", "Cambio deuda"))}
    cifras = {c: t[c].astype(float).round(2 if c.endswith("_cambio") else 0) for c in (*monto, *cambios)}
    st.dataframe(t.assign(**cifras), hide_index=True, height="content" if len(t) <= 15 else 560, placeholder="—",
                 column_order=["empresa", "ticker", "cierre", "alerta", "ingresos", "ingresos_cambio", "utilidad", "utilidad_cambio",
                               "deuda", "deuda_cambio"],
                 column_config={"empresa": st.column_config.TextColumn("Empresa", pinned=True), "ticker": "Ticker",
                                "cierre": st.column_config.DateColumn("Trimestre al", format="DD-MM-YYYY"),
                                "alerta": st.column_config.TextColumn("Alerta", width="medium"), **monto, **cambios},
                 alt=f"Último trimestre de {len(t)} empresas")
    st.caption(f"Hay alerta si las ventas bajan {-nv.CAIDA_VENTAS:.0%} o más, la utilidad baja {-nv.CAIDA_UTILIDAD:.0%} o más o pasa a "
               f"pérdida, o la deuda de largo plazo sube {nv.ALZA_DEUDA:.0%} o más y ese aumento pesa al menos {nv.DEUDA_RELEVANTE:.0%} de "
               "las ventas de un año. Son umbrales de LongX, no de Buffett ni de Graham. "
               "Un trimestre puede venir distorsionado por la temporada o por un hecho puntual.".replace("%", " %"))


# ------------------------------------------------------------------------------
# Programación y explicación
# ------------------------------------------------------------------------------
def _programar():
    try:
        tw.programar(f"{st.session_state['nv_hora']:%H:%M}")
        st.session_state["nv_aviso"] = "Revisión diaria programada."
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        st.session_state["nv_aviso"] = f"No se pudo programar: {error}"
    _proxima.clear()


def _cancelar():
    try:
        tw.quitar()
        st.session_state["nv_aviso"] = "Revisión diaria desactivada."
    except (OSError, subprocess.SubprocessError) as error:
        st.session_state["nv_aviso"] = f"No se pudo desactivar: {error}"
    _proxima.clear()


def _como_funciona():
    if sys.platform == "win32":
        st.markdown("**Revisión diaria en este equipo**")
        proxima = _proxima()
        c = st.container(horizontal=True, vertical_alignment="bottom")
        c.time_input("Hora", dt.datetime.fromisoformat(proxima).time() if proxima else dt.time(8, 0), key="nv_hora", width=140)
        c.button("Cambiar la hora" if proxima else "Programar", key="nv_programar", on_click=_programar,
                 type="secondary" if proxima else "primary", icon=":material/schedule:")
        if proxima:
            c.button("Desactivar", key="nv_desactivar", on_click=_cancelar, icon=":material/event_busy:")
        if aviso := st.session_state.pop("nv_aviso", None):
            st.caption(_md(aviso))
        st.caption("Es una tarea de Windows de tu usuario. Corre aunque LongX esté cerrado, con tu sesión iniciada. Si a esa hora el "
                   "equipo estaba apagado, corre cuando lo enciendas.")
    st.markdown(
        "**Qué revisa**\n"
        "- **Informes nuevos:** pregunta a la SEC quién presentó algo y actualiza los estados financieros y balances solo de esas "
        "empresas. Después vuelve a medir a todas y compara con la revisión anterior.\n"
        "- **Hechos relevantes:** los comunicados 8-K de todas las empresas y los avisos de que un informe viene atrasado.\n"
        "- **Precios:** cierres, splits y valor de mercado. En tus empresas avisa si la acción se mueve "
        f"{ac.MOVIMIENTO:.0%} o más en un día, o si llega al precio objetivo de tu lista.\n".replace("%", " %") +
        "- **Índices y empresas nuevas:** quién entra y sale del S&P 500, 400 y 600, y las que salen a la bolsa.\n"
        "- **Noticias:** solo de tu portafolio, tu lista y las oportunidades.\n\n"
        "**Importancia alta:** quiebra, cifras anteriores que ya no son confiables, riesgo de salir de la bolsa, cambio de control, "
        "informe atrasado o compra por otra empresa. En las tuyas, además, resultados publicados, trimestres con alerta y pruebas que deja "
        "de cumplir por un informe nuevo. Windows te avisa solo de lo importante en tus empresas.\n\n"
        "**Límites**\n"
        "- La SEC publica su lista con un día de atraso. Tus empresas y las oportunidades se consultan una por una, así que de ellas se ve "
        "lo presentado el mismo día.\n"
        "- Los fondos no tienen informes que medir. De las empresas extranjeras se avisa lo que presentan, pero LongX no las mide.\n"
        "- Los cambios usan los supuestos de fábrica (crecimiento de hasta 10 %, después 3 %, margen de 25 %), no los que muevas en "
        "Oportunidades.\n"
        "- Una prueba que cambia solo por el precio se cuenta una vez al mes, para no repetir el mismo vaivén.")


# ------------------------------------------------------------------------------
# Sección, ficha e inicio
# ------------------------------------------------------------------------------
def seccion(evaluar, abrir_ficha):
    """`evaluar()` devuelve la evaluación de todas las empresas con los precios de hoy; `abrir_ficha(fila, evaluación)`."""
    st.caption("Qué cambió en las empresas que sigue LongX: informes, hechos relevantes, pruebas, precios y noticias.")
    if not op.disponible():
        st.info("Primero descarga los datos en Empresas.", icon=":material/database:")
        return
    _estado()
    propias = nv.propias()
    nombres = ["Cambios", "Noticias", "Último trimestre", "Cómo funciona"]
    for pestana, mostrar in zip(st.tabs(nombres, key="nv_tabs", on_change="rerun"),
                                (lambda: _cambios(propias), lambda: _noticias(propias), lambda: _trimestres(propias), _como_funciona)):
        if pestana.open:
            with pestana:
                mostrar()
    ticker = st.session_state.pop("nv_abrir", None)
    if ticker:
        ev = evaluar()
        fila = ev.r[ev.r["ticker"] == ticker] if ev is not None else pd.DataFrame()
        if len(fila):
            abrir_ficha(fila.iloc[0], ev)
        else:
            st.toast(f"{ticker} no está entre las empresas medidas. Búscala en Empresas → Ir a una empresa.", icon=":material/info:")


def bloque_ficha(f):
    """Último trimestre y novedades recientes de una empresa, para su ficha."""
    t = nv.trimestres()
    cik = int(f["cik"]) if pd.notna(f.get("cik")) else None
    recientes = nv.leer(90, f["ticker"])
    recientes = recientes[recientes["tipo"] != "Noticia"].head(4)
    if cik not in t.index and recientes.empty:
        return
    with st.container(border=True, gap="xsmall"):
        st.markdown("**Novedades**")
        if cik in t.index:
            senales = nv.alertas(t.loc[cik], bool(f["financiera"]))
            st.markdown((f":orange-badge[Alerta: {', '.join(senales)}] " if senales else "") + _md(nv.frase_trimestre(t.loc[cik])))
        for x in recientes.itertuples():
            ver = f" · [ver]({x.enlace})" if x.enlace.startswith("https://") else ""
            st.caption(f"{x.fecha:%d-%m-%Y} · {_md(x.titulo)}{ver}")
