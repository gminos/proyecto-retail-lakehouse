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
