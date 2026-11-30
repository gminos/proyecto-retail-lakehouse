import type { FiltrosTablero } from "./filtros";
import { MES_FIN, MES_INICIO } from "./periodo";
import type { Tienda } from "./tipos";

/**
 * Devuelve los filtros después de cambiar un campo. `null` o `""` lo quitan, y los extremos
 * del periodo completo también (equivalen a no filtrar). El periodo nunca queda invertido.
 */
export function aplicarCambio<C extends keyof FiltrosTablero>(
  previos: FiltrosTablero,
  campo: C,
  valor: FiltrosTablero[C] | null,
): FiltrosTablero {
  const siguientes: FiltrosTablero = { ...previos };
  const vacio =
    valor === null ||
    valor === "" ||
    (campo === "desde" && valor === MES_INICIO) ||
    (campo === "hasta" && valor === MES_FIN);
  if (vacio) delete siguientes[campo];
  else siguientes[campo] = valor as FiltrosTablero[C];

  if (siguientes.desde && siguientes.hasta && siguientes.desde > siguientes.hasta) {
    if (campo === "desde") siguientes.hasta = siguientes.desde;
    else siguientes.desde = siguientes.hasta;
  }
  return siguientes;
}

/** Departamentos con tiendas (orden alfabético), acotados a la zona si hay una elegida. */
export function departamentosDe(tiendas: Tienda[], cod_zona?: string): string[] {
  const nombres = new Set(
    tiendas.filter((t) => !cod_zona || t.cod_zona === cod_zona).map((t) => t.departamento),
  );
  return [...nombres].sort((a, b) => a.localeCompare(b, "es"));
}
