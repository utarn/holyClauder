# Configuration reference

This page lists every environment variable, published port, and mount that ships
with HolyClauder. Defaults match [`.env.example`](../.env.example) and
[`docker-compose.yml`](../docker-compose.yml). Copy `.env.example` to
`.env` and edit it; Compose reads `.env` from the repository root automatically.

Run Compose from the repository root because the default bind-mount paths are
relative to it.

## Environment variables

### Terminal and runtime

| Variable | Default | Meaning / override |
| --- | --- | --- |
| `TTYD_PASSWORD` | `mdmt` | HTTP Basic auth password for every terminal path. Compose falls back to `mdmt` when it is unset; change it to a long random value, e.g. `openssl rand -base64 24`, on any shared or non-loopback host. |
| `PUID` | `1000` | Host UID mapped onto the container `dev` user for bind-mount ownership. On Linux set it to `id -u`. `0` is rejected and replaced with `1000`. |
| `PGID` | `1000` | Host GID mapped onto `dev`. On Linux set it to `id -g`. `0` is rejected and replaced with `1000`. |
| `TZ` | `UTC` | Container timezone (for example `America/New_York`). |
| `NODE_OPTIONS` | empty | Node.js runtime options, e.g. `--max-old-space-size=4096`. |
| `DISABLE_AUTOUPDATER` | `true` | Set by the Compose file; keeps the pinned `claude` binary from self-updating at runtime. Leave it at `true` unless you deliberately want an unpinned CLI. |

### Terminal routing and images

| Variable | Default | Meaning / override |
| --- | --- | --- |
| `HOLYCLAUDER_TERMINAL_PORT` | `7681` | Host published port for the **terminal router** (`/` **Dashboard**, `/studio` **Studio**, `/files` **Files route**, `/claude`, `/shell`, `/preview/<port>/` **Preview route**, and `/database` **Database route**). The container side is fixed at `7681`. Published on `127.0.0.1` only. |
| `HOLYCLAUDER_WEB_PORT` | `8080` | Host and container port used by the active `HOLYCLAUDER_WEB_PORT` mapping. The app inside the container must listen on the same port. Loopback-bound like every other published port. |
| `HOLYCLAUDER_PUBLISHED_PORTS` | `3000,5173,5174,5175,4321,4322,4323,4173,4174,4175,8000,8001,8002` | Comma- or whitespace-separated list of published application ports. The thirteen dev-server ports are published by default, and an unset value (or one absent from `.env`) resolves to the same list. Change it only when you alter the Compose mappings (for example `13000:3000`) so the entrypoint writes `~/.claude/config/rules/holyclauder-ports.md` with the matching preference order. Set it to an explicitly empty value (`HOLYCLAUDER_PUBLISHED_PORTS=`) to write no rule and remove a HolyClauder-managed one. |
| `HOLYCLAUDER_UPLOAD_TTL_DAYS` | `7` | Retention period (in days) for browser-uploaded files stored in `/workspace/.uploads/` via `/claude`, `/shell`, or the **Files route** (`/files`). Expired files are lazily pruned on upload requests. Set to `0` to disable automatic pruning. |
| `HOLYCLAUDER_IMAGE` | `holyclauder:local` | Image tag Compose runs. Override to pin a published tag or an image built elsewhere. The setup scripts write `registry2.zarimpun.com/ddmt/holyclauder:latest` for a new `.env` and update an existing `.env` to that tag when it differs. |
| `HOLYCLAUDER_CONTAINER_NAME` | `holyclauder` | Container name. Override when running a second instance beside the normal stack. |

### Bind-mount roots

| Variable | Default | Meaning / override |
| --- | --- | --- |
| `HOLYCLAUDER_WORKSPACE` | `./workspace` | Host directory mounted at `/workspace`; your projects and the container working directory. Absolute or relative. |
| `HOLYCLAUDER_AGENT_DIR` | `claude` | Docker named volume mounted at `/home/dev/.claude`; OAuth token, CLI settings, and agent state. Set it to a host path containing `/` (for example `./data/agent`) to bind-mount a host directory instead. |
| `HOLYCLAUDER_TERMINAL_STATE` | `./data/terminal` | Host directory mounted at `/home/dev/.local/state`; terminal/tmux state kept separate from agent state. |
| `HOLYCLAUDER_GH_CONFIG_DIR` | `./data/gh` | Host directory mounted at `/home/dev/.config/gh`; persisted GitHub CLI (`gh`) auth and config. Treat as a credential store (`chmod 700`). |
| `HOLYCLAUDER_GLAB_CONFIG_DIR` | `./data/glab` | Host directory mounted at `/home/dev/.config/glab-cli`; persisted GitLab CLI (`glab`) auth and config. Treat as a credential store (`chmod 700`). |
| `HOLYCLAUDER_BDATA_CONFIG_DIR` | `./data/bdata` | Host directory mounted at `/home/dev/.config/brightdata-cli`; persisted Bright Data CLI (`bdata`/`brightdata`) credentials and scraper config. Treat as a credential store (`chmod 700`). |
| `HOLYCLAUDER_GIT_CONFIG_DIR` | `./data/git` | Host directory mounted at `/home/dev/.config/git`; the setup scripts copy the host's global Git config here as `config`. |
| `HOLYCLAUDER_DOCKER_SOCKET` | `/var/run/docker.sock` | Host Docker daemon socket mounted into `/var/run/docker.sock` by `docker-compose.yml`. Override for rootless Docker or a custom socket path. Mounting the socket grants host-root-equivalent control over the daemon; remove the mapping with a local `compose.override.yml` if you do not want it. |

On Linux, the host credential roots (`data/gh`, `data/glab`, `data/bdata`) are
set to `chmod 700`; the `claude` agent volume is Docker-managed. On Windows,
`setup.ps1` instead grants
`Everyone` full control (inherited) on every bind-mount root: Docker Desktop's
file-sharing backend opens the source in a context that the profile's
user/SYSTEM/Administrators ACEs do not cover, so a narrower ACL makes container
creation fail with `Access is denied`. Keep the checkout under a single-user
profile on a workstation.

### Companion PostgreSQL database

The Compose file runs a companion `postgres` service (official PostgreSQL 19.0)
on the shared `holyclauder` user-defined bridge network and passes standard
`PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE`, and `DATABASE_URL`
connection variables into the `holyclauder` container so the bundled PostgreSQL
19 `psql` client and Go, Rust, C/C++, Node, and Python database drivers connect
immediately without extra setup.

| Variable | Default | Meaning / override |
| --- | --- | --- |
| `HOLYCLAUDER_POSTGRES_IMAGE` | `postgres:19.0-trixie` | Official PostgreSQL image tag (Docker Hub `postgres:latest`). PostgreSQL 18+ mounts persistent data at `/var/lib/postgresql` (`PGDATA=/var/lib/postgresql/<major>/docker`). |
| `HOLYCLAUDER_POSTGRES_CONTAINER_NAME` | `${HOLYCLAUDER_CONTAINER_NAME:-holyclauder}-postgres` | Companion database container name; derived from `HOLYCLAUDER_CONTAINER_NAME` by default so parallel stacks do not collide. |
| `POSTGRES_USER` | `holyclauder` | Initial superuser role created on first cluster initialization (`initdb`). Only takes effect when the persistent volume is empty. |
| `POSTGRES_PASSWORD` | `holyclauder-dev` | Initial superuser password set on first `initdb` and exported to `holyclauder` via `PGPASSWORD` and `DATABASE_URL`. Replace in `.env` using URL-safe characters (`openssl rand -hex 24`). |
| `POSTGRES_DB` | `holyclauder` | Default database created on first `initdb` and exported via `PGDATABASE` and `DATABASE_URL`. |
| `HOLYCLAUDER_POSTGRES_PORT` | `5432` | Host port for the active loopback-only Postgres mapping (`127.0.0.1:${HOLYCLAUDER_POSTGRES_PORT:-5432}:5432`) used by host GUI tools. Inside `holyclauder`, always connect to `postgres:5432` or use `DATABASE_URL`. |

### pgAdmin 4 (Database route `/database`)

The `pgadmin` service runs the official pgAdmin 4 container on the shared
`holyclauder` bridge network. It publishes **no host port**: the only entry
point is `http://127.0.0.1:7681/database` (the **Database route**) on the
**terminal router**, behind the same `TTYD_PASSWORD` Basic auth as the terminal.
The router forwards the `/database` prefix unchanged and sets
`X-Script-Name: /database`; pgAdmin runs with `SCRIPT_NAME=/database`, so its
URLs and session cookie stay under the subpath.

| Variable | Default | Meaning / override |
| --- | --- | --- |
| `PGADMIN_DEFAULT_EMAIL` | `mdmt@scigrad.com` | pgAdmin login email. The login password is `TTYD_PASSWORD`. The login is created only when `pgadmin_data` is first initialized. |
| `HOLYCLAUDER_PGADMIN_IMAGE` | `dpage/pgadmin4:9.19.0` | Official pgAdmin 4 image. 9.19.0 is the last release before PostgreSQL 19 support (9.20, due 2026-12-10); browsing and the query tool work, but Backup/Restore does not against PG19. |
| `HOLYCLAUDER_PGADMIN_CONTAINER_NAME` | `${HOLYCLAUDER_CONTAINER_NAME:-holyclauder}-pgadmin` | pgAdmin container name. |
| `HOLYCLAUDER_PGADMIN_ENTRYPOINT` | `./scripts/pgadmin-entrypoint.sh` | Wrapper entrypoint that regenerates the default connection and `.pgpass` on every start. Override only for a Compose copy outside the repository. |

The wrapper generates `/var/lib/pgadmin/servers.json` and the matching
per-user `.pgpass` on every start, so the pre-seeded default connection uses
`POSTGRES_USER`/`POSTGRES_DB` and follows a rotated `POSTGRES_PASSWORD`
without resetting the volume. The connection is full read/write, matching the
compose Postgres credentials. `PGADMIN_REPLACE_SERVERS_ON_STARTUP=True` keeps
the generated default connection authoritative; servers added only through
the UI do not survive a restart. Changing `TTYD_PASSWORD` changes the router's
Basic auth immediately but not pgAdmin's stored login; reset the
`pgadmin_data` volume (or change it in pgAdmin) to update that login.

### Generated Claude Code PostgreSQL rule

When the companion database is configured, HolyClauder writes
`~/.claude/config/rules/holyclauder-postgresql.md` at startup from the active `PG*`
values (`DATABASE_URL` enables generation when `PGHOST` is unset). The file lives
inside the agent-state mount
(`HOLYCLAUDER_AGENT_DIR`), is marked `<!-- managed-by: holyclauder -->`, and is
kept current each start (rewritten only when the values change); a user-authored
file at that path without the marker is preserved. The password is never written:
the rule tells `claude` to read `$PGPASSWORD` or `$DATABASE_URL` instead.

### Generated Claude Code published-ports rule

When `HOLYCLAUDER_PUBLISHED_PORTS` is non-empty, HolyClauder writes
`~/.claude/config/rules/holyclauder-ports.md` at startup listing the published
ports in preference order so `claude` runs web apps and dev servers on
host-reachable ports (and binds `0.0.0.0` inside the container while avoiding
the reserved terminal ports `7681`, `7682`, and `7683`). Entries may be plain
ports (`3000`), `host:container` pairs (`13000:3000`), or `ip:host:container`
triples (`127.0.0.1:3000:3000`), with optional `/tcp` or `/udp` suffixes. The
file is marked `<!-- managed-by: holyclauder -->` and updated idempotently on
every start. An unset `HOLYCLAUDER_PUBLISHED_PORTS` (or one absent from `.env`)
resolves to the thirteen-port default and keeps a managed rule. An explicitly
empty value (`HOLYCLAUDER_PUBLISHED_PORTS=`) removes a managed rule; any
user-authored file without the marker is always preserved.

### Generated Claude Code app-deployment rule

At every startup HolyClauder writes
`~/.claude/config/rules/holyclauder-app-deployment.md` (inside the agent-state
mount, `HOLYCLAUDER_AGENT_DIR`). The rule is static and takes no environment
input. It requires every app `claude` creates to deploy with Docker Compose (a
`docker-compose.yml` at the app root), ship `run.sh` and `run.ps1` supporting
`start`, `stop`, `restart`, and `list` (with `start` and `list` printing every
access URL/port), and use PostgreSQL for persistence rather than SQLite, an
in-memory store, or JSON files. It points at the reference implementations at
`/usr/local/share/holyclauder/templates/run.sh` and
`/usr/local/share/holyclauder/templates/run.ps1`.

The file is marked `<!-- managed-by: holyclauder -->`, rewritten only when its
content changes (idempotent), and preserves a user-authored file without the
marker, as well as a symlink or directory at that path. When the destination is
unusable the entrypoint logs a warning and startup continues.

### Generated Claude Code checkpoint rule

At every startup HolyClauder writes
`~/.claude/config/rules/holyclauder-checkpoints.md` (inside the agent-state
mount, `HOLYCLAUDER_AGENT_DIR`) via `scripts/seed-claude-checkpoint-rule.sh`. The
rule is static and takes no environment input. It instructs `claude` to initialize
new **projects** (`/workspace/<project>`) on branch `main` with safe `.gitignore`
defaults, save named **checkpoints** via `hc-checkpoint save` before risky
multi-file edits and after working milestones, and prefer non-destructive
`hc-checkpoint undo` / `hc-checkpoint redo` (which snapshot dirty work onto
`refs/holyclauder/undo-backups/*` and append restore commits instead of running
`git reset --hard`). Login shells (`/shell`) also define `checkpoint`
(`hc-checkpoint save`) and `undo` (`hc-checkpoint undo`) aliases via
`/etc/profile.d/holyclauder-aliases.sh`.

The file is marked `<!-- managed-by: holyclauder -->`, rewritten only when its
content changes (idempotent), and preserves a user-authored file without the
marker, as well as a symlink or directory at that path. When the destination is
unusable the entrypoint logs a warning and startup continues.

### Optional automation authentication

Browser OAuth through `/claude` is the default and needs none of these. Uncomment
exactly one automation mode (see
[claude-auth.md](claude-auth.md)). Never commit real secrets.

| Variable | Default | Meaning / override |
| --- | --- | --- |
| `ANTHROPIC_AUTH_TOKEN` | unset | Anthropic API token. Also set the provider to `"claude"` in `~/.claude/claude-cli/settings.json`. Do not bake it into the image. |
| `CLAUDE_ADC_AUTH` | unset | Set to `true` to use Application Default Credentials instead of interactive OAuth. |
| `GOOGLE_APPLICATION_CREDENTIALS` | unset | Path to a service-account file for ADC, for example `/run/secrets/gcp.json`. Mount the file read-only into the container. |

## Published ports

The terminal, the thirteen dev-server ports, the web port, SSH, and the Postgres
host port are published by default. Every mapping binds `127.0.0.1`; widen one
only behind TLS and authentication.

| Mapping | Purpose |
| --- | --- |
| `127.0.0.1:${HOLYCLAUDER_TERMINAL_PORT:-7681}:7681` | Authenticated **terminal router**. Serves the **Dashboard** (`/`), **Studio** (`/studio`), **Files route** (`/files`), `/claude`, `/shell`, **Preview route** (`/preview/<port>/`), and **Database route** (`/database`). |
| `127.0.0.1:3000:3000` | Active default: Next.js, Express, or a generic Node dev server. |
| `127.0.0.1:5173:5173` | Active default: Vite dev server. |
| `127.0.0.1:5174:5174` | Active default: Vite dev server (second instance). |
| `127.0.0.1:5175:5175` | Active default: Vite dev server (third instance). |
| `127.0.0.1:4321:4321` | Active default: Astro dev server. |
| `127.0.0.1:4322:4322` | Active default: Astro dev server (second instance). |
| `127.0.0.1:4323:4323` | Active default: Astro dev server (third instance). |
| `127.0.0.1:4173:4173` | Active default: Vite preview server. |
| `127.0.0.1:4174:4174` | Active default: Vite preview server (second instance). |
| `127.0.0.1:4175:4175` | Active default: Vite preview server (third instance). |
| `127.0.0.1:8000:8000` | Active default: Django, Flask, `python3 -m http.server`, or `http-server`. |
| `127.0.0.1:8001:8001` | Active default: generic HTTP server (second instance). |
| `127.0.0.1:8002:8002` | Active default: generic HTTP server (third instance). |
| `127.0.0.1:${HOLYCLAUDER_WEB_PORT:-8080}:${HOLYCLAUDER_WEB_PORT:-8080}` | Active default: arbitrary app on an overridable port. Both sides use the variable, so the app must listen on `HOLYCLAUDER_WEB_PORT`. |
| `127.0.0.1:2222:22` | Active default: SSH, host port `2222` to container port `22`. |
| `127.0.0.1:${HOLYCLAUDER_POSTGRES_PORT:-5432}:5432` | Active default on `postgres`: loopback-only host access from GUI clients. Inside the bridge network, applications use `postgres:5432`. |

The dev-server mappings and the web and Postgres host ports are active by
default, so a server started in the container on one of those ports is
immediately reachable from the host on the same port.
`HOLYCLAUDER_PUBLISHED_PORTS` defaults to the same thirteen dev ports and only
needs changing if you alter the mappings.

The two inner ttyd-mobile instances listen on container-loopback `7682` (shell)
and `7683` (`claude`). They are never published to the host; only the **terminal
router** on `7681` is. The mobile-friendly frontend is served on `/shell` and
`/claude`, so a phone can use them with the on-screen keyboard and touch selection.
A `40px` Mission Control Strip spans `/`, `/claude`, `/studio`, `/files`, and
`/shell` (with `Database` opening `/database` in a new tab) and carries a shared
persisted `EN / ไทย / 中文` language selector and a `System / Light / Dark` theme
selector. On `/claude` and `/shell`, `📎 Upload`, `⌨`, the language selector, and the
theme selector live inside that top bar: on mouse-driven screens the keyboard
starts hidden, `⌨` toggles it, and each browser remembers its choice. The
language selector switches the UI chrome between English, Thai, and Chinese; the
Thai/English Kedmanee keyboard layout has its own `ไทย/EN` toggle so an English or
Chinese interface can still type Thai. The theme selector persists per browser,
and `System` follows the operating system's `prefers-color-scheme`, including
the shell/`claude` xterm palette and the on-screen keyboard.

### Terminal router routes

All routes below are served on `127.0.0.1:${HOLYCLAUDER_TERMINAL_PORT:-7681}`
behind the same HTTP Basic authentication (`TTYD_PASSWORD`, empty username):

| Route | Role |
| --- | --- |
| `/` | **Dashboard** — bilingual first-run setup checklist (`GET /api/status`, 5 s TTL cache, `?refresh=1`), live Running Apps detector (`GET /api/apps`, 2 s TTL cache), and Workspace **Projects** (`GET /api/projects`) with one-click **Checkpoint** Save/Undo/Redo/Timeline controls and Smart ZIP export. |
| `/claude` | Persistent tmux Claude Code CLI session (`ttyd-mobile` on `127.0.0.1:7683`) with `POST /claude/upload` drag-and-drop, clipboard paste, and mobile upload to `/workspace/.uploads/`. |
| `/studio` | **Studio** — resizable desktop split-screen (`>= 900px`) pairing `/claude` beside a live **Preview route** viewport (`?port=` deep-link, path bar, Desktop/Mobile `390×844` toggle, Open Preview, Open Direct); two-tab switcher on narrow screens (`< 900px`). |
| `/files` | **Files route** — workspace-contained (`/workspace`) file browser, plain-text editor (<= 1 MiB) with masked `.env` editing (`0600` creation, `.gitignore` check/fix), upload/download, and streamed Smart Project ZIP export (<= 250 MiB, `.env*` excluded by default, opt-in `?include_env=1`). |
| `/shell` | Login shell (`ttyd-mobile` on `127.0.0.1:7682`) with `claudey`, `checkpoint`, and `undo` aliases and `POST /shell/upload`. |
| `/preview/<port>/` | **Preview route** — streaming HTTP and WebSocket proxy for detected in-container dev servers and sibling Compose web containers (strips router Basic Auth while preserving app `Bearer`/custom headers, negotiates WS subprotocols like `vite-hmr`, bounded `Referer` + `hg_preview_port` cookie fallback, plus direct `http://127.0.0.1:<port>` escape hatch). |
| `/database` | **Database route** — proxies pgAdmin 4 on `pgadmin:80` with `SCRIPT_NAME=/database` and `X-Script-Name: /database` (pgAdmin HTML left unmodified per ADR-0001). |

### SSH server

The image runs OpenSSH `sshd` on container port `22`. Compose publishes it on
loopback host port `2222` (`127.0.0.1:2222:22`), so host clients connect with
`ssh -p 2222 dev@127.0.0.1`; sibling containers on the `holyclauder` network use
`ssh dev@holyclauder` (port 22). `dev` is the only allowed user, and
`TTYD_PASSWORD` is also set as the `dev` account password for SSH.

## Mounts

The `holyclauder` service uses six core host bind mounts plus the `claude`
Docker named volume for agent state (on startup the entrypoint chowns only each
bind-mount root to `PUID:PGID`; it never recursively rewrites contents), the
same file mounts the host Docker daemon socket for Docker-out-of-Docker
container creation, the companion `postgres` service uses a Docker-managed
named volume so database files stay owned by the container's `postgres` user,
and `pgadmin` stores its configuration in its own named volume:

| Mapping | Contents and notes |
| --- | --- |
| `${HOLYCLAUDER_WORKSPACE:-./workspace}:/workspace` | Projects and code. The only place user files should live. |
| `${HOLYCLAUDER_AGENT_DIR:-claude}:/home/dev/.claude` | OAuth token (`claude-cli/claude-oauth-token`, mode `0600`), settings, conversation and project state. `claude` is a Docker named volume by default; a value containing `/` is treated as a host bind-mount path. Survives `down`/`up` and `--force-recreate`. |
| `${HOLYCLAUDER_TERMINAL_STATE:-./data/terminal}:/home/dev/.local/state` | Terminal and tmux state, kept separate so it can be deleted or backed up independently. |
| `${HOLYCLAUDER_GH_CONFIG_DIR:-./data/gh}:/home/dev/.config/gh` | GitHub CLI (`gh`) auth and config. Survives `down`/`up` and `--force-recreate`. |
| `${HOLYCLAUDER_GLAB_CONFIG_DIR:-./data/glab}:/home/dev/.config/glab-cli` | GitLab CLI (`glab`) auth and config. Survives `down`/`up` and `--force-recreate`. |
| `${HOLYCLAUDER_BDATA_CONFIG_DIR:-./data/bdata}:/home/dev/.config/brightdata-cli` | Bright Data CLI (`bdata`/`brightdata`) credentials (`credentials.json`, `scrapers.json`). Survives `down`/`up` and `--force-recreate`. |
| `${HOLYCLAUDER_GIT_CONFIG_DIR:-./data/git}:/home/dev/.config/git` | Host global Git config copied by the setup scripts as `config` (identity, aliases, and settings). Survives `down`/`up` and `--force-recreate`. |
| `${HOLYCLAUDER_DOCKER_SOCKET:-/var/run/docker.sock}:/var/run/docker.sock` | Host Docker daemon socket (Docker-out-of-Docker) so `docker`, `docker compose`, and `docker buildx` inside the container can create sibling containers on the host daemon. The entrypoint adds `dev` to the socket's GID group automatically (on Docker Desktop the socket is `root:root`, so `dev` is added to the container's root group instead). Grants host-root-equivalent control over the Docker daemon; remove this mapping with a local `compose.override.yml` if you do not want Docker socket access. |
| `claude:/home/dev/.claude` | Docker named volume for agent state (default; see `HOLYCLAUDER_AGENT_DIR`). |
| `postgres_data:/var/lib/postgresql` | Persistent PostgreSQL 19 data volume (`PGDATA=/var/lib/postgresql/19/docker`, per the official PostgreSQL 18+ Docker Hub layout). Survives `docker compose down`/`up` (removed only with `down -v`). |
| `pgadmin_data:/var/lib/pgadmin` | pgAdmin configuration, sessions, and the generated `servers.json`/`.pgpass`. Reset it to force a new pgAdmin login or drop UI-added servers. |
| `${HOLYCLAUDER_PGADMIN_ENTRYPOINT:-./scripts/pgadmin-entrypoint.sh}:/usr/local/bin/pgadmin-entrypoint.sh` | Wrapper entrypoint for the `pgadmin` service; regenerates the default connection and pgpass on every start. |

Optional ADC adds a read-only file mount, which is commented out in the Compose
files, for example `./secrets/gcp.json:/run/secrets/gcp.json:ro`.

## Fixed container settings

These are part of the shipped contract and are not environment-tunable through
`.env`:

| Setting | Value | Why |
| --- | --- | --- |
| `shm_size` (`holyclauder`) | `2g` | Keeps headless Chromium from crashing without `SYS_ADMIN` or a writable `/dev/shm` bind mount. |
| `shm_size` (`postgres`) | `256m` | Recommended by the official PostgreSQL Docker image docs to prevent shared-memory exhaustion during parallel queries. |
| `networks` | `holyclauder` and `holyclauder-preview` (`driver: bridge`) | `holyclauder` is shared by the **core stack** (`holyclauder`, `postgres`, `pgadmin`) for internal DNS (`postgres:5432`) while preserving network isolation and loopback-only publishing. `holyclauder-preview` is attached exclusively to `holyclauder` (never `postgres` or `pgadmin`, per ADR-0002) so the **Preview route** can lazily connect native-Linux loopback sibling Compose web containers without DNS collisions. Never use `network_mode: host`. |
| `depends_on` | `postgres` (`condition: service_healthy`) | Waits for `pg_isready -h 127.0.0.1` so `holyclauder` and `pgadmin` start after PostgreSQL finishes `initdb`. |
| `restart` | `unless-stopped` | Recovers after reboots and crashes while respecting an explicit stop. |
| `extra_hosts` | `host.docker.internal:host-gateway` | Lets the container reach host services on Linux; harmless elsewhere. |
| Container terminal port | `7681` | Fixed; only the host side is overridable. Serves `/`, `/studio`, `/files`, `/claude`, `/shell`, `/preview/<port>/`, and `/database` on the **terminal router**. |
| Inner ttyd-mobile ports | `7682`, `7683` | Loopback-only backends for `/shell` and `/claude`. |
| pgAdmin ports | none | Reachable only through the authenticated `/database` route; nothing is published to the host. |
| `SCRIPT_NAME` (`pgadmin`) | `/database` | pgAdmin generates URLs and its session cookie under the subpath; the router sets the matching `X-Script-Name` header and forwards the prefix unchanged. |
| pgAdmin healthcheck | `/database/misc/ping` | Gunicorn requires the `SCRIPT_NAME` prefix on every request. |
| Capabilities | none added | No `SYS_ADMIN`, no `SYS_PTRACE`, no `seccomp=unconfined`, no `cap_add`, no `security_opt`, no privileged mode. |

## Release verification variables

These affect `scripts/release-verify.sh` for local verification, not the running
stack or the publish workflow: `HOLYCLAUDER_FORCE_BUILD`, `HOLYCLAUDER_SKIP_BUILD`,
`HOLYCLAUDER_MAX_IMAGE_BYTES`, `HOLYCLAUDER_MAX_BUILD_SECONDS`,
`HOLYCLAUDER_ALLOW_OVER_BUDGET`, `HOLYCLAUDER_EVIDENCE_DIR`, and
`HOLYCLAUDER_CPU_MASK`. See the script header and
[runner-provisioning.md](runner-provisioning.md).
