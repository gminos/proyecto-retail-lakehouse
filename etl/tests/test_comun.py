"""Pruebas de las funciones de comun/ que no necesitan Spark.

uv run --no-project --with pytest pytest etl/tests
"""
import re
from pathlib import Path

from comun.agregados_neon import AGREGADOS, construir_sentencias_para_refrescar_agregados
from comun.formato_csv import (
    CODIFICACION_LATIN1,
    CODIFICACION_UTF8,
    elegir_codificacion_por_contenido,
    elegir_separador_por_encabezado,
    extraer_encabezado,
)
from comun.nombres_columnas import (
    calcular_prioridad_del_lote,
    pasar_nombre_a_camel_case,
    pasar_nombre_a_snake_case,
)
from comun.parametros import (
    separar_lista_por_comas,
    separar_lista_por_separador,
    validar_fecha_ingesta,
)
from comun.sql_neon import (
    construir_filtro_de_un_mes_por_llave_de_fecha,
    construir_sql_borrar_filas_que_ya_no_estan,
    construir_sql_borrar_meses_que_ya_no_estan,
    construir_sql_upsert,
)


def test_snake_case_de_lote_02():
    assert pasar_nombre_a_snake_case("codTienda") == "cod_tienda"
    assert pasar_nombre_a_snake_case("clienteNumDoc") == "cliente_num_doc"
    assert pasar_nombre_a_snake_case("cod_tienda") == "cod_tienda"


def test_snake_case_de_lote_03_en_mayusculas():
    assert pasar_nombre_a_snake_case("NRO_FACTURA") == "nro_factura"
    assert pasar_nombre_a_snake_case("ES_24H") == "es_24h"
    assert pasar_nombre_a_snake_case("AREA_VENTA_M2") == "area_venta_m2"


def test_separador_del_csv_por_encabezado():
    assert elegir_separador_por_encabezado("cod_tienda,prefijo,numero") == ","
    assert elegir_separador_por_encabezado("TIENDA;PREFIJO;NRO_FACTURA") == ";"
    # una coma dentro de un nombre no confunde: gana el que más se repite
    assert elegir_separador_por_encabezado("A;B;C,D;E") == ";"


def test_codificacion_del_csv_por_contenido():
    texto = "NOMBRE;APELLIDOS\nYuliana;Suárez Díaz\n"
    assert elegir_codificacion_por_contenido([texto.encode("utf-8")]) == CODIFICACION_UTF8
    assert elegir_codificacion_por_contenido([texto.encode("latin-1")]) == CODIFICACION_LATIN1
    # una tilde partida entre dos bloques sigue siendo UTF-8 válido
    en_utf8 = "Suárez".encode()
    assert elegir_codificacion_por_contenido([en_utf8[:3], en_utf8[3:]]) == CODIFICACION_UTF8


def test_encabezado_sin_bom_ni_fin_de_linea():
    assert extraer_encabezado("\ufeffA;B\r\n1;2".encode(), CODIFICACION_UTF8) == "A;B"


def test_camel_case_ida_y_vuelta():
    for nombre in ["precio_unitario", "descuento_linea", "sku", "num_autorizacion"]:
        assert pasar_nombre_a_snake_case(pasar_nombre_a_camel_case(nombre)) == nombre
    assert pasar_nombre_a_camel_case("precio_unitario") == "precioUnitario"


def test_prioridad_del_lote_sigue_el_orden_de_llegada():
    assert calcular_prioridad_del_lote("full_inicial") == 0
    assert calcular_prioridad_del_lote("catalogos_inicial") == 0
    assert calcular_prioridad_del_lote("lote_01") == 1
    assert calcular_prioridad_del_lote("lote_03") == 3


def test_upsert_solo_actualiza_filas_que_cambiaron():
    sql = construir_sql_upsert("gold", "carga", "dim_canal", ["canal_key", "nombre", "es_digital"], ["canal_key"])
    assert sql == (
        "insert into gold.dim_canal as destino (canal_key, nombre, es_digital) "
        "select canal_key, nombre, es_digital from carga.dim_canal "
        "on conflict (canal_key) do update set nombre = excluded.nombre, es_digital = excluded.es_digital "
        "where (row(destino.nombre, destino.es_digital)) is distinct from (row(excluded.nombre, excluded.es_digital))"
    )


def test_borrado_de_un_mes():
    filtro = construir_filtro_de_un_mes_por_llave_de_fecha(2026, 7)
    assert filtro == "destino.fecha_key between 20260700 and 20260799"
    sql = construir_sql_borrar_filas_que_ya_no_estan("gold", "carga", "fact_pago", ["factura_key", "secuencia"], filtro)
    assert sql == (
        "delete from gold.fact_pago destino where destino.fecha_key between 20260700 and 20260799 "
        "and not exists (select 1 from carga.fact_pago origen "
        "where origen.factura_key = destino.factura_key and origen.secuencia = destino.secuencia)"
    )


def test_borrado_de_meses_que_ya_no_estan():
    assert construir_sql_borrar_meses_que_ya_no_estan("gold", "fact_pago", [(2026, 6), (2026, 7)]) == (
        "delete from gold.fact_pago where fecha_key / 100 not in (202606, 202607)"
    )
    # Sin meses en gold se borra todo (ningún AAAAMM es 0)
    assert construir_sql_borrar_meses_que_ya_no_estan("gold", "fact_pago", []).endswith("not in (0)")


def test_refresco_de_agregados_borra_e_inserta_cada_tabla():
    sentencias = construir_sentencias_para_refrescar_agregados("gold")
    assert len(sentencias) == 2 * len(AGREGADOS)
    for (tabla, definicion), borrar, insertar in zip(AGREGADOS.items(), sentencias[::2], sentencias[1::2]):
        assert borrar == f"delete from gold.{tabla}"
        assert insertar.startswith(f"insert into gold.{tabla} ({', '.join(definicion['columnas'])}) ")
        assert "{esquema}" not in insertar and "\n" not in insertar


def test_agregados_tienen_las_columnas_del_esquema_de_neon():
    """Las columnas del INSERT deben existir, en el mismo orden, en el CREATE TABLE del esquema."""
    esquema = (Path(__file__).resolve().parents[1] / "sql/neon_dw_esquema.sql").read_text(encoding="utf-8")
    for tabla, definicion in AGREGADOS.items():
        cuerpo = re.search(rf"create table if not exists gold\.{tabla} \((.*?)\n\);", esquema, re.DOTALL)
        assert cuerpo, f"falta gold.{tabla} en neon_dw_esquema.sql"
        columnas = [linea.split()[0] for linea in cuerpo.group(1).strip().splitlines() if not linea.strip().startswith("--")]
        assert columnas == definicion["columnas"]


def test_separar_listas_de_parametros():
    assert separar_lista_por_comas("lote_01, lote_02,,") == ["lote_01", "lote_02"]
    assert separar_lista_por_separador("yyyy-MM-dd HH:mm:ssX|yyyy-MM-dd'T'HH:mm:ssX", "|") == [
        "yyyy-MM-dd HH:mm:ssX", "yyyy-MM-dd'T'HH:mm:ssX"
    ]


def test_fecha_ingesta_obligatoria_y_valida():
    import pytest

    assert validar_fecha_ingesta("2026-12-09") == "2026-12-09"
    for valor in ["auto", "", "09/12/2026", "2026-13-01"]:
        with pytest.raises(ValueError):
            validar_fecha_ingesta(valor)
