"use client";

import { useMemo, useState } from "react";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Cargando } from "@/components/estado/Cargando";
import { ErrorDatos } from "@/components/estado/ErrorDatos";
import type { FiltrosTablero } from "@/lib/datos/filtros";
import { useFiltros } from "@/lib/datos/FiltrosContexto";
import type { FormatoTienda } from "@/lib/datos/tipos";
import { useDatos } from "@/lib/datos/useDatos";
import { colorCalor, formatoPesos, formatoPesosCompacto } from "@/lib/formato";
import { DIAS, HORAS, matrizDiaHora, maximoPromedio, perfilPorHora, type MatrizDiaHora } from "./agregados";

const FORMATOS: { valor: FormatoTienda | null; texto: string }[] = [
  { valor: null, texto: "Todos" },
  { valor: "SUPER", texto: "Súper" },
  { valor: "HIPER", texto: "Híper" },
  { valor: "EXPRESS", texto: "Express" },
];

interface SeccionDiaHoraProps {
  filtros?: FiltrosTablero;
}

/** Venta promedio por día de la semana × hora, días normales vs festivos (issue #9). */
export function SeccionDiaHora({ filtros: filtrosProp }: SeccionDiaHoraProps) {
  // Por defecto usa los filtros de la barra (useFiltros); la prop permite fijarlos a mano.
  const { filtros: filtrosGlobales } = useFiltros();
  const filtros = filtrosProp ?? filtrosGlobales;
  const { datos, error, reintentar } = useDatos("ventas_dia_hora");
  const [festivo, setFestivo] = useState(false);
  // El formato arranca con el filtro global y se puede cambiar aquí; si el global cambia, manda.
  const [formatoGlobal, setFormatoGlobal] = useState(filtros.formato ?? null);
  const [formato, setFormato] = useState<FormatoTienda | null>(filtros.formato ?? null);
  if ((filtros.formato ?? null) !== formatoGlobal) {
    setFormatoGlobal(filtros.formato ?? null);
    setFormato(filtros.formato ?? null);
  }

  const calculo = useMemo(() => {
    if (!datos) return null;
    const normal = matrizDiaHora(datos, false, formato);
    const festiva = matrizDiaHora(datos, true, formato);
    const perfilNormal = perfilPorHora(normal);
    const perfilFestivo = perfilPorHora(festiva);
    return {
      normal,
      festiva,
      // Misma escala de color en las dos vistas: así se nota cuánto cambia en festivo.
      maximo: maximoPromedio(normal, festiva),
      perfil: HORAS.map((h) => ({ hora: h, normal: perfilNormal[h], festivo: perfilFestivo[h] })),
      diaNormal: perfilNormal.reduce((a, b) => a + b, 0),
      diaFestivo: perfilFestivo.reduce((a, b) => a + b, 0),
      picoNormal: perfilNormal.indexOf(Math.max(...perfilNormal)),
      picoFestivo: perfilFestivo.indexOf(Math.max(...perfilFestivo)),
    };
  }, [datos, formato]);

  return (
    <section className="flex flex-col gap-4 rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
      <div className="flex flex-col gap-1">
        <h2 className="font-medium">Venta por día de la semana y hora</h2>
        <p className="text-xs text-zinc-600 dark:text-zinc-400">
          Promedio por día (venta neta ÷ días calendario), en hora de Colombia. Aquí solo aplica el
          filtro de formato: el archivo viene agregado por formato, sin periodo, zona, departamento ni canal.
        </p>
      </div>

      <div className="flex flex-wrap gap-2">
        <Selector
          etiqueta="Tipo de día"
          opciones={[
            { valor: false, texto: "Normal" },
            { valor: true, texto: "Festivo" },
          ]}
          actual={festivo}
          onCambio={setFestivo}
        />
        <Selector etiqueta="Formato" opciones={FORMATOS} actual={formato} onCambio={setFormato} />
      </div>

      {error ? (
        <ErrorDatos mensaje={error} onReintentar={reintentar} />
      ) : !calculo ? (
        <Cargando alto="h-72" />
      ) : (
        <>
          <Resumen calculo={calculo} />
          <MapaCalor matriz={festivo ? calculo.festiva : calculo.normal} maximo={calculo.maximo} />
          <div className="flex flex-col gap-2">
            <h3 className="text-sm font-medium">Promedio por hora: normal vs festivo</h3>
            <PerfilHoras datos={calculo.perfil} />
          </div>
        </>
      )}
    </section>
  );
}

function Selector<T>({
  etiqueta,
  opciones,
  actual,
  onCambio,
}: {
  etiqueta: string;
  opciones: { valor: T; texto: string }[];
  actual: T;
  onCambio: (v: T) => void;
}) {
  return (
    <div role="group" aria-label={etiqueta} className="inline-flex rounded-md border border-zinc-300 p-0.5 text-xs dark:border-zinc-700">
      {opciones.map((op) => (
        <button
          key={op.texto}
          type="button"
          aria-pressed={actual === op.valor}
          onClick={() => onCambio(op.valor)}
          className={`rounded px-2.5 py-1 ${
            actual === op.valor
              ? "bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900"
              : "text-zinc-700 hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800"
          }`}
        >
          {op.texto}
        </button>
      ))}
    </div>
  );
}

function Resumen({
  calculo,
}: {
  calculo: { diaNormal: number; diaFestivo: number; picoNormal: number; picoFestivo: number };
}) {
  const diferencia = calculo.diaNormal > 0 ? calculo.diaFestivo / calculo.diaNormal - 1 : 0;
  const items = [
    { titulo: "Día normal promedio", valor: formatoPesosCompacto(calculo.diaNormal), nota: `pico a las ${hora(calculo.picoNormal)}` },
    { titulo: "Festivo promedio", valor: formatoPesosCompacto(calculo.diaFestivo), nota: `pico a las ${hora(calculo.picoFestivo)}` },
    {
      titulo: "Festivo vs normal",
      valor: `${diferencia >= 0 ? "+" : "−"}${Math.abs(diferencia * 100).toFixed(1).replace(".", ",")} %`,
      nota: "venta por día",
    },
  ];
  return (
    <dl className="grid grid-cols-3 gap-2 sm:gap-3">
      {items.map((it) => (
        <div key={it.titulo} className="min-w-0 rounded-md bg-zinc-50 px-2 py-2 sm:px-3 dark:bg-zinc-900">
          <dt className="text-xs leading-tight text-zinc-600 dark:text-zinc-400">{it.titulo}</dt>
          <dd className="text-base font-semibold tabular-nums sm:text-lg">{it.valor}</dd>
          <dd className="text-xs text-zinc-600 dark:text-zinc-400">{it.nota}</dd>
        </div>
      ))}
    </dl>
  );
}

function hora(h: number): string {
  return `${String(h).padStart(2, "0")}:00`;
}

function MapaCalor({ matriz, maximo }: { matriz: MatrizDiaHora; maximo: number }) {
  return (
    <div className="flex flex-col gap-2">
      {/* Scroll horizontal propio: en el celular las 24 horas no caben. `relative` contiene los sr-only. */}
      <div className="relative overflow-x-auto">
        <table className="w-full min-w-[34rem] border-separate border-spacing-0.5 text-xs">
          <caption className="sr-only">Venta neta promedio por día de la semana y hora</caption>
          <thead>
            <tr>
              <th scope="col" className="w-20 text-left font-normal text-zinc-500">
                <span className="sr-only">Día</span>
              </th>
              {HORAS.map((h) => (
                <th key={h} scope="col" className="font-normal text-zinc-500 tabular-nums">
                  {h % 3 === 0 ? h : <span className="sr-only">{h}</span>}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {DIAS.map(({ dia, corto, largo }, i) => (
              <tr key={dia}>
                <th scope="row" className="pr-1 text-left font-normal whitespace-nowrap">
                  {corto}
                  <span className="ml-1 text-[10px] text-zinc-500">
                    {matriz.dias[i] === 0 ? "sin días" : `${matriz.dias[i]} d`}
                  </span>
                </th>
                {HORAS.map((h) => {
                  const c = matriz.celdas[i][h];
                  if (!c) {
                    return (
                      <td key={h} className="h-6 rounded-sm bg-zinc-100 dark:bg-zinc-800/60" title={`Sin días de este tipo en ${largo}`}>
                        <span className="sr-only">sin datos</span>
                      </td>
                    );
                  }
                  const t = maximo > 0 ? Math.sqrt(c.promedio / maximo) : 0;
                  const texto = `${largo} ${hora(h)}: ${formatoPesos(c.promedio)} por día (${matriz.dias[i]} días)`;
                  return (
                    <td key={h} className="h-6 rounded-sm" style={{ backgroundColor: colorCalor(t) }} title={texto}>
                      <span className="sr-only">{texto}</span>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-xs text-zinc-600 dark:text-zinc-400">
        <span>{formatoPesosCompacto(0)}</span>
        <span
          aria-hidden
          className="h-2.5 w-32 rounded-full"
          style={{ background: `linear-gradient(to right, ${[0, 0.33, 0.66, 1].map(colorCalor).join(", ")})` }}
        />
        <span>{formatoPesosCompacto(maximo)} por día</span>
        <span>· misma escala para normal y festivo · «d» = días calendario promediados</span>
      </div>
    </div>
  );
}

function PerfilHoras({ datos }: { datos: { hora: number; normal: number; festivo: number }[] }) {
  const series = [
    { clave: "normal", nombre: "Día normal", color: "var(--serie-1)" },
    { clave: "festivo", nombre: "Festivo", color: "var(--serie-2)" },
  ] as const;
  return (
    <>
      <ul className="flex gap-4 text-xs">
        {series.map((s) => (
          <li key={s.clave} className="flex items-center gap-1.5">
            <span aria-hidden className="h-0.5 w-4 rounded" style={{ background: s.color }} />
            {s.nombre}
          </li>
        ))}
      </ul>
      <div className="h-56 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={datos} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="currentColor" strokeOpacity={0.1} />
            <XAxis
              dataKey="hora"
              tickFormatter={(h: number) => `${h}h`}
              tick={{ fontSize: 11, fill: "currentColor" }}
              tickLine={false}
              axisLine={false}
              interval={2}
            />
            <YAxis
              tickFormatter={(v: number) => formatoPesosCompacto(v)}
              tick={{ fontSize: 11, fill: "currentColor" }}
              tickLine={false}
              axisLine={false}
              width={64}
            />
            <Tooltip
              formatter={(v, nombre) => [formatoPesos(Number(v)), nombre]}
              labelFormatter={(h) => `${hora(Number(h))} · promedio por día`}
              contentStyle={{ fontSize: 12, borderRadius: 6 }}
            />
            {series.map((s) => (
              <Line
                key={s.clave}
                dataKey={s.clave}
                name={s.nombre}
                stroke={s.color}
                strokeWidth={2}
                dot={false}
                isAnimationActive={false}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </>
  );
}
