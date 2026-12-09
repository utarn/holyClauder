# Claude Code install, auth, and user-state persistence

Research asset for wayfinder ticket #3, "Pin Claude Code install and map auth/user-state persistence".

Date: 2026-12-09. Target: Debian amd64 image that reproduces HolyGravity's browser-first dev container with Claude Code in place of Antigravity.

All commands below were run with dummy credentials only. No real API token, OAuth token, or credential file is reproduced in this document. Secret-bearing values are redacted as `[REDACTED]`.

## Decision summary

1. Install with the **native installer** as the non-root `dev` user:
   `curl -fsSL https://claude.ai/install.sh | bash -s latest`.
   It resolves the latest channel at build time, verifies the SHA-256 from Anthropic's signed manifest, writes the binary under `~/.local/share/claude/versions/<version>`, and creates the `~/.local/bin/claude` symlink. A clean Debian 12 build as `dev` resolved **2.1.340**, exactly matching the authoring machine.
2. Record the resolved version **and binary SHA-256** in the image, and assert at build time that `claude --version` equals `<version> (Claude Code)` and that the launcher resolves to the matching `versions/<version>` binary.
3. Disable runtime updates with `DISABLE_AUTOUPDATER=1` and `DISABLE_UPDATES=1`. To pin the exact version at runtime as well, put `requiredMinimumVersion` and `requiredMaximumVersion` in `/etc/claude-code/managed-settings.json`; Claude Code refuses to start outside that range.
4. Persist `~/.claude` as a directory (host path under `data/claude`) and set `CLAUDE_CONFIG_DIR=/home/dev/.claude` so `~/.claude.json` lands inside the persisted directory, as Anthropic's dev-container guidance recommends. Do not mount individual mutable files if you can avoid it.
5. Keep baked plugins **outside** the mounted `~/.claude` directory and load them with `CLAUDE_CODE_PLUGIN_DIRS=/opt/.../plugins`. A whole-directory mount cannot hide them. Tested: a baked plugin root appeared as `<name>@inline`, `Status: loaded`, with the env var set and disappeared without it.
6. Dashboard readiness probe: `claude auth status --json` from `HOME=/home/dev`. Exit 0 means a credential is configured; exit 1 means none is. It does not validate the token and does not call the model. Treat it as a "configured" probe, not a "valid" probe.

## Evidence base

Primary sources fetched on 2026-12-09:

- <https://code.claude.com/docs/en/setup> (system requirements, native install, version pinning, auto-update)
- <https://code.claude.com/docs/en/settings> (settings locations, `~/.claude.json`, `CLAUDE_CONFIG_DIR`)
- <https://code.claude.com/docs/en/claude-directory> (full file inventory and application data)
- <https://code.claude.com/docs/en/authentication> (credential precedence and storage)
- <https://code.claude.com/docs/en/devcontainer> (persisting auth/settings across rebuilds)
- <https://code.claude.com/docs/en/env-vars> (update, config-dir, and plugin-dir variables)
- <https://code.claude.com/docs/en/cli-reference> (`claude auth status` exit semantics)
- <https://code.claude.com/docs/en/plugins/loading>, <https://code.claude.com/docs/en/plugins/create> (plugin origins and session-only plugin dirs)
- <https://code.claude.com/docs/en/settings-reference> (`requiredMinimumVersion`, `requiredMaximumVersion`, global config)
- <https://code.claude.com/docs/en/legal-and-compliance> and <https://raw.githubusercontent.com/anthropics/claude-code/main/LICENSE.md> (license)
- <https://claude.ai/install.sh> (installer script), <https://downloads.claude.ai/claude-code-releases/latest>, and the release manifest
- npm registry metadata for `@anthropic-ai/claude-code`

Local verification:

- Authoring machine: native `claude` 2.1.340 at `~/.local/bin/claude -> ~/.local/share/claude/versions/2.1.340`; glibc 2.34.
- Clean `debian:12` container, non-root `dev` user: native installer resolved 2.1.340, binary SHA-256 `cbb5466c580f0d0dbff671571eba215867736d43af8e7b894446fd4393aac5b4` (identical to the 2.1.340 `linux-x64` manifest checksum), `claude doctor` reported `Running: native (2.1.340)`, `Config install method: native`, and `Auto-updates: disabled (set by env: DISABLE_AUTOUPDATER)`.
- Probe matrix and plugin-dir tests are reproduced in the relevant sections below.

## 1. Install method

### Native installer vs npm

| Aspect | Native installer | npm global install |
| --- | --- | --- |
| Documented status | Recommended path on macOS/Linux/WSL | Supported alternative |
| Command | `curl -fsSL https://claude.ai/install.sh \| bash` | `npm install -g @anthropic-ai/claude-code@latest` |
| Runtime requirement | Bash + `curl` or `wget`; `jq` and `zstd` optional | Node.js 22 or later for npm itself; binary runs without Node |
| Artifact | Standalone native binary | Same native binary pulled through per-platform optional dependency; `bin/claude.exe` shim |
| Paths | `~/.local/bin/claude` -> `~/.local/share/claude/versions/<version>` | npm global prefix; binary linked by postinstall |
| Self-update | Background auto-update by default; can be disabled | Background updater runs npm; can fail if global dir is not writable |
| Image impact | No Node/npm ownership or cache concerns; one download | Adds npm cache/prefix and a global install; needs Node 22+ in the image |
| Observed latest, 2026-12-09 | 2.1.340 (`downloads.claude.ai/claude-code-releases/latest`) | 2.1.337 (`@anthropic-ai/claude-code` npm `latest` at query time) |

The native installer is preferred for this image for three reasons: it matches the authoring machine, it does not require Node just to install or update, and it was verified end-to-end as `dev` on Debian 12. Native also had the newer release on the query date (npm lagged).

Installer behavior, from the fetched `install.sh`:

- Parses one optional target argument: `stable`, `latest`, or a full version such as `2.1.89`.
- Resolves `/claude-code-releases/latest` at install time, validates the returned value looks like a version, downloads `manifest.json`, and verifies the platform binary's SHA-256 before executing it.
- Uses `zstd` if present and a compressed artifact is listed; otherwise downloads the plain binary.
- Detects `linux-x64`, `linux-arm64`, and musl variants. On Debian it selects `linux-x64`.
- Downloads through `~/.claude/downloads`, then runs the downloaded binary's `claude install <target>` command, which creates the launcher and shell integration.
- Refuses `sudo` from a regular user; plain root or direct non-root use is supported. The installer prints a warning if `~/.local/bin` is not on `PATH`.
- The script says the install step needs roughly 512 MB of free memory.

### Recommended build recipe

Run the installer as `dev` with an explicit `HOME` and a non-updating environment. The `DISABLE_AUTOUPDATER` variable does not block `claude install`, so it is safe during build.

```dockerfile
ARG CLAUDE_CHANNEL=latest
# ... create the non-root dev user and ensure curl/ca-certificates exist ...

USER dev
ENV HOME=/home/dev
RUN env HOME=/home/dev DISABLE_AUTOUPDATER=1 bash -o pipefail -c \
      "curl -fsSL https://claude.ai/install.sh | bash -s ${CLAUDE_CHANNEL}"
```

Notes:

- `latest` is the default and resolves the newest release at build time. To make a build reproducible later, pass a version instead, for example `--build-arg CLAUDE_CHANNEL=2.1.340`; the script's syntax is `bash -s <stable|latest|VERSION>`.
- `jq` and `zstd` are optional. If present they speed up manifest parsing and enable the compressed artifact; the installer has shell fallbacks.
- The base image must have `curl` (or `wget`) and CA certificates. HolyGravity's Debian base already installs `curl`, `jq`, `xz-utils`, and CA certificates.
- Keep `/home/dev/.local/bin` on `PATH` for non-login and login shells. HolyGravity already prepends it in the image `PATH`; verify it for `runuser`, s6 services, and `docker exec`.
- `claude install latest` writes `~/.claude/settings.json` containing `{"autoUpdatesChannel":"latest"}` and writes `"installMethod":"native"` into `~/.claude.json`. If setup later renders a settings file, render it after installation so this generated file does not overwrite the rendered one.

### Record and assert the resolved version

`claude --version` prints exactly `<version> (Claude Code)`, for example `2.1.340 (Claude Code)`, and exits 0. The launcher is a symlink whose target basename is the version. Record both the version and the binary hash so the exact artifact is auditable.

```dockerfile
USER root
RUN set -eux; \
    v="$(runuser -u dev -- env HOME=/home/dev /home/dev/.local/bin/claude --version)"; \
    case "$v" in *" (Claude Code)") ;; *) echo "unexpected claude --version: $v" >&2; exit 1 ;; esac; \
    ver="${v%% *}"; \
    bin="$(readlink -f /home/dev/.local/bin/claude)"; \
    test -x "$bin"; \
    test "$(basename "$bin")" = "$ver"; \
    sha="$(sha256sum "$bin" | cut -d' ' -f1)"; \
    mkdir -p /usr/local/share/holyclauder; \
    jq -n --arg v "$ver" --arg sha "$sha" --arg path "$bin" \
      '{version:$v,sha256:$sha,path:$path}' \
      > /usr/local/share/holyclauder/claude-version.json; \
    cat /usr/local/share/holyclauder/claude-version.json
```

This is a real assertion, not just recording:

- `claude --version` must succeed.
- The output must end in ` (Claude Code)`.
- The first token must equal the resolved symlink's basename.
- The binary must be executable.

For a pinned build (`CLAUDE_CHANNEL=<version>`), additionally hard-code the expected version and, if desired, the expected manifest SHA-256 as build `ARG`s and compare. For a `latest` build, assert internal consistency and record the outcome; the version is expected to drift between builds. If the release pipeline wants an OCI label for the exact version, derive it from the recorded file in the pipeline rather than trying to interpolate a runtime `RUN` result into a `LABEL`.

### Disable runtime auto-update and pin the version

There are two layers. Use both for an immutable image.

1. **Environment variables.** `DISABLE_AUTOUPDATER=1` stops the background check but leaves manual `claude update` and `claude install` working. `DISABLE_UPDATES=1` blocks all update paths, including manual ones. Set them in the final image after any build-time plugin installation:

   ```dockerfile
   ENV DISABLE_AUTOUPDATER=1 \
       DISABLE_UPDATES=1
   ```

   The docs also allow `"env": {"DISABLE_AUTOUPDATER": "1"}` in `settings.json`; a shell/process environment variable is simpler here because the runtime settings file is bind-mounted and generated at setup. Both forms were verified with `claude doctor`: it reported `Auto-updates: disabled (set by env: DISABLE_AUTOUPDATER)`.

2. **Managed settings for version enforcement.** Claude Code reads `/etc/claude-code/managed-settings.json` on Linux at the highest precedence. `requiredMinimumVersion` and `requiredMaximumVersion` make Claude Code exit at startup when the running version is outside the range; they are `Managed`-scope keys. Write the resolved version into the file after installation:

   ```dockerfile
   RUN set -eux; \
       ver="$(jq -r .version /usr/local/share/holyclauder/claude-version.json)"; \
       mkdir -p /etc/claude-code; \
       jq -n --arg v "$ver" \
         '{env:{DISABLE_AUTOUPDATER:"1",DISABLE_UPDATES:"1"},
           requiredMinimumVersion:$v,requiredMaximumVersion:$v}' \
         > /etc/claude-code/managed-settings.json
   ```

   Verified behavior in the Debian 12 test container: with `requiredMinimumVersion: "9.9.9"`, `claude -p "hi"` exited 1 before any model request and printed:

   ```text
   Claude Code 2.1.340 is older than the minimum version required by your organization (9.9.9).
   Update Claude Code using your organization's approved method, then try again. If automatic updates are available, `claude update` may also work.
   ```

   With the range set to `2.1.340` to `2.1.340`, `claude auth status --json` still ran normally (it returned exit 1 only because that test container had no credential).

Ordering warning: `DISABLE_UPDATES=1` blocks `claude install`, which the bootstrap installer uses. Do not set it before the installer. Likewise, if ticket #4 installs plugins with a command that consults the updater, write the managed settings file after those steps or unset `DISABLE_UPDATES` for that `RUN`.

### Binary and state paths

| Path | Purpose |
| --- | --- |
| `/home/dev/.local/bin/claude` | Launcher symlink managed by the native installer |
| `/home/dev/.local/share/claude/versions/<version>` | Standalone executable; installer keeps the current and up to two newest versions on a machine |
| `/home/dev/.claude/` | Configuration directory: `settings.json`, `.credentials.json`, `plugins/`, `projects/`, `history.jsonl`, `skills/`, `sessions/`, caches, logs |
| `/home/dev/.claude.json` | Global app state: account details, personal MCP servers, per-project state including trust, onboarding flags, `installMethod`, UI toggles. Moves to `$CLAUDE_CONFIG_DIR/.claude.json` when `CLAUDE_CONFIG_DIR` is set |
| `/home/dev/.claude/downloads/` | Installer download staging (transient) |
| `/home/dev/.cache/claude/staging/`, `/home/dev/.local/state/claude/locks/` | Native install/update staging and locks (transient) |
| `/etc/claude-code/managed-settings.json` | Optional managed policy (no secrets) |

The binary is under `~/.local/share`, not under `~/.claude`, so a directory mount over `~/.claude` does not hide it. That is useful for the persistence layout.

### Runtime requirements: glibc, fonts, terminal

- **Supported OS:** docs list Debian 10+, Ubuntu 20.04+, macOS 13+, and Alpine 3.19+. The Debian 12 target is well inside support.
- **glibc:** The 2.1.340 `linux-x64` binary's dynamic dependencies are only the glibc family (`libc`, `libm`, `libpthread`, `librt`, `libdl`) plus the dynamic loader. Its highest referenced symbol version is `GLIBC_2.26`; Debian 12 ships glibc 2.36. The authoring machine's glibc 2.34 also runs it. No extra shared libraries are required.
- **Search:** `claude doctor` reports `Search: OK (bundled)`; ripgrep is bundled, so the image does not need a separate `rg` package for Claude's search.
- **Fonts:** No server-side font package is documented as required. The CLI renders through the terminal; the browser terminal (ttyd/xterm.js) supplies the client-side font. A UTF-8 locale is needed for box drawing and Unicode output. HolyGravity already sets `LANG=C.UTF-8` and `LC_ALL=C.UTF-8`; keep that.
- **Terminal:** Anthropic's terminal guide states Claude Code "works in any terminal without configuration." ANSI escape support is the practical requirement. Inside tmux, Shift+Enter and notification passthrough need configuration; the docs give:

  ```tmux
  set -g allow-passthrough on
  set -g focus-events on
  set -s extended-keys on
  set -as terminal-features 'xterm*:extkeys'
  ```

  `allow-passthrough` needs tmux 3.3 or newer; HolyGravity builds tmux 3.8. The Shift+Enter behavior needs the last two lines plus a detach/attach and restart of Claude Code.

### License and redistribution implications

- Claude Code is proprietary Anthropic software. The GitHub `LICENSE.md` says: "© Anthropic PBC. All rights reserved. Use is subject to Anthropic's Commercial Terms of Service." The npm package declares `"license": "SEE LICENSE IN README.md"`; there is no open-source license grant.
- Anthropic's legal page says use is governed by the Commercial Terms of Service for Team, Enterprise, and API users, or the Consumer Terms for Free/Pro/Max/Ultra users.
- The same page sets conditions on preinstalling or running Claude Code in a product or service (including hosted sandboxes and agent infrastructure):
  - the binary must not be modified;
  - the customer may not pay for, resell, or intermediate Claude usage on end users' behalf;
  - each end user must authenticate with their own Anthropic API key, Claude subscription credentials, or third-party inference credential;
  - the Claude Code and Anthropic names/logos may not be used as part of the product name, logo, or in a way implying endorsement.
- Practical implications for this image:
  - Do not bake a shared `ANTHROPIC_AUTH_TOKEN`, API key, or `.credentials.json` into the image. The prompted per-user token at setup is consistent with the "each end user authenticates with their own credential" condition.
  - Do not patch or wrap the binary in a way that removes or restricts built-in authentication methods.
  - Publishing a public image that preinstalls Claude Code should be reviewed against the Commercial Terms before ticket #11; private/internal use by authorized users under the operator's existing Anthropic agreement is a different case. This document is not legal advice.

## 2. State that must persist, and which files carry secrets

Anthropic's dev-container guidance is the clearest statement of the persistence boundary: authentication token, user settings, and session history live under `~/.claude`; account details, personal MCP servers, and per-project trust live in `~/.claude.json` outside that directory. Without `CLAUDE_CONFIG_DIR`, `~/.claude.json` stays in the home directory and is discarded on rebuild, "along with its record that you completed setup."

### Inventory

| Path | What it holds | Persist across recreation? | May contain secrets? | Recommended mode |
| --- | --- | --- | --- | --- |
| `~/.claude/settings.json` | User settings: permissions, hooks, `env` (including `ANTHROPIC_AUTH_TOKEN` in this design), model defaults, `enabledPlugins`, `extraKnownMarketplaces` | **Yes** (required) | **Yes**, if a token or key is in `env` | `0600` file; parent `0700`. Anthropic does not mandate a mode; `0600` is appropriate because of the token |
| `~/.claude.json` or `$CLAUDE_CONFIG_DIR/.claude.json` | Global app state: account details, personal MCP servers, per-project state and trust, onboarding completion, `installMethod`, UI toggles | **Yes** (required for trust/onboarding/MCP) | Sensitive: account identifiers, project paths, MCP `env` values may include credentials | `0600` recommended; observed `0664` on the authoring machine |
| `~/.claude/.credentials.json` | OAuth/API login credentials. Linux storage location documented as mode `0600` | **Yes**, if OAuth login is used; not needed for the pure `ANTHROPIC_AUTH_TOKEN` flow | **Yes** | `0600` (documented) |
| `~/.claude/plugins/` | `installed_plugins.json`, `known_marketplaces.json`, `cache/`, `marketplaces/`, `data/`, `store/` | **Yes** for user-installed plugins, marketplace state, and plugin data | Plugin configuration/data may include credentials | Directories `0700`, files `0600` |
| Per-project trust in `~/.claude.json` (`projects["<path>"].hasTrustDialogAccepted`) | Whether the workspace trust dialog was accepted | **Yes**, to avoid re-trusting `/workspace` after recreation | No (but path metadata is sensitive) | Covered by `~/.claude.json` mode |
| Onboarding flags in `~/.claude.json` (`hasCompletedOnboarding`, `lastOnboardingVersion` observed) | First-launch setup completion | **Yes**, to avoid repeating onboarding. `/logout` resets first-launch setup | No | Covered by `~/.claude.json` mode |
| `~/.claude/projects/<project>/` | Session transcripts, tool results, subagent state, memory | Optional; needed to keep conversations and auto memory | **Yes**; transcripts are plaintext and can contain file contents, command output, and credentials printed by tools | `0700` dirs, `0600` files |
| `~/.claude/history.jsonl`, `file-history/`, `session-env/`, `tasks/`, `jobs/`, `daemon/`, `shell-snapshots/` | Prompt history, file snapshots, task/background-session state | Optional; `jobs/` and `daemon/` are documented state files to keep if background sessions matter | History and snapshots can contain secrets | `0700`/`0600` |
| `~/.claude/skills/`, `rules/`, `agents/`, `commands/`, `output-styles/`, `themes/`, `keybindings.json` | User customizations | Optional but user-visible | Generally no | `0755` dirs / `0644` files |
| `~/.claude/downloads/`, `cache/`, `debug/`, `logs/`, `image-cache/`, `.last-update-result.json` | Installer/download/cache/log data | No; safe to discard | Logs may contain sensitive text | Discard |
| `~/.local/share/claude/versions/<version>`, `~/.local/bin/claude` | Claude Code binary and launcher | Baked into image; not user state | No | `0755` |
| `~/.cache/claude/staging/`, `~/.local/state/claude/locks/` | Native install/update staging and locks | No; transient | No | Discard |
| `/etc/claude-code/managed-settings.json` | Optional managed policy and version range | Baked into image | No | `0644` |

The docs explicitly say not to delete `~/.claude.json`, `~/.claude/settings.json`, or `~/.claude/plugins/`: they hold account details, preferences, and installed plugins. They also list `.credentials.json`, `agent-memory/`, `jobs/`, and `daemon/` as state files to keep.

### Secrets handling

- The credential file is the only one Anthropic documents with a required mode: `.credentials.json` is `0600` on Linux.
- `settings.json` is not documented to require `0600`, but in this design it contains a live `ANTHROPIC_AUTH_TOKEN`, so setup should create it `0600` and owned by the runtime user. The authoring machine's `settings.json` was `0644` while containing tokens, which is exactly the situation to avoid.
- `~/.claude.json` is not a credential file, but it holds account details and MCP server definitions whose `env` blocks may contain keys. Treat it as sensitive and `0600`.
- Bind mounts preserve the host file mode. The setup script must create the host file with the final mode, not rely on the container entrypoint to chmod it. HolyGravity's pattern of chowning only mount roots, never recursively rewriting contents, should be followed.
- Never bake `settings.json` with a real token, `.credentials.json`, `~/.claude.json`, transcripts, or plugin data into the image.

## 3. Readiness probe without a paid model request

### Command

Run from the `dev` user's home so project settings cannot influence the result, and with the same `HOME`/`CLAUDE_CONFIG_DIR` the container uses:

```bash
cd /home/dev
HOME=/home/dev claude auth status --json
```

`claude auth status` is documented to exit **0 if logged in** and **1 if not**. `--json` is the default; `--text` produces human-readable output. The JSON includes `loggedIn`, `authMethod`, `apiProvider`, `configDirectory`, and (from v2.1.318) `loginExpiresAt`.

### Exact output observed on 2.1.340

No credential configured:

```json
{
  "loggedIn": false,
  "authMethod": "none",
  "apiProvider": "firstParty",
  "analyticsDisabled": false,
  "projectsDirectory": "/home/dev/.claude/projects",
  "configDirectory": "/home/dev/.claude",
  "loginExpiresAt": null,
  "consoleProfileSignInOffered": true
}
```

Exit code: **1**. Text form: `Not logged in. Run claude auth login to authenticate.`

A non-empty `ANTHROPIC_AUTH_TOKEN`, whether exported in the process environment or set under `env` in `~/.claude/settings.json`:

```json
{
  "loggedIn": true,
  "authMethod": "oauth_token",
  "apiProvider": "firstParty",
  "analyticsDisabled": false,
  "projectsDirectory": "/home/dev/.claude/projects",
  "configDirectory": "/home/dev/.claude",
  "loginExpiresAt": null,
  "consoleProfileSignInOffered": true
}
```

Exit code: **0**. Text form with a token and no base URL: `Auth token: ANTHROPIC_AUTH_TOKEN`. If `ANTHROPIC_BASE_URL` is set, a second line reports it.

An `ANTHROPIC_API_KEY` instead produces `loggedIn: true`, `authMethod: "api_key"`, and an extra `apiKeySource: "ANTHROPIC_API_KEY"` field, exit 0. The documented `authMethod` values are `none`, `claude.ai`, `oauth_token`, `api_key`, `api_key_helper`, and `third_party`.

Empty or whitespace-only tokens count as no credential: `loggedIn: false`, `authMethod: "none"`, exit 1.

### Semantics and caveats

- **It does not validate the token.** A dummy token with `ANTHROPIC_BASE_URL=https://example.invalid` returned exit 0. This is a presence/configuration probe, not proof that the token is accepted by the provider. A true validity check would require an API request and is out of scope for a no-cost dashboard probe.
- **It does not spend a model request.** It completed with a dummy token and an unreachable base URL (`https://example.invalid`), confirming that it does not validate the credential against the provider. For readiness purposes it is a local configuration check.
- **It does not distinguish bearer token from real OAuth.** On 2.1.340, `ANTHROPIC_AUTH_TOKEN` reports `authMethod: "oauth_token"`. Key readiness off `loggedIn` and the exit code, not the literal `authMethod`.
- **It reads `env` from `settings.json`.** Verified with a temp `HOME` whose only credential was `settings.json` `env.ANTHROPIC_AUTH_TOKEN`; the probe returned exit 0 without the variable being exported. That matches the planned setup-rendered settings file.
- **Side effect:** `claude auth status` creates `~/.claude.json` (or `$CLAUDE_CONFIG_DIR/.claude.json`) and a backup if missing, even when not logged in. This is harmless and actually initializes global state, but the dashboard should not treat the file's creation as onboarding completion.
- **Do not use `claude -p` for readiness.** It can spend a model request.
- **Do not use `claude doctor` as the dashboard probe.** It performs network connectivity checks to Anthropic endpoints, reports warnings with exit code 0, and is more expensive than a local status check. It is useful in image smoke tests for install/update verification.
- **Version readiness** is separate: `claude --version` exits 0 and prints `<version> (Claude Code)`. Assert the exact string against `/usr/local/share/holyclauder/claude-version.json`. A session-level version check is enforced by the managed `requiredMinimumVersion`/`requiredMaximumVersion` pair.

Suggested dashboard logic:

```bash
if HOME=/home/dev claude auth status --json >/tmp/claude-auth.json 2>/dev/null; then
    jq -e '.loggedIn == true' /tmp/claude-auth.json >/dev/null
else
    # exit 1 from auth status means "no credential configured"
    false
fi
```

If the checklist also wants to distinguish "settings file has a non-empty token" from "some other credential source", read only the key names/length, never log the value:

```bash
jq -e '(.env.ANTHROPIC_AUTH_TOKEN // "") | length > 0' /home/dev/.claude/settings.json
```

## 4. Recommended persistence and mount layout

### Why a naive whole-directory mount is wrong

A single bind mount at `/home/dev/.claude` hides everything baked at that path in the image, including `~/.claude/plugins`. If baked plugin code and install records live only at `/home/dev/.claude/plugins`, mounting an empty host directory over `~/.claude` makes them disappear. At the same time, mounting only individual files is fragile: Claude Code rewrites `~/.claude.json` frequently (it keeps backups in `~/.claude/backups/`) and may use replace-by-rename, which can fail against a single-file bind mount. Several plugin state files and directories would need separate mounts.

Anthropic's own dev-container guidance points to the supported shape: mount a volume at `~/.claude` and set `CLAUDE_CONFIG_DIR` to the same path so `~/.claude.json` moves inside the volume. We add a staging location for baked plugins outside the mount.

### Recommended layout: persisted directory plus image-staged plugins

Image build (before the final update-disabling environment):

```dockerfile
# Baked plugin roots are a folder of plugins. Each immediate subdirectory
# contains .claude-plugin/plugin.json and its components.
COPY --chown=dev:dev plugins/ /usr/local/share/holyclauder/plugins/

ENV CLAUDE_CONFIG_DIR=/home/dev/.claude \
    CLAUDE_CODE_PLUGIN_DIRS=/usr/local/share/holyclauder/plugins
```

The binary remains at `/home/dev/.local/share/claude/versions/<version>` and the launcher at `/home/dev/.local/bin/claude`, outside the mounted directory, so both stay visible.

Compose mounts:

```yaml
services:
  holyclauder:
    volumes:
      # All Claude Code user state: settings, credentials, plugins, projects,
      # history, and (because CLAUDE_CONFIG_DIR is set) .claude.json.
      - ${HOLYCLAUDER_CLAUDE_DIR:-./data/claude}:/home/dev/.claude

      # Optional: keep the settled single-file settings mount as a nested
      # mount over the directory. The host file must exist before compose up.
      - ${HOLYCLAUDER_CLAUDE_DIR:-./data/claude}/settings.json:/home/dev/.claude/settings.json
```

Setup script responsibilities:

1. `mkdir -p data/claude; chmod 700 data/claude` and chown to the runtime `PUID:PGID` used by the container.
2. Render `data/claude/settings.json` with the prompted `ANTHROPIC_AUTH_TOKEN` using `umask 077` or `install -m 0600`, then chown to `PUID:PGID`. Do not bake the token.
3. Optionally preseed workspace trust in `data/claude/.claude.json`:
   `projects["/workspace"].hasTrustDialogAccepted = true`. Anthropic documents this key and the manual-setting workaround. Do not preseed `hasCompletedOnboarding`; it is observed but undocumented, and the first interactive launch may still show setup.
4. Do not recursively chown the data directory on every start. Chown only the mount root, matching HolyGravity's existing entrypoint behavior.
5. If retaining the nested single-file settings mount, create the host file before `docker compose up`; otherwise Docker may create a directory at that host path.

Why this satisfies the constraints:

- **Persistence:** settings, `.credentials.json`, `~/.claude.json`, plugins, project trust, onboarding, and transcripts all live under the mounted directory.
- **Baked plugins visible:** `CLAUDE_CODE_PLUGIN_DIRS` points at an image-owned path outside `~/.claude`. The mount cannot hide it.
- **Binary visible:** the launcher and versioned binary are under `~/.local`, not `~/.claude`.
- **`~/.claude.json` inside the volume:** setting `CLAUDE_CONFIG_DIR=/home/dev/.claude` relocates it to `$CLAUDE_CONFIG_DIR/.claude.json`; verified locally. This avoids a separate single-file mount for the most frequently rewritten state file.
- **User-installed plugins persist:** their install records and cache live under `data/claude/plugins` and are not shadowed by an image path.

### Baked-plugin visibility, verified

`CLAUDE_CODE_PLUGIN_DIRS` is documented as a colon-separated list of absolute plugin directories loaded the way `--plugin-dir` loads them, for the session. A folder containing plugin subdirectories is supported (v2.1.265+); each immediate subfolder with `.claude-plugin/plugin.json` loads as a separate plugin. Requires v2.1.280+; the image version is 2.1.340.

Test in the Debian 12 test image:

```bash
CLAUDE_CODE_PLUGIN_DIRS=/home/dev/baked-plugins claude plugin list
```

Output included:

```text
Session-only plugins (--plugin-dir / --plugin-url):

  ❯ demo@inline
    Version: 1.0.0
    Path: /home/dev/baked-plugins/demo
    Status: ✔ loaded
```

Without the environment variable, `demo@inline` was absent; only built-in plugins remained. This confirms the mechanism works and that the plugin is not read from `~/.claude`.

Caveats to hand to ticket #5:

- These plugins are session-only `@inline` plugins. They load in every session because the env var is set in the image, but they are not written into `installed_plugins.json`, do not appear as marketplace installs, and do not show the `userConfig` dialog. If the product requires baked plugins to appear under Installed with marketplace IDs, or to support per-user `userConfig`, stage/copy them into `data/claude/plugins` instead (copy-if-absent, following HolyGravity's `seed-agy-skills.sh` pattern) and accept that image updates need re-seeding.
- `CLAUDE_CODE_PLUGIN_DIRS` can be disabled by managed settings, and project/local settings cannot set it. Setting it in the image environment is the right scope.
- Plugin dependencies and LSP behavior under `@inline` loading need verification in ticket #4/#5.

### Alternative: individual file mounts (not recommended)

If the single-file `settings.json` mount must be the only directory-level exception and a whole-directory mount is rejected, the fallback is:

- mount `settings.json` as a file (`0600`);
- mount `~/.claude.json` as a file (`0600`);
- mount `.credentials.json` as a file (`0600`, if OAuth is used);
- mount `plugins/data`, `plugins/cache`, `plugins/marketplaces`, `installed_plugins.json`, and `known_marketplaces.json` individually;
- optionally mount `projects/`, `history.jsonl`, `file-history/`, `skills/`, and other user state.

This keeps baked `~/.claude/plugins` visible only if the plugin directory itself is not mounted. It has three practical problems:

1. `~/.claude.json` and `.credentials.json` are writable state that Claude Code may replace atomically; a single-file bind mount may reject the rename. This is untested here and should be smoke-tested if chosen.
2. Runtime-installed plugins write both cache files and install records; persisting only part of that set leaves broken installs after recreation.
3. Losing `~/.claude.json` loses project trust, personal MCP servers, onboarding completion, and `installMethod`.

For those reasons, the directory mount plus `CLAUDE_CONFIG_DIR` plus staged plugin dirs is the recommended layout.

## Unresolved questions and follow-ups

1. **Token validity vs presence.** `claude auth status` is local and does not validate a token. A true validity probe requires an API call, which would spend quota or require a non-model endpoint. The dashboard should label the check "configured", not "verified".
2. **Single-file bind semantics.** If the settled single-file `settings.json` mount is retained, verify in a container that Claude Code's own settings rewrites (for example `/config` changes) take effect and survive recreation. The directory mount already covers this; the nested file mount is redundant and should be tested rather than assumed.
3. **Onboarding preseed.** `hasCompletedOnboarding` and `lastOnboardingVersion` were observed in the authoring machine's `~/.claude.json`, but Anthropic does not document them as settable. Do not preseed them without a smoke test; workspace trust is documented and can be preseeded.
4. **Baked plugin semantics.** `CLAUDE_CODE_PLUGIN_DIRS` gives visible, loaded, session-only `@inline` plugins. Whether the product needs Installed/marketplace semantics, plugin dependencies, userConfig, or LSP setup is a ticket #4/#5 decision. If so, seed baked plugins into `data/claude/plugins` with a copy-if-absent, upgrade-aware seeder.
5. **Public image publication.** Anthropic's Commercial Terms conditions on preinstalling Claude Code need legal/product review before publishing a public image (ticket #11). A private image for authorized users, with per-user prompted credentials and an unmodified binary, is the safer interpretation. This research is not legal advice.
6. **Version drift.** `latest` moves. The build records the resolved version and hash, and the managed version range enforces that exact version at runtime. Decide whether release builds should pin `CLAUDE_CHANNEL` to a version for reproducibility or keep resolving `latest`.

## Source notes

- Native install, requirements, auto-update, specific-version install, binary paths, integrity: <https://code.claude.com/docs/en/setup>.
- Settings locations, `~/.claude.json` contents, `CLAUDE_CONFIG_DIR`: <https://code.claude.com/docs/en/settings> and <https://code.claude.com/docs/en/claude-directory>.
- Credential storage and precedence (`ANTHROPIC_AUTH_TOKEN` is sent as `Authorization: Bearer`, ranks above `ANTHROPIC_API_KEY`; Linux `.credentials.json` mode `0600`): <https://code.claude.com/docs/en/authentication>.
- Dev-container persistence guidance (mount `~/.claude`, set `CLAUDE_CONFIG_DIR`, pin with npm if using the feature): <https://code.claude.com/docs/en/devcontainer>.
- Update and config-dir environment variables: <https://code.claude.com/docs/en/env-vars>.
- `claude auth status` exit codes and JSON fields: <https://code.claude.com/docs/en/cli-reference>.
- Plugin session directories and folder-of-plugins loading: <https://code.claude.com/docs/en/plugins/create> and <https://code.claude.com/docs/en/plugins/loading>.
- Managed version keys: <https://code.claude.com/docs/en/settings-reference>.
- License: <https://code.claude.com/docs/en/legal-and-compliance> and <https://raw.githubusercontent.com/anthropics/claude-code/main/LICENSE.md>.
- Installer implementation: <https://claude.ai/install.sh>; release resolution: <https://downloads.claude.ai/claude-code-releases/latest>; manifest: <https://downloads.claude.ai/claude-code-releases/2.1.340/manifest.json>.
- npm package metadata: <https://registry.npmjs.org/@anthropic-ai/claude-code/latest>.
