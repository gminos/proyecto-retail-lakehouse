"""
job_to_silver · Glue 5.0 (PySpark + Iceberg)

bronze (texto, un lote por partición) -> silver (tablas Iceberg tipadas, sin duplicados).

Qué hace con cada entidad:
  1. Lee de bronze los lotes pedidos (--lotes) y pasa los nombres de columna a snake_case
     (lote_02 llega en camelCase: codTienda -> cod_tienda; lote_03 en mayúsculas: NRO_FACTURA) y a
     los nombres de silver (lote_03: nro_factura -> numero, fecha + hora -> fecha_hora). lote_02 trae
     el detalle y los pagos anidados dentro de cada factura: se separan en filas.
  2. Tipa (fechas, números, booleanos) y estandariza (código DANE a 5 dígitos, vacíos a NULL,
     coma decimal de lote_03, estado EMITIDA -> E, consumidor final 222222222222 -> sin cliente).
  3. Valida la duplicidad por la llave de negocio de la entidad (llave_duplicidad en
     comun/entidades_silver.py) y deja una fila por llave con un criterio declarado
     (comun/deduplicacion.py): la versión más nueva; si empatan, la que llegó primero.
  4. Compara con lo que ya hay en silver y hace upsert con MERGE INTO por esa llave: solo entra lo
     nuevo o lo estrictamente más nuevo.

Ninguna fila se borra sin rastro: la que no entra a silver queda en la cuarentena
ceiba_silver.registros_descartados, con su motivo, su llave y el registro en JSON:
  llave_nula                           le falta una columna de la llave
  duplicado_exacto                     igual a la ganadora en bronze (mismo _hash_registro)
  duplicado_mismo_contenido            igual a la ganadora ya tipada, escrita distinto (122920.0 vs 122920.00)
  version_anterior_misma_llave         misma llave, otros datos y una versión más vieja
  no_es_mas_nueva_que_silver           silver ya tiene esa llave con una versión igual o más nueva
  linea_sin_factura                    detalle o pago cuya factura no está en silver
  linea_de_otra_version_de_la_factura  detalle o pago de un lote distinto al de la versión ganadora
  meta_vacia, meta_de_tienda_inexistente   celda vacía del Excel o tienda que no existe (BOG025)

Además: tienda sin coordenadas toma las del municipio (DIVIPOLA) y se marca coordenadas_imputadas.

Volver a correr el job con los mismos lotes no cambia nada: el MERGE solo actualiza cuando la
versión que llega es estrictamente más nueva, y la cuarentena no repite filas.

Cada corrida deja en ceiba_silver.control_calidad cuántas filas hay en bronze, cuántas salieron por
cada motivo y cuántas se insertaron, reemplazaron o ya estaban: bronze = silver + descartadas.

Las columnas de cada entidad están en comun/entidades_silver.py y las funciones de limpieza en
comun/limpieza.py; este archivo solo tiene el flujo.

Parámetros (Terraform deja los valores por defecto; Step Functions envía --lotes en cada corrida):
  --bucket
  --lotes                  lotes de bronze a procesar, en orden de llegada (full_inicial,catalogos_inicial,lote_01,...)
  --entidades              entidades a procesar o "todas"
  --catalogo_iceberg       nombre del catálogo Iceberg en Spark (glue_catalog)
  --base_silver            base del Glue Data Catalog de silver (ceiba_silver)
  --zona_horaria                 zona de las particiones anio/mes y de las horas sin zona (America/Bogota)
  --formatos_fecha              patrones de Spark de las fechas sin hora, separados por "|" (yyyy-MM-dd|dd/MM/yyyy)
  --formato_hora                patrón de Spark con que se guarda la hora del horario de tiendas (HH:mm)
  --formatos_marca_tiempo       patrones de las fechas con hora que traen su zona (2026-07-12 17:04:06-05),
                                separados por "|"; se prueban en orden
  --formatos_marca_tiempo_local patrones de las fechas con hora sin zona, en hora local (lote_03:
                                01/09/2026 20:21:25), separados por "|"
  --documento_consumidor_final  documento con que lote_03 marca la venta sin cliente (222222222222)
"""
from datetime import UTC, datetime
from functools import reduce

from pyspark.sql import DataFrame
from pyspark.sql import functions as F
from pyspark.sql.utils import AnalysisException

from comun.calidad import ControlCalidad
from comun.cuarentena import guardar_en_cuarentena, preparar_filas_para_cuarentena
from comun.deduplicacion import (
    MOTIVO_NO_ES_MAS_NUEVA_QUE_SILVER,
    comparar_con_lo_que_ya_esta_en_silver,
    separar_ganadoras_y_duplicadas_por_llave,
)
from comun.entidades_silver import CAMPOS_ANIDADOS_EN_FACTURA, definir_entidades_silver
from comun.glue import (
    configurar_logs_del_job,
    iniciar_job_glue,
    leer_parametros_del_job,
)
from comun.hash_registro import calcular_hash_sha256_de_columnas
from comun.iceberg import (
    crear_configuracion_spark_con_iceberg,
    crear_tabla_iceberg_si_no_existe,
)
from comun.nombres_columnas import (
    calcular_prioridad_del_lote,
    pasar_nombre_a_snake_case,
)
from comun.parametros import separar_lista_por_comas, separar_lista_por_separador
from comun.transformaciones_silver import (
    agregar_anio_mes_y_marcas_de_factura,
    completar_tienda_con_datos_del_municipio,
    despivotar_metas_a_una_fila_por_mes,
    marcar_cliente_empresa_y_municipio_valido,
    pasar_columnas_a_los_nombres_de_silver,
    separar_lineas_de_la_version_ganadora_de_su_factura,
    separar_lista_json_en_filas,
    separar_metas_validas_de_las_descartadas,
)

logger = configurar_logs_del_job("job_to_silver")

parametros = leer_parametros_del_job([
    "bucket", "lotes", "entidades", "catalogo_iceberg", "base_silver",
    "zona_horaria", "formatos_fecha", "formato_hora", "formatos_marca_tiempo", "formatos_marca_tiempo_local",
    "documento_consumidor_final",
])
bucket = parametros["bucket"]
lotes = separar_lista_por_comas(parametros["lotes"])
CATALOGO = parametros["catalogo_iceberg"]
BASE_SILVER = parametros["base_silver"]
ZONA_HORARIA = parametros["zona_horaria"]
FORMATOS_FECHA = separar_lista_por_separador(parametros["formatos_fecha"], "|")
FORMATO_HORA = parametros["formato_hora"]
FORMATOS_MARCA_TIEMPO = separar_lista_por_separador(parametros["formatos_marca_tiempo"], "|")
FORMATOS_MARCA_TIEMPO_LOCAL = separar_lista_por_separador(parametros["formatos_marca_tiempo_local"], "|")
UBICACION_SILVER = f"s3://{bucket}/silver"

spark_context, spark, job = iniciar_job_glue(
    parametros, crear_configuracion_spark_con_iceberg(CATALOGO, UBICACION_SILVER)
)

ENTIDADES = definir_entidades_silver(
    FORMATOS_FECHA, FORMATOS_MARCA_TIEMPO, FORMATOS_MARCA_TIEMPO_LOCAL, ZONA_HORARIA, FORMATO_HORA,
    parametros["documento_consumidor_final"],
)
control = ControlCalidad(lotes, datetime.now(UTC), logger)
TABLA_CUARENTENA = "registros_descartados"
MOTIVO_LLAVE_NULA = "llave_nula"


def nombre_tabla_silver(entidad: str) -> str:
    return f"{CATALOGO}.{BASE_SILVER}.{entidad}"


def leer_tabla_silver(entidad: str) -> DataFrame:
    return spark.table(nombre_tabla_silver(entidad))


def leer_lote_de_bronze(entidad: str, lote: str) -> DataFrame | None:
    """Un lote de una entidad, con los nombres de columna de silver y su prioridad. None si el lote no la trae."""
    try:
        datos = spark.read.parquet(f"s3://{bucket}/bronze/{entidad}/fuente=*/lote={lote}/")
    except AnalysisException:
        return None
    datos = datos.toDF(*[pasar_nombre_a_snake_case(columna) for columna in datos.columns])
    return pasar_columnas_a_los_nombres_de_silver(datos, entidad).withColumn(
        "_prioridad", F.lit(calcular_prioridad_del_lote(lote))
    )


def unir_lotes_de_bronze(entidad: str) -> DataFrame | None:
    """Junta todos los lotes pedidos de una entidad. Las metas se pasan a una fila por mes y, para
    detalle y pagos, se agregan los que llegan anidados dentro de las facturas de lote_02."""
    campo_anidado = next((campo for campo, destino in CAMPOS_ANIDADOS_EN_FACTURA.items() if destino == entidad), None)
    columnas_bronze = [pasar_nombre_a_snake_case(nombre) for nombre in ENTIDADES[entidad]["columnas"]]
    partes = []
    for lote in lotes:
        datos_lote = leer_lote_de_bronze(entidad, lote)
        if datos_lote is not None:
            partes.append(despivotar_metas_a_una_fila_por_mes(datos_lote) if entidad == "metas_venta" else datos_lote)
        if campo_anidado:
            facturas_lote = leer_lote_de_bronze("factura", lote)
            if facturas_lote is not None and campo_anidado in facturas_lote.columns:
                partes.append(separar_lista_json_en_filas(facturas_lote, campo_anidado, columnas_bronze))
    if not partes:
        return None
    datos = partes[0]
    for parte in partes[1:]:
        datos = datos.unionByName(parte, allowMissingColumns=True)
    return datos


def aplicar_reglas_propias_de_la_entidad(entidad: str, datos: DataFrame) -> tuple[DataFrame, DataFrame | None]:
    """Cruces, marcas y descartes que solo aplican a algunas entidades, después de deduplicar.
    Devuelve (filas que siguen, filas descartadas con _motivo o None)."""
    if entidad == "tienda":
        return completar_tienda_con_datos_del_municipio(datos, leer_tabla_silver("divipola_geografia"), control), None
    if entidad == "metas_venta":
        return separar_metas_validas_de_las_descartadas(datos, leer_tabla_silver("tienda"))
    if entidad == "cliente":
        return marcar_cliente_empresa_y_municipio_valido(datos, leer_tabla_silver("divipola_geografia")), None
    if entidad == "factura":
        return agregar_anio_mes_y_marcas_de_factura(datos, ZONA_HORARIA, control), None
    return datos, None


def procesar_entidad_en_silver(entidad: str):
    definicion = ENTIDADES[entidad]
    llave_duplicidad = definicion["llave_duplicidad"]
    columna_version = definicion.get("version") or "_prioridad"
    columnas_negocio = list(definicion["columnas"])

    datos_bronze = unir_lotes_de_bronze(entidad)
    if datos_bronze is None:
        logger.info("%s: ninguno de los lotes %s la trae, se omite", entidad, lotes)
        return
    datos_bronze = datos_bronze.cache()
    control.registrar_conteo(entidad, "filas_bronze", datos_bronze.count())
    descartes = []  # filas que no entran a silver, cada una con su _motivo

    # 1. Tipar y estandarizar. _hash_contenido sirve para reconocer el mismo registro escrito distinto.
    tipados = datos_bronze.select(
        *[expresion.alias(nombre) for nombre, expresion in definicion["columnas"].items()],
        "_lote", "_fecha_ingesta", "_hash_registro", "_prioridad",
    ).withColumn("_hash_contenido", calcular_hash_sha256_de_columnas(columnas_negocio))

    # 2. Sin llave no se puede validar la duplicidad: la fila va a la cuarentena
    llave_incompleta = " OR ".join(f"{columna} IS NULL" for columna in llave_duplicidad)
    descartes.append(tipados.filter(llave_incompleta).withColumn("_motivo", F.lit(MOTIVO_LLAVE_NULA)))
    tipados = tipados.filter(f"NOT ({llave_incompleta})")

    # 3. Detalle y pagos: solo las líneas del lote de la versión ganadora de su factura
    if definicion.get("sigue_a_factura"):
        tipados, lineas_descartadas = separar_lineas_de_la_version_ganadora_de_su_factura(
            tipados, leer_tabla_silver("factura")
        )
        descartes.append(lineas_descartadas)

    # 4. Duplicados por llave: una fila por llave de duplicidad, según el criterio de comun/deduplicacion.py
    ganadoras, duplicadas = separar_ganadoras_y_duplicadas_por_llave(tipados, llave_duplicidad, columna_version)
    descartes.append(duplicadas)

    ganadoras, descartadas_por_regla = aplicar_reglas_propias_de_la_entidad(entidad, ganadoras)
    if descartadas_por_regla is not None:
        descartes.append(descartadas_por_regla)

    # 5. Comparar con lo que ya hay en silver: solo entra lo nuevo o lo más nuevo
    particionada = definicion.get("particionada", False)
    if particionada:
        # anio y mes al final, como columnas de partición
        ganadoras = ganadoras.select(*[c for c in ganadoras.columns if c not in ("anio", "mes")], "anio", "mes")
    ganadoras = ganadoras.cache()
    crear_tabla_iceberg_si_no_existe(
        spark, nombre_tabla_silver(entidad), ganadoras, f"{UBICACION_SILVER}/{entidad}",
        columnas_particion=["anio", "mes"] if particionada else [],
    )
    clasificadas = comparar_con_lo_que_ya_esta_en_silver(
        ganadoras, leer_tabla_silver(entidad), llave_duplicidad, columna_version
    ).cache()
    for clase, filas in clasificadas.groupBy("_clase").count().collect():
        if clase != MOTIVO_NO_ES_MAS_NUEVA_QUE_SILVER:
            control.registrar_conteo(entidad, clase, filas)
    descartes.append(
        clasificadas.filter(F.col("_clase") == MOTIVO_NO_ES_MAS_NUEVA_QUE_SILVER).withColumnRenamed("_clase", "_motivo")
    )
    clasificadas.filter(F.col("_clase") != MOTIVO_NO_ES_MAS_NUEVA_QUE_SILVER).drop("_clase").createOrReplaceTempView(
        "origen"
    )
    condicion_misma_llave = " AND ".join(f"destino.{columna} = origen.{columna}" for columna in llave_duplicidad)
    spark.sql(
        f"MERGE INTO {nombre_tabla_silver(entidad)} destino USING origen ON {condicion_misma_llave} "
        f"WHEN MATCHED AND origen.{columna_version} > destino.{columna_version} THEN UPDATE SET * "
        "WHEN NOT MATCHED THEN INSERT *"
    )

    # 6. Todo lo que no entró queda en la cuarentena, con su motivo
    filas_cuarentena = [
        preparar_filas_para_cuarentena(entidad, descartadas, llave_duplicidad, columnas_negocio, control.fecha_proceso)
        for descartadas in descartes
    ]
    guardar_en_cuarentena(
        spark, nombre_tabla_silver(TABLA_CUARENTENA), f"{UBICACION_SILVER}/{TABLA_CUARENTENA}",
        reduce(DataFrame.unionByName, filas_cuarentena), control, entidad,
    )
    control.registrar_conteo(entidad, "filas_silver", leer_tabla_silver(entidad).count())
    spark.catalog.clearCache()


entidades_pedidas = (
    list(ENTIDADES) if parametros["entidades"] == "todas" else separar_lista_por_comas(parametros["entidades"])
)
entidades_desconocidas = [entidad for entidad in entidades_pedidas if entidad not in ENTIDADES]
if entidades_desconocidas:
    raise ValueError(f"Entidades desconocidas: {entidades_desconocidas}. Disponibles: {list(ENTIDADES)}")

# Se recorren en el orden de ENTIDADES (tienda después de DIVIPOLA, detalle y pagos después de factura)
for entidad in [entidad for entidad in ENTIDADES if entidad in entidades_pedidas]:
    logger.info("=== %s (lotes %s)", entidad, lotes)
    procesar_entidad_en_silver(entidad)

control.agregar_conteos_a_tabla(spark, nombre_tabla_silver("control_calidad"), f"{UBICACION_SILVER}/control_calidad")
logger.info("Listo: %d conteos en %s.control_calidad", len(control.conteos), BASE_SILVER)
job.commit()
