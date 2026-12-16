"""Escritura segura de los archivos de datos."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile


@contextmanager
def reemplazo(*destinos):
    """Una ruta temporal por destino. Al terminar sin errores, cada temporal reemplaza a su destino; si algo falla antes,
    los archivos anteriores quedan intactos. Así un corte a mitad de la escritura no deja datos a medias."""
    temporales = []
    try:
        for destino in destinos:
            destino.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=destino.parent, suffix=".tmp", delete=False) as archivo:
                temporales.append(Path(archivo.name))
        yield temporales
        for temporal, destino in zip(temporales, destinos):
            temporal.replace(destino)
    finally:
        for temporal in temporales:
            temporal.unlink(missing_ok=True)
