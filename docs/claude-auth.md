# Claude Code authentication and agent state

HolyClauder runs the Claude Code CLI (`claude`) inside the container behind the
`/claude` browser terminal. The supported authentication path is an
**Anthropic-compatible API token** supplied to setup, rendered into the
persisted Claude settings at mode `0600`. An interactive account login
(`claude auth login`) is also available; both paths store their credentials in
the bind-mounted Claude config directory, so the login survives
`docker compose down`/`up` and container recreation.

The product ships no other authentication mode. There is no separate API-key
environment variable in the image, no cloud credential discovery, and no
second agent. The token is per user and never baked into the image.

## Endpoints

| Path | Process | Notes |
| --- | --- | --- |
| `/` | Terminal router -> **Dashboard** | Authenticated landing page (setup checklist, Running Apps, Projects, navigation). Unauthenticated requests get HTTP 401. |
| `/claude` | `ttyd-mobile` -> `holyclauder-claude` -> `tmux new -A -s <session> claude` | Directly bookmarkable Claude Code TUI in a persistent tmux session. With no argument it attaches the single `claude` session at `/workspace`; `?arg=/workspace/<dir>` starts or resumes a deterministic per-project `claude-<hash>` session in that directory. |
| `/studio` | Terminal router -> **Studio** | Split-screen pairing `/claude` beside a live **Preview route** viewport; opening `?port=<workspace app>` starts the Agent pane in that app's Compose directory. |
| `/files` | Terminal router -> **Files route** | Workspace-contained file browser, plain-text/`.env` editor, and Smart ZIP export. |
| `/shell` | `ttyd-mobile` -> `bash -l` in `/workspace` | Directly bookmarkable general-purpose login shell. |
| `/preview/<port>/` | Terminal router -> **Preview route** | Streaming HTTP/WebSocket proxy for detected in-container and sibling web apps. |
| `/database` | Terminal router -> `pgadmin:80` | **Database route** proxying internal pgAdmin 4. |

All paths use the same HTTP Basic credential: **username empty**, password is
`TTYD_PASSWORD`. `terminal-router` enforces the credential on the public port;
each inner `ttyd-mobile` enforces it again as defense in depth. The public port is
published on loopback only (`127.0.0.1:${HOLYCLAUDER_TERMINAL_PORT:-7681}`).
Basic auth is only base64-encoded, not encrypted. Keep the port on loopback or
put TLS / reverse-proxy authentication in front before widening the binding.

Without an argument (or with `?arg=/workspace`), `/claude` attaches the single
`claude` tmux session at `/workspace`. With `?arg=/workspace/<dir>` the
`holyclauder-claude` launcher starts or attaches a deterministic `claude-<hash>`
session (the first 12 hex digits of the resolved directory's SHA-256) whose
working directory is that project. `tmux new -A` attaches to an existing
session, so closing the browser tab and reconnecting to the same URL resumes the
same conversation.

Studio uses the same sessions without a manual `arg`. Opening
`/studio?port=<port>` resolves the port through the filtered Running Apps
inventory and fixes the Agent iframe to that app's Compose directory for the
page load, so the initially loaded `/claude` URL is what starts the per-project
session. The directory is embedded raw rather than percent-encoded because ttyd
does not decode URL arguments: encoded forms such as `%20`, `%26`, and `%2B`
are preserved and fail the launcher's directory check, and a literal `+` must
stay literal because `%2B` is not decoded. (The router's aiohttp/yarl proxy does
normalize `%2F` back to `/` before ttyd, but that is incidental and not relied
on.) Raw is therefore the robust choice. Absent, malformed, reserved, unknown,
and filtered ports, failed lookups, and directories with unsafe characters (for
example spaces or URL/HTML structural characters such as `%`, `&`, `#`, `?`,
quotes, and non-ASCII) keep the default `claude` session at `/workspace`.
Changing the preview selector does not re-point the Agent frame.

Multiple per-project sessions can coexist, and they all share the single
bind-mounted Claude config/token in `~/.claude` (`CLAUDE_CONFIG_DIR`). That
sharing means concurrent `claude` processes can update the shared state at the
same time. `tests/claude_concurrent_sessions_smoke.sh` starts two project
sessions concurrently, reloads both terminal pages concurrently, and verifies
that both sessions authenticate, that `settings.json` and any `claude-cli`
OAuth token file stay unchanged, and that `.claude.json` stays valid JSON with
its identity keys intact (issue #33). Reconnect through the matching
`/claude/?arg=...` URL rather than opening several sessions against one
directory.

## Prompted token flow

The setup scripts own the token flow:

1. Read `HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN` when it is set.
2. Otherwise prompt with hidden input. When setup arrived through
   `curl ... | bash`, stdin is at EOF, so the prompt reads from `/dev/tty`
   instead.
3. Accept a token only when it is non-empty, not `[PLACEHOLDER]`, at least
   eight characters, and contains no whitespace. The prompt retries up to three
   times.
4. Fail clearly in a non-interactive run with no usable token. Setup never
   starts with a placeholder credential.
5. Create the config directory at mode `0700`, render the settings template with
   the token substituted into `env.ANTHROPIC_AUTH_TOKEN`, then write
   `settings.json` at mode `0600` through a temporary file.

The Bash flow runs `jq`, so `jq` is a prerequisite for `setup.sh` and
`scripts/render-claude-settings.sh`. The PowerShell flow uses PowerShell's own
JSON support and needs no `jq`. The token is passed to `jq` in its environment,
never in its argv.

### Preserve on re-run

Re-running either setup script is safe. If `settings.json` already exists and
its `env.ANTHROPIC_AUTH_TOKEN` is usable, setup preserves the file unchanged.
If the file is not valid JSON, or has a placeholder/empty token, setup stops with
instructions instead of silently overwriting it.

### Rotate the token (`--reset-key` / `-ResetKey`)

To replace an existing token deliberately:

```bash
# Bash setup
HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN='<new-token>' ./scripts/setup.sh --reset-key

# Direct renderer (no clone/setup side effects)
HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN='<new-token>' \
  ./scripts/render-claude-settings.sh --dir ./data/claude --reset-key
```

On Windows use `setup.ps1 -ResetKey`, or set `HOLYCLAUDER_SETUP_RESET_KEY=1`.
After a reset, reconnect to `/claude`.

## State paths and permissions

| What | Path | Mode |
| --- | --- | --- |
| Claude config directory | `/home/dev/.claude` (host `./data/claude`) | `0700` |
| Settings (token) | `/home/dev/.claude/settings.json` | `0600` |
| Claude project state | `/home/dev/.claude/...` plus `/home/dev/.claude/.claude.json` | user |
| Plugins and marketplaces | `/home/dev/.claude/plugins` | user |

`CLAUDE_CONFIG_DIR=/home/dev/.claude` puts `.claude.json` and all Claude Code
state inside the bind mount instead of the container home. The entrypoint
creates and chowns the directory but never writes a token itself; only setup
(or `claude auth login`) writes credentials.

Check the modes with:

```bash
docker exec -u dev -e HOME=/home/dev holyclauder \
  stat -c '%a %U:%G %n' \
  /home/dev/.claude \
  /home/dev/.claude/settings.json
```

Expected: the directory is `700` and settings are `600`.

## Token contract

- **Location.** The token lives only in `settings.json` under
  `env.ANTHROPIC_AUTH_TOKEN`, inside the persisted config directory.
- **Inputs.** `HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN` (setup process environment) or
  the hidden prompt.
- **Never in** `.env`, shell argv, command logs, the image, Git, or setup
  stdout. The repository template contains `[PLACEHOLDER]` and the image's
  settings seed carries no token.
- **Non-interactive failure.** With no token and no terminal, setup exits
  non-zero with a message instead of writing a placeholder.
- **Reset.** `--reset-key` / `-ResetKey` re-prompts and replaces the token;
  without it an existing valid file is preserved.
- **Readiness, not validation.** The Dashboard checks that the settings file
  contains a usable-looking credential. It does not spend a model request to
  verify the token. Run `claude auth status --json` in `/shell` for the
  equivalent shell probe.

## Persistence

`docker-compose.yml` bind-mounts the whole Claude config directory and keeps
terminal state separate:

| Host mount (default) | Container path |
| --- | --- |
| `${HOLYCLAUDER_CLAUDE_DIR:-./data/claude}` | `/home/dev/.claude` |
| `${HOLYCLAUDER_TERMINAL_STATE:-./data/terminal}` | `/home/dev/.local/state` |
| `${HOLYCLAUDER_WORKSPACE:-./workspace}` | `/workspace` |

Therefore the token, settings, plugins, trust, and transcripts survive all of
these:

```bash
docker compose down
docker compose up -d
docker compose up -d --force-recreate
```

The host config directory is a credential store: keep it `chmod 700`, and keep
`settings.json` at `0600`. A restored config directory is a credential move, so
treat it as a secret and avoid copying it to untrusted machines.

Back up the config directory from the host:

```bash
tar -C ./data/claude -czf claude-config.tgz .
```

Do not commit the backup. The baked plugin seed is recreated automatically on a
fresh config directory; user-installed plugins and edits are preserved by the
entrypoint's merge.

## Account login (`claude auth login`)

If you prefer an interactive Anthropic account login instead of a supplied API
token, run `claude auth login` in `/shell` (or from the `/claude` session when it
prompts). The login is an OAuth-style browser flow: `claude` prints an
authorization URL, you open it on any device with a browser, and the credentials
are written into the persisted config directory. No callback port needs to be
published.

Switching between the token in `settings.json` and an account login is a
deliberate credential change. Make the change while no `claude` session is
active, or restart the sessions afterward: every project session shares the
same config/token directory, and the concurrent-start/reload smoke test in
issue #33 covers shared-state startup but not a credential-type switch made
underneath running sessions.

## Concurrent-session note

HolyClauder runs a single `ttyd` service for `/claude`, but it can host several
tmux sessions: the default `claude` session at `/workspace` plus a deterministic
`claude-<hash>` session for each valid `?arg=/workspace/<dir>` project URL.
Those sessions coexist, and because they share the single bind-mounted Claude
config/token in `~/.claude`, concurrent `claude` processes update that shared
state. The issue #33 smoke test verifies the release gate: two project sessions
started concurrently (and reloaded concurrently) both authenticate, leave
`settings.json` and any `claude-cli` OAuth token file unchanged, and leave
`.claude.json` valid with its `userID`/`machineID` identity keys intact. The
live store used for that run authenticates with the `ANTHROPIC_AUTH_TOKEN`
rendered into `settings.json` (reported by `claude auth status --json` as
`authMethod: oauth_token`) and contains no `claude-cli` OAuth refresh-token
file, so the upstream OAuth refresh-token rotation race itself is not exercised
by that store.

Reconnect through the matching `/claude/?arg=...` URL, or attach from a shell.
Use the existing session if the browser terminal is unavailable:

```bash
# default workspace session
docker exec -it -u dev -e HOME=/home/dev holyclauder tmux attach -t claude

# a project session; the name is the first 12 hex digits of sha256(resolved dir)
docker exec -it -u dev -e HOME=/home/dev holyclauder tmux attach -t 'claude-<hash>'
```

## Policy

Running the unmodified Claude Code harness headless/server-side is permitted.
Reusing its credentials in third-party software as a raw model proxy is
prohibited. Use the built-in `claude` CLI; do not extract or repurpose its
credential for another client.

## Verification status

The config persistence and token contract above are covered by the setup-script
and entrypoint tests: they assert the config directory `0700`, `settings.json`
`0600`, token substitution, preserve-on-rerun, `--reset-key`, non-interactive
failure, and plugin seeding. The session smoke suite additionally verifies that
`/claude` authenticates, starts the tmux session, and survives reconnects.

The concurrent-session auth gate is
`tests/claude_concurrent_sessions_smoke.sh`. It starts the image in a uniquely
named throwaway Compose project, copies the live credential directory into a
temporary `0700` mount (the source directory is read, never written), starts two
in-container dev servers and both project agent sessions at the same time,
reloads both terminal pages, and compares the shared credential state before and
after. Prerequisites: an already-built image (default `holyclauder:local`), a
live `./data/claude` (override with `HOLYCLAUDER_LIVE_CLAUDE_DIR`), Docker
Compose v2 with `!reset` support, and host `jq`, `sha256sum`, and `taskset`
(curl and Playwright run inside the image):

```bash
HOLYCLAUDER_IMAGE=holyclauder:local \
  taskset -c 0-3 tests/claude_concurrent_sessions_smoke.sh
```

Passing output ends with `[concurrent-session] PASS: ...` and records both tmux
session names and CWDs, both TUI renders, both `claude auth status --json`
results, and the before/after digest, mode, and JSON validity of the shared
state. The test removes its containers, networks, volumes, and temporary
credential copy.

A real account login cannot be automated without an account and a browser, so it
is not claimed by the automated tests.
