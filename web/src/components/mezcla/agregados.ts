import { filtrarPorTiendaYPeriodo, filtrarVentas, type FiltrosTablero } from "@/lib/datos/filtros";
import type {
  Canal,
  MedioPago,
  Mes,
  PagoTiendaMesMedio,
  Tienda,
  VentaTiendaMesCanal,
} from "@/lib/datos/tipos";

export interface ParticipacionCanal {
  cod_canal: string;
  nombre: string;
  venta_neta: number;
  /** 0 a 1 sobre la venta neta total. */
  participacion: number;
}

export interface MezclaCanales {
  /** Una fila por mes con la venta neta de cada canal en la clave `cod_canal`. */
  porMes: ({ mes: Mes } & Record<string, number | string>)[];
  totales: ParticipacionCanal[];
}

/**
 * Venta neta por canal, por mes y en total. Los canales salen en el orden del catálogo
 * (así cada uno conserva su color aunque los filtros cambien), con nombre legible.
 */
export function mezclaCanales(
  ventas: VentaTiendaMesCanal[],
  tiendas: Tienda[],
  canales: Canal[],
  filtros: FiltrosTablero,
): MezclaCanales {
  const porMes = new Map<Mes, Map<string, number>>();
  const total = new Map<string, number>();

  for (const { venta } of filtrarVentas(ventas, tiendas, filtros)) {
    const mes = porMes.get(venta.mes) ?? new Map<string, number>();
    mes.set(venta.cod_canal, (mes.get(venta.cod_canal) ?? 0) + venta.venta_neta);
    porMes.set(venta.mes, mes);
    total.set(venta.cod_canal, (total.get(venta.cod_canal) ?? 0) + venta.venta_neta);
  }

  const suma = [...total.values()].reduce((a, b) => a + b, 0);
  return {
    porMes: [...porMes.entries()]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([mes, valores]) => ({ mes, ...Object.fromEntries(valores) })),
    totales: canales.map((c) => {
      const venta_neta = total.get(c.cod_canal) ?? 0;
      return {
        cod_canal: c.cod_canal,
        nombre: c.nombre,
        venta_neta,
        participacion: suma > 0 ? venta_neta / suma : 0,
      };
    }),
  };
}

export interface ParticipacionPago {
  clave: string;
  nombre: string;
  /** Solo en la vista por medio: EFECTIVO, TARJETA, DIGITAL o BONO. */
  tipo?: string;
  valor: number;
  participacion: number;
}

const NOMBRE_TIPO: Record<string, string> = {
  EFECTIVO: "Efectivo",
  TARJETA: "Tarjeta",
  DIGITAL: "Digital",
  BONO: "Bonos y puntos",
};

/** Participación sobre `valor` por medio de pago o agrupada por tipo, de mayor a menor. */
export function participacionPagos(
  pagos: PagoTiendaMesMedio[],
  tiendas: Tienda[],
  medios: MedioPago[],
  filtros: FiltrosTablero,
  agruparPorTipo: boolean,
): ParticipacionPago[] {
  const medioPorCodigo = new Map(medios.map((m) => [m.cod_medio_pago, m]));
  const acumulado = new Map<string, ParticipacionPago>();

  for (const p of filtrarPorTiendaYPeriodo(pagos, tiendas, filtros)) {
    const medio = medioPorCodigo.get(p.cod_medio_pago);
    const tipo = medio?.tipo ?? "OTRO";
    const clave = agruparPorTipo ? tipo : p.cod_medio_pago;
    const fila = acumulado.get(clave) ?? {
      clave,
      nombre: agruparPorTipo ? (NOMBRE_TIPO[tipo] ?? tipo) : (medio?.nombre ?? p.cod_medio_pago),
      tipo: agruparPorTipo ? undefined : tipo,
      valor: 0,
      participacion: 0,
    };
    fila.valor += p.valor;
    acumulado.set(clave, fila);
  }

  const suma = [...acumulado.values()].reduce((a, f) => a + f.valor, 0);
  return [...acumulado.values()]
    .map((f) => ({ ...f, participacion: suma > 0 ? f.valor / suma : 0 }))
    .sort((a, b) => b.valor - a.valor);
}
