"""
Tablas preagregadas de Neon dw para la API del tablero. Sin Spark: se prueba con pytest.

Cada endpoint de ventas o pagos de la API lee una de estas tablas en lugar de agrupar los hechos en
cada consulta (agrupar fact_venta_linea tarda de 5 a 8 segundos; leer la tabla, milisegundos).
job_gold_to_neon las refresca al final de cada carga, todas en una sola transacción: quien consulta
ve las de antes o las nuevas, nunca una mezcla. Las tablas las crea el rol dueño en
etl/sql/neon_dw_esquema.sql, con las mismas columnas que aquí.

Mismas reglas que scripts/generar_mock.py y que los archivos de web/public/data/mock/:
  venta_total = lo que paga el cliente (IVA incluido); venta_neta = venta_total - IVA;
  facturas = facturas distintas; unidades = suma de cantidades (hay productos por peso);
  mes = AAAA-MM de la fecha de la factura en hora de Colombia (fecha_key ya viene en esa hora).
Solo hay facturas emitidas: los hechos no guardan las anuladas.

En el SQL, {esquema} es el esquema de la estrella (gold).
"""

AGREGADOS = {
    # Grano: tienda x mes x canal
    "agg_ventas_tienda_mes_canal": {
        "columnas": ["cod_tienda", "mes", "cod_canal", "venta_total", "venta_neta", "facturas", "unidades"],
        "select": """
            select tienda.cod_tienda,
                   to_char(fecha.fecha, 'YYYY-MM'),
                   canal.cod_canal,
                   sum(venta.venta_total),
                   sum(venta.venta_neta),
                   count(distinct venta.factura_key),
                   round(sum(venta.cantidad), 2)
            from {esquema}.fact_venta_linea venta
            join {esquema}.dim_tienda tienda using (tienda_key)
            join {esquema}.dim_fecha fecha using (fecha_key)
            join {esquema}.dim_canal canal using (canal_key)
            group by 1, 2, 3
        """,
    },
    # Grano: categoría del producto x mes (con el nombre de su categoría padre)
    "agg_ventas_categoria_mes": {
        "columnas": ["cod_categoria", "categoria", "categoria_padre", "mes", "venta_neta", "unidades"],
        "select": """
            select producto.cod_categoria,
                   producto.categoria,
                   producto.categoria_padre,
                   to_char(fecha.fecha, 'YYYY-MM'),
                   sum(venta.venta_neta),
                   round(sum(venta.cantidad), 2)
            from {esquema}.fact_venta_linea venta
            join {esquema}.dim_producto producto using (producto_key)
            join {esquema}.dim_fecha fecha using (fecha_key)
            where producto.cod_categoria is not null
            group by 1, 2, 3, 4
        """,
    },
    # Grano: marca x mes
    "agg_ventas_marca_mes": {
        "columnas": ["cod_marca", "marca", "es_marca_propia", "mes", "venta_neta", "unidades"],
        "select": """
            select producto.cod_marca,
                   producto.marca,
                   producto.es_marca_propia,
                   to_char(fecha.fecha, 'YYYY-MM'),
                   sum(venta.venta_neta),
                   round(sum(venta.cantidad), 2)
            from {esquema}.fact_venta_linea venta
            join {esquema}.dim_producto producto using (producto_key)
            join {esquema}.dim_fecha fecha using (fecha_key)
            where producto.cod_marca is not null
            group by 1, 2, 3, 4
        """,
    },
    # Grano: formato de tienda x día de la semana x hora x festivo. dias_calendario cuenta los días de
    # ese tipo (día de la semana y festivo o no) entre la primera y la última venta, para que el
    # tablero compare días normales con festivos por promedio diario.
    "agg_ventas_dia_hora": {
        "columnas": ["formato", "dia_semana", "hora", "es_festivo", "venta_neta", "facturas", "dias_calendario"],
        "select": """
            with periodo_con_ventas as (
                select min(fecha_key) as desde, max(fecha_key) as hasta from {esquema}.fact_venta_linea
            ),
            dias_por_tipo as (
                select dia.dia_semana, dia.es_festivo, count(*) as dias_calendario
                from {esquema}.dim_fecha dia
                join periodo_con_ventas periodo on dia.fecha_key between periodo.desde and periodo.hasta
                group by 1, 2
            )
            select tienda.formato,
                   fecha.dia_semana,
                   venta.hora,
                   fecha.es_festivo,
                   sum(venta.venta_neta),
                   count(distinct venta.factura_key),
                   dias.dias_calendario
            from {esquema}.fact_venta_linea venta
            join {esquema}.dim_tienda tienda using (tienda_key)
            join {esquema}.dim_fecha fecha using (fecha_key)
            join dias_por_tipo dias on dias.dia_semana = fecha.dia_semana and dias.es_festivo = fecha.es_festivo
            group by 1, 2, 3, 4, 7
        """,
    },
    # Grano: tienda x mes x medio de pago
    "agg_pagos_tienda_mes_medio": {
        "columnas": ["cod_tienda", "mes", "cod_medio_pago", "valor", "pagos"],
        "select": """
            select tienda.cod_tienda,
                   to_char(fecha.fecha, 'YYYY-MM'),
                   medio.cod_medio_pago,
                   sum(pago.valor),
                   count(*)
            from {esquema}.fact_pago pago
            join {esquema}.dim_tienda tienda using (tienda_key)
            join {esquema}.dim_fecha fecha using (fecha_key)
            join {esquema}.dim_medio_pago medio using (medio_pago_key)
            group by 1, 2, 3
        """,
    },
}


def construir_sentencias_para_refrescar_agregados(esquema: str) -> list[str]:
    """DELETE e INSERT ... SELECT de cada tabla preagregada, para correrlas en una sola transacción.
    Se usa DELETE y no TRUNCATE: el rol de carga solo puede leer y escribir filas, y así quien
    consulta sigue viendo los datos anteriores hasta el COMMIT."""
    sentencias = []
    for tabla, definicion in AGREGADOS.items():
        select = " ".join(definicion["select"].format(esquema=esquema).split())
        sentencias.append(f"delete from {esquema}.{tabla}")
        sentencias.append(f"insert into {esquema}.{tabla} ({', '.join(definicion['columnas'])}) {select}")
    return sentencias
