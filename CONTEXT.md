# HolyClauder

A containerized development environment that exposes one authenticated browser
entry point for a dashboard, a shell, an agent, a database UI, a file browser,
and live app previews.

## Language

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
for Time Machine / Undo.
_Avoid_: backup archive, snapshot store
