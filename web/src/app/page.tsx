import { ResumenDatos } from "@/components/ResumenDatos";
import { SeccionCategorias } from "@/components/categorias/SeccionCategorias";
import { SeccionMapa } from "@/components/mapa/SeccionMapa";
import { SeccionMezcla } from "@/components/mezcla/SeccionMezcla";

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-4 px-4 py-12 sm:px-8">
      <h1 className="text-3xl font-semibold tracking-tight">
        Ceiba · Tablero de ventas
      </h1>
      <p className="text-zinc-600 dark:text-zinc-400">
        Tablero en construcción. Aquí irán los filtros, los KPIs y las
        gráficas de ventas de las 150 tiendas.
      </p>
      <ResumenDatos />
      <SeccionMapa />
      <SeccionCategorias />
      <SeccionMezcla />
    </main>
  );
}
