"""
job_to_gold · Glue 5.0 (PySpark + Iceberg)

silver (tablas Iceberg tipadas y sin duplicados) -> gold (modelo estrella en Iceberg, ceiba_gold).

Modelo (las funciones que lo construyen están en comun/modelo_estrella.py):
  Hechos (grano declarado)
    fact_venta_linea  una fila por línea de factura EMITIDA (las anuladas no son venta)
    fact_pago         una fila por pago de factura emitida
    fact_meta_venta   una fila por tienda y mes
  Dimensiones (desnormalizadas)
    dim_fecha         generada aquí, con los festivos de Colombia
    dim_tienda        con zona, municipio, departamento, región y coordenadas (propias y del municipio)
    dim_producto      con categoría, categoría padre y marca
    dim_cliente       sin datos personales: el documento queda solo como hash; incluye "consumidor final"
    dim_canal, dim_medio_pago
  Referencia para el tablero
    dim_festivo         una fila por festivo, con su tipo
    dim_horario_tienda  horario vigente de cada tienda y día de la semana

Llaves sustitutas deterministas (comun/llaves_sustitutas.py): una misma tienda, producto o factura
tiene siempre la misma llave, sin importar en qué corrida o lote llegue.

Fechas y horas en hora de Colombia (America/Bogota). Los hechos van particionados por anio/mes.

Gold se recalcula completo desde silver en cada corrida (createOrReplace es atómico: quien
consulta ve la versión anterior o la nueva, nunca una a medias). Silver es la capa que guarda la
historia y el upsert; gold es una vista materializada de ella, y como las llaves son deterministas
el resultado es el mismo si silver no cambió.

Al final cuadra gold contra silver: la venta y el número de facturas emitidas deben coincidir;
si no, el job falla.

Parámetros (valores por defecto en Terraform):
  --bucket
  --catalogo_iceberg  nombre del catálogo Iceberg en Spark (glue_catalog)
  --base_silver       base de silver en el Glue Data Catalog (ceiba_silver)
  --base_gold         base de gold en el Glue Data Catalog (ceiba_gold)
  --zona_horaria      zona de las fechas y horas de gold (America/Bogota)
"""
from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from comun.glue import (
    configurar_logs_del_job,
    iniciar_job_glue,
    leer_parametros_del_job,
)
from comun.iceberg import (
    crear_configuracion_spark_con_iceberg,
    reemplazar_tabla_iceberg,
)
from comun.modelo_estrella import (
    ESTADO_FACTURA_EMITIDA,
    construir_dim_canal,
    construir_dim_cliente,
    construir_dim_fecha,
    construir_dim_festivo,
    construir_dim_horario_tienda,
    construir_dim_medio_pago,
    construir_dim_producto,
    construir_dim_tienda,
    construir_fact_meta_venta,
    construir_fact_pago,
    construir_fact_venta_linea,
    preparar_encabezados_de_facturas_emitidas,
)

logger = configurar_logs_del_job("job_to_gold")

parametros = leer_parametros_del_job(["bucket", "catalogo_iceberg", "base_silver", "base_gold", "zona_horaria"])
CATALOGO = parametros["catalogo_iceberg"]
BASE_SILVER = parametros["base_silver"]
BASE_GOLD = parametros["base_gold"]
ZONA_HORARIA = parametros["zona_horaria"]
UBICACION_GOLD = f"s3://{parametros['bucket']}/gold"
# fecha_key es AAAAMMDD por definición del modelo (Neon dw y la API dependen de eso): no es configuración
FORMATO_LLAVE_FECHA = "yyyyMMdd"  # patrón de Spark: 2026-07-14 -> 20260714

spark_context, spark, job = iniciar_job_glue(
    parametros, crear_configuracion_spark_con_iceberg(CATALOGO, UBICACION_GOLD)
)


def leer_tabla_silver(entidad: str) -> DataFrame:
    return spark.table(f"{CATALOGO}.{BASE_SILVER}.{entidad}")


def leer_tabla_gold(tabla: str) -> DataFrame:
    return spark.table(f"{CATALOGO}.{BASE_GOLD}.{tabla}")


def guardar_tabla_gold(tabla: str, datos: DataFrame, particionar_por_anio_mes: bool = False):
    filas = reemplazar_tabla_iceberg(
        datos, f"{CATALOGO}.{BASE_GOLD}.{tabla}", f"{UBICACION_GOLD}/{tabla}", particionar_por_anio_mes
    )
    logger.info("%s.%s: %d filas", BASE_GOLD, tabla, filas)


def verificar_que_la_llave_no_se_repite(tabla: str, llave: list[str]):
    repetidas = leer_tabla_gold(tabla).groupBy(*llave).count().filter("count > 1").count()
    if repetidas:
        raise ValueError(f"{tabla}: {repetidas} llaves repetidas en {llave} (¿colisión del hash?)")


def verificar_que_gold_cuadra_con_silver():
    """Facturas emitidas y venta total iguales en silver, en las líneas de gold y en los pagos de gold."""
    emitidas_silver = leer_tabla_silver("factura").filter(F.col("estado") == ESTADO_FACTURA_EMITIDA).agg(
        F.count("*").alias("facturas"), F.sum("total").alias("venta_total")
    ).first()
    ventas_gold = leer_tabla_gold("fact_venta_linea").agg(
        F.countDistinct("factura_key").alias("facturas"), F.sum("venta_total").alias("venta_total")
    ).first()
    pagos_gold = leer_tabla_gold("fact_pago").agg(F.sum("valor").alias("valor")).first()
    logger.info(
        "Cuadre · silver: %d facturas emitidas, %s · gold ventas: %d facturas, %s · gold pagos: %s",
        emitidas_silver["facturas"], emitidas_silver["venta_total"],
        ventas_gold["facturas"], ventas_gold["venta_total"], pagos_gold["valor"],
    )
    diferencias = []
    if ventas_gold["facturas"] != emitidas_silver["facturas"]:
        diferencias.append("número de facturas")
    if ventas_gold["venta_total"] != emitidas_silver["venta_total"]:
        diferencias.append("venta total de las líneas")
    if pagos_gold["valor"] != emitidas_silver["venta_total"]:
        diferencias.append("valor de los pagos")
    if diferencias:
        raise ValueError(f"Gold no cuadra con silver en: {', '.join(diferencias)}")


# Dimensiones: tabla de gold -> (cómo se construye, llave)
DIMENSIONES = {
    "dim_fecha": (
        lambda: construir_dim_fecha(
            leer_tabla_silver("factura"), leer_tabla_silver("festivos_colombia"), ZONA_HORARIA, FORMATO_LLAVE_FECHA
        ),
        ["fecha_key"],
    ),
    "dim_tienda": (
        lambda: construir_dim_tienda(
            leer_tabla_silver("tienda"), leer_tabla_silver("zona_comercial"), leer_tabla_silver("divipola_geografia")
        ),
        ["tienda_key"],
    ),
    "dim_festivo": (
        lambda: construir_dim_festivo(leer_tabla_silver("festivos_colombia"), FORMATO_LLAVE_FECHA),
        ["fecha", "nombre"],
    ),
    "dim_horario_tienda": (
        lambda: construir_dim_horario_tienda(leer_tabla_silver("horario_tienda"), leer_tabla_silver("tienda")),
        ["tienda_key", "dia_semana"],
    ),
    "dim_canal": (lambda: construir_dim_canal(leer_tabla_silver("canal_venta")), ["canal_key"]),
    "dim_medio_pago": (lambda: construir_dim_medio_pago(leer_tabla_silver("medio_pago")), ["medio_pago_key"]),
    "dim_producto": (
        lambda: construir_dim_producto(
            leer_tabla_silver("producto"), leer_tabla_silver("categoria"), leer_tabla_silver("marca")
        ),
        ["producto_key"],
    ),
    "dim_cliente": (
        lambda: construir_dim_cliente(
            leer_tabla_silver("cliente"), leer_tabla_silver("divipola_geografia"), ZONA_HORARIA
        ),
        ["cliente_key"],
    ),
}

for nombre_tabla, (construir_dimension, llave_tabla) in DIMENSIONES.items():
    guardar_tabla_gold(nombre_tabla, construir_dimension())
    verificar_que_la_llave_no_se_repite(nombre_tabla, llave_tabla)

encabezados_emitidos = preparar_encabezados_de_facturas_emitidas(
    leer_tabla_silver("factura"), ZONA_HORARIA, FORMATO_LLAVE_FECHA
).cache()
guardar_tabla_gold(
    "fact_venta_linea", construir_fact_venta_linea(leer_tabla_silver("detalle_factura"), encabezados_emitidos),
    particionar_por_anio_mes=True,
)
verificar_que_la_llave_no_se_repite("fact_venta_linea", ["factura_key", "linea"])
guardar_tabla_gold(
    "fact_pago", construir_fact_pago(leer_tabla_silver("pago_factura"), encabezados_emitidos),
    particionar_por_anio_mes=True,
)
verificar_que_la_llave_no_se_repite("fact_pago", ["factura_key", "secuencia"])
guardar_tabla_gold("fact_meta_venta", construir_fact_meta_venta(leer_tabla_silver("metas_venta"), FORMATO_LLAVE_FECHA))
verificar_que_la_llave_no_se_repite("fact_meta_venta", ["tienda_key", "anio", "mes"])

verificar_que_gold_cuadra_con_silver()
logger.info("Listo: estrella en %s", BASE_GOLD)
job.commit()
