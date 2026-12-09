# Claude Code PostgreSQL Rule Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate a HolyClauder-managed Claude Code global rule that tells `claude` to use the companion PostgreSQL database and its existing credentials.

**Architecture:** A new idempotent `seed-claude-database-rule.sh` reads `PGHOST`/`PGPORT`/`PGUSER`/`PGDATABASE` at container start and writes `~/.claude/config/rules/holyclauder-postgresql.md`. The entrypoint prepares the rules directory and invokes it after skill seeding; the Dockerfile installs it. The password is never written — the rule instructs the model to read `$PGPASSWORD` or `$DATABASE_URL`.

**Tech Stack:** Bash (`set -Eeuo pipefail`), Markdown rules for Claude Code CLI, Node.js `node:test` for tests.

**Spec:** `docs/superpowers/specs/2026-12-05-claude-postgres-rule-design.md`

## Global Constraints

- Never write the value of `PGPASSWORD` or `DATABASE_URL` (it embeds the password) into the generated rule or any temp file.
- Rule path: `~/.claude/config/rules/holyclauder-postgresql.md`; first line `<!-- managed-by: holyclauder -->`.
- Preserve any existing user-authored file that lacks the marker; never follow or replace a symlink at the target.
- Non-fatal: any filesystem problem logs a warning and exits 0 so container startup succeeds.
- No new runtime dependencies; tests use the Node.js standard library.
- Every test/lint command runs with at most 4 vCPUs: `taskset -c 0-3 …`.

## Review Focus

- **Secret leakage:** the literal password (alone or inside `DATABASE_URL`) must not appear in output, logs, or the rule file.
- **User-rule safety:** an existing `holyclauder-postgresql.md` without the marker, or a symlink at that path, is preserved untouched.
- **Startup resilience:** missing/unwritable rules directory, `HOME` unset, or a regular file at the destination warns and continues.
- **Value injection:** env values containing `$`, backticks, quotes, `&`, or newlines must not be shell-expanded or corrupt the Markdown; reject newlines.
- **Idempotency:** a second run leaves the file byte-identical and reports `unchanged`.

---

### Task 1: Create the rule seeder with tests

**Files:**
- Create: `scripts/seed-claude-database-rule.sh`
- Test: `tests/claude-postgres-rule.test.mjs`

**Interfaces:**
- Produces: `seed-claude-database-rule.sh [--dest-dir DIR] [--owner UID:GID] [--check-user USER] [--log-prefix PREFIX]`
- Consumes: `PGHOST`, `PGPORT` (default `5432`), `PGUSER` (default `holyclauder`), `PGDATABASE` (default `holyclauder`), `DATABASE_URL`, `PGPASSWORD`, `HOME`.
- Behavior: exits 0 on success, skip, or filesystem warning; exits 2 on an unknown argument.

- [ ] **Step 1: Write the failing tests**

Create `tests/claude-postgres-rule.test.mjs` using `node:test`, `node:assert/strict`, `spawnSync`, and `fs`. Add a `runRule(args, env)` helper that runs `bash scripts/seed-claude-database-rule.sh` and a `cleanEnv(overrides)` helper that deletes every key matching `/^PG[A-Z]+$/` plus `DATABASE_URL`, then merges `overrides`. Use a temp root per test with `mkdtempSync`.

Tests:

```js
test('writes a managed rule with literal connection details and no secrets', () => {
  // env: PGHOST=postgres, PGPORT=5432, PGUSER=holyclauder, PGDATABASE=holyclauder,
  //      PGPASSWORD=s3cr3t-pa$$, DATABASE_URL=postgresql://holyclauder:s3cr3t-pa$$@postgres:5432/holyclauder
  // assert exit 0; rule first line is the marker; content includes
  //   '| Host | postgres |', '| Port | 5432 |', '| Database | holyclauder |', '| User | holyclauder |'
  // content includes literal '$PGPASSWORD' and '$DATABASE_URL'
  // content does NOT include 's3cr3t-pa$$'; mode is 0o644
});

test('honors overridden connection values', () => {
  // PGHOST=db.internal PGPORT=6543 PGUSER=appuser PGDATABASE=appdb
  // assert each literal appears in the rule
});

test('is idempotent and reports unchanged on the second run', () => {
  // run twice; second stdout matches /unchanged/; file bytes identical
});

test('preserves a user-authored file without the managed marker', () => {
  // pre-create target with '# my own postgres rule'; run; exit 0;
  // content unchanged; stderr matches /WARNING:.*preserv/i
});

test('preserves a symlink at the target path', () => {
  // symlink target -> external file; run; link still a symlink and external content unchanged
});

test('skips when no companion database is configured', () => {
  // env without PGHOST and DATABASE_URL; exit 0; target missing; stderr matches /no companion PostgreSQL configured/
});

test('warns and exits 0 when the destination is a regular file', () => {
  // --dest-dir points at a file; stderr matches /not a directory/
});

test('rejects connection values containing a newline without writing', () => {
  // PGHOST='postgres\n# injected'; exit 0; stderr matches /invalid|newline/; target missing
});

test('warns and exits 0 when the destination directory is unwritable', () => {
  // skip when process.getuid() === 0; chmod dir 0o555; stderr matches /not writable/
});

test('exits 2 on an unknown argument', () => {
  // bash script --bogus; status 2
});
```

- [ ] **Step 2: Run tests and verify they fail**

Run: `taskset -c 0-3 node --test tests/claude-postgres-rule.test.mjs`
Expected: FAIL — script missing (`bash: ... No such file or directory`).

- [ ] **Step 3: Implement the seeder**

Create `scripts/seed-claude-database-rule.sh` (mode 0755) with:

- Defaults: `RULE_NAME="holyclauder-postgresql.md"`, `MARKER="<!-- managed-by: holyclauder -->"`, `DEST_DIR="${HOME:-/home/dev}/.claude/config/rules"`, `LOG_PREFIX="claude-db-rule"`.
- Parse `--dest-dir`, `--owner`, `--check-user`, `--log-prefix`; unknown argument → `warn` + exit 2.
- Before defaulting, detect availability: if both `PGHOST` and `DATABASE_URL` are empty, log `no companion PostgreSQL configured (PGHOST and DATABASE_URL are unset); skipping` and exit 0. Then apply defaults.
- Reject newline/CR in `PGHOST`, `PGPORT`, `PGUSER`, `PGDATABASE`: warn and exit 0.
- Destination checks in this order: existing non-directory → warn + exit 0 (never treat `/dev/null` specially); `mkdir -p` failure → warn + exit 0; writability (root + `--check-user` via `runuser`, otherwise `test -w`) → warn + exit 0.
- Target exists as a symlink → warn `preserving user-managed rule` + exit 0.
- Target exists as a regular file: if `grep -qF "$MARKER"` fails → warn `preserving user-managed rule` + exit 0; otherwise regenerate.
- Build the rule in a quoted heredoc with `__PGHOST__`, `__PGPORT__`, `__PGUSER__`, `__PGDATABASE__` placeholders, then replace each via `${body//__PGHOST__/$PGHOST}` etc. (quoted heredoc keeps `$PGPASSWORD`/`$DATABASE_URL` literal and avoids command substitution).
- Rule content: marker; title; one paragraph that the companion PostgreSQL database is available on the private Compose network; a table with Host/Port/Database/User literal values and `Password | from $PGPASSWORD or $DATABASE_URL — never write it into source`; a paragraph naming `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE`, `DATABASE_URL` and forbidding hardcoding/printing/committing the password; a `psql -c 'select 1'` verification example; and a `## How to build apps here` policy list: prefer PostgreSQL for persistence; do not use SQLite/in-memory/JSON files as the primary store unless asked; point ORMs (`DATABASE_URL`) or `PG*` at the existing instance; do not start or install another PostgreSQL or change credentials; use project migrations; the database is internal (`postgres:5432`) and not published to the host.
- Compare with existing file: identical → log `unchanged ${target}`, exit 0. Otherwise write to `mktemp "${DEST_DIR}/.${RULE_NAME}.XXXXXX"`, `chmod 0644`, `chown` when root and `--owner` set, `mv -f` into place. Clean up the temp file with an EXIT trap.
- Log `wrote ${target}` on success.

- [ ] **Step 4: Run tests and verify they pass**

Run: `taskset -c 0-3 node --test tests/claude-postgres-rule.test.mjs`
Expected: PASS, all tests.

- [ ] **Step 5: Commit**

```bash
git add scripts/seed-claude-database-rule.sh tests/claude-postgres-rule.test.mjs
git commit -m "feat: seed Claude Code rule for companion PostgreSQL"
```

---

### Task 2: Wire the seeder into the image and entrypoint

**Files:**
- Modify: `Dockerfile:257-261`
- Modify: `scripts/entrypoint.sh:26-29`, `:123-144`, `:146-161`
- Test: `tests/claude-postgres-rule.test.mjs` (append)

**Interfaces:**
- Consumes: the script path `/usr/local/bin/seed-claude-database-rule.sh` and its Task 1 CLI.
- Produces: the entrypoint creates `$AGENT_CONFIG_DIR/rules`, includes it in the chmod loop, and invokes the seeder with `--dest-dir "$AGENT_RULES_DIR" --log-prefix entrypoint` plus `--owner`/`--check-user` when root.

- [ ] **Step 1: Append failing wiring tests**

Add to `tests/claude-postgres-rule.test.mjs`:

```js
test('Dockerfile installs and makes the rule seeder executable', () => {
  // matches /COPY scripts\/seed-claude-database-rule\.sh \/usr\/local\/bin\/seed-claude-database-rule\.sh/
  // and the chmod block includes /usr/local/bin/seed-claude-database-rule.sh
});

test('entrypoint prepares the rules dir and invokes the seeder', () => {
  // spawn bash -n on entrypoint and script
  // entrypoint includes 'AGENT_RULES_DIR="$AGENT_CONFIG_DIR/rules"',
  //   'SEED_DB_RULE_SCRIPT="/usr/local/bin/seed-claude-database-rule.sh"',
  //   'prepare_dir "$AGENT_RULES_DIR"', and an invocation of "$SEED_DB_RULE_SCRIPT"
});
```

- [ ] **Step 2: Run tests and verify they fail**

Run: `taskset -c 0-3 node --test tests/claude-postgres-rule.test.mjs`
Expected: FAIL on the two new tests only.

- [ ] **Step 3: Update Dockerfile**

In the pinned-skills block, add:

```dockerfile
COPY scripts/seed-claude-database-rule.sh /usr/local/bin/seed-claude-database-rule.sh
```

and add `/usr/local/bin/seed-claude-database-rule.sh` to the existing `chmod 0755` invocation (keep the current line continuation style).

- [ ] **Step 4: Update entrypoint.sh**

- Near the other paths: `AGENT_RULES_DIR="$AGENT_CONFIG_DIR/rules"` and `SEED_DB_RULE_SCRIPT="/usr/local/bin/seed-claude-database-rule.sh"`.
- Call `prepare_dir "$AGENT_RULES_DIR"` with the other directories and add it to the `chmod 0755` loop.
- After the existing skills seeding block, add a block that runs the seeder when executable, passing `--dest-dir "$AGENT_RULES_DIR" --log-prefix "entrypoint"` and, when root, `--owner "${PUID}:${PGID}" --check-user "$DEV_USER"`. On failure, `warn` and continue (never abort startup).

- [ ] **Step 5: Run tests and verify they pass**

Run: `taskset -c 0-3 node --test tests/claude-postgres-rule.test.mjs`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add Dockerfile scripts/entrypoint.sh tests/claude-postgres-rule.test.mjs
git commit -m "feat: wire PostgreSQL rule seeding into container startup"
```

---

### Task 3: Document the generated rule

**Files:**
- Modify: `docs/configuration.md` (Claude Code/agent-state area)
- Modify: `README.md` (PostgreSQL paragraph, around the Compose description)

**Interfaces:**
- Consumes: behavior defined in Tasks 1–2.
- Produces: user-facing documentation.

- [ ] **Step 1: Update `docs/configuration.md`**

Add a short subsection stating that at startup HolyClauder writes
`~/.claude/config/rules/holyclauder-postgresql.md` (inside the agent-state mount) from the
active `PG*`/`DATABASE_URL` values, that it is marked `<!-- managed-by: holyclauder -->`,
that a user file without the marker is preserved, and that the password is referenced as
`$PGPASSWORD`/`$DATABASE_URL` rather than written.

- [ ] **Step 2: Update `README.md`**

In the PostgreSQL/Compose paragraph, add one sentence: the container auto-generates an
Claude Code global rule telling `claude` to prefer the companion PostgreSQL database and use
the existing `DATABASE_URL`/`PG*` credentials.

- [ ] **Step 3: Run the docs and rule tests**

Run: `taskset -c 0-3 node --test tests/claude-postgres-rule.test.mjs tests/docs_contract.test.mjs`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add docs/configuration.md README.md
git commit -m "docs: describe the generated Claude Code PostgreSQL rule"
```
