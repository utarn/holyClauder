import assert from 'node:assert/strict';
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const root = fileURLToPath(new URL('..', import.meta.url));
const rulesPath = join(root, 'templates', 'claude-global-CLAUDE.md');
const scriptsDir = join(root, 'scripts');

test('the managed global rules carry all four operating rules', () => {
  assert.ok(existsSync(rulesPath), 'templates/claude-global-CLAUDE.md must exist');
  const text = readFileSync(rulesPath, 'utf8');
  assert.match(text, /managed-by:\s*holyclauder/);
  assert.match(text, /PostgreSQL/i);
  assert.match(text, /HOLYCLAUDER_PUBLISHED_PORTS/);
  assert.match(text, /Docker Compose/i);
  assert.match(text, /run\.sh/);
  assert.match(text, /hc-checkpoint/);
  assert.match(text, /\.env\*?\.local|\.env/);
  assert.doesNotMatch(text, /~\/\.gemini|seed-agy|antigravity/i);
  assert.doesNotMatch(text, /AGY_|GEMINI_API_KEY/);
});

test('no Antigravity or Gemini rule seeders remain in the image scripts', () => {
  const leftovers = readdirSync(scriptsDir).filter(
    (name) => name.startsWith('seed-agy') || name.startsWith('seed-claude'),
  );
  assert.deepEqual(leftovers, [], `unexpected seeders: ${leftovers.join(', ')}`);
});
