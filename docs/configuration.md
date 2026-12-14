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
| `DISABLE_AUTOUPDATER` | `1` | Set by the Compose file; keeps the pinned Claude Code binary from self-updating at runtime. Leave it at `1` unless you deliberately want an unpinned CLI. |
| `CLAUDE_CONFIG_DIR` | `/home/dev/.claude` | Relocates `.claude.json` (and all Claude Code state) into the persisted config mount. Set by Compose. |
| `CLAUDE_CODE_PLUGIN_SEED_DIR` | `/usr/local/share/holyclauder/plugins` | Read-only seed of the baked plugin catalog. Set by Compose; see [Plugin seed](#plugin-seed). |
| `CLAUDE_CODE_PLUGIN_PREFER_HTTPS` | `1` | Set by Compose; forces HTTPS for any future marketplace clone/update because the container has no SSH key. |

### Terminal routing and images

| Variable | Default | Meaning / override |
| --- | --- | --- |
| `HOLYCLAUDER_TERMINAL_PORT` | `7681` | Host published port for the **terminal router** (`/` **Dashboard**, `/studio` **Studio**, `/files` **Files route**, `/claude`, `/shell`, `/preview/<port>/` **Preview route**, and `/database` **Database route**). The container side is fixed at `7681`. Published on `127.0.0.1` only. |
| `HOLYCLAUDER_SSH_PORT` | `2222` | Host published port for the OpenSSH server. The container side is fixed at `22`. Published on `127.0.0.1` only; change it when port `2222` is already taken or when running release verification with temporary ports. |
| `HOLYCLAUDER_WEB_PORT` | `8080` | Host and container port used by the active `HOLYCLAUDER_WEB_PORT` mapping. The app inside the container must listen on the same port. Loopback-bound like every other published port. |
| `HOLYCLAUDER_PUBLISHED_PORTS` | `3000,5173,5174,5175,4321,4322,4323,4173,4174,4175,8000,8001,8002` | Comma- or whitespace-separated list of published application ports. The thirteen dev-server ports are published by default, and an unset value (or one absent from `.env`) resolves to the same list. Change it only when you alter the Compose mappings (for example `13000:3000`) so the managed `/etc/claude-code/CLAUDE.md` rules use that preference order. Set it to an explicitly empty value (`HOLYCLAUDER_PUBLISHED_PORTS=`) to write no rule and remove a HolyClauder-managed one. |
| `HOLYCLAUDER_UPLOAD_TTL_DAYS` | `7` | Retention period (in days) for browser-uploaded files stored in `/workspace/.uploads/` via `/claude`, `/shell`, or the **Files route** (`/files`). Expired files are lazily pruned on upload requests. Set to `0` to disable automatic pruning. |
| `HOLYCLAUDER_IMAGE` | `registry2.zarimpun.com/ddmt/holyclauder:1.1.0` | Image tag Compose runs. Override to pin another published tag or an image built elsewhere. The setup scripts write this tag for a new `.env` and update an existing `.env` to it when it differs. |
| `HOLYCLAUDER_CONTAINER_NAME` | `holyclauder` | Container name. Override when running a second instance beside the normal stack. Compose also passes this value into the container environment so the **Preview route** and **Running Apps** detector identify their own container: the mountinfo/cgroup container ID is preferred, then this name, the hostname, and the default name. |

### Remote browser

The remote browser runs Chromium on an Xvfb display inside the `holyclauder`
container and streams it through noVNC. The **browser surface** is a dedicated
authenticated listener on the **terminal router** (not a `/browser` path), so
noVNC is proxied at the origin root. x11vnc, noVNC/websockify, and Chromium's
DevTools endpoint bind `127.0.0.1` inside the container and are never published.

**Browser modes.** `HOLYCLAUDER_BROWSER_MODE` selects how apps are opened:

- `remote` (default): the in-container Chromium/Xvfb stack described above,
  streamed through noVNC on the **browser surface**.
- `local`: use the browser on the machine running Docker. No Xvfb, Chromium,
  x11vnc, websockify, or **app picker** starts; the **Dashboard** and **Studio**
  open apps at their loopback direct URL (`http://127.0.0.1:<published port>`),
  and the **browser surface** returns a `503` explaining local mode. This is a
  same-machine mode: the viewer's browser and Docker must run on the same
  machine. Use `remote` for LAN clients, tunnels, and other machines, otherwise
  loopback points at the viewer's own machine.
- `off`: no browser affordances (the legacy disabled state).

The mode wins when both `HOLYCLAUDER_BROWSER_MODE` and the legacy
`HOLYCLAUDER_BROWSER_ENABLED` are set. When the mode is unset or empty, the
legacy value decides: false-like values (`0`, `false`, `no`, `off`) select
`off`, and true-like or unset values select `remote`. An unrecognized non-empty
mode falls back to that legacy resolution and is logged.

Use `local` for Docker Desktop on Windows and macOS, where the host browser can
reach published `127.0.0.1` ports directly, and `remote` for servers, headless
Linux, LAN clients, and tunnels. Apps on unpublished container ports remain
reachable through the **Preview route** in either mode.

| Variable | Default | Meaning / override |
| --- | --- | --- |
| `HOLYCLAUDER_BROWSER_MODE` | `remote` (unset) | Selects `remote` (the in-container **remote browser** stack), `local` (use the browser on the machine running Docker; no Xvfb, Chromium, x11vnc, websockify, or **app picker**), or `off` (no browser affordances). Unset or empty falls back to the legacy `HOLYCLAUDER_BROWSER_ENABLED` alias; when both are set, the mode wins. |
| `HOLYCLAUDER_BROWSER_ENABLED` | `1` | Legacy alias for `HOLYCLAUDER_BROWSER_MODE`. Enables the in-container Chromium/noVNC stack. `0` starts no Xvfb, Chromium, x11vnc, or websockify; the browser surface returns a clear 503 explaining how to enable it. Prefer `HOLYCLAUDER_BROWSER_MODE`. |
| `HOLYCLAUDER_BROWSER_PORT` | `27683` | Loopback host port for the authenticated **browser surface**. Open `http://127.0.0.1:27683/` and use the same `TTYD_PASSWORD` Basic auth. |
| `HOLYCLAUDER_BROWSER_CONTAINER_PORT` | `7684` | Container-side terminal-router listener mapped from `HOLYCLAUDER_BROWSER_PORT`. |
| `HOLYCLAUDER_BROWSER_PICKER_PORT` | `7685` | Loopback-only in-container port for Chromium's start-page **app picker**. It lists running apps at their native origins (in-container `localhost`, sibling service DNS/bridge address, or `host.docker.internal` for host apps) and includes an address bar for arbitrary URLs. Never published; only the in-container browser reaches it. |
| `HOLYCLAUDER_BROWSER_PROFILE_DIR` | `./data/browser` | Host bind mount for the persistent Chromium profile (cookies, local storage, history). Keep it private (`0700`); the image bakes no profile state. |
| `HOLYCLAUDER_BROWSER_RESOLUTION` | `1440x900x24` | Fixed initial Xvfb screen geometry. |
| `HOLYCLAUDER_BROWSER_DISPLAY` | `:99` | X11 display used by Xvfb, openbox, Chromium, and x11vnc. |
| `HOLYCLAUDER_BROWSER_DOWNLOAD_DIR` | `/workspace/.downloads` | Container download directory, inside the workspace mount. Chromium's profile preferences are seeded to use it, and the **Files route** lists it (Show Hidden, or the `.downloads` shortcut) so downloads can be retrieved. |
| `HOLYCLAUDER_BROWSER_VNC_PORT` | `5900` | Loopback-only x11vnc port. Never publish it. |
| `HOLYCLAUDER_BROWSER_NOVNC_PORT` | `6080` | Loopback-only websockify/noVNC port. Never publish it. |
| `HOLYCLAUDER_BROWSER_CDP_PORT` | `9222` | Loopback-only Chromium DevTools (CDP) endpoint used by tests and tooling. Never publish it. |

Basic auth is not encryption: the noVNC page and its `/websockify` WebSocket
carry `TTYD_PASSWORD` base64-encoded only. Keep the surface on `127.0.0.1`, or
terminate TLS in front of it (and keep authentication) before widening the
binding.

#### Input, clipboard, scaling, and mobile

The surface root serves a small redirect stub that auto-forwards to noVNC's
`vnc.html` with these query parameters (they take precedence over any
previously saved noVNC UI settings):

- `autoconnect=1` joins the stream as soon as the page loads.
- `resize=scale` scales the fixed Xvfb framebuffer to the client viewport so
  Chromium's toolbar and page chrome are never cropped. This is client-side
  scaling only: `HOLYCLAUDER_BROWSER_RESOLUTION` is not changed and the remote
  display is never resized.
- `reconnect=1` and `reconnect_delay=1000` rejoin after a dropped stream.
- `show_dot=1` keeps the pointer visible when the remote cursor is hidden.
- `path=websockify` is resolved by noVNC against `window.location` into an
  absolute same-origin `ws://`/`wss://` URL, so the authenticated
  browser-surface proxy carries the VNC stream.

Keyboard, mouse, and touch input are handled by noVNC's own `vnc.html`: it
carries the responsive `width=device-width` viewport and ships the mobile
keyboard and gesture-to-mouse mapping. The origin-root stub is only a redirect;
its viewport meta and safe-area padding make the brief fallback message
readable but do not affect the client page. Chromium runs as a normal window
(no kiosk or app mode), so its picker, address bar, and toolbar remain
available. The display stays fixed, so a ~390px phone renders the 1440x900
framebuffer at roughly 27% and small text can be hard to read; noVNC sets
`user-scalable=no`, disabling pinch-zoom. Use the remote Chromium's own page
zoom, a larger display, or a desktop VNC client (over an SSH tunnel, since the
VNC port is loopback-only) for tiny text.

Clipboard synchronization is text only and runs over the existing loopback-only
VNC stream: x11vnc watches and sets the X `CLIPBOARD` selection in both
directions (`-seldir send,recv`, enabled by default), and noVNC exposes it
through the **Clipboard** panel. noVNC's automatic async-clipboard integration
requires a secure context (HTTPS, or `localhost`/`127.0.0.1`); over plain HTTP
at a LAN address, paste into the manual Clipboard panel instead. Binary
clipboard data is not synchronized.

Limitations: fixed virtual resolution (scaled, not resized), text-only
clipboard, and no drag-and-drop file transfer. Move files with the **Files
route** (`/files`) or the app's own upload UI.

#### Profile persistence and downloads

The Chromium profile is a host bind mount at
`${HOLYCLAUDER_BROWSER_PROFILE_DIR:-./data/browser}` (mode `0700`), so logins,
cookies, local storage, history, and sessions survive `docker compose down` /
`up` and `--force-recreate`. The entrypoint owns only the mount root: it
creates and chowns that directory (never its contents), then the browser stack
runs Chromium as `dev`. No profile, cookie, or session state is baked into the
image (`.dockerignore` excludes `data/` and `workspace/`).

The profile is sensitive: cookies and stored logins are credentials. Keep the
host directory private (`0700`) and do not copy it into images, commits, or
backups you do not trust. To discard every login and start clean, stop the
stack, remove the profile directory, and start it again:

```bash
docker compose down
rm -rf ./data/browser          # or your HOLYCLAUDER_BROWSER_PROFILE_DIR
docker compose up -d
```

On start the entrypoint recreates the empty profile root and the browser stack
seeds fresh Chromium download preferences.

Downloads are written to `/workspace/.downloads` (override with
`HOLYCLAUDER_BROWSER_DOWNLOAD_DIR`). That path is inside the workspace bind
mount, so it persists and the **Files route** can list and download the files.
Open `/files`, turn on **Show Hidden**, or use the `.downloads` shortcut; the
directory is hidden from **Dashboard** project discovery like `.uploads`.

### Bind-mount roots

| Variable | Default | Meaning / override |
| --- | --- | --- |
| `HOLYCLAUDER_WORKSPACE` | `./workspace` | Host directory mounted at `/workspace`; your projects and the container working directory. Absolute or relative. |
| `HOLYCLAUDER_CLAUDE_DIR` | `./data/claude` | Host directory mounted at `/home/dev/.claude`; Claude Code settings (token, `0600`), credentials, plugins, trust, transcripts, and `.claude.json`. `CLAUDE_CONFIG_DIR` points here. Keep it private (`0700`). |
| `HOLYCLAUDER_TERMINAL_STATE` | `./data/terminal` | Host directory mounted at `/home/dev/.local/state`; terminal/tmux state kept separate from agent state. |
| `HOLYCLAUDER_GH_CONFIG_DIR` | `./data/gh` | Host directory mounted at `/home/dev/.config/gh`; persisted GitHub CLI (`gh`) auth and config. Treat as a credential store (`chmod 700`). |
| `HOLYCLAUDER_GLAB_CONFIG_DIR` | `./data/glab` | Host directory mounted at `/home/dev/.config/glab-cli`; persisted GitLab CLI (`glab`) auth and config. Treat as a credential store (`chmod 700`). |
| `HOLYCLAUDER_BDATA_CONFIG_DIR` | `./data/bdata` | Host directory mounted at `/home/dev/.config/brightdata-cli`; persisted Bright Data CLI (`bdata`/`brightdata`) credentials and scraper config. Treat as a credential store (`chmod 700`). |
| `HOLYCLAUDER_GIT_CONFIG_DIR` | `./data/git` | Host directory mounted at `/home/dev/.config/git`; the setup scripts copy the host's global Git config here as `config`. |
| `HOLYCLAUDER_DOCKER_SOCKET` | `/var/run/docker.sock` | Host Docker daemon socket mounted into `/var/run/docker.sock` by `docker-compose.yml`. Override for rootless Docker or a custom socket path. Mounting the socket grants host-root-equivalent control over the daemon; remove the mapping with a local `compose.override.yml` if you do not want it. |
| `HOLYCLAUDER_WORKSPACE_HOST_PATH` | (auto-detected) | Absolute host source of the directory mounted at `/workspace`. Leave empty to inspect this container through the Docker socket and read the `Source` of the mount whose `Destination` is `/workspace`. Running Apps includes a sibling Docker Compose container only when its recorded project directory maps at or below this host source; projects outside the mount and plain `docker run` containers are hidden. This is the host source, not the in-container workspace path (always `/workspace`). Set it explicitly when symlinks or a remote daemon make auto-detection disagree with the recorded Compose paths. |

**Workspace-scoped Running Apps.** The **Dashboard** (`/api/apps`), **Studio**
selector, **Preview route**, and **Remote browser** app picker share one
detection result: in-container dev servers plus sibling Docker Compose web
containers whose `com.docker.compose.project.working_dir` (falling back to the
directory of the first `com.docker.compose.project.config_files` entry; the
legacy `com.docker.compose.config_files` is also accepted) maps inside the
`/workspace` bind mount. The recorded directory is normalized (`.`/`..` and
duplicate separators collapse; POSIX paths compare case-sensitively, Windows
drive paths case-insensitively with `\` unified to `/`), the host source is
stripped, and the remainder is re-prefixed with `/workspace`. A container whose
path does not map, or that has no Compose labels, is hidden rather than guessed,
so it is not previewable and does not appear in any surface. In-container apps
are unaffected, and a missing Docker socket or a failed self-inspection leaves
them listed with the sibling portion empty. UNC host paths
(`\\server\share\...`) are not recognized as absolute: they are treated as
unmatched, so a Compose project recorded on a UNC share is hidden unless
`HOLYCLAUDER_WORKSPACE_HOST_PATH` is set to a form the mapper can compare.

On Linux, the host credential roots (`data/gh`, `data/glab`, `data/bdata`) are
set to `chmod 700`; `data/claude` is also kept private. On Windows,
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
| `HOLYCLAUDER_PGADMIN_IMAGE` | `dpage/pgadmin4:9.19.0` | Official pgAdmin 4 image; override to change the pinned tag. 9.19.0 predates PostgreSQL 19 support: browsing and the query tool work, but Backup/Restore does not against PG19. |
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

### Global operating rules

The image bakes four managed operating rules into `/etc/claude-code/CLAUDE.md`
(mode `0644`, marker `<!-- managed-by: holyclauder -->`): prefer the companion
PostgreSQL, run dev servers on the `HOLYCLAUDER_PUBLISHED_PORTS` ports, deploy
every app with Docker Compose and `run.sh`/`run.ps1`, and save checkpoints with
`hc-checkpoint`. A project `CLAUDE.md` takes precedence over the managed file.
There is no runtime rule or skill seeder and no `~/.claude/config/rules` state;
the file is part of the image and changes only when the image is rebuilt.

### Authentication and token contract

The setup scripts own the token flow. They render the supplied settings template
into `${HOLYCLAUDER_CLAUDE_DIR}/settings.json` with the token in
`env.ANTHROPIC_AUTH_TOKEN`:

- **Input.** `HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN` in the setup process, otherwise a
  hidden prompt. A piped `curl ... | bash` reads the prompt from `/dev/tty`.
- **Validation.** Non-empty, not `[PLACEHOLDER]`, at least 8 characters, and no
  whitespace. A non-interactive run with no usable token fails.
- **Modes.** The config directory is `0700`; `settings.json` is `0600`.
- **Preserve on re-run.** An existing file with a usable token is preserved.
  Invalid JSON or a placeholder/empty token fails with instructions.
- **Reset.** `--reset-key` (Bash) or `-ResetKey` (PowerShell), or
  `HOLYCLAUDER_SETUP_RESET_KEY=1`, re-prompts and replaces the token.
- **Never in** `.env`, argv, logs, setup stdout, Git, or the image. The
  repository template ships `[PLACEHOLDER]`; the image's settings seed carries no
  token.
- **Readiness only.** The Dashboard checks that a credential is configured; it
  does not spend a model request. `claude auth status --json` in `/shell` is the
  equivalent probe.

The Bash renderer requires `jq`; the PowerShell renderer uses PowerShell's own
JSON support. An interactive Anthropic account login (`claude auth login`) is an
alternative path and stores its credentials in the same persisted config
directory. Never reuse the credential in another client.

### Setup-only variables

These are read by `scripts/setup.sh` / `scripts/setup.ps1` and are not Compose
settings. Do not put the token in `.env`.

| Variable | Flag | Meaning |
| --- | --- | --- |
| `HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN` | — | Anthropic-compatible API token supplied to the renderer; when unset, setup prompts hidden. |
| `HOLYCLAUDER_SETUP_RESET_KEY` | `--reset-key` / `-ResetKey` | `1` re-prompts and replaces an existing token. |
| `HOLYCLAUDER_SETUP_ALLOW_ROOT` | — | `1` permits running setup as root (unsupported; root-owned bind mounts are not recommended). |
| `HOLYCLAUDER_SETUP_SOURCE_URL` | — | Windows only: URL used when a piped run relaunches itself elevated. |

### Plugin seed

The image bakes the 29-plugin catalog from three pinned, image-local
marketplaces: the official marketplace (commit `4f1a475`), utarn-skills (`1.8.4`,
commit `5d4b54a`), and firebase (`1.1.0`, commit `c95b901`). Thirteen plugins are
enabled; sixteen are installed but disabled. `CLAUDE_CODE_PLUGIN_SEED_DIR` points
at the read-only plugin root, `/usr/local/share/holyclauder/plugins`.

On first start the entrypoint copies missing plugin files into
`/home/dev/.claude/plugins` and merges `installed_plugins.json` and
`known_marketplaces.json`. It preserves user-installed plugins and user edits,
and re-seeds only when the baked manifest hash changes. The catalog itself loads
offline; the MCP-backed `firebase`, `playwright`, and `github` plugins can still
need network access on first use (see the README). Plugins and language servers
are enabled through `settings.json`, not flat skill staging.

## Published ports

The terminal, the authenticated browser surface, the thirteen dev-server ports,
the web port, SSH, and the Postgres host port are published by default. Every
mapping binds `127.0.0.1`; widen one only behind TLS and authentication.

| Mapping | Purpose |
| --- | --- |
| `127.0.0.1:${HOLYCLAUDER_TERMINAL_PORT:-7681}:7681` | Authenticated **terminal router**. Serves the **Dashboard** (`/`), **Studio** (`/studio`), **Files route** (`/files`), `/claude`, `/shell`, **Preview route** (`/preview/<port>/`), and **Database route** (`/database`). |
| `127.0.0.1:${HOLYCLAUDER_BROWSER_PORT:-27683}:${HOLYCLAUDER_BROWSER_CONTAINER_PORT:-7684}` | Authenticated **browser surface** — the **Remote browser** (noVNC at the origin root), with the same `TTYD_PASSWORD` Basic auth. The VNC (`5900`), noVNC (`6080`), and CDP (`9222`) ports are never published. |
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
| `127.0.0.1:${HOLYCLAUDER_SSH_PORT:-2222}:22` | Active default: SSH, host port `2222` (overridable) to container port `22`. |
| `127.0.0.1:${HOLYCLAUDER_POSTGRES_PORT:-5432}:5432` | Active default on `postgres`: loopback-only host access from GUI clients. Inside the bridge network, applications use `postgres:5432`. |

The dev-server mappings and the web and Postgres host ports are active by
default, so a server started in the container on one of those ports is
immediately reachable from the host on the same port.
`HOLYCLAUDER_PUBLISHED_PORTS` defaults to the same thirteen dev ports and only
needs changing if you alter the mappings.

The two inner ttyd-mobile instances listen on container-loopback `7682` (shell)
and `7683` (`claude`). They are never published to the host; the published
router-owned surfaces are the **terminal router** on `7681` and the
authenticated **browser surface** on `7684` (host `27683`). The mobile-friendly
frontend is served on `/shell` and `/claude`, so a phone can use them with the
on-screen keyboard and touch selection.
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
| `/` | **Dashboard** — tri-lingual (`EN / ไทย / 中文`) first-run setup checklist (`GET /api/status`, 5 s TTL cache, `?refresh=1`), live Running Apps detector (`GET /api/apps`, 2 s TTL cache), and Workspace **Projects** (`GET /api/projects`) with one-click **Checkpoint** Save/Undo/Redo/Timeline controls and Smart ZIP export. |
| `/claude` | Persistent tmux Claude Code CLI session (`ttyd-mobile` on `127.0.0.1:7683`) with `POST /claude/upload` drag-and-drop, clipboard paste, and mobile upload to `/workspace/.uploads/`. Without an argument it attaches the `claude` session at `/workspace`; `?arg=/workspace/<project>` starts or resumes a deterministic `claude-<hash>` session in that directory. |
| `/studio` | **Studio** — resizable desktop split-screen (`>= 900px`) pairing `/claude` beside a live **Preview route** viewport (`?port=` deep-link, path bar, Desktop/Mobile `390×844` toggle, Open Preview, Open Direct); two-tab switcher on narrow screens (`< 900px`). Opening `?port=<workspace app>` starts the Agent pane in that app's Compose project directory; absent, invalid, reserved, unknown, and filtered ports keep the default `claude` session at `/workspace`, and the Agent directory is fixed for the page load. |
| `/files` | **Files route** — workspace-contained (`/workspace`) file browser, plain-text editor (<= 1 MiB) with masked `.env` editing (`0600` creation, `.gitignore` check/fix), upload/download, and streamed Smart Project ZIP export (<= 250 MiB, `.env*` excluded by default, opt-in `?include_env=1`). |
| `/shell` | Login shell (`ttyd-mobile` on `127.0.0.1:7682`) with `claudey`, `checkpoint`, and `undo` aliases and `POST /shell/upload`. |
| `/preview/<port>/` | **Preview route** — streaming HTTP and WebSocket proxy for detected in-container dev servers and sibling Compose web containers (strips router Basic Auth while preserving app `Bearer`/custom headers, negotiates WS subprotocols like `vite-hmr`, bounded `Referer` + `hg_preview_port` cookie fallback, plus direct `http://127.0.0.1:<port>` escape hatch). |
| `/database` | **Database route** — proxies pgAdmin 4 on `pgadmin:80` with `SCRIPT_NAME=/database` and `X-Script-Name: /database` (pgAdmin HTML left unmodified per ADR-0001). |

#### Per-project Claude sessions

The Claude ttyd enables ttyd-mobile URL arguments (`-a`), so `/claude/?arg=<dir>`
passes `<dir>` to `/usr/local/bin/holyclauder-claude`, the launcher that replaces
the previous inline `tmux new` command. The launcher reads only the first
argument, requires it to be absolute, existing, and a directory, resolves it with
`realpath`, and requires the result to be `/workspace` or a descendant.
Traversal, symlink escapes, nonexistent paths, regular files, and non-absolute
values are rejected with a notice and fall back to `/workspace`. The `arg=`
value is deliberately embedded raw rather than percent-encoded: ttyd passes it
through without URL-decoding, so encoded forms such as `%20`, `%26`, and `%2B`
would arrive literally, fail the directory check, and fall back safely; a
literal `+` must also stay literal because `%2B` is not decoded. (The router's
aiohttp/yarl proxy does normalize `%2F` back to `/` before ttyd, but that is
incidental and not relied on.) Use project directory names without spaces or
other unsafe characters. ttyd copies the URL argument into a 256-byte buffer
(`protocol.c`), leaving roughly 251 bytes for the value; a longer path does not
reach the launcher intact and falls back safely to `/workspace`. Session names
are deterministic: `claude` for
`/workspace`, otherwise `claude-<hash>` (the first 12 hex digits of the resolved
directory's SHA-256). `/claude` without arguments is unchanged. The shell ttyd
does not enable URL arguments, and authentication, loopback binding,
cross-origin rejection, and the client cap are unchanged.

Studio resolves its Agent directory the same way. A `/studio?port=<port>` request
parses the port strictly, ignores invalid and reserved ports, looks the app up
through the filtered Running Apps inventory, and renders the Agent iframe as
`/claude/?arg=<agent_cwd>` for the detected app. The path is embedded raw for
the same reason: ttyd does not decode URL arguments, and encoded forms such as
`%20`, `%26`, and `%2B` are preserved and fail. Directories whose names contain
unsafe characters (for example spaces or URL/HTML structural characters such as
`%`, `&`, `#`, `?`, quotes, or non-ASCII) fall back to the default `/claude/`
session, as do absent, malformed, reserved, unknown, filtered, and failed-lookup
ports. The
Agent directory is fixed when the page is rendered; changing the preview
selector does not re-point it. Two project sessions can run concurrently;
`tests/claude_concurrent_sessions_smoke.sh` exercises concurrent starts and
reloads against the shared credential state (see
[claude-auth.md](claude-auth.md#concurrent-session-note)).

The **browser surface** is the one router-owned route that does not live under
`/` on port 7681. It has its own authenticated listener so noVNC is proxied at
the origin root without subpath rewriting: open
`http://127.0.0.1:${HOLYCLAUDER_BROWSER_PORT:-27683}/` (same `TTYD_PASSWORD`,
empty username). The root page auto-connects to the live Chromium display.
Unauthenticated HTTP and WebSocket requests return `401`; an
authenticated request receives the noVNC page, and `/websockify` carries the
streaming VNC connection. The **Remote browser** loads apps at their native
origins (`http://localhost:<port>/`, `http://host.docker.internal:<port>/`, or
a sibling bridge address), so root-absolute URLs, redirects, cookies, dynamic
imports, and WebSockets behave without a path prefix. The existing **Preview
route** remains the inline `/preview/<port>/` surface.

### SSH server

The image runs OpenSSH `sshd` on container port `22`. Compose publishes it on
loopback host port `2222` (`127.0.0.1:2222:22`), so host clients connect with
`ssh -p 2222 dev@127.0.0.1`; sibling containers on the `holyclauder` network use
`ssh dev@holyclauder` (port 22). `dev` is the only allowed user, and
`TTYD_PASSWORD` is also set as the `dev` account password for SSH.

## Mounts

The `holyclauder` service uses host bind mounts for the workspace, Claude Code
config, terminal state, CLI credentials, Git config, and the Docker socket (on
startup the entrypoint chowns only each bind-mount root to `PUID:PGID`; it never
recursively rewrites contents). The companion `postgres` service uses a
Docker-managed named volume so database files stay owned by the container's
`postgres` user, and `pgadmin` stores its configuration in its own named volume:

| Mapping | Contents and notes |
| --- | --- |
| `${HOLYCLAUDER_WORKSPACE:-./workspace}:/workspace` | Projects and code. The only place user files should live. |
| `${HOLYCLAUDER_CLAUDE_DIR:-./data/claude}:/home/dev/.claude` | The whole Claude config directory (`0700` on the host): `settings.json` (token, mode `0600`), credentials, plugins, trust, transcripts, and `.claude.json` (`CLAUDE_CONFIG_DIR`). The baked plugin catalog is seeded from `/usr/local/share/holyclauder/plugins` on first start and merged into the existing plugin registry. Survives `down`/`up` and `--force-recreate`. |
| `${HOLYCLAUDER_TERMINAL_STATE:-./data/terminal}:/home/dev/.local/state` | Terminal and tmux state, kept separate so it can be deleted or backed up independently. |
| `${HOLYCLAUDER_GH_CONFIG_DIR:-./data/gh}:/home/dev/.config/gh` | GitHub CLI (`gh`) auth and config. Survives `down`/`up` and `--force-recreate`. |
| `${HOLYCLAUDER_GLAB_CONFIG_DIR:-./data/glab}:/home/dev/.config/glab-cli` | GitLab CLI (`glab`) auth and config. Survives `down`/`up` and `--force-recreate`. |
| `${HOLYCLAUDER_BDATA_CONFIG_DIR:-./data/bdata}:/home/dev/.config/brightdata-cli` | Bright Data CLI (`bdata`/`brightdata`) credentials (`credentials.json`, `scrapers.json`). Survives `down`/`up` and `--force-recreate`. |
| `${HOLYCLAUDER_GIT_CONFIG_DIR:-./data/git}:/home/dev/.config/git` | Host global Git config copied by the setup scripts as `config` (identity, aliases, and settings). Survives `down`/`up` and `--force-recreate`. |
| `${HOLYCLAUDER_DOCKER_SOCKET:-/var/run/docker.sock}:/var/run/docker.sock` | Host Docker daemon socket (Docker-out-of-Docker) so `docker`, `docker compose`, and `docker buildx` inside the container can create sibling containers on the host daemon. The entrypoint adds `dev` to the socket's GID group automatically (on Docker Desktop the socket is `root:root`, so `dev` is added to the container's root group instead). Grants host-root-equivalent control over the Docker daemon; remove this mapping with a local `compose.override.yml` if you do not want Docker socket access. |
| `${HOLYCLAUDER_BROWSER_PROFILE_DIR:-./data/browser}:/home/dev/.config/holyclauder/browser` | Persistent Chromium profile for the **Remote browser** (cookies, local storage, history, sessions, and download preferences). Survives `down`/`up` and `--force-recreate`; clear it to reset the browser. The image bakes no profile or credential state. Keep the host directory private (`0700`). Browser downloads land in the workspace at `/workspace/.downloads`, not here. |
| `postgres_data:/var/lib/postgresql` | Persistent PostgreSQL 19 data volume (`PGDATA=/var/lib/postgresql/19/docker`, per the official PostgreSQL 18+ Docker Hub layout). Survives `docker compose down`/`up` (removed only with `down -v`). |
| `pgadmin_data:/var/lib/pgadmin` | pgAdmin configuration, sessions, and the generated `servers.json`/`.pgpass`. Reset it to force a new pgAdmin login or drop UI-added servers. |
| `${HOLYCLAUDER_PGADMIN_ENTRYPOINT:-./scripts/pgadmin-entrypoint.sh}:/usr/local/bin/pgadmin-entrypoint.sh` | Wrapper entrypoint for the `pgadmin` service; regenerates the default connection and pgpass on every start. |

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
| Browser stack ports | VNC `5900`, noVNC `6080`, CDP `9222` | x11vnc, websockify/noVNC, and Chromium DevTools bind `127.0.0.1` inside the container and are never published. Only the authenticated browser surface (container `7684`) is mapped to the host. |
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
