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

args = getResolvedOptions(sys.argv, ["JOB_NAME", "bucket", "fuente", "entidades", "fecha_ingesta", "lote"])

sc = SparkContext.getOrCreate()
glue = GlueContext(sc)
spark = glue.spark_session
job = Job(glue)
job.init(args["JOB_NAME"], args)

bucket, fuente, lote = args["bucket"], args["fuente"], args["lote"]
fecha = args["fecha_ingesta"]
if fecha == "auto":
    fecha = datetime.now(ZoneInfo("America/Bogota")).strftime("%Y-%m-%d")

origen = "neon" if fuente == "neon" else "archivo"
NULO = "∅"  # marcador para que (a, null) y (null, a) no den el mismo hash

resumen = {}
for entidad in [e.strip() for e in args["entidades"].split(",") if e.strip()]:
    origen_path = f"s3://{bucket}/landing/{entidad}/fuente={fuente}/fecha_ingesta={fecha}/"
    df = (
        spark.read.option("header", True)
        .option("escape", '"')
        .option("inferSchema", False)  # bronze guarda el dato crudo como texto
        .csv(origen_path)
    )
    negocio = [c for c in df.columns]

    fuente_col = F.lit(entidad) if origen == "neon" else F.regexp_extract(F.input_file_name(), r"([^/]+)$", 1)

    out = (
        df.withColumn("_origen", F.lit(origen))
        .withColumn("_fuente", fuente_col)
        .withColumn("_lote", F.lit(lote))
        .withColumn("_fecha_ingesta", F.to_date(F.lit(fecha)))
        .withColumn(
            "_hash_registro",
            F.sha2(F.concat_ws("|", *[F.coalesce(F.col(c), F.lit(NULO)) for c in negocio]), 256),
        )
    )

    destino = f"s3://{bucket}/bronze/{entidad}/fuente={fuente}/lote={lote}/"
    out.write.mode("overwrite").option("compression", "snappy").parquet(destino)
    n = spark.read.parquet(destino).count()
    resumen[entidad] = n
    logger.info("%s: %d filas -> %s", entidad, n, destino)

logger.info("Resumen: %s", resumen)
job.commit()
