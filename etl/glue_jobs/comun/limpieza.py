"""
Conversión de tipos y estandarización de silver.

Bronze guarda todo como texto. Cada función recibe el nombre de la columna en bronze (ya en
snake_case) y devuelve la expresión de Spark con el valor limpio y tipado. Los formatos de fecha
llegan como parámetro; ninguno está escrito aquí.
"""
from pyspark.sql import Column
from pyspark.sql import functions as F


def limpiar_texto_vacio_a_nulo(columna: str) -> Column:
    """Quita los espacios a los lados; la cadena vacía pasa a NULL."""
    return F.when(F.trim(F.col(columna)) != "", F.trim(F.col(columna)))


def convertir_texto_a_entero(columna: str) -> Column:
    """'12', '12.0' y '12.000' -> 12 (Excel y JSON escriben algunos enteros con decimales)."""
    return limpiar_texto_vacio_a_nulo(columna).cast("decimal(18,3)").cast("int")


def convertir_texto_a_decimal(columna: str, precision: int = 14, escala: int = 2) -> Column:
    return limpiar_texto_vacio_a_nulo(columna).cast(f"decimal({precision},{escala})")


def convertir_texto_a_booleano(columna: str) -> Column:
    return limpiar_texto_vacio_a_nulo(columna).cast("boolean")


def convertir_texto_a_fecha(columna: str, formato_fecha: str) -> Column:
    """Fecha sin hora. Toma los primeros 10 caracteres, así '2025-06-08 00:00:00' también sirve."""
    return F.to_date(F.substring(limpiar_texto_vacio_a_nulo(columna), 1, 10), formato_fecha)


def convertir_texto_a_marca_tiempo_utc(columna: str, formatos_marca_tiempo: list[str]) -> Column:
    """Instante con zona horaria: prueba cada formato en orden y se queda con el primero que sirva.
    La sesión de Spark está en UTC, así que el resultado queda en UTC."""
    valor = limpiar_texto_vacio_a_nulo(columna)
    return F.coalesce(*[F.to_timestamp(valor, formato) for formato in formatos_marca_tiempo])


def extraer_hora_del_dia(columna: str, formatos_marca_tiempo: list[str], formato_hora: str) -> Column:
    """Neon guarda la hora del horario como 1970-01-01 07:00:00Z: se deja solo la hora (HH:mm)."""
    return F.date_format(convertir_texto_a_marca_tiempo_utc(columna, formatos_marca_tiempo), formato_hora)


def completar_codigo_dane_con_ceros(columna: str, digitos: int = 5) -> Column:
    """El Excel y algunos registros pierden el cero inicial: 5001 -> 05001 (y quita un '.0' final)."""
    return F.lpad(F.regexp_replace(limpiar_texto_vacio_a_nulo(columna), r"\.0$", ""), digitos, "0")
