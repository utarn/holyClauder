#!/usr/bin/env node
// ==============================================================================
// HolyClauder — compute registry image tags
//
// A deterministic, unit-testable implementation of the publish tag rules. It
// reads the GitHub Actions event context from flags or the environment and
// prints the values consumed by .github/workflows/publish-image.yml:
//
//   tags=<comma-separated list>     ordered: sha tag, version tags, latest
//   version=<X.Y.Z or empty>
//   primary_tag=<first tag>          the immutable sha tag, always present
//
// Rules:
//   - Every event publishes sha-<12-char short HEAD>.
//   - A push to the main branch reads the VERSION file (X.Y.Z) and adds X.Y.Z,
//     vX.Y.Z, and latest.
//   - A push of tag vX.Y.Z adds X.Y.Z, vX.Y.Z, and latest.
//   - workflow_dispatch accepts an optional version (X.Y.Z, optional leading
//     v); when omitted, it reads the VERSION file. It adds X.Y.Z and vX.Y.Z;
//     publish_latest (default true) also adds latest.
//   - An invalid/missing VERSION file, invalid version, or invalid SHA fails
//     with a non-zero exit and a clear message.
//
// Usage:
//   node scripts/compute-image-tags.mjs                    # env-driven (Actions)
//   node scripts/compute-image-tags.mjs --format json
//   node scripts/compute-image-tags.mjs --event workflow_dispatch \
//     --version v1.2.3 --publish-latest false --sha "$(git rev-parse HEAD)"
//
// Environment:
//   EVENT_NAME, REF_TYPE, REF_NAME, INPUT_VERSION, INPUT_PUBLISH_LATEST, SHA,
//   VERSION_FILE
//   GITHUB_OUTPUT   when set, the same outputs are appended to that file
// ==============================================================================

import { execFileSync } from 'node:child_process';
import { appendFileSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const VERSION_RE = /^\d+\.\d+\.\d+$/;
const TAG_REF_RE = /^v\d+\.\d+\.\d+$/;
const SHA_RE = /^[0-9a-f]{7,40}$/i;
const SHORT_SHA_LENGTH = 12;
const DEFAULT_VERSION_FILE = fileURLToPath(new URL('../VERSION', import.meta.url));

const USAGE = [
    'Usage: node scripts/compute-image-tags.mjs [options]',
    '',
    'Options:',
    '  --event <push|workflow_dispatch>',
    '  --ref-type <branch|tag>',
    '  --ref-name <name>',
    '  --sha <commit sha>            (default: git rev-parse --short=12 HEAD)',
    '  --version <X.Y.Z>             workflow_dispatch version override (optional leading v)',
    '  --version-file <path>         path to VERSION file (default: repo root VERSION)',
    '  --publish-latest <true|false> workflow_dispatch latest promotion',
    '  --format <outputs|json>       default: outputs',
    '  -h, --help',
].join('\n');

const VALUE_FLAGS = new Set([
    '--event',
    '--ref-type',
    '--ref-name',
    '--sha',
    '--version',
    '--version-file',
    '--publish-latest',
    '--format',
]);

function fail(message) {
    process.stderr.write(`compute-image-tags: ${message}\n`);
    process.exit(1);
}

function parseArgs(argv) {
    const parsed = {};
    for (let index = 0; index < argv.length; index += 1) {
        const arg = argv[index];
        if (arg === '-h' || arg === '--help') {
            process.stdout.write(`${USAGE}\n`);
            process.exit(0);
        }
        if (!VALUE_FLAGS.has(arg)) {
            fail(`unknown argument '${arg}' (run with --help)`);
        }
        const value = argv[index + 1];
        if (value === undefined) {
            fail(`missing value for '${arg}'`);
        }
        parsed[arg.slice(2)] = value;
        index += 1;
    }
    return parsed;
}

function pick(...values) {
    return values.find((value) => value !== undefined && value !== null) ?? '';
}

function readContext(args) {
    return {
        event: pick(args.event, process.env.EVENT_NAME, 'push'),
        refType: pick(args['ref-type'], process.env.REF_TYPE),
        refName: pick(args['ref-name'], process.env.REF_NAME),
        sha: pick(args.sha, process.env.SHA),
        versionInput: pick(
            args.version,
            process.env.INPUT_VERSION,
            process.env.VERSION,
        ),
        versionFile: pick(
            args['version-file'],
            process.env.VERSION_FILE,
            DEFAULT_VERSION_FILE,
        ),
        latestInput: pick(
            args['publish-latest'],
            process.env.INPUT_PUBLISH_LATEST,
            process.env.PUBLISH_LATEST,
        ),
    };
}

function resolveShortSha(raw) {
    let sha = String(raw ?? '').trim();
    if (sha === '') {
        try {
            sha = execFileSync('git', ['rev-parse', '--short=12', 'HEAD'], {
                encoding: 'utf8',
            }).trim();
        } catch {
            fail('cannot resolve HEAD; pass --sha or set SHA');
        }
    }
    if (!SHA_RE.test(sha)) {
        fail(`invalid commit SHA '${sha}': expected 7-40 hexadecimal characters`);
    }
    const short = sha.slice(0, SHORT_SHA_LENGTH).toLowerCase();
    if (short.length !== SHORT_SHA_LENGTH) {
        fail(`commit SHA '${sha}' is shorter than ${SHORT_SHA_LENGTH} characters`);
    }
    return short;
}

function normalizeVersion(raw, source) {
    const value = String(raw ?? '').trim();
    if (value === '') {
        return '';
    }
    const stripped = value.startsWith('v') || value.startsWith('V')
        ? value.slice(1)
        : value;
    if (!VERSION_RE.test(stripped)) {
        fail(
            `invalid ${source} '${value}': expected X.Y.Z with an optional ` +
                'leading v',
        );
    }
    return stripped;
}

function parseBoolean(raw, fallback) {
    const value = String(raw ?? '').trim().toLowerCase();
    if (value === '') {
        return fallback;
    }
    if (['true', '1', 'yes', 'on'].includes(value)) {
        return true;
    }
    if (['false', '0', 'no', 'off'].includes(value)) {
        return false;
    }
    fail(`invalid publish_latest value '${raw}': expected true or false`);
}

function readVersionFile(versionFilePath) {
    let raw;
    try {
        raw = readFileSync(versionFilePath, 'utf8');
    } catch (error) {
        fail(`cannot read VERSION file '${versionFilePath}': ${error.message}`);
    }
    const version = normalizeVersion(raw, `VERSION file '${versionFilePath}'`);
    if (version === '') {
        fail(`empty VERSION file '${versionFilePath}': expected X.Y.Z`);
    }
    return version;
}

function stripRefPrefix(refName, prefix) {
    return refName.startsWith(prefix) ? refName.slice(prefix.length) : refName;
}

function pushPlan(refType, refName, versionFile) {
    const tagRef = stripRefPrefix(refName, 'refs/tags/');
    const branch = stripRefPrefix(refName, 'refs/heads/');
    const kind =
        refType !== '' ? refType : TAG_REF_RE.test(tagRef) ? 'tag' : 'branch';

    if (kind === 'tag') {
        const version = normalizeVersion(tagRef, 'tag version');
        if (version === '') {
            fail('invalid tag version \'\': expected X.Y.Z with an optional leading v');
        }
        return { version, extraTags: [version, `v${version}`, 'latest'] };
    }
    if (kind === 'branch') {
        if (branch === 'main') {
            const version = readVersionFile(versionFile);
            return {
                version,
                extraTags: [version, `v${version}`, 'latest'],
            };
        }
        return {
            version: '',
            extraTags: [],
        };
    }
    fail(`unsupported ref_type '${kind}': expected branch or tag`);
}

function dispatchPlan(versionInput, latestInput, versionFile) {
    const version =
        String(versionInput ?? '').trim() !== ''
            ? normalizeVersion(versionInput, 'version')
            : readVersionFile(versionFile);
    const extraTags = [version, `v${version}`];
    if (parseBoolean(latestInput, true)) {
        extraTags.push('latest');
    }
    return { version, extraTags };
}

function planFor(context) {
    if (context.event === 'push') {
        return pushPlan(context.refType, context.refName, context.versionFile);
    }
    if (context.event === 'workflow_dispatch') {
        return dispatchPlan(
            context.versionInput,
            context.latestInput,
            context.versionFile,
        );
    }
    fail(`unsupported event '${context.event}': expected push or workflow_dispatch`);
}

function computeTags(context) {
    const shortSha = resolveShortSha(context.sha);
    const { version, extraTags } = planFor(context);
    const tags = [`sha-${shortSha}`];
    for (const tag of extraTags) {
        if (tag !== '' && !tags.includes(tag)) {
            tags.push(tag);
        }
    }
    return {
        event: context.event,
        refType: context.refType,
        refName: context.refName,
        shortSha,
        version,
        tags,
        tagsCsv: tags.join(','),
        primaryTag: tags[0],
    };
}

function writeJson(plan) {
    process.stdout.write(
        `${JSON.stringify(
            {
                event: plan.event,
                refType: plan.refType,
                refName: plan.refName,
                shortSha: plan.shortSha,
                version: plan.version,
                tags: plan.tags,
                tagsCsv: plan.tagsCsv,
                primaryTag: plan.primaryTag,
            },
            null,
            2,
        )}\n`,
    );
}

function writeOutputs(plan) {
    const rendered =
        [
            `tags=${plan.tagsCsv}`,
            `version=${plan.version}`,
            `primary_tag=${plan.primaryTag}`,
        ].join('\n') + '\n';
    process.stdout.write(rendered);

    // In Actions, GITHUB_OUTPUT is a file that receives key=value lines.
    if (process.env.GITHUB_OUTPUT) {
        appendFileSync(process.env.GITHUB_OUTPUT, rendered);
    }
}

function main() {
    const args = parseArgs(process.argv.slice(2));
    const format = args.format ?? 'outputs';
    if (format !== 'outputs' && format !== 'json') {
        fail(`unsupported format '${format}': expected outputs or json`);
    }
    const plan = computeTags(readContext(args));
    if (format === 'json') {
        writeJson(plan);
    } else {
        writeOutputs(plan);
    }
}

main();
