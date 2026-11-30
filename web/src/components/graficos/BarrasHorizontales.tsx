import type { ReactNode } from "react";
import { formatoPesos, formatoPesosCompacto, formatoPorcentaje } from "@/lib/formato";

export interface FilaBarra {
  clave: string;
  nombre: string;
  /** Texto pequeño junto al nombre (p. ej. el tipo de medio de pago o «propia»). */
  detalle?: ReactNode;
  valor: number;
  /** 0 a 1 sobre el total; es lo que se muestra como porcentaje. */
  participacion: number;
  /** Color de la barra; por defecto la primera serie. */
  color?: string;
}

/**
 * Lista de barras horizontales con nombre, % y valor en texto (no depende solo del color).
 * El largo de cada barra es relativo a la mayor de la lista.
 */
export function BarrasHorizontales({ filas, ranking = false }: { filas: FilaBarra[]; ranking?: boolean }) {
  const maximo = Math.max(0, ...filas.map((f) => f.participacion));
  return (
    <ol className="flex flex-col gap-2.5">
      {filas.map((f, i) => (
        <li key={f.clave} title={`${f.nombre}: ${formatoPesos(f.valor)}`}>
          <div className="mb-1 flex items-baseline justify-between gap-2 text-sm">
            <span className="min-w-0 truncate">
              {ranking && <span className="mr-1.5 text-xs text-zinc-500 tabular-nums dark:text-zinc-400">{i + 1}.</span>}
              {f.nombre}
              {f.detalle && <span className="ml-1.5 text-xs text-zinc-500 dark:text-zinc-400">{f.detalle}</span>}
            </span>
            <span className="shrink-0 tabular-nums">
              {formatoPorcentaje(f.participacion)}
              <span className="ml-2 text-xs text-zinc-500 dark:text-zinc-400">{formatoPesosCompacto(f.valor)}</span>
            </span>
          </div>
          <div className="h-2 rounded-full bg-zinc-100 dark:bg-zinc-800">
            <div
              className="h-full rounded-full"
              style={{
                width: `${maximo > 0 ? (f.participacion / maximo) * 100 : 0}%`,
                background: f.color ?? "var(--serie-1)",
              }}
            />
          </div>
        </li>
      ))}
    </ol>
  );
}
