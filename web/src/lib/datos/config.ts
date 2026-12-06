import type { NombreArchivo } from "./tipos";

/** URL base de los archivos de ejemplo (`web/public/data/mock/`). */
export const URL_BASE_DATOS = process.env.NEXT_PUBLIC_URL_DATOS ?? "/data/mock";

/**
 * URL base de la API (API Gateway), sin "/" al final. Sin la variable, todo sale del mock.
 * La API solo acepta por CORS a https://ceiba-tablero.vercel.app, así que la variable se define
 * solo en producción de Vercel; en local y en las vistas previas el tablero sigue con el mock.
 */
export const URL_API = process.env.NEXT_PUBLIC_URL_API?.trim().replace(/\/+$/, "") || null;

/**
 * Endpoint de la API para cada archivo del tablero, con la misma forma que el JSON del mock
 * (`api/consultas.py`, `docs/openapi.yaml`). Con `NEXT_PUBLIC_URL_API` definida, todo sale de la API.
 */
export const ENDPOINTS_API: Record<NombreArchivo, string> = {
  ventas_tienda_mes_canal: "/ventas/tienda-mes-canal",
  ventas_categoria_mes: "/ventas/categoria-mes",
  ventas_marca_mes: "/ventas/marca-mes",
  ventas_dia_hora: "/ventas/dia-hora",
  pagos_tienda_mes_medio: "/pagos/tienda-mes-medio",
  metas_tienda_mes: "/metas/tienda-mes",
  tiendas: "/tiendas",
  zonas: "/zonas",
  canales: "/canales",
  medios_pago: "/medios-pago",
  festivos: "/festivos",
  horarios_vigentes: "/horarios-vigentes",
};

/** true si el archivo se pide a la API y no al mock. */
export function vieneDeApi(archivo: NombreArchivo): boolean {
  return URL_API !== null && archivo in ENDPOINTS_API;
}

export function urlArchivo(archivo: NombreArchivo): string {
  if (URL_API) return `${URL_API}${ENDPOINTS_API[archivo]}`;
  return `${URL_BASE_DATOS}/${archivo}.json`;
}
