"""
job_to_gold · Glue 5.0 (PySpark + Iceberg)

silver (tablas Iceberg tipadas y sin duplicados) -> gold (modelo estrella en Iceberg, ceiba_gold).

Modelo:
  Hechos (grano declarado)
    fact_venta_linea  una fila por línea de factura EMITIDA (las anuladas no son venta)
    fact_pago         una fila por pago de factura emitida
    fact_meta_venta   una fila por tienda y mes
  Dimensiones (desnormalizadas)
    dim_fecha         generada aquí, con los festivos de Colombia
    dim_tienda        con zona, municipio, departamento, región y coordenadas
    dim_producto      con categoría, categoría padre y marca
    dim_cliente       sin datos personales: el documento queda solo como hash; incluye "consumidor final"
    dim_canal, dim_medio_pago

Llaves sustitutas deterministas: los primeros 8 bytes del SHA-256 de la llave de negocio, como
bigint con signo. Una misma tienda, producto o factura tiene siempre la misma llave, sin importar
en qué corrida o lote llegue (igual que llave_sustituta() en scripts/cargar_dw_provisional.py).

Fechas y horas en hora de Colombia (America/Bogota). Los hechos van particionados por anio/mes.

Gold se recalcula completo desde silver en cada corrida (createOrReplace es atómico: quien
consulta ve la versión anterior o la nueva, nunca una a medias). Silver es la capa que guarda la
historia y el upsert; gold es una vista materializada de ella, y como las llaves son deterministas
el resultado es el mismo si silver no cambió.

Al final cuadra gold contra silver: la venta y el número de facturas emitidas deben coincidir;
si no, el job falla.

Parámetros:
  --bucket
"""
import logging
import sys
from decimal import Decimal

from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.conf import SparkConf
from pyspark.context import SparkContext
from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger("ceiba.job_to_gold")

parametros = getResolvedOptions(sys.argv, ["JOB_NAME", "bucket"])
bucket = parametros["bucket"]

CATALOGO = "glue_catalog"
BASE_SILVER = "ceiba_silver"
BASE_GOLD = "ceiba_gold"
UBICACION_GOLD = f"s3://{bucket}/gold"
ZONA_HORARIA = "America/Bogota"
FORMATO_FECHA_KEY = "yyyyMMdd"  # patrón de Spark: 2026-07-14 -> 20260714

configuracion_spark = (
    SparkConf()
    .set("spark.sql.extensions", "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions")
    .set(f"spark.sql.catalog.{CATALOGO}", "org.apache.iceberg.spark.SparkCatalog")
    .set(f"spark.sql.catalog.{CATALOGO}.catalog-impl", "org.apache.iceberg.aws.glue.GlueCatalog")
    .set(f"spark.sql.catalog.{CATALOGO}.io-impl", "org.apache.iceberg.aws.s3.S3FileIO")
    .set(f"spark.sql.catalog.{CATALOGO}.warehouse", UBICACION_GOLD)
    .set("spark.sql.session.timeZone", "UTC")
)
spark_context = SparkContext.getOrCreate(conf=configuracion_spark)
glue_context = GlueContext(spark_context)
spark = glue_context.spark_session
job = Job(glue_context)
job.init(parametros["JOB_NAME"], parametros)

DOS_A_LA_63 = Decimal(2**63)
DOS_A_LA_64 = Decimal(2**64)
LLAVE_FACTURA = ["cod_tienda", "prefijo", "numero"]
NOMBRES_DIA = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
NOMBRES_MES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
               "septiembre", "octubre", "noviembre", "diciembre"]
LLAVE_CONSUMIDOR_FINAL = "CONSUMIDOR_FINAL"


def silver(entidad: str) -> DataFrame:
    return spark.table(f"{CATALOGO}.{BASE_SILVER}.{entidad}")


def llave_sustituta_de(llave_negocio: Column) -> Column:
    """Primeros 8 bytes del SHA-256 de la llave de negocio, como bigint con signo. Es lo mismo que
    int.from_bytes(sha256(llave)[:8], 'big', signed=True) en Python."""
    sin_signo = F.conv(F.substring(F.sha2(llave_negocio, 256), 1, 16), 16, 10).cast("decimal(20,0)")
    return F.when(sin_signo >= F.lit(DOS_A_LA_63), sin_signo - F.lit(DOS_A_LA_64)).otherwise(sin_signo).cast("bigint")


def llave_sustituta(*columnas: str) -> Column:
    """Llave sustituta de una llave de negocio de una o varias columnas (unidas con '|')."""
    return llave_sustituta_de(F.concat_ws("|", *[F.col(columna).cast("string") for columna in columnas]))


def hora_colombia(columna: str) -> Column:
    return F.from_utc_timestamp(F.col(columna), ZONA_HORARIA)


def fecha_key(fecha: Column) -> Column:
    """AAAAMMDD como entero: 2026-07-14 -> 20260714."""
    return F.date_format(fecha, FORMATO_FECHA_KEY).cast("int")


def guardar(tabla: str, datos: DataFrame, particionada: bool = False) -> int:
    escritor = (
        datos.writeTo(f"{CATALOGO}.{BASE_GOLD}.{tabla}")
        .using("iceberg")
        .tableProperty("location", f"{UBICACION_GOLD}/{tabla}")
        .tableProperty("format-version", "2")
    )
    if particionada:
        escritor = escritor.partitionedBy(F.col("anio"), F.col("mes"))
    escritor.createOrReplace()
    filas = spark.table(f"{CATALOGO}.{BASE_GOLD}.{tabla}").count()
    logger.info("%s.%s: %d filas", BASE_GOLD, tabla, filas)
    return filas


# ---------------------------------------------------------------------------
# Dimensiones
# ---------------------------------------------------------------------------
def construir_dim_fecha() -> DataFrame:
    """Años completos desde el primero hasta el último con facturas o festivos."""
    festivos = (
        silver("festivos_colombia")
        .groupBy("fecha")
        .agg(F.concat_ws(" / ", F.sort_array(F.collect_set("nombre"))).alias("nombre_festivo"))
    )
    fechas_factura = silver("factura").select(F.to_date(hora_colombia("fecha_hora")).alias("fecha"))
    limites = fechas_factura.unionByName(festivos.select("fecha")).agg(
        F.min("fecha").alias("desde"), F.max("fecha").alias("hasta")
    )
    calendario = limites.select(
        F.explode(F.sequence(F.trunc("desde", "year"), F.last_day(F.make_date(F.year("hasta"), F.lit(12), F.lit(1)))))
        .alias("fecha")
    )
    dia_semana = ((F.dayofweek("fecha") + 5) % 7) + 1  # ISO: 1 = lunes ... 7 = domingo
    return (
        calendario.join(festivos, "fecha", "left")
        .select(
            fecha_key(F.col("fecha")).alias("fecha_key"),
            "fecha",
            F.year("fecha").alias("anio"),
            F.quarter("fecha").alias("trimestre"),
            F.month("fecha").alias("mes"),
            F.element_at(F.array(*[F.lit(nombre) for nombre in NOMBRES_MES]), F.month("fecha")).alias("nombre_mes"),
            F.dayofmonth("fecha").alias("dia"),
            dia_semana.alias("dia_semana"),
            F.element_at(F.array(*[F.lit(nombre) for nombre in NOMBRES_DIA]), dia_semana).alias("nombre_dia"),
            (dia_semana >= 6).alias("es_fin_de_semana"),
            F.col("nombre_festivo").isNotNull().alias("es_festivo"),
            "nombre_festivo",
        )
    )


def construir_dim_tienda() -> DataFrame:
    zonas = silver("zona_comercial").select("cod_zona", F.col("nombre").alias("nombre_zona"))
    return silver("tienda").join(zonas, "cod_zona", "left").select(
        llave_sustituta("cod_tienda").alias("tienda_key"),
        "cod_tienda", "nombre", "formato", "cod_zona", "nombre_zona",
        "cod_municipio_dane",
        F.col("nombre_municipio").alias("municipio"),
        F.col("nombre_departamento").alias("departamento"),
        "region", "latitud", "longitud", "coordenadas_imputadas",
        "area_venta_m2", "estado", "fecha_apertura", "fecha_cierre",
    )


def construir_dim_canal() -> DataFrame:
    return silver("canal_venta").select(
        llave_sustituta("cod_canal").alias("canal_key"), "cod_canal", "nombre", "es_digital"
    )


def construir_dim_medio_pago() -> DataFrame:
    return silver("medio_pago").select(
        llave_sustituta("cod_medio_pago").alias("medio_pago_key"), "cod_medio_pago", "nombre", "tipo"
    )


def construir_dim_producto() -> DataFrame:
    categorias = silver("categoria").select(
        "cod_categoria", F.col("nombre").alias("categoria"), F.col("nivel").alias("nivel_categoria"),
        "cod_categoria_padre",
    )
    categorias_padre = silver("categoria").select(
        F.col("cod_categoria").alias("cod_categoria_padre"), F.col("nombre").alias("categoria_padre")
    )
    marcas = silver("marca").select(
        "cod_marca", F.col("nombre").alias("marca"), "es_marca_propia", "pais_origen"
    )
    return (
        silver("producto")
        .join(categorias, "cod_categoria", "left")
        .join(categorias_padre, "cod_categoria_padre", "left")
        .join(marcas, "cod_marca", "left")
        .select(
            llave_sustituta("sku").alias("producto_key"),
            "sku", "ean13", "descripcion", "unidad_medida", "contenido", "es_granel", "tarifa_iva", "activo",
            "cod_categoria", "categoria", "nivel_categoria", "cod_categoria_padre", "categoria_padre",
            "cod_marca", "marca", "es_marca_propia", "pais_origen",
        )
    )


def rango_edad(fecha_nacimiento: Column) -> Column:
    edad = F.floor(F.months_between(F.current_date(), fecha_nacimiento) / 12)
    return (
        F.when(fecha_nacimiento.isNull() | (edad < 0), "Sin dato")
        .when(edad < 18, "Menor de 18")
        .when(edad < 25, "18-24")
        .when(edad < 35, "25-34")
        .when(edad < 45, "35-44")
        .when(edad < 55, "45-54")
        .when(edad < 65, "55-64")
        .otherwise("65 o más")
    )


def construir_dim_cliente() -> DataFrame:
    """Sin nombres, correo, celular ni fecha de nacimiento: el enunciado pide anonimizar. El
    documento solo queda como hash (documento_hash), útil para contar clientes distintos."""
    municipios = silver("divipola_geografia").select(
        "cod_municipio_dane",
        F.col("nombre_municipio").alias("municipio"),
        F.col("nombre_departamento").alias("departamento"),
        "region",
    )
    clientes = silver("cliente").join(municipios, "cod_municipio_dane", "left").select(
        llave_sustituta("tipo_documento", "numero_documento").alias("cliente_key"),
        F.sha2(F.concat_ws("|", "tipo_documento", "numero_documento"), 256).alias("documento_hash"),
        "tipo_documento",
        "es_empresa",
        F.lit(False).alias("es_consumidor_final"),
        "genero",
        rango_edad(F.col("fecha_nacimiento")).alias("rango_edad"),
        "cod_municipio_dane", "municipio", "departamento", "region",
        "autoriza_datos",
        F.to_date(hora_colombia("fecha_registro")).alias("fecha_registro"),
    )
    consumidor_final = spark.range(1).select(
        llave_sustituta_de(F.lit(LLAVE_CONSUMIDOR_FINAL)).alias("cliente_key"),
        F.lit(None).cast("string").alias("documento_hash"),
        F.lit(None).cast("string").alias("tipo_documento"),
        F.lit(False).alias("es_empresa"),
        F.lit(True).alias("es_consumidor_final"),
        F.lit(None).cast("string").alias("genero"),
        F.lit("Sin dato").alias("rango_edad"),
        F.lit(None).cast("string").alias("cod_municipio_dane"),
        F.lit(None).cast("string").alias("municipio"),
        F.lit(None).cast("string").alias("departamento"),
        F.lit(None).cast("string").alias("region"),
        F.lit(None).cast("boolean").alias("autoriza_datos"),
        F.lit(None).cast("date").alias("fecha_registro"),
    )
    return clientes.unionByName(consumidor_final)


# ---------------------------------------------------------------------------
# Hechos
# ---------------------------------------------------------------------------
def facturas_emitidas() -> DataFrame:
    """Encabezado de cada factura emitida con sus llaves de dimensión. Las anuladas (estado A)
    no son venta y no entran a los hechos."""
    cliente_key = F.when(
        F.col("es_consumidor_final"), llave_sustituta_de(F.lit(LLAVE_CONSUMIDOR_FINAL))
    ).otherwise(llave_sustituta("cliente_tipo_doc", "cliente_num_doc"))
    return silver("factura").filter(F.col("estado") == "E").select(
        *LLAVE_FACTURA,
        llave_sustituta(*LLAVE_FACTURA).alias("factura_key"),
        fecha_key(F.to_date(hora_colombia("fecha_hora"))).alias("fecha_key"),
        F.hour(hora_colombia("fecha_hora")).alias("hora"),
        llave_sustituta("cod_tienda").alias("tienda_key"),
        llave_sustituta("cod_canal").alias("canal_key"),
        cliente_key.alias("cliente_key"),
        "anio", "mes",
    )


def construir_fact_venta_linea(facturas: DataFrame) -> DataFrame:
    return silver("detalle_factura").drop("anio", "mes").join(facturas, LLAVE_FACTURA, "inner").select(
        "factura_key", "linea", "fecha_key", "hora", "tienda_key", "canal_key",
        llave_sustituta("sku").alias("producto_key"),
        "cliente_key",
        "cantidad", "precio_unitario",
        F.col("descuento_linea").alias("descuento"),
        F.col("total_linea").alias("venta_total"),  # lo que paga el cliente, IVA incluido
        F.col("iva_linea").alias("iva"),
        (F.col("total_linea") - F.col("iva_linea")).cast("decimal(14,2)").alias("venta_neta"),
        "anio", "mes",
    )


def construir_fact_pago(facturas: DataFrame) -> DataFrame:
    return silver("pago_factura").drop("anio", "mes").join(facturas, LLAVE_FACTURA, "inner").select(
        "factura_key", "secuencia", "fecha_key", "tienda_key", "canal_key",
        llave_sustituta("cod_medio_pago").alias("medio_pago_key"),
        "cliente_key", "valor", "cuotas", "franquicia",
        "anio", "mes",
    )


def construir_fact_meta_venta() -> DataFrame:
    return silver("metas_venta").select(
        llave_sustituta("cod_tienda").alias("tienda_key"),
        "anio", "mes",
        fecha_key(F.make_date("anio", "mes", F.lit(1))).alias("fecha_key"),  # primer día del mes
        "meta_venta",
    )


# ---------------------------------------------------------------------------
# Cuadre gold contra silver
# ---------------------------------------------------------------------------
def cuadrar_con_silver():
    emitidas_silver = silver("factura").filter(F.col("estado") == "E").agg(
        F.count("*").alias("facturas"), F.sum("total").alias("venta_total")
    ).first()
    ventas_gold = spark.table(f"{CATALOGO}.{BASE_GOLD}.fact_venta_linea").agg(
        F.countDistinct("factura_key").alias("facturas"), F.sum("venta_total").alias("venta_total")
    ).first()
    pagos_gold = spark.table(f"{CATALOGO}.{BASE_GOLD}.fact_pago").agg(F.sum("valor").alias("valor")).first()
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


def verificar_llaves_unicas(tabla: str, llave: list[str]):
    repetidas = (
        spark.table(f"{CATALOGO}.{BASE_GOLD}.{tabla}").groupBy(*llave).count().filter("count > 1").count()
    )
    if repetidas:
        raise ValueError(f"{tabla}: {repetidas} llaves repetidas en {llave} (¿colisión del hash?)")


DIMENSIONES = {
    "dim_fecha": (construir_dim_fecha, ["fecha_key"]),
    "dim_tienda": (construir_dim_tienda, ["tienda_key"]),
    "dim_canal": (construir_dim_canal, ["canal_key"]),
    "dim_medio_pago": (construir_dim_medio_pago, ["medio_pago_key"]),
    "dim_producto": (construir_dim_producto, ["producto_key"]),
    "dim_cliente": (construir_dim_cliente, ["cliente_key"]),
}

for nombre_tabla, (construir, llave_tabla) in DIMENSIONES.items():
    guardar(nombre_tabla, construir())
    verificar_llaves_unicas(nombre_tabla, llave_tabla)

encabezados_emitidos = facturas_emitidas().cache()
guardar("fact_venta_linea", construir_fact_venta_linea(encabezados_emitidos), particionada=True)
verificar_llaves_unicas("fact_venta_linea", ["factura_key", "linea"])
guardar("fact_pago", construir_fact_pago(encabezados_emitidos), particionada=True)
verificar_llaves_unicas("fact_pago", ["factura_key", "secuencia"])
guardar("fact_meta_venta", construir_fact_meta_venta())
verificar_llaves_unicas("fact_meta_venta", ["tienda_key", "anio", "mes"])

cuadrar_con_silver()
logger.info("Listo: estrella en %s", BASE_GOLD)
job.commit()
