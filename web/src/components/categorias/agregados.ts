import { enPeriodo, type FiltrosTablero } from "@/lib/datos/filtros";
import type { VentaCategoriaMes, VentaMarcaMes } from "@/lib/datos/tipos";

export const TOP = 10;

export interface FilaRanking {
  clave: string;
  nombre: string;
  valor: number;
  participacion: number;
}

function ranking(acumulado: Map<string, { nombre: string; valor: number }>, total: number): FilaRanking[] {
  return [...acumulado.entries()]
    .map(([clave, { nombre, valor }]) => ({ clave, nombre, valor, participacion: total > 0 ? valor / total : 0 }))
    .sort((a, b) => b.valor - a.valor)
    .slice(0, TOP);
}

/**
 * Top 10 de categorías (nivel 2) o de categorías padre por venta neta en el periodo.
 * Estos archivos no vienen por tienda ni canal: solo se aplica el periodo.
 */
export function topCategorias(
  filas: VentaCategoriaMes[],
  filtros: FiltrosTablero,
  porPadre: boolean,
): { top: FilaRanking[]; total: number; grupos: number } {
  const acumulado = new Map<string, { nombre: string; valor: number }>();
  let total = 0;
  for (const f of filas) {
    if (!enPeriodo(f.mes, filtros)) continue;
    const clave = porPadre ? f.categoria_padre : f.cod_categoria;
    const a = acumulado.get(clave) ?? { nombre: porPadre ? f.categoria_padre : f.categoria, valor: 0 };
    a.valor += f.venta_neta;
    acumulado.set(clave, a);
    total += f.venta_neta;
  }
  return { top: ranking(acumulado, total), total, grupos: acumulado.size };
}

export interface MarcasResumen {
  top: (FilaRanking & { propia: boolean })[];
  total: number;
  ventaPropia: number;
  /** Σ venta neta de marcas propias / Σ venta neta total. */
  pctPropia: number;
  marcasPropias: string[];
}

/** Top 10 de marcas por venta neta en el periodo y % de marca propia. */
export function resumenMarcas(filas: VentaMarcaMes[], filtros: FiltrosTablero): MarcasResumen {
  const acumulado = new Map<string, { nombre: string; valor: number }>();
  const propias = new Map<string, string>();
  let total = 0;
  let ventaPropia = 0;
  for (const f of filas) {
    if (!enPeriodo(f.mes, filtros)) continue;
    const a = acumulado.get(f.cod_marca) ?? { nombre: f.marca, valor: 0 };
    a.valor += f.venta_neta;
    acumulado.set(f.cod_marca, a);
    total += f.venta_neta;
    if (f.es_marca_propia) {
      ventaPropia += f.venta_neta;
      propias.set(f.cod_marca, f.marca);
    }
  }
  return {
    top: ranking(acumulado, total).map((f) => ({ ...f, propia: propias.has(f.clave) })),
    total,
    ventaPropia,
    pctPropia: total > 0 ? ventaPropia / total : 0,
    marcasPropias: [...propias.values()].sort(),
  };
}
