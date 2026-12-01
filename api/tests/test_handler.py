"""
Pruebas unitarias de la Lambda, sin base de datos ni AWS.

  uv run --no-project --with "psycopg[binary]" --with boto3 --with pytest pytest api/tests -q
"""
import json
import sys
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import conexion_dw  # noqa: E402
import consultas  # noqa: E402
import handler  # noqa: E402

CAMPOS_DEL_MOCK = ["cod_tienda", "mes", "cod_canal", "venta_total", "venta_neta", "facturas", "unidades"]


def evento(metodo: str, ruta: str) -> dict:
    return {"version": "2.0", "rawPath": ruta, "requestContext": {"http": {"method": metodo, "path": ruta}}}


class CursorFalso:
    def __init__(self, filas):
        self.filas = filas

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql):
        pass

    def fetchall(self):
        return self.filas


class ConexionFalsa:
    def __init__(self, filas):
        self.filas = filas

    def cursor(self):
        return CursorFalso(self.filas)


@pytest.fixture
def filas_de_postgres():
    return [{"cod_tienda": "ACA001", "mes": "2025-01", "cod_canal": "TIE", "venta_total": Decimal("16676646.40"),
             "venta_neta": Decimal("14271340.60"), "facturas": 101, "unidades": Decimal("469.06")},
            {"cod_tienda": "ACA001", "mes": "2025-01", "cod_canal": "APP", "venta_total": Decimal("4030904.00"),
             "venta_neta": Decimal("3441991.00"), "facturas": 8, "unidades": Decimal("76.00")}]


def test_ventas_tienda_mes_canal_devuelve_la_forma_del_mock(monkeypatch, filas_de_postgres):
    monkeypatch.setattr(conexion_dw, "obtener_conexion", lambda: ConexionFalsa(filas_de_postgres))

    respuesta = handler.lambda_handler(evento("GET", "/ventas/tienda-mes-canal"), None)

    assert respuesta["statusCode"] == 200
    assert respuesta["headers"]["Content-Type"].startswith("application/json")
    cuerpo = json.loads(respuesta["body"])
    assert [list(fila) for fila in cuerpo] == [CAMPOS_DEL_MOCK, CAMPOS_DEL_MOCK]
    assert cuerpo[0] == {"cod_tienda": "ACA001", "mes": "2025-01", "cod_canal": "TIE", "venta_total": 16676646,
                         "venta_neta": 14271341, "facturas": 101, "unidades": 469.06}
    assert cuerpo[1]["unidades"] == 76 and isinstance(cuerpo[1]["unidades"], int)


def test_los_campos_coinciden_con_el_archivo_mock():
    ruta_mock = Path(__file__).resolve().parents[2] / "web/public/data/mock/ventas_tienda_mes_canal.json"
    primera_fila_mock = json.loads(ruta_mock.read_text(encoding="utf-8"))[0]
    assert list(primera_fila_mock) == CAMPOS_DEL_MOCK


def test_ruta_desconocida_responde_404(monkeypatch):
    monkeypatch.setattr(conexion_dw, "obtener_conexion", lambda: pytest.fail("no debe conectarse"))

    respuesta = handler.lambda_handler(evento("GET", "/ventas/otra"), None)

    assert respuesta["statusCode"] == 404


def test_metodo_distinto_de_get_responde_404():
    respuesta = handler.lambda_handler(evento("POST", "/ventas/tienda-mes-canal"), None)
    assert respuesta["statusCode"] == 404


def test_barra_final_en_la_ruta_se_acepta(monkeypatch, filas_de_postgres):
    monkeypatch.setattr(conexion_dw, "obtener_conexion", lambda: ConexionFalsa(filas_de_postgres))
    respuesta = handler.lambda_handler(evento("GET", "/ventas/tienda-mes-canal/"), None)
    assert respuesta["statusCode"] == 200


def test_error_de_base_responde_500_sin_detalles(monkeypatch):
    detalle_secreto = 'relation "gold.fact_venta_linea" does not exist en ep-secreto.neon.tech'

    def consulta_que_falla(conexion):
        raise psycopg.errors.UndefinedTable(detalle_secreto)

    monkeypatch.setitem(handler.RUTAS, ("GET", "/ventas/tienda-mes-canal"), consulta_que_falla)
    monkeypatch.setattr(conexion_dw, "obtener_conexion", lambda: ConexionFalsa([]))

    respuesta = handler.lambda_handler(evento("GET", "/ventas/tienda-mes-canal"), None)

    assert respuesta["statusCode"] == 500
    assert json.loads(respuesta["body"]) == {"error": "Error interno del servidor"}
    assert "gold" not in respuesta["body"] and "neon" not in respuesta["body"]


def test_conexion_caida_se_reintenta_una_vez(monkeypatch, filas_de_postgres):
    intentos = []

    def consulta_que_falla_la_primera_vez(conexion):
        intentos.append(1)
        if len(intentos) == 1:
            raise psycopg.OperationalError("server closed the connection unexpectedly")
        return consultas.ventas_tienda_mes_canal(conexion)

    monkeypatch.setitem(handler.RUTAS, ("GET", "/ventas/tienda-mes-canal"), consulta_que_falla_la_primera_vez)
    monkeypatch.setattr(conexion_dw, "obtener_conexion", lambda: ConexionFalsa(filas_de_postgres))

    respuesta = handler.lambda_handler(evento("GET", "/ventas/tienda-mes-canal"), None)

    assert respuesta["statusCode"] == 200
    assert len(intentos) == 2


def test_secreto_sin_tls_se_rechaza(monkeypatch):
    class SecretsManagerFalso:
        def get_secret_value(self, SecretId):
            return {"SecretString": json.dumps({"host": "h", "dbname": "d", "username": "u", "password": "p",
                                                "sslmode": "disable"})}

    monkeypatch.setattr(conexion_dw.boto3, "client", lambda servicio: SecretsManagerFalso())
    with pytest.raises(ValueError, match="TLS"):
        conexion_dw.leer_datos_conexion("ceiba/neon-dw-api")
