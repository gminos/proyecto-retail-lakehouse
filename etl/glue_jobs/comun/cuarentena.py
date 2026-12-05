"""
Cuarentena de silver: tabla registros_descartados con cada fila que silver no deja entrar.

Ninguna fila de bronze se pierde sin rastro: o queda en la tabla de silver o queda aquí, con su
motivo, su llave y el registro completo (ya tipado) en JSON. Así se puede revisar en Athena por qué
salió cada fila y, por entidad, bronze = silver + descartados.

Escribir es idempotente: la tabla se actualiza con MERGE por (entidad, motivo, _hash_registro), así
volver a correr los mismos lotes no repite filas en la cuarentena.
"""
from datetime import datetime

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from comun.calidad import ControlCalidad
from comun.iceberg import crear_tabla_iceberg_si_no_existe

COLUMNAS_DE_CONTROL_QUE_SE_GUARDAN = ["_lote", "_fecha_ingesta", "_hash_registro"]


def preparar_filas_para_cuarentena(
    entidad: str, descartadas: DataFrame, llave_duplicidad: list[str], columnas_negocio: list[str],
    fecha_proceso: datetime,
) -> DataFrame:
    """Una fila por registro descartado: entidad, motivo, llave y registro en JSON y su origen."""
    return descartadas.select(
        F.lit(entidad).alias("entidad"),
        F.col("_motivo").alias("motivo"),
        F.to_json(F.struct(*[F.col(columna) for columna in llave_duplicidad])).alias("llave"),
        F.to_json(F.struct(*[F.col(columna) for columna in columnas_negocio]), {"ignoreNullFields": "false"})
        .alias("registro"),
        *COLUMNAS_DE_CONTROL_QUE_SE_GUARDAN,
        F.lit(fecha_proceso).cast("timestamp").alias("fecha_proceso"),
    )


def guardar_en_cuarentena(
    spark: SparkSession, nombre_tabla: str, ubicacion: str, filas: DataFrame, control: ControlCalidad, entidad: str
):
    """Registra el conteo de cada motivo y agrega a la cuarentena las filas que todavía no estaban."""
    filas = filas.cache()
    for motivo, cantidad in filas.groupBy("motivo").count().collect():
        control.registrar_conteo(entidad, f"descartada_{motivo}", cantidad)
    crear_tabla_iceberg_si_no_existe(spark, nombre_tabla, filas, ubicacion, columnas_particion=["entidad"])
    filas.createOrReplaceTempView("descartes_de_la_corrida")
    spark.sql(
        f"MERGE INTO {nombre_tabla} destino USING descartes_de_la_corrida origen "
        "ON destino.entidad = origen.entidad AND destino.motivo = origen.motivo "
        "AND destino._hash_registro = origen._hash_registro "
        "WHEN NOT MATCHED THEN INSERT *"
    )
    filas.unpersist()
