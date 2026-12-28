#!/usr/bin/env python3
"""extract_numbers.py — M4 numbers & metrics consistency sweep.

Enumerates every labeled metric (p-values, n, AUC, percentages, CI, R²,
fold-changes), accession numbers, and software versions across the corpus, then
flags same-label / different-value conflicts across contexts (abstract vs
results vs figure legend vs supplementary).

Same-label, different-value conflicts (e.g. a p-value given as 0.021 in one
place and 0.031 in another for the same test) are the classic long-range miss;
the artifact makes them enumerable. A separate triage section lists every
same-unit lower/upper pair printed high-to-low, because a physical range is
ordered like a CI and a decimal-only reading misses integer unit ranges.

Contexts are derived from in-file section headings ("Abstract", "Results",
"Methods", "Figure legends", "Table 12", ...) with the filename role as
fallback, so a single-file manuscript still separates abstract from legends.
Reference-list regions are skipped, and detection resumes after them.

  OUT/artifacts/M4_numbers.md / .json

stdlib-only. Usage:
  python extract_numbers.py --work ./guided_review/work [--out ./guided_review]
"""
import argparse
import json
import os
import stat
import re
import sys
import tempfile
from collections import defaultdict

from pathlib import Path

# Allow direct execution and import by filename.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from evidence_names import (EVIDENCE_DIRNAMES,
                                is_evidence as _is_evidence,
                                _COVER_WORD_RE)
    from manuscript_words import (strip_tex_comment,
                                  latex_source_text as blank_tex_verbatim,
                                  NUM_ENTRY_RE, BULLET_ENTRY_RE, YEAR_RE,
                                  ENTRY_HINT_RE, AUTHOR_START_RE, _ENTRY_AUTHOR_RE,
                                  NOBILIARY_ENTRY_RE, looks_like_reference_entry,
                                  mask_field_markers, field_marker_lines,
                                  ZOTERO_BIBL_LINE_RE)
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
# The supplement role is a WORD too: the old `"supp" in f` swept `support.docx`
# and `suppress.md` as supplementary text, exactly the files the pipeline keeps
# as main text. `supp`, `suppl`, `supplement*` and `supplementary` still match.
SUPP_ROLE_RE = re.compile(
    r"(?<![a-z])supp(?:l(?:ement\w*)?|lement\w*)?(?![a-z])"
    r"|extended_?data|appendix", re.I)


MAX_PLAIN_BYTES = 64 * 1024 * 1024


def _read_regular_text(path, encoding="utf-8", errors="replace"):
    """Read one regular file without following links or blocking on FIFOs.

    Open ONCE with O_NOFOLLOW/O_NONBLOCK and prove the descriptor is regular
    under the shared read budget (F51); lstat-then-open by path was a TOCTOU
    race that could follow a swapped symlink or hang on a FIFO.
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


def is_non_manuscript(name: str) -> bool:
    return _is_evidence(name, _NON_MANUSCRIPT_RE, _REPLY_RE)


LABEL_PATTERNS = [
    # The leading-dot form is a p-value too (`p = .05`, the APA spelling with no
    # leading zero): requiring a digit before the point dropped every one of
    # them from the M4 inventory, so an abstract/results conflict on such a
    # p-value was never compared.
    ("p-value", re.compile(
        # "p-value of 0.03" is a real p-value, but a bare "p of 12 patients" is
        # not: the `of` separator is licensed only after the word "value".
        r"\b[pP](?:(?:\s*[-_]?\s*[vV]alues?)\s*(?:<=|>=|[=<>≤≥]|\bof\b)"
        r"|\s*(?:<=|>=|[=<>≤≥]))\s*"
        r"((?:\d+\.?\d*|\.\d+)(?:[eE][+\-\u2212]?\d+)?"
        r"(?:\s*(?:[×x]|\\times)\s*10\s*"
        r"(?:\^\s*\{?\s*[+\-\u2212]?\d+\s*\}?"
        r"|[\u2070\u00b9\u00b2\u00b3\u2074-\u2079\u207b]+"
        # The ordinary "10−8" spelling (U+2212, no caret/superscript) is the
        # most common journal rendering; without this branch only "5" was
        # captured, so a p = 5 × 10−8 was inventoried as p = 5.
        r"|\s*[+\-\u2212]\s*\d+))?)")),
    # `n = 1,234` is one count and `n = 12.5` is not a count at all; the old
    # `(\d+)\b` read them as 1 and 12, inventing a conflict with `n = 1234`.
    ("n", re.compile(
        r"\b[nN]\s*=\s*(\d{1,3}(?:[,\u00a0\u202f ]\d{3})+|\d+)\b"
        r"(?![.,]\d)(?![\u00a0\u202f ]\d{3}\b)")),
    # A labelled AUC is a metric even when its VALUE is impossible: the old
    # pattern accepted only 0.x and 1.0, so `AUC = 1.2` produced no occurrence
    # and the M4 inventory could never expose it (PR151-161). An EXPLICIT
    # assignment now takes a full numeric literal (multi-digit, exponent,
    # optional percent unit): `AUC = 12.3`, `AUC = 0.91e0`, `AUC = 9%` used to
    # be dropped or truncated to one leading digit (F-049).
    ("AUC", re.compile(
        r"\bAU(?:C|ROC)\s*[:=]\s*([+\-\u2212]?(?:\d+(?:\.\d+)?|\.\d+)"
        r"(?:[eE][+\-\u2212]?\d+)?%?)", re.I)),
    # Prose forms keep the `AUC of 12 patients` guard: without an explicit
    # assignment operator only a single leading digit is accepted, so a count
    # cannot be read as a metric.
    ("AUC", re.compile(
        r"\bAU(?:C|ROC)\s*(?:(?:was|is|of|approximately|approx\.?|about)\s*)*"
        # Consume a scientific exponent, or `AUC was 1.2e3` was inventoried as
        # 1.2 while the explicit `AUC = 1.2e3` read 1200 (F10). The trailing
        # guard refuses a single-digit count noun (`AUC of 5 patients`), which
        # the prose form otherwise read as an AUC.
        r"([0-9](?:\.\d+)?(?:[eE][+\-\u2212]?\d+)?%?)"
        r"(?!\d|\.\d|[eE]|\s*(?:patients?|participants?|subjects?|samples?|"
        r"cases?|items?|studies|cohorts?|mice|cells?)\b)", re.I)),
    ("percentage", re.compile(
        # The sign is part of the value: -12.5% is a decrease, not 12.5.
        # Thousands separators are part of the number (12,345% used to match
        # only `345`), and a 5-digit percentage is still a percentage.
        r"(?<![\w.])([+\-\u2212]?(?:\d{1,3}(?:[,\u00a0\u202f]\d{3})+|"
        r"\d+(?:\.\d+)?|\.\d+))\s*%")),
    ("CI", re.compile(
        # Confidence intervals are written with square brackets, parentheses,
        # or none at all.
        r"\bCI\s*(?:[:=,]\s*)?(?:[\[(]\s*)?"
        r"([+\-\u2212]?\d+(?:\.\d+)?)\s*(?:[–—−-]|to|,)\s*"
        r"([+\-\u2212]?\d+(?:\.\d+)?)\s*[\]\)]?", re.I)),
    # The exponent is mandatory: without it a plain Pearson "r = 0.8" was
    # inventoried as R², and the M4 label was simply wrong.
    ("R2", re.compile(
        r"\bR(?:\^?2|²)\s*(?:[:=]|\bwas\b|\bis\b|\bof\b)\s*"
        # Signed and integer values are valid (negative out-of-sample R²; a
        # perfect 1), and scientific notation is the same number.
        r"([+\-\u2212]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+\-\u2212]?\d+)?)\b",
        re.I)),
    ("fold", re.compile(r"\b(\d+\.?\d*)[- ]?fold\b", re.I)),
]


def _metric_key(label: str, val) -> str:
    """A label's value in one canonical spelling for conflict comparison.

    `p = 0.05`, `p = 0.050` and `p = .05` are the same number (and `1` and
    `1.0` are the same perfect AUC); the raw capture is kept in the occurrence
    excerpt, but the comparison key is numeric.
    """
    text = str(val).replace("\u2212", "-")
    if label == "n":
        # A count is an arbitrary-precision integer: float(".15g") collapsed
        # 9007199254740992 and 9007199254740993 onto one key.
        compact = (text.replace(",", "").replace("\u00a0", "")
                   .replace("\u202f", "").replace(" ", "").strip())
        if re.fullmatch(r"[+\-]?\d+", compact):
            digits = compact.lstrip("+-")
            # int() refuses a digit run beyond CPython's conversion limit; a
            # 5000-digit manuscript count is malformed, so keep the raw text as
            # the key instead of aborting the M4 sweep.
            if len(digits) <= 18:
                return str(int(compact))
            return compact
    _op = ""
    if label == "p-value":
        # Preserve the comparator so equal numeric thresholds with different
        # operators are not collapsed (F-030).
        _om = re.match(r"^(<=|>=|[<>≤≥])\s*(.*)$", text)
        if _om:
            _op, text = _om.group(1), _om.group(2)
        # `p = 5 × 10^-8`, `5 \times 10^{-8}` and `5 × 10⁻⁸` are one number;
        # capturing only the coefficient made it look like p = 5.
        _sup = str.maketrans("\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076"
                             "\u2077\u2078\u2079\u207b", "0123456789-")
        _raw = (text.replace("\\times", "×").replace("{", "").replace("}", "")
                .replace("\u2212", "-"))
        _raw = _raw.translate(_sup)
        m = re.fullmatch(r"\s*([+\-]?\d+(?:\.\d+)?)\s*[×x]\s*10\s*\^?\s*"
                         r"([+\-]?\d+)\s*", _raw)
        if m:
            _exp_text = m.group(2)
            _exp_digits = _exp_text.lstrip("+-")
            # Bound the exponent before exponentiation: a crafted `10^<huge>`
            # must not allocate an enormous integer (or exceed int()'s limit).
            if len(_exp_digits) > 4:
                return text
            try:
                _exp = int(_exp_text)
            except ValueError:
                return text
            if abs(_exp) > 1000:
                return text
            try:
                return _op + format(float(m.group(1)) * (10 ** _exp), ".15g")
            except (ValueError, OverflowError):
                return text
    if label == "CI":
        # A CI is joined as "<lower>-<upper>"; a signed bound carries its own
        # minus, so splitting on every hyphen turned "-0.5--0.1" into four
        # fragments and fell through to the raw string.
        m = re.fullmatch(r"\s*([+\-\u2212]?\d+(?:\.\d+)?)\s*-\s*"
                         r"([+\-\u2212]?\d+(?:\.\d+)?)\s*", text)
        if m:
            try:
                return "-".join(format(float(p.replace("\u2212", "-")), ".15g")
                                for p in m.groups())
            except ValueError:
                return text
        return text
    if label in ("p-value", "AUC", "R2", "n", "percentage", "fold"):
        try:
            return _op + format(float(text.replace(",", "").replace("\u2212", "-")
                                     .replace("\u00a0", "").replace("\u202f", "")
                                     .replace(" ", "")), ".15g")
        except ValueError:
            return text
    return text
# A lower/upper range printed in reverse order. The M4 label checks same-metric
# conflicts, but a unit-bearing physical range (an elevation, depth, time or
# concentration range) is an ordered interval too and was previously left to
# attention. This is a TRIAGE row, not an automatic finding: a directional
# sequence can legitimately run backwards, so the reviewer disposes each row.
# The unit class accepts compound units too (`mg/L`, `mmol/L`, `µg/mL`): the
# old short whitelist rejected them after matching, dropping exactly the
# concentration ranges this sweep exists for.
_RANGE_UNIT = r"(?:%|°C|[A-Za-zµμ][A-Za-z0-9/·^-]*)"
_RANGE_UNITS = {
    "m", "km", "cm", "mm", "nm", "um", "µm", "μm", "kg", "g", "mg", "µg", "ug",
    "μg", "s", "ms", "min", "h", "hr", "d", "day", "days", "week", "weeks", "yr",
    "year", "years", "%", "°c", "pa", "kpa", "mpa", "hz", "khz", "mhz", "ghz",
    "l", "ml", "µl", "μl", "ul", "mol", "mmol", "μmol", "m/s", "km/h", "ha", "db",
    "fold",
}
RANGE_RE = re.compile(
    # No leading `\b`: a word boundary cannot sit between the space and the
    # minus of "-80 C", so the old pattern started at the digit and dropped the
    # sign, turning an ascending -80..-60 range into a false descending one.
    r"(?<![A-Za-z0-9])(?:from\s+)?(?P<low>[+\-\u2212]?\d+(?:\.\d+)?)\s*"
    r"(?P<u1>" + _RANGE_UNIT + r")"
    r"\s+(?:to|through)\s+"
    # `%` is a non-word character, so a trailing `\b` can never match after it;
    # reject a word character instead, which allows "90% to 10%".
    r"(?P<high>[+\-\u2212]?\d+(?:\.\d+)?)\s*(?P<u2>" + _RANGE_UNIT + r")"
    r"(?![A-Za-z0-9])"
)
ACCESSION_RE = re.compile(r"\b(GSE\d+|PRJNA\d+|SR[APRX]\d+|E-MTAB-\d+|zenodo\.\d+)\b", re.I)
VERSION_RE = re.compile(r"\b(?:v(?:er(?:sion)?)?\.?\s?)(\d+(?:\.\d+)+)\b", re.I)
# The reference-role file names: "ref", "refs", "references", "ref-list" --
# the SAME word-boundary rule convert_corpus.py's role guesser uses.
# Deliberately not a bare "ref" PREFIX: "refined_draft.txt" is not a
# bibliography (it was classified as one and its numbers were skipped).
REF_ROLE_RE = re.compile(r"\brefs?\b|\breferences?\b")

REF_HEAD_RE = re.compile(
    r"^\s*(?:"
    # LaTeX head forms: a sectioning command, the bibliography environment, or
    # a reference-list command.  Without these the list was swept as prose and
    # a cited title's p-value entered M4 (F269).
    r"\\(?:section|subsection|chapter)\*?\s*\{\s*(?:(?:supplementary|supplemental|extended\s+data|appendix)\s+)?(?:references?|bibliography)\s*\}\s*(?:\\label\{[^{}]*\})?"
    r"|\\begin\{thebibliography\}"
    r"|\\(?:bibliography|printbibliography)\b.*"
    # Plain/Markdown heading, optionally ATX and optionally emphasised:
    # "**References**" was not a boundary.
    r"|(?:#{1,6}\s*)?(?:\*{1,2}|_{1,2})?\s*(?:\d+(?:\.\d+)*[.)]?\s*)?"
    r"(?:(?:supplementary|supplemental|extended\s+data|appendix)\s+)?"
    r"(?:references?|bibliography|reference\s+list|literature\s+cited)"
    r"\s*(?:\*{1,2}|_{1,2})?\s*[:.\u2014\u2013-]?\s*"
    r")\s*(?:%.*)?$", re.I)
# A LaTeX reference region also ends at the closing environment or the next
# sectioning command (the plain STOP_SECTION_RE cannot see either).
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
# "Fig. 1 |" / "Fig. 1." / "Table 2:" are captions; "Fig. 1 shows …" is prose
CAP_SEP = r"[.:|–—,](?:\s*\S|\s*$)"
FIG_CAPTION_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:extended\s+data|supplementary\s+)?fig(?:ure)?s?\.?\s*"
    r"(?:s\d+|\d+[a-z]?)\s*" + CAP_SEP, re.I)
TABLE_CAPTION_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:extended\s+data|supplementary\s+)?tables?\.?\s*"
    r"(?:s\d+|\d+[a-z]?)\s*" + CAP_SEP, re.I)

_CAPTION_BODY_PRONOUN_RE = re.compile(r"^(?:we|i|our|here)\b", re.I)


def _caption_line(raw, pattern):
    """True for a display-item caption, not a body sentence that opens like one.

    `section_label` used to apply its 60-character HEADING cap to captions as
    well, so a real legend longer than 60 characters was never its own context
    (and a body sentence "Figure 1. We next tested..." was). The caption's own
    label/separator decides; only a following FIRST-PERSON continuation marks
    the body sentence whose "Figure 1." is a citation, not a caption ("This
    figure shows..." stays a legitimate caption opening).
    """
    m = pattern.match(raw)
    if not m:
        return False
    head = raw[:m.end()]
    cut = max(head.rfind(ch) for ch in ".:|\u2014\u2013,")
    rest = raw[cut + 1:].strip()
    return not _CAPTION_BODY_PRONOUN_RE.match(rest)


SECTION_PATTERNS = [
    ("cover letter", re.compile(r"^(?:cover letter|dear editor)\b", re.I)),
    ("title page", re.compile(r"^(?:title|title page|running title)\b", re.I)),
    ("abstract", re.compile(r"^abstract\b", re.I)),
    ("introduction", re.compile(r"^(?:introduction|background)\b", re.I)),
    ("main text", re.compile(r"^(?:results?|discussion|conclusions?)\b", re.I)),
    ("Methods", re.compile(r"^(?:methods?|materials and methods|experimental procedures|star methods)\b", re.I)),
    # End-anchored: a prose line that merely starts with "References are …"
    # is not a heading and must stay in the sweep (its numbers were silently
    # dropped when the prefix alone was enough).
    ("references", re.compile(r"^(?:(?:supplementary|supplemental|extended data|appendix)\s+)?(?:references?|bibliography|reference list|literature cited)\s*$", re.I)),
    # Back-matter headings the citation/occurrence helpers and the acronym
    # sweep already recognize: without them a number in an acknowledgement,
    # contribution, competing-interesting/availability/funding statement kept
    # the preceding section's context (F29).
    ("acknowledgements", re.compile(r"^acknowledge?ments?\b", re.I)),
    ("author contributions", re.compile(r"^author contributions?\b", re.I)),
    ("competing interests", re.compile(r"^(?:competing interests?|conflicts? of interest|declaration of interests?)\b", re.I)),
    ("data availability", re.compile(r"^(?:data|code) availability\b", re.I)),
    ("funding", re.compile(r"^funding\b", re.I)),
    ("ethics", re.compile(r"^ethics(?:\s+statement)?\b", re.I)),
    ("supplementary", re.compile(r"^(?:supplementary|extended data|appendix)\b", re.I)),
    ("figure legend", re.compile(r"^(?:figure legends?|legends?)\b", re.I)),
    # A heading or the bare word only: "Table 1 shows ..." is a body sentence,
    # not a context switch (F191). Real captions are matched earlier by
    # TABLE_CAPTION_RE, which requires the separator after the number.
    ("table", re.compile(r"^(?:tables?|table legends?)\s*$", re.I)),
    # synthetic corpus markers written by convert_corpus.py
    ("table", re.compile(r"^sheet\b", re.I)),
    ("header", re.compile(r"^header\b", re.I)),
    ("footer", re.compile(r"^footer\b", re.I)),
    ("footnotes", re.compile(r"^footnotes?\b", re.I)),
    ("endnotes", re.compile(r"^endnotes?\b", re.I)),
]


def find_reference_region(lines, zotero_bibl_lines=None):
    """(start, end, note) line indices of the reference list, or None.

    The region ends at the next heading/caption, or — when the list is followed
    by a plain paragraph with no heading — at the first paragraph that does not
    look like a reference entry. The note is printed in the artifact so the
    boundary is never a silent cut.
    """
    start = None
    _zb = set(zotero_bibl_lines or ())
    for i, ln in enumerate(lines):
        s_ln = ln.strip()
        if i in _zb or ZOTERO_BIBL_LINE_RE.match(s_ln):
            start = i
        elif REF_HEAD_RE.match(s_ln):
            # The LAST heading is the real list. A document can carry an early
            # "References" line (a table of contents, or a first list that a
            # later list supersedes); latching the first one scanned the real
            # list as body text. p12's `_numbered_reference_titles` already
            # uses the last heading.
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
    # A bibliography is a bibliography even when it belongs to the supplement:
    # "suppAll-d.bib" matched the "supp" heuristic below and was swept as
    # supplementary text, so cited papers' percentages and p-values entered the
    # M4 inventory as if they were the authors' own numbers.
    # "ref"/"refs"/"references"/"ref-list" name a bibliography; a word that
    # merely STARTS with those letters does not: `(^|[^a-z])ref` classified
    # "refined_draft.txt" and "refresh_log.txt" as references, and their numbers
    # were swept as cited works' numbers instead of the authors' own.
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


def section_label(raw):
    """In-file section heading or display-item caption, else None."""
    s = raw.strip()
    if not s:
        return None
    # The caption tests come BEFORE the 60-character HEADING cap: a real legend
    # is often longer, and capping first attributed its metrics to the previous
    # section (the bug extract_acronyms.section_label already fixed).
    if _caption_line(raw, FIG_CAPTION_RE):
        return "figure legend"
    if _caption_line(raw, TABLE_CAPTION_RE):
        return "table"
    if len(s) > 60:
        return None
    # F101: LaTeX sectioning and emphasized Markdown headings are contexts too.
    _tex = re.match(r"^\\(?:section|subsection|subsubsection|chapter)\*?\s*\{([^{}]*)\}", s)
    if _tex:
        s = _tex.group(1)
    elif re.match(r"^\\begin\{abstract\}", s):
        return "abstract"
    s = re.sub(r"^#{1,6}\s*", "", s)
    s = re.sub(r"^(?:\*{1,2}|_{1,2})\s*", "", s)
    s = re.sub(r"\s*(?:\*{1,2}|_{1,2})$", "", s)
    s = s.rstrip(":.").strip()
    for label, pat in SECTION_PATTERNS:
        if pat.match(s):
            return label
    return None


def _similar_sentences(occs1, occs2):
    """Heuristic: same normalized sentence with different values, or same test
    name appears in both excerpts."""
    def norm(ex):
        ex = re.sub(r"\d", "#", ex)
        return re.sub(r"[^a-z#]", "", ex.lower())
    for o1 in occs1[:3]:
        for o2 in occs2[:3]:
            n1, n2 = norm(o1["excerpt"]), norm(o2["excerpt"])
            if n1 and (n1 == n2 or (len(n1) > 40 and n1[:40] == n2[:40])):
                return True
            toks1 = set(re.findall(r"[A-Za-z]{4,}", o1["excerpt"].lower()))
            toks2 = set(re.findall(r"[A-Za-z]{4,}", o2["excerpt"].lower()))
            shared = toks1 & toks2
            if len(shared) >= 4 and "respectively" not in (o1["excerpt"] + o2["excerpt"]):
                return True
    return False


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


def _symlink_path_component(path):
    """Return the first symlinked component of `path`, or "" if none.

    Checks every component from the filesystem root, not only the leaf, so an
    output/work/corpus path under a symlinked ancestor (`<link>/sub`) cannot be
    followed outside the intended tree before any directory is created (R01).
    """
    path = os.path.abspath(path)
    head, tail = os.path.split(path)
    parts = []
    while tail:
        parts.append(tail)
        head, tail = os.path.split(head)
    if head:
        parts.append(head)
    cur = ""
    for part in reversed(parts):
        cur = os.path.join(cur, part) if cur else part
        if os.path.islink(cur):
            return cur
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    work = os.path.abspath(args.work)
    out = os.path.abspath(args.out) if args.out else os.path.dirname(work.rstrip("/"))
    corpus = os.path.join(work, "corpus")
    art_dir = os.path.join(out, "artifacts")
    for _label, _path in (("work", work), ("corpus", corpus), ("out", out)):
        _link = _symlink_path_component(_path)
        if _link:
            print("ERROR: %s path has a symlink component; refusing to read "
                  "or write outside the intended tree: %s" % (_label, _link))
            sys.exit(2)
    # Validate --work BEFORE creating anything: an invalid WORK used to leave a
    # fresh artifact tree behind (F84). A symlinked artifacts directory is a
    # write outside the work tree; refuse it rather than follow it (F77).
    if not os.path.isdir(corpus):
        print("ERROR: corpus dir not found: %s" % corpus)
        sys.exit(2)

    # Refuse a non-directory --out leaf as well (F36); symlinked components
    # (the leaf or any ancestor) were already refused above (R01).
    if os.path.lexists(out) and not os.path.isdir(out):
        print("ERROR: output path is not a directory: %s" % out)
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

    metrics = defaultdict(list)     # (label, value) -> occurrences
    accessions = defaultdict(list)
    versions = defaultdict(list)
    descending_ranges = []
    reference_notes = []

    for fname in sorted(os.listdir(corpus)):
        if not fname.endswith(".txt"):
            continue
        if is_non_manuscript(fname):
            continue  # evidence/feedback/response text is not a metric source
        role = classify_context(fname)
        if role == "references":
            continue  # a reference list is not the authors' own metric source
        try:
            # Open once with O_NOFOLLOW/O_NONBLOCK and prove the descriptor
            # is regular (F51); lstat-then-open left a FIFO/symlink swap race.
            _text = _read_regular_text(os.path.join(corpus, fname))
            _zb_lines = field_marker_lines(_text)
            _text = mask_field_markers(_text)
            if fname.lower().endswith((".tex.txt", ".ltx.txt")):
                # LaTeX comments/verbatim/\verb are not manuscript prose: a
                # commented-out `% p = 0.001` must not become an M4 divergence
                # candidate, and one shared helper keeps M4's source text in
                # parity with M2/M1/M8 (F13).
                lines = blank_tex_verbatim(_text).split("\n")
            else:
                lines = _text.split("\n")
        except OSError as e:
            print("WARNING: file-unreadable: %s: %s" % (fname, e), file=sys.stderr)
            continue
        region = find_reference_region(lines, zotero_bibl_lines=_zb_lines)
        if region:
            reference_notes.append("%s lines %d-%d (%s)" % (
                fname, region[0] + 1, region[1], region[2]))
        current = role
        for li, raw in enumerate(lines, 1):
            if region and region[0] <= li - 1 < region[1]:
                continue
            label = section_label(raw)
            if label == "references":
                continue  # heading line; the region covers the list itself
            if label:
                current = label
            elif current == "references":
                current = role  # never stay stuck on the reference section
            if raw.lstrip().startswith("### corpus-marker:"):
                # Only the converter's synthetic header/footer/sheet marker is
                # skipped; a real markdown H3 can carry a definition or a claim
                # (F47).
                continue
            ctx = current
            for label, pat in LABEL_PATTERNS:
                for m in pat.finditer(raw):
                    val = m.group(1) if m.lastindex else m.group(0)
                    if label == "p-value":
                        # The comparator is part of the claim: `p = 0.05`,
                        # `p < 0.05` and `p > 0.05` are different assertions
                        # that used to share one numeric key (F-030). Equality
                        # keeps the bare number so existing rows stay stable.
                        _pre = raw[m.start():m.start(1)]
                        _om = re.search(r"(<=|>=|[=<>\u2264\u2265]|\bof\b)", _pre)
                        _op = _om.group(1) if _om else "="
                        if _op.lower() != "of" and _op != "=":
                            val = _op + val
                    if label == "percentage" and (
                            re.match(r"\s*(?:CI|confidence)\b", raw[m.end():], re.I)
                            or re.search(r"(?:CI|confidence)\s*$", raw[:m.start()], re.I)):
                        continue  # "95% CI" / "CI 95%" is a level, not a metric
                    if label == "CI" and m.lastindex and m.group(2):
                        val = "%s-%s" % (m.group(1), m.group(2))
                        try:
                            _lo = float(m.group(1).replace("\u2212", "-"))
                            _hi = float(m.group(2).replace("\u2212", "-"))
                        except ValueError:
                            _lo = _hi = None
                        if _lo is not None and _lo > _hi:
                            # A lower bound above the upper bound is the same
                            # ordered-interval defect as a reversed physical
                            # range; the CI path used to store only the string
                            # and never run this check.
                            descending_ranges.append({
                                "file": fname, "line": li, "unit": "CI",
                                "low": m.group(1), "high": m.group(2),
                                "context": ctx, "excerpt": raw.strip()[:200]})
                    metrics[(label, _metric_key(label, val))].append({
                        "file": fname, "line": li, "context": ctx,
                        "excerpt": raw.strip()[:120]})
            for m in ACCESSION_RE.finditer(raw):
                accessions[m.group(1)].append({"file": fname, "line": li,
                                               "excerpt": raw.strip()[:120]})
            for m in VERSION_RE.finditer(raw):
                versions[m.group(1)].append({"file": fname, "line": li,
                                             "excerpt": raw.strip()[:120]})
            for m in RANGE_RE.finditer(raw):
                u1, u2 = m.group("u1").casefold(), m.group("u2").casefold()
                # Any unit spelled the same on both ends is a range: the short
                # whitelist dropped mg/L, mmol/L, µg/mL and the Greek-mu forms
                # that casefold produces from the micro sign.
                if u1 != u2:
                    continue
                try:
                    low = float(m.group("low").replace("\u2212", "-"))
                    high = float(m.group("high").replace("\u2212", "-"))
                except ValueError:
                    continue
                if low > high:
                    descending_ranges.append({
                        "file": fname, "line": li, "unit": m.group("u1"),
                        "low": m.group("low"), "high": m.group("high"),
                        "context": ctx, "excerpt": raw.strip()[:200]})

    # conflicts: same label, different values, in different contexts/files
    by_label = defaultdict(lambda: defaultdict(list))
    for (label, val), occs in metrics.items():
        by_label[label][val].extend(occs)
    conflicts = []
    candidates = []
    for label, vals in by_label.items():
        if len(vals) < 2:
            continue
        # 1) near-identical sentences with different values → strong conflict
        for v1, o1 in vals.items():
            for v2, o2 in vals.items():
                if v1 < v2 and _similar_sentences(o1, o2):
                    conflicts.append({"label": label, "values": [v1, v2],
                                      "occ1": o1[0], "occ2": o2[0]})
        # 2) same label, different values across contexts → audit candidate
        #    (abstract vs results vs legend is the classic long-range miss)
        if label in ("p-value", "AUC", "R2", "CI", "n"):
            vals_by_ctx = {}
            for v, occs in vals.items():
                for o in occs:
                    vals_by_ctx.setdefault(o["context"], set()).add(v)
            multi = any(len(v) > 1 for v in vals_by_ctx.values())
            differs_across = len({frozenset(v) for v in vals_by_ctx.values()}) > 1
            if multi or differs_across:
                candidates.append({
                    "label": label,
                    "values_by_context": {k: sorted(v) for k, v in vals_by_ctx.items()},
                    "note": "same label reported with different values across contexts — audit against the conflict priority"})

    md = ["# M4 — NUMBERS & METRICS INVENTORY (artifact)", "",
          "Reference-list regions skipped (boundary is explicit, never silent):",
          ] + (["- " + n for n in reference_notes] or ["- none"]) + [
          "",
          "## Labeled metrics", "",
          "| label | value | occurrences (file:line, context) |", "|---|---|---|"]
    for (label, val), occs in sorted(metrics.items()):
        locs = "; ".join("%s:%d (%s)" % (o["file"], o["line"], o["context"]) for o in occs[:12])
        md.append("| %s | %s | %s |" % (_md_cell(label), _md_cell(val), _md_cell(locs)))
    md += ["", "## Accession numbers", "", "| accession | occurrences |", "|---|---|"]
    for acc, occs in sorted(accessions.items()):
        locs = "; ".join("%s:%d" % (o["file"], o["line"]) for o in occs[:12])
        md.append("| %s | %s |" % (_md_cell(acc), _md_cell(locs)))
    md += ["", "## Software versions", "", "| version | occurrences |", "|---|---|"]
    for v, occs in sorted(versions.items()):
        locs = "; ".join("%s:%d" % (o["file"], o["line"]) for o in occs[:12])
        md.append("| %s | %s |" % (_md_cell(v), _md_cell(locs)))
    md += ["", "## Auto-flagged same-label value conflicts (audit each)", ""]
    if conflicts:
        for c in conflicts:
            md.append("- **%s**: %s vs %s — %s:%d vs %s:%d" % (
                c["label"], c["values"][0], c["values"][1],
                c["occ1"]["file"], c["occ1"]["line"], c["occ2"]["file"], c["occ2"]["line"]))
    else:
        md.append("- none auto-flagged.")
    md += ["", "## Cross-context value divergences (audit each against the conflict priority)", ""]
    if candidates:
        for c in candidates:
            md.append("- **%s** — %s" % (c["label"], "; ".join(
                "%s: [%s]" % (ctx, ", ".join(vs)) for ctx, vs in c["values_by_context"].items())))
    else:
        md.append("- none.")
    md += ["", "## Descending numeric ranges (audit each: interval vs directional sequence)", ""]
    if descending_ranges:
        for r in descending_ranges:
            md.append("- %s:%d (%s): %s %s to %s %s — %s" % (
                r["file"], r["line"], r["context"], r["low"], r["unit"],
                r["high"], r["unit"], _md_cell(r["excerpt"])))
    else:
        md.append("- none.")

    try:
        _write_text_atomic(os.path.join(art_dir, "M4_numbers.md"),
                           "\n".join(md) + "\n")
        _write_text_atomic(os.path.join(art_dir, "M4_numbers.json"), json.dumps(
            {"metrics": [{"label": k[0], "value": k[1], "occurrences": v}
                         for k, v in sorted(metrics.items())],
             "accessions": dict(accessions), "versions": dict(versions),
             "auto_conflicts": conflicts,
             "cross_context_divergences": candidates,
             "descending_ranges": descending_ranges}, indent=2))
    except OSError as e:
        print("ERROR: cannot write artifacts in %s: %s" % (art_dir, e))
        sys.exit(2)
    print("M4 artifact: %d metric values, %d accessions, %d versions, %d conflicts, %d cross-context divergence candidates, %d descending ranges." % (
        len(metrics), len(accessions), len(versions), len(conflicts), len(candidates),
        len(descending_ranges)))


if __name__ == "__main__":
    main()
