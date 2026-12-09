#!/usr/bin/env node
// ==============================================================================
// HolyClauder — bump the project version
//
// VERSION is the source of truth. This script computes a new version and
// rewrites every place the project version is declared:
//
//   VERSION                                          bare X.Y.Z
//   Dockerfile                                       ARG HOLYCLAUDER_VERSION=X.Y.Z
//   README.md                                        (currently `X.Y.Z`)
//   README.md                                        application version (X.Y.Z)
//
// It reads and validates every target before writing anything, so a missing
// pattern aborts the whole bump with no partial update. Pinned tool versions in
// the Dockerfile (NODE_VERSION, GO_VERSION, …) are never touched.
//
// Usage:
//   node scripts/bump-version.mjs patch                 # 1.2.3 -> 1.2.4
//   node scripts/bump-version.mjs minor                 # 1.2.3 -> 1.3.0
//   node scripts/bump-version.mjs major                 # 1.2.3 -> 2.0.0
//   node scripts/bump-version.mjs v2.0.0                # explicit version
//   node scripts/bump-version.mjs patch --dry-run       # preview, write nothing
//   node scripts/bump-version.mjs patch --root <dir>    # operate on a fixture
//
// This script does not commit, tag, or push.
// ==============================================================================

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
    const value = String(raw).trim().replace(/^v/, '');
    if (value === '') {
        throw new Error(`empty ${source}`);
    }
    if (!VERSION_RE.test(value)) {
        throw new Error(`invalid version '${String(raw).trim()}' in ${source}`);
    }
    return value;
}

export function incrementVersion(current, kind) {
    const [major, minor, patch] = current.split('.').map(Number);
    if (kind === 'major') {
        return `${major + 1}.0.0`;
    }
    if (kind === 'minor') {
        return `${major}.${minor + 1}.0`;
    }
    return `${major}.${minor}.${patch + 1}`;
}

export function resolveTargetVersion(current, input) {
    if (BUMP_KINDS.has(input)) {
        return incrementVersion(current, input);
    }
    try {
        return normalizeVersion(input, 'input');
    } catch {
        throw new Error(`invalid version or bump kind '${input}'`);
    }
}

export function planBump({ root, targetInput }) {
    const versionPath = join(root, 'VERSION');
    let versionRaw;
    try {
        versionRaw = readFileSync(versionPath, 'utf8');
    } catch (error) {
        throw new Error(`cannot read VERSION file '${versionPath}': ${error.message}`);
    }
    const currentVersion = normalizeVersion(versionRaw, 'VERSION file');
    const targetVersion = resolveTargetVersion(currentVersion, targetInput);

    const dockerfilePath = join(root, 'Dockerfile');
    const dockerfile = readFileSync(dockerfilePath, 'utf8');
    const dockerfilePattern = /^ARG HOLYCLAUDER_VERSION=\d+\.\d+\.\d+$/gm;
    const dockerfileMatches = dockerfile.match(dockerfilePattern) ?? [];
    if (dockerfileMatches.length !== 1) {
        throw new Error(
            `Dockerfile: expected exactly one 'ARG HOLYCLAUDER_VERSION=X.Y.Z' line, found ${dockerfileMatches.length}`,
        );
    }
    const dockerfileAfter = dockerfile.replace(
        dockerfilePattern,
        `ARG HOLYCLAUDER_VERSION=${targetVersion}`,
    );

    const readmePath = join(root, 'README.md');
    const readme = readFileSync(readmePath, 'utf8');
    const currentlyPattern = /\(currently `\d+\.\d+\.\d+`\)/g;
    const layoutPattern = /application version \(\d+\.\d+\.\d+\)/g;
    const currentlyMatches = readme.match(currentlyPattern) ?? [];
    const layoutMatches = readme.match(layoutPattern) ?? [];
    if (currentlyMatches.length !== 1) {
        throw new Error(
            `README.md: expected exactly one '(currently \`X.Y.Z\`)' mention, found ${currentlyMatches.length}`,
        );
    }
    if (layoutMatches.length !== 1) {
        throw new Error(
            `README.md: expected exactly one 'application version (X.Y.Z)' mention, found ${layoutMatches.length}`,
        );
    }
    const readmeAfter = readme
        .replace(currentlyPattern, `(currently \`${targetVersion}\`)`)
        .replace(layoutPattern, `application version (${targetVersion})`);

    return {
        currentVersion,
        targetVersion,
        changes: [
            {
                file: 'VERSION',
                absolutePath: versionPath,
                before: versionRaw,
                after: `${targetVersion}\n`,
            },
            {
                file: 'Dockerfile',
                absolutePath: dockerfilePath,
                before: dockerfile,
                after: dockerfileAfter,
            },
            {
                file: 'README.md',
                absolutePath: readmePath,
                before: readme,
                after: readmeAfter,
            },
        ],
    };
}

export function applyBump(changes) {
    for (const change of changes) {
        if (change.before === change.after) {
            continue;
        }
        writeFileSync(change.absolutePath, change.after, 'utf8');
    }
}

export function parseArgs(argv) {
    const parsed = {
        root: DEFAULT_ROOT,
        dryRun: false,
        targetInput: undefined,
        help: false,
    };
    for (let index = 0; index < argv.length; index += 1) {
        const arg = argv[index];
        if (arg === '--dry-run') {
            parsed.dryRun = true;
        } else if (arg === '--root') {
            const value = argv[index + 1];
            if (value === undefined) {
                throw new Error('missing value for --root');
            }
            parsed.root = value;
            index += 1;
        } else if (arg === '-h' || arg === '--help') {
            parsed.help = true;
        } else if (arg.startsWith('-')) {
            throw new Error(`unknown flag '${arg}'`);
        } else if (parsed.targetInput === undefined) {
            parsed.targetInput = arg;
        } else {
            throw new Error(`unexpected argument '${arg}'`);
        }
    }
    return parsed;
}

export function main(argv = process.argv.slice(2)) {
    try {
        const args = parseArgs(argv);
        if (args.help) {
            process.stdout.write(`${USAGE}\n`);
            return 0;
        }
        if (args.targetInput === undefined) {
            throw new Error('missing version or bump kind');
        }
        const plan = planBump({ root: args.root, targetInput: args.targetInput });
        const verb = args.dryRun ? 'would update' : 'updated';
        process.stdout.write(
            `bump-version: ${plan.currentVersion} -> ${plan.targetVersion}\n`,
        );
        for (const change of plan.changes) {
            process.stdout.write(`${verb} ${change.file}\n`);
        }
        if (!args.dryRun) {
            applyBump(plan.changes);
        }
        return 0;
    } catch (error) {
        process.stderr.write(`bump-version: ${error.message}\n`);
        return 1;
    }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    process.exitCode = main();
}
