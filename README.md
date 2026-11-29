# Lakehouse retail Ceiba en AWS

Proyecto final del módulo de Programación Distribuida: sistema de datos de punta a punta para Ceiba,
una cadena ficticia de 150 tiendas en 62 municipios de Colombia.

**Arquitectura:** Neon (OLTP) y Drive → S3 (`landing` → `bronze` → `silver` → `gold`) con AWS Glue (PySpark) →
Neon (modelo estrella) → API Gateway + Lambda → tablero web (Next.js en Vercel).
Orquestación con Step Functions e infraestructura con Terraform.

## Estructura
```
infra/            Terraform (módulos storage, security, catalog, etl, observability)
etl/glue_jobs/    Jobs PySpark de Glue (extract_neon, to_bronze)
scripts/          Restore de Neon, conversión de catálogos .xlsx, carga full
docs/             Consultas de validación en Athena
web/              Tablero (en construcción)
```

## Cómo reproducir
1. `cp .env.example .env` y completar los valores (el archivo `.env` nunca se sube a Git).
2. Restaurar la base: `./scripts/restore_neon.sh`
3. Infraestructura: `set -a; source .env; set +a; terraform -chdir=infra init && terraform -chdir=infra apply`
4. Carga full: `./scripts/carga_full.sh` (con Glue en AWS).
   Mientras Glue esté bloqueado, los mismos jobs corren en local con la imagen Docker oficial de Glue 5.0
   (`public.ecr.aws/glue/aws-glue-libs:5`), leyendo de Neon y escribiendo directo en S3:
   ```bash
   scripts/glue_local.sh extract_neon
   scripts/glue_local.sh to_bronze
   scripts/glue_local.sh to_bronze --fuente drive --entidades divipola_geografia,festivos_colombia,metas_venta --lote catalogos_inicial
   ```
   Los catálogos se suben antes con `scripts/upload_catalogos.py`.
5. Validar en Athena: `docs/consultas_athena.sql`
6. Al sustentar: `terraform -chdir=infra destroy`

## Decisiones
- **Región `us-east-2`:** la cuenta AWS (plan gratuito con "Projects") solo permite crear recursos en esa región.
  Neon está en us-east-1 y se accede por TLS (`sslmode=require`).
- **Landing:** guarda el dato tal cual llega (CSV). Los `.xlsx` se convierten a CSV porque Glue no lee Excel;
  el original se conserva en `landing/_originales/`.
- **Bronze:** Parquet con las columnas de control `_origen`, `_fuente`, `_lote`, `_fecha_ingesta` y `_hash_registro`
  (SHA-256 de las columnas de negocio). Sin limpieza ni deduplicación.

## Estado (Avance 1)
- [x] Base restaurada en Neon (623 MB, conteos idénticos al LEEME del docente)
- [~] Terraform aplicado: storage, security, catalog, observability y scripts de ETL. Faltan los jobs y crawlers
  de Glue: la cuenta tiene AWS Glue bloqueado (`AccessDeniedException: Account ... is denied access`),
  caso abierto con AWS Support
- [x] Carga full a landing y bronze, con los jobs de Glue en Docker local (ver "Cómo reproducir")
- [ ] Prototipo del tablero

### Conteos por capa (carga full, 29-nov-2026)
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
