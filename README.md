# HolyClauder

**Run it in one line.** The setup script clones the repository, writes a `.env`
with the default terminal password (`mdmt`) and a generated PostgreSQL password,
creates the bind-mount directories, copies your Git identity, prompts (hidden)
for your Anthropic-compatible API token and renders `data/claude/settings.json`
at `0600`, pulls the published image (reusing an already-present local image,
then falling back to a local build), and starts the stack. It prints the
terminal URL and password when it finishes.

Linux and macOS:

```bash
curl -fsSL https://raw.githubusercontent.com/utarn/holyclauder/main/scripts/setup.sh | bash
```

Windows (PowerShell):

```powershell
irm https://raw.githubusercontent.com/utarn/holyclauder/main/scripts/setup.ps1 | iex
```

On Windows, the script asks for UAC once and then installs Git for Windows,
Docker Desktop (all users; Docker VMM on a fresh install), and VS Code (all
users) only when they are missing. Set `HOLYCLAUDER_SETUP_PREREQS=0` or pass
`-SkipPrereqs` to manage those tools yourself.

Prerequisites for the Bash script are Docker Engine or Docker Desktop with
Compose v2, `git`, and `jq`. The PowerShell script uses PowerShell's own JSON
support and needs no `jq`.

The setup scripts configure a missing Git identity first (prompting only when
it is missing, and copying your global Git config into `./data/git` for the
container), then render the Claude settings with your API token. The token is
read from `HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN` when set; otherwise the renderer
prompts (hidden) from the terminal, including when setup itself arrived through
the piped one-liner (it reads `/dev/tty` when stdin is at EOF). An existing valid
settings file is preserved on a re-run; pass `--reset-key` (or `-ResetKey`) to
replace the token deliberately. Pressing Enter at either Git prompt accepts the
defaults: `HolyClauder User` and `holyclauder@localhost`.

Prefer the manual path, or need the annotated Compose file? Use the
[manual quick start](#manual-quick-start).

HolyClauder is a **Claude Code-first coding container**: a standalone, amd64 Linux
image that vendors the pinned Claude Code CLI (`claude`), an authenticated browser
**terminal router**, and a broad language/compiler toolchain. It runs on any
Docker host as a compact **core stack** (`holyclauder`, companion `postgres`, and
internal `pgadmin`), keeps your workspace and Claude Code credentials persisted
across restarts, and exposes one authenticated terminal entry point on port
`7681` plus an authenticated **browser surface** for the optional **Remote
browser** on port `27683`.

- `claude` is installed at image build time with Anthropic's native `install.sh`,
  which verifies Anthropic's signed manifest and downloads the Linux x64 artifact
  with SHA-256 verification; runtime auto-update is disabled. The resolved version
  and binary SHA-256 are recorded in the image.
- One authenticated **terminal router** on port `7681` serves the **Dashboard**
  at `/`, **Studio** at `/studio`, the **Files route** at `/files`, the
  **Preview route** at `/preview/<port>/`, the **Database route** at `/database`,
  and two directly bookmarkable browser terminals: `/shell` (a login shell) and
  `/claude` (the Claude Code TUI in a persistent tmux session, started with
  `--dangerously-skip-permissions` so tool requests are auto-approved).
- An optional **Remote browser** runs Chromium on an Xvfb display inside the
  container and streams it through noVNC over an authenticated **browser
  surface** (`http://127.0.0.1:27683/`, same `TTYD_PASSWORD`). It loads apps at
  their native origins, so root-absolute URLs, redirects, cookies, dynamic
  imports, and WebSockets behave without a `/preview` prefix. VNC, noVNC, and
  Chromium's DevTools endpoint stay loopback-only inside the container.
- A compact `40px` **Mission Control Strip** spans `/`, `/claude`, `/studio`,
  `/files`, and `/shell` (with `Database` opening `/database` in a new tab),
  sharing a persisted `EN / ไทย / 中文` language selector and a
  `System / Light / Dark` theme selector across all router UI chrome. On
  `/claude` and `/shell`, the bundled `ttyd-mobile` fork adds an on-screen keyboard,
  touch selection, and WebApp-friendly layout for phones while keeping the
  desktop UI; `📎 Upload`, `⌨`, the language selector, and the theme selector live
  in the top bar and remember keyboard visibility, Thai/English Kedmanee layout,
  and the interface language per browser.
- The image is `linux/amd64` only. Native on Linux x86_64; emulated or virtualized
  elsewhere (see the [platform matrix](#platform-support-matrix)).

## Manual quick start

Prerequisites: Docker Engine or Docker Desktop with Compose v2, `git`, `jq` if
you use the Bash settings renderer, network reach to
`registry2.zarimpun.com` for the publicly pullable `ddmt/debian-dev` base image
(no credentials required), and enough disk for the image plus your workspace.

```bash
# 1. Get the repository and enter it (Compose uses relative paths from here).
git clone git@github.com:utarn/holyclauder.git
cd holyclauder

# 2. Create your local configuration.
cp .env.example .env

# 3. Optional but recommended: replace the default terminal password (`mdmt`)
#    on the TTYD_PASSWORD line in .env with a long random value.
openssl rand -base64 24

# 4. Create the host bind-mount roots (Docker can create them, but this keeps
#    ownership predictable and lets you lock down credential directories).
mkdir -p workspace data/claude data/terminal data/gh data/glab data/bdata data/git
chmod 700 data/claude data/gh data/glab data/bdata

# 5. Render the Claude settings with your API token (requires jq). Omit the
#    variable to be prompted with hidden input. Skip this step if you prefer
#    an interactive account login later with `claude auth login` in /shell.
HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN='<your-token>' \
  ./scripts/render-claude-settings.sh --dir ./data/claude

# 6. Build and start.
docker compose up -d --build

# 7. Open the Dashboard and log in with an empty username and the
#    TTYD_PASSWORD you configured (the Compose default is `mdmt`).
xdg-open http://127.0.0.1:7681   # or open the URL in any browser
```

On Windows, run the same commands in PowerShell (the image is still Linux; Docker
Desktop provides the Linux VM). `xdg-open` is optional — open
`http://127.0.0.1:7681` yourself. Use `setup.ps1` for the settings renderer on
Windows; `render-claude-settings.sh` needs a POSIX shell and `jq`.

The first build compiles nothing locally. It pulls the Debian build layer as the
pinned `registry2.zarimpun.com/ddmt/debian-dev:12.15` base image (apt build
dependencies and compiled tmux 3.8) and downloads and checksum-verifies the
pinned toolchains, so it takes a while. Ordinary application builds no longer
compile tmux. Later starts reuse the image.

Builds use BuildKit cache mounts for the checksum-verified downloads
(`scripts/download.sh`), npm, pip, and apt archives, and fetch the pinned
archives in parallel (four at a time by default; set
`HOLYCLAUDER_DOWNLOAD_JOBS` as a build arg to change it). Rebuilding after a
Dockerfile or script change reuses those cached files instead of downloading
them again. The cache lives in the local builder cache; `docker builder prune`
clears it and `--no-cache` forces a from-scratch build.

### Setup script options

Both scripts accept the same settings as environment variables, which is how
you pass options through the one-liners (`irm | iex` cannot forward arguments).
Bash also accepts the equivalent flags.

| Variable | Flag | Default | Meaning |
| --- | --- | --- | --- |
| `HOLYCLAUDER_SETUP_DIR` | `--dir` | `./holyclauder` | Directory to clone into when not already in a checkout. |
| `HOLYCLAUDER_SETUP_REF` | `--ref` | `main` | Branch or tag to clone. |
| `HOLYCLAUDER_SETUP_START` | `--no-start` | `1` | Set to `0` to configure only and start nothing. |
| `HOLYCLAUDER_SETUP_BUILD` | `--build` | `0` | Set to `1` to skip the pull and build locally. |
| `HOLYCLAUDER_SETUP_COMPOSE` | `--full` | `quick` | Deprecated: `docker-compose.yml` is the only Compose file; `full` prints a warning and proceeds. |
| `HOLYCLAUDER_SETUP_PREREQS` | `-SkipPrereqs` (PowerShell) | `1` | Set to `0` to skip installing Git, Docker Desktop, and VS Code on Windows. |
| `HOLYCLAUDER_SETUP_GIT` | `--skip-git-config` / `-SkipGitConfig` | `1` | Set to `0` to skip Git identity setup and copying the host config. |
| `HOLYCLAUDER_SETUP_RESET_KEY` | `--reset-key` / `-ResetKey` | `0` | Set to `1` to re-prompt for the API token and replace an existing `settings.json`. |
| `HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN` | — | empty | Anthropic-compatible API token supplied to the settings renderer. When unset, setup prompts hidden. Never write it to `.env`. |
| `HOLYCLAUDER_GIT_NAME` | — | empty | Git `user.name` to set when the host has none. |
| `HOLYCLAUDER_GIT_EMAIL` | — | empty | Git `user.email` to set when the host has none. |
| `HOLYCLAUDER_GIT_CONFIG_DIR` | — | `./data/git` | Host directory mounted at `/home/dev/.config/git`; the setup scripts copy the global Git config here. |
| `HOLYCLAUDER_SETUP_ALLOW_ROOT` | — | `0` | Set to `1` to allow running setup as root (unsupported; root-owned bind mounts are not recommended). |
| `HOLYCLAUDER_SETUP_SOURCE_URL` | — | — | Windows only: URL used when a piped run relaunches itself elevated. |

A newly created `.env` sets
`HOLYCLAUDER_IMAGE=registry2.zarimpun.com/ddmt/holyclauder:1.1.1`. An existing
`.env` gets the key added when it is absent (or repaired when empty) and
updated to that tag when it differs; all other values are preserved. When
starting the stack, both scripts resolve the image Compose will actually use
with `docker compose config`, so a process-environment `HOLYCLAUDER_IMAGE`
override takes precedence over `.env`. If the registry pull fails, the scripts
reuse that exact effective image when it is already present locally (for
example from an earlier run) and only build locally when it is absent. Both
scripts refresh an existing checkout with `git pull --ff-only` before
configuring it.

On Windows, `HOLYCLAUDER_SETUP_SOURCE_URL` overrides the URL used when a piped
run relaunches itself elevated.

Apart from ensuring `HOLYCLAUDER_IMAGE` is present and current, an existing
`.env` is never modified. An existing valid `settings.json` is preserved unless
you pass `--reset-key`. Re-running the script is safe. Run it as your normal
user: it refuses to run as root unless `HOLYCLAUDER_SETUP_ALLOW_ROOT=1` is set,
because root-owned bind mounts are unsupported.

The Bash script requires `jq` to render the settings; the PowerShell script uses
PowerShell's own JSON support. A non-interactive run with no token and no
terminal fails instead of writing a placeholder.

### Set up Claude Code authentication (`claude`)

Setup already rendered your token into `data/claude/settings.json` at mode
`0600` inside the config directory `data/claude` (mode `0700`). Open
`http://127.0.0.1:7681/claude` and start working; the token survives restarts
because the whole config directory is bind-mounted at `/home/dev/.claude` with
`CLAUDE_CONFIG_DIR` set.

- **Rotate the token.** Re-run setup with `--reset-key` / `-ResetKey`, or run
  `HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN='<new-token>' ./scripts/render-claude-settings.sh --dir ./data/claude --reset-key`.
- **Use an account login instead.** Run `claude auth login` in `/shell` and
  follow the printed authorization URL on any device with a browser. The login
  is stored in the same persisted config directory.
- **Do not** put the token in `.env`, Git, argv, logs, or another client. Never
  commit `data/claude`.

The full walkthrough — token paths and permissions, preserve-on-rerun and reset,
the config persistence contract, and the concurrent-session note — is in
[docs/claude-auth.md](docs/claude-auth.md).

## Browser routes and workspace UX

Opening `http://127.0.0.1:7681/` after authentication lands on the **Dashboard**
(replacing the legacy redirect to `/shell`; `/shell` and `/claude` remain directly
bookmarkable top-level routes). Every route shares the same HTTP Basic credential
(`TTYD_PASSWORD`, empty username), and the `40px` Mission Control Strip links
between them with a shared persisted `EN / ไทย / 中文` language selector and a
`System / Light / Dark` theme selector.

| Route | Purpose |
| --- | --- |
| `/` | **Dashboard** — tri-lingual (`EN / ไทย / 中文`) landing page with a live five-probe first-run setup checklist (`claude` auth, companion PostgreSQL, `gh` auth, Git identity, Docker socket), detected Running Apps with Preview/Studio/Remote browser/Direct actions plus an **Open remote browser** action, and Workspace **Projects** with one-click **Checkpoint** Save/Undo/Redo/Timeline controls and Smart ZIP export. |
| `/claude` | Claude Code CLI (`claude`) TUI in a persistent tmux session, with drag-and-drop, clipboard paste, and mobile `📎 Upload` plus `⌨`, language, and theme controls in the top bar. Append `?arg=/workspace/<project>` to start or resume a per-project session in that directory (see below). |
| `/studio` | **Studio** — resizable desktop split-screen (`>= 900px`) pairing `/claude` beside a live **Preview route** viewport (app/port selector, Refresh, `?port=` deep-link, path bar, Reload, Desktop/Mobile `390×844` toggle, Open Preview, Open Direct, and **Open remote browser**); switches to a two-tab Agent/Preview view below `900px` while keeping both iframes mounted. Opening `?port=<workspace app>` starts the Agent pane in that app's Compose project directory (a per-project `claude-<hash>` session); absent, invalid, reserved, unknown, and filtered ports keep the default `claude` session at `/workspace`. The Agent directory is fixed when the page renders and does not change with the preview selector. |
| `/files` | **Files route** — workspace-contained (`/workspace`) file browser with upload/download, folder creation, confirmed rename/delete, plain-text editor (<= 1 MiB) with masked `.env` editing (`0600` creation and automatic `.gitignore` check/fix), and streamed Smart Project ZIP export (<= 250 MiB, excluding `node_modules`, `.git`, caches, `.uploads`, and `.env*` by default; opt-in `?include_env=1`). |
| `/shell` | Login shell (`bash -l` in `/workspace`) with `claudey`/`ccc` (start Claude with permissions bypassed), `checkpoint`, and `undo` aliases plus drag-and-drop, clipboard paste, and mobile uploads. |
| `/preview/<port>/` | **Preview route** — streaming HTTP and WebSocket proxy over single port `7681` for detected in-container dev servers (IPv4 and IPv6-only `[::1]`) and sibling Docker Compose web containers. Strips router Basic Auth while preserving app `Bearer`/custom headers, streams SSE/SSR, negotiates WebSocket subprotocols (such as `vite-hmr`), and provides a direct `http://127.0.0.1:<port>` escape hatch. |
| `/database` | **Database route** — proxies the internal pgAdmin 4 service (opens in a new tab from the Mission Control Strip; no host port published). |
| Browser surface (`127.0.0.1:${HOLYCLAUDER_BROWSER_PORT:-27683}` → container `${HOLYCLAUDER_BROWSER_CONTAINER_PORT:-7684}`) | **Remote browser** — dedicated authenticated noVNC listener (not a path on `7681`), proxied at the origin root with the same Basic auth. The **App picker** start page and interface address bar load apps at native origins; VNC `5900`, noVNC `6080`, picker `7685`, and CDP `9222` stay loopback-only. |

### Workspace-scoped Running Apps

Running Apps lists only apps HolyClauder can actually reach. In-container dev
servers remain exactly as before. A sibling Docker Compose container is included
only when its recorded
`com.docker.compose.project.working_dir` label (falling back to the directory
of the first `com.docker.compose.project.config_files` entry; the legacy
`com.docker.compose.config_files` is also accepted) maps inside the
`/workspace` bind mount. The detector normalizes the recorded path (`.`, `..`,
and duplicate separators collapse; POSIX paths compare case-sensitively, Windows
drive paths case-insensitively with `\` unified to `/`), strips the host source,
and re-prefixes `/workspace`. Host Compose projects outside the mount and plain
`docker run` containers are hidden, never guessed, and a hidden port is not
previewable.

The host source is `HOLYCLAUDER_WORKSPACE_HOST_PATH` when set; otherwise the
detector inspects its own container over the Docker socket and takes the
`Source` of the mount whose `Destination` is `/workspace`. If the socket is
unavailable or self-inspection fails, in-container apps still appear and the
sibling portion is empty. The filter runs once at detection, so the **Dashboard**
(`/api/apps`), **Studio** selector, **Preview route**, and **Remote browser**
app picker always agree. This is a workspace-only limitation by design: keep
shared Compose projects under the workspace mount, or set
`HOLYCLAUDER_WORKSPACE_HOST_PATH` when a host symlink or remote daemon makes the
recorded Compose path differ from the mount source. UNC host paths
(`\\server\share\...`) are not recognized as absolute paths and are treated as
unmatched, so a Compose project recorded on a UNC share stays hidden unless
`HOLYCLAUDER_WORKSPACE_HOST_PATH` is set to a form the mapper can compare.

### Per-project Claude sessions

`/claude` without an argument is unchanged: it attaches the single `claude`
session at `/workspace`. To work in a project directory, append
`?arg=/workspace/<project>` (for example
`http://127.0.0.1:7681/claude/?arg=/workspace/my-app`). The Claude ttyd runs
the `holyclauder-claude` launcher with ttyd URL arguments enabled, so the
browser passes the directory to the launcher as its first argument.

The launcher accepts only the first argument, requires an absolute path that
exists and is a directory, resolves it with `realpath`, and requires the result
to be `/workspace` or a descendant. Traversal (`..`), symlinks that resolve
outside `/workspace`, nonexistent paths, regular files, and non-absolute values
are rejected with a notice on stderr and fall back to `/workspace`, so a URL
cannot escape the workspace. The `arg=` value is deliberately embedded raw
rather than percent-encoded: the shipped ttyd passes the query value through
without URL-decoding, so encoded forms such as `%20`, `%26`, and `%2B` would
reach the launcher literally, fail its directory check, and fall back safely to
`/workspace`; a literal `+` must also stay literal because `%2B` is not
decoded. (The router's aiohttp/yarl proxy does normalize `%2F` back to `/`
before forwarding to ttyd, but that is incidental and not relied on.) Raw is
therefore the robust choice, so use project directory names without spaces or
other unsafe characters. ttyd copies the URL argument into a 256-byte buffer
(`protocol.c`), leaving roughly 251 bytes for the value; a longer path does not
reach the launcher intact and falls back safely to `/workspace`. A project
directory maps to a deterministic
`claude-<hash>` tmux session (the first 12 hex digits of the resolved
directory's SHA-256), while `/workspace` maps to `claude`; reconnecting to the
same URL resumes the same conversation. Sessions live only in the existing
terminal state (no new persistent state). Two projects can run at the same
time; `tests/claude_concurrent_sessions_smoke.sh` starts two project sessions
concurrently and verifies that both authenticate without changing the shared
token or `settings.json`.

Studio uses the same per-project sessions. Opening `/studio?port=<port>` looks
the port up through the filtered Running Apps inventory and renders the Agent
iframe as `/claude/?arg=<container path>` for the selected workspace app, so
Claude Code starts in that app's Compose directory. The path is embedded raw
for the same reason: ttyd does not decode `arg=`, and encoded forms such as
`%20`, `%26`, and `%2B` are preserved and fail. If the directory contains
unsafe characters (for example spaces or URL/HTML structural characters such as
`%`, `&`, `#`, `?`, quotes, or non-ASCII), or when the port is absent, invalid,
reserved, unknown, or filtered, Studio keeps the default `/claude/` session at
`/workspace`. The Agent directory is resolved once when the page is rendered
and is never re-pointed by the preview selector; reload the page in the app's
Studio URL to switch.

The **Remote browser** has its own authenticated surface on
`http://127.0.0.1:${HOLYCLAUDER_BROWSER_PORT:-27683}/` (same Basic auth). It
proxies noVNC at the origin root so the browser app can be loaded at its native
origin (`http://localhost:<port>/`, `http://host.docker.internal:<port>/`, or a
sibling bridge address). The root page auto-connects to the live Chromium
display. Dashboard and Studio each expose an **Open remote browser** action, and
every Dashboard Running App card has a Remote browser action that asks the
in-container Chromium to open that app at its native origin before the surface
opens. Chromium's start page is a loopback-only app picker (never published)
listing detected apps plus an address bar that accepts full `http(s)://` URLs or
`host:port` shorthand such as `localhost:5173`. The **Preview route** above
remains the inline, path-prefixed preview. Unauthenticated HTTP and WebSocket
requests to the browser surface return `401`; an authenticated browser page
connects to `/websockify` for the VNC stream. See
[ADR-0004](docs/adr/0004-remote-browser.md) for the isolation, exposure, and
privacy rationale.

#### Browser modes

`HOLYCLAUDER_BROWSER_MODE` chooses how apps open. `remote` (the default) is the
in-container Chromium/Xvfb stack described above, and `off` starts no browser
stack and returns `503` from the browser surface (the legacy
`HOLYCLAUDER_BROWSER_ENABLED=0` alias selects the same disabled state). When
both variables are set the mode wins; an unset or empty mode falls back to the
legacy alias (`0`, `false`, `no`, and `off` select `off`; true-like or unset
selects `remote`), and an unrecognized value also falls back and is logged.

Set `HOLYCLAUDER_BROWSER_MODE=local` for the Windows or macOS Docker Desktop
workflow: Docker still publishes the loopback ports, so your own Chrome or Edge
opens `http://127.0.0.1:<port>` directly. No Xvfb, Chromium, VNC stack, or
**app picker** runs, and the Dashboard **Open** and Studio **Open Direct**
actions become the primary way to open an app. Local mode assumes the browser
and Docker run on the same machine: from another machine, a LAN client, or a
tunnel, keep `remote`, because loopback would point at the viewer's own
machine. Apps on unpublished container ports remain reachable through the
**Preview route**.

#### Input, clipboard, and scaling

Keyboard, mouse, and touch input are passed through noVNC to the remote
Chromium. On phones and tablets, noVNC's own client supplies the touch-device
keyboard and maps touch gestures to mouse actions; the origin-root wrapper is
only a redirect stub into that client, so the client's viewport (not the stub's
padding) governs mobile layout. The virtual display is a fixed
`HOLYCLAUDER_BROWSER_RESOLUTION` (default `1440x900x24`); noVNC is configured
with `resize=scale`, so the whole framebuffer, including Chromium's toolbar,
scales down to fit the client viewport instead of being cropped. The remote
display is never resized, and the letterboxed stream keeps its aspect ratio on
both desktop and mobile screens. Because the display stays fixed, a ~390px
phone renders the 1440x900 framebuffer at roughly 27%, so text can be hard to
read; noVNC sets `user-scalable=no`, which disables pinch-zoom. Use the remote
Chromium's own page zoom, a larger display, or a desktop VNC client (over an
SSH tunnel, since the VNC port is loopback-only) for very small text.

Clipboard synchronization is text only. x11vnc bridges the X `CLIPBOARD`
selection in both directions, so text copied in the remote Chromium can be read
from the noVNC **Clipboard** panel, and text entered there is sent to the remote
selection. noVNC's automatic `navigator.clipboard` integration only exists in a
secure context (HTTPS or `localhost`/`127.0.0.1`); when the surface is opened
over plain HTTP at a LAN address, use the manual Clipboard panel. Binary
clipboard content is not synchronized.

Remote-browser limitations: the display is a fixed resolution (scaled, not
resized), clipboard support is text only, and drag-and-drop file transfer is not
supported. To move files, use the **Files route** (`/files`) or an app's own
upload control.

The browser profile is durable. It is a host bind mount at
`${HOLYCLAUDER_BROWSER_PROFILE_DIR:-./data/browser}` (mode `0700`), so logins,
cookies, local storage, history, and sessions survive container recreation
(`docker compose down`/`up` and `--force-recreate`). The image bakes no profile,
cookie, or session state. Cookies and stored logins are secrets: keep the host
directory private and do not commit or copy it. To reset the browser, remove the
profile directory and start the stack again:

```bash
docker compose down
rm -rf ./data/browser   # or your HOLYCLAUDER_BROWSER_PROFILE_DIR
docker compose up -d
```

Downloads are written to `/workspace/.downloads` (override with
`HOLYCLAUDER_BROWSER_DOWNLOAD_DIR`). The browser stack seeds Chromium's
`Default/Preferences` download keys to that path without discarding existing
profile settings. Because the path is inside the workspace mount, downloads
persist and the **Files route** can list and retrieve them: open `/files`, turn
on **Show Hidden**, or use the `.downloads` shortcut. The directory is hidden
from **Dashboard** project discovery, like `.uploads`.

### File uploads and `HOLYCLAUDER_UPLOAD_TTL_DAYS`

Drag-and-drop, paste from the clipboard, or tap `📎 Upload` on `/claude`
(`POST /claude/upload`) or `/shell` (`POST /shell/upload`) to save files into
`/workspace/.uploads/` (up to 25 MiB per file, 50 MiB per request) with
space-free sanitized filenames. On `/claude`, images and videos attach natively via
bracketed paste while non-media files insert `@/workspace/.uploads/<name> `; on
`/shell`, each uploaded path is pasted cleanly with a trailing space. A localized
EN/TH/ZH toast offers Copy and Re-insert fallbacks. Expired uploads are lazily
pruned on upload requests after `HOLYCLAUDER_UPLOAD_TTL_DAYS` days (default `7`;
set `HOLYCLAUDER_UPLOAD_TTL_DAYS=0` to disable pruning).

### Time Machine checkpoints (`hc-checkpoint`)

Every **project** (`/workspace/<project>`) uses standard Git commits as its sole
**checkpoint** store (see
[docs/adr/0003-git-backed-checkpoints-with-safety-refs.md](docs/adr/0003-git-backed-checkpoints-with-safety-refs.md)).
You can trigger checkpoints from the **Dashboard** (Save, Undo, Redo, and
expandable Timeline restore) or from `/shell` using `hc-checkpoint` and its
login-shell aliases (`checkpoint` -> `hc-checkpoint save`, `undo` ->
`hc-checkpoint undo`):

```bash
hc-checkpoint status [--dir PATH] [--json]   # Unsaved changes and undo/redo readiness
hc-checkpoint init [--dir PATH]              # Init branch main with safe .gitignore defaults
hc-checkpoint save [MESSAGE...]              # Save a named checkpoint (alias: checkpoint)
hc-checkpoint list [--limit N]               # Show recent checkpoints
hc-checkpoint undo [--to SHA]                # Non-destructive undo/restore (alias: undo)
hc-checkpoint redo                           # Recover the latest undo safety snapshot
```

Undo never discards edits destructively: dirty changes and untracked files are
snapshotted to a hidden Git ref (`refs/holyclauder/undo-backups/<timestamp>`)
first, and restoring an earlier checkpoint appends a new restore commit without
rewriting branch history. Before staging, `hc-checkpoint` enforces a secret
guardrail that keeps `.env`, `.env*.local`, `*.pem`, and `*.key` ignored and out
of Git (while allowing safe templates such as `.env.example`). The baked managed
rules in `/etc/claude-code/CLAUDE.md` tell `claude` to initialize new projects
safely and save named checkpoints around risky edits; there is no runtime rule
seeder.

## Platform support matrix

The image is built for `linux/amd64` only. There is no arm64 build. What that
means per host:

| Host | Status | Honest limits |
| --- | --- | --- |
| Linux x86_64 | Native | The reference platform. Needs Docker Engine and Compose v2. |
| macOS on Apple Silicon (M-series) | Emulated | Runs the amd64 image under Rosetta/QEMU emulation through Docker Desktop. Slower, especially for builds and Chromium. VirtioFS file-event propagation into containers is unreliable, so file watchers may miss host edits; prefer polling in dev servers or edit inside the container. |
| macOS on Intel | Native architecture | `linux/amd64` matches the host CPU, but the container still runs in Docker Desktop's Linux VM. |
| Windows 11 x86_64 | Virtualized | PowerShell-first. Docker Desktop manages a Linux VM, so the container itself always runs in a VM. A fresh `setup.ps1` install uses Docker VMM; an existing Docker Desktop keeps its current backend. Loopback URLs work from the host browser. |
| Windows on Arm | Unsupported | Docker's Linux VM there requires WSL2 and arm64 emulation of the amd64 image. This combination is untested and out of scope. |
| GPU (CUDA, etc.) | Unsupported | GPU passthrough needs host-specific configuration and WSL2 on Windows; it is undocumented and out of scope. Chromium runs CPU-only with `--disable-gpu`. |

Deployment on Windows beyond a single developer workstation — including
**Docker Desktop licensing** for larger organizations — is the operator's
responsibility. Docker Desktop requires a paid subscription for larger companies;
Docker Engine in a Linux VM avoids that, at the cost of managing the VM yourself.

## Toolstack

Every version is pinned in the `Dockerfile` and verified at build time, except
`claude`, which is installed at build time with Anthropic's native `install.sh`.
The installer verifies Anthropic's signed manifest and downloads the Linux x64
artifact with SHA-256 verification; a checksum mismatch fails the build closed.

| Component | Version | Notes |
| --- | --- | --- |
| Claude Code CLI (`claude`) | latest at build | Installed with Anthropic's native `install.sh`, which verifies the signed manifest and downloads the Linux x64 artifact with SHA-256 verification. The resolved version and binary SHA-256 are recorded in `/usr/local/share/holyclauder/claude-version.json` and asserted at build time. Runtime auto-update is disabled (`DISABLE_AUTOUPDATER=1`, `DISABLE_UPDATES=1`). |
| ttyd-mobile | 1.7.9 | Mobile-friendly ttyd fork built from its pinned source archive; two loopback instances behind the authenticated router. |
| tmux | 3.8 | Compiled into the Debian dev base for OSC 8 hyperlinks and extended keys in `/claude`. |
| s6-overlay | 3.2.3.2 | PID 1 process supervision. |
| Debian | bookworm (12.x) | Base for the `artifacts` stage. `registry2.zarimpun.com/ddmt/debian-dev:12.15` carries the build dependencies, document tooling, and compiled tmux 3.8. |
| Node.js | 26.14.0 | Runtime image base. |
| npm | 12.2.3 | Pinned global npm CLI. |
| pnpm | 12.16.1 | Pinned JS package manager, available globally. |
| Python | 3.14.10 | Includes development headers (`libpython3.14.so`). |
| Go | 1.27.4 | |
| Rust | 1.100.1 | `rustc` and `cargo`. |
| .NET SDK | 10.0.404 | |
| Flutter / Dart | 3.50.2 | Linux x64 SDK. |
| uv | 0.13.13 | Python package manager. |
| TypeScript | 7.0.2 | `tsc`; `tsx` 4.23.15 is also installed. |
| GitHub CLI (`gh`) | 2.106.1 | Persisted at `/home/dev/.config/gh`. |
| GitLab CLI (`glab`) | 1.135.0 | Persisted at `/home/dev/.config/glab-cli`. |
| Bright Data CLI (`bdata`, `brightdata`) | 0.4.2 | Persisted at `/home/dev/.config/brightdata-cli`. |
| Chromium | 156.0.8078.149-1~deb12u1 | Debian security build, driven by Playwright and by the **Remote browser** on Xvfb. |
| Xvfb / x11vnc | Debian bookworm | Virtual X display and loopback-only VNC server for the **Remote browser**. |
| noVNC / websockify | Debian bookworm | Loopback-only WebSocket VNC bridge and noVNC web client. |
| openbox | Debian bookworm | Minimal window manager so Chromium dialogs and focus behave normally. |
| Playwright | 1.65.2 | Node and Python bindings; uses the system Chromium. |
| OpenSSH server | Debian bookworm | `sshd` on container port 22, published on loopback host port 2222 (`127.0.0.1:2222:22`). |
| fzf | 0.75.0 | |
| Docker CLI (`docker`) | 29.10.1 | Static client binary; works with the host Docker socket mounted in `docker-compose.yml`. |
| Docker Compose plugin (`docker compose`) | 5.8.1 | Installed in `/usr/local/lib/docker/cli-plugins`. |
| Docker Buildx plugin (`docker buildx`) | 0.39.1 | Installed in `/usr/local/lib/docker/cli-plugins`. |
| Claude Code plugin catalog | official `4f1a475`, utarn-skills `1.8.4`, firebase `1.1.0` | 29 plugins baked from pinned, image-local marketplaces: 13 enabled, 16 installed but disabled. The entrypoint seeds the catalog into the persisted `~/.claude/plugins`, merges the registry without overwriting user installs, and re-seeds only when the baked manifest hash changes; `CLAUDE_CODE_PLUGIN_SEED_DIR` points at the read-only root. |
| PostgreSQL (Compose service) | 19.0-trixie | Companion database container on the shared bridge network with persistent volume `postgres_data:/var/lib/postgresql`. |
| PostgreSQL client (`psql`) | 19.x | Installed from the PGDG PostgreSQL 19 apt repository (Debian bookworm only ships the 15 client); connects to the companion `postgres:19.0-trixie` service. |

The enabled set is clangd, csharp, php, pyright, rust-analyzer, and typescript
LSPs plus `code-review`, `frontend-design`, `github`, `playwright`,
`superpowers`, `utarn-skills`, and `firebase`. The sixteen installed-but-disabled
plugins are the seven remaining LSPs, `claude-md-management`, `code-simplifier`,
`feature-dev`, `security-guidance`, `skill-creator`, `context7`,
`brightdata-plugin`, `stripe`, and `figma`; enable any of them in the persisted
settings without rebuilding.

The baked plugin catalog itself loads without network. Three enabled plugins
declare MCP servers that can still fetch packages or reach a remote API on first
use: `firebase` runs `npx -y firebase-tools@15.32.1 mcp`, `playwright` runs
`npx @playwright/mcp@latest`, and `github` talks to
`https://api.githubcopilot.com/mcp/`. Those MCP-backed tools are the residual
network dependency; skills, hooks, agents, and plugin metadata load offline.
The server runtime for every code-intelligence plugin is installed (see
[LSP server runtimes](#lsp-server-runtimes)).

### LSP server runtimes

All thirteen code-intelligence plugins in the baked catalog have their server
runtime installed, so enabled LSPs start immediately and installed-but-disabled
LSPs start as soon as they are enabled. Every downloaded archive is pinned and
SHA-256 verified. Versions are recorded at build time in
`/usr/local/share/holyclauder/lsp-servers.json`.

| Plugin | Server command | Runtime / version |
| --- | --- | --- |
| `clangd-lsp` | `clangd --background-index` | clangd 14.0.6 (Debian LLVM 14) |
| `csharp-lsp` | `csharp-ls` | csharp-ls 0.28.0 on .NET SDK 10.0.404 |
| `gopls-lsp` | `gopls` | gopls v0.24.0 (Go 1.27.4) |
| `jdtls-lsp` | `jdtls` | Eclipse JDT.LS 1.60.0 on Temurin JDK 21.0.13.1+2 |
| `kotlin-lsp` | `kotlin-lsp --stdio` | JetBrains Kotlin LSP 271.3588.0-EAP |
| `liquid-lsp` | `shopify theme language-server` | Shopify CLI 5.2.3 (external server) |
| `lua-lsp` | `lua-language-server` | LuaLS 3.19.2 (Lua 5.4 present) |
| `php-lsp` | `intelephense --stdio` | Intelephense 1.18.5 (PHP 8.2) |
| `pyright-lsp` | `pyright-langserver --stdio` | Pyright 1.1.414 (Python 3.14.10) |
| `ruby-lsp` | `ruby-lsp` | ruby-lsp 0.26.11 (Ruby 3.1) |
| `rust-analyzer-lsp` | `rust-analyzer` | rust-analyzer from Rust 1.100.1 |
| `swift-lsp` | `sourcekit-lsp` | Swift 6.4.3 for Debian 12 |
| `typescript-lsp` | `typescript-language-server --stdio` | typescript-language-server 6.1.0 (TypeScript 5.9.3 tsserver; global `tsc` 7.0.2) |

csharp-ls is pinned to 0.28.0 because 0.29.0 requires the .NET 11 SDK while the
image ships .NET 10.0.404. Eclipse JDT.LS is pinned to 1.60.0, the newest
release whose OSGi bundles require at most JavaSE-21; JDT.LS 1.62.0 and later
require JavaSE-25, so the image installs Temurin JDK 21 (Debian ships only
OpenJDK 17). The PRD's global TypeScript 7.0.2 is the native compiler and ships
no `tsserver.js`, so `typescript-language-server` gets a nested legacy
TypeScript 5.9.3 while `tsc` remains 7.0.2.

The complete runtime set measured 19,528,146,063 bytes (18.19 GiB) uncompressed
before the remote-browser stack (Xvfb/x11vnc/noVNC/websockify/openbox) was added.
Because that exceeds the old 12 GiB target, the release gate budget is now
20 GiB (raised explicitly in #15) rather than dropping an LSP from the catalog.

The C/C++ toolchain includes `gcc`/`g++` (`build-essential`), `clang`/`LLD`/`LLVM 14`,
CMake, Ninja, gdb, make, `pkg-config`, autotools, and `libpq-dev` for native PostgreSQL
builds in C/C++, Rust, Go, and Python. Database clients (`psql`, `redis-cli`, `sqlite3`,
`mysql`), search tools (`rg`, `fd`, `bat`, `fzf`, `tmux`), and Linux monitoring utilities
(`htop`, `btop`, `iotop`, `sar`, `ncdu`, `lsof`, `strace`, `iftop`, `nethogs`, `tcpdump`,
and more) are included.

PDF, digital-signature, and MS Office tooling is also installed:

- **PDF:** `poppler-utils` (`pdftotext`, `pdfinfo`, `pdfimages`, `pdfsig`),
  `qpdf`, and `mupdf-tools` (`mutool`), plus the `pypdf`, `PyPDF2`, and
  `pdfminer` Python modules.
- **Signatures:** `pdfsig` for PDF signatures, `openssl` for CMS/PKCS#7 and
  detached signatures, and `gpg` for OpenPGP signatures.
- **Office:** `catdoc`/`antiword` (legacy Word), `docx2txt`, `xlsx2csv`,
  `odt2txt`, and the `python-docx`, `openpyxl`, `xlrd`, `olefile`,
  `xlsxwriter`, `odf`, and `msoffcrypto-tool` Python modules.
- The Debian `python3-*` modules are exposed to the image's Python 3.14 through
  a site-packages `.pth` file; a project-scoped `pip` install takes precedence.

### Intentionally not included

The image keeps a deliberately slim surface.

- `pandoc`, `ffmpeg`, and `libvips` are intentionally **excluded** as media
  extras.
- ImageMagick and Marp are intentionally **excluded** as well. Xvfb is not an
  imaging/editor extra: it is installed solely to host the **Remote browser**
  display.
- PDF rendering/canvas modules (reportlab, WeasyPrint, CairoSVG, fpdf, PyMuPDF,
  img2pdf, matplotlib, seaborn) are intentionally **excluded**; the shipped
  readers cover text extraction, inspection, and signature checks.
- `CloudCLI` is out of scope and not shipped.
- The `claude-claude-proxy` compatibility proxy is out of scope and not shipped.
- Other third-party AI CLIs are out of scope and not shipped.

Use the built-in `claude` CLI; do not extract or repurpose its credential for
another client.

## Compose configuration

One Compose file ships the **core stack**: `holyclauder`, the companion
`postgres` database service, and an internal-only `pgadmin` service on a shared
user-defined `holyclauder` bridge network. `docker-compose.yml` also defines a
dedicated `holyclauder-preview` bridge network attached exclusively to
`holyclauder` (never `postgres` or `pgadmin`, per
[ADR-0002](docs/adr/0002-preview-route-and-sibling-bridge.md)) so the **Preview
route** can lazily connect native-Linux loopback sibling Compose web containers
without DNS collisions or disrupting sibling `docker compose down`. It publishes
the terminal router (`127.0.0.1:${HOLYCLAUDER_TERMINAL_PORT:-7681}:7681`), the
authenticated browser surface
(`127.0.0.1:${HOLYCLAUDER_BROWSER_PORT:-27683}:${HOLYCLAUDER_BROWSER_CONTAINER_PORT:-7684}`),
thirteen loopback dev-server **published ports**, the web port, SSH
(`127.0.0.1:2222:22`), and the Postgres host port by default, declares eight
core host bind mounts (workspace, Claude config, terminal state, three CLI
credential stores, host Git config, and the browser profile), PostgreSQL's
persistent volume (`postgres_data:/var/lib/postgresql`), and pgAdmin's
`pgadmin_data` volume. The same file mounts the host Docker daemon socket
(`${HOLYCLAUDER_DOCKER_SOCKET:-/var/run/docker.sock}:/var/run/docker.sock`) so
`docker`, `docker compose`, and `docker buildx` inside the container can create
sibling containers on the host daemon (the entrypoint automatically adds `dev` to
the socket's GID group; on Docker Desktop, which presents the socket as
`root:root`, it adds `dev` to the container's root group).
`tests/compose_contract_smoke.sh` enforces the contract.

On startup the entrypoint seeds the baked plugin catalog into the persisted
Claude config directory, preserving user installs and re-seeding only when the
baked manifest changes. The four organization-wide rules (companion PostgreSQL,
published ports, Docker Compose deployment, and checkpoints) are baked into
`/etc/claude-code/CLAUDE.md`; there is no runtime rule seeder.

Start it with `docker compose up -d --build`. Every environment variable,
published port, and mount is described in
[docs/configuration.md](docs/configuration.md).

### pgAdmin 4 (Database route `/database`)

The `pgadmin` service publishes no host port. Open
`http://127.0.0.1:7681/database`: the terminal router asks for the same HTTP
Basic credentials as `/shell` (`TTYD_PASSWORD`, empty username), then pgAdmin's
own login form uses `PGADMIN_DEFAULT_EMAIL` (default `mdmt@scigrad.com`) and the
same `TTYD_PASSWORD`. The default connection to the `postgres` service is
pre-seeded with the compose `POSTGRES_USER` / `POSTGRES_DB` credentials and full
read/write access; the wrapper entrypoint regenerates its saved password on
every start, so rotating `POSTGRES_PASSWORD` is picked up on restart.

The pinned image is `dpage/pgadmin4:9.19.0`; override it with
`HOLYCLAUDER_PGADMIN_IMAGE`. It predates PostgreSQL 19 support: browsing and
the query tool work, but Backup/Restore does not (its bundled `pg_dump` 18
refuses a PG19 server).

### Published dev-server ports

The Compose file publishes the loopback dev-server mappings by default. The app
inside the container must listen on the same port.

| Host mapping | Typical consumer |
| --- | --- |
| `127.0.0.1:3000:3000` | Next.js, Express, generic Node dev server |
| `127.0.0.1:5173:5173`, `127.0.0.1:5174:5174`, `127.0.0.1:5175:5175` | Vite dev servers |
| `127.0.0.1:4321:4321`, `127.0.0.1:4322:4322`, `127.0.0.1:4323:4323` | Astro dev servers |
| `127.0.0.1:4173:4173`, `127.0.0.1:4174:4174`, `127.0.0.1:4175:4175` | Vite preview servers |
| `127.0.0.1:8000:8000`, `127.0.0.1:8001:8001`, `127.0.0.1:8002:8002` | Django, Flask, `python3 -m http.server`, `http-server` |
| `127.0.0.1:${HOLYCLAUDER_WEB_PORT:-8080}:${HOLYCLAUDER_WEB_PORT:-8080}` | Arbitrary web app on an overridable port |
| `127.0.0.1:${HOLYCLAUDER_BROWSER_PORT:-27683}:${HOLYCLAUDER_BROWSER_CONTAINER_PORT:-7684}` | Authenticated **browser surface** (Remote browser/noVNC at the origin root); VNC `5900`, noVNC `6080`, and CDP `9222` stay loopback-only |
| `127.0.0.1:${HOLYCLAUDER_SSH_PORT:-2222}:22` | SSH server (host `2222` by default → container `22`) |

PostgreSQL is also published on loopback at
`127.0.0.1:${HOLYCLAUDER_POSTGRES_PORT:-5432}:5432` for host GUI clients.

These are published by default on loopback; the container app must listen on the
same port. `HOLYCLAUDER_PUBLISHED_PORTS` defaults to the same thirteen ports and
only needs changing if you alter the mappings.

> **Loopback is the security boundary.** Every published port binds
> `127.0.0.1` by default. The terminal's HTTP Basic auth is only base64-encoded,
> not encrypted. Do not widen a binding to `0.0.0.0` unless TLS and
> authentication (a reverse proxy or a tunnel such as SSH, Tailscale, or
> Cloudflare Tunnel) sit in front. Never use `network_mode: host`.

### SSH

The image runs OpenSSH `sshd` on container port `22`. Compose publishes it on
loopback host port `2222` (`127.0.0.1:2222:22`), so from the Docker host connect
with `ssh -p 2222 dev@127.0.0.1` (or use the container name and port 22 from a
sibling container on the `holyclauder` network). The only allowed SSH user is
`dev`, and password authentication uses the same `TTYD_PASSWORD` as the browser
terminal.

### Managed operating rules (`/etc/claude-code/CLAUDE.md`)

The image bakes four organization-wide rules into `/etc/claude-code/CLAUDE.md`
(mode `0644`, marker `<!-- managed-by: holyclauder -->`). A project `CLAUDE.md`
takes precedence when it is more specific. The rules tell `claude` to:

- prefer the companion `postgres` service and its `DATABASE_URL`/`PG*`
  credentials instead of starting a second database;
- run dev servers on the ports in `HOLYCLAUDER_PUBLISHED_PORTS` and expose apps
  through the authenticated **Preview route** rather than publishing new host
  ports;
- deploy with Docker Compose (a `docker-compose.yml` at the app root), ship
  `run.sh` and `run.ps1` supporting `start`, `stop`, `restart`, and `list`, and
  use PostgreSQL for persistence;
- initialize projects with `hc-checkpoint init` and save named checkpoints before
  risky edits, using non-destructive `undo`/`redo`.

The image ships reference launchers at
`/usr/local/share/holyclauder/templates/run.sh` and
`/usr/local/share/holyclauder/templates/run.ps1`; `claude` copies and adapts them
instead of inventing a launcher. There is no runtime rule seeder: the managed
file is part of the image and changes only when the image is rebuilt. Skills and
plugins are delivered through the baked plugin catalog, not flat staging.

## Persistence and backup

Seven host directories are bind-mounted into `holyclauder` (the workspace, the
Claude config directory, terminal state, three CLI credential stores, and the
host Git config), plus the host Docker socket. Two Docker named volumes persist
PostgreSQL data and pgAdmin configuration. Bind-mount defaults are relative to
the repository root, so run Compose from there; every path is overridable.

| Host default / volume | Container path | Contents |
| --- | --- | --- |
| `./workspace` (`HOLYCLAUDER_WORKSPACE`) | `/workspace` | Your projects; the container's working directory. |
| `./data/claude` (`HOLYCLAUDER_CLAUDE_DIR`) | `/home/dev/.claude` | The whole Claude config directory (`0700`): `settings.json` (token, `0600`), credentials, plugins, project trust, transcripts, and `.claude.json` (`CLAUDE_CONFIG_DIR`). The baked plugin catalog is seeded here on first start. |
| `./data/terminal` (`HOLYCLAUDER_TERMINAL_STATE`) | `/home/dev/.local/state` | Terminal/tmux history, independent of Claude state. |
| `./data/gh` (`HOLYCLAUDER_GH_CONFIG_DIR`) | `/home/dev/.config/gh` | GitHub CLI (`gh`) authentication and configuration. |
| `./data/glab` (`HOLYCLAUDER_GLAB_CONFIG_DIR`) | `/home/dev/.config/glab-cli` | GitLab CLI (`glab`) authentication and configuration. |
| `./data/bdata` (`HOLYCLAUDER_BDATA_CONFIG_DIR`) | `/home/dev/.config/brightdata-cli` | Bright Data CLI (`bdata`/`brightdata`) credentials and scraper catalog. |
| `./data/git` (`HOLYCLAUDER_GIT_CONFIG_DIR`) | `/home/dev/.config/git` | Host global Git config copied by setup as `config`. |
| `postgres_data` | `/var/lib/postgresql` (`postgres` service) | PostgreSQL 19 data directory (`/var/lib/postgresql/19/docker`). |
| `pgadmin_data` | `/var/lib/pgadmin` (`pgadmin` service) | pgAdmin configuration, sessions, and generated `servers.json`/`.pgpass`. |

The `data/claude` bind mount preserves the token and login across `down`/`up`
and `--force-recreate`. Back it up from the host:

```bash
tar -C ./data/claude -czf claude-config.tgz .
```

Back up `./workspace` for your work. A restored Claude config directory is a
credential move, so treat it as a secret and avoid copying it to untrusted
machines. `settings.json` is mode `0600`; the config directory should be `0700`.

The host credential stores (`data/claude`, `data/gh`, `data/glab`, `data/bdata`)
are set to `chmod 700`. The Docker socket mount grants host-root-equivalent
control over the Docker daemon; see [Compose configuration](#compose-configuration).

## Security posture

- **Default terminal password.** Compose falls back to `TTYD_PASSWORD=mdmt`
  when the variable is unset, so `docker compose up` works out of the box.
  Override it in `.env` on any shared or non-loopback host — the default is
  public and must not be treated as a secret.
- **Basic auth is not encryption.** Credentials and terminal traffic are only
  base64-encoded. Keep the port on loopback, or terminate TLS in front. This
  includes the **browser surface**: the noVNC page and its `/websockify`
  WebSocket are authenticated but unencrypted, so terminate TLS in front before
  widening that binding.
- **Loopback by default.** The published ports are the terminal
  (`127.0.0.1:7681`), the authenticated browser surface
  (`127.0.0.1:27683`), thirteen loopback dev-server ports, the web port, SSH
  (`127.0.0.1:2222`), and the Postgres port; every binding stays on `127.0.0.1`.
  The inner ttyd-mobile instances listen on loopback-only `7682`/`7683`, and the
  browser stack's VNC (`5900`), noVNC (`6080`), and Chromium DevTools (`9222`)
  ports listen on loopback-only inside the container. None of these are published.
- **Remote browser auth.** The browser surface authenticates both the noVNC HTTP
  page and the `/websockify` upgrade with the same `TTYD_PASSWORD`; the router
  strips its own Basic header before the upstream request.
- **Browser profile is a secret store.** The persistent Chromium profile at
  `${HOLYCLAUDER_BROWSER_PROFILE_DIR:-./data/browser}` holds cookies, stored
  logins, and sessions. Keep it `0700` on the host, never commit or bake it into
  an image, and remove it (`docker compose down && rm -rf ./data/browser`) to
  reset all browser state. Remote-browser downloads go to
  `/workspace/.downloads` and are retrievable through the Files route.
- **Disabled browser.** `HOLYCLAUDER_BROWSER_MODE=off` (or the legacy
  `HOLYCLAUDER_BROWSER_ENABLED=0` alias) starts no Xvfb, Chromium, x11vnc, or
  websockify and binds none of the browser stack ports; the browser surface
  returns a clear `503`. `HOLYCLAUDER_BROWSER_MODE=local` also runs no browser
  stack, and instead uses the browser on the machine running Docker.
- **Deliberately minimal privileges.** No `SYS_ADMIN`, no `SYS_PTRACE`, no
  `seccomp=unconfined`, no `cap_add`, no `security_opt`, and no privileged mode.
  This is the intended posture, not an omission.
- **Chromium runs container-safe.** Every launch uses
  `--no-sandbox --disable-dev-shm-usage` (via `CHROMIUM_FLAGS` and
  `scripts/holyclauder-chromium`) because the container has no usable browser
  sandbox; `shm_size: 2g` supplies enough `/dev/shm`.
- **`claude`'s own sandbox may degrade.** Inside the container it can fall back to
  `request-review`; that is expected and does not require extra capabilities.
- **Credentials stay on the bind mount.** The token is in
  `data/claude/settings.json` at mode `0600`; `data/claude` should be `0700` on
  the host. The repository template carries `[PLACEHOLDER]` and the image's
  settings seed carries no token.
- **PUID/PGID ownership.** The entrypoint remaps the `dev` user to `PUID:PGID`.
  On Linux set these to `id -u`/`id -g` so files in the workspace and state
  directories are owned by you, not root. `0` is rejected.

## Publishing

Images are published as `registry2.zarimpun.com/ddmt/holyclauder` for
`linux/amd64` by `.github/workflows/publish-image.yml`. The image and application
version lives in [VERSION](VERSION) (currently `1.1.1`).

| Tag | When |
| --- | --- |
| `sha-<12>` | Every publish, from the commit SHA. |
| `X.Y.Z` and `vX.Y.Z` | Push to `main` or manual dispatch (read from `VERSION`), or push of a `vX.Y.Z` tag / explicit manual version override. |
| `latest` | Push to `main`, version tags, and manual runs that request it (default `true`). |

Builds run on the dedicated self-hosted runner labeled `holyclauder-linux`. The
locally built image is pushed directly to the registry; no release verification
gate runs in the workflow. Publishing does not build for arm64 and does not
create a multi-platform manifest.

Bump the version with `node scripts/bump-version.mjs patch` (or `minor`,
`major`, or an explicit `X.Y.Z`). It updates `VERSION`, the `Dockerfile`
default, the README version and default-image mentions, `CONTEXT.md`,
`docs/configuration.md`, `.env.example`, and both setup scripts.

Runner setup, SELinux notes, and operational rules are in
[docs/runner-provisioning.md](docs/runner-provisioning.md). Pulled-artifact
verification is described in
[docs/first-publish.md](docs/first-publish.md); the `1.0.0` artifact has been
published and pull-verified, and that page records the published digest.

### Debian dev base image

The slow Debian build layer (apt build dependencies plus compiled tmux 3.8) is
published separately as `registry2.zarimpun.com/ddmt/debian-dev`, so ordinary app
builds pull it instead of compiling tmux.

- **Tag rule:** `<Debian major.minor>`, currently `12.15`. It is the point
  release printed by the base image's `/etc/debian_version`.
- **Workflow:** `.github/workflows/publish-debian-dev.yml` runs daily
  (`17 4 * * *`) and by manual dispatch, on the `holyclauder-linux` runner.
- **Idempotent:** `scripts/publish-debian-dev.mjs` resolves the version, skips
  the build when the tag already exists, and otherwise builds, verifies, and
  pushes it. A daily run against an unchanged point release is a no-op.
- **Force a rebuild:** dispatch the workflow with `force` enabled, or run
  `node scripts/publish-debian-dev.mjs --force`. `--dry-run` prints the plan
  and `--no-push` builds and verifies without pushing.
- **Pinned by the app:** the app `Dockerfile` pins the exact tag
  (`registry2.zarimpun.com/ddmt/debian-dev:12.15`). Bump that pin when Debian
  publishes a new point release and the workflow has published its tag.

## Troubleshooting

### Authentication, token, and account login

- **Missing or rejected token.** Confirm `data/claude/settings.json` exists at
  mode `0600` and has a usable `env.ANTHROPIC_AUTH_TOKEN`. Re-run setup with
  `--reset-key` / `-ResetKey` to replace it. The token is never in `.env`; do not
  add it there.
- **Prefer an account login?** Run `claude auth login` in `/shell`. It prints an
  authorization URL for an OAuth-style browser flow; open it on your laptop or
  phone. No callback port needs to be published.
- **Do not attach a second client to the same project session.** Each project
  directory has one deterministic tmux session; reconnect instead:
  `docker exec -it -u dev -e HOME=/home/dev holyclauder tmux attach -t claude`
  (or `claude-<hash>`). Concurrent per-project sessions are supported and are
  verified by `tests/claude_concurrent_sessions_smoke.sh`; see
  [docs/claude-auth.md](docs/claude-auth.md#concurrent-session-note).
- **Still signed out?** Check file ownership and modes as described in
  [docs/claude-auth.md](docs/claude-auth.md), and run
  `claude auth status --json` in `/shell` for the local readiness probe.

### CRLF line endings

A Windows checkout can convert shell scripts and the Dockerfile to CRLF, which
fails on Linux/macOS with `bad interpreter: /bin/bash^M` or similar. The
repository's [.gitattributes](.gitattributes) forces `eol=lf` for scripts,
Dockerfile, Compose, s6, and config files. If you already have a bad checkout:

```bash
git config --global core.autocrlf false   # or input on macOS/Linux
git rm --cached -r . && git reset --hard  # re-checkout with LF
```

The second command discards uncommitted changes — commit or stash first. Then
re-open the file: `file Dockerfile` should not report `CRLF`.

Do not edit repository files with an editor that writes CRLF.

### Bind-mount permissions

- Set `PUID`/`PGID` in `.env` to your host user (`id -u`, `id -g` on Linux). The
  entrypoint chowns only the mount roots, never your project contents.
- If a directory is not writable, the entrypoint logs a warning. Fix ownership on
  the host (`chown -R "$(id -u):$(id -g)" ./workspace`) or match `PUID`/`PGID` to
  the owner.
- Never mount user files read-only and expect to write them; use a read-only mount
  only for inputs such as a service-account file.
- Root-owned files usually mean the container ran with a mismatched `PUID`/`PGID`.
- **Windows:** `setup.ps1` grants `Everyone` full control (inherited) on each
  bind-mount root. Docker Desktop's file-sharing backend opens the source in a
  context that the profile's user/SYSTEM/Administrators ACEs do not cover, so a
  narrower ACL makes container creation fail with `Access is denied`. Keep the
  checkout under a single-user profile on a workstation.
- The first Docker Desktop install enables Windows Hypervisor Platform and
  Virtual Machine Platform and may require a reboot. Reboot, then re-run
  `setup.ps1`.

### Terminal rendering

- The terminal exports `TERM=xterm-256color` and the image seeds a tmux 3.8 config
  with truecolor (`tmux-256color`), OSC 8 hyperlinks (for wrapped multi-line
  authorization URLs), extended keys, mouse support, and a large scrollback.
- If colors or mouse behavior are wrong, verify your browser isn't forcing a
  reduced palette, and run `tmux -V` inside `/shell`. Re-seed the config by
  removing `~/.tmux.conf` only if you have not customized it (it lives on the
  container home, not a bind mount).
- Very small browser windows can clip the TUI; enlarge the window or detach and
  reattach the tmux session.

### Port already in use

If `docker compose up` fails binding `7681`, another process holds the port. Set a
different host port in `.env`:

```bash
HOLYCLAUDER_TERMINAL_PORT=17681
docker compose up -d
```

Then open `http://127.0.0.1:17681`. The container side stays `7681`.

### Dev-server port already in use

`docker-compose.yml` publishes thirteen dev-server ports on loopback by default
(`3000`, `5173`–`5175`, `4321`–`4323`, `4173`–`4175`, `8000`–`8002`), plus the
web port (`HOLYCLAUDER_WEB_PORT`, default `8080`) and the Postgres host port
(`HOLYCLAUDER_POSTGRES_PORT`, default `5432`). If `docker compose up` fails
because any one of them is already bound on the host, stop the process using
that port (for example `lsof -iTCP:3000 -sTCP:LISTEN`), edit that mapping in
`docker-compose.yml`, and keep the matching entry in
`HOLYCLAUDER_PUBLISHED_PORTS` in sync. The web and Postgres ports can be changed
with their environment variables; the dev-server mappings are literal
host:container pairs.

### Docker Hub pull rate limits

The build pulls the Debian dev base from the internal registry, plus
`node:26.14.0-bookworm-slim` and `python:3.14.10-slim-bookworm` (and Compose
pulls `postgres:19.0-trixie`). `debian:12` is only needed when rebuilding the
base image, not for ordinary application builds. Anonymous Docker Hub pulls are
rate-limited. If a build fails with `toomanyrequests`, authenticate
(`docker login`) or use a registry mirror; retry when the limit resets.
Published HolyClauder images come from the internal registry, not Docker Hub.

### Healthcheck reports 401

The healthcheck treats an unauthenticated `401` as healthy — that is the correct
response for every request without credentials. `docker ps` showing `healthy`
with a `401` is expected, not an error. An authenticated `200` is only available
with `TTYD_PASSWORD`.

## Out of scope

- arm64 images and native arm64 hosts
- Windows on Arm
- GPU passthrough
- Mosh access (SSH itself is published on loopback host port 2222)
- `CloudCLI`
- The `claude-claude-proxy` compatibility proxy
- Other third-party AI CLIs
- Per-OS launcher scripts
- Scheduled automatic dependency/tool bumps, with one deliberate exception: the
  daily Debian point-release base image workflow (`publish-debian-dev.yml`)
- SBOM generation and slim/minimal image variants

## Attribution and license

HolyClauder is a Claude Code-first derivative of **HolyGravity**, the
browser-first coding container by the same author. It reuses HolyGravity's
architecture, routes, browser UX, setup contract, and vocabulary with Claude
Code as the agent. See [NOTICE](NOTICE) for the full attribution.

This repository has **no `LICENSE` file**, and nothing in the README or NOTICE
grants or implies a license to HolyClauder or HolyGravity. Third-party
components (Claude Code, ttyd-mobile, tmux, s6-overlay, Debian, the language
toolchains, PostgreSQL, pgAdmin, Playwright/Chromium, and the plugin
marketplaces) remain under their own licenses and terms.

## Repository layout

```text
.
├── VERSION                    # HolyClauder image and application version (1.1.1)
├── Dockerfile                 # amd64 build; pinned downloads and checksums
├── Dockerfile.debian-dev      # reusable Debian build base (deps + tmux 3.8)
├── docker-compose.yml         # the Compose stack (holyclauder + postgres + pgadmin)
├── CONTEXT.md                 # project vocabulary (single-context glossary)
├── NOTICE                     # HolyGravity attribution and license status
├── .env.example               # every supported setting with defaults
├── config/tmux.conf           # seeded tmux defaults
├── docs/
│   ├── adr/                   # architecture decision records
│   ├── claude-auth.md         # token contract, config persistence, and account login
│   ├── configuration.md       # env vars, ports, and mounts reference
│   ├── first-publish.md       # pulled-artifact verification and publish tags
│   └── runner-provisioning.md # self-hosted publish runner runbook
├── s6-overlay/s6-rc.d/        # supervised services (terminals, browser, sshd)
├── scripts/                   # entrypoint, terminal router (`holyclauder_router/`),
│                              # browser stack supervisor, `hc-checkpoint`,
│                              # plugin/LSP installers, release gate, auto-setup
│                              # (setup.sh / setup.ps1), and publish-debian-dev.mjs
└── tests/                     # smoke suites and contract tests
```

## Where to go next

- [CONTEXT.md](CONTEXT.md) — the single glossary for HolyGravity vocabulary and
  HolyClauder terms.
- [NOTICE](NOTICE) — HolyGravity attribution and the license status.
- [docs/configuration.md](docs/configuration.md) — every environment variable,
  port, and mount with defaults and overrides.
- [docs/claude-auth.md](docs/claude-auth.md) — the token contract, config
  persistence, reset, and account login.
- [docs/first-publish.md](docs/first-publish.md) — image tags and pulled-artifact
  verification.
- [docs/runner-provisioning.md](docs/runner-provisioning.md) — publishing runner
  setup.
- [docker-compose.yml](docker-compose.yml) — the Compose stack.
- `.github/workflows/publish-image.yml` — the registry publish pipeline.
