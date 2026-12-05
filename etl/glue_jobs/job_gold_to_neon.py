"""
job_gold_to_neon · Glue 5.0 (PySpark + Iceberg)

ceiba_gold (S3) -> Neon dw (segundo proyecto de Neon, esquema gold), con upsert.

Para cada tabla:
  1. Spark escribe las filas por JDBC en una tabla de paso (esquema carga), vaciándola antes.
  2. En una transacción de Postgres:
       - INSERT ... ON CONFLICT (llave) DO UPDATE: inserta lo nuevo y actualiza solo las filas que
         cambiaron (WHERE ... IS DISTINCT FROM), así una segunda corrida no reescribe nada;
       - en los hechos borra las filas que ya no están en gold (una factura que se anuló después
         deja de ser venta y sus líneas deben salir de Neon).
  Las dimensiones nunca se borran: los hechos las referencian con llave foránea.

Los hechos grandes (fact_venta_linea, fact_pago) se cargan un mes a la vez: la tabla de paso nunca
tiene más de un mes, así la carga cabe en el plan gratuito de Neon y cada mes queda completo o sin
tocar. Al final se vacían las tablas de paso.

El esquema lo crea el rol dueño (etl/sql/neon_dw_esquema.sql con scripts/configurar_neon_dw.sh);
este job se conecta con el rol ceiba_cargador, que solo puede leer y escribir filas en gold y
usar el esquema carga.

Parámetros:
  --bucket
  --secret_name   secreto con la conexión del rol ceiba_cargador (JSON)
"""
import json
import logging
import sys

import boto3
from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.conf import SparkConf
from pyspark.context import SparkContext
from pyspark.sql import DataFrame
from pyspark.sql import functions as F

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger("ceiba.job_gold_to_neon")

parametros = getResolvedOptions(sys.argv, ["JOB_NAME", "bucket", "secret_name"])

CATALOGO = "glue_catalog"
BASE_GOLD = "ceiba_gold"
ESQUEMA_DESTINO = "gold"
ESQUEMA_PASO = "carga"

configuracion_spark = (
    SparkConf()
    .set("spark.sql.extensions", "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions")
    .set(f"spark.sql.catalog.{CATALOGO}", "org.apache.iceberg.spark.SparkCatalog")
    .set(f"spark.sql.catalog.{CATALOGO}.catalog-impl", "org.apache.iceberg.aws.glue.GlueCatalog")
    .set(f"spark.sql.catalog.{CATALOGO}.io-impl", "org.apache.iceberg.aws.s3.S3FileIO")
    .set(f"spark.sql.catalog.{CATALOGO}.warehouse", f"s3://{parametros['bucket']}/gold")
    .set("spark.sql.session.timeZone", "UTC")
)
spark_context = SparkContext.getOrCreate(conf=configuracion_spark)
glue_context = GlueContext(spark_context)
spark = glue_context.spark_session
job = Job(glue_context)
job.init(parametros["JOB_NAME"], parametros)

# Orden de carga: primero las dimensiones, porque los hechos las referencian.
# por_mes: se carga un mes a la vez y se borran las filas que ya no están en gold.
TABLAS = {
    "dim_fecha": {"llave": ["fecha_key"]},
    "dim_tienda": {"llave": ["tienda_key"]},
    "dim_canal": {"llave": ["canal_key"]},
    "dim_medio_pago": {"llave": ["medio_pago_key"]},
    "dim_producto": {"llave": ["producto_key"]},
    "dim_cliente": {"llave": ["cliente_key"]},
    "fact_meta_venta": {"llave": ["tienda_key", "anio", "mes"], "borrar_faltantes": True},
    "fact_venta_linea": {"llave": ["factura_key", "linea"], "por_mes": True},
    "fact_pago": {"llave": ["factura_key", "secuencia"], "por_mes": True},
}


def leer_conexion(secret_name: str) -> dict:
    """Lee la conexión desde Secrets Manager en tiempo de ejecución (nunca en el código ni en Git)."""
    conexion = json.loads(boto3.client("secretsmanager").get_secret_value(SecretId=secret_name)["SecretString"])
    campos_faltantes = {"host", "dbname", "username", "password"} - conexion.keys()
    if campos_faltantes:
        raise ValueError(f"Al secreto {secret_name} le faltan los campos {sorted(campos_faltantes)}")
    if conexion.get("sslmode", "require") not in ("require", "verify-ca", "verify-full"):
        raise ValueError("La conexión a Neon exige TLS: sslmode debe ser require, verify-ca o verify-full")
    return conexion


conexion = leer_conexion(parametros["secret_name"])
jdbc_url = (
    f"jdbc:postgresql://{conexion['host']}:{conexion.get('port', 5432)}/{conexion['dbname']}"
    f"?sslmode={conexion.get('sslmode', 'require')}"
    "&reWriteBatchedInserts=true"  # el driver agrupa los INSERT del lote: mucho menos ida y vuelta
)
propiedades_jdbc = {
    "user": conexion["username"],
    "password": conexion["password"],
    "driver": "org.postgresql.Driver",
    "batchsize": "5000",
}
logger.info("Conectando a %s con el rol %s", conexion["host"], conexion["username"])


def abrir_conexion_sql():
    """Conexión JDBC desde el driver de Spark para correr SQL (upsert, borrado) en una transacción."""
    propiedades = spark_context._jvm.java.util.Properties()
    propiedades.setProperty("user", conexion["username"])
    propiedades.setProperty("password", conexion["password"])
    conexion_sql = spark_context._jvm.org.postgresql.Driver().connect(jdbc_url, propiedades)
    conexion_sql.setAutoCommit(False)
    return conexion_sql


def ejecutar_en_transaccion(sentencias: list[str]) -> list[int]:
    """Corre las sentencias en una sola transacción y devuelve las filas afectadas por cada una."""
    conexion_sql = abrir_conexion_sql()
    try:
        sentencia = conexion_sql.createStatement()
        filas_afectadas = [sentencia.executeUpdate(sql) for sql in sentencias]
        conexion_sql.commit()
        return filas_afectadas
    except Exception:
        conexion_sql.rollback()
        raise
    finally:
        conexion_sql.close()


def consultar_valor(sql: str):
    conexion_sql = abrir_conexion_sql()
    try:
        resultado = conexion_sql.createStatement().executeQuery(sql)
        resultado.next()
        return resultado.getString(1)
    finally:
        conexion_sql.close()


def escribir_tabla_de_paso(tabla: str, datos: DataFrame):
    """Vacía carga.<tabla> y escribe las filas (la crea la primera vez)."""
    (
        datos.coalesce(2)
        .write.mode("overwrite")
        .option("truncate", "true")
        .jdbc(jdbc_url, f"{ESQUEMA_PASO}.{tabla}", properties=propiedades_jdbc)
    )


def sql_upsert(tabla: str, columnas: list[str], llave: list[str]) -> str:
    lista_columnas = ", ".join(columnas)
    columnas_no_llave = [columna for columna in columnas if columna not in llave]
    asignaciones = ", ".join(f"{columna} = excluded.{columna}" for columna in columnas_no_llave)
    actuales = ", ".join(f"destino.{columna}" for columna in columnas_no_llave)
    nuevas = ", ".join(f"excluded.{columna}" for columna in columnas_no_llave)
    return (
        f"insert into {ESQUEMA_DESTINO}.{tabla} as destino ({lista_columnas}) "
        f"select {lista_columnas} from {ESQUEMA_PASO}.{tabla} "
        f"on conflict ({', '.join(llave)}) do update set {asignaciones} "
        f"where (row({actuales})) is distinct from (row({nuevas}))"
    )


def sql_borrar_faltantes(tabla: str, llave: list[str], filtro: str = "true") -> str:
    """Borra de gold en Neon las filas (dentro del filtro) que ya no están en la tabla de paso."""
    cruce = " and ".join(f"origen.{columna} = destino.{columna}" for columna in llave)
    return (
        f"delete from {ESQUEMA_DESTINO}.{tabla} destino where {filtro} "
        f"and not exists (select 1 from {ESQUEMA_PASO}.{tabla} origen where {cruce})"
    )


def cargar(tabla: str, datos: DataFrame, llave: list[str], borrar_faltantes: bool, filtro: str = "true"):
    escribir_tabla_de_paso(tabla, datos)
    sentencias = [sql_upsert(tabla, datos.columns, llave)]
    if borrar_faltantes:
        sentencias.insert(0, sql_borrar_faltantes(tabla, llave, filtro))
    filas_afectadas = ejecutar_en_transaccion(sentencias)
    filas_escritas = filas_afectadas[-1]
    filas_borradas = filas_afectadas[0] if borrar_faltantes else 0
    return filas_escritas, filas_borradas


def cargar_por_mes(tabla: str, datos: DataFrame, llave: list[str]):
    """Un mes a la vez. fecha_key es AAAAMMDD, así que el mes es fecha_key / 100 (AAAAMM)."""
    meses = sorted(
        (fila["anio"], fila["mes"]) for fila in datos.select("anio", "mes").distinct().collect()
    )
    total_escritas = total_borradas = 0
    for anio, mes in meses:
        datos_mes = datos.filter((F.col("anio") == anio) & (F.col("mes") == mes)).drop("anio", "mes")
        desde, hasta = anio * 10000 + mes * 100, anio * 10000 + mes * 100 + 99
        filas_escritas, filas_borradas = cargar(
            tabla, datos_mes, llave, borrar_faltantes=True,
            filtro=f"destino.fecha_key between {desde} and {hasta}",
        )
        logger.info("%s %04d-%02d: %d insertadas o actualizadas, %d borradas",
                    tabla, anio, mes, filas_escritas, filas_borradas)
        total_escritas += filas_escritas
        total_borradas += filas_borradas
    # Meses que quedaron en Neon pero ya no existen en gold
    meses_cargados = ", ".join(str(anio * 100 + mes) for anio, mes in meses) or "0"
    (filas_otros_meses,) = ejecutar_en_transaccion([
        f"delete from {ESQUEMA_DESTINO}.{tabla} where fecha_key / 100 not in ({meses_cargados})"
    ])
    return total_escritas, total_borradas + filas_otros_meses


for nombre_tabla, definicion in TABLAS.items():
    datos_gold = spark.table(f"{CATALOGO}.{BASE_GOLD}.{nombre_tabla}")
    if definicion.get("por_mes"):
        datos_gold = datos_gold.cache()
        escritas, borradas = cargar_por_mes(nombre_tabla, datos_gold, definicion["llave"])
        datos_gold.unpersist()
    else:
        escritas, borradas = cargar(
            nombre_tabla, datos_gold, definicion["llave"], borrar_faltantes=definicion.get("borrar_faltantes", False)
        )
    filas_neon = int(consultar_valor(f"select count(*) from {ESQUEMA_DESTINO}.{nombre_tabla}"))
    filas_gold = spark.table(f"{CATALOGO}.{BASE_GOLD}.{nombre_tabla}").count()
    logger.info("%s: %d insertadas o actualizadas, %d borradas · Neon %d filas, gold %d",
                nombre_tabla, escritas, borradas, filas_neon, filas_gold)
    # Las dimensiones nunca se borran en Neon, así que pueden tener filas de más; los hechos no.
    faltan_filas = filas_neon < filas_gold if nombre_tabla.startswith("dim_") else filas_neon != filas_gold
    if faltan_filas:
        raise ValueError(f"{nombre_tabla}: Neon tiene {filas_neon} filas y gold {filas_gold}")

# Las tablas de paso quedan vacías para no ocupar espacio en el plan gratuito de Neon.
ejecutar_en_transaccion([f"truncate table {ESQUEMA_PASO}.{nombre_tabla}" for nombre_tabla in TABLAS])
logger.info("Tamaño de Neon dw: %s", consultar_valor("select pg_size_pretty(pg_database_size(current_database()))"))
job.commit()
