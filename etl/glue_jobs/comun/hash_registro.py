"""Hash SHA-256 de un registro, para detectar el mismo registro repetido."""
from pyspark.sql import Column
from pyspark.sql import functions as F

# Marcador para los NULL: así (a, null) y (null, a) no dan el mismo hash. Es parte del algoritmo
# (cambiarlo cambia todos los hashes ya guardados en bronze), no un valor de configuración.
MARCADOR_NULO = "∅"


def calcular_hash_sha256_de_columnas(columnas: list[str]) -> Column:
    """SHA-256 de las columnas, como texto, unidas con '|' y con MARCADOR_NULO en lugar de NULL."""
    return F.sha2(
        F.concat_ws("|", *[F.coalesce(F.col(columna).cast("string"), F.lit(MARCADOR_NULO)) for columna in columnas]),
        256,
    )
