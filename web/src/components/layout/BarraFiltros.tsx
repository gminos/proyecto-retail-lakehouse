"use client";

import { useId, useMemo, type ReactNode } from "react";
import { ErrorDatos } from "@/components/estado/ErrorDatos";
import { departamentosDe } from "@/lib/datos/estadoFiltros";
import { useFiltros } from "@/lib/datos/FiltrosContexto";
import { nombreMes } from "@/lib/datos/periodo";
import type { FormatoTienda } from "@/lib/datos/tipos";
import { useDatos } from "@/lib/datos/useDatos";
import { usePeriodo } from "@/lib/datos/usePeriodo";

const FORMATOS: { valor: FormatoTienda; nombre: string }[] = [
  { valor: "SUPER", nombre: "Súper" },
  { valor: "HIPER", nombre: "Híper" },
  { valor: "EXPRESS", nombre: "Express" },
];

const ordenarEs = (a: string, b: string) => a.localeCompare(b, "es");

/** Filtros globales: periodo, zona, departamento, formato y canal. */
export function BarraFiltros() {
  const { filtros, cambiarFiltro, limpiar, hayFiltros } = useFiltros();
  const zonas = useDatos("zonas");
  const canales = useDatos("canales");
  const tiendas = useDatos("tiendas");
  const periodo = usePeriodo();

  const departamentos = useMemo(
    () => (tiendas.datos ? departamentosDe(tiendas.datos, filtros.cod_zona) : []),
    [tiendas.datos, filtros.cod_zona],
  );

  const cambiarZona = (cod_zona: string) => {
    cambiarFiltro("cod_zona", cod_zona);
    // Si el departamento elegido no está en la nueva zona, se suelta.
    if (cod_zona && filtros.departamento && tiendas.datos) {
      if (!departamentosDe(tiendas.datos, cod_zona).includes(filtros.departamento)) {
        cambiarFiltro("departamento", null);
      }
    }
  };

  const error = zonas.error ?? canales.error ?? tiendas.error;
  const reintentar = () => {
    zonas.reintentar();
    canales.reintentar();
    tiendas.reintentar();
  };

  const desde = filtros.desde ?? periodo.inicio;
  const hasta = filtros.hasta ?? periodo.fin;

  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-2 items-end gap-3 sm:grid-cols-3 lg:grid-cols-[repeat(6,minmax(0,1fr))_auto]">
        <Campo etiqueta="Desde">
          {(id) => (
            <select id={id} className={CLASE_SELECT} value={desde} onChange={(e) => cambiarFiltro("desde", e.target.value)}>
              {periodo.meses.map((m) => (
                <option key={m} value={m}>
                  {nombreMes(m)}
                </option>
              ))}
            </select>
          )}
        </Campo>

        <Campo etiqueta="Hasta">
          {(id) => (
            <select id={id} className={CLASE_SELECT} value={hasta} onChange={(e) => cambiarFiltro("hasta", e.target.value)}>
              {periodo.meses.filter((m) => m >= desde).map((m) => (
                <option key={m} value={m}>
                  {nombreMes(m)}
                </option>
              ))}
            </select>
          )}
        </Campo>

        <Campo etiqueta="Zona">
          {(id) => (
            <select
              id={id}
              className={CLASE_SELECT}
              value={filtros.cod_zona ?? ""}
              disabled={!zonas.datos}
              onChange={(e) => cambiarZona(e.target.value)}
            >
              <option value="">Todas</option>
              {zonas.datos
                ?.toSorted((a, b) => ordenarEs(a.nombre, b.nombre))
                .map((z) => (
                  <option key={z.cod_zona} value={z.cod_zona}>
                    {z.nombre}
                  </option>
                ))}
            </select>
          )}
        </Campo>

        <Campo etiqueta="Departamento">
          {(id) => (
            <select
              id={id}
              className={CLASE_SELECT}
              value={filtros.departamento ?? ""}
              disabled={!tiendas.datos}
              onChange={(e) => cambiarFiltro("departamento", e.target.value)}
            >
              <option value="">Todos</option>
              {departamentos.map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </select>
          )}
        </Campo>

        <Campo etiqueta="Formato">
          {(id) => (
            <select
              id={id}
              className={CLASE_SELECT}
              value={filtros.formato ?? ""}
              onChange={(e) => cambiarFiltro("formato", (e.target.value || null) as FormatoTienda | null)}
            >
              <option value="">Todos</option>
              {FORMATOS.map((f) => (
                <option key={f.valor} value={f.valor}>
                  {f.nombre}
                </option>
              ))}
            </select>
          )}
        </Campo>

        <Campo etiqueta="Canal">
          {(id) => (
            <select
              id={id}
              className={CLASE_SELECT}
              value={filtros.cod_canal ?? ""}
              disabled={!canales.datos}
              onChange={(e) => cambiarFiltro("cod_canal", e.target.value)}
            >
              <option value="">Todos</option>
              {canales.datos?.map((c) => (
                <option key={c.cod_canal} value={c.cod_canal}>
                  {c.nombre}
                </option>
              ))}
            </select>
          )}
        </Campo>

        <button
          type="button"
          onClick={limpiar}
          disabled={!hayFiltros}
          className="col-span-2 h-9 rounded-md border border-zinc-300 px-3 text-sm font-medium hover:bg-zinc-100 disabled:cursor-not-allowed disabled:opacity-50 sm:col-span-1 dark:border-zinc-700 dark:hover:bg-zinc-800"
        >
          Limpiar filtros
        </button>
      </div>

      {error && <ErrorDatos mensaje={error} onReintentar={reintentar} />}
    </div>
  );
}

const CLASE_SELECT =
  "h-9 w-full rounded-md border border-zinc-300 bg-white px-2 text-sm disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-900";

function Campo({ etiqueta, children }: { etiqueta: string; children: (id: string) => ReactNode }) {
  const id = useId();
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <label htmlFor={id} className="text-xs font-medium text-zinc-600 dark:text-zinc-400">
        {etiqueta}
      </label>
      {children(id)}
    </div>
  );
}
