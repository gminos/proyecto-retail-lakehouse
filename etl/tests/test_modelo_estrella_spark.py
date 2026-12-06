"""Pruebas con Spark de las dimensiones de gold que usa la API (tienda, festivos y horarios).
Necesitan Java y PySpark:

uv run --no-project --with pytest --with "pyspark>=4.0,<4.2" pytest etl/tests

Sin PySpark se saltan.
"""
from datetime import date
from decimal import Decimal

import pytest

pytest.importorskip("pyspark")

from pyspark.sql import SparkSession

from comun.modelo_estrella import (
    construir_dim_festivo,
    construir_dim_horario_tienda,
    construir_dim_tienda,
)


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


def test_dim_tienda_guarda_las_coordenadas_del_municipio(spark):
    tiendas = spark.createDataFrame(
        [("LOR001", "Lorica", "SUPER", "ZCAR", "23417", "Lorica", "Córdoba", "Caribe",
          Decimal("9.239000"), Decimal("-75.814000"), True, Decimal("1000.00"), "A", date(2015, 1, 1), None)],
        "cod_tienda string, nombre string, formato string, cod_zona string, cod_municipio_dane string, "
        "nombre_municipio string, nombre_departamento string, region string, latitud decimal(9,6), "
        "longitud decimal(9,6), coordenadas_imputadas boolean, area_venta_m2 decimal(10,2), estado string, "
        "fecha_apertura date, fecha_cierre date",
    )
    zonas = spark.createDataFrame([("ZCAR", "Caribe")], "cod_zona string, nombre string")
    municipios = spark.createDataFrame(
        [("23417", Decimal("9.239000"), Decimal("-75.814000")), ("05001", Decimal("6.2"), Decimal("-75.5"))],
        "cod_municipio_dane string, latitud decimal(9,6), longitud decimal(9,6)",
    )

    (tienda,) = construir_dim_tienda(tiendas, zonas, municipios).collect()

    assert tienda["nombre_zona"] == "Caribe"
    assert tienda["latitud_municipio"] == Decimal("9.239000")
    assert tienda["longitud_municipio"] == Decimal("-75.814000")
    assert tienda["coordenadas_imputadas"] is True


def test_dim_festivo_conserva_dos_festivos_el_mismo_dia(spark):
    festivos = spark.createDataFrame(
        [(date(2025, 6, 30), "San Pedro y San Pablo", "Traslado"), (date(2025, 6, 30), "Sagrado Corazón", "Movil")],
        "fecha date, nombre string, tipo string",
    )

    filas = construir_dim_festivo(festivos, "yyyyMMdd").orderBy("nombre").collect()

    assert [(f["fecha_key"], f["nombre"], f["tipo"]) for f in filas] == [
        (20250630, "Sagrado Corazón", "Movil"), (20250630, "San Pedro y San Pablo", "Traslado")]


def test_dim_horario_tienda_solo_el_vigente_y_de_tiendas_que_existen(spark):
    horarios = spark.createDataFrame(
        [
            ("BOG001", 1, date(2024, 1, 1), date(2025, 12, 31), "08:00", "20:00", False),  # ya no rige
            ("BOG001", 1, date(2026, 1, 1), None, "07:00", "21:00", False),
            ("BOG001", 2, date(2024, 1, 1), None, "07:00", "21:00", False),
            ("BOG001", 2, date(2026, 9, 1), None, None, None, True),  # dos abiertos: gana el más reciente
            ("BOG099", 1, date(2024, 1, 1), None, "07:00", "21:00", False),  # tienda que no existe
        ],
        "cod_tienda string, dia_semana int, vigente_desde date, vigente_hasta date, hora_apertura string, "
        "hora_cierre string, es_24h boolean",
    )
    tiendas = spark.createDataFrame([("BOG001",)], "cod_tienda string")

    filas = construir_dim_horario_tienda(horarios, tiendas).orderBy("dia_semana").collect()

    assert [(f["dia_semana"], f["hora_apertura"], f["hora_cierre"], f["es_24h"]) for f in filas] == [
        (1, "07:00", "21:00", False), (2, None, None, True)]
    assert len({f["tienda_key"] for f in filas}) == 1
