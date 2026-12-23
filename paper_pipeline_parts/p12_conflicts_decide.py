# -*- coding: utf-8 -*-
# Part 12/32 of the pipeline -- executed by the
# loader, in order, in the loader's own module globals. Imports and names
# defined by earlier parts are therefore in scope exactly as they were in
# the single-file source.
from __future__ import annotations

import glob
import zlib
# ---------------------------------------------------------------------
# PACKAGE HYGIENE (rule family PKG-*).
#
# The published package is what the author hands to the journal, and it carries
# whatever the champion corpus carries. Two classes shipped in real runs:
#   * the pipeline's OWN by-products (a re-authoring ledger with the internal
#     "machine-readable exceptions" block). They are stripped by NAME now
#     (`is_bookkeeping_name`, version token included) and anything that still
#     reaches the staging tree is REPORTED here.
#   * the author's own files carrying INTERNAL review material -- a
#     `raw-data.README.md` that answers two external AI-review sessions and
#     quotes their chat URLs. Nothing in a manuscript package should hand a
#     reviewer an internal critique of that same package.
# A PDF the package ships is checked with the artifact rules (FMT-PDF1..3): an
# unfilled Adobe form is a "required document" that renders blank.
# ---------------------------------------------------------------------

# PKG-1's pattern table, text-file extensions/budget and scanner live in
# p27_late_checks.py (the source-layout split keeps every part under the
# documented 10,000-line limit); they are read at CALL time from the shared
# module globals, exactly as before the split.

# PKG-2: a to-be-submitted file that points at what the submission does not carry
# (the analysis code, the raw data, the review feedback, the author's README
# files) leaves its reader -- the journal, a reviewer, a rebuild -- a reference
# it can never resolve. Two reference SHAPES are reported, because authors write
# both (the second one was the 2026-10-15 gap: a supplementary legend that names
# a script and an archive the submission never carries, with no `code/` path to
# match):
#   * an AREA-PREFIXED path, whose FIRST segment is one of those area names and
#     that is not the tail of a longer path or URL (`https://host/tree/main/code/a.py`
#     is not the author's own `code/`, so the "nothing word-like or `/` before
#     it" guard keeps URLs and longer paths out);
#   * a plain FILE NAME the package carries ONLY inside such an area (or as one
#     of its never-shipped by-products): the name resolves against the package
#     itself, so it is a row exactly when the shipped reader cannot open it.
# A name the package does not carry at all (an external repository's file, a
# producer only the journal has) is NOT this scan's business: only a pointer at
# something the package itself holds outside the submission is.
# The row is a REPORT, never a rewrite and never a failure: the pointer lives in
# the author's prose.


# The extensions a written reference carries. A fixed list, never "any dotted
# token": prose abbreviations ("et al."), figure call-outs ("Fig. 2"), model
# names ("DeepSeek-V4.1-Flash") and DOIs must not read as filenames.
PKG2_NAME_EXTS = (
    "py", "pyi", "ipynb", "r", "rmd", "sh", "bash", "c", "cc", "cpp", "h", "hpp",
    "java", "js", "mjs", "ts", "pl", "jl", "m", "sql",
    "zip", "tar", "tgz", "gz", "bz2", "xz", "7z",
    "csv", "tsv", "txt", "dat", "parquet", "feather",
    "xlsx", "xls", "ods", "json", "jsonl", "ndjson", "yaml", "yml", "toml",
    "ini", "cfg", "conf", "env", "xml", "html", "htm", "css",
    "md", "markdown", "rst", "tex", "ltx", "bib", "bbl", "docx", "doc",
    "pdf", "png", "jpg", "jpeg", "tif", "tiff", "eps", "svg",
    "h5", "hdf5", "npz", "npy", "pkl", "pth", "joblib", "rds",
    "fa", "fasta", "fq", "fastq", "fq.gz", "fastq.gz", "fa.gz", "fasta.gz",
    "csv.gz", "tsv.gz", "tar.gz", "tgz", "bed.gz", "vcf.gz", "bam.gz",
    "bam", "vcf", "bed", "gff", "gtf",
    "out", "log", "lst",
)


def _pkg2_name_pattern():
    """The written-filename token a shipped document may refer by name.

    Parentheses are NOT part of the name class: Word prose writes "(hpep-v07.zip)"
    and an example path's own parentheses must not travel into the reference the
    row names. The lookbehind keeps a URL tail or a longer path out (`/code/a.py`
    is the area pattern's job), the lookahead keeps a longer NAME out
    (`README.md.bak`, `data.csv.gz`), and a one-letter time of day (`9 a.m.`) is
    never a filename.
    """
    ext = "|".join(re.escape(e) for e in sorted(set(PKG2_NAME_EXTS), key=len, reverse=True))
    return re.compile(r"(?<![\w./\\+\-])(?![aApP]\.m(?![A-Za-z])|e\.g|i\.e)"
                      r"(?:[\w.\-+]+[/\\])*[\w\-+]+\.(?:"
                      + ext + r")(?!\w|\.\w)", re.I)


PKG2_NAME_RE = _pkg2_name_pattern()


# A sentence that LOCATES its material elsewhere -- a public repository, a
# deposit, a DOI link, an archive -- resolves for the reader even when this very
# package carries a same-named file outside the submission (a `code/` copy of a
# script the manuscript says is "in the hpep subdirectory of that repository").
# The 2026-10-15 discovery round: without this guard the bare-name rule could
# delete a Methods sentence whose pointer really does resolve.
PKG2_EXTERNAL_LOCATOR_RE = re.compile(
    r"(?i)https?://|www\.|\b(?:github|gitlab|bitbucket|sourceforge|zenodo|figshare|dryad|"
    r"osf\.io|protocols\.io|doi\.org|repositor(?:y|ies)|repo\b|deposit(?:ed|ory)?|"
    r"archived at|available (?:at|from|on)|publicly available|openly available)\b")


def _pkg2_locator_clause(text: str, start: int, end: int) -> tuple:
    """(slice start, slice end) of the clause that carries `[start,end)`.

    A locator and an unrelated path in one sentence must not excuse each other
    (F014), so the sentence is split at coordinating conjunctions and
    semicolons. A locator in the SAME clause as the reference still exempts it
    (F015: "the scripts and README.md are archived at https://...").
    """
    a, b = 0, len(text)
    mod = _format_module()
    if mod is not None and hasattr(mod, "sentence_spans"):
        try:
            for sa, sb in mod.sentence_spans(text):
                if sa <= start and end <= sb:
                    a, b = sa, sb
                    break
        except Exception:                                             # noqa: BLE001
            pass
    if a == 0 and b == len(text):
        a = text.rfind("\n", 0, start) + 1
        nl = text.find("\n", end)
        b = nl if nl >= 0 else len(text)
    # Semicolon is NOT a cut: "We ran X; the script is public at <url>" is one
    # explanatory statement. A coordinating conjunction is the separator F014
    # needs ("data at <url> AND the analysis is in code/x.py").
    cut = re.compile(r",?\s+(?:and|but|whereas|while)\s+", re.I)
    lo, hi = a, b
    for m in cut.finditer(text, a, b):
        if m.end() <= start:
            lo = m.end()
        elif m.start() >= end:
            hi = m.start()
            break
    return lo, hi


def _pkg2_external_locator(text: str, start: int, end: int) -> bool:
    """True when the reference's own CLAUSE points the reader at a locator.

    Clause-scoped on purpose: a paragraph may cite a work whose embedded
    `itemData` carries a DOI URL, and that must not excuse a pointer in a
    different sentence (or a different clause of the same sentence, F014).
    """
    lo, hi = _pkg2_locator_clause(text, start, end)
    return bool(PKG2_EXTERNAL_LOCATOR_RE.search(text[lo:hi]))


def _pkg2_name_index(root: Path, area_set: set, is_submitted=None,
                     declaration=None) -> tuple:
    """Which written file names THIS package ships, and which it does not.

    Four lookup structures over one walk (following directory links, like every
    corpus identity walk):
      * `shipped_paths` / `shipped_names` -- the files a submission carries;
      * `absent_paths` / `absent_names` -- the files the package holds but a
        submission does not: everything inside a non-carried area plus the
        never-shipped by-products (a Word owner file, a difference-tracking
        auxiliary, the pipeline's own bookkeeping).
    A name is reported only when it resolves to the second group: a shipped name
    resolves for the reader, and a name the package does not carry at all is not
    a pointer at this package's own material.
    """
    shipped_paths, shipped_names = set(), set()
    absent_paths, absent_names = {}, {}
    if declaration is not None:
        _decl, _own_filter = declaration, (is_submitted or (lambda _rel: True))
    elif is_submitted is not None:
        # The caller already read the declaration: do NOT walk the tree again
        # (F225, the one-read guarantee).
        _decl, _own_filter = {}, is_submitted
    else:
        _decl, _own_filter = declared_submission_filter(Path(root))
    _is_submitted = is_submitted or _own_filter
    _decl_patterns = tuple(_decl.get("patterns") or ())
    for p in _iter_tree_files(root, follow_dir_links=True):
        try:
            rel = p.relative_to(root).as_posix()
        except ValueError:                                             # pragma: no cover
            continue
        top = rel.split("/", 1)[0].lower()
        absent = (top in area_set or is_word_owner_name(p.name)
                  or _is_aux_doc(p.name) or is_bookkeeping_name(p.name))
        if not absent and not _is_submitted(rel):
            # The package's OWN README declares which files are submitted; a file
            # it excludes is not carried by the submission, whatever the
            # pipeline's default area model says (2026-10-15).
            absent = True
        if absent:
            absent_names.setdefault(p.name.lower(), []).append(rel)
            absent_paths.setdefault(rel.lower(), rel)
        else:
            shipped_paths.add(rel.lower())
            shipped_names.add(p.name.lower())
    # The fifth element is the submission declaration the index was built under
    # (empty when the package declares none): the caller's row hint names it, so
    # the author reads WHY a carried file counts as not-submitted.
    return shipped_paths, shipped_names, absent_paths, absent_names, _decl_patterns


def _pkg2_name_resolution(ref: str, index: tuple):
    """(reason, where) for a written file name: "shipped", "absent" or "unknown".

    `ref` is the token as the author wrote it (`jf_supplement_analysis.py`, or a
    relative path). "absent" carries the package-relative path(s) where the file
    actually lives -- the row names them, so the author sees which area the
    reader would have to reach into.
    """
    shipped_paths, shipped_names, absent_paths, absent_names = index[:4]
    key = str(ref or "").strip().replace("\\", "/")
    key = posixpath.normpath(key)
    while key.startswith("./"):
        key = key[2:]
    low = key.lower()
    base = low.rsplit("/", 1)[-1]
    if low in shipped_paths:
        return "shipped", []
    if low in absent_paths:
        return "absent", [absent_paths[low]]
    if "/" not in low and base in shipped_names: return "shipped", []
    if "/" in low:
        return "unknown", []
    hits = absent_names.get(base) or []
    if hits:
        return "absent", sorted(hits)
    return "unknown", []


def _pkg2_url_query_value(line: str, start: int) -> bool:
    """Is `line[start:]` the value of a URL query/fragment key (not a pointer)?

    `Query: https://example.com/get?file=README.md` names the URL's query
    value, not the author's file; `Build with SRC=code/analysis.py` is a
    pointer the reader cannot resolve. Both are preceded by `=`, so the
    character alone cannot decide -- the token carrying the `=` does (a URL
    token carries `://` or `?` before it).
    """
    i = start - 1
    if i < 0 or line[i] != "=":
        return False
    while i > 0 and not line[i - 1].isspace():
        i -= 1
    token = line[i:start]
    return "://" in token or "?" in token


# PKG-3: a file NAME a to-be-submitted document points at, which this package
# carries NOWHERE. The pointer verb matters: "the custom generators in
# `data3from2.py` are seeded deterministically" (the 2026-10-15 CopyNumBench
# Methods) points the reader at a file; a bare inventory row or a path inside a
# code block does not. `in`/`from`/`by`/`see` are the shapes the operator's
# report used, and the multiword forms below are the explicit "where the
# material lives" spellings. Generic connectors ("with", "as", "at") are NOT
# verbs here: "invoked with a single command: \code{snake.py}" is a command
# line, not a pointer, and matching it turned a benchmark appendix into 30 rows.
PKG3_POINTER_VERB_RE = re.compile(
    r"(?i)\b(?:in|into|inside|from|by|see|produced by|generated by|written by|"
    r"created by|built by|stored in|shipped (?:in|with)|distributed with|provided in|"
    r"recorded in|listed in|contained in|called|named|supplied (?:in|by)|"
    r"available (?:in|from|as)|described in|defined in)\b")
# PKG-3's locator test is STRICTER than PKG-2's: PKG-2 may not delete a sentence
# whose pointer "resolves" in the loose sense ("the deposited code"), while
# PKG-3 only reports -- and "reproducible from the deposited code ... the custom
# generators in data3from2.py" still names a file nobody can resolve. A real
# locator (URL, repository, DOI, accession, a deposit named with its target) is
# what suppresses a PKG-3 row.
PKG3_LOCATOR_RE = re.compile(
    r"(?i)https?://|www\.|\b(?:github|gitlab|bitbucket|sourceforge|zenodo|figshare|dryad|"
    r"osf\.io|protocols\.io|doi\.org|repositor(?:y|ies)|repo\b|deposited (?:at|in|with)|"
    r"archived at|available (?:at|from|on)|accession)\b")


def _sentence_has_locator(line: str, start: int, end: int, pattern) -> bool:
    """True when the SENTENCE of `line` around [start, end) matches `pattern`.

    The same sentence-scoping `_pkg2_external_locator` uses (the formatter's own
    `sentence_spans`, with a `. ` fallback), with the CALLER's pattern: PKG-2
    asks the loose question ("does this sentence locate its material anywhere"),
    PKG-3 the strict one (a URL, a repository, a DOI, an accession).
    """
    mod = _format_module()
    if mod is not None and hasattr(mod, "sentence_spans"):
        try:
            for a, b in mod.sentence_spans(line):
                if a <= start and end <= b:
                    return bool(pattern.search(line[a:b]))
        except Exception:                                             # noqa: BLE001
            pass
    lo = line.rfind(". ", 0, start)
    lo = 0 if lo < 0 else lo + 2
    hi = line.find(". ", end)
    return bool(pattern.search(line[lo:hi if hi >= 0 else len(line)]))


# PKG-3 is scoped to the manuscript PROSE surfaces (the main text, the cover
# letter, a response letter) -- the documents a journal editor follows as prose
# pointers to the authors' own material. A supplementary METHODS appendix that
# inventories a public pipeline's own file layout ("(7) Per-cell evaluation is
# performed by \code{scripts/evaluate_caller_vs_ginkgo.py}") is a description of
# a repository the submission's availability statement names, not a promise to
# ship those files; reporting them turned one benchmark supplement into 11
# advisory rows and diluted the two real pointers the operator found. The
# evidence pack still shows reviewers every PKG-2/PKG-3 row, so the appendix
# names remain reviewable in prose.
PKG3_PROSE_NAME_RE = re.compile(
    r"(?i)(?:main[-_ ]?text|manuscript|cover[-_ ]?letter|response|reply|letter)")


# ---- WHAT THE OPERATOR DECLARES AS SUBMITTED (2026-10-15) -------------------
# A package may carry the operator's own README (`README*.md`, never submitted
# itself) stating the rule for THIS package: "Only files whose names match the
# following Bash extglob pattern will be submitted to the venue/journal:
# `cnb-*-[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f].@(docx|pdf)`"
# plus "Submitted files must not refer to any non-submitted files."
#
# The pipeline's own model of "the submission" is broader (the corpus minus the
# evidence areas, `code/` and the author's READMEs), so without reading that
# declaration the scans called a `.tex` source, a `.bib` or
# `supplementary_source_files/…` "carried" while the journal never receives
# them -- a dangling pointer the operator explicitly forbids would pass as
# resolvable, and the non-submitted `.tex` sources were scanned as if they were
# submission documents (their own build notes produced rows nobody needed).
#
# The declaration is honoured ONLY when it is plausible (see
# `declared_submission_set`): at least one matching file must exist and at least
# one of them must be a manuscript document. A declaration that matches nothing
# is IGNORED with a reason, never silently applied -- a mis-parsed glob must not
# turn every scan into "clean".
SUBMISSION_DECLARATION_HINT_RE = re.compile(
    r"(?i)(?:will be submitted|are submitted|is submitted|submitted to the\s+"
    r"(?:venue|journal))")


def _extglob_to_regex(pat: str):
    """A bash extglob (`*`, `?`, `[a-f]`, `@(docx|pdf)`) as a regex, or None.

    `*` never crosses a `/` (the patterns name files, and a directory-crossing
    wildcard would silently widen the submitted set). Each `@(...)` alternative
    is translated by the SAME rules, recursively: `re.escape`-ing it turned the
    wildcard in `@(ms-*.docx|ms-*.pdf)` into a literal star, so a legal bash
    declaration matched no file and was discarded (F90).
    """
    def _translate(text: str) -> str:
        out, i, n = [], 0, len(text)
        while i < n:
            c = text[i]
            if c == "*" and text.startswith("**", i):
                # `**` is the documented directory-crossing form (`raw-data/**/
                # ACT*hap*`); a single `*` never crosses `/` (F036).
                if text.startswith("**/", i):
                    out.append("(?:.*/)?")     # zero or more directories
                    i += 2                     # the loop's i += 1 eats the '/'
                else:
                    out.append(".*")
                    i += 1                     # the loop's i += 1 eats the 2nd '*'
            elif c == "*":
                out.append("[^/]*")
            elif c == "?":
                out.append("[^/]")
            elif text.startswith("@(", i):
                # Find the group's OWN closing paren with a depth counter: the
                # first `)` belongs to an inner `@(...)`, so `@(a@(b|c)|d)` was
                # cut at the inner close and discarded (F77-20261126). The
                # alternatives are split at depth 0 for the same reason.
                depth, j = 0, i
                while j < n:
                    if text.startswith("@(", j):
                        depth += 1
                        j += 2
                        continue
                    if text[j] == ")" and depth:
                        depth -= 1
                        if depth == 0:
                            break
                    j += 1
                if j >= n:
                    raise ValueError("unterminated extglob")
                body = text[i + 2:j]
                alts, start, k, inner = [], 0, 0, 0
                while k < len(body):
                    if body.startswith("@(", k):
                        inner += 1
                        k += 2
                        continue
                    if body[k] == ")" and inner:
                        inner -= 1
                    elif body[k] == "|" and not inner:
                        alts.append(body[start:k])
                        start = k + 1
                    k += 1
                alts.append(body[start:])
                alts = [a for a in alts if a]
                if not alts:
                    raise ValueError("empty extglob")
                out.append("(?:" + "|".join(_translate(a) for a in alts) + ")")
                i = j
            elif c == "[":
                j = text.index("]", i)
                cls = text[i:j + 1]
                if not re.fullmatch(r"\[[^\]\\]{1,40}\]", cls):
                    raise ValueError("malformed class")
                if cls[1] in ("!", "^"):
                    body = cls[2:-1]
                    if not body:
                        raise ValueError("empty negated class")
                    out.append("[^" + body + "]")
                else:
                    out.append(cls)
                i = j
            else:
                out.append(re.escape(c))
            i += 1
        return "".join(out)
    try:
        # A class the shape test accepts can still be invalid regex (`[z-a]`):
        # the compile must be inside the guard, or declaring it crashed every
        # scan that reads the submission declaration.
        return re.compile("^" + _translate(str(pat or "")) + "$")
    except (ValueError, IndexError, re.error):
        return None


_PLACEHOLDER_GLOB_CACHE = {}
def _placeholder_glob_regex(pat: str):
    """Compiled path-aware glob for a declared placeholder, or None."""
    key = str(pat)
    if key not in _PLACEHOLDER_GLOB_CACHE:
        _PLACEHOLDER_GLOB_CACHE[key] = _extglob_to_regex(key)
    return _PLACEHOLDER_GLOB_CACHE[key]


MANUSCRIPT_DOC_EXTS = (".docx", ".doc", ".pdf", ".tex", ".ltx", ".md", ".txt")
# Formats that carry a rendered/typeset manuscript on their own. A `.md`/`.txt`
# can also name a log, a scratch report or a stray note, so a weak-format match
# is only manuscript evidence when no strong-format candidate exists and the
# path is not a non-document bucket (`logs/`, `tmp/`, ...).
_STRONG_MANUSCRIPT_DOC_EXTS = (".docx", ".doc", ".pdf", ".tex", ".ltx")
_NON_DOCUMENT_DIR_RE = re.compile(
    r"(?i)(?:^|/)(?:logs?|log[-_]?files?|tmp|temp|scratch|build|dist|out|output|"
    r"work|__pycache__|\.git)(?:/|$)")
# A PDF/PNG-style display item is not the manuscript even though
# `docx_document_role` calls an unrecognised name `main`: `Only Figure*.pdf will
# be submitted` must not be honoured as manuscript evidence (F144).
_DECLARED_FIGURE_NAME_RE = re.compile(
    r"(?i)(?:^|[^a-z0-9])(?:supp(?:lementary)?[ _-]?)?"
    r"(?:fig(?:ure)?\.?[ _-]?)[S]?\d")


# ---- duplicate submission roles (2026-10-17) --------------------------------
# The NeoHeteroclitic `neohet-to17` package carried BOTH the revised family
# `neohetero-18-2-mainText-9915d6e.docx` / `...supplementaryMaterial-9915d6e.docx`
# and the old pre-revision family
# `neohetero-18-2-mainText-FrontiersTemplate-zotero-bbb4e84.docx` /
# `...supplementaryMaterial-FrontiersTemplate-zotero-bbb4e84.docx`. Both
# families matched the package README's submitted-set glob, so the journal would
# receive two different main texts and two different supplementary documents.
# The revision-token check catches the two-token form at stage time; this
# publication-side check also covers legacy names and names whose token alone
# does not reveal the role.
DUP_ROLE_DOC_EXTS = (".doc", ".docx", ".pdf", ".tex", ".ltx", ".md", ".txt")
# The current revision token is `-0x` + 12 lowercase hex digits; a plain
# trailing number or an old seven-character hex ending is document text now.
DUP_ROLE_VERSION_RE = re.compile(
    r"(?:-0x[0-9a-f]{12}|[-_][vV]\d+)$")
DUP_ROLE_PROVENANCE_SUFFIX_RE = DOC_PROVENANCE_SUFFIX_RE


def _duplicate_role_key(name: str) -> str:
    """A document role key with only package/copy provenance removed.

    A one-letter suffix is a real document label (`panel-a`, `panel-b`), and
    words such as `revised`, `original` and `final` can name two documents a
    package must ship together. Removing them invented duplicate roles.
    """
    stem = Path(str(name)).stem.lower()
    # Both substitutions are anchored at the END, so a two-token name
    # (`mainText-abc1234-v2`, `mainText-9915d6e-FrontiersTemplate-zotero`) only
    # loses one token per pass. Iterate to a fixed point, in either order.
    prev = None
    while prev != stem:
        prev = stem
        stem = DUP_ROLE_VERSION_RE.sub("", stem)
        stem = DUP_ROLE_PROVENANCE_SUFFIX_RE.sub("", stem)
    return re.sub(r"[-_.]+", "-", stem).strip("-")


def duplicate_submission_role_rows(root: Path, limit: int = 20) -> list:
    """PKG-26: one submitted document role carried by more than one file.

    The check is scoped to the package's own submitted set (or the pipeline's
    standing model when no declaration is honoured), so a source PDF beside a
    DOCX, a figure asset, a non-submitted README or a bookkeeping file is not a
    row. Same-extension files whose role keys collide are a real packaging
    defect: the reader cannot tell which is the current document, and a journal
    upload carries both.
    """
    root = Path(root)
    rows = []
    if not root.is_dir():
        return rows
    _decl, is_submitted = declared_submission_filter(root)
    groups = {}
    for p in sorted(_iter_tree_files(root, follow_dir_links=True)):
        if not p.is_file():
            continue
        try:
            rel = p.relative_to(root).as_posix()
        except ValueError:
            continue
        if not is_submitted(rel):
            continue
        if excluded_corpus_component(rel.lower(), CORPUS_EXCLUDE_TOP):
            # `work/` is documented process scratch: it is never submitted and
            # must not be reported as a duplicate of a submitted document.
            continue
        if is_evidence_rel(rel) or is_code_rel(rel):
            continue
        if p.suffix.lower() not in DUP_ROLE_DOC_EXTS:
            continue
        if is_bookkeeping_name(p.name) or _is_aux_doc(p.name) \
                or is_non_submitted_readme_name(p.name):
            continue
        key = _duplicate_role_key(p.name)
        if not key:
            continue
        # Group by ROLE and extension across the WHOLE submitted set: the old
        # key included the parent directory, so a stale copy of one role in
        # another directory was never compared (F085). Different extensions
        # stay separate on purpose -- a PDF render beside its editable source is
        # a normal pair, not a duplicate role.
        groups.setdefault((key, p.suffix.lower()), []).append(rel)
    for (key, ext), files in sorted(groups.items()):
        if len(files) < 2:
            continue
        parents = sorted({Path(f).parent.as_posix() for f in files})
        where = (f"in {parents[0]!r}" if len(parents) == 1
                 else "across " + ", ".join(repr(p) for p in parents))
        rows.append({
            "rule": "PKG-26", "severity": "high", "fix": "manual",
            "file": files[0], "reference": ", ".join(files[1:]),
            "detail": (f"the submitted set carries {len(files)} {ext} files for one "
                       f"document role ({key!r}) {where}: {', '.join(files)}. One is a stale "
                       f"pre-revision/source copy; the reader cannot tell which is current, "
                       f"and a journal upload carries both. Keep the current version and "
                       f"remove or rename the stale copy out of the submitted set.")})
        if len(rows) >= limit:
            break
    return rows


# ---- Placeholder FILES (2026-10-17) ----------------------------------------
# A corpus can carry a file that stands in for data it does not contain: the
# operator's 2026-10-17 note names the example, "the haplotypes in Chisel ACT are
# actually the HG008 haplotypes (placeholders)". Such a file is not evidence, and
# a role that read it as a producer would "verify" a claim against another
# sample's data. The rule is therefore: PLACEHOLDER FILES ARE IGNORED.
#
# Two independent ways to know a file is a placeholder, because neither alone
# can see every case:
#   * DECLARED -- the operator names it (`--placeholder-file GLOB` at setup /
#     `set-placeholder-file`, or a line in the package's own README:
#     "Placeholder files: `raw-data/...`"). A declaration is authoritative.
#   * DETECTED -- two files inside the evidence areas have IDENTICAL BYTES under
#     different sample/dataset names, and at least one of them is the kind of
#     input that is copied between samples (a haplotype, phasing, variant, SNP,
#     VCF or BAM file, or a name carrying placeholder/dummy/stub). One of the two
#     labels does not describe the content, so neither may be used as proof.
#
# Ignored means: the file is listed in the evidence pack under
# "Placeholder files -- ignored", it is never a producer or source for a claim,
# and a finding whose only evidence is one is not a finding. It is NOT deleted
# and NOT hidden: the row says which file it duplicates, so the author can
# rename, remove or confirm it.
PLACEHOLDER_NAME_RE = re.compile(
    r"(?i)(?:^|[^a-z])(?:placeholder|dummy|stub|fake|toy)(?:[^a-z]|$)")
PLACEHOLDER_INPUT_RE = re.compile(
    r"(?i)(?:^|[^a-z])(?:hap|haps|haplotype|phased|phasing|phase|variant|variants|"
    r"snp|snps|allele|alleles|vcf|bam|fasta|fa)(?:[^a-z]|$)")
PLACEHOLDER_DECL_LINE_RE = re.compile(
    r"(?im)^[ \t]*(?:placeholder[ \t]+files?|placeholders?)[ \t]*[:=][ \t]*(.+)$")
PLACEHOLDER_BULLET_RE = re.compile(r"(?im)^[ \t]*(?:[-*+]|\d+\.)[ \t]+(.+)$")
BACKTICK_TOKEN_RE = re.compile(r"`([^`\n]{2,300})`")
PLACEHOLDER_MAX_HASH_BYTES = 20 * 1024 * 1024
# Decompressed-media budgets for the PKG-10 embedded-figure digest: a 65 KB
# DOCX can carry a highly compressible multi-gigabyte media blob, so each part
# and the whole document are capped (F234).
MEDIA_PART_MAX_BYTES = 32 * 1024 * 1024
MEDIA_TOTAL_MAX_BYTES = 128 * 1024 * 1024


def _placeholder_globs_from_ctx(ctx=None) -> list:
    """The `placeholder_files` config key (the operator's explicit declarations)."""
    raw = ((getattr(ctx, "cfg", None) if ctx is not None else None) or {}).get(
        "placeholder_files") or []
    if isinstance(raw, str):
        raw = [raw]
    return [str(x).strip() for x in raw if str(x).strip()]


def _strip_declared_token(tok: str) -> str:
    """One declared placeholder path without a balanced quote pair.

    The README may write the declaration as ``"data/x.tsv"`` or ``'x.tsv'`` as
    well as with backticks; the old fallback kept the quote characters, so
    fnmatch never matched the real path (F092).
    """
    tok = str(tok or "").strip()
    if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in "\"'":
        tok = tok[1:-1].strip()
    return tok


def declared_placeholder_paths(root: Path, extra=()) -> dict:
    """The placeholders a package DECLARES: {patterns, files, readme, reasons}.

    Sources, in order: the `placeholder_files` config key (the
    `--placeholder-file` / `set-placeholder-file` spelling), a README line
    "Placeholder files: ...", and a README bullet that names a backticked path
    together with the word placeholder. Glob patterns (`*`, `?`, `[...]`) are
    matched against the package-relative path and the bare file name.
    """
    root = Path(root)
    out = {"patterns": [], "files": [], "readme": None, "reasons": {}}
    patterns = list(extra or ())
    if not root.is_dir():
        return out
    try:
        candidates = sorted(p for p in root.iterdir()
                            if p.is_file() and is_non_submitted_readme_name(p.name)
                            and not is_author_to_complete_readme_name(p.name))
    except OSError:
        candidates = []
    for p in candidates:
        if not _declaration_readme_from_author(root, p):
            # The package README is agent-writable. A placeholder declaration
            # is honoured only from the AUTHOR's copy, exactly as the
            # submission declaration is (F230).
            continue
        text = read_text_bounded(p)
        if text is None:
            continue
        found = False
        for m in PLACEHOLDER_DECL_LINE_RE.finditer(text):
            toks = BACKTICK_TOKEN_RE.findall(m.group(1)) or [
                t.strip() for t in re.split(r"[,;]", m.group(1))]
            for tok in toks:
                tok = _strip_declared_token(tok)
                if tok:
                    patterns.append(tok)
                    found = True
        for m in PLACEHOLDER_BULLET_RE.finditer(text):
            line = m.group(1)
            if not re.search(r"(?i)\bplaceholders?\b", line):
                continue
            for tok in BACKTICK_TOKEN_RE.findall(line):
                if "/" in tok or "." in tok.rsplit("/", 1)[-1]:
                    patterns.append(tok)
                    found = True
        if found and out["readme"] is None:
            out["readme"] = p.relative_to(root).as_posix()
    seen, uniq = set(), []
    for pat in patterns:
        key = str(pat).strip()
        if key and key not in seen:
            seen.add(key)
            uniq.append(key)
    out["patterns"] = uniq
    # The canonical `raw-data/` (and feedback) area is a SYMLINK in the normal
    # sandbox layout: without following it the declared placeholder globs are
    # invisible and every role is told there are none (F086).
    for p in sorted(_iter_tree_files(root, follow_dir_links=True)):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        base = Path(rel).name
        for pat in uniq:
            # Path-aware: `fnmatch`'s `*` crosses `/`, so `raw-data/*.tsv`
            # wrongly marked `raw-data/sub/real.tsv` a placeholder (F036).
            _rx = _placeholder_glob_regex(pat)
            if _rx is not None:
                matched = bool(_rx.match(rel) or _rx.match(base))
            else:
                # An unparseable pattern is matched only against the bare name
                # (where `/` cannot appear), preserving the narrow old match
                # instead of silently widening it.
                matched = fnmatch.fnmatchcase(base, pat)
            if matched:
                out["files"].append(rel)
                out["reasons"][rel] = f"declared by the operator (`{pat}`)"
                break
    return out


def _placeholder_subject_tokens(rel: str) -> set:
    """Name tokens that distinguish one sample/dataset file from another."""
    stem = str(rel).replace("\\", "/").rsplit("/", 1)[-1].lower()
    tokens = set(re.split(r"[^a-z0-9]+", stem))
    tokens.discard("")
    stop = {
        "tsv", "csv", "txt", "json", "gz", "tex", "pdf", "png", "jpg", "jpeg", "md",
        "data", "table", "tables", "source", "sources", "summary", "full", "brief",
        "all", "positions", "position", "pos", "from", "per", "and", "the", "of",
        "step", "result", "results", "stats", "out", "output", "input", "raw",
    }
    return {t for t in tokens if t not in stop and len(t) > 1}


def detect_placeholder_copies(root: Path, area_names=None,
                              max_bytes: int = PLACEHOLDER_MAX_HASH_BYTES) -> list:
    """Evidence-area files with identical bytes under different sample labels.

    See the block above: a duplicate under a DIFFERENT subject token, where at
    least one side is a haplotype/variant-style input or carries a
    placeholder/dummy name, is a placeholder copy -- one of the two labels does
    not describe the content. Only the evidence areas are walked (the submitted
    documents' own duplicate media are normal), and only files below `max_bytes`
    are hashed.
    """
    root = Path(root)
    names = {str(a).strip().lower() for a in (area_names or ()) if str(a).strip()}
    if not names or not root.is_dir():
        return []
    groups = {}
    # Size first: a byte-identical copy has the same size, so only files whose
    # size collides with another file's are worth hashing. A corpus with a few
    # hundred distinct evidence files pays almost no hashing cost.
    by_size = {}
    # Follow the canonical evidence-area symlink: identical-byte placeholder
    # copies under raw-data/ are otherwise invisible (F086).
    for p in _iter_tree_files(root, follow_dir_links=True):
        if not p.is_file():
            continue
        try:
            rel = p.relative_to(root).as_posix()
        except ValueError:
            continue
        if rel.split("/", 1)[0].lower() not in names:
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        if not st.st_size or st.st_size > max_bytes:
            continue
        by_size.setdefault(st.st_size, []).append((p, rel))
    for size, entries in by_size.items():
        if len(entries) < 2:
            continue
        for p, rel in entries:
            try:
                digest = hashlib.sha256(p.read_bytes()).hexdigest()
            except OSError:
                continue
            groups.setdefault(digest, []).append(rel)
    rows = []
    for digest, paths in sorted(groups.items()):
        if len(paths) < 2:
            continue
        paths = sorted(paths)
        tokens = {rel: _placeholder_subject_tokens(rel) for rel in paths}
        interesting = any(PLACEHOLDER_INPUT_RE.search(rel) or PLACEHOLDER_NAME_RE.search(rel)
                          for rel in paths)
        if not interesting:
            continue
        canonical = paths[0]
        for rel in paths[1:]:
            if tokens[rel] == tokens[canonical]:
                # Same subject tokens, just another spelling of the same name
                # (`_from-table1` vs `-from-table1`): an alias, not a placeholder.
                continue
            rows.append({
                "file": rel, "duplicates": canonical, "digest": digest,
                "sample_tokens": sorted(tokens[rel]),
                "duplicate_sample_tokens": sorted(tokens[canonical]),
                "reason": ("identical bytes under a different sample/dataset name; one of "
                           "the two labels does not describe the content"),
            })
    return rows


def placeholder_files_report(root: Path, extra_globs=(), area_names=None) -> dict:
    """{declared, detected_copies, ignored, reasons} -- one report per package."""
    decl = declared_placeholder_paths(root, extra=extra_globs)
    detected = detect_placeholder_copies(
        root, area_names if area_names is not None else submission_not_carried_areas_plain())
    declared = set(decl["files"])
    ignored_for_row = {}
    for r in detected:
        pair = [r["file"], r["duplicates"]]
        # A declaration identifies the placeholder side. Without one, neither
        # label can be trusted as the real data: ignoring the alphabetically
        # later path silently kept the placeholder and discarded the original.
        if r["file"] in declared and r["duplicates"] not in declared:
            row_ignored = [r["file"]]
        elif r["duplicates"] in declared and r["file"] not in declared:
            row_ignored = [r["duplicates"]]
        else:
            marked = [rel for rel in pair if PLACEHOLDER_NAME_RE.search(rel)]
            row_ignored = marked if len(marked) == 1 else pair
        r["ignored"] = r["file"] in row_ignored
        r["ignored_files"] = sorted(set(row_ignored))
        ignored_for_row[r["file"]] = row_ignored
    ignored = sorted(declared | {
        rel for row_ignored in ignored_for_row.values() for rel in row_ignored})
    reasons = dict(decl["reasons"])
    for r in detected:
        for rel in r["ignored_files"]:
            other = r["duplicates"] if rel == r["file"] else r["file"]
            if len(r["ignored_files"]) == len(pair):
                outcome = ("both copies are unavailable as evidence until a declaration "
                           "identifies which side is real")
            elif rel in declared:
                outcome = "the operator declared this side to be the placeholder"
            else:
                outcome = "this name identifies it as the placeholder side"
            reasons.setdefault(
                rel,
                f"placeholder copy: {r['reason']} (it duplicates {other}); "
                f"{outcome}",
            )
        kept = [rel for rel in (r["file"], r["duplicates"])
                if rel not in r["ignored_files"]]
        for rel in kept:
            reasons.setdefault(
                rel, f"real-data partner of the placeholder {r['ignored_files'][0]}")
    return {"declared_patterns": decl["patterns"], "declared": decl["files"],
            "readme": decl["readme"], "detected_copies": detected,
            "ignored": ignored, "reasons": reasons}


def _pkg3_prose_document(rel: str) -> bool:
    """True when `rel` is a manuscript prose surface PKG-3 reports (see above)."""
    name = str(rel or "")
    base = name.rsplit("/", 1)[-1]
    if not name.lower().endswith((".docx", ".tex", ".ltx", ".pdf",
                                   ".md", ".markdown", ".txt")):
        return False
    role = docx_document_role(base)
    if role in ("main", "cover"):
        return True
    return bool(PKG3_PROSE_NAME_RE.search(base))


# ---- PKG-10: what an evidence area's files may be referenced for (2026-10-17) ---
# The operator's rule for these packages, verbatim:
#
#   "All files in `raw-data` and other such directories (other than figures,
#    tables, and files that are inputted (including nested inputted or
#    recursively inputted) to .tex files in the parent directory of `raw-data`)
#    cannot be referenced by the main manuscript."
#
# and the same package's own README states the positive half: "Files that are
# inputted (recursive nested input included) to .tex files in the parent
# directory of `raw-data` are treated as if they are in the parent."
#
# So a submitted document that sends the reader to a file inside a non-carried
# area is a defect UNLESS that file is one of:
#   * a parent-directory file (the .tex sources beside the area -- what they
#     compile into IS what the reader receives, e.g. the supplementary PDF);
#   * a file a .tex file in that parent directory INPUTS, directly or through
#     nested inputs: `\input`/`\include`/`\includegraphics`/`\includepdf`/
#     `\addbibresource`/`\bibliography`/`\pgfplotstableread`/`\lstinputlisting`/
#     `\subfile`/`\import` -- the recursive "treated as in the parent" closure,
#     which is what makes a supplementary table's own source file referenceable;
#   * a FIGURE or TABLE whose content the submission itself carries: a figure
#     file whose bytes are embedded in a submitted document (the CopyNumBench
#     main text displays `raw-data/Fig3_ploidy_balloons.png` byte for byte), or
#     a display table the parent .tex typesets (the closure above).
#
# The finding travels two ways, and they must agree: the REPORT row names the
# reference, and the submission-surface repair MECHANICALLY removes the
# reference from an editable document (AGENTS rule 9: nothing that ships may
# point at what does not ship). A reference the operator's rule treats as
# carried is exempt from both. The old comment claimed the row was report-only,
# contradicting the strip that actually runs (F166).
TEX_INPUT_COMMANDS = (
    "input", "include", "includegraphics", "includepdf", "addbibresource",
    "bibliography", "pgfplotstableread", "pgfplotstabletypeset", "lstinputlisting",
    "subfile", "subfileinclude",
)
# `\import{dir}{file}` and `\subimport{dir}{file}` carry TWO arguments and the
# path is their JOIN. `\inputminted{lang}{file}` and `\DTLloaddb{name}{file}`
# also carry two, but only the SECOND is a path (the first is a language or a
# database name), so they are read separately.
TEX_TWO_ARG_COMMANDS = ("import", "subimport", "includefrom", "inputfrom")
TEX_SECOND_ARG_COMMANDS = ("inputminted", "DTLloaddb", "DTLloadrawdb")
TEX_INPUT_MAX_DEPTH = 6


def _tex_strip_comments(text: str) -> str:
    """LaTeX source without its comments (a commented-out \\input is not an input).

    Delegates to the parity-aware `strip_tex_comment` (p04): ``\\\\%`` is a
    line break followed by a comment, while ``\\%`` is a literal percent. The
    old one-backslash test kept a commented-out ``\\input`` live.
    """
    return strip_tex_comment(str(text or ""))


def tex_input_targets(text: str) -> list:
    """Every path a LaTeX source reads, as written (see TEX_INPUT_COMMANDS)."""
    body = _tex_strip_comments(text)
    targets = []
    # A legal one-argument path may wrap the path in \detokenize{...}
    # (`\pgfplotstableread{\detokenize{raw-data/x.tsv}}`): the plain
    # `[^{}]*` group cannot match a nested brace, so the input was invisible
    # and PKG-2 reported/stripped a file the package carries (2026-12-09).
    one = re.compile(r"\\(" + "|".join(re.escape(c) for c in TEX_INPUT_COMMANDS)
                     + r")\*?\s*(?:\[[^\]]*\])?\s*"
                     r"\{(\\detokenize\s*\{[^{}]*\}\s*|[^{}]*)\}", re.I)
    for m in one.finditer(body):
        raw = m.group(2).strip()
        if m.group(1).lower() == "bibliography":
            for part in raw.split(","):
                if part.strip():
                    targets.append(part.strip())
        elif raw:
            targets.append(raw)
    two = re.compile(r"\\(" + "|".join(re.escape(c) for c in TEX_TWO_ARG_COMMANDS)
                     + r")\*?\s*\{([^{}]*)\}\s*\{([^{}]*)\}", re.I)
    for m in two.finditer(body):
        joined = (m.group(2).strip().rstrip("/") + "/" + m.group(3).strip()).lstrip("/")
        if m.group(3).strip():
            targets.append(joined)
    second = re.compile(r"\\(" + "|".join(re.escape(c) for c in TEX_SECOND_ARG_COMMANDS)
                        + r")\*?\s*\{[^{}]*\}\s*\{([^{}]*)\}", re.I)
    for m in second.finditer(body):
        if m.group(2).strip():
            targets.append(m.group(2).strip())
    return targets


def _tex_target_candidates(target: str) -> list:
    """A written target's plausible file names (LaTeX omits extensions)."""
    # Unwrap \detokenize{...} BEFORE the backslash-to-"/" replacement: after
    # the replacement the `\detokenize` token is `/detokenize` and the unwrap
    # was dead code, so a wrapped input never resolved (2026-12-09).
    t = str(target or "").strip()
    for _ in range(3):
        _unwrapped = re.sub(r"\\detokenize\s*\{([^{}]*)\}", r"\1", t)
        if _unwrapped == t:
            break
        t = _unwrapped
    # Escaped underscores first (`supp\_figs/x.pdf`), THEN the path separator:
    # the reverse order would turn `\_` into `/_` and lose the file.
    t = t.replace("\\_", "_").replace("\\", "/").strip("{} ")
    if not t or t.startswith("/") or re.match(r"^[A-Za-z]:", t):
        return []
    out = [t]
    if not Path(t).suffix:
        for ext in (".tex", ".pdf", ".png", ".jpg", ".tsv", ".csv", ".bib", ".ltx"):
            out.append(t + ext)
    if t.endswith(".tex"):
        out.append(t[:-4])
    return out


def tex_input_closure(root: Path, area_names, depths: int = TEX_INPUT_MAX_DEPTH) -> tuple:
    """(closure, sources) -- the files the parent-directory .tex files pull in.

    The closure is the operator's "treated as if they are in the parent" set: the
    files directly inside the area's parent directory (whichever directory of the
    package carries an area with that name), plus every file the .tex files THERE
    input, transitively. Paths are package-relative, `/`-separated and lowercased
    (a bare basename is added too, so a reference written as a bare name still
    matches); the second element lists the .tex sources the closure was built
    from, so a row can say WHY a file counts as carried.
    """
    root = Path(root)
    names = {str(a).strip().lower() for a in (area_names or ()) if str(a).strip()}
    closure, sources, dirs = set(), [], set()
    if not names:
        return closure, sources
    for p in root.rglob("*"):
        try:
            if p.is_symlink():
                continue                # a linked area is not package content (F69)
            if p.is_dir() and p.name.lower() in names:
                dirs.add(p.parent)
        except OSError:
            continue
    for d in sorted(dirs):
        for tex in sorted(d.glob("*.tex")):
            # A symlinked source read outside prose; there is no size cap either
            # (F69). Keep only regular files whose resolved path stays inside
            # the package root.
            if tex.is_symlink() or not tex.is_file():
                continue
            try:
                tex.resolve().relative_to(root.resolve())
            except (OSError, ValueError):
                continue
            sources.append(tex.relative_to(root).as_posix())
            # The parent directory's .tex SOURCES are the things whose inputs are
            # "treated as if they are in the parent"; an arbitrary sibling (a
            # README, a stray archive) is NOT carried just because it sits there
            # (the PKG-2 scan already treats a README as never-submitted).
            try:
                closure.add(tex.relative_to(root).as_posix().lower())
            except ValueError:
                continue
    seen_tex, pending, depth = set(), [Path(root) / s for s in sources], 0
    while pending and depth < depths:
        nxt = []
        for tex in pending:
            key = str(tex)
            if key in seen_tex:
                continue
            seen_tex.add(key)
            if tex.is_symlink():
                continue
            text = read_text_bounded(tex)
            if text is None:
                continue
            for target in tex_input_targets(text):
                for cand in _tex_target_candidates(target):
                    cand_path = (tex.parent / cand)
                    try:
                        resolved = cand_path.resolve()
                        rel = resolved.relative_to(root.resolve()).as_posix()
                    except (OSError, ValueError):
                        continue
                    if not resolved.is_file():
                        continue
                    closure.add(rel.lower())
                    closure.add(Path(rel).name.lower())
                    if resolved.suffix.lower() == ".tex":
                        nxt.append(resolved)
        pending = nxt
        depth += 1
    return closure, sources


class _MediaDigestMap(dict):
    """{sha256: [parts]} plus `.truncated` (parts over the hashing cap)."""

    def __init__(self):
        super().__init__()
        self.truncated = []


def embedded_media_digests(root: Path, rel_files) -> dict:
    """{sha256 hex: [<rel file>::<part>, ...]} for submitted OOXML media parts.

    A figure whose bytes appear inside a submitted document IS part of the
    submission (the reader sees it as the figure), whatever the file it came from
    is called, so a reference to that very file is not a dangling pointer. The
    CopyNumBench case: `raw-data/Fig3_ploidy_balloons.png` is byte-identical to
    `word/media/image3.png` of the submitted main text.
    """
    out = _MediaDigestMap()
    for rel in rel_files or ():
        p = Path(root) / rel
        if p.suffix.lower() not in (".docx", ".docm", ".dotx", ".pptx", ".xlsx"):
            continue
        total = 0
        try:
            with zipfile.ZipFile(p) as z:
                for name in z.namelist():
                    if name.endswith("/") or not name.startswith(
                            ("word/media/", "ppt/media/", "xl/media/")):
                        continue
                    try:
                        size = int(z.getinfo(name).file_size)
                    except KeyError:
                        continue
                    # A small archive can inflate to gigabytes of media: cap the
                    # per-part and total decompressed bytes and hash in chunks
                    # instead of z.read() (F234).
                    if size > MEDIA_PART_MAX_BYTES \
                            or total + size > MEDIA_TOTAL_MAX_BYTES:
                        out.truncated.append(f"{rel}::{name}")
                        continue
                    h = hashlib.sha256()
                    try:
                        with z.open(name) as fh:
                            while True:
                                chunk = fh.read(1 << 20)
                                if not chunk:
                                    break
                                h.update(chunk)
                    except (OSError, RuntimeError, zipfile.BadZipFile,
                            NotImplementedError, zlib.error, EOFError):
                        out.truncated.append(f"{rel}::{name}")
                        continue
                    out.setdefault(h.hexdigest(), []).append(f"{rel}::{name}")
                    total += size
        except (OSError, zipfile.BadZipFile, RuntimeError, zlib.error, EOFError):
            continue
    return out


def area_reference_exceptions(root: Path, areas, submitted_files,
                             extra_roots=None) -> dict:
    """The PKG-10 exception set for one package (see the block above).

    `extra_roots` are additional trees the same package is derived from (the
    stage's `base/` copy). A stage output can be missing the read-only areas the
    base still carries -- the revise prompt copies editable documents only and
    `backfill_missing_files` restores the areas afterwards -- so the closure must
    also be computed from that base, or the "a parent .tex inputs this file"
    exemption is empty and a sentence the completed package carries is deleted
    for good (F038).
    """
    closure, tex_sources = tex_input_closure(root, areas)
    for extra in (extra_roots or ()):
        try:
            _closure, _sources = tex_input_closure(Path(extra), areas)
        except (OSError, ValueError):
            continue
        closure |= _closure
        tex_sources.extend(s for s in _sources if s not in tex_sources)
    media = embedded_media_digests(root, submitted_files)
    return {"closure": closure, "tex_sources": tex_sources, "media": media,
            "media_truncated": list(getattr(media, "truncated", []))}


def pkg10_reference_exempt(root: Path, target: str, exc: dict,
                           absent_areas=()) -> tuple:
    """(exempt?, reason) for a written reference that resolves inside an area.

    `absent_areas` names what the SHIPPED tree does not carry: a tex target inside
    one is NOT exempt (rule 9 -- the closure proves the corpus can reach it, never
    that the submission can).
    """
    cands = [k for k in _tex_target_candidates(target) if k]
    _absent = {str(a).strip("/\\").lower() for a in (absent_areas or ()) if str(a).strip()}
    if any(k.lower() in (exc or {}).get("closure", ()) for k in cands):
        _head = str(target or "").replace("\\", "/").strip("/").split("/", 1)[0].lower()
        if _head and _head in _absent:
            return False, (f"a .tex file inputs it, but '{_head}' is not part of what "
                           f"ships: the reader cannot resolve the target")
        return True, "a .tex file in the area's parent directory inputs it"
    _trunc = (exc or {}).get("media_truncated") or []
    if _trunc:
        _base = Path(str(target or "").replace("\\", "/")).name.lower()
        if any(str(t).rsplit("::", 1)[-1].rsplit("/", 1)[-1].lower() == _base
               for t in _trunc):
            # The embedded part was over the hashing cap, so the digest cannot
            # prove the display item is carried. Keep the reference (never
            # delete it): a large embedded figure is still visible to the reader
            # (F185).
            return True, ("its embedded media could not be fully hashed; the "
                          "reference is kept rather than deleted")
    for cand in cands:
        p = Path(root) / cand.replace("\\", "/")
        try:
            # A written `..` must not reach outside the package: resolve the
            # candidate and require containment before reading/hashing it (F232).
            p.resolve().relative_to(Path(root).resolve())
            if not p.is_file():
                continue
            digest = _cached_sha256(p)
        except (OSError, ValueError):
            continue
        where = ((exc or {}).get("media") or {}).get(digest)
        if where:
            return True, (f"its bytes are embedded in the submitted document "
                          f"{where[0].split('::')[0]} (the reader sees this display item)")
    return False, ""


_FILE_DIGEST_CACHE = {}


def _cached_sha256(p: Path) -> str:
    """sha256 of a file, cached by (path, mtime_ns, size) -- one scan reads each
    referenced figure/table once even when several sentences name it."""
    try:
        st = p.stat()
    except OSError:
        raise
    # A referenced figure is agent-writable package content: hash it in bounded
    # chunks, and refuse one over the per-part media budget (the same 32 MiB cap
    # `embedded_media_digests` applies) instead of loading a multi-gigabyte
    # payload into memory (F47). The caller treats ValueError as "cannot prove
    # the file is embedded" and keeps the reference.
    if st.st_size > MEDIA_PART_MAX_BYTES:
        raise ValueError(f"{p} is over the {MEDIA_PART_MAX_BYTES // (1024 * 1024)} "
                         f"MiB per-file digest budget")
    key = (str(p), st.st_mtime_ns, st.st_size)
    hit = _FILE_DIGEST_CACHE.get(key)
    if hit is not None:
        return hit
    h = hashlib.sha256()
    remaining = MEDIA_PART_MAX_BYTES + 1
    with p.open("rb") as fh:
        while remaining > 0:
            chunk = fh.read(min(1 << 20, remaining))
            if not chunk:
                break
            h.update(chunk)
            remaining -= len(chunk)
    if remaining <= 0:
        # The file GREW past the budget between stat() and the read: never hash
        # an over-budget payload.
        raise ValueError(f"{p} is over the {MEDIA_PART_MAX_BYTES // (1024 * 1024)} "
                         f"MiB per-file digest budget")
    digest = h.hexdigest()
    if len(_FILE_DIGEST_CACHE) > 512:
        _FILE_DIGEST_CACHE.clear()
    _FILE_DIGEST_CACHE[key] = digest
    return digest


# ---- Three package self-consistency scans added after the 2026-10-17 audit ----
# PKG-11: a table header that differs from its sibling tables' header only by
#   case or one character. The NeoHeteroclitic package lost a whole antigen
#   (Zhou et al., 20 peptides, 2 positives) because one file spelled
#   `MixMHCPred_aff` where the other 26 spelled `MixMHCpred_aff`, and the
#   aggregation script skipped any table lacking all twelve columns WITHOUT
#   naming it -- a one-letter header silently dropped a study and changed a
#   headline ("no PWM-derived value falls below 0.50 on any antigen").
# PKG-12: a statistics table whose own two significance columns disagree under
#   the rule its caption states. The CopyNumBench MCB table prints, for
#   AneuFinder on Hap_1 nonintCN_PCC, p = 0.115 beside a 95% interval of
#   [-0.51, -0.02]; the caption says a small p AND an interval entirely below 0
#   both mean "significantly inferior", so the row says both things at once.
# PKG-14: a cover letter that says the work is not under consideration
#   elsewhere / lists no related manuscript while the package itself carries a
#   dated editorial decision for the same title (the iScience submission of
#   2026-09-29 in the NeoHeteroclitic package).
TABLE_TEXT_EXTS = (".tsv", ".csv", ".tab")
NEAR_MISS_MIN_LEN = 6
NEAR_MISS_RATIO = 0.90
MCB_P_SMALL_RULE_RE = re.compile(
    # A LaTeX caption spells the inequality `\le`/`\leq`, not only `<`/`<=`.
    r"(?i)(?:small\s+\$?p\$?|p\s*(?:<|≤|<=|\\le(?:q)?)\s*(?:0?\.05|alpha)|"
    r"small(?:er)?\s+(?:p|P)\b)")
MCB_CI_RULE_RE = re.compile(
    r"(?i)(?:entirely\s+below\s+0|interval[^.]{0,60}below\s+0|CI[^.]{0,40}below\s+0|"
    r"exclu(?:de|ding|des|sion)[^.]{0,20}\b0)")
PRIOR_SUBMISSION_CLAIM_RE = re.compile(
    r"(?i)(?:related\s+manuscripts?\s*[:：]\s*none|not\s+under\s+consideration\s+elsewhere|"
    r"has\s+not\s+been\s+(?:published|submitted)\s+previously)")
PRIOR_DECISION_ID_RE = re.compile(r"\b([A-Za-z][A-Za-z ]{2,28})-([A-Z])-(\d{2})-(\d{4,8})\b")
PRIOR_TITLE_STOPWORDS = frozenset(
    "editorial decision thank you paper manuscript submission submitted journal article "
    "review reviewers reviewer editor editors comments response revision revised dear "
    "please find attached following".split())


def _title_words(text: str) -> set:
    """Comparable content words for a title-overlap guard (>= 6 letters)."""
    return {w for w in re.findall(r"[a-z]{6,}", str(text or "").lower())
            if w not in PRIOR_TITLE_STOPWORDS}


def _same_work(a: str, b: str, minimum: int = 3) -> bool:
    """True when two texts share enough of a title to be the same work.

    The guard keeps an unrelated decision letter that a co-author left in the
    feedback area from being reported as this cover letter's undisclosed prior
    submission. A short forwarded note cannot establish identity, and two
    generic domain words ("cancer patients") are not a title match.
    """
    wa, wb = _title_words(a), _title_words(b)
    if len(wa) < minimum or len(wb) < minimum:
        return False
    shared = wa & wb
    return len(shared) >= minimum and len(shared) / min(len(wa), len(wb)) >= 0.4


def _read_delimited_table(path: Path, max_bytes: int = 8 * 1024 * 1024,
                          gaps: list = None):
    """(header, rows) of a small .tsv/.csv, or (None, []) when unreadable.

    A caller that passes `gaps` gets a one-line reason for every table it could
    NOT read (over the budget, unreadable, a symlink/FIFO), so a large table is
    recorded as a NAMED coverage gap instead of silently disappearing from the
    consistency scan (F40). The read goes through the shared bounded/no-follow
    reader, never a raw `read_text()`.
    """
    try:
        if path.stat().st_size > max_bytes:
            if gaps is not None:
                gaps.append(f"{Path(path).name}: over the {max_bytes // (1024 * 1024)} MiB "
                            f"table budget")
            return None, []
        text = read_text_bounded(path)
    except OSError:
        if gaps is not None:
            gaps.append(f"{Path(path).name}: unreadable")
        return None, []
    if text is None:
        if gaps is not None:
            gaps.append(f"{Path(path).name}: unreadable (symlink/non-regular file, or over "
                        f"the shared byte budget)")
        return None, []
    sample = text[:4096]
    if path.suffix.lower() in (".tsv", ".tab"):
        delim = "\t"
    else:
        # A .csv may be comma- or semicolon-delimited (many Excel locales).
        # Sniff it; fall back to the old comma-vs-tab guess only when the
        # sample has no consistent delimiter.
        try:
            delim = csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
        except csv.Error:
            delim = ("," if sample.count(",") >= sample.count("\t") else "\t")
    try:
        rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    except csv.Error as e:
        if gaps is not None:
            gaps.append(f"{Path(path).name}: malformed delimited table ({e})")
        return None, []
    if not rows:
        if gaps is not None:
            gaps.append(f"{Path(path).name}: empty delimited table")
        return None, []
    return rows[0], rows[1:]


def _norm_header(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(name or "").lower())


def _one_edit_apart(a: str, b: str) -> bool:
    """True when two normalized names differ by at most one character.

    The documented PKG-11 rule is "case or ONE character"; SequenceMatcher's
    ratio put a one-substitution typo in a 6-9 character name below 0.90, so the
    rule could not see the very defect it documents (F091). Insert/delete and
    substitution are both one edit.
    """
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    short, long = (a, b) if len(a) < len(b) else (b, a)
    i = j = diff = 0
    while i < len(short) and j < len(long):
        if short[i] == long[j]:
            i += 1
            j += 1
            continue
        diff += 1
        if diff > 1:
            return False
        j += 1
    return True


def scan_column_name_near_misses(root: Path, limit: int = 24) -> list:
    """PKG-11: sibling tables whose header names differ only by case/one char."""
    root = Path(root)
    headers = []
    gaps = []
    for p in sorted(_iter_tree_files(root)):
        if not p.is_file() or p.suffix.lower() not in TABLE_TEXT_EXTS:
            continue
        header, body = _read_delimited_table(p, gaps=gaps)
        # A one-row table is still two sibling headers to compare; requiring
        # TWO data rows skipped every one-row table (F32).
        if not header or len(body) < 1:
            continue
        try:
            rel = p.relative_to(root).as_posix()
        except ValueError:
            continue
        headers.append((rel, [str(x).strip() for x in header]))
    # Every distinct spelling in one directory, with the files carrying it. The
    # old key was the NORMALIZED name, so a one-character typo
    # (`concentration`/`concentraton`) landed in a different bucket and was
    # never compared: only case/punctuation variants, whose norms coincide,
    # could ever be reported, although the rule exists for the one-letter
    # `MixMHCpred_aff`/`MixMHCPred_aff` class (F164).
    spellings = {}
    for rel, header in headers:
        parent = Path(rel).parent.as_posix()
        for name in header:
            if len(_norm_header(name)) < NEAR_MISS_MIN_LEN:
                continue
            spellings.setdefault(parent, {}).setdefault(name, set()).add(rel)
    rows = []
    for _parent, by_name in sorted(spellings.items()):
        names = sorted(by_name)
        # Pair each spelling with its nearest other spelling in the SAME
        # directory. Tables in unrelated directories are not a family, and
        # ordinary header capitalization there is not a silent join. Nearness is
        # measured AFTER normalization so a case/punctuation variant (norm ratio
        # 1.0) and a one-character typo both qualify while two unrelated names
        # do not.
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                if a == b:
                    continue
                na, nb = _norm_header(a), _norm_header(b)
                norm_ratio = difflib.SequenceMatcher(None, na, nb).ratio()
                if norm_ratio < NEAR_MISS_RATIO and not _one_edit_apart(na, nb):
                    continue
                if _replicate_label_pair(a, b):
                    # Enumerated replicates (`sample1`/`sample2`) are design,
                    # not a spelling drift in one column.
                    continue
                if by_name[a] == by_name[b]:
                    continue
                fa = sorted(by_name[a])[0]
                fb = sorted(by_name[b])[0]
                rows.append({
                    "rule": "PKG-11", "severity": "medium", "fix": "manual",
                    "file": fa, "line": 1, "reference": a,
                    "detail": (f"these sibling tables spell one column differently: {a!r} in "
                               f"{fa} but {b!r} in {fb}. A consumer that requires the exact "
                               f"header name therefore drops one of them silently (the "
                               f"2026-10-17 audit: a `MixMHCPred_aff`/`MixMHCpred_aff` "
                               f"difference can silently exclude a whole antigen from the "
                               f"aggregation and change a headline). Rename the odd header to "
                               f"the family's own spelling, or make the consumer accept both "
                               f"and REPORT every skipped input"),
                    "counterpart": {"file": fb, "column": b},
                })
                if len(rows) >= limit:
                    return _with_table_gaps(rows, gaps, "PKG-11", limit)
    return _with_table_gaps(rows, gaps, "PKG-11", limit)


def _parse_ci(cell: str):
    """(low, high) from `[-0.51, -0.02]`, `(0.1, 0.5)` or `[1e-3, 0.5]`, or None.

    A REVERSED pair (`[0.5, -0.5]`) is not an interval: returning it let the
    PKG-12 comparison treat `lo > 0` as "the interval excludes 0" on a value
    that cannot be a confidence interval (F120). The scan records the malformed
    cell as an unexamined input (`_ci_is_reversed`) rather than consuming it.
    """
    text = str(cell).replace("\u2212", "-")      # typographic minus
    m = CI_CELL_RE.match(text)
    if not m:
        return None
    lo, hi = float(m.group("lo")), float(m.group("hi"))
    return (lo, hi) if lo <= hi else None


def _ci_is_reversed(cell) -> bool:
    """True for a cell that parses as an interval but is written high-to-low."""
    m = CI_CELL_RE.match(str(cell).replace("\u2212", "-"))
    return bool(m) and float(m.group("lo")) > float(m.group("hi"))


# `_parse_p` is the shared parser (p05): label/inequality stripped, and a
# `\times10^{-n}` tail applied.
_parse_p = parse_p_cell


def _p_reports_significant(cell: str, parsed=None, strict: bool = False) -> bool:
    """Whether a p-value CELL states significance (star or inequality aware).

    `strict` mirrors the table caption's own rule: under a caption that states
    `p < 0.05`, a cell reporting exactly 0.05 is NOT significant (F120).
    """
    text = re.sub(r"\\textbf\{|\\emph\{|\}", "", str(cell or "")).strip()
    if re.search(r"\*+\s*\$?\s*$", text):
        return True
    # Compare the STATED bound to the rule's alpha. The bound is read from the
    # FULL token (including a `\times10^{-n}` tail): the old mantissa-only test
    # called `p < 0.10` significant (F096) and `p < 2.2\times10^{-16}` not
    # significant (a PKG-12 false conflict on the 2026-11-30 run).
    _bound = p_cell_upper_bound(text)
    if _bound is not None:
        return _bound <= 0.05
    if re.search(r"(?:>=|≥|>|\\ge(?:q)?)\s*\$?\s*\d", text):
        return False
    value = _parse_p(text) if parsed is None else parsed
    if value is None:
        return False
    return value < 0.05 if strict else value <= 0.05


def _latex_command_bodies(text: str, command: str) -> list:
    """The balanced `{...}` bodies of every `\\command{...}` (nested braces kept).

    A caption is not brace-free (`\\qty{95}{\\percent}`), so the regex
    `\\caption\\{([^{}]*)\\}` stops at the first nested brace and can cut the
    sentence that states the very rule the scan is checking.

    LaTeX comments are stripped first: a commented-out old caption is not the
    table's caption (it let a stale sentence activate/contradict PKG-12 and M29).
    """
    out = []
    text = _tex_strip_comments(text)
    needle = "\\" + command
    i = 0
    while True:
        j = text.find(needle, i)
        if j < 0:
            break
        k = j + len(needle)
        while k < len(text) and text[k] in " \t*":
            k += 1
        # `\captionof{table}{...}`: skip the first brace group, keep the second.
        groups, pos = [], k
        for _ in range(2):
            while pos < len(text) and text[pos] in " \t\n":
                pos += 1
            # \caption[short]{long}: the optional short title sits between the
            # command and the body; requiring `{` here read no body at all.
            if pos < len(text) and text[pos] == "[":
                close = text.find("]", pos + 1)
                if close < 0:
                    break
                pos = close + 1
                while pos < len(text) and text[pos] in " \t\n":
                    pos += 1
            if pos >= len(text) or text[pos] != "{":
                break
            depth, start = 0, pos
            while pos < len(text):
                if text[pos] == "{":
                    depth += 1
                elif text[pos] == "}":
                    depth -= 1
                    if depth == 0:
                        groups.append(text[start + 1:pos])
                        pos += 1
                        break
                pos += 1
            if command != "captionof":
                break
        if groups:
            out.append(groups[-1])
        i = max(pos, j + len(needle))
    return out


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


def scan_mcb_rule_conflicts(root: Path, limit: int = 24) -> list:
    """PKG-12: a table row whose p and its own interval say opposite things.

    Every source is read through the shared bounded/no-follow reader. A source
    the scan cannot read is recorded as a one-row COVERAGE GAP: the old code
    silently `continue`d for every file over 4 MiB, so a contradictory MCB table
    could sit in a large .tex/.md and the operator saw a clean consistency
    report for a document nobody had examined (F34; AGENTS rule 8).
    """
    root = Path(root)
    rows, gaps = [], []
    for p in sorted(_iter_tree_files(root)):
        if not p.is_file() or p.suffix.lower() not in (".tex", ".ltx", ".txt", ".md"):
            continue
        try:
            rel = p.relative_to(root).as_posix()
        except ValueError:
            continue
        text = read_text_bounded(p)
        if text is None:
            gaps.append(rel)
            continue
        # Do not pre-filter on a literal `mcb` filename/token: the scan is a
        # general p-vs-interval consistency check, and the caption rule below is
        # the real selector (F053).

        _is_latex = (p.suffix.lower() in (".tex", ".ltx")
                     or p.name.lower().endswith((".tex.txt", ".ltx.txt")))
        _strict_re = re.compile(
            r"(?i)\bp\s*<\s*(?!=)\s*\$?\s*(?:0?\.\d+|\d+)")
        _rule_ok = lambda cap: bool(
            cap and MCB_P_SMALL_RULE_RE.search(cap)
            and MCB_CI_RULE_RE.search(cap))
        # One check per table (caption/strictness/rows), so an unrelated methods
        # sentence cannot change a table's caption boundary (F19).
        _checks = []
        if _is_latex:
            caption = " ".join(_latex_command_bodies(text, "captionof")
                               + _latex_command_bodies(text, "caption"))
            if _rule_ok(caption):
                _checks.append((bool(_strict_re.search(caption)), None))
        else:
            # Markdown/text tables carry the rule as prose, not \caption{}.
            _md_lines = text.splitlines()
            for _ti in range(len(_md_lines) - 1):
                if not ("|" in _md_lines[_ti]
                        and _manual_md_separator(_md_lines[_ti + 1])):
                    continue
                _md_table_rows = set()
                _tj = _ti + 2
                while (_tj < len(_md_lines) and _md_lines[_tj].strip()
                       and "|" in _md_lines[_tj]):
                    _md_table_rows.add(_tj)
                    _tj += 1
                for caption in _md_table_captions(_md_lines, _ti, _tj):
                    if _rule_ok(caption):
                        _checks.append((bool(_strict_re.search(caption)),
                                        _md_table_rows))
                        break
        if not _checks:
            continue
        for _strict, _md_table_rows in _checks:
          for line_no, line in enumerate(text.splitlines(), 1):
            if _is_latex:
                if "&" not in line or line.lstrip().startswith("%"):
                    continue
                cells = [c.strip() for c in re.sub(r"\\\\.*$", "", line).split("&")]
            else:
                if (line_no - 1) not in _md_table_rows:
                    continue
                _raw = line.strip()
                if "|" not in _raw:
                    continue
                _body = _raw.strip("|").strip()
                if not _body or (re.fullmatch(r"[\s:|\-]+", _body) and "-" in _body):
                    continue
                cells = _manual_md_cells(_raw)
            # A legal LaTeX row may begin or end with an empty cell (`a & b & c
            # & d & e &` splits to 6); the exact-length test skipped such a row
            # with no gap, so a contradictory row in a table with an empty edge
            # column was silently unchecked (F79). The edge cells are not
            # columns: drop them, but keep a supported row exactly as it is.
            # A legal LaTeX row may begin or end with an empty cell (`a & b & c
            # & d & e &` splits to 6); drop those edge cells before deciding the
            # schema. The 6-column schema (identity, identity, n, p, r, CI) is
            # the deposited ploidy table's documented layout (F07).
            while len(cells) > 1 and not cells[-1]:
                cells.pop()
            while len(cells) > 1 and not cells[0]:
                cells.pop(0)
            if _mcb_row_is_header(cells):
                continue
            if len(cells) == 10:
                blocks = [(cells[2], cells[3], cells[5]), (cells[6], cells[7], cells[9])]
                label = cells[1]
                metric = cells[0]
            elif len(cells) == 6:
                # method | label (e.g. CN cap) | n | p | r | CI
                blocks = [(cells[2], cells[3], cells[5])]
                label = cells[1]
                metric = cells[0]
            elif len(cells) == 5:
                blocks = [(cells[1], cells[2], cells[4])]
                label = cells[0]
                metric = ""
            else:
                gaps.append(f"{rel}: line {line_no} has {len(cells)} cell(s), not 5, 6 or "
                            f"10, so this row's p/interval agreement was NOT checked")
                continue
            for n_cell, p_cell, ci_cell in blocks:
                pval, ci = _parse_p(p_cell), _parse_ci(ci_cell)
                if ci is None and _ci_is_reversed(ci_cell):
                    # A malformed interval must not vanish: the row's p/interval
                    # agreement was NOT checked, so the scan records the input
                    # as a coverage gap (F120).
                    gaps.append(f"{rel}: line {line_no} carries the reversed interval "
                                f"{str(ci_cell).strip()[:40]!r}, which is not a valid "
                                f"confidence interval, so this row's p/interval agreement "
                                f"was NOT checked")
                    continue
                if pval is None or ci is None:
                    gaps.append(f"{rel}: line {line_no} carries an unparsable p-value or "
                                f"confidence-interval cell ({str(p_cell).strip()[:40]!r} / "
                                f"{str(ci_cell).strip()[:40]!r}), so this row's p/interval "
                                f"agreement was NOT checked")
                    continue
                inferior_by_p = _p_reports_significant(p_cell, pval, strict=_strict)
                inferior_by_ci = ci[0] > 0 or ci[1] < 0
                if inferior_by_p == inferior_by_ci:
                    continue
                rows.append({
                    "rule": "PKG-12", "severity": "medium", "fix": "manual",
                    "file": rel, "line": line_no,
                    "reference": (f"{metric} / {label}" if metric else label),
                    "detail": (f"this row's own two significance columns disagree under the "
                               f"rule the table's caption states (small p AND an interval "
                               f"excluding 0 both mark a significant difference): p = "
                               f"{pval:g} but the interval is [{ci[0]:g}, {ci[1]:g}]. One of "
                               f"the two columns is wrong; do not ship a table that defines "
                               f"one verdict two ways"),
                    "_strong": bool(inferior_by_ci and not inferior_by_p),
                })
    # The misleading direction first: the interval says "significantly inferior"
    # while the p does not (the row an author is most likely to read as a
    # significant result). The other direction (p significant, interval brackets
    # 0) is the same caption/table conflict but reads as conservative.
    rows.sort(key=lambda r: (not r.get("_strong"), r.get("file"), r.get("line")))
    for r in rows:
        r.pop("_strong", None)
    # A COVERAGE GAP row is prepended, never a clean scan: the row says which
    # sources were not examined, so an empty conflict list cannot read as
    # "PKG-12 ran and found nothing" (F34).
    return _with_table_gaps(rows, gaps, "PKG-12", limit)


# PKG-15 (2026-10-17, second pass): a DEPOSITED statistics table whose
# "pooled" section is computed on a subset of the pooled units.
#
# The CopyNumBench package carries `Fig3_ploidy_pooled_units.tsv` (one row per
# germline donor OR ACT sample: 9 + 12 = 21 units for most methods) and
# `Fig3_ploidy_mcb_pooled.tsv`, whose caption says "The first section pools
# every donor of the four panels (primary)". Its `n_units` is 9 for EVERY
# method and its `mean` is the germline-only mean: AneuFinder 69.37 (pooled:
# 80.94), FLCNA 54.45 (34.58), SCCNV 52.11 (27.76), Ginkgo-uncapped 98.88
# (87.17). The manuscript's own Supplementary Table S3 pools the same 21 units
# (n = 21 for those methods), so two deposited surfaces of the same analysis
# disagree about the sample set -- and the Hsu table's ranking follows its own
# subset (SCCNV above HMMcopy there, below it in the pooled data).
#
# The check is mechanical: for every `*mcb*.tsv` with `method`/`n_units`/`mean`
# columns, find the sibling `*units*.tsv` (same directory) and compare each
# method's unit count and mean with the table's own. A caption file with the
# same stem (`.tex`/`.md`) supplies the words the row quotes.
POOLED_UNITS_VALUE_COLUMNS = ("mean", "pct_within", "value", "score")


def _pooled_units_by_method(path: Path, gaps: list = None) -> dict:
    """{method: (n_units, mean of the value column)} for a pooled-units table.

    TWO legal shapes: one row per unit (the count is the number of rows) and one
    row per method carrying its own `n_units` column. Counting rows for the
    second shape read a 21-unit table as ONE unit, so a pooled table computed on
    a 9-unit subset passed the `n_table >= n_units` test (F093). A header is
    matched case-insensitively: an exported `Method`/`Mean` table is the same
    data table, and skipping it was a silent zero (F094).
    """
    header, body = _read_delimited_table(path, gaps=gaps)
    if not header or not body:
        return {}
    header = [h.strip().lower() for h in header]
    if "method" not in header:
        return {}
    col = next((c for c in POOLED_UNITS_VALUE_COLUMNS if c in header), None)
    if col is None:
        return {}
    mi, vi = header.index("method"), header.index(col)
    ni = header.index("n_units") if "n_units" in header else None
    groups, counted, unusable = {}, {}, set()
    # The declared `n_units` must be consistent for a method. Two rows for one
    # method with different counts cannot describe one pooled sample set: the
    # old `counted[key] = n` silently kept the LAST count while averaging BOTH
    # means, fabricating a pair that describes neither row.
    declared_counts = {}
    for r in body:
        if len(r) <= max(mi, vi):
            if gaps is not None:
                gaps.append(f"{path.name}: a row has no method/value cell "
                            f"({len(r)} column(s)); it was NOT compared")
            continue
        key = str(r[mi]).strip()
        try:
            # An exported table may spell a negative mean with the typographic
            # minus; float() raises on it, and the bare `continue` dropped the
            # whole row with no gap (F13).
            val = float(str(r[vi]).strip().replace("\u2212", "-"))
        except ValueError:
            # A malformed value makes the method's pooled-unit set incomplete:
            # exclude the WHOLE method, or the partial mean over its readable
            # rows is later compared while the gap claims it was NOT compared
            # (F02). `unusable` is what the return filters on.
            unusable.add(key)
            groups.pop(key, None)
            if gaps is not None:
                gaps.append(f"{path.name}: method {key!r} was NOT compared: its value "
                            f"{str(r[vi]).strip()!r} is not numeric")
            continue
        groups.setdefault(key, []).append(val)
        if ni is not None:
            if len(r) <= ni:
                unusable.add(key)
                if gaps is not None:
                    gaps.append(f"{path.name}: method {key!r} was NOT compared: its "
                                f"n_units cell is missing")
                continue
            try:
                n = _pkg15_count_cell(r[ni])
            except ValueError:
                n = None
            if n is None or n <= 0:
                # A malformed/zero count is NOT the row count: substituting it
                # let a pooled table computed on a wrong subset pass (F030).
                unusable.add(key)
                if gaps is not None:
                    gaps.append(f"{path.name}: method {key!r} was NOT compared: its "
                                f"n_units cell {str(r[ni]).strip()!r} is not a "
                                f"positive integer")
                continue
            if key in declared_counts and declared_counts[key] != n:
                # Record the conflict and exclude the WHOLE method: either
                # count (or the averaged mean) would be a fabricated value.
                unusable.add(key)
                groups.pop(key, None)
                if gaps is not None:
                    gaps.append(
                        f"{path.name}: method {key!r} was NOT compared: its duplicate "
                        f"rows declare different n_units values "
                        f"({declared_counts[key]} and {n})")
                continue
            declared_counts[key] = n
            counted[key] = n
    return {m: (counted.get(m, len(v)), sum(v) / len(v))
            for m, v in groups.items() if m not in unusable}


# PKG-16 (2026-10-17, second pass): the REQUIRED FORM's software list vs the
# tools the manuscript says it used.
#
# The CopyNumBench Reporting Summary has a "Software and code" section that
# lists ~30 tools, but it omits four the main text names -- bedtools, Seurat,
# cellsnp-lite and UCSC liftOver -- which are exactly the four whose versions the
# main text still marks "[AUTHOR_TO_COMPLETE]". The form therefore contradicts
# the manuscript's own inventory: the summary reads as a complete software
# list while the paper says four tools were used. The check compares the tool
# tokens of the main text's "Software." paragraph against the form's text (whole
# text, so a form that names a tool outside its list still counts) and reports
# the tools the form never names; a form with no software inventory at all gets
# ONE row instead of one per tool.
FORM_STOP_TOKENS = {
    "the", "and", "with", "for", "from", "using", "used", "study", "were", "their",
    "its", "this", "these", "versions", "version", "additionally", "including",
    "also", "has", "have", "been", "are", "was", "is", "of", "in", "on", "at", "by",
    "as", "or", "commit", "which", "where", "publicly", "al", "all", "both",
    "extension", "benchmark", "software",
    "compute", "environment", "intel", "xeon", "gold", "cpu", "ghz",
    "recorded", "seven", "eight", "nine", "ten", "four", "five", "six",
    # Inventory lead-ins are not tools (F074): "The following tools were used"
    # used to contribute the bogus token "following".
    "following", "tools", "tool", "programs", "program", "packages", "package",
    "libraries", "library", "we", "applied", "employed", "listed",
    # Prose nouns around a repository/versions sentence are not tool names
    # (F06): "... versions are recorded ... and installation scripts at ...".
    "installation", "installations", "script", "scripts", "frozen", "files", "file",
}


def _tool_tokens(text: str) -> set:
    """Tool-like tokens of a software paragraph: the first token of each entry
    (comma-, semicolon-, colon-, `and`/`&`- or sentence-delimited), with the
    inventory lead-in removed and a trailing version separated from the name."""
    out = set()
    body = str(text or "")
    # A sentence boundary ends an entry list too: "STAR 2.7.5c. The extension
    # benchmark additionally used bedtools (bamtobed)" carries TWO tools, and
    # splitting on commas alone kept only STAR.
    body = re.sub(r"(?<=[.!?])\s+", ";", body)
    # The lead-in names the LIST, not a tool: "The following tools were used:
    # bedtools, samtools and STAR" used to yield "following" (bogus) while the
    # colon kept bedtools and STAR inside the same chunk (F074). Remove the
    # lead-in, then split on the colon as an entry delimiter.
    body = re.sub(
        r"(?i)^\s*(?:we\s+)?(?:the\s+)?(?:following\s+)?"
        r"(?:tools?|software|programs?|packages?|libraries)\s+"
        r"(?:were|was|are|is|have\s+been|has\s+been)?\s*"
        r"(?:used|applied|employed|listed)?\s*[:\-]?\s*",
        "", body)
    for chunk in re.split(r"[,;:]|\band\b|&", body):
        c = chunk.strip()
        c = re.sub(r"^(?:and|the|with|used|using|additionally|including|also|has|have|"
                   r"were|was|of|in|on|at|by|as|or)\s+", "", c, flags=re.I)
        c = re.sub(r"^(?:[A-Za-z]+\s+){0,3}?(?:used|including|additionally)\s+", "", c,
                   flags=re.I)
        c = re.sub(r"^(?:used|using|with)\s+", "", c, flags=re.I)
        m = re.match(r"([A-Za-z][A-Za-z0-9_+.\-]{2,30})", c)
        if not m:
            continue
        name = m.group(1).rstrip(".-")
        # STAR2.7.5c -> STAR, FastQC0.11.9 -> FastQC: a glued version is not
        # part of the tool name, or the form's "STAR (2.7.5c)" never matches.
        vm = re.match(r"^([A-Za-z][A-Za-z0-9_+\-]*?[A-Za-z])(\d+(?:\.\d+)+\w*)$", name)
        if vm and len(vm.group(1)) >= 2:
            name = vm.group(1)
        if name.lower() not in FORM_STOP_TOKENS:
            out.add(name)
    return out


def _form_text(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        return _pdf_text(path)
    if path.suffix.lower() == ".docx":
        return "\n".join(_docx_paragraphs(path) or [])
    if path.suffix.lower() == ".doc":
        # A legacy binary `.doc` is not UTF-8 text. Decoding it with "replace"
        # produced non-empty garbage, so the non-empty guard passed and the
        # scan reported "no software inventory" for a form it never read. The
        # caller's own empty-text branch records "could not be read as text".
        return ""
    # Agent-writable package file: never read it whole. The bounded,
    # no-follow reader applies the package byte budget and refuses a planted
    # FIFO/symlink; an unreadable/oversized form is the caller's coverage gap.
    return read_text_bounded(path, limit=PACKAGE_TEXT_BYTES_LIMIT) or ""


def scan_form_software_coverage(root: Path, limit: int = 12) -> list:
    """PKG-16: the required form's software list omits tools the paper names."""
    root = Path(root)
    forms = []
    mains = []
    other_mains = []
    for p in sorted(_iter_tree_files(root)):
        if not p.is_file():
            continue
        low = p.name.lower()
        if ("reporting" in low and "summary" in low) and p.suffix.lower() in (
                ".pdf", ".docx", ".doc"):
            forms.append(p)
        elif p.suffix.lower() == ".docx" and docx_document_role(p.name) == "main" \
                and "supp" not in low and not ("reporting" in low and "summary" in low):
            mains.append(p)
        elif p.suffix.lower() in (".pdf", ".tex", ".ltx", ".md", ".txt") \
                and docx_document_role(p.name) == "main" \
                and "supp" not in low and not ("reporting" in low and "summary" in low):
            # A LaTeX/PDF/Markdown main text carries the Software paragraph
            # this check compares against, but the DOCX-only reader cannot
            # parse it. Remember it so the class is recorded as UNEXAMINED
            # instead of returning a clean empty list (F017).
            other_mains.append(p)
    if not forms:
        return []
    if not mains:
        if other_mains:
            gaps = [f"{p.relative_to(root).as_posix()}: not a .docx main text, so PKG-16 "
                    f"could NOT compare this manuscript's software list with the "
                    f"Reporting Summary (the check reads .docx main texts only)"
                    for p in other_mains[:4]]
        else:
            gaps = ["package: no main-text document at all, so PKG-16 could NOT compare "
                    "the Reporting Summary with the manuscript's software list"]
        return _with_table_gaps([], gaps, "PKG-16", limit)
    main_paras = []
    main_gaps = []
    for p in mains:
        paras = _docx_paragraphs(p)
        if paras is None:
            main_gaps.append(f"{p.relative_to(root).as_posix()}: unreadable or unsupported DOCX")
            continue
        main_paras.extend(paras)
    # A table header ("Software and algorithms") is not a software paragraph:
    # require a real sentence with a version-like token in it.
    soft_paras = []
    for index, text in enumerate(main_paras):
        stripped = text.strip()
        if re.fullmatch(r"(?i)software(?:\s+and\s+code)?\s*[:.]?", stripped):
            # A Word heading and the inventory beneath it are separate
            # paragraphs. Joining was previously limited to paragraphs that
            # themselves began "Software" and carried a digit, so the usual
            # heading + list form produced no row at all.
            following = next(
                (p.strip() for p in main_paras[index + 1:] if p.strip()), "")
            if following:
                soft_paras.append(f"Software. {following}")
            continue
        if re.match(r"(?i)^\s*(software|software and code)\b", stripped) \
                and len(stripped) >= 25 and re.search(r"\d", stripped):
            soft_paras.append(stripped)
    soft = "\n".join(soft_paras)
    soft = re.sub(r"(?i)^\s*software(?:\s+and\s+code)?\s*[.:]?\s*", "", soft)
    if not soft:
        return _with_table_gaps([], main_gaps, "PKG-16", limit)
    tools = _tool_tokens(soft)
    if not tools:
        return _with_table_gaps([], main_gaps, "PKG-16", limit)
    rows = []
    for form in forms:
        if form.suffix.lower() == ".pdf" and not shutil.which("pdftotext"):
            # No PDF text extractor: the class is UNEXAMINED for this form, and
            # the row says so (a hidden gap would set its probability to zero).
            rows.append({"rule": "PKG-16", "severity": "low", "fix": "manual",
                         "advisory": True,
                         "file": form.relative_to(root).as_posix(), "line": 1,
                         "reference": "software inventory",
                         "detail": ("the form is a PDF and no `pdftotext` is available in this "
                                    "environment, so its software inventory could NOT be checked "
                                    "against the manuscript's tools; install poppler-utils and "
                                    "re-run, or check the list by hand")})
            continue
        text = _form_text(form)
        if not text.strip():
            rows.append({"rule": "PKG-16", "severity": "medium", "fix": "manual",
                         "advisory": True,
                         "file": form.relative_to(root).as_posix(), "line": 1,
                         "reference": "software inventory",
                         "detail": (f"the required form could not be read as text; the "
                                    f"manuscript names {len(tools)} tool(s) and none could be "
                                    f"checked against it")})
            continue
        has_software_section = bool(re.search(r"(?i)\bsoftware\b", text))
        missing = sorted(
            tool for tool in tools
            if re.search(r"(?<![A-Za-z0-9])" + re.escape(tool) + r"(?![A-Za-z0-9])",
                         text, re.I) is None)
        if not has_software_section:
            rows.append({"rule": "PKG-16", "severity": "medium", "fix": "manual",
                         "advisory": True,
                         "file": form.relative_to(root).as_posix(), "line": 1,
                         "reference": "software inventory",
                         "detail": (f"the required form carries no software inventory at all, "
                                    f"while the manuscript names {len(tools)} tool(s) "
                                    f"({', '.join(sorted(tools)[:8])}...): a filled form must "
                                    f"report the software the study used")})
            continue
        for name in missing[:limit]:
            rows.append({"rule": "PKG-16", "severity": "medium", "fix": "manual",
                         "advisory": True,
                         "file": form.relative_to(root).as_posix(), "line": 1,
                         "reference": name,
                         "detail": (f"the manuscript's Software paragraph names {name!r} as a "
                                    f"tool used in this study, but the required form never names "
                                    f"it: the form's software inventory is incomplete (and the "
                                    f"reader comparing the two surfaces sees a contradiction). "
                                    f"Add it to the form with its version, or say in the "
                                    f"manuscript that it was not used in the reported results")})
    return _with_table_gaps(rows, main_gaps, "PKG-16", limit)


# ---- Cross-surface claim checks (2026-10-17, third pass) --------------------
# The third audit round found classes that live BETWEEN two shipped surfaces
# rather than inside one table:
#   * a required form whose design claims (no selection/evaluation overlap,
#     thresholds fixed before inspection) the Methods contradict ("selected
#     empirically to match manual karyotyping on the cell-line datasets", a
#     parameter relaxed because the defaults retained no cells);
#   * a prose "X gave the highest average <metric>" the shipped per-dataset grid
#     contradicts (CopyKAT 0.751 vs Numbat 0.759 on the tumor/normal ROC-AUC
#     grid, while the claim cites a heatmap whose numbers are not shipped);
#   * a "recovered the N subpopulations" claim made with a FIXED k while the
#     same package admits no cluster-to-karyotype concordance statistic
#     (CopyNumBench HG008: Ginkgo's 7/32/81 against cytogenetics spliced from
#     two passages, 17:3 and 23:2);
#   * one symbol ("SD") used for two different estimators (population across
#     datasets in Table S1, sample across antigens in Table 4);
#   * a definition that admits one term can distort the measure and then draws a
#     comparative inference from the measure (the NeoHeteroclitic G(y) sum of
#     ratios).
#
# These rows are seeded for the guided-review/audit/revision arms and reach readiness
# (the first two block; the judgment seeds are advisory). Each row quotes BOTH
# surfaces so a session can dispose it without re-deriving the package.
def _package_document_texts(root: Path, texts=None) -> list:
    """[(rel, [paragraph, ...], full_text)] for the package's own documents.

    Evidence areas (raw-data/, feedback, code/) and the author's READMEs are
    not manuscript surfaces; bookkeeping and scratch are skipped like every
    other corpus scan. `texts` lets a caller that runs several scans build the
    (expensive, PDF-parsing) list once and share it.

    The returned `_DocumentTexts` also carries `.gaps`: every submitted
    document whose text could not be read. A parse failure is never turned into
    an empty document.
    """
    if texts is not None:
        return texts
    root = Path(root)
    out = []
    gaps = []
    # `supplementary_source_files/` is an INPUT area for the SI build (figure
    # PDFs, table sources), not a prose surface: parsing its PDFs added seconds
    # per scan and produced no claim.
    areas = {str(a).lower() for a in EVIDENCE_DIRNAMES} | {"supplementary_source_files"}
    # `code/` is revision content but NEVER a submitted prose surface (F078):
    # its notes/README must not be read as a manuscript. The package's OWN
    # submitted-set declaration is the other authority -- a file the README
    # says is not submitted must not be scanned as prose either.
    _decl, is_submitted = declared_submission_filter(root)
    for p in sorted(_iter_tree_files(root)):
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        if ext not in (".docx", ".pdf", ".tex", ".ltx", ".md", ".txt"):
            continue
        try:
            rel = p.relative_to(root).as_posix()
        except ValueError:
            continue
        if rel.split("/", 1)[0].lower() in areas or is_code_rel(rel):
            continue
        # The stage's own `work/` scratch is not package prose: a scratch
        # snapshot was read as a manuscript surface (F107).
        if excluded_corpus_component(rel, ("work",)):
            continue
        if not is_submitted(rel):
            continue
        if is_bookkeeping_name(p.name) or is_non_submitted_readme_name(p.name):
            continue
        if ext == ".docx":
            raw_paras = _docx_paragraphs(p)
            if raw_paras is None:
                gaps.append(f"{rel}: unreadable or unsupported DOCX")
                continue
            paras = [t for t in raw_paras if t.strip()]
            text = "\n".join(paras)
        elif ext == ".pdf":
            text, failure = _pdf_text_info(p)
            if failure:
                gaps.append(f"{rel}: PDF text extraction failed ({failure})")
                continue
            if not text.strip():
                # An image-only/empty PDF extracts no text (rc=0): dropping it
                # silently hid the document from every prose scan and from the
                # non-DOCX coverage warnings (F20).
                gaps.append(f"{rel}: PDF has no extractable text "
                            f"(image-only or empty); its prose was NOT checked")
                continue
            paras = [t.strip() for t in re.split(r"\n\s*\n", text) if t.strip()]
            if len(paras) <= 1:
                # A PDF export without blank lines would otherwise read as ONE
                # paragraph, and the paragraph-level scans (a caveat followed by
                # an inference) would compare text from unrelated pages.
                paras = [t for t in text.splitlines() if t.strip()]
        else:
            # A package's prose document is untrusted input: a 10 GiB .tex must
            # not be loaded whole during decide (F68).
            text = read_text_bounded(p)
            if text is None:
                gaps.append(f"{rel}: unreadable or over the size budget")
                continue
            paras = [t for t in text.splitlines() if t.strip()]
        if text.strip():
            out.append((rel, paras, text))
    return _DocumentTexts(out, gaps)


def _sentences(text: str) -> list:
    """Sentences of one text (whitespace-normalised)."""
    body = re.sub(r"\s+", " ", str(text or ""))
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", body) if s.strip()]


FORM_DESIGN_CLAIM_RE = re.compile(
    r"(?i)(?:no overlap[^.]{0,160}(?:parameter|threshold|tuning|selection|evaluation)|"
    r"(?:thresholds?|parameters?|method selection|evaluation code)[^.]{0,100}"
    r"(?:were |was )?(?:fixed|set|chosen|determined)[^.]{0,80}"
    r"(?:before)[^.]{0,100}(?:metric|performance|inspect|analysis))")
METHOD_SELECTION_RE = re.compile(
    # The verbs need WORD BOUNDARIES: the bare alternative `set` matched the
    # prefix of `settings` (\"evaluated under both settings on the simulated
    # datasets\"), turning a neutral settings sentence into a blocking PKG-17
    # selection claim (F04).
    r"(?i)\b(?:selected|chosen|tuned|optimized|optimised|calibrated|relaxed|lowered|"
    r"raised|adjusted|set)\b[^.]{0,120}"
    r"(?:empirically|to match|because the default|on the cell-line|on the [^.]{0,40}"
    r"datasets|from the [^.]{0,30}datasets)")
# Selecting a parameter on the TRAINING data is the compliant case the form's
# no-overlap claim describes (F079). Only a selection on evaluation/test data
# (or an unqualified/empirical selection) contradicts it.
_SELECTED_ON_TRAIN_RE = re.compile(
    r"(?i)\b(?:selected|chosen|tuned|optimized|optimised|calibrated|relaxed|lowered|"
    r"raised|adjusted|set)\b[^.]{0,120}?\b(?:on|using|from)\s+(?:the\s+)?"
    r"(?:[a-z0-9\-]+\s+){0,3}?training\s+(?:data|datasets?|set|sets)\b")
_SELECTED_ON_EVAL_RE = re.compile(
    r"(?i)\b(?:selected|chosen|tuned|optimized|optimised|calibrated|relaxed|lowered|"
    r"raised|adjusted|set)\b[^.]{0,120}?\b(?:on|using|from)\s+(?:the\s+)?"
    r"(?:[a-z0-9\-]+\s+){0,3}?(?:evaluation|test|held-?out|validation)\s+"
    r"(?:data|datasets?|set|sets)\b")


def scan_form_method_conflicts(root: Path, texts=None, limit: int = 8) -> list:
    """PKG-17: a required form's design claims vs the Methods' own admissions."""
    root = Path(root)
    docs = _package_document_texts(root, texts)
    if not docs:
        return []
    forms = [(rel, text) for rel, _paras, text in docs
             if "reporting" in rel.lower() and "summary" in rel.lower()]
    method_texts = [(rel, text) for rel, _paras, text in docs
                    if rel not in {f[0] for f in forms}
                    and docx_document_role(Path(rel).name) == "main"]
    if not forms or not method_texts:
        return []
    rows = []
    for frel, ftext in forms:
        fclaims = [s for s in _sentences(ftext) if FORM_DESIGN_CLAIM_RE.search(s)]
        if not fclaims:
            continue
        for mrel, mtext in method_texts:
            for s in _sentences(mtext):
                if not METHOD_SELECTION_RE.search(s):
                    continue
                if not re.search(r"(?i)\b(?:threshold|parameter|cutoff|cut-off|"
                                 r"configuration|setting)s?\b", s):
                    continue
                if _SELECTED_ON_TRAIN_RE.search(s) and not _SELECTED_ON_EVAL_RE.search(s):
                    # "parameters were selected on the training datasets" is the
                    # protocol the form's claim requires, not a contradiction
                    # (F079). A selection on evaluation/test data still flags.
                    continue
                rows.append({
                    "rule": "PKG-17", "severity": "high", "fix": "manual",
                    "file": frel, "line": 1, "reference": "selection/evaluation overlap",
                    "detail": (f"the form states a design claim the Methods contradict. "
                               f"Form: \"{fclaims[0][:220]}\" -- Methods ({mrel}): "
                               f"\"{s[:260]}\". A parameter selected on data that are part of "
                               f"the evaluation set is not a pre-specified threshold; either "
                               f"the Methods' selection data are excluded from evaluation, or "
                               f"the form's no-overlap/fixed-before statement must be scoped to "
                               f"say what was selected and on which data"),
                })
                if len(rows) >= limit:
                    return rows
    return rows


RANK_CLAIM_RE = re.compile(
    r"(?i)\b([A-Za-z][A-Za-z0-9_.\-]{2,40}?)\s+(?:gave|had|showed|achieved)\s+the\s+"
    r"highest\s+(?:average|mean)\s+([^.;]{3,160})")


_UNIT_CLAIM_RE = re.compile(
    r"(?i)\b(?:units?|complete[-\s]?block|mcb|multiple[-\s]comparisons?)\b")


def _mcb_claim_supported(tables: list, metric_words: set, claimed: str) -> bool:
    """Does a shipped unit-level (MCB) table put `claimed` first on the metric?

    The swarm grid is one row per DATASET; the MCB table is one row per METHOD
    over pooled units and carries `mean`/`rank_position`. A claim explicitly
    about "the 13 complete-block units" must be checked against the unit-level
    producer, not the dataset grid (the 2026-12-01 PKG-18 false blocker).
    """
    claimed_key = re.sub(r"[^a-z0-9]+", "", str(claimed or "").lower())
    for _rel, header, body in tables:
        mi, me, mv = header.index("method"), header.index("metric"), header.index("mean")
        by_metric = {}
        for row in body:
            if len(row) <= max(mi, me, mv):
                continue
            try:
                val = float(str(row[mv]).strip())
            except ValueError:
                continue
            by_metric.setdefault(str(row[me]).strip(), {})[
                str(row[mi]).strip().lower()] = val
        for met, means in by_metric.items():
            words = {w for w in re.findall(r"[a-z0-9]{3,}", met.lower())}
            if len(words & metric_words) < 2:
                continue
            if claimed_key not in {re.sub(r"[^a-z0-9]+", "", m) for m in means}:
                continue
            claimed_mean = max(v for m, v in means.items()
                               if re.sub(r"[^a-z0-9]+", "", m) == claimed_key)
            if claimed_mean >= max(means.values()) - 1e-9:
                return True
    return False


def scan_ranking_claim_conflicts(root: Path, texts=None, limit: int = 12) -> list:
    """PKG-18: a prose "X gave the highest average <metric>" vs a shipped grid.

    The grid is any `.tsv` with `method`, `metric`, `dataset` and a numeric
    `mean` (the CopyNumBench Fig. 5 grid). The metric is matched by token overlap
    with the grid's own metric names, the method by the grid's method ids, and
    the per-method mean over datasets is recomputed. A sentence that cites a
    DIFFERENT figure (whose numbers are not shipped) is advisory: the claim may
    hold there, but the gap is stated.
    """
    root = Path(root)
    docs = _package_document_texts(root, texts)
    grids = []
    mcb_tables = []
    gaps = []
    for p in sorted(_iter_tree_files(root)):
        if not p.is_file() or p.suffix.lower() != ".tsv":
            # Select grids by their HEADER, not by the literal word "grid" in
            # the filename (F054).
            continue
        header, body = _read_delimited_table(p, gaps=gaps)
        if not header:
            continue
        header = [h.strip().lower() for h in header]
        try:
            rel = p.relative_to(root).as_posix()
        except ValueError:
            continue
        if {"method", "metric", "dataset", "mean"}.issubset(header):
            grids.append((rel, header, body))
        elif {"method", "metric", "mean"}.issubset(header) and "dataset" not in header:
            # A unit-level (MCB) producer: one row per METHOD over pooled units.
            mcb_tables.append((rel, header, body))
    if not grids or not docs:
        return _with_table_gaps([], gaps, "PKG-18", limit)
    rows = []
    seen = set()
    for rel, _paras, text in docs:
        sentences = _sentences(text)
        for idx, s in enumerate(sentences):
            m = RANK_CLAIM_RE.search(s)
            if not m:
                continue
            claimed = m.group(1).strip().lower()
            # The metric name is usually in the sentence's own context ("For
            # tumor/normal classification based on the scRNA-seq-derived
            # aneuploidy score ... CopyKAT gave the highest average ROC-AUC"),
            # not only in the few words after "highest average": matching the
            # captured phrase alone tied every ROC-AUC metric at 2 tokens and
            # picked the wrong column.
            # The metric name can sit in the PREVIOUS sentence when a PDF line
            # break splits "(Supplementary Fig. S31), CopyKAT gave the highest
            # average ROC-AUC" into two sentences: the claim sentence then says
            # only "ROC-AUC" and every ROC metric ties.
            context = (sentences[idx - 1] if idx else "") + " " + s
            metric_words = {w for w in re.findall(r"[a-z0-9]{3,}", context.lower())}
            cites_figure = bool(re.search(
                r"(?i)\b(?:supplementary\s+)?fig(?:ure)?\.?\s*S?\d+", context))
            for grel, header, body in grids:
                mi, me_i = header.index("method"), header.index("metric")
                ds_i, mv_i = header.index("dataset"), header.index("mean")
                by_metric = {}
                for r in body:
                    if len(r) <= max(mi, me_i, ds_i, mv_i):
                        continue
                    try:
                        val = float(str(r[mv_i]).strip())
                    except ValueError:
                        continue
                    met = str(r[me_i]).strip()
                    by_metric.setdefault(met, {}).setdefault(
                        str(r[mi]).strip().lower(), {})[str(r[ds_i]).strip()] = val
                best_metric, best_score = None, 0
                for met in by_metric:
                    words = {w for w in re.findall(r"[a-z0-9]{3,}", met.lower())}
                    score = len(words & metric_words)
                    if score > best_score:
                        best_metric, best_score = met, score
                if best_metric is None or best_score < 2:
                    continue
                # Compare every method over the SAME dataset set: a method
                # measured on one easy dataset used to outrank one measured on
                # ten and flip a correct "highest average" claim (F080). The
                # common intersection is the only honest grid; with no shared
                # dataset there is nothing to compare.
                per_method = by_metric[best_metric]
                common = (set.intersection(*(set(v) for v in per_method.values()))
                          if per_method else set())
                if not common:
                    continue
                means = {meth: sum(vals[d] for d in common) / len(common)
                         for meth, vals in per_method.items()
                         if common <= set(vals)}
                if len(means) < 2:
                    continue
                claimed_key = re.sub(r"[^a-z0-9]+", "", claimed)
                claimed_ids = [
                    meth for meth in means
                    if re.sub(r"[^a-z0-9]+", "", meth.lower()) == claimed_key
                ]
                if not claimed_ids:
                    continue
                claimed_mean = max(means[meth] for meth in claimed_ids)
                top_method, top_mean = max(means.items(), key=lambda kv: kv[1])
                if claimed_mean >= top_mean - 1e-9:
                    continue
                # The claim may be about POOLED UNITS (the MCB table), while
                # this grid is one row per DATASET. If a shipped unit-level
                # producer supports the claim, the text is not contradicted --
                # the two producers simply aggregate differently.
                _unit_claim = bool(_UNIT_CLAIM_RE.search(context))
                # Only a UNIT-level claim may be resolved by the unit-level
                # producer. A dataset-grid claim must stay a contradiction even
                # when an unrelated MCB table happens to rank the same method
                # first (a blanket suppression would hide real text/grid
                # disagreements).
                if _unit_claim and _mcb_claim_supported(mcb_tables, metric_words, claimed):
                    continue
                claim_key = (claimed, re.sub(r"[^a-z0-9]+", " ", m.group(2).lower()).strip(),
                             best_metric)
                if claim_key in seen:
                    continue
                seen.add(claim_key)
                rows.append({
                    "rule": "PKG-18", "severity": "medium", "fix": "manual",
                    "advisory": bool(cites_figure or _unit_claim),
                    "file": rel, "line": 1,
                    "reference": f"{m.group(1).strip()} / {best_metric}",
                    "detail": (f"the text says {m.group(1).strip()!r} gave the highest average "
                               f"{m.group(2).strip()[:60]!r}, but the shipped grid {grel} ranks "
                               f"{top_method!r} above it on that metric ({top_mean:.3f} vs "
                               f"{claimed_mean:.3f}) over the {len(common)} dataset(s) every "
                               f"listed method reports."
                               + (" The sentence cites a figure whose numbers are not shipped, "
                                  "so the claim cannot be checked against the package -- name "
                                  "the surface and ship its numbers."
                                  if cites_figure else
                                  (" The claim is about pooled units (MCB) and this grid is "
                                   "one row per dataset; compare it with the unit-level table "
                                   "before treating the two as a contradiction."
                                   if _unit_claim else
                                   " Correct the sentence or the grid; do not leave two shipped "
                                   "surfaces disagreeing about the ranking."))),
                })
                if len(rows) >= limit:
                    return _with_table_gaps(rows, gaps, "PKG-18", limit)
    return _with_table_gaps(rows, gaps, "PKG-18", limit)


RECOVERED_CLAIM_RE = re.compile(
    r"(?i)\b(?:recover(?:ed|s)?|reproduc(?:ed|es)?)\b[^.]{0,120}"
    r"\b(?:subpopulations?|clusters?|structure)\b")
NEGATED_RECOVERY_RE = re.compile(
    r"(?i)\b(?:fail(?:s|ed|ing)?\s+to|cannot|can['\u2019]t|could\s+not|"
    r"couldn['\u2019]t|did\s+not|didn['\u2019]t|do(?:es)?\s+not|"
    r"do(?:es)n['\u2019]t|unable\s+to|not)\s+"
    r"(?:recover(?:ed|s|ing)?|reproduc(?:ed|es|ing)?)\b")
FIXED_K_RE = re.compile(
    r"(?i)\b(?:cut(?:ting)?|partition(?:ed|ing)?|split|clustered)[^.]{0,80}"
    r"\bk\s*=\s*(\d{1,2})\b|\bk\s*=\s*(\d{1,2})\b[^.]{0,80}\b(?:cut|cluster)")
NO_CONCORDANCE_RE = re.compile(
    r"(?i)\b(?:did not|do not|no)\b[^.]{0,80}\bconcordance\b")


def scan_recovered_structure_claims(root: Path, texts=None, limit: int = 8) -> list:
    """PKG-19: a "recovered the N subpopulations" claim with a fixed k and no
    concordance statistic (a qualitative claim written as a validation)."""
    root = Path(root)
    docs = _package_document_texts(root, texts)
    if not docs:
        return []
    claims, fixed_k, no_conc = [], [], []
    for rel, _paras, text in docs:
        for s in _sentences(text):
            if RECOVERED_CLAIM_RE.search(s) and not NEGATED_RECOVERY_RE.search(s):
                claims.append((rel, s))
            m = FIXED_K_RE.search(s)
            if m:
                fixed_k.append((rel, s, int(m.group(1) or m.group(2))))
            if NO_CONCORDANCE_RE.search(s):
                no_conc.append((rel, s))
    if not claims:
        return []
    rows = []
    for rel, s in claims[:limit]:
        k = next((k for r_, _s, k in fixed_k if r_ == rel), None)
        conc = next((cs for cr, cs in no_conc if cr == rel), "")
        sizes = ""
        for meth in re.findall(r"(?i)\b(hmmcopy|copynumber|ginkgo|aneufinder|sccnv|chisel|"
                               r"scyn|secnv|flcna|scabsolute)\b", s):
            hit = next((q for q in _iter_tree_files(root)
                        if "cluster_membership" in q.name.lower()
                        and meth.lower() in q.name.lower()), None)
            if hit is None:
                continue
            text = read_text_bounded(hit, limit=PACKAGE_TEXT_BYTES_LIMIT)
            if text is None:
                continue
            lines = [ln for ln in text.splitlines() if ln.strip()]
            counts = {}
            for line in lines[1:]:
                cells = line.split("\t")
                if cells:
                    key = cells[-1].strip()
                    counts[key] = counts.get(key, 0) + 1
            sizes = (f" {meth}: "
                     + "/".join(str(v) for v in sorted(counts.values(), reverse=True))
                     + " cells per cluster")
            break
        rows.append({
            "rule": "PKG-19", "severity": "medium", "fix": "manual", "advisory": True,
            "file": rel, "line": 1, "reference": s[:80],
            "detail": (f"the text says {s[:220]!r}"
                       + (f", while the same package fixes the cut at k = {k} "
                          f"(\"{next((fs for fr_, fs, fk in fixed_k if fr_ == rel), '')[:180]}\")"
                          if k else "")
                       + (f" and states \"{conc[:180]}\"" if conc else "")
                       + sizes
                       + ". A fixed cut imposes that many clusters, and without a concordance "
                       "statistic the claim that the karyotype-defined structure was recovered "
                       "is qualitative. State the measure (or the cluster-to-karyotype "
                       "comparison) or soften 'recovered' to what was shown."),
        })
    return rows


SD_POP_RE = re.compile(
    r"(?i)population standard deviation[^.]{0,80}denominator\s*n\b|"
    r"denominator\s*n\b[^.]{0,80}population standard deviation")
SD_SAMPLE_RE = re.compile(
    r"(?i)sample standard deviation[^.]{0,80}denominator\s*n\s*[−-]\s*1\b|"
    r"denominator\s*n\s*[−-]\s*1\b[^.]{0,80}sample standard deviation")


def scan_sd_estimator_ambiguity(root: Path, texts=None, limit: int = 6) -> list:
    """PKG-20: one symbol ("SD") defined as two different estimators."""
    root = Path(root)
    docs = _package_document_texts(root, texts)
    if not docs:
        return []
    pop = [(rel, m.group(0)) for rel, _p, t in docs for s in _sentences(t)
           for m in [SD_POP_RE.search(s)] if m]
    sample = [(rel, m.group(0)) for rel, _p, t in docs for s in _sentences(t)
              for m in [SD_SAMPLE_RE.search(s)] if m]
    if not pop or not sample:
        return []
    uses = []
    for rel, paras, _t in docs:
        if docx_document_role(Path(rel).name) != "main":
            continue
        for s in _sentences("\n".join(paras)):
            if re.search(r"(?i)\bSDs?\b", s) and not re.search(
                    r"(?i)\bpopulation\b|\bsample\b|\bdenominator\b", s):
                uses.append((rel, s))
    if not uses:
        return []
    rows = []
    for rel, s in uses[:limit]:
        rows.append({
            "rule": "PKG-20", "severity": "low", "fix": "manual", "advisory": True,
            "file": rel, "line": 1, "reference": "SD",
            "detail": (f"the package defines SD two ways -- population over datasets "
                       f"({pop[0][1][:150]!r}) and sample over antigens "
                       f"({sample[0][1][:150]!r}) -- while this sentence uses 'SD' without "
                       f"naming either: {s[:200]!r}. State the estimator (and its denominator) "
                       f"where the prose compares the two, so the two SDs are not read as one "
                       f"quantity"),
        })
    return rows


DEFINITION_DISTORTION_RE = re.compile(
    r"(?i)\b(?:can contribute disproportionately|can dominate|is dominated by|"
    r"can distort|may distort|is sensitive to (?:a )?single)\b")
DEFINITION_STRONG_RE = re.compile(
    r"(?i)\b(?:means?|therefore|demonstrates?|proves?|shows?)\b[^.]{0,120}"
    r"\b(?:more|stronger|higher|greater|larger)\b")


def scan_definition_overreach(root: Path, texts=None, limit: int = 8) -> list:
    """PKG-21: a definition that admits a distortion, then draws a strong inference."""
    root = Path(root)
    rows = []
    for rel, paras, _t in _package_document_texts(root, texts):
        for para in paras:
            if not DEFINITION_DISTORTION_RE.search(para):
                continue
            if not DEFINITION_STRONG_RE.search(para):
                continue
            sentences = _sentences(para)
            caveat = next((s for s in sentences if DEFINITION_DISTORTION_RE.search(s)), "")
            inference = next((s for s in sentences if DEFINITION_STRONG_RE.search(s)), "")
            rows.append({
                "rule": "PKG-21", "severity": "medium", "fix": "manual", "advisory": True,
                "file": rel, "line": 1, "reference": "definition vs inference",
                "detail": (f"the same paragraph states that one term can distort the measure "
                           f"(\"{caveat[:180]}\") and then draws a comparative inference "
                           f"(\"{inference[:200]}\"). One dominating term can produce the "
                           f"comparison without a repertoire-wide (or population-wide) change; "
                           f"scope the inference to what the measure actually shows, or use a "
                           f"measure that is not dominated by a single ratio"),
            })
            if len(rows) >= limit:
                return rows
    return rows


NEGATED_NOTE_RE = re.compile(
    # Only an INTERPRETATION denial counts ("should not be read as", "not
    # evidence", "does not demonstrate"). A bare limitation ("we cannot test
    # this") is not a contradiction of the citing sentence. The contracted
    # spellings are the same denial, and Word's autocorrect writes U+2019: a
    # sentence using "doesn't" was a silent clean PKG-22 (F80).
    r"(?i)(?:should\s+(?:therefore\s+)?not|shouldn['\u2019]t|"
    r"not\s+be\s+interpreted|"
    r"cannot\s+be\s+interpreted|not\s+evidence|no\s+evidence|"
    r"does\s+not\s+demonstrat\w*|doesn['\u2019]t\s+demonstrat\w*|"
    r"does\s+not\s+show|doesn['\u2019]t\s+show|"
    r"isn['\u2019]t\s+an?\s+intrinsic|not\s+an?\s+intrinsic|"
    r"isn['\u2019]t\s+the\s+same\s+as|not\s+the\s+same\s+as)")
ASSERTIVE_MAIN_RE = re.compile(
    r"(?i)(?:\bexposed\b|\bdemonstrat\w*|\bshows? that\b|\breveals?\b|\bindicates?\b|"
    r"\bconfirms?\b|\bproves?\b|\bperformed\s+(?:near-?)?randomly\b|"
    r"\bperformed\s+(?:poorly|best|worst)\b|\boutperform\w*|\bunderperform\w*)")
METHOD_TOKENS = frozenset({
    "hmmcopy", "copynumber", "ginkgo", "aneufinder", "sccnv", "chisel", "scyn",
    "secnv", "flcna", "scabsolute", "numbat", "copykat", "casper", "infercnv",
    "infercna", "conicsmat", "scevan", "prime", "mixmhcpred", "mhcflurry",
    "netmhcpan", "caller", "callers",
})
NOTE_CITATION_RE = re.compile(r"(?i)supplementary\s+(?:note|fig(?:ure)?)\.?\s*S?\d+")


def _content_words(text: str) -> set:
    """Comparable content words (>= 4 letters, common words removed)."""
    stop = {"that", "this", "these", "those", "with", "from", "were", "have", "been",
            "which", "their", "there", "they", "than", "then", "when", "where", "also",
            "such", "more", "most", "less", "into", "over", "under", "about", "using"}
    return {w for w in re.findall(r"[a-z]{4,}", str(text or "").lower()) if w not in stop}


def scan_cited_note_negations(root: Path, texts=None, limit: int = 8) -> list:
    """PKG-22: a main-text claim whose CITED supplementary note says not to read it so."""
    root = Path(root)
    docs = _package_document_texts(root, texts)
    mains = [(rel, text) for rel, _p, text in docs
             if docx_document_role(Path(rel).name) == "main"]
    # "si" alone would match any file whose name contains it ("analysis.md"):
    # only the supplement's own documents are note surfaces.
    # `supp`/`note` as WORDS, never substrings: notebook.md, support.docx,
    # endnote_library.txt and keynote.pptx are not supplementary notes.
    _note_rel = re.compile(
        # `suppNote`/`supp_caption` are note surfaces; `support` and `notebook`
        # are not. A camel-case boundary after `supp` is a word boundary here,
        # and that lookahead must stay case-SENSITIVE even under re.I: `[A-Z]`
        # with IGNORECASE matched the `o` in `support` and the `o` in
        # `notebook`, re-admitting exactly the substrings this rule removes.
        r"(?:^|[/_.\-\s])(?:supp(?:l(?:ement(?:ary|al)?)?)?|notes?)"
        r"(?=[/_.\-\s]|(?-i:[A-Z])|$)", re.I)
    notes = [(rel, text) for rel, _p, text in docs
             if _note_rel.search(rel)]
    if not mains or not notes:
        return []
    # The note's own sentence (NOT the preceding sentence) carries the
    # negation: folding a preceding topic sentence into the match paired a
    # compatible low-purity caveat with a chance-level decline claim (F10).
    # Keep the negated clause after the negation phrase too, so the detector
    # requires the main claim to assert the very proposition the note denies.
    note_rows = []
    for nrel, ntext in notes:
        for s in _sentences(ntext):
            neg = NEGATED_NOTE_RE.search(s)
            if not neg:
                continue
            nw = _content_words(s)
            focus = _content_words(s[neg.end():])
            note_rows.append((nrel, s, nw, focus))
    if not note_rows:
        return []
    rows = []
    for mrel, mtext in mains:
        sentences = _sentences(mtext)
        for idx, s in enumerate(sentences):
            if not NOTE_CITATION_RE.search(s):
                continue
            # A citation often splits from its claim: "… performed
            # near-randomly (per-dataset results in Supplementary Figs.
            # S31–S36 and Supplementary Note 1)." -- the splitter stops at
            # "Figs." Only a SHORT continuation fragment takes the previous
            # sentence; a full sentence that merely follows another one keeps
            # its own claim, or an unrelated neighbouring claim would be
            # paired with the note.
            claim_sentence = s
            if len(s.split()) <= 8 and idx:
                claim_sentence = sentences[idx - 1] + " " + s
            if not ASSERTIVE_MAIN_RE.search(claim_sentence):
                continue
            mw = _content_words(claim_sentence)
            best, best_overlap, best_words, best_shared = None, 0, set(), set()
            for nrel, ns, nw, nfocus in note_rows:
                overlap = len(mw & nw)
                if overlap > best_overlap:
                    best, best_overlap, best_words = (nrel, ns), overlap, (mw & nw)
                    best_shared = mw & nw
                    best_focus = nfocus
            if best is None or best_overlap < 3:
                continue
            # The main claim must actually assert something in the negated
            # clause: a note that caveats "not an intrinsic failure" is
            # compatible with a main text that reports a decline without
            # claiming intrinsic failure (F10). Require at least two shared
            # predicate words from the negated scope.
            if len(mw & best_focus) < 2:
                continue
            # The NEGATED sentence itself must name a shared, non-method subject
            # (row 1: "purity"): method names alone pair two different claims
            # about the same tools (the Song/CopyKAT sentence vs the note's
            # low-purity limitation).
            if not any(w not in METHOD_TOKENS for w in best_shared):
                continue
            rows.append({
                "rule": "PKG-22", "severity": "medium", "fix": "manual", "advisory": True,
                "file": mrel, "line": 1, "reference": "cited note",
                "detail": (f"the main text says \"{claim_sentence[:220]}\" and cites the "
                           f"supplementary "
                           f"note; the note's closest sentence says \"{best[1][:220]}\" "
                           f"({best[0]}, {best_overlap} shared content words). The note asks "
                           f"that the result NOT be read the way the citing sentence reads it "
                           f"-- reconcile the two (scope the main-text claim, or correct the "
                           f"note's conclusion)"),
            })
            if len(rows) >= limit:
                return rows
    return rows


# A software/version token is not a numeric citation: MACS2, Seurat4 and
# ggplot2 were parsed as citations of references 2, 4 and 2 (F97). The
# lookahead is case-insensitive, so the stems are lower-case;
# `(?<![A-Za-z])` stops the engine from retrying at the second letter of the
# same token.
CITATION_SOFTWARE_STEMS = (
    "grch", "chm", "python", "hg", "mm", "macs", "seurat", "ggplot", "deseq",
    "imagej", "fiji", "cellranger", "scanpy", "anndata", "samtools",
    "bedtools", "star", "bowtie", "hisat", "spades", "canu", "flye", "kraken",
    "salmon", "kallisto", "htseq", "featurecounts", "limma", "edger",
)
INLINE_CITATION_RE = re.compile(
    # The word must END in a letter: a hyphen is a word separator here, not part
    # of the citation stem, so "COVID-19" is not a citation of reference 19
    # (`[A-Za-z\-]{2,}` used to absorb the trailing hyphen and bind the 19).
    r"(?<![A-Za-z])((?!(?:" + "|".join(CITATION_SOFTWARE_STEMS) + r")\d)"
    r"[A-Za-z][A-Za-z\-]{1,}[A-Za-z])"
    # A citation glued to the sentence period ("omics43.") is the usual form;
    # reject only a digit or a decimal continuation, not the full stop.
    r"(\d{1,4})(?!\d|\.\d)",
    re.I,
)
# A bracket citation is the normal in-text form in a manuscript whose
# superscripts were flattened: "single-cell omics [43]". The glued-word regex
# above cannot see it, so PKG-23 silently inspected no citation at all (F97).
BRACKET_CITATION_RE = re.compile(r"\[(\d{1,4})\]")
SINGLE_CELL_RE = re.compile(r"(?i)\bsingle[- ]cell\b")
ASSEMBLY_TITLE_RE = re.compile(
    r"(?i)\b(?:complete sequence|genome assembly|reference genome|"
    r"telomere[- ]to[- ]telomere)\b")
# A display-item label ("Figure 2") or a numbered sample is not a citation.
CITATION_LABEL_WORDS = frozenset({
    "figure", "fig", "table", "section", "note", "day", "dataset", "sample",
    "patient", "donor", "step", "round", "group", "panel", "supplementary",
})


REF_HEADING_RE = re.compile(
    r"^\s*(?:references|refs|bibliography|works\s+cited|literature\s+cited|"
    r"reference\s+list)(?:\s*\([^)]*\))?\s*[:.]?\s*$", re.I)
REF_END_RE = re.compile(
    r"^\s*(?:methods?|materials\s+and\s+methods|results?|discussion|conclusions?|"
    r"introduction|acknowledge?ments?|author\s+contributions?|funding|"
    r"figure\s+legends?|tables?|supplementary(?:\s+\w+)?|extended\s+data)\s*:?\s*$",
    re.I)
# A year alone is ordinary prose ("In 2021 we repeated ..."); a reference
# entry prints it parenthesised or as a terminal field.
_ENTRY_LIKE_RE = re.compile(
    r"(?:\bdoi\b|https?://|\bet al\b|\((?:1[5-9]|20)\d{2}[a-z]?\)"
    r"|\b(?:1[5-9]|20)\d{2}[a-z]?[;:,.])", re.I)
_NON_SURNAME = frozenset((
    "however therefore thus moreover furthermore in the this these those we our "
    "results discussion methods introduction conclusion conclusions table figure "
    "see note data").split())


def _entry_author_like(text: str) -> bool:
    """`Surname, I.` at the start, case-sensitive, and not a sentence word."""
    m = re.match(r"^\s*([A-Z][A-Za-z'’.-]+),\s+[A-Z]\.", text or "")
    return bool(m and m.group(1).lower() not in _NON_SURNAME)


def _numbered_reference_titles(paras: list) -> dict:
    """{number: entry text} from a numbered reference list (docx paragraphs)."""
    out, current = {}, None
    # A one-line "43. Nurk, S. ... Science 372, 984 (2021)." entry is the most
    # common non-Zotero layout and matched NEITHER old pattern, so the PKG-23
    # citation check silently inspected zero references. Bracket and
    # parenthesis numbering (`[1] ...`, `1) ...`) are the same entry shape.
    # The one-line form is only read INSIDE a references section: the same
    # shape is a numbered body list, and a body item could overwrite a genuine
    # entry. The Zotero two-line form is read only inside the section too.
    ref_start = None
    for i, p in enumerate(paras):
        if REF_HEADING_RE.match(p or ""):
            ref_start = i + 1
    for idx, p in enumerate(paras):
        text = p or ""
        if ref_start is not None and idx >= ref_start and REF_END_RE.match(text):
            # No end boundary made every body paragraph after the list an
            # entry (and let its number overwrite the real one).
            break
        in_refs = ref_start is not None and idx >= ref_start
        two = re.match(r"^\s*(\d{1,4})\.\s*\n\s*(\S.*)$", text, re.S)
        if two:
            num, rest = int(two.group(1)), two.group(2).strip()
            # A two-line entry OUTSIDE a section is the heading-less Zotero
            # form only; when the document HAS a references heading, a body
            # "1." + following sentence must not become entry 1.
            accepted = in_refs or (ref_start is None and (
                    _ENTRY_LIKE_RE.search(rest) or _entry_author_like(rest)))
            if accepted:
                out.setdefault(num, rest)
            # Inside a references section a multi-paragraph entry continues
            # until the next entry marker; outside one, the next paragraph is
            # body text and must not be swallowed (F077).
            current = num if (accepted and in_refs) else None
            continue
        bare = re.match(r"^\s*(?:\[(\d{1,4})\]|(\d{1,4})[.)]?)\s*$", text)
        if bare:
            # A marker line may be "1.", "1)" or a bare "1" (a Word numbered
            # list). Only the period form was read, so a "1)" marker line made
            # the whole reference list parse as {} and the citation check
            # silently inspect nothing (F075).
            current = int(bare.group(1) or bare.group(2)) if in_refs else None
            if current is not None:
                out.setdefault(current, "")
            continue
        one = re.match(r"^\s*(?:\[(\d{1,4})\]|(\d{1,4})[.)])\s+(\S.*)$",
                       text, re.S)
        if one:
            num = int(one.group(1) or one.group(2))
            rest = one.group(3).strip()
            accepted = bool(in_refs and (
                _ENTRY_LIKE_RE.search(rest) or _entry_author_like(rest)
                or re.match(r"^[A-Z][A-Za-z'’.-]+,?\s", rest)))
            if accepted:
                out.setdefault(num, rest)
            # A one-line entry may also continue over paragraphs ("1. Nurk, S.
            # et al. The complete sequence" / "of a human genome. ..."): keep
            # `current` for an accepted entry so its continuation is appended,
            # exactly like the bare-marker and two-line forms (F077).
            current = num if accepted else None
            continue
        if current is not None and text.strip():
            # Keep `current` set: a reference entry may run over several
            # paragraphs, and only the next entry marker/heading ends it. The
            # old code cleared it after ONE continuation, so everything after
            # that was lost from the entry text the citation check reads (F077).
            out[current] = (out[current] + " " + text.strip()).strip()
    return out


def scan_single_cell_citation_mismatch(root: Path, texts=None, limit: int = 8) -> list:
    """PKG-23: a single-cell claim cited to a bulk genome ASSEMBLY.

    Narrow on purpose: the sentence must say "single-cell", the citation number
    must resolve to an entry whose title is an assembly/complete-sequence paper,
    and that title must not itself be single-cell. (CopyNumBench cited Nurk et
    al., the bulk CHM13 assembly, for "single-cell telomere-to-telomere
    co-sequencing with other omics".)
    """
    root = Path(root)
    docs = _package_document_texts(root, texts)
    rows = _document_read_gap_rows(docs, "PKG-23", limit)
    for rel, paras, _text in docs:
        if docx_document_role(Path(rel).name) != "main":
            continue
        if Path(rel).suffix.lower() != ".docx":
            rows.append({
                "rule": "PKG-23", "severity": "low", "fix": "manual",
                "advisory": True, "coverage_gap": True,
                "file": rel, "line": 1, "reference": "non-DOCX main manuscript",
                "detail": (f"{rel} is not a .docx main manuscript, so the PKG-23 "
                           f"single-cell citation-numbering check was NOT run on it; "
                           f"verify its single-cell citations by hand or ship the "
                           f"document in DOCX form")})
            if len(rows) >= limit:
                return rows
            continue
        refs = _numbered_reference_titles(paras)
        if not refs:
            # A references heading whose entries could not be parsed (an
            # author-year list, or an unsupported marker shape) leaves the whole
            # numbered-citation class UNCHECKED. `continue` used to hide that
            # (F075); record the gap so the run does not read as clean.
            if any(REF_HEADING_RE.match(p or "") for p in paras):
                rows.append({
                    "rule": "PKG-23", "severity": "low", "fix": "manual",
                    "advisory": True, "coverage_gap": True,
                    "file": rel, "line": 1, "reference": "reference list",
                    "detail": ("a references heading is present but no numbered "
                               "reference entry could be parsed, so the "
                               "citation-numbering class was NOT checked in this "
                               "document; verify the numbering by hand or record the "
                               "list in a supported numbered form")})
                if len(rows) >= limit:
                    return rows
            continue
        for s in _sentences("\n".join(paras)):
            if not SINGLE_CELL_RE.search(s):
                continue
            cited = []
            for m in INLINE_CITATION_RE.finditer(s):
                if m.group(1).lower() in CITATION_LABEL_WORDS:
                    continue
                cited.append(int(m.group(2)))
            # A bracket citation is a real one whether or not the document also
            # glues numbers to words; keep both forms, each number once (F97).
            cited.extend(int(m.group(1)) for m in BRACKET_CITATION_RE.finditer(s))
            for num in dict.fromkeys(cited):
                title = refs.get(num, "")
                if not title or SINGLE_CELL_RE.search(title):
                    continue
                if not ASSEMBLY_TITLE_RE.search(title):
                    continue
                rows.append({
                    "rule": "PKG-23", "severity": "medium", "fix": "manual",
                    "advisory": True,
                    "file": rel, "line": 1, "reference": f"ref. {num}",
                    "detail": (f"the sentence claims single-cell capability "
                               f"(\"{s[:180]}\") but its citation resolves to a bulk genome "
                               f"assembly: ref. {num} \"{title[:180]}\". That work does not "
                               f"demonstrate the single-cell (co-sequencing) claim; cite a "
                               f"single-cell method or scope the sentence"),
                })
                if len(rows) >= limit:
                    return rows
            # The inline citation can also be a bare superscript number after a
            # word ("omics43"); INLINE_CITATION_RE covers that form.
    return rows


def scan_caption_definition_gaps(root: Path, texts=None, limit: int = 8) -> list:
    """PKG-24: an information-content caption defined as a single residue's log-likelihood."""
    root = Path(root)
    rows = []
    for rel, paras, _text in _package_document_texts(root, texts):
        for para in paras:
            if not re.search(r"(?i)\b(?:fig(?:ure)?|table)\s*\.?\s*S?\d", para):
                continue
            if not re.search(r"(?i)\binformation content\b", para):
                continue
            if not re.search(r"(?i)log[- ]likelihood of the residue", para):
                continue
            if re.search(r"(?i)\bexpected\b|sum over|frequency|probability", para):
                continue
            rows.append({
                "rule": "PKG-24", "severity": "low", "fix": "manual", "advisory": True,
                "file": rel, "line": 1, "reference": "information content",
                "detail": (f"the caption defines information content as \"derived from the "
                           f"log-likelihood of the residue at that position\": {para[:220]!r}. "
                           f"Position information content is the EXPECTED log-likelihood ratio "
                           f"over residues (sum p log2(p/q), q = uniform background), and a "
                           f"logo letter's height is its frequency times that quantity; a "
                           f"single residue's log-likelihood is neither. State the standard "
                           f"definition or the exact quantity plotted"),
            })
            if len(rows) >= limit:
                return rows
    return rows


FORM_FAILURE_CLAIM_RE = re.compile(
    r"(?i)(?:failed to run|returned no calls|no output|rather than being omitted|"
    r"reported in the deposited result tables)")
FAILURE_SENTENCE_RE = re.compile(
    r"(?i)\b(?:produced no output|no output|could not be evaluated|was not evaluated|"
    r"were not evaluated|failed to run|was excluded because|were discarded|"
    r"discarded as biased)\b")
TOOL_TOKEN_RE = re.compile(
    r"(?i)\b(hmmcopy|copynumber|ginkgo|aneufinder|sccnv|chisel|scyn|secnv|flcna|"
    r"scabsolute)\b")


def scan_form_failure_claims(root: Path, texts=None, limit: int = 8) -> list:
    """PKG-25: a form's "failures are reported, not omitted" vs the deposited tables.

    CopyNumBench's Reporting Summary says "Cases in which a tool failed to run or
    returned no calls are reported in the deposited result tables rather than
    being omitted", while the ACT balloon table omits SCYN entirely (the text
    says it produced no output on ACT) and its `failed` column is False for
    every one of the 1,815 rows (CHISEL's non-evaluable ACT rows included).
    """
    root = Path(root)
    docs = _package_document_texts(root, texts)
    claim = next((s for rel, _p, text in docs if "reporting" in rel.lower()
                  and "summary" in rel.lower() for s in _sentences(text)
                  if FORM_FAILURE_CLAIM_RE.search(s)), "")
    if not claim:
        return []
    tables = []
    gaps = []
    for p in sorted(_iter_tree_files(root)):
        if not p.is_file() or p.suffix.lower() != ".tsv":
            continue
        header, body = _read_delimited_table(p, gaps=gaps)
        if not header:
            continue
        header = [h.strip() for h in header]
        tool_col = "tool" if "tool" in header else ("method" if "method" in header else None)
        panel_col = next((c for c in ("plot", "dataset", "panel") if c in header), None)
        if not tool_col or not panel_col:
            continue
        try:
            rel = p.relative_to(root).as_posix()
        except ValueError:
            continue
        tables.append((rel, header, body, tool_col, panel_col))
    if not tables:
        return []
    # The cohort vocabulary comes from the tables' own panel values, so a
    # sentence that says "these samples" can be scoped by the paragraph it sits
    # in ("For real cancer data, we used the ACT breast cancer dataset …").
    cohorts = set()
    for _trel, header, body, _tc, pc in tables:
        pi = header.index(pc)
        for r in body:
            if len(r) > pi and str(r[pi]).strip():
                cohorts.add(str(r[pi]).strip())
    rows = []
    seen = set()
    for rel, paras, text in docs:
        if "reporting" in rel.lower() and "summary" in rel.lower():
            continue
        sentences = _sentences(text)
        for idx, s in enumerate(sentences):
            # Pair a tool with the failure predicate in ITS OWN clause: "Two
            # tools could not be evaluated on the ACT cohort: SCYN produced no
            # output … , and CHISEL was excluded …" must not pair Ginkgo (a
            # passing tool named elsewhere in the sentence) with a failure.
            for clause in re.split(r"(?<=[:;])\s+|,\s+and\s+|\s+whereas\s+", s):
                if not FAILURE_SENTENCE_RE.search(clause):
                    continue
                tool = TOOL_TOKEN_RE.search(clause)
                if not tool:
                    continue
                tool_id = tool.group(1).lower()
                cohort = ""
                mc = re.search(r"(?i)\bon\s+(?:the\s+|any\s+|this\s+)?"
                               r"([A-Z][A-Za-z0-9\-]{1,20})", clause)
                if mc:
                    cohort = mc.group(1)
                if not cohort:
                    back = s + " " + " ".join(sentences[max(0, idx - 2):idx])
                    for cand in cohorts:
                        if re.search(r"(?<![A-Za-z0-9])" + re.escape(cand) + r"(?![A-Za-z0-9])",
                                     back, re.I):
                            cohort = cand
                            break
                if not cohort:
                    # An unscoped failure sentence cannot be matched to a table
                    # panel; reporting it would flag every table that carries
                    # the tool for a different cohort.
                    continue
                for trel, header, body, tool_col, panel_col in tables:
                    key = (tool_id, cohort.lower(), trel)
                    if key in seen:
                        continue
                    ti, pi = header.index(tool_col), header.index(panel_col)
                    fi = header.index("failed") if "failed" in header else None
                    if fi is None:
                        # A statistics summary (MCB/pooled) has no per-row
                        # `failed` column: it is not the "result table" a form's
                        # failure-reporting claim refers to.
                        continue
                    panel_rows = [r for r in body
                                  if len(r) > max(ti, pi)
                                  and str(r[ti]).strip().lower().split("|")[0] == tool_id
                                  and (not cohort or cohort.lower() in str(r[pi]).lower())]
                    if cohort and not any(
                            cohort.lower() in str(r[pi]).lower() for r in body if len(r) > pi):
                        continue      # the table does not cover that cohort at all
                    if not panel_rows:
                        seen.add(key)
                        rows.append({
                            "rule": "PKG-25", "severity": "high", "fix": "manual",
                            "file": trel, "line": 1, "reference": f"{tool_id} / {cohort}",
                            "detail": (f"the form claims \"{claim[:200]}\" but this deposited "
                                       f"table carries no {tool_id} row for "
                                       f"{cohort or 'this panel'}, while the text says "
                                       f"\"{clause[:200]}\" -- the failure is OMITTED from the "
                                       f"table the form points at. Add the failed rows (marked "
                                       f"as failed/no-output) or scope the form's claim"),
                        })
                        if len(rows) >= limit:
                            return _with_table_gaps(rows, gaps, "PKG-25", limit)
                        continue
                    if fi is not None and len(panel_rows[0]) > fi:
                        marks = {str(r[fi]).strip().lower() for r in panel_rows if len(r) > fi}
                        if marks <= {"false", "0", ""}:
                            seen.add(key)
                            rows.append({
                                "rule": "PKG-25", "severity": "medium", "fix": "manual",
                                "file": trel, "line": 1, "reference": f"{tool_id} / {cohort}",
                                "detail": (f"the form claims failures are reported in the "
                                           f"deposited tables, but {len(panel_rows)} {tool_id} "
                                           f"row(s) in this table carry `failed = False` "
                                           f"({', '.join(sorted(marks))}), while the text says "
                                           f"\"{clause[:200]}\" -- the rows exist but are not "
                                           f"marked as not evaluable. Mark them, or scope the "
                                           f"form's claim"),
                            })
                            if len(rows) >= limit:
                                return _with_table_gaps(rows, gaps, "PKG-25", limit)
    return _with_table_gaps(rows, gaps, "PKG-25", limit)


def _pooled_table_caption(caption_file: Path) -> str:
    """The caption text of a pooled-table source, standard and float forms.

    The standard `\\caption{...}` is the common form; reading only
    `\\captionof` left the row's quote empty and skipped the caption comparison.
    The source is an agent-written package file, so it is read through the
    shared bounded/no-follow reader (F33): an oversized or planted file yields
    no caption instead of allocating it whole.
    """
    text = read_text_bounded(Path(caption_file))
    if text is None:
        return ""
    return " ".join(_latex_command_bodies(text, "caption")
                    + _latex_command_bodies(text, "captionof"))


def scan_prior_submission_disclosure(root: Path, submitted_docs=None, limit: int = 8) -> list:
    """PKG-14: a cover letter that hides a prior editorial decision in the corpus."""
    root = Path(root)
    feedback = []
    gaps = []
    for area in EVIDENCE_DIRNAMES:
        d = root / area
        # `is_dir()` follows a symlink: a planted top-level evidence-area link
        # made the scan read DOCX/PDF/RTF bytes from OUTSIDE the package (F029).
        # Refuse the link and record the coverage gap.
        if d.is_symlink():
            gaps.append(f"{area}/ is a symlink; its evidence was NOT checked")
            continue
        if not d.is_dir():
            continue
        for p in sorted(_iter_tree_files(d)):
            if not p.is_file():
                continue
            rel = p.relative_to(root).as_posix()
            suffix = p.suffix.lower()
            if suffix == ".docx":
                # A decision letter arrives as a Word attachment in the normal
                # case: skipping it made the PKG-14 blocker unexamined with no
                # gap row (F097).
                paras = _docx_paragraphs(p)
                if paras is None:
                    gaps.append(f"{rel}: unreadable or unsupported DOCX, so its editorial "
                                f"decisions were NOT checked")
                    continue
                text = "\n".join(paras)
            elif suffix == ".pdf":
                text, failure = _pdf_text_info(p)
                if failure:
                    gaps.append(f"{rel}: PDF text extraction failed ({failure}), so its "
                                f"editorial decisions were NOT checked")
                    continue
                if not text.strip():
                    gaps.append(f"{rel}: the PDF has no extractable text (image-only), so "
                                f"its editorial decisions were NOT checked")
                    continue
            elif suffix in (".txt", ".md", ".markdown", ".rst", ".tex", ".html",
                            ".htm", ".json", ".rtf", ".doc", ".odt"):
                if suffix == ".json":
                    # A JSON evidence file is scanned as its own text, not
                    # converted through the feedback renderer.
                    try:
                        text = read_text_bounded(p)
                    except OSError as e:
                        gaps.append(f"{rel}: unreadable ({type(e).__name__}: {e}), so its "
                                    f"editorial decisions were NOT checked")
                        continue
                    if text is None:
                        gaps.append(f"{rel}: unreadable or over the byte budget, so its "
                                    f"editorial decisions were NOT checked")
                        continue
                else:
                    # RTF/DOC are converted by the same feedback reader the
                    # concern ledger uses; an unconvertible/unsupported
                    # attachment (ODT) is a named coverage gap, never a silent
                    # skip (F045).
                    try:
                        text, failure = feedback_text_of(p)
                    except OSError as e:
                        gaps.append(f"{rel}: unreadable ({type(e).__name__}: {e}), so its "
                                    f"editorial decisions were NOT checked")
                        continue
                    if failure or text is None:
                        gaps.append(f"{rel}: {failure or 'unreadable'}, so its editorial "
                                    f"decisions were NOT checked")
                        continue
            else:
                continue
            seen_decision_ids = set()
            for m in PRIOR_DECISION_ID_RE.finditer(text):
                # EVERY decision id in the file is a disclosure candidate: the
                # old `break` recorded only the first, so a letter carrying an
                # older decision AND a later revision decision could disclose
                # the first and hide the second (F18). Dedupe a repeated id.
                if m.group(0) in seen_decision_ids:
                    continue
                seen_decision_ids.add(m.group(0))
                feedback.append({
                    "file": p.relative_to(root).as_posix(),
                    "journal": m.group(1).strip(),
                    "id": m.group(0),
                    "date": _first_date(text[m.start():m.start() + 4000]),
                    "snippet": text[max(0, m.start() - 400):m.start() + 4000],
                })
    if not feedback:
        # With no decision found, still surface the inputs this scan could not
        # read: an unreadable attachment is not a clean "no prior decision".
        return _with_table_gaps([], gaps, "PKG-14", limit) if gaps else []
    letters = []
    if submitted_docs is not None:
        letters = [rel for rel in submitted_docs
                   if docx_document_role(Path(rel).name) in ("cover", "main")]
    if not letters:
        letters = [p.relative_to(root).as_posix() for p in _iter_tree_files(root)
                   if p.is_file() and p.suffix.lower() in (
                       ".docx", ".tex", ".ltx", ".pdf", ".md", ".markdown", ".txt",
                       ".rst", ".rtf", ".doc", ".odt")
                   and docx_document_role(p.name) in ("cover", "main")]
    rows = []
    for rel in sorted(letters):
        p = root / rel
        if p.suffix.lower() == ".docx":
            paras = _docx_paragraphs(p)
            if paras is None:
                gaps.append(f"{rel}: unreadable or unsupported DOCX")
                continue
            text = "\n".join(paras)
        elif p.suffix.lower() == ".pdf":
            text, failure = _pdf_text_info(p)
            if failure:
                gaps.append(f"{rel}: PDF text extraction failed ({failure})")
                continue
            if not str(text or "").strip():
                gaps.append(f"{rel}: the PDF has no extractable text (image-only), so its "
                            f"editorial decisions were NOT checked")
                continue
        else:
            # A feedback/letter file is untrusted and can be huge: the read must
            # be byte-bounded like the rest of p12 (F233).
            text = read_text_bounded(p)
            if text is None:
                gaps.append(f"{rel}: unreadable or over the byte budget")
                continue
        if not PRIOR_SUBMISSION_CLAIM_RE.search(text):
            continue
        low = text.lower()
        for f in feedback:
            journal = str(f.get("journal") or "")
            if not journal:
                continue
            # The journal NAME is not a disclosure: the letter is addressed to
            # the journal that issued the decision, so matching the addressee
            # suppressed exactly the flagship case. Only the decision id or its
            # date shows the decision itself was disclosed.
            if str(f.get("id") or "").lower() in low:
                continue
            if f.get("date") and f["date"] in text:
                continue
            if not _same_work(f.get("snippet") or "", text):
                continue
            rows.append({
                "rule": "PKG-14", "severity": "high", "fix": "manual",
                "file": rel, "line": 1,
                "reference": f"{journal} ({f.get('id')})",
                "detail": (f"this letter states that no related manuscript exists / the work "
                           f"is not under consideration elsewhere, while the package itself "
                           f"carries the {journal} editorial decision {f.get('id')}"
                           + (f" dated {f['date']}" if f.get("date") else "")
                           + f" ({f['file']}). The prior submission and its decision are "
                           f"editor-relevant facts the letter must disclose (or the letter's "
                           f"claim must be scoped so it stays true); nothing in the letter "
                           f"mentions them"),
            })
            if len(rows) >= limit:
                return _with_table_gaps(rows, gaps, "PKG-14", limit)
    return _with_table_gaps(rows, gaps, "PKG-14", limit)


def _first_date(text: str) -> str:
    """The first ISO-ish date in `text` ('' when none)."""
    m = re.search(r"\b(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b", text or "")
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"\b(20\d{2})年(\d{1,2})月(\d{1,2})日", text or "")
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"(?i)\b(january|february|march|april|may|june|july|august|september|"
                  r"october|november|december)\s+(\d{1,2}),?\s+(20\d{2})", text or "")
    if m:
        months = ("january february march april may june july august september october "
                  "november december").split()
        return f"{m.group(3)}-{months.index(m.group(1).lower()) + 1:02d}-{int(m.group(2)):02d}"
    return ""


def _pdf_text_info(path: Path) -> tuple:
    """(text, failure) of a PDF through poppler's `pdftotext`.

    `failure` is "" when the converter SUCCEEDED -- `text` may still be empty,
    which is an image-only PDF. A nonempty failure means the tool did not run,
    timed out, or exited nonzero: the PDF's reader-visible text was never
    examined, so the caller must record a coverage gap, not skip it silently.
    """
    exe = shutil.which("pdftotext")
    if not exe:
        return "", "pdftotext is not installed"
    try:
        rc, out, err = run_bounded([exe, "-layout", str(path), "-"], timeout=120)
    except subprocess.TimeoutExpired:
        return "", "timed out after 120s"
    except ToolOutputOverBudget as e:
        return "", f"pdftotext output over budget: {e}"
    except (OSError, subprocess.SubprocessError) as e:
        return "", f"{type(e).__name__}: {e}"
    if rc == 0:
        return out.decode("utf-8", "replace"), ""
    detail = err.decode("utf-8", "replace").strip().splitlines()
    msg = f"exit {rc}"
    if detail:
        msg += f": {detail[-1][:200]}"
    return "", msg


def _pdf_text(path: Path) -> str:
    """Reader-visible text of a PDF through poppler's `pdftotext` ('' on failure)."""
    return _pdf_text_info(path)[0]


def non_submitted_reference_rows(root: Path, areas, limit: int = 40,
                                extra_roots=None, shipped_surface: bool = True) -> list:
    """PKG-2: shipped text files that refer at what the submission does not carry.

    `areas` names the areas THIS package does not carry (the caller derives it
    from what the assembly stripped), so the same scan reports a `code/`
    reference as a finding whenever the submission does not carry the code. The author's `README*.md` /
    `README*.txt` FILES are never carried by a submission, so a bare
    `README*.md` / `.txt` token -- or one under a relative directory
    (`docs/README.md`) -- in a shipped document is a row unconditionally; a URL
    that merely ends in a README name is not.

    A reference is reported in either of two SHAPES (see the block above this
    function): an area-prefixed path, and a plain file NAME the package carries
    only outside the submission. The name shape is what a supplementary legend
    writes -- "produced by `jf_supplement_analysis.py`, which is distributed with
    the source code ... `hpep-v07.zip`" names two files the submission never
    carries, and no path prefix for a pattern to match.

    Files INSIDE a non-carried area are never scanned as submission documents:
    `code/README_RERUN.md` cites `raw-data/hpep-v07.zip` and `code/out/...` as a
    matter of course -- it is the area's own documentation, not a shipped file
    with a dangling pointer.
    """
    rows, names = [], [str(a) for a in (areas or ())]
    # `work/` is process scratch: it is never carried by the submission (see
    # CORPUS_EXCLUDE_TOP), so a written pointer at it is dangling even though the
    # file exists in the package's working tree.
    names += [n for n in CORPUS_EXCLUDE_TOP if n not in names]
    root = Path(root)
    if not root.is_dir():
        return rows
    area_set = {n.lower() for n in names}
    patterns = _pkg2_area_patterns(names)
    # ONE declaration read for the whole scan: the index and the document filter
    # must agree about the submitted set, and two calls in one walk could read two
    # different trees on a mutating package.
    _decl, is_submitted = declared_submission_filter(root)
    index = _pkg2_name_index(root, area_set, is_submitted=is_submitted,
                             declaration=_decl)
    declared_patterns = tuple(index[4] if len(index) > 4 else ())
    # PKG-10's exception set: what inside a non-carried area still counts as
    # "treated as if it were in the parent" (a parent-directory file, a file the
    # parent's .tex files input, or a display item whose bytes the submission
    # itself carries). Built once per scan.
    def _submitted_for_pkg10(rootp: Path, pp: Path, is_sub, areaset) -> bool:
        """`is_submitted`, minus the areas the submission does not carry.

        Without a README declaration `is_submitted` is true for every carried
        file; passing raw-data/ and code/ document files to the PKG-10
        exception set then let an image embedded in an EVIDENCE document exempt
        a pointer at evidence, hiding the dangling reference (F225).
        """
        rel = pp.relative_to(rootp).as_posix()
        if not is_sub(rel):
            return False
        if rel.split("/", 1)[0].lower() in (areaset or ()) or is_evidence_rel(rel):
            return False
        return True

    try:
        submitted_now = [pp.relative_to(root).as_posix()
                         for pp in _iter_tree_files(root, follow_dir_links=True)
                         if pp.is_file() and _submitted_for_pkg10(
                             root, pp, is_submitted, area_set)]
    except Exception:                                                 # noqa: BLE001
        submitted_now = []
    try:
        pkg10_exc = area_reference_exceptions(root, names, submitted_now,
                                              extra_roots=extra_roots)
    except Exception:                                                 # noqa: BLE001
        pkg10_exc = {"closure": set(), "tex_sources": [], "media": {}}

    def row(rel: str, line_no: int, ref: str, hint: str, resolves=()) -> dict:
        out = {
            "rule": "PKG-2", "file": rel, "line": line_no, "reference": ref,
            "detail": (f"this file is part of the submission but refers at {ref!r}, "
                       f"which the submission does not carry: the journal cannot "
                       f"resolve the reference. Point at shipped content, or replace "
                       f"the pointer with a locator that ships{hint}"),
            "fix": "manual"}
        if resolves:
            out["resolves_to"] = list(resolves)[:3]
        return out

    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.is_symlink():
            # A FILE symlink is not package content: reading it attributed
            # outside prose to the package (F31).
            continue
        rel = p.relative_to(root).as_posix()
        if not is_submitted(rel):
            # The submission set (prefix, or a legacy README declaration) excludes
            # this file, so it is not a submission document, so its own pointers are the
            # author's business -- exactly like a file inside `code/`. Without
            # this the non-submitted `.tex`/`.bib` sources were scanned as if the
            # journal would receive them.
            continue
        if rel.split("/", 1)[0].lower() in area_set:
            # A file inside a non-carried area is part of that area, never a
            # submission document: its own internal pointers are not findings.
            continue
        if excluded_corpus_component(rel.lower(), CORPUS_EXCLUDE_TOP):
            # The stage's process scratch is never submitted; a reference in a
            # working note is not a shipped dangling pointer.
            continue
        if is_evidence_rel(rel) or is_non_document_name(p.name) \
                or is_bookkeeping_name(p.name) or is_non_submitted_readme_name(p.name):
            # A README*.md/.txt file is the author's own documentation and never
            # a submitted file: what it points at is the author's business.
            continue
        ext = p.suffix.lower()
        if ext == ".docx":
            # The manuscript the journal actually reads is a .docx: a dangling
            # reference inside it is the defect this scan exists for, and the
            # text-file scan never opened it (a `See raw-data/tables.tsv` in
            # word/document.xml produced no row at all).
            #
            # Its PARTS carry links too: the venue's Word template attaches
            # `file:///C:\Users\<someone>\...\template.dotx`, which a restyled
            # package inherits -- a pointer at a document no reader can open,
            # naming the machine it was authored on (2026-10-15 discovery round).
            _mod = _format_module()
            if _mod is not None and hasattr(_mod, "local_path_link_rows"):
                try:
                    _links = _mod.local_path_link_rows(p)
                except Exception:                                     # noqa: BLE001
                    _links = []
                for _part, _rid, _rtype, _target in _links:
                    rows.append({
                        "rule": "PKG-2", "file": rel, "line": 1, "reference": _target,
                        "part": _part,
                        "detail": (f"the package part {_part} links to the local path "
                                   f"{_target!r}: a reader (the journal, a reviewer, a "
                                   f"rebuild) cannot open it, and it names the machine that "
                                   f"authored it. The orchestrator removes an "
                                   f"attached-template link; any other local-path link is "
                                   f"the author's to repoint"),
                        "fix": "manual"})
                    if len(rows) >= limit:
                        return rows
            # Footnotes/endnotes are submitted text: a dangling path there is a
            # real PKG-2 defect and must be reported (the strip repairs only the
            # body, so a note reference stays for the author).
            lines = _docx_paragraphs(p, include_notes=True)
            if lines is None:
                rows.append({"rule": "PKG-2", "file": rel, "line": 1,
                             "reference": "",
                             "detail": (f"{rel}: the DOCX could not be read, so its "
                                        f"non-submitted references were NOT checked"),
                             "coverage_gap": True, "fix": "manual"})
                continue
        elif ext in PACKAGE_TEXT_EXTS:
            try:
                if p.stat().st_size > PACKAGE_TEXT_BYTES_LIMIT:
                    rows.append({"rule": "PKG-2", "file": rel, "line": 1,
                                 "reference": "",
                                 "detail": (f"{rel}: the file is too large to scan, so its "
                                            f"non-submitted references were NOT checked"),
                                 "coverage_gap": True, "fix": "manual"})
                    continue
                text = p.read_text("utf-8", "replace")
            except OSError:
                # A submitted text document that cannot be read is a COVERAGE
                # GAP, like the DOCX/PDF/too-large branches; silently skipping
                # it certified a partially unread package (F089).
                rows.append({"rule": "PKG-2", "file": rel, "line": 1,
                             "reference": "",
                             "detail": (f"{rel}: the file could not be read, so its "
                                        f"non-submitted references were NOT checked"),
                             "coverage_gap": True, "fix": "manual"})
                continue
            lines = text.splitlines()
        elif ext == ".pdf":
            # The journal reads the shipped PDF; PKG-6..9 already open it with
            # the same pdftotext reader, but PKG-2..5 never did -- a dangling
            # raw-data/ pointer in a PDF main text was invisible.
            text = _pkg_text_of_doc(p)
            if not text.strip():
                rows.append({"rule": "PKG-2", "file": rel, "line": 1,
                             "reference": "",
                             "detail": (f"{rel}: the document yielded no extractable text, "
                                        f"so its non-submitted references were NOT checked"),
                             "coverage_gap": True, "fix": "manual"})
                continue
            lines = text.splitlines()
        else:
            continue
        _tex_doc = rel.lower().endswith((".tex", ".ltx"))
        for i, line in enumerate(lines, 1):
            # EVERY reference on the line, not the first pattern's first hit:
            # the area pattern runs first, so `See README.md and also
            # raw-data/tables.tsv.` used to report only the area path, and a
            # second reference (the same class the scan exists for) was lost.
            scan_line = _pkg2_tex_comment_mask(line) if _tex_doc else line
            found = [mm for pat in patterns for mm in pat.finditer(scan_line)]
            # The area pattern's span covers a README under it
            # (`code/README.md`): that is ONE reference, named by the longer
            # match, not a second finding.
            found.sort(key=lambda mm: (mm.start(), -(mm.end() - mm.start())))
            kept = []
            for mm in found:
                if _pkg2_url_query_value(scan_line, mm.start()):
                    continue
                if _pkg2_external_locator(scan_line, mm.start(), mm.end()):
                    continue
                if any(k.start() <= mm.start() and mm.end() <= k.end() for k in kept):
                    continue
                kept.append(mm)
            for m in kept:
                ref = m.group(0)
                # BOTH separators: the area pattern accepts a backslash
                # (`raw-data\tables.tsv`), and splitting on "/" alone read the
                # whole reference as the "head", so the row's advice named the
                # README rule for a raw-data pointer.
                # PKG-10: the operator's own rule for these packages exempts a
                # reference into the area when the target is a parent-directory
                # file, a file the parent's .tex sources input (recursively), or
                # a figure/table whose bytes the submission itself carries.
                # A tex-include target inside an ABSENT area is a defect only on
                # the shipped surface (rule 9). On a corpus scan the area is
                # carried (rule 5), so the closure really does resolve it.
                _exempt, _why = pkg10_reference_exempt(
                    root, ref, pkg10_exc, areas if shipped_surface else ())
                if _exempt:
                    continue
                out = row(rel, i, ref, _pkg2_hint(ref, area_set, declared_patterns))
                out["area_rule"] = "PKG-10"
                rows.append(out)
                if len(rows) >= limit:
                    return rows
            # The NAME shape: a written filename that resolves, inside this very
            # package, only to material the submission does not carry. A name
            # already covered by an area/README match (any overlap) is that one
            # reference, not a second finding.
            for m in PKG2_NAME_RE.finditer(scan_line):
                if any(k.start() < m.end() and m.start() < k.end() for k in kept):
                    continue
                if _pkg2_url_query_value(scan_line, m.start()):
                    continue
                reason, where = _pkg2_name_resolution(m.group(0), index)
                if reason == "unknown":
                    # PKG-3 (2026-10-15): the document names a FILE this package
                    # carries NOWHERE -- not in the submission, not in `code/`,
                    # not in `raw-data/`. That is the other half of the operator's
                    # report: the CopyNumBench Methods says the generators are "in
                    # `data3from2.py`", and no reader (the journal, a reviewer, a
                    # rebuild) can resolve that name, because the package never
                    # carries it. A name that resolves somewhere the reader cannot
                    # reach is PKG-2 (removable: the material is at hand); a name
                    # that resolves NOWHERE is REPORTED ONLY -- the pipeline cannot
                    # know whether the sentence should carry the file, a locator
                    # instead, or neither, and deleting a Methods sentence about
                    # where the analysis lives would destroy real information. The
                    # sentence therefore reaches the guided-review/revise evidence pack
                    # (`submission_references`) for a rewriting agent to resolve,
                    # and the package readiness lists it so it cannot ship unseen.
                    # The pointer must be WRITTEN as a pointer ("in X.py",
                    # "produced by X.py"), not merely listed as an inventory row
                    # or a command line, and neither its sentence NOR the
                    # paragraph it sits in may locate the material elsewhere
                    # ("archived alongside them as hpep/aggregate.txt" resolves at
                    # the repository URL the same paragraph carries). Without both
                    # filters a benchmark appendix that documents a public
                    # pipeline's own file layout produced 30 rows for files the
                    # appendix never promises to ship.
                    if not PKG3_POINTER_VERB_RE.search(line[:m.start()].rsplit(". ", 1)[-1]):
                        continue
                    if not _pkg3_prose_document(rel):
                        continue
                    if _sentence_has_locator(line, m.start(), m.end(), PKG3_LOCATOR_RE):
                        # Sentence-scoped only: a URL in ANOTHER sentence used to
                        # suppress a real unresolvable-file row on the same line
                        # (F168).
                        continue
                    rows.append({
                        "rule": "PKG-3", "file": rel, "line": i, "reference": m.group(0),
                        "resolution": "unknown", "severity": "advisory",
                        "detail": (f"this file is part of the submission but names "
                                   f"{m.group(0)!r}, and the package carries no file with that "
                                   f"name anywhere (not in the submission, not in the analysis "
                                   f"code, not in the raw data): the journal, a reviewer and a "
                                   f"rebuild all get a name nobody can resolve. Ship the file, "
                                   f"replace the name with a locator, or drop the pointer"),
                        "fix": "manual"})
                    if len(rows) >= limit:
                        return rows
                    continue
                if reason != "absent":
                    continue
                if _pkg2_external_locator(line, m.start(), m.end()):
                    # The sentence sends the reader to a repository/DOI/archive:
                    # the pointer resolves there, so this is not a finding (the
                    # package merely happens to carry a same-named copy).
                    continue
                # PKG-10's exception for the name shape: when EVERY place the
                # package holds this name is "treated as in the parent" (a
                # parent-directory file, a file the parent .tex inputs, or a
                # display item the submission embeds), the written name resolves
                # for the reader and is not a dangling pointer.
                _exempts = [pkg10_reference_exempt(root, w, pkg10_exc,
                                                  absent_areas=area_set)[0]
                            for w in where]
                if _exempts and all(_exempts):
                    continue
                _out = row(rel, i, m.group(0),
                           _pkg2_hint(where[0], area_set, declared_patterns),
                           resolves=where)
                if any(str(w).split("/", 1)[0].lower() in area_set for w in where):
                    _out["area_rule"] = "PKG-10"
                rows.append(_out)
                if len(rows) >= limit:
                    return rows
    return rows


def _pkg2_area_patterns(names: list) -> list:
    """The area-path and README-name patterns for one set of not-carried areas."""
    patterns = []
    if names:
        patterns.append(re.compile(
            # `=` is allowed (a URL-query value is filtered by
            # `_pkg2_url_query_value`, so `SRC=code/analysis.py` IS reported);
            # `+` and a backslash separator are ordinary filename characters in
            # a path (`code/foo+bar.py`, `raw-data\tables.tsv`), and without them
            # the row named a path that does not exist ("code/foo"). ONE space is
            # allowed inside the name, and only when a dot-carrying filename
            # follows it ("raw-data/my table.tsv"): the row must name the
            # reference the author wrote, and a bare word after the space
            # ("raw-data/ and methods.md") still stops at the space.
            r"(?<![\w./\\&?#-])(?:\.{1,2}[/\\])?(?:" + "|".join(re.escape(n) for n in names)
            + r")[/\\][\w.\-+\\/]*[\w](?:\s+[\w\-+]+(?:\.[\w\-+]+)+)?", re.I))
    # A README name, bare or under a relative directory (`docs/README.md`): the
    # boundary guard keeps a URL tail (`https://host/repo/README.md`) out of the
    # report, and a path into another area (`raw-data/README.md`) is already
    # matched by that area's pattern above.
    #
    # The name class is the stripper's own (`is_non_submitted_readme_name`
    # removes every `readme*.(md|txt)` basename): a name it drops must still be
    # REPORTED, so `README+.md` / `README(notes).md` count, while a SPACE stays
    # out -- allowing whitespace here would bridge unrelated prose ("README and
    # methods.md"). The trailing guard admits a sentence-final period, the
    # normal way these names appear in running text, but not a longer filename
    # (`README.md.bak`); `=&?#` keeps a URL's query/fragment value out.
    patterns.append(re.compile(
        r"(?<![\w./\\&?#-])(?:\.{1,2}[/\\])?(?:[\w.\-+()]+/)*README[\w.\-+()]*\.(?:md|txt)"
        r"(?![\w\-/]|\.\w)", re.I))
    if names:
        # The AREA ITSELF, written with no file behind the separator: a bare
        # `code/` (nothing after the slash) and the prose spelling "the code
        # directory" / "the raw-data folder". The 2026-10-15 report was exactly
        # this -- "the supplementary material refers to the `code` directory" --
        # a pointer with no filename for the other patterns to match.
        joined = "|".join(re.escape(n) for n in names)
        patterns.append(re.compile(
            r"(?<![\w./\\&?#-])(?:" + joined
            + r")[/\\](?![^\s.,;:)\]}\u201d\u2019\"`'])", re.I))
        patterns.append(re.compile(
            r"(?<![\w./\\&?#-])(?:" + joined + r")(?:[/\\]|`)?\s+(?:director(?:y|ies)|"
            r"folder|dir)\b", re.I))
    return patterns


def _pkg2_hint(ref: str, area_set: set, declared_patterns=()) -> str:
    """The one-fact reason a reference cannot be resolved, for the row's advice.

    `ref` is what the author wrote (`code/out/x.csv`) or where the package
    actually carries a bare name (`code/jf_supplement_analysis.py`), so one
    function covers both shapes -- and the prose spelling of an area itself
    ("code directory", "raw-data/"), where the area word is the first token.
    When the submission set (prefix, or a legacy README pattern) excludes a
    carried file, the row says so:
    the file exists in the package but is not part of the submission.
    """
    parts = [q for q in re.split(r"[/\\\s]", str(ref))
             if q not in ("", ".", "..")]
    head = (parts[0] or "").lower() if parts else ""
    base = parts[-1]
    if is_non_submitted_readme_name(base):
        return (" (the author's README*.md/README*.txt files are never submitted)")
    if head == CODE_DIR:
        return " (the analysis code never ships)"
    if head in area_set:
        return " (that area is a read-only input: it never ships)"
    if is_bookkeeping_name(base) or _is_aux_doc(base) or is_word_owner_name(base):
        return (" (it is one of the pipeline's own by-product files, which never ship)")
    if declared_patterns:
        if tuple(declared_patterns) == (f"{SUBMISSION_FILE_PREFIX}*",):
            # The path-prefix rule: a `.tex`/`.bib` source, a
            # `supplementary_source_files/…` asset or any other carried path
            # without a `submi*` component is not submitted.
            return (" (the submission rule submits only paths with a file or directory "
                    f"name starting with `{SUBMISSION_FILE_PREFIX}`; this file is carried "
                    "by the package but is NOT part of that set)")
        # A LEGACY package: the old README declaration is what excludes it.
        return (f" (the package's own README declares only "
                f"{' / '.join(f'`{p}`' for p in declared_patterns[:2])} as submitted; this "
                f"file is carried by the package but is NOT part of that set)")
    return " (the author's README*.md/README*.txt files are never submitted)"


# --- PKG-2 repair: REMOVE the dangling reference ------------------------------
#
# Reporting a pointer the reader can never resolve is not enough: the submission
# must not CARRY one (AGENTS.md: "nothing that ships points at what does not
# ship", and the 2026-10-15 operator decision -- remove the pointer instead of
# shipping it dangling). The repair is mechanical, coarse and verifiable:
#   * only to-be-submitted DOCUMENTS are edited (never an evidence area, never
#     `code/`, never a by-product a submission never carries);
#   * the unit is the SENTENCE that carries the pointer, never a splice inside
#     it (a removed half-sentence reads as damage);
#   * structural files (`.csv`, `.json`, `.bib`, ...) are NOT edited -- deleting
#     a row/key can break the file -- and stay reported for the author;
#   * every removal is recorded VERBATIM and the result is re-scanned: a file
#     that does not come back clean is reported, never quietly left different.
PKG2_EDITABLE_TEXT_EXTS = (".md", ".markdown", ".txt", ".rst", ".tex", ".ltx")
# The response-to-reviewers letter is the AUTHORS' statement, and its own
# postcheck already FAILS an attempt that cites a non-submitted file (the letter
# prompt forbids it outright). Deleting a sentence from a signed point-by-point
# letter at assembly time could break the concern-by-concern mapping, so the
# letter is REPORTED (it stays in the `remaining` re-scan) and never edited here.
PKG2_NEVER_EDITED_NAMES = frozenset({
    Path(JOURNAL_RESPONSE_MD_REL).name, Path(JOURNAL_RESPONSE_MAP_REL).name,
})


def _pkg2_tex_comment_mask(text: str) -> str:
    r"""`text` with LaTeX comments blanked (offsets and newlines preserved).

    A path inside `% ...` is not a shipped pointer: scanning the raw source
    deleted the visible sentence on the same line (F098). An escaped `\%` is
    literal text, not a comment.
    """
    chars = list(str(text or ""))
    i, n = 0, len(chars)
    while i < n:
        c = chars[i]
        if c == "\\":
            i += 2
            continue
        if c == "%":
            j = str(text).find("\n", i)
            if j < 0:
                j = n
            for k in range(i, j):
                chars[k] = " "
            i = j
            continue
        i += 1
    return "".join(chars)


def pkg2_reference_spans(text: str, patterns: list, index: tuple, exempt=None,
                         tex: bool = False) -> list:
    """[(start, end)] of the PKG-2 references inside ONE text (paragraph or file).

    The detector's rules, expressed over a string instead of over a walk: the
    area/README patterns plus the name shape resolved against the package's own
    file names. The repair uses it to widen a reference to its sentence.

    `exempt(ref) -> bool` is PKG-10's exception test: a reference the operator's
    raw-area rule treats as carried (a parent-directory file, a file the parent's
    .tex sources input, or a display item the submission embeds) must NOT be
    stripped from the prose -- the reader can reach it.
    """
    scan = _pkg2_tex_comment_mask(text) if tex else text

    def _line_locator(start: int, end: int) -> bool:
        """Evaluate the locator on the SAME unit the detector uses (one line).

        Detection walks `text.splitlines()`; this function used to receive the
        whole text and let `sentence_spans` join a following line's URL into the
        clause, so a row was reported that the mechanical repair could never
        find. Line scope makes detection and repair agree.
        """
        a = scan.rfind("\n", 0, start) + 1
        nl = scan.find("\n", end)
        b = nl if nl >= 0 else len(scan)
        return _pkg2_external_locator(scan[a:b], start - a, end - a)

    spans = []
    for pat in patterns:
        for m in pat.finditer(scan):
            if _pkg2_url_query_value(scan, m.start()):
                continue
            if _line_locator(m.start(), m.end()):
                # The reference's own clause sends the reader to a locator
                # (F015): a README/area pointer that resolves in the same clause
                # is not dangling.
                continue
            if exempt is not None and exempt(m.group(0)):
                continue
            spans.append((m.start(), m.end()))
    for m in PKG2_NAME_RE.finditer(scan):
        if any(a < m.end() and m.start() < b for a, b in spans):
            continue
        if _pkg2_url_query_value(scan, m.start()):
            continue
        reason, where = _pkg2_name_resolution(m.group(0), index)
        if reason == "absent":
            if exempt is not None and where and all(exempt(w) for w in where):
                continue
            if not _line_locator(m.start(), m.end()):
                spans.append((m.start(), m.end()))
    return sorted(set(spans))


def _pkg2_build_index(dirp: Path, areas, is_submitted=None,
                      declaration=None) -> tuple:
    names = [str(a) for a in (areas or ())]
    # Process scratch is not shipped (CORPUS_EXCLUDE_TOP), so its files are
    # "absent" for reference resolution -- a shipped sentence pointing into
    # `work/` is dangling exactly like one pointing into `raw-data/`.
    names += [n for n in CORPUS_EXCLUDE_TOP if n not in names]
    return (_pkg2_area_patterns(names),
            _pkg2_name_index(dirp, {n.lower() for n in names},
                             is_submitted=is_submitted,
                             declaration=declaration))


# A line that is a HEADING, not part of the sentence under it. Text documents
# (`.md`, `.txt`, `.tex`, `.rst`) put these on their own line, and the sentence
# splitter cannot see the boundary: without this, removing the sentence that
# carries `We ran code/analysis.py ...` also deleted the `Methods` heading line
# above it.
PKG2_HEADING_LINE_RE = re.compile(
    r"^\s*(?:#{1,6}\s+\S"                       # Markdown heading
    r"|\*\*[^*]+\*\*\s*$"                        # a bold-only heading line
    r"|\\[a-zA-Z]+\*?(?:\[[^\]]*\])?\s*(?:\{[^}]*\})?\s*$"   # \section{Methods}
    r"|[A-Z][A-Za-z0-9 ,/&()\-]{0,38}$"          # Methods / Data availability
    r"|[A-Z0-9][A-Z0-9 ,/&()\-]{0,38}$)")        # DATA AVAILABILITY


def is_heading_line(line: str) -> bool:
    """True for a short heading-like line (<= 3 words, no sentence punctuation)."""
    s = str(line or "").strip()
    if not s or len(s.split()) > 3 or s[-1] in ".!?:;,":
        return False
    return bool(PKG2_HEADING_LINE_RE.match(s))


def _pkg2_heading_has_marker(line: str) -> bool:
    s = str(line or "").strip()
    return bool(re.match(r"(?:#{1,6}\s+|\*\*[^*]+\*\*\s*$|\\)", s))


def is_structural_reference_line(before: str) -> bool:
    """True when a reference is a document INCLUDE, not prose.

    `\\includegraphics{raw-data/Fig1.png}`, `\\input{code/x.tex}`,
    `![f](code/out/figS3.png)`, `[x](raw-data/t.csv)` and a Markdown reference
    definition (`[x]: code/y.py`) name a file the document *uses*: deleting the
    sentence that carries one would delete the include and change what the
    document renders. Those references are REPORTED (the re-scan lists them as
    remaining) and left for the author, who can repoint, ship or drop the
    include deliberately -- a prose pointer, by contrast, is removed.
    """
    before = str(before or "")
    if re.search(r"\\[a-zA-Z@]+\*?(?:\[[^\]]*\])*\{[^{}]*$", before):
        return True                      # LaTeX command argument
    if re.search(r"\]\(\s*[^)]*$", before):
        return True                      # Markdown link/image target
    if re.match(r"^\s*\[[^\]]*\]:\s*\S*$", before):
        return True                      # Markdown reference definition
    return False


_FACT_LABEL_RE = re.compile(
    r"\b(?:fig(?:ure)?|table|section|eq(?:uation)?|appendix|supp(?:lementary)?)\.?\s*"
    r"[A-Za-z]?\d+[A-Za-z0-9.-]*", re.I)
# `Data S2` / `Code S1` are labels; `data 12` states a count. Requiring the
# supplementary letter keeps the count in the fact test (the old shared pattern
# stripped "data 12"/"code 45" and then saw no digit).
_FACT_DATA_LABEL_RE = re.compile(r"\b(?:data|code)\.?\s*[ST]\d+[A-Za-z0-9.-]*", re.I)
# Fallback when the formatter module is not beside the driver: a number word
# *might* be a count, so keep the sentence (never silently delete a fact)
# rather than guess it away.
_SPELLED_NUMBER_RE = re.compile(
    r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|"
    r"thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|"
    r"billion|trillion)\b", re.I)


def _spelled_number_is_count(text: str) -> bool:
    """True when `text` states a spelled-out COUNT (not "one of them", "no one").

    The formatter's word-number ledger already decides this for the M30 scan;
    sharing it keeps the PKG-2 fact test from calling every "one" a numeric
    fact (which held an ordinary dangling-reference sentence for a rewrite and
    blocked readiness on a sentence that carried no number).
    """
    mod = _format_module()
    if mod is None or not hasattr(mod, "NUMBER_WORD_RE"):
        return bool(_SPELLED_NUMBER_RE.search(text))
    for m in mod.NUMBER_WORD_RE.finditer(text):
        if mod._word_number_is_count(text, m.start(), m.end(), m.group(1).strip()):
            return True
    return False


# A sentence can carry a substantive claim with NO number at all ("The
# treatment improved survival, as described in raw-data/survival.tsv."). The
# packaging repair may delete only a pointer-only sentence, so a reporting/
# result verb or a comparative claim adjective is the evidence that content is
# stated. File-action and pointer verbs (ran/used/produced/described/showed as
# "as shown"/listed/printed...) are deliberately absent: "We ran code/x.py for
# Figure S3." is framing for the reference and the removal contract keeps
# deleting it (F073). The list is conservative on purpose -- holding a
# pointer-only sentence is a missed mechanical repair, while deleting a claim
# loses content (rule 2).
_PKG2_CLAIM_RE = re.compile(
    r"(?i)\b(?:improv(?:e|ed|es|ing)|increas(?:e|ed|es|ing)|"
    r"decreas(?:e|ed|es|ing)|reduc(?:e|ed|es|ing)|lower(?:ed|s|ing)?|"
    r"rais(?:e|ed|es|ing)|higher|greater|smaller|larger|longer|shorter|"
    r"faster|slower|better|worse|similar|different|significan(?:t|tly)|"
    r"demonstrat(?:e|ed|es|ing)|show(?:s|ed|ing)?|found|observ(?:e|ed|es|ing)|"
    r"associat(?:e|ed|es|ing)|correlat(?:e|ed|es|ing)|suggest(?:ed|s|ing)?|"
    r"indicat(?:e|ed|es|ing)|support(?:ed|s|ing)?|confirm(?:ed|s|ing)?|"
    r"requir(?:e|ed|es|ing)|enabl(?:e|ed|es|ing)|caus(?:e|ed|es|ing)|"
    r"led|result(?:ed|s|ing)?|remain(?:ed|s|ing)?|became|becom(?:e|es|ing)|"
    r"differ(?:ed|s|ing)?|outperform(?:ed|s|ing)?|exceed(?:ed|s|ing)?|"
    r"declin(?:e|ed|es|ing)|rose|risen|fell|fallen|inhibit(?:ed|s|ing)?|"
    r"promot(?:e|ed|es|ing)|express(?:ed|s|ing)?|mutat(?:e|ed|es|ing)?|"
    r"predict(?:ed|s|ing)?|explain(?:ed|s|ing)?|reflect(?:ed|s|ing)?|"
    r"represent(?:ed|s|ing)?|reveal(?:ed|s|ing)?|identif(?:y|ied|ies|ying)|"
    r"detect(?:ed|s|ing)?|measur(?:e|ed|es|ing)|achiev(?:e|ed|es|ing))\b")


def sentence_carries_scientific_fact(text: str) -> bool:
    """True when a sentence carries a number or another substantive claim.

    The PKG-2 mechanical removal is a packaging repair, not a finding
    resolution: a sentence that carries a measured value, count, p-value, a
    result claim or another numeric fact must be rewritten by the revision, not
    silently deleted. A bare label (`Figure S3`, `Table 2`, `Data S1`) is not a
    fact, and neither is a pointer-only sentence (`See figures/fig1.png for the
    effect.`).
    """
    stripped = _FACT_LABEL_RE.sub(" ", str(text or ""))
    stripped = _FACT_DATA_LABEL_RE.sub(" ", stripped)
    if re.search(r"\d", stripped) or _spelled_number_is_count(stripped):
        return True
    return bool(_PKG2_CLAIM_RE.search(stripped))


def _pkg2_tex_argument_context(text: str, pos: int) -> bool:
    r"""True when `pos` sits inside an unclosed LaTeX `{...}`/`[...]` argument.

    A reference on the continuation line of a multi-line `\caption{...}` is
    inside a command argument, not prose: deleting its sentence corrupts the
    command (F032).
    """
    start = text.rfind("\n\n", 0, pos)
    start = 0 if start < 0 else start + 2
    depth = 0
    i = start
    while i < pos:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "%":
            j = text.find("\n", i)
            i = len(text) if j < 0 else j
            continue
        if c in "{[(":
            depth += 1
        elif c in "}])" and depth:
            depth -= 1
        i += 1
    return depth > 0


def _pkg2_structural_blocks(text: str) -> list:
    """(start, end) of Markdown tables, fenced code and LaTeX table environments.

    A window that overlaps one of these is never a prose sentence: deleting it
    would remove the table header/rows or the runnable command block (F058).
    """
    spans = []
    for m in re.finditer(r"(?ms)^[ \t]*(```|~~~).*?^[ \t]*\1[ \t]*$", text):
        spans.append(m.span())
    lines = text.splitlines(True)
    offs, acc = [], 0
    for ln in lines:
        offs.append(acc)
        acc += len(ln)
    i = 0
    while i < len(lines):
        if lines[i].lstrip().startswith("|"):
            j = i
            while j + 1 < len(lines) and lines[j + 1].lstrip().startswith("|"):
                j += 1
            spans.append((offs[i], offs[j] + len(lines[j])))
            i = j + 1
        else:
            i += 1
    for m in re.finditer(
            r"(?ms)\\begin\{(tabular\*?|table\*?|longtable\*?|array|"
            r"verbatim|lstlisting)\}.*?\\end\{\1\}", text):
        spans.append(m.span())
    return spans


def _drop_reference_sentences_text(text: str, spans: list) -> tuple:
    """(new_text, removed, structural, held): the prose SENTENCES of a text document.

    `drop_sentences` with two text-document rules: a heading line the reference
    does not touch is never swallowed (a heading is not part of the sentence
    under it), so `Methods\\nWe ran code/analysis.py ...` loses only its second
    line; and a sentence carrying a numeric fact OR another substantive claim is
    KEPT (returned in `held`) so the caller can report it for a prose rewrite
    instead of deleting the fact. A reference that is a document INCLUDE rather
    than prose
    (`\\includegraphics{...}`, a Markdown link target) is left alone entirely:
    it comes back in `structural` so the caller reports it
    (`is_structural_reference_line`). Everything else is the shared sentence
    machinery.
    """
    mod = _format_module()
    text = text or ""
    prose, structural, held = [], [], []
    for s, e in sorted(tuple(x) for x in (spans or ())):
        line_start = text.rfind("\n", 0, s) + 1
        (structural if (is_structural_reference_line(text[line_start:s])
                        or _pkg2_tex_argument_context(text, s))
         else prose).append((s, e))
    windows, protected = [], []
    # An include the raw-area rule exempts is not in `spans` at all (the reader
    # can reach its target), so the structural list above cannot protect it.
    # Detect the commands/links themselves in the text: a sentence that carries
    # one of them is never deleted as a whole (F227).
    protected_spans = list(structural)
    protected_spans.extend(_pkg2_structural_blocks(text))
    for _rx in (re.compile(
                    r"\\(?:includegraphics|includepdf|input|include|bibliography|"
                    r"bibliographystyle|graphicspath)\*?(?:\[[^\]]*\])*\{[^{}]*\}"),
                re.compile(r"!\[[^\]]*\]\([^)]*\)"),
                re.compile(r"(?m)^[ \t]*\[[^\]]+\]:[ \t]*\S+[^\n]*$")):
        protected_spans.extend(m.span() for m in _rx.finditer(text))
    # One window per reference: a merged window would let a sentence in one
    # paragraph swallow an unpunctuated paragraph before it (F228).  A blank
    # line is a paragraph boundary the [.!?] splitter cannot see, so the
    # window is clamped to the paragraph that carries its reference.
    for s, e in prose:
        if mod is None:
            break
        para_start = 0
        for m in re.finditer(r"\n[ \t]*\n", text[:s]):
            para_start = m.end()
        m_end = re.search(r"\n[ \t]*\n", text[s:])
        para_end = len(text) if m_end is None else s + m_end.start()
        for a, b in mod.sentence_windows(text, [(s, e)], eat_whitespace=False):
            a, b = max(a, para_start), min(b, para_end)
            # The window may OPEN on a heading line or on a LaTeX command line the
            # reference does not sit on (`\includegraphics{...}\nWe ran code/a.py`):
            # neither is part of the sentence under them.
            while True:
                line_end = text.find("\n", a)
                if line_end < 0 or line_end >= b:
                    break
                if any(a <= s2 and s2 < line_end for s2, _e in prose):
                    break
                cand_line = text[a:line_end]
                starts_cmd = cand_line.lstrip().startswith("\\")
                if not (is_heading_line(cand_line) or starts_cmd):
                    break
                if is_heading_line(cand_line) and not starts_cmd \
                        and not _pkg2_heading_has_marker(cand_line):
                    # A short capitalised line whose next line continues in
                    # lower case is the first line of a WRAPPED sentence, not a
                    # heading: deleting only the continuation left `We used`
                    # dangling (F096).
                    nxt = line_end + 1
                    while nxt < b and text[nxt] in " \t":
                        nxt += 1
                    if nxt < b and text[nxt].islower():
                        break
                a = line_end + 1
            # ... and it may CLOSE on one: `We ran code/a.py\n\includegraphics{...}`
            # has no sentence break between them, and deleting the include would
            # change what the document renders.
            while b > a:
                line_start = text.rfind("\n", 0, b) + 1
                if line_start <= a:
                    break
                line = text[line_start:b]
                if any(line_start <= s2 < b for s2, _e in prose):
                    break
                if not (line.lstrip().startswith("\\")
                        or any(line_start <= s2 < b for s2, _e2 in protected_spans)):
                    break
                b = line_start - 1 if text[line_start - 1:line_start] == "\n" else line_start
            # A mid-line removal must not leave the space that used to separate the
            # sentence from its neighbour ("... the benchmark. The command is in
            # code/x.py." -> "... the benchmark." and not "... the benchmark. ").
            while a > 0 and text[a - 1] in " \t":
                a -= 1
            if b <= a:
                continue
            # A structural include INSIDE the window (a `\includegraphics{...}`
            # sharing its sentence with a prose pointer) must never be deleted:
            # deleting the window would delete the command that renders the
            # figure.  Refuse the whole window and report it instead.
            if any(a < se and ss < b for ss, se in protected_spans):
                protected.append((a, b))
            elif sentence_carries_scientific_fact(text[a:b]):
                # Keep the fact and report the pointer; a mechanical deletion
                # must not turn a data statement into a clean-looking package.
                held.append((a, b))
            else:
                windows.append((a, b))
    # Adjacent references in ONE sentence yield the same window; merge so the
    # rewrite never emits two overlapping cuts.
    merged = []
    for a, b in sorted(windows):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    windows = merged
    if not windows:
        return (text, [],
                [text[s:e] for s, e in structural]
                + [text[a:b] for a, b in protected],
                [text[s:e] for s, e in held])
    out, removed, pos = [], [], 0
    for a, b in windows:
        out.append(text[pos:a])
        # Removing a sentence from the MIDDLE of a line must not glue its
        # neighbours together: taking the pointer sentence out of "... the
        # supplement. The command is in code/x.py. Done." used to ship
        # "... the supplement.Done." because the separating space belonged to
        # the removed window (F169). The leading-space trim above is what keeps
        # the END of a line clean; a mid-line removal needs one space back.
        if a > 0 and b < len(text) and not text[a - 1].isspace() \
                and not text[b].isspace():
            out.append(" ")
        removed.append(text[a:b].strip())
        pos = b
    out.append(text[pos:])
    return ("".join(out), removed,
            [text[s:e] for s, e in structural]
            + [text[a:b] for a, b in protected],
            [text[s:e] for s, e in held])


def strip_dangling_references_in_dir(dirp: Path, areas, label: str,
                                     warns: list = None,
                                     artifacts_dir: Path = None,
                                     artifact_name: str = None,
                                     shipped_surface: bool = False) -> dict:
    """Remove every dangling reference the PKG-2 scan finds in `dirp`'s documents.

    Returns {"label", "areas", "files": [{"file", "removed": [sentence, ...],
    "skipped": [reason, ...]}], "removed": n, "skipped": n, "remaining": [row, ...],
    "ok": bool}. `remaining` is the re-scan of the repaired tree: a non-empty list
    means something the mechanical layer may not touch is still dangling (a
    structural file, a sentence carrying a live citation field, or a sentence
    carrying a numeric fact held for a prose rewrite), and the caller reports
    it as an author action.

    The orchestrator's own artifact (`artifacts_dir`) receives the FULL record --
    the removed sentences verbatim -- because a top-level JSON inside the package
    would become submission content. Nothing is deleted from an evidence area,
    from `code/` or from a file a submission never carries.
    """
    dirp = Path(dirp)
    report = {"label": label, "areas": [str(a) for a in (areas or ())],
              "files": [], "removed": 0, "removed_links": 0, "skipped": 0,
              "remaining": [], "ok": True}
    if dirp.is_symlink():
        # `rglob` follows the root link, so the loop below would rewrite
        # documents in the TARGET tree. The package root is a real directory;
        # a link is never the stage's own package to edit.
        report["skipped_note"] = f"{dirp} is a symlink; refusing to rewrite through it"
        report["ok"] = False
        return report
    if not dirp.is_dir():
        report["skipped_note"] = f"{dirp} is not a directory"
        # Nothing was scanned, so `ok: True` would be indistinguishable from a
        # clean re-scan (F161).
        report["ok"] = False
        return report
    try:
        _decl, _is_sub = declared_submission_filter(dirp)
    except Exception:                                                 # noqa: BLE001
        _decl, _is_sub = {}, (lambda _rel: True)                      # noqa: E731
    patterns, index = _pkg2_build_index(dirp, areas, is_submitted=_is_sub,
                                        declaration=_decl)
    mod = _format_module()
    area_set = {str(a).lower() for a in (areas or ())}
    # PKG-10: the references the operator's raw-area rule treats as carried are
    # never stripped (the reader can reach them), so the mechanical layer and the
    # report agree on what a dangling pointer is.
    _extra_roots = []
    try:
        _area_names = [str(a) for a in (areas or ())]
        # The stage's own output copy can be missing the read-only areas its
        # input BASE still carries (`sb/base` is the sandbox's hash-verified
        # input; `sb/revised` receives the editable documents first and the
        # areas only later, from backfill). The closure computed from the
        # incomplete copy has no area directory, so the PKG-10 "a parent .tex
        # inputs this file" exemption is empty and the mechanical layer deletes
        # a sentence the COMPLETED package carries (F038). Merge the base's
        # closure when it carries an area the package does not: a published or
        # assembled tree has no `base` sibling, so its scan is unchanged.
        _base_root = dirp.parent / "base"
        try:
            if _base_root.is_dir() \
                    and _base_root.resolve() != dirp.resolve() \
                    and any((_base_root / str(a)).is_dir() for a in _area_names):
                _extra_roots.append(_base_root)
        except OSError:
            _extra_roots = []
        pkg10_exc = area_reference_exceptions(
            dirp, _area_names,
            [q.relative_to(dirp).as_posix() for q in _iter_tree_files(dirp)
             if q.is_file() and _is_sub(q.relative_to(dirp).as_posix())],
            extra_roots=_extra_roots)
    except Exception:                                                 # noqa: BLE001
        _is_sub = lambda _rel: True                                   # noqa: E731
        pkg10_exc = {"closure": set(), "tex_sources": [], "media": {}}

    def _exempt_ref(ref: str) -> bool:
        # On a CORPUS strip the base's own .tex inputs resolve the target (the
        # corpus carries the area under rule 5), so nothing is deleted and the
        # rescan is clean. On the SHIPPED surface the mechanical layer still
        # leaves the sentence alone -- the author decides whether to ship the
        # file -- but the rescan reports it as an author action (rule 9).
        return pkg10_reference_exempt(
            dirp, ref, pkg10_exc, areas if shipped_surface else ())[0]

    for p in sorted(dirp.rglob("*")):
        if not p.is_file():
            continue
        if p.is_symlink():
            # A document symlink points at a file this package does not own:
            # `read_text`/`write_text` would rewrite the target. The link is
            # reported by the re-scan, never edited.
            continue
        rel = p.relative_to(dirp).as_posix()
        if rel.split("/", 1)[0].lower() in area_set or is_evidence_rel(rel):
            continue
        if not _is_sub(rel):
            # The package's own honoured README declares this file NOT
            # submitted: editing it would rewrite a file the submission never
            # carries, while the re-scan ignores it and reports clean (F226).
            continue
        if excluded_corpus_component(rel.lower(), CORPUS_EXCLUDE_TOP):
            # `work/` is the stage's own process scratch (the same exclusion
            # every delivered-content scan and corpus manifest uses). Editing it
            # destroyed working notes and reported scratch references as author
            # actions; only the bytes that ship are the pointer repair's object.
            continue
        if is_word_owner_name(p.name) or _is_aux_doc(p.name) or is_bookkeeping_name(p.name) \
                or is_non_submitted_readme_name(p.name):
            # The author's own README*.md/.txt files are never submitted: editing
            # one would rewrite the author's documentation to satisfy a submission
            # rule that does not apply to it.
            continue
        if p.name in PKG2_NEVER_EDITED_NAMES:
            # Reported (the re-scan lists it), never edited -- see the constant.
            text = read_text_bounded(p, limit=PACKAGE_TEXT_BYTES_LIMIT)
            if text is not None and pkg2_reference_spans(text, patterns, index,
                                                         exempt=_exempt_ref):
                entry = {"file": rel, "removed": [],
                         "skipped": ["the response-to-reviewers letter is the authors' "
                                     "statement: reported, never edited"]}
                report["files"].append(entry)
                report["skipped"] += 1
            continue
        ext = p.suffix.lower()
        entry = {"file": rel, "removed": [], "skipped": []}
        try:
            if ext == ".docx":
                if mod is None or not hasattr(mod, "strip_reference_sentences"):
                    entry["skipped"].append("the OOXML engine is unavailable")
                else:
                    # A UNIQUE reserved sibling (never the predictable
                    # `<name>.pkg2.tmp`): an agent-writable package could plant
                    # a symlink at the fixed name and receive the rewrite. The
                    # strip_* writers additionally write their output through a
                    # fresh O_EXCL descriptor + os.replace, so this name is not
                    # reopened by path either.
                    tmp_out = tmp_path_for(p)
                    try:
                        # 1. A local-path link the package carries (the venue
                        #    template's attachedTemplate): removed together with
                        #    its own relationship.
                        if hasattr(mod, "strip_local_path_links"):
                            link_res = mod.strip_local_path_links(p, tmp_out)
                            if link_res.get("ok") and link_res.get("removed"):
                                os.replace(tmp_out, p)
                                entry.setdefault("removed_links", []).extend(
                                    f"{r.get('part')}: {r.get('target')}"
                                    for r in link_res["removed"])
                            else:
                                if link_res.get("error"):
                                    entry["skipped"].append(f"docx link: {link_res['error']}")
                        # 2. The sentence that carries a text pointer.
                        res = mod.strip_reference_sentences(
                            p, tmp_out,
                            lambda t: pkg2_reference_spans(t, patterns, index,
                                                           exempt=_exempt_ref),
                            fact_test=sentence_carries_scientific_fact)
                        if res.get("ok") and res.get("removed"):
                            os.replace(tmp_out, p)
                            entry["removed"] = [r.get("sentence") for r in res["removed"]]
                        else:
                            if res.get("error"):
                                entry["skipped"].append(f"docx: {res['error']}")
                        # A held fact/field is a SKIP even when other sentences in
                        # the same document were removed: the reason must reach
                        # the author either way (F181).
                        entry["skipped"].extend(res.get("skipped") or [])
                    finally:
                        # A half-written `.pkg2.tmp` must never stay inside the
                        # package (it would become corpus content).
                        if tmp_out.exists():
                            tmp_out.unlink()
            elif ext in PKG2_EDITABLE_TEXT_EXTS:
                text = None
                try:
                    if p.stat().st_size > PACKAGE_TEXT_BYTES_LIMIT:
                        entry["skipped"].append("the file is too large to repair")
                    else:
                        # newline="" keeps CRLF in memory; the old universal-
                        # newline read rewrote EVERY line ending on write while
                        # reporting only the removed sentence (F44).
                        with p.open("r", encoding="utf-8", newline="") as _fh:
                            text = _fh.read()
                except (OSError, UnicodeDecodeError) as e:
                    entry["skipped"].append(f"{type(e).__name__}: {e}")
                if text is not None and mod is not None and hasattr(mod, "sentence_windows"):
                    spans = pkg2_reference_spans(
                        text, patterns, index, exempt=_exempt_ref,
                        tex=ext in (".tex", ".ltx"))
                    if spans:
                        new_text, removed, structural, held = _drop_reference_sentences_text(
                            text, spans)
                        if removed:
                            after_spans = pkg2_reference_spans(
                                new_text, patterns, index, exempt=_exempt_ref,
                                tex=ext in (".tex", ".ltx"))
                            if len(after_spans) < len(
                                    pkg2_reference_spans(text, patterns, index,
                                                         exempt=_exempt_ref,
                                                         tex=ext in (".tex", ".ltx"))):
                                write_text_atomic(p, new_text)
                                entry["removed"] = removed
                            else:
                                entry["skipped"].append(
                                    "the edit would not reduce the reference count; left to "
                                    "the author")
                        for ref in held:
                            entry["skipped"].append(
                                f"{ref!r} carries a numeric fact or another substantive claim "
                                f"and a dangling reference: the content was KEPT and the pointer "
                                f"must be rewritten in prose")
                        for ref in structural:
                            entry["skipped"].append(
                                f"{ref!r} is a document INCLUDE (a command argument or a "
                                f"link target), not prose: the author repoints it at shipped "
                                f"content or drops the include deliberately")
            elif ext in PACKAGE_TEXT_EXTS:
                # Structural text is also agent-writable and was read with an
                # unbounded `read_text`: a huge file could exhaust memory on
                # every package-producing stage and at publication.
                text = read_text_bounded(p)
                if text is None:
                    entry["skipped"].append(
                        "the structural file is over the byte budget, a symlink or "
                        "unreadable; the author repairs it")
                elif pkg2_reference_spans(text, patterns, index, exempt=_exempt_ref):
                    entry["skipped"].append(
                        "a structural file (deleting a row/key would break it); the author "
                        "repairs it")
            else:
                continue
        except Exception as e:                                        # noqa: BLE001
            entry["skipped"].append(f"{type(e).__name__}: {e}")
        if entry["removed"] or entry["skipped"] or entry.get("removed_links"):
            report["files"].append(entry)
        report["removed"] += len(entry["removed"])
        report["removed_links"] += len(entry.get("removed_links") or [])
        report["skipped"] += len(entry["skipped"])
    # `remaining` keeps the PKG-2 meaning: a pointer at material the package
    # HOLDS but the submission does not carry, which the mechanical removal could
    # not take out (a structural file, a sentence carrying a live citation
    # field, or a numeric fact held for a prose rewrite).
    # The rows this scan also reports for a name the package carries NOWHERE
    # (`PKG-3`: a script named in Methods that no file in the package matches) are
    # NOT removals the pipeline may attempt, and they must not make this repair
    # report itself "not clean" (2026-10-15: `ok` is a stage-postcheck input, and
    # an advisory name would have failed a stage that had nothing to fix). They
    # travel in their own key, and the publish-time package scan + readiness
    # report them as advisory rows.
    _scan = non_submitted_reference_rows(dirp, report["areas"],
                                         extra_roots=_extra_roots,
                                         shipped_surface=shipped_surface)
    report["remaining"] = [r for r in _scan if (r.get("rule") or "PKG-2") == "PKG-2"]
    report["advisory"] = [r for r in _scan if (r.get("rule") or "PKG-2") != "PKG-2"]
    # A submitted file that could not be READ for repair (too large, a
    # non-UTF-8 decode, unreadable) was silently absent from both the repair and
    # the re-scan, so the report said ok=True while its pointers were never
    # checked. Surface it as a named author-action row (F243).
    for _f in report["files"]:
        for _why in _f.get("skipped") or []:
            if not any(tag in _why for tag in ("too large", "UnicodeDecodeError",
                                               "byte budget", "unreadable",
                                               "PermissionError", "IsADirectoryError")):
                continue
            report["remaining"].append({
                "rule": "PKG-2", "file": _f.get("file"), "line": 0, "reference": "",
                "detail": (f"the file could not be read/repaired ({_why}); its dangling "
                           f"references were NOT checked -- repair the file (or shrink/convert "
                           f"it) and re-run"),
                "coverage_gap": True})
    report["ok"] = not report["remaining"]
    if warns is not None:
        if report["removed"]:
            warns.append(
                f"PKG-2: {report['removed']} dangling reference(s) were REMOVED from "
                f"{label}'s to-be-submitted document(s) (a to-be-submitted file may not "
                f"point at what the submission does not carry): "
                + "; ".join(f"`{f['file']}`: {len(f['removed'])} sentence(s)"
                            for f in report["files"] if f["removed"]))
        if report["removed_links"]:
            warns.append(
                f"PKG-2: {report['removed_links']} local-path link(s) (an attached Word "
                f"template pointing at somebody's own machine) were REMOVED from "
                f"{label}'s package part(s): "
                + "; ".join(f"`{f['file']}`: {len(f['removed_links'])} link(s)"
                            for f in report["files"] if f.get("removed_links")))
        _dangling = [r for r in report["remaining"] if not r.get("coverage_gap")]
        _gaps = [r for r in report["remaining"] if r.get("coverage_gap")]
        if _dangling:
            warns.append(
                f"PKG-2: {len(_dangling)} dangling reference(s) could NOT be "
                f"removed mechanically (a structural file or a sentence carrying a live "
                f"citation field): the author must repair them -- "
                + "; ".join(
                    f"{r.get('file') or '?'} line {r.get('line') or 0}: "
                    f"{r.get('reference') or ''}"
                    for r in _dangling[:4]))
        if _gaps:
            warns.append(
                f"PKG-2: {len(_gaps)} coverage gap(s): submitted file(s) could not be "
                f"scanned for non-submitted references, so their pointers remain "
                f"unchecked (a coverage gap, not a clean file): make the file "
                f"inspectable and re-run -- "
                + "; ".join(
                    f"{r.get('file') or '?'} line {r.get('line') or 0}: "
                    f"{str(r.get('detail') or 'the file could not be scanned')[:180]}"
                    for r in _gaps[:4]))
    if artifacts_dir is not None and (report["removed"] or report["removed_links"]
                                      or report["remaining"]):
        name = artifact_name or f"PKG2_{label}.json"
        _artifact_path = Path(artifacts_dir) / name
        try:
            write_json_atomic(_artifact_path, report)
        except OSError as e:
            # The removal record is the operator's audit trail: silently
            # swallowing the write left a failed `ok` with no explanation of
            # which references could not be removed (F26). Carry the failure in
            # the report AND the caller's warning list.
            _why = (f"PKG-2: the removal record for {label} could not be written to "
                    f"{_artifact_path} ({type(e).__name__}: {e}); the run record above "
                    f"still lists the removals, but the standalone audit artifact is "
                    f"missing -- fix the artifacts directory and re-run")
            report.setdefault("warnings", []).append(_why)
            if warns is not None:
                warns.append(_why)
    return report


def merge_reference_strips(*reports) -> dict:
    """Merge PKG-2 reports of the SAME attempt into one removal history.

    A second postcheck used to overwrite `rec['reference_strip']`: the first
    pass's removed sentence then looked like a session deletion and the same
    package passed once and failed the next time. Every prior removal is carried
    forward (deduplicated per file), while `remaining`/`ok` describe the LATEST
    scan.
    """
    current = None
    for report in reports:
        if isinstance(report, dict) and report:
            current = report
    if current is None:
        return {}
    files = {}
    for report in reports:
        if not isinstance(report, dict):
            continue
        for entry in report.get("files") or []:
            if not isinstance(entry, dict):
                continue
            key = str(entry.get("file") or "")
            merged = files.setdefault(
                key, {"file": key, "removed": [], "skipped": []})
            for sentence in entry.get("removed") or []:
                if sentence not in merged["removed"]:
                    merged["removed"].append(sentence)
            for reason in entry.get("skipped") or []:
                if reason not in merged["skipped"]:
                    merged["skipped"].append(reason)
            for link in entry.get("removed_links") or []:
                merged.setdefault("removed_links", [])
                if link not in merged["removed_links"]:
                    merged["removed_links"].append(link)
    out = dict(current)
    out["files"] = [files[k] for k in files]
    out["removed"] = sum(len(e.get("removed") or []) for e in files.values())
    out["removed_links"] = sum(len(e.get("removed_links") or []) for e in files.values())
    out["skipped"] = sum(len(e.get("skipped") or []) for e in files.values())
    return out


def package_front_matter_glue_rows(root: Path, limit: int = 20,
                                   areas=None) -> list:
    """FMT-X2 rows that SURVIVED the published copy's own repair.

    The mechanical half of FMT-X2 inserts the space a fused front matter lost
    (the label's colon; an address glued to the word before it when the address's
    own local part ends that word). The other shape -- `<Name><address>` fused
    inside ONE token, as in `* Correspondence:Zhen Xiezhenxie@tsinghua.edu.cn` --
    cannot be split without knowing where the name ends, so it is REPORTED here
    for the author instead of being re-spaced by guesswork. Only the front matter
    is scanned: that is where a correspondence block lives.
    """
    rows = []
    gaps = []
    mod = _format_module()
    root = Path(root)
    if mod is None or not hasattr(mod, "correspondence_glue_rows") or not root.is_dir():
        return rows
    _decl, _decl_is_submitted = declared_submission_filter(root)
    for p in _docx_files_under(root):
        # A FILE symlink is not package content (see docx_files_under /
        # copy_into): following it read an outside document into this report.
        if not p.is_file() or p.is_symlink() \
                or is_non_document_name(p.name) or _is_aux_doc(p.name):
            continue
        rel = p.relative_to(root).as_posix()
        if is_evidence_rel(rel) or not _decl_is_submitted(rel) \
                or _in_not_carried_areas(rel, areas):
            continue
        paras = _docx_paragraphs(p)
        if paras is None:
            gaps.append(f"{rel}: unreadable or unsupported DOCX")
            continue
        if not paras:
            continue
        for r in mod.correspondence_glue_rows(paras[:14], [False] * min(14, len(paras))):
            rows.append(dict(r, document=p.relative_to(root).as_posix(), stage="published"))
            if len(rows) >= limit:
                return _with_table_gaps(rows, gaps, "FMT-X2", limit)
    return _with_table_gaps(rows, gaps, "FMT-X2", limit)


# PKG-6..9 (2026-10-15): the CONTRADICTION class.
#
# The operator's result-driven audit of the two delivered packages found three
# internal contradictions that no rule could see, because every existing rule
# compares one surface against ITSELF (a legend against its figure, a reference
# against its own entry) or against the raw data -- none compares two statements
# the same submission makes about its own method, disclosure or identifiers:
#
#   * PKG-6 -- a document says the manuscript was drafted "without generative
#     AI" and, in the same section, describes running a generative-AI revision
#     workflow over it. Both packages shipped that pair (the cover letter AND
#     the methods/acknowledgements), and a reviewer read it as a disclosure
#     defect. The rule is local to ONE text (the two statements must be close),
#     so it never fires from two unrelated use sites.
#   * PKG-7 -- an identifier is DEFINED and USE-d at different lengths in the
#     same package: the Reporting Summary printed the scRNA commit as
#     `c30bc1ab52f083b5761e31bec6888d7f2fd` (35 hex) while the main text carried
#     the full 40. A truncated commit is not the commit: a reader who resolves it
#     gets no object (here it also broke the URL, which the PDF wrapped).
#   * PKG-8 -- the same statistical comparison is described with two different
#     units: the supplementary figures' caption said "pairwise comparisons used
#     606-1,989 paired cells" while Table S2's own note defined n as "the number
#     of donors whose paired differences ... enter the test" (n = 9). A reader
#     cannot tell which analysis was run.
#
# All three BLOCK the submission-readiness verdict, like PKG-5: one of the two
# statements is false (or the identifier is unusable) and only the AUTHOR can
# say which, but a package that carries the pair is not one to upload. The
# pipeline never rewrites either side -- it seeds the rows into every session's
# evidence pack so the guided-review/revise arms can repair the prose, and reports
# them in the delivered status, `readiness.findings` and the console.

# The unit names the two halves of a statistical statement can disagree about.
# Deliberately short: a unit outside this list is reported nowhere, because the
# rule has no way to know that "chips" and "libraries" are not the same thing.
STATS_UNITS = ("cells", "donors", "patients", "samples", "organoids", "mice",
               "libraries", "chips")


def _pkg_text_of_doc(p: Path) -> str:
    """The plain text of ONE deliverable document ("" when it cannot be read).

    `.docx` through the same paragraph reader every other scan uses; `.pdf`
    through `pdftotext` (the read-only external the PDF artifact scan already
    requires); a text source read as text. Anything else -- a figure, an archive,
    a data table -- has no prose to contradict, so it is skipped.

    The size caps are per FORMAT because the failure modes differ: a 4.6 MB
    manuscript `.docx` is ordinary (the CNB main text is one, and a single
    global byte cap silently skipped it -- the bug this docstring records), a
    huge PDF is where `pdftotext` gets slow, and a text source that big is not
    prose. Every cap degrades to "" -- a scan never raises out of a package.
    """
    low = p.name.lower()
    if low.endswith(".docx"):
        try:
            if p.stat().st_size > 200_000_000:
                return ""
        except OSError:
            return ""
        try:
            return "\n".join(_docx_paragraphs(p))
        except Exception:                                             # noqa: BLE001
            return ""
    if low.endswith(".pdf"):
        try:
            if p.stat().st_size > 200_000_000:
                return ""
        except OSError:
            return ""
        if not shutil.which("pdftotext"):
            return ""
        try:
            rc, out, _err = run_bounded(["pdftotext", "-layout", str(p), "-"], timeout=180)
        except (OSError, subprocess.SubprocessError, ToolOutputOverBudget):  # noqa: BLE001
            return ""
        return out.decode("utf-8", "replace") if rc == 0 else ""
    if low.endswith(PKG2_EDITABLE_TEXT_EXTS + (".bib",)):
        # `.bib` was in package_document_texts' accept-list but not in this
        # reader's dispatch, so bibliography text never reached PKG-6/7/8/9 --
        # exactly where a two-lengths identifier is most likely to hide.
        try:
            if p.stat().st_size > 8_000_000:
                return ""
            return p.read_text("utf-8", "replace")
        except OSError:
            return ""
    return ""


def package_document_texts(root: Path, limit_files: int = 25) -> list:
    """[(rel, text)] for every deliverable DOCUMENT the package carries.

    Evidence areas are skipped (the author's own provenance is never read as
    prose) and so is every non-document file -- a per-figure source-data export
    (`supplementary_source_files/*.pdf`) is a chart, not a document whose prose
    can contradict another statement, and pulling 30 of them through
    `pdftotext` bought nothing. The `limit_files` cap keeps one pathological
    package from turning `decide` into a batch job: the scanned set is sorted,
    so which documents were read is reproducible.
    """
    out = []
    gaps = []
    _unread = []
    root = Path(root)
    if not root.is_dir():
        return _DocumentTexts()
    for p in sorted(root.rglob("*")):
        # A file symlink is not package content (copy_into refuses it); reading
        # one pulled an outside file's prose into the decision report (F30).
        if p.is_symlink() or not p.is_file() or is_non_document_name(p.name) \
                or _is_aux_doc(p.name):
            continue
        rel = p.relative_to(root).as_posix()
        if is_evidence_rel(rel) or is_bookkeeping_name(p.name):
            continue
        parts = Path(rel).parts
        if "supplementary_source_files" in parts[:-1] or "source_data" in parts[:-1]:
            continue
        suffix = p.suffix.lower()
        if suffix not in (".docx", ".pdf", ".tex", ".ltx", ".md", ".markdown", ".txt",
                          ".bib", ".rst"):
            continue
        if len(out) >= limit_files:
            # The cap must be a NAMED gap, never a silent truncation: a 26th
            # submitted document was never examined, and the package's own
            # readiness block then reported a clean scan for prose it never read
            # (F162). One line per document still ahead, and it is not read.
            _unread.append(rel)
            continue
        # `_pkg_text_of_doc` returns "" for BOTH an empty document and an
        # unparseable one; distinguish them so a corrupt submitted DOCX is a
        # named gap, not a clean package (F14).
        if suffix == ".docx" and _docx_paragraphs(p) is None:
            gaps.append(f"{rel}: unreadable or unsupported DOCX")
            continue
        if suffix == ".pdf":
            _text, failure = _pdf_text_info(p)
            if failure:
                gaps.append(f"{rel}: PDF text extraction failed ({failure})")
                continue
        text = _pkg_text_of_doc(p)
        if text.strip():
            out.append((rel, text))
    for _rel in _unread:
        gaps.append(f"{_rel}: NOT read, so its prose was NOT checked (the package scan is "
                    f"capped at {limit_files} documents)")
    return _DocumentTexts(out, gaps)


# The two statement shapes PKG-6 pairs. The NON-USE sentence must carry an
# explicit negation ("without generative AI", "no AI tools were used") and the
# USE evidence must name a tool/workflow ("using our AI-based revision
# workflow", "the Codex interface", "DeepSeek"). Either alone is ordinary prose.
AI_NONUSE_RE = re.compile(
    r"(?i)\b(?:without|no|never|did\s+not|not\s+(?:a|an|any))\b[^.;\n]{0,60}?"
    r"\b(?:generative\s+AI|AI\s+tools?|AI\s+assistance|large\s+language\s+models?|"
    r"LLMs?|machine[- ]generated\s+(?:text|content)|automated\s+writing)\b")
# A SCOPED denial is not the defect: "no AI tools were used for the statistical
# analysis" is a true, useful statement that can sit beside an AI WRITING
# disclosure without contradicting it. Only a denial with no scope attached is
# paired (the shipped shape: "drafted this manuscript without generative AI,
# except ..."). The scope test looks at the clause between the negation and the
# AI word, and at the 40 characters after it.
AI_NONUSE_SCOPE_RE = re.compile(
    r"(?i)\bfor\s+(?:the\s+)?(?:statistic|analys|analysis|figure|figures|table|"
    r"tables|data|image|images|code|programming|writing\s+the\s+code|"
    r"literature|language\s+edit|copy\s?edit)\w*"
    r"|\bto\s+(?:generate|analy[sz]e|process|run|compute|plot)\b"
    # `without AI assistance` directly followed by WHAT the assistance was not
    # used for ("... for the figures", ": the figures", "in the figures").
    r"|\b(?:figures?|tables?|panels?|plots?|images?|statistical\s+analysis)\b"
    r"[^.;\n]{0,24}\b(?:were|was|are|is)\b")
# An ARTIFACT-scoped denial: the AI was not used for one DRAFT/VERSION of the
# work ("the initial draft was prepared without generative AI", "an earlier
# version ... hand-written"). The naive reading took any denial as a claim
# about the whole manuscript, which would flag the very sentence the fix for the
# shipped defect produces -- this rule must stay quiet on its own advice.
AI_NONUSE_ARTIFACT_SCOPE_RE = re.compile(
    r"(?i)\b(?:initial|first|original|early|earlier|previous|prior|preliminary|"
    r"pre-?AI)\s+(?:drafts?|versions?|manuscript|text|submission)\b")
AI_USE_RE = re.compile(
    r"(?i)\b(?:generative[- ]AI|AI-based|AI-assisted|AI-driven)\b[^.;\n]{0,40}?"
    r"\b(?:workflow|pipeline|tool|model|assistant|interface|revision)\b"
    r"|\b(?:used|using|employed|applied|ran|ran\s+the)\b[^.;\n]{0,60}?"
    r"\b(?:ChatGPT|GPT-[0-9]|Claude|Gemini|Copilot|Codex|DeepSeek|GLM-|Llama|Mistral|"
    r"Qwen)\b"
    r"|\b(?:ChatGPT|GPT-[0-9]|Claude|Gemini|Copilot|Codex|DeepSeek|GLM-)\b"
    r"[^.;\n]{0,40}?\b(?:to|for)\s+(?:refine|revise|draft|edit|rewrite|polish)\b")


def _pkg_same_sentence(text: str, a: int, b: int) -> bool:
    """True when two character offsets lie inside ONE sentence of `text`.

    A raw 40-character distance is not a clause boundary: "We drafted this
    manuscript without generative AI. Later we used ChatGPT to refine the text."
    starts the AI-use clause 32 characters after the denial, so the two
    statements were treated as one clause and the contradiction was dropped
    (F165). The repo's own sentence splitter is used when it is available, with
    a terminator test as the fallback, so a use inside the denial's own sentence
    (a negated "did not use ChatGPT to draft") is still skipped.
    """
    lo, hi = (a, b) if a <= b else (b, a)
    mod = _format_module()
    if mod is not None and hasattr(mod, "sentence_spans"):
        try:
            return any(s <= lo and hi <= e for s, e in mod.sentence_spans(text))
        except Exception:                                             # noqa: BLE001
            pass
    return not re.search(r"[.!?][\"')\]]?\s", text[lo:hi])


def ai_disclosure_contradiction_rows(texts, limit: int = 6) -> list:
    """PKG-6: one text both denies and describes generative-AI use."""
    rows = []
    for rel, text in texts:
        nonuse, use = None, None
        for m in AI_NONUSE_RE.finditer(text):
            window = text[max(0, m.start() - 60):m.end() + 60]
            if AI_NONUSE_SCOPE_RE.search(window) or AI_NONUSE_ARTIFACT_SCOPE_RE.search(window):
                continue                      # a scoped denial, not a blanket one
            nonuse = (m, " ".join(text[max(0, m.start() - 10):m.end() + 10].split()))
            break
        if nonuse is None:
            continue
        for m in AI_USE_RE.finditer(text):
            if _pkg_same_sentence(text, nonuse[0].start(), m.start()):
                continue                      # the denying sentence's own clause
            use = (m, " ".join(text[max(0, m.start() - 10):m.end() + 10].split()))
            break
        if use is None:
            continue
        rows.append({
            "rule": "PKG-6", "severity": "high", "file": rel, "line": 1,
            "evidence": (f"the same document both denies and describes AI use: "
                         f"{nonuse[1]!r} ... {use[1]!r}"),
            "detail": "this document says the manuscript was produced WITHOUT "
                      "generative AI and, in the same text, describes running a "
                      "generative-AI workflow (or names the tool/model) over it. A "
                      "journal that requires AI disclosure reads the denial as a "
                      "false statement -- rewrite the denial so it says what the "
                      "AI was and was not used for (the design, the analysis, or "
                      "the writing), and keep the two statements consistent.",
            "fix": "manual"})
        if len(rows) >= limit:
            break
    return rows


def truncated_identifier_rows(texts, limit: int = 8) -> list:
    """PKG-7: an identifier is written at two lengths in one package.

    Only a STRICT PREFIX relation counts (`c30bc1ab...2fd` vs the full
    `c30bc1ab...2fdc9ddb`): that is what makes one surface's value provably the
    other's truncated form rather than a different object. Short hex-like tokens
    are skipped -- a token-looking run is a legitimate abbreviation, and the pipeline
    would drown in them.
    """
    runs = []
    # `[0-9a-fA-F]`: a PDF (or a LaTeX source) that prints the identifier in
    # CAPS is the same identifier, and the scan used to go silent on it. The
    # prefix relation is compared case-insensitively; the evidence keeps the
    # document's own spelling.
    for rel, text in texts:
        for m in re.finditer(r"[0-9a-fA-F]{20,64}", text):
            runs.append((rel, m.group(0), m.group(0).lower()))
    by_value = {}
    for rel, tok, low in runs:
        by_value.setdefault(low, {"files": set(), "spellings": set()})
        by_value[low]["files"].add(rel)
        by_value[low]["spellings"].add(tok)
    rows, seen = [], set()
    for short in sorted(by_value, key=len):
        if len(short) < 12:
            continue
        for long, long_info in by_value.items():
            long_files = long_info["files"]
            if long == short or not long.startswith(short):
                continue
            short_info = by_value[short]
            if long_files == short_info["files"]:
                continue                      # same surface, both spellings
            key = (short, long)
            if key in seen:
                continue
            seen.add(key)
            rows.append({
                "rule": "PKG-7", "severity": "medium",
                "file": sorted(short_info["files"])[0], "line": 1,
                "evidence": (f"{sorted(short_info['spellings'])[0]!r} ({len(short)} hex) in "
                             f"{sorted(short_info['files'])[0]} is a prefix of the "
                             f"{len(long)}-hex value carried in "
                             f"{sorted(long_files)[0]}"),
                "detail": "one identifier is written at two lengths in this "
                          "package: a reader who resolves the short one gets no "
                          "object (a truncated commit hash, an accession, a DOI). "
                          "Print the identifier at the length the PRODUCER uses "
                          "everywhere.",
                "fix": "manual"})
            if len(rows) >= limit:
                return rows
    return rows


STATS_UNIT_DEF_RE = re.compile(
    r"(?i)\bn\s+is\s+(?:the\s+)?(?:effective\s+)?(?:sample\s+size|number|count)"
    r"[^.\n]{0,80}?\b(" + "|".join(STATS_UNITS) + r")\b")
STATS_UNIT_PAIRED_RE = re.compile(
    r"(?i)\b(?:pairwise\s+comparisons?|paired\s+tests?)\b[^.\n]{0,80}?"
    r"\b(?:paired\s+)?(" + "|".join(STATS_UNITS) + r")\b")
STATS_UNIT_N_RE = re.compile(r"(?i)\bn\s*=\s*[\d,]+")


def unit_of_analysis_rows(texts, limit: int = 6) -> list:
    """PKG-8: the same comparison is described with two different units.

    The shape is a figure caption that states the sample size and calls it one
    unit ("pairwise comparisons used 606-1,989 paired CELLS"), while the table
    the values come from declares n over another ("n is ... the number of DONORS
    whose paired differences ... enter the test"). Both halves are required, and
    the unit words must come from the short list above, so a caption that merely
    counts something the table never characterizes stays silent.
    """
    declared, claimed = [], []
    for rel, text in texts:
        for m in STATS_UNIT_DEF_RE.finditer(text):
            declared.append((rel, m.group(1).lower(),
                             " ".join(text[max(0, m.start() - 20):m.end() + 20].split())))
        for m in STATS_UNIT_PAIRED_RE.finditer(text):
            window = text[max(0, m.start() - 160):m.end() + 40]
            # A bare number/range immediately before the unit is a sample-size
            # claim too: the rule's own motivating caption says "used 606-1,989
            # paired cells", with no "n =" (F248).
            _before = text[max(0, m.start() - 60):m.start()]
            if not STATS_UNIT_N_RE.search(window) \
                    and not re.search(r"\d[\d,]*(?:\s*[-\u2013]\s*\d[\d,]*)?",
                                      m.group(0)):
                continue                      # a caption with no sample-size claim
            claimed.append((rel, m.group(1).lower(), " ".join(window.split())))
    rows = []
    seen = set()
    for crel, cunit, cwin in claimed:
        # A caption unit the package DOES define is not a contradiction: the
        # package may state two units (one per experiment, exactly as the
        # shipped methods do) and the caption's own unit is the supported one.
        # Without this test the pairing below fired on the first DIFFERENT
        # declaration it met and never looked for a matching one, so a package
        # that says "n is the number of cells" beside the caption's "paired
        # cells" (and, elsewhere, "n is the number of mice") was reported as
        # inconsistent -- a blocking row on a correct package.
        if any(dunit == cunit for _drel, dunit, _dwin in declared):
            continue
        # ONE row per (document, caption unit, declared unit): the captions of
        # S1-S22 are the SAME sentence repeated once per figure (22 occurrences
        # in the shipped supplement), and a report that lists one defect 22
        # times buries the other rows.
        if (crel, cunit) in seen:
            continue
        for drel, dunit, dwin in declared:
            if cunit == dunit:
                continue
            seen.add((crel, cunit))
            rows.append({
                "rule": "PKG-8", "severity": "medium", "file": crel, "line": 1,
                "evidence": (f"a caption states a sample size in {cunit!r} "
                             f"({cwin[-150:]!r}) while {drel} defines n in "
                             f"{dunit!r} ({dwin!r})"),
                "detail": "the same comparison is described with two different "
                          "units of analysis: the caption's sample size counts "
                          f"{cunit!r} but the table's own note says the test ran "
                          f"over {dunit!r}. A reader cannot tell which analysis "
                          "produced the values -- make the caption state the unit "
                          "the test used.",
                "fix": "manual"})
            if len(rows) >= limit:
                return rows
            break
    return rows


# PKG-9 (2026-10-15): a table names a model TOOL and an AFFINITY quantity that
# the prose never connects. The shipped case: MMH2's comparison table labelled
# `MMP_aff` "Affinity (IC50) percentile" -- "Percentile rank of the predicted
# IC50 of the pMHC pair (MixMHCpred)" -- while the Methods define the same
# column as "the percentile rank of the MixMHCpred score against a
# length- and allotype-matched background of random peptides". MixMHCpred does
# not emit an IC50, and the two descriptions cannot both be right about what
# the column is. NetMHCpan's row is the CONTROL: it carries the same claim and
# IS supported, because the prose names NetMHCpan and IC50 in the same
# sentence. The rule therefore requires BOTH halves -- a tool+metric claim in a
# table row, and NO prose sentence naming that tool within reach of that metric
# -- so it stays silent on the well-defined columns it must not touch.
AFFINITY_METRIC_RE = re.compile(
    r"(?i)\b(IC50|Kd|KD|dissociation constant|half-maximal inhibitory concentration)\b")
# The tool of an affinity claim is the word in the DETAIL's parentheses -- the
# table column that names the model the value comes from. Column ids
# (`MixMHCpred_aff`), architecture labels (`PWM-derived`) and the value's own
# row id (`MMP_aff`) are NOT tools, and pairing them produced six rows for one
# defect before this was narrowed.
AFFINITY_TOOL_RE = re.compile(r"\(([A-Za-z][A-Za-z0-9 .+_-]{2,40})\)")

# PKG-9 must run on every installation: the pipeline is documented as
# standard-library only, and python-docx was an undeclared optional import that
# made this check silently return no rows (see README.md "Requirements"). The
# DOCX readers below use the same zip/XML path as `_docx_paragraphs`.
DOCX_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _docx_body(path: Path):
    """The `<w:body>` element of one DOCX, or None when it cannot be parsed."""
    try:
        with zipfile.ZipFile(path) as z:
            data = _docx_xml_part(z, "word/document.xml")
        if data is None:
            return None
        root = ET.fromstring(data)
    except (OSError, KeyError, zipfile.BadZipFile, ET.ParseError, RuntimeError,
            NotImplementedError):
        return None
    return root.find(DOCX_W_NS + "body")


def _docx_paragraph_text(paragraph) -> str:
    """The text of one `<w:p>` AS WORD RENDERS IT.

    Uses the shared visibility-aware walker: one AlternateContent branch,
    hidden (`w:vanish`) runs skipped, nested paragraphs excluded. The old
    `paragraph.iter()` read both Choice and Fallback and read hidden text, so a
    deleted table sentence could be hidden instead of restored and still pass
    the content gate (F088).
    """
    parts = []
    for node in _docx_visible_nodes(paragraph):
        if node.tag in (DOCX_W_NS + "br", DOCX_W_NS + "cr", DOCX_W_NS + "tab"):
            parts.append("\n")
        elif node.tag == DOCX_W_NS + "noBreakHyphen":
            # Same rendering as `_docx_paragraphs`: dropping the hyphen fused
            # `ten<w:noBreakHyphen/>year` into "tenyear" in the table-row text
            # while the word/paragraph reader counted a hyphen (F15).
            parts.append("-")
        elif node.tag == DOCX_W_NS + "sym":
            parts.append("\ufffd")
        elif node.tag == DOCX_W_NS + "t":
            parts.append(node.text or "")
    return "".join(parts)


def _docx_table_rows(path: Path) -> list:
    """The table rows of ONE docx as `"cell | cell"` strings ([] on any failure).

    Body-level tables only, like python-docx's `doc.tables`; a nested table is
    part of its parent cell's text and is not a second top-level table.
    """
    body = _docx_body(path)
    if body is None:
        return []
    out = []
    try:
        for table in body.findall(DOCX_W_NS + "tbl"):
            for row in table.findall(DOCX_W_NS + "tr"):
                cells = []
                for cell in row.findall(DOCX_W_NS + "tc"):
                    texts = [_docx_paragraph_text(p).strip()
                             for p in cell.findall(DOCX_W_NS + "p")]
                    cells.append("\n".join(t for t in texts if t).strip())
                if any(cells):
                    out.append(" | ".join(cells))
    except Exception:                                          # noqa: BLE001
        return out
    return out


def _docx_prose_text(path: Path) -> str:
    """The BODY paragraphs of one docx, table cells excluded ("" on failure).

    `_docx_paragraphs` returns every `<w:p>`, which is what the formatting and
    placeholder scans want (a cell's text is part of the document a reader
    sees). A rule that compares a TABLE's claim against the prose that must
    support it needs the other set: the body's OWN direct paragraphs, exactly
    the set python-docx's `doc.paragraphs` returned.
    """
    body = _docx_body(path)
    if body is None:
        return ""
    return "\n".join(_docx_paragraph_text(p)
                     for p in body.findall(DOCX_W_NS + "p"))


def affinity_definition_rows(root: Path, limit: int = 8) -> list:
    """PKG-9: a table's affinity claim for a tool the prose never says it of."""
    root = Path(root)
    if not root.is_dir():
        return []
    # The SUPPORTING prose must be prose: `_docx_paragraphs` walks EVERY
    # `<w:p>` (table cells included), and a table that says "Affinity (IC50)
    # percentile ... (MixMHCpred)" was therefore read as the sentence that
    # defines the column -- the first cut of this rule reported nothing on the
    # very package it was written for.
    prose_parts = []
    _doc_texts = package_document_texts(root)
    _read_rels = {str(_rel) for _rel, _text in _doc_texts}
    for _rel, text in _doc_texts:
        if _rel.lower().endswith(".docx"):
            prose_parts.append(_docx_prose_text(Path(root) / _rel))
        else:
            prose_parts.append(text)
    prose = "\n".join(p for p in prose_parts if p)
    rows = []
    for p in _docx_files_under(root):
        # A FILE symlink is not package content (see docx_files_under /
        # copy_into): following it read an outside document into this report.
        if not p.is_file() or p.is_symlink() \
                or is_non_document_name(p.name) or _is_aux_doc(p.name):
            continue
        rel = p.relative_to(root).as_posix()
        if is_evidence_rel(rel):
            continue
        if rel not in _read_rels:
            # package_document_texts() stops at its file cap; scanning a table
            # whose prose was never read judged it "unsupported" by construction
            # (F236). Both sides must cover the same documents.
            continue
        table_rows = _docx_table_rows(p)
        # (tool, the row that names it) for every row that pairs a tool with an
        # affinity quantity. ONE entry per tool, so the evidence quotes a row
        # that really carries the claim.
        claimed = {}
        for rowtext in table_rows:
            if not AFFINITY_METRIC_RE.search(rowtext):
                continue
            for cell in rowtext.split("|"):
                for tm in AFFINITY_TOOL_RE.finditer(cell):
                    cand = tm.group(1).strip()
                    if cand[:1].isupper():
                        # Record the claim even when the prose NEVER names the
                        # tool: that is the strongest form of PKG-9, and the
                        # old prose pre-filter skipped exactly it (F091). The
                        # sentence-support loop below decides support.
                        claimed.setdefault(cand, rowtext)
        # SUPPORT means one SENTENCE that names the tool and the quantity
        # together -- the shipped control is "NetMHCpan-predicted half-maximal
        # inhibitory concentration (IC50) exceeds 10,000 nM". A character
        # window instead of a sentence boundary read the table's own cell (it
        # lands in the paragraph stream) and two unrelated paragraphs as
        # support, which is how the first cut of this rule found nothing.
        sentences = re.split(r"(?<=[.;])\s+", prose)
        for tool, claim_row in sorted(claimed.items()):
            supported = False
            for s in sentences:
                if re.search(re.escape(tool), s) and AFFINITY_METRIC_RE.search(s):
                    supported = True
                    break
            if supported:
                continue
            claim_metric = AFFINITY_METRIC_RE.search(claim_row).group(1)
            rows.append({
                "rule": "PKG-9", "severity": "medium", "file": rel, "line": 1,
                "evidence": (f"the table row {claim_row[:120]!r} states an affinity "
                             f"output ({claim_metric!r}) for {tool!r}, and no sentence "
                             f"in this package names {tool!r} near that metric"),
                "detail": "a table defines a quantity as the tool's AFFINITY output "
                          "(an IC50 or a Kd) while the prose that defines the same "
                          "column never connects that tool to that quantity. One of "
                          "the two is wrong: either the prose is missing the "
                          "definition, or the table names an output the tool does "
                          "not produce (a rank or a score is not an IC50).",
                "fix": "manual"})
            if len(rows) >= limit:
                return rows
    return rows


def package_contradiction_rows(root: Path, texts=None, limit: int = 20) -> list:
    """PKG-6..9 over one package: statements that contradict each other.

    The global cap is filled FAIRLY across the four detectors (round-robin),
    not by truncating their concatenation: one detector that filled the limit
    used to hide every later PKG class completely (F89).
    """
    if texts is None:
        texts = package_document_texts(Path(root))
    classes = [ai_disclosure_contradiction_rows(texts, limit=limit),
               truncated_identifier_rows(texts, limit=limit),
               unit_of_analysis_rows(texts, limit=limit),
               affinity_definition_rows(Path(root), limit=limit)]
    rows, index = [], 0
    while len(rows) < limit and any(index < len(group) for group in classes):
        for group in classes:
            if index < len(group) and len(rows) < limit:
                rows.append(group[index])
        index += 1
    return _with_table_gaps(rows, getattr(texts, "gaps", None) or (), "PKG-6..9", limit)


# PKG-4 (2026-10-15): a display item the submission CITES (and often legends)
# but carries nowhere. The operator's report was exactly this: "Figure S3 is
# cited and has a legend, but it is not in the submission -- `figS3.png` is
# under `code/out/`, which is not submitted, and the supplementary Word file
# does not embed it." A cited figure the reader cannot see is not a nuance of
# packaging: Results and the supplement both point at it. Advisory, not a
# blocker: whether the fix is to ship the figure, embed it in the supplement, or
# drop the citation is the author's call -- but the DELIVERED status must say it.
PKG4_FIGURE_CITE_RE = re.compile(
    r"(?i)\b(?P<kw>fig(?:ure)?s?\.?|supplementary\s+fig(?:ure)?s?\.?)\s*"
    # A LIST after a PLURAL keyword is still one citation group: "Figures 2, 4
    # and S2" cites three items, and the old single-label capture saw only 2.
    # A singular "Fig. 2, 3 clusters" is a fig reference followed by a count,
    # not a list, so the caller passes the keyword's plurality to the splitter.
    # The token pattern consumes a panel letter but not an ordinal suffix, and
    # refuses a digit continuation or a thousands grouping ("Figure 2 and 3,000
    # cells" must not yield labels 3 and 000).
    r"(?P<labels>(?:S?\d+(?!(?:st|nd|rd|th)\b)(?!\d)(?!,\d{3}(?!\d))[a-z]?)"
    r"(?:\s*(?:,|and|&|;|\u2013|\u2014|-|to)\s*S?\d+(?!(?:st|nd|rd|th)\b)(?!\d)"
    r"(?!,\d{3}(?!\d))[a-z]?)*)")


def _pkg4_cited_labels(expr: str, plural: bool = True) -> list:
    """The figure labels one citation expression names, in written order.

    Comma/and lists yield each token; a same-prefix numeric range expands
    ("Figures 2-4" cites 2, 3 and 4), capped so a typo cannot enumerate a
    thousand labels. A hyphen, an en dash, an em dash (Word's autocorrect)
    and a spelled-out "to" all delimit the range: an em-dash row cited only
    its endpoints, so the interior figure was never checked (F81). A
    comma-separated token is a LIST item only when the
    keyword is plural or another separator follows it: "Fig. 2, 3 clusters"
    is a citation of Figure 2 followed by the count 3, not a two-item list.
    """
    out = []
    # The documented contract includes the keyword-bearing example
    # ("Figures 2-4" cites 2, 3 and 4); the production caller strips the
    # keyword, but the helper itself did not, so its public contract and test
    # surface disagreed (F22, 2026-11-23).
    expr = re.sub(r"(?i)^\s*(?:supplementary\s+)?(?:figures?|figs?\.?)(?=\s|$)\s*",
                  "", str(expr or ""))
    # Keep the separators so a comma can be told apart from "and"/"&"/";".
    parts = re.split(r"\s*(,|and\b|&|;)\s*", expr, flags=re.I)
    for i in range(0, len(parts), 2):
        token = parts[i].strip()
        if not token:
            continue
        sep = parts[i - 1].strip().lower() if i else ""
        next_sep = parts[i + 1].strip().lower() if i + 1 < len(parts) else ""
        if sep == "," and not plural and not next_sep:
            continue
        m = re.fullmatch(
            r"(?i)(S?)(\d+)[a-z]?(?:\s*[\u2013\u2014-]\s*|\s+to\s+)(S?)(\d+)[a-z]?", token)
        if m and m.group(1).lower() == m.group(3).lower():
            # A 5000-digit endpoint passes the regex and raised ValueError in
            # int(); it is a malformed label, not a figure range.
            if len(m.group(2)) > 18 or len(m.group(4)) > 18:
                continue
            lo, hi = int(m.group(2)), int(m.group(4))
            if lo <= hi and hi - lo <= 50:
                out.extend(f"{(m.group(1) or '').lower()}{n}" for n in range(lo, hi + 1))
                continue
        out.extend((m.group(1) + (m.group(2) or "")).lower() for m in re.finditer(
            r"(?i)(S?\d+)(?!(?:st|nd|rd|th)\b)([a-z]?)", token))
    return list(dict.fromkeys(out))
PKG4_FIGURE_FILE_RE = re.compile(r"(?i)(?:^|[^a-z0-9])(?:supp(?:lementary)?[ _-]?)?"
                                 r"(?:fig(?:ure)?\.?[ _-]?)(S?\d+[a-z]?)(?![0-9])")
PKG4_FIGURE_EXTS = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".eps", ".svg", ".pdf",
                    ".ai", ".ppt", ".pptx")


def package_display_item_rows(root: Path, areas=None, limit: int = 20) -> list:
    """PKG-4: cited figures the published package does not carry.

    The inventory side is NAME-based on purpose: a submission names its figure
    files (`figures/FigureS1.png`, `figS3.png`, `Figure_S3.pdf`), and the label
    that comes out of the name is compared with the labels the documents cite.
    A label with no file is reported with what the package DOES hold (a
    same-labelled file inside a not-carried area, i.e. the exact shape the
    operator reported), so the author sees both the gap and where the figure
    actually lives.
    """
    rows = []
    root = Path(root)
    if not root.is_dir():
        return rows
    areas = [str(a).lower() for a in (areas or submission_not_carried_areas_plain())]
    _decl, is_submitted = declared_submission_filter(root)
    carried_labels, absent_labels = set(), {}
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.is_symlink() or is_non_document_name(p.name):
            # A symlinked figure file is not package-carried artwork (F31).
            continue
        if p.suffix.lower() not in PKG4_FIGURE_EXTS:
            continue
        if is_evidence_rel(p.relative_to(root).as_posix()):
            continue
        m = PKG4_FIGURE_FILE_RE.search(p.name)
        if not m:
            continue
        label = m.group(1).lower()
        rel = p.relative_to(root).as_posix()
        if rel.split("/", 1)[0].lower() in areas:
            absent_labels.setdefault(label, []).append(rel)
        elif is_submitted(rel):
            carried_labels.add(label)
        else:
            # Carried by the package, but the declared submission set leaves it
            # out: for a reader of the submission it is as unreachable as an area
            # file, so the row names it too.
            absent_labels.setdefault(label, []).append(rel)
    if not carried_labels and not absent_labels:
        # No figure FILE carries a label: this package embeds its artwork in the
        # documents themselves (the CopyNumBench main text carries five images
        # and no `Figure*.png`), so a name-based check has nothing to compare
        # against -- every citation would read as missing. This is a COVERAGE
        # GAP, never a clean scan: one advisory row says PKG-4 was not
        # evaluated, so an empty row list cannot read as "no missing figure"
        # (F90).
        rows.append({
            "rule": "PKG-4", "file": "", "line": 0, "reference": "",
            "gap": True, "advisory": True,
            "detail": ("PKG-4 was NOT evaluated: the package carries no figure FILE with a "
                       "name label, so there is nothing to compare the documents' citations "
                       "against. Artwork embedded in the documents is not covered by this "
                       "name-based inventory -- open the package and check the cited display "
                       "items by hand")})
        return rows
    cited = {}
    doc_rels = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.is_symlink() \
                or is_non_document_name(p.name) or _is_aux_doc(p.name):
            continue
        rel = p.relative_to(root).as_posix()
        if rel.split("/", 1)[0].lower() in areas or is_evidence_rel(rel):
            continue
        if is_bookkeeping_name(p.name) or is_non_submitted_readme_name(p.name):
            continue
        if not is_submitted(rel):
            continue
        if p.suffix.lower() == ".docx":
            lines = _docx_paragraphs(p)
            if lines is None:
                # An unparsable DOCX contributes no citations; that is a
                # COVERAGE GAP, never a clean "no cited item is missing" (F095).
                rows.append({
                    "rule": "PKG-4", "severity": "low", "fix": "none", "file": rel,
                    "line": 0, "gap": True, "advisory": True,
                    "detail": (f"{rel}: the DOCX could not be parsed, so the display items "
                               f"it cites were NOT checked against the package; open it "
                               f"and check the cited figures by hand")})
                continue
            doc_rels.append(rel)
        elif p.suffix.lower() == ".pdf":
            # A PDF-only submission used to contribute NO cited labels while
            # any figure file existed, so PKG-4 read clean with no gap (F040).
            lines = _pdf_text(p).splitlines()
            if not lines:
                rows.append({
                    "rule": "PKG-4", "severity": "low", "fix": "none", "file": rel,
                    "line": 0, "gap": True, "advisory": True,
                    "detail": (f"{rel}: the submitted PDF could not be converted to text "
                               f"(pdftotext unavailable or a scanned PDF), so the display "
                               f"items it cites were NOT checked against the package; "
                               f"open it and check the cited figures by hand")})
                continue
        elif p.suffix.lower() in PACKAGE_TEXT_EXTS:
            try:
                if p.stat().st_size > PACKAGE_TEXT_BYTES_LIMIT:
                    # Same cap the PKG-2 scan applies, but skipping it silently
                    # made PKG-4 read clean for a submission whose only prose was
                    # never scanned. Name the coverage gap, as the PDF/DOCX
                    # unreadable paths do.
                    rows.append({
                        "rule": "PKG-4", "severity": "low", "fix": "none", "file": rel,
                        "line": 0, "gap": True, "advisory": True,
                        "detail": (f"{rel}: {p.stat().st_size} bytes exceeds the "
                                   f"{PACKAGE_TEXT_BYTES_LIMIT}-byte text scan limit, so "
                                   f"the display items it cites were NOT checked against "
                                   f"the package; open it and check the cited figures by "
                                   f"hand")})
                    continue
                lines = p.read_text("utf-8", "replace").splitlines()
            except OSError as e:
                rows.append({
                    "rule": "PKG-4", "severity": "low", "fix": "none", "file": rel,
                    "line": 0, "gap": True, "advisory": True,
                    "detail": (f"{rel}: the submitted text could not be read "
                               f"({type(e).__name__}: {e}), so the display items it cites "
                               f"were NOT checked against the package; open it and check "
                               f"the cited figures by hand")})
                continue
        else:
            continue
        for i, line in enumerate(lines or [], 1):
            for m in PKG4_FIGURE_CITE_RE.finditer(line):
                plural = bool(re.search(r"(?i)fig(?:ure)?s\.?$", m.group("kw").strip()))
                for label in _pkg4_cited_labels(m.group("labels"), plural=plural):
                    cited.setdefault(label, (rel, i, m.group(0)))
    # A cited figure can be EMBEDDED in the document (the CopyNumBench shape:
    # five images inside the main text and no `Figure*.png`). A name-based
    # inventory cannot map an embedded image to a citation label, but it must
    # not assert the document does not embed the item (F096).
    embedded = sum(len(v) for v in embedded_media_digests(root, doc_rels).values()) \
        if cited and doc_rels else 0
    for label, (rel, line, text) in sorted(cited.items()):
        if label in carried_labels:
            continue
        where = absent_labels.get(label) or []
        detail = (f"this document cites {text!r}, and the submission carries no figure file for "
                  f"that item")
        if where:
            detail += (f" -- the package holds it only as "
                       + ", ".join(f"`{w}`" for w in where[:3])
                       + ", in an area the submission does not carry")
        elif embedded:
            detail += (f" (no file of that name exists anywhere in the package; "
                       f"{embedded} image part(s) ARE embedded in the submitted "
                       f"document(s), and a name-based check cannot map an embedded image "
                       f"to a citation label, so confirm by hand that this cited item is "
                       f"one of them)")
        else:
            detail += (" (no file of that name exists anywhere in the package, and the "
                       "document does not embed it)")
        detail += (". A reader following the citation finds nothing: ship the figure, embed it "
                   "in the document that legends it, or drop the citation")
        rows.append({"rule": "PKG-4", "severity": "advisory", "file": rel, "line": line,
                     "reference": text, "resolves_to": where[:3], "detail": detail,
                     "fix": "manual"})
        if len(rows) >= limit:
            break
    return rows[:limit]


# FRONT-MATTER GAPS (2026-10-15): a rule the venue profile does NOT state is not
# invented by this pipeline (AGENTS.md rule 3) -- so the two things an editor
# looks for on a title page that this rule set cannot check are COUNTED AND
# NAMED instead. The operator's audit of the CopyNumBench package reported "the
# title page still has no article type (Article, Analysis, Resource, or
# otherwise)"; the profile's `article_types` table records which type the run is
# for, and the delivered status can say that the title page does not print it,
# without claiming the venue requires it.
def front_matter_gap_rows(ctx: Ctx, root: Path, limit: int = 8) -> list:
    """Rows for title-page facts the RECORDED rule set cannot check."""
    rows = []
    root = Path(root)
    if not root.is_dir():
        return rows
    profile = venue_profile_of(ctx, required=False)
    label = ""
    try:
        label = str(getattr(profile, "article_type", "") or "")
    except Exception:                                                 # noqa: BLE001
        label = ""
    if not label:
        return rows
    _decl, _decl_is_submitted = declared_submission_filter(root)
    _areas = submission_not_carried_areas(ctx)
    gaps = []
    for p in _docx_files_under(root):
        # A FILE symlink is not package content (see docx_files_under /
        # copy_into): following it read an outside document into this report.
        if not p.is_file() or p.is_symlink() \
                or is_non_document_name(p.name) or _is_aux_doc(p.name):
            continue
        rel = p.relative_to(root).as_posix()
        if is_evidence_rel(rel) or not _decl_is_submitted(rel) \
                or _in_not_carried_areas(rel, _areas) \
                or docx_document_role(p.name) != "main":
            continue
        paras = _docx_paragraphs(p)
        if paras is None:
            gaps.append(f"{rel}: unreadable or unsupported DOCX")
            continue
        head = "\n".join(paras[:12])
        if label.lower() in head.lower():
            continue
        rows.append({
            "rule": "FMT-TP1", "severity": "advisory", "file": rel, "line": 1,
            "reference": label,
            "detail": (f"the title page (the first {min(12, len(paras))} paragraph(s) of {rel}) "
                       f"does not name the content type `{label}` this run is configured for. "
                       f"The venue profile records the type's limits but states NO rule that the "
                       f"type must be printed on the title page, so this is reported as a GAP, "
                       f"not as a requirement: confirm it with the journal's own guidelines "
                       f"before submission"),
            "fix": "manual"})
        if len(rows) >= limit:
            break
    return _with_table_gaps(rows, gaps, "FMT-TP1", limit)


# PKG-5 (2026-10-15): two SHIPPED surfaces attribute one display item to
# different tools. The operator's second audit found it in the delivered
# NeoHeteroclitic package: the resources table says "Matplotlib, seaborn
# (Figures 2, 4 and S2)" while Figure S2's own legend ends "Created with
# BioRender.com" (and the BioRender row claims "Figures 1 and S2"), so the
# matplotlib/seaborn row also steals the credit for the data figure that the
# code actually produced (Figure S3). Neither a per-document scan nor M31 can
# see it: the contradiction lives BETWEEN a table row and another document's
# legend, and it is mechanical once both sides are parsed.
PKG5_TOOL_ROW_RE = re.compile(r"^(?P<tools>[^()]{2,90}?)\((?P<items>[^)]{2,140})\)\s*$")
PKG5_ITEM_LIST_RE = re.compile(
    r"(?i)\b(fig(?:ure)?s?|tables?)\.?\s*"
    r"((?:S?\d+[a-z]?)(?:\s*(?:,|and|&|;|\u2013|-)\s*S?\d+[a-z]?)*)")
PKG5_LABEL_RE = re.compile(r"(?i)^\s*(fig(?:ure)?s?|tables?)\.?\s*(S?\d+)\b")
# `Created with BioRender.com`, `plotted with matplotlib`, `made in R` ... The
# captured name must START with a capital (or a digit-led product like `R 4.4`):
# otherwise an ordinary participle matches ("variants generated by substituting
# ...", "values are plotted with 10,000 bootstrap resamples") and every legend
# would attribute its figure to prose.
# The VERB half is case-insensitive, the NAME half is NOT: `[A-Z]` inside a
# `(?i)` pattern matches lowercase too, and that made every legend "attribute"
# its figure to the prose after it ("variants generated by substituting MHC-anchor
# residues", "sequence logos, plotted in bits") -- five false rows on the package
# that has exactly one real contradiction.
PKG5_PRODUCER_RE = re.compile(
    r"(?i:\b(?:created|generated|made|drawn|produced|prepared|plotted|visuali[sz]ed|"
    r"assembled|rendered|composed)\s+(?:with|using|in|by)\s+)"
    r"(?P<name>(?:[A-Z][\w.+-]{1,30}|R\s?\d[\w.]*)(?:\s?[A-Z0-9][\w.+-]{0,30}){0,3})")

# A legend that ends `... the design-space argument made in Results.` must not
# be read as a producer named "Results" (the 2026-10-15b neohet package: the
# greedy name half takes the next sentence's first word, and the contradiction
# row then sends the author hunting a defect that does not exist). The name is
# finalized in Python, where a sentence boundary is unambiguous.
PKG5_SECTION_NAMES = frozenset(
    ("results", "result", "methods", "method", "materials", "introduction",
     "discussion", "abstract", "conclusions", "conclusion", "background",
     "supplementary", "references", "acknowledgements", "acknowledgments",
     "appendix", "table", "figure", "fig", "data", "analysis", "this", "the",
     "their", "our", "text", "study", "paper", "manuscript", "main"))


def pkg5_producer_name(m: re.Match) -> str:
    """The producer named by a PKG5_PRODUCER_RE match ("" = prose, not a name).

    Three trims, each measured on a real package:
      * the name never RUNS ON into the next sentence (`Results. The method`
        matched "Results. The" before this);
      * a sentence-final period is dropped (while `BioRender.com.` keeps its
        product punctuation a dot after the domain is not a sentence end);
      * a SECTION NAME is not a producer.
    """
    name = m.group("name")
    cut = re.search(r"\.\s+[A-Z0-9]", name)
    if cut:
        name = name[:cut.start()]
    elif name.endswith("."):
        tail = (m.string[m.end():m.end() + 8] or "")
        # `Created with BioRender.com.` is fine: the legend ENDS there. The
        # shipped defect read `... made in Results. The method ...`, where the
        # period is followed by the next sentence's subject.
        if re.match(r"\s+[A-Z]", tail) or not tail:
            name = name[:-1]
    name = name.rstrip(" .;:,")
    if not name or not re.match(r"[A-Z0-9]", name):
        return ""
    if name.lower() in PKG5_SECTION_NAMES:
        return ""
    return name
PKG5_KIND = {"fig": "figure", "figs": "figure", "figure": "figure", "figures": "figure",
             "table": "table", "tables": "table"}


def display_provenance_rows(root: Path, areas=None, limit: int = 20) -> list:
    """PKG-5: a display item's declared PRODUCER disagrees between two surfaces.

    Side A is a resources/software table row: `Tool, tool (Figures 2, 4 and S2)`.
    Side B is the item's own legend, where the producer is named with a
    production verb (`Created with BioRender.com`). When the legend of item X
    names a producer and a table row claims X for a DIFFERENT tool, the two
    shipped surfaces contradict each other and the author must reconcile them
    (the pipeline cannot know which side is right).

    Silent unless both sides are present for the same item, so a legend that
    names no producer, or a table row for an item without a legend here, is not
    a row. Titles are read from the legend block of the item itself (its label
    paragraph plus the following paragraphs until the next label).
    """
    rows = []
    root = Path(root)
    if not root.is_dir():
        return rows
    areas = [str(a).lower() for a in (areas or submission_not_carried_areas_plain())]
    _decl, is_submitted = declared_submission_filter(root)
    claims, producers = {}, {}
    docs = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.is_symlink() or is_non_document_name(p.name):
            continue
        rel = p.relative_to(root).as_posix()
        if rel.split("/", 1)[0].lower() in areas or is_evidence_rel(rel):
            continue
        if is_bookkeeping_name(p.name) or is_non_submitted_readme_name(p.name):
            continue
        if not is_submitted(rel):
            continue
        if p.suffix.lower() == ".docx":
            lines = _docx_paragraphs(p)
        elif p.suffix.lower() in PACKAGE_TEXT_EXTS:
            try:
                if p.stat().st_size > PACKAGE_TEXT_BYTES_LIMIT:
                    continue
                lines = p.read_text("utf-8", "replace").splitlines()
            except OSError:
                continue
        else:
            continue
        if lines:
            if p.suffix.lower() == ".docx":
                # A resources/software table row is a Word TABLE row, and
                # _docx_paragraphs() returns one string per CELL: the tool and
                # the "Figures 2, 4 and S2" cell arrive as unrelated lines and
                # PKG5_TOOL_ROW_RE never matches (F235). Re-join each row's
                # cells into the documented `tool (items)` shape.
                for _row in _docx_table_rows(p):
                    _cells = [c.strip() for c in _row.split(" | ") if c.strip()]
                    if len(_cells) < 2:
                        continue
                    _items = next((c for c in _cells
                                   if PKG5_ITEM_LIST_RE.search(c)), "")
                    if not _items:
                        continue
                    _tools = ", ".join(c for c in _cells if c is not _items)
                    lines.append(f"{_tools} ({_items})")
            docs.append((rel, list(lines)))
    for rel, lines in docs:
        for i, line in enumerate(lines):
            # Side A: a resources/software table row. It does NOT start with a
            # display label (`Matplotlib, seaborn (Figures 2, 4 and S2)`), so the
            # two sides are parsed INDEPENDENTLY: reading the claim only inside a
            # label's own paragraph missed every table row and reported nothing on
            # the very package that has the defect.
            tm = PKG5_TOOL_ROW_RE.match(line.strip())
            if tm:
                for im in PKG5_ITEM_LIST_RE.finditer(tm.group("items")):
                    kind = PKG5_KIND.get(im.group(1).lower(), "")
                    if not kind:
                        continue
                    tools = [t.strip(" .") for t in
                             re.split(r",|;|\band\b", tm.group("tools")) if t.strip(" .")]
                    for num in re.findall(r"(?i)S?\d+", im.group(2)):
                        for tool in tools:
                            claims.setdefault((kind, num.lower()), {}).setdefault(tool, rel)
            # Side B: the item's own legend block and the producer it names.
            m = PKG5_LABEL_RE.match(line)
            if not m:
                continue
            key = (PKG5_KIND.get(m.group(1).lower(), ""), m.group(2).lower())
            if not key[0]:
                continue
            ends = [j for j in range(i + 1, min(i + 8, len(lines)))
                    if PKG5_LABEL_RE.match(lines[j])]
            stop = ends[0] if ends else min(i + 6, len(lines))
            block = "\n".join(lines[i:stop])
            for pm in PKG5_PRODUCER_RE.finditer(block):
                name = pkg5_producer_name(pm)
                if name:
                    producers.setdefault(key, {}).setdefault(name, rel)
    # ONE row per (contradicted item, the document whose table claims it), listing
    # every contradicting tool: two rows for `Matplotlib` and `seaborn` would read
    # as two defects where the author has one correction to make.
    grouped = {}
    for key, tools in sorted(claims.items()):
        prods = producers.get(key)
        if not prods:
            continue
        blob = " | ".join(prods).lower()
        bad = sorted(t for t in tools if t.lower() not in blob)
        if not bad:
            continue
        doc = sorted(tools[t] for t in bad)[0]
        slot = grouped.setdefault((key, doc), {"tools": [], "prods": prods})
        slot["tools"].extend(bad)
    for (key, doc), slot in sorted(grouped.items()):
        prods = slot["prods"]
        rows.append({
            "rule": "PKG-5", "severity": "high", "file": doc,
            "item": f"{key[0]} {key[1]}",
            "reference": ", ".join(sorted(set(slot["tools"]))),
            "detail": (f"the resources table in `{doc}` claims "
                       f"{' / '.join(repr(t) for t in sorted(set(slot['tools'])))} for "
                       f"{key[0]} {key[1].upper()}, while that item's OWN legend attributes it "
                       f"to {', '.join(repr(p) for p in sorted(prods))} "
                       f"(in `{prods[sorted(prods)[0]]}`). Two shipped surfaces disagree about "
                       f"which tool produced this item, so one of them is wrong: correct the "
                       f"table row or the legend (and check the item the real producer belongs "
                       f"to)"),
            "fix": "manual"})
        if len(rows) >= limit:
            break
    return rows[:limit]


def submission_not_carried_areas_plain() -> list:
    """`submission_not_carried_areas` without a root: the standing areas.

    The published-package scans read the package AS a submission about to be
    assembled, so the standing answer is the one those scans always used.
    """
    return [str(n) for n in EVIDENCE_DIRNAMES] + [CODE_DIR]


def _in_not_carried_areas(rel: str, areas) -> bool:
    """True when `rel` sits in an area the submission does not carry.

    The published corpus still carries `code/` (and any evidence area), but the
    submission drops them. A PDF/DOCX there is not a submission artifact and must
    not produce a blocking readiness row (F238).
    """
    top = str(rel or "").split("/", 1)[0].lower()
    return bool(top) and top in {str(a).strip().lower() for a in (areas or ()) if str(a).strip()}


def package_pdf_rows(root: Path, limit: int = 40, areas=None) -> list:
    """FMT-PDF1..3 over every PDF the published package ships."""
    rows = []
    root = Path(root)
    mod = _format_module()
    if mod is None or not root.is_dir():
        return rows
    _decl, _decl_is_submitted = declared_submission_filter(root)
    for p in _files_under_ci(root, (".pdf",)):
        # Same containment rule as the DOCX loops above: a file symlink is not
        # package content and its target may be outside the package.
        if not p.is_file() or p.is_symlink() or _is_aux_doc(p.name):
            continue
        rel = p.relative_to(root).as_posix()
        if is_evidence_rel(rel) or not _decl_is_submitted(rel) \
                or _in_not_carried_areas(rel, areas):
            continue
        try:
            # FMT-PDF3 (an empty export: no extractable text, no embedded
            # image) requires the page count, and this was the one caller that
            # never supplied one -- so the publish scan could not report the
            # blank export its own docstring promises to catch. pdftotext ends
            # every rendered page with a form feed.
            text = pages = None
            if shutil.which("pdftotext"):
                rc, out, _err = run_bounded(["pdftotext", "-layout", str(p), "-"],
                                            timeout=60)
                if rc == 0:
                    text = out.decode("utf-8", "replace")
                    pages = text.count("\f")
            found = mod.pdf_artifact_rows(p, text=text, pages=pages)
        except Exception as e:                                        # noqa: BLE001
            # A TOOL-side failure (a pdftotext crash, an unreadable file) is not
            # a defect of the package: reporting it as a blocking FMT-PDF3
            # finding called an empty export what is really a coverage gap, and
            # gated `--require-ready` on a scan that never ran (F163). Record it
            # the way `_with_table_gaps` does.
            found = [{"rule": "FMT-PDF3", "severity": "low", "document": rel,
                      "location": "-", "evidence": f"{type(e).__name__}: {e}",
                      "detail": ("the PDF could not be inspected, so FMT-PDF1..3 were "
                                 f"NOT evaluated on it ({type(e).__name__}: {e})"),
                      "fix": "none", "gap": True, "advisory": True,
                      "protected": False}]
        for r in found:
            rows.append(dict(r, document=rel))
        if len(rows) >= limit:
            break
    return rows[:limit]


def _stage_dangling_report(ctx: Ctx, final: dict):
    """The PKG-2 record the STAGE that wrote the champion left behind, or None.

    Publication preserves the judged bytes, so it never removes a dangling
    reference itself: the removal ran in the candidate stage BEFORE the pin.
    Reading that stage's own `PKG2_<run>.json` makes the readme/readiness/
    console surfaces report a repair that really happened (the old stub made
    all three blocks dead and named an artifact that is never written).
    """
    stored = (final or {}).get("stored") or {}
    rnd = stored.get("round") or (final or {}).get("round")
    champ = str(stored.get("champion") or "")
    if rnd and champ:
        try:
            rid = rid_for_fresh(int(rnd), champ)
        except (KeyError, TypeError, ValueError):
            rid = ""
        rec = ctx.run(rid) if rid else None
        if rec is not None:
            p = ctx.sandbox_of(rec) / f"PKG2_{rec.get('id') or rid}.json"
            if p.is_file():
                rep = read_json(p, revive=False, lenient=True)
                if isinstance(rep, dict):
                    try:
                        rep = dict(rep, artifact=p.relative_to(ctx.root).as_posix())
                    except ValueError:                        # pragma: no cover -- inside root
                        rep = dict(rep, artifact=str(p))
                    return rep
    # NO fallback to reports/PKG2_journal_submission.json: that record is
    # written by the POST-PIN journal-submission assembly, so it describes a
    # derived copy, not the champion's published bytes. Reporting it as the
    # champion's own repair would claim a removal the published package does
    # not carry; the publication-time scan reports those pointers instead.
    return None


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
            for k, pair in by_tf.items():
                if Path(k).name == base:
                    ent = pair
                    break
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


def publish_final_clean(ctx: Ctx, final: dict, certified: bool, reason: str = "",
                        flatten_zotero: bool = False, residuals: dict = None) -> dict:
    """Publish <root>/corpus_<root dir name>/: the champion corpus
    for a new run.

    The copy starts byte-identical to the pinned champion's corpus; the scored
    bytes are verified against the pin before the generation counters advance.
    The winner
    directory is already materialized by build_corpus_dir(), which strips the
    process scratch (work/), the difference-tracking auxiliaries (see
    TRACKING_AUX_NAME_RE) and the pipeline's own bookkeeping
    (CHANGELOG.md, MANUAL_STEPS.md, REVISION_REPORT.md, revision_report.json,
    DIFF_LEDGER.md, REWRITE_REPORT.md, VISUAL_CHECK.md). Copying it therefore
    gives the champion corpus exactly what `setup --source <dir>` needs. The
    judged bytes are checked against the pin; publication then advances every
    positive generation counter by one and repoints the references to the
    renamed files, so the next run reads the next generation. The author
    checklist and every other status document remain siblings of the directory.

    The copy is ALWAYS attempted (2026-10-01): an uncertified champion's corpus
    is still materialized, and its certification verdict travels in the SIBLING
    `corpus.readme.md` (see write_final_clean_readme), never inside
    this directory -- so `--source` never silently mixes a status file into the
    next run's manuscript. `certified`/`reason` are carried into the returned
    record for that readme (they no longer gate the copy).

    The same tree is also compressed into the SIBLING
    `<root>/corpus_<root dir name>.zip` (see write_final_clean_zip)
    for handing the package over; the directory itself is KEPT in place and is
    still the next run's `--source`.

    Returns {"path", "digest", "pin_digest", "source_digest", "files", "renamed",
    "action", "certified", "certification_note", "zip"} or {"skipped": <reason>, ...}
    when the corpus itself cannot be built (no winner/pin on disk, empty
    corpus, a digest mismatch, or an after-increment filename collision). The
    write is idempotent: an existing copy that already hashes to the delivered
    tree is left untouched; a superseded copy is archived under _superseded/,
    never deleted.
    """
    pin = final.get("pin") or {}
    _pin_round = int(final.get("round") or pin.get("round") or 0)
    src = None
    winner = final["stored"].get("winner_dir")
    if winner and contained_under(ctx.root, winner).is_dir():
        src = contained_under(ctx.root, winner)
    elif pin:
        d = pinned_docs_dir(ctx, pin)
        if d.is_dir():
            src = d
    _meta = {"certified": bool(certified), "certification_note": reason or None}
    # The corpus digest is part of the directory's identity: a run-root name
    # alone is not unique across operators or collaborators.
    _pin_token = str((_resolved_pin_digest(ctx, _pin_round, pin)
                      or pin.get("digest") or ""))[:12]
    fc_name = final_clean_dirname(ctx.root, _pin_token)
    dst = ctx.root / fc_name
    tmp = ctx.root / (fc_name + ".tmp")
    zip_path = ctx.root / (fc_name + ".zip")
    # Build the submission archive name from the same base/token instead of string-replacing
    # the corpus prefix: a root name containing ``corpus_`` was mangled, and a legacy
    # ``final-clean-version_<root>`` name was left unchanged so the submission archive
    # overwrote the corpus archive.
    _sub_zip_name = fc_name
    for _prefix in (FINAL_CLEAN_DIRNAME + "_", "final-clean-version_"):
        if _sub_zip_name.startswith(_prefix):
            _sub_zip_name = "submission_" + _sub_zip_name[len(_prefix):]
            break
    _sub_zip_path = ctx.root / (_sub_zip_name + ".zip")
    if _sub_zip_path == zip_path:
        _sub_zip_path = ctx.root / (_sub_zip_name + ".submission.zip")

    def _skip(msg: str) -> dict:
        """The skipped record, naming any PREVIOUS package still on disk.

        A skipped publication never touches `dst`, so an older
        `corpus_<root>/` can survive beside a status readme that
        said no package existed. The readme cannot claim the directory is gone:
        naming it (and saying it is NOT this decision's) is what keeps the
        operator from starting the next run from stale, unverified bytes (F039).
        """
        _out = dict(_meta, skipped=msg)
        try:
            if dst.is_dir():
                _out["stale_dir"] = str(dst)
        except OSError:
            pass
        return _out

    if flatten_zotero:
        return _skip(
            "post-pin Zotero-field flattening is disabled: publication must serve the "
            "judged bytes. Set format_policy.unlink_zotero_fields before `run`, or "
            "leave the live fields for the author.")
    if src is None:
        return _skip("neither the published winner nor the pin is present on disk")
    # A DANGLING symlink is not `exists()`; the copy helper then refused the
    # symlinked destination and `publish_final_clean` aborted `decide` (F08).
    if tmp.is_symlink() or tmp.exists():
        rmtree_force(tmp)
    copy_into(src, tmp, exclude_top=CORPUS_EXCLUDE_TOP, skip_aux=True,
              strip_bookkeeping=True, root=ctx.root)
    # The staging copy is the pipeline's own, but copy2/copytree preserved the
    # source's modes: a read-only manuscript file (or a read-only DIRECTORY
    # publication has to rewrite inside) would otherwise make publication fail
    # on permissions the author set for their own protection. raw-data/ keeps
    # its modes -- and its content -- untouched; the rest of the tree is ours to
    # write.
    chmod_plan = make_tree_writable(tmp, skip_top=EVIDENCE_DIRNAMES)
    source_manifest = corpus_dir_manifest(tmp)
    if not source_manifest["count"]:
        rmtree_force(tmp, ignore_errors=True)
        return _skip("the champion corpus is empty")
    source_digest = manifest_digest(source_manifest)
    pin_digest = (_resolved_pin_digest(ctx, _pin_round, pin, current=source_digest)
                  if pin else None)
    if pin_digest and source_digest != pin_digest:
        rmtree_force(tmp, ignore_errors=True)
        return _skip(f"the clean copy hashes to {source_digest[:12]} but the pin "
                     f"recorded {str(pin_digest)[:12]}")
    if not pin_digest:
        # There was no pin digest to compare against; returning the COPY's own
        # digest as `pin_digest` made the report claim an unverified identity.
        pin_digest = None
    # The pin check is on the judged bytes, before the one deliberate naming
    # step: publication advances every positive generation counter by one and
    # repoints the references to the renamed files. The delivered tree is the
    # judged content with next-generation names, never a different manuscript.
    counter = _increment_final_clean_counters(tmp)
    if counter.get("collisions"):
        rmtree_force(tmp, ignore_errors=True)
        return _skip("filenames collide after the +1 increment (nothing was "
                     "published): " + "; ".join(counter["collisions"][:4]))
    renamed = int(counter.get("renamed") or 0)
    _doc_roles_remap = _remap_published_document_roles(ctx, counter)
    if _doc_roles_remap.get("changed"):
        hygiene_roles_note = ("declared document role paths were remapped through the "
                              "publication counter")
    else:
        hygiene_roles_note = ""
    manifest = corpus_dir_manifest(tmp)
    digest = manifest_digest(manifest)
    hygiene = {"removed": [], "kept_bbl": [], "raw_data_untouched": 0,
               "removed_word_owner_files": [], "removed_platform_junk": [],
               "removed_bytecode_cache": [],
               "publication_bytes": (
                   "counter-incremented after the pin check "
                   "(names/references repointed; scored content unchanged)"
                   if renamed else "the pinned bytes, preserved through publication")}
    hygiene["held_internal_readme_notes"] = []
    if hygiene_roles_note:
        hygiene["document_roles_remapped"] = hygiene_roles_note
    # Build by-products are REPORTED below, never removed here. If they should
    # not ship, the stage that produced the version must remove them before the
    # pin is taken; publication cannot clean a judged corpus.
    # A non-empty .bbl and the compiled PDFs stay: the .bbl is the reference list
    # when no editable bibliography can regenerate it, and a PDF is a submission
    # deliverable when the configured venue accepts one (see the venue profile's
    # `submission` block and derived_outputs_rule()).
    # The pipeline's own by-products never reach the published package (the copy
    # strips them by name, version token included): report which ones the
    # champion carried, so the operator sees the strip instead of guessing.
    hygiene["stripped_bookkeeping"] = sorted(
        {q.name for q in src.rglob("*") if q.is_file() and is_bookkeeping_name(q.name)})
    for q in sorted(tmp.rglob("*")):
        if not q.is_file():
            continue
        rel = q.relative_to(tmp).as_posix()
        if is_evidence_rel(rel):
            hygiene["raw_data_untouched"] += 1
        if q.name.lower().endswith(".bbl") and q.stat().st_size:
            hygiene["kept_bbl"].append(rel)
    # Publication is a byte-for-byte handoff of the pin. Formatting, Zotero
    # flattening and dangling-reference removal happen in the stage that writes
    # a candidate, before it is judged; doing them here would silently replace
    # the artifact the panel selected. Report the STAGE's own repair record
    # (which described these very bytes when the candidate was pinned), not a
    # record publication can never produce.
    pub_policy, flatten_zotero = publication_format_policy(
        ctx, format_policy_of(ctx), cli_flatten=bool(flatten_zotero))
    hygiene["removed_dangling_references"] = (_stage_dangling_report(ctx, final) or {
        "skipped": "publication preserves the judged bytes; the stage that wrote the champion "
                   "reports any removal it made before the pin"
    })
    _fmt_z = _format_module()
    zot_before = {}
    # A DOCX the Zotero scan could not read is a COVERAGE GAP, not "no live
    # fields": readiness must name it under a flatten request instead of
    # reporting the document clean (F081).
    zotero_scan_gaps = {}
    if _fmt_z is not None and hasattr(_fmt_z, "zotero_report_for_docx"):
        for q in _docx_files_under(tmp):
            try:
                _zrep = _fmt_z.zotero_report_for_docx(q)
            except Exception as e:                                 # noqa: BLE001
                zotero_scan_gaps[q.name] = f"{type(e).__name__}: {e}"
                continue
            zot_before[q.name] = int((_zrep.get("counts") or {}).get("zotero", 0))
    format_fix = {
        "skipped": "publication preserves the judged bytes; formatting is a stage-side gate",
        "policy": pub_policy,
    }
    hygiene["zotero_unlinked"] = {"requested": bool(flatten_zotero),
                                  "documents": [],
                                  "fields_before": zot_before,
                                  "deferred": (
                                      "publication preserves the judged bytes; unlink Zotero "
                                      "fields in the stage output before it is scored"
                                      if flatten_zotero else None)}
    hygiene["zotero_live_fields"] = []
    if _fmt_z is not None and hasattr(_fmt_z, "zotero_report_for_docx"):
        for q in _docx_files_under(tmp):
            try:
                _zrep = _fmt_z.zotero_report_for_docx(q)
            except Exception as e:                                 # noqa: BLE001
                zotero_scan_gaps.setdefault(q.name, f"{type(e).__name__}: {e}")
                continue
            _n = (_zrep.get("counts") or {}).get("zotero", 0)
            if _n:
                hygiene["zotero_live_fields"].append({"file": q.name, "fields": int(_n)})
            elif zot_before.get(q.name):
                hygiene["zotero_unlinked"]["documents"].append(q.name)
    hygiene["zotero_scan_gaps"] = [
        {"file": name, "error": err} for name, err in sorted(zotero_scan_gaps.items())]
    # Package hygiene: the by-product names are stripped above; what REMAINS is
    # scanned for internal material (PKG-1) and every shipped PDF for an
    # unfilled/blank artifact (FMT-PDF1..3). These are reported, never silently
    # deleted: the file belongs to the author, but the package must not ship it.
    hygiene["present_non_shippable"] = sorted(
        q.relative_to(tmp).as_posix()
        for q in tmp.rglob("*")
        if q.is_file() and is_non_shippable_name(q.name)
        and not is_evidence_rel(q.relative_to(tmp).as_posix())
    )
    hygiene["internal_artifacts"] = internal_artifact_rows(tmp)
    # PKG-26: two submitted files for one document role (a stale pre-revision
    # copy beside the current document). The reader cannot tell which is
    # current, and the journal receives both.
    try:
        hygiene["duplicate_roles"] = duplicate_submission_role_rows(tmp)
    except Exception as e:                                            # noqa: BLE001
        hygiene["duplicate_roles"] = []
        hygiene["duplicate_roles_error"] = f"{type(e).__name__}: {e}"
    hygiene["pdf_artifacts"] = package_pdf_rows(
        tmp, areas=submission_not_carried_areas(ctx))
    # PKG-6/7/8/9 (2026-10-15): statements the package makes about ITSELF that
    # contradict each other (an AI-use denial beside the AI workflow it denies,
    # one identifier at two lengths, one comparison described with two units).
    # Computed on the PUBLISHED copy -- these rows name the files the reader
    # actually receives -- and reported, never edited: which statement is true
    # is the author's call.
    hygiene["contradictions"] = package_contradiction_rows(tmp)
    # PKG-11/12/14/15/16 (2026-10-17): package self-consistency the audit found
    # in the delivered copies -- a sibling table whose header differs by one
    # letter (a silently dropped study), a statistics table whose p and its own
    # interval give opposite verdicts, a "pooled" table computed on a subset, a
    # form whose software list omits the paper's tools, and a cover letter that
    # denies a prior submission the package itself documents.
    try:
        # The declared SUBMITTED set, not every carried file: a non-submitted
        # cover_letter.docx/main.tex is never received by the journal, so a
        # PKG-14 row about it blocked a package for a file it does not ship
        # (F039). An undeclared root keeps the historical every-file fallback.
        _decl_subs, _is_submitted = declared_submission_filter(tmp)
        _submitted_docs = [rr.relative_to(tmp).as_posix() for rr in _iter_tree_files(tmp)
                           if rr.is_file()
                           and _is_submitted(rr.relative_to(tmp).as_posix())]
        _pkg_texts = _package_document_texts(tmp)
        hygiene["package_consistency"] = {
            "column_near_misses": scan_column_name_near_misses(tmp),
            "mcb_rule_conflicts": scan_mcb_rule_conflicts(tmp),
            "pooled_table_mismatches": scan_pooled_table_mismatches(tmp),
            "form_software_coverage": scan_form_software_coverage(tmp),
            "prior_submission_disclosure": scan_prior_submission_disclosure(
                tmp, submitted_docs=_submitted_docs),
            "form_method_conflicts": scan_form_method_conflicts(tmp, texts=_pkg_texts),
            "ranking_claim_conflicts": scan_ranking_claim_conflicts(tmp, texts=_pkg_texts),
            "recovered_structure_claims": scan_recovered_structure_claims(tmp,
                                                                         texts=_pkg_texts),
            "sd_estimator_ambiguity": scan_sd_estimator_ambiguity(tmp, texts=_pkg_texts),
            "definition_overreach": scan_definition_overreach(tmp, texts=_pkg_texts),
            "cited_note_negations": scan_cited_note_negations(tmp, texts=_pkg_texts),
            "single_cell_citation_mismatch": scan_single_cell_citation_mismatch(
                tmp, texts=_pkg_texts),
            "caption_definition_gaps": scan_caption_definition_gaps(tmp, texts=_pkg_texts),
            "form_failure_claims": scan_form_failure_claims(tmp, texts=_pkg_texts),
            "document_read_gaps": _document_read_gap_rows(_pkg_texts),
        }
    except Exception as e:                                            # noqa: BLE001
        hygiene["package_consistency"] = {"error": f"{type(e).__name__}: {e}"}
    # Front-matter GLUE that the mechanical repair cannot resolve (the fused
    # `<name><address>` token): reported, never re-spaced by guesswork.
    hygiene["front_matter_glue"] = package_front_matter_glue_rows(
        tmp, areas=submission_not_carried_areas(ctx))
    # PKG-4: a figure the documents cite (and legend) that the package carries
    # nowhere. Computed on the PUBLISHED copy, whose names and bytes are the
    # judged ones, so the row names the file the author will actually hand over.
    hygiene["display_items"] = package_display_item_rows(
        tmp, submission_not_carried_areas(ctx))
    # PKG-5: two shipped surfaces attributing one display item to different
    # producers (a resources-table row vs the item's own legend). Reported at
    # publication because no mechanical repair may choose between them.
    hygiene["display_provenance"] = display_provenance_rows(
        tmp, submission_not_carried_areas(ctx))
    # WHAT THE SUBMISSION ACTUALLY CARRIES, per the package's own README: the
    # declaration the scoped scans above already used (or the reason it was
    # ignored). Recorded so the status document states the set the judgements were
    # made against instead of leaving the operator to infer it.
    # Report the ACTUAL submission set (the path-prefix rule), not the
    # scan-facing fallback: the assembly can only ever ship selected paths.
    hygiene["submission_declaration"] = prefix_submission_set(tmp)
    # Title-page facts the recorded rule set cannot check (a rule the venue did
    # not state is COUNTED AND NAMED, never invented): the content type this run
    # is configured for, when the title page does not print it.
    hygiene["front_matter_gaps"] = front_matter_gap_rows(ctx, tmp)
    # PKG-2 (AGENTS.md: nothing that ships points at what does not ship). The
    # journal submission's own assembly scans the copy it just stripped; THIS
    # path published every other deliverable, and it never ran the scan at all
    # -- a supplementary legend that names the analysis script and the raw-data
    # archive reached the certified package with no row anywhere (2026-10-15).
    # The not-carried areas are the standing ones (see
    # `submission_not_carried_areas`), because this copy is the corpus the
    # author submits FROM: it still carries `code/` and the evidence, and the
    # submission does not.
    hygiene["non_submitted_references"] = non_submitted_reference_rows(
        tmp, submission_not_carried_areas(ctx))
    # REV-1/REV-2: the champion's OWN open items. Computed HERE (not in the
    # readme writer) so decision.json, the readiness block, `--require-ready`
    # and the sibling hand-off file all read one derivation. Guarded like the
    # PKG-2 repair above: reading a run's ledger is bookkeeping, and a damaged
    # or pruned sandbox must degrade to "no items recorded", never abort a
    # publication that has already verified its digests.
    try:
        open_items = collect_open_review_items(ctx, final)
        open_items["sibling"] = write_open_items_sibling(
            ctx, open_items,
            findings=review_finding_index(ctx, (final or {}).get("round")))
    except Exception as e:                                            # noqa: BLE001
        open_items = {"error": f"{type(e).__name__}: {e}", "items": [], "discarded": [],
                      "statuses": {}, "sibling": None}
    # Non-shippable files were removed from the STAGE output before its corpus
    # digest. Carry that stage-side record into the delivery report without
    # touching the judged bytes again.
    publish_hygiene_from_champion(ctx, open_items, hygiene)
    # `author_to_complete: readme`: the published package gets ONE README
    # checklist even when the stage forgot to write it. Every row is copied from
    # the revision ledger / residual record / a literal marker already in the
    # package; no document is edited and no item is invented.
    if author_to_complete_mode_of(ctx) == "readme":
        try:
            _hreadme = write_published_handoff_readme(
                tmp, open_items, residuals,
                target_path=ctx.root / FINAL_CLEAN_AUTHOR_README_NAME,
                # The pinned corpus still carries the stage's own checklist; the
                # sibling is the ONE authoritative one and starts from those rows
                # so the two cannot disagree (F68).
                existing_from=tmp / AUTHOR_TO_COMPLETE_README)
            if _hreadme:
                hygiene["handoff_readme"] = _hreadme
            # The delivered CSV is a machine-readable view of the SAME table:
            # generate it from the final, de-duplicated checklist (the earlier
            # sibling CSV was written from the 30-row stage table before the
            # ledger rows were merged, so it disagreed with the 56-row README).
            try:
                _hm = write_final_manual_csv(
                    ctx, ctx.root / FINAL_CLEAN_AUTHOR_README_NAME,
                    review_finding_index(ctx, final.get("round")))
                if _hm.get("path") or _hm.get("rows"):
                    hygiene["handoff_todo_csv"] = _hm
            except Exception as e:                                    # noqa: BLE001
                hygiene["handoff_todo_csv"] = {"error": f"{type(e).__name__}: {e}"}
        except Exception as e:                                        # noqa: BLE001
            hygiene["handoff_readme"] = {"error": f"{type(e).__name__}: {e}"}
    # A filled XFA form cannot be FLATTENED offline (that needs Acrobat), but
    # its answers can be rendered readably -- so the decision readme points at
    # a text rendering of every answer instead of leaving the reviewer with the
    # Adobe placeholder. Written to the reports directory, never into the
    # package (the package stays byte-clean manuscript content).
    hygiene["xfa_exports"] = []
    _fmt_mod = _format_module()
    if _fmt_mod is not None and hasattr(_fmt_mod, "xfa_export_text"):
        xfa_dir = Path(ctx.reports_dir) / "xfa_exports"
        for r in hygiene["pdf_artifacts"]:
            if r.get("rule") not in ("FMT-PDF1", "FMT-PDF2", "FMT-PDF4"):
                continue
            src_pdf = tmp / str(r.get("document") or "")
            if not src_pdf.is_file():
                continue
            text = _fmt_mod.xfa_export_text(src_pdf)
            if not text:
                continue
            xfa_dir.mkdir(parents=True, exist_ok=True)
            dest = xfa_dir / (src_pdf.name + ".answers.txt")
            write_text_atomic(dest, text)
            hygiene["xfa_exports"].append({"document": r.get("document"),
                                           "export": str(dest)})
    # The readiness verdict must describe the files that were ACTUALLY
    # published, not only the pre-publication winner directory: the pin fallback
    # can publish when the winner directory is absent, and the delivery hygiene
    # can change the tree. A scan failure is recorded as a coverage gap rather
    # than silently reading as "within the cap".
    try:
        published_lengths = scan_lengths_in_sources(
            [(tmp, "", ())], profile=venue_profile_of(ctx, required=False))
    except Exception as e:                                            # noqa: BLE001
        published_lengths = {"error": f"{type(e).__name__}: {e}",
                             "over_limit": [], "rows": [], "checked": False}
    hygiene["lengths"] = published_lengths
    # THE AUTHOR'S GUIDELINE TRAVELS (2026-12-13). It is bookkeeping for the
    # corpus identity, so adding it does not change the pin digest, but the next
    # run seeded from this corpus must read the same overrides and the same
    # venue/journal/article-type decision. Copied BEFORE the directory README is
    # generated, so the README's table reports it present (and before the
    # manifests, so the "unchanged" comparison sees it too).
    try:
        _gl_rel = publish_author_guideline(ctx, tmp)
        if _gl_rel:
            hygiene["published_guideline"] = _gl_rel
    except OSError as exc:
        hygiene["published_guideline_error"] = str(exc)
    # THE CONFIG THE NEXT RUN INHERITS (2026-12-13). A published corpus carries
    # the venue/journal/article type it was built for, as a BOOKKEEPING file
    # (`is_bookkeeping_name`): excluded from the corpus identity and the judged
    # bytes, but readable by `setup --source <this corpus>` so the next run
    # starts from the same venue instead of guessing one. Deterministic content
    # (no timestamp) keeps a repeat `decide` byte-identical.
    try:
        _cfg_path = tmp / PAPER_REFINE_CONFIG_NAME
        write_json_atomic(_cfg_path, {
            "schema": 1,
            "tool": "paper-refine",
            "tool_version": VERSION,
            "venue": ctx.cfg.get("venue"),
            "journal": ctx.cfg.get("journal"),
            "article_type": ctx.cfg.get("article_type"),
            "venue_source": ctx.cfg.get("venue_source"),
            "journal_source": ctx.cfg.get("journal_source"),
            "submission_prefix": ctx.cfg.get("submission_prefix"),
            # The DECLARED document roles travel with the package: the next
            # `setup --source <this corpus>` reads them instead of re-guessing
            # which file is the manuscript. Their paths are token-free, so they
            # still match after this publication re-tokenises the file names.
            "documents": ctx.cfg.get("documents"),
            "documents_source": ctx.cfg.get("documents_source"),
            # The provenance hop travels WITH the package: a published corpus carries no
            # `state.json`, so the next setup could not chain `origin.parent` from the
            # package itself (it only ever read an operator root's state).
            "origin": (getattr(ctx, "state", None) or {}).get("origin"),
        })
        # The directory README describes this file as READ-ONLY (it is an
        # inherited decision record, not author content); make that true on
        # disk, exactly like the travelled guideline.
        os.chmod(_cfg_path, 0o444)
    except OSError as exc:
        hygiene["embedded_config_error"] = str(exc)
    # The operator-mandated directory README travels INSIDE the submission
    # folder. It is bookkeeping (excluded from the corpus identity), so it does
    # not change the pin digest or the judged bytes; it is written 0444.
    try:
        write_directory_structure_readme(
            tmp, f"This folder is the next run's source package: "
                 f"`setup --source {fc_name}`.")
        hygiene["directory_readme"] = DIRECTORY_README_NAME
    except OSError as exc:
        hygiene["directory_readme_error"] = str(exc)
    manifest = corpus_dir_manifest(tmp)
    final_digest = manifest_digest(manifest)
    # "Unchanged" must mean the delivered tree carries the SAME FILES **and**
    # the same bytes. The file-list test alone is not enough: this function's
    # hygiene filters can change (2026-10-15: the platform-junk sweep learned to
    # see a stub that had shipped inside `figures/`), but the ordinary re-decide
    # can also change the champion's CONTENT under the same names (a formatter,
    # a PKG-2 sentence strip, a Zotero refresh) -- and reusing the old directory
    # then served stale bytes while the record reported the NEW digest.
    # One manifest function on both sides (corpus_dir_manifest: the same one the
    # pin check uses) makes the identity comparable; differing file sets and
    # differing content both republish. A delivered directory carrying a FILE
    # SYMLINK is not reusable either: `corpus_dir_manifest` ignores links, and
    # the archive that describes the tree refuses to carry one, so reusing it
    # delivered a package the archive silently differed from (F098).
    _dst_links = ([q for q in dst.rglob("*") if q.is_symlink()]
                  if dst.is_dir() else [])
    _full_manifest = hash_manifest(tmp, on_error="<unreadable>")
    _unreadable_published = sorted(
        rel for rel, dig in (_full_manifest.get("files") or {}).items()
        if dig == "<unreadable>")
    if _unreadable_published:
        # A file the publisher cannot read is not shippable. Name it and abort
        # instead of raising PermissionError out of decide or publishing bytes
        # that could not be verified (F16).
        rmtree_force(tmp, ignore_errors=True)
        die("final-clean publication blocked: "
            + f"{len(_unreadable_published)} file(s) in the assembled package are "
            f"unreadable ({', '.join(_unreadable_published[:4])}); fix permissions and "
            f"re-run decide", code=3)
    # Compare the FULL manifest on both sides. `corpus_dir_manifest` filters
    # bookkeeping/aux files, so a CHANGELOG/revision_report left in the
    # published directory was invisible and the archive shipped it. A published
    # file the reader cannot open is likewise not reusable: hash_manifest raises
    # PermissionError, which used to escape decide (F16). Keep the ordinary
    # identity call here and turn only the unreadable case into a named
    # publication failure.
    _dst_same = False
    _dst_error = ""
    if dst.is_dir():
        try:
            _dst_same = hash_manifest(dst) == _full_manifest
        except PermissionError as exc:
            _dst_error = f"{type(exc).__name__}: {exc}"
    if _dst_error:
        rmtree_force(tmp, ignore_errors=True)
        die("final-clean publication blocked: a file in the existing published "
            f"package is unreadable ({_dst_error}); fix permissions and re-run "
            f"decide", code=3)
    if (dst.is_dir() and not _dst_links
            and corpus_dir_manifest(dst) == manifest
            and _dst_same):
        rmtree_force(tmp, ignore_errors=True)
        _archive_superseded_corpora(ctx, fc_name)
        return dict(_meta, path=str(dst), digest=final_digest, pin_digest=pin_digest,
                    files=manifest["count"], renamed=renamed,
                    source_digest=source_digest,
                    raw_data_untouched=hygiene["raw_data_untouched"],
                    modes_cleared=len(chmod_plan),
                    format_fix=format_fix, hygiene=hygiene, open_items=open_items,
                    lengths=published_lengths,
                    zip=write_final_clean_zip(dst, zip_path),
                    submission_zip=write_submission_zip(
                        dst, _sub_zip_path,
                        ((hygiene.get("submission_declaration") or {}).get("files") or [])),
                    action="unchanged")
    if dst.is_dir():
        # The delivered copy differs from what this decision produced -- a
        # hygiene rule now holds a file back, one appeared beside the
        # manuscript, or the champion's own bytes changed under the same names:
        # the delivered copy is STALE, and a stale copy is what the author hands
        # to the journal. Republish it.
        print(f"[decide] the published copy at {dst.name}/ no longer matches the "
              f"package this decision produced; it is archived under "
              f"{superseded_dir_of(ctx).name}/ and rebuilt")
    if dst.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        aside = unique_path(superseded_dir_of(ctx) / f"{fc_name}.{stamp}")
        aside.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(dst), str(aside))
    os.replace(tmp, dst)
    _archive_superseded_corpora(ctx, fc_name)
    return dict(_meta, path=str(dst), digest=final_digest, pin_digest=pin_digest,
                files=manifest["count"], renamed=renamed,
                source_digest=source_digest,
                raw_data_untouched=hygiene["raw_data_untouched"],
                modes_cleared=len(chmod_plan),
                format_fix=format_fix, hygiene=hygiene, open_items=open_items,
                lengths=published_lengths,
                zip=write_final_clean_zip(dst, zip_path),
                submission_zip=write_submission_zip(
                    dst, _sub_zip_path,
                    ((hygiene.get("submission_declaration") or {}).get("files") or [])),
                action="created")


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

def _scan_champion_stage_report(outdir: Path) -> tuple:
    """Read the champion stage's report, returning (report, unreadables).

    A directory/dangling symlink at a report name is not "no open items": it
    is unknown evidence and must fail closed (F047). The scan lives beside
    STAGE_REPORT_NAMES (collect_open_review_items itself is in p29 so the part
    stays under the 10,000-line cap).
    """
    report = None
    unreadables = []
    for name in STAGE_REPORT_NAMES:
        cand = outdir / name
        if cand.is_file():
            report = read_json(cand, revive=False, lenient=True)
            if report is not None:
                # An EMPTY report ({}) is a legitimate "no items"; only a
                # value that could not be parsed is unknown evidence. Do NOT
                # clear an earlier UNREADABLE report here: a later valid empty
                # report used to mask the corrupt earlier ledger.
                if report:
                    break
                continue
            unreadables.append(cand)
        elif cand.exists() or cand.is_symlink():
            # A directory/dangling symlink at a report name is not "no open
            # items": it is unknown evidence and must fail closed (F047).
            unreadables.append(cand)
    return report, unreadables

FINAL_CLEAN_STEPS_NAME = FINAL_CLEAN_DIRNAME + ".manual_steps.md"
FINAL_CLEAN_TODO_CSV_NAME = FINAL_CLEAN_DIRNAME + ".manual_todo.csv"
# `# MANUAL_STEPS — what the author must do (7 hand-off items, grouped ...)`
MANUAL_STEPS_COUNT_RE = re.compile(r"\((\d+)\s+hand-off items?")


def write_open_items_sibling(ctx: Ctx, open_items: dict, findings: dict = None) -> dict:
    """Write `<root>/corpus.manual_steps.md` (a SIBLING, never inside).

    A sibling is the pipeline's own rule for status documents: anything written
    INSIDE the published directory would become manuscript content in the next
    run. When the producing stage left no `MANUAL_STEPS.md`, the ledger's own
    open rows are written instead, so the item list is never empty-by-omission.
    The classified TODO table and its CSV index are carried the same way. The
    DELIVERED index is always the five-column
    (`TODO item ID | severity | scope | author_action | description`) file: the
    authoritative severity and the scope are derived here even when the
    author-to-complete policy is not `readme`, so every mode ships the same
    machine-readable checklist. The package's own four-column
    `MANUAL_TODO.csv` remains the in-package record and is the preferred source
    because it merges the manual list and the hand-off table.
    """
    oi = open_items if isinstance(open_items, dict) else {}
    body = open_items_text(oi)
    # The package CSV is the merged inventory (manual list + hand-off README).
    # Fall back to the table inside the carried manual-steps text.
    csv_rows = []
    csv_problems = []
    if oi.get("manual_todo_csv"):
        src = ctx.root / str(oi.get("manual_todo_csv"))
        try:
            if src.is_symlink():
                raise csv.Error("MANUAL_TODO.csv is a symlink; refusing to republish it")
            text = read_text_bounded(src, limit=MANUAL_TODO_MAX_BYTES)
            if text is None:
                raise csv.Error("MANUAL_TODO.csv is not a readable regular file within the size limit")
            table = [r for r in csv.reader(text.splitlines(keepends=True)) if r]
            if table and table[0] == list(MANUAL_TODO_COLUMNS):
                # Validate ROW BY ROW: one malformed row used to empty the whole
                # inventory, so the valid classified rows vanished from the
                # delivered sibling with no problem recorded anywhere (F161).
                _seen_ids = set()
                for r in table[1:]:
                    if len(r) != len(MANUAL_TODO_COLUMNS):
                        csv_problems.append(
                            f"{r[0] if r else '<empty>'}: expected "
                            f"{len(MANUAL_TODO_COLUMNS)} columns, got {len(r)}")
                        continue
                    row = dict(zip(MANUAL_TODO_COLUMNS, r))
                    rid = str(row.get(MANUAL_TODO_COLUMNS[0]) or "").strip()
                    if not rid:
                        csv_problems.append(f"{r}: no {MANUAL_TODO_COLUMNS[0]}")
                        continue
                    if str(row.get("importance") or "") not in MANUAL_IMPORTANCES:
                        csv_problems.append(
                            f"{rid}: unknown importance {row.get('importance')!r}")
                        continue
                    if str(row.get("author_action") or "") not in MANUAL_ACTIONS:
                        csv_problems.append(
                            f"{rid}: unknown author_action {row.get('author_action')!r}")
                        continue
                    if not str(row.get("description") or "").strip():
                        csv_problems.append(f"{rid}: empty description")
                        continue
                    if rid in _seen_ids:
                        csv_problems.append(f"{rid}: duplicate id")
                        continue
                    _seen_ids.add(rid)
                    csv_rows.append(row)
            elif table:
                csv_problems.append(
                    f"the header is not {list(MANUAL_TODO_COLUMNS)}: {table[0]}")
        except (OSError, csv.Error) as e:
            csv_rows = []
            csv_problems.append(f"the package CSV could not be read: {e}")
    body_rows, body_problems = manual_todo_rows_from_text(body)
    csv_problems = list(dict.fromkeys(csv_problems))
    # Union: the package CSV may carry the hand-off README rows while the
    # carried text carries MANUAL_STEPS.md; on a shared id the markdown wins.
    body_dicts = manual_todo_row_dicts(body_rows) if body_rows else []
    merged = {r.get(MANUAL_TODO_COLUMNS[0]): r for r in csv_rows}
    for row in body_dicts:
        merged[row.get(MANUAL_TODO_COLUMNS[0])] = row
    csv_rows = list(merged.values())
    # The DELIVERED index adds the authoritative severity and the scope in
    # EVERY mode, not only under `author_to_complete: readme` (where the
    # publisher's `write_final_manual_csv` ran and rewrote the same sibling).
    delivered_rows = manual_todo_csv_rows(csv_rows, findings or {})
    delivered_ids = {str(r.get(MANUAL_TODO_CSV_COLUMNS[0]) or "").strip()
                     for r in delivered_rows}
    body_ids = {r.get(MANUAL_TODO_COLUMNS[0]) for r in body_dicts}
    # Use ONE row set for the header count, the CSV and the Markdown table:
    # filter the raw rows by the delivered inventory (F09). Counting raw rows
    # here while deduplicating the CSV made the header, table and sibling CSV
    # disagree.
    extra_rows = [r for r in csv_rows
                  if str(r.get(MANUAL_TODO_COLUMNS[0]) or "").strip() in delivered_ids
                  and r.get(MANUAL_TODO_COLUMNS[0]) not in body_ids]
    if extra_rows:
        # The carried text may hold only MANUAL_STEPS.md while the package CSV
        # also holds the hand-off README table. Keep the detail and append only
        # the rows the carried text does not already show, without duplicating
        # the table.
        heading = ("## Classified TODO table" if not body_ids
                   else "## Additional classified TODO rows")
        if not body_ids:
            body = re.sub(
                r"(?i)\b(?:deliberately\s+)?has\s+no\s+(?:classified\s+)?table"
                r"(?:\s+and\s+no\s+TODO\s+item\s+identifiers)?",
                "carries its classified TODO table below", body)
        body = (body.rstrip() + f"\n\n{heading}\n\n"
                + manual_todo_markdown_table(extra_rows)).strip() + "\n"
    if not body.strip():
        if oi.get("error"):
            # The derivation failed: deleting the delivered checklist would
            # destroy the author's only record of the items (F008).
            return {"path": None, "items": 0, "todo_csv": None,
                    "error": oi.get("error")}
        p = ctx.root / FINAL_CLEAN_STEPS_NAME
        if p.is_file():
            p.unlink()
        c = ctx.root / FINAL_CLEAN_TODO_CSV_NAME
        if c.is_file():
            c.unlink()
        return {"path": None, "items": 0, "todo_csv": None,
                "problems": list(body_problems) + csv_problems}
    # The ledger rows, the MANUAL_STEPS count and the classified table are three
    # views of the same hand-off list; the header must not say 0 when the table
    # carries rows.
    n_items = max(len(open_items_rows(oi, "items")),
                  int(oi.get("manual_steps_items") or 0), len(delivered_rows))
    try:
        _handoff_label = Path(str(oi.get("manual_steps") or
                                  handoff_target(author_to_complete_mode_of(ctx)))).name
    except Exception:                                             # noqa: BLE001
        _handoff_label = Path(str(oi.get("manual_steps") or "MANUAL_STEPS.md")).name
    head = [f"# Open items handed to the author — {ctx.root.name}",
            "",
            f"Generated: {utcnow()}  |  pipeline root: `{ctx.root}`  |  "
            f"orchestrator v{VERSION}",
            "",
            (f"Source: the champion's own revision run `{oi.get('run')}` "
             f"({oi.get('kind')}) — its `{_handoff_label}` and its finding ledger. "
             f"These items are NOT fixed by the pipeline; every one of them changes a "
             f"delivered document (or a read-only artifact the author owns), so the pipeline "
             f"reports them instead of inventing content."),
            f"Open item(s): {n_items}"
            + (f"; unsupported discard(s): {len(open_items_rows(oi, 'discarded'))}"
               if open_items_rows(oi, "discarded") else ""),
            f"Classified TODO row(s): {len(delivered_rows)}"
            + (f"; {n_items - len(delivered_rows)} open item(s) have no classified TODO row -- add "
               f"them to the table/MANUAL_TODO.csv" if n_items > len(delivered_rows) else ""),
            ]
    all_problems = list(body_problems) + csv_problems
    if all_problems:
        # A malformed classified row was dropped from the CSV index (from the
        # carried text OR the package CSV); the header used to claim the count
        # without naming the row, and one bad CSV row silently emptied the whole
        # inventory (F161/F246).
        head.append(f"Parser warning(s) -- {len(all_problems)} classified row(s) could not "
                    f"be carried into the CSV index:")
        head.extend(f"  - {p}" for p in list(all_problems)[:8])
        head.append("")
    head += [
            "This file is a SIBLING of the published directory on purpose: the directory must "
            "stay byte-clean manuscript corpus.",
            ""]
    p = ctx.root / FINAL_CLEAN_STEPS_NAME
    write_text_atomic(p, "\n".join(head) + body)
    c = ctx.root / FINAL_CLEAN_TODO_CSV_NAME
    if delivered_rows:
        write_csv_atomic(c, list(MANUAL_TODO_CSV_COLUMNS), delivered_rows)
        todo_csv = str(c)
        try:
            append_text_no_follow(
                p,
                f"\nThe classified TODO index is the sibling "
                f"`{FINAL_CLEAN_TODO_CSV_NAME}` (same `T-` ids; it also carries "
                f"each item's authoritative `severity` and its `scope`).\n")
        except OSError:
            pass
    else:
        if c.is_file():
            c.unlink()
        todo_csv = None
    return {"path": str(p), "items": n_items, "todo_csv": todo_csv,
            "problems": all_problems}


def _handoff_readme_items(final_clean: dict) -> dict:
    """{rel: item_count} for the hand-off README(s) in the published package."""
    out = {}
    # `Path("")` is `.` (the CWD): a decision whose publication was skipped used
    # to scan whatever directory the command ran in for a hand-off README.
    _path = str((final_clean or {}).get("path") or "").strip()
    if not _path:
        return out
    base = Path(_path)
    if not base.is_dir():
        return out
    # The hand-off README belongs in the package ROOT, beside the cover letter
    # and main text. A same-named file inside an evidence area is the author's
    # own data, never this mode's checklist.
    for p in sorted(base.iterdir()):
        if not p.is_file() or not is_author_to_complete_readme_name(p.name):
            continue
        # The classified table is the inventory; prose notes below it are not
        # items. Use the same rule as the sibling branch (F35) and fall back
        # to the bullet/table heuristic only for a legacy README with no table.
        _text = read_text_bounded(p)
        _tbl = manual_todo_rows_from_text(_text or "")[0] if _text else []
        if _tbl:
            n = len(_tbl)
        else:
            n = count_manual_steps(p)
        if n is None or n < 0:
            continue          # absent, or an unreadable checklist whose count is unknown
        out[p.relative_to(base).as_posix()] = n
    return out


def package_readiness(final_clean: dict, residuals: dict = None,
                      author_to_complete: str = DEFAULT_AUTHOR_TO_COMPLETE,
                      lengths: dict = None,
                      submission_policy: str = "filename-prefix") -> dict:
    """The published package's own findings, as a readiness verdict.

    Certification answers "did the pipeline's process hold?"; readiness
    answers "can THIS package be uploaded?". The two are different: a champion
    can be certified while the published copy still carries a form shell, an
    unfilled/boilerplate required document or internal working material. The
    findings are always recorded; `decide --require-ready` additionally turns
    them into blockers (exit 5), and the status readme always prints the
    verdict so "CERTIFIED" can never be read as "submission-ready" alone.

    `residuals` is the residual-gate record the same decision computed, and
    `author_to_complete` the root's hand-off policy (`readme` / `document` /
    `off`). They are read here so the two verdicts cannot contradict each other
    about the same shipped fact: the 2026-10-17 audit read
    `submission_ready: true` beside `certified: false -- hand-off markers still
    in the delivered package`, which is one package described two ways. A marker
    the residual gate already blocks on is named here too, and outside
    `document` every shipped marker is a defect of the package rather than a
    neutral hand-off.
    """
    hyg = (final_clean or {}).get("hygiene") or {}
    findings = []
    _raw_oi = (final_clean or {}).get("open_items")
    _oi_is_bad = _raw_oi is not None and not isinstance(_raw_oi, dict)
    if _oi_is_bad:
        findings.append({
            "rule": "REV-0", "document": "",
            "detail": ("the champion's open_items record is not a JSON object "
                       f"(it is a {type(_raw_oi).__name__}); the author items it "
                       "records are UNKNOWN, so this package cannot be treated as "
                       "submission-ready")})
    # No published package means there is nothing to be ready. The hygiene map
    # of a `{"skipped": ...}` record is empty, so this function used to produce
    # no findings and return submission_ready=True while the sibling readme
    # said the package was NOT published (F025). That contradiction could even
    # satisfy `--require-ready`.
    _skip_reason = (final_clean or {}).get("skipped")
    if _skip_reason:
        findings.append({
            "rule": "PUB-1", "document": "",
            "detail": (f"no corpus package was published ({_skip_reason}); "
                       f"there is no package to assess for submission readiness")})
    elif submission_policy == "filename-prefix":
        _pkg_path = str((final_clean or {}).get("path") or "").strip()
        if _pkg_path and Path(_pkg_path).is_dir():
            _prefix = prefix_submission_set(Path(_pkg_path))
            if not _prefix.get("files"):
                findings.append({
                    "rule": "SUB-0", "document": "",
                    "detail": ("the submission rule accepts every path whose file or "
                               "directory name starts with `submi` (case-insensitively), and "
                               "the published package carries none: the submission is EMPTY. "
                               "Put the intended documents under a `submission/` directory "
                               "(or rename them, e.g. `submit-main.docx`) and re-run; the "
                               "pipeline never renames a source file.")})
    # The operator-mandated directory README is a REQUIRED output (AGENTS.md).
    # `publish_final_clean` used to record the write error and publish anyway,
    # with no gate reading it (F09). It is now a non-advisory package finding:
    # decision.json records it and `decide --require-ready` blocks on it.
    _readme_error = str(hyg.get("directory_readme_error") or "")
    if _readme_error and not _skip_reason:
        findings.append({
            "rule": "PUB-2", "document": "",
            "detail": (f"the published package is missing its required "
                       f"{DIRECTORY_README_NAME}: {_readme_error}")})
    _atc = _atc_mode(author_to_complete)
    for it in ((residuals or {}).get("items") or []):
        it = str(it)
        # `collect_residuals` writes the unknown-state row as the hyphenated
        # "hand-off-marker scan FAILED"; the old space-only filter let that
        # blocker through, so readiness said submission_ready while
        # certification refused the same package.
        if "hand-off marker" not in it and "hand-off-marker" not in it:
            continue
        if _atc == "document":
            findings.append({
                "rule": "AUTH-1", "advisory": True,
                "detail": (f"the shipped package still carries the hand-off marker(s) the "
                           f"certification gate refuses on ({it}); under "
                           f"`author_to_complete: document` the marker is a legitimate hand-off, "
                           f"but this item is not submission-ready until the author "
                           f"disposes it")})
        else:
            findings.append({
                "rule": "AUTH-1",
                "detail": (f"this root runs with `author_to_complete: {_atc}`, so no document "
                           f"may carry the "
                           f"\"[AUTHOR_TO_COMPLETE: ...]\" marker: the item is supplied (or "
                           f"its verified negative written) in the document, or left out of "
                           f"the document and recorded in the package's "
                           f"{handoff_target(_atc)}. "
                           f"The certification gate already refuses this decision for it -- "
                           f"{it}")})
    # The hand-off README itself: never submission content, but every item in it
    # is a fact the submission still owes, so its presence makes the package NOT
    # submission-ready. One blocking row names the file and its item count (a
    # bullet/checkbox line or a Markdown table data row is one item). A README
    # with zero items is reported
    # too: it is the stale checklist the stage was told to delete.
    if _atc == "readme":
        _handoff_rec = hyg.get("handoff_readme") or {}
        _handoff_path = Path(str(_handoff_rec.get("path") or ""))
        _published = Path(str((final_clean or {}).get("path") or ""))
        # The publisher's SIBLING is the ONE authoritative checklist: it was
        # built from the stage's own rows plus the ledger, so reporting the
        # in-package copy beside it described the same author work twice and
        # let two files with different contents compete (F68).
        _sibling_authoritative = (_handoff_path.is_file() and _published.is_dir()
                                  and _handoff_path.parent != _published)
        if not _sibling_authoritative:
            for rel, rows in _handoff_readme_items(final_clean).items():
                findings.append({
                    "rule": "AUTH-2", "document": rel,
                    "detail": (f"the package carries {rows} author-to-complete item(s) in "
                               f"{rel} (a hand-off README beside the cover letter and main text; "
                               f"it is never submitted, and no submitted document may depend on "
                               f"it). Supply each item in the documents, then update or delete the "
                               f"README")})
        if _sibling_authoritative:
            # The classified table is the inventory; prose notes below it are
            # not items (the 2026-12-01 checklist reported 59 for 56 rows + 3
            # "Detail notes" bullets).
            _tbl_rows, _ = manual_todo_rows_from_text(read_text_bounded(_handoff_path) or "")
            _rows = len(_tbl_rows) if _tbl_rows else count_manual_steps(_handoff_path)
            findings.append({
                "rule": "AUTH-2", "document": _handoff_path.name,
                "detail": (f"the package's author-to-complete checklist is the SIBLING "
                           f"`{_handoff_path.name}` with "
                           f"{_rows if _rows is not None and _rows >= 0 else '?'} "
                           f"item(s). It is outside the judged directory so publication can "
                           f"preserve the champion digest; supply each item and delete the "
                           f"checklist when it is empty")})
    # SUB-1: mixed revision tokens across the SUBMITTED set. The token is
    # a package id, so a rebuilt derived PDF that keeps the source token (the
    # 2026-12-01 SI PDF was rebuilt with 0.027 but kept an old token) makes the
    # journal package ambiguous. Advisory, because a read-only submitted PDF
    # the revision did not regenerate legitimately keeps its source token --
    # but the author must see which file carries which token.
    _pkg_raw = str((final_clean or {}).get("path") or "").strip()
    _pkg_dir = Path(_pkg_raw) if _pkg_raw else None
    if _pkg_dir is not None and _pkg_dir.is_dir():
        _tok_map = submitted_filename_tokens(_pkg_dir)
        if len(_tok_map) > 1:
            _detail = "; ".join(f"{tok}: {', '.join(rels)}"
                                for tok, rels in sorted(_tok_map.items()))
            findings.append({
                "rule": "SUB-1", "advisory": True, "document": "",
                "detail": ("the submitted set carries more than one revision token, so "
                           "the journal package does not read as one version: "
                           + _detail
                           + ". Rename a rebuilt derived PDF to the package token; a "
                             "read-only file you did not regenerate keeps its source token "
                             "and must be identified as such")})
    # BLIND-1 (2026-12-13): corpus text addressed to the reviewer/judge. The
    # README that told the judge to count only submitted files, and asked that
    # conflicts of interest not be declared, sits inside the corpus the panel
    # reads (rule 8) and is never edited (rule 9) -- so it is reported.
    _blind_dir = str((final_clean or {}).get("path") or "").strip()
    if _blind_dir and Path(_blind_dir).is_dir():
        for _row in scan_reviewer_directed_text(Path(_blind_dir))[:12]:
            if _row.get("coverage_gap"):
                findings.append({
                    "rule": "BLIND-1", "advisory": True, "document": _row["file"],
                    "detail": (f"scanner coverage gap: {_row.get('why') or 'unreadable'}. "
                               f"Reviewer-directed text in this file was NOT checked; "
                               f"inspect it and reword any judge-facing instruction")})
                continue
            findings.append({
                "rule": "BLIND-1", "advisory": True, "document": _row["file"],
                "detail": (f"line {_row['line']}: {_row['why']} -- "
                           f"`{_row['phrase']}` in \"{_row['excerpt']}\". The panel reads "
                           f"the whole corpus (rule 8), so text that instructs the scorer "
                           f"contaminates the ledger the champion is derived from (rule 6); "
                           f"the file is carried evidence and is never edited (rule 9), so "
                           f"remove or reword it in the source package")})
    handoff = hyg.get("handoff_readme") or {}
    if handoff.get("error"):
        findings.append({
            "rule": "AUTH-3", "document": AUTHOR_TO_COMPLETE_README,
            "detail": ("the publisher could not build/read the author checklist from the "
                       f"recorded open items: {handoff['error']}")})
    for problem in handoff.get("problems") or []:
        if isinstance(problem, dict):
            _doc = problem.get("file")
            _detail = problem.get("problem") or problem
        else:
            # The writer may report a malformed stage row as a STRING; calling
            # .get() on it crashed `decide` after publication (F021).
            _doc = AUTHOR_TO_COMPLETE_README
            _detail = str(problem)
        findings.append({
            "rule": "AUTH-3", "document": _doc, "advisory": True,
            "detail": f"hand-off marker coverage is UNVERIFIED in this file: {_detail}"})
    findings.extend(handoff_todo_readiness_findings(hyg, final_clean, _atc, bool(handoff)))
    for r in hyg.get("internal_artifacts") or []:
        findings.append({"rule": r.get("rule") or "PKG-1",
                         "document": r.get("file"), "detail": r.get("detail"),
                         # A file the scan could not read is a gap, not an
                         # accusation: reported, never gated (F11).
                         "advisory": bool(r.get("advisory") or r.get("gap")
                                          or r.get("coverage_gap"))})
    for rel in hyg.get("present_non_shippable") or []:
        findings.append({
            "rule": "PKG-1", "document": rel,
            "detail": ("this non-shippable by-product is present in the judged bytes; it was "
                       "not removed after the pin because publication preserves the scored "
                       "digest. The journal submission assembly excludes it; remove it from "
                       "the source and re-run the round before treating the directory as a "
                       "clean handoff.")})
    if hyg.get("duplicate_roles_error"):
        findings.append({
            "rule": "PKG-26", "advisory": True,
            "detail": ("the duplicate-submission-role scan could not run: "
                       f"{hyg['duplicate_roles_error']}")})
    for r in hyg.get("duplicate_roles") or []:
        findings.append({
            "rule": r.get("rule") or "PKG-26",
            "document": r.get("file"),
            "detail": r.get("detail")})
    # M19 is a formatting finding, but a published package that is over a
    # configured limit is not submission-ready. The ranking never gates on a
    # word count; readiness does, because the venue cap (or the operator's cover
    # letter total) is a submission rule and the NeoHeteroclitic package reached
    # `final_clean` at 5,550 words against a 3,750-word relaxed cap.
    length_info = ((final_clean or {}).get("lengths") or lengths or {})
    if length_info.get("error"):
        findings.append({
            "rule": "FMT-M19", "advisory": True,
            "detail": (f"the published-package length scan could not run "
                       f"({length_info['error']}); the abstract/main-text/cover-letter "
                       f"caps were NOT verified")})
    length_rows = list(length_info.get("over_limit") or [])
    for r in length_rows:
        section = str(r.get("section") or "section")
        if section == "cover letter":
            cap = r.get("total_max")
            if cap is None:
                continue
            words = r.get("total_words")
            detail = (
                f"the cover letter totals {words} words against the configured "
                f"{cap}-word total-content cap (salutation, body, disclosures and "
                f"signature): trim non-persuading boilerplate or obtain an explicit "
                f"exception; never remove a claim about the work to meet the count")
        else:
            cap = r.get("cap")
            words = r.get("words")
            detail = (
                f"the {section} is {words} words against the relaxed limit of "
                f"{cap} words: trim by removing redundancy, or obtain an explicit "
                f"exception; never delete scientific content to meet the count")
        findings.append({
            "rule": "FMT-M19", "document": r.get("document"), "detail": detail})
    # PKG-2 leftovers: the pointers the mechanical removal may not touch (a
    # structural file, a sentence carrying a live citation field). The ones it
    # DID remove are recorded in the readme/decision as resolved work, not as
    # findings -- chasing an already-removed pointer would be a false positive.
    # A coverage gap means the scan never ran, so it is advisory, never a
    # must-repair dangling reference (F247).
    for r in ((hyg.get("removed_dangling_references") or {}).get("remaining") or []):
        _gap = bool(r.get("coverage_gap") or r.get("gap"))
        detail = str(r.get("detail") or "")
        if not _gap and not detail.startswith("line "):
            detail = f"line {r.get('line')}: {r.get('reference')} -- {detail}"
        row = {
            "rule": r.get("rule") or "PKG-2", "document": r.get("file"),
            "detail": detail}
        if _gap:
            row["advisory"] = True
        findings.append(row)
    # The PUBLISH-TIME scan's rows: PKG-2 pointers the mechanical repair could
    # not remove, and the PKG-3 names the package carries nowhere. Until
    # 2026-10-15 this list was computed, recorded in the readme's own hygiene
    # block, and never reached `readiness.findings` -- so `--require-ready`
    # could not gate on the very rows the scan exists for.
    for r in hyg.get("non_submitted_references") or []:
        rule = r.get("rule") or "PKG-2"
        _gap = bool(r.get("coverage_gap") or r.get("gap"))
        # A coverage gap (the DOCX/PDF could not be read) has no line or
        # reference; formatting it as one printed "line 1: None" and counted it
        # as a must-repair dangling reference (F247).
        detail = (str(r.get("detail") or "") if _gap else
                  f"line {r.get('line')}: {r.get('reference')} -- {r.get('detail')}")
        row = {"rule": rule, "document": r.get("file"), "detail": detail}
        if _gap or str(r.get("severity") or "").lower() == "advisory" or rule == "PKG-3":
            # A name the package carries NOWHERE is reported for the author to
            # resolve, never gated: the pipeline cannot know whether the sentence
            # should ship the file, name a locator, or drop the pointer.
            row["advisory"] = True
        findings.append(row)
    for r in hyg.get("pdf_artifacts") or []:
        # A coverage-gap row (the inspector itself failed) is advisory: the
        # package is not accused of the defect the scan could not look for.
        findings.append({"rule": r.get("rule"), "document": r.get("document"),
                         "detail": r.get("detail"),
                         "advisory": bool(r.get("advisory") or r.get("gap"))})
    for r in hyg.get("front_matter_glue") or []:
        # The shapes the mechanical repair cannot split. Advisory: the space is
        # the author's (only they know where the name ends), but the delivered
        # file must not carry it unseen. A gap has no location/evidence pair,
        # so it keeps its own detail and the document the scan named (R04).
        detail = (str(r.get("detail") or "") if r.get("gap") else
                  f"{r.get('location') or ''}: {r.get('evidence')} -- "
                  f"{r.get('detail')}".strip(" -"))
        findings.append({"rule": r.get("rule") or "FMT-X2",
                         "document": r.get("document"),
                         "advisory": True, "detail": detail})
    for r in hyg.get("display_items") or []:
        # PKG-4: a cited figure the submission carries nowhere. Advisory on
        # purpose: shipping the figure, embedding it, or dropping the citation is
        # the author's call -- but the delivered status must name it (the
        # 2026-10-15 report: "Figure S3 is cited and has a legend, but it is not
        # in the submission").
        findings.append({"rule": r.get("rule") or "PKG-4", "document": r.get("file"),
                         "advisory": True, "item": r.get("reference"),
                         "detail": (str(r.get("detail") or "") if r.get("gap") else
                                    f"line {r.get('line')}: {r.get('reference')} -- "
                                    f"{r.get('detail')}")})
    for r in hyg.get("display_provenance") or []:
        # PKG-5 is BLOCKING, not advisory: the two shipped surfaces contradict
        # each other about a fact, and the author is the only one who can say
        # which side is right (the pipeline must not silently pick one).
        findings.append({"rule": r.get("rule") or "PKG-5", "document": r.get("file"),
                         "item": r.get("item"),
                         "detail": r.get("detail")})
    for r in hyg.get("contradictions") or []:
        # PKG-6/7/8/9 are BLOCKING like PKG-5, and for the same reason: one of the
        # two statements is false (or the identifier is unusable), and only the
        # author knows which. The operator's audit found the AI disclosure on BOTH
        # packages, the truncated commit in the Reporting Summary and the
        # caption/table unit mismatch -- none of which any delivered line named.
        findings.append({"rule": r.get("rule") or "PKG-6", "document": r.get("file"),
                         "detail": f"{r.get('evidence')} -- {r.get('detail')}".strip(" -")})
    # PKG-11/12/14/15/16 (2026-10-17): the package's own tables and letter
    # contradict each other or the analysis they carry. BLOCKING: one of the two
    # statements is wrong (a dropped study, a verdict written two ways, a prior
    # submission the letter denies), and only the author can say which side holds.
    pc = hyg.get("package_consistency") or {}
    if pc.get("error"):
        findings.append({"rule": "PKG-11", "advisory": True,
                         "detail": (f"the package self-consistency scans could not run "
                                    f"({pc['error']}); these classes were NOT checked")})
    for key in ("column_near_misses", "mcb_rule_conflicts", "pooled_table_mismatches",
                "form_software_coverage", "prior_submission_disclosure",
                "form_method_conflicts", "ranking_claim_conflicts",
                "recovered_structure_claims", "sd_estimator_ambiguity",
                "definition_overreach", "cited_note_negations",
                "single_cell_citation_mismatch", "caption_definition_gaps",
                "form_failure_claims", "document_read_gaps"):
        for r in pc.get(key) or []:
            # A coverage-gap row names its document in `document` and carries
            # file="" (F121), has no line (F198), and is a report of what the
            # scan could not inspect -- never a defect the package is accused of.
            _gap = bool(r.get("gap") or r.get("coverage_gap"))
            _line = r.get("line")
            findings.append({"rule": r.get("rule") or "PKG-11",
                             "document": r.get("document") or r.get("file"),
                             "advisory": bool(r.get("advisory") or _gap),
                             "detail": (str(r.get("detail") or "")
                                        if _gap or not _line else
                                        f"line {_line}: {r.get('detail')}")})
    for r in hyg.get("front_matter_gaps") or []:
        findings.append({"rule": r.get("rule") or "FMT-TP1", "document": r.get("file"),
                         "advisory": True, "detail": r.get("detail")})
    xfa = []
    for r in hyg.get("xfa_exports") or []:
        xfa.append({"document": r.get("document"), "export": r.get("export")})
    zu = hyg.get("zotero_unlinked") or {}
    if zu.get("requested"):
        for r in hyg.get("zotero_live_fields") or []:
            findings.append({
                "rule": "FMT-Z7", "document": r.get("file"),
                "detail": (f"{r.get('fields')} live Zotero citation field(s) remain in the "
                           f"published copy although flattening was requested: the offline "
                           f"refresh/flatten pass did not remove them (a refused refresh — the "
                           f"formatter's zotero_refresh.skip names the reason — or "
                           f"format_fix=off), so they were left live rather than frozen with "
                           f"unverified numbering; refresh it in Word/Zotero and re-run, or "
                           f"flatten it manually and re-verify")})
        for r in hyg.get("zotero_scan_gaps") or []:
            # The scan never saw these bytes, so it cannot say they carry no live
            # fields. Reporting them as clean is the silent-coverage defect (F081).
            findings.append({
                "rule": "FMT-Z7", "document": r.get("file"),
                "detail": (f"the Zotero live-field scan could not read this document "
                           f"({r.get('error')}), so the flatten gate never inspected it: "
                           f"whether live citation fields remain is UNKNOWN. Open it in "
                           f"Word/Zotero, refresh/flatten and re-verify, or fix the read "
                           f"failure and re-run")})
    # REV-1/REV-2: the champion's OWN open items. A package whose revision stage
    # handed the author work is not "ready" merely because the mechanical gates
    # are clean -- the 2026-10-15 audit of the two clean packages was exactly
    # this: `submission_ready: true` beside a hand-off list naming a Major
    # artwork defect and a data/manuscript contradiction. `readiness.findings`
    # is the one list the readme, decision.json and `--require-ready` all read.
    oi = (final_clean or {}).get("open_items") or {}
    if not isinstance(oi, dict):
        oi = {}
    _oi_items = open_items_rows(oi, "items")
    _oi_discarded = open_items_rows(oi, "discarded")
    for _prob in open_items_member_problems(oi):
        findings.append({
            "rule": "REV-0", "document": "",
            "detail": (_prob + "; the open author items it records are UNKNOWN, "
                       "so this package cannot be treated as submission-ready")})
    if oi.get("error") or oi.get("manual_steps_unreadable"):
        # The champion's open work is UNKNOWN when its ledger or hand-off list
        # cannot be read: reporting a clean readiness verdict here hid every
        # author item (F240; F23).
        findings.append({
            "rule": "REV-0", "document": "",
            "detail": ("the champion's revision ledger could not be read "
                       f"({oi.get('error') or 'hand-off checklist unreadable'}); the open "
                       "author items it records are UNKNOWN, "
                       "so this package cannot be treated as submission-ready until the "
                       "ledger is readable again")})
    for it in _oi_items:
        findings.append({
            "rule": "REV-1", "document": it.get("location") or it.get("id"),
            "item": it.get("id"), "status": it.get("status"),
            "check": it.get("check"), "severity": it.get("severity"),
            "detail": (f"the champion's own revision handed this item to the author "
                       f"({it.get('status')}; {it.get('check') or 'check'} "
                       f"{it.get('severity') or ''}): "
                       + str(it.get("evidence") or "see the hand-off list")).strip()})
    for it in _oi_discarded:
        findings.append({
            "rule": "REV-2", "document": it.get("location") or it.get("id"),
            "item": it.get("id"), "status": "discarded",
            "check": it.get("check"), "severity": it.get("severity"),
            "detail": (f"the champion's revision DISCARDED this finding and the round's "
                       f"auditor did not support the drop (audit verdict: "
                       f"{it.get('audit_verdict') or 'none'}): {it.get('evidence') or ''} "
                       f"-- a drop hides the finding from every later reader, so it is "
                       f"listed here for the author to re-check").strip()})
    _ms_n = oi.get("manual_steps_items")
    try:
        _ms_has_items = _ms_n is None or int(_ms_n) > 0
    except (TypeError, ValueError):
        _ms_has_items = True
    if (oi.get("manual_steps") and _ms_has_items
            and not (_oi_items or _oi_discarded)):
        findings.append({
            "rule": "REV-1", "document": Path(str(oi["manual_steps"])).name,
            "status": "manual-steps",
            "detail": (f"the champion's revision handed the author "
                       f"{oi.get('manual_steps_items') or 'an unstated number of'} manual "
                       f"item(s) (`{oi['manual_steps']}`); the delivered list is the sibling "
                       f"`{FINAL_CLEAN_STEPS_NAME}`")})
    # F042: the ledger's aggregate counts are authoritative too. A recorded
    # `manual-required: 3` with no/partial detail rows used to vanish, making
    # the package look ready. Emit a blocking row whenever a count exceeds the
    # rows that actually name that status.
    _seen_status = {}
    for it in _oi_items:
        _st = str(it.get("status") or "")
        _seen_status[_st] = _seen_status.get(_st, 0) + 1
    for _st, _n in (oi.get("statuses") or {}).items():
        try:
            _n = int(_n)
        except (TypeError, ValueError):
            continue
        _have = _seen_status.get(str(_st), 0)
        if _st in OPEN_ITEM_STATUSES and _n > _have:
            findings.append({
                "rule": "REV-0", "status": str(_st),
                "detail": (f"the champion's revision ledger records {_n} `{_st}` item(s) "
                           f"but only {_have} detail row(s) name that status; "
                           f"{_n - _have} open author item(s) would otherwise vanish, "
                           f"so the package cannot be treated as submission-ready "
                           f"until the ledger's rows are complete")})
    # The same coverage-gap row can arrive from two hygiene lists (the
    # dangling-reference leftovers and the publish-time non-submitted scan);
    # readiness.findings must not carry the same finding twice (F05).
    _seen_rows, _unique_findings = {}, []
    for _f in findings:
        _k = (_f.get("rule"), _f.get("document"), _f.get("detail"),
              _f.get("item"), _f.get("status"))
        if _k in _seen_rows:
            if _seen_rows[_k].get("advisory") and not _f.get("advisory"):
                _seen_rows[_k].pop("advisory", None)
            continue
        _seen_rows[_k] = _f
        _unique_findings.append(_f)
    findings = _unique_findings
    # An evidence-area finding is real but does not gate "submission-ready":
    # nothing in `raw-data/` is uploaded (p05 explains the downgrade).
    _evidence_only = mark_evidence_only_advisory(findings)
    blocking = [f for f in findings if not f.get("advisory")]
    return {"submission_ready": not blocking, "findings": findings,
            "blocking_findings": len(blocking),
            "evidence_only_findings": _evidence_only,
            "advisory_findings": len(findings) - len(blocking), "xfa_exports": xfa,
            "open_items": {"run": oi.get("run"), "kind": oi.get("kind"),
                           "items": len(_oi_items),
                           "discarded": len(_oi_discarded),
                           "statuses": oi.get("statuses") or {},
                           "manual_steps": oi.get("manual_steps"),
                           "manual_steps_items": oi.get("manual_steps_items"),
                           "list": _oi_items + _oi_discarded}}


def collect_residuals(ctx: Ctx) -> dict:
    """Residual items the pipeline itself recorded on its runs.

    These are the leftovers an operator would otherwise find by reading the
    delivered documents: a `searchable` hand-off marker the lookup engine could
    already answer, a review whose decision tables were closed with one
    boilerplate sentence, or numbers in the abstract/legends that no shipped
    data table proves.

    Two lists, because they gate differently. GATING items are ones the pipeline
    KNOWS how to state and the deliverable contradicts (an answered marker, an
    unfilled/boilerplate decision table, an integration row that would undo a
    resolved finding): with `--residual-gate` (on by default) they become
    decision problems (exit 5). ADVISORY items are unresolved questions the
    operator may legitimately decide to ship (a number no shipped file proves):
    they are recorded and printed, never gated. Everything is always recorded in
    decision.json / the decision report.
    """
    items, gating, advisory = [], [], []

    def add(text: str, gate: bool) -> None:
        items.append(text)
        (gating if gate else advisory).append(text)

    _runs = ctx.state.get("runs") if isinstance(getattr(ctx, "state", None), dict) else {}
    _run_members = (_runs.values() if isinstance(_runs, dict) else [])
    for rec in sorted((r for r in _run_members if isinstance(r, dict)),
                      key=lambda r: str(r.get("id"))):
        if rec.get("status") != "done":
            continue
        kind, rid = rec.get("kind"), rec.get("id")
        # `Ctx.load` does not validate run members: a truthy scalar here is a
        # damaged record, not an AttributeError out of `decide` (F09).
        _res = rec.get("residual")
        res = _res if isinstance(_res, dict) else {}
        if kind in ("revise", "integrate", "rewrite", "revision_repair"):
            _atc = author_to_complete_mode_of(ctx)
            if res.get("handoff_marker_scan_error"):
                # The marker COUNT is unknown; a gate that could not run must
                # not be reported as a clean package.
                add(f"{rid}: the hand-off-marker scan FAILED "
                    f"({res['handoff_marker_scan_error']}); the delivered package's marker "
                    f"state is UNKNOWN -- repair the unreadable/broken file and re-run the "
                    f"stage before shipping", gate=True)
            _cfg = getattr(ctx, "cfg", None) or {}
            _author_tokens = normalize_author_tokens(_cfg.get("author_tokens"))
            _canonical_tolerated = (
                author_token_key(AUTHOR_TO_COMPLETE_TOKEN) in {
                    author_token_key(t) for t in _author_tokens
                    if author_token_key(t)})
            _residual_markers = res.get("residual_handoff_markers")
            if _residual_markers is None:
                _residual_markers = res.get("handoff_markers")
            if _residual_markers and _atc != "document":
                # `readme` / `off`: the operator's policy is that no document
                # carries the "[AUTHOR_TO_COMPLETE: ...]" token, so every marker
                # still in the delivered package is a defect of that package
                # (not the neutral hand-off it is under `document`). A marker
                # the configured `author_tokens` tolerate is not residual (F26).
                _residual_files = (
                    res.get("residual_handoff_marker_files")
                    if "residual_handoff_marker_files" in res
                    else (res.get("handoff_marker_files") or []))
                add(f"{rid}: {_residual_markers} hand-off marker(s) are still in the "
                    f"delivered package although this root runs with "
                    f"`author_to_complete: {_atc}` "
                    f"({', '.join(_residual_files[:5])}); the item "
                    f"belongs in the document or in the package's own "
                    f"{handoff_target(_atc)}, never "
                    f"as a marker inside a file that ships", gate=True)
            if res.get("answerable_placeholders") and not _canonical_tolerated:
                add(f"{rid}: {res['answerable_placeholders']} searchable hand-off marker(s) "
                    f"that the lookup engine answered are still in the delivered package "
                    f"(see runs/{rid}/work/PLACEHOLDER_LOOKUP.md)", gate=True)
            if (res.get("searchable_placeholders") and not res.get("answered_kinds")
                    and not _canonical_tolerated):
                add(f"{rid}: {res['searchable_placeholders']} searchable hand-off marker(s) are "
                    f"still in the delivered package and the sandbox carries no lookup verdict "
                    f"for them -- write the verified fact (or the verified negative with its "
                    f"search date) into the document, run the lookups where the network is "
                    f"reachable (`--placeholder-lookup online`), or re-run `decide "
                    f"--non-residual-gate` to record them as advisory only", gate=True)
        if kind in ("revise", "integrate", "revision_repair") \
                and res.get("unsourced_numbers_in_abstract_legends"):
            add(f"{rid}: {res['unsourced_numbers_in_abstract_legends']} number(s) in the "
                f"abstract/legends are not proved by any shipped data table", gate=False)
        if kind == "integrate":
            _led = rec.get("diff_ledger")
            led = _led if isinstance(_led, dict) else {}
            for undo in (led.get("undoes") or [])[:4]:
                add(f"{rid}: an integration ledger row would UNDO a resolved finding ({undo})",
                    gate=True)
            if led.get("rows") and led.get("missing_artifact"):
                add(f"{rid}: {len(led['missing_artifact'])} integration ledger row(s) carry no "
                    f"per-difference artifact", gate=True)
        if kind == "guided_review":
            # `artifact_quality` is schema-accepted as any JSON value; `.items`
            # on a scalar aborted the residual gate before the decision report.
            _quality = rec.get("artifact_quality")
            if _quality is not None and not isinstance(_quality, dict):
                add(f"{rid}: the recorded decision-artifact quality is malformed "
                    f"({type(_quality).__name__}, expected an object), so its per-artifact "
                    f"problem list cannot be read", gate=True)
                _quality = {}
            for rel, probs in sorted(_quality.items()):
                # `artifact_quality_report` only records an artifact that HAS
                # problems, so an empty/non-list value is a malformed record.
                # Indexing it raised IndexError and aborted `decide` before any
                # report was written; it must become a gate item instead (F100).
                if isinstance(probs, (list, tuple)):
                    prob = str(probs[0])[:140] if probs else \
                        "(the record carries an EMPTY problem list)"
                else:
                    prob = str(probs)[:140] if probs is not None else "(missing problem list)"
                add(f"{rid}: decision artifact {rel}: {prob}", gate=True)
            for prob in _as_list_of_text(rec.get("discovery_contract")):
                add(f"{rid}: discovery round: {str(prob)[:160]}", gate=True)
        if kind == "cold_start_review":
            _pr = rec.get("cold_start_review")
            pr = _pr if isinstance(_pr, dict) else {}
            if pr.get("mismatches"):
                add(f"{rid}: {len(pr['mismatches'])} probe verifier(s) whose re-run did not "
                    f"reproduce the declared value "
                    f"({', '.join(str(x) for x in pr['mismatches'][:4])}): a computation the "
                    f"probe cannot reproduce is a correctness blocker", gate=True)
            if pr.get("findings"):
                _pf = _as_list_of_text(pr["findings"])
                _more = (f", ... and {len(_pf) - 6} more" if len(_pf) > 6 else "")
                add(f"{rid}: {len(_pf)} independent probe finding(s) "
                    f"({', '.join(str(x) for x in _pf[:6])}{_more}) -- filed as X-9xx "
                    f"rows for the round's revision arms", gate=False)
    return {"items": items, "gating": gating, "advisory": advisory,
            "count": len(items), "gating_count": len(gating), "advisory_count": len(advisory)}


_REVISION_REPAIR_FIELDS = ("status", "rows", "rolled_back", "rollback_unsafe",
                           "rollback_error", "error", "skip_reason", "ledger",
                           "audit_status")


def revision_repair_summary(stored) -> dict:
    """The bounded-repair outcome carried by a round record, or {}.

    `p08` records `rec["revision_repair"]` on the run record; the decision used
    to read it nowhere, so an arm whose own revision audit confirmed defects
    that its repair did NOT apply reached a certified champion with no mention
    in decision.json or DECISION_REPORT.md (F014). Only the reportable fields
    are copied (the repair ledger can be large).
    """
    rec = stored if isinstance(stored, dict) else {}
    rep = rec.get("revision_repair")
    if not isinstance(rep, dict) or not rep:
        return {}
    return {k: rep.get(k) for k in _REVISION_REPAIR_FIELDS if k in rep}


def revision_repair_record(ctx, rd) -> dict:
    """The bounded-repair outcome of a decided round's CHAMPION-producing run.

    `p08` records `revision_repair` on the RUN record, not on the round record;
    the round record is what `rounds_data` carries. Resolve the producing run
    from the round's own pin (`produced_by_run`), as
    `champion_producing_run()` does for the hand-off list. A round record that
    carries the outcome directly is also accepted (older fixtures/tests).
    """
    rd = rd if isinstance(rd, dict) else {}
    direct = revision_repair_summary(rd.get("stored") or {})
    if direct:
        return direct
    if ctx is None:
        return {}
    pin = rd.get("pin") or {}
    if not isinstance(pin, dict) or not pin:
        stored = rd.get("stored") or {}
        pin = find_pin(ctx, stored.get("pin_id")) or {}
    rid = pin.get("produced_by_run") if isinstance(pin, dict) else None
    run = (ctx.state.get("runs") or {}).get(rid) if rid else None
    summary = revision_repair_summary(run or {})
    if summary:
        return summary
    # The champion can be the UN-REPAIRED a{k} arm: the repair record then
    # lives on the chain run (`r{k}_a{k}r_repair`), not on the revise run the
    # pin names. Resolve the arm's chain so a confirmed-but-unapplied plan is
    # recorded, and a skipped repair is visible to `revision_repair_failures()`.
    m = re.fullmatch(r"r(\d+)_a(\d+)_revise", str(rid or ""))
    if not m:
        return {}
    # A damaged/agent-written run id can carry a >4300-digit group, which int()
    # refuses. A run number is a short id, so an unbounded group is a malformed
    # record, not a decide/report crash (F31).
    _r, _j = bounded_int(m.group(1)), bounded_int(m.group(2))
    if _r is None or _j is None:
        return {}
    r, j = _r, _j - 1
    arec = ctx.run(rid_revision_audit(r, j))
    rrec = ctx.run(rid_revision_repair(r, j))
    vrec = ctx.run(rid_repair_verify(r, j))
    audit = (arec or {}).get("revision_audit"); audit = audit if isinstance(audit, dict) else {}
    _audit_status = str((arec or {}).get("status") or "")
    if arec is not None and _audit_status != "done":
        # The MANDATORY audit never completed (non-optional, rule 13): a decision
        # re-derived from that state must say so, not read the repair's "audit
        # plan is empty" skip as "nothing to repair" (rule 1/1C/10).
        return {"status": "audit_failed",
                "audit_status": _audit_status or "missing",
                "error": (str((arec or {}).get("last_error") or "")
                          or f"the revision audit did not finish (status "
                             f"{_audit_status or 'missing'})"),
                "rows": int(audit.get("rows") or 0)}
    repair = revision_repair_summary(rrec or {})
    if not repair and rrec is not None and rrec.get("status") in ("failed", "skipped"):
        # A skipped/failed repair never ran its postcheck, so it carries no
        # `revision_repair` block; its run status IS the reportable outcome.
        repair = {"status": str(rrec.get("status")),
                  "error": str(rrec.get("last_error") or ""),
                  "rows": int(audit.get("rows") or 0)}
    if repair:
        repair = dict(repair)
        repair.setdefault("audit_status", _audit_status)
        return repair
    if audit.get("status") == "done" and int(audit.get("rows") or 0) > 0:
        # The audit confirmed rows but no repair/verification record exists at
        # all: that is the strongest form of the unrepaired-defect gap.
        return {"status": "not_run", "rows": int(audit.get("rows") or 0),
                "error": "the revision audit confirmed defect(s) but the bounded repair "
                         "did not run; the un-repaired arm was judged"}
    _rv = vrec.get("repair_verify") if isinstance(vrec, dict) else {}
    _warn = _rv.get("warnings") if isinstance(_rv, dict) else None
    if isinstance(_warn, list) and _warn:
        return {"status": "unverified", "error": "; ".join(str(w) for w in _warn[:3])}
    return {}


def revision_repair_failures(rounds_data, ctx=None) -> list:
    """[{round, status, ...}] for every decided round whose bounded repair failed.

    A `skipped` repair is reportable when its skip is NOT the legitimate empty
    plan: a chain step skipped because the audit failed or the plan was invalid
    is a mandatory post-revise audit that produced no usable plan, and the
    decision must name it (otherwise certification reports nothing).
    """
    out = []
    for rd in rounds_data or ():
        summary = revision_repair_record(ctx, rd)
        status = str(summary.get("status") or "")
        reason = str(summary.get("error") or summary.get("skip_reason") or "")
        if status in ("", "done"):
            # A successful repair is not a failure. Including it here made a
            # repaired champion report "the bounded repair FAILED" in the
            # decision and certification even though its ledger applied every
            # confirmed row.
            continue
        if status == "skipped" and "audit plan is empty" in reason \
                and str(summary.get("audit_status") or "") == "done":
            # The ONE legitimate skip: the audit ran and confirmed nothing to
            # repair. Anything else (an audit that never finished, a plan that
            # was invalid) is reported below.
            continue
        if status:
            out.append({"round": rd.get("round"), **summary})
    return out


def build_decision_report(ctx: Ctx, rounds_data: list, integrity: dict,
                          problems: list, final: dict, win_lengths=None,
                          final_clean=None, revision_token=None, win_format=None,
                          format_gate: bool = False, format_problems=None,
                          certification: dict = None) -> str:
    # Values the per-round loop below binds (`r`, `agg`, `stored`, `plan`).
    # Defaulted here so a caller with NO completed round -- an observer, a test,
    # a report rebuilt by hand -- gets a readable report instead of the
    # UnboundLocalError the 2026-10-15 hand-off work hit (2026-10-15).
    r, agg, stored, plan = 0, {}, {}, {}
    sel = {}
    config_line = (f"Config: rounds={ctx.rounds_count()} judges/version={judges_config_note(ctx)} "
                   f"integrators/round={integrators_config_note(ctx)} "
                   f"| source: `{ctx.cfg.get('source')}`")
    L = _load_pipeline_module("paper_pipeline_parts/decision_report.py").header_lines(
        generated=utcnow(), root=ctx.root, version=VERSION, config_line=config_line,
        venue_lines=venue_status_lines(ctx), certification=certification,
        verdict=certification_label(certification) if certification else "",
        decision=decision_label(certification) if certification else "",
        submission=submission_label(certification) if certification else "",
        clean_readme_name=FINAL_CLEAN_README_NAME,
        clean_dirname=final_clean_dirname(ctx.root), integrity=integrity,
        pin_count=len(ctx.state.get("pinned") or []), problems=problems)
    L.append("## 1. Final answer")
    L.append("")
    pin = final["pin"] or {}
    L.append(f"The round-{final['round']} champion is **{final['stored'].get('champion')}**, "
             f"pinned at `{final['stored'].get('pin_path')}` "
             f"(digest `{str(pin.get('digest'))[:16]}…`).")
    L.append("")
    _winner_rel = str(final["stored"].get("winner_dir") or "").strip()
    _winner_dir = None
    _winner_ok = False
    if _winner_rel:
        try:
            _winner_dir = contained_under(ctx.root, _winner_rel)
            _winner_ok = bool(_winner_dir and _winner_dir.is_dir()
                              and not _winner_dir.is_symlink())
        except SystemExit:
            _winner_ok = False
    _pin_digest_recorded = bool(pin.get("digest"))
    if _winner_ok and _pin_digest_recorded:
        L.append(f"The same CORPUS is published for review at "
                 f"`{_winner_rel}/` directly under the pipeline root (the directory also "
                 f"carries the difference-tracking auxiliaries `*.tracking-*` the round "
                 f"close writes beside it; those are excluded from the corpus digest). "
                 f"Every round's winner "
                 f"lives in its own `round<R>_winner/` directory, and each one's corpus is "
                 f"digest-verified against its pin by `run`/`decide`.")
    else:
        _why = ("the winner directory is MISSING or is not a real directory"
                if not _winner_ok else
                "the pin record carries no digest, so byte-identity was NOT verified")
        L.append(f"The winner directory recorded for review is "
                 f"`{_winner_rel or '(missing)'}/`, but it cannot be presented as a "
                 f"digest-verified answer: {_why}.")
    L.append("")
    if final_clean and final_clean.get("path"):
        _pin_digest = final_clean.get("pin_digest")
        _renamed_n = int(final_clean.get("renamed") or 0)
        if _renamed_n:
            _identity = (
                f"the judged payload's pre-increment digest matches the pin "
                f"`{str(_pin_digest)[:16]}…`; publication then advanced {_renamed_n} "
                f"generation counter(s) and repointed the references"
                if _pin_digest else
                "publication advanced the generation counter, but the pin record carries "
                "no digest, so identity to a pin was NOT verified")
        else:
            _identity = (f"the judged payload is digest-identical to the pin "
                         f"`{str(_pin_digest)[:16]}…`"
                         if _pin_digest else
                         "the pin record carries no digest, so digest-identity to a pin was "
                         "NOT verified")
        _judged_n, _book_n, _total_n = _final_clean_file_counts(final_clean)
        _count_text = f"{_judged_n} judged file(s)"
        if _book_n:
            _count_text += (f" plus {_book_n} pipeline bookkeeping file(s) "
                            f"({_total_n} file(s) in the directory)")
        L.append(f"**Clean version for a new round:** `{final_clean['path']}` "
                 f"({_count_text}, digest `{str(final_clean['digest'])[:16]}…`; "
                 f"{_identity}). "
                 f"Its judged payload is the champion corpus with no scratch, no auxiliaries and no self-written "
                 f"reports, so it can seed the next pipeline run directly. Its certification "
                 f"status and provenance are in the SIBLING `{FINAL_CLEAN_README_NAME}` "
                 f"(the directory itself stays byte-clean manuscript content).")
        _zip = final_clean.get("zip") or {}
        if _zip.get("ok") and _zip.get("path"):
            L.append(f"It is also compressed, the directory KEPT, as `{_zip['path']}` "
                     f"({_zip.get('files', '?')} file(s), {_zip.get('bytes', '?')} bytes) "
                     f"for handing the package over.")
        elif _zip.get("path") and not _zip.get("ok"):
            L.append(f"NO package archive was written ({_zip.get('error') or 'unknown error'}); "
                     f"the directory is kept for handing the package over.")
        L.append("")
        L.append(f"```\npython paper_refine_pipeline.py setup --source {final_clean['path']} "
                 f"--root <new-root>\n```")
    elif final_clean and final_clean.get("skipped"):
        L.append(f"**Clean version for a new round: NOT (re)built** -- "
                 f"{final_clean['skipped']}. (The directory is rebuilt on every `decide` when "
                 f"the champion corpus is available; the status file "
                 f"`{FINAL_CLEAN_README_NAME}` records the certification verdict either way.)")
    if final_clean:
        _oi = final_clean.get("open_items") or {}
        if not isinstance(_oi, dict):
            _oi = {}
        _rows = open_items_rows(_oi, "items")
        _drops = open_items_rows(_oi, "discarded")
        if _rows or _drops or (_oi.get("manual_steps") and _oi.get("manual_steps_items")):
            L.append("")
            L.append(f"**Open item(s) the champion's own revision handed to the author "
                     f"({len(_rows)} unresolved"
                     + (f", {len(_drops)} discarded without the auditor's support"
                        if _drops else "")
                     + ").** These items are readiness findings: under `decide --require-ready` "
                       "they block certification, and without that gate they are reported "
                       "outside the process verdict. The package is not submission-ready until "
                       "they are resolved. They "
                       "come from the champion's producing run "
                       f"`{_oi.get('run')}` ({_oi.get('kind') or 'stage'})"
                     + (", whose ledger counts by status are "
                        + ", ".join(f"{k}={v}" for k, v in
                                    sorted((_oi.get('statuses') or {}).items()))
                        if _oi.get("statuses") else "")
                     + f"; the full list is the sibling `{FINAL_CLEAN_STEPS_NAME}` and "
                       f"`readiness.open_items` in `reports/decision.json`:")
            for it in _rows[:16]:
                L.append(f"  - `{it.get('id')}` [{it.get('status')}] "
                         f"{str(it.get('check') or '')} {str(it.get('severity') or '')}".rstrip()
                         + (f" -- {str(it.get('location'))[:150]}" if it.get("location") else ""))
            if len(_rows) > 16:
                L.append(f"  - … and {len(_rows) - 16} more")
            for it in _drops[:6]:
                L.append(f"  - `{it.get('id')}` [DISCARDED by the reviser; the auditor's "
                         f"verdict was `{it.get('audit_verdict') or 'none'}`] "
                         + (f"-- {str(it.get('location'))[:150]}" if it.get("location") else ""))
    L.append("")
    if revision_token and revision_token.get("token"):
        _rt_seen = revision_token.get("tokens_seen") or []
        _rt_state = revision_token_status_label(revision_token)
        L.append(f"**Revision token of the final winner (content-hash version ID):** "
                 f"`{revision_token['token']}` over {revision_token['files']} payload file(s) "
                 f"(tokens seen in filenames: {', '.join(str(x) for x in _rt_seen) or 'none'}"
                 f"; {_rt_state})"
                 f". Applying the token never changes it: the computation removes every "
                 f"exact -0x+12-hex token everywhere before hashing (external URLs excepted).")
        L.append("")
    cap_note = (final["pin"] or {}).get("captions")
    cap_ok, cap_text = caption_gate(cap_note)
    L.append(f"Figure-caption check (M18, code-side proxy over the pinned winner): {cap_text}")
    if not cap_ok:
        L.append("")
        L.append(f"**NOTE (advisory only): the final winner still carries a caption over the "
                 f"suggested {caption_limit_of(ctx)}-word length.** The caption suggestion is a "
                 "reporting rule of this pipeline, never a gate: the winner keeps its place in "
                 "the ranking, and no version is made ineligible by caption length. Compress it "
                 "by hand (redundancy only, never by deleting content) if the author agrees, and "
                 "check the 'figure-like line(s) NOT recognised' notes above -- the code-side "
                 "scan may also have missed or mis-measured the caption the agents' M18 sweep "
                 "knows about.")
    L.append("")
    L.append("**Abstract/main-text length check (M19, code-side proxy over the pinned winner; "
             f"advisory).** {length_note(win_lengths)} "
             f"{relaxation_note(venue_profile_of(ctx, required=False))}. "
             "Words are counted as "
             "maximal runs of non-space characters with a newline treated as space, and the "
             "agents' M19 sweep (not this proxy) is authoritative. An over-cap section is a "
             "formatting-tier item: the winner keeps its place in the ranking, is never made "
             "ineligible, and compression -- when possible -- may only remove redundancy, never "
             "scientific content.")
    L.append("")
    L.append("**OOXML style/formatting check (code-side proxy over the pinned winner; "
             f"advisory unless `decide --format-gate`).** {format_note(win_format)} "
             "The scan reads the WordprocessingML the text-only corpus drops: break-only "
             "paragraphs (the blank-page cause), header-on-title-page, tracked changes and "
             "proofing marks, hand-formatted legend spacing, heading style drift, unintended "
             "italics (Zotero bibliography/citation fields are reported as field-protected: fix "
             "the CSL style or unlink the fields for the submission copy), mixed URL/email "
             "treatment, mixed quotation marks and em-dash density. Mechanical findings can be "
             "repaired with `python paper_docx_format.py fix FILE.docx --out FILE.fixed.docx` "
             "(byte-level edits, text identity verified, `docx validate` when available); the "
             "remaining rows are editorial/policy items for the author.")
    _fmt_problems = list(format_problems or [])
    if _fmt_problems:
        L.append("")
        L.append("High-severity formatting problems"
                 + (" (gate ENABLED: the decision is not certified)" if format_gate else "")
                 + ":")
        for p in _fmt_problems[:12]:
            L.append(f"- {p}")
    L.append("")
    _stop = state_dict(ctx.state.get("stopped_early"))
    if _stop and rounds_data and (
            int(_stop.get("after_round") or -1) != int(rounds_data[-1]["round"])
            or int(_stop.get("planned_rounds") or -1) != int(ctx.rounds_count())):
        # A stop record from an earlier invocation is stale once a later round
        # was decided; it must not describe this run's round model.
        _stop = {}
    if _stop:
        L.append(f"The round model ran {_stop.get('after_round')} of "
                 f"{_stop.get('planned_rounds')} planned rounds and then STOPPED EARLY under "
                 f"`{_stop.get('rule')}`: {_stop.get('reason')} "
                 f"({_stop.get('no_progress_streak')} consecutive no-progress round(s); the "
                 f"stopping rule is pre-registered and the last completed round is the answer).")
    else:
        try:
            _stop_after_n = int((ctx.cfg or {}).get('stop_after_no_progress') or 0)
        except (TypeError, ValueError, OverflowError):
            # `1e400` in pipeline_config.json revives as inf; int(inf) raised
            # OverflowError and aborted the decision report after re-derivation.
            _stop_after_n = 0
        L.append("The round model is fixed-length: exactly "
                 f"{ctx.rounds_count()} rounds ran (or are running). There is no early stop, no "
                 "convergence test, and no skip-ahead on a non-improving round"
                 + ("; `setup --stop-after-no-progress K` turns the pre-registered adaptive stop "
                    "on." if not _stop_after_n else "."))
    L.append("")

    L.append("## 2. Per-round results")
    L.append("")
    for rd in rounds_data:
        r = rd["round"]
        agg, sel, stored = rd["agg"], rd["sel"], rd["stored"]
        L.append(f"### Round {r}")
        L.append("")
        L.append(f"- field: {agg['field_size']} member(s) — "
                 f"`{', '.join(agg['field'])}`")
        L.append("- the member table below reports each member's scores, burden and digest.")
        if (agg.get("diagnostics") or {}).get("auto_promoted"):
            L.append("- judge panel: **SKIPPED** — the round was auto-promoted by "
                     "`--champion-select`; no directed scores exist and no ranking key was "
                     "consulted. The result is PROVISIONAL, never a certified panel result.")
        else:
            if agg.get("scores_per_version") is None:
                L.append("- score set: PER-VERSION (a judge-session selector defined "
                         "different panels; see `scores_per_version_by_version`)")
            else:
                L.append(f"- score set: {agg['scores_per_version']} directed scores per version "
                         f"= 2 * {round_judges(ctx, r)} * ({agg['field_size']} - 1)")
            L.append(f"- judges per version: {round_judges(ctx, r)} "
                     f"({agg['diagnostics']['sheets_used']}/{agg['diagnostics']['sheets_expected']} "
                     f"sheets usable)")
        L.append(f"- champion: **{stored.get('champion')}**"
                 + (f" (pin `{stored.get('pin_path')}`, digest "
                    f"`{str(stored.get('pin_digest'))[:16]}…`)" if stored.get("pin_digest") else ""))
        if stored.get("champion") == A1_ID and stored.get("champion_rep") \
                and stored.get("champion_rep") != A1_ID:
            L.append(f"  - the champion is the round's own base: no fresh arm measurably "
                     f"outranked it (it was scored here as the content-identical member "
                     f"`{stored.get('champion_rep')}`), so the round kept the incumbent instead "
                     f"of stepping backwards. Nothing was lost: the base is the input this round "
                     f"started from.")
        L.append(f"- winner directory: `{stored.get('winner_dir') or '(not published)'}/` "
                 f"(same content as the pin)")
        _repair = revision_repair_record(ctx, rd)
        if _repair.get("status") == "failed":
            L.append(
                "- bounded repair: **FAILED** — "
                + str(_repair.get("error") or "the repair did not complete the plan")
                + f" ({_repair.get('rows', '?')} planned row(s); "
                + ("the audited pre-repair package was restored"
                   if _repair.get("rolled_back") else
                   "the rejected edits could NOT be rolled back")
                + "). The confirmed repair-plan rows were NOT applied to this package; "
                  "the unresolved defects remain visible in the arm's revision audit.")
        elif _repair.get("status") == "done":
            _ledger = _repair.get("ledger") or {}
            L.append(f"- bounded repair: done ({_repair.get('rows', '?')} planned row(s)"
                     + (f"; ledger {_ledger}" if _ledger else "") + ")")
        # `field_dropped` is schema-accepted as any JSON value; iterating a
        # string and indexing its characters (or a list of non-objects) aborted
        # the report after the expensive scan had already run.
        _dropped = stored.get("field_dropped")
        if isinstance(_dropped, list):
            if _dropped:
                L.append("- field deduplication (by content digest, first occurrence wins):")
                for d in _dropped:
                    if isinstance(d, dict):
                        L.append(f"  - `{d.get('id')}` dropped — {d.get('reason')}")
                    else:
                        L.append("  - a malformed deduplication entry could not be "
                                 f"rendered: {str(d)[:120]}")
        elif _dropped:
            L.append("- field deduplication: the recorded value is DAMAGED and could not be "
                     f"rendered ({type(_dropped).__name__})")
        # `panel_gaps` is schema-accepted as any JSON value: `.get` on a
        # truthy string/list aborted the report after decision.json/publication
        # (F038).
        _pg = stored.get("panel_gaps")
        if isinstance(_pg, dict) and _pg:
            L.append("- PANEL GAPS recorded for this round (the round was decided only after the "
                     "panel was restored; if the gaps are still listed in the run audit, re-run "
                     "the failing judge session):")
            _pg_gaps = _pg.get("gaps")
            for g in (_pg_gaps if isinstance(_pg_gaps, list) else []):
                L.append(f"  - `{g}` was short of directed scores")
        L.append("")
        rows = []
        champ_rep = stored.get("champion_rep") or stored.get("champion")
        # Both readers below were `(value or {})`/`(value or [])`: a truthy
        # scalar passed straight through to `.get`/iteration and aborted the
        # report. A non-object/non-list record is treated as absent here.
        _tiebreak = stored.get("tiebreak_inputs")
        tiebreak_inputs = _tiebreak if isinstance(_tiebreak, dict) else {}
        _selection = stored.get("selection")
        _selection = _selection if isinstance(_selection, dict) else {}
        _ranking = _selection.get("ranking")
        _ranking = _ranking if isinstance(_ranking, list) else []
        base_reps = {str(t.get("rep") or t.get("id"))
                     for t in _ranking
                     if isinstance(t, dict) and t.get("is_base")}
        for vid in agg["field"]:
            s = agg["stats"][vid]
            ti = tiebreak_inputs.get(vid) or {}
            writing = ti.get("writing_remaining")
            if _missing_count(writing):
                if vid == A1_ID or vid in base_reps:
                    writing = round_writing_remaining(ctx, r)
                elif vid == ORIGINAL_ID:
                    writing = original_writing_remaining(ctx, r, agg)
                elif is_fresh_vid(vid):
                    writing = candidate_tiebreak_inputs(ctx, r, vid)[1]
            rows.append([vid, f"{s['n']}/{s['expected_n']}",
                         f"{s['median']:g}" if s["median"] is not None else "-",
                         f"{s['mean']:.2f}" if s.get("mean") is not None else "-",
                         f"{s['iqr']:g}" if s["iqr"] is not None else "-",
                         f"{s['vs_original']:g}" if s["vs_original"] is not None else "-",
                         f"{s['vs_base']:g}" if s.get("vs_base") is not None else "-",
                         _count_cell(ti.get("critical_remaining")),
                         _count_cell(writing),
                         ("exempt (base)" if s.get("is_base") else
                          {True: "yes", False: "NO", None: "-"}[s.get("anti_regression_ok")]),
                         f"{s['judges_seen']}/{s['judges_expected']}",
                         f"{s.get('author_placeholders') or 0}",
                         "CHAMPION" if vid == champ_rep else ""])
        L.append(_tbl(rows, ["member", "scores", "median", "mean", "IQR", "vs_original",
                             "vs_base", "critical", "writing", "eligible", "judges",
                             "hand-off", "note"]))
        # The ISSUE CENSUS: raw judge-ledger rows, counted per version, tier
        # and severity. No deduplication is applied.
        census = agg.get("issue_census") or {}
        if census:
            L.append("")
            L.append("**Issue census (raw judge ledger rows, no dedup):** `own` = the "
                     "version's own sweep sessions (`introduced` rows), `peer` = the other "
                     "versions' comparisons against it (`resolved` rows). Every judge-authored "
                     "row counts as filed; nothing is merged across sessions or sheets. "
                     "`per session` divides by the sessions that COULD mention the version "
                     "(field-size-stable); `own rate`/`peer rate` divide by the opportunities. "
                     f"Tier and severity tables: `reports/round{r}_issue_census.csv`; the "
                     f"canonical severity_tier_category matrix is "
                     f"`reports/round{r}_issue_matrix.csv`, and the pairwise target/opponent/"
                     f"judge table is `reports/round{r}_pairwise_defects.md`.")
            L.append(_tbl(issue_census_table(agg), list(ISSUE_CENSUS_TABLE_HEAD)))
        # The incumbent margin is the number a human reads before trusting a
        # "progress" claim, but it is deliberately NOT a ranking key (a 2*judges
        # pair is one outlier session away from flipping): print the pair's own
        # sign counts next to it so the margin cannot be mistaken for a decision.
        margin_lines = []
        for vid, s in agg["stats"].items():
            vals = list(s.get("vs_base_vals") or [])
            if not vals:
                continue
            wins = sum(1 for x in vals if x > 0)
            losses = sum(1 for x in vals if x < 0)
            ties = len(vals) - wins - losses
            margin_lines.append(f"`{vid}`: vs_base median {s.get('vs_base')!r} over {len(vals)} "
                                f"directed score(s) — {wins} win / {losses} loss / {ties} tie "
                                f"(REPORTED, never a ranking input)")
        if margin_lines:
            L.append("")
            L.append("**Incumbent margin (reported only — the ranking key does not use it):**")
            L.extend(f"- {ln}" for ln in margin_lines)
            L.append("")
            L.append("Per-round champion statistics come from DIFFERENT panels and different "
                     "fields: a champion's score in one round is not comparable with the same "
                     "content's score in another (the champion of round r is selected as the "
                     "argmax of that round's noisy panel, so its score is inflated by selection). "
                     "Read the vs_base margin of the FINAL round for the only paired statement "
                     "this report supports.")
        cap_lines = [f"`{vid}`: {s.get('caption_note')}"
                     for vid, s in agg["stats"].items() if s.get("caption_note")]
        if cap_lines:
            L.append("")
            L.append("Caption state (advisory only — never a gate, never a ranking input):")
            L.append("")
            for line in cap_lines:
                L.append(f"- {line}")
        ph_lines = [f"`{vid}`: {s['author_placeholders']} hand-off placeholder(s) awaiting the "
                    f"author in {', '.join(s.get('placeholder_documents') or []) or '(see corpus)'}"
                    for vid, s in agg["stats"].items() if s.get("author_placeholders")]
        if ph_lines:
            L.append("")
            L.append("Hand-off placeholders (M18's sibling; reported, never scored or ranked):")
            L.append("")
            for line in ph_lines:
                L.append(f"- {line}")
        L.append("")
        L.append("Selection trace:")
        L.append("")
        for line in sel.get("trace") or []:
            L.append(f"- {line}")
        L.append("")
        diags = agg["diagnostics"]
        pq = diags.get("panel_quality") or {}
        if pq:
            L.append("Panel quality (reported only; never used for eligibility):")
            L.append("")
            L.append(f"- {pq.get('scores')} directed scores · zero share "
                     f"{pq.get('zero_share')} · mean |score| {pq.get('mean_abs')} · largest "
                     f"within-direction judge spread {pq.get('within_direction_range_max')}")
            if pq.get("score_histogram"):
                L.append("- score histogram: "
                         + ", ".join(f"{k}: {v}" for k, v in pq["score_histogram"].items())
                         + f" (largest |score| used: {pq.get('max_abs_score')})")
            if pq.get("calibrated_sheets") or pq.get("uncalibrated_sheets"):
                L.append(f"- graded basis: {pq.get('calibrated_sheets')} calibrated sheet(s), "
                         f"{pq.get('uncalibrated_sheets')} legacy/uncalibrated sheet(s)"
                         + ("; basis tiers used: "
                            + ", ".join(f"`{k}` {v}" for k, v in
                                        sorted(pq["basis_counts"].items()))
                            if pq.get("basis_counts") else ""))
            if pq.get("ledger_sign_conflicts"):
                L.append("- LEDGER CONTRADICTIONS (an integer whose own ledger lists no item on "
                         "its side -- reported for the operator; contract v2 rejects these "
                         "outright): " + "; ".join(pq["ledger_sign_conflicts"][:8]))
            if pq.get("judge_means"):
                L.append("- per-judge mean score: "
                         + ", ".join(f"`{k}` {v}" for k, v in sorted(pq["judge_means"].items())))
            if pq.get("direction_flips"):
                L.append("- DIRECTION FLIPS (the two sides' judges disagree about who is better): "
                         + "; ".join(pq["direction_flips"]))
            L.append("- interpretation: the judge prompt expects 0 for near-identical packages. A "
                     "low zero share on a field whose members share most of their content means "
                     "the panel is scoring small differences (or artifacts) rather than "
                     "content-level advantages; read raw_scores.csv before trusting a close "
                     "ranking.")
            L.append("")
        if diags.get("incomplete_sheets"):
            L.append("Panel gaps:")
            L.append("")
            for d in diags["incomplete_sheets"][:20]:
                L.append(f"- {d}")
            L.append("")
        if diags.get("superseded_sheets"):
            L.append("Superseded judge sheets (the newest sheet for that target + judge index "
                     "was used; the panel is not double-counted):")
            L.append("")
            for d in diags["superseded_sheets"][:10]:
                L.append(f"- {d}")
            L.append("")
        if diags.get("out_of_range_sheets"):
            L.append("Ignored judge sheets (judge index outside the configured range -- a stale "
                     "`--judges` value cannot poison a panel):")
            L.append("")
            for d in diags["out_of_range_sheets"][:10]:
                L.append(f"- {d}")
            L.append("")
        if diags.get("unresolved"):
            L.append("Unresolvable comparisons (skipped, per D1):")
            L.append("")
            for d in diags["unresolved"][:20]:
                L.append(f"- {d}")
            L.append("")
        _ap_lines = audit_panel_lines(r, sel)
        if _ap_lines:
            L.append("")
            L.extend(_ap_lines)
            L.append("")
        _pr_lines = post_repair_panel_lines(r, stored)
        if _pr_lines:
            L.append("")
            L.extend(_pr_lines)
            L.append("")
        L.append("#### Pairwise defects (main field)")
        L.append("")
        L.append(pairwise_defect_markdown(pairwise_defect_matrix(agg, r)))
        L.append("")

    L.append("## 3. Method (deterministic; no LLM arithmetic)")
    L.append("")
    if rounds_data:
        r = rounds_data[-1].get("round", 0)
        agg = rounds_data[-1].get("agg") or {}
    _scores_label = scores_per_version_label(agg)
    if agg.get("scores_per_version") is None \
            and agg.get("scores_per_version_by_version"):
        _score_set_text = ("a PER-VERSION panel (`scores_per_version_by_version`); "
                           "no single count applies")
        _complete_text = ("A version is only ELIGIBLE to win when its own per-version panel "
                          "is complete (every score `scores_per_version_by_version` names for "
                          "it was collected)")
    elif agg.get("scores_per_version") is None:
        # An empty/unmeasured aggregate has no panel at all: naming the
        # per-version map described scores a round never collected (F34).
        _score_set_text = _scores_label
        _complete_text = ("A version is only ELIGIBLE to win when its own panel is "
                          "complete (no round scores were recorded)")
    else:
        _score_set_text = (f"{_scores_label} at judges={round_judges(ctx, r)}, "
                           f"|field|={agg.get('field_size')}")
        _complete_text = ("A version is only ELIGIBLE to win when its own panel is complete "
                          f"(all {_scores_label} scores collected)")
    L.append("**Directed scores.** Each judge session scores the target against every opponent in "
             "the target's own direction only, one integer in -4..+4. V-vs-W comes from V's "
             "judges; W-vs-V comes from W's judges and is negated into V's frame, so a version's "
             f"score list is `{round_judges(ctx, r)}*(|field|-1)` own scores plus "
             f"`(|field|-1)*{round_judges(ctx, r)}` negated received scores = "
             f"`2*judges*(|field|-1)` values (here: {_score_set_text}). "
             f"{_complete_text}; a FRESH arm additionally needs both "
             f"directions against the original (the anti-regression gate below), while the round's "
             f"base row needs the complete panel only. A partial panel is reported as a panel gap "
             f"and can never decide a round.")
    L.append("")
    L.append(f"**Graded basis (judge contract v{JUDGE_CONTRACT_VERSION}).** The integer is not "
             f"free-floating: every comparison carries the tier it is about "
             f"({' > '.join(BASIS_TIERS)}) plus a ledger of the concrete items on each side "
             f"(tier, severity, short evidence), and the orchestrator checks the derivation: the "
             f"tiers are compared LEXICOGRAPHICALLY and the FIRST tier whose net is not zero "
             f"decides the comparison, so no lower-priority gain can offset a higher-priority "
             f"loss. Rows weigh minor 1 / major 2 / critical 3 (resolved add, introduced "
             f"subtract), the deciding tier's net is capped at +-4 and its magnitude is bounded by "
             f"its own rows (MINOR-only <= 2, a MAJOR row <= 3, a CRITICAL row <= 4), and a "
             f"non-zero score needs an item on its own side in the deciding tier -- |score| >= 3 "
             f"needs a MAJOR/CRITICAL row there and |score| = 4 a CRITICAL one. A "
             f"sheet that contradicts its own ledger is a failed run, not a data point. The SCORE "
             f"range is deliberately NOT widened: the production panel used -3..+3 and never +-4, "
             f"so extra score rungs would add unused resolution instead of meaning; the ledger is "
             f"what anchors the existing rungs, and a weighted aspect average is deliberately "
             f"absent (weights are arbitrary and the tier order IS the aggregation: "
             f"correctness > preservation > completeness > consistency > writing > formatting).")
    L.append("")
    L.append("**Ranking key.** median desc -> mean desc -> raw severity burden "
             "(`#critical + (1/4+eps)*#major + (1/16+eps)*#minor`) -> IQR -> digest. "
             "The burden uses the NON-DEDUPED judge-authored defect counts; every row the "
             "panel filed counts as filed. Missing census is missing evidence, never a zero. "
             "The incumbent is retained only on an exact (median, mean, burden, IQR) tie. "
             "The self-reported `critical_remaining`/`writing_remaining` values are reported "
             "and cross-checked but are NOT ranking inputs.")
    L.append("")
    _rw = list((sel or {}).get("ranking_warnings") or ())
    if _rw:
        L.append("**SEVERE WARNING (non-fatal) — the single-dimension rankings "
                 "disagree.** The champion is still decided by the pre-registered "
                 "median-first key, but the same field ordered by burden, by median and "
                 "by mean does not agree with itself. Read the packages and the panel's "
                 "sheets by hand before accepting the champion:")
        L.append("")
        for _w in _rw:
            L.append(f"- {_w['note']}")
        L.append("")
    L.append(f"**Anti-regression gate.** `vs_original` is the median of the directed scores "
             f"involving the pinned original (own + negated received). A version is ineligible to "
             f"win when `vs_original < {VS_ORIGINAL_TOLERANCE:g}` (tolerance 0; see the code "
             f"comment for the stricter `> 0` and looser `>= -0.5` alternatives). The round's "
             f"own base A1_r is the incumbent status quo and is not subject to this gate: the "
             f"no-progress fallback crowns it when nothing else qualifies, so a gate on it would "
             f"contradict the fallback.")
    L.append("")
    # `plan` is schema-accepted as any JSON value and the reader below assumed
    # an object, aborting the report after decide wrote decision.json (F037).
    plan = stored.get("plan")
    plan = plan if isinstance(plan, dict) else {}
    pool = list(plan.get("pool") or [])
    int_recorded = plan.get("integrated") is not None
    ran_int = [v for v in (plan.get("integrated") or []) if is_integrated_vid(v)]
    _mask_note = (f" 0x{int(plan['integrators']):X}" if is_int(plan.get("integrators")) else "")
    if int_recorded and len(ran_int) < len(pool):
        _int_text = (f", plus only {len(ran_int)} of the {len(pool)} possible integration arm(s) "
                     f"(K = 1 + M + N = {len(pool)}); this round's integrator mask{_mask_note} "
                     f"left {len(pool) - len(ran_int)} arm(s) out -- they were not run, not "
                     f"judged and could not be crowned")
    else:
        _int_text = f", plus one integration run per pool member (K = 1 + M + N = {len(pool)})"
    _split_text = ""
    if (plan.get("rewrites") and is_int(plan.get("small_rewrites"))
            and is_int(plan.get("large_rewrites"))):
        _split_text = (f" ({plan['small_rewrites']} sentence-level / "
                       f"{plan['large_rewrites']} structural)")
    L.append(f"**Candidate pool.** This round ran with M={plan.get('rewrites', '?')}"
             f"{_split_text} rewritten "
             f"candidate(s) and N={plan.get('revises', '?')} reviewed-and-then-revised "
             f"candidate(s){_int_text}. Every one of them is a candidate "
             f"on the same terms: none is excluded from scoring, selection or replacement, and "
             f"each wins whenever the published ranking key puts it first.")
    if pool:
        for k, src in enumerate(pool, 1):
            donors = ", ".join(v for v in pool if v != src)
            mark = ("  (NOT RUN: the integrator mask left this arm out)"
                    if int_recorded and integrate_vid(k) not in ran_int else "")
            L.append(f"  - `{integrate_vid(k)}` = integration of `{src}` with the donors "
                     f"`({donors})`{mark}")
    L.append("")
    L.append("**Champion.** The ranked rows are the round's fresh arms (every rewrite, every "
             "reviewed-and-revised candidate and every integrated candidate) plus the round's own "
             "base A1_r (scored through the "
             "content-identical field member that the judges saw). "
             "Including the base is what keeps the rounds monotone: a version the panel "
             "ranks below the version the round started from can never be crowned, and when the "
             "base wins the round honestly reports no demonstrable, non-regressing progress "
             "(exactly as the no-eligible-candidate fallback always did). A fresh arm must also "
             "clear the anti-regression gate; the base row needs only a complete panel. The "
             "winner is the first under the median-first key: `median`, `mean`, the RAW "
             "severity burden, `IQR`, then the CONTENT DIGEST (provenance-free: a perfect tie "
             "must never be decided by the arm's name). The burden is "
             "`#critical + (1/4+eps)*#major + (1/16+eps)*#minor` over non-deduped counts. "
             "An exact (median, mean, burden, IQR) tie keeps the incumbent base. "
             "`critical_remaining`/`writing_remaining` are reported and cross-checked "
             "(self-reported marker values, +inf when absent) but are NOT ranking keys. "
             "`vs_base` -- the panel's own head-to-head median against the round's incumbent -- is "
             "REPORTED but is deliberately not a second ranking key. "
             "`manual_steps` (counted from the producing run's own package: "
             f"`revised/{handoff_target(author_to_complete_mode_of(ctx))}`, "
             f"`rewritten/{handoff_target(author_to_complete_mode_of(ctx))}` or "
             f"`integrated/{handoff_target(author_to_complete_mode_of(ctx))}`) "
             "is REPORTED but deliberately "
             "not ranked on: it counts the work the pipeline hands to the author, so ranking on "
             "it would reward under-reporting.")
    L.append("")
    L.append("**Pinning.** The champion is copied to `pinned/<r>_<champion_id>/documents/` and "
             "registered with its SHA-256 corpus digest. One pin record is kept per round; each "
             "pin joins the field of every later round, where candidates are deduplicated by "
             "content digest, so a champion identical to the original or to another field "
             "member is judged once even though its pin record remains in the chain.")
    L.append("")
    L.append("**Winner publication.** Each round's champion is also published, atomically, as "
             "`round<R>_winner/` directly under the pipeline root (documents at its top level) so "
             "the operator can open the round winner without descending into `pinned/`; a "
             "displaced copy is archived under `_superseded/` rather than deleted.")
    L.append("")
    L.append(f"**Caption check (advisory, not a gate).** In addition to the agents' M18 sweep, "
             f"the orchestrator scans every candidate corpus itself (Word .docx via OOXML, LaTeX "
             f"\\caption, and Markdown/plain text) and reports any extractable caption over the "
             f"suggested {caption_limit_of(ctx)} words. It NEVER makes a version ineligible, "
             f"never reorders a ranking, and never fails a decision on caption length -- the "
             f"caption length is a pipeline suggestion, handled exactly like the master prompt's "
             f"cover-letter word rule. Files whose caption text cannot be parsed (legacy .doc, "
             f"PDF, slides) are reported as 'not verified' and rely on the agents' M18 rows; the "
             f"scan is a proxy (whitespace word counts after stripping LaTeX commands), never a "
             f"substitute for reading the caption: caption-looking lines the pattern does not "
             f"recognise are listed as 'suspected'. `setup --caption-limit 0` (the default) "
             f"switches the suggestion off entirely.")
    L.append("")
    L.append("**Interpretation caveat.** The directed scores of one version come from "
             "`judges` sessions, each of which produced one score per opponent: the values inside "
             "a session are correlated (one judge, one read), so the reported IQR is the spread "
             "across judgements, not an independent-sampling error bar. The median of the flat "
             "list remains the pre-registered ranking statistic; the arithmetic mean of the same "
             "list is used only to break a median tie.")
    L.append("")
    policy = ctx.state.get("run_policy") or {}
    if policy:
        L.append("**Retry policy (protects the panel).** A failed agent run is retried "
                 f"{policy.get('retries')} time(s) (up to {policy.get('attempts_per_run')} attempts) "
                 f"with exponential backoff starting at {policy.get('retry_backoff')}s and capped "
                 f"at {policy.get('retry_backoff_max')}s. A round whose judge panel is still "
                 f"incomplete afterwards -- any field member short of its directed scores -- is "
                 f"NEVER decided: it stays pending with `reports/round<r>_panel_gaps.json` until "
                 f"the failing judge session is repaired, so a lost session can never shrink the "
                 f"panel that ranks the versions.")
        L.append("")
    _cap = caption_limit_of(ctx)
    _cap_text = (f"is set to {_cap} words for this run (reported under check id M18)"
                 if _cap else "is switched off for this run (no caption-length suggestion; "
                              "check id M18 is not used, so the skill's discovery proposals keep "
                              "their usual M18+ numbering)")
    L.append(f"**Figure captions and hand-off placeholders.** The pipeline's caption suggestion "
             f"{_cap_text}. It is not part of the master prompt or of either skill, it is "
             f"advisory in every way (reported, never a gate, never a ranking input), and a "
             f"caption is only ever compressed by removing redundancy — never by deleting "
             f"scientific content. Agents that cannot supply missing content without inventing it "
             f"mark the gap with the pipeline's hand-off token \"{PLACEHOLDER_TOKEN}: ...]\": those "
             f"markers are manual items for the author, counted in this report and never scored, "
             f"ranked or treated as defects (a marker does not make a version worse than an "
             f"identical version without one).")
    L.append("")
    if guided_review_enabled(ctx):
        L.append("**Review provenance (carry-over).** Each round's review must satisfy the "
                 "contract check (submission_dir resolves to base/, every check id M1-M36 and "
                 "J1-J5 carries a real coverage disposition, guided_review/artifacts/ exists, "
                 "finding ids are unique), and its deliverables are archived under "
                 "`reports/round<r>_review/`. From round 2 on, the reviewer receives the "
                 "previous round's finding list as read-only `prior_round/` and must reconcile "
                 "every prior id (carried forward with a new id and a \"carried over from "
                 "<prior-id>\" note, or recorded as not reproducible): a finding that a later "
                 "pass misses now FAILS the review instead of quietly disappearing. Residual, "
                 "stated honestly: a single LLM review pass is still a sample of the defect "
                 "space, so the pipeline enforces reconciliation and coverage, not completeness.")
    else:
        # `--no-guided-review`: the general checklist pass did not run, so the
        # fixed "the review contract was satisfied" sentence would be false. Name
        # the actual producer and the gap the config carries (F07).
        if cold_start_review_of(ctx) == "off":
            # Both sources off: no review ran. The guided-gap text below would
            # falsely claim the cold-start review produced this round's findings
            # (F078).
            L.append("**Review provenance (carry-over) — NAMED GAP.** This root ran with "
                     "`guided_review: off` and `cold_start_review: off`: "
                     f"{BOTH_REVIEWS_OFF_GAP} "
                     "`guided_review/findings.json` therefore carries no frozen finding list, "
                     "and the review-owned classes are recorded as a named gap in "
                     "`pipeline_config.json`. No review coverage table or review contract is "
                     "claimed for this round.")
        else:
            L.append("**Review provenance (carry-over) — NAMED GAP.** This root ran with "
                     "`guided_review: off`, so the general checklist pass was NOT performed: "
                     f"{GUIDED_REVIEW_GAP} The round's only review producer is the COLD-START "
                     "review (`r<r>_cold_start_review`); its X-9xx rows form the frozen finding "
                     "list (synthesized into `guided_review/findings.json` for the auditor and "
                     "the revisers), and the missing guided classes are recorded as a named gap "
                     "in that file and in `pipeline_config.json`. The cold-start review's "
                     "deliverables are archived under `reports/round<r>_review/`; no guided "
                     "review coverage table exists for this round, so its review contract is "
                     "not claimed.")
    L.append("")
    L.append(f"**Visual verification.** The prompts require a render-then-look pass for Word "
             f"documents (convert .docx/.doc to PDF with a layout-faithful converter, render the "
             f"pages with pdftoppm/Ghostscript, inspect the images) and a record of what was "
             f"looked at: `guided_review/artifacts/VIS_visual.md`, `judge_review/artifacts/VIS_visual.md`, "
             f"or `revised/VISUAL_CHECK.md`. The orchestrator requires that record whenever Word "
             f"documents are present and reports when the record says pages were NOT visually "
             f"verified. Renderers detected on this machine at decision time: "
             f"{visual_tools_summary()}.")
    L.append("")
    L.append("## 4. Run audit")
    L.append("")
    rows = [[r["id"], r["kind"], r["round"], r["status"], attempt_split_cell(r),
             fmt_dur(r.get("last_duration")),
             _run_audit_postcheck_cell(r),
             _run_audit_note_cell(r)]
            for r in ctx.runs()]
    L.append(_tbl(rows, ["run", "kind", "round", "status", "att (full+aux)", "dur", "post",
                         "note"]))
    L.append("")
    history = attempt_history_lines(ctx, indent="", limit=10)
    if history:
        L.append(f"**Failed attempts ({failed_attempt_total(ctx)} recorded).** "
                 f"Every attempt is kept: the "
                 f"run table above shows the LAST one only, so a run that failed twice would "
                 f"otherwise report a single failure. The full history is in state.json "
                 f"(`attempts_log`, one entry per attempt: errors, warnings, the decision-artifact "
                 f"quality report, the marker's own summary, timing, and where the attempt's "
                 f"artifacts and transcript were kept), and each failed attempt's sandbox is "
                 f"preserved as `runs/<run>_try<n>_failed/` (with its own "
                 f"`record.json`) until `prune` reclaims that round.")
        L.append("")
        L.extend(history)
        L.append("")
    _gl = load_paper_refine_guideline(ctx)
    if _gl.get("found"):
        L.append("## 4b. Manual overrides (`README-AUTHOR-PROVIDED-INSTRUCTION.md`)")
        L.append("")
        L.append(f"The operator/author file `{_gl.get('path')}` was read as DATA. A "
                 f"`tolerate` target is still reported but no longer gates; an `ignore` "
                 f"target is removed from the gated findings. The ranking key, the pin "
                 f"and every read-only input are unchanged.")
        L.append("")
        for _d in _gl.get("directives") or ():
            L.append(f"- `{_d['action']}` **{_d['target']}** ({_d['target_kind']})")
        for _p in _gl.get("problems") or ():
            L.append(f"- IGNORED DIRECTIVE: {_p}")
        for _a in ((getattr(ctx, "state", {}) or {}).get(
                "guideline_gate_overrides") or []):
            L.append(f"- APPLIED: `{_a.get('action')}` {_a.get('target')} -- "
                     f"{str(_a.get('item') or '')[:200]}")
        L.append("")
    L.append("## 5. Human gate (nothing is auto-submitted)")
    L.append("")
    rl_dir = ctx.root / REDLINE_DIRNAME
    if (rl_dir / "manifest.json").is_file():
        L.append(f"0. Tracked changes for every candidate are under `{REDLINE_DIRNAME}/` "
                 f"(`manifest.json` names the tool that produced each file); read them before "
                 f"comparing the champion against the original by eye.")
    L.append("1. Open the final package and confirm the round champion is the version you want to "
             "submit.")
    _oi = ((final_clean or {}).get("open_items") or {})
    if not isinstance(_oi, dict):
        _oi = {}
    _oi_items = open_items_rows(_oi, "items")
    _oi_dropped = open_items_rows(_oi, "discarded")
    L.append("2. Read the champion's hand-off list and complete every manual item (Zotero live "
             "fields, in-figure numbers, subjective scientific judgments): the copy delivered "
             f"beside the published package, `{FINAL_CLEAN_STEPS_NAME}`"
             + (f" (it holds the hand-off list plus the {len(_oi_items) or _oi.get('manual_steps_items')} "
                f"open ledger item(s) the "
                f"champion's own revision run `{_oi.get('run')}` handed over)"
                if _oi_items or _oi.get("manual_steps") else "")
             + f". The producing run's own `{handoff_target(author_to_complete_mode_of(ctx))}` "
               "lives inside `runs/<run id>/<stage dir>/`, which the delivered package does not "
               "carry: read the sibling file, never that path.")
    L.append("3. Diff the champion against `pinned/` (and against the pristine original) with your "
             "own eyes on the FIGURES, not just the text.")
    L.append("4. Re-check the round where the champion first appeared: if its margin over the "
             "runner-up is within the panel's IQR, treat the ranking as noise-level and review "
             "both packages by hand.")
    L.append("5. Confirm the journal-facing metadata (authors, affiliations, guidelines version) "
             "before submission; the pipeline never touches it.")
    L.append("")
    return "\n".join(L)


def cmd_sync_code(args) -> None:
    """Copy the maintained module bundle into a root and record it.

    `setup` freezes the driver and its sibling modules for reproducibility. When
    the maintained tree gains a rule (the 2026-10-19 layout scans), an existing
    root keeps running the old bundle until the operator deliberately replaces
    it. That replacement copies `PIPELINE_MODULE_FILES` (authoritative) --
    `paper_refine_pipeline.py`, `paper_docx_format.py`, `paper_redlines_adapter.py`,
    `paper_qwen_agent.py`, `paper_dots_agent.py`, `paper_model_agent.py`,
    `paper_dsh_runtime.py`, `docx2pdf.sh`, `docxcompare.sh` -- plus the
    `agent-common/agent_common/` runtime asset directory (`model_runtime.py`,
    `llm_retry.py`, `llm_policy.json`, `model_catalog.json`), preserving each mode
    and recording new digests; it never touches the package or pinned bytes.
    """
    root = Path(args.root).resolve()
    if not (root / "state.json").is_file():
        die(f"sync-code: {root} is not a pipeline root (no state.json)")
    _snap = frozen_snapshot_root(Path(__file__).resolve())
    if _snap:
        origin = str(_snap.get("origin_path") or "")
        hint = (f"use `python3 {shlex.quote(origin)} sync-code --root "
                f"{shlex.quote(str(root))}`"
                if origin and Path(origin).is_file()
                and not frozen_snapshot_root(origin)
                else "run `sync-code` from the maintained checkout you mean to ship")
        die("sync-code must be run from the MAINTAINED tree, not from a root's frozen "
            f"paper_refine_pipeline.py; {hint}.")
    src = Path(__file__).resolve().parent
    if src.resolve() == root.resolve():
        die("sync-code: the maintained tree and the root are the same directory; nothing "
            "to copy.")
    ctx = Ctx(root, strict_venue=bool(getattr(args, "strict_venue", False)))
    ctx.load(need_cfg=False, allow_legacy_pristine=True)
    holder = _root_lock_holder(root)
    if holder:
        die(f"sync-code: {root} is locked by pid {holder[0]} ({holder[1]}); stop the live "
            f"run before replacing the code it is executing.")
    with ctx.lock("sync-code"):
        missing = _missing_bundle_assets(src)
        if missing:
            die(f"sync-code: the maintained tree is missing {', '.join(missing)}; "
                "refusing a partial bundle")
        changed, unchanged = [], []
        for name in PIPELINE_MODULE_FILES:
            s, d = src / name, root / name
            if not s.is_file():
                die(f"sync-code: the maintained tree has no {name}; refusing a partial bundle")
            try:
                s_mode = stat.S_IMODE(s.stat().st_mode)
            except OSError:
                s_mode = None
            try:
                # The digest comparison used to look at CONTENT only, so a root
                # whose shim had already lost its executable bit was reported
                # unchanged forever. Mode is part of the frozen bundle for the
                # shell shims; compare it too, and repair it below.
                same = d.is_file() and sha256_file(s) == sha256_file(d)
                if same:
                    same = stat.S_IMODE(d.stat().st_mode) == s_mode
            except OSError:
                same = False
            if same:
                unchanged.append(name)
                continue
            # Replace atomically: a `run` that starts while the bundle is being
            # synced must read a whole module, never a half-written one. The
            # fixed `.sync-tmp` name was followed by copy2 when a link was
            # planted there, so the module bytes landed outside the root and the
            # link was renamed onto the module (F25). The shared helper reserves
            # an unpredictable name and writes through the held descriptor.
            def _copy_sync(dst_file, _src=s):
                with open(_src, "rb") as src_file:
                    shutil.copyfileobj(src_file, dst_file)

            _atomic_write_bytes(tmp_path_for(d), d, _copy_sync, binary=True, mode=s_mode)
            changed.append(name)
        # The loaders are thin: sync the ordered implementation parts too, again
        # atomically, and record their directory digests in the manifest.
        for name in PIPELINE_ASSET_DIRS:
            s = src / name
            if not s.is_dir():
                die(f"sync-code: the maintained tree has no {name}/; refusing a partial bundle")
            try:
                same = asset_dir_digest(src, name) == asset_dir_digest(root, name)
            except OSError:
                same = False
            if same:
                unchanged.append(name + "/")
                continue
            try:
                copy_asset_dirs(src, root, names=(name,))
            except (OSError, RuntimeError) as exc:
                # A symlinked maintained-asset tree is a predictable
                # configuration error; uncaught it reached main's
                # UNEXPECTED_EXCEPTION path as a traceback (R03 fixed setup
                # only).
                die(f"sync-code: cannot freeze the maintained {name}/ into {root}: "
                    f"{exc}. Resolve the source tree or the copy error and re-run.")
            changed.append(name + "/")
        # The skills pack and the venue profiles are frozen and manifest-recorded
        # too. A trimmed checkout may legitimately omit either, so a missing
        # maintained directory is not a partial bundle; a root that lacks one
        # when the maintained tree has it is brought up to date.
        #
        # A directory the maintained tree no longer carries while the ROOT does
        # is UNMANAGED, never "brought up to date": the old code skipped it and
        # then recorded the maintained manifest's None, so the root silently
        # kept stale profiles that no drift check could see (a falsy recorded
        # hash is skipped) and the note below claimed a copy that never ran
        # (F127). Keep the root's directory, record the ROOT's own digest so
        # state.json describes what the root actually has, and name it.
        unmanaged_assets = []
        for name in PIPELINE_SKILL_ASSET_DIRS + PIPELINE_VENUE_ASSET_DIRS:
            s = src / name
            if not s.is_dir():
                if (root / name).is_dir():
                    unmanaged_assets.append(name)
                continue
            try:
                same = asset_dirs_match(src, root, name)
            except OSError:
                same = False
            if same:
                unchanged.append(name + "/")
                continue
            try:
                copy_asset_dirs(src, root, names=(name,))
            except (OSError, RuntimeError) as exc:
                die(f"sync-code: cannot freeze the maintained {name}/ into {root}: "
                    f"{exc}. Resolve the source tree or the copy error and re-run.")
            changed.append(name + "/")
        ident = pipeline_identity()
        _sync_stamp = utcnow()  # F05: sync-code records the new freeze instant
        ident["frozen_at"] = _sync_stamp
        _root_manifest = module_manifest(root)
        for name in (PIPELINE_ASSET_DIRS + PIPELINE_VENUE_ASSET_DIRS
                     + PIPELINE_SKILL_ASSET_DIRS):
            if name in _root_manifest:
                ident["modules"][name] = _root_manifest[name]
        for name in unmanaged_assets:
            ident["modules"][name] = asset_dir_digest(root, name)
        if unmanaged_assets:
            ident["unmanaged_assets"] = list(unmanaged_assets)
        ident["synced_at"] = _sync_stamp
        ctx.state["pipeline"] = ident
        _refresh_sync_code_provenance(ctx, root)
        ctx.save_state()
    print(f"[sync-code] root: {root}")
    print(f"[sync-code] source tree: {src}")
    print(f"[sync-code] copied: {', '.join(changed) if changed else '(nothing changed)'}")
    if unchanged:
        print(f"[sync-code] already current: {', '.join(unchanged)}")
    print(f"[sync-code] recorded module manifest: "
          f"{', '.join(f'{k}={str(v)[:12]}' for k, v in ident['modules'].items())}")
    for name in unmanaged_assets:
        print(f"[sync-code] WARNING: {root / name} exists in this root but NOT in the "
              f"maintained tree, so it was left UNMANAGED (recorded with its root digest, "
              f"not as absent); its content may be stale. Reconcile or remove it before the "
              f"next run.")
    if (src / VENUE_PROFILES_DIRNAME).is_dir():
        # The note is true only when the maintained tree actually carries the
        # directory: with it trimmed away nothing was copied (F127).
        print(f"[sync-code] note: {root / VENUE_PROFILES_DIRNAME} is part of the frozen "
              f"asset manifest and was brought up to date with the maintained tree above. "
              f"A root-specific profile installed with `{Path(__file__).name} "
              f"set-venue <id> --profile <file>` is recorded by that command; copy it again "
              f"after a sync only if you want to keep overriding the shipped profile.")
    if (root / "pipeline_config.json").is_file():
        print("[sync-code] note: pipeline_config.json's recorded `format_policy` snapshot is "
              "NOT rewritten either. A rule added to the maintained formatter that depends on "
              "a new policy key (e.g. min_figure_text_pt / min_image_dpi) stays OFF in this "
              "root until the operator refreshes the venue snapshot (`set-venue`/`setup`); "
              "the formatter treats a missing key as 'not gated', never as a clean result.")
    print("[sync-code] the next `run`/`decide` in this root executes the copied bundle; "
          "earlier verdicts remain the bytes they were.")


def cmd_status(args) -> None:
    ctx = Ctx(Path(args.root).resolve(),
              strict_venue=bool(getattr(args, "strict_venue", False)))
    # `status` is read-only: it must not create runs/ or reports/ in the root
    # it inspects (F01).
    ctx.load(read_only=True)
    _role_report = install_document_roles(ctx)
    print(f"pipeline root: {ctx.root}")
    if _role_report.get("problems"):
        print(f"document roles: INVALID ({len(_role_report['problems'])} problem(s))")
        for _p in _role_report["problems"]:
            print(f"  - {_p}")
    print(f"source:        {ctx.cfg.get('source')}")
    quality_lines = quality_status_lines(ctx)
    if quality_lines:
        print("independent write checks:")
        for line in quality_lines:
            print(line)
    # WHICH code this root actually runs: the snapshot frozen at setup, and
    # whether the origin tree has moved on since (see root_pipeline_staleness).
    _snap_note = pipeline_snapshot_note(ctx)
    if _snap_note:
        print(_snap_note)
    for line in venue_status_lines(ctx):
        print(line)
    print(f"venue norm:    {status_venue_pack_note(ctx)}")
    pok, pdetail = pristine_integrity(ctx)
    if hash_checks_skipped():
        print("pristine:      not verified (--skip-hash)")
    else:
        print(f"pristine:      {'ok' if pok else 'CHANGED'} ({pdetail})")
    perrs = pinned_integrity(ctx)
    print(f"pinned:        "
          f"{'not verified (--skip-hash)' if hash_checks_skipped() else ('ok' if not perrs else 'CHANGED')} "
          f"({len(ctx.state.get('pinned') or [])} pinned version(s))")
    for e in perrs:
        print(f"  - {e}")
    print(f"hash checks:   {'SKIPPED (--skip-hash: digests recorded, verification not run)' if hash_checks_skipped() else 'verified'}")
    print(f"config:        rounds={ctx.rounds_count()} "
          f"judges/version={judges_config_note(ctx)} "
          f"integrators/round={integrators_config_note(ctx)}")
    _raw_indices = (ctx.cfg or {}).get("round_indices")
    _round_indices = []
    if isinstance(_raw_indices, list):
        for _x in _raw_indices:
            try:
                _round_indices.append(int(_x))
            except (TypeError, ValueError, OverflowError):
                # A scalar or a non-numeric entry is a damaged config value;
                # `status` must still print the rest instead of raising
                # TypeError from the comprehension (F43).
                continue
    elif _raw_indices is not None:
        print(f"round indices: DAMAGED (expected a list, got "
              f"{type(_raw_indices).__name__}); ignoring the value")
    if _round_indices:
        print(f"round indices: pipeline rounds 1..{len(_round_indices)} follow built-in "
              f"schedule round(s) {', '.join(str(i) for i in _round_indices)}")
    _jmode = journal_mode_of(ctx)
    print("ranking:       median desc -> mean desc -> raw severity burden "
          "(#critical + 1/4*#major + 1/16*#minor, epsilon tie-break) -> IQR -> digest; "
          "counts are non-deduped")
    print(f"champion:      {champion_select_of(ctx)} "
          f"(`set-champion-select judge|revise|integrate`; the no-judge modes are "
          f"PROVISIONAL and need N=1)")
    _edit_note = content_edit_policy_note(ctx)
    if _edit_note:
        print(f"content edits: {_edit_note} (one invocation can override with `run "
              f"--enable-insertions --enable-deletions`; `setup` records a new default)")
    _dj = trend_read_decision(ctx.root)
    _cert = (_dj or {}).get("certification")
    # A decision records the revision mode it was produced under (in its
    # config). Showing a continue-mode CERTIFIED verdict next to a major/minor
    # mode describes a different chain: annotate it as not this mode's answer
    # (F46). A missing/malformed config keeps the historical display, and a
    # hand-edited `"config": "x"` must not crash the read-only report (F10).
    _dj_mode = status_decision_mode(_dj)
    if isinstance(_cert, dict) and _dj_mode != _jmode:
        print(f"decision:      no decision for the current revision mode ({_jmode}); "
              f"the recorded decision belongs to {_dj_mode!r} and is not this mode's answer")
    elif isinstance(_cert, dict):
        _verdict = certification_label(_cert)
        print(f"decision:      {_verdict}"
              + (f" -- {'; '.join(str(b) for b in _cert.get('blockers') or [])}"
                 if _cert.get("blockers") else ""))
    if _jmode != JOURNAL_MODE_CONTINUE:
        _jinfo = JOURNAL_MODES[_jmode]
        _jfb = [str(x) for x in ((ctx.cfg or {}).get("journal_feedback") or [])]
        print(f"revision mode: {_jmode} (option {_jinfo['option']}) -- {_jinfo['label']}")
        print(f"               response to reviewers: "
              f"{'required' if _jinfo['response'] else 'not written'}; "
              f"rewrites: {'allowed' if _jinfo['rewrites'] else 'forbidden'}; "
              f"edits: {'concern-scoped only' if _jinfo['scoped'] else 'full review findings'}")
        if _jinfo.get("feedback"):
            if _jmode == JOURNAL_MODE_LLM:
                print(f"               feedback source: {LLM_FEEDBACK_DIR}/ only "
                      f"(false positives pre-filtered); no journal decision letter")
            else:
                print(f"               feedback from: "
                      f"{(ctx.cfg or {}).get('journal_feedback_from') or '(unset)'}; files: "
                      + (", ".join(_jfb) if _jfb else "(auto-detected in the corpus)"))
        else:
            print("               no journal feedback is read in this mode")
        _journal_state = ctx.state.get("journal")
        _journal_state = _journal_state if isinstance(_journal_state, dict) else {}
        _jsub = _journal_state.get("submission_dir")
        if _jsub:
            print(f"               submission package: {_jsub}"
                  f" (raw-data/ excluded, README*.md/.txt excluded, code/ excluded"
                  + f"; response "
                  f"{'included' if _journal_state.get('response') else 'not written'})")
    # Filesystem-level numbers only: walking an 11 GB sandbox tree here would make
    # `status` take minutes. Exact per-sandbox sizes are what `prune` reports.
    try:
        free = shutil.disk_usage(ctx.root).free / 1e9
        print(f"disk:          {free:.1f} GB free on the pipeline filesystem  "
              f"(every judge session copies the field + original: `prune --root "
              f"{shlex.quote(str(ctx.root))}` "
              f"reports and reclaims sandbox space; `decide` keeps working afterwards)")
    except OSError:
        pass
    print()
    rows = []
    for r in range(1, ctx.rounds_count() + 1):
        rr = ctx.round_get(r)
        # A schema-accepted record can carry a number/list here; the value is
        # used as a dict key and concatenated into a string (F004).
        champ = rr.get("champion") or ""
        champ = champ if isinstance(champ, str) else str(champ)
        champ_rep = rr.get("champion_rep") or champ
        champ_rep = champ_rep if isinstance(champ_rep, str) else str(champ_rep)
        _stats = rr.get("stats")
        _stats = _stats if isinstance(_stats, dict) else {}
        champ_stat = _stats.get(champ_rep)
        champ_stat = champ_stat if isinstance(champ_stat, dict) else {}
        med = champ_stat.get("median")
        mean = champ_stat.get("mean")
        # A per-version panel records the scalar as null and the truth in the
        # map; print the documented spelling instead of `-` (F101).
        _spv = rr.get("scores_per_version")
        _spv_map = rr.get("scores_per_version_by_version")
        _spv_label = (str(_spv) if _spv is not None
                      else "per-version (see scores_per_version_by_version)"
                      if isinstance(_spv_map, dict) and _spv_map else "-")
        rows.append([r, rr.get("status"), len(status_round_field(rr)),
                     _spv_label,
                     (champ or "-") + ("" if champ == champ_rep else f" (=base {champ_rep})"),
                     f"{med:g}" if isinstance(med, (int, float)) else "-",
                     f"{mean:.2f}" if isinstance(mean, (int, float)) else "-",
                     rr.get("pin_path") or "-", rr.get("winner_dir") or "-",
                     (f"{champ_stat.get('author_placeholders') or 0}"
                      if _stats else "-")])
    if rows:
        print(_tbl(rows, ["ROUND", "STATUS", "FIELD", "SCORES/VER", "CHAMPION", "MEDIAN",
                          "MEAN", "PIN", "WINNER DIR", "HAND-OFF"]))
        print()
    hdr = (f"{'RUN ID':<24}{'KIND':<10}{'RND':<5}{'STATUS':<9}{'FULL+AUX':<9}{'DUR':<9}"
           f"{'POST':<7}NOTE")
    print(hdr)
    print("-" * len(hdr))
    for rec in ctx.runs():
        pc = rec.get("postcheck")
        if not isinstance(pc, dict):
            # A damaged/legacy record can carry a scalar/string here; `.get`
            # raised out of the read-only report (F12).
            post = "-"
            pc = {}
        else:
            post = "ok" if pc.get("ok") else "ERR"
        note = rec.get("last_error") or ""
        # A damaged record can carry a non-string last_error or a non-list
        # warnings value; slicing/joining them aborted the read-only report
        # (F002). The loader validates neither member.
        if not isinstance(note, str):
            note = str(note)
        warnings = pc.get("warnings")
        if not note and isinstance(warnings, list) and warnings:
            note = str(warnings[0])
        if rec["kind"] == "judge" and rec.get("target_id"):
            note = f"target={rec['target_id']} " + note
        print(f"{str(rec.get('id') or '-'):<24}{rec['kind']:<10}{rec.get('round', '-'):<5}"
              f"{rec['status']:<9}{attempt_split_cell(rec):<9}"
              f"{fmt_dur(rec.get('last_duration')):<9}{post:<7}{note[:60]}")
    print("  FULL+AUX = full stage launches + scoped-repair/continuation/re-verify sessions "
          "(lifetime; the retry budget is reported per invocation on the console).")
    print()
    history = attempt_history_lines(ctx)
    if history:
        print("ATTEMPT HISTORY -- every attempt is kept (diagnostics: state.json `attempts_log`; "
              f"artifacts: runs/<run>_try<N>_failed/)")
        for line in history:
            print(line)
        print()
    summarize(ctx)
    pend = [r for r in ctx.runs() if r["status"] in ("pending", "failed", "stale")]
    gapped = []
    for r in range(1, ctx.rounds_count() + 1):
        # `panel_gaps` is schema-accepted as any JSON value; `.get` on a string
        # and joining non-string gap members aborted `status` (F003).
        _pg = ctx.round_get(r).get("panel_gaps")
        _gaps = _pg.get("gaps") if isinstance(_pg, dict) else None
        gaps = [str(g) for g in _gaps] if isinstance(_gaps, list) else []
        if gaps:
            gapped.append(r)
            print(f"[status] round {r}: JUDGE PANEL INCOMPLETE for {', '.join(gaps)} -- the round "
                  f"was not decided; see {ctx.reports_dir / f'round{r}_panel_gaps.json'}, fix the "
                  f"judge session with `retry --run <ID>`, then `run` again")
    open_rounds = [r for r in range(1, ctx.rounds_count() + 1)
                   if ctx.round_get(r).get("status") != "done"]
    if pend or gapped or open_rounds:
        if pend:
            print(f"[status] {len(pend)} run(s) need attention: "
                  f"{', '.join(r['id'] for r in pend[:8])}"
                  + ("..." if len(pend) > 8 else ""))
        if gapped and not pend:
            print(f"[status] retry the affected judge session(s) first: "
                  f"python {Path(sys.argv[0]).name} retry --root "
                  f"{shlex.quote(str(ctx.root))} --run <judge id>")
        print(f"[status] next: python {Path(sys.argv[0]).name} run --root "
              f"{shlex.quote(str(ctx.root))}")
    else:
        print(f"[status] next: python {Path(sys.argv[0]).name} decide --root "
              f"{shlex.quote(str(ctx.root))}")
    _report = ctx.reports_dir / "DECISION_REPORT.md"
    if _report.is_file():
        print(f"[status] runnable report: {_report}")
    else:
        print("[status] no decision report yet: run `decide` to write "
              f"{_report}")


# ---------------------------------------------------------------------------
# CROSS-RUN TREND (read-only): the improvement chain of several pipeline roots
# ---------------------------------------------------------------------------
# "Did iteration N+1 improve on iteration N?" cannot be read off one round's
# integer: each round scores its champion against THAT round's own input, so the
# reference moves with the chain, and the champion's score is the argmax of a
# noisy panel (selection inflation). Two things ARE comparable across a chain,
# and this command reports both:
#   * the per-round PAIRED margins the round itself recorded -- vs_input (the
#     champion against the version that run started from) and vs_incumbent (the
#     champion against the previous round's champion) -- with the winner counts;
#   * the champion's ISSUE CENSUS per tier and severity (the judges' own ledger
#     rows, counted in code): the absolute "what is left" number, which does not
#     depend on the reference at all. Rounds decided before the census existed
#     report "-" there.
# It never scores, ranks or writes into a root: it reads reports/decision.json.
TREND_ROUND_FIELDS = ("run", "round", "champion", "median", "mean", "n", "vs_input",
                      "vs_incumbent", "correctness", "consistency", "preservation",
                      "completeness", "formatting", "writing", "minor", "major",
                      "critical")
TREND_RUN_FIELDS = ("run", "rounds", "champion", "format_rows", "format_high",
                    "format_medium", "format_low", "over_length", "placeholders",
                    "generated", "certified")


def cmd_decide(args) -> None:
    ctx = Ctx(Path(args.root).resolve(),
              strict_venue=bool(getattr(args, "strict_venue", False)))
    ctx.load(allow_legacy_pristine=True)
    refuse_foreign_pipeline(ctx, "decide")
    install_document_roles(ctx)
    refuse_broken_document_roles(ctx, "decide")
    # Same note as `run` (see there): the decision is produced BY this code, so
    # which code it is has to be in the log of the decision too.
    _snap = pipeline_snapshot_note(ctx)
    if _snap:
        print(f"[decide] {_snap}")
    with ctx.lock("decide"):
        _cmd_decide_locked(ctx, args)


def _cmd_decide_locked(ctx: Ctx, args) -> None:
    # `decide` is NOT the read-only audit the comment in cmd_run_decide claims:
    # it writes decision.json, the round reports and corpus_<root>/, so it
    # must hold the same root lock as run/retry/prune/redline.
    # A root created before the 2026-12-10 rename migrates its feedback areas
    # once, and the manual-override file must exist (and be recorded) before the
    # pristine integrity check below, or a root that never got the setup-time
    # template would be decided without the operator's overrides. Same
    # pre-flight as `run`.
    ensure_root_layout_for_command(ctx, "decide")
    ensure_guideline_for_command(ctx, "decide")
    ctx._champion_select_override = str(getattr(args, "champion_select", None) or "")
    ensure_decision_write_quality(ctx)
    # The report names the venue and quotes its limits. An invalid recorded
    # article type/profile snapshot raises VenueProfileError; uncaught, `decide`
    # printed a traceback instead of the same named refusal setup/set-* give.
    try:
        venue_profile_of(ctx)
    except VenueProfileError as e:
        die(str(e), code=2)
    if getattr(args, "unlink_zotero_fields", False):
        die("decide cannot unlink Zotero fields after the round has been judged: "
            f"{final_clean_dirname(ctx.root)}/ must be the champion pin's bytes, and a post-pin "
            "flatten would publish a different artifact. Set "
            "`format_policy.unlink_zotero_fields` (or "
            "`format_policy.unlink_zotero_fields_at_publish`) in pipeline_config.json "
            "before `run`, so every candidate is flattened before it is scored, or "
            "leave the live fields for the author to unlink manually.", code=2)
    if journal_is_scoped(ctx):
        # A major/minor revision is not decided: there is no field, no judge
        # panel and no champion choice -- the single concern-scoped revision is
        # the answer, and the journal itself decides next. A decision left by an
        # earlier continue-mode chain describes a different package and mode, so
        # archive it instead of letting `status` report it (F46).
        archive_decision_artifacts(
            ctx, "a concern-scoped revision has no champion decision")
        # A truthy non-object `state.journal` passed the `or {}` default and
        # `.get` aborted the concern-scoped decision. `status` already guards
        # the same field; use the same shape here.
        j = ctx.state.get("journal")
        j = j if isinstance(j, dict) else {}
        print(f"[decide] revision mode {journal_mode_of(ctx)!r} "
              f"(option {JOURNAL_MODES[journal_mode_of(ctx)]['option']}): a concern-scoped "
              f"revision has no judge panel and no champion decision.")
        if j.get("submission_dir"):
            print(f"[decide] the submission package is {j['submission_dir']}"
                  + (" (with the response to reviewers)"
                     if j.get("response") else " (no response letter in this mode)"))
        else:
            print(f"[decide] nothing is published yet: run `run` to finish the revision and "
                  f"assemble {JOURNAL_SUBMISSION_DIR}/.")
        return
    R = ctx.rounds_count()
    if R < 1:
        die("pipeline_config.json records no rounds")
    pok, pdetail = pristine_integrity(ctx)
    perrs = pinned_integrity(ctx)
    evid_changed, evid_missing = evidence_integrity(ctx)
    advisories = decide_advisories(ctx)
    rounds_data, problems = [], []
    # A cross-judge conflict audit that could not run is a COVERAGE GAP, not a
    # console warning: the round's manual-check list did not happen, so the
    # decision must carry `judge_conflicts.ok=false` and may not be certified
    # (F026).
    judge_conflict_failures = []
    problems.extend(f"evidence: {e}" for e in evid_changed)
    if not pok:
        problems.append(f"integrity: the pristine original CHANGED ({pdetail}); every judge's "
                        f"regression reference is no longer what is on disk")
    problems.extend(f"integrity: {e}" for e in perrs)
    for note in raw_data_advisories(ctx):
        print(f"[decide] WARNING: {note}")
    chain_ok = bool(pok and not perrs and not evid_changed)
    for e in evid_missing:
        print(f"[decide] note: {e}")
    panel_gaps = {}
    auto_rounds = []
    incomplete_rounds = []
    _panel_gaps_dirty = False
    for r in range(1, R + 1):
        rrec = ctx.round_get(r)
        if rrec.get("status") != "done":
            incomplete_rounds.append(r)
            problems.append(f"round {r}: status={rrec.get('status')!r} (not complete)")
            continue
        # A round's `plan` is schema-accepted as any JSON value; `.get` on a
        # scalar aborted the whole decision report before any round was read.
        _round_plan = rrec.get("plan")
        if not isinstance(_round_plan, dict):
            _round_plan = {}
        _plan_mode = str(_round_plan.get("champion_select") or "").lower()
        if rrec.get("auto_promoted") or _plan_mode in ("revise", "integrate"):
            # NO JUDGE PANEL: this round was auto-promoted. Re-derive the target
            # from the round's OWN recorded plan (never from today's config),
            # verify the stored champion, and report the round as provisional.
            mode = _plan_mode or str(rrec.get("champion_select") or "revise")
            target = auto_champion_vid(ctx, r, mode)
            stored_champ = str(rrec.get("champion") or target)
            # A tolerated stage is a DECLARED provisional result: an exhausted
            # run's best failed trial was used (or, for a root written by the
            # older base-fallback feature, the round closed with its base). It
            # is not a corrupted record, so it is re-derived as provisional
            # instead of becoming an integrity problem.
            _tf = rrec.get("tolerated_fail") or rrec.get("almost_fail") or {}
            _tf_fallback = bool(
                isinstance(_tf, dict) and _tf.get("fallback")
                and stored_champ == A1_ID and stored_champ != target
            )
            agg, sel = auto_round_payload(ctx, r, stored_champ, mode,
                                          fallback=_tf_fallback)
            mismatch = None
            if _tf_fallback:
                sel["tolerated_fail"] = _tf
                sel["tolerated_fail_fallback"] = True
                sel["promised_champion"] = str(_tf.get("promised_champion") or target)
                print(f"[decide] round {r}: {stored_champ} is the recorded TOLERATED_FAIL "
                      f"fallback (the promised {target} never finished); the round is "
                      f"PROVISIONAL (not a scored/certified decision)")
            else:
                if stored_champ != target:
                    mismatch = (f"auto-promoted champion {stored_champ!r} != the version its "
                                f"plan names ({target!r})")
                    problems.append(f"round {r}: {mismatch}; the round record is inconsistent")
                print(f"[decide] round {r}: {stored_champ} was auto-promoted by "
                      f"--champion-select {mode}; no judge panel exists, so the round is "
                      f"PROVISIONAL (not a scored/certified decision)")
            if _tf and not _tf_fallback:
                sel["tolerated_fail"] = _tf
                print(f"[decide] round {r}: a TOLERATED_FAIL stage's best failed trial was "
                      f"used; the round is PROVISIONAL (not a scored/certified decision)")
            auto_rounds.append(r)
            rounds_data.append({"round": r, "agg": agg, "sel": sel,
                                "pin": find_pin(ctx, rrec.get("pin_id")) or {},
                                "winner": find_winner(ctx, r), "stored": rrec,
                                "mismatch": mismatch, "auto_promoted": True})
            continue
        # `status` tolerates a scalar field as "no field", but `decide` must
        # RE-DERIVE the ranking from it: the scalar reached `list(field_ids)`
        # and aborted the report (and later readers). A completed round cannot
        # be decided from a field that is not a list, so name the damage.
        _round_field = rrec.get("field")
        if _round_field is not None and not isinstance(_round_field, (list, tuple)):
            die(f"state.json is damaged: round {r} has a non-list 'field' "
                f"({_round_field!r}); its decision cannot be re-derived.\n"
                f"       {ctx.state_path}", code=2)
        field = status_round_field(rrec)
        # cr is judged by the post-repair pool, not the regular field.
        _pre_recompute_field = [v for v in field if str(v) != CHAMPION_REPAIRED_ID]
        # Re-derive the round with the recorded anti-regression rule. The
        # ranking has no floor or dedup mode now; both were removed, so a
        # re-decision cannot read a mutable mode from today's configuration.
        _round_stats = state_dict(rrec.get("stats"))
        _recorded_rule = rrec.get("anti_regression_rule") or next(
            (s.get("anti_regression_rule") for s in _round_stats.values()
             if isinstance(s, dict)), None)
        # A legacy round that predates the record was decided with the
        # historical default. Passing None made `aggregate_round` read TODAY's
        # config, so changing `--vs-original-rule` re-ranked a past decision
        # (F27). The ranking has no dedup mode to read.
        agg = aggregate_round(ctx, r, _pre_recompute_field,
                              rule=_recorded_rule or VS_ORIGINAL_RULE)
        # Keep every decided round's own raw-score file present and current, even
        # for roots whose round predates it (the same file `run` writes at
        # aggregation time).
        try:
            _rp = write_round_raw_scores(ctx, r, agg)
            print(f"[decide] round {r} raw scores -> {_rp.relative_to(ctx.root)}")
        except OSError as e:
            print(f"[decide] round {r} WARNING: could not write its raw scores: {e}")
        try:
            _icp = write_round_issue_census(ctx, r, agg)
            _imp = write_round_issue_matrix(ctx, r, agg)
            _icup = write_round_issue_cumulative(ctx, r, agg)
            _dfp = write_round_defects(ctx, r, agg)
            _pwp = write_round_pairwise_defects(ctx, r, agg)
            print(f"[decide] round {r} issue census -> {_icp.relative_to(ctx.root)}"
                  f"; severity_tier_category matrix -> {_imp.relative_to(ctx.root)}"
                  f"; prefix sums -> {_icup.relative_to(ctx.root)}"
                  f"; defects -> {_dfp.relative_to(ctx.root)}"
                  f"; pairwise defects -> {_pwp['markdown'].relative_to(ctx.root)}")
        except OSError as e:
            print(f"[decide] round {r} WARNING: could not write its issue census: {e}")
        # The LLM defect audit (diagnostic; the same flags as `run`).  The stored
        # verdicts are reused when the defect rows are unchanged, so a
        # `run` + `decide` pair pays for the audit once.
        try:
            _prov = ctx.state.get("judge_provider") or {}
            # The audit defaults to the judge's OWN harness and model, so hand it
            # the argv the judge ran, not just the binary: `run` records
            # `judge_argv`; a root recorded before it falls back to the path.
            # `judge_argv` is a recorded JSON list; anything else (a legacy or
            # hand-edited string) is ignored rather than iterated per character.
            _jargv = _prov.get("judge_argv")
            # Only a recorded argv is replayable. The old fallback to the lone
            # `judge` basename launched `dsh`/`codex` with no subcommand and no
            # prompt; pass None so resolution reports it unavailable.
            _jcmd = ([str(x) for x in _jargv]
                     if isinstance(_jargv, list) and _jargv else None)
            _dcmd, _dsrc = resolve_defect_audit_cmd(
                args, _jcmd, bool(_prov.get("judge_manual")),
                ctx.state.get("defect_audit") or {})
            # An explicit choice made on `decide` must be remembered like one
            # made on `run`; otherwise the next decide re-derives a different
            # backend (or skips the audit) despite the documented contract.
            record_defect_audit_choice(ctx, _dcmd, _dsrc)
            _da = write_round_defect_audit(
                ctx, r, agg=agg, agent_cmd=_dcmd,
                timeout=getattr(args, "timeout", None), source=_dsrc)
            if _da.get("used") and _da.get("ok"):
                _dst = " (reused)" if _da.get("reused") else ""
                print(f"[decide] round {r} LLM defect audit{_dst}: "
                      f"{_da.get('tp', 0)} TP / {_da.get('fp', 0)} FP of "
                      f"{_da.get('rows', 0)} defect row(s) -> "
                      f"reports/round{r}_auditedTP_defects.csv "
                      f"(+ audited census/matrix/cumulative/raw scores)")
            elif _da.get("used"):
                print(f"[decide] round {r} WARNING: the LLM defect audit produced no "
                      f"verdict ({_da.get('reason')}); no audited files were written")
                # A default-ON diagnostic that could not run is a SKIPPED CHECK,
                # not a console line: the report/decision must say the panel's
                # defect rows were never independently verified. It is not a
                # certification gate (the ranking never reads the audit).
                problems.append(defect_audit_failure_note(r, _da))
            elif _da.get("skipped"):
                # An unavailable backend is a SKIPPED check, not an explicit
                # opt-out: record it in the decision like a failed audit.
                print(f"[decide] round {r} WARNING: the LLM defect audit is "
                      f"unavailable ({_da.get('reason')})")
                problems.append(defect_audit_failure_note(r, _da))
            else:
                print(f"[decide] round {r} note: the LLM defect audit is off "
                      f"({_da.get('reason')})")
        except Exception as e:                                       # noqa: BLE001
            print(f"[decide] round {r} WARNING: the LLM defect audit failed: {e}")
            problems.append(
                f"round {r}: the LLM defect audit failed ({type(e).__name__}: {e}); "
                f"the defect rows were NOT independently verified (TP/FP)")
        # Cross-judge conflicts: flag every contradiction between the round's
        # independent judge sessions as a REQUIRED MANUAL CHECK.  The mechanical
        # pass always runs; the LLM pass is OFF by default and runs only for an
        # explicit --conflict-agent[-cmd] or PAPER_CONFLICT_AGENT_CMD this
        # invocation (the backend `run` recorded stays diagnostic).
        try:
            _cfd = write_round_judge_conflicts(
                ctx, r, agg=agg,
                agent_cmd=conflict_agent_cmd_from_args(args, ctx),
                timeout=getattr(args, "timeout", None))
            _cfc = _cfd.get("counts") or {}
            print(f"[decide] round {r} judge conflicts -> "
                  f"reports/round{r}_judge_conflicts.md "
                  f"({_cfc.get('total', 0)} conflict(s): {_cfc.get('blocker', 0)} blocker, "
                  f"{_cfc.get('major', 0)} major, {_cfc.get('minor', 0)} minor)")
        except Exception as e:                                       # noqa: BLE001
            _jcf = f"round {r}: the cross-judge conflict audit FAILED ({type(e).__name__}: {e})"
            judge_conflict_failures.append(_jcf)
            print(f"[decide] round {r} WARNING: judge-conflict audit failed: {e}")
        # The same guard `run` applies before deciding a round: a shrunk panel must
        # never be certified. `run` refuses to decide; `decide` must refuse to sign.
        gaps = [vid for vid in agg["field"]
                if not (agg["stats"].get(vid) or {}).get("complete")]
        if gaps:
            panel_gaps[r] = gaps
            _need = (agg.get("scores_per_version_by_version") or {})
            _need = ", ".join(f"{v}: {_need.get(v, agg['scores_per_version'])}"                              for v in gaps)
            problems.append(
                f"round {r}: JUDGE PANEL INCOMPLETE for {', '.join(gaps)} "
                f"({_need} directed scores are required); "
                f"the round is NOT certified -- repair the failing judge session(s) with "
                f"`retry --run <ID>` and re-run the round")
            write_json_atomic(ctx.reports_dir / f"round{int(r)}_panel_gaps.json",
                              {"round": int(r), "gaps": gaps,
                               "diagnostics": agg.get("diagnostics") or {},
                               "checked": utcnow()})
            # `run` records the gap on the round record; `decide` used to write
            # only the report file, so `status` (which reads the record) hid
            # exactly the blocker that made the decision uncertified.
            rrec["panel_gaps"] = {"round": int(r), "gaps": gaps,
                                  "checked": utcnow()}
            _panel_gaps_dirty = True
        else:
            if rrec.pop("panel_gaps", None) is not None:
                _panel_gaps_dirty = True
            _stale_gaps = ctx.reports_dir / f"round{int(r)}_panel_gaps.json"
            if _stale_gaps.exists():
                with contextlib.suppress(OSError):
                    _stale_gaps.unlink()
        sel = select_champion(ctx, r, agg)
        if isinstance(rrec.get("audit_panels"), dict) and rrec.get("audit_panels"):
            sel = dict(sel)
            sel["audit_panels"] = rrec["audit_panels"]
        # `select_champion` derives the winner from the field and cannot know a
        # tolerated stage; `finalize_round` recorded it on the round. Re-derive
        # it into the decision's selection, exactly as the auto branch does, or
        # decision.json loses the tolerated run names (F112).
        sel = selection_with_tolerated(sel, rrec)
        # SEVERE WARNING, never a fatal error: three single-dimension orders
        # (defect count, median, mean) are reported beside the pre-registered
        # key. A pair that disagrees means the champion's lead depends on which
        # measurement is read; the decision continues, the warning is recorded
        # on the round and printed, and the report asks the operator to read
        # the packages by hand.
        _rw = list(sel.get("ranking_warnings") or [])
        if _rw:
            rrec["ranking_warnings"] = _rw
            _panel_gaps_dirty = True
            for _w in _rw:
                print(f"[decide] round {r}: SEVERE WARNING (non-fatal): {_w['note']}")
        elif rrec.pop("ranking_warnings", None) is not None:
            _panel_gaps_dirty = True
        sel, mismatch = decision_champion_selection(ctx, r, agg, sel, rrec)
        if mismatch:
            problems.append(f"round {r}: {mismatch}; the pinned chain is NOT re-derived "
                            f"silently -- inspect the judge sheets or `retry` the round")
        rounds_data.append({"round": r, "agg": agg, "sel": sel,
                            "pin": find_pin(ctx, rrec.get("pin_id")) or {},
                            "winner": find_winner(ctx, r), "stored": rrec,
                            "mismatch": mismatch})
    try:
        _cfp = write_judge_conflicts_todo(ctx)
        print(f"[decide] judge-conflict manual TODO list -> "
              f"{_cfp.relative_to(ctx.root).as_posix()}")
    except OSError as e:
        print(f"[decide] WARNING: could not write the judge-conflict TODO list: {e}")
        recover_stage_incident("ARTIFACT_INCOMPLETE", "judge-conflict TODO list", e,
                               action="preserve the conflict reports and continue the decision",
                               effect="the author handoff may be missing or stale")
    if _panel_gaps_dirty:
        ctx.save_state()
    if not rounds_data:
        print("No completed rounds yet; nothing to decide.")
        for p in problems:
            print(f"  - {p}")
        # reports/decision.json's `readiness` block is what the status readme
        # points at; this branch used to exit before the decision.json write
        # below, leaving that pointer dangling.
        _no_round = {"submission_ready": False, "blocking_findings": 1,
                     "advisory_findings": 0,
                     "findings": [{"rule": "DECIDE-NO-ROUND",
                                   "detail": "no round has completed, so there is no "
                                             "published package to assess"}]}
        try:
            # The no-round record must satisfy the SAME `decision_record_problems`
            # the normal path runs: exit 2 is the COMMAND's "nothing to decide"
            # status, not a certification code (the schema allows 0/4/5), and a
            # readiness row without a rule is invalid. Record the decision axis
            # as BLOCKED/5 while main() still exits 2.
            _no_certification = {"certified": False, "integrity": "blocked",
                                 "submission_ready": False,
                                 "exit_code": 5,
                                 "blockers": (list(problems)
                                              or ["no round has completed"]),
                                 "hash_checks": ("skipped" if hash_checks_skipped()
                                                 else "verified")}
            if hash_checks_skipped():
                _no_certification["notes"] = [hash_skip_note()]
            write_json_atomic(ctx.reports_dir / "decision.json", {
                "generated": utcnow(), "pipeline_root": str(ctx.root),
                "version": VERSION, "problems": list(problems), "rounds": [],
                "integrity": {"pristine_ok": pok, "pristine_detail": pdetail,
                              "pinned_errors": perrs,
                              "hash_checks": ("skipped" if hash_checks_skipped()
                                              else "verified"),
                              "hash_checks_note": hash_skip_note() or None},
                "certification": _no_certification,
                "readiness": _no_round, "exit_code": 2})
        except OSError as e:
            print(f"[decide] WARNING: could not write reports/decision.json: {e}")
            recover_stage_incident("ARTIFACT_INCOMPLETE", "no-round decision JSON", e,
                                   action="continue writing the other no-round verdicts",
                                   effect="reports/decision.json may be missing or stale")
        # README.md and `status` both promise `reports/DECISION_REPORT.md`, but
        # this branch exited before the report was built, so the promised path
        # was absent (or a STALE report from an earlier decision stayed beside
        # the new decision.json). Write an explicit no-answer report: the
        # normal template's "final answer" section would name a round-0
        # "champion None", which is not a state this decision has (F016).
        try:
            _rep = [
                "# Round Pipeline — Decision Report", "",
                f"Generated: {utcnow()}  |  pipeline root: `{ctx.root}`  |  "
                f"orchestrator v{VERSION}",
                f"Config: rounds={ctx.rounds_count()} "
                f"judges/version={judges_config_note(ctx)} "
                f"integrators/round={integrators_config_note(ctx)} "
                f"| source: `{ctx.cfg.get('source')}`",
                "",
                "**Decision: BLOCKED.** No round has completed, so there is "
                "no champion, no judge panel and no published package to assess.",
                "",
                "## 0. Integrity", "",
                (f"- pristine original: not verified (--skip-hash)"
                 if hash_checks_skipped()
                 else f"- pristine original: {'ok' if pok else 'CHANGED'} ({pdetail})"),
                (f"- pinned champion chain: not verified (--skip-hash) "
                 f"({len(ctx.state.get('pinned') or [])} pinned version(s))"
                 if hash_checks_skipped()
                 else f"- pinned champion chain: {'ok' if not perrs else 'CHANGED'} "
                      f"({len(ctx.state.get('pinned') or [])} pinned version(s))"),
            ]
            for e in perrs:
                _rep.append(f"  - {e}")
            if problems:
                _rep += ["", "**Problems recorded while recomputing the decision:**", ""]
                _rep += [f"- {p}" for p in problems]
            _rep += [
                "", "## Final answer", "",
                "There is no final answer: no round reached status `done`. Run the "
                "round(s) with `run` (repairing a failed session with "
                "`retry --run <ID>`), then re-run `decide`. The sibling "
                f"`{FINAL_CLEAN_README_NAME}` records the same skipped-publication "
                "state.", "",
            ]
            write_text_atomic(ctx.reports_dir / "DECISION_REPORT.md", "\n".join(_rep))
            print(f"[decide] report:   {ctx.reports_dir / 'DECISION_REPORT.md'}")
        except OSError as e:
            print(f"[decide] WARNING: could not write reports/DECISION_REPORT.md: {e}")
            recover_stage_incident("ARTIFACT_INCOMPLETE", "no-round decision report", e,
                                   action="continue writing the sibling publication status",
                                   effect="reports/DECISION_REPORT.md may be missing or stale")
        # The sibling status readme is documented in README.md as the record
        # of the skip when no winner/pin exists, and write_final_clean_readme()
        # says decide always writes it. This branch used to exit before the
        # publication/readme, so a caller waiting for the promised file saw a
        # bare exit 2 (and could not tell whether the readme was skipped or
        # forgotten).
        try:
            _readme_cert = {"certified": False, "submission_ready": False,
                            "blockers": list(problems) or ["no round has completed"],
                            "exit_code": 2,
                            "hash_checks": ("skipped" if hash_checks_skipped()
                                            else "verified")}
            if hash_checks_skipped():
                _readme_cert["notes"] = [hash_skip_note()]
            _readme = write_final_clean_readme(
                ctx,
                _readme_cert,
                {},
                {"skipped": "there is no completed round yet, so no champion/pin exists"})
            print(f"[decide] status readme -> {_readme.relative_to(ctx.root).as_posix()}")
        except OSError as e:
            print(f"[decide] WARNING: could not write the status readme: {e}")
            recover_stage_incident("ARTIFACT_INCOMPLETE", "no-round publication status", e,
                                   action="preserve any earlier decision reports",
                                   effect="corpus.readme.md may be missing or stale")
        # This is a normal no-round verdict, not a refusal: the command wrote
        # decision.json, DECISION_REPORT.md and the status readme.  Tell main()
        # so the recovery journal does not label it COMMAND_REFUSED/blocked
        # (F67).
        global LAST_VERDICT
        LAST_VERDICT = {
            "command": "decide", "code": 2,
            "message": "No completed rounds yet; nothing to decide.",
            "outputs": [
                str(ctx.reports_dir / "decision.json"),
                str(ctx.reports_dir / "DECISION_REPORT.md"),
            ],
        }
        sys.exit(2)
    final = rounds_data[-1]
    # A bounded repair that failed leaves its confirmed repair-plan rows
    # unapplied (the audited pre-repair package is what was judged). Rule 10
    # requires the unrepaired record to travel with the decision; before F014 it
    # was visible only on the console.
    _repair_failures = revision_repair_failures(rounds_data, ctx)
    for _rf in _repair_failures:
        if str(_rf.get("status") or "") == "audit_failed":
            problems.append(
                f"round {_rf.get('round')}: the MANDATORY revision audit FAILED "
                f"({str(_rf.get('error') or 'no error recorded')[:240]}); no bounded "
                f"repair plan was produced")
            continue
        _rf_status = str(_rf.get("status") or "")
        if _rf_status == "not_run":
            # The audit confirmed rows but the repair never ran: there are no
            # rejected edits and no rollback to describe (F127).
            problems.append(
                f"round {_rf.get('round')}: the revision audit confirmed "
                f"{_rf.get('rows', '?')} repair-plan row(s) but the bounded repair NEVER RAN "
                f"({str(_rf.get('error') or 'no error recorded')[:240]}); the un-repaired "
                f"arm was judged")
            continue
        if _rf_status == "unverified":
            problems.append(
                f"round {_rf.get('round')}: the bounded repair was APPLIED but "
                f"{_rf.get('rows', '?')} repair row(s) remain UNVERIFIED "
                f"({str(_rf.get('error') or 'no error recorded')[:240]}); the author must "
                f"clear the verification warnings")
            continue
        problems.append(
            f"round {_rf.get('round')}: the bounded repair FAILED "
            f"({str(_rf.get('error') or 'no error recorded')[:240]}) -- "
            + ("the audited pre-repair package was restored and judged"
               if _rf.get("rolled_back") else
               "the rejected edits could not be rolled back, so this arm is not publishable")
            + f"; {_rf.get('rows', '?')} confirmed repair-plan row(s) were NOT applied")
    # A round that used a TOLERATED_FAIL trial is PROVISIONAL: its exhausted
    # stage never passed its postcheck, so the decision may not be certified
    # even when a panel is complete (rule 10: output is not certification).
    _decided_rounds = {rd["round"] for rd in rounds_data}
    # A tolerated judge or response run is not in `round_run_plan`, so read the
    # run records too -- but only the runs of the rounds this decision covers.
    # A tolerated run in a later, incomplete round cannot block (or be hidden
    # by) this decision; that round is a separate decision.
    _tolerated_rounds = sorted(
        {rd["round"] for rd in rounds_data
         if (rd.get("stored") or {}).get("tolerated_fail")
         or (rd.get("sel") or {}).get("tolerated_fail")}
        | {int(rec["round"]) for rec in ctx.runs()
           if rec.get("tolerated_fail") and rec.get("status") == "done"
           and rec.get("round") is not None
           and int(rec["round"]) in _decided_rounds}
    )
    _tol_note = ""
    if _tolerated_rounds:
        _tol_note = ("round(s) " + ", ".join(str(r) for r in _tolerated_rounds)
                     + " used TOLERATED_FAIL stage(s): a stage exhausted its retries and "
                       "its best failed trial was used; the decision is PROVISIONAL and "
                       "not certified")
        print(f"[decide] {_tol_note}")
    # The anti-regression gate exempts the round's own base (select_champion: the
    # base is the incumbent the no-progress fallback crowns), so the FINAL champion
    # can be a row the panel judged worse than the pristine original -- in round 2+
    # that is the inherited champion re-judged by a stricter panel. The selection
    # rule is left alone; decide simply must not sign that winner as certified,
    # exactly like an incomplete panel.
    _final_agg = merge_post_repair_agg(final["agg"], final["stored"])
    final_champ_row = stats_row_for(_final_agg, final["stored"].get("champion_rep")
                                      or final["stored"].get("champion"))
    final_regression = None
    if final_champ_row and final_champ_row.get("anti_regression_ok") is False:
        final_regression = (f"the final champion {final['stored'].get('champion')!r} is judged "
                            f"WORSE than the pristine original (vs_original median "
                            f"{final_champ_row.get('vs_original')!r} < "
                            f"{VS_ORIGINAL_TOLERANCE:g})")
        problems.append(f"round {final['round']}: {final_regression}; the anti-regression gate "
                        f"exempts the round's base, so the answer is NOT certified")
    # A pre-registered early stop (--stop-after-no-progress) is a deliberate end
    # of the run, not an unfinished one: the answer is final, and the stop is
    # recorded in decision.json / the report.
    _stopped_raw = state_dict(ctx.state.get("stopped_early"))
    # A stop record only explains the run when it stopped at the FINAL decided
    # round of THIS configured run. A record from an earlier invocation that
    # later resumed and drove more rounds is stale and must not exempt the
    # still-incomplete configured rounds from certification.
    _stop_applies = bool(_stopped_raw) \
        and int(_stopped_raw.get("after_round") or -1) == int(final["round"]) \
        and int(_stopped_raw.get("planned_rounds") or -1) == int(R)
    _stopped = _stopped_raw if _stop_applies else {}
    partial_run = final["round"] < R and not _stop_applies
    provisional = partial_run or bool(auto_rounds) or bool(_tolerated_rounds)
    win_dir = (contained_under(ctx.root, final["stored"]["winner_dir"])
               if final["stored"].get("winner_dir") else None)
    _win_ok = bool(final["stored"].get("winner_dir") and win_dir and win_dir.is_dir())
    win_captions = (scan_captions_in_sources([(win_dir, "", ())], limit=caption_limit_of(ctx))
                    if _win_ok else None)
    win_lengths = (scan_lengths_in_sources([(win_dir, "", ())],
                                           profile=venue_profile_of(ctx, required=False))
                   if _win_ok else None)
    win_format = (scan_format_in_sources([(win_dir, "", ())], policy=format_policy_of(ctx))
                  if _win_ok else None)
    win_token = (revision_token_for_dir(win_dir) if _win_ok else None)
    cap_ok, cap_note = caption_gate(win_captions)
    caption_warnings = []
    if win_captions and win_captions.get("over_limit"):
        caption_warnings.append(
            f"{len(win_captions['over_limit'])} caption(s) in the final winner exceed the "
            f"SUGGESTED {win_captions.get('limit')}-word length (advisory; the winner keeps its "
            f"place and nothing is failed on caption length): "
            + ", ".join(f"{c['document']}:{c['caption']} ({c['words']})"
                        for c in win_captions["over_limit"][:5]))
    if win_captions and win_captions.get("unparsed"):
        caption_warnings.append("caption text could not be parsed in: "
                                + ", ".join(win_captions["unparsed"][:5])
                                + " (verify M18 manually)")
    if win_captions and win_captions.get("suspected_count"):
        caption_warnings.append(
            f"{win_captions['suspected_count']} figure-like line(s) in the final winner were NOT "
            f"recognised as captions by the code-side scan (M18 is advisory, so nothing is gated "
            f"on it): "
            + " | ".join(win_captions.get("suspected", [])[:5]) + " (verify M18 manually)")
    length_warnings = []
    if win_lengths and win_lengths.get("over_limit"):
        def _length_brief(row):
            if str(row.get("section") or "") == "cover letter":
                return (f"{row.get('document')}: cover letter TOTAL "
                        f"{row.get('total_words')} words (cap {row.get('total_max')})")
            return (f"{row.get('document')}: {row.get('section')} {row.get('words')} words "
                    f"(cap {row.get('cap')})")
        length_warnings.append(
            f"{len(win_lengths['over_limit'])} abstract/main-text/cover-letter limit(s) in "
            f"the final winner "
            f"exceed this pipeline's relaxed caps (advisory for ranking; the winner keeps its "
            f"place, but an over-cap FINAL package is not submission-ready): "
            + ", ".join(_length_brief(r) for r in win_lengths["over_limit"][:5]))
    if win_lengths and win_lengths.get("unparsed"):
        length_warnings.append("abstract/main-text text could not be parsed in: "
                               + ", ".join(win_lengths["unparsed"][:5])
                               + " (verify M19 manually)")
    # Formatting gate (opt-in): the code-side OOXML scan is advisory unless
    # `decide --format-gate` is given. High-severity findings (a break-only
    # paragraph, tracked changes, a rendered blank page) then become decision
    # problems, so the champion is not certified with a submission-ready label.
    format_problems = []
    format_unavailable = ""
    if win_format:
        format_problems = [f"formatting: {r['document']} {r['location']}: {r['evidence']}"
                           for r in (win_format.get("rows") or [])
                           if r.get("severity") == "high"]
        if win_format.get("unavailable"):
            format_unavailable = (f"the OOXML formatting scanner was UNAVAILABLE: "
                                  f"{win_format['unavailable']}")
        if getattr(args, "format_gate", False):
            problems.extend(format_problems)
            if format_unavailable:
                problems.append(f"formatting: {format_unavailable} -- the scan cannot "
                                f"certify the winner under --format-gate")
    # RESIDUAL gate (opt-in): the pipeline's own artefacts can leave a champion
    # with items it already knows how to state -- an answerable `searchable`
    # hand-off marker, a review whose decision tables were boilerplate or
    # unfilled, or unsourced numbers in the abstract/legends. Always recorded;
    # `--residual-gate` makes them decision problems.
    residuals = collect_residuals(ctx)
    if isinstance(getattr(ctx, "state", None), dict):
        # One decide's applied gate overrides, not every past invocation's.
        ctx.state.pop("guideline_gate_overrides", None)
    # `README-AUTHOR-PROVIDED-INSTRUCTION.md` at the source root is the operator/author's
    # explicit manual-override file: a matching `tolerate` downgrades a residual to
    # advisory, `ignore` removes it from the gate. The applied directive is
    # recorded, never silent.
    residuals = apply_guideline_to_residuals(ctx, residuals)
    # The two opt-out gates are collected here so the CERTIFICATION verdict (and
    # the status readme) carries them. They no longer gate the clean copy itself
    # (2026-10-01: the directory is generated whenever a champion/pin exists,
    # operator's request); the readme says NOT CERTIFIED and why. When no
    # champion exists there is nothing to publish, and the readme records the
    # skip reason.
    # A round with no readable cross-judge conflict report is NOT AUDITED. It
    # must block a CERTIFIED answer, which otherwise coexisted with
    # judge_conflicts.ok=false (F19). Only the DECIDED rounds are this
    # decision's audit scope: a pre-registered stop deliberately leaves later
    # configured rounds unrun, so they have no report to expect and must not
    # turn the documented FINAL answer into a blocker. A provisional answer is
    # never certified, and an auto-promoted round ran no judge panel, so its
    # gap is recorded in decision["judge_conflicts"] below without blocking.
    _coverage_failures = judge_conflict_coverage_failures(ctx, int(final["round"]))
    if not provisional:
        for _msg in _coverage_failures:
            if not any(_msg in str(_f) for _f in judge_conflict_failures):
                judge_conflict_failures.append(_msg)
    gate_problems = []
    # A failed cross-judge conflict audit means the required manual-check list
    # was never produced for that round. `decide` used to print a WARNING and
    # carry on to a certified decision (F026); it now blocks certification.
    for _jcf in judge_conflict_failures:
        gate_problems.append(
            f"{_jcf}; the required cross-judge manual checks were NOT produced, so "
            f"the decision cannot be certified")
    if _tol_note:
        gate_problems.append(_tol_note)
    if getattr(args, "format_gate", False) and format_problems:
        gate_problems.append(f"{len(format_problems)} HIGH-severity formatting finding(s) in the "
                             f"final winner (--format-gate)")
    if getattr(args, "format_gate", False) and format_unavailable:
        gate_problems.append(f"{format_unavailable} (--format-gate)")
    if residuals.get("gating") and getattr(args, "residual_gate",
                                            DEFAULT_RESIDUAL_GATE):
        gate_problems.append(f"{len(residuals['gating'])} gated residual(s) "
                             f"(--residual-gate is ON by default; --non-residual-gate records "
                             f"them as advisory only)")
    if gate_problems:
        problems.extend(f"gate: {p}" for p in gate_problems)
    if residuals.get("gating") and getattr(args, "residual_gate",
                                            DEFAULT_RESIDUAL_GATE):
        problems.extend(f"residual: {it}" for it in residuals["gating"])
    for it in residuals.get("advisory") or []:
        print(f"[decide] residual (advisory, never gated): {it}")
    # A clean, self-contained copy of the champion that can seed the NEXT
    # pipeline run (`setup --source <root>/corpus_<root name>`). It is ALWAYS
    # built, certified or not (2026-10-01, operator's request): the certification
    # verdict and the reasons travel in the SIBLING `corpus.readme.md`
    # (never inside the directory, which must stay byte-clean manuscript
    # content). `_clean_reason` is now only the note the readme carries.
    # A final champion the panel judged WORSE than the pristine original is not
    # a package to hand to the next run; ANY round's recomputation mismatch
    # blocks, exactly as it blocks `certification` below.
    # SUBMISSION READINESS (separate from process certification): the published
    # package's own findings -- a form shell, internal working material -- are
    # recorded on every decision; `--require-ready` turns them into blockers.
    # The copy is built whenever a champion/pin exists (certified or not), so
    # these findings are known BEFORE the verdict is stamped: the readiness blockers join `gate_problems`
    # first, and `corpus.certified` is derived from the completed
    # reason afterwards. Stamping it first wrote `corpus.certified:
    # true` beside `certification.certified: false` -- exactly the split
    # `final_clean_reason` exists to prevent.
    final_clean = publish_final_clean(ctx, final, True, "",
                                      flatten_zotero=bool(getattr(
                                          args, "unlink_zotero_fields", False)),
                                      residuals=residuals)
    published_lengths = final_clean.get("lengths") or win_lengths
    readiness = package_readiness(
        final_clean, residuals=residuals,
        author_to_complete=author_to_complete_mode_of(ctx),
        lengths=published_lengths,
        # A pre-migration root has no recorded `submission_policy` key, but the
        # PUBLISHER always applies the path-prefix rule (the historical label is
        # kept). Reading the absent key as "no policy" reported an empty
        # submission as ready.
        submission_policy=(str(ctx.cfg.get("submission_policy"))
                          if ctx.cfg.get("submission_policy") else "filename-prefix"))
    readiness = apply_guideline_to_readiness(ctx, readiness)
    gate_problems.extend(readiness_gate_problems(readiness,
                                                 bool(getattr(args, "require_ready", False))))
    if incomplete_rounds and not _stop_applies:
        # `problems` carried this but `decide_certification` did not read it:
        # a later completed round could still be labelled CERTIFIED. A
        # PRE-REGISTERED stop is a deliberate end: the rounds after it are
        # supposed to be incomplete.
        gate_problems.append(
            "round(s) " + ", ".join(str(r) for r in incomplete_rounds)
            + " are not complete")
    # The published package AND its promised archive are part of the answer
    # (AGENTS.md rule 10): a decision that could not build either is not
    # certified, and its readme must say what is missing. The zip's `ok:false`
    # used to be recorded in `final_clean` and then ignored here.
    gate_problems.extend(final_clean_publication_problems(final_clean))
    # Apply the guideline ONCE to the fully assembled blocker list: a
    # `tolerate` or `ignore` target that reached a gate up to here stops gating
    # (the override is recorded on the decision), and nothing about the ranking,
    # the pin or the read-only evidence changes. This runs BEFORE `problems` is
    # derived from `gate_problems`, so the machine-readable blocker list and the
    # certification verdict cannot disagree about the same override.
    gate_problems = apply_guideline_to_gate_problems(ctx, gate_problems)
    # `problems` already carried the individual `formatting:` lines copied from
    # `format_problems` BEFORE the override above removed only the aggregate
    # gate string, so `ignore: formatting` left the blockers in decision.json
    # while certification became clean. Apply the SAME override to the final
    # machine-readable list.
    problems = apply_guideline_to_gate_problems(ctx, problems)
    # F022: `problems` is the top-level machine-readable blocker list. The
    # readiness/incomplete-round/publication blockers were appended only to
    # `gate_problems`, so decision.json could show `problems: []` beside
    # `certified: false`. Keep one list: add every gate blocker not already there.
    for _gp in gate_problems:
        _line = f"gate: {_gp}"
        if _line not in problems:
            problems.append(_line)
    # Compute the operator-chosen gaps BEFORE the verdict: a decision that ran
    # without its mandatory audit (or with no review source) must carry them in
    # the certification, the report and the status readme, not only in a side
    # file written afterwards (AGENTS.md rule 10: no output calls it clean).
    _gaps = named_gaps(ctx)
    _clean_reason = final_clean_reason(final, rounds_data, R, final_regression, chain_ok,
                                       provisional, panel_gaps, gate_problems,
                                       auto_promoted=auto_rounds,
                                       skipped=final_clean.get("skipped"),
                                       named_gaps=_gaps)
    final_clean["certified"] = not _clean_reason
    final_clean["certification_note"] = _clean_reason or None
    # `action` is invocation-specific and excluded here, but certification's
    # clean_version (p20) still embeds it and `published`: bytes are not stable.
    final_clean_json = {k: v for k, v in final_clean.items() if k != "action"}
    integrity = {"pristine_ok": pok, "pristine_detail": pdetail, "pinned_errors": perrs,
                 "evidence_not_verifiable": list(evid_missing),
                 "hash_checks": "skipped" if hash_checks_skipped() else "verified",
                 "hash_checks_note": hash_skip_note() or None,
                 "recovery": advisories["recovery"],
                 "visual_not_verified": advisories["visual_not_verified"]}
    # CERTIFICATION: ONE verdict that the process exit code, decision.json and
    # the report all read from (`decide_certification`). Before this block a
    # failed `decide` wrote a decision.json with no explicit verdict (and could
    # even publish the clean copy first); a reader could not tell a certified
    # answer from a refused one without re-deriving the exit conditions.
    certification = decide_certification(
        gate_problems, rounds_data, chain_ok, panel_gaps, final_regression, provisional,
        bool(getattr(args, "require_complete", False)), final["round"], R,
        final_clean, final_clean.get("skipped"), auto_promoted=auto_rounds,
        named_gaps=_gaps)
    # `--skip-hash`: the verification passes did NOT run, so the verdict says so
    # -- a NOTE, never a blocker (skipping is the operator's explicit choice) and
    # never the word "verified". `certified` keeps its meaning: "nothing THIS
    # invocation could check blocks the answer".
    certification["hash_checks"] = "skipped" if hash_checks_skipped() else "verified"
    if hash_checks_skipped():
        certification["notes"] = list(certification.get("notes") or []) + [hash_skip_note()]
    if not guided_review_enabled(ctx):
        # The operator chose `--no-guided-review`: the decision is honest only
        # if the report/certification names the class that was never reviewed
        # (F07). A note, not a blocker: the operator asked for this mode. When
        # the cold-start review is ALSO off, do not claim it is the only
        # discovery source: record the both-reviews-off gap instead (F03).
        certification["guided_review_gap"] = certification_guided_review_gap(ctx)
        certification["notes"] = list(certification.get("notes") or []) + [
            "guided review: OFF -- the general checklist pass did not run; its classes "
            "are a named gap, not a clean result"]
    certification["submission_ready"] = readiness["submission_ready"]
    certification["package_findings"] = readiness["findings"]
    if _repair_failures:
        # An explicit note, not a blocker: the judged bytes are the audited
        # pre-repair package, but the operator MUST see that the confirmed plan
        # was not applied (F014, rule 10).
        certification["revision_repair"] = _repair_failures
        _repair_rounds = ", ".join(str(x.get("round")) for x in _repair_failures)
        _audit_only = [x for x in _repair_failures if str(x.get("status") or "") == "audit_failed"]
        if _audit_only:
            certification["notes"] = list(certification.get("notes") or []) + [
                f"round(s) {', '.join(str(x.get('round')) for x in _audit_only)}: the "
                f"mandatory revision audit FAILED, so no bounded repair plan was produced"]
        if len(_audit_only) != len(_repair_failures):
            certification["notes"] = list(certification.get("notes") or []) + [
                f"round(s) {_repair_rounds}: a bounded repair FAILED, so its confirmed "
                f"repair-plan row(s) were not applied to the judged package; the audited "
                f"pre-repair bytes were kept and the unrepaired defects stay on record"]
    record_anonymity_gaps(ctx, certification); cert_blockers = certification["blockers"]  # F-002
    cert_notes = certification["notes"]
    # The status document is a SIBLING of the directory and is written on every
    # `decide` (certified, provisional or refused), so the package is never
    # mistaken for a signed answer.
    def _champ_row(agg, stored) -> dict:
        return decision_champion_row(agg, stored)

    # The TODO marks a round with no readable conflict report as NOT AUDITED.
    # `decide` must not report ok=true for that same decision: it covers every
    # round the TODO prints, including incomplete rounds and malformed JSON
    # (F125). Non-provisional failures were already folded into `gate_problems`
    # before certification above; this keeps the decision record honest for a
    # provisional answer too (F19). An UNFINISHED run still expects a report for
    # every configured round, so its record follows the TODO's 1..R scope; a
    # pre-registered stop deliberately leaves later rounds unrun, so the DECIDED
    # scope keeps the record in agreement with the certified FINAL answer (R01).
    _record_coverage_failures = (
        judge_conflict_coverage_failures(ctx, R) if partial_run else _coverage_failures)
    for _msg in _record_coverage_failures:
        if not any(_msg in str(_f) for _f in judge_conflict_failures):
            judge_conflict_failures.append(_msg)
    readme_path = write_final_clean_readme(ctx, certification, final, final_clean,
                                           revision_token=win_token,
                                           named_gaps_list=_gaps)
    decision = {
        "generated": utcnow(),
        "pipeline_root": str(ctx.root),
        "version": VERSION,
        # The rule set this decision was produced under: the venue profile (and
        # the journal the prompts named), recorded next to the numbers it
        # produced so a reader never has to guess which limits applied.
        "venue": venue_block(ctx),
        "config": ctx.cfg,
        "integrity": integrity,
        "problems": problems,
        # The cross-judge conflict audit is a required manual check; `ok: false`
        # records that it did not run for at least one round (F026).
        "judge_conflicts": {"ok": not judge_conflict_failures,
                            "failures": list(judge_conflict_failures)},
        "certification": certification,
        "judge_provider": ctx.state.get("judge_provider") or {},
        # The recorded dependency edges of every round's run plan (F49), so a
        # completed root is auditable and replayable against the DAG it ran.
        "run_dag": dict(ctx.state.get("round_run_plans") or {}),
        "stopped_early": _stopped or None,
        # Gates are reported at the TOP level as well as inside the final round's
        # `final` block: an operator reading decision.json should not have to
        # know where a gate put its rows.
        "residual_gate": bool(getattr(args, "residual_gate", DEFAULT_RESIDUAL_GATE)),
        "residuals": residuals,
        "readiness": readiness,
        # The manual-override file is DATA beside raw-data. Recording its
        # directives (and any line the parser refused) makes every suppression
        # auditable after the fact; it never changes the ranking or the pin.
        "paper_refine_guideline": {
            k: v for k, v in load_paper_refine_guideline(ctx).items() if k != "text"},
        "guideline_gate_overrides": list(
            (getattr(ctx, "state", {}) or {}).get("guideline_gate_overrides") or []),
        # The score model must document the ranking THIS decision re-derived:
        # the median-first key has no mutable floor/dedup mode, so this record
        # cannot drift from the decision it describes.
        "score_model": score_model_doc(
            ctx,
            rule=(final["stored"] or {}).get("anti_regression_rule")),
        "rounds": [{"round": rd["round"],
                    "field": rd["agg"]["field"],
                    "field_size": rd["agg"]["field_size"],
                    "scores_per_version": rd["agg"]["scores_per_version"],
                    "stats": rd["agg"]["stats"],
                    "diagnostics": rd["agg"]["diagnostics"],
                    # The issue census (issues per version/tier/severity, from
                    # the judges' own ledger rows). It is the selection's raw
                    # severity-burden input, after median and mean and before
                    # IQR/digest. The same data is in
                    # reports/round<r>_issue_census.csv.
                    "issue_census": rd["agg"].get("issue_census") or {},
                    "selection": rd["sel"],
                    "audit_panels": {
                        k: {kk: vv for kk, vv in v.items()
                            if kk in ("label", "pre_champion", "post_champion",
                                      "final_champion", "report_only", "artifact_prefix")}
                        for k, v in ((rd["sel"].get("audit_panels") or {})
                                     if isinstance(rd["sel"].get("audit_panels"), dict)
                                     else {}).items() if isinstance(v, dict)},
                    "champion_post_repair": {
                        k: v for k, v in ((rd["sel"].get("post_repair") or {})
                                          if isinstance(rd["sel"].get("post_repair"), dict)
                                          else {}).items()
                        if k in ("used", "applied", "audit_mode", "pre_champion",
                                 "post_champion", "final_champion", "judges_per_side",
                                 "reason", "judge_run_ids", "aggregate", "selection")},
                    "champion_pin": rd["pin"],
                    "stored_champion": rd["stored"].get("champion"),
                    # The arm's own bounded-repair outcome. A `failed` entry
                    # means its confirmed repair-plan rows were not applied to
                    # the judged bytes (F014).
                    "revision_repair": revision_repair_record(ctx, rd) or None,
                    # The incumbent margin the human reads: median + sign counts of
                    # the (champion, base) directed scores. REPORTED ONLY -- the
                    # ranking key stays field-wide (a 2*judges pair is one outlier
                    # session away from flipping).
                    "champion_vs_base": {
                        "median": _champ_row(rd["agg"], rd["stored"]).get("vs_base"),
                        "n": len(_champ_row(rd["agg"], rd["stored"]).get("vs_base_vals")
                                 or []),
                        "wins": sum(1 for x in (
                            _champ_row(rd["agg"], rd["stored"]).get("vs_base_vals")
                            or []) if x > 0),
                        "losses": sum(1 for x in (
                            _champ_row(rd["agg"], rd["stored"]).get("vs_base_vals")
                            or []) if x < 0),
                        "reported_only": True,
                    },
                    "captions": {vid: {"gate_ok": s.get("caption_gate_ok"),
                                       "within_suggested_length": s.get("caption_gate_ok"),
                                       "note": s.get("caption_note"),
                                       "advisory": "caption length is reported only and can "
                                                   "never change eligibility or ranking",
                                       "over_limit": [c["caption"] for c in
                                                      (s.get("captions") or {}).get(
                                                          "over_limit", [])]}
                                 for vid, s in rd["agg"]["stats"].items()},
                    "recomputed_matches_stored": rd["mismatch"] is None}
                   for rd in rounds_data],
        "final": {"round": final["round"],
                  "champion": final["stored"].get("champion"),
                  "pin": final["pin"].get("id"),
                  "pin_path": final["stored"].get("pin_path"),
                  "winner_dir": final["stored"].get("winner_dir"),
                  "digest": final["pin"].get("digest"),
                  "caption_gate_ok": cap_ok,
                  "caption_note": cap_note,
                  "caption_warnings": caption_warnings,
                  "length_note": length_note(published_lengths),
                  "lengths": published_lengths,
                  "length_warnings": length_warnings,
                  "format_note": format_note(win_format),
                  "format": win_format,
                  "format_problems": format_problems,
                  "format_gate": bool(getattr(args, "format_gate", False)),
                  "residual_gate": bool(getattr(args, "residual_gate", DEFAULT_RESIDUAL_GATE)),
                  "residuals": residuals,
                  "final_clean_version": final_clean_json,
                  "revision_token": win_token,
                  "revision_repair": revision_repair_record(ctx, final) or None,
                  "revision_verify_warnings": revision_verify_warnings(ctx, final["round"]),
                  "named_gaps": named_gaps(ctx),
                  "final_round_complete": final["round"] == R},
    }
    # SCHEMA-LITE SELF-CHECK (2026-12-13): a record whose own blocks contradict
    # each other is reported by the run that wrote it, not by a reader later.
    _dp = decision_record_problems(decision)
    if _dp:
        print(f"[decide] WARNING: decision.json failed {len(_dp)} internal "
              f"invariant(s):", file=sys.stderr)
        for _p in _dp[:8]:
            print(f"[decide]   - {_p}", file=sys.stderr)
    write_json_atomic(ctx.reports_dir / "decision.json", decision)
    csv_path = write_raw_scores(ctx, rounds_data)
    report = build_decision_report(ctx, rounds_data, integrity, problems, final,
                                   win_lengths=published_lengths, final_clean=final_clean_json,
                                   revision_token=win_token, win_format=win_format,
                                   format_gate=bool(getattr(args, "format_gate", False)),
                                   format_problems=format_problems,
                                   certification=certification)
    write_text_atomic(ctx.reports_dir / "DECISION_REPORT.md", report)
    if _gaps:
        write_text_atomic(
            ctx.reports_dir / "NAMED_GAPS.md",
            "# Named gaps recorded with this decision\n\n"
            "These are explicit operator choices, not silently missing checks.\n\n"
            + "\n".join(f"- {g}" for g in _gaps) + "\n")
        print(f"[decide] WARNING: {len(_gaps)} named gap(s) recorded (reports/NAMED_GAPS.md); "
              f"this decision is not reported clean")
    else:
        # A later decision with no gaps must not leave the PREVIOUS run's
        # NAMED_GAPS.md beside the current decision.json: the human-readable
        # evidence would contradict the verdict.
        (ctx.reports_dir / "NAMED_GAPS.md").unlink(missing_ok=True)
    _verify_warns = revision_verify_warnings(ctx, final["round"])
    if _verify_warns:
        # The author's copy: one line per unresolved verification reason, with
        # the run that found it. Never a gate, never a loopback.
        write_text_atomic(
            ctx.reports_dir / "REVISION_VERIFY_WARNINGS.md",
            "# Post-repair verification warnings (author action)\n\n"
            "The independent verification of a repaired candidate reported the items\n"
            "below. A candidate whose verification has unresolved rows or blocked work\n"
            "is WITHHELD from the judge field; only a clean verification admits the\n"
            "repaired candidate. Fix these by hand in the next revision. No automatic\n"
            "repair is attempted again.\n\n"
            + "\n".join(f"- {w}" for w in _verify_warns) + "\n")
        print(f"[decide] WARNING: {len(_verify_warns)} post-repair verification item(s) "
              f"need AUTHOR action -- see reports/REVISION_VERIFY_WARNINGS.md")
    else:
        # The same stale-evidence rule as NAMED_GAPS.md: an earlier decision's
        # author-action list must not survive beside a decision with none.
        (ctx.reports_dir / "REVISION_VERIFY_WARNINGS.md").unlink(missing_ok=True)

    # Warn about a provisional answer BEFORE anything can be packaged from it.
    if partial_run:
        print(f"[decide] WARNING: only {final['round']} of {R} rounds are complete; the answer "
              f"below is provisional (it is the last completed round's champion).")
    if auto_rounds:
        print(f"[decide] WARNING: round(s) {', '.join(str(r) for r in auto_rounds)} were "
              f"auto-promoted WITHOUT a judge panel (--champion-select); the verdict is "
              f"PROVISIONAL / NOT JUDGED, never a certified panel result.")
    if panel_gaps:
        print("[decide] WARNING: the judge panel is incomplete for "
              + ", ".join(f"round {r} ({', '.join(v)})" for r, v in sorted(panel_gaps.items()))
              + "; those rounds are not certified (reports/round<r>_panel_gaps.json).")

    if args.package_winner:
        pin = final["pin"]
        # Prefer the published winner directory (it is the copy the operator
        # reads); fall back to the pin. Both are verified to be identical.
        wsrc = (contained_under(ctx.root, final["stored"]["winner_dir"])
                if final["stored"].get("winner_dir") else None)
        src = wsrc if (wsrc and wsrc.is_dir()) else (
            contained_under(ctx.root, pinned_docs_dir(ctx, pin)) if pin else None)
        if final["mismatch"]:
            print("[decide] --package-winner skipped: the stored champion failed recomputation.")
        elif any(rd.get("mismatch") for rd in rounds_data):
            # Certification treats ANY round's mismatch as a blocker; the
            # packaging guard must be the same rule, or an earlier round's
            # unverified chain is handed over as `final/` (F104).
            print("[decide] --package-winner REFUSED: an earlier round's stored champion "
                  "failed recomputation (the decision is NOT CERTIFIED). Re-run that round "
                  "before packaging a winner.")
        elif final_regression:
            print("[decide] --package-winner REFUSED: the final champion regressed against "
                  f"the pristine original ({final_regression}). Fix the regression before "
                  "packaging a winner.")
        elif gate_problems:
            print("[decide] --package-winner REFUSED: the enabled decision gates failed:\n  - "
                  + "\n  - ".join(str(p) for p in gate_problems[:8])
                  + ("\n  - ..." if len(gate_problems) > 8 else ""))
        elif not chain_ok:
            print("[decide] --package-winner REFUSED: the content-addressed chain is broken "
                  "(see the PROBLEMS list); packaging it would hand you content that does not "
                  "match what was judged. Restore the pin/winner tree or re-run the round.")
        elif partial_run:
            print(f"[decide] --package-winner REFUSED: only round {final['round']} of {R} is "
                  f"complete, so the last completed round's champion is PROVISIONAL. Finish the "
                  f"remaining round(s) first (the answer above is not the round-{R} champion).")
        elif panel_gaps:
            print("[decide] --package-winner REFUSED: the judge panel is incomplete for "
                  + ", ".join(f"round {r} ({', '.join(v)})" for r, v in sorted(panel_gaps.items()))
                  + "; a shrunk panel must never be packaged as a decision. See "
                  + str(ctx.reports_dir / "round<r>_panel_gaps.json"))
        elif src is None or not src.is_dir():
            print("[decide] --package-winner skipped: neither the winner directory nor the pin "
                  "is present on disk.")
        else:
            if auto_rounds:
                print("[decide] --package-winner: the champion was AUTO-PROMOTED without a judge "
                      "panel; the package is a PROVISIONAL (unjudged) hand-off, not a certified "
                      "panel result.")
            tmp = ctx.root / "final.tmp"
            if tmp.is_symlink() or tmp.exists():
                rmtree_force(tmp)
            # The published copy and `publish_final_clean` use the SAME hygiene
            # rules: tracking auxiliaries and pipeline bookkeeping are not
            # submission content.
            copy_into(src, tmp, root=ctx.root, skip_aux=True, strip_bookkeeping=True)
            dst = ctx.root / "final"
            if dst.exists():
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                prev = unique_path(ctx.root / f"final.prev_{stamp}")
                shutil.move(str(dst), str(prev))
            os.replace(tmp, dst)
            print(f"[decide] final package: {dst}")

    print()
    _verdict = certification_label(certification)
    print(f"[decide] decision: {_verdict}"
          + (f" -- {'; '.join(cert_blockers)}" if cert_blockers else "")
          + (f" ({'; '.join(cert_notes)})" if cert_notes else ""))
    for rd in rounds_data:
        st = rd["agg"]["stats"]
        champ = rd["stored"].get("champion")
        # The console statistic is the representative row (F086); the printed
        # id stays the champion the decision records.
        crow = _champ_row(rd["agg"], rd["stored"])
        med = crow.get("median")
        mean = crow.get("mean")
        print(f"[decide] round {rd['round']}: field={rd['agg']['field_size']} "
              f"scores/version={scores_per_version_label(rd['agg'])} champion={champ} "
              f"median={med if med is not None else '-'} "
              f"mean={f'{mean:.3f}' if mean is not None else '-'} "
              f"winner={rd['stored'].get('winner_dir') or rd['stored'].get('pin_path')}")
    pin = final["pin"] or {}
    # A done round can record neither a winner_dir nor a pin_path; Path / None
    # aborted `decide` after the ranking was already computed (F006).
    _final_ref = final["stored"].get("winner_dir") or final["stored"].get("pin_path")
    _final_path = ctx.root / _final_ref if _final_ref else "(no published winner recorded)"
    print(f"[decide] FINAL (round {final['round']}/{R}): {final['stored'].get('champion')} "
          f"-> {_final_path} "
          f"(digest {str(pin.get('digest'))[:12]})")
    print(f"[decide] report:   {ctx.reports_dir / 'DECISION_REPORT.md'}")
    print(f"[decide] decision: {ctx.reports_dir / 'decision.json'}")
    print(f"[decide] raw data: {csv_path}")
    print(f"[decide] captions (final winner): {cap_note}")
    for w in caption_warnings:
        print(f"[decide] CAPTION NOTE (advisory, nothing is enforced): {w}")
    print(f"[decide] abstract/main-text length (published package): "
          f"{length_note(published_lengths)}")
    for w in length_warnings:
        print(f"[decide] LENGTH NOTE (advisory, nothing is enforced): {w}")
    if final_clean.get("path"):
        _jn, _bn, _tn = _final_clean_file_counts(final_clean)
        print(f"[decide] final clean version: {final_clean['path']} "
              f"({_jn} judged file(s)"
              + (f" + {_bn} bookkeeping file(s) = {_tn} total" if _bn else "")
              + f", {final_clean.get('action')}, "
              f"digest {str(final_clean['digest'])[:12]}"
              + f") -- "
              + ("ready as " if certification["certified"]
                 else "NOT CERTIFIED, inspect before use; ")
              + f"`setup --source {final_clean['path']}`")
    else:
        print(f"[decide] final clean version: NOT (re)built -- {final_clean.get('skipped')}")
    _zip = final_clean.get("zip") or {}
    if _zip.get("ok") and _zip.get("path"):
        print(f"[decide] final clean zip: {_zip['path']} "
              f"({_zip.get('files', '?')} file(s), {_zip.get('bytes', '?')} bytes); "
              f"the directory is kept")
    elif _zip.get("path") and not _zip.get("ok"):
        print(f"[decide] final clean zip: NOT written ({_zip.get('error') or 'unknown error'}); "
              f"the directory is kept")
    _hyg = final_clean.get("hygiene") or {}
    for r in (_hyg.get("internal_artifacts") or [])[:5]:
        if r.get("gap") or r.get("coverage_gap"):
            print(f"[decide] PACKAGE HYGIENE (PKG-1 COVERAGE GAP, NOT a package defect): "
                  f"{r.get('file')} -- {r.get('detail')}")
            continue
        print(f"[decide] PACKAGE HYGIENE (PKG-1, author action required): "
              f"{r.get('file')} line {r.get('line')} -- {r.get('evidence')}")
    for r in (_hyg.get("pdf_artifacts") or [])[:5]:
        _kind = ("coverage gap, NOT a package defect" if (r.get("gap") or r.get("advisory"))
                 else "author action required")
        print(f"[decide] PDF ARTIFACT ({r.get('rule')}, {_kind}): "
              f"{r.get('document')} -- {r.get('detail')}")
    for r in (_hyg.get("contradictions") or [])[:5]:
        print(f"[decide] PACKAGE CONTRADICTION ({r.get('rule')}, author action required): "
              f"{r.get('file')} -- {str(r.get('evidence'))[:180]}")
    _stripped = _hyg.get("stripped_bookkeeping") or []
    if _stripped:
        print(f"[decide] pipeline by-product(s) stripped from the published package: "
              + ", ".join(_stripped[:6]) + (" …" if len(_stripped) > 6 else ""))
    _wo = _hyg.get("removed_word_owner_files") or []
    if _wo:
        print(f"[decide] Word owner (lock) file(s) not published (a Word by-product, not a "
              f"document): " + ", ".join(_wo[:6]) + (" …" if len(_wo) > 6 else ""))
    _junk = _hyg.get("removed_platform_junk") or []
    if _junk:
        print(f"[decide] operating-system by-product(s) not published (a download/desktop "
              f"stub such as `<name>:Zone.Identifier`): " + ", ".join(_junk[:6])
              + (" …" if len(_junk) > 6 else ""))
    _pyc = _hyg.get("removed_bytecode_cache") or []
    if _pyc:
        print(f"[decide] Python bytecode cache(s) (`*.pyc`) not published (a side effect of "
              f"running a helper script, never a deliverable): " + ", ".join(_pyc[:6])
              + (" …" if len(_pyc) > 6 else ""))
    _held = _hyg.get("held_internal_readme_notes") or []
    if _held:
        print(f"[decide] {len(_held)} README file(s) carrying a revision session's own working "
              f"notes were held out of the published package (see "
              f"`reports/{README_NOTE_HOLD_DIRNAME}/`); the sibling readme names them")
    _ref = _hyg.get("removed_dangling_references") or {}
    if _ref.get("removed"):
        print(f"[decide] PKG-2: {_ref['removed']} sentence(s) referring to content this "
              f"submission does not carry were REMOVED from the to-be-submitted "
              f"document(s); the removed text is in "
              f"`corpus.readme.md` and decision.json")
    if _ref.get("removed_links"):
        print(f"[decide] PKG-2: {_ref['removed_links']} attached-template link(s) pointing at "
              f"a path on somebody's own machine were REMOVED from the published package "
              f"(the venue's Word template carries one into every restyled package)")
    _ref_remaining = _ref.get("remaining") or []
    _ref_gaps = [r for r in _ref_remaining if r.get("coverage_gap") or r.get("gap")]
    _ref_dangling = [r for r in _ref_remaining
                     if not (r.get("coverage_gap") or r.get("gap"))]
    for r in _ref_dangling[:5]:
        print(f"[decide] PKG-2 (author action required): {r.get('file')} line "
              f"{r.get('line')} -- `{r.get('reference')}` could not be removed "
              f"mechanically: {str(r.get('detail'))[:160]}")
    for r in _ref_gaps[:5]:
        print(f"[decide] PKG-2 coverage gap: {r.get('file')} could not be scanned -- "
              f"{str(r.get('detail'))[:160]}")
    print(f"[decide] decision status: {readme_path} "
          f"({certification_label(certification)})")
    if win_token and win_token.get("token"):
        _wt_seen = win_token.get("tokens_seen") or []
        _wt_state = revision_token_status_label(win_token)
        print(f"[decide] revision token (final winner): {win_token['token']} over "
              f"{win_token['files']} payload file(s); filename token(s) "
              f"{_wt_seen or '(none)'} -- {_wt_state}")
    if problems:
        print("[decide] PROBLEMS:")
        for p in problems:
            print(f"  - {p}")
    # A gate the operator enabled is a gate: `--format-gate` (HIGH-severity
    # OOXML findings in the final winner) and `--residual-gate` (the pipeline's
    # own unanswered items) both refuse to CERTIFY the decision. Without this
    # the flag only printed "not certified" in the report while exiting 0.
    # ONE source of truth: `certification` was computed above (before the clean
    # copy was published and before decision.json was written), so the file, the
    # report and this exit code can never disagree.
    if certification["exit_code"] == 5:
        print("[decide] exit 5: NOT CERTIFIED -- " + "; ".join(cert_blockers)
              + " (decision.json's `certification` block records the same blockers; "
                "the champion is not signed).")
        sys.exit(5)
    if certification["exit_code"] == 4:
        # The record's own notes carry the true reason (auto-promotion without a
        # panel is one); the old console branch asserted an incomplete round even
        # when all R rounds were complete.
        _reason = "; ".join(certification.get("notes") or [])
        print(f"[decide] exit 4: {_reason or 'the answer is provisional'} and "
              f"--require-complete was given; the answer is PROVISIONAL.")
        sys.exit(4)
