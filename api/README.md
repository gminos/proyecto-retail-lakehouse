# API del tablero (Lambda)

Lambda en Python 3.12 detrás de API Gateway (HTTP API, payload 2.0). Lee la estrella de Neon dw con el
rol de solo lectura `ceiba_api` y devuelve **la misma forma** que los archivos de ejemplo de
`web/public/data/mock/`, así el tablero solo cambia la URL (`NEXT_PUBLIC_URL_API`, ver el paso 11 del README principal).

Un endpoint por archivo del mock, con las mismas columnas en el mismo orden (`ENDPOINTS` en `consultas.py`):

| Método y ruta | Misma forma que | Lee en Neon dw |
|---|---|---|
| `GET /ventas/tienda-mes-canal` | `ventas_tienda_mes_canal.json` | `gold.agg_ventas_tienda_mes_canal` |
| `GET /ventas/categoria-mes` | `ventas_categoria_mes.json` | `gold.agg_ventas_categoria_mes` |
| `GET /ventas/marca-mes` | `ventas_marca_mes.json` | `gold.agg_ventas_marca_mes` |
| `GET /ventas/dia-hora` | `ventas_dia_hora.json` | `gold.agg_ventas_dia_hora` |
| `GET /pagos/tienda-mes-medio` | `pagos_tienda_mes_medio.json` | `gold.agg_pagos_tienda_mes_medio` |
| `GET /metas/tienda-mes` | `metas_tienda_mes.json` | `gold.fact_meta_venta` + `dim_tienda` |
| `GET /tiendas` | `tiendas.json` | `gold.dim_tienda` |
| `GET /zonas` | `zonas.json` | `gold.dim_tienda` (zonas con tiendas) |
| `GET /canales` | `canales.json` | `gold.dim_canal` |
| `GET /medios-pago` | `medios_pago.json` | `gold.dim_medio_pago` |
| `GET /festivos` | `festivos.json` | `gold.dim_festivo` |
| `GET /horarios-vigentes` | `horarios_vigentes.json` | `gold.dim_horario_tienda` + `dim_tienda` |

## Tablas preagregadas
Agrupar `fact_venta_linea` (2,6 millones de líneas) en cada consulta tardaba de 5 a 8 segundos. Las tablas
`gold.agg_*` guardan ya agrupado lo que pide cada endpoint de ventas y pagos (unos miles de filas), así la
Lambda solo las lee y ordena. Las crea el rol dueño (`etl/sql/neon_dw_esquema.sql`) y las recalcula
`job_gold_to_neon` al final de cada carga con el SQL de `etl/glue_jobs/comun/agregados_neon.py`: `DELETE` e
`INSERT ... SELECT` de todas en una sola transacción, así quien consulta ve las de antes o las nuevas, nunca
una mezcla. Metas y catálogos son pequeños y se leen directo de la estrella.

Diferencias con el mock, a propósito: `metas_tienda_mes` no trae la meta de BOG025 mientras la tienda no exista
(silver la descarta) y en `tiendas`, `latitud` y `longitud` salen en `null` cuando gold las tomó del municipio
(`coordenadas_imputadas`), igual que en el mock; el mapa usa entonces `latitud_municipio` y `longitud_municipio`.

Respuestas: `200` con la lista en JSON, `404 {"error": "Ruta no encontrada"}` y
`500 {"error": "Error interno del servidor"}`. El detalle de un error (incluidos los de la base) solo
queda en CloudWatch, nunca en la respuesta. CORS, throttling y permisos de invocación van en
API Gateway (módulo `api` de Terraform, #33).

## Archivos
```
handler.py       punto de entrada (handler.lambda_handler): rutas, respuestas y manejo de errores
conexion_dw.py   lee el secreto en ejecución y abre la conexión (TLS, solo lectura, statement_timeout)
consultas.py     ruta -> SQL de cada endpoint sobre gold.* y conversión de tipos al formato del mock
sql/             rol ceiba_api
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

## Pruebas
```bash
# Unitarias (sin base ni AWS): rutas, conversión de tipos, y que Terraform y openapi.yaml tengan las mismas rutas
uv run --no-project --with "psycopg[binary]==3.2.13" --with boto3 --with pytest pytest api/tests -q

# De punta a punta: Postgres desechable con el esquema real de Neon dw, una estrella pequeña hecha a mano,
# el refresco de las tablas agg_* (mismo SQL que job_gold_to_neon) y cada endpoint contra valores calculados a mano
docker run -d --rm --name dw-prueba -e POSTGRES_PASSWORD=postgres -p 55432:5432 postgres:17
DW_PRUEBA_URL=postgresql://postgres:postgres@localhost:55432/postgres \
  uv run --no-project --with "psycopg[binary]==3.2.13" --with boto3 --with pytest pytest api/tests -q
docker rm -f dw-prueba
```
La prueba de punta a punta borra y recrea el esquema `gold`, así que se niega a correr contra un host de Neon.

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

Con una base de Neon dw ya cargada, para pasar a las tablas preagregadas (#55), en este orden (primero los
datos y al final la Lambda, para que el tablero en producción nunca lea una tabla `agg_*` vacía):
```bash
./scripts/configurar_neon_dw.sh                        # crea dim_festivo, dim_horario_tienda y agg_*, y las columnas nuevas de dim_tienda
terraform -chdir=infra apply -target=module.etl        # solo los jobs y comun.zip
aws glue start-job-run --job-name job_to_gold          # gold con las dimensiones nuevas (esperar a que termine)
aws glue start-job-run --job-name job_gold_to_neon     # las carga en Neon dw y llena las tablas agg_*
uv run --no-project python scripts/empaquetar_api.py && terraform -chdir=infra apply   # Lambda y rutas nuevas
```

El módulo `infra/modules/api` crea:
- la Lambda `ceiba-api` (runtime `python3.12`, `x86_64`, handler `handler.lambda_handler`, 30 s, 512 MB);
- un rol IAM propio que solo puede escribir en su grupo de logs y leer el secreto `ceiba/neon-dw-api`;
- el contenedor del secreto (el valor lo carga `configurar_api_neon_dw.sh`, así la clave no queda en el tfstate);
- la HTTP API con CORS solo para `https://ceiba-tablero.vercel.app` (`GET` y `OPTIONS`), throttling de
  10 solicitudes por segundo con ráfagas de 20 y logs de acceso;
- una ruta por endpoint (`local.rutas`, las mismas de `consultas.ENDPOINTS`; una prueba unitaria lo comprueba);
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
