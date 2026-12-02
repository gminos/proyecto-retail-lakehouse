import type { Mes } from "./tipos";

/** Primer mes con ventas (la base del docente empieza en enero de 2025). */
export const MES_INICIO: Mes = "2025-01";
/**
 * Último mes del mock (junio de 2026). Solo se usa mientras cargan las ventas: el corte real sale
 * de los datos (`periodoDe`), porque la API ya trae los lotes (julio, agosto y, en la sustentación,
 * septiembre) y el filtro no debe dejarlos por fuera.
 */
export const MES_FIN_MOCK: Mes = "2026-06";

function listarMeses(desde: Mes, hasta: Mes): Mes[] {
  const meses: Mes[] = [];
  let [anio, mes] = desde.split("-").map(Number);
  for (let actual = desde; actual <= hasta; ) {
    meses.push(actual);
    mes += 1;
    if (mes > 12) {
      mes = 1;
      anio += 1;
    }
    actual = `${anio}-${String(mes).padStart(2, "0")}`;
  }
  return meses;
}

export interface Periodo {
  /** Primer mes con ventas. */
  inicio: Mes;
  /** Último mes con ventas (fecha de corte). */
  fin: Mes;
  /** Meses seleccionables en el filtro de periodo, de `inicio` a `fin`. */
  meses: Mes[];
}

/** Último mes que aparece en las filas, o `null` si no hay filas. */
export function ultimoMes(filas: readonly { mes: Mes }[]): Mes | null {
  let ultimo: Mes | null = null;
  for (const { mes } of filas) if (ultimo === null || mes > ultimo) ultimo = mes;
  return ultimo;
}

/** Periodo cubierto por las ventas; mientras no hay datos, el del mock. */
export function periodoDe(ventas: readonly { mes: Mes }[] | null): Periodo {
  let inicio: Mes | null = null;
  for (const { mes } of ventas ?? []) if (inicio === null || mes < inicio) inicio = mes;
  const desde = inicio ?? MES_INICIO;
  const hasta = (ventas && ultimoMes(ventas)) ?? MES_FIN_MOCK;
  return { inicio: desde, fin: hasta, meses: listarMeses(desde, hasta) };
}

const NOMBRES_MES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

/** "2025-03" → "mar 2025" */
export function nombreMes(mes: Mes): string {
  const [anio, m] = mes.split("-");
  return `${NOMBRES_MES[Number(m) - 1]} ${anio}`;
}
