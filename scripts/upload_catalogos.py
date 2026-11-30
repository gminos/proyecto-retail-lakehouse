"""
Convierte los catálogos .xlsx del Drive a CSV (Glue no lee Excel) y los sube a landing.

- El .xlsx original queda intacto en  landing/_originales/drive/fecha_ingesta=YYYY-MM-DD/
- El CSV queda en                    landing/<catalogo>/fuente=drive/fecha_ingesta=YYYY-MM-DD/<catalogo>.csv

Transformación mínima (documentada): se saltan las filas de título que tiene el Excel,
los encabezados pasan a snake_case sin tildes y las fechas a ISO. Los valores NO se corrigen:
el código DANE sin cero inicial (5001) se arregla en silver.

Uso:
  uv run --no-project --with openpyxl --with boto3 python scripts/upload_catalogos.py
"""
import csv
import io
import logging
import os
import re
import sys
import unicodedata
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import boto3
import openpyxl

logger = logging.getLogger("ceiba.upload_catalogos")

CATALOGOS = ["divipola_geografia", "festivos_colombia", "metas_venta"]


def snake(texto: str) -> str:
    t = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", t.lower()).strip("_")


def valor(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == datetime.min.time() else v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def xlsx_a_csv(ruta: Path) -> tuple[str, int]:
    ws = openpyxl.load_workbook(ruta, read_only=True, data_only=True).worksheets[0]
    filas = [r for r in ws.iter_rows(values_only=True)]
    ancho = max(len(r) for r in filas)
    # Encabezado = primera fila con todas las celdas llenas y de tipo texto
    idx = next(i for i, r in enumerate(filas) if sum(isinstance(v, str) for v in r) == ancho)
    encabezado = [snake(v) for v in filas[idx]]
    datos = [r for r in filas[idx + 1:] if any(v is not None for v in r)]

    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(encabezado)
    for r in datos:
        w.writerow([valor(v) for v in r])
    return buf.getvalue(), len(datos)


def main():
    drive = Path(os.environ.get("DRIVE_DIR", Path.home() / "Downloads/proyecto_distribuida/drive"))
    bucket = os.environ.get("LAKEHOUSE_BUCKET") or sys.exit("Falta LAKEHOUSE_BUCKET (terraform output)")
    fecha = os.environ.get("FECHA_INGESTA") or datetime.now(ZoneInfo("America/Bogota")).strftime("%Y-%m-%d")
    s3 = boto3.client("s3")

    for nombre in CATALOGOS:
        ruta = drive / "catalogos" / f"{nombre}.xlsx"
        s3.upload_file(str(ruta), bucket, f"landing/_originales/drive/fecha_ingesta={fecha}/{ruta.name}")
        contenido, n = xlsx_a_csv(ruta)
        key = f"landing/{nombre}/fuente=drive/fecha_ingesta={fecha}/{nombre}.csv"
        s3.put_object(Bucket=bucket, Key=key, Body=contenido.encode("utf-8"), ContentType="text/csv")
        logger.info("%s: %d filas -> s3://%s/%s", nombre, n, bucket, key)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    main()
