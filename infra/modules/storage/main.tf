variable "lakehouse_bucket" { type = string }
variable "athena_bucket" { type = string }

# Bucket del lakehouse: prefijos landing/ bronze/ silver/ gold/
resource "aws_s3_bucket" "lakehouse" {
  bucket        = var.lakehouse_bucket
  force_destroy = true # permite terraform destroy aunque tenga datos
}

# Resultados de Athena + scripts y jars de Glue
resource "aws_s3_bucket" "athena" {
  bucket        = var.athena_bucket
  force_destroy = true
}

locals {
  buckets = {
    lakehouse = aws_s3_bucket.lakehouse.id
    athena    = aws_s3_bucket.athena.id
  }
}

resource "aws_s3_bucket_public_access_block" "this" {
  for_each                = local.buckets
  bucket                  = each.value
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "this" {
  for_each = local.buckets
  bucket   = each.value
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256" # SSE-S3
    }
  }
}

resource "aws_s3_bucket_ownership_controls" "this" {
  for_each = local.buckets
  bucket   = each.value
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

# Marcadores de las 4 capas para que se vean en la consola desde el inicio
resource "aws_s3_object" "capas" {
  for_each = toset(["landing/", "bronze/", "silver/", "gold/"])
  bucket   = aws_s3_bucket.lakehouse.id
  key      = each.value
  content  = ""
}

# Los resultados de Athena se borran solos a los 7 días
resource "aws_s3_bucket_lifecycle_configuration" "athena" {
  bucket = aws_s3_bucket.athena.id
  rule {
    id     = "expirar-resultados"
    status = "Enabled"
    filter { prefix = "athena-results/" }
    expiration { days = 7 }
  }
}

output "lakehouse_bucket_name" { value = aws_s3_bucket.lakehouse.id }
output "lakehouse_bucket_arn" { value = aws_s3_bucket.lakehouse.arn }
output "athena_bucket_name" { value = aws_s3_bucket.athena.id }
output "athena_bucket_arn" { value = aws_s3_bucket.athena.arn }
