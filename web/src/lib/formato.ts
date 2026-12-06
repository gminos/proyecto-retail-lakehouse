const numeroCompacto = new Intl.NumberFormat("es-CO", { maximumFractionDigits: 1 });

// Escalas en español de Colombia. No se usa notation: "compact" de Intl porque mezcla escalas
// ("$3012,4 M" pero "$93,9 mil M") y para billones escribe "B", que se confunde con el inglés.
const ESCALAS: [number, string][] = [
  [1e12, "billones"],
  [1e9, "mil M"],
  [1e6, "M"],
  [1e3, "mil"],
];

const pesos = new Intl.NumberFormat("es-CO", {
  style: "currency",
  currency: "COP",
  maximumFractionDigits: 0,
});

/** 3.012.400.000 → "$3 mil M"; 2.500.000 → "$2,5 M"; 15.300 → "$15,3 mil" */
export function formatoPesosCompacto(valor: number): string {
  const signo = valor < 0 ? "-" : "";
  const absoluto = Math.abs(valor);
  for (const [base, sufijo] of ESCALAS) {
    // Desde 0,99995 de la escala: en la escala de abajo redondearía a "1000" (999.960 → "$1 M", no "$1000 mil")
    if (absoluto >= base * 0.99995) return `${signo}$${numeroCompacto.format(absoluto / base)} ${sufijo}`;
  }
  return `${signo}$${numeroCompacto.format(Math.round(absoluto))}`;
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
