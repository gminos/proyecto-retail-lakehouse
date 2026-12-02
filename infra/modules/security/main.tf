variable "project" { type = string }
variable "lakehouse_bucket" { type = string } # ARN
variable "athena_bucket" { type = string }    # ARN

# ---------- Secreto Neon OLTP ----------
# Terraform crea solo el contenedor del secreto. El valor (JSON con host, port, dbname,
# username, password y sslmode del rol de solo lectura) lo carga
# scripts/configurar_lector_neon.sh, así la clave nunca queda en terraform.tfstate.
resource "aws_secretsmanager_secret" "neon_oltp" {
  name                    = "${var.project}/neon-oltp"
  description             = "Conexión de solo lectura al Neon proyecto 1 (OLTP), en JSON"
  recovery_window_in_days = 0 # borrado inmediato en destroy, permite recrear
}

# ---------- Secreto Neon dw (carga de gold) ----------
# Conexión del rol ceiba_cargador al Neon proyecto 2 (dw): escribe filas en el esquema gold.
# Igual que el anterior, el valor lo carga scripts/configurar_neon_dw.sh.
resource "aws_secretsmanager_secret" "neon_dw" {
  name                    = "${var.project}/neon-dw"
  description             = "Conexión de carga (ceiba_cargador) al Neon proyecto 2 (dw), en JSON"
  recovery_window_in_days = 0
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
    sid       = "LeerSecretosNeon"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.neon_oltp.arn, aws_secretsmanager_secret.neon_dw.arn]
  }
}

resource "aws_iam_role_policy" "glue_inline" {
  name   = "${var.project}-glue-lakehouse"
  role   = aws_iam_role.glue.id
  policy = data.aws_iam_policy_document.glue_inline.json
}

# ---------- Rol base para las Lambdas de ingesta (ingest-drive, xlsx-to-csv) ----------
# La Lambda de la API tiene su propio rol, con menos permisos, en el módulo api.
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
output "neon_dw_secret_name" { value = aws_secretsmanager_secret.neon_dw.name }
