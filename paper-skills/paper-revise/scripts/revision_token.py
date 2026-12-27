#!/usr/bin/env python3
"""The 14-character content-hash version token of a revision package.

    python3 revision_token.py DIR [--json] [--verify TOKEN]

The token is `0x` followed by the FIRST 12 lowercase hexadecimal digits of
SHA-256 over the SORTED content digests of every PAYLOAD file in DIR. Leading
zeros are preserved and an all-digit prefix is a valid token (it is not a
document identity). Payload = every file except:

  * the pipeline's/your own reports: CHANGELOG.md, MANUAL_STEPS.md,
    REVISION_REPORT.md, revision_report.json, DIFF_LEDGER.md, REWRITE_REPORT.md,
    VISUAL_CHECK.md;
  * the difference-tracking auxiliaries: *.tracking-<token>.<ext> and their
    *.logging-<token>.<ext> fallbacks, where <token> names the baseline the copy
    was compared against (`original`, a version id such as a1/wsent1/a3, or a
    published round winner such as winner1);
  * (for the naming evidence only) any name inside a READ-ONLY evidence area --
    raw-data/, human-review-feedback/, llm-review-feedback/: those areas keep
    the ORIGINAL file names, so a token in one of them belongs to the run
    that produced the source corpus, never to this package (keep in step with
    paper_refine_pipeline.revision_token_for_dir, whose `hex_tokens`/`tokens_seen`
    apply the same rule while the token VALUE still hashes every payload file);
  * the process scratch: work/ at any depth.

The walk descends into symlinked DIRECTORIES (see `tree_files`), exactly like
paper_refine_pipeline._iter_tree_files(follow_dir_links=True): a sandbox package
carries its evidence areas as relative symlinks to the root's canonical copy,
so the payload -- and therefore the token -- must be identical whether an
evidence area is a real directory or a link.

File NAMES do not enter the hash, and every exact `-0x[0-9a-f]{12}` token in
file contents is REMOVED (with its separator) before hashing, wherever it
appears except in an external URL. That makes the token STABLE: it does not
change when you apply it (rename "...-a.docx" to "...-<token>.docx",
"..._v2.tex" to "...-<token>.tex", and repoint the references) IN BOTH APPLY
PATHS -- the replaced token AND the token-less append (rename "refs.bib" to
"refs-<token>.bib" and repoint "\bibliography{refs}") -- so it is a package ID
derived from the revision content, not a hash of its own naming pass. Legacy
`-a`/`_v2` markers are normalized only in reference positions.

Applying the token (the naming rule of paper-revise, step R2): for every editable
manuscript document replace a trailing version token ("-a", "_v2", an existing
"-0x<12 hex>") with "-<token>", or append "-<token>" before the extension when
the basename has none. All payload documents of one package carry the SAME token.
Only a trailing `-0x[0-9a-f]{12}` on a filename stem is the token; an old
seven-character hex ending is ordinary filename text. Legacy letter tokens
remain readable by the pipeline, but new revisions do not produce them.

Exit status: 0 (also when --verify matches, and for a package with no payload
files); 1 on a verify mismatch, or when payload files exist but none could be
read or hashed; 2 on a symlinked package root (a link is not package content).
An unreadable or over-budget payload file is SKIPPED and reported in `notes`
(the readable remainder is still hashed, exactly like the pipeline's
`revision_token_for_dir`); an unreadable SUBDIRECTORY is skipped the same way
and named in `notes`, so a chmod-000 directory no longer crashes the tool. A
partial skip does not change the exit status.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

# The pipeline twin (paper_refine_pipeline.MAX_PAYLOAD_BYTES) refuses a payload file
# larger than this: hashing a multi-gigabyte data file whole is unbounded (F10).
MAX_PAYLOAD_BYTES = 64 * 1024 * 1024
# Keep in step with paper_refine_pipeline.MAX_TREE_DEPTH: the pipeline twin records a
# gap and stops at this depth, so an uncapped walk here assigned a real token to
# a package the twin tokenised as '' (F123).
MAX_TREE_DEPTH = 200

REPORTS = {"changelog.md", "manual_steps.md", "manual_todo.csv", "revision_report.md",
           # DATA carrying the pipeline's explicit ignore/tolerate overrides; the
           # pipeline twin does not hash it, so including it made the two tokens
           # disagree for the same package (F87).
           "paper-refine-guideline.md",
           "revision_report.json", "diff_ledger.md", "rewrite_report.md",
           "visual_check.md",
           # The BOUNDED REPAIR's re-validation ledger: pipeline bookkeeping,
           # never manuscript payload (keep in step with
           # paper_refine_pipeline.BOOKKEEPING_FILES).
           "repair_ledger.md", "repair_ledger.json",
           # The author's hand-off checklist (`author_to_complete: readme` in
           # the orchestrator). It is not a manuscript payload document: it is
           # created/updated/deleted as the author disposes items, and including
           # it would change the package token after the stage applied it.
           "readme-author-to-complete.md",
           # The pipeline's own completion signals: a misplaced
           # `_pipeline_done.json`/`scores.json` INSIDE a package must not
           # travel into the content fingerprint either (keep this in step with
           # paper_refine_pipeline.BOOKKEEPING_FILES -- the two implementations must
           # compute the same token for the same package).
           "_pipeline_done.json", "scores.json"}
# The family list has ONE definition shared with the pipeline and the review
# converter: `paper_pipeline_parts/bookkeeping_names.py` in the pipeline root.
# The local copy is a fallback only for a stand-alone skill pack, and the
# parity test pins it to the shared module (F19).
def _bookkeeping_name_re():
    try:
        import importlib.util

        root = Path(__file__).resolve().parents[3]
        shared = root / "paper_pipeline_parts" / "bookkeeping_names.py"
        if shared.is_file():
            spec = importlib.util.spec_from_file_location(
                "paper_bookkeeping_names", str(shared))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod.BOOKKEEPING_NAME_RE
    except Exception:                                              # noqa: BLE001
        pass
    return re.compile(
        r"^(?:replacement_ledger|diff_ledger|revision_report|rewrite_report|manual_steps|"
        r"repair_ledger|visual_check|changelog|change-history|change_history|"
        r"agent_log|worklog|manual_todo|"
        r"paper-refine-guideline|readme-revision-guideline|"
        r"readme-author-provided-instruction|readme-author-completed-revision-guideline|"
        r"readme-directory-structure|readme-directory-strucure|"
        r"readme-author-to-complete|"
        r"author_to_complete)"
        r"(?:[-_.][A-Za-z0-9._\-]+)?\.(?:md|txt|json|csv|xml)"
        r"(?:\.(?:bak|old|orig|save|tmp))?$"
        r"|^(?:code_scans|format_scan|format_fix|pkg2)(?:[-_.][A-Za-z0-9._\-]+)?"
        r"\.(?:md|txt|json)(?:\.(?:bak|old|orig|save|tmp))?$"
        r"|^paper[-_]refine(?:[-_.][A-Za-z0-9._\-]+)?\.(?:json|md)"
        r"(?:\.(?:bak|old|orig|save|tmp))?$"
        r"|^(?:_pipeline_done|scores)\.json(?:\.(?:bak|old|orig|save|tmp))?$", re.I)


BOOKKEEPING_NAME_RE = _bookkeeping_name_re()
# Keep in step with paper_refine_pipeline.TRACKING_AUX_NAME_RE (the two implementations
# MUST derive the same token for the same package): a difference-tracking
# auxiliary is "<name>.tracking-<token>.<ext>" or "<name>.logging-<token>.<ext>",
# where <token> names the baseline (original / a1 / wstruct1 / wsent1 / a3 / winner1 / ...).
# `<ext>` is docx/tex/bib, plus the compiled marked-up PDF of a latexdiff copy.
AUX_NAME_RE = re.compile(r"\.(?:tracking|logging)-(?:original|winner[0-9]+|a[0-9]+r?|i[0-9]+|w(?:struct|sent)[0-9]+)"
                         r"\.(?:docx|tex|bib|pdf)$", re.IGNORECASE)

# Keep in step with paper_refine_pipeline.EVIDENCE_DIRNAMES: the READ-ONLY input areas
# whose file names are never this package's naming evidence.
# `setup` renames a source's pre-rename `raw_data/` in the new root.
EVIDENCE_DIRS = {"raw-data", "human-review-feedback", "llm-review-feedback"}

# "-a" / "_v2" / "_V2" / "-0x<12 hex>" at the very end of a stem (the version
# slot). The legacy single-letter alternative is LOWERCASE only: the legacy
# increments were "-a"/"-b"-style arm letters, while an uppercase trailing
# letter is an IDENTITY label (`Appendix_A.docx`, `Figure_B.pdf`, `sample-A.txt`)
# and must not be renamed to `Appendix_<token>.docx` nor stripped from the
# hashed bytes (F171).
# Only `-0x` + EXACTLY 12 lowercase hex digits is the current token: an
# underscore, an upper-case `X`, an 11/13-digit run or an old seven-character
# hex ending is ordinary filename text (not a compatibility fallback). The
# `[-_]` separator remains only for the legacy arm-letter / vN alternatives;
# the new token is introduced by a HYPHEN alone, exactly like the pipeline's
# paper_refine_pipeline.DOC_TOKEN_RE.
TOKEN_RE = re.compile(r"^(?P<base>.*?)(?:-(?P<tok>0x[0-9a-f]{12})"
                      r"|[-_](?P<legacy>[a-z]|[vV]\d+))$")
TOKEN_VALUE_RE = re.compile(r"^0x[0-9a-f]{12}$")


def content_token_from_digest(digest: str) -> str:
    """The 14-character content token: '0x' + the digest's first 12 hex digits.

    The old a-f window rule is gone: an all-digit prefix is a valid token and
    leading zeros are preserved. Keep this algorithm identical to
    `paper_refine_pipeline._content_token_from_digest` -- the two implementations must
    derive the same token for the same package.
    """
    text = str(digest or "").strip().lower()
    if not text:
        return ""
    return "0x" + text[:12]


# The naming rule applies to editable manuscript DOCUMENTS only. A data table
# may legitimately carry a token-looking row/family id, and analysis code/artwork
# is package content rather than a document; a token-looking run on one of those
# names is not naming evidence and must not make the package inconsistent.
DOCUMENT_EXTS = {".doc", ".docx", ".tex", ".ltx", ".bib", ".md", ".txt",
                 ".xlsx", ".rtf"}


def is_payload(p: Path, root: Path) -> bool:
    rel = p.relative_to(root)
    if any(part == "work" for part in rel.parts[:-1]):
        # `work/` at ANY depth is stage scratch. The top-level-only check let
        # `supp/work/render.png` change this token while the pipeline twin
        # excluded it, so `--verify` reported an edit that never happened.
        return False
    name = p.name.lower().strip()
    if name in REPORTS or BOOKKEEPING_NAME_RE.match(name) or AUX_NAME_RE.search(name):
        return False
    return True


def _enclosing_run_root(root: Path):
    """The nearest ancestor carrying a pipeline root's markers, or None."""
    try:
        cur = Path(root).resolve()
    except (OSError, RuntimeError):
        return None
    for candidate in (cur, *cur.parents):
        if ((candidate / "pipeline_config.json").is_file()
                or (candidate / "state.json").is_file()):
            return candidate
    return None


def tree_files(root: Path, gaps: list = None, owner_root: Path = None) -> list:
    """Every file under `root`, descending into symlinked DIRECTORIES.

    Keep in step with paper_refine_pipeline._iter_tree_files(follow_dir_links=True): a
    sandbox package carries its READ-ONLY evidence areas (raw-data/,
    human-review-feedback/, llm-review-feedback/) as symlinks to the root's canonical copy (see
    ensure_pristine_input), and the payload must see the same files whether the
    area is linked or copied. An ancestor-inode set keeps a link cycle finite.

    `gaps`, when given, receives the package-relative path of every directory
    whose entries could not be listed. The pipeline twin records the same gap;
    letting `iterdir()` raise killed this tool with an opaque PermissionError
    while the twin hashed the readable remainder (F18).
    """
    owner_root = Path(owner_root) if owner_root is not None else _enclosing_run_root(root)
    if not root.is_dir() or root.is_symlink():
        # A package ROOT that is a link is not package content: walking it
        # certified outside files as this package's payload (F11). Nested
        # evidence links below a real root are still followed.
        return []
    out = []

    def dir_key(p: Path):
        try:
            st = os.stat(p)
        except OSError:
            return None
        return (st.st_dev, st.st_ino)

    def followable_evidence_dir(p: Path, top_level: bool) -> bool:
        """A TOP-LEVEL link shaped like the canonical evidence area.

        The pipeline follows only the corpus-level
        `<root>/<raw-data|human-review-feedback|llm-review-feedback>` link
        `ensure_pristine_input` creates; a nested or non-evidence link is not
        package content. Following every directory link here made the two
        tokens disagree on a package with a nested `sub -> /outside` link.

        Without an owning run root there is nothing to prove containment
        against, so only the SAME target-shape proof the pipeline walker uses
        without an owner root is applied: the link must name an evidence area
        and resolve to a directory named `<area>` whose parent is `non-revised`.
        Any other target is REFUSED (F91); a package that really carries the
        canonical relative link in a scratch root therefore hashes like the
        pipeline twin (RT6).
        """
        if not p.is_symlink() or not top_level or not is_evidence_rel(p.name):
            return False
        try:
            target = p.resolve(strict=True)
        except (OSError, RuntimeError):
            return False
        if owner_root is None:
            return (target.is_dir() and target.name == p.name
                    and target.parent.name in ("non-revised", "non_revised"))
        canonical = None
        # A pre-rename root keeps `non_revised/`; the pipeline resolves both
        # pristine names for reads, so the token twin must agree. A missing
        # candidate name is not an error: try the other spelling.
        for dirname in ("non-revised", "non_revised"):
            try:
                candidate = (owner_root / dirname / p.name).resolve(strict=True)
            except (OSError, RuntimeError):
                continue
            if candidate == target:
                canonical = candidate
                break
        if canonical is None:
            return False
        if not target.is_dir() or target != canonical:
            return False
        try:
            return target.is_relative_to(owner_root.resolve())
        except (OSError, RuntimeError):
            return False

    def walk(d: Path, ancestors: frozenset, depth: int = 0) -> None:
        if depth > MAX_TREE_DEPTH:
            if gaps is not None:
                try:
                    gaps.append(d.relative_to(root).as_posix())
                except ValueError:
                    gaps.append(str(d))
            print(f"warning: directory tree under {d} exceeds the "
                  f"{MAX_TREE_DEPTH}-level depth cap; its deeper files are not in the "
                  f"token", file=sys.stderr)
            return
        try:
            entries = sorted(d.iterdir())
        except OSError as e:
            # An unreadable DIRECTORY is the same class as an unreadable file:
            # skip it, keep hashing the readable remainder, and let the caller
            # report the gap instead of dying with a traceback (F18).
            if gaps is not None:
                try:
                    gaps.append(d.relative_to(root).as_posix())
                except ValueError:
                    gaps.append(str(d))
            print(f"warning: cannot read directory {d}: {e}; its files are not in the token",
                  file=sys.stderr)
            return
        for p in entries:
            if p.is_symlink() and p.is_dir():
                if not followable_evidence_dir(p, d == root):
                    continue
                key = dir_key(p)
                if key is None or key in ancestors:
                    continue
                walk(p, ancestors | {key}, depth + 1)
            elif p.is_dir():
                key = dir_key(p)
                if key is None or key in ancestors:
                    continue
                walk(p, ancestors | {key}, depth + 1)
            elif p.is_file() and not p.is_symlink():
                # A FILE symlink is not package content (the pipeline twin's
                # _iter_tree_files refuses it for the same reason): hashing its
                # target made the two tokens disagree.
                out.append(p)

    # Seed the ancestor set with the ROOT's own inode, exactly like
    # paper_refine_pipeline._iter_tree_files(follow_dir_links=True): a link that points
    # back at the tree being walked (`loop -> .`) would otherwise duplicate
    # every file once under the link's path and the two implementations would
    # derive DIFFERENT tokens for the same package.
    root_key = dir_key(root)
    walk(root, frozenset({root_key}) if root_key is not None else frozenset())
    return out


def payload_files(root: Path, gaps: list = None, owner_root: Path = None) -> list:
    if not root.is_dir():
        return []
    return sorted(p for p in tree_files(root, gaps=gaps, owner_root=owner_root)
                  if p.is_file() and is_payload(p, root))


def filename_token(name: str):
    """The version token a payload file name carries, or None."""
    stem = Path(name).stem
    m = TOKEN_RE.match(stem)
    return (m.group("tok") or m.group("legacy")) if m else None


def is_evidence_rel(rel: str) -> bool:
    """True when a package-relative path lives inside a READ-ONLY evidence area.

    Keep in step with paper_refine_pipeline.is_evidence_rel: an area the operator
    renamed to `<area>.disabled` / `.off` is INERT -- it is not evidence and not
    part of the submission, so a version token inside it is not this package's
    naming evidence either. Without the disabled-suffix rule the two
    implementations disagreed about `consistent` for such a package.
    """
    top = str(rel or "").replace("\\", "/").lstrip("/").split("/", 1)[0]
    if top in EVIDENCE_DIRS:
        return True
    for area in EVIDENCE_DIRS:
        if top.startswith(area + ".") \
                and top[len(area) + 1:].strip().lower() in ("disabled", "off"):
            return True
    return False


_NON_SUBMITTED_README_RE = re.compile(r"^readme.*\.(?:md|txt)$", re.IGNORECASE)


def _submission_component_match(rel: str) -> bool:
    """Any path component (directory or file name) starts with `submi`."""
    return any(str(part).lower().startswith("submi")
               for part in Path(str(rel or "")).parts)


def _is_submitted_rel(rel: str) -> bool:
    """Standalone twin of the pipeline's `submission_rel_selected` rule.

    A path is submitted when any component starts with `submi`, it is not
    inside a machine-owned area/code/journal_submission/work directory, and
    its name is not bookkeeping, a tracking auxiliary, a README or a
    non-shippable junk/owner name.
    """
    parts = Path(str(rel or "")).parts
    if not parts or not _submission_component_match(rel):
        return False
    dirs = parts[:-1]
    if dirs:
        top = dirs[0]
        if (top in EVIDENCE_DIRS
                or any(top.startswith(area + ".") and
                       top[len(area) + 1:].strip().lower() in ("disabled", "off")
                       for area in EVIDENCE_DIRS)
                or top in ("code", "journal_submission")
                or any(part == "work" for part in dirs)):
            return False
    name = parts[-1]
    low = name.strip().lower()
    # Match the STRIPPED basename, like the pipeline's
    # `is_non_submitted_readme_name` / `is_bookkeeping_name` (F20): a leading
    # space (" README.md") is still a README, never a submitted file.
    if (BOOKKEEPING_NAME_RE.match(name.strip()) or AUX_NAME_RE.search(name)
            or _NON_SUBMITTED_README_RE.match(name.strip())
            or low.startswith("~$")
            or low.endswith((".pyc", ".pyo", ":zone.identifier", ":zone.identifier:$data"))
            or low in (".ds_store", "thumbs.db", "ehthumbs.db", "desktop.ini")):
        return False
    return True


def _token_doc_in_scope(rel: str, submitted_only: bool) -> bool:
    """Submitted paths plus tracking/logging auxiliaries of their parent docs."""
    if not submitted_only or _is_submitted_rel(rel):
        return True
    name = Path(rel).name
    m = AUX_NAME_RE.search(name)
    if not m:
        return False
    parent = (Path(rel).parent / (name[:m.start()] + Path(name).suffix)).as_posix()
    return _is_submitted_rel(parent)


def content_token_free(data: bytes, tokens) -> bytes:
    """Bytes with version-token markings removed (so the hash is stable).

    The NEW token (`-0x` + exactly 12 lowercase hex digits) is removed
    EVERYWHERE, with its separator: the apply pass can insert it into any text
    file (LaTeX command, custom macro, JSON ledger, build file), and names are
    not hashed, so this makes `normalize(apply(P)) == normalize(P)` independent
    of the reference syntax. A boundary keeps a longer hex run/identifier
    intact, and a remote URL is preserved (external identifier, F77).
    LEGACY `-a`/`_v2` tokens are too generic to strip from prose: they are
    removed only before a file extension or inside a LaTeX reference command's
    brace-group arguments (keep in step with the pipeline twin's
    `_normalize_version_refs`). A seven-character hex ending stays ordinary
    text.
    """
    alts = [re.escape(t.encode()) for t in sorted(set(tokens), key=len, reverse=True)
            if t and not TOKEN_VALUE_RE.fullmatch(t)]
    legacy = (rb"[-_](?:" + b"|".join(alts) + rb")") if alts else None
    # A remote URL is not a version-tokenized package file: its path segment
    # may happen to look like a token, and erasing it changed a distinct
    # external identifier (the pipeline twin stashes URLs the same way).
    _urls = []
    # URLs may carry balanced parentheses (e.g. Wikipedia `Foo_(x)`): an
    # unmatched `)` ends the URL, but a `(`/`)` pair is part of it and must be
    # stashed with any trailing version token so the token pass cannot edit the
    # external identifier (F07).
    _url_start_re = re.compile(rb"[A-Za-z][A-Za-z0-9+.-]*://")
    _chunks = []
    _pos = _i = 0
    while True:
        _m = _url_start_re.search(data, _i)
        if _m is None:
            _chunks.append(data[_pos:])
            break
        _start = _m.start()
        _j = _m.end()
        _depth = 0
        while _j < len(data):
            _ch = data[_j]
            if _ch in b" \t\r\n\f\v\"'<>":
                break
            if _ch == 40:                     # (
                _depth += 1
            elif _ch == 41:                   # )
                if _depth == 0:
                    break
                _depth -= 1
            _j += 1
        if _j == _m.end():
            # A bare scheme with no path is not a URL match (same as the old
            # `+` regex); leave it as ordinary text.
            _i = _m.end()
            continue
        _chunks.append(data[_pos:_start])
        _urls.append(data[_start:_j])
        _chunks.append(b"\x00VIEWURL%d\x00" % (len(_urls) - 1))
        _pos = _i = _j
    data = b"".join(_chunks)
    # The exact `-0x`+12-lowerhex spelling is unambiguous; an underscore,
    # upper-case X, 11/13-digit run or a longer hex run is not a token.
    data = re.sub(rb"-0x[0-9a-f]{12}(?![0-9A-Za-z_])", rb"", data)
    if legacy:
        data = re.sub(legacy + rb"(?=\.[A-Za-z][A-Za-z0-9]{0,9}\b)", rb"", data)
        cmd = re.compile(  # grammar = the pipeline's _TOKEN_REF_CMD_RE
            rb"(\\(?:input|include|subfile|bibliography|bibliographystyle|addbibresource|"
            rb"includegraphics|lstinputlisting|inputminted|externaldocument|subimport|import)\b"
            rb"(?:[^{}\[\]]|\[(?:[^\[\]]|\[[^\[\]]*\])*\])*?)((?:\s*\{[^{}]*\})+)")

        def _args(m):
            inner = re.sub(legacy + rb"(?![0-9A-Za-z_])", rb"", m.group(2))
            return m.group(1) + inner

        data = cmd.sub(_args, data)
    for _i, _url in enumerate(_urls):
        data = data.replace(b"\x00VIEWURL%d\x00" % _i, _url)
    return data


def revision_token(root: Path, owner_root: Path = None) -> dict:
    """{'token','files','tokens_seen','consistent','notes'} for one package."""
    if not root.is_dir():
        raise SystemExit(f"error: not a directory: {root}")
    dir_gaps = []
    files = payload_files(root, gaps=dir_gaps, owner_root=owner_root)
    named = [(p.relative_to(root).as_posix(), filename_token(p.name)) for p in files]
    tokens = [t for _rel, t in named if t]
    digs = []
    skipped = []
    for p in files:
        try:
            if p.stat().st_size > MAX_PAYLOAD_BYTES:
                skipped.append(f"{p.name}: over the {MAX_PAYLOAD_BYTES // (1024 * 1024)} MiB "
                               f"payload budget")
                continue
            data = p.read_bytes()
        except OSError as e:                                  # noqa: BLE001
            # The pipeline twin (revision_token_for_dir) skips an unreadable
            # payload file and hashes the readable remainder; aborting here
            # made the two implementations derive different tokens for the
            # same directory.
            skipped.append(f"{p.name}: {e}")
            continue
        digs.append(hashlib.sha256(content_token_free(data, tokens)).hexdigest())
    if not digs:
        notes = []
        if skipped:
            # The skipped-file diagnostics are the only record of WHY there is
            # no token; dropping them and claiming "no payload file found" hid
            # an over-budget/unreadable package.
            notes.append("unreadable payload file(s) skipped: " + "; ".join(skipped[:3]))
        elif root.is_symlink():
            notes.append("the package root is a symlink; a link is not package content, "
                         "so no payload file was hashed (pass the target directory)")
        else:
            notes.append("no payload file found")
        if dir_gaps:
            notes.append("unreadable director"
                         + ("y" if len(dir_gaps) == 1 else "ies")
                         + " skipped: " + "; ".join(dir_gaps[:3]))
        return {"token": "", "files": len(files), "tokens_seen": [],
                "consistent": False, "notes": notes}
    token = content_token_from_digest(
        hashlib.sha256("\n".join(sorted(digs)).encode("utf-8")).hexdigest())
    # A name inside a READ-ONLY evidence area is NOT this package's naming
    # evidence (its token belongs to the corpus the evidence came from); it
    # still takes part in the content hash above, exactly like the pipeline.
    _submitted_only = any(_is_submitted_rel(rel) for rel, _t in named)
    hex_tokens = sorted({t for rel, t in named
                         if t and TOKEN_VALUE_RE.fullmatch(t) and not is_evidence_rel(rel)})
    doc_hex_tokens = sorted({t for rel, t in named
                             if t and TOKEN_VALUE_RE.fullmatch(t)
                             and not is_evidence_rel(rel)
                             and Path(rel).suffix.lower() in DOCUMENT_EXTS
                             and not any(part in ("code", "figures")
                                         for part in Path(rel).parts[:-1])
                             and _token_doc_in_scope(rel, _submitted_only)})
    consistent = bool(doc_hex_tokens) and all(t == token for t in doc_hex_tokens)
    notes = []
    if skipped:
        notes.append("unreadable payload file(s) skipped: " + "; ".join(skipped[:3]))
    if dir_gaps:
        notes.append("unreadable director"
                     + ("y" if len(dir_gaps) == 1 else "ies")
                     + " skipped: " + "; ".join(dir_gaps[:3]))
    if not hex_tokens:
        notes.append("no 0x+12-hex token in any payload filename (legacy letter tokens, "
                     "or none applied yet)")
    elif not consistent:
        notes.append(f"filename token(s) {hex_tokens} do not match the content-derived token "
                     f"{token}")
    return {"token": token, "files": len(files),
            "tokens_seen": sorted({t for rel, t in named if t and not is_evidence_rel(rel)}),
            "hex_tokens": hex_tokens, "doc_hex_tokens": doc_hex_tokens,
            "consistent": consistent, "notes": notes}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("directory")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--verify", default=None, help="compare against this token; exit 1 on mismatch")
    args = ap.parse_args(argv)
    root = Path(args.directory)
    if root.is_symlink():
        # A user who points the tool at a symlinked revised/ used to get an
        # EMPTY token and exit 0; a link is not package content, so say so.
        print(f"error: refusing a symlinked package root: {root} — a link is not "
              f"package content; pass the target directory explicitly", file=sys.stderr)
        return 2
    info = revision_token(root)
    if args.verify is not None:
        # The empty-token rule outranks the comparison: an empty COMPUTED
        # token (every payload unreadable/over budget) must never equal a
        # supplied token, or `--verify ""` from an unset shell variable
        # certifies a package that was never hashed.
        if not info["token"]:
            # A package with ZERO payload files also has an empty token, so the
            # old `and info.get("files")` guard let `--verify ""` (an unset
            # shell variable) certify it as OK (F19). An empty token is never
            # a valid certification.
            print("error: the content token is empty (no payload file could be read "
                  "or hashed); --verify cannot succeed", file=sys.stderr)
            return 1
        ok = info["token"] == args.verify
        print(f"{'OK' if ok else 'MISMATCH'}: content token {info['token']} vs --verify "
              f"{args.verify}")
        return 0 if ok else 1
    if args.json:
        print(json.dumps(info, indent=2))
    else:
        print(f"version token: {info['token']}")
        print(f"payload files: {info['files']}")
        print(f"tokens in filenames: {info['tokens_seen'] or '(none)'}")
        for note in info["notes"]:
            print(f"note: {note}")
    if not info["token"] and info.get("files"):
        print("error: no payload file could be read or hashed; the token is empty",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
