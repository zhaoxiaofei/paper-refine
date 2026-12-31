"""Text rules shared by the standalone review skill and pipeline M19 scan."""
from __future__ import annotations

import math
import re


# The converter keeps Zotero/live field instructions as `[[FIELD: ...]]`
# markers; their JSON bodies are not corpus prose.
ZOTERO_BIBL_LINE_RE = re.compile(r"^\s*\[\[(?:FIELD:.*?)?ZOTERO_BIBL", re.I)


def field_marker_spans(text: str) -> list:
    """(start, end) spans of `[[FIELD: ...]]` markers.

    A Zotero CSL instruction carries JSON whose arrays may contain `]]`
    (`"date-parts":[[2024,3,4]]`), so a non-greedy `.*?` stopped inside the
    JSON and left the tail of the bibliography marker in the prose. Track
    brace depth and JSON double-quoted strings while scanning for the real
    closing `]]`.
    """
    src = str(text or "")
    spans = []
    i = 0
    n = len(src)
    while i < n:
        start = src.find("[[FIELD:", i)
        if start < 0:
            break
        j = start + len("[[FIELD:")
        depth = 0
        quote = False
        end = None
        while j < n:
            ch = src[j]
            if quote:
                if ch == "\\":
                    j += 2
                    continue
                if ch == '"':
                    quote = False
                j += 1
                continue
            if ch == '"':
                quote = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth = max(0, depth - 1)
            elif ch == "]" and depth == 0 and src.startswith("]]", j):
                end = j + 2
                break
            j += 1
        if end is None:
            break
        spans.append((start, end))
        i = end
    return spans


def mask_field_markers(text: str) -> str:
    """Blank `[[FIELD: ...]]` bodies, preserving newlines and line numbers."""
    src = str(text or "")
    spans = field_marker_spans(src)
    if not spans:
        return src
    out = []
    pos = 0
    for a, b in spans:
        out.append(src[pos:a])
        out.append(re.sub(r"[^\n]", " ", src[a:b]))
        pos = b
    out.append(src[pos:])
    return "".join(out)


def field_marker_lines(text: str, needle: str = "ZOTERO_BIBL") -> set:
    """0-based line indices occupied by field markers containing `needle`."""
    src = str(text or "")
    out = set()
    for a, b in field_marker_spans(src):
        if needle in src[a:b]:
            lo = src.count("\n", 0, a)
            hi = src.count("\n", 0, b)
            out.update(range(lo, hi + 1))
    return out


# ---------------------------------------------------------------------------
# Shared LaTeX source handling and reference-entry recognition (F12/F13).
# Every review extractor imports these from their own directory so one corpus
# produces the same source text and the same reference-region boundary in
# M1/M2/M4/M8/M26 (the sibling copies had drifted: only citations handled
# inline \verb, commented fences, unclosed verbatim and \endinput; only
# citations recognised a lowercase nobiliary author entry).
# ---------------------------------------------------------------------------
TEX_BEGIN_VERBATIM_RE = re.compile(
    r"\\begin\s*\{(?P<env>verbatim\*?|lstlisting\*?|minted\*?|Verbatim\*?|comment)\}")
TEX_INLINE_VER_RE = re.compile(
    r"\\mintinline\*?(?:\[[^\[\]]*\]\s*)?\{[^{}]*\}\s*"
    r"(?:\{[^{}]*\}|(?P<md>[^\sA-Za-z])"
    r"(?:\\.|(?!(?P=md))[\s\S])*?(?P=md))"
    r"|\\(?:verb|lstinline)\*?(?:\[[^\[\]]*\]\s*)?"
    r"(?:\{[^{}]*\}|(?P<vd>[^\sA-Za-z])"
    r"(?:\\.|(?!(?P=vd))[\s\S])*?(?P=vd))")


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
    r"""The compilable part of a LaTeX source (line count preserved).

    A `%` comment (any unescaped `%` to the end of the line), an inline
    `\verb`/`\lstinline` sample and a verbatim/listing/comment body are not
    manuscript text; text after `\endinput` is never compiled. Every line is
    replaced in place so reported line numbers stay the source's own.
    """
    kept, in_verbatim, ended = [], None, False
    for line in str(text or "").split("\n"):
        if ended:
            kept.append("")
            continue
        if in_verbatim is not None:
            end = re.search(r"\\end\s*\{" + re.escape(in_verbatim) + r"\}", line)
            if end is None:
                kept.append("")
                continue
            in_verbatim = None
            line = line[end.end():]
        # Inline verbatim is not source content. Blank it BEFORE the comment
        # scan, because a `%` inside the sample is still sample text.
        line = TEX_INLINE_VER_RE.sub(
            lambda m: (" " if m.start() and m.end() < len(line)
                       and not line[m.start() - 1].isspace()
                       and not line[m.end()].isspace() else ""), line)
        # Strip the comment BEFORE looking for the environment fence: a
        # commented-out `% \begin{verbatim}` used to blank the rest of the file.
        line = strip_tex_comment(line)
        endinput = re.search(r"\\endinput\b", line)
        if endinput:
            kept.append(line[:endinput.start()])
            ended = True
            continue
        # Process EVERY begin/end pair on the line, not just the first: a second
        # pair used to survive as prose (F01).
        rest = line
        while True:
            m = TEX_BEGIN_VERBATIM_RE.search(rest)
            if not m:
                break
            end = re.search(r"\\end\s*\{" + re.escape(m.group("env")) + r"\}",
                            rest[m.end():])
            if end:
                rest = rest[: m.start()] + rest[m.end() + end.end():]
                continue
            rest = rest[: m.start()]
            in_verbatim = m.group("env")
            break
        kept.append(rest)
    return "\n".join(kept)


NUM_ENTRY_RE = re.compile(
    r"^\s*(?:[\[(]\d{1,3}[\].)]\s*|\d{1,3}[.)\]]\s+)")
BULLET_ENTRY_RE = re.compile(r"^\s*[-*\u2022]\s+\S")
YEAR_RE = re.compile(r"\b(?:1[5-9]|20)\d{2}[a-z]?\b")
ENTRY_HINT_RE = re.compile(
    r"(\bdoi\b|https?://|arxiv|biorxiv|medrxiv|preprint|\bet al\.?\b|\bpp?\.\s*\d+)",
    re.I)
AUTHOR_START_RE = re.compile(
    r"^\s*[A-Z][A-Za-z'\-]+,\s*(?:[A-Z]\.|[A-Z][a-z]+)")
_ENTRY_AUTHOR_RE = re.compile(
    r"^\s*[A-Z][A-Za-z'\-]+(?:\s+[A-Z]{1,3}[,.]|\s+[A-Z]\.|\s*,\s*(?:[A-Z]\.|[A-Z][a-z]+))")
# A new entry may start with a lowercase nobiliary particle ("van der Waals,
# J. (2020). ..."); without this test the reference region ended at that entry
# and the rest of the bibliography was swept as prose (F12).
NOBILIARY_ENTRY_RE = re.compile(
    r"^(?:van|von|de|del|della|der|den|da|di|du|le|la|dos|das|ten|ter|zu)\b"
    r"[^()]{0,80}\((?:19|20)\d{2}\)")


def looks_like_reference_entry(s):
    """The ONE reference-entry recognizer shared by every review extractor."""
    if NUM_ENTRY_RE.match(s) or BULLET_ENTRY_RE.match(s):
        return True
    if NOBILIARY_ENTRY_RE.match(s):
        return True
    if _ENTRY_AUTHOR_RE.match(s) or AUTHOR_START_RE.match(s):
        return True
    if re.search(r"\bdoi\b|https?://", s, re.I):
        return True
    if YEAR_RE.search(s) and re.search(r"\b\d+\s*[:(]\s*\d+", s):
        return True
    if re.match(r"^\s*(?:[A-Z][\w'\u2019\-&.]+\s+){2,}\(?(?:19|20)\d{2}\)?\s*[.;:,)]", s):
        return True
    return False


def count_words(text: str) -> int:
    """Maximal runs of non-space characters; a newline is a space."""
    return len(re.findall(r"\S+", text or ""))


def lenient_cap(base: int, factor: float) -> int:
    """Largest integer word count within `base` relaxed by `factor`."""
    # floor(base*factor), tolerant of the float representation error that made
    # "100 words +15%" 114.99999999999999 -> 114 instead of 115. This must stay
    # consistent at the rounding boundary for both callers.
    return math.floor(float(base) * float(factor) + 1e-9)


# Inline verbatim is CODE, not prose (`\verb|x y|`, `\lstinline[opts]{x y}`):
# the command-name stripper removed only the command, so the delimiters and the
# code tokens would otherwise stay in the prose count.
# Both helpers share the SAME inline-verbatim parser (F07/F09/F46):
# any non-letter delimiter (including digits), and mintinline/lstinline/verb.
TEX_INLINE_VERBATIM = TEX_INLINE_VER_RE
TEX_INLINE_VER = TEX_INLINE_VER_RE
TEX_INLINE_VERB_RE = TEX_INLINE_VER_RE
TEX_INLINE_VERB = TEX_INLINE_VER_RE
# `\code{...}` is inline verbatim like \verb/\lstinline. The command-name
# stripper removed only `\code`, leaving the body as prose and producing false
# spelling findings on code identifiers (F19).
TEX_INLINE_CODE = re.compile(r"\\code\*?(?:\[[^\[\]]*\]\s*)?\{[^{}]*\}")


def strip_latex(text: str) -> str:
    """Prose of a LaTeX line: commands removed, math blanked, braces as spaces."""
    # The OPTIONAL arguments come first: the brace-only pattern left `[p.5]` and
    # `x` behind as prose for `\cite[p.5]{x}` (and for the `\citep[see][p.5]{x}`
    # form), so M19 counted phantom words on exactly the manuscripts whose
    # counting must be trusted.
    # `[a-zA-Z]*ref` covers the whole reference family (`\pageref{p12}`,
    # `\eqref{}`, `\autoref{}`, `\cref{}`): the bare `ref` alternative missed
    # every prefixed form, so `\pageref{p12}` left the phantom word `p12` in the
    # M19 count. An ESCAPED dollar (`\$5`) is a literal, not math: the math
    # pattern is lookbehind-guarded.
    # The CITATION family is matched case-insensitively and on BOTH sides of
    # `cite`: the biblatex-prefixed commands (`\nocite`, `\autocite`,
    # `\parencite`, `\textcite`, `\footcite`) and the capitalized natbib forms
    # (`\Cite`, `\Citet`, `\Citep`) used to leave their keys as prose.
    text = re.sub(r"\\(?:[a-zA-Z]*cite[a-zA-Z]*|[a-zA-Z]*ref|label|url|href)\*?\s*"
                  r"(?:\[[^\[\]]*\]\s*)*\{[^{}]*\}", " ", text, flags=re.I)
    text = TEX_INLINE_VERBATIM.sub(" ", text)
    text = TEX_INLINE_VERB.sub(" ", text)
    text = TEX_INLINE_CODE.sub(" ", text)
    # A colour, font or graphics-file argument is an identifier, not prose.
    text = re.sub(r"\\(?:includegraphics|includesvg|includepdf)\*?\s*"
                  r"(?:\[[^\[\]]*\]\s*)*\{[^{}]*\}", " ", text, flags=re.I)
    text = re.sub(r"\\textcolor\s*(?:\[[^\[\]]*\]\s*)*\{[^{}]*\}", " ", text,
                  flags=re.I)
    text = re.sub(r"\\colorbox\s*(?:\[[^\[\]]*\]\s*)*\{[^{}]*\}", " ", text,
                  flags=re.I)
    text = re.sub(r"\\fcolorbox\s*(?:\[[^\[\]]*\]\s*)*\{[^{}]*\}\s*\{[^{}]*\}",
                  " ", text, flags=re.I)
    text = re.sub(r"\\(?:color|pagecolor)\s*(?:\[[^\[\]]*\]\s*)*\{[^{}]*\}",
                  " ", text, flags=re.I)
    text = re.sub(r"\\definecolor\s*(?:\[[^\[\]]*\]\s*)*"
                  r"(?:\{[^{}]*\}\s*){3}", " ", text, flags=re.I)
    # Inline and single-line display math (`$p<0.05$`, `\(x\)`, `\[x\]`) is not
    # prose; only the command names used to be stripped, so the body's tokens
    # were counted.
    # An even run of backslashes before the math is a line break, not an
    # escape: `\\$x$` is still math, `\$5` is a literal dollar.
    text = re.sub(r"(?<!\\)(?:\\\\)*\$\$[\s\S]*?\$\$"
                  r"|(?<!\\)(?:\\\\)*\$[^$]*\$|\\\[[\s\S]*?\\\]|"
                  r"\\\([\s\S]*?\\\)", " ",
                  text)
    text = re.sub(r"\\[a-zA-Z@]+\*?", " ", text)
    # Escaped literal braces are visible punctuation; grouping braces are not.
    text = re.sub(r"\\([{}])|[{}]", lambda m: m.group(1) or " ", text)
    return re.sub(r"\s+", " ", text).strip()


ABSTRACT_HEAD = re.compile(
    r"^\s*(?:\d+(?:\.\d+)*[.)]?\s*)?(?:abstract|summary)\s*[:.\u2014\u2013-]?\s*$", re.I)


INLINE_ABSTRACT_HEAD = re.compile(
    r"^\s*(?:\d+(?:\.\d+)*[.)]?\s*)?(?:abstract|summary)\s*[:.\u2014\u2013-]\s*(\S.*)$",
    re.I)


MAIN_START = re.compile(
    r"^\s*(?:\d+(?:\.\d+)*[.)]?\s*)?(?:introduction|main text|background)\s*[:.\u2014\u2013-]?\s*$",
    re.I)

# A STRUCTURED abstract labels its own paragraphs ("Background:", "Methods:",
# "Results:", "Conclusions:").  Those labels spell like body section headings,
# so the abstract-end scan ended the abstract at the first label: a structured
# abstract measured 0 words and its body was charged to the main text (F265).
# A label inside the abstract's own block is a label, not a section boundary;
# one that follows a blank line after abstract prose is a real boundary.
STRUCT_ABSTRACT_SUBHEAD = re.compile(
    r"^\s*(?:background|methods?|materials\s+(?:and|&)\s+methods?|"
    r"results?|conclusions?|objectives?|purposes?|aims?|importance|significance|"
    r"design|setting|participants?|interventions?|outcomes?|measurements?|"
    r"findings)\s*(?:[:.\u2014\u2013-])?\s*$", re.I)


SECTION_BOUND = re.compile(
    r"^\s*(?:\d+(?:\.\d+)*[.)]?\s*)?(?:abstract|summary|keywords?|introduction|background|"
    r"results?\s*(?:and|&)\s*discussion|results?|discussion|conclusions?|"
    r"methods?\s*(?:and|&)\s*materials?|materials (?:and|&) methods|online methods?|methods?|"
    r"star methods|experimental procedures|"
    r"(?:(?:supplementary|supplemental|extended\s+data|appendix)\s+)?"
    r"(?:references?|reference\s+list|bibliography|(?:literature|works) cited)|"
    r"figure legends?|acknowledg\w*|"
    r"author contributions?|"
    r"(?:data|code) availability|competing interests?|conflicts? of interest|funding|"
    r"supplementary (?:information|materials?|methods|figures|tables|notes?))"
    r"\s*[:.\u2014\u2013-]?\s*$", re.I)


SECTION_KIND_RES = (
    ("methods", re.compile(
        r"^\s*(?:\d+(?:\.\d+)*[.)]?\s*)?(?:methods?\s*(?:and|&)\s*materials?|"
        r"materials (?:and|&) methods|online methods?|methods?|"
        r"star methods|experimental procedures)\s*(?:[:.\u2014\u2013-]\s*|\s*$)", re.I)),
    ("references", re.compile(
        r"^\s*(?:\d+(?:\.\d+)*[.)]?\s*)?"
        r"(?:(?:supplementary|supplemental|extended\s+data|appendix)\s+)?"
        r"(?:references?|reference\s+list|bibliography|"
        r"(?:literature|works) cited)\s*"
        r"(?:[:.\u2014\u2013-]\s*|\s*$)", re.I)),
    ("figure-legends", re.compile(
        r"^\s*(?:\d+(?:\.\d+)*[.)]?\s*)?figure legends?\s*"
        r"(?:[:.\u2014\u2013-]\s*|\s*$)", re.I)),
    ("acknowledgements", re.compile(
        r"^\s*(?:\d+(?:\.\d+)*[.)]?\s*)?acknowledg\w*\s*(?:[:.\u2014\u2013-]\s*|\s*$)",
        re.I)),
    ("author-contributions", re.compile(
        r"^\s*(?:\d+(?:\.\d+)*[.)]?\s*)?author contributions?\s*"
        r"(?:[:.\u2014\u2013-]\s*|\s*$)", re.I)),
    ("data-availability", re.compile(
        r"^\s*(?:\d+(?:\.\d+)*[.)]?\s*)?(?:data|code) availability\s*"
        r"(?:[:.\u2014\u2013-]\s*|\s*$)", re.I)),
    ("competing-interests", re.compile(
        r"^\s*(?:\d+(?:\.\d+)*[.)]?\s*)?(?:competing interests?|conflicts? of interest)\s*"
        r"(?:[:.\u2014\u2013-]\s*|\s*$)", re.I)),
    ("funding", re.compile(
        r"^\s*(?:\d+(?:\.\d+)*[.)]?\s*)?funding\s*(?:[:.\u2014\u2013-]\s*|\s*$)", re.I)),
    ("supplementary", re.compile(
        r"^\s*(?:\d+(?:\.\d+)*[.)]?\s*)?supplementary "
        r"(?:information|materials?|methods|figures|tables|notes?)\s*"
        r"(?:[:.\u2014\u2013-]\s*|\s*$)", re.I)),
)


KEYWORDS = re.compile(
    # The optional section number is the one thing count_words.KEYWORDS accepts
    # that this twin used to reject: "2 Keywords: ..." was body text here and a
    # keyword boundary there, so the two M19 counters disagreed on the abstract.
    r"^\s*(?:\d+(?:\.\d+)*[.)]?\s*)?(?:key\s?words?)\s*(?:[:.\u2014\u2013-]|$)", re.I)


def heading_text(line: str) -> str:
    text = re.sub(r"^\s*#{1,6}\s+", "", (line or "").strip())
    m = re.match(r"^(\*\*|__|\*|_)(\S.*?)\1(.*)$", text)
    if m and m.group(2).strip():
        text = (m.group(2) + m.group(3)).strip()
    return text


def section_kind(line: str) -> str:
    """The M19 counting-convention kind of a boundary heading ("" when not one)."""
    text = heading_text(line)
    if not text:
        return ""
    for kind, pattern in SECTION_KIND_RES:
        if pattern.match(text):
            return kind
    return ""


def keyword_continuation(line: str) -> bool:
    """Does this line continue the keyword LIST, or start the body?

    A comma/semicolon list of short items is a continuation; a comma-bearing
    sentence is body; a short lowercase unpunctuated line is a list.
    """
    text = (line or "").strip()
    if not text:
        return False
    words = text.split()
    if "," in text or ";" in text:
        parts = [p.strip() for p in re.split(r"[,;]", text) if p.strip()]
        return (bool(parts) and not re.search(r"[.!?]\s*$", text)
                and (text[:1].islower() or len(parts[0].split()) <= 1)
                and 2 <= len(parts) <= 20 and len(words) <= 24
                and all(len(p.split()) <= 4 for p in parts))
    if re.search(r"[.!?]\s*$", text):
        return False
    return len(words) <= 4 and text[:1].islower()


def section_bounds(lines, abstract_end=None):
    """Return abstract and main heading boundaries, stripping an inline Abstract label."""
    n = len(lines)

    abs_start = abs_end = None
    inline_abs = False
    for i in range(n):
        heading = heading_text(lines[i])
        inline = INLINE_ABSTRACT_HEAD.match(heading)
        if inline:
            # Keep the remainder as the abstract's first paragraph; the
            # heading itself is not text.
            lines[i] = inline.group(1)
            abs_start, inline_abs = i, True
            break
        if ABSTRACT_HEAD.match(heading):
            abs_start = i + 1
            break
        # "Summary" is also a common CLOSING heading. Once a body heading has
        # appeared (Introduction/Background or any excluded section kind), a
        # later "Summary" is a concluding section, not a second abstract: the
        # old whole-document search took it as abs_start=end-of-document and
        # removed the body before it (the 2026-10-28 audit's F35).
        if MAIN_START.match(heading) or section_kind(heading):
            break
    if abs_start is not None:
        if abstract_end is not None:
            abs_end = max(abs_start, min(int(abstract_end), n))
        else:
            j = abs_start
            seen_text = inline_abs
            first_blank = None
            prev_blank = False
            boundary = False
            while j < n:
                line = (lines[j] or "").strip()
                heading = heading_text(line)
                if SECTION_BOUND.match(heading) or \
                        MAIN_START.match(heading) or KEYWORDS.match(heading):
                    # A structured-abstract label is part of the abstract
                    # block, not its end (F265).  It is a heading, not prose:
                    # blank it so the abstract row counts only its text, then
                    # keep scanning for the real section boundary.
                    if STRUCT_ABSTRACT_SUBHEAD.match(heading) and \
                            (not seen_text or not prev_blank):
                        lines[j] = ""
                        prev_blank = False
                        j += 1
                        continue
                    boundary = True
                    break
                if not line:
                    if seen_text and first_blank is None:
                        first_blank = j
                    prev_blank = True
                    j += 1              # leading blanks right after the heading
                    continue
                seen_text = True
                prev_blank = False
                j += 1
            # A multi-paragraph abstract is legitimate; only a document
            # with no section boundary at all falls back to its first
            # blank line, so the later paragraphs are not charged to the
            # main text.
            if not boundary and first_blank is not None:
                j = first_blank
            abs_end = j
    main_start = None
    for i in range(n):
        if MAIN_START.match(heading_text(lines[i])):
            main_start = i + 1
            break
    return abs_start, abs_end, main_start


def main_text_lines(lines, bounds, excludes, *, normalize_keywords=False):
    """Return the start, included-line mask, and presence of an excluded heading."""
    abs_start, abs_end, main_start = bounds
    include_abstract = "abstract" not in excludes
    n = len(lines)
    if abs_start is not None:
        start = abs_start if include_abstract else abs_end
    elif main_start is not None:
        start = main_start
    else:
        start = 0
    # The abstract block ends ON the next heading line ("Introduction" in most
    # venues' Articles, which is written without a heading in the final layout).
    # Build the counted set line by line: an excluded section heading starts a
    # skip, and a later heading whose kind the venue does NOT exclude resumes
    # the count. Truncating at the first excluded heading dropped a Results or
    # Discussion section after a mid-paper Methods block even though the
    # profile says that kind is inside the count.
    included = [False] * n
    excluded_now = False
    end_found = False
    in_keyword_block = False
    for i in range(start, n):
        line = (lines[i] or "").strip()
        heading = heading_text(line)
        if normalize_keywords:
            line = heading
        if KEYWORDS.match(heading):
            # A Keywords line is a boundary, not a section kind: the generic
            # branch below reset `excluded_now` for it, which put the keyword
            # list (and any Methods prose after it) back into the main-text
            # count.
            in_keyword_block = True
            excluded_now = True
            continue
        if in_keyword_block:
            if not line:
                in_keyword_block = False
                excluded_now = False
                continue
            if keyword_continuation(line):
                continue                # a wrapped keyword list is not prose
            # A non-empty line that is not a keyword continuation ends the
            # block AND is body text. The old branch kept skipping every such
            # line until a blank or a heading, so a Brief Communication written
            # as "Keywords: ..." immediately followed by its body (no blank
            # line, no headings) lost the whole body and reported 0 main-text
            # words (the 2026-10-28 audit's F34).
            in_keyword_block = False
            excluded_now = False
        if SECTION_BOUND.match(heading) or \
                MAIN_START.match(heading):
            in_keyword_block = False
            kind = section_kind(heading)
            if kind and kind in excludes:
                excluded_now = True
                end_found = True
            else:
                excluded_now = False
            continue
        included[i] = not excluded_now
    return start, included, end_found


def count_main_text(lines, start, included, caption_spans, caption_counter=count_words):
    """Count the included prose and subtract captions only where the prose includes them."""
    body = " ".join(lines[i] for i in range(start, len(lines)) if included[i])
    caption_words = 0
    for first, last in caption_spans:
        span = [lines[i] for i in range(max(first, start), min(last, len(lines)))
                if included[i]]
        if span:
            caption_words += caption_counter(" ".join(span))
    return max(0, count_words(body) - caption_words), caption_words
