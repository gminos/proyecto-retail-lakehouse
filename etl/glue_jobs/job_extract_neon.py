"""
job_extract_neon · Glue 5.0 (PySpark)

Carga FULL del Neon OLTP (esquema retail) a la capa landing, tal cual llega, en CSV:
  s3://<bucket>/landing/<tabla>/fuente=neon/fecha_ingesta=YYYY-MM-DD/part-*.csv

Parámetros:
  --bucket         bucket del lakehouse
  --secret_name    secreto de Secrets Manager con la conexión en JSON
                   {"host", "port", "dbname", "username", "password", "sslmode"}
                   (rol de solo lectura ceiba_lector, ver scripts/configurar_lector_neon.sh)
  --entidades      tablas separadas por coma
  --fecha_ingesta  YYYY-MM-DD o "auto" (= hoy en hora de Colombia)

Landing solo agrega: cada ingesta queda en su propia partición fecha_ingesta= y nunca se
sobrescribe una anterior. Si alguna de las tablas ya tiene esa partición, el job falla antes de
escribir nada. Para repetir una carga a propósito hay que borrar antes esa partición en S3.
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
logger = logging.getLogger("ceiba.job_extract_neon")

# Formatos y zona horaria en variables, no sueltos donde se usan
ZONA_HORARIA = "America/Bogota"
FORMATO_FECHA_INGESTA = "%Y-%m-%d"  # Python (strftime): nombre de la partición fecha_ingesta=
# Spark (CSV de landing): instantes con su offset explícito y fechas en ISO
FORMATO_MARCA_TIEMPO = "yyyy-MM-dd HH:mm:ssXXX"
FORMATO_FECHA = "yyyy-MM-dd"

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
    fecha_ingesta = datetime.now(ZoneInfo(ZONA_HORARIA)).strftime(FORMATO_FECHA_INGESTA)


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



def particion_existe(ruta_s3: str) -> bool:
    """True si ya hay al menos un archivo bajo esa ruta de S3."""
    bucket, _, prefijo = ruta_s3.removeprefix("s3://").partition("/")
    respuesta = boto3.client("s3").list_objects_v2(Bucket=bucket, Prefix=prefijo, MaxKeys=1)
    return respuesta.get("KeyCount", 0) > 0


tablas = [nombre.strip() for nombre in parametros["entidades"].split(",") if nombre.strip()]
rutas_destino = {
    tabla: f"s3://{parametros['bucket']}/landing/{tabla}/fuente=neon/fecha_ingesta={fecha_ingesta}/"
    for tabla in tablas
}

# Se revisan todas las tablas antes de escribir, para no dejar una carga a medias
tablas_ya_cargadas = [tabla for tabla, ruta in rutas_destino.items() if particion_existe(ruta)]
if tablas_ya_cargadas:
    raise RuntimeError(
        f"Landing ya tiene la partición fecha_ingesta={fecha_ingesta} para {tablas_ya_cargadas}. "
        "Landing no se sobrescribe: usa otra fecha o, si de verdad hay que repetir la carga, "
        "borra antes esa partición en S3."
    )

filas_por_tabla = {}
for tabla, ruta_destino in rutas_destino.items():
    datos_tabla = spark.read.jdbc(jdbc_url, f"retail.{tabla}", properties=propiedades_jdbc)
    (
        datos_tabla.write.mode("append")
        .option("header", True)
        .option("timestampFormat", FORMATO_MARCA_TIEMPO)
        .option("dateFormat", FORMATO_FECHA)
        .option("escape", '"')
        .csv(ruta_destino)
    )
    filas_escritas = spark.read.option("header", True).option("escape", '"').csv(ruta_destino).count()
    filas_por_tabla[tabla] = filas_escritas
    logger.info("%s: %d filas -> %s", tabla, filas_escritas, ruta_destino)

logger.info("Resumen: %s", filas_por_tabla)
job.commit()
