"""
Consultas de la API sobre la estrella de Neon dw (esquema gold).

Cada consulta devuelve las mismas columnas que el archivo de ejemplo del tablero que reemplaza
(web/public/data/mock/), para que el front solo cambie la URL.

Esquema: etl/sql/neon_dw_esquema.sql (lo carga el job de Glue job_gold_to_neon). Esta consulta usa
  gold.fact_venta_linea  una fila por línea de factura emitida
  gold.dim_tienda, gold.dim_fecha, gold.dim_canal
api/sql/esquema_provisional.sql es un subconjunto compatible, solo para las pruebas locales.
"""
from decimal import Decimal

import psycopg

# Mismas reglas que scripts/generar_mock.py:
#   venta_total = lo que paga el cliente (IVA incluido); venta_neta = venta_total - IVA;
#   facturas = facturas distintas; unidades = suma de cantidades (hay productos por peso).
# Solo hay facturas emitidas: la tabla de hechos no guarda las anuladas.
SQL_VENTAS_TIENDA_MES_CANAL = """
    select tienda.cod_tienda,
           to_char(fecha.fecha, 'YYYY-MM') as mes,
           canal.cod_canal,
           sum(venta.venta_total) as venta_total,
           sum(venta.venta_neta) as venta_neta,
           count(distinct venta.factura_key) as facturas,
           round(sum(venta.cantidad), 2) as unidades
    from gold.fact_venta_linea venta
    join gold.dim_tienda tienda using (tienda_key)
    join gold.dim_fecha fecha using (fecha_key)
    join gold.dim_canal canal using (canal_key)
    group by 1, 2, 3
    order by 1, 2, 3
"""

COLUMNAS_EN_PESOS = {"venta_total", "venta_neta"}


def a_tipo_json(nombre_columna: str, valor):
    """Convierte un valor de Postgres al mismo formato que usan los archivos de ejemplo."""
    if valor is None:
        return None
    if nombre_columna in COLUMNAS_EN_PESOS:
        return int(round(valor))  # pesos colombianos, sin centavos
    if isinstance(valor, Decimal):
        return int(valor) if valor == valor.to_integral_value() else round(float(valor), 2)
    return valor


def ventas_tienda_mes_canal(conexion: psycopg.Connection) -> list[dict]:
    """Ventas por tienda, mes (AAAA-MM, hora de Colombia) y canal."""
    with conexion.cursor() as cursor:
        cursor.execute(SQL_VENTAS_TIENDA_MES_CANAL)
        filas = cursor.fetchall()
    return [{columna: a_tipo_json(columna, valor) for columna, valor in fila.items()} for fila in filas]
