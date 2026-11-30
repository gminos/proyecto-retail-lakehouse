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

args = getResolvedOptions(sys.argv, ["JOB_NAME", "bucket", "secret_name", "entidades", "fecha_ingesta"])

sc = SparkContext.getOrCreate()
glue = GlueContext(sc)
spark = glue.spark_session
# Las fechas de Neon son TIMESTAMPTZ: se escriben en UTC con su offset explícito
spark.conf.set("spark.sql.session.timeZone", "UTC")
job = Job(glue)
job.init(args["JOB_NAME"], args)

fecha = args["fecha_ingesta"]
if fecha == "auto":
    fecha = datetime.now(ZoneInfo("America/Bogota")).strftime("%Y-%m-%d")


def leer_conexion(secret_name: str) -> dict:
    """Lee la conexión desde Secrets Manager en tiempo de ejecución (nunca en el código ni en Git)."""
    valor = boto3.client("secretsmanager").get_secret_value(SecretId=secret_name)["SecretString"]
    conexion = json.loads(valor)
    faltan = {"host", "dbname", "username", "password"} - conexion.keys()
    if faltan:
        raise ValueError(f"Al secreto {secret_name} le faltan los campos {sorted(faltan)}")
    if conexion.get("sslmode", "require") not in ("require", "verify-ca", "verify-full"):
        raise ValueError("La conexión a Neon exige TLS: sslmode debe ser require, verify-ca o verify-full")
    return conexion


conexion = leer_conexion(args["secret_name"])
# Se lee con el lector JDBC de Spark y no con create_dynamic_frame: el conector de Glue
# le pega "?OpenSourceSubProtocolOverride=true" a la URL y rompe el sslmode de Neon.
# El driver 42.7 envía SNI, así que Neon identifica el endpoint por el host.
jdbc_url = (
    f"jdbc:postgresql://{conexion['host']}:{conexion.get('port', 5432)}/{conexion['dbname']}"
    f"?sslmode={conexion.get('sslmode', 'require')}"
)
props = {
    "user": conexion["username"],
    "password": conexion["password"],
    "driver": "org.postgresql.Driver",
    "fetchsize": "10000",
}
logger.info("Conectando a %s con el rol %s", conexion["host"], conexion["username"])

# Tablas grandes: lectura paralela en 8 particiones por módulo de una columna bigint
PARTICION_COL = {"factura": "numero", "detalle_factura": "numero", "pago_factura": "numero"}
N_PARTICIONES = 8

resumen = {}
for tabla in [t.strip() for t in args["entidades"].split(",") if t.strip()]:
    col = PARTICION_COL.get(tabla)
    predicados = [f"mod({col}, {N_PARTICIONES}) = {i}" for i in range(N_PARTICIONES)] if col else None
    df = spark.read.jdbc(jdbc_url, f"retail.{tabla}", predicates=predicados, properties=props)

    destino = f"s3://{args['bucket']}/landing/{tabla}/fuente=neon/fecha_ingesta={fecha}/"
    (
        df.write.mode("overwrite")
        .option("header", True)
        .option("timestampFormat", "yyyy-MM-dd HH:mm:ssXXX")
        .option("dateFormat", "yyyy-MM-dd")
        .option("escape", '"')
        .csv(destino)
    )
    n = spark.read.option("header", True).option("escape", '"').csv(destino).count()
    resumen[tabla] = n
    logger.info("%s: %d filas -> %s", tabla, n, destino)

logger.info("Resumen: %s", resumen)
job.commit()
