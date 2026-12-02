import { enPeriodo, filtrarVentas, tiendaPasa, type FiltrosTablero } from "@/lib/datos/filtros";
import { MES_FIN_MOCK, ultimoMes } from "@/lib/datos/periodo";
import type { MetaTiendaMes, Tienda, VentaTiendaMesCanal } from "@/lib/datos/tipos";

export const TOP = 10;

export type Criterio = "venta" | "m2";

export interface FilaRanking {
  tienda: Tienda;
  ventaNeta: number;
  /** Venta neta / área de venta; null si la tienda no tiene área. */
  ventaPorM2: number | null;
  /** Valor según el criterio elegido. */
  valor: number;
}

export interface Ranking {
  top: FilaRanking[];
  /** De menor a mayor. No repite tiendas del top. */
  bottom: FilaRanking[];
  /** Tiendas con venta en el filtro que entran al ranking. */
  total: number;
  /** Tiendas con venta pero sin `area_venta_m2` (quedan fuera del ranking por m²). */
  sinArea: number;
}

function ordenar(a: { valor: number; tienda: Tienda }, b: { valor: number; tienda: Tienda }) {
  return b.valor - a.valor || a.tienda.cod_tienda.localeCompare(b.tienda.cod_tienda);
}

/**
 * Ranking de tiendas por venta neta (o por m²) con todos los filtros de la barra.
 * Solo entran tiendas con ventas en el filtro.
 */
export function rankingTiendas(
  ventas: VentaTiendaMesCanal[],
  tiendas: Tienda[],
  filtros: FiltrosTablero,
  criterio: Criterio,
): Ranking {
  const porTienda = new Map<string, { tienda: Tienda; ventaNeta: number }>();
  for (const { venta, tienda } of filtrarVentas(ventas, tiendas, filtros)) {
    const acc = porTienda.get(tienda.cod_tienda) ?? { tienda, ventaNeta: 0 };
    acc.ventaNeta += venta.venta_neta;
    porTienda.set(tienda.cod_tienda, acc);
  }

  const filas: FilaRanking[] = [];
  let sinArea = 0;
  for (const { tienda, ventaNeta } of porTienda.values()) {
    const area = tienda.area_venta_m2;
    const ventaPorM2 = area && area > 0 ? ventaNeta / area : null;
    if (criterio === "m2" && ventaPorM2 === null) {
      sinArea++;
      continue;
    }
    if (ventaPorM2 === null) sinArea++;
    filas.push({ tienda, ventaNeta, ventaPorM2, valor: criterio === "m2" ? ventaPorM2! : ventaNeta });
  }
  filas.sort(ordenar);

  const top = filas.slice(0, TOP);
  const bottom = filas.slice(TOP).reverse().slice(0, TOP);
  return { top, bottom, total: filas.length, sinArea };
}

export type Semaforo = "rojo" | "amarillo" | "verde";

/** < 90 % rojo, 90–100 % amarillo, ≥ 100 % verde. */
export function semaforo(cumplimiento: number): Semaforo {
  if (cumplimiento >= 1) return "verde";
  if (cumplimiento >= 0.9) return "amarillo";
  return "rojo";
}

export interface FilaCumplimiento {
  tienda: Tienda;
  ventaNeta: number;
  meta: number;
  cumplimiento: number;
  semaforo: Semaforo;
}

export interface Cumplimiento {
  /** De menor a mayor cumplimiento. */
  filas: FilaCumplimiento[];
  conteo: Record<Semaforo, number>;
  /** Σ venta neta / Σ meta de las tiendas listadas. */
  global: number | null;
}

/**
 * Cumplimiento por tienda: venta neta en el periodo / Σ meta del mismo periodo.
 * Aplica periodo, zona, departamento y formato. El canal NO se aplica: la meta es por tienda
 * y mes, con todos los canales. Las metas de tiendas que no están en `tiendas` (BOG025) se ignoran.
 */
export function cumplimientoTiendas(
  ventas: VentaTiendaMesCanal[],
  metas: MetaTiendaMes[],
  tiendas: Tienda[],
  filtros: FiltrosTablero,
): Cumplimiento {
  // Hay metas para todo 2026 pero ventas solo hasta el último mes cargado: sin "hasta", se corta ahí
  // (si no, las metas de meses sin ventas bajarían el cumplimiento).
  const corte = filtros.hasta ?? ultimoMes(ventas) ?? MES_FIN_MOCK;
  const sinCanal: FiltrosTablero = { ...filtros, cod_canal: undefined, hasta: corte };
  const porCodigo = new Map(tiendas.map((t) => [t.cod_tienda, t]));

  const metaPorTienda = new Map<string, number>();
  for (const m of metas) {
    const tienda = porCodigo.get(m.cod_tienda);
    if (!tienda || !tiendaPasa(tienda, sinCanal) || !enPeriodo(m.mes, sinCanal)) continue;
    metaPorTienda.set(m.cod_tienda, (metaPorTienda.get(m.cod_tienda) ?? 0) + m.meta);
  }

  const ventaPorTienda = new Map<string, number>();
  for (const { venta } of filtrarVentas(ventas, tiendas, sinCanal)) {
    ventaPorTienda.set(venta.cod_tienda, (ventaPorTienda.get(venta.cod_tienda) ?? 0) + venta.venta_neta);
  }

  const filas: FilaCumplimiento[] = [];
  const conteo: Record<Semaforo, number> = { rojo: 0, amarillo: 0, verde: 0 };
  let totalVenta = 0;
  let totalMeta = 0;
  for (const [cod, meta] of metaPorTienda) {
    if (meta <= 0) continue;
    const ventaNeta = ventaPorTienda.get(cod) ?? 0;
    const cumplimiento = ventaNeta / meta;
    const nivel = semaforo(cumplimiento);
    conteo[nivel]++;
    totalVenta += ventaNeta;
    totalMeta += meta;
    filas.push({ tienda: porCodigo.get(cod)!, ventaNeta, meta, cumplimiento, semaforo: nivel });
  }
  filas.sort((a, b) => a.cumplimiento - b.cumplimiento || a.tienda.cod_tienda.localeCompare(b.tienda.cod_tienda));

  return { filas, conteo, global: totalMeta > 0 ? totalVenta / totalMeta : null };
}
