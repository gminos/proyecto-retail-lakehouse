variable "region" {
  type    = string
  default = "us-east-2"
}

variable "project" {
  description = "Prefijo de todos los recursos"
  type        = string
  default     = "ceiba"
}

variable "alert_email" {
  description = "Correo que recibe las alertas de presupuesto. Se pasa por TF_VAR_alert_email."
  type        = string
}

variable "api_origen_permitido" {
  description = "Único origen al que CORS deja llamar la API (el tablero en Vercel)"
  type        = string
  default     = "https://ceiba-tablero.vercel.app"
}

variable "api_limite_solicitudes_por_segundo" {
  description = "Throttling de la API: solicitudes por segundo sostenidas"
  type        = number
  default     = 10
}

variable "api_limite_rafaga" {
  description = "Throttling de la API: máximo de solicitudes en una ráfaga"
  type        = number
  default     = 20
}

variable "zona_horaria" {
  description = "Zona horaria del negocio: anio/mes de las ventas, fechas y horas de gold"
  type        = string
  default     = "America/Bogota"
}

variable "entidades_neon" {
  description = "Tablas del esquema retail que se extraen a landing"
  type        = list(string)
  default = [
    "factura", "detalle_factura", "pago_factura", "cliente",
    "tienda", "horario_tienda", "caja",
    "producto", "precio_producto",
    "zona_comercial", "categoria", "marca", "canal_venta", "medio_pago",
  ]
}

variable "entidades_catalogo" {
  description = "Catálogos .xlsx del Drive convertidos a CSV"
  type        = list(string)
  default     = ["divipola_geografia", "festivos_colombia", "metas_venta"]
}
