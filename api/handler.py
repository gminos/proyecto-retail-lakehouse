"""
Lambda de la API del tablero Ceiba (detrás de API Gateway HTTP API, payload 2.0).

Endpoints:
  GET /ventas/tienda-mes-canal   misma forma que web/public/data/mock/ventas_tienda_mes_canal.json

Variables de entorno:
  NEON_DW_SECRET_NAME   secreto con la conexión de solo lectura (por defecto ceiba/neon-dw-api)
  LOG_LEVEL             nivel de logging (por defecto INFO)

Errores: 404 si la ruta no existe y 500 con un mensaje genérico ante cualquier falla. El detalle
(incluidos los errores de la base) solo queda en CloudWatch, nunca en la respuesta.
CORS y throttling se configuran en API Gateway (#33).
"""
import json
import logging
import os

import psycopg

import conexion_dw
import consultas

logger = logging.getLogger("ceiba.api")
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

ENCABEZADOS_JSON = {"Content-Type": "application/json; charset=utf-8"}
MENSAJE_ERROR_INTERNO = "Error interno del servidor"

RUTAS = {
    ("GET", "/ventas/tienda-mes-canal"): consultas.ventas_tienda_mes_canal,
}


def respuesta_json(codigo_estado: int, cuerpo) -> dict:
    return {
        "statusCode": codigo_estado,
        "headers": ENCABEZADOS_JSON,
        "body": json.dumps(cuerpo, ensure_ascii=False, separators=(",", ":")),
    }


def metodo_y_ruta(evento: dict) -> tuple[str, str]:
    """Saca el método y la ruta del evento de API Gateway HTTP API (payload 2.0)."""
    http = evento.get("requestContext", {}).get("http", {})
    metodo = http.get("method", "").upper()
    ruta = (evento.get("rawPath") or http.get("path") or "").rstrip("/") or "/"
    return metodo, ruta


def ejecutar_consulta(consulta):
    """Ejecuta la consulta; si la conexión guardada estaba caída, reintenta una vez con una nueva."""
    try:
        return consulta(conexion_dw.obtener_conexion())
    except psycopg.OperationalError:
        logger.warning("La conexión a Neon dw falló, se reintenta con una nueva", exc_info=True)
        conexion_dw.descartar_conexion()
        return consulta(conexion_dw.obtener_conexion())


def lambda_handler(evento, contexto):
    metodo, ruta = metodo_y_ruta(evento)
    consulta = RUTAS.get((metodo, ruta))
    if consulta is None:
        logger.info("Ruta no encontrada: %s %s", metodo, ruta)
        return respuesta_json(404, {"error": "Ruta no encontrada"})

    try:
        filas = ejecutar_consulta(consulta)
    except Exception:
        # logger.exception deja la traza en CloudWatch; al cliente solo le llega el mensaje genérico.
        logger.exception("Falló %s %s", metodo, ruta)
        conexion_dw.descartar_conexion()
        return respuesta_json(500, {"error": MENSAJE_ERROR_INTERNO})

    logger.info("%s %s: %d filas", metodo, ruta, len(filas))
    return respuesta_json(200, filas)
