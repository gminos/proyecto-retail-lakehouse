interface CargandoProps {
  /** Número de líneas del skeleton. */
  lineas?: number;
  /** Alto del bloque principal (p. ej. para gráficas), en clases de Tailwind. */
  alto?: string;
  className?: string;
}

/** Skeleton mientras llegan los datos de una sección. */
export function Cargando({ lineas = 3, alto, className = "" }: CargandoProps) {
  return (
    <div
      role="status"
      aria-live="polite"
      className={`flex animate-pulse flex-col gap-3 ${className}`}
    >
      <span className="sr-only">Cargando datos…</span>
      {alto ? (
        <div className={`w-full rounded-lg bg-zinc-200 dark:bg-zinc-800 ${alto}`} />
      ) : (
        Array.from({ length: lineas }, (_, i) => (
          <div
            key={i}
            className="h-4 rounded bg-zinc-200 dark:bg-zinc-800"
            style={{ width: `${100 - i * 15}%` }}
          />
        ))
      )}
    </div>
  );
}
