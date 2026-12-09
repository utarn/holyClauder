# Debian dev base image Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move HolyClauder's rarely-changing Debian 12 build layer (apt build dependencies + compiled tmux 3.8) into an idempotently published `registry2.zarimpun.com/ddmt/debian-dev:<Debian major.minor>` base image, and consume it from the app Dockerfile.

**Architecture:** A new `Dockerfile.debian-dev` builds the base. A Node publisher reads `/etc/debian_version` from `debian:12`, skips when the derived tag already exists, otherwise builds, verifies, pushes, and re-checks the remote manifest. The main Dockerfile builds its `artifacts` stage `FROM` the pinned base and copies tmux into the runtime stage; the `tmux-builder` stage disappears.

**Tech Stack:** Docker/BuildKit, Debian 12, Node.js ESM scripts (`node:test`), GitHub Actions, bash.

**Spec:** `docs/superpowers/specs/2026-12-05-debian-dev-base-image-design.md`

## Global Constraints

- Platform is `linux/amd64` only; no arm64 and no multi-platform manifest.
- Base tag is Debian `major.minor`, currently `12.15`; derive it from `debian:12`'s `/etc/debian_version`.
- Base image reference: `registry2.zarimpun.com/ddmt/debian-dev`.
- Base apt packages, exactly: `ca-certificates curl jq xz-utils bison build-essential libevent-dev libncurses-dev pkg-config`.
- tmux is `3.8` with SHA-256 `e79c699c7e949dccd0a4a125e17b8d1261e311b16979dbc8eb34542f3966d82e`.
- Keep `ARG TMUX_VERSION=3.8` in the main `Dockerfile` (docs contract test requires it).
- Tests and builds use at most 4 vCPUs: `taskset -c 0-3` for test commands; buildx `--resource cpu-quota=400000 --resource cpu-period=100000`.
- Publisher must fail loudly on build/push/auth errors; only a successful `docker manifest inspect` may count as "already published".

## Review Focus

- `docker manifest inspect` failing for a reason other than "not found" (auth/network) must not be reported as success; the subsequent build/push must run and surface the real error.
- A malformed or unexpected `/etc/debian_version` (trailing newline, no point release, `bookworm/sid`) must be rejected, never used as an image tag.
- The app Dockerfile must not silently fall back to `debian:12` when the pinned base tag is missing; it should fail at `FROM` resolution.
- tmux's pinned SHA mismatch must fail the base build closed.
- The new `FROM` must not introduce arm64 or platform drift.

---

### Task 1: Build the Debian dev base image recipe

**Files:**
- Create: `Dockerfile.debian-dev`
- Test: build and run the image (verification step)

**Interfaces:**
- Produces: an image whose `/usr/local/bin/tmux` is tmux 3.8 and whose dpkg database has every package in the Global Constraints apt list.
- Produces: build args `DEBIAN_BASE` (default `debian:12`), `TMUX_VERSION` (default `3.8`), `DEBIAN_VERSION` (default `unknown`, used only for a label).

- [ ] **Step 1: Create `Dockerfile.debian-dev`**

Use this structure (comment text may be adjusted, values must not):

```dockerfile
# syntax=docker/dockerfile:1
# HolyClauder Debian build base: apt build dependencies and tmux 3.8.
# Rebuilt only when Debian's point release changes.
ARG DEBIAN_BASE=debian:12
FROM --platform=linux/amd64 ${DEBIAN_BASE}

ENV DEBIAN_FRONTEND=noninteractive \
    HOLYCLAUDER_DOWNLOAD_CACHE=/var/cache/holyclauder/downloads

ARG TMUX_VERSION=3.8
ARG TMUX_SHA256=e79c699c7e949dccd0a4a125e17b8d1261e311b16979dbc8eb34542f3966d82e
ARG DEBIAN_VERSION=unknown

RUN --mount=type=cache,id=holyclauder-apt-debian-dev,target=/var/cache/apt,sharing=locked \
    rm -f /etc/apt/apt.conf.d/docker-clean \
    && apt-get update && apt-get install -y --no-install-recommends \
    -o APT::Keep-Downloaded-Packages=true \
    ca-certificates curl jq xz-utils bison build-essential libevent-dev libncurses-dev pkg-config \
    && rm -rf /var/lib/apt/lists/*

COPY --chmod=0755 scripts/download.sh /usr/local/bin/download.sh

RUN --mount=type=cache,target=/var/cache/holyclauder,sharing=locked \
    set -eux; \
    download.sh \
      "https://github.com/tmux/tmux/releases/download/${TMUX_VERSION}/tmux-${TMUX_VERSION}.tar.gz" \
      "$TMUX_SHA256" /tmp/tmux.tar.gz; \
    mkdir -p /tmp/tmux-src; \
    tar -xzf /tmp/tmux.tar.gz -C /tmp/tmux-src --strip-components=1; \
    cd /tmp/tmux-src; \
    ./configure --prefix=/usr/local; \
    make -j"$(nproc)"; \
    make install; \
    strip /usr/local/bin/tmux; \
    test "$(/usr/local/bin/tmux -V)" = "tmux ${TMUX_VERSION}"; \
    rm -rf /tmp/tmux-src /tmp/tmux.tar.gz

LABEL org.opencontainers.image.title="HolyClauder Debian dev base" \
      org.opencontainers.image.description="Debian build base for HolyClauder" \
      org.opencontainers.image.version="${DEBIAN_VERSION}" \
      com.holyclauder.tmux.version="${TMUX_VERSION}"
```

- [ ] **Step 2: Build the image**

Run:

```bash
docker buildx build --platform linux/amd64 \
  --resource cpu-quota=400000 --resource cpu-period=100000 \
  -f Dockerfile.debian-dev --build-arg DEBIAN_VERSION=12.15 \
  -t holyclauder/debian-dev:local --load .
```

Expected: exit 0.

- [ ] **Step 3: Verify the base contract**

Run:

```bash
docker run --rm --platform linux/amd64 holyclauder/debian-dev:local bash -ec '
  set -eux
  tmux -V
  test "$(tmux -V)" = "tmux 3.8"
  for pkg in ca-certificates curl jq xz-utils bison build-essential libevent-dev libncurses-dev pkg-config; do
    dpkg-query -W -f="\${Status}" "$pkg" | grep -q "install ok installed"
  done
  test -f /usr/local/share/man/man1/tmux.1
'
```

Expected: prints `tmux 3.8`, exits 0.

- [ ] **Step 4: Commit**

```bash
git add Dockerfile.debian-dev
git commit -m "feat: add Debian dev base image recipe"
```

---

### Task 2: Publisher script and unit tests

**Files:**
- Create: `scripts/publish-debian-dev.mjs`
- Create: `tests/debian_dev.test.mjs`

**Interfaces:**
- Consumes: `Dockerfile.debian-dev` from Task 1.
- Produces (named exports): `DEFAULT_DEBIAN_BASE = 'debian:12'`, `DEFAULT_IMAGE = 'registry2.zarimpun.com/ddmt/debian-dev'`, `DEFAULT_TMUX_VERSION = '3.8'`, `parseDebianVersion(raw: string): string`, `tagForVersion(raw: string): string`, `shouldBuild({ force: boolean, exists: boolean }): boolean`, `parseArgs(argv: string[]): { force, dryRun, noPush, debianBase, image, help }`, `main(argv?: string[]): void`.
- Produces (process outputs): stdout and `$GITHUB_OUTPUT` lines `version=`, `tag=`, `action=<skip|build|dry-run>`; `$GITHUB_STEP_SUMMARY` markdown when set.
- CLI flags: `--force`, `--dry-run`, `--no-push`, `--debian-base <ref>`, `--image <ref>`, `-h`/`--help`.

- [ ] **Step 1: Write the failing tests**

Create `tests/debian_dev.test.mjs`:

```js
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

import {
  DEFAULT_DEBIAN_BASE,
  DEFAULT_IMAGE,
  DEFAULT_TMUX_VERSION,
  parseArgs,
  parseDebianVersion,
  shouldBuild,
  tagForVersion,
} from '../scripts/publish-debian-dev.mjs';

test('parseDebianVersion keeps the Debian major.minor', () => {
  assert.equal(parseDebianVersion('12.15\n'), '12.15');
  assert.equal(parseDebianVersion('13.0'), '13.0');
});

test('parseDebianVersion rejects anything that is not major.minor', () => {
  for (const raw of ['', '   ', '12', '12.15.1', 'bookworm', 'bookworm/sid', 'v12.15']) {
    assert.throws(() => parseDebianVersion(raw), /Debian version/);
  }
});

test('tagForVersion is the Debian major.minor itself', () => {
  assert.equal(tagForVersion('12.15'), '12.15');
  assert.equal(tagForVersion('12.15\n'), '12.15');
  assert.throws(() => tagForVersion('latest'), /Debian version/);
});

test('shouldBuild skips an existing tag unless forced', () => {
  assert.equal(shouldBuild({ force: false, exists: true }), false);
  assert.equal(shouldBuild({ force: true, exists: true }), true);
  assert.equal(shouldBuild({ force: false, exists: false }), true);
  assert.equal(shouldBuild({ force: true, exists: false }), true);
});

test('parseArgs applies defaults', () => {
  assert.deepEqual(parseArgs([]), {
    force: false,
    dryRun: false,
    noPush: false,
    debianBase: DEFAULT_DEBIAN_BASE,
    image: DEFAULT_IMAGE,
    help: false,
  });
});

test('parseArgs parses booleans and valued flags', () => {
  assert.deepEqual(
    parseArgs([
      '--force',
      '--dry-run',
      '--no-push',
      '--debian-base',
      'debian:13',
      '--image',
      'example/dev:1',
    ]),
    {
      force: true,
      dryRun: true,
      noPush: true,
      debianBase: 'debian:13',
      image: 'example/dev:1',
      help: false,
    },
  );
});

test('parseArgs accepts --help and rejects unknown or valueless flags', () => {
  assert.equal(parseArgs(['--help']).help, true);
  assert.equal(parseArgs(['-h']).help, true);
  assert.throws(() => parseArgs(['--bogus']), /unknown argument/);
  assert.throws(() => parseArgs(['--debian-base']), /missing value/);
});

test('defaults match the base Dockerfile', () => {
  const dockerfile = readFileSync(
    fileURLToPath(new URL('../Dockerfile.debian-dev', import.meta.url)),
    'utf8',
  );
  const base = dockerfile.match(/^ARG DEBIAN_BASE=(\S+)$/m);
  const tmux = dockerfile.match(/^ARG TMUX_VERSION=(\S+)$/m);
  assert.equal(base?.[1], DEFAULT_DEBIAN_BASE);
  assert.equal(tmux?.[1], DEFAULT_TMUX_VERSION);
});
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `taskset -c 0-3 node --test tests/debian_dev.test.mjs`

Expected: FAIL because `scripts/publish-debian-dev.mjs` does not exist.

- [ ] **Step 3: Implement the publisher**

Create `scripts/publish-debian-dev.mjs`. Follow `scripts/compute-image-tags.mjs` for style (header comment, `fail()` to stderr + exit 1, `USAGE`). Required behavior:

- `parseDebianVersion(raw)` trims and requires `/^\d+\.\d+$/`; returns the trimmed string; on mismatch `throw new Error(\`invalid Debian version '${raw}': expected major.minor\`)`.
- `tagForVersion(raw)` returns `parseDebianVersion(raw)`.
- `shouldBuild({ force, exists })` returns `force || !exists`.
- `parseArgs(argv)` as tested. Unknown option → `fail(\`unknown argument '${arg}' (run with --help)\`)`; missing value → `fail(\`missing value for '${arg}'\`)`.
- Resolve the version with `docker run --rm --platform linux/amd64 ${debianBase} cat /etc/debian_version`; throw/fail with stderr if the command fails.
- `imageExists(ref)` runs `docker manifest inspect ref`; return `status === 0` (do not treat nonzero as a verified "absent" for any purpose other than attempting the build).
- Build command:
  ```text
  docker buildx build --platform linux/amd64
    --resource cpu-quota=400000 --resource cpu-period=100000
    -f Dockerfile.debian-dev
    --build-arg DEBIAN_BASE=<debianBase>
    --build-arg TMUX_VERSION=<DEFAULT_TMUX_VERSION>
    --build-arg DEBIAN_VERSION=<version>
    --load -t <image>:<tag> .
  ```
- Verify the built image before pushing, in one `docker run --rm --platform linux/amd64 <ref> bash -ec` step: `/etc/debian_version` equals the full resolved version, `tmux -V` equals `tmux 3.8`, and each apt package is `install ok installed`.
- Unless `--no-push`, run `docker push <ref>` and then require `imageExists(ref)` to succeed; a failure there is fatal.
- `--dry-run` prints the plan and never invokes Docker.
- Skip path: when `!shouldBuild(...)`, print that the tag exists and exit 0 with `action=skip`.
- `main()` runs only when the file is executed directly:
  ```js
  import { pathToFileURL } from 'node:url';
  const invoked = process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href;
  if (invoked) { main(); }
  ```
- Emit `version=`, `tag=`, `action=` to stdout, append the same to `$GITHUB_OUTPUT` when set, and append a short markdown summary to `$GITHUB_STEP_SUMMARY` when set.

- [ ] **Step 4: Run the tests and confirm they pass**

Run: `taskset -c 0-3 node --test tests/debian_dev.test.mjs`

Expected: PASS (8 tests).

- [ ] **Step 5: Smoke-test the CLI without Docker**

Run:

```bash
node scripts/publish-debian-dev.mjs --help
node scripts/publish-debian-dev.mjs --dry-run
```

Expected: help text exits 0; `--dry-run` prints `version=12.15`, `tag=12.15`, `action=dry-run` and does not build.

- [ ] **Step 6: Commit**

```bash
git add scripts/publish-debian-dev.mjs tests/debian_dev.test.mjs
git commit -m "feat: add idempotent Debian dev base publisher"
```

---

### Task 3: Consume the base from the main Dockerfile

**Files:**
- Modify: `Dockerfile` (header ARGs, `artifacts` stage, remove `tmux-builder`, runtime `COPY`)

**Interfaces:**
- Consumes: `registry2.zarimpun.com/ddmt/debian-dev:12.15` (produced by Task 2's publisher; for local verification use `--build-arg DEBIAN_DEV_BASE=...`).
- Produces: `artifacts` stage now contains `/usr/local/bin/tmux` and `/usr/local/share/man/man1/tmux.1`.

- [ ] **Step 1: Replace the Debian base ARG**

Change `ARG DEBIAN_BASE=debian:12` to:

```dockerfile
# Prebuilt Debian build layer (apt build deps + tmux 3.8), published by
# scripts/publish-debian-dev.mjs and tagged with the Debian point release.
ARG DEBIAN_DEV_BASE=registry2.zarimpun.com/ddmt/debian-dev:12.15
```

- [ ] **Step 2: Rebase the artifacts stage and drop its apt install**

Change `FROM --platform=linux/amd64 ${DEBIAN_BASE} AS artifacts` to `${DEBIAN_DEV_BASE}`. Delete the `RUN --mount=type=cache,id=holyclauder-apt-artifacts,...` apt block; keep `ENV DEBIAN_FRONTEND=noninteractive`, the download-jobs ENV, the download-cache ENV, and the `COPY --chmod=0755 scripts/download.sh`.

- [ ] **Step 3: Delete the tmux-builder stage**

Remove the whole `# Stage: tmux-builder` block (`FROM ${DEBIAN_BASE} AS tmux-builder` through its final `rm -rf /tmp/tmux-src /tmp/tmux.tar.gz`).

- [ ] **Step 4: Copy tmux from the artifacts stage**

In the runtime stage, change both:

```dockerfile
COPY --from=tmux-builder /out/usr/local/bin/tmux /usr/local/bin/tmux
COPY --from=tmux-builder /out/usr/local/share/man/man1/tmux.1 /usr/local/share/man/man1/tmux.1
```

to use `--from=artifacts`.

- [ ] **Step 5: Assert there is no `debian:12` fallback**

Run:

```bash
! grep -qE '^ARG DEBIAN_BASE=' Dockerfile
grep -qE '^ARG DEBIAN_DEV_BASE=registry2\.zarimpun\.com/ddmt/debian-dev:12\.15$' Dockerfile
grep -q 'FROM --platform=linux/amd64 ${DEBIAN_DEV_BASE} AS artifacts' Dockerfile
```

Expected: exit 0.

- [ ] **Step 6: Verify FROM resolution and tmux presence**

Run:

```bash
docker buildx build --platform linux/amd64 --target artifacts \
  --build-arg DEBIAN_DEV_BASE=holyclauder/debian-dev:local \
  -t holyclauder/artifacts-check --load .
docker run --rm --platform linux/amd64 --entrypoint /usr/local/bin/tmux \
  holyclauder/artifacts-check -V
docker run --rm --platform linux/amd64 --entrypoint sh holyclauder/artifacts-check -c \
  'test -x /out/usr/local/bin/ttyd && test -x /out/home/dev/.local/bin/claude'
```

Expected: `tmux 3.8`; artifacts exist; exit 0. A full runtime build is intentionally not run here (10+ GiB); the publish workflow covers it.

- [ ] **Step 7: Run the docs/contract tests that parse the Dockerfile**

Run: `taskset -c 0-3 node --test tests/docs_contract.test.mjs tests/image-tags.test.mjs`

Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add Dockerfile
git commit -m "refactor: build from the Debian dev base image"
```

---

### Task 4: Scheduled publish workflow

**Files:**
- Create: `.github/workflows/publish-debian-dev.yml`
- Create: `tests/publish_debian_dev_workflow.test.mjs`

**Interfaces:**
- Consumes: `scripts/publish-debian-dev.mjs` (Task 2), `REGISTRY_USERNAME`/`REGISTRY_PASSWORD` secrets.
- Produces: a daily + manual workflow that publishes only when the Debian point release tag is new.

- [ ] **Step 1: Write the failing workflow contract test**

Create `tests/publish_debian_dev_workflow.test.mjs`:

```js
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const workflow = readFileSync(
  fileURLToPath(new URL('../.github/workflows/publish-debian-dev.yml', import.meta.url)),
  'utf8',
);

test('runs daily and by manual dispatch with a force input', () => {
  assert.match(workflow, /^ {2}schedule:$/m);
  assert.match(workflow, /^ {4}- cron: "/m);
  assert.match(workflow, /^ {2}workflow_dispatch:$/m);
  assert.match(workflow, /^ {6}force:$/m);
  assert.match(workflow, /^ {8}type: boolean$/m);
});

test('targets the dedicated runner and is serialized', () => {
  assert.match(workflow, /^ {4}runs-on: holyclauder-linux$/m);
  assert.match(workflow, /^ {2}group: holyclauder-debian-dev-publish$/m);
  assert.match(workflow, /^ {2}cancel-in-progress: false$/m);
});

test('publishes registry2.zarimpun.com/ddmt/debian-dev', () => {
  assert.match(workflow, /^ {2}REGISTRY: registry2\.zarimpun\.com$/m);
  assert.match(workflow, /^ {2}IMAGE_NAME: registry2\.zarimpun\.com\/ddmt\/debian-dev$/m);
});

test('logs in with secrets via stdin', () => {
  assert.match(workflow, /secrets\.REGISTRY_USERNAME/);
  assert.match(workflow, /secrets\.REGISTRY_PASSWORD/);
  assert.match(workflow, /--password-stdin/);
  assert.doesNotMatch(workflow, /echo[^\n]*REGISTRY_(USERNAME|PASSWORD)/);
});

test('runs the publisher and wires the force input', () => {
  assert.match(workflow, /node scripts\/publish-debian-dev\.mjs/);
  assert.match(workflow, /--force/);
  assert.match(workflow, /inputs\.force/);
});

test('persists the buildx state and verifies the native host', () => {
  assert.match(workflow, /^ {10}name: holyclauder-linux$/m);
  assert.match(workflow, /^ {10}keep-state: true$/m);
  assert.match(workflow, /run: test "\$\(uname -m\)" = x86_64/);
});
```

- [ ] **Step 2: Run it and confirm it fails**

Run: `taskset -c 0-3 node --test tests/publish_debian_dev_workflow.test.mjs`

Expected: FAIL (file missing).

- [ ] **Step 3: Create the workflow**

Create `.github/workflows/publish-debian-dev.yml` with:
- `name: Publish Debian dev base image`
- triggers: `schedule` cron `"17 4 * * *"`; `workflow_dispatch` boolean input `force` (default `false`)
- `concurrency: group: holyclauder-debian-dev-publish`, `cancel-in-progress: false`
- top-level `permissions: contents: read`
- env `REGISTRY: registry2.zarimpun.com`, `IMAGE_NAME: registry2.zarimpun.com/ddmt/debian-dev`
- job `publish`, `runs-on: holyclauder-linux`, `timeout-minutes: 60`, `permissions: contents: read`
- steps: pinned `actions/checkout` (`3d3c42e5aac5ba805825da76410c181273ba90b1`) with `persist-credentials: false`; native `uname -m` check; `DOCKER_CONFIG=${RUNNER_TEMP}/docker-config`; pinned `docker/setup-buildx-action` (`f87e5991a6d7451dcb8d9637bfbc97413f497069`) with `name: holyclauder-linux`, `keep-state: true`; registry login with the two secrets and `--password-stdin`; a step that runs:
  ```bash
  set -euo pipefail
  args=()
  if [ "${FORCE:-false}" = "true" ]; then args+=(--force); fi
  node scripts/publish-debian-dev.mjs "${args[@]}"
  ```
  with `FORCE: ${{ inputs.force }}` in the step env.

- [ ] **Step 4: Run the test and actionlint**

Run:

```bash
taskset -c 0-3 node --test tests/publish_debian_dev_workflow.test.mjs
actionlint .github/workflows/publish-debian-dev.yml
```

Expected: PASS; actionlint exits 0.

- [ ] **Step 5: Commit**

```bash
git add .github/workflows/publish-debian-dev.yml tests/publish_debian_dev_workflow.test.mjs
git commit -m "ci: publish the Debian dev base on a daily schedule"
```

---

### Task 5: Update documentation

**Files:**
- Modify: `README.md`

**Interfaces:**
- Consumes: image name/tag and behavior from Tasks 1–4.
- Produces: docs consistent with the new build flow; existing `tests/docs_contract.test.mjs` stays green.

- [ ] **Step 1: Update the build narrative and toolstack**

- In the first-build paragraph, state that the Debian build layer is pulled as the pinned base image and that ordinary app builds no longer compile tmux.
- Change the Debian toolstack row to explain `bookworm (12.x)` is the base for the `artifacts` stage and that `registry2.zarimpun.com/ddmt/debian-dev:12.15` carries the build dependencies and compiled tmux 3.8.
- Keep `3.8` and every pinned version string in the README (the docs contract scans them).

- [ ] **Step 2: Document the base image publishing**

In the Publishing section, add a short subsection: image name, tag rule (`<Debian major.minor>`, currently `12.15`), daily workflow, skip-if-tag-exists behavior, `--force`, and the publisher script. Note that the app `Dockerfile` pins the exact tag.

- [ ] **Step 3: Update prerequisites, rate limits, and layout**

- Docker Hub rate-limit note: mention the base image is pulled from the internal registry, and `debian:12` is only needed when rebuilding the base.
- Repository layout: add `Dockerfile.debian-dev` and `scripts/publish-debian-dev.mjs`.
- Adjust the "Out of scope" line about scheduled bumps to note the Debian point-release base image is the deliberate exception.

- [ ] **Step 4: Run the full Node suite and the gate self-test**

Run:

```bash
taskset -c 0-3 node --test tests/*.test.mjs
taskset -c 0-3 bash tests/release_verify_unit.sh
```

Expected: both exit 0.

- [ ] **Step 5: Commit**

```bash
git add README.md
git commit -m "docs: describe the Debian dev base image"
```

---

### Task 6: Publish the base and prove idempotency

**Files:** none (operational).

**Interfaces:**
- Consumes: the publisher from Task 2 and the existing local `registry2.zarimpun.com` Docker auth.
- Produces: `registry2.zarimpun.com/ddmt/debian-dev:12.15` in the registry.

- [ ] **Step 1: Publish**

Run: `node scripts/publish-debian-dev.mjs`

Expected: resolves `12.15`, builds, verifies, pushes, prints `action=build`.

- [ ] **Step 2: Verify the remote artifact**

Run:

```bash
docker manifest inspect registry2.zarimpun.com/ddmt/debian-dev:12.15 >/dev/null
docker run --rm --platform linux/amd64 \
  registry2.zarimpun.com/ddmt/debian-dev:12.15 tmux -V
```

Expected: manifest exists; prints `tmux 3.8`.

- [ ] **Step 3: Prove the skip path**

Run: `node scripts/publish-debian-dev.mjs`

Expected: prints `action=skip`, does not build or push, exits 0.

- [ ] **Step 4: Commit (only if the run changed tracked files)**

No commit is expected. If the publisher wrote `GITHUB_*` files, delete them; do not commit them.

---

### Task 7: Merge to `main` locally

**Files:** none.

- [ ] **Step 1: Re-run the verification on the feature branch**

Run:

```bash
taskset -c 0-3 node --test tests/*.test.mjs
taskset -c 0-3 bash tests/release_verify_unit.sh
git status --porcelain
```

Expected: tests pass; working tree clean.

- [ ] **Step 2: Merge into `main` without pushing**

From the primary checkout:

```bash
git checkout main
git merge --no-ff work-on-debian-dev-base \
  -m "Merge branch 'work-on-debian-dev-base'"
git log --oneline -3
```

Expected: merge succeeds; `main` contains all task commits. Do **not** `git push`.

- [ ] **Step 3: Remove the worktree**

Run: `git worktree remove <worktree-path>` (from the primary checkout, after the merge). Confirm `git worktree list` shows only the primary checkout.
