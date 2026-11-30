"use client";

import { useMemo, useState } from "react";
import { Cargando } from "@/components/estado/Cargando";
import { ErrorDatos } from "@/components/estado/ErrorDatos";
import { useFiltros } from "@/lib/datos/FiltrosContexto";
import type { FormatoTienda, Tienda } from "@/lib/datos/tipos";
import { useDatos } from "@/lib/datos/useDatos";
import { formatoPesos, formatoPesosCompacto, formatoPorcentaje } from "@/lib/formato";
import {
  cumplimientoTiendas,
  rankingTiendas,
  TOP,
  type Criterio,
  type FilaRanking,
  type Semaforo,
} from "./agregados";

const NOMBRE_FORMATO: Record<FormatoTienda, string> = { SUPER: "Súper", HIPER: "Híper", EXPRESS: "Express" };

const ESTILO_SEMAFORO: Record<Semaforo, { texto: string; clase: string }> = {
  rojo: { texto: "< 90 %", clase: "bg-red-100 text-red-800 dark:bg-red-950/60 dark:text-red-200" },
  amarillo: { texto: "90–100 %", clase: "bg-amber-100 text-amber-900 dark:bg-amber-950/60 dark:text-amber-200" },
  verde: { texto: "≥ 100 %", clase: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-200" },
};

/** Ranking de tiendas (top y bottom 10, por venta o por m²) y cumplimiento de meta (issue #5). */
export function SeccionRanking() {
  const { filtros } = useFiltros();
  const ventas = useDatos("ventas_tienda_mes_canal");
  const tiendas = useDatos("tiendas");
  const metas = useDatos("metas_tienda_mes");
  const [criterio, setCriterio] = useState<Criterio>("venta");

  const ranking = useMemo(
    () => (ventas.datos && tiendas.datos ? rankingTiendas(ventas.datos, tiendas.datos, filtros, criterio) : null),
    [ventas.datos, tiendas.datos, filtros, criterio],
  );
  const cumplimiento = useMemo(
    () =>
      ventas.datos && tiendas.datos && metas.datos
        ? cumplimientoTiendas(ventas.datos, metas.datos, tiendas.datos, filtros)
        : null,
    [ventas.datos, tiendas.datos, metas.datos, filtros],
  );

  const errorRanking = ventas.error ?? tiendas.error;
  const errorMetas = errorRanking ?? metas.error;
  const reintentar = () => {
    ventas.reintentar();
    tiendas.reintentar();
    metas.reintentar();
  };

  return (
    <section className="flex flex-col gap-6 rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
      {/* ---- Ranking ---- */}
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-medium">Ranking de tiendas</h2>
          <div
            role="group"
            aria-label="Criterio del ranking"
            className="inline-flex rounded-md border border-zinc-300 p-0.5 text-xs dark:border-zinc-700"
          >
            {[
              { valor: "venta" as const, texto: "Venta neta" },
              { valor: "m2" as const, texto: "Por m²" },
            ].map((op) => (
              <button
                key={op.valor}
                type="button"
                aria-pressed={criterio === op.valor}
                onClick={() => setCriterio(op.valor)}
                className={`rounded px-2.5 py-1 ${
                  criterio === op.valor
                    ? "bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900"
                    : "text-zinc-700 hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800"
                }`}
              >
                {op.texto}
              </button>
            ))}
          </div>
        </div>

        {errorRanking ? (
          <ErrorDatos mensaje={errorRanking} onReintentar={reintentar} />
        ) : !ranking ? (
          <div className="grid gap-6 md:grid-cols-2">
            <Cargando lineas={10} />
            <Cargando lineas={10} />
          </div>
        ) : ranking.total === 0 ? (
          <p className="text-sm text-zinc-600 dark:text-zinc-400">No hay tiendas con ventas en este filtro.</p>
        ) : (
          <>
            <div className="grid gap-6 md:grid-cols-2">
              <ListaRanking
                titulo={ranking.total <= TOP ? `Todas (${ranking.total})` : `Top ${ranking.top.length}`}
                filas={ranking.top}
                criterio={criterio}
                maximo={ranking.top[0]?.valor ?? 0}
                color="var(--serie-1)"
              />
              {ranking.bottom.length > 0 && (
                <ListaRanking
                  titulo={`Bottom ${ranking.bottom.length}`}
                  filas={ranking.bottom}
                  criterio={criterio}
                  maximo={ranking.top[0]?.valor ?? 0}
                  color="var(--serie-2)"
                  desde={ranking.total}
                  descendente
                />
              )}
            </div>
            {criterio === "m2" && ranking.sinArea > 0 && (
              <p className="text-xs text-zinc-600 dark:text-zinc-400">
                {ranking.sinArea} {ranking.sinArea === 1 ? "tienda no tiene" : "tiendas no tienen"} área de venta
                registrada y no {ranking.sinArea === 1 ? "entra" : "entran"} al ranking por m².
              </p>
            )}
          </>
        )}
      </div>

      {/* ---- Cumplimiento de meta ---- */}
      <div className="flex flex-col gap-3">
        <div className="flex flex-col gap-1">
          <h2 className="font-medium">Cumplimiento de meta</h2>
          <p
            className={`rounded-md text-xs ${
              filtros.cod_canal
                ? "bg-amber-50 px-2.5 py-1.5 text-amber-900 dark:bg-amber-950/50 dark:text-amber-200"
                : "text-zinc-600 dark:text-zinc-400"
            }`}
          >
            Venta neta de la tienda en el periodo / suma de sus metas del mismo periodo. El filtro de canal no
            aplica aquí: la meta es por tienda, con todos los canales.
          </p>
        </div>

        {errorMetas ? (
          <ErrorDatos mensaje={errorMetas} onReintentar={reintentar} />
        ) : !cumplimiento ? (
          <Cargando lineas={6} />
        ) : cumplimiento.filas.length === 0 ? (
          <p className="text-sm text-zinc-600 dark:text-zinc-400">No hay metas para este filtro.</p>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2 text-sm">
              {cumplimiento.global !== null && (
                <span className="mr-2">
                  Global <strong className="tabular-nums">{formatoPorcentaje(cumplimiento.global)}</strong>
                </span>
              )}
              {(["rojo", "amarillo", "verde"] as const).map((s) => (
                <span key={s} className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${ESTILO_SEMAFORO[s].clase}`}>
                  {ESTILO_SEMAFORO[s].texto}: {cumplimiento.conteo[s]}
                </span>
              ))}
            </div>
            <div className="max-h-96 overflow-auto rounded-md border border-zinc-200 dark:border-zinc-800">
              <table className="w-full text-sm">
                <caption className="sr-only">Cumplimiento de meta por tienda, de menor a mayor</caption>
                <thead className="sticky top-0 bg-zinc-50 text-left text-xs text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400">
                  <tr>
                    <th scope="col" className="px-3 py-2 font-medium">Tienda</th>
                    <th scope="col" className="hidden px-3 py-2 text-right font-medium sm:table-cell">Venta neta</th>
                    <th scope="col" className="hidden px-3 py-2 text-right font-medium sm:table-cell">Meta</th>
                    <th scope="col" className="px-3 py-2 text-right font-medium">Cumplimiento</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-100 dark:divide-zinc-800">
                  {cumplimiento.filas.map((f) => (
                    <tr key={f.tienda.cod_tienda}>
                      <td className="px-3 py-2">
                        <NombreTienda tienda={f.tienda} />
                        <span className="block text-xs text-zinc-500 tabular-nums sm:hidden dark:text-zinc-400">
                          {formatoPesosCompacto(f.ventaNeta)} de {formatoPesosCompacto(f.meta)}
                        </span>
                      </td>
                      <td className="hidden px-3 py-2 text-right tabular-nums sm:table-cell">{formatoPesos(f.ventaNeta)}</td>
                      <td className="hidden px-3 py-2 text-right tabular-nums sm:table-cell">{formatoPesos(f.meta)}</td>
                      <td className="px-3 py-2 text-right">
                        <span
                          className={`inline-block rounded-full px-2 py-0.5 text-xs font-medium tabular-nums ${ESTILO_SEMAFORO[f.semaforo].clase}`}
                          title={ESTILO_SEMAFORO[f.semaforo].texto}
                        >
                          {formatoPorcentaje(f.cumplimiento)}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </section>
  );
}

function NombreTienda({ tienda }: { tienda: Tienda }) {
  return (
    <span className="min-w-0">
      <span className="block truncate">{tienda.nombre}</span>
      <span className="block truncate text-xs text-zinc-500 dark:text-zinc-400">
        {tienda.municipio} · {NOMBRE_FORMATO[tienda.formato]}
      </span>
    </span>
  );
}

interface ListaRankingProps {
  titulo: string;
  filas: FilaRanking[];
  criterio: Criterio;
  /** Valor de referencia para el largo de las barras (el primero del top). */
  maximo: number;
  color: string;
  /** Posición de la primera fila; en el bottom se cuenta hacia atrás desde el total. */
  desde?: number;
  descendente?: boolean;
}

function ListaRanking({ titulo, filas, criterio, maximo, color, desde = 1, descendente = false }: ListaRankingProps) {
  const valorTexto = (f: FilaRanking) =>
    criterio === "m2" ? `${formatoPesos(f.valor)}/m²` : formatoPesosCompacto(f.valor);

  return (
    <div className="flex min-w-0 flex-col gap-2">
      <h3 className="text-sm font-medium">{titulo}</h3>
      <ol className="flex flex-col gap-2.5">
        {filas.map((f, i) => (
          <li key={f.tienda.cod_tienda} title={`${f.tienda.nombre}: ${formatoPesos(f.ventaNeta)}`}>
            <div className="mb-1 flex items-start justify-between gap-2 text-sm">
              <span className="flex min-w-0 gap-1.5">
                <span className="w-6 shrink-0 text-right text-xs leading-5 text-zinc-500 tabular-nums dark:text-zinc-400">
                  {descendente ? desde - i : desde + i}.
                </span>
                <NombreTienda tienda={f.tienda} />
              </span>
              <span className="shrink-0 tabular-nums">{valorTexto(f)}</span>
            </div>
            <div className="ml-7.5 h-1.5 rounded-full bg-zinc-100 dark:bg-zinc-800">
              <div
                className="h-full rounded-full"
                style={{ width: `${maximo > 0 ? (f.valor / maximo) * 100 : 0}%`, background: color }}
              />
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}
