"""
Conexión a Neon: se lee de Secrets Manager en tiempo de ejecución (nunca en el código ni en Git).

Se usa el lector y el escritor JDBC de Spark y no el conector de Glue: el conector le pega
"?OpenSourceSubProtocolOverride=true" a la URL y rompe el sslmode de Neon. El driver 42.7 envía SNI,
así que Neon identifica el endpoint por el host.
"""
import json

import boto3
from pyspark.context import SparkContext

CAMPOS_OBLIGATORIOS_DEL_SECRETO = {"host", "dbname", "username", "password"}
MODOS_SSL_CON_TLS = ("require", "verify-ca", "verify-full")


def leer_conexion_neon_desde_secreto(nombre_secreto: str) -> dict:
    """Secreto JSON {"host", "port", "dbname", "username", "password", "sslmode"}. Falla si le falta
    un campo o si la conexión no usa TLS."""
    secreto_json = boto3.client("secretsmanager").get_secret_value(SecretId=nombre_secreto)["SecretString"]
    conexion = json.loads(secreto_json)
    campos_faltantes = CAMPOS_OBLIGATORIOS_DEL_SECRETO - conexion.keys()
    if campos_faltantes:
        raise ValueError(f"Al secreto {nombre_secreto} le faltan los campos {sorted(campos_faltantes)}")
    if conexion.get("sslmode", "require") not in MODOS_SSL_CON_TLS:
        raise ValueError(f"La conexión a Neon exige TLS: sslmode debe ser uno de {MODOS_SSL_CON_TLS}")
    return conexion


def construir_url_jdbc_postgres(conexion: dict, opciones_extra: str = "") -> str:
    """jdbc:postgresql://host:puerto/base?sslmode=require[&opciones_extra]"""
    url = (
        f"jdbc:postgresql://{conexion['host']}:{conexion.get('port', 5432)}/{conexion['dbname']}"
        f"?sslmode={conexion.get('sslmode', 'require')}"
    )
    return f"{url}&{opciones_extra}" if opciones_extra else url


def construir_propiedades_jdbc(conexion: dict, **propiedades_extra: str) -> dict:
    """Usuario, clave y driver de Postgres, más las propiedades extra (fetchsize, batchsize...)."""
    return {
        "user": conexion["username"],
        "password": conexion["password"],
        "driver": "org.postgresql.Driver",
        **propiedades_extra,
    }


class ConexionSqlNeon:
    """Corre SQL en Neon desde el driver de Spark (upsert, borrados, conteos), por JDBC."""

    def __init__(self, spark_context: SparkContext, url_jdbc: str, conexion: dict):
        self.spark_context = spark_context
        self.url_jdbc = url_jdbc
        self.conexion = conexion

    def _abrir(self):
        propiedades = self.spark_context._jvm.java.util.Properties()
        propiedades.setProperty("user", self.conexion["username"])
        propiedades.setProperty("password", self.conexion["password"])
        conexion_sql = self.spark_context._jvm.org.postgresql.Driver().connect(self.url_jdbc, propiedades)
        conexion_sql.setAutoCommit(False)
        return conexion_sql

    def ejecutar_sentencias_en_una_transaccion(self, sentencias: list[str]) -> list[int]:
        """Todas las sentencias o ninguna. Devuelve las filas afectadas por cada una."""
        conexion_sql = self._abrir()
        try:
            sentencia = conexion_sql.createStatement()
            filas_afectadas = [sentencia.executeUpdate(sql) for sql in sentencias]
            conexion_sql.commit()
            return filas_afectadas
        except Exception:
            conexion_sql.rollback()
            raise
        finally:
            conexion_sql.close()

    def consultar_un_valor(self, sql: str) -> str:
        """Primera columna de la primera fila, como texto."""
        conexion_sql = self._abrir()
        try:
            resultado = conexion_sql.createStatement().executeQuery(sql)
            resultado.next()
            return resultado.getString(1)
        finally:
            conexion_sql.close()
