# Version bump script

Date: 2026-12-05
Status: approved

## Intent

Bumping the HolyClauder image version is a manual, error-prone edit: `VERSION`
must stay in lockstep with the Dockerfile default and two README mentions.
`tests/image-tags.test.mjs` enforces the VERSION/Dockerfile pair, but nothing
updates them. A single script should move the version everywhere it is declared.

## Goals

- One command updates every place the project version is declared.
- The version is derivable from `VERSION`, which remains the source of truth.
- Accept both an increment (`patch`, `minor`, `major`) and an explicit `X.Y.Z`.
- Fail before writing anything if a target pattern is missing, so the tree is
  never half-updated.
- Offer `--dry-run` to preview old → new and the files that would change.
- Be unit-testable against a fixture tree.
- Leave committing and tagging to the operator.

## Non-goals

- Creating git commits, tags, or running the publish workflow.
- Changing pinned tool versions in the Dockerfile (`NODE_VERSION`, `GO_VERSION`,
  …) or unrelated README version strings.
- Bumping `Dockerfile.debian-dev` or the Debian dev image version (separate,
  externally resolved).

## Anti-goals

- A repo-wide regex replace that could rewrite pinned dependency versions.
- Partial writes when one expected pattern is absent.

## Constraints

- Existing helper scripts use Node ESM with exported functions plus an
  `import.meta.url === pathToFileURL(argv[1]).href` CLI guard, so unit tests
  import rather than spawn. The new script follows that pattern.
- CI runs `node --test tests/*.test.mjs`; a new test file under `tests/` is
  picked up automatically.
- Tests run with at most 4 vCPUs.

## Approaches

Two realistic options were considered:

1. **Bash script** — direct `sed`/`perl` edits. Simple to write, but parsing
   increment types, validating versions, and asserting atomicity is awkward, and
   unit tests would have to spawn the script.
2. **Node ESM script with exported functions** — matches `compute-image-tags.mjs`
   and `publish-debian-dev.mjs`, gives cheap unit tests, and makes the
   "compute all, then write" behavior explicit.

Option 2 was chosen. A repo-wide regex was rejected outright (anti-goal above).

## Design

```
node scripts/bump-version.mjs <patch|minor|major|X.Y.Z> [--dry-run] [--root <dir>]
```

- Default root is the repository root; `--root` exists for fixture-based tests.
- Reads `<root>/VERSION`, trims it, validates `^\d+\.\d+\.\d+$`.
- Resolves the target:
  - `patch` / `minor` / `major` increment the current version.
  - An explicit `X.Y.Z` (optionally `vX.Y.Z`) is validated and used as-is.
- Rewrites exactly these four spots with anchored patterns:
  - `VERSION` — the bare version.
  - `Dockerfile` — `ARG HOLYCLAUDER_VERSION=<version>`.
  - `README.md` — the `(currently `<version>`)` sentence.
  - `README.md` — the layout comment `application version (<version>)`.
- Reads all files, computes every replacement, and only then writes. If any
  expected pattern is missing, exits non-zero naming the file and pattern.
- Prints `old -> new` and each changed file; with `--dry-run`, prints the same
  but writes nothing.
- Exported functions (`parseArgs`, `resolveTargetVersion`, `planBump`, `main`)
  are unit-tested. Tests cover patch/minor/major, explicit and `v`-prefixed
  versions, invalid input, missing-pattern failure with no writes, dry-run, and
  a target equal to the current version (no-op that still reports).

## Left to the builder

- Exact error wording, consistent with `compute-image-tags: …` prefixes.
- Whether the script prints a trailing "don't forget to commit/tag" hint.
