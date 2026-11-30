import type { FormatoTienda, Mes, Tienda, VentaTiendaMesCanal } from "./tipos";

/**
 * Filtros globales del tablero. Todos son opcionales: si un campo no viene, no filtra.
 * La barra de filtros (#3) arma este objeto y se lo pasa a cada sección.
 */
export interface FiltrosTablero {
  /** Primer mes incluido (AAAA-MM). */
  desde?: Mes;
  /** Último mes incluido (AAAA-MM). */
  hasta?: Mes;
  cod_zona?: string;
  departamento?: string;
  formato?: FormatoTienda;
  cod_canal?: string;
}

export function enPeriodo(mes: Mes, filtros: FiltrosTablero): boolean {
  // AAAA-MM se compara bien como texto.
  if (filtros.desde && mes < filtros.desde) return false;
  if (filtros.hasta && mes > filtros.hasta) return false;
  return true;
}

/** ¿La tienda pasa los filtros de zona, departamento y formato? */
export function tiendaPasa(tienda: Tienda, filtros: FiltrosTablero): boolean {
  if (filtros.cod_zona && tienda.cod_zona !== filtros.cod_zona) return false;
  if (filtros.departamento && tienda.departamento !== filtros.departamento) return false;
  if (filtros.formato && tienda.formato !== filtros.formato) return false;
  return true;
}

/**
 * Filtro para archivos por tienda × mes que no traen canal (p. ej. pagos): aplica periodo,
 * zona, departamento y formato. El filtro de canal se ignora; la sección debe indicarlo en la UI.
 */
export function filtrarPorTiendaYPeriodo<T extends { cod_tienda: string; mes: Mes }>(
  filas: T[],
  tiendas: Tienda[],
  filtros: FiltrosTablero,
): T[] {
  const porCodigo = new Map(tiendas.map((t) => [t.cod_tienda, t]));
  return filas.filter((f) => {
    if (!enPeriodo(f.mes, filtros)) return false;
    const tienda = porCodigo.get(f.cod_tienda);
    return tienda !== undefined && tiendaPasa(tienda, filtros);
  });
}

/**
 * Aplica periodo y canal sobre las ventas, y zona/departamento/formato uniendo con tiendas
 * por `cod_tienda` (README de los datos, sección "Filtros"). Devuelve cada venta con su tienda.
 */
export function filtrarVentas(
  ventas: VentaTiendaMesCanal[],
  tiendas: Tienda[],
  filtros: FiltrosTablero,
): { venta: VentaTiendaMesCanal; tienda: Tienda }[] {
  const porCodigo = new Map(tiendas.map((t) => [t.cod_tienda, t]));
  const resultado: { venta: VentaTiendaMesCanal; tienda: Tienda }[] = [];
  for (const venta of ventas) {
    if (!enPeriodo(venta.mes, filtros)) continue;
    if (filtros.cod_canal && venta.cod_canal !== filtros.cod_canal) continue;
    const tienda = porCodigo.get(venta.cod_tienda);
    if (!tienda || !tiendaPasa(tienda, filtros)) continue;
    resultado.push({ venta, tienda });
  }
  return resultado;
}
