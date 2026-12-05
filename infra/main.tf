terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
  }
  # Estado local a propósito: el proyecto se crea y se destruye completo.
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Proyecto  = var.project
      Curso     = "programacion-distribuida"
      ManagedBy = "terraform"
    }
  }
}

data "aws_caller_identity" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id
  # Nombres globales únicos usando el id de la cuenta
  lakehouse_bucket = "${var.project}-lakehouse-${local.account_id}"
  athena_bucket    = "${var.project}-athena-${local.account_id}"
}

module "storage" {
  source           = "./modules/storage"
  lakehouse_bucket = local.lakehouse_bucket
  athena_bucket    = local.athena_bucket
}

module "security" {
  source           = "./modules/security"
  project          = var.project
  lakehouse_bucket = module.storage.lakehouse_bucket_arn
  athena_bucket    = module.storage.athena_bucket_arn
}

module "catalog" {
  source           = "./modules/catalog"
  project          = var.project
  lakehouse_bucket = module.storage.lakehouse_bucket_name
  athena_bucket    = module.storage.athena_bucket_name
  glue_role_arn    = module.security.glue_role_arn
  entidades        = concat(var.entidades_neon, var.entidades_catalogo)
}

module "etl" {
  source              = "./modules/etl"
  project             = var.project
  lakehouse_bucket    = module.storage.lakehouse_bucket_name
  scripts_bucket      = module.storage.athena_bucket_name
  glue_role_arn       = module.security.glue_role_arn
  neon_secret_name    = module.security.neon_oltp_secret_name
  neon_dw_secret_name = module.security.neon_dw_secret_name
  entidades_neon      = var.entidades_neon
  entidades_catalogo  = var.entidades_catalogo
  base_silver         = module.catalog.database_names["silver"]
  base_gold           = module.catalog.database_names["gold"]
  zona_horaria        = var.zona_horaria
}

module "api" {
  source                         = "./modules/api"
  project                        = var.project
  origen_permitido               = var.api_origen_permitido
  limite_solicitudes_por_segundo = var.api_limite_solicitudes_por_segundo
  limite_rafaga                  = var.api_limite_rafaga
  paquete_lambda                 = "${path.root}/build/api_lambda.zip"
}

module "orchestration" {
  source        = "./modules/orchestration"
  project       = var.project
  job_names     = module.etl.job_names
  crawler_names = module.catalog.crawler_names
}

module "observability" {
  source      = "./modules/observability"
  project     = var.project
  alert_email = var.alert_email
}
