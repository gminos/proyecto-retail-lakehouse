"""Nombres de columna entre camelCase (lote_02) y snake_case (silver). Sin Spark: se prueba con pytest."""
import re


def pasar_nombre_a_snake_case(nombre: str) -> str:
    """codTienda -> cod_tienda. Los que ya están en snake_case no cambian, y los que vienen todo en
    mayúsculas (lote_03: NRO_FACTURA, ES_24H) solo pasan a minúsculas: nro_factura, es_24h."""
    if nombre.isupper():
        return nombre.lower()
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", nombre).lower()


def pasar_nombre_a_camel_case(nombre: str) -> str:
    """precio_unitario -> precioUnitario (así vienen los campos dentro del JSON de lote_02)."""
    return re.sub(r"_([a-z])", lambda letra: letra.group(1).upper(), nombre)


def calcular_prioridad_del_lote(lote: str) -> int:
    """Orden de llegada del lote: full_inicial y catalogos_inicial = 0, lote_01 = 1, lote_02 = 2..."""
    numero_lote = re.search(r"(\d+)$", lote)
    return int(numero_lote.group(1)) if numero_lote else 0
