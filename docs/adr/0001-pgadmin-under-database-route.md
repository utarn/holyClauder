# Serve pgAdmin under `/database` through the terminal router

**Status**: accepted

HolyGravity exposes one loopback HTTP port, `7681`, guarded by HTTP Basic auth
with `TTYD_PASSWORD`. We added pgAdmin 4 at `/database` on that same router
instead of publishing a second host port. The router forwards the `/database`
prefix unchanged, sets `X-Script-Name: /database`, and the `pgadmin` container
runs with `SCRIPT_NAME=/database`; the container itself has no published port
and is reachable only on the `holygravity` bridge network. The default
connection uses the compose `POSTGRES_USER` / `POSTGRES_PASSWORD` credentials
with full read/write access, and a wrapper entrypoint regenerates
`servers.json` and the per-user `.pgpass` on every start so a rotated database
password is picked up without resetting the pgAdmin volume.

## Considered options

- **Separate published pgAdmin port** — rejected: adds a second externally
  reachable surface with its own auth story, and the requirement was the
  `/database` route.
- **nginx/Traefik sidecar** — rejected: an extra service and config surface for
  one path that the existing aiohttp router already handles.
- **pgAdmin at the root of its own origin** — rejected: does not satisfy the
  `/database` route.

## PostgreSQL 19 constraint

The pinned image is `dpage/pgadmin4:9.19.0`. It predates PostgreSQL 19 support
(9.20 is due 2026-12-10): browsing and the query tool work, but Backup/Restore
does not because the bundled `pg_dump` 18 refuses a PG19 server. We deliberately
keep the PostgreSQL 19 pin and expose `HOLYGRAVITY_PGADMIN_IMAGE` so the operator
can move to `dpage/pgadmin4:9.20` when it is published. Do not downgrade the
database to satisfy pgAdmin.

## Implementation notes

- `scripts/terminal-router.py`:
  - `PGADMIN_BACKEND` defaults to `http://pgadmin:80`.
  - `route()` maps `/database` and `/database/...` to that backend, forwarding
    the path **unstripped**.
  - `pgadmin_headers()` overwrites client-supplied `X-Script-Name`,
    `X-Scheme`, and `X-Forwarded-*` and sets the subpath contract.
- `scripts/pgadmin-entrypoint.sh` generates
  `/var/lib/pgadmin/servers.json` (no password) and
  `/var/lib/pgadmin/storage/<email-@-as->_>/.pgpass` (mode `600`) before
  `exec /entrypoint.sh`. The server entry references
  `"ConnectionParameters": {"passfile": ".pgpass"}`.
- `docker-compose.yml` sets `SCRIPT_NAME=/database`,
  `PGADMIN_SERVER_JSON_FILE=/var/lib/pgadmin/servers.json`,
  `PGADMIN_REPLACE_SERVERS_ON_STARTUP=True`, and
  `PGADMIN_DISABLE_POSTFIX=1`, and publishes **no** port for `pgadmin`.

Gunicorn (used by the pgAdmin image) requires every upstream request path to
start with `SCRIPT_NAME`; stripping `/database` in the router produces
`Request path '/login' does not start with SCRIPT_NAME '/database'`. Keep the
prefix intact and keep the header and environment values equal.
