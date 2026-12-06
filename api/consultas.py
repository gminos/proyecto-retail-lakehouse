"""
Consultas de la API sobre Neon dw (esquema gold).

Cada endpoint devuelve las mismas columnas, en el mismo orden, que el archivo de ejemplo del tablero
que reemplaza (web/public/data/mock/<archivo>.json), para que el front solo cambie la URL.

Esquema: etl/sql/neon_dw_esquema.sql (lo carga el job de Glue job_gold_to_neon).
  - Ventas y pagos leen las tablas preagregadas gold.agg_*, que job_gold_to_neon recalcula al final
    de cada carga (etl/glue_jobs/comun/agregados_neon.py). Agrupar los hechos en cada consulta tardaba
    de 5 a 8 segundos; leer la tabla preagregada, milisegundos.
  - Metas y catálogos leen directamente las dimensiones y fact_meta_venta, que son pequeñas.
"""
from datetime import date
from decimal import Decimal
from typing import NamedTuple

import psycopg


class Endpoint(NamedTuple):
    archivo_mock: str  # nombre del archivo de web/public/data/mock/ (sin .json) con la misma forma
    sql: str


ENDPOINTS = {
    "/ventas/tienda-mes-canal": Endpoint("ventas_tienda_mes_canal", """
        select cod_tienda, mes, cod_canal, venta_total, venta_neta, facturas, unidades
        from gold.agg_ventas_tienda_mes_canal
        order by cod_tienda, mes, cod_canal
    """),
    "/ventas/categoria-mes": Endpoint("ventas_categoria_mes", """
        select cod_categoria, categoria, categoria_padre, mes, venta_neta, unidades
        from gold.agg_ventas_categoria_mes
        order by cod_categoria, mes
    """),
    "/ventas/marca-mes": Endpoint("ventas_marca_mes", """
        select cod_marca, marca, es_marca_propia, mes, venta_neta, unidades
        from gold.agg_ventas_marca_mes
        order by cod_marca, mes
    """),
    "/ventas/dia-hora": Endpoint("ventas_dia_hora", """
        select formato, dia_semana, hora, es_festivo, venta_neta, facturas, dias_calendario
        from gold.agg_ventas_dia_hora
        order by formato, dia_semana, hora, es_festivo
    """),
    "/pagos/tienda-mes-medio": Endpoint("pagos_tienda_mes_medio", """
        select cod_tienda, mes, cod_medio_pago, valor, pagos
        from gold.agg_pagos_tienda_mes_medio
        order by cod_tienda, mes, cod_medio_pago
    """),
    "/metas/tienda-mes": Endpoint("metas_tienda_mes", """
        select tienda.cod_tienda,
               to_char(make_date(meta.anio, meta.mes, 1), 'YYYY-MM') as mes,
               meta.meta_venta as meta
        from gold.fact_meta_venta meta
        join gold.dim_tienda tienda using (tienda_key)
        order by 1, 2
    """),
    # latitud y longitud son las propias de la tienda: si gold las imputó del municipio salen en NULL,
    # como en el mock, y el mapa usa latitud_municipio y longitud_municipio.
    "/tiendas": Endpoint("tiendas", """
        select cod_tienda, nombre, formato, cod_zona, nombre_zona as zona, cod_municipio_dane,
               case when coordenadas_imputadas then null else latitud end as latitud,
               case when coordenadas_imputadas then null else longitud end as longitud,
               area_venta_m2, estado, fecha_apertura, fecha_cierre, municipio, departamento, region,
               latitud_municipio, longitud_municipio
        from gold.dim_tienda
        order by cod_tienda
    """),
    "/zonas": Endpoint("zonas", """
        select distinct cod_zona, nombre_zona as nombre
        from gold.dim_tienda
        where cod_zona is not null
        order by cod_zona
    """),
    "/canales": Endpoint("canales", """
        select cod_canal, nombre, es_digital from gold.dim_canal order by cod_canal
    """),
    "/medios-pago": Endpoint("medios_pago", """
        select cod_medio_pago, nombre, tipo from gold.dim_medio_pago order by cod_medio_pago
    """),
    "/festivos": Endpoint("festivos", """
        select fecha, nombre, tipo from gold.dim_festivo order by fecha, nombre
    """),
    "/horarios-vigentes": Endpoint("horarios_vigentes", """
        select tienda.cod_tienda, horario.dia_semana, horario.hora_apertura, horario.hora_cierre, horario.es_24h
        from gold.dim_horario_tienda horario
        join gold.dim_tienda tienda using (tienda_key)
        order by 1, 2
    """),
}

# Pesos colombianos: sin centavos, como en el mock.
COLUMNAS_EN_PESOS = {"venta_total", "venta_neta", "valor", "meta"}
# Coordenadas: con todos sus decimales (el resto de decimales se redondea a 2).
COLUMNAS_COORDENADAS = {"latitud", "longitud", "latitud_municipio", "longitud_municipio"}


def a_tipo_json(nombre_columna: str, valor):
    """Convierte un valor de Postgres al mismo formato que usan los archivos de ejemplo."""
    if valor is None:
        return None
    if nombre_columna in COLUMNAS_EN_PESOS:
        return int(round(valor))
    if nombre_columna in COLUMNAS_COORDENADAS:
        return float(valor)
    if isinstance(valor, Decimal):
        return int(valor) if valor == valor.to_integral_value() else round(float(valor), 2)
    if isinstance(valor, date):
        return valor.isoformat()  # AAAA-MM-DD
    return valor


def consultar(sql: str, conexion: psycopg.Connection) -> list[dict]:
    """Corre la consulta y devuelve las filas listas para JSON, con las columnas en el orden del SELECT."""
    with conexion.cursor() as cursor:
        cursor.execute(sql)
        filas = cursor.fetchall()
    return [{columna: a_tipo_json(columna, valor) for columna, valor in fila.items()} for fila in filas]
