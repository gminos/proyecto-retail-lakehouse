"""
Llaves sustitutas deterministas de gold: los primeros 8 bytes del SHA-256 de la llave de negocio,
como bigint con signo. Una misma tienda, producto o factura tiene siempre la misma llave, sin
importar en qué corrida o lote llegue. En Python: int.from_bytes(sha256(llave)[:8], 'big', signed=True).
"""
from decimal import Decimal

from pyspark.sql import Column
from pyspark.sql import functions as F

DOS_A_LA_63 = Decimal(2**63)
DOS_A_LA_64 = Decimal(2**64)


def calcular_llave_sustituta_de_texto(llave_negocio: Column) -> Column:
    """Lo mismo que int.from_bytes(sha256(llave)[:8], 'big', signed=True) en Python."""
    sin_signo = F.conv(F.substring(F.sha2(llave_negocio, 256), 1, 16), 16, 10).cast("decimal(20,0)")
    return F.when(sin_signo >= F.lit(DOS_A_LA_63), sin_signo - F.lit(DOS_A_LA_64)).otherwise(sin_signo).cast("bigint")


def calcular_llave_sustituta_de_columnas(*columnas: str) -> Column:
    """Llave sustituta de una llave de negocio de una o varias columnas (unidas con '|')."""
    return calcular_llave_sustituta_de_texto(F.concat_ws("|", *[F.col(columna).cast("string") for columna in columnas]))
