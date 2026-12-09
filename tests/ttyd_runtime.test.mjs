import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const dockerfile = readFileSync(
  fileURLToPath(new URL('../Dockerfile', import.meta.url)),
  'utf8',
);

test('the runtime image installs the libwebsockets evlib_uv plugin ttyd dlopens', () => {
  // ttyd statically links libwebsockets and sets LWS_SERVER_OPTION_LIBUV, so the
  // runtime must provide the separate plugin package. Without it, every ttyd
  // start fails with "unable to load evlib plugin evlib_uv".
  const runtimeInstall = dockerfile.match(/apt-get install[^;]*libjson-c5[^;]*;/s);
  assert.ok(runtimeInstall, 'Dockerfile must install the runtime shared libraries');
  assert.ok(
    runtimeInstall[0].includes('libwebsockets-evlib-uv'),
    'runtime apt install must include libwebsockets-evlib-uv',
  );
});

test('the image build fails when ttyd cannot create a libwebsockets context', () => {
  assert.ok(
    /timeout \d+[^\n]*\/usr\/local\/bin\/ttyd[^\n]*-- \/bin\/true/.test(dockerfile),
    'Dockerfile must start ttyd during the build to exercise lws_create_context',
  );
  assert.ok(
    /unable to load evlib plugin/.test(dockerfile),
    'Dockerfile must fail the build when ttyd reports a missing evlib plugin',
  );
});
