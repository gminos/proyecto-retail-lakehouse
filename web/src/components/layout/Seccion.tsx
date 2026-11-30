import type { ReactNode } from "react";

interface SeccionProps {
  titulo: string;
  /** Texto corto a la derecha del título (p. ej. un conteo). */
  detalle?: ReactNode;
  /** Ocupa las dos columnas de la grilla en pantallas grandes. */
  ancha?: boolean;
  children: ReactNode;
}

/** Tarjeta de una sección del tablero, para ubicar dentro de la grilla de la página. */
export function Seccion({ titulo, detalle, ancha = false, children }: SeccionProps) {
  return (
    <section
      className={`flex min-w-0 flex-col gap-3 rounded-lg border border-zinc-200 p-4 dark:border-zinc-800 ${ancha ? "lg:col-span-2" : ""}`}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-medium">{titulo}</h2>
        {detalle && <div className="text-sm text-zinc-600 dark:text-zinc-400">{detalle}</div>}
      </div>
      {children}
    </section>
  );
}
