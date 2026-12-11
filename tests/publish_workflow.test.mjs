import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const workflowPath = fileURLToPath(
    new URL('../.github/workflows/publish-image.yml', import.meta.url),
);
const actionlintPath = fileURLToPath(
    new URL('../.github/actionlint.yaml', import.meta.url),
);
const workflow = readFileSync(workflowPath, 'utf8');
const actionlintConfig = readFileSync(actionlintPath, 'utf8');

function indexOfOrFail(needle) {
    const index = workflow.indexOf(needle);
    assert.notEqual(index, -1, `workflow is missing '${needle}'`);
    return index;
}

test('the workflow targets the dedicated scalar runner label', () => {
    assert.match(workflow, /^ {4}runs-on: holyclauder-linux$/m);
    assert.doesNotMatch(workflow, /runs-on: \[/);
    assert.doesNotMatch(workflow, /runs-on: self-hosted/);
    assert.equal((workflow.match(/^ {4}runs-on: /gm) ?? []).length, 1);
});

test('the actionlint config declares the custom runner label', () => {
    assert.match(actionlintConfig, /^self-hosted-runner:$/m);
    assert.match(actionlintConfig, /^ {4}- holyclauder-linux$/m);
});

test('the workflow is serialized on a fixed host', () => {
    assert.match(workflow, /^concurrency:$/m);
    assert.match(workflow, /^ {2}group: holyclauder-registry-publish$/m);
    assert.match(workflow, /^ {2}cancel-in-progress: false$/m);
    assert.match(workflow, /^ {4}timeout-minutes: 90$/m);
});

test('the workflow declares reads-only permissions', () => {
    assert.match(workflow, /^permissions:\n {2}contents: read$/m);
    assert.match(workflow, /^ {4}permissions:\n {6}contents: read$/m);
});

test('the triggers cover main, version tags, and workflow_dispatch', () => {
    assert.match(workflow, /^on:\n {2}push:\n {4}branches:\n {6}- main\n {4}tags:\n {6}- "v\*\.\*\.\*"$/m);
    assert.match(workflow, /^ {2}workflow_dispatch:$/m);
    assert.match(workflow, /^ {6}version:$/m);
    assert.match(workflow, /^ {6}publish_latest:$/m);
    assert.match(workflow, /^ {8}type: boolean$/m);
});

test('checkout is complete and does not persist credentials', () => {
    assert.match(workflow, /^ {10}fetch-depth: 0$/m);
    assert.match(workflow, /^ {10}persist-credentials: false$/m);
});

test('the workflow verifies the native x86_64 host', () => {
    assert.match(workflow, /run: test "\$\(uname -m\)" = x86_64/);
    assert.doesNotMatch(workflow, /qemu/i);
    assert.doesNotMatch(workflow, /binfmt/i);
});

test('tags come from the compute script using the VERSION file', () => {
    assert.match(workflow, /VERSION_FILE: VERSION/);
    assert.match(workflow, /node scripts\/compute-image-tags\.mjs/);
    assert.match(workflow, /steps\.tags\.outputs\.tags/);
    assert.match(workflow, /steps\.tags\.outputs\.primary_tag/);
    assert.match(workflow, /steps\.tags\.outputs\.version/);
});

test('the workflow targets registry2.zarimpun.com/ddmt/holyclauder', () => {
    assert.match(workflow, /^ {2}REGISTRY: registry2\.zarimpun\.com$/m);
    assert.match(workflow, /^ {2}IMAGE_NAME: registry2\.zarimpun\.com\/ddmt\/holyclauder$/m);
    assert.match(workflow, /docker login "\$REGISTRY"/);
});

test('the tag unit tests run before the build', () => {
    const nodeTest = indexOfOrFail('taskset -c 0-3 node --test --test-concurrency=4 tests/*.test.mjs');
    const build = indexOfOrFail('docker buildx build');
    assert.ok(nodeTest < build, 'node tests should precede the build');
});

test('the image is built and pushed directly without a local load or release gate', () => {
    assert.match(workflow, /docker buildx build "\$\{build_args\[@\]\}"/);
    assert.match(workflow, /build_args=\(--platform linux\/amd64 --push\)/);
    assert.doesNotMatch(workflow, /docker tag /);
    assert.doesNotMatch(workflow, /docker push /);
    assert.doesNotMatch(workflow, /--load/);
    assert.doesNotMatch(workflow, /release-verify\.sh/);
    assert.doesNotMatch(workflow, /upload-artifact/);
});

test('registry login happens before the push-capable build', () => {
    const login = indexOfOrFail('docker login "$REGISTRY"');
    const build = indexOfOrFail('docker buildx build');
    assert.ok(login < build, 'registry login must precede the build that pushes');
});

test('the build is linux/amd64 only with no emulation and passes HOLYCLAUDER_VERSION', () => {
    assert.match(workflow, /build_args=\(--platform linux\/amd64 --push\)/);
    assert.match(workflow, /--build-arg "HOLYCLAUDER_VERSION=\$\{build_version\}"/);
    assert.doesNotMatch(workflow, /arm64/i);
    assert.doesNotMatch(workflow, /platforms:/);
    assert.doesNotMatch(workflow, /--platform linux\/amd64,linux\/amd64/);
});

test('every build re-fetches the latest claude manifest', () => {
    assert.match(
        workflow,
        /--build-arg "CLAUDE_FETCH_NONCE=\$\(date -u \+%s\)-\$\{GITHUB_RUN_ID:-local\}"/,
    );
});

test('Docker credentials are isolated and never printed', () => {
    assert.match(workflow, /DOCKER_CONFIG=\$\{RUNNER_TEMP\}\/docker-config/);
    assert.match(workflow, /secrets\.REGISTRY_USERNAME/);
    assert.match(workflow, /secrets\.REGISTRY_PASSWORD/);
    assert.match(workflow, /--password-stdin/);
    assert.match(workflow, /printf '%s' "\$REGISTRY_PASSWORD" \| docker login/);
    assert.doesNotMatch(workflow, /set -x/);
    assert.doesNotMatch(workflow, /echo[^\n]*REGISTRY_PASSWORD/);
    assert.doesNotMatch(workflow, /echo[^\n]*REGISTRY_USERNAME/);
});

test('every computed tag is passed to buildx and the digest is reported', () => {
    assert.match(workflow, /read -r -a tag_list <<< "\$TAGS"/);
    assert.match(workflow, /build_args\+=\(--tag "\$\{IMAGE_NAME\}:\$\{tag\}"\)/);
    assert.match(workflow, /--metadata-file "\$\{RUNNER_TEMP\}\/build-metadata\.json"/);
    assert.match(workflow, /containerimage\.digest/);
    assert.match(workflow, /set -euo pipefail/);
    assert.match(workflow, /GITHUB_STEP_SUMMARY/);
});

test('the buildx builder persists its state across self-hosted runner jobs', () => {
    assert.match(workflow, /^ {10}name: holyclauder-linux$/m);
    assert.match(workflow, /^ {10}keep-state: true$/m);
});
