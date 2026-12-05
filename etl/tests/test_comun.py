"""Pruebas de las funciones de comun/ que no necesitan Spark.

uv run --no-project --with pytest pytest etl/tests
"""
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
