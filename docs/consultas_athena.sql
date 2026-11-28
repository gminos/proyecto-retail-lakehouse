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
