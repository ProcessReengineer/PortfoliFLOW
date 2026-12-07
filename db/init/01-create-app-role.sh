#!/bin/bash
# Create the unprivileged application role used by the PortfoliFLOW
# application and by Alembic at runtime.
#
# This role MUST NOT have BYPASSRLS or SUPERUSER. Repository tests
# and the application both connect through this role to ensure RLS
# policies are evaluated as they would be in production.
#
# The Postgres superuser (`postgres`) is reserved for migration runs
# and ad-hoc admin tasks.
#
# This script is executed automatically by the postgres image on FIRST
# container start (via /docker-entrypoint-initdb.d). Subsequent starts
# skip it; a full reset requires `podman compose down -v` to drop the
# named data volume.
#
# DEV ONLY — production deployments must override this password
# before first container start. The init script runs once on the
# first container start (cf. /docker-entrypoint-initdb.d) and is
# not re-applied on subsequent starts, so a literal value here is
# bounded in blast radius. A Phase-5 init-container will read the
# value from the deployment's secret manager and substitute it
# before this script executes.
#
# Since ADR-0124 §1.2 the password and the database name are read from
# the container environment (APP_DB_PASSWORD, POSTGRES_DB), so
# overriding the default no longer requires editing this tracked file.
#
# The script also creates the platform role portfoliflow_platform when
# PLATFORM_DB_PASSWORD is set (ADR-0143); see the second block below.

set -e

: "${APP_DB_PASSWORD:=app_dev_password_change_me}"

# The role needs basic schema usage and connect privileges.
#
# Default privileges cover tables created in future migrations.
# Alembic runs as superuser, so it owns the tables; we grant the app
# role read/write/delete on tables created from now on.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-SQL
	CREATE ROLE portfoliflow_app WITH LOGIN PASSWORD '${APP_DB_PASSWORD}';
	GRANT CONNECT ON DATABASE "${POSTGRES_DB}" TO portfoliflow_app;
	GRANT USAGE  ON SCHEMA public TO portfoliflow_app;
	ALTER DEFAULT PRIVILEGES IN SCHEMA public
	  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO portfoliflow_app;
	ALTER DEFAULT PRIVILEGES IN SCHEMA public
	  GRANT USAGE, SELECT ON SEQUENCES TO portfoliflow_app;
SQL

# The platform role (ADR-0143) — the role the web process uses for its
# enumerated cross-tenant paths instead of the superuser. It can do what
# portfoliflow_app can do (membership, with the inherit and the set
# option) plus address rows across tenants (BYPASSRLS); it owns nothing
# and receives no grant of its own.
#
# Created only when PLATFORM_DB_PASSWORD is set. A login role with
# BYPASSRLS gets no default password, so an installation that never asked
# for the role does not have it. An existing database gets the role from
# `portfoliflow create-platform-role` instead — this script runs on a
# fresh data directory only.
#
# The password reaches SQL as a psql variable (:'platform_password' is
# psql's literal quoting), never through shell interpolation, and the
# heredoc is quoted so the shell expands nothing inside it.
if [ -n "${PLATFORM_DB_PASSWORD:-}" ]; then
	psql -v ON_ERROR_STOP=1 -v platform_password="$PLATFORM_DB_PASSWORD" \
		--username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-'SQL'
		CREATE ROLE portfoliflow_platform WITH LOGIN BYPASSRLS NOSUPERUSER
		  NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'platform_password';
		GRANT portfoliflow_app TO portfoliflow_platform WITH INHERIT TRUE, SET TRUE;
	SQL
fi
