#!/usr/bin/env python3
r"""Word counts for the abstract/main-text length rule (check id M19).

Stdlib-only, like the other bundled scripts. The counting rule is the
pipeline's: a word is a maximal run of NON-SPACE characters with a newline
treated as space, so `state-of-the-art` is ONE word and `2026` is ONE word.

    python3 count_words.py FILE [FILE ...] [--section whole|abstract|main-text|cover-letter|auto]
                                [--json] [--base-abstract N] [--base-main-text N]
                                [--venue-profile venue_profiles/<id>.json]
                                [--article-type ID]

`auto` (the default) reports the abstract and the main text when the document
has a manuscript shape (an "Abstract" heading, or an Introduction/Main-text
heading); otherwise it reports the whole file and says so. WHICH sections end
the main-text span is the VENUE's own counting convention, read from the
profile's `counting.main_text.excludes` (see venue_profiles/README.md): the
default is the Nature Biotechnology Article rule (the abstract, Methods,
references and figure legends are outside the count), Frontiers counts the main
body WITH Methods and in-text citations, and NBT's Brief Communication counts
the abstract, references and figure legends too. Detected figure legends are
subtracted only when the venue leaves figure legends out; table captions are
subtracted only when the profile names `table-captions`. `.tex`/`.ltx`
sources are read as LaTeX: the abstract environment's own `\end{abstract}` ends
the abstract (paragraph breaks inside it do not), and `\caption`/`\captionof`
text is a legend even though its "Figure N" label is added at typesetting time.

The cover letter is counted twice: its PERSUADING part against the venue
profile's own `cover_letter` bound (a range, or a one-sided `at most N` /
`at least N`; the built-in 300-500-word preference applies only when the
profile configures no cover-letter block), and its TOTAL content (salutation, body, disclosures
and signature) against the profile's `cover_letter.total_max` when one is set;
the shipped profiles record no total cap.

This script assumes NO journal: without a profile it only COUNTS (no cap). Pass
`--venue-profile venue_profiles/<id>.json` to read the limits from the profile
the run is configured with (the pipeline's prompts state the same numbers), plus
`--article-type <id>` to use that type's own entry from the profile's
`article_types` table (Article, Brief Communication, Review, ...); without it
the profile's `default_article_type` is used. A type the profile carries no
numbers for -- and a profile that declares no limit -- produces counts with no
cap (`cap: null`, never "over the cap"). `--base-abstract` / `--base-main-text`
set the bases for a profile-less use (they default to no cap).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
import zipfile
import zlib
import xml.etree.ElementTree as ET
from pathlib import Path

# Support direct execution and loading the script by filename.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import manuscript_words
    from evidence_names import (EVIDENCE_DIRNAMES,
                                is_evidence as _is_evidence,
                                _COVER_WORD_RE)
finally:
    sys.path.pop(0)

count_words = manuscript_words.count_words
lenient_cap = manuscript_words.lenient_cap
_strip_latex = manuscript_words.strip_latex

# Matches the sibling converter's plain-text budget: a huge regular manuscript
# file must be reported unreadable instead of exhausting memory.
MAX_PLAIN_BYTES = 64 * 1024 * 1024

_heading_text = manuscript_words.heading_text
section_kind = manuscript_words.section_kind
keyword_continuation = manuscript_words.keyword_continuation
SECTION_BOUND = manuscript_words.SECTION_BOUND

# The venue's main-text counting convention (check id M19): the section kinds a
# word limit may leave OUT of its count. A profile states them in
# `counting.main_text.excludes` (per venue, or per article type where the types
# differ); a kind NOT listed is INSIDE the count. Without a profile the
# pipeline's historical default applies -- the Nature Biotechnology Article
# convention -- so a profile written before this field counts as it always did.
MAIN_TEXT_SECTION_KINDS = ("abstract", "methods", "references", "figure-legends",
                           "acknowledgements", "author-contributions",
                           "data-availability", "competing-interests", "funding",
                           "supplementary", "table-captions", "table-contents")
# Table captions are opt-in profile data (Frontiers groups "figure and table
# captions"); the historical default excludes figure legends only.
# `table-contents` is opt-in too: it excludes the CONTENTS of tables, which the
# DOCX reader must skip before counting (F08).
DEFAULT_MAIN_TEXT_EXCLUDES = tuple(
    kind for kind in MAIN_TEXT_SECTION_KINDS
    if kind not in ("table-captions", "table-contents"))
# A caption line starts with the label, the number AND its separator ("Figure 2
# | ...", "Fig. 1: ...", "Figure 3. ..."). Without the separator guard a BODY
# sentence that merely opens with a figure reference ("Figure 2A shows that p53
# levels rose ...") was subtracted as a legend, systematically undercounting the
# main text toward a false "ok" -- `extract_numbers.FIG_CAPTION_RE` enforces the
# same separator for exactly this reason.
# The label, number and separator are the PIPELINE's own set
# (`paper_refine_pipeline.CAPTION_START_RE`): `Figures 2 | ...` and `Fig. 3(a). ...` are
# captions there and were counted as main text here, and the counter's whole
# contract is that it reads a document the way the M19 row the venue gate uses
# reads it.
CAPTION = re.compile(r"^\s*(?:(?:supplementary|extended\s+data|supp\.?)\s+)?fig(?:ure)?s?\.?\s*"
                     r"\|?\s*"
                     r"(?:S?\d+[A-Za-z]?|(?-i:[IVXLCDM]+))"
                     r"(?:\s*\([A-Za-z0-9][A-Za-z0-9,.\u2013\-]*\))?"
                     r"\s*(?:(?:\||:|\u2014|\u2013|-)(?![A-Za-z])|\.)\s*", re.I)
# A caption-LOOKING line the strict pattern does NOT recognise: a bare label on a
# line of its own ("Fig. S3", "Figure 3"), which two-column and PDF-extracted
# text produce. The pipeline reports these as suspected captions and ENDS the
# legend at them; merging one in subtracted the NEXT figure's legend from the
# main text and reported fewer words than the pipeline's own row.
CAPTION_SUSPECT = re.compile(r"^\s*(?:(?:supplementary|extended\s+data|supp\.?)\s+)?fig(?:ure)?s?\.?\s*\|?\s*"
                             r"(?:S?\d+[A-Za-z]?|(?-i:[IVXLCDM]+))"
                             r"\s*(?:\([^)]*\)|$|[|:\u2014\u2013\-])", re.I)
# Table captions are a display-caption span only for a profile whose
# `counting.main_text.excludes` names `table-captions` (Frontiers groups
# "figure and table captions" in its main-body rule). They are never read as
# figure legends for the M18 scan.
TABLE_CAPTION = re.compile(r"^\s*(?:(?:supplementary|extended\s+data|supp\.?)\s+)?tables?\.?\s*"
                           r"(S?\d+[A-Za-z]?|(?-i:[IVXLCDM]+))"
                           r"\s*(?:\||:|\u2014|\u2013|-|\.)\s*", re.I)
COVER_SALUTATION = re.compile(r"^\s*(?:dear\b|to the (?:editor|editors)\b)", re.I)
COVER_CLOSING = re.compile(
    # The phrase must END the line's sentence (optionally with punctuation). A
    # `\b` alone read "Regards the statistical concern, ..." and "Best regards
    # are due to ..." as the close and reported 0 persuading words.
    r"^\s*(?:sincerely|yours (?:sincerely|faithfully|truly)|best regards|kind regards|regards|"
    r"with (?:best|kind) regards)\s*[,.;!]?\s*$|"
    # A bare courtesy line closes the letter; "Thank you for considering our
    # manuscript ..." is a body OPENER, and treating it as the closing set the
    # persuading count to 0 and reported a false OUTSIDE-PREFERENCE row.
    r"^\s*thank you(?:\s+(?:very much|again))?[.,!]?\s*$", re.I)
COVER_DISCLOSURE = re.compile(
    r"^\s*(?:manuscript title|title|authors?|author list|affiliations?|corresponding author|"
    r"running title|related manuscripts?|prior discussions?|suggested reviewers?|"
    r"excluded reviewers?|reviewers?|double-anonymized|orcid|competing interests?|"
    r"data availability|word counts?)\s*[:.\u2014\u2013-]", re.I)

# LaTeX sources state two boundaries that plain text leaves implicit: the
# abstract environment and the captions. Both are tracked explicitly below, so
# a `.tex` manuscript is counted with the same rule as a .md/.docx one instead
# of being answered with a markup-inclusive "whole file" row.
TEX_EXTS = (".tex", ".ltx")
# convert_corpus.py keeps the original basename and appends `.txt`, so the
# uniform corpus carries LaTeX as `<name>.tex.txt` (and Word as
# `<name>.docx.txt`).  Reading that file as plain text produced a cap-null
# "whole file" M19 row (F277); recognise the converted suffixes instead.
CONVERTED_TEX_SUFFIXES = (".tex.txt", ".ltx.txt")
CONVERTED_DOC_SUFFIXES = (".docx.txt", ".xlsx.txt")

# The converter keeps Zotero/live-field instructions as `[[FIELD: ...]]` so they
# stay out of the corpus; the COUNTERS must strip the marker itself or its words
# and acronyms are counted as prose (F037).
_FIELD_MARKER_RE = re.compile(r"\[\[FIELD:.*?\]\]", re.S)
# A synthetic part marker written by convert_corpus.py ("### corpus-marker:
# header (word/header1.xml)").  Page furniture (running heads/footers) is not
# the authors' prose, and a marker line is never a word.
CORPUS_MARKER = re.compile(
    r"^\s*###\s*corpus-marker:\s*([A-Za-z][A-Za-z -]*?)(?=\s*[(:]|\s*$)", re.I)


def strip_converted_page_furniture(text: str) -> str:
    """Drop converter part markers and the header/footer text they introduce.

    The `.docx.txt` representation appends Word's header/footer parts; counting
    them inflated a 3-word main text to 20 in the F277 fixture.  Footnote and
    endnote bodies are document text and stay (only their marker is dropped).
    """
    out, skip = [], False
    for line in (text or "").splitlines():
        m = CORPUS_MARKER.match(line)
        if m:
            skip = m.group(1).strip().lower() in ("header", "footer")
            continue
        if skip:
            continue
        out.append(line)
    return "\n".join(out)


TEX_SECTION = re.compile(r"^\\(?:sub)*section\*?(?:\[[^\]]*\])?\{([^{}]*)\}")
TEX_CAPTION = re.compile(r"\\caption(?:of)?\*?\s*(?:\{[^{}]*\}\s*)?(?:\[[^\]]*\]\s*)?\{")
TEX_ENV_TOKEN = re.compile(r"\\(?:begin|end)\s*\{[^{}]*\}(?:\s*\[[^\]]*\])?")
TEX_SCAFFOLD = re.compile(
    r"\\(?:documentclass|usepackage|RequirePackage|bibliography|bibliographystyle|"
    r"includegraphics|includesvg|input|include|vspace|hspace|setlength|geometry|"
    r"graphicspath|hypersetup|newcommand|renewcommand)\*?(?:\[[^\]]*\])?"
    r"(?:\{[^{}]*\})*")
# A LaTeX comment: an UNESCAPED ``%`` and everything after it on the line. The
# escape count is what matters: ``\%`` is a literal percent sign (prose), while
# ``\\%`` is a line break followed by a comment. The old ``(?<!\\)%`` looked at
# ONE preceding backslash, so every ``\\%`` kept its comment and the comment's
# words were counted as the authors'.
TEX_COMMENT = re.compile(r"(?<!\\)((?:\\\\)*)%.*$", re.M)


def strip_tex_comment(text: str) -> str:
    """`text` without its LaTeX comments (the escape pair kept in place)."""
    return TEX_COMMENT.sub(r"\1", text or "")


TEX_INCLUDE = re.compile(r"\\(?:input|include|subfile)\s*\{([^{}]+)\}")


def _tex_include_path(base: Path, arg: str):
    """The .tex file an \\input/\\include/\\subfile argument names, or None."""
    arg = str(arg or "").strip().strip('"')
    if not arg:
        return None
    cand = Path(arg)
    if cand.suffix.lower() not in TEX_EXTS:
        cand = Path(str(cand) + ".tex")
    # A converted corpus names a LaTeX child `<name>.tex.txt`; without the
    # `.txt` fallback an included chapter is never found in the corpus and the
    # root alone is counted.
    candidates = [cand] + [Path(str(cand) + ".txt")]
    # A CONVERTED corpus flattens a subdirectory child into
    # `sub__chapter.tex.txt`; the written `\input{sub/chapter}` has to resolve
    # to that flattened name too (F019).
    flat = arg.replace("/", "__").replace("\\", "__")
    stem = flat[:-4] if flat.lower().endswith(TEX_EXTS) else flat
    candidates += [Path(stem + ".tex.txt"), Path(stem + ".ltx.txt"),
                   Path(stem + ".tex"), Path(stem + ".ltx"),
                   Path(stem + ".txt")]
    for candidate in candidates:
        path = candidate if candidate.is_absolute() else (base / candidate)
        try:
            resolved = path.resolve()
            resolved.relative_to(base.resolve())
        except (OSError, ValueError):
            continue                # a path outside the manuscript directory
        if resolved.is_file():
            return resolved
    return None


_DOCX_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_DOCX_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
# The same budget the pipeline's DOCX reader uses: an untrusted package can
# carry a part that decompresses to gigabytes, and the counter must refuse it
# instead of allocating the whole thing.
MAX_DOCX_PART_BYTES = 64 * 1024 * 1024
# A binary format this counter cannot read as text. Counting its ZIP bytes with
# errors="replace" produced a meaningless number (a small DOCX reported 1359
# words, F06), so an unsupported binary is refused with a real error instead.
# `.rtf` is markup, not text: the pipeline already records it as unparsed
# (LENGTH_UNPARSED_EXTS), while this counter read the control words as prose
# (F14). Convert it with convert_corpus.py or save a .docx/.txt copy.
BINARY_DOCUMENT_EXTS = {".pdf", ".doc", ".rtf", ".xls", ".xlsx", ".ppt", ".pptx",
                        ".zip", ".gz", ".tar", ".rar", ".7z"}


def _docx_run_hidden(run) -> bool:
    """True when a run's `w:rPr` turns `w:vanish` ON.

    `w:vanish` is an OOXML on/off property: a missing `w:val` means ON, while
    `0`/`false`/`off`/`no` means OFF.
    """
    rpr = run.find(_DOCX_W + "rPr")
    if rpr is None:
        return False
    # BOTH vanish forms are hidden text. The pipeline's walker already honours
    # w:specVanish; this one read only w:vanish, so the same DOCX got two
    # different M19 counts (F08).
    for tag in ("vanish", "specVanish"):
        for v in rpr.findall(_DOCX_W + tag):
            val = v.get(_DOCX_W + "val")
            if val is None or str(val).strip().lower() not in ("0", "false", "off", "no"):
                return True
    return False


def _docx_visible_nodes(el):
    """Descendants of one paragraph as Word renders them: ONE Choice branch.

    `mc:AlternateContent` carries the same text in a Choice and a Fallback;
    walking every descendant counted both. A nested `w:p` (a text box's own
    paragraph) is a separate entry of the paragraph walk, not part of this one.
    """
    for child in list(el):
        if child.tag == _DOCX_MC + "AlternateContent":
            branch = child.find(_DOCX_MC + "Choice")
            if branch is None:
                branch = child.find(_DOCX_MC + "Fallback")
            if branch is not None:
                yield from _docx_visible_nodes(branch)
            continue
        if child.tag == _DOCX_W + "p":
            continue
        # A tracked DELETION is not visible in Word's Final view, and a hidden
        # (`w:vanish`) run is not visible either. Both were counted when their
        # text was encoded with w:t (F92/F98).
        if child.tag in (_DOCX_W + "del", _DOCX_W + "moveFrom"):
            # Word's Final view hides both a tracked deletion and the
            # moved-FROM position; convert_corpus already drops moveFrom, so
            # counting it here gave the same package two different word counts.
            continue
        if child.tag == _DOCX_W + "r" and _docx_run_hidden(child):
            continue
        yield child
        yield from _docx_visible_nodes(child)


def _docx_table_part_deleted(el, prop_tag: str, mark_tag: str) -> bool:
    """True when a table row/cell carries Word's own deletion mark.

    Word's Final view hides a `w:tr` whose `w:trPr` carries `w:del`, and a
    `w:tc` whose `w:tcPr` carries `w:cellDel`. Walking every row as live text
    counted withdrawn prose and disagreed with the formatter's own row rule.
    """
    props = el.find(_DOCX_W + prop_tag)
    return props is not None and props.find(_DOCX_W + mark_tag) is not None


def _docx_visible_paragraphs(el):
    """The `w:p` elements Word renders, each exactly once (one Choice branch)."""
    for child in list(el):
        if child.tag == _DOCX_W + "tr" and _docx_table_part_deleted(
                child, "trPr", "del"):
            continue
        if child.tag == _DOCX_W + "tc" and _docx_table_part_deleted(
                child, "tcPr", "cellDel"):
            continue
        if child.tag == _DOCX_MC + "AlternateContent":
            branch = child.find(_DOCX_MC + "Choice")
            if branch is None:
                branch = child.find(_DOCX_MC + "Fallback")
            if branch is not None:
                yield from _docx_visible_paragraphs(branch)
            continue
        if child.tag == _DOCX_W + "p":
            yield child
        yield from _docx_visible_paragraphs(child)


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


def docx_paragraph_text(path: Path, include_tables: bool = True):
    """The paragraphs of a .docx as text, or None when it cannot be parsed.

    The count is the text a reader sees: `w:t` runs in document order, with a
    soft break/tab rendered as a newline. Stdlib-only (zipfile + ElementTree),
    like the rest of this script; table-cell paragraphs are included because
    they are visible text, unless the venue's counting rule excludes table
    contents (`table-contents`, F08).

    One `mc:AlternateContent` branch only, and a text box's nested paragraph is
    its own entry: walking every descendant counted Choice+Fallback twice and
    counted the text box's text once inside its container and once by itself.
    """
    try:
        with zipfile.ZipFile(path) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > MAX_DOCX_PART_BYTES:
                return None
            # `file_size` is attacker-controlled central-directory metadata:
            # `z.read()` inflated the WHOLE member before its CRC check, so a
            # forged small size still allocated the real payload. Read at most
            # one byte over the budget and refuse the extra byte.
            with z.open(info) as fh:
                data = fh.read(MAX_DOCX_PART_BYTES + 1)
            if len(data) > MAX_DOCX_PART_BYTES:
                return None
    except (OSError, KeyError, zipfile.BadZipFile, zipfile.LargeZipFile,
            RuntimeError, NotImplementedError, zlib.error, EOFError):
        return None
    # ElementTree expands internal entities; refuse the DTD before parsing,
    # exactly as the pipeline's shared DOCX part reader does.
    if _xml_has_dtd(data):
        return None
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return None
    table_paras = set()
    if not include_tables:
        for tbl in root.iter(_DOCX_W + "tbl"):
            for para in tbl.iter(_DOCX_W + "p"):
                table_paras.add(id(para))
    out = []
    for para in _docx_visible_paragraphs(root):
        if id(para) in table_paras:
            continue
        parts = []
        for node in _docx_visible_nodes(para):
            if node.tag in (_DOCX_W + "br", _DOCX_W + "cr", _DOCX_W + "tab"):
                parts.append("\n")
            elif node.tag == _DOCX_W + "noBreakHyphen":
                parts.append("-")
            elif node.tag == _DOCX_W + "sym":
                # Mirror the pipeline's walker: a symbol (a Greek letter from
                # Insert > Symbol) is one rendered character. Skipping it made
                # the skill's authoritative M19 count differ from the pipeline's
                # proxy on the SAME .docx.
                parts.append("\ufffd")
            elif node.tag == _DOCX_W + "t":
                parts.append(node.text or "")
        out.append("".join(parts))
    return "\n".join(out)


# The include DAG is capped exactly like the pipeline's M19 scan: an unbounded
# recursion raised RecursionError on a deep/crafted chain and the whole counter
# aborted (F11).
TEX_MAX_INCLUDE_DEPTH = 32
TEX_MAX_INCLUDE_EXPANSIONS = 2000
TEX_MAX_EXPANDED_CHARS = 8 * 1024 * 1024


def _tex_expand_includes(text: str, base: Path, seen=None, source: Path = None,
                         _stack=None, _budget=None):
    """Inline \\input/\\include/\\subfile children so a multi-file paper counts.

    The pipeline's M19 scan expands includes; this counter only stripped the
    command, so a master `main.tex` that inputs its sections was reported as
    one body word (or as a whole-file count) while the orchestrator counted the
    expanded text (the 2026-10-28 audit's F06). Every occurrence of an include
    expands (the reader sees that text twice); `seen`/`_stack` carry only the
    ANCESTORS of the frame being expanded, so a true cycle is still broken.
    """
    # A COPY: an include that is a sibling of this one is not on the current
    # path, so it must expand again; discarding `child` after the recursive
    # call is what makes the set an ancestry set (F03).
    seen = set() if seen is None else set(seen)
    if source is not None:
        try:
            seen.add(Path(source).resolve())
        except (OSError, RuntimeError):
            pass
    stack = [] if _stack is None else _stack
    body = strip_tex_comment(text or "")
    budget = (_budget if _budget is not None
              else {"chars": len(body), "expansions": 0})
    if len(stack) >= TEX_MAX_INCLUDE_DEPTH:
        # Too deep: leave this frame's includes as markup (the same named gap
        # the pipeline records) instead of recursing forever (F11).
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
        # Read at most the remaining budget (+1 to detect an overrun): reading
        # an 800 MB include whole allocated it before any check (F11).
        remaining = max(0, TEX_MAX_EXPANDED_CHARS - int(budget["chars"]))
        try:
            with child.open("r", encoding="utf-8-sig", errors="replace") as handle:
                child_text = handle.read(remaining + 1)
        except OSError:
            return match.group(0)
        if len(child_text) > remaining:
            budget["chars"] = TEX_MAX_EXPANDED_CHARS
            return match.group(0)
        child_text = _FIELD_MARKER_RE.sub("", child_text)
        if child_text in stack:
            return match.group(0)
        budget["expansions"] += 1
        budget["chars"] += len(child_text)
        try:
            return _tex_expand_includes(child_text, base, seen, source=child,
                                        _stack=stack, _budget=budget)
        finally:
            seen.discard(child)

    try:
        return TEX_INCLUDE.sub(repl, body)
    finally:
        stack.pop()

ABSTRACT_RELAXATION = 1.10
MAIN_TEXT_RELAXATION = 1.25
COVER_LETTER_MIN = 300
# No built-in TOTAL-content cap: the shipped profiles record none, and the
# pipeline reports no total cap for them. A profile may set
# `cover_letter.total_max`; that value is the operator's cap.
COVER_LETTER_TOTAL_MAX = None
COVER_LETTER_MAX = 500


# Display-math environments whose BODY is not prose. Their `\begin`/`\end`
# tokens were already stripped, so the equation's own tokens were counted as the
# authors' words -- an upward drift on an equation-heavy .tex, the dangerous
# direction against a venue cap.
TEX_MATH_ENV = re.compile(
    r"\\begin\s*\{(equation\*?|align\*?|alignat\*?|eqnarray\*?|gather\*?|multline\*?|"
    r"displaymath|math|split|flalign\*?)\}[\s\S]*?\\end\s*\{\1\}", re.M)


def blank_math_environments(text: str) -> str:
    r"""`text` without the bodies of display-math environments.

    Each blanked body keeps its own newlines, so the surrounding paragraph
    structure (and therefore the abstract/main-text line accounting) survives.
    A forward scan (not a lazy regex) so an UNCLOSED environment runs to EOF,
    exactly like the pipeline: the regex required a matching \end{...} and
    counted a truncated equation's body as prose (F13).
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


def _brace_delta(text: str) -> int:
    """Unescaped ``{`` minus unescaped ``}`` in `text`."""
    delta, esc = 0, False
    for ch in text:
        if esc:
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == "{":
            delta += 1
        elif ch == "}":
            delta -= 1
    return delta


def _split_group(text: str):
    """(inside, after) for the rest of a ``{...}`` group whose ``{`` was consumed.

    `text` starts INSIDE the group (the caller matched up to and including the
    opening brace), so the depth starts at 1; an unclosed group returns the
    whole text as ``inside`` and an empty remainder.
    """
    depth, esc = 1, False
    for i, ch in enumerate(text):
        if esc:
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[:i], text[i + 1:]
    return text, ""


def _line_text(line: str) -> str:
    """Prose of one LaTeX line: environment tokens and command arguments gone."""
    return _strip_latex(TEX_SCAFFOLD.sub(" ", TEX_ENV_TOKEN.sub(" ", line)))


def _tex_float_env_after(line: str, state):
    """The figure/table float environment state after one source line."""
    for tok in re.finditer(r"\\(begin|end)\{(table\*?|figure\*?)\}", line or ""):
        kind = "table" if tok.group(2).startswith("table") else "figure"
        if tok.group(1) == "begin":
            state = kind
        elif state == kind:
            state = None
    return state


def tex_lines(text: str):
    """(lines, abstract_end, caption_lines) for a LaTeX source.

    `lines` are heading/paragraph lines; `abstract_end` is the line index the
    abstract's text stops at (`\\end{abstract}`, so paragraph breaks inside the
    environment stay inside the abstract); `caption_lines` are `(line index,
    kind)` entries for the single lines holding a `\\caption`/`\\captionof`
    text (each such group becomes its own line, so subtracting that line
    removes exactly the legend's words). The kind is `figure`/`table`, so the
    caller subtracts only the caption kinds its venue excludes (F04).
    """
    # Strip the converter's Zotero field-instruction marker here as well as in
    # main(): a direct caller (and the CLI both) must never count its words or
    # acronyms (F037).
    text = _FIELD_MARKER_RE.sub("", str(text or ""))
    lines, captions, abstract_end = [], [], None
    env_kind = None
    # Blank verbatim/listing BODIES BEFORE the math scanner, exactly as the
    # pipeline's _tex_length_scan does: a literal `\begin{equation}` inside a
    # code listing otherwise opened a math environment that ran to EOF and
    # blanked every real prose line after the listing.
    raw_lines = (text or "").splitlines()
    # A verbatim/listing environment is code, not prose. It was stripped of
    # its command tokens but its BODY stayed, so a code listing inflated the
    # venue's word count (the citation sweep already treats the same text as
    # non-manuscript). Handles an inline begin/end pair on one line too.
    _clean, _in_verb = [], None
    for _raw in raw_lines:
        _line = _raw
        if _in_verb is not None:
            _end = re.search(r"\\end\{" + re.escape(_in_verb) + r"\}", _line)
            if not _end:
                _clean.append("")
                continue
            _line = _line[_end.end():]
            _in_verb = None
        # A comment is not source: `% \begin{verbatim}` must not open the
        # environment, or the rest of the document is blanked as code.
        _line = strip_tex_comment(_line)
        while True:
            _b = re.search(r"\\begin\s*\{(verbatim|lstlisting|minted|Verbatim)\}",
                           _line)
            if not _b:
                break
            _e = re.search(r"\\end\s*\{" + re.escape(_b.group(1)) + r"\}",
                           _line[_b.end():])
            if _e:
                _line = _line[:_b.start()] + _line[_b.end() + _e.end():]
            else:
                _in_verb = _b.group(1)
                _line = _line[:_b.start()]
                break
        _clean.append(_line)
    raw_lines = blank_math_environments("\n".join(_clean)).splitlines()
    i, n = 0, len(raw_lines)
    while i < n:
        raw = raw_lines[i]
        i += 1
        line = strip_tex_comment(raw).strip()
        env_at_start = env_kind
        env_kind = _tex_float_env_after(line, env_kind)
        # `re.search`, not `re.match`: a legal one-line abstract preceded by
        # title text on the same source line is still an abstract environment,
        # exactly as the pipeline's scan treats it (F05).
        begins = re.search(r"\\begin\s*\{abstract\}", line)
        ends = re.search(r"\\end\s*\{abstract\}", line)
        if begins or ends:
            # Both tokens may sit ANYWHERE on the line (`\begin{abstract} ...
            # \end{abstract}`, or the usual `Last sentence.\end{abstract}`):
            # the old start-anchored tests left `abstract_end` unset on the
            # usual ending, so the next paragraph was counted as abstract text
            # and the main-text count lost it.
            if begins:
                lines.append("Abstract")
            head_from = begins.end() if begins else 0
            if ends is None:
                rest = _line_text(line[head_from:])
                if rest:
                    lines.append(rest)
            else:
                head = _line_text(line[head_from:ends.start()])
                if head:
                    lines.append(head)
                abstract_end = len(lines)
                after = _line_text(line[ends.end():])
                if after:
                    lines.append(after)
            continue
        if re.search(r"\\begin\s*\{thebibliography\}", line) \
                or re.search(r"\\bibliography\s*\{", line) \
                or re.search(r"\\printbibliography\b", line):
            # The reference list is not main text when the venue excludes
            # references. `\begin{thebibliography}` is stripped as an
            # environment token, `\bibliography{...}` as scaffold, and
            # biblatex's `\printbibliography` matched neither.
            lines.append("References")
            continue
        m = TEX_SECTION.match(line)
        if m:
            lines.append(m.group(1).strip())
            # A legal line may carry prose after the closing brace
            # (`\section{Results}We found 42 cases ...`); the old unconditional
            # `continue` dropped it from every count (F128).
            line = line[m.end():].strip()
            if not line:
                continue
        # A legal line may carry SEVERAL caption groups
        # (`\\caption{A.}\\caption{B.}`): the single `search` handled only the
        # first, leaving the second legend's words in the main-text count while
        # paper_refine_pipeline's M19 scan subtracted both (F109).
        if TEX_CAPTION.search(line):
            rest = line
            while True:
                cap = TEX_CAPTION.search(rest)
                if not cap:
                    tail = _line_text(rest)
                    if tail:
                        lines.append(tail)
                    break
                before = _line_text(rest[:cap.start()])
                if before:
                    lines.append(before)
                cap_start = cap.start()
                cap_prefix = rest[:cap_start]
                cap_token = rest[cap_start:]
                group = rest[cap.end():]
                depth = 1 + _brace_delta(group)
                while depth > 0 and i < n:
                    nxt = strip_tex_comment(raw_lines[i]).strip()
                    i += 1
                    group = f"{group}\n{nxt}"
                    depth += _brace_delta(nxt)
                cap_text, rest = _split_group(group)
                cap_kind = _tex_float_env_after(cap_prefix, env_at_start)
                # Read the kind from the MATCHED caption text, not from the
                # prefix that ends before it: `\captionof{table}{...}` outside
                # a table float used to keep a None kind and be subtracted as a
                # figure legend (R01/F109).
                of = re.match(r"\\captionof\*?\s*\{([^{}]*)\}", cap_token)
                if of:
                    cap_kind = of.group(1).strip().lower()
                captions.append((len(lines), cap_kind))
                lines.append(_strip_latex(cap_text))
            continue
        stripped = _line_text(line)
        if stripped:
            lines.append(stripped)
    return lines, abstract_end, captions


def _caption_match(line: str, kinds=("figure",)):
    """The regex match for one caption line of a selected kind, or None."""
    if "figure" in kinds:
        m = CAPTION.match(line)
        if m:
            return m
    if "table" in kinds:
        m = TABLE_CAPTION.match(line)
        if m:
            return m
    return None


def caption_ranges(lines: list, kinds=("figure",)) -> list:
    """(start, end) line ranges of captions, continuation lines merged.

    `kinds` is the caption kinds the venue excludes: figure legends always for
    `figure-legends`, table captions only for `table-captions`.

    Mirrors the pipeline's ``_caption_units_from_lines`` boundary rule: a legend
    continues while the next line is non-empty, is not a heading (markdown's
    ``#`` or a bound section name), is not a new caption or a caption-SUSPECT
    line (a bare "Fig. S3" label, which the pipeline ends the legend at), and
    (once the legend text ends in sentence-final punctuation) does not start a
    new flush-left paragraph.
    """
    ranges, i, n = [], 0, len(lines)
    while i < n:
        if not _caption_match(lines[i].strip(), kinds):
            i += 1
            continue
        j = i + 1
        while j < n:
            raw = lines[j]
            nxt = raw.strip()
            if not nxt or nxt.startswith("#") or _caption_match(nxt, kinds) \
                    or CAPTION_SUSPECT.match(nxt) or SECTION_BOUND.match(nxt):
                break
            if lines[j - 1].rstrip().endswith((".", "!", "?")) and not raw[:1].isspace():
                break
            j += 1
        ranges.append((i, j))
        i = j
    return ranges


def _blank_indented_code(text: str) -> str:
    """Blank CommonMark indented (4-space/tab) code blocks; keep line breaks.

    A code block starts only at top level after a blank line (or at the start
    of the document). Inside a list item the same indent is continuation prose,
    and a hanging reference entry is prose, so the blanket `^(?: {4}|\\t)` pass
    blanked prose the reader counts (R02, 2026-11-23).
    """
    lines = str(text or "").split("\n")
    out, in_list, prev_blank = [], False, True
    i = 0
    while i < len(lines):
        line = lines[i]
        indented = bool(re.match(r"^(?: {4}|\t)", line))
        if indented and prev_blank and not in_list:
            # Blank the block, its internal blank lines included, preserving
            # the line count so section detection sees the same structure.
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


def strip_markdown_nonprose(text: str) -> str:
    """Blank fenced code, HTML comments and YAML front matter in Markdown.

    A reader does not count a code listing, a hidden comment or front-matter
    metadata as manuscript words; the LaTeX path already strips its own
    non-prose constructs (F155). Line breaks are preserved so section
    detection still sees the same structure.
    """
    src = str(text or "")

    def _blank(m):
        return "\n" * m.group(0).count("\n")

    # YAML front matter only at the very start.
    src = re.sub(r"\A---[ \t]*\n.*?\n---[ \t]*(?:\n|\Z)", _blank, src,
                 count=1, flags=re.S)
    # A CommonMark fence is 3+ backticks or tildes and is closed only by the
    # SAME character repeated at least as many times. Matching exactly three
    # left a legal four-backtick block "open" and the unclosed-fence pass then
    # blanked every trailing line to EOF (F33, 2026-11-26).
    def _blank_fences(text: str) -> str:
        lines = text.splitlines(keepends=True)
        out = []
        i = 0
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
            closed = False
            while i < len(lines):
                close = re.match(r"[ \t]{0,3}" + re.escape(char) + "{" + str(length) +
                                 r",}[ \t]*(?:\r?\n)?$", lines[i])
                out.append("\n" * lines[i].count("\n"))
                i += 1
                if close:
                    closed = True
                    break
            # An UNCLOSED fence runs to EOF; the loop above already blanked it.
            _ = closed
        return "".join(out)

    src = _blank_fences(src)
    # An indented (4-space/tab) code block is code even without a fence, but
    # only at top level after a blank line; list continuations and hanging
    # reference entries are prose (R02).
    src = _blank_indented_code(src)
    src = re.sub(r"(?s)<!--.*?-->", _blank, src)
    return src


def sections(text: str, abstract_end=None, caption_lines=None, excludes=None) -> list:
    """[(section, words, note)] for a document's text lines.

    `abstract_end` and `caption_lines` are the explicit LaTeX boundaries from
    `tex_lines()`: the abstract stops there whatever blank lines it contains,
    and only captions inside the counted main-text span are subtracted.
    `excludes` is the venue's counting convention (the section kinds its
    main-text limit leaves OUT, from `counting.main_text.excludes`); None keeps
    the pipeline's default (the Nature Biotechnology Article convention). The
    abstract is still reported as its own row when the venue counts it inside
    the main text, and figure legends / table captions are subtracted only when
    the venue excludes that caption kind.
    """
    excludes = set(DEFAULT_MAIN_TEXT_EXCLUDES if excludes is None else excludes)
    include_abstract = "abstract" not in excludes
    caption_kinds = tuple(
        kind for kind, section in (("figure", "figure-legends"),
                                   ("table", "table-captions"))
        if section in excludes)
    subtract_captions = bool(caption_kinds)
    lines = (text or "").splitlines()
    bounds = manuscript_words.section_bounds(lines, abstract_end)
    abs_start, abs_end, main_start = bounds
    if abs_start is None and main_start is None and not include_abstract:
        return [("whole file", count_words(text), "no abstract/main-text shape detected")]
    rows = []
    if abs_start is not None:
        rows.append(("abstract", count_words(" ".join(lines[abs_start:abs_end])), ""))
    start, included, end_found = manuscript_words.main_text_lines(
        lines, bounds, excludes, normalize_keywords=True)
    cap_ranges = []
    if subtract_captions:
        if caption_lines is None:
            cap_ranges = [(start + a, start + b)
                          for a, b in caption_ranges(lines[start:], kinds=caption_kinds)]
        else:
            # `caption_lines` from tex_lines() carries (index, kind): subtract
            # only the caption kinds the venue excludes. A flat integer list is
            # a legacy caller that has no kind information, so it is subtracted
            # when any caption kind is excluded (its old behaviour).
            keep = []
            for entry in caption_lines:
                if isinstance(entry, (tuple, list)):
                    idx, kind = entry[0], str(entry[1] or "").strip().lower()
                    if kind and kind not in caption_kinds:
                        continue
                else:
                    idx = entry
                keep.append(int(idx))
            cap_ranges = [(i, i + 1) for i in sorted(set(keep))]
    words, captions = manuscript_words.count_main_text(lines, start, included, cap_ranges)
    notes = []
    if abs_start is None:
        # The count does not always start at line 0: with a main-text heading
        # and no Abstract, `start` is the line AFTER that heading, and the note
        # the M19 artifact carries must say so (it fed the audit trail a span
        # that began earlier than the counted one).
        notes.append("no Abstract heading; counted from the start of the document"
                     if not start else
                     "no Abstract heading; counted from after the main-text heading")
    if not end_found:
        if set(excludes) != set(DEFAULT_MAIN_TEXT_EXCLUDES):
            notes.append("counted through the sections the venue includes; no excluded "
                         "section heading found")
        else:
            notes.append("no Methods/References heading; counted to the end")
    if captions:
        notes.append(f"{captions} caption word(s) subtracted")
    counting_inside = [kind for kind in ("abstract", "methods", "references", "figure-legends")
                       if kind not in excludes]
    if counting_inside and set(excludes) != set(DEFAULT_MAIN_TEXT_EXCLUDES):
        notes.append("the venue's counting rule includes "
                     + ", ".join(kind.replace("-", " ") for kind in counting_inside)
                     + " in the main text")
    rows.append(("main text", words, "; ".join(notes)))
    return rows


def _name_is_type_manuscript(name: str, type_names=()) -> bool:
    """True when a filename IS one of the selected article type's spellings."""
    stem = Path(str(name or "")).stem
    norm = re.sub(r"[^a-z0-9]+", " ", stem.lower()).strip()
    if not norm:
        return False
    for t in type_names:
        t = re.sub(r"[^a-z0-9]+", " ", str(t or "").lower()).strip()
        if not t:
            continue
        if norm == t:
            return True
        if not norm.startswith(t + " "):
            continue
        rest = norm[len(t) + 1:]
        if re.fullmatch(r"(?:v|rev|version|revision|draft)? ?\d{1,3}", rest):
            return True
        # Mirror the pipeline's `_name_is_article_type_manuscript()` suffixes
        # (F64 added final/draft/revised and the content token there). The
        # standalone M19 counter did not, so a renamed article-type manuscript
        # fell through to the cover-letter bound (F31). An old seven-character
        # hex ending is ordinary filename text now.
        if re.fullmatch(r"(?:final|draft|revised|revision)", rest):
            return True
        if re.fullmatch(r"0x[0-9a-f]{12}", rest.replace(" ", "")):
            return True
        if re.fullmatch(r"(?:final|draft|revised) ?0x[0-9a-f]{12}", rest):
            return True
    return False


def is_cover_letter(text: str, name: str = "", type_names=()) -> bool:
    """A cover letter, by filename or opening salutation.

    The selected article type's own manuscript name outranks the salutation:
    a Letter-to-the-Editor manuscript opens "Dear Editor," too. Same order as
    the pipeline's `_is_cover_letter_lines()`.
    """
    if _name_is_type_manuscript(name, type_names):
        return False
    base = str(name or "").replace("\\", "/").rsplit("/", 1)[-1]
    if _COVER_REPLY_RE.search(base):
        return False
    if _COVER_WORD_RE.search(name or ""):
        return True
    # The pipeline's `_is_cover_letter_lines()` accepts the role TOKEN "letter"
    # as well (`letter_to_editor.md`): without it the script counted the whole
    # file as main text while the pipeline measured the persuading part. The
    # tokenizer matches the pipeline's `_document_role_tokens` (camelCase split
    # + non-alphanumeric separator).
    stem = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", Path(base).stem).lower()
    if "letter" in set(re.findall(r"[a-z0-9]+", stem)):
        return True
    for line in (text or "").splitlines()[:12]:
        if COVER_SALUTATION.match(line.strip()):
            return True
    return False


EXTERNAL_FEEDBACK_RE = re.compile(
    r"(?<![a-z])(?:feedbacks?(?:[-_ ]?(?:form|report|letter|comments?|summary|"
    r"to[-_ ]?authors))*|"
    r"(?:referees?|reviewers?)(?:[-_ ]?(?:comments?|reports?|critiques?|forms?))*|"
    r"(?<![a-z_])editors?(?:[-_ ]?(?:comments?|decisions?|reports?|letters?|"
    r"notices?|emails?|critiques?|forms?))|"
    r"editorial|decision[_ \-]*(?:letter|notice|email))(?![a-z])",
    re.I)
# The pipeline's `AUTHORED_REPLY_NAME_RE` is a bare role WORD, so
# `ReviewerResponse.md` and `reviewerresponse.md` are the authors' reply there.
# The science-compound carve-out below still protects `immune_response.md`.
AUTHORED_REPLY_RE = re.compile(
    r"(?:responses?|repl(?:y|ies)|rebuttal|point[-_ ]?by[-_ ]?point)",
    re.I)
# A scientific compound that merely ENDS in a role word is not a reply or a
# feedback file: `dose_response.txt` / `immune_response.md` / `biofeedback_results.txt`
# are real manuscripts and must reach the M19 count.
# The WORD "cover" (and the camelCase "coverLetter"/"plainLetter"), not the
# substring: a bare `"cover" in name` also named `discovery.md`,
# `coverage_table.txt` and `recovered_samples.md` the cover letter (forcing them
# into the submission runs) and masked a reply file whose name merely contains the
# substring. A word starts at the start, after a non-letter, or at a lower->UPPER
# camelCase boundary; it ends at a non-lowercase character.
# An authored REPLY is not a cover letter, whatever else its name contains.
# The pipeline's `_is_cover_letter_lines` has excluded these all along; this
# predicate did not, so a response-to-reviewers package was measured against
# the 300-500-word cover-letter preference (the 2026-10-28 audit's F08).
_COVER_REPLY_RE = re.compile(
    r"response|repl(?:y|ies)|rebuttal|point[\s_-]?by[\s_-]?point|"
    r"decision[\s_-]?(?:letter|notice)|referee|reviewer", re.I)


def is_evidence_path(path: str) -> bool:
    return _is_evidence(path, EXTERNAL_FEEDBACK_RE, AUTHORED_REPLY_RE)


def cover_letter_words(text: str) -> int:
    """Words in the PERSUADING part (salutation, signature, disclosures excluded)."""
    lines = (text or "").splitlines()
    start = 0
    for i, line in enumerate(lines[:12]):
        if COVER_SALUTATION.match(line.strip()):
            start = i + 1
            break
    end = len(lines)
    for i in range(start, len(lines)):
        if COVER_CLOSING.match(lines[i].strip()):
            end = i
            break
    body = [ln for ln in lines[start:end] if not COVER_DISCLOSURE.match(ln.strip())]
    return count_words(" ".join(body))


def _read_regular_text(path: Path, encoding: str, errors: str = "strict") -> str:
    """Text of one regular file, refusing links and special files.

    `Path.read_text()`/`open()` on a FIFO blocks forever before the caller's
    `except OSError` can run, so a planted pipe at the manuscript or
    `--venue-profile` path hung the whole M19 reader. Open once with
    O_NOFOLLOW/O_NONBLOCK and prove the DESCRIPTOR is a regular file (the same
    guard the pipeline's `read_text_bounded` applies).
    """
    fd = None
    try:
        fd = os.open(Path(path), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_NONBLOCK", 0))
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError(f"not a regular file: {path}")
        if st.st_size > MAX_PLAIN_BYTES:
            raise OSError(f"over the {MAX_PLAIN_BYTES // (1024 * 1024)} MiB read "
                          f"budget: {path}")
        chunks = []
        total = 0
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_PLAIN_BYTES:
                raise OSError(f"over the {MAX_PLAIN_BYTES // (1024 * 1024)} MiB read "
                              f"budget: {path}")
            chunks.append(chunk)
        return b"".join(chunks).decode(encoding, errors)
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def _venue_profile_path(value: str) -> Path:
    """The profile FILE a `--venue-profile` argument names.

    The sweep documents show `--venue-profile <id>` (the profile's id, not a
    path). A bare id resolves against the repository's `venue_profiles/` (or the
    current directory's), while an existing path keeps working exactly as
    before: a caller that already passes `venue_profiles/<id>.json` is not
    touched.
    """
    p = Path(str(value)).expanduser()
    if p.is_file():
        return p
    raw = str(value).strip()
    if raw and not raw.lower().endswith(".json") and "/" not in raw and "\\" not in raw:
        # The pipeline lowercases a bare id and resolves it case-insensitively;
        # `--venue-profile NATURE-BIOTECHNOLOGY` must not fail while
        # `load_venue_profile` accepts it.
        for stem in dict.fromkeys((raw, raw.lower())):
            for base in (Path(__file__).resolve().parents[3], Path.cwd()):
                candidate = base / "venue_profiles" / f"{stem}.json"
                if candidate.is_file():
                    return candidate
    return p


def _article_type_id(entry: dict) -> str:
    """The id a raw article-type entry resolves to, exactly as the pipeline does.

    `normalize_venue_profile` derives a missing id from the label
    (`Brief Communication` -> `brief-communication`) and only then falls back
    to `default`; reading only `entry["id"]` skipped a legal first entry and
    inherited the cover-letter rule from a later type.
    """
    if not isinstance(entry, dict):
        return ""
    explicit = str(entry.get("id") or "").strip().lower()
    if explicit:
        return explicit
    slug = re.sub(r"[^a-z0-9]+", "-",
                  str(entry.get("label") or "").strip().lower()).strip("-")
    return slug or "default"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--section", choices=["auto", "whole", "abstract", "main-text", "cover-letter"],
                    default="auto")
    ap.add_argument("--base-abstract", type=int, default=None,
                    help="article-type abstract base for a profile-less use "
                         "(default: no cap)")
    ap.add_argument("--base-main-text", type=int, default=None,
                    help="article-type main-text base for a profile-less use "
                         "(default: no cap)")
    ap.add_argument("--venue-profile", metavar="ID_OR_FILE",
                    help="venue profile id or JSON file (venue_profiles/<id>.json): take the "
                         "abstract/main-text base and margins and the cover-letter preference "
                         "from its article_types table")
    ap.add_argument("--article-type", default=None, metavar="ID",
                    help="which of the profile's article types this submission is (default: the "
                         "profile's default_article_type); a type the profile carries no numbers "
                         "for is counted with no cap instead of borrowing another type's")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    base_abstract, base_main = args.base_abstract, args.base_main_text
    rel_abstract, rel_main = ABSTRACT_RELAXATION, MAIN_TEXT_RELAXATION
    cover_min, cover_max = COVER_LETTER_MIN, COVER_LETTER_MAX
    cover_total_max = COVER_LETTER_TOTAL_MAX
    counting_excludes = None
    counting_from_profile = False
    manuscript_type_names = []
    venue = "(no venue profile: counts only, no cap)"
    if args.venue_profile:
        profile_path = _venue_profile_path(args.venue_profile)
        try:
            profile = json.loads(_read_regular_text(profile_path, "utf-8"))
        except (OSError, ValueError) as e:
            print(f"error: cannot read --venue-profile {args.venue_profile} "
                  f"(resolved {profile_path}): {e}", file=sys.stderr)
            return 2
        # A syntactically valid but schema-invalid profile used to abort the
        # whole M19 run with AttributeError; the pipeline's normalizer rejects
        # it cleanly, and so does this reader (F132).
        if not isinstance(profile, dict):
            print(f"error: --venue-profile {args.venue_profile} must be a JSON object "
                  f"(got {type(profile).__name__})", file=sys.stderr)
            return 2
        # Nested fields are consumed below, so validate their shape here: a
        # scalar `article_types` escaped as TypeError and a truthy non-object
        # `counting.main_text` as AttributeError, both as tracebacks instead of
        # this reader's clean exit-2 refusal (F03).
        _article_types = profile.get("article_types")
        if _article_types is not None and not isinstance(_article_types, list):
            print(f"error: --venue-profile {args.venue_profile} is invalid: "
                  f"`article_types` must be a list (got "
                  f"{type(_article_types).__name__})", file=sys.stderr)
            return 2
        if isinstance(_article_types, list):
            for _i, _entry in enumerate(_article_types):
                if not isinstance(_entry, dict):
                    print(f"error: --venue-profile {args.venue_profile} is invalid: "
                          f"`article_types[{_i}]` must be an object (got "
                          f"{type(_entry).__name__})", file=sys.stderr)
                    return 2
                _entry_counting = _entry.get("counting")
                if _entry_counting is not None and not isinstance(_entry_counting, dict):
                    print(f"error: --venue-profile {args.venue_profile} is invalid: "
                          f"`article_types[{_i}].counting` must be an object (got "
                          f"{type(_entry_counting).__name__})", file=sys.stderr)
                    return 2
                if isinstance(_entry_counting, dict):
                    _entry_main = _entry_counting.get("main_text")
                    if _entry_main is not None and not isinstance(_entry_main, dict):
                        print(f"error: --venue-profile {args.venue_profile} is invalid: "
                              f"`article_types[{_i}].counting.main_text` must be an "
                              f"object (got {type(_entry_main).__name__})",
                              file=sys.stderr)
                        return 2
        _counting = profile.get("counting")
        if _counting is not None and not isinstance(_counting, dict):
            print(f"error: --venue-profile {args.venue_profile} is invalid: "
                  f"`counting` must be an object (got "
                  f"{type(_counting).__name__})", file=sys.stderr)
            return 2
        if isinstance(_counting, dict):
            _main_text = _counting.get("main_text")
            if _main_text is not None and not isinstance(_main_text, dict):
                print(f"error: --venue-profile {args.venue_profile} is invalid: "
                      f"`counting.main_text` must be an object (got "
                      f"{type(_main_text).__name__})", file=sys.stderr)
                return 2
        # The profile's article_types table is authoritative; a profile written in
        # the older single-type shape (top-level length_limits) is read as one
        # entry, and a type that carries no numbers keeps cap: null.
        types = (profile or {}).get("article_types") or []
        type_id = str(args.article_type or (profile or {}).get("default_article_type")
                      or "").strip().lower()
        if types and not type_id:
            # Mirror the pipeline's own rule (normalize_venue_profile):
            # `default_article_type or clean_types[0]["id"]` -- with no
            # --article-type and no default, the FIRST type is the default. The
            # loop below matched every candidate on `not type_id` and broke on
            # none, so the LAST type won silently: an arbitrary type's caps were
            # applied to the submission (110/1875 where the profile meant
            # 150/3000) with no hint in the output.
            first = next((c for c in types
                          if isinstance(c, dict) and _article_type_id(c)), None)
            if first is not None:
                type_id = _article_type_id(first)
        entry = None
        if types:
            for candidate in types:
                if not isinstance(candidate, dict):
                    continue
                cid = _article_type_id(candidate)
                if cid and (not type_id or cid == type_id):
                    entry = candidate
                    if cid == type_id:
                        break
            if entry is None:
                known = ", ".join(_article_type_id(c) for c in types
                                  if isinstance(c, dict))
                print(f"error: --article-type {args.article_type!r} is not one of this venue "
                      f"profile's types ({known})", file=sys.stderr)
                return 2
            type_id = _article_type_id(entry) or type_id or "default"
        venue = str((profile or {}).get("id") or args.venue_profile)
        if types:
            venue += f" [{entry.get('label') or type_id}]"
        manuscript_type_names = [x for x in
                                 ((entry or {}).get("label"), type_id) if x]
        limits = ((entry or {}).get("length_limits")
                  if types else (profile or {}).get("length_limits")) or {}
        if not isinstance(limits, dict):
            print(f"error: --venue-profile {args.venue_profile} has a non-object "
                  f"`length_limits` ({type(limits).__name__})", file=sys.stderr)
            return 2
        if types:
            # The pipeline copies a venue-level length_limits block into the
            # DEFAULT type's missing/null abstract/main-text slots
            # (normalize_venue_profile). Without the same fallback this tool
            # reported "no cap" for a profile the pipeline enforces (F088).
            _default_id = str((profile or {}).get("default_article_type")
                              or "").strip().lower()
            if not _default_id:
                _first = next((c for c in types
                               if isinstance(c, dict) and _article_type_id(c)), None)
                _default_id = _article_type_id(_first) if _first is not None else ""
            if type_id == _default_id:
                _venue_limits = (profile or {}).get("length_limits") or {}
                if isinstance(_venue_limits, dict):
                    limits = dict(limits) if isinstance(limits, dict) else {}
                    for _key in ("abstract", "main_text"):
                        _val = limits.get(_key)
                        _empty = (_key not in limits) or _val is None or (
                            isinstance(_val, dict) and _val.get("base") is None
                            and _val.get("relaxation") is None)
                        if _empty and _key in _venue_limits:
                            limits[_key] = _venue_limits[_key]

        def _limit(key, default_base, default_relaxation):
            spec = limits.get(key)
            if isinstance(spec, (int, float)) and not isinstance(spec, bool):
                # The profile loader's bare-number shorthand: a number means
                # base=N with relaxation=1.0. Reading only dicts reported no cap
                # for a legal profile the pipeline enforced.
                return float(spec), 1.0
            if not isinstance(spec, dict) or "base" not in spec or "relaxation" not in spec:
                # The profile was loaded and this type states no USABLE number
                # for the section (absent, null, an empty block, or an unpaired
                # base): never borrow the built-in default or another type's cap
                # (the pipeline reports cap: null for the same profile and its
                # validator requires base+relaxation together).
                return None, None
            base = spec.get("base", default_base)
            relaxation = spec.get("relaxation", default_relaxation)
            if base is None or relaxation is None:
                return None, None           # the profile carries no number here
            try:
                return float(base), float(relaxation)
            except (TypeError, ValueError):
                # A hand-edited profile can carry `"base": "abc"`. The tool's
                # contract is a clean row with no cap, not a float() traceback
                # out of the middle of the count.
                print(f"warning: venue profile {args.venue_profile!r} has a "
                      f"non-numeric {key!r} length limit; reporting no cap",
                      file=sys.stderr)
                return None, None

        if limits.get("abstract") is not None or limits.get("main_text") is not None:
            base_abstract, rel_abstract = _limit("abstract", base_abstract, rel_abstract)
            base_main, rel_main = _limit("main_text", base_main, rel_main)
        else:
            base_abstract = base_main = rel_abstract = rel_main = None
        cover_stated = isinstance(limits.get("cover_letter"), dict)
        # A stated cover_letter block is authoritative even when it carries only
        # ONE side: `{"max": 200}` means "at most 200 words" (README), so the
        # missing side must stay None rather than inherit the built-in 300/500
        # range (which produced "300-200 words" and a false OUTSIDE-PREFERENCE).
        cover_configured = cover_stated
        cover = limits.get("cover_letter") or {}
        if not cover_stated and types:
            # The cover-letter preference is venue-wide: a type that states NO
            # cover_letter block at all inherits the default type's, exactly as
            # the pipeline does. An explicit block with null min/max MEANS
            # "none" (venue_profiles/README.md), so it is not inherited.
            default_id = str((profile or {}).get("default_article_type") or "").strip().lower()
            if not default_id:
                # The pipeline's normalizer fills `default_article_type` with
                # the FIRST type when the raw file omits it, deriving a missing
                # id from that entry's label; this tool reads the raw file, so
                # it must apply the same fallback instead of silently using the
                # built-in preference (or skipping an id-less first entry).
                first = next((c for c in types if isinstance(c, dict)), None)
                default_id = _article_type_id(first) if first is not None else ""
            for candidate in types:
                if isinstance(candidate, dict) and \
                        _article_type_id(candidate) == default_id:
                    block = (candidate.get("length_limits") or {}).get("cover_letter")
                    cover = block or cover
                    if isinstance(block, dict):
                        cover_configured = True
                    break
            if not cover_configured:
                # The venue-level block is the LAST fallback in the pipeline's
                # VenueProfile.length_limits (type -> default type -> venue), so
                # a profile that carries an article_types table AND a venue-wide
                # cover_letter preference is bounded by that block, never by the
                # built-in 300-500 preference. Without this fallback the two M19
                # readers disagreed about the same profile.
                venue_block = (profile or {}).get("length_limits") or {}
                block = (venue_block.get("cover_letter")
                         if isinstance(venue_block, dict) else None)
                if isinstance(block, dict):
                    cover = block
                    cover_configured = True
        if cover and not isinstance(cover, dict):
            print(f"error: --venue-profile {args.venue_profile} has a non-object "
                  f"`cover_letter` ({type(cover).__name__}); the documented form is "
                  f"an object with min/max", file=sys.stderr)
            return 2

        def _profile_number(value, key):
            """A profile's numeric limit, or None (with a warning) when malformed."""
            if value is None:
                return None
            try:
                number = float(value)
            except (TypeError, ValueError):
                print(f"warning: venue profile {args.venue_profile!r} has a "
                      f"non-numeric {key!r} cover-letter limit; reporting no "
                      f"cap", file=sys.stderr)
                return None
            return int(number) if number.is_integer() else number

        if cover_configured:
            # The block is authoritative: an absent (or null) side means "no
            # bound on this side", not the built-in 300/500 default.
            cover_min = _profile_number(cover.get("min"), "cover_letter.min")
            cover_max = _profile_number(cover.get("max"), "cover_letter.max")
        else:
            cover_min = _profile_number(cover.get("min", cover_min), "cover_letter.min")
            cover_max = _profile_number(cover.get("max", cover_max), "cover_letter.max")
        # A profile is authoritative: an absent total_max MEANS "no TOTAL cap"
        # (the pipeline's rule). The no-profile path has no built-in cap either,
        # so the total count is reported without one.
        cover_total_max = (_profile_number(cover.get("total_max"), "cover_letter.total_max")
                           if args.venue_profile else None)
        if not limits:
            print(f"note: {args.venue_profile} carries no numbers for "
                  f"{type_id or 'its default type'}; reporting counts with no cap",
                  file=sys.stderr)
        # The MAIN-TEXT COUNTING CONVENTION is profile data too: the selected
        # article type's own block wins, else the venue's, else the pipeline
        # default. An explicit empty list means "nothing is excluded".
        counting = (entry or {}).get("counting") if types else None
        if counting is None:
            counting = (profile or {}).get("counting")
        if isinstance(counting, dict):
            spec = counting.get("main_text") or {}
            counting_from_profile = True
            if isinstance(spec.get("excludes"), list):
                counting_excludes = [str(kind).strip().lower().replace("_", "-")
                                     for kind in spec["excludes"] if str(kind).strip()]
            else:
                # A profile that states a counting block without a main_text
                # excludes list records no convention: every section is counted.
                counting_excludes = []
        elif args.venue_profile:
            # The profile was PASSED but states no counting block. The pipeline
            # counts every section in that case; falling back to the NBT
            # default made the two counters disagree (F028).
            counting_excludes = []
    try:
        caps = {"abstract": (lenient_cap(base_abstract, rel_abstract)
                             if base_abstract is not None and rel_abstract is not None else None),
                "main text": (lenient_cap(base_main, rel_main)
                              if base_main is not None and rel_main is not None else None)}
    except (OverflowError, ValueError) as exc:
        # `float(base)` for a 400-digit --base-abstract raised OverflowError out
        # of math.floor() after argument parsing: a traceback instead of the
        # tool's named refusal (F18).
        print(f"error: the base word count is too large to relax ({exc}); "
              f"pass a realistic --base-abstract/--base-main-text", file=sys.stderr)
        return 2
    if cover_min is not None and cover_max is not None:
        cover_pref = f"the {cover_min}-{cover_max}-word range"
    elif cover_max is not None:
        cover_pref = f"at most {cover_max} words"
    elif cover_min is not None:
        cover_pref = f"at least {cover_min} words"
    else:
        cover_pref = ""
    cover_pref_note = (
        f"persuading part only; {cover_pref} is the user's preference, not a venue limit"
        if cover_pref else
        "persuading part only; this venue profile configures no cover-letter preference")
    cover_total_note = (
        f"TOTAL content (salutation, body, disclosures and signature); the "
        f"{cover_total_max}-word cap is the operator's default, not a venue limit"
        if cover_total_max is not None else
        "TOTAL content; no operator cap configured")
    out, failed = [], False
    for name in args.files:
        p = Path(name)
        # Refuse ANY special file before dispatching on its extension: a FIFO
        # named `.docx` would otherwise block inside the ZIP reader, so the
        # text-only guard below is not enough (F01).
        try:
            if not stat.S_ISREG(os.lstat(p).st_mode):
                print(f"error: {name} is not a regular file", file=sys.stderr)
                failed = True
                continue
        except OSError as e:
            print(f"error: cannot read {name}: {e}", file=sys.stderr)
            failed = True
            continue
        if is_evidence_path(name):
            print(f"error: {name} is raw-data EVIDENCE (or editors'/reviewers' feedback), "
                  f"not a submission document — it is never counted against an "
                  f"abstract/main-text/cover-letter limit", file=sys.stderr)
            failed = True
            continue
        ext = p.suffix.lower()
        _lname = p.name.lower()
        is_tex = ext in TEX_EXTS or _lname.endswith(CONVERTED_TEX_SUFFIXES)
        if ext == ".docx":
            # A DOCX is a ZIP: reading it as UTF-8 text counted replacement
            # characters as words (F06). Extract the visible paragraphs, and
            # refuse an unparseable package rather than inventing a count. A
            # venue that excludes table CONTENTS must not see cell paragraphs.
            text = docx_paragraph_text(
                p, include_tables=not counting_excludes
                or "table-contents" not in counting_excludes)
            if text is None:
                print(f"error: cannot parse {name} as a DOCX package", file=sys.stderr)
                failed = True
                continue
        elif ext in BINARY_DOCUMENT_EXTS:
            print(f"error: {name} is a binary document ({ext}); convert it to text "
                  f"or DOCX first -- counting its bytes is meaningless", file=sys.stderr)
            failed = True
            continue
        else:
            try:
                # utf-8-sig: a Windows-authored manuscript can start with a UTF-8
                # BOM; read as plain utf-8 it turns the first line into
                # "\ufeffAbstract" and the abstract heading is never seen.
                # The helper (not Path.read_text) refuses a FIFO instead of
                # blocking inside open().
                text = _read_regular_text(p, "utf-8-sig", "replace")
                text = _FIELD_MARKER_RE.sub("", text)
            except OSError as e:
                print(f"error: cannot read {name}: {e}", file=sys.stderr)
                failed = True
                continue
            if _lname.endswith(CONVERTED_DOC_SUFFIXES):
                # A converted Word corpus file carries the converter's part
                # markers and the header/footer text; neither is counted prose.
                text = strip_converted_page_furniture(text)
            if ext in (".md", ".markdown"):
                text = strip_markdown_nonprose(text)
        if is_tex:
            # A multi-file manuscript's body lives in the children; counting
            # the master alone reported 1-2 words (F06).
            text = _tex_expand_includes(text, p.parent, source=p)
            lines, abstract_end, caption_lines = tex_lines(text)
            prepared = "\n".join(lines)
            # The cover-letter rows must count the SAME representation as the
            # abstract/main-text rows: the raw LaTeX source counts
            # `\documentclass`/`\textbf{}`/comments as words and over-reports a
            # compliant letter (F52).
            count_text = prepared
            rows = ([("whole file", count_words(prepared),
                      "the whole file (requested with --section whole)")]
                    if args.section == "whole"
                    else sections(prepared, abstract_end=abstract_end,
                                  caption_lines=caption_lines,
                                  excludes=counting_excludes))
        else:
            count_text = text
            prepared = text
            rows = ([("whole file", count_words(text),
                      "the whole file (requested with --section whole)")]
                    if args.section == "whole"
                    else sections(text, excludes=counting_excludes))
        if (args.section in ("auto", "cover-letter")) and is_cover_letter(
                text, p.name, manuscript_type_names):
            rows = [("cover letter", cover_letter_words(count_text),
                     cover_pref_note),
                    ("cover letter total", count_words(count_text), cover_total_note)]
        elif args.section == "cover-letter":
            # Never answer a cover-letter request with silence: an empty rows
            # list is indistinguishable from a crashed/ignored run.
            rows = [("not a cover letter", count_words(text),
                     "no salutation and no 'cover' in the filename; the cover-letter word "
                     "check does not apply -- counted the whole file")]
        keep = []
        for section, words, note in rows:
            if args.section == "whole" and section != "whole file":
                continue
            if args.section == "abstract" and section != "abstract":
                continue
            if args.section == "main-text" and section != "main text":
                continue
            cap = caps.get(section)
            row = {"file": str(p), "section": section, "words": words, "cap": cap,
                   "over_limit": bool(cap and words > cap), "note": note}
            if section == "cover letter":
                row["min"] = cover_min
                row["max"] = cover_max
                row["within_preference"] = ((cover_min is None or words >= cover_min)
                                            and (cover_max is None or words <= cover_max))
                row["over_limit"] = False                 # the preference is not a cap
            if section == "cover letter total":
                row["total_max"] = cover_total_max
                row["over_limit"] = bool(cover_total_max and words > cover_total_max)
            keep.append(row)
        if not keep and args.section in ("abstract", "main-text"):
            # The principle the cover-letter branch above already honours: an
            # empty rows list is indistinguishable from a crashed or ignored run.
            # A document with no abstract / no main-text shape answered with
            # NOTHING (stdout and JSON both silent, exit 0), which an M19 sweep
            # reads as "not checked" -- a missing data point, not a clean one.
            # Count the same PROSE the auto path counts: for LaTeX that is the
            # `tex_lines`-prepared text (the preamble is not prose), not the raw
            # source `_strip_latex` still carries command arguments from.
            whole = count_words(prepared)
            keep.append({"file": str(p), "section": f"no {args.section} section detected",
                         "words": whole, "cap": None, "over_limit": False,
                         "note": f"no {args.section} shape was detected in this document; the "
                                 f"whole file was counted instead ({whole} words)"})
        out.extend(keep)
    if args.json:
        print(json.dumps({"caps": caps,
                          "counting": {"main_text": {
                              "excludes": list(DEFAULT_MAIN_TEXT_EXCLUDES if counting_excludes
                                               is None else counting_excludes),
                              # Only when NO profile was given: name the default
                              # as the TOOL's, not a venue rule (AGENTS rule 3).
                              "source": ("the counter's own default (no --venue-profile "
                                         "given); the pipeline always passes the resolved "
                                         "profile" if counting_excludes is None else
                                         ("venue profile counting block"
                                          if counting_from_profile else
                                          "the profile states no counting convention; "
                                          "every section is counted"))}},
                          "rows": out}, indent=2))
    else:
        _cap_bits = []
        if caps["abstract"] is not None:
            _cap_bits.append(f"abstract <= {caps['abstract']} words")
        if caps["main text"] is not None:
            _cap_bits.append(f"main text <= {caps['main text']} words")
        cap_text = (", ".join(_cap_bits) if _cap_bits
                    else "no abstract/main-text cap configured (counts recorded)")
        _cov = (f"{cover_min}-{cover_max} words" if cover_min is not None and cover_max is not None
                else f"at most {cover_max} words" if cover_min is None and cover_max is not None
                else f"at least {cover_min} words" if cover_min is not None else "")
        counting_note = ""
        if counting_excludes is not None \
                and set(counting_excludes) != set(DEFAULT_MAIN_TEXT_EXCLUDES):
            inside = [kind for kind in ("abstract", "methods", "references", "figure-legends")
                      if kind not in counting_excludes]
            if inside:
                counting_note = ("; main text counted with "
                                 + ", ".join(kind.replace("-", " ") for kind in inside)
                                 + " inside")
        print(f"venue: {venue}; caps: {cap_text}; cover letter "
              + (f"{_cov} in the persuading part (user preference)" if _cov
                 else "no preference configured")
              + (f"; TOTAL content <= {cover_total_max} words (operator cap)"
                 if cover_total_max is not None else "")
              + " -- words = non-space runs, newline = space"
              + counting_note)
        for r in out:
            mark = ("OUTSIDE-PREFERENCE" if r["section"] == "cover letter"
                    and not r.get("within_preference") else
                    "OVER" if r["over_limit"] else "ok")
            cap = f" cap={r['cap']}" if r["cap"] else ""
            note = f"  [{r['note']}]" if r["note"] else ""
            print(f"{r['file']} | {r['section']}: {r['words']} words{cap} -> {mark}{note}")
    if args.section == "cover-letter" and not any(r["section"] == "cover letter" for r in out):
        print("note: no cover letter detected in the requested file(s); --section cover-letter "
              "reported each file as 'not a cover letter' instead of an empty result",
              file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
