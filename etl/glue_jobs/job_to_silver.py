"""
job_to_silver · Glue 5.0 (PySpark + Iceberg)

bronze (texto, un lote por partición) -> silver (tablas Iceberg tipadas, sin duplicados).

Qué hace con cada entidad:
  1. Lee de bronze los lotes pedidos (--lotes) y pasa los nombres de columna a snake_case
     (lote_02 llega en camelCase: codTienda -> cod_tienda).
  2. lote_02 trae el detalle y los pagos anidados dentro de cada factura: se separan en filas.
  3. Tipa (fechas, números, booleanos) y estandariza (código DANE a 5 dígitos, vacíos a NULL).
  4. Deduplica y hace upsert con MERGE INTO por la llave de negocio.

Reglas de deduplicación (también en el README):
  - Duplicado exacto: mismo _hash_registro. Se queda una sola fila.
  - Duplicado tras tipar: el mismo registro con otro formato (122920.0 vs 122920.00, fechas en
    -05 vs UTC). Se detecta con _hash_contenido, calculado sobre las columnas ya tipadas.
  - Misma llave, versiones distintas: gana el updated_at más reciente. Si empatan, se conserva
    la versión que llegó primero (el lote más antiguo), porque es un duplicado y no un cambio.
    Así una factura anulada después (E -> A con updated_at posterior) reemplaza a la emitida.
  - Entidades sin updated_at (maestros, catálogos): gana el lote más nuevo.
  - Detalle y pagos siguen a su factura (ver comun/transformaciones_silver.py).
  - Código DANE: se completa con ceros a la izquierda hasta 5 dígitos (5001 -> 05001).
  - Tienda sin coordenadas: se usan las del municipio (DIVIPOLA) y se marca coordenadas_imputadas.
  - Metas de tiendas que no existen (BOG025): se descartan.

Volver a correr el job con los mismos lotes no cambia nada: el MERGE solo actualiza cuando la
versión que llega es estrictamente más nueva.

Cada corrida deja en ceiba_silver.control_calidad cuántas filas quitó o cambió cada regla.

Las columnas de cada entidad están en comun/entidades_silver.py y las funciones de limpieza en
comun/limpieza.py; este archivo solo tiene el flujo.

Parámetros (Terraform deja los valores por defecto; Step Functions envía --lotes en cada corrida):
  --bucket
  --lotes                  lotes de bronze a procesar, en orden de llegada (full_inicial,catalogos_inicial,lote_01,...)
  --entidades              entidades a procesar o "todas"
  --catalogo_iceberg       nombre del catálogo Iceberg en Spark (glue_catalog)
  --base_silver            base del Glue Data Catalog de silver (ceiba_silver)
  --zona_horaria           zona de las particiones anio/mes (America/Bogota)
  --formato_fecha          patrón de Spark de las fechas sin hora (yyyy-MM-dd)
  --formato_hora           patrón de Spark de la hora del horario de tiendas (HH:mm)
  --formatos_marca_tiempo  patrones de Spark de las fechas con hora, separados por "|"; se prueban en orden
"""
from datetime import UTC, datetime

from pyspark.sql import DataFrame
from pyspark.sql import functions as F
from pyspark.sql.utils import AnalysisException

from comun.calidad import ControlCalidad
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
    descartar_metas_vacias_o_de_tiendas_inexistentes,
    despivotar_metas_a_una_fila_por_mes,
    marcar_cliente_empresa_y_municipio_valido,
    quedarse_con_la_primera_fila_de_cada_grupo,
    quedarse_con_lineas_de_la_version_ganadora_de_su_factura,
    separar_lista_json_en_filas,
)

logger = configurar_logs_del_job("job_to_silver")

parametros = leer_parametros_del_job([
    "bucket", "lotes", "entidades", "catalogo_iceberg", "base_silver",
    "zona_horaria", "formato_fecha", "formato_hora", "formatos_marca_tiempo",
])
bucket = parametros["bucket"]
lotes = separar_lista_por_comas(parametros["lotes"])
CATALOGO = parametros["catalogo_iceberg"]
BASE_SILVER = parametros["base_silver"]
ZONA_HORARIA = parametros["zona_horaria"]
FORMATO_FECHA = parametros["formato_fecha"]
FORMATO_HORA = parametros["formato_hora"]
FORMATOS_MARCA_TIEMPO = separar_lista_por_separador(parametros["formatos_marca_tiempo"], "|")
UBICACION_SILVER = f"s3://{bucket}/silver"

spark_context, spark, job = iniciar_job_glue(
    parametros, crear_configuracion_spark_con_iceberg(CATALOGO, UBICACION_SILVER)
)

ENTIDADES = definir_entidades_silver(FORMATO_FECHA, FORMATOS_MARCA_TIEMPO, FORMATO_HORA)
control = ControlCalidad(lotes, datetime.now(UTC), logger)


def nombre_tabla_silver(entidad: str) -> str:
    return f"{CATALOGO}.{BASE_SILVER}.{entidad}"


def leer_tabla_silver(entidad: str) -> DataFrame:
    return spark.table(nombre_tabla_silver(entidad))


def leer_lote_de_bronze(entidad: str, lote: str) -> DataFrame | None:
    """Un lote de una entidad, con columnas en snake_case y su prioridad. None si el lote no la trae."""
    try:
        datos = spark.read.parquet(f"s3://{bucket}/bronze/{entidad}/fuente=*/lote={lote}/")
    except AnalysisException:
        return None
    return datos.toDF(*[pasar_nombre_a_snake_case(columna) for columna in datos.columns]).withColumn(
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


def aplicar_reglas_propias_de_la_entidad(entidad: str, datos: DataFrame) -> DataFrame:
    """Cruces y marcas que solo aplican a algunas entidades, después de tipar."""
    if entidad == "tienda":
        return completar_tienda_con_datos_del_municipio(datos, leer_tabla_silver("divipola_geografia"), control)
    if entidad == "metas_venta":
        return descartar_metas_vacias_o_de_tiendas_inexistentes(datos, leer_tabla_silver("tienda"), control)
    if entidad == "cliente":
        return marcar_cliente_empresa_y_municipio_valido(datos, leer_tabla_silver("divipola_geografia"))
    if entidad == "factura":
        return agregar_anio_mes_y_marcas_de_factura(datos, ZONA_HORARIA, control)
    return datos


def registrar_como_quedan_frente_a_silver(entidad: str, candidatos: DataFrame, llave: list[str], columna_version: str):
    """Cuenta cuántas filas son nuevas, cuántas reemplazan una versión vieja y cuántas ya estaban."""
    existentes = leer_tabla_silver(entidad).select(
        *llave, F.col(columna_version).alias("_version_destino"), F.lit(True).alias("_ya_en_silver")
    )
    clasificados = candidatos.join(existentes, llave, "left").withColumn(
        "_clase",
        F.when(F.col("_ya_en_silver").isNull(), "insertada")
        .when(F.col(columna_version) > F.col("_version_destino"), "version_nueva_reemplaza")
        .otherwise("ya_estaba_en_silver_descartada"),
    )
    for clase, filas in clasificados.groupBy("_clase").count().collect():
        control.registrar_conteo(entidad, clase, filas)


def procesar_entidad_en_silver(entidad: str):
    definicion = ENTIDADES[entidad]
    llave = definicion["llave"]
    columna_version = definicion.get("version") or "_prioridad"

    datos_bronze = unir_lotes_de_bronze(entidad)
    if datos_bronze is None:
        logger.info("%s: ninguno de los lotes %s la trae, se omite", entidad, lotes)
        return
    datos_bronze = datos_bronze.cache()
    filas_bronze = datos_bronze.count()
    control.registrar_conteo(entidad, "filas_bronze", filas_bronze)

    # 1. Duplicados exactos (mismo _hash_registro)
    sin_exactos = datos_bronze.dropDuplicates(["_hash_registro"])
    control.registrar_conteo(entidad, "duplicado_exacto_descartado", filas_bronze - sin_exactos.count())

    # 2. Tipar y estandarizar
    tipados = sin_exactos.select(
        *[expresion.alias(nombre) for nombre, expresion in definicion["columnas"].items()],
        "_lote", "_fecha_ingesta", "_hash_registro", "_prioridad",
    ).withColumn("_hash_contenido", calcular_hash_sha256_de_columnas(list(definicion["columnas"])))
    control.registrar_conteo(
        entidad, "llave_nula_descartada", tipados.filter(" OR ".join(f"{columna} IS NULL" for columna in llave)).count()
    )
    tipados = tipados.dropna(subset=llave)

    # Detalle y pagos: primero se quedan solo los del lote de la versión ganadora de su factura
    if definicion.get("sigue_a_factura"):
        tipados = quedarse_con_lineas_de_la_version_ganadora_de_su_factura(
            entidad, tipados, leer_tabla_silver("factura"), control
        ).cache()
    filas_tipadas = tipados.count()

    # 3. Duplicados tras tipar (mismo contenido con otro formato): se queda el que llegó primero
    sin_duplicados = quedarse_con_la_primera_fila_de_cada_grupo(
        tipados, ["_hash_contenido"], [F.col("_prioridad"), F.col("_hash_registro")]
    ).cache()
    filas_sin_duplicados = sin_duplicados.count()
    control.registrar_conteo(entidad, "duplicado_tras_tipar_descartado", filas_tipadas - filas_sin_duplicados)

    # 4. Misma llave dentro de los lotes: gana la versión más nueva; si empatan, la que llegó primero
    candidatos = quedarse_con_la_primera_fila_de_cada_grupo(
        sin_duplicados, llave,
        [F.col(columna_version).desc_nulls_last(), F.col("_prioridad").asc(), F.col("_hash_registro").asc()],
    ).cache()
    control.registrar_conteo(entidad, "version_vieja_en_el_lote_descartada", filas_sin_duplicados - candidatos.count())

    candidatos = aplicar_reglas_propias_de_la_entidad(entidad, candidatos)

    # 5. Comparar con lo que ya hay en silver y hacer el upsert
    particionada = definicion.get("particionada", False)
    if particionada:
        # anio y mes al final, como columnas de partición
        candidatos = candidatos.select(*[c for c in candidatos.columns if c not in ("anio", "mes")], "anio", "mes")
    candidatos = candidatos.cache()
    crear_tabla_iceberg_si_no_existe(
        spark, nombre_tabla_silver(entidad), candidatos, f"{UBICACION_SILVER}/{entidad}", particionada
    )
    registrar_como_quedan_frente_a_silver(entidad, candidatos, llave, columna_version)

    condicion_misma_llave = " AND ".join(f"destino.{columna} = origen.{columna}" for columna in llave)
    candidatos.createOrReplaceTempView("origen")
    spark.sql(
        f"MERGE INTO {nombre_tabla_silver(entidad)} destino USING origen ON {condicion_misma_llave} "
        f"WHEN MATCHED AND origen.{columna_version} > destino.{columna_version} THEN UPDATE SET * "
        "WHEN NOT MATCHED THEN INSERT *"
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
