// Structural regression checks for the signal/timeout safety fixes.
//   node safety.test.mjs
// The MCP server imports @modelcontextprotocol/server (not installed in this
// checkout), so the invariants are asserted on the shipped source: each one
// fails on the pre-fix tree and is the exact rule the runtime path must keep.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const fails = [];
function check(name, fn) {
  try { fn(); console.log(`OK ${name}`); }
  catch (err) { fails.push(`${name}: ${err.message}`); console.log(`FAIL ${name}: ${err.message}`); }
}
const index = readFileSync(new URL('./index.js', import.meta.url), 'utf8');
const runner = readFileSync(new URL('./run-child.mjs', import.meta.url), 'utf8');

check('every created staging root is registered with the shutdown set', () => {
  const creates = index.match(/stagingRoot = mkdtempSync\(/g) || [];
  assert.ok(creates.length >= 1, 'no staging root is created');
  assert.equal((index.match(/_ACTIVE_STAGING\.add\(stagingRoot\)/g) || []).length,
               creates.length, 'a created staging root is not registered (F05)');
});
check('a retained Windows pid file survives the staging cleanup', () => {
  // The pid file is written INSIDE the private staging root. Removing the root
  // unconditionally deleted the only taskkill record a failed tree kill prints
  // (F08), so the finally block must keep the stage while the file is retained.
  assert.match(index,
               /if \(!\(keepWindowsPidFile && windowsPidFile\)\) _removeStaging\(stagingRoot\)/);
});
check('the signal handler removes tracked staging roots before exit', () => {
  const m = index.match(/const _shutdown = \(\) => \{[\s\S]*?\n\};/);
  assert.ok(m, '_shutdown is missing');
  assert.match(m[0], /_ACTIVE_STAGING/);
  assert.match(m[0], /_removeStaging\(/);
});
check('the tree kill shares ONE aggregate taskkill deadline', () => {
  assert.match(runner, /const killDeadline = Date\.now\(\) \+ \d+/);
  assert.match(runner, /timeout: Math\.max\(1, remaining\)/);
  assert.doesNotMatch(runner, /timeout: 15000 \}\);\n        \} catch \(err\) \{\n          if/,
                      'the per-pid 15 s timeout is still in the WSL loop');
});

check('the DERIVED output is checked against the inputs like an explicit one', () => {
  // A planted symlink at the derived name resolved to the original manuscript
  // and installContainedFile then overwrote it (F03).
  assert.match(index, /the output must not be an input file/);
  assert.match(index, /some\(\(p\) => sameFile\(finalOutput, p\)\)/);
});

if (fails.length) {
  console.log(`\n${fails.length} safety check(s) FAILED`);
  process.exit(1);
}

console.log('\nAll safety checks PASSED');
