#!/usr/bin/env node
// ==============================================================================
// HolyGravity — publish the Debian dev base image
//
// Builds, verifies, and pushes registry2.zarimpun.com/ddmt/debian-dev, tagged
// with the Debian point release (major.minor) that the base resolves to. The
// tag is idempotent: an existing tag is skipped unless --force is given.
//
//   docker run --rm --platform linux/amd64 <debian-base> cat /etc/debian_version
//       resolves the version; only its major.minor is kept as the tag.
//
// Outputs (stdout, and $GITHUB_OUTPUT when set):
//   version=<Debian major.minor>
//   tag=<version>
//   action=<skip|build|dry-run>
//
// Usage:
//   node scripts/publish-debian-dev.mjs                # resolve, build, push
//   node scripts/publish-debian-dev.mjs --dry-run      # resolve and print the plan
//   node scripts/publish-debian-dev.mjs --force        # rebuild an existing tag
//   node scripts/publish-debian-dev.mjs --no-push      # build and verify only
//
// Environment:
//   GITHUB_OUTPUT       when set, the outputs are appended there
//   GITHUB_STEP_SUMMARY when set, a markdown summary is appended there
// ==============================================================================

import { spawnSync } from 'node:child_process';
import { appendFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

export const DEFAULT_DEBIAN_BASE = 'debian:12';
export const DEFAULT_IMAGE = 'registry2.zarimpun.com/ddmt/debian-dev';
export const DEFAULT_TMUX_VERSION = '3.8';

export const BUILTIN_APT_PACKAGES = [
    'ca-certificates',
    'curl',
    'jq',
    'xz-utils',
    'bison',
    'build-essential',
    'libevent-dev',
    'libncurses-dev',
    'pkg-config',
    // ttyd-mobile build dependencies.
    'cmake',
    'libwebsockets-dev',
    'libuv1-dev',
    'libjson-c-dev',
    'zlib1g-dev',
    'libssl-dev',
    // PDF, signature, and MS Office tooling shared with the runtime image.
    'poppler-utils',
    'qpdf',
    'mupdf-tools',
    'gnupg',
    'openssl',
    'catdoc',
    'antiword',
    'docx2txt',
    'xlsx2csv',
    'odt2txt',
    'python3-pypdf2',
    'python3-pypdf',
    'python3-pdfminer',
    'python3-openpyxl',
    'python3-docx',
    'python3-xlrd',
    'python3-olefile',
    'python3-xlsxwriter',
    'python3-odf',
    'python3-msoffcrypto-tool',
];

const USAGE = [
    'Usage: node scripts/publish-debian-dev.mjs [options]',
    '',
    'Options:',
    '  --force                   rebuild even when the tag already exists',
    '  --dry-run                 resolve the Debian point release (Docker + network), then print the plan; never builds or pushes',
    '  --no-push                 build and verify without pushing',
    `  --debian-base <ref>       base image (default: ${DEFAULT_DEBIAN_BASE})`,
    `  --image <ref>             target image (default: ${DEFAULT_IMAGE})`,
    '  -h, --help',
].join('\n');

function fail(message) {
    process.stderr.write(`publish-debian-dev: ${message}\n`);
    process.exit(1);
}

export function parseDebianVersion(raw) {
    const value = String(raw ?? '').trim();
    if (!/^\d+\.\d+$/.test(value)) {
        throw new Error(
            `invalid Debian version '${raw}': expected major.minor`,
        );
    }
    return value;
}

export function tagForVersion(raw) {
    return parseDebianVersion(raw);
}

export function shouldBuild({ force, exists }) {
    return force || !exists;
}

// The argv (without the leading "docker") that resolves the base's Debian
// version. --pull=always keeps the mutable debian:12 tag fresh; the persistent
// self-hosted runner would otherwise reuse a cached point release forever.
export function resolveDebianVersionArgs(debianBase) {
    return [
        'run',
        '--rm',
        '--pull=always',
        '--platform',
        'linux/amd64',
        debianBase,
        'cat',
        '/etc/debian_version',
    ];
}

// The argv (without the leading "docker") for the buildx build. --pull stops
// BuildKit from satisfying the mutable debian:12 tag from a stale resolution.
export function buildArgs(ref, debianBase, version) {
    return [
        'buildx',
        'build',
        '--pull',
        '--platform',
        'linux/amd64',
        '--resource',
        'cpu-quota=400000',
        '--resource',
        'cpu-period=100000',
        '-f',
        'Dockerfile.debian-dev',
        '--build-arg',
        `DEBIAN_BASE=${debianBase}`,
        '--build-arg',
        `TMUX_VERSION=${DEFAULT_TMUX_VERSION}`,
        '--build-arg',
        `DEBIAN_VERSION=${version}`,
        '--load',
        '-t',
        ref,
        '.',
    ];
}

// The pre-push contract check, run inside the built image with bash -ec. The
// dpkg-query format must reach the shell as the literal ${Status}; a bare
// ${Status} would be expanded (and abort under set -u) before dpkg-query runs.
export function verifyScript() {
    return [
        'set -eux',
        'test "$(cat /etc/debian_version)" = "$EXPECTED_VERSION"',
        `test "$(tmux -V)" = "tmux ${DEFAULT_TMUX_VERSION}"`,
        'test -x /usr/local/bin/tmux',
        'test -f /usr/local/share/man/man1/tmux.1',
        `for pkg in ${BUILTIN_APT_PACKAGES.join(' ')}; do`,
        '  dpkg-query -W -f="\\${Status}" "$pkg" | grep -q "install ok installed"',
        'done',
    ].join('\n');
}

// The argv (without the leading "docker") for the pre-push verification.
// EXPECTED_VERSION must be passed with -e: the docker CLI's own environment
// does not propagate into the container.
export function verifyArgs(ref, version) {
    return [
        'run',
        '--rm',
        '--platform',
        'linux/amd64',
        '-e',
        `EXPECTED_VERSION=${version}`,
        ref,
        'bash',
        '-ec',
        verifyScript(),
    ];
}

// --image names a repository; the publisher appends the Debian version tag.
// Reject a tag or digest so a value like example/dev:1 cannot become the
// invalid ref example/dev:1:12.15. Registry ports are not supported.
export function parseImageRepository(raw) {
    const value = String(raw ?? '').trim();
    if (value === '' || value.includes(':') || value.includes('@')) {
        throw new Error(
            `invalid image '${raw}': expected a repository without a tag or digest`,
        );
    }
    return value;
}

export function parseArgs(argv) {
    const parsed = {
        force: false,
        dryRun: false,
        noPush: false,
        debianBase: DEFAULT_DEBIAN_BASE,
        image: DEFAULT_IMAGE,
        help: false,
    };
    for (let index = 0; index < argv.length; index += 1) {
        const arg = argv[index];
        if (arg === '-h' || arg === '--help') {
            parsed.help = true;
        } else if (arg === '--force') {
            parsed.force = true;
        } else if (arg === '--dry-run') {
            parsed.dryRun = true;
        } else if (arg === '--no-push') {
            parsed.noPush = true;
        } else if (arg === '--debian-base' || arg === '--image') {
            const value = argv[index + 1];
            if (value === undefined) {
                throw new Error(`missing value for '${arg}'`);
            }
            if (arg === '--debian-base') {
                parsed.debianBase = value;
            } else {
                parsed.image = parseImageRepository(value);
            }
            index += 1;
        } else {
            throw new Error(`unknown argument '${arg}' (run with --help)`);
        }
    }
    return parsed;
}

// The actionable reason docker failed: its captured stderr, or the spawn
// error when docker could not be started at all. Empty when neither exists.
export function resolveFailureDetail(result) {
    const stderr = String(result?.stderr ?? '').trim();
    if (stderr) {
        return stderr;
    }
    return result?.error ? String(result.error.message) : '';
}

function resolveDebianVersion(debianBase) {
    const result = spawnSync('docker', resolveDebianVersionArgs(debianBase), {
        encoding: 'utf8',
    });
    if (result.error) {
        fail(
            `cannot resolve Debian version from '${debianBase}': ` +
                (resolveFailureDetail(result) || 'could not start docker'),
        );
    }
    if (result.status !== 0) {
        const detail = resolveFailureDetail(result);
        fail(
            `cannot resolve Debian version from '${debianBase}': ` +
                `docker run exited ${result.status}` +
                (detail ? `: ${detail}` : ''),
        );
    }
    try {
        return parseDebianVersion(result.stdout);
    } catch (error) {
        fail(error.message);
    }
}

function imageExists(ref) {
    const result = spawnSync('docker', ['manifest', 'inspect', ref], {
        stdio: 'ignore',
    });
    if (result.error) {
        fail(`cannot inspect '${ref}': ${result.error.message}`);
    }
    return result.status === 0;
}

function build(ref, debianBase, version) {
    const result = spawnSync(
        'docker',
        buildArgs(ref, debianBase, version),
        { stdio: 'inherit' },
    );
    if (result.error) {
        fail(`cannot build '${ref}': ${result.error.message}`);
    }
    if (result.status !== 0) {
        fail(`build failed for '${ref}': docker buildx exited ${result.status}`);
    }
}

function verify(ref, version) {
    const result = spawnSync('docker', verifyArgs(ref, version), {
        stdio: 'inherit',
    });
    if (result.error) {
        fail(`cannot verify '${ref}': ${result.error.message}`);
    }
    if (result.status !== 0) {
        fail(`verification failed for '${ref}': docker run exited ${result.status}`);
    }
}

function push(ref) {
    const result = spawnSync('docker', ['push', ref], { stdio: 'inherit' });
    if (result.error) {
        fail(`cannot push '${ref}': ${result.error.message}`);
    }
    if (result.status !== 0) {
        fail(`push failed for '${ref}': docker push exited ${result.status}`);
    }
    if (!imageExists(ref)) {
        fail(`pushed '${ref}' is not visible via docker manifest inspect`);
    }
}

function emit({ version, tag, action, image }) {
    const rendered = [`version=${version}`, `tag=${tag}`, `action=${action}`].join(
        '\n',
    ) + '\n';
    process.stdout.write(rendered);
    if (process.env.GITHUB_OUTPUT) {
        appendFileSync(process.env.GITHUB_OUTPUT, rendered);
    }
    if (process.env.GITHUB_STEP_SUMMARY) {
        appendFileSync(
            process.env.GITHUB_STEP_SUMMARY,
            [
                '### Debian dev base publish',
                '',
                `- Image: \`${image}\``,
                `- Debian version: \`${version}\``,
                `- Tag: \`${tag}\``,
                `- Action: \`${action}\``,
                '',
            ].join('\n'),
        );
    }
}

export function main(argv = process.argv.slice(2)) {
    let args;
    try {
        args = parseArgs(argv);
    } catch (error) {
        fail(error.message);
    }
    if (args.help) {
        process.stdout.write(`${USAGE}\n`);
        return;
    }

    const version = resolveDebianVersion(args.debianBase);
    const tag = tagForVersion(version);
    const ref = `${args.image}:${tag}`;

    if (args.dryRun) {
        process.stdout.write(
            [
                'Debian dev base publish plan:',
                `  base:    ${args.debianBase}`,
                `  image:   ${ref}`,
                `  version: ${version}`,
                `  action:  dry-run (no build, no push)`,
            ].join('\n') + '\n',
        );
        emit({ version, tag, action: 'dry-run', image: args.image });
        return;
    }

    const exists = imageExists(ref);
    if (!shouldBuild({ force: args.force, exists })) {
        process.stdout.write(`Tag ${ref} already exists; skipping (use --force to rebuild).\n`);
        emit({ version, tag, action: 'skip', image: args.image });
        return;
    }

    process.stdout.write(`Building ${ref} from ${args.debianBase}...\n`);
    build(ref, args.debianBase, version);
    verify(ref, version);
    if (!args.noPush) {
        push(ref);
    }
    emit({ version, tag, action: 'build', image: args.image });
}

const invoked = process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href;
if (invoked) {
    main();
}
