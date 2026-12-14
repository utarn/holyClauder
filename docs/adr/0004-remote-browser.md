# Remote browser: native origins, loopback VNC, persistent profile, authenticated exposure

**Status**: accepted

HolyClauder adds an optional **Remote browser**: Chromium runs on an Xvfb
display inside the `holyclauder` container and every app is loaded at its
native origin (`http://localhost:<port>/`, `http://host.docker.internal:<port>/`,
or a sibling bridge address) rather than through a path prefix. A dedicated
**browser surface** on container port `7684` (host `HOLYCLAUDER_BROWSER_PORT`,
default `27683`) proxies noVNC at the origin root behind the same
`TTYD_PASSWORD` Basic auth as every other router surface. x11vnc (`5900`),
websockify/noVNC (`6080`), and Chromium DevTools/CDP (`9222`) bind `127.0.0.1`
inside the container and are never published. The Chromium profile is a private
host bind mount (`HOLYCLAUDER_BROWSER_PROFILE_DIR`, default `./data/browser`,
mode `0700`); downloads are written to `/workspace/.downloads` inside the
workspace mount. The stack is supervised by the s6 `terminal-browser` longrun as
the non-root `dev` user, and `HOLYCLAUDER_BROWSER_ENABLED=0` starts nothing and
returns `503` from the surface.

## Browser modes

`HOLYCLAUDER_BROWSER_MODE` selects how apps are opened. `remote` (the default)
is the in-container Chromium/Xvfb/noVNC stack described above. `local` uses the
browser on the machine running Docker: no Xvfb, Chromium, x11vnc, websockify, or
**app picker** starts, the **Dashboard** and **Studio** open apps at their
loopback direct URL (`http://127.0.0.1:<published port>`), and the **browser
surface** returns a `503` explaining local mode. Local mode is an extension of
this decision, not a reversal: it assumes the viewer's browser and Docker run on
the same machine, so `remote` is required for LAN clients, tunnels, and other
machines. `off` starts nothing and is the disabled state previously reached with
`HOLYCLAUDER_BROWSER_ENABLED=0`; the surface returns `503`.

The mode wins when both variables are set. An unset or empty mode falls back to
the legacy `HOLYCLAUDER_BROWSER_ENABLED` alias: false-like values (`0`, `false`,
`no`, `off`) select `off`, while true-like or unset values select `remote`. An
unrecognized non-empty mode falls back to that legacy resolution and is logged.

## Considered options

- **Serve the browser under `/browser` on the existing `7681` router** —
  rejected: noVNC emits root-absolute asset and WebSocket URLs, so a subpath
  needs HTML/JS rewriting or `<base href>` hacks (which RFC 3986 ignores for
  root-absolute paths) and can break the VNC stream. A dedicated listener that
  proxies noVNC at `/` keeps the client unmodified.
- **Keep loading apps through the `/preview/<port>/` proxy in the remote
  browser** — rejected: apps with root-absolute URLs, redirects, cookies,
  dynamic imports, and WebSockets behave incorrectly under a path prefix, which
  is exactly why the native-origin browser exists. The **Preview route** remains
  the inline, path-prefixed surface for demos over single-port tunnels.
- **Publish VNC (`5900`) or noVNC (`6080`) directly, or expose CDP (`9222`)** —
  rejected: they have no authentication and would multiply the externally
  reachable attack surface. Only the authenticated browser surface is published,
  and only on `127.0.0.1` by default.
- **Bake a pre-seeded profile or cookies into the image** — rejected: it would
  ship credential-like state, cannot persist user logins, and makes the image a
  secret store. The profile is a runtime bind mount and `.dockerignore` excludes
  `data/` and `workspace/`.
- **Headless Chromium with a separate streaming protocol (for example CDP
  screenshots or Playwright streaming)** — rejected: it would not reuse the
  noVNC client, keyboard/touch input, or text clipboard behavior, and would
  require a new client UI.

## Consequences

- The browser surface is the only public entry point to the **Remote browser**.
  Unauthenticated HTTP and `/websockify` upgrades return `401`; an authenticated
  page receives the noVNC client and the WebSocket carries VNC frames.
  VNC/noVNC/CDP stay loopback-only and are asserted unpublished by the release
  gate.
- The display is a fixed `HOLYCLAUDER_BROWSER_RESOLUTION` (default
  `1440x900x24`). noVNC uses `resize=scale` to fit the whole framebuffer
  (including Chromium's toolbar) to the client viewport; the remote display is
  never resized. A phone therefore sees a scaled-down desktop, and
  `user-scalable=no` disables pinch-zoom.
- Clipboard synchronization is text only, over the existing loopback VNC
  stream: x11vnc bridges the X `CLIPBOARD` selection in both directions and
  noVNC exposes the **Clipboard** panel. Binary clipboard data and drag-and-drop
  file transfer are not supported; use the **Files route** for files.
- The profile host directory is `0700` and owned by `PUID:PGID`; the entrypoint
  creates and chowns only the mount root and Chromium runs as `dev`. The
  profile holds cookies, stored logins, local storage, history, and sessions, so
  it is treated as a credential store. Removing it resets the browser without
  touching the image.
- Downloads land in `/workspace/.downloads` (inside the workspace mount) so they
  persist and the **Files route** can list and retrieve them; the directory is
  hidden from **Dashboard** project discovery like `.uploads`.
- The surface is single-user, matching the terminal router: one shared
  `TTYD_PASSWORD`, no per-user sessions or isolation between browser tabs.
- Basic auth is not encryption. Both the noVNC HTTP page and the WebSocket are
  only base64-encoded, so keep the surface on `127.0.0.1`; if it must be
  widened, terminate TLS (and keep authentication) in front of it.
- `HOLYCLAUDER_BROWSER_ENABLED=0` starts no Xvfb, Chromium, x11vnc, or
  websockify and binds none of the browser ports; the surface returns a clear
  `503` explaining how to enable it. Disabling the browser never affects
  `/preview`, Studio, Claude, or tmux.
- The router does not depend on the `terminal-browser` service, so a browser
  startup failure cannot delay the main listener; the surface reports the
  unavailable backend instead.
