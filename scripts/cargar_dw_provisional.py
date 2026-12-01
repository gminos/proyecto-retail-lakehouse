"""
Carga la estrella PROVISIONAL de Neon dw a partir de los datos de ejemplo del tablero, para
desarrollar y probar la API (#32) mientras llega la carga real de gold (#30).

Crea el esquema de api/sql/esquema_provisional.sql, vacía sus tablas y las llena de forma que
GET /ventas/tienda-mes-canal devuelva exactamente web/public/data/mock/ventas_tienda_mes_canal.json:
por cada fila del mock se crean tantas facturas como `facturas`, la primera con todo el monto y
las unidades (y una segunda línea en cero, para probar que se cuentan facturas y no líneas).

NO correr contra Neon dw una vez cargado gold de verdad: vacía las tablas de la API.

Conexión: NEON_DW_URL con el rol dueño (sale del .env). Para probar en local sirve un Postgres en
Docker, por ejemplo postgresql://postgres:postgres@localhost:5432/postgres.

Uso:
  set -a; source .env; set +a
  uv run --no-project --with "psycopg[binary]" python scripts/cargar_dw_provisional.py
"""
import hashlib
import json
import logging
import os
import sys
from pathlib import Path

import psycopg

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stdout)
logger = logging.getLogger("ceiba.cargar_dw_provisional")

RAIZ = Path(__file__).resolve().parent.parent
CARPETA_MOCK = RAIZ / "web/public/data/mock"
ESQUEMA_PROVISIONAL = RAIZ / "api/sql/esquema_provisional.sql"


def llave_sustituta(llave_negocio: str) -> int:
    """Llave determinista: primeros 8 bytes del SHA-256 de la llave de negocio, como bigint."""
    return int.from_bytes(hashlib.sha256(llave_negocio.encode()).digest()[:8], "big", signed=True)


def leer_mock(nombre_archivo: str) -> list[dict]:
    return json.loads((CARPETA_MOCK / f"{nombre_archivo}.json").read_text(encoding="utf-8"))


def main():
    url_dw = os.environ.get("NEON_DW_URL")
    if not url_dw:
        raise SystemExit("Falta NEON_DW_URL (cadena de Neon dw con el rol dueño, en el .env)")

    tiendas = leer_mock("tiendas")
    canales = leer_mock("canales")
    ventas = leer_mock("ventas_tienda_mes_canal")
    meses = sorted({venta["mes"] for venta in ventas})

    with psycopg.connect(url_dw) as conexion, conexion.cursor() as cursor:
        cursor.execute(ESQUEMA_PROVISIONAL.read_text(encoding="utf-8"))
        cursor.execute("truncate gold.fact_venta_linea, gold.dim_fecha, gold.dim_tienda, gold.dim_canal")

        cursor.executemany(
            "insert into gold.dim_tienda (tienda_key, cod_tienda, nombre, formato, cod_zona) values (%s, %s, %s, %s, %s)",
            [(llave_sustituta(t["cod_tienda"]), t["cod_tienda"], t["nombre"], t["formato"], t["cod_zona"]) for t in tiendas],
        )
        cursor.executemany(
            "insert into gold.dim_canal (canal_key, cod_canal, nombre) values (%s, %s, %s)",
            [(llave_sustituta(c["cod_canal"]), c["cod_canal"], c["nombre"]) for c in canales],
        )
        cursor.execute(
            """
            insert into gold.dim_fecha (fecha_key, fecha, anio, mes, dia_semana)
            select to_char(dia, 'YYYYMMDD')::int, dia, extract(year from dia), extract(month from dia),
                   extract(isodow from dia)
            from generate_series(%s::date, (%s::date + interval '1 month - 1 day'), interval '1 day') as dia
            """,
            (f"{meses[0]}-01", f"{meses[-1]}-01"),
        )

        cursor.execute(
            """
            create temp table ventas_mock (
                id_fila int, cod_tienda text, mes text, cod_canal text,
                venta_total numeric, venta_neta numeric, facturas int, unidades numeric
            ) on commit drop
            """
        )
        with cursor.copy(
            "copy ventas_mock (id_fila, cod_tienda, mes, cod_canal, venta_total, venta_neta, facturas, unidades) from stdin"
        ) as copia:
            for id_fila, venta in enumerate(ventas):
                copia.write_row((id_fila, venta["cod_tienda"], venta["mes"], venta["cod_canal"], venta["venta_total"],
                                 venta["venta_neta"], venta["facturas"], venta["unidades"]))

        # Factura número 1 de cada fila: línea 1 con todo el monto y línea 2 en cero.
        # Facturas 2..N: una línea en cero. Los días se reparten entre el 1 y el 28 del mes.
        cursor.execute(
            """
            insert into gold.fact_venta_linea
                (factura_key, linea, fecha_key, tienda_key, canal_key, cantidad, venta_total, iva, venta_neta)
            select mock.id_fila::bigint * 1000000 + factura.numero,
                   linea.numero,
                   to_char(to_date(mock.mes || '-01', 'YYYY-MM-DD') + (factura.numero - 1) % 28, 'YYYYMMDD')::int,
                   tienda.tienda_key,
                   canal.canal_key,
                   case when factura.numero = 1 and linea.numero = 1 then mock.unidades else 0 end,
                   case when factura.numero = 1 and linea.numero = 1 then mock.venta_total else 0 end,
                   case when factura.numero = 1 and linea.numero = 1 then mock.venta_total - mock.venta_neta else 0 end,
                   case when factura.numero = 1 and linea.numero = 1 then mock.venta_neta else 0 end
            from ventas_mock mock
            join gold.dim_tienda tienda using (cod_tienda)
            join gold.dim_canal canal using (cod_canal)
            cross join lateral generate_series(1, mock.facturas) as factura(numero)
            cross join lateral generate_series(1, case when factura.numero = 1 then 2 else 1 end) as linea(numero)
            """
        )
        lineas_cargadas = cursor.rowcount
        cursor.execute("analyze gold.fact_venta_linea")

    logger.info("dim_tienda: %d, dim_canal: %d, meses: %s a %s", len(tiendas), len(canales), meses[0], meses[-1])
    logger.info("fact_venta_linea: %d líneas de %d facturas (%d filas del mock)",
                lineas_cargadas, sum(venta["facturas"] for venta in ventas), len(ventas))


if __name__ == "__main__":
    main()
