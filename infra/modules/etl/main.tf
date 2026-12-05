variable "project" { type = string }
variable "lakehouse_bucket" { type = string }
variable "scripts_bucket" { type = string }
variable "glue_role_arn" { type = string }
variable "neon_secret_name" { type = string }
variable "neon_dw_secret_name" { type = string }
variable "entidades_neon" { type = list(string) }
variable "entidades_catalogo" { type = list(string) }
variable "base_silver" { type = string }
variable "base_gold" { type = string }
variable "zona_horaria" { type = string }

variable "catalogo_iceberg" {
  description = "Nombre del catálogo Iceberg dentro de Spark (apunta al Glue Data Catalog)"
  type        = string
  default     = "glue_catalog"
}

variable "esquema_origen_neon" {
  description = "Esquema del Neon OLTP con las tablas que se extraen"
  type        = string
  default     = "retail"
}

variable "esquema_estrella_neon_dw" {
  description = "Esquema de Neon dw con la estrella (lo crea etl/sql/neon_dw_esquema.sql)"
  type        = string
  default     = "gold"
}

variable "esquema_paso_neon_dw" {
  description = "Esquema de Neon dw con las tablas de paso de la carga"
  type        = string
  default     = "carga"
}

variable "formatos_silver" {
  description = "Patrones de Spark con que silver lee las fechas de bronze"
  type = object({
    fechas              = list(string)
    hora                = string
    marcas_tiempo       = list(string)
    marcas_tiempo_local = list(string)
  })
  default = {
    # 2026-09-05 · en CSV regional 05/09/2026
    fechas = ["yyyy-MM-dd", "dd/MM/yyyy"]
    # cómo se guarda en silver la hora del horario de tiendas
    hora = "HH:mm"
    # Traen su zona. neon 2025-06-08 21:36:53Z · lote_01 2026-07-12 17:04:06-05 · lote_02 2026-08-19T16:34:26Z
    marcas_tiempo = [
      "yyyy-MM-dd HH:mm:ssX",
      "yyyy-MM-dd'T'HH:mm:ssX",
      "yyyy-MM-dd HH:mm:ss.SSSX",
      "yyyy-MM-dd'T'HH:mm:ss.SSSX",
    ]
    # Sin zona: hora local (zona_horaria). lote_03 01/09/2026 20:21:25 · hora del horario 07:00:00
    marcas_tiempo_local = [
      "dd/MM/yyyy HH:mm:ss",
      "dd/MM/yyyy HH:mm",
      "HH:mm:ss",
    ]
  }
}

variable "documento_consumidor_final" {
  description = "Documento genérico de la DIAN con que lote_03 marca la venta sin cliente; silver lo deja vacío"
  type        = string
  default     = "222222222222"
}

locals {
  # Las llaves son los nombres de los archivos .py y también el nombre del job en AWS, sin cambios:
  # etl/glue_jobs/job_extract_neon.py -> job de Glue job_extract_neon (corrección del docente).
  #
  # Aquí solo van valores por defecto que no cambian entre corridas. Lo que es propio de cada corrida
  # (--fecha_ingesta, --lote, --lotes, --fuente) no tiene valor por defecto: lo envía Step Functions
  # o el script que lanza el job, y si falta el job falla al inicio.
  scripts_dir = "${path.root}/../etl/glue_jobs"
  jobs = {
    job_extract_neon = {
      descripcion = "Extrae las tablas del Neon OLTP a landing (CSV, carga full)"
      args = {
        "--secret_name"    = var.neon_secret_name
        "--esquema_origen" = var.esquema_origen_neon
        "--entidades"      = join(",", var.entidades_neon)
      }
    }
    job_to_bronze = {
      descripcion = "landing -> bronze: Parquet + columnas de control"
      args        = {}
    }
    job_to_silver = {
      descripcion = "bronze -> silver: tablas Iceberg tipadas, deduplicadas y con upsert (MERGE INTO)"
      args = {
        "--datalake-formats"            = "iceberg"
        "--entidades"                   = "todas"
        "--catalogo_iceberg"            = var.catalogo_iceberg
        "--base_silver"                 = var.base_silver
        "--zona_horaria"                = var.zona_horaria
        "--formatos_fecha"              = join("|", var.formatos_silver.fechas)
        "--formato_hora"                = var.formatos_silver.hora
        "--formatos_marca_tiempo"       = join("|", var.formatos_silver.marcas_tiempo)
        "--formatos_marca_tiempo_local" = join("|", var.formatos_silver.marcas_tiempo_local)
        "--documento_consumidor_final"  = var.documento_consumidor_final
      }
    }
    job_to_gold = {
      descripcion = "silver -> gold: modelo estrella en Iceberg (hechos por anio/mes, dimensiones con llaves hash)"
      args = {
        "--datalake-formats" = "iceberg"
        "--catalogo_iceberg" = var.catalogo_iceberg
        "--base_silver"      = var.base_silver
        "--base_gold"        = var.base_gold
        "--zona_horaria"     = var.zona_horaria
      }
    }
    job_gold_to_neon = {
      descripcion = "gold -> Neon dw: upsert (INSERT ... ON CONFLICT) un mes a la vez"
      args = {
        "--datalake-formats" = "iceberg"
        "--secret_name"      = var.neon_dw_secret_name
        "--catalogo_iceberg" = var.catalogo_iceberg
        "--base_gold"        = var.base_gold
        "--esquema_destino"  = var.esquema_estrella_neon_dw
        "--esquema_paso"     = var.esquema_paso_neon_dw
      }
    }
  }
}

# Paquete comun/ con las funciones compartidas por los jobs. Las rutas dentro del zip empiezan por
# comun/ para que los jobs hagan "from comun.limpieza import ...". Glue lo recibe con --extra-py-files.
data "archive_file" "comun" {
  type        = "zip"
  output_path = "${path.root}/build/comun.zip"

  dynamic "source" {
    for_each = fileset("${local.scripts_dir}/comun", "*.py")
    content {
      content  = file("${local.scripts_dir}/comun/${source.value}")
      filename = "comun/${source.value}"
    }
  }
}

resource "aws_s3_object" "comun" {
  bucket      = var.scripts_bucket
  key         = "glue-scripts/comun.zip"
  source      = data.archive_file.comun.output_path
  source_hash = data.archive_file.comun.output_md5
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
  name              = each.key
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
    "--extra-py-files"                   = "s3://${var.scripts_bucket}/${aws_s3_object.comun.key}"
    "--bucket"                           = var.lakehouse_bucket
    "--TempDir"                          = "s3://${var.scripts_bucket}/glue-temp/"
    "--enable-continuous-cloudwatch-log" = "true"
    "--enable-metrics"                   = "false"
    "--enable-spark-ui"                  = "false"
  }, each.value.args)
}

output "job_names" { value = { for k, v in aws_glue_job.this : k => v.name } }
