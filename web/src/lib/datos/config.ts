/**
 * URL base de los datos. En la semana 2 se cambia por la de la API
 * (o se define NEXT_PUBLIC_URL_DATOS); cada archivo pasa a ser un endpoint con la misma forma.
 */
export const URL_BASE_DATOS = process.env.NEXT_PUBLIC_URL_DATOS ?? "/data/mock";

export function urlArchivo(archivo: string): string {
  return `${URL_BASE_DATOS}/${archivo}.json`;
}
