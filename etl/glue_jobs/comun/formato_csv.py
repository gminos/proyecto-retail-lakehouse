"""
Cómo viene escrito un CSV de landing: separador y codificación. Sin Spark: se prueba con pytest.

Neon y lote_01 llegan con ',' y en UTF-8. lote_03 llega en CSV regional: ';' y algunos archivos en
Latin-1 (ISO-8859-1), como los exporta Excel en español. Bronze lo detecta al leer, sin modificar
el archivo de landing.
"""
import codecs
from collections.abc import Iterable

SEPARADORES_CSV = (",", ";")
CODIFICACION_UTF8 = "UTF-8"
CODIFICACION_LATIN1 = "ISO-8859-1"


def elegir_separador_por_encabezado(encabezado: str) -> str:
    """El separador que más se repite en la línea de encabezado: ',' o ';'."""
    apariciones = {separador: encabezado.count(separador) for separador in SEPARADORES_CSV}
    separador = max(apariciones, key=apariciones.get)
    if apariciones[separador] == 0:
        raise ValueError(f"El encabezado no tiene ninguno de los separadores {SEPARADORES_CSV}: {encabezado!r}")
    return separador


def elegir_codificacion_por_contenido(bloques_del_archivo: Iterable[bytes]) -> str:
    """UTF-8 si todo el archivo es UTF-8 válido; si no, Latin-1 (cualquier byte es Latin-1 válido).
    Se revisa el archivo completo por bloques: una tilde puede aparecer en cualquier fila."""
    decodificador = codecs.getincrementaldecoder("utf-8")()
    try:
        for bloque in bloques_del_archivo:
            decodificador.decode(bloque)
        decodificador.decode(b"", final=True)
    except UnicodeDecodeError:
        return CODIFICACION_LATIN1
    return CODIFICACION_UTF8


def extraer_encabezado(primeros_bytes: bytes, codificacion: str) -> str:
    """Primera línea del archivo, sin el BOM de UTF-8 ni el fin de línea."""
    return primeros_bytes.split(b"\n", 1)[0].decode(codificacion, errors="replace").lstrip("﻿").rstrip("\r")
