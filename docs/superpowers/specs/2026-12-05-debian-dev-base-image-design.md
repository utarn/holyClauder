# Debian dev base image (`registry2.zarimpun.com/ddmt/debian-dev`)

Date: 2026-12-05
Status: accepted

## Intent

HolyGravity's Dockerfile currently reinstalls a fixed set of Debian 12 apt
build dependencies and recompiles tmux 3.8 on every app build. That work changes
only when Debian publishes a point release, not when the app changes. Move it
into a versioned base image so ordinary app builds reuse it.

The language/toolchain layer (Go, Rust, .NET, Flutter/Dart, Node, Python,
npm/pip globals, Chromium, developer CLIs) stays in the app image. Those
versions change frequently (sometimes daily) and pinning them in a shared base
would force a base rebuild every time one tool moves.

## Goals

- Publish `registry2.zarimpun.com/ddmt/debian-dev:<Debian major.minor>` —
  currently `12.15`.
- The base contains Debian 12 plus the union of the two build stages' apt
  dependencies and a compiled, stripped tmux 3.8 in `/usr/local`.
- Rebuild and push only when Debian's point release changes. If the tag already
  exists, do nothing unless forced.
- The main Dockerfile consumes the pinned base, drops the `tmux-builder` stage,
  and drops the `artifacts` stage's apt install.
- The publisher is deterministic, verifies the base before pushing, and is
  idempotent.
- Implement in a git worktree via a subagent, then merge to `main` locally.

## Non-goals

- No language toolchains, CLIs, Chromium, Python/npm packages, or app files in
  the base.
- No change to the runtime image's tooling or behavior.
- No arm64 build. No multi-platform manifest.
- No floating `12` tag. The app pins the exact `12.15` tag for reproducibility.

## Constraints

- `debian:12` currently reports `12.15` via `/etc/debian_version`; the base tag
  is derived from that value.
- The `ddmt` registry project is publicly pullable. Pushing uses the existing
  `REGISTRY_USERNAME`/`REGISTRY_PASSWORD` secrets in CI; locally the Docker
  credential store already has `registry2.zarimpun.com` auth.
- Keep `ARG TMUX_VERSION=3.8` in the main Dockerfile: `tests/docs_contract.test.mjs`
  requires it and its value in the README.
- Tests and builds stay within 4 vCPUs (`taskset -c 0-3`; buildx
  `--resource cpu-quota=400000 --resource cpu-period=100000`).

## Approaches considered

1. **Separate `Dockerfile.debian-dev` + idempotent publisher** (chosen). Clean
   ownership boundary; the base can be rebuilt independently; the skip-if-tag-
   exists rule lives in one tested script.
2. **Single Dockerfile with a `debian-dev` target.** Keeps pins together but
   couples the slow base recipe to the app file and makes "build only the base"
   awkward.
3. **Manual build and push only.** Simplest, but nothing enforces the
   "do not rebuild unless Debian bumps" rule.

## Design

### `Dockerfile.debian-dev`

- `ARG DEBIAN_BASE=debian:12`; `FROM --platform=linux/amd64 ${DEBIAN_BASE}`.
- Install the deduplicated union of the current build-stage packages:
  `ca-certificates curl jq xz-utils bison build-essential libevent-dev
  libncurses-dev pkg-config`. Keep the BuildKit apt cache mount and the
  `APT::Keep-Downloaded-Packages` pattern already used by the repo.
- `COPY scripts/download.sh`, download tmux `3.8` by pinned SHA-256, configure
  with `--prefix=/usr/local`, build, `make install` into `/usr/local`, strip the
  binary, assert `tmux -V` equals `tmux 3.8`, and remove sources.
- Emit OCI labels recording the Debian point release and tmux version.
- No `CMD`/`ENTRYPOINT`; the image is a build base.

### Publisher: `scripts/publish-debian-dev.mjs`

A Node script, following `scripts/compute-image-tags.mjs`'s style, so the
version logic is unit-testable without Docker.

- Resolve the Debian version:
  `docker run --rm --platform linux/amd64 debian:12 cat /etc/debian_version`,
  then parse `major.minor` and validate it.
- Tag is the version itself (`12.15`).
- `docker manifest inspect registry2.zarimpun.com/ddmt/debian-dev:12.15`:
  if it succeeds and `--force` was not passed, print a clear skip message and
  exit 0. That is the "no Debian minor update → do not rebuild" rule.
- Otherwise build with `docker buildx build --platform linux/amd64
  --resource cpu-quota=400000 --resource cpu-period=100000
  -f Dockerfile.debian-dev --build-arg DEBIAN_BASE=... --load`, verify the
  loaded image (`/etc/debian_version`, `tmux -V`, dpkg package checks), tag it
  for the registry, push, and confirm the remote manifest.
- Flags: `--force`, `--dry-run`, `--no-push`, `--debian-base <ref>`,
  `--help`.
- Export the pure helpers (`parseDebianVersion`, `tagForVersion`,
  `shouldBuild`) for tests.

### `.github/workflows/publish-debian-dev.yml`

- Daily `schedule` plus `workflow_dispatch` with a `force` boolean.
- Runs on the existing `holygravity-linux` self-hosted runner, serialized with
  its own concurrency group.
- Logs in with `REGISTRY_USERNAME`/`REGISTRY_PASSWORD`, runs the publisher, and
  writes the resolved Debian version, tag, and push/skip result to the job
  summary. A normal run is a no-op once the current point release's tag exists.

### Main `Dockerfile`

- Replace `ARG DEBIAN_BASE=debian:12` with
  `ARG DEBIAN_DEV_BASE=registry2.zarimpun.com/ddmt/debian-dev:12.15` and build
  the `artifacts` stage from it.
- Remove the `artifacts` apt install (the base provides its tools).
- Delete the whole `tmux-builder` stage.
- Copy `/usr/local/bin/tmux` and its man page from the `artifacts` stage into
  the runtime stage.
- Keep `ARG TMUX_VERSION=3.8` and the build-time tmux assertion.

### Docs

- README: Debian row explains the base image; build prerequisites mention
  `debian-dev`; publishing section documents the base image and its tag rule;
  file tree gains `Dockerfile.debian-dev` and the publisher.

### Tests

- `tests/debian_dev.test.mjs`: unit tests for version parsing (including
  malformed input), tag derivation, CLI flag parsing, and the skip/build
  decision.
- Existing `node --test tests/*.test.mjs` and
  `bash tests/release_verify_unit.sh` must stay green.
- Local build check: build `Dockerfile.debian-dev`, run `tmux -V`, then resolve
  the main Dockerfile's base stage far enough to prove the new `FROM` works.
  A full 10+ GiB app build/release gate is out of scope for the implementation
  loop; it remains the existing publish workflow's job.

## Success criteria

- `scripts/publish-debian-dev.mjs` on this host derives `12.15`, builds and
  pushes `registry2.zarimpun.com/ddmt/debian-dev:12.15`, and a second run exits
  with "skip" and does not build or push.
- The main Dockerfile resolves its `FROM` from the published base and still
  produces tmux 3.8 in the runtime stage.
- All Node tests and the release-verify unit suite pass.

## Calls left to the builder

- Exact publisher output wording and flag error text.
- Whether the CI workflow also triggers on pushes that touch the base recipe
  (the tag-exists rule makes that a no-op until the point release changes).
- README wording and placement details.
