"""La tarea diaria y las notificaciones de Windows. No necesita permisos de administrador ni programas aparte."""
import os
import re
import socket
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

RAIZ = Path(__file__).resolve().parent
TAREA = "LongX - Revisión diaria"
PANEL = "http://localhost:8501/inversion?seccion=Novedades"
# Windows solo muestra avisos de programas instalados: se usa el de PowerShell, que viene con el sistema
PROGRAMA = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"

_PROGRAMAR = """
$ErrorActionPreference = 'Stop'
$accion = New-ScheduledTaskAction -Execute $env:LONGX_PYTHON -Argument 'actualizacion.py' -WorkingDirectory $env:LONGX_RAIZ
$cuando = New-ScheduledTaskTrigger -Daily -At $env:LONGX_HORA
$opciones = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $env:LONGX_TAREA -Action $accion -Trigger $cuando -Settings $opciones -Force `
    -Description 'Busca informes, hechos relevantes y noticias de las empresas de LongX y actualiza sus datos.' | Out-Null
"""
_QUITAR = "Unregister-ScheduledTask -TaskName $env:LONGX_TAREA -Confirm:$false -ErrorAction Stop"
_ESTADO = """
$t = Get-ScheduledTask -TaskName $env:LONGX_TAREA -ErrorAction SilentlyContinue
if ($t) { $i = $t | Get-ScheduledTaskInfo; if ($i.NextRunTime) { $i.NextRunTime.ToString('yyyy-MM-ddTHH:mm:ss') }
          "carpeta=$($t.Actions[0].WorkingDirectory)" }
exit 0
"""
_NOTIFICAR = """
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$x = New-Object Windows.Data.Xml.Dom.XmlDocument
$x.LoadXml($env:LONGX_XML)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:LONGX_PROGRAMA).Show(
    (New-Object Windows.UI.Notifications.ToastNotification $x))
"""


def _powershell(guion, **variables):
    """Corre un guion fijo. Los datos van en variables de entorno, nunca dentro del guion."""
    if sys.platform != "win32":
        raise OSError("Solo funciona en Windows.")
    guion = "[Console]::OutputEncoding = [Text.Encoding]::UTF8\n" + guion
    r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", guion], capture_output=True, timeout=60,
                       env={**os.environ, **variables}, creationflags=subprocess.CREATE_NO_WINDOW)
    if r.returncode:
        raise OSError(r.stderr.decode("utf-8", "replace").strip()[:300] or "PowerShell no respondió.")
    return r.stdout.decode("utf-8", "replace").strip()


def programar(hora):
    """Deja la revisión programada todos los días a esa hora («08:00»). Si el equipo estaba apagado, corre al encenderlo."""
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", hora or ""):
        raise ValueError("Escribe la hora con el formato 08:00.")
    python = Path(sys.executable).with_name("pythonw.exe")   # el mismo Python, sin abrir una ventana
    _powershell(_PROGRAMAR, LONGX_PYTHON=str(python if python.is_file() else sys.executable), LONGX_RAIZ=str(RAIZ),
                LONGX_HORA=hora, LONGX_TAREA=TAREA)


def quitar():
    _powershell(_QUITAR, LONGX_TAREA=TAREA)


def proxima():
    """Cuándo corre la próxima revisión de esta carpeta («2026-12-17T08:00:00»), o None si no está programada."""
    try:
        renglones = _powershell(_ESTADO, LONGX_TAREA=TAREA).splitlines()
    except (OSError, subprocess.SubprocessError):
        return None
    if len(renglones) < 2 or renglones[-1].strip().casefold() != f"carpeta={RAIZ}".casefold():
        return None
    return renglones[0].strip()


def _panel_abierto():
    try:
        socket.create_connection(("localhost", 8501), timeout=1).close()
        return True
    except OSError:
        return False


def xml_aviso(titulo, renglones, enlace=None):
    textos = "".join(f"<text>{escape(x)}</text>" for x in (titulo, "\n".join(renglones)))
    abrir = f' activationType="protocol" launch={quoteattr(enlace)}' if enlace else ""
    return f'<toast{abrir}><visual><binding template="ToastGeneric">{textos}</binding></visual></toast>'


def notificar(titulo, renglones):
    """Muestra un aviso de Windows. Con el panel abierto, al hacer clic lleva a Novedades. Devuelve si se pudo mostrar."""
    try:
        _powershell(_NOTIFICAR, LONGX_XML=xml_aviso(titulo, renglones, PANEL if _panel_abierto() else None), LONGX_PROGRAMA=PROGRAMA)
        return True
    except (OSError, subprocess.SubprocessError):
        return False
