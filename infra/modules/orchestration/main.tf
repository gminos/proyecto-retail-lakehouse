variable "project" { type = string }
variable "job_names" { type = map(string) }     # llave = nombre del job (job_to_bronze...) -> nombre en AWS
variable "crawler_names" { type = map(string) } # capa (landing, bronze) -> nombre del crawler

data "aws_caller_identity" "actual" {}
data "aws_region" "actual" {}

locals {
  cuenta = data.aws_caller_identity.actual.account_id
  region = data.aws_region.actual.region

  # Reintento de cada tarea: 2 veces, esperando 30 s y luego 60 s (espera creciente)
  reintentos = [{
    ErrorEquals     = ["States.TaskFailed", "States.Timeout"]
    IntervalSeconds = 30
    MaxAttempts     = 2
    BackoffRate     = 2
  }]

  # Si una tarea falla después de los reintentos, se anota en qué paso fue y se registra la falla
  capturar_falla = {
    for paso in ["ExtraerNeon", "CatalogarLanding", "ToBronze", "CatalogarBronze", "ToSilver", "ToGold", "LoadServing"] :
    paso => [{ ErrorEquals = ["States.ALL"], ResultPath = "$.error", Next = "Falla${paso}" }]
  }

  # Corre un job de Glue y espera a que termine (.sync). argumentos: mapa de --parametro -> ruta JSON de la entrada
  tarea_glue = { for job, nombre in var.job_names : job => {
    Type       = "Task"
    Resource   = "arn:aws:states:::glue:startJobRun.sync"
    Retry      = local.reintentos
    ResultPath = null
  } }

  # Crawler: arrancarlo, esperar 30 s y preguntar hasta que vuelva a READY
  estados_crawler = merge([for capa, siguiente in { landing = "ToBronze", bronze = "ToSilver" } : {
    "Catalogar${title(capa)}" = {
      Type       = "Task"
      Resource   = "arn:aws:states:::aws-sdk:glue:startCrawler"
      Parameters = { Name = var.crawler_names[capa] }
      ResultPath = null
      # Si ya estaba corriendo (otra ejecución lo lanzó), basta con esperar a que termine
      Catch = concat(
        [{ ErrorEquals = ["Glue.CrawlerRunningException"], ResultPath = null, Next = "Esperar${title(capa)}" }],
        local.capturar_falla["Catalogar${title(capa)}"],
      )
      Next = "Esperar${title(capa)}"
    }
    "Esperar${title(capa)}" = { Type = "Wait", Seconds = 30, Next = "Estado${title(capa)}" }
    "Estado${title(capa)}" = {
      Type           = "Task"
      Resource       = "arn:aws:states:::aws-sdk:glue:getCrawler"
      Parameters     = { Name = var.crawler_names[capa] }
      ResultSelector = { "estado.$" = "$.Crawler.State" }
      ResultPath     = "$.crawler"
      Retry          = local.reintentos
      Catch          = local.capturar_falla["Catalogar${title(capa)}"]
      Next           = "${title(capa)}Listo"
    }
    "${title(capa)}Listo" = {
      Type    = "Choice"
      Choices = [{ Variable = "$.crawler.estado", StringEquals = "READY", Next = siguiente }]
      Default = "Esperar${title(capa)}"
    }
  }]...)

  definicion = {
    Comment = "pipeline_retail: lleva un lote de landing a Neon dw, a demanda. Entrada: ver README (Orquestación)."
    StartAt = "LeerControl"
    States = merge(local.estados_crawler, {
      # 1. Si el lote ya se procesó con éxito, no se repite
      LeerControl = {
        Type       = "Task"
        Resource   = "arn:aws:states:::dynamodb:getItem"
        Parameters = { TableName = aws_dynamodb_table.control.name, Key = { lote = { "S.$" = "$.lote" } } }
        ResultPath = "$.control"
        Retry      = local.reintentos
        Next       = "LoteConocido"
      }
      # Sin fila en etl_control (lote nuevo) no hay Item: se pregunta primero si existe
      LoteConocido = {
        Type    = "Choice"
        Choices = [{ Variable = "$.control.Item.estado.S", IsPresent = true, Next = "YaProcesado" }]
        Default = "RegistrarInicio"
      }
      YaProcesado = {
        Type    = "Choice"
        Choices = [{ Variable = "$.control.Item.estado.S", StringEquals = "EXITOSO", Next = "LoteYaProcesado" }]
        Default = "RegistrarInicio"
      }
      LoteYaProcesado = { Type = "Succeed", Comment = "El lote ya está en etl_control como EXITOSO" }
      RegistrarInicio = {
        Type     = "Task"
        Resource = "arn:aws:states:::dynamodb:putItem"
        Parameters = {
          TableName = aws_dynamodb_table.control.name
          Item = {
            lote          = { "S.$" = "$.lote" }
            estado        = { S = "EN_PROCESO" }
            fecha_ingesta = { "S.$" = "$.fecha_ingesta" }
            ejecucion     = { "S.$" = "$$.Execution.Id" }
            inicio        = { "S.$" = "$$.Execution.StartTime" }
          }
        }
        ResultPath = null
        Retry      = local.reintentos
        Next       = "EsCargaFull"
      }
      # 2. Solo la carga inicial extrae Neon; los lotes ya están en landing (scripts/upload_lotes.py)
      EsCargaFull = {
        Type    = "Choice"
        Choices = [{ Variable = "$.full", BooleanEquals = true, Next = "ExtraerNeon" }]
        Default = "CatalogarLanding"
      }
      ExtraerNeon = merge(local.tarea_glue["job_extract_neon"], {
        Parameters = {
          JobName   = var.job_names["job_extract_neon"]
          Arguments = { "--fecha_ingesta.$" = "$.fecha_ingesta" }
        }
        Catch = local.capturar_falla["ExtraerNeon"]
        Next  = "CatalogarLanding"
      })
      # 3. Bronze: un job por cada carga de la entrada (fuente, lote y entidades), de a 2 a la vez
      ToBronze = {
        Type           = "Map"
        ItemsPath      = "$.cargas_bronze"
        MaxConcurrency = 2
        ItemSelector = {
          "carga.$"         = "$$.Map.Item.Value"
          "fecha_ingesta.$" = "$.fecha_ingesta"
        }
        ItemProcessor = {
          ProcessorConfig = { Mode = "INLINE" }
          StartAt         = "CargaABronze"
          States = {
            CargaABronze = merge(local.tarea_glue["job_to_bronze"], {
              Parameters = {
                JobName = var.job_names["job_to_bronze"]
                Arguments = {
                  "--fecha_ingesta.$" = "$.fecha_ingesta"
                  "--fuente.$"        = "$.carga.fuente"
                  "--lote.$"          = "$.carga.lote"
                  "--entidades.$"     = "$.carga.entidades"
                }
              }
              End = true
            })
          }
        }
        ResultPath = null
        Catch      = local.capturar_falla["ToBronze"]
        Next       = "CatalogarBronze"
      }
      # 4. silver -> gold -> Neon dw
      ToSilver = merge(local.tarea_glue["job_to_silver"], {
        Parameters = { JobName = var.job_names["job_to_silver"], Arguments = { "--lotes.$" = "$.lotes_silver" } }
        Catch      = local.capturar_falla["ToSilver"]
        Next       = "ToGold"
      })
      ToGold = merge(local.tarea_glue["job_to_gold"], {
        Parameters = { JobName = var.job_names["job_to_gold"] }
        Catch      = local.capturar_falla["ToGold"]
        Next       = "LoadServing"
      })
      LoadServing = merge(local.tarea_glue["job_gold_to_neon"], {
        Parameters = { JobName = var.job_names["job_gold_to_neon"] }
        Catch      = local.capturar_falla["LoadServing"]
        Next       = "Registrar"
      })
      # 5. Lote OK
      Registrar = {
        Type     = "Task"
        Resource = "arn:aws:states:::dynamodb:updateItem"
        Parameters = {
          TableName                 = aws_dynamodb_table.control.name
          Key                       = { lote = { "S.$" = "$.lote" } }
          UpdateExpression          = "SET estado = :estado, fin = :fin"
          ExpressionAttributeValues = { ":estado" = { S = "EXITOSO" }, ":fin" = { "S.$" = "$$.State.EnteredTime" } }
        }
        ResultPath = null
        Retry      = local.reintentos
        Next       = "Exito"
      }
      Exito = { Type = "Succeed" }
      # Falla: se guarda el paso y el error en etl_control (detalle_error: "error" es palabra reservada de DynamoDB) y la ejecución termina en Fail
      RegistrarFalla = {
        Type     = "Task"
        Resource = "arn:aws:states:::dynamodb:updateItem"
        Parameters = {
          TableName        = aws_dynamodb_table.control.name
          Key              = { lote = { "S.$" = "$.lote" } }
          UpdateExpression = "SET estado = :estado, paso_fallido = :paso, detalle_error = :error, fin = :fin"
          ExpressionAttributeValues = {
            ":estado" = { S = "FALLIDO" }
            ":paso"   = { "S.$" = "$.paso_fallido" }
            ":error"  = { "S.$" = "States.JsonToString($.error)" }
            ":fin"    = { "S.$" = "$$.State.EnteredTime" }
          }
        }
        ResultPath = null
        Next       = "PipelineFallido"
      }
      PipelineFallido = { Type = "Fail", Error = "PipelineFallido", Cause = "Ver paso_fallido y detalle_error en etl_control" }
      }, {
      for paso in keys(local.capturar_falla) : "Falla${paso}" => {
        Type       = "Pass"
        Result     = paso
        ResultPath = "$.paso_fallido"
        Next       = "RegistrarFalla"
      }
    })
  }
}

# ---------- Tabla de control: una fila por lote procesado ----------
resource "aws_dynamodb_table" "control" {
  name         = "${var.project}_etl_control"
  billing_mode = "PAY_PER_REQUEST" # sin capacidad reservada: cuesta solo lo que se usa (centavos)
  hash_key     = "lote"

  attribute {
    name = "lote"
    type = "S"
  }
}

# ---------- Rol de Step Functions: solo estos jobs, estos crawlers y esta tabla ----------
data "aws_iam_policy_document" "asumir_rol" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["states.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "pipeline" {
  name               = "${var.project}-pipeline-retail-role"
  assume_role_policy = data.aws_iam_policy_document.asumir_rol.json
}

data "aws_iam_policy_document" "pipeline" {
  statement {
    sid       = "CorrerJobsDeGlue"
    actions   = ["glue:StartJobRun", "glue:GetJobRun", "glue:GetJobRuns", "glue:BatchStopJobRun"]
    resources = [for nombre in values(var.job_names) : "arn:aws:glue:${local.region}:${local.cuenta}:job/${nombre}"]
  }
  statement {
    sid       = "CorrerCrawlers"
    actions   = ["glue:StartCrawler", "glue:GetCrawler"]
    resources = [for nombre in values(var.crawler_names) : "arn:aws:glue:${local.region}:${local.cuenta}:crawler/${nombre}"]
  }
  statement {
    sid       = "TablaDeControl"
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.control.arn]
  }
}

resource "aws_iam_role_policy" "pipeline" {
  name   = "${var.project}-pipeline-retail"
  role   = aws_iam_role.pipeline.id
  policy = data.aws_iam_policy_document.pipeline.json
}

# ---------- Máquina de estados ----------
resource "aws_sfn_state_machine" "pipeline" {
  name       = "pipeline_retail"
  role_arn   = aws_iam_role.pipeline.arn
  definition = jsonencode(local.definicion)
}

output "state_machine_arn" { value = aws_sfn_state_machine.pipeline.arn }
output "control_table_name" { value = aws_dynamodb_table.control.name }
