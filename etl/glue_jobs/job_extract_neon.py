"""
job_extract_neon · Glue 5.0 (PySpark)

Carga FULL del Neon OLTP (esquema retail) a la capa landing, tal cual llega, en CSV:
  s3://<bucket>/landing/<tabla>/fuente=neon/fecha_ingesta=YYYY-MM-DD/part-*.csv

Parámetros:
  --bucket         bucket del lakehouse
  --secret_name    secreto de Secrets Manager con la conexión en JSON
                   {"host", "port", "dbname", "username", "password", "sslmode"}
                   (rol de solo lectura ceiba_lector, ver scripts/configurar_lector_neon.sh)
  --esquema_origen esquema de Neon con las tablas (retail)
  --entidades      tablas separadas por coma
  --fecha_ingesta  AAAA-MM-DD, decidida por quien lanza la corrida (Step Functions o carga_full.sh)

Landing solo agrega: cada ingesta queda en su propia partición fecha_ingesta= y nunca se
sobrescribe una anterior. Si alguna de las tablas ya tiene esa partición, el job falla antes de
escribir nada. Para repetir una carga a propósito hay que borrar antes esa partición en S3.
"""
from comun.conexion_neon import (
    construir_propiedades_jdbc,
    construir_url_jdbc_postgres,
    leer_conexion_neon_desde_secreto,
)
from comun.glue import (
    configurar_logs_del_job,
    iniciar_job_glue,
    leer_parametros_del_job,
)
from comun.parametros import separar_lista_por_comas, validar_fecha_ingesta
from comun.s3 import ruta_s3_tiene_archivos

logger = configurar_logs_del_job("job_extract_neon")

# Formato de los CSV que escribe este job en landing (contrato con job_to_bronze y silver):
# instantes con su offset explícito y fechas en ISO (patrones de Spark)
FORMATO_MARCA_TIEMPO = "yyyy-MM-dd HH:mm:ssXXX"
FORMATO_FECHA = "yyyy-MM-dd"

parametros = leer_parametros_del_job(["bucket", "secret_name", "esquema_origen", "entidades", "fecha_ingesta"])
spark_context, spark, job = iniciar_job_glue(parametros)
# Las fechas de Neon son TIMESTAMPTZ: se escriben en UTC con su offset explícito
spark.conf.set("spark.sql.session.timeZone", "UTC")

fecha_ingesta = validar_fecha_ingesta(parametros["fecha_ingesta"])
conexion = leer_conexion_neon_desde_secreto(parametros["secret_name"])
url_jdbc = construir_url_jdbc_postgres(conexion)
propiedades_jdbc = construir_propiedades_jdbc(conexion, fetchsize="10000")
logger.info("Conectando a %s con el rol %s", conexion["host"], conexion["username"])

# Una sola consulta (una partición) por tabla. Partir con mod(numero, N) obligaba a Neon a
# recorrer la tabla completa en cada partición (no hay índice sobre esa expresión) y con 2 workers
# G.1X solo hay 4 núcleos ejecutando. Para ~620 MB, leer cada tabla una vez es lo más eficiente.
tablas = separar_lista_por_comas(parametros["entidades"])
rutas_destino = {
    tabla: f"s3://{parametros['bucket']}/landing/{tabla}/fuente=neon/fecha_ingesta={fecha_ingesta}/"
    for tabla in tablas
}

# Se revisan todas las tablas antes de escribir, para no dejar una carga a medias
tablas_ya_cargadas = [tabla for tabla, ruta in rutas_destino.items() if ruta_s3_tiene_archivos(ruta)]
if tablas_ya_cargadas:
    raise RuntimeError(
        f"Landing ya tiene la partición fecha_ingesta={fecha_ingesta} para {tablas_ya_cargadas}. "
        "Landing no se sobrescribe: usa otra fecha o, si de verdad hay que repetir la carga, "
        "borra antes esa partición en S3."
    )

filas_por_tabla = {}
for tabla, ruta_destino in rutas_destino.items():
    datos_tabla = spark.read.jdbc(url_jdbc, f"{parametros['esquema_origen']}.{tabla}", properties=propiedades_jdbc)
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
