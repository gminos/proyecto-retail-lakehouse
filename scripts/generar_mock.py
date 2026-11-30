"""
Genera los datos de ejemplo del tablero (Avance 1) a partir de Neon y de los catálogos del Drive.

Salida: web/public/data/mock/*.json — agregados pequeños con la misma forma que tendrá la API
de la semana 2. El front los lee con fetch("/data/mock/<archivo>.json"), así que en la semana 2
basta con cambiar la URL por la del endpoint.

Reglas:
  - Solo facturas emitidas (estado 'E'); las anuladas ('A') se excluyen.
  - Fechas en hora de Colombia (America/Bogota).
  - venta_total = lo que paga el cliente (total = subtotal - descuento; el IVA va incluido en el precio).
  - venta_neta  = venta_total - IVA.
  - Códigos DANE a 5 dígitos con cero inicial (DIVIPOLA los trae como número).

Conexión: rol de solo lectura ceiba_lector, leído de Secrets Manager (el mismo secreto del job
ceiba-extract-neon; ver scripts/configurar_lector_neon.sh). DRIVE_DIR sale del .env.

Uso:
  set -a; source .env; set +a
  uv run --no-project --with "psycopg[binary]" --with openpyxl --with boto3 python scripts/generar_mock.py
"""
import csv
import io
import json
import logging
import os
import subprocess
import sys
from collections import Counter
from datetime import date, datetime, timedelta, time
from decimal import Decimal
from pathlib import Path

import boto3
import psycopg
from psycopg.rows import dict_row

logger = logging.getLogger("ceiba.generar_mock")

sys.path.insert(0, str(Path(__file__).parent))
from upload_catalogos import xlsx_a_csv  # noqa: E402  (misma conversión que va a landing)

RAIZ = Path(__file__).resolve().parent.parent
SALIDA = RAIZ / "web/public/data/mock"
DRIVE = Path(os.environ.get("DRIVE_DIR", Path.home() / "Downloads/proyecto_distribuida/drive"))
TZ = "America/Bogota"
MESES = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6,
         "jul": 7, "ago": 8, "sep": 9, "oct": 10, "nov": 11, "dic": 12}


def catalogo(nombre: str) -> list[dict]:
    contenido, _ = xlsx_a_csv(DRIVE / "catalogos" / f"{nombre}.xlsx")
    return list(csv.DictReader(io.StringIO(contenido)))


MONTOS = {"venta_total", "venta_neta", "valor"}  # pesos: sin centavos


def limpio(k, v):
    if k in MONTOS and v is not None:
        return int(round(v))
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else round(float(v), 2)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, time):
        return v.strftime("%H:%M")
    return v


def guardar(nombre: str, filas: list[dict]):
    filas = [{k: limpio(k, v) for k, v in f.items()} for f in filas]
    ruta = SALIDA / f"{nombre}.json"
    ruta.write_text(json.dumps(filas, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    logger.info("%s: %d filas, %.0f KB", ruta.relative_to(RAIZ), len(filas), ruta.stat().st_size / 1024)


def consulta(cur, sql: str, params=None) -> list[dict]:
    cur.execute(sql, params)
    return cur.fetchall()


def leer_conexion() -> dict:
    """Conexión de solo lectura desde Secrets Manager (nombre del secreto en el output de Terraform)."""
    nombre = os.environ.get("NEON_SECRET_NAME") or subprocess.run(
        ["terraform", f"-chdir={RAIZ / 'infra'}", "output", "-raw", "neon_secret_name"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    valor = boto3.client("secretsmanager").get_secret_value(SecretId=nombre)["SecretString"]
    return json.loads(valor)


def main():
    SALIDA.mkdir(parents=True, exist_ok=True)
    conexion = leer_conexion()

    # ---- Catálogos del Drive ----
    divipola = {r["codigo_municipio"].zfill(5): r for r in catalogo("divipola_geografia")}
    festivos = [{"fecha": r["fecha"], "nombre": r["nombre_del_festivo"], "tipo": r["tipo"]}
                for r in catalogo("festivos_colombia")]
    fechas_festivas = [f["fecha"] for f in festivos]
    metas = []
    for r in catalogo("metas_venta"):
        for col, valor in r.items():
            if col[:3] in MESES and valor:
                metas.append({"cod_tienda": r["codigo_tienda"],
                              "mes": f"20{col[4:6]}-{MESES[col[:3]]:02d}",
                              "meta": int(float(valor))})

    with psycopg.connect(
        host=conexion["host"], port=conexion.get("port", 5432), dbname=conexion["dbname"],
        user=conexion["username"], password=conexion["password"],
        sslmode=conexion.get("sslmode", "require"), row_factory=dict_row,
    ) as con, con.cursor() as cur:
        cur.execute(f"set time zone '{TZ}'")

        # ---- Dimensión tienda (con municipio, departamento y región de DIVIPOLA) ----
        tiendas = consulta(cur, """
            select t.cod_tienda, t.nombre, t.formato, t.cod_zona, z.nombre as zona,
                   t.cod_municipio_dane, t.latitud, t.longitud, t.area_venta_m2,
                   t.estado, t.fecha_apertura, t.fecha_cierre
            from retail.tienda t join retail.zona_comercial z using (cod_zona)
            order by t.cod_tienda""")
        for t in tiendas:
            geo = divipola.get(t["cod_municipio_dane"].strip().zfill(5), {})
            t["municipio"] = geo.get("nombre_municipio")
            t["departamento"] = geo.get("nombre_departamento")
            t["region"] = geo.get("region")
            # Casco urbano del municipio: el mapa lo usa si ninguna tienda del municipio
            # trae coordenadas (p. ej. Lorica, cuya única tienda LOR001 no las tiene).
            t["latitud_municipio"] = float(geo["latitud"]) if geo.get("latitud") else None
            t["longitud_municipio"] = float(geo["longitud"]) if geo.get("longitud") else None
        guardar("tiendas", tiendas)

        # ---- Ventas: tienda x mes x canal ----
        guardar("ventas_tienda_mes_canal", consulta(cur, """
            with u as (
                select cod_tienda, prefijo, numero, sum(cantidad) as unidades
                from retail.detalle_factura group by 1, 2, 3)
            select f.cod_tienda, to_char(f.fecha_hora, 'YYYY-MM') as mes, f.cod_canal,
                   sum(f.total) as venta_total, sum(f.total - f.iva) as venta_neta,
                   count(*) as facturas, round(sum(u.unidades), 2) as unidades
            from retail.factura f join u using (cod_tienda, prefijo, numero)
            where f.estado = 'E'
            group by 1, 2, 3 order by 1, 2, 3"""))

        # ---- Medios de pago: tienda x mes x medio ----
        guardar("pagos_tienda_mes_medio", consulta(cur, """
            select f.cod_tienda, to_char(f.fecha_hora, 'YYYY-MM') as mes, p.cod_medio_pago,
                   sum(p.valor) as valor, count(*) as pagos
            from retail.pago_factura p join retail.factura f using (cod_tienda, prefijo, numero)
            where f.estado = 'E'
            group by 1, 2, 3 order by 1, 2, 3"""))

        # ---- Día de la semana x hora, festivo vs normal (por formato) ----
        dia_hora = consulta(cur, """
            select t.formato, extract(isodow from f.fecha_hora)::int as dia_semana,
                   extract(hour from f.fecha_hora)::int as hora,
                   (f.fecha_hora::date = any(%s::date[])) as es_festivo,
                   sum(f.total - f.iva) as venta_neta, count(*) as facturas
            from retail.factura f join retail.tienda t using (cod_tienda)
            where f.estado = 'E'
            group by 1, 2, 3, 4 order by 1, 2, 3, 4""", (fechas_festivas,))
        # Días de calendario de cada tipo en el periodo, para sacar promedios por día
        r = consulta(cur, "select min(fecha_hora)::date as d0, max(fecha_hora)::date as d1 from retail.factura")[0]
        dias = Counter()
        d = r["d0"]
        while d <= r["d1"]:
            dias[(d.isoweekday(), d.isoformat() in fechas_festivas)] += 1
            d += timedelta(days=1)
        for f in dia_hora:
            f["dias_calendario"] = dias[(f["dia_semana"], f["es_festivo"])]
        guardar("ventas_dia_hora", dia_hora)

        # ---- Categorías (nivel 2 con su padre) x mes ----
        guardar("ventas_categoria_mes", consulta(cur, """
            select c.cod_categoria, c.nombre as categoria, cp.nombre as categoria_padre,
                   to_char(f.fecha_hora, 'YYYY-MM') as mes,
                   sum(d.total_linea - d.iva_linea) as venta_neta, round(sum(d.cantidad), 2) as unidades
            from retail.detalle_factura d
            join retail.factura f using (cod_tienda, prefijo, numero)
            join retail.producto p using (sku)
            join retail.categoria c using (cod_categoria)
            left join retail.categoria cp on cp.cod_categoria = c.cod_categoria_padre
            where f.estado = 'E'
            group by 1, 2, 3, 4 order by 1, 4"""))

        # ---- Marcas x mes (con marca propia) ----
        guardar("ventas_marca_mes", consulta(cur, """
            select m.cod_marca, m.nombre as marca, m.es_marca_propia,
                   to_char(f.fecha_hora, 'YYYY-MM') as mes,
                   sum(d.total_linea - d.iva_linea) as venta_neta, round(sum(d.cantidad), 2) as unidades
            from retail.detalle_factura d
            join retail.factura f using (cod_tienda, prefijo, numero)
            join retail.producto p using (sku)
            join retail.marca m using (cod_marca)
            where f.estado = 'E'
            group by 1, 2, 3, 4 order by 1, 4"""))

        # ---- Horario vigente (para "tiendas abiertas ahora") ----
        guardar("horarios_vigentes", consulta(cur, """
            select cod_tienda, dia_semana, hora_apertura, hora_cierre, es_24h
            from retail.horario_tienda where vigente_hasta is null
            order by 1, 2"""))

        # ---- Dimensiones pequeñas ----
        guardar("canales", consulta(cur, "select cod_canal, nombre, es_digital from retail.canal_venta order by 1"))
        guardar("medios_pago", consulta(cur, "select cod_medio_pago, nombre, tipo from retail.medio_pago order by 1"))
        guardar("zonas", consulta(cur, "select cod_zona, nombre from retail.zona_comercial order by 1"))

    guardar("metas_tienda_mes", metas)
    guardar("festivos", festivos)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    main()
