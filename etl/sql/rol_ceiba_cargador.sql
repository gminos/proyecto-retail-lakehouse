-- Rol ceiba_cargador en Neon dw, el que usa el job de Glue job_gold_to_neon para cargar la estrella.
-- Se corre con el rol dueño, después de neon_dw_esquema.sql. La clave llega como variable de psql
-- (:'clave_cargador'), nunca escrita aquí. Correrlo de nuevo rota la clave y deja los permisos igual.
--
-- Mínimo privilegio: lee y escribe FILAS de las tablas de gold, pero no puede crear, alterar ni
-- borrar tablas de gold (el esquema es del rol dueño). Sus tablas de paso viven en el esquema carga.
\set ON_ERROR_STOP on

select 'create role ceiba_cargador login'
where not exists (select 1 from pg_roles where rolname = 'ceiba_cargador') \gexec

alter role ceiba_cargador with login password :'clave_cargador';
-- Una carga trabada no deja la conexión ocupada indefinidamente.
alter role ceiba_cargador set statement_timeout = '10min';

select format('grant connect on database %I to ceiba_cargador', current_database()) \gexec

grant usage on schema gold to ceiba_cargador;
grant select, insert, update, delete on all tables in schema gold to ceiba_cargador;
alter default privileges in schema gold grant select, insert, update, delete on tables to ceiba_cargador;

-- Tablas de paso: el job las crea (la primera vez) y las vacía en cada carga.
create schema if not exists carga;
grant usage, create on schema carga to ceiba_cargador;
revoke all on schema carga from public;
