// ~/mcp-docx-converter/index.js
import { McpServer } from '@modelcontextprotocol/server';
import { serveStdio } from '@modelcontextprotocol/server/stdio';
import { accessSync, chmodSync, constants, existsSync, lstatSync, mkdirSync,
         mkdtempSync, rmSync, unlinkSync } from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import * as z from 'zod/v4';
import { allowedRoots, containedSpawnPath, containsPath, installContainedFile,
         realOrResolved, strayRemovalAllowed,
         stageContainedInput } from './containment.mjs';
import { pdfKey } from './in-flight.mjs';

import { isWsl, runFile, killAllChildren } from './run-child.mjs';

// F042: on SIGTERM/SIGINT the server kills its in-flight Word/COM tree
// before exiting, so the Python driver's timeout does not orphan
// bash -> PowerShell -> Word.
//
// Staging roots must be removed HERE, not only in the tool handler's
// `finally`: the handler calls process.exit() immediately, so a pending
// conversion's cleanup never runs and `<out>/.docx-mcp-*-*` survives with a
// full copy of the manuscript inside it (F05).
const _ACTIVE_STAGING = new Set();

function _removeStaging(root) {
  if (!root) return;
  _ACTIVE_STAGING.delete(root);
  try { chmodSync(root, 0o700); } catch { /* gone */ }
  try { rmSync(root, { recursive: true, force: true }); } catch { /* gone */ }
}

const _shutdown = () => {
  try { killAllChildren(); } catch { /* best effort */ }
  for (const root of [..._ACTIVE_STAGING]) _removeStaging(root);
  process.exit(0);
};
process.on('SIGTERM', _shutdown);
process.on('SIGINT', _shutdown);

// The converter script is NOT welded to one machine: an explicit env override
// wins, then the repo-relative copy, then a sibling copy, then PATH. A
// candidate that exists but is not executable (a fresh clone tracks
// docx2pdf.sh without the executable bit) must not shadow PATH: execFile has
// no shell to fall back on and would fail with EACCES.
function isExecutable(p) {
  try {
    accessSync(p, constants.X_OK);
    return true;
  } catch {
    return false;
  }
}

function resolveConverter() {
  const candidates = [
    process.env.DOCX2PDF_SH,
    fileURLToPath(new URL('../docx2pdf.sh', import.meta.url)),
    fileURLToPath(new URL('docx2pdf.sh', import.meta.url)),
  ].filter(Boolean);
  for (const c of candidates) {
    if (existsSync(c) && isExecutable(c)) return c;
  }
  return 'docx2pdf.sh';                 // let execFile resolve it on PATH
}

const CONVERTER = resolveConverter();
// Optional containment: DOCX_MCP_ALLOWED_ROOTS is a PATH-delimiter-separated
// list of roots the tool may read/convert. Unset = only the shape checks below.
// The roots (and every requested file, below) are REALPATH-resolved: a symlink
// inside an allowed root must not smuggle a target outside it.
const ALLOWED_ROOTS = allowedRoots(process.env.DOCX_MCP_ALLOWED_ROOTS);
// Concurrent calls for the same output PDF are serialized, so one call's
// startup cleanup can never delete another call's finished render.
const inFlight = new Map();

// The wrapper records the WINDOWS pids it started here; the timeout path reads
// them back to taskkill a Word/COM server the Unix group kill cannot reach. It
// lives beside the output so both WSL and Windows can reach it; an empty string
// means the normal process-group kill only (non-WSL, or no output yet).
function windowsPidPath(outputPath) {
  if (!outputPath || process.platform !== 'linux' || !isWsl()) return '';
  return `${outputPath}.winpids-${process.pid}-${Date.now().toString(36)}-`
       + Math.random().toString(36).slice(2);
}

// The wrapper records its private `<output>.tmp.*` directory here so the
// runner can remove it after a SIGKILL, which cannot run the shell's EXIT trap.
function tempRecordPath(outputPath) {
  if (!outputPath) return '';
  return `${outputPath}.mcptmp-${process.pid}-${Date.now().toString(36)}-`
       + Math.random().toString(36).slice(2);
}

serveStdio(() => {
  const server = new McpServer({ name: 'docx-converter', version: '1.0.0' });

  server.registerTool(
    'convert_docx_to_pdf',
    {
      description: '将 Word DOCX 文件转换为 PDF。使用 Microsoft Word (通过 WSL 的 PowerShell 互操作) 以获得最高保真度。',
      inputSchema: z.object({
        docxPath: z.string().describe('要转换的 DOCX 文件的绝对路径 (WSL 路径, 例如 /mnt/c/Users/...)'),
      }),
    },
    async ({ docxPath }) => {
      if (!path.isAbsolute(docxPath) || path.extname(docxPath).toLowerCase() !== '.docx') {
        return {
          content: [{ type: 'text', text: `refused: docxPath must be an existing absolute .docx `
                                          + `file: ${docxPath}` }],
          isError: true,
        };
      }
      const abs = path.resolve(docxPath);
      // The existence check is made on the RESOLVED path -- the one the
      // converter opens. `existsSync` on the raw string follows symlinks and
      // `..` through the KERNEL, so a path can name an existing file there and
      // a different (or absent) one here, and the containment rule below would
      // then judge a file the conversion never reads.
      if (!existsSync(abs)) {
        return {
          content: [{ type: 'text', text: `refused: docxPath must be an existing absolute .docx `
                                          + `file: ${abs}` }],
          isError: true,
        };
      }
      if (!containsPath(abs, ALLOWED_ROOTS)) {
        return {
          content: [{ type: 'text', text: `refused: ${abs} is outside `
                                          + `DOCX_MCP_ALLOWED_ROOTS` }],
          isError: true,
        };
      }
      // The containment check above judged a path the converter has not opened
      // yet. Re-resolving that path is not enough: the result is still a
      // STRING, and a writer inside the root can swap it for an outside symlink
      // between the check and the child's open (F14). When containment is on,
      // the validated input is copied into a private staging directory and the
      // child receives THAT copy; the PDF destination is the caller-visible
      // path beside the REAL input, passed explicitly because the staged input
      // is not the path docx2pdf.sh would derive it from.
      let spawnPath = abs;
      // The converter (and docx2pdf.sh) writes the PDF beside the REAL target
      // of a symlinked input. Derive the destination from that real path in
      // the non-containment branch too so containment-on/off and the script
      // agree (F56/F73).
      const realInput = realOrResolved(abs);
      if (!/\.docx$/i.test(realInput)) {
        return {
          content: [{ type: 'text', text: `refused: the input resolves to a non-.docx `
                                          + `file: ${realInput}` }],
          isError: true,
        };
      }
      let finalPdf = realInput.replace(/\.docx$/i, '.pdf');
      let stagedPdf = '';
      let stagingDir = '';
      let stagingRoot = '';
      if (ALLOWED_ROOTS.length) {
        try {
          const real = containedSpawnPath(abs, ALLOWED_ROOTS);
          // The converter opens the RESOLVED path; if it is a symlink that
          // resolves to an existing `.pdf`, the docx->pdf derivation leaves it
          // unchanged and Word would overwrite that PDF (F023).
          if (!/\.docx$/i.test(real)) {
            throw new Error(`the input resolves to a non-.docx file: ${real}`);
          }
          finalPdf = real.replace(/\.docx$/i, '.pdf');
          if (finalPdf.toLowerCase() === real.toLowerCase()) {
            throw new Error(`the derived PDF would overwrite the input: ${real}`);
          }
          // The DERIVED PDF is a write, and it must be contained too: checking
          // only the input let an allowed root that was really a file smuggle
          // the output outside it (F148).
          if (!containsPath(finalPdf, ALLOWED_ROOTS)) {
            return {
              content: [{ type: 'text', text: `refused: the derived PDF is outside `
                                              + `DOCX_MCP_ALLOWED_ROOTS` }],
              isError: true,
            };
          }
          // The stage must be readable by the WINDOWS child. Its directory is
          // the validated PDF's directory: Word writes the PDF there, so that
          // path mapping is known to work (os.tmpdir() is not necessarily
          // shared with Windows on WSL).
          stagingRoot = mkdtempSync(path.join(path.dirname(finalPdf),
                                               '.docx-mcp-convert-'));
          _ACTIVE_STAGING.add(stagingRoot);
          // The child never receives the caller's PDF path: it writes a private
          // file inside the stage, and installContainedFile() copies the bytes
          // to the validated destination through an fd-bound write (F028). The
          // private root is read-only so the stage cannot be renamed away and
          // replaced by an outside symlink under the output path.
          stagingDir = path.join(stagingRoot, 'out');
          mkdirSync(stagingDir, { mode: 0o700 });
          chmodSync(stagingRoot, 0o500);
          stagedPdf = path.join(stagingDir, 'output.pdf');
          // mkdtemp followed the path string: a directory component swapped
          // after containedSpawnPath() would create the private stage (and the
          // copied manuscript) outside the roots. Verify where it really is
          // before the child reads the copy and writes the PDF (F046).
          if (!containsPath(stagingDir, ALLOWED_ROOTS)) {
            throw new Error(`the private staging directory ${stagingDir} is outside `
                            + `DOCX_MCP_ALLOWED_ROOTS`);
          }
          spawnPath = stageContainedInput(real, ALLOWED_ROOTS, stagingDir,
                                          'input.docx');
        } catch (error) {
          _removeStaging(stagingRoot);
          return {
            content: [{ type: 'text', text: `refused: ${error.message}` }],
            isError: true,
          };
        }
        if (!existsSync(spawnPath)) {
          // Mirror the compare server's refusal: `stagingDir` is inside the
          // 0500 `stagingRoot`, so removing only the inner directory leaves
          // the private stage behind (the outer finally does not run on this
          // early return). Restore write permission and remove the whole root.
          _removeStaging(stagingRoot);
          return {
            content: [{ type: 'text', text: `refused: docxPath must be an existing absolute `
                                            + `.docx file: ${spawnPath}` }],
            isError: true,
          };
        }
      }
      // The destination may be case-insensitive; it is computed once.
      // Resolve the DESTINATION, not just the spelling: two input paths
      // through a symlinked directory write the same PDF and must share
      // one in-flight chain (F84).
      const key = pdfKey(finalPdf || spawnPath);
      // The server timer must fire BEFORE the caller's deadline, not after it:
      // the Python callers (and docx2pdf.sh) budget 900 s, so a smaller server
      // cap used to cut a long conversion short while its own comment still
      // described a 300 s caller that no longer exists (F043/F15). 870 s leaves
      // the caller 30 s to receive the server's own timeout report.
      const childPdf = stagedPdf || finalPdf;
      const windowsPidFile = windowsPidPath(childPdf);
      const tempRecordFile = tempRecordPath(childPdf);
      const run = () => runFile(CONVERTER,
                                  childPdf ? [spawnPath, childPdf] : [spawnPath],
                                  { timeout: 870_000, maxBuffer: 4 * 1024 * 1024,
                                    windowsPidFile, tempRecordFile,
                                    tempOutputPath: childPdf });
      const previous = inFlight.get(key) ?? Promise.resolve();
      const next = previous.catch(() => {}).then(run);
      inFlight.set(key, next);
      let keepWindowsPidFile = false;
      try {
        // 调用 docx2pdf.sh 脚本；脚本内部会处理路径转换和 PowerShell 调用。
        const { stdout, stderr } = await next;
        // The child wrote into the private stage, not the caller's path. Install
        // those bytes through an fd-bound destination write so a swapped output
        // parent cannot redirect the child outside the roots (F028).
        if (ALLOWED_ROOTS.length && stagedPdf) {
          try {
            installContainedFile(stagedPdf, finalPdf, ALLOWED_ROOTS);
          } catch (error) {
            return {
              content: [{ type: 'text', text: `refused: the PDF could not be installed `
                                              + `inside DOCX_MCP_ALLOWED_ROOTS: `
                                              + `${error.message}` }],
              isError: true,
            };
          }
        }
        // Check where the PDF really landed, remove a stray file, and refuse
        // instead of reporting a contained success (F046).
        if (ALLOWED_ROOTS.length && finalPdf && existsSync(finalPdf)
            && !containsPath(finalPdf, ALLOWED_ROOTS)) {
          // Never delete the RESOLVED target of an outside-root symlink: that
          // would remove a file we were refusing to write. Unlink the output
          // path itself, and only remove a regular file whose directory is
          // inside the roots (F022).
          try {
            if (strayRemovalAllowed(finalPdf, ALLOWED_ROOTS)
                && lstatSync(finalPdf).isSymbolicLink()) {
              unlinkSync(finalPdf);
            } else if (strayRemovalAllowed(finalPdf, ALLOWED_ROOTS)) {
              // Only a regular file whose parent still resolves inside the
              // roots may be removed (F010). Never delete a regular file that
              // now resolves outside them: a swapped directory component makes
              // a PRE-EXISTING outside file look like the child's stray write,
              // and no before-run lexical snapshot can tell the two apart
              // (F009). Leave it untouched and report the refusal.
              rmSync(finalPdf, { force: true });
            }
          } catch { /* already gone */ }
          return {
            content: [{ type: 'text', text: `refused: the PDF was written outside `
                                            + `DOCX_MCP_ALLOWED_ROOTS (its path changed during `
                                            + `the run): ${finalPdf}` }],
            isError: true,
          };
        }
        return {
          content: [{
            type: 'text',
            text: `转换成功！输出信息:\n${stdout}\n${stderr ? `错误输出:\n${stderr}` : ''}`,
          }],
        };
      } catch (error) {
        // A failed tree kill leaves powershell.exe/Word alive; keep the pid
        // file, the only record taskkill needs, and name it in the error (F82).
        keepWindowsPidFile = /tree kill incomplete/.test(String(error.message || ''));
        const pidNote = keepWindowsPidFile && windowsPidFile
          ? `\n[windows pids retained for manual taskkill: ${windowsPidFile}]`
          : '';
        return {
          content: [{
            type: 'text',
            text: `转换失败: ${error.message}\n标准输出: ${error.stdout ?? ''}\n` +
                  `标准错误: ${error.stderr ?? ''}${pidNote}`,
          }],
          isError: true,
        };
      } finally {
        if (windowsPidFile && !keepWindowsPidFile) {
          try { rmSync(windowsPidFile, { force: true }); } catch { /* gone */ }
        }
        if (tempRecordFile) {
          try { rmSync(tempRecordFile, { force: true }); } catch { /* gone */ }
        }
        // The retained pid file lives INSIDE the private stage, so removing the
        // stage would delete the only record taskkill needs (F08). Keep the
        // stage alive exactly when its pid file is retained.
        if (!(keepWindowsPidFile && windowsPidFile)) _removeStaging(stagingRoot);
        if (inFlight.get(key) === next) inFlight.delete(key);
      }
    }
  );

  return server;
});
