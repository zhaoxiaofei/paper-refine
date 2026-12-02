"""Filename rules for deciding whether a converted source is manuscript prose."""


import re


# `raw-data/` is the canonical raw-data area (`setup` renames a source's
# pre-rename `raw_data/` in the new root; post-setup there is no other spelling).
EVIDENCE_DIRNAMES = ("raw-data", "human_review_feedback", "llm_review_feedback")
# Feedback areas keep the historical any-depth match; only raw-data is
# top-level-only (F09).
_FEEDBACK_AREA_NAMES = tuple(d for d in EVIDENCE_DIRNAMES if d != "raw-data")
# The standalone scripts accept absolute CLI paths, and the review prompts run
# from the package/sandbox root with a fixed SUBMISSION_DIR (`./base`,
# `./target`, `./non_revised`). A path may therefore name the submission
# directory before the evidence area; only those two leading forms carry a
# top-level area (R01).
_ABS_PATH_RE = re.compile(r"^(?:/|[A-Za-z]:[/\\])")
_SUBMISSION_DIR_NAMES = frozenset({"base", "target", "non_revised"})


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
    # `raw-data/` is an evidence area only at the TOP level: `supp/raw-data/`
    # is ordinary submission content (F09). The feedback areas keep the
    # historical any-depth match because these standalone scripts also accept an
    # absolute file path, with no package root to resolve the first component
    # against.
    if len(parts) > 1 and _is_evidence_part(parts[0]):
        return True
    # The first F09 cut inspected only parts[0], so `count_words.py` accepted
    # the evidence files the scripts are handed as absolute paths or below the
    # documented SUBMISSION_DIR (`base/raw-data/...`). Restore those two
    # leading forms; a deeper relative `supp/raw-data/` stays content (R01).
    if _ABS_PATH_RE.match(str(path)) and any(
            _is_evidence_part(part) for part in parts[:-1]):
        return True
    if (len(parts) > 2 and parts[0].lower() in _SUBMISSION_DIR_NAMES
            and _is_evidence_part(parts[1])):
        return True
    if any(part in _FEEDBACK_AREA_NAMES for part in parts[:-1]):
        return True
    # The converter FLATTENS an evidence file's directory into its name
    # ("raw-data/table1.txt" -> "raw-data__table1.txt"); the two sibling
    # extractors (extract_citations.py, extract_acronyms.py) already gate on
    # that spelling, and without it raw-data text was counted against the
    # submission's abstract/main-text limits.
    if any(parts[-1].startswith(d + "__") for d in EVIDENCE_DIRNAMES):
        return True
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
