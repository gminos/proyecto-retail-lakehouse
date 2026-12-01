# API del tablero (Lambda)

Lambda en Python 3.12 detrás de API Gateway (HTTP API, payload 2.0). Lee la estrella de Neon dw con el
rol de solo lectura `ceiba_api` y devuelve **la misma forma** que los archivos de ejemplo de
`web/public/data/mock/`, así el tablero solo cambia la URL (`NEXT_PUBLIC_URL_DATOS`).

| Método y ruta | Devuelve | Grano |
|---|---|---|
| `GET /ventas/tienda-mes-canal` | igual que `ventas_tienda_mes_canal.json`: `cod_tienda, mes, cod_canal, venta_total, venta_neta, facturas, unidades` | tienda × mes × canal |

Respuestas: `200` con la lista en JSON, `404 {"error": "Ruta no encontrada"}` y
`500 {"error": "Error interno del servidor"}`. El detalle de un error (incluidos los de la base) solo
queda en CloudWatch, nunca en la respuesta. CORS, throttling y permisos de invocación van en
API Gateway (módulo `api` de Terraform, #33).

## Archivos
```
handler.py       punto de entrada (handler.lambda_handler): rutas, respuestas y manejo de errores
conexion_dw.py   lee el secreto en ejecución y abre la conexión (TLS, solo lectura, statement_timeout)
consultas.py     SQL de cada endpoint sobre gold.* y conversión de tipos al formato del mock
sql/             esquema provisional de la estrella y rol ceiba_api
tests/           pruebas unitarias y prueba de punta a punta contra Postgres
```

## Conexión y seguridad
- Credenciales en Secrets Manager (`ceiba/neon-dw-api`, o el nombre en `NEON_DW_SECRET_NAME`), leídas en
  ejecución. JSON con la misma forma que `ceiba/neon-oltp`: `host, port, dbname, username, password, sslmode`.
  Si `sslmode` no es `require`, `verify-ca` o `verify-full`, la Lambda no se conecta.
- Rol `ceiba_api` (`sql/rol_ceiba_api.sql`): solo `USAGE` y `SELECT` sobre el esquema `gold`,
  `default_transaction_read_only = on` y `statement_timeout = 20s`. Aunque desactive el modo de solo
  lectura, no tiene permiso para escribir.
- La conexión se reutiliza entre invocaciones de la misma instancia; si se cae, se reintenta una vez.

Crear o rotar el rol y cargar el secreto (necesita `NEON_DW_URL` con el rol dueño en `.env` y el secreto
creado por Terraform):
```bash
./scripts/configurar_api_neon_dw.sh
```

## Esquema provisional
Mientras llega la carga real de gold (#30), `sql/esquema_provisional.sql` define lo mínimo que usa la API:
`gold.fact_venta_linea` (una fila por línea de factura emitida) con `dim_tienda`, `dim_fecha` y
`dim_canal`. `scripts/cargar_dw_provisional.py` la llena a partir del mock, de forma que el endpoint
devuelve exactamente `ventas_tienda_mes_canal.json`. **Vacía esas tablas:** no correrlo una vez cargado
gold de verdad. Si #30 cambia algún nombre de columna, solo hay que ajustar `consultas.py`.

## Pruebas
```bash
# Unitarias (sin base ni AWS)
uv run --no-project --with "psycopg[binary]==3.2.13" --with boto3 --with pytest pytest api/tests -q

# De punta a punta: Postgres en Docker, estrella provisional y rol ceiba_api
docker run -d --rm --name dw-prueba -e POSTGRES_PASSWORD=postgres -p 55432:5432 postgres:17
export NEON_DW_URL=postgresql://postgres:postgres@localhost:55432/postgres
uv run --no-project --with "psycopg[binary]==3.2.13" python scripts/cargar_dw_provisional.py
{ printf '\\set clave_api %s\n' clave_local; cat api/sql/rol_ceiba_api.sql; } | docker exec -i dw-prueba psql -U postgres -q
DW_PRUEBA_URL=postgresql://ceiba_api:clave_local@localhost:55432/postgres \
  uv run --no-project --with "psycopg[binary]==3.2.13" --with boto3 --with pytest pytest api/tests -q
docker rm -f dw-prueba
```

## Empaquetado
`psycopg[binary]` trae binarios nativos: se instalan las ruedas de Linux x86_64 aunque se empaquete desde
otra máquina. `boto3` ya viene en el runtime de Lambda. La carpeta `infra/build/` no se versiona.
```bash
rm -rf infra/build/api
uv pip install --target infra/build/api --python-platform x86_64-manylinux2014 --python-version 3.12 \
  --only-binary=:all: -r api/requirements.txt
cp api/handler.py api/conexion_dw.py api/consultas.py infra/build/api/
```
Configuración de la función: runtime `python3.12`, arquitectura `x86_64`, handler `handler.lambda_handler`,
timeout de 30 s y 512 MB (la respuesta pesa ~1,3 MB). El rol IAM solo necesita `secretsmanager:GetSecretValue`
sobre el secreto y los permisos básicos de logs.
