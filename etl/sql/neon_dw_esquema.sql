-- Esquema definitivo de la estrella en Neon dw (segundo proyecto de Neon). Lo crea el rol dueño
-- con scripts/configurar_neon_dw.sh; el job de Glue job_gold_to_neon solo inserta, actualiza y borra filas.
--
-- Mismas tablas y columnas que ceiba_gold en S3 (etl/glue_jobs/job_to_gold.py), sin anio/mes en los
-- hechos: en S3 son la partición y aquí salen de fecha_key. Además, las tablas agg_* (preagregadas)
-- que lee la API (api/consultas.py).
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
    fecha_cierre          date,
    latitud_municipio     numeric(9, 6),            -- casco urbano del municipio (DIVIPOLA)
    longitud_municipio    numeric(9, 6)
);
-- Columnas agregadas después de la primera carga: en una base ya creada, create table no las agrega.
alter table gold.dim_tienda add column if not exists latitud_municipio numeric(9, 6);
alter table gold.dim_tienda add column if not exists longitud_municipio numeric(9, 6);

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

-- Referencia para el tablero (ningún hecho las usa).
-- Grano: una fila por festivo; un mismo día puede tener dos (30-jun-2025).
create table if not exists gold.dim_festivo (
    fecha_key   integer not null references gold.dim_fecha,
    fecha       date not null,
    nombre      text not null,
    tipo        text,
    primary key (fecha, nombre)
);

-- Grano: una fila por tienda y día de la semana, con el horario vigente.
create table if not exists gold.dim_horario_tienda (
    tienda_key     bigint not null references gold.dim_tienda,
    dia_semana     smallint not null,               -- 1 = lunes ... 7 = domingo
    hora_apertura  text,                            -- HH:MM; NULL si no abre ese día o es 24 h
    hora_cierre    text,
    es_24h         boolean,
    vigente_desde  date,
    primary key (tienda_key, dia_semana)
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

-- ---------- Tablas preagregadas de la API ----------
-- Las llena job_gold_to_neon al final de cada carga (SQL en etl/glue_jobs/comun/agregados_neon.py),
-- todas en una transacción. Así cada endpoint lee unos miles de filas en lugar de agrupar los hechos.
-- mes: AAAA-MM en hora de Colombia. Solo facturas emitidas.

-- Grano: tienda x mes x canal
create table if not exists gold.agg_ventas_tienda_mes_canal (
    cod_tienda   text not null,
    mes          text not null,
    cod_canal    text not null,
    venta_total  numeric(16, 2) not null,
    venta_neta   numeric(16, 2) not null,
    facturas     bigint not null,
    unidades     numeric(16, 2) not null
);

-- Grano: categoría x mes
create table if not exists gold.agg_ventas_categoria_mes (
    cod_categoria    text not null,
    categoria        text,
    categoria_padre  text,
    mes              text not null,
    venta_neta       numeric(16, 2) not null,
    unidades         numeric(16, 2) not null
);

-- Grano: marca x mes
create table if not exists gold.agg_ventas_marca_mes (
    cod_marca        text not null,
    marca            text,
    es_marca_propia  boolean,
    mes              text not null,
    venta_neta       numeric(16, 2) not null,
    unidades         numeric(16, 2) not null
);

-- Grano: formato de tienda x día de la semana x hora x festivo
create table if not exists gold.agg_ventas_dia_hora (
    formato          text,
    dia_semana       smallint not null,
    hora             smallint not null,
    es_festivo       boolean not null,
    venta_neta       numeric(16, 2) not null,
    facturas         bigint not null,
    dias_calendario  integer not null              -- días de ese tipo entre la primera y la última venta
);

-- Grano: tienda x mes x medio de pago
create table if not exists gold.agg_pagos_tienda_mes_medio (
    cod_tienda      text not null,
    mes             text not null,
    cod_medio_pago  text not null,
    valor           numeric(16, 2) not null,
    pagos           bigint not null
);
