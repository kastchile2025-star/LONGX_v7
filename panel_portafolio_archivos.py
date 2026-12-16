"""Importación, descarga y restauración de carteras desde el panel."""

from datetime import datetime
from hashlib import sha256

import pandas as pd
import streamlit as st

import panel_portafolio_edicion as ed
import portafolio as pf
import portafolio_csv as pc


@st.dialog("Importar operaciones", width="large")
def importar(cuenta):
    st.download_button("Descargar plantilla CSV", pc.exportar([]), file_name="longx-operaciones-plantilla.csv",
                       mime="text/csv", on_click="ignore", icon=":material/download:")
    st.caption("Tipos admitidos: compra, venta, dividendo, aporte, retiro y división. Los importes en CLP requieren "
               "el tipo de cambio de la operación. En una división, la columna acciones lleva las que quedan por cada una "
               "(2 en una división 2 por 1) y el importe va en blanco. Usa la referencia del corredor cuando esté disponible.")
    archivo = st.file_uploader("Archivo de operaciones", type=["csv"], key=f"portafolio_importar_{cuenta}")
    if archivo is None:
        return
    try:
        lote = pc.cargar(archivo.getvalue())
        estados = pf.importar_operaciones(cuenta, lote)
    except ed.ERRORES as error:
        st.error(str(error))
        return
    tabla = pd.DataFrame([{"fecha": datetime.fromisoformat(m["fecha"]).astimezone(pf.LOCAL).strftime("%d-%m-%Y %H:%M"),
                           "operacion": pf.descripcion(m), "ticker": m["ticker"],
                           "acciones": None if m["operacion"] == pf.DIVISION else m["acciones"] or None,
                           "importe": pf.importe_neto(m), "referencia": m["referencia"], "estado": e}
                          for m, e in zip(lote, estados)])
    st.dataframe(tabla, hide_index=True, height=320,
                 column_config={"fecha": "Fecha de ejecución", "ticker": "Símbolo", "operacion": "Tipo",
                                "acciones": "Acciones", "referencia": "Referencia del corredor", "estado": "Revisión",
                                "importe": st.column_config.NumberColumn("Importe USD", format="dollar")},
                 alt="Vista previa de operaciones nuevas, repetidas y por revisar")
    nuevas, repetidas = estados.count("Nuevo"), estados.count("Repetido")
    st.caption(f"Nuevas · {nuevas} | Ya registradas · {repetidas}")
    if nuevas + repetidas < len(estados):
        st.warning("Revisa las coincidencias antes de cargar el lote. Una operación pendiente se puede completar "
                   "desde el historial. Para distinguir operaciones idénticas usa sus referencias del corredor.")
    elif nuevas and st.button("Importar operaciones nuevas", type="primary"):
        try:
            pf.importar_operaciones(cuenta, lote, estados)
            st.session_state["portafolio_aviso"] = f"Operaciones importadas · {nuevas}"
            st.rerun()
        except ed.ERRORES as error:
            st.error(str(error))


@st.dialog("Respaldo de la cartera", width="medium")
def archivos(cuenta, movimientos):
    actual = pf.respaldo(cuenta)
    fecha = datetime.now(pf.LOCAL).date()
    a, b = st.columns(2)
    a.download_button("Descargar respaldo", actual, file_name=f"longx-{cuenta}-{fecha}.json",
                      mime="application/json", on_click="ignore", icon=":material/download:")
    b.download_button("Exportar operaciones", pc.exportar(movimientos), file_name=f"longx-{cuenta}-operaciones.csv",
                      mime="text/csv", on_click="ignore", icon=":material/download:")
    archivo = st.file_uploader("Restaurar respaldo de esta cartera", type=["json"], key=f"portafolio_respaldo_{cuenta}")
    if archivo is None:
        return
    contenido = archivo.getvalue()
    try:
        datos = pf.leer_respaldo(contenido, cuenta)
    except ed.ERRORES as error:
        st.error(str(error))
        return
    clave = f"vista_previa_respaldo_{cuenta}"
    firma = sha256(contenido).hexdigest()
    previa = st.session_state.get(clave)
    if previa is None or previa[0] != firma:
        previa = (firma, actual)
        st.session_state[clave] = previa
    activas = sum(not m["eliminado"] for m in datos["movimientos"])
    st.warning(f"Este respaldo reemplazará las operaciones y los ajustes de la cartera seleccionada. "
               f"Operaciones activas en el respaldo · {activas}.")
    if st.button("Confirmar restauración", type="primary"):
        try:
            pf.restaurar_respaldo(cuenta, contenido, previa[1])
            st.session_state.pop(clave, None)
            st.session_state["portafolio_aviso"] = "Respaldo restaurado"
            st.rerun()
        except ed.ERRORES as error:
            st.session_state.pop(clave, None)
            st.error(str(error))
