# Plan del Avance 2 · Lakehouse retail Ceiba

**Entrega:** 2 de diciembre de 2026
**Qué pide:** silver con deduplicación de los lotes 1 y 2, gold en estrella y al menos un endpoint de la API.
**Repositorio:** https://github.com/gminos/proyecto-retail-lakehouse

Este documento da contexto. El trabajo concreto de cada persona está en los issues del milestone "Avance 2".

## 1. Dónde estamos (Avance 1, aprobado)

- Base transaccional restaurada en Neon (`retail-oltp`, 14 tablas, conteos iguales al LEEME).
- Terraform en `infra/` (us-east-2) con los módulos storage, security, catalog, etl y observability.
- Carga full a **landing** (CSV) y **bronze** (Parquet + columnas de control `_origen`, `_fuente`, `_lote`,
  `_fecha_ingesta`, `_hash_registro`) con los jobs de Glue `job_extract_neon` y `job_to_bronze`.
- Tablero en https://ceiba-tablero.vercel.app con datos de ejemplo (`web/public/data/mock/`).

Correcciones del docente ya aplicadas, que hay que respetar en todo lo nuevo:

- usar `logging`, nunca `print`;
- los jobs de Glue empiezan por `job_` y se llaman igual en el repositorio y en AWS (`job_to_silver.py` → `job_to_silver`);
  el resto de recursos de AWS van con guiones;
- variables con nombres descriptivos (nada de `df`, `n`, `out`);
- conexión a Neon con un rol de solo lectura y credenciales en Secrets Manager (JSON), nunca en el código ni en el tfstate;
- **landing y bronze solo agregan**: nunca se sobrescribe una partición. El upsert (insertar o actualizar por llave)
  va en silver (Iceberg `MERGE INTO`) y en Neon dw (`INSERT ... ON CONFLICT DO UPDATE`).

## 2. Qué traen los lotes 1 y 2

| | lote_01 (julio, CSV) | lote_02 (agosto, JSON Lines) |
|---|---|---|
| Archivos | `facturas.csv`, `detalle_factura.csv`, `pagos_factura.csv`, `clientes.csv` | `ventas.jsonl`, `clientes.jsonl` |
| Facturas | 40.419 | 40.210 |
| Duplicados exactos dentro del lote | 161 | 156, más 4 llaves repetidas con valores distintos |
| Facturas de otros meses | ~600 (2025 a jun-2026) | ~800 (incluye 197 de julio y 210 de septiembre) |
| Anuladas (`estado = A`) | 513 | 479 |
| Formato | snake_case, fechas en hora de Colombia (`-05`) | camelCase, fechas en UTC (`Z`), `detalle` y `pagos` **anidados** dentro de cada factura |
| Clientes con código DANE de 4 dígitos | 6 | 4 |

Las facturas de meses anteriores son las del dump que reaparecen o las que se anularon después. Según el enunciado,
a la venta del tablero solo deben sumarse los registros nuevos.

Problemas de los catálogos ya conocidos: `metas_venta` trae la tienda BOG025, que no existe en Neon; DIVIPOLA trae
el código DANE sin el cero inicial (5001); la tienda LOR001 no tiene coordenadas.

## 3. Plan, en orden de dependencia

### Paso 1 · Lotes a landing y bronze

- Un script, parecido a `scripts/upload_catalogos.py`, que suba los lotes **sin modificarlos** a
  `landing/<entidad>/fuente=lote_01/fecha_ingesta=AAAA-MM-DD/`.
- Ajustar `etl/glue_jobs/job_to_bronze.py` para que también lea JSON Lines. En `ventas.jsonl`, los campos `detalle` y
  `pagos` se guardan como texto JSON (`to_json`), así `_hash_registro` sigue funcionando. Silver los separa en filas.
- Bronze sigue sin limpiar ni deduplicar.

### Paso 2 · Silver con deduplicación (lo central del avance)

- Tablas Iceberg (Glue 5.0 las trae con `--datalake-formats iceberg`) particionadas por `anio` / `mes`.
- Se cargan con `MERGE INTO` por llave de negocio: la carga full y cada lote insertan lo nuevo y actualizan lo que cambió.
- Reglas, que también se documentan en el README:

| Caso | Regla |
|---|---|
| Duplicado exacto | Se descarta por `_hash_registro` |
| Misma llave, valores distintos | Gana el `updated_at` más reciente. Si empatan, se conserva la versión que llegó primero (es un duplicado, no un cambio). Así, una anulación posterior reemplaza a la factura emitida. Reglas finales en el README |
| Nombres de columnas | Todo a snake_case (`codTienda` → `cod_tienda`) |
| Fechas | Se convierten a `timestamp` con zona horaria. Para agrupar se usa la hora de Colombia |
| Código DANE | `lpad(codigo, 5, '0')` y cruce con DIVIPOLA |
| Cliente vacío | Consumidor final |
| BOG025, LOR001 | Regla escrita (se excluye la meta / se usan las coordenadas del municipio) |

- Llaves de negocio: factura = `cod_tienda + prefijo + numero`; detalle = factura + `linea`;
  pago = factura + `secuencia`; cliente = `tipo_documento + numero_documento`.
- Validar en Athena que los conteos cuadran: bronze → silver, más cuántas filas quitó cada regla.

### Paso 3 · Gold en estrella y carga a Neon dw

- **Tabla de hechos:** `fact_venta_linea`, grano declarado de una fila por línea de factura.
  Opcionales: `fact_pago` (una fila por pago) y `fact_meta` (tienda × mes).
- **Dimensiones desnormalizadas:**
  - `dim_fecha`, generada por nosotros e incluyendo los festivos;
  - `dim_tienda`, con zona, municipio, departamento, región y coordenadas;
  - `dim_producto`, con categoría y marca;
  - `dim_canal`, `dim_medio_pago`;
  - `dim_cliente`, con el documento **anonimizado con hash**, como exige el enunciado.
- **Llaves sustitutas:** deterministas (hash de la llave de negocio), para que los lotes incrementales no las cambien.
- Gold en S3 particionado por `anio` / `mes`, en Parquet.
- **Carga a Neon dw**, que es un segundo proyecto de Neon: JDBC a una tabla temporal y luego
  `INSERT ... ON CONFLICT DO UPDATE`. Ojo con el límite de tamaño del plan gratuito.

### Paso 4 · API (al menos un endpoint)

- Lambda en Python detrás de API Gateway (HTTP API).
- Rol de **solo lectura** en Neon dw, credenciales en Secrets Manager, `sslmode=require`.
- CORS solo para `https://ceiba-tablero.vercel.app`, throttling en API Gateway y `aws_lambda_permission`
  explícito (solo API Gateway puede invocar la Lambda).
- Primer endpoint propuesto: `GET /ventas/tienda-mes-canal`, que devuelve **la misma forma** que
  `web/public/data/mock/ventas_tienda_mes_canal.json`. Así, en el front basta con cambiar `NEXT_PUBLIC_URL_DATOS`.
- Documentado en OpenAPI (`docs/openapi.yaml`).

### Paso 5 · Terraform

- `catalog`: catalogar silver y gold.
- `etl`: jobs nuevos `job_to_silver` y `job_to_gold` (Glue 5.0, G.1X, **2 workers**).
- Módulo nuevo `api`: Lambda, API Gateway, permisos y secreto de Neon dw.

### Después de la entrega

Step Functions para orquestar todo a demanda. La tarjeta del Avance 2 no lo pide, pero el plan del PDF lo pone en la
semana 2 y hace falta para procesar el lote 3 en vivo en la sustentación.

## 4. Reparto

| Persona | Trabajo | Issues | Puede empezar ya |
|---|---|---|---|
| gminos | Silver y gold (pasos 2 y 3), Terraform de los jobs | #28, #29, #30, #31 | Sí |
| Fabiano (DL-VI) | Lambda, OpenAPI y módulo `api` de Terraform (paso 4) | #32, #33 | Sí, contra un esquema provisional de Neon dw |
| Luis (LuisVanegas2) | Lotes a landing y bronze (paso 1), conectar el front al endpoint | #26, #27, #34 | Sí |

Dependencias: #26 → #27 → #28 → (#29, #30) · #32 → #33 → #34.

La rúbrica exige que **cada integrante tenga sus propios commits**: cada uno trabaja en su rama y abre su PR.

## 5. Reglas de trabajo

- Desarrollar los jobs de Glue en local con `scripts/glue_local.sh` (imagen Docker de Glue 5.0) y correrlos en AWS
  solo cuando funcionen. El presupuesto total es de 20 USD.
- Jobs con 2 workers G.1X, nunca los 10 por defecto.
- Ningún secreto en Git: todo va en `.env` (local) o en Secrets Manager.
- Cada issue se cierra con un PR a `main`.
