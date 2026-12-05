"""
Deduplicación de silver por llave de negocio, sin perder filas.

Cada entidad declara su llave de duplicidad (comun/entidades_silver.py). Dos filas son duplicadas
cuando tienen la misma llave; entre ellas gana una sola según un criterio declarado:

  1. la versión más nueva (updated_at, o el lote más nuevo si la entidad no tiene updated_at);
  2. si empatan, la que llegó primero (el lote más antiguo): es un duplicado, no un cambio;
  3. si siguen empatadas, la de menor _hash_registro (desempate fijo, así el resultado no depende
     del orden en que Spark lee los archivos).

Las filas que no ganan no se borran: van a la cuarentena (ceiba_silver.registros_descartados) con
el motivo, comparadas contra la ganadora:

  duplicado_exacto                 mismo _hash_registro que la ganadora (idéntica en bronze)
  duplicado_mismo_contenido        mismo contenido ya tipado, escrito distinto (122920.0 vs 122920.00)
  version_anterior_misma_llave     misma llave con otros datos y una versión más vieja
"""
from pyspark.sql import Column, DataFrame, Window
from pyspark.sql import functions as F

MOTIVO_DUPLICADO_EXACTO = "duplicado_exacto"
MOTIVO_DUPLICADO_MISMO_CONTENIDO = "duplicado_mismo_contenido"
MOTIVO_VERSION_ANTERIOR = "version_anterior_misma_llave"
MOTIVO_NO_ES_MAS_NUEVA_QUE_SILVER = "no_es_mas_nueva_que_silver"


def ordenar_versiones_de_la_misma_llave(columna_version: str) -> list[Column]:
    """Criterio de la versión ganadora: más nueva, luego la que llegó primero, luego el hash."""
    return [F.col(columna_version).desc_nulls_last(), F.col("_prioridad").asc(), F.col("_hash_registro").asc()]


def separar_ganadoras_y_duplicadas_por_llave(
    datos: DataFrame, llave_duplicidad: list[str], columna_version: str
) -> tuple[DataFrame, DataFrame]:
    """Devuelve (una fila por llave, las demás filas con la columna _motivo)."""
    misma_llave = Window.partitionBy(*llave_duplicidad).orderBy(*ordenar_versiones_de_la_misma_llave(columna_version))
    numeradas = (
        datos.withColumn("_orden", F.row_number().over(misma_llave))
        .withColumn("_hash_registro_ganadora", F.first("_hash_registro").over(misma_llave))
        .withColumn("_hash_contenido_ganadora", F.first("_hash_contenido").over(misma_llave))
    )
    columnas_auxiliares = ["_orden", "_hash_registro_ganadora", "_hash_contenido_ganadora"]
    ganadoras = numeradas.filter("_orden = 1").drop(*columnas_auxiliares)
    duplicadas = numeradas.filter("_orden > 1").withColumn(
        "_motivo",
        F.when(F.col("_hash_registro") == F.col("_hash_registro_ganadora"), MOTIVO_DUPLICADO_EXACTO)
        .when(F.col("_hash_contenido") == F.col("_hash_contenido_ganadora"), MOTIVO_DUPLICADO_MISMO_CONTENIDO)
        .otherwise(MOTIVO_VERSION_ANTERIOR),
    ).drop(*columnas_auxiliares)
    return ganadoras, duplicadas


def comparar_con_lo_que_ya_esta_en_silver(
    candidatas: DataFrame, silver_actual: DataFrame, llave_duplicidad: list[str], columna_version: str
) -> DataFrame:
    """Marca cada candidata con _clase frente a silver:
      insertada                         la llave no está en silver
      version_nueva_reemplaza           la llave está y esta versión es más nueva
      ya_estaba_en_silver_sin_cambios   la misma fila (mismo contenido) ya está en silver
      no_es_mas_nueva_que_silver        la llave está con otros datos y una versión igual o más nueva:
                                        esta fila no entra y va a la cuarentena
    """
    existentes = silver_actual.select(
        *llave_duplicidad,
        F.col(columna_version).alias("_version_en_silver"),
        F.col("_hash_contenido").alias("_hash_contenido_en_silver"),
    )
    return candidatas.join(existentes, llave_duplicidad, "left").withColumn(
        "_clase",
        F.when(F.col("_hash_contenido_en_silver").isNull(), "insertada")
        .when(F.col("_hash_contenido") == F.col("_hash_contenido_en_silver"), "ya_estaba_en_silver_sin_cambios")
        .when(F.col(columna_version) > F.col("_version_en_silver"), "version_nueva_reemplaza")
        .otherwise(MOTIVO_NO_ES_MAS_NUEVA_QUE_SILVER),
    ).drop("_version_en_silver", "_hash_contenido_en_silver")
