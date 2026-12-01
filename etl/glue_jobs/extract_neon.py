"""
extract_neon · Glue 5.0 (PySpark)

Carga FULL del Neon OLTP (esquema retail) a la capa landing, tal cual llega, en CSV:
  s3://<bucket>/landing/<tabla>/fuente=neon/fecha_ingesta=YYYY-MM-DD/part-*.csv

Parámetros:
  --bucket         bucket del lakehouse
  --secret_name    secreto de Secrets Manager con la conexión en JSON
                   {"host", "port", "dbname", "username", "password", "sslmode"}
                   (rol de solo lectura ceiba_lector, ver scripts/configurar_lector_neon.sh)
  --entidades      tablas separadas por coma
  --fecha_ingesta  YYYY-MM-DD o "auto" (= hoy en hora de Colombia)
"""
import json
import logging
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import boto3
from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger("ceiba.extract_neon")

parametros = getResolvedOptions(sys.argv, ["JOB_NAME", "bucket", "secret_name", "entidades", "fecha_ingesta"])

spark_context = SparkContext.getOrCreate()
glue_context = GlueContext(spark_context)
spark = glue_context.spark_session
# Las fechas de Neon son TIMESTAMPTZ: se escriben en UTC con su offset explícito
spark.conf.set("spark.sql.session.timeZone", "UTC")
job = Job(glue_context)
job.init(parametros["JOB_NAME"], parametros)

fecha_ingesta = parametros["fecha_ingesta"]
if fecha_ingesta == "auto":
    fecha_ingesta = datetime.now(ZoneInfo("America/Bogota")).strftime("%Y-%m-%d")


def leer_conexion(secret_name: str) -> dict:
    """Lee la conexión desde Secrets Manager en tiempo de ejecución (nunca en el código ni en Git)."""
    secreto_json = boto3.client("secretsmanager").get_secret_value(SecretId=secret_name)["SecretString"]
    conexion = json.loads(secreto_json)
    campos_faltantes = {"host", "dbname", "username", "password"} - conexion.keys()
    if campos_faltantes:
        raise ValueError(f"Al secreto {secret_name} le faltan los campos {sorted(campos_faltantes)}")
    if conexion.get("sslmode", "require") not in ("require", "verify-ca", "verify-full"):
        raise ValueError("La conexión a Neon exige TLS: sslmode debe ser require, verify-ca o verify-full")
    return conexion


conexion = leer_conexion(parametros["secret_name"])
# Se lee con el lector JDBC de Spark y no con create_dynamic_frame: el conector de Glue
# le pega "?OpenSourceSubProtocolOverride=true" a la URL y rompe el sslmode de Neon.
# El driver 42.7 envía SNI, así que Neon identifica el endpoint por el host.
jdbc_url = (
    f"jdbc:postgresql://{conexion['host']}:{conexion.get('port', 5432)}/{conexion['dbname']}"
    f"?sslmode={conexion.get('sslmode', 'require')}"
)
propiedades_jdbc = {
    "user": conexion["username"],
    "password": conexion["password"],
    "driver": "org.postgresql.Driver",
    "fetchsize": "10000",
}
logger.info("Conectando a %s con el rol %s", conexion["host"], conexion["username"])

# Una sola consulta (una partición) por tabla. Partir con mod(numero, N) obligaba a Neon a
# recorrer la tabla completa en cada partición (no hay índice sobre esa expresión) y con 2 workers
# G.1X solo hay 4 núcleos ejecutando. Para ~620 MB, leer cada tabla una vez es lo más eficiente.

filas_por_tabla = {}
for tabla in [nombre.strip() for nombre in parametros["entidades"].split(",") if nombre.strip()]:
    datos_tabla = spark.read.jdbc(jdbc_url, f"retail.{tabla}", properties=propiedades_jdbc)

    ruta_destino = f"s3://{parametros['bucket']}/landing/{tabla}/fuente=neon/fecha_ingesta={fecha_ingesta}/"
    (
        datos_tabla.write.mode("overwrite")
        .option("header", True)
        .option("timestampFormat", "yyyy-MM-dd HH:mm:ssXXX")
        .option("dateFormat", "yyyy-MM-dd")
        .option("escape", '"')
        .csv(ruta_destino)
    )
    filas_escritas = spark.read.option("header", True).option("escape", '"').csv(ruta_destino).count()
    filas_por_tabla[tabla] = filas_escritas
    logger.info("%s: %d filas -> %s", tabla, filas_escritas, ruta_destino)

logger.info("Resumen: %s", filas_por_tabla)
job.commit()
