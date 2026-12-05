output "lakehouse_bucket" {
  value = module.storage.lakehouse_bucket_name
}

output "athena_bucket" {
  value = module.storage.athena_bucket_name
}

output "glue_databases" {
  value = module.catalog.database_names
}

output "crawlers" {
  value = module.catalog.crawler_names
}

output "athena_workgroup" {
  value = module.catalog.athena_workgroup
}

output "glue_jobs" {
  value = module.etl.job_names
}

output "neon_secret_name" {
  value = module.security.neon_oltp_secret_name
}

output "neon_dw_secret_name" {
  value = module.security.neon_dw_secret_name
}

output "api_url" {
  description = "URL pública de la API (NEXT_PUBLIC_URL_DATOS del tablero)"
  value       = module.api.url
}

output "api_lambda_name" {
  value = module.api.lambda_name
}

output "neon_dw_api_secret_name" {
  value = module.api.neon_dw_api_secret_name
}

output "pipeline_state_machine_arn" {
  description = "Step Functions pipeline_retail (scripts/correr_pipeline.sh)"
  value       = module.orchestration.state_machine_arn
}

output "etl_control_table" {
  value = module.orchestration.control_table_name
}
