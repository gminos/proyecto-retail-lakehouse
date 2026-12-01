"""
to_bronze · Glue 5.0 (PySpark)

landing (CSV tal cual) -> bronze (Parquet) agregando las columnas de control obligatorias:
  _origen         neon | archivo
  _fuente         tabla de origen o nombre del archivo
  _lote           full_inicial | lote_01 | ...
  _fecha_ingesta  fecha en que el dato llegó a landing
  _hash_registro  SHA-256 de todas las columnas de negocio (detecta duplicados exactos)

No limpia ni deduplica: eso es responsabilidad de silver. Todo se conserva como texto.

Destino: s3://<bucket>/bronze/<entidad>/fuente=<fuente>/lote=<lote>/part-*.parquet

Parámetros: --bucket --fuente (neon|drive|lote_xx) --entidades --fecha_ingesta (YYYY-MM-DD|auto) --lote
"""
import logging
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext
from pyspark.sql import functions as F

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger("ceiba.to_bronze")

parametros = getResolvedOptions(sys.argv, ["JOB_NAME", "bucket", "fuente", "entidades", "fecha_ingesta", "lote"])

spark_context = SparkContext.getOrCreate()
glue_context = GlueContext(spark_context)
spark = glue_context.spark_session
job = Job(glue_context)
job.init(parametros["JOB_NAME"], parametros)

bucket, fuente, lote = parametros["bucket"], parametros["fuente"], parametros["lote"]
fecha_ingesta = parametros["fecha_ingesta"]
if fecha_ingesta == "auto":
    fecha_ingesta = datetime.now(ZoneInfo("America/Bogota")).strftime("%Y-%m-%d")

origen = "neon" if fuente == "neon" else "archivo"
MARCADOR_NULO = "∅"  # marcador para que (a, null) y (null, a) no den el mismo hash

filas_por_entidad = {}
for entidad in [nombre.strip() for nombre in parametros["entidades"].split(",") if nombre.strip()]:
    ruta_origen = f"s3://{bucket}/landing/{entidad}/fuente={fuente}/fecha_ingesta={fecha_ingesta}/"
    datos_landing = (
        spark.read.option("header", True)
        .option("escape", '"')
        .option("inferSchema", False)  # bronze guarda el dato crudo como texto
        .csv(ruta_origen)
    )
    columnas_negocio = list(datos_landing.columns)

    columna_fuente = F.lit(entidad) if origen == "neon" else F.regexp_extract(F.input_file_name(), r"([^/]+)$", 1)

    datos_bronze = (
        datos_landing.withColumn("_origen", F.lit(origen))
        .withColumn("_fuente", columna_fuente)
        .withColumn("_lote", F.lit(lote))
        .withColumn("_fecha_ingesta", F.to_date(F.lit(fecha_ingesta)))
        .withColumn(
            "_hash_registro",
            F.sha2(
                F.concat_ws("|", *[F.coalesce(F.col(columna), F.lit(MARCADOR_NULO)) for columna in columnas_negocio]),
                256,
            ),
        )
    )

    ruta_destino = f"s3://{bucket}/bronze/{entidad}/fuente={fuente}/lote={lote}/"
    datos_bronze.write.mode("overwrite").option("compression", "snappy").parquet(ruta_destino)
    filas_escritas = spark.read.parquet(ruta_destino).count()
    filas_por_entidad[entidad] = filas_escritas
    logger.info("%s: %d filas -> %s", entidad, filas_escritas, ruta_destino)

logger.info("Resumen: %s", filas_por_entidad)
job.commit()
