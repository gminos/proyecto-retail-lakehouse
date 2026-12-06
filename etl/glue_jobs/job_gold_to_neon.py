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
tocar. Al final se vacían las tablas de paso y se recalculan, en una transacción, las tablas
preagregadas que lee la API (agg_*, ver comun/agregados_neon.py).

El SQL está en comun/sql_neon.py y comun/agregados_neon.py, y la conexión en comun/conexion_neon.py.

El esquema lo crea el rol dueño (etl/sql/neon_dw_esquema.sql con scripts/configurar_neon_dw.sh);
este job se conecta con el rol ceiba_cargador, que solo puede leer y escribir filas en gold y
usar el esquema carga.

Parámetros (valores por defecto en Terraform):
  --bucket
  --secret_name       secreto con la conexión del rol ceiba_cargador (JSON)
  --catalogo_iceberg  nombre del catálogo Iceberg en Spark (glue_catalog)
  --base_gold         base de gold en el Glue Data Catalog (ceiba_gold)
  --esquema_destino   esquema de la estrella en Neon dw (gold)
  --esquema_paso      esquema de las tablas de paso en Neon dw (carga)
"""
from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from comun.agregados_neon import AGREGADOS, construir_sentencias_para_refrescar_agregados
from comun.conexion_neon import (
    ConexionSqlNeon,
    construir_propiedades_jdbc,
    construir_url_jdbc_postgres,
    leer_conexion_neon_desde_secreto,
)
from comun.glue import (
    configurar_logs_del_job,
    iniciar_job_glue,
    leer_parametros_del_job,
)
from comun.iceberg import crear_configuracion_spark_con_iceberg
from comun.sql_neon import (
    construir_filtro_de_un_mes_por_llave_de_fecha,
    construir_sql_borrar_filas_que_ya_no_estan,
    construir_sql_borrar_meses_que_ya_no_estan,
    construir_sql_upsert,
)

logger = configurar_logs_del_job("job_gold_to_neon")

parametros = leer_parametros_del_job(
    ["bucket", "secret_name", "catalogo_iceberg", "base_gold", "esquema_destino", "esquema_paso"]
)
CATALOGO = parametros["catalogo_iceberg"]
BASE_GOLD = parametros["base_gold"]
ESQUEMA_DESTINO = parametros["esquema_destino"]
ESQUEMA_PASO = parametros["esquema_paso"]

spark_context, spark, job = iniciar_job_glue(
    parametros, crear_configuracion_spark_con_iceberg(CATALOGO, f"s3://{parametros['bucket']}/gold")
)

# Orden de carga: primero las dimensiones, porque los hechos las referencian.
# por_mes: se carga un mes a la vez y se borran las filas que ya no están en gold.
TABLAS = {
    "dim_fecha": {"llave": ["fecha_key"]},
    "dim_tienda": {"llave": ["tienda_key"]},
    "dim_canal": {"llave": ["canal_key"]},
    "dim_medio_pago": {"llave": ["medio_pago_key"]},
    "dim_producto": {"llave": ["producto_key"]},
    "dim_cliente": {"llave": ["cliente_key"]},
    # Ningún hecho las referencia, así que se borra lo que ya no esté en gold (un horario que dejó de regir).
    "dim_festivo": {"llave": ["fecha", "nombre"], "borrar_faltantes": True},
    "dim_horario_tienda": {"llave": ["tienda_key", "dia_semana"], "borrar_faltantes": True},
    "fact_meta_venta": {"llave": ["tienda_key", "anio", "mes"], "borrar_faltantes": True},
    "fact_venta_linea": {"llave": ["factura_key", "linea"], "por_mes": True},
    "fact_pago": {"llave": ["factura_key", "secuencia"], "por_mes": True},
}

conexion = leer_conexion_neon_desde_secreto(parametros["secret_name"])
# reWriteBatchedInserts: el driver agrupa los INSERT del lote, mucho menos ida y vuelta
url_jdbc = construir_url_jdbc_postgres(conexion, "reWriteBatchedInserts=true")
propiedades_jdbc = construir_propiedades_jdbc(conexion, batchsize="5000")
neon_dw = ConexionSqlNeon(spark_context, url_jdbc, conexion)
logger.info("Conectando a %s con el rol %s", conexion["host"], conexion["username"])


def escribir_en_tabla_de_paso(tabla: str, datos: DataFrame):
    """Vacía carga.<tabla> y escribe las filas (la crea la primera vez)."""
    (
        datos.coalesce(2)
        .write.mode("overwrite")
        .option("truncate", "true")
        .jdbc(url_jdbc, f"{ESQUEMA_PASO}.{tabla}", properties=propiedades_jdbc)
    )


def cargar_tabla_en_neon_dw(
    tabla: str, datos: DataFrame, llave: list[str], borrar_faltantes: bool, filtro: str = "true"
) -> tuple[int, int]:
    """Tabla de paso + upsert (y, si se pide, borrado de las filas que ya no están) en una transacción.
    Devuelve (filas insertadas o actualizadas, filas borradas)."""
    escribir_en_tabla_de_paso(tabla, datos)
    sentencias = [construir_sql_upsert(ESQUEMA_DESTINO, ESQUEMA_PASO, tabla, datos.columns, llave)]
    if borrar_faltantes:
        sentencias.insert(
            0, construir_sql_borrar_filas_que_ya_no_estan(ESQUEMA_DESTINO, ESQUEMA_PASO, tabla, llave, filtro)
        )
    filas_afectadas = neon_dw.ejecutar_sentencias_en_una_transaccion(sentencias)
    return filas_afectadas[-1], (filas_afectadas[0] if borrar_faltantes else 0)


def cargar_tabla_en_neon_dw_mes_a_mes(tabla: str, datos: DataFrame, llave: list[str]) -> tuple[int, int]:
    """Un mes a la vez; al final borra los meses que quedaron en Neon pero ya no existen en gold."""
    meses = sorted((fila["anio"], fila["mes"]) for fila in datos.select("anio", "mes").distinct().collect())
    total_escritas = total_borradas = 0
    for anio, mes in meses:
        datos_mes = datos.filter((F.col("anio") == anio) & (F.col("mes") == mes)).drop("anio", "mes")
        filtro_del_mes = construir_filtro_de_un_mes_por_llave_de_fecha(anio, mes)
        filas_escritas, filas_borradas = cargar_tabla_en_neon_dw(
            tabla, datos_mes, llave, borrar_faltantes=True, filtro=filtro_del_mes
        )
        logger.info("%s %04d-%02d: %d insertadas o actualizadas, %d borradas",
                    tabla, anio, mes, filas_escritas, filas_borradas)
        total_escritas += filas_escritas
        total_borradas += filas_borradas
    (filas_de_otros_meses,) = neon_dw.ejecutar_sentencias_en_una_transaccion(
        [construir_sql_borrar_meses_que_ya_no_estan(ESQUEMA_DESTINO, tabla, meses)]
    )
    return total_escritas, total_borradas + filas_de_otros_meses


def verificar_filas_de_neon_contra_gold(tabla: str):
    """Las dimensiones nunca se borran en Neon, así que pueden tener filas de más; los hechos no."""
    filas_neon = int(neon_dw.consultar_un_valor(f"select count(*) from {ESQUEMA_DESTINO}.{tabla}"))
    filas_gold = spark.table(f"{CATALOGO}.{BASE_GOLD}.{tabla}").count()
    logger.info("%s · Neon %d filas, gold %d", tabla, filas_neon, filas_gold)
    no_cuadra = filas_neon < filas_gold if tabla.startswith("dim_") else filas_neon != filas_gold
    if no_cuadra:
        raise ValueError(f"{tabla}: Neon tiene {filas_neon} filas y gold {filas_gold}")


# Las tablas de paso se recrean en cada corrida (el primer write las crea con las columnas de gold y los
# siguientes solo las vacían): así una columna nueva en gold no choca con una tabla de paso vieja.
neon_dw.ejecutar_sentencias_en_una_transaccion(
    [f"drop table if exists {ESQUEMA_PASO}.{nombre_tabla}" for nombre_tabla in TABLAS]
)

for nombre_tabla, definicion in TABLAS.items():
    datos_gold = spark.table(f"{CATALOGO}.{BASE_GOLD}.{nombre_tabla}")
    if definicion.get("por_mes"):
        datos_gold = datos_gold.cache()
        escritas, borradas = cargar_tabla_en_neon_dw_mes_a_mes(nombre_tabla, datos_gold, definicion["llave"])
        datos_gold.unpersist()
    else:
        escritas, borradas = cargar_tabla_en_neon_dw(
            nombre_tabla, datos_gold, definicion["llave"], borrar_faltantes=definicion.get("borrar_faltantes", False)
        )
    logger.info("%s: %d insertadas o actualizadas, %d borradas", nombre_tabla, escritas, borradas)
    verificar_filas_de_neon_contra_gold(nombre_tabla)

# Las tablas de paso quedan vacías para no ocupar espacio en el plan gratuito de Neon.
neon_dw.ejecutar_sentencias_en_una_transaccion(
    [f"truncate table {ESQUEMA_PASO}.{nombre_tabla}" for nombre_tabla in TABLAS]
)

# Tablas preagregadas de la API: se recalculan con lo que acaba de quedar en Neon, todas en una transacción.
filas_por_agregado = neon_dw.ejecutar_sentencias_en_una_transaccion(
    construir_sentencias_para_refrescar_agregados(ESQUEMA_DESTINO)
)
for tabla_agregada, filas in zip(AGREGADOS, filas_por_agregado[1::2]):
    logger.info("%s: %d filas", tabla_agregada, filas)

logger.info(
    "Tamaño de Neon dw: %s", neon_dw.consultar_un_valor("select pg_size_pretty(pg_database_size(current_database()))")
)
job.commit()
