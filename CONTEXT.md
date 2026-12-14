# HolyClauder

A Claude Code-first, containerized development environment that exposes one
authenticated browser entry point for a dashboard, a shell, the Claude Code
agent, a database UI, a file browser, and live app previews. It reproduces the
feature surface of HolyGravity with Claude Code as the agent.

## Language

**HolyGravity**:
The upstream browser-first coding container created by the same author. It
provides the architecture, routes, browser UX, setup contract, and vocabulary
that HolyClauder reproduces; HolyGravity is not shipped in this image.
_Avoid_: the old product, upstream

**HolyClauder**:
This project: a Claude Code-first clone of HolyGravity distributed as an
amd64-only image plus host setup scripts.
_Avoid_: fork, wrapper

**Claude Code**:
The coding agent CLI installed in the image as `claude` (latest at build time,
exact version recorded; runtime auto-update disabled). The only agent shipped.
_Avoid_: the agent, AI CLI

**Core stack**:
The `holyclauder` container, the companion `postgres` service, and the
internal `pgadmin` service defined in `docker-compose.yml`.
_Avoid_: app stack, dev stack

**Terminal router**:
The aiohttp process on container port 7681 that authenticates every request and
serves the dashboard, files route, studio, and proxies to the shell, `claude`,
pgAdmin, and preview backends.
_Avoid_: reverse proxy, gateway

**Dashboard**:
The authenticated landing page at `/` on the terminal router showing first-run
setup status, running apps, workspace projects, and navigation links.
_Avoid_: home portal, launcher UI

**Database route**:
The `/database` path on the terminal router that proxies to pgAdmin. It is not a
published port.
_Avoid_: pgAdmin port, database URL

**Preview route**:
The `/preview/<port>/` path on the terminal router that proxies a detected
in-container dev server or sibling container web app over port 7681.
_Avoid_: app proxy, reverse proxy URL

**Remote browser**:
The optional in-container Chromium on an Xvfb display with a persistent
profile. It loads apps at their native origins (for example
`http://localhost:3000/`), so redirects, cookies, root-absolute URLs, dynamic
imports, and WebSockets work without a path prefix. x11vnc and noVNC stay
loopback-only.
_Avoid_: headless browser, preview browser

**Local browser mode**:
`HOLYCLAUDER_BROWSER_MODE=local`: the browser is the one on the machine running
Docker. No in-container Chromium, Xvfb, VNC, or **App picker** runs; the
**Dashboard** and **Studio** open apps at their loopback direct URL
(`http://127.0.0.1:<published port>`), and the **browser surface** returns a
`503` explaining local mode. Same-machine only: use the **Remote browser** for
LAN clients, tunnels, and other machines, or loopback points at the viewer's
own machine.
_Avoid_: host browser, local preview

**Browser profile**:
The private host bind mount at `${HOLYCLAUDER_BROWSER_PROFILE_DIR}`
(default `./data/browser`, mode `0700`) that holds Chromium cookies, stored
logins, local storage, history, and sessions for the **Remote browser**.
Survives container recreation; removing it resets the browser. Treat it as a
credential store and never bake it into the image.
_Avoid_: browser cache, cookies volume

**Browser downloads**:
Files the **Remote browser** saves to `/workspace/.downloads` (override with
`HOLYCLAUDER_BROWSER_DOWNLOAD_DIR`). The path lives in the workspace mount, so
it persists and the **Files route** lists and retrieves it (Show Hidden, or the
`.downloads` shortcut). Hidden from **Dashboard** project discovery.
_Avoid_: browser download shelf, temp downloads

**Browser surface**:
The dedicated authenticated port on the terminal router that proxies noVNC at
the origin root (`HOLYCLAUDER_BROWSER_PORT`, default host `27683` to container
`7684`) with the same Basic auth as every other route. It is the only public
entry point to the **Remote browser**.
_Avoid_: VNC port, noVNC route

**App picker**:
The loopback-only start page the **Remote browser** opens by default
(`HOLYCLAUDER_BROWSER_PICKER_PORT`, default `7685`; never published). It lists
running apps at their native origins and includes an address bar that accepts
full `http(s)://` URLs or `host:port` shorthand such as `localhost:5173`.
_Avoid_: home page, start page URL

**Studio**:
The `/studio` split-screen route on the terminal router pairing `/claude` beside a
live preview route viewport.
_Avoid_: web IDE, split terminal

**Files route**:
The `/files` path on the terminal router for browsing `/workspace`, uploading
and downloading files, editing plain-text and `.env` files, and exporting
project ZIPs.
_Avoid_: file manager service, code editor

**Published port**:
A host-port mapping from a service in the Compose file. Every published port
binds `127.0.0.1` by default.
_Avoid_: exposed port, open port

**Mission Control Strip**:
The shared 40px top bar on every router-owned page. It carries the navigation
tabs, the `EN / ไทย / 中文` interface-language selector, the
`System / Light / Dark` theme selector, and the terminal keyboard and upload
controls.
_Avoid_: navbar, header

**Interface theme**:
The router's persisted appearance preference. `System` follows the operating
system's `prefers-color-scheme`; `Light` and `Dark` are explicit. It covers the
Dashboard, Files, Studio, and shell/`claude` chrome (including the xterm palette),
but not pgAdmin.
_Avoid_: dark-mode toggle, skin

**Project**:
A top-level non-hidden directory inside `/workspace` (`/workspace/<project>`).
_Avoid_: workspace root, repo folder

**Checkpoint**:
A Git commit inside a project that serves as a beginner-facing restore point
for Time Machine / Undo, managed by the `hc-checkpoint` CLI and its
`checkpoint` and `undo` aliases.
_Avoid_: backup archive, snapshot store

**Claude config directory**:
The host bind mount `${HOLYCLAUDER_CLAUDE_DIR}` (default `./data/claude`)
mounted at `/home/dev/.claude` and selected by `CLAUDE_CONFIG_DIR`. It holds
`settings.json` (token, mode `0600`), credentials, plugins, project trust,
transcripts, and `.claude.json`; the host directory is kept `0700`.
_Avoid_: agent volume, OAuth token file

**Token**:
The Anthropic-compatible API token in `settings.json` under
`env.ANTHROPIC_AUTH_TOKEN`. Setup reads it from
`HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN` or a hidden prompt and renders the settings
at mode `0600`; `--reset-key` / `-ResetKey` rotates it. It is never written to
`.env`, argv, logs, Git, or the image.
_Avoid_: API key in .env, OAuth token

**Plugin catalog**:
The 29 Claude Code plugins baked into the image from three pinned, image-local
marketplaces (official, utarn, firebase): 13 enabled and 16 installed but
disabled.
_Avoid_: pip market, agent extensions

**Plugin seed**:
The read-only image tree at `CLAUDE_CODE_PLUGIN_SEED_DIR`
(`/usr/local/share/holyclauder/plugins`). On first start the entrypoint copies
missing files into the persisted config directory and merges the plugin and
marketplace registries, preserving user installs and re-seeding only when the
baked manifest changes.
_Avoid_: plugin sync, plugin volume

**Managed rules**:
The four organization-wide Claude instructions baked into
`/etc/claude-code/CLAUDE.md` (mode `0644`, marker
`managed-by: holyclauder`): prefer the companion PostgreSQL, use the published
dev-server ports, deploy with Docker Compose and `run.sh`/`run.ps1`, and save
checkpoints. A project `CLAUDE.md` takes precedence.
_Avoid_: global prompt, system prompt file

**Image tag**:
A published reference for `registry2.zarimpun.com/ddmt/holyclauder`:
`X.Y.Z`/`vX.Y.Z` (read from `VERSION`, currently `1.1.0`), `sha-<12>`, and
`latest`, for `linux/amd64` only.
_Avoid_: build number, release ID
