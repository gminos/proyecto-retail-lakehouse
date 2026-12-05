"""
Arma el lote de prueba lote_prueba_regional: los mismos datos de lote_01, escritos como llega lote_03
(CSV regional), para ensayar el pipeline completo sin gastar el lote real de la sustentación.

Lo que cambia respecto a lote_01, copiado de lote_03:
  separador ';' y encabezados en mayúsculas con los nombres de lote_03 (NRO_FACTURA, VR_TOTAL...)
  números con coma decimal; los valores en pesos además con punto de miles (292.690,00)
  fecha y hora de la factura en dos columnas (12/07/2026 y 17:04:06) y FECHA_MODIFICACION sin zona,
  en hora de Colombia (12/07/2026 17:08:03)
  estado escrito completo (EMITIDA, ANULADA) y venta sin cliente como CC 222222222222
  clientes en Latin-1 y código DANE sin el cero inicial (5001)

Como los datos son los mismos de lote_01, silver debe reconocer cada factura y cada cliente como
"ya estaba en silver sin cambios": si una conversión falla, el registro sale distinto y se nota.

Uso:
  python scripts/generar_lote_regional.py                     # lee DRIVE_DIR/lotes/lote_01
  python scripts/generar_lote_regional.py --destino /otra/carpeta

Escribe en DRIVE_DIR/lotes/lote_prueba_regional/ (o --destino) VENTAS_PRUEBA.csv,
DETALLE_PRUEBA.csv, PAGOS_PRUEBA.csv y CLIENTES_PRUEBA.csv. Después se sube y se procesa con
scripts/correr_pipeline.sh lote_prueba_regional.
"""
import argparse
import csv
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

HORA_COLOMBIA = timezone(timedelta(hours=-5))
DOCUMENTO_CONSUMIDOR_FINAL = "222222222222"
ESTADO_ESCRITO_COMPLETO = {"E": "EMITIDA", "A": "ANULADA"}


def escribir_numero_regional(valor: str, con_miles: bool = False) -> str:
    """'292690.00' -> '292690,00' o, con_miles, '292.690,00'. El vacío queda vacío."""
    if valor == "":
        return valor
    entero, _, decimales = valor.partition(".")
    signo = "-" if entero.startswith("-") else ""
    entero = entero.lstrip("-")
    if con_miles:
        entero = f"{int(entero):,}".replace(",", ".")
    return f"{signo}{entero},{decimales}" if decimales else f"{signo}{entero}"


def pasar_a_hora_colombia(valor: str) -> datetime:
    """'2026-07-12 17:04:06-05' -> el mismo instante en hora de Colombia."""
    return datetime.strptime(valor + "00", "%Y-%m-%d %H:%M:%S%z").astimezone(HORA_COLOMBIA)


def convertir_factura(fila: dict) -> dict:
    fecha_hora = pasar_a_hora_colombia(fila["fecha_hora"])
    sin_cliente = fila["cliente_tipo_doc"] == "" and fila["cliente_num_doc"] == ""
    return {
        "TIENDA": fila["cod_tienda"],
        "PREFIJO": fila["prefijo"],
        "NRO_FACTURA": fila["numero"],
        "CUFE": fila["cufe"],
        "FECHA": fecha_hora.strftime("%d/%m/%Y"),
        "HORA": fecha_hora.strftime("%H:%M:%S"),
        "CAJA": fila["num_caja"],
        "CANAL": fila["cod_canal"],
        "TIPO_DOC_CLIENTE": "CC" if sin_cliente else fila["cliente_tipo_doc"],
        "DOC_CLIENTE": DOCUMENTO_CONSUMIDOR_FINAL if sin_cliente else fila["cliente_num_doc"],
        "VR_BRUTO": escribir_numero_regional(fila["subtotal"], con_miles=True),
        "VR_DESCUENTO": escribir_numero_regional(fila["descuento"], con_miles=True),
        "VR_IVA": escribir_numero_regional(fila["iva"], con_miles=True),
        "VR_TOTAL": escribir_numero_regional(fila["total"], con_miles=True),
        "ESTADO": ESTADO_ESCRITO_COMPLETO[fila["estado"]],
        "FECHA_MODIFICACION": pasar_a_hora_colombia(fila["updated_at"]).strftime("%d/%m/%Y %H:%M:%S"),
    }


def convertir_detalle(fila: dict) -> dict:
    return {
        "TIENDA": fila["cod_tienda"],
        "PREFIJO": fila["prefijo"],
        "NRO_FACTURA": fila["numero"],
        "LINEA": fila["linea"],
        "SKU": fila["sku"],
        "CANTIDAD": escribir_numero_regional(fila["cantidad"]),
        "PRECIO_UNITARIO": escribir_numero_regional(fila["precio_unitario"], con_miles=True),
        "DESCUENTO": escribir_numero_regional(fila["descuento_linea"], con_miles=True),
        "IVA": escribir_numero_regional(fila["iva_linea"], con_miles=True),
        "TOTAL": escribir_numero_regional(fila["total_linea"], con_miles=True),
    }


def convertir_pago(fila: dict) -> dict:
    return {
        "TIENDA": fila["cod_tienda"],
        "PREFIJO": fila["prefijo"],
        "NRO_FACTURA": fila["numero"],
        "SECUENCIA": fila["secuencia"],
        "MEDIO_PAGO": fila["cod_medio_pago"],
        "VALOR": escribir_numero_regional(fila["valor"], con_miles=True),
        "FRANQUICIA": fila["franquicia"],
        "CUOTAS": fila["cuotas"],
        "AUTORIZACION": fila["num_autorizacion"],
    }


def convertir_cliente(fila: dict) -> dict:
    convertida = {nombre.upper(): valor for nombre, valor in fila.items()}
    convertida["COD_MUNICIPIO_DANE"] = convertida["COD_MUNICIPIO_DANE"].lstrip("0")
    return convertida


# archivo de lote_01 -> (archivo de prueba, función que convierte cada fila, codificación)
ARCHIVOS = {
    "facturas.csv": ("VENTAS_PRUEBA.csv", convertir_factura, "utf-8"),
    "detalle_factura.csv": ("DETALLE_PRUEBA.csv", convertir_detalle, "utf-8"),
    "pagos_factura.csv": ("PAGOS_PRUEBA.csv", convertir_pago, "utf-8"),
    "clientes.csv": ("CLIENTES_PRUEBA.csv", convertir_cliente, "latin-1"),
}


def main():
    carpeta_drive = Path(os.environ.get("DRIVE_DIR", Path.home() / "Downloads/proyecto_distribuida/drive"))
    argumentos = argparse.ArgumentParser(description="lote_01 escrito como lote_03 (CSV regional)")
    argumentos.add_argument("--origen", type=Path, default=carpeta_drive / "lotes" / "lote_01")
    argumentos.add_argument("--destino", type=Path, default=carpeta_drive / "lotes" / "lote_prueba_regional")
    opciones = argumentos.parse_args()

    opciones.destino.mkdir(parents=True, exist_ok=True)
    for archivo_origen, (archivo_destino, convertir_fila, codificacion) in ARCHIVOS.items():
        with (opciones.origen / archivo_origen).open(encoding="utf-8", newline="") as entrada:
            filas = [convertir_fila(fila) for fila in csv.DictReader(entrada)]
        with (opciones.destino / archivo_destino).open("w", encoding=codificacion, newline="") as salida:
            escritor = csv.DictWriter(salida, fieldnames=list(filas[0]), delimiter=";", lineterminator="\n")
            escritor.writeheader()
            escritor.writerows(filas)
        print(f"{archivo_origen} -> {opciones.destino / archivo_destino}: {len(filas)} filas ({codificacion})")


if __name__ == "__main__":
    main()
