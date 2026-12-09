# Claude Code global rule for the companion PostgreSQL database

Date: 2026-12-05
Status: approved

## Intent

When `claude` writes an app inside HolyClauder, it should know that a PostgreSQL
database already exists and should prefer it over SQLite, an in-memory store, or
a new database server. The rule must reflect the credentials of the running
stack, so it is generated from the runtime environment rather than baked into
the image.

## Goals

- On startup, write a HolyClauder-managed Claude Code global rule at
  `~/.claude/config/rules/` describing the companion PostgreSQL database.
- Include host, port, database, and username literally; reference
  `$PGPASSWORD` / `$DATABASE_URL` for the password instead of writing it.
- Tell `claude` to prefer PostgreSQL, reuse the existing credentials, connect via
  `PG*` / `DATABASE_URL`, and never start or install another database.
- Be idempotent, atomic, and non-destructive to user-authored rules.
- Cover the script with `node:test` tests and document the behavior.

## Non-goals

- Changing either Compose file or the PostgreSQL service.
- Creating schemas, tables, or ORM configuration.
- Exposing PostgreSQL to the host by default.
- Writing a literal password into a rules file.

## Constraints

- The container entrypoint already prepares `~/.claude/config` and runs
  `seed-claude-skills.sh`; the new script follows that pattern and ownership model.
- Runtime user is `dev` with uid/gid mapped from `PUID`/`PGID`; the entrypoint
  may run as root and passes `--owner`/`--check-user`.
- Rules discovered by `claude` are Markdown files in `~/.claude/config/rules/`.
- Tests run with at most 4 vCPUs.

## Approaches considered

1. **Bake a static rule into the image.** Simple, but it cannot include the
   actual host/user/database and would be wrong when values are overridden.
2. **Convert the rule into a skill.** Skills describe workflows; this is a
   stable environment fact plus a policy. A rule is the right mechanism and is
   always in context, without requiring a skill match.
3. **Generate the rule from the runtime environment in a dedicated seeder
   invoked by the entrypoint.** Chosen: reflects the actual stack, mirrors
   `seed-claude-skills.sh`, and stays testable in isolation.

## Design

New script `scripts/seed-claude-database-rule.sh`, invoked by
`scripts/entrypoint.sh` after skill seeding, and installed by the `Dockerfile`
as `/usr/local/bin/seed-claude-database-rule.sh`.

Inputs (environment, with defaults):

- `PGHOST` → `postgres`
- `PGPORT` → `5432`
- `PGUSER` → `holyclauder`
- `PGDATABASE` → `holyclauder`
- `DATABASE_URL` — used only to decide availability if `PGHOST` is unset.
- `PGPASSWORD` — never written.

Behavior:

- If neither `PGHOST` nor `DATABASE_URL` is set, log that no companion database
  is configured and exit 0 (bare image runs outside Compose).
- Destination defaults to `$HOME/.claude/config/rules`, overridable with
  `--dest-dir`; accepts `--owner`, `--check-user`, and `--log-prefix` like the
  skill seeder.
- Target filename `holyclauder-postgresql.md`, so a user's own `postgresql.md`
  is never touched.
- The file starts with `<!-- managed-by: holyclauder -->`. If the target exists
  without that marker, warn and preserve it. If it has the marker, regenerate.
- Write via a temp file in the same directory and `mv` into place; mode `0644`;
  chown when root and `--owner` is given.
- Skip with a warning (exit 0) when the destination is missing/unwritable or is
  not a directory, so startup never fails.

Rule content: database availability, connection table (host/port/database/user),
"password comes from `$PGPASSWORD` or `$DATABASE_URL`; never hardcode or print
it", `psql` verification examples, and coding policy — prefer PostgreSQL for
persistence, use `DATABASE_URL` with the project's ORM, do not use SQLite or an
in-memory/file store as the primary database unless explicitly asked, do not
start another PostgreSQL. Note the database is internal to the Compose network.

Tests in `tests/claude-postgres-rule.test.mjs`: generated content includes literal
host/port/database/user and excludes the password value; env overrides work;
idempotency; user-file preservation; skip without DB env; graceful failure
paths; `bash -n`; Dockerfile install and entrypoint invocation.

Docs: add the rule and its managed file to `docs/configuration.md`; mention it
in the README's Claude Code/PostgreSQL area.
