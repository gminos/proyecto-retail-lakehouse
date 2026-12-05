variable "project" { type = string }
variable "lakehouse_bucket" { type = string } # nombre
variable "athena_bucket" { type = string }    # nombre
variable "glue_role_arn" { type = string }
variable "entidades" { type = list(string) }

locals {
  capas = ["landing", "bronze", "silver", "gold"]
  # Crawlers solo para landing y bronze: las tablas Iceberg de silver y gold las registran los jobs
  # job_to_silver y job_to_gold
  capas_con_crawler = ["landing", "bronze"]
}

# ---------- 4 bases del Data Catalog ----------
resource "aws_glue_catalog_database" "capa" {
  for_each     = toset(local.capas)
  name         = "${var.project}_${each.value}"
  description  = "Capa ${each.value} del lakehouse"
  location_uri = "s3://${var.lakehouse_bucket}/${each.value}/"
}

# CSV de landing: siempre traen encabezado (Glue no siempre lo detecta solo)
resource "aws_glue_classifier" "csv_header" {
  name = "${var.project}-csv-header"
  csv_classifier {
    delimiter       = ","
    quote_symbol    = "\""
    contains_header = "PRESENT"
  }
}

# ---------- Crawlers: un target por entidad => una tabla por entidad ----------
# Estructura: s3://bucket/<capa>/<entidad>/fuente=.../(fecha_ingesta|lote)=.../
resource "aws_glue_crawler" "capa" {
  for_each      = toset(local.capas_con_crawler)
  name          = "${var.project}-crawler-${each.value}"
  database_name = aws_glue_catalog_database.capa[each.value].name
  role          = var.glue_role_arn
  classifiers   = each.value == "landing" ? [aws_glue_classifier.csv_header.name] : []

  dynamic "s3_target" {
    for_each = var.entidades
    content {
      path = "s3://${var.lakehouse_bucket}/${each.value}/${s3_target.value}/"
    }
  }

  schema_change_policy {
    update_behavior = "UPDATE_IN_DATABASE"
    delete_behavior = "LOG"
  }

  configuration = jsonencode({
    Version = 1.0
    Grouping = {
      TableGroupingPolicy = "CombineCompatibleSchemas"
    }
    CrawlerOutput = {
      Partitions = { AddOrUpdateBehavior = "InheritFromTable" }
    }
  })
}

# ---------- Athena ----------
resource "aws_athena_workgroup" "this" {
  name          = "${var.project}-wg"
  force_destroy = true
  configuration {
    enforce_workgroup_configuration    = true
    publish_cloudwatch_metrics_enabled = false
    bytes_scanned_cutoff_per_query     = 1073741824 # 1 GB por consulta, protege el presupuesto
    result_configuration {
      output_location = "s3://${var.athena_bucket}/athena-results/"
      encryption_configuration {
        encryption_option = "SSE_S3"
      }
    }
  }
}

output "database_names" { value = { for k, v in aws_glue_catalog_database.capa : k => v.name } }
output "crawler_names" { value = { for k, v in aws_glue_crawler.capa : k => v.name } }
output "athena_workgroup" { value = aws_athena_workgroup.this.name }
