"""
Convierte los catálogos .xlsx del Drive a CSV (Glue no lee Excel) y los sube a landing.

- El .xlsx original queda intacto en  landing/_originales/drive/fecha_ingesta=YYYY-MM-DD/
- El CSV queda en                    landing/<catalogo>/fuente=drive/fecha_ingesta=YYYY-MM-DD/<catalogo>.csv

Transformación mínima (documentada): se saltan las filas de título que tiene el Excel,
los encabezados pasan a snake_case sin tildes y las fechas a ISO. Los valores NO se corrigen:
el código DANE sin cero inicial (5001) se arregla en silver.

Landing solo agrega: si ya existe la partición fecha_ingesta= de algún catálogo, el script
falla antes de subir nada. Para repetir una carga a propósito hay que borrar antes esa partición.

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
ZONA_HORARIA = "America/Bogota"
FORMATO_FECHA_INGESTA = "%Y-%m-%d"  # nombre de la partición fecha_ingesta=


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
    fecha = os.environ.get("FECHA_INGESTA") or datetime.now(ZoneInfo(ZONA_HORARIA)).strftime(FORMATO_FECHA_INGESTA)
    s3 = boto3.client("s3")

    def particion(catalogo: str) -> str:
        return f"landing/{catalogo}/fuente=drive/fecha_ingesta={fecha}/"

    # Se revisan todos los catálogos antes de subir, para no dejar una carga a medias
    ya_cargados = [
        catalogo for catalogo in CATALOGOS
        if s3.list_objects_v2(Bucket=bucket, Prefix=particion(catalogo), MaxKeys=1).get("KeyCount", 0)
    ]
    if ya_cargados:
        sys.exit(f"Landing ya tiene la partición fecha_ingesta={fecha} para {ya_cargados}. "
                 "Landing no se sobrescribe: usa otra FECHA_INGESTA o borra antes esa partición.")

    for catalogo in CATALOGOS:
        ruta_xlsx = drive / "catalogos" / f"{catalogo}.xlsx"
        s3.upload_file(str(ruta_xlsx), bucket, f"landing/_originales/drive/fecha_ingesta={fecha}/{ruta_xlsx.name}")
        contenido_csv, filas = xlsx_a_csv(ruta_xlsx)
        clave_csv = f"{particion(catalogo)}{catalogo}.csv"
        s3.put_object(Bucket=bucket, Key=clave_csv, Body=contenido_csv.encode("utf-8"), ContentType="text/csv")
        logger.info("%s: %d filas -> s3://%s/%s", catalogo, filas, bucket, clave_csv)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    main()
