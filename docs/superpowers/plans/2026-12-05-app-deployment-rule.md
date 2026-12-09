# Claude Code App-Deployment Rule and Default Dev Ports — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Publish the standard dev-server ports by default and add an always-present Claude Code global rule requiring every app to deploy via Docker Compose, ship `run.sh`/`run.ps1`, and use PostgreSQL.

**Architecture:** Both Compose files publish thirteen loopback dev ports and default `HOLYCLAUDER_PUBLISHED_PORTS` to the same list so the existing ports rule is generated. A new static seeder writes `~/.claude/config/rules/holyclauder-app-deployment.md` at container start. Two reference scripts ship in the image at `/usr/local/share/holyclauder/templates/` for `claude` to copy into each app.

**Tech Stack:** Bash (`set -Eeuo pipefail`), PowerShell, Markdown rules for Claude Code CLI, Docker Compose, Node.js `node:test`.

**Spec:** `docs/superpowers/specs/2026-12-05-app-deployment-rule-design.md`

## Global Constraints

- Every published port binds `127.0.0.1` only.
- The quick and full Compose files must agree on ports, environment, and the thirteen-port default.
- Generated rules: first line `<!-- managed-by: holyclauder -->`, mode `0644`, atomic replace, idempotent, preserve user-authored files/symlinks/directories, and exit 0 with a warning when the destination is unusable.
- `run.sh` and `run.ps1` default to `docker-compose.yml`, accept an override, support exactly `start`, `stop`, `restart`, `list`, and print every published host port as an access URL after `start`/`list`.
- The app's database is a self-contained `postgres` service copied from `docker-compose.full.yaml`; never SQLite, in-memory, or JSON.
- Do not commit or push; the user has not requested it.
- Every test/lint/build command runs with at most 4 vCPUs: `taskset -c 0-3 …`.

## Review Focus

- **Port collision on the host:** `run.sh start` must surface Docker Compose's bind error and exit non-zero rather than claiming success.
- **Docker Compose missing:** both scripts must fail with a clear message, not a raw command-not-found trace.
- **Custom compose filename:** an override (`-f other.yml` / `-ComposeFile other.yml`) must be used for every command, not just `start`.
- **User-authored rule:** a hand-written `holyclauder-app-deployment.md` without the marker, or a symlink at that path, must never be overwritten.
- **Windows PowerShell:** `run.ps1` must parse and run the same four commands under `pwsh` on Linux and Windows PowerShell.

---

### Task 1: Publish the thirteen dev ports by default

**Files:**
- Modify: `docker-compose.yaml:45-83`
- Modify: `docker-compose.full.yaml:88-194`
- Modify: `.env.example:26-32`
- Modify: `README.md:185-200`
- Modify: `docs/configuration.md:29-32`
- Test: `tests/compose_contract_smoke.sh:15-22,468-490,620-645`
- Test: `tests/docs_contract.test.mjs` (must keep passing)

**Interfaces:**
- Produces: active loopback mappings `127.0.0.1:{3000,5173,5174,5175,4321,4322,4323,4173,4174,4175,8000,8001,8002}:{same}`
- Produces: `HOLYCLAUDER_PUBLISHED_PORTS` default `3000,5173,5174,5175,4321,4322,4323,4173,4174,4175,8000,8001,8002`

- [ ] **Step 1: Update the contract test to expect the live ports (it must fail first)**

In `tests/compose_contract_smoke.sh`, replace the `check_dev_port_template` body so it asserts:

```bash
local -a active=(
  '127\.0\.0\.1:3000:3000'
  '127\.0\.0\.1:5173:5173' '127\.0\.0\.1:5174:5174' '127\.0\.0\.1:5175:5175'
  '127\.0\.0\.1:4321:4321' '127\.0\.0\.1:4322:4322' '127\.0\.0\.1:4323:4323'
  '127\.0\.0\.1:4173:4173' '127\.0\.0\.1:4174:4174' '127\.0\.0\.1:4175:4175'
  '127\.0\.0\.1:8000:8000' '127\.0\.0\.1:8001:8001' '127\.0\.0\.1:8002:8002'
)
for pattern in "${active[@]}"; do
    grep -Eq "^[[:space:]]*-[[:space:]]*\"${pattern}\"" "$file" \
        || fail "$label is missing the active '${pattern}' mapping"
done
grep -Eq '^[[:space:]]*#.*HOLYCLAUDER_WEB_PORT' "$file" \
    || fail "$label must keep HOLYCLAUDER_WEB_PORT commented"
grep -Eq '^[[:space:]]*#.*HOLYCLAUDER_POSTGRES_PORT' "$file" \
    || fail "$label must keep HOLYCLAUDER_POSTGRES_PORT commented"
```

Update the file header comment (lines 15-20) and rename the function to `check_dev_ports`. In the reachability block (around line 622), delete the `sed` that uncomments `8000` and replace it with a check that the mapping is already active:

```bash
grep -Eq '^[[:space:]]*- "127\.0\.0\.1:8000:8000"' "$REACH_FILE" \
    || fail "the 8000 mapping must be active in docker-compose.full.yaml"
```

Keep the existing `REACH_DEV_PORT` rewrite that follows for a custom port.

- [ ] **Step 2: Run the test to confirm it fails**

Run: `TTYD_PASSWORD=dummy taskset -c 0-3 bash tests/compose_contract_smoke.sh`
Expected: FAIL naming a missing active mapping (Docker daemon required; if unavailable, run `node --test tests/docs_contract.test.mjs` after Step 3 and note the skipped smoke test).

- [ ] **Step 3: Activate the ports in both Compose files**

In `docker-compose.yaml`, replace the commented template with:

```yaml
      # --- Dev-server ports (loopback-only) ---
      # Published by default so a dev server running in the container is
      # reachable from the host at the same port. Keep
      # HOLYCLAUDER_PUBLISHED_PORTS in sync so claude prefers these ports.
      - "127.0.0.1:3000:3000"  # Next.js / Express / generic Node dev server
      - "127.0.0.1:5173:5173"  # Vite dev server
      - "127.0.0.1:5174:5174"  # Vite dev server (second instance)
      - "127.0.0.1:5175:5175"  # Vite dev server (third instance)
      - "127.0.0.1:4321:4321"  # Astro dev server
      - "127.0.0.1:4322:4322"  # Astro dev server (second instance)
      - "127.0.0.1:4323:4323"  # Astro dev server (third instance)
      - "127.0.0.1:4173:4173"  # Vite preview server
      - "127.0.0.1:4174:4174"  # Vite preview server (second instance)
      - "127.0.0.1:4175:4175"  # Vite preview server (third instance)
      - "127.0.0.1:8000:8000"  # Django / Flask / python3 -m http.server / http-server
      - "127.0.0.1:8001:8001"  # Generic HTTP server (second instance)
      - "127.0.0.1:8002:8002"  # Generic HTTP server (third instance)
      # - "127.0.0.1:${HOLYCLAUDER_WEB_PORT:-8080}:${HOLYCLAUDER_WEB_PORT:-8080}"  # App web port
```

Apply the same list in `docker-compose.full.yaml`, replacing its `Dev-app port template` block (keep that file's long explanatory comment above it).

In both files, change the environment default to:

```yaml
      - HOLYCLAUDER_PUBLISHED_PORTS=${HOLYCLAUDER_PUBLISHED_PORTS:-3000,5173,5174,5175,4321,4322,4323,4173,4174,4175,8000,8001,8002}
```

- [ ] **Step 4: Update `.env.example` and docs**

Set `HOLYCLAUDER_PUBLISHED_PORTS=3000,5173,5174,5175,4321,4322,4323,4173,4174,4175,8000,8001,8002` and rewrite its comment to say the ports are published by default and the variable only changes the generated rule/preference order.

In `docs/configuration.md`, also rewrite the `## Published ports` table (around lines 102-115): change "The only default published mapping is the terminal" to say the terminal and the thirteen dev ports are published by default; list each active mapping and keep the two commented templates (web and Postgres). In `README.md` line 158, change "only `127.0.0.1:${HOLYCLAUDER_TERMINAL_PORT:-7681}:7681`" to include the thirteen dev ports.

In `README.md`, replace the port table with one row per group, using the full literal mappings so the docs test finds them:

```markdown
| Host mapping | Typical consumer |
| --- | --- |
| `127.0.0.1:3000:3000` | Next.js, Express, generic Node dev server |
| `127.0.0.1:5173:5173`, `127.0.0.1:5174:5174`, `127.0.0.1:5175:5175` | Vite dev servers |
| `127.0.0.1:4321:4321`, `127.0.0.1:4322:4322`, `127.0.0.1:4323:4323` | Astro dev servers |
| `127.0.0.1:4173:4173`, `127.0.0.1:4174:4174`, `127.0.0.1:4175:4175` | Vite preview servers |
| `127.0.0.1:8000:8000`, `127.0.0.1:8001:8001`, `127.0.0.1:8002:8002` | Django, Flask, `python3 -m http.server`, `http-server` |
| `127.0.0.1:${HOLYCLAUDER_WEB_PORT:-8080}:${HOLYCLAUDER_WEB_PORT:-8080}` | Optional arbitrary web app (commented out) |
```

Follow it with: these are published by default on loopback; the container app must listen on the same port; `HOLYCLAUDER_PUBLISHED_PORTS` defaults to the same thirteen ports and only needs changing if you alter the mappings.

In `docs/configuration.md`, change the `HOLYCLAUDER_PUBLISHED_PORTS` default to the thirteen-port list and state the ports are published by default.

- [ ] **Step 5: Verify**

Run: `taskset -c 0-3 node --test tests/docs_contract.test.mjs`
Expected: PASS (all ports documented).
Run: `TTYD_PASSWORD=dummy taskset -c 0-3 docker compose -f docker-compose.yaml config -q` and the same for `docker-compose.full.yaml`.
Expected: exit 0. Then rerun the smoke test if the daemon is available.

---

### Task 2: Add the app-deployment rule seeder

**Files:**
- Create: `scripts/seed-claude-deployment-rule.sh`
- Test: `tests/claude-deployment-rule.test.mjs`

**Interfaces:**
- Produces: `seed-claude-deployment-rule.sh [--dest-dir DIR] [--owner UID:GID] [--check-user USER] [--log-prefix PREFIX]`
- Produces: `DIR/holyclauder-app-deployment.md`
- Behavior: static output; exit 0 on success/skip/warning, exit 2 on an unknown argument.

- [ ] **Step 1: Write the failing tests**

Create `tests/claude-deployment-rule.test.mjs` modelled on `tests/claude-postgres-rule.test.mjs`, with `runRule(args, env)` and a temp root per test. Assert:

```js
test('writes a managed app-deployment rule', () => {
  // first line is '<!-- managed-by: holyclauder -->'
  // content includes '# App deployment conventions'
  // content includes 'docker-compose.yml'
  // content includes 'run.sh' and 'run.ps1'
  // content includes 'start', 'stop', 'restart', 'list'
  // content includes '/usr/local/share/holyclauder/templates/run.sh'
  // content includes 'postgres:19.0-trixie'
  // content includes 'docker-compose.full.yaml'
  // content includes 'SQLite'
  // mode is 0o644
});

test('is idempotent and reports unchanged on the second run'); // stdout matches /unchanged/
test('regenerates when the managed file is edited');            // edit, rerun, /wrote/, old text gone
test('preserves a user-authored file without the marker');
test('preserves a symlink and a directory at the target path');
test('warns and exits 0 when the destination is a regular file or unwritable');
test('exits 2 on an unknown argument');
```

Use `cleanEnv()` that removes `HOLYCLAUDER_*` variables so the test proves the seeder is static.

- [ ] **Step 2: Run the tests to confirm they fail**

Run: `taskset -c 0-3 node --test tests/claude-deployment-rule.test.mjs`
Expected: FAIL with `No such file or directory` for `scripts/seed-claude-deployment-rule.sh`.

- [ ] **Step 3: Implement the seeder**

Copy the structure of `scripts/seed-claude-database-rule.sh` (argument parsing, destination creation, writability check, target-preservation checks, temp-file + `mv`, mode `0644`, conditional `chown`). Remove all environment inputs. Set `RULE_NAME="holyclauder-app-deployment.md"`, `MARKER`, `LOG_PREFIX="claude-deployment-rule"`, and default `DEST_DIR="${HOME:-/home/dev}/.claude/config/rules"`.

The heredoc body (quoted, with no `%s` substitution) must be exactly:

```markdown
<!-- managed-by: holyclauder -->
# App deployment conventions

Every application you create in this container must follow these conventions.

## Deploy with Docker Compose

- Package and deploy every app with Docker Compose. The app root must contain a `docker-compose.yml`.
- Do not present bare `npm run dev`, `python app.py`, or ad-hoc background processes as the deployment path.
- Bind the app to `0.0.0.0` inside the container and use one of the published ports from the HolyClauder ports rule so it is reachable from the host.

## Ship run.sh and run.ps1

Every app must include both scripts at its repository root. Copy and adapt the reference implementations:

- `/usr/local/share/holyclauder/templates/run.sh`
- `/usr/local/share/holyclauder/templates/run.ps1`

They must support:

- `start` — `docker compose up -d --build`, then print every access URL.
- `stop` — `docker compose down`.
- `restart` — recreate the services.
- `list` — show the defined and running services plus every published port.

Keep `run.sh` executable (`chmod +x run.sh`). The default compose file is `docker-compose.yml`; allow an override.

## Use PostgreSQL

- Prefer PostgreSQL for persistence. Do not use SQLite, an in-memory database, or JSON files as the primary store.
- Use the `postgres` service from HolyClauder's `docker-compose.full.yaml`: image `postgres:19.0-trixie`, standard `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` variables, and a named volume at `/var/lib/postgresql`.
- For local deployment outside the HolyClauder container, include that `postgres` service in the app's own `docker-compose.yml` so `run.sh start` brings up the app and database together. Do not require the HolyClauder stack to be running.
- Read the password from the environment; never hardcode or commit it.
```

- [ ] **Step 4: Run the tests to confirm they pass**

Run: `taskset -c 0-3 node --test tests/claude-deployment-rule.test.mjs`
Expected: PASS.
Run: `taskset -c 0-3 shellcheck scripts/seed-claude-deployment-rule.sh`
Expected: no findings.

---

### Task 3: Ship the reference run scripts and wire them into the image

**Files:**
- Create: `templates/run.sh`
- Create: `templates/run.ps1`
- Modify: `Dockerfile:284-295`
- Modify: `scripts/entrypoint.sh:31-32,233-245`
- Test: `tests/run-scripts.test.mjs`
- Test: `tests/claude-deployment-rule.test.mjs` (add wiring test)

**Interfaces:**
- Produces: `run.sh [-f FILE] start|stop|restart|list|help`
- Produces: `run.ps1 [-ComposeFile FILE] start|stop|restart|list|help` (alias `-File`)
- Produces: image paths `/usr/local/share/holyclauder/templates/run.sh` and `/usr/local/share/holyclauder/templates/run.ps1`
- Consumes: the rule text from Task 2 (paths must match exactly)

- [ ] **Step 1: Write the failing script tests**

Create `tests/run-scripts.test.mjs` that, per test, makes a temp app directory containing a fake `docker` executable on `PATH` which appends its arguments to `docker.log` and prints `127.0.0.1:3000->3000/tcp` when the arguments include `ps`. Copy each template into the temp dir (skip the PowerShell cases when `pwsh` is unavailable) and assert:

- `run.sh help` exits 0 and prints `start`, `stop`, `restart`, `list`.
- `run.sh start` logs `compose -f docker-compose.yml up -d --build` and prints `http://127.0.0.1:3000`.
- `run.sh stop` logs `compose -f docker-compose.yml down`.
- `run.sh restart` logs both `down` and `up -d --build`.
- `run.sh list` logs `ps --all` and prints the URL.
- `run.sh -f custom.yml start` logs `-f custom.yml`.
- `run.sh bogus` exits non-zero.
- `run.ps1 start`, `stop`, `restart`, `list`, and `bogus` behave the same under `pwsh -NoProfile -File`.

- [ ] **Step 2: Run the tests to confirm they fail**

Run: `taskset -c 0-3 node --test tests/run-scripts.test.mjs`
Expected: FAIL because `templates/run.sh` and `templates/run.ps1` do not exist.

- [ ] **Step 3: Implement `templates/run.sh`**

Requirements: `set -Eeuo pipefail`; resolve `SCRIPT_DIR` and `cd` there; default `COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.yml}"`; parse `-f|--file FILE` anywhere before the command; commands `start`, `stop`, `restart`, `list`, `help`. Handle `help` (and no command) before any Docker check so usage works on a host without Docker. For the other commands, check `command -v docker` and exit 1 with a clear message. Run `docker compose -f "$COMPOSE_FILE" …` with `set -o pipefail`. For display, call:

```bash
docker compose -f "$COMPOSE_FILE" ps --all
docker compose -f "$COMPOSE_FILE" ps --format '{{.Ports}}' 2>/dev/null \
  | tr ',' '\n' | sed -nE 's/.*:([0-9]+)->[0-9]+\/(tcp|udp).*/http:\/\/127.0.0.1:\1/p' | sort -u
```

Print a heading before the URLs. `start` = `up -d --build`; `stop` = `down`; `restart` = `down` then `up -d --build`; `list` = `ps --all` + URLs only. Preserve the Compose exit code (use `|| exit $?`).

- [ ] **Step 4: Implement `templates/run.ps1`**

Mirror the behavior: `[CmdletBinding()] param([Parameter(Position=0)][ValidateSet('start','stop','restart','list','help')][string]$Command='list', [Alias('File')][string]$ComposeFile=$(if ($env:COMPOSE_FILE) { $env:COMPOSE_FILE } else { 'docker-compose.yml' }))`. Set `$ErrorActionPreference='Stop'`, locate the script directory, `Set-Location`. Handle `help` before any Docker check. For the other commands, check `Get-Command docker`, run `docker compose -f $ComposeFile …`, and check `$LASTEXITCODE` after each call. Parse `docker compose … ps --format '{{.Ports}}'` with `-split ','` and `-match ':(\d+)->\d+/(tcp|udp)'`, de-duplicate, and print `http://127.0.0.1:<port>`. Unknown commands exit 2.

- [ ] **Step 5: Install the seeder and templates; invoke the seeder**

In `Dockerfile`, after the existing seeder COPYs add:

```dockerfile
COPY scripts/seed-claude-deployment-rule.sh /usr/local/bin/seed-claude-deployment-rule.sh
COPY templates/run.sh /usr/local/share/holyclauder/templates/run.sh
COPY templates/run.ps1 /usr/local/share/holyclauder/templates/run.ps1
```

Extend the existing `chmod 0755` RUN segment with `/usr/local/bin/seed-claude-deployment-rule.sh` and `/usr/local/share/holyclauder/templates/run.sh`, and add `&& chmod 0644 /usr/local/share/holyclauder/templates/run.ps1` before the skills install.

In `scripts/entrypoint.sh`, add `SEED_DEPLOY_RULE_SCRIPT="/usr/local/bin/seed-claude-deployment-rule.sh"` beside the other seeders, then add a block after the published-ports block that builds `--dest-dir "$AGENT_RULES_DIR" --log-prefix "entrypoint"` (plus `--owner`/`--check-user` when root) and runs the seeder guarded by `|| warn "App-deployment rule seeding encountered an error; continuing startup"`.

- [ ] **Step 6: Add the wiring assertions**

In `tests/claude-deployment-rule.test.mjs` add a test mirroring the ports-rule wiring test: the Dockerfile copies the seeder and both templates; the same `chmod 0755` RUN segment includes the seeder and `run.sh`; `entrypoint.sh` contains the seeder path and invokes it after `"$SEED_PORTS_RULE_SCRIPT"`.

- [ ] **Step 7: Verify**

Run: `taskset -c 0-3 node --test tests/run-scripts.test.mjs tests/claude-deployment-rule.test.mjs`
Expected: PASS.
Run: `taskset -c 0-3 shellcheck templates/run.sh && bash -n scripts/entrypoint.sh`
Expected: no findings.
Run: `pwsh -NoProfile -File templates/run.ps1 help`
Expected: usage text, exit 0.

---

### Task 4: Name the PostgreSQL service in the existing rule

**Files:**
- Modify: `scripts/seed-claude-database-rule.sh:155-180`
- Test: `tests/claude-postgres-rule.test.mjs:40-80`

**Interfaces:**
- Consumes: existing `PGHOST`/`PGPORT`/`PGUSER`/`PGDATABASE` behavior (unchanged)
- Produces: rule text naming the `postgres` service and `docker-compose.full.yaml`

- [ ] **Step 1: Add the failing assertions**

In the first test of `tests/claude-postgres-rule.test.mjs`, add:

```js
assert.ok(content.includes('`postgres` service'));
assert.ok(content.includes('docker-compose.full.yaml'));
assert.ok(content.includes('docker-compose.yml'));
assert.ok(content.includes('Do not start or install another PostgreSQL server'));
```

- [ ] **Step 2: Run to confirm failure**

Run: `taskset -c 0-3 node --test tests/claude-postgres-rule.test.mjs`
Expected: FAIL on the first new assertion.

- [ ] **Step 3: Extend the rule body**

In the `## How to build apps here` section, replace the database bullets with text that states: the database is the `postgres` service defined in HolyClauder's `docker-compose.full.yaml`; do not start or install another PostgreSQL server; for local deployment outside the container, include that service in the app's own `docker-compose.yml` so `run.sh start` brings up app and database together. Keep the existing no-SQLite and `DATABASE_URL`/`PG*` bullets.

- [ ] **Step 4: Verify**

Run: `taskset -c 0-3 node --test tests/claude-postgres-rule.test.mjs`
Expected: PASS.

---

### Task 5: Final verification

**Files:** none.

- [ ] **Step 1: Run the fast test suites**

Run: `taskset -c 0-3 node --test tests/claude-deployment-rule.test.mjs tests/claude-ports-rule.test.mjs tests/claude-postgres-rule.test.mjs tests/docs_contract.test.mjs tests/run-scripts.test.mjs`
Expected: PASS.

- [ ] **Step 2: Run shell and Markdown checks**

Run: `taskset -c 0-3 shellcheck scripts/seed-claude-deployment-rule.sh scripts/seed-claude-database-rule.sh scripts/entrypoint.sh templates/run.sh`
Expected: no findings.
Run: `taskset -c 0-3 npx markdownlint-cli2 README.md docs/configuration.md docs/superpowers/specs/2026-12-05-app-deployment-rule-design.md`
Expected: no findings (MD013 is disabled by the repo config).

- [ ] **Step 3: Validate Compose**

Run: `TTYD_PASSWORD=dummy taskset -c 0-3 docker compose -f docker-compose.yaml config -q` and the same for `docker-compose.full.yaml`.
Expected: exit 0.

- [ ] **Step 4: Run the smoke test if Docker is available**

Run: `TTYD_PASSWORD=dummy taskset -c 0-3 bash tests/compose_contract_smoke.sh`
Expected: PASS, including the reachability check over the active `8000` mapping. If the daemon or image is unavailable, report it as not run rather than passing.
