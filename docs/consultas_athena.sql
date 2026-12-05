-- Validación del Avance 1 en Athena (workgroup ceiba-wg)
-- Los conteos de bronze deben coincidir con Neon (scripts/verificar_conteos.sql)

SELECT 'factura' AS tabla, count(*) AS filas FROM ceiba_bronze.factura
UNION ALL SELECT 'detalle_factura', count(*) FROM ceiba_bronze.detalle_factura
UNION ALL SELECT 'pago_factura',    count(*) FROM ceiba_bronze.pago_factura
UNION ALL SELECT 'cliente',         count(*) FROM ceiba_bronze.cliente
UNION ALL SELECT 'tienda',          count(*) FROM ceiba_bronze.tienda
UNION ALL SELECT 'producto',        count(*) FROM ceiba_bronze.producto
UNION ALL SELECT 'divipola_geografia', count(*) FROM ceiba_bronze.divipola_geografia
UNION ALL SELECT 'festivos_colombia',  count(*) FROM ceiba_bronze.festivos_colombia
UNION ALL SELECT 'metas_venta',        count(*) FROM ceiba_bronze.metas_venta;

-- Columnas de control presentes y sin nulos
SELECT _origen, _fuente, _lote, _fecha_ingesta, fuente, lote,
       count(*) AS filas,
       count(_hash_registro) AS con_hash,
       count(DISTINCT _hash_registro) AS hashes_distintos
FROM ceiba_bronze.factura
GROUP BY 1, 2, 3, 4, 5, 6;

-- Particiones de landing
SELECT fuente, fecha_ingesta, count(*) FROM ceiba_landing.factura GROUP BY 1, 2;

-- Avance 2 · lotes en bronze (filas del archivo, sin deduplicar)
-- Esperado en factura: lote_01 = 40.419 (40.258 hashes distintos), lote_02 = 40.210 (40.054)
SELECT fuente, lote, _origen, _fuente,
       count(*) AS filas,
       count(_hash_registro) AS con_hash,
       count(DISTINCT _hash_registro) AS hashes_distintos
FROM ceiba_bronze.factura
WHERE fuente IN ('lote_01', 'lote_02')
GROUP BY 1, 2, 3, 4
ORDER BY 1;

SELECT 'detalle_factura' AS tabla, fuente, count(*) AS filas FROM ceiba_bronze.detalle_factura WHERE fuente = 'lote_01' GROUP BY 2
UNION ALL SELECT 'pago_factura', fuente, count(*) FROM ceiba_bronze.pago_factura WHERE fuente = 'lote_01' GROUP BY 2
UNION ALL SELECT 'cliente', fuente, count(*) FROM ceiba_bronze.cliente WHERE fuente IN ('lote_01', 'lote_02') GROUP BY 2;
-- Esperado: detalle_factura 151.280 · pago_factura 41.952 · cliente lote_01 2.628 y lote_02 2.622

-- Avance 2 · silver (tablas Iceberg)
-- Conteos por regla de la última corrida de job_to_silver: bronze - descartadas = silver
SELECT entidad, regla, filas
FROM ceiba_silver.control_calidad
WHERE fecha_proceso = (SELECT max(fecha_proceso) FROM ceiba_silver.control_calidad)
ORDER BY entidad, regla;

-- Cuadre por entidad en la última corrida de cada una (esperado: sin filas):
-- bronze = descartadas (todas quedan en la cuarentena) + insertadas + reemplazan + ya estaban sin cambios
WITH ultima AS (SELECT entidad, max(fecha_proceso) AS fecha_proceso FROM ceiba_silver.control_calidad GROUP BY entidad),
     conteos AS (
       SELECT c.entidad,
              max(CASE WHEN regla = 'filas_bronze' THEN filas END) AS bronze,
              sum(CASE WHEN regla LIKE 'descartada_%' THEN filas ELSE 0 END) AS descartadas,
              sum(CASE WHEN regla IN ('insertada', 'version_nueva_reemplaza', 'ya_estaba_en_silver_sin_cambios')
                       THEN filas ELSE 0 END) AS a_silver
       FROM ceiba_silver.control_calidad c JOIN ultima u ON u.entidad = c.entidad AND u.fecha_proceso = c.fecha_proceso
       GROUP BY c.entidad)
SELECT entidad, bronze, descartadas, a_silver, bronze - descartadas - a_silver AS diferencia
FROM conteos WHERE bronze - descartadas - a_silver <> 0;

-- Cuarentena: filas descartadas por entidad y motivo
SELECT entidad, motivo, count(*) AS filas
FROM ceiba_silver.registros_descartados
GROUP BY 1, 2 ORDER BY 1, 2;

-- Por qué salió una factura: la llave y el registro completo de cada descarte
SELECT motivo, llave, _lote, registro
FROM ceiba_silver.registros_descartados
WHERE entidad = 'factura' AND motivo = 'version_anterior_misma_llave'
LIMIT 20;

-- Facturas por lote: bronze vs silver (lo que falta en silver son duplicados o versiones reemplazadas)
WITH bronze AS (SELECT lote, count(*) AS filas FROM ceiba_bronze.factura GROUP BY lote),
     silver AS (SELECT _lote, count(*) AS filas, count_if(estado = 'A') AS anuladas FROM ceiba_silver.factura GROUP BY _lote)
SELECT bronze.lote, bronze.filas AS bronze, silver.filas AS silver, silver.anuladas
FROM bronze LEFT JOIN silver ON silver._lote = bronze.lote ORDER BY 1;

-- Códigos DANE de 4 dígitos que silver completa con el cero inicial (clientes, por lote)
SELECT lote, count_if(length(coalesce(cod_municipio_dane, codmunicipiodane)) = 4) AS dane_4_digitos
FROM ceiba_bronze.cliente GROUP BY lote ORDER BY 1;

-- Ninguna llave repetida en silver (filas = llaves)
SELECT count(*) AS filas, count(DISTINCT (cod_tienda, prefijo, numero)) AS llaves FROM ceiba_silver.factura;
SELECT count(*) AS filas, count(DISTINCT (cod_tienda, prefijo, numero, linea)) AS llaves FROM ceiba_silver.detalle_factura;

-- Facturas por lote y estado (las anuladas después en un lote reemplazan a la emitida del dump)
SELECT _lote, estado, count(*) FROM ceiba_silver.factura GROUP BY 1, 2 ORDER BY 1, 2;

-- El total de cada factura cuadra con su detalle y sus pagos (esperado: 0 en las tres columnas)
WITH detalle AS (SELECT cod_tienda, prefijo, numero, sum(total_linea) AS total_lineas FROM ceiba_silver.detalle_factura GROUP BY 1, 2, 3),
     pagos AS (SELECT cod_tienda, prefijo, numero, sum(valor) AS total_pagos FROM ceiba_silver.pago_factura GROUP BY 1, 2, 3)
SELECT count(*) FILTER (WHERE detalle.total_lineas IS NULL) AS sin_detalle,
       count(*) FILTER (WHERE abs(detalle.total_lineas - factura.total) > 1) AS detalle_no_cuadra,
       count(*) FILTER (WHERE abs(pagos.total_pagos - factura.total) > 1) AS pagos_no_cuadra
FROM ceiba_silver.factura
LEFT JOIN detalle USING (cod_tienda, prefijo, numero)
LEFT JOIN pagos USING (cod_tienda, prefijo, numero);

-- Venta neta (total - IVA) de facturas emitidas por mes, en hora de Colombia
SELECT anio, mes, count(*) AS facturas, sum(total - iva) AS venta_neta
FROM ceiba_silver.factura WHERE estado = 'E' GROUP BY 1, 2 ORDER BY 1, 2;

-- Avance 2 · gold (modelo estrella, ceiba_gold)
-- Filas por tabla
SELECT 'fact_venta_linea' AS tabla, count(*) AS filas FROM ceiba_gold.fact_venta_linea
UNION ALL SELECT 'fact_pago', count(*) FROM ceiba_gold.fact_pago
UNION ALL SELECT 'fact_meta_venta', count(*) FROM ceiba_gold.fact_meta_venta
UNION ALL SELECT 'dim_cliente', count(*) FROM ceiba_gold.dim_cliente
UNION ALL SELECT 'dim_producto', count(*) FROM ceiba_gold.dim_producto
UNION ALL SELECT 'dim_tienda', count(*) FROM ceiba_gold.dim_tienda
UNION ALL SELECT 'dim_fecha', count(*) FROM ceiba_gold.dim_fecha;

-- Gold cuadra con silver: facturas emitidas y venta total (esperado: las dos filas iguales)
SELECT 'silver' AS capa, count(*) AS facturas, sum(total) AS venta_total FROM ceiba_silver.factura WHERE estado = 'E'
UNION ALL
SELECT 'gold', count(DISTINCT factura_key), sum(venta_total) FROM ceiba_gold.fact_venta_linea;

-- Ningún hecho sin dimensión (esperado: 0 en todas)
SELECT count_if(t.tienda_key IS NULL) AS sin_tienda, count_if(p.producto_key IS NULL) AS sin_producto,
       count_if(c.cliente_key IS NULL) AS sin_cliente, count_if(f.fecha_key IS NULL) AS sin_fecha
FROM ceiba_gold.fact_venta_linea v
LEFT JOIN ceiba_gold.dim_tienda t ON t.tienda_key = v.tienda_key
LEFT JOIN ceiba_gold.dim_producto p ON p.producto_key = v.producto_key
LEFT JOIN ceiba_gold.dim_cliente c ON c.cliente_key = v.cliente_key
LEFT JOIN ceiba_gold.dim_fecha f ON f.fecha_key = v.fecha_key;

-- Venta neta por mes y canal sobre la estrella (la misma consulta que hace la API en Neon dw)
SELECT t.cod_tienda, date_format(f.fecha, '%Y-%m') AS mes, c.cod_canal,
       sum(v.venta_total) AS venta_total, sum(v.venta_neta) AS venta_neta,
       count(DISTINCT v.factura_key) AS facturas, round(sum(v.cantidad), 2) AS unidades
FROM ceiba_gold.fact_venta_linea v
JOIN ceiba_gold.dim_tienda t ON t.tienda_key = v.tienda_key
JOIN ceiba_gold.dim_fecha f ON f.fecha_key = v.fecha_key
JOIN ceiba_gold.dim_canal c ON c.canal_key = v.canal_key
GROUP BY 1, 2, 3 ORDER BY 1, 2, 3 LIMIT 20;
