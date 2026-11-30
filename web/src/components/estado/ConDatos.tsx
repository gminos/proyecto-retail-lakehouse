"use client";

import type { ReactNode } from "react";
import { useDatos } from "@/lib/datos/useDatos";
import type { ArchivosDatos, NombreArchivo } from "@/lib/datos/tipos";
import { Cargando } from "./Cargando";
import { ErrorDatos } from "./ErrorDatos";

interface ConDatosProps<K extends NombreArchivo> {
  archivo: K;
  children: (datos: ArchivosDatos[K]) => ReactNode;
  /** Skeleton a mostrar mientras carga (por defecto, el genérico). */
  cargando?: ReactNode;
}

/**
 * Atajo para secciones que dependen de un solo archivo: muestra carga, error o el contenido.
 * @example <ConDatos archivo="tiendas">{(tiendas) => <Ranking tiendas={tiendas} />}</ConDatos>
 */
export function ConDatos<K extends NombreArchivo>({ archivo, children, cargando }: ConDatosProps<K>) {
  const { datos, error, reintentar } = useDatos(archivo);

  if (error) return <ErrorDatos mensaje={error} onReintentar={reintentar} />;
  if (!datos) return <>{cargando ?? <Cargando />}</>;
  return <>{children(datos)}</>;
}
