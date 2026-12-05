"""
Reglas de silver propias de algunas entidades: pasar lote_03 a los nombres de columna de las demás
fuentes, separar los anidados de lote_02, pasar las metas a una fila por mes y los cruces con
DIVIPOLA, tienda y factura.

Las funciones reciben y devuelven DataFrames. Las que quitan filas devuelven también las descartadas,
con la columna _motivo, para guardarlas en la cuarentena.
"""
import re

from pyspark.sql import DataFrame
from pyspark.sql import functions as F
from pyspark.sql import types as T

from comun.calidad import ControlCalidad
from comun.entidades_silver import COLUMNAS_CON_OTRO_NOMBRE, LLAVE_FACTURA
from comun.fechas import convertir_utc_a_hora_local
from comun.hash_registro import calcular_hash_sha256_de_columnas
from comun.nombres_columnas import pasar_nombre_a_camel_case, pasar_nombre_a_snake_case

COLUMNAS_DE_CONTROL = ["_lote", "_fecha_ingesta", "_prioridad"]

# Motivos con que estas reglas mandan filas a la cuarentena (comun/cuarentena.py)
MOTIVO_META_VACIA = "meta_vacia"
MOTIVO_META_DE_TIENDA_INEXISTENTE = "meta_de_tienda_inexistente"
MOTIVO_LINEA_SIN_FACTURA = "linea_sin_factura"
MOTIVO_LINEA_DE_OTRA_VERSION = "linea_de_otra_version_de_la_factura"

# Columnas de metas_venta.xlsx: una por mes, con el mes abreviado y el año en dos dígitos (ene_25)
PATRON_COLUMNA_MES = r"[a-z]{3}_\d{2}"
NUMERO_DE_MES_ABREVIADO = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6,
                           "jul": 7, "ago": 8, "sep": 9, "oct": 10, "nov": 11, "dic": 12}



def pasar_columnas_a_los_nombres_de_silver(datos: DataFrame, entidad: str) -> DataFrame:
    """lote_03 (CSV regional) nombra distinto algunas columnas (NRO_FACTURA, VR_TOTAL) y trae la
    fecha y la hora de la factura en dos columnas. Las deja como en las demás fuentes:
      nro_factura -> numero, vr_total -> total ... (COLUMNAS_CON_OTRO_NOMBRE)
      fecha '01/09/2026' + hora '20:16:55' -> fecha_hora '01/09/2026 20:16:55'
    Las fuentes que ya usan los nombres de silver no cambian."""
    for nombre_lote, nombre_silver in COLUMNAS_CON_OTRO_NOMBRE.get(entidad, {}).items():
        if nombre_lote in datos.columns and nombre_silver not in datos.columns:
            datos = datos.withColumnRenamed(nombre_lote, nombre_silver)
    if entidad == "factura" and {"fecha", "hora"} <= set(datos.columns) and "fecha_hora" not in datos.columns:
        datos = datos.withColumn("fecha_hora", F.concat_ws(" ", F.trim("fecha"), F.trim("hora"))).drop("fecha", "hora")
    return datos

def separar_lista_json_en_filas(facturas_bronze: DataFrame, campo_json: str, columnas_bronze: list[str]) -> DataFrame:
    """lote_02: cada factura trae su detalle o sus pagos como texto JSON. Se pasa a una fila por elemento,
    con la llave de la factura y un _hash_registro igual al que tendría la fila si llegara en CSV."""
    campos_del_elemento = [columna for columna in columnas_bronze if columna not in LLAVE_FACTURA]
    esquema_lista = T.ArrayType(T.StructType([
        T.StructField(pasar_nombre_a_camel_case(campo), T.StringType()) for campo in campos_del_elemento
    ]))
    elementos = facturas_bronze.select(
        *LLAVE_FACTURA, *COLUMNAS_DE_CONTROL,
        F.explode(F.from_json(F.col(campo_json), esquema_lista)).alias("elemento"),
    ).select(
        *LLAVE_FACTURA, *COLUMNAS_DE_CONTROL,
        *[F.col(f"elemento.{campo.name}").alias(pasar_nombre_a_snake_case(campo.name))
          for campo in esquema_lista.elementType.fields],
    )
    return elementos.withColumn("_hash_registro", calcular_hash_sha256_de_columnas(columnas_bronze))


def despivotar_metas_a_una_fila_por_mes(metas_bronze: DataFrame) -> DataFrame:
    """metas_venta trae un mes por columna (ene_25 ... dic_26): se pasa a una fila por tienda y mes.
    Cada mes es un registro: su hash combina el de la fila del Excel con el año y el mes."""
    columnas_mes = [columna for columna in metas_bronze.columns if re.fullmatch(PATRON_COLUMNA_MES, columna)]
    fila_por_mes = F.explode(F.array(*[
        F.struct(
            F.lit(str(2000 + int(columna[-2:]))).alias("anio"),
            F.lit(str(NUMERO_DE_MES_ABREVIADO[columna[:3]])).alias("mes"),
            F.col(columna).alias("meta_venta"),
        )
        for columna in columnas_mes
    ])).alias("fila_mes")
    return (
        metas_bronze.select("codigo_tienda", "_hash_registro", *COLUMNAS_DE_CONTROL, fila_por_mes)
        .select("*", "fila_mes.*")
        .drop("fila_mes")
        .withColumn("_hash_registro", F.sha2(F.concat_ws("|", "_hash_registro", "anio", "mes"), 256))
    )


def completar_tienda_con_datos_del_municipio(
    tiendas: DataFrame, municipios: DataFrame, control: ControlCalidad
) -> DataFrame:
    """Agrega municipio, departamento y región de DIVIPOLA. Si la tienda no tiene coordenadas, usa
    las del municipio y lo marca en coordenadas_imputadas."""
    municipios = municipios.select(
        "cod_municipio_dane", "nombre_municipio", "nombre_departamento", "region",
        F.col("latitud").alias("latitud_municipio"), F.col("longitud").alias("longitud_municipio"),
    )
    tiendas = tiendas.join(municipios, "cod_municipio_dane", "left")
    control.registrar_conteo(
        "tienda", "municipio_no_esta_en_divipola", tiendas.filter(F.col("nombre_municipio").isNull()).count()
    )
    tiendas = (
        tiendas.withColumn("coordenadas_imputadas", F.col("latitud").isNull() | F.col("longitud").isNull())
        .withColumn("latitud", F.coalesce("latitud", "latitud_municipio"))
        .withColumn("longitud", F.coalesce("longitud", "longitud_municipio"))
        .drop("latitud_municipio", "longitud_municipio")
    )
    control.registrar_conteo(
        "tienda", "coordenadas_imputadas_del_municipio", tiendas.filter("coordenadas_imputadas").count()
    )
    return tiendas


def separar_metas_validas_de_las_descartadas(metas: DataFrame, tiendas: DataFrame) -> tuple[DataFrame, DataFrame]:
    """Una celda vacía del Excel es una tienda sin meta ese mes (no una meta en cero). Las metas de
    tiendas que no existen (BOG025) tampoco entran. Devuelve (válidas, descartadas con _motivo)."""
    codigos_tienda = tiendas.select("cod_tienda").withColumn("_tienda_existe", F.lit(True))
    metas = metas.join(codigos_tienda, "cod_tienda", "left").withColumn(
        "_motivo",
        F.when(F.col("meta_venta").isNull(), MOTIVO_META_VACIA)
        .when(F.col("_tienda_existe").isNull(), MOTIVO_META_DE_TIENDA_INEXISTENTE),
    ).drop("_tienda_existe")
    return metas.filter(F.col("_motivo").isNull()).drop("_motivo"), metas.filter(F.col("_motivo").isNotNull())


def marcar_cliente_empresa_y_municipio_valido(clientes: DataFrame, municipios: DataFrame) -> DataFrame:
    """es_empresa: el documento es un NIT. municipio_en_divipola: el código DANE existe en DIVIPOLA."""
    municipios_validos = municipios.select("cod_municipio_dane").withColumn("municipio_en_divipola", F.lit(True))
    return (
        clientes.withColumn("es_empresa", F.col("tipo_documento") == "NIT")
        .join(municipios_validos, "cod_municipio_dane", "left")
        .withColumn("municipio_en_divipola", F.coalesce("municipio_en_divipola", F.lit(False)))
    )


def agregar_anio_mes_y_marcas_de_factura(facturas: DataFrame, zona_horaria: str, control: ControlCalidad) -> DataFrame:
    """anio y mes de la venta en hora local (particiones de silver), consumidor final (sin cliente) y
    contingencia (sin CUFE)."""
    fecha_hora_local = convertir_utc_a_hora_local("fecha_hora", zona_horaria)
    facturas = (
        facturas.withColumn("es_consumidor_final", F.col("cliente_num_doc").isNull())
        .withColumn("en_contingencia", F.col("cufe").isNull())
        .withColumn("anio", F.year(fecha_hora_local))
        .withColumn("mes", F.month(fecha_hora_local))
    )
    control.registrar_conteo(
        "factura", "fecha_hora_sin_formato_valido", facturas.filter(F.col("fecha_hora").isNull()).count()
    )
    return facturas


def separar_lineas_de_la_version_ganadora_de_su_factura(
    lineas: DataFrame, facturas_silver: DataFrame
) -> tuple[DataFrame, DataFrame]:
    """Detalle y pagos: cada factura toma las líneas del lote más reciente que las traiga, sin pasar
    del lote de su versión ganadora. Un lote puede mandar solo el encabezado de una factura anulada
    (lote_01 lo hace): en ese caso se conservan las líneas que ya venían del dump.

    Devuelve (líneas elegidas, descartadas con _motivo): linea_sin_factura si la factura no está en
    silver (huérfana) o linea_de_otra_version_de_la_factura si es de otro lote."""
    facturas = facturas_silver.select(*LLAVE_FACTURA, F.col("_prioridad").alias("_prioridad_factura"), "anio", "mes")
    lineas = lineas.join(facturas, LLAVE_FACTURA, "left")
    lineas_posibles = lineas.filter(F.col("_prioridad") <= F.col("_prioridad_factura"))
    lote_de_las_lineas = lineas_posibles.groupBy(*LLAVE_FACTURA).agg(F.max("_prioridad").alias("_prioridad_lineas"))
    lineas = lineas.join(lote_de_las_lineas, LLAVE_FACTURA, "left").withColumn(
        "_motivo",
        F.when(F.col("_prioridad_factura").isNull(), MOTIVO_LINEA_SIN_FACTURA)
        .when(F.col("_prioridad") != F.col("_prioridad_lineas"), MOTIVO_LINEA_DE_OTRA_VERSION)
        .when(F.col("_prioridad_lineas").isNull(), MOTIVO_LINEA_DE_OTRA_VERSION),
    ).drop("_prioridad_factura", "_prioridad_lineas")
    return lineas.filter(F.col("_motivo").isNull()).drop("_motivo"), lineas.filter(F.col("_motivo").isNotNull())
