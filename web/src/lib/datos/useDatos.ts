"use client";

import { useCallback, useEffect, useSyncExternalStore } from "react";
import { urlArchivo, vieneDeApi } from "./config";
import type { ArchivosDatos, NombreArchivo } from "./tipos";

// Único lugar del tablero que hace fetch de datos. Cada archivo se pide una sola vez
// y el resultado se comparte entre todos los componentes que lo usen.

type Entrada =
  | { estado: "cargando" }
  | { estado: "listo"; datos: unknown }
  | { estado: "error"; error: string };

const CARGANDO: Entrada = { estado: "cargando" };

const cache = new Map<NombreArchivo, Entrada>();
const enCurso = new Set<NombreArchivo>();
const oyentes = new Set<() => void>();

function avisar() {
  oyentes.forEach((oyente) => oyente());
}

function suscribir(oyente: () => void) {
  oyentes.add(oyente);
  return () => {
    oyentes.delete(oyente);
  };
}

/** La API tarda unos 5–10 s en responder las ventas; pasado este tiempo se da por caída. */
const TIEMPO_MAXIMO_MS = 30_000;

async function pedir(archivo: NombreArchivo): Promise<unknown> {
  const desdeApi = vieneDeApi(archivo);
  let respuesta: Response;
  try {
    respuesta = await fetch(urlArchivo(archivo), { signal: AbortSignal.timeout(TIEMPO_MAXIMO_MS) });
  } catch (e) {
    // fetch solo falla así cuando no hay respuesta: red caída, CORS o tiempo agotado.
    const agotado = e instanceof DOMException && e.name === "TimeoutError";
    const origen = desdeApi ? "la API" : "el servidor";
    throw new Error(
      agotado
        ? `"${archivo}": ${origen} no respondió en ${TIEMPO_MAXIMO_MS / 1000} s.`
        : `No se pudo conectar con ${origen} para cargar "${archivo}".`,
    );
  }
  if (!respuesta.ok) {
    throw new Error(`No se pudo cargar "${archivo}" (HTTP ${respuesta.status}).`);
  }
  let datos: unknown;
  try {
    datos = await respuesta.json();
  } catch {
    throw new Error(`"${archivo}" no es un JSON válido.`);
  }
  if (!Array.isArray(datos)) {
    throw new Error(`"${archivo}" no tiene el formato esperado (se esperaba una lista).`);
  }
  return datos;
}

function cargar(archivo: NombreArchivo) {
  if (enCurso.has(archivo) || cache.get(archivo)?.estado === "listo") return;
  enCurso.add(archivo);
  cache.set(archivo, CARGANDO);
  avisar();
  pedir(archivo)
    .then((datos) => cache.set(archivo, { estado: "listo", datos }))
    .catch((e: unknown) =>
      cache.set(archivo, {
        estado: "error",
        error: e instanceof Error ? e.message : `Error desconocido al cargar "${archivo}".`,
      }),
    )
    .finally(() => {
      enCurso.delete(archivo);
      avisar();
    });
}

export interface ResultadoDatos<T> {
  datos: T | null;
  cargando: boolean;
  error: string | null;
  reintentar: () => void;
}

/**
 * Carga un archivo de datos del tablero.
 * @example const { datos, cargando, error, reintentar } = useDatos("tiendas");
 */
export function useDatos<K extends NombreArchivo>(archivo: K): ResultadoDatos<ArchivosDatos[K]> {
  const entrada = useSyncExternalStore(
    suscribir,
    () => cache.get(archivo) ?? CARGANDO,
    () => CARGANDO,
  );

  useEffect(() => {
    if (!cache.has(archivo)) cargar(archivo);
  }, [archivo]);

  const reintentar = useCallback(() => {
    if (cache.get(archivo)?.estado === "error") cargar(archivo);
  }, [archivo]);

  return {
    datos: entrada.estado === "listo" ? (entrada.datos as ArchivosDatos[K]) : null,
    cargando: entrada.estado === "cargando",
    error: entrada.estado === "error" ? entrada.error : null,
    reintentar,
  };
}
