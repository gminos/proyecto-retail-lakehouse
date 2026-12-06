"""
Funciones compartidas por los jobs de Glue de etl/glue_jobs/.

Cada job solo describe su flujo (leer -> transformar -> escribir); las funciones están aquí,
separadas por tema:

  glue.py                    arranque del job (logs, parámetros, sesión de Spark)
  iceberg.py                 configuración del catálogo Iceberg y escritura de tablas
  s3.py                      consultas a S3 (particiones y extensiones de archivos)
  fechas.py                  hora local y llave de fecha AAAAMMDD
  hash_registro.py           hash SHA-256 de un registro (_hash_registro, _hash_contenido)
  nombres_columnas.py        snake_case y camelCase (sin Spark, se prueba con pytest)
  parametros.py              listas y fecha de ingesta que llegan como parámetro (sin Spark)
  limpieza.py                conversión de tipos y estandarización de silver
  entidades_silver.py        columnas, llave y versión de cada entidad de silver
  transformaciones_silver.py reglas de silver (anidados, metas, cruces con DIVIPOLA y factura)
  calidad.py                 conteos de control de calidad de silver
  llaves_sustitutas.py       llaves sustitutas deterministas de gold
  modelo_estrella.py         dimensiones y hechos de gold
  conexion_neon.py           conexión a Neon desde Secrets Manager y JDBC
  sql_neon.py                SQL de la carga a Neon dw (sin Spark, se prueba con pytest)
  agregados_neon.py          SQL de las tablas preagregadas de la API en Neon dw (sin Spark)

En AWS, Terraform empaqueta esta carpeta en comun.zip y se la pasa a cada job con --extra-py-files.
En local (scripts/glue_local.sh), la carpeta está junto a los jobs y Python la encuentra sola.
"""
