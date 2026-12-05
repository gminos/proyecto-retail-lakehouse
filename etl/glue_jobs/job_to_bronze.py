"""
job_to_bronze · Glue 5.0 (PySpark)

landing (CSV o JSON Lines, tal cual) -> bronze (Parquet) agregando las columnas de control obligatorias:
  _origen         neon | archivo
  _fuente         tabla de origen o nombre del archivo
  _lote           full_inicial | lote_01 | ...
  _fecha_ingesta  fecha en que el dato llegó a landing
  _hash_registro  SHA-256 de todas las columnas de negocio (detecta duplicados exactos)

No limpia ni deduplica: eso es responsabilidad de silver. Todo se conserva como texto.

El formato se escoge por la extensión de los archivos de la partición de landing:
  .csv    con encabezado, sin inferir tipos
  .jsonl  sin inferir tipos (primitivesAsString). Las listas anidadas (detalle y pagos de
          lote_02/ventas.jsonl) se guardan como texto JSON con to_json, para que todas las columnas
          sean texto y _hash_registro funcione igual. Silver las separa en filas.
Los nombres de columna no se cambian (codTienda sigue así en bronze; silver los pasa a snake_case).

Bronze solo agrega: cada lote queda en su propia partición lote= y nunca se sobrescribe uno
anterior. Si alguna entidad ya tiene ese lote, el job falla antes de escribir nada.

Destino: s3://<bucket>/bronze/<entidad>/fuente=<fuente>/lote=<lote>/part-*.parquet

Parámetros: --bucket --fuente (neon|drive|lote_xx) --entidades --fecha_ingesta (YYYY-MM-DD|auto) --lote
"""
import logging
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import boto3

from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext
from pyspark.sql import functions as F
from pyspark.sql.types import ArrayType, MapType, StructType

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger("ceiba.job_to_bronze")

# Formatos y zona horaria en variables, no sueltos donde se usan
ZONA_HORARIA = "America/Bogota"
FORMATO_FECHA_INGESTA = "%Y-%m-%d"  # Python (strftime): nombre de la partición fecha_ingesta=

parametros = getResolvedOptions(sys.argv, ["JOB_NAME", "bucket", "fuente", "entidades", "fecha_ingesta", "lote"])

spark_context = SparkContext.getOrCreate()
glue_context = GlueContext(spark_context)
spark = glue_context.spark_session
job = Job(glue_context)
job.init(parametros["JOB_NAME"], parametros)

bucket, fuente, lote = parametros["bucket"], parametros["fuente"], parametros["lote"]
fecha_ingesta = parametros["fecha_ingesta"]
if fecha_ingesta == "auto":
    fecha_ingesta = datetime.now(ZoneInfo(ZONA_HORARIA)).strftime(FORMATO_FECHA_INGESTA)

origen = "neon" if fuente == "neon" else "archivo"
MARCADOR_NULO = "∅"  # marcador para que (a, null) y (null, a) no den el mismo hash



def particion_existe(ruta_s3: str) -> bool:
    """True si ya hay al menos un archivo bajo esa ruta de S3."""
    bucket_s3, _, prefijo = ruta_s3.removeprefix("s3://").partition("/")
    respuesta = boto3.client("s3").list_objects_v2(Bucket=bucket_s3, Prefix=prefijo, MaxKeys=1)
    return respuesta.get("KeyCount", 0) > 0


def formato_landing(ruta_s3: str) -> str:
    """csv o jsonl, según la extensión de los archivos de la partición de landing."""
    bucket_s3, _, prefijo = ruta_s3.removeprefix("s3://").partition("/")
    paginas = boto3.client("s3").get_paginator("list_objects_v2").paginate(Bucket=bucket_s3, Prefix=prefijo)
    extensiones = {
        objeto["Key"].rsplit(".", 1)[-1].lower()
        for pagina in paginas
        for objeto in pagina.get("Contents", [])
        if not objeto["Key"].endswith("/")
    }
    if not extensiones:
        raise RuntimeError(f"No hay archivos en {ruta_s3}: revisa --fuente, --entidades y --fecha_ingesta.")
    if extensiones == {"csv"}:
        return "csv"
    if extensiones <= {"jsonl", "json"}:
        return "jsonl"
    raise RuntimeError(f"{ruta_s3} tiene archivos de formatos distintos o no soportados: {sorted(extensiones)}")


def leer_landing(ruta_origen: str, formato: str):
    """Lee la partición de landing como texto, sin inferir tipos."""
    if formato == "csv":
        return (
            spark.read.option("header", True)
            .option("escape", '"')
            .option("inferSchema", False)  # bronze guarda el dato crudo como texto
            .csv(ruta_origen)
        )
    datos_json = spark.read.option("primitivesAsString", True).json(ruta_origen)
    # detalle y pagos llegan como listas anidadas: se guardan como texto JSON, conservando los null
    for campo in datos_json.schema.fields:
        if isinstance(campo.dataType, (ArrayType, MapType, StructType)):
            datos_json = datos_json.withColumn(
                campo.name, F.to_json(F.col(campo.name), {"ignoreNullFields": "false"})
            )
    return datos_json


entidades = [nombre.strip() for nombre in parametros["entidades"].split(",") if nombre.strip()]
rutas_destino = {entidad: f"s3://{bucket}/bronze/{entidad}/fuente={fuente}/lote={lote}/" for entidad in entidades}

# Se revisan todas las entidades antes de escribir, para no dejar un lote a medias
entidades_ya_cargadas = [entidad for entidad, ruta in rutas_destino.items() if particion_existe(ruta)]
if entidades_ya_cargadas:
    raise RuntimeError(
        f"Bronze ya tiene el lote {lote} (fuente={fuente}) para {entidades_ya_cargadas}. "
        "Bronze no se sobrescribe: usa otro lote o, si de verdad hay que repetirlo, "
        "borra antes esa partición en S3."
    )

filas_por_entidad = {}
for entidad, ruta_destino in rutas_destino.items():
    ruta_origen = f"s3://{bucket}/landing/{entidad}/fuente={fuente}/fecha_ingesta={fecha_ingesta}/"
    formato = formato_landing(ruta_origen)
    datos_landing = leer_landing(ruta_origen, formato)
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

    datos_bronze.write.mode("append").option("compression", "snappy").parquet(ruta_destino)
    filas_escritas = spark.read.parquet(ruta_destino).count()
    filas_por_entidad[entidad] = filas_escritas
    logger.info("%s (%s): %d filas -> %s", entidad, formato, filas_escritas, ruta_destino)

logger.info("Resumen: %s", filas_por_entidad)
job.commit()
