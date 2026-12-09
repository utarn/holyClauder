import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const script = fileURLToPath(
    new URL('../scripts/compute-image-tags.mjs', import.meta.url),
);
const versionFilePath = fileURLToPath(
    new URL('../VERSION', import.meta.url),
);
const dockerfilePath = fileURLToPath(
    new URL('../Dockerfile', import.meta.url),
);
const CURRENT_VERSION = readFileSync(versionFilePath, 'utf8').trim();
const FULL_SHA = '0123456789abcdef0123456789abcdef01234567';
const SHORT_SHA = FULL_SHA.slice(0, 12);

// Clear every context variable so the host environment cannot influence a test.
function run(args = [], env = {}) {
    const baseEnv = {
        PATH: process.env.PATH ?? '',
        ...env,
    };
    for (const key of [
        'EVENT_NAME',
        'REF_TYPE',
        'REF_NAME',
        'INPUT_VERSION',
        'INPUT_PUBLISH_LATEST',
        'VERSION',
        'VERSION_FILE',
        'PUBLISH_LATEST',
        'SHA',
        'GITHUB_OUTPUT',
        'GITHUB_STEP_SUMMARY',
    ]) {
        if (!(key in env)) {
            delete baseEnv[key];
        }
    }
    const result = spawnSync(process.execPath, [script, ...args], {
        encoding: 'utf8',
        env: baseEnv,
    });
    return {
        status: result.status,
        stdout: result.stdout ?? '',
        stderr: result.stderr ?? '',
    };
}

function outputs(stdout) {
    const parsed = {};
    for (const line of stdout.trim().split('\n')) {
        if (line === '') {
            continue;
        }
        const index = line.indexOf('=');
        assert.notEqual(index, -1, `not a key=value output line: ${line}`);
        parsed[line.slice(0, index)] = line.slice(index + 1);
    }
    return parsed;
}

function tagsFrom(stdout) {
    return outputs(stdout).tags.split(',');
}

test('VERSION file holds a valid X.Y.Z version matching Dockerfile default', () => {
    assert.match(CURRENT_VERSION, /^\d+\.\d+\.\d+$/);
    const dockerfile = readFileSync(dockerfilePath, 'utf8');
    const match = dockerfile.match(/^ARG HOLYCLAUDER_VERSION=(.+)$/m);
    assert.ok(match, 'Dockerfile must declare ARG HOLYCLAUDER_VERSION');
    assert.equal(match[1].trim(), CURRENT_VERSION);
});

test('push to main reads VERSION file and adds version tags plus latest', () => {
    const result = run([], {
        EVENT_NAME: 'push',
        REF_TYPE: 'branch',
        REF_NAME: 'main',
        SHA: FULL_SHA,
    });
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(tagsFrom(result.stdout), [
        `sha-${SHORT_SHA}`,
        CURRENT_VERSION,
        `v${CURRENT_VERSION}`,
        'latest',
    ]);
    const out = outputs(result.stdout);
    assert.equal(out.version, CURRENT_VERSION);
    assert.equal(out.primary_tag, `sha-${SHORT_SHA}`);
});

test('push to main respects a custom VERSION_FILE path', () => {
    const dir = mkdtempSync(join(tmpdir(), 'holyclauder-ver-'));
    const customVersionFile = join(dir, 'VERSION');
    writeFileSync(customVersionFile, '2.3.4\n', 'utf8');
    try {
        const result = run([], {
            EVENT_NAME: 'push',
            REF_TYPE: 'branch',
            REF_NAME: 'main',
            VERSION_FILE: customVersionFile,
            SHA: FULL_SHA,
        });
        assert.equal(result.status, 0, result.stderr);
        assert.deepEqual(tagsFrom(result.stdout), [
            `sha-${SHORT_SHA}`,
            '2.3.4',
            'v2.3.4',
            'latest',
        ]);
        assert.equal(outputs(result.stdout).version, '2.3.4');
    } finally {
        rmSync(dir, { recursive: true, force: true });
    }
});

test('push to a non-main branch publishes only the sha tag', () => {
    const result = run([], {
        EVENT_NAME: 'push',
        REF_TYPE: 'branch',
        REF_NAME: 'feature/example',
        SHA: FULL_SHA,
    });
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(tagsFrom(result.stdout), [`sha-${SHORT_SHA}`]);
});

test('push of tag vX.Y.Z adds X.Y.Z, vX.Y.Z, and latest', () => {
    const result = run([], {
        EVENT_NAME: 'push',
        REF_TYPE: 'tag',
        REF_NAME: 'v1.2.3',
        SHA: FULL_SHA,
    });
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(tagsFrom(result.stdout), [
        `sha-${SHORT_SHA}`,
        '1.2.3',
        'v1.2.3',
        'latest',
    ]);
    assert.equal(outputs(result.stdout).version, '1.2.3');
});

test('a refs/tags/ prefixed ref name is normalized before validation', () => {
    const result = run([], {
        EVENT_NAME: 'push',
        REF_TYPE: 'tag',
        REF_NAME: 'refs/tags/v2.0.0',
        SHA: FULL_SHA,
    });
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(tagsFrom(result.stdout), [
        `sha-${SHORT_SHA}`,
        '2.0.0',
        'v2.0.0',
        'latest',
    ]);
});

test('ref_type is inferred from a vX.Y.Z ref name when omitted', () => {
    const result = run([], {
        EVENT_NAME: 'push',
        REF_NAME: 'v3.4.5',
        SHA: FULL_SHA,
    });
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(tagsFrom(result.stdout), [
        `sha-${SHORT_SHA}`,
        '3.4.5',
        'v3.4.5',
        'latest',
    ]);
});

test('an invalid pushed tag version exits non-zero', () => {
    const result = run([], {
        EVENT_NAME: 'push',
        REF_TYPE: 'tag',
        REF_NAME: 'v1.2',
        SHA: FULL_SHA,
    });
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, /invalid tag version 'v1\.2'/);
});

test('an empty pushed tag name exits non-zero', () => {
    const result = run([], {
        EVENT_NAME: 'push',
        REF_TYPE: 'tag',
        REF_NAME: '',
        SHA: FULL_SHA,
    });
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, /invalid tag version ''/);
});

test('workflow_dispatch without version reads VERSION file and promotes latest', () => {
    const result = run([], {
        EVENT_NAME: 'workflow_dispatch',
        SHA: FULL_SHA,
    });
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(tagsFrom(result.stdout), [
        `sha-${SHORT_SHA}`,
        CURRENT_VERSION,
        `v${CURRENT_VERSION}`,
        'latest',
    ]);
    assert.equal(outputs(result.stdout).version, CURRENT_VERSION);
});

test('workflow_dispatch with a version adds the plain and v tags plus latest', () => {
    const result = run([], {
        EVENT_NAME: 'workflow_dispatch',
        INPUT_VERSION: '2.0.0',
        SHA: FULL_SHA,
    });
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(tagsFrom(result.stdout), [
        `sha-${SHORT_SHA}`,
        '2.0.0',
        'v2.0.0',
        'latest',
    ]);
});

test('workflow_dispatch accepts a leading v on the input version', () => {
    const result = run([
        '--event',
        'workflow_dispatch',
        '--version',
        'v4.5.6',
        '--sha',
        FULL_SHA,
    ]);
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(tagsFrom(result.stdout), [
        `sha-${SHORT_SHA}`,
        '4.5.6',
        'v4.5.6',
        'latest',
    ]);
});

test('workflow_dispatch with publish_latest=false skips latest', () => {
    const result = run([], {
        EVENT_NAME: 'workflow_dispatch',
        INPUT_VERSION: '2.0.0',
        INPUT_PUBLISH_LATEST: 'false',
        SHA: FULL_SHA,
    });
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(tagsFrom(result.stdout), [
        `sha-${SHORT_SHA}`,
        '2.0.0',
        'v2.0.0',
    ]);
});

test('workflow_dispatch with no version and publish_latest=false reads VERSION file without latest', () => {
    const result = run([
        '--event',
        'workflow_dispatch',
        '--publish-latest',
        'false',
        '--sha',
        FULL_SHA,
    ]);
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(tagsFrom(result.stdout), [
        `sha-${SHORT_SHA}`,
        CURRENT_VERSION,
        `v${CURRENT_VERSION}`,
    ]);
    assert.equal(outputs(result.stdout).version, CURRENT_VERSION);
});

test('missing, empty, or malformed VERSION file exits non-zero', () => {
    const dir = mkdtempSync(join(tmpdir(), 'holyclauder-ver-bad-'));
    try {
        const missing = run(['--event', 'push', '--ref-type', 'branch', '--ref-name', 'main', '--version-file', join(dir, 'MISSING'), '--sha', FULL_SHA]);
        assert.notEqual(missing.status, 0);
        assert.match(missing.stderr, /cannot read VERSION file/);

        const emptyFile = join(dir, 'EMPTY');
        writeFileSync(emptyFile, '   \n', 'utf8');
        const empty = run(['--event', 'push', '--ref-type', 'branch', '--ref-name', 'main', '--version-file', emptyFile, '--sha', FULL_SHA]);
        assert.notEqual(empty.status, 0);
        assert.match(empty.stderr, /empty VERSION file/);

        const badFile = join(dir, 'BAD');
        writeFileSync(badFile, 'not-a-version\n', 'utf8');
        const bad = run(['--event', 'push', '--ref-type', 'branch', '--ref-name', 'main', '--version-file', badFile, '--sha', FULL_SHA]);
        assert.notEqual(bad.status, 0);
        assert.match(bad.stderr, /invalid VERSION file/);
    } finally {
        rmSync(dir, { recursive: true, force: true });
    }
});

test('an invalid workflow_dispatch version exits non-zero', () => {
    const result = run([], {
        EVENT_NAME: 'workflow_dispatch',
        INPUT_VERSION: '1.2.3.4',
        SHA: FULL_SHA,
    });
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, /invalid version '1\.2\.3\.4'/);
});

test('an invalid publish_latest value exits non-zero', () => {
    const result = run([], {
        EVENT_NAME: 'workflow_dispatch',
        INPUT_PUBLISH_LATEST: 'maybe',
        SHA: FULL_SHA,
    });
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, /invalid publish_latest value 'maybe'/);
});

test('the sha tag is always exactly 12 lowercase hex characters', () => {
    const result = run([], {
        EVENT_NAME: 'push',
        REF_TYPE: 'branch',
        REF_NAME: 'main',
        SHA: FULL_SHA.toUpperCase(),
    });
    assert.equal(result.status, 0, result.stderr);
    const shaTags = tagsFrom(result.stdout).filter((tag) =>
        tag.startsWith('sha-'),
    );
    assert.equal(shaTags.length, 1);
    assert.match(shaTags[0], /^sha-[0-9a-f]{12}$/);
    assert.equal(shaTags[0], `sha-${SHORT_SHA}`);
});

test('a full commit SHA is truncated to 12 characters', () => {
    const result = run(['--event', 'push', '--ref-type', 'branch', '--ref-name', 'main'], {
        SHA: `${FULL_SHA}${FULL_SHA}`, // deliberately invalid (80 chars)
    });
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, /invalid commit SHA/);

    const truncated = run(
        ['--event', 'push', '--ref-type', 'branch', '--ref-name', 'main', '--sha', FULL_SHA],
    );
    assert.equal(truncated.status, 0, truncated.stderr);
    assert.equal(tagsFrom(truncated.stdout)[0], `sha-${SHORT_SHA}`);
});

test('a commit SHA shorter than 12 characters is rejected', () => {
    const result = run(['--event', 'push', '--ref-type', 'branch', '--ref-name', 'main', '--sha', 'abc1234']);
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, /shorter than 12 characters/);
});

test('json format exposes the resolved plan', () => {
    const result = run(['--event', 'workflow_dispatch', '--version', '1.2.3', '--sha', FULL_SHA, '--format', 'json']);
    assert.equal(result.status, 0, result.stderr);
    const plan = JSON.parse(result.stdout);
    assert.deepEqual(plan.tags, [
        `sha-${SHORT_SHA}`,
        '1.2.3',
        'v1.2.3',
        'latest',
    ]);
    assert.equal(plan.tagsCsv, `sha-${SHORT_SHA},1.2.3,v1.2.3,latest`);
    assert.equal(plan.version, '1.2.3');
    assert.equal(plan.primaryTag, `sha-${SHORT_SHA}`);
    assert.equal(plan.shortSha, SHORT_SHA);
});

test('GITHUB_OUTPUT receives the same key=value outputs', () => {
    const dir = mkdtempSync(join(tmpdir(), 'holyclauder-tags-'));
    const outputFile = join(dir, 'github-output');
    try {
        const result = run([], {
            EVENT_NAME: 'push',
            REF_TYPE: 'branch',
            REF_NAME: 'main',
            SHA: FULL_SHA,
            GITHUB_OUTPUT: outputFile,
        });
        assert.equal(result.status, 0, result.stderr);
        const written = readFileSync(outputFile, 'utf8');
        assert.deepEqual(outputs(written), outputs(result.stdout));
    } finally {
        rmSync(dir, { recursive: true, force: true });
    }
});

test('the tag order is deterministic and de-duplicated', () => {
    const main = run([], {
        EVENT_NAME: 'push',
        REF_TYPE: 'branch',
        REF_NAME: 'main',
        SHA: FULL_SHA,
    });
    const again = run([], {
        EVENT_NAME: 'push',
        REF_TYPE: 'branch',
        REF_NAME: 'main',
        SHA: FULL_SHA,
    });
    assert.equal(main.stdout, again.stdout);
    const tags = tagsFrom(main.stdout);
    assert.equal(new Set(tags).size, tags.length);
    assert.equal(tags[0], `sha-${SHORT_SHA}`);
    assert.equal(tags.at(-1), 'latest');
});

test('an unsupported event fails clearly', () => {
    const result = run(['--event', 'pull_request', '--sha', FULL_SHA]);
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, /unsupported event 'pull_request'/);
});
