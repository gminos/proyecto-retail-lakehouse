"use client";

import { useMemo, useState } from "react";
import { Cargando } from "@/components/estado/Cargando";
import { ErrorDatos } from "@/components/estado/ErrorDatos";
import { BarrasHorizontales } from "@/components/graficos/BarrasHorizontales";
import type { FiltrosTablero } from "@/lib/datos/filtros";
import { useFiltros } from "@/lib/datos/FiltrosContexto";
import { useDatos } from "@/lib/datos/useDatos";
import { formatoPesosCompacto, formatoPorcentaje } from "@/lib/formato";
import { resumenMarcas, TOP, topCategorias } from "./agregados";

const COLOR_PROPIA = "var(--serie-2)";
const COLOR_OTRA = "var(--serie-1)";

interface SeccionCategoriasProps {
  filtros?: FiltrosTablero;
}

/** Top de categorías y marcas por venta neta, y % de marca propia (issue #10). */
export function SeccionCategorias({ filtros: filtrosProp }: SeccionCategoriasProps) {
  // Por defecto usa los filtros de la barra (useFiltros); la prop permite fijarlos a mano.
  const { filtros: filtrosGlobales } = useFiltros();
  const filtros = filtrosProp ?? filtrosGlobales;
  const categorias = useDatos("ventas_categoria_mes");
  const marcas = useDatos("ventas_marca_mes");
  const [porPadre, setPorPadre] = useState(false);

  const cats = useMemo(
    () => (categorias.datos ? topCategorias(categorias.datos, filtros, porPadre) : null),
    [categorias.datos, filtros, porPadre],
  );
  const resumen = useMemo(() => (marcas.datos ? resumenMarcas(marcas.datos, filtros) : null), [marcas.datos, filtros]);

  const hayFiltrosQueNoAplican = Boolean(filtros.cod_zona || filtros.departamento || filtros.formato || filtros.cod_canal);

  return (
    <section className="flex flex-col gap-4 rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
      <div className="flex flex-col gap-1">
        <h2 className="font-medium">Categorías y marcas</h2>
        <p
          className={`rounded-md text-xs ${
            hayFiltrosQueNoAplican
              ? "bg-amber-50 px-2.5 py-1.5 text-amber-900 dark:bg-amber-950/50 dark:text-amber-200"
              : "text-zinc-600 dark:text-zinc-400"
          }`}
        >
          Aquí solo aplica el filtro de periodo: las ventas por categoría y marca no vienen por tienda ni
          canal, así que zona, departamento, formato y canal no las cambian.
        </p>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        {/* ---- Categorías ---- */}
        <div className="flex min-w-0 flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-medium">
              Top {TOP} {porPadre ? "categorías padre" : "categorías"}
            </h3>
            <div
              role="group"
              aria-label="Agrupar categorías"
              className="inline-flex rounded-md border border-zinc-300 p-0.5 text-xs dark:border-zinc-700"
            >
              {[
                { valor: false, texto: "Categoría" },
                { valor: true, texto: "Categoría padre" },
              ].map((op) => (
                <button
                  key={op.texto}
                  type="button"
                  aria-pressed={porPadre === op.valor}
                  onClick={() => setPorPadre(op.valor)}
                  className={`rounded px-2.5 py-1 ${
                    porPadre === op.valor
                      ? "bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900"
                      : "text-zinc-700 hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800"
                  }`}
                >
                  {op.texto}
                </button>
              ))}
            </div>
          </div>
          {categorias.error ? (
            <ErrorDatos mensaje={categorias.error} onReintentar={categorias.reintentar} />
          ) : !cats ? (
            <Cargando lineas={8} />
          ) : cats.top.length === 0 ? (
            <SinDatos />
          ) : (
            <>
              <BarrasHorizontales filas={cats.top} ranking />
              <p className="text-xs text-zinc-600 dark:text-zinc-400">
                % sobre la venta neta de las {cats.grupos} {porPadre ? "categorías padre" : "categorías"} (
                {formatoPesosCompacto(cats.total)}).
              </p>
            </>
          )}
        </div>

        {/* ---- Marcas ---- */}
        <div className="flex min-w-0 flex-col gap-3">
          <h3 className="text-sm font-medium">Top {TOP} marcas</h3>
          {marcas.error ? (
            <ErrorDatos mensaje={marcas.error} onReintentar={marcas.reintentar} />
          ) : !resumen ? (
            <Cargando lineas={8} />
          ) : resumen.top.length === 0 ? (
            <SinDatos />
          ) : (
            <>
              <div className="flex flex-wrap items-end justify-between gap-3 rounded-md bg-zinc-50 px-3 py-2 dark:bg-zinc-900">
                <div>
                  <p className="text-xs text-zinc-600 dark:text-zinc-400">% marca propia</p>
                  <p className="text-2xl font-semibold tabular-nums">{formatoPorcentaje(resumen.pctPropia)}</p>
                </div>
                <p className="max-w-56 text-right text-xs text-zinc-600 dark:text-zinc-400">
                  {formatoPesosCompacto(resumen.ventaPropia)} de {formatoPesosCompacto(resumen.total)} ·{" "}
                  {resumen.marcasPropias.join(", ")}
                </p>
              </div>
              <ul className="flex gap-4 text-xs">
                <li className="flex items-center gap-1.5">
                  <span aria-hidden className="size-2.5 rounded-sm" style={{ background: COLOR_PROPIA }} />
                  Marca propia
                </li>
                <li className="flex items-center gap-1.5">
                  <span aria-hidden className="size-2.5 rounded-sm" style={{ background: COLOR_OTRA }} />
                  Otras marcas
                </li>
              </ul>
              <BarrasHorizontales
                ranking
                filas={resumen.top.map((m) => ({
                  ...m,
                  color: m.propia ? COLOR_PROPIA : COLOR_OTRA,
                  detalle: m.propia ? (
                    <span className="rounded bg-zinc-100 px-1.5 py-0.5 font-medium text-zinc-800 dark:bg-zinc-800 dark:text-zinc-200">
                      propia
                    </span>
                  ) : undefined,
                }))}
              />
            </>
          )}
        </div>
      </div>
    </section>
  );
}

function SinDatos() {
  return <p className="text-sm text-zinc-600 dark:text-zinc-400">No hay ventas en este periodo.</p>;
}
