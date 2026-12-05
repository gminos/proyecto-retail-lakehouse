"""SQL de la carga de gold a Neon dw. Sin Spark: se prueba con pytest (etl/tests/)."""


def construir_sql_upsert(
    esquema_destino: str, esquema_paso: str, tabla: str, columnas: list[str], llave: list[str]
) -> str:
    """INSERT ... ON CONFLICT (llave) DO UPDATE desde la tabla de paso. Solo actualiza las filas que
    cambiaron (IS DISTINCT FROM), así una segunda corrida con los mismos datos no reescribe nada."""
    lista_columnas = ", ".join(columnas)
    columnas_no_llave = [columna for columna in columnas if columna not in llave]
    asignaciones = ", ".join(f"{columna} = excluded.{columna}" for columna in columnas_no_llave)
    valores_actuales = ", ".join(f"destino.{columna}" for columna in columnas_no_llave)
    valores_nuevos = ", ".join(f"excluded.{columna}" for columna in columnas_no_llave)
    return (
        f"insert into {esquema_destino}.{tabla} as destino ({lista_columnas}) "
        f"select {lista_columnas} from {esquema_paso}.{tabla} "
        f"on conflict ({', '.join(llave)}) do update set {asignaciones} "
        f"where (row({valores_actuales})) is distinct from (row({valores_nuevos}))"
    )


def construir_sql_borrar_filas_que_ya_no_estan(
    esquema_destino: str, esquema_paso: str, tabla: str, llave: list[str], filtro: str = "true"
) -> str:
    """Borra de Neon dw las filas (dentro del filtro) que no están en la tabla de paso. Así sale de
    Neon, por ejemplo, una factura que se anuló después de cargada."""
    cruce = " and ".join(f"origen.{columna} = destino.{columna}" for columna in llave)
    return (
        f"delete from {esquema_destino}.{tabla} destino where {filtro} "
        f"and not exists (select 1 from {esquema_paso}.{tabla} origen where {cruce})"
    )


def construir_filtro_de_un_mes_por_llave_de_fecha(anio: int, mes: int) -> str:
    """fecha_key es AAAAMMDD: un mes va de AAAAMM00 a AAAAMM99."""
    desde = anio * 10000 + mes * 100
    return f"destino.fecha_key between {desde} and {desde + 99}"


def construir_sql_borrar_meses_que_ya_no_estan(esquema_destino: str, tabla: str, meses: list[tuple[int, int]]) -> str:
    """Borra los meses (fecha_key / 100 = AAAAMM) que quedaron en Neon pero ya no existen en gold."""
    meses_aaaamm = ", ".join(str(anio * 100 + mes) for anio, mes in meses) or "0"
    return f"delete from {esquema_destino}.{tabla} where fecha_key / 100 not in ({meses_aaaamm})"
