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
 * Archivos que ya tienen endpoint en la API, con la misma forma que el JSON del mock.
 * Los que no están aquí siguen saliendo del mock hasta que tengan el suyo.
 */
export const ENDPOINTS_API: Partial<Record<NombreArchivo, string>> = {
  ventas_tienda_mes_canal: "/ventas/tienda-mes-canal",
};

/** true si el archivo se pide a la API y no al mock. */
export function vieneDeApi(archivo: NombreArchivo): boolean {
  return URL_API !== null && ENDPOINTS_API[archivo] !== undefined;
}

export function urlArchivo(archivo: NombreArchivo): string {
  const endpoint = ENDPOINTS_API[archivo];
  if (URL_API && endpoint) return `${URL_API}${endpoint}`;
  return `${URL_BASE_DATOS}/${archivo}.json`;
}
