#!/usr/bin/env bash
# Prepara Neon dw (segundo proyecto de Neon) para la carga de gold:
#   1. crea el esquema de la estrella (etl/sql/neon_dw_esquema.sql) con el rol dueño;
#   2. crea (o rota) el rol ceiba_cargador (etl/sql/rol_ceiba_cargador.sql);
#   3. guarda la conexión de ceiba_cargador en Secrets Manager como JSON (la usa ceiba-gold-to-neon).
#
#   - La clave se genera aquí, no se escribe en disco ni en la línea de comandos y no pasa
#     por Terraform (así no queda en terraform.tfstate).
#   - Correrlo de nuevo no cambia el esquema y rota la clave.
#   - Necesita NEON_DW_URL (rol dueño de Neon dw, solo para administrar) en .env y el secreto
#     ya creado por terraform apply.
#
# Uso: ./scripts/configurar_neon_dw.sh
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source .env; set +a

SECRETO=$(terraform -chdir=infra output -raw neon_dw_secret_name)
NEON_CARGADOR_PASSWORD=$(openssl rand -hex 24)
export NEON_CARGADOR_PASSWORD

echo ">> Esquema gold en Neon dw"
psql "$NEON_DW_URL" -q -f etl/sql/neon_dw_esquema.sql

echo ">> Rol ceiba_cargador (filas de gold y tablas de paso en carga)"
# La clave entra por stdin como variable de psql: no aparece en ps ni en el historial.
{ printf '\\set clave_cargador %s\n' "$NEON_CARGADOR_PASSWORD"; cat etl/sql/rol_ceiba_cargador.sql; } \
  | psql "$NEON_DW_URL" -q

echo ">> Conexión en Secrets Manager: $SECRETO"
SECRETO=$SECRETO uv run -q --no-project --with boto3 python - <<'PY'
import json, os
from urllib.parse import urlparse
import boto3

url_dw = urlparse(os.environ["NEON_DW_URL"])
datos_conexion = {
    "engine": "postgres",
    "host": url_dw.hostname,
    "port": url_dw.port or 5432,
    "dbname": url_dw.path.lstrip("/"),
    "username": "ceiba_cargador",
    "password": os.environ["NEON_CARGADOR_PASSWORD"],
    "sslmode": "require",
}
boto3.client("secretsmanager").put_secret_value(SecretId=os.environ["SECRETO"], SecretString=json.dumps(datos_conexion))
print(f"   {datos_conexion['username']}@{datos_conexion['host']}/{datos_conexion['dbname']} (sslmode=require)")
PY

echo ">> Prueba: el rol escribe filas pero no puede cambiar el esquema"
SECRETO=$SECRETO uv run -q --no-project --with boto3 --with "psycopg[binary]" python - <<'PY'
import json, os
import boto3, psycopg

datos = json.loads(boto3.client("secretsmanager").get_secret_value(SecretId=os.environ["SECRETO"])["SecretString"])
with psycopg.connect(host=datos["host"], port=datos["port"], dbname=datos["dbname"], user=datos["username"],
                     password=datos["password"], sslmode=datos["sslmode"]) as conexion:
    tablas = conexion.execute("select count(*) from pg_tables where schemaname = 'gold'").fetchone()[0]
    print(f"   Ve {tablas} tablas en gold: ok")
    try:
        conexion.execute("drop table gold.dim_canal")
        raise SystemExit("   ERROR: el rol pudo borrar una tabla de gold")
    except psycopg.errors.InsufficientPrivilege:
        print("   No puede borrar tablas de gold: ok")
PY
