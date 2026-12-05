"""Lectura de los parámetros de texto que reciben los jobs. Sin Spark: se prueba con pytest."""
from datetime import datetime

# Formato del nombre de la partición fecha_ingesta= en landing (AAAA-MM-DD). Es el contrato con
# scripts/upload_lotes.py, upload_catalogos.py y Step Functions, no un valor de configuración.
FORMATO_PARTICION_FECHA_INGESTA = "%Y-%m-%d"


def separar_lista_por_separador(valor: str, separador: str) -> list[str]:
    """'a | b||c' con '|' -> ['a', 'b', 'c']: listas que llegan como un solo parámetro de texto."""
    return [elemento.strip() for elemento in valor.split(separador) if elemento.strip()]


def separar_lista_por_comas(valor: str) -> list[str]:
    """'a, b,,c' -> ['a', 'b', 'c']."""
    return separar_lista_por_separador(valor, ",")


def validar_fecha_ingesta(fecha_ingesta: str) -> str:
    """La fecha de ingesta la decide quien lanza la corrida (Step Functions o el script) y la envía a
    todos los jobs; ningún job calcula "hoy" por su cuenta. Falla al inicio si no es AAAA-MM-DD."""
    try:
        datetime.strptime(fecha_ingesta, FORMATO_PARTICION_FECHA_INGESTA)
    except ValueError as error:
        raise ValueError(f"--fecha_ingesta debe ser una fecha AAAA-MM-DD y llegó {fecha_ingesta!r}") from error
    return fecha_ingesta
