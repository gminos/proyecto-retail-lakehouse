"""Tablas Iceberg en el Glue Data Catalog: configuración de Spark, creación y escritura."""
from pyspark.conf import SparkConf
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.utils import AnalysisException


def crear_configuracion_spark_con_iceberg(catalogo: str, ubicacion_warehouse: str) -> SparkConf:
    """Spark con el catálogo Iceberg sobre el Glue Data Catalog y la sesión en UTC.

    La política CORRECTED hace que una fecha que no cumple el patrón dé NULL en lugar de una excepción.
    """
    return (
        SparkConf()
        .set("spark.sql.extensions", "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions")
        .set(f"spark.sql.catalog.{catalogo}", "org.apache.iceberg.spark.SparkCatalog")
        .set(f"spark.sql.catalog.{catalogo}.catalog-impl", "org.apache.iceberg.aws.glue.GlueCatalog")
        .set(f"spark.sql.catalog.{catalogo}.io-impl", "org.apache.iceberg.aws.s3.S3FileIO")
        .set(f"spark.sql.catalog.{catalogo}.warehouse", ubicacion_warehouse)
        .set("spark.sql.session.timeZone", "UTC")
        .set("spark.sql.legacy.timeParserPolicy", "CORRECTED")
    )


def tabla_iceberg_existe(spark: SparkSession, nombre_tabla: str) -> bool:
    try:
        spark.table(nombre_tabla)
        return True
    except AnalysisException:
        return False


def crear_tabla_iceberg_si_no_existe(
    spark: SparkSession, nombre_tabla: str, datos: DataFrame, ubicacion: str, columnas_particion: list[str]
):
    """CREATE TABLE IF NOT EXISTS con las columnas y tipos de `datos` (Iceberg formato 2), particionada
    por las columnas dadas (lista vacía = sin partición)."""
    columnas = ", ".join(f"`{campo.name}` {campo.dataType.simpleString()}" for campo in datos.schema.fields)
    particion = f"PARTITIONED BY ({', '.join(columnas_particion)})" if columnas_particion else ""
    spark.sql(
        f"CREATE TABLE IF NOT EXISTS {nombre_tabla} ({columnas}) USING iceberg {particion} "
        f"LOCATION '{ubicacion}' TBLPROPERTIES ('format-version'='2')"
    )


def reemplazar_tabla_iceberg(
    datos: DataFrame, nombre_tabla: str, ubicacion: str, particionar_por_anio_mes: bool
) -> int:
    """Crea o reemplaza la tabla completa en una sola operación atómica y devuelve sus filas.

    Quien consulta ve la versión anterior o la nueva, nunca una a medias.
    """
    escritor = (
        datos.writeTo(nombre_tabla)
        .using("iceberg")
        .tableProperty("location", ubicacion)
        .tableProperty("format-version", "2")
    )
    if particionar_por_anio_mes:
        escritor = escritor.partitionedBy(F.col("anio"), F.col("mes"))
    escritor.createOrReplace()
    return datos.sparkSession.table(nombre_tabla).count()
