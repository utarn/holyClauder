# Version Bump Script Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `scripts/bump-version.mjs`, a CLI that increments the project version and rewrites every place it is declared.

**Architecture:** A Node ESM script with pure, exported functions (`normalizeVersion`, `incrementVersion`, `resolveTargetVersion`, `planBump`, `applyBump`, `parseArgs`, `main`) and a CLI guard, matching `scripts/publish-debian-dev.mjs`. `planBump` reads all four target spots and returns a changeset; `applyBump` writes it, so a missing pattern aborts before any file is touched. Tests use `node:test` and a temporary fixture tree through `--root`.

**Tech Stack:** Node.js ESM, `node:test`, `node:assert/strict`, `node:fs`, `node:path`, `node:url`.

**Spec:** `docs/superpowers/specs/2026-12-05-bump-version-script-design.md`

## Global Constraints

- The version is exactly `X.Y.Z`, matching `/^\d+\.\d+\.\d+$/`.
- `VERSION` is the source of truth; the script derives the current version from it.
- Only these four spots are rewritten: `VERSION`, `Dockerfile: ARG HOLYCLAUDER_VERSION=<v>`, `README.md` `(currently `<v>`)`, `README.md` layout comment `application version (<v>)`.
- Never rewrite pinned tool versions (`NODE_VERSION`, `GO_VERSION`, …).
- Compute every replacement before writing; if any expected pattern is missing, exit non-zero with no writes.
- No git commit, tag, or push.
- Run tests with `taskset -c 0-3` and at most 4 workers. CI runs `node --test tests/*.test.mjs`, so the new test file is picked up automatically.

## Review Focus

- `VERSION` missing, empty, or malformed → non-zero exit, no writes. (Tested: Task 1, step 1.)
- `Dockerfile` has no `ARG HOLYCLAUDER_VERSION=X.Y.Z` line → non-zero exit, no writes. (Tested: Task 1, step 1.)
- `README.md` is missing either version mention → non-zero exit, no writes. (Tested: Task 1, step 1.)
- Unknown bump kind or malformed explicit version (`1.2`, `1.2.3.4`, `banana`) → non-zero exit, clear message. (Tested: Task 1, step 1.)
- `VERSION` and `Dockerfile` have drifted apart → the Dockerfile is rewritten to the new target rather than blocking the bump. (Tested: Task 1, step 1.)
- Explicit version with a leading `v` (`v2.3.4`) → normalized to `2.3.4`. (Tested: Task 1, step 1.)

---

### Task 1: Implement the bump script and its tests

**Files:**
- Create: `tests/bump-version.test.mjs`
- Create: `scripts/bump-version.mjs`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces (later tasks and tests rely on these exact names):
  - `normalizeVersion(raw: string, source: string): string` — trims, strips one leading `v`, validates `X.Y.Z`, throws on failure.
  - `incrementVersion(current: string, kind: 'patch' | 'minor' | 'major'): string`
  - `resolveTargetVersion(current: string, input: string): string`
  - `planBump({ root: string, targetInput: string }): { currentVersion: string, targetVersion: string, changes: Array<{ file: string, absolutePath: string, before: string, after: string }> }`
  - `applyBump(changes): void`
  - `parseArgs(argv: string[]): { root: string, dryRun: boolean, targetInput?: string, help: boolean }`
  - `main(argv?: string[]): number`

- [ ] **Step 1: Write the failing tests**

Create `tests/bump-version.test.mjs` with this fixture helper and tests. The fixture writes the three files with version `1.0.0`; `--root` keeps tests off the real repo.

```js
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, unlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

import {
    applyBump,
    incrementVersion,
    normalizeVersion,
    planBump,
    resolveTargetVersion,
} from '../scripts/bump-version.mjs';

const script = fileURLToPath(
    new URL('../scripts/bump-version.mjs', import.meta.url),
);

const README = [
    'version lives in [VERSION](VERSION) (currently `1.0.0`).',
    '',
    '```text',
    '.',
    '├── VERSION                    # HolyClauder image and application version (1.0.0)',
    '└── Dockerfile',
    '```',
    '',
].join('\n');

function fixture({
    version = '1.0.0',
    dockerfileVersion = version,
    readme = README,
    dockerfile,
} = {}) {
    const root = mkdtempSync(join(tmpdir(), 'holyclauder-bump-'));
    writeFileSync(join(root, 'VERSION'), `${version}\n`, 'utf8');
    writeFileSync(
        join(root, 'Dockerfile'),
        dockerfile ?? `FROM scratch\nARG HOLYCLAUDER_VERSION=${dockerfileVersion}\nCOPY VERSION /v\n`,
        'utf8',
    );
    writeFileSync(join(root, 'README.md'), readme, 'utf8');
    return root;
}

function read(root, name) {
    return readFileSync(join(root, name), 'utf8');
}

function run(args, env = {}) {
    const result = spawnSync(process.execPath, [script, ...args], {
        encoding: 'utf8',
        env: { PATH: process.env.PATH ?? '', ...env },
    });
    return {
        status: result.status,
        stdout: result.stdout ?? '',
        stderr: result.stderr ?? '',
    };
}

test('incrementVersion bumps patch, minor, and major', () => {
    assert.equal(incrementVersion('1.2.3', 'patch'), '1.2.4');
    assert.equal(incrementVersion('1.2.3', 'minor'), '1.3.0');
    assert.equal(incrementVersion('1.2.3', 'major'), '2.0.0');
});

test('normalizeVersion strips one leading v and validates X.Y.Z', () => {
    assert.equal(normalizeVersion('v2.3.4', 'input'), '2.3.4');
    assert.equal(normalizeVersion(' 2.3.4 \n', 'input'), '2.3.4');
    assert.throws(() => normalizeVersion('1.2', 'input'), /invalid version '1\.2'/);
    assert.throws(() => normalizeVersion('1.2.3.4', 'input'), /invalid version '1\.2\.3\.4'/);
});

test('resolveTargetVersion accepts bump kinds and explicit versions', () => {
    assert.equal(resolveTargetVersion('1.2.3', 'patch'), '1.2.4');
    assert.equal(resolveTargetVersion('1.2.3', 'minor'), '1.3.0');
    assert.equal(resolveTargetVersion('1.2.3', 'major'), '2.0.0');
    assert.equal(resolveTargetVersion('1.2.3', '2.3.4'), '2.3.4');
    assert.equal(resolveTargetVersion('1.2.3', 'v2.3.4'), '2.3.4');
    assert.throws(() => resolveTargetVersion('1.2.3', 'banana'), /invalid version or bump kind 'banana'/);
});

test('planBump and applyBump rewrite all four spots', () => {
    const root = fixture();
    try {
        const plan = planBump({ root, targetInput: 'minor' });
        assert.equal(plan.currentVersion, '1.0.0');
        assert.equal(plan.targetVersion, '1.1.0');
        assert.deepEqual(plan.changes.map((change) => change.file), ['VERSION', 'Dockerfile', 'README.md']);

        applyBump(plan.changes);

        assert.equal(read(root, 'VERSION'), '1.1.0\n');
        assert.match(read(root, 'Dockerfile'), /^ARG HOLYCLAUDER_VERSION=1\.1\.0$/m);
        const readme = read(root, 'README.md');
        assert.match(readme, /\(currently `1\.1\.0`\)/);
        assert.match(readme, /application version \(1\.1\.0\)/);
        assert.doesNotMatch(readme, /1\.0\.0/);
    } finally {
        rmSync(root, { recursive: true, force: true });
    }
});

test('planBump rewrites a drifted Dockerfile to the new target', () => {
    const root = fixture({ version: '2.0.0', dockerfileVersion: '1.0.0' });
    try {
        const plan = planBump({ root, targetInput: 'patch' });
        assert.equal(plan.targetVersion, '2.0.1');
        applyBump(plan.changes);
        assert.match(read(root, 'Dockerfile'), /^ARG HOLYCLAUDER_VERSION=2\.0\.1$/m);
    } finally {
        rmSync(root, { recursive: true, force: true });
    }
});

test('planBump aborts without writing when a pattern is missing', () => {
    const root = fixture({ readme: 'no version here\n' });
    try {
        assert.throws(() => planBump({ root, targetInput: 'patch' }), /README\.md/);
        assert.equal(read(root, 'VERSION'), '1.0.0\n');
        assert.match(read(root, 'Dockerfile'), /HOLYCLAUDER_VERSION=1\.0\.0/);
        assert.equal(read(root, 'README.md'), 'no version here\n');
    } finally {
        rmSync(root, { recursive: true, force: true });
    }
});

test('planBump aborts without writing when the Dockerfile ARG is missing', () => {
    const root = fixture({ dockerfile: 'FROM scratch\nCOPY VERSION /v\n' });
    try {
        assert.throws(() => planBump({ root, targetInput: 'patch' }), /Dockerfile/);
        assert.equal(read(root, 'VERSION'), '1.0.0\n');
    } finally {
        rmSync(root, { recursive: true, force: true });
    }
});

test('planBump aborts without writing when VERSION is missing', () => {
    const root = fixture();
    try {
        unlinkSync(join(root, 'VERSION'));
        assert.throws(() => planBump({ root, targetInput: 'patch' }), /VERSION/);
        assert.equal(read(root, 'README.md'), README);
    } finally {
        rmSync(root, { recursive: true, force: true });
    }
});

test('planBump aborts when only one README mention is present', () => {
    const root = fixture({
        readme: '├── VERSION                    # HolyClauder image and application version (1.0.0)\n',
    });
    try {
        assert.throws(() => planBump({ root, targetInput: 'patch' }), /README\.md/);
    } finally {
        rmSync(root, { recursive: true, force: true });
    }
});

test('planBump rejects an empty VERSION file', () => {
    const root = fixture({ version: '   ' });
    try {
        assert.throws(() => planBump({ root, targetInput: 'patch' }), /empty VERSION file/);
    } finally {
        rmSync(root, { recursive: true, force: true });
    }
});

test('--dry-run reports without writing', () => {
    const root = fixture();
    try {
        const result = run(['patch', '--root', root, '--dry-run']);
        assert.equal(result.status, 0, result.stderr);
        assert.match(result.stdout, /1\.0\.0 -> 1\.0\.1/);
        assert.match(result.stdout, /would update VERSION/);
        assert.equal(read(root, 'VERSION'), '1.0.0\n');
        assert.match(read(root, 'Dockerfile'), /HOLYCLAUDER_VERSION=1\.0\.0/);
    } finally {
        rmSync(root, { recursive: true, force: true });
    }
});

test('the CLI exits non-zero on an invalid target', () => {
    const root = fixture();
    try {
        const result = run(['banana', '--root', root]);
        assert.notEqual(result.status, 0);
        assert.match(result.stderr, /invalid version or bump kind 'banana'/);
        assert.equal(read(root, 'VERSION'), '1.0.0\n');
    } finally {
        rmSync(root, { recursive: true, force: true });
    }
});

test('a target equal to the current version still reports', () => {
    const root = fixture();
    try {
        const result = run(['1.0.0', '--root', root]);
        assert.equal(result.status, 0, result.stderr);
        assert.match(result.stdout, /1\.0\.0 -> 1\.0\.0/);
        assert.equal(read(root, 'VERSION'), '1.0.0\n');
    } finally {
        rmSync(root, { recursive: true, force: true });
    }
});
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `taskset -c 0-3 node --test tests/bump-version.test.mjs`
Expected: FAIL — `Cannot find module '../scripts/bump-version.mjs'`.

- [ ] **Step 3: Implement `scripts/bump-version.mjs`**

Create the script with this shape (fill in bodies; the tests above pin every behavior):

```js
#!/usr/bin/env node
// Version bump helper. Updates VERSION, the Dockerfile default, and the two
// README mentions. See docs/superpowers/specs/2026-12-05-bump-version-script-design.md.

import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const VERSION_RE = /^\d+\.\d+\.\d+$/;
const BUMP_KINDS = new Set(['patch', 'minor', 'major']);
export const DEFAULT_ROOT = fileURLToPath(new URL('..', import.meta.url));

const USAGE = [
    'Usage: node scripts/bump-version.mjs <patch|minor|major|X.Y.Z> [options]',
    '',
    'Options:',
    '  --dry-run            print changes without writing',
    '  --root <dir>         repository root (default: repo root)',
    '  -h, --help',
].join('\n');

export function normalizeVersion(raw, source) {
    // trim, strip one leading v, validate; throw `invalid version '<raw>' in <source>` / empty source
}

export function incrementVersion(current, kind) {
    // split on '.', increment the requested component, zero the lower ones
}

export function resolveTargetVersion(current, input) {
    // BUMP_KINDS -> incrementVersion; otherwise normalizeVersion(input, 'input')
    // throw `invalid version or bump kind '<input>'` for anything else
}

export function planBump({ root, targetInput }) {
    // read VERSION / Dockerfile / README.md
    // currentVersion = normalizeVersion(raw, 'VERSION file')
    // targetVersion = resolveTargetVersion(currentVersion, targetInput)
    // build { file, absolutePath, before, after } entries for the three files:
    //   VERSION      -> `${targetVersion}\n`
    //   Dockerfile   -> /^ARG HOLYCLAUDER_VERSION=\d+\.\d+\.\d+$/m replacement
    //   README.md    -> replace exactly one /\(currently `\d+\.\d+\.\d+`\)/
    //                   and exactly one /application version \(\d+\.\d+\.\d+\)/
    // throw naming the file when a pattern is missing or not exactly one
}

export function applyBump(changes) {
    // writeFileSync(change.absolutePath, change.after, 'utf8')
}

export function parseArgs(argv) {
    // positional targetInput; --dry-run; --root <dir>; -h/--help
    // unknown flag -> throw `unknown flag '<flag>'`
    // missing positional in main -> throw `missing version or bump kind`
}

export function main(argv = process.argv.slice(2)) {
    // parse, help -> print USAGE, return 0
    // plan, print `bump-version: <old> -> <new>` then `updated <file>` or
    // `would update <file>`; apply unless dry-run; return 0
    // catch -> `bump-version: <message>` on stderr, return 1
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    process.exitCode = main();
}
```

Review Focus is pinned by tests already written in Step 1: missing README patterns and empty VERSION abort with no writes, drift rewrites the Dockerfile, leading `v` normalizes, and invalid targets exit non-zero.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `taskset -c 0-3 node --test tests/bump-version.test.mjs`
Expected: PASS, 13 tests.

- [ ] **Step 5: Run the full unit suite**

Run: `taskset -c 0-3 node --test tests/*.test.mjs`
Expected: PASS, no regressions.

### Task 2: Document the script and verify against the real repo

**Files:**
- Modify: `README.md` (Publishing section, after the tag table paragraph)

**Interfaces:**
- Consumes: `scripts/bump-version.mjs` from Task 1.
- Produces: nothing.

- [ ] **Step 1: Add a README line**

In the `## Publishing` section, after the paragraph beginning "Builds run on the dedicated self-hosted runner…", add:

```markdown
Bump the version with `node scripts/bump-version.mjs patch` (or `minor`,
`major`, or an explicit `X.Y.Z`). It updates `VERSION`, the `Dockerfile`
default, and the two version mentions in this README.
```

- [ ] **Step 2: Verify the script against the real repo without writing**

Run: `taskset -c 0-3 node scripts/bump-version.mjs patch --dry-run`
Expected: exit 0; `bump-version: 1.0.1 -> 1.0.2`; `would update VERSION`, `would update Dockerfile`, `would update README.md`; `git status` shows no version files modified by the command.

- [ ] **Step 3: Run the full unit suite one final time**

Run: `taskset -c 0-3 node --test tests/*.test.mjs`
Expected: PASS.
