"""Filename rules for deciding whether a converted source is manuscript prose."""


import re


# `raw-data/` is the canonical raw-data area (`setup` renames a source's
# pre-rename `raw_data/` in the new root; post-setup there is no other spelling).
EVIDENCE_DIRNAMES = ("raw-data", "human-review-feedback", "llm-review-feedback")
# The standalone scripts accept absolute CLI paths, and the review prompts run
# from the package/sandbox root with a fixed SUBMISSION_DIR (`./base`,
# `./target`, `./non-revised`). A path may therefore name the submission
# directory before the evidence area; only those two leading forms carry a
# top-level area (R01).
_ABS_PATH_RE = re.compile(r"^(?:/|[A-Za-z]:[/\\])")
_SUBMISSION_DIR_NAMES = frozenset({"base", "target", "non-revised"})
# Directory names that hold ORDINARY submission content. An absolute path with
# no documented SUBMISSION_DIR component is only accepted as a direct evidence
# file: `<pkg>/raw-data/x`, not `<pkg>/supp/raw-data/x` (F13).
_NESTED_CONTENT_DIR_NAMES = frozenset({
    "supp", "suppl", "supplement", "supplementary", "appendix", "code",
    "evidence", "work", "src", "data", "figures", "figure", "figs"})


def _under_content_dir(parts: list) -> bool:
    """True when a component is a directory that holds ORDINARY submission content.

    The absolute-path forms carry no package root, so the deny-list is the only
    signal that the evidence directory is nested below content: `supp/`,
    `figures/`, `appendix/`, ... Callers pass ONLY the component immediately
    above the evidence area / documented SUBMISSION_DIR, so an unrelated
    ancestor named `work/` or `data/` does not make the path submission content
    (F13, 2026-12-09).
    """
    return any(part.lower() in _NESTED_CONTENT_DIR_NAMES for part in parts)


def _evidence_after_submission_dir(parts: list) -> bool:
    """True when a documented SUBMISSION_DIR is immediately followed by evidence."""
    for i, part in enumerate(parts[:-2]):
        if part.lower() not in _SUBMISSION_DIR_NAMES:
            continue
        # A blinded judge view keeps evidence under `evidence/<area>/`.
        if (_is_evidence_part(parts[i + 1])
                or (i + 2 < len(parts) and parts[i + 1].lower() == "evidence"
                    and _is_evidence_part(parts[i + 2]))):
            # The submission directory must sit at the package boundary: a
            # `base/` nested under `supp/` is content, not the documented
            # `./base` (F13).
            # Only the component immediately above the documented
            # SUBMISSION_DIR is package-relative evidence of nesting. Scanning
            # the whole absolute prefix misclassified any package below a
            # `work/`/`data/`/`figures/` ancestor as content (2026-12-09).
            if not _under_content_dir(parts[max(i - 1, 0):i]):
                return True
    return False


DISABLED_EVIDENCE_SUFFIXES = ("disabled", "off")


_ARTICLE_TYPE_MANUSCRIPT_RE = re.compile(
    r"^(?:(?:the[.\s_-]+)?editorial(?:[.\s_-]+board)?|"
    r"letters?[.\s_-]+(?:to|for)[.\s_-]+(?:the[.\s_-]+)?editor)"
    r"(?:[.\s_-]+(?:v|rev|version|revision|draft)?[.\s_-]*\d{1,3})?$", re.I)


_SEMANTIC_SUFFIX_RE = re.compile(
    # A role word at the START of the stem or after a dot is a feedback DOCUMENT
    # (`review.md`, `comments.md`, `review.report.md`, `paper.review.md`); a dot
    # before it is required for `notes?` because a bare `notes.md` is a common
    # authors' filename and stays prose.
    r"(?:^|\.)(?:reply|response|rebuttal|review|comments?)(?:\.[A-Za-z0-9]+)+$"
    r"|\.notes?(?:\.[A-Za-z0-9]+)+$", re.I)


_COVER_WORD_RE = re.compile(
    r"(?:(?<![A-Za-z])|(?<=[a-z])(?=[A-Z]))"
    r"(?:[Cc]over|COVER|(?i:coverletter|plainletter))(?![a-z])")


# The ONE science-compound carve-out every scanner uses: a scientific compound
# that merely ENDS in a role word is real manuscript prose, never reviewers'
# feedback. The extended list (treatment/clinical/therapeutic/behavioural/
# survey) used to live only in extract_citations.py, so the same corpus gave
# contradictory artifact sets (M1/M4/M26 skipped treatment_response.md while
# M2/M8 counted it).
_SCIENCE_ROLE_COMPOUND_RE = re.compile(
    r"(?<![a-z])(?:dose|immune|stress|apoptotic|inflammatory|transcriptional|"
    r"pharmacodynamic|treatment|clinical|therapeutic|behaviou?ral|survey)"
    r"[-_ ]?responses?"
    r"|(?<![a-z])response[-_ ]?(?:time|rate|curve|latency|element|surface|variable|"
    r"inhibition|amplitude|strength|bias)"
    r"|(?<![a-z])feedback[-_ ]?(?:loop|control|gain|signal)"
    r"|(?<![a-z])(?:bio|neuro|video|audio)[-_ ]?feedback", re.I)


def _is_evidence_part(part: str) -> bool:
    low = str(part or "").strip().lower()
    if low in EVIDENCE_DIRNAMES:
        return True
    return any(low.startswith(area + ".")
               and low[len(area) + 1:] in DISABLED_EVIDENCE_SUFFIXES
               for area in EVIDENCE_DIRNAMES)


def is_evidence(path, feedback, reply, *, science_compounds=_SCIENCE_ROLE_COMPOUND_RE):
    """Apply shared path rules, then the scanner's feedback and reply vocabulary."""
    parts = str(path).replace("\\", "/").split("/")
    # A blinded judge view relocates every evidence area under the stable
    # `evidence/<area>/...` root; treat that view root like the top-level area
    # (a genuinely nested `supp/evidence/raw-data/` is still submission content
    # because its first component is not the view root).
    if len(parts) > 2 and parts[0].lower() == "evidence" and _is_evidence_part(parts[1]):
        return True
    if (len(parts) > 3 and parts[0].lower() in _SUBMISSION_DIR_NAMES
            and parts[1].lower() == "evidence" and _is_evidence_part(parts[2])):
        return True
    # `raw-data/` is an evidence area only at the TOP level: `supp/raw-data/`
    # is ordinary submission content (F09). The same top-level-only rule now
    # covers the feedback areas too, so the converter and the extractors agree
    # (F14).
    if len(parts) > 1 and _is_evidence_part(parts[0]):
        return True
    # The standalone scripts accept absolute CLI paths and the documented
    # SUBMISSION_DIR (`base/`, `target/`, `non-revised/`). A package-relative
    # prefix is resolved to that one component; searching every component let
    # `/abs/pkg/supp/raw-data/x.tsv` masquerade as evidence (F13).
    if _ABS_PATH_RE.match(str(path)):
        if _evidence_after_submission_dir(parts):
            return True
        # The direct evidence area's nesting signal is its immediate parent
        # (`supp/raw-data`); an unrelated `work/`/`data/` component higher in
        # the absolute prefix does not make the area submission content.
        if (len(parts) >= 3 and _is_evidence_part(parts[-2])
                and parts[-3].lower() not in _SUBMISSION_DIR_NAMES
                and not _under_content_dir(parts[-3:-2])):
            # When the immediate parent IS a documented SUBMISSION_DIR,
            # `_evidence_after_submission_dir` above already decided it and
            # applied the nesting guard.
            return True
    if (len(parts) > 2 and parts[0].lower() in _SUBMISSION_DIR_NAMES
            and _is_evidence_part(parts[1])):
        return True
    # The converter routes evidence text to WORK/evidence/, never WORK/corpus/,
    # so a flattened-name rule here no longer protects anything: it only
    # dropped a SUBMISSION file that happened to be named `raw-data__notes.md`
    # from every sweep, with no warning (F15). Evidence is identified by its
    # area (the rules above), not by the basename.
    # A cover letter IS a submission document -- and this test must come FIRST,
    # exactly as in extract_citations.py: with the reply/feedback test below it,
    # `cover_letter_response.md` was dropped as reviewers' feedback and the
    # letter never reached the M19 length sweep.
    if _COVER_WORD_RE.search(parts[-1]):
        return False
    base = parts[-1]
    if _SEMANTIC_SUFFIX_RE.search(base):
        return True             # a reply/review/notes DOCUMENT, never author prose
    stem = base
    while True:
        _stripped = re.sub(
            r"\.(?:txt|docx?|md|tex|pdf|rtf|bib|csv|tsv|bak|final|tar|gz|zip)$",
            "", stem, flags=re.I)
        if _stripped == stem:
            break
        stem = _stripped
    if _ARTICLE_TYPE_MANUSCRIPT_RE.match(stem):
        return False            # the authors' article-type manuscript, not a letter
    cleaned = science_compounds.sub(" ", base)
    return bool(feedback.search(cleaned) or reply.search(cleaned))
