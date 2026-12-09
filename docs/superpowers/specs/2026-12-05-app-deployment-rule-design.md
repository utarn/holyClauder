# Claude Code app-deployment rule and published dev ports

Date: 2026-12-05
Status: approved

## Intent

Apps that `claude` creates inside HolyClauder must be easy to run locally, including
outside the container. Two things are missing: the usual dev-server ports are not
published from the container, and the Claude Code global rules do not tell `claude`
how an app should be packaged and launched. This change makes the ports
host-reachable by default and adds a generated global rule that requires every
app to deploy with Docker Compose, ship `run.sh` / `run.ps1`, and use PostgreSQL.

The rule applies to **apps claude creates**, not to the HolyClauder repository
itself.

## Goals

- Publish loopback dev ports in both Compose files: `3000`, `5173`–`5175`,
  `4321`–`4323`, `4173`–`4175`, and `8000`–`8002`.
- Default `HOLYCLAUDER_PUBLISHED_PORTS` to that same list so the existing
  published-ports rule is always generated.
- Add an idempotent seeder that writes a HolyClauder-managed global rule at
  `~/.claude/config/rules/holyclauder-app-deployment.md`.
- The rule requires every generated app to:
  - package and deploy with Docker Compose (`docker-compose.yml` at the app root);
  - ship `run.sh` and `run.ps1` supporting `start`, `stop`, `restart`, and
    `list`, with `start` and `list` printing every access URL/port;
  - use PostgreSQL for persistence, never SQLite, an in-memory store, or JSON
    files.
- Ship reference implementations of both scripts in the image so `claude` copies a
  consistent script instead of inventing one.
- Name the `postgres` service explicitly in the existing PostgreSQL rule.
- Update tests and docs to match the new contract.

## Non-goals

- Adding application services to either HolyClauder Compose file.
- Publishing PostgreSQL to the host by default.
- Building a general-purpose project scaffolder.
- Changing the HolyClauder container topology.

## Constraints

- Every published port binds `127.0.0.1`; the terminal's Basic auth is only
  base64-encoded.
- The quick and full Compose files must stay in parity on ports and environment.
- Generated rules keep the existing safety contract: atomic writes, mode `0644`,
  `<!-- managed-by: holyclauder -->` first line, idempotent, preserves
  user-authored files, symlinks, and directories, and exits 0 with a warning
  when the destination is unusable.
- Tests and lint run with at most 4 vCPUs (`taskset -c 0-3`).

## Approaches considered

1. **Extend `holyclauder-ports.md`.** Fewer files, but the deployment policy
   would disappear whenever `HOLYCLAUDER_PUBLISHED_PORTS` is cleared, and it
   mixes static policy with runtime port data. Rejected.
2. **Embed both scripts in the rule text.** Self-contained, but long, duplicated
   in a heredoc, and not executable/testable as files. Rejected.
3. **Dedicated always-seeded rule plus image-shipped templates.** Chosen: the
   policy is always present, the scripts exist as real tested files, and the rule
   points `claude` at them.

For the app's database, the alternatives were:

- **(a)** the app's `docker-compose.yml` carries its own `postgres` service using
  the same image and configuration as HolyClauder's `docker-compose.full.yaml`;
- **(b)** the app attaches to the running HolyClauder stack's network and uses
  its live `postgres` container.

Chosen: **(a)**. It needs one command, has no hidden dependency on HolyClauder
being up or on an external network name, and works on any machine with Docker.
It is the suitable choice for newcomers. `(b)` remains possible manually but is
not the default.

## Design

### Compose

In both `docker-compose.yaml` and `docker-compose.full.yaml`, replace the
commented dev-port template with active loopback mappings for the thirteen
ports. Keep the overridable `HOLYCLAUDER_WEB_PORT` mapping and the Postgres host
mapping commented. Set the default of `HOLYCLAUDER_PUBLISHED_PORTS` to the
comma-separated thirteen-port list in both files and in `.env.example`.

### Deployment rule seeder

New `scripts/seed-claude-deployment-rule.sh`, modelled on
`seed-claude-database-rule.sh` and installed by the `Dockerfile` at
`/usr/local/bin/seed-claude-deployment-rule.sh`. The entrypoint invokes it after
the PostgreSQL and ports seeders, passing `--dest-dir`, `--log-prefix`, and,
when root, `--owner` / `--check-user`.

The seed is static: it takes no environment input and always writes
`~/.claude/config/rules/holyclauder-app-deployment.md`. It preserves a
user-authored file without the managed marker and follows the same
idempotent/atomic/warn-and-exit-0 behavior.

Rule content:

- every app deploys with Docker Compose;
- every app ships `run.sh` and `run.ps1` with the four commands and port output;
- copy the reference scripts from `/usr/local/share/holyclauder/templates/`;
- use PostgreSQL; include the `postgres` service from `docker-compose.full.yaml`
  (image `postgres:19.0-trixie`, standard `POSTGRES_*` variables, named volume);
- never use SQLite/in-memory/JSON for the primary store.

### Reference scripts

`templates/run.sh` and `templates/run.ps1`, copied by the `Dockerfile` to
`/usr/local/share/holyclauder/templates/`. Both:

- default to `docker-compose.yml` and accept `-f` / `-File` to override;
- implement `start` (`up -d --build`), `stop` (`down`), `restart` (`down` then
  `up`), and `list` (`compose ps --all` plus ports);
- resolve the project directory from the script location;
- after `start` and on `list`, print each published host port as an access URL,
  plus the Compose service names;
- exit non-zero on unknown commands or missing Docker Compose.

### PostgreSQL rule

Extend `scripts/seed-claude-database-rule.sh`'s rule body to say the database is
the `postgres` service defined in HolyClauder's `docker-compose.full.yaml`, that
apps must not start another PostgreSQL server, and that a locally deployed app
should include the same service in its own `docker-compose.yml` (approach (a)).

### Documentation and tests

- README: replace the "uncomment these" port table with the active default list;
  document the app-deployment rule, templates, and generated files.
- `docs/configuration.md`: update the `HOLYCLAUDER_PUBLISHED_PORTS` default and
  the generated-rules section.
- `tests/compose_contract_smoke.sh`: assert the thirteen ports are active and
  loopback-only, the published-ports default matches, and the reachability check
  uses an already-active mapping.
- New `tests/claude-deployment-rule.test.mjs`: cover write, idempotency,
  preservation, marker, and destination-warning behavior, plus Dockerfile and
  entrypoint wiring.
- `tests/claude-ports-rule.test.mjs`, `tests/docs_contract.test.mjs`, and
  `tests/claude-postgres-rule.test.mjs`: update for the new defaults and content.
