# -*- coding: utf-8 -*-
# Part 32/33 of the pipeline -- executed by the loader, in order, in the
# loader's own module globals. Helper blocks moved here to keep every ordered
# implementation part under the 10,000-line ceiling.
from __future__ import annotations

from bisect import bisect_left, bisect_right

# ---- CPU limits for LLM sessions and their deterministic work ----
_SESSION_CPU_SECONDS = 3600
_ABORT_AGENT_LAUNCHES = threading.Event()
_CPU_LIMIT_EXEC = """
import resource
import sys
import os
import signal

budget = int(sys.argv[1])
soft, hard = resource.getrlimit(resource.RLIMIT_CPU)
if hard == resource.RLIM_INFINITY or hard > budget:
    hard = budget
    ceiling = max(1, hard - 1)
    soft = ceiling if soft == resource.RLIM_INFINITY else min(soft, ceiling)
    resource.setrlimit(resource.RLIMIT_CPU, (soft, hard))
# Match Popen's restore_signals behavior after Python's own signal setup.
for name in ("SIGPIPE", "SIGXFZ", "SIGXFSZ", "SIGXCPU"):
    if hasattr(signal, name):
        signal.signal(getattr(signal, name), signal.SIG_DFL)
try:
    os.execvpe(sys.argv[2], sys.argv[2:], os.environ)
except FileNotFoundError as exc:
    print(f"paper-agent-exec: {exc}", file=sys.stderr)
    sys.exit(127)
except OSError as exc:
    print(f"paper-agent-exec: {exc}", file=sys.stderr)
    sys.exit(126)
"""


def _cpu_limited_agent_command(cmd: list) -> list:
    if os.name != "posix":
        return cmd
    # Apply the limit before any harness subprocess exists. Popen's
    # preexec_fn can deadlock when stage executors have multiple threads.
    return [sys.executable, "-I", "-S", "-c", _CPU_LIMIT_EXEC,
            str(_SESSION_CPU_SECONDS), *cmd]


def _linux_cpu_stat(path: str):
    try:
        with open(path, "rb") as stat_file:
            # comm can contain both spaces and closing parentheses.
            fields = stat_file.read().rsplit(b")", 1)[1].split()
        return int(fields[1]), int(fields[3]), fields[19], sum(map(int, fields[11:15]))
    except (OSError, ValueError, IndexError):
        return None  # The process may have exited or belong to another user.


def _linux_sessions_over_budget(sessions: set, limit: int) -> set:
    """Find agent sessions whose live and reaped members used the CPU budget."""
    totals = Counter()
    members = {}
    with os.scandir("/proc") as entries:
        for entry in entries:
            if not entry.name.isdecimal():
                continue
            sample = _linux_cpu_stat(f"{entry.path}/stat")
            if sample is None or sample[1] not in sessions:
                continue
            _parent, session, _started, ticks = sample
            members.setdefault(session, {})[int(entry.name)] = sample
            totals[session] += ticks
    over = set()
    for session, ticks in totals.items():
        if ticks < limit:
            continue
        # Verify the apparent overrun in parent-before-child order. A child
        # reaped mid-snapshot could otherwise be counted once in its own stat
        # and again in its parent's cumulative child time.
        records = members[session]
        children, pending = {}, []
        for pid, (parent, _session, _started, _ticks) in records.items():
            if parent in records:
                children.setdefault(parent, []).append(pid)
            else:
                pending.append(pid)
        total = 0
        while pending:
            pid = pending.pop()
            sample = _linux_cpu_stat(f"/proc/{pid}/stat")
            if sample is None or sample[:3] != records[pid][:3]:
                continue
            total += sample[3]
            pending.extend(children.get(pid, ()))
        if total >= limit:
            over.add(session)
    return over


_CPU_WATCH = {}
_CPU_WATCH_THREAD = None


def _watch_agent_cpu():
    """Sample all active Linux sessions from one thread, independent of jobs."""
    global _CPU_WATCH_THREAD
    ticks_per_second = os.sysconf("SC_CLK_TCK")
    while True:
        with _ACTIVE_AGENT_LOCK:
            snapshot = list(_CPU_WATCH.items())
            if not snapshot:
                _CPU_WATCH_THREAD = None
                return
        try:
            over = _linux_sessions_over_budget({proc.pid for proc, _hit in snapshot},
                                               ticks_per_second * _SESSION_CPU_SECONDS)
        except OSError:
            over = set()  # The inherited per-process limit still applies.
        for proc, hit in snapshot:
            if proc.pid not in over:
                continue
            with _ACTIVE_AGENT_LOCK:
                if proc not in _CPU_WATCH or proc.poll() is not None or hit.is_set():
                    continue
                hit.set()
            _terminate_agent_tree(proc, grace=0)
        time.sleep(1.0)


def _watch_agent_cpu_locked(proc, hit):
    global _CPU_WATCH_THREAD
    if not sys.platform.startswith("linux"):
        return
    _CPU_WATCH[proc] = hit
    if _CPU_WATCH_THREAD is None:
        _CPU_WATCH_THREAD = threading.Thread(target=_watch_agent_cpu, daemon=True,
                                             name="agent-cpu-budget")
        _CPU_WATCH_THREAD.start()


class _StageCpuBudgetExceeded(KeyboardInterrupt):
    def __init__(self, operation):
        self.operation = operation
        super().__init__(f"{operation} reached the {_SESSION_CPU_SECONDS}s local CPU budget")


@contextlib.contextmanager
def _stage_cpu_budget(operation):
    if (threading.current_thread() is not threading.main_thread()
            or not hasattr(signal, "ITIMER_PROF")):
        yield
        return
    # A nested phase shares the outer stage's deadline. Keep applications
    # that import the pipeline free to retain their own profiling timer.
    if signal.getitimer(signal.ITIMER_PROF) != (0.0, 0.0):
        yield
        return
    previous = signal.getsignal(signal.SIGPROF)

    def stop(_signum, _frame):
        raise _StageCpuBudgetExceeded(operation)

    signal.signal(signal.SIGPROF, stop)
    try:
        signal.setitimer(signal.ITIMER_PROF, _SESSION_CPU_SECONDS)
        yield
    except _StageCpuBudgetExceeded:
        # Let the interrupted code release its locks before killing processes.
        # Workers can otherwise launch a follow-on audit while the scheduler
        # is stopping and make executor shutdown wait on a new session.
        if _AGENT_INTERRUPT_INSTALLED:
            _ABORT_AGENT_LAUNCHES.set()
        terminate_active_agents()
        raise
    finally:
        signal.setitimer(signal.ITIMER_PROF, 0)
        signal.signal(signal.SIGPROF, previous)


# ---- judge-view scalability helpers (moved from p05) ----
_PDF_OBJECT_HEADER_RE = re.compile(
    rb"(?<![\d.])(\d{1,12})\s+(\d{1,12})\s+obj\b")
_PDF_FALLBACK_BOUNDARY_RE = re.compile(
    rb"(?m)^[^\S\n]*(?:\d+\s+\d+\s+obj\b|trailer\b|xref\b|startxref\b|%%EOF\b)")
_PDF_TRAILER_RE = re.compile(rb"trailer\b")
_PDF_INFO_REFERENCE_RE = re.compile(rb"/Info\s+(\d+)\s+0\s+R")
_PDF_UNCOMPRESSED_OBJECT_RE = re.compile(rb"^[^\S\n]*(\d+)\s+0\s+obj\b.*?endobj",
                                        re.M | re.S)


def _pdf_uncompressed_objects(data: bytes):
    # A header beyond the last endobj cannot match. Searching every such
    # header through the entire remaining PDF can make malformed files quadratic.
    last = data.rfind(b"endobj")
    return _PDF_UNCOMPRESSED_OBJECT_RE.finditer(data, 0, last + 6 if last >= 0 else 0)


def _pdf_object_offsets(data: bytes) -> dict:
    """{(object number, generation): [value offsets]} in one pass over the PDF.

    A PDF stream dictionary usually carries an INDIRECT /Length (`/Length 2 0 R`).
    Resolving it by scanning the whole file for `2 0 obj` for every stream is
    O(streams x file size): on a 17.8 MB plots PDF with thousands of streams it
    took about ten minutes per sanitize. Build the object index once and answer
    every stream's lookup from it. Offsets are in file order, so the first
    occurrence with a numeric value is still the one the old scan returned.
    """
    offsets = {}
    for m in _PDF_OBJECT_HEADER_RE.finditer(data):
        offsets.setdefault((m.group(1), m.group(2)), []).append(m.end())
    return offsets


class _LazyPdfObjectOffsets:
    """A PDF object index that scans the file only when an indirect length needs it."""

    def __init__(self, data: bytes):
        self._data = data
        self._offsets = None
        self._boundaries = None

    def get(self, key, default=()):
        if self._offsets is None:
            self._offsets = _pdf_object_offsets(self._data)
        return self._offsets.get(key, default)

    def next_boundary(self, pos: int) -> int:
        if self._boundaries is None:
            starts, whitespace_starts = [], []
            for match in _PDF_FALLBACK_BOUNDARY_RE.finditer(self._data):
                start = match.start()
                left = start
                while left and self._data[left - 1] in b" \t\n\r\v\f":
                    left -= 1
                # The original multiline search also consumed preceding
                # blank lines. A scan starting in that run starts at pos.
                starts.append(start)
                whitespace_starts.append(
                    self._data.find(b"\n", left, start) + 1 if left else 0)
            self._boundaries = starts, whitespace_starts
        starts, whitespace_starts = self._boundaries
        index = bisect_left(starts, pos)
        return max(pos, whitespace_starts[index]) if index < len(starts) else len(self._data)


def _pdf_trailer_info_ids(data: bytes) -> dict:
    ids = {}
    pos = 0
    while (trailer := _PDF_TRAILER_RE.search(data, pos)) is not None:
        ref = _PDF_INFO_REFERENCE_RE.search(data, trailer.end())
        if ref is None:
            break  # No later trailer can have a following Info reference either.
        ids.setdefault(ref[1], None)
        pos = ref.end()
    return ids


def _pdf_stream_declared_length(data: bytes, dict_bytes: bytes, object_offsets=None):
    """Resolve a stream dictionary's /Length (direct or indirect), or None."""
    if not dict_bytes:
        return None
    m = re.search(rb"/Length\s+(\d+)\b", dict_bytes)
    if not m:
        return None
    token = m.group(1)
    if len(token) > 12:
        return None
    tail = dict_bytes[m.end():]
    rm = re.match(rb"\s+(\d+)\s+R\b", tail)
    if rm is not None:
        if len(rm.group(1)) > 12:
            return None
        num, gen = token, rm.group(1)
        if object_offsets is not None:
            positions = object_offsets.get((num, gen), ())
        else:
            pat = (rb"(?<![\d.])" + num + rb"\s+" + gen + rb"\s+obj\b")
            positions = (om.end() for om in re.finditer(pat, data))
        for pos in positions:
            rest = data[pos:pos + 128].lstrip(b"\x00\t\r\n ")
            vm = re.match(rb"(\d+)\b", rest)
            if vm and len(vm.group(1)) <= 12:
                return int(vm.group(1))
        return None
    try:
        return int(token)
    except ValueError:
        return None


def _view_map_fingerprint(file_map: dict, omitted=None) -> str:
    """Stable identity of a view's rename map and omission set for memo keys."""
    h = hashlib.sha256()
    for old, new in sorted((file_map or {}).items()):
        h.update(str(old).encode("utf-8", "surrogateescape"))
        h.update(b"\0")
        h.update(str(new).encode("utf-8", "surrogateescape"))
        h.update(b"\0")
    for old in sorted((omitted or {}).keys()):
        h.update(b"omitted\0")
        h.update(str(old).encode("utf-8", "surrogateescape"))
        h.update(b"\0")
    return h.hexdigest()


def _transform_view_cached(rel: str, src: Path, file_map: dict, omitted=None,
                           memo: dict = None, map_key: str = None):
    """Transform one file, reusing the result within one materialization.

    `expected_view_digest()` and `build_judge_view()` both need the exact same
    transformed bytes: the digest to compare a view, the builder to write it.
    Without a memo every file was transformed four times per view (the plan,
    the digest, the builder's plan and the builder's write). The memo is scoped
    to one ensure/build call, so it cannot serve a stale corpus later.
    """
    if memo is None:
        return _transform_view_file(rel, src, file_map, omitted)
    if map_key is None:
        map_key = _view_map_fingerprint(file_map, omitted)
    key = (str(rel), map_key)
    if key in memo:
        return memo[key]
    reference_tables = memo.setdefault(("reference_tables", map_key), {})
    out = _transform_view_file(rel, src, file_map, omitted, reference_tables)
    memo[key] = out
    return out


_VIEW_GZIP_CACHE = {}
_VIEW_GZIP_CACHE_BYTES = 0
_VIEW_GZIP_MAX_ENTRIES = 64
_VIEW_GZIP_MAX_BYTES = 16 * 1024 * 1024
_WORD_PREFIX_CACHE = {}
_WORD_PREFIX_CACHE_BYTES = 0
_WORD_PREFIX_CACHE_MAX_BYTES = 16 * 1024 * 1024
_WORD_PREFIX_CACHE_MAX_ENTRIES = 512


def _normalize_word_prefix(payload: bytes) -> bytes:
    global _WORD_PREFIX_CACHE_BYTES
    # Word namespace normalization depends only on this part's bytes.
    # Share it across layouts while keeping final relationship rewrites local.
    if len(payload) > _WORD_PREFIX_CACHE_MAX_BYTES:
        return _canonicalize_word_prefix(payload)
    key = hashlib.sha256(payload).digest()
    with _VIEW_EXPECT_LOCK:
        previous = _WORD_PREFIX_CACHE.get(key)
    if previous is not None:
        return previous
    normalized = _canonicalize_word_prefix(payload)
    with _VIEW_EXPECT_LOCK:
        if (key not in _WORD_PREFIX_CACHE
                and len(_WORD_PREFIX_CACHE) < _WORD_PREFIX_CACHE_MAX_ENTRIES
                and _WORD_PREFIX_CACHE_BYTES + len(normalized) <= _WORD_PREFIX_CACHE_MAX_BYTES):
            _WORD_PREFIX_CACHE[key] = normalized
            _WORD_PREFIX_CACHE_BYTES += len(normalized)
    return normalized


def _gzip_view_payload(payload: bytes) -> bytes:
    global _VIEW_GZIP_CACHE_BYTES
    # Compress only once when different anonymous layouts produce the same
    # final text. Hash after rewriting, so references cannot carry over from a
    # different layout. _gzip_bytes always emits the same identity-free header.
    key = hashlib.sha256(payload).digest()
    with _VIEW_EXPECT_LOCK:
        hit = _VIEW_GZIP_CACHE.get(key)
    if hit is not None:
        return hit
    data = _gzip_bytes(payload)
    # Give archives their own small budget so evidence tables cannot exhaust
    # the cache for PDF and OOXML sanitization.
    with _VIEW_EXPECT_LOCK:
        if (key not in _VIEW_GZIP_CACHE
                and len(_VIEW_GZIP_CACHE) < _VIEW_GZIP_MAX_ENTRIES
                and _VIEW_GZIP_CACHE_BYTES + len(data) <= _VIEW_GZIP_MAX_BYTES):
            _VIEW_GZIP_CACHE[key] = data
            _VIEW_GZIP_CACHE_BYTES += len(data)
    return data


# ---- _rewrite_view_references (moved from an earlier part) ----
_VIEW_URI_RE = re.compile(r"""(?<![A-Za-z0-9+.-])([0-9+.-]*)([A-Za-z][A-Za-z0-9+.-]*://[^\s"'<>]+)""")
_VIEW_URL_MARKER_RE = re.compile("\ue000([0-9]+)\ue001")
_VIEW_PATH_MARKER_RE = re.compile("\ue002([0-9]+)\ue003")


def _stash_view_urls(text: str) -> tuple:
    urls = []
    if "://" not in text:
        return text, urls

    def stash(match):
        urls.append(match[2])
        return match[1] + "\ue000%d\ue001" % (len(urls) - 1)

    # Enter the scheme matcher at most once per ASCII scheme-character run.
    # Preserve any prefix the old search skipped before the first letter.
    return _VIEW_URI_RE.sub(stash, text), urls


def _restore_view_markers(text: str, values: list, opening: str, closing: str,
                          pattern) -> str:
    if not values:
        return text
    markers = {str(i): value for i, value in enumerate(values)}
    if any(opening in value or closing in value or not value
           or (value.isascii() and value.isdecimal()) for value in values):
        # Preserve sequential substitution if the input itself uses the
        # private-use delimiters, including markers formed at a splice.
        for key, value in markers.items():
            text = text.replace(opening + key + closing, value)
        return text
    return pattern.sub(lambda match: markers.get(match[1], match[0]), text)


def _view_reference_keys(text: str, replacements: dict) -> list:
    """Keep the longest-first order and skip absent literals in large inputs."""
    if len(text) < 64 * 1024:
        return sorted(replacements, key=len, reverse=True)
    # Check common endings first (typically file extensions). Cap substring
    # searches per pass and let the regex handle any literals still undecided.
    probes_left = 32
    suffix_present = {}
    keys = []
    for key in replacements:
        suffix = key[-4:]
        if probes_left and suffix not in suffix_present:
            suffix_present[suffix] = suffix in text
            probes_left -= 1
        if not suffix_present.get(suffix, True):
            continue
        if probes_left:
            probes_left -= 1
            if key not in text:
                continue
        keys.append(key)
    return sorted(keys, key=len, reverse=True)


def _view_reference_tables(file_map: dict, old_dir: str, new_dir: str) -> tuple:
    subs = {}
    stems = {}
    stems_source = {}
    stems_bib = {}
    stems_target = {}
    stems_sty = {}
    stems_cls = {}
    stems_bst = {}
    dir_map = {}
    # Ambiguity is PER TABLE: `plot` may be an ambiguous SOURCE stem (two
    # `plot.tex` in different directories) while the TARGET stem `plot` names
    # one image. A global set made the source clash suppress the valid
    # `\includegraphics{plot}` rewrite, leaving a dangling reference (R03).
    ambiguous = {}

    def add(mapping, old, new):
        amb = ambiguous.setdefault(id(mapping), set())
        if not old or old == new or old in amb:
            return
        if old in mapping and mapping[old] != new:
            # A bare basename that names TWO different package files cannot be
            # rewritten globally: the first insertion used to win and could point
            # at the wrong directory (F17). Keep the exact/relative mappings and
            # let the command-specific resolver decide.
            mapping.pop(old, None)
            amb.add(old)
            return
        mapping[old] = new

    for o, n in file_map.items():
        o_base, n_base = posixpath.basename(o), posixpath.basename(n)
        o_rel, n_rel = posixpath.relpath(o, old_dir), posixpath.relpath(n, new_dir)
        o_stem, n_stem = _latex_stem(o_rel), _latex_stem(n_rel)
        o_bstem, n_bstem = _latex_stem(o_base), _latex_stem(n_base)
        # The same source contributes a path-relative alias and a basename
        # alias. When both spellings are one key, the relative (destination-
        # aware) mapping is the one to keep: adding the basename form as a
        # second value made the file disagree with itself and marked the key
        # ambiguous, which suppressed a valid rewrite (R03).
        add(subs, o_rel, n_rel)
        if o_base != o_rel:
            add(subs, o_base, n_base)
        suffix = Path(o).suffix.lower()
        if suffix in VIEW_LATEX_TARGET_EXTS:
            # A target (`plot.pdf`) is what \includegraphics{plot} means.
            add(stems_target, o_stem, n_stem)
            if o_bstem != o_stem:
                add(stems_target, o_bstem, n_bstem)
        if suffix in (VIEW_LATEX_TARGET_EXTS + VIEW_LATEX_SOURCE_EXTS):
            add(stems, o_stem, n_stem)
            if o_bstem != o_stem:
                add(stems, o_bstem, n_bstem)
        if suffix in VIEW_LATEX_SOURCE_EXTS:
            # `\input{fig1}` means the SOURCE `fig1.tex`, never the image
            # `fig1.png` that shares the stem; mixing both in one table let a
            # shuffled directory order rewrite the input to an image.
            add(stems_source, o_stem, n_stem)
            if o_bstem != o_stem:
                add(stems_source, o_bstem, n_bstem)
        if suffix == ".bib":
            # A `.bib` has its own stem table: when main.tex and main.bib share
            # a stem, keeping both in one table cancelled the bibliography
            # rewrite and left \bibliography{main} dangling in the judge view
            # (F48).
            add(stems_bib, o_stem, n_stem)
            if o_bstem != o_stem:
                add(stems_bib, o_bstem, n_bstem)
        if suffix == ".sty":
            add(stems_sty, o_stem, n_stem)
            if o_bstem != o_stem:
                add(stems_sty, o_bstem, n_bstem)
        elif suffix == ".cls":
            add(stems_cls, o_stem, n_stem)
            if o_bstem != o_stem:
                add(stems_cls, o_bstem, n_bstem)
        elif suffix == ".bst":
            add(stems_bst, o_stem, n_stem)
            if o_bstem != o_stem:
                add(stems_bst, o_bstem, n_bstem)
        o_dir, n_dir = posixpath.dirname(o), posixpath.dirname(n)
        if o_dir:
            add(dir_map, posixpath.relpath(o_dir, old_dir), posixpath.relpath(n_dir, new_dir))
    # Package-root-relative file paths and directory prefixes in prose/code
    # files. The relative-to-referring-file mappings above rewrite only bare
    # basenames, so `python3 code/a.py --zip raw-data/x.zip` kept the source
    # directory names dangling after the view renamed them (F12). Exact
    # root-relative file paths are rewritten BEFORE the basename pass (so a
    # full path is not reduced to a dangling directory); root-relative
    # directory prefixes run after LaTeX/graphicspath handling, where there
    # are no command arguments left to break.
    _root_files, _root_dirs = {}, {}
    _evidence_areas = ("raw-data", "human-review-feedback", "llm-review-feedback",
                       "raw_data")

    def _add_root(mapping, old, new):
        if not old or old == new:
            return
        if old in mapping and mapping[old] != new:
            mapping.pop(old, None)
            return
        mapping[old] = new

    for o, n in file_map.items():
        _add_root(_root_files, o, n)
        _od, _nd = posixpath.dirname(o), posixpath.dirname(n)
        if _od and _nd:
            _segs, _nsegs = _od.split("/"), _nd.split("/")
            if _segs[0] in _evidence_areas and _nsegs[0] == "evidence":
                _canon = "raw-data" if _segs[0] == "raw_data" else _segs[0]
                _add_root(_root_dirs, _segs[0] + "/", "evidence/" + _canon + "/")
                if len(_segs) >= 2 and len(_nsegs) >= len(_segs) + 1:
                    _add_root(_root_dirs, _od + "/", _nd + "/")
                    for _j in range(2, len(_segs)):
                        _old_p = "/".join(_segs[:_j]) + "/"
                        _new_p = "/".join(_nsegs[:len(_nsegs) - (len(_segs) - _j)]) + "/"
                        _add_root(_root_dirs, _old_p, _new_p)
            else:
                _add_root(_root_dirs, _od + "/", _nd + "/")
    return (subs, stems, stems_source, stems_bib, stems_target, stems_sty,
            stems_cls, stems_bst, dir_map, _root_files, _root_dirs)


def _rewrite_view_references(text: str, old_rel: str, new_rel: str, file_map: dict,
                             omitted=None, reference_tables=None) -> str:
    """Rewrite references to anonymous paths and remove references to omitted files."""
    old_dir = posixpath.dirname(old_rel) or "."
    new_dir = posixpath.dirname(new_rel) or "."
    key = old_dir, new_dir
    tables = reference_tables.get(key) if reference_tables is not None else None
    if tables is None:
        tables = _view_reference_tables(file_map, old_dir, new_dir)
        # A layout may have one text file per directory. Bound memo growth
        # by the number of input paths held across these directory tables.
        if (reference_tables is not None
                and (len(reference_tables) + 1) * max(1, len(file_map)) <= 8192):
            reference_tables[key] = tables
    (subs, stems, stems_source, stems_bib, stems_target, stems_sty,
     stems_cls, stems_bst, dir_map, _root_files, _root_dirs) = tables

    # Keep external URLs intact even when they end in a local filename.
    text, _urls = _stash_view_urls(text)
    _root_stash = []
    keys = _view_reference_keys(text, _root_files)
    if keys:
        pat = re.compile(r"(?<![A-Za-z0-9_\\])("
                         + "|".join(re.escape(k) for k in keys)
                         + r")(?![A-Za-z0-9_])")
        def _stash_root(m):
            _root_stash.append(_root_files[m.group(1)])
            return "\ue002%d\ue003" % (len(_root_stash) - 1)
        text = pat.sub(_stash_root, text)
    keys = _view_reference_keys(text, subs)
    if keys:
        pat = re.compile(r"(?<![A-Za-z0-9_\\])(" + "|".join(re.escape(k) for k in keys)
                         + r")(?![A-Za-z0-9_])")
        text = pat.sub(lambda m: subs[m.group(1)], text)
    if "\\" in text and (stems or stems_bib or stems_sty or stems_cls or stems_bst or omitted):
        cmd_pat = re.compile(r"\\(?P<cmd>" + "|".join(LATEX_REF_CMDS)
                             + r")\b\*?(\s*\[[^\]]*\])?\s*\{([^{}]*)\}")

        def _ref_target_omitted(cmd, arg):
            """True when this command's target is a file the view omitted."""
            if not omitted:
                return False
            if cmd == "includegraphics":
                exts = VIEW_LATEX_TARGET_EXTS
            elif cmd == "usepackage":
                exts = (".sty",)
            elif cmd == "documentclass":
                exts = (".cls",)
            elif cmd == "bibliographystyle":
                exts = (".bst",)
            elif cmd in ("bibliography", "addbibresource"):
                exts = (".bib",)
            else:
                exts = (".tex", ".ltx")
            for cand in (arg, *(arg + ext for ext in exts)):
                resolved = (posixpath.normpath(posixpath.join(old_dir, cand))
                            if old_dir != "." else posixpath.normpath(cand))
                if resolved in omitted:
                    return True
            return False

        def _relative_input_target(arg):
            r"""The renamed path for an `\input` argument, by the file's OWN dir."""
            for cand in (arg, arg + ".tex", arg + ".ltx"):
                resolved = (posixpath.normpath(posixpath.join(old_dir, cand))
                            if old_dir != "." else posixpath.normpath(cand))
                if resolved in file_map:
                    target = file_map[resolved]
                    if not Path(arg).suffix:
                        target = _latex_stem(target)
                    return (posixpath.relpath(target, new_dir)
                            if new_dir != "." else target)
            return None

        def cmd_repl(m):
            arg = m.group(3)
            cmd = m.group("cmd")
            # \bibliography{refs,intro} and \addbibresource{refs,intro} carry
            # a comma-separated list; looking the whole string up left both
            # keys pointing at names the renamed tree no longer has.
            pieces = arg.split(",")
            if any(_ref_target_omitted(cmd, piece.strip()) for piece in pieces):
                # The target is not in the view, so any rewritten name would
                # dangle; drop the command instead (F01).
                return ""
            # \includegraphics{plot} means the PLOTTED file (`plot.pdf`), never
            # the standalone source (`plot.tex`) that happens to share its stem:
            # a source and a target of one stem must not compete for one key.
            if cmd == "includegraphics":
                table = stems_target
            elif cmd == "usepackage":
                table = stems_sty
            elif cmd == "documentclass":
                table = stems_cls
            elif cmd == "bibliographystyle":
                table = stems_bst
            elif cmd in ("bibliography", "addbibresource"):
                table = stems_bib or stems
            else:
                table = stems_source or stems
            mapped = [table.get(piece.strip(), piece) for piece in pieces]
            if mapped == pieces and cmd in ("input", "include", "subfile"):
                # The bare basename is ambiguous across directories; resolve
                # the argument against THE REFERRING FILE'S directory.
                mapped = []
                for piece in pieces:
                    resolved = _relative_input_target(piece.strip())
                    mapped.append(resolved if resolved else piece)
            if mapped == pieces:
                return m.group(0)
            return m.group(0).replace("{" + arg + "}", "{" + ",".join(mapped) + "}")

        # `\import{dir/}{file}` and `\subimport{dir/}{file}` name ONE input in
        # two arguments; rewriting either alone leaves a broken path (F14).
        def import_repl(m):
            arg_dir, arg_file = m.group("dir"), m.group("file")
            combined = posixpath.normpath(arg_dir + arg_file)
            if _ref_target_omitted("import", combined):
                # The imported file is not in the view; a rewritten argument
                # would dangle (F01).
                return ""
            for o, n in file_map.items():
                if _latex_stem(o) == combined:
                    stem = _latex_stem(n)
                    new_sub = posixpath.dirname(stem)
                    # Preserve the matched prefix verbatim: the command name,
                    # the starred form and any optional argument are part of
                    # the LaTeX syntax and must not be dropped by a rename.
                    return (m.group("prefix") + "{" + (new_sub + "/" if new_sub else "")
                            + "}{" + posixpath.basename(stem) + "}")
            return m.group(0)

        text = re.sub(r"(?P<prefix>\\(?P<cmd>import|subimport)\b\*?"
                      r"(?:\s*\[[^\]]*\])?\s*)"
                      r"\{(?P<dir>[^{}]*)\}\s*\{(?P<file>[^{}]*)\}",
                      import_repl, text)
        text = cmd_pat.sub(cmd_repl, text)

    # A renamed Python module keeps its import graph only if the import site is
    # rewritten too: `helper.py` -> `f2.py` left `import helper` broken (F15).
    # A renamed PACKAGE is the harder case: the anonymous layout flattens and
    # renames every directory, so `helper/__init__.py` may become `d01/f0002.py`
    # and `helper/sub.py` `d01/f0003.py`.  `import helper.sub` named neither new
    # file and was left behind, leaving the code unrunnable (F-016).  The view
    # therefore rewrites the WHOLE import graph onto the anonymous module paths
    # and re-binds the original names as aliases: `pkg` is bound to the renamed
    # `__init__` module and `pkg.sub` to the renamed module, so the rewritten
    # code keeps the same bindings it had before the rename.
    if Path(old_rel).suffix.lower() == ".py":
        def _py_dotted(rel: str) -> str:
            """Dotted MODULE name of a package-relative `.py` path."""
            parts = list(Path(rel).with_suffix("").parts)
            if parts and parts[-1] == "__init__":
                parts = parts[:-1]
            return ".".join(parts)

        _py_mods = {}
        for o, n in file_map.items():
            if Path(o).suffix.lower() == ".py":
                _old_mod = _py_dotted(o)
                if _old_mod:
                    _py_mods[_old_mod] = _py_dotted(n)

        _cur_mod = _py_dotted(old_rel)
        _cur_pkg = (_cur_mod.split(".") if Path(old_rel).name == "__init__.py"
                    else _cur_mod.split(".")[:-1])

        def _py_sibling(name: str):
            """The renamed BASENAME of a module beside the current file.

            All files of one original directory share one anonymous directory
            (`_view_layout`), so a script in a renamed subdirectory still runs
            with its own directory on `sys.path` and an absolute `import
            helper` must name the renamed `fNNNN.py` beside it. The full dotted
            map alone left that pre-F-016 layout broken (R01).
            """
            if not _cur_pkg or "." in name:
                return None
            sibling = ".".join(_cur_pkg + [name])
            if sibling == _cur_mod:
                return None
            mapped = _py_mods.get(sibling)
            return mapped.rsplit(".", 1)[-1] if mapped else None
        _alias_n = [0]

        def _tmp_name():
            _alias_n[0] += 1
            return f"_vmod{_alias_n[0]}"

        def _resolve_relative(level, module):
            """Original dotted target for a `from .…module import …`."""
            if not _cur_pkg or level < 1 or level > len(_cur_pkg):
                return None
            base = _cur_pkg[:len(_cur_pkg) - (level - 1)]
            if module:
                base = base + module.split(".")
            return ".".join(base)

        def _prefix_imports(name):
            """`import` every mapped package prefix of `name` (side effects)."""
            out = []
            parts = name.split(".")
            for i in range(1, len(parts)):
                pre = ".".join(parts[:i])
                if pre in _py_mods and pre != _cur_mod:
                    out.append(f"import {_py_mods[pre]}")
            return out

        def _import_alias(al, top_level):
            """(statements, changed) for one `import n [as x]` alias."""
            n = al.name
            original = f"import {n}" + (f" as {al.asname}" if al.asname else "")
            mapped = _py_mods.get(n)
            if mapped is None:
                mapped = _py_sibling(n)
            if mapped is None:
                return [original], False
            if al.asname:
                return (_prefix_imports(n)
                        + [f"import {mapped} as {al.asname}"]), True
            root = n.split(".")[0]
            if root not in _py_mods:
                if "." in n:
                    # A namespace-package root has no `__init__.py` to map; import
                    # the renamed module itself and keep going where possible.
                    return _prefix_imports(n) + [f"import {_py_mods[n]}"], True
                # A module BESIDE this script: the renamed file's basename is
                # importable from the script's own directory.
                if top_level:
                    return [f"import {mapped}", f"{n} = {mapped}"], True
                return [f"import {mapped} as {n}"], True
            if "." not in n:
                if top_level:
                    # The documented top-level form (`import f2` + binding),
                    # which keeps `helper` usable after the rename.
                    return [f"import {_py_mods[n]}", f"{n} = {_py_mods[n]}"], True
                return [f"import {_py_mods[n]} as {n}"], True
            # `import a.b.c` binds `a`; import each renamed prefix and attach
            # `b`/`c` to it so `a.b.c` still resolves.
            out = [f"import {_py_mods[root]} as {root}"]
            for i in range(2, len(n.split(".")) + 1):
                pre = ".".join(n.split(".")[:i])
                if pre not in _py_mods:
                    break
                temp = _tmp_name()
                out.append(f"import {_py_mods[pre]} as {temp}")
                out.append(f"{pre} = {temp}")
            return out, True

        def _from_stmts(node, base_orig):
            """Statements for a `from base import …`, or None when unmapped."""
            if not base_orig:
                return None
            mapped = _py_mods.get(base_orig) or _py_sibling(base_orig)
            if not mapped:
                return None
            out, attrs, changed = [], [], False
            for al in node.names:
                if al.name == "*":
                    out.append(f"from {mapped} import *")
                    changed = True
                    continue
                sub = f"{base_orig}.{al.name}"
                if sub in _py_mods:
                    out += _prefix_imports(sub)
                    out.append(f"import {_py_mods[sub]} as {al.asname or al.name}")
                    changed = True
                else:
                    attrs.append(al.name
                                 + (f" as {al.asname}" if al.asname else ""))
            if attrs:
                out.append(f"from {mapped} import "
                           + ", ".join(attrs))
                changed = True
            return out if changed else None

        def _rewrite_python_imports(source: str):
            """Rewrite IMPORT STATEMENTS via the AST, preserving every binding.

            The old line-anchored regex saw only the first name of an
            `import a, b` statement, missed `if True: import helper`, and — worse
            — matched a line inside a triple-quoted STRING, editing program data
            rather than code. An AST only reports real import nodes; a source
            that does not parse is left byte-identical (a judge view must not
            gain a semantic edit from the anonymizer's own guess).
            """
            try:
                tree = ast.parse(source)
            except (SyntaxError, ValueError):
                return None
            starts = [0]
            lines = source.splitlines(keepends=True)
            for _line in lines:
                starts.append(starts[-1] + len(_line))

            def _pos(lineno, col):
                # `ast` reports col_offset in UTF-8 BYTES; `source` is a str,
                # so a non-ASCII character before the import shifted the span
                # and the cut landed inside the keyword (`iimport`) (F-016).
                line = lines[lineno - 1]
                if line.isascii():
                    return starts[lineno - 1] + col
                prefix = line.encode("utf-8")[:max(0, int(col))]
                return starts[lineno - 1] + len(prefix.decode("utf-8", "ignore"))

            edits = []
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    stmts, changed = [], False
                    for al in node.names:
                        part, one = _import_alias(
                            al, node.col_offset == 0 and len(node.names) == 1)
                        stmts += part
                        changed = changed or one
                    if changed:
                        edits.append((node, stmts))
                elif isinstance(node, ast.ImportFrom):
                    base = (_resolve_relative(node.level, node.module)
                            if node.level else node.module)
                    stmts = _from_stmts(node, base)
                    if stmts:
                        edits.append((node, stmts))
            if not edits:
                return source
            spans = []
            for node, stmts in edits:
                # At column 0 the replacement can use real lines; an inline or
                # indented import statement must stay ONE line (`;`), or the
                # generated statement escapes if/for/try blocks.
                sep = "\n" if node.col_offset == 0 else "; "
                spans.append((_pos(node.lineno, node.col_offset),
                              _pos(node.end_lineno, node.end_col_offset),
                              sep.join(stmts)))
            spans.sort()
            out, last = [], 0
            for start, end, replacement in spans:
                if start < last:            # overlapping node (should not happen)
                    continue
                out.append(source[last:start])
                out.append(replacement)
                last = end
            out.append(source[last:])
            return "".join(out)

        _py_rewritten = _rewrite_python_imports(text)
        if _py_rewritten is not None:
            text = _py_rewritten
    if dir_map and r"\graphicspath" in text:
        def one(mm):
            d = mm.group(1).rstrip("/")
            d = re.sub(r"^\./", "", d)       # `./figures` and `figures` are one key
            return "{" + (dir_map.get(d, d) or ".") + "/}"

        # `\graphicspath{{figures/}}` has TWO brace levels. The old non-greedy
        # regex stopped at the first `}`, so group(1) was "{figures/" and the
        # inner `{dir}` substitution never matched: the directory rename was
        # dead code and a judge view kept pointing at the old figure directory.
        # Scan the argument's balanced braces instead.
        out, pos = [], 0
        for m in re.finditer(r"\\graphicspath\s*\{", text):
            if m.start() < pos:
                continue
            depth, j = 1, m.end()
            while j < len(text) and depth:
                if text[j] == "{":
                    depth += 1
                elif text[j] == "}":
                    depth -= 1
                j += 1
            if depth:                  # unclosed argument: leave it untouched
                break
            out.append(text[pos:m.start()])
            out.append("\\graphicspath{")
            out.append(re.sub(r"\{([^{}]*)\}", one, text[m.end():j - 1]))
            out.append("}")
            pos = j
        out.append(text[pos:])
        text = "".join(out)
    keys = _view_reference_keys(text, _root_dirs)
    if keys:
        pat = re.compile(r"(?<![A-Za-z0-9_.\-])("
                         + "|".join(re.escape(k) for k in keys) + r")")
        text = pat.sub(lambda m: _root_dirs[m.group(1)], text)
    text = _restore_view_markers(text, _root_stash, "\ue002", "\ue003", _VIEW_PATH_MARKER_RE)
    return _restore_view_markers(text, _urls, "\ue000", "\ue001", _VIEW_URL_MARKER_RE)


# ---- strip_non_shippable_files_in_dir (moved from an earlier part) ----
def strip_non_shippable_files_in_dir(dirp: Path) -> dict:
    """Delete `is_non_shippable_name` files below `dirp`; return what went.

    The stage-side sweep before a package's corpus identity is recorded (and
    the last-resort helper for a package built by an older orchestrator; a
    publication that meets such a package preserves the pin and reports the
    residue instead of changing judged bytes). Files inside an EVIDENCE area
    are never touched -- that
    subtree is read-only by contract (`raw-data/` is a byte-frozen input). A
    `__pycache__/` directory emptied by removing its bytecode files is removed
    too (bottom-up): an empty directory is still a directory the next round
    would carry, and leaving it contradicts this sweep's own contract (F082).

    Returns `{"removed": [rel, ...], "kept_in_evidence": [rel, ...],
    "failed": [{path, error}, ...]}`. A non-empty `failed` list RAISES after
    the sweep: a junk file still in the tree must never be reported as gone,
    because the caller then records the corpus digest and a clean sweep while
    the file ships (F145).
    """
    out = {"removed": [], "kept_in_evidence": [], "failed": []}
    dirp = Path(dirp)
    if dirp.is_symlink():
        # `rglob` would descend through a root link and `unlink()` the target's
        # files. A package root is a real directory; a link is a different tree
        # and is never this function's to delete.
        out["skipped_symlink"] = str(dirp)
        return out
    if not dirp.is_dir():
        return out
    _walk_gaps = []
    _walk_files = sorted(_iter_tree_files(dirp, gaps=_walk_gaps))
    for _gap in _walk_gaps:
        out["failed"].append({
            "path": str(_gap),
            "error": "unreadable directory: the non-shippable sweep could not "
                     "certify a clean package"})
    for q in _walk_files:
        if not q.is_file() or not is_non_shippable_name(q.name):
            continue
        rel = q.relative_to(dirp).as_posix()
        if is_evidence_rel(rel):
            out["kept_in_evidence"].append(rel)
            continue
        try:
            q.unlink()
        except FileNotFoundError:
            pass                          # already gone: nothing left to ship
        except OSError as e:
            # Never `continue` silently: the path would be in neither list, and
            # the stage would certify a sweep that left the junk in place.
            out["failed"].append({"path": rel, "error": f"{type(e).__name__}: {e}"})
            continue
        out["removed"].append(rel)
    # A __pycache__ directory this sweep emptied is residue with no content:
    # remove it bottom-up so the delivered/corpus tree does not carry the empty
    # directory the docstring promises to avoid (F082).
    _cache_dirs = []
    for _cr, _cdirs, _cfiles in os.walk(dirp, onerror=lambda _e: None):
        for _d in _cdirs:
            _cp = Path(_cr) / _d
            if _cp.name == "__pycache__" and _cp.is_dir() and not _cp.is_symlink():
                _cache_dirs.append(_cp)
    for cache in sorted(_cache_dirs,
                        key=lambda p: len(p.parts), reverse=True):
        # The directory sweep honours the same evidence-area guard as the file
        # loop: a cache directory below `raw-data/` (or another evidence area)
        # is part of a byte-frozen input and is never removed (R05).
        if is_evidence_rel(cache.relative_to(dirp).as_posix()):
            continue
        try:
            if not any(cache.iterdir()):
                cache.rmdir()
        except OSError:
            continue
    if out["failed"]:
        err = OSError(
            "the non-shippable-file sweep could not remove "
            + ", ".join(f"{f['path']} ({f['error']})" for f in out["failed"])
            + "; the package still carries file(s) no submission may ship")
        # Carry the removals that DID happen: the caller's failure record must
        # not report an empty `removed` list (F100).
        err.partial = out
        raise err
    return out


# ---- structured_output_files (moved from an earlier part) ----
def structured_output_files(sb: Path, rec: dict, gaps: list = None) -> list:
    """(rel, path) of every JSON/XML/DOCX file the run was supposed to WRITE.

    Difference-tracking auxiliaries (see TRACKING_AUX_NAME_RE) are skipped: they
    are not submission content anywhere in this pipeline (see AUX_FILES_RULE), so a
    tracked-changes writer that degrades or emits a marker file must not fail the
    run. The pipeline's own tracked-changes copies are produced independently under
    <root>/redlines/ and <root>/tracking/.
    """
    kind = rec.get("kind")
    out, seen = [], set()
    for _rel in STRUCTURED_OUTPUT_JSON.get(kind, ()):
        rel = _rel
        if (kind == "revision_repair"
                and (sb / REPAIR_POST_DIR).is_dir()
                and not (sb / REVISED_DIR).is_dir()
                and str(rel).startswith(REVISED_DIR + "/")):
            rel = REPAIR_POST_DIR + str(rel)[len(REVISED_DIR):]
        p = sb / rel
        if p.is_file() and rel not in seen:
            seen.add(rel)
            out.append((rel, p))
    for root_rel in STRUCTURED_OUTPUT_ROOTS.get(kind, ()):
        d = sb / root_rel
        if not d.is_dir():
            continue
        for p in sorted(_iter_tree_files(d, gaps=gaps)):
            if not p.is_file() or _is_aux_doc(p.name) \
                    or p.suffix.lower() not in (".json", ".xml", ".docx"):
                continue
            rel = p.relative_to(sb).as_posix()
            if "work" in Path(rel).parts:
                # Scratch, never a deliverable. A judge reorganizes the blinded
                # views into `judge_review/work/` (normalized copies, renders,
                # sweeps) and one of those intermediate .docx can be truncated
                # mid-write without saying anything about the panel: the 2026-09-23
                # round-1 panel failed two sessions on
                # `judge_review/work/norm_*/f000N.docx is malformed DOCX` even
                # though their scores.json and their frozen views were intact.
                continue
            if rel not in seen:
                seen.add(rel)
                out.append((rel, p))
    return out




def clear_stale_completed_round_incomplete_detail(ctx) -> list:
    """Drop stale terminal `incomplete_detail` from already-completed rounds (R02).

    `finalize_round`/`drive_round` clear the field when a round finishes, but a
    historical root finalized by older code can still carry the old terminal
    detail on a `status: done` round. Normalize those records on sync-code/decide
    and keep the `reports/round<r>.json` snapshot consistent with state.json.
    """
    state = getattr(ctx, "state", None)
    rounds = state.get("rounds") if isinstance(state, dict) else None
    if not isinstance(rounds, dict):
        return []
    cleared = []
    reports_dir = getattr(ctx, "reports_dir", None)
    for key, rec in list(rounds.items()):
        if not isinstance(rec, dict) or rec.get("status") != "done":
            continue
        changed = False
        if "incomplete_detail" in rec:
            rec.pop("incomplete_detail", None)
            changed = True
        try:
            rno = int(rec.get("round", key))
        except (TypeError, ValueError, OverflowError):
            rno = None
        if rno is not None and reports_dir is not None:
            rp = Path(reports_dir) / f"round{rno}.json"
            if rp.is_file():
                data = read_json(rp, revive=False, lenient=True)
                if isinstance(data, dict):
                    rr = data.get("round_record")
                    if isinstance(rr, dict) and "incomplete_detail" in rr:
                        rr.pop("incomplete_detail", None)
                        write_json_atomic(rp, data)
                        changed = True
        if changed:
            cleared.append(str(key))
    return cleared


def reset_stale_blocked_champion_audits(ctx, sync_stamp):
    """Reset stale terminal blocked writer records made by an older bundle.

    The old terminal blocked-author-work contract applied to every writer. Under
    the current contract the advisory kinds (rewrite/integrate and the
    champion-audit chain) carry author work as advisory; a terminal
    `blocked_author_work` left by an older bundle must not keep the scheduler
    from rerunning them after `sync-code`.
    """
    _new_code = ""
    try:
        _new_code = champion_code_digest() if "champion_code_digest" in globals() else ""
    except Exception:                                             # noqa: BLE001
        _new_code = ""
    _reopened = []
    for _rid, _rec in (ctx.state.get("runs") or {}).items():
        if not isinstance(_rec, dict):
            continue
        _kind = _rec.get("kind")
        _advisory = {"champion_audit"}
        if "CANDIDATE_PRODUCER_KINDS" in globals():
            _advisory |= set(CANDIDATE_PRODUCER_KINDS)
        if _kind not in _advisory:
            continue
        if not (_rec.get("blocked_author_work")
                or _rec.get("status") == "failed"):
            continue
        if _rec.get("pipeline_code_digest") == _new_code and _new_code:
            continue
        _hist = (_rec.get("attempts_log")
                 if isinstance(_rec.get("attempts_log"), list) else [])
        if not _rec.get("attempts") and _hist:
            _rec["attempts"] = len(_hist)
        if not _rec.get("stage_attempts") and _hist:
            _rec["stage_attempts"] = len(_hist)
        _done = 0
        try:
            _done = int(_rec.get("attempts_done") or 0)
        except (TypeError, ValueError, OverflowError):
            _done = 0
        _seen = len(_hist)
        for _entry in _hist:
            if not isinstance(_entry, dict):
                continue
            try:
                _n = int(_entry.get("attempt") or 0)
            except (TypeError, ValueError, OverflowError):
                continue
            if _n > _seen:
                _seen = _n
        if _seen > _done:
            _rec["attempts_done"] = _seen
        if not _rec.get("started"):
            _moved = next((str(e.get("moved_at") or "") for e in _hist
                           if isinstance(e, dict) and e.get("moved_at")), "")
            _rec["started"] = _rec.get("created") or _moved or None
        if _rec.get("last_duration") is None:
            _wq = (_rec.get("write_quality")
                   if isinstance(_rec.get("write_quality"), dict) else {})
            _durs = [float(s.get("duration") or 0.0)
                     for s in (_wq.get("sessions") or [])
                     if isinstance(s, dict)]
            if _durs:
                _rec["last_duration"] = round(sum(_durs), 1)
        _rec["status"] = "failed"
        for _k in ("blocked_author_work", "blocked_author_kind",
                   "author_work_advisory",
                   "champion_audit_result", "champion_post_champion",
                   "champion_post_changed", "champion_post_run",
                   "champion_post_digest", "champion_withheld",
                   "write_quality", "last_error", "postcheck", "finished"):
            _rec.pop(_k, None)
        _rec["stale_terminal_reset_at"] = sync_stamp
        _rec["stale_terminal_reset_code"] = _new_code
        _reopened.append(str(_rid))
    if _reopened:
        ctx.log("sync-code-reset-blocked-champion", detail=", ".join(_reopened))
    return _reopened

def write_quality_ctx(sb):
    """Best-effort Ctx for a writer sandbox under a pipeline root (F06/R04)."""
    try:
        for root in Path(sb).resolve().parents:
            if not ((root / "state.json").is_file()
                    or (root / "pipeline_config.json").is_file()):
                continue
            ctx = Ctx(root)
            ctx.load(read_only=True)
            return ctx
        return None
    except (Exception, SystemExit):                               # noqa: BLE001
        return None

# ---- package display / publication helpers (moved from p12 to keep it under the 10,000-line ceiling) ----

def _mcb_row_is_header(cells: list) -> bool:
    """True for a table header row (so it is not reported as an unparsable row)."""
    tokens = {"method", "metric", "dataset", "label", "cap", "cncap", "n", "p",
              "r", "ci", "q1", "q3", "mean", "median", "value", "rank",
              "rankposition", "confidenceinterval", "percent"}
    hits = 0
    for c in cells or []:
        t = re.sub(r"\\[A-Za-z]+", "", str(c or "").lower())
        t = re.sub(r"[^a-z0-9]+", "", t)
        if not t:
            continue
        if t in tokens or t.startswith("cncap") or t.endswith("ci") \
                or "confidenceinterval" in t:
            hits += 1
    return hits >= max(2, len(cells or []) // 2)


def _md_table_captions(lines: list, header_idx: int, table_end_idx: int) -> list:
    """Caption/rule candidates above or below a Markdown table (F19/R03)."""
    cap = re.compile(r"(?i)^(?:table|figure|fig\.?)\s*\d")
    def block(k, step):
        out = []
        while 0 <= k < len(lines):
            s = lines[k].strip()
            if not s or s.startswith("#") or "|" in s:
                break
            out.append(s)
            k += step
        return out
    cap_of = lambda blk: " ".join(
        blk[next((j for j, x in enumerate(blk) if cap.match(x)), len(blk)):])
    def near(k, step):
        while 0 <= k < len(lines):
            s = lines[k].strip()
            if s.startswith("#") or "|" in s:
                return ""
            if s and cap.match(s):
                return " ".join(block(k, 1))
            k += step
        return ""
    i = header_idx - 1
    while i >= 0 and not lines[i].strip(): i -= 1
    above = block(i, -1)[::-1]
    j = table_end_idx
    while j < len(lines) and not lines[j].strip(): j += 1
    below = block(j, 1)
    cand = [cap_of(above), near(header_idx - 1, -1), near(table_end_idx, 1),
            cap_of(below), " ".join(above), " ".join(below)]
    return [c for n, c in enumerate(cand) if c and c not in cand[:n]]


def _publication_path_remapper(file_map: dict):
    """Return (remap_text, remap_obj) for pre-publication package names (F03).

    `file_map` is the publication counter's old_rel -> new_rel map. A stale
    author-facing reference may carry an older revision token than the winner's
    (`-0x<12hex>`), so the token is matched generically before mapping the
    whole relative path. Absolute filesystem paths and explicit `base/` evidence
    references are left alone (their preceding `/` fails the lookbehind).
    """
    rules = []
    token_re = re.compile(r"-0x[0-9a-f]{12}")
    for old, new in sorted((file_map or {}).items(),
                           key=lambda kv: -len(str(kv[0]))):
        old_s = str(old or "").replace("\\", "/")
        new_s = str(new or "").replace("\\", "/")
        if not old_s or not new_s or old_s == new_s:
            continue
        parts = re.split(r"(-0x[0-9a-f]{12})", old_s)
        pat = "".join(r"-0x[0-9a-f]{12}" if token_re.fullmatch(x)
                      else re.escape(x) for x in parts)
        try:
            rules.append((re.compile(r"(?<![A-Za-z0-9_./-])" + pat
                                     + r"(?![A-Za-z0-9_-])"), new_s))
        except re.error:
            continue

    def remap_text(text):
        if not isinstance(text, str) or not text or not rules:
            return text
        out = text
        for rx, new_s in rules:
            out = rx.sub(lambda _m, _n=new_s: _n, out)
        return out

    def remap_obj(value):
        if isinstance(value, str):
            return remap_text(value)
        if isinstance(value, list):
            return [remap_obj(v) for v in value]
        if isinstance(value, tuple):
            return tuple(remap_obj(v) for v in value)
        if isinstance(value, dict):
            return {remap_obj(k): remap_obj(v) for k, v in value.items()}
        return value

    return remap_text, remap_obj


def normalize_legacy_post_repair_withheld_reasons(ctx) -> list:
    """Normalize a stored legacy post_repair reason beside a withheld field.

    Older code stored `reason="no repairable champion defect"` in the same
    record that also carried a non-empty `withheld` candidate. The decision
    view and the stored round record must tell one consistent story.
    """
    state = getattr(ctx, "state", None)
    rounds = state.get("rounds") if isinstance(state, dict) else None
    if not isinstance(rounds, dict):
        return []
    changed = []
    for key, rec in rounds.items():
        if not isinstance(rec, dict):
            continue
        post = rec.get("post_repair")
        if not isinstance(post, dict):
            continue
        wh = post.get("withheld")
        if not isinstance(wh, dict) or not wh:
            continue
        reason = str(wh.get("reason") or "").strip() \
            or "repaired champion candidate withheld"
        if post.get("reason") != reason[:400]:
            post["reason"] = reason[:400]
            changed.append(str(key))
    return changed


def _remap_published_document_roles(ctx: Ctx, counter: dict) -> dict:
    """Remap carried declared-document paths through the publication counter.

    The generation counter renames the package files after the pin check, so a
    `documents` role map carried into `paper-refine.config.json` must follow
    those renames (token-free declarations map to their token-free new name).
    The in-memory role registry is rebuilt from the remapped declarations so
    the rest of this decision measures the documents under their new names.
    """
    docs = (getattr(ctx, "cfg", None) or {}).get("documents")
    file_map = (counter or {}).get("file_map") or {}
    if not docs or not file_map:
        return {"changed": False, "count": 0}
    by_tf = {}
    for old, new in file_map.items():
        key = document_path_without_token(old)
        if key and key not in by_tf:
            by_tf[key] = (str(old), str(new))

    def _map_path(path):
        text = str(path or "").replace("\\", "/").strip()
        if not text:
            return path
        if text in file_map:
            return file_map[text]
        key = document_path_without_token(text)
        ent = by_tf.get(key)
        if ent is None:
            base = Path(key).name
            matches = [pair for k, pair in by_tf.items() if Path(k).name == base]
            if len(matches) == 1:
                ent = matches[0]
            elif len(matches) > 1:
                return path      # ambiguous basename: leave the declaration unchanged (F38)
        if ent is None:
            return path
        old, new = ent
        if DOC_TOKEN_RE.search(Path(text).stem):
            return new
        return document_path_without_token(new)

    def _remap_docs(value):
        if isinstance(value, dict):
            out = dict(value)
            items = out.get("items")
            if isinstance(items, list):
                new_items = []
                for item in items:
                    if isinstance(item, dict) and "path" in item:
                        item = dict(item)
                        item["path"] = _map_path(item["path"])
                    new_items.append(item)
                out["items"] = new_items
            return out
        if isinstance(value, list):
            new_list = []
            for item in value:
                if isinstance(item, dict) and "path" in item:
                    item = dict(item)
                    item["path"] = _map_path(item["path"])
                new_list.append(item)
            return new_list
        return value

    remapped = _remap_docs(docs)
    changed = remapped != docs
    ctx.cfg["documents"] = remapped
    if isinstance(getattr(ctx, "state", None), dict):
        scfg = ctx.state.get("config")
        if isinstance(scfg, dict) and "documents" in scfg:
            scfg["documents"] = remapped
    report = configure_document_roles(remapped)
    return {"changed": changed, "count": int(report.get("count") or 0),
            "installed": bool(report.get("installed"))}


def decision_champion_row(agg: dict, stored: dict) -> dict:
    """The statistics row of the round's JUDGED candidate.

    `stats_row_for` is keyed on the candidate id, but a deduplicated fresh
    champion is stored as the representative id (`champion_rep`); looking up
    only `champion` lost the panel statistics (F086). When the post-repair
    candidate `cr` won, its stats live in `stored["post_repair"]["aggregate"]`,
    so merge that row into the lookup aggregate first.
    """
    stored = stored if isinstance(stored, dict) else {}
    return stats_row_for(
        merge_post_repair_agg(agg, stored),
        stored.get("champion_rep") or stored.get("champion")) or {}


def maybe_reexec_frozen_driver(root, command: str) -> None:
    """Re-exec the root's frozen driver when it is byte-identical to this one.

    A root that was set up from this exact driver but carries an older frozen
    sibling bundle (still matching its own recorded state.json manifest) must
    keep running its recorded bundle. When the maintained invocation is the
    same driver script but a newer sibling bundle, the foreign-bundle guard
    would refuse every mutating command -- including a decision re-run on an
    already-complete root. Dispatch the SAME command to the root's frozen
    driver instead, whose own guard passes against the bundle its state records.
    """
    if command not in ("run", "run-decide", "decide"):
        return
    try:
        root = Path(root).resolve()
        frozen = root / DRIVER_BASENAME
        running = Path(__file__).resolve()
        if frozen.is_symlink() or not frozen.is_file():
            return
        if running == frozen.resolve():
            return
        state = read_json(root / "state.json", revive=False)
        if not isinstance(state, dict):
            return
        pipe = state.get("pipeline")
        if not isinstance(pipe, dict):
            return
        recorded = pipe.get("modules")
        if not isinstance(recorded, dict) or not recorded:
            return
        if not recorded.get(DRIVER_BASENAME):
            return
        root_modules = module_manifest(root)
        for name, digest in recorded.items():
            if root_modules.get(name) != digest:
                return
        running_modules = pipeline_identity().get("modules") or {}
        differing = [name for name, digest in recorded.items()
                     if name not in (DRIVER_BASENAME, LEGACY_DRIVER_BASENAME)
                     and name not in PIPELINE_VENUE_ASSET_DIRS
                     and running_modules.get(name) != digest]
        if not differing:
            return
    except Exception:                                             # noqa: BLE001
        return
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:                                             # noqa: BLE001
        pass
    os.execv(sys.executable, [sys.executable, str(frozen), *sys.argv[1:]])

def state_container(state, key: str, kind, factory=None):
    """Return `state[key]` as a `kind` container, repairing a malformed value.

    state.json is schema-accepted as arbitrary JSON in places, so a legacy or
    damaged container (None/list/string where an object/list is required) made
    later item assignment or iteration raise TypeError/AttributeError. The
    caller gets a usable container; the replaced value is recorded for audit.
    """
    if not isinstance(state, dict):
        return None if factory is None else factory()
    make = factory or kind
    value = state.get(key)
    if isinstance(value, kind):
        return value
    if key not in state:
        value = make()
        state[key] = value
        return value
    previous = value
    value = make()
    state[key] = value
    repairs = state.get("state_container_repairs")
    if not isinstance(repairs, list):
        repairs = []
        state["state_container_repairs"] = repairs
    repairs.append({"key": key, "at": utcnow(),
                    "previous_type": type(previous).__name__})
    return value


MANUAL_STEPS_UNREADABLE = -1

def _docx_table_part_deleted(el, ns: str, prop_tag: str, mark_tag: str) -> bool:
    """True when a table row/cell carries Word's own deletion mark (on/off)."""
    props = el.find(ns + prop_tag)
    if props is None:
        return False
    mark = props.find(ns + mark_tag)
    if mark is None:
        return False
    val = mark.attrib.get(ns + "val")
    if val is None:
        val = mark.attrib.get("val")
    if val is None:
        return True
    return str(val).strip().lower() not in ("0", "false", "off", "no")

def _docx_visible_paragraphs(el, ns: str, mc: str):
    """The `w:p` elements Word renders, in document order.

    Only ONE AlternateContent branch is walked, so the paragraphs inside an
    `mc:Fallback` are never returned. Nested paragraphs (a text box's content)
    are yielded after their containing paragraph, so each is its own entry.
    A hidden paragraph MARK is not the paragraph's text: `w:pPr/w:rPr/w:vanish`
    hides the mark glyph only, so the paragraph is still yielded. Table rows
    marked deleted (`w:trPr/w:del`) and cells marked deleted
    (`w:tcPr/w:cellDel`) are hidden in Word's Final view, matching count_words.py.
    """
    for child in list(el):
        if child.tag == ns + "tr" and _docx_table_part_deleted(
                child, ns, "trPr", "del"):
            continue
        if child.tag == ns + "tc" and _docx_table_part_deleted(
                child, ns, "tcPr", "cellDel"):
            continue
        if child.tag == mc + "AlternateContent":
            branch = child.find(mc + "Choice")
            if branch is None:
                branch = child.find(mc + "Fallback")
            if branch is not None:
                yield from _docx_visible_paragraphs(branch, ns, mc)
            continue
        if child.tag == ns + "p":
            yield child
        yield from _docx_visible_paragraphs(child, ns, mc)

def _archive_superseded_corpora(ctx: Ctx, keep_name: str) -> None:
    """Archive every other `corpus_<root>-0x<token>/` left by an earlier decision.

    The token is content-derived, so a re-decide after new bytes publishes a NEW name and the
    previous directory survived beside it.  Readers resolve the directory by name
    (`final_clean_dirname(root)`) and take the lexicographically greatest token, which is not
    the newest one, so the report and `conform` could name stale bytes while `decision.json`
    named the real package.  Superseded copies (and their sibling archives) are moved under
    `_superseded/`, as the publication contract says, never deleted.
    """
    root = Path(ctx.root)
    base = f"{FINAL_CLEAN_DIRNAME}_{root.resolve().name}"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for candidate in sorted(root.glob(glob.escape(base) + "-0x*")):
        token = candidate.name[len(base):]
        # The staging directory (`<name>.tmp`) and the archives also match the glob; only a
        # published `-0x<12 hex>` directory is a candidate (moving the staging tree here made
        # `os.replace(tmp, dst)` fail with FileNotFoundError).
        if not re.fullmatch(r"-0x[0-9a-f]{12}", token):
            continue
        if candidate.name == keep_name or candidate.is_symlink() or not candidate.is_dir():
            continue
        for stale in (
            candidate,
            root / (candidate.name + ".zip"),
            root / ("submission_" + root.resolve().name + token + ".zip"),
        ):
            if not stale.exists() and not stale.is_symlink():
                continue
            aside = unique_path(superseded_dir_of(ctx) / (stale.name + "." + stamp))
            aside.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(stale), str(aside))
            print(f"[decide] superseded {stale.name} archived under "
                  f"{superseded_dir_of(ctx).name}/")

def write_final_clean_readme(ctx: Ctx, certification: dict, final: dict,
                             final_clean: dict, revision_token: dict = None,
                             named_gaps_list: list = None) -> Path:
    """Write `<root>/corpus.readme.md`; always called by `decide`."""
    p = ctx.root / FINAL_CLEAN_README_NAME
    write_text_atomic(p, final_clean_readme_text(ctx, certification, final, final_clean))
    try:
        final_clean_manifest(ctx, final, final_clean, certification,
                             revision_token=revision_token,
                             named_gaps_list=named_gaps_list)
    except Exception as e:                                            # noqa: BLE001
        # The manifest is a report, never a gate: a failure is printed, and the
        # readme/decision.json still carry every number.
        print(f"[decide] metadata manifest not written: {type(e).__name__}: {e}")
    return p

def final_clean_publication_problems(final_clean: dict) -> list:
    """Blockers for a package or archive the decision promised but did not produce.

    `publish_final_clean` reports both failures as data (`skipped`, and
    `zip.ok == False` with an error) instead of aborting. The certification gate
    used to read only `skipped`, so a decision could stay CERTIFIED while the
    promised `corpus_<root>.zip` was never written.
    """
    fc = final_clean or {}
    problems = []
    if fc.get("skipped"):
        problems.append("the corpus package was not published: "
                        + str(fc.get("skipped")))
    # The hand-over package must BE the corpus the panel scored (rule 5): the
    # gate never re-read the digest/pin pair, so a package mutated after the
    # pin check could be signed as certified. The generation-counter rename is
    # the one allowed post-pin naming step; its pre-increment digest is the
    # scored identity, while `digest` names the delivered post-increment tree.
    _digest = fc.get("source_digest") or fc.get("digest")
    _pin = fc.get("pin_digest")
    if _digest and _pin and str(_digest) != str(_pin):
        problems.append(
            f"the published package digest {str(_digest)[:16]}… differs from the "
            f"pinned judged digest {str(_pin)[:16]}…: the hand-over package is not "
            f"the corpus the panel scored")
    archive = fc.get("zip") or {}
    if isinstance(archive, dict) and archive.get("ok") is False:
        problems.append("the corpus archive was not written: "
                        + str(archive.get("error") or "unknown archive error"))
    submission = fc.get("submission_zip") or {}
    if isinstance(submission, dict):
        if submission.get("ok") is False and submission.get("applicable") is not False:
            problems.append("the submission archive was not written: "
                            + str(submission.get("error") or "unknown archive error"))
        elif submission.get("missing"):
            missing = [str(x) for x in (submission.get("missing") or [])]
            problems.append(
                f"the submission archive OMITS {len(missing)} declared submitted "
                f"file(s) ({', '.join(missing[:5])}{' ...' if len(missing) > 5 else ''}), "
                f"so the journal-facing package is incomplete")
    if isinstance(archive, dict) and archive.get("ok") is not False \
            and (archive.get("skipped_links") or []):
        # `ok: True` only says the zip file exists: a skipped entry means the
        # archive does NOT restore the published tree, so the hand-over package
        # silently differs from the judged corpus (F098).
        links = [str(x) for x in (archive.get("skipped_links") or [])]
        problems.append(
            f"the corpus archive OMITS {len(links)} symlinked "
            f"entr{'y' if len(links) == 1 else 'ies'} the published directory carries "
            f"({', '.join(links[:5])}{' ...' if len(links) > 5 else ''}), so unzipping it "
            f"does not restore the published tree")
    return problems


# ---- the champion's OWN open items (2026-10-15) -----------------------------
# The revision stages hand their unfinishable work to the author in
# `MANUAL_STEPS.md`, and the machine-readable ledger records one disposition per
# frozen finding (`fixed`, `fixed-with-caveat`, `manual-required`, `discarded`).
# Both live INSIDE the producing run's sandbox, which is never delivered: the
# 2026-10-15 operator report on the two clean packages was the visible half of
# this --
#   * `corpus.readme.md` said CERTIFIED / submission-ready while
#     the champion's own revision had handed the author 7 (neohet) and 9 (cnb)
#     `manual-required` items, including two Major artwork defects and a
#     discarded-then-refuted data/manuscript contradiction;
#   * `DECISION_REPORT.md` told the reader to "read the champion's hand-off list
#     ... `revised/MANUAL_STEPS.md`" -- a path inside `runs/<id>/`, which the
#     package does not carry and the author never sees.
# The fix is a carrier, not a new judgement: the same rows the stage wrote are
# listed in the published status (readiness findings REV-1/REV-2), the
# MANUAL_STEPS file is copied to a SIBLING of the published directory
# (`corpus.manual_steps.md` -- never inside it, which would make it
# manuscript content in the next run), and the decision report prints both.
OPEN_ITEM_STATUSES = ("manual-required", "fixed-with-caveat", "unresolved", "unknown")
STAGE_REPORT_NAMES = ("revision_report.json", "integration_report.json")


# ---- moved helpers (F10/F06/F07/F37/F04) ----

def _pdf_stream_positions(data: bytes):
    """Yield (header_start, payload_start, payload_end, header, keyword_start, endstream).

    `payload_end` excludes the optional EOL that precedes `endstream`, matching
    `/Length`. `header` is the dictionary bytes; `payload_start` is right after
    the `stream` EOL. Uses /Length (including indirect) so an `endstream`
    literal inside a payload does not truncate the stream.
    """
    pos = 0
    object_offsets = _LazyPdfObjectOffsets(data)
    while True:
        m = _PDF_STREAM_KEYWORD_RE.search(data, pos)
        if not m:
            return
        bounds = _pdf_stream_bounds_for_keyword(data, m, object_offsets)
        if bounds is None:
            pos = m.end()
            continue
        start, ps, pe, header, ks, endstream = bounds
        if endstream is None:
            pos = m.end()
            continue
        if endstream < 0:
            # Ambiguous stream boundary: signal uninspectable to callers.
            yield None, ps, ps, header, ks, None
            pos = m.end()
            continue
        if start is False or pe is None:
            yield (None if start is False else start), ps, ps, header, ks, endstream
        else:
            yield start, ps, pe, header, ks, endstream
        pos = endstream + len(b"endstream")


def _pdf_stream_spans(data: bytes) -> list:
    return [(p_start, p_end) for _hs, p_start, p_end, _h, _ks, _es
            in _pdf_stream_positions(data) if p_end > p_start]


def _pdf_in_spans(pos: int, spans: list) -> bool:
    return any(a <= pos < b for a, b in spans)


def _pdf_blank_key_strings(buf: bytes, keys: set, spans: list = ()) -> tuple:
    """Blank literal/hex string values of `keys` IN PLACE; return (bytes, changed)."""
    out = buf
    edits = []
    for m in _PDF_NAME_TOKEN_RE.finditer(out):
        if spans and _pdf_in_spans(m.start(), spans):
            continue
        if _pdf_unescape_name(m.group(1)) not in keys:
            continue
        start = m.end()
        while start < len(out) and out[start:start + 1] in b" \t\r\n":
            start += 1
        if out[start:start + 1] == b"(":
            close = _pdf_literal_end(out, start)
            if close < 0:
                continue
            edits.append((start, close, _blank_pdf_value(out[start:close])))
        elif out[start:start + 1] == b"<" and out[start:start + 2] != b"<<":
            close = out.find(b">", start)
            if close < 0 or not re.fullmatch(rb"[0-9A-Fa-f\s]*", out[start + 1:close]):
                continue
            edits.append((start, close + 1, _blank_pdf_value(out[start:close + 1])))
    if not edits:
        return out, False
    edits.sort()
    parts, last, changed = [], 0, False
    for a, b, rep in edits:
        if a < last:
            continue
        parts.append(out[last:a]); parts.append(rep)
        last = b
        changed = changed or rep != out[a:b]
    parts.append(out[last:])
    return b"".join(parts), changed


def _pdf_blank_attachment_buffer(buf: bytes, *, is_stream_payload_ctx=False) -> tuple:
    """Rename attachment name tokens and blank Filespec strings IN PLACE.

    Returns (bytes, changed). Name-token renaming preserves byte length and
    dictionary syntax, so xref offsets remain valid while the attachment is no
    longer discoverable or extractable (F10).
    """
    spans = [] if is_stream_payload_ctx else _pdf_stream_spans(buf)
    names = {b"EmbeddedFiles", b"Filespec", b"EmbeddedFile"}
    # Rename the structural attachment names to same-length inert names.
    edits = []
    for m in _PDF_NAME_TOKEN_RE.finditer(buf):
        if spans and _pdf_in_spans(m.start(), spans):
            continue
        dec = _pdf_unescape_name(m.group(1))
        if dec in names:
            raw_len = m.end() - m.start()
            if raw_len >= 2:
                edits.append((m.start(), m.end(), b"/" + b"X" * (raw_len - 1)))
    changed = False
    if edits:
        out, last = [], 0
        for a, b, rep in edits:
            out.append(buf[last:a]); out.append(rep); last = b
        out.append(buf[last:])
        buf = b"".join(out)
        changed = True
        spans = [] if is_stream_payload_ctx else _pdf_stream_spans(buf)
    # Blank string values of attachment metadata keys (filename/description).
    buf2, ch = _pdf_blank_key_strings(
        buf, {b"UF", b"F", b"Desc", b"DOS", b"Mac", b"Unix",
              b"Author", b"Creator", b"Producer", b"Title", b"Subject",
              b"Keywords", b"CreationDate", b"ModDate", b"Trapped",
              b"GTS_PDFXVersion"}, spans)
    return buf2, changed or ch


def _pdf_sanitize_attachments(data: bytes, attachment: bool = True) -> tuple:
    """(bytes|None, changed, notes, compressed_ok) strip attachment content in place.

    Embedded file streams are blanked (same length) and Filespec strings and
    `/EmbeddedFiles`/`/Filespec`/`/EmbeddedFile` tokens are neutralized, so the
    PDF stays readable and its xref offsets stay valid. Flate-compressed object
    streams are decompressed, sanitized, and recompressed; when a recompressed
    stream cannot fit the original `/Length` slot the PDF is still omitted as an
    uninspectable attachment (fail closed).
    """
    notes = []
    changed = False
    # 1. Blank embedded-file stream payloads and neutralize their dictionary
    #    type. Only called when a real /EmbeddedFiles//Filespec attachment tree
    #    exists, so XFA document streams are untouched.
    if attachment:
        data = bytearray(data)
        for hs, ps, pe, header, _ks, _es in list(_pdf_stream_positions(bytes(data))):
            low_hdr = header.lower()
            if b"embeddedfile" not in low_hdr:
                continue
            if pe > ps:
                data[ps:pe] = b" " * (pe - ps)
                changed = True
        data = bytes(data)
        # 2. Rename attachment name tokens in uncompressed bytes and blank strings.
        new_data, ch = _pdf_blank_attachment_buffer(data)
        if ch:
            data = new_data
            changed = True
    # 3. Sanitize Flate streams (compressed object streams) that carry
    #    attachment names or metadata.
    records = list(_pdf_stream_positions(data))
    rebuild = []
    pos = 0
    compressed_ok = False
    import zlib
    for hs, ps, pe, header, _ks, es in records:
        if hs is None:
            notes.append("PDF carries compressed object stream(s) that could not "
                         "be inspected for embedded file attachments; metadata left as is")
            return None, changed, notes, False
        if b"FlateDecode" not in header:
            continue
        if b"ObjStm" not in header and b"EmbeddedFile" not in header.lower():
            continue
        try:
            dec = zlib.decompressobj()
            raw = dec.decompress(data[ps:pe], 8_000_000)
            while dec.unconsumed_tail and len(raw) < 64_000_000:
                raw += dec.decompress(dec.unconsumed_tail, 8_000_000)
            if dec.unconsumed_tail:
                raise ValueError("stream exceeds inspection budget")
        except (zlib.error, ValueError) as e:
            notes.append(f"PDF carries an uninspectable compressed stream ({e}); "
                         f"metadata left as is")
            return None, changed, notes, False
        compressed_ok = True
        sanitized, ch2 = _pdf_blank_attachment_buffer(raw, is_stream_payload_ctx=True)
        info_keys = {_pdf_unescape_name(k) for k in _PDF_INFO_KEYS}
        sanitized2, ch3 = _pdf_blank_key_strings(sanitized, info_keys)
        if not (ch2 or ch3):
            continue
        # Recompress level 9; pad to the original slot (zlib ignores trailing
        # padding) so all later xref offsets stay valid.
        comp = zlib.compress(sanitized2, 9)
        if len(comp) > (pe - ps):
            notes.append("PDF attachment metadata could not be recompressed within "
                         "its stream slot; metadata left as is")
            return None, changed, notes, False
        new_payload = comp + b" " * ((pe - ps) - len(comp))
        rebuild.append((ps, pe, new_payload))
        changed = True
    if rebuild:
        out, last = [], 0
        for a, b, rep in sorted(rebuild):
            out.append(data[last:a]); out.append(rep); last = b
        out.append(data[last:])
        data = b"".join(out)
    return data, changed, notes, compressed_ok


def judge_target_code_evidence(ctx: Ctx, rec: dict, target_dir: Path) -> dict:
    """Code-side evidence of the judged target on its ROLE-BEARING corpus.

    The blinded judge view renames every directory/file (dNN/fNNNN), which
    destroys the document roles, figure-name labels and code/ evidence paths the
    scans depend on: a supplementary TeX stopped being recognized as supplementary
    (F06), PKG-4 found no labelled figure file (F07), and a code README was
    scanned as submission prose producing false PKG-2 rows (F37). Materialize
    the target version's original-name corpus in a temporary directory for the
    scan and remove it afterwards. Falls back to the judge view when the version
    corpus cannot be resolved (legacy or minimal callers).
    """
    tid = rec.get("target_id")
    rr = rec.get("round")
    if tid and rr is not None and hasattr(ctx, "root"):
        tmp = None
        try:
            srcs = corpus_sources(ctx, int(rr), str(tid))
            if srcs and any(s[0].is_dir() for s in srcs):
                tmp = tempfile.TemporaryDirectory(prefix="judge-evidence-")
                corpus = Path(tmp.name) / "corpus"
                build_corpus_dir(ctx, int(rr), str(tid), corpus)
                try:
                    return code_side_evidence(
                        ctx, corpus, f"{rec['id']}:judge",
                        sources=[(corpus, "", CORPUS_EXCLUDE_TOP)])
                finally:
                    tmp.cleanup()
                    tmp = None
        except Exception:                                              # noqa: BLE001
            if tmp is not None:
                tmp.cleanup()
    return code_side_evidence(ctx, target_dir, f"{rec['id']}:judge")


def evidence_area_of(rel: str) -> str:
    """The EVIDENCE area a corpus-relative path belongs to ("" when none).

    Evidence areas (`raw-data/`, `human-review-feedback/`, `llm-review-feedback/`)
    are inputs: never submission documents, never written-surface text.
    """
    parts = str(rel or "").replace("\\", "/").lstrip("/").split("/")
    # A blinded judge view relocates the evidence areas under the stable
    # `evidence/<area>/...` root (`_view_layout`). Treat that view root like a
    # top-level area so view scans never score raw data or review feedback as
    # submission prose; a genuinely nested `supp/evidence/raw-data/` stays
    # submission content because the first component is not the view root.
    if len(parts) > 2 and parts[0] == EVIDENCE_VIEW_ROOT \
            and parts[1] in EVIDENCE_DIRNAMES:
        return parts[1]
    top = parts[0] if parts else ""
    return top if top in EVIDENCE_DIRNAMES else ""


# =====================================================================
# CHANGE-HISTORY SUMMARY (post-publication, report-only)
# =====================================================================
# The final corpus's change record is the persistent SIBLING
# `corpus.change_history.md`, outside the submission folder. A lightweight LLM
# session receives a DETERMINISTIC manifest of the submission-file changes and
# appends one git-commit-style summary to its staged `change-history.md`; the
# orchestrator seeds that file from the previous sibling history, enforces the
# append-only prefix, and applies only the appended delta to the sibling. All
# facts, the fallback summary, the idempotency marker and the write scope are
# deterministic code; the LLM writes prose only. This stage is not in the round
# DAG and never feeds selection, ranking, certification or readiness.
CHANGE_HISTORY_FILENAME = "change-history.md"
CHANGE_HISTORY_TITLE = "# Change history\n\n"
CHANGE_HISTORY_TIMEOUT = 6 * 3600
CHANGE_HISTORY_AGENT_ENV = "PAPER_CHANGE_HISTORY_CMD"
CHANGE_HISTORY_MARKER_FMT = "<!-- paper-refine change-history: corpus={digest} -->"
_CHANGE_HISTORY_TEXT_LIMIT = 2_000_000
_CHANGE_HISTORY_DIFF_FILES = 40
_CHANGE_HISTORY_SUMMARY_MAX = 16_000
_CHANGE_HISTORY_HISTORY_MAX = 16 * 1024 * 1024


def change_history_config_from_args(args, ctx) -> dict:
    """Resolve the post-publication change-history agent configuration.

    Default ON. The backend is the explicit command, an environment command, or
    the recorded judge/producer agent command; no agent session is launched
    here (resolving a preset can run the same harness-availability probe the
    run path uses). An unavailable backend is reported to the caller and the
    stage is skipped, never silently replaced with an invented summary.
    """
    cfg = {"enabled": True, "cmd": None, "source": None,
           "timeout": CHANGE_HISTORY_TIMEOUT, "error": None}
    raw = getattr(args, "change_history", None) if args is not None else None
    if raw is not None:
        cfg["enabled"] = bool(raw)
    timeout = getattr(args, "change_history_timeout", None) if args is not None else None
    if timeout is not None:
        if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout < 0:
            die("--change-history-timeout must be a non-negative number of seconds",
                code=2)
        # An explicit 0 means "no timeout" (pausetime.wait semantics), exactly
        # like the other staged timeout flags (F26).
        cfg["timeout"] = timeout
    if not cfg["enabled"]:
        cfg["source"] = "disabled"
        return cfg

    def _parse(text, source):
        try:
            argv = json.loads(text)
        except (TypeError, ValueError):
            cfg["error"] = f"{source} is not a JSON argv list"
            return None
        if not isinstance(argv, list) or not argv:
            cfg["error"] = f"{source} must be a non-empty JSON argv list"
            return None
        return [str(x) for x in argv]

    explicit = (getattr(args, "change_history_agent_cmd", None)
                if args is not None else None)
    if explicit:
        cmd = _parse(explicit, "--change-history-agent-cmd")
        cfg["source"] = "change-history-agent-cmd"
        if cmd:
            cfg["cmd"] = cmd
        return cfg
    env_cmd = os.environ.get(CHANGE_HISTORY_AGENT_ENV)
    if env_cmd:
        cmd = _parse(env_cmd, CHANGE_HISTORY_AGENT_ENV)
        cfg["source"] = "change-history-cmd-env"
        if cmd:
            cfg["cmd"] = cmd
        return cfg
    state = getattr(ctx, "state", {}) if isinstance(getattr(ctx, "state", {}), dict) else {}
    prov = state.get("judge_provider")
    prov = prov if isinstance(prov, dict) else {}
    judge_argv = prov.get("judge_argv")
    if isinstance(judge_argv, list) and judge_argv:
        cfg.update(cmd=[str(x) for x in judge_argv],
                   source="judge_provider.judge_argv")
        return cfg
    # A legacy/custom root may have no replayable argv. Reconstruct the
    # producer's preset only when it is an automated, non-ignored backend.
    run_policy = state.get("run_policy")
    run_policy = run_policy if isinstance(run_policy, dict) else {}
    harness = prov.get("producer_harness") or run_policy.get("agent_harness")
    model = prov.get("producer_model") or run_policy.get("agent_model")
    # The current schema records a custom --agent-cmd (and the preset values it
    # bypassed) in run_policy.agent_model_ignored; keep the legacy key as well.
    ignored = (prov.get("producer_model_ignored")
               or run_policy.get("agent_model_ignored"))
    if (harness and model and prov.get("producer") and not ignored):
        try:
            cmd = resolve_agent_model_cmd(str(harness), str(model), None,
                                          use_env=False)
        except (SystemExit, Exception):                            # noqa: BLE001
            cmd = None
        if cmd:
            cfg.update(cmd=[str(x) for x in cmd], source="run_policy")
            return cfg
    cfg["source"] = "unavailable"
    if not cfg["error"]:
        cfg["error"] = ("no recorded agent backend is replayable; pass "
                        "--change-history-agent-cmd or set "
                        f"{CHANGE_HISTORY_AGENT_ENV}")
    return cfg


def _change_history_counter_index(parts: list):
    """The generation-counter dash field, or None (mirror _increment_counter_name)."""
    def is_date_run(start):
        if start < 0 or start + 2 >= len(parts):
            return False
        year, month, day = parts[start], parts[start + 1], parts[start + 2]
        if not all(re.fullmatch(r"\d+", x or "") for x in (year, month, day)):
            return False
        if len(year) not in (2, 4):
            return False
        try:
            month_i, day_i = int(month), int(day)
        except ValueError:
            return False
        return 1 <= month_i <= 12 and 1 <= day_i <= 31

    for candidate in (1, 2):
        if candidate == 2 and not re.fullmatch(
                r"(?i)(?:submit|submission|submitted)[A-Za-z0-9_]*",
                parts[0] or ""):
            continue
        if candidate < len(parts) and re.fullmatch(
                r"0*[1-9]\d*", parts[candidate] or ""):
            if any(is_date_run(st) for st in (candidate - 2, candidate - 1,
                                              candidate)):
                continue
            # Match _increment_counter_name: a figure, table or data name
            # carries an identity number, not a publication counter. Stripping
            # it would pair Table-1 with Table-2 as one modified file.
            label_token = re.compile(
                r"(?:fig|figure|table|tab|data|dataset|plot|chart|graph|image|img)"
                r"(?:s?\d+)?", re.IGNORECASE)
            if any(label_token.fullmatch(part or "")
                   for part in parts[:candidate]):
                continue
            return candidate
    return None


def _change_history_doc_key(rel: str) -> str:
    """A comparison key ignoring version tokens, provenance and the counter."""
    p = Path(str(rel))
    parts = p.stem.split("-")
    idx = _change_history_counter_index(parts)
    if idx is not None:
        parts = parts[:idx] + parts[idx + 1:]
    stem = "-".join(parts)
    prev = None
    while prev != stem:
        prev = stem
        stem = DOC_TOKEN_RE.sub("", stem)
        stem = DOC_PROVENANCE_SUFFIX_RE.sub("", stem)
    parent = p.parent.as_posix()
    prefix = "" if parent in (".", "") else parent + "/"
    return prefix + stem.lower() + p.suffix.lower()


def _change_history_submission_files(dirp) -> list:
    """Submission files of one package, with a legacy fallback when no prefix."""
    root = Path(dirp)
    if not root.is_dir():
        return []
    try:
        found = prefix_submission_set(root)
        files = [str(x) for x in (found.get("files") or [])]
    except Exception:                                             # noqa: BLE001
        files = []
    if files:
        return sorted(files)
    out = []
    try:
        for p in _iter_tree_files(root):
            if not p.is_file():
                continue
            rel = p.relative_to(root).as_posix()
            if is_evidence_rel(rel) or is_bookkeeping_name(p.name):
                continue
            out.append(rel)
    except Exception:                                             # noqa: BLE001
        return []
    return sorted(out)


def _change_history_text(path: Path):
    """Extracted text for a changed submission file, or None (binary/unsupported)."""
    if path is None:
        return ""
    suffix = path.suffix.lower()
    if suffix not in (".docx", ".tex", ".ltx", ".md", ".markdown", ".txt",
                      ".rst", ".bib", ".bbl"):
        return None
    try:
        if suffix == ".bbl":
            text = read_text_bounded(path, limit=_CHANGE_HISTORY_TEXT_LIMIT) or ""
        else:
            text = _pkg_text_of_doc(path)
    except Exception:                                             # noqa: BLE001
        return None
    if suffix == ".docx" and not text:
        return None
    return str(text or "")[:_CHANGE_HISTORY_TEXT_LIMIT]


def _change_history_diff_stats(old_text: str, new_text: str) -> dict:
    """Line/paragraph diff counts and a bounded excerpt list."""
    old_all = old_text.splitlines()
    new_all = new_text.splitlines()
    old_lines = old_all[:4000]
    new_lines = new_all[:4000]
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines)
    added = removed = replaced = 0
    samples = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag == "insert":
            added += j2 - j1
        elif tag == "delete":
            removed += i2 - i1
        else:
            replaced += 1
            added += j2 - j1
            removed += i2 - i1
        if len(samples) < 6:
            for line in old_lines[i1:i2]:
                if len(samples) >= 6:
                    break
                samples.append("- " + " ".join(line.split())[:160])
            for line in new_lines[j1:j2]:
                if len(samples) >= 6:
                    break
                samples.append("+ " + " ".join(line.split())[:160])
    return {"added": added, "removed": removed, "replaced_blocks": replaced,
            "samples": samples,
            "truncated": len(old_all) > 4000 or len(new_all) > 4000}


def _change_history_changes(orig_dir, final_dir) -> tuple:
    """[(change rows)], original list, final list, errors -- deterministic."""
    orig_dir = Path(orig_dir) if orig_dir else None
    final_dir = Path(final_dir)
    final_files = _change_history_submission_files(final_dir)
    if orig_dir is None or not orig_dir.is_dir():
        return ([], [], final_files,
                ["the pristine original corpus is not available; changes could "
                 "not be compared"])
    errors = []
    orig_files = _change_history_submission_files(orig_dir)
    om, fm = {}, {}
    for rel in orig_files:
        om.setdefault(_change_history_doc_key(rel), []).append(rel)
    for rel in final_files:
        fm.setdefault(_change_history_doc_key(rel), []).append(rel)
    changes = []
    diffs_done = 0
    for key in sorted(set(om) | set(fm)):
        olds = sorted(om.get(key, []))
        news = sorted(fm.get(key, []))
        for i in range(max(len(olds), len(news))):
            old_rel = olds[i] if i < len(olds) else None
            new_rel = news[i] if i < len(news) else None
            if old_rel and new_rel:
                try:
                    same = (sha256_file(orig_dir / old_rel)
                            == sha256_file(final_dir / new_rel))
                except OSError as exc:
                    errors.append(f"{old_rel} -> {new_rel}: {exc}")
                    continue
                if same:
                    continue
                kind = "modified"
            elif new_rel:
                kind = "added"
            else:
                kind = "removed"
            old_text = (_change_history_text(orig_dir / old_rel)
                        if old_rel and orig_dir else "")
            new_text = _change_history_text(final_dir / new_rel) if new_rel else ""
            if old_text is None or new_text is None:
                text_state = "unavailable"
                diff = None
            elif kind in ("added", "removed") and old_text == new_text:
                # One path is absent: an added/removed EMPTY text file still
                # changed the submission set; calling it "visible text
                # unchanged" would misreport a whole-file add/remove (F40).
                text_state = "unavailable"
                diff = None
            elif old_text == new_text:
                text_state = "unchanged"
                diff = None
            elif diffs_done >= _CHANGE_HISTORY_DIFF_FILES:
                text_state = "skipped"
                diff = None
            else:
                text_state = "changed"
                diff = _change_history_diff_stats(old_text, new_text)
                diffs_done += 1
            changes.append({"kind": kind, "base_rel": old_rel,
                            "final_rel": new_rel, "text_state": text_state,
                            "diff": diff})
    return changes, orig_files, final_files, errors


def _change_history_check_lines(ctx, r: int) -> tuple:
    """Recorded final-round stage counts, plus the champion withheld note."""
    lines = []
    runs = getattr(ctx, "state", {}).get("runs") if isinstance(
        getattr(ctx, "state", {}), dict) else {}
    runs = runs if isinstance(runs, dict) else {}
    interesting = {"guided_review", "cold_start_review",
                   "review_finding_filtering", "revision_audit",
                   "revision_repair", "revise", "integrate", "champion_audit"}
    for rid in sorted(runs):
        rec = runs.get(rid)
        if not isinstance(rec, dict):
            continue
        try:
            if int(rec.get("round") or 0) != int(r):
                continue
        except (TypeError, ValueError):
            continue
        kind = str(rec.get("kind") or "")
        if kind not in interesting:
            continue
        try:
            note = str(_stage_finding_counts(ctx, rec) or "").strip()
        except Exception:                                         # noqa: BLE001
            note = ""
        if note.startswith("findings:"):
            note = note[len("findings:"):].strip()
        if note:
            lines.append(f"- `{rid}` ({kind}): {note}")
    withheld = None
    withheld_line = None
    try:
        audit = ctx.run(rid_champion_audit(int(r))) or {}
        _wh = audit.get("champion_withheld")
        if isinstance(_wh, dict) and _wh:
            withheld = _wh
            withheld_line = (
                f"- `{rid_champion_audit(int(r))}`: candidate withheld — "
                + str(_wh.get("reason") or "")[:300])
    except Exception:                                             # noqa: BLE001
        pass
    # Keep the withheld note even when the stage lines hit the cap: dropping it
    # would hide the one fact that explains a pre-repair champion in the final
    # corpus. The data record carries it too, but the agent reads the Markdown.
    if withheld_line:
        lines = lines[:19] + [withheld_line]
    return lines[:20], withheld


def _change_history_manifest(ctx, tmp: Path, dst: Path, digest: str,
                             renamed: int) -> tuple:
    """Deterministic facts for the agent, plus the fallback-summary inputs."""
    r = int(ctx.rounds_count() or 0)
    rr = ctx.round_get(r) if r else {}
    rr = rr if isinstance(rr, dict) else {}
    champion = str(rr.get("champion") or rr.get("champion_rep") or "unknown")
    champion_rep = str(rr.get("champion_rep") or "")
    orig_dir = getattr(ctx, "pristine", None)
    changes, orig_files, final_files, errors = _change_history_changes(orig_dir, tmp)
    checks, withheld = _change_history_check_lines(ctx, r)
    data = {
        "root": Path(getattr(ctx, "root", "")).name, "round": r,
        "champion": champion, "champion_rep": champion_rep,
        "final_corpus": dst.name, "final_corpus_name": dst.name,
        "digest": digest, "renamed": int(renamed or 0),
        "changes": changes, "orig_files": orig_files,
        "final_files": final_files, "errors": errors,
        "checks": checks, "withheld": withheld if isinstance(withheld, dict) else None,
    }
    lines = [
        "# Deterministic change manifest",
        "",
        "Use only these facts. The deliverable in this sandbox is `change-history.md`; "
        f"the orchestrator publishes it to the sibling `{FINAL_CLEAN_CHANGE_HISTORY_NAME}`, "
        "outside the submission folder.",
        "",
        f"- Root: `{Path(getattr(ctx, 'root', '')).name}`",
        f"- Final corpus: `{dst.name}`",
        f"- Round: {r}",
        f"- Final champion: `{champion}`"
        + (f" (base `{champion_rep}`)" if champion_rep and champion_rep != champion else ""),
        f"- Final corpus digest: `{digest}`",
        f"- Generation counters advanced: {int(renamed or 0)}",
        f"- Submission files: {len(orig_files)} original, {len(final_files)} final, "
        f"{len(changes)} changed",
    ]
    if champion == A1_ID and champion_rep and champion_rep != champion:
        lines.append("- Champion note: no fresh arm outranked the base; "
                     "the incumbent base was retained.")
    if errors:
        lines.append("- Manifest comparison gap(s):")
        lines.extend(f"  - {e}" for e in errors[:8])
    lines.append("")
    if not changes:
        if errors:
            lines.append("Submission-file comparison unavailable; see the gap(s) "
                         "above.")
        else:
            lines.append("No submission-file content differs from the pristine "
                         "source (name/token changes only).")
    else:
        lines.append("## Changed submission files")
        lines.append("")
        for change in changes:
            if change["kind"] == "modified":
                label = (f"- `{change['final_rel']}` (modified from "
                         f"`{change['base_rel']}`)")
            elif change["kind"] == "added":
                label = f"- `{change['final_rel']}` (added)"
            else:
                label = f"- `{change['base_rel']}` (removed)"
            state = change["text_state"]
            if state == "changed":
                d = change.get("diff") or {}
                phrase = (f"text changed (+{d.get('added', 0)}/"
                          f"-{d.get('removed', 0)} lines, "
                          f"{d.get('replaced_blocks', 0)} replaced block(s)"
                          + (", diff capped" if d.get("truncated") else "") + ")")
            elif state == "unchanged":
                phrase = "visible text unchanged; formatting/byte-only change"
            elif state == "skipped":
                phrase = "text diff skipped (changed-file diff limit reached)"
            else:
                phrase = "binary/unsupported text comparison; bytes changed"
            lines.append(f"{label}: {phrase}")
            samples = (change.get("diff") or {}).get("samples") or []
            if samples:
                lines.append("  ```diff")
                for sample in samples:
                    lines.append("  " + str(sample).replace("```", "'''"))
                lines.append("  ```")
    if checks:
        lines.append("")
        lines.append("## Recorded pipeline checks (final round)")
        lines.extend(checks)
    lines.append("")
    lines.append("Notes: comparison ignores version tokens and the publication "
                 "generation counter; identical-content files are not listed as changed. "
                 "Text comparisons use extracted visible paragraph/line text; PDFs and "
                 "binary files are flagged when bytes differ.")
    return "\n".join(lines) + "\n", data


def _change_history_fallback_summary(data: dict) -> str:
    """A deterministic git-commit-style summary when the LLM is unavailable."""
    changes = data.get("changes") or []
    n = len(changes)
    r = data.get("round") or 0
    champion = data.get("champion") or "unknown"
    if n == 0:
        if data.get("errors"):
            subject = (f"chore: record round {r} champion {champion} "
                       f"(comparison unavailable)")
        else:
            subject = (f"chore: record round {r} champion {champion} with no "
                       f"submission-file changes")
    else:
        text_changed = any(c.get("text_state") == "changed" for c in changes)
        kind = "docs" if text_changed else "style"
        subject = (f"{kind}: update {n} submission file(s) for round {r} "
                   f"(champion {champion})")
    if len(subject) > 72:
        subject = subject[:69].rstrip() + "..."
    body = []
    rep = data.get("champion_rep") or ""
    body.append(f"- Champion: {champion}"
                + (f" (base {rep})" if rep and rep != champion else "")
                + f"; round {r}.")
    if data.get("renamed"):
        body.append(f"- Publication advanced {data['renamed']} generation counter(s).")
    if not changes:
        if data.get("errors"):
            body.append("- Submission-file comparison gap: "
                        + str((data.get("errors") or [""])[0])[:240] + ".")
        else:
            body.append("- No submission-file content changes.")
    else:
        for ch in changes[:10]:
            target = ch.get("final_rel") or ch.get("base_rel") or "?"
            if ch.get("kind") == "modified":
                desc = f"modified from {ch.get('base_rel')}"
            elif ch.get("kind") == "added":
                desc = "added"
            else:
                desc = "removed"
            state = ch.get("text_state")
            if state == "changed":
                d = ch.get("diff") or {}
                desc += (f"; text changed (+{d.get('added', 0)}/"
                         f"-{d.get('removed', 0)} lines)")
            elif state == "unchanged":
                desc += "; visible text unchanged (formatting/byte-only)"
            elif state == "skipped":
                desc += "; text diff skipped"
            else:
                desc += "; binary change"
            body.append(f"- {target}: {desc}")
        if len(changes) > 10:
            body.append(f"- ... and {len(changes) - 10} more changed submission "
                        "file(s).")
    return subject + "\n\n" + "\n".join(body) + "\n"


def _change_history_prompt() -> str:
    return (
        "You are the CHANGE-HISTORY reporter. Read CHANGE_MANIFEST.md in this sandbox.\n\n"
        "Append ONE concise git-commit-style summary of the submission-file changes to "
        "change-history.md.\n"
        "- Use append mode: preserve every existing byte of change-history.md exactly.\n"
        "- Do not edit any other file.\n"
        "- Use only facts in CHANGE_MANIFEST.md; do not invent file names, numbers, "
        "findings, or claims.\n"
        "- Write a concise subject line, a blank line, then short bullet points.\n\n"
        "The file change-history.md is the deliverable; finish when your summary is "
        "appended.\n"
    )


def _change_history_marker(digest: str) -> str:
    return CHANGE_HISTORY_MARKER_FMT.format(digest=str(digest or ""))


def _change_history_read(path: Path):
    try:
        p = Path(path)
        if not p.is_file() or p.is_symlink():
            return None
        return read_regular_file(p, max_bytes=_CHANGE_HISTORY_HISTORY_MAX)
    except OSError:
        return None


def _change_history_known_names(data: dict) -> set:
    names = set()
    for rel in list(data.get("orig_files") or []) + list(data.get("final_files") or []):
        rel = str(rel)
        names.add(rel.lower())
        names.add(Path(rel).name.lower())
        try:
            names.add(_change_history_doc_key(rel))
            names.add(_change_history_doc_key(Path(rel).name))
        except Exception:                                         # noqa: BLE001
            pass
    for ch in data.get("changes") or []:
        for key in ("base_rel", "final_rel"):
            rel = ch.get(key)
            if rel:
                names.add(str(rel).lower())
                names.add(Path(str(rel)).name.lower())
                try:
                    names.add(_change_history_doc_key(str(rel)))
                    names.add(_change_history_doc_key(Path(str(rel)).name))
                except Exception:                                 # noqa: BLE001
                    pass
    return names


def _change_history_unknown_paths(summary: str, data: dict) -> list:
    """File-like names in the LLM summary that are not in the manifest facts."""
    known = _change_history_known_names(data)
    exts = ("docx?|pdf|tex|ltx|md|markdown|txt|rtf|odt|bib|bbl|xlsx?|csv|tsv|"
            "pptx?|png|jpe?g|tiff?|eps|svg|zip|gz|json|xml|html?|py|r|ipynb|"
            "ya?ml")
    found = set(re.findall(
        r"\b[A-Za-z0-9_][A-Za-z0-9._/-]*\.(?:"
        + exts + r")\b",
        summary or "", flags=re.I))
    unknown = []
    for token in sorted(found):
        low = token.lower()
        if low in known:
            continue
        try:
            if (_change_history_doc_key(token) in known
                    or _change_history_doc_key(Path(token).name) in known):
                continue
        except Exception:                                         # noqa: BLE001
            pass
        unknown.append(token)
    return unknown


def _change_history_normalize_tail(text: str) -> str:
    tail = str(text or "").strip()
    if tail.startswith("```") and tail.rstrip().endswith("```"):
        lines = tail.splitlines()
        if len(lines) >= 2:
            tail = "\n".join(lines[1:-1]).strip()
    return tail


def _change_history_agent(ctx, old_text: str, manifest_text: str,
                          data: dict, cfg: dict, dst: Path) -> tuple:
    """Run the lightweight agent in a fresh sandbox; return (tail, info)."""
    sandbox = ctx.reports_dir / "change_history"
    info = {"used": False, "command": None, "source": cfg.get("source"),
            "rc": None, "duration": 0.0, "error": None, "ok": False,
            "sandbox": str(sandbox)}
    try:
        if sandbox.is_symlink() or sandbox.is_file():
            sandbox.unlink()
        elif sandbox.is_dir():
            rmtree_force(sandbox)
        sandbox.mkdir(parents=True, exist_ok=True)
        manifest_path = sandbox / "CHANGE_MANIFEST.md"
        manifest_json = sandbox / "CHANGE_MANIFEST.json"
        history_path = sandbox / CHANGE_HISTORY_FILENAME
        prompt_path = sandbox / "PROMPT.md"
        write_text_atomic(manifest_path, manifest_text)
        write_json_atomic(manifest_json, data)
        write_text_atomic(history_path, old_text)
        write_text_atomic(prompt_path, _change_history_prompt())
        before = {p.name: sha256_file(p)
                  for p in (manifest_path, manifest_json, prompt_path)}
    except Exception as exc:                                      # noqa: BLE001
        info["error"] = f"could not stage the change-history sandbox: {exc}"
        return None, info
    cmd = [str(x) for x in (cfg.get("cmd") or [])]
    if not cmd:
        info["error"] = cfg.get("error") or "no change-history agent backend"
        return None, info
    info["used"] = True
    info["command"] = [str(x) for x in redact_argv(cmd)]
    rec = {"id": "change_history", "kind": "change-history", "round": 0,
           "attempts_done": 0}
    try:
        res = _execute_attempt_in(
            sandbox, rec, cmd,
            int(CHANGE_HISTORY_TIMEOUT if cfg.get("timeout") is None
                else cfg["timeout"]),
            prompt_name="PROMPT.md", log_name="_agent.log",
            archive_marker=False, ctx=ctx)
    except Exception as exc:                                      # noqa: BLE001
        info["error"] = f"{type(exc).__name__}: {exc}"
        return None, info
    info["rc"] = res.get("rc")
    info["duration"] = round(float(res.get("dur") or 0.0), 1)
    info["error"] = res.get("error")
    if res.get("error") or res.get("rc") not in (0, None):
        return None, info
    try:
        after = {p.name: sha256_file(p)
                 for p in (manifest_path, manifest_json, prompt_path)}
    except OSError as exc:
        info["error"] = f"could not re-hash the change-history inputs: {exc}"
        return None, info
    if after != before:
        info["error"] = "the agent modified a read-only change-history input"
        return None, info
    try:
        new_text = read_text_bounded(
            history_path, limit=max(2 * 1024 * 1024,
                                    len(old_text.encode("utf-8")) + 256 * 1024))
    except Exception as exc:                                      # noqa: BLE001
        info["error"] = f"could not read the staged change-history file: {exc}"
        return None, info
    if new_text is None:
        info["error"] = "the agent did not leave a readable change-history.md"
        return None, info
    if not new_text.startswith(old_text):
        info["error"] = ("the agent overwrote existing change-history.md content "
                         "(append-only prefix violated)")
        return None, info
    tail = _change_history_normalize_tail(new_text[len(old_text):])
    if not tail:
        info["error"] = "the agent appended no summary text"
        return None, info
    if len(tail) > _CHANGE_HISTORY_SUMMARY_MAX:
        info["error"] = f"the appended summary is too long ({len(tail)} chars)"
        return None, info
    unknown = _change_history_unknown_paths(tail, data)
    if unknown:
        info["error"] = ("the summary names file(s) not in CHANGE_MANIFEST.md: "
                         + ", ".join(unknown[:5]))
        return None, info
    info["ok"] = True
    return tail, info


def _change_history_write_report(ctx, report: dict) -> None:
    try:
        write_json_atomic(ctx.reports_dir / "change_history.json", report)
    except OSError:
        pass


def _publish_change_history_impl(ctx, tmp: Path, dst: Path, renamed: int = 0) -> None:
    tmp = Path(tmp)
    dst = Path(dst)
    cfg = getattr(ctx, "_change_history", None)
    cfg = cfg if isinstance(cfg, dict) else None
    enabled = bool(cfg.get("enabled")) if cfg else False
    history_path = Path(ctx.root) / FINAL_CLEAN_CHANGE_HISTORY_NAME
    # The persistent history is the root-level sibling, never a file in the
    # submission folder. A pre-relocation root may still carry it inside the
    # final corpus; migrate it once so no bytes are lost.
    old_bytes = _change_history_read(history_path)
    if old_bytes is None:
        legacy = [dst / CHANGE_HISTORY_FILENAME, tmp / CHANGE_HISTORY_FILENAME]
        pristine = getattr(ctx, "pristine", None)
        if pristine:
            legacy.append(Path(pristine) / CHANGE_HISTORY_FILENAME)
        for candidate in legacy:
            old_bytes = _change_history_read(candidate)
            if old_bytes is None:
                continue
            try:
                write_bytes_atomic(history_path, old_bytes)
            except OSError as exc:
                print(f"[decide] change-history: WARNING: could not move the previous "
                      f"history out of the submission folder ({exc})")
                _change_history_write_report(ctx, {
                    "generated": utcnow(), "enabled": enabled, "status": "error",
                    "history_path": str(history_path), "final_corpus": str(dst),
                    "error": f"{type(exc).__name__}: {exc}",
                    "agent": None, "fallback": False, "summary": None})
                return
            break
    # The staged final corpus must stay free of the state file even if a
    # pre-relocation winner/source carried it; its bytes were migrated above.
    legacy_tmp = tmp / CHANGE_HISTORY_FILENAME
    if legacy_tmp.is_file() or legacy_tmp.is_symlink():
        try:
            rmtree_force(legacy_tmp)
        except OSError as exc:
            print(f"[decide] change-history: WARNING: could not remove the legacy "
                  f"in-corpus history ({exc})")
    old_exists = old_bytes is not None
    old_text = old_bytes.decode("utf-8", "replace") if old_exists else ""
    if cfg is None:
        return
    if not enabled:
        print("[decide] change-history: off"
              + (" (existing history preserved)" if old_exists else ""))
        _change_history_write_report(ctx, {
            "generated": utcnow(), "enabled": False, "status": "off",
            "history_path": str(history_path),
            "final_corpus": str(dst), "preserved": old_exists,
            "agent": None, "fallback": False, "summary": None})
        return
    digest = manifest_digest(corpus_dir_manifest(tmp))
    marker = _change_history_marker(digest)
    if old_exists and marker in old_text:
        print(f"[decide] change-history: current corpus already recorded; "
              f"preserved {history_path.name}")
        _change_history_write_report(ctx, {
            "generated": utcnow(), "enabled": True, "status": "reused",
            "history_path": str(history_path),
            "final_corpus": str(dst), "digest": digest, "marker": marker,
            "agent": None, "fallback": False, "summary": None})
        return
    cmd = cfg.get("cmd")
    if not cmd:
        print(f"[decide] change-history: skipped ({cfg.get('error') or 'no agent backend'})")
        _change_history_write_report(ctx, {
            "generated": utcnow(), "enabled": True, "status": "skipped",
            "history_path": str(history_path),
            "final_corpus": str(dst), "digest": digest,
            "error": cfg.get("error") or "no agent backend",
            "agent": None, "fallback": False, "summary": None})
        return
    if not old_exists:
        old_text = CHANGE_HISTORY_TITLE
    try:
        manifest_text, data = _change_history_manifest(ctx, tmp, dst, digest, renamed)
    except Exception as exc:                                      # noqa: BLE001
        print(f"[decide] change-history: WARNING: could not build the manifest "
              f"({type(exc).__name__}: {exc}); using a minimal manifest")
        r = int(ctx.rounds_count() or 0)
        rr = ctx.round_get(r) if r else {}
        rr = rr if isinstance(rr, dict) else {}
        data = {"round": r, "champion": rr.get("champion") or "unknown",
                "champion_rep": rr.get("champion_rep") or "",
                "final_corpus": dst.name, "final_corpus_name": dst.name,
                "digest": digest, "renamed": int(renamed or 0),
                "changes": [], "orig_files": [], "final_files": [],
                "checks": [], "errors": [f"{type(exc).__name__}: {exc}"]}
        manifest_text = ("# Deterministic change manifest\n\n"
                         f"- Root: `{Path(getattr(ctx, 'root', '')).name}`\n"
                         f"- Final corpus: `{dst.name}`\n"
                         f"- Final corpus digest: `{digest}`\n"
                         f"- Manifest generation error: {type(exc).__name__}: {exc}\n")
    tail, agent_info = _change_history_agent(
        ctx, old_text, manifest_text, data, cfg, dst)
    fallback = False
    if not tail:
        fallback = True
        tail = _change_history_fallback_summary(data)
    # Append the agent's summary (or deterministic fallback) to the root-level
    # sibling. The HTML marker makes a repeat decide over the same final corpus
    # idempotent without an LLM call. The submission folder is never touched.
    prefix = ""
    if old_text:
        if not old_text.endswith("\n"):
            prefix += "\n"
        if not old_text.endswith("\n\n"):
            prefix += "\n"
    block = prefix + marker + "\n" + tail.rstrip() + "\n"
    try:
        if old_exists:
            append_text_no_follow(history_path, block)
        else:
            write_text_atomic(history_path, old_text + block)
    except OSError as exc:
        print(f"[decide] change-history: WARNING: could not append the summary "
              f"({exc})")
        _change_history_write_report(ctx, {
            "generated": utcnow(), "enabled": True, "status": "error",
            "history_path": str(history_path),
            "final_corpus": str(dst), "digest": digest, "marker": marker,
            "agent": agent_info, "fallback": fallback,
            "error": f"{type(exc).__name__}: {exc}", "summary": None})
        return
    status = "fallback" if fallback else "appended"
    print(f"[decide] change-history: {status} -> {history_path.name}"
          + (" (deterministic fallback)" if fallback else ""))
    _change_history_write_report(ctx, {
        "generated": utcnow(), "enabled": True, "status": status,
        "history_path": str(history_path),
        "final_corpus": str(dst), "digest": digest, "marker": marker,
        "agent": agent_info, "fallback": fallback, "summary": tail,
        "changed_files": len(data.get("changes") or [])})


def _publish_change_history_into(ctx, tmp: Path, dst: Path,
                                 renamed: int = 0) -> None:
    """Publish-side hook; reporting failures never block publication."""
    try:
        _publish_change_history_impl(ctx, tmp, dst, renamed)
    except Exception as exc:                                      # noqa: BLE001
        try:
            print(f"[decide] change-history: WARNING: {type(exc).__name__}: {exc}")
            _change_history_write_report(ctx, {
                "generated": utcnow(), "enabled": bool(
                    (getattr(ctx, "_change_history", None) or {}).get("enabled")),
                "status": "error", "error": f"{type(exc).__name__}: {exc}"})
        except Exception:                                         # noqa: BLE001
            pass


