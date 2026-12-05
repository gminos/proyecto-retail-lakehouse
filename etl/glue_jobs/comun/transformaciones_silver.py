"""
Reglas de silver propias de algunas entidades: separar los anidados de lote_02, pasar las metas a
una fila por mes y los cruces con DIVIPOLA, tienda y factura.

Las funciones reciben y devuelven DataFrames; los conteos de cada regla quedan en ControlCalidad.
"""
import re

from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F
from pyspark.sql import types as T

from comun.calidad import ControlCalidad
from comun.entidades_silver import LLAVE_FACTURA
from comun.fechas import convertir_utc_a_hora_local
from comun.hash_registro import calcular_hash_sha256_de_columnas
from comun.nombres_columnas import pasar_nombre_a_camel_case, pasar_nombre_a_snake_case

COLUMNAS_DE_CONTROL = ["_lote", "_fecha_ingesta", "_prioridad"]

# Columnas de metas_venta.xlsx: una por mes, con el mes abreviado y el año en dos dígitos (ene_25)
PATRON_COLUMNA_MES = r"[a-z]{3}_\d{2}"
NUMERO_DE_MES_ABREVIADO = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6,
                           "jul": 7, "ago": 8, "sep": 9, "oct": 10, "nov": 11, "dic": 12}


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


def descartar_metas_vacias_o_de_tiendas_inexistentes(
    metas: DataFrame, tiendas: DataFrame, control: ControlCalidad
) -> DataFrame:
    """Una celda vacía del Excel es una tienda sin meta ese mes (no una meta en cero). Las metas de
    tiendas que no existen (BOG025) también se descartan."""
    control.registrar_conteo("metas_venta", "meta_vacia_descartada", metas.filter(F.col("meta_venta").isNull()).count())
    metas = metas.filter(F.col("meta_venta").isNotNull())
    codigos_tienda = tiendas.select("cod_tienda")
    metas_sin_tienda = metas.join(codigos_tienda, "cod_tienda", "left_anti")
    control.registrar_conteo("metas_venta", "meta_de_tienda_inexistente_descartada", metas_sin_tienda.count())
    return metas.join(codigos_tienda, "cod_tienda", "left_semi")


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


def quedarse_con_lineas_de_la_version_ganadora_de_su_factura(
    entidad: str, lineas: DataFrame, facturas_silver: DataFrame, control: ControlCalidad
) -> DataFrame:
    """Detalle y pagos: cada factura toma las líneas del lote más reciente que las traiga, sin pasar
    del lote de su versión ganadora. Un lote puede mandar solo el encabezado de una factura anulada
    (lote_01 lo hace): en ese caso se conservan las líneas que ya venían del dump. Las líneas sin
    factura en silver (huérfanas) se descartan."""
    facturas = facturas_silver.select(*LLAVE_FACTURA, F.col("_prioridad").alias("_prioridad_factura"), "anio", "mes")
    lineas = lineas.join(facturas, LLAVE_FACTURA, "left")
    filas_huerfanas = lineas.filter(F.col("_prioridad_factura").isNull()).count()
    control.registrar_conteo(entidad, "huerfanos_sin_factura_descartados", filas_huerfanas)
    lote_mas_reciente_de_la_factura = F.max("_prioridad").over(Window.partitionBy(*LLAVE_FACTURA))
    elegidas = (
        lineas.filter(F.col("_prioridad") <= F.col("_prioridad_factura"))
        .withColumn("_prioridad_lineas", lote_mas_reciente_de_la_factura)
        .filter(F.col("_prioridad") == F.col("_prioridad_lineas"))
        .drop("_prioridad_factura", "_prioridad_lineas")
    ).cache()
    control.registrar_conteo(
        entidad, "de_otra_version_de_la_factura_descartados", lineas.count() - filas_huerfanas - elegidas.count()
    )
    return elegidas


def quedarse_con_la_primera_fila_de_cada_grupo(datos: DataFrame, columnas_grupo: list[str], orden: list) -> DataFrame:
    """Numera las filas de cada grupo según `orden` y deja solo la primera."""
    ventana = Window.partitionBy(*columnas_grupo).orderBy(*orden)
    return datos.withColumn("_orden", F.row_number().over(ventana)).filter("_orden = 1").drop("_orden")
