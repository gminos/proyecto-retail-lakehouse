"""
job_to_bronze · Glue 5.0 (PySpark)

landing (CSV o JSON Lines, tal cual) -> bronze (Parquet) agregando las columnas de control obligatorias:
  _origen         neon | archivo
  _fuente         tabla de origen o nombre del archivo
  _lote           full_inicial | lote_01 | ...
  _fecha_ingesta  fecha en que el dato llegó a landing
  _hash_registro  SHA-256 de todas las columnas de negocio (detecta duplicados exactos)

No limpia ni deduplica: eso es responsabilidad de silver. Todo se conserva como texto.

El formato se escoge por la extensión de los archivos de la partición de landing:
  .csv    con encabezado, sin inferir tipos. El separador (',' o ';') sale del encabezado y la
          codificación (UTF-8 o Latin-1) del contenido: lote_03 llega en CSV regional (';' y Latin-1).
          El archivo de landing no se toca; bronze lo guarda ya como texto UTF-8.
  .jsonl  sin inferir tipos (primitivesAsString). Las listas anidadas (detalle y pagos de
          lote_02/ventas.jsonl) se guardan como texto JSON con to_json, para que todas las columnas
          sean texto y _hash_registro funcione igual. Silver las separa en filas.
Los nombres de columna no se cambian (codTienda o NRO_FACTURA siguen así en bronze; silver los
pasa a snake_case y a los nombres de silver).

Bronze solo agrega: cada lote queda en su propia partición lote= y nunca se sobrescribe uno
anterior. Si alguna entidad ya tiene ese lote, el job falla antes de escribir nada.

Destino: s3://<bucket>/bronze/<entidad>/fuente=<fuente>/lote=<lote>/part-*.parquet

Parámetros (todos los envía quien lanza la corrida, Step Functions o carga_full.sh):
  --bucket
  --fuente         neon | drive | lote_xx (carpeta fuente= de landing)
  --entidades      entidades separadas por coma
  --fecha_ingesta  AAAA-MM-DD (partición fecha_ingesta= de landing que se lee)
  --lote           full_inicial | catalogos_inicial | lote_xx (partición lote= de bronze)
"""
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import ArrayType, MapType, StructType

from comun.formato_csv import (
    elegir_codificacion_por_contenido,
    elegir_separador_por_encabezado,
    extraer_encabezado,
)
from comun.glue import (
    configurar_logs_del_job,
    iniciar_job_glue,
    leer_parametros_del_job,
)
from comun.hash_registro import calcular_hash_sha256_de_columnas
from comun.parametros import separar_lista_por_comas, validar_fecha_ingesta
from comun.s3 import (
    leer_archivo_por_bloques,
    leer_primeros_bytes_de_archivo,
    listar_claves_de_archivos,
    listar_extensiones_de_archivos,
    ruta_s3_tiene_archivos,
    separar_bucket_y_prefijo,
)

logger = configurar_logs_del_job("job_to_bronze")

parametros = leer_parametros_del_job(["bucket", "fuente", "entidades", "fecha_ingesta", "lote"])
spark_context, spark, job = iniciar_job_glue(parametros)

bucket, fuente, lote = parametros["bucket"], parametros["fuente"], parametros["lote"]
fecha_ingesta = validar_fecha_ingesta(parametros["fecha_ingesta"])
origen = "neon" if fuente == "neon" else "archivo"


def identificar_formato_de_landing(ruta_s3: str) -> str:
    """csv o jsonl, según la extensión de los archivos de la partición de landing."""
    extensiones = listar_extensiones_de_archivos(ruta_s3)
    if not extensiones:
        raise RuntimeError(f"No hay archivos en {ruta_s3}: revisa --fuente, --entidades y --fecha_ingesta.")
    if extensiones == {"csv"}:
        return "csv"
    if extensiones <= {"jsonl", "json"}:
        return "jsonl"
    raise RuntimeError(f"{ruta_s3} tiene archivos de formatos distintos o no soportados: {sorted(extensiones)}")


def identificar_separador_y_codificacion_de_csv(ruta_s3: str) -> tuple[str, str]:
    """(separador, codificación) de los CSV de la partición. Si hay varios archivos, todos deben
    estar escritos igual: Spark los lee juntos con las mismas opciones."""
    bucket, _ = separar_bucket_y_prefijo(ruta_s3)
    formatos_encontrados = {}
    for clave in listar_claves_de_archivos(ruta_s3):
        codificacion = elegir_codificacion_por_contenido(leer_archivo_por_bloques(bucket, clave))
        encabezado = extraer_encabezado(leer_primeros_bytes_de_archivo(bucket, clave), codificacion)
        formatos_encontrados[clave] = (elegir_separador_por_encabezado(encabezado), codificacion)
    if len(set(formatos_encontrados.values())) > 1:
        raise RuntimeError(f"{ruta_s3} tiene CSV escritos con formatos distintos: {formatos_encontrados}")
    return next(iter(formatos_encontrados.values()))


def leer_landing_como_texto(spark: SparkSession, ruta_origen: str, formato: str) -> DataFrame:
    """Lee la partición de landing sin inferir tipos: bronze guarda el dato crudo como texto."""
    if formato == "csv":
        separador, codificacion = identificar_separador_y_codificacion_de_csv(ruta_origen)
        logger.info("%s: separador %r, codificación %s", ruta_origen, separador, codificacion)
        return (
            spark.read.option("header", True).option("escape", '"').option("inferSchema", False)
            .option("sep", separador).option("encoding", codificacion)
            .csv(ruta_origen)
        )
    datos_json = spark.read.option("primitivesAsString", True).json(ruta_origen)
    # detalle y pagos llegan como listas anidadas: se guardan como texto JSON, conservando los null
    for campo in datos_json.schema.fields:
        if isinstance(campo.dataType, (ArrayType, MapType, StructType)):
            datos_json = datos_json.withColumn(campo.name, F.to_json(F.col(campo.name), {"ignoreNullFields": "false"}))
    return datos_json


def agregar_columnas_de_control(datos_landing: DataFrame, entidad: str) -> DataFrame:
    """_origen, _fuente, _lote, _fecha_ingesta y _hash_registro (sobre todas las columnas de negocio)."""
    columnas_negocio = list(datos_landing.columns)
    nombre_fuente = F.lit(entidad) if origen == "neon" else F.regexp_extract(F.input_file_name(), r"([^/]+)$", 1)
    return (
        datos_landing.withColumn("_origen", F.lit(origen))
        .withColumn("_fuente", nombre_fuente)
        .withColumn("_lote", F.lit(lote))
        .withColumn("_fecha_ingesta", F.to_date(F.lit(fecha_ingesta)))
        .withColumn("_hash_registro", calcular_hash_sha256_de_columnas(columnas_negocio))
    )


entidades = separar_lista_por_comas(parametros["entidades"])
rutas_destino = {entidad: f"s3://{bucket}/bronze/{entidad}/fuente={fuente}/lote={lote}/" for entidad in entidades}

# Se revisan todas las entidades antes de escribir, para no dejar un lote a medias
entidades_ya_cargadas = [entidad for entidad, ruta in rutas_destino.items() if ruta_s3_tiene_archivos(ruta)]
if entidades_ya_cargadas:
    raise RuntimeError(
        f"Bronze ya tiene el lote {lote} (fuente={fuente}) para {entidades_ya_cargadas}. "
        "Bronze no se sobrescribe: usa otro lote o, si de verdad hay que repetirlo, "
        "borra antes esa partición en S3."
    )

filas_por_entidad = {}
for entidad, ruta_destino in rutas_destino.items():
    ruta_origen = f"s3://{bucket}/landing/{entidad}/fuente={fuente}/fecha_ingesta={fecha_ingesta}/"
    formato = identificar_formato_de_landing(ruta_origen)
    datos_bronze = agregar_columnas_de_control(leer_landing_como_texto(spark, ruta_origen, formato), entidad)
    datos_bronze.write.mode("append").option("compression", "snappy").parquet(ruta_destino)
    filas_escritas = spark.read.parquet(ruta_destino).count()
    filas_por_entidad[entidad] = filas_escritas
    logger.info("%s (%s): %d filas -> %s", entidad, formato, filas_escritas, ruta_destino)

logger.info("Resumen: %s", filas_por_entidad)
job.commit()
