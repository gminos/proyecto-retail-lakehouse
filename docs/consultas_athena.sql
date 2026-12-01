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
