"""Fechas en Spark: paso de UTC a hora local y llave de fecha AAAAMMDD."""
from pyspark.sql import Column
from pyspark.sql import functions as F


def convertir_utc_a_hora_local(columna: str, zona_horaria: str) -> Column:
    """Instante guardado en UTC -> fecha y hora en la zona horaria dada (America/Bogota)."""
    return F.from_utc_timestamp(F.col(columna), zona_horaria)


def calcular_llave_de_fecha_aaaammdd(fecha: Column, formato_llave_fecha: str) -> Column:
    """Fecha -> entero AAAAMMDD con el patrón de Spark dado: 2026-07-14 -> 20260714."""
    return F.date_format(fecha, formato_llave_fecha).cast("int")
