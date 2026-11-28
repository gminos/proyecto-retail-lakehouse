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
docs/             Consultas de validación y evidencias
web/              Tablero (en construcción)
```

## Cómo reproducir
1. `cp .env.example .env` y completar los valores (el archivo `.env` nunca se sube a Git).
2. Restaurar la base: `./scripts/restore_neon.sh`
3. Infraestructura: `set -a; source .env; set +a; terraform -chdir=infra init && terraform -chdir=infra apply`
4. Carga full: `./scripts/carga_full.sh`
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
- [x] Base restaurada en Neon (conteos en `docs/evidencias/conteos_neon.txt`)
- [~] Terraform aplicado (falta Glue: la cuenta tiene AWS Glue bloqueado, caso abierto con AWS Support)
- [ ] Carga a landing y bronze
- [ ] Prototipo del tablero
