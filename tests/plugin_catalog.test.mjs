import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const root = fileURLToPath(new URL('..', import.meta.url));
const installer = `${root}scripts/install-claude-plugins.sh`;
const template = `${root}templates/claude-settings.json`;
const entrypoint = `${root}scripts/entrypoint.sh`;
const dockerfile = `${root}Dockerfile`;
const compose = `${root}docker-compose.yml`;

const ENABLED = [
  'clangd-lsp@claude-plugins-official',
  'code-review@claude-plugins-official',
  'csharp-lsp@claude-plugins-official',
  'firebase@firebase',
  'frontend-design@claude-plugins-official',
  'github@claude-plugins-official',
  'php-lsp@claude-plugins-official',
  'playwright@claude-plugins-official',
  'pyright-lsp@claude-plugins-official',
  'rust-analyzer-lsp@claude-plugins-official',
  'superpowers@claude-plugins-official',
  'typescript-lsp@claude-plugins-official',
  'utarn-skills@utarn',
].sort();

const DISABLED = [
  'brightdata-plugin@claude-plugins-official',
  'claude-md-management@claude-plugins-official',
  'code-simplifier@claude-plugins-official',
  'context7@claude-plugins-official',
  'feature-dev@claude-plugins-official',
  'figma@claude-plugins-official',
  'gopls-lsp@claude-plugins-official',
  'jdtls-lsp@claude-plugins-official',
  'kotlin-lsp@claude-plugins-official',
  'liquid-lsp@claude-plugins-official',
  'lua-lsp@claude-plugins-official',
  'ruby-lsp@claude-plugins-official',
  'security-guidance@claude-plugins-official',
  'skill-creator@claude-plugins-official',
  'stripe@claude-plugins-official',
  'swift-lsp@claude-plugins-official',
].sort();

function catalog() {
  const result = spawnSync('bash', [installer, '--print-catalog'], {
    encoding: 'utf8',
  });
  assert.equal(result.status, 0, result.stderr);
  return JSON.parse(result.stdout);
}

test('the installer catalog matches the intended 29-plugin union', () => {
  const data = catalog();
  assert.equal(data.total, 29);
  assert.equal(data.enabled_count, 13);
  assert.equal(data.disabled_count, 16);
  assert.deepEqual([...data.plugins.map((plugin) => plugin.id)].sort(), [
    ...ENABLED,
    ...DISABLED,
  ].sort());
  assert.deepEqual(
    data.plugins.filter((plugin) => plugin.enabled).map((plugin) => plugin.id).sort(),
    ENABLED,
  );
  assert.deepEqual(
    data.plugins.filter((plugin) => !plugin.enabled).map((plugin) => plugin.id).sort(),
    DISABLED,
  );
});

test('the settings template declares the same enabled/disabled split', () => {
  const settings = JSON.parse(readFileSync(template, 'utf8'));
  const entries = Object.entries(settings.enabledPlugins);
  assert.equal(entries.length, 29);
  assert.deepEqual(
    entries.filter(([, enabled]) => enabled).map(([id]) => id).sort(),
    ENABLED,
  );
  assert.deepEqual(
    entries.filter(([, enabled]) => !enabled).map(([id]) => id).sort(),
    DISABLED,
  );
});

test('marketplace sources are pinned in the installer and Dockerfile', () => {
  const data = catalog();
  const byName = Object.fromEntries(
    data.marketplaces.map((marketplace) => [marketplace.name, marketplace]),
  );
  assert.deepEqual(Object.keys(byName).sort(), [
    'claude-plugins-official',
    'firebase',
    'utarn',
  ]);
  const dockerfileText = readFileSync(dockerfile, 'utf8');
  for (const marketplace of data.marketplaces) {
    assert.match(marketplace.commit, /^[0-9a-f]{40}$/);
    assert.match(marketplace.sha256, /^[0-9a-f]{64}$/);
    assert.ok(
      dockerfileText.includes(marketplace.commit),
      `Dockerfile should pin ${marketplace.name} commit ${marketplace.commit}`,
    );
    assert.ok(
      dockerfileText.includes(marketplace.sha256),
      `Dockerfile should pin ${marketplace.name} archive sha256`,
    );
  }
});

test('the installer uses HTTPS marketplaces and a throwaway config dir', () => {
  const text = readFileSync(installer, 'utf8');
  assert.match(text, /CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1/);
  assert.match(text, /CLAUDE_CONFIG_DIR="\$TMP_CFG"/);
  assert.match(text, /CLAUDE_CODE_PLUGIN_CACHE_DIR="\$PLUGIN_ROOT"/);
  assert.match(text, /plugin install "\$id" --scope user -y --json/);
  assert.match(text, /plugin disable "\$id" --scope user/);
  assert.match(text, /known_marketplaces\.json/);
  assert.match(text, /manifest\.json/);
});

test('the Dockerfile bakes the catalog before DISABLE_UPDATES', () => {
  const text = readFileSync(dockerfile, 'utf8');
  const installAt = text.indexOf('bash /tmp/install-claude-plugins.sh');
  const disableAt = text.indexOf('\nENV DISABLE_UPDATES=1');
  assert.notEqual(installAt, -1, 'Dockerfile must run the catalog installer');
  assert.notEqual(disableAt, -1, 'Dockerfile must set DISABLE_UPDATES=1');
  assert.ok(
    installAt < disableAt,
    'the plugin catalog must be installed before DISABLE_UPDATES=1',
  );
});

test('Compose points the seed at the baked plugin root', () => {
  const text = readFileSync(compose, 'utf8');
  assert.match(
    text,
    /CLAUDE_CODE_PLUGIN_SEED_DIR=\/usr\/local\/share\/holyclauder\/plugins/,
  );
});

test('Compose forces HTTPS for future marketplace clones', () => {
  const text = readFileSync(compose, 'utf8');
  assert.match(text, /CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1/);
});

test('the entrypoint seeds idempotently from the manifest hash', () => {
  const text = readFileSync(entrypoint, 'utf8');
  assert.match(text, /CLAUDE_PLUGIN_SEED_DIR.*manifest\.json/);
  // The seed hash covers the manifest and the marketplace registry, so an
  // image that fixes a corrupt registry re-seeds an existing volume.
  assert.match(text, /holyclauder-plugin-seed-v2/);
  assert.match(text, /cat "\$manifest"/);
  assert.match(text, /cat "\$seed_plugins\/known_marketplaces\.json"/);
  assert.match(text, /CLAUDE_SEED_MARKER/);
  assert.match(text, /cp -an "\$seed_plugins\/\."/);
  assert.match(text, /preserving user installs/);
  // Upgrade-aware merge: untouched baked records are replaced, user edits and
  // removals are preserved.
  assert.match(text, /\.holyclauder-baked-snapshot\.json/);
  assert.match(text, /\$u\[\$id\] == \$p\[\$id\]/);
  assert.match(text, /\$p \| has\(\$id\)/);
});

test('the entrypoint seeds token-free settings when none exist', () => {
  const text = readFileSync(entrypoint, 'utf8');
  assert.match(text, /CLAUDE_SETTINGS_SEED/);
  assert.match(text, /seed_claude_settings/);
  assert.match(text, /install -m 0600 "\$CLAUDE_SETTINGS_SEED"/);
  assert.match(text, /preserving existing Claude settings/);
  // The call must come after the function definition.
  assert.ok(
    text.indexOf('\nseed_claude_settings\n') > text.indexOf('seed_claude_settings()'),
    'seed_claude_settings must be invoked after it is defined',
  );
});

test('settings and registry agree on marketplace sources and paths', () => {
  const settings = JSON.parse(readFileSync(template, 'utf8'));
  const marketplaces = settings.extraKnownMarketplaces;

  // Claude Code reserves `claude-plugins-official` for GitHub sources from the
  // anthropics organization. A directory source makes every official plugin
  // fail with marketplace-not-found, so the template must use github.
  assert.equal(
    marketplaces['claude-plugins-official'].source.source,
    'github',
  );
  assert.equal(
    marketplaces['claude-plugins-official'].source.repo,
    'anthropics/claude-plugins-official',
  );
  assert.equal(marketplaces['claude-plugins-official'].autoUpdate, false);

  for (const name of ['utarn', 'firebase']) {
    assert.equal(marketplaces[name].source.source, 'directory');
    assert.equal(
      marketplaces[name].source.path,
      `/usr/local/share/holyclauder/plugins/marketplaces/${name}`,
    );
    assert.equal(marketplaces[name].autoUpdate, false);
  }

  const installerText = readFileSync(installer, 'utf8');
  // The installer validates the CLI-generated official source rather than
  // hand-writing it, and keeps the github source for the reserved name.
  assert.match(installerText, /source\.get\("source"\) != "github"/);
  assert.match(installerText, /anthropics\/claude-plugins-official/);
  assert.match(installerText, /lastUpdated/);
  assert.match(installerText, /"autoUpdate": False/);
  // The build-time CLI verification must fail on per-plugin registry errors.
  assert.match(installerText, /registry errors: \{plugin\['errors'\]\}/);
  // The checkout is pinned by commit before it becomes the install location.
  assert.match(installerText, /git -C "\$OFFICIAL_CLONE" fetch/);
  assert.match(installerText, /git -C "\$OFFICIAL_CLONE" checkout --quiet --detach/);
  // Every marketplace is staged under the plugin root, which is the path the
  // settings template and the rewritten registry both reference.
  assert.match(installerText, /PLUGIN_ROOT\/marketplaces\/\$name/);
  assert.match(installerText, /root \/ "marketplaces" \/ name/);
  // The installer must not stage a second top-level marketplace tree.
  assert.doesNotMatch(
    installerText,
    /^\s*MARKETPLACE_DIR=.*\/usr\/local\/share\/holyclauder\/marketplaces/m,
  );
  assert.match(installerText, /SETTINGS_SEED/);
});

test('release verification fails on a broken plugin registry', () => {
  const text = readFileSync(`${root}scripts/release-verify.sh`, 'utf8');
  // The gate must consult the real CLI, not only count manifest rows. The
  // -i flag is required for the heredoc-fed Python check to reach the container.
  assert.match(text, /docker exec -i/);
  assert.match(text, /"plugin", "marketplace", "list"/);
  assert.match(text, /"plugin", "list", "--json"/);
  assert.match(text, /"plugin", "details"/);
  // Non-empty per-plugin errors arrays are a failure.
  assert.match(text, /plugin\.get\("errors"\)/);
  assert.match(text, /reports errors for/);
  // Registry schema is validated too.
  assert.match(text, /lastUpdated must be a string/);
  assert.match(text, /autoUpdate must be false/);
  assert.match(text, /official marketplace must use a github source/);
});
