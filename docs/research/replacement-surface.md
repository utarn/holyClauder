# Inventory: Antigravity → Claude Code replacement surface

**Ticket:** [utarn/holyClauder#2](https://github.com/utarn/holyClauder/issues/2) — *Inventory the Antigravity-to-Claude replacement surface*
**Branch:** `research/replacement-surface`
**Date:** 2026-12-09
**Source of truth:** `utarn/holygravity` working tree at commit [`2f011e73e9b970e961757175b503a6b3af7fa7ae`](https://github.com/utarn/holygravity/commit/2f011e73e9b970e961757175b503a6b3af7fa7ae) (138 tracked files; untracked `.env`, `data/`, `.claude/`, `.superpowers/`, `workspace/` excluded).
**Destination baseline:** `utarn/holyClauder`, base commit `03c0b924…`, Claude Code-only image at `registry2.zarimpun.com/ddmt/holyclauder:1.0.0`, route `/claude`, tmux session `claude`, `--dangerously-skip-permissions`, aliases `claudey`/`ccc`, `HOLYCLAUDER_*` naming, `data/claude` state, setup-prompted `ANTHROPIC_AUTH_TOKEN`, plugins/LSPs baked, full feature parity.
**Claude Code reference:** local install `claude 2.1.340` (`~/.local/bin/claude` → `~/.local/share/claude/versions/2.1.340`); official docs at <https://code.claude.com/docs/en/>.

> **Redaction.** `/home/coding/.claude/settings.json` holds live tokens in `env`/`env2`/`env3`; no token, key, credential, or `.env` value was read into this document or committed. `.env`, `data/`, `.credentials.json`, and `settings.local.json` are explicitly out of scope for the copy and the rename sweep.

---

## 0. Settled decisions from map #1 (constraints on this inventory)

The wayfinder map ([#1](https://github.com/utarn/holyClauder/issues/1)) already fixes several choices that override the naive “rename every agy string” reading:

- **Agent policy:** Claude Code only; route `/claude`; tmux session `claude`; `claude --dangerously-skip-permissions`; aliases `claudey`/`ccc`.
- **Remove Antigravity/Gemini auth, rules seeding, and `~/.gemini` state.** “Rules seeding” is therefore a **delete**, not a port. The Postgres/ports/deployment/checkpoint rules reverse-engineer Antigravity’s rule directory; Claude Code has no equivalent requirement. If any of that guidance is still wanted, ticket #8 (rules/skills translation) must re-home it to `CLAUDE.md`, `~/.claude/rules/`, or a skill deliberately.
- **Naming:** `HOLYCLAUDER_*`; service/container/image `holyclauder`; agent state `data/claude` and volume `claude`.
- **Key flow:** setup prompts hidden for `ANTHROPIC_AUTH_TOKEN`; renders `data/claude/settings.json` `0600` from a template; single-file bind mount to `/home/dev/.claude/settings.json`; env override for non-interactive; never in `.env` or Git.
- **Settings:** supplied JSON verbatim, plus `CLAUDE_CODE_DISABLE_UNKNOWN_MODEL_WINDOW_ENFORCEMENT=1`.
- **Claude Code install:** native installer, latest at build, record the exact version, disable runtime auto-update; rebuild to upgrade.
- **Image/version:** `VERSION=1.0.0`; `registry2.zarimpun.com/ddmt/holyclauder:1.0.0`; tags `1.0.0`, `v1.0.0`, `latest`, `sha-<commit>`.
- **Plugins/LSPs:** bake the authoring machine’s catalog; honor supplied `enabledPlugins` true/false; extras installed but disabled. Final catalog is ticket #7.

The inventory below still documents rules seeding and `~/.gemini` because they are part of the surface to remove; their status is **delete** where the map says so.

---

## 1. Resolution summary

HolyGravity is a **single-agent container** in which Antigravity is not a plugin but a **structural dependency**: the CLI binary is fetched and asserted at build time; its state directory (`~/.gemini`) is the only persistent agent volume; its install layout is the tmux payload behind the `/agy` route; its OAuth token is a dashboard probe; and its name appears in the router path space, upload endpoints, i18n catalog, HTML rewriter, smoke tests, and release gate.

The replacement is therefore **not** a string substitution. It has five structural seams:

1. **Binary + install** — `agy` (manifest-fetched, SHA-512, auto-update disabled) → `claude` (native installer, latest at build, version recorded, auto-update disabled).
2. **State** — `~/.gemini` named volume → `data/claude` / volume `claude`, with `settings.json` rendered `0600` and single-file mounted at `/home/dev/.claude/settings.json`. **Caveat:** Claude Code keeps `~/.claude.json` outside `~/.claude`; either set `CLAUDE_CONFIG_DIR=/home/dev/.claude` so it lands in the state directory, or accept that onboarding/trust state is ephemeral.
3. **Terminal route** — `/agy` ttyd backend on 7683, tmux session `agy` → `/claude`, tmux session `claude`.
4. **Discovery** — `~/.gemini/config/skills` → Claude Code `~/.claude/skills` or baked plugins; **`~/.gemini/config/rules` and the four rule seeders are deleted** per map #1 (not ported).
5. **Probe + UI** — `probe_agy` / `checks.agy` / `checklist.item.agy.*` → `probe_claude` / `checks.claude` / `checklist.item.claude.*`, keyed to `ANTHROPIC_AUTH_TOKEN` in the rendered settings plus Claude’s credential store.

Everything else — Dashboard, Studio, Files, Preview, Database/pgAdmin, Shell, uploads pipeline, checkpoints, apps detector, security, i18n, compose stack, toolchains, SSH, Docker-out-of-Docker — is **agent-agnostic** and should be copied intact, with identity renames only.

**Counts that define the blast radius** (`agy`/`gemini`/`antigravity` matches, excluding `.git`, `.claude/worktrees`, `data`, caches): `i18n.py` 106, `agy_session_smoke.sh` 73, `Dockerfile` 56, `README.md` 53, `docs/antigravity-auth.md` 52, `configuration.md` 35, `dashboard.py` 29, `install-agy-skills.sh` 29, `entrypoint.sh` 23, `status.py` 19, `release-verify.sh` 15, `docker-compose.yml` 15, `.env.example` 12, plus `s6-overlay/s6-rc.d/terminal-agy/*`, `routing.py`, `chrome.py`, `studio.py`, `uploads.py`, `terminal_router_html.py`, 23 Node test files (267 tests), 10 Python test files (91 tests), and 8 shell suites. Full per-file list in §3.

---

## 2. Method and sources

- **Primary source inspection** of every tracked file under `/home/coding/projects/holygravity` (Dockerfile, Compose, s6, all 40 scripts, all 12 router modules, docs, workflows, tests).
- **Local Claude Code inspection** at `/home/coding/.claude` and `/home/coding/.local/share/claude/versions/2.1.340`: directory layout, plugin cache/marketplace manifests, LSP plugin `plugin.json` files, `claude --help`, `claude plugin * --help`, `claude auth --help`, binary strings for `ANTHROPIC_API_KEY` / `CLAUDE_CONFIG_DIR` / `.claude.json`.
- **Official Claude Code docs** (fetched with `bdata scrape`): `setup`, `settings`, `authentication`, `claude-directory`, `memory`, `devcontainer`, `plugins/manifest-reference`, `plugins/loading`.
- **Context7** (`/websites/code_claude`): settings/env, plugin install commands, plugin/skill layout.

Statuses used throughout: **agent-agnostic** (copy as-is), **replace** (behaviour must be rewritten for Claude Code), **delete** (no Claude equivalent / historical artifact).

---

## 3. File-level touchpoint map

### 3.1 Build layer

| File | Antigravity/agy/gemini content | Status | Replacement notes |
| --- | --- | --- | --- |
| `Dockerfile` | `AGY_MANIFEST_URL`, `AGY_FETCH_NONCE`; artifacts stage fetches manifest, validates version/SHA-512/URL prefix, extracts `antigravity`, installs `agy`, symlinks `antigravity`; `ENV AGY_CLI_DISABLE_AUTO_UPDATE=true`; copies `agy-version`; build assert `agy --version`; comments/description “Antigravity-first”; skills staged from `~/.gemini` expectations; copies `seed-agy-*`; `ln -sfn agy antigravity`; toolchain assertion list includes `agy`? (no, binary list excludes it; a separate assert runs it). | **replace** | Add a Claude Code install stage: native installer `curl -fsSL https://claude.ai/install.sh \| bash -s <version>` or pinned `npm i -g @anthropic-ai/claude-code@<version>`; set `DISABLE_AUTOUPDATER=1` (and/or `DISABLE_UPDATES=1`); assert `claude --version`; remove the `antigravity` symlink; rename `AGY_*` to `CLAUDE_*`; rename all `/usr/local/share/holygravity*` paths; `seed-agy-*` → `seed-claude-*`; label/description to HolyClauder. |
| `Dockerfile.debian-dev` | `HOLYGRAVITY_DOWNLOAD_CACHE`, apt cache id, image labels `HolyGravity`/`com.holygravity.tmux.version`. | **agent-agnostic** + identity rename | No agent content. Rename cache ids/labels only. |
| `.dockerignore` | Excludes `.claude/`, `docs/`, `tests/`, `data/`, `workspace/`, `.env*`. | **agent-agnostic** | Keep; note it excludes the very `.claude` directory a regression test might need. |
| `VERSION`, `scripts/bump-version.mjs`, `scripts/compute-image-tags.mjs` | Version + `ARG HOLYGRAVITY_VERSION` pattern; README version mentions; tag logic is agent-free. | **agent-agnostic** + rename | Update `bump-version` regex to `ARG HOLYCLAUDER_VERSION`. |
| `scripts/download.sh` | Shared checksum cache; env `HOLYGRAVITY_DOWNLOAD_*`. | **agent-agnostic** | Rename env only. |

### 3.2 Compose and environment

| File | Antigravity/agy/gemini content | Status | Replacement notes |
| --- | --- | --- | --- |
| `docker-compose.yml` | Service/container/host/network/volume names `holygravity`; image `${HOLYGRAVITY_IMAGE:-holygravity:local}`; `HOLYGRAVITY_AGENT_DIR:-gemini` mounted at `/home/dev/.gemini`; env `AGY_CLI_DISABLE_AUTO_UPDATE`, `GEMINI_API_KEY` + `AGY_ADC_AUTH` + `GOOGLE_APPLICATION_CREDENTIALS` (commented); comments describe `/agy` and `agy` sandbox; Postgres user/db `holygravity`; named volume `gemini`; pgAdmin route comments. | **replace** (agent mount/env) | Rename service/network/volume to `holyclauder`; agent state `data/claude` / volume `claude` at `/home/dev/.claude`, plus a single-file bind mount of the rendered `data/claude/settings.json` onto `/home/dev/.claude/settings.json`; set `CLAUDE_CONFIG_DIR=/home/dev/.claude` so `~/.claude.json` also persists; replace `AGY_CLI_DISABLE_AUTO_UPDATE` with `DISABLE_AUTOUPDATER=1`; drop Gemini/ADC env; add `ANTHROPIC_AUTH_TOKEN` as a commented non-interactive override only (never in `.env`). Keep ports, preview network, Docker socket, security stance, Postgres and pgAdmin intact. |
| `docker-compose.override.yml` | Host-only local overrides; service name `holygravity`, `HOLYGRAVITY_TERMINAL_PORT`. | **agent-agnostic** + rename | Rename service/env. |
| `.env.example` | `HOLYGRAVITY_*` names; `HOLYGRAVITY_AGENT_DIR=gemini`; comments for `/agy`, Antigravity rules, Gemini API key, ADC. | **replace** (agent lines) | `HOLYCLAUDER_*`; `HOLYCLAUDER_AGENT_DIR=./data/claude`; comment for `ANTHROPIC_AUTH_TOKEN` (non-interactive only, not a secret in `.env`); remove `GEMINI_API_KEY`/`AGY_ADC_AUTH`/`GOOGLE_APPLICATION_CREDENTIALS`; update route/auth comments. |

### 3.3 s6-overlay

| File | Antigravity/agy content | Status | Replacement notes |
| --- | --- | --- | --- |
| `s6-overlay/s6-rc.d/terminal-agy/run` | ttyd on 7683, `-b /agy`, `tmux new -A -s agy agy --dangerously-skip-permissions`; comment about agy token race and OSC 8. | **replace** | Rename dir to `terminal-claude`; `-b /claude`; `tmux new -A -s claude claude --dangerously-skip-permissions`; keep `FORCE_HYPERLINK=1`, run as `dev`. |
| `s6-overlay/s6-rc.d/terminal-agy/type` | `longrun`. | **agent-agnostic** | Move with dir. |
| `s6-overlay/s6-rc.d/terminal-router/dependencies.d/terminal-agy` | Dependency file. | **replace** | Rename to `terminal-claude`. |
| `s6-overlay/s6-rc.d/terminal-router/run` | Comments mention `/shell`, `/agy`. | **agent-agnostic** + comment rename | Behaviour is agent-free. |
| `s6-overlay/s6-rc.d/terminal-shell/run` | `/shell` ttyd on 7682. | **agent-agnostic** | Keep. |
| `s6-overlay/s6-rc.d/sshd/run` | OpenSSH on 22. | **agent-agnostic** | Keep. |
| `config/tmux.conf` | Comment “multi-line agy links such as Google OAuth URLs”; otherwise generic. | **agent-agnostic** + comment | Keep settings; reword comment. |
| `config/sshd.conf` | HolyGravity header only. | **agent-agnostic** | Rename header. |

### 3.4 Entrypoint

| File | Antigravity/agy content | Status | Replacement notes |
| --- | --- | --- | --- |
| `scripts/entrypoint.sh` | Constants `AGENT_STATE_DIR=$HOME/.gemini`, `AGENT_CLI_DIR=…/antigravity-cli`, `AGENT_CONFIG_DIR=…/config`, `AGENT_SKILLS_DIR`, `AGENT_RULES_DIR`; hard gate `[ -x ~/.local/bin/agy ]`; seeds `seed-agy-*`; five “Antigravity CLI …” blocks; `SKILLS_STAGE_DIR=/usr/local/share/holygravity/skills`; tmux conf path. | **replace** (agent paths/gate; **delete rules blocks**) | `AGENT_STATE_DIR=$HOME/.claude`; remove `antigravity-cli` intermediate; gate on the installed `claude` binary; keep the skills seeder (dest `~/.claude/skills` or plugin cache); **remove the four rule-seeder blocks and `AGENT_RULES_DIR` per map #1**; prepare/chown `~/.claude` and the `settings.json` mount; keep UID/GID, SSH password, Docker socket, tmux, dir prep. |

### 3.5 Scripts

| File | Antigravity/agy content | Status | Replacement notes |
| --- | --- | --- | --- |
| `scripts/profile.d-aliases.sh` | `alias agyy='agy --dangerously-skip-permissions'`; `checkpoint`/`undo`; comment references `/agy`. | **replace** | `alias claudey='claude --dangerously-skip-permissions'`; add `ccc`; keep `checkpoint`/`undo`; update comment. |
| `scripts/profile.d-toolchains.sh` | PATH/env; no agent. | **agent-agnostic** | Keep. |
| `scripts/holygravity-chromium` | Brand/env `HOLYGRAVITY_CHROMIUM_BINARY`. | **agent-agnostic** + rename | Rename to `holyclauder-chromium` and env. |
| `scripts/install-agy-skills.sh` | Downloads engineer-skills + superpowers with pinned SHAs; verifies `.claude-plugin/plugin.json` for engineer-skills **and `.antigravity-plugin/plugin.json` for superpowers**; stages into `/usr/local/share/holygravity/skills`; validates `using-superpowers/references/antigravity-tools.md`; pre-seeds `~/.gemini/config/skills`. | **replace** | Rename to `install-claude-skills.sh`; verify `.claude-plugin/plugin.json` for **both**; Claude Code can instead consume the same repos as marketplaces/plugins, so decide “stage + symlink” vs “bake plugin cache”; if staging, dest `~/.claude/skills`; required-file assertion changes from `antigravity-tools.md` to the Claude-side reference; keep checksum/commit pinning and frontmatter validation. |
| `scripts/seed-agy-skills.sh` | Idempotent symlink seeder; defaults `~/.gemini/config/skills`; log/comment “Antigravity”. | **replace** | Rename; default `~/.claude/skills`; preserve idempotency/non-destructive semantics; consider plugin-cache seeding instead. |
| `scripts/seed-agy-database-rule.sh` | Writes `~/.gemini/config/rules/holygravity-postgresql.md`, marker `<!-- managed-by: holygravity -->`, `agy` prose. | **delete** (per map #1) | Rules seeding is removed. If ticket #8 wants the Postgres guidance, re-home it deliberately to `CLAUDE.md`, `~/.claude/rules/`, or a skill; do not port the seeder by default. Content is otherwise agent-neutral. |
| `scripts/seed-agy-ports-rule.sh` | Writes `…/holygravity-ports.md`; reserves ports `7681/7682/7683`; prose tells agent to prefer published ports. | **delete** (per map #1) | Same as above; if re-homed, the reserved-port list stays (ports unchanged). |
| `scripts/seed-agy-deployment-rule.sh` | Writes app-deployment rule under `~/.gemini/config/rules`. | **delete** (per map #1) | Same; the reference templates under `templates/` are still usable if the guidance is re-homed. |
| `scripts/seed-agy-checkpoint-rule.sh` | Writes checkpoint rule under `~/.gemini/config/rules`, teaches `agy` to use `hg-checkpoint`. | **delete** (per map #1) | Same; checkpoint CLI/aliases still ship independently. |
| `scripts/hg-checkpoint` | CLI; imports `holygravity_router.checkpoints`; brand docstring. | **agent-agnostic** + rename | Rename to `hc-checkpoint` (or keep `checkpoint` alias); imports follow package rename. |
| `scripts/entrypoint.sh`, `scripts/download.sh` | covered above. | — | — |
| `scripts/release-verify.sh` | Token path `~/.gemini/antigravity-cli/antigravity-oauth-token`; auth endpoints `/ /shell /agy`; internal ports 7682/7683; toolchain list includes `agy`; `toolchain.agy-version` reads `/usr/local/share/holygravity/agy-version`; `check_agy_skills` asserts `/usr/local/share/holygravity/skills`, `~/.gemini/config/skills`, 68 skills, `antigravity-tools.md`, `task-start` exec; persistence sentinels under `~/.gemini`. | **replace** (agent checks) | Rewrite agent checks: `claude --version` assert; auth probe via `claude auth status` or credentials file; skills/plugin assertion for `~/.claude`; persistence sentinel under `~/.claude` + `CLAUDE_CONFIG_DIR`; keep budgets, security, toolchain, lifecycle, compose gates. |
| `scripts/setup.sh` | `REPO_URL=…/holygravity.git`, `IMAGE_REPO=…/holygravity`, `GIT_DEFAULT_NAME='HolyGravity User'`, `GIT_DEFAULT_EMAIL='mdmt@scigrad.com'`; origin check `*holygravity*`; “not HolyGravity checkout”; image `:latest`; tells user to open `/agy` and choose Google OAuth. | **replace** (identity + final prompt) | Rename repo/image/name/defaults; final message `open /claude` and `ANTHROPIC_AUTH_TOKEN`/Claude login guidance; keep option parsing, `.env` handling, git identity copy, mount roots, pull/build fallback. |
| `scripts/setup.ps1` | Same identity/URL/defaults and `/agy` final prompt; Windows prereq installer logic. | **replace** (identity + final prompt) | Same as `setup.sh`; keep UAC/prereq logic. |
| `scripts/pgadmin-entrypoint.sh` | pgAdmin wrapper; agent-free. | **agent-agnostic** | Keep. |
| `scripts/install-developer-tools.sh` | Toolchains, Chromium, gh/glab/bdata, npm globals (Prisma/Drizzle), PDF/Office tools; no agent. | **agent-agnostic** | LSP servers are a separate new layer (see §7.4 and §9 item 10). |
| `scripts/install-language-toolchains.sh` | Go/Rust/.NET/Flutter/C++/TS/uv; no agent. | **agent-agnostic** | Keep. |
| `scripts/terminal-router.py`, `scripts/terminal_router_html.py`, `scripts/holygravity_router/*` | see §3.6. | — | — |
| `templates/run.sh`, `templates/run.ps1` | App-deployment reference launchers; brand header only. | **agent-agnostic** + rename | Keep; rename header. |
| `scripts/publish-debian-dev.mjs` | Debian base publisher; no agent. | **agent-agnostic** + identity | Rename image/workflow identity. |

### 3.6 Router (`terminal-router.py` + `holygravity_router/`)

| File | Antigravity/agy/gemini content | Status | Replacement notes |
| --- | --- | --- | --- |
| `terminal-router.py` | Module docstring route table (`/agy`, tmux `agy agy`); imports `holygravity_router`; `AGY_BACKEND`; auth; uploads fallback target `"agy"`; startup log `agy=%s`; route registration `/{tail:.*}`. | **replace** (names/routes) | Package/import rename; `CLAUDE_BACKEND`; `/claude` route; upload fallback `"claude"`; log text; everything else (auth, proxy, preview, CSRF, API dispatch) unchanged. |
| `config.py` | `DEFAULT_AGY_BACKEND` 7683; `WWW_AUTHENTICATE='Basic realm="holygravity"'`; env `HOLYGRAVITY_*`; `RouterConfig.agy_backend`. | **replace** (names) | `DEFAULT_CLAUDE_BACKEND`; realm `holyclauder`; env `HOLYCLAUDER_*`; field `claude_backend`. |
| `routing.py` | `UPLOAD_PATHS={"/agy/upload":"agy",...}`; `ROUTER_OWNED_PREFIXES` includes `/agy`; `resolve_proxy_route` maps `/agy`; docstrings. | **replace** | `/claude/upload` -> `claude`; prefix `/claude`; mapping; docstrings. |
| `__init__.py` | Re-exports `DEFAULT_AGY_BACKEND`, `probe_agy`, `AGY_MEDIA_*`, `is_agy_media`, etc. | **replace** (re-export names) | Rename exports and `__all__` entries. |
| `proxy.py` | Generic HTTP/WS header rules; pgAdmin overrides. | **agent-agnostic** | Keep. |
| `security.py` | Basic auth, CSRF (`X-Requested-With: holygravity`), path containment, filename/MIME sanitizers. | **agent-agnostic** + rename CSRF value | Change CSRF value to `holyclauder`; keep all security logic. |
| `status.py` | `probe_agy`: reads `~/.gemini/antigravity-cli/settings.json`, `antigravity-oauth-token`, `GEMINI_API_KEY`, `AGY_ADC_AUTH`, `GOOGLE_APPLICATION_CREDENTIALS`; modes `gemini_api_key`/`adc`/`oauth`; detail codes; `default_probes()` keys `agy`; `required_ready` checks `checks["agy"]`; `GIT_PLACEHOLDER_NAMES={'HolyGravity User'}`, `GIT_PLACEHOLDER_EMAILS={'mdmt@scigrad.com'}`. | **replace** | New `probe_claude`: check `ANTHROPIC_AUTH_TOKEN` in the rendered `~/.claude/settings.json` `env` block (settled), with `ANTHROPIC_API_KEY`/`CLAUDE_CODE_OAUTH_TOKEN`/`~/.claude/.credentials.json` as alternatives; emit a new `mode`/`detail_code` vocabulary; key `claude`; `required_ready` uses `claude`; rename Git placeholders. Keep `probe_postgres`/`probe_gh`/`probe_git`/`probe_docker` unchanged. |
| `dashboard.py` | 29 matches: checklist item `agy`, `checks.agy`, `gemini_api_key` mode branches, token path command `chmod/rm ~/.gemini/antigravity-cli/antigravity-oauth-token`, order `["agy","postgres","gh","git","docker"]`, links `href="/agy"`, i18n keys `checklist.item.agy.*`, `checklist.agyAction`. | **replace** | `claude` key/hrefs/i18n; new auth hint/command text; keep layout, XSS safety, projects/apps/checkpoints sections. |
| `chrome.py` | `NAV_ITEMS` includes `NavItem("agy","/agy","🤖","nav.agent")`; active-tab regex `/^\/agy(\/|$)/`; brand comments. | **replace** (nav item) | `NavItem("claude","/claude","🤖","nav.agent")`; regex; keep 40px strip, i18n/theme/keyboard runtime. |
| `studio.py` | iframe `id="hg-studio-agy-frame"`, `src="/agy/"`, var `agyFrame`, `refits agy`, storage key `holygravity.studio.splitRatio`. | **replace** (agent iframe) | id/var/src `/claude/`; storage key `holyclauder.*` (with migration if desired); keep splitter/mobile tabs/preview logic. |
| `files.py`, `files_ui.py` | Workspace file browser/editor/ZIP; no agent. | **agent-agnostic** | Identity strings in UI only. |
| `i18n.py` | 106 matches: `nav.agent` label, `hero.startCoding`, `apps.startAgy`, `studio.agentFrameTitle`, `upload.uploadedMedia`, and the full `checklist.item.agy.*` family in EN/TH/ZH (missing/corrupted/race/expired/Gemini key/ADC/perm/mismatch). | **replace** (agent strings in 3 languages) | Rename keys `…agy…` → `…claude…`; rewrite auth guidance to Anthropic API key / Claude login; keep EN/TH/ZH coverage and all other keys. |
| `uploads.py` | `AGY_MEDIA_EXTENSIONS`, `AGY_MEDIA_MIME_TYPES`, `is_agy_media`, comments about bracketed paste; endpoints `/agy/upload`, `/shell/upload`; `is_media` in response. | **replace** (names/semantics verify) | `CLAUDE_MEDIA_*`, `is_claude_media`; verify Claude Code’s image/file attach behaviour before keeping media-vs-`@path` split; pipeline (streaming, limits, TTL, CSRF) unchanged. |
| `apps.py` | Detects in-container/sibling web apps; reserved ports `{22,7681,7682,7683}`; excludes DB ports. | **agent-agnostic** | Keep; reserved ports unchanged. |
| `preview.py` | Streaming HTTP/WS preview; `PREVIEW_NETWORK_NAME="holygravity-preview"`; reserved `{22,5432,7681,7682,7683}`. | **agent-agnostic** + rename | Rename preview network; keep ports/proxy logic. |
| `projects.py` | Projects + checkpoints API. | **agent-agnostic** | Keep; brand in errors only. |
| `checkpoints.py` | Git checkpoints; `UNDO_BACKUP_REF_PREFIX="refs/holygravity/undo-backups/"`, `FALLBACK_COMMITTER_EMAIL="checkpoint@holygravity.local"`, `.gitignore` template header “protected by HolyGravity”. | **agent-agnostic** + rename | Rename ref prefix/email/template; behaviour unchanged. **Note:** renaming the ref prefix orphans existing undo snapshots — acceptable in a fresh image, but call out for migration. |
| `terminal_router_html.py` | Injects Mission Control Strip, keyboard, uploads; `INDEX_PATH_TABS={"/shell/":"shell","/agy/":"agy"}`; `INDEX_PATHS`; upload endpoint selection; media status text; localStorage keys. | **replace** (route/agent) | `/agy/` → `/claude/` in `INDEX_PATH_TABS`, endpoint selector, active-mode script; keep injection, gzip, idempotency, Thai keyboard. |

### 3.7 Docs

| File | Antigravity/agy content | Status | Replacement notes |
| --- | --- | --- | --- |
| `README.md` | 53 matches: one-liner URLs, “Antigravity-first”, `/agy`, `agyy`, Google OAuth, rules, `gemini` volume, toolstack, routes, security, repo layout. | **replace** | Full rewrite of agent sections; keep structure/tables. |
| `GLOSSARY.md` | Defines Terminal router, Dashboard, Database/Preview/Files, Studio, Mission Control Strip; mentions `agy` and `holygravity`. | **agent-agnostic** + rename | Update agent name/brand; vocabulary otherwise carries over. |
| `docs/configuration.md` | 35 matches: env vars, mounts, routes, generated rules, `/agy`. | **replace** (agent sections) | Update env/mounts/routes; keep Postgres/pgAdmin/ports/security reference. |
| `docs/antigravity-auth.md` | 52 matches: Google OAuth headless flow, token paths, `--remote-control`, Gemini API key/ADC. | **delete + replace** | Replace with `docs/claude-auth.md` covering `ANTHROPIC_API_KEY`, `claude auth login`, `claude setup-token`/`CLAUDE_CODE_OAUTH_TOKEN`, `apiKeyHelper`, credential location, headless login, `--dangerously-skip-permissions` caveat. |
| `docs/first-publish.md` | Registry/image/digest specifics for `ddmt/holygravity`. | **agent-agnostic** + replace identity | Re-point to `ddmt/holyclauder` and new digests when published. |
| `docs/runner-provisioning.md` | Self-hosted runner labels/service names `holygravity`. | **agent-agnostic** + rename | Rename runner label/service. |
| `docs/adr/0001-…database-route.md` | pgAdmin under `/database`. | **agent-agnostic** | Keep. |
| `docs/adr/0002-…preview-route…` | `holygravity-preview` bridge. | **agent-agnostic** + rename | Rename network. |
| `docs/adr/0003-…checkpoints…` | `refs/holygravity/…`, brand. | **agent-agnostic** + rename | Rename refs. |
| `docs/agents/{domain,issue-tracker,triage-labels}.md` | Generic agent workflow docs (already mirrored in holyClauder scaffold). | **agent-agnostic** | Keep. |
| `docs/superpowers/plans/*` (10) and `specs/*` (9) | Historical HolyGravity build plans/specs, heavy agy references. | **delete** (recommended) | Not product docs; they describe the Antigravity build. If “copy working tree” is literal, archive under `docs/history/` instead. |
| `CLAUDE.md` (HolyGravity root) | Short project instructions. | **agent-agnostic** + rename | Merge into HolyClauder `CLAUDE.md` as appropriate. |

### 3.8 Tests

23 Node test files (`*.test.mjs`, 267 `test()` cases), 10 Python files (91 `def test_`), 8 shell suites. Full per-file status in Appendix B; the agent-specific tests are:

| Test | File | Status | Required change |
| --- | --- | --- | --- |
| `Dockerfile installs hg-checkpoint, the checkpoint rule seeder, and verifies login-shell aliases` | `agy-checkpoint-rule.test.mjs` | replace | Assert Claude/`hc-checkpoint` paths and `claudey`/`ccc` aliases. |
| `entrypoint invokes the checkpoint rule seeder after the app-deployment rule seeder` | `agy-checkpoint-rule.test.mjs` | replace | New seeder names/order. |
| `profile.d-aliases.sh exposes agyy, checkpoint, and undo aliases in bash` | `agy-checkpoint-rule.test.mjs` | replace | `claudey`, `ccc`, `checkpoint`, `undo`. |
| `Dockerfile installs the app-deployment seeder and reference run scripts` | `agy-deployment-rule.test.mjs` | replace | Seeder rename. |
| `entrypoint invokes the app-deployment rule seeder after the ports rule seeder` | `agy-deployment-rule.test.mjs` | replace | Seeder rename. |
| `Dockerfile installs and makes the ports rule seeder executable and pins Docker CLI` | `agy-ports-rule.test.mjs` | replace | Seeder rename. |
| `entrypoint invokes the ports rule seeder and prepares the Docker socket group` | `agy-ports-rule.test.mjs` | replace | Seeder rename. |
| `Dockerfile installs and makes the rule seeder executable` | `agy-postgres-rule.test.mjs` | replace | Seeder rename. |
| `entrypoint prepares the rules dir and invokes the seeder` | `agy-postgres-rule.test.mjs` | delete | Rules seeding is removed; replace with a test asserting no rule seeding (or drop the case). |
| All 6 `seed-agy-skills.sh …` + `Dockerfile pins both upstream skill repos…` + `entrypoint.sh prepares agent config/skills…` | `agy-skills.test.mjs` (7 tests + helpers) | replace | Rename seeder; plugin format; dest `~/.claude/skills`; superpowers `.claude-plugin`. |
| `every build re-fetches the latest agy manifest` | `publish_workflow.test.mjs` | replace | Pin/refresh Claude version instead. |
| `every script block on /, /agy/, and /shell/ parses…` | `terminal-router-dashboard.test.mjs` | replace | `/claude/`. |
| `language select stays coordinated across Dashboard, /agy/, and /shell/…` | `terminal-router-dashboard.test.mjs` | replace | `/claude/`. |
| `terminal-router.py entrypoint authenticates, serves Dashboard at /, and preserves /shell, /agy, and /database routes` | `terminal-router-security.test.mjs` | replace | `/claude`. |
| `all injected upload… scripts on /agy/ and /shell/ pass JS syntax validation` | `terminal-router-uploads.test.mjs` | replace | `/claude/`. |
| `mixed multi-file drag-and-drop on /agy/…` | `terminal-router-uploads.test.mjs` | replace | `/claude/`. |
| `drags and keyboard-resizes splitter… refits agy` | `terminal-router-studio.test.mjs` | replace | `claude` iframe. |
| `terminal_rewriter_injects_bar_on_shell_and_agy_but_not_database` | `test_terminal_router_dashboard.py` | replace | `/claude`. |
| `real_http_requests_across_dashboard_shell_agy_and_database` | `test_terminal_router_dashboard.py` | replace | `/claude`. |
| `test_terminal_embed_mode_chrome_present_for_agy` | `test_terminal_router_studio.py` | replace | `claude`. |
| `test_gemini_api_key_paired_and_mismatches` + `test_adc_mode_valid_and_missing` + OAuth token tests | `test_terminal_router_status.py` | replace | Anthropic auth model. |
| `test_is_agy_media_classification` | `test_terminal_router_uploads.py` | replace | Rename; re-verify semantics. |
| `test_routing_matches_files_page_and_api_without_proxying`, `test_routing_predicates_protect_all_router_owned_paths`, `test_existing_routes_match_expected_backends` | `test_terminal_router_files.py`, `test_terminal_router_preview.py`, `test_terminal_router_security.py` | replace | `/agy` → `/claude` in expected route maps. |
| `agy_session_smoke.sh` (whole suite) | shell | replace → `claude_session_smoke.sh` | Route, tmux session, process, OAuth screen, skills dir. |
| `docker_lifecycle_smoke.sh` | shell | replace (agent assertions) | `agy --version` → `claude --version`; auto-update env. |
| `release_verify_unit.sh`, `published_image_smoke.sh` | shell | replace (identity/agent) | Image names, gate expectations. |
| `compose_contract_smoke.sh` | shell | replace (identity/env/mounts) | Service/volume/env names; `~/.claude`; `CLAUDE_CONFIG_DIR`. |
| `host_integration_smoke.sh`, `developer_tools_smoke.sh`, `toolchains_smoke.sh` | shell | mostly agnostic + identity | Confirm no agent assertions; identity strings. |
| `docs_contract.test.mjs` | Node | replace | Updated docs/env/mounts/routes. |
| `setup_script.test.mjs` | Node | replace (identity/final prompt) | Repo/image/defaults. |
| `bump-version.test.mjs`, `image-tags.test.mjs`, `debian_dev.test.mjs`, `download.test.mjs`, `entrypoint-docker-socket.test.mjs`, `publish_debian_dev_workflow.test.mjs`, `run-scripts.test.mjs`, `ttyd_runtime.test.mjs` | Node | agent-agnostic + identity | Rename `HOLYGRAVITY_VERSION`, image names; logic unchanged. |
| `terminal-router-database-route.test.mjs`, `terminal-router-files.test.mjs`, `terminal-router-keyboard.test.mjs` | Node | agent-agnostic + route rename | `/agy` occurrences only. |
| `test_checkpoints.py`, `test_terminal_router_apps.py`, `test_terminal_router_checkpoints.py`, `test_terminal_router_files.py`, `test_terminal_router_preview.py`, `test_terminal_router_security.py`, `test_terminal_router_uploads.py` (most tests) | Python | agent-agnostic + identity | Route/package/ref renames. |

### 3.9 CI

| File | Antigravity content | Status | Replacement notes |
| --- | --- | --- | --- |
| `.github/workflows/publish-image.yml` | Name/run-name/image `ddmt/holygravity`; concurrency `holygravity-registry-publish`; runner label `holygravity-linux`; build args `HOLYGRAVITY_VERSION`, `AGY_FETCH_NONCE`; step “every build re-fetches the latest agy manifest”; tag unit tests. | **replace** (identity + fetch step) | `ddmt/holyclauder`; `HOLYCLAUDER_VERSION`; replace manifest nonce with pinned Claude version or install-script nonce; concurrency/label rename; keep tag plan, digest, cache, 4-vCPU resources. |
| `.github/workflows/publish-debian-dev.yml` | Image `ddmt/debian-dev`; runner label; concurrency. | **agent-agnostic** + identity | Rename concurrency/label; keep schedule/build/skip logic. |
| `.github/actionlint.yaml` | Runner label `holygravity-linux`. | **agent-agnostic** + rename | Match renamed label. |

---

## 4. Feature-parity checklist

Routes and product features (one row per surface). “Agent” = the Antigravity/Claude-specific part.

| # | Feature / route | Current behaviour | Claude target | Status |
| --- | --- | --- | --- | --- |
| F1 | Dashboard `/` | Live checklist (agy auth, Postgres, gh, git, Docker), apps, projects, checkpoints | Same, with `claude` auth check | **agent-agnostic** (probe/UI replace) |
| F2 | `/agy` TUI | ttyd 7683, `-b /agy`, tmux `agy`, `agy --dangerously-skip-permissions` | `/claude`, tmux `claude`, `claude --dangerously-skip-permissions` | **replace** |
| F3 | `/shell` | ttyd 7682, `bash -l`, aliases | Same (aliases renamed) | **agent-agnostic** |
| F4 | `/studio` | Split screen `/agy` + preview | `/claude` + preview | **agent-agnostic** (iframe src/labels) |
| F5 | `/files` | Workspace browser, `.env` editor, ZIP | Same | **agent-agnostic** |
| F6 | `/preview/<port>/` | HTTP/WS streaming proxy, in-container + siblings | Same | **agent-agnostic** |
| F7 | `/database` | pgAdmin 4 under SCRIPT_NAME | Same | **agent-agnostic** |
| F8 | `/api/status` | 5 probes, 5s TTL, `?refresh=1`, `required_ready` | `claude` probe + 4 existing | **replace** (probe) |
| F9 | `/api/apps` | Running apps detector, TTL, refresh | Same | **agent-agnostic** |
| F10 | `/api/projects`, `/api/checkpoints/*` | Project list + Git checkpoints | Same | **agent-agnostic** |
| F11 | Uploads `/agy/upload`, `/shell/upload` | Streaming multipart, media attach vs `@path`, TTL prune | `/claude/upload`, `/shell/upload`; verify Claude paste semantics | **replace** (one path + media list) |
| F12 | Mission Control Strip | 40px nav, EN/TH/ZH, System/Light/Dark, keyboard, upload | Same, agent tab → Claude | **agent-agnostic** (nav item/i18n) |
| F13 | Mobile ttyd keyboard | Thai Kedmanee, toggle, upload | Same | **agent-agnostic** |
| F14 | First-run checklist | OAuth/API-key/ADC states, copyable commands | `ANTHROPIC_AUTH_TOKEN` in rendered settings / Claude login states | **replace** |
| F15 | Skill seeding | 68 skills → `~/.gemini/config/skills` symlinks | Baked plugin or `~/.claude/skills` | **replace** |
| F16 | Global rules | Postgres/ports/deploy/checkpoint rules → `~/.gemini/config/rules` | Removed; optionally re-homed to CLAUDE.md/`~/.claude/rules`/skill by ticket #8 | **delete** (per map #1) |
| F17 | App-deployment rule + templates | Compose + run.sh/run.ps1 + Postgres | Same | **agent-agnostic** (prose) |
| F18 | Checkpoints CLI + aliases | `hg-checkpoint`, `checkpoint`, `undo`, hidden refs | `hc-checkpoint` (or same), aliases | **agent-agnostic** (brand) |
| F19 | Companion PostgreSQL | postgres:19, `DATABASE_URL`, PG* | Same | **agent-agnostic** |
| F20 | pgAdmin | Internal service, `/database`, servers.json | Same | **agent-agnostic** |
| F21 | SSH | sshd 22, host 2222, `dev`/TTYD_PASSWORD | Same | **agent-agnostic** |
| F22 | Docker-out-of-Docker | Socket mount, group add | Same | **agent-agnostic** |
| F23 | Toolchains | Go/Rust/.NET/Flutter/C++/TS/uv/Python/Node | Same | **agent-agnostic** |
| F24 | Dev CLI/browser | gh/glab/bdata/Chromium/Playwright/DB clients | Same | **agent-agnostic** |
| F25 | LSPs | none (HolyGravity relies on agy) | Claude Code LSP plugins + server binaries baked | **replace/new** |
| F26 | Setup scripts | Clone/pull, `.env`, mounts, git identity, `/agy` prompt | Same, `/claude` + API key prompt | **replace** (identity/UX) |
| F27 | Publish pipeline | `ddmt/holygravity` multi-tag push | `ddmt/holyclauder:1.0.0` | **replace** (identity) |
| F28 | Release gate | Image/auth/security/toolchain/skills/persistence/lifecycle | Same with Claude checks | **replace** (agent checks) |
| F29 | Docs | README/GLOSSARY/config/auth/ADRs | Rewrite agent docs | **replace/delete** |
| F30 | Versioning | VERSION + bump script + tag script | Same, `HOLYCLAUDER_VERSION` | **agent-agnostic** (rename) |

---

## 5. Identifier and string rename ledger

### 5.1 Names and paths

| Find | Replace with | Where (representative) |
| --- | --- | --- |
| `holygravity` (all-lowercase) | `holyclauder` | compose service/container/network/volume, Postgres user/db, image repo, hostnames, paths, test fixtures, docs |
| `HolyGravity` | `HolyClauder` | brand, comments, labels, defaults, doc titles |
| `HOLYGRAVITY_` | `HOLYCLAUDER_` | every env var (`IMAGE`, `AGENT_DIR`, `TERMINAL_STATE`, `GH_CONFIG_DIR`, `GLAB_CONFIG_DIR`, `BDATA_CONFIG_DIR`, `GIT_CONFIG_DIR`, `DOCKER_SOCKET`, `TERMINAL_PORT`, `WEB_PORT`, `PUBLISHED_PORTS`, `UPLOAD_TTL_DAYS`, `DOWNLOAD_*`, `SKILLS_*`, `ROUTER_*`, `*_BACKEND`, `VERSION`), setup vars (`SETUP_*`, `GIT_NAME`, `GIT_EMAIL`, `CPU_MASK`, …), smoke vars |
| `holygravity_router` | `holyclauder_router` | Python package dir, imports, `sys.path`, Dockerfile copy/chmod/import check, tests |
| `/usr/local/share/holygravity` | `/usr/local/share/holyclauder` | skills stage, manifest, tmux.conf, VERSION, agy-version (remove) |
| `/usr/local/bin/holygravity_router` | `/usr/local/bin/holyclauder_router` | Dockerfile, release-verify |
| `holygravity-chromium` | `holyclauder-chromium` | wrapper filename, Dockerfile copy, toolchain docs |
| `HOLYGRAVITY_CHROMIUM_BINARY` | `HOLYCLAUDER_CHROMIUM_BINARY` | wrapper |
| `seed-agy-*` | `seed-claude-*` | five seeder filenames + Dockerfile/entrypoint/tests |
| `install-agy-skills.sh` | `install-claude-skills.sh` | Dockerfile, tests |
| `hg-checkpoint` | `hc-checkpoint` (recommended; keep `checkpoint` alias) | CLI filename, docs, tests, Dockerfile |
| `refs/holygravity/undo-backups/` | `refs/holyclauder/undo-backups/` | checkpoints.py, ADR-0003, tests |
| `checkpoint@holygravity.local` | `checkpoint@holyclauder.local` | checkpoints.py |
| `managed-by: holygravity` | delete with the seeders; if re-homed: `managed-by: holyclauder` | rule seeders + tests |
| `holygravity-postgresql.md`, `holygravity-ports.md`, `holygravity-app-deployment.md`, `holygravity-checkpoints.md` | delete with the seeders; if re-homed: `holyclauder-*.md` | seeders/docs/tests |
| `holygravity-preview` network | `holyclauder-preview` | compose, preview.py, ADR-0002, tests |
| `holygravity-linux` runner label | `holyclauder-linux` | workflows, actionlint, runner docs |
| `ddmt/holygravity` | `ddmt/holyclauder` | workflows, setup, docs, tests |
| `holygravity-registry-publish`, `holygravity-debian-dev-publish` | `holyclauder-*` | workflow concurrency |
| `git@…/holygravity.git`, `…/holygravity` raw URLs | `…/holyClauder` | setup.sh/ps1, README, runner docs |
| `HolyGravity User` / `mdmt@scigrad.com` | `HolyClauder User` / decide dev default (e.g. `dev@holyclauder.local`) | setup.sh/ps1, status.py, compose pgAdmin email, docs, tests |
| `holygravity.*` localStorage keys | `holyclauder.*` | i18n.py (`lang`, `keyboard.lang`, `theme`), chrome, studio (`studio.splitRatio`), dashboard checklist `collapsed` |
| `X-Requested-With: holygravity` CSRF value | `holyclauder` | security.py + `files_ui.py`/terminal HTML JS + tests |
| `Basic realm="holygravity"` | `holyclauder` | config.py, tests |
| `hg-` HTML/CSS markers/classes (optional) | `hc-` | chrome, dashboard, files_ui, studio, terminal HTML, tests; internal only, safe to defer |

### 5.2 Agent-specific identifiers

| Find | Replace with | Where |
| --- | --- | --- |
| `agy` (binary/route/tmux/probe) | `claude` | s6 terminal service, router, dashboard, chrome, studio, i18n, uploads, entrypoint, release-verify, tests, docs |
| `antigravity` (symlink, dirs, docs) | `claude` (or delete) | Dockerfile symlink, `~/.gemini/antigravity-cli`, docs filename, comments |
| `.gemini` | `.claude` | compose mount, entrypoint constants, seeders, status probe, release-verify, tests |
| `.gemini/config/skills` | `.claude/skills` (or plugin cache) | entrypoint, install/seed scripts, release-verify, tests |
| `.gemini/config/rules` | delete; optionally re-home to `~/.claude/rules` / `CLAUDE.md` / skill | entrypoint, seeders, tests |
| `.gemini/antigravity-cli/settings.json` | `~/.claude/settings.json` (rendered from template, `0600`) | status probe, docs, dashboard hint |
| `.gemini/antigravity-cli/antigravity-oauth-token` | `~/.claude/.credentials.json` (Claude auth) | status probe, dashboard commands, release-verify, smoke test |
| `AGY_*` (`AGY_CLI_DISABLE_AUTO_UPDATE`, `AGY_ADC_AUTH`, `AGY_MANIFEST_URL`, `AGY_FETCH_NONCE`) | `DISABLE_AUTOUPDATER=1`; delete ADC; `CLAUDE_VERSION`/`CLAUDE_FETCH_NONCE` | Dockerfile, compose, env.example, workflow |
| `GEMINI_API_KEY` | `ANTHROPIC_AUTH_TOKEN` (settled non-interactive flow; `ANTHROPIC_API_KEY` is the Console alternative) | compose (commented), env.example, status probe, i18n, docs |
| `GOOGLE_APPLICATION_CREDENTIALS` | delete | compose, env.example, status probe, docs |
| `DEFAULT_AGY_BACKEND` / `agy_backend` / `HOLYGRAVITY_AGY_BACKEND` | `DEFAULT_CLAUDE_BACKEND` / `claude_backend` / `HOLYCLAUDER_CLAUDE_BACKEND` | config.py, terminal-router.py, routing, tests |
| `probe_agy`, `checks.agy`, `checklist.item.agy.*`, `checklist.agyAction`, `nav.agent` link | `probe_claude`, `checks.claude`, `checklist.item.claude.*`, `checklist.claudeAction` | status.py, dashboard.py, i18n.py, tests |
| `AGY_MEDIA_EXTENSIONS`, `AGY_MEDIA_MIME_TYPES`, `is_agy_media` | `CLAUDE_MEDIA_*`, `is_claude_media` | uploads.py, __init__, tests |
| `/agy`, `/agy/`, `/agy/ws`, `/agy/upload` | `/claude`, `/claude/`, `/claude/ws`, `/claude/upload` | routing.py, terminal-router.py, chrome.py, studio.py, terminal_router_html.py, docs, tests |
| tmux session `agy` | `claude` | s6 run, docs, smoke test |
| `terminal-agy` service/dependency/bundle | `terminal-claude` | s6 dirs, Dockerfile COPY/bundle, dependency, tests |
| `agyy` alias | `claudey` (+ `ccc`) | profile.d-aliases.sh, Dockerfile assert, tests, docs |
| `antigravity-tools.md` required skill file | Claude-side reference (verify actual filename in pinned superpowers) | install-agy-skills.sh, release-verify, tests |
| `.antigravity-plugin/plugin.json` | `.claude-plugin/plugin.json` | install-agy-skills.sh superpowers check |
| `agy --version`, `agy-version`, `toolchain.agy*` | `claude --version`, `claude-version`, `toolchain.claude*` | Dockerfile, release-verify, smoke, workflow |

---

## 6. Hidden couplings (must not be missed)

1. **Route ↔ ttyd base path ↔ WebSocket.** `s6 -b /agy` must equal `routing.resolve_proxy_route` `/agy` and ttyd's `/agy/ws`. `INDEX_PATH_TABS` keys are `"/agy/"` **with trailing slash**, while router routes match both. Rename all four together or the keyboard/upload injection silently stops.
2. **tmux session name.** `tmux new -A -s agy` is the identity of the terminal; the smoke test asserts `tmux has-session -t agy` and the process tree. A route rename without the session rename passes HTTP 200 but fails reconnect/resume semantics.
3. **Claude Code refuses `--dangerously-skip-permissions` as root.** The s6 terminal must keep `s6-setuidgid dev`; do not "simplify" by running as root. (Official devcontainer docs.)
4. **Agent state volume must include `.claude.json`.** Claude Code documents that `~/.claude.json` sits *outside* `~/.claude`; mounting only `~/.claude` loses onboarding/trust state. Set `CLAUDE_CONFIG_DIR=/home/dev/.claude` so `.claude.json` is written inside the volume. This is the single most likely parity bug.
5. **Entrypoint hard gate.** `[ -x ~/.local/bin/agy ]` aborts startup. Replace with a `claude` lookup; the native installer puts the launcher in `~/.local/bin` only for the installing user, while the image may install system-wide — verify the final path and assert it.
6. **Skill staging is Antigravity-shaped.** The installer validates `using-superpowers/references/antigravity-tools.md` and reads `.antigravity-plugin/plugin.json`; Claude Code expects `.claude-plugin/plugin.json` and `skills/<name>/SKILL.md`. Staging by flat symlink into `~/.claude/skills` works, but the *contents* of `antigravity-tools.md` may instruct the wrong agent; prefer the Claude plugin/marketplace path.
7. **Rules seeding is deleted, not ported.** HolyGravity writes `~/.gemini/config/rules/*.md`. Per map #1 this surface is removed. If ticket #8 re-homes any guidance, Claude Code does support `~/.claude/rules/*.md` (confirmed in 2.1.340 and official memory docs) and `CLAUDE.md`; preserve the managed-marker/idempotency contract only if re-homed.
8. **Probe vocabulary is Antigravity-specific.** `mode: gemini_api_key|adc|oauth`, `detail_code: token_null_race|access_token_expired_no_refresh|gemini_api_key_ignored_without_provider`, and `required_ready` on `checks.agy` feed dashboard copy and i18n. The settled flow is `ANTHROPIC_AUTH_TOKEN` in the rendered `settings.json`; design a new state machine (`configured|missing|invalid|expired`) rather than renaming keys.
9. **OAuth token path assumption.** The probe and dashboard commands hardcode `~/.gemini/antigravity-cli/antigravity-oauth-token`. Claude Code stores auth under `~/.claude` (`.credentials.json` observed; OAuth/profile variants exist). Do not hardcode a filename without confirming the chosen auth method; `claude auth status` is a safer probe if spawning is acceptable.
10. **Upload media semantics.** `AGY_MEDIA_EXTENSIONS` assumes agy attaches images/videos when a bare absolute path is pasted. Claude Code uses `@path` references and its own image-paste behavior; verify before preserving the media-vs-path split. The streaming/limits/CSRF/TTL pipeline is independent and safe.
11. **Reserved ports are duplicated.** `{7681,7682,7683}` appears in `apps.py`, `preview.py`, and the ports rule. Route/port changes must touch all three.
12. **CSRF value is shared by backend and injected frontend JS.** `X-Requested-With: holygravity` is validated in `security.py` and emitted in `files_ui.py`/`terminal_router_html.py`. Rename both or uploads/file mutations 403.
13. **pgAdmin prefix is byte-sensitive.** `SCRIPT_NAME=/database`, `X-Script-Name: /database`, and the healthcheck `/database/misc/ping` must stay consistent; unrelated to the agent but easy to break during a router sweep.
14. **Identity strings are load-bearing in tests.** `compose_contract_smoke.sh` asserts env/mounts/ports; `docs_contract.test.mjs` cross-checks every `.env` var, mount, and port against docs; `setup_script.test.mjs` asserts option names and final prompt. A partial rename fails CI in non-obvious places.
15. **`.dockerignore` excludes `.claude/`.** If the image is expected to bake `~/.claude` config, it must be created inside the Dockerfile (not copied from the repo context).
16. **`HOLYGRAVITY_PUBLISHED_PORTS` drives a generated agent rule.** Renaming the env without renaming the seeder (or vice versa) leaves stale rules in the volume.
17. **Checkpoint hidden refs are namespaced.** Renaming `refs/holygravity/…` orphans existing undo history; acceptable for a fresh 1.0.0 but should be stated.
18. **Release gate hardcodes `/agy` and `~/.gemini`.** `release-verify.sh` is the publish gate; it must be updated in lockstep with the route/state rename or publishing fails.
19. **`--allow-dangerously-skip-permissions` vs `--dangerously-skip-permissions`.** The latter is the launch flag; the former only exposes it as an option. Use the latter in the tmux command, and consider `skipDangerousModePermissionPrompt` in settings to suppress the confirmation.
20. **Claude Code onboarding state.** `hasCompletedOnboarding` and trust decisions live in `~/.claude.json`; the setup-prompted `ANTHROPIC_AUTH_TOKEN` must not assume the first `claude` launch is non-interactive. Plan for Claude Code’s approval/onboarding prompt or pre-seed onboarding state.

---

## 7. Claude Code replacement facts (primary sources)

### 7.1 Install and pin

- Native installer (Linux/macOS): `curl -fsSL https://claude.ai/install.sh | bash`; channel/version pin via `| bash -s stable` or `| bash -s 2.1.340`. Launcher is `~/.local/bin/claude`, a symlink into `~/.local/share/claude/versions/`. (official `setup` docs; matches local install)
- npm alternative for reproducible images: `npm install -g @anthropic-ai/claude-code@<version>` and set `DISABLE_AUTOUPDATER=1`. (official devcontainer docs)
- Auto-update controls: `DISABLE_AUTOUPDATER=1` (background check), `DISABLE_UPDATES` (all paths), `autoUpdatesChannel` (`stable`/`latest`). (official `setup` docs)
- Local reference: `claude --version` → `2.1.340 (Claude Code)`.

### 7.2 Configuration and state

- `~/.claude/` holds settings, skills, plugins, rules, agents, commands, and session data. `~/.claude.json` holds account details, MCP servers, per-project trust, and global config. (official `claude-directory`)
- `CLAUDE_CONFIG_DIR` relocates the config dir *and* `.claude.json`. To persist across rebuilds: mount a volume at `~/.claude` **and** set `CLAUDE_CONFIG_DIR` to that path. (official `devcontainer`)
- Settings files: user `~/.claude/settings.json`; project `.claude/settings.json`; local `.claude/settings.local.json`; managed `/etc/claude-code/managed-settings.json` on Linux. `env` block, `permissions`, `enabledPlugins`, `extraKnownMarketplaces`, `apiKeyHelper`, `autoUpdatesChannel`, `minimumVersion`. (official `settings`)
- `~/.claude/rules/*.md` is a supported global instruction mechanism (confirmed: 2.1.340 loads `~/.claude/rules/*.md`; official `memory` docs, “Organize rules with .claude/rules/”). `~/.claude/CLAUDE.md` is the user memory file; `/etc/claude-code/CLAUDE.md` is organization-wide.

### 7.3 Authentication

- `ANTHROPIC_API_KEY` environment variable; first launch asks whether to use it. (official `authentication`)
- `claude auth login` / `logout` / `status`; OAuth claude.ai / Console login. (CLI help; official `authentication`)
- `claude setup-token` → long-lived token (`CLAUDE_CODE_OAUTH_TOKEN`) for subscriptions. (CLI help; devcontainer docs)
- `apiKeyHelper` in settings for gateway/credential-helper flows. (official `settings`/`llm-gateway-rollout`)
- Credentials live under `~/.claude`; devcontainer guidance warns `--dangerously-skip-permissions` exposes them, so keep the Docker boundary and loopback bindings.

### 7.4 Plugins and LSPs

- Marketplaces: `claude plugin marketplace add <source>`; install: `claude plugin install <name>@<marketplace>` with `--scope user|project|local`, `--json`, `-y` for non-interactive/CI. (CLI help; official `plugins/loading`, `plugins/publish`)
- Plugin layout: `.claude-plugin/plugin.json` (optional), `skills/<name>/SKILL.md`, `commands/`, `agents/`, `hooks/hooks.json`, `.mcp.json`, `.lsp.json`/`lspServers`. (official `plugins/manifest-reference`)
- Official marketplace already ships the LSP catalog: `pyright-lsp`, `typescript-lsp`, `gopls-lsp`, `rust-analyzer-lsp`, `clangd-lsp`, `jdtls-lsp`, `kotlin-lsp`, `lua-lsp`, `php-lsp`, `ruby-lsp`, `swift-lsp`, `csharp-lsp`. Each `plugin.json` declares `lspServers.<name>.command` (e.g. `pyright-langserver --stdio`, `typescript-language-server --stdio`, `gopls`, `rust-analyzer`, `clangd --background-index`). The **server binaries must be baked into the image**; the plugin only wires them to Claude Code.
- Local `enabledPlugins` demonstrates the shape and the current catalog; `extraKnownMarketplaces` shows `utarn` sourced from `https://github.com/utarn/engineer-skills.git`.

### 7.5 Skills

- Discovery: `~/.claude/skills/<name>/SKILL.md`; plugins contribute `skills/`; a plugin with `SKILL.md` at root loads as a single skill. (official `plugins/manifest-reference`, `claude-directory`)
- Engineer-skills upstream already ships `.claude-plugin/plugin.json` (locally v1.7.0, plugin name `utarn-skills`). Superpowers upstream supports `.claude-plugin/plugin.json` (local cache v7.0.2). HolyGravity pins engineer-skills 1.8.4 and superpowers 7.0.2 — reconcile the versions when baking.

---

## 8. Recommended target architecture (mapping, not implementation)

| HolyGravity seam | HolyClauder target |
| --- | --- |
| Artifacts stage fetches `agy` manifest | Build stage installs pinned `claude` (native installer or npm), asserts `claude --version`, sets `DISABLE_AUTOUPDATER=1` |
| `~/.gemini` named volume `gemini` | `data/claude` / volume `claude` at `/home/dev/.claude`, rendered `settings.json` (`0600`) single-file mounted; `CLAUDE_CONFIG_DIR=/home/dev/.claude` so `.claude.json` persists |
| s6 `terminal-agy` `-b /agy` `tmux -s agy agy --dangerously-skip-permissions` | s6 `terminal-claude` `-b /claude` `tmux -s claude claude --dangerously-skip-permissions`, run as `dev` |
| Router `/agy` + `/agy/upload` + `AGY_BACKEND` | `/claude` + `/claude/upload` + `CLAUDE_BACKEND` |
| `probe_agy` + `checks.agy` + Gemini/ADC modes | `probe_claude` reading `ANTHROPIC_AUTH_TOKEN` in rendered settings, `ANTHROPIC_API_KEY`/`CLAUDE_CODE_OAUTH_TOKEN`, `~/.claude` credentials, or `claude auth status` |
| `~/.gemini/config/skills` symlinks | Baked official/utarn marketplaces + `enabledPlugins`, or `~/.claude/skills` symlinks |
| `~/.gemini/config/rules/*.md` | **delete** per map #1; optional deliberate re-home to `CLAUDE.md` / `~/.claude/rules/*.md` / skill |
| `agy` in i18n/dashboard/chrome/studio | `claude`; rewrite auth copy; add LSP/plugin status only if desired |
| `antigravity-tools.md` / `.antigravity-plugin` | `.claude-plugin/plugin.json` + Claude-side reference docs |

---

## 9. Open questions and risks

1. **`ANTHROPIC_AUTH_TOKEN` consumption.** Map #1 settles the flow (prompted, rendered into `data/claude/settings.json` `0600`, env override for non-interactive). Verify exactly where Claude Code reads it: the `env` block of `settings.json` is the documented mechanism, but whether the token is approved on first launch (as `ANTHROPIC_API_KEY` is) and whether it persists in `.credentials.json` affects the probe and onboarding. Decide whether `claude setup-token`/`CLAUDE_CODE_OAUTH_TOKEN` is offered as an alternative.
2. **Skills delivery: symlink vs plugin cache.** HolyGravity stages a flat directory of 68 skills. Claude Code’s first-class path is plugins/marketplaces. Baking the plugin cache is cleaner but requires running `claude plugin install` at build time (network + marketplace clone); symlinking into `~/.claude/skills` is simpler and preserves the existing seeder semantics. Needs a decision in ticket #4/#5.
3. **Rules guidance, if any.** Map #1 deletes rules seeding. If ticket #8 wants the Postgres/ports/deployment/checkpoint guidance back, decide the carrier (`CLAUDE.md`, `~/.claude/rules/*.md`, or a skill) and whether the managed-marker/idempotency machinery is worth keeping.
4. **Upload media semantics.** Confirm Claude Code’s behavior for pasted absolute paths, `@file` references, and image clipboard paste before keeping `is_claude_media` vs `@path`.
5. **Probe without spawning.** HolyGravity prides the probe on pure-Python inspection. Claude Code credential formats may change across versions; decide whether to read `~/.claude/.credentials.json` (fragile) or call `claude auth status` (stable but spawns a process). This affects the “never spawns the agent” claim and release-gate design.
6. **Default Git identity.** `mdmt@scigrad.com` is a real-looking address. Pick a neutral default (e.g. `dev@holyclauder.local`) and update setup prompts, status placeholder detection, compose pgAdmin email, and docs.
7. **Onboarding non-interactivity.** A fresh `~/.claude` volume triggers Claude Code’s first-launch flow. The setup UX must decide whether to pre-seed `.claude.json` onboarding/trust state or instruct the user to complete the prompt in `/claude`.
8. **Historical docs.** Confirm whether `docs/superpowers/plans|specs` should be deleted or archived under `docs/history/`; they are not product documentation and contain stale Antigravity designs.
9. **`hg-` HTML marker rename.** Optional. Renaming `hg-*` CSS classes/markers changes no behavior but touches many tests; recommend deferring unless brand consistency is required.
10. **Image size.** HolyGravity is 10.75 GiB of a 12 GiB budget. Adding Claude Code plus LSP servers (gopls, rust-analyzer, pyright, TS server, jdtls, etc.) competes for that budget; ticket #7 must size the catalog. Some servers are already present via toolchains (clangd, sourcekit-lsp, kotlin-lsp, pyright, TS server); others are not (gopls, rust-analyzer, jdtls, lua, intelephense, ruby-lsp, csharp-ls).

---

## Appendix A — per-file status matrix

| Area | Files | Status |
| --- | --- | --- |
| Build | `Dockerfile` | replace (agent stage/assert/aliases) |
| Build | `Dockerfile.debian-dev`, `.dockerignore`, `VERSION` | agnostic + identity |
| Compose | `docker-compose.yml` | replace (agent mount/env) |
| Compose | `docker-compose.override.yml`, `.env.example` | agnostic/replace (agent lines) |
| s6 | `terminal-agy/*`, `terminal-router/dependencies.d/terminal-agy` | replace |
| s6 | `terminal-shell/*`, `terminal-router/run`, `sshd/*` | agnostic |
| Config | `config/tmux.conf`, `config/sshd.conf` | agnostic (comments) |
| Scripts | `entrypoint.sh`, `profile.d-aliases.sh`, `seed-agy-skills.sh`, `install-agy-skills.sh` | replace |
| Scripts | `seed-agy-*-rule.sh` (4) | delete (per map #1; optional re-home) |
| Scripts | `hg-checkpoint`, `download.sh`, `install-developer-tools.sh`, `install-language-toolchains.sh`, `pgadmin-entrypoint.sh`, `profile.d-toolchains.sh`, `publish-debian-dev.mjs`, `bump-version.mjs`, `compute-image-tags.mjs` | agnostic + identity (checkpoint CLI rename) |
| Scripts | `release-verify.sh`, `setup.sh`, `setup.ps1`, `holygravity-chromium` | replace/identity |
| Router | `terminal-router.py`, `config.py`, `routing.py`, `__init__.py`, `status.py`, `dashboard.py`, `chrome.py`, `studio.py`, `i18n.py`, `uploads.py`, `terminal_router_html.py` | replace (agent/route/state) |
| Router | `proxy.py`, `security.py`, `apps.py`, `preview.py`, `projects.py`, `checkpoints.py`, `files.py`, `files_ui.py` | agnostic + identity |
| Templates | `run.sh`, `run.ps1` | agnostic + identity |
| Docs | `README.md`, `GLOSSARY.md`, `docs/configuration.md`, `docs/antigravity-auth.md`, `docs/first-publish.md`, `docs/runner-provisioning.md`, ADRs | replace/delete/rename |
| Docs | `docs/agents/*`, root `CLAUDE.md` | agnostic/merge |
| Docs | `docs/superpowers/plans|specs` | delete (or archive) |
| CI | `publish-image.yml`, `publish-debian-dev.yml`, `actionlint.yaml` | replace/identity |
| Tests | see Appendix B | replace/agnostic |

## Appendix B — test inventory

| Test file | Tests | Status | Notes |
| --- | --- | --- | --- |
| `agy-checkpoint-rule.test.mjs` | 10 | replace | Seeder/alias/Dockerfile assertions; 1 alias test, 2 install/order tests |
| `agy-deployment-rule.test.mjs` | 9 | replace | Seeder/install/order |
| `agy-ports-rule.test.mjs` | 16 | replace | Seeder/install/order |
| `agy-postgres-rule.test.mjs` | 18 | replace | Seeder/install/order |
| `agy-skills.test.mjs` | 7 | replace | Seeder/Dockerfile/entrypoint/plugin format |
| `agy_session_smoke.sh` | suite | replace → `claude_session_smoke.sh` | route/tmux/process/OAuth screen/skills |
| `docker_lifecycle_smoke.sh` | suite | replace (agent asserts) | `agy --version`, auto-update |
| `compose_contract_smoke.sh` | suite | replace (identity/env/mounts) | service/volume/env names |
| `host_integration_smoke.sh` | suite | agnostic + identity | routes/mounts/ownership |
| `developer_tools_smoke.sh` | suite | agnostic + identity | no agent |
| `toolchains_smoke.sh` | suite | agnostic | no agent |
| `published_image_smoke.sh`, `release_verify_unit.sh` | suites | replace (identity/agent) | image/gate |
| `bump-version.test.mjs` | 14 | agnostic + identity | `HOLYGRAVITY_VERSION` |
| `image-tags.test.mjs` | 24 | agnostic + identity | image names |
| `debian_dev.test.mjs` | 16 | agnostic + identity | repo name |
| `download.test.mjs` | 8 | agnostic | no agent |
| `entrypoint-docker-socket.test.mjs` | 5 | agnostic | no agent |
| `publish_debian_dev_workflow.test.mjs` | 6 | agnostic + identity | image/label |
| `publish_workflow.test.mjs` | 17 | replace (1) + identity | agy manifest step |
| `run-scripts.test.mjs` | 12 | agnostic | no agent |
| `setup_script.test.mjs` | 38 | replace (identity/prompt) | repo/image/default identity |
| `ttyd_runtime.test.mjs` | 2 | agnostic | no agent |
| `docs_contract.test.mjs` | 11 | replace | env/mount/port/route/docs consistency |
| `terminal-router-dashboard.test.mjs` | 10 | replace (2) + agnostic | `/agy/` script/language tests |
| `terminal-router-database-route.test.mjs` | 2 | agnostic | `/database` |
| `terminal-router-files.test.mjs` | 5 | agnostic + identity | `/files` |
| `terminal-router-keyboard.test.mjs` | 20 | agnostic + route | `/agy/` occurrences |
| `terminal-router-security.test.mjs` | 3 | replace (1) + agnostic | route preservation test |
| `terminal-router-studio.test.mjs` | 8 | replace (1) + agnostic | refits agy |
| `terminal-router-uploads.test.mjs` | 6 | replace (2) + agnostic | `/agy/` upload/paste |
| `test_checkpoints.py` | 9 | agnostic + identity | refs/brand |
| `test_terminal_router_apps.py` | 6 | agnostic | no agent |
| `test_terminal_router_checkpoints.py` | 3 | agnostic | no agent |
| `test_terminal_router_dashboard.py` | 5 | replace (2) + agnostic | `/agy` HTTP/rewriter |
| `test_terminal_router_files.py` | 12 | agnostic | no agent |
| `test_terminal_router_preview.py` | 6 | agnostic + route | owned-path expectations |
| `test_terminal_router_security.py` | 20 | agnostic + route | expected route map |
| `test_terminal_router_status.py` | 14 | replace (3) + agnostic | Gemini/ADC/OAuth |
| `test_terminal_router_studio.py` | 6 | replace (1) + agnostic | agy embed |
| `test_terminal_router_uploads.py` | 10 | replace (1) + agnostic | `is_agy_media` |

**Totals:** 267 Node tests, 91 Python tests, 8 shell suites. Agent-specific tests to rewrite: ~35 named cases plus all route/identity occurrences in ~20 files; the remainder should pass unchanged after package/identity renames.

---

*End of inventory. This document is a research asset only; no production files were modified and no PR was opened.*
