// Containment for the optional DOCX_MCP_ALLOWED_ROOTS restriction.
//
// A lexical prefix check on `path.resolve()` is NOT containment: the docx path
// only has to LOOK like it lives under an allowed root, so a symlink placed
// inside the root (`<root>/x.docx -> /etc/secret.docx`) passes the string test
// while `execFile` opens the target outside the root. Both sides are therefore
// resolved with `realpath` before the comparison. Kept dependency-free (node:
// core only) so the rule is unit-testable without the MCP SDK installed.
import { closeSync, constants, fstatSync, fsyncSync, lstatSync, openSync,
         readSync, realpathSync, renameSync, statSync, unlinkSync,
         writeSync } from 'node:fs';
import * as path from 'node:path';

/** True when the LEXICAL final component is a symlink (ENOENT = not one).
 *
 * realOrResolved() follows the final component, so an output symlink checked
 * AFTER resolution looks like its regular target; callers must lstat the path
 * they were handed before resolving it.
 */
export function finalComponentSymlink(p) {
  try {
    return lstatSync(p).isSymbolicLink();
  } catch (error) {
    // ENOENT: the output does not exist yet. ENOTDIR/EACCES: the parent is a
    // regular file or is not traversable, so the path cannot name a symlink
    // this function could resolve; the later containment/write step reports
    // the bad path through the tool's isError result instead of an unhandled
    // JSON-RPC error (F11).
    if (error && (error.code === 'ENOENT' || error.code === 'ENOTDIR'
                  || error.code === 'EACCES')) return false;
    throw error;
  }
}

export function realOrResolved(p) {
  // A path that does not exist yet (the redline OUTPUT, above all) must still
  // be resolved through its deepest EXISTING ancestor: `realpathSync` alone
  // fails on it and the lexical fallback would let a symlinked directory inside
  // an allowed root smuggle the write outside it. A root that does not exist
  // keeps its resolved shape, and a component that cannot be resolved at all
  // (broken link, racing delete) keeps the lexical shape too.
  const abs = path.resolve(p);
  const tail = [];
  for (let head = abs; ; ) {
    try {
      const real = realpathSync(head);
      return tail.length ? path.join(real, ...tail) : real;
    } catch {
      const parent = path.dirname(head);
      if (parent === head) return abs;
      tail.unshift(path.basename(head));
      head = parent;
    }
  }
}

/** The allowed roots from DOCX_MCP_ALLOWED_ROOTS (PATH-delimiter separated). */
export function allowedRoots(value) {
  const raw = String(value ?? '');
  if (raw === '') return [];        // unset: containment is deliberately off
  const roots = raw
    .split(path.delimiter)
    .map((r) => r.trim())
    .filter(Boolean)
    .map((r) => {
      // A FILE accepted as an allowed "root" disabled the write containment:
      // the derived PDF beside it landed outside the intended tree (F148).
      const real = realOrResolved(r);
      let st = null;
      try { st = statSync(real); } catch { st = null; }
      if (!st || !st.isDirectory()) {
        throw new Error(`DOCX_MCP_ALLOWED_ROOTS entry is not an existing `
                        + `directory: ${r}`);
      }
      return real;
    });
  if (!roots.length) {
    // Set but carrying only delimiters/whitespace. `containsPath` used to read
    // the empty list as "allow anything", so a malformed value silently
    // disabled containment; fail closed instead.
    throw new Error('DOCX_MCP_ALLOWED_ROOTS is set but names no roots; unset it to '
                    + 'disable containment or name at least one root');
  }
  return roots;
}

function hasDanglingSymlink(p) {
  // `realOrResolved` falls back to the lexical path when a component cannot be
  // resolved. For a DANGLING symlink that fallback is exactly the bypass: the
  // path looks inside the root, but the first write follows the link outside
  // it. Walk the existing components and refuse the path when a link on it has
  // no target.
  const abs = path.resolve(p);
  // Start at the path's ROOT (POSIX "/" or a Windows drive/UNC root) and join
  // only the remainder. Seeding the walk at `path.sep` and then feeding it the
  // drive component produced a path like "\C:" on win32, which lstat throws on,
  // so the walk returned false for EVERY Windows path and the dangling-link
  // check never fired (F038).
  const root = path.parse(abs).root;
  let cur = root;
  for (const part of abs.slice(root.length).split(path.sep).filter(Boolean)) {
    cur = path.join(cur, part);
    try {
      if (lstatSync(cur).isSymbolicLink()) {
        try {
          realpathSync(cur);
        } catch {
          return true;
        }
      }
    } catch {
      return false;             // a component that does not exist yet
    }
  }
  return false;
}

function isInside(abs, roots) {
  // A root that already ENDS with the separator is the filesystem root: adding
  // another one turned "/" into "//", which no absolute path starts with, so
  // the "allow everything" spelling DOCX_MCP_ALLOWED_ROOTS=/ refused every file.
  return roots.some((r) => abs === r
    || abs.startsWith(r.endsWith(path.sep) ? r : r + path.sep));
}

/** True when `target` is under one of `roots` (an empty list = variable unset). */
export function containsPath(target, roots) {
  if (!roots || !roots.length) return true;
  if (hasDanglingSymlink(target)) return false;
  return isInside(realOrResolved(target), roots);
}

/** True when post-run cleanup may delete a stray file at `target`.
 *
 * A final-component SYMLINK may always be unlinked: removing the link never
 * touches its target. A REGULAR file is deletable only when its parent still
 * resolves inside `roots`: when a directory component was swapped for an
 * outside symlink, `lstatSync(target).isFile()` is true for the OUTSIDE file
 * and an unconditional `rmSync` destroys a file the tool refused to write
 * (F010). `roots` unset keeps the historical cleanup behaviour.
 */
export function strayRemovalAllowed(target, roots) {
  try {
    if (lstatSync(target).isSymbolicLink()) return true;
    if (!lstatSync(target).isFile()) return false;
    return containsPath(path.dirname(target), roots);
  } catch {
    return false;
  }
}


/** Copy a finished file into a validated destination with an fd-bound write.
 *
 * `containedSpawnPath()` returns a path STRING, so handing the caller's output
 * path to a child leaves a check-then-use window: a writer inside the allowed
 * root can swap a directory component and the child writes OUTSIDE the roots.
 * The child therefore writes into a private staging directory, and this helper
 * installs the bytes. The destination's parent is opened as a directory (the
 * final component with O_NOFOLLOW) and the bytes go to that descriptor through
 * /proc/self/fd on Linux, so a later swap of the path string cannot redirect
 * the write (F028). `roots` empty means containment is off.
 */
export function installContainedFile(src, dest, roots) {
  if (!roots || !roots.length) {
    const abs = path.resolve(dest);
    return _installAtomic(src, path.dirname(abs), path.basename(abs), abs, null);
  }
  // Resolve only the ANCESTORS of the destination: following the final
  // component turned a planted `<input>.pdf -> <input>.docx` link into a write
  // THROUGH the link, so the install truncated the manuscript and reported
  // success (F02). The name is replaced atomically below instead.
  const dir = realOrResolved(path.dirname(dest));
  const base = path.basename(dest);
  if (!base || base === '.' || base === '..' || base.includes(path.sep)) {
    throw new Error(`${dest} does not name a file in an allowed root`);
  }
  const abs = path.join(dir, base);
  if (!isInside(abs, roots)) {
    throw new Error(`${dest} is outside DOCX_MCP_ALLOWED_ROOTS`);
  }
  try {
    if (lstatSync(abs).isSymbolicLink()) {
      throw new Error(`${dest} is a symlink; refusing to write through the final `
                      + `component`);
    }
  } catch (error) {
    if (error && error.code === 'ENOENT') { /* a new destination */ }
    else throw error;
  }
  let dfd;
  try {
    dfd = openSync(dir, constants.O_RDONLY
                        | (constants.O_DIRECTORY || 0)
                        | (constants.O_NOFOLLOW || 0));
  } catch (error) {
    if (error && (error.code === 'ELOOP' || error.code === 'EMLINK')) {
      throw new Error(`${dir} is a symlink (it escapes DOCX_MCP_ALLOWED_ROOTS)`);
    }
    throw error;
  }
  try {
    if (process.platform === 'linux') {
      let opened = null;
      try { opened = realpathSync(`/proc/self/fd/${dfd}`); } catch { opened = null; }
      if (opened && !isInside(opened, roots)) {
        throw new Error(`${dir} changed while it was opened (it escapes `
                        + `DOCX_MCP_ALLOWED_ROOTS)`);
      }
    }
    return _installAtomic(src, dir, base, abs, dfd);
  } finally {
    closeSync(dfd);
  }
}

/** Copy `src` beside the destination, then rename into place.
 *
 * The destination is not opened or truncated until a complete copy exists, so
 * a missing/unreadable source (or a full disk) leaves the caller's previous
 * output intact (F04). `rename` replaces a final-component symlink itself
 * instead of following it, and the temporary name is created with O_EXCL so a
 * planted name cannot be appended to.
 */
function _installAtomic(src, dir, base, abs, dfd) {
  const viaFd = process.platform === 'linux' && dfd !== null && dfd !== undefined;
  const parent = viaFd ? `/proc/self/fd/${dfd}` : dir;
  const tmpPath = path.join(parent, `.${base}.tmp.${process.pid}.`
                              + Math.random().toString(36).slice(2, 10));
  const target = path.join(parent, base);
  // Keep the mode of the file being replaced (it may be a deliberately
  // restricted output); a new destination keeps the historical 0644.
  let mode = 0o644;
  try { mode = statSync(abs).mode & 0o777; } catch { /* new destination */ }
  let out = null;
  try {
    out = openSync(tmpPath, constants.O_WRONLY | constants.O_CREAT
                          | constants.O_EXCL | (constants.O_NOFOLLOW || 0), mode);
    _copyInto(src, out);
    closeSync(out);
    out = null;
    renameSync(tmpPath, target);
  } catch (error) {
    if (out !== null) { try { closeSync(out); } catch { /* already closed */ } }
    try { unlinkSync(tmpPath); } catch { /* never created / already gone */ }
    throw error;
  }
  return abs;
}

function _copyInto(src, out) {
  const fd = openSync(src, constants.O_RDONLY | (constants.O_NOFOLLOW || 0));
  try {
    if (!fstatSync(fd).isFile()) throw new Error(`${src} is not a regular file`);
    const buf = Buffer.allocUnsafe(1 << 20);
    for (;;) {
      let n;
      try { n = readSync(fd, buf, 0, buf.length, null); }
      catch (error) { if (error && error.code === 'EINTR') continue; throw error; }
      if (n === 0) break;
      let off = 0;
      while (off < n) {
        try { off += writeSync(out, buf, off, n - off); }
        catch (error) { if (error && error.code === 'EINTR') continue; throw error; }
      }
    }
    try { fsyncSync(out); } catch { /* best effort */ }
  } finally {
    closeSync(fd);
  }
}

/** Re-resolve an EXACT path immediately before it is handed to the child.
 *
 * The containment checks run on the request, then the comparer/converter opens
 * the path in a separate process. A path swapped for a symlink in that window
 * escaped the root. This helper re-runs the resolution on the string that is
 * about to become argv, so the child receives the REAL path that was just
 * re-validated (and a swap is refused instead of followed). `roots` empty means
 * containment is off and the lexical path is returned.
 */
export function containedSpawnPath(target, roots) {
  const abs = path.resolve(target);
  if (!roots || !roots.length) return abs;
  if (hasDanglingSymlink(abs)) {
    throw new Error(`${abs} is a dangling symlink (it escapes DOCX_MCP_ALLOWED_ROOTS)`);
  }
  const real = realOrResolved(abs);
  if (!isInside(real, roots)) {
    throw new Error(`${abs} is outside DOCX_MCP_ALLOWED_ROOTS`);
  }
  return real;
}

/** True when the two paths name the SAME filesystem object.
 *
 * The output==input refusal used to compare lower-cased path strings on every
 * platform, so on a case-sensitive filesystem `report.docx` and `Report.docx`
 * (two distinct files) were one file and a legal output was refused (F053). An
 * existing file is identified by device+inode; only a path that does not exist
 * yet (the redline OUTPUT) falls back to the naming convention, and only win32
 * folds case.
 */
export function sameFile(a, b) {
  try {
    const sa = statSync(a);
    const sb = statSync(b);
    return sa.dev === sb.dev && sa.ino === sb.ino;
  } catch {
    // At least one side does not exist yet: the fallback below decides.
  }
  if (process.platform === 'win32') {
    return String(a).toLowerCase() === String(b).toLowerCase();
  }
  return String(a) === String(b);
}

/** Copy a validated input into a PRIVATE staging directory and return that copy.
 *
 * `containedSpawnPath()` still returns a path STRING: after it is re-validated,
 * a writer inside an allowed root can replace the file with a symlink to an
 * outside file, and the child opens the string and follows it (F14). The child
 * must therefore never receive the user's path. This helper opens the validated
 * file ONCE, refuses a swapped-in symlink (O_NOFOLLOW) and a directory-component
 * swap (the opened inode is re-checked through /proc/self/fd on Linux), then
 * copies the bytes READ FROM THAT DESCRIPTOR into a private directory. The child
 * opens the private copy, so a later swap of the original path cannot change
 * what it reads.
 */
export function stageContainedInput(target, roots, stagingDir, name) {
  if (!stagingDir) {
    throw new Error('stageContainedInput requires a private staging directory');
  }
  const real = containedSpawnPath(target, roots);
  let fd;
  try {
    // O_NONBLOCK makes a FIFO open return immediately; the regular-file
    // check below then refuses it. A blocking O_RDONLY open waited forever for
    // a writer, before the caller's timeout even exists.
    fd = openSync(real, constants.O_RDONLY | (constants.O_NOFOLLOW || 0)
                       | (constants.O_NONBLOCK || 0));
  } catch (error) {
    if (error && (error.code === 'ELOOP' || error.code === 'EMLINK')) {
      throw new Error(`${target} is a symlink (it escapes `
                      + `DOCX_MCP_ALLOWED_ROOTS)`);
    }
    throw error;
  }
  try {
    if (!fstatSync(fd).isFile()) {
      throw new Error(`${target} is not a regular file`);
    }
    if (process.platform === 'linux') {
      // The final component is covered by O_NOFOLLOW; a swapped DIRECTORY
      // component is not. /proc/self/fd names the inode the descriptor holds,
      // so re-checking its real path catches the directory swap as well.
      let opened = null;
      try { opened = realpathSync(`/proc/self/fd/${fd}`); } catch { opened = null; }
      if (opened && !isInside(opened, roots)) {
        throw new Error(`${target} changed while it was opened (it escapes `
                        + `DOCX_MCP_ALLOWED_ROOTS)`);
      }
    }
    const dest = path.join(stagingDir, name);
    const out = openSync(dest,
                         constants.O_WRONLY | constants.O_CREAT | constants.O_EXCL,
                         0o600);
    try {
      const buf = Buffer.allocUnsafe(1 << 20);
      for (;;) {
        let n;
        try {
          n = readSync(fd, buf, 0, buf.length, null);
        } catch (error) {
          if (error && error.code === 'EINTR') continue;
          throw error;
        }
        if (n === 0) break;
        let off = 0;
        while (off < n) {
          try {
            off += writeSync(out, buf, off, n - off);
          } catch (error) {
            if (error && error.code === 'EINTR') continue;
            throw error;
          }
        }
      }
    } finally {
      closeSync(out);
    }
    return dest;
  } finally {
    closeSync(fd);
  }
}
