import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

import {
  DEFAULT_DEBIAN_BASE,
  DEFAULT_IMAGE,
  DEFAULT_TMUX_VERSION,
  buildArgs,
  parseArgs,
  parseDebianVersion,
  resolveDebianVersionArgs,
  resolveFailureDetail,
  shouldBuild,
  tagForVersion,
  verifyArgs,
  verifyScript,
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
      'example/dev',
    ]),
    {
      force: true,
      dryRun: true,
      noPush: true,
      debianBase: 'debian:13',
      image: 'example/dev',
      help: false,
    },
  );
});

test('parseArgs rejects an --image that already has a tag or digest', () => {
  // --image is repository-only; the publisher appends :<Debian major.minor>.
  assert.throws(() => parseArgs(['--image', 'example/dev:1']), /without a tag or digest/);
  assert.throws(
    () => parseArgs(['--image', 'example/dev@sha256:abc']),
    /without a tag or digest/,
  );
  assert.throws(() => parseArgs(['--image', '']), /without a tag or digest/);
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

test('resolveDebianVersionArgs pulls the base freshly over amd64', () => {
  const args = resolveDebianVersionArgs('debian:12');
  assert.ok(args.includes('--pull=always'), 'must refresh the mutable base tag');
  assert.ok(args.includes('--platform'));
  assert.equal(args[args.indexOf('--platform') + 1], 'linux/amd64');
  assert.deepEqual(args.slice(-3), ['debian:12', 'cat', '/etc/debian_version']);
});

test('buildArgs pulls, keeps amd64, and caps the build at 4 vCPUs', () => {
  const args = buildArgs('example/dev:12.15', 'debian:12', '12.15');
  assert.deepEqual(args.slice(0, 3), ['buildx', 'build', '--pull']);
  assert.equal(args[args.indexOf('--platform') + 1], 'linux/amd64');
  assert.ok(args.includes('cpu-quota=400000'));
  assert.ok(args.includes('cpu-period=100000'));
  assert.ok(args.includes('DEBIAN_BASE=debian:12'));
  assert.ok(args.includes('DEBIAN_VERSION=12.15'));
  assert.equal(args[args.indexOf('-t') + 1], 'example/dev:12.15');
});

test('verifyScript passes the literal ${Status} to dpkg-query', () => {
  const script = verifyScript();
  // bash must receive -f="\${Status}", not -f="${Status}" (which it would
  // expand and abort under set -u before dpkg-query ever runs).
  assert.ok(script.includes('-f="\\${Status}"'), 'format must be shell-escaped');
  assert.ok(!script.includes('-f="${Status}"'), 'format must not be unescaped');
  assert.match(script, /install ok installed/);
  assert.match(script, /cat \/etc\/debian_version/);
  assert.match(script, /tmux -V/);
  // The base must carry the tmux binary and the man page the app copies.
  assert.match(script, /^test -x \/usr\/local\/bin\/tmux$/m);
  assert.match(script, /^test -f \/usr\/local\/share\/man\/man1\/tmux\.1$/m);
});

test('resolveFailureDetail surfaces docker stderr and spawn errors', () => {
  assert.equal(
    resolveFailureDetail({
      status: 1,
      stderr: 'unauthorized: authentication required\n',
    }),
    'unauthorized: authentication required',
  );
  assert.equal(
    resolveFailureDetail({ status: null, stderr: '', error: new Error('spawn docker ENOENT') }),
    'spawn docker ENOENT',
  );
  assert.equal(resolveFailureDetail({ status: 1, stderr: '   ' }), '');
});

test('verifyArgs passes EXPECTED_VERSION into the container', () => {
  const args = verifyArgs('example/dev:12.15', '12.15');
  assert.deepEqual(args.slice(0, 2), ['run', '--rm']);
  assert.equal(args[args.indexOf('--platform') + 1], 'linux/amd64');
  // spawnSync's env configures the docker CLI, not the container; the value
  // must be injected with -e or bash -u aborts on unbound EXPECTED_VERSION.
  assert.equal(args[args.indexOf('-e') + 1], 'EXPECTED_VERSION=12.15');
  assert.equal(args[args.indexOf('-e') - 1], 'linux/amd64');
  assert.ok(args.includes('example/dev:12.15'));
  assert.deepEqual(args.slice(-2), ['-ec', verifyScript()]);
});

test('Dockerfile.debian-dev keeps the pinned base contract', () => {
  const dockerfile = readFileSync(
    fileURLToPath(new URL('../Dockerfile.debian-dev', import.meta.url)),
    'utf8',
  );
  assert.match(dockerfile, /^ARG DEBIAN_BASE=debian:12$/m);
  assert.match(dockerfile, /^FROM --platform=linux\/amd64 \$\{DEBIAN_BASE\}$/m);
  assert.match(dockerfile, /^ARG TMUX_VERSION=3\.8$/m);
  assert.match(
    dockerfile,
    /^ARG TMUX_SHA256=e79c699c7e949dccd0a4a125e17b8d1261e311b16979dbc8eb34542f3966d82e$/m,
  );

  const aptBlock = dockerfile.match(
    /-o APT::Keep-Downloaded-Packages=true \\\n([\s\S]*?)\n\s+&& rm -rf \/var\/lib\/apt\/lists/m,
  );
  assert.ok(aptBlock, 'expected the apt install package block');
  const aptPackages = aptBlock[1].replace(/\\/g, ' ').split(/\s+/).filter(Boolean);
  assert.deepEqual(aptPackages, [
    'ca-certificates',
    'curl',
    'jq',
    'xz-utils',
    'bison',
    'build-essential',
    'libevent-dev',
    'libncurses-dev',
    'pkg-config',
    'cmake',
    'libwebsockets-dev',
    'libuv1-dev',
    'libjson-c-dev',
    'zlib1g-dev',
    'libssl-dev',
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
  ]);

  assert.doesNotMatch(dockerfile, /^\s*(CMD|ENTRYPOINT)\b/m);
});

test('the image repository agrees across publisher, workflow, and Dockerfile', () => {
  const dockerfile = readFileSync(
    fileURLToPath(new URL('../Dockerfile', import.meta.url)),
    'utf8',
  );
  const workflow = readFileSync(
    fileURLToPath(new URL('../.github/workflows/publish-debian-dev.yml', import.meta.url)),
    'utf8',
  );
  const base = dockerfile.match(/^ARG DEBIAN_DEV_BASE=(\S+)$/m);
  assert.ok(base, 'Dockerfile must declare ARG DEBIAN_DEV_BASE');
  assert.ok(
    base[1].startsWith(`${DEFAULT_IMAGE}:`),
    `Dockerfile base '${base[1]}' must be pinned under ${DEFAULT_IMAGE}`,
  );
  const imageName = workflow.match(/^ {2}IMAGE_NAME: (\S+)$/m);
  assert.equal(imageName?.[1], DEFAULT_IMAGE);
});
