"""
Conexión de solo lectura a Neon dw para la Lambda de la API.

Las credenciales se leen de Secrets Manager en tiempo de ejecución (nunca están en el código ni
en las variables de entorno). El secreto es un JSON con la misma forma que ceiba/neon-oltp:
    {"host", "port", "dbname", "username", "password", "sslmode"}
y el usuario es el rol de solo lectura ceiba_api (ver scripts/configurar_api_neon_dw.sh).

La conexión se guarda a nivel de módulo para reutilizarla entre invocaciones de la misma
instancia de Lambda; si se cae, se abre una nueva.
"""
import json
import logging
import os

import boto3
import psycopg
from psycopg.rows import dict_row

logger = logging.getLogger("ceiba.api.conexion_dw")

NOMBRE_SECRETO_POR_DEFECTO = "ceiba/neon-dw-api"
SSLMODES_CON_TLS = ("require", "verify-ca", "verify-full")
SEGUNDOS_ESPERA_CONEXION = 5
MILISEGUNDOS_LIMITE_CONSULTA = 20_000

_conexion_abierta: psycopg.Connection | None = None
_datos_conexion: dict | None = None


def leer_datos_conexion(nombre_secreto: str) -> dict:
    """Lee y valida el JSON de conexión guardado en Secrets Manager."""
    secreto_json = boto3.client("secretsmanager").get_secret_value(SecretId=nombre_secreto)["SecretString"]
    datos_conexion = json.loads(secreto_json)
    campos_faltantes = {"host", "dbname", "username", "password"} - datos_conexion.keys()
    if campos_faltantes:
        raise ValueError(f"Al secreto {nombre_secreto} le faltan los campos {sorted(campos_faltantes)}")
    if datos_conexion.get("sslmode", "require") not in SSLMODES_CON_TLS:
        raise ValueError("La conexión a Neon exige TLS: sslmode debe ser require, verify-ca o verify-full")
    return datos_conexion


def abrir_conexion(datos_conexion: dict) -> psycopg.Connection:
    """Abre una conexión de solo lectura con TLS y un tiempo máximo por consulta."""
    logger.info("Conectando a %s con el rol %s", datos_conexion["host"], datos_conexion["username"])
    return psycopg.connect(
        host=datos_conexion["host"],
        port=datos_conexion.get("port", 5432),
        dbname=datos_conexion["dbname"],
        user=datos_conexion["username"],
        password=datos_conexion["password"],
        sslmode=datos_conexion.get("sslmode", "require"),
        connect_timeout=SEGUNDOS_ESPERA_CONEXION,
        # Doble seguro: aunque el rol ya es de solo lectura, la sesión también lo es.
        options=f"-c default_transaction_read_only=on -c statement_timeout={MILISEGUNDOS_LIMITE_CONSULTA}",
        autocommit=True,
        row_factory=dict_row,
    )


def obtener_conexion() -> psycopg.Connection:
    """Devuelve la conexión de esta instancia de Lambda, abriéndola si hace falta."""
    global _conexion_abierta, _datos_conexion
    if _conexion_abierta is not None and not _conexion_abierta.closed and not _conexion_abierta.broken:
        return _conexion_abierta
    if _datos_conexion is None:
        _datos_conexion = leer_datos_conexion(os.environ.get("NEON_DW_SECRET_NAME", NOMBRE_SECRETO_POR_DEFECTO))
    _conexion_abierta = abrir_conexion(_datos_conexion)
    return _conexion_abierta


def descartar_conexion() -> None:
    """Cierra la conexión guardada para que la siguiente invocación abra una nueva."""
    global _conexion_abierta
    if _conexion_abierta is not None:
        try:
            _conexion_abierta.close()
        except psycopg.Error:
            logger.warning("No se pudo cerrar la conexión anterior", exc_info=True)
    _conexion_abierta = None
