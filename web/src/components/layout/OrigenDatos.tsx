"use client";

import { vieneDeApi } from "@/lib/datos/config";
import { nombreMes } from "@/lib/datos/periodo";
import { useDatos } from "@/lib/datos/useDatos";
import { usePeriodo } from "@/lib/datos/usePeriodo";

/**
 * De dónde salen las ventas (API o datos de ejemplo) y hasta qué mes llegan. Mientras la API
 * responde (tarda unos segundos) avisa que está consultando, para que no parezca colgado.
 */
export function OrigenDatos() {
  const { cargando, error } = useDatos("ventas_tienda_mes_canal");
  const { fin } = usePeriodo();
  const desdeApi = vieneDeApi("ventas_tienda_mes_canal");

  if (error) return null; // cada sección ya muestra el error con su botón de reintentar
  if (cargando) {
    return (
      <p role="status" aria-live="polite" className="text-xs text-zinc-500 dark:text-zinc-400">
        {desdeApi ? "Consultando las ventas en la API… puede tardar unos segundos." : "Cargando ventas…"}
      </p>
    );
  }
  return (
    <p className="text-xs text-zinc-500 dark:text-zinc-400">
      {desdeApi ? "Ventas desde la API (Neon dw)" : "Datos de ejemplo"} · corte a {nombreMes(fin)}
    </p>
  );
}

/** Mes de corte de las ventas, para el pie de página. */
export function CorteDatos() {
  const { fin } = usePeriodo();
  return <>{nombreMes(fin)}</>;
}
