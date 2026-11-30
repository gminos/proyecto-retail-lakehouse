import type { Mes } from "./tipos";

/** Periodo con ventas en los datos (README: enero 2025 a junio 2026). */
export const MES_INICIO: Mes = "2025-01";
/** Fecha de corte de los datos. */
export const MES_FIN: Mes = "2026-06";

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

/** Meses seleccionables en el filtro de periodo. */
export const MESES_DISPONIBLES: Mes[] = listarMeses(MES_INICIO, MES_FIN);

const NOMBRES_MES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

/** "2025-03" → "mar 2025" */
export function nombreMes(mes: Mes): string {
  const [anio, m] = mes.split("-");
  return `${NOMBRES_MES[Number(m) - 1]} ${anio}`;
}
