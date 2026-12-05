"""Pruebas con Spark de la lectura de lote_03 (CSV regional) en silver. Necesitan Java y PySpark:

uv run --no-project --with pytest --with "pyspark>=4.0,<4.2" pytest etl/tests

Sin PySpark se saltan. Glue 5.0 usa Spark 3.5; en local se corre con ANSI apagado, como en Glue.
"""
from datetime import date
from decimal import Decimal

import pytest

pytest.importorskip("pyspark")

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from comun.entidades_silver import ESTADOS_FACTURA_ESCRITOS_COMPLETOS
from comun.limpieza import (
    convertir_texto_a_decimal,
    convertir_texto_a_entero,
    convertir_texto_a_fecha,
    convertir_texto_a_marca_tiempo_utc,
    dejar_nulo_si_es_consumidor_final,
    extraer_hora_del_dia,
    reemplazar_por_valor_equivalente,
)
from comun.transformaciones_silver import pasar_columnas_a_los_nombres_de_silver

CON_ZONA = ["yyyy-MM-dd HH:mm:ssX", "yyyy-MM-dd'T'HH:mm:ssX"]
SIN_ZONA = ["dd/MM/yyyy HH:mm:ss", "dd/MM/yyyy HH:mm", "HH:mm:ss"]
ZONA = "America/Bogota"


@pytest.fixture(scope="module")
def spark():
    sesion = (
        SparkSession.builder.master("local[1]")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.ansi.enabled", "false")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )
    yield sesion
    sesion.stop()


def convertir(spark, valores, expresion):
    return [fila[0] for fila in spark.createDataFrame([(v,) for v in valores], "v string").select(expresion).collect()]


def test_numeros_con_coma_decimal_y_con_punto(spark):
    valores = ["1.234,50", "1700,00", "292690.00", "", None]
    assert convertir(spark, valores, convertir_texto_a_decimal("v")) == [
        Decimal("1234.50"), Decimal("1700.00"), Decimal("292690.00"), None, None,
    ]
    assert convertir(spark, ["1,000", "2.000", "0,5"], convertir_texto_a_decimal("v", 12, 3)) == [
        Decimal("1.000"), Decimal("2.000"), Decimal("0.500"),
    ]
    assert convertir(spark, ["12", "12.000", "12,000"], convertir_texto_a_entero("v")) == [12, 12, 12]


def test_fechas_iso_y_regionales(spark):
    assert convertir(spark, ["2026-09-05", "05/09/2026", "2025-06-08 00:00:00"],
                     convertir_texto_a_fecha("v", ["yyyy-MM-dd", "dd/MM/yyyy"])) == [
        date(2026, 9, 5), date(2026, 9, 5), date(2025, 6, 8),
    ]


def test_marca_tiempo_sin_zona_es_hora_local(spark):
    instante = convertir_texto_a_marca_tiempo_utc("v", CON_ZONA, SIN_ZONA, ZONA)
    # Se compara como texto en la zona de la sesión (UTC): collect() lo pasaría a la hora del equipo.
    # Bogotá es UTC-5.
    assert convertir(spark, ["2026-07-12 17:04:06-05", "01/09/2026 20:21:25", "01/09/2026 20:21"],
                     F.date_format(instante, "yyyy-MM-dd HH:mm:ss")) == [
        "2026-07-12 22:04:06", "2026-09-02 01:21:25", "2026-09-02 01:21:00",
    ]


def test_hora_del_horario_no_cambia_de_zona(spark):
    assert convertir(spark, ["1970-01-01 07:00:00Z", "07:00:00", "21:30:00"],
                     extraer_hora_del_dia("v", CON_ZONA + SIN_ZONA, "HH:mm")) == ["07:00", "07:00", "21:30"]


def test_estado_escrito_completo(spark):
    assert convertir(spark, ["EMITIDA", "ANULADA", "E", "A", "emitida"],
                     reemplazar_por_valor_equivalente("v", ESTADOS_FACTURA_ESCRITOS_COMPLETOS)) == [
        "E", "A", "E", "A", "E",
    ]


def test_consumidor_final_queda_sin_cliente(spark):
    datos = spark.createDataFrame(
        [("CC", "222222222222"), ("CC", "1020304050"), ("", "")], "tipo string, doc string"
    )
    filas = datos.select(
        dejar_nulo_si_es_consumidor_final("tipo", "doc", "222222222222"),
        dejar_nulo_si_es_consumidor_final("doc", "doc", "222222222222"),
    ).collect()
    assert [tuple(fila) for fila in filas] == [(None, None), ("CC", "1020304050"), (None, None)]


def test_columnas_de_lote_03_a_nombres_de_silver(spark):
    factura = spark.createDataFrame(
        [("CAL006", "1920", "01/09/2026", "20:16:55", "87968,00", "01/09/2026 20:21:25")],
        "tienda string, nro_factura string, fecha string, hora string, vr_total string, fecha_modificacion string",
    )
    fila = pasar_columnas_a_los_nombres_de_silver(factura, "factura").first().asDict()
    assert fila == {
        "cod_tienda": "CAL006", "numero": "1920", "total": "87968,00",
        "updated_at": "01/09/2026 20:21:25", "fecha_hora": "01/09/2026 20:16:55",
    }
    detalle = spark.createDataFrame([("BOG001", "1,000", "271,43")], "tienda string, cantidad string, iva string")
    assert pasar_columnas_a_los_nombres_de_silver(detalle, "detalle_factura").columns == [
        "cod_tienda", "cantidad", "iva_linea",
    ]
    # lote_01 ya usa los nombres de silver: no cambia (factura tiene "descuento" propio)
    lote_01 = spark.createDataFrame([("BOG001", "2310.00")], "cod_tienda string, descuento string")
    assert pasar_columnas_a_los_nombres_de_silver(lote_01, "factura").columns == ["cod_tienda", "descuento"]
