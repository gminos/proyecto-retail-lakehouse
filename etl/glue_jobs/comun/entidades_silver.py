"""
Definición de cada entidad de silver:
  columnas          nombre en silver -> expresión de limpieza sobre la columna de bronze
  llave_duplicidad  llave de negocio: dos filas con la misma llave son duplicadas y solo una queda
                    en silver (criterio en comun/deduplicacion.py; las demás van a la cuarentena)
  version           columna que decide qué versión gana; sin ella gana el lote más nuevo
  sigue_a_factura   detalle y pagos: solo entran las líneas de la versión ganadora de su factura
  particionada      partición por anio/mes de la venta

El orden del diccionario es el orden en que se procesan: tienda se cruza con DIVIPOLA, metas con
tienda, y detalle y pagos con factura.
"""
from comun.limpieza import (
    completar_codigo_dane_con_ceros,
    convertir_texto_a_booleano,
    convertir_texto_a_decimal,
    convertir_texto_a_entero,
    convertir_texto_a_fecha,
    convertir_texto_a_marca_tiempo_utc,
    dejar_nulo_si_es_consumidor_final,
    extraer_hora_del_dia,
    limpiar_texto_vacio_a_nulo,
    reemplazar_por_valor_equivalente,
)

# Llave de negocio de la factura: detalle y pagos la usan para seguir a su factura
LLAVE_FACTURA = ["cod_tienda", "prefijo", "numero"]

# Listas anidadas de lote_02/ventas.jsonl: campo de la factura -> entidad de silver
CAMPOS_ANIDADOS_EN_FACTURA = {"detalle": "detalle_factura", "pagos": "pago_factura"}

# lote_03 (CSV regional) nombra distinto algunas columnas. Ya en snake_case: nombre en lote_03 ->
# nombre en bronze de las demás fuentes. Solo se renombran si la columna de destino no existe.
COLUMNAS_CON_OTRO_NOMBRE = {
    "factura": {
        "tienda": "cod_tienda",
        "nro_factura": "numero",
        "caja": "num_caja",
        "canal": "cod_canal",
        "tipo_doc_cliente": "cliente_tipo_doc",
        "doc_cliente": "cliente_num_doc",
        "vr_bruto": "subtotal",
        "vr_descuento": "descuento",
        "vr_iva": "iva",
        "vr_total": "total",
        "fecha_modificacion": "updated_at",
    },
    "detalle_factura": {
        "tienda": "cod_tienda",
        "nro_factura": "numero",
        "descuento": "descuento_linea",
        "iva": "iva_linea",
        "total": "total_linea",
    },
    "pago_factura": {
        "tienda": "cod_tienda",
        "nro_factura": "numero",
        "medio_pago": "cod_medio_pago",
        "autorizacion": "num_autorizacion",
    },
}

# lote_03 escribe el estado de la factura completo; silver usa la letra, como Neon y lote_01
ESTADOS_FACTURA_ESCRITOS_COMPLETOS = {"EMITIDA": "E", "ANULADA": "A"}


def definir_entidades_silver(
    formatos_fecha: list[str],
    formatos_marca_tiempo: list[str],
    formatos_marca_tiempo_local: list[str],
    zona_horaria: str,
    formato_hora: str,
    documento_consumidor_final: str,
) -> dict[str, dict]:
    """Columnas de silver de cada entidad, con los formatos y valores que recibe el job."""

    def marca_tiempo(columna: str):
        return convertir_texto_a_marca_tiempo_utc(
            columna, formatos_marca_tiempo, formatos_marca_tiempo_local, zona_horaria
        )

    def hora_del_dia(columna: str):
        return extraer_hora_del_dia(columna, formatos_marca_tiempo + formatos_marca_tiempo_local, formato_hora)

    return {
        "divipola_geografia": {
            "columnas": {
                "cod_municipio_dane": completar_codigo_dane_con_ceros("codigo_municipio"),
                "nombre_municipio": limpiar_texto_vacio_a_nulo("nombre_municipio"),
                "cod_departamento": completar_codigo_dane_con_ceros("codigo_departamento", 2),
                "nombre_departamento": limpiar_texto_vacio_a_nulo("nombre_departamento"),
                "region": limpiar_texto_vacio_a_nulo("region"),
                "latitud": convertir_texto_a_decimal("latitud", 9, 6),
                "longitud": convertir_texto_a_decimal("longitud", 9, 6),
            },
            "llave_duplicidad": ["cod_municipio_dane"],
        },
        "festivos_colombia": {
            "columnas": {
                "fecha": convertir_texto_a_fecha("fecha", formatos_fecha),
                "nombre": limpiar_texto_vacio_a_nulo("nombre_del_festivo"),
                "tipo": limpiar_texto_vacio_a_nulo("tipo"),
            },
            # El 30-jun-2025 caen dos festivos (Sagrado Corazón y San Pedro y San Pablo): la fecha sola no es llave
            "llave_duplicidad": ["fecha", "nombre"],
        },
        "zona_comercial": {
            "columnas": {
                "cod_zona": limpiar_texto_vacio_a_nulo("cod_zona"),
                "nombre": limpiar_texto_vacio_a_nulo("nombre"),
                "gerente_zona": limpiar_texto_vacio_a_nulo("gerente_zona"),
                "activa": convertir_texto_a_booleano("activa"),
            },
            "llave_duplicidad": ["cod_zona"],
        },
        "categoria": {
            "columnas": {
                "cod_categoria": limpiar_texto_vacio_a_nulo("cod_categoria"),
                "nombre": limpiar_texto_vacio_a_nulo("nombre"),
                "cod_categoria_padre": limpiar_texto_vacio_a_nulo("cod_categoria_padre"),
                "nivel": convertir_texto_a_entero("nivel"),
            },
            "llave_duplicidad": ["cod_categoria"],
        },
        "marca": {
            "columnas": {
                "cod_marca": limpiar_texto_vacio_a_nulo("cod_marca"),
                "nombre": limpiar_texto_vacio_a_nulo("nombre"),
                "es_marca_propia": convertir_texto_a_booleano("es_marca_propia"),
                "pais_origen": limpiar_texto_vacio_a_nulo("pais_origen"),
            },
            "llave_duplicidad": ["cod_marca"],
        },
        "canal_venta": {
            "columnas": {
                "cod_canal": limpiar_texto_vacio_a_nulo("cod_canal"),
                "nombre": limpiar_texto_vacio_a_nulo("nombre"),
                "es_digital": convertir_texto_a_booleano("es_digital"),
            },
            "llave_duplicidad": ["cod_canal"],
        },
        "medio_pago": {
            "columnas": {
                "cod_medio_pago": limpiar_texto_vacio_a_nulo("cod_medio_pago"),
                "nombre": limpiar_texto_vacio_a_nulo("nombre"),
                "tipo": limpiar_texto_vacio_a_nulo("tipo"),
            },
            "llave_duplicidad": ["cod_medio_pago"],
        },
        "producto": {
            "columnas": {
                "sku": limpiar_texto_vacio_a_nulo("sku"),
                "ean13": limpiar_texto_vacio_a_nulo("ean13"),
                "descripcion": limpiar_texto_vacio_a_nulo("descripcion"),
                "cod_categoria": limpiar_texto_vacio_a_nulo("cod_categoria"),
                "cod_marca": limpiar_texto_vacio_a_nulo("cod_marca"),
                "unidad_medida": limpiar_texto_vacio_a_nulo("unidad_medida"),
                "contenido": convertir_texto_a_decimal("contenido", 12, 3),
                "es_granel": convertir_texto_a_booleano("es_granel"),
                "tarifa_iva": convertir_texto_a_decimal("tarifa_iva", 5, 2),
                "activo": convertir_texto_a_booleano("activo"),
                "fecha_creacion": convertir_texto_a_fecha("fecha_creacion", formatos_fecha),
            },
            "llave_duplicidad": ["sku"],
        },
        "precio_producto": {
            "columnas": {
                "sku": limpiar_texto_vacio_a_nulo("sku"),
                "cod_zona": limpiar_texto_vacio_a_nulo("cod_zona"),
                "vigente_desde": convertir_texto_a_fecha("vigente_desde", formatos_fecha),
                "vigente_hasta": convertir_texto_a_fecha("vigente_hasta", formatos_fecha),
                "precio_venta": convertir_texto_a_decimal("precio_venta"),
            },
            "llave_duplicidad": ["sku", "cod_zona", "vigente_desde"],
        },
        "caja": {
            "columnas": {
                "cod_tienda": limpiar_texto_vacio_a_nulo("cod_tienda"),
                "num_caja": convertir_texto_a_entero("num_caja"),
                "tipo": limpiar_texto_vacio_a_nulo("tipo"),
                "serial_equipo": limpiar_texto_vacio_a_nulo("serial_equipo"),
                "activa": convertir_texto_a_booleano("activa"),
            },
            "llave_duplicidad": ["cod_tienda", "num_caja"],
        },
        "horario_tienda": {
            "columnas": {
                "cod_tienda": limpiar_texto_vacio_a_nulo("cod_tienda"),
                "dia_semana": convertir_texto_a_entero("dia_semana"),
                "vigente_desde": convertir_texto_a_fecha("vigente_desde", formatos_fecha),
                "vigente_hasta": convertir_texto_a_fecha("vigente_hasta", formatos_fecha),
                "hora_apertura": hora_del_dia("hora_apertura"),
                "hora_cierre": hora_del_dia("hora_cierre"),
                "es_24h": convertir_texto_a_booleano("es_24h"),
            },
            "llave_duplicidad": ["cod_tienda", "dia_semana", "vigente_desde"],
        },
        "tienda": {
            "columnas": {
                "cod_tienda": limpiar_texto_vacio_a_nulo("cod_tienda"),
                "nombre": limpiar_texto_vacio_a_nulo("nombre"),
                "formato": limpiar_texto_vacio_a_nulo("formato"),
                "cod_zona": limpiar_texto_vacio_a_nulo("cod_zona"),
                "cod_municipio_dane": completar_codigo_dane_con_ceros("cod_municipio_dane"),
                "direccion": limpiar_texto_vacio_a_nulo("direccion"),
                "barrio": limpiar_texto_vacio_a_nulo("barrio"),
                "latitud": convertir_texto_a_decimal("latitud", 9, 6),
                "longitud": convertir_texto_a_decimal("longitud", 9, 6),
                "area_venta_m2": convertir_texto_a_decimal("area_venta_m2", 10, 2),
                "estado": limpiar_texto_vacio_a_nulo("estado"),
                "fecha_apertura": convertir_texto_a_fecha("fecha_apertura", formatos_fecha),
                "fecha_cierre": convertir_texto_a_fecha("fecha_cierre", formatos_fecha),
                "telefono": limpiar_texto_vacio_a_nulo("telefono"),
                "updated_at": marca_tiempo("updated_at"),
            },
            "llave_duplicidad": ["cod_tienda"],
            "version": "updated_at",
        },
        "metas_venta": {
            # Se pasa de una columna por mes (ene_25, feb_25, ...) a una fila por tienda y mes
            "columnas": {
                "cod_tienda": limpiar_texto_vacio_a_nulo("codigo_tienda"),
                "anio": convertir_texto_a_entero("anio"),
                "mes": convertir_texto_a_entero("mes"),
                "meta_venta": convertir_texto_a_decimal("meta_venta", 16, 2),
            },
            "llave_duplicidad": ["cod_tienda", "anio", "mes"],
        },
        "cliente": {
            "columnas": {
                "tipo_documento": limpiar_texto_vacio_a_nulo("tipo_documento"),
                "numero_documento": limpiar_texto_vacio_a_nulo("numero_documento"),
                "nombres": limpiar_texto_vacio_a_nulo("nombres"),
                "apellidos": limpiar_texto_vacio_a_nulo("apellidos"),
                "razon_social": limpiar_texto_vacio_a_nulo("razon_social"),
                "email": limpiar_texto_vacio_a_nulo("email"),
                "celular": limpiar_texto_vacio_a_nulo("celular"),
                "fecha_nacimiento": convertir_texto_a_fecha("fecha_nacimiento", formatos_fecha),
                "genero": limpiar_texto_vacio_a_nulo("genero"),
                "cod_municipio_dane": completar_codigo_dane_con_ceros("cod_municipio_dane"),
                "autoriza_datos": convertir_texto_a_booleano("autoriza_datos"),
                "fecha_registro": marca_tiempo("fecha_registro"),
                "updated_at": marca_tiempo("updated_at"),
            },
            "llave_duplicidad": ["tipo_documento", "numero_documento"],
            "version": "updated_at",
        },
        "factura": {
            "columnas": {
                "cod_tienda": limpiar_texto_vacio_a_nulo("cod_tienda"),
                "prefijo": limpiar_texto_vacio_a_nulo("prefijo"),
                "numero": convertir_texto_a_entero("numero"),
                "cufe": limpiar_texto_vacio_a_nulo("cufe"),
                "fecha_hora": marca_tiempo("fecha_hora"),
                "num_caja": convertir_texto_a_entero("num_caja"),
                "cod_canal": limpiar_texto_vacio_a_nulo("cod_canal"),
                "cliente_tipo_doc": dejar_nulo_si_es_consumidor_final(
                    "cliente_tipo_doc", "cliente_num_doc", documento_consumidor_final
                ),
                "cliente_num_doc": dejar_nulo_si_es_consumidor_final(
                    "cliente_num_doc", "cliente_num_doc", documento_consumidor_final
                ),
                "subtotal": convertir_texto_a_decimal("subtotal"),
                "descuento": convertir_texto_a_decimal("descuento"),
                "iva": convertir_texto_a_decimal("iva"),
                "total": convertir_texto_a_decimal("total"),
                "estado": reemplazar_por_valor_equivalente("estado", ESTADOS_FACTURA_ESCRITOS_COMPLETOS),
                "updated_at": marca_tiempo("updated_at"),
            },
            "llave_duplicidad": ["cod_tienda", "prefijo", "numero"],
            "version": "updated_at",
            "particionada": True,
        },
        "detalle_factura": {
            "columnas": {
                "cod_tienda": limpiar_texto_vacio_a_nulo("cod_tienda"),
                "prefijo": limpiar_texto_vacio_a_nulo("prefijo"),
                "numero": convertir_texto_a_entero("numero"),
                "linea": convertir_texto_a_entero("linea"),
                "sku": limpiar_texto_vacio_a_nulo("sku"),
                "cantidad": convertir_texto_a_decimal("cantidad", 12, 3),
                "precio_unitario": convertir_texto_a_decimal("precio_unitario"),
                "descuento_linea": convertir_texto_a_decimal("descuento_linea"),
                "iva_linea": convertir_texto_a_decimal("iva_linea"),
                "total_linea": convertir_texto_a_decimal("total_linea"),
            },
            "llave_duplicidad": ["cod_tienda", "prefijo", "numero", "linea"],
            "sigue_a_factura": True,
            "particionada": True,
        },
        "pago_factura": {
            "columnas": {
                "cod_tienda": limpiar_texto_vacio_a_nulo("cod_tienda"),
                "prefijo": limpiar_texto_vacio_a_nulo("prefijo"),
                "numero": convertir_texto_a_entero("numero"),
                "secuencia": convertir_texto_a_entero("secuencia"),
                "cod_medio_pago": limpiar_texto_vacio_a_nulo("cod_medio_pago"),
                "valor": convertir_texto_a_decimal("valor"),
                "franquicia": limpiar_texto_vacio_a_nulo("franquicia"),
                "cuotas": convertir_texto_a_entero("cuotas"),
                "num_autorizacion": limpiar_texto_vacio_a_nulo("num_autorizacion"),
            },
            "llave_duplicidad": ["cod_tienda", "prefijo", "numero", "secuencia"],
            "sigue_a_factura": True,
            "particionada": True,
        },
    }
