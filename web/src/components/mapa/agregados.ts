import { filtrarVentas, tiendaPasa, type FiltrosTablero } from "@/lib/datos/filtros";
import type { Mes, Tienda, VentaTiendaMesCanal } from "@/lib/datos/tipos";

export interface VentaMunicipio {
  cod_municipio_dane: string;
  municipio: string;
  departamento: string;
  /** Promedio de la posición de sus tiendas (o el casco urbano DIVIPOLA si ninguna la trae). */
  latitud: number;
  longitud: number;
  tiendas: number;
  venta_neta: number;
}

interface Acumulado extends Omit<VentaMunicipio, "latitud" | "longitud"> {
  sumaLat: number;
  sumaLon: number;
  conCoordenadas: number;
  latMunicipio: number | null;
  lonMunicipio: number | null;
}

/**
 * Venta neta por municipio. Incluye los municipios con tiendas que pasan los filtros
 * aunque su venta sea 0; se omite solo si no hay ninguna coordenada para ubicarlo.
 */
export function ventaPorMunicipio(
  ventas: VentaTiendaMesCanal[],
  tiendas: Tienda[],
  filtros: FiltrosTablero,
): VentaMunicipio[] {
  const municipios = new Map<string, Acumulado>();

  for (const t of tiendas) {
    if (!tiendaPasa(t, filtros)) continue;
    const m = municipios.get(t.cod_municipio_dane) ?? {
      cod_municipio_dane: t.cod_municipio_dane,
      municipio: t.municipio,
      departamento: t.departamento,
      tiendas: 0,
      venta_neta: 0,
      sumaLat: 0,
      sumaLon: 0,
      conCoordenadas: 0,
      latMunicipio: t.latitud_municipio,
      lonMunicipio: t.longitud_municipio,
    };
    m.tiendas += 1;
    if (t.latitud != null && t.longitud != null) {
      m.sumaLat += t.latitud;
      m.sumaLon += t.longitud;
      m.conCoordenadas += 1;
    }
    municipios.set(t.cod_municipio_dane, m);
  }

  for (const { venta, tienda } of filtrarVentas(ventas, tiendas, filtros)) {
    const m = municipios.get(tienda.cod_municipio_dane);
    if (m) m.venta_neta += venta.venta_neta;
  }

  const resultado: VentaMunicipio[] = [];
  for (const { sumaLat, sumaLon, conCoordenadas, latMunicipio, lonMunicipio, ...m } of municipios.values()) {
    if (conCoordenadas > 0) {
      resultado.push({ ...m, latitud: sumaLat / conCoordenadas, longitud: sumaLon / conCoordenadas });
    } else if (latMunicipio != null && lonMunicipio != null) {
      resultado.push({ ...m, latitud: latMunicipio, longitud: lonMunicipio });
    }
  }
  return resultado.sort((a, b) => b.venta_neta - a.venta_neta);
}

export interface MatrizDepartamentoMes {
  meses: Mes[];
  /** Ordenados de mayor a menor venta total. */
  filas: { departamento: string; total: number; porMes: Map<Mes, number> }[];
  maximo: number;
}

/** Venta neta por departamento (filas) y mes (columnas). */
export function matrizDepartamentoMes(
  ventas: VentaTiendaMesCanal[],
  tiendas: Tienda[],
  filtros: FiltrosTablero,
): MatrizDepartamentoMes {
  const meses = new Set<Mes>();
  const filas = new Map<string, { departamento: string; total: number; porMes: Map<Mes, number> }>();

  for (const { venta, tienda } of filtrarVentas(ventas, tiendas, filtros)) {
    meses.add(venta.mes);
    const fila = filas.get(tienda.departamento) ?? {
      departamento: tienda.departamento,
      total: 0,
      porMes: new Map<Mes, number>(),
    };
    fila.total += venta.venta_neta;
    fila.porMes.set(venta.mes, (fila.porMes.get(venta.mes) ?? 0) + venta.venta_neta);
    filas.set(tienda.departamento, fila);
  }

  let maximo = 0;
  for (const fila of filas.values()) {
    for (const v of fila.porMes.values()) maximo = Math.max(maximo, v);
  }

  return {
    meses: [...meses].sort(),
    filas: [...filas.values()].sort((a, b) => b.total - a.total),
    maximo,
  };
}
