# -*- coding: utf-8 -*-
"""The ONE bookkeeping-name rule shared by the pipeline and the two skills.

The pipeline (`p02_journal_modes.is_bookkeeping_name`), the review corpus
converter (`paper-skills/paper-review/scripts/convert_corpus.py`) and the
revision token (`paper-skills/paper-revise/scripts/revision_token.py`) each
decide whether a file is the pipeline's own bookkeeping rather than author
manuscript. Three hand-copied regexes had already drifted: the converter swept
`code_scans.md` and the other measurement artifacts into the review corpus even
though the pipeline and the token excluded them (F19).

This module is not a `pNN_*.py` part: the loader ignores it, but it lives in
the frozen `paper_pipeline_parts/` bundle so both the running pipeline and the
skills (which locate the pipeline root relative to their own file) import the
same compiled pattern. A file is bookkeeping when its family name is followed
by an optional version token and one of the data extensions.

Keep the trailing `manual_todo` `.csv` and measurement families: they are
written next to a run, never into a delivered package.
"""
from __future__ import annotations

import re

# Version 2 (the pre-F23 classifier): README-AUTHOR-TO-COMPLETE.md was NOT in
# the bookkeeping families. Kept verbatim so a recorded digest under rule
# version 2 can migrate to version 3 instead of being marked stale.
_BOOKKEEPING_NAME_RE_V2 = re.compile(
    r"^(?:replacement_ledger|diff_ledger|revision_report|rewrite_report|manual_steps|"
    r"repair_ledger|visual_check|changelog|agent_log|worklog|manual_todo|"
    r"paper-refine-guideline|readme-revision-guideline|"
    r"readme-author-provided-instruction|readme-author-completed-revision-guideline|"
    r"readme-directory-structure|readme-directory-strucure|"
    r"author_to_complete)"
    r"(?:[-_.][A-Za-z0-9._\-]+)?\.(?:md|txt|json|csv)"
    r"(?:\.(?:bak|old|orig|save|tmp))?$"
    r"|^(?:code_scans|format_scan|format_fix|pkg2)(?:[-_.][A-Za-z0-9._\-]+)?"
    r"\.(?:md|txt|json)(?:\.(?:bak|old|orig|save|tmp))?$"
    r"|^paper[-_]refine(?:[-_.][A-Za-z0-9._\-]+)?\.(?:json|md)"
    r"(?:\.(?:bak|old|orig|save|tmp))?$"
    r"|^(?:_pipeline_done|scores)\.json(?:\.(?:bak|old|orig|save|tmp))?$", re.I)

_BOOKKEEPING_NAME_RE_V3 = re.compile(
    r"^(?:replacement_ledger|diff_ledger|revision_report|rewrite_report|manual_steps|"
    r"repair_ledger|visual_check|changelog|agent_log|worklog|manual_todo|"
    r"paper-refine-guideline|readme-revision-guideline|"
    # The current spellings and the pre-2026-12-13 ones: an old root or
    # published corpus still carries `README-AUTHOR-COMPLETED-REVISION-GUIDELINE.md`
    # and the `STRUCURE` misspelling, and both stay bookkeeping (never prose,
    # never submitted) so the rename does not resurrect them as content.
    r"readme-author-provided-instruction|readme-author-completed-revision-guideline|"
    r"readme-directory-structure|readme-directory-strucure|"
    # The default readme-mode author checklist is bookkeeping for the same
    # reason the judge view and revision token already exclude it (F23).
    r"readme-author-to-complete|"
    r"author_to_complete)"
    r"(?:[-_.][A-Za-z0-9._\-]+)?\.(?:md|txt|json|csv)"
    r"(?:\.(?:bak|old|orig|save|tmp))?$"
    # The pipeline's own MEASUREMENT artifacts (a scan/repair report, the
    # code-side evidence pack, the PKG-2 record): skipped by every corpus walk
    # and by the PKG-2 scan itself.
    r"|^(?:code_scans|format_scan|format_fix|pkg2)(?:[-_.][A-Za-z0-9._\-]+)?"
    r"\.(?:md|txt|json)(?:\.(?:bak|old|orig|save|tmp))?$"
    # The resolved venue/journal/article-type record a published corpus carries
    # for the NEXT run (`paper-refine.config.json`). It is bookkeeping: excluded
    # from the judged corpus, its digest and the archive's manuscript view.
    r"|^paper[-_]refine(?:[-_.][A-Za-z0-9._\-]+)?\.(?:json|md)"
    r"(?:\.(?:bak|old|orig|save|tmp))?$"
    # The pipeline's completion signals: a misplaced judge sheet/marker inside
    # a package must not travel into the judged corpus or the token either.
    r"|^(?:_pipeline_done|scores)\.json(?:\.(?:bak|old|orig|save|tmp))?$", re.I)

# Version 4: the primary author-instruction file is XML. Adding the extension
# here makes it bookkeeping in every corpus walk and submission view, while the
# older recorded rule versions keep their exact historical bytes.
_BOOKKEEPING_NAME_RE_V4 = re.compile(
    r"^(?:replacement_ledger|diff_ledger|revision_report|rewrite_report|manual_steps|"
    r"repair_ledger|visual_check|changelog|agent_log|worklog|manual_todo|"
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

# Version 5: the post-decision change-history report in the published corpus.
# It is pipeline bookkeeping, never a submitted manuscript file, and the
# versioned rule keeps older recorded digests reproducing under their own
# classifier.
BOOKKEEPING_NAME_RE = re.compile(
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

# The pre-backup-suffix rule (version 1). Recorded corpus digests/conform
# contexts made under it included `*.bak`/`*.old` copies as content; a pure
# bookkeeping-classification fix must not invalidate them. Keep the old
# pattern verbatim and let recorded provenance name the rule version it used
# so a classifier change can migrate instead of marking completed work stale.
_BOOKKEEPING_NAME_RE_V1 = re.compile(
    r"^(?:replacement_ledger|diff_ledger|revision_report|rewrite_report|manual_steps|"
    r"repair_ledger|visual_check|changelog|agent_log|worklog|manual_todo|"
    r"paper-refine-guideline|readme-revision-guideline|"
    r"readme-author-provided-instruction|readme-author-completed-revision-guideline|"
    r"readme-directory-structure|readme-directory-strucure|"
    r"author_to_complete)"
    r"(?:[-_.][A-Za-z0-9._\-]+)?\.(?:md|txt|json|csv)$"
    r"|^(?:code_scans|format_scan|format_fix|pkg2)(?:[-_.][A-Za-z0-9._\-]+)?"
    r"\.(?:md|txt|json)$"
    r"|^paper[-_]refine(?:[-_.][A-Za-z0-9._\-]+)?\.(?:json|md)$"
    r"|^(?:_pipeline_done|scores)\.json$", re.I)

BOOKKEEPING_RULE_VERSION = 5
BOOKKEEPING_RULES = {1: _BOOKKEEPING_NAME_RE_V1,
                     2: _BOOKKEEPING_NAME_RE_V2,
                     3: _BOOKKEEPING_NAME_RE_V3,
                     4: _BOOKKEEPING_NAME_RE_V4,
                     BOOKKEEPING_RULE_VERSION: BOOKKEEPING_NAME_RE}
BOOKKEEPING_RULE_VERSIONS = tuple(sorted(BOOKKEEPING_RULES))


def is_bookkeeping_name(name: str) -> bool:
    return bool(BOOKKEEPING_NAME_RE.match(str(name or "").strip()))


def is_bookkeeping_name_version(name: str, version=None) -> bool:
    """Bookkeeping predicate under a recorded rule version (default current)."""
    if version is None:
        return is_bookkeeping_name(name)
    try:
        ver = int(version)
    except (TypeError, ValueError):
        ver = BOOKKEEPING_RULE_VERSION
    rx = BOOKKEEPING_RULES.get(ver, BOOKKEEPING_NAME_RE)
    return bool(rx.match(str(name or "").strip()))
