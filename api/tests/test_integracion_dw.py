"""
Prueba de punta a punta contra una base con la estrella provisional cargada por
scripts/cargar_dw_provisional.py: el endpoint debe devolver exactamente el archivo mock.

Se salta si no está DW_PRUEBA_URL. Ejemplo con Postgres en Docker:
  docker run -d --name dw-prueba -e POSTGRES_PASSWORD=postgres -p 5432:5432 postgres:17
  export DW_PRUEBA_URL=postgresql://postgres:postgres@localhost:5432/postgres
  NEON_DW_URL=$DW_PRUEBA_URL uv run --no-project --with "psycopg[binary]" python scripts/cargar_dw_provisional.py
  uv run --no-project --with "psycopg[binary]" --with boto3 --with pytest pytest api/tests -q
"""
import json
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import conexion_dw  # noqa: E402
import handler  # noqa: E402

URL_PRUEBA = os.environ.get("DW_PRUEBA_URL")


@pytest.mark.skipif(not URL_PRUEBA, reason="Sin DW_PRUEBA_URL no hay base para la prueba de punta a punta")
def test_endpoint_devuelve_el_mismo_json_que_el_mock(monkeypatch):
    url = urlparse(URL_PRUEBA)
    datos_locales = {"host": url.hostname, "port": url.port or 5432, "dbname": url.path.lstrip("/"),
                     "username": url.username, "password": url.password, "sslmode": "disable"}
    # En local no hay Secrets Manager ni TLS: se reemplaza solo la lectura del secreto.
    monkeypatch.setattr(conexion_dw, "_datos_conexion", datos_locales)
    conexion_dw.descartar_conexion()

    respuesta = handler.lambda_handler(
        {"rawPath": "/ventas/tienda-mes-canal", "requestContext": {"http": {"method": "GET"}}}, None)

    assert respuesta["statusCode"] == 200
    ruta_mock = Path(__file__).resolve().parents[2] / "web/public/data/mock/ventas_tienda_mes_canal.json"
    assert json.loads(respuesta["body"]) == json.loads(ruta_mock.read_text(encoding="utf-8"))
    conexion_dw.descartar_conexion()
