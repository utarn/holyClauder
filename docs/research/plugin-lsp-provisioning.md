# Provisioning plugins and LSPs non-interactively in the image

Wayfinder ticket: [#4](https://github.com/utarn/holyClauder/issues/4) — "Provision plugins and LSPs non-interactively in the image".

Status: research complete; recommendation included. No image build was run (out of scope for this ticket). All CLI experiments ran against throwaway `CLAUDE_CONFIG_DIR` paths under `/tmp`, never the host config.

Authoring environment used for evidence:

- Claude Code `2.1.340` (`claude --version`), native build.
- Host plugin state under `/home/coding/.claude/plugins` (read-only observation).
- HolyGravity source at `/home/coding/projects/holygravity` (`Dockerfile`, `Dockerfile.debian-dev`, `scripts/install-*.sh`).
- Official docs: `docs.claude.com/en/docs/claude-code/...` (scraped 2026-12-09).
- Isolated CLI runs: marketplaces cloned from GitHub into `/tmp/hc-research-plugin-lsp-provisioning-verify/...`.

---

## TL;DR

1. **Marketplace add and plugin install are non-interactive.** `claude plugin marketplace add <source> --scope user` never prompts. `claude plugin install <plugin>@<marketplace> --scope user -y` installs ordinary plugins without a TTY; `-y` is only strictly required for `command`-source plugins or a marketplace `headersHelper`. Run `claude plugin disable <id> --scope user` afterwards for every plugin that must be off.
2. **Bake the whole plugin state under the runtime user's `~/.claude/plugins`.** `installed_plugins.json`, `known_marketplaces.json`, `marketplaces/`, and `cache/` are all required. A bind mount of only `~/.claude/settings.json` leaves the baked plugins in place and they remain visible (verified). If the whole `~/.claude` is mounted over, use `CLAUDE_CODE_PLUGIN_SEED_DIR` instead.
3. **Fully offline plugin/LSP loading is possible.** Plugins load at session start from `installed_plugins.json` + `cache/` without network. Marketplace auto-refresh, plugin auto-update, and MCP servers that use `npx ...@latest` are the remaining network dependencies.
4. **`firebase@firebase` resolves to the `firebase/skills` marketplace** (GitHub currently serves it as `firebase/agent-skills`). Add `firebase/skills`, then install `firebase@firebase`. `extraKnownMarketplaces` alone registers the source but does **not** populate the offline cache.
5. **The image already supplies the base runtimes for 7 of the 12 LSPs** (Node for php/pyright/typescript, Go, Rust, .NET, and C/C++). Python is present but no LSP in this set needs it. Missing: the `clangd` binary, JDK, Ruby, Swift, LuaLS, Kotlin LSP, and the npm/dotnet LSP binaries. `csharp-ls` must be pinned to `0.28.0` because `0.29.0` requires the .NET 11 SDK while the image ships .NET 10.0.404.

---

## 1. Exact non-interactive commands

### 1.1 Preconditions for a build-time run

Run every command as the runtime user with that user's `HOME`, so user-scope state lands in the image's `/home/dev` rather than `/root`:

```bash
# In the Dockerfile, after the `dev` user and Claude Code exist:
runuser -u dev -- env \
  HOME=/home/dev \
  PATH="/home/dev/.local/bin:/usr/local/bin:/usr/bin:/bin" \
  CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1 \
  bash -euo pipefail /tmp/install-claude-plugins.sh
```

`CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1` is important in a container: GitHub `owner/repo` shorthand otherwise clones via `git@github.com:...` over SSH. Without a key, the clone fails. The variable forces HTTPS for `marketplace add`, `install`, and `update` ([env-vars docs](https://docs.claude.com/en/docs/claude-code/env-vars), `CLAUDE_CODE_PLUGIN_PREFER_HTTPS`). In the isolated test, `marketplace add` cloned over SSH only because the host had an SSH key; a minimal image should not rely on that.

Adding public marketplaces and installing public plugins required no login or credentials in the isolated runs; the discarded `CLAUDE_CONFIG_DIR` had no auth state. Private marketplaces would need git credentials.

Optional build-time noise reduction (does not affect explicit installs):

```bash
export CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
```

This stops background marketplace refreshes, plugin auto-update, telemetry, and release checks. It does not stop explicit `marketplace add` or `install` ([env-vars docs](https://docs.claude.com/en/docs/claude-code/env-vars), `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC`).

### 1.2 Marketplace add

The official marketplace is auto-added only on a first **interactive terminal** launch; a non-interactive build must add it explicitly ([plugins overview](https://docs.claude.com/en/docs/claude-code/plugins/overview#get-plugins-from-a-marketplace) and [env-vars](https://docs.claude.com/en/docs/claude-code/env-vars), `CLAUDE_CODE_DISABLE_OFFICIAL_MARKETPLACE_AUTOINSTALL`).

```bash
claude plugin marketplace add anthropics/claude-plugins-official --scope user
claude plugin marketplace add utarn/engineer-skills --scope user
claude plugin marketplace add firebase/skills --scope user
```

- `--scope user` is the default; pass it explicitly. Values: `user`, `project`, `local` (`claude plugin marketplace add --help`).
- There is **no `-y` flag** on `marketplace add`; it does not prompt.
- Sources may be `owner/repo`, a git URL, or a local path. The supplied `extraKnownMarketplaces` for utarn uses `{"source":"git","url":"https://github.com/utarn/engineer-skills.git"}`; `utarn/engineer-skills` resolves to the same repository and records a `github` source.
- `CLAUDE_CODE_PLUGIN_GIT_TIMEOUT_MS` raises the 120 s clone/refresh timeout for slow networks ([env-vars](https://docs.claude.com/en/docs/claude-code/env-vars)).

Verified non-TTY transcript (stdin `/dev/null`, stdout piped):

```text
$ CLAUDE_CONFIG_DIR=/tmp/.../claude-config \
  claude plugin marketplace add anthropics/claude-plugins-official --scope user </dev/null
Adding marketplace…Cloning via SSH: git@github.com:anthropics/claude-plugins-official.git
...
✔ Successfully added marketplace: claude-plugins-official (declared in user settings)
EXIT:0
```

After the add, user settings contain:

```json
{
  "extraKnownMarketplaces": {
    "claude-plugins-official": {
      "source": { "source": "github", "repo": "anthropics/claude-plugins-official" }
    }
  }
}
```

### 1.3 Plugin install

```bash
claude plugin install <plugin>@<marketplace> --scope user -y
```

- `-s/--scope` defaults to `user` for `install`/`uninstall`; pass it explicitly.
- `-y/--yes` accepts a marketplace-declared install command. Per `claude plugin install --help` on 2.1.340 and the [CLI reference](https://docs.claude.com/en/docs/claude-code/plugins/cli-reference#plugin-install): it is **required when stdin or stdout is not a TTY** only for a `command`-source plugin or a `headersHelper` archive fetch. Ordinary relative-path and git plugins install with no prompt and `-y` is a harmless no-op. Pass `-y` for every install in the image build so a future catalog change cannot hang the build.
- `--json` prints one machine-readable result line as the last stdout line (v2.1.268+). Useful to fail the build on `outcome != "ok"`.
- Installs are idempotent: an already-installed plugin returns exit 0 with `Plugin "..." is already installed`.
- If a marketplace is not added yet, `claude plugin install <bare-name> --marketplace <source>` adds it and installs in one command (v2.1.292+). This is how the Firebase flow was verified.

Verified non-TTY install (no `-y`, ordinary plugin):

```text
$ claude plugin install clangd-lsp@claude-plugins-official -s user </dev/null
Installing plugin "clangd-lsp@claude-plugins-official"...✔ Successfully installed plugin: clangd-lsp@claude-plugins-official (scope: user)
EXIT:0
```

The install wrote `enabledPlugins["clangd-lsp@claude-plugins-official"] = true` into the user `settings.json` automatically.

### 1.4 Complete catalog install list

The supplied settings use short names; the actual install ids are:

| Supplied key | Install id | Desired |
|---|---|---|
| `clangd` | `clangd-lsp@claude-plugins-official` | on |
| `csharp` | `csharp-lsp@claude-plugins-official` | on |
| `gopls` | `gopls-lsp@claude-plugins-official` | off |
| `jdtls` | `jdtls-lsp@claude-plugins-official` | off |
| `kotlin` | `kotlin-lsp@claude-plugins-official` | off |
| `liquid` | `liquid-lsp@claude-plugins-official` | off |
| `lua` | `lua-lsp@claude-plugins-official` | off |
| `php` | `php-lsp@claude-plugins-official` | on |
| `pyright` | `pyright-lsp@claude-plugins-official` | on |
| `ruby` | `ruby-lsp@claude-plugins-official` | off |
| `rust-analyzer` | `rust-analyzer-lsp@claude-plugins-official` | on |
| `swift` | `swift-lsp@claude-plugins-official` | off |
| `typescript` | `typescript-lsp@claude-plugins-official` | on |
| `claude-md-management` | `claude-md-management@claude-plugins-official` | off |
| `code-review` | `code-review@claude-plugins-official` | on |
| `code-simplifier` | `code-simplifier@claude-plugins-official` | off |
| `feature-dev` | `feature-dev@claude-plugins-official` | off |
| `frontend-design` | `frontend-design@claude-plugins-official` | on |
| `github` | `github@claude-plugins-official` | on |
| `playwright` | `playwright@claude-plugins-official` | on |
| `security-guidance` | `security-guidance@claude-plugins-official` | off |
| `skill-creator` | `skill-creator@claude-plugins-official` | off |
| `superpowers` | `superpowers@claude-plugins-official` | on |
| `firebase` | `firebase@firebase` | on |
| `utarn-skills` | `utarn-skills@utarn` | on |
| extra on machine | `context7@claude-plugins-official` | installed but off |
| extra on machine | `brightdata-plugin@claude-plugins-official` | installed but off |
| extra on machine | `stripe@claude-plugins-official` | installed but off |
| extra on machine | `figma@claude-plugins-official` | installed but off |

Note `liquid-lsp` is Shopify-maintained and listed in the official marketplace with a `git-subdir` source (`Shopify/liquid-skills`, `plugins/liquid-lsp`). It is not installed on the authoring machine, but it is in the supplied off list, so install it for catalog parity. Its language server binary is the Shopify CLI (`shopify`), not a standalone `liquid-lsp` binary ([code intelligence docs](https://docs.claude.com/en/docs/claude-code/plugins/code-intelligence#install-a-code-intelligence-plugin)).

### 1.5 Enable/disable and the true/false map

`install` writes `true` for every catalog plugin. This was verified even when `settings.json` already said `false`: the install overwrites the entry with `true`. Therefore the build order must be:

1. Install **every** plugin in the catalog, including plugins that should be off.
2. Then disable every id whose supplied value is `false` (or is an extra that should be off).

```bash
claude plugin disable claude-md-management@claude-plugins-official --scope user
claude plugin disable code-simplifier@claude-plugins-official --scope user
# ... one per disabled id
```

`enable`/`disable` take `-s/--scope` (default: auto-detect) and have no `-y`; both work without a TTY. Verified:

```text
$ claude plugin disable clangd-lsp -s user </dev/null
✔ Successfully disabled plugin: clangd-lsp (scope: user)
# settings.json -> "clangd-lsp@claude-plugins-official": false

$ claude plugin enable clangd-lsp -s user </dev/null
✔ Successfully enabled plugin: clangd-lsp (scope: user)
# settings.json -> "clangd-lsp@claude-plugins-official": true
```

`enabledPlugins` is keyed by `plugin@marketplace` and maps to a boolean ([settings reference](https://docs.claude.com/en/docs/claude-code/settings-reference#enabledplugins)). A missing entry means off; project settings override user settings, and local settings override project settings. For the image's per-user setup, all entries live in `~/.claude/settings.json`.

One nuance: an `enabledPlugins` entry alone does **not** install or cache a plugin. It only declares it enabled. The cache and `installed_plugins.json` must exist (or be fetched at runtime). This is why "install extras but leave them disabled" still requires a real install followed by `disable`.

---

## 2. Storage layout and state files

The plugins root is `~/.claude/plugins` by default. It moves with `CLAUDE_CONFIG_DIR` and can be overridden by `CLAUDE_CODE_PLUGIN_CACHE_DIR` (which sets the **plugins root**, not just the cache) ([loading reference](https://docs.claude.com/en/docs/claude-code/plugins/loading#find-plugins-on-disk), [env-vars](https://docs.claude.com/en/docs/claude-code/env-vars)).

```text
$HOME/.claude/plugins/
├── known_marketplaces.json          # per-user marketplace registry
├── installed_plugins.json           # per-plugin install records (v2)
├── marketplaces/
│   └── <marketplace-name>/          # git clone / downloaded catalog
├── cache/
│   └── <marketplace>/<plugin>/<version>/   # copied plugin files
├── data/
│   └── <plugin-id>/                 # persistent ${CLAUDE_PLUGIN_DATA}
├── store/
├── plugin-catalog-cache.json        # auxiliary catalog caches; not required
├── plugin-directory-cache-v2.json
└── up-to-date-pins.json
```

Observed on the authoring machine, and reproduced in the isolated config:

- `known_marketplaces.json` maps a marketplace name to `{source, installLocation, lastUpdated, autoUpdate?}`. There is one per user; a marketplace added in one project is available in every project.
- `installed_plugins.json` is `{"version": 2, "plugins": {"<plugin>@<marketplace>": [record, ...]}}`. Each record has `scope`, `installPath`, `version`, `installedAt`, `lastUpdated`, optional `gitCommitSha`, optional `projectPath` for local scope, and optional `entryDeclarations`.
- A fresh install writes `installPath` as an absolute path into `cache/<marketplace>/<plugin>/<version>/`. Moving the plugins directory without rewriting this path makes `claude plugin list` lose the plugin. Keep the runtime path stable, or use a seed (below).
- For LSP plugins, `entryDeclarations.lspServers` is stored inline in `installed_plugins.json`, including `command`, `args`, `extensionToLanguage`, and `transport: "stdio"`. Example from the isolated clangd install:

```json
{
  "clangd": {
    "command": "clangd",
    "args": ["--background-index"],
    "extensionToLanguage": { ".c": "c", ".cpp": "cpp" },
    "transport": "stdio"
  }
}
```

The plugin's command must exist on `PATH`; the manifest only declares its name. That is why the LSP runtime matrix in §5 matters.

### 2.1 User-scope installs for `dev`

- User scope writes `enabledPlugins` to `~/.claude/settings.json` and plugin files/state to `~/.claude/plugins` ([install docs](https://docs.claude.com/en/docs/claude-code/plugins/install#choose-an-install-scope)).
- In the image, `HOME` for the runtime user is `/home/dev`. Build-time installs must run as `dev` with `HOME=/home/dev` (or with `CLAUDE_CONFIG_DIR=/home/dev/.claude`). Installing as root creates `/root/.claude/plugins`, which `dev` will not see.
- HolyGravity renames the base image's `node` user to `dev` (UID/GID 1000) and **remaps UID/GID from `PUID`/`PGID` at container start** (`holygravity/Dockerfile:249-255`). Image-owned toolchain paths are made writable by any runtime UID with `chmod -R a+rwX` (`Dockerfile:346-354`). Apply the same rule to plugin state:
  - `chmod -R a+rX /home/dev/.claude/plugins` so a remapped UID can read the cache and marketplaces.
  - Plugin data directories that a plugin writes should be `a+rwX`, or created by the runtime user. LSP plugins are mostly read-only servers; MCP servers and hooks may write `${CLAUDE_PLUGIN_DATA}`.
- `~/.claude/settings.json` must also be readable by the remapped UID.

---

## 3. Bind mounts and offline first run

### 3.1 Only `settings.json` is bind-mounted

This is the safe case: the image keeps its baked `/home/dev/.claude/plugins` directory, and the bind mount replaces only `/home/dev/.claude/settings.json`.

Because `settings.json` contains the `enabledPlugins` map and `extraKnownMarketplaces`, and `~/.claude/plugins` contains `installed_plugins.json` + `cache/`, the plugins load at session start without network. The [loading reference](https://docs.claude.com/en/docs/claude-code/plugins/loading#plugins-and-marketplaces-that-aren%E2%80%99t-on-disk-at-session-start) states: "Plugins load at session start from `installed_plugins.json` and the cache without using the network."

Verified in an isolated config by reproducing the baked layout exactly: copy the seed's plugins-root contents into `$CLAUDE_CONFIG_DIR/plugins/`, leave only `settings.json` beside it, and run `claude plugin list`:

```text
❯ clangd-lsp@claude-plugins-official
  Version: 1.0.0
  Scope: user
  Status: ✔ enabled
```

Keep `installPath` values matching the image's real path. If a deployment copies the plugins tree to a different path, rewrite `installPath` in `installed_plugins.json` or use the seed mechanism.

### 3.2 The whole `~/.claude` is mounted over

If an operator bind-mounts an empty `/home/dev/.claude` over the image directory, the baked `plugins/` disappears. Claude Code then sees `extraKnownMarketplaces` but no cache, and tries to clone at runtime. Offline, that fails.

The documented solution is a **plugin seed** ([org docs, "Seed containers and CI"](https://docs.claude.com/en/docs/claude-code/plugins/org#seed-containers-and-ci)):

Build the seed at image-build time:

```bash
# The seed is a plugins ROOT, not a ~/.claude config dir.
CLAUDE_CODE_PLUGIN_CACHE_DIR=/opt/claude-seed \
  claude plugin marketplace add anthropics/claude-plugins-official --scope user
CLAUDE_CODE_PLUGIN_CACHE_DIR=/opt/claude-seed \
  claude plugin install clangd-lsp@claude-plugins-official --scope user -y
# ... all marketplaces/plugins ...
chmod -R a+rX /opt/claude-seed
```

The seed layout is identical to `~/.claude/plugins`: `known_marketplaces.json`, `marketplaces/<name>/`, `cache/<marketplace>/<plugin>/<version>/`, and `installed_plugins.json`. Verified output of the seed build:

```text
/opt/claude-seed/
├── installed_plugins.json
├── known_marketplaces.json
├── marketplaces/claude-plugins-official/...
└── cache/claude-plugins-official/clangd-lsp/1.0.0/...
```

At runtime:

```bash
CLAUDE_CODE_PLUGIN_SEED_DIR=/opt/claude-seed
CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
```

Docs guarantees for a seed ([org docs](https://docs.claude.com/en/docs/claude-code/plugins/org#seed-containers-and-ci)):

- Claude Code registers the seed's marketplaces at startup and loads plugin caches from the seed in place, **without cloning**.
- The seed is read-only; Claude Code never writes to it and forces `autoUpdate` off for seed marketplaces.
- The seed can be mounted at a different path than it was built at.
- **The seed's plugins are not enabled on their own.** `enabledPlugins` must still list each plugin to load, in user/managed settings or the repository's `.claude/settings.json`.
- `marketplace update` and `remove` without `--scope` fail on seed marketplaces.

Caveat from the isolated probe: with a clean `CLAUDE_CONFIG_DIR` plus `CLAUDE_CODE_PLUGIN_SEED_DIR`, `claude plugin marketplace list` / `claude plugin list` did **not** surface the seed contents. That is consistent with the docs' wording that seed registration happens at **session startup**, not in the `plugin` CLI listing path. Verify the seed with a real session, as the docs recommend: `claude -p --output-format stream-json --verbose` and inspect the `init` event's `plugins[].path` (it should be under the seed). This is the one item that needs a built-image/auth session to confirm.

### 3.3 Is a fully offline first run possible?

**Yes for plugin loading, skills, agents, hooks, and LSP servers**, provided:

1. `installed_plugins.json`, `known_marketplaces.json`, `marketplaces/`, and `cache/` are baked (or a seed is mounted).
2. Every enabled LSP binary is on the runtime `PATH` (§5).
3. Background marketplace refresh/auto-update is off:
   - `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` turns off plugin auto-update ([env-vars](https://docs.claude.com/en/docs/claude-code/env-vars)).
   - A seed forces `autoUpdate` off per marketplace.
   - Without a seed, set `"autoUpdate": false` on each `known_marketplaces.json` entry, or rely on the seed.
4. Clock/network failures during refresh do not block loading. If refresh is attempted and fails, `CLAUDE_CODE_PLUGIN_KEEP_MARKETPLACE_ON_FAILURE=1` keeps the existing checkout instead of re-cloning ([env-vars](https://docs.claude.com/en/docs/claude-code/env-vars), [troubleshooting: offline environments](https://docs.claude.com/en/docs/claude-code/plugins/troubleshooting)).
5. `extraKnownMarketplaces` does not name a marketplace that is absent from `known_marketplaces.json`. If it does, Claude Code clones it in the background after startup; offline this fails, though already-cached enabled plugins still load.

**Not offline by default:** MCP servers declared by plugins. Inspect their `.mcp.json`:

| Plugin | MCP transport | Offline behavior |
|---|---|---|
| `firebase@firebase` (on) | `npx -y firebase-tools@15.32.1 mcp --dir .` | First run needs npm registry unless `firebase-tools` + npx cache are baked. |
| `playwright` (on) | `npx @playwright/mcp@latest` | Needs registry for the MCP package; the image already has the `playwright` browser package but not `@playwright/mcp`. |
| `github` (on) | HTTP `https://api.githubcopilot.com/mcp/` | Needs outbound network and auth; connection failure is non-fatal but tools are unavailable. |
| `context7`, `stripe`, `figma` (extras, off) | npm/HTTP | Not loaded while disabled. |

So the honest claim is: **the plugin catalog and LSPs can be fully offline; MCP-backed plugins need their npm packages pre-baked and/or network at runtime.** If offline first-run parity for Firebase is required, preinstall `firebase-tools@15.32.1` globally and verify that the declared `npx` invocation resolves it without the registry (or vendor a pinned MCP command). This is an open follow-up, not settled by this ticket.

---

## 4. The `firebase@firebase` marketplace

### 4.1 Correct source

The supplied settings reference `firebase@firebase`, but the authoring machine has no `firebase` marketplace in `known_marketplaces.json` (it only has `claude-plugins-official` and `utarn`). The source is the Firebase repository `firebase/skills`:

- Firebase's own README says exactly:

```bash
claude plugin marketplace add firebase/skills
claude plugin install firebase@firebase
```

Source: <https://github.com/firebase/agent-skills> (the README is served from this repo).

- `gh api repos/firebase/skills` returns `full_name: firebase/agent-skills`, i.e. the old `firebase/skills` name redirects to the current repo. `git ls-remote https://github.com/firebase/skills.git HEAD` succeeds, so the documented command works.
- The repo's `.claude-plugin/marketplace.json` has `"name": "firebase"`, `"owner": {"name": "Firebase"}`, and one plugin entry `{"name":"firebase","source":"./"}`. That entry name is what makes `firebase@firebase` valid.

Verified end-to-end in an isolated config (non-TTY, HTTPS):

```text
$ CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1 \
  claude plugin install firebase --marketplace firebase/skills -s user -y </dev/null
Adding marketplace…
Cloning via HTTPS: https://github.com/firebase/skills.git
...
✔ Successfully added marketplace: firebase (declared in user settings)
Installing plugin "firebase@firebase"...✔ Successfully installed plugin: firebase@firebase (scope: user)
EXIT:0
```

Resulting state:

```json
{
  "extraKnownMarketplaces": {
    "firebase": { "source": { "source": "github", "repo": "firebase/skills" } }
  },
  "enabledPlugins": { "firebase@firebase": true }
}
```

The installed plugin was `firebase@firebase` version `1.1.0`; its `.mcp.json` pins `npx -y firebase-tools@15.32.1 mcp --dir .`.

### 4.2 Competing "firebase" catalogs

There are three places a Firebase plugin can come from:

1. **`firebase/skills` (current `firebase/agent-skills`)** — marketplace name `firebase`, plugin `firebase`. This is the source of `firebase@firebase` and the one Firebase documents.
2. **`firebase/firebase-tools`** — also has `.claude-plugin/marketplace.json` with `"name": "firebase"` and a `firebase` plugin with `source: "./"`. This is a second repo that claims the same marketplace name. Do **not** add both; two marketplaces cannot share a name. It is not the source Firebase's README documents for Claude Code.
3. **`claude-plugins-official`** — lists a `firebase` entry at `./external_plugins/firebase` (MCP-only, `npx -y firebase-tools@latest mcp`). Its install id is `firebase@claude-plugins-official`, not `firebase@firebase`.

To honor the supplied key, add `firebase/skills` and install `firebase@firebase`.

### 4.3 Is `extraKnownMarketplaces` enough?

No, not by itself.

- `extraKnownMarketplaces` **registers** a marketplace name/source in settings. At runtime, if the marketplace is missing from `known_marketplaces.json`, Claude Code clones it in the background ([loading reference](https://docs.claude.com/en/docs/claude-code/plugins/loading#plugins-and-marketplaces-that-aren%E2%80%99t-on-disk-at-session-start)). That requires network.
- It does **not** install the plugin, write `installed_plugins.json`, or populate `cache/`.
- For an offline image, run `marketplace add firebase/skills` + `install firebase@firebase` at build time (or build a seed) and bake the resulting state.

So: `extraKnownMarketplaces` is sufficient for **online marketplace registration**, not for installation or offline availability. The supplied `extraKnownMarketplaces` currently declares only `utarn`; add a `firebase` entry with `{"source":"github","repo":"firebase/skills"}` if settings-level declaration is desired, but still perform the build-time add/install.

---

## 5. LSP runtime prerequisite matrix

The plugin manifests only declare a command name. The binary and its runtime must exist on the `PATH` of the shell that starts `claude` ([code intelligence docs](https://docs.claude.com/en/docs/claude-code/plugins/code-intelligence#install-a-code-intelligence-plugin), and each plugin README under `anthropics/claude-plugins-official/plugins/<name>`).

| LSP plugin | Command declared | Runtime / binary prerequisite | HolyGravity image today | Action needed |
|---|---|---|---|---|
| `clangd-lsp` | `clangd --background-index` | `clangd` binary (LLVM/Clang tools) | clang/gcc/llvm 14 present, but **clangd is a separate Debian package** (`clangd`/`clangd-14`), not installed by `clang lld llvm` (`install-language-toolchains.sh:79`) | `apt-get install -y clangd` (or `clangd-14` + symlink `/usr/local/bin/clangd`) |
| `csharp-lsp` | `csharp-ls` | .NET SDK 6+ | .NET SDK **10.0.404** present (`Dockerfile:175`, `install-language-toolchains.sh:142-151`) | `dotnet tool install --tool-path /usr/local/bin csharp-ls --version 0.28.0` — **pin 0.28.0**: 0.29.0 requires .NET 11 SDK |
| `gopls-lsp` | `gopls` | Go toolchain | Go **1.27.4** present (`Dockerfile:169`, `install-language-toolchains.sh:122-127`) | `GOBIN=/usr/local/bin go install golang.org/x/tools/gopls@<pin>` |
| `jdtls-lsp` | `jdtls` (120 s startup timeout) | JDK 17+ (JDK, not JRE), Eclipse JDT.LS, Python launcher | **No JDK** installed | `apt-get install -y openjdk-17-jdk-headless`; download Eclipse JDT.LS and create a `jdtls` wrapper on PATH |
| `kotlin-lsp` | `kotlin-lsp --stdio` (120 s timeout) | JetBrains `kotlin-lsp` standalone archive; project import needs a JDK for Gradle/Maven toolchains | **No `kotlin-lsp`, no JDK** | Download the standalone Linux x64 archive from the Kotlin LSP release page, symlink `bin/intellij-server` to `/usr/local/bin/kotlin-lsp`; add a JDK for project builds |
| `lua-lsp` | `lua-language-server` | Standalone LuaLS release (no system Lua interpreter required) | **No `lua-language-server`**; no Lua runtime | Download LuaLS Linux x64 release and symlink the binary |
| `php-lsp` | `intelephense --stdio` | Node/npm; PHP runtime not needed by the LSP itself | Node **26.14.0** present (`Dockerfile:167`); **no PHP** | `npm install -g intelephense`; optionally `apt-get install -y php-cli` for PHP projects |
| `pyright-lsp` | `pyright-langserver --stdio` | Node/npm | Node present; Python 3.14.10 present (`Dockerfile:168`) but not used by the server | `npm install -g pyright` |
| `ruby-lsp` | `ruby-lsp` | Ruby >= 3.0 and the `ruby-lsp` gem | **No Ruby** | `apt-get install -y ruby-full` (Debian 12 = Ruby 3.1) then `gem install ruby-lsp` |
| `rust-analyzer-lsp` | `rust-analyzer` | Rust toolchain plus the `rust-analyzer` binary | Rust **1.100.1** present (`Dockerfile:172`, `install-language-toolchains.sh:128-141`); the combined installer includes the `rust-analyzer` component (`rust-lang/rust` `dist.rs` adds `rust-analyzer` to the extended tarball) | Verify `command -v rust-analyzer` in the built image; if absent, download the pinned release binary |
| `swift-lsp` | `sourcekit-lsp` | Swift toolchain; SourceKit-LSP is included | **No Swift toolchain** | Install Swift 6.x for Debian 12 (Swiftly or the official tarball); `sourcekit-lsp` ships with it |
| `typescript-lsp` | `typescript-language-server --stdio` | Node/npm + TypeScript | Node 26.14.0 and TypeScript **7.0.2** present (`Dockerfile:181`, `install-language-toolchains.sh:178-182`); **no language server** | `npm install -g typescript-language-server typescript` |
| `liquid-lsp` (off) | `shopify` | Shopify CLI theme language server | **No Shopify CLI** | `npm install -g @shopify/cli` if the plugin is ever enabled |

### 5.1 What the image already has — evidence

HolyGravity is Debian 12 (`Dockerfile.debian-dev:4`, `FROM debian:12`), with:

| Runtime | Version | Evidence |
|---|---|---|
| Node | 26.14.0 | `Dockerfile:23` base `node:26.14.0-bookworm-slim`, `Dockerfile:167`, assertion `Dockerfile:320-322` |
| npm / pnpm | pinned | `install-developer-tools.sh:239-258`; assertion `Dockerfile:299-301` |
| Python | 3.14.10 + dev headers | `Dockerfile:24`, `Dockerfile:168`, `install-language-toolchains.sh:210-223`, `276-297` |
| Go | 1.27.4 | `Dockerfile:169`, `install-language-toolchains.sh:122-127`; assertion `Dockerfile:320-322` |
| Rust | 1.100.1 (rustc + cargo) | `Dockerfile:172`, `install-language-toolchains.sh:128-141`; assertion `Dockerfile:320-322` |
| .NET SDK | 10.0.404 | `Dockerfile:175`, `install-language-toolchains.sh:142-151`; assertion `Dockerfile:320-322` |
| C/C++ | gcc/g++, clang/clang++, LLVM 14, lld, cmake, ninja, gdb, make | `install-language-toolchains.sh:79-86`; assertion `Dockerfile:320-322` |
| TypeScript / tsx | 7.0.2 / 4.23.15 | `Dockerfile:181-182`, `install-language-toolchains.sh:178-182` |
| uv | 0.13.13 | `Dockerfile:180`, `install-language-toolchains.sh:174-177` |
| Flutter / Dart | 3.50.2 (amd64 only) | `Dockerfile:178`, `install-language-toolchains.sh:153-173` |

Absent from the image (no install path in `Dockerfile`, `Dockerfile.debian-dev`, or the installer scripts; also absent from the positive assertions at `Dockerfile:320-322`):

- **PHP** — no `php` package or binary.
- **JDK/Java** — no `openjdk`, `java`, `javac`, `jdtls`.
- **Ruby** — no `ruby`, `gem`, `ruby-lsp`.
- **Lua** — no `lua`, `lua-language-server`.
- **Swift** — no Swift toolchain or `sourcekit-lsp`.
- **Kotlin** — no `kotlin-lsp` (and no JDK).
- **Shopify CLI** — no `shopify`.

### 5.2 LSP gotchas worth pinning in the image build

1. **`clangd` is not the `clang` package.** Debian's LLVM defaults build `clang` and `clangd` as distinct binary packages; the Debian package tracker lists `clangd-14` and `clangd` separately from `clang-14` (`tracker.debian.org/pkg/clangd-14`, `tracker.debian.org/pkg/clang`). HolyGravity installs `clang lld llvm` only (`install-language-toolchains.sh:79`), so `clangd` must be added explicitly.
2. **`csharp-ls` version matters.** `0.29.0` release notes: "Target .NET 11: csharp-ls now requires the .NET 11 SDK". The image has .NET 10.0.404. `0.28.0` targets `net10.0` (`CSharpLanguageServer.fsproj` at tag `0.28.0`). Pin `--version 0.28.0`, or add .NET 11 to the image.
3. **`rust-analyzer` is expected to be present.** Rust's combined `rust-<version>-<triple>.tar.xz` is the "extended archive"; `rust-lang/rust` `src/bootstrap/src/core/build_steps/dist.rs` adds `rust-analyzer` to its component list (`add_component!("rust-analyzer" => RustAnalyzer ...)`). HolyGravity's `install.sh --prefix=/usr/local` installs the tarball's components, so `/usr/local/bin/rust-analyzer` should exist. Confirm with `command -v rust-analyzer`; the host machine's separate Rust install did not have it, so do not infer from the host.
4. **Swift on Debian 12 is supported.** Swift's platform-support table lists Debian 12 for both development tools and SourceKit-LSP (`swift.org/platform-support`). Install via `swiftly` or the official Linux tarball; SourceKit-LSP is included.
5. **Kotlin LSP is alpha.** The standalone Linux archive is published on JetBrains' download host (`kotlin-server-<version>.tar.gz`), not as a GitHub release asset. The README's install steps are: unpack, `chmod +x bin/intellij-server`, symlink it as `kotlin-lsp`. No system JDK prerequisite is documented for the server; project import still uses a Gradle/Maven JDK, so add one for usable Kotlin diagnostics.
6. **LuaLS is standalone.** It does not need a system Lua interpreter; install the release binary.
7. **`PATH` must include the install locations** used for these binaries. The image's PATH already includes `/home/dev/.local/bin`, `/usr/local/go/bin`, `/usr/local/cargo/bin`, `/opt/flutter/bin`, and the system paths (`scripts/profile.d-toolchains.sh:10`). `/usr/local/bin` is on PATH, so installing gopls/csharp-ls/npm globals there is the simplest choice.

---

## 6. Recommended image build sequence

This is the shape the image build should take; it is not yet implemented in the repo.

```bash
# 1. Install non-plugin runtime prerequisites (as root; pin versions/checksums):
apt-get install -y --no-install-recommends clangd openjdk-17-jdk-headless ruby-full
GOBIN=/usr/local/bin go install golang.org/x/tools/gopls@<pin>
dotnet tool install --tool-path /usr/local/bin csharp-ls --version 0.28.0
npm install -g intelephense pyright typescript-language-server
gem install ruby-lsp
# plus: jdtls wrapper, kotlin-lsp, lua-language-server, Swift/sourcekit-lsp,
# and the Shopify CLI if liquid-lsp is ever enabled.

# 2. Add marketplaces as the runtime user (non-TTY; HTTPS in containers):
runuser -u dev -- env HOME=/home/dev CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1 \
  claude plugin marketplace add anthropics/claude-plugins-official --scope user
runuser -u dev -- env HOME=/home/dev CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1 \
  claude plugin marketplace add utarn/engineer-skills --scope user
runuser -u dev -- env HOME=/home/dev CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1 \
  claude plugin marketplace add firebase/skills --scope user

# 3. Install the entire catalog, including plugins that will be off:
for id in \
  clangd-lsp@claude-plugins-official csharp-lsp@claude-plugins-official \
  gopls-lsp@claude-plugins-official jdtls-lsp@claude-plugins-official \
  kotlin-lsp@claude-plugins-official liquid-lsp@claude-plugins-official \
  lua-lsp@claude-plugins-official php-lsp@claude-plugins-official \
  pyright-lsp@claude-plugins-official ruby-lsp@claude-plugins-official \
  rust-analyzer-lsp@claude-plugins-official swift-lsp@claude-plugins-official \
  typescript-lsp@claude-plugins-official \
  claude-md-management@claude-plugins-official code-review@claude-plugins-official \
  code-simplifier@claude-plugins-official feature-dev@claude-plugins-official \
  frontend-design@claude-plugins-official github@claude-plugins-official \
  playwright@claude-plugins-official security-guidance@claude-plugins-official \
  skill-creator@claude-plugins-official superpowers@claude-plugins-official \
  context7@claude-plugins-official brightdata-plugin@claude-plugins-official \
  stripe@claude-plugins-official figma@claude-plugins-official \
  firebase@firebase utarn-skills@utarn ; do
  runuser -u dev -- env HOME=/home/dev \
    claude plugin install "$id" --scope user -y
done

# 4. Apply the supplied true/false map: install wrote true for everything, so
#    disable every id that must be off. Extras from the machine are also off.
for id in \
  claude-md-management@claude-plugins-official code-simplifier@claude-plugins-official \
  feature-dev@claude-plugins-official gopls-lsp@claude-plugins-official \
  jdtls-lsp@claude-plugins-official kotlin-lsp@claude-plugins-official \
  liquid-lsp@claude-plugins-official lua-lsp@claude-plugins-official \
  ruby-lsp@claude-plugins-official security-guidance@claude-plugins-official \
  skill-creator@claude-plugins-official swift-lsp@claude-plugins-official \
  context7@claude-plugins-official brightdata-plugin@claude-plugins-official \
  stripe@claude-plugins-official figma@claude-plugins-official ; do
  runuser -u dev -- env HOME=/home/dev \
    claude plugin disable "$id" --scope user
done

# 5. Make image-owned plugin state readable by the remapped runtime UID:
chmod -R a+rX /home/dev/.claude/plugins

# 6. Optional: bake a read-only seed for deployments that mount over ~/.claude.
#    Build with CLAUDE_CODE_PLUGIN_CACHE_DIR=/opt/claude-seed as in §3.2.
```

Verification in the image:

```bash
# All enabled plugins and the off ones are present:
runuser -u dev -- env HOME=/home/dev claude plugin list --json
# Every enabled plugin's binary resolves:
for cmd in clangd csharp-ls gopls jdtls kotlin-lsp lua-language-server \
           intelephense pyright-langserver ruby-lsp rust-analyzer \
           sourcekit-lsp typescript-language-server; do
  runuser -u dev -- env HOME=/home/dev command -v "$cmd"
done
```

---

## 7. Open questions / follow-ups

1. **Seed verification in a real session.** The docs say a seed registers at session startup; `claude plugin list` in an empty config did not show it in the isolated probe. Verify with `claude -p --output-format stream-json --verbose` in the built image and inspect the `init` event's `plugins[].path`.
2. **Firebase MCP offline.** `firebase@firebase` declares `npx -y firebase-tools@15.32.1 mcp`. Decide whether to preinstall `firebase-tools@15.32.1`, bake the npx cache, or accept a network requirement for the Firebase MCP. The same question applies to `playwright`'s `npx @playwright/mcp@latest`.
3. **`csharp-ls` on .NET 10.** Pin `0.28.0` (net10.0) or add .NET 11. The current image has only .NET 10.0.404.
4. **Swift toolchain cost.** Debian 12 is supported, but the Swift toolchain is large; make this a deliberate image-size decision.
5. **Marketplace reproducibility.** The official marketplace clone is not pinned in the supplied settings. For reproducible image builds, pin marketplace refs/SHAs where supported and pin plugin versions; otherwise the cache version directories and contents can drift between builds.
6. **`rust-analyzer` presence.** Confirm `command -v rust-analyzer` in the built image; the combined Rust tarball should include it, but the host's separate Rust install did not.
7. **Kotlin LSP runtime.** Confirm whether the standalone JetBrains archive bundles its runtime or needs a system JDK; the README does not document a JDK prerequisite for the server, but project import needs one.

---

## 8. Sources

Primary:

- Claude Code CLI help, 2.1.340: `claude plugin --help`, `claude plugin install --help`, `claude plugin marketplace add --help`, `claude plugin enable/disable --help`, `claude plugin list --help`.
- [Plugins overview](https://docs.claude.com/en/docs/claude-code/plugins/overview)
- [Install and manage plugins](https://docs.claude.com/en/docs/claude-code/plugins/install)
- [Plugin loading reference](https://docs.claude.com/en/docs/claude-code/plugins/loading)
- [Plugin CLI reference](https://docs.claude.com/en/docs/claude-code/plugins/cli-reference)
- [Settings reference (`enabledPlugins`, `extraKnownMarketplaces`)](https://docs.claude.com/en/docs/claude-code/settings-reference)
- [Manage plugins for your organization — Seed containers and CI](https://docs.claude.com/en/docs/claude-code/plugins/org#seed-containers-and-ci)
- [Code intelligence (LSP plugins)](https://docs.claude.com/en/docs/claude-code/plugins/code-intelligence)
- [Environment variables](https://docs.claude.com/en/docs/claude-code/env-vars)
- [Plugin troubleshooting](https://docs.claude.com/en/docs/claude-code/plugins/troubleshooting)
- [Marketplace reference](https://docs.claude.com/en/docs/claude-code/plugins/marketplace-reference)
- Official catalog: <https://github.com/anthropics/claude-plugins-official> (`.claude-plugin/marketplace.json`, `plugins/*/.claude-plugin/plugin.json`, `external_plugins/*`).
- Firebase: <https://github.com/firebase/agent-skills> (README install steps; `.claude-plugin/marketplace.json`).
- Utarn: <https://github.com/utarn/engineer-skills> (`.claude-plugin/plugin.json`).
- Rust distribution component list: <https://github.com/rust-lang/rust/blob/master/src/bootstrap/src/core/build_steps/dist.rs> (`add_component!("rust-analyzer" => RustAnalyzer ...)`).
- rust-analyzer installation: <https://rust-analyzer.github.io/book/rust_analyzer_binary.html>.
- Debian package tracker: <https://tracker.debian.org/pkg/clangd-14>, <https://tracker.debian.org/pkg/clang> (separate `clangd`/`clangd-14` binary packages).
- Swift platform support: <https://www.swift.org/platform-support/> (Debian 12, SourceKit-LSP).
- Kotlin LSP: <https://github.com/Kotlin/kotlin-lsp> and its release page (standalone Linux x64 archive).
- csharp-ls: <https://github.com/razzmatazz/csharp-language-server> (release `0.28.0` targets `net10.0`; `0.29.0` requires .NET 11).
- HolyGravity source (sibling checkout): `/home/coding/projects/holygravity/Dockerfile`, `Dockerfile.debian-dev`, `scripts/install-language-toolchains.sh`, `scripts/install-developer-tools.sh`, `scripts/profile.d-toolchains.sh`.

Observed local state (read-only): `/home/coding/.claude/plugins/installed_plugins.json`, `known_marketplaces.json`, `marketplaces/`, `cache/`, `data/`; `/home/coding/.claude/settings.json` `enabledPlugins` and `extraKnownMarketplaces` (no credentials reproduced here).

All CLI behavior above was reproduced with isolated `CLAUDE_CONFIG_DIR` values under `/tmp/hc-research-plugin-lsp-provisioning-verify/`; no host config was modified.
