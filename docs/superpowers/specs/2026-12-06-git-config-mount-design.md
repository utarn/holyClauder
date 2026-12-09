# Host Git configuration in the container

Date: 2026-12-06
Status: approved

## Intent

Commits made inside HolyClauder should use the same Git identity and global
settings as the host, without the user editing a second config by hand. The
setup scripts should collect a missing identity once, write it with
`git config --global`, and expose the host's global config to the container
through a new bind mount.

## Goals

- In both `scripts/setup.sh` and `scripts/setup.ps1`, prompt for `user.name`
  and/or `user.email` **only when that value is missing**.
- Write a supplied value with `git config --global user.name "<name>"` or
  `git config --global user.email "<email>"`. Never overwrite a value that is
  already set.
- Copy the host's active global Git config file to
  `${HOLYCLAUDER_GIT_CONFIG_DIR:-./data/git}/config`.
- Mount `${HOLYCLAUDER_GIT_CONFIG_DIR:-./data/git}` at
  `/home/dev/.config/git` in both `docker-compose.yaml` and
  `docker-compose.full.yaml`.
- Create the mount root during setup and document it in `.env.example`,
  `docs/configuration.md`, and the setup options.
- Add `-SkipGitConfig` / `HOLYCLAUDER_SETUP_GIT=0`, plus
  `HOLYCLAUDER_GIT_NAME` / `HOLYCLAUDER_GIT_EMAIL` for non-interactive runs.
- Do not edit `Dockerfile`, do not bump `VERSION`, and do not rebuild the image.
- Push the change with `[skip ci]` so `publish-image.yml` does not run.

## Non-goals

- Syncing config written inside the container back to the host.
- Copying SSH keys, credential helpers, or secret material.
- Rewriting `include.path` entries or flattening the config.
- Supporting a Docker named volume for this config directory.
- Prompting on every run or blocking a non-interactive setup.

## Anti-goals

- Overwriting an existing `user.name` or `user.email`.
- Hanging `curl | bash` or `irm | iex` when stdin is not interactive.
- Changing the image build, tag, or rebuild trigger.

## Constraints

- `setup.sh` stays `shellcheck`-clean; `setup.ps1` stays PowerShell 5.1
  compatible (no `??`, no ternary).
- The tests run `setup.ps1` under `pwsh` on Linux and must keep passing.
- Compose contract and docs contract tests hardcode the mount count; both
  Compose files, `docs/configuration.md`, and those tests must change together.
- The setup scripts are re-run frequently; the identity prompt must not appear
  when both values already exist.
- Git reads `/home/dev/.config/git/config` as the global config when
  `~/.gitconfig` is absent, matching the existing `/home/dev/.config/*` mount
  pattern.
- The final push must not trigger the image workflow.

## Approaches

1. **Copy the active host global config file into a directory mount (chosen).**
   Copy `~/.gitconfig`, or the XDG file when that is the one present, to
   `./data/git/config`; mount the directory at `/home/dev/.config/git`.
   Preserves the host's settings verbatim and fits the existing config-dir
   mount pattern.
2. Flatten `git config --global --list` into a generated file. Resolves
   includes but rewrites multi-valued keys and loses comments/formatting.
3. Bind the host `~/.gitconfig` file directly at `/home/dev/.gitconfig`.
   Rejected: single-file binds need the file to exist before Compose starts and
   do not fit the directory-mount convention.

## Design

### Identity

- Read `git config --global user.name` and `user.email`.
- If a value is missing:
  - Use `HOLYCLAUDER_GIT_NAME` / `HOLYCLAUDER_GIT_EMAIL` when set.
  - Otherwise, when the session is interactive, prompt for the missing value
    with no default (the value is missing) and write it with
    `git config --global`.
  - Otherwise, warn that the identity is unset and continue; never block.
- If both values are present, do not prompt and do not rewrite them.

### Copy

- Resolve the source in this order: `$HOME/.gitconfig`, then
  `${XDG_CONFIG_HOME:-$HOME/.config}/git/config`.
- Create `${HOLYCLAUDER_GIT_CONFIG_DIR:-./data/git}` and copy the source to
  `<dir>/config`. If no source exists, leave the directory empty and warn once.
- Mode `0755` on the directory; `setup.ps1` still applies its existing
  `Everyone` ACL treatment to Windows mount roots.

### Configuration

| Setting | Default | Meaning |
| --- | --- | --- |
| `HOLYCLAUDER_GIT_CONFIG_DIR` | `./data/git` | Host directory mounted at `/home/dev/.config/git`. |
| `HOLYCLAUDER_SETUP_GIT` / `-SkipGitConfig` | `1` / absent | `0` skips identity prompting and the copy. |
| `HOLYCLAUDER_GIT_NAME` | empty | Identity name for non-interactive runs. |
| `HOLYCLAUDER_GIT_EMAIL` | empty | Identity email for non-interactive runs. |

### Compose and docs

- Add the mount to both Compose files with the same default and target.
- Add `HOLYCLAUDER_GIT_CONFIG_DIR` to `.env.example`.
- Document the variable, mount host/target/mapping, and the setup flags in
  `docs/configuration.md` and the README setup options.
- Update `tests/docs_contract.test.mjs` mount counts (quick 6→7, full 7→8) and
  `tests/compose_contract_smoke.sh` expected volumes, reach dirs, env markers,
  and headers.

### Tests

- `setup.sh`: run `--no-start` with a temporary `HOME` and
  `HOLYCLAUDER_GIT_NAME`/`HOLYCLAUDER_GIT_EMAIL`, then assert the temporary
  `~/.gitconfig` and `data/git/config` both contain the identity.
- `setup.ps1`: the same behavioral test under `pwsh` on Linux.
- Both scripts: assert `data/git` is created and the existing tests still pass.
- Contract tests: assert `git config --global`, the new environment names, the
  flag, and the Compose mount.

### Release

No `Dockerfile` change, no `VERSION` bump. The final commit carries `[skip ci]`
and is pushed to `main`; confirm no new `publish-image.yml` run appears.

## Left to the builder

- Exact prompt wording and whether to echo the accepted value.
- Whether to reject an obviously empty answer by re-prompting (default: ask
  once, then skip with a warning).
- Whether to copy the config before or after the identity write (default:
  after, so the new values are included).
- Whether to include the host's XDG config when both files exist (default:
  copy the primary `~/.gitconfig` only).
