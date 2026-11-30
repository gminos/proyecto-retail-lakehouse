import { tiendaPasa, type FiltrosTablero } from "@/lib/datos/filtros";
import type { DiaSemana, HorarioVigente, Tienda } from "@/lib/datos/tipos";

export const ZONA_HORARIA = "America/Bogota";

const DIAS: Record<string, DiaSemana> = { Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6, Sun: 7 };
export const NOMBRE_DIA: Record<DiaSemana, string> = {
  1: "lunes",
  2: "martes",
  3: "miércoles",
  4: "jueves",
  5: "viernes",
  6: "sábado",
  7: "domingo",
};

const partesBogota = new Intl.DateTimeFormat("en-US", {
  timeZone: ZONA_HORARIA,
  weekday: "short",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

export interface Momento {
  /** 1 = lunes … 7 = domingo, en Colombia. */
  dia: DiaSemana;
  /** Minutos desde la medianoche, en Colombia. */
  minutos: number;
}

/** Día de la semana y hora de Colombia para un instante (sin depender de la zona del navegador). */
export function momentoColombia(fecha: Date): Momento {
  const partes = Object.fromEntries(partesBogota.formatToParts(fecha).map((p) => [p.type, p.value]));
  return { dia: DIAS[partes.weekday], minutos: Number(partes.hour) * 60 + Number(partes.minute) };
}

/** "HH:MM" → minutos. Un cierre a las 23:59 se toma como medianoche (abierta hasta el final del día). */
function aMinutos(hhmm: string, esCierre = false): number {
  if (esCierre && hhmm === "23:59") return 24 * 60;
  const [h, m] = hhmm.split(":").map(Number);
  return h * 60 + m;
}

/** "07:00" → "7:00", para mostrar. */
export function horaCorta(hhmm: string): string {
  return hhmm.replace(/^0(\d)/, "$1");
}

/**
 * ¿Abierta en ese momento? 24 h → siempre. Sin horas ese día → no abre.
 * Abierta desde la apertura (incluida) hasta el cierre (excluido): a las 19:00 una tienda que cierra a las 19:00 ya está cerrada.
 */
export function estaAbierta(horario: HorarioVigente | undefined, minutos: number): boolean {
  if (!horario) return false;
  if (horario.es_24h) return true;
  if (!horario.hora_apertura || !horario.hora_cierre) return false;
  return aMinutos(horario.hora_apertura) <= minutos && minutos < aMinutos(horario.hora_cierre, true);
}

export interface TiendaHorario {
  tienda: Tienda;
  /** Horario de hoy; undefined si no hay fila para el día. */
  horario: HorarioVigente | undefined;
}

export interface Apertura {
  abiertas: TiendaHorario[];
  cerradas: TiendaHorario[];
  /** Tiendas activas que pasan los filtros. */
  total: number;
}

/**
 * Tiendas abiertas en un momento dado. Solo cuentan las de `estado = "A"`. Aplica zona,
 * departamento y formato; el periodo y el canal no tienen sentido aquí.
 */
export function tiendasAbiertas(
  tiendas: Tienda[],
  horarios: HorarioVigente[],
  filtros: FiltrosTablero,
  momento: Momento,
): Apertura {
  const deHoy = new Map<string, HorarioVigente>();
  for (const h of horarios) if (h.dia_semana === momento.dia) deHoy.set(h.cod_tienda, h);

  const abiertas: TiendaHorario[] = [];
  const cerradas: TiendaHorario[] = [];
  for (const tienda of tiendas) {
    if (tienda.estado !== "A" || !tiendaPasa(tienda, filtros)) continue;
    const horario = deHoy.get(tienda.cod_tienda);
    (estaAbierta(horario, momento.minutos) ? abiertas : cerradas).push({ tienda, horario });
  }
  const porNombre = (a: TiendaHorario, b: TiendaHorario) => a.tienda.nombre.localeCompare(b.tienda.nombre, "es");
  abiertas.sort(porNombre);
  cerradas.sort(porNombre);
  return { abiertas, cerradas, total: abiertas.length + cerradas.length };
}

/** Texto del horario de hoy: "24 horas", "7:00 – 21:00" o "No abre hoy". */
export function textoHorario(horario: HorarioVigente | undefined): string {
  if (!horario) return "Sin horario";
  if (horario.es_24h) return "24 horas";
  if (!horario.hora_apertura || !horario.hora_cierre) return "No abre hoy";
  const cierre = horario.hora_cierre === "23:59" ? "24:00" : horario.hora_cierre;
  return `${horaCorta(horario.hora_apertura)} – ${horaCorta(cierre)}`;
}
