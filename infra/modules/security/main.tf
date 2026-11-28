variable "project" { type = string }
variable "lakehouse_bucket" { type = string } # ARN
variable "athena_bucket" { type = string }    # ARN
variable "neon_oltp_url" {
  type      = string
  sensitive = true
}

# ---------- Secreto Neon OLTP ----------
resource "aws_secretsmanager_secret" "neon_oltp" {
  name                    = "${var.project}/neon_oltp"
  description             = "Cadena de conexión Neon proyecto 1 (OLTP)"
  recovery_window_in_days = 0 # borrado inmediato en destroy, permite recrear
}

resource "aws_secretsmanager_secret_version" "neon_oltp" {
  secret_id     = aws_secretsmanager_secret.neon_oltp.id
  secret_string = var.neon_oltp_url
}

# ---------- Rol para los jobs de Glue y los crawlers ----------
data "aws_iam_policy_document" "glue_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["glue.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "glue" {
  name               = "${var.project}-glue-etl-role"
  assume_role_policy = data.aws_iam_policy_document.glue_assume.json
}

resource "aws_iam_role_policy_attachment" "glue_service" {
  role       = aws_iam_role.glue.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSGlueServiceRole"
}

data "aws_iam_policy_document" "glue_inline" {
  statement {
    sid     = "LakehouseRW"
    actions = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:ListBucket", "s3:GetBucketLocation"]
    resources = [
      var.lakehouse_bucket, "${var.lakehouse_bucket}/*",
      var.athena_bucket, "${var.athena_bucket}/*",
    ]
  }
  statement {
    sid       = "LeerSecretoNeon"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.neon_oltp.arn]
  }
}

resource "aws_iam_role_policy" "glue_inline" {
  name   = "${var.project}-glue-lakehouse"
  role   = aws_iam_role.glue.id
  policy = data.aws_iam_policy_document.glue_inline.json
}

# ---------- Rol base para las Lambdas (ingest_drive, xlsx_to_csv, api_kpis: semana 2) ----------
data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "lambda" {
  name               = "${var.project}-lambda-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_iam_role_policy_attachment" "lambda_logs" {
  role       = aws_iam_role.lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

output "glue_role_arn" { value = aws_iam_role.glue.arn }
output "lambda_role_arn" { value = aws_iam_role.lambda.arn }
output "neon_oltp_secret_name" { value = aws_secretsmanager_secret.neon_oltp.name }
output "neon_oltp_secret_arn" { value = aws_secretsmanager_secret.neon_oltp.arn }
