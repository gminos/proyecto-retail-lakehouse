"use client";

// Leaflet usa `window`: este componente solo se importa con dynamic(..., { ssr: false }).
import "leaflet/dist/leaflet.css";
import type { LatLngBoundsExpression } from "leaflet";
import { CircleMarker, MapContainer, TileLayer, Tooltip } from "react-leaflet";
import { colorCalor, formatoPesos } from "@/lib/formato";
import type { VentaMunicipio } from "./agregados";

const RADIO_MIN = 4;
const RADIO_MAX = 26;
/** Encuadre de Colombia continental, por si no hay municipios que mostrar. */
const COLOMBIA: LatLngBoundsExpression = [
  [-4.2, -79.0],
  [12.5, -66.9],
];

interface MapaMunicipiosProps {
  municipios: VentaMunicipio[];
}

export default function MapaMunicipios({ municipios }: MapaMunicipiosProps) {
  const maximo = Math.max(0, ...municipios.map((m) => m.venta_neta));
  const limites: LatLngBoundsExpression =
    municipios.length > 0 ? municipios.map((m) => [m.latitud, m.longitud]) : COLOMBIA;
  // Al cambiar los filtros cambian los límites: la `key` vuelve a montar el mapa para reencuadrarlo.
  const clave = municipios.map((m) => m.cod_municipio_dane).join(",");

  return (
    <MapContainer
      key={clave}
      bounds={limites}
      boundsOptions={{ padding: [24, 24], maxZoom: 9 }}
      scrollWheelZoom={false}
      className="h-full w-full rounded-lg"
    >
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      {/* Los más grandes primero, para que los pequeños queden encima y se puedan señalar. */}
      {municipios.map((m) => {
        // Escala por raíz: el área del círculo es proporcional a la venta.
        const t = maximo > 0 ? Math.sqrt(m.venta_neta / maximo) : 0;
        return (
          <CircleMarker
            key={m.cod_municipio_dane}
            center={[m.latitud, m.longitud]}
            radius={RADIO_MIN + (RADIO_MAX - RADIO_MIN) * t}
            pathOptions={{
              color: "#7f1d1d",
              weight: 1,
              fillColor: colorCalor(t),
              fillOpacity: 0.8,
            }}
          >
            <Tooltip>
              <strong>{m.municipio}</strong> · {m.departamento}
              <br />
              Venta neta: {formatoPesos(m.venta_neta)}
              <br />
              {m.tiendas} {m.tiendas === 1 ? "tienda" : "tiendas"}
            </Tooltip>
          </CircleMarker>
        );
      })}
    </MapContainer>
  );
}
