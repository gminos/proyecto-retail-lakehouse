#!/usr/bin/env bash
# Crea (o rota) el rol de solo lectura ceiba_lector en el Neon OLTP y guarda su conexión
# en Secrets Manager como JSON. Es la conexión que usan el job de Glue job_extract_neon y generar_mock.py.
#
#   - La clave se genera aquí, no se escribe en disco ni en la línea de comandos y no pasa
#     por Terraform (así no queda en terraform.tfstate).
#   - Correrlo de nuevo rota la clave: el rol queda igual y el secreto se actualiza.
#   - Necesita NEON_OLTP_URL (rol dueño, solo para administrar) en .env y el secreto ya creado
#     por terraform apply.
#
# Uso: ./scripts/configurar_lector_neon.sh
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source .env; set +a

ROL=ceiba_lector
SECRETO=$(terraform -chdir=infra output -raw neon_secret_name)
NEON_LECTOR_PASSWORD=$(openssl rand -hex 24)
export NEON_LECTOR_PASSWORD

echo ">> Rol $ROL en Neon (solo SELECT sobre el esquema retail)"
psql "$NEON_OLTP_URL" -q <<SQL
\set ON_ERROR_STOP on
\set pw '$NEON_LECTOR_PASSWORD'
SELECT 'CREATE ROLE $ROL LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '$ROL') \gexec
ALTER ROLE $ROL WITH LOGIN PASSWORD :'pw';
-- Toda transacción del rol es de solo lectura, aunque alguien le dé más permisos por error
ALTER ROLE $ROL SET default_transaction_read_only = on;
SELECT format('GRANT CONNECT ON DATABASE %I TO $ROL', current_database()) \gexec
GRANT USAGE ON SCHEMA retail TO $ROL;
GRANT SELECT ON ALL TABLES IN SCHEMA retail TO $ROL;
ALTER DEFAULT PRIVILEGES IN SCHEMA retail GRANT SELECT ON TABLES TO $ROL;
SQL

echo ">> Conexión en Secrets Manager: $SECRETO"
# La clave llega por variable de entorno (no aparece en ps ni en el historial).
SECRETO=$SECRETO ROL=$ROL uv run -q --no-project --with boto3 python - <<'PY'
import json, os
from urllib.parse import urlparse
import boto3

u = urlparse(os.environ["NEON_OLTP_URL"])
conexion = {
    "engine": "postgres",
    "host": u.hostname,
    "port": u.port or 5432,
    "dbname": u.path.lstrip("/"),
    "username": os.environ["ROL"],
    "password": os.environ["NEON_LECTOR_PASSWORD"],
    "sslmode": "require",
}
boto3.client("secretsmanager").put_secret_value(
    SecretId=os.environ["SECRETO"], SecretString=json.dumps(conexion)
)
print(f"   {conexion['username']}@{conexion['host']}/{conexion['dbname']} (sslmode=require)")
PY

echo ">> Prueba: el rol lee pero no puede escribir"
SECRETO=$SECRETO uv run -q --no-project --with boto3 --with "psycopg[binary]" python - <<'PY'
import json, os
import boto3, psycopg

c = json.loads(boto3.client("secretsmanager").get_secret_value(SecretId=os.environ["SECRETO"])["SecretString"])
with psycopg.connect(host=c["host"], port=c["port"], dbname=c["dbname"], user=c["username"],
                     password=c["password"], sslmode=c["sslmode"]) as con:
    n = con.execute("select count(*) from retail.tienda").fetchone()[0]
    print(f"   SELECT ok: {n} tiendas")
    try:
        con.execute("create table retail._prueba_escritura (x int)")
        raise SystemExit("   ERROR: el rol pudo escribir")
    except psycopg.errors.ReadOnlySqlTransaction:
        print("   Escritura bloqueada: ok")
PY
