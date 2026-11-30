"use client";

import { useMemo } from "react";
import { Cargando } from "@/components/estado/Cargando";
import { ErrorDatos } from "@/components/estado/ErrorDatos";
import { Seccion } from "@/components/layout/Seccion";
import { filtrarVentas, tiendaPasa } from "@/lib/datos/filtros";
import { useFiltros } from "@/lib/datos/FiltrosContexto";
import { useDatos } from "@/lib/datos/useDatos";

const enteros = new Intl.NumberFormat("es-CO");

/** Sección de prueba de los filtros: se reemplaza cuando lleguen los KPIs (#4). */
export function ResumenDatos() {
  const { filtros } = useFiltros();
  const tiendas = useDatos("tiendas");
  const ventas = useDatos("ventas_tienda_mes_canal");

  const resumen = useMemo(() => {
    if (!tiendas.datos || !ventas.datos) return null;
    return {
      tiendas: tiendas.datos.filter((t) => tiendaPasa(t, filtros)).length,
      registros: filtrarVentas(ventas.datos, tiendas.datos, filtros).length,
    };
  }, [tiendas.datos, ventas.datos, filtros]);

  const error = tiendas.error ?? ventas.error;

  return (
    <Seccion titulo="Datos en el filtro">
      {error ? (
        <ErrorDatos
          mensaje={error}
          onReintentar={() => {
            tiendas.reintentar();
            ventas.reintentar();
          }}
        />
      ) : !resumen ? (
        <Cargando lineas={2} />
      ) : (
        <p className="text-zinc-600 dark:text-zinc-400">
          {enteros.format(resumen.tiendas)} tiendas · {enteros.format(resumen.registros)} registros de
          venta (tienda × mes × canal).
        </p>
      )}
    </Seccion>
  );
}
