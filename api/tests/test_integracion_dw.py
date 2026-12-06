"""
Prueba de punta a punta contra Postgres: crea el esquema real de Neon dw (etl/sql/neon_dw_esquema.sql),
carga una estrella pequeña hecha a mano, refresca las tablas preagregadas con el mismo SQL que usa
job_gold_to_neon (etl/glue_jobs/comun/agregados_neon.py) y llama a cada endpoint de la Lambda.

Comprueba que cada endpoint devuelve las mismas columnas, en el mismo orden, que su archivo mock y
los valores calculados a mano.

BORRA Y RECREA EL ESQUEMA gold: solo contra una base desechable (se niega a correr contra Neon).
Se salta si no está DW_PRUEBA_URL. Ejemplo con Postgres en Docker:
  docker run -d --rm --name dw-prueba -e POSTGRES_PASSWORD=postgres -p 55432:5432 postgres:17
  DW_PRUEBA_URL=postgresql://postgres:postgres@localhost:55432/postgres \
    uv run --no-project --with "psycopg[binary]" --with boto3 --with pytest pytest api/tests -q
  docker rm -f dw-prueba
"""
import json
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

import psycopg
import pytest

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "api"))
sys.path.insert(0, str(RAIZ / "etl/glue_jobs"))
import conexion_dw  # noqa: E402
import consultas  # noqa: E402
import handler  # noqa: E402
from comun.agregados_neon import construir_sentencias_para_refrescar_agregados  # noqa: E402

URL_PRUEBA = os.environ.get("DW_PRUEBA_URL")

pytestmark = pytest.mark.skipif(not URL_PRUEBA, reason="Sin DW_PRUEBA_URL no hay base para la prueba de punta a punta")

# Estrella de prueba. Junio de 2025: el lunes 30 es festivo (con dos festivos ese día).
#   Factura 1: SUPER1, lunes 2-jun 08:xx, tienda física, dos líneas (Arroz de marca propia y Aceite).
#   Factura 2: SUPER1, lunes 30-jun (festivo) 08:xx, aplicación, una línea de Arroz.
#   Factura 3: EXPR1, martes 15-jul 20:xx, tienda física, una línea de un producto sin marca.
DATOS_ESTRELLA = """
insert into gold.dim_fecha
select to_char(dia, 'YYYYMMDD')::int, dia, extract(year from dia), extract(quarter from dia), extract(month from dia),
       'mes', extract(day from dia), extract(isodow from dia), 'dia', extract(isodow from dia) >= 6,
       dia = date '2025-06-30', case when dia = date '2025-06-30' then 'San Pedro / Sagrado Corazón' end
from generate_series(date '2025-01-01', date '2025-12-31', interval '1 day') as dia;

insert into gold.dim_tienda (tienda_key, cod_tienda, nombre, formato, cod_zona, nombre_zona, cod_municipio_dane,
    municipio, departamento, region, latitud, longitud, coordenadas_imputadas, latitud_municipio, longitud_municipio,
    area_venta_m2, estado, fecha_apertura, fecha_cierre)
values (1, 'SUPER1', 'Ceiba Súper Uno', 'SUPER', 'ZBOG', 'Bogotá y Sabana', '11001', 'Bogotá', 'Bogotá D.C.',
        'Andina', 4.65, -74.1, false, 4.649, -74.063, 2314.96, 'A', date '2014-07-26', null),
       (2, 'EXPR1', 'Ceiba Express Dos', 'EXPRESS', 'ZCAR', 'Caribe', '23417', 'Lorica', 'Córdoba',
        'Caribe', 9.239, -75.814, true, 9.239, -75.814, 300, 'C', date '2020-01-15', date '2025-12-31');

insert into gold.dim_canal values (10, 'TIE', 'Tienda física', false), (11, 'APP', 'Aplicación móvil', true);
insert into gold.dim_medio_pago values (20, 'EFE', 'Efectivo', 'EFECTIVO'), (21, 'TDC', 'Tarjeta de crédito', 'TARJETA');

insert into gold.dim_producto (producto_key, sku, cod_categoria, categoria, cod_categoria_padre, categoria_padre,
    cod_marca, marca, es_marca_propia)
values (30, 'ARROZ', 'C0101', 'Arroz y granos', 'C01', 'Despensa', 'M0001', 'Ceiba', true),
       (31, 'ACEITE', 'C0102', 'Aceites', 'C01', 'Despensa', 'M0002', 'Girasol', false),
       (32, 'SINMARCA', 'C0102', 'Aceites', 'C01', 'Despensa', null, null, null);

insert into gold.dim_cliente (cliente_key, es_empresa, es_consumidor_final, rango_edad)
values (40, false, true, 'Sin dato');

insert into gold.fact_venta_linea (factura_key, linea, fecha_key, hora, tienda_key, canal_key, producto_key,
    cliente_key, cantidad, venta_total, iva, venta_neta)
values (1, 1, 20250602, 8, 1, 10, 30, 40, 2, 119, 19, 100),
       (1, 2, 20250602, 8, 1, 10, 31, 40, 1.5, 238, 38, 200),
       (2, 1, 20250630, 8, 1, 11, 30, 40, 1, 59.5, 9.5, 50),
       (3, 1, 20250715, 20, 2, 10, 32, 40, 3, 300, 0, 300);

insert into gold.fact_pago (factura_key, secuencia, fecha_key, tienda_key, canal_key, medio_pago_key, cliente_key, valor)
values (1, 1, 20250602, 1, 10, 20, 40, 357),
       (2, 1, 20250630, 1, 11, 21, 40, 59.5),
       (3, 1, 20250715, 2, 10, 20, 40, 100),
       (3, 2, 20250715, 2, 10, 21, 40, 200);

insert into gold.fact_meta_venta values (1, 2025, 6, 20250601, 43900000), (2, 2025, 7, 20250701, 1500000.5);

insert into gold.dim_festivo values (20250630, date '2025-06-30', 'San Pedro y San Pablo', 'Traslado'),
                                    (20250630, date '2025-06-30', 'Sagrado Corazón', 'Movil');

insert into gold.dim_horario_tienda values (1, 1, '07:00', '21:00', false, date '2024-01-01'),
                                           (2, 7, null, null, false, date '2024-01-01'),
                                           (2, 1, null, null, true, date '2024-01-01');
"""

ESPERADO = {
    "/ventas/tienda-mes-canal": [
        {"cod_tienda": "EXPR1", "mes": "2025-07", "cod_canal": "TIE", "venta_total": 300, "venta_neta": 300,
         "facturas": 1, "unidades": 3},
        {"cod_tienda": "SUPER1", "mes": "2025-06", "cod_canal": "APP", "venta_total": 60, "venta_neta": 50,
         "facturas": 1, "unidades": 1},
        {"cod_tienda": "SUPER1", "mes": "2025-06", "cod_canal": "TIE", "venta_total": 357, "venta_neta": 300,
         "facturas": 1, "unidades": 3.5},
    ],
    "/ventas/categoria-mes": [
        {"cod_categoria": "C0101", "categoria": "Arroz y granos", "categoria_padre": "Despensa", "mes": "2025-06",
         "venta_neta": 150, "unidades": 3},
        {"cod_categoria": "C0102", "categoria": "Aceites", "categoria_padre": "Despensa", "mes": "2025-06",
         "venta_neta": 200, "unidades": 1.5},
        {"cod_categoria": "C0102", "categoria": "Aceites", "categoria_padre": "Despensa", "mes": "2025-07",
         "venta_neta": 300, "unidades": 3},
    ],
    # El producto sin marca no entra (como en el mock, que une con la tabla de marcas)
    "/ventas/marca-mes": [
        {"cod_marca": "M0001", "marca": "Ceiba", "es_marca_propia": True, "mes": "2025-06", "venta_neta": 150,
         "unidades": 3},
        {"cod_marca": "M0002", "marca": "Girasol", "es_marca_propia": False, "mes": "2025-06", "venta_neta": 200,
         "unidades": 1.5},
    ],
    # Del lunes 2-jun al martes 15-jul hay 7 lunes (uno festivo, el 30-jun) y 7 martes
    "/ventas/dia-hora": [
        {"formato": "EXPRESS", "dia_semana": 2, "hora": 20, "es_festivo": False, "venta_neta": 300, "facturas": 1,
         "dias_calendario": 7},
        {"formato": "SUPER", "dia_semana": 1, "hora": 8, "es_festivo": False, "venta_neta": 300, "facturas": 1,
         "dias_calendario": 6},
        {"formato": "SUPER", "dia_semana": 1, "hora": 8, "es_festivo": True, "venta_neta": 50, "facturas": 1,
         "dias_calendario": 1},
    ],
    "/pagos/tienda-mes-medio": [
        {"cod_tienda": "EXPR1", "mes": "2025-07", "cod_medio_pago": "EFE", "valor": 100, "pagos": 1},
        {"cod_tienda": "EXPR1", "mes": "2025-07", "cod_medio_pago": "TDC", "valor": 200, "pagos": 1},
        {"cod_tienda": "SUPER1", "mes": "2025-06", "cod_medio_pago": "EFE", "valor": 357, "pagos": 1},
        {"cod_tienda": "SUPER1", "mes": "2025-06", "cod_medio_pago": "TDC", "valor": 60, "pagos": 1},
    ],
    "/metas/tienda-mes": [
        {"cod_tienda": "EXPR1", "mes": "2025-07", "meta": 1500000},
        {"cod_tienda": "SUPER1", "mes": "2025-06", "meta": 43900000},
    ],
    # EXPR1 no trae coordenadas propias (las de gold son del municipio): latitud y longitud en null
    "/tiendas": [
        {"cod_tienda": "EXPR1", "nombre": "Ceiba Express Dos", "formato": "EXPRESS", "cod_zona": "ZCAR",
         "zona": "Caribe", "cod_municipio_dane": "23417", "latitud": None, "longitud": None, "area_venta_m2": 300,
         "estado": "C", "fecha_apertura": "2020-01-15", "fecha_cierre": "2025-12-31", "municipio": "Lorica",
         "departamento": "Córdoba", "region": "Caribe", "latitud_municipio": 9.239, "longitud_municipio": -75.814},
        {"cod_tienda": "SUPER1", "nombre": "Ceiba Súper Uno", "formato": "SUPER", "cod_zona": "ZBOG",
         "zona": "Bogotá y Sabana", "cod_municipio_dane": "11001", "latitud": 4.65, "longitud": -74.1,
         "area_venta_m2": 2314.96, "estado": "A", "fecha_apertura": "2014-07-26", "fecha_cierre": None,
         "municipio": "Bogotá", "departamento": "Bogotá D.C.", "region": "Andina", "latitud_municipio": 4.649,
         "longitud_municipio": -74.063},
    ],
    "/zonas": [{"cod_zona": "ZBOG", "nombre": "Bogotá y Sabana"}, {"cod_zona": "ZCAR", "nombre": "Caribe"}],
    "/canales": [{"cod_canal": "APP", "nombre": "Aplicación móvil", "es_digital": True},
                 {"cod_canal": "TIE", "nombre": "Tienda física", "es_digital": False}],
    "/medios-pago": [{"cod_medio_pago": "EFE", "nombre": "Efectivo", "tipo": "EFECTIVO"},
                     {"cod_medio_pago": "TDC", "nombre": "Tarjeta de crédito", "tipo": "TARJETA"}],
    "/festivos": [{"fecha": "2025-06-30", "nombre": "Sagrado Corazón", "tipo": "Movil"},
                  {"fecha": "2025-06-30", "nombre": "San Pedro y San Pablo", "tipo": "Traslado"}],
    "/horarios-vigentes": [
        {"cod_tienda": "EXPR1", "dia_semana": 1, "hora_apertura": None, "hora_cierre": None, "es_24h": True},
        {"cod_tienda": "EXPR1", "dia_semana": 7, "hora_apertura": None, "hora_cierre": None, "es_24h": False},
        {"cod_tienda": "SUPER1", "dia_semana": 1, "hora_apertura": "07:00", "hora_cierre": "21:00", "es_24h": False},
    ],
}


def sql_sin_comandos_de_psql(ruta: Path) -> str:
    """El esquema trae \\set ON_ERROR_STOP para psql; psycopg no entiende esas líneas."""
    return "\n".join(linea for linea in ruta.read_text(encoding="utf-8").splitlines() if not linea.startswith("\\"))


@pytest.fixture(scope="module")
def estrella_cargada():
    url = urlparse(URL_PRUEBA)
    if url.hostname and url.hostname.endswith("neon.tech"):
        pytest.fail("Esta prueba borra el esquema gold: no se corre contra Neon")

    with psycopg.connect(URL_PRUEBA, autocommit=True) as conexion:
        conexion.execute("drop schema if exists gold cascade")
        conexion.execute(sql_sin_comandos_de_psql(RAIZ / "etl/sql/neon_dw_esquema.sql"))
        conexion.execute(sql_sin_comandos_de_psql(RAIZ / "etl/sql/neon_dw_esquema.sql"))  # correrlo dos veces no falla
        conexion.execute(DATOS_ESTRELLA)
        # Dos refrescos seguidos: el segundo debe dejar lo mismo, no duplicar filas.
        for _ in range(2):
            with conexion.transaction():
                for sentencia in construir_sentencias_para_refrescar_agregados("gold"):
                    conexion.execute(sentencia)

    datos_locales = {"host": url.hostname, "port": url.port or 5432, "dbname": url.path.lstrip("/"),
                     "username": url.username, "password": url.password, "sslmode": "disable"}
    # En local no hay Secrets Manager ni TLS: se reemplaza solo la lectura del secreto.
    parche = pytest.MonkeyPatch()
    parche.setattr(conexion_dw, "_datos_conexion", datos_locales)
    conexion_dw.descartar_conexion()
    yield
    conexion_dw.descartar_conexion()
    parche.undo()


def llamar(ruta: str) -> list[dict]:
    respuesta = handler.lambda_handler({"rawPath": ruta, "requestContext": {"http": {"method": "GET"}}}, None)
    assert respuesta["statusCode"] == 200, respuesta["body"]
    return json.loads(respuesta["body"])


@pytest.mark.parametrize("ruta", list(consultas.ENDPOINTS))
def test_endpoint_devuelve_los_valores_esperados(estrella_cargada, ruta):
    assert llamar(ruta) == ESPERADO[ruta]


@pytest.mark.parametrize("ruta", list(consultas.ENDPOINTS))
def test_endpoint_tiene_las_columnas_del_mock_en_el_mismo_orden(estrella_cargada, ruta):
    archivo_mock = RAIZ / "web/public/data/mock" / f"{consultas.ENDPOINTS[ruta].archivo_mock}.json"
    columnas_mock = list(json.loads(archivo_mock.read_text(encoding="utf-8"))[0])
    assert [list(fila) for fila in llamar(ruta)] == [columnas_mock] * len(ESPERADO[ruta])
