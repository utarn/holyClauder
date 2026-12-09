# Antigravity authentication and agent state

HolyGravity runs the Antigravity CLI (`agy`) inside the container behind the
`/agy` browser terminal. `agy` authenticates with Google OAuth. The container
has no desktop browser and no D-Bus session bus, so it uses the **headless
manual OAuth flow** and stores the resulting token on the bind-mounted agent
state. Once authenticated, the login survives `docker compose down`/`up` and
container recreation.

This document is the source material for docs ticket #28.

## Endpoints

| Path | Process | Notes |
| --- | --- | --- |
| `/` | Terminal router -> **Dashboard** | Authenticated landing page (setup checklist, Running Apps, Projects, navigation). Unauthenticated requests get HTTP 401. |
| `/agy` | `ttyd-mobile` -> `tmux new -A -s agy agy` | Directly bookmarkable Antigravity TUI in a persistent tmux session. |
| `/studio` | Terminal router -> **Studio** | Split-screen pairing `/agy` beside a live **Preview route** viewport. |
| `/files` | Terminal router -> **Files route** | Workspace-contained file browser, plain-text/`.env` editor, and Smart ZIP export. |
| `/shell` | `ttyd-mobile` -> `bash -l` in `/workspace` | Directly bookmarkable general-purpose login shell. |
| `/preview/<port>/` | Terminal router -> **Preview route** | Streaming HTTP/WebSocket proxy for detected in-container and sibling web apps. |
| `/database` | Terminal router -> `pgadmin:80` | **Database route** proxying internal pgAdmin 4. |

All paths use the same HTTP Basic credential: **username empty**, password is
`TTYD_PASSWORD`. `terminal-router` enforces the credential on the public port;
each inner `ttyd-mobile` enforces it again as defense in depth. The public port is
published on loopback only (`127.0.0.1:${HOLYGRAVITY_TERMINAL_PORT:-7681}`).
Basic auth is only base64-encoded, not encrypted. Keep the port on loopback or
put TLS / reverse-proxy authentication in front before widening the binding.

The tmux session is named `agy`. `tmux new -A` attaches to the existing
session, so closing the browser tab and reconnecting to `/agy` resumes the same
conversation. Only one tmux session is started deliberately: concurrent `agy`
processes can race on the token file (see below).

## Headless OAuth walkthrough

No local browser is required, and no callback port needs to be published.

1. Open `http://127.0.0.1:7681/agy` and authenticate with `TTYD_PASSWORD`
   (leave the username field empty).
2. On first start `agy` shows:

   ```text
   Welcome to the Antigravity CLI. You are currently not signed in.

   Select login method:
   > 1. Google OAuth
     2. Use a Google Cloud project
   ```

   Choose **1. Google OAuth**.
3. `agy` tries to open a browser, which does not exist in the container. It
   prints:

   ```text
   Your browser should open automatically. If not:

   https://accounts.google.com/o/oauth2/auth?access_type=offline&...
   ```

   Open that URL on any device that has a browser (your laptop or phone),
   sign in to the Google account you want to use, and approve access. The
   redirect target is `https://antigravity.google/oauth-callback`.
4. Copy the authorization code shown by Google and paste it into the `agy`
   prompt in the terminal. `agy` exchanges the code and writes the token.

If the web terminal is unavailable, attach to the **same** session rather than
starting a second `agy`:

```bash
docker exec -it -u dev -e HOME=/home/dev holygravity tmux attach -t agy
```

Starting a second `agy` instead (`docker exec -it ... agy`) invites the
concurrent-token race described below.

## State paths and permissions

| What                  | Path                                                        | Mode   |
| --------------------- | ----------------------------------------------------------- | ------ |
| OAuth token           | `~/.gemini/antigravity-cli/antigravity-oauth-token`          | `0600` |
| CLI settings          | `~/.gemini/antigravity-cli/settings.json`                    | written by `agy` |
| Other agent state     | `~/.gemini/...` (config, projects, conversation data)        | user   |

Check them with:

```bash
docker exec -u dev -e HOME=/home/dev holygravity \
  stat -c '%a %U:%G %n' \
  /home/dev/.gemini \
  /home/dev/.gemini/antigravity-cli \
  /home/dev/.gemini/antigravity-cli/antigravity-oauth-token
```

Expected token mode is `600`. The entrypoint creates `~/.gemini` and
`~/.gemini/antigravity-cli` with mode `0755` and never creates a token itself;
only `agy` writes the token.

The container has no D-Bus session bus, so `agy` cannot reach the Desktop
Secret Service and falls back to the file store. **The token file is
authoritative.** Do not delete it while the session is running.

## Persistence

`docker-compose.yml` stores agent state and terminal state separately:

| Host mount (default)                      | Container path          |
| ----------------------------------------- | ----------------------- |
| `gemini` Docker named volume (`HOLYGRAVITY_AGENT_DIR`) | `/home/dev/.gemini`     |
| `${HOLYGRAVITY_TERMINAL_STATE:-./data/terminal}` | `/home/dev/.local/state` |
| `${HOLYGRAVITY_WORKSPACE:-./workspace}`    | `/workspace`            |

Therefore the token and settings survive all of these:

```bash
docker compose down
docker compose up -d
docker compose up -d --force-recreate
```

The `gemini` volume is Docker-managed. If you override `HOLYGRAVITY_AGENT_DIR`
with a host path, set that directory to `chmod 700`; the token inside is
`0600`.

Back up the `gemini` named volume if you want to preserve the login. Restoring
it to another machine is equivalent to moving the credential, so treat it as a
secret.

## Alternatives to browser OAuth

These are supported by `agy` and can be used for automation:

### `GEMINI_API_KEY`

Set `GEMINI_API_KEY` in the container environment and select the Gemini
provider in `~/.gemini/antigravity-cli/settings.json`:

```json
{
  "modelProvider": "gemini"
}
```

For Compose, add `GEMINI_API_KEY` to the service `environment` (or an
`env_file`) and recreate the container. Do not bake the key into the image.

### Application Default Credentials (ADC)

Set `AGY_ADC_AUTH=true` and provide ADC through the usual Google mechanism,
for example `GOOGLE_APPLICATION_CREDENTIALS` pointing at a service-account
file mounted into the container. `agy` then uses ADC instead of the interactive
OAuth token.

There is **no environment variable for an OAuth token**. The token is read
from the file path above; `GEMINI_API_KEY` and ADC are separate auth modes.

## Concurrent-token bug and recovery

Upstream `agy` has a known race: concurrent `agy` processes can overwrite the
token file with `{"token": null}`. HolyGravity mitigates this by launching a
single tmux session (`agy`) from a single `ttyd` service. Do not run a second
`agy` in the same agent home.

If the token is corrupted or you see repeated "not signed in" prompts:

1. Stop extra `agy` processes. Inside the container:
   `tmux list-sessions` should show only `agy`; detach other clients.
2. Remove the invalid token:
   `rm -f ~/.gemini/antigravity-cli/antigravity-oauth-token`
3. Reconnect to `/agy` and repeat the headless OAuth walkthrough.

## `agy --remote-control`

`agy` supports `--remote-control` to create a remote connection for the CLI
session on startup (and `--remote-agent` for running conversations on remote
agents). These flags are not enabled by default because they change where
conversation execution and credentials live. If you enable remote agents,
review Google's terms and your organization's policy first.

## Policy

Running the unmodified Antigravity harness headless/server-side is permitted.
Reusing its OAuth tokens in third-party software as a raw model proxy is
prohibited. Use the built-in `agy` CLI; do not extract the token for other
clients.

## Verification status

The state and persistence contract above is covered by
`tests/agy_session_smoke.sh`: it writes a sentinel file and a **dummy** token
at the documented path with mode `0600`, then verifies survival across
`docker compose down`/`up` and `--force-recreate`. It also verifies the
`/agy` WebSocket session and tmux state.

A real Google OAuth round-trip cannot be automated without a Google account
and a browser, so it is **not** claimed by the automated tests. The headless
flow is verified interactively: without a token, `agy` presents
"Google OAuth" and prints the authorization URL instead of requiring a local
browser callback.
