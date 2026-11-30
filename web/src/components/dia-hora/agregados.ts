import type { DiaSemana, FormatoTienda, VentaDiaHora } from "@/lib/datos/tipos";

export const DIAS: { dia: DiaSemana; corto: string; largo: string }[] = [
  { dia: 1, corto: "Lun", largo: "lunes" },
  { dia: 2, corto: "Mar", largo: "martes" },
  { dia: 3, corto: "Mié", largo: "miércoles" },
  { dia: 4, corto: "Jue", largo: "jueves" },
  { dia: 5, corto: "Vie", largo: "viernes" },
  { dia: 6, corto: "Sáb", largo: "sábado" },
  { dia: 7, corto: "Dom", largo: "domingo" },
];
export const HORAS = Array.from({ length: 24 }, (_, h) => h);

export interface CeldaDiaHora {
  /** Venta neta promedio por día calendario (venta_neta / dias_calendario). */
  promedio: number;
  venta_neta: number;
  facturas: number;
}

export interface MatrizDiaHora {
  /** celdas[dia - 1][hora]; null si ese día de la semana no tuvo ningún día de este tipo. */
  celdas: (CeldaDiaHora | null)[][];
  /** Días calendario de cada día de la semana (0 = no hubo, p. ej. ningún festivo en sábado). */
  dias: number[];
}

/**
 * Venta promedio por día, por día de la semana × hora, para días normales o festivos.
 * `dias_calendario` depende solo del día de la semana y de si es festivo (no del formato
 * ni de la hora), así que al sumar formatos se divide una sola vez.
 */
export function matrizDiaHora(
  filas: VentaDiaHora[],
  esFestivo: boolean,
  formato: FormatoTienda | null,
): MatrizDiaHora {
  const ventas = DIAS.map(() => HORAS.map(() => ({ venta_neta: 0, facturas: 0 })));
  const dias = DIAS.map(() => 0);

  for (const f of filas) {
    if (f.es_festivo !== esFestivo) continue;
    if (formato && f.formato !== formato) continue;
    const celda = ventas[f.dia_semana - 1][f.hora];
    celda.venta_neta += f.venta_neta;
    celda.facturas += f.facturas;
    dias[f.dia_semana - 1] = Math.max(dias[f.dia_semana - 1], f.dias_calendario);
  }

  return {
    dias,
    celdas: ventas.map((fila, i) =>
      dias[i] > 0 ? fila.map((c) => ({ ...c, promedio: c.venta_neta / dias[i] })) : HORAS.map(() => null),
    ),
  };
}

/** Promedio por día de cada hora juntando todos los días de la semana: Σ venta / Σ días. */
export function perfilPorHora(matriz: MatrizDiaHora): number[] {
  const totalDias = matriz.dias.reduce((a, b) => a + b, 0);
  return HORAS.map((h) => {
    if (totalDias === 0) return 0;
    const venta = matriz.celdas.reduce((s, fila) => s + (fila[h]?.venta_neta ?? 0), 0);
    return venta / totalDias;
  });
}

export function maximoPromedio(...matrices: MatrizDiaHora[]): number {
  let max = 0;
  for (const m of matrices) for (const fila of m.celdas) for (const c of fila) if (c) max = Math.max(max, c.promedio);
  return max;
}
