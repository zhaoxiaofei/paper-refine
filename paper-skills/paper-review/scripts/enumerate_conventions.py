#!/usr/bin/env python3
"""enumerate_conventions.py — M26 house-style/orthographic convention ledger.

Used by:
  paper-review  — M26 house-style/orthographic convention sweep: every
                occurrence of a US/UK spelling, hyphenation or preverb variant
                is enumerated BEFORE any judgement, so the reviewer decides ONE
                authoritative form per family and files one finding per
                deviating occurrence (never one blanket finding).
  paper-revise  — the convention propagation pass after a substitution: re-run
                it over the revised corpus to prove every edited occurrence is
                gone (or carries a recorded reason).

Enumeration is two-layered:
  * a curated family list (US/UK spelling pairs that are real, stable
    alternatives: -ize/-ise, -yze/-yse, -or/-our, -er/-re, ae/e, oe/e,
    -logue/-log, -ement/-ment, and the -l/-ll inflection list);
  * data-driven candidates: tokens that become identical under the licensed
    orthographic transformations and whose alternative surface forms BOTH
    occur in the corpus (an unlisted family is exactly the case a curated list
    misses).
Hyphenation and preverb families (`re-analysis`/`reanalysis`,
`down-sample`/`downsample`, `multi-omics`/`multiomics`, ...) are derived from
the corpus the same way: surfaces that differ only by hyphens are one family.

The script NEVER decides. It writes:
  WORK/STYLE_VARIANTS.md    — one row per occurrence (family | variant |
                              document | line | excerpt | disposition)
  WORK/STYLE_VARIANTS.json  — the same rows, machine-readable
  WORK/STYLE_CONVENTIONS.md — the DECISION table the reviewer must fill
                              (family | surfaces seen | authoritative form |
                              basis | forbidden variants | disposition)
A family with only ONE surface form is not a finding and is only listed in the
decision table for the record.

stdlib-only. Usage:
  python enumerate_conventions.py --work ./guided_review/work
  python enumerate_conventions.py --work ./revised/work --corpus ./revised/work/corpus
  python enumerate_conventions.py --work ./guided_review/work --out ./guided_review/artifacts
  python enumerate_conventions.py --work ./guided_review/work --families my_families.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
import tempfile
from collections import Counter, defaultdict

from pathlib import Path

# Allow direct execution and import by filename.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from evidence_names import EVIDENCE_DIRNAMES, is_evidence as _is_evidence
    from manuscript_words import (latex_source_text, mask_field_markers,
                                  field_marker_lines, ZOTERO_BIBL_LINE_RE)
finally:
    sys.path.pop(0)

TEXT_EXTS = (".txt", ".md", ".tex", ".csv")
# Same plain-text budget as convert_corpus.py / the pipeline reader.
MAX_PLAIN_BYTES = 64 * 1024 * 1024


def _ize_family(stems, name="-ize/-ise verb family"):
    """Both the -ize and the -ise surface of every stem (stem ends in `iz`)."""
    variants = []
    for stem in stems:
        base = stem[:-2] if stem.endswith("iz") else stem
        for suffix in ("ize", "izes", "ized", "izing", "ization", "izations",
                       "ise", "ises", "ised", "ising", "isation", "isations"):
            variants.append(base + suffix)
    return name, variants


def _inflect(stem: str, suffix: str) -> str:
    """Append an inflection, dropping the silent -e before -ed/-ing.

    The old blind concatenation produced "centreed"/"centring" while the real
    UK forms are "centred"/"centring", so mixed centred/centered text was never
    enumerated.
    """
    if suffix == "ed" and stem.endswith("e"):
        return stem + "d"
    if suffix == "ing" and stem.endswith("e"):
        return stem[:-1] + "ing"
    return stem + suffix


def _pair_family(pairs, name, suffixes=("", "s")):
    variants = []
    for a, b in pairs:
        for suffix in suffixes:
            variants.append(_inflect(a, suffix))
            variants.append(_inflect(b, suffix))
    return name, variants


# Each family: (name, [surface forms]). Both spellings are listed explicitly
# (the family exists because the corpus may use either), and every surface is
# matched as a whole word, case-insensitively.
IZE_STEMS = ["normaliz", "characteriz", "organiz", "optimiz",
             "minimiz", "maximiz", "summariz", "prioritiz", "standardiz",
             "categoriz", "visualiz", "recogniz", "utiliz", "hypothesiz",
             "generaliz", "randomiz", "regulariz", "harmoniz", "synchroniz"]
YZE_STEMS = ["analy", "cataly", "hydroly", "electroly"]
OUR_PAIRS = [("color", "colour"), ("behavior", "behaviour"),
             ("favor", "favour"), ("labor", "labour"),
             ("neighbor", "neighbour"), ("humor", "humour"),
             ("tumor", "tumour"), ("vapor", "vapour"),
             ("vigor", "vigour"), ("odor", "odour"),
             ("colorimetric", "colourimetric")]
RE_PAIRS = [("center", "centre"), ("meter", "metre"), ("liter", "litre"),
            ("fiber", "fibre"), ("theater", "theatre"),
            ("caliber", "calibre"), ("somber", "sombre")]
AE_PAIRS = [("artifact", "artefact"), ("pediatric", "paediatric"),
            ("anesthesia", "anaesthesia"), ("anesthetic", "anaesthetic"),
            ("encyclopedia", "encyclopaedia"), ("edema", "oedema"),
            ("fetus", "foetus"), ("fetal", "foetal"),
            ("hemoglobin", "haemoglobin"), ("leukemia", "leukaemia"),
            ("maneuver", "manoeuvre"), ("diarrhea", "diarrhoea"),
            ("esophagus", "oesophagus"), ("aging", "ageing"),
            ("orthopedic", "orthopaedic"), ("etiology", "aetiology")]
LOGUE_PAIRS = [("catalog", "catalogue"), ("dialog", "dialogue"),
               ("analog", "analogue"), ("program", "programme")]
EMENT_PAIRS = [("judgment", "judgement"),
               ("acknowledgment", "acknowledgement")]
LL_PAIRS = [("labeled", "labelled"), ("labeling", "labelling"),
            ("modeled", "modelled"), ("modeling", "modelling"),
            ("traveled", "travelled"), ("traveling", "travelling"),
            ("traveler", "traveller"), ("canceled", "cancelled"),
            ("canceling", "cancelling"), ("focused", "focussed"),
            ("focusing", "focussing"), ("signaled", "signalled"),
            ("signaling", "signalling"), ("fueled", "fuelled"),
            ("counselor", "counsellor")]
ENCE_PAIRS = [("defense", "defence"), ("offense", "offence"),
              ("pretense", "pretence")]

CURATED_FAMILIES = [
    _ize_family(IZE_STEMS),
    ("-yze/-yse verb family",
     [stem + s for stem in YZE_STEMS
      for s in ("ze", "zes", "zed", "zing", "se", "ses", "sed", "sing")]),
    _pair_family(OUR_PAIRS, "-or/-our spelling family",
                 suffixes=("", "s", "ed", "ing", "al", "ous")),
    _pair_family(RE_PAIRS, "-er/-re spelling family",
                 suffixes=("", "s", "ed", "ing")),
    _pair_family(AE_PAIRS, "ae/e and oe/e spelling family", suffixes=("", "s")),
    _pair_family(LOGUE_PAIRS, "-logue/-log spelling family", suffixes=("", "s")),
    _pair_family(EMENT_PAIRS, "-ement/-ment spelling family", suffixes=("", "s")),
    ("-l/-ll inflection family", [v for pair in LL_PAIRS for v in pair]),
    _pair_family(ENCE_PAIRS, "-ance/-ence spelling family", suffixes=("", "s")),
    ("among/amongst, while/whilst",
     ["among", "amongst", "while", "whilst", "toward", "towards",
      "afterward", "afterwards", "forward", "forwards"]),
]


def _candidate_key(token: str) -> str:
    t = token
    t = re.sub(r"isation\b", "ization", t)
    t = re.sub(r"ises\b", "izes", t)
    t = re.sub(r"ised\b", "ized", t)
    t = re.sub(r"ising\b", "izing", t)
    t = re.sub(r"ise\b", "ize", t)
    t = re.sub(r"ysed\b", "yzed", t)
    t = re.sub(r"yses\b", "yzes", t)
    t = re.sub(r"ysing\b", "yzing", t)
    t = re.sub(r"yse\b", "yze", t)
    t = re.sub(r"our(s|al|able|ed|ing|ite|ism|ist)?\b", r"or\1", t)
    # NO data-driven ae/e or oe/e collapse here. Applied to a whole token those
    # substitutions fuse distinct proper names (Michael/Michel, Caesar/Cesar)
    # and unrelated words (phoenix/phenix), reporting a false spelling family
    # (F49). The licensed variants are the curated AE_PAIRS/OE_PAIRS list,
    # enumerated separately by collect_family_rows(); an unlisted pair is not
    # evidence of a convention.
    t = re.sub(r"logue\b", "log", t)
    t = re.sub(r"ement\b", "ment", t)
    t = re.sub(r"ll(ed|ing|er)\b", r"l\1", t)
    return t


# The reference list is a BIBLIOGRAPHY, not the author's prose: a UK/US or ae/e
# variant inside a cited title or journal name is not a manuscript convention
# family, and asking the author to harmonize it would edit a quotation (F48).
# The region is blanked line-for-line (never deleted) so artifact line numbers
# still point at the real file.
_REF_HEADING_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\*{1,2}|_{1,2})?\s*(?:\d+(?:\.\d+)*[.)]?\s*)?"
    r"(?:(?:supplementary|supplemental|extended\s+data|appendix)\s+)?"
    r"(?:references?|reference\s+list|bibliography|"
    r"(?:literature|works) cited)\s*(?:\*{1,2}|_{1,2})?"
    r"\s*(?:[:.\u2014\u2013-]\s*|\s*$)", re.I)
_REF_TEX_HEADING_RE = re.compile(
    r"^\s*\\(?:section|subsection|chapter)\*?\s*\{\s*(?:(?:supplementary|supplemental|extended\s+data|appendix)\s+)?(?:references?|bibliography)\s*\}"
    r"|^\s*\\begin\{thebibliography\}"
    r"|^\s*\\(?:bibliography|printbibliography)\b", re.I)
_REF_END_RE = re.compile(
    r"^\s*(?:#{1,6}\s+\S|\\section\*?\s*\{|\\end\{thebibliography\}"
    r"|(?:abstract|introduction|methods?|results?|discussion|conclusions?|"
    r"materials and methods|acknowledg\w*|"
    r"author contributions?|data availability|code availability|"
    r"competing interests?|conflicts? of interest|funding|supplementary(?:\s+\w+)?|"
    r"figure legends?)\s*(?::|\s*$))", re.I)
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


def _non_manuscript(name: str) -> bool:
    return _is_evidence(name, _NON_MANUSCRIPT_RE, _REPLY_RE)


def read_text_files(corpus: str):
    """(name, lines) for every text file under corpus, sorted by name."""
    out = []
    for root, _dirs, files in os.walk(corpus):
        for fname in sorted(files):
            if not fname.lower().endswith(TEXT_EXTS):
                continue
            path = os.path.join(root, fname)
            rel = os.path.relpath(path, corpus).replace(os.sep, "/")
            if _non_manuscript(rel):
                continue        # evidence / feedback / response text is not the manuscript
            try:
                # open() on a FIFO blocks forever before `except OSError` can
                # run; a corpus entry that is not a regular file is a recorded
                # gap, never a read.
                st = os.lstat(path)
                if not stat.S_ISREG(st.st_mode):
                    raise OSError("not a regular file")
                if st.st_size > MAX_PLAIN_BYTES:
                    raise OSError("over the %d MiB read budget"
                                  % (MAX_PLAIN_BYTES // (1024 * 1024)))
                with open(path, encoding="utf-8", errors="replace") as fh:
                    text = fh.read(MAX_PLAIN_BYTES + 1)
                if len(text) > MAX_PLAIN_BYTES:
                    raise OSError("over the %d MiB read budget"
                                  % (MAX_PLAIN_BYTES // (1024 * 1024)))
            except OSError as e:
                # A silently skipped corpus file certified a PARTIALLY unread
                # ledger (F133). Name it like the sibling extractors do.
                print(f"WARNING: file-unreadable: {rel}: {e}", file=sys.stderr)
                continue
            _zb_lines = field_marker_lines(text)
            if rel.lower().endswith((".tex", ".tex.txt", ".ltx", ".ltx.txt")):
                text = latex_source_text(text)
            text = mask_field_markers(text)
            lines = text.split("\n")
            in_refs = False
            for i, line in enumerate(lines):
                stripped = line.strip()
                if (i in _zb_lines or ZOTERO_BIBL_LINE_RE.match(stripped)
                        or _REF_HEADING_RE.match(stripped)
                        or _REF_TEX_HEADING_RE.match(stripped)):
                    in_refs = True
                elif in_refs and _REF_END_RE.match(stripped):
                    in_refs = False
                if in_refs:
                    lines[i] = ""
            out.append((rel, lines))
    out.sort(key=lambda p: p[0])
    return out


def _read_regular_text(path):
    """UTF-8 text of one regular file, refusing links and special files.

    `--families` is operator input; open() on a FIFO blocked the tool forever.
    Open once with O_NOFOLLOW/O_NONBLOCK and prove the DESCRIPTOR is regular.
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
        return b"".join(chunks).decode("utf-8")
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def load_families(path):
    """Optional project families: [{"family": ..., "variants": [...]}, ...]."""
    if not path:
        return []
    data = json.loads(_read_regular_text(path))
    fams = []
    for row in data if isinstance(data, list) else [data]:
        if not isinstance(row, dict):
            raise ValueError("each family row must be a JSON object")
        variants = row.get("variants")
        if variants is None:
            variants = []
        if not isinstance(variants, list) or not all(
                isinstance(v, str) and v.strip() for v in variants):
            raise ValueError("`variants` must be a list of non-empty strings")
        fams.append((str(row.get("family") or "project family"),
                     [v for v in variants]))
    return fams


def word_pattern(variant: str) -> re.Pattern:
    v = variant.strip()
    if not v:
        return None
    # The variant is literal text, not a pattern: "C++" (and "N.B.", "IL-6"),
    # interpolated raw, matched a lone "C" (or any character where "." sat) and
    # over-reported occurrences of the family.
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(v) + r"(?![A-Za-z0-9])",
                      re.IGNORECASE)


def collect_family_rows(docs, families):
    """One row per occurrence of every variant in the curated/project families."""
    rows = []
    for family, variants in families:
        # A family may list the same surface twice (an identity pair in the
        # curated list, or a project family that repeats one); dedupe so no
        # occurrence is reported twice.
        for variant in dict.fromkeys(variants):
            pat = word_pattern(variant)
            if pat is None:
                continue
            for name, lines in docs:
                for li, raw in enumerate(lines, 1):
                    for m in pat.finditer(raw):
                        rows.append({
                            "family": family,
                            "variant": m.group(0),
                            "pattern": variant,
                            "document": name,
                            "line": li,
                            "excerpt": raw.strip()[:140],
                        })
    return rows


def collect_candidates(docs, min_len=5, min_count=1):
    """Surface forms that collapse to one licensed key, with occurrence counts.

    Counts are REAL occurrence counts (the decision table's corpus-majority
    basis), and up to three example locations per surface are kept.
    """
    by_key = defaultdict(Counter)
    where = defaultdict(list)
    token_re = re.compile(r"[A-Za-z]{5,}")
    for name, lines in docs:
        for li, raw in enumerate(lines, 1):
            for m in token_re.finditer(raw):
                tok = m.group(0)
                if "-" in tok:
                    continue
                low = tok.lower()
                key = _candidate_key(low)
                # The CANONICAL surface belongs to its own family: the decision
                # below needs "two or more distinct surface forms", and the
                # surface that IS the licensed key is one of the two
                # (analysed/analyzed, colour/color). Skipping it left the layer
                # dead for exactly the canonical-versus-variant mixes it exists
                # to catch -- a corpus of `analysed` x2 + `analyzed` x2 produced
                # ZERO candidates. The `len(key) < min_len` floor is what keeps
                # the unanchored -our substitution from manufacturing families
                # out of short function words (four -> for has a 3-character
                # key and stays out).
                if len(key) < min_len:
                    continue
                by_key[key][low] += 1
                where[(key, low)].append((name, li, raw.strip()[:100]))
    cands = []
    for key, counter in sorted(by_key.items()):
        forms = sorted(counter)
        if len(forms) < 2:
            continue
        if min(counter.values()) < min_count:
            continue
        cands.append({"key": key, "forms": forms,
                      "counts": {f: counter[f] for f in forms},
                      "examples": {f: where[(key, f)][:3] for f in forms},
                      "occurrences": {f: where[(key, f)] for f in forms}})
    return cands


def collect_hyphen_families(docs, min_len=5):
    """Surfaces that differ only by hyphens (`re-analyzed` / `reanalyzed`).

    Hyphenated AND plain tokens are collected under the hyphen-stripped key, so
    a corpus that mixes the two surfaces reports the family; a group whose
    surfaces are all hyphenated differently (or all plain) is not a family.

    The criterion is "two distinct surfaces occur", NOT a per-surface frequency:
    --min-count prunes the noisy candidate layer only. Gating here dropped the
    documented `multi-omics` / `multiomics` case whenever one surface occurred
    once, while the sweep promises every deviating occurrence is a row.
    """
    forms = defaultdict(Counter)
    examples = defaultdict(list)
    tok_re = re.compile(r"[A-Za-z][A-Za-z-]{4,}")
    for name, lines in docs:
        for li, raw in enumerate(lines, 1):
            for m in tok_re.finditer(raw):
                tok = m.group(0).strip("-")
                key = tok.lower().replace("-", "")
                if len(key) < min_len:
                    continue
                forms[key][tok.lower()] += 1
                examples[(key, tok.lower())].append((name, li, raw.strip()[:100]))
    out = []
    for key, counter in sorted(forms.items()):
        if len(counter) < 2:
            continue
        if not any("-" in f for f in counter):
            continue
        out.append({"key": key, "forms": sorted(counter),
                    "counts": dict(counter),
                    "examples": {f: examples[(key, f)][:3] for f in counter},
                    "occurrences": {f: examples[(key, f)] for f in counter}})
    return out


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


def write_outputs(rows, candidates, hyphens, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    md_path = os.path.join(out_dir, "STYLE_VARIANTS.md")
    js_path = os.path.join(out_dir, "STYLE_VARIANTS.json")
    dec_path = os.path.join(out_dir, "STYLE_CONVENTIONS.md")

    fam_counts = Counter(r["family"] for r in rows)
    md = ["# M26 — house-style/orthographic convention ledger (code-side enumeration)", "",
          "One row per occurrence. Decide ONE authoritative form per family in "
          "`STYLE_CONVENTIONS.md`, then dispose every row here (finding id / "
          "`OK — <the row's own bar>` / `unable — <reason>`). A variant that is "
          "not the authoritative form and is not a first use, a quoted title or a "
          "proper name is a finding (one per occurrence, never one per family).", "",
          "**Recorded gap:** the reference list's own text is NOT enumerated. Lines "
          "in a bibliography region (the lines under a References heading) are "
          "blanked before collection, because a UK/US or hyphenation variant inside "
          "a cited title or journal name is quoted text, not the author's prose, and "
          "harmonizing it would edit a quotation (a reference-role file with no "
          "reference heading is still read). That area is therefore a recorded gap "
          "for this sweep, not a clean result.", "",
          "## Curated family occurrences", "",
          "| # | family | variant | document | line | excerpt | disposition |",
          "|---|---|---|---|---|---|---|"]
    for i, r in enumerate(rows, 1):
        md.append("| %s | %s | %s | %s | %s | %s | |" % (
            i, _md_cell(r["family"]), _md_cell(r["variant"]),
            _md_cell(r["document"]), _md_cell(r["line"]), _md_cell(r["excerpt"])))
    md += ["", "## Candidate families (data-driven; both surfaces occur in the corpus)", "",
           "| # | family key | surface forms (counts) | example locations | disposition |",
           "|---|---|---|---|---|"]
    for i, c in enumerate(candidates, 1):
        forms = "; ".join("%s×%d" % (f, c["counts"][f]) for f in c["forms"])
        ex = "; ".join("%s:%d" % (l[0], l[1])
                       for f in c["forms"] for l in c["examples"][f][:1])
        md.append("| %s | %s | %s | %s | |" % (
            i, _md_cell(c["key"]), _md_cell(forms), _md_cell(ex)))
    md += ["", "## Candidate family occurrences (one row per occurrence)", "",
           "| # | family key | variant | document | line | excerpt | disposition |",
           "|---|---|---|---|---|---|---|"]
    _n = 0
    for c in candidates:
        for f in c["forms"]:
            for (doc, line, excerpt) in (c.get("occurrences") or {}).get(f, []):
                _n += 1
                md.append("| %s | candidate:%s | %s | %s | %s | %s | |" % (
                    _n, _md_cell(c["key"]), _md_cell(f), _md_cell(doc),
                    _md_cell(line), _md_cell(excerpt)))
    md += ["", "## Hyphenation / preverb families (surfaces differing only by hyphens)", "",
           "| # | family key | surface forms (counts) | example locations | disposition |",
           "|---|---|---|---|---|"]
    for i, c in enumerate(hyphens, 1):
        forms = "; ".join("%s×%d" % (f, c["counts"][f]) for f in c["forms"])
        ex = "; ".join("%s:%d" % (l[0], l[1])
                       for f in c["forms"] for l in c["examples"][f][:1])
        md.append("| %s | %s | %s | %s | |" % (
            i, _md_cell(c["key"]), _md_cell(forms), _md_cell(ex)))
    md += ["", "## Hyphen family occurrences (one row per occurrence)", "",
           "| # | family key | variant | document | line | excerpt | disposition |",
           "|---|---|---|---|---|---|---|"]
    _n = 0
    for c in hyphens:
        for f in c["forms"]:
            for (doc, line, excerpt) in (c.get("occurrences") or {}).get(f, []):
                _n += 1
                md.append("| %s | hyphen:%s | %s | %s | %s | %s | |" % (
                    _n, _md_cell(c["key"]), _md_cell(f), _md_cell(doc),
                    _md_cell(line), _md_cell(excerpt)))
    md.append("")
    _write_text_atomic(md_path, "\n".join(md) + "\n")
    _write_text_atomic(js_path, json.dumps({
        "occurrences": rows, "candidate_families": candidates,
        "hyphen_families": hyphens,
        "family_counts": dict(fam_counts)}, indent=2))

    # The decision table: one row per family, authoritative form EMPTY on
    # purpose — the reviewer decides, the script never does.
    fams = sorted({r["family"] for r in rows})
    dec = ["# STYLE_CONVENTIONS — one decision per family (fill every row)", "",
           "| family | surfaces seen (counts) | authoritative form | basis "
           "(corpus majority / first use / venue rule) | forbidden variants | disposition |",
           "|---|---|---|---|---|---|"]
    surfaces = defaultdict(Counter)
    for r in rows:
        surfaces[r["family"]][r["variant"].lower()] += 1
    for fam in fams:
        seen = "; ".join("%s×%d" % (k, v) for k, v in sorted(surfaces[fam].items()))
        dec.append("| %s | %s | | | | |" % (_md_cell(fam), _md_cell(seen)))
    for c in candidates:
        seen = "; ".join("%s×%d" % (f, c["counts"][f]) for f in c["forms"])
        dec.append("| %s | %s | | | | |" % (_md_cell("candidate:%s" % c["key"]),
                                            _md_cell(seen)))
    for c in hyphens:
        seen = "; ".join("%s×%d" % (f, c["counts"][f]) for f in c["forms"])
        dec.append("| %s | %s | | | | |" % (_md_cell("hyphen:%s" % c["key"]),
                                            _md_cell(seen)))
    dec.append("")
    _write_text_atomic(dec_path, "\n".join(dec) + "\n")
    return md_path, js_path, dec_path


def _md_cell(value):
    """One Markdown table cell, reversibly escaped (backslash then pipe)."""
    text = "" if value is None else str(value)
    return text.replace("\\", "\\\\").replace("|", "\\|")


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


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work", default=".", help="WORK dir (default: .)")
    ap.add_argument("--corpus", default=None,
                    help="converted corpus dir (default: <work>/corpus)")
    ap.add_argument("--out", default=None,
                    help="output dir for the ledger (default: <work>)")
    ap.add_argument("--families", default=None,
                    help="optional JSON project family list")
    ap.add_argument("--min-count", type=int, default=2,
                    help="min occurrences of EACH surface for a candidate family "
                         "(default 2)")
    args = ap.parse_args(argv)

    work = os.path.abspath(args.work)
    corpus = os.path.abspath(args.corpus) if args.corpus else os.path.join(work, "corpus")
    out_dir = os.path.abspath(args.out) if args.out else work
    # Refuse any symlinked component (leaf or ancestor) or non-directory of
    # --work, --corpus or --out: writing through one puts the report outside
    # the intended tree (F36/R01).
    for _label, _path in (("work", work), ("corpus", corpus), ("out", out_dir)):
        _link = _symlink_path_component(_path)
        if _link:
            print("ERROR: %s path has a symlink component: %s"
                  % (_label, _link), file=sys.stderr)
            return 2
        if os.path.lexists(_path) and not os.path.isdir(_path):
            print("ERROR: %s path is not a directory: %s"
                  % (_label, _path), file=sys.stderr)
            return 2
    if not os.path.isdir(corpus):
        print("no corpus dir: %s (run convert_corpus.py first)" % corpus, file=sys.stderr)
        return 2
    docs = read_text_files(corpus)
    if not docs:
        print("no text files under %s" % corpus, file=sys.stderr)
        return 2
    try:
        families = CURATED_FAMILIES + load_families(args.families)
    except (OSError, ValueError) as e:
        # A missing file, malformed JSON, a directory or a FIFO is a bad
        # operator argument, not a traceback: use the same named exit-2
        # refusal as a missing corpus (F05).
        print(f"ERROR: --families {args.families} is not readable JSON: {e}",
              file=sys.stderr)
        return 2
    rows = collect_family_rows(docs, families)
    candidates = collect_candidates(docs, min_count=args.min_count)
    hyphens = collect_hyphen_families(docs)
    try:
        md, js, dec = write_outputs(rows, candidates, hyphens, out_dir)
    except OSError as e:
        # An uncreatable OUTPUT directory (typo, read-only mount, full disk)
        # used to escape as a traceback instead of this tool's named refusal.
        print(f"ERROR: cannot create/write artifacts in {out_dir}: {e}",
              file=sys.stderr)
        return 2
    print("occurrence rows: %d (%d families)" % (len(rows), len({r["family"] for r in rows})))
    print("candidate families: %d; hyphen families: %d" % (len(candidates), len(hyphens)))
    print("Artifacts: %s, %s, %s" % (md, js, dec))
    return 0


if __name__ == "__main__":
    sys.exit(main())
