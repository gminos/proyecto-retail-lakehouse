variable "project" { type = string }

variable "origen_permitido" {
  description = "Único origen que puede llamar la API desde un navegador (CORS)"
  type        = string
}

variable "limite_solicitudes_por_segundo" {
  description = "Throttling de API Gateway: solicitudes por segundo sostenidas"
  type        = number
}

variable "limite_rafaga" {
  description = "Throttling de API Gateway: solicitudes simultáneas en una ráfaga"
  type        = number
}

variable "paquete_lambda" {
  description = "Ruta al .zip de la Lambda (lo arma scripts/empaquetar_api.py)"
  type        = string
}

locals {
  nombre_funcion = "${var.project}-api"
  # Rutas de la API: "MÉTODO /ruta". Cada una llega a la misma Lambda, que decide qué consulta correr
  # (api/consultas.py, ENDPOINTS). Una por archivo de web/public/data/mock/.
  rutas = toset([
    "GET /ventas/tienda-mes-canal",
    "GET /ventas/categoria-mes",
    "GET /ventas/marca-mes",
    "GET /ventas/dia-hora",
    "GET /pagos/tienda-mes-medio",
    "GET /metas/tienda-mes",
    "GET /tiendas",
    "GET /zonas",
    "GET /canales",
    "GET /medios-pago",
    "GET /festivos",
    "GET /horarios-vigentes",
  ])
}

# ---------- Secreto de Neon dw ----------
# Terraform crea solo el contenedor. El valor (JSON con host, port, dbname, username, password y
# sslmode del rol de solo lectura ceiba_api) lo carga scripts/configurar_api_neon_dw.sh, así la
# clave nunca queda en terraform.tfstate.
resource "aws_secretsmanager_secret" "neon_dw_api" {
  name                    = "${var.project}/neon-dw-api"
  description             = "Conexión de solo lectura al Neon proyecto 2 (dw) para la API, en JSON"
  recovery_window_in_days = 0 # borrado inmediato en destroy, permite recrear
}

# ---------- Logs (7 días) ----------
# Se crean antes que la Lambda para que Lambda no cree el suyo sin retención.
resource "aws_cloudwatch_log_group" "lambda" {
  name              = "/aws/lambda/${local.nombre_funcion}"
  retention_in_days = 7
}

resource "aws_cloudwatch_log_group" "api_gateway" {
  name              = "/aws/apigateway/${local.nombre_funcion}"
  retention_in_days = 7
}

# ---------- Rol IAM propio de la Lambda (mínimo privilegio) ----------
data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "lambda_api" {
  name               = "${local.nombre_funcion}-lambda-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

data "aws_iam_policy_document" "lambda_api" {
  statement {
    sid       = "EscribirSusLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.lambda.arn}:*"]
  }
  statement {
    sid       = "LeerSecretoNeonDw"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.neon_dw_api.arn]
  }
}

resource "aws_iam_role_policy" "lambda_api" {
  name   = "${local.nombre_funcion}-logs-y-secreto"
  role   = aws_iam_role.lambda_api.id
  policy = data.aws_iam_policy_document.lambda_api.json
}

# ---------- Lambda ----------
resource "aws_lambda_function" "api" {
  function_name    = local.nombre_funcion
  description      = "API del tablero: lee la estrella de Neon dw con el rol de solo lectura ceiba_api"
  role             = aws_iam_role.lambda_api.arn
  runtime          = "python3.12"
  architectures    = ["x86_64"]
  handler          = "handler.lambda_handler"
  filename         = var.paquete_lambda
  source_code_hash = filebase64sha256(var.paquete_lambda)
  timeout          = 30
  memory_size      = 512 # la respuesta más grande (pagos por tienda, mes y medio) pesa ~1,6 MB

  environment {
    variables = {
      NEON_DW_SECRET_NAME = aws_secretsmanager_secret.neon_dw_api.name
      LOG_LEVEL           = "INFO"
    }
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.lambda.name
  }

  depends_on = [aws_iam_role_policy.lambda_api]
}

# ---------- API Gateway (HTTP API) ----------
resource "aws_apigatewayv2_api" "api" {
  name          = local.nombre_funcion
  description   = "API pública del tablero Ceiba (solo lectura)"
  protocol_type = "HTTP"

  # CORS: el navegador solo acepta respuestas para el tablero en Vercel. API Gateway responde el
  # preflight (OPTIONS) y agrega los encabezados; a cualquier otro origen no le llega
  # Access-Control-Allow-Origin y el navegador bloquea la respuesta.
  cors_configuration {
    allow_origins = [var.origen_permitido]
    allow_methods = ["GET", "OPTIONS"]
    allow_headers = ["content-type"]
    max_age       = 3600
  }
}

resource "aws_apigatewayv2_integration" "lambda" {
  api_id                 = aws_apigatewayv2_api.api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.api.invoke_arn
  payload_format_version = "2.0"
  timeout_milliseconds   = 30000
}

resource "aws_apigatewayv2_route" "rutas" {
  for_each  = local.rutas
  api_id    = aws_apigatewayv2_api.api.id
  route_key = each.value
  target    = "integrations/${aws_apigatewayv2_integration.lambda.id}"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.api.id
  name        = "$default"
  auto_deploy = true

  # Throttling para todas las rutas: lo que pase del límite recibe 429 sin llegar a la Lambda.
  default_route_settings {
    throttling_rate_limit  = var.limite_solicitudes_por_segundo
    throttling_burst_limit = var.limite_rafaga
  }

  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.api_gateway.arn
    format = jsonencode({
      requestId          = "$context.requestId"
      ip                 = "$context.identity.sourceIp"
      requestTime        = "$context.requestTime"
      routeKey           = "$context.routeKey"
      status             = "$context.status"
      responseLength     = "$context.responseLength"
      integrationLatency = "$context.integrationLatency"
      errorMessage       = "$context.error.message"
    })
  }
}

# Solo API Gateway, y solo por las rutas declaradas de esta API, puede invocar la Lambda.
resource "aws_lambda_permission" "api_gateway" {
  for_each      = local.rutas
  statement_id  = "PermitirApiGateway-${replace(replace(each.value, "/[^A-Za-z0-9]+/", "-"), "/-$/", "")}"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.api.execution_arn}/*/${replace(each.value, " ", "")}"
}

output "url" { value = aws_apigatewayv2_api.api.api_endpoint }
output "lambda_name" { value = aws_lambda_function.api.function_name }
output "neon_dw_api_secret_name" { value = aws_secretsmanager_secret.neon_dw_api.name }
