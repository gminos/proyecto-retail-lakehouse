"""
Sube los lotes incrementales del Drive a landing tal como llegan, sin convertirlos ni corregirlos.

  lote_01 (julio, CSV)         facturas.csv, detalle_factura.csv, pagos_factura.csv, clientes.csv
  lote_02 (agosto, JSON Lines) ventas.jsonl (detalle y pagos anidados), clientes.jsonl
  lote_03 (septiembre, CSV regional: ';', coma decimal, fechas dd/mm/aaaa, algunos en Latin-1)
          VENTAS, DETALLE, PAGOS, CLIENTES y NOVEDADES_{TIENDAS,HORARIOS,CAJAS}_SEP2026.csv
  lote_prueba_regional  lote_01 escrito como lote_03 (scripts/generar_lote_regional.py), para ensayar

Destino: landing/<entidad>/fuente=<lote>/fecha_ingesta=YYYY-MM-DD/<archivo original>

Las entidades usan los mismos nombres que las tablas de Neon (factura, detalle_factura, pago_factura,
cliente) para que silver junte la carga full con los lotes. ventas.jsonl va a la entidad factura
porque cada factura trae su detalle y sus pagos dentro. Las novedades de lote_03 van a tienda,
horario_tienda y caja.

Landing solo agrega: si alguna de las particiones ya existe, el script falla antes de subir nada.
Para repetir una carga a propósito hay que borrar antes esa partición en S3.

Uso:
  uv run --no-project --with boto3 python scripts/upload_lotes.py --lotes lote_01,lote_02
  uv run --no-project --with boto3 python scripts/upload_lotes.py --lotes lote_03 --simular  # solo muestra el plan

Variables de entorno: DRIVE_DIR (carpeta "drive" del docente), LAKEHOUSE_BUCKET (terraform output)
y FECHA_INGESTA (opcional, por defecto la fecha de hoy en Colombia).
"""
import argparse
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

logger = logging.getLogger("ceiba.upload_lotes")

# Colombia es UTC-5 todo el año (sin horario de verano). Se usa el desfase fijo porque
# ZoneInfo("America/Bogota") falla en Windows si no está instalado el paquete tzdata.
HORA_COLOMBIA = timezone(timedelta(hours=-5))
FORMATO_FECHA_INGESTA = "%Y-%m-%d"

# lote -> {archivo del Drive: entidad en landing}
ARCHIVOS_POR_LOTE = {
    "lote_01": {
        "facturas.csv": "factura",
        "detalle_factura.csv": "detalle_factura",
        "pagos_factura.csv": "pago_factura",
        "clientes.csv": "cliente",
    },
    "lote_02": {
        "ventas.jsonl": "factura",
        "clientes.jsonl": "cliente",
    },
    "lote_03": {
        "VENTAS_SEP2026.csv": "factura",
        "DETALLE_SEP2026.csv": "detalle_factura",
        "PAGOS_SEP2026.csv": "pago_factura",
        "CLIENTES_SEP2026.csv": "cliente",
        "NOVEDADES_TIENDAS_SEP2026.csv": "tienda",
        "NOVEDADES_HORARIOS_SEP2026.csv": "horario_tienda",
        "NOVEDADES_CAJAS_SEP2026.csv": "caja",
    },
    "lote_prueba_regional": {
        "VENTAS_PRUEBA.csv": "factura",
        "DETALLE_PRUEBA.csv": "detalle_factura",
        "PAGOS_PRUEBA.csv": "pago_factura",
        "CLIENTES_PRUEBA.csv": "cliente",
    },
}

TIPOS_CONTENIDO = {".csv": "text/csv", ".jsonl": "application/x-ndjson"}


def contar_registros(ruta_archivo: Path) -> int:
    """Registros del archivo: líneas no vacías, sin el encabezado en los CSV."""
    with ruta_archivo.open("rb") as archivo:
        lineas_con_datos = sum(1 for linea in archivo if linea.strip())
    return lineas_con_datos - 1 if ruta_archivo.suffix == ".csv" else lineas_con_datos


def main():
    argumentos = argparse.ArgumentParser(description="Sube los lotes del Drive a landing sin modificarlos")
    argumentos.add_argument("--lotes", required=True, help=f"lotes separados por coma: {', '.join(ARCHIVOS_POR_LOTE)}")
    argumentos.add_argument("--simular", action="store_true", help="muestra qué se subiría, sin tocar S3")
    opciones = argumentos.parse_args()

    lotes = [lote.strip() for lote in opciones.lotes.split(",") if lote.strip()]
    lotes_desconocidos = [lote for lote in lotes if lote not in ARCHIVOS_POR_LOTE]
    if lotes_desconocidos:
        sys.exit(f"Lotes desconocidos: {lotes_desconocidos}. Disponibles: {list(ARCHIVOS_POR_LOTE)}")

    carpeta_drive = Path(os.environ.get("DRIVE_DIR", Path.home() / "Downloads/proyecto_distribuida/drive"))
    fecha_ingesta = os.environ.get("FECHA_INGESTA") or datetime.now(HORA_COLOMBIA).strftime(FORMATO_FECHA_INGESTA)

    # (archivo local, partición de destino en landing)
    cargas = [
        (carpeta_drive / "lotes" / lote / nombre_archivo, f"landing/{entidad}/fuente={lote}/fecha_ingesta={fecha_ingesta}/")
        for lote in lotes
        for nombre_archivo, entidad in ARCHIVOS_POR_LOTE[lote].items()
    ]

    archivos_faltantes = [str(ruta) for ruta, _ in cargas if not ruta.is_file()]
    if archivos_faltantes:
        sys.exit(f"No se encontraron estos archivos (revisa DRIVE_DIR): {archivos_faltantes}")

    if opciones.simular:
        for ruta_archivo, particion in cargas:
            logger.info("[simulación] %s (%d registros) -> %s%s",
                        ruta_archivo, contar_registros(ruta_archivo), particion, ruta_archivo.name)
        return

    import boto3  # solo hace falta para subir de verdad

    bucket = os.environ.get("LAKEHOUSE_BUCKET") or sys.exit("Falta LAKEHOUSE_BUCKET (terraform output)")
    cliente_s3 = boto3.client("s3")

    # Se revisan todas las particiones antes de subir, para no dejar una carga a medias
    particiones_existentes = [
        particion for _, particion in cargas
        if cliente_s3.list_objects_v2(Bucket=bucket, Prefix=particion, MaxKeys=1).get("KeyCount", 0)
    ]
    if particiones_existentes:
        sys.exit(f"Landing ya tiene estas particiones: {particiones_existentes}. "
                 "Landing no se sobrescribe: usa otra FECHA_INGESTA o borra antes esa partición.")

    for ruta_archivo, particion in cargas:
        clave_destino = f"{particion}{ruta_archivo.name}"
        cliente_s3.upload_file(
            str(ruta_archivo), bucket, clave_destino,
            ExtraArgs={"ContentType": TIPOS_CONTENIDO[ruta_archivo.suffix]},
        )
        logger.info("%s: %d registros -> s3://%s/%s",
                    ruta_archivo.name, contar_registros(ruta_archivo), bucket, clave_destino)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    main()
