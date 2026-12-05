"""Consultas a S3 que hacen los jobs antes de leer o escribir."""
from collections.abc import Iterator

import boto3


def separar_bucket_y_prefijo(ruta_s3: str) -> tuple[str, str]:
    """'s3://bucket/a/b/' -> ('bucket', 'a/b/')."""
    bucket, _, prefijo = ruta_s3.removeprefix("s3://").partition("/")
    return bucket, prefijo


def ruta_s3_tiene_archivos(ruta_s3: str) -> bool:
    """True si ya hay al menos un archivo bajo esa ruta (sirve para no sobrescribir una partición)."""
    bucket, prefijo = separar_bucket_y_prefijo(ruta_s3)
    respuesta = boto3.client("s3").list_objects_v2(Bucket=bucket, Prefix=prefijo, MaxKeys=1)
    return respuesta.get("KeyCount", 0) > 0


def listar_claves_de_archivos(ruta_s3: str) -> list[str]:
    """Claves de todos los archivos bajo la ruta (sin las "carpetas" vacías)."""
    bucket, prefijo = separar_bucket_y_prefijo(ruta_s3)
    paginas = boto3.client("s3").get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefijo)
    return [
        objeto["Key"]
        for pagina in paginas
        for objeto in pagina.get("Contents", [])
        if not objeto["Key"].endswith("/")
    ]


def listar_extensiones_de_archivos(ruta_s3: str) -> set[str]:
    """Extensiones (en minúscula) de todos los archivos bajo la ruta: {'csv'}, {'jsonl'}..."""
    return {clave.rsplit(".", 1)[-1].lower() for clave in listar_claves_de_archivos(ruta_s3)}


def leer_primeros_bytes_de_archivo(bucket: str, clave: str, cantidad_bytes: int = 65536) -> bytes:
    """El comienzo del archivo (para leer el encabezado sin descargarlo completo)."""
    respuesta = boto3.client("s3").get_object(Bucket=bucket, Key=clave, Range=f"bytes=0-{cantidad_bytes - 1}")
    return respuesta["Body"].read()


def leer_archivo_por_bloques(bucket: str, clave: str, tamano_bloque: int = 1 << 20) -> Iterator[bytes]:
    """El archivo completo, de a un bloque (1 MiB) a la vez, sin cargarlo entero en memoria."""
    yield from boto3.client("s3").get_object(Bucket=bucket, Key=clave)["Body"].iter_chunks(tamano_bloque)
