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
endpoint_id = host.split(".")[0].replace("-pooler", "")
# options=endpoint=... ayuda a clientes JDBC sin SNI a llegar al endpoint correcto de Neon
jdbc_url = f"jdbc:postgresql://{host}:{port}/{db}?sslmode=require&options=endpoint%3D{endpoint_id}"
user, password = unquote(u.username), unquote(u.password)

# Tablas grandes: lectura paralela por hash de una columna numérica
HASH_COL = {"factura": "numero", "detalle_factura": "numero", "pago_factura": "numero"}

resumen = []
for tabla in [t.strip() for t in args["entidades"].split(",") if t.strip()]:
    opts = {
        "url": jdbc_url,
        "user": user,
        "password": password,
        "dbtable": f"retail.{tabla}",
    }
    if tabla in HASH_COL:
        opts["hashexpression"] = HASH_COL[tabla]
        opts["hashpartitions"] = "8"

    df = glue.create_dynamic_frame.from_options(connection_type="postgresql", connection_options=opts).toDF()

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
