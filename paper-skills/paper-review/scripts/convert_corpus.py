#!/usr/bin/env python3
"""convert_corpus.py — Phase 1 setup for the paper-review skill.

Recursively inventories SUBMISSION_DIR, converts every text-based editable file
(doc/docx/tex/bib/md/txt/xlsx/csv, plus pdf via pdftotext when available) to
plain text under WORK/corpus/, and writes:
  WORK/inventory.md     — human-readable inventory table
  WORK/inventory.json   — machine-readable inventory
  WORK/corpus/<rel>.txt — converted plain text (structure-aware)
  WORK/evidence/<rel>.txt — converted text of the raw-data EVIDENCE area

The EVIDENCE areas are NOT part of the submission: `raw-data/` carries data
tables, figure/table sources and the analysis
snapshot — and an older corpus may also keep the editors'/reviewers' feedback
there; `human-review-feedback/` (sibling of raw-data/) carries the real
editors'/reviewers' comments from the previous submission (and any previous
response-to-reviewers, as context), plus — when present — its child
`original_submission/` with the manuscript version those reviewers actually
saw (evidence for resolving a concern, never the current submission); and
`llm-review-feedback/` carries a machine-generated review whose false-positive
findings were filtered out, so its remaining findings have the same standing as
human concerns. Their files are inventoried with `area: raw-data` /
`area: human-review-feedback` / `area: llm-review-feedback`, are never marked
editable, and their converted text goes to `WORK/evidence/` — never to
`WORK/corpus/` — so no submission sweep (M1 acronyms, M4 numbers, M9 file roles,
M18/M19 lengths, …) can read a data table, a reviewer's sentence, an editor's
decision letter or an LLM review as if it were the authors' manuscript. The
evidence text stays available to the review for fact-checking, the M30 producer
comparison and the concern reconciliation.

Conversion details that matter downstream:
  * .docx — body paragraphs, plus header/footer and footnote/endnote parts,
    each introduced by a `### HEADER (word/header1.xml)` style marker so
    metadata living outside the body is never invisible to M12/M14.
    Zotero/live field instructions are kept as `[[FIELD: ...]]`; tracked
    changes and residual comments are recorded in the inventory notes.
  * .xlsx — shared strings are resolved to their text (a stream of raw shared
    string indexes would poison M15's column sums) and sheet names are mapped
    through workbook relationships, not by sorted file name.
  * .rtf — converted with a small stdlib stripper (formatting is not
    preserved). The conversion is flagged EDITABLE (the C19 contract: .tsv,
    .rtf and .ltx are converted and marked editable), so an edit to an .rtf
    document must be applied to the .rtf itself through an RTF-aware tool --
    paste the stripped text back over the file and the markup is destroyed.

Why this exists: sweeps must run over a uniform plain-text corpus so that every
enumeration is deterministic and reproducible. Conversion failures are RECORDED,
never skipped silently.

stdlib-only by design (docx/xlsx read via zipfile + XML) so it runs in any
Python 3.8+ environment, including sandboxed Codex sandboxes.

Usage:
  python convert_corpus.py --submission ./non-revised --work ./guided_review/work
"""
import argparse
import errno
import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import zipfile
import zlib
import xml.etree.ElementTree as _ET
from html import unescape as _html_unescape
from pathlib import Path

EDITABLE_EXTS = {".doc", ".docx", ".tex", ".ltx", ".bib", ".md", ".txt", ".xlsx", ".csv",
                 ".tsv", ".rtf"}
BINARY_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".gif", ".svg", ".eps", ".zip",
               ".gz", ".tar", ".xlsx.lock", ".py", ".r", ".ipynb", ".xls", ".pptx", ".docx~"}

# A corpus text name is one filesystem component: NAME_MAX is 255 BYTES, not
# characters. Reserve room for the collision suffix (".__" + 8 hex) and ".txt"
# so even a name that later collides stays within the limit.
NAME_MAX_BYTES = 255
_CORPUS_NAME_RESERVE = len(".__12345678") + len(".txt")


def _bounded_corpus_stem(stem: str, rel: str) -> tuple:
    """Return (stem, truncated) with a generated name that always fits NAME_MAX."""
    # A non-UTF-8 filename reaches here with surrogate escapes; `encode("utf-8")`
    # raised UnicodeEncodeError and aborted the whole conversion (F134).
    encoded = stem.encode("utf-8", "surrogateescape")
    budget = NAME_MAX_BYTES - _CORPUS_NAME_RESERVE
    if len(encoded) <= budget:
        return stem, False
    digest = hashlib.sha256(rel.encode("utf-8", "surrogateescape")).hexdigest()[:8]
    suffix = ".__" + digest
    budget -= len(suffix.encode("utf-8"))
    return encoded[:budget].decode("utf-8", "ignore") + suffix, True

ROLE_PATTERNS = [
    ("title page", re.compile(r"title|titlepage|first_page", re.I)),
    ("abstract", re.compile(r"abstract", re.I)),
    ("main text", re.compile(
        r"(?<![a-z])(?:manuscript|main(?:text)?|article|paper)(?![a-z])"
        r"|(?:^|[_\-. ])ms(?:[_\-. ]|$)", re.I)),
    ("methods", re.compile(r"methods|m&m", re.I)),
    ("references", re.compile(r"\brefs?\b|\breferences?\b|bibliograph|\.bib$", re.I)),
    ("supplementary", re.compile(
        r"(?<![a-z])supp(?:l(?:ement\w*)?|lement\w*)?(?![a-z])"
        r"|extended_?data|appendix", re.I)),
    ("figure", re.compile(r"\bfig|figure|legend", re.I)),
    ("table", re.compile(r"table", re.I)),
    ("reporting summary", re.compile(r"reporting|summary", re.I)),
    ("code", re.compile(r"\.py$|\.r$|\.ipynb$|code|script|(?:^|[_\-. ])src(?:[_\-. ]|$)", re.I)),
    ("data", re.compile(r"\.csv$|\.tsv$|data", re.I)),
]

# The cover-letter ROLE, tested against the name's OWN case (guess_role tests
# the other patterns on the lowercased name, where "plainLetter" and
# "newsletter" are indistinguishable): a word starts at the start, after a
# non-letter, or at a lower->UPPER camelCase boundary, so `cover_letter`,
# `coverLetter` and `plainLetter` are the letter while `discovery`, `coverage`
# and `newsletter` are not.
COVER_LETTER_ROLE_RE = re.compile(
    r"(?:(?<![A-Za-z])|(?<=[a-z])(?=[A-Z]))"
    r"(?:[Cc]over|COVER|(?i:coverletter|plainletter))(?![a-z])"
    r"|(?i:(?<![a-z])letter[_\-. ]+to[_\-. ]+editor(?![a-z]))"
    r"|(?i:(?<![a-z])tocover(?![a-z]))")

# `raw-data/` is the canonical raw-data area (`setup` renames a source's
# pre-rename `raw_data/` in the new root; post-setup there is no other spelling).
RAW_DATA_DIRNAMES = ("raw-data",)
HUMAN_FEEDBACK_DIR = "human-review-feedback"
LLM_FEEDBACK_DIR = "llm-review-feedback"
# The manuscript version the PREVIOUS journal's editors/reviewers actually saw,
# optionally kept inside the feedback area. It is EVIDENCE (an earlier,
# reviewer-visible version), never the current submission.
ORIGINAL_SUBMISSION_DIRNAME = "original_submission"
# An authored response-to-reviewers file at the submission root is NOT
# submission prose (it is a reply about an earlier revision). It gets its own
# non-submission area so it can never enter WORK/corpus/ (F038).
AUTHORED_REPLY_AREA = "authored_reply"
EVIDENCE_DIRNAMES = RAW_DATA_DIRNAMES + (HUMAN_FEEDBACK_DIR, LLM_FEEDBACK_DIR,
                                         AUTHORED_REPLY_AREA)
# `<evidence area>.disabled` / `.off` is INERT: not submission content and not
# readable evidence -- the documented off-switch for `llm-review-feedback/`.
DISABLED_EVIDENCE_SUFFIXES = ("disabled", "off")
EVIDENCE_DIRNAME = "evidence"
FEEDBACK_NAME_RE = re.compile(
    r"(?<![a-z])(?:feedbacks?(?:[-_ ]?(?:form|report|letter|comments?|summary|"
    r"to[-_ ]?authors))*|"
    r"(?:referees?|reviewers?)(?:[-_ ]?(?:comments?|reports?|critiques?|forms?))*|"
    r"(?<![a-z_])editors?(?:[-_ ]?(?:comments?|decisions?|reports?|letters?|"
    r"notices?|emails?|critiques?|forms?))|"
    r"editorial|(?<![a-z_])decision(?:[-_ ]?(?:letter|notice|email)))(?![a-z])",
    re.I)
REPLY_NAME_RE = re.compile(
    r"(?<![a-z_])(?:responses?|repl(?:y|ies)|rebuttal|point[-_ ]?by[-_ ]?point)"
    r"(?![a-z])"
    r"|(?i:(?:author|reviewer|referee|editor)[_-]+(?:responses?|repl(?:y|ies)))")


def guess_role(rel_path: str) -> str:
    raw = os.path.basename(rel_path)
    if COVER_LETTER_ROLE_RE.search(raw):
        return "cover letter"
    base = raw.lower()
    for role, pat in ROLE_PATTERNS:
        if pat.search(base):
            return role
    return "other"


def is_raw_data_rel(rel_path: str) -> bool:
    """True for a submission-relative path inside the raw-data evidence area.

    The check looks at the DIRECTORY parts only: a submission file that happens
    to be *named* raw-data... is still a submission file.
    """
    parts = rel_path.replace("\\", "/").split("/")
    if len(parts) > 2 and parts[0] == EVIDENCE_DIRNAME and parts[1] in RAW_DATA_DIRNAMES:
        return True
    # Only the TOP-LEVEL area is evidence. A nested `supp/raw-data/` is ordinary
    # submission content (setup's nested-content rule); matching any depth
    # dropped it from the review and from the submission (F09).
    return len(parts) > 1 and parts[0] in RAW_DATA_DIRNAMES


def evidence_area_of(rel_path: str) -> str:
    """The canonical EVIDENCE area a path belongs to ("" when none).

    `human-review-feedback/` is the real editors'/reviewers' comments and
    `llm-review-feedback/` the false-positive-filtered LLM review (siblings of
    raw-data/); every area is an input, never submission text.
    """
    parts = rel_path.replace("\\", "/").split("/")
    # A judge view keeps the evidence areas under `evidence/<area>/...`.
    if len(parts) > 2 and parts[0] == EVIDENCE_DIRNAME and parts[1] in EVIDENCE_DIRNAMES:
        top = parts[1]
    else:
        top = parts[0] if len(parts) > 1 else ""
    # Top-level area only, exactly like the pipeline's evidence_area_of: a
    # nested `supp/raw-data/` belongs to the submission (F09).
    if top in RAW_DATA_DIRNAMES:
        return "raw-data"
    if top in (HUMAN_FEEDBACK_DIR, LLM_FEEDBACK_DIR):
        return top
    return ""


def is_disabled_evidence_rel(rel_path: str) -> bool:
    """True when a path lives in an inert `<evidence area>.disabled/` tree."""
    top = str(rel_path or "").replace("\\", "/").lstrip("/").split("/", 1)[0]
    for area in EVIDENCE_DIRNAMES:
        if top.startswith(area + ".") \
                and top[len(area) + 1:].strip().lower() in DISABLED_EVIDENCE_SUFFIXES:
            return True
    return False


def enclosing_pipeline_root(path: str):
    """The nearest ancestor carrying a pipeline root's markers, or None.

    `setup` writes `state.json` and `pipeline_config.json` at the ROOT; a stage
    sandbox (`<root>/runs/<rid>/...`) is inside it. Used only to prove that an
    evidence link resolves to THIS root's canonical store, never to follow an
    arbitrary link.
    """
    cur = os.path.abspath(path)
    while True:
        if (os.path.isfile(os.path.join(cur, "state.json"))
                or os.path.isfile(os.path.join(cur, "pipeline_config.json"))):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


def is_canonical_evidence_link(path: str, root: str = None) -> bool:
    """True when `path` is a top-level link to THIS root's canonical evidence store.

    `ensure_pristine_input` creates a sandbox's evidence areas as RELATIVE
    symlinks to `<root>/non-revised/<area>`, and the skill's documented
    SUBMISSION_DIR (`./non-revised`) is exactly that layout. Skipping every
    directory link made the evidence inventory EMPTY there: M30 could not read
    the raw data and the concern ledger lost the editors'/reviewers' feedback
    (F173).

    A link is followed only when its resolved target IS
    `<root>/non-revised/<area>`, is a directory, and stays inside `root`; every
    other link is still skipped (its target may be outside the package).
    """
    if not root:
        return False
    try:
        if not os.path.islink(path) or not os.path.isdir(path):
            return False
        name = os.path.basename(os.path.normpath(path))
        if name not in EVIDENCE_DIRNAMES:
            return False
        root_real = os.path.realpath(root)
        target = os.path.realpath(path)
        # A root created before the 2026-12-10 rename keeps `non_revised/`;
        # its canonical evidence links must still be followed (the pipeline
        # resolves both pristine names for reads).
        canonicals = [os.path.realpath(os.path.join(root_real, dirname, name))
                      for dirname in ("non-revised", "non_revised")]
    except OSError:
        return False
    if not os.path.isdir(target) or target not in canonicals:
        return False
    return target == root_real or target.startswith(root_real + os.sep)


def is_original_submission_rel(rel_path: str) -> bool:
    """True for a path inside `human-review-feedback/original_submission/`."""
    parts = rel_path.replace("\\", "/").split("/")
    if (len(parts) > 2 and parts[0] == EVIDENCE_DIRNAME
            and parts[1] in EVIDENCE_DIRNAMES):
        parts = parts[1:]
    return (len(parts) >= 3 and parts[0] == HUMAN_FEEDBACK_DIR
            and parts[1] == ORIGINAL_SUBMISSION_DIRNAME)


def is_feedback_rel(rel_path: str) -> bool:
    """True when a raw-data file is editors'/reviewers' feedback.

    Feedback is external prose: it is evidence about the review, never the
    authors' submission text and never a document to sweep, count or edit.
    """
    return bool(FEEDBACK_NAME_RE.search(os.path.basename(rel_path)))


# Pipeline bookkeeping / data files that are never submission prose (F102).
# The family list has ONE definition shared with the pipeline and the revision
# token: `paper_pipeline_parts/bookkeeping_names.py` in the pipeline root. The
# local copy is a fallback only for a stand-alone skill pack, and the parity
# test pins it to the shared module (F19).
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
        r"readme-author-to-complete|author_to_complete)"
        r"(?:[-_.][A-Za-z0-9._\-]+)?\.(?:md|txt|json|csv|xml)"
        r"(?:\.(?:bak|old|orig|save|tmp))?$"
        r"|^(?:code_scans|format_scan|format_fix|pkg2)(?:[-_.][A-Za-z0-9._\-]+)?"
        r"\.(?:md|txt|json)(?:\.(?:bak|old|orig|save|tmp))?$"
        r"|^paper[-_]refine(?:[-_.][A-Za-z0-9._\-]+)?\.(?:json|md)"
        r"(?:\.(?:bak|old|orig|save|tmp))?$"
        r"|^(?:_pipeline_done|scores)\.json(?:\.(?:bak|old|orig|save|tmp))?$", re.I)


BOOKKEEPING_NAME_RE = _bookkeeping_name_re()


def is_bookkeeping_name(name: str) -> bool:
    return bool(BOOKKEEPING_NAME_RE.match(str(name or "").strip()))


# ---------------------------------------------------------------- docx / xlsx

TEXT_RUN_RE = re.compile(
    # Word stores a tab/soft break as its own element; extracting only w:t
    # glued "Dose[tab]50" into "Dose50" and two lines into one word. A
    # non-breaking hyphen and a symbol glyph have no w:t either: `text_of`
    # renders them as "-" and U+FFFD, and dropping them fused
    # `ten<w:noBreakHyphen/>year` into "tenyear".
    #
    # The open tag's attributes are matched quote-aware: XML permits `>` (even
    # `/>`) inside a quoted attribute value, and a plain `[^>]*` ended the tag
    # there, leaking the attribute tail (`b">`) into the corpus text. The
    # pipeline's own reader (`text_of`) is quote-aware and returned the clean
    # paragraph (F08 class).
    r"<w:(instrText|t)(?:\s(?:[^>\"']|\"[^\"]*\"|'[^']*')*)?>(.*?)</w:\1\s*>"
    r"|<w:(br|cr|tab|noBreakHyphen|sym)(?=[\s/>])[^>]*/?>", re.S)

# Tracked deletions are not visible in Word's Final view. A deleted run can be
# encoded with w:delText (not matched by TEXT_RUN_RE anyway) or with w:t
# (F100), so drop the whole deletion span before extracting text.
_DEL_SPAN_RE = re.compile(r"<w:del\b.*?</w:del\s*>", re.S)
_DEL_EMPTY_RE = re.compile(r"<w:del\b[^>]*/>")

# `mc:AlternateContent` carries the same content twice (Choice + Fallback);
# Word renders ONE of them. Splitting the raw XML read both and doubled every
# text-box / DrawingML fallback in the review corpus. The span walk is BALANCED
# and recursive (F35): the old lazy regex stopped at a nested AlternateContent's
# close and left the outer Fallback visible too.
_MC_TAG_RE = re.compile(
    r"<!--(?:[^-]|-(?!->))*-->|<\?(?:[^?]|\?(?!>))*\?>"
    r"|<(/?)([A-Za-z0-9:_.-]+)(?=[\s/>])((?:[^>\"']|\"[^\"]*\"|'[^']*')*)>",
    re.S)


def _element_spans_by_local(xml: str, local_name: str) -> list:
    spans, stack = [], []
    for m in _MC_TAG_RE.finditer(xml):
        closing, name, rest = m.group(1), m.group(2), m.group(3)
        if name is None or name.split(":")[-1] != local_name:
            continue
        self_closing = (closing == "") and (rest or "").rstrip().endswith("/")
        if closing:
            if stack:
                spans.append((stack.pop(), m.end()))
        elif self_closing:
            spans.append((m.start(), m.end()))
        else:
            stack.append(m.start())
    spans.sort()
    return spans


def _direct_child_spans(frag: str, local_name: str) -> list:
    out, stack = [], []
    for m in _MC_TAG_RE.finditer(frag):
        closing, name, rest = m.group(1), m.group(2), m.group(3)
        if name is None:
            continue
        short = name.split(":")[-1]
        self_closing = (closing == "") and (rest or "").rstrip().endswith("/")
        depth = len(stack)
        if closing:
            if stack:
                start, opened_at = stack.pop()
                if opened_at == 1 and short == local_name:
                    out.append((start, m.end()))
            continue
        if depth == 1 and short == local_name:
            if self_closing:
                out.append((m.start(), m.end()))
                continue
            stack.append((m.start(), depth))
            continue
        if not self_closing:
            stack.append((m.start(), depth))
    return out


def _resolve_alternate_content(xml: str) -> str:
    """Replace every AlternateContent with its FIRST direct Choice (else Fallback).

    Recursive so a nested AlternateContent inside the chosen branch resolves to
    its own visible branch; an outer Fallback is never emitted.
    """
    spans = _element_spans_by_local(xml, "AlternateContent")
    if not spans:
        return xml
    top, last_end = [], -1
    for s, e in spans:
        if s >= last_end:
            top.append((s, e))
            last_end = e
    if not top:
        return xml
    out, pos = [], 0
    for s, e in top:
        out.append(xml[pos:s])
        block = xml[s:e]
        choices = _direct_child_spans(block, "Choice")
        branches = choices or _direct_child_spans(block, "Fallback")
        if branches:
            cs, ce = branches[0]
            out.append(_resolve_alternate_content(block[cs:ce]))
        pos = e
    out.append(xml[pos:])
    return "".join(out)


# Untrusted DOCX parts: cap the DECOMPRESSED size before reading and refuse an
# XML DTD/entity outright. The pipeline applies the same 64 MiB budget (see
# paper_refine_pipeline `_docx_xml_part`); without it here, the agents' converter
# expanded a 70 MiB part from a 70 KiB submission while the orchestrator
# refused it, so the two readers disagreed about the corpus.
MAX_DOCX_PART_BYTES = 64 * 1024 * 1024
# The plain-text sources are read whole too, so the same budget applies before
# the read: an untrusted 80 MiB .md (or a binary renamed .txt) used to raise
# MemoryError inside plain_copy and kill conversion before any inventory row
# could record it.
MAX_PLAIN_BYTES = 64 * 1024 * 1024


def _read_regular_bytes(path: str) -> bytes:
    """Read one regular file without following links or blocking on FIFOs.

    Open ONCE with O_NOFOLLOW/O_NONBLOCK, fstat the descriptor and read under
    the conversion budget (F51): plain_copy/rtf_to_text used to check
    os.path.isfile/getsize by NAME and reopen by name, so a swapped FIFO hung
    conversion and a swapped symlink escaped the submission.
    """
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_NONBLOCK", 0))
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError("not a regular file")
        if st.st_size > MAX_PLAIN_BYTES:
            raise OSError("over the %d MiB conversion budget, not read"
                          % (MAX_PLAIN_BYTES // (1024 * 1024)))
        chunks, total = [], 0
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_PLAIN_BYTES:
                raise OSError("over the %d MiB conversion budget, not read"
                              % (MAX_PLAIN_BYTES // (1024 * 1024)))
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def _xml_text_probe(data: bytes) -> str:
    """Decode enough of an XML part to inspect for a DTD, BOM or no BOM.

    A BOM-less UTF-16 part has NUL bytes interleaved with ASCII; decoding it
    as UTF-8 hid `<!DOCTYPE`/`<!ENTITY` from the DTD guard. Pick the byte order
    from the NUL positions (F18).
    """
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "ignore")
    if b"\x00" in data[:400]:
        head = min(len(data), 400)
        odd = sum(1 for i in range(1, head, 2) if data[i] == 0)
        even = sum(1 for i in range(0, head, 2) if data[i] == 0)
        enc = "utf-16-le" if odd >= even else "utf-16-be"
        return data.decode(enc, "ignore")
    return data.decode("utf-8", "ignore")


def _xml_has_dtd(data: bytes) -> bool:
    """True when an XML part carries a DOCTYPE/ENTITY declaration."""
    probe = _xml_text_probe(data).upper()
    return "<!DOCTYPE" in probe or "<!ENTITY" in probe


def _docx_part(z, name: str):
    """Bytes of one DOCX part inside the size/entity budget, or None."""
    try:
        info = z.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_DOCX_PART_BYTES:
        return None
    # `file_size` is attacker-controlled central-directory metadata:
    # `z.read(name)` inflated the WHOLE member before its CRC check, so a
    # forged small size still allocated the real payload. Read at most one
    # byte over the budget and refuse the extra byte.
    try:
        with z.open(info) as fh:
            data = fh.read(MAX_DOCX_PART_BYTES + 1)
    except (zlib.error, EOFError, OSError, RuntimeError,
            NotImplementedError, zipfile.BadZipFile):
        return None
    if len(data) > MAX_DOCX_PART_BYTES:
        return None
    if _xml_has_dtd(data):
        return None
    return data


def _xml_well_formed(raw):
    """None when `raw` parses as one XML document, else the parse error text.

    Accepts the DECODED text as well as bytes: `docx_part_to_lines` works on
    the text `_docx_xml_text` produced, so a part whose stale encoding
    declaration disagrees with its BOM is readable, not malformed (F25).
    """
    try:
        _ET.fromstring(raw)
        return None
    except _ET.ParseError as e:
        return str(e)


def _docx_xml_text(raw: bytes) -> str:
    """Decode a DOCX part using its BOM/declaration, not an assumed UTF-8."""
    if raw[:2] == b"\xff\xfe" or raw[:2] == b"\xfe\xff":
        return raw.decode("utf-16", "replace")
    if b"\x00" in raw[:200] and raw[:4].lower() in (b"<\x00?\x00", b"\x00<\x00?"):
        return raw.decode("utf-16-le" if raw[:1] == b"<" else "utf-16-be", "replace")
    return raw.decode("utf-8", "replace")


_WORD_NS_TEXT = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _load_ooxml_prefix_rules():
    import importlib.util as _importlib_util
    here = Path(__file__).resolve()
    cands = [
        here.with_name("ooxml_prefix.py"),
        here.parents[2] / "paper_docx_format_parts" / "ooxml_prefix.py",
        here.parents[3] / "paper_docx_format_parts" / "ooxml_prefix.py",
        Path.cwd() / "paper_docx_format_parts" / "ooxml_prefix.py",
    ]
    for cand in cands:
        if cand.is_file():
            spec = _importlib_util.spec_from_file_location(
                "_ooxml_prefix_rules", cand)
            mod = _importlib_util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    return None


_OOXML_PREFIX_RULES = _load_ooxml_prefix_rules()


_FALLBACK_TAG_RE = re.compile(
    r"<!--(?:[^-]|-(?!->))*-->|<\?(?:[^?]|\?(?!>))*\?>|"
    r"<!\[CDATA\[.*?\]\]>|<!DOCTYPE(?:[^>\[]|\[[^\]]*\])*>|"
    r"<(/?)([A-Za-z_][\w.\-]*(?::[A-Za-z_][\w.\-]*)?)"
    r"((?:[^>\"']|\"[^\"]*\"|'[^']*')*)>", re.S)
_FALLBACK_MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_FALLBACK_MC_QNAME_ATTRS = frozenset((
    "Ignorable", "MustUnderstand", "ProcessContent",
    "PreserveElements", "PreserveAttributes", "Requires"))


def _fallback_iter_attrs(attrs: str):
    """Yield (name, value) pairs across legal XML attribute whitespace."""
    i, n = 0, len(attrs or "")
    while i < n:
        while i < n and attrs[i].isspace():
            i += 1
        if i >= n or attrs[i] == "/":
            break
        start = i
        while i < n and attrs[i] not in " \t\r\n=/>":
            i += 1
        name = attrs[start:i]
        if not name:
            i += 1
            continue
        while i < n and attrs[i].isspace():
            i += 1
        value = None
        if i < n and attrs[i] == "=":
            i += 1
            while i < n and attrs[i].isspace():
                i += 1
            if i < n and attrs[i] in "\"'":
                quote = attrs[i]
                i += 1
                vstart = i
                while i < n and attrs[i] != quote:
                    i += 1
                value = attrs[vstart:i]
                if i < n:
                    i += 1
            else:
                vstart = i
                while i < n and attrs[i] not in " \t\r\n/":
                    i += 1
                value = attrs[vstart:i]
        yield name, value


def _fallback_ns_bindings(xml: str) -> dict:
    bindings = {}
    for m in _FALLBACK_TAG_RE.finditer(xml):
        if m.group(2) is None:
            continue
        for name, value in _fallback_iter_attrs(m.group(3)):
            if name == "xmlns":
                prefix = ""
            elif name.startswith("xmlns:"):
                prefix = name[len("xmlns:"):]
            else:
                continue
            bindings.setdefault(prefix, value or "")
    return bindings


def _fallback_canonical_name(name: str, renames: dict) -> str:
    if ":" in name:
        prefix, local = name.split(":", 1)
        return f"{renames.get(prefix, prefix)}:{local}"
    target = renames.get("")
    return f"{target}:{name}" if target else name


def _fallback_rename_qname_list(value: str, renames: dict) -> str:
    out = []
    for token in str(value or "").split():
        if ":" in token:
            prefix, local = token.split(":", 1)
            out.append(f"{renames.get(prefix, prefix)}:{local}")
        else:
            out.append(renames.get(token, token))
    return " ".join(out)


def _fallback_root_ns_declarations(xml: str) -> dict:
    for m in _FALLBACK_TAG_RE.finditer(xml or ""):
        if m.group(2) is None or m.group(1):
            continue
        decls = {}
        for name, value in _fallback_iter_attrs(m.group(3)):
            if name == "xmlns":
                decls[""] = value or ""
            elif name.startswith("xmlns:"):
                decls[name[len("xmlns:"):]] = value or ""
        return decls
    return {}


def _fallback_word_prefix_xml(xml: str, *, qualify_word_attrs: bool = False) -> str:
    """Spell the WordprocessingML/markup-compatibility namespaces as `w:`/`mc:`.

    Only prefix bindings to those two namespaces are touched; text nodes and
    attribute values are preserved byte-for-byte except value quote escaping
    required by the re-emitted attribute.  When `qualify_word_attrs` is true,
    unqualified `author`/`initials`/`date` ATTRIBUTES on Word elements are
    rewritten to `w:` attributes (inside start tags only, never prose).
    Namespace declarations are resolved per element scope, so a nested
    rebinding of a prefix is never rewritten under the outer binding.
    """
    if not xml or "xmlns" not in xml:
        return xml
    targets = (("w", _WORD_NS_TEXT), ("mc", _FALLBACK_MC_NS))

    def _resolve_uri(name, scope, is_attr=False):
        if ":" in name:
            prefix = name.split(":", 1)[0]
            return scope.get(prefix)
        if is_attr:
            return None
        return scope.get("")

    def _usable(scope):
        out = {}
        for target, uri in targets:
            bound = scope.get(target)
            out[target] = bound is None or bound == uri
        return out

    def _canonical_attr_name(name, scope, usable):
        if ":" in name:
            prefix, local = name.split(":", 1)
            uri = scope.get(prefix)
            if uri == _WORD_NS_TEXT and usable["w"]:
                return "w:" + local
            if uri == _FALLBACK_MC_NS and usable["mc"]:
                return "mc:" + local
            return name
        return name

    def _canonical_value_token(token, scope, usable):
        if ":" in token:
            prefix, local = token.split(":", 1)
            uri = scope.get(prefix)
            if uri == _WORD_NS_TEXT and usable["w"]:
                return "w:" + local
            if uri == _FALLBACK_MC_NS and usable["mc"]:
                return "mc:" + local
            return token
        uri = scope.get(token)
        if uri == _WORD_NS_TEXT and usable["w"]:
            return "w"
        if uri == _FALLBACK_MC_NS and usable["mc"]:
            return "mc"
        return token

    def _prefixes_in_name(name):
        return {name.split(":", 1)[0]} if ":" in name else set()

    # Tokenize into a small tree so namespace binding scopes and subtree
    # residual-prefix usage can be computed before any declaration is dropped.
    tokens = []
    pos = 0
    for m in _FALLBACK_TAG_RE.finditer(xml):
        if m.start() > pos:
            tokens.append(("raw", xml[pos:m.start()], None, None, None))
        if m.group(2) is None:
            tokens.append(("raw", m.group(0), None, None, None))
        else:
            closing = bool(m.group(1))
            attrs = m.group(3)
            self_closing = (not closing) and attrs.rstrip().endswith("/")
            tokens.append(("tag", closing, m.group(2), attrs, self_closing))
        pos = m.end()
    if pos < len(xml):
        tokens.append(("raw", xml[pos:], None, None, None))

    root = {"kind": "root", "children": []}
    stack = [root]
    for kind, a, b, c, d in tokens:
        if kind == "raw":
            stack[-1]["children"].append(
                {"kind": "raw", "text": a if b is None else a})
            # tuple layout for raw is (kind, text, ...)
            stack[-1]["children"][-1] = {"kind": "raw", "text": a}
            continue
        closing, name, attrs, self_closing = a, b, c, d
        if closing:
            if stack[-1].get("kind") == "elem" and stack[-1]["name"] == name:
                stack.pop()
            else:
                stack[-1]["children"].append(
                    {"kind": "raw", "text": f"</{name}>"})
            continue
        node = {"kind": "elem", "name": name, "attrs": attrs,
                "self_closing": self_closing, "children": []}
        stack[-1]["children"].append(node)
        if not self_closing:
            stack.append(node)

    def _parse_decls(attrs, scope):
        trimmed = (attrs or "").strip()
        if trimmed.endswith("/"):
            trimmed = trimmed[:-1]
        decls = []
        for name, value in _fallback_iter_attrs(trimmed):
            if name == "xmlns":
                prefix = ""
            elif name.startswith("xmlns:"):
                prefix = name[len("xmlns:"):]
            else:
                continue
            decls.append((prefix, value or ""))
        return decls

    def prepare(node, parent_scope):
        if node["kind"] == "raw":
            return
        if node["kind"] == "root":
            used, needs = set(), set()
            for child in node["children"]:
                prepare(child, parent_scope)
                if child["kind"] == "elem":
                    used.update(child.get("subtree_used", set()))
                    needs.update(child.get("subtree_needs", set()))
            node["subtree_used"] = used
            node["subtree_needs"] = needs
            return
        decls = _parse_decls(node["attrs"], parent_scope)
        scope = dict(parent_scope)
        for prefix, value in decls:
            if prefix == "" and value == "":
                scope.pop("", None)
            else:
                scope[prefix] = value
        node["scope"] = scope
        usable = _usable(scope)
        node["usable"] = usable
        # element name
        orig_name = node["name"]
        new_name = orig_name
        if ":" in orig_name:
            prefix, local = orig_name.split(":", 1)
            uri = scope.get(prefix)
            if uri == _WORD_NS_TEXT and usable["w"]:
                new_name = "w:" + local
            elif uri == _FALLBACK_MC_NS and usable["mc"]:
                new_name = "mc:" + local
        else:
            uri = scope.get("")
            if uri == _WORD_NS_TEXT and usable["w"]:
                new_name = "w:" + orig_name
            elif uri == _FALLBACK_MC_NS and usable["mc"]:
                new_name = "mc:" + orig_name
        node["new_name"] = new_name
        elem_uri = _resolve_uri(orig_name, scope, is_attr=False)
        own_used = set(_prefixes_in_name(new_name))
        own_needs = set()
        if ":" in new_name:
            new_pref = new_name.split(":", 1)[0]
            for target, uri in targets:
                if new_pref == target and usable[target]:
                    own_needs.add(target)
        trimmed = (node["attrs"] or "").strip()
        if trimmed.endswith("/"):
            trimmed = trimmed[:-1]
        items = []
        for name, value in _fallback_iter_attrs(trimmed):
            if name == "xmlns" or name.startswith("xmlns:"):
                items.append({"decl": True, "name": name, "value": value})
                continue
            newname = _canonical_attr_name(name, scope, usable)
            newvalue = value
            if (qualify_word_attrs and ":" not in name
                    and name in ("author", "initials", "date")
                    and elem_uri == _WORD_NS_TEXT and usable["w"]):
                newname = "w:" + name
            if (newname.startswith("mc:")
                    and newname.split(":", 1)[1] in _FALLBACK_MC_QNAME_ATTRS
                    and value is not None):
                toks = [_canonical_value_token(tok, scope, usable)
                        for tok in str(value).split()]
                newvalue = " ".join(toks)
            if newname != name:
                own_needs.update(
                    (p for p in [newname.split(":", 1)[0]]
                     if p in ("w", "mc")))
            own_used.update(_prefixes_in_name(newname))
            if newname.startswith("mc:") and newvalue is not None:
                for tok in str(newvalue).split():
                    if ":" in tok:
                        own_used.add(tok.split(":", 1)[0])
                    elif tok in ("w", "mc"):
                        own_used.add(tok)
            if newname.startswith("mc:") and newvalue is not None:
                for tok in str(newvalue).split():
                    tok_prefix = tok.split(":", 1)[0]
                    if tok_prefix in ("w", "mc"):
                        own_needs.add(tok_prefix)
            items.append({"decl": False, "name": name, "newname": newname,
                          "value": value, "newvalue": newvalue})
        node["items"] = items
        node["own_used"] = own_used
        node["own_needs"] = own_needs
        used = set(own_used)
        needs = set(own_needs)
        for child in node["children"]:
            prepare(child, scope)
            if child["kind"] == "elem":
                used.update(child.get("subtree_used", set()))
                needs.update(child.get("subtree_needs", set()))
        node["subtree_used"] = used
        node["subtree_needs"] = needs

    prepare(root, {})
    changed = False

    def _attr_value(value):
        return str(value).replace('"', "&quot;")

    def emit(node, parent_scope, parent_out_scope):
        nonlocal changed
        if node["kind"] == "root":
            return "".join(emit(c, parent_scope, parent_out_scope)
                           for c in node["children"])
        if node["kind"] == "raw":
            return node["text"]
        scope = node["scope"]
        usable = node["usable"]
        out_items = []
        emitted_decls = []
        renamed_targets = set()
        for item in node["items"]:
            if item["decl"]:
                name = item["name"]
                value = item["value"]
                if name == "xmlns":
                    prefix = ""
                else:
                    prefix = name[len("xmlns:"):]
                uri_val = value or ""
                target = None
                for t, uri in targets:
                    if uri_val == uri:
                        target = (t, uri)
                        break
                keep = True
                if target is not None and prefix not in ("", target[0]):
                    t, uri = target
                    if usable.get(t) and prefix not in node["subtree_used"]:
                        # Alias no longer needed by any rewritten QName.
                        already = (scope.get(t) == uri) or (t in renamed_targets)
                        if already:
                            keep = False
                            changed = True
                        else:
                            name = "xmlns:" + t
                            renamed_targets.add(t)
                            changed = True
                    else:
                        keep = True
                if keep:
                    out_items.append((name, _attr_value(uri_val)))
                    decl_prefix = "" if name == "xmlns" else name[len("xmlns:"):]
                    emitted_decls.append((decl_prefix, uri_val))
            else:
                out_items.append((item["newname"],
                                  None if item["value"] is None
                                  else _attr_value(item["newvalue"])))
                if item["newname"] != item["name"] or item["newvalue"] != item["value"]:
                    changed = True
        out_scope = dict(parent_out_scope)
        for prefix, value in emitted_decls:
            if prefix == "" and value == "":
                out_scope.pop("", None)
            else:
                out_scope[prefix] = value
        for target, uri in targets:
            if target in node["own_needs"] and out_scope.get(target) != uri:
                if out_scope.get(target) not in (None, uri):
                    continue
                out_items.append(("xmlns:" + target, _attr_value(uri)))
                emitted_decls.append((target, uri))
                out_scope[target] = uri
                changed = True
        if node["new_name"] != node["name"]:
            changed = True
        attrs_text = " ".join(
            name if value is None else f'{name}="{value}"'
            for name, value in out_items)
        if attrs_text:
            attrs_text = " " + attrs_text
        if node["self_closing"]:
            opening = f"<{node['new_name']}{attrs_text} />"
            return opening
        inner = "".join(emit(c, scope, out_scope) for c in node["children"])
        return f"<{node['new_name']}{attrs_text}>{inner}</{node['new_name']}>"

    out = emit(root, {}, {})
    if not changed:
        return xml
    return out


def _word_prefix_xml(xml: str) -> str:
    """Canonicalize Word namespace prefixes with the ONE shared implementation.

    Namespace prefixes are arbitrary in legal OOXML: `a:document/a:p/a:t` and
    `<document xmlns="...WordprocessingML...">` are valid WordprocessingML.  The
    shared token-aware canonicalizer rewrites only element/attribute QNames,
    so literal prose like "see a: test" is preserved (F12/F47).  A standalone
    copied script without the shared module uses the equivalent token-aware
    fallback below rather than failing at import time.
    """
    rules = _OOXML_PREFIX_RULES
    if rules is not None:
        return rules.canonicalize_ooxml_prefixes(xml)
    return _fallback_word_prefix_xml(xml)


_VANISH_OFF = frozenset(("false", "0", "off", "no"))


def _run_is_hidden(run: str) -> bool:
    """True when the run carries an ON `w:vanish` or `w:specVanish`.

    Both are OOXML on/off properties: `w:val="false"`/`"0"`/`"off"`/`"no"`
    leaves the run VISIBLE. Treating the bare element as "hidden" dropped
    visible prose from the corpus (R05); ignoring specVanish kept hidden text.
    """
    for m in re.finditer(r"<w:(?:vanish|specVanish)\b([^>]*?)/?>", run):
        val = re.search(r"\b(?:[\w.-]+:)?val\s*=\s*(?:\"([^\"]*)\"|'([^']*)')",
                        m.group(1))
        if val is None:
            return True                        # val absent = ON
        value = (val.group(1) if val.group(1) is not None else val.group(2))
        if value.strip().lower() not in _VANISH_OFF:
            return True
    return False


_TABLE_ELEMENT_TAG_RE = re.compile(
    r"<(?P<close>/?)(?P<name>w:(?:tr|tc))\b"
    r"(?P<attrs>(?:[^>\"']|\"[^\"]*\"|'[^']*')*)>", re.S)
_TABLE_BLOCK_START_RE = re.compile(r"<w:(?:tc|tbl|p)(?=[\s/>])")


def _balanced_table_element_spans(xml: str, tag: str) -> list:
    """(start, end) of every BALANCED `w:<tag>` element in `xml`.

    A lazy `.*?` match stops at the first `</w:tr>`/`</w:tc>`, which is a
    nested table's close tag when a table sits inside a cell: a deleted outer
    row then leaked its later text (or swallowed a nested row's visible text).
    Balance nested copies of the same element instead, exactly like the
    formatter's `_element_spans_by_name`.
    """
    spans, stack = [], []
    for m in _TABLE_ELEMENT_TAG_RE.finditer(xml):
        if m.group("name") != f"w:{tag}":
            continue
        closing = m.group("close")
        self_closing = (closing == "") and (m.group("attrs") or "").rstrip().endswith("/")
        if closing:
            if stack:
                spans.append((stack.pop(), m.end()))
        elif self_closing:
            spans.append((m.start(), m.end()))
        else:
            stack.append(m.start())
    spans.sort()
    return spans


def _own_table_props(block: str, tag: str) -> str:
    """The row/cell's OWN property fragment, never a nested table's.

    `w:trPr`/`w:tcPr` is the row/cell's first block-level child. A nested
    table's `w:trPr` appears later, inside a cell, so only the prefix before
    the first `w:tc` (for a row) or block content (for a cell) is searched.
    """
    head = _TABLE_ELEMENT_TAG_RE.match(block)
    rest = block[head.end():] if head else block
    return _TABLE_BLOCK_START_RE.split(rest, maxsplit=1)[0]


def _drop_deleted_table_parts(xml: str) -> str:
    """Remove table rows/cells Word's Final view hides.

    A `w:tr` marks its own deletion in `w:trPr/w:del`, and a `w:tc` in
    `w:tcPr/w:cellDel`; neither is a run-level deletion, so `_DEL_SPAN_RE`
    never saw them. Keeping them wrote withdrawn table text into the review
    corpus as current prose. The span walk balances nested tables, so a
    deleted outer row hides its whole subtree while a visible outer row keeps
    the text around a deleted nested row.
    """
    for tag, prop, mark in (("tr", "trPr", "del"),
                            ("tc", "tcPr", "cellDel")):
        if f"<w:{mark}" not in xml:
            continue
        prop_re = re.compile(rf"<w:{prop}\b[^>]*>.*?</w:{prop}\s*>", re.S)
        mark_re = re.compile(rf"<w:{mark}(?=[\s/>])")
        drop = []
        for start, end in _balanced_table_element_spans(xml, tag):
            props = prop_re.search(_own_table_props(xml[start:end], tag))
            if props and mark_re.search(props.group(0)):
                drop.append((start, end))
        drop.sort()
        outer = []
        for start, end in drop:
            if outer and start < outer[-1][1]:
                # Nested inside an already-dropped element: one splice covers it.
                continue
            outer.append((start, end))
        for start, end in reversed(outer):
            xml = xml[:start] + xml[end:]
    return xml


def docx_part_to_lines(xml: str):
    """Paragraph lines + notes for one WordprocessingML part."""
    notes, out_lines = [], []
    xml = _word_prefix_xml(xml)
    # XML comments are markup, not document text: a commented-out paragraph
    # used to be extracted as a visible claim (F30).
    xml = re.sub(r"<!--.*?-->", "", xml, flags=re.S)
    # Moved-FROM content is the pre-move position (deleted); only moveTo is the
    # current text. Extracting both duplicated passages (F26).
    xml = re.sub(r"<w:moveFrom\b.*?</w:moveFrom\s*>", "", xml, flags=re.S)
    xml = re.sub(r"<w:moveFrom\b[^>]*/>", "", xml)
    # Deleted table rows/cells are hidden by their own property, not by a run
    # `w:del`; drop them before the paragraph split so their text never enters
    # the review/rewrite corpus.
    xml = _drop_deleted_table_parts(xml)
    # Hidden runs (`w:vanish`) are not visible prose. Dropping them (with a
    # note) keeps a hidden draft value from entering the manuscript corpus as
    # an ordinary claim (F27). Only a property that is ON hides the run.
    _visible = xml
    for _run in re.findall(r"<w:r\b[^>]*>.*?</w:r\s*>", xml, flags=re.S):
        if _run_is_hidden(_run):
            _visible = _visible.replace(_run, "", 1)
    if _visible != xml:
        notes.append("hidden text omitted (w:vanish)")
        xml = _visible
    for para in re.split(r"</w:p\s*>", _resolve_alternate_content(xml)):
        if "<w:ins " in para:
            notes.append("tracked-insertion present in a paragraph")
        if re.search(r"<w:del\b", para):
            notes.append("tracked-deletion present in a paragraph")
            # Tracked deletions are non-content even when a producer encodes
            # them with w:t instead of w:delText (the formatter's own
            # _tracked_delete_spans treats both shapes as invisible).
            para = _DEL_SPAN_RE.sub("", para)
            para = _DEL_EMPTY_RE.sub("", para)
        texts = []
        for m in TEXT_RUN_RE.finditer(para):
            if m.group(3):
                # The pipeline's own `text_of` renders br/cr as a newline, a tab
                # as a separator, a non-breaking hyphen as "-" and a symbol as
                # one placeholder; the converter must agree or the sweeps read
                # words the author never wrote.
                tok = m.group(3)
                texts.append("\n" if tok in ("br", "cr")
                             else "-" if tok == "noBreakHyphen"
                             else "\ufffd" if tok == "sym" else " ")
                continue
            content = _html_unescape(m.group(2))
            # Test the TAG NAME, never a substring of the whole match: a visible
            # w:t whose sentence merely mentions "instrText" became a fake
            # [[FIELD: ...]] marker that polluted every downstream sweep.
            if m.group(1) == "instrText":
                texts.append("[[FIELD: %s]]" % content.strip())
                notes.append("live field instruction present (possible Zotero citation)")
            else:
                texts.append(content)
        line = "".join(texts).strip()
        if line:
            out_lines.append(line)
    return out_lines, notes


def docx_to_text(path: str) -> tuple:
    """Return (text, notes) — body plus headers/footers/footnotes/endnotes."""
    notes = []
    out_lines = []
    try:
        z = zipfile.ZipFile(path)
    except Exception as e:
        return "", ["docx-unreadable: %s" % e]
    with z:
        raw = _docx_part(z, "word/document.xml")
        if raw is None:
            return "", ["docx-unreadable: word/document.xml is over the size/"
                        "entity budget and was refused"]
        body = _docx_xml_text(raw)
        malformed = _xml_well_formed(body)
        if malformed:
            notes.append("docx-part-unreadable: word/document.xml is not well-formed "
                         "XML (%s); its text was not extracted" % malformed)
        else:
            lines, part_notes = docx_part_to_lines(body)
            out_lines.extend(lines)
            notes.extend(part_notes)
        names = z.namelist()
        extra_parts = []
        for pattern, kind in ((r"word/header\d*\.xml$", "HEADER"),
                              (r"word/footer\d*\.xml$", "FOOTER"),
                              (r"word/footnotes\.xml$", "FOOTNOTES"),
                              (r"word/endnotes\.xml$", "ENDNOTES")):
            extra_parts.extend((n, kind) for n in sorted(names) if re.match(pattern, n))
        for name, kind in extra_parts:
            raw = _docx_part(z, name)
            if raw is None:
                notes.append("%s part refused: over the size/entity budget: %s"
                             % (kind.lower(), name))
                continue
            xml = _docx_xml_text(raw)
            malformed = _xml_well_formed(xml)
            if malformed:
                notes.append("docx-part-unreadable: %s is not well-formed XML (%s); "
                             "its text was not extracted" % (name, malformed))
                continue
            part_lines, part_notes = docx_part_to_lines(xml)
            if part_lines:
                # lowercase marker: an all-caps marker would itself be inventoried as an acronym.
                # The `corpus-marker:` prefix is deliberately NOT a plain markdown heading:
                # the extractors skip these synthetic parts, and a real manuscript H3
                # (a methods subsection) must stay in the corpus (F47).
                out_lines.append("### corpus-marker: %s (%s)" % (kind.lower(), name))
                out_lines.extend(part_lines)
                notes.append("%s text included: %s" % (kind.lower(), name))
            notes.extend(part_notes)
        try:
            if any(n.startswith("word/comments") for n in names):
                notes.append("word/comments*.xml present — residual comments in docx")
            if "docProps/core.xml" in names:
                raw_core = _docx_part(z, "docProps/core.xml")
                if raw_core is None:
                    notes.append("docProps/core.xml refused: over the size/entity budget")
                else:
                    core = _docx_xml_text(raw_core)
                    for tag in ("lastModifiedBy", "creator"):
                        m = re.search(r"<[^>]*%s[^>]*>(.*?)</[^>]*%s" % (tag, tag),
                                      core, re.S)
                        if m and m.group(1).strip():
                            notes.append("docx property %s = %r (metadata/PII check)"
                                         % (tag, m.group(1)[:60]))
        except Exception:
            pass
    return "\n".join(out_lines), notes


# SpreadsheetML parts may bind the namespace to ANY prefix (or none) and XML
# allows single- or double-quoted attribute values.  Both forms are valid
# OOXML, so every tag/attribute pattern below is prefix- and quote-aware
# (F19/F50).
_XLSX_PFX = r"(?:[A-Za-z_][\w.-]*:)?"
CELL_RE = re.compile(
    rf"<(?P<pfx>{_XLSX_PFX})c(?P<attrs>\s[^>]*)?"
    rf"(?:(?:/>)|>(?P<body>.*?)</(?P=pfx)c>)", re.S)
ROW_RE = re.compile(
    rf"<(?P<pfx>{_XLSX_PFX})row\b(?P<attrs>[^>]*)>"
    rf"(?P<body>.*?)</(?P=pfx)row>", re.S)
SHEET_TAG_RE = re.compile(rf"<{_XLSX_PFX}sheet\b[^>]*/?>")
_XLSX_SI_RE = re.compile(
    rf"<(?P<pfx>{_XLSX_PFX})si\b[^>]*>(.*?)</(?P=pfx)si>", re.S)
_XLSX_PHONETIC_RE = re.compile(
    rf"<(?P<pfx>{_XLSX_PFX})rPh\b[^>]*>(.*?)</(?P=pfx)rPh>", re.S)
_XLSX_T_RE = re.compile(
    rf"<(?P<pfx>{_XLSX_PFX})t\b(?:\s[^>]*)?>(.*?)</(?P=pfx)t>", re.S)
_XLSX_V_RE = re.compile(
    rf"<(?P<pfx>{_XLSX_PFX})v\b(?:\s[^>]*)?>(.*?)</(?P=pfx)v>", re.S)
_XLSX_F_RE = re.compile(
    rf"<(?P<pfx>{_XLSX_PFX})f\b(?:\s[^>]*)?>(.*?)</(?P=pfx)f>", re.S)
_XLSX_IS_RE = re.compile(rf"<{_XLSX_PFX}is\b[^>]*>")
_XLSX_F_OPEN_RE = re.compile(rf"<{_XLSX_PFX}f(?=\s|>)")
_XLSX_V_OPEN_RE = re.compile(rf"<{_XLSX_PFX}v(?=[\s/>])")
_XLSX_V_EMPTY_RE = re.compile(rf"<{_XLSX_PFX}v\b[^>]*\s*/>")
_XLSX_REL_RE = re.compile(rf"<{_XLSX_PFX}Relationship\b[^>]*/?>")


def _xlsx_attr(tag, name, prefixed=False):
    """One XML attribute value in either quote style (or None)."""
    pfx = r"(?:[A-Za-z_][\w.-]*:)?" if prefixed else ""
    m = re.search(r"(?:^|[\s<])" + pfx + re.escape(name)
                  + r"\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", tag or "")
    if not m:
        return None
    return m.group(1) if m.group(1) is not None else m.group(2)


def _xlsx_part(z, name):
    """Bytes of one XLSX part inside the same 64 MiB budget as a DOCX part."""
    try:
        info = z.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_DOCX_PART_BYTES:
        return None
    try:
        with z.open(info) as fh:
            data = fh.read(MAX_DOCX_PART_BYTES + 1)
    except (zlib.error, EOFError, OSError, RuntimeError,
            NotImplementedError, zipfile.BadZipFile):
        return None
    if len(data) > MAX_DOCX_PART_BYTES:
        return None
    if _xml_has_dtd(data):
        return None
    return data


def _xlsx_xml_text(raw: bytes, part: str, notes: list):
    """Decode UTF-8/UTF-16 SpreadsheetML, reporting an unusable part explicitly."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    elif raw.startswith(b"<\x00"):
        encoding = "utf-16-le"
    elif raw.startswith(b"\x00<"):
        encoding = "utf-16-be"
    else:
        encoding = "utf-8-sig"
    try:
        text = raw.decode(encoding)
        declared = re.match(r"<\?xml\s+[^?]*encoding\s*=\s*(['\"])([^'\"]+)\1", text, re.I)
        if declared and declared.group(2).lower().replace("_", "-") not in (
                "utf-8", "utf8", "utf-16", "utf-16le", "utf-16be", "utf-16-le", "utf-16-be"):
            raise ValueError("unsupported XML encoding " + declared.group(2))
        return text
    except (UnicodeError, ValueError) as exc:
        notes.append(f"xlsx-partial: {part}: unusable XML encoding ({exc})")
        return None


def _xlsx_shared_strings(z, notes=None):
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        _raw = _xlsx_part(z, "xl/sharedStrings.xml")
        if _raw is None:
            return shared
        ss = _xlsx_xml_text(_raw, "xl/sharedStrings.xml", notes if notes is not None else [])
        if ss is None:
            return shared
        for si in _XLSX_SI_RE.finditer(ss):
            # Shared strings carry XML entities ("A&amp;B", "caf&eacute;") and
            # may use a prefixed SpreadsheetML namespace (F19); collect every
            # text run under <si>, including rich-text runs.
            shared.append(_xlsx_unescape(_html_unescape(
                "".join(m.group(2) for m in _XLSX_T_RE.finditer(
                    _XLSX_PHONETIC_RE.sub("", si.group(2)))))))
    return shared


def _xlsx_sheet_plan(z, notes=None):
    """[(sheet name, worksheet path)] in workbook order, via the rels map."""
    notes = notes if notes is not None else []
    _wb = _xlsx_part(z, "xl/workbook.xml")
    if _wb is None:
        notes.append("xlsx-partial: xl/workbook.xml unavailable; sheet metadata not rendered")
        return []
    wb = _xlsx_xml_text(_wb, "xl/workbook.xml", notes)
    if wb is None:
        return []
    rels, non_tabular = {}, {}
    if "xl/_rels/workbook.xml.rels" in z.namelist():
        _rx = _xlsx_part(z, "xl/_rels/workbook.xml.rels")
        if _rx is None:
            notes.append("xlsx-partial: xl/_rels/workbook.xml.rels unavailable; "
                         "sheet relationships not rendered")
            return []
        rx = _xlsx_xml_text(_rx, "xl/_rels/workbook.xml.rels", notes)
        if rx is None:
            return []
        for m in _XLSX_REL_RE.finditer(rx):
            tag = m.group(0)
            rid = _xlsx_attr(tag, "Id", prefixed=True)
            tgt = _xlsx_attr(tag, "Target", prefixed=True)
            typ = _xlsx_attr(tag, "Type", prefixed=True)
            if not (rid and tgt):
                continue
            t = tgt.replace("\\", "/")
            if t.startswith("/"):
                t = t.lstrip("/")
            elif not t.startswith("xl/"):
                t = "xl/" + t
            kind = (typ or "").rsplit("/", 1)[-1]
            if kind in ("chartsheet", "dialogsheet"):
                non_tabular[rid] = (kind, t)
            elif not typ or kind == "worksheet":
                rels[rid] = t
    plan = []
    for m in SHEET_TAG_RE.finditer(wb):
        tag = m.group(0)
        name = _xlsx_attr(tag, "name", prefixed=True)
        rid = _xlsx_attr(tag, "id", prefixed=True)
        name = _html_unescape(name) if name else None
        if rid in non_tabular:
            kind, target = non_tabular[rid]
            if target in z.namelist():
                notes.append(f"xlsx-non-tabular: sheet {name!r} ({kind}) is outside tabular extraction")
            else:
                notes.append(f"xlsx-partial: sheet {name!r} targets a missing part {target}")
            continue
        plan.append((name, rels.get(rid) if rid else None))
    return plan


def _xlsx_unescape(text: str) -> str:
    """Decode SpreadsheetML's `_xHHHH_` escapes after XML decoding (F33).

    A character outside the BMP is escaped as a surrogate PAIR
    (`_xD83D__xDE00_`). Decoding each escape with `chr()` produced two lone
    surrogates, and writing the corpus then raised UnicodeEncodeError (F96).
    Join a valid pair back into one code point; an unpaired surrogate (which
    cannot be written as UTF-8) becomes the replacement character instead of
    aborting the whole conversion.
    """
    out = re.sub(r"_x([0-9A-Fa-f]{4})_",
                 lambda m: chr(int(m.group(1), 16)), text or "")
    if any("\ud800" <= ch <= "\udfff" for ch in out):
        out = out.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    return out


def _bounded_xlsx_int(token, max_digits=18):
    """`int(token)` for a short digit run, else None.

    A corrupt shared-string index or row number can carry >4300 digits; int()
    raises ValueError and `xlsx_to_text`'s blanket handler then dropped the
    WHOLE workbook as "xlsx-unreadable" (F32). A run that long is not a real
    index, so the caller records the raw cell / falls back instead.
    """
    text = str(token if token is not None else "").strip()
    if not text or len(text) > max_digits or not text.isdecimal():
        return None
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


def _xlsx_cell_value(attrs, body, shared):
    if body is None:
        return ""
    cell_type = _xlsx_attr(attrs or "", "t", prefixed=True) or ""
    # Phonetic annotations are pronunciation metadata, not displayed cell text.
    body = _XLSX_PHONETIC_RE.sub("", body)
    # A rich inline string is a sequence of runs; taking only the first <t>
    # silently truncated the cell (F31).
    if _XLSX_IS_RE.search(body):
        texts = [m.group(2) for m in _XLSX_T_RE.finditer(body)]
        if texts:
            return _xlsx_unescape("".join(_html_unescape(t) for t in texts))
    tm = _XLSX_T_RE.search(body)
    if tm:
        return _xlsx_unescape(_html_unescape(tm.group(2)))
    vm = _XLSX_V_RE.search(body)
    if not vm:
        if cell_type in ("str", "inlineStr") and _XLSX_V_EMPTY_RE.search(body):
            return ""                 # a typed cached empty string
        # A FORMULA cell without a cached result (the producer did not
        # recalculate before saving) used to become an empty string -- exactly
        # the same as a genuinely blank cell. Keep the formula in the corpus and
        # mark its value unavailable until calculated.
        fm = _XLSX_F_RE.search(body)
        if fm:
            formula = _xlsx_unescape(_html_unescape(fm.group(2))).strip().lstrip("=")
            return ("[uncached formula: =%s]" % formula) if formula \
                else "[uncached formula]"
        if _XLSX_F_OPEN_RE.search(body):
            return "[uncached formula]"       # a shared/array formula with no text
        return ""
    v = _html_unescape(vm.group(2))
    if not v.strip() and _XLSX_F_OPEN_RE.search(body) \
            and cell_type not in ("str", "inlineStr"):
        # `<f>1+1</f><v></v>` is an UNEVALUATED formula, not a cached empty
        # result. A genuinely cached empty text result carries t="str".
        fm = _XLSX_F_RE.search(body)
        if fm is not None:
            formula = _xlsx_unescape(_html_unescape(fm.group(2))).strip().lstrip("=")
            return ("[uncached formula: =%s]" % formula) if formula \
                else "[uncached formula]"
        return "[uncached formula]"
    if cell_type == "s" and v.strip().isdigit():
        idx = _bounded_xlsx_int(v)
        if idx is None:
            # Keep the malformed cell visible (truncated) instead of letting a
            # 5000-digit token abort the whole workbook (F32).
            return "[dangling shared-string index: %s]" % v.strip()[:80]
        if 0 <= idx < len(shared):
            return shared[idx]
        # A dangling index is corruption, not a blank cell: keep it visible so
        # the evidence view cannot silently lose the value (F-082).
        return "[dangling shared-string index: %d]" % idx
    return _xlsx_unescape(v) if cell_type == "str" else v


CELL_REF_RE = re.compile(r"^\s*([A-Za-z]{1,3})(\d{1,7})\s*$")


def _col_index(letters):
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n


def _xlsx_row_cells(row_xml, shared):
    """{column index: value} for one row, keyed by the cell reference."""
    cells = {}
    for m in CELL_RE.finditer(row_xml):
        ref = _xlsx_attr(m.group("attrs") or "", "r")
        col = 0
        if ref:
            rm = CELL_REF_RE.match(ref)
            if rm:
                col = _col_index(rm.group(1))
        value = _xlsx_cell_value(m.group("attrs"), m.group("body"), shared)
        if col:
            cells[col] = value
        else:
            # The fallback column is the one AFTER the highest keyed so far, not
            # `len(cells)+1`: a row whose first labeled cell is B1 made the next
            # unlabeled cell overwrite column 2 instead of taking column 3.
            cells[max(cells, default=0) + 1] = value
    return cells


def _xlsx_escape_cell(value) -> str:
    """One cell in the line-delimited evidence view, reversibly escaped.

    A literal `|` or newline in a cell used to fabricate extra columns/rows in
    the rendered table (F-075). Backslash-escape the delimiter and the escape
    itself, and spell line breaks as `\n`; the text stays decodable.
    """
    return (str(value or "").replace("\\", "\\\\").replace("|", "\\|")
            .replace("\r\n", "\\n").replace("\n", "\\n")
            .replace("\r", "\\n"))


def _xlsx_cached_formulas(row_xml: str, shared) -> list:
    """`<ref> =formula -> cached-value` for formula cells WITH a cached result."""
    out = []
    for cm in CELL_RE.finditer(row_xml):
        attrs, body = cm.group("attrs") or "", cm.group("body") or ""
        fm = _XLSX_F_RE.search(body)
        if fm is None or not _XLSX_V_OPEN_RE.search(body):
            continue
        ref = _xlsx_attr(attrs, "r")
        value = _xlsx_cell_value(attrs, body, shared)
        if not value or value.startswith("[uncached formula"):
            continue
        formula = _xlsx_unescape(_html_unescape(fm.group(2))).strip().lstrip("=")
        out.append("%s =%s -> %s" % (ref if ref else "?", formula, _xlsx_escape_cell(value)))
    return out


def xlsx_to_text(path: str) -> tuple:
    notes = []
    try:
        with zipfile.ZipFile(path) as z:
            shared = _xlsx_shared_strings(z, notes)
            names = z.namelist()
            plan = _xlsx_sheet_plan(z, notes)
            known = {p for _n, p in plan if p in names}
            leftovers = [n for n in sorted(n for n in names
                                            if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
                         if n not in known]
            resolved = []
            for name, p in plan:
                if p in names:
                    resolved.append((name, p))
                else:
                    # A named sheet whose relationship target is missing must
                    # not borrow the next unclaimed worksheet: their values
                    # would be presented under the wrong title (F-073).
                    why = ("has no resolvable worksheet relationship"
                           if not p else "targets a missing part %s" % p)
                    notes.append("xlsx-partial: sheet %r %s; its data are not "
                                 "rendered under that name" % (name, why))
            for p in leftovers:
                resolved.append((None, p))
            lines = []
            recovered = False
            for name, sf in resolved:
                sname = name or sf
                lines.append("### corpus-marker: sheet: %s" % _xlsx_escape_cell(sname))
                _raw_sheet = _xlsx_part(z, sf)
                if _raw_sheet is None:
                    notes.append("xlsx-partial: worksheet %s is over the %d-byte part "
                                 "budget; its data are not rendered"
                                 % (sf, MAX_DOCX_PART_BYTES))
                    lines.append("### corpus-marker: sheet-data omitted: %s" % _xlsx_escape_cell(sname))
                    continue
                sh = _xlsx_xml_text(_raw_sheet, sf, notes)
                if sh is None:
                    lines.append("### corpus-marker: sheet-data omitted: %s" % _xlsx_escape_cell(sname))
                    continue
                try:
                    _ET.fromstring(sh)
                    recovered = True
                except _ET.ParseError as e:
                    # The row regex below can still salvage complete rows, but a
                    # malformed part is a PARTIAL conversion and must say so
                    # (F-072); a truncated row silently disappeared before.
                    notes.append("xlsx-partial: %s: malformed worksheet XML (%s)" % (sf, e))
                rows = []
                cached_formulas = []
                saw_dangling = False
                max_col = 0
                for rm in ROW_RE.finditer(sh):
                    cells = _xlsx_row_cells(rm.group("body"), shared)
                    cached_formulas.extend(_xlsx_cached_formulas(rm.group("body"), shared))
                    if any(str(v).startswith("[dangling shared-string index:")
                           for v in cells.values()):
                        saw_dangling = True
                    if not cells:
                        continue
                    rn_raw = _xlsx_attr(rm.group("attrs"), "r")
                    rn = re.search(r"^(\d+)$", rn_raw or "")
                    # A row the producer wrote WITHOUT `r=` follows the highest
                    # row number seen so far. `len(rows)+1` collided with an
                    # explicit number (a sheet that starts at r="2", or a
                    # fallback index equal to a later row's), and `sorted` then
                    # compared the two cell dicts -> TypeError -> the blanket
                    # handler dropped the WHOLE workbook as "xlsx-unreadable".
                    # A corrupt >4300-digit `r=` is not a real row: fall back to
                    # the sequence instead of aborting the workbook (F32).
                    _row_no = _bounded_xlsx_int(rn.group(1)) if rn else None
                    row_idx = (_row_no if _row_no is not None else
                               (max(r[0] for r in rows) + 1 if rows else 1))
                    rows.append((row_idx, cells))
                    recovered = True
                    max_col = max(max_col, max(cells))
                # pad every row to the widest column so a sparse row (data only in
                # column C, or a merged/omitted cell) cannot silently shift values
                # into the wrong column when the table is summed downstream (M15)
                for _row_idx, cells in sorted(rows, key=lambda r: r[0]):
                    # Keep each row's ORIGINAL sheet coordinate. The values were
                    # sorted by `r=` but the output carried only the cells, so
                    # rows 1 and 100 became output lines 1 and 2: an evidence
                    # view could not cite the producer's own row, and a sparse
                    # sheet read as consecutive rows. The marker line keeps the
                    # row shape unchanged (and is skipped by the number/acronym
                    # scanners like the sheet marker above).
                    lines.append("### corpus-marker: row: %s!%d"
                                 % (_xlsx_escape_cell(sname), _row_idx))
                    lines.append(" | ".join(_xlsx_escape_cell(cells.get(c, ""))
                                             for c in range(1, max_col + 1)))
                for marker in cached_formulas:
                    # Keep the cached number in its cell (the reconciliation
                    # reads it) and record the formula beside it (F-086).
                    lines.append("### corpus-marker: cached-formula %s!%s"
                                 % (_xlsx_escape_cell(sname), marker))
                if saw_dangling:
                    notes.append("xlsx-partial: %s: a cell references a shared string "
                                 "outside the shared-string table" % sf)
            if not resolved:
                if (not any(n.startswith("xlsx-non-tabular:") for n in notes)
                        or any(n.startswith("xlsx-partial:") for n in notes)):
                    notes.append("xlsx-unreadable: no workbook/worksheet parts found")
            elif not recovered:
                notes.append("xlsx-unreadable: no readable worksheet or complete row recovered")
            return "\n".join(lines), notes
    except Exception as e:
        notes.append("xlsx-unreadable: %s" % e)
        return "", notes


# ------------------------------------------------------------------- generic

def plain_copy(path: str) -> tuple:
    # A FIFO (or device/socket) passes os.walk's name-only enumeration and then
    # BLOCKS in open() until a writer appears; a submission carrying one used to
    # hang conversion before the review could start. Require a regular file
    # before opening (the enumeration applies the same test and reports it).
    try:
        raw = _read_regular_bytes(path)
    except OSError as e:
        # Every other converter records a failed conversion; this path (all
        # .md/.txt/.tex/.bib/.csv sources) used to propagate the error out of
        # main() before any inventory or corpus was written.
        if "not a regular file" in str(e) or getattr(e, "errno", None) == errno.ELOOP:
            return "", ["unreadable — not a regular file"]
        return "", ["unreadable — %s" % e]
    except MemoryError:
        # The size budget bounds the normal read; a very low memory ceiling can
        # still trip here, and that must be an inventory row, not a traceback.
        return "", ["unreadable — could not be read into memory"]
    # A BOM is authoritative: Word/Notepad exports a .txt as UTF-16 on Windows,
    # and reading it as UTF-8 "succeeded" with NUL-separated mojibake that then
    # fed the corpus sweeps as if it were text. The UTF-8 BOM matters too: left
    # in place it glues an invisible character to the first heading ("\ufeffAbstract"),
    # so the abstract row silently disappears from every downstream sweep.
    if raw.startswith(b"\xef\xbb\xbf"):
        try:
            return raw.decode("utf-8-sig"), []
        except UnicodeDecodeError as e:
            return raw.decode("utf-8-sig", errors="replace"), [
                "decoding gap — invalid UTF-8 at byte %d: %s; U+FFFD was substituted, so "
                "this text is lossy" % (e.start, e.reason)]
    for bom, enc in ((b"\xff\xfe\x00\x00", "utf-32"), (b"\x00\x00\xfe\xff", "utf-32"),
                     (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if raw.startswith(bom):
            try:
                return raw.decode(enc), []
            except UnicodeDecodeError as e:
                return "", ["unable — %s decode failed: %s" % (enc, e)]
    if b"\x00" in raw and len(raw) >= 2:
        # A Windows "Save as text" UTF-16LE file without a BOM decodes as UTF-8
        # with NUL-separated mojibake; the pipeline decoder's alternating-NUL
        # ratio is ported here (F129).
        even_nul = raw[0::2].count(0)
        odd_nul = raw[1::2].count(0)
        quarter = len(raw) // 4
        if odd_nul > quarter and even_nul <= quarter:
            try:
                return raw.decode("utf-16-le"), ["detected BOM-less UTF-16LE"]
            except UnicodeDecodeError as e:
                return "", ["unable — BOM-less UTF-16LE decode failed: %s" % e]
        if even_nul > quarter and odd_nul <= quarter:
            try:
                return raw.decode("utf-16-be"), ["detected BOM-less UTF-16BE"]
            except UnicodeDecodeError as e:
                return "", ["unable — BOM-less UTF-16BE decode failed: %s" % e]
    try:
        return raw.decode("utf-8"), []
    except UnicodeDecodeError as e:
        # Never substitute silently: the converter reports "converted" and the
        # damaged value then reaches a numeric/text sweep as the authors' own
        # evidence. Record the byte and the reason in the inventory.
        return raw.decode("utf-8", errors="replace"), [
            "decoding gap — invalid UTF-8 at byte %d: %s; U+FFFD was substituted, so this "
            "text is lossy" % (e.start, e.reason)]


RTF_META_WORDS = {"fonttbl", "colortbl", "stylesheet", "info", "pict", "object",
                  "themedata", "datastore", "generator", "listtable", "listoverridetable",
                  # A tracked deletion lives in its own destination group; the
                  # body is not current prose (F38).
                  "deleted"}


def rtf_to_text(path: str) -> tuple:
    """Small stdlib RTF -> text stripper (formatting is not preserved)."""
    notes = []
    try:
        raw = _read_regular_bytes(path).decode("latin-1", "replace")
        raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    except OSError as e:
        if "not a regular file" in str(e) or getattr(e, "errno", None) == errno.ELOOP:
            return "", ["unreadable — not a regular file"]
        return "", ["unreadable — %s" % e]
    except MemoryError:
        return "", ["unreadable — could not be read into memory"]
    except Exception as e:
        return "", ["rtf-unreadable: %s" % e]
    if not raw.lstrip("\ufeff \t\r\n").startswith("{\\rtf"):
        # A wrong file type named .rtf used to disappear as a readable-but-empty
        # RTF with a generic success note. Require the RTF header.
        return "", ["rtf-unreadable: the file does not start with an RTF header "
                    "(expected '{\\rtf'); '.rtf' is only a suffix, not a format check"]
    out, i, depth, skip_depth = [], 0, 0, None
    pending_high = None
    # RTF state is GROUP-scoped: `\ucN` changes how many fallback characters
    # follow each `\uN`, and `\ansicpgN` selects the code page for `\'hh`.
    uc_stack, uc, skip_chars, codepage = [1], 1, 0, 1252
    n = len(raw)
    while i < n:
        ch = raw[i]
        if skip_chars and ch == "\\":
            # The `\ucN` fallback is a CHARACTER, so a `\'hh` escape is that
            # fallback: consume it without emitting its text (R07). A following
            # `\uN` is decoded as a REAL escape, not consumed as the fallback:
            # producers omit the fallback after a BMP escape, and the surrogate
            # pair path (`\uD83D\uDE00`) needs its second half (pinned by the
            # 2026-10-09 audit's E3a/E3b). A control WORD (`\par`) is not a
            # character either, so it ends the fallback run.
            _hex = (re.match(r"'[0-9A-Fa-f]{2}", raw[i + 1:])
                    if i + 1 < n and raw[i + 1] == "'" else None)
            if _hex:
                skip_chars -= 1
                i += 1 + len(_hex.group(0))
                continue
            skip_chars = 0
        if skip_chars and ch not in "{}":
            # The fallback characters after a Unicode escape are an alternate
            # rendering, not a second copy of the text.
            skip_chars -= 1
            i += 1
            continue
        if ch == "{":
            depth += 1
            uc_stack.append(uc)
            i += 1
        elif ch == "}":
            depth -= 1
            if len(uc_stack) > 1:
                uc = uc_stack.pop()
            if skip_depth is not None and depth < skip_depth:
                skip_depth = None
            i += 1
        elif ch == "\\":
            i += 1
            if i >= n:
                break
            nxt = raw[i]
            if nxt in "\\{}":
                if skip_depth is None:
                    out.append(nxt)
                i += 1
            elif nxt == "*":
                skip_depth = depth
                i += 1
            elif nxt in "~_-":
                # Text-producing control symbols: a non-breaking space, a
                # non-breaking hyphen and an optional hyphen. Skipping them
                # merged distinct words (F37).
                if skip_depth is None:
                    out.append({"~": "\u00a0", "_": "\u2011", "-": ""}[nxt])
                i += 1
            elif nxt == "'":
                try:
                    if skip_depth is None:
                        _enc = ("cp%d" % codepage) if codepage else "latin-1"
                        try:
                            out.append(bytes.fromhex(raw[i + 1:i + 3]).decode(_enc, errors="replace"))
                        except LookupError:
                            out.append(bytes.fromhex(raw[i + 1:i + 3]).decode("latin-1", errors="replace"))
                except ValueError:
                    pass
                i += 3
            elif nxt == "u" and re.match(r"u-?\d", raw[i:]):
                # ONLY `\uNNNN` (the RTF unicode escape). A control word that
                # merely STARTS with `u` (`\ul`, `\ulnone`, `\up6`, `\uc1`) must
                # fall through to the generic control-word path below and be
                # consumed whole -- matching `u` and advancing one character
                # leaked the tail ("ul" -> "l") into the corpus text.
                # The delimiter after `\uNNNN` is a SPACE (or nothing); it is
                # never the next escape's backslash -- `\D?` ate it, so
                # `\u9731\u9733` leaked as "☃u9733" and a following control word
                # (`\u9786\par`) collapsed to the literal "par" while the escape
                # that should have produced the character vanished. Dropping the
                # backslash from the delimiter class also lets the surrogate-pair
                # path see its second half.
                m = re.match(r"u(-?\d+)(?: )?", raw[i:])
                code = int(m.group(1))
                if code < 0:
                    code += 65536
                if skip_depth is None:
                    try:
                        if 0xD800 <= code <= 0xDBFF:
                            if pending_high is not None:
                                out.append(chr(pending_high))
                            pending_high = code
                        elif 0xDC00 <= code <= 0xDFFF and pending_high is not None:
                            out.append(chr(0x10000 + ((pending_high - 0xD800) << 10)
                                           + (code - 0xDC00)))
                            pending_high = None
                        else:
                            if pending_high is not None:
                                out.append(chr(pending_high))
                                pending_high = None
                            out.append(chr(code))
                    except ValueError:
                        pending_high = None
                # Skip exactly the group's declared fallback count.
                skip_chars = uc
                i += len(m.group(0))
            else:
                m = re.match(r"([A-Za-z]+)(-?\d+)?[ ]?", raw[i:])
                if m:
                    word = m.group(1)
                    if skip_depth is None:
                        if word in ("par", "line", "sect", "page"):
                            out.append("\n")
                        elif word == "tab":
                            out.append("\t")
                    if word == "ansicpg" and m.group(2):
                        codepage = int(m.group(2))
                    elif word == "uc" and m.group(2):
                        uc = max(0, int(m.group(2)))
                    if word in RTF_META_WORDS:
                        skip_depth = depth
                    i += len(m.group(0))
                else:
                    i += 1
        else:
            if skip_depth is None and depth > 0:
                out.append(ch)
            i += 1
    if pending_high is not None:
        out.append(chr(pending_high))
    text = "".join(out)
    # A lone surrogate (unpaired \u escape) would crash the utf-8 corpus write;
    # replace it here so one malformed escape cannot abort the whole run.
    text = text.encode("utf-8", "replace").decode("utf-8")
    text = "\n".join(re.sub(r"[ \t]+", " ", ln).strip() for ln in text.split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    notes.append("rtf converted by stdlib stripper (formatting not preserved) — "
                 "read-only here; edit the submission in a word processor")
    if not text:
        notes.append("rtf produced no extractable text")
    return text, notes


# stdout/stderr budget for the PDF helper. `capture_output=True` allocated every
# byte pdftotext printed, and a compressed PDF can expand to gigabytes (F128).
MAX_TOOL_OUTPUT_BYTES = 16 * 1024 * 1024


class ToolOutputOverBudget(OSError):
    """A child printed more than MAX_TOOL_OUTPUT_BYTES on one stream."""


def _tool_popen_kwargs() -> dict:
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    return {"start_new_session": True}


def _kill_tool_group(proc) -> None:
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (AttributeError, OSError):
            pass
    try:
        proc.kill()
    except OSError:
        pass


def _run_bounded_tool(argv, timeout: int) -> tuple:
    """Run a child with both output streams capped while it runs.

    Returns (returncode, stdout_bytes, stderr_bytes); raises
    ToolOutputOverBudget or subprocess.TimeoutExpired on those failures.
    """
    import threading
    cap = MAX_TOOL_OUTPUT_BYTES
    proc = subprocess.Popen([str(a) for a in argv],
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            **_tool_popen_kwargs())
    over_budget = threading.Event()
    buffers = {}

    def _pump(pipe, key):
        chunks, total = [], 0
        try:
            while True:
                chunk = pipe.read(65536)
                if not chunk:
                    break
                before = total
                total += len(chunk)
                if total <= cap:
                    chunks.append(chunk)
                else:
                    keep = cap + 1 - before
                    if keep > 0:
                        chunks.append(chunk[:keep])
                    over_budget.set()
                    _kill_tool_group(proc)
        except (OSError, ValueError):
            pass
        finally:
            # Do NOT close the pipe here: BufferedReader.close() waits on the
            # lock of a reader blocked in read(), which deadlocked forever when
            # an escaped descendant kept the write end open (F17).
            buffers[key] = b"".join(chunks)

    readers = [threading.Thread(target=_pump, args=(proc.stdout, "out"), daemon=True),
               threading.Thread(target=_pump, args=(proc.stderr, "err"), daemon=True)]
    for thread in readers:
        thread.start()
    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_tool_group(proc)
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            pass
    if not timed_out:
        # The direct child exited; terminate any escaped descendant still
        # holding the pipes so the reader threads drain and terminate.
        _kill_tool_group(proc)
    for thread in readers:
        thread.join(timeout=10)
    for thread, pipe in zip(readers, (proc.stdout, proc.stderr)):
        thread.join(timeout=2)
        if not thread.is_alive():
            # Only a pipe whose reader finished may be closed; closing a live
            # reader deadlocks on its buffer lock.
            try:
                pipe.close()
            except OSError:
                pass
    out = buffers.get("out", b"")
    err = buffers.get("err", b"")
    if over_budget.is_set() or len(out) > cap or len(err) > cap:
        raise ToolOutputOverBudget(
            f"tool output over {cap} bytes (stdout={len(out)}, stderr={len(err)})")
    if timed_out:
        raise subprocess.TimeoutExpired(str(argv[0]), timeout)
    return proc.returncode, out, err


def pdf_to_text(path: str) -> tuple:
    notes = []
    if shutil.which("pdftotext"):
        try:
            rc, out_b, err_b = _run_bounded_tool(
                ["pdftotext", "-layout", path, "-"], timeout=60)
            text = out_b.decode("utf-8", errors="replace")
            stderr = err_b.decode("utf-8", errors="replace")
            if rc != 0:
                # A non-zero pdftotext exit with partial stdout is NOT a full
                # conversion: later pages may be missing (F39).
                notes.append("pdftotext-incomplete: exited %d; the extracted text may "
                             "cover only part of the document; stderr: %s"
                             % (rc, stderr.strip()[:200]))
            if not text.strip():
                notes.append("pdftotext produced no text (scanned/image PDF?) — "
                             "visually unverifiable; first stderr: %s"
                             % stderr.strip()[:120])
            return text, notes
        except ToolOutputOverBudget as e:
            notes.append("pdftotext-output-over-budget: %s" % e)
            return "", notes
        except subprocess.TimeoutExpired:
            notes.append("pdftotext-failed: conversion exceeded 60s and was stopped")
            return "", notes
        except Exception as e:
            notes.append("pdftotext-failed: %s" % e)
            return "", notes
    notes.append("pdf-unconvertible: pdftotext not available — read-only/unreadable")
    return "", notes


def convert_one(path: str, rel: str) -> dict:
    ext = os.path.splitext(path)[1].lower()
    if path.lower().endswith(".xlsx.lock"):
        # splitext reports ".lock" here, so the BINARY_EXTS entry never matched
        # and an Office lock file was bucketed as "read-only/unknown-ext"
        # instead of the read-only/binary bucket it is listed under.
        ext = ".xlsx.lock"
    text, notes = "", []
    status = "not-attempted"
    if ext in (".md", ".txt", ".tex", ".ltx", ".bib", ".csv", ".tsv"):
        text, notes = plain_copy(path)
        # A decode failure (plain_copy reports it in `notes`) is a FAILED
        # conversion, not an empty document: otherwise the "N files could not be
        # converted" warning never counts it and an unreadable file looks like a
        # legitimately empty editable one.
        status = "converted" if text else ("converted-empty" if not notes else "failed")
        if any(n.startswith("decoding gap") for n in notes):
            # Readable, but with substituted bytes: the inventory must show a
            # partial conversion, never a clean one.
            status = "converted-partial"
    elif ext == ".rtf":
        text, notes = rtf_to_text(path)
        # An unreadable file is a FAILED conversion: rtf_to_text returns an
        # "rtf-unreadable: ..." note and no text, and recording that as a
        # legitimately empty editable file kept it out of the "N files could
        # not be converted" warning while the sweeps saw "(empty file)". But
        # rtf_to_text also appends an informational note on SUCCESS, so the
        # readable-but-empty document must stay `converted-empty` -- the same
        # shape the .xlsx branch below uses.
        status = "converted" if text else (
            "converted-empty" if any("unreadable" not in n for n in notes) else "failed")
    elif ext == ".docx":
        try:
            text, notes = docx_to_text(path)
        except Exception as e:                                    # noqa: BLE001
            # A corrupt/truncated MEMBER can raise BadZipFile/zlib.error/EOFError
            # from inside the ZipFile context, after the opener succeeded. One
            # such file aborted the whole corpus conversion instead of being
            # recorded as a failed conversion (F95).
            text, notes = "", ["docx-unreadable: %s: %s" % (type(e).__name__, e)]
        # Same predicate as the .rtf/.xlsx branches: `docx_to_text` appends an
        # INFORMATIONAL note on success (the metadata/PII line fires whenever
        # docProps/core.xml exists -- i.e. every real Word file -- plus
        # header/footer and tracked-change notes), so "empty text and any note at
        # all" classified an image-only or empty-shell .docx as FAILED, counted
        # it in the could-not-convert warning and wrote no corpus file at all.
        # A readable but EMPTY document is not a failed conversion. The test is
        # "did any note say unreadable?", not "is there at least one note?":
        # an empty document with no metadata note used to be `failed`, while
        # the same content plus an incidental creator note became
        # `converted-empty` (F29).
        status = "converted" if text else (
            "converted-empty" if not any("unreadable" in n for n in notes) else "failed")
        if any(n.startswith("docx-part-unreadable") for n in notes):
            # Some text may have come from other parts, but a malformed body is
            # a PARTIAL conversion, never a clean one.
            status = "converted-partial" if text else "failed"
    elif ext == ".xlsx":
        text, notes = xlsx_to_text(path)
        if any(n.startswith("xlsx-unreadable:") for n in notes):
            status = "failed"
        elif any(n.startswith("xlsx-partial:") for n in notes):
            status = "converted-partial"
        else:
            status = "converted" if text else "converted-empty"
    elif ext == ".doc":
        status = "needs-conversion-to-docx"
        notes.append(".doc is legacy binary — convert to .docx before editing; treat as read-only here")
    elif ext == ".pdf":
        text, notes = pdf_to_text(path)
        if any(n.startswith("pdftotext-incomplete") for n in notes):
            status = "converted-partial" if text.strip() else "read-only/unreadable"
        else:
            status = "converted" if text.strip() else "read-only/unreadable"
    elif ext in BINARY_EXTS:
        status = "read-only/binary"
        if ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".gif", ".svg", ".eps"):
            notes.append("image — visually unverifiable without OCR/VLM")
        if ext in (".py", ".r", ".ipynb"):
            notes.append("code file — reviewed only if code findings are in scope; "
                         "copy into code/ before editing")
    else:
        status = "read-only/unknown-ext"
    return {"path": rel, "abs": path, "ext": ext, "text": text, "notes": notes,
            "status": status}


def _md_cell(value):
    """One Markdown table cell, reversibly escaped (backslash then pipe)."""
    text = "" if value is None else str(value)
    return text.replace("\\", "\\\\").replace("|", "\\|")


def _write_text_atomic(path, text, encoding="utf-8", errors=None):
    """Write `text` through an exclusive sibling + os.replace.

    Refuses a symlinked or non-regular destination so a pre-planted link in the
    writable work directory cannot redirect the report outside it.
    """
    path = os.fspath(path)
    if os.path.islink(path):
        raise OSError("refusing to write through a symlink: %s" % path)
    if os.path.lexists(path) and not os.path.isfile(path):
        raise OSError("refusing to write a non-regular file: %s" % path)
    parent = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(path) + ".",
                               suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding=encoding, errors=errors) as handle:
            handle.write(text)
        if os.path.islink(path):
            raise OSError("refusing to write through a symlink: %s" % path)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--submission", required=True, help="SUBMISSION_DIR")
    ap.add_argument("--work", required=True, help="WORK dir (e.g. ./guided_review/work)")
    args = ap.parse_args()

    sub = os.path.abspath(args.submission)
    work = os.path.abspath(args.work)
    if os.path.islink(work):
        print("ERROR: WORK dir %s is a symlink; refusing to write generated "
              "corpus/evidence outside the intended workspace. Point --work at "
              "a real directory." % work)
        sys.exit(2)
    if os.path.islink(sub):
        # The corpus walker already refuses a linked FILE and a linked
        # subdirectory; a linked SUBMISSION_DIR itself was followed, so the
        # review inventoried a tree outside the package that the pipeline's own
        # `_iter_tree_files` refuses (F100).
        print("ERROR: SUBMISSION_DIR %s is a symlink; a submission is a real "
              "directory, never a link to one. Point --submission at the package."
              % sub)
        sys.exit(2)
    if not os.path.isdir(sub):
        print("ERROR: SUBMISSION_DIR %s does not exist. Stop and ask the user." % sub)
        sys.exit(2)
    sub_real, work_real = os.path.realpath(sub), os.path.realpath(work)
    if (sub_real == work_real or sub_real.startswith(work_real + os.sep)
            or work_real.startswith(sub_real + os.sep)):
        # Both directions: WORK inside SUBMISSION_DIR wrote review artifacts
        # into the read-only package (and a re-run deleted them there).
        print("ERROR: the work directory overlaps the submission (one is the "
              "other or inside it): %s vs %s" % (work, sub))
        sys.exit(2)
    corpus_dir = os.path.join(work, "corpus")
    evidence_dir = os.path.join(work, EVIDENCE_DIRNAME)
    # Re-conversion is a FRESH corpus: a document removed from the submission
    # must not survive as stale generated text in the same work directory
    # (F40). Only the generated corpus/evidence trees are removed.
    for _generated in (corpus_dir, evidence_dir):
        # `rmtree` ignores a directory SYMLINK and `makedirs(exist_ok=True)`
        # then accepts it, so converted text was written through the link
        # (F76). Unlink the link itself; only a real directory is removed.
        if os.path.islink(_generated):
            os.unlink(_generated)
        elif os.path.isdir(_generated):
            shutil.rmtree(_generated, ignore_errors=True)
    try:
        os.makedirs(corpus_dir, exist_ok=True)
        os.makedirs(evidence_dir, exist_ok=True)
    except OSError as e:
        print("ERROR: cannot create the corpus under %s: %s" % (work, e))
        sys.exit(2)

    files = []
    skipped_links = []
    skipped_special = []
    skipped_bookkeeping = []
    pipeline_root = enclosing_pipeline_root(sub)
    # followlinks=True is safe here because the loop below keeps ONLY a
    # top-level canonical evidence link; every other linked directory is
    # pruned before os.walk can descend it (F173).
    for root, dirs, names in os.walk(sub, followlinks=True):
        kept_dirs = []
        for d in sorted(dirs):
            dp = os.path.join(root, d)
            # A work directory INSIDE the submission must not be inventoried:
            # the previous run's own inventory/corpus would be re-read and
            # recursively amplified (F41).
            if os.path.realpath(dp) == work_real:
                continue
            if os.path.islink(dp):
                # os.walk(followlinks=False) does not descend into a linked
                # directory, but naming it in the warning keeps the omission
                # visible instead of silently dropping part of the submission.
                # The ONE exception is the canonical evidence link
                # ensure_pristine_input creates (F173): follow it.
                if root == sub and is_canonical_evidence_link(dp, pipeline_root):
                    kept_dirs.append(d)
                    continue
                skipped_links.append(os.path.relpath(dp, sub))
                continue
            if not is_disabled_evidence_rel(os.path.relpath(dp, sub)):
                kept_dirs.append(d)
        dirs[:] = kept_dirs
        for n in sorted(names):
            p = os.path.join(root, n)
            rel = os.path.relpath(p, sub)
            if os.path.islink(p):
                # A submission link is not package content: open()/convert_one
                # would follow it and copy an arbitrary local file into
                # WORK/corpus as the authors' text. The pipeline's copy_into
                # refuses exactly this, so the review corpus must too.
                skipped_links.append(rel)
                continue
            if is_disabled_evidence_rel(rel):
                continue
            if is_bookkeeping_name(n):
                # Pipeline bookkeeping/data, never the authors' manuscript
                # prose. Recorded (the omission is named below), never silently
                # dropped (F102).
                skipped_bookkeeping.append(rel)
                continue
            if not os.path.isfile(p):
                # A FIFO/socket/device is not package content: opening it can
                # block forever (a FIFO with no writer hangs conversion before
                # the review starts) and it cannot be converted meaningfully.
                skipped_special.append(rel)
                continue
            files.append(rel)
    if skipped_links:
        print("WARNING: skipped %d symlink(s) in SUBMISSION_DIR (a link is not package "
              "content and its target may be outside the submission): %s"
              % (len(skipped_links), ", ".join(sorted(skipped_links)[:5])
                 + (" ..." if len(skipped_links) > 5 else "")))
    if skipped_special:
        print("WARNING: skipped %d non-regular file(s) in SUBMISSION_DIR (a FIFO/device "
              "cannot be read as package content): %s"
              % (len(skipped_special), ", ".join(sorted(skipped_special)[:5])
                 + (" ..." if len(skipped_special) > 5 else "")))
    if skipped_bookkeeping:
        print("WARNING: excluded %d pipeline bookkeeping/data file(s) from the review "
              "corpus (they are not the authors' manuscript): %s"
              % (len(skipped_bookkeeping), ", ".join(sorted(skipped_bookkeeping)[:5])
                 + (" ..." if len(skipped_bookkeeping) > 5 else "")))
    if not files:
        print("ERROR: SUBMISSION_DIR %s is empty. Stop and ask the user." % sub)
        sys.exit(2)

    inventory = []
    corpus_names = set()      # flattened corpus stems written so far
    evidence_names = set()    # flattened evidence stems written so far
    for rel in files:
        p = os.path.join(sub, rel)
        entry = convert_one(p, rel)
        area = evidence_area_of(rel)
        if area:
            # The EVIDENCE areas (raw-data/, human-review-feedback/) are inputs:
            # the submission does not include them, so they get no document role
            # (never "main text", "cover letter" or "supplementary"), are never
            # editable, and their converted text must not enter the corpus the
            # sweeps read.
            entry["area"] = area
            if area == HUMAN_FEEDBACK_DIR:
                if is_original_submission_rel(rel):
                    entry["role"] = "reviewer-visible original submission (evidence)"
                else:
                    entry["role"] = ("previous response to reviewers (evidence context)"
                                     if REPLY_NAME_RE.search(os.path.basename(rel))
                                     else "human review feedback (evidence)")
            elif area == LLM_FEEDBACK_DIR:
                entry["role"] = ("LLM review feedback (evidence; false positives "
                                 "pre-filtered)")
            else:
                entry["role"] = ("reviewer/editor feedback (raw-data evidence)"
                                 if is_feedback_rel(rel) else "raw data (evidence)")
            entry["editable"] = False
            if area == HUMAN_FEEDBACK_DIR:
                if is_original_submission_rel(rel):
                    entry["notes"].append(
                        "the manuscript version the PREVIOUS journal's editors/reviewers "
                        "actually saw — EVIDENCE, never the current submission; use it only to "
                        "resolve what a raised concern refers to and whether base/ already "
                        "answers it; never swept, counted, quoted as the authors' current prose "
                        "or edited")
                else:
                    entry["notes"].append(
                        "human editors'/reviewers' feedback — external prose, never the authors' "
                        "submission text; read as evidence for the concern reconciliation, the "
                        "response letter and the judge's concern-addressing check; never swept, "
                        "counted or edited")
            elif area == LLM_FEEDBACK_DIR:
                entry["notes"].append(
                    "machine-generated review feedback — its false positives were filtered out "
                    "upstream, so every remaining finding is a real concern with the same standing "
                    "as a human reviewer's point; external prose, never the authors' submission "
                    "text; read as evidence for the concern reconciliation, the response letter "
                    "and the judge's concern-addressing check; never swept, counted or edited")
            elif is_feedback_rel(rel):
                entry["notes"].append(
                    "editors'/reviewers' feedback — external prose, never the authors' "
                    "submission text; read as evidence only (M30/fact-check), never swept, "
                    "counted or edited")
            entry["notes"].append(
                "%s evidence area — not part of the submission; converted text goes to "
                "WORK/%s/, never WORK/corpus/" % (area, EVIDENCE_DIRNAME))
        elif REPLY_NAME_RE.search(os.path.basename(rel)):
            # A top-level `response_to_reviewers.md` is an authored reply about
            # a PREVIOUS revision, not editable submission prose; treating it as
            # submission made the review sweep and count it (F038).
            entry["area"] = AUTHORED_REPLY_AREA
            entry["role"] = "response to reviewers (authored reply; not submission prose)"
            entry["editable"] = False
            entry["notes"].append(
                "authored response-to-reviewers text — a reply about an earlier revision, "
                "never the authors' current submission; not swept, counted or edited; "
                "converted text goes to WORK/%s/" % EVIDENCE_DIRNAME)
        else:
            entry["area"] = "submission"
            entry["role"] = guess_role(rel)
            # `converted-partial` is a COMMENT on how clean the text extraction
            # was, never a change of the document's kind: a plain-text manuscript
            # with one invalid byte is still an editable source (the decoding-gap
            # note says what was substituted). Excluding it here silently turned
            # every such document read-only in the inventory, and the review then
            # routed its findings to manual items although the file is editable.
            # The non-editable partial conversions (`pdf`) never reach this test
            # because their extension is not in EDITABLE_EXTS.
            entry["editable"] = os.path.splitext(rel)[1].lower() in EDITABLE_EXTS and \
                entry["status"] in ("converted", "converted-empty", "converted-partial")
        entry["size_bytes"] = os.path.getsize(p)
        inventory.append(entry)
        if entry["status"] in ("converted", "converted-empty", "converted-partial"):
            stem = rel.replace(os.sep, "__")
            # A nested path can flatten PAST the filesystem's NAME_MAX (a
            # 203-character basename in a 100-character directory is a valid
            # nested path but a 305-character single component, and open() then
            # fails with ENAMETOOLONG). Cap the generated component by UTF-8
            # BYTES and keep a digest of the full path; the inventory still
            # records the original.
            stem, truncated = _bounded_corpus_stem(stem, rel)
            if truncated:
                entry["notes"].append(
                    "corpus text name truncated to fit the filesystem limit; the inventory "
                    "records the original path")
            if entry["area"] in EVIDENCE_DIRNAMES:
                out_txt = os.path.join(evidence_dir, stem + ".txt")
                used_names = evidence_names
            else:
                out_txt = os.path.join(corpus_dir, stem + ".txt")
                used_names = corpus_names
            if stem in used_names:
                # Two files can flatten to one corpus name ("figs/notes.md" and
                # "figs__notes.md"): the second used to overwrite the first, so a
                # document silently vanished from the review corpus.
                suffix = hashlib.sha256(
                    rel.encode("utf-8", "surrogateescape")).hexdigest()[:8]
                out_txt = os.path.join(os.path.dirname(out_txt),
                                       "%s.__%s.txt" % (stem, suffix))
                entry["notes"].append(
                    "corpus text written as %s.__%s.txt -- another file converts to the "
                    "same flattened corpus name" % (stem, suffix))
            used_names.add(stem)
            try:
                os.makedirs(os.path.dirname(out_txt), exist_ok=True)
                with open(out_txt, "w", encoding="utf-8") as f:
                    f.write(entry["text"] if entry["text"] else "(empty file)")
            except OSError as e:
                print("ERROR: cannot write the corpus text %s: %s" % (out_txt, e))
                sys.exit(2)

    md = ["# File inventory", "",
          "| path | area | role | ext | editable | size | conversion status | notes |",
          "|---|---|---|---|---|---|---|---|"]
    for e in inventory:
        notes = "; ".join(sorted(set(e["notes"]))) or "—"
        md.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            _md_cell(e["path"]), _md_cell(e["area"]), _md_cell(e["role"]),
            _md_cell(e["ext"]), "yes" if e["editable"] else "no",
            _md_cell(e["size_bytes"]), _md_cell(e["status"]), _md_cell(notes)))
    js = [{"path": e["path"], "area": e["area"], "role": e["role"], "ext": e["ext"],
           "editable": e["editable"], "size_bytes": e["size_bytes"],
           "status": e["status"], "notes": sorted(set(e["notes"]))}
          for e in inventory]
    try:
        _write_text_atomic(os.path.join(work, "inventory.md"),
                           "\n".join(md) + "\n",
                           encoding="utf-8", errors="backslashreplace")
        _write_text_atomic(os.path.join(work, "inventory.json"),
                           json.dumps(js, indent=2), encoding="utf-8")
    except OSError as e:
        print("ERROR: cannot write the inventory under %s: %s" % (work, e))
        sys.exit(2)

    n_ev = sum(1 for e in inventory if e["area"] in EVIDENCE_DIRNAMES)
    print("Inventoried %d files (%d submission, %d evidence-area)."
          % (len(inventory), len(inventory) - n_ev, n_ev))
    print("Converted text corpus in %s" % corpus_dir)
    if n_ev:
        print("Evidence text (never swept as submission content) in %s" % evidence_dir)
    print("Artifacts: inventory.md, inventory.json")
    n_fail = sum(1 for e in inventory if e["status"] in ("failed", "read-only/unreadable"))
    if n_fail:
        print("WARNING: %d files could not be converted — recorded (never skipped)." % n_fail)


if __name__ == "__main__":
    main()
