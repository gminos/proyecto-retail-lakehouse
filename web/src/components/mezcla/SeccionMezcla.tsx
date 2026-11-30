"use client";

import { useMemo, useState } from "react";
import { Cargando } from "@/components/estado/Cargando";
import { ErrorDatos } from "@/components/estado/ErrorDatos";
import type { FiltrosTablero } from "@/lib/datos/filtros";
import { useFiltros } from "@/lib/datos/FiltrosContexto";
import { useDatos } from "@/lib/datos/useDatos";
import { formatoPesos, formatoPesosCompacto, formatoPorcentaje } from "@/lib/formato";
import { mezclaCanales, participacionPagos } from "./agregados";
import { COLOR_SERIE, MezclaCanalesGrafico } from "./MezclaCanalesGrafico";


interface SeccionMezclaProps {
  filtros?: FiltrosTablero;
}

/** Mezcla de canales en la venta neta y de medios de pago en lo pagado (issue #8). */
export function SeccionMezcla({ filtros: filtrosProp }: SeccionMezclaProps) {
  // Por defecto usa los filtros de la barra (useFiltros); la prop permite fijarlos a mano.
  const { filtros: filtrosGlobales } = useFiltros();
  const filtros = filtrosProp ?? filtrosGlobales;
  const ventas = useDatos("ventas_tienda_mes_canal");
  const pagos = useDatos("pagos_tienda_mes_medio");
  const tiendas = useDatos("tiendas");
  const canales = useDatos("canales");
  const medios = useDatos("medios_pago");
  const [porTipo, setPorTipo] = useState(false);

  const archivos = [ventas, pagos, tiendas, canales, medios];
  const error = archivos.find((a) => a.error)?.error ?? null;
  const reintentar = () => archivos.forEach((a) => a.reintentar());

  const mezcla = useMemo(
    () =>
      ventas.datos && tiendas.datos && canales.datos
        ? mezclaCanales(ventas.datos, tiendas.datos, canales.datos, filtros)
        : null,
    [ventas.datos, tiendas.datos, canales.datos, filtros],
  );

  const participacion = useMemo(
    () =>
      pagos.datos && tiendas.datos && medios.datos
        ? participacionPagos(pagos.datos, tiendas.datos, medios.datos, filtros, porTipo)
        : null,
    [pagos.datos, tiendas.datos, medios.datos, filtros, porTipo],
  );

  if (error) {
    return (
      <section className="rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
        <h2 className="mb-3 font-medium">Canales y medios de pago</h2>
        <ErrorDatos mensaje={error} onReintentar={reintentar} />
      </section>
    );
  }

  return (
    <section className="grid gap-6 rounded-lg border border-zinc-200 p-4 lg:grid-cols-5 dark:border-zinc-800">
      {/* ---- Canales ---- */}
      <div className="flex min-w-0 flex-col gap-3 lg:col-span-3">
        <h2 className="font-medium">Participación por canal en la venta neta</h2>
        {!mezcla ? (
          <Cargando alto="h-72" />
        ) : mezcla.porMes.length === 0 ? (
          <SinDatos />
        ) : (
          <>
            {/* Leyenda con la participación del periodo: identifica cada color con texto. */}
            <ul className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm sm:grid-cols-4">
              {mezcla.totales.map((c, i) => (
                <li key={c.cod_canal} className="flex min-w-0 items-start gap-2">
                  <span
                    aria-hidden
                    className="mt-1 size-3 shrink-0 rounded-sm"
                    style={{ background: COLOR_SERIE[i % COLOR_SERIE.length] }}
                  />
                  <span className="min-w-0">
                    <span className="block leading-tight">{c.nombre}</span>
                    <span className="text-zinc-600 tabular-nums dark:text-zinc-400">
                      {formatoPorcentaje(c.participacion)} · {formatoPesosCompacto(c.venta_neta)}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
            <MezclaCanalesGrafico mezcla={mezcla} />
          </>
        )}
      </div>

      {/* ---- Medios de pago ---- */}
      <div className="flex min-w-0 flex-col gap-3 lg:col-span-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-medium">Participación por medio de pago</h2>
          <div
            role="group"
            aria-label="Agrupar medios de pago"
            className="inline-flex rounded-md border border-zinc-300 p-0.5 text-xs dark:border-zinc-700"
          >
            {[
              { valor: false, texto: "Por medio" },
              { valor: true, texto: "Por tipo" },
            ].map((op) => (
              <button
                key={op.texto}
                type="button"
                aria-pressed={porTipo === op.valor}
                onClick={() => setPorTipo(op.valor)}
                className={`rounded px-2.5 py-1 ${
                  porTipo === op.valor
                    ? "bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900"
                    : "text-zinc-700 hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800"
                }`}
              >
                {op.texto}
              </button>
            ))}
          </div>
        </div>
        <p
          className={`rounded-md px-2.5 py-1.5 text-xs ${
            filtros.cod_canal
              ? "bg-amber-50 text-amber-900 dark:bg-amber-950/50 dark:text-amber-200"
              : "text-zinc-600 dark:text-zinc-400"
          }`}
        >
          {filtros.cod_canal ? "El filtro de canal no se aplica aquí: " : "Nota: "}
          los pagos no traen canal, así que esta vista incluye todos los canales.
        </p>
        {!participacion ? (
          <Cargando lineas={6} />
        ) : participacion.length === 0 ? (
          <SinDatos />
        ) : (
          <BarrasPago filas={participacion} />
        )}
      </div>
    </section>
  );
}

function BarrasPago({ filas }: { filas: ReturnType<typeof participacionPagos> }) {
  const maximo = filas[0]?.participacion ?? 0;
  return (
    <ul className="flex flex-col gap-2.5">
      {filas.map((f) => (
        <li key={f.clave} title={`${f.nombre}: ${formatoPesos(f.valor)}`}>
          <div className="mb-1 flex items-baseline justify-between gap-2 text-sm">
            <span className="min-w-0 truncate">
              {f.nombre}
              {f.tipo && <span className="ml-1.5 text-xs text-zinc-500 dark:text-zinc-400">{f.tipo.toLowerCase()}</span>}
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
                background: "var(--serie-1)",
              }}
            />
          </div>
        </li>
      ))}
    </ul>
  );
}

function SinDatos() {
  return <p className="text-sm text-zinc-600 dark:text-zinc-400">No hay datos con estos filtros.</p>;
}
