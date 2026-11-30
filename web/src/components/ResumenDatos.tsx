"use client";

import { ConDatos } from "@/components/estado/ConDatos";

/** Sección de prueba de la capa de datos: se reemplaza cuando lleguen los KPIs (#4). */
export function ResumenDatos() {
  return (
    <section className="rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
      <h2 className="mb-3 font-medium">Tiendas</h2>
      <ConDatos archivo="tiendas">
        {(tiendas) => (
          <p className="text-zinc-600 dark:text-zinc-400">
            {tiendas.length} tiendas cargadas, {tiendas.filter((t) => t.estado === "A").length} activas.
          </p>
        )}
      </ConDatos>
    </section>
  );
}
