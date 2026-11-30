"use client";

import { useMemo } from "react";
import { Cargando } from "@/components/estado/Cargando";
import { ErrorDatos } from "@/components/estado/ErrorDatos";
import { filtrarVentas } from "@/lib/datos/filtros";
import { useFiltros } from "@/lib/datos/FiltrosContexto";
import { useDatos } from "@/lib/datos/useDatos";
import { formatoPesos, formatoPesosCompacto } from "@/lib/formato";
import { calcularKpis } from "./calcularKpis";

const enteros = new Intl.NumberFormat("es-CO");
const dosDecimales = new Intl.NumberFormat("es-CO", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const SIN_DATO = "—";

/** Tarjetas de venta neta, # facturas, ticket promedio y unidades por ticket (issue #4). */
export function SeccionKpis() {
  const { filtros } = useFiltros();
  const ventas = useDatos("ventas_tienda_mes_canal");
  const tiendas = useDatos("tiendas");

  const kpis = useMemo(() => {
    if (!ventas.datos || !tiendas.datos) return null;
    return calcularKpis(filtrarVentas(ventas.datos, tiendas.datos, filtros).map((f) => f.venta));
  }, [ventas.datos, tiendas.datos, filtros]);

  const error = ventas.error ?? tiendas.error;
  if (error) {
    return (
      <ErrorDatos
        mensaje={error}
        onReintentar={() => {
          ventas.reintentar();
          tiendas.reintentar();
        }}
      />
    );
  }

  const tarjetas = kpis && [
    {
      titulo: "Venta neta",
      valor: formatoPesos(kpis.ventaNeta),
      nota: `${formatoPesosCompacto(kpis.ventaNeta)} · sin IVA`,
    },
    {
      titulo: "Facturas",
      valor: enteros.format(kpis.facturas),
      nota: "Emitidas en el periodo",
    },
    {
      titulo: "Ticket promedio",
      valor: kpis.ticketPromedio === null ? SIN_DATO : formatoPesos(kpis.ticketPromedio),
      nota: "Venta neta / facturas",
    },
    {
      titulo: "Unidades por ticket",
      valor: kpis.unidadesPorTicket === null ? SIN_DATO : dosDecimales.format(kpis.unidadesPorTicket),
      nota: "Unidades / facturas",
    },
  ];

  return (
    <section aria-label="Indicadores principales" className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      {tarjetas
        ? tarjetas.map((t) => (
            <div
              key={t.titulo}
              className="flex min-w-0 flex-col gap-1 rounded-lg border border-zinc-200 p-4 dark:border-zinc-800"
            >
              <h2 className="text-sm font-medium text-zinc-600 dark:text-zinc-400">{t.titulo}</h2>
              <p className="truncate text-2xl font-semibold tabular-nums tracking-tight" title={t.valor}>
                {t.valor}
              </p>
              <p className="text-xs text-zinc-500 dark:text-zinc-400">{t.nota}</p>
            </div>
          ))
        : Array.from({ length: 4 }, (_, i) => (
            <div key={i} className="rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
              <Cargando lineas={3} />
            </div>
          ))}
    </section>
  );
}
