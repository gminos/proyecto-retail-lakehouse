"use client";

import dynamic from "next/dynamic";
import { useMemo } from "react";
import { Cargando } from "@/components/estado/Cargando";
import { ErrorDatos } from "@/components/estado/ErrorDatos";
import type { FiltrosTablero } from "@/lib/datos/filtros";
import { useFiltros } from "@/lib/datos/FiltrosContexto";
import { useDatos } from "@/lib/datos/useDatos";
import { colorCalor, formatoPesosCompacto } from "@/lib/formato";
import { matrizDepartamentoMes, ventaPorMunicipio } from "./agregados";
import { MatrizDepartamentoMes } from "./MatrizDepartamentoMes";

const MapaMunicipios = dynamic(() => import("./MapaMunicipios"), {
  ssr: false,
  loading: () => <Cargando alto="h-full" />,
});

interface SeccionMapaProps {
  filtros?: FiltrosTablero;
}

/** Mapa de venta neta por municipio y matriz departamento × mes (issue #7). */
export function SeccionMapa({ filtros: filtrosProp }: SeccionMapaProps) {
  // Por defecto usa los filtros de la barra (useFiltros); la prop permite fijarlos a mano.
  const { filtros: filtrosGlobales } = useFiltros();
  const filtros = filtrosProp ?? filtrosGlobales;
  const ventas = useDatos("ventas_tienda_mes_canal");
  const tiendas = useDatos("tiendas");

  const datos = useMemo(() => {
    if (!ventas.datos || !tiendas.datos) return null;
    return {
      municipios: ventaPorMunicipio(ventas.datos, tiendas.datos, filtros),
      matriz: matrizDepartamentoMes(ventas.datos, tiendas.datos, filtros),
    };
  }, [ventas.datos, tiendas.datos, filtros]);

  const error = ventas.error ?? tiendas.error;
  const reintentar = () => {
    ventas.reintentar();
    tiendas.reintentar();
  };

  return (
    <section className="flex flex-col gap-6 rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="font-medium">Venta neta por municipio</h2>
          {datos && (
            <p className="text-sm text-zinc-600 dark:text-zinc-400">
              {datos.municipios.length} municipios
            </p>
          )}
        </div>
        {error ? (
          <ErrorDatos mensaje={error} onReintentar={reintentar} />
        ) : !datos ? (
          <Cargando alto="h-80 sm:h-[28rem]" />
        ) : (
          <>
            <div className="relative z-0 h-80 sm:h-[28rem]">
              <MapaMunicipios municipios={datos.municipios} />
            </div>
            <Leyenda maximo={datos.municipios[0]?.venta_neta ?? 0} />
          </>
        )}
      </div>

      <div className="flex flex-col gap-3">
        <h2 className="font-medium">Venta neta por departamento y mes</h2>
        {error ? null : !datos ? <Cargando alto="h-64" /> : <MatrizDepartamentoMes matriz={datos.matriz} />}
      </div>
    </section>
  );
}

function Leyenda({ maximo }: { maximo: number }) {
  return (
    <div className="flex items-center gap-2 text-xs text-zinc-600 dark:text-zinc-400">
      <span>{formatoPesosCompacto(0)}</span>
      <span
        aria-hidden
        className="h-2.5 w-40 rounded-full"
        style={{
          background: `linear-gradient(to right, ${[0, 0.33, 0.66, 1].map(colorCalor).join(", ")})`,
        }}
      />
      <span>{formatoPesosCompacto(maximo)}</span>
      <span className="ml-2">El tamaño y el color del círculo crecen con la venta neta.</span>
    </div>
  );
}
