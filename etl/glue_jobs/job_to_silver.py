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
  - Detalle y pagos siguen a su factura: cada factura toma las líneas del lote más reciente que
    las traiga, sin pasar del lote de su versión ganadora (lote_01 manda algunas anulaciones solo
    con el encabezado, y ahí se conservan las líneas del dump). Las filas sin factura en silver se
    descartan (huérfanas).
  - Código DANE: se completa con ceros a la izquierda hasta 5 dígitos (5001 -> 05001).
  - Tienda sin coordenadas: se usan las del municipio (DIVIPOLA) y se marca coordenadas_imputadas.
  - Metas de tiendas que no existen (BOG025): se descartan.

Volver a correr el job con los mismos lotes no cambia nada: el MERGE solo actualiza cuando la
versión que llega es estrictamente más nueva.

Cada corrida deja en ceiba_silver.control_calidad cuántas filas quitó o cambió cada regla.

Parámetros:
  --bucket
  --lotes      lotes de bronze a procesar, en orden de llegada (full_inicial,catalogos_inicial,lote_01,...)
  --entidades  entidades a procesar o "todas"
"""
import logging
import re
import sys
from datetime import UTC, datetime

from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.conf import SparkConf
from pyspark.context import SparkContext
from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F
from pyspark.sql import types as T
from pyspark.sql.utils import AnalysisException

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger("ceiba.job_to_silver")

parametros = getResolvedOptions(sys.argv, ["JOB_NAME", "bucket", "lotes", "entidades"])
bucket = parametros["bucket"]
lotes = [lote.strip() for lote in parametros["lotes"].split(",") if lote.strip()]

CATALOGO = "glue_catalog"
BASE_SILVER = "ceiba_silver"
UBICACION_SILVER = f"s3://{bucket}/silver"

configuracion_spark = (
    SparkConf()
    .set("spark.sql.extensions", "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions")
    .set(f"spark.sql.catalog.{CATALOGO}", "org.apache.iceberg.spark.SparkCatalog")
    .set(f"spark.sql.catalog.{CATALOGO}.catalog-impl", "org.apache.iceberg.aws.glue.GlueCatalog")
    .set(f"spark.sql.catalog.{CATALOGO}.io-impl", "org.apache.iceberg.aws.s3.S3FileIO")
    .set(f"spark.sql.catalog.{CATALOGO}.warehouse", UBICACION_SILVER)
    .set("spark.sql.session.timeZone", "UTC")
    # Con CORRECTED, una fecha que no cumple el patrón da NULL en lugar de una excepción
    .set("spark.sql.legacy.timeParserPolicy", "CORRECTED")
)
spark_context = SparkContext.getOrCreate(conf=configuracion_spark)
glue_context = GlueContext(spark_context)
spark = glue_context.spark_session
job = Job(glue_context)
job.init(parametros["JOB_NAME"], parametros)

fecha_proceso = datetime.now(UTC)
MARCADOR_NULO = "∅"

# Formatos de fecha y zona horaria en variables, no sueltos donde se usan (patrones de Spark)
ZONA_HORARIA = "America/Bogota"
FORMATO_FECHA = "yyyy-MM-dd"
FORMATO_HORA = "HH:mm"
# Cada fuente trae las marcas de tiempo distinto:
#   neon 2025-06-08 21:36:53Z · lote_01 2026-07-12 17:04:06-05 · lote_02 2026-08-19T16:34:26Z
FORMATOS_MARCA_TIEMPO = [
    "yyyy-MM-dd HH:mm:ssX",
    "yyyy-MM-dd'T'HH:mm:ssX",
    "yyyy-MM-dd HH:mm:ss.SSSX",
    "yyyy-MM-dd'T'HH:mm:ss.SSSX",
]


# ---------------------------------------------------------------------------
# Conversión de tipos. Todas reciben el nombre de la columna en bronze (ya en snake_case).
# ---------------------------------------------------------------------------
def texto(columna: str):
    """Texto sin espacios a los lados; la cadena vacía pasa a NULL."""
    return F.when(F.trim(F.col(columna)) != "", F.trim(F.col(columna)))


def entero(columna: str):
    return texto(columna).cast("decimal(18,3)").cast("int")


def decimal(columna: str, precision: int = 14, escala: int = 2):
    return texto(columna).cast(f"decimal({precision},{escala})")


def booleano(columna: str):
    return texto(columna).cast("boolean")


def fecha(columna: str):
    return F.to_date(F.substring(texto(columna), 1, 10), FORMATO_FECHA)


def marca_tiempo(columna: str):
    """Instante con zona horaria: prueba cada formato de FORMATOS_MARCA_TIEMPO hasta que uno sirva."""
    valor = texto(columna)
    return F.coalesce(*[F.to_timestamp(valor, formato) for formato in FORMATOS_MARCA_TIEMPO])


def hora(columna: str):
    """Neon guarda la hora del horario como 1970-01-01 07:00:00Z: se deja solo HH:mm."""
    return F.date_format(marca_tiempo(columna), FORMATO_HORA)


def codigo_dane(columna: str, digitos: int = 5):
    """El Excel y algunos registros pierden el cero inicial: 5001 -> 05001."""
    return F.lpad(F.regexp_replace(texto(columna), r"\.0$", ""), digitos, "0")


# ---------------------------------------------------------------------------
# Definición de cada entidad: columnas de silver (nombre -> expresión), llave y versión.
# ---------------------------------------------------------------------------
ENTIDADES = {
    "divipola_geografia": {
        "columnas": {
            "cod_municipio_dane": codigo_dane("codigo_municipio"),
            "nombre_municipio": texto("nombre_municipio"),
            "cod_departamento": codigo_dane("codigo_departamento", 2),
            "nombre_departamento": texto("nombre_departamento"),
            "region": texto("region"),
            "latitud": decimal("latitud", 9, 6),
            "longitud": decimal("longitud", 9, 6),
        },
        "llave": ["cod_municipio_dane"],
    },
    "festivos_colombia": {
        "columnas": {"fecha": fecha("fecha"), "nombre": texto("nombre_del_festivo"), "tipo": texto("tipo")},
        # El 30-jun-2025 caen dos festivos (Sagrado Corazón y San Pedro y San Pablo): la fecha sola no es llave
        "llave": ["fecha", "nombre"],
    },
    "zona_comercial": {
        "columnas": {
            "cod_zona": texto("cod_zona"),
            "nombre": texto("nombre"),
            "gerente_zona": texto("gerente_zona"),
            "activa": booleano("activa"),
        },
        "llave": ["cod_zona"],
    },
    "categoria": {
        "columnas": {
            "cod_categoria": texto("cod_categoria"),
            "nombre": texto("nombre"),
            "cod_categoria_padre": texto("cod_categoria_padre"),
            "nivel": entero("nivel"),
        },
        "llave": ["cod_categoria"],
    },
    "marca": {
        "columnas": {
            "cod_marca": texto("cod_marca"),
            "nombre": texto("nombre"),
            "es_marca_propia": booleano("es_marca_propia"),
            "pais_origen": texto("pais_origen"),
        },
        "llave": ["cod_marca"],
    },
    "canal_venta": {
        "columnas": {"cod_canal": texto("cod_canal"), "nombre": texto("nombre"), "es_digital": booleano("es_digital")},
        "llave": ["cod_canal"],
    },
    "medio_pago": {
        "columnas": {"cod_medio_pago": texto("cod_medio_pago"), "nombre": texto("nombre"), "tipo": texto("tipo")},
        "llave": ["cod_medio_pago"],
    },
    "producto": {
        "columnas": {
            "sku": texto("sku"),
            "ean13": texto("ean13"),
            "descripcion": texto("descripcion"),
            "cod_categoria": texto("cod_categoria"),
            "cod_marca": texto("cod_marca"),
            "unidad_medida": texto("unidad_medida"),
            "contenido": decimal("contenido", 12, 3),
            "es_granel": booleano("es_granel"),
            "tarifa_iva": decimal("tarifa_iva", 5, 2),
            "activo": booleano("activo"),
            "fecha_creacion": fecha("fecha_creacion"),
        },
        "llave": ["sku"],
    },
    "precio_producto": {
        "columnas": {
            "sku": texto("sku"),
            "cod_zona": texto("cod_zona"),
            "vigente_desde": fecha("vigente_desde"),
            "vigente_hasta": fecha("vigente_hasta"),
            "precio_venta": decimal("precio_venta"),
        },
        "llave": ["sku", "cod_zona", "vigente_desde"],
    },
    "caja": {
        "columnas": {
            "cod_tienda": texto("cod_tienda"),
            "num_caja": entero("num_caja"),
            "tipo": texto("tipo"),
            "serial_equipo": texto("serial_equipo"),
            "activa": booleano("activa"),
        },
        "llave": ["cod_tienda", "num_caja"],
    },
    "horario_tienda": {
        "columnas": {
            "cod_tienda": texto("cod_tienda"),
            "dia_semana": entero("dia_semana"),
            "vigente_desde": fecha("vigente_desde"),
            "vigente_hasta": fecha("vigente_hasta"),
            "hora_apertura": hora("hora_apertura"),
            "hora_cierre": hora("hora_cierre"),
            "es_24h": booleano("es_24h"),
        },
        "llave": ["cod_tienda", "dia_semana", "vigente_desde"],
    },
    "tienda": {
        "columnas": {
            "cod_tienda": texto("cod_tienda"),
            "nombre": texto("nombre"),
            "formato": texto("formato"),
            "cod_zona": texto("cod_zona"),
            "cod_municipio_dane": codigo_dane("cod_municipio_dane"),
            "direccion": texto("direccion"),
            "barrio": texto("barrio"),
            "latitud": decimal("latitud", 9, 6),
            "longitud": decimal("longitud", 9, 6),
            "area_venta_m2": decimal("area_venta_m2", 10, 2),
            "estado": texto("estado"),
            "fecha_apertura": fecha("fecha_apertura"),
            "fecha_cierre": fecha("fecha_cierre"),
            "telefono": texto("telefono"),
            "updated_at": marca_tiempo("updated_at"),
        },
        "llave": ["cod_tienda"],
        "version": "updated_at",
    },
    "metas_venta": {
        # Se pasa de una columna por mes (ene_25, feb_25, ...) a una fila por tienda y mes
        "columnas": {
            "cod_tienda": texto("codigo_tienda"),
            "anio": entero("anio"),
            "mes": entero("mes"),
            "meta_venta": decimal("meta_venta", 16, 2),
        },
        "llave": ["cod_tienda", "anio", "mes"],
    },
    "cliente": {
        "columnas": {
            "tipo_documento": texto("tipo_documento"),
            "numero_documento": texto("numero_documento"),
            "nombres": texto("nombres"),
            "apellidos": texto("apellidos"),
            "razon_social": texto("razon_social"),
            "email": texto("email"),
            "celular": texto("celular"),
            "fecha_nacimiento": fecha("fecha_nacimiento"),
            "genero": texto("genero"),
            "cod_municipio_dane": codigo_dane("cod_municipio_dane"),
            "autoriza_datos": booleano("autoriza_datos"),
            "fecha_registro": marca_tiempo("fecha_registro"),
            "updated_at": marca_tiempo("updated_at"),
        },
        "llave": ["tipo_documento", "numero_documento"],
        "version": "updated_at",
    },
    "factura": {
        "columnas": {
            "cod_tienda": texto("cod_tienda"),
            "prefijo": texto("prefijo"),
            "numero": entero("numero"),
            "cufe": texto("cufe"),
            "fecha_hora": marca_tiempo("fecha_hora"),
            "num_caja": entero("num_caja"),
            "cod_canal": texto("cod_canal"),
            "cliente_tipo_doc": texto("cliente_tipo_doc"),
            "cliente_num_doc": texto("cliente_num_doc"),
            "subtotal": decimal("subtotal"),
            "descuento": decimal("descuento"),
            "iva": decimal("iva"),
            "total": decimal("total"),
            "estado": texto("estado"),
            "updated_at": marca_tiempo("updated_at"),
        },
        "llave": ["cod_tienda", "prefijo", "numero"],
        "version": "updated_at",
        "particionada": True,
    },
    "detalle_factura": {
        "columnas": {
            "cod_tienda": texto("cod_tienda"),
            "prefijo": texto("prefijo"),
            "numero": entero("numero"),
            "linea": entero("linea"),
            "sku": texto("sku"),
            "cantidad": decimal("cantidad", 12, 3),
            "precio_unitario": decimal("precio_unitario"),
            "descuento_linea": decimal("descuento_linea"),
            "iva_linea": decimal("iva_linea"),
            "total_linea": decimal("total_linea"),
        },
        "llave": ["cod_tienda", "prefijo", "numero", "linea"],
        "sigue_a_factura": True,
        "particionada": True,
    },
    "pago_factura": {
        "columnas": {
            "cod_tienda": texto("cod_tienda"),
            "prefijo": texto("prefijo"),
            "numero": entero("numero"),
            "secuencia": entero("secuencia"),
            "cod_medio_pago": texto("cod_medio_pago"),
            "valor": decimal("valor"),
            "franquicia": texto("franquicia"),
            "cuotas": entero("cuotas"),
            "num_autorizacion": texto("num_autorizacion"),
        },
        "llave": ["cod_tienda", "prefijo", "numero", "secuencia"],
        "sigue_a_factura": True,
        "particionada": True,
    },
}

# El orden importa: tienda se cruza con DIVIPOLA, metas con tienda, y detalle y pagos con factura
ORDEN_ENTIDADES = list(ENTIDADES)

# Listas anidadas de lote_02/ventas.jsonl: campo de la factura -> entidad de silver
ANIDADOS_EN_FACTURA = {"detalle": "detalle_factura", "pagos": "pago_factura"}

LLAVE_FACTURA = ["cod_tienda", "prefijo", "numero"]
MESES = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6,
         "jul": 7, "ago": 8, "sep": 9, "oct": 10, "nov": 11, "dic": 12}


def a_snake_case(nombre: str) -> str:
    """codTienda -> cod_tienda. Los nombres que ya están en snake_case no cambian."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", nombre).lower()


def prioridad_lote(lote: str) -> int:
    """Orden de llegada: full_inicial y catalogos_inicial = 0, lote_01 = 1, lote_02 = 2..."""
    numero_lote = re.search(r"(\d+)$", lote)
    return int(numero_lote.group(1)) if numero_lote else 0


def tabla_silver(entidad: str) -> str:
    return f"{CATALOGO}.{BASE_SILVER}.{entidad}"


def tabla_existe(entidad: str) -> bool:
    try:
        spark.table(tabla_silver(entidad))
        return True
    except AnalysisException:
        return False


def leer_bronze(entidad: str, lote: str) -> DataFrame | None:
    """Un lote de una entidad, con columnas en snake_case. None si ese lote no trae la entidad."""
    ruta = f"s3://{bucket}/bronze/{entidad}/fuente=*/lote={lote}/"
    try:
        datos = spark.read.parquet(ruta)
    except AnalysisException:
        return None
    return datos.toDF(*[a_snake_case(columna) for columna in datos.columns]).withColumn(
        "_prioridad", F.lit(prioridad_lote(lote))
    )


def separar_anidados(facturas_bronze: DataFrame, campo: str, entidad: str) -> DataFrame:
    """lote_02: cada factura trae su detalle o sus pagos como texto JSON. Se pasa a una fila por elemento."""
    columnas_bronze = [a_snake_case(nombre) for nombre in ENTIDADES[entidad]["columnas"]]
    campos_elemento = [columna for columna in columnas_bronze if columna not in LLAVE_FACTURA]
    # En el JSON los campos vienen en camelCase: precio_unitario -> precioUnitario
    esquema = T.ArrayType(T.StructType([
        T.StructField(re.sub(r"_([a-z])", lambda letra: letra.group(1).upper(), campo_elemento), T.StringType())
        for campo_elemento in campos_elemento
    ]))
    elementos = facturas_bronze.select(
        *LLAVE_FACTURA, "_lote", "_fecha_ingesta", "_prioridad",
        F.explode(F.from_json(F.col(campo), esquema)).alias("elemento"),
    )
    elementos = elementos.select(
        *LLAVE_FACTURA, "_lote", "_fecha_ingesta", "_prioridad",
        *[F.col(f"elemento.{campo_json.name}").alias(a_snake_case(campo_json.name))
          for campo_json in esquema.elementType.fields],
    )
    # Hash del elemento, equivalente al _hash_registro de bronze para las filas que llegan en CSV
    return elementos.withColumn(
        "_hash_registro",
        F.sha2(F.concat_ws("|", *[F.coalesce(F.col(columna), F.lit(MARCADOR_NULO)) for columna in columnas_bronze]), 256),
    )


def despivotar_metas(metas_bronze: DataFrame) -> DataFrame:
    """metas_venta trae un mes por columna (ene_25 ... dic_26): se pasa a una fila por tienda y mes."""
    columnas_mes = [columna for columna in metas_bronze.columns if re.fullmatch(r"[a-z]{3}_\d{2}", columna)]
    filas_mes = F.explode(F.array(*[
        F.struct(
            F.lit(str(2000 + int(columna[-2:]))).alias("anio"),
            F.lit(str(MESES[columna[:3]])).alias("mes"),
            F.col(columna).alias("meta_venta"),
        )
        for columna in columnas_mes
    ])).alias("fila_mes")
    metas_por_mes = metas_bronze.select(
        "codigo_tienda", "_lote", "_fecha_ingesta", "_hash_registro", "_prioridad", filas_mes
    ).select("*", "fila_mes.*").drop("fila_mes")
    # Cada mes es un registro: el hash de la fila del Excel se combina con el año y el mes
    return metas_por_mes.withColumn(
        "_hash_registro", F.sha2(F.concat_ws("|", "_hash_registro", "anio", "mes"), 256)
    )


def unir_lotes(entidad: str) -> DataFrame | None:
    """Junta todos los lotes pedidos de una entidad, ya con los nombres de columna de bronze en snake_case."""
    partes = []
    for lote in lotes:
        datos_lote = leer_bronze(entidad, lote)
        if datos_lote is not None:
            partes.append(despivotar_metas(datos_lote) if entidad == "metas_venta" else datos_lote)
        if entidad in ANIDADOS_EN_FACTURA.values():
            facturas_lote = leer_bronze("factura", lote)
            campo = next(campo for campo, destino in ANIDADOS_EN_FACTURA.items() if destino == entidad)
            if facturas_lote is not None and campo in facturas_lote.columns:
                partes.append(separar_anidados(facturas_lote, campo, entidad))
    if not partes:
        return None
    datos = partes[0]
    for parte in partes[1:]:
        datos = datos.unionByName(parte, allowMissingColumns=True)
    return datos


# ---------------------------------------------------------------------------
# Control de calidad: cada regla deja su conteo en ceiba_silver.control_calidad
# ---------------------------------------------------------------------------
conteos_calidad = []


def registrar(entidad: str, regla: str, filas: int):
    conteos_calidad.append((fecha_proceso, ",".join(lotes), entidad, regla, int(filas)))
    logger.info("%s · %s: %d", entidad, regla, filas)


def guardar_control_calidad():
    esquema = T.StructType([
        T.StructField("fecha_proceso", T.TimestampType()),
        T.StructField("lotes", T.StringType()),
        T.StructField("entidad", T.StringType()),
        T.StructField("regla", T.StringType()),
        T.StructField("filas", T.LongType()),
    ])
    conteos = spark.createDataFrame(conteos_calidad, esquema)
    crear_tabla("control_calidad", conteos, particionada=False)
    conteos.writeTo(tabla_silver("control_calidad")).append()


# ---------------------------------------------------------------------------
# Procesamiento de una entidad
# ---------------------------------------------------------------------------
def enriquecer(entidad: str, datos: DataFrame) -> DataFrame:
    """Cruces propios de cada entidad, después de tipar."""
    if entidad == "tienda":
        municipios = spark.table(tabla_silver("divipola_geografia")).select(
            "cod_municipio_dane", "nombre_municipio", "nombre_departamento", "region",
            F.col("latitud").alias("latitud_municipio"), F.col("longitud").alias("longitud_municipio"),
        )
        datos = datos.join(municipios, "cod_municipio_dane", "left")
        registrar(entidad, "municipio_no_esta_en_divipola", datos.filter(F.col("nombre_municipio").isNull()).count())
        datos = (
            datos.withColumn("coordenadas_imputadas", F.col("latitud").isNull() | F.col("longitud").isNull())
            .withColumn("latitud", F.coalesce("latitud", "latitud_municipio"))
            .withColumn("longitud", F.coalesce("longitud", "longitud_municipio"))
            .drop("latitud_municipio", "longitud_municipio")
        )
        registrar(entidad, "coordenadas_imputadas_del_municipio", datos.filter("coordenadas_imputadas").count())
    elif entidad == "metas_venta":
        # Celdas vacías del Excel: esa tienda no tiene meta ese mes (no es una meta en cero)
        registrar(entidad, "meta_vacia_descartada", datos.filter(F.col("meta_venta").isNull()).count())
        datos = datos.filter(F.col("meta_venta").isNotNull())
        tiendas = spark.table(tabla_silver("tienda")).select("cod_tienda")
        metas_sin_tienda = datos.join(tiendas, "cod_tienda", "left_anti")
        registrar(entidad, "meta_de_tienda_inexistente_descartada", metas_sin_tienda.count())
        datos = datos.join(tiendas, "cod_tienda", "left_semi")
    elif entidad == "cliente":
        municipios = spark.table(tabla_silver("divipola_geografia")).select("cod_municipio_dane")
        datos = datos.withColumn("es_empresa", F.col("tipo_documento") == "NIT").join(
            municipios.withColumn("municipio_en_divipola", F.lit(True)), "cod_municipio_dane", "left"
        ).withColumn(
            "municipio_en_divipola", F.coalesce("municipio_en_divipola", F.lit(False))
        )
    elif entidad == "factura":
        hora_colombia = F.from_utc_timestamp("fecha_hora", ZONA_HORARIA)
        datos = (
            datos.withColumn("es_consumidor_final", F.col("cliente_num_doc").isNull())
            .withColumn("en_contingencia", F.col("cufe").isNull())
            .withColumn("anio", F.year(hora_colombia))
            .withColumn("mes", F.month(hora_colombia))
        )
        registrar(entidad, "fecha_hora_sin_formato_valido", datos.filter(F.col("fecha_hora").isNull()).count())
    return datos


def asociar_a_factura(entidad: str, datos: DataFrame) -> DataFrame:
    """Detalle y pagos: cada factura toma las líneas del lote más reciente que las traiga, sin pasar
    del lote de su versión ganadora. Un lote puede mandar solo el encabezado de una factura anulada
    (lote_01 lo hace): en ese caso se conservan las líneas que ya venían del dump."""
    facturas = spark.table(tabla_silver("factura")).select(
        *LLAVE_FACTURA, F.col("_prioridad").alias("_prioridad_factura"), "anio", "mes"
    )
    datos = datos.join(facturas, LLAVE_FACTURA, "left")
    huerfanos = datos.filter(F.col("_prioridad_factura").isNull()).count()
    registrar(entidad, "huerfanos_sin_factura_descartados", huerfanos)
    con_factura = datos.filter(F.col("_prioridad") <= F.col("_prioridad_factura"))
    lote_de_las_lineas = F.max("_prioridad").over(Window.partitionBy(*LLAVE_FACTURA))
    elegidas = (
        con_factura.withColumn("_prioridad_lineas", lote_de_las_lineas)
        .filter(F.col("_prioridad") == F.col("_prioridad_lineas"))
        .drop("_prioridad_factura", "_prioridad_lineas")
    ).cache()
    registrar(entidad, "de_otra_version_de_la_factura_descartados", datos.count() - huerfanos - elegidas.count())
    return elegidas


def crear_tabla(entidad: str, datos: DataFrame, particionada: bool):
    columnas = ", ".join(f"`{campo.name}` {campo.dataType.simpleString()}" for campo in datos.schema.fields)
    particion = "PARTITIONED BY (anio, mes)" if particionada else ""
    spark.sql(
        f"CREATE TABLE IF NOT EXISTS {tabla_silver(entidad)} ({columnas}) USING iceberg {particion} "
        f"LOCATION '{UBICACION_SILVER}/{entidad}' TBLPROPERTIES ('format-version'='2')"
    )


def procesar(entidad: str):
    definicion = ENTIDADES[entidad]
    llave = definicion["llave"]
    version = definicion.get("version")

    datos_bronze = unir_lotes(entidad)
    if datos_bronze is None:
        logger.info("%s: ninguno de los lotes %s la trae, se omite", entidad, lotes)
        return
    datos_bronze = datos_bronze.cache()
    registrar(entidad, "filas_bronze", datos_bronze.count())

    # 1. Duplicados exactos (mismo _hash_registro)
    sin_exactos = datos_bronze.dropDuplicates(["_hash_registro"])
    filas_sin_exactos = sin_exactos.count()
    registrar(entidad, "duplicado_exacto_descartado", datos_bronze.count() - filas_sin_exactos)

    # 2. Tipar y estandarizar
    columnas_negocio = list(definicion["columnas"])
    tipados = sin_exactos.select(
        *[expresion.alias(nombre) for nombre, expresion in definicion["columnas"].items()],
        "_lote", "_fecha_ingesta", "_hash_registro", "_prioridad",
    ).withColumn(
        "_hash_contenido",
        F.sha2(F.concat_ws("|", *[F.coalesce(F.col(columna).cast("string"), F.lit(MARCADOR_NULO))
                                  for columna in columnas_negocio]), 256),
    )
    filas_llave_nula = tipados.filter(" OR ".join(f"{columna} IS NULL" for columna in llave)).count()
    registrar(entidad, "llave_nula_descartada", filas_llave_nula)
    tipados = tipados.dropna(subset=llave)

    # Detalle y pagos: primero se quedan solo los del lote de la versión ganadora de su factura
    if definicion.get("sigue_a_factura"):
        tipados = asociar_a_factura(entidad, tipados).cache()
    filas_tipadas = tipados.count()

    # 3. Duplicados tras tipar (mismo contenido con otro formato): se queda el que llegó primero
    primero_por_contenido = Window.partitionBy("_hash_contenido").orderBy("_prioridad", "_hash_registro")
    sin_duplicados = (
        tipados.withColumn("_orden", F.row_number().over(primero_por_contenido))
        .filter("_orden = 1").drop("_orden")
    ).cache()
    filas_sin_duplicados = sin_duplicados.count()
    registrar(entidad, "duplicado_tras_tipar_descartado", filas_tipadas - filas_sin_duplicados)

    # 4. Misma llave dentro del lote: gana la versión más nueva; si empatan, la que llegó primero
    columna_version = version or "_prioridad"
    mejor_version = Window.partitionBy(*llave).orderBy(
        F.col(columna_version).desc_nulls_last(), F.col("_prioridad").asc(), F.col("_hash_registro").asc()
    )
    candidatos = (
        sin_duplicados.withColumn("_orden", F.row_number().over(mejor_version))
        .filter("_orden = 1").drop("_orden")
    ).cache()
    filas_candidatos = candidatos.count()
    registrar(entidad, "version_vieja_en_el_lote_descartada", filas_sin_duplicados - filas_candidatos)

    candidatos = enriquecer(entidad, candidatos)

    # 5. Comparar con lo que ya hay en silver y hacer el upsert
    particionada = definicion.get("particionada", False)
    if particionada:
        # anio y mes al final, como columnas de partición
        candidatos = candidatos.select(*[c for c in candidatos.columns if c not in ("anio", "mes")], "anio", "mes")
    candidatos = candidatos.cache()
    crear_tabla(entidad, candidatos, particionada)

    condicion_llave = " AND ".join(f"destino.{columna} = origen.{columna}" for columna in llave)
    condicion_mas_nueva = f"origen.{columna_version} > destino.{columna_version}"
    existentes = spark.table(tabla_silver(entidad)).select(
        *llave, F.col(columna_version).alias("_version_destino"), F.lit(True).alias("_ya_en_silver")
    )
    clasificados = candidatos.join(existentes, llave, "left").withColumn(
        "_clase",
        F.when(F.col("_ya_en_silver").isNull(), "nueva")
        .when(F.col(columna_version) > F.col("_version_destino"), "reemplaza")
        .otherwise("ya_existe"),
    )
    for clase, filas in clasificados.groupBy("_clase").count().collect():
        registrar(entidad, {"nueva": "insertada", "reemplaza": "version_nueva_reemplaza",
                            "ya_existe": "ya_estaba_en_silver_descartada"}[clase], filas)

    candidatos.createOrReplaceTempView("origen")
    spark.sql(
        f"MERGE INTO {tabla_silver(entidad)} destino USING origen ON {condicion_llave} "
        f"WHEN MATCHED AND {condicion_mas_nueva} THEN UPDATE SET * "
        "WHEN NOT MATCHED THEN INSERT *"
    )
    registrar(entidad, "filas_silver", spark.table(tabla_silver(entidad)).count())
    spark.catalog.clearCache()


entidades_pedidas = (
    ORDEN_ENTIDADES if parametros["entidades"] == "todas"
    else [entidad.strip() for entidad in parametros["entidades"].split(",") if entidad.strip()]
)
entidades_desconocidas = [entidad for entidad in entidades_pedidas if entidad not in ENTIDADES]
if entidades_desconocidas:
    raise ValueError(f"Entidades desconocidas: {entidades_desconocidas}. Disponibles: {ORDEN_ENTIDADES}")

for entidad in [entidad for entidad in ORDEN_ENTIDADES if entidad in entidades_pedidas]:
    logger.info("=== %s (lotes %s)", entidad, lotes)
    procesar(entidad)

guardar_control_calidad()
logger.info("Listo: %d conteos en %s.control_calidad", len(conteos_calidad), BASE_SILVER)
job.commit()
