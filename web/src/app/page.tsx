import { BarraFiltros } from "@/components/layout/BarraFiltros";
import { SeccionKpis } from "@/components/kpis/SeccionKpis";
import { SeccionRanking } from "@/components/ranking/SeccionRanking";
import { SeccionAbiertas } from "@/components/abiertas/SeccionAbiertas";
import { SeccionCategorias } from "@/components/categorias/SeccionCategorias";
import { SeccionDiaHora } from "@/components/dia-hora/SeccionDiaHora";
import { SeccionMapa } from "@/components/mapa/SeccionMapa";
import { SeccionMezcla } from "@/components/mezcla/SeccionMezcla";
import { FiltrosProvider } from "@/lib/datos/FiltrosContexto";
import { CorteDatos, OrigenDatos } from "@/components/layout/OrigenDatos";

export default function Home() {
  return (
    <FiltrosProvider>
      <header className="border-b border-zinc-200 dark:border-zinc-800">
        <div className="mx-auto flex w-full max-w-7xl flex-col gap-1 px-4 py-6 sm:px-8">
          <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">
            Ceiba · Tablero de ventas
          </h1>
          <p className="text-sm text-zinc-600 dark:text-zinc-400">
            Venta neta de las 150 tiendas de la cadena en Colombia.
          </p>
          <OrigenDatos />
        </div>
      </header>

      <div className="border-b border-zinc-200 bg-zinc-50/95 backdrop-blur lg:sticky lg:top-0 lg:z-10 dark:border-zinc-800 dark:bg-zinc-950/95">
        <div className="mx-auto w-full max-w-7xl px-4 py-4 sm:px-8">
          <BarraFiltros />
        </div>
      </div>

      {/* Grilla de secciones: una columna en móvil, dos en pantallas grandes (<Seccion ancha> ocupa ambas). */}
      <main className="mx-auto grid w-full max-w-7xl flex-1 grid-cols-1 content-start gap-4 px-4 py-6 sm:px-8 lg:grid-cols-2">
        {/* Secciones anchas: ocupan las dos columnas en pantallas grandes. */}
        <div className="min-w-0 lg:col-span-2">
          <SeccionKpis />
        </div>
        <div className="min-w-0 lg:col-span-2">
          <SeccionRanking />
        </div>
        <div className="min-w-0 lg:col-span-2">
          <SeccionAbiertas />
        </div>
        <div className="min-w-0 lg:col-span-2">
          <SeccionMapa />
        </div>
        <div className="min-w-0 lg:col-span-2">
          <SeccionMezcla />
        </div>
        <div className="min-w-0 lg:col-span-2">
          <SeccionDiaHora />
        </div>
        <div className="min-w-0 lg:col-span-2">
          <SeccionCategorias />
        </div>
      </main>

      <footer className="border-t border-zinc-200 dark:border-zinc-800">
        <div className="mx-auto w-full max-w-7xl px-4 py-4 text-xs text-zinc-600 sm:px-8 dark:text-zinc-400">
          Datos con corte a <CorteDatos /> · Facturas emitidas, montos en pesos colombianos
          sin IVA (venta neta).
        </div>
      </footer>
    </FiltrosProvider>
  );
}
