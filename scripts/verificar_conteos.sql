-- Conteos esperados según el LEEME del docente
\pset border 2
SELECT t.tabla, t.esperado, t.real, (t.esperado IS NULL OR t.esperado = t.real) AS ok
FROM (
  SELECT 'factura' AS tabla, 648246 AS esperado, (SELECT count(*) FROM retail.factura) AS real
  UNION ALL SELECT 'detalle_factura', 2360406, (SELECT count(*) FROM retail.detalle_factura)
  UNION ALL SELECT 'pago_factura',     673044, (SELECT count(*) FROM retail.pago_factura)
  UNION ALL SELECT 'cliente',          120011, (SELECT count(*) FROM retail.cliente)
  UNION ALL SELECT 'tienda',            NULL,  (SELECT count(*) FROM retail.tienda)
  UNION ALL SELECT 'horario_tienda',    NULL,  (SELECT count(*) FROM retail.horario_tienda)
  UNION ALL SELECT 'caja',              NULL,  (SELECT count(*) FROM retail.caja)
  UNION ALL SELECT 'producto',          NULL,  (SELECT count(*) FROM retail.producto)
  UNION ALL SELECT 'precio_producto',   NULL,  (SELECT count(*) FROM retail.precio_producto)
  UNION ALL SELECT 'zona_comercial',    NULL,  (SELECT count(*) FROM retail.zona_comercial)
  UNION ALL SELECT 'categoria',         NULL,  (SELECT count(*) FROM retail.categoria)
  UNION ALL SELECT 'marca',             NULL,  (SELECT count(*) FROM retail.marca)
  UNION ALL SELECT 'canal_venta',       NULL,  (SELECT count(*) FROM retail.canal_venta)
  UNION ALL SELECT 'medio_pago',        NULL,  (SELECT count(*) FROM retail.medio_pago)
) t;

SELECT pg_size_pretty(pg_database_size(current_database())) AS tamano_base;
