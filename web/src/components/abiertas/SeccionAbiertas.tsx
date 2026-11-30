"use client";

import { useMemo, useSyncExternalStore } from "react";
import { Cargando } from "@/components/estado/Cargando";
import { ErrorDatos } from "@/components/estado/ErrorDatos";
import { tiendaPasa } from "@/lib/datos/filtros";
import { useFiltros } from "@/lib/datos/FiltrosContexto";
import type { FormatoTienda, Tienda } from "@/lib/datos/tipos";
import { useDatos } from "@/lib/datos/useDatos";
import { formatoPorcentaje } from "@/lib/formato";
import {
  horaCorta,
  momentoColombia,
  NOMBRE_DIA,
  textoHorario,
  tiendasAbiertas,
  ZONA_HORARIA,
  type TiendaHorario,
} from "./horario";

const NOMBRE_FORMATO: Record<FormatoTienda, string> = { SUPER: "Súper", HIPER: "Híper", EXPRESS: "Express" };
const UN_MINUTO = 60_000;

// Reloj que cambia una vez por minuto (alineado al cambio de minuto) y al volver a la pestaña.
function suscribirMinuto(aviso: () => void) {
  let intervalo: ReturnType<typeof setInterval> | undefined;
  const inicio = setTimeout(() => {
    aviso();
    intervalo = setInterval(aviso, UN_MINUTO);
  }, UN_MINUTO - (Date.now() % UN_MINUTO));
  document.addEventListener("visibilitychange", aviso);
  return () => {
    clearTimeout(inicio);
    clearInterval(intervalo);
    document.removeEventListener("visibilitychange", aviso);
  };
}
const minutoActual = () => Math.floor(Date.now() / UN_MINUTO);
// En el servidor (prerender) no hay "ahora": se muestra el skeleton.
const sinMinuto = () => null;

const horaColombia = new Intl.DateTimeFormat("es-CO", {
  timeZone: ZONA_HORARIA,
  hour: "numeric",
  minute: "2-digit",
});

/** Cuántas y cuáles tiendas activas están abiertas ahora, en hora de Colombia (issue #6). */
export function SeccionAbiertas() {
  const { filtros } = useFiltros();
  const tiendas = useDatos("tiendas");
  const horarios = useDatos("horarios_vigentes");
  const minuto = useSyncExternalStore(suscribirMinuto, minutoActual, sinMinuto);

  const ahora = minuto === null ? null : new Date(minuto * UN_MINUTO);
  const momento = useMemo(() => (minuto === null ? null : momentoColombia(new Date(minuto * UN_MINUTO))), [minuto]);

  const resultado = useMemo(
    () => (tiendas.datos && horarios.datos && momento ? tiendasAbiertas(tiendas.datos, horarios.datos, filtros, momento) : null),
    [tiendas.datos, horarios.datos, filtros, momento],
  );
  const inactivas = useMemo(
    () => tiendas.datos?.filter((t) => t.estado !== "A" && tiendaPasa(t, filtros)).length ?? 0,
    [tiendas.datos, filtros],
  );

  const error = tiendas.error ?? horarios.error;

  return (
    <section className="flex flex-col gap-4 rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
      <div className="flex flex-col gap-1">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="font-medium">Tiendas abiertas ahora</h2>
          {momento && ahora && (
            <p className="text-sm text-zinc-600 dark:text-zinc-400">
              <time dateTime={ahora.toISOString()}>
                {NOMBRE_DIA[momento.dia]} {horaColombia.format(ahora)}
              </time>{" "}
              · hora de Colombia
            </p>
          )}
        </div>
        <p
          className={`rounded-md text-xs ${
            filtros.desde || filtros.hasta || filtros.cod_canal
              ? "bg-amber-50 px-2.5 py-1.5 text-amber-900 dark:bg-amber-950/50 dark:text-amber-200"
              : "text-zinc-600 dark:text-zinc-400"
          }`}
        >
          Aplican zona, departamento y formato; el periodo y el canal no cambian esta sección. Solo cuentan
          tiendas activas
          {inactivas > 0 && ` (${inactivas} ${inactivas === 1 ? "está cerrada o en remodelación" : "están cerradas o en remodelación"})`}
          . Se actualiza cada minuto.
        </p>
      </div>

      {error ? (
        <ErrorDatos
          mensaje={error}
          onReintentar={() => {
            tiendas.reintentar();
            horarios.reintentar();
          }}
        />
      ) : !resultado || !momento ? (
        <Cargando lineas={6} />
      ) : resultado.total === 0 ? (
        <p className="text-sm text-zinc-600 dark:text-zinc-400">No hay tiendas activas en este filtro.</p>
      ) : (
        <>
          <div className="flex flex-col gap-2">
            <p className="text-lg">
              <strong className="text-2xl font-semibold tabular-nums">{resultado.abiertas.length}</strong> de{" "}
              <span className="tabular-nums">{resultado.total}</span> tiendas abiertas
              <span className="ml-2 text-sm text-zinc-600 tabular-nums dark:text-zinc-400">
                ({formatoPorcentaje(resultado.abiertas.length / resultado.total, 0)})
              </span>
            </p>
            <div
              className="h-2 rounded-full bg-zinc-100 dark:bg-zinc-800"
              role="img"
              aria-label={`${resultado.abiertas.length} de ${resultado.total} tiendas abiertas`}
            >
              <div
                className="h-full rounded-full"
                style={{
                  width: `${(resultado.abiertas.length / resultado.total) * 100}%`,
                  background: "var(--serie-3)",
                }}
              />
            </div>
          </div>

          {resultado.abiertas.length > 0 && (
            <ListaTiendas
              filas={resultado.abiertas}
              detalle={({ horario }) => (horario?.es_24h ? "24 horas" : `Hasta las ${horaCorta(cierreVisible(horario?.hora_cierre))}`)}
            />
          )}

          {resultado.cerradas.length > 0 && (
            <details className="group">
              <summary className="cursor-pointer text-sm font-medium text-zinc-700 select-none hover:underline dark:text-zinc-300">
                Ver tiendas cerradas ahora ({resultado.cerradas.length})
              </summary>
              <div className="mt-3">
                <ListaTiendas
                  filas={resultado.cerradas}
                  detalle={({ horario }) => {
                    if (!horario?.hora_apertura || !horario.hora_cierre) return textoHorario(horario);
                    const [h, m] = horario.hora_apertura.split(":").map(Number);
                    return h * 60 + m > momento.minutos
                      ? `Abre a las ${horaCorta(horario.hora_apertura)}`
                      : `Cerró a las ${horaCorta(horario.hora_cierre)}`;
                  }}
                />
              </div>
            </details>
          )}
        </>
      )}
    </section>
  );
}

function cierreVisible(hhmm: string | null | undefined): string {
  if (!hhmm) return "";
  return hhmm === "23:59" ? "24:00" : hhmm;
}

function ListaTiendas({ filas, detalle }: { filas: TiendaHorario[]; detalle: (f: TiendaHorario) => string }) {
  return (
    <ul className="grid max-h-80 grid-cols-1 gap-x-6 gap-y-2 overflow-y-auto pr-1 sm:grid-cols-2 lg:grid-cols-3">
      {filas.map((f) => (
        <li key={f.tienda.cod_tienda} className="flex min-w-0 items-start justify-between gap-2 border-b border-zinc-100 pb-2 text-sm dark:border-zinc-800">
          <NombreTienda tienda={f.tienda} />
          <span className="shrink-0 text-xs text-zinc-600 tabular-nums dark:text-zinc-400">{detalle(f)}</span>
        </li>
      ))}
    </ul>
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
