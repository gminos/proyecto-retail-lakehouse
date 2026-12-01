# Lakehouse retail Ceiba en AWS

Proyecto final del módulo de Programación Distribuida: sistema de datos de punta a punta para Ceiba,
una cadena ficticia de 150 tiendas en 62 municipios de Colombia.

**Arquitectura:** Neon (OLTP) y Drive → S3 (`landing` → `bronze` → `silver` → `gold`) con AWS Glue (PySpark) →
Neon (modelo estrella) → API Gateway + Lambda → tablero web (Next.js en Vercel).
Orquestación con Step Functions e infraestructura con Terraform.

**Tablero:** https://ceiba-tablero.vercel.app (prototipo del Avance 1 con datos de ejemplo).

## Estructura
```
infra/            Terraform (módulos storage, security, catalog, etl, observability)
etl/glue_jobs/    Jobs PySpark de Glue (extract_neon, to_bronze)
api/              Lambda de la API (GET /ventas/tienda-mes-canal) sobre Neon dw, ver api/README.md
scripts/          Restore de Neon, conversión de catálogos .xlsx, carga full, datos de ejemplo del tablero
docs/             Consultas de validación en Athena
web/              Tablero Next.js (desplegado en Vercel con Root Directory = web)
```

## Cómo reproducir
1. `cp .env.example .env` y completar los valores (el archivo `.env` nunca se sube a Git).
2. Restaurar la base: `./scripts/restore_neon.sh`
3. Infraestructura: `set -a; source .env; set +a; terraform -chdir=infra init && terraform -chdir=infra apply`
4. Rol de solo lectura y secreto: `./scripts/configurar_lector_neon.sh` (crea `ceiba_lector` en Neon y guarda su
   conexión en el secreto `ceiba/neon-oltp`; correrlo de nuevo rota la clave).
5. Carga full con Glue en AWS: `./scripts/carga_full.sh` (catálogos → `ceiba-extract-neon` → `ceiba-to-bronze` → crawlers).
   Para desarrollar sin gastar corridas de AWS, los mismos jobs corren en local con la imagen Docker oficial
   de Glue 5.0 (`public.ecr.aws/glue/aws-glue-libs:5`), leyendo de Neon y escribiendo directo en S3:
   ```bash
   scripts/glue_local.sh extract_neon
   scripts/glue_local.sh to_bronze
   scripts/glue_local.sh to_bronze --fuente drive --entidades divipola_geografia,festivos_colombia,metas_venta --lote catalogos_inicial
   ```
   Los catálogos se suben antes con `scripts/upload_catalogos.py`.
6. Lotes incrementales a landing, tal como llegan (sin convertirlos ni corregirlos):
   ```bash
   set -a; source .env; set +a
   export LAKEHOUSE_BUCKET=$(terraform -chdir=infra output -raw lakehouse_bucket)
   uv run --no-project --with boto3 python scripts/upload_lotes.py --simular   # muestra qué subiría
   uv run --no-project --with boto3 python scripts/upload_lotes.py             # lote_01 y lote_02
   ```
   Cada archivo queda en `landing/<entidad>/fuente=<lote>/fecha_ingesta=AAAA-MM-DD/<archivo original>`, con las
   entidades de Neon: `facturas.csv` → `factura`, `detalle_factura.csv` → `detalle_factura`,
   `pagos_factura.csv` → `pago_factura`, `clientes.csv` / `clientes.jsonl` → `cliente`, y `ventas.jsonl` → `factura`
   (el detalle y los pagos vienen anidados en cada factura). Igual que los catálogos, landing solo agrega: si una
   partición ya existe, el script falla sin subir nada. Con `--lotes lote_01` se sube un solo lote; `FECHA_INGESTA`
   cambia la fecha de la partición. Los lotes no se versionan en Git.
7. Validar en Athena: `docs/consultas_athena.sql`
8. API sobre Neon dw: rol de solo lectura `ceiba_api` y su secreto con `./scripts/configurar_api_neon_dw.sh`.
   Código, pruebas y empaquetado de la Lambda en `api/README.md`.
9. Tablero en local: `cd web && npm ci && npm run dev`. Los datos de ejemplo de `web/public/data/mock/` se
   regeneran desde Neon con `scripts/generar_mock.py`.
10. Al sustentar: `terraform -chdir=infra destroy`

## Decisiones
- **Región `us-east-2`:** la cuenta AWS (plan gratuito con "Projects") solo permite crear recursos en esa región.
  Neon está en us-east-1 y se accede por TLS (`sslmode=require`).
- **Landing:** guarda el dato tal cual llega (CSV). Los `.xlsx` se convierten a CSV porque Glue no lee Excel;
  el original se conserva en `landing/_originales/`.
- **Bronze:** Parquet con las columnas de control `_origen`, `_fuente`, `_lote`, `_fecha_ingesta` y `_hash_registro`
  (SHA-256 de las columnas de negocio). Sin limpieza ni deduplicación. `to_bronze` escoge el lector por la extensión
  de los archivos de landing (`.csv` o `.jsonl`) y lee todo como texto. En `lote_02/ventas.jsonl`, `detalle` y `pagos`
  se guardan como texto JSON (`to_json`, conservando los `null`) y las columnas siguen en camelCase: silver las separa
  en filas y las pasa a snake_case.
- **Conexión a Neon:** los jobs y el generador de datos de ejemplo usan el rol `ceiba_lector`, que solo puede
  hacer `SELECT` sobre el esquema `retail` (y además tiene `default_transaction_read_only = on`). Su conexión vive en
  Secrets Manager como JSON (`host`, `port`, `dbname`, `username`, `password`, `sslmode=require`) y se lee en
  ejecución. Terraform crea el secreto vacío y el valor lo carga `configurar_lector_neon.sh`, así la clave no queda
  en `terraform.tfstate`. La cadena con el rol dueño solo está en el `.env` local, para el restore y para crear el rol.
- **Nombres:** los recursos de AWS van con guiones, como es la convención de AWS (`ceiba-extract-neon`,
  `ceiba-to-bronze`, `ceiba/neon-oltp`). Los archivos del repositorio siguen la convención de Python con guion bajo
  (`extract_neon.py`). Las bases y tablas del Glue Data Catalog y el rol de Postgres también van con guion bajo
  (`ceiba_bronze`, `detalle_factura`, `ceiba_lector`) porque Athena y Postgres obligan a poner entre comillas los
  identificadores con guion.
- **Landing y bronze solo agregan, nunca sobrescriben:** cada ingesta queda en su partición (`fecha_ingesta=` en
  landing, `lote=` en bronze). Si esa partición ya existe, los jobs y `upload_catalogos.py` fallan antes de escribir
  nada, con un mensaje claro. Para repetir una carga a propósito hay que borrar antes la partición en S3. El upsert
  (insertar o actualizar por llave) va en silver con Iceberg `MERGE INTO` y en Neon dw con `ON CONFLICT` (Avance 2).
- **Logs:** los jobs y scripts de Python usan `logging` (nivel, hora y nombre del job en cada línea) en lugar de `print`.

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
