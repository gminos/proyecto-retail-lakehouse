"""Consultas a S3 que hacen los jobs antes de leer o escribir."""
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


def listar_extensiones_de_archivos(ruta_s3: str) -> set[str]:
    """Extensiones (en minúscula) de todos los archivos bajo la ruta: {'csv'}, {'jsonl'}..."""
    bucket, prefijo = separar_bucket_y_prefijo(ruta_s3)
    paginas = boto3.client("s3").get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefijo)
    return {
        objeto["Key"].rsplit(".", 1)[-1].lower()
        for pagina in paginas
        for objeto in pagina.get("Contents", [])
        if not objeto["Key"].endswith("/")
    }
