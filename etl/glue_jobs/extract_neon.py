"""
extract_neon · Glue 5.0 (PySpark)

Carga FULL del Neon OLTP (esquema retail) a la capa landing, tal cual llega, en CSV:
  s3://<bucket>/landing/<tabla>/fuente=neon/fecha_ingesta=YYYY-MM-DD/part-*.csv

Parámetros:
  --bucket         bucket del lakehouse
  --secret_name    secreto de Secrets Manager con la cadena postgresql://...?sslmode=require
  --entidades      tablas separadas por coma
  --fecha_ingesta  YYYY-MM-DD o "auto" (= hoy en hora de Colombia)
"""
import sys
from datetime import datetime
from urllib.parse import urlparse, unquote
from zoneinfo import ZoneInfo

import boto3
from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext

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

# ---- Credenciales desde Secrets Manager (nunca en el código) ----
url = boto3.client("secretsmanager").get_secret_value(SecretId=args["secret_name"])["SecretString"].strip()
u = urlparse(url)
host, port, db = u.hostname, u.port or 5432, u.path.lstrip("/")
# Se lee con el lector JDBC de Spark y no con create_dynamic_frame: el conector de Glue
# le pega "?OpenSourceSubProtocolOverride=true" a la URL y rompe el sslmode de Neon.
# El driver 42.7 envía SNI, así que Neon identifica el endpoint por el host.
jdbc_url = f"jdbc:postgresql://{host}:{port}/{db}?sslmode=require"
props = {
    "user": unquote(u.username),
    "password": unquote(u.password),
    "driver": "org.postgresql.Driver",
    "fetchsize": "10000",
}

# Tablas grandes: lectura paralela en 8 particiones por módulo de una columna bigint
PARTICION_COL = {"factura": "numero", "detalle_factura": "numero", "pago_factura": "numero"}
N_PARTICIONES = 8

resumen = []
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
    resumen.append((tabla, n))
    print(f"[extract_neon] {tabla}: {n} filas -> {destino}")

print("[extract_neon] RESUMEN", resumen)
job.commit()
