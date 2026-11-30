interface ErrorDatosProps {
  mensaje: string;
  onReintentar?: () => void;
  className?: string;
}

/** Mensaje de error de una sección, con botón para volver a pedir los datos. */
export function ErrorDatos({ mensaje, onReintentar, className = "" }: ErrorDatosProps) {
  return (
    <div
      role="alert"
      className={`flex flex-col items-start gap-3 rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/40 dark:text-red-200 ${className}`}
    >
      <p>
        <strong className="font-semibold">No se pudieron cargar los datos.</strong> {mensaje}
      </p>
      {onReintentar && (
        <button
          type="button"
          onClick={onReintentar}
          className="rounded-md border border-red-300 bg-white px-3 py-1.5 font-medium text-red-800 hover:bg-red-100 dark:border-red-800 dark:bg-transparent dark:text-red-200 dark:hover:bg-red-900/40"
        >
          Reintentar
        </button>
      )}
    </div>
  );
}
