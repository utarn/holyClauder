# Dedicated `holygravity-preview` bridge and layered `/preview/<port>/` proxying

**Status**: accepted

To preview both in-container dev servers and sibling Docker Compose web apps through HolyGravity's single authenticated port (`7681`), the **terminal router** detects in-container listeners via `/proc/net/tcp{,6}` + `/proc/<pid>/fd` and sibling containers via `aiohttp.UnixConnector("/var/run/docker.sock")`, resolves native Linux `127.0.0.1`-bound siblings by lazily attaching only the target sibling web container to a dedicated `holygravity-preview` bridge network (never attaching `holygravity` to `<app>_default`), and proxies `/preview/<port>/` with streaming HTTP, stripped router Basic Auth, relaxed framing headers, and bounded `Referer`/cookie fallback for unconfigured SPA root-relative paths and WebSocket HMR.

## Considered options

- **Connect `holygravity` to each sibling's `<app>_default` network** — rejected: causes `docker compose down` (`./run.sh stop`) in sibling apps to fail with `network has active endpoints`, and introduces a `127.0.0.11` embedded DNS collision on `postgres` between HolyGravity's companion database and the sibling app's own `postgres` service.
- **Rely solely on `host.docker.internal:<PublicPort>`** — rejected: works on Docker Desktop, but fails with `ECONNREFUSED` on native Linux Docker Engine whenever a sibling binds host `127.0.0.1` (HolyGravity's default loopback policy).
- **Rewrite HTML/JS bodies or inject `<base href>`** — rejected: RFC 3986 §5.2 ignores `<base href>` for root-relative `/...` paths, regex-rewriting JS/ESM corrupts bundles and SRI hashes, and buffering breaks SSE and Next.js streaming SSR.

## Consequences

- `docker-compose.yml` defines an internal `holygravity-preview` bridge network attached only to `holygravity` (excluding `postgres` and `pgadmin`). When a sibling web container is unreachable via shared network or `host.docker.internal`, the router connects that sibling container to `holygravity-preview`; when the sibling stops via `docker compose down`, Docker removes it cleanly with no lingering network endpoints.
- `scripts/terminal-router.py` strips HolyGravity's Basic Auth `Authorization` header on `/preview/` (preserving app-level `Bearer` tokens), streams responses with `aiohttp.web.StreamResponse`, rewrites `Location`, `X-Frame-Options`, and CSP `frame-ancestors` for `/studio` iframes, negotiates the exact upstream WebSocket subprotocol (`vite-hmr`), and falls back via `Referer` + `hg_preview_port` cookie only for paths outside HolyGravity-owned routes.
- Both the **dashboard** and **studio** always expose a direct `http://127.0.0.1:<port>` link as a native-origin escape hatch for local browsers, while `/preview/<port>/` works over single-port remote tunnels and mobile devices.
- `scripts/seed-agy-deployment-rule.sh` clarifies that sibling Compose apps must pick host ports outside `holygravity`'s already-bound `HOLYGRAVITY_PUBLISHED_PORTS` to prevent host port-allocation collisions.
