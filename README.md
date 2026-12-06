# Lakehouse retail Ceiba en AWS

Proyecto final del módulo de Programación Distribuida: sistema de datos de punta a punta para Ceiba,
una cadena ficticia de 150 tiendas en 62 municipios de Colombia.

**Arquitectura:** Neon (OLTP) y Drive → S3 (`landing` → `bronze` → `silver` → `gold`) con AWS Glue (PySpark) →
Neon (modelo estrella) → API Gateway + Lambda → tablero web (Next.js en Vercel).
Orquestación con Step Functions e infraestructura con Terraform.

**Tablero:** https://ceiba-tablero.vercel.app (ventas desde la API sobre Neon dw, con corte a agosto de 2026).

![Tablero de ventas de Ceiba: KPIs, filtros y ranking de tiendas](docs/img/tablero.png)

[Ver el tablero completo](docs/img/tablero_completo.png): metas, tiendas abiertas, mapa, canales y medios de pago, día × hora, categorías y marcas.

## Estructura
```
infra/            Terraform (módulos storage, security, catalog, etl, api, observability)
etl/glue_jobs/    Jobs PySpark de Glue (job_extract_neon, job_to_bronze, job_to_silver, job_to_gold, job_gold_to_neon)
etl/glue_jobs/comun/  Funciones compartidas por los jobs (limpieza, entidades de silver, modelo estrella, Neon...)
etl/tests/        Pruebas con pytest de comun/ (las de Spark se saltan si no hay PySpark)
etl/sql/         Esquema de la estrella en Neon dw y rol de carga ceiba_cargador
api/              Lambda de la API (un endpoint por archivo del mock) sobre Neon dw, ver api/README.md
scripts/          Restore de Neon, conversión de catálogos .xlsx, carga full, pipeline, lote de prueba regional, datos de ejemplo del tablero
docs/             Consultas de validación en Athena y contrato de la API (openapi.yaml)
web/              Tablero Next.js (desplegado en Vercel con Root Directory = web)
```

## Cómo reproducir
1. `cp .env.example .env` y completar los valores (el archivo `.env` nunca se sube a Git).
2. Restaurar la base: `./scripts/restore_neon.sh`
3. Infraestructura: primero se empaqueta la Lambda de la API (Terraform sube `infra/build/api_lambda.zip`):
   ```bash
   uv run --no-project python scripts/empaquetar_api.py
   set -a; source .env; set +a; terraform -chdir=infra init && terraform -chdir=infra apply
   ```
4. Rol de solo lectura y secreto: `./scripts/configurar_lector_neon.sh` (crea `ceiba_lector` en Neon y guarda su
   conexión en el secreto `ceiba/neon-oltp`; correrlo de nuevo rota la clave).
5. Carga full con Glue en AWS: `./scripts/carga_full.sh` (catálogos → `job_extract_neon` → `job_to_bronze` → crawlers).
   Para desarrollar sin gastar corridas de AWS, los mismos jobs corren en local con la imagen Docker oficial
   de Glue 5.0 (`public.ecr.aws/glue/aws-glue-libs:5`), leyendo de Neon y escribiendo directo en S3:
   ```bash
   scripts/glue_local.sh job_extract_neon
   scripts/glue_local.sh job_to_bronze
   scripts/glue_local.sh job_to_bronze --fuente drive --entidades divipola_geografia,festivos_colombia,metas_venta --lote catalogos_inicial
   ```
   Los catálogos se suben antes con `scripts/upload_catalogos.py`.
6. Lotes incrementales a landing, tal como llegan (sin convertirlos ni corregirlos):
   ```bash
   set -a; source .env; set +a
   export LAKEHOUSE_BUCKET=$(terraform -chdir=infra output -raw lakehouse_bucket)
   uv run --no-project --with boto3 python scripts/upload_lotes.py --lotes lote_01,lote_02 --simular   # muestra qué subiría
   uv run --no-project --with boto3 python scripts/upload_lotes.py --lotes lote_01,lote_02
   ```
   Cada archivo queda en `landing/<entidad>/fuente=<lote>/fecha_ingesta=AAAA-MM-DD/<archivo original>`, con las
   entidades de Neon: `facturas.csv` → `factura`, `detalle_factura.csv` → `detalle_factura`,
   `pagos_factura.csv` → `pago_factura`, `clientes.csv` / `clientes.jsonl` → `cliente`, y `ventas.jsonl` → `factura`
   (el detalle y los pagos vienen anidados en cada factura). Igual que los catálogos, landing solo agrega: si una
   partición ya existe, el script falla sin subir nada. Con `--lotes lote_01` se sube un solo lote; `FECHA_INGESTA`
   cambia la fecha de la partición. Los lotes no se versionan en Git.
7. Silver (job `job_to_silver`): tipa, estandariza, deduplica y hace upsert con Iceberg `MERGE INTO`.
   `--lotes` no tiene valor por defecto: se dice siempre qué lotes procesar (para un lote nuevo basta con pasarlo solo):
   ```bash
   aws glue start-job-run --job-name job_to_silver --arguments '{"--lotes":"full_inicial,catalogos_inicial,lote_01,lote_02"}'
   aws glue start-job-run --job-name job_to_silver --arguments '{"--lotes":"lote_03"}'   # solo un lote nuevo
   ```
   Volver a correrlo con los mismos lotes no cambia nada. Las tablas Iceberg se registran solas en `ceiba_silver`
   (no hace falta crawler) y cada corrida deja sus conteos en `ceiba_silver.control_calidad`.
8. Gold y Neon dw (segundo proyecto de Neon, `NEON_DW_URL` en `.env`):
   ```bash
   ./scripts/configurar_neon_dw.sh                    # una vez: esquema gold, rol ceiba_cargador y secreto ceiba/neon-dw
   aws glue start-job-run --job-name job_to_gold      # silver -> estrella en ceiba_gold (S3, Iceberg)
   aws glue start-job-run --job-name job_gold_to_neon # ceiba_gold -> Neon dw con INSERT ... ON CONFLICT
   ```
   `job_to_gold` falla si la venta o el número de facturas no cuadran con silver; `job_gold_to_neon` falla si
   una tabla de Neon no queda con las mismas filas que gold.
9. Validar en Athena: `docs/consultas_athena.sql`
10. API sobre Neon dw: rol de solo lectura `ceiba_api` y su secreto con `./scripts/configurar_api_neon_dw.sh`.
   La URL pública sale de `terraform -chdir=infra output -raw api_url` y el contrato está en `docs/openapi.yaml`.
   Código, pruebas, despliegue y comprobaciones de CORS y throttling en `api/README.md`.
11. Tablero en local: `cd web && npm ci && npm run dev`. Los datos de ejemplo de `web/public/data/mock/` se
   regeneran desde Neon con `scripts/generar_mock.py`.
   **Datos desde la API:** con `NEXT_PUBLIC_URL_API=<api_url>` (sin la ruta), los archivos que ya tienen endpoint
   (`ENDPOINTS_API` en `web/src/lib/datos/config.ts`; hoy `ventas_tienda_mes_canal` → `/ventas/tienda-mes-canal`;
   la API ya tiene un endpoint por cada archivo, ver `api/README.md`)
   se piden a la API y el resto sigue saliendo del mock. La API solo acepta por CORS a
   `https://ceiba-tablero.vercel.app`, así que la variable va **solo en el entorno Production de Vercel**; en local y
   en las vistas previas se deja sin definir y el tablero usa el mock. El último mes del filtro de periodo sale de las
   ventas cargadas, así que los lotes nuevos aparecen solos.
12. Al sustentar: `terraform -chdir=infra destroy`

## Orquestación con Step Functions
`pipeline_retail` lleva un lote de landing hasta Neon dw, a demanda (no por eventos). Lo crea el módulo de Terraform
`orchestration`, junto con la tabla de control `ceiba_etl_control` (DynamoDB, una fila por lote).

```
LeerControl ─ ¿ya EXITOSO? ─ sí → termina sin hacer nada
     │ no
RegistrarInicio (EN_PROCESO) → ¿full? ─ sí → ExtraerNeon
     │ no                                     │
CatalogarLanding (crawler, espera 30 s hasta READY)
→ ToBronze (un job por carga, de a 2) → CatalogarBronze → ToSilver → ToGold → LoadServing (Neon dw)
→ Registrar (EXITOSO)
```

- Cada job de Glue corre con `.sync`: Step Functions espera a que termine.
- Cada tarea se reintenta 2 veces (30 s y 60 s). Si sigue fallando, `RegistrarFalla` guarda en `ceiba_etl_control`
  el paso que falló (`paso_fallido`) y el error (`detalle_error`), y la ejecución termina en `Fail`.
- El rol de Step Functions solo puede correr esos 5 jobs, los 2 crawlers y leer y escribir esa tabla.

Correrlo:
```bash
scripts/correr_pipeline.sh lote_03               # sube el lote a landing y lo procesa
scripts/correr_pipeline.sh lote_03 --sin-subir   # ya está en landing (con FECHA_INGESTA de esa subida)
scripts/correr_pipeline.sh --full                # carga inicial: catálogos + Neon
```

Entrada de la ejecución (la arma el script; la fecha de ingesta se decide una sola vez y viaja a todos los jobs):
```json
{
  "lote": "lote_03",
  "fecha_ingesta": "2026-12-09",
  "full": false,
  "cargas_bronze": [{"fuente": "lote_03", "lote": "lote_03", "entidades": "factura,cliente"}],
  "lotes_silver": "catalogos_inicial,lote_03"
}
```
Silver procesa cada lote junto con `catalogos_inicial` (unos 2 minutos más): las metas se vuelven a revisar contra
las tiendas, y una tienda nueva del lote recupera las metas que antes se descartaron. lote_03 abre BOG025, que tiene
meta de $38.600.000 para septiembre de 2026; hasta ahora estaba en la cuarentena como `meta_de_tienda_inexistente`.

## Decisiones
- **Región `us-east-2`:** la cuenta AWS (plan gratuito con "Projects") solo permite crear recursos en esa región.
  Neon está en us-east-1 y se accede por TLS (`sslmode=require`).
- **Landing:** guarda el dato tal cual llega (CSV). Los `.xlsx` se convierten a CSV porque Glue no lee Excel;
  el original se conserva en `landing/_originales/`.
- **Bronze:** Parquet con las columnas de control `_origen`, `_fuente`, `_lote`, `_fecha_ingesta` y `_hash_registro`
  (SHA-256 de las columnas de negocio). Sin limpieza ni deduplicación. `job_to_bronze` escoge el lector por la extensión
  de los archivos de landing (`.csv` o `.jsonl`) y lee todo como texto. En `lote_02/ventas.jsonl`, `detalle` y `pagos`
  se guardan como texto JSON (`to_json`, conservando los `null`) y las columnas siguen en camelCase: silver las separa
  en filas y las pasa a snake_case. En los CSV, el separador (`,` o `;`) sale del encabezado y la codificación
  (UTF-8 o Latin-1) del contenido, porque lote_03 llega en CSV regional.
- **Conexión a Neon:** los jobs y el generador de datos de ejemplo usan el rol `ceiba_lector`, que solo puede
  hacer `SELECT` sobre el esquema `retail` (y además tiene `default_transaction_read_only = on`). Su conexión vive en
  Secrets Manager como JSON (`host`, `port`, `dbname`, `username`, `password`, `sslmode=require`) y se lee en
  ejecución. Terraform crea el secreto vacío y el valor lo carga `configurar_lector_neon.sh`, así la clave no queda
  en `terraform.tfstate`. La cadena con el rol dueño solo está en el `.env` local, para el restore y para crear el rol.
- **Nombres:** cada job de Glue empieza por `job_` y se llama igual en el repositorio y en AWS: el archivo
  `etl/glue_jobs/job_to_bronze.py` es el job `job_to_bronze`. El resto de recursos de AWS van con guiones, como es la
  convención de AWS (`ceiba-glue-etl-role`, `ceiba/neon-oltp`). Las bases y tablas del Glue Data Catalog y el rol
  de Postgres también van con guion bajo (`ceiba_bronze`, `detalle_factura`, `ceiba_lector`) porque Athena y
  Postgres obligan a poner entre comillas los identificadores con guion.
- **Landing y bronze solo agregan, nunca sobrescriben:** cada ingesta queda en su partición (`fecha_ingesta=` en
  landing, `lote=` en bronze). Si esa partición ya existe, los jobs y `upload_catalogos.py` fallan antes de escribir
  nada, con un mensaje claro. Para repetir una carga a propósito hay que borrar antes la partición en S3. El upsert
  (insertar o actualizar por llave) va en silver con Iceberg `MERGE INTO` y en Neon dw con `ON CONFLICT` (Avance 2).
- **Logs:** los jobs y scripts de Python usan `logging` (nivel, hora y nombre del job en cada línea) en lugar de `print`.
- **Jobs livianos:** cada job solo tiene su flujo (leer → transformar → escribir). Las funciones están en
  `etl/glue_jobs/comun/`, separadas por tema, con nombres que dicen lo que hacen (`convertir_texto_a_fecha`,
  `completar_codigo_dane_con_ceros`, `construir_dim_tienda`...). Terraform empaqueta esa carpeta en `comun.zip` y se
  la pasa a cada job con `--extra-py-files`. Pruebas: `uv run --no-project --with pytest pytest etl/tests`.
- **Nada quemado en los jobs:** bucket, bases del catálogo, esquemas de Neon, zona horaria, formatos de fecha y el
  documento del consumidor final llegan como parámetros (`default_arguments` de Terraform). Lo que es propio de cada corrida (`--fecha_ingesta`,
  `--lote`, `--lotes`, `--fuente`) no tiene valor por defecto: lo envía Step Functions o `carga_full.sh`, y un job
  lanzado sin esos parámetros falla al inicio. Ningún job calcula "hoy" por su cuenta.
- **Silver:** tablas Iceberg (formato v2) tipadas y con nombres en snake_case. Factura, detalle y pagos van
  particionados por `anio` / `mes` de la fecha de la factura en hora de Colombia; el resto sin partición. Cada tabla
  guarda `_lote`, `_fecha_ingesta`, `_hash_registro`, `_prioridad` (orden de llegada del lote) y `_hash_contenido`
  (SHA-256 de las columnas ya tipadas). El upsert es un `MERGE INTO` por llave de negocio que solo actualiza cuando
  la versión que llega es estrictamente más nueva, por eso repetir un lote no cambia nada.
- **Gold (modelo estrella):** tablas Iceberg en `ceiba_gold`, recalculadas completas desde silver en cada corrida
  (`createOrReplace` es atómico). Silver guarda la historia y el upsert; gold es una vista materializada de silver.
  - Hechos con grano declarado: `fact_venta_linea` (una fila por línea de factura **emitida**; las anuladas no son
    venta), `fact_pago` (una fila por pago de factura emitida) y `fact_meta_venta` (tienda × mes). Los dos primeros
    van particionados por `anio` / `mes` en hora de Colombia.
  - Dimensiones desnormalizadas: `dim_fecha` (generada, con festivos, día ISO y fin de semana), `dim_tienda` (zona,
    municipio, departamento, región, coordenadas propias y del casco urbano del municipio), `dim_producto` (categoría,
    categoría padre y marca), `dim_cliente`, `dim_canal` y `dim_medio_pago`. Para el tablero, además, `dim_festivo`
    (una fila por festivo, con su tipo) y `dim_horario_tienda` (horario vigente por tienda y día de la semana).
  - `dim_cliente` no tiene nombres, correo, celular ni fecha de nacimiento: el documento queda solo como SHA-256
    (`documento_hash`) y la edad como rango. Las facturas sin cliente apuntan a la fila "consumidor final".
  - Llaves sustitutas deterministas: los primeros 8 bytes del SHA-256 de la llave de negocio como `bigint`. La misma
    tienda, producto o factura tiene siempre la misma llave, así los lotes nuevos no la cambian.
  - `venta_total` es lo que paga el cliente (IVA incluido) y `venta_neta = venta_total - iva`, igual que el tablero.
- **Carga a Neon dw:** el job escribe por JDBC en una tabla de paso (esquema `carga`) y en una transacción hace
  `INSERT ... ON CONFLICT DO UPDATE ... WHERE ... IS DISTINCT FROM` (solo toca las filas que cambiaron) y borra los
  hechos que ya no están en gold (una factura anulada después deja de ser venta). Los hechos se cargan un mes a la
  vez, para que la tabla de paso nunca tenga más de un mes en el plan gratuito de Neon. Las dimensiones no se borran.
  Al final recalcula, en una transacción, las tablas preagregadas `gold.agg_*` que lee la API (ventas por tienda,
  mes y canal; por categoría; por marca; por día y hora; y pagos por medio), así cada endpoint responde en menos
  de un segundo en lugar de agrupar los hechos en cada consulta.
  Roles en Neon dw: el dueño crea el esquema (`etl/sql/neon_dw_esquema.sql`), `ceiba_cargador` solo lee y escribe
  filas de gold, y `ceiba_api` solo lee gold. Cada uno tiene su secreto (`ceiba/neon-dw`, `ceiba/neon-dw-api`).

### Duplicidad en silver: llave, criterio y cuarentena
Silver no borra duplicados "a ojo": cada entidad declara con qué **llave de negocio** se valida la duplicidad
(`llave_duplicidad` en `etl/glue_jobs/comun/entidades_silver.py`). Dos filas con la misma llave son duplicadas y
solo una queda en silver.

| Entidad | Llave de duplicidad | Versión que gana |
|---|---|---|
| factura | `cod_tienda, prefijo, numero` | `updated_at` más reciente. Así una factura anulada después (`E` → `A`) reemplaza a la emitida |
| detalle_factura | `cod_tienda, prefijo, numero, linea` | la línea del lote de la versión ganadora de su factura |
| pago_factura | `cod_tienda, prefijo, numero, secuencia` | igual que el detalle |
| cliente | `tipo_documento, numero_documento` | `updated_at` más reciente |
| tienda | `cod_tienda` | `updated_at` más reciente |
| metas_venta | `cod_tienda, anio, mes` | el lote más nuevo |
| festivos_colombia | `fecha, nombre` (el 30-jun-2025 caen dos festivos) | el lote más nuevo |
| divipola_geografia | `cod_municipio_dane` | el lote más nuevo |
| producto, marca, categoría, canal, medio de pago, zona | su código (`sku`, `cod_marca`...) | el lote más nuevo |
| precio_producto | `sku, cod_zona, vigente_desde` | el lote más nuevo |
| horario_tienda | `cod_tienda, dia_semana, vigente_desde` | el lote más nuevo |
| caja | `cod_tienda, num_caja` | el lote más nuevo |

Criterio cuando hay varias filas con la misma llave (`etl/glue_jobs/comun/deduplicacion.py`): gana la versión más
nueva; si empatan, la que llegó primero (es un duplicado, no un cambio); si siguen empatadas, la de menor
`_hash_registro`, para que el resultado no dependa del orden de lectura.

**Ninguna fila se pierde:** la que no entra a silver queda en la cuarentena `ceiba_silver.registros_descartados`
con la entidad, el motivo, la llave y el registro (ya tipado) en JSON, el lote y la fecha de ingesta:

| Motivo | Cuándo |
|---|---|
| `llave_nula` | le falta una columna de la llave: no se puede validar su duplicidad |
| `duplicado_exacto` | misma llave e idéntica a la ganadora en bronze (mismo `_hash_registro`) |
| `duplicado_mismo_contenido` | misma llave y mismo contenido ya tipado, escrito distinto (`122920.0` vs `122920.00`, `-05` vs UTC) |
| `version_anterior_misma_llave` | misma llave con otros datos y una versión más vieja |
| `no_es_mas_nueva_que_silver` | silver ya tiene esa llave con una versión igual o más nueva |
| `linea_sin_factura` | detalle o pago cuya factura no está en silver |
| `linea_de_otra_version_de_la_factura` | detalle o pago de otro lote que el de la versión ganadora (lote_01 manda algunas anulaciones solo con el encabezado; ahí se conservan las líneas del dump) |
| `meta_vacia` | celda vacía del Excel: esa tienda no tiene meta ese mes (no es una meta en cero) |
| `meta_de_tienda_inexistente` | meta de una tienda que no existe (BOG025) |

Por entidad, bronze = filas que entran o ya estaban en silver + descartadas (consulta en `docs/consultas_athena.sql`).

### Otras reglas de calidad de silver
| Caso | Regla |
|---|---|
| Fechas | Cada fuente trae un formato (`2025-06-08 21:36:53Z`, `2026-07-12 17:04:06-05`, `2026-08-19T16:34:26Z`, `01/09/2026 20:21:25`): todas pasan a `timestamp` (instante en UTC). Las que no traen zona (lote_03) se leen en hora de Colombia. `anio` y `mes` se calculan en hora de Colombia |
| Código DANE | Ceros a la izquierda hasta 5 dígitos (`5001` → `05001`); el departamento a 2. Pasa en DIVIPOLA, tiendas y clientes (209 clientes del dump, 6 de lote_01 y 4 de lote_02) |
| Campos vacíos | La cadena vacía pasa a `NULL`. Factura sin cliente = consumidor final (`es_consumidor_final`); sin CUFE = contingencia (`en_contingencia`) |
| Tiendas sin coordenadas | Se usan las del municipio en DIVIPOLA y se marca `coordenadas_imputadas` (6 tiendas, entre ellas LOR001) |
| Metas | El Excel trae un mes por columna: pasa a una fila por tienda y mes |
| lote_03 (CSV regional) | Ver la sección siguiente |

### Lote 3 en CSV regional
lote_03 (septiembre) no llega como los anteriores. Landing lo guarda tal cual y bronze lo pasa a Parquet como texto;
silver lo deja igual a las demás fuentes:

| En lote_03 | En silver | Dónde |
|---|---|---|
| Separador `;`, clientes y tiendas en Latin-1 | Se detecta al leer; bronze queda en UTF-8 | `job_to_bronze`, `comun/formato_csv.py` |
| Encabezados en mayúsculas y con otros nombres (`NRO_FACTURA`, `VR_TOTAL`, `FECHA_MODIFICACION`) | `numero`, `total`, `updated_at`... | `COLUMNAS_CON_OTRO_NOMBRE` en `comun/entidades_silver.py` |
| Fecha y hora de la factura en dos columnas (`01/09/2026`, `20:16:55`) | `fecha_hora`, leída en hora de Colombia | `pasar_columnas_a_los_nombres_de_silver` |
| Coma decimal (`1700,00`, cantidad `1,000`) y punto de miles (`1.234,50`) | `decimal` | `pasar_numero_regional_a_punto_decimal` |
| Estado `EMITIDA` / `ANULADA` | `E` / `A` | `ESTADOS_FACTURA_ESCRITOS_COMPLETOS` |
| Venta sin cliente como `CC 222222222222` (documento genérico de la DIAN) | Sin cliente (`NULL`), como en Neon y lote_01 | `--documento_consumidor_final` |
| `NOVEDADES_TIENDAS`, `_HORARIOS`, `_CAJAS` | `tienda`, `horario_tienda`, `caja` (BOG025 abre, NEI002 cierra) | `scripts/upload_lotes.py` |

Probado en local con los archivos reales (`etl/tests/test_formato_regional_spark.py` y una validación de los 7
archivos): ningún valor queda sin convertir y las facturas emitidas cuadran con su detalle y sus pagos
($5.838.385.514,53). Para ensayar el pipeline sin gastar el lote real, `scripts/generar_lote_regional.py` escribe
lote_01 en el formato de lote_03 (`lote_prueba_regional`): tipado, queda idéntico a lote_01.

### Conteos bronze → silver (corrida completa del 1-dic-2026, `ceiba_silver.control_calidad`)
| Entidad | Bronze | Duplicado exacto | Duplicado con otro formato | Versión vieja | De otra versión de la factura | Silver |
|---|---:|---:|---:|---:|---:|---:|
| factura | 728.875 | 317 | 639 | 198 | — | 727.721 |
| detalle_factura | 2.662.441 | 2.701 | 0 | 0 | 1.504 | 2.658.236 |
| pago_factura | 756.721 | 788 | 0 | 0 | 427 | 755.506 |
| cliente | 125.261 | 0 | 0 | 2.894 | — | 122.367 |
| metas_venta | 3.624 (151 tiendas × 24 meses) | 0 | 0 | 0 | — | 3.508 (1 de BOG025 y 115 vacías) |

El resto de maestros y catálogos pasa sin cambios (festivos 72, DIVIPOLA 62, tienda 150, producto 3.465, etc.).
En todas las entidades, bronze − descartadas = filas escritas en silver (consulta de cuadre en `docs/consultas_athena.sql`).

Facturas por lote (en silver, `_lote` es el lote de la versión que ganó):

| Lote | Bronze | Silver | Anuladas en silver |
|---|---:|---:|---:|
| full_inicial (dump de Neon) | 648.246 | 648.048 | 6.528 |
| lote_01 (julio, CSV) | 40.419 | 39.940 | 510 |
| lote_02 (agosto, JSON Lines) | 40.210 | 39.733 | 475 |

Del dump faltan 198 facturas en silver: son las que un lote reemplazó por su versión anulada (`updated_at` posterior).
Comprobaciones: ninguna llave repetida en silver, y en las 727.721 facturas el total cuadra con la suma de su detalle
y de sus pagos. De las 641.718 facturas emitidas del dump, 198 llegaron anuladas en los lotes (quedan 641.520).

### Conteos silver → gold → Neon dw (corrida del 1-dic-2026)
| Tabla | Gold (S3) | Neon dw | Origen en silver |
|---|---:|---:|---|
| fact_venta_linea | 2.630.521 | 2.630.521 | líneas de las 720.208 facturas emitidas (quedan fuera las 7.513 anuladas) |
| fact_pago | 747.710 | 747.710 | pagos de facturas emitidas |
| fact_meta_venta | 3.508 | 3.508 | metas_venta |
| dim_cliente | 122.368 | 122.368 | 122.367 clientes + consumidor final |
| dim_producto | 3.465 | 3.465 | producto |
| dim_tienda | 150 | 150 | tienda |
| dim_fecha | 1.461 | 1.461 | 2024-01-01 a 2027-12-31 |
| dim_medio_pago / dim_canal | 7 / 4 | 7 / 4 | catálogos |

Cuadre: venta total de gold = venta de las facturas emitidas en silver = suma de los pagos = $109.992.260.304,71.
Ningún hecho sin dimensión. Las llaves de Spark coinciden con las de Python (`int.from_bytes(sha256[:8])`).
Volver a correr `job_gold_to_neon` no escribe ni borra nada. Neon dw ocupa 583 MB, casi todo `fact_venta_linea`.

## Estado (Avance 1)
- [x] Base restaurada en Neon (623 MB, conteos idénticos al LEEME del docente)
- [x] Terraform aplicado: storage, security, catalog (bases, crawlers y workgroup de Athena), etl y observability
- [x] Carga full a landing y bronze con los jobs de Glue en AWS (Glue 5.0, G.1X, 2 workers) y tablas
  registradas por los crawlers
- [x] Prototipo del tablero con datos de ejemplo: https://ceiba-tablero.vercel.app

**Bloqueo de Glue (27–30 nov):** la cuenta nueva devolvía `AccessDeniedException: Account ... is denied access`
al crear jobs y crawlers, aunque el usuario es administrador. AWS Support lo habilitó el 30-nov. Mientras tanto
la carga se hizo con los mismos jobs en la imagen Docker de Glue (`scripts/glue_local.sh`); luego se repitió en
AWS sobre las mismas particiones y los conteos no cambiaron.

### Conteos por capa (carga full, validados en Athena el 30-nov-2026)
| Entidad | Neon | Landing (CSV) | Bronze (Parquet) |
|---|---:|---:|---:|
| factura | 648.246 | 648.246 | 648.246 |
| detalle_factura | 2.360.406 | 2.360.406 | 2.360.406 |
| pago_factura | 673.044 | 673.044 | 673.044 |
| cliente | 120.011 | 120.011 | 120.011 |
| precio_producto | 64.008 | 64.008 | 64.008 |
| producto | 3.465 | 3.465 | 3.465 |
| caja | 1.309 | 1.309 | 1.309 |
| horario_tienda | 1.246 | 1.246 | 1.246 |
| marca | 400 | 400 | 400 |
| tienda | 150 | 150 | 150 |
| categoria | 58 | 58 | 58 |
| zona_comercial | 8 | 8 | 8 |
| medio_pago | 7 | 7 | 7 |
| canal_venta | 4 | 4 | 4 |

| Catálogo (Drive) | Filas en el .xlsx | Landing (CSV) | Bronze (Parquet) |
|---|---:|---:|---:|
| divipola_geografia | 62 | 62 | 62 |
| festivos_colombia | 72 | 72 | 72 |
| metas_venta | 151 | 151 | 151 |

Bronze guarda todo como texto y agrega `_origen`, `_fuente`, `_lote`, `_fecha_ingesta` y `_hash_registro`
(sin nulos). Layout en S3: `landing/<entidad>/fuente=<f>/fecha_ingesta=AAAA-MM-DD/` y
`bronze/<entidad>/fuente=<f>/lote=<lote>/`.

### Hallazgos en los datos
- **Venta muy concentrada:** un solo producto, la *Plancha Finoprado Plus* (SKU 1522370, ~$230.000 la unidad),
  aparece en 208.011 líneas de factura y suma el **64 %** de toda la venta. Por eso la categoría
  "Pequeños electrodomésticos" es el 74,5 % de la venta neta y la marca Finoprado Plus el 65,8 %. El total de las
  líneas cuadra con el de las facturas: viene así en la base del docente.
- **Ninguna tienda alcanza su meta:** comparando la venta neta (sin IVA) con `metas_venta`, el cumplimiento de
  cada tienda va de 79,2 % a 82,2 % (80,5 % global). Con la venta con IVA quedaría entre 92,8 % y 96,2 %. El
  tablero usa venta neta, igual que el resto de indicadores.
- **Calidad de catálogos:** `metas_venta` trae la tienda BOG025, que no existe en Neon; DIVIPOLA trae el código
  DANE sin el cero inicial (5001); la tienda LOR001 (Lorica) no tiene coordenadas. Se corrigen en silver.
