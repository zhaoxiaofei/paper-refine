#!/usr/bin/env python3
r"""extract_citations.py — M2 citation ↔ reference-list sweep.

Enumerates every in-text citation call-out (numeric [1] / [1,2] / [1-3] and
author-year "(Smith et al., 2019)", "Smith et al. (2019)", "Smith and Jones
2019"), every LaTeX `\cite`-family key and every reference-list entry
(numbered, unnumbered, `\bibitem` and `.bib`), then compares them. One row per
reference entry AND per call-out occurrence in the artifact:

  OUT/artifacts/M2_citations.md / .json

Checks derivable from the artifact: cited-but-not-listed (orphan call-out),
listed-but-never-cited (uncited entry), duplicate entries within one list,
misordered numeric call-outs within one document, and suspect/nonexistent
reference candidates (flag, never guess).

Each file that carries its own numbered list is its own numbering space:
orphans, uncited entries, duplicates and order violations are computed per
document, never merged across documents (a cover letter citing [5] while the
manuscript starts at [1] is not an ordering defect).

LaTeX sources (`*.tex.txt`/`*.ltx.txt` in the corpus) cite by KEY, so the key
space of `\cite{a,b}` / `\citep[see][p. 3]{a}` is compared against this
document's own `\bibitem{a}` entries and the package's `.bib` entries; a
`\nocite{a}` counts as cited without being an in-text call-out. `%` comments
and verbatim bodies never contribute a key. When the corpus carries `\cite`
call-outs but no key list at all, the artifact says the check is UNRESOLVED
instead of printing an empty "orphans: none" (the reference list is simply not
in the corpus).

stdlib-only. Usage:
  python extract_citations.py --work ./guided_review/work [--out ./guided_review]
"""
import argparse
import json
import os
import stat
import posixpath
import re
import sys
import tempfile
from collections import Counter, defaultdict

from pathlib import Path

# Allow direct execution and import by filename.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from evidence_names import (EVIDENCE_DIRNAMES,
                                is_evidence as _is_evidence,
                                _COVER_WORD_RE)
finally:
    sys.path.pop(0)

# Role words are NAME TOKENS, not substrings: a manuscript named
# `immune_response.md` or `biofeedback_results.txt` is real prose, while a role
# word preceded by a role qualifier (`reviewer_response`, `author_feedback`)
# still names the authors' reply / the editors' letter.
_NON_MANUSCRIPT_RE = re.compile(
    r"(?<![a-z])(?:feedbacks?(?:[-_ ]?(?:form|report|letter|comments?|summary|"
    r"to[-_ ]?authors))*|"
    r"(?:referees?|reviewers?)(?:[-_ ]?(?:comments?|reports?|critiques?|forms?))*|"
    r"(?<![a-z_])editors?(?:[-_ ]?(?:comments?|decisions?|reports?|letters?|"
    r"notices?|emails?|critiques?|forms?))|"
    r"editorial|decision[_ \-]*(?:letter|notice|email))(?![a-z])", re.I)
# The pipeline's `AUTHORED_REPLY_NAME_RE` is a bare role WORD, so
# `ReviewerResponse.md` and `reviewerresponse.md` are the authors' reply there.
# The boundary form here missed both and swept reviewer prose as the manuscript.
# The science-compound carve-out below still protects `immune_response.md`.
_REPLY_RE = re.compile(
    r"(?:responses?|repl(?:y|ies)|rebuttal|point[-_ ]?by[-_ ]?point)",
    re.I)
# The science-compound carve-out is the SHARED default in evidence_names.py:
# a local copy here made treatment_response.md prose for M2/M8 but evidence for
# M1/M4/M26 on the same corpus.
# The supplement role is a WORD too: the old `"supp" in f` swept `support.docx`
# and `suppress.md` as supplementary text, exactly the files the pipeline keeps
# as main text. `supp`, `suppl`, `supplement*` and `supplementary` still match.
SUPP_ROLE_RE = re.compile(
    r"(?<![a-z])supp(?:l(?:ement\w*)?|lement\w*)?(?![a-z])"
    r"|extended_?data|appendix", re.I)
# The reference-role file names: "ref", "refs", "references", "ref-list",
# "cnb-26-4-refs" -- the SAME word-boundary rule convert_corpus.py's role
# guesser uses. Deliberately not a bare "ref" PREFIX: `refined_draft.txt` and
# `refresh_log.txt` are not bibliographies.
REF_ROLE_RE = re.compile(r"\brefs?\b|\breferences?\b")


def is_non_manuscript(name: str) -> bool:
    return _is_evidence(name, _NON_MANUSCRIPT_RE, _REPLY_RE)


# The OOXML marker parser accepts an en/em dash as a range separator; an em
# dash citation was invisible to this sweep and fabricated orphan rows.
NUM_CIT_RE = re.compile(r"\[(\d{1,4}(?:\s*[,;–—-]\s*\d{1,4})*)\]")
# A surname may be preceded by lowercase nobiliary particles. The old pattern
# started every author alternative with `[A-Z]`, so `(van der Waals et al.,
# 2019)` matched only `Waals et al., 2019`: the call-out was recorded under the
# wrong surname and the reference entry (which starts `van der Waals ...`)
# never matched it (F50).
_AY_PARTICLES = ("van", "von", "der", "den", "de", "del", "della", "di", "da",
                 "la", "le", "du", "des", "dos", "ten", "ter", "zu")
# A surname's first letter need not be ASCII uppercase: Åberg, Émile, Öztürk.
# `[^\W\d_a-z]` is a Unicode letter that is not a lowercase ASCII letter; it
# still accepts non-ASCII LOWERCASE letters, so the real case test is applied
# to each match by `ay_name_case_ok` (R09).
_AY_NAME = (r"(?:(?:" + "|".join(_AY_PARTICLES) + r")\s+)*"
            r"[^\W\d_a-z][^\W\d_]*(?:['\-][^\W\d_]+)*")
AY_CIT_RE = re.compile(
    r"(?P<a1>" + _AY_NAME + r")\s+et al\.?\s*,?\s*\(?(?P<y1>(?:1[5-9]|20)\d{2}[a-z]?)\)?"
    r"|(?P<a2>" + _AY_NAME + r")\s+(?:and|&)\s+(?P<a2b>" + _AY_NAME +
    r")\s*,?\s*\(?(?P<y2>(?:1[5-9]|20)\d{2}[a-z]?)\)?"
    r"|\((?P<a3>" + _AY_NAME + r")(?:\s+(?:et al\.?|and|&)\s+"
    r"(?P<a3b>" + _AY_NAME + r"))?\s*,\s*"
    r"(?P<y3>(?:1[5-9]|20)\d{2}[a-z]?)\)"
    r"|(?P<a4>" + _AY_NAME + r")\s+\((?P<y4>(?:1[5-9]|20)\d{2}[a-z]?)\)")
# A parenthetical cluster `(Smith, 2019; Jones, 2020)` is two author-year
# call-outs. The single-author branch above requires the closing parenthesis
# directly after the year, so the cluster produced no rows at all. Each item
# accepts the same author forms as AY_CIT_RE (`et al.`, `and`/`&`); a
# single-author pair grammar dropped the first item of a mixed cluster (R10).
_AY_CLUSTER_PAIR = (_AY_NAME + r"(?:\s+et al\.?)?"
                    r"(?:\s+(?:and|&)\s+" + _AY_NAME + r")?"
                    r"\s*,\s*((?:1[5-9]|20)\d{2}[a-z]?)")
AY_CLUSTER_RE = re.compile(
    r"\(" + _AY_CLUSTER_PAIR + r"(?:\s*;\s*" + _AY_CLUSTER_PAIR + r")+\)")
_AY_CLUSTER_ITEM_RE = re.compile(
    r"(?P<a>" + _AY_NAME + r")(?:\s+et al\.?)?"
    r"(?:\s+(?:and|&)\s+(?P<a2>" + _AY_NAME + r"))?"
    r"\s*,\s*(?P<y>(?:1[5-9]|20)\d{2}[a-z]?)")
# a bracketed number right after these words is a measurement interval, not a citation
SUSPECT_PRECEDERS = re.compile(
    r"(?:interval|range|between|cut-?off|threshold|score|coordinate|temperature|"
    r"duration|period|dose|concentration|voltage|pressure|radius|band|window|"
    r"percentile|quartile|value|level|age|cycle|time|hour|day|week|month|year|"
    r"size|length|width|volume|mass|weight|height|area|depth|distance|speed|"
    r"unit|replicate|ratio|fold|bound|limit|baseline|score)s?"
    r"\s*(?:of|is|was|:|=|are|were)?\s*$", re.I)
# The closing parenthesis is a numbering style several journals use, and the
# call-out pattern two pages below already accepts it (NUM_ENTRY_RE's
# `[\].)]`). Without it a `1) Smith J. Nature 2019.` list parsed to ZERO
# entries, so the orphan/uncited/duplicate checks silently fell back to the
# cross-file union and the M2 inventory was wrong for that style.
# A bracket may be omitted, and a following non-digit may be glued to the
# number ("[1]Smith"); a DIGIT after the separator is a decimal, not a new
# entry ("12.5 mg was given" is not reference 12).
REF_ENTRY_RE = re.compile(r"^\s*[\[(]?(\d{1,4})[\].)](?!\d)\s*(.*)$")
BIB_ENTRY_RE = re.compile(
    r"@(?!(?:comment|string|preamble)\b)\w+\s*[{(]\s*([^,]+),", re.I)
# LaTeX: the call-out is a KEY inside a \cite-family macro (`\cite`, `\citep`,
# `\citet`, `\citealp`, `\textcite`, `\parencite`, `\autocite`, `\nocite`, ...),
# the list entry is a `\bibitem[...]{key}`. Without these, a .tex submission
# reported zero call-outs and a clean "orphans: none" for a document that cites
# every sentence.
# Only real citation macros. A bare `*cite*` name also matched `\citestyle`
# and `\citetext`, inventing call-outs whose key was a style name or text.
TEX_CITE_RE = re.compile(
    r"\\(?P<macro>(?i:cite|citep|citet|citealt|citealp|citeauthor|citeyear|"
    r"citeyearpar|citenum|citeurl|nocite|textcite|parencite|autocite|"
    r"footcite|footfullcite|smartcite|supercite|fullcite|notecite|citeA|citeN|"
    r"cites|parencites|textcites|autocites|footcites|smartcites|supercites|"
    r"fullcites|notecites|citeAs|citeNs))\*?"
    r"(?:\s*\[[^\]]*\]){0,3}\s*\{(?P<keys>[^{}]*)\}"
    r"(?:(?:\s*\[[^\]]*\]){0,3}\s*\{[^{}]*\})*")
# Only the BibLaTeX MULTICITE macros take several brace arguments. Repeating
# the brace argument for every macro made `\cite{a} {Figure 1}` report a second
# call-out with key `Figure 1`, a phantom orphan (R04).
TEX_MULTICITE_MACROS = frozenset((
    "cites", "parencites", "textcites", "autocites", "footcites", "smartcites",
    "supercites", "fullcites", "notecites", "citeas", "citens"))
TEX_BIBITEM_RE = re.compile(r"\\bibitem\s*(?:\[[^\]]*\])?\s*\{(?P<key>[^{}]+)\}")
TEX_BEGIN_VERBATIM_RE = re.compile(
    r"\\begin\{(?P<env>verbatim|lstlisting|minted|Verbatim|comment)\}")
# `\verb|...|` / `\lstinline!...!` is an inline code sample, not manuscript
# content: a `\cite{ghost}` inside one became a real orphan call-out.
TEX_INLINE_VERB_RE = re.compile(
    r"\\(?:verb|lstinline)\*?(?P<d>[^\sA-Za-z])(?P<body>.*?)(?P=d)")


def strip_tex_comment(line: str) -> str:
    """`line` up to its first unescaped `%` (the escape pair kept)."""
    out, i = [], 0
    while i < len(line):
        if line[i] == "\\" and i + 1 < len(line):
            out.append(line[i:i + 2])
            i += 2
            continue
        if line[i] == "%":
            break
        out.append(line[i])
        i += 1
    return "".join(out)


def latex_source_text(text: str) -> str:
    """The compilable part of a LaTeX source (line count preserved).

    A `%` comment (any unescaped `%` to the end of the line) and a verbatim
    body are not manuscript text: a commented-out `\\cite{old}` must not enter
    the key space and a verbatim sample must not become an orphan call-out.
    Every line is replaced in place, so the reported line numbers stay the
    source's own.
    """
    kept, in_verbatim, ended = [], None, False
    for line in text.split("\n"):
        if ended:
            kept.append("")
            continue
        if in_verbatim is not None:
            if ("\\end{%s}" % in_verbatim) in line:
                in_verbatim = None
            kept.append("")
            continue
        # Inline verbatim is not source content. Blank it BEFORE the comment
        # scan, because a `%` inside the sample is still sample text.
        line = TEX_INLINE_VERB_RE.sub("", line)
        # Strip the comment BEFORE looking for the environment fence: a
        # commented-out `% \begin{verbatim}` used to blank the rest of the file.
        line = strip_tex_comment(line)
        # TeX stops reading the file at \endinput; text after it (including the
        # rest of that line) is never compiled.
        endinput = re.search(r"\\endinput\b", line)
        if endinput:
            kept.append(line[:endinput.start()])
            ended = True
            continue
        m = TEX_BEGIN_VERBATIM_RE.search(line)
        if m:
            # A one-line `\begin{verbatim}...\end{verbatim}` closes on the
            # SAME line; leaving the scanner in verbatim mode dropped every
            # citation after it until a later end marker.
            end = re.search(r"\\end\{" + re.escape(m.group("env")) + r"\}",
                            line[m.end():])
            if end:
                kept.append(line[: m.start()] + line[m.end() + end.end():])
            else:
                in_verbatim = m.group("env")
                kept.append(line[: m.start()])
            continue
        kept.append(line)
    return "\n".join(kept)

REF_HEAD_RE = re.compile(
    r"^\s*(?:"
    # LaTeX head forms (F269): without these a \bibitem's "Smith et al. 2019"
    # became a phantom M2 author-year call-out.
    r"\\(?:section|subsection|chapter)\*?\s*\{\s*(?:references?|bibliography)\s*\}\s*(?:\\label\{[^{}]*\})?"
    r"|\\begin\{thebibliography\}"
    r"|\\(?:bibliography|printbibliography)\b.*"
    # Plain/Markdown heading, optionally ATX and optionally emphasised.
    r"|(?:#{1,6}\s*)?(?:\*{1,2}|_{1,2})?\s*(?:\d+(?:\.\d+)*[.)]?\s*)?"
    r"(?:references?|bibliography|reference\s+list|literature\s+cited)"
    r"\s*(?:\*{1,2}|_{1,2})?\s*[:.\u2014\u2013-]?\s*"
    r")\s*(?:%.*)?$", re.I)
# A LaTeX reference region also ends at the closing environment or the next
# sectioning command.
REF_TEX_END_RE = re.compile(
    r"^\s*(?:\\end\{thebibliography\}|\\(?:section|subsection|chapter)\*?\s*\{)",
    re.I)
STOP_SECTION_RE = re.compile(
    r"^\s*(?:#{1,6}\s+)?(?:\d+(?:\.\d+)*[.)]?\s*)?"
    r"(?:figure\s+legends?|figures?|table\s+legends?|tables?|"
    r"supplementary(?:\s+\w+)?|extended\s+data(?:\s+\w+)?|methods?|materials\s+and\s+methods|"
    r"experimental\s+procedures|results?|discussion|conclusions?|introduction|background|"
    r"abstract|acknowledge?ments?|author\s+contributions?|competing\s+interests?|"
    r"conflicts?\s+of\s+interest|data\s+availability|code\s+availability|funding|"
    r"ethics(?:\s+statement)?|appendix|list\s+of\s+(?:figures|tables))\s*:?\s*$", re.I)
MD_HEADING_RE = re.compile(r"^\s*#{1,6}\s+\S")
# captions carry a separator after the label; "Fig. 1 shows …" is prose
CAP_SEP = r"[.:|–—,](?:\s*\S|\s*$)"
FIG_CAPTION_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:extended\s+data|supplementary\s+)?fig(?:ure)?s?\.?\s*"
    r"(?:s\d+|\d+[a-z]?)\s*" + CAP_SEP, re.I)
TABLE_CAPTION_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:extended\s+data|supplementary\s+)?tables?\.?\s*"
    r"(?:s\d+|\d+[a-z]?)\s*" + CAP_SEP, re.I)
# A bracketed label may be glued to its entry (`[1]Smith`); a bare ordinal
# still needs whitespace, or a decimal-leading prose sentence (`3.5-fold ...`)
# reads as a numbered entry and extends the reference region (R01).
NUM_ENTRY_RE = re.compile(r"^\s*(?:[\[(]\d{1,3}[\].)]\s*|\d{1,3}[.)\]]\s+)")
BULLET_ENTRY_RE = re.compile(r"^\s*[-*•]\s+\S")
YEAR_RE = re.compile(r"\b(?:1[5-9]|20)\d{2}[a-z]?\b")
ENTRY_HINT_RE = re.compile(
    r"(\bdoi\b|https?://|arxiv|biorxiv|medrxiv|preprint|\bet al\.?\b|\bpp?\.\s*\d+)", re.I)
AUTHOR_START_RE = re.compile(r"^\s*[A-Z][A-Za-z'\-]+,\s*(?:[A-Z]\.|[A-Z][a-z]+)")
# tail of a wrapped entry: "Nature. 2019;570:1-9." / "Science 2020;11:20-30."
JOURNAL_TAIL_RE = re.compile(r"^[A-Z][A-Za-z&.\s]{2,40}[.,;:]?\s*\(?(?:19|20)\d{2}\b")
# A new entry can start with a lowercase nobiliary particle ("van der Waals,
# J. (2020). ..."), which the wrapped-entry rule below used to read as a
# continuation of the previous entry and silently dropped (F114).
NOBILIARY_ENTRY_RE = re.compile(
    r"^(?:van|von|de|del|della|der|den|da|di|du|le|la|dos|das)\b"
    r"[^()]{0,80}\((?:19|20)\d{2}\)")


# A reference entry's author block: "Smith J.", "Smith JA,", "Smith, J.".
# A bare capitalised word is not enough -- "In 2020 ..." starts a sentence too.
_ENTRY_AUTHOR_RE = re.compile(
    r"^\s*[A-Z][A-Za-z'\-]+(?:\s+[A-Z]{1,3}[,.]|\s+[A-Z]\.|\s*,\s*(?:[A-Z]\.|[A-Z][a-z]+))")


def looks_like_reference_entry(s):
    if NUM_ENTRY_RE.match(s) or BULLET_ENTRY_RE.match(s):
        return True
    # A lowercase nobiliary particle starts a real entry ("van der Waals, J.
    # (2020). ..."). Without this test the region detector ended the reference
    # list at such an entry and swept the rest of the bibliography as prose
    # (F101).
    if NOBILIARY_ENTRY_RE.match(s):
        return True
    # A year or "et al." alone is ordinary prose ("In 2020 we reanalysed ...",
    # "Smith et al. showed ..."). A reference entry also has an author-name
    # start, a volume:page marker, a DOI, or an organisation-author shape.
    if _ENTRY_AUTHOR_RE.match(s) or AUTHOR_START_RE.match(s):
        return True
    if re.search(r"\bdoi\b|https?://", s, re.I):
        return True
    if YEAR_RE.search(s) and re.search(r"\b\d+\s*[:(]\s*\d+", s):
        return True
    if re.match(r"^\s*(?:[A-Z][\w'’\-&.]+\s+){2,}\(?(?:19|20)\d{2}\)?\s*[.;:,)]", s):
        return True
    return False


def classify_context(fname):
    """Role of a corpus file, derived from its name (falls back to main text)."""
    raw = os.path.basename(fname).lower()
    f = re.sub(r"\.(?:txt|md)$", "", raw)
    f = re.sub(r"\.[a-z0-9]{1,5}$", "", f)
    # The WORD "cover" (or the camelCase "coverLetter"), never the substring: the bare
    # test named `discovery.md`, `coverage_table.txt` and `recovered_samples.md` a cover
    # letter and a "reply" name that merely contains "cover" was masked (see
    # `_COVER_WORD_RE`, which `is_evidence_name` already uses).
    if _COVER_WORD_RE.search(f): return "cover letter"
    toks = set(re.findall(r"[a-z0-9]+", f))
    if "title" in toks: return "title page"
    # "ref"/"refs"/"references"/"ref-list" name a bibliography; a word that
    # merely STARTS with those letters does not. `(^|[^a-z])ref` matched
    # "refined_draft.txt" and "refresh_log.txt", and a "references"-role file
    # with no heading is consumed as the reference region below -- so such a
    # file's in-text call-outs were never counted and its prose was read as
    # entries.
    if REF_ROLE_RE.search(f) or "bibliograph" in f or re.search(r"\.bib(\.|$)", raw):
        return "references"
    if "abstract" in toks or "abstracts" in toks: return "abstract"
    if SUPP_ROLE_RE.search(f): return "supplementary"
    if "m&m" in f or any(t.startswith("method") for t in toks): return "Methods"
    if any(t.startswith(("fig", "legend")) for t in toks): return "figure legend"
    if any(t.startswith("table") for t in toks): return "table"
    if any(t.startswith(("reporting", "summary")) for t in toks):
        return "reporting summary"
    return "main text"


def find_reference_region(lines):
    """(start, end, note) line indices of the reference list, or None.

    The region ends at the next heading/caption, or — when the list is followed
    by a plain paragraph with no heading — at the first paragraph that does not
    look like a reference entry. The note is printed in the artifact so the
    boundary is never a silent cut.
    """
    start = None
    for i, ln in enumerate(lines):
        if REF_HEAD_RE.match(ln.strip()):
            # The LAST heading is the real list: an early "References" line
            # (table of contents, or a superseded first list) must not latch
            # the sweep onto the wrong section.
            start = i + 1
    if start is None:
        return None
    end = len(lines)
    note = "to end of file"
    prev_blank = True
    for j in range(start, len(lines)):
        s = lines[j].strip()
        if not s:
            prev_blank = True
            continue
        if NUM_ENTRY_RE.match(s):
            prev_blank = False
            continue  # a numbered reference entry is never a section heading
        if STOP_SECTION_RE.match(s) or MD_HEADING_RE.match(s) or \
                REF_TEX_END_RE.match(s) or \
                FIG_CAPTION_RE.match(s) or TABLE_CAPTION_RE.match(s):
            end = j
            note = "ends at the next heading/caption (line %d)" % (j + 1)
            break
        if prev_blank and not looks_like_reference_entry(s) and len(s.split()) >= 5:
            end = j
            note = "ends at the first non-reference paragraph (line %d)" % (j + 1)
            break
        prev_blank = False
    return start, end, note


# Calendar month names are never author surnames. The TWO-AUTHOR branch needs no
# parentheses, so ordinary date prose ("between January and February 2019") was
# read as an author-year call-out and every cover letter / Methods section fed
# the M2 inventory phantom rows that a human then audits by hand. Only a pair
# where BOTH tokens are months is rejected: "May and Smith 2019" is a citation.
MONTH_NAMES = frozenset((
    "january february march april may june july august september october november december "
    "jan feb mar apr jun jul aug sep sept oct nov dec").split())


_NON_AUTHOR_WORDS = frozenset((
    "results discussion methods introduction background conclusion conclusions "
    "table tables figure figures supplementary appendix section chapter see "
    "this these those the a an in on at by for from with and or").split())


def is_date_prose(m) -> bool:
    """True when an author-year match is prose, not a real call-out."""
    if m.group("a1") or m.group("a3") or m.group("a4"):
        # The "X et al., YYYY" and "(X, YYYY)" branches carry their own anchors; a
        # month CAN be a surname there ("(May, 2019)"). A capitalized SECTION
        # word before the year is prose, not an author call-out.
        name = m.group("a1") or m.group("a3") or m.group("a4")
        return str(name or "").lower() in _NON_AUTHOR_WORDS
    names = [m.group("a2"), m.group("a2b")]
    if not (names[0] and names[1]):
        return True
    if names[0].lower() in MONTH_NAMES and names[1].lower() in MONTH_NAMES:
        return True
    # "See Results and Discussion 2020" / "DNA and RNA 2020" have the same
    # capitalised-pair shape as "Smith and Jones 2020" but are not call-outs.
    if any(n.lower() in _NON_AUTHOR_WORDS for n in names):
        return True
    if all(len(n) > 1 and n.isupper() for n in names):
        return True
    return False


def ay_name_case_ok(name: str) -> bool:
    """True when every surname starts with an uppercase letter (Unicode case).

    Python's `re` has no Unicode `Lu` class, and `_AY_NAME`'s first character
    test cannot tell `élève` from `Émile`; without this guard a lowercase
    French/Spanish prose word became an author-year call-out (R09). Nobiliary
    particles and the `and`/`&` connector are exempt.
    """
    for part in re.split(r"\s+", str(name or "")):
        if not part or part.lower() in _AY_PARTICLES or part in ("and", "&"):
            continue
        if not part[0].isupper():
            return False
    return True


def ay_callout(m):
    """Normalise an author-year match into (raw, author string, year)."""
    if m.group("y1"):
        return m.group(0), m.group("a1"), m.group("y1")
    if m.group("y2"):
        return m.group(0), "%s and %s" % (m.group("a2"), m.group("a2b")), m.group("y2")
    if m.group("y4"):
        return m.group(0), m.group("a4"), m.group("y4")
    # The parenthetical branch used a non-capturing second name, so
    # `(Smith & Jones, 2019)` lost Jones (F136).
    if m.group("a3b"):
        return m.group(0), "%s and %s" % (m.group("a3"), m.group("a3b")), m.group("y3")
    return m.group(0), m.group("a3"), m.group("y3")


def parse_nums(inner):
    nums = []
    for part in re.split(r"[,;]", inner):
        part = part.strip()
        # The formatter's `_marker_range_numbers` accepts en dash, EM dash and
        # hyphen. Omitting the em dash made "[12—14]" fall through to int(),
        # store the raw string, and report 12-14 as listed-but-never-cited.
        rm = re.match(r"(\d+)\s*[\u2013\u2014-]\s*(\d+)$", part)
        if rm:
            # A digit run beyond CPython's conversion limit is malformed, not
            # a crash: keep the raw token the way the single-number branch does.
            if len(rm.group(1)) > 18 or len(rm.group(2)) > 18:
                nums.append(part)
                continue
            a, b = int(rm.group(1)), int(rm.group(2))
            # The OOXML twin rejects a publication-YEAR range as a citation
            # range (`_marker_range_numbers`: 1900-2099 on both sides -> []),
            # so a bracket such as "[2019-2020]" must not become a phantom
            # two-number call-out here either. Same window, same verdict.
            if 1900 <= a <= 2099 and 1900 <= b <= 2099:
                continue
            # The cap is the OOXML twin's own constant
            # (paper_docx_format._MARKER_RANGE_MAX) and the two must agree: this
            # file expanded a range of 81-200 into all 120 numbers while the
            # twin kept the two endpoints, so the same cluster read differently
            # on the two sides.
            if 0 < b - a <= 80:
                nums.extend(range(a, b + 1))
            else:
                # A range the parser will not expand -- longer than this review's
                # cap, or written backwards -- still NAMES its two endpoints.
                # Storing the raw string meant every later check (which keeps
                # only ints) treated the call-out as citing nothing: no orphan,
                # no order violation, and every entry of a `[1-250]` review
                # looked "listed but never cited". The OOXML twin
                # (`paper_docx_format._marker_range_numbers`) keeps the endpoints
                # for exactly this reason.
                nums.extend(sorted({a, b}))
        elif part:
            try:
                nums.append(int(part))
            except ValueError:
                nums.append(part)
    return nums


def _md_cell(value):
    """One Markdown table cell, reversibly escaped (backslash then pipe)."""
    text = "" if value is None else str(value)
    return text.replace("\\", "\\\\").replace("|", "\\|")


MAX_PLAIN_BYTES = 64 * 1024 * 1024


def _read_regular_text(path, encoding="utf-8", errors="strict"):
    """Read one regular file without following links or blocking on FIFOs.

    The work directory is agent-writable: a FIFO or symlink at an operator or
    metadata input path blocked the plain open() forever, and an oversized
    file was read whole. Open once with O_NOFOLLOW/O_NONBLOCK and prove the
    descriptor is regular within a bounded read budget.
    """
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_NONBLOCK", 0))
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError("not a regular file: %s" % (path,))
        if st.st_size > MAX_PLAIN_BYTES:
            raise OSError("over the %d MiB read budget: %s"
                          % (MAX_PLAIN_BYTES // (1024 * 1024), path))
        chunks = []
        total = 0
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_PLAIN_BYTES:
                raise OSError("over the %d MiB read budget: %s"
                              % (MAX_PLAIN_BYTES // (1024 * 1024), path))
            chunks.append(chunk)
        return b"".join(chunks).decode(encoding, errors)
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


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
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    work = os.path.abspath(args.work)
    out = os.path.abspath(args.out) if args.out else os.path.dirname(work.rstrip("/"))
    corpus = os.path.join(work, "corpus")
    art_dir = os.path.join(out, "artifacts")
    if os.path.islink(work) or os.path.islink(corpus):
        print("ERROR: work/corpus path is a symlink; refusing to read outside "
              "the work tree: %s" % corpus)
        sys.exit(2)
    # Validate --work BEFORE creating anything: an invalid WORK used to leave a
    # fresh artifact tree behind (F84). A symlinked artifacts directory is a
    # write outside the work tree; refuse it rather than follow it (F77).
    if not os.path.isdir(corpus):
        print("ERROR: corpus dir not found: %s. Run convert_corpus.py first." % corpus)
        sys.exit(2)

    # Check EVERY component, not only the leaf: a symlink at an ancestor
    # (`out/work` -> elsewhere) still makes os.makedirs write outside the work
    # tree, and os.path.islink(art_dir) is false for it (F043).
    _out_real = os.path.realpath(out)
    _art_real = os.path.realpath(art_dir)
    _symlink_component = ""
    _cur = out
    _rel_parts = os.path.relpath(art_dir, out).split(os.sep)
    for _part in _rel_parts:
        if _part in ("", "."):
            continue
        _cur = os.path.join(_cur, _part)
        if os.path.islink(_cur):
            _symlink_component = _cur
            break
    try:
        _escapes = os.path.commonpath([_out_real, _art_real]) != _out_real
    except ValueError:
        _escapes = True
    if (_symlink_component
            or _escapes
            or (os.path.exists(art_dir) and not os.path.isdir(art_dir))):
        print("ERROR: artifacts path is a symlink or not a directory (or an ancestor "
              "component escapes the output directory): %s" % art_dir)
        sys.exit(2)
    try:
        os.makedirs(art_dir, exist_ok=True)
    except OSError as e:
        print("ERROR: cannot create artifacts dir %s: %s" % (art_dir, e))
        sys.exit(2)

    callouts = []       # every in-text citation instance
    ref_entries = []    # every reference-list entry
    bib_entries = []    # .bib entries
    tex_bibitems = []   # LaTeX \bibitem entries (the document's own list)
    nocite_keys = defaultdict(list)   # \nocite{a}: cited, but not an in-text call-out
    nocite_all_files = set()          # \nocite{*}: the WHOLE list is cited
    suspect_brackets = []
    reference_notes = []
    tex_sources = {}    # compile-visible source text per .tex corpus file

    for fname in sorted(os.listdir(corpus)):
        if not fname.endswith(".txt"):
            continue
        if is_non_manuscript(fname):
            continue  # a letter or a data table carries no manuscript citations
        try:
            # A FIFO/device in the corpus blocked the plain open() forever
            # (F12); name it as the recorded gap the siblings already use.
            if not stat.S_ISREG(os.lstat(os.path.join(corpus, fname)).st_mode):
                raise OSError("not a regular file")
            text = open(os.path.join(corpus, fname), encoding="utf-8",
                        errors="replace").read()
        except OSError as e:
            print("WARNING: file-unreadable: %s: %s" % (fname, e), file=sys.stderr)
            continue
        lines = text.split("\n")
        # Call-outs are read from the compilable text (LaTeX comments and
        # verbatim bodies removed) while reference-list entries keep the
        # source lines. Without this a commented-out `% see [7]` became a
        # numeric call-out and an orphan.
        _lname = fname.lower()
        callout_lines = (latex_source_text(text).split("\n")
                         if _lname.endswith((".tex.txt", ".ltx.txt")) else lines)
        if _lname.endswith(".bib.txt"):
            for m in BIB_ENTRY_RE.finditer(text):
                bib_entries.append({"file": fname, "key": m.group(1).strip()})
            continue
        is_latex = _lname.endswith((".tex.txt", ".ltx.txt"))
        if is_latex:
            # Scan the WHOLE source, not one line at a time: whitespace
            # (including a newline) is legal inside a cite argument, and the
            # line-by-line scan silently dropped every such call-out.
            source = "\n".join(callout_lines)
            tex_sources[fname] = source
            source_lines = source.split("\n")
            for m in TEX_CITE_RE.finditer(source):
                li = source.count("\n", 0, m.start()) + 1
                macro = m.group("macro").lower()
                # BibLaTeX multicite macros carry several brace arguments;
                # gather every one. A singular macro's first argument is its
                # only key list: a brace group after it is prose
                # (`\cite{a} {Figure 1}`), not a second key (R04).
                if macro in TEX_MULTICITE_MACROS:
                    groups = re.findall(r"\{([^{}]*)\}", m.group(0))
                else:
                    groups = [m.group("keys")]
                keys = [k.strip() for k in ",".join(groups).split(",") if k.strip()]
                if macro == "nocite" and "*" in keys:
                    # `\nocite{*}` has no key to record: every entry of the
                    # document's list is cited, which the key space below
                    # turns into "cited" for this file (before this, the
                    # star was dropped and EVERY \bibitem was reported as
                    # listed-but-never-cited).
                    nocite_all_files.add(fname)
                keys = [k for k in keys if k != "*"]   # \nocite{*} = the whole list
                if macro == "nocite":
                    nocite_keys[fname].extend(keys)
                    continue
                excerpt = source_lines[li - 1].strip()[:120] if li <= len(source_lines) else ""
                for key in keys:
                    # one row per KEY, so "every call-out on one row" holds for
                    # `\cite{a,b}` too; the numeric/author-year bookkeeping below
                    # ignores the string `refs` (only ints enter a number space)
                    callouts.append({"file": fname, "line": li, "raw": m.group(0)[:120],
                                     "refs": [key], "excerpt": excerpt,
                                     "style": "latex-key", "key": key,
                                     "macro": m.group("macro")})
            for li, pline in enumerate(source_lines, 1):
                for m in TEX_BIBITEM_RE.finditer(pline):
                    tex_bibitems.append({"file": fname, "line": li,
                                         "key": m.group("key").strip(),
                                         "text": pline.strip()[:200]})

        region = find_reference_region(lines)
        if region is None and classify_context(fname) == "references":
            # Exporters often put the reference list in its own file and drop
            # the "References" heading. Without a region the whole list is
            # swept as prose, every numbered entry is read as a call-out, and
            # the real citations are reported as orphans.
            first = next((i for i, ln in enumerate(lines)
                          if looks_like_reference_entry(ln.strip())), 0)
            region = (first, len(lines), "reference-role file (no heading)")
        prev_line = ""
        if region:
            reference_notes.append("%s lines %d-%d (%s)" % (
                fname, region[0] + 1, region[1], region[2]))
        for li, raw in enumerate(lines, 1):
            in_refs = bool(region and region[0] <= li - 1 < region[1])
            if in_refs:
                em = REF_ENTRY_RE.match(raw)
                if em:
                    ref_entries.append({"file": fname, "line": li, "num": int(em.group(1)),
                                        "text": em.group(2).strip()[:200]})
                elif raw.strip():
                    s = raw.strip()
                    prev = ref_entries[-1] if ref_entries else None
                    is_wrapped = ((s[:1].islower()
                                   and not NOBILIARY_ENTRY_RE.match(s))
                                  or (bool(JOURNAL_TAIL_RE.match(s))
                                      and not _ENTRY_AUTHOR_RE.match(s)))
                    if prev and prev["file"] == fname and prev_line.strip() \
                            and is_wrapped:
                        prev["text"] = (prev["text"] + " " + s)[:300]  # wrapped entry
                    else:
                        ref_entries.append({"file": fname, "line": li, "num": None,
                                            "text": s[:200]})
                prev_line = raw
                continue
            prev_line = raw
            scan_raw = callout_lines[li - 1] if li - 1 < len(callout_lines) else raw
            # F194: a bracketed option/page number inside \cite[...]{key} is part
            # of the citation command, not a numeric call-out. Blank the command
            # span (length-preserving) before the numeric scan.
            scan_nums = scan_raw
            # Corpus converter output is named `*.tex.txt`: strip the
            # transport suffix before the extension test, or the
            # `\cite[...]` blanking never runs (F015).
            if re.sub(r"\.txt$", "", str(fname).lower()).endswith((".tex", ".ltx")):
                scan_nums = TEX_CITE_RE.sub(
                    lambda mm: " " * len(mm.group(0)), scan_raw)
            for m in NUM_CIT_RE.finditer(scan_nums):
                before = scan_raw[:m.start()].rstrip()
                suspect = bool(SUSPECT_PRECEDERS.search(before))
                inner = m.group(1)
                # An interval SHAPE after a measurement word ("in the interval
                # [2, 5]", "CI [1.2-3.4]") is a measurement interval, not a
                # call-out: counting it fabricated order violations and orphan
                # numbers (C10/C24 in the skill harness pin exactly that).
                interval_shape = bool(re.search(r"[,;]", inner)
                                      or re.search(r"\d\s*[\u2013\u2014-]\s*\d", inner))
                if suspect and interval_shape:
                    suspect_brackets.append({"file": fname, "line": li, "raw": m.group(0),
                                             "excerpt": scan_raw.strip()[:120],
                                             "why": "bracketed range after a measurement word"})
                    continue
                if suspect:
                    # A SINGLE bracketed number after one of the generic
                    # measurement words (level, value, age, time, size...) is a
                    # real call-out candidate: dropping it removed the reference
                    # from the cited set entirely, so the sweep could assert
                    # "reference 12 is listed but never cited" -- a false finding.
                    # It IS counted, and still recorded here (and flagged
                    # `suspect` in the call-out) for the human to check.
                    suspect_brackets.append({"file": fname, "line": li, "raw": m.group(0),
                                             "excerpt": scan_raw.strip()[:120],
                                             "why": "single bracketed number after a "
                                                    "measurement word (counted; verify)"})
                callouts.append({"file": fname, "line": li, "raw": m.group(0),
                                 "refs": parse_nums(inner),
                                 "excerpt": scan_raw.strip()[:120], "style": "numeric",
                                 "suspect": suspect})
            cluster_spans = []
            for cm in AY_CLUSTER_RE.finditer(scan_raw):
                cluster_spans.append((cm.start(), cm.end()))
                for im in _AY_CLUSTER_ITEM_RE.finditer(cm.group(0)):
                    author, year = im.group("a"), im.group("y")
                    if im.group("a2"):
                        author = "%s and %s" % (author, im.group("a2"))
                    if author.lower() in MONTH_NAMES:
                        continue
                    # "(Results, 2019; Discussion, 2020)" is a table of contents,
                    # not two call-outs: reject every section word in the cluster.
                    _parts = re.split(r"\s+(?:and|&)\s+", author)
                    if any(p.strip().lower() in _NON_AUTHOR_WORDS for p in _parts):
                        continue
                    if not ay_name_case_ok(author):
                        continue
                    callouts.append({"file": fname, "line": li, "raw": im.group(0),
                                     "refs": ["%s %s" % (author, year)],
                                     "excerpt": scan_raw.strip()[:120],
                                     "style": "author-year"})
            for m in AY_CIT_RE.finditer(scan_raw):
                if any(a <= m.start() < b for a, b in cluster_spans):
                    continue
                if is_date_prose(m):
                    continue
                raw_cit, author, year = ay_callout(m)
                if not ay_name_case_ok(author):
                    continue
                callouts.append({"file": fname, "line": li, "raw": raw_cit,
                                 "refs": ["%s %s" % (author, year)],
                                 "excerpt": scan_raw.strip()[:120], "style": "author-year"})

    # ---- per-document bookkeeping (each numbered list is its own space)
    lists_by_file = defaultdict(list)
    for e in ref_entries:
        if e["num"] is not None:
            lists_by_file[e["file"]].append(e["num"])
    all_listed = {n for nums in lists_by_file.values() for n in nums}
    # A bracketed publication year or year range ("[2015-2020]") is prose, not a
    # numeric call-out. NUM_CIT_RE accepts four digits for reference numbers
    # >999; without this guard every bracketed year became a phantom citation
    # (six orphan call-outs, an order violation, and an inflated max_cited). A
    # year-shaped number that IS in this document's reference list is a real
    # call-out and is kept.
    kept_callouts = []
    for c in callouts:
        if c.get("style") == "numeric":
            space = (set(lists_by_file[c["file"]]) if c["file"] in lists_by_file
                     else all_listed)
            kept = [r for r in c["refs"]
                    if not (isinstance(r, int) and 1900 <= r <= 2099 and r not in space)]
            if not kept:
                continue
            c["refs"] = kept
        kept_callouts.append(c)
    callouts = kept_callouts
    cited_by_file = defaultdict(list)
    for c in callouts:
        for r in c["refs"]:
            if isinstance(r, int):
                cited_by_file[c["file"]].append(r)
    all_cited = {n for nums in cited_by_file.values() for n in nums}

    # A reference region with entries but NO readable list numbers is not a
    # clean "0 lists": Word's automatic list numbering (`w:numPr` /
    # word/numbering.xml) is not rendered by the corpus converter, so a
    # normally auto-numbered reference list reaches here as bare paragraphs.
    # Reporting every numeric call-out as "cited, not listed" is a false
    # finding; name the check UNRESOLVED instead (F130).
    ref_files = {e["file"] for e in ref_entries}
    m2_unresolved_by_file = {}
    for f in sorted(ref_files - set(lists_by_file)):
        if cited_by_file.get(f):
            m2_unresolved_by_file[f] = (
                "the reference region has entries but no readable list numbers "
                "(DOCX automatic list numbering is not rendered); the numeric "
                "orphan/cited check is UNRESOLVED, not clean")
    orphan_callouts_by_file = {}
    for f, nums in cited_by_file.items():
        if f in m2_unresolved_by_file:
            continue
        space = set(lists_by_file[f]) if f in lists_by_file else all_listed
        orphans = sorted({n for n in nums if n not in space})
        if orphans:
            orphan_callouts_by_file[f] = orphans
    orphan_callouts = sorted({n for nums in orphan_callouts_by_file.values() for n in nums})

    uncited_by_list = {}
    for f, nums in lists_by_file.items():
        # Per-document numbering space: a call-out in another document (cover
        # letter, supplement) must not mask an uncited entry of THIS document's
        # list. A document with its own list and NO call-out has an EMPTY local
        # cited set -- falling back to the cross-file union made another
        # document's [1] certify this list's [1] as cited.
        space = set(cited_by_file.get(f, ()))
        uncited = sorted({n for n in nums if n not in space})
        if uncited:
            uncited_by_list[f] = uncited
    uncited_entries = sorted({n for nums in uncited_by_list.values() for n in nums})

    # ---- LaTeX key space (a .tex cites by KEY; the list is \bibitem or a .bib)
    tex_callouts = [c for c in callouts if c.get("style") == "latex-key"]
    tex_key_space = {b["key"] for b in tex_bibitems} | {b["key"] for b in bib_entries}
    # Each compile root owns its key space. The global union let a \bibitem in
    # an UNRELATED .tex certify a \cite in another document as resolved.
    def _flat_stem(name: str) -> str:
        """Corpus name without the suffix `convert_corpus` appended."""
        return re.sub(r"\.(?:tex|ltx|bib)\.txt$", "", str(name or ""))

    # A flattened corpus name cannot be split on "__" to recover its directory:
    # convert_corpus.py joins path components with "__" but keeps an original
    # basename unchanged, so `supp__main.tex` (ONE file whose name contains
    # "__") and `supp/main.tex` (a file in a directory) both become
    # `supp__main.tex.txt`.  The inventory records the original relative path;
    # resolve the directory from it instead of splitting blindly (F268).
    _flat_dir_by_name, _flat_dirs_known = {}, set()
    try:
        _inv = json.loads(_read_regular_text(
            os.path.join(work, "inventory.json"), encoding="utf-8"))
        if not isinstance(_inv, list):
            raise ValueError("inventory.json must be a list")
        for _entry in _inv:
            if not isinstance(_entry, dict):
                raise ValueError("inventory.json entries must be objects")
            _rel = str(_entry.get("path") or "")
            if not _rel:
                continue
            _flat_dir_by_name[_rel.replace(os.sep, "__") + ".txt"] = \
                os.path.dirname(_rel).replace(os.sep, "__")
            _flat_dirs_known.add(os.path.dirname(_rel).replace(os.sep, "__"))
    except (OSError, ValueError, TypeError):
        _flat_dir_by_name, _flat_dirs_known = {}, set()

    def _flat_dir(name: str) -> str:
        exact = _flat_dir_by_name.get(str(name or ""))
        if exact is not None:
            return exact
        parts = _flat_stem(name).split("__")
        # A truncated/collision-renamed corpus file misses the exact map; the
        # longest `__`-joined prefix that the inventory records as a real
        # directory is still the right one.
        for k in range(len(parts) - 1, 0, -1):
            prefix = "__".join(parts[:k])
            if prefix in _flat_dirs_known:
                return prefix
        return "__".join(parts[:-1])

    files_by_flat = {_flat_stem(f): f for f in tex_sources}

    def _resolve_tex_target(ref_file: str, target: str):
        """Flattened corpus name a LaTeX input target names, or None.

        Resolution is RELATIVE to the referring file (or, for `\\import`, to its
        first argument), never "any file with this basename": a `left/shared`
        fragment must not enter the right root's closure and certify a
        citation its own root never loaded.
        """
        t = str(target or "").strip().replace("\\", "/")
        if not t or t.startswith("/"):
            return None
        t = re.sub(r"\.(?:tex|ltx)$", "", t)
        base = _flat_dir(ref_file)
        joined = posixpath.normpath(posixpath.join(base.replace("__", "/"), t))
        if joined in ("", ".", "..") or joined.startswith("../") or joined.startswith("/"):
            return None
        return joined.replace("/", "__")

    input_refs = {}
    for _f, _src in tex_sources.items():
        refs = set()
        for _m in re.finditer(r"\\(?:input|include|subfile)\s*\{([^{}]+)\}",
                              _src):
            _dep = _resolve_tex_target(_f, _m.group(1))
            if _dep:
                refs.add(_dep)
        # `\import{dir/}{file}` and `\subimport{dir/}{file}` load one file
        # through two arguments. The scanner used to ignore them entirely, so
        # a key declared in an imported chapter was a false orphan.
        for _m in re.finditer(r"\\(?:import|subimport)\b\*?(?:\s*\[[^\]]*\])?\s*"
                              r"\{([^{}]*)\}\s*\{([^{}]*)\}", _src):
            _dep = _resolve_tex_target(_f, _m.group(1) + _m.group(2))
            if _dep:
                refs.add(_dep)
        input_refs[_f] = refs
    tex_roots = {f for f, src in tex_sources.items()
                 if re.search(r"\\documentclass\b", src)}
    root_closures = {}
    for _root in sorted(tex_roots):
        seen, queue = set(), [_root]
        while queue:
            cur = queue.pop()
            if cur in seen:
                continue
            seen.add(cur)
            for _name in input_refs.get(cur, ()):
                _dep = files_by_flat.get(_name)
                if _dep and _dep not in seen:
                    queue.append(_dep)
        root_closures[_root] = seen
    # A file can be reached from MORE THAN ONE compile root (a shared \input
    # fragment). One root chosen by set order made the orphan result depend on
    # PYTHONHASHSEED and left the other compile context unreported; keep every
    # root and emit context-qualified dispositions in deterministic order.
    file_roots = defaultdict(set)
    for _root in sorted(root_closures):
        for _f in root_closures[_root]:
            file_roots[_f].add(_root)

    # A `.bib` file belongs to the compile root that names it with
    # `\bibliography`/`\addbibresource`; its keys resolve there. Unioning every
    # `.bib` key in the package let one unrelated bibliography satisfy a cite
    # in another document (F44/R06). The reference must also keep its DIRECTORY
    # component: `left/refs` and `right/refs` are different bibliographies even
    # though both end in `refs`.
    bib_refs = {}
    for _f, _src in tex_sources.items():
        refs = set()
        for _m in re.finditer(r"\\(?:bibliography|addbibresource)\s*"
                              r"(?:\[[^\]]*\])?\s*\{([^{}]+)\}", _src):
            for _item in _m.group(1).split(","):
                _target = _item.strip().replace("\\", "/")
                while _target.startswith("./"):
                    _target = _target[2:]
                _target = re.sub(r"\.bib$", "", _target)
                if _target:
                    refs.add(_target)
        bib_refs[_f] = refs
    bib_files_by_flat = defaultdict(set)
    for _bib_file in {b["file"] for b in bib_entries}:
        bib_files_by_flat[_flat_stem(_bib_file)].add(_bib_file)

    def _bib_files_for(root_dir: str, ref: str) -> set:
        """The .bib file(s) a reference names, resolved at the compile root."""
        target = str(ref or "").strip().replace("\\", "/")
        if not target:
            return set()
        # LaTeX/BibTeX run from the compile ROOT's working directory. A
        # bibliography command in an included fragment is still resolved
        # there, not in the fragment's own directory. Normalise `.` and `..`
        # before matching the flattened corpus name, and never match a target
        # that escapes the submission tree.
        root_path = str(root_dir or "").replace("__", "/")
        joined = posixpath.normpath(posixpath.join(root_path, target))
        if joined in ("", ".", "..") or joined.startswith("../") or joined.startswith("/"):
            return set()
        key = joined.replace("/", "__")
        return set(bib_files_by_flat.get(key, set()))

    def _tex_space_for(f, root):
        files = root_closures.get(root, {f}) if root is not None else {f}
        # The compile working directory: the root's own directory, or the
        # referring file's directory when no \documentclass root exists.
        root_dir = _flat_dir(root) if root is not None else _flat_dir(f)
        bib_files = set()
        for _f in files:
            for _name in bib_refs.get(_f, ()):
                bib_files |= _bib_files_for(root_dir, _name)
        return ({b["key"] for b in tex_bibitems if b["file"] in files}
                | {b["key"] for b in bib_entries if b["file"] in bib_files})
    tex_cited_by_file = defaultdict(list)
    for c in tex_callouts:
        tex_cited_by_file[c["file"]].append(c["key"])
    for f, keys in nocite_keys.items():
        tex_cited_by_file[f].extend(keys)
    all_tex_cited = {k for keys in tex_cited_by_file.values() for k in keys}
    for f in sorted(nocite_all_files):
        # \nocite{*} cites the WHOLE bibliography of each compile context, not
        # the union of every root's keys. Putting that union in the file's cited
        # list made each root flag the other root's keys as orphans.
        roots = sorted(file_roots.get(f) or ())
        for root in (roots or [None]):
            all_tex_cited |= _tex_space_for(f, root)
    tex_orphans_by_file = {}
    if tex_key_space:
        for f in sorted(tex_cited_by_file):
            keys = tex_cited_by_file[f]
            contexts = sorted(file_roots.get(f) or ()) or [None]
            for root in contexts:
                # A `\nocite{*}` cites every key in THIS root's space, but it
                # does not excuse an explicit `\cite`/`\nocite` key that the
                # root does not define. The whole-file skip hid exactly those
                # (F-025); `all_tex_cited` above still treats the wildcard as
                # covering the space.
                orphans = sorted({k for k in keys if k not in _tex_space_for(f, root)})
                if not orphans:
                    continue
                label = f if len(contexts) == 1 else "%s [root %s]" % (f, root)
                tex_orphans_by_file[label] = orphans
    tex_orphans = sorted({k for keys in tex_orphans_by_file.values() for k in keys})
    # Uncited inline entries are ROOT-specific, exactly like orphans: a key
    # cited in one compile root masked the same key defined but never cited in
    # another (F-048). A file reached from several roots is reported per root,
    # the same way `tex_orphans_by_file` is.
    tex_uncited_by_context = {}
    for b in tex_bibitems:
        contexts = sorted(file_roots.get(b["file"]) or ()) or [None]
        for root in contexts:
            files = root_closures.get(root, {b["file"]}) if root is not None else {b["file"]}
            cited = set()
            for cf in files:
                cited.update(tex_cited_by_file.get(cf, ()))
            for cf in sorted(nocite_all_files & files):
                cited |= _tex_space_for(cf, root)
            if b["key"] in cited:
                continue
            label = b["file"] if len(contexts) == 1 else "%s [root %s]" % (b["file"], root)
            tex_uncited_by_context.setdefault(label, set()).add(b["key"])
    tex_uncited = sorted({k for keys in tex_uncited_by_context.values() for k in keys})
    # \cite keys with no list in the corpus at all: the reference list was not
    # submitted, so the orphan/uncited checks cannot run. That is `unable`,
    # never an empty "none".
    tex_unresolved = bool(tex_callouts) and not tex_key_space

    duplicate_entries = {}
    for f, nums in lists_by_file.items():
        dupes = {n: c for n, c in Counter(nums).items() if c > 1}
        if dupes:
            duplicate_entries[f] = dupes
    # A real duplicate can carry TWO DIFFERENT numbers ("[1] Smith ..." and
    # "[2] Smith ..."): counting duplicate NUMBERS never sees it (F018).
    duplicate_entry_text = {}
    _by_text = {}
    for e in ref_entries:
        # Unnumbered (author-year) entries have num=None; skipping them meant
        # two identical entries were never reported (F97). Keep None in the
        # group; the duplicate test is "the same text occurs twice".
        key = re.sub(r"\W+", " ", (e.get("text") or "")).strip().lower()
        # A short but complete entry ("A. One. 2019.") is a real duplicate; the
        # old 20-character floor silently skipped it (F040).
        if not key:
            continue
        _by_text.setdefault(e["file"], {}).setdefault(key, []).append(e.get("num"))
    for f, groups in _by_text.items():
        rows = [{"numbers": sorted({n for n in nums if n is not None}), "text": text}
                for text, nums in groups.items() if len(nums) > 1]
        if rows:
            duplicate_entry_text[f] = rows
    # Duplicate LaTeX KEYS were never checked: key lookup collapsed them into a
    # set and the duplicate test above reads numbered lists only (F-029). A key
    # defined twice inside one compile root is a conflict; the same key in two
    # INDEPENDENT roots is legal, so the count is per root closure.
    duplicate_tex_keys = {}
    _root_bib_files = {}
    for _root in sorted(tex_roots):
        _files = root_closures.get(_root, set())
        _bib = set()
        for _f in _files:
            for _name in bib_refs.get(_f, ()):
                _bib |= _bib_files_for(_flat_dir(_root), _name)
        _root_bib_files[_root] = _bib
        _keys = [b["key"] for b in tex_bibitems if b["file"] in _files]
        _keys += [b["key"] for b in bib_entries if b["file"] in _bib]
        _dup = {k: c for k, c in Counter(_keys).items() if c > 1}
        if _dup:
            duplicate_tex_keys[_root] = _dup
    for _f in sorted({b["file"] for b in tex_bibitems}):
        if _f in file_roots:
            continue
        _dup = {k: c for k, c in Counter(
            b["key"] for b in tex_bibitems if b["file"] == _f).items() if c > 1}
        if _dup:
            duplicate_tex_keys[_f] = _dup

    order_violations = []
    # Numeric styles number a reference at its FIRST call-out: a later call-out
    # that repeats an already-cited number is normal and must not be reported
    # ("[1], [2], then [1] again" was a guaranteed false order violation).
    # Only a NEW number that arrives below the highest one already introduced
    # is out of order.
    max_by_file = defaultdict(int)
    seen_by_file = defaultdict(set)
    for c in callouts:
        for r in c["refs"]:
            if isinstance(r, int) and r not in seen_by_file[c["file"]]:
                prev = max_by_file[c["file"]]
                if r < prev:
                    order_violations.append({"file": c["file"], "line": c["line"],
                                             "raw": c["raw"],
                                             "issue": "citation %d after %d" % (r, prev)})
                seen_by_file[c["file"]].add(r)
                max_by_file[c["file"]] = max(prev, r)

    max_cited = max(all_cited) if all_cited else 0
    md = ["# M2 — CITATION INVENTORY (artifact)", "",
          "Reference-list regions read (boundary is explicit, never silent):",
          ] + (["- " + n for n in reference_notes] or ["- none"]) + [
          "",
          "## Reference-list entries (%d)" % len(ref_entries), "",
          "| # | file | line | entry (truncated) |", "|---|---|---|---|"]
    for e in ref_entries:
        md.append("| %s | %s | %s | %s |" % (
            _md_cell(e["num"] if e["num"] is not None else "—"),
            _md_cell(e["file"]), _md_cell(e["line"]), _md_cell(e["text"])))
    md += ["", "## In-text call-outs (%d)" % len(callouts), "",
           "| file | line | call-out | refs | excerpt |", "|---|---|---|---|---|"]
    for c in callouts:
        md.append("| %s | %s | %s | %s | %s |" % (
            _md_cell(c["file"]), _md_cell(c["line"]), _md_cell(c["raw"]),
            _md_cell(", ".join(str(r) for r in c["refs"])), _md_cell(c["excerpt"])))
    md += ["", "## Bibliography-file entries (%d)" % len(bib_entries), ""]
    for b in bib_entries:
        md.append("- %s :: %s" % (b["file"], b["key"]))
    if tex_callouts or tex_bibitems:
        md += ["", "## LaTeX key space (%d call-out key(s), %d \\bibitem entr(y|ies))" % (
            len(tex_callouts), len(tex_bibitems)), ""]
        for c in tex_callouts:
            md.append("- `\\%s{%s}` at %s:%d" % (c["macro"], c["key"], c["file"], c["line"]))
        for b in tex_bibitems:
            md.append("- `\\bibitem{%s}` at %s:%d" % (b["key"], b["file"], b["line"]))
        for f, keys in sorted(nocite_keys.items()):
            md.append("- `\\nocite` (cited without a call-out) in %s: %s" % (f, ", ".join(keys)))
    md += ["", "## Auto-derived mismatches (audit each; one finding per instance)", "",
           "Each numbered reference list is its own numbering space — the checks below are per document.",
           "",
           "- Orphan call-outs (cited, not listed): %s" % (orphan_callouts or "none"),
           "  - per document: %s" % (orphan_callouts_by_file or "none"),
           "- Uncited entries (listed, never cited anywhere): %s" % (uncited_entries or "none"),
           "  - per list: %s" % (uncited_by_list or "none"),
           "- LaTeX orphan keys (a \\cite key with no \\bibitem/.bib entry): %s" % (
               tex_orphans or "none"),
           "  - per document: %s" % (tex_orphans_by_file or "none"),
           "- LaTeX \\bibitem entries never cited by any \\cite: %s" % (tex_uncited or "none"),
           "- Duplicate entry numbers within one list: %s" % (duplicate_entries or "none"),
           "- Duplicate entry TEXT under different numbers: %s" % (
               duplicate_entry_text or "none"),
           "- Duplicate LaTeX keys within one compile root: %s" % (
               duplicate_tex_keys or "none"),
           "- Order violations (numeric style, within one document): %d" % len(order_violations),
           "- Max cited number: %d; entries listed: %d (across %d list(s))" % (
               max_cited, len(ref_entries), len(lists_by_file)),
           "- Author-year call-outs cannot be matched to a list mechanically — audit by hand.",
           "- Bracketed numbers FLAGGED as possible measurement intervals: %d "
           "(kept in the cited set so a reference is never falsely reported as never "
           "cited)%s" % (
               len(suspect_brackets),
               "" if not suspect_brackets else " (recorded in the JSON as suspect_brackets)")]
    for f, why in sorted(m2_unresolved_by_file.items()):
        md.append("- Numeric citation check UNRESOLVED for %s (%s)" % (f, why))
    if tex_unresolved:
        md.append("- LaTeX citations UNRESOLVED (unable — not a clean pass): the corpus carries "
                  "\\cite call-outs but no \\bibitem/.bib key list, so the LaTeX orphan/uncited "
                  "checks above did not run; the reference list is not in the corpus")

    try:
        _write_text_atomic(os.path.join(art_dir, "M2_citations.md"),
                           "\n".join(md) + "\n")
        _write_text_atomic(os.path.join(art_dir, "M2_citations.json"), json.dumps(
            {"ref_entries": ref_entries, "callouts": callouts,
             "bib_entries": bib_entries,
             "tex_callouts": tex_callouts,
             "tex_bibitem_entries": tex_bibitems,
             "tex_nocite_keys": {f: sorted(set(keys)) for f, keys in nocite_keys.items()},
             "orphan_callouts": orphan_callouts,
             "orphan_callouts_by_file": orphan_callouts_by_file,
             "m2_unresolved_by_file": m2_unresolved_by_file,
             "uncited_entries": uncited_entries,
             "uncited_entries_by_list": uncited_by_list,
             "tex_orphan_keys": tex_orphans,
             "tex_orphan_keys_by_file": tex_orphans_by_file,
             "tex_uncited_keys": tex_uncited,
             "tex_uncited_by_context": {k: sorted(v) for k, v in
                                        tex_uncited_by_context.items()},
             "tex_unresolved": tex_unresolved,
             "duplicate_entries": duplicate_entries,
             "duplicate_entry_text": duplicate_entry_text,
             "duplicate_tex_keys": duplicate_tex_keys,
             "order_violations": order_violations,
             "suspect_brackets": suspect_brackets}, indent=2))
    except OSError as e:
        print("ERROR: cannot write artifacts in %s: %s" % (art_dir, e))
        sys.exit(2)

    print("M2 artifact: %d ref entries (%d list(s)), %d call-outs. Orphans: %s | Uncited: %s" % (
        len(ref_entries), len(lists_by_file), len(callouts),
        orphan_callouts or "none", uncited_entries or "none")
        + ("" if not m2_unresolved_by_file else
           " | numeric check UNRESOLVED for: " + ", ".join(sorted(m2_unresolved_by_file)))
        + ("" if not (tex_callouts or tex_bibitems) else
           " | LaTeX keys: %d call-out(s), orphans: %s, uncited \\bibitem(s): %s%s" % (
               len(tex_callouts), tex_orphans or "none", tex_uncited or "none",
               " (UNRESOLVED: no \\bibitem/.bib list in the corpus)" if tex_unresolved else "")))


if __name__ == "__main__":
    main()
