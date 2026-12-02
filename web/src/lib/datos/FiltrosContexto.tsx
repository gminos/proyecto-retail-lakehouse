"use client";

import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { aplicarCambio } from "./estadoFiltros";
import type { FiltrosTablero } from "./filtros";
import { usePeriodo } from "./usePeriodo";

interface ContextoFiltros {
  /** Filtros activos; un campo ausente no filtra. Pasar tal cual a `filtrarVentas`, `tiendaPasa`, etc. */
  filtros: FiltrosTablero;
  cambiarFiltro: <C extends keyof FiltrosTablero>(campo: C, valor: FiltrosTablero[C] | null) => void;
  limpiar: () => void;
  hayFiltros: boolean;
}

const Contexto = createContext<ContextoFiltros | null>(null);
const SIN_FILTROS: FiltrosTablero = {};

/** Estado de filtros compartido por todas las secciones del tablero. */
export function FiltrosProvider({ children }: { children: ReactNode }) {
  const [filtros, setFiltros] = useState<FiltrosTablero>(SIN_FILTROS);
  const { inicio, fin } = usePeriodo();

  const cambiarFiltro = useCallback<ContextoFiltros["cambiarFiltro"]>(
    (campo, valor) => {
      setFiltros((previos) => aplicarCambio(previos, campo, valor, { inicio, fin }));
    },
    [inicio, fin],
  );

  const limpiar = useCallback(() => setFiltros(SIN_FILTROS), []);

  const valor = useMemo<ContextoFiltros>(
    () => ({ filtros, cambiarFiltro, limpiar, hayFiltros: Object.keys(filtros).length > 0 }),
    [filtros, cambiarFiltro, limpiar],
  );

  return <Contexto.Provider value={valor}>{children}</Contexto.Provider>;
}

/** @example const { filtros } = useFiltros(); const filas = filtrarVentas(ventas, tiendas, filtros); */
export function useFiltros(): ContextoFiltros {
  const contexto = useContext(Contexto);
  if (!contexto) throw new Error("useFiltros debe usarse dentro de <FiltrosProvider>.");
  return contexto;
}
