-- Esquema definitivo de la estrella en Neon dw (segundo proyecto de Neon). Lo crea el rol dueño
-- con scripts/configurar_neon_dw.sh; el job de Glue job_gold_to_neon solo inserta, actualiza y borra filas.
--
-- Mismas tablas y columnas que ceiba_gold en S3 (etl/glue_jobs/job_to_gold.py), sin anio/mes en los
-- hechos: en S3 son la partición y aquí salen de fecha_key. Compatible con lo que consulta la API
-- (api/consultas.py): fact_venta_linea, dim_tienda, dim_fecha y dim_canal.
--
-- Llaves sustitutas deterministas: los primeros 8 bytes del SHA-256 de la llave de negocio.
-- Correrlo de nuevo no cambia nada (create ... if not exists).
\set ON_ERROR_STOP on

create schema if not exists gold;

-- ---------- Dimensiones ----------
create table if not exists gold.dim_fecha (
    fecha_key        integer primary key,           -- AAAAMMDD
    fecha            date not null unique,
    anio             smallint not null,
    trimestre        smallint not null,
    mes              smallint not null,
    nombre_mes       text not null,
    dia              smallint not null,
    dia_semana       smallint not null,             -- 1 = lunes ... 7 = domingo
    nombre_dia       text not null,
    es_fin_de_semana boolean not null,
    es_festivo       boolean not null,
    nombre_festivo   text
);

create table if not exists gold.dim_tienda (
    tienda_key            bigint primary key,       -- hash de cod_tienda
    cod_tienda            text not null unique,
    nombre                text,
    formato               text,
    cod_zona              text,
    nombre_zona           text,
    cod_municipio_dane    text,
    municipio             text,
    departamento          text,
    region                text,
    latitud               numeric(9, 6),
    longitud              numeric(9, 6),
    coordenadas_imputadas boolean,                  -- sin coordenadas propias: se usan las del municipio
    area_venta_m2         numeric(10, 2),
    estado                text,
    fecha_apertura        date,
    fecha_cierre          date
);

create table if not exists gold.dim_canal (
    canal_key   bigint primary key,                 -- hash de cod_canal
    cod_canal   text not null unique,
    nombre      text,
    es_digital  boolean
);

create table if not exists gold.dim_medio_pago (
    medio_pago_key  bigint primary key,             -- hash de cod_medio_pago
    cod_medio_pago  text not null unique,
    nombre          text,
    tipo            text
);

create table if not exists gold.dim_producto (
    producto_key        bigint primary key,         -- hash de sku
    sku                 text not null unique,
    ean13               text,
    descripcion         text,
    unidad_medida       text,
    contenido           numeric(12, 3),
    es_granel           boolean,
    tarifa_iva          numeric(5, 2),
    activo              boolean,
    cod_categoria       text,
    categoria           text,
    nivel_categoria     integer,
    cod_categoria_padre text,
    categoria_padre     text,
    cod_marca           text,
    marca               text,
    es_marca_propia     boolean,
    pais_origen         text
);

-- Sin datos personales: el documento solo queda como hash. Incluye la fila "consumidor final".
create table if not exists gold.dim_cliente (
    cliente_key         bigint primary key,         -- hash de tipo_documento + numero_documento
    documento_hash      text,                       -- SHA-256 del documento; NULL para consumidor final
    tipo_documento      text,
    es_empresa          boolean not null,
    es_consumidor_final boolean not null,
    genero              text,
    rango_edad          text not null,
    cod_municipio_dane  text,
    municipio           text,
    departamento        text,
    region              text,
    autoriza_datos      boolean,
    fecha_registro      date
);

-- ---------- Hechos ----------
-- Grano: una fila por línea de factura emitida (las anuladas no entran).
create table if not exists gold.fact_venta_linea (
    factura_key     bigint not null,                -- hash de cod_tienda + prefijo + numero
    linea           integer not null,
    fecha_key       integer not null references gold.dim_fecha,
    hora            smallint not null,              -- 0..23, hora de Colombia
    tienda_key      bigint not null references gold.dim_tienda,
    canal_key       bigint not null references gold.dim_canal,
    producto_key    bigint not null references gold.dim_producto,
    cliente_key     bigint not null references gold.dim_cliente,
    cantidad        numeric(12, 3) not null,
    precio_unitario numeric(14, 2),
    descuento       numeric(14, 2),
    venta_total     numeric(14, 2) not null,        -- lo que paga el cliente, IVA incluido
    iva             numeric(14, 2) not null,
    venta_neta      numeric(14, 2) not null,        -- venta_total - iva
    primary key (factura_key, linea)
);
-- La carga reemplaza un mes a la vez y la API agrupa por fecha.
create index if not exists fact_venta_linea_fecha on gold.fact_venta_linea (fecha_key);

-- Grano: una fila por pago de factura emitida.
create table if not exists gold.fact_pago (
    factura_key     bigint not null,
    secuencia       integer not null,
    fecha_key       integer not null references gold.dim_fecha,
    tienda_key      bigint not null references gold.dim_tienda,
    canal_key       bigint not null references gold.dim_canal,
    medio_pago_key  bigint not null references gold.dim_medio_pago,
    cliente_key     bigint not null references gold.dim_cliente,
    valor           numeric(14, 2) not null,
    cuotas          integer,
    franquicia      text,
    primary key (factura_key, secuencia)
);
create index if not exists fact_pago_fecha on gold.fact_pago (fecha_key);

-- Grano: una fila por tienda y mes.
create table if not exists gold.fact_meta_venta (
    tienda_key  bigint not null references gold.dim_tienda,
    anio        smallint not null,
    mes         smallint not null,
    fecha_key   integer not null references gold.dim_fecha,   -- primer día del mes
    meta_venta  numeric(16, 2) not null,
    primary key (tienda_key, anio, mes)
);
