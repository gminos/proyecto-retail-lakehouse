"""
Lambda de la API del tablero Ceiba (detrás de API Gateway HTTP API, payload 2.0).

Endpoints (consultas.ENDPOINTS): uno por archivo de web/public/data/mock/, con la misma forma.
  GET /ventas/tienda-mes-canal   ventas_tienda_mes_canal.json
  GET /ventas/categoria-mes      ventas_categoria_mes.json
  GET /ventas/marca-mes          ventas_marca_mes.json
  GET /ventas/dia-hora           ventas_dia_hora.json
  GET /pagos/tienda-mes-medio    pagos_tienda_mes_medio.json
  GET /metas/tienda-mes          metas_tienda_mes.json
  GET /tiendas                   tiendas.json
  GET /zonas                     zonas.json
  GET /canales                   canales.json
  GET /medios-pago               medios_pago.json
  GET /festivos                  festivos.json
  GET /horarios-vigentes         horarios_vigentes.json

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
from functools import partial

import psycopg

import conexion_dw
import consultas

logger = logging.getLogger("ceiba.api")
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

ENCABEZADOS_JSON = {"Content-Type": "application/json; charset=utf-8"}
MENSAJE_ERROR_INTERNO = "Error interno del servidor"

# (método, ruta) -> función que recibe la conexión y devuelve las filas
RUTAS = {("GET", ruta): partial(consultas.consultar, endpoint.sql) for ruta, endpoint in consultas.ENDPOINTS.items()}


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
