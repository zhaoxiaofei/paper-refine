#!/usr/bin/env node
/**
 * install-codex-mcp.mjs — import Codex MCP servers into a DeepSeek Harness (DSH) profile.
 *
 * DSH does not read ~/.codex/config.toml. It mounts one @deepseek-ai/dsh-mcp-client
 * row per MCP server in the profile's cordis.patch.yml. This script:
 *
 *   1. asks the Codex CLI for the *resolved* server list (`codex mcp list --json`),
 *   2. installs @deepseek-ai/dsh-mcp-client@<dsh version> into the DSH profile,
 *   3. translates each server into an idempotent, marked block in cordis.patch.yml,
 *   4. backs up the patch, then validates the composition with `dsh --dump-config`.
 *
 * The generated block is managed: re-running replaces it, leaving the rest of
 * cordis.patch.yml untouched. Codex config/plugin files are never modified.
 *
 * Usage:
 *   ./install-codex-mcp.mjs [options]
 *
 * Options:
 *   --profile <name>       DSH profile (default: $DSH_PROFILE or "headless")
 *   --dsh-home <dir>       DSH home (default: $DSH_HOME or ~/.dsh)
 *   --codex-home <dir>     Codex home (default: $CODEX_HOME or ~/.codex)
 *   --config <file>        Codex config.toml (default: <codex-home>/config.toml)
 *   --servers-json <file>  Use an exported `codex mcp list --json` file instead
 *   --prefix <text>        Prefix each imported serverName (e.g. "codex-")
 *   --only <names>         Comma-separated Codex server names to import
 *   --exclude <names>      Comma-separated Codex server names to skip
 *   --include-disabled     Import disabled Codex servers as disabled DSH rows
 *   --no-install           Do not run `dsh plugin add`; require an installed/local copy
 *   --dry-run              Print the patch and planned actions; write nothing
 *   --remove               Remove the managed block (does not uninstall the plugin)
 *   --merge                Keep managed rows this run does not mention (native,
 *                          explicit-server installs must not drop other servers)
 *   --no-verify            Skip `dsh --dump-config` after writing
 *   -h, --help             Show this help
 */

import { execFileSync } from 'node:child_process';
import { createHash, randomBytes } from 'node:crypto';
import { createRequire } from 'node:module';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import process from 'node:process';

const PLUGIN = '@deepseek-ai/dsh-mcp-client';
const BEGIN = '# >>> codex-mcp-import (managed block; regenerate with install-codex-mcp.mjs) >>>';
const END = '# <<< codex-mcp-import <<<';

const HELP = `Import Codex MCP servers into a DeepSeek Harness (DSH) profile.

Usage: install-codex-mcp.mjs [options]

  --profile <name>       DSH profile (default: $DSH_PROFILE or "headless")
  --dsh-home <dir>       DSH home (default: $DSH_HOME or ~/.dsh)
  --codex-home <dir>     Codex home (default: $CODEX_HOME or ~/.codex)
  --config <file>        Codex config.toml (default: <codex-home>/config.toml)
  --servers-json <file>  Use an exported "codex mcp list --json" file
  --prefix <text>        Prefix each imported serverName (e.g. "codex-")
  --only <names>         Comma-separated Codex server names to import
  --exclude <names>      Comma-separated Codex server names to skip
  --include-disabled     Import disabled Codex servers as disabled DSH rows
  --no-install           Do not run "dsh plugin add"
  --dry-run              Print the patch and planned actions; write nothing
  --remove               Remove the managed block (keeps the plugin installed)
  --merge                Keep managed rows this run does not mention
  --no-verify            Skip the post-write "dsh --dump-config" check
  -h, --help             Show this help

The block lives in <dsh-home>/profiles/<profile>/cordis.patch.yml and is
replaced on every run. Everything outside the two marker lines is preserved.
`;

function die(message) {
  process.stderr.write(`install-codex-mcp: ${message}\n`);
  process.exit(1);
}

function note(message) {
  process.stdout.write(`install-codex-mcp: ${message}\n`);
}

function warn(message) {
  process.stderr.write(`install-codex-mcp: warning: ${message}\n`);
}

function expandHome(p) {
  if (!p) return p;
  if (p === '~') return os.homedir();
  if (p.startsWith('~/')) return path.join(os.homedir(), p.slice(2));
  return p;
}

function parseArgs(argv) {
  const opts = {
    profile: process.env.DSH_PROFILE || 'headless',
    dshHome: expandHome(process.env.DSH_HOME || path.join(os.homedir(), '.dsh')),
    codexHome: expandHome(process.env.CODEX_HOME || path.join(os.homedir(), '.codex')),
    config: null,
    serversJson: null,
    prefix: '',
    only: new Set(),
    exclude: new Set(),
    includeDisabled: false,
    install: true,
    dryRun: false,
    remove: false,
    merge: false,
    verify: true,
    help: false,
  };
  let onlySeen = false;

  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    const need = () => {
      const value = argv[++i];
      if (value === undefined) die(`${arg} needs a value`);
      return value;
    };
    switch (arg) {
      case '--profile': opts.profile = need(); break;
      case '--dsh-home': opts.dshHome = expandHome(need()); break;
      case '--codex-home': opts.codexHome = expandHome(need()); break;
      case '--config': opts.config = expandHome(need()); break;
      case '--servers-json': opts.serversJson = expandHome(need()); break;
      case '--prefix': opts.prefix = need(); break;
      case '--only':
        onlySeen = true;
        for (const name of need().split(',').map((item) => item.trim()).filter(Boolean)) opts.only.add(name);
        break;
      case '--exclude':
        for (const name of need().split(',').map((item) => item.trim()).filter(Boolean)) opts.exclude.add(name);
        break;
      case '--include-disabled': opts.includeDisabled = true; break;
      case '--no-install': opts.install = false; break;
      case '--dry-run': opts.dryRun = true; break;
      case '--remove': opts.remove = true; break;
      case '--merge': opts.merge = true; break;
      case '--no-verify': opts.verify = false; break;
      case '-h':
      case '--help': opts.help = true; break;
      default:
        if (arg.startsWith('-')) die(`unknown option ${JSON.stringify(arg)} (use --help)`);
        die(`unexpected argument ${JSON.stringify(arg)} (use --help)`);
    }
  }
  // `--only ''` / `--only ,` produce an EMPTY filter, which the selection
  // logic reads as "no filter" and imports every server. An explicitly empty
  // filter is a usage error, not a request for everything (F85).
  if (onlySeen && opts.only.size === 0) {
    die('--only needs at least one server name (an empty filter would import every server)');
  }
  return opts;
}

function which(command) {
  for (const dir of (process.env.PATH || '').split(path.delimiter)) {
    if (!dir) continue;
    const candidate = path.join(dir, command);
    try {
      if (!fs.statSync(candidate).isFile()) continue;
      fs.accessSync(candidate, fs.constants.X_OK);
      return candidate;
    } catch {
      // keep looking
    }
  }
  return null;
}

function realpathOrNull(p) {
  try {
    return fs.realpathSync(p);
  } catch {
    return null;
  }
}

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, 'utf8'));
}

function findDshRoot(dshBin) {
  let dir = path.dirname(realpathOrNull(dshBin) || dshBin);
  for (;;) {
    const manifest = path.join(dir, 'package.json');
    if (fs.existsSync(manifest)) {
      try {
        const pkg = readJson(manifest);
        if (pkg.name === '@deepseek-ai/dsh') return dir;
      } catch {
        // not the one
      }
    }
    const parent = path.dirname(dir);
    if (parent === dir) return null;
    dir = parent;
  }
}

function dshVersion(dshBin, env) {
  let out;
  try {
    out = execFileSync(dshBin, ['--version'], {
      env,
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'pipe'],
    });
  } catch (error) {
    die(`could not run "dsh --version": ${error.stderr?.toString().trim() || error.message}`);
  }
  const match = String(out).match(/\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?/);
  if (!match) die(`could not parse the dsh version from ${JSON.stringify(out.trim())}`);
  return match[0];
}

function hasExactDependency(profileDir, packageName, version) {
  const manifest = path.join(profileDir, 'package.json');
  if (!fs.existsSync(manifest)) return false;
  try {
    const pkg = readJson(manifest);
    return pkg.dependencies?.[packageName] === version;
  } catch {
    return false;
  }
}

function findLocalPlugin(dshRoot, version) {
  if (!dshRoot) return null;
  const candidates = [];
  const requireFromDsh = createRequire(path.join(dshRoot, 'package.json'));
  try {
    const resolved = requireFromDsh.resolve(PLUGIN);
    candidates.push(resolved);
  } catch {
    // package may use exports that require.resolve cannot reach; try paths below
  }
  candidates.push(path.join(dshRoot, 'node_modules', PLUGIN, 'lib', 'index.js'));

  let mismatch = null;
  for (const candidate of candidates) {
    const file = realpathOrNull(candidate);
    if (!file || !fs.existsSync(file)) continue;
    let dir = path.dirname(file);
    for (;;) {
      const manifest = path.join(dir, 'package.json');
      if (fs.existsSync(manifest)) {
        try {
          const pkg = readJson(manifest);
          if (pkg.name === PLUGIN) {
            if (version && pkg.version !== version) {
              mismatch ??= { file, version: pkg.version, mismatch: true };
            } else {
              return { file, version: pkg.version, mismatch: false };
            }
            break;
          }
        } catch {
          // keep looking
        }
      }
      const parent = path.dirname(dir);
      if (parent === dir) break;
      dir = parent;
    }
  }
  return mismatch;
}

function ensurePlugin({ profile, profileDir, dshHome, dshBin, version, install, dryRun }) {
  const env = { ...process.env, DSH_HOME: dshHome };
  const spec = `${PLUGIN}@${version}`;

  if (hasExactDependency(profileDir, PLUGIN, version)) {
    return { name: PLUGIN, how: 'already installed' };
  }

  if (!install) {
    const local = findLocalPlugin(findDshRoot(dshBin), version);
    if (local && !local.mismatch) {
      return { name: local.file, how: `local copy ${local.file}` };
    }
    die(`${PLUGIN}@${version} is not installed in profile "${profile}" and --no-install was given`);
  }

  if (dryRun) {
    return { name: PLUGIN, how: `would install ${spec}` };
  }

  note(`installing ${spec} into profile "${profile}" ...`);
  try {
    execFileSync(dshBin, ['plugin', '--profile', profile, 'add', spec], {
      env,
      stdio: 'inherit',
    });
  } catch {
    const local = findLocalPlugin(findDshRoot(dshBin), version);
    if (local && !local.mismatch) {
      warn(`registry install failed; falling back to the copy shipped with DSH: ${local.file}`);
      return { name: local.file, how: `local copy ${local.file}` };
    }
    die(`could not install ${spec} (see the pnpm output above)`);
  }

  if (!hasExactDependency(profileDir, PLUGIN, version)) {
    warn(`the profile manifest still does not pin ${spec}; the patch will use the package name and may fail to load`);
  }
  return { name: PLUGIN, how: `installed ${spec}` };
}

function readServers(opts) {
  if (opts.serversJson) {
    try {
      const parsed = JSON.parse(fs.readFileSync(opts.serversJson, 'utf8'));
      if (!Array.isArray(parsed)) die(`${opts.serversJson} must contain a JSON array`);
      // Every element must be a server OBJECT with a name: a `null` entry
      // crashed later in `server.name` (F073).
      const bad = parsed.findIndex((server) => !server || typeof server !== 'object'
        || Array.isArray(server) || typeof server.name !== 'string'
        || !server.name.trim());
      if (bad >= 0) {
        die(`${opts.serversJson}: entry ${bad} is not a server object with a `
            + `non-empty string "name"`);
      }
      return parsed;
    } catch (error) {
      die(`could not read ${opts.serversJson}: ${error.message}`);
    }
  }

  const codex = which('codex');
  if (!codex) {
    die('the "codex" CLI was not found on PATH; install Codex or pass --servers-json <file>');
  }
  const env = { ...process.env, CODEX_HOME: opts.codexHome };
  try {
    const out = execFileSync(codex, ['mcp', 'list', '--json'], {
      env,
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'pipe'],
      maxBuffer: 32 * 1024 * 1024,
    });
    const parsed = JSON.parse(out);
    if (!Array.isArray(parsed)) die('codex mcp list --json did not return an array');
    // Validate every element exactly like the --servers-json path: a null or
    // scalar entry reached `server.name` in the --only/merge/main loops and
    // crashed with a raw TypeError before transformServer's guard could skip it
    // (F28/R01).
    const bad = parsed.findIndex((server) => !server || typeof server !== 'object'
      || Array.isArray(server) || typeof server.name !== 'string'
      || !server.name.trim());
    if (bad >= 0) {
      die(`codex mcp list --json: entry ${bad} is not a server object with a `
          + `non-empty string "name"`);
    }
    return parsed;
  } catch (error) {
    const stderr = error.stderr?.toString().trim();
    die(`could not run "codex mcp list --json"${stderr ? `: ${stderr}` : `: ${error.message}`}`);
  }
}

function hash(text) {
  return createHash('sha256').update(String(text)).digest('hex');
}

function slug(raw) {
  let s = String(raw)
    .normalize('NFKD')
    .replace(/[^A-Za-z0-9_-]+/g, '-')
    .replace(/^-+|-+$/g, '');
  if (!s) s = 'server';
  if (s.length > 32) s = `${s.slice(0, 23)}-${hash(raw).slice(0, 8)}`;
  return s;
}

function uniqueName(base, used) {
  let name = base;
  let i = 2;
  while (used.has(name)) {
    const suffix = `-${i++}`;
    name = `${base.slice(0, 32 - suffix.length)}${suffix}`;
  }
  used.add(name);
  return name;
}

function uniqueId(base, used) {
  let id = base;
  let i = 2;
  while (used.has(id)) id = `${base}-${i++}`;
  used.add(id);
  return id;
}

function js(expression) {
  return { __js: expression };
}

function envExpression(name) {
  return js(`process.env[${JSON.stringify(name)}] ?? ''`);
}

function collectExistingServerNames(text) {
  const names = new Set();
  const re = /^\s*serverName:\s*['"]?([A-Za-z0-9_-]+)['"]?\s*(?:#.*)?$/gm;
  let match;
  while ((match = re.exec(text)) !== null) names.add(match[1]);
  return names;
}

function collectExistingIds(text) {
  const ids = new Set();
  const re = /^\s*-\s+id:\s*(?:"([^"]+)"|'([^']+)'|([A-Za-z0-9_.-]+))\s*(?:#.*)?$/gm;
  let match;
  while ((match = re.exec(text)) !== null) ids.add(match[1] || match[2] || match[3]);
  return ids;
}

function transformServer(server, opts, usedNames, usedIds, pluginName) {
  if (!server || typeof server !== 'object' || Array.isArray(server)) {
    return { skipped: true, reason: 'entry is not a server object' };
  }
  const t = server.transport || {};
  const display = server.name || 'server';
  const warnings = [];

  if (server.enabled === false && !opts.includeDisabled) {
    return { skipped: true, reason: 'disabled in Codex (use --include-disabled to import)' };
  }

  const requestedName = `${opts.prefix || ''}${display}`;
  const serverName = uniqueName(slug(requestedName), usedNames);
  const id = uniqueId(`codex-mcp-${serverName}`, usedIds);

  const config = {
    transport: null,
    serverName,
  };

  const type = t.type;
  if (type === 'stdio') {
    if (!t.command) {
      return { skipped: true, reason: 'stdio server has no command' };
    }
    config.transport = 'stdio';
    config.command = String(t.command);
    if (Array.isArray(t.args) && t.args.length > 0) config.args = t.args.map(String);

    const env = Object.create(null);
    for (const [key, value] of Object.entries(t.env || {})) env[key] = String(value);
    if (t.env_vars != null && !Array.isArray(t.env_vars)) {
      warnings.push('ignored malformed transport.env_vars (expected a list)');
    }
    for (const entry of (Array.isArray(t.env_vars) ? t.env_vars : [])) {
      const name = typeof entry === 'string' ? entry : entry?.name;
      if (!name) {
        warnings.push('ignored an env_vars entry that has no name');
        continue;
      }
      env[name] = envExpression(name);
      if (process.env[name] === undefined) {
        warnings.push(`env var ${name} is not set now; DSH will read it when it starts`);
      }
      if (entry && typeof entry === 'object' && entry.source && entry.source !== 'local') {
        warnings.push(`env var ${name} uses source ${JSON.stringify(entry.source)}; DSH reads only the launch environment`);
      }
    }
    if (Object.keys(env).length > 0) config.env = env;
    if (t.cwd) config.cwd = String(t.cwd);
  } else if (type === 'streamable_http' || type === 'streamable-http' || type === 'http') {
    if (!t.url) {
      return { skipped: true, reason: 'HTTP server has no url' };
    }
    config.transport = 'streamable-http';
    config.url = String(t.url);

    const headers = {};
    for (const [key, value] of Object.entries(t.http_headers || {})) headers[key] = String(value);
    for (const [header, envName] of Object.entries(t.env_http_headers || {})) {
      headers[header] = envExpression(String(envName));
      if (process.env[envName] === undefined) {
        warnings.push(`header env var ${envName} is not set now; DSH will read it when it starts`);
      }
    }
    if (t.bearer_token_env_var) {
      const hasAuth = Object.keys(headers).some((key) => key.toLowerCase() === 'authorization');
      if (!hasAuth) {
        const name = String(t.bearer_token_env_var);
        headers.Authorization = js(`\`Bearer \${process.env[${JSON.stringify(name)}] ?? ''}\``);
        if (process.env[name] === undefined) {
          warnings.push(`bearer token env var ${name} is not set now; DSH will read it when it starts`);
        }
      }
    }
    if (Object.keys(headers).length > 0) config.headers = headers;
    if (t.http_headers_helper) {
      warnings.push('http_headers_helper is not supported by dsh-mcp-client; its headers are not imported');
    }
  } else {
    return { skipped: true, reason: `unsupported transport ${JSON.stringify(type)}` };
  }

  if (server.tool_timeout_sec != null) {
    // A non-numeric value used to become `toolCallTimeoutMs: NaN`, which the
    // generated YAML then carried as a literal. Only a finite positive number
    // is a timeout; record the bad input instead of writing it.
    const seconds = Number(server.tool_timeout_sec);
    // Check the value that is actually written: `Number.isFinite(seconds)`
    // passed for 1e308, and `Math.round(seconds * 1000)` then overflowed to
    // Infinity, which emitConfig wrote as the literal `toolCallTimeoutMs:
    // Infinity` (F051). A safe positive integer of milliseconds is a timeout.
    const millis = Number.isFinite(seconds) && seconds > 0
      ? Math.round(seconds * 1000)
      : NaN;
    if (Number.isSafeInteger(millis) && millis > 0) {
      config.toolCallTimeoutMs = millis;
    } else {
      warnings.push(`tool_timeout_sec=${JSON.stringify(server.tool_timeout_sec)} is not a positive number of milliseconds; no per-server timeout was written`);
    }
  }
  if (server.startup_timeout_sec != null) {
    warnings.push(`startup_timeout_sec=${server.startup_timeout_sec} has no DSH per-server equivalent; connection errors are logged and the harness continues`);
  }
  if (server.enabled_tools != null || server.disabled_tools != null) {
    warnings.push('enabled_tools/disabled_tools have no DSH per-server equivalent; all server tools are exposed');
  }
  if (server.auth_status && !['unsupported', 'bearer_token', 'none'].includes(server.auth_status)) {
    warnings.push(`Codex auth mode ${JSON.stringify(server.auth_status)} is not supported; use a static header or bearer token`);
  }

  return {
    skipped: false,
    entry: {
      id,
      name: pluginName,
      sourceName: display,
      disabled: server.enabled === false,
      config,
    },
    warnings,
  };
}

function quote(value) {
  // JSON double-quoted strings are valid YAML double-quoted scalars.
  return JSON.stringify(String(value));
}

function emitConfig(config, indent) {
  const pad = ' '.repeat(indent);
  const lines = [];
  for (const [key, value] of Object.entries(config)) {
    if (value === undefined) continue;
    if (value && typeof value === 'object' && !Array.isArray(value) && value.__js) {
      lines.push(`${pad}${key}: !!js ${quote(value.__js)}`);
      continue;
    }
    if (Array.isArray(value)) {
      if (value.length === 0) {
        lines.push(`${pad}${key}: []`);
        continue;
      }
      lines.push(`${pad}${key}:`);
      for (const item of value) lines.push(`${pad}  - ${quote(item)}`);
      continue;
    }
    if (value && typeof value === 'object') {
      const keys = Object.keys(value);
      if (keys.length === 0) {
        lines.push(`${pad}${key}: {}`);
        continue;
      }
      lines.push(`${pad}${key}:`);
      for (const [childKey, childValue] of Object.entries(value)) {
        if (childValue && typeof childValue === 'object' && childValue.__js) {
          lines.push(`${pad}  ${quote(childKey)}: !!js ${quote(childValue.__js)}`);
        } else {
          lines.push(`${pad}  ${quote(childKey)}: ${quote(childValue)}`);
        }
      }
      continue;
    }
    if (typeof value === 'number' || typeof value === 'boolean') {
      lines.push(`${pad}${key}: ${value}`);
      continue;
    }
    lines.push(`${pad}${key}: ${quote(value)}`);
  }
  return lines;
}

function renderEntry(entry) {
  const lines = [`    - id: ${quote(entry.id)}`, `      name: ${quote(entry.name)}`];
  if (entry.disabled) lines.push('      disabled: true');
  lines.push('      config:');
  lines.push(...emitConfig(entry.config, 8));
  return lines;
}

/**
 * Read the entries already inside the managed block, verbatim.
 *
 * `--merge` uses this to keep servers a later run does not mention: an install
 * that names its own two servers explicitly (no Codex config involved) must not
 * silently delete the rows another source put there. Entries are the tool's own
 * emission format, so each starts at a `    - id:` line and is identified by
 * its `serverName`.
 */
function parseExistingEntries(text) {
  const begin = text.indexOf(BEGIN);
  // Search for END from BEGIN, not from offset 0: a stray END earlier in the
  // file sliced an empty block, so --merge kept no existing row.
  const end = begin >= 0 ? text.indexOf(END, begin) : -1;
  if (begin < 0 || end < begin) return [];
  const lines = text.slice(begin + BEGIN.length, end).split('\n');
  const starts = [];
  for (let i = 0; i < lines.length; i++) {
    if (/^ {4}- id: /.test(lines[i])) starts.push(i);
  }
  const entries = [];
  for (let k = 0; k < starts.length; k++) {
    const from = starts[k];
    const to = k + 1 < starts.length ? starts[k + 1] : lines.length;
    const chunk = lines.slice(from, to);
    while (chunk.length > 0 && chunk[chunk.length - 1].trim() === '') chunk.pop();
    let serverName = null;
    for (const line of chunk) {
      const m = line.match(/^ {8}serverName: (.*)$/);
      if (m) {
        serverName = unquoteValue(m[1]);
        break;
      }
    }
    if (chunk.length > 0) entries.push({ serverName, lines: chunk });
  }
  return entries;
}

function unquoteValue(raw) {
  const text = String(raw).trim();
  if (text.startsWith('"')) {
    try {
      return JSON.parse(text);
    } catch {
      return text;
    }
  }
  if (text.startsWith("'") && text.endsWith("'")) return text.slice(1, -1);
  return text;
}

function emitBlock(entries, keep = []) {
  const replaced = new Set(entries.map((entry) => entry.config.serverName));
  const kept = [];
  const seen = new Set();
  for (const item of keep) {
    if (!item.serverName || replaced.has(item.serverName) || seen.has(item.serverName)) continue;
    seen.add(item.serverName);
    kept.push(item);
  }
  if (entries.length === 0 && kept.length === 0) return '';
  const lines = [BEGIN, '- insert:'];
  for (const entry of entries) lines.push(...renderEntry(entry));
  for (const item of kept) lines.push(...item.lines);
  lines.push(END);
  return `${lines.join('\n')}\n`;
}

/**
 * Refuse a managed block that never closes.
 *
 * `mergePatch` can only replace a block delimited by BOTH markers; with the
 * closing marker gone (a truncated write, a hand edit) it would leave the old
 * fragment in place and append a second block, so the profile would register
 * the same server twice. Both writers must stop there and not guess.
 */
function assertBlockClosed(patchFile, text) {
  const begin = text.indexOf(BEGIN);
  if (begin < 0) return;
  const end = text.indexOf(END, begin);
  if (end < begin) {
    const line = text.slice(0, begin).split('\n').length;
    die(`${patchFile}: the managed block opens at line ${line} but has no closing marker; `
        + 'refusing to rewrite it (restore the file from a backup first)');
  }
  // A SECOND managed block is not reconciled by the normal writer either: it
  // rewrites only the first block and leaves the rest stale, so a re-run never
  // converges (F091). This check belongs on EVERY write, not only --merge.
  const second = text.indexOf(BEGIN, end + END.length);
  if (second >= 0) {
    const line = text.slice(0, second).split('\n').length;
    die(`${patchFile}: the file carries more than one managed block (another begins at `
        + `line ${line}); a rewrite reconciles only the first and would leave the rest `
        + 'stale -- restore the file from a backup or remove the extra block first');
  }
}

/**
 * Refuse a `--merge` that cannot account for every row already in the block.
 *
 * `--merge` keeps the rows this run does not mention, but it keeps them as TEXT
 * it parsed itself: a row whose `- id:` indentation drifted, or a row with no
 * `serverName`, would be silently dropped by the rewrite. This check turns that
 * data loss into an error the operator can act on.
 */
function assertMergeable(patchFile, text, keep) {
  const blocks = text.split(BEGIN).length - 1;
  if (blocks > 1) {
    die(`${patchFile}: the file carries ${blocks} managed blocks; --merge reads only the first and `
        + 'would drop the rest (restore the file from a backup, or remove the extra block, first)');
  }
  const begin = text.indexOf(BEGIN);
  if (begin < 0) return;
  const end = text.indexOf(END, begin);
  if (end < begin) {
    die(`${patchFile}: the managed block has no closing END after its BEGIN marker`);
  }
  const block = text.slice(begin + BEGIN.length, end);
  const rows = (block.match(/^\s*-\s+id:/gm) || []).length;
  const named = keep.filter((item) => item.serverName).length;
  if (rows !== keep.length || named !== keep.length) {
    die(`${patchFile}: the managed block carries ${rows} row(s) but only ${named} of ${keep.length} `
        + 'could be read (a row without a serverName, or a row this writer did not recognise); '
        + 'refusing to --merge, which would silently drop the rest');
  }
  // The writer emits kept rows keyed by serverName (a repeated name is written
  // once, because one profile cannot register the same server twice). Counting
  // rows/named above does NOT see a duplicate NAME, so two rows naming the same
  // server passed this check and the second was dropped silently. Never dedup
  // an operator's rows without saying so: refuse the merge instead.
  const names = keep.map((item) => item.serverName).filter(Boolean);
  const duplicates = [...new Set(names.filter((name, i) => names.indexOf(name) !== i))];
  if (duplicates.length > 0) {
    die(`${patchFile}: the managed block carries duplicate serverName row(s) `
        + `${duplicates.map((n) => JSON.stringify(n)).join(', ')}; --merge keys kept rows by `
        + 'serverName, so rewriting it would silently drop the duplicate. Remove or rename the '
        + 'duplicate row first');
  }
}

function stripManagedBlock(text) {
  const escapedBegin = BEGIN.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const escapedEnd = END.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const re = new RegExp(`(?:^|\\n)${escapedBegin}[\\s\\S]*?${escapedEnd}\\n?`, 'g');
  return text.replace(re, '\n');
}

/** Drop a lone `[]` flow sequence from an effectively-empty YAML document,
 * keeping every comment on it. `[]  # note` is empty YAML with a comment. */
function withoutEmptyFlowSequence(text) {
  return text.replace(/(^|\n)[ \t]*\[[ \t]*\][ \t]*/g, '$1');
}

function isEffectivelyEmpty(text) {
  const stripped = text
    .replace(/#[^\n]*/g, '')
    .replace(/\s+/g, '');
  return stripped === '' || stripped === '[]';
}

function mergePatch(existing, block) {
  const begin = existing.indexOf(BEGIN);
  const end = begin >= 0 ? existing.indexOf(END, begin) : -1;
  const remainder = stripManagedBlock(existing);
  if (!block) {
    if (isEffectivelyEmpty(remainder)) {
      // Preserve the remainder verbatim (comments included) and replace only
      // the empty flow sequence. Keeping just the lines that START with `#`
      // dropped a comment that sat on the `[]` line itself (F049).
      const body = withoutEmptyFlowSequence(remainder).replace(/\s+$/, '');
      return `${body ? `${body}\n` : ''}[]\n`;
    }
    const trimmed = remainder.replace(/\s+$/, '');
    return `${trimmed}\n`;
  }
  if (begin >= 0 && end >= 0) {
    // Splice the new block into the OLD block's span: appending it after the
    // trimmed remainder moved every entry written below the managed block
    // (e.g. a trailing `- insert:`) ABOVE it, changing row order silently.
    const prefix = existing.slice(0, begin);
    let suffix = existing.slice(end + END.length);
    if (suffix.startsWith('\n') && block.endsWith('\n')) suffix = suffix.slice(1);
    return prefix + block + suffix;
  }
  if (isEffectivelyEmpty(remainder)) {
    const body = withoutEmptyFlowSequence(remainder).replace(/\s+$/, '');
    return `${body ? `${body}\n` : ''}${block}`;
  }
  const trimmed = remainder.replace(/\s+$/, '');
  return `${trimmed}\n\n${block}`;
}

function backup(file) {
  const stamp = new Date().toISOString()
    .replace(/[-:]/g, '').replace('T', '-').replace('Z', '');
  const source = fs.readFileSync(file);
  // `wx` is O_CREAT|O_EXCL: it never follows a symlink planted at the
  // predictable backup name. The old existsSync loop was false for a DANGLING
  // symlink, and writeFileSync then created the link target with the backup
  // bytes (the generated patch can carry API keys).
  for (let suffix = 1; suffix <= 100; suffix += 1) {
    const target = suffix === 1
      ? `${file}.bak-codex-mcp-${stamp}`
      : `${file}.bak-codex-mcp-${stamp}-${suffix}`;
    let fd;
    try {
      fd = fs.openSync(target, 'wx', 0o600);
    } catch (error) {
      if (error.code === 'EEXIST') continue;
      throw new Error(`could not create the backup ${target} (${error.code || error.message})`);
    }
    try {
      fs.writeFileSync(fd, source);
    } finally {
      fs.closeSync(fd);
    }
    return target;
  }
  throw new Error(`could not find a free backup name beside ${file}`);
}

function atomicWrite(file, text) {
  const dir = path.dirname(file);
  let stat = null;
  try {
    stat = fs.lstatSync(file);
  } catch (error) {
    if (error.code !== 'ENOENT') throw error;
  }
  if (stat && stat.isSymbolicLink()) {
    throw new Error(`refusing to write through a symlink at ${file}`);
  }
  // `wx` is O_CREAT|O_EXCL: a pre-created symlink at the predictable
  // `<name>.tmp-<pid>` name can no longer receive the bytes, and a leftover
  // file is not silently clobbered.
  for (let attempt = 0; attempt < 20; attempt += 1) {
    const tmp = path.join(dir,
      `.${path.basename(file)}.tmp-${process.pid}-${randomBytes(6).toString('hex')}`);
    let fd;
    try {
      fd = fs.openSync(tmp, 'wx', 0o600);
    } catch (error) {
      if (error.code === 'EEXIST') continue;
      throw error;
    }
    try {
      fs.writeFileSync(fd, text);
      fs.fsyncSync(fd);
    } finally {
      fs.closeSync(fd);
    }
    try {
      fs.renameSync(tmp, file);
    } catch (error) {
      try { fs.unlinkSync(tmp); } catch { /* best effort */ }
      throw error;
    }
    return;
  }
  throw new Error(`could not create a unique temporary beside ${file}`);
}

function verifyComposition({ dshBin, profile, env, patchFile, original }) {
  try {
    execFileSync(dshBin, ['--profile', profile, '--dump-config'], {
      env,
      stdio: ['ignore', 'ignore', 'pipe'],
      maxBuffer: 32 * 1024 * 1024,
    });
  } catch (error) {
    const stderr = error.stderr?.toString().trim();
    try {
      atomicWrite(patchFile, original);
      warn(`validation failed; restored the previous ${path.basename(patchFile)}`);
    } catch {
      warn(`validation failed and the previous file could not be restored`);
    }
    die(`the composed profile is invalid${stderr ? `:\n${stderr}` : ''}`);
  }
}

function main() {
  const opts = parseArgs(process.argv.slice(2));
  if (opts.help) {
    process.stdout.write(HELP);
    return;
  }

  opts.dshHome = path.resolve(opts.dshHome);
  opts.codexHome = path.resolve(opts.codexHome);
  if (opts.config) {
    opts.config = path.resolve(opts.config);
    if (path.basename(opts.config) !== 'config.toml') {
      die('--config must point at a file named config.toml; use --codex-home <dir> otherwise');
    }
    opts.codexHome = path.dirname(opts.config);
  }

  // --profile is a PROFILE NAME, never a path: `--profile ../../outside` used
  // to join out of <dsh-home>/profiles and write the managed block anywhere
  // the user could write. Reject separators, `..` and the empty name, then
  // require the resolved directory to stay inside the profiles root.
  if (!opts.profile || opts.profile === '.' || opts.profile === '..'
      || opts.profile.includes('/') || opts.profile.includes('\\')
      || path.isAbsolute(opts.profile)) {
    die(`invalid --profile ${JSON.stringify(opts.profile)}: use a profile NAME ` +
        `(no path separators, no "..")`);
  }
  const profilesRoot = path.resolve(opts.dshHome, 'profiles');
  const profileDir = path.resolve(profilesRoot, opts.profile);
  if (profileDir !== profilesRoot && !profileDir.startsWith(profilesRoot + path.sep)) {
    die(`invalid --profile ${JSON.stringify(opts.profile)}: it resolves outside ${profilesRoot}`);
  }
  const patchFile = path.join(profileDir, 'cordis.patch.yml');
  try {
    if (fs.lstatSync(patchFile).isSymbolicLink()) {
      die(`${patchFile} is a symlink; refusing to write through it`);
    }
  } catch (error) {
    if (error.code !== 'ENOENT') throw error;
  }
  if (!fs.existsSync(profileDir)) {
    die(`DSH profile "${opts.profile}" does not exist at ${profileDir}`);
  }
  // The lexical prefix check above does not contain a SYMLINKED profile
  // directory: `profiles/<name> -> /outside` passes it, and the write below
  // would land outside `<dsh-home>/profiles`. Compare the real paths too.
  const realProfilesRoot = realpathOrNull(profilesRoot);
  const realProfileDir = realpathOrNull(profileDir);
  if (realProfilesRoot === null || realProfileDir === null
      || (realProfileDir !== realProfilesRoot
          && !realProfileDir.startsWith(realProfilesRoot + path.sep))) {
    die(`invalid --profile ${JSON.stringify(opts.profile)}: its directory resolves ` +
        `outside ${profilesRoot}`);
  }
  if (!fs.existsSync(patchFile)) {
    die(`${patchFile} does not exist; initialize the profile with "dsh ${opts.profile} --from-default-profile headless" first`);
  }

  const env = { ...process.env, DSH_HOME: opts.dshHome };
  // --remove only rewrites the profile text, and a dry run only prints it;
  // neither needs the dsh CLI unless the verification step runs (F074).
  let dshBin = null;
  let version = null;
  if (!opts.remove || (opts.verify && !opts.dryRun)) {
    dshBin = which('dsh');
    if (!dshBin) die('the "dsh" command was not found on PATH');
    version = dshVersion(dshBin, env);
  }

  function checkPluginResolvable(pluginName) {
    if (path.isAbsolute(pluginName)) {
      if (!fs.existsSync(pluginName)) die(`the local MCP client file does not exist: ${pluginName}`);
      return;
    }
    try {
      createRequire(path.join(profileDir, 'package.json')).resolve(pluginName);
    } catch {
      warn(`${pluginName} is not resolvable from ${profileDir}; the profile may fail to load it`);
    }
  }

  const original = fs.readFileSync(patchFile, 'utf8');
  assertBlockClosed(patchFile, original);

  if (opts.remove) {
    const next = mergePatch(original, '');
    // mergePatch normalizes a trailing newline; a config that already has no
    // managed block (`[]` with no newline) must stay a strict no-op.
    if (next === original || next.trimEnd() === original.trimEnd()) {
      note('no managed block found; nothing to remove');
      return;
    }
    if (opts.dryRun) {
      process.stdout.write(next);
      return;
    }
    const saved = backup(patchFile);
    atomicWrite(patchFile, next);
    if (opts.verify) verifyComposition({ dshBin, profile: opts.profile, env, patchFile, original });
    note(`removed the managed MCP block from ${patchFile}`);
    note(`backup: ${saved}`);
    note(`the ${PLUGIN} package was left installed`);
    return;
  }

  const servers = readServers(opts);
  if (opts.only.size > 0) {
    // A typo in --only used to match nothing, emit an empty block and DELETE
    // the managed block while printing `imported 0 server(s)` + exit 0.
    const known = new Set(servers.map((server) => server.name));
    const unmatched = [...opts.only].filter((name) => !known.has(name));
    if (unmatched.length > 0) {
      die(`--only names no Codex server: ${unmatched.map((n) => JSON.stringify(n)).join(', ')}; `
          + `known server(s): ${[...known].sort().join(', ') || '(none)'}`);
    }
  }
  const plugin = ensurePlugin({
    profile: opts.profile,
    profileDir,
    dshHome: opts.dshHome,
    dshBin,
    version,
    install: opts.install,
    dryRun: opts.dryRun,
  });

  const cleaned = stripManagedBlock(original);
  if (!plugin.how.startsWith('would install')) checkPluginResolvable(plugin.name);
  const usedNames = collectExistingServerNames(cleaned);
  const usedIds = collectExistingIds(cleaned);
  const homePatch = path.join(opts.dshHome, 'cordis.patch.yml');
  if (fs.existsSync(homePatch)) {
    const homeText = stripManagedBlock(fs.readFileSync(homePatch, 'utf8'));
    for (const name of collectExistingServerNames(homeText)) usedNames.add(name);
    for (const id of collectExistingIds(homeText)) usedIds.add(id);
  }
  // A --merge keeps the rows this run does not mention, but those rows were
  // parsed out of the block that `cleaned` had ALREADY stripped. Seeding the
  // collision sets with the kept serverNames/ids is what keeps a new row from
  // reusing one: emitBlock silently dropped a kept row whose serverName the new
  // row took, and a reused id produced two `- id:` rows with one id (F048).
  const keep = opts.merge ? parseExistingEntries(original) : [];
  if (opts.merge) assertMergeable(patchFile, original, keep);
  for (const item of keep) {
    if (item.serverName) usedNames.add(item.serverName);
    for (const id of collectExistingIds(item.lines.join('\n'))) usedIds.add(id);
  }
  const entries = [];
  const skipped = [];

  // Free a kept row's name/id ONCE per requested name, before the loop. Doing
  // it inside the loop let two selected servers that slug to the same name
  // both reuse it, emitting duplicate serverName/id rows (F075).
  if (opts.merge) {
    const requestedNames = new Set();
    for (const server of servers) {
      if (opts.only.size > 0 && !opts.only.has(server.name)) continue;
      if (opts.exclude.has(server.name)) continue;
      requestedNames.add(slug(`${opts.prefix || ''}${server.name || 'server'}`));
    }
    for (const requested of requestedNames) {
      if (!keep.some((item) => item.serverName === requested)) continue;
      usedNames.delete(requested);
      // The kept row is about to be REPLACED, so its id is free too.
      for (const item of keep) {
        if (item.serverName !== requested) continue;
        for (const id of collectExistingIds(item.lines.join('\n'))) usedIds.delete(id);
      }
    }
  }

  for (const server of servers) {
    if (opts.only.size > 0 && !opts.only.has(server.name)) continue;
    if (opts.exclude.has(server.name)) continue;
    const result = transformServer(server, opts, usedNames, usedIds, plugin.name);
    // A null/non-object entry is skipped by transformServer; dereferencing
    // server.name here would re-introduce the crash the guard prevents.
    const displayName = (server && typeof server === 'object' && !Array.isArray(server)
      && server.name) ? String(server.name) : '(unnamed)';
    if (result.skipped) {
      skipped.push({ name: displayName, reason: result.reason });
      continue;
    }
    entries.push(result.entry);
    for (const warning of result.warnings) warn(`${displayName}: ${warning}`);
  }

  // A selection that transforms to zero entries used to emit an empty block:
  // mergePatch then spliced that emptiness into the existing block's span,
  // deleting every managed row, and the run still printed "imported 0
  // server(s)" and exited 0. Only --remove may delete the block on purpose.
  const blockBegin = original.indexOf(BEGIN);
  const blockEnd = blockBegin >= 0 ? original.indexOf(END, blockBegin) : -1;
  const existingRows = blockBegin >= 0 && blockEnd > blockBegin
    ? (original.slice(blockBegin + BEGIN.length, blockEnd).match(/^\s*-\s+id:/gm) || []).length
    : 0;
  if (entries.length === 0 && keep.length === 0 && existingRows > 0) {
    const skippedText = skipped.length > 0
      ? `; skipped: ${skipped.map((item) => `${item.name} (${item.reason})`).join(', ')}`
      : '';
    die(`the selection imports 0 server(s), which would delete the ${existingRows} managed `
        + `row(s) in ${patchFile}; refusing to rewrite it (use --remove to delete the block `
        + `deliberately)${skippedText}`);
  }
  const block = emitBlock(entries, keep);
  const next = mergePatch(original, block);

  if (opts.dryRun) {
    process.stdout.write(`# ${plugin.how}\n`);
    process.stdout.write(`# profile: ${opts.profile}\n`);
    process.stdout.write(`# patch:   ${patchFile}\n`);
    process.stdout.write(next);
    for (const item of skipped) process.stderr.write(`install-codex-mcp: skipped ${item.name}: ${item.reason}\n`);
    return;
  }

  if (next === original) {
    // The README promises the patch (and its backups) are 0600 because the
    // generated file can carry API keys. The no-op branch never reached
    // atomicWrite's 0600 temp, so a world-readable patch stayed that way
    // (F050).
    try {
      const st = fs.lstatSync(patchFile);
      if (st.isFile() && (st.mode & 0o777) !== 0o600) {
        fs.chmodSync(patchFile, 0o600);
      }
    } catch (error) {
      if (error.code !== 'ENOENT') throw error;
    }
    note('patch is already up to date');
  } else {
    const saved = backup(patchFile);
    atomicWrite(patchFile, next);
    if (opts.verify) verifyComposition({ dshBin, profile: opts.profile, env, patchFile, original });
    note(`updated ${patchFile}`);
    note(`backup: ${saved}`);
  }

  note(`${plugin.how}; imported ${entries.length} server(s) for DSH ${version}`);
  for (const entry of entries) {
    note(`  mcp__${entry.config.serverName}__*  <- ${entry.sourceName}${entry.disabled ? ' (disabled)' : ''}`);
  }
  for (const item of skipped) note(`  skipped ${item.name}: ${item.reason}`);
  note('restart the profile (headless has HMR off), then ask the agent to call an mcp__<server>__<tool> tool');
  note(`verify with: DSH_HOME=${opts.dshHome} dsh --profile ${opts.profile} --dump-config`);
}

main();
