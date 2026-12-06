"""
Dimensiones y hechos de gold (modelo estrella). Cada función recibe las tablas de silver que
necesita y devuelve la tabla de gold; no lee ni escribe nada por su cuenta.

Grano de los hechos:
  fact_venta_linea  una fila por línea de factura EMITIDA (las anuladas no son venta)
  fact_pago         una fila por pago de factura emitida
  fact_meta_venta   una fila por tienda y mes

Tablas de referencia para el tablero (no las usan los hechos):
  dim_festivo         una fila por festivo, con su tipo
  dim_horario_tienda  una fila por tienda y día de la semana, con el horario vigente
"""
from pyspark.sql import Column, DataFrame, Window
from pyspark.sql import functions as F

from comun.entidades_silver import LLAVE_FACTURA
from comun.fechas import calcular_llave_de_fecha_aaaammdd, convertir_utc_a_hora_local
from comun.llaves_sustitutas import (
    calcular_llave_sustituta_de_columnas,
    calcular_llave_sustituta_de_texto,
)

NOMBRES_DIA = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
NOMBRES_MES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
               "septiembre", "octubre", "noviembre", "diciembre"]
# Llave de negocio del cliente genérico de las ventas sin cliente
LLAVE_CONSUMIDOR_FINAL = "CONSUMIDOR_FINAL"
ESTADO_FACTURA_EMITIDA = "E"


# ---------------------------------------------------------------------------
# Dimensiones
# ---------------------------------------------------------------------------
def construir_dim_fecha(
    facturas: DataFrame, festivos: DataFrame, zona_horaria: str, formato_llave_fecha: str
) -> DataFrame:
    """Calendario de años completos, desde el primero hasta el último con facturas o festivos."""
    festivos_por_fecha = festivos.groupBy("fecha").agg(
        F.concat_ws(" / ", F.sort_array(F.collect_set("nombre"))).alias("nombre_festivo")
    )
    fechas_factura = facturas.select(F.to_date(convertir_utc_a_hora_local("fecha_hora", zona_horaria)).alias("fecha"))
    limites = fechas_factura.unionByName(festivos_por_fecha.select("fecha")).agg(
        F.min("fecha").alias("desde"), F.max("fecha").alias("hasta")
    )
    calendario = limites.select(
        F.explode(F.sequence(F.trunc("desde", "year"), F.last_day(F.make_date(F.year("hasta"), F.lit(12), F.lit(1)))))
        .alias("fecha")
    )
    dia_semana_iso = ((F.dayofweek("fecha") + 5) % 7) + 1  # 1 = lunes ... 7 = domingo
    return calendario.join(festivos_por_fecha, "fecha", "left").select(
        calcular_llave_de_fecha_aaaammdd(F.col("fecha"), formato_llave_fecha).alias("fecha_key"),
        "fecha",
        F.year("fecha").alias("anio"),
        F.quarter("fecha").alias("trimestre"),
        F.month("fecha").alias("mes"),
        F.element_at(F.array(*[F.lit(nombre) for nombre in NOMBRES_MES]), F.month("fecha")).alias("nombre_mes"),
        F.dayofmonth("fecha").alias("dia"),
        dia_semana_iso.alias("dia_semana"),
        F.element_at(F.array(*[F.lit(nombre) for nombre in NOMBRES_DIA]), dia_semana_iso).alias("nombre_dia"),
        (dia_semana_iso >= 6).alias("es_fin_de_semana"),
        F.col("nombre_festivo").isNotNull().alias("es_festivo"),
        "nombre_festivo",
    )


def construir_dim_tienda(tiendas: DataFrame, zonas: DataFrame, municipios: DataFrame) -> DataFrame:
    """Tienda con su zona comercial, municipio, departamento, región y coordenadas. Además guarda las
    coordenadas del casco urbano del municipio (DIVIPOLA), que el mapa del tablero usa cuando ninguna
    tienda del municipio trae las suyas."""
    nombres_zona = zonas.select("cod_zona", F.col("nombre").alias("nombre_zona"))
    coordenadas_municipio = municipios.select(
        "cod_municipio_dane",
        F.col("latitud").alias("latitud_municipio"),
        F.col("longitud").alias("longitud_municipio"),
    )
    return (
        tiendas.join(nombres_zona, "cod_zona", "left")
        .join(coordenadas_municipio, "cod_municipio_dane", "left")
        .select(
            calcular_llave_sustituta_de_columnas("cod_tienda").alias("tienda_key"),
            "cod_tienda", "nombre", "formato", "cod_zona", "nombre_zona",
            "cod_municipio_dane",
            F.col("nombre_municipio").alias("municipio"),
            F.col("nombre_departamento").alias("departamento"),
            "region", "latitud", "longitud", "coordenadas_imputadas",
            "latitud_municipio", "longitud_municipio",
            "area_venta_m2", "estado", "fecha_apertura", "fecha_cierre",
        )
    )


def construir_dim_festivo(festivos: DataFrame, formato_llave_fecha: str) -> DataFrame:
    """Una fila por festivo de Colombia (un mismo día puede tener dos, como el 30-jun-2025)."""
    return festivos.select(
        calcular_llave_de_fecha_aaaammdd(F.col("fecha"), formato_llave_fecha).alias("fecha_key"),
        "fecha", "nombre", "tipo",
    )


def construir_dim_horario_tienda(horarios: DataFrame, tiendas: DataFrame) -> DataFrame:
    """Horario vigente (sin vigente_hasta) de cada tienda y día de la semana. Si una tienda tiene dos
    horarios abiertos para el mismo día, gana el que empezó a regir más tarde. Solo tiendas que existen."""
    mas_reciente_primero = Window.partitionBy("cod_tienda", "dia_semana").orderBy(F.col("vigente_desde").desc())
    return (
        horarios.filter(F.col("vigente_hasta").isNull())
        .join(tiendas.select("cod_tienda"), "cod_tienda", "left_semi")
        .withColumn("orden", F.row_number().over(mas_reciente_primero))
        .filter(F.col("orden") == 1)
        .select(
            calcular_llave_sustituta_de_columnas("cod_tienda").alias("tienda_key"),
            "dia_semana", "hora_apertura", "hora_cierre", "es_24h", "vigente_desde",
        )
    )


def construir_dim_canal(canales: DataFrame) -> DataFrame:
    return canales.select(
        calcular_llave_sustituta_de_columnas("cod_canal").alias("canal_key"), "cod_canal", "nombre", "es_digital"
    )


def construir_dim_medio_pago(medios_pago: DataFrame) -> DataFrame:
    return medios_pago.select(
        calcular_llave_sustituta_de_columnas("cod_medio_pago").alias("medio_pago_key"),
        "cod_medio_pago", "nombre", "tipo",
    )


def construir_dim_producto(productos: DataFrame, categorias: DataFrame, marcas: DataFrame) -> DataFrame:
    """Producto con su categoría, categoría padre y marca."""
    datos_categoria = categorias.select(
        "cod_categoria", F.col("nombre").alias("categoria"), F.col("nivel").alias("nivel_categoria"),
        "cod_categoria_padre",
    )
    datos_categoria_padre = categorias.select(
        F.col("cod_categoria").alias("cod_categoria_padre"), F.col("nombre").alias("categoria_padre")
    )
    datos_marca = marcas.select("cod_marca", F.col("nombre").alias("marca"), "es_marca_propia", "pais_origen")
    return (
        productos.join(datos_categoria, "cod_categoria", "left")
        .join(datos_categoria_padre, "cod_categoria_padre", "left")
        .join(datos_marca, "cod_marca", "left")
        .select(
            calcular_llave_sustituta_de_columnas("sku").alias("producto_key"),
            "sku", "ean13", "descripcion", "unidad_medida", "contenido", "es_granel", "tarifa_iva", "activo",
            "cod_categoria", "categoria", "nivel_categoria", "cod_categoria_padre", "categoria_padre",
            "cod_marca", "marca", "es_marca_propia", "pais_origen",
        )
    )


def calcular_rango_de_edad(fecha_nacimiento: Column) -> Column:
    """Edad a hoy, agrupada en rangos (gold no guarda la fecha de nacimiento)."""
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


def construir_dim_cliente(clientes: DataFrame, municipios: DataFrame, zona_horaria: str) -> DataFrame:
    """Sin nombres, correo, celular ni fecha de nacimiento: el enunciado pide anonimizar. El documento
    solo queda como hash (documento_hash), útil para contar clientes distintos. Incluye una fila para
    el consumidor final (ventas sin cliente)."""
    datos_municipio = municipios.select(
        "cod_municipio_dane",
        F.col("nombre_municipio").alias("municipio"),
        F.col("nombre_departamento").alias("departamento"),
        "region",
    )
    clientes_anonimos = clientes.join(datos_municipio, "cod_municipio_dane", "left").select(
        calcular_llave_sustituta_de_columnas("tipo_documento", "numero_documento").alias("cliente_key"),
        F.sha2(F.concat_ws("|", "tipo_documento", "numero_documento"), 256).alias("documento_hash"),
        "tipo_documento",
        "es_empresa",
        F.lit(False).alias("es_consumidor_final"),
        "genero",
        calcular_rango_de_edad(F.col("fecha_nacimiento")).alias("rango_edad"),
        "cod_municipio_dane", "municipio", "departamento", "region",
        "autoriza_datos",
        F.to_date(convertir_utc_a_hora_local("fecha_registro", zona_horaria)).alias("fecha_registro"),
    )
    consumidor_final = clientes.sparkSession.range(1).select(
        calcular_llave_sustituta_de_texto(F.lit(LLAVE_CONSUMIDOR_FINAL)).alias("cliente_key"),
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
    return clientes_anonimos.unionByName(consumidor_final)


# ---------------------------------------------------------------------------
# Hechos
# ---------------------------------------------------------------------------
def preparar_encabezados_de_facturas_emitidas(
    facturas: DataFrame, zona_horaria: str, formato_llave_fecha: str
) -> DataFrame:
    """Encabezado de cada factura emitida con sus llaves de dimensión. Las anuladas no son venta."""
    fecha_hora_local = convertir_utc_a_hora_local("fecha_hora", zona_horaria)
    cliente_key = F.when(
        F.col("es_consumidor_final"), calcular_llave_sustituta_de_texto(F.lit(LLAVE_CONSUMIDOR_FINAL))
    ).otherwise(calcular_llave_sustituta_de_columnas("cliente_tipo_doc", "cliente_num_doc"))
    return facturas.filter(F.col("estado") == ESTADO_FACTURA_EMITIDA).select(
        *LLAVE_FACTURA,
        calcular_llave_sustituta_de_columnas(*LLAVE_FACTURA).alias("factura_key"),
        calcular_llave_de_fecha_aaaammdd(F.to_date(fecha_hora_local), formato_llave_fecha).alias("fecha_key"),
        F.hour(fecha_hora_local).alias("hora"),
        calcular_llave_sustituta_de_columnas("cod_tienda").alias("tienda_key"),
        calcular_llave_sustituta_de_columnas("cod_canal").alias("canal_key"),
        cliente_key.alias("cliente_key"),
        "anio", "mes",
    )


def construir_fact_venta_linea(detalle: DataFrame, encabezados_emitidos: DataFrame) -> DataFrame:
    return detalle.drop("anio", "mes").join(encabezados_emitidos, LLAVE_FACTURA, "inner").select(
        "factura_key", "linea", "fecha_key", "hora", "tienda_key", "canal_key",
        calcular_llave_sustituta_de_columnas("sku").alias("producto_key"),
        "cliente_key",
        "cantidad", "precio_unitario",
        F.col("descuento_linea").alias("descuento"),
        F.col("total_linea").alias("venta_total"),  # lo que paga el cliente, IVA incluido
        F.col("iva_linea").alias("iva"),
        (F.col("total_linea") - F.col("iva_linea")).cast("decimal(14,2)").alias("venta_neta"),
        "anio", "mes",
    )


def construir_fact_pago(pagos: DataFrame, encabezados_emitidos: DataFrame) -> DataFrame:
    return pagos.drop("anio", "mes").join(encabezados_emitidos, LLAVE_FACTURA, "inner").select(
        "factura_key", "secuencia", "fecha_key", "tienda_key", "canal_key",
        calcular_llave_sustituta_de_columnas("cod_medio_pago").alias("medio_pago_key"),
        "cliente_key", "valor", "cuotas", "franquicia",
        "anio", "mes",
    )


def construir_fact_meta_venta(metas: DataFrame, formato_llave_fecha: str) -> DataFrame:
    return metas.select(
        calcular_llave_sustituta_de_columnas("cod_tienda").alias("tienda_key"),
        "anio", "mes",
        # La meta es del mes: se asocia al primer día
        calcular_llave_de_fecha_aaaammdd(F.make_date("anio", "mes", F.lit(1)), formato_llave_fecha).alias("fecha_key"),
        "meta_venta",
    )
