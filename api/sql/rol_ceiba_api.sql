-- Rol de solo lectura ceiba_api en Neon dw, el que usa la Lambda de la API.
-- Se corre con el rol dueño. La clave llega como variable de psql (:'clave_api'), nunca escrita aquí:
--   psql "$NEON_DW_URL" -v clave_api="$CLAVE" -f api/sql/rol_ceiba_api.sql
-- Correrlo de nuevo rota la clave y deja los permisos igual.
\set ON_ERROR_STOP on

select 'create role ceiba_api login'
where not exists (select 1 from pg_roles where rolname = 'ceiba_api') \gexec

alter role ceiba_api with login password :'clave_api';
-- Toda transacción del rol es de solo lectura, aunque alguien le dé más permisos por error.
alter role ceiba_api set default_transaction_read_only = on;
-- Una consulta pesada no puede dejar la conexión ocupada indefinidamente.
alter role ceiba_api set statement_timeout = '20s';

select format('grant connect on database %I to ceiba_api', current_database()) \gexec

-- Solo puede leer el esquema gold; no ve otros esquemas ni puede crear objetos.
create schema if not exists gold;
revoke create on schema public from ceiba_api;
grant usage on schema gold to ceiba_api;
grant select on all tables in schema gold to ceiba_api;
-- Las tablas que cree después el rol dueño (carga de gold, #30) también quedan legibles.
alter default privileges in schema gold grant select on tables to ceiba_api;
