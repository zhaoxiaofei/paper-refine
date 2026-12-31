# -*- coding: utf-8 -*-
# Part 18/33 of the pipeline -- executed by the loader AFTER the command
# functions, in the loader's own module globals. These are pure helpers
# (no module-level side effects): the lower-numbered parts call them at
# runtime, so they may live after the CLI definitions. Split out of
# p04_utils.py (and, later, p06_postchecks.py / p07_stage_quality_journal.py)
# to keep every maintained source file under 10,000 lines.
from __future__ import annotations

import html as _html
import zlib

from agent_common import pausetime


def ensure_aux_output_root(root, dirname: str) -> Path:
    """Create `<root>/<dirname>/` and refuse a symlinked/escaping root.

    The redline, tracking and PDF manifests, READMEs and rendered artifacts are
    written under these directories. `mkdir(parents=True, exist_ok=True)`
    succeeds when the path is a symlink to an outside directory, so a planted
    `<root>/redlines|tracking|pdfs` link redirected the whole auxiliary tree
    outside --root while the operator saw success (the 2026-10-28 audit's F73).
    """
    root = Path(root)
    out = root / dirname
    if out.is_symlink() or not is_within(out, root):
        die(f"refusing to use {dirname}/: it is a symlink or resolves outside --root "
            f"({root}). Remove the link and re-run.")
    if out.exists() and not out.is_dir():
        die(f"refusing to use {dirname}/: {out} exists and is not a directory. Remove it "
            f"and re-run.")
    out.mkdir(parents=True, exist_ok=True)
    if out.is_symlink() or not is_within(out, root):
        die(f"refusing to use {dirname}/: it became a symlink or resolves outside --root "
            f"({root}); remove it and re-run.")
    return out


# ---------------------------------------------------------------------------
# Venue profile + M30 seed helpers moved here to keep p04_utils.py under
# the repository's 10,000-line cap; the loader shares one namespace.
# ---------------------------------------------------------------------------

def _style_limit_int(value):
    """A positive int style limit, or None for an invalid entry (F181).

    `int(3.9)` truncates to 3 and `int(True)` is 1, so the old blind conversion
    silently enforced a STRICTER bar than the profile recorded while the
    docstring promised the invalid entry was dropped. Accept only a real
    positive int -- the rule `normalize_venue_profile` applies to a profile's
    `style_limits` block (a bool is not an int here).
    """
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value > 0 else None


def _venue_style_limits(ctx: Ctx) -> dict:
    """The venue profile's `style_limits` block, validated and copied.

    `{}` when the profile states none. The shape is
    `{"sentence_words": {kind: positive int},
      "paragraph_words": positive int}`; an invalid entry is dropped rather than
    letting a malformed profile crash every scan, and an absent family stays
    absent (the formatter records it as a policy gap).
    """
    prof = venue_profile_of(ctx, required=False)
    data = getattr(prof, "data", {}) or {}
    block = data.get("style_limits")
    if not isinstance(block, dict):
        return {}
    out = {}
    bars = block.get("sentence_words")
    if isinstance(bars, dict):
        clean = {}
        for kind, value in bars.items():
            n = _style_limit_int(value)
            if n is None:
                continue
            clean[str(kind)] = n
        if clean:
            out["sentence_words"] = clean
    cap = _style_limit_int(block.get("paragraph_words"))
    if cap is not None:
        out["paragraph_words"] = cap
    return out


def m30_seed_disposition(row) -> str:
    """The disposition the M30 seed already carries for one written value.

    A written number the shipped tables do not prove and the scan could pair
    with NO candidate producer is a recorded `unable` (the hierarchy has no
    producer in this corpus), not an agent task. Pre-filling those rows is what
    keeps a 165-row seed from being skipped wholesale: the agent disposes the
    handful of rows that actually have a producer.
    """
    producer = str((row or {}).get("candidate producer") or "").strip()
    if producer.startswith("(truncated"):
        return ("unable — the M30 seed reached its row cap; the omitted rows were not "
                "compared (this is a coverage gap, not a source-hierarchy conflict)")
    if not producer or producer.startswith("(no shipped table column"):
        return ("unable — no shipped producer in the corpus (M30 structural "
                "row; not a source-hierarchy conflict)")
    return ""


def _m30_prefilled_disposition(row) -> bool:
    """Is this disposition exactly the seed's own pre-filled `unable` record?

    The seed writes one identical `unable — no shipped producer ...` sentence
    for every no-producer row (and one for a truncated seed). Those rows are the
    scan's RECORD, not the agent's answer, so the shared boilerplate detector
    must not count them as repeated agent dispositions (F01). Identity, not a
    substring: a row the agent rewrote is never exempt.
    """
    disposition = str((row or {}).get("disposition") or "").strip()
    return bool(disposition) and disposition == str(m30_seed_disposition(row) or "").strip()


def _m30_ledger_state(path) -> dict:
    """{block_problems, actionable, empty, readable, rows, bad_dispositions}.

    Lives beside `m30_hierarchy_problems` (which reads it) and
    `m30_seed_disposition` (which defines the pre-fill exemption). The loader
    executes every part into the same globals, so `parse_markdown_blocks`,
    `disposition_artifact_problems`, `_m30_row_key` and
    `_M30_DISPOSITION_OK_RE` (part 7) are in scope at call time.
    """
    block_problems = []
    actionable = empty = truncated = 0
    rows, bad_dispositions = [], []
    text = read_text_bounded(path)
    blocks = parse_markdown_blocks(path) if text is not None else []
    # A zero-byte ledger, an unreadable one, or prose without ONE table is not
    # "nothing to report": it is missing evidence (`readable` carries that to
    # the caller; F02).
    readable = bool(text is not None and blocks)
    for block in blocks:
        if not block["rows"]:
            continue
        # The seed's own pre-filled `unable` rows are the scan's record, not
        # agent dispositions: including them made a pristine seed FAIL for
        # repeating the sentence the seed itself wrote (F01). Filter rows and
        # the aligned widths together so a short row is still reported.
        _prefilled = [_m30_prefilled_disposition(r) for r in block["rows"]]
        _rows = [r for r, pre in zip(block["rows"], _prefilled) if not pre]
        _widths = ([w for w, pre in zip(block.get("widths") or (), _prefilled)
                    if not pre] if block.get("widths") else None)
        block_problems += disposition_artifact_problems(
            _rows, _widths, len(block["header"]))
        for row in block["rows"]:
            producer = str(row.get("candidate producer") or "").strip()
            no_producer = producer.startswith("(no shipped table column")
            is_truncated = producer.startswith("(truncated")
            # A row the scan already recorded as "no shipped producer" or as a
            # truncated-inventory coverage gap is not an agent task; only rows
            # with a real candidate need a disposition.
            is_actionable = bool(producer and not no_producer and not is_truncated)
            if producer and not no_producer:
                rows.append(_m30_row_key(row))
            if is_actionable:
                actionable += 1
            if is_truncated:
                truncated += 1
            disposition = str(row.get("disposition") or "").strip()
            if not disposition:
                if is_actionable:
                    empty += 1
                continue
            # The renderer's EMPTY-TABLE note (`| - | — ... | <empty note> |`)
            # is not a seeded instance with a disposition to check.
            if str(row.get("#") or "").strip() in ("-", "\u2014"):
                continue
            if is_truncated:
                # A truncated coverage-gap row must stay an unable coverage gap;
                # an agent's OK disposition cannot close a recorded coverage loss.
                if not re.match(r"(?i)^unable\s*(?:--|\u2014|\u2013)\s*\S",
                                disposition):
                    bad_dispositions.append(disposition)
                continue
            # The documented shape is checked on EVERY non-empty disposition in
            # EVERY seeded block -- Tables B and C (and a pre-filled-Table-A row
            # the agent rewrote) are seeded rows too (F11). The seed's untouched
            # pre-fill is the only exemption (F01).
            if not _m30_prefilled_disposition(row) \
                    and not _M30_DISPOSITION_OK_RE.match(disposition):
                bad_dispositions.append(disposition)
    return {"block_problems": block_problems, "actionable": actionable,
            "empty": empty, "truncated": truncated, "readable": readable,
            "rows": rows, "bad_dispositions": bad_dispositions}


MAX_TOOL_OUTPUT_BYTES = 16 * 1024 * 1024
# The last bytes of each agent stream, kept separately from the head above and
# used ONLY for failure classification. A provider error, a guard sentence and
# the CLI's dying words are at the END of the transcript; classifying the head
# made the diagnosis depend on where in a >16 MiB transcript a phrase landed.
EVIDENCE_TAIL_BYTES = 512 * 1024


class ToolOutputOverBudget(Exception):
    """A child process printed more than MAX_TOOL_OUTPUT_BYTES on one stream."""


def _tool_popen_kwargs() -> dict:
    """Run a tool in its OWN process group so a timeout can kill its helpers.

    On POSIX that is `start_new_session`; on Windows the parameter is ignored,
    and the group is created with CREATE_NEW_PROCESS_GROUP so `taskkill /T` can
    reach the children. The siblings (_render_popen_kwargs in p23 and
    _redline_popen_kwargs in p13) already branch this way.
    """
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    return {"start_new_session": True}


def _kill_process_group(proc):
    """Kill a tool's whole process group, not just the direct child.

    A tool may spawn a helper (a verifier, a converter's worker) that inherits
    the child's process group. `proc.kill()` left those grandchildren running
    after the orchestrator had timed out and moved on (the 2026-10-30 F51).

    `os.killpg` is POSIX-only: on Windows the attribute does not exist. The
    old `except OSError` caught AttributeError too but then fell back to
    `proc.kill()`, which leaves latexmk/bibtex or a verifier's grandchildren
    running. Use the Windows tree-kill the sibling modules already use.
    """
    if os.name == "nt":
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=30)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (AttributeError, OSError):
            pass
    try:
        proc.kill()
    except OSError:
        pass


def run_bounded(argv, timeout, cwd=None, env=None):
    """Run a child with stdout/stderr bounded in size AND lifetime.

    `subprocess.run(..., stdout=PIPE)` accumulates every byte a verbose or
    malicious tool prints; the timeout does not bound memory (the 2026-10-28
    audit's F61). Two further escapes are closed here:

    * the child gets its OWN session, and a timeout kills the process GROUP,
      so a grandchild spawning `sleep` does not survive the timeout (F51);
    * stdout/stderr are drained through capped reader threads. The old code
      wrote into an unbounded TemporaryFile and checked its size only after
      `proc.wait()`, so a hostile/verbose child could fill the disk for the
      whole timeout (F52). The reader keeps at most MAX_TOOL_OUTPUT_BYTES+1
      bytes, kills the group the moment the cap is crossed, and continues to
      drain (without storing) so the child cannot block on a full pipe.

    The returned bytes are the first MAX_TOOL_OUTPUT_BYTES of each stream; an
    over-budget stream raises `ToolOutputOverBudget` instead.
    """
    cap = MAX_TOOL_OUTPUT_BYTES
    with tempfile.TemporaryFile(buffering=0) as out_f, \
            tempfile.TemporaryFile(buffering=0) as err_f:
        proc = subprocess.Popen(
            [str(a) for a in argv], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            **_tool_popen_kwargs())
        over_budget = threading.Event()

        def _pump(pipe, sink):
            total = 0
            try:
                while True:
                    # Read the raw descriptor: `BufferedReader.read` holds the
                    # buffer lock, and a grandchild that keeps the pipe open
                    # then made the main thread's `pipe.close()` wait on it
                    # forever after the timeout.
                    chunk = os.read(pipe.fileno(), 65536)
                    if not chunk:
                        break
                    before = total
                    total += len(chunk)
                    if total <= cap:
                        sink.write(chunk)
                    else:
                        # Crossed the cap: keep at most cap+1 bytes (so the
                        # error reports a real size), record the overrun, kill
                        # the whole group, and keep draining without storing.
                        keep = cap + 1 - before
                        if keep > 0:
                            sink.write(chunk[:keep])
                        over_budget.set()
                        _kill_process_group(proc)
            except (OSError, ValueError):
                pass
            finally:
                try:
                    pipe.close()
                except OSError:
                    pass

        readers = [threading.Thread(target=_pump, args=(proc.stdout, out_f), daemon=True),
                   threading.Thread(target=_pump, args=(proc.stderr, err_f), daemon=True)]
        for t in readers:
            t.start()
        timed_out = False
        try:
            pausetime.wait(proc, timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_process_group(proc)
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                pass
        except BaseException:
            # Ctrl-C (KeyboardInterrupt) and every other non-timeout exception
            # out of wait() used to abandon the child: it leads its OWN
            # session, so the tool and its grandchildren kept running after the
            # orchestrator stopped (F129). Kill the whole group, reap it, and
            # let the exception propagate.
            _kill_process_group(proc)
            try:
                proc.wait(timeout=5)
            except (subprocess.TimeoutExpired, OSError):
                pass
            raise
        for t in readers:
            t.join(timeout=10)
        # A grandchild that escaped the group can keep a pipe open; closing our
        # end forces the reader to EOF instead of leaving it blocked forever.
        for t, pipe in zip(readers, (proc.stdout, proc.stderr)):
            if t.is_alive():
                # Never close a pipe a live reader still owns: its close waits
                # on the reader's lock (the hang). The pipe is left to the
                # daemon reader, which exits at EOF or with the process.
                t.join(timeout=2)
                continue
            try:
                pipe.close()
            except OSError:
                pass
        out_f.seek(0, os.SEEK_END)
        out_size = out_f.tell()
        err_f.seek(0, os.SEEK_END)
        err_size = err_f.tell()
        if over_budget.is_set() or out_size > cap or err_size > cap:
            raise ToolOutputOverBudget(
                f"tool output over {cap} bytes "
                f"(stdout={out_size}, stderr={err_size})")
        out_f.seek(0)
        err_f.seek(0)
        out = out_f.read(cap + 1)
        err = err_f.read(cap + 1)
    if timed_out:
        raise subprocess.TimeoutExpired(str(argv[0]), timeout)
    return proc.returncode, out, err


def safe_mkdir(path) -> Path:
    """Create a pipeline-owned OUTPUT directory without following a link.

    A sandbox is reused across attempts, so a previous attempt can leave
    `sb/revised` (or `sb/guided_review`) as a symlink to an outside directory.
    `mkdir(exist_ok=True)` follows it and the stage's candidate is written
    outside `--root`. Refuse any symlinked component, and a symlink at the
    target itself, BEFORE creating or using the directory (F061).
    """
    path = Path(path)
    try:
        _refuse_symlinked_parent(path / "_")
    except OSError as e:
        die(f"refusing to create output directory {path}: {e}. An output "
            f"directory must be a real directory inside the run sandbox, never a "
            f"link to an outside path")
    if path.is_symlink():
        die(f"refusing to create output directory {path}: it is a symlink (an output "
            f"directory must be a real directory inside the run sandbox)")
    if path.exists() and not path.is_dir():
        die(f"refusing to create output directory {path}: it exists and is not a directory")
    path.mkdir(parents=True, exist_ok=True)
    return path


# A spreadsheet treats a cell beginning with one of these as a FORMULA. The
# reports carry agent-written evidence/check text verbatim, so an untrusted row
# could execute a formula when the operator opens the CSV (F087).
_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@")


def _csv_safe_cell(value):
    """Neutralise a spreadsheet formula in one CSV cell.

    Only STRINGS are touched: a numeric `-12` is a number, not a formula, and
    prefixing it would turn a real value into text. A string that starts with a
    formula character gets the conventional leading apostrophe.

    A file NAME Python decoded with surrogateescape (an agent created an
    invalid-UTF-8 name) cannot be encoded to UTF-8 at all: one such cell made
    the whole CSV write raise UnicodeEncodeError, while write_json_atomic and
    _seed_write already escape the same surrogate reversibly (F04). Escape only
    the surrogate code points so ordinary non-ASCII text keeps its bytes.
    """
    if isinstance(value, str):
        if any("\ud800" <= ch <= "\udfff" for ch in value):
            value = "".join(
                ("\\u%04x" % ord(ch)) if "\ud800" <= ch <= "\udfff" else ch
                for ch in value)
        if value[:1] in _CSV_FORMULA_PREFIXES:
            return "'" + value
    return value


TEX_VERBATIM_ENVS = ("verbatim", "lstlisting", "minted", "Verbatim")


def _blank_tex_verbatim(text: str) -> str:
    """`text` with verbatim/listing bodies blanked (newlines kept).

    A code listing is not manuscript prose. count_words.py has always blanked
    these environments; the pipeline's `_tex_length_scan` stripped only their
    command tokens, so the listing's words were charged to the main-text cap
    while the stage script the author is told to run excluded them (the
    2026-10-28 audit's F07). The line count is preserved so caption spans and
    `abstract_end` keep pointing at the same source lines.
    """
    # ONE shared LaTeX source parser for every TeX surface (F05): comments,
    # inline \verb/\lstinline, verbatim/listing/comment environments and
    # \endinput behave identically to the review skill's extractors. Line
    # count is preserved so caption spans and abstract_end stay aligned.
    return _word_rules.latex_source_text(text or "")


def _tex_float_env_after(line: str, state):
    """The figure/table float environment state after one source line."""
    for tok in re.finditer(r"\\(begin|end)\{(table\*?|figure\*?)\}", line or ""):
        kind = "table" if tok.group(2).startswith("table") else "figure"
        if tok.group(1) == "begin":
            state = kind
        elif state == kind:
            state = None
    return state


def _tex_include_path(base: Path, arg: str):
    """The .tex file an \\input/\\include/\\subfile argument names, or None."""
    arg = str(arg or "").strip().strip('"')
    if not arg:
        return None
    cand = Path(arg)
    if cand.suffix.lower() not in (".tex", ".ltx"):
        cand = Path(str(cand) + ".tex")
    path = cand if cand.is_absolute() else (base / cand)
    try:
        resolved = path.resolve()
        resolved.relative_to(base.resolve())
    except (OSError, ValueError, RuntimeError):
        # Path.resolve() raises RuntimeError for a symlink loop; an
        # unresolvable include must not abort the whole TeX scan (F261).
        return None                     # a path outside the manuscript directory
    return resolved if resolved.is_file() else None


# An include DAG may legitimately repeat a child, so the expansion is not a
# tree walk: a diamond doubles at every level. Cap the work rather than let a
# 25-line manuscript-shaped file expand to tens of megabytes. An include left
# unexpanded is reported by the caller as an unresolved include (a named gap).
TEX_MAX_EXPANDED_CHARS = 8 * 1024 * 1024
TEX_MAX_INCLUDE_EXPANSIONS = 2000
TEX_MAX_INCLUDE_DEPTH = 32


def _tex_expand_includes(text: str, base: Path, seen=None, source: Path = None,
                         _stack=None, _budget=None):
    """Inline \\input/\\include/\\subfile children so a multi-file paper counts.

    The scan iterated each .tex file independently: the master's
    `\\input{intro}` was stripped as scaffolding, so the master had no body,
    while `intro.tex` had no Abstract/Introduction heading and was skipped. A
    multi-file manuscript was reported as 0 body words (F36). Every occurrence
    of an include expands (the reader sees that text twice); a true cycle is
    broken by the ancestry set; comments are stripped first; an unresolved
    include is named as a gap by the caller.

    `source` is the file `text` was read from. It is seeded into `seen`: an
    a -> b -> a cycle returns to the ROOT, which is not a child and so was
    expanded a second time before the include was suppressed (the 2026-10-28
    audit's F02). `_stack` carries the text of every frame being expanded, so
    even a direct caller that does not know the root's path still stops a cycle
    when the same source text is re-entered.
    """
    # A COPY: siblings on one frame are not ancestors of each other, so the
    # second `\input{body}` must expand again; `child` is discarded after the
    # recursive call (F03).
    seen = set() if seen is None else set(seen)
    if source is not None:
        try:
            seen.add(Path(source).resolve())
        except (OSError, RuntimeError):
            pass
    stack = [] if _stack is None else _stack
    body = _word_rules.latex_source_text(text or "")
    budget = _budget if _budget is not None else {
        "chars": len(body), "expansions": 0}
    if len(stack) >= TEX_MAX_INCLUDE_DEPTH:
        # Too deep: leave this frame's includes as markup. The caller records
        # each one as an unresolved include instead of expanding forever.
        return body
    stack.append(body)

    def repl(match):
        if (budget["expansions"] >= TEX_MAX_INCLUDE_EXPANSIONS
                or budget["chars"] >= TEX_MAX_EXPANDED_CHARS):
            return match.group(0)       # over budget: leave a named gap
        child = _tex_include_path(base, match.group(1))
        if child is None or child in seen:
            return match.group(0)
        seen.add(child)
        # Read AT MOST the remaining budget (+1 to detect an overrun). Reading
        # the child whole and charging its length afterwards allocated a
        # multi-gigabyte \input before the budget check (F171).
        remaining = max(0, TEX_MAX_EXPANDED_CHARS - int(budget["chars"]))
        try:
            with child.open("r", encoding="utf-8", errors="replace") as handle:
                child_text = handle.read(remaining + 1)
        except OSError:
            return match.group(0)
        if len(child_text) > remaining:
            # The include alone exceeds the budget: leave it as a named gap and
            # stop expanding any later include.
            budget["chars"] = TEX_MAX_EXPANDED_CHARS
            return match.group(0)
        if child_text in stack:
            return match.group(0)       # the same source text is already open
        budget["expansions"] += 1
        budget["chars"] += len(child_text)
        try:
            return _tex_expand_includes(child_text, base, seen, source=child,
                                        _stack=stack, _budget=budget)
        finally:
            seen.discard(child)

    try:
        return TEX_INCLUDE_RE.sub(repl, body)
    finally:
        stack.pop()



def _tex_expand_caption_macros(text: str) -> str:
    r"""Blank simple macro definitions and expand caption-bearing invocations.

    A caption inside `\newcommand{\page}[1]{\captionof{figure}{#1}}` or
    `\def\page#1{\captionof{figure}{#1}}` is not a caption site; the
    invocation `\page{Panel}` is. Only simple one-definition
    `\newcommand`/`\renewcommand`/`\providecommand` and TeX
    `\def`/`\gdef`/`\edef`/`\xdef` forms with braced arguments are expanded
    (bounded, no recursion loops).
    """
    src = str(text or "")
    macros = {}
    spans = []

    def _read_group(s, pos):
        # s[pos] must be '{'; returns (content, end_pos_after_brace) or None
        if pos >= len(s) or s[pos] != "{":
            return None
        depth, i = 1, pos + 1
        while i < len(s):
            ch = s[i]
            if ch == "\\":
                i += 2
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return s[pos + 1:i], i + 1
            i += 1
        return None

    def _next_brace(s, pos):
        while pos < len(s):
            ch = s[pos]
            if ch == "\\":
                pos += 2
                continue
            if ch == "{":
                return pos
            pos += 1
        return None

    pat = re.compile(
        r"\\(?:newcommand|renewcommand|providecommand)\*?\s*"
        r"(?:\{\s*\\([A-Za-z@]+)\s*\}|\\([A-Za-z@]+))\s*"
        r"(?:(\[\s*(\d+)\s*\]))?\s*")
    def_pat = re.compile(
        r"\\(?:(?:long|protected|outer)\s+)*(?:g|e|x)?def\s*"
        r"\\([A-Za-z@]+)\s*")
    pos = 0
    while True:
        mc = pat.search(src, pos)
        md = def_pat.search(src, pos)
        if mc is None and md is None:
            break
        if md is not None and (mc is None or md.start() < mc.start()):
            m = md
            name = m.group(1)
            body_start = _next_brace(src, m.end())
            if body_start is None:
                pos = m.end()
                continue
            params = src[m.end():body_start].strip()
            body_info = _read_group(src, body_start)
            if body_info is None:
                pos = m.end()
                continue
            body, end = body_info
            spans.append((m.start(), end))
            if re.fullmatch(r"(?:#\d\s*)*", params) \
                    and re.search(r"\\caption(?:of)?\b", body):
                nargs = max((int(d) for d in re.findall(r"#(\d)", params)),
                            default=0)
                macros[name] = (nargs, body)
            pos = end
            continue
        m = mc
        name = m.group(1) or m.group(2)
        nargs = int(m.group(4) or 0)
        body_info = _read_group(src, m.end())
        if body_info is None:
            pos = m.end()
            continue
        body, end = body_info
        spans.append((m.start(), end))
        if re.search(r"\\caption(?:of)?\b", body):
            macros[name] = (nargs, body)
        pos = end
    if not macros:
        # Still remove the definition bodies from the caption scan.
        if spans:
            chars = list(src)
            for a, b in spans:
                for i in range(a, b):
                    if chars[i] not in "\r\n":
                        chars[i] = " "
            return "".join(chars)
        return src
    # Remove definition spans, then expand simple invocation sites in place.
    chars = list(src)
    for a, b in spans:
        for i in range(a, b):
            if chars[i] not in "\r\n":
                chars[i] = " "
    out = "".join(chars)
    for _round in range(4):
        changed = False
        for name, (nargs, body) in sorted(macros.items(), key=lambda kv: -len(kv[0])):
            inv_re = re.compile(r"\\" + re.escape(name) + r"(?![A-Za-z@])")
            pieces, last = [], 0
            for m in inv_re.finditer(out):
                p = m.end()
                args = []
                ok = True
                for _ in range(nargs):
                    while p < len(out) and out[p].isspace():
                        p += 1
                    grp = _read_group(out, p)
                    if grp is None:
                        ok = False
                        break
                    args.append(grp[0])
                    p = grp[1]
                if not ok:
                    continue
                repl = body
                for idx, arg in enumerate(args, 1):
                    repl = repl.replace(f"#{idx}", arg)
                if nargs == 0:
                    repl = body
                pieces.append(out[last:m.start()])
                pieces.append(repl)
                last = p
                changed = True
            if last:
                pieces.append(out[last:])
                out = "".join(pieces)
        if not changed:
            break
    return out


def _tex_caption_units(text: str) -> list:
    """(float kind, caption text) for \\caption / \\captionof, in file order.

    The kind is `figure`/`table` so M18's figure-legend inventory does not file
    a table caption as a figure legend (F09). `\\captionof{table}{...}` states
    the kind itself; a bare `\\caption` takes the enclosing float environment.
    """
    out = []
    # A commented-out `% \caption{...}` is not a caption: M19 strips comments
    # from the length scan, so the caption inventory must use the same text.
    text = _blank_tex_verbatim(text or "")
    text = _tex_expand_caption_macros(text)
    # \*? -- \caption*{...} is the unnumbered form of the same caption.
    # The type argument exists ONLY on \captionof: treating it as optional on
    # \caption let `\caption{Alpha} {gamma}` capture the trailing body brace.
    for m in re.finditer(
            r"\\(?:captionof\*?\s*\{[^{}]*\}\s*(?:\[[^\]]*\]\s*)?"
            r"|caption\*?\s*(?:\[[^\]]*\]\s*)?)\{", text):
        i, depth, j, esc = m.end() - 1, 1, m.end(), False
        while j < len(text):
            ch = text[j]
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        if depth:                      # unbalanced: never swallow the rest of the file
            continue
        kind = None
        of = re.match(r"\\captionof\*?\s*\{([^{}]*)\}", text[m.start():])
        if of:
            kind = of.group(1).strip().lower()
        else:
            kind = _tex_float_env_after(text[:m.start()], None)
        out.append((kind or "figure", text[i + 1:j]))
    return out


def _visible_docx_part_texts(xml: str) -> list:
    """Paragraph texts of one DOCX XML part as Word RENDERS them.

    `text_of` counts a `w:vanish` run, so a hidden e-mail address looked
    present to the e-mail gate while the visibility-aware content/fact readers
    could not see it (F129). The same visible-node walk the content policy uses
    is applied here.
    """
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    mc = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        # A part that is not well-formed XML has no visible-node walk, and the
        # old tag-strip fallback returned the text of HIDDEN/deleted runs -- a
        # hidden e-mail address became visible to the gate, contrary to this
        # function's "as Word RENDERS them" contract (F182). Word cannot render
        # such a part either: report no visible text rather than raw markup.
        return []
    out = []
    for para in _docx_visible_paragraphs(root, ns, mc):
        parts = []
        for node in _docx_visible_nodes(para):
            if node.tag in (ns + "br", ns + "cr", ns + "tab"):
                parts.append("\n")
            elif node.tag == ns + "noBreakHyphen":
                parts.append("-")
            elif node.tag == ns + "sym":
                # A `w:sym` renders as one glyph, exactly like the sibling
                # `_paragraph_pairs` reader below; dropping it fused the
                # surrounding runs into a different word (F14).
                parts.append("\ufffd")
            elif node.tag == ns + "t":
                parts.append(node.text or "")
        text = "".join(parts)
        if text.strip():
            out.append(text)
    return out


# ---------------------------------------------------------------------------
# Rendered reference-list comparison. Moved here from p07 (same shared
# namespace, called at runtime) to keep p07 under the 10,000-line cap.
# ---------------------------------------------------------------------------

_HTML_BLOCK_TAG_RE = re.compile(
    r"(?is)</?(?:address|article|aside|blockquote|br|dd|div|dl|dt|fieldset|"
    r"figcaption|figure|footer|form|h[1-6]|header|hr|li|main|nav|ol|p|pre|"
    r"section|table|tbody|td|tfoot|th|thead|tr|ul)\b[^>]*>")
_HTML_TAG_RE = re.compile(r"(?s)<[^>]+>")


def _html_text_lines(text: str) -> list:
    """Text lines of an HTML document, with block boundaries preserved.

    `.html`/`.htm` was added to the reference-entry surface list but the
    heading/entry regexes need one element per line; a rendered list written as
    `<h1>References</h1><p>[1] ...</p>` produced no entries at all, so a
    fabricated or deleted HTML reference still passed the strict gates (F38).
    Block tags become line breaks, the remaining tags are dropped, and entities
    are decoded so the entry text compares like the other prose surfaces.
    """
    text = _HTML_BLOCK_TAG_RE.sub("\n", str(text or ""))
    text = _HTML_TAG_RE.sub("", text)
    return [_html.unescape(line) for line in text.splitlines()]


_REFERENCE_HEADING_RE = re.compile(
    r"(?i)^\s*(?:#{1,6}\s*)?(?:(?:supplementary|supplemental|extended\s+data|appendix)\s+)?"
    r"(?:references?|bibliography|works\s+cited|"
    r"literature\s+cited|cited\s+literature|"
    r"references?\s+(?:and|&)\s+notes|notes\s+(?:and|&)\s+references?)\s*$|"
    r"\\begin\{thebibliography\}|"
    r"\\(?:sub)?section\*?\s*\{\s*(?:(?:supplementary|supplemental|extended\s+data|appendix)\s+)?"
    r"(?:references?|bibliography|"
    r"references?\s+(?:and|&)\s+notes)\s*\}")
# A bracketed/parenthesised label may sit directly against the author surname
# (`[1]Smith J.` is a legal, common rendered style); only a bare ordinal still
# needs the space, so `1.Methods` is prose and not an entry (F022).
_REFERENCE_ENTRY_LINE_RE = re.compile(
    r"^\s*(?:\[\d{1,4}\]\s*|\(\d{1,4}\)\s*|\d{1,4}[.)]\s+)\S")


def _reference_entries_in_lines(lines, entries: set) -> set:
    """Collect rendered reference entries from an iterable of text lines.

    Shared by the text and DOCX readers so the two surfaces cannot drift: the
    DOCX reference list used to be invisible to this scan while its entries
    were also skipped as content units (F09). `lines` may be plain strings.
    """
    in_refs = False
    for raw in lines:
        stripped = str(raw or "").strip()
        if _REFERENCE_HEADING_RE.search(stripped):
            in_refs = True
            continue
        if in_refs and (re.match(r"(?i)^(?:#{1,6}\s|\\(?:sub)?section)", stripped)
                        or (is_heading_line(stripped)
                            # A reference entry can itself be heading-shaped
                            # ("WHO 2020"); a year means ENTRY, not heading.
                            and not re.search(r"\b(?:18|19|20)\d{2}\b", stripped))):
            # A plain-text/.rst/.html/DOCX heading carries no Markdown `#` or
            # LaTeX `\section` marker, so a following Methods list item was
            # collected as a reference entry and reported as an added/removed
            # reference (F007). `is_heading_line` is the pipeline's heading
            # detector; the DOCX reader additionally prefixes a style-based
            # heading with `# ` (see _reference_entry_keys).
            in_refs = False
            continue
        if not in_refs:
            continue
        m = re.match(r"\\bibitem\s*(?:\[[^\]]*\])?\s*\{([^{}]+)\}", stripped)
        if m:
            entries.add(f"key:{m.group(1).strip().lower()}")
            continue
        if stripped and (_REFERENCE_ENTRY_LINE_RE.match(stripped)
                         or (re.search(r"\b(?:18|19|20)\d{2}\b", stripped)
                             and "," in stripped)):
            entries.add(re.sub(r"\s+", " ", stripped).lower())
    return entries


def _reference_entry_keys(package: Path) -> set:
    """Normalised reference-list ENTRIES the submitted package carries.

    Reference entries were stripped before they became content units, so a
    fabricated entry could be added (or a real one deleted) with no
    missing/added unit and no fact loss (F005). The entries are compared as
    text (a .tex `\\bibitem` by its key); a `.bib`/`.bbl` database is not a
    rendered reference-list entry and is deliberately not read here, so adding
    an uncited key to it changes nothing.
    """
    entries = set()
    package = Path(package)
    if not package.is_dir():
        return entries
    _decl, _is_submitted = declared_submission_filter(package)
    for p in _iter_tree_files(package):
        try:
            rel = p.relative_to(package).as_posix()
        except ValueError:
            continue
        if not _is_submitted(rel):
            continue
        top = rel.split("/", 1)[0].lower()
        if excluded_corpus_component(rel.lower(), CORPUS_EXCLUDE_TOP) or top in EVIDENCE_DIRNAMES or top == CODE_DIR:
            continue
        if (is_bookkeeping_name(p.name) or _is_aux_doc(p.name)
                or is_non_submitted_readme_name(p.name)
                or is_non_shippable_name(p.name)
                or is_non_manuscript_rel(rel)):
            continue
        ext = p.suffix.lower()
        # Only a RENDERED reference-list entry is a content unit. A .bib/.bbl
        # is a source database: adding an uncited key there does not insert a
        # reference into the manuscript (F31), and a corrected key is covered
        # by the citation-key gate (F02). The SAME prose surfaces the content
        # scan reads (.rst/.html included) are scanned here, and a submitted
        # DOCX is read through the shared visibility-aware paragraph reader:
        # otherwise a new/removed entry in either format is invisible (F09/F38).
        if ext in (".md", ".markdown", ".txt", ".tex", ".ltx", ".rst", ".html", ".htm"):
            text = read_text_bounded(p)
            if text:
                lines = (_html_text_lines(text) if ext in (".html", ".htm")
                         else text.splitlines())
                _reference_entries_in_lines(lines, entries)
        elif ext == ".docx":
            paras = _docx_paragraphs_with_styles(p, include_notes=True)
            if paras:
                # A Word heading carries a STYLE, not a Markdown marker; a
                # numbered/differently spelled style heading would not look
                # like a heading in its text alone. Mark it so the shared scan
                # ends the reference list on it (F007).
                _reference_entries_in_lines(
                    (("# " + line) if _style_id_is_heading(style) else line
                     for line, style in paras), entries)
    return entries


_REFERENCE_DOI_RE = re.compile(r"\b10\.\d{4,9}/[^\s,;]+", re.I)
_REFERENCE_ARXIV_RE = re.compile(r"\barxiv:\s*(\d{4}\.\d{4,5})", re.I)
_REFERENCE_YEAR_RE = re.compile(r"\b(?:18|19|20)\d{2}\b")


def _reference_entry_identity(entry: str) -> tuple:
    """Identity evidence that two rendered reference entries name the SAME work.

    Similarity alone is NOT a correction: "Smith J. ... 2020" and "Brown K. ...
    2020" pair at ratio 0.87, so a fabricated replacement was hidden from the
    added/removed reference gate (F150). Pair only when the entries share a
    DOI/arXiv id, or the same first-author token AND year. A `key:` entry (a
    .tex `\\bibitem`) is identified by the key itself: a changed key is a
    removal + insertion, never an in-place correction.
    """
    text = str(entry or "").strip().lower()
    if not text:
        return ("", None)
    if text.startswith("key:"):
        return ("key", text)
    doi = _REFERENCE_DOI_RE.search(text)
    if doi:
        return ("doi", doi.group(0).rstrip(".,;)]}"))
    arxiv = _REFERENCE_ARXIV_RE.search(text)
    if arxiv:
        return ("arxiv", arxiv.group(1))
    year = _REFERENCE_YEAR_RE.search(text)
    if year is None:
        return ("", None)
    body = re.sub(r"^\s*(?:\[\d{1,4}\]|\(\d{1,4}\)|\d{1,4}[.)])\s+", "", text)
    first = re.split(r"[\s,;]+", body, 1)[0]
    if not first:
        return ("", None)
    return ("author-year", (first, year.group(0)))


def _reference_entry_corrections(base_package: Path, candidate_package: Path) -> tuple:
    """(pairs, added, removed) for the reference lists of one package pair.

    A typo fix changes one entry's text; a removed entry is paired with a very
    similar added one (ratio >= 0.80) so an in-place correction is not reported
    as delete+add. Similarity is not sufficient on its own: the pair must also
    carry IDENTITY evidence for the same work (see
    `_reference_entry_identity`), or a fabricated replacement (Smith -> Brown)
    is accepted as a correction and never reaches the gate (F150). The pairs
    are returned because the PROSE comparison must exclude the same correction:
    it used to re-report a corrected entry as a missing+added content unit even
    though this comparator accepted it (F126).
    """
    base = _reference_entry_keys(base_package)
    cand = _reference_entry_keys(candidate_package)
    added, removed = sorted(cand - base), sorted(base - cand)
    pairs = []
    for old in list(removed):
        old_id = _reference_entry_identity(old)
        if not old_id[0]:
            # No identity evidence: a similar-looking new entry must not hide
            # this removal.
            continue
        best, score = None, 0.0
        for new in added:
            if _reference_entry_identity(new) != old_id:
                continue
            ratio = difflib.SequenceMatcher(None, old, new).ratio()
            if ratio > score:
                best, score = new, ratio
        if best is not None and score >= 0.80:
            removed.remove(old)
            added.remove(best)
            pairs.append((old, best))
    return pairs, added, removed


def _reference_entry_changes(base_package: Path, candidate_package: Path) -> tuple:
    """(added, removed) reference entries, treating near-identical text as a fix."""
    _pairs, added, removed = _reference_entry_corrections(
        base_package, candidate_package)
    return added, removed


# ---------------------------------------------------------------------------
# Bounded readers and the DOCX part reader (moved from p04_utils.py to keep
# that part under the repository's 10,000-line cap; the loader executes every
# part in one module namespace, so the lower-numbered parts call these at
# runtime exactly as before).
# ---------------------------------------------------------------------------
# Agent-written JSON is untrusted input of unbounded size: a runaway agent can
# write a multi-gigabyte findings.json/scores.json, and json.loads() would either
# exhaust memory (crashing the orchestrator, which is never acceptable) or spend
# minutes on prose scanning in the lenient path. Anything above this cap is
# treated as a malformed agent deliverable, which the retry policy handles.
MAX_JSON_BYTES = 64 * 1024 * 1024


def json_file_too_big(path: Path) -> bool:
    """True when `path` is not a regular file or is larger than MAX_JSON_BYTES.

    `lstat` (not `stat`) and `S_ISREG`: a FIFO reports st_size 0, so the old
    check passed it to `open()`/`read()`, which blocks forever -- an agent could
    hang the orchestrator by replacing findings.json with a FIFO. A symlink is
    refused for the same reason (its target can be a special file).
    """
    try:
        st = path.lstat()
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode):
        return True
    return st.st_size > MAX_JSON_BYTES


# Untrusted DOCX parts: cap the DECOMPRESSED size before reading, and refuse
# an XML DTD outright. A 563-byte part with eight nested internal entities
# expanded to 65,536 characters here, and a ZIP entry's declared size was never
# checked at all (a small compressed entry can allocate gigabytes).
MAX_DOCX_PART_BYTES = 64 * 1024 * 1024
# A per-part cap does not bound the PACKAGE: many legal parts are still
# decompressed together by the readers that materialize every member.
MAX_DOCX_TOTAL_BYTES = 256 * 1024 * 1024
MAX_DOCX_ENTRIES = 4096


def _docx_xml_part(z: zipfile.ZipFile, name: str):
    """Bytes of one DOCX XML part, or None over the size/DTD budget."""
    try:
        info = z.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_DOCX_PART_BYTES:
        return None
    # `file_size` is attacker-controlled central-directory metadata, and
    # `ZipFile.read(name)` (no length) decompresses the WHOLE stream before the
    # CRC check, so a forged small size still expanded without bound (F017).
    # Read through a bounded length and reject the one byte that proves the
    # real part is over budget. A corrupt DEFLATE stream raises zlib.error
    # (and a truncated one EOFError) rather than BadZipFile: both mean the part
    # is UNREADABLE, so the caller's documented "cannot parse" result applies.
    try:
        with z.open(info) as fh:
            data = fh.read(MAX_DOCX_PART_BYTES + 1)
    except (zlib.error, EOFError, OSError, RuntimeError, NotImplementedError,
            zipfile.BadZipFile):
        return None
    if len(data) > MAX_DOCX_PART_BYTES:
        return None
    # Honour BOM-less UTF-16 the way the XML parser does; decoding it as
    # UTF-8 hides the DOCTYPE/ENTITY bytes behind interleaved NULs (F26).
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = data.decode("utf-16", "ignore")
    elif b"\x00" in data[:400]:
        _enc = "utf-16-be" if data[:1] == b"\x00" else "utf-16-le"
        text = data.decode(_enc, "ignore")
    else:
        text = data.decode("utf-8", "ignore")
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        return None
    return data


def _docx_paragraphs(path: Path, include_tables: bool = True,
                     include_notes: bool = False):
    """Paragraph texts of a .docx, or None when it cannot be parsed.

    `include_tables=False` leaves out every paragraph inside a `w:tbl`: a venue
    whose counting source excludes the CONTENTS of tables (Frontiers) must not
    charge table-cell text to the main-text cap (F08).

    A `w:br`/`w:cr` (a soft line break) and a `w:tab` render as a NEWLINE: the
    text is the text a READER sees, and a caller that compares two written
    forms (FMT-X2's correspondence block) must be able to tell a line break
    from a missing space. Dropping the break made the shipped three-line
    `* Correspondence: / Zhen Xie / zhenxie@…` read as one glued token and
    FMT-X2 reported a line that renders perfectly (the 2026-10-15b neohet
    package, re-found by the operator's audit).
    """
    pairs = _docx_paragraphs_with_styles(path, include_tables=include_tables,
                                          include_notes=include_notes)
    return None if pairs is None else [text for text, _style in pairs]


def _docx_paragraphs_with_styles(path: Path, include_tables: bool = True,
                                 include_notes: bool = False):
    """[(paragraph text, paragraph style id)] of a .docx, or None.

    The style id is the LIVE `w:pPr/w:pStyle` value ("" when the paragraph sets
    none). A Word style heading (`Heading1`, `Title`, ...) carries no Markdown
    `#` marker, so a text-only reader cannot tell it from prose: the content
    policy treated a style-based heading as a content unit and reported a
    heading edit as added/removed prose (F70). Style ids are matched by the
    codebase's existing `Heading*` convention (see `corpus_text_documents`).
    """
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    mc = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
    try:
        with zipfile.ZipFile(path) as z:
            # A per-part cap does not bound the PACKAGE: a small DOCX with
            # thousands of compressible header parts (or parts that together
            # declare hundreds of MiB) forced the whole decompression on every
            # scan. Charge the entry count and the DECLARED decompressed total
            # before reading anything (F132).
            infos = z.infolist()
            if len(infos) > MAX_DOCX_ENTRIES:
                return None
            if sum(info.file_size for info in infos) > MAX_DOCX_TOTAL_BYTES:
                return None
            data = _docx_xml_part(z, "word/document.xml")
            note_data = []
            if include_notes:
                _hf_names = [n for n in z.namelist()
                             if re.match(r"word/(?:header|footer)[A-Za-z0-9_\-]*\.xml$", n)]
                note_data = [_docx_xml_part(z, name) for name in
                             ("word/footnotes.xml", "word/endnotes.xml")]
                # F202: header/footer prose was invisible to the content and fact
                # gates; read the parts too (the visible-paragraph walker skips
                # Fallback branches). Only when the caller asked for notes:
                # materializing and parsing them for a body-only read was pure
                # decompression surface (F132).
                note_data += [_docx_xml_part(z, name) for name in _hf_names]
        if data is None:
            return None
        root = ET.fromstring(data)
        note_roots = []
        for nd in note_data:
            if nd is None:
                continue
            try:
                note_roots.append(ET.fromstring(nd))
            except ET.ParseError:
                # A malformed footnotes/endnotes/header part must make the
                # WHOLE read fail closed: silently dropping it hid a deleted
                # footnote fact from every content/fact gate (F154). The
                # caller treats None as an unscannable submitted file.
                return None
    except (OSError, KeyError, zipfile.BadZipFile, zipfile.LargeZipFile,
            ET.ParseError, RuntimeError, NotImplementedError):
        return None
    table_paras = set()
    if not include_tables:
        # Namespace-agnostic: every w:p under any w:tbl is table CONTENT.
        for tbl in root.iter(ns + "tbl"):
            for para in tbl.iter(ns + "p"):
                table_paras.add(id(para))
    out = []

    def _paragraph_pairs(container) -> list:
        pairs = []
        for para in _docx_visible_paragraphs(container, ns, mc):
            if not include_tables and id(para) in table_paras:
                continue
            parts = []
            for node in _docx_visible_nodes(para):
                if node.tag in (ns + "br", ns + "cr", ns + "tab"):
                    parts.append("\n")
                elif node.tag == ns + "noBreakHyphen":
                    # The formatter's `text_of` renders a hyphen here; dropping it
                    # fused `ten<w:noBreakHyphen/>year` into "tenyear", so the two
                    # extractors of the SAME module disagreed on the same DOCX.
                    parts.append("-")
                elif node.tag == ns + "sym":
                    parts.append("\ufffd")
                elif node.tag == ns + "t":
                    parts.append(node.text or "")
            ppr = para.find(ns + "pPr")
            style_el = ppr.find(ns + "pStyle") if ppr is not None else None
            style = (style_el.get(ns + "val") or "") if style_el is not None else ""
            pairs.append(("".join(parts), style))
        return pairs

    out = _paragraph_pairs(root)
    # Footnotes/endnotes are manuscript text a reader sees; reading only
    # word/document.xml made footnote-only facts invisible and reported a body
    # sentence moved into a footnote as a deletion (F193).
    if not include_notes:
        return out
    for note_root in note_roots:
        # A header/footer root's children ARE the visible paragraphs (w:hdr /
        # w:ftr); feeding it through the footnote record filter skipped every
        # one of them, so the F202 addition changed nothing observable.
        if note_root.tag in (ns + "hdr", ns + "ftr"):
            out.extend(_paragraph_pairs(note_root))
            continue
        for note in list(note_root):
            if note.tag not in (ns + "footnote", ns + "endnote"):
                continue
            if str(note.get(ns + "type") or "").lower() in (
                    "separator", "continuationseparator", "continuationnotice"):
                continue
            out.extend(_paragraph_pairs(note))
    return out


def _declaration_readme_from_author(root: Path, p: Path) -> bool:
    """Whether `p`'s submission declaration comes from the AUTHOR's copy.

    The package README is agent-writable, so a session could add
    `README.md` saying "only `cover*` will be submitted": the publisher then
    dropped the main manuscript from the journal submission, and the content and
    format gates skipped it too (F23). A declaration is honoured only when the
    README is byte-identical to the copy the author supplied in
    `non-revised/` (or the stage's own read-only `base/`/`self/` copy). A
    README the session created or changed does not narrow the submitted set.
    Outside a run root (a unit fixture, or the pristine corpus itself) there is
    no agent-session context, so the declaration stands.
    """
    root = Path(root)
    run_root = _enclosing_run_root(root)
    if run_root is None:
        return True
    pristine = run_root / pristine_dirname(run_root)
    for anchor_root in (pristine,):
        try:
            root.resolve().relative_to(anchor_root.resolve())
            return True                      # we ARE the author's corpus copy
        except (ValueError, OSError):
            pass
    try:
        rel = p.relative_to(root)
        digest = sha256_file(p)
    except (OSError, ValueError):
        return False
    for anchor in (pristine / rel, root.parent / "base" / rel,
                   root.parent / "self" / rel):
        try:
            if anchor.is_file() and not anchor.is_symlink() \
                    and sha256_file(anchor) == digest:
                return True
        except OSError:
            continue
    return False


class _DocumentTexts(list):
    """[(rel, [paragraph, ...], full_text)] plus the inputs that could not read.

    The list carries the scan payload; `gaps` carries one line per submitted
    document the shared reader could NOT parse. Returning the payload alone
    made "could not parse the submitted document" indistinguishable from "the
    document has no matching statement", so the package looked clean (F14).
    """

    def __init__(self, items=(), gaps=()):
        super().__init__(items)
        self.gaps = list(gaps)


def _document_read_gap_rows(docs, rule: str = "PKG-17..25", limit: int = 20) -> list:
    """The named coverage gap for documents the shared reader could not parse."""
    gaps = list(getattr(docs, "gaps", None) or ())
    if not gaps:
        return []
    return _with_table_gaps([], gaps, rule, limit)


def _with_table_gaps(rows: list, gaps: list, rule: str, limit: int) -> list:
    """Prepend the scan's named coverage gap (when any) to its rows."""
    if not gaps:
        return rows[:limit]
    gap_files = []
    for g in gaps:
        name = str(g).split(":", 1)[0].strip()
        if name and name not in gap_files:
            gap_files.append(name)
    gap = {
        "rule": rule, "severity": "low", "fix": "none", "file": "", "line": 0,
        "reference": "", "gap": True, "advisory": True,
        # A gap that names exactly one unreadable input is attributable to that
        # document, so a consumer that reports findings by `document` does not
        # lose it (F14/R04). Several unreadable inputs stay in `detail`.
        "document": gap_files[0] if len(gap_files) == 1 else None,
        # Keep the COMPLETE gap list in the machine-readable row: the detail
        # below is a short human preview, and discarding gaps[6:] hid 93 of 99
        # unexamined inputs from every report (F08).
        "gaps": [str(g) for g in gaps],
        "detail": (f"{rule} was NOT evaluated on {len(gaps)} input(s): "
                   + "; ".join(gaps[:6]) + (" ..." if len(gaps) > 6 else "")
                   + ". Examine them by hand; a defect there would not appear in this list"),
    }
    return [gap] + rows[:max(0, limit - 1)]


# =====================================================================
# `--only`: the ROUND/STAGE/SESSION selection grammar
#
# Moved here from p04_utils.py, which is capped at 10,000 lines by the
# source-layout contract. The grammar resolves a `--only`/`--runs` item into
# rounds, stage classes and session tokens; `ONLY_STAGES`, `ONLY_ALIASES` and
# `ONLY_STAGE_GROUPS` (p02) are read at CALL time, so the split is invisible.
# =====================================================================

# `setup --rounds` accepts up to MAX_ROUNDS (p02), so a single `--only`/
# `--runs` range must be able to name that whole supported plan (F024). The
# bound is kept: `1-999999999` must not expand into a billion-element set.
ONLY_ROUND_RANGE_CAP = MAX_ROUNDS
_ONLY_ORDINAL_MAX_DIGITS = 18


def _only_ordinal(digits, part: str, flag: str, what: str) -> int:
    """One `--only`/`--runs` ordinal, bounded before int().

    A 5000-digit round/session argument belongs to a CLI parser: it must be the
    documented exit-2 usage error, not `ValueError` from int()'s conversion
    limit.
    """
    text = str(digits)
    if len(text) > _ONLY_ORDINAL_MAX_DIGITS:
        die(f"{flag}: {part!r} names a {len(text)}-digit {what}; "
            f"that is not a usable ordinal", code=2)
    return int(text)


def parse_only_rounds(text: str, item: str, flag: str = "--only") -> set:
    """Parse the round side of an `--only` item: "2", "1-3" or "1,2,4" -> set.

    `text` is the raw (un-normalized) round side, `item` the whole item for the
    error message. Round ordinals are 1-based and are range-checked against the
    pipeline's `--rounds` later, when the config is known.
    """
    rounds = set()
    for chunk in re.split(r"[,\s]+", text.strip()):
        if not chunk:
            continue
        m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", chunk)
        if m:
            lo = _only_ordinal(m.group(1), item, flag, "round ordinal")
            hi = _only_ordinal(m.group(2), item, flag, "round ordinal")
            if lo < 1 or hi < 1:
                die(f"{flag}: round ordinals are 1-based, got {item!r}", code=2)
            if hi < lo:
                die(f"{flag}: empty round range {chunk!r} in {item!r}", code=2)
            # Refuse an implausible span HERE: `1-999999999` used to expand
            # into a billion-element set -- the process died (MemoryError, no
            # message) long before `validate` could range-check it against the
            # configured round count.
            if hi - lo + 1 > ONLY_ROUND_RANGE_CAP:
                die(f"{flag}: round range {chunk!r} in {item!r} names "
                    f"{hi - lo + 1} rounds; the plan supports at most "
                    f"{ONLY_ROUND_RANGE_CAP} rounds (rounds are 1-based)", code=2)
            rounds.update(range(lo, hi + 1))
            continue
        if not (chunk.isascii() and chunk.isdecimal()):
            die(f"{flag}: {chunk!r} in {item!r} is not a round ordinal (1, 2, ... "
                f"or a range like 1-3)", code=2)
        n = _only_ordinal(chunk, item, flag, "round ordinal")
        if n < 1:
            die(f"{flag}: round ordinals are 1-based, got {item!r}", code=2)
        rounds.add(n)
    if not rounds:
        die(f"{flag}: {item!r} names no round", code=2)
    return rounds


def parse_only_stages_for(token: str, item: str, flag: str = "--only") -> tuple:
    """Resolve one stage name/alias to the stages it names, or die.

    The result is a TUPLE because one token can name a STEP: `review` selects the
    guided review and the cold-start review together (see ONLY_STAGE_GROUPS),
    while each stage's own name selects only that stage.
    """
    name = ONLY_ALIASES.get(token, token)
    if name in ONLY_STAGE_GROUPS:
        return ONLY_STAGE_GROUPS[name]
    if name not in ONLY_STAGES:
        die(f"{flag}: unknown stage {item!r}; choose from {', '.join(ONLY_STAGES)} "
            f"(aliases: review=guided_review+cold_start_review, merge=integrate, "
            f"w=rewrite, a/a2=revise, j=judge, fb=feedback, resp=response)", code=2)
    return (name,)


def plan_stage_of(entry: dict) -> str:
    """The bare stage name of a round-plan entry.

    `round_run_plan` labels entries with their plan position ("revise 1/1",
    "integrate 2/2", "rewrite 1/2", "guided_review"); `--only` filters on the bare
    name, so map the label back to it.
    """
    return str((entry or {}).get("stage") or "").strip().lower().split(" ")[0]


class OnlySpec:
    """The parsed `run --only` selection: which ROUNDS and which STAGES run.

    Every accepted item selects something, and the items are a UNION:

        1,2          rounds 1 and 2 in full (every stage of those rounds)
        1-3          rounds 1..3 in full
        review       the review STEP of every round: the guided AND the
                     cold-start review (see ONLY_STAGE_GROUPS)
        2:review     round 2's review step only (`2.review`, `2/review` work too)
        cold_start_review
                     only that stage, in every round
        1,3:merge    round 1 in full and round 3's integrate (a bare ordinal
                     runs a whole round; `ROUND:STAGE` runs only that stage)
        all          everything (the default)

    Items on the right of a `:` are stage names (or `all`); items without a
    `:` are either a round ordinal (with optional ranges/lists) or a stage name.
    A round named by a bare ordinal runs ALL its stages; a round named only by
    `ROUND:STAGE` items runs only those stages. `parse_only_spec` rejects an
    out-of-range round only when the pipeline's round count is known -- see
    validate().
    """

    def __init__(self):
        self.rounds = set()      # rounds named by any item
        # rounds named by a BARE ordinal (`--only 1`, `--only 1-3`): a round in
        # FULL, every step of its DAG including the judge step's downstream
        # (the round decision). A round that appears in `rounds` only because a
        # session item resolved to it is NOT in here.
        self.rounds_in_full = set()
        self.pairs = {}          # round -> set of stages (empty set = all stages)
        self.stages = set()      # stages named without a round (all rounds)
        self.all_stages = False  # an `all`/`everything`/`*` item was given
        # round (or None = every round that has it) -> [session tokens], from
        # `r1_wsent1`, `wstruct1`, `integrator2`, `r2_a2`, ...: WHICH producing
        # session runs (a whitelist; see entry_selected(), which run_round_runs
        # and drive_round read).
        self.sessions = {}
        # round -> {exact RUN ID}. `agents` prints the linear chain's runs as
        # `r1_a2_audit`, `r1_a2r_repair`, `r1_a2r_verify`; those are not session
        # tokens (several arms share one stage name), so the id itself is kept
        # and `entry_selected()` matches it verbatim.
        self.run_ids = {}
        # round (or None = every round that has it) -> [judge-session selectors]
        # from `r1_judge_wsent1_j1`, `2:judge_i1_j1`, `wsent1_j1`, `judge1`: WHICH judge
        # sessions run (see judge_spec_for(), which expands them through
        # judges_enabled_spec/parse_judges_enabled).
        self.judge_selectors = {}
        # [(run id, item as typed)] for a judge RUN ID (`judge_<token>_j<k>`, the
        # id `agents` prints). The token is salted and round-free, so these are
        # resolved against the root's plan by resolve_judge_run_ids() (which needs
        # a Ctx) and then folded into judge_selectors.
        self.judge_run_ids = []
        self.raw = ""            # the item text as typed, for the run log

    def validate(self, rounds_count: int, flag: str = "--only") -> "OnlySpec":
        """Reject round ordinals the pipeline does not have."""
        R = max(1, int(rounds_count))
        unknown = sorted(r for r in self.rounds if r > R or r < 1)
        if unknown:
            die(f"{flag}: round(s) {', '.join(str(r) for r in unknown)} do not exist: this "
                f"pipeline is configured with --rounds {R} (rounds are 1-based)", code=2)
        return self

    def covers_round(self, r: int) -> bool:
        """Can this selection touch round `r` at all (the run loop's round filter)?

        The items are a UNION, so a ROUNDLESS item (a stage name, or a session
        without a round) keeps every round in play even when another item named
        only some rounds: `--only review,2:judge` is round 1's review plus round
        2's review and judge, not "round 2 only".
        """
        if self.all_stages or not self.rounds or int(r) in self.rounds:
            return True
        return bool(self.stages or self.sessions.get(None)
                    or self.run_ids.get(int(r)) or self.judge_selectors.get(None))

    def is_everything(self) -> bool:
        """True when the selection restricts nothing (so `run` behaves as a
        plain `run` and prints no `--only` notes)."""
        return bool(self.all_stages) or (not self.rounds and not self.pairs
                                         and not self.stages and not self.sessions
                                         and not self.run_ids
                                         and not self.judge_selectors
                                         and not self.judge_run_ids)

    def session_tokens_for(self, r: int) -> list:
        """The session tokens this invocation gives round `r` (roundless + its own)."""
        return list(self.sessions.get(None) or []) + list(self.sessions.get(int(r)) or [])

    def judge_spec_for(self, r: int) -> str:
        """The judge-session selector this invocation gives round `r` ("" = none).

        Roundless items (`wsent1_j1`) apply to every round; a round that has no such
        version simply expands to nothing (see parse_judges_enabled). A
        round-qualified item keeps its round in the selector (`r1_wsent1_j1`), so the
        expansion is scoped to THAT round even when the rounds have different
        `--judges` counts.
        """
        items = self.judge_selectors
        toks = [str(t) for t in (items.get(None) or [])] \
            + [f"r{int(r)}_{t}" for t in (items.get(int(r)) or [])]
        return ",".join(toks) if toks else ""

    def classes_for(self, r: int) -> set:
        """The stage CLASSES selected in full for round `r` (empty = none named).

        A judge selector counts as the judge class here: it selects the judge
        wave of the round (with a whitelist), never the producing sessions.
        """
        if self.all_stages:
            return set()
        out = set(self.stages) | set(self.pairs.get(int(r)) or ())
        if self.judge_selectors.get(None) or self.judge_selectors.get(int(r)):
            out.add("judge")
        return out

    def judge_class_named(self, r: int) -> bool:
        """Was the WHOLE judge stage named for round `r` (`judge`, `2:judge`, `all`)?

        A judge SESSION selector (`r1_judge_wsent1_j1`, `wsent1_j1`) is not the class: it
        asks for a smaller panel and must never clear one recorded earlier.
        """
        if self.all_stages:
            return True
        return "judge" in (set(self.stages) | set(self.pairs.get(int(r)) or ()))

    def judge_step_in_full(self, r: int) -> bool:
        """Was the WHOLE judge STEP asked for in round `r` (panel AND its downstream)?

        The round's DAG has steps, and the judge step's downstream is the round
        DECISION (select the champion, pin it) and, through that pin, the next
        round. `--only` runs the steps the operator asked for and stops there:

          * `all`, a bare round in full (`--only 1`, `1:all`) and the judge stage
            class (`judge`, `2:judge`) select the whole step -- its panel is the
            CONFIGURED panel (`round_judges` per version) and the decision may run
            once that panel is complete;
          * a judge SESSION selector (`r1_judge_wsent1_j1`, `judge1`, `wsent1_j1`, a
            version without an index) runs exactly those sessions and NOTHING
            downstream: no winner is selected, nothing is pinned and the next
            round is not entered, even if the sessions it ran happen to complete
            the panel. A later `--only judge` (or a plain `run`) finishes the
            panel and decides.
        """
        if self.all_stages:
            return True
        if "judge" in (set(self.stages) | set(self.pairs.get(int(r)) or ())):
            return True
        if int(r) in self.rounds_in_full:
            return True
        # `2:all` names every stage of round 2 without listing a stage
        return int(r) in self.pairs and not self.pairs[int(r)]

    @staticmethod
    def _token_stage(tok: str) -> str:
        """The stage a session token belongs to (`wsent1` -> rewrite, `a2` -> revise...)."""
        # Both CLI spellings name the same stage; the plan's own label is the
        # underscore form.
        vid = str(tok).replace("-", "_")
        if vid in ("guided_review", "guided_review_b", "review", "review_b"):
            return "guided_review"
        # Exact stage names win over the single-letter prefixes below: "audit"
        # must not be read as "a" (revise), and the journal chain's stages are
        # their own classes.
        if vid == "cold_start_review":
            return "cold_start_review"
        if vid == "audit":
            # The pre-rename spelling selects the renamed stage.
            return "review_finding_filtering"
        if vid in ("review_finding_filtering", "review_audit",
                   "champion_audit", "champion_repair", "post_repair_judge",
                   "feedback", "concerns", "concern_audit",
                   "concern_repair", "response_draft", "response",
                   "response_audit", "response_repair"):
            return vid
        if vid == "conform":
            return "conform"
        if vid.startswith("w"):
            return "rewrite"
        if vid.startswith("a"):
            return "revise"
        if vid.startswith("i"):
            return "integrate"
        return "guided_review"

    def stage_selected(self, r: int, stage: str) -> bool:
        """Is `stage` selected in round `r` (as a class, or through a session)?

        The historical convention applies: when NOTHING restricts round `r` (no
        class item and no session item names it), the round runs in full.
        """
        if self.all_stages:
            return True
        # A bare round (`--only 1`, `1-2`) is a UNION item that names the whole
        # round, so it wins over a sibling stage/session/run-id item.
        if int(r) in self.rounds_in_full \
                or (int(r) in self.pairs and not self.pairs[int(r)]):
            return True
        classes = self.classes_for(r)
        if stage in classes:
            return True
        tokens = self.session_tokens_for(r)
        if any(self._token_stage(tok) == stage for tok in tokens):
            return True
        # An exact-run-id item is a WHITELIST of the chain steps it names: an
        # unnamed stage (notably the judge wave) does not run merely because no
        # class/session item restricted this round.
        if self.run_ids.get(int(r)) or self.run_ids.get(None):
            return False
        return not classes and not tokens

    def entry_selected(self, r: int, entry: dict) -> bool:
        """Is one round-plan entry selected by this `--only` spec?

        The rules, in order: an `all` item selects everything; a stage CLASS item
        selects every session of that stage; a session token selects exactly its own
        session. When no session token applies to this round, a round named without
        any stage runs all of its stages (the historical behaviour).
        """
        if self.all_stages:
            return True
        # Items are a UNION: a bare round in the same selection names the WHOLE
        # round and must not be narrowed by a sibling run-id/session item.
        if int(r) in self.rounds_in_full \
                or (int(r) in self.pairs and not self.pairs[int(r)]):
            return True
        rid = str((entry or {}).get("id") or "")
        if rid and (rid in (self.run_ids.get(None) or ())
                    or rid in (self.run_ids.get(int(r)) or ())):
            return True
        stage = plan_stage_of(entry)
        if stage in ("audit", "review_audit"):
            # A legacy round plan written before the rename carries the old
            # stage label; the class it belongs to is the canonical one.
            stage = "review_finding_filtering"
        tokens = self.session_tokens_for(r)
        if tokens:
            sid = session_id_of_entry(entry)
            # `audit` and `review_audit` are the same session under the old and
            # the current spelling; a pre-rename plan entry must stay selectable
            # through the documented legacy token (F12/F13).
            def _same_session(tok: str) -> bool:
                aliases = ("audit", "review_audit", "review_finding_filtering")
                return tok == sid or (tok in aliases and sid in aliases)
            if any(_same_session(tok) for tok in tokens):
                return True
            return stage in self.classes_for(r)
        classes = self.classes_for(r)
        if classes:
            return stage in classes
        # An exact-run-id item is a WHITELIST of the chain steps it names: with
        # no class and no session token, an unnamed entry must not run in full.
        if self.run_ids.get(int(r)) or self.run_ids.get(None):
            return False
        return True

    def selects_round(self, ctx: "Ctx", r: int) -> bool:
        """Does ANY session of round `r` run under this selection?

        A roundless item (`wsent1`) applies to every round that has it, so a round
        whose plan never mentions the session is not "incomplete": it is simply
        untouched by this invocation (see _cmd_run_locked's round loop).
        """
        if self.all_stages or self.stage_selected(r, "judge"):
            return True
        if any(self.stage_selected(r, _st) for _st in
               ("champion_audit", "champion_repair", "post_repair_judge")):
            return True
        return any(self.entry_selected(r, e) for e in round_run_plan(ctx, r))

    def stages_for(self, r: int) -> set:
        """The stage names selected in round `r`; an empty set means every stage."""
        if self.all_stages:
            return set()
        allowed = set(self.stages) | set(self.pairs.get(int(r)) or ())
        return allowed

    def stage_filter(self) -> set:
        """The stage filter when it is the same for every round, else an empty
        set (= every stage, the filter is per-round -- see stages_for())."""
        if self.pairs or self.all_stages:
            return set()
        return set(self.stages)

    def label(self) -> str:
        """The selection as the operator typed it (`--only` text), for the log."""
        return self.raw or self.describe()

    def describe(self) -> str:
        """A one-line human description of the selection (for the run log)."""
        if self.is_everything():
            return "all rounds, all stages"
        bits = []
        bare = sorted(r for r in self.rounds
                      if r not in self.pairs and not self.sessions.get(r)
                      and not self.run_ids.get(r) and not self.judge_selectors.get(r))
        if bare:
            bits.append("round(s) " + ",".join(str(r) for r in bare) + " in full")
        if self.stages:
            bits.append("stage(s) " + ",".join(sorted(self.stages)) + " in every round")
        for r in sorted(self.pairs):
            st = ",".join(sorted(self.pairs[r])) if self.pairs[r] else "all stages"
            sel = self.session_tokens_for(r)
            bits.append(f"round {r}: {st}" + (f" (sessions: {','.join(sel)})" if sel else ""))
        for r in sorted(k for k in self.sessions if k is not None and k not in self.pairs):
            bits.append(f"round {r}: session(s) " + ",".join(self.sessions[r]))
        for r in sorted(self.run_ids):
            bits.append(f"round {r}: run(s) " + ",".join(sorted(self.run_ids[r])))
        for r in sorted(k for k in self.judge_selectors if k is not None):
            bits.append(f"round {r}: judge session(s) " + ",".join(self.judge_selectors[r]))
        if self.sessions.get(None):
            bits.append("session(s) " + ",".join(self.sessions[None])
                        + " in every round that has them")
        if self.judge_selectors.get(None):
            bits.append("judge session(s) " + ",".join(self.judge_selectors[None])
                        + " in every round that has them")
        for tok, _part in self.judge_run_ids:
            bits.append(f"judge run id {tok}")
        return " | ".join(bits) if bits else "all rounds, all stages"

    def __bool__(self) -> bool:
        return bool(self.rounds or self.pairs or self.stages or self.all_stages
                    or self.sessions or self.run_ids or self.judge_selectors
                    or self.judge_run_ids)


def parse_only_spec(raw, flag: str = "--only") -> OnlySpec:
    """Parse `run --only` into an OnlySpec (None/empty/`all` = everything).

    Round ordinals and stage names combine as described on OnlySpec. Accepted
    stage names are rewrite, review, audit, revise, integrate and judge, plus the
    aliases people use in the round plan (w, a/a2, i, merge, j) and the plural
    spellings. A single AGENT session can be named instead of a whole stage:
    `wstruct1`, `wsent1`, `reviser1` (the a2 arm), `integrator2`, `r1_wstruct1`,
    `reviewer`, `audit`; a judge session adds either the `judge` keyword
    (`r1_judge_wsent1_j1`) or a `_j<k>` suffix (`wsent1_j1`), and `judge1`/`j1` is judge
    index 1 of every version.
    """
    if raw is None:
        return None
    if isinstance(raw, (list, tuple, set)):
        text = ", ".join(str(x) for x in raw)
        parts = [str(x) for x in raw]
        raw_text = text
        had_selection_text = bool(text)
    else:
        raw_text = str(raw)
        text = raw_text.strip()
        parts = re.split(r"[,\s]+", text)
        had_selection_text = bool(raw_text)
    spec = OnlySpec()
    spec.raw = text
    for part in parts:
        token = part.strip().lower()
        if not token:
            continue
        if token in ("all", "everything", "*"):
            spec.all_stages = True
            continue
        # `r1_judge_wsent1_j1` / `1_judge_wsent1` / `r1:judge:wsent1:j1`: WHICH judge sessions
        # of one round run (see OnlySpec.judge_selectors).
        sel = re.fullmatch(r"r?(\d+)\s*[_:/.-]\s*judge\s*[_:/.-]\s*(.+)", token)
        if sel:
            _add_judge_selector(
                spec, _only_ordinal(sel.group(1), part, flag, "round"),
                sel.group(2), part, flag)
            continue
        # `r1_judge1` / `1_judge2`: judge index k of every version of one round.
        sel = re.fullmatch(r"r?(\d+)\s*[_:/.-]\s*judge\s*(\d+)\s*$", token)
        if sel:
            _add_judge_selector(
                spec, _only_ordinal(sel.group(1), part, flag, "round"),
                f"j{_only_ordinal(sel.group(2), part, flag, 'judge index')}",
                part, flag)
            continue
        # `r2_r1_wsent1` / `r2_r1_wsent1_j1`: a PIN id as the version of one round's
        # judge panel (the inherited base of round 2). `judge_item_parts()`
        # already reads this spelling; the parser used to reject it as an
        # unknown stage, so the documented selector could not reach a run.
        sel = re.fullmatch(r"r(\d+)\s*[_:/.-]\s*(r\d+[_:/.-](?:w(?:struct|sent)[1-9]\d*|a\d+|i\d+))"
                           r"((?:[_:/.-]j\d+)?)", token)
        if sel:
            _add_judge_selector(
                spec, _only_ordinal(sel.group(1), part, flag, "round"),
                sel.group(2) + sel.group(3), part, flag)
            continue
        # `r1_wsent1` / `r1_guided_review` / `r1_audit`: ONE session of one round (a
        # `_j<k>` tail makes it a judge session); the old spellings still work.
        sel = re.fullmatch(r"r(\d+)\s*[_:/.-]\s*(w(?:struct|sent)[1-9]\d*|a\d+r?|i\d+|cr|guided_review|"
                           r"cold_start_review|review_finding_filtering|"
                           r"review_audit|audit|champion_audit|champion_repair|"
                           r"post_repair_judge|feedback|concerns|"
                           r"concern_audit|"
                           r"concern_repair|response_draft|response|response_audit|"
                           r"response_repair|"
                           r"reviser\d+|integrator\d+|reviewer|reviewer_b|"
                           r"review_b)((?:[_:/.-](?:b|j\d+))?)",
                           token)
        if sel:
            # The old exact run ids (`r1_audit`, `r1_review_audit`) name the
            # same session as the canonical id.
            if sel.group(2) in ("audit", "review_audit") and not sel.group(3):
                _add_session_id(
                    spec, _only_ordinal(sel.group(1), part, flag, "round"),
                    "review_finding_filtering", part, flag)
                continue
            session = sel.group(2) + sel.group(3)
            if session in ("audit", "review_audit"):
                # The pre-rename run id selects the renamed session.
                session = "review_finding_filtering"
            if re.fullmatch(r"[_:/.-]j\d+", sel.group(3)):
                _add_judge_selector(
                    spec, _only_ordinal(sel.group(1), part, flag, "round"),
                    session, part, flag)
            elif re.fullmatch(r"a\d+", session):
                # `r1_a2` names the round's a2 ARM (the id the round plan and
                # `agents` use), while `r1_reviser2` keeps the friendly count.
                _add_session_id(
                    spec, _only_ordinal(sel.group(1), part, flag, "round"),
                    session, part, flag)
            else:
                _add_session_token(
                    spec, _only_ordinal(sel.group(1), part, flag, "round"),
                    session, part, flag)
            continue
        # `r1_a2_revise`: the exact RUN ID `agents` prints for a revise arm (the
        # others -- `r1_wstruct1`, `r1_i1`, `r1_guided_review`, `r1_audit` -- are already
        # session ids, so only the revise arm needs the suffix).
        sel = re.fullmatch(r"r(\d+)\s*[_:/.-]\s*(a\d+r?)[_:/.-](audit|repair|verify)",
                           token)
        if sel:
            # The linear chain's per-arm runs (`r1_a2_audit`,
            # `r1_a2r_repair`, `r1_a2r_verify`): the printed id names ONE step,
            # so it is matched verbatim rather than through the stage class
            # (which would also select every other arm's step).
            _round = _only_ordinal(sel.group(1), part, flag, "round")
            _add_run_id(spec, _round,
                        f"r{_round}_{sel.group(2)}_{sel.group(3)}",
                        part, flag)
            continue
        sel = re.fullmatch(r"r(\d+)\s*[_:/.-]\s*(a\d+)[_:/.-]revise", token)
        if sel:
            _add_session_id(
                spec, _only_ordinal(sel.group(1), part, flag, "round"),
                sel.group(2), part, flag)
            continue
        m = re.fullmatch(r"([0-9][0-9,\-\s]*)\s*[:/.]\s*(.+?)\s*", token)
        if m and re.match(r"^\s*\d", m.group(1)):
            # `ROUND[:.]STAGE` (or `ROUND:all`): a per-round stage selection; the
            # stage side may itself name one session (`2:wsent1`, `2:wstruct1`) or
            # carry judge sessions (`2:judge_i1_j1`, `2:judge1`).
            rounds = parse_only_rounds(m.group(1), part, flag)
            stage_token = m.group(2).strip()
            st = re.fullmatch(r"judge\s*[_:/.-]\s*(.+)", stage_token)
            if st:
                for r in rounds:
                    _add_judge_selector(spec, r, st.group(1), part, flag)
                continue
            if stage_token in ("all", "everything", "*"):
                stages = set()
            elif stage_token in ONLY_ALIASES or stage_token in ONLY_STAGES:
                # A stage name always wins over a session spelling: `2:a2` stays
                # round 2's revise stage (the documented `a`/`a2` alias).
                stages = set(parse_only_stages_for(stage_token, part, flag))
            elif re.fullmatch(r"(?:judge|j)\d+", stage_token):       # `2:judge1`
                for r in rounds:
                    _add_judge_selector(spec, r, stage_token, part, flag)
                continue
            elif re.fullmatch(r"(?:w(?:struct|sent)[1-9]\d*|a\d+r?|i\d+|cr|reviser\d+|revise\d+|"
                              r"integrator\d+|integrate\d+|reviewer|reviewer_b|review_b)"
                              r"(?:[_:/.-]j\d+)?", stage_token):
                is_judge = re.fullmatch(r".+?[_:/.-]j\d+", stage_token)
                is_arm = re.fullmatch(r"a\d+", stage_token)     # `2:a3` = the a3 ARM
                for r in rounds:
                    if is_judge:
                        _add_judge_selector(spec, r, stage_token, part, flag)
                    elif is_arm:
                        _add_session_id(spec, r, stage_token, part, flag)
                    else:
                        _add_session_token(spec, r, stage_token, part, flag)
                continue
            else:
                stages = set(parse_only_stages_for(stage_token, part, flag))
            spec.rounds |= rounds
            for r in rounds:
                spec.pairs.setdefault(r, set()).update(stages)
            continue
        if re.fullmatch(r"[0-9][0-9,\-\s]*", token):
            bare = parse_only_rounds(token, part, flag)
            spec.rounds |= bare
            spec.rounds_in_full |= bare      # a round in FULL (every step of its DAG)
            continue
        # `judge1` / `j1` / `judge_1`: judge index 1 of every version of every
        # round that has it.
        if re.fullmatch(r"(?:judge|j)[_:/.-]?\d+", token):
            _add_judge_selector(spec, None, token, part, flag)
            continue
        # The exact RUN ID `agents` prints for a judge session
        # (`judge_t497f106d_j1`): the token is salted and carries no round by
        # design, so the round/version it names is resolved against this root's
        # plan right after parsing (see resolve_judge_run_ids()).
        if re.fullmatch(r"judge_[0-9a-z]+(?:_j\d+)?", token):
            _add_judge_run_id(spec, token, part)
            continue
        # `wsent1_j1` / `i1_j2` / `a2_j1` / `orig_j2`: a judge session named WITHOUT a
        # round applies to every round that has that version.
        if re.fullmatch(r"(?:a\d+r?|w(?:struct|sent)[1-9]\d*|i\d+|cr|orig)[_:/.-]j\d+", token):
            _add_judge_selector(spec, None, token, part, flag)
            continue
        # `wstruct1` / `integrator1` / `reviser1` / `reviewer`: ONE
        # producing session, in every round that has it. `a2` alone stays the
        # documented revise ALIAS (the stage branch below), so the un-suffixed
        # revise spelling must be `reviser1`. The guided review's own session
        # tokens are accepted in BOTH spellings -- the canonical
        # `guided_review`/`guided_review_b` and the pre-rename
        # `review`/`review_b` -- because a bare `guided_review` is also a
        # legitimate STAGE name, and the stage branch below handles that one.
        if re.fullmatch(r"(?:w(?:struct|sent)[1-9]\d*|i\d+|reviser\d+|revise\d+|"
                        r"integrator\d+|integrate\d+|reviewer|review_b|guided_review_b)",
                        token):
            _add_session_token(spec, None, token, part, flag)
            continue
        spec.stages.update(parse_only_stages_for(token, part, flag))
    if not spec and had_selection_text:
        # A non-empty selection that consumed no token (',', ' ', ',,'): the
        # caller treats a falsy spec as "no selection" and used to run the
        # WHOLE pipeline from a typo or an empty shell expansion (F131). Only
        # an absent/empty flag means everything.
        die(f"{flag}: {raw_text!r} names no round or stage", code=2)
    return spec if spec else None


def _add_judge_selector(spec: "OnlySpec", r, session: str, part: str,
                        flag: str = "--only") -> None:
    """Record one JUDGE-session selector on an OnlySpec (`r` None = every round).

    The round's judge stage is implied (the selector is a WHITELIST of its
    sessions), and the round filter picks up a round-qualified item so
    `--only r1_judge_wsent1_j1` never looks at the other rounds.
    """
    if r is not None and int(r) < 1:
        die(f"{flag}: {part!r} names round {r}; rounds are 1-based", code=2)
    sel = _judge_selector_token(session, part, flag)
    if r is not None:
        spec.rounds.add(int(r))
    spec.judge_selectors.setdefault(None if r is None else int(r), []).append(sel)


def _add_judge_run_id(spec: "OnlySpec", run_id: str, part: str) -> None:
    """Record a judge RUN ID (`judge_<token>_j<k>`, the id `agents` prints).

    The token is the salted per-version token, so it names a (round, version,
    judge index) only together with the root's plan and salt: the pair stays
    pending here and is resolved by resolve_judge_run_ids() once a Ctx exists.
    """
    spec.judge_run_ids.append((str(run_id), part))


def resolve_judge_run_ids(ctx: Ctx, only, label: str = "[run]", sink=None,
                          flag: str = "--only") -> None:
    """Turn `--only judge_<token>_j<k>` items into the selectors they name.

    `agents` prints each judge session as its run id, and the token in it is
    salted and round-free ON PURPOSE (a judge's sandbox must not reveal which
    version or round it scores). Resolving it costs one sha256 per (round,
    version) of the plan -- no document hash -- so the printed id can be fed
    straight back into `--only`. With `sink` (a list) the resolution notes are
    collected instead of printed, so `agents --json` stays parseable.
    """
    if only is None or not getattr(only, "judge_run_ids", None):
        return
    index = {}
    for r in range(1, ctx.rounds_count() + 1):
        for vid in judgeable_ids(ctx, r):
            key = judge_token_for(ctx, r, vid)
            if key not in index:
                index[key] = (int(r), str(vid), "judge")
        # Post-repair judge sessions are printed by `agents` with the same
        # judge_<token>_j<k> spelling; their token keys the post_repair pair.
        if champion_audit_of(ctx) != "off":
            pre_side = str((ctx.round_rec(r) or {}).get("pre_repair_champion") or "")
            if not pre_side:
                _cands = judgeable_ids(ctx, r)
                pre_side = str(_cands[0]) if _cands else ""
            for _side in ([pre_side] if pre_side else []) + [CHAMPION_REPAIRED_ID]:
                key = judge_token_for(ctx, r, f"post_repair|{_side}")
                index.setdefault(key, (int(r), str(_side), "post_repair_judge"))
        # The report-only rewrite/integrate/conform audit pairs use their own
        # opaque tokens; index them too so an `agents`-printed id resolves.
        if "audit_pair_specs" in globals():
            try:
                _pair_specs = audit_pair_specs(ctx, r)
            except Exception:                                     # noqa: BLE001
                _pair_specs = []
            for _spec in _pair_specs:
                for _side in (_spec.get("pre_vid"), _spec.get("post_vid")):
                    if not _side:
                        continue
                    key = judge_token_for(
                        ctx, r, f"audit_pair|{_spec.get('key')}|{_side}")
                    index.setdefault(key, (int(r), str(_side),
                                           "post_repair_judge"))
    for tok, part in list(only.judge_run_ids):
        m = re.fullmatch(r"judge_([0-9a-z]+?)(?:_j(\d+))?", str(tok))
        hit = index.get(m.group(1)) if m else None
        if hit is None:
            die(f"{flag}: {part!r} is not a judge session of this root. The ids `agents` prints "
                f"are accepted (e.g. `judge_{JUDGE_TOKEN_PREFIX}1a2b3c4d_j1`); run `agents --root "
                f"{ctx.root}` to see the ones that exist here.", code=2)
        r, vid, _kind = hit
        only.rounds.add(int(r))
        if _kind == "post_repair_judge":
            if int(r) not in only.pairs:
                only.pairs[int(r)] = {"post_repair_judge"}
            elif only.pairs[int(r)]:
                only.pairs[int(r)].add("post_repair_judge")
            line = (f"{label} {flag} {part!r}: post-repair judge run id -> round {r}, "
                    f"version {vid}"
                    + (f", judge {m.group(2)}" if m.group(2) else " (the post-repair panel)"))
        else:
            # the round stays in the KEY: judge_spec_for() re-adds `r<round>_` to a
            # round-qualified token, so the token itself carries only the version
            sel = f"{vid}" + (f"_j{m.group(2)}" if m.group(2) else "")
            only.judge_selectors.setdefault(r, []).append(sel)
            line = (f"{label} {flag} {part!r}: judge run id -> round {r}, version {vid}"
                    + (f", judge {m.group(2)}" if m.group(2) else " (that version's whole panel)"))
        if sink is None:
            print(line)
        else:
            sink.append(line)
    only.judge_run_ids = []


def _add_session_token(spec: "OnlySpec", r, session: str, part: str,
                       flag: str = "--only") -> None:
    """Record one session selector on an OnlySpec (`r` None = every round that has it).

    A token is a producing session's id (`wsent1`, `a2`, `i1`, `review`, `review_b`,
    `audit`); the stage class it belongs to is implied (see
    `OnlySpec._token_stage`).
    """
    if r is not None and int(r) < 1:
        die(f"{flag}: {part!r} names round {r}; rounds are 1-based", code=2)
    session = _session_token(session, part, flag)
    if r is not None:
        spec.rounds.add(int(r))
    spec.sessions.setdefault(None if r is None else int(r), []).append(session)


def _add_run_id(spec: "OnlySpec", r, run_id: str, part: str,
                flag: str = "--only") -> None:
    """Record one exact RUN ID (`r1_a2_audit`, `r1_a2r_repair`, ...)."""
    rid = str(run_id).strip().lower()
    if not re.fullmatch(r"r\d+_a\d+r?_(?:audit|repair|verify)", rid):
        die(f"{flag}: {part!r} is not a pipeline run id", code=2)
    if int(r) < 1:
        die(f"{flag}: {part!r} names round {r}; rounds are 1-based", code=2)
    spec.rounds.add(int(r))
    spec.run_ids.setdefault(int(r), set()).add(rid)


def _add_session_id(spec: "OnlySpec", r, session_id: str, part: str,
                    flag: str = "--only") -> None:
    """Record one session by its EXACT pipeline id (`a2`, `wstruct1`, `i3`, `review`...).

    This is the spelling the round plan, the run ids and `agents` use, so nothing
    is re-indexed here: `a2` is the a2 ARM (the friendly "reviser 2" spelling,
    which maps onto a3, goes through _session_token() instead).
    """
    sid = str(session_id).strip("_:/.-").lower()
    if sid == "a1":
        die(f"{flag}: {part!r} names a1, the round base COPY -- it has no agent session "
            f"(use `reviser1` for the first reviser, which edits a1 into a2)", code=2)
    if not re.fullmatch(r"(?:w(?:struct|sent)[1-9]\d*|a\d+|i\d+|guided_review|guided_review_b|"
                        r"cold_start_review|review_finding_filtering|review_audit|"
                        r"audit|champion_audit|champion_repair|post_repair_judge|"
                        r"feedback|concerns|"
                        r"concern_audit|concern_repair|response_draft|response|"
                        r"response_audit|response_repair)", sid):
        die(f"{flag}: {part!r} is not a session this pipeline knows (use a stage name, or a "
            f"session such as `wstruct1`, `wsent1`, `reviser1`, `integrator1`, `review`, "
            f"`audit`, `wstruct1_j1`, `r1_wstruct1`, `r1_judge_wstruct1_j1`)", code=2)
    if r is not None:
        spec.rounds.add(int(r))
    spec.sessions.setdefault(None if r is None else int(r), []).append(sid)


def _judge_selector_token(raw: str, part: str, flag: str = "--only") -> str:
    """Normalize one JUDGE-session selector (`integrator2_j1` -> `i2_j1`).

    `judge1`/`j1` is judge index 1 of every version; a version id without an
    index (`wsent1`, `i1`) is every judge session of that version (the historical
    behaviour). An un-indexed `a2` keeps the pipeline's own arm id (unlike the
    producing spelling, where `a2` is the revise ALIAS and `reviser1` is the
    first reviser -> a2).
    """
    tok = str(raw).strip().strip("_:/.-").lower().replace(" ", "")
    m = re.fullmatch(r"(judge|j)[_:/.-]?(\d+)", tok)
    if m:
        return f"j{_only_ordinal(m.group(2), part, flag, 'judge index')}"
    if re.fullmatch(r"\d+", tok):        # `r1_judge_1` / `2:judge_2` -> `j<k>`
        return f"j{_only_ordinal(tok, part, flag, 'judge index')}"
    m = re.fullmatch(r"(a\d+r|cr)(?:[_:/.-]j(\d+))?", tok)
    if m:
        return m.group(1) + (f"_j{m.group(2)}" if m.group(2) else "")
    m = re.fullmatch(r"(w(?:struct|sent)[1-9]\d*)(?:[_:/.-]j(\d+))?", tok)
    if m:
        return m.group(1) + (f"_j{m.group(2)}" if m.group(2) else "")
    m = re.fullmatch(r"(reviser|revise|a|integrator|integrate|i)"
                     r"(\d+)(?:[_:/.-]j(\d+))?", tok)
    if m:
        cls, idx, j = (m.group(1),
                       _only_ordinal(m.group(2), part, flag, "session index"),
                       m.group(3))
        if cls in ("reviser", "revise"):
            vid = f"a{idx + 1}"          # reviser N is the a{N+1} arm
        elif cls == "a":
            vid = f"a{idx}"              # the pipeline's own arm id, as before
        else:
            vid = f"i{idx}"
        return vid + (f"_j{j}" if j else "")
    if re.fullmatch(r"orig(?:[_:/.-]j\d+)?", tok):
        return tok
    if re.fullmatch(r"r\d+[_:/.-](?:w(?:struct|sent)[1-9]\d*|a\d+|i\d+)(?:[_:/.-]j\d+)?", tok):
        # A PIN id (`r1_wstruct1`) is a legal judge-field version: it names the
        # inherited base of a later round.
        return tok
    die(f"{flag}: {part!r} is not a judge session this pipeline knows (use `judge` for the whole "
        f"stage, or a session such as `r1_judge_wstruct1_j1`, `wstruct1_j1`, "
        f"`integrator2_j1` or `judge1`)", code=2)


def _session_token(raw: str, part: str, flag: str = "--only") -> str:
    """Normalize one session token: `reviser1` -> `a2`, `integrator2` -> `i2`, ...


    The friendly class+index spellings the operator is most likely to type are
    mapped onto the pipeline's own version ids. An empty token is refused with
    the spellings that always work.
    """
    tok = str(raw).strip().strip("_:/.-").lower().replace(" ", "")
    if not tok:
        die(f"{flag}: {part!r} names no session (use a stage name, or a session such as "
            f"`wstruct1`, `wsent1`, `integrator2`, `r1_wstruct1` or "
            f"`r1_judge_wstruct1_j1`)", code=2)
    m = re.fullmatch(r"(reviser|revise|a)(\d+)", tok)
    if m:
        # The pipeline numbers its revise arms a2, a3, ... (a1 is the base copy),
        # so reviser N is the a{N+1} arm. N=0 would therefore map onto a1, the
        # round base COPY that _add_session_id() refuses; returning it here made
        # `--only reviser0` select a session no round-plan entry carries (a
        # silent no-op) instead of dying like every other a1 spelling (F96).
        n = _only_ordinal(m.group(2), part, flag, "session index")
        if n < 1:
            die(f"{flag}: {part!r} names {tok}: revise sessions are 1-based "
                f"(`reviser1` is the first reviser, which edits a1 into a2)", code=2)
        return f"a{n + 1}"
    m = re.fullmatch(r"(integrator|integrate|i)(\d+)", tok)
    if m:
        n = _only_ordinal(m.group(2), part, flag, "session index")
        if n < 1:
            die(f"{flag}: {part!r} names {tok}: session indices are 1-based "
                f"(`integrator1`/`i1` is the first integrate arm)", code=2)
        return f"i{n}"
    # Canonical `guided_review`/`guided_review_b`, plus the pre-rename
    # `review`/`reviewer`/`review_b` spellings the CLI help and README still
    # document: the parser accepts them, so this mapper must too (F12).
    m = re.fullmatch(r"(guided_review|reviewer|review)(_?b)?", tok)
    if m:
        return "guided_review_b" if m.group(2) else "guided_review"
    if re.fullmatch(r"(?:a1|w(?:struct|sent)[1-9]\d*|a\d+|i\d+|orig|guided_review|guided_review_b|"
                    r"cold_start_review|review_finding_filtering|review_audit|"
                    r"audit|champion_audit|champion_repair|post_repair_judge|"
                    r"feedback|concerns|"
                    r"concern_audit|concern_repair|response_draft|response|"
                    r"response_audit|response_repair)", tok):
        if tok == "a1":
            die(f"{flag}: {part!r} names a1, the round base COPY -- it has no agent session "
                f"(use `reviser1` for the first reviser, which edits a1 into a2)", code=2)
        if tok == "orig":
            die(f"{flag}: {part!r} names the pristine original, which has no agent session", code=2)
        return tok
    die(f"{flag}: {part!r} is not a session this pipeline knows (use a stage name, or a session "
        f"such as `wstruct1`, `wsent1`, `reviser1`, `integrator1`, `guided_review`, "
        f"`audit`, `wstruct1_j1`, `r1_wstruct1`, `r1_judge_wstruct1_j1`)", code=2)


def session_id_of_entry(entry: dict) -> str:
    """The id of the agent session a round-plan entry runs (`wsent1`, `a2`, `review`...).

    Review and audit entries carry no `vid`; their session id is the bare stage
    name, except the second review session of `--review-split`, which is
    `guided_review_b` (the id `--only r1_guided_review_b` selects).
    """
    vid = str((entry or {}).get("vid") or "")
    if vid:
        return vid
    rid = str((entry or {}).get("id") or "")
    return "guided_review_b" if rid.endswith("_guided_review_b") else plan_stage_of(entry)


def _a1_legacy_work_excluded(ctx, r, vid, recorded: str, fingerprint: bool = False) -> str:
    """Resolve a recorded fresh-version digest/fingerprint to the current rule.

    Handles two recorded-rule migrations while keeping a genuine mismatch
    untouched: (a) a bookkeeping-classifier change (versioned corpus
    composition, F45) and (b) roots recorded before the original/base `work/`
    scratch exclusion. The live corpus is still readable, so a legacy value is
    mapped to the current value only when it reproduces the recorded hash
    exactly.
    """
    if not recorded:
        return recorded
    try:
        rec = ctx.run(rid_for_fresh(r, vid))
    except Exception:                                               # noqa: BLE001
        rec = None
    recorded_version = (rec or {}).get("corpus_rule_version")
    try:
        resolved = (resolve_recorded_corpus_fingerprint(
                        ctx, r, vid, recorded, recorded_version)
                    if fingerprint else
                    resolve_recorded_corpus_digest(
                        ctx, r, vid, recorded, recorded_version))
    except Exception:                                               # noqa: BLE001
        resolved = recorded
    if resolved and resolved != recorded:
        return resolved
    if vid != A1_ID:
        return recorded
    try:
        base = ctx.sandbox_of(rec) / "base" if rec is not None else None
    except Exception:                                               # noqa: BLE001
        return recorded
    if base is None or not base.is_dir():
        return recorded
    owner = getattr(ctx, "root", None)
    try:
        if fingerprint:
            live = corpus_content_set_fingerprint([(base, "", CORPUS_EXCLUDE_TOP)])
            candidates = [corpus_content_set_fingerprint([(base, "", ())])]
            for _ver in legacy_corpus_rule_versions(recorded_version):
                candidates.append(corpus_content_set_fingerprint(
                    [(base, "", ())], bookkeeping_rule_version=_ver))
        else:
            live = manifest_digest(manifest_for_sources(
                [(base, "", CORPUS_EXCLUDE_TOP)], owner_root=owner))
            candidates = [manifest_digest(manifest_for_sources(
                [(base, "", ())], owner_root=owner))]
            for _ver in legacy_corpus_rule_versions(recorded_version):
                candidates.append(manifest_digest(manifest_for_sources(
                    [(base, "", ())], owner_root=owner,
                    bookkeeping_rule_version=_ver)))
    except Exception:                                               # noqa: BLE001
        return recorded
    if live and live != recorded and recorded in candidates:
        return live
    return recorded


def _resolved_fresh_digest(ctx, r, vid, recorded: str) -> str:
    return _a1_legacy_work_excluded(ctx, r, vid, recorded, fingerprint=False)


def _resolved_fresh_fingerprint(ctx, r, vid, recorded: str) -> str:
    return _a1_legacy_work_excluded(ctx, r, vid, recorded, fingerprint=True)


def _summary_ids(ids, limit: int = 5) -> str:
    """Join whole ids for a diagnostic, with an explicit remainder marker."""
    values = [str(x) for x in (ids or [])]
    if len(values) <= limit:
        return ", ".join(values)
    return (", ".join(values[:limit])
            + f", ... (+{len(values) - limit} more)")


def _warning_preview(text, limit: int = 120) -> str:
    """A bounded console preview that never cuts silently or mid-token."""
    text = str(text or "")
    if len(text) <= limit:
        return text
    cut = text[:max(0, limit - 3)]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip() + "..."


def _added_non_editable_entries(base_ne: dict, cand_ne: dict) -> list:
    """{candidate non-editable paths} not present in the base (F07/F086).

    One-to-one: same path (edited) is preserved; a pure content match under
    another name is a move; a changed content-derived revision token on the same
    logical document is an edit, not invented content.
    """
    used_base = {rel for rel in cand_ne if rel in base_ne}
    remaining = {rel: dig for rel, dig in base_ne.items() if rel not in used_base}
    added = []
    for rel, dig in sorted(cand_ne.items()):
        if rel in base_ne:
            continue
        digest_match = next((r for r, d in remaining.items() if d == dig), None)
        if digest_match is not None:
            remaining.pop(digest_match)
            continue
        rkey = _doc_rename_key(rel)
        key_match = next((r for r in remaining
                          if _doc_rename_key(r) == rkey), None)
        if key_match is not None:
            remaining.pop(key_match)
            continue
        added.append(rel)
    return added


def _package_payload_digest(pkg_dir) -> str | None:
    """Digest of the package payload, or None when it cannot be read."""
    try:
        return (corpus_tree_digest(Path(pkg_dir))
                if Path(pkg_dir).is_dir() else "")
    except OSError:
        return None


def _stamp_format_fix_package_bytes(result: dict, pkg_dir, before) -> dict:
    """Mark a format-fix summary when the orchestrator changed package bytes."""
    if before is None or not isinstance(result, dict):
        return result
    after = _package_payload_digest(pkg_dir)
    if after is not None and after != before:
        result["package_bytes_changed"] = True
    return result


def _retokenize_after_format_fix(rec: dict, dirp: Path, warns: list,
                                 errs: list) -> None:
    """Re-apply the content token after the orchestrator changed package bytes.

    `_format_fix_stage_package` (and the recovery passes after it) can rewrite
    a tokenized document after its agent applied the token, leaving every
    filename with a token that contradicts the delivered bytes. Only a package
    that already carries `0x…` tokens is re-tokenized: legacy untokenized
    packages keep their names. Called before `_record_revision_token` so the
    recorded token and the package agree.
    """
    ff = rec.get("format_fix")
    strip = rec.get("reference_strip")
    if not isinstance(ff, dict):
        ff = {}
    if not isinstance(strip, dict):
        strip = {}
    # The orchestrator changed package bytes when the formatter changed
    # anything, when any other edit inside `_format_fix_stage_package` changed
    # the package payload (PKG-2 strip, hand-off move, sweep), or when the
    # post-backfill PKG-2 re-scan removed a reference. A mismatch with none of
    # these signals remains an agent-caused mismatch and is still reported.
    if not (bool(ff.get("changes"))
            or bool(ff.get("package_bytes_changed"))
            or bool(strip.get("removed"))
            or bool(strip.get("removed_links"))):
        return
    dirp = Path(dirp)
    if not dirp.is_dir() or dirp.is_symlink():
        return
    try:
        info = revision_token_for_dir(dirp)
    except OSError:
        return
    tokens = list(info.get("doc_hex_tokens") or [])
    token = str(info.get("token") or "")
    if not tokens or not token:
        return
    if len(set(tokens)) == 1 and tokens[0] == token and info.get("consistent"):
        return
    result = apply_revision_token_to_dir(dirp)
    if not result.get("ok"):
        errs.append("revision token could not be re-applied after the orchestrator's "
                    "format normalization: "
                    + str(result.get("error") or "unknown error"))
        return
    _remap_retokenized_paths(rec, dirp, result.get("renames") or {})


_RETOKENIZED_REMAP_FIELDS = (
    "zotero_fields", "format_fix", "format_fix_rules_introduced",
    "run_format_fix", "caption_weight_fix", "captions", "residual",
    "backfill", "document_set", "handoff_readme", "placeholders",
    "audit_effect", "repair_regression", "duplicate_documents",
    "reference_strip", "non_shippable_strip", "raw_data",
)


def _remap_retokenized_paths(rec: dict, dirp: Path, renames: dict,
                             extra_path_map: dict = None) -> None:
    """Remap path-bearing records after `apply_revision_token_to_dir` renames files.

    The field-continuity report (`rec["zotero_fields"]`), the format-fix summary
    (`rec["format_fix"]`), the base-aware run/caption formatting reports
    (`rec["run_format_fix"]`, `rec["caption_weight_fix"]`), the caption,
    residual, backfill, document-set and hand-off records, and the
    `FORMAT_FIX_<id>.json` artifact were written BEFORE the content token was
    re-applied (or before a package directory was renamed), so they still named
    the deleted pre-rename documents/directories. Map both the package-relative
    path and its basename through the old->new rename map, recursively through
    dict keys and string values.
    """
    mapping = {}
    for old, new in renames.items():
        if not old or not new or old == new:
            continue
        mapping[str(old)] = str(new)
        old_name, new_name = Path(old).name, Path(new).name
        if old_name and old_name != new_name:
            mapping.setdefault(old_name, new_name)
    for old, new in (extra_path_map or {}).items():
        if old and new and str(old) != str(new):
            mapping[str(old)] = str(new)
    if not mapping:
        return
    ordered = sorted(mapping.items(), key=lambda kv: -len(kv[0]))

    # Path mappings must match at a path boundary: an unanchored replace of
    # `.../revised` into `.../revised_postrepair` corrupted sibling
    # `.../revised_prerepair/` paths, and a bare basename corrupted longer names
    # (F54). A key containing a separator only matches a complete path/segment.
    _path_re = {}
    for old, new in ordered:
        if "/" in old or "\\" in old:
            _path_re[old] = re.compile(
                r"(?<![A-Za-z0-9_.-])" + re.escape(old) + r"(?![A-Za-z0-9_.-])")
        else:
            _path_re[old] = re.compile(
                r"(?<![A-Za-z0-9_.-])" + re.escape(old) + r"(?![A-Za-z0-9_.-])")

    def _remap(obj):
        if isinstance(obj, str):
            out = obj
            for old, new in ordered:
                pat = _path_re.get(old)
                if pat is not None and pat.search(out):
                    out = pat.sub(lambda _m, _new=new: _new, out)
            return out
        if isinstance(obj, list):
            return [_remap(v) for v in obj]
        if isinstance(obj, dict):
            return {_remap(k): _remap(v) for k, v in obj.items()}
        return obj

    for _key in _RETOKENIZED_REMAP_FIELDS:
        if rec.get(_key) is not None:
            rec[_key] = _remap(rec[_key])
    _ff = rec.get("format_fix")
    _ff_label = _ff.get("label") if isinstance(_ff, dict) else ""
    labels = {str(rec.get("id") or ""), str(_ff_label or "")}
    parent = dirp.parent
    for label in labels:
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", label) or "format"
        art = parent / f"FORMAT_FIX_{safe}.json"
        try:
            if not art.is_file() or art.is_symlink():
                continue
        except OSError:
            continue
        try:
            text = read_text_bounded(art)
            if not text:
                continue
            data = json.loads(text)
        except (OSError, ValueError):
            continue
        remapped = _remap(data)
        if remapped != data:
            try:
                write_json_atomic(art, remapped)
            except OSError:
                pass


def _non_editable_entries(sources: list) -> dict:
    """{corpus-relative path: digest} for the NON-editable submission files.

    `collect_documents` keeps only EDITABLE_DOC_EXTS, which is what the
    one-to-one document pairing needs. The ADDED direction of
    `document_set_check` also has to see the other half of a submission -- a new
    PDF, figure or archive the base never had -- because a non-editable file
    added to a package used to be invisible to the check (the collector dropped
    it before the comparison). The same corpus exclusions apply, and the
    editable suffixes are left out because `added` already covers them.

    The DIGEST is carried so a pure rename is not reported as an invented file.
    """
    out = {}
    overrides = corpus_source_overrides(sources)
    for i, (src, prefix, excluded) in enumerate(sources):
        if not src.is_dir():
            continue
        for p in _iter_tree_files(src):
            if _is_aux_doc(p.name):
                continue
            rel = p.relative_to(src).as_posix()
            if excluded_corpus_component(rel, excluded):
                continue
            if (prefix + rel) in overrides[i]:
                continue
            if is_evidence_rel(rel):
                continue
            if is_non_manuscript_rel(rel):
                # A response-to-reviewers / reviewer-comments document is
                # never submission content; `collect_documents` already
                # filters it, so without this the ADDED direction reported
                # such a PDF as an invented manuscript file (F096).
                continue
            if is_author_to_complete_readme_name(p.name):
                continue
            if is_bookkeeping_name(p.name):
                continue
            if p.suffix.lower() in EDITABLE_DOC_EXTS:
                continue
            out[prefix + rel] = sha256_files([p], on_error="<unreadable>")[0]
    return out


def parse_only_stages(raw) -> set:
    """The STAGE side of `--only` (`run --only rewrite,review,merge`).

    Kept for the stage-only callers and tests: None/empty/`all` selects every
    stage (the default). A round-qualified item (`2:review`) contributes its
    stage -- `stage_filter()` returns `set()` as soon as ANY round-qualified
    item exists, so returning it here gave the broadest possible filter for a
    narrow selection (F194). The round filter itself lives in
    parse_only_spec(), which is what the `run` command uses.
    """
    spec = parse_only_spec(raw)
    if spec is None or spec.all_stages or spec.rounds_in_full:
        return set()
    if any(not stages for stages in spec.pairs.values()):
        return set()                    # `2:all` -- every stage of round 2
    stages = set(spec.stages)
    for round_stages in spec.pairs.values():
        stages |= set(round_stages)
    return stages


# --- filesystem/path helpers (moved here from p04 to keep every part under
#     the 10,000-line structural limit; all callers resolve these at run time) --
def make_writable(path: Path, *, directory: bool = None) -> bool:
    """Give one entry its owner write bit back; True when the mode changed."""
    if directory is None:
        try:
            directory = path.is_dir() and not path.is_symlink()
        except OSError:
            directory = False
    bits = 0o700 if directory else 0o600
    try:
        mode = path.lstat().st_mode
    except OSError:
        return False
    if mode & bits == bits:
        return False
    try:
        os.chmod(path, mode | bits)
    except OSError:
        return False
    return True


def make_tree_writable(root: Path, skip_top=()) -> list:
    """Give the pipeline's own copy of a tree back the write bits it needs.

    Returns `[(path, mode_before), ...]` for every entry whose mode changed, so
    a caller that must leave the tree exactly as it found it (restoring raw-data
    from the pristine copy) can put the modes back with `restore_modes`.
    `skip_top` names top-level entries whose modes must not be touched at all:
    the read-only raw-data directory is the reason this helper exists, so callers
    that may write anywhere BUT raw-data pass `skip_top=RAW_DATA_DIRNAMES`.
    """
    if Path(root).is_symlink():
        # chmod() follows links, and iterdir() would list the target's entries:
        # descending through a symlinked root would hand write bits to the
        # SHARED read-only evidence store. A link is never the pipeline's own
        # copy to make writable.
        return []
    plan: list = []
    skipped = set(skip_top or ())

    def bump(p: Path, bits: int) -> None:
        if p.is_symlink():
            # chmod() follows symlinks, so bumping one would change the SHARED
            # canonical target's modes (the read-only evidence store). Links are
            # never the thing that needs write bits.
            return
        try:
            mode = p.lstat().st_mode
        except OSError:
            return
        if mode & bits == bits:
            return
        try:
            os.chmod(p, mode | bits)
        except OSError:
            return
        plan.append((p, stat.S_IMODE(mode)))

    def visit(p: Path, is_root: bool) -> None:
        bump(p, 0o700)                  # directories: rwx (list, descend, unlink)
        try:
            entries = sorted(p.iterdir())
        except OSError:
            return
        for entry in entries:
            if is_root and entry.name in skipped:
                continue
            try:
                is_dir = entry.is_dir() and not entry.is_symlink()
            except OSError:
                is_dir = False
            if is_dir:
                visit(entry, False)
            else:
                bump(entry, 0o600)      # files: rw (rewrite, unlink, replace)

    visit(Path(root), True)
    return plan


def restore_modes(plan) -> None:
    """Put back the modes recorded by `make_tree_writable` (deepest first)."""
    for path, mode in reversed(list(plan or [])):
        try:
            os.chmod(path, mode)
        except OSError:
            continue


def _rmtree_retry(func, path, _exc=None) -> None:
    """shutil.rmtree error hook: clear the blocking mode and retry the call."""
    if os.path.islink(path):
        # Never chmod THROUGH a link: the shared evidence store must keep its
        # modes. On Python 3.12 shutil.rmtree raises for a link and calls this
        # hook with func=os.path.islink; calling that func again is a no-op and
        # suppresses the error, so the link used to survive while rmtree
        # reported success. Unlink it for real.
        with contextlib.suppress(OSError):
            os.unlink(path)
        return
    with contextlib.suppress(OSError):
        os.chmod(path, 0o700)
    with contextlib.suppress(OSError):
        func(path)


def rmtree_force(path: Path, ignore_errors: bool = False) -> bool:
    """Delete a tree the pipeline owns, even when it carries read-only entries.

    `shutil.rmtree` cannot descend into or unlink from a directory without the
    execute/write bits -- exactly how a copy of a read-only `raw-data/` behaves
    inside a scratch tree. The ordinary delete is the fast path; only when it
    fails do we hand the write bits back (to the whole tree, since shutil may
    stop at the first refusal) and retry. Returns True when the tree is gone.
    """
    p = Path(path)
    if not p.exists() and not p.is_symlink():
        return True
    if p.is_symlink():
        # rmtree never descends a link; remove the LINK itself (the target is
        # not ours to delete and must survive).
        try:
            p.unlink()
            return True
        except OSError:
            if ignore_errors:
                return False
            raise
    if p.exists() and not p.is_dir():
        # A plain file where a directory was expected is not a tree: rmtree
        # raises NotADirectoryError, make_tree_writable then changed the file's
        # mode, and ensure_copy's repair failed with FileExistsError (F130).
        # Unlink it so the materializer can rebuild the directory.
        try:
            p.unlink()
            return True
        except OSError:
            if ignore_errors:
                return False
            raise
    try:
        shutil.rmtree(p)
        return True
    except OSError:
        pass
    make_tree_writable(p)
    retry_kwargs = ({"onexc": _rmtree_retry} if sys.version_info >= (3, 12)
                    else {"onerror": _rmtree_retry})
    try:
        shutil.rmtree(p, **retry_kwargs)
    except OSError:
        if not ignore_errors:
            raise
    # A 3.12 `onexc`/3.11 `onerror` callback that returns is treated by shutil
    # as "handled": rmtree can return normally while the tree survives. Report
    # the truth instead of unconditional success (F120).
    return not (p.exists() or p.is_symlink())


# ---- read-only evidence areas: ONE copy per root, symlinked into sandboxes ----
# raw-data/ and human-review-feedback/ are INPUTS: nothing may write them, and
# every stage sandbox needs them. Copying them into every sandbox (each round
# materializes ~10 stage sandboxes) duplicated gigabytes for nothing, so the
# sandbox's copy is a SYMLINK to the root's canonical pristine copy
# (<root>/non-revised/<area>), which is chmod-protected read-only. If the
# platform cannot create symlinks the copy path is used unchanged.
def _try_symlink_dir(target: Path, link: Path) -> bool:
    """Create `link` -> `target` as a RELATIVE directory symlink; False on failure."""
    try:
        rel = os.path.relpath(str(target), str(link.parent))
        os.symlink(rel, str(link), target_is_directory=True)
        return True
    except (OSError, NotImplementedError, AttributeError):
        return False


def make_tree_readonly(root: Path, skip_top=()) -> int:
    """Clear the write bits of a tree (never following symlinks); count entries.

    The write bits are cleared on FILES first and on DIRECTORIES last, so the
    caller can still traverse while working. A symlink is left alone (chmod
    would follow it).
    """
    changed = 0
    root = Path(root)
    if root.is_symlink():
        # `is_dir()` follows the link, and `rglob` then walks the TARGET; the
        # docstring promises no symlink is followed, but chmod cleared the write
        # bits on a foreign raw-data tree when the evidence root was a link.
        return 0
    if not root.is_dir():
        return 0
    dirs = []
    for p in [root, *sorted(root.rglob("*"))]:
        if p.is_symlink():
            continue
        try:
            if p.relative_to(root).parts[:1] and p.relative_to(root).parts[0] in skip_top:
                continue
        except (ValueError, IndexError):
            pass
        try:
            if p.is_dir():
                dirs.append(p)
                continue
            mode = stat.S_IMODE(p.lstat().st_mode)
            if mode & 0o222:
                os.chmod(p, mode & ~0o222)
                changed += 1
        except OSError as exc:
            raise OSError(f"could not protect read-only evidence at {p}: {exc}") from exc
    for d in sorted(dirs, key=lambda x: len(x.parts), reverse=True):
        try:
            mode = stat.S_IMODE(d.lstat().st_mode)
            if mode & 0o222:
                os.chmod(d, mode & ~0o222)
                changed += 1
        except OSError as exc:
            raise OSError(f"could not protect read-only evidence at {d}: {exc}") from exc
    return changed


def evidence_areas_of(dirp: Path) -> list:
    """The top-level ENABLED evidence area names present in one corpus directory.

    A `<area>.disabled` / `<area>.off` directory is INERT (README): it is never
    read as feedback or evidence, never part of the submission and never shown
    to a judge. It is therefore not an evidence area, and listing it here made
    every sandbox symlink it (F35).
    """
    out = []
    for name in EVIDENCE_DIRNAMES:
        p = Path(dirp) / name
        if p.is_dir() or p.is_symlink():
            out.append(name)
    return out


def inert_evidence_names(dirp: Path) -> list:
    """The top-level `<area>.disabled`/`.off` names under one corpus directory."""
    out = []
    try:
        for child in sorted(Path(dirp).iterdir()):
            if is_disabled_evidence_name(child.name):
                out.append(child.name)
    except OSError:
        pass
    return out


def ensure_pristine_input(ctx: Ctx, dst: Path) -> dict:
    """Materialize a sandbox's pristine input with SYMLINKED evidence areas.

    Everything else is copied (the manuscript sources are edited/copied by the
    stages); the evidence areas (raw-data/, human-review-feedback/,
    llm-review-feedback/)
    become RELATIVE symlinks to the root's canonical pristine copy -- one
    physical copy per root, no per-sandbox duplication. The canonical areas are
    chmod-protected read-only, so a write through a link fails at the filesystem
    level instead of corrupting every sandbox. Falls back to real copies when
    the platform refuses symlinks. Returns a small record for the run/print:
    {"rebuilt", "linked": [...], "copied": [...], "fallback_reason"}.
    """
    areas = evidence_areas_of(ctx.pristine)
    # An inert `<area>.disabled/` is neither linked nor copied into a sandbox
    # (copy_into skips it unconditionally); exclude it from the manifests too,
    # or every rebuild would see a permanently mismatching expected tree.
    inert = inert_evidence_names(ctx.pristine)
    excluded = set(areas) | set(inert)
    want = {name: ctx.pristine / name for name in areas}
    info = {"rebuilt": False, "linked": [], "copied": [], "fallback_reason": None}
    for name in areas:
        # The canonical copy is read-only: a write through a sandbox's link
        # fails instead of corrupting every sandbox's evidence.
        make_tree_readonly(want[name])
    ok = dst.is_dir()
    if ok:
        # The non-evidence part must match the pristine corpus exactly, and every
        # evidence area must be a link to the canonical copy.
        if not manifests_equal(
                hash_manifest(ctx.pristine, exclude_top_only=excluded),
                hash_manifest(dst, follow_dir_links=True,
                              exclude_top_only=excluded)):
            # `files` alone hid a difference inside an unreadable subtree (F112).
            ok = False
        for name in areas:
            link = dst / name
            if link.is_symlink():
                if link.resolve() != want[name].resolve():
                    ok = False
                    break
            elif link.is_dir():
                # Symlinks are unavailable: the fallback copied the area as a
                # REAL directory. Accepting it when it byte-matches the
                # canonical area makes the second call converge instead of
                # deleting and re-copying the whole input every time (F87).
                if (hash_manifest(link, follow_dir_links=True).get("files")
                        != hash_manifest(want[name]).get("files")):
                    ok = False
                    break
            else:
                ok = False
                break
    if ok:
        for name in areas:
            make_tree_readonly(dst / name)
        return info
    if any((dst / name).is_dir() and not (dst / name).is_symlink()
           for name in EVIDENCE_DIRNAMES):
        raise OSError(f"refusing to replace protected evidence copies in {dst}; "
                      "preserve the old sandbox and rebuild in a fresh one")
    if ((dst.exists() or dst.is_symlink())
            and not rmtree_force(dst, ignore_errors=True)):
        # A DANGLING symlink has exists() == False; skipping the wipe made the
        # following mkdir raise FileExistsError forever (F103). The sibling
        # rebuild helpers use the same predicate.
        raise RuntimeError(
            f"refusing to rebuild {dst}: the stale tree could not be removed, so "
            f"copying into it would merge stale content with the fresh copy")
    dst.mkdir(parents=True, exist_ok=True)
    copy_into(ctx.pristine, dst, exclude_top_only=set(areas), root=ctx.root)
    for name in areas:
        link = dst / name
        if _try_symlink_dir(want[name], link):
            info["linked"].append(name)
        else:
            copy_into(want[name], link, root=ctx.root)
            make_tree_readonly(link)
            info["copied"].append(name)
            if info["fallback_reason"] is None:
                info["fallback_reason"] = ("symlinks are unavailable on this filesystem; the "
                                           "evidence areas were copied (no space saving)")
    info["rebuilt"] = True
    return info


def _corpus_ignore(skip_aux: bool, strip_bookkeeping: bool):
    """shutil.copytree ignore-callback for a VERSION CORPUS copy."""
    def _ignore(dirpath, names):
        out = []
        # Exclude only REGULAR FILES: the manifest functions filter `is_file()`,
        # so a DIRECTORY whose name happens to look auxiliary/bookkeeping (e.g.
        # `notes.tracking-a1.docx/`) stayed in the manifest while the copy
        # dropped it, and the digest no longer described the copied corpus
        # (F062).
        def _file(name):
            full = os.path.join(dirpath, name)
            return os.path.isfile(full) and not os.path.islink(full)
        if skip_aux:
            out += [n for n in names if _is_aux_doc(n) and _file(n)]
        if strip_bookkeeping:
            out += [n for n in names if is_bookkeeping_name(n) and _file(n)]
        return out
    return _ignore


def _copy2_over_readonly(srcp, dstp, *, follow_symlinks=True):
    """`shutil.copy2` that can OVERWRITE a read-only destination entry.

    `copy_into` overwrites by name, but every sandbox `base/` carries the
    evidence areas' read-only modes (0444 files inside 0555 directories). A
    materializer re-entry -- a retry rebuilds the sandbox and the scheduler's
    next `prepare()` runs the materializer once more over the tree it just
    built -- then failed on the first such file with `EACCES`, and
    `shutil.copytree` raised its collected `shutil.Error` ("cannot materialize
    r1_a2_audit", 2026-11-29).

    Only the DESTINATION's write bit is added, and only for the duration of the
    copy: `copy2`/`copytree` re-apply the source's mode right afterwards, so the
    author's read-only protection is unchanged. A destination link is never
    chmodded through (`copy_into` refuses one before this point).
    """
    dst = os.fspath(dstp)
    parent = os.path.dirname(dst)
    widened = []
    for target, bits in ((parent, 0o700), (dst, 0o200)):
        try:
            if not target or os.path.islink(target) or not os.path.exists(target):
                continue
            mode = stat.S_IMODE(os.lstat(target).st_mode)
            if mode & 0o200:
                continue
            os.chmod(target, mode | bits)
            widened.append((target, mode))
        except OSError:
            continue
    try:
        return shutil.copy2(srcp, dstp, follow_symlinks=follow_symlinks)
    except BaseException:
        # A failed copy must not leave the widened destination writable: the
        # docstring's "only for the duration of the copy" contract covers the
        # error path too (F06).
        for target, mode in reversed(widened):
            try:
                os.chmod(target, mode)
            except OSError:
                pass
        raise


@contextlib.contextmanager
def writable_parent_for_replace(dest: Path):
    """Give `dest`'s parent the write bit an ATOMIC REPLACE needs, then restore it.

    `os.replace(tmp, dest)` needs the write bit on the PARENT, not on `dest`
    (the replace swaps the inode in). A destination inside a READ-ONLY evidence
    area (`raw-data/`, `*_review_feedback/`) is exactly that case; chmodding
    `dest` to 0o644 instead neither enables the replace nor is undone when it
    fails, so it could leave an evidence file writable (2026-11-29).
    """
    parent = Path(dest).parent
    mode = None
    try:
        pmode = stat.S_IMODE(os.lstat(parent).st_mode)
        if not pmode & 0o200:
            os.chmod(parent, pmode | 0o700)
            mode = pmode
    except OSError:
        mode = None
    try:
        yield
    finally:
        if mode is not None:
            with contextlib.suppress(OSError):
                os.chmod(parent, mode)


def copy_into(src: Path, dst: Path, exclude_top=(), skip_aux: bool = False,
              strip_bookkeeping: bool = False, normalize_mtime: bool = False,
              root: Path = None, exclude_top_only=()) -> None:
    """Copy the CONTENTS of src into dst (idempotent; overwrites files).

    root: the pipeline root that owns `src`. A top-level evidence link is
    followed only when it resolves to THIS root's canonical
    `<root>/non-revised/<area>` store (see `is_canonical_evidence_link`); a
    caller that omits it follows no evidence link at all.

    exclude_top: SCRATCH names to skip (used to keep a candidate's process
    scratch, e.g. revised/work/, out of its submission corpus). A name in this
    list is excluded as a DIRECTORY at ANY depth: a nested `supp/work/` is the
    same stage scratch as a top-level `work/`, and the revision token already
    excludes it at every depth.
    exclude_top_only: entry names to skip ONLY as the first path component. This
    is the distinct meaning `ensure_pristine_input` needs for the evidence-area
    names (`raw-data/` ...): a nested `supp/raw-data/` is ordinary submission
    content, not the root's evidence area (`evidence_area_of` recognises only a
    top-level name), so the any-depth rule above must not drop it (R02).
    skip_aux: leave out the difference-tracking auxiliaries
    ("*.tracking-<token>.<ext>" and their "*.logging-<token>.<ext>" fallbacks)
    -- set by every call that
    materializes a VERSION CORPUS (base, judge target, pin, published winner), so
    the corpus the judges score is exactly the corpus that is pinned. A raw
    sandbox copy (a read-only input) keeps every file.
    strip_bookkeeping: additionally leave out the pipeline's own mandated
    reports (CHANGELOG.md, MANUAL_STEPS.md, REVISION_REPORT.md,
    revision_report.json, DIFF_LEDGER.md, VISUAL_CHECK.md). Set by the same
    VERSION CORPUS callers: those files are written by the agent that wrote the
    version, so handing them to a judge would leak provenance and let
    self-written claims influence a relative score. The sandbox keeps them for
    the postchecks, the manual-item count and the decision report.

    An `is_non_shippable_name` file (the WSL/Windows `figS3.png:Zone.Identifier`
    stub, a `*.pyc`, a Word `~$` owner file) is carried through a CORPUS copy
    unchanged, junk included: a corpus materialized here is exactly the corpus
    the judges scored. The stage postcheck removes these files BEFORE the
    corpus digest is taken; `publish_final_clean` reports any that a package
    built by an older orchestrator still carries rather than changing judged
    bytes after the pin.
    normalize_mtime: give every copied file and directory ONE timestamp. Set by
    the VIEW builders: shutil.copy2 preserves the source mtimes, so content
    written later would otherwise carry newer timestamps than content written
    earlier -- an ordering signal the blind protocol must not hand over. Content
    hashes are unaffected.

    Symlinks are NEVER followed: a link inside a submission may point at a local
    secret outside the package, and copying its target leaked that file into the
    pristine root, sandboxes, judge views and the published package. The one
    exception is a TOP-LEVEL link to the root's CANONICAL evidence store
    (`<root>/non-revised/<area>`): a version corpus legitimately carries that
    link, and materializing it is what keeps the corpus digest equal to the
    recorded input manifest. A top-level entry merely NAMED `raw-data` does not
    qualify (`is_canonical_evidence_link`) -- its target may be any local
    directory or file. Nested links inside the area are still skipped.
    Every skipped link is named in a warning so the loss is visible instead of
    silent.
    """
    dst = Path(dst)
    # A planted destination ROOT symlink (`dst -> outside`) received every
    # copied file: `_refuse_symlinked_parent` checks the parent chain, never the
    # final component (F43). Refuse the link itself before the mkdir, and
    # re-check after it against a race.
    if dst.is_symlink():
        raise OSError(f"refusing to copy into a symlinked destination directory {dst}")
    _refuse_symlinked_parent(dst)
    dst.mkdir(parents=True, exist_ok=True)
    if dst.is_symlink():
        raise OSError(f"refusing to copy into a symlinked destination directory {dst}")
    # `_copy2_over_readonly` widens this PARENT for the write. Remember the
    # original mode and put it back when the whole copy is done: restoring it
    # per file would break creating a later subdirectory, and leaving it
    # widened silently turns a read-only evidence/output directory writable.
    _dst_mode = stat.S_IMODE(dst.lstat().st_mode)
    # `_copy2_over_readonly` widens the destination parent to let `copy2`
    # overwrite a 0444 file, and `copytree` then re-applies the SOURCE
    # directory mode; a retried materialization over an already-read-only
    # sandbox left `raw-data/` writable (0555 -> 0755). Snapshot every existing
    # destination directory and restore it after the whole copy.
    _dst_dir_modes = {}
    try:
        for _dp, _dn, _fn in os.walk(dst, followlinks=False):
            try:
                _mode = stat.S_IMODE(os.lstat(_dp).st_mode)
            except OSError:
                continue
            # Only a READ-ONLY destination mode is a contract to preserve. A
            # writable destination still takes the SOURCE mode, so a damaged
            # sandbox rebuild heals its evidence modes from the pristine copy.
            if not _mode & 0o200:
                _dst_dir_modes[Path(_dp)] = _mode
    except OSError:
        pass
    skipped = []
    skipped_special = []
    # A symlinked SOURCE ROOT was followed even though every entry inside it is
    # checked individually: `src.iterdir()` traversed the link and copied the
    # target tree (agent-writable run output is passed as `src`). Refuse it
    # unless it is this root's canonical evidence store.
    if src.is_symlink() and not (root is not None and is_canonical_evidence_link(src, root)):
        print(f"warning: skipped symlinked source directory {src} while copying -> {dst} "
              f"(a link is not package content; its target may be outside the package)",
              file=sys.stderr)
        return

    def _ignore(dirpath, names):
        out = set(_corpus_ignore(skip_aux, strip_bookkeeping)(dirpath, names) or ())
        rel = os.path.relpath(dirpath, src)
        for name in names:
            # A symlink planted at the DESTINATION was followed by copy2 (the
            # source link checks below never looked at it): refuse to write
            # through it, which would overwrite an arbitrary outside file.
            dest = dst if rel == "." else dst / rel
            if (dest / name).is_symlink():
                raise OSError(f"refusing to copy onto a symlinked destination entry {dest / name}")
            full = os.path.join(dirpath, name)
            if name in exclude_top and os.path.isdir(full) and not os.path.islink(full):
                # A NAMED DIRECTORY at ANY depth is process scratch, not corpus
                # content: `supp/work/scratch.md` used to be copied into the
                # judged corpus (and pin/published package) while the revision
                # token excluded `work/` at every depth -- the two identity
                # rules disagreed about the same file.
                out.add(name)
                continue
            if os.path.islink(full):
                skipped.append(full)
                out.add(name)
                continue
            try:
                mode = os.lstat(full).st_mode
            except OSError:
                skipped_special.append(full)
                out.add(name)
                continue
            if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                # A FIFO/socket/device is not package content. copytree raises
                # a raw shutil.Error on a named pipe and left a partially
                # built destination behind (F135); record the skip instead.
                skipped_special.append(full)
                out.add(name)
        return sorted(out)

    try:
        for entry in sorted(src.iterdir()):
            if entry.name in exclude_top or entry.name in exclude_top_only:
                continue
            if is_disabled_evidence_rel(entry.name):
                # `<evidence area>.disabled/` is inert: never carried into a
                # version corpus, a sandbox copy or a published package.
                continue
            if entry.is_symlink() and not (
                    is_evidence_rel(entry.name) and is_canonical_evidence_link(entry, root)):
                # A top-level link is followed ONLY when it is the canonical
                # `<root>/non-revised/<area>` store; the NAME alone never authorizes
                # copying an arbitrary target into a corpus, sandbox or judge view.
                skipped.append(str(entry))
                continue
            if skip_aux and entry.is_file() and _is_aux_doc(entry.name):
                # Only a FILESYSTEM FILE is an auxiliary document: a DIRECTORY with
                # an auxiliary-looking name must be copied, because the corpus
                # manifest includes its files (F062).
                continue
            if strip_bookkeeping and entry.is_file() \
                    and is_bookkeeping_name(entry.name):
                continue
            target = dst / entry.name
            if target.is_symlink():
                raise OSError(f"refusing to copy onto a symlinked destination entry {target}")
            if entry.is_dir():
                shutil.copytree(entry, target, dirs_exist_ok=True, ignore=_ignore,
                                copy_function=_copy2_over_readonly)
            elif entry.is_file():
                _copy2_over_readonly(entry, target)
            else:
                # A top-level non-regular entry cannot be copied; name it rather
                # than silently dropping it from the corpus (F135).
                skipped_special.append(str(entry))
    finally:
        # Restore the destination's original mode (see `_dst_mode` above), then
        # every directory the copy widened or restamped (F53). Deepest first so
        # a parent restored to 0555 never blocks a child's chmod.
        for _d, _m in sorted(_dst_dir_modes.items(),
                             key=lambda kv: len(kv[0].parts), reverse=True):
            try:
                if not _d.is_symlink():
                    os.chmod(_d, _m)
            except OSError:
                pass
        try:
            if not dst.is_symlink():
                os.chmod(dst, _dst_mode)
        except OSError:
            pass
    if skipped:
        print(f"warning: skipped {len(skipped)} symlink(s) while copying {src} -> {dst} "
              f"(a link is not package content; its target may be outside the package): "
              + ", ".join(sorted(str(s) for s in skipped)[:5])
              + (" ..." if len(skipped) > 5 else ""), file=sys.stderr)
    if skipped_special:
        print(f"warning: skipped {len(skipped_special)} non-regular file(s) while copying "
              f"{src} -> {dst} (a FIFO/socket/device is not package content): "
              + ", ".join(sorted(str(s) for s in skipped_special)[:5])
              + (" ..." if len(skipped_special) > 5 else ""), file=sys.stderr)
    if normalize_mtime:
        # One timestamp for the whole view (the copy just completed, so any
        # moment is honest); an mtime a judge can read is a provenance leak.
        # `stamp_tree` shares the one rule every stamper needs: never `utime`
        # through a symlink (an evidence area linked into the tree must keep
        # the SHARED store's timestamps).
        stamp_tree(dst, time.time())


def dir_matches(dst: Path, expected_files: dict) -> bool:
    """True when `dst` is a directory whose files hash exactly like expected_files."""
    # `hash_manifest` deliberately hashes a symlink ROOT as empty (it is not
    # the package the caller named), so an empty source made a destination
    # that is still a link to an outside empty directory compare equal (F20).
    if dst.is_symlink() or not dst.is_dir():
        return False
    return dict(hash_manifest(dst, follow_dir_links=True).get("files") or {}) \
        == dict(expected_files or {})


def unreadable_source_problem(manifest: dict, src: Path) -> str:
    """Why a copy source whose walk HAD GAPS is not a usable identity (or "").

    `hash_manifest` keeps the readable part of a tree and records the rest in
    `unreadable_dirs`. A caller that then compares only `files` treats a
    destination missing everything under that subtree as a MATCH: the copy is
    silently truncated and every later stage, and the judge, works from a
    package that lost files with no error anywhere (2026-11-29). The pipeline
    owns its sandboxes, but the honest answer is still to refuse: those files
    can be neither copied nor verified, and quietly widening the source's
    permissions would copy content it was deliberately hidden from.
    """
    gaps = sorted(str(g).strip("/") for g in ((manifest or {}).get("unreadable_dirs") or [])
                  if str(g).strip())
    if not gaps:
        return ""
    shown = ", ".join(gaps[:3]) + (f" (+{len(gaps) - 3} more)" if len(gaps) > 3 else "")
    return (f"the copy source {src} is not fully readable: {len(gaps)} directory(ies) "
            f"cannot be listed ({shown}), so its files stay out of the manifest and a "
            f"partial copy would be silently incomplete -- repair the permissions on "
            f"the source and re-run")


def expected_copy_files(src: Path, **kw) -> dict:
    """The source files retained by the pipeline's copy options."""
    want_manifest = hash_manifest(
        src, exclude_top=tuple(kw.get("exclude_top") or ()),
        exclude_top_only=tuple(kw.get("exclude_top_only") or ()))
    _gap = unreadable_source_problem(want_manifest, src)
    if _gap:
        # Refuse BEFORE the copy: a destination compared against a gapped
        # manifest "matches" while missing the unreadable subtree's files.
        raise RuntimeError(_gap)
    want = want_manifest.get("files") or {}
    # An inert `<area>.disabled/` is never copied (copy_into skips it
    # unconditionally), so it must not make the expected manifest mismatch.
    want = {rel: dig for rel, dig in want.items()
            if not is_disabled_evidence_rel(rel)}
    if kw.get("skip_aux"):
        want = {rel: dig for rel, dig in want.items()
                if not _is_aux_doc(Path(rel).name)}
    if kw.get("strip_bookkeeping"):
        # copy_into's ignore-callback strips a bookkeeping NAME at any depth,
        # so the expected manifest must do the same or a nested report makes
        # the copy rebuild forever.
        want = {rel: dig for rel, dig in want.items()
                if not is_bookkeeping_name(Path(rel).name)}
    return want


def ensure_copy(src: Path, dst: Path, **kw) -> bool:
    """Copy src -> dst, REBUILDING dst when it is missing or does not match src.

    Materialization has to be idempotent and self-healing: a sandbox killed in
    the middle of a copy leaves a PARTIAL input directory behind, and a plain
    "copy only when the directory does not exist" rule then froze that
    truncation in place -- the agent worked from a corpus that had silently lost
    files, the truncated state was recorded as the run's frozen input manifest,
    and no later check could see the loss (the candidate was compared against
    the truncated base). Returns True when dst had to be rebuilt.
    """
    # The destination was built WITH the caller's copy options, so the expected
    # manifest must use them too: comparing a full source manifest against a
    # copy that deliberately left `work/` (or an auxiliary/bookkeeping file)
    # out made the mismatch permanent and rebuilt the whole directory on every
    # re-entry.
    want = expected_copy_files(src, **kw)
    if dir_matches(dst, want):
        return False
    # A DANGLING symlink has exists() == False, so it was not removed and the
    # subsequent copy refused the symlinked destination forever (F103).
    if (dst.exists() or dst.is_symlink()) and not rmtree_force(dst, ignore_errors=True):
        raise RuntimeError(
            f"refusing to rebuild {dst}: the stale tree could not be removed, so "
            f"copying into it would merge stale content with the fresh copy")
    copy_into(src, dst, **kw)
    return True


def ensure_corpus_dir(ctx: "Ctx", r: int, vid: str, dst: Path) -> bool:
    """build_corpus_dir() with the same partial-copy repair (see ensure_copy).

    A source with an unreadable subtree FAILS CLOSED: comparing only the
    readable files declared a silently truncated corpus fully materialized
    (F090). A dangling destination symlink is removed like any other stale
    tree (F103).
    """
    manifest = corpus_manifest(ctx, r, vid)
    gaps = list(manifest.get("unreadable_dirs") or [])
    if gaps:
        raise RuntimeError(
            f"refusing to materialize corpus {vid} (round {r}) into {dst}: the source "
            f"has unreadable director{'y' if len(gaps) == 1 else 'ies'} "
            f"{', '.join(gaps[:5])} -- an incomplete corpus must not be staged as the "
            f"run's input")
    want = manifest.get("files") or {}
    if dir_matches(dst, want):
        return False
    if (dst.exists() or dst.is_symlink()) and not rmtree_force(dst, ignore_errors=True):
        raise RuntimeError(
            f"refusing to rebuild {dst}: the stale tree could not be removed, so "
            f"building the corpus into it would merge stale content with the fresh copy")
    build_corpus_dir(ctx, r, vid, dst)
    return True


def stamp_tree(root: Path, stamp: float) -> None:
    """Give every entry under (and including) `root` one and the same mtime.

    A symlink is NEVER stamped: `os.utime` follows it, so an evidence area
    linked into the tree (`<sandbox>/non-revised/raw-data` -> the root's
    canonical store) had the SHARED, read-only store's mtime rewritten on
    every call. The store is an input: no byte, mode or timestamp inside it may
    change (2026-11-29). A symlinked root is not the pipeline's own tree
    either, so it is not stamped at all.
    """
    root = Path(root)
    if root.is_symlink():
        return
    for p in [root, *sorted(root.rglob("*"))]:
        try:
            if p.is_symlink():
                continue
            os.utime(p, (stamp, stamp))
        except OSError:
            continue


def unique_path(base: Path) -> Path:
    """`base`, or base-2/base-3/... when that name is already taken.

    Archive names carry a UTC timestamp with SECOND resolution (the superseded
    pin/winner copies, displaced `final/` packages, stashed agent logs). Two
    operations inside the same second -- a `decide --package-winner` right after
    a `run`, or two retries of the same run -- produced the same name, and
    shutil.move() then moved the fresh archive INSIDE the existing directory
    instead of replacing it, silently nesting one archive inside another.
    """
    if not base.exists():
        return base
    for i in range(2, 1000):
        cand = base.with_name(f"{base.name}-{i}")
        if not cand.exists():
            return cand
    return base.with_name(f"{base.name}-{os.getpid()}")


def _same_file_bytes(a: Path, b: Path) -> bool:
    """True when two files carry identical bytes (size first, then a hash).

    Used where a MOVE would otherwise create a second copy of the same file
    `unique_path`-style (`publish_final_clean` holding a package's internal-note
    README outside it: a repeat decision over an unchanged package must not
    accumulate `README.md-2`). Compares content, never mtime: the two copies are
    written by different steps and their timestamps say nothing.
    """
    try:
        if a.stat().st_size != b.stat().st_size:
            return False
        return sha256_file(a) == sha256_file(b)
    except OSError:
        return False


def _pid_alive_windows(pid: int) -> bool:
    """Windows liveness probe that NEVER signals the process it tests.

    CPython's `os.kill(pid, 0)` on Windows opens the process with
    PROCESS_ALL_ACCESS and calls `TerminateProcess(handle, sig)` for every
    signal except CTRL_C_EVENT/CTRL_BREAK_EVENT, so the old probe KILLED the
    lock holder it was deciding about (F133). Open a synchronize-only handle
    instead and wait on it for zero milliseconds: the handle is signaled only
    when the process has terminated.

    Any failure opens are treated as "alive": a permission error means the
    process exists for another user, and a probe that cannot tell must never
    let a stale-lock check steal a live lock.
    """
    if pid <= 0:
        return False
    try:
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        open_process = kernel32.OpenProcess
        open_process.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        open_process.restype = ctypes.c_void_p
        wait_for_single = kernel32.WaitForSingleObject
        wait_for_single.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        wait_for_single.restype = ctypes.c_ulong
        close_handle = kernel32.CloseHandle
        close_handle.argtypes = [ctypes.c_void_p]
        close_handle.restype = ctypes.c_int
    except (ImportError, AttributeError, OSError):
        return True
    # SYNCHRONIZE is what WaitForSingleObject needs and is the least privilege
    # that answers "is it still running": the handle carries no
    # PROCESS_TERMINATE, so this probe cannot kill the process it tests.
    handle = open_process(0x1000 | 0x00100000, 0, int(pid))
    if not handle:
        err = ctypes.get_last_error()
        # ERROR_INVALID_PARAMETER: no such process. ERROR_ACCESS_DENIED: the
        # process exists but belongs to another user (still alive).
        return err != 87
    try:
        result = wait_for_single(handle, 0)
        # WAIT_OBJECT_0 (0) means the process has TERMINATED. WAIT_TIMEOUT
        # (0x102) means it is still running; any other result (WAIT_FAILED) is
        # unknown, and an unknown probe must read as alive so a live lock is
        # never stolen.
        return result != 0
    finally:
        close_handle(handle)


def pid_alive(pid: int) -> bool:
    """Is a process with this pid running (best effort, POSIX + Windows)?

    Used only to decide whether a lock file is STALE: a permission error means
    the process exists but belongs to another user, which still counts as alive.
    On Windows the POSIX `os.kill(pid, 0)` probe is replaced by a handle wait:
    that call TERMINATES the process it is asked about (F133).
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if pid > 2_147_483_647:
        # os.kill() raises OverflowError for a pid outside C long/pid_t; a
        # malformed lock file must read as stale, not abort the command.
        return False
    if os.name == "nt":
        return _pid_alive_windows(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        # A POSIX signal-0 probe that failed for any other reason cannot tell
        # us the process is gone; never steal a live lock. ProcessLookupError
        # is the ONLY dead result, matching the Windows probe's unknown=>alive
        # rule (F195).
        return True
    return True


#: Set by die() and read by main(); initialized here so a direct call in a
#: fresh module has a defined global rather than relying on p26's import order.
LAST_REFUSAL = None

#: Set by a command that FINISHED its work and wrote outputs but stopped on a
#: non-certified verdict (for example `decide` with no completed round).  main()
#: reads it instead of recording a COMMAND_REFUSED (F67).
LAST_VERDICT = None


def die(msg: str, code: int = 1):
    # Keep the refusal message for the recovery journal: `sys.exit` alone
    # carries no message, and a human reviewing a blocked run needs to know
    # what was refused and why. The recovery part reads this global; it is a
    # no-op when no session is configured.
    global LAST_REFUSAL
    LAST_REFUSAL = {"message": str(msg), "code": int(code)}
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


# ---- moved from paper_pipeline_parts/p04_utils.py to keep every ordered part under 10,000 lines ----
_MD_FRONT_MATTER_RE = re.compile(r"\A---[ \t]*\n.*?\n---[ \t]*(?:\n|\Z)", re.S)
_MD_COMMENT_RE = re.compile(r"(?s)<!--.*?-->")


def _blank_md_fences(text: str) -> str:
    """Blank CommonMark fences, length-aware and line-preserving.

    A fence is 3+ backticks or tildes and is closed only by the SAME character
    repeated at least as many times. Capturing exactly three (the old
    _MD_FENCE_RE) left a legal four-backtick block "open", and the unclosed
    pass then blanked every trailing line to EOF (F09). This is the same
    scanner count_words.py uses, so the two M19 reads agree.
    """
    lines = str(text or "").splitlines(keepends=True)
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        m = re.match(r"[ \t]{0,3}(`{3,}|~{3,})", line)
        if not m:
            out.append(line)
            i += 1
            continue
        marker = m.group(1)
        char, length = marker[0], len(marker)
        out.append("\n" * line.count("\n"))
        i += 1
        close_re = re.compile(r"[ \t]{0,3}" + re.escape(char) + "{" + str(length) +
                              r",}[ \t]*(?:\r?\n)?$")
        while i < len(lines):
            out.append("\n" * lines[i].count("\n"))
            i += 1
            if close_re.match(lines[i - 1]):
                break
        # An UNCLOSED fence runs to EOF; the loop above already blanked it.
    return "".join(out)


def _blank_indented_markdown_code(text: str) -> str:
    """Blank top-level 4-space/tab code blocks; keep the line count."""
    lines = str(text or "").split("\n")
    out, in_list, prev_blank = [], False, True
    i = 0
    while i < len(lines):
        line = lines[i]
        indented = bool(re.match(r"^(?: {4}|\t)", line))
        if indented and prev_blank and not in_list:
            while i < len(lines) and (not lines[i].strip()
                                      or re.match(r"^(?: {4}|\t)", lines[i])):
                out.append("")
                i += 1
            prev_blank = True
            continue
        out.append(line)
        if line.strip():
            if re.match(r"^ {0,3}(?:[-*+]|\d{1,3}[.)])\s+\S", line):
                in_list = True
            elif not indented:
                in_list = False
            prev_blank = False
        else:
            prev_blank = True
        i += 1
    return "\n".join(out)


def _strip_markdown_nonprose(text: str) -> str:
    """Blank Markdown code/comments/front matter (line structure preserved).

    The M19 artifact (count_words.py) and the pipeline's own length scan must
    read one text; this mirrors the script's line-preserving pass (F055).
    """
    src = str(text or "")

    def _blank(m):
        return "\n" * m.group(0).count("\n")

    src = _MD_FRONT_MATTER_RE.sub(_blank, src, count=1)
    src = _blank_md_fences(src)
    src = _blank_indented_markdown_code(src)
    src = _MD_COMMENT_RE.sub(_blank, src)
    return src


def scan_lengths_in_sources(sources: list, profile=None) -> dict:
    """Abstract/main-text word counts over [(dir, prefix, excluded_top)] sources.

    A code-side PROXY for the agents' M19 sweep: it reports what it can measure
    and says "not verified"/"skipped" where it cannot. It never gates candidate
    ranking, but an over-cap FINAL published package is reported by readiness.
    The caps and their provenance come from the venue profile: a profile without
    caps (the shipped `generic` one) yields counts with `cap: null` and
    `over_limit: false`, which is what the note and the decision report print.
    """
    prof = _as_profile(profile)
    limits = prof.length_limits()
    source = prof.length_limits_source
    # A document named for the run's OWN article type is that type's
    # manuscript: its opening salutation (a Letter to the Editor) must not
    # divert the count to the cover-letter preference.
    manuscript_names = _normalized_article_type_names(prof)
    # Which display captions this venue leaves out: figure legends always for
    # "figure-legends", table captions only when "table-captions" is named.
    # Passing the selected kinds (rather than one global caption list) keeps a
    # profile that excludes only one of them from subtracting the other.
    _excludes = set(prof.main_text_excludes())
    caption_kinds = tuple(
        kind for kind, section in (("figure", "figure-legends"),
                                   ("table", "table-captions"))
        if section in _excludes)
    overrides = corpus_source_overrides(sources)
    rows, unparsed, skipped, rendered, docs = [], [], [], [], set()
    unreadable = []
    for i, (src, prefix, excluded) in enumerate(sources):
        if not src.is_dir():
            continue
        # Multi-file LaTeX: a master .tex carries only \input/\include lines and
        # its children carry the prose. Cache every source and remember which
        # files are INCLUDED by another, so the master counts the expanded text
        # and a child is not counted a second time on its own (F36).
        tex_cache, tex_included = {}, set()
        tex_reach = {}
        src_gaps = []
        for q in _iter_tree_files(src, gaps=src_gaps):
            if q.suffix.lower() not in LENGTH_TEX_EXTS:
                continue
            qtext = read_text_bounded(q)
            if qtext is None:
                continue
            tex_cache[q.resolve()] = qtext
        # Resolve includes exactly as _tex_expand_includes() does: from the
        # directory of the MASTER being expanded, at every nesting level. The
        # old per-file `q.parent` lookup matched only a child-relative
        # convention, so a nested `\input{chapters/method}` inside
        # `chapters/intro.tex` was expanded into the master's count yet left
        # out of `tex_included`, and method.tex was counted a second time on
        # its own (F75). Each cached .tex is a potential master (the second
        # loop scans every one that is not itself included), so walk from each
        # with that master's own base.
        for master in list(tex_cache):
            base = master.parent
            pending, reachable = [(master, 0)], {master}
            while pending:
                cur, depth = pending.pop()
                if depth + 1 >= TEX_MAX_INCLUDE_DEPTH:
                    continue            # expansion stops here too (named gap)
                cur_text = tex_cache.get(cur)
                if cur_text is None:
                    continue
                for inc in TEX_INCLUDE_RE.finditer(
                        _word_rules.latex_source_text(cur_text)):
                    child = _tex_include_path(base, inc.group(1))
                    if child is None or child in reachable:
                        continue
                    reachable.add(child)
                    pending.append((child, depth + 1))
            tex_reach[master] = reachable
        # A file included only through an include CYCLE is not a child of any
        # acyclic master: both a.tex <-> b.tex are roots, never all skipped
        # (F46).
        for master, reachable in tex_reach.items():
            for child in reachable:
                if child == master:
                    continue
                if master in (tex_reach.get(child) or ()):
                    continue
                tex_included.add(child)
        for p in _iter_tree_files(src, gaps=src_gaps):
            # `_iter_tree_files` is the corpus walker: a file symlink is not
            # package content (copy_into refuses it), so a scan that followed
            # one verified a corpus the materializer never produced.
            if _is_aux_doc(p.name) or is_bookkeeping_name(p.name) \
                    or is_non_submitted_readme_name(p.name) or is_word_owner_name(p.name):
                continue
            rel = p.relative_to(src).as_posix()
            if excluded and excluded_corpus_component(rel, excluded):
                continue
            if is_code_rel(prefix + rel):
                # `code/` is not manuscript prose (see scan_captions_in_sources).
                continue
            if (prefix + rel) in overrides[i]:
                continue                      # a later source provides this path
            if is_non_manuscript_rel(rel):
                # Evidence areas and feedback/response documents are never
                # counted against the article's word limits (M19 measures the
                # submission's abstract, body and cover letter only).
                continue
            doc = prefix + rel
            ext = p.suffix.lower()
            role = package_document_role(doc, manuscript_names)
            try:
                declared = declared_document_role(doc)
            except NameError:
                declared = ()
            if role in ("supp", "other") or (declared and role not in ("main", "cover")):
                skipped.append(doc)         # supplementary/attachment text is not under the article caps
                continue
            lines, caption_spans, abstract_end = None, [], None
            if ext in LENGTH_DOCX_EXTS:
                # Frontiers' counting source excludes the CONTENTS of tables and
                # boxes; a profile that says so must not count cell paragraphs
                # as main text (F08).
                paras = _docx_paragraphs(p, include_tables="table-contents" not in _excludes)
                if paras is None:
                    unparsed.append(doc)
                    continue
                lines = paras
                # A wrapped DOCX legend is usually split over several
                # paragraphs. `_caption_units` sees one paragraph at a time, so
                # only its first line was excluded and the continuation was
                # charged to the article cap (F04). The line-oriented reader
                # merges continuations with the SAME rules the text extractor
                # uses.
                caption_spans = [(a, b) for _, _, a, b
                                 in _caption_units_from_lines(paras, with_spans=True,
                                                              kinds=caption_kinds)]
            elif ext in LENGTH_TEX_EXTS:
                if p.resolve() in tex_included:
                    skipped.append(doc)     # counted in the master that includes it
                    continue
                text = tex_cache.get(p.resolve())
                if text is None:
                    # The cache loop skips a .tex whose read_text_bounded()
                    # returned None; the old "" default then counted that
                    # unreadable manuscript as an EMPTY source within every
                    # cap. An unreadable source is a NAMED gap, exactly like
                    # the .md/.txt branch below (F103).
                    unparsed.append(doc)
                    continue
                expanded = _tex_expand_includes(text, p.parent, source=p)
                for inc in TEX_INCLUDE_RE.finditer(expanded):
                    unparsed.append(f"{doc}: unresolved include {inc.group(1)}")
                lines, caption_spans, abstract_end = _tex_length_scan(expanded)
            elif ext in LENGTH_TEXT_EXTS:
                text = read_text_bounded(p)
                if text is None:
                    # An unreadable manuscript source is a NAMED gap, not an
                    # empty rendering (F65).
                    unparsed.append(doc)
                    continue
                if ext in (".md", ".markdown"):
                    # The M19 artifact (count_words.py) already blanked code,
                    # HTML comments and front matter; counting them here made
                    # the gate and the artifact disagree (F055).
                    text = _strip_markdown_nonprose(text)
                lines = text.splitlines()
                caption_spans = [(a, b) for _, _, a, b
                                 in _caption_units_from_lines(lines, with_spans=True,
                                                              kinds=caption_kinds)]
            elif ext in LENGTH_UNPARSED_EXTS:
                unparsed.append(doc)
                continue
            elif ext in LENGTH_RENDERED_EXTS:
                skipped.append(doc)         # a rendering, not an editable source
                rendered.append(doc)
                continue
            else:
                continue
            is_cover = ((role == "cover") if declared
                        else _is_cover_letter_lines(lines, p.name, manuscript_names))
            if is_cover:
                docs.add(doc)
                rows.append(_cover_letter_row(lines, doc, limits=limits, profile=prof))
                continue
            whole_doc_as_main = (role == "main") if declared else bool(
                _name_is_article_type_manuscript(p.name, manuscript_names))
            found = _length_rows_for_lines(lines, doc, caption_spans=caption_spans,
                                           abstract_end=abstract_end, limits=limits,
                                           counting=prof.counting,
                                           whole_doc_as_main=whole_doc_as_main)
            if not found:
                skipped.append(doc)
                continue
            docs.add(doc)
            rows.extend(found)
        # An unreadable subdirectory hides its documents from the walk; name it
        # so the note can tell "no manuscript" from "nothing readable" (F049).
        unreadable.extend(prefix + g for g in src_gaps)
    over = [r for r in rows if r["over_limit"]]
    return {"limits": limits, "counting": prof.counting, "source": source,
            "venue": prof.id,
            "rows": rows, "count": len(rows), "over_limit": over,
            "unparsed": sorted(set(unparsed)), "skipped": sorted(set(skipped)),
            "rendered": sorted(set(rendered)),
            "needs_manual": sorted(set(rendered)) if not rows else [],
            "documents": sorted(docs), "checked": bool(rows),
            "unreadable_dirs": sorted(set(unreadable))}


# ---- moved from paper_pipeline_parts/p06_postchecks.py to keep every ordered part under 10,000 lines ----
def mcp_server_spec(name: str) -> dict:
    """{command, args} for one configured MCP server, {} when unreadable.

    The operator's own `~/.codex/config.toml` entry is the authority (same
    regex-scoped read as `mcp_server_configured`): the orchestrator must drive
    EXACTLY the server the agent sessions are configured with.
    """
    text = read_text_bounded(codex_config_path())
    if text is None:
        return {}
    quoted = re.escape(name)
    # A legal trailing comment (`[mcp_servers.x] # note`) does not unconfigure
    # the server: with `\]\s*$` the header never matched, so a configured server
    # probed as absent.
    header = re.compile(r"^\s*\[\s*mcp_servers\s*\.\s*(?:\"" + quoted + r"\"|'"
                        + quoted + r"'|" + quoted + r")\s*\]\s*(?:#.*)?$", re.MULTILINE)
    # The header itself is a line of TOML STRUCTURE: a `[mcp_servers.x]` line
    # inside another entry's multi-line string does not configure a server. The
    # mask keeps every offset, so the body slice still indexes the real text.
    m = _toml_header_search(header, text)
    if not m:
        return {}
    rest = text[m.end():]
    # The entry's body ends at the next table header, and its keys are found by
    # a line regex -- but neither a header nor a key can legally live inside a
    # TOML string or comment. Mask those bodies first (same length, same
    # offsets) so an `args` value carrying a `command = "evil"` line is not
    # read as the executable (F011), and a `[section]` line inside that string
    # does not truncate the body and hide the real `command`.
    masked_rest = _toml_unquoted_mask(rest)
    nxt = re.search(r"^\s*\[", masked_rest, re.MULTILINE)
    body = rest[:nxt.start()] if nxt else rest
    keys = masked_rest[:nxt.start()] if nxt else masked_rest
    cm = re.search(r"^[ \t]*command[ \t]*=[ \t]*", keys, re.MULTILINE)
    if not cm:
        return {}
    got = _toml_string_at(body, cm.end())
    if got is None or not got[0].strip():
        return {}
    # The TOML basic string decodes its escapes: `command = "C:\\Program
    # Files\\node.exe"` names `C:\Program Files\node.exe`, and the raw
    # `C:\\Program Files\\node.exe` never started on Windows.
    command = os.path.expanduser(got[0])
    args = []
    am = re.search(r"^\s*args\s*=\s*", keys, re.MULTILINE)
    if am:
        raw = _toml_array_at(body, am.end())
        if raw is None:
            # The `args` KEY is present but its value is not a readable TOML
            # array (an unterminated array, `args = "server.js"`, a malformed
            # quote). That is UNREADABLE, never "configured with no arguments":
            # leaving `args` empty launched the server with no argv at all --
            # the silent wrong configuration the block below claims to prevent
            # (F113). The `_toml_array_values` failure path returns {} for the
            # same reason.
            return {}
    else:
        raw = None
    if raw is not None:
        values = _toml_array_values(raw)
        if values is None:
            # A malformed entry is UNREADABLE, never "configured with no
            # arguments": `json.loads` alone rejects TOML's own literal strings
            # (`args = ['a']`) and TOML's trailing comma (`["a", "b",]`), and
            # the old `except ValueError: args = []` then launched the server
            # with no argv at all -- the silent wrong configuration
            # `_toml_array_at` exists to prevent. Returning {} makes the caller
            # report the entry instead of using it half-read.
            return {}
        args = values
    spec = {"command": command, "args": args}
    # `scripts/README-codex-mcp.md` lists command,args,env,cwd as the SAME
    # fields in a Codex MCP entry. Dropping env/cwd launched the orchestrator's
    # server with the pipeline's environment and working directory instead of
    # the operator's configured one (F28).
    wm = re.search(r"^[ \t]*cwd[ \t]*=[ \t]*", keys, re.MULTILINE)
    if wm:
        cwd_got = _toml_string_at(body, wm.end())
        if cwd_got is None:
            return {}
        spec["cwd"] = os.path.expanduser(cwd_got[0])
    em = re.search(r"^[ \t]*env[ \t]*=[ \t]*", keys, re.MULTILINE)
    if em:
        raw_env = _toml_inline_table_at(body, em.end())
        env_values = _toml_inline_table_values(raw_env) if raw_env is not None else None
        if env_values is None:
            return {}                   # a malformed env block: unreadable entry
        spec["env"] = env_values
    if "env" not in spec:
        # TOML also allows a subtable form: `[mcp_servers.<name>.env]` followed
        # by `KEY = "value"` lines. It configures the same field, so ignoring it
        # would keep launching with the pipeline's environment.
        env_header = re.compile(
            r"^\s*\[\s*mcp_servers\s*\.\s*(?:\"" + quoted + r"\"|'"
            + quoted + r"'|" + quoted + r")\s*\.\s*env\s*\]\s*(?:#.*)?$",
            re.MULTILINE)
        # The header is TOML STRUCTURE, exactly like the main entry's header:
        # search the unquoted mask so a `[mcp_servers.<name>.env]` line inside
        # another entry's multi-line string is not read as a real subtable.
        # The mask keeps every offset, so the body slice below indexes the real
        # text (F119).
        eh = _toml_header_search(env_header, text)
        if eh:
            rest_env = text[eh.end():]
            masked_env = _toml_unquoted_mask(rest_env)
            next_hdr = re.search(r"^\s*\[", masked_env, re.MULTILINE)
            env_body = rest_env[:next_hdr.start()] if next_hdr else rest_env
            values = {}
            i, n = 0, len(env_body)
            while i < n:
                while i < n and env_body[i] in " \t\r\n":
                    i += 1
                if i >= n:
                    break
                if env_body[i] == "#":
                    nl = env_body.find("\n", i)
                    i = n if nl < 0 else nl + 1
                    continue
                if env_body[i] in "\"'":
                    key_got = _toml_string_at(env_body, i)
                    if key_got is None:
                        return {}
                    key, i = key_got
                else:
                    m = re.match(r"[A-Za-z0-9_.\-]+", env_body[i:])
                    if not m:
                        return {}
                    key, i = m.group(0), i + len(m.group(0))
                while i < n and env_body[i] in " \t":
                    i += 1
                if i >= n or env_body[i] != "=":
                    return {}
                i += 1
                while i < n and env_body[i] in " \t":
                    i += 1
                if i < n and env_body[i] in "\"'":
                    val_got = _toml_string_at(env_body, i)
                    if val_got is None:
                        return {}
                    value, i = val_got
                    while i < n and env_body[i] in " \t":
                        i += 1
                    if i < n and env_body[i] == "#":
                        nl = env_body.find("\n", i)
                        i = n if nl < 0 else nl
                    if i < n and env_body[i] not in "\r\n":
                        return {}
                else:
                    j = env_body.find("\n", i)
                    end = n if j < 0 else j
                    raw_val = env_body[i:end]
                    value = raw_val.split("#", 1)[0].strip()
                    i = end
                values[key] = value
            spec["env"] = values
    return spec


# ---- moved from paper_pipeline_parts/p07_stage_quality_journal.py to keep every ordered part under 10,000 lines ----
def m30_hierarchy_problems(sb: Path, frozen_all, pkg: str = "") -> tuple:
    """(errs, warns) for the M30 source-hierarchy reconciliation record.

    The evidence is the stage's own seeded ledger: every row disposed means the
    revision looked at the written value AND its producer, so an empty
    disposition cell means the comparison the finding rests on was never
    recorded (rule E12).

    WHERE THE ROWS LIVE was ambiguous and cost the 2026-11-01 revise arm its
    second attempt. The seed is `work/<name>` in the SANDBOX (`decide` writes it
    next to PROMPT.md), but the stage's deliverables are all under the package,
    so one reviser disposed `revised/work/<name>` (53/53 rows answered) while
    the postcheck read the untouched sandbox copy and failed it on "53 of 165
    ... EMPTY". The check therefore reads BOTH copies and judges the disposed
    one; a run that answered either copy did the work. The message names which
    copy was read.

    The old message also reported `len(block_problems)` as "N undisposed
    row(s)" and then pasted 80 characters of the first problem into it,
    truncated mid-word, producing
      "still carries 1 undisposed row(s) (53 of 165 row(s) have an EMPTY
       disposition cell (every seeded row must be dispos)"
    -- a count of problems labelled as a count of rows, an unbalanced
    parenthesis and a cut word, which is what reached the operator's log.
    """
    m30_ids = [str(f.get("id") or "").strip() for f in frozen_all
               if str(f.get("check") or "").strip().upper() == "M30"]
    errs, warns = [], []
    if not m30_ids:
        return errs, warns
    candidates = []
    if pkg:
        package_copy = Path(sb) / pkg / M30_HIERARCHY_REL
        if package_copy.is_file():
            candidates.append((f"{pkg}/{M30_HIERARCHY_REL}", package_copy))
    sandbox_copy = Path(sb) / M30_HIERARCHY_REL
    if sandbox_copy.is_file():
        candidates.append((M30_HIERARCHY_REL, sandbox_copy))
    if not candidates:
        looked_for = ([f"{pkg}/{M30_HIERARCHY_REL}"] if pkg else []) + [M30_HIERARCHY_REL]
        warns.append(f"the frozen review carries {len(m30_ids)} M30 source-hierarchy "
                     f"finding(s) but no {' or '.join(looked_for)} exists: rule E12 requires the "
                     f"written side to be aligned with the authoritative producer, with the "
                     f"reconciling reason recorded")
        return errs, warns
    judged, judged_state, judged_score, states = None, None, None, {}
    for label, path in candidates:
        try:
            state = _m30_ledger_state(path)
        except Exception as e:                                      # noqa: BLE001
            warns.append(f"{label}: could not be read ({type(e).__name__}: {e}); the M30 rows "
                         f"there stay unverified")
            continue
        states[label] = state
        # The DISPOSED copy is the reviser's answer: a stale seed left empty
        # beside a filled package copy is not a defect (and the reverse is the
        # case this check was written for). Ordering: a copy that still holds
        # seeded candidate rows is evidence of the check; one with none (an
        # empty or unparsed file) must never beat it just because it has nothing
        # left to report. Among copies that hold such rows, the one with the
        # fewest empty dispositions wins (a tie keeps the package copy, listed
        # first).
        score = (0 if state["actionable"] else 1, state["empty"])
        if judged_score is None or score < judged_score:
            judged, judged_state, judged_score = label, state, score
    if judged_state is None:
        return errs, warns
    sandbox_state = states.get(M30_HIERARCHY_REL)
    if (judged != M30_HIERARCHY_REL and sandbox_state
            and sandbox_state["actionable"]
            and sandbox_state["empty"] == sandbox_state["actionable"]):
        # The reviser answered the package copy and left the seed in place. That
        # is accepted (the work is done), but the record should say which copy
        # was judged so nobody reads the untouched seed as the evidence.
        warns.append(f"{judged} was judged; the sandbox seed {M30_HIERARCHY_REL} is still "
                     f"undisposed ({sandbox_state['empty']} of "
                     f"{sandbox_state['actionable']} row(s) EMPTY)")
    if not judged_state["readable"]:
        # A zero-byte, unreadable or table-less ledger is missing EVIDENCE, not
        # a clean ledger: the old all-zero state returned no error and silently
        # removed the gate (F02).
        errs.append(
            f"{judged} exists but carries no readable M30 table (zero-byte, over the byte "
            f"budget, a symlink/non-regular file, or no markdown table): the source-hierarchy "
            f"reconciliation is unverified. Restore the seeded table and dispose every row.")
        return errs, warns
    if judged_state.get("truncated"):
        warns.append(
            f"{judged}: {judged_state['truncated']} M30 truncation coverage-gap "
            f"row(s) record omitted producers/rows; the M30 comparison is "
            f"incomplete and those rows stay an unable coverage gap")
    actionable, empty = judged_state["actionable"], judged_state["empty"]
    # ROW IDENTITY: a candidate copy that drops seeded rows cannot pass on the
    # strength of the one row it kept. The old score compared only
    # (has actionable rows, empty count), so a one-row package copy with a
    # filled disposition beat a full seed with three empty rows and the gate
    # reported nothing (F01). The reference is the identity PIN the orchestrator
    # wrote BESIDE the sandbox, not the live seed file -- that file is also the
    # documented answer ("dispose every seeded row in place"), so a rewrite of it
    # (or of both it and the ledger) used to pass the check it was supposed to
    # fail (R04/F39). The live sandbox seed is the fallback only for a
    # PROMPT-less unit fixture.
    # Compare MULTISETS (Counter), not sets: two seeded rows can share one
    # identity, and a set made deleting one of two identical copies invisible
    # (F03). The sibling `seeded_identity_problems` (p29) already compares
    # counters for the same reason.
    judged_counts = Counter(judged_state["rows"])
    reference_rows, reference_available, reference_label = _m30_seed_reference_state(sb)
    if not reference_available:
        if (Path(sb) / "PROMPT.md").is_file():
            # Every real session sandbox carries PROMPT.md, and the seed pin is
            # written beside it. If the pin is gone/unreadable the identity
            # check CANNOT run: report that instead of silently trusting the
            # agent-writable live copy (F39).
            errs.append(
                f"{judged}: the M30 seed reference {reference_label} is missing, "
                f"unreadable or carries no hierarchy rows, so the seeded row identities "
                f"cannot be checked. Restore the evidence pin (or re-run the stage): "
                f"the identity check is not skipped.")
            reference_rows = []
        else:
            # A unit fixture / legacy sandbox without an evidence pin: fall back
            # to the live sandbox seed (the pre-R04 behaviour).
            reference_rows = (sandbox_state["rows"]
                              if (judged != M30_HIERARCHY_REL and sandbox_state
                                  and sandbox_state["readable"]) else [])
            reference_label = M30_HIERARCHY_REL
    reference_counts = Counter(reference_rows)
    dropped = sorted((reference_counts - judged_counts).elements())
    if dropped:
        errs.append(
            f"{judged} is missing {len(dropped)} of the {len(reference_rows)} seeded M30 "
            f"row(s) recorded in {reference_label} that name a candidate producer: "
            f"{len(dropped)} seeded row(s) were DROPPED instead of disposed (including "
            f"duplicate seeded identities). Copy every seeded row into the answer and "
            f"dispose it in place (`OK -- ...` / `contradiction -- ...` / "
            f"`unable — ...`).")
    if actionable and empty == actionable:
        # None of the rows that actually need a comparison was disposed: the
        # check was not run at all, not merely left one row short. Fail the
        # attempt (the retry prompt carries this message) instead of accepting
        # the warning the evaluation run ignored.
        errs.append(
            f"{judged} still carries {empty} of {actionable} seeded row(s) with a candidate "
            f"producer whose disposition cell is EMPTY: an M30 finding's fix must record the "
            f"producer it reconciled against (rule E12). Dispose every such row in place -- "
            f"`OK -- <the reconciling reason>`, `contradiction -- <finding id>` or "
            f"`unable — <what is missing>` -- in the ledger you were given.")
    else:
        # EVERY block problem is now an ERROR, not a warning: an empty or
        # boilerplate disposition recorded no comparison, and the gate exists to
        # enforce exactly that (F03). The old code downgraded boilerplate to a
        # warning and never looked at an arbitrary non-empty cell at all.
        detail = "; ".join(str(p) for p in judged_state["block_problems"][:3])
        if judged_state["block_problems"]:
            more = len(judged_state["block_problems"]) - 3
            errs.append(
                f"{judged}: {len(judged_state['block_problems'])} disposition problem(s) -- "
                f"{detail}" + (f" (and {more} more)" if more > 0 else "")
                + ". Every seeded row needs its own disposition: `OK -- <the reconciling "
                  "reason>`, `contradiction -- <finding id>` or `unable — <what is missing>`.")
        if judged_state["bad_dispositions"]:
            quotes = "; ".join(repr(x[:80]) for x in judged_state["bad_dispositions"][:3])
            errs.append(
                f"{judged}: {len(judged_state['bad_dispositions'])} non-empty disposition "
                f"cell(s) do not use the documented shape ({quotes}): an arbitrary value is "
                f"not a recorded comparison. Use `OK -- ...`, `contradiction -- ...` or "
                f"`unable — ...`.")
    return errs, warns


# ===========================================================================
# Helpers split out of `p04_utils.py`, `p06_postchecks.py` and
# `p07_stage_quality_journal.py` when those parts crossed the repository's
# 10,000-line limit. The parts are executed in filename order into the same
# globals, so these functions see every earlier constant/helper, and every
# caller sees them once all parts have loaded.
# ===========================================================================

# ---------------------------------------------------------------------------
# Split out of `p04_utils.py`: the Zotero field-continuity gate.
# ---------------------------------------------------------------------------


def zotero_field_continuity_check(base_dir: Path, out_dir: Path, label: str,
                                  errs: list, warns: list) -> dict:
    """Every Zotero field of `base_dir` must survive into the version in `out_dir`.

    The stage gate for every agent that produces a DOCX. A version may ADD a
    field, EDIT a field (same citationID, changed item data/result) and DELETE
    a field together with its visible citation text; it may never delete every
    live field at once, leave a field malformed (an unterminated begin, a
    stray field char, unparseable citation JSON, a missing/duplicate
    citationID), or replace a field by its plain-text result. A failure is an
    attempt error, so the retry policy hands the session another go with the
    exact fields it has to restore.

    Documents are paired by their version-token-free basename, so
    `...-mainText-181c700.docx` matches `...-mainText-<newtoken>.docx`. A
    document the agent did not deliver at all is left to the document-set /
    backfill layer, which restores the base bytes itself.
    """
    mod = _format_module()
    rep = {"label": label, "checked": 0, "documents": [], "errors": 0, "warnings": 0,
           "fields_before": 0, "fields_after": 0, "deleted": [], "plain_text": []}
    if mod is None or not hasattr(mod, "zotero_report_for_docx"):
        rep["skipped"] = f"{DOCX_FORMAT_MODULE} carries no field inventory"
        return rep
    if not (base_dir.is_dir() and out_dir.is_dir()):
        rep["skipped"] = "the base or the output directory is missing"
        return rep
    if errs is None:
        errs = []
    def doc_map(root: Path, gaps: list) -> tuple:
        """({pairing key: path}, collisions) for one side of the comparison.

        The version-token-free key pairs `manuscript-0x4f3a9c1dead0.docx` with
        `manuscript.docx`, but two DIFFERENT documents can strip to one key
        (`appendix-a.docx` / `appendix-b.docx`): the dict comprehension kept
        only the last, so one document was never field-checked at all. The
        collision is reported instead of being silent.
        """
        out, seen = {}, {}
        for p in _fmt_corpus_files(root, gaps):
            key = _docx_field_key(p.relative_to(root).as_posix())
            seen.setdefault(key, []).append(p)
            out[key] = p
        clashes = {k: v for k, v in seen.items() if len(v) > 1}
        return out, clashes

    base_gaps, out_gaps = [], []
    base_docs, base_clash = doc_map(base_dir, base_gaps)
    out_docs, out_clash = doc_map(out_dir, out_gaps)
    rep["unreadable_dirs"] = {"base": sorted(set(base_gaps)),
                              "output": sorted(set(out_gaps))}
    if base_gaps or out_gaps:
        # A DOCX under an unreadable directory is invisible to the walk. The
        # continuity report must name it: otherwise it claims every document was
        # field-checked while one was never opened (F107).
        for _side, _gaps in (("base", base_gaps), ("output", out_gaps)):
            for _gap in sorted(set(_gaps)):
                _msg = (f"ZOTERO FIELD CONTINUITY: the {_side} directory {_gap!r} "
                        f"could not be read; its DOCX documents were NOT "
                        f"field-checked")
                warns.append(_msg)
                rep["warnings"] += 1
                # A skipped subsection is NOT a clean check: this gate fails only
                # on rep["errors"], so a warning alone let an unreadable base
                # directory pass the hard field gate with 0 errors (F063).
                errs.append(_msg)
                rep["errors"] += 1
    for side, clashes in (("base", base_clash), ("output", out_clash)):
        for key, paths in sorted(clashes.items()):
            warns.append(f"ZOTERO FIELD CONTINUITY: two {side} documents pair to one key "
                         f"({key!r}): {', '.join(p.name for p in paths)}; only "
                         f"{max(paths).name} is compared -- "
                         f"rename them so their names differ by more than a version token")
            rep["warnings"] += 1
    if not base_docs:
        if base_gaps:
            # Do not report "carries no DOCX" for a tree whose DOCX documents
            # were merely unreadable: that misstates the cause (F063).
            rep["skipped"] = ("the base's DOCX documents could not be read: "
                              + ", ".join(sorted(set(base_gaps))))
        else:
            rep["skipped"] = "the base carries no DOCX"
        return rep
    pairs = [(base_docs[k], out_docs[k]) for k in sorted(set(base_docs) & set(out_docs))]
    # A pairing-key collision (`appendix-a.docx` / `appendix-b.docx`) leaves one
    # of the documents out of the comparison entirely (the key maps to a single
    # path). Pair every colliding document whose counterpart carries the same
    # name, so a field deleted or garbled in the shadowed file is still caught;
    # the collision warning above still names the group.
    paired = {(b.resolve(), o.resolve()) for b, o in pairs}
    for key in sorted(set(base_clash) & set(out_clash)):
        for base in sorted(base_clash[key]):
            cand = [o for o in out_clash[key]
                    if o.name.lower() == base.name.lower()
                    and not any(p[0] == base.resolve() for p in paired)
                    and not any(p[1] == o.resolve() for p in paired)]
            if len(cand) == 1:
                pairs.append((base, cand[0]))
                paired.add((base.resolve(), cand[0].resolve()))
    rest_base = [base_docs[k] for k in sorted(base_docs) if k not in out_docs]
    rest_out = [out_docs[k] for k in sorted(out_docs) if k not in base_docs]
    # A stage may rename a document (a template stage hands back the template's
    # own file name). Exact name wins, then a unique document role, then the
    # sole remainder; a document the stage did not deliver at all is left to
    # the document-set/backfill layer, which restores the base bytes itself.
    for base in list(rest_base):
        exact = [o for o in rest_out if o.name.lower() == base.name.lower()]
        role = package_document_role(base.relative_to(base_dir).as_posix())
        # `docx_document_role` returns "main" for EVERY unrecognized name, so a
        # role of "main" cannot tell an explicit main manuscript from a deleted
        # `appendix.docx`. Pairing on it made a deletion look like a rename and
        # compared the wrong documents (F115); "main" renames are handled by
        # the sole-remainder fallback below.
        cands = exact or ([o for o in rest_out
                           if role and role != "main"
                           and package_document_role(o.relative_to(out_dir).as_posix()) == role] if role else [])
        if len(cands) == 1:
            pairs.append((base, cands[0]))
            rest_out.remove(cands[0])
            rest_base.remove(base)
    if len(rest_base) == 1 and len(rest_out) == 1:
        pairs.append((rest_base[0], rest_out[0]))
    for base, out in pairs:
        before = mod.zotero_report_for_docx(base)
        after = mod.zotero_report_for_docx(out)
        cont = mod.zotero_field_continuity_problems(before, after)
        rel = out.relative_to(out_dir).as_posix()
        entry = {"file": rel, "baseline": base.relative_to(base_dir).as_posix(),
                 "fields_before": cont["baseline_fields"], "fields_after": cont["output_fields"],
                 "errors": cont["errors"], "warnings": cont["warnings"],
                 "deleted": cont["deleted"], "added": cont["added"], "edited": cont["edited"],
                 "plain_text": cont["plain_text"]}
        rep["checked"] += 1
        rep["fields_before"] += cont["baseline_fields"]
        rep["fields_after"] += cont["output_fields"]
        for msg in cont["errors"]:
            if not cont["plain_text"]:
                msg += (" -- restore the whole complex field (begin -> instrText -> separate -> "
                        "result -> end) from the base version, or delete the citation text with "
                        "it; see the $zotero-use DOCX reference")
            errs.append(f"ZOTERO FIELD CONTINUITY: {rel}: {msg}")
            rep["errors"] += 1
        rep["plain_text"].extend(cont["plain_text"])
        for msg in cont["warnings"]:
            warns.append(f"ZOTERO FIELD CONTINUITY: {rel}: {msg}")
            rep["warnings"] += 1
        rep["deleted"].extend(cont["deleted"])
        rep["documents"].append(entry)
    return rep


# ---------------------------------------------------------------------------
# Split out of `p06_postchecks.py`: the prior-audit observation readers.
# `PRIOR_AUDIT_ID_RE` stays in p06; the globals are shared at call time.
# ---------------------------------------------------------------------------


def _prior_audit_is_divider(cells) -> bool:
    """True for a markdown table's `|---|:--:|` divider row."""
    cells = [str(c or "").strip() for c in (cells or [])]
    # `_split_table_cells` keeps the empty cells outside the outer pipes.
    while cells and not cells[0]:
        cells.pop(0)
    while cells and not cells[-1]:
        cells.pop()
    return bool(cells) and all(re.fullmatch(r":?-{1,}:?", c) for c in cells)


def prior_audit_observation_lines(text: str) -> list:
    """The observation lines of `prior_audit/UNRESOLVED.md`, in file order.

    The recorded format is ONE line per observation (location + re-runnable
    evidence). Headings, blank lines, table separators and fenced blocks are
    structure, not observations; a leading list marker or number is stripped so
    the same observation yields the same text across rounds.

    A record written as a markdown TABLE is still a record: every data row of
    every `|` block is one observation. Skipping every line that starts with
    `|` (the old rule) returned [] for a table-form handoff, so the whole
    prior-audit record vanished from the convergence gate (F120).
    """
    rows, fence, table = [], None, []

    def flush_table() -> None:
        block, table[:] = list(table), []
        if not block:
            return
        cells_list = [_split_table_cells(line) for line in block]
        if len(cells_list) >= 2 and _prior_audit_is_divider(cells_list[1]):
            for cells in cells_list[2:]:
                row = " ".join(" ".join(str(c or "").split()) for c in cells).strip()
                if row and set(row) - set("| -:"):
                    rows.append(row)
            return
        # No divider: not a GFM table, but every `|` line still carries content.
        # Treat the lines as prose rather than dropping them silently.
        for line in block:
            s = re.sub(r"^(?:[-*+]\s+|\d+[.)]\s+)", "", line).strip()
            if s and set(s) - set("| -:"):
                rows.append(s)

    for line in str(text or "").splitlines():
        s = line.strip()
        m = re.match(r"^(`{3,}|~{3,})", s)
        if fence is not None:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
            continue
        if m:
            flush_table()
            fence = m.group(1)
            continue
        if s.startswith("|"):
            table.append(s)
            continue
        flush_table()
        if not s or s.startswith("#") or set(s) <= set("-:| "):
            continue
        s = re.sub(r"^(?:[-*+]\s+|\d+[.)]\s+)", "", s).strip()
        if s:
            rows.append(s)
    flush_table()
    return rows


def _prior_audit_index_rows(path: Path) -> list:
    """[(id, observation)] of the staged indexed view (`OBSERVATIONS.md`)."""
    out = []
    for block in parse_markdown_blocks(path):
        header = [str(h or "").strip().lower() for h in block["header"]]
        if "id" not in header:
            continue
        text_col = next((h for h in header if h in ("observation", "text", "line", "detail")), None)
        if text_col is None:
            continue
        for row in block["rows"]:
            oid = str(row.get("id") or "").strip().upper()
            if not PRIOR_AUDIT_ID_RE.fullmatch(oid):
                continue
            text = " ".join(str(row.get(text_col) or "").split())
            out.append((oid, text))
    return out


def prior_audit_observation_ids(sb: Path) -> list:
    """[(id, observation)] for the staged prior-audit record.

    `[]` when no record was staged. `None` when a staged record EXISTS but
    cannot be read (permissions, a link/FIFO, an over-budget file): that is
    UNKNOWN, not "the audit observed nothing", exactly as `prior_proposal_ids()`
    treats an unreadable prior-round file. An unreadable `UNRESOLVED.md` used to
    return [] and the disposition gate passed vacuously (F120).
    """
    dirp = Path(sb) / "prior_audit"
    # The indexed read-only view p05 stages is the authoritative id list (it is
    # what the review is told to cite), so prefer it when it is readable.
    idx = dirp / "OBSERVATIONS.md"
    p = dirp / "UNRESOLVED.md"

    def _staged_irregular(path: Path) -> bool:
        """True for a lexically present entry that is not a regular file.

        A directory, FIFO or symlink (including a BROKEN one, where exists() is
        false) is staged content that cannot be read -- UNKNOWN, never "no
        record staged" (F011).
        """
        try:
            st = path.lstat()
        except FileNotFoundError:
            return False
        except OSError:
            return True
        return not stat.S_ISREG(st.st_mode)

    if _staged_irregular(idx) or _staged_irregular(p):
        return None
    if idx.is_file():
        rows = _prior_audit_index_rows(idx)
        if rows:
            return rows
    if p.is_file():
        text = read_text_bounded(p)
        if text is None:
            return None
        return [(f"AU-OBS-{i:03d}", line)
                for i, line in enumerate(prior_audit_observation_lines(text), 1)]
    if idx.is_file():
        return None
    return []


# ---------------------------------------------------------------------------
# Split out of `p07_stage_quality_journal.py`: the self-check helpers.
# ---------------------------------------------------------------------------


def _usable_deliverable(p: Path) -> bool:
    """Is this file worth ADOPTING into its canonical path?

    Non-empty, and (for JSON) parseable: a truncated file moved into place would
    only turn a "missing" failure into a "malformed" one, and the rescue exists
    to preserve work, not to shuffle garbage.
    """
    try:
        if p.is_symlink() or not p.is_file() or p.stat().st_size == 0:
            return False
    except OSError:
        return False
    if p.suffix.lower() == ".json":
        return read_json(p, revive=False, lenient=True) is not None
    return True


def _selfcheck_artifact_policy(sb: Path) -> str:
    """The artifact policy the sandbox's enclosing run root recorded.

    The pre-flight has no `Ctx`; it must read the same recorded policy the
    postcheck's `strict_dispositions(ctx)` reads, or the two disagree (F113).
    A sandbox outside a run root keeps the documented default (`on`).
    """
    root = _enclosing_run_root(sb)
    if root is not None:
        cfg = read_json(root / "pipeline_config.json", revive=False, lenient=True)
        if isinstance(cfg, dict):
            raw = str(cfg.get("artifact_policy") or "").strip().lower()
            if raw in ARTIFACT_POLICIES:
                return raw
    return DEFAULT_ARTIFACT_POLICY


# =====================================================================
# LENIENT JSON RECOVERY
#
# Split out of p04_utils.py to keep every part under the documented
# 10,000-line limit (the 2026-11-22 fix-bugs wave pushed p04 over). Resolved at
# CALL time from the shared globals, so the later part position is irrelevant.
# =====================================================================

JSON_MAX_NESTING = 1000


def _json_from_text(text: str, lenient: bool):
    """Parse `text` as JSON, optionally recovering JSON embedded in prose.

    `lenient` is for AGENT-written files only. Models very often wrap the
    document they were told to write in a markdown fence (```json ... ```) or
    introduce it ("Here is the marker:"), which is not a content error -- the
    JSON is complete and unambiguous. Trying `raw_decode` at each `{`/`[` start
    token recovers exactly that document and nothing else: a TRUNCATED payload
    still fails to parse (the decoder demands the closing brace), and a document
    whose JSON is followed by lots of prose around it is not accepted unless the
    parsed value spans the text (`min_end` guard), so this cannot turn a
    half-written file into a pass.
    """
    text = text.lstrip("\ufeff")
    if not lenient:
        try:
            return json.loads(text)
        except (ValueError, RecursionError):
            # A deeply nested but valid JSON document raises RecursionError,
            # not ValueError: it is malformed AGENT OUTPUT for this pipeline's
            # purposes and must take the retry path, not crash the postcheck.
            return None
    decoder = json.JSONDecoder()
    total = len(text)
    # Only BALANCED values are document candidates. Trying every `{`/`[` made
    # a truncated payload quadratic. Top-level values are preferred; a value
    # that closes while an EARLIER, still-unmatched prose opener is on the
    # stack is kept as a fallback, so one literal "{" in the prose cannot hide
    # a complete JSON document that follows it (F13). The lists are separate
    # and bounded: counting nested values against one cap made a large ordinary
    # JSON document exceed the cap before its own closing brace.
    top_starts, nested_starts = [], []      # (start, end) / (start, end, outer_start)
    stack = []                              # (expected closer, start), innermost last
    in_string = False
    escaped = False
    for i, ch in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "{[":
            stack.append(("}" if ch == "{" else "]", i))
            if len(stack) > JSON_MAX_NESTING:
                # The input byte cap bounds the FILE, not this scanner's
                # auxiliary stack: one tuple per unmatched opener made a 64 MiB
                # brace file allocate several GB during a lenient parse (F056).
                # Nothing this pipeline can parse nests this deep -- json.loads
                # itself raises RecursionError around the interpreter limit --
                # so a deeper stack is malformed agent input, not a document.
                return None
        elif ch in "}]":
            if stack and stack[-1][0] == ch:
                _closer, start = stack.pop()
                if not stack:
                    if len(top_starts) < 64:
                        top_starts.append((start, i + 1))
                elif len(nested_starts) < 64:
                    # `stack[0]` is the OUTERMOST still-open bracket: the opener
                    # this value is nested inside.
                    nested_starts.append((start, i + 1, stack[0][1]))
            elif stack:
                # Mismatched prose brackets: no value can start here.
                stack.clear()
    # Try BOTH candidate lists, in document order: an earlier `{}` in prose is
    # a complete top-level value, and it must not hide a later complete
    # document that closes while that prose opener is still unmatched.
    top_start_at = {s for s, _e in top_starts}
    starts = list(top_starts)
    for s, _end, outer in nested_starts:
        # A nested value is a FALLBACK for a stray prose opener, never a
        # replacement for the document itself (F86): an opener that is a
        # complete top-level value (the malformed `[{"a":1},]`) or that opens
        # the text -- bare or right after a markdown fence (the truncated
        # `[{"a":1}`, "```json\n[{"a":1}") -- is the document's own bracket,
        # so a complete child of it is a fragment, not the payload.
        prefix = text[:outer].strip()
        if (outer in top_start_at or not prefix
                or re.fullmatch(r"[`~]{3,}[^\n]*", prefix)):
            continue
        # The unmatched opener must be PROVABLY PROSE, not the truncated
        # document's own bracket. An opener directly followed by JSON syntax (a
        # key/`:` pair or a value token) opens a value of the half-written
        # document, so its complete child is a fragment: `Here is the
        # document:\n{"findings": [{"id": "F1"}]` used to return the child list
        # although the object never closed (F07). A prose opener (`prose {
        # unclosed then {"a":1}`) keeps the fallback, so one literal brace in
        # prose still cannot hide the document (F13/F86).
        gap = text[outer + 1:s].lstrip()
        if not gap or re.match(r'["\[\{\-0-9]|true\b|false\b|null\b', gap):
            continue
        starts.append((s, _end))
    starts = sorted(set(starts))
    found = []                       # (start, end, value)
    for i, _end in starts:
        try:
            obj, end = decoder.raw_decode(text, i)
        except (ValueError, RecursionError):
            continue
        found.append((i, end, obj))
    if not found:
        return None

    def outside_prose(i: int, end: int) -> int:
        """Text outside [i, end) that is not another candidate's own JSON.

        Counting an earlier candidate as prose is what let a trailing in-prose
        EXAMPLE outscore the payload that preceded it.
        """
        other = 0
        for s, e, _o in found:
            if (s, e) == (i, end):
                continue
            other += max(0, min(e, i) - s) + max(0, e - max(s, end))
        return max(0, total - (end - i) - other)

    # The document is the candidate that SPANS the text -- the LARGEST parsed
    # value, not merely the first `{` ("The schema is {"example": true}. And the
    # data is: {…}" returned the in-prose EXAMPLE) and not merely the last one
    # (a file ending in an example -- "… Note the schema example is {"example":
    # true}" -- returned the example). A value whose surrounding prose dwarfs it
    # is a fragment: "A"*1000 + '{...}' + "B"*1000 names an example, not a
    # document, and is still refused. A value that runs to the end of the text
    # is the document whatever precedes it (a fenced or introduced file); the
    # prose counted here is the text outside this value that is not another
    # candidate's own JSON, so a document carrying a nested object or a second
    # value is not penalized for either.
    best, best_key = None, None
    best_end = None
    rejected = []                    # (start, end) refused only by the prose test
    accepted = []                    # (start, end, obj)

    def _fence_padding(i: int, end: int):
        """(chars of a markdown fence around [i,end), enclosed)

        The opening/closing fence markers are formatting, not prose. Counting
        them as outside_prose rejected a complete fenced document followed by
        a short "Done." while the identical unfenced object was accepted (F05).
        Only the fence LINES are discounted; any prose after the closing fence
        still counts, so a document buried in a long explanation stays refused.
        """
        head = text[:i]
        # Whitespace-only lines between the fence and the payload (or before
        # the closing fence) are common markdown and are formatting too; the
        # old `[ \t]*\Z` / single-newline patterns did not discount them and
        # rejected a complete fenced document (F26).
        m_open = re.search(
            r"(?:^|\n)[ \t]*(?:`{3,}|~{3,})[^\n]*\n(?:[ \t]*\n)*[ \t]*\Z", head)
        if m_open is None:
            return 0, False
        m_close = re.match(r"[ \t]*(?:\n[ \t]*)*(?:`{3,}|~{3,})[ \t]*(?:\n|\Z)",
                           text[end:])
        if m_close is None:
            return 0, False
        return len(m_open.group(0)) + len(m_close.group(0)), True

    for i, end, obj in found:
        json_len = end - i
        tail = text[end:].strip()
        fenced = not tail or set(tail) <= set("`~")
        fence_pad, enclosed = _fence_padding(i, end)
        prose = max(0, outside_prose(i, end) - fence_pad)
        # A short trailing EXAMPLE annotation does not make the value before it
        # a prose fragment: `{"a":1}\nNote: schema example is {…}` keeps the
        # document at the start (F30). Long arbitrary prose still disqualifies
        # it (a document buried in text is ambiguous) -- including a JSON
        # fragment buried in a long preamble whose short tail merely says
        # "sample" (F16-20261126): the lead prose is measured too, so the
        # annotation exemption cannot rescue a value the surrounding prose
        # dwarfs.
        _tail_note = tail if len(tail) < 120 else ""
        _lead_prose = max(0, i - sum(
            max(0, min(e, i) - s) for s, e, _o in found
            if (s, e) != (i, end) and e <= i))
        _example_note = bool(re.search(
            r"(?i)(?:\b(?:example|schema|sample|for\s+instance)\b|"
            r"\be\.g\.(?=[\s,:;)]|$))", _tail_note)) and _lead_prose <= 120
        if not fenced and prose > 2 * json_len and not _example_note:
            rejected.append((i, end))
            continue
        accepted.append((i, end, obj))
        # A value that runs to the end of the text is the document even when an
        # earlier top-level value is the same length: prefer it on a tie.
        key = (json_len, 1 if (fenced or enclosed) else 0)
        if best_key is None or key > best_key:
            best, best_key, best_end = obj, key, end
    if best is not None and not text[best_end:].strip():
        # The winner runs to the end, so its `fenced` admission is what let it
        # through. When a LARGER complete candidate before it was rejected only
        # by the prose test, the tail is an in-prose EXAMPLE that must not be
        # returned as the document ("… Here is why. One row looks like
        # {"foo": 1}") -- report the ambiguity as malformed instead (F105).
        best_len = best_key[0] if best_key else 0
        best_start = best_end - best_len
        if any(s < best_start and (e - s) > best_len for s, e in rejected):
            return None
        # A trailing value introduced by an EXAMPLE marker ("Note: schema
        # example is {…}") is not the document when an earlier complete
        # candidate was accepted (F30).
        _prefix = text[:best_start]
        # Blank every earlier JSON value first: an "example" key INSIDE the
        # document must not be read as prose introducing the trailing value.
        for _s, _e, _o in accepted:
            if _e <= best_start:
                _prefix = _prefix[:_s] + (" " * (_e - _s)) + _prefix[_e:]
        _prefix = _prefix.rstrip()
        # The marker must introduce THIS value: a sentence boundary between
        # the marker and the value means it introduced an earlier sentence.
        _marker = re.search(r"(?i)(?:\b(?:example|schema|sample|for\s+instance)\b|"
                            r"\be\.g\.(?=[\s,:;)]|$))[^.!?\n]{0,40}$", _prefix[-120:])
        if _marker:
            _marker_start = len(_prefix) - len(_prefix[-120:]) + _marker.start()
            earlier = [c for c in accepted if c[1] <= best_start]
            # An earlier candidate can be the document the marker's value is an
            # example of only when it is ADJACENT to the marker: a fenced schema
            # block separated from the marker by fence syntax is itself an
            # example, not the document (R01). Among adjacent candidates the
            # LAST/largest is the document -- returning the earliest promoted a
            # leading schema example over the real one.
            _adjacent = [c for c in earlier
                         if c[1] <= _marker_start
                         and not re.search(r"[`~]", text[c[1]:_marker_start])]
            if _adjacent:
                return max(_adjacent, key=lambda c: (c[1], c[1] - c[0]))[2]
            if earlier:
                return best
            return None
    return best


_BASIS_TOKEN_RE = re.compile(
    r"(?<![\w./~-])((?:https?://|doi:)\S+|"
    r"(?:~?/)?(?:[\w.~-]+/)+[\w.~-]+|"
    r"[\w.~-]+\.[A-Za-z0-9]{1,8})(?::(\d+)(?:-(\d+))?)?")
# A no-separator token can be prose rather than a path: `e.g.`/`i.e.` are
# abbreviations, `3.12`/`v1.2` are version numbers, `Fig.3` is a cross
# reference. None is an artifact, so resolving them made a mandatory gate
# reject a correct basis (R07-20261126). A token with a path separator is
# never skipped.
_BASIS_NON_ARTIFACT_RE = re.compile(
    r"(?i)(?:v?\d+(?:\.\d+)+|[a-z](?:\.[a-z])+|[a-z]{1,4}\.\d+)")


def _basis_token_problem(token, start, end, sandbox, base_dir=None) -> str:
    """Why one `clean -- basis:` path/line token does not resolve, or ""."""
    raw = str(token or "").strip("`'\"()[].,;")
    if not raw:
        return ""
    low = raw.lower()
    if low.startswith(("http:", "https:", "doi:")):
        return ""
    if "/" not in raw and _BASIS_NON_ARTIFACT_RE.fullmatch(raw):
        return ""
    path_part = raw
    if Path(path_part).is_absolute() or path_part.startswith("~"):
        return f"{raw!r} is an absolute path outside the stage sandbox"
    if ".." in Path(path_part).parts:
        return f"{raw!r} escapes the stage sandbox"
    roots = []
    if base_dir is not None:
        roots.append(Path(base_dir) / path_part)
    roots += [Path(sandbox) / path_part,
              Path(sandbox) / GUIDED_REVIEW_DIR / path_part,
              Path(sandbox) / GUIDED_REVIEW_DIR / "artifacts" / path_part,
              Path(sandbox) / "base" / path_part]
    target = next((p for p in roots if p.is_file()), None)
    if target is None:
        return f"{raw!r} names no existing file in this sandbox"
    if start:
        text = read_text_bounded(target)
        if text is None:
            return f"{raw!r} names an unreadable/oversize file"
        line_count = len(text.splitlines())
        first = bounded_int(start)
        last = bounded_int(end or start)
        if first is None or last is None:
            return (f"{raw!r} carries an implausible line number (more than 18 "
                    f"digits)")
        if first < 1 or last < first or last > line_count:
            return f"{raw!r} is outside {target.name} ({line_count} line(s))"
    return ""


def _coverage_basis_locator_problems(disp, detail, sandbox, base_dir=None,
                                     strict: bool = False) -> list:
    """Resolve a `clean -- basis:` path/line token against the stage sandbox.

    The shape gates accepted `clean -- basis: guided_review/artifacts/
    DOES_NOT_EXIST.md`, `/etc/passwd` or `main.md:99999`: the basis is the
    artifact the session actually re-derived, so a fabricated or out-of-package
    locator must not close a check (F88-20261126). ``strict`` resolves every
    path-like token (the audit's own coverage table); the non-strict review
    pass resolves the unambiguous ones (absolute, escaping, or `:line`) and
    leaves a bare prose artifact name to the shape gate.
    """
    text = f"{disp or ''} {detail or ''}"
    if not re.match(r"(?i)^\s*clean\b", str(disp or "").strip()):
        return []
    problems = []
    for m in _BASIS_TOKEN_RE.finditer(text):
        token = m.group(1)
        has_line = m.group(2) is not None
        if not strict and not has_line and not (
                Path(token).is_absolute() or ".." in Path(token).parts):
            continue
        problem = _basis_token_problem(token, m.group(2), m.group(3),
                                       sandbox, base_dir=base_dir)
        if problem:
            problems.append(problem)
    return problems


def _template_comparison_missing(docs, text) -> list:
    """Templates the artifact fails to compare (name and/or page count).

    The page count is part of the template's own comparison, not necessarily
    the same source line: a compliant artifact may name `tpl.docx` on one line
    and `3 pages` on the next. Read the surrounding block (blank-line
    separated), still filtering a denial sentence (F103) -- the old code
    searched only the name line and failed a valid two-line entry
    (F76-20261126).
    """
    missing = []
    _denial = re.compile(
        r"(?i)\b(?:not|never|no|without)\b[^.;\n]{0,40}"
        r"\b(?:compared|verified|checked|inspected|reviewed)\b")
    _blocks = [b for b in re.split(r"\n[ \t]*\n", text or "")
               if b and b.strip()]
    for d in docs:
        name = str(d.get("source") or "").lower()
        pages = str(d.get("pages") or "")
        # The artifact must COMPARE the template, not merely mention it inside
        # a denial: `main.docx: 3 pages were NOT visually compared to the
        # template` used to satisfy every substring test (F103). The denial is
        # applied to the template's OWN line: one block often lists every
        # template, so a denial for another template must not hide this one's
        # positive line (R05-20261126).
        blocks = [b for b in _blocks if name and name in b]
        positive = [ln for b in blocks for ln in b.splitlines()
                    if name and name in ln and not _denial.search(ln)]
        if name and not positive:
            missing.append(name)
        elif pages:
            # The page count need not share the name's line (F76), but it must
            # not come from a line that denies the comparison (F103/R05).
            counted = "\n".join(
                ln for b in blocks for ln in b.splitlines()
                if not _denial.search(ln))
            if not re.search(
                    rf"\b{re.escape(pages)}[\s-]+pages?\b",
                    counted or (text or ""), re.I):
                missing.append(f"{name} ({pages} page(s))")
    return missing


# ---- shared postcheck gate helpers (fix-bugs wave 1; moved here to keep
# p06/p07 under the 10,000-line source cap) ----------------------------------

def _unable_reason_present(rest: str) -> bool:
    """True when an `unable -- ...` status states a reason (>= 2 words).

    The token list is case-insensitive: an all-caps reason ("HPC QUOTA
    EXCEEDED") is exactly as usable as a lowercase one, and the old
    `[0-9a-z]+` read it as no reason at all and failed a valid session.
    """
    text = " ".join(str(rest or "").split()).strip(" \t.;:,—–-")
    # `see above`, `N/A` and `all good` are not reasons why execution was
    # impossible (F08).
    if re.fullmatch(
            r"(?i)(?:n/?a|none|tbd|todo|see\s+(?:above|below|here|there|report|details?)|"
            r"as\s+(?:above|discussed|before|noted)|all\s+good|no\s+reason|unknown)",
            text):
        return False
    if _nowork_token_is_reason(text):
        return False
    return len(re.findall(r"[0-9A-Za-z]+", text)) >= 2


# A reason made only of generic approval/placeholder prose names no artifact,
# check or evidence. `lorem ipsum dolor sit amet`, `all good` and `no problems`
# passed every reason-bearing gate because each required only length or a few
# words (F12, 2026-11-23). This is the shared "common words only" test; a real
# reason keeps at least one token outside this vocabulary (a path, check id,
# location, quoted value or the object it examined).
_REASON_GENERIC_WORD_RE = re.compile(r"[A-Za-z0-9]+")
_REASON_GENERIC_WORDS = frozenset("""
    a an the this that these those it its they them he she we you i
    is are was were be been being am do does did has have had
    and or but nor not no none all any some very quite pretty well
    for of to in on at as with by from into over under about
    ok okay good fine great excellent nice clean pass passed yes true false
    done checked check checks checking review reviewed verify verified test tested
    inspect inspected examined examine looked look seems seem appears appear
    find finding findings
    problem problems issue issues wrong nothing everything anything stuff misc
    things thing pending tbd todo n/a na
    lorem ipsum dolor sit amet consectetur adipiscing elit sed eiusmod tempor
    incididunt labore et dolore magna aliqua ut enim ad minim veniam quis
    nostrud exercitation ullamco laboris nisi aliquip ex ea commodo consequat
    foo bar baz qux quux asdf qwerty blah blahblah
    basis unable out of scope see above below here there discussed noted
""".split())


# `no problems found` / `no issues detected` are pure result closures: the
# `found` token was the only substantive-looking word, but it names no
# artifact or check. `examined, nothing found` stays a legitimate clean basis
# (it states the work that was done; the `clean` contract spells it out), but a
# bare `nothing found` states no work at all and is the same closure (F18-20261126).
# The passive forms (`no problems were found`) and the `nothing ...` family were
# accepted before because `found` alone was treated as substantive.
_GENERIC_RESULT_PHRASE_RE = re.compile(
    r"(?i)\b(?:no|zero)\s+(?:problems?|issues?|errors?|defects?|findings?)\s+"
    r"(?:(?:were|are|was|is|have\s+been|has\s+been)\s+)?"
    r"(?:found|detected|seen|identified)\b"
    r"|\bnothing\s+(?:(?:was|is|were|are)\s+)?"
    r"(?:found|detected|seen|identified)\b")
# Work verbs that make `examined, nothing found` a real basis. They are in the
# generic vocabulary for the all-words test, so the result-closure test reads
# them explicitly before closing a `nothing ...` row.
_RESULT_WORK_WORDS = frozenset(
    "examined inspected checked reviewed scanned searched verified re-derived "
    "rederived probed read compared".split())


# Words that may follow a display-label number without turning it into a
# measurement ("Figures 3 and 4 show ...", "Figures 3-5 for details").
_LABEL_LIST_FOLLOW_WORDS = frozenset("""
a an the this that these those it its they them is are was were be been being
and or but nor for of to in on at by from with as into over under about
show shows shown showing depict depicts depicts illustrate illustrates
give gives list lists report reports present presents contain contains
""".split())


# Moved from p07_stage_quality_journal.py to keep that part under the
# documented 10,000-line cap; every part shares one globals namespace.
def _fact_number_is_display_marker(text, match) -> bool:
    """A display/citation LABEL or bracketed number, never a fact.

    `Figure 12`, `Fig. 3`, `Eq. 5`, `refs. 7,8`, `Note 1`, `[1]` and `[^12]`
    number something else. The printed abbreviation period is optional: with
    only the spelled-out form recognised, "Fig. 3" and "refs. 7,8" were read
    as fact insertions.
    """
    text = str(text or "")
    raw_before = text[:match.start()].rstrip()
    before = raw_before.lower()
    if re.search(r"\b(?:fig(?:ure)?s?|tables?|sections?|eq(?:uation)?s?|"
                 r"ref(?:erence)?s?|appendix|step|line|panel)\.?\s*$", before):
        return True
    # A label may carry a LIST of numbers (`Figs. 3 and 4`, `Figures 3-5`); only
    # the first was exempt, so later ones read as facts. Accept the list only
    # when the number is not immediately followed by a unit word.
    _lst = re.search(r"\b(?:fig(?:ure)?s?|tables?|sections?|eq(?:uation)?s?|"
                     r"ref(?:erence)?s?|appendix|step|line|panel)\.?\s*"
                     r"(\d[\d.,]*\s*(?:(?:(?:,|and|&|to|[-\u2013\u2014])\s*)+"
                     r"[\d.,]+\s*)*(?:(?:,|and|&|to|[-\u2013\u2014])\s*)?)$", before)
    if _lst:
        # The unit-word guard is MANDATORY, not an alternative to the connector
        # test: `Figs. 3 and 4, 5 mg` is a label list followed by a real
        # measurement, so the matched 5 must stay a fact. The connector test
        # below only accepts a label list whose number is not a unit value.
        if _fact_survival_unit_after(text, match.end()):
            return False
        # A number joined to a label list by a connector (`Figure 12 and 30
        # blocks`) is only a display label when what follows is not an
        # alphabetic content noun: `30 blocks` is an ordinary count, not a
        # figure number.
        _next_word = re.match(r"\s*([A-Za-z][\w-]*)", text[match.end():])
        if _next_word and _next_word.group(1).lower() not in _LABEL_LIST_FOLLOW_WORDS:
            return False
        if (re.search(r"(?i)\b(?:and|to)\b|[&\u2013\u2014-]", _lst.group(1))
                or not re.match(r"\s*[A-Za-z]", text[match.end():])):
            return True
    # Capitalised "Note 1" is a label; the verb "we note 3" stays a fact.
    if re.search(r"\bNotes?\.?\s*$", raw_before):
        return True
    return text[max(0, match.start() - 2):match.start()].endswith(("[", "^"))




# Moved from p12_conflicts_decide.py to keep that part under the
# documented 10,000-line cap; every part shares one globals namespace.
def _pkg15_count_cell(value) -> int:
    """A POSITIVE INTEGER count cell, or ValueError.

    `int(float("9.9"))` silently truncated a fabricated count to 9, and
    `int(float("1e999"))` raised OverflowError (not caught by the callers'
    ValueError handler); both must become a named coverage gap.
    """
    text = str(value).strip().replace("\u2212", "-")
    try:
        number = float(text)
    except (TypeError, ValueError):
        raise ValueError(text) from None
    if not math.isfinite(number) or not number.is_integer():
        raise ValueError(text)
    return int(number)


_REPLICATE_LABEL_RE = re.compile(
    r"^(?:samples?|reps?|replicates?|biological[-_ ]?replicates?|"
    r"technical[-_ ]?replicates?)[-_ ]?\d+$")


def _replicate_label_pair(a: str, b: str) -> bool:
    """True when two labels are replicate enumerations (`sample1`/`sample2`).

    Enumerated biological/technical replicates are normal experimental design,
    not a one-character typo in a column name; PKG-11's one-edit rule used to
    report `sample1`/`sample2` (and would report `rep1`/`rep2`) as a sibling
    header inconsistency, blocking a valid package.
    """
    aa, bb = str(a or "").strip().lower(), str(b or "").strip().lower()
    if not (_REPLICATE_LABEL_RE.match(aa) and _REPLICATE_LABEL_RE.match(bb)):
        return False
    return aa.rstrip("0123456789") != bb.rstrip("0123456789") or aa != bb



def _reason_is_generic_filler(text) -> bool:
    """True when `text` is made ONLY of generic approval/placeholder words."""
    raw = str(text or "")
    m = _GENERIC_RESULT_PHRASE_RE.search(raw)
    if m:
        # The closure is filler only when nothing outside it names the object
        # it examined; `no problems found in section 3` names section 3.
        rest = raw[:m.start()] + " " + raw[m.end():]
        rest_words = _REASON_GENERIC_WORD_RE.findall(rest.lower())
        if re.match(r"(?i)^nothing\b", m.group(0)):
            # `examined, nothing found` names the work; a bare `nothing found`
            # (or a count token that only repeats the zero verdict) does not.
            if any(w in _RESULT_WORK_WORDS for w in rest_words):
                return False
            # The `nothing ...` form gets the same named-object test as
            # `no problems found ...`: `nothing found in section 3` / `nothing
            # was found in base/main.md` is a real clean basis (R06-20261126).
            # A bare count token only repeats the zero verdict (`0 findings;
            # nothing found`), so digits do not name an object by themselves.
            return not rest_words or all(
                w in _REASON_GENERIC_WORDS or w.isdigit() for w in rest_words)
        if not rest_words or all(w in _REASON_GENERIC_WORDS for w in rest_words):
            return True
    words = _REASON_GENERIC_WORD_RE.findall(raw.lower())
    if not words:
        return True
    return all(w in _REASON_GENERIC_WORDS for w in words)


# An inability clause in a POSITIVE count's tail is evidence about one item
# (`3 findings; unable to see`), not approval filler: a finding count is a
# complete verdict and an inability in the EVIDENCE must not veto it (F01/F68).
# A ZERO count gets no such exemption -- `0 findings -- unable to check` names
# nothing and is refused by the count gate itself (F12).
_COUNT_TAIL_INABILITY_RE = re.compile(
    r"(?i)\b(?:unable|not\s+able|failed|could\s+not|couldn['\u2019]t|cannot|"
    r"can['\u2019]t)\s+to\s+\w+")


def _count_tail_is_filler(tail, count=None) -> bool:
    """A count form's tail must name a check/artifact, not just approval prose.

    A bare `none`/`no`/`zero`/`nothing` is the complete zero verdict and stays
    accepted (`0 findings; none`); `0 findings -- lorem ipsum` does not (R03).
    ``count`` (when the caller has it) lets a positive count keep an inability
    clause as evidence; the zero-count forms are refused by the caller's own
    negation gate.
    """
    t = str(tail or "").strip(" \t;:,.\u2014\u2013-")
    if not t:
        return False
    if re.fullmatch(r"(?i)(?:none|no|zero|nothing)", t):
        return False
    if count and _COUNT_TAIL_INABILITY_RE.search(t):
        return False
    return _reason_is_generic_filler(t)


def _is_recorded_reason(cell: str) -> bool:
    """Is this disposition cell a reason rather than a bare verdict word?

    Length alone is not a reason: `OK — see above` is 13 characters and names
    nothing, so the shared verdict/filler closure is applied too (F049).
    """
    text = re.sub(r"\s+", " ", str(cell or "")).strip()
    if len(text) < 12 or re.search(r"[A-Za-z]{3}", text) is None:
        return False
    if _disposition_filler_closure(text) or _reason_is_generic_filler(text):
        return False
    return True


# A cell that is ONLY a separator or a bare filler token ("-", "\u2014", "n/a",
# "none", "TBD") is an empty disposition, not a reason: the bare-closure test
# above fires only for verdict words, so a short table could be "disposed" with
# `-` and pass (F45). `m1b_rows_disposed` already reads these tokens as NOT
# disposed, and the gate must share that contract.
_DISPOSITION_FILLER_ONLY_RE = re.compile(
    r"(?i)^[-\u2014\u2013_.:,;\s]*(?:x+|n/?a|none|nil|null|tbd|todo)?"
    r"[-\u2014\u2013_.:,;\s]*$")


# A whole-cell no-work token is not a disposition, with or without a verdict
# prefix; `not attempted`/`pending` disposed every seeded row (F04). A
# verdict-prefixed anonymous pointer (`OK — see above for details`) names no
# row-specific reason either (F14).
_DISPOSITION_NOWORK_RE = re.compile(
    r"(?i)\b(?:pending|not\s+attempted|not\s+done|no\s+work\s+(?:was\s+)?done|"
    r"no\s+analysis\s+(?:was\s+)?performed|checked\s+nothing|"
    r"nothing\s+(?:was\s+)?(?:checked|done)|unable\s+to\s+(?:check|verify|review)|"
    r"did\s+not\s+(?:check|verify|review)|never\s+(?:checked|verified))\b")
_DISPOSITION_ANON_POINTER_RE = re.compile(
    r"(?i)\b(?:see\s+(?:above|below|here|there|report|details?)|"
    r"as\s+(?:discussed|above|before|noted|stated))\b")

# A no-work token is a disposition only when it IS the reason (or its whole
# tail): a named, evidence-bearing reason may mention the word ("the data are
# pending release by the consortium; see base/main.md:4") without recording
# that no work happened (R06). A named location is the documented evidence
# form, so its presence distinguishes the two.
_NOWORK_REASON_LOCATION_RE = re.compile(
    r"(?i)(?:[\w./\\-]+\.(?:md|txt|tex|docx|doc|json|csv|tsv|py|bib|pdf|"
    r"xlsx?|html?|xml|yaml|yml)(?::\d+(?:-\d+)?)?"
    r"|\bline\s*\d+|\bp{1,2}\.?\s*\d+\b|\bparagraph\s+\d+"
    r"|\bsec(?:tion)?\.?\s*\d+)")


# The SAME token vocabulary, applied to the reason TAIL: a tail that is nothing
# but these tokens (a bare `unchanged`, `no change`, `pending`) is a closure,
# while a longer per-row reason that merely contains one is not (2026-11-29).
_NOWORK_CLOSURE_TOKEN_RE = re.compile(
    r"(?i)\b(?:pending|not\s+attempted|not\s+done|no\s+work\s+(?:was\s+)?done|"
    r"no\s+analysis\s+(?:was\s+)?performed|nothing\s+(?:was\s+)?(?:done|checked)|"
    r"nothing\s+(?:to|was)\s+report(?:ed)?|no\s+change|unchanged|"
    r"checked\s+nothing|did\s+nothing|unable\s+to\s+(?:check|verify|review))\b")


def _nowork_token_is_reason(text: str) -> bool:
    """True when a no-work token IS the reason, not a clause naming evidence.

    `pending`, `not attempted` and `unable to check` record that no work
    happened and must be refused; `the data are pending release by the
    consortium; see base/main.md:4` names a location and is a real reason (R06).

    A token EMBEDDED in a longer per-row reason is not a closure either:
    `OK — running header, not prose; 'CopyNumBench' is unchanged in the revised
    document header and no fact is carried by it` states the row's own basis,
    and reading it as "no work was done" because it contains `unchanged` failed
    a real revision-audit row (2026-11-29). Only a BARE token closes the row.
    """
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not (_COVERAGE_NOWORK_TOKEN_RE.search(text)
            or _DISPOSITION_NOWORK_RE.search(text)):
        return False
    if _NOWORK_REASON_LOCATION_RE.search(text):
        return False
    m = _DISPOSITION_VERDICT_PREFIX_RE.match(text)
    tail = text[m.end():] if m else text
    # Strip every no-work token: what remains decides. A no-work closure may be
    # PADDED with approval words (`OK — unchanged, as expected` names no
    # object), so two substantive words are required before the cell counts as
    # a reason. The row-specific case (`… is unchanged in the revised document
    # header and no fact is carried by it`) has many and stays accepted.
    rest = _NOWORK_CLOSURE_TOKEN_RE.sub(" ", tail)
    substantive = [w for w in _REASON_GENERIC_WORD_RE.findall(rest.lower())
                   if w not in _REASON_GENERIC_WORDS]
    return len(substantive) < 2


def _disposition_is_filler_only(cell: str) -> bool:
    """True for a disposition cell that is only a separator or a filler token."""
    return bool(_DISPOSITION_FILLER_ONLY_RE.match(str(cell or "").strip()))


def _disposition_filler_closure(cell: str) -> bool:
    """True for a verdict whose reason tail is only a separator or filler token.

    A whole cell that is a no-work token (`not attempted`, `pending`) or an
    anonymous pointer (`see above`) is filler even without a verdict prefix,
    and a verdict-prefixed anonymous pointer is filler too (F04/F14).
    """
    text = re.sub(r"\s+", " ", str(cell or "")).strip()
    if _reason_is_generic_filler(text):
        return True
    if _nowork_token_is_reason(text) or _DISPOSITION_ANON_POINTER_RE.search(text):
        return True
    m = _DISPOSITION_VERDICT_PREFIX_RE.match(text)
    if m is None:
        return False
    tail = text[m.end():].strip()
    return bool(tail) and bool(_DISPOSITION_FILLER_TAIL_RE.match(tail))


SEED_COVERAGE_REL = "concerns/SEED_COVERAGE.md"


def journal_seed_coverage_problems(sb: Path, seed: dict, rows: list,
                                   require_missing: bool = False) -> list:
    """One disposition per mechanical feedback candidate (seed block).

    The ledger checks each row it is GIVEN but never proved that every seed block
    was considered: a single valid item passed a letter with several demands
    (PR151-035). The session now records a coverage table (`S001...`, the ids the
    prompt shows) mapping each block to the concern rows it produced, or saying
    why it produced none. The parse is lenient about cell wording but strict
    about the seed-id set and about every named concern id existing.
    """
    candidates = [c for c in (seed.get("candidates") or []) if isinstance(c, dict)]
    seed_ids = [str(c.get("seed_id") or "").strip() for c in candidates]
    seed_ids = [x for x in seed_ids if x]
    if not seed_ids:
        if not require_missing:
            return []
        # Distinguish an ABSENT/unreadable seed (hard error: the coverage gate
        # was silently disabled) from a readable empty candidate list (F17).
        seed_path = Path(sb) / "feedback" / "CONCERN_SEED.json"
        if not seed_path.is_file():
            return ["feedback/CONCERN_SEED.json is missing: the per-candidate feedback "
                    "coverage gate cannot be verified"]
        raw_seed = read_json(seed_path, revive=False, lenient=True)
        if not isinstance(raw_seed, dict) or not isinstance(raw_seed.get("candidates"), list):
            return ["feedback/CONCERN_SEED.json cannot be read as the seeded candidate "
                    "ledger: the per-candidate feedback coverage gate is UNVERIFIED"]
        # A present candidate block whose entries carry no `seed_id` is NOT an
        # empty seed: treating it as one silently disabled per-candidate
        # coverage, so a renamed id key let a concern escape the letter (F17).
        raw_candidates = raw_seed.get("candidates") or []
        if raw_candidates:
            return ["feedback/CONCERN_SEED.json carries "
                    f"{len(raw_candidates)} candidate block(s) but no `seed_id`: the "
                    "per-candidate feedback coverage gate cannot match them"]
        return []
    p = Path(sb) / SEED_COVERAGE_REL
    if not p.is_file():
        return [f"{SEED_COVERAGE_REL} is missing: the feedback split {len(seed_ids)} candidate "
                f"block(s) and EACH needs a disposition row (its concern ids, or why it "
                f"produced none) -- one valid concern row does not prove the rest were read"]
    blocks = parse_markdown_blocks(p)
    if not blocks:
        return [f"{SEED_COVERAGE_REL} carries no table"]
    known = set(seed_ids)
    ledger_ids = {str(r.get("id")) for r in rows if isinstance(r, dict)}
    seen, problems = set(), []
    for block in blocks:
        header = [str(h).strip().lower() for h in block.get("header") or []]
        if not any("seed" in h for h in header):
            continue
        for row in block.get("rows") or []:
            sid = str(row.get("seed id") or row.get("seed") or "").strip()
            if not sid:
                problems.append(f"{SEED_COVERAGE_REL}: a coverage row has no seed id")
                continue
            if sid in seen:
                problems.append(f"{SEED_COVERAGE_REL}: seed id {sid!r} appears twice")
            seen.add(sid)
            if sid not in known:
                problems.append(f"{SEED_COVERAGE_REL}: {sid!r} is not a seeded candidate id")
                continue
            raw_ids = str(row.get("concern ids") or row.get("concerns") or "").strip()
            ids = [x.strip() for x in re.split(r"[,;]", raw_ids) if x.strip()
                   and x.strip().lower() not in ("—", "-", "none", "n/a")]
            disposition = str(row.get("disposition") or "").strip()
            low = disposition.lower()
            if low.startswith(("no concern", "skipped", "not-a-concern", "no demand")):
                # Strip the skip PREFIX before splitting: splitting the raw
                # `not-a-concern` on its hyphens left `a-concern` as the start
                # of the "reason", so the three-word bar was never enforced.
                _pref = re.match(
                    r"(?i)^(?:no concern|skipped|not-a-concern|no demand)\b", disposition)
                rest = disposition[_pref.end():] if _pref else disposition
                reason = re.split(r"[—–:\-]", rest, maxsplit=1)
                words = re.findall(r"\S+", reason[1] if len(reason) > 1 else "")
                if len(words) < 3:
                    problems.append(f"{SEED_COVERAGE_REL}: {sid} is skipped without a real "
                                    f"reason (at least three words after the dash)")
                if ids:
                    problems.append(f"{SEED_COVERAGE_REL}: {sid} is skipped but names "
                                    f"concern ids {', '.join(ids)}")
            elif ids:
                unknown = [x for x in ids if x not in ledger_ids]
                if unknown:
                    problems.append(f"{SEED_COVERAGE_REL}: {sid} names concern id(s) "
                                    f"{', '.join(unknown)} that the ledger does not carry")
            else:
                problems.append(f"{SEED_COVERAGE_REL}: {sid} names neither a concern id nor "
                                f"a skip disposition")
    missing = [x for x in seed_ids if x not in seen]
    if missing:
        problems.append(f"{SEED_COVERAGE_REL} does not dispose {len(missing)} seeded "
                        f"candidate(s): {', '.join(missing[:8])}")
    return problems


# ---- Moved from p04_utils.py to keep that part under 10,000 lines ----
EVIDENCE_CACHE_VERSION = 3
EVIDENCE_CACHE_REL = "_cache/evidence"
# The evidence tables `_seed_write` seeds into an agent-writable sandbox: the
# agent disposes them IN PLACE, so a cache hit must not overwrite them (the
# `_seed_write` contract, see p04_utils). Every other cached file is
# orchestrator output and is restored atomically.
EVIDENCE_CACHE_SESSION_FILES = frozenset({
    "NUMBERS_LEDGER.md", "IDENTIFIERS.md", "M2_references.md", "GENE_LEDGER.md",
    "PLACEHOLDER_LOOKUP.md", "M24_concepts.md", "GLOSSARY.md",
    "CLAIM_STRENGTH.md", "M30_hierarchy_reconciliation.md",
    "M18_caption_words.md", "M19_length.md", "M4_numbers.md", "M8_terms.md",
    "OUTLINE.md", "PLACEHOLDERS.md", "M20_formatting.md",
})
# The ONLY files an evidence cache entry may carry. The cache is a corpus-level
# computation, not a copy of the agent's work tree: without a whitelist a
# publish after a cache-invalidated rebuild copied every file the session had
# left in `work/`/`artifacts/` into later sessions (F05). The orchestrator's
# fixed outputs are named separately from the seeded tables because they are
# overwritten on restore instead of `_seed_write`-guarded.
EVIDENCE_CACHE_ORCHESTRATOR_FILES = frozenset({
    "CODE_SCANS.json", "FORMAT_SCAN.json", "EVIDENCE_PACK.md", "PROVENANCE.json",
    "OFFICIAL_TEMPLATE.json", "OFFICIAL_TEMPLATE.md",
    # The seed pins the manual pre-flight reads (they are re-derived by the
    # postcheck, so the cached copy is a preview input only).
    "SEED_PINS.json",
})
EVIDENCE_CACHE_FILES = EVIDENCE_CACHE_SESSION_FILES | EVIDENCE_CACHE_ORCHESTRATOR_FILES
# The members EVERY valid entry must carry. A cache entry that lost its seeded
# tables (an empty/truncated `artifacts/`) is not a hit: a review sandbox would
# be "seeded" with no M18/M19/M20/M4 tables while `seed_evidence_pack` reported
# success (F05). These are the files the build path writes unconditionally for
# the layout, so their absence proves the entry partial.
EVIDENCE_CACHE_REQUIRED_WORK = frozenset({
    "CODE_SCANS.json", "FORMAT_SCAN.json", "EVIDENCE_PACK.md",
    "OFFICIAL_TEMPLATE.json",
})
EVIDENCE_CACHE_REQUIRED_ARTIFACTS = frozenset({
    "M18_caption_words.md", "M19_length.md", "M4_numbers.md", "M8_terms.md",
    "OUTLINE.md", "PLACEHOLDERS.md", "CLAIM_STRENGTH.md",
    "M30_hierarchy_reconciliation.md", "M20_formatting.md",
})


def _evidence_cache_members(base: Path) -> set:
    """Top-level regular-file names of one cache tree (empty on any read error)."""
    try:
        return {p.name for p in Path(base).iterdir() if p.is_file()}
    except OSError:
        return set()


def _evidence_cache_sandbox_clean(work: Path, art: Path = None) -> bool:
    """True when no seeded session table already exists in this sandbox.

    `_seed_write` deliberately does not overwrite an existing table: the
    session disposes the seeded evidence IN PLACE, and a re-materialized
    sandbox keeps those verdicts. A cache MISS on such a reused sandbox must
    therefore NOT publish `work/`/`artifacts/` -- those bytes belong to the
    previous agent. Only a fresh build's orchestrator-rendered seeds are safe
    to publish.
    """
    for base in (work, art):
        if base is None:
            continue
        try:
            for name in EVIDENCE_CACHE_SESSION_FILES:
                candidate = Path(base) / name
                if candidate.exists() or candidate.is_symlink():
                    return False
        except OSError:
            return False
    return True


def _cache_member_allowed(name: str) -> bool:
    """True for a top-level evidence-cache member this cache may publish/restore."""
    return str(name) in EVIDENCE_CACHE_FILES


def _cache_tree_problem(root: Path) -> str:
    """Why a cache tree cannot be trusted, or "" when it is a plain tree.

    A cache entry is DATA under the root, not a second source of authority: a
    symlink in it could make the restore read (or install a link to) a path
    outside the sandbox, so any symlink -- or a non-directory root -- rejects
    the whole entry and the caller rebuilds. A FIFO/device/socket is rejected
    for the same reason: the restore would otherwise block forever opening it
    (F40).
    """
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        return f"{root.name} is not a real directory"
    walk_errors = []
    for dirpath, dirnames, filenames in os.walk(
            str(root), followlinks=False, onerror=walk_errors.append):
        for name in list(dirnames) + list(filenames):
            p = Path(dirpath) / name
            if p.is_symlink():
                return f"symlinked cache entry {p.relative_to(root)}"
            if not (p.is_dir() or p.is_file()):
                return f"special cache entry {p.relative_to(root)}"
    if walk_errors:
        exc = walk_errors[0]
        rel = getattr(exc, "filename", None) or str(exc)
        try:
            rel = Path(rel).relative_to(root)
        except (OSError, ValueError, TypeError):
            rel = str(rel)
        return f"unreadable cache subtree {rel}"
    return ""


def _restore_cached_tree(src: Path, dst: Path) -> bool:
    """Install one cached tree through the same writers the build path uses.

    Session-owned tables are written only when absent (`_seed_write`), so
    re-materializing a reused sandbox keeps the dispositions the agent already
    made, exactly like the no-cache build. Orchestrator output (the JSON scans,
    the rendered pack, PROVENANCE.json) is overwritten atomically. Every write
    is a temp + os.replace, so a symlink planted at a destination name is
    replaced, never written through (F002/F003/F027).
    """
    if _cache_tree_problem(src):
        return False
    safe_mkdir(dst)
    entries = []
    walk_errors = []
    for dirpath, _dirnames, filenames in os.walk(
            str(src), followlinks=False, onerror=walk_errors.append):
        for name in sorted(filenames):
            if not _cache_member_allowed(name):
                # Agent-authored scratch is not evidence and must never travel
                # to another session (F05).
                continue
            p = Path(dirpath) / name
            try:
                # A regular-file/digest-safe read: `read_text` on a FIFO blocks
                # forever, and a binary cache member is a corrupt entry, not a
                # session to seed (F05/F40).
                text = read_regular_file(p).decode("utf-8")
            except (OSError, UnicodeDecodeError):
                return False
            entries.append((p.relative_to(src), name, text))
    if walk_errors:
        return False
    for rel, name, text in entries:
        target = dst / rel
        try:
            if name in EVIDENCE_CACHE_SESSION_FILES:
                _seed_write(target, text)
            elif name.endswith(".json"):
                write_json_atomic(target, json.loads(text))
            else:
                write_text_atomic(target, text)
        except (OSError, ValueError, TypeError):
            return False
    return True


def _validate_package_for_format_fix(ctx, rec, pkg_dir, inp, errs, warns) -> None:
    # DELIVERABLE VALIDATION: the package the stage produced must be readable
    # (every DOCX part parses; the `docx` schema check when the CLI exists)
    # and its LaTeX must compile when the package it started from compiled.
    # A failure is an ERROR, so the retry policy gives the session another
    # attempt (the agent prompt asks for the same check, with up to three
    # iterations).
    try:
        rec["validation"] = _validate_stage_package(
            ctx, rec, pkg_dir, inp, errs, warns)
    except Exception as e:                                        # noqa: BLE001
        # A crash means the package was never validated; validation failure
        # is an ERROR so the retry policy runs. Downgrading the crash to a
        # warning let an unvalidated package reach the pin/judge
        # (F99-20261126). It is still recorded, and the stage now FAILS.
        _validation_error = (f"VALIDATION: the deliverable check could not run "
                             f"({type(e).__name__}: {e}); the package is UNVALIDATED")
        warns.append(_validation_error)
        if isinstance(errs, list):
            errs.append(_validation_error)


def _after_evidence_gate_for_format_fix(ctx, rec, sb, inp, pkg_dir, errs, warns) -> None:
    """The after scan + the hard gates that must survive its failure.

    The duplicate rule and (for a repair) the regression gate used to sit
    INSIDE the same try as `code_side_evidence`, so one scanner exception
    silently skipped both and the stage continued with `errs` unchanged
    (F18). The independent gate helper is re-run on that path; on the normal
    path the gates run after the try, never inside it.
    """
    input_dir = sb / ("self" if rec.get("kind") == "integrate" else "base")
    _before_dir = None
    delta = {}
    try:
        _before_dir = stage_baseline_dir(rec, sb, input_dir, warns, errs)
        # The produced package's corpus is not just its output directory:
        # the run's own `code/` directory ships with it under the `code/`
        # prefix (see corpus_sources), so the pack is scanned from the SAME
        # source list the recorded corpus digest uses -- otherwise the
        # pack's identity would differ from the digest the pin, the judge
        # target and the next round's base are built from.
        vid = freshness_vid(rec)
        after_sources = None
        if vid and rec.get("round"):
            after_sources = corpus_sources(ctx, int(rec["round"]), vid) or None
        after_sources = stage_after_sources(rec, after_sources, ctx=ctx, pkg_dir=pkg_dir)
        after = code_side_evidence(ctx, pkg_dir, f"{rec['id']}:after",
                                   sources=after_sources)
        before = code_side_evidence(ctx, _before_dir, f"{rec['id']}:before") \
            if _before_dir.is_dir() else None
        if before:
            delta = stage_evidence_delta(
                before, after, rec.get("format_fix_rules_introduced"))
            if delta["over_cap_sections"]["after"] > delta["over_cap_sections"]["before"]:
                warns.append(
                    f"EVIDENCE: this stage left MORE over-cap section(s) than it started "
                    f"with ({delta['over_cap_sections']['before']} -> "
                    f"{delta['over_cap_sections']['after']}); the length rows are in "
                    f"CODE_SCANS.json and the agents' M19 artifact is authoritative")
            _ph_tokens = normalize_author_tokens(
                (getattr(ctx, "cfg", None) or {}).get("author_tokens"))
            _ph_before, _ph_after = (delta["placeholders"]["before"],
                                     delta["placeholders"]["after"])
            if _ph_tokens:
                _b_sources = [(_before_dir, "", CORPUS_EXCLUDE_TOP)]
                _a_sources = after_sources or [(pkg_dir, "", CORPUS_EXCLUDE_TOP)]
                _ph_before -= int(scan_placeholders_in_sources(
                    _b_sources, author_tokens=_ph_tokens,
                    include_canonical=False).get("count") or 0)
                _ph_after -= int(scan_placeholders_in_sources(
                    _a_sources, author_tokens=_ph_tokens,
                    include_canonical=False).get("count") or 0)
            ph_delta = _ph_after - _ph_before
            if ph_delta:
                msg = (f"EVIDENCE: hand-off placeholders "
                       f"{_ph_before} -> {_ph_after} (+{ph_delta}); they are the "
                       f"stage's declared hand-offs, never scored, and are listed in "
                       f"CODE_SCANS.json")
                _atc = author_to_complete_mode_of(ctx)
                if _atc == "document":
                    warns.append(msg)
                else:
                    # `readme` / `off`: the operator forbade the marker in a
                    # document, so a stage that WROTE one disobeyed its own
                    # prompt. The attempt FAILS (the declaration is what the
                    # operator asked for, not a preference): the item belongs
                    # in the package's hand-off README or in MANUAL_STEPS.md.
                    (errs if isinstance(errs, list) else warns).append(
                        f"EVIDENCE: the stage ADDED {ph_delta} hand-off placeholder(s) "
                        f"({_ph_before} -> {_ph_after}) although this root runs with "
                        f"`author_to_complete: {_atc}`: no document may carry the "
                        f"[AUTHOR_TO_COMPLETE: ...] token. Remove the marker(s) from the "
                        f"files (keeping whatever content around them is real) and record "
                        f"the hand-off item(s) in the package's own {handoff_target(_atc)}"
                        f"{' / CHANGELOG.md' if _atc == 'off' else ''} "
                        f"instead -- the rows are in CODE_SCANS_after.json")
                    warns.append(msg)
        rec["evidence_after"] = after
        rec["evidence_delta"] = delta
        write_json_atomic(sb / "CODE_SCANS_after.json", {
            "after": after, "before": before, "delta": delta})
        write_json_atomic(sb / "CODE_SCANS_before.json", before or {})
    except Exception as e:                                        # noqa: BLE001
        warns.append(f"EVIDENCE: the code-side evidence re-scan failed "
                     f"({type(e).__name__}: {e})")
        # Do NOT let the scanner exception unenforce the hard gates: the
        # helper re-derives the repair delta (when it can) and always runs
        # the duplicate rule.
        try:
            package_gates_without_format_fix(
                ctx, rec, sb, inp, pkg_dir, warns, errs)
        except Exception as inner:                                # noqa: BLE001
            warns.append(f"EVIDENCE: the independent repair/duplicate gates could "
                         f"not run after the scan failure "
                         f"({type(inner).__name__}: {inner}); the gate is UNENFORCED")
        return
    if before:
        errs.extend(repair_stage_errors(rec, delta))
    if _before_dir is not None:
        duplicate_stage_gate(rec, _before_dir, pkg_dir, warns, errs)


def _evidence_implementation_digest() -> dict:
    """The code identity a cached evidence pack was computed by.

    `VERSION` alone is not enough: a code-only change (sync-code or a checkout
    edit) keeps the same version string, so the next sandbox restored rows the
    OLD code computed (F07). The parts directory is hashed too, because the
    scans live in it and the driver digest does not cover them.
    """
    ident = pipeline_identity()
    # `__file__` is the LOADER's path in the shared globals (the parts are
    # exec'd into it), so name the parts directory explicitly rather than
    # assuming this module's own path.
    parts = Path(__file__).resolve().parent / _PARTS_DIRNAME
    try:
        parts_digest = asset_dir_digest(parts.parent, parts.name)
    except (OSError, RuntimeError):
        parts_digest = "<unreadable>"
    return {"driver": ident.get("sha256") or "<unreadable>",
            "parts": parts_digest,
            "modules": ident.get("modules") or {}}


def _evidence_official_template_state(ctx: Ctx) -> dict:
    """The venue's current official-template pack/requirements inputs.

    The evidence pack writes `OFFICIAL_TEMPLATE.json` and template conformance
    rows from these inputs, so the cache key and restore completeness check
    must include them: editing a venue template pack previously left the key
    unchanged and served stale template-derived evidence (F20).
    """
    root = getattr(ctx, "root", None)
    try:
        vid = venue_id_of(ctx)
    except Exception as exc:                                     # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}
    try:
        requirements = official_template_requirements(vid, root)
    except Exception as exc:                                     # noqa: BLE001
        requirements = {"error": f"{type(exc).__name__}: {exc}"}
    try:
        official = official_template_files(vid, root)
        files = dict(official.get("sha256") or {})
    except Exception as exc:                                     # noqa: BLE001
        files = {"error": f"{type(exc).__name__}: {exc}"}
    return {"requirements": requirements, "files": files}


def _evidence_cache_key(ctx: Ctx, corpus_dir: Path, where: str):
    """The content-addressed cache key for one evidence-pack layout.

    The key intentionally includes the whole effective config: the pack embeds
    venue policy, caption caps, placeholder globs, submission rules and the
    lookup mode, so a cached pack is reusable only under the same inputs. The
    official-template pack/requirements are hashed too because they seed
    `OFFICIAL_TEMPLATE.json` and the template-conformance evidence.
    """
    try:
        digest = manifest_digest(manifest_for_sources(
            [(Path(corpus_dir), "", CORPUS_EXCLUDE_TOP)]))
    except (OSError, RuntimeError, ValueError):
        return None
    if not digest:
        return None
    blob = json.dumps({
        "version": EVIDENCE_CACHE_VERSION,
        "pipeline": VERSION,
        "implementation": _evidence_implementation_digest(),
        "corpus": digest,
        "where": where,
        "config": getattr(ctx, "cfg", None),
        "policy": {
            "venue": venue_id_of(ctx),
            "caption_limit": caption_limit_of(ctx),
            "placeholder_lookup": placeholder_lookup_of(ctx),
            "format": format_policy_of(ctx),
        },
        "official_template": _evidence_official_template_state(ctx),
    }, sort_keys=True, default=str)
    key = hashlib.sha256(blob.encode("utf-8")).hexdigest()[:24]
    return key, digest


def _evidence_lookup_incomplete(work: Path) -> bool:
    """True when the seeded provenance records a non-answer lookup.

    A pack with skipped/error verdicts is an OFFLINE/degraded pack; serving it
    from the online cache made a transient probe failure permanent.  The cache
    may still publish it in offline mode (the key records the mode), but the
    online cache must not reuse it.
    """
    data = read_json(Path(work) / "PROVENANCE.json", revive=False, lenient=True)
    if not isinstance(data, dict):
        return False
    for row in data.get("lookups") or []:
        if not isinstance(row, dict):
            continue
        verdict = str(row.get("verdict") or "").strip().lower()
        if verdict not in ("found", "absent"):
            return True
    return False


def _validate_stage_pdfs(mod, pkg_dir, input_dir, pdf_fail, res, errs, warns):
    """Pair failed derived PDFs with the stage input and report them (F10)."""
    base_by_rel, base_by_key = {}, {}
    if input_dir.is_dir():
        brep = mod.validate_paths(_validation_targets(input_dir),
                                  timeout=VALIDATE_TEX_TIMEOUT)
        for r in brep["results"]:
            if r["kind"] != "pdf":
                continue
            base_by_rel[_package_rel_path(r["file"], input_dir)] = r
            base_by_key.setdefault(_package_rel_key(r["file"], input_dir), []).append(r)
    introduced, inherited = [], []
    for r in pdf_fail:
        first = (r.get("errors") or [r.get("detail") or "invalid PDF"])[0]
        before = base_by_rel.get(_package_rel_path(r["file"], pkg_dir))
        if before is None:
            same_key = base_by_key.get(_package_rel_key(r["file"], pkg_dir)) or []
            before = same_key[0] if len(same_key) == 1 else None
        (inherited if before is not None and before.get("ok") is False
         else introduced).append((r, first))
    if introduced:
        detail = "; ".join(f"{Path(r['file']).name}: {first}" for r, first in introduced)
        msg = f"VALIDATION: the shipped PDF is broken ({detail})"
        res["failures"].append(msg)
        errs.append(msg)
    if inherited:
        detail = "; ".join(f"{Path(r['file']).name}: {first}" for r, first in inherited)
        warns.append(f"VALIDATION: the shipped PDF is broken ({detail}); the same file was "
                     f"already broken in the package this stage started from, so this is "
                     f"reported, not failed")


def _evidence_cache_restore(ctx: Ctx, cache_dir: Path, sb: Path, work: Path,
                            art: Path, corpus_dir: Path, where: str,
                            corpus_digest: str):
    """Copy a valid cache entry into the sandbox; None on any defect.

    A missing/partial/corrupt entry is never fatal: return None so the caller
    rebuilds the pack and republishes the entry. The entry must prove it was
    built for THIS corpus (the recorded digest is compared, not trusted from
    the path), must be a plain tree with no symlink, and is written file by
    file through the guarded writers rather than copied over the sandbox.
    """
    try:
        if _cache_tree_problem(cache_dir):
            return None
        meta = read_json(cache_dir / "CACHE.json", revive=False, lenient=True)
        if not isinstance(meta, dict) \
                or meta.get("version") != EVIDENCE_CACHE_VERSION \
                or meta.get("where") != where \
                or meta.get("corpus") != corpus_digest:
            return None
        if str(meta.get("lookup") or "off").strip().lower() == "online" \
                and meta.get("lookup_complete") is not True:
            return None
        # A pack built from public lookups embeds verdicts that expire after
        # LOOKUP_CACHE_TTL_DAYS. A cache hit never enters `_lookup_batch`, so
        # without this check the verdicts were frozen forever (F08). An entry
        # that does not record its build time cannot prove freshness.
        if placeholder_lookup_of(ctx) == "online":
            stamp = str(meta.get("built_at") or "")
            try:
                when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            except ValueError:
                return None
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) - when > timedelta(days=LOOKUP_CACHE_TTL_DAYS):
                return None
        cache_work = cache_dir / "work"
        cache_art = cache_dir / "artifacts"
        # A cache entry with work/ but no artifacts/ is PARTIAL: accepting it
        # gave a review sandbox no M18/M19/M20/M4 tables while the seed
        # reported success (F06).
        if not cache_work.is_dir() or (art is not None and not cache_art.is_dir()):
            return None
        # Directory existence is not completeness: an empty `artifacts/` is a
        # valid directory that seeds no decision table. Require the members the
        # build path always writes for this layout (F05).
        cache_work_members = _evidence_cache_members(cache_work)
        # A venue with official-template requirements seeds OFFICIAL_TEMPLATE.json
        # in the build; an entry at this key that lost it is partial (F20). A
        # venue with NO requirements never writes that file, so it is required
        # only when the current venue actually has template requirements.
        _official_state = _evidence_official_template_state(ctx)
        _required_work = set(EVIDENCE_CACHE_REQUIRED_WORK)
        if not _official_state.get("requirements"):
            _required_work.discard("OFFICIAL_TEMPLATE.json")
        if _required_work - cache_work_members:
            return None
        if _official_state.get("requirements") \
                and "OFFICIAL_TEMPLATE.json" not in cache_work_members:
            return None
        if art is not None:
            if EVIDENCE_CACHE_REQUIRED_ARTIFACTS - _evidence_cache_members(cache_art):
                return None
            if where == "review" \
                    and not (cache_work / SEED_PINS_FILE).is_file():
                return None
        cached_ev = read_json(cache_work / "CODE_SCANS.json", revive=False, lenient=True)
        if not isinstance(cached_ev, dict):
            return None
        old_corpus = str(cached_ev.get("corpus") or "")
        old_label = str(cached_ev.get("label") or "")
        if not _restore_cached_tree(cache_work, work):
            return None
        if art is not None:
            if not _restore_cached_tree(cache_art, art):
                return None
        # Per-sandbox fields are rewritten on a hit: a cache is a corpus-level
        # computation, while the label/corpus path/timestamp describe THIS
        # session and must never travel from the sandbox that built the entry.
        cached_ev["label"] = f"{sb.name}:{where}"
        cached_ev["corpus"] = str(corpus_dir)
        cached_ev["generated_at"] = utcnow()
        write_json_atomic(work / "FORMAT_SCAN.json", cached_ev.get("format") or {})
        write_json_atomic(work / "CODE_SCANS.json", cached_ev)
        # EVIDENCE_PACK.md is a rendered view of the same data. Rewrite its
        # header and corpus path, and keep the sandbox-root copies in step.
        pack_path = cache_dir / "EVIDENCE_PACK.md"
        pack = read_text_bounded(pack_path) if pack_path.is_file() else None
        if pack is None:
            return None
        new_stamp = cached_ev["generated_at"]
        pack = re.sub(r"^# Code-side evidence pack \([^)]*\)$",
                      lambda _m: f"# Code-side evidence pack ({where}: {sb.name})",
                      pack, count=1, flags=re.MULTILINE)
        pack = re.sub(r"^Corpus: `[^`]*`  \|  .*$",
                      lambda _m: f"Corpus: `{corpus_dir}`  |  {new_stamp}",
                      pack, count=1, flags=re.MULTILINE)
        write_text_atomic(work / "EVIDENCE_PACK.md", pack)
        write_text_atomic(sb / "EVIDENCE_PACK.md", pack)
        if where in ("review", "judge"):
            sub = GUIDED_REVIEW_DIR if where == "review" else "judge_review"
            write_text_atomic(sb / sub / "EVIDENCE_PACK.md", pack)
        return cached_ev
    except (OSError, RuntimeError, TypeError, ValueError):
        return None


def _seeded_lookup_tables_present(work: Path, art: Path = None) -> bool:
    """True when a restored tree carries any seeded lookup decision table."""
    names = ("IDENTIFIERS.md", "M2_references.md", "GENE_LEDGER.md",
             "PLACEHOLDER_LOOKUP.md")
    for base in (work, art):
        if base is None:
            continue
        try:
            if any((Path(base) / name).is_file() for name in names):
                return True
        except OSError:
            return False
    return False


def _evidence_cache_publish(ctx: Ctx, cache_dir: Path, sb: Path, work: Path,
                            art: Path, where: str, corpus_digest: str,
                            clean_build: bool = True) -> None:
    """Publish a complete pack atomically; a cache failure is never fatal.

    `clean_build` is False for a cache MISS on a REUSED sandbox: its session
    tables carry the previous agent's dispositions (`_seed_write` keeps them),
    so publishing here would make the next cache hit seed another session with
    those verdicts. Wait for a fresh build to publish.
    """
    tmp = None
    if not clean_build:
        return
    try:
        # Never publish a link: a symlink in an agent-writable tree would turn
        # the next cache hit into a read outside the sandbox.
        if _cache_tree_problem(work) or (art is not None and art.is_dir()
                                         and _cache_tree_problem(art)):
            return
        # A symlinked `_cache/evidence` (or an ancestor) would redirect the
        # mkdtemp/os.replace/rmtree of a cache publish outside the root (F56).
        _refuse_symlinked_parent(cache_dir / "_")
        base = cache_dir.parent
        base.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix=".tmp-evidence-", dir=base))
        # Copy ONLY the documented evidence members. `copytree(work)` also
        # carried agent-authored notes and extracted data (and a binary file
        # then made every later hit fail), while the cache's contract is the
        # orchestrator's pack, not a snapshot of the session's work tree (F05).
        for _src, _dst in ((work, tmp / "work"), (art, tmp / "artifacts")):
            if _src is None or not Path(_src).is_dir():
                continue
            safe_mkdir(_dst)
            for _p in Path(_src).iterdir():
                if (_p.is_file() and not _p.is_symlink()
                        and _cache_member_allowed(_p.name)):
                    shutil.copy2(_p, _dst / _p.name)
        pack = sb / "EVIDENCE_PACK.md"
        if pack.is_file() and not pack.is_symlink():
            shutil.copy2(pack, tmp / "EVIDENCE_PACK.md")
        lookup_incomplete = _evidence_lookup_incomplete(work)
        if placeholder_lookup_of(ctx) == "online" and lookup_incomplete:
            # Do not publish a degraded online pack: a later retry must look
            # again (and the offline mode has its own cache key).
            rmtree_force(tmp, ignore_errors=True)
            return
        write_json_atomic(tmp / "CACHE.json", {
            "version": EVIDENCE_CACHE_VERSION, "where": where,
            "corpus": corpus_digest, "built_at": utcnow(),
            "lookup": placeholder_lookup_of(ctx),
            "lookup_complete": not lookup_incomplete})
        # A corrupt/partial entry must be REPLACED, not preserved: dropping the
        # fresh temp dir would keep the unusable cache forever.
        if cache_dir.exists():
            rmtree_force(cache_dir, ignore_errors=True)
        os.replace(tmp, cache_dir)
    except (OSError, RuntimeError, TypeError, ValueError):
        if tmp is not None:
            rmtree_force(tmp, ignore_errors=True)


def evidence_cache_begin(ctx, sb, work, art, corpus_dir, where):
    """Start the evidence-pack cache: a hit's dict, a miss's (dir, digest), or None."""
    root = getattr(ctx, "root", None)
    info = _evidence_cache_key(ctx, corpus_dir, where) if root is not None else None
    if not info:
        print(f"  [{sb.name}] evidence seed 1/4: corpus {where} scan ...", flush=True)
        return None
    cache_dir = root / EVIDENCE_CACHE_REL / info[0]
    print(f"  [{sb.name}] evidence seed 1/4: corpus {where} scan "
          f"(cache {info[0][:12]}) ...", flush=True)
    cached = _evidence_cache_restore(ctx, cache_dir, sb, work, art, corpus_dir, where,
                                     info[1])
    if cached is not None:
        # A cache hit skips `seed_provenance_pack` (and its snapshot write), so
        # re-render the orchestrator-owned lookup pin for THIS sandbox from the
        # restored PROVENANCE.json. A hit that restored seeded lookup tables
        # without a usable PROVENANCE.json is partial: rebuild instead (R01).
        if where in ("review", "audit", "stage"):
            prov = read_json(work / "PROVENANCE.json", revive=False, lenient=True)
            try:
                pinned = _write_seed_lookup_snapshot_from_provenance(
                    ctx, sb, where, prov)
            except Exception:                                     # noqa: BLE001
                pinned = False
            if not pinned and _seeded_lookup_tables_present(work, art):
                return None
        seed_format_policy_file(ctx, sb)
        if where == "stage":
            pin_m30_seed(sb, cached)
        print(f"  [{sb.name}] evidence seed: cache hit", flush=True)
        return cached
    return cache_dir, info[1]


def evidence_cache_finish(ctx, cache_dir, sb, work, art, where,
                          corpus_digest=None, clean_build: bool = True):
    """Publish a freshly built pack; never fatal, never part of the digest."""
    if cache_dir is not None:
        _evidence_cache_publish(ctx, cache_dir, sb, work, art, where, corpus_digest,
                                clean_build=clean_build)


def evidence_seed_phase(sb, step, label):
    """One flushed boundary line for the long silent evidence-pack build."""
    print(f"  [{sb.name}] evidence seed {step}: {label} ...", flush=True)


def m30_seed_pin_path(sb: Path) -> Path:
    """The orchestrator-owned pin of a stage sandbox's M30 row identities.

    `seed_evidence_pack` writes the M30 hierarchy rows into the sandbox's own
    `work/CODE_SCANS.json`, which the session is also asked to dispose in
    place. That makes it agent-writable, so it cannot also be the reference the
    row-identity gate trusts (F39). The pin lives BESIDE the sandbox (in the
    root's runs directory), not inside the agent's tree; `m30_hierarchy_problems`
    reads it first and treats a missing pin in a real session sandbox (one with
    PROMPT.md) as "the identity check cannot run", never as a fallback to the
    live file.
    """
    sb = Path(sb)
    return sb.parent / f"{sb.name}.m30_seed.json"


def pin_m30_seed(sb: Path, ev: dict) -> Path:
    """Write the M30 row-identity pin beside `sb` (outside the agent's tree)."""
    path = m30_seed_pin_path(sb)
    write_json_atomic(path, {"hierarchy": (ev or {}).get("hierarchy") or {}})
    return path


def lookup_progress(label, index, target):
    """A flushed heartbeat on every uncached public-API query (1, 8, 16, ...)."""
    if index == 1 or index % 8 == 0:
        print(f"  [{label}] lookup {index}: {target.get('kind')} "
              f"{str(target.get('query'))[:80]!r} (timeout {LOOKUP_TIMEOUT:g}s)",
              flush=True)


def module_manifest(base_dir: Path) -> dict:
    """{name: sha256} for the driver's sibling modules and frozen asset dirs."""
    out = {}
    for name in PIPELINE_MODULE_FILES:
        q = Path(base_dir) / name
        try:
            if not q.is_file():
                out[name] = None
            else:
                out[name] = sha256_file(q)
        except OSError:
            # Exists but cannot be hashed: distinct from absent, so the frozen
            # manifest can report an UNVERIFIED module (F120).
            out[name] = "<unreadable>"
    for name in (PIPELINE_ASSET_DIRS + PIPELINE_VENUE_ASSET_DIRS
                 + PIPELINE_SKILL_ASSET_DIRS):
        out[name] = asset_dir_digest(base_dir, name)
    return out


def _fsync_dir(path: Path) -> None:
    """Make a directory entry durable (the rename in an atomic write)."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError as e:
        if e.errno not in _FSYNC_UNSUPPORTED_ERRNOS:
            raise
    finally:
        os.close(fd)


def _edit_distance_at_most(left: str, right: str, limit: int = 2) -> bool:
    """Whether two short strings differ by at most `limit` edits (banded).

    Used for a one-or-two-character correction of an e-mail DOMAIN, where the
    local part is identical: `uni-leipzig.dde` vs `uni-leipzig.de` is one insertion.
    """
    a, b = str(left or ""), str(right or "")
    if abs(len(a) - len(b)) > limit:
        return False
    # Strip the common prefix/suffix FIRST: two long near-identical addresses
    # share almost every character, so this reduces the DP to the differing
    # window. The band below then bounds the work to O(n*limit) cells instead of
    # the old full O(n*m) matrix an agent-written address could stall (F079).
    _pre = 0
    while _pre < len(a) and _pre < len(b) and a[_pre] == b[_pre]:
        _pre += 1
    a, b = a[_pre:], b[_pre:]
    _suf = 0
    while _suf < len(a) and _suf < len(b) and a[-1 - _suf] == b[-1 - _suf]:
        _suf += 1
    if _suf:
        a, b = a[:len(a) - _suf], b[:len(b) - _suf]
    if abs(len(a) - len(b)) > limit:
        return False
    n, m = len(a), len(b)
    if not n or not m:
        return max(n, m) <= limit
    INF = limit + 1
    prev = [INF] * (m + 1)
    for j in range(min(m, limit) + 1):
        prev[j] = j
    for i in range(1, n + 1):
        cur = [INF] * (m + 1)
        if i <= limit:
            cur[0] = i
        lo, hi = max(1, i - limit), min(m, i + limit)
        for j in range(lo, hi + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
        if min(cur[lo:hi + 1]) > limit:
            return False
        prev = cur
    return prev[m] <= limit


def _email_is_near_correction(removed: str, delivered: str) -> bool:
    """Whether `delivered` is a small correction of `removed`, not another person.

    The same local part and a domain within two edits. A corrected address
    (`user@uni-leipzig.dde` replaced by the in-corpus `user@uni-leipzig.de`) used to be
    reported as a REMOVED contact fact -- "never remove it to resolve a finding"
    -- although the revision had done exactly the right thing.
    """
    r_local, _, r_dom = str(removed or "").casefold().partition("@")
    d_local, _, d_dom = str(delivered or "").casefold().partition("@")
    if not r_dom or not d_dom or not r_local or r_local != d_local:
        return False
    if len(removed) > 320 or len(delivered) > 320:
        return False                    # not a valid address (RFC 5321 ceiling)
    return _edit_distance_at_most(r_dom, d_dom, 2)


# ---- text/XML helpers moved here to keep p04 under the 10,000-line cap ----

def _looks_like_utf16(raw: bytes) -> bool:
    """True for a UTF-16 BOM or the alternating-NUL pattern of BOM-less text."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return True
    if len(raw) < 2 or b"\x00" not in raw:
        return False
    even_nul = raw[0::2].count(0)
    odd_nul = raw[1::2].count(0)
    quarter = len(raw) // 4
    return (odd_nul > quarter and even_nul <= quarter) or \
           (even_nul > quarter and odd_nul <= quarter)



def _decode_text_source(raw: bytes, errors: str = "replace") -> str:
    """Decode a text artifact, honouring a BOM and BOM-less UTF-16.

    `raw.decode("utf-8", "replace")` turned a Windows 'Save as text' UTF-16LE
    file into NUL-separated mojibake: every heading test failed, the length
    scan put the source in `skipped`, and no coverage gap was reported (F113).
    UTF-8 bytes never contain a NUL, so a NUL pattern is a safe signal here;
    the ratio test keeps an incidental NUL in a binary-ish "text" file on the
    UTF-8-with-replacement path.
    """
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors)
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16", errors)
    if b"\x00" in raw and len(raw) >= 2:
        even_nul = raw[0::2].count(0)
        odd_nul = raw[1::2].count(0)
        quarter = len(raw) // 4
        if odd_nul > quarter and even_nul <= quarter:
            return raw.decode("utf-16-le", errors)
        if even_nul > quarter and odd_nul <= quarter:
            return raw.decode("utf-16-be", errors)
    return raw.decode("utf-8", errors)


def blank_math_environments(text: str) -> str:
    r"""`text` without the bodies of display-math environments (newlines kept).

    A manual find loop: the lazy `\begin{...}.*?\end{...}` regex rescanned to
    EOF for every unmatched opener, so 16k unclosed `\begin{equation}` took
    15 seconds. An unclosed environment is blanked once and the scan stops.
    """
    text = str(text or "")
    begin_re = re.compile(
        r"\\begin\s*\{(equation\*?|align\*?|alignat\*?|eqnarray\*?|gather\*?|"
        r"multline\*?|displaymath|math|split|flalign\*?)\}")
    out, pos = [], 0
    while True:
        m = begin_re.search(text, pos)
        if m is None:
            out.append(text[pos:])
            break
        out.append(text[pos:m.start()])
        env = m.group(1)
        end_re = re.compile(r"\\end\s*\{" + re.escape(env) + r"\}")
        em = end_re.search(text, m.end())
        stop = len(text) if em is None else em.end()
        out.append("\n" * text[m.start():stop].count("\n"))
        pos = stop
        if em is None:
            break
    return "".join(out)



def _mask_xml_comments(xml: str) -> str:
    """`xml` with every XML comment blanked, length preserved.

    A commented-out element is dead markup: reading it as live style usage,
    definition, header/footer reference or proofing marker produced a false
    positive on a package whose real content was clean (F66/F67/F89).

    A manual find loop, not `<!--(?:[^-]|-(?!->))*-->`: that pattern rescanned
    to EOF for every opener when no `-->` existed, so a crafted 64 KB styles
    part took 12 seconds (and 1 MB took tens of minutes).
    """
    if not xml:
        return xml or ""
    out, pos = [], 0
    while True:
        start = xml.find("<!--", pos)
        if start < 0:
            out.append(xml[pos:])
            break
        out.append(xml[pos:start])
        end = xml.find("-->", start + 4)
        stop = len(xml) if end < 0 else end + 3
        # Preserve every newline so line numbers in the masked text still match.
        out.append(re.sub(r"[^\n]", " ", xml[start:stop]))
        pos = stop
    return "".join(out)



def _doc_key(rel: str) -> str:
    p = Path(rel)
    stem = DOC_TOKEN_RE.sub("", p.stem)
    # The stage's content token is not the only renameable part. A package
    # produced from `mainText-FrontiersTemplate-zotero-<old>` may correctly
    # become `mainText-<new>`; pairing only the token-stripped stem made the
    # first look lost and the second look invented, so recovery restored the
    # superseded copy and every retry recreated the same two-token package.
    prev = None
    while prev != stem:
        prev = stem
        stem = DOC_PROVENANCE_SUFFIX_RE.sub("", stem)
    parent = p.parent.as_posix()
    prefix = "" if parent in (".", "") else parent + "/"
    return prefix + stem.lower() + p.suffix.lower()


def _without_bytecode_files(manifest):
    """The manifest without Python bytecode caches.

    Running a helper script inside a read-only input area may create
    `__pycache__/*.pyc`; that is a runtime by-product, not an edit to the
    evidence. The same filter is applied to both expected and current maps.
    """
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), dict):
        return manifest
    files = {rel: digest for rel, digest in manifest["files"].items()
             if not is_bytecode_cache(rel)}
    out = dict(manifest)
    out["files"] = files
    out["count"] = len(files)
    return out


def input_mismatches(ctx: Ctx, rec: dict) -> list:
    """Byte-identity check of every read-only input recorded for a run sandbox."""
    if hash_checks_skipped():
        return []               # not verified (--skip-hash)
    sb = ctx.sandbox_of(rec)
    im = rec.get("inputs_manifest") or {}
    errs = []
    if not isinstance(im, dict):
        return ["inputs_manifest is damaged: it must be an object of area manifests"]
    for area in sorted(im):
        man = im[area]
        if not isinstance(man, dict):
            # The schema accepts any JSON value here, but the integrity check
            # compares a manifest object. Naming the damage keeps a hand-edited
            # state.json from aborting the check with an AttributeError.
            errs.append(f"inputs_manifest[{area!r}] is damaged: it must be a manifest "
                        f"object, not {type(man).__name__}")
            continue
        p = area_dir(sb, area)
        if not p.is_dir():
            errs.append(f"{area}/ is missing from the sandbox")
            continue
        if not manifests_equal(
                _without_bytecode_files(hash_manifest(p, follow_dir_links=True)),
                _without_bytecode_files(man)):
            errs.append(f"{area}/ was modified after the sandbox was built")
    return errs


PROVENANCE_NUMBERS_CACHE_VERSION = 1


def _provenance_numbers_cache_path(ctx, sources, ev=None):
    """A content-addressed cache for the expensive number reconciliation.

    The same corpus is seeded for the review, the audit and the revision
    stages; the tables and written numbers do not change between them. Only
    the layout (`where`) does. This cache is deliberately independent of
    `where`, source layout or artifact target: it caches the reconciled
    NUMBERS rows and the reconcile count, and every layout writes its own
    tables from that data.
    """
    root = getattr(ctx, "root", None)
    if root is None or not sources:
        return None
    try:
        digest = manifest_digest(manifest_for_sources(sources))
        # `_evidence_implementation_digest` already carries the driver, the
        # ordered parts and every frozen module/asset dir (including the
        # format parts where the number scans live).
        impl = _evidence_implementation_digest()
    except Exception:                                             # noqa: BLE001
        return None
    if not digest:
        return None
    try:
        policy = {
            "venue": venue_id_of(ctx),
            "format": format_policy_of(ctx),
            "placeholder_lookup": placeholder_lookup_of(ctx),
        }
    except Exception:                                             # noqa: BLE001
        policy = {}
    try:
        _input_numbers = hashlib.sha256(json.dumps(
            (ev or {}).get("numbers") or {}, sort_keys=True,
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return None
    blob = json.dumps({
        "version": PROVENANCE_NUMBERS_CACHE_VERSION,
        "pipeline": VERSION,
        "implementation": impl,
        "corpus": digest,
        "input_numbers": _input_numbers,
        "config": getattr(ctx, "cfg", None),
        "policy": policy,
    }, sort_keys=True, default=str)
    key = hashlib.sha256(blob.encode("utf-8")).hexdigest()[:24]
    return Path(root) / "_cache" / "provenance" / f"{key}.json"


def _provenance_numbers_cache_read(path):
    try:
        if path is None or path.is_symlink() or not path.is_file():
            return None
        # A cache entry is DATA, never installed through a planted link.
        if _cache_tree_problem(path.parent):
            return None
        data = read_json(path, revive=False, lenient=True)
        if not isinstance(data, dict) \
                or data.get("version") != PROVENANCE_NUMBERS_CACHE_VERSION:
            return None
        rows = data.get("num_rows")
        rec = data.get("reconcile")
        if (not isinstance(rows, list)
                or not all(isinstance(r, dict) for r in rows)
                or not isinstance(rec, dict)):
            return None
        return rows, rec
    except (OSError, RuntimeError, TypeError, ValueError):
        return None


def _provenance_numbers_cache_write(path, rows, rec):
    if path is None:
        return
    try:
        safe_mkdir(path.parent)
        write_json_atomic(path, {"version": PROVENANCE_NUMBERS_CACHE_VERSION,
                                 "num_rows": rows, "reconcile": rec})
    except (OSError, RuntimeError, TypeError, ValueError):
        pass


def _seed_number_rows(ctx, sources, ev, mod):
    """Return (NUMBERS rows, reconcile count), using the content cache.

    The expensive table scan/reconciliation is cached independently of the
    stage layout and of `where`; this helper also adds the coverage-gap row.
    """
    cache = _provenance_numbers_cache_path(ctx, sources, ev)
    cached = _provenance_numbers_cache_read(cache)
    if cached is not None:
        return [dict(r) for r in cached[0]], dict(cached[1])
    coverage = {}
    tables = data_table_texts(sources, coverage=coverage)
    rows = [dict(r) for r in ((ev.get("numbers") or {}).get("rows") or [])]
    if coverage.get("omitted"):
        omitted = list(coverage["omitted"])
        rows.append({
            "document": "", "paragraph": None, "kind": "gap", "number": "", "unit": "",
            "sentence": (f"{len(omitted)} eligible producer file(s) omitted by the "
                         f"{coverage.get('cap')}-file data-table inventory cap; "
                         f"the provenance pack is INCOMPLETE (e.g. "
                         f"{', '.join(omitted[:5])})"),
            "candidate producer": "(truncated - producer-file inventory cap reached)",
            "producer summary": "", "seed check": (
                "these files were not read for provenance; raise the cap or check them "
                "manually")})
    reconcile = mod.reconcile_number_rows(rows, tables)
    _provenance_numbers_cache_write(cache, rows, reconcile)
    return rows, reconcile


def restore_stage_run_formatting(inp: Path, pkg_dir: Path,
                                 aggressive: bool = False) -> dict:
    """Restore lost per-run direct formatting from the stage's input package.

    This is the general form of the caption-weight regression: an editing
    script that rebuilds a paragraph from text and gives every replacement run
    one `w:rPr` can erase italics, bold lead-ins, superscripts, font sizes and
    character styles anywhere, not only in captions. Each candidate DOCX is
    paired with its version-token-free input and the formatter's base-aware
    repair restores the base signatures, preserving live Zotero/complex fields.
    `aggressive` is the rewrite-stage mode (a rewrite may not change formatting
    at all); other stages use the conservative first-run-spread detector.
    """
    mod = _format_module()
    res = {"fixed": [], "unrepaired": [], "structure_lost": [], "errors": [],
           "unpaired": []}
    if mod is None or not hasattr(mod, "restore_paragraph_run_formatting"):
        return res
    if not Path(inp).is_dir() or not Path(pkg_dir).is_dir():
        return res
    base_by_key = {}
    for f in _fmt_corpus_files(Path(inp)):
        base_by_key.setdefault(_package_rel_key(f, inp), []).append(f)
    for f in _fmt_corpus_files(Path(pkg_dir)):
        key = _package_rel_key(f, pkg_dir)
        matches = base_by_key.get(key) or []
        if len(matches) != 1:
            res["unpaired"].append({
                "file": f.name,
                "reason": ("no input document with the same token-free name"
                           if not matches
                           else f"{len(matches)} input documents pair to this name"),
            })
            continue
        try:
            rep = mod.restore_paragraph_run_formatting(
                matches[0], f, aggressive=aggressive)
        except Exception as e:                                        # noqa: BLE001
            res["errors"].append(f"{f.name}: {type(e).__name__}: {e}")
            continue
        if rep.get("fixed"):
            res["fixed"].append({"file": f.name,
                                 "paragraphs": rep.get("fixed") or []})
        if rep.get("unrepaired"):
            res["unrepaired"].append({"file": f.name,
                                      "paragraphs": rep.get("unrepaired") or []})
        if rep.get("structure_lost"):
            res["structure_lost"].append({"file": f.name,
                                          "losses": rep.get("structure_lost") or []})
    return res


def restore_stage_caption_weight(inp: Path, pkg_dir: Path) -> dict:
    """Restore caption-body bold weight from the stage's own input package.

    The formatter scan now reports FMT-T2e when a caption body carries its
    bold label's weight while sibling captions keep a roman body. A mechanical
    de-bolding is not safe without the baseline: the legend body legitimately
    contains bold panel labels (`a`, `b`, ...), and dropping every bold run would
    lose them. This helper pairs each candidate DOCX with its version-token-free
    input and restores the BASE caption's per-character bold pattern, leaving
    live Zotero fields and every other part byte-identical.

    It runs before the stage's format normalization so the artifact scans see
    the repaired package, and returns the fixed-caption report for the stage
    record. A failed pair is recorded; it never aborts the other pairs.
    """
    mod = _format_module()
    res = {"fixed": [], "errors": [], "unpaired": []}
    if mod is None or not hasattr(mod, "restore_caption_body_weight"):
        return res
    if not Path(inp).is_dir() or not Path(pkg_dir).is_dir():
        return res
    base_by_key = {}
    for f in _fmt_corpus_files(Path(inp)):
        base_by_key.setdefault(_package_rel_key(f, inp), []).append(f)
    for f in _fmt_corpus_files(Path(pkg_dir)):
        key = _package_rel_key(f, pkg_dir)
        matches = base_by_key.get(key) or []
        if len(matches) != 1:
            res["unpaired"].append({
                "file": f.name,
                "reason": ("no input document with the same token-free name"
                           if not matches
                           else f"{len(matches)} input documents pair to this name"),
            })
            continue
        try:
            rep = mod.restore_caption_body_weight(matches[0], f)
        except Exception as e:                                        # noqa: BLE001
            res["errors"].append(f"{f.name}: {type(e).__name__}: {e}")
            continue
        if rep.get("changed"):
            res["fixed"].append({"file": f.name, "captions": rep.get("fixed") or []})
    return res


def restore_stage_word_formatting(rec: dict, inp: Path, pkg_dir: Path,
                                 warns: list, errs: list) -> None:
    """The one stage-postcheck entry point for base-aware Word formatting repair.

    It runs BEFORE `normalize_formatting_in_dir`: the generic run-format restore
    (aggressive for rewrite arms, conservative otherwise), then the targeted
    caption-weight fallback. Problems are recorded on `rec` and the warnings/
    errors lists; a detected-but-unrepaired flattening fails the stage.
    """
    rec["run_format_fix"] = restore_stage_run_formatting(
        inp, pkg_dir, aggressive=(rec.get("kind") == "rewrite"))
    for _item in rec["run_format_fix"].get("fixed") or []:
        warns.append(f"FORMAT-FIX: restored run formatting from the stage input in "
                     f"{_item.get('file')} ({len(_item.get('paragraphs') or [])} "
                     f"paragraph(s))")
    for _err in rec["run_format_fix"].get("errors") or []:
        warns.append(f"FORMAT-FIX: could not restore run formatting: {_err}")
    for _item in rec["run_format_fix"].get("unpaired") or []:
        warns.append(f"FORMAT-FIX: could not pair {_item.get('file')} with a unique "
                     f"stage input document for the run-format check "
                     f"({_item.get('reason')})")
    for _item in rec["run_format_fix"].get("unrepaired") or []:
        _ps = ", ".join(f"p{x.get('paragraph')}" for x in (_item.get("paragraphs") or [])[:6])
        errs.append(f"FORMAT-FIX: {rec['id']}: {_item.get('file')} carries flattened "
                    f"paragraph formatting that could not be restored from the stage input "
                    f"({_ps}); the package must not be pinned or judged with formatting lost")
    for _item in rec["run_format_fix"].get("structure_lost") or []:
        _tags = sorted({str(x.get("tag")) for x in (_item.get("losses") or [])})
        _ps = ", ".join(f"p{x.get('paragraph')}" for x in (_item.get("losses") or [])[:6])
        errs.append(f"FORMAT-FIX: {rec['id']}: {_item.get('file')} dropped paragraph "
                    f"structure present in the stage input ({', '.join(_tags)}; {_ps}); "
                    f"a rewrite may not drop hyperlinks, drawings, bookmarks, fields, "
                    f"breaks/tabs or paragraph properties")
    rec["caption_weight_fix"] = restore_stage_caption_weight(inp, pkg_dir)
    for _item in rec["caption_weight_fix"].get("fixed") or []:
        _caps = ", ".join(str(c.get("caption")) for c in (_item.get("captions") or []))
        warns.append(f"FORMAT-FIX: restored caption body weight from the stage input in "
                     f"{_item.get('file')} ({_caps}); the caption label stays bold and "
                     f"deliberate panel labels keep their weight")
    for _err in rec["caption_weight_fix"].get("errors") or []:
        warns.append(f"FORMAT-FIX: could not restore caption body weight: {_err}")
    for _item in rec["caption_weight_fix"].get("unpaired") or []:
        warns.append(f"FORMAT-FIX: could not pair {_item.get('file')} with a unique "
                     f"stage input document for the caption-weight check "
                     f"({_item.get('reason')})")


def _fact_unit_location(item):
    """A document:line location for a content unit, or the item text itself."""
    unit = item[0] if (isinstance(item, (tuple, list)) and item) else item
    if isinstance(unit, dict):
        return f"{unit.get('document') or '?'}:{int(unit.get('line') or 0)}"
    return str(unit)


def _compact_fact_items(items, one, limit: int = 50) -> str:
    """List a gate's items with bounded detail and LOCATIONS for the remainder.

    Hiding the sixth item behind a bare `...` leaves the agent no location to
    repair. The added-value message already used this shape; the loss/unit and
    content-edit messages use it too so a fix-five-fail-on-the-sixth loop cannot
    recur. The remainder is bounded to locations, not full sentence text.
    """
    items = list(items)
    shown, rest = items[:limit], items[limit:]
    body = "; ".join(one(x) for x in shown)
    if rest:
        locs = ", ".join(_fact_unit_location(x) for x in rest)
        body += f"; and {len(rest)} more at {locs}"
    return body


def _fact_loss_message(lost, label: str) -> str:
    def one(item):
        unit, tokens = item
        return (f"{unit.get('document') or '?'}:{int(unit.get('line') or 0)} lost "
                f"{', '.join(sorted(set(tokens)))} "
                f"({str(unit.get('text') or '')[:80]})")

    return (f"{label}{len(lost)} deleted content unit(s) carry a value or identifier that no "
            f"surviving sentence states: " + _compact_fact_items(lost, one)
            + ". A wrong value, name, definition or claim is repaired by writing the CORRECT "
              "fact in place (rule D8); removing the sentence that carries it is not a repair. "
              "If the value cannot be decided from the package, record it in "
              "README-AUTHOR-TO-COMPLETE.md or MANUAL_STEPS.md as manual-required with the "
              "value to restore -- that record clears this gate; do not drop it silently.")


def _fact_unit_change_message(changed, label: str) -> str:
    def one(item):
        unit, printed, others = item
        return (f"{unit.get('document') or '?'}:{int(unit.get('line') or 0)} {printed!r} "
                f"survives only as {', '.join(others)}")

    return (f"{label}{len(changed)} measurement(s) keep the number but change its UNIT: "
            + _compact_fact_items(changed, one)
            + ". A unit is part of the fact: when the BASE unit was itself the defect, "
              "record the corrected measurement (value AND unit) in "
              "README-AUTHOR-TO-COMPLETE.md/MANUAL_STEPS.md with its evidence and make a "
              "unit-only edit -- a RECORDED pure unit fix is a correction and passes this "
              "gate; do not change a unit as a side effect of rewriting the sentence, and "
              "do not let a surviving sentence in another unit hide the change.")


def _fact_pair_added_message(added, label: str) -> str:
    def one(item):
        unit, tokens = item
        return (f"{unit.get('document') or '?'}:{int(unit.get('line') or 0)} added "
                f"{', '.join(sorted(set(tokens)))} "
                f"({str(unit.get('text') or '')[:80]})")

    shown = list(added[:50])
    rest = list(added[50:])
    body = "; ".join(one(x) for x in shown)
    if rest:
        locs = ", ".join(
            f"{unit.get('document') or '?'}:{int(unit.get('line') or 0)}"
            for unit, _tokens in rest)
        body += f"; and {len(rest)} more at {locs}"
    donor_note = ""
    if label.strip().lower().startswith("integrate"):
        donor_note = (" An integration port does not make a donor's value a replacement: a "
                      "value the self/ sentence does not state is still a new fact, even when "
                      "a donor states it. The donor's author hand-off is not in others/<id>/.")
    return (f"{label}{len(added)} surviving statement(s) gained a value or identifier that "
            f"the base submitted sentence did not state and did not replace: " + body
            + ". A measurement, count or identifier is corrected in place (one value replaces "
              "another), never appended as a new fact." + donor_note + " If the new fact is "
              "independently evidenced, record it in README-AUTHOR-TO-COMPLETE.md or "
              "MANUAL_STEPS.md with that evidence; otherwise remove it.")
