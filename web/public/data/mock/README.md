# Datos de ejemplo del tablero (Avance 1)

Agregados **reales** de Neon y de los catálogos del Drive, generados con `scripts/generar_mock.py`.
Periodo de ventas: **enero 2025 a junio 2026**, en hora de Colombia.

El front los lee con `fetch("/data/mock/<archivo>.json")`. Se usa `fetch` y no `import` para que el
tablero tenga estados de carga y error de verdad, y porque en la semana 2 cada archivo se reemplaza
por un endpoint de la API **con la misma forma**: solo cambia la URL.

No hace falta acceso a Neon ni a AWS para usarlos. No se editan a mano: si cambian, se regeneran.

## Reglas de negocio
- Solo facturas **emitidas** (`estado = 'E'`). Las anuladas no cuentan.
- `venta_total`: lo que paga el cliente (el IVA va incluido en el precio).
- `venta_neta`: `venta_total` menos IVA. **Es la medida principal del tablero.**
- Montos en pesos colombianos, sin decimales. `mes` con formato `AAAA-MM`.
- `dia_semana`: 1 = lunes … 7 = domingo.

## Archivos

| Archivo | Grano (una fila por…) | Campos |
|---|---|---|
| `tiendas.json` | tienda (150) | `cod_tienda, nombre, formato (SUPER/HIPER/EXPRESS), cod_zona, zona, cod_municipio_dane, municipio, departamento, region, latitud, longitud, latitud_municipio, longitud_municipio (casco urbano DIVIPOLA), area_venta_m2, estado (A activa / C cerrada / R remodelación), fecha_apertura, fecha_cierre` |
| `ventas_tienda_mes_canal.json` | tienda × mes × canal | `cod_tienda, mes, cod_canal, venta_total, venta_neta, facturas, unidades` |
| `pagos_tienda_mes_medio.json` | tienda × mes × medio de pago | `cod_tienda, mes, cod_medio_pago, valor, pagos` |
| `ventas_dia_hora.json` | formato × día × hora × festivo | `formato, dia_semana, hora (0–23), es_festivo, venta_neta, facturas, dias_calendario` |
| `ventas_categoria_mes.json` | categoría (nivel 2) × mes | `cod_categoria, categoria, categoria_padre, mes, venta_neta, unidades` |
| `ventas_marca_mes.json` | marca × mes | `cod_marca, marca, es_marca_propia, mes, venta_neta, unidades` |
| `metas_tienda_mes.json` | tienda × mes (2025–2026) | `cod_tienda, mes, meta` |
| `horarios_vigentes.json` | tienda × día | `cod_tienda, dia_semana, hora_apertura, hora_cierre (HH:MM), es_24h` |
| `canales.json`, `medios_pago.json`, `zonas.json`, `festivos.json` | catálogo | nombres para mostrar |

## Cómo calcular cada indicador
- **KPIs:** venta neta = Σ `venta_neta`; # facturas = Σ `facturas`; ticket promedio = venta neta / facturas;
  unidades por ticket = Σ `unidades` / Σ `facturas` (de `ventas_tienda_mes_canal`).
- **Filtros:** periodo y canal se aplican sobre `mes` y `cod_canal`. Zona, departamento y formato
  se aplican uniendo con `tiendas.json` por `cod_tienda`.
- **Ranking de tiendas:** venta neta por tienda, y venta neta / `area_venta_m2` para el ranking por m².
- **Mapa de calor:** venta neta por municipio, usando `latitud` y `longitud` de `tiendas.json`.
  Matriz departamento × mes con la misma unión.
- **Tiendas abiertas ahora:** día y hora actuales de Colombia contra `horarios_vigentes`
  (si `es_24h`, siempre abierta); solo tiendas con `estado = 'A'`.
- **Día × hora:** para comparar días normales con festivos, usar el promedio por día:
  `venta_neta / dias_calendario`.
- **Cumplimiento de meta:** venta neta de la tienda en el mes / `meta`.
- **% marca propia:** Σ venta neta con `es_marca_propia = true` / Σ venta neta total.

## Detalles conocidos de los datos
- `metas_tienda_mes` trae la tienda **BOG025**, que no existe en Neon: se ignora al unir.
  Se corrige en silver (semana 2).
- Hay metas para todo 2026, pero ventas solo hasta junio 2026.
- BOG005 y BOG013 están cerradas y NEI001 en remodelación: tienen ventas históricas, pero no
  cuentan como "abiertas ahora".
