"""Conteos de control de calidad de silver: cuántas filas quitó o cambió cada regla en la corrida."""
import logging
from datetime import datetime

from pyspark.sql import SparkSession
from pyspark.sql import types as T

from comun.iceberg import crear_tabla_iceberg_si_no_existe

ESQUEMA_CONTROL_CALIDAD = T.StructType([
    T.StructField("fecha_proceso", T.TimestampType()),
    T.StructField("lotes", T.StringType()),
    T.StructField("entidad", T.StringType()),
    T.StructField("regla", T.StringType()),
    T.StructField("filas", T.LongType()),
])


class ControlCalidad:
    """Acumula los conteos de una corrida y al final los agrega a la tabla control_calidad."""

    def __init__(self, lotes: list[str], fecha_proceso: datetime, logger: logging.Logger):
        self.lotes = ",".join(lotes)
        self.fecha_proceso = fecha_proceso
        self.logger = logger
        self.conteos: list[tuple] = []

    def registrar_conteo(self, entidad: str, regla: str, filas: int):
        self.conteos.append((self.fecha_proceso, self.lotes, entidad, regla, int(filas)))
        self.logger.info("%s · %s: %d", entidad, regla, filas)

    def agregar_conteos_a_tabla(self, spark: SparkSession, nombre_tabla: str, ubicacion: str):
        conteos = spark.createDataFrame(self.conteos, ESQUEMA_CONTROL_CALIDAD)
        crear_tabla_iceberg_si_no_existe(spark, nombre_tabla, conteos, ubicacion, particionar_por_anio_mes=False)
        conteos.writeTo(nombre_tabla).append()
