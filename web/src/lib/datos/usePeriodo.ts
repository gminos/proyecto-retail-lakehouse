"use client";

import { useMemo } from "react";
import { periodoDe, type Periodo } from "./periodo";
import { useDatos } from "./useDatos";

/** Periodo cubierto por las ventas (de la API o del mock). Comparte la carga con las secciones. */
export function usePeriodo(): Periodo {
  const { datos } = useDatos("ventas_tienda_mes_canal");
  return useMemo(() => periodoDe(datos), [datos]);
}
