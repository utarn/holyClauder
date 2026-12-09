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
    '├── VERSION                    # HolyGravity image and application version (1.0.0)',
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
    const root = mkdtempSync(join(tmpdir(), 'holygravity-bump-'));
    writeFileSync(join(root, 'VERSION'), `${version}\n`, 'utf8');
    writeFileSync(
        join(root, 'Dockerfile'),
        dockerfile ?? `FROM scratch\nARG HOLYGRAVITY_VERSION=${dockerfileVersion}\nCOPY VERSION /v\n`,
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
        assert.match(read(root, 'Dockerfile'), /^ARG HOLYGRAVITY_VERSION=1\.1\.0$/m);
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
        assert.match(read(root, 'Dockerfile'), /^ARG HOLYGRAVITY_VERSION=2\.0\.1$/m);
    } finally {
        rmSync(root, { recursive: true, force: true });
    }
});

test('planBump aborts without writing when a pattern is missing', () => {
    const root = fixture({ readme: 'no version here\n' });
    try {
        assert.throws(() => planBump({ root, targetInput: 'patch' }), /README\.md/);
        assert.equal(read(root, 'VERSION'), '1.0.0\n');
        assert.match(read(root, 'Dockerfile'), /HOLYGRAVITY_VERSION=1\.0\.0/);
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

test('planBump aborts without writing when the Dockerfile declares the ARG twice', () => {
    const root = fixture({
        dockerfile: [
            'FROM scratch',
            'ARG HOLYGRAVITY_VERSION=1.0.0',
            'FROM scratch',
            'ARG HOLYGRAVITY_VERSION=1.0.0',
            '',
        ].join('\n'),
    });
    try {
        assert.throws(() => planBump({ root, targetInput: 'patch' }), /Dockerfile/);
        assert.equal(read(root, 'VERSION'), '1.0.0\n');
        assert.match(read(root, 'Dockerfile'), /ARG HOLYGRAVITY_VERSION=1\.0\.0/);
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
        readme: '├── VERSION                    # HolyGravity image and application version (1.0.0)\n',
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
        assert.match(read(root, 'Dockerfile'), /HOLYGRAVITY_VERSION=1\.0\.0/);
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
