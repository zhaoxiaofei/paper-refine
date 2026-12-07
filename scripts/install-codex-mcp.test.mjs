// Regression test for collectExistingIds() in install-codex-mcp.mjs.
//   node scripts/install-codex-mcp.test.mjs
// The installer calls main() at import time, so the function is extracted from
// the shipped source and evaluated on its own (it has no dependencies).
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const src = readFileSync(new URL('./install-codex-mcp.mjs', import.meta.url), 'utf8');
const start = src.indexOf('function collectExistingIds(text) {');
assert.notEqual(start, -1, 'collectExistingIds is missing from the installer');
const end = src.indexOf('\n}', start);
assert.notEqual(end, -1, 'collectExistingIds has no closing brace');
const collectExistingIds = new Function(
  src.slice(start, end + 2) + '\nreturn collectExistingIds;')();

const fails = [];
function check(name, fn) {
  try { fn(); console.log(`OK ${name}`); }
  catch (err) { fails.push(`${name}: ${err.message}`); console.log(`FAIL ${name}: ${err.message}`); }
}

const config = [
  'servers:',
  '  - id: "codex-mcp-docx-converter"   # existing native row',
  "  - id: 'codex-mcp-quoted' # single quotes + comment",
  '  - id: codex-mcp-plain',
  '  - id: codex-mcp-tail-comment   # trailing',
  '',
].join('\n');

check('an inline YAML comment does not hide an existing managed id', () => {
  const ids = collectExistingIds(config);
  assert.ok(ids.has('codex-mcp-docx-converter'),
            'inline-commented quoted id was missed');
  assert.ok(ids.has('codex-mcp-quoted'), 'inline-commented single-quoted id was missed');
  assert.ok(ids.has('codex-mcp-tail-comment'), 'inline-commented bare id was missed');
});
check('a plain id is still collected', () => {
  assert.ok(collectExistingIds(config).has('codex-mcp-plain'));
});
check('a comment-only line is not an id', () => {
  assert.equal(collectExistingIds('  # - id: not-real').size, 0);
});

if (fails.length) {
  console.log(`\n${fails.length} installer check(s) FAILED`);
  process.exit(1);
}
console.log('\nAll installer checks PASSED');
