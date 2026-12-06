import { colorCalor, formatoMesCorto, formatoPesos, formatoPesosCompacto } from "@/lib/formato";
import type { MatrizDepartamentoMes as Matriz } from "./agregados";

interface MatrizDepartamentoMesProps {
  matriz: Matriz;
}

/** Matriz de calor: departamento (filas) × mes (columnas), venta neta. */
export function MatrizDepartamentoMes({ matriz }: MatrizDepartamentoMesProps) {
  const { meses, filas, maximo } = matriz;

  if (filas.length === 0) {
    return <p className="text-sm text-zinc-600 dark:text-zinc-400">No hay ventas con estos filtros.</p>;
  }

  return (
    // La tabla tiene su propio scroll horizontal para no desbordar la página en el celular.
    // `relative`: los textos sr-only de las celdas (position: absolute) quedan dentro de este scroll.
    // `isolate`: los z-index del encabezado y la columna fijos solo cuentan dentro de la tabla; sin él,
    // al bajar por la página quedaban encima de la barra de filtros (lg:z-10, en app/page.tsx).
    <div className="relative isolate max-h-[32rem] overflow-auto rounded-lg border border-zinc-200 dark:border-zinc-800">
      <table className="w-max border-collapse text-xs">
        <caption className="sr-only">Venta neta por departamento y mes</caption>
        <thead className="sticky top-0 z-20 bg-white dark:bg-zinc-950">
          <tr>
            <th
              scope="col"
              className="sticky left-0 z-30 bg-white px-2 py-1.5 text-left font-medium dark:bg-zinc-950"
            >
              Departamento
            </th>
            {meses.map((mes) => (
              <th key={mes} scope="col" className="px-1 py-1.5 font-medium whitespace-nowrap">
                {formatoMesCorto(mes)}
              </th>
            ))}
            <th scope="col" className="px-2 py-1.5 text-right font-medium">
              Total
            </th>
          </tr>
        </thead>
        <tbody>
          {filas.map((fila) => (
            <tr key={fila.departamento}>
              <th
                scope="row"
                className="sticky left-0 z-10 bg-white px-2 py-1 text-left leading-tight font-normal dark:bg-zinc-950"
              >
                {/* En móvil los nombres largos (San Andrés…) bajan de línea para dejar ver la matriz. */}
                <span className="block w-28 sm:w-auto sm:whitespace-nowrap">{fila.departamento}</span>
              </th>
              {meses.map((mes) => {
                const valor = fila.porMes.get(mes) ?? 0;
                const t = maximo > 0 ? Math.sqrt(valor / maximo) : 0;
                return (
                  <td
                    key={mes}
                    title={`${fila.departamento} · ${formatoMesCorto(mes)}: ${formatoPesos(valor)}`}
                    className="h-7 min-w-11 border border-white px-1 text-center tabular-nums dark:border-zinc-950"
                    style={{ backgroundColor: colorCalor(t), color: t > 0.55 ? "#fff" : "#1c1917" }}
                  >
                    <span className="sr-only">{formatoPesos(valor)}</span>
                  </td>
                );
              })}
              <td className="px-2 py-1 text-right whitespace-nowrap tabular-nums">
                {formatoPesosCompacto(fila.total)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
