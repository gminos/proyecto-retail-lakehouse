"""Arranque de un job de Glue: logs, parámetros y sesión de Spark."""
import logging
import sys

from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.conf import SparkConf
from pyspark.context import SparkContext
from pyspark.sql import SparkSession


def configurar_logs_del_job(nombre_job: str) -> logging.Logger:
    """Logs con nivel, hora y nombre del job en cada línea (en lugar de print)."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
    return logging.getLogger(f"ceiba.{nombre_job}")


def leer_parametros_del_job(nombres_parametros: list[str]) -> dict:
    """Lee los parámetros --nombre valor que recibe el job (de Terraform o de Step Functions)."""
    return getResolvedOptions(sys.argv, ["JOB_NAME", *nombres_parametros])


def iniciar_job_glue(
    parametros: dict, configuracion_spark: SparkConf | None = None
) -> tuple[SparkContext, SparkSession, Job]:
    """Crea el contexto de Spark y de Glue y registra el inicio del job."""
    spark_context = SparkContext.getOrCreate(conf=configuracion_spark)
    glue_context = GlueContext(spark_context)
    job = Job(glue_context)
    job.init(parametros["JOB_NAME"], parametros)
    return spark_context, glue_context.spark_session, job


def separar_lista_por_comas(valor: str) -> list[str]:
    """'a, b,,c' -> ['a', 'b', 'c']: listas que llegan como un solo parámetro de texto."""
    return [elemento.strip() for elemento in valor.split(",") if elemento.strip()]
