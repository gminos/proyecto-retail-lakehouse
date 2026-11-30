const pesosCompacto = new Intl.NumberFormat("es-CO", {
  style: "currency",
  currency: "COP",
  notation: "compact",
  maximumFractionDigits: 1,
});

const pesos = new Intl.NumberFormat("es-CO", {
  style: "currency",
  currency: "COP",
  maximumFractionDigits: 0,
});

/** $ 1,2 mil M */
export function formatoPesosCompacto(valor: number): string {
  return pesosCompacto.format(valor);
}

/** $ 1.234.567 */
export function formatoPesos(valor: number): string {
  return pesos.format(valor);
}

/** 0.234 → "23,4 %" */
export function formatoPorcentaje(fraccion: number, decimales = 1): string {
  return new Intl.NumberFormat("es-CO", {
    style: "percent",
    minimumFractionDigits: decimales,
    maximumFractionDigits: decimales,
  }).format(fraccion);
}

const MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

/** "2025-03" → "mar 25" */
export function formatoMesCorto(mes: string): string {
  const [anio, m] = mes.split("-");
  return `${MESES[Number(m) - 1]} ${anio.slice(2)}`;
}

/**
 * Color de una escala secuencial (crema → naranja → rojo oscuro) para t entre 0 y 1.
 * Los extremos tienen buen contraste en tema claro y oscuro.
 */
export function colorCalor(t: number): string {
  const paradas: [number, number, number][] = [
    [254, 237, 200],
    [253, 174, 97],
    [234, 88, 12],
    [127, 29, 29],
  ];
  const x = Math.min(1, Math.max(0, t)) * (paradas.length - 1);
  const i = Math.min(paradas.length - 2, Math.floor(x));
  const f = x - i;
  const [a, b] = [paradas[i], paradas[i + 1]];
  const c = a.map((v, k) => Math.round(v + (b[k] - v) * f));
  return `rgb(${c[0]}, ${c[1]}, ${c[2]})`;
}
