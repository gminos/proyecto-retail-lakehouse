# API del tablero (Lambda)

Lambda en Python 3.12 detrás de API Gateway (HTTP API, payload 2.0). Lee la estrella de Neon dw con el
rol de solo lectura `ceiba_api` y devuelve **la misma forma** que los archivos de ejemplo de
`web/public/data/mock/`, así el tablero solo cambia la URL (`NEXT_PUBLIC_URL_API`, ver el paso 11 del README principal).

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

## Empaquetado y despliegue
`scripts/empaquetar_api.py` arma `infra/build/api_lambda.zip` (~4,4 MB): instala las ruedas de Linux x86_64 y
Python 3.12 de `requirements.txt` (`psycopg[binary]` trae binarios nativos, así que sirve aunque se empaquete
desde otra máquina) y copia los tres módulos. `boto3` ya viene en el runtime de Lambda. El .zip es reproducible:
si el código no cambia, Terraform no vuelve a subir la función. La carpeta `infra/build/` no se versiona.
```bash
uv run --no-project python scripts/empaquetar_api.py   # antes de terraform plan/apply
set -a; source .env; set +a
terraform -chdir=infra apply
./scripts/configurar_api_neon_dw.sh                    # solo la primera vez (o para rotar la clave)
terraform -chdir=infra output -raw api_url
```

El módulo `infra/modules/api` crea:
- la Lambda `ceiba-api` (runtime `python3.12`, `x86_64`, handler `handler.lambda_handler`, 30 s, 512 MB);
- un rol IAM propio que solo puede escribir en su grupo de logs y leer el secreto `ceiba/neon-dw-api`;
- el contenedor del secreto (el valor lo carga `configurar_api_neon_dw.sh`, así la clave no queda en el tfstate);
- la HTTP API con CORS solo para `https://ceiba-tablero.vercel.app` (`GET` y `OPTIONS`), throttling de
  10 solicitudes por segundo con ráfagas de 20 y logs de acceso;
- `aws_lambda_permission`: solo API Gateway, y solo por las rutas declaradas, puede invocar la Lambda;
- grupos de logs de la Lambda y de API Gateway con retención de 7 días.

El contrato está en [`docs/openapi.yaml`](../docs/openapi.yaml).

### Comprobar en AWS
```bash
URL=$(terraform -chdir=infra output -raw api_url)
# Desde el tablero: trae Access-Control-Allow-Origin
curl -si "$URL/ventas/tienda-mes-canal" -H "Origin: https://ceiba-tablero.vercel.app" | grep -i access-control
# Desde otro origen: sin ese encabezado, el navegador bloquea la respuesta
curl -si "$URL/ventas/tienda-mes-canal" -H "Origin: https://otro-sitio.com" | grep -i access-control
# Throttling: con muchas solicitudes seguidas aparecen respuestas 429
for i in $(seq 60); do curl -so /dev/null -w "%{http_code}\n" "$URL/ventas/tienda-mes-canal" & done | sort | uniq -c
```
