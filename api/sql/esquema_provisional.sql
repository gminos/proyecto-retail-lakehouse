-- Esquema PROVISIONAL de la estrella en Neon dw, solo con lo que usa la API.
-- Sirve para desarrollar y probar la Lambda (#32) antes de que llegue la carga real de gold (#30).
-- El definitivo lo crea #30; si cambia algún nombre, se ajusta api/consultas.py.
--
-- Llaves sustitutas deterministas (hash de la llave de negocio), como pide el plan del Avance 2.

create schema if not exists gold;

create table if not exists gold.dim_tienda (
    tienda_key   bigint primary key,
    cod_tienda   text not null unique,
    nombre       text,
    formato      text,
    cod_zona     text
);

create table if not exists gold.dim_canal (
    canal_key    bigint primary key,
    cod_canal    text not null unique,
    nombre       text
);

create table if not exists gold.dim_fecha (
    fecha_key    integer primary key,          -- AAAAMMDD
    fecha        date not null unique,
    anio         smallint not null,
    mes          smallint not null,
    dia_semana   smallint not null,            -- 1 = lunes ... 7 = domingo
    es_festivo   boolean not null default false
);

-- Grano: una fila por línea de factura emitida (las anuladas no entran).
create table if not exists gold.fact_venta_linea (
    factura_key  bigint not null,              -- hash de cod_tienda + prefijo + numero
    linea        integer not null,
    fecha_key    integer not null references gold.dim_fecha,
    tienda_key   bigint not null references gold.dim_tienda,
    canal_key    bigint not null references gold.dim_canal,
    cantidad     numeric(12, 3) not null,
    venta_total  numeric(14, 2) not null,      -- lo que paga el cliente, IVA incluido
    iva          numeric(14, 2) not null,
    venta_neta   numeric(14, 2) not null,      -- venta_total - iva
    primary key (factura_key, linea)
);

create index if not exists fact_venta_linea_tienda_fecha_canal
    on gold.fact_venta_linea (tienda_key, fecha_key, canal_key);
