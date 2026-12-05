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


def pasar_numero_regional_a_punto_decimal(columna: str) -> Column:
    """Número escrito en formato regional -> con punto decimal: '1.234,50' -> '1234.50', '1,000' -> '1.000'.
    Solo cambia los valores que traen coma: Neon, lote_01 y lote_02 no la usan nunca en un número
    ('292690.00'), y lote_03 la usa siempre como decimal ('1700,00')."""
    valor = limpiar_texto_vacio_a_nulo(columna)
    return F.when(
        valor.contains(","), F.regexp_replace(F.regexp_replace(valor, r"\.", ""), ",", ".")
    ).otherwise(valor)


def convertir_texto_a_entero(columna: str) -> Column:
    """'12', '12.0', '12.000' y '12,000' -> 12 (Excel y JSON escriben algunos enteros con decimales)."""
    return pasar_numero_regional_a_punto_decimal(columna).cast("decimal(18,3)").cast("int")


def convertir_texto_a_decimal(columna: str, precision: int = 14, escala: int = 2) -> Column:
    """'122920.50' o, en formato regional, '122.920,50' -> 122920.50."""
    return pasar_numero_regional_a_punto_decimal(columna).cast(f"decimal({precision},{escala})")


def convertir_texto_a_booleano(columna: str) -> Column:
    return limpiar_texto_vacio_a_nulo(columna).cast("boolean")


def convertir_texto_a_fecha(columna: str, formatos_fecha: list[str]) -> Column:
    """Fecha sin hora: prueba cada formato en orden (2026-09-05 o 05/09/2026). Toma los primeros 10
    caracteres, así '2025-06-08 00:00:00' también sirve."""
    valor = F.substring(limpiar_texto_vacio_a_nulo(columna), 1, 10)
    return F.coalesce(*[F.to_date(valor, formato) for formato in formatos_fecha])


def convertir_texto_a_marca_tiempo_utc(
    columna: str, formatos_con_zona: list[str], formatos_sin_zona: list[str], zona_horaria: str
) -> Column:
    """Instante en UTC. Prueba cada formato en orden y se queda con el primero que sirva:
      formatos_con_zona  '2026-07-12 17:04:06-05' trae su zona: la sesión de Spark está en UTC
      formatos_sin_zona  '01/09/2026 20:21:25' (lote_03) es hora local: se pasa de zona_horaria a UTC"""
    valor = limpiar_texto_vacio_a_nulo(columna)
    return F.coalesce(
        *[F.to_timestamp(valor, formato) for formato in formatos_con_zona],
        *[F.to_utc_timestamp(F.to_timestamp(valor, formato), zona_horaria) for formato in formatos_sin_zona],
    )


def extraer_hora_del_dia(columna: str, formatos_hora_entrada: list[str], formato_hora: str) -> Column:
    """Hora del horario de tienda como HH:mm. Neon la guarda como '1970-01-01 07:00:00Z' y lote_03
    como '07:00:00': es una hora del día, sin cambio de zona."""
    valor = limpiar_texto_vacio_a_nulo(columna)
    return F.date_format(F.coalesce(*[F.to_timestamp(valor, formato) for formato in formatos_hora_entrada]), formato_hora)


def reemplazar_por_valor_equivalente(columna: str, equivalencias: dict[str, str]) -> Column:
    """Pasa los valores escritos de otra forma al valor de silver: 'EMITIDA' -> 'E' (lote_03).
    Los que no están en equivalencias quedan igual."""
    valor = limpiar_texto_vacio_a_nulo(columna)
    reemplazo = F.create_map(*[F.lit(texto) for par in equivalencias.items() for texto in par])
    return F.coalesce(reemplazo[F.upper(valor)], valor)


def dejar_nulo_si_es_consumidor_final(columna: str, columna_documento: str, documento_consumidor_final: str) -> Column:
    """Venta sin cliente: Neon y lote_01 dejan el documento vacío; lote_03 usa el documento genérico
    de la DIAN para consumidor final (CC 222222222222). Silver lo deja como en las otras fuentes: NULL."""
    return F.when(
        F.coalesce(limpiar_texto_vacio_a_nulo(columna_documento), F.lit("")) != documento_consumidor_final,
        limpiar_texto_vacio_a_nulo(columna),
    )


def completar_codigo_dane_con_ceros(columna: str, digitos: int = 5) -> Column:
    """El Excel y algunos registros pierden el cero inicial: 5001 -> 05001 (y quita un '.0' final)."""
    return F.lpad(F.regexp_replace(limpiar_texto_vacio_a_nulo(columna), r"\.0$", ""), digitos, "0")
