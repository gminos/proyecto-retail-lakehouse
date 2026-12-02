variable "project" { type = string }
variable "lakehouse_bucket" { type = string }
variable "scripts_bucket" { type = string }
variable "glue_role_arn" { type = string }
variable "neon_secret_name" { type = string }
variable "neon_dw_secret_name" { type = string }
variable "entidades_neon" { type = list(string) }
variable "entidades_catalogo" { type = list(string) }

locals {
  # Las llaves son los nombres de los archivos .py (snake_case, convención de Python).
  # En AWS el job se llama con guiones (convención de nombres de recursos): ceiba-extract-neon.
  scripts_dir = "${path.root}/../etl/glue_jobs"
  jobs = {
    extract_neon = {
      descripcion = "Extrae las tablas del Neon OLTP a landing (CSV, carga full)"
      args = {
        "--secret_name"   = var.neon_secret_name
        "--entidades"     = join(",", var.entidades_neon)
        "--fecha_ingesta" = "auto"
      }
    }
    to_bronze = {
      descripcion = "landing -> bronze: Parquet + columnas de control"
      args = {
        "--fuente"        = "neon"
        "--entidades"     = join(",", var.entidades_neon)
        "--fecha_ingesta" = "auto"
        "--lote"          = "full_inicial"
      }
    }
    to_silver = {
      descripcion = "bronze -> silver: tablas Iceberg tipadas, deduplicadas y con upsert (MERGE INTO)"
      args = {
        "--datalake-formats" = "iceberg"
        "--lotes"            = "full_inicial,catalogos_inicial,lote_01,lote_02"
        "--entidades"        = "todas"
      }
    }
    to_gold = {
      descripcion = "silver -> gold: modelo estrella en Iceberg (hechos por anio/mes, dimensiones con llaves hash)"
      args = {
        "--datalake-formats" = "iceberg"
      }
    }
    gold_to_neon = {
      descripcion = "gold -> Neon dw: upsert (INSERT ... ON CONFLICT) un mes a la vez"
      args = {
        "--datalake-formats" = "iceberg"
        "--secret_name"      = var.neon_dw_secret_name
      }
    }
  }
}

resource "aws_s3_object" "script" {
  for_each    = local.jobs
  bucket      = var.scripts_bucket
  key         = "glue-scripts/${each.key}.py"
  source      = "${local.scripts_dir}/${each.key}.py"
  source_hash = filemd5("${local.scripts_dir}/${each.key}.py")
}

resource "aws_glue_job" "this" {
  for_each          = local.jobs
  name              = "${var.project}-${replace(each.key, "_", "-")}"
  description       = each.value.descripcion
  role_arn          = var.glue_role_arn
  glue_version      = "5.0"
  worker_type       = "G.1X"
  number_of_workers = 2 # regla del curso: nunca los 10 por defecto
  timeout           = 30
  max_retries       = 0

  command {
    name            = "glueetl"
    python_version  = "3"
    script_location = "s3://${var.scripts_bucket}/${aws_s3_object.script[each.key].key}"
  }

  execution_property {
    max_concurrent_runs = 2
  }

  default_arguments = merge({
    "--job-language"                     = "python"
    "--bucket"                           = var.lakehouse_bucket
    "--TempDir"                          = "s3://${var.scripts_bucket}/glue-temp/"
    "--enable-continuous-cloudwatch-log" = "true"
    "--enable-metrics"                   = "false"
    "--enable-spark-ui"                  = "false"
  }, each.value.args)
}

output "job_names" { value = { for k, v in aws_glue_job.this : k => v.name } }
