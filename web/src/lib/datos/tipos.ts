// Tipos de los archivos de datos del tablero.
// Fuente: web/public/data/mock/README.md (en la semana 2 la API devuelve la misma forma).

/** Mes con formato AAAA-MM. */
export type Mes = string;
/** Fecha con formato AAAA-MM-DD. */
export type Fecha = string;
/** 1 = lunes … 7 = domingo. */
export type DiaSemana = 1 | 2 | 3 | 4 | 5 | 6 | 7;

export type FormatoTienda = "SUPER" | "HIPER" | "EXPRESS";
/** A = activa, C = cerrada, R = remodelación. */
export type EstadoTienda = "A" | "C" | "R";

export interface Tienda {
  cod_tienda: string;
  nombre: string;
  formato: FormatoTienda;
  cod_zona: string;
  zona: string;
  cod_municipio_dane: string;
  municipio: string;
  departamento: string;
  region: string;
  /** Casco urbano del municipio según DIVIPOLA (para el mapa, si la tienda no trae coordenadas). */
  latitud_municipio: number | null;
  longitud_municipio: number | null;
  latitud: number | null;
  longitud: number | null;
  area_venta_m2: number | null;
  estado: EstadoTienda;
  fecha_apertura: Fecha;
  fecha_cierre: Fecha | null;
}

export interface VentaTiendaMesCanal {
  cod_tienda: string;
  mes: Mes;
  cod_canal: string;
  venta_total: number;
  venta_neta: number;
  facturas: number;
  unidades: number;
}

export interface PagoTiendaMesMedio {
  cod_tienda: string;
  mes: Mes;
  cod_medio_pago: string;
  valor: number;
  pagos: number;
}

export interface VentaDiaHora {
  formato: FormatoTienda;
  dia_semana: DiaSemana;
  /** 0 a 23, hora de Colombia. */
  hora: number;
  es_festivo: boolean;
  venta_neta: number;
  facturas: number;
  dias_calendario: number;
}

export interface VentaCategoriaMes {
  cod_categoria: string;
  categoria: string;
  categoria_padre: string;
  mes: Mes;
  venta_neta: number;
  unidades: number;
}

export interface VentaMarcaMes {
  cod_marca: string;
  marca: string;
  es_marca_propia: boolean;
  mes: Mes;
  venta_neta: number;
  unidades: number;
}

export interface MetaTiendaMes {
  cod_tienda: string;
  mes: Mes;
  meta: number;
}

export interface HorarioVigente {
  cod_tienda: string;
  dia_semana: DiaSemana;
  /** HH:MM; null cuando la tienda no abre ese día o es 24 h. */
  hora_apertura: string | null;
  hora_cierre: string | null;
  es_24h: boolean;
}

export interface Canal {
  cod_canal: string;
  nombre: string;
  es_digital: boolean;
}

export interface MedioPago {
  cod_medio_pago: string;
  nombre: string;
  tipo: string;
}

export interface Zona {
  cod_zona: string;
  nombre: string;
}

export interface Festivo {
  fecha: Fecha;
  nombre: string;
  tipo: string;
}

/** Nombre de cada archivo (sin `.json`) y el tipo de sus filas. */
export interface ArchivosDatos {
  tiendas: Tienda[];
  ventas_tienda_mes_canal: VentaTiendaMesCanal[];
  pagos_tienda_mes_medio: PagoTiendaMesMedio[];
  ventas_dia_hora: VentaDiaHora[];
  ventas_categoria_mes: VentaCategoriaMes[];
  ventas_marca_mes: VentaMarcaMes[];
  metas_tienda_mes: MetaTiendaMes[];
  horarios_vigentes: HorarioVigente[];
  canales: Canal[];
  medios_pago: MedioPago[];
  zonas: Zona[];
  festivos: Festivo[];
}

export type NombreArchivo = keyof ArchivosDatos;
