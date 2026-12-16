"""Traducción local de los perfiles en inglés con el modelo inglés-español de Argos."""

import re
from hashlib import file_digest
from pathlib import Path
from shutil import copyfileobj
from urllib.request import urlopen
from zipfile import ZipFile

from archivos import reemplazo

MODELO = Path(__file__).resolve().parent / "datos" / "cache" / "traduccion" / "translate-en_es-1_0.argosmodel"
URL_MODELO = f"https://data.argosopentech.com/argospm/v1/{MODELO.name}"
TAMANO_MODELO = 87_503_191
SHA256_MODELO = "d698d0ef87ad70d5d184b7fa6965905bf4368f09a2bb9ffb165a79bac96af0c4"
FIN_ORACION = re.compile(r"(?<!\b[A-Z]\.[A-Z]\.)(?<!\bInc\.)(?<!\bCorp\.)(?<!\bLtd\.)(?<!\bCo\.)(?<=[.!?])\s+")

MARCA = re.compile(r"\b[A-Z][\w-]{3,}\b")
MINIMO_LARGO = 0.7   # una traducción más corta que esto, frente al original, perdió texto: el español suele ser más largo
# Giros de las descripciones de Yahoo que el modelo traduce mal, dichos en un inglés más simple
GIROS = [(r"\b(?:and|or) internationally\b", "and in other countries"), (r"\binternationally\b", "in other countries"),
         (r"\bmaster[- ]planned\b", "planned"), (r"\breal property\b", "real estate"), (r"\bis based in\b", "is headquartered in"),
         (r"\brefuse collection vehicles\b", "garbage trucks"), (r"\boff-road\b", "off-highway"),
         (r"\baxle fluids\b", "differential fluids"), (r"\bantiknock\b", "anti-detonation"),
         (r"\bmerchant offers\b", "store discounts"), (r"\bclearing\b", "settlement"),
         (r"\bAI-(?:driven|powered|based|enabled)\b", "artificial intelligence")]
RETOQUES = [(r"\s*##+\s*", " "), (r"\bfue incorporad[oa] en\b", "se constituyó en"), (r"\bLa compañía\b", "La empresa"), (r"\s+([,;.])", r"\1"),
            (r"\.{2,}", ".")]


def _modelo_valido(ruta):
    if not ruta.is_file() or ruta.stat().st_size != TAMANO_MODELO:
        return False
    with ruta.open("rb") as archivo:
        return file_digest(archivo, "sha256").hexdigest() == SHA256_MODELO


def _guardar_modelo():
    if _modelo_valido(MODELO):
        return
    with reemplazo(MODELO) as (temporal,):
        with urlopen(URL_MODELO, timeout=15) as descarga, temporal.open("wb") as archivo:
            copyfileobj(descarga, archivo)
        if not _modelo_valido(temporal):
            raise OSError("La descarga del modelo de traducción no coincide con la copia publicada.")


def cargar():
    """Carga el traductor una vez y devuelve una función de inglés a español."""
    from ctranslate2 import Translator
    from sentencepiece import SentencePieceProcessor

    _guardar_modelo()
    with ZipFile(MODELO) as paquete:
        piezas = SentencePieceProcessor(model_proto=paquete.read("en_es/sentencepiece.model"))
        archivos = {Path(info.filename).name: paquete.read(info) for info in paquete.infolist()
                    if info.filename.startswith("en_es/model/") and not info.is_dir()}
    modelo = Translator(MODELO.stem, device="cpu", intra_threads=2, files=archivos)

    def frases(textos):
        tokens = piezas.encode(textos, out_type=str)
        resultados = modelo.translate_batch(tokens, max_batch_size=8, max_decoding_length=1024)
        return [piezas.decode(r.hypotheses[0]).strip() for r in resultados]

    def es_marca(palabra):
        return len(piezas.encode(palabra, out_type=str)) >= 3

    return lambda texto: traducir(texto, frases, es_marca)


def traducir(texto, frases, es_marca):
    """Traduce una descripción. `frases` traduce una lista de textos cortos y `es_marca` reconoce una palabra inventada."""
    parrafos = []
    for parrafo in (p.strip() for p in texto.splitlines() if p.strip()):
        for ingles, claro in GIROS:
            parrafo = re.sub(ingles, claro, parrafo)
        # El modelo se salta palabras en las frases largas: se traduce por partes lo que va entre punto y coma
        oraciones = [re.split(r";\s+", o) for o in FIN_ORACION.split(parrafo)]
        partes = [x for o in oraciones for x in o]
        hechas = iter([_revisar(x, y, frases, es_marca) for x, y in zip(partes, frases(partes))])
        unidas = []
        for o in oraciones:
            trozos = [next(hechas).rstrip(" .;") for _ in o]
            trozos[1:] = [_enlazar(x, y) for x, y in zip(o[1:], trozos[1:])]
            unidas.append("; ".join(trozos) + (o[-1][-1] if o[-1][-1] in ".!?" else ""))
        parrafos.append(" ".join(unidas))
    espanol = "\n\n".join(parrafos).strip()
    for malo, bueno in RETOQUES:
        espanol = re.sub(malo, bueno, espanol)
    return espanol if " ".join(espanol.split()).casefold() != " ".join(texto.split()).casefold() else ""


def _enlazar(original, traducida):
    """Una parte que sigue a un punto y coma no empieza con mayúscula, salvo que el original la tenga (un nombre)."""
    return traducida[:1].lower() + traducida[1:] if original[:1].islower() else traducida


def _revisar(original, traducida, frases, es_marca):
    """Corrige lo que el modelo hace mal a veces: frases a medias y marcas convertidas en otra palabra (Dupixent)."""
    if len(original) > 80 and len(traducida) < MINIMO_LARGO * len(original) and ", " in original:
        comas = [m.start() for m in re.finditer(", ", original)]
        medio = min(comas, key=lambda i: abs(i - len(original) / 2))
        mitades = [original[:medio], original[medio + 2:]]
        traducida = ", ".join(_enlazar(o, _revisar(o, t, frases, es_marca)) if i else t.rstrip(" .")
                              for i, (o, t) in enumerate(zip(mitades, frases(mitades))))
    perdidas = [m for m in dict.fromkeys(MARCA.findall(original)) if m.casefold() not in traducida.casefold() and es_marca(m)]
    if perdidas:
        marcada = original
        for m in perdidas:
            marcada = re.sub(rf"\b{re.escape(m)}\b", f"«{m}»", marcada)
        otra = frases([marcada])[0]
        if sum(m in otra for m in perdidas) > 0 and len(otra) >= MINIMO_LARGO * len(original):
            traducida = re.sub("[«»]", "", otra)
    return traducida
