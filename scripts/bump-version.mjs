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
//   README.md                                        default image tag .../holyclauder:X.Y.Z
//   docs/configuration.md                            default image tag .../holyclauder:X.Y.Z
//   docs/first-publish.md                            current contract + republish example (X.Y.Z)
//   CONTEXT.md                                       (currently `X.Y.Z`)
//   .env.example                                     HOLYCLAUDER_IMAGE=.../holyclauder:X.Y.Z
//   scripts/setup.sh                                 image="$IMAGE_REPO:X.Y.Z"
//   scripts/setup.ps1                                $image = "${ImageRepo}:X.Y.Z"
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

function replaceExactly(text, pattern, replacement, file, description) {
    const matches = text.match(pattern) ?? [];
    if (matches.length !== 1) {
        throw new Error(
            `${file}: expected exactly one ${description}, found ${matches.length}`,
        );
    }
    return text.replace(pattern, replacement);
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
    const imageTag = `registry2.zarimpun.com/ddmt/holyclauder:${targetVersion}`;

    const dockerfilePath = join(root, 'Dockerfile');
    const dockerfile = readFileSync(dockerfilePath, 'utf8');
    const dockerfileAfter = replaceExactly(
        dockerfile,
        /^ARG HOLYCLAUDER_VERSION=\d+\.\d+\.\d+$/gm,
        `ARG HOLYCLAUDER_VERSION=${targetVersion}`,
        'Dockerfile',
        "'ARG HOLYCLAUDER_VERSION=X.Y.Z' line",
    );

    const readmePath = join(root, 'README.md');
    const readme = readFileSync(readmePath, 'utf8');
    const readmeAfter = [
        [
            /\(currently `\d+\.\d+\.\d+`\)/g,
            `(currently \`${targetVersion}\`)`,
            "'(currently `X.Y.Z`)' mention",
        ],
        [
            /application version \(\d+\.\d+\.\d+\)/g,
            `application version (${targetVersion})`,
            "'application version (X.Y.Z)' mention",
        ],
        [
            /registry2\.zarimpun\.com\/ddmt\/holyclauder:\d+\.\d+\.\d+/g,
            imageTag,
            'default image tag',
        ],
    ].reduce(
        (text, [pattern, replacement, description]) =>
            replaceExactly(text, pattern, replacement, 'README.md', description),
        readme,
    );

    const configPath = join(root, 'docs', 'configuration.md');
    const config = readFileSync(configPath, 'utf8');
    const configAfter = replaceExactly(
        config,
        /registry2\.zarimpun\.com\/ddmt\/holyclauder:\d+\.\d+\.\d+/g,
        imageTag,
        'docs/configuration.md',
        'default image tag',
    );

    const contextPath = join(root, 'CONTEXT.md');
    const context = readFileSync(contextPath, 'utf8');
    const contextAfter = replaceExactly(
        context,
        /currently `\d+\.\d+\.\d+`/g,
        `currently \`${targetVersion}\``,
        'CONTEXT.md',
        "'currently `X.Y.Z`' mention",
    );

    // Only the live "Current contract" section and the republish example move
    // with VERSION. The published-artifact and historical-baseline records
    // below them are immutable release evidence and must not be rewritten.
    const firstPublishPath = join(root, 'docs', 'first-publish.md');
    const firstPublish = readFileSync(firstPublishPath, 'utf8');
    const firstPublishAfter = [
        [
            /^## Current contract \(`VERSION` `\d+\.\d+\.\d+`\)$/gm,
            `## Current contract (\`VERSION\` \`${targetVersion}\`)`,
            "'## Current contract (`VERSION` `X.Y.Z`)' heading",
        ],
        [
            /^\| Application version \| `\d+\.\d+\.\d+` \(from \[VERSION\]\(\.\.\/VERSION\)\) \|$/gm,
            `| Application version | \`${targetVersion}\` (from [VERSION](../VERSION)) |`,
            "'Application version' table row",
        ],
        [
            /^\| Default image \| `registry2\.zarimpun\.com\/ddmt\/holyclauder:\d+\.\d+\.\d+` \|$/gm,
            `| Default image | \`${imageTag}\` |`,
            "'Default image' table row",
        ],
        [
            /^\| Published tags \| `\d+\.\d+\.\d+`, `v\d+\.\d+\.\d+`, `latest`, `sha-<12-char commit>` \|$/gm,
            `| Published tags | \`${targetVersion}\`, \`v${targetVersion}\`, \`latest\`, \`sha-<12-char commit>\` |`,
            "'Published tags' table row",
        ],
        [
            /^[ \t]+registry2\.zarimpun\.com\/ddmt\/holyclauder:\d+\.\d+\.\d+$/gm,
            `     ${imageTag}`,
            'republish example image tag',
        ],
        [
            /^Expected results for a `\d+\.\d+\.\d+` artifact:$/gm,
            `Expected results for a \`${targetVersion}\` artifact:`,
            "'Expected results for an artifact' line",
        ],
    ].reduce(
        (text, [pattern, replacement, description]) =>
            replaceExactly(text, pattern, replacement, 'docs/first-publish.md', description),
        firstPublish,
    );

    const envExamplePath = join(root, '.env.example');
    const envExample = readFileSync(envExamplePath, 'utf8');
    const envExampleAfter = replaceExactly(
        envExample,
        /^HOLYCLAUDER_IMAGE=registry2\.zarimpun\.com\/ddmt\/holyclauder:\d+\.\d+\.\d+$/gm,
        `HOLYCLAUDER_IMAGE=${imageTag}`,
        '.env.example',
        'HOLYCLAUDER_IMAGE tag',
    );

    const setupShPath = join(root, 'scripts', 'setup.sh');
    const setupSh = readFileSync(setupShPath, 'utf8');
    const setupShAfter = replaceExactly(
        setupSh,
        /^image="\$IMAGE_REPO:\d+\.\d+\.\d+"$/gm,
        `image="$IMAGE_REPO:${targetVersion}"`,
        'scripts/setup.sh',
        "'image=\"$IMAGE_REPO:X.Y.Z\"' line",
    );

    const setupPs1Path = join(root, 'scripts', 'setup.ps1');
    const setupPs1 = readFileSync(setupPs1Path, 'utf8');
    const setupPs1After = replaceExactly(
        setupPs1,
        /\$image = "\$\{ImageRepo\}:\d+\.\d+\.\d+"/g,
        `$image = "\${ImageRepo}:${targetVersion}"`,
        'scripts/setup.ps1',
        "'$image = \"${ImageRepo}:X.Y.Z\"' line",
    );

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
            {
                file: 'docs/configuration.md',
                absolutePath: configPath,
                before: config,
                after: configAfter,
            },
            {
                file: 'docs/first-publish.md',
                absolutePath: firstPublishPath,
                before: firstPublish,
                after: firstPublishAfter,
            },
            {
                file: 'CONTEXT.md',
                absolutePath: contextPath,
                before: context,
                after: contextAfter,
            },
            {
                file: '.env.example',
                absolutePath: envExamplePath,
                before: envExample,
                after: envExampleAfter,
            },
            {
                file: 'scripts/setup.sh',
                absolutePath: setupShPath,
                before: setupSh,
                after: setupShAfter,
            },
            {
                file: 'scripts/setup.ps1',
                absolutePath: setupPs1Path,
                before: setupPs1,
                after: setupPs1After,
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
