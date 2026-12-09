import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import {
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  rmSync,
  statSync,
  writeFileSync,
} from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const repoRoot = fileURLToPath(new URL('..', import.meta.url));
const downloadScript = join(repoRoot, 'scripts', 'download.sh');

const hasCurl = spawnSync('curl', ['--version'], { stdio: 'ignore' }).status === 0;

function sha256(data) {
  return createHash('sha256').update(data).digest('hex');
}

function sha512(data) {
  return createHash('sha512').update(data).digest('hex');
}

function withTempRoot(fn) {
  const root = mkdtempSync(join(tmpdir(), 'holyclauder-download-test-'));
  try {
    return fn(root);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
}

function makeSource(root, name, data) {
  const dir = join(root, 'source');
  mkdirSync(dir, { recursive: true });
  const source = join(dir, name);
  writeFileSync(source, data);
  return source;
}

function runDownload(args, cacheDir) {
  return spawnSync('bash', [downloadScript, ...args], {
    encoding: 'utf8',
    env: { ...process.env, HOLYCLAUDER_DOWNLOAD_CACHE: cacheDir },
  });
}

function cacheEntries(cacheDir) {
  try {
    return readdirSync(cacheDir).filter((name) => !name.startsWith('.'));
  } catch (error) {
    if (error.code === 'ENOENT') {
      return [];
    }
    throw error;
  }
}

test('download.sh is executable and passes bash -n', () => {
  assert.ok((statSync(downloadScript).mode & 0o111) !== 0, 'download.sh must be executable');
  const syntax = spawnSync('bash', ['-n', downloadScript], { encoding: 'utf8' });
  assert.equal(syntax.status, 0, syntax.stderr);
});

test('download.sh caches a verified artifact and reuses it without the URL', { skip: !hasCurl }, () => {
  withTempRoot((root) => {
    const data = 'holyclauder cached artifact\n'.repeat(256);
    const source = makeSource(root, 'artifact.bin', data);
    const hash = sha256(data);
    const cacheDir = join(root, 'cache');

    const dest1 = join(root, 'out', 'artifact.bin');
    const first = runDownload([`file://${source}`, hash, dest1], cacheDir);
    assert.equal(first.status, 0, first.stderr);
    assert.equal(readFileSync(dest1, 'utf8'), data);
    assert.equal(cacheEntries(cacheDir).length, 1, 'first run should populate the cache');

    // Remove both the source and destination: only the cache can satisfy this.
    rmSync(source);
    rmSync(dest1);
    const dest2 = join(root, 'out2', 'artifact.bin');
    const second = runDownload([`file://${source}`, hash, dest2], cacheDir);
    assert.equal(second.status, 0, second.stderr);
    assert.equal(readFileSync(dest2, 'utf8'), data);
    assert.match(second.stdout, /cache hit/);
  });
});

test('download.sh verifies sha512 and an existing destination needs no network', { skip: !hasCurl }, () => {
  withTempRoot((root) => {
    const data = 'sha512 payload\n';
    const source = makeSource(root, 'payload.bin', data);
    const hash = sha512(data);
    const cacheDir = join(root, 'cache');
    const dest = join(root, 'out', 'payload.bin');

    // An already-correct destination short-circuits before any fetch attempt.
    mkdirSync(join(root, 'out'), { recursive: true });
    writeFileSync(dest, data);
    const existing = runDownload(['file:///definitely-not-here/payload.bin', hash, dest], cacheDir);
    assert.equal(existing.status, 0, existing.stderr);
    assert.match(existing.stdout, /up-to-date/);
    assert.equal(cacheEntries(cacheDir).length, 0);

    rmSync(dest);
    const fetched = runDownload([`file://${source}`, hash, dest], cacheDir);
    assert.equal(fetched.status, 0, fetched.stderr);
    assert.equal(readFileSync(dest, 'utf8'), data);
  });
});

test('download.sh fails closed on a checksum mismatch and caches nothing', { skip: !hasCurl }, () => {
  withTempRoot((root) => {
    const source = makeSource(root, 'artifact.bin', 'real content\n');
    const cacheDir = join(root, 'cache');
    const dest = join(root, 'out', 'artifact.bin');

    const result = runDownload([`file://${source}`, '0'.repeat(64), dest], cacheDir);
    assert.notEqual(result.status, 0, 'mismatched hash must fail the run');
    assert.match(result.stderr, /checksum mismatch/);
    assert.throws(() => statSync(dest), 'no file should be left at the destination');
    assert.equal(cacheEntries(cacheDir).length, 0, 'mismatched content must not be cached');
  });
});

test('download.sh re-fetches when a cached copy is corrupt', { skip: !hasCurl }, () => {
  withTempRoot((root) => {
    const data = 'trustworthy content\n';
    const source = makeSource(root, 'artifact.bin', data);
    const hash = sha256(data);
    const cacheDir = join(root, 'cache');
    const dest = join(root, 'out', 'artifact.bin');

    const first = runDownload([`file://${source}`, hash, dest], cacheDir);
    assert.equal(first.status, 0, first.stderr);

    const [entry] = cacheEntries(cacheDir);
    writeFileSync(join(cacheDir, entry), 'corrupted cache entry\n');
    rmSync(dest);

    const second = runDownload([`file://${source}`, hash, dest], cacheDir);
    assert.equal(second.status, 0, second.stderr);
    assert.equal(readFileSync(dest, 'utf8'), data);
    assert.equal(readFileSync(join(cacheDir, entry), 'utf8'), data, 'cache entry must be repaired');
  });
});

test('download.sh --parallel fetches several artifacts and caches them', { skip: !hasCurl }, () => {
  withTempRoot((root) => {
    const cacheDir = join(root, 'cache');
    const items = ['a.bin', 'b.bin', 'c.bin'].map((name) => {
      const data = `payload ${name}\n`.repeat(64);
      return {
        source: makeSource(root, name, data),
        data,
        hash: sha256(data),
        dest: join(root, 'out', name),
      };
    });
    const manifest = items
      .map(({ source, hash, dest }) => `file://${source} ${hash} ${dest}`)
      .join('\n');
    const result = spawnSync('bash', [downloadScript, '--parallel', '--jobs', '3'], {
      input: `${manifest}\n`,
      encoding: 'utf8',
      env: { ...process.env, HOLYCLAUDER_DOWNLOAD_CACHE: cacheDir },
    });

    assert.equal(result.status, 0, result.stderr);
    for (const { data, dest } of items) {
      assert.equal(readFileSync(dest, 'utf8'), data);
    }
    assert.equal(cacheEntries(cacheDir).length, 3);
  });
});

test('download.sh --parallel still runs other downloads when one fails', { skip: !hasCurl }, () => {
  withTempRoot((root) => {
    const cacheDir = join(root, 'cache');
    const goodData = 'good payload\n';
    const goodSource = makeSource(root, 'good.bin', goodData);
    const goodDest = join(root, 'out', 'good.bin');
    const badSource = makeSource(root, 'bad.bin', 'bad payload\n');
    const badDest = join(root, 'out', 'bad.bin');
    const manifest = [
      `file://${goodSource} ${sha256(goodData)} ${goodDest}`,
      `file://${badSource} ${'0'.repeat(64)} ${badDest}`,
    ].join('\n');

    const result = spawnSync('bash', [downloadScript, '--parallel', '--jobs', '2'], {
      input: `${manifest}\n`,
      encoding: 'utf8',
      env: { ...process.env, HOLYCLAUDER_DOWNLOAD_CACHE: cacheDir },
    });

    assert.notEqual(result.status, 0, 'one failed download must fail the batch');
    assert.equal(readFileSync(goodDest, 'utf8'), goodData, 'the good download must still complete');
    assert.throws(() => statSync(badDest), 'the mismatched download must leave no file');
    assert.equal(cacheEntries(cacheDir).length, 1, 'only the verified artifact is cached');
  });
});

test('Dockerfile wires downloads through the shared BuildKit cache', () => {
  const dockerfile = readFileSync(join(repoRoot, 'Dockerfile'), 'utf8');
  const downloadMounts =
    dockerfile.match(/--mount=type=cache,target=\/var\/cache\/holyclauder/g) ?? [];
  assert.ok(downloadMounts.length >= 4, 'expected cache mounts on the download-heavy RUNs');
  assert.match(
    dockerfile,
    /COPY --chmod=0755 scripts\/download\.sh \/usr\/local\/bin\/download\.sh/,
    'the helper must be present in both build stages',
  );
  assert.match(dockerfile, /download\.sh --parallel/, 'the artifacts stage should batch downloads');

  for (const script of [
    'install-language-toolchains.sh',
    'install-developer-tools.sh',
    'install-claude-skills.sh',
  ]) {
    const body = readFileSync(join(repoRoot, 'scripts', script), 'utf8');
    assert.match(body, /DOWNLOAD_SCRIPT=/, `${script} should resolve download.sh`);
    assert.match(body, /"\$DOWNLOAD_SCRIPT" --parallel/, `${script} should batch downloads`);
  }
});
