import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const entrypointScript = fileURLToPath(
  new URL('../scripts/entrypoint.sh', import.meta.url),
);

function prepareDockerSocketFunction() {
  const entrypoint = readFileSync(entrypointScript, 'utf8');
  const match = entrypoint.match(/^prepare_docker_socket\(\) \{[\s\S]*?^\}$/m);
  assert.ok(match, 'entrypoint.sh should define prepare_docker_socket');
  return match[0];
}

const harnessTemplate = `#!/usr/bin/env bash
set -euo pipefail

SOCKET="$1"
SOCK_GID="$2"
USER_GIDS="$3"
EXISTING_GROUP="$4"
CALLS="$5"

DEV_USER=dev
DOCKER_SOCKET="$SOCKET"

EXISTING_NAME=''
EXISTING_GID=''
if [ -n "$EXISTING_GROUP" ]; then
    EXISTING_NAME="\${EXISTING_GROUP%%:*}"
    EXISTING_GID="\${EXISTING_GROUP##*:}"
fi

is_root() { return 0; }
log() { :; }
warn() { :; }

stat() {
    if [ "$1" = '-c' ] && [ "$2" = '%g' ]; then
        printf '%s\\n' "$SOCK_GID"
        return 0
    fi
    command stat "$@"
}

id() {
    case "\${1:-}" in
        -G) printf '%s\\n' "$USER_GIDS" ;;
        -u) printf '0\\n' ;;
        -g) printf '1000\\n' ;;
        *) command id "$@" ;;
    esac
}

getent() {
    if [ "\${1:-}" = 'group' ] && [ "\${2:-}" = "$EXISTING_GID" ] && [ -n "$EXISTING_NAME" ]; then
        printf '%s:x:%s:\\n' "$EXISTING_NAME" "$EXISTING_GID"
        return 0
    fi
    return 2
}

groupadd() { printf 'groupadd %s\\n' "$*" >> "$CALLS"; }
groupmod() { printf 'groupmod %s\\n' "$*" >> "$CALLS"; }
usermod() { printf 'usermod %s\\n' "$*" >> "$CALLS"; }
runuser() { return 0; }

${prepareDockerSocketFunction()}

prepare_docker_socket
`;

async function runPrepareDockerSocket({ sockGid, userGids = '1000', existingGroup = '' }) {
  const dir = mkdtempSync(join(tmpdir(), 'holyclauder-docker-socket-'));
  const socketPath = join(dir, 'docker.sock');
  const callsPath = join(dir, 'calls');
  const harnessPath = join(dir, 'harness.sh');
  const server = createServer();

  writeFileSync(callsPath, '');
  writeFileSync(harnessPath, harnessTemplate);
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(socketPath, resolve);
  });

  try {
    const result = spawnSync(
      'bash',
      [harnessPath, socketPath, String(sockGid), userGids, existingGroup, callsPath],
      { encoding: 'utf8' },
    );
    assert.equal(result.status, 0, result.stderr);
    return readFileSync(callsPath, 'utf8');
  } finally {
    await new Promise((resolve) => server.close(resolve));
    rmSync(dir, { recursive: true, force: true });
  }
}

test('adds dev to the root group for a Docker Desktop gid-0 socket', async () => {
  const calls = await runPrepareDockerSocket({ sockGid: 0, existingGroup: 'root:0' });

  assert.match(calls, /^usermod -aG root dev$/m);
  assert.doesNotMatch(calls, /group(add|mod)/);
});

test('skips the group change when dev already has gid 0', async () => {
  const calls = await runPrepareDockerSocket({
    sockGid: 0,
    userGids: '1000 0',
    existingGroup: 'root:0',
  });

  assert.equal(calls, '');
});

test('creates a docker group for an unmapped non-zero socket gid', async () => {
  const calls = await runPrepareDockerSocket({ sockGid: 990 });

  assert.match(calls, /^groupadd -o -g 990 docker$/m);
  assert.match(calls, /^usermod -aG docker dev$/m);
});

test('reuses the group that already owns the socket gid', async () => {
  const calls = await runPrepareDockerSocket({
    sockGid: 990,
    existingGroup: 'docker:990',
  });

  assert.match(calls, /^usermod -aG docker dev$/m);
  assert.doesNotMatch(calls, /group(add|mod)/);
});

test('does nothing when dev already belongs to the socket group', async () => {
  const calls = await runPrepareDockerSocket({
    sockGid: 990,
    userGids: '1000 990',
    existingGroup: 'docker:990',
  });

  assert.equal(calls, '');
});
