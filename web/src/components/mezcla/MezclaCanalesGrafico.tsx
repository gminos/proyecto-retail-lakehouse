"use client";

import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { TooltipContentProps } from "recharts";
import { formatoMesCorto, formatoPesos, formatoPorcentaje } from "@/lib/formato";
import type { MezclaCanales } from "./agregados";

/** Color fijo por posición en el catálogo de canales (APP, DOM, ECO, TIE). */
export const COLOR_SERIE = ["var(--serie-1)", "var(--serie-2)", "var(--serie-3)", "var(--serie-4)"];

interface MezclaCanalesGraficoProps {
  mezcla: MezclaCanales;
}

/** Barras apiladas al 100 %: participación de cada canal en la venta neta de cada mes. */
export function MezclaCanalesGrafico({ mezcla }: MezclaCanalesGraficoProps) {
  const nombres = new Map(mezcla.totales.map((c) => [c.cod_canal, c.nombre]));

  return (
    <div className="h-72 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={mezcla.porMes} stackOffset="expand" margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid vertical={false} stroke="currentColor" strokeOpacity={0.1} />
          <XAxis
            dataKey="mes"
            tickFormatter={formatoMesCorto}
            tick={{ fontSize: 11, fill: "currentColor" }}
            tickLine={false}
            axisLine={false}
            interval="preserveStartEnd"
            minTickGap={8}
          />
          <YAxis
            tickFormatter={(v: number) => formatoPorcentaje(v, 0)}
            tick={{ fontSize: 11, fill: "currentColor" }}
            tickLine={false}
            axisLine={false}
            width={40}
          />
          <Tooltip
            cursor={{ fill: "currentColor", fillOpacity: 0.06 }}
            content={(props) => <TooltipMes {...props} nombres={nombres} />}
          />
          {mezcla.totales.map((c, i) => (
            <Bar
              key={c.cod_canal}
              dataKey={c.cod_canal}
              name={c.nombre}
              stackId="canal"
              fill={COLOR_SERIE[i % COLOR_SERIE.length]}
              // Separación de 2 px entre segmentos, del color del fondo.
              stroke="var(--background)"
              strokeWidth={1}
              isAnimationActive={false}
            />
          ))}
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

function TooltipMes({
  active,
  payload,
  label,
  nombres,
}: TooltipContentProps & { nombres: Map<string, string> }) {
  if (!active || !payload?.length) return null;
  const total = payload.reduce((s, p) => s + Number(p.value ?? 0), 0);
  return (
    <div className="rounded-md border border-zinc-200 bg-white px-3 py-2 text-xs shadow-sm dark:border-zinc-700 dark:bg-zinc-900">
      <p className="mb-1 font-medium">{formatoMesCorto(String(label))}</p>
      <ul className="flex flex-col gap-0.5">
        {[...payload].reverse().map((p) => (
          <li key={String(p.dataKey)} className="flex items-center gap-2">
            <span aria-hidden className="size-2.5 rounded-sm" style={{ background: p.color }} />
            <span className="flex-1">{nombres.get(String(p.dataKey))}</span>
            <span className="tabular-nums">{formatoPorcentaje(Number(p.value) / total)}</span>
            <span className="tabular-nums text-zinc-500 dark:text-zinc-400">{formatoPesos(Number(p.value))}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
