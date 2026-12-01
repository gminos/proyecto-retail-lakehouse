#!/usr/bin/env bash
# Crea (o rota) el rol de solo lectura ceiba_api en Neon dw y guarda su conexión en Secrets
# Manager como JSON. Es la conexión que usa la Lambda de la API (api/handler.py).
#
#   - La clave se genera aquí, no se escribe en disco ni en la línea de comandos y no pasa
#     por Terraform (así no queda en terraform.tfstate).
#   - Correrlo de nuevo rota la clave: el rol queda igual y el secreto se actualiza.
#   - Necesita NEON_DW_URL (rol dueño de Neon dw, solo para administrar) en .env y el secreto
#     ya creado por terraform apply (módulo api, #33). Su nombre se puede cambiar con
#     NEON_DW_API_SECRET (por defecto ceiba/neon-dw-api).
#
# Uso: ./scripts/configurar_api_neon_dw.sh
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source .env; set +a

SECRETO=${NEON_DW_API_SECRET:-ceiba/neon-dw-api}
NEON_API_PASSWORD=$(openssl rand -hex 24)
export NEON_API_PASSWORD

echo ">> Rol ceiba_api en Neon dw (solo SELECT sobre el esquema gold)"
# La clave entra por stdin como variable de psql: no aparece en ps ni en el historial.
{ printf '\\set clave_api %s\n' "$NEON_API_PASSWORD"; cat api/sql/rol_ceiba_api.sql; } | psql "$NEON_DW_URL" -q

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
    "username": "ceiba_api",
    "password": os.environ["NEON_API_PASSWORD"],
    "sslmode": "require",
}
cliente = boto3.client("secretsmanager")
try:
    cliente.put_secret_value(SecretId=os.environ["SECRETO"], SecretString=json.dumps(datos_conexion))
except cliente.exceptions.ResourceNotFoundException:
    raise SystemExit(f"   No existe el secreto {os.environ['SECRETO']}: créalo antes con terraform apply (módulo api)")
print(f"   {datos_conexion['username']}@{datos_conexion['host']}/{datos_conexion['dbname']} (sslmode=require)")
PY

echo ">> Prueba: el rol lee gold pero no puede escribir"
SECRETO=$SECRETO uv run -q --no-project --with boto3 --with "psycopg[binary]" python - <<'PY'
import json, os
import boto3, psycopg

datos = json.loads(boto3.client("secretsmanager").get_secret_value(SecretId=os.environ["SECRETO"])["SecretString"])
with psycopg.connect(host=datos["host"], port=datos["port"], dbname=datos["dbname"], user=datos["username"],
                     password=datos["password"], sslmode=datos["sslmode"]) as conexion:
    tablas = conexion.execute("select count(*) from information_schema.tables where table_schema = 'gold'").fetchone()[0]
    print(f"   SELECT ok: {tablas} tablas visibles en gold")
    try:
        conexion.execute("create table gold._prueba_escritura (x int)")
        raise SystemExit("   ERROR: el rol pudo escribir")
    except psycopg.errors.ReadOnlySqlTransaction:
        print("   Escritura bloqueada: ok")
PY
