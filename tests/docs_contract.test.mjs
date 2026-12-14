import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

function read(relativePath) {
  return readFileSync(
    fileURLToPath(new URL(`../${relativePath}`, import.meta.url)),
    'utf8',
  );
}

const readme = read('README.md');
const configuration = read('docs/configuration.md');
const authDoc = read('docs/claude-auth.md');
const context = read('CONTEXT.md');
const notice = read('NOTICE');
const remoteBrowserAdr = read('docs/adr/0004-remote-browser.md');
const version = read('VERSION').trim();
const docs = `${readme}\n${configuration}`;

const compose = read('docker-compose.yml');
const envExample = read('.env.example');
const dockerfile = read('Dockerfile');

// Extract one top-level Compose section (`ports:` or `volumes:`) from the
// service block. Sections are indented four spaces; the next four-space key
// ends the section.
function composeSection(text, key) {
  const lines = text.split('\n');
  const start = lines.findIndex((line) => line === `    ${key}:`);
  assert.notEqual(start, -1, `compose file has no '    ${key}:' section`);
  const body = [];
  for (let index = start + 1; index < lines.length; index += 1) {
    const line = lines[index];
    if (/^ {4}[A-Za-z_][A-Za-z0-9_]*:/.test(line)) {
      break;
    }
    body.push(line);
  }
  return body.join('\n');
}

// Active and commented list entries in a Compose ports section.
function composePorts(text) {
  const ports = new Set();
  for (const line of composeSection(text, 'ports').split('\n')) {
    const match = line.match(/^\s*#?\s*-\s*"([^"]+)"/);
    if (match) {
      ports.add(match[1]);
    }
  }
  return [...ports].sort();
}

// Bind-mount entries as `${HOST_SUBSTITUTION}:/container/target`.
function composeVolumes(text) {
  const volumes = new Set();
  for (const line of composeSection(text, 'volumes').split('\n')) {
    const match = line.match(/^\s*-\s*(\$\{[^}]+\}):(\/[^\s:]+)/);
    if (match) {
      volumes.add({ host: match[1], target: match[2] });
    }
  }
  return [...volumes];
}

// Every variable interpolated as ${VAR...} across all services in docker-compose.yml.
function composeInterpolatedVariables(text) {
  const matches = text.matchAll(/\$\{([A-Z][A-Z0-9_]*)(?:[:?-][^}]*)?\}/g);
  return [...new Set([...matches].map((match) => match[1]))].sort();
}

// Concatenate every service-level section body (`    ${key}:`) in docker-compose.yml.
function composeServiceSections(text, key) {
  const blockPattern = new RegExp(
    `^ {4}${key}:\\n((?: {6,}[^\\n]*|\\s*#[^\\n]*|\\s*)\\n)*`,
    'gm',
  );
  return [...text.matchAll(blockPattern)].map((match) => match[0]).join('\n');
}

// Top-level keys under a root Compose section (`networks:` or `volumes:`).
function composeTopLevelKeys(text, key) {
  const sectionPattern = new RegExp(
    `^${key}:\\n((?: {2}[^\\n]*|\\s*#[^\\n]*|\\s*)\\n)*`,
    'm',
  );
  const sectionMatch = text.match(sectionPattern);
  assert.ok(sectionMatch, `compose file has no top-level '${key}:' section`);
  const keyMatches = sectionMatch[0].matchAll(/^ {2}([A-Za-z0-9_-]+):/gm);
  return [...keyMatches].map((match) => match[1]).sort();
}

// Every published port mapping across all services in docker-compose.yml.
function allComposePorts(text) {
  const body = composeServiceSections(text, 'ports');
  const matches = body.matchAll(/^\s*#?\s*-\s*"([^"]+)"/gm);
  return [...new Set([...matches].map((match) => match[1]))].sort();
}

// Every volume mapping (`source:/target`) across all services in docker-compose.yml.
function allComposeVolumes(text) {
  const body = composeServiceSections(text, 'volumes');
  const matches = body.matchAll(
    /^\s*-\s*((?:\$\{[^}]+\}|[^:\s])+):(\/[^\s:]+)/gm,
  );
  return [...matches].map((match) => ({ source: match[1], target: match[2] }));
}

// Every variable named in .env.example, including commented-out optional ones.
function envExampleVariables(text) {
  const names = new Set();
  for (const line of text.split('\n')) {
    const match = line.match(/^\s*#?\s*([A-Z][A-Z0-9_]*)=/);
    if (match) {
      names.add(match[1]);
    }
  }
  return [...names].sort();
}

// Dockerfile ARG values by name.
function dockerfileArgs(text) {
  const args = new Map();
  for (const line of text.split('\n')) {
    const match = line.match(/^ARG ([A-Z0-9_]+)=(.+)$/);
    if (match) {
      args.set(match[1], match[2].trim());
    }
  }
  return args;
}

const pinnedArgNames = [
  'NODE_VERSION',
  'PYTHON_VERSION',
  'GO_VERSION',
  'RUST_VERSION',
  'DOTNET_SDK_VERSION',
  'FLUTTER_VERSION',
  'UV_VERSION',
  'TYPESCRIPT_VERSION',
  'GITHUB_CLI_VERSION',
  'GLAB_VERSION',
  'BRIGHTDATA_CLI_VERSION',
  'CHROMIUM_DEBIAN_VERSION',
  'NPM_VERSION',
  'PNPM_VERSION',
  'PLAYWRIGHT_VERSION',
  'TTYD_MOBILE_VERSION',
  'TMUX_VERSION',
  'DOCKER_CLI_VERSION',
  'DOCKER_COMPOSE_VERSION',
  'DOCKER_BUILDX_VERSION',
];

test('every .env.example variable is documented', () => {
  const variables = envExampleVariables(envExample);
  assert.ok(variables.length >= 10, 'expected .env.example to define variables');
  const missing = variables.filter((name) => !docs.includes(name));
  assert.deepEqual(missing, [], `undocumented variables: ${missing.join(', ')}`);
});

test('every compose volume (host substitution and target) is documented', () => {
  const volumes = composeVolumes(compose);
  assert.equal(volumes.length, 9, 'docker-compose.yml should declare 9 bind mounts');
  for (const { host, target } of volumes) {
    assert.ok(docs.includes(host), `host ${host} is undocumented`);
    assert.ok(docs.includes(target), `target ${target} is undocumented`);
    assert.ok(docs.includes(`${host}:${target}`), `mapping ${host}:${target} is undocumented`);
  }
});

test('every active and templated compose port is documented', () => {
  const ports = composePorts(compose);
  assert.ok(ports.length >= 7, 'expected the full port template');
  for (const port of ports) {
    assert.ok(docs.includes(port), `port mapping ${port} is undocumented`);
  }
});

test('every pinned Dockerfile tool version appears in the README toolstack', () => {
  const args = dockerfileArgs(dockerfile);
  for (const name of pinnedArgNames) {
    const value = args.get(name);
    assert.ok(value, `Dockerfile has no ${name}= ARG`);
    assert.ok(
      readme.includes(value),
      `README toolstack is missing ${name} (${value})`,
    );
  }
  // The CLI version called out explicitly by the spec, and the build-time
  // latest-version behavior for claude.
  assert.ok(readme.includes('1.7.9'), 'README must state ttyd-mobile 1.7.9');
  assert.match(
    readme,
    /claude.*latest at build/i,
    'README must state that claude is fetched latest at build time',
  );
});

test('the platform matrix states the honest limits', () => {
  for (const pattern of [
    /Rosetta/i,
    /emulat/i,
    /WSL2/i,
    /Windows on Arm/i,
    /Docker Desktop licensing/i,
  ]) {
    assert.match(readme, pattern, `platform matrix is missing ${pattern}`);
  }
});

test('troubleshooting covers OAuth, CRLF, permissions, and rendering', () => {
  for (const pattern of [
    /OAuth/i,
    /CRLF/i,
    /PUID\/PGID|permissions/i,
    /render/i,
  ]) {
    assert.match(readme, pattern, `troubleshooting is missing ${pattern}`);
  }
});

test('the docs present Claude Code as the included agent', () => {
  assert.match(docs, /Claude Code/);
  assert.match(docs, /\/claude\b/);
  assert.doesNotMatch(docs, /Antigravity-first|\/agy\b|agyy\b/);
});

test('the docs never claim the excluded tools are included', () => {
  const excludedTools = [
    'pandoc',
    'ffmpeg',
    'libvips',
    'CloudCLI',
  ];
  const exclusionMarker =
    /(exclud|not included|intentionally|out of scope|absent|omitted|not shipped|unsupported|never|without|no\b|not part of|not supported)/i;
  const exclusionHeading =
    /(out of scope|not included|excluded|intentionally|unsupported)/i;

  // Track the current heading so bullets under an explicit "Out of scope" /
  // "Intentionally not included" section count as exclusion context.
  const mentionsByTool = new Map(excludedTools.map((tool) => [tool, []]));
  let heading = '';
  for (const line of docs.split('\n')) {
    const headingMatch = line.match(/^#{1,6}\s+(.*)$/);
    if (headingMatch) {
      heading = headingMatch[1];
      continue;
    }
    for (const tool of excludedTools) {
      if (line.toLowerCase().includes(tool.toLowerCase())) {
        mentionsByTool.get(tool).push({ line, inExclusionSection: exclusionHeading.test(heading) });
      }
    }
  }

  for (const tool of excludedTools) {
    const mentions = mentionsByTool.get(tool);
    assert.ok(
      mentions.length > 0,
      `the documentation should state that ${tool} is excluded`,
    );
    for (const { line, inExclusionSection } of mentions) {
      assert.ok(
        inExclusionSection || exclusionMarker.test(line),
        `excluded tool '${tool}' appears without an exclusion marker: ${line}`,
      );
    }
  }
});

test('every interpolated Compose variable, port, and mount across the core stack is documented', () => {
  const composeVars = composeInterpolatedVariables(compose);
  assert.ok(composeVars.length >= 25, 'expected Compose variables to be parsed');
  const missingVars = composeVars.filter((name) => !docs.includes(name));
  assert.deepEqual(
    missingVars,
    [],
    `undocumented Compose variables: ${missingVars.join(', ')}`,
  );

  const ports = allComposePorts(compose);
  assert.equal(ports.length, 18, 'expected 18 published ports across core stack');
  const missingPorts = ports.filter((port) => !docs.includes(port));
  assert.deepEqual(
    missingPorts,
    [],
    `undocumented Compose ports: ${missingPorts.join(', ')}`,
  );

  const volumes = allComposeVolumes(compose);
  assert.equal(volumes.length, 12, 'expected 12 volume mounts across core stack');
  const missingVolumes = volumes
    .map(({ source, target }) => `${source}:${target}`)
    .filter((mapping) => !docs.includes(mapping));
  assert.deepEqual(
    missingVolumes,
    [],
    `undocumented Compose volumes: ${missingVolumes.join(', ')}`,
  );
});

test('Compose networks and named volumes are documented', () => {
  const networks = composeTopLevelKeys(compose, 'networks');
  assert.deepEqual(networks, ['holyclauder', 'holyclauder-preview']);
  const missingReadmeNets = networks.filter((network) => !readme.includes(network));
  const missingConfigNets = networks.filter((network) => !configuration.includes(network));
  assert.deepEqual(missingReadmeNets, [], `README missing networks: ${missingReadmeNets.join(', ')}`);
  assert.deepEqual(missingConfigNets, [], `configuration.md missing networks: ${missingConfigNets.join(', ')}`);

  const namedVolumes = composeTopLevelKeys(compose, 'volumes');
  const missingVolumes = namedVolumes.filter((volume) => !configuration.includes(volume));
  assert.deepEqual(missingVolumes, [], `configuration.md missing named volumes: ${missingVolumes.join(', ')}`);
});

test('Newbie Vibe Coder UX routes, uploads TTL, checkpoints, and root landing are documented', () => {
  assert.match(
    envExample,
    /^HOLYCLAUDER_UPLOAD_TTL_DAYS=7$/m,
    '.env.example must document HOLYCLAUDER_UPLOAD_TTL_DAYS=7',
  );

  const requiredTokens = [
    'HOLYCLAUDER_UPLOAD_TTL_DAYS',
    '/studio',
    '/files',
    '/preview/<port>/',
    '/database',
    '/claude',
    '/shell',
    'hc-checkpoint',
    '`checkpoint`',
    '`undo`',
    'holyclauder-preview',
    'Dashboard',
  ];
  assert.deepEqual(
    requiredTokens.filter((token) => !readme.includes(token)),
    [],
    'README.md is missing Newbie Vibe Coder UX tokens',
  );
  assert.deepEqual(
    requiredTokens.filter((token) => !configuration.includes(token)),
    [],
    'docs/configuration.md is missing Newbie Vibe Coder UX tokens',
  );

  const staleRedirect = /redirects to the shell|authenticated browser -> `\/shell\/`/i;
  assert.doesNotMatch(readme, staleRedirect, 'README.md still documents stale root redirect');
  assert.doesNotMatch(configuration, staleRedirect, 'docs/configuration.md still documents stale root redirect');
  assert.doesNotMatch(authDoc, staleRedirect, 'docs/claude-auth.md still documents stale root redirect');
});

test('docs use canonical glossary terminology and avoid forbidden synonyms', () => {
  const canonicalTerms = [
    /core stack/i,
    /terminal router/i,
    /dashboard/i,
    /database route/i,
    /preview route/i,
    /studio/i,
    /files route/i,
    /published port/i,
    /checkpoint/i,
    /remote browser/i,
    /browser surface/i,
    /browser profile/i,
    /browser downloads/i,
    /app picker/i,
  ];
  const missingCanonical = canonicalTerms.filter((pattern) => !pattern.test(docs));
  assert.deepEqual(missingCanonical, [], `docs missing canonical terms: ${missingCanonical.join(', ')}`);

  const avoidTerms = [
    /\bapp stack\b/i,
    /\bdev stack\b/i,
    /\bhome portal\b/i,
    /\blauncher ui\b/i,
    /\bpgadmin port\b/i,
    /\bdatabase url\b/i,
    /\bapp proxy\b/i,
    /\breverse proxy url\b/i,
    /\bweb ide\b/i,
    /\bsplit terminal\b/i,
    /\bfile manager service\b/i,
    /\bcode editor\b/i,
    /\bexposed port\b/i,
    /\bopen port\b/i,
    /\bworkspace root\b/i,
    /\brepo folder\b/i,
    /\bbackup archive\b/i,
    /\bsnapshot store\b/i,
    /\bheadless browser\b/i,
    /\bpreview browser\b/i,
    /\bbrowser cache\b/i,
    /\bcookies volume\b/i,
  ];
  const combinedText = `${readme}\n${configuration}\n${envExample}`;
  const foundAvoid = avoidTerms.filter((pattern) => pattern.test(combinedText));
  assert.deepEqual(foundAvoid, [], `docs/env use non-canonical glossary terms: ${foundAvoid.join(', ')}`);
});

test('the user-facing docs contain no legacy agent or cloud-credential claims', () => {
  const userFacing = `${readme}\n${configuration}\n${authDoc}\n${context}\n${notice}`;
  const forbidden = [
    /\/agy\b/,
    /\bagyy\b/,
    /Antigravity/i,
    /Gemini/i,
    /\bADC\b/,
    /GOOGLE_APPLICATION_CREDENTIALS/,
    /CLAUDE_ADC_AUTH/,
  ];
  const found = forbidden.filter((pattern) => pattern.test(userFacing));
  assert.deepEqual(found, [], `docs contain legacy claims: ${found.join(', ')}`);
});

test('the docs and VERSION agree on the version and the published image tags', () => {
  assert.match(version, /^\d+\.\d+\.\d+$/, 'VERSION must be a bare X.Y.Z version');
  assert.match(
    readme,
    new RegExp(`application version \\(${version.replaceAll('.', '\\.')}\\)`),
    'README repository layout must state the VERSION application version',
  );
  assert.match(
    readme,
    new RegExp(`\\(currently \`${version.replaceAll('.', '\\.')}\`\\)`),
    'README publishing section must state the current VERSION',
  );
  assert.ok(
    readme.includes(`registry2.zarimpun.com/ddmt/holyclauder:${version}`),
    'README must document the default image tag for VERSION',
  );
  for (const tag of ['sha-<12>', 'X.Y.Z', 'vX.Y.Z', 'latest']) {
    assert.ok(readme.includes(tag), `README is missing the ${tag} tag`);
  }
});

test('the configuration docs document the Claude config directory, token, and plugin seed', () => {
  const combined = `${readme}\n${configuration}\n${authDoc}`;
  for (const token of [
    'HOLYCLAUDER_CLAUDE_DIR',
    'CLAUDE_CONFIG_DIR',
    'CLAUDE_CODE_PLUGIN_SEED_DIR',
    'HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN',
    'ANTHROPIC_AUTH_TOKEN',
    '--reset-key',
    '0600',
    '0700',
    'Plugin seed',
  ]) {
    assert.ok(combined.includes(token), `docs are missing ${token}`);
  }
});

test('CONTEXT.md is the single glossary with HolyGravity vocabulary', () => {
  assert.match(context, /HolyGravity/);
  for (const term of [
    'Core stack',
    'Terminal router',
    'Dashboard',
    'Database route',
    'Preview route',
    'Studio',
    'Files route',
    'Published port',
    'Checkpoint',
    'Claude config directory',
    'Token',
    'Plugin catalog',
    'Plugin seed',
    'Managed rules',
    'Remote browser',
    'Local browser mode',
    'Browser surface',
    'App picker',
    'Browser profile',
    'Browser downloads',
  ]) {
    assert.ok(context.includes(term), `CONTEXT.md is missing ${term}`);
  }
});

test('the docs document the browser mode switch, its values, and legacy precedence', () => {
  for (const text of [docs, envExample]) {
    assert.ok(
      text.includes('HOLYCLAUDER_BROWSER_MODE'),
      'the browser mode switch is undocumented',
    );
    for (const mode of ['remote', 'local', 'off']) {
      assert.match(
        text,
        new RegExp(`\\b${mode}\\b`, 'i'),
        `the '${mode}' browser mode is undocumented`,
      );
    }
    assert.match(
      text,
      /legacy[\s\S]*HOLYCLAUDER_BROWSER_ENABLED/i,
      'the legacy browser switch is not documented as an alias',
    );
  }
  for (const setting of [
    'HOLYCLAUDER_BROWSER_MODE=remote',
    'HOLYCLAUDER_BROWSER_MODE=local',
    'HOLYCLAUDER_BROWSER_MODE=off',
  ]) {
    assert.ok(docs.includes(setting), `the docs are missing ${setting}`);
  }
});

test('the remote-browser ADR records the exposure, profile, and privacy decisions', () => {
  assert.match(remoteBrowserAdr, /^# Remote browser:/m);
  assert.match(remoteBrowserAdr, /\*\*Status\*\*: accepted/);
  for (const token of [
    'native origin',
    '7684',
    '27683',
    '5900',
    '6080',
    '9222',
    '127.0.0.1',
    'browser surface',
    '0700',
    '/workspace/.downloads',
    'text only',
    'TLS',
    'HOLYCLAUDER_BROWSER_ENABLED=0',
    'HOLYCLAUDER_BROWSER_MODE',
    'local mode',
    '`off`',
    'single-user',
  ]) {
    assert.ok(
      remoteBrowserAdr.includes(token),
      `ADR-0004 is missing ${token}`,
    );
  }
});

test('NOTICE credits HolyGravity without inventing a license', () => {
  assert.match(notice, /HolyGravity/);
  assert.match(notice, /does[\s\S]*include a `LICENSE` file/);
  assert.doesNotMatch(
    notice,
    /\bMIT License\b|\bApache License\b|\bGNU General Public License\b/i,
    'NOTICE must not invent a license',
  );
});
