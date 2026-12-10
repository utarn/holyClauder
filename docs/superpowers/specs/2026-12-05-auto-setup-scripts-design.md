# Auto-setup scripts (bash + PowerShell)

Date: 2026-12-05
Status: approved

## Intent

Taking HolyClauder from a fresh Docker-capable machine to a logged-in browser
terminal currently takes six manual steps (clone, copy `.env`, generate a
password, create six bind-mount roots, build, open the URL) and a long first
build. A user who found the project on GitHub should be able to run one command
and land on the terminal.

The repository is public at https://github.com/utarn/holyclauder, so the command
can fetch the setup script over HTTPS.

## Goals

- One copy-paste command per OS:
  - Linux/macOS: `curl -fsSL https://raw.githubusercontent.com/utarn/holyclauder/main/scripts/setup.sh | bash`
  - Windows: `irm https://raw.githubusercontent.com/utarn/holyclauder/main/scripts/setup.ps1 | iex`
- `scripts/setup.sh` and `scripts/setup.ps1` behave the same and are safe to
  re-run.
- Configure a fresh `.env` with generated secrets:
  - `TTYD_PASSWORD` — random, URL/header-safe.
  - `POSTGRES_PASSWORD` — random, URL-safe (it is embedded in `DATABASE_URL`).
  - `PUID`/`PGID` — derived from the host on Linux/macOS; left `1000` on Windows.
- Point `HOLYCLAUDER_IMAGE` at the published
  `registry2.zarimpun.com/ddmt/holyclauder:<VERSION>` tag.
- Create the six bind-mount roots and restrict the four credential stores
  (`data/agent`, `data/gh`, `data/glab`, `data/bdata`) to `0700`.
- Start the stack:
  1. `docker compose pull holyclauder`.
  2. On success: `docker compose up -d`.
  3. On pull failure: warn and run `docker compose up -d --build` (Compose tags
     the local build with the same `HOLYCLAUDER_IMAGE` name).
- Print the terminal URL, the `TTYD_PASSWORD`, and the next step
  (`/claude` with a token rendered by setup) at the end.

## Non-goals

- Installing Docker Engine, Docker Desktop, Compose, or Git. The scripts check
  for them and print the official install link, then exit non-zero.
- Editing an existing `.env`. If `.env` is present its values are used as-is;
  the script only warns when it sees the public `mdmt` default.
- Updating an existing checkout (`git pull`, branch changes).
- Changing the Compose files, Dockerfile, or published image.
- Opening a browser automatically.
- Non-amd64 or GPU hosts (already out of scope for the project).

## Anti-goals

- `curl | bash` behavior that writes outside the checkout or overwrites user
  files.
- Running the setup script as root and leaving root-owned bind-mount dirs.
- `source`-ing `.env` (arbitrary code execution from a config file).

## Constraints

- When piped, `$0`/`$PSScriptRoot` do not identify the repo, so the script must
  locate a checkout or clone one itself.
- `.env` is gitignored; `.env.example` is the canonical template and must remain
  the only committed example.
- Compose relative bind-mount paths resolve from the repository root, so all
  Compose commands run with the repo root as the working directory.
- The image is `linux/amd64`; the scripts do not change that.
- Repo style: LF line endings (`.gitattributes`), `shellcheck`-clean bash, no new
  runtime dependencies.
- Tests run with at most 4 vCPUs.

## Approaches

1. **Build locally only.** Matches the existing README quick start and always
   works, but the first run is a long build, especially emulated on Apple
   Silicon.
2. **Pull the published image, fall back to a local build.** Fast when
   `registry2.zarimpun.com` is reachable; still self-healing when it is not.

Option 2 was chosen (user selection: "B"). Option 1 remains as the fallback
path.

## Design

### Files

| File | Purpose |
| --- | --- |
| `scripts/setup.sh` | Bash entry point (Linux, macOS, WSL, Git Bash). |
| `scripts/setup.ps1` | PowerShell entry point (Windows PowerShell 5.1+ / pwsh). |
| `README.md` | One-liners at the top, then the existing manual quick start. |
| `tests/setup_script.test.mjs` | Contract test for both scripts and the README. |

### Shared behavior

Both scripts follow the same sequence:

1. **Locate the repo.** If the current directory contains `docker-compose.yaml`
   and `.env.example`, treat it as the checkout. Otherwise clone
   `https://github.com/utarn/holyclauder.git` shallowly into
   `${HOLYCLAUDER_SETUP_DIR:-./holyclauder}` at
   `${HOLYCLAUDER_SETUP_REF:-main}`. If the target exists and is a git checkout,
   reuse it; if it exists and is not, fail with a clear message.
2. **Check prerequisites.** `git` (only when cloning), `docker`, the Compose v2
   plugin (`docker compose version`), and a reachable daemon (`docker info`).
   Fail with the official install URL rather than installing anything.
3. **Write `.env`.**
   - Missing: copy `.env.example`, then replace `TTYD_PASSWORD`,
     `POSTGRES_PASSWORD`, `PUID`, `PGID`, and `HOLYCLAUDER_IMAGE` in place.
   - Present: leave untouched; read the existing `TTYD_PASSWORD` and ports for
     the final message; warn if `TTYD_PASSWORD=mdmt`.
4. **Create bind-mount roots.** Read the six `HOLYCLAUDER_*` directory values
   out of `.env` without executing it, resolve them from the repo root, create
   them, and `chmod 700` the four credential stores. PowerShell uses best-effort
   `icacls` inheritance removal (Docker Desktop maps permissions through its
   Linux VM; failures are not fatal).
5. **Start.** Default Compose file `docker-compose.yaml`; the full file via
   `HOLYCLAUDER_SETUP_COMPOSE=full`. Pull the `holyclauder` service; on failure
   rebuild. Skip entirely with `HOLYCLAUDER_SETUP_START=0`.
6. **Report.** Print the host URL (`127.0.0.1:${HOLYCLAUDER_TERMINAL_PORT}`),
   the password, `docker compose ps`, and the `/claude` OAuth next step.

### Configuration

Flags are supported when the script is run as a file. Because `irm | iex`
cannot forward arguments, the same knobs are available as environment
variables for both scripts; those are the documented universal interface.

| Env var | Default | Meaning |
| --- | --- | --- |
| `HOLYCLAUDER_SETUP_DIR` | `./holyclauder` | Clone destination when not already in a checkout. |
| `HOLYCLAUDER_SETUP_REF` | `main` | Git branch/tag to clone. |
| `HOLYCLAUDER_SETUP_START` | `1` | `0` configures only, starts nothing. |
| `HOLYCLAUDER_SETUP_BUILD` | `0` | `1` skips the pull and always builds locally. |
| `HOLYCLAUDER_SETUP_COMPOSE` | `quick` | `full` uses `docker-compose.full.yaml`. |

Bash flags: `--dir`, `--ref`, `--no-start`, `--build`, `--full`, `--help`.
PowerShell flags: `-Dir`, `-Ref`, `-NoStart`, `-Build`, `-Full`, `-Help`.

### Secret generation

- `TTYD_PASSWORD`: 24 random bytes, Base64URL (`+`/`/` → `-`/`_`, padding
  stripped), so it is safe in an HTTP Basic auth header and in shell history.
- `POSTGRES_PASSWORD`: 24 random bytes, hex, because `DATABASE_URL` embeds it
  without escaping.
- `PUID`/`PGID`: `id -u`/`id -g` when numeric and non-zero and < 65536;
  otherwise `1000` (the entrypoint already rejects `0`).

### README

Immediately after `# HolyClauder`, before the intro paragraph, add a short
"run it in one line" block with the bash and PowerShell commands, one sentence
on what the script does, and a link to the existing manual quick start. Rename
the existing `## Quick start` to `## Manual quick start` and keep it intact as
the reference path.

### Tests

`tests/setup_script.test.mjs` (Node, runs in CI):

- Both script files exist and contain the required phrases (`.env.example`,
  `docker compose`, `VERSION`, registry image, `TTYD_PASSWORD`,
  `POSTGRES_PASSWORD`, `chmod`/`icacls`).
- `README.md` contains both one-liners at the top (before `## Manual quick
  start`).
- `bash -n scripts/setup.sh` parses.
- If `pwsh` is on `PATH`, PowerShell parser check; otherwise skip.
- `shellcheck` runs when available.

A behavioral smoke test copies `.env.example` and `docker-compose.yaml` into a
temp dir, runs `bash scripts/setup.sh --no-start` with `HOLYCLAUDER_SETUP_DIR`
pointing at the temp copy, and asserts `.env` exists, has non-placeholder
`TTYD_PASSWORD`/`POSTGRES_PASSWORD`, and that the six directories were created.

## Left to the builder

- Exact message wording and progress output style (keep it short).
- Whether to use `curl -fsSL` vs `wget` as a fallback for the clone step
  (clone uses `git`; the fallback is not required).
- Whether PowerShell opens Explorer at the repo directory. Default: no.
