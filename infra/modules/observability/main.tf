variable "project" { type = string }
variable "alert_email" { type = string }

# Alarmas de presupuesto a 10 y 20 USD (requisito del proyecto)
resource "aws_budgets_budget" "mensual" {
  for_each     = toset(["10", "20"])
  name         = "${var.project}-budget-${each.value}usd"
  budget_type  = "COST"
  limit_amount = each.value
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  # Aviso al 80 % real y al 100 % pronosticado
  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.alert_email]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.alert_email]
  }
}

# Los logs de Glue se guardan solo 7 días
resource "aws_cloudwatch_log_group" "glue" {
  for_each          = toset(["/aws-glue/jobs/output", "/aws-glue/jobs/error", "/aws-glue/jobs/logs-v2", "/aws-glue/crawlers"])
  name              = each.value
  retention_in_days = 7
}
