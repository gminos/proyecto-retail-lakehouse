import type { VentaTiendaMesCanal } from "@/lib/datos/tipos";

export interface Kpis {
  /** Σ venta_neta (sin IVA). */
  ventaNeta: number;
  /** Σ facturas. */
  facturas: number;
  /** venta neta / facturas; null si no hay facturas. */
  ticketPromedio: number | null;
  /** Σ unidades / Σ facturas; null si no hay facturas. */
  unidadesPorTicket: number | null;
}

/** Indicadores principales sobre las ventas ya filtradas (README de los datos, "KPIs"). */
export function calcularKpis(ventas: Iterable<VentaTiendaMesCanal>): Kpis {
  let ventaNeta = 0;
  let facturas = 0;
  let unidades = 0;
  for (const v of ventas) {
    ventaNeta += v.venta_neta;
    facturas += v.facturas;
    unidades += v.unidades;
  }
  return {
    ventaNeta,
    facturas,
    ticketPromedio: facturas > 0 ? ventaNeta / facturas : null,
    unidadesPorTicket: facturas > 0 ? unidades / facturas : null,
  };
}
