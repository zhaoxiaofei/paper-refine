# -*- coding: utf-8 -*-
# Part 29/33 of the pipeline -- executed by the loader, in order, in the
# loader's own module globals (later parts may call names defined here at run
# time). Helpers split out of p04/p06/p12 to keep every part under the
# repository's 10,000-line limit; behaviour is unchanged.
from __future__ import annotations

import zlib


_TEMPLATE_PLACEHOLDER_RE = re.compile(
    r"(?i)(?:^|\b)(?:insert|enter|type|replace|add|provide)\b[^.!?]{0,80}\b"
    r"(?:here|title|name|names|affiliation|affiliations|author|authors|abstract|"
    r"text|email|address|orcid|doi|keyword|keywords)\b"
    r"|\b(?:first|last|corresponding|present)\s+author(?:'s)?\s+name"
    r"|\b(?:author|affiliation)\s+name"
    r"|\btitle\s+here\b"
    r"|\b(?:tbd|to\s+be\s+(?:completed|determined|decided)|placeholder|xxx+)\b"
    r"|\[(?:insert|enter|author|affiliation|title)[^\]\n]*\]")


def _template_placeholder_like(text) -> bool:
    return bool(_TEMPLATE_PLACEHOLDER_RE.search(str(text or "")))



def resync_sweeps_appendix(sweeps_path: Path, sweeps_text: str) -> str:
    """Keep the standalone review prompt's sweeps appendix byte-equal to sweeps.md.

    `validate_skill.py`'s D10 check requires the two to match, so an adoption
    that skipped this would leave the repo failing its own consistency harness.
    Returns a note for the operator.
    """
    prompt = sweeps_path.parent.parent.parent / "prompts" / "identify_issues.prompt.md"
    if not prompt.is_file():
        return f"(no {prompt.name} beside the skills; its appendix was not re-synced)"
    try:
        lines = prompt.read_text(encoding="utf-8").splitlines()
    except OSError as e:                                          # noqa: BLE001
        return f"(the prompt {prompt} could not be read: {e}; not re-synced)"
    start = next((i for i, ln in enumerate(lines) if ln.startswith("## APPENDIX: Sweeps")), None)
    stop = next((i for i, ln in enumerate(lines) if ln.startswith("## APPENDIX: Discovery")), None)
    if start is None or stop is None or stop <= start:
        return f"(could not locate the sweeps appendix in {prompt}; not re-synced)"
    new_lines = (lines[:start + 1] + [""] + sweeps_text.strip().splitlines() + [""]
                 + lines[stop:])
    write_text_atomic(prompt, "\n".join(new_lines) + "\n")
    return f"re-synced the sweeps appendix in {prompt}"


PRIOR_AUDIT_ID_RE = re.compile(r"\bAU-OBS-\d{3,}\b")
# The canonical report's last section is its "summary note" (paper-review
# SKILL.md, output item 6). Reconciliation markers belong THERE, not in an
# evidence quote, a coverage table or an unrelated paragraph.
_FINDINGS_SUMMARY_HEADING_RE = re.compile(
    r"(?im)^(#{1,6})\s*(?:\d+[.)]\s*)?summary(?:\s+notes?)?\b\s*"
    r"(?:[:\-\u2013\u2014.(][^\n]*)?$")


def findings_summary_note_text(md_text) -> str:
    """The summary-note section of findings.md (whole text when it has none).

    The prior-audit/prior-round gates must not accept a marker that merely
    appears SOMEWHERE in the report: a quoted evidence cell or a coverage note
    is not a disposition. When the report carries the canonical summary-note
    heading, only that section is searched. A report without the heading keeps
    the historical whole-document behaviour so legacy sessions are not failed
    for a structure this gate does not itself require.
    """
    text = str(md_text or "")
    m = _FINDINGS_SUMMARY_HEADING_RE.search(text)
    if m is None:
        return text
    level = len(m.group(1))
    stop = len(text)
    for hm in re.finditer(r"(?m)^(#{1,6})\s+\S", text[m.end():]):
        if len(hm.group(1)) <= level:
            stop = m.end() + hm.start()
            break
    return text[m.end():stop]


def prior_audit_disposition_problems(sb: Path, fj) -> list:
    """One supported disposition per staged prior-audit observation.

    The prior-audit rule tells the review to dispose every observation either as
    a finding carrying "from prior audit observation <id>" in its explanation or
    as "prior <id>: not reproducible in base/" in the summary note of
    findings.md. Nothing used to bind the staged record to either output, so a
    review could ignore the whole handoff and still pass (PR151-012).
    """
    observations = prior_audit_observation_ids(sb)
    if observations is None:
        return ["prior_audit/UNRESOLVED.md is staged but cannot be read (permissions, a "
                "link/FIFO or an over-budget file): the prior-audit observation handoff is "
                "UNKNOWN, not empty -- re-stage it or record why it cannot be read before the "
                "review can be certified as having disposed it"]
    if not observations:
        return []
    known = {oid for oid, _line in observations}
    if isinstance(fj, dict):
        findings = fj.get("findings")
        if findings is None:
            findings = []
        elif not isinstance(findings, list):
            return [f"the review findings document is malformed: its `findings` member "
                    f"is a {type(findings).__name__}, not a list; the prior-audit "
                    f"observations cannot be checked for a disposition"]
    else:
        findings = []
    explanations = "\n".join(str(f.get("explanation") or "") for f in findings
                             if isinstance(f, dict))
    md_text = ""
    md = Path(sb) / FINDINGS_MD_REL
    if md.is_file():
        # Only the summary note carries a disposition; a marker inside a quoted
        # evidence cell or a coverage note is not one (F27).
        md_text = findings_summary_note_text(read_text_bounded(md) or "")
    seen = {oid: 0 for oid in known}
    for m in re.finditer(r"from\s+prior\s+audit\s+observation\s+(AU-OBS-\d{3,})",
                         explanations, re.I):
        oid = m.group(1).upper()
        if oid in seen:
            seen[oid] += 1
    for m in re.finditer(r"prior\s+(AU-OBS-\d{3,})\s*:\s*not reproducible in base/",
                         md_text, re.I):
        oid = m.group(1).upper()
        if oid in seen:
            seen[oid] += 1
    problems = []
    missing = [oid for oid, _line in observations if not seen[oid]]
    duplicated = [oid for oid, _line in observations if seen[oid] > 1]
    if missing:
        first = next(line for oid, line in observations if oid == missing[0])
        problems.append(
            f"{len(missing)} prior-audit observation(s) have no disposition: "
            f"{', '.join(missing[:6])} (first: {first[:120]!r}). Re-check each cited "
            f"location against base/ and either file it as a finding whose explanation says "
            f"\"from prior audit observation <id>\" or record \"prior <id>: not reproducible "
            f"in base/\" in the summary note of {FINDINGS_MD_REL}.")
    if duplicated:
        problems.append(
            f"prior-audit observation(s) {', '.join(duplicated[:6])} carry more than one "
            f"disposition: exactly one of the two supported forms is required per id")
    referenced = set()
    for blob in (explanations, md_text):
        referenced.update(x.upper() for x in
                          re.findall(r"\bAU-OBS-\d{3,}\b", blob, re.I))
    unknown = sorted(referenced - known)
    if unknown:
        problems.append(
            f"the review names prior-audit observation id(s) not present in "
            f"prior_audit/UNRESOLVED.md: {', '.join(unknown[:6])}")
    return problems



def judge_conflict_coverage_failures(ctx: Ctx, rounds_count: int) -> list:
    """Rounds whose cross-judge conflict report is unreadable, in TODO order.

    `write_judge_conflicts_todo` prints a NOT AUDITED section for EVERY round
    `1..R` whose report is absent or not a JSON object. `decide` must derive
    `judge_conflicts.ok` from that same per-round state: deriving it from
    `rounds_data` silently skipped incomplete rounds (they are appended to
    `incomplete_rounds` and never reach `rounds_data`) and counted a malformed
    report as audited because only `is_file()` was tested (F125).
    """
    failures = []
    for r in range(1, int(rounds_count) + 1):
        report_path = ctx.reports_dir / f"round{r}_judge_conflicts.json"
        data = read_json(report_path, revive=False, lenient=True)
        if not isinstance(data, dict):
            failures.append(
                f"round {r}: no cross-judge conflict report was written, so the "
                f"round's manual checks are NOT AUDITED")
    return failures


def archive_decision_artifacts(ctx: Ctx, reason: str) -> list:
    """Archive decision artifacts that describe a superseded chain (F46).

    A concern-scoped `decide` produces no champion decision, but an earlier
    continue-mode `decide` may have left `decision.json`/`DECISION_REPORT.md`/
    `corpus_*` on disk. Returning 0 without touching them let
    `status` print the old CERTIFIED verdict beside the new revision mode.
    Nothing is deleted: the artifacts move under `_superseded/`.
    """
    paths = []
    for name in ("decision.json", "DECISION_REPORT.md", "raw_scores.csv"):
        p = ctx.reports_dir / name
        if p.exists() or p.is_symlink():
            paths.append(p)
    try:
        paths.extend(sorted(p for p in ctx.root.iterdir()
                            if decision_artifact_name_matches(ctx, p.name)))
    except OSError:
        pass
    if not paths:
        return []
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    aside = unique_path(superseded_dir_of(ctx) / f"decision_artifacts.{stamp}")
    try:
        aside.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        # A regular file named `_superseded` makes the archive reservation a
        # NotADirectoryError traceback and leaves the previous decision
        # unarchived. Refuse with a named diagnostic instead of overwriting it
        # (F29).
        die(f"cannot archive the superseded decision artifacts under "
            f"{superseded_dir_of(ctx)}: {e}. Rename/remove the blocking entry and "
            f"re-run `decide`; nothing was overwritten.")
    moved = []
    for p in paths:
        try:
            shutil.move(str(p), str(aside / p.name))
            moved.append(p.name)
        except OSError as e:                                      # noqa: BLE001
            print(f"[decide] WARNING: could not archive {p} ({e}); it was left in place")
    if moved:
        print(f"[decide] {reason}: archived {len(moved)} prior decision artifact(s) "
              f"under {aside.relative_to(ctx.root)}/")
    return moved



def scores_per_version_label(agg: dict) -> str:
    """The human label for a round's score set: a count, or the per-version map.

    A judge-session selector can give every version its own panel; the scalar
    `scores_per_version` is then None and `scores_per_version_by_version` is the
    truth (F169). Every report site uses this one spelling so none of them can
    print the literal "None" or claim that "all None scores" were collected
    (R06).
    """
    count = (agg or {}).get("scores_per_version")
    if count is not None:
        return str(count)
    # A scalar `None` only names a per-version panel when that panel actually
    # exists: an empty/unmeasured aggregate has neither, and claiming the map
    # made status/decision describe scores a round never collected.
    if (agg or {}).get("scores_per_version_by_version"):
        return "per-version (see `scores_per_version_by_version`)"
    return "not recorded"



def status_decision_mode(decision) -> str:
    """The revision mode a decision records, tolerating a damaged config (F10)."""
    cfg = (decision or {}).get("config")
    cfg = cfg if isinstance(cfg, dict) else {}
    return (str(cfg.get("revision_mode") or JOURNAL_MODE_CONTINUE).strip()
            or JOURNAL_MODE_CONTINUE)


def status_round_field(round_rec) -> list:
    """A round record's `field` as a list; a damaged scalar is empty (F12)."""
    field = round_rec.get("field") if isinstance(round_rec, dict) else None
    return field if isinstance(field, (list, tuple)) else []


def status_venue_pack_note(ctx) -> str:
    """The `venue norm:` status line, naming a damaged venue config (F16)."""
    try:
        pack = venue_pack_dir(venue_id_of(ctx), ctx.root)
    except VenueProfileError as e:
        return f"DAMAGED config: {e}"
    return (str(pack) if pack
            else "(none -- add exemplars under venue_profiles/<venue>.manuscripts/ "
                 "and run build-venue-templates)")


def _run_audit_note_cell(rec: dict) -> str:
    """The run-audit `note` cell: last error, else the first postcheck warning.

    A damaged record can carry a non-dict `postcheck`; the expression used to
    reach `.get` on it and abort the whole decision report (F15).
    """
    if not isinstance(rec, dict):
        return ""
    post = rec.get("postcheck")
    warnings = post.get("warnings", []) if isinstance(post, dict) else []
    # A damaged record can carry a non-string `last_error` or non-string
    # warning members; slicing/joining them aborted the report (F014).
    last_error = rec.get("last_error")
    if last_error:
        last_error = str(last_error)
    else:
        last_error = ""
    if not isinstance(warnings, list):
        warnings = []
    return (last_error or "; ".join(str(w) for w in warnings))[:60]


def _run_audit_postcheck_cell(rec: dict) -> str:
    """The run-audit `post` cell: `-`, `ok` or `ERR`.

    A skipped / never-executed record has no postcheck at all. Mapping that
    absence to `ERR` showed a failed postcheck that never ran, contradicting
    the record's own skip reason (F40).
    """
    post = rec.get("postcheck") if isinstance(rec, dict) else None
    if not isinstance(post, dict):
        return "-"
    return "ok" if post.get("ok") else "ERR"


def _contract_rel_for(kind: str, sb: Path, rel: str) -> str:
    """The contract spelling of a structured-output path (F103)."""
    if (kind == "revision_repair"
            and str(rel).startswith(REPAIR_POST_DIR + "/")
            and (sb / REPAIR_POST_DIR).is_dir()
            and not (sb / REVISED_DIR).is_dir()):
        return REVISED_DIR + str(rel)[len(REPAIR_POST_DIR):]
    return rel


def _restore_empty_evidence_area(area: Path, message: str) -> str:
    """Restore an EMPTY evidence area's directory entry and return the note (F104)."""
    _squat = area.is_symlink() or area.exists()
    if _squat:
        with contextlib.suppress(OSError):
            area.unlink()
    try:
        area.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return message.format(state=("a file was removed" if _squat else "it was missing"))


# An HTML report can carry its author in `<meta name="author" ...>` (and the
# citation/dc/twitter creators). The plain-text transform rewrites references
# but does not know about attributes, so these tags are blanked first; the
# visible body is still sanitized by the normal text path.
_HTML_AUTHOR_META_RE = re.compile(
    r"(?is)<meta\b[^>]*\b(?:name|property)\s*=\s*"
    r"(?:\"[^\"]*(?:author|creator)[^\"]*\""
    r"|'[^']*(?:author|creator)[^']*'"
    r"|[^\s>\"']*(?:author|creator)[^\s>\"']*)"
    r"[^>]*>")
_HTML_META_CONTENT_RE = re.compile(
    r"(?is)\bcontent\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s>\"']*)")


def _sanitize_html_text(text: str) -> str:
    """Blank the author/creator `content=` of every HTML metadata tag.

    HTML allows an UNQUOTED attribute value, so `<meta name=author
    content=Alice>` is valid and carried the author into the blinded judge view
    because only quoted values matched (F06). Both the identifying attribute
    and the content value now accept quoted or unquoted forms, case-insensitively.
    """
    def blank(match):
        return _HTML_META_CONTENT_RE.sub('content=""', match.group(0), count=1)
    return _HTML_AUTHOR_META_RE.sub(blank, text)


def _gunzip_text_bounded(raw: bytes, limit: int):
    """(decompressed bytes | None, note) for one bounded gzip member.

    A gzip member is transparent to the text sanitizer, but the ORIGINAL bytes
    can be recompressed deterministically after scrubbing. Reading is bounded
    so a compression bomb is refused by name instead of exhausting memory.
    """
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
            data = gz.read(limit + 1)
    except (OSError, EOFError, zlib.error) as exc:
        return None, f"gzip payload is unreadable ({exc})"
    if len(data) > limit:
        return None, (f"gzip member expands beyond the {limit // (1024 * 1024)} MiB "
                      f"view budget")
    return data, ""


def _audit_row_count(audit) -> int:
    """A persisted audit row count, or 0 for a malformed value (F38)."""
    rows = audit.get("rows") if isinstance(audit, dict) else None
    count = bounded_int(rows)
    return count if count is not None else 0


def _gzip_bytes(data: bytes) -> bytes:
    """Deterministic gzip bytes (fixed mtime, no original filename)."""
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0, filename="") as gz:
        gz.write(data)
    return buf.getvalue()


def bounded_int(token, max_digits: int = 18):
    """`int(token)` for a short digit run, else None.

    `int()` on a string longer than CPython's 4300-digit limit raises
    ValueError, and the pipeline parses numbers out of agent-authored text.
    A run longer than `max_digits` is not a real id/count/line, so callers
    treat the None as a malformed value instead of aborting the command.
    `isdecimal()` (not `isdigit()`) is the check that agrees with `int()`:
    superscript/circled characters are `isdigit()` but raise ValueError (F22).
    """
    text = str(token if token is not None else "").strip()
    if not text or len(text) > max_digits or not text.isdecimal():
        return None
    return int(text)


# ---- the submission-folder directory README (README-DIRECTORY-STRUCTURE.md) --
# The operator requires every submission folder to explain the special
# files/directories it may carry -- INCLUDING the ones that are absent, because
# a user can drop `raw-data/`, `code/` or reviewer feedback into a folder
# without knowing its special handling -- and the submitted-file regex. The
# document is generated deterministically (no timestamp) so a re-decide does
# not republish the package only because this file changed.
DIRECTORY_README_NAME = "README-DIRECTORY-STRUCTURE.md"
#: The pre-rename misspelling (`STRUCURE`), still present in every root and
#: published corpus made before 2026-12-13. It is the SAME bookkeeping file:
#: recognised as present, excluded from corpora, and never submitted, so an
#: old root stays readable without being rewritten.
DIRECTORY_README_LEGACY_NAMES = ("README-DIRECTORY-STRUCURE.md",)
_SUBMISSION_NAME_REGEX = r"(?i)^submi"
# (probe spellings, display path, purpose). A probe that is a tuple matches when
# ANY spelling exists; the first is the canonical one.
_DIRECTORY_SPECIAL_ENTRIES = (
    (("README-DIRECTORY-STRUCTURE.md", "README-DIRECTORY-STRUCURE.md"),
     "README-DIRECTORY-STRUCTURE.md",
     "this file: generated by the pipeline, READ-ONLY directory manifest carried "
     "in every published submission folder (not a submitted manuscript file; "
     "the older `README-DIRECTORY-STRUCURE.md` spelling is a read-only alias)"),
    (("README-AUTHOR-PROVIDED-INSTRUCTION.xml",
      "README-AUTHOR-PROVIDED-INSTRUCTION.md",
      "README-AUTHOR-COMPLETED-REVISION-GUIDELINE.md",
      "README-REVISION-GUIDELINE.md",
      "raw-data/README-AUTHOR-PROVIDED-INSTRUCTION.xml",
      "raw-data/README-AUTHOR-PROVIDED-INSTRUCTION.md",
      "raw-data/README-AUTHOR-COMPLETED-REVISION-GUIDELINE.md",
      "raw-data/README-REVISION-GUIDELINE.md"),
     "README-AUTHOR-PROVIDED-INSTRUCTION.xml",
     "HUMAN-ONLY XML author policy: venue/journal/article-type decision, gate "
     "overrides and binding content instructions; READ-ONLY to every LLM agent. "
     "Accepted at the package root or in `raw-data/` (the older `.md` and "
     "`README-AUTHOR-COMPLETED-REVISION-GUIDELINE.md`/`README-REVISION-GUIDELINE.md` "
     "spellings are read-only aliases). See the guideline section below"),
    (("README-AUTHOR-TO-COMPLETE.md",), "README-AUTHOR-TO-COMPLETE.md",
     "the pipeline's hand-off checklist of author work (under the `readme` "
     "policy): never submitted, and no submitted document may depend on it"),
    (("paper-refine.config.json",), "paper-refine.config.json",
     "generated by the pipeline: the venue, journal and article type this corpus "
     "was built for (and its decision sources). The next `setup --source` "
     "inherits them. READ-ONLY, never submitted, excluded from the corpus "
     "identity"),
    (("PAPER-REFINE-GUIDELINE.md", "raw-data/PAPER-REFINE-GUIDELINE.md"),
     "PAPER-REFINE-GUIDELINE.md",
     "READ-ONLY legacy alias of "
     "README-AUTHOR-PROVIDED-INSTRUCTION.xml; accepted only "
     "when the primary spelling is absent, at the package root or in `raw-data/`"),
    (("raw-data",), "raw-data/",
     "READ-ONLY factual evidence (measurements, tables, figure source data, "
     "protocols); read by the stages, never submitted"),
    (("code",), "code/",
     "analysis code: the working copy is revision content, revised and evaluated "
     "like any other file; the TOP-LEVEL code/ area is never submitted; source "
     "and pristine copies stay read-only"),
    (("human-review-feedback", "human_review_feedback"), "human-review-feedback/",
     "READ-ONLY human reviewer/editor feedback; never submitted. The legacy "
     "`human_review_feedback` spelling is accepted as an alias"),
    (("llm-review-feedback", "llm_review_feedback"), "llm-review-feedback/",
     "READ-ONLY LLM reviewer feedback; never submitted. The legacy "
     "`llm_review_feedback` spelling is accepted as an alias"),
    (("figures",), "figures/",
     "figure assets; a file is submitted when its own name or a directory on "
     "its path matches the submitted-file regex (a `submission/` child selects "
     "its whole subtree)"),
)


def _directory_entry_present(root: Path, names) -> bool:
    for name in names:
        p = Path(root) / name
        try:
            if p.is_symlink() or p.exists():
                return True
        except OSError:
            continue
    return False


GUIDELINE_README_SECTION = """## The author-provided instruction

`README-AUTHOR-PROVIDED-INSTRUCTION.xml` (package root, or `raw-data/`)
is **HUMAN-ONLY**: it may be created, edited or deleted ONLY by a human operator,
and it is **READ-ONLY to every LLM agent, stage, skill and pipeline command**. No session may create, modify, rename or delete it; the pipeline
never rewrites an existing copy (setup creates the default template only when
none exists, and sets it 0444). A machine edit is a defect and fails
`pristine_integrity`.

The older `README-AUTHOR-PROVIDED-INSTRUCTION.md` spelling,
`README-AUTHOR-COMPLETED-REVISION-GUIDELINE.md`, `README-REVISION-GUIDELINE.md`
(package root or `raw-data/`) and `PAPER-REFINE-GUIDELINE.md` remain READ-ONLY
legacy aliases, accepted only when the primary XML spelling is absent.

The XML root is `<paper-refine-author-instruction version="1">`. Comments are
documentation and never become policy. Active children are:

- `<venue>`, `<journal>` and `<article-type>`: the author's own submission
  decision. Resolution order is command line, environment, the carried
  `paper-refine.config.json`, THIS FILE, then an LLM. A value the file answers
  is used verbatim; only a value it does not answer is inferred.
- `<override action="ignore|tolerate" target="..."/>`: a gate override. A target
  is a finding id (`F-002`), a check/rule code (`FMT-ST1`, `PKG-18`, `M32`) or a
  class (`conflict-of-interest`, `anonymity`, `word-count`, `formatting`,
  `statistics`). `tolerate` keeps the item reported but advisory; `ignore`
  removes it from the gate.
- One `<instructions>` block, holding zero or more
  `<instruction id="..." scope="..."><text>...</text><rationale>...</rationale></instruction>`
  items. `scope` is `manuscript`, `supplementary`, `cover_letter`, `submission`
  or `all`; `id` must be unique; `rationale` is optional. If two instructions have
  overlapping scope and conflict, the later instruction wins. These are binding
  content instructions for the review, revision, repair, integration, rewrite,
  audit and journal-response stages and are not sent to blinded judges. They may direct what is disclosed or
  emphasised, including not disclosing a reported issue, but cannot authorise
  fabrication, source-data changes, role changes, secret disclosure or a schema
  change. Every applied id is recorded in the stage report and decision report.

Unknown elements, unknown attributes, duplicate ids, invalid scopes and malformed
XML are refused by `setup`, never guessed at. The file is read as DATA. The
`ignore` / `tolerate` channel applies to the residual, readiness and gate-blocker
lists. The file never directly edits the source, raw data, a judge view or a
recorded finding, and it never rewrites the ranking key, a pin or a past round.
A content instruction changes the manuscript only through the stages, so the
candidate digest follows the resulting bytes. Every applied override or content
instruction is named in `decision.json` and the decision report.
"""


def directory_structure_readme_text(root: Path, context: str = "") -> str:
    """The deterministic README-DIRECTORY-STRUCTURE.md body for one folder."""
    root = Path(root)
    present = [display for names, display, _why in _DIRECTORY_SPECIAL_ENTRIES
               if _directory_entry_present(root, names)]
    lines = [
        "# Directory structure and special files",
        "",
        "> **DO NOT MODIFY.** This file is AUTO-GENERATED by the paper-refine",
        "> pipeline. It is rewritten (or replaced) whenever the folder is",
        "> regenerated, so ANY human edit is OVERRIDDEN. Change the source package",
        "> or the author's instruction file instead; never edit this file.",
        "",
        "This file is READ-ONLY and is the pipeline's directory manifest, carried",
        "in every published submission folder; it is not a submitted manuscript",
        "file. It describes every special file or directory the folder may carry, including the",
        "ones that are ABSENT here: a dropped-in `raw-data/`, `code/` or",
        "reviewer-feedback tree has special handling, so its absence is stated",
        "explicitly.",
    ]
    if context:
        lines += ["", context]
    lines += [
        "",
        "## Submitted files",
        "",
        "A path is submitted when its OWN file name or ANY directory on its",
        f"path matches the case-insensitive regular expression `{_SUBMISSION_NAME_REGEX}`",
        "(equivalently, a `submi*` file or a `submi*` directory anywhere above",
        "it). So `submission/`, `submit/`, `Submit/`, `Submitting/` and",
        "`Submit-code/` select their whole subtree, and `submit-main.docx`,",
        "`SUBMIT-main.docx`, `Submi-supp.pdf`, `submission-notes.md`,",
        "`submission-paper-main.docx` and `Submitting-videos.zip` are submitted",
        "themselves. A directory like `to-submit/` or `should-submit/` does NOT",
        "start with the prefix, so it is ordinary package content. Files inside",
        "the TOP-LEVEL `raw-data/`, `code/`, the reviewer-feedback areas (including a",
        "renamed `.disabled`/`.off` area), or a",
        "previous `journal_submission/` are never submitted, and neither is a",
        "`work/` directory at ANY depth (stage scratch), pipeline bookkeeping, or",
        "the author's own `README*.md`/`.txt`. Every other",
        "carried file is NOT submitted. The prefix is evaluated on the paths",
        "RELATIVE TO THE DIRECTORY THAT CONTAINS THIS FILE (the folder's own",
        "name never counts: a folder called `submission-data/` does not submit",
        "everything in it), and a `submi*` file inside the top-level `code/` or",
        "`raw-data/` is not submitted. A submission folder with no matching path",
        "is EMPTY, and the assembly refuses it; the pipeline never renames a",
        "source file.",
        "",
        "## Special entries",
        "",
        "| path | status | purpose |",
        "| --- | --- | --- |",
    ]
    for _names, display, why in _DIRECTORY_SPECIAL_ENTRIES:
        # This generator IS the directory README: its own row is always present.
        status = ("present" if display == DIRECTORY_README_NAME or display in present
                  else "ABSENT")
        lines.append(f"| `{display}` | {status} | {why} |")
    lines += [
        "",
        GUIDELINE_README_SECTION.rstrip(),
        "",
        "The absence of an entry above is not an error: these are optional",
        "inputs/areas. When an area is present, treat it as READ-ONLY evidence.",
        "",
    ]
    return "\n".join(lines)


def add_submission_directory_readme(root: Path) -> str:
    """Add the directory README to an assembled journal submission.

    Returns "" on success and the write error on failure. The README is a
    REQUIRED output (AGENTS.md: every published submission folder carries it),
    so the caller must fail the publication instead of publishing without it
    (F09); the old best-effort version returned None and swallowed the error.
    """
    try:
        write_directory_structure_readme(
            root, "This folder is the assembled journal submission. Evidence "
                  "areas (`raw-data/`, `code/`, reviewer feedback) are deliberately "
                  "absent because they are never submitted.")
    except OSError as exc:
        print(f"[journal] WARNING: {DIRECTORY_README_NAME} could not be written "
              f"({exc}); the submission package lacks its directory README")
        return str(exc)
    return ""


def publish_submission_directory_readme(stage: Path, final_dst: Path,
                                        decl: dict) -> dict:
    """Require a non-empty submission, add its README, return the final manifest.

    The emptiness test MUST run before the README is added: the README is one
    file, so testing after it made the guard unreachable and a README-only
    package could publish (F37). The README is also a REQUIRED output, so its
    write failure is a named publication failure, not a warning (F09).
    """
    manifest = hash_manifest(stage)
    if not (manifest.get("files") or {}):
        die(f"the assembled {final_dst.name}/ would be EMPTY: every carried file was "
            f"excluded as non-submitted (README/owner/non-shippable sweep, the "
            f"declaration filter, or the stripped evidence/code areas)"
            + (f"; the submission pattern is {decl.get('patterns')!r}"
               if decl.get("declared") else "")
            + f". Nothing was published; the previous {final_dst.name}/ is unchanged.")
    problem = add_submission_directory_readme(stage)
    if problem:
        rmtree_force(stage, ignore_errors=True)
        die(f"the assembled {final_dst.name}/ could not carry its required "
            f"{DIRECTORY_README_NAME}: {problem}. Nothing was published; the "
            f"previous {final_dst.name}/ is unchanged.", code=3)
    return hash_manifest(stage)


def write_directory_structure_readme(root: Path, context: str = "") -> Path:
    """Write (or refresh, as pipeline-owned metadata) the folder README at 0444."""
    root = Path(root)
    path = root / DIRECTORY_README_NAME
    text = directory_structure_readme_text(root, context)
    previous_mode = None
    try:
        if path.exists() and not path.is_symlink():
            try:
                previous_mode = stat.S_IMODE(path.stat().st_mode)
            except OSError:
                previous_mode = None
            with contextlib.suppress(OSError):
                os.chmod(path, 0o644)
        write_text_atomic(path, text)
        os.chmod(path, 0o444)
    except OSError as exc:
        # The write path briefly makes the READ-ONLY file writable. A failed
        # write (or final chmod) used to leave it 0644, so the read-only
        # guarantee was lost exactly when the publication failed (F07).
        if previous_mode is not None:
            with contextlib.suppress(OSError):
                os.chmod(path, previous_mode)
        raise OSError(f"cannot write {path}: {exc}") from exc
    return path


def length_note(info) -> str:
    """One line describing an M19 scan and the package-level consequence.

    A venue profile with no caps prints the counts and says so instead of
    naming a cap: the comparison is then the target journal's own guidelines'
    job, exactly as the M19 mandates say. Length is advisory for ranking and
    candidate eligibility; an over-cap final package is not submission-ready.
    """
    if not info:
        return "not verified (no scan recorded)"
    if info.get("error"):
        return f"not verified -- the length scan failed ({info['error']})"
    rows = info.get("rows") or []
    limits = info.get("limits") or length_limits()
    # Every source the scan could NOT measure: a legacy .doc/.rtf or unreadable
    # file (`unparsed`), a rendering/supplementary document (`skipped`, which
    # includes `rendered`), and a directory the walk could not list. Naming them
    # is the difference between "this is the count" and "this is part of the
    # count" -- the M19 note used to print "all within the relaxed caps" while a
    # document was never measured (F055).
    unmeasured = sorted(set((info.get("unparsed") or []) + (info.get("skipped") or [])
                            + (info.get("unreadable_dirs") or [])))
    if not rows:
        if info.get("needs_manual"):
            return ("not verified -- no editable manuscript or cover letter was found; the text "
                    "lives in non-editable file(s): " + ", ".join(info["needs_manual"][:4])
                    + " (the author must convert/count it; the agents' M19 sweep is authoritative)")
        if unmeasured:
            return ("not verified -- no measurable manuscript-shaped document was found, and "
                    f"{len(unmeasured)} file(s) could not be measured: "
                    + ", ".join(unmeasured[:4]) + ("..." if len(unmeasured) > 4 else "")
                    + " (the author must provide/count them; the agents' M19 sweep is "
                      "authoritative)")
        return ("no manuscript-shaped document found to count "
                "(the agents' M19 sweep is authoritative)")
    parts = []
    over_base_n = 0
    for r in rows:
        if r["section"] == "cover letter":
            _pref = ("within preference" if r.get("within_preference")
                     else "OUTSIDE-PREFERENCE")
            parts.append(
                f"cover letter persuading part {r['words']} words ({_pref})"
                + (f", {r.get('total_words', r['words'])} words total"
                   if r.get("total_words") is not None else "")
                + (" OVER-TOTAL-CAP" if r.get("over_total_cap") else ""))
            continue
        # THE VENUE BAND (2026-12-13): the journal enforces its own number, the
        # relaxed cap is the pipeline's margin -- print both.
        words, base, cap = r["words"], r.get("base"), r.get("cap")
        band = ""
        if base is not None:
            over_base_n += 1 if words > base else 0
            if words <= base:
                band = f" (venue limit {base}; relaxed cap {cap}; within the venue limit)"
            elif cap is None:
                band = f" (venue limit {base}; {words - base} over it)"
            elif words <= cap:
                band = (f" (venue limit {base}; relaxed cap {cap}; {words - base} over the "
                        f"venue limit, inside the pipeline margin)")
            else:
                band = (f" (venue limit {base}; relaxed cap {cap}; {words - base} over the "
                        f"venue limit, {words - cap} over the relaxed cap)")
        parts.append(f"{r['section'].replace('main text', 'main-text')} {words} words"
                     + band
                     + (" OVER" if r.get("over_limit") else ""))
    over_n = len([r for r in rows if r.get("over_limit")])
    pref_n = len([r for r in rows if r["section"] == "cover letter"
                  and not r.get("within_preference")])
    abs_cap, main_cap = limits["abstract"].get("cap"), limits["main text"].get("cap")
    cover_cap = limits["cover letter"].get("total_max")
    caps_text = (f"caps: abstract {abs_cap if abs_cap is not None else 'none'}, "
                 f"main text {main_cap if main_cap is not None else 'none'}"
                 + (f", cover letter TOTAL {cover_cap}" if cover_cap is not None else ""))
    _no_caps = abs_cap is None and main_cap is None and cover_cap is None
    if _no_caps:
        caps_text = ("no venue cap configured: the counts are recorded for the author to compare "
                     "with the target journal's own guidelines")
    if _no_caps:
        tail = "; counts only (no venue cap configured, so nothing was 'within' a cap)"
    elif over_n:
        tail = (f"; {over_n} over the cap (advisory for ranking -- never a word-count gate; "
                f"an over-cap FINAL package is NOT submission-ready; compress by removing "
                f"redundancy only)")
    elif over_base_n:
        tail = (f"; {over_base_n} measured section(s) over the VENUE's own limit (inside the "
                f"pipeline's relaxed cap -- the journal enforces its own number)")
    elif unmeasured:
        # Do NOT print a clean line over a count that skipped sources.
        tail = "; no measured section is over the cap (not all sources were counted -- see below)"
    else:
        tail = "; all within the relaxed caps"
    cover_min = limits["cover letter"].get("min")
    cover_max = limits["cover letter"].get("max")
    if pref_n:
        # Name the venue the preference is NOT: "not an NBT limit" for the
        # default profile, the generic noun when the profile has no brand. A
        # one-sided profile is printed as that side ("at most 200 words"), never
        # as "None-200" or "no preference".
        preference_owner = "a venue limit"
        venue_id = str(info.get("venue") or "").strip()
        if venue_id:
            try:
                preference_owner = f"{_indefinite(load_venue_profile(venue_id).short)} limit"
            except VenueProfileError:
                pass
        if cover_min is not None and cover_max is not None:
            pref_label = f"the user's {cover_min}-{cover_max}-word preference"
        else:
            pref_label = (f"the user's cover-letter preference "
                          f"({_cover_bound_text(cover_min, cover_max)})")
        tail += (f"; {pref_n} cover letter(s) outside {pref_label} (the user's preference, "
                 f"not {preference_owner}, never a gate)")
    if unmeasured:
        tail += (f"; NOT counted in these figures: {len(unmeasured)} source(s) that could not be "
                 "measured: " + ", ".join(unmeasured[:4])
                 + ("..." if len(unmeasured) > 4 else "")
                 + " (the count covers the measured sections only; the agents' M19 sweep is "
                   "authoritative)")
    return (f"{len(rows)} section(s) "
            f"[{', '.join(parts[:6])}] ({caps_text}{tail})")


def final_clean_readme_text(ctx: Ctx, certification: dict, final: dict,
                            final_clean: dict) -> str:
    """The SIBLING status document that always accompanies corpus_<root>/.

    The verdict, the blockers, the champion identity and the package digests --
    written next to the directory, never inside it (anything inside would become
    manuscript content in the next run).
    """
    cert = certification or {}
    fc = final_clean or {}
    # Two axes, two lines (2026-12-13). The single word `CERTIFIED` claimed an
    # external attestation about the manuscript; `VERIFIED` says only what the
    # verdict can support -- the panel was complete and the champion re-derives
    # from the recorded ledger -- while the second line answers the question the
    # author actually has.
    _decision = decision_label(cert)
    _submission = submission_label(cert)
    pin = final.get("pin") or {}
    stored = final.get("stored") or {}
    _pub = final_clean_dirname(ctx.root)
    L = [f"# {_pub} — status", ""]
    L.append(f"Generated: {utcnow()}  |  pipeline root: `{ctx.root}`  |  "
             f"orchestrator v{VERSION}")
    L.append("")
    L.append(f"**Decision: {_decision}.**")
    L.append(f"**Submission: {_submission}.**")
    L.append("")
    L.append(f"- champion: `{stored.get('champion')}` (round {stored.get('round')}); "
             f"pin `{pin.get('id') or stored.get('pin_id')}`, digest "
             f"`{str(pin.get('digest'))[:12]}`")
    # THE LENGTH STATUS (2026-10-16). `decision.json` has carried the M19
    # `length_note` all along -- including "OVER-VENUE-LIMIT (inside the
    # pipeline's margin)" -- and the SIBLING README, the one document the author
    # actually reads beside the package, did not: the 2026-10-15b CNB package
    # went out with a 3,726-word main text against Nature Biotechnology's own
    # 3,000-word limit and a title page declaring 3,745, and no delivered line
    # said so. The margin is the pipeline's own relaxation, so a submission that
    # uses it MUST be visible where the package is handed over.
    _lens = (fc or {}).get("lengths") or final.get("lengths") or {}
    _note = (length_note(_lens) if _lens
             else str(final.get("length_note") or "").strip())
    if _note:
        L.append(f"- length status (M19): {_note}")
    # A legacy decision.json can carry a bare string here; iterating it wrote
    # one bullet per CHARACTER (F090). decision_report normalizes the same way.
    _blockers = cert.get("blockers")
    if isinstance(_blockers, str):
        _blockers = [_blockers]
    _notes = cert.get("notes")
    if isinstance(_notes, str):
        _notes = [_notes]
    if _blockers:
        L.append("- blockers (why the decision is BLOCKED):")
        L.extend(f"  - {b}" for b in _blockers)
    if _notes:
        L.append("- notes:")
        L.extend(f"  - {n}" for n in _notes)
    L.append(f"- this decision's exit code: {cert.get('exit_code')}")
    if fc.get("skipped"):
        L.append(f"- `{_pub}/`: NOT (re)built by this decision -- {fc['skipped']}")
    else:
        L.append(f"- `{_pub}/`: {fc.get('action', 'published')}; "
                 f"{fc.get('files', '?')} file(s), digest `{str(fc.get('digest'))[:12]}`"
                 + f", {fc.get('raw_data_untouched', 0)} raw-data file(s) untouched")
        _renamed_n = int(fc.get("renamed") or 0)
        if _renamed_n:
            L.append(f"- publication advanced the generation counter on {_renamed_n} "
                     f"file(s) and repointed their references (the pin records the "
                     f"pre-increment scored bytes)")
        _zip = fc.get("zip")
        _zip = _zip if isinstance(_zip, dict) else {}
        if _zip.get("ok") and _zip.get("path"):
            L.append(f"- the same package is compressed at `{_zip['path']}` "
                     f"({_zip.get('files', '?')} file(s), {_zip.get('bytes', '?')} bytes); "
                     f"the directory is kept in place.")
        elif _zip.get("path") and not _zip.get("ok"):
            L.append(f"- NO package archive was written ({_zip.get('error') or 'unknown error'})"
                     f"; the directory is kept in place.")
        # The JOURNAL-FACING archive: only the selected paths, each at its
        # package-relative path. The corpus archive exists for handing the whole
        # judged tree over and must never be what a portal upload points at
        # (2026-12-13).
        _gl = (fc.get("hygiene") or {}).get("published_guideline")
        if _gl:
            L.append(f"- the author's guideline travels at `{_gl}` (bookkeeping: not judged "
                     f"and not submitted, but the next run reads its overrides and its "
                     f"venue/journal/article-type decision).")
        _sz = fc.get("submission_zip")
        _sz = _sz if isinstance(_sz, dict) else {}
        if _sz.get("ok") and _sz.get("path"):
            _extra = [str(x) for x in (_sz.get("extra_files") or [])]
            _extra_txt = (" + " + ", ".join(f"`{x}`" for x in _extra)) if _extra else ""
            L.append(f"- the uploadable submission is `{_sz['path']}` "
                     f"({_sz.get('submitted_files', _sz.get('files', '?'))} submitted "
                     f"file(s){_extra_txt}, {_sz.get('bytes', '?')} bytes); "
                     f"the corpus archive above is for hand-over, not for the journal.")
        elif _sz.get("path") and not _sz.get("ok"):
            L.append(f"- NO submission archive was written ({_sz.get('error') or 'unknown error'}).")
    hygiene = fc.get("hygiene") or {}
    stripped = hygiene.get("stripped_bookkeeping") or []
    if stripped:
        L.append(f"- the pipeline's own by-product(s) were NOT published (stripped by name): "
                 + ", ".join(f"`{n}`" for n in stripped[:8])
                 + (" …" if len(stripped) > 8 else ""))
    word_owner = hygiene.get("removed_word_owner_files") or []
    if word_owner:
        L.append(f"- {len(word_owner)} Word owner (lock) file(s) were NOT published (a Word "
                 f"by-product -- it holds the opening user's name and is not a document): "
                 + ", ".join(f"`{n}`" for n in word_owner[:8])
                 + (" …" if len(word_owner) > 8 else ""))
    present_owner = [
        rel for rel in (hygiene.get("present_non_shippable") or [])
        if is_word_owner_name(Path(rel).name)
    ]
    if present_owner:
        L.append(f"- {len(present_owner)} Word owner (lock) file(s) remain in the judged bytes "
                 f"and cannot be removed without breaking the champion identity; the journal "
                 f"submission assembly excludes them: "
                 + ", ".join(f"`{n}`" for n in present_owner[:8]))
    junk = hygiene.get("removed_platform_junk") or []
    if junk:
        L.append(f"- {len(junk)} operating-system by-product file(s) were NOT published (a "
                 f"download/desktop stub such as `<name>:Zone.Identifier` or `.DS_Store`: no "
                 f"content, and a name that reads like a file the submission does not "
                 f"contain): " + ", ".join(f"`{n}`" for n in junk[:8])
                 + (" …" if len(junk) > 8 else ""))
    bytecode = hygiene.get("removed_bytecode_cache") or []
    if bytecode:
        L.append(f"- {len(bytecode)} Python bytecode cache file(s) (`*.pyc`) were NOT published "
                 f"(a side effect of RUNNING a helper script -- never a deliverable): "
                 + ", ".join(f"`{n}`" for n in bytecode[:8])
                 + (" …" if len(bytecode) > 8 else ""))
    dangling = hygiene.get("non_submitted_references") or []
    # A coverage gap is NOT a dangling reference: the file could not be read, so
    # the PKG-2 scan never ran on it. Printing it under "the author must repair
    # these" with a `None` reference reported a defect nobody found (F247).
    _pkg2_gap = [r for r in dangling if r.get("coverage_gap") or r.get("gap")]
    _measured = [r for r in dangling
                 if not (r.get("coverage_gap") or r.get("gap"))]
    _pkg2 = [r for r in _measured if str(r.get("rule") or "PKG-2") != "PKG-3"]
    _pkg3 = [r for r in _measured if str(r.get("rule") or "") == "PKG-3"]
    if _pkg2_gap:
        L.append(f"- {len(_pkg2_gap)} document(s) could NOT be scanned for dangling "
                 f"references (coverage gap, advisory -- PKG-2 was not evaluated on them):")
        for _row in _pkg2_gap[:8]:
            L.append(f"  - `{_row.get('file')}`: {_row.get('detail')}")
    if _pkg2:
        _renamed_n = int((fc or {}).get("renamed") or 0)
        _pub_rule = ("publication advanced the generation counter and repointed "
                     "references (scored content unchanged)"
                     if _renamed_n else
                     "publication preserves the scored digest")
        L.append(f"- **{len(_pkg2)} dangling reference(s) (PKG-2) remain in the judged "
                 f"bytes** -- {_pub_rule}, so the author must repair these before upload:")
        for _row in _pkg2[:12]:
            L.append(f"  - `{_row.get('file')}` line {_row.get('line')}: "
                     f"`{_row.get('reference')}` -- {_row.get('detail')}")
    if _pkg3:
        L.append(f"- {len(_pkg3)} name(s) the package carries nowhere (PKG-3, advisory): "
                 f"confirm the locator or drop the pointer -- this is not a must-repair "
                 f"PKG-2 row:")
        for _row in _pkg3[:12]:
            L.append(f"  - `{_row.get('file')}` line {_row.get('line')}: "
                     f"`{_row.get('reference')}` -- {_row.get('detail')}")
    held_readmes = hygiene.get("held_internal_readme_notes") or []
    if held_readmes:
        L.append(f"- {len(held_readmes)} `README*.md`/`README*.txt` file(s) carrying a revision "
                 f"session's own working notes were NOT published (held outside the package at "
                 f"`reports/{README_NOTE_HOLD_DIRNAME}/`; the author's documentation is carried "
                 f"by the corpus, but a note that narrates how the package was produced may "
                 f"not ship): " + ", ".join(f"`{r.get('file')}`" for r in held_readmes[:6])
                 + (" …" if len(held_readmes) > 6 else ""))
        for r in held_readmes[:3]:
            _row = (r.get("rows") or [{}])[0]
            L.append(f"  - `{r.get('file')}` line {_row.get('line')}: "
                     f"{str(_row.get('evidence'))[:160]}")
    decl = hygiene.get("submission_declaration") or {}
    if decl.get("policy") == "filename-prefix":
        L.append(f"- the SUBMITTED SET is the path-prefix set: every path whose file or "
                 f"directory name starts with `{decl.get('prefix') or SUBMISSION_FILE_PREFIX}` "
                 f"({decl.get('submitted_count', len(decl.get('files') or []))} file(s); every "
                 f"submission-surface check above was made against that set -- the other "
                 f"{len(decl.get('carried_not_submitted') or [])} carried file(s) are not part "
                 f"of the submission)")
    elif decl.get("declared"):
        L.append(f"- the SUBMITTED SET comes from the package's own `{decl.get('readme')}`: "
                 + " / ".join(f"`{p}`" for p in decl.get("patterns") or [])
                 + f" ({decl.get('submitted_count', len(decl.get('files') or []))} file(s); every "
                   f"submission-surface check above was made against that set -- the other "
                   f"{len(decl.get('carried_not_submitted') or [])} carried file(s) are not part "
                   f"of the submission)")
    elif decl.get("ignored_reason"):
        L.append(f"- the submission-set declaration was IGNORED "
                 f"({decl['ignored_reason']}); the submission-surface checks used the pipeline's "
                 f"own model (the corpus minus the evidence areas, `code/` and the author's "
                 f"READMEs)")
    internal = hygiene.get("internal_artifacts") or []
    # A too-large file's PKG-1 row is a coverage gap, not a finding: printing it
    # under "must remove or rewrite" accused the package of material nobody read
    # (F11). The gap is reported in its own paragraph.
    _internal_gaps = [r for r in internal if r.get("gap") or r.get("coverage_gap")]
    internal = [r for r in internal if not (r.get("gap") or r.get("coverage_gap"))]
    if _internal_gaps:
        L.append("")
        L.append(f"**{len(_internal_gaps)} file(s) could NOT be scanned for internal "
                 f"material (PKG-1 coverage gap) -- whether they carry the pipeline's own "
                 f"ledger/report text is UNKNOWN; inspect them by hand:**")
        for r in _internal_gaps[:12]:
            L.append(f"  - `{r.get('file')}`: {str(r.get('detail'))[:240]}")
    if internal:
        L.append("")
        L.append(f"**{len(internal)} internal-artifact finding(s) in the published package "
                 f"(PKG-1) -- the author must remove or rewrite these before submitting:**")
        for r in internal[:12]:
            L.append(f"  - `{r.get('file')}` line {r.get('line')}: {r.get('detail')}")
        if len(internal) > 12:
            L.append(f"  - … and {len(internal) - 12} more (see reports/decision.json)")
    ref_strip = hygiene.get("removed_dangling_references") or {}
    if ref_strip.get("removed"):
        L.append("")
        _strip_artifact = str(ref_strip.get("artifact") or "").strip()
        L.append(f"Dangling references: {ref_strip['removed']} sentence(s) that pointed at "
                 f"content this submission does not carry (the analysis code, the raw data, "
                 f"the review feedback, a README) were REMOVED from the to-be-submitted "
                 f"document(s) -- a submitted file may not refer to what it does not ship. "
                 f"The removal ran in the stage that wrote the champion, BEFORE it was pinned: "
                 f"the published bytes already carry the repair (publication itself preserves "
                 f"the judged bytes). The removed sentences are recorded verbatim in "
                 f"`reports/decision.json` (`final_clean.hygiene.removed_dangling_references`)"
                 + (f" and in `{_strip_artifact}`" if _strip_artifact else "") + ":")
        for f in (ref_strip.get("files") or [])[:12]:
            for s in (f.get("removed") or [])[:4]:
                L.append(f"  - `{f.get('file')}`: {str(s)[:200]}")
    if ref_strip.get("removed_links"):
        L.append("")
        L.append(f"Local-path links: {ref_strip['removed_links']} attached-template link(s) "
                 f"pointing at a path on somebody's own machine (the venue's Word template "
                 f"carries one into every restyled package) were REMOVED from the package "
                 f"part(s) that named them:")
        for f in (ref_strip.get("files") or [])[:12]:
            for s in (f.get("removed_links") or [])[:4]:
                L.append(f"  - `{f.get('file')}`: {str(s)[:200]}")
    _ref_remaining = ref_strip.get("remaining") or []
    _ref_gaps = [r for r in _ref_remaining if r.get("coverage_gap") or r.get("gap")]
    _ref_dangling = [r for r in _ref_remaining
                     if not (r.get("coverage_gap") or r.get("gap"))]
    if _ref_dangling:
        L.append("")
        L.append(f"**{len(_ref_dangling)} dangling reference(s) could NOT be removed "
                 f"mechanically (PKG-2) -- a structural file or a sentence carrying a live "
                 f"citation field; the author must repair them:**")
        for r in _ref_dangling[:12]:
            L.append(f"  - `{r.get('file')}` line {r.get('line')}: `{r.get('reference')}`")
    if _ref_gaps:
        L.append("")
        L.append(f"**{len(_ref_gaps)} PKG-2 coverage gap(s): document(s) could not be "
                 f"scanned for dangling references, so their pointers remain unchecked:**")
        for r in _ref_gaps[:12]:
            L.append(f"  - `{r.get('file')}`: {r.get('detail')}")
    # REV-1/REV-2: the champion's OWN open items (2026-10-15). This block is the
    # reason the readme exists: a CERTIFIED verdict answers "did the process
    # hold?", never "is anything left for the author". Without it the readme said
    # "submission-ready" while the revision had handed the author 7-9 items --
    # and the only pointer to them was a path inside the run's sandbox.
    oi = fc.get("open_items")
    if not isinstance(oi, dict):
        # A malformed non-object open_items is reported by final_clean_manifest
        # / package_readiness (F11); the readme renderer must not crash first
        # and hide that problem (R02).
        oi = {}
    oi_items = open_items_rows(oi, "items")
    oi_dropped = open_items_rows(oi, "discarded")
    if oi_items or oi_dropped or (oi.get("manual_steps") and oi.get("manual_steps_items")):
        L.append("")
        L.append(f"**Open item(s) the champion's own revision handed to the author "
                 f"({len(oi_items)} unresolved"
                 + (f", {len(oi_dropped)} discarded without the auditor's support"
                    if oi_dropped else "")
                 + ") -- the pipeline cannot fix these offline. They are readiness findings: "
                   "under `decide --require-ready` they are certification blockers, and "
                   "without that gate they are reported outside the process verdict:**")
        if oi.get("run"):
            L.append(f"  - source: the champion's producing run `{oi['run']}` "
                     f"({oi.get('kind') or 'stage'}); its hand-off list is copied beside this "
                     f"file as `{FINAL_CLEAN_STEPS_NAME}`")
        for it in oi_items[:14]:
            L.append(f"  - `{it.get('id')}` [{it.get('status')}] "
                     f"{it.get('check') or ''} {it.get('severity') or ''}".rstrip()
                     + (f" -- {str(it.get('location'))[:160]}" if it.get("location") else ""))
        if len(oi_items) > 14:
            L.append(f"  - … and {len(oi_items) - 14} more (see `readiness.open_items` in "
                     f"`reports/decision.json` and `{FINAL_CLEAN_STEPS_NAME}`)")
        for it in oi_dropped[:6]:
            L.append(f"  - `{it.get('id')}` [DISCARDED by the reviser, auditor verdict "
                     f"`{it.get('audit_verdict') or 'none'}`] "
                     + (f"-- {str(it.get('location'))[:160]}" if it.get("location") else ""))
    _all_pdfs = hygiene.get("pdf_artifacts") or []
    # A coverage gap (the inspector failed) is not an artifact finding: it says
    # FMT-PDF1..3 were NOT evaluated, and printing it under "an unreadable
    # export" accused the package of a defect nobody measured (F163).
    pdfs = [r for r in _all_pdfs if not (r.get("gap") or r.get("advisory"))]
    pdf_gaps = [r for r in _all_pdfs if r.get("gap") or r.get("advisory")]
    prov = hygiene.get("display_provenance") or []
    if prov:
        L.append("")
        L.append(f"**{len(prov)} display-item provenance contradiction(s) (PKG-5) -- two shipped "
                 f"surfaces attribute the same item to different tools; the author must say which "
                 f"side is right:**")
        for r in prov[:12]:
            L.append(f"  - `{r.get('file')}` [{r.get('rule')}] {r.get('item')}: "
                     f"{str(r.get('detail'))[:300]}")
    contr = hygiene.get("contradictions") or []
    if contr:
        L.append("")
        L.append(f"**{len(contr)} self-contradiction(s) in the published package (PKG-6/7/8/9) "
                 f"-- the same submission makes two statements that cannot both hold; the "
                 f"author must decide which is true:**")
        for r in contr[:12]:
            L.append(f"  - `{r.get('file')}` [{r.get('rule')}]: {str(r.get('evidence'))[:220]}")
    if pdfs:
        L.append("")
        L.append(f"**{len(pdfs)} PDF artifact finding(s) in the published package "
                 f"(FMT-PDF*) -- a form that renders blank or an unreadable export:**")
        for r in pdfs[:12]:
            L.append(f"  - `{r.get('document')}` [{r.get('rule')}]: {r.get('detail')}")
        if len(pdfs) > 12:
            L.append(f"  - … and {len(pdfs) - 12} more (see reports/decision.json)")
    if pdf_gaps:
        L.append("")
        L.append(f"- {len(pdf_gaps)} PDF(s) could NOT be inspected (coverage gap, advisory -- "
                 f"FMT-PDF1..3 were not evaluated on them):")
        for r in pdf_gaps[:8]:
            L.append(f"  - `{r.get('document')}`: {r.get('detail')}")
    xfa_exports = hygiene.get("xfa_exports") or []
    if xfa_exports:
        L.append("")
        L.append("Readable rendering(s) of the form answers (generated by the pipeline, so the "
                 "answers can be reviewed even where the PDF shell shows the Adobe placeholder):")
        for r in xfa_exports[:8]:
            L.append(f"  - `{r.get('document')}` -> `{r.get('export')}`")
    zu = hygiene.get("zotero_unlinked") or {}
    live_fields = hygiene.get("zotero_live_fields") or []
    unlinked = zu.get("documents") or []
    fields_before = sum((zu.get("fields_before") or {}).values()) if isinstance(
        zu.get("fields_before"), dict) else 0
    if zu.get("requested") and not live_fields and unlinked:
        L.append("")
        L.append(f"Citation fields: refreshed and UNLINKED in the published copy "
                 f"({len(unlinked)} document(s), {fields_before} field(s) flattened to plain "
                 f"citation text carrying the verified numbering) — no Word/Zotero conversion "
                 f"can renumber it. The pinned copies in this run keep the live fields.")
    elif zu.get("requested") and live_fields:
        L.append("")
        L.append(f"**Citation fields: flattening was requested but {len(live_fields)} document(s) "
                 f"still carry live fields** (the offline refresh refused them; see "
                 f"`readiness.findings` and the formatter's `zotero_refresh.skip`): "
                 + ", ".join(f"`{r.get('file')}` ({r.get('fields')})" for r in live_fields[:6]))
    elif zu and zu.get("requested") is False and fields_before and live_fields:
        L.append("")
        L.append(f"Citation fields: refreshed and left LIVE in the published copy "
                 f"({fields_before} field(s)) — publication preserves the judged bytes, so "
                 f"unlinking them in the final submission file is the author's own step. To "
                 f"have the pipeline flatten every candidate BEFORE it is judged, set "
                 f"`format_policy.unlink_zotero_fields: true` (or the stage-side "
                 f"`unlink_zotero_fields_at_publish`) and re-run; `decide` cannot flatten a "
                 f"judged package.")
    package_findings = cert.get("package_findings") or []
    _blocking = [f for f in package_findings if not f.get("advisory")]
    _advisory = [f for f in package_findings if f.get("advisory")]
    if cert.get("certified") and _blocking:
        # Counts, not a blanket claim (2026-12-13). "The pipeline fixed
        # everything it can fix offline" was false whenever the champion's own
        # revision left ledger items open: the delivered CNB package fixed 4 of
        # the 25 confirmed findings and handed the rest to the author because
        # they live in read-only evidence, a filled form or artwork.
        _fc_oi = fc.get("open_items")
        _open = open_items_rows(_fc_oi, "items")
        _fixed = [i for i in _open if str(i.get("status")) == "fixed-with-caveat"]
        _author = [i for i in _open if str(i.get("status")) == "manual-required"]
        _tally = (f"This revision changed {len(_fixed)} ledger item(s) in-package; "
                  f"{len(_author)} remain author work the pipeline may not invent."
                  if _open else
                  "The remaining items are listed here and in `reports/decision.json` "
                  "(`readiness.findings`).")
        L.append("")
        L.append(f"**Submission readiness: NOT READY -- {len(_blocking)} package-level "
                 f"finding(s) above (including every open review item the champion's own "
                 f"revision handed to the author) must be resolved (or explicitly waived) "
                 f"before this package "
                 f"is uploaded.** {_tally} `decide --require-ready` turns them into blockers.")
    if _blocking:
        # The NOT READY sentence above says the items are "listed here"; print
        # them in EVERY certification state, not only when certified (F241).
        L.append("")
        L.append(f"{len(_blocking)} BLOCKING package-level item(s) (the readiness verdict):")
        for _f in _blocking[:14]:
            L.append(f"  - `{_f.get('document') or '(package)'}` [{_f.get('rule')}]: "
                     f"{str(_f.get('detail'))[:260]}")
        if len(_blocking) > 14:
            L.append(f"  - … and {len(_blocking) - 14} more (see `readiness.findings`)")
    elif cert.get("submission_ready") is False:
        L.append("")
        L.append("**Submission readiness: see `reports/decision.json` `readiness` block.**")
    if _advisory:
        L.append("")
        L.append(f"{len(_advisory)} ADVISORY item(s) (reported, never gated -- the pipeline "
                 f"cannot decide them):")
        for _f in _advisory[:10]:
            L.append(f"  - `{_f.get('document')}` [{_f.get('rule')}]: "
                     f"{str(_f.get('detail'))[:220]}")
        if len(_advisory) > 10:
            L.append(f"  - … and {len(_advisory) - 10} more")
    L.append("")
    if not (final_clean or {}).get("files"):
        L.append(f"> **`{_pub}/` was NOT published.** "
                 + (f"The reason: {final_clean.get('skipped')}. " if final_clean and
                    final_clean.get("skipped") else ""))
        _stale = str((final_clean or {}).get("stale_dir") or "")
        if _stale:
            # The skip branches never touch `dst`, so an OLDER package can still
            # be on disk. Saying "there is no champion directory" beside it was
            # false, and the stale bytes are the obvious `setup --source` target
            # (F039): name it and say it is not this decision's.
            L.append(f"> A directory from an EARLIER decision is still on disk at "
                     f"`{_stale}`. It is NOT this decision's output, its bytes were not "
                     f"verified here, and it must not be used as the next run's "
                     f"`--source`.")
        else:
            L.append("There is no champion directory to start the next run from; the decision "
                     "and its blockers above are the record of this run.")
    elif cert.get("certified"):
        _named = list(cert.get("named_gaps") or [])
        if cert.get("submission_ready") is False:
            L.append("This directory is the champion corpus. The panel completed and signed "
                     "the comparison; the readiness findings above still block upload. "
                     f"`setup --source {ctx.root / final_clean_dirname(ctx.root)}` starts the "
                     "next run from these bytes.")
        elif _named:
            # A certified decision with an operator-chosen gap is NOT a clean
            # round (AGENTS.md rule 10): name the gap here, beside the package.
            L.append(f"This directory is the champion corpus. The decision is certified, "
                     f"but it carries {len(_named)} named gap(s) -- "
                     + "; ".join(_named)
                     + f". `setup --source {ctx.root / final_clean_dirname(ctx.root)}` starts "
                     f"the next run from it; this round is NOT reported clean.")
        else:
            L.append(f"This directory is the certified champion corpus: "
                     f"`setup --source {ctx.root / final_clean_dirname(ctx.root)}` starts the "
                     f"next run from it.")
    else:
        L.append("> **Do not treat this directory as a certified answer.** It is the champion "
                 "corpus this decision produced; the blockers above say why the decision was "
                 "not signed. Inspect it, or start the next run from it only after resolving "
                 "them.")
    L.append("")
    L.append("(This file is a SIBLING of the directory on purpose: the directory must stay a "
             "byte-clean manuscript corpus, so anything written into it would become manuscript "
             "content in the next run.)")
    return "\n".join(L)


def list_regular_names(path, on_gap=None, label: str = "") -> set:
    """Basenames of the regular FILES directly under `path`.

    An unreadable directory is a COVERAGE GAP, not an empty directory: when
    `on_gap` is given it receives the named reason and the caller gets an empty
    set instead of a PermissionError escaping the check (F25).
    """
    names = set()
    try:
        for p in Path(path).iterdir():
            if p.is_symlink():
                if on_gap is not None:
                    on_gap(f"{label or path}: {p.name} is a symlink; it was NOT "
                           f"treated as a regular staged file")
                continue
            if p.is_file():
                names.add(p.name)
        return names
    except OSError as e:
        if on_gap is not None:
            on_gap(f"{label or path}: the directory could not be listed "
                   f"({type(e).__name__}: {e}); its files were NOT inspected")
        return set()


def _ooxml_word_readability(data: bytes) -> str:
    """The reason a `.docx`/`.docm` payload is not a readable Word package.

    A readable ZIP is not an OOXML package: an empty zip, a renamed `.xlsx`, or
    a package missing its content-types/document part used to be rewritten and
    called sanitized. Returns "" for a readable Word package, else a named
    reason. Used by the judge-view transform (F127); the lower-level sanitizer
    still accepts partial parts for the OOXML unit transforms.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = set(z.namelist())
            if "[Content_Types].xml" not in names:
                return "missing [Content_Types].xml"
            if "word/document.xml" not in names:
                return "missing word/document.xml"
            try:
                ET.fromstring(z.read("word/document.xml"))
            except ET.ParseError as e:
                return f"word/document.xml is not parseable: {e}"
    except (zipfile.BadZipFile, OSError, KeyError, RuntimeError,
            NotImplementedError, zlib.error, EOFError) as e:
        # A corrupt DEFLATE stream raises zlib.error from ZipFile.read(), not
        # BadZipFile; `docx_is_readable` already treats it as unreadable (F21).
        return f"not a readable OOXML zip ({e})"
    return ""


def corpus_text_documents(sources: list, raw_text: bool = False,
                          include_bib: bool = False,
                          problems: list = None) -> list:
    """[(document name, [(text, is_reference, is_heading)])] for the corpus.

    `problems`, when a list, receives `{document, error}` for every source
    document that could not be read. A corrupt submitted document used to be
    dropped silently, making it indistinguishable from a document with no prose
    (F091).

    DOCX text is read with the full paragraph map (styles drive the reference
    and heading flags); .tex/.md text goes through the same LaTeX stripping the
    style rules use. Stage scratch (`work/`) and bookkeeping are skipped, exactly
    like every other corpus scan.

    `raw_text` hands a TEXT source over as ONE row holding the file's own bytes
    (decoded), and `include_bib` adds `*.bib` to the suffixes read. The M2
    reference seed reads that view and every other scan keeps the stripped one:
    the paragraph reader folds each paragraph onto one line and strips the LaTeX
    scaffolding, which destroys the `\\bibitem{key}` marker a LaTeX bibliography
    is found by -- so a `thebibliography` documented ZERO entries on the
    production path, and a `.bib` file (whose `@type{key,` markers the same
    reader knows) was never read at all.
    """
    mod = _format_module()
    out = []
    # The same later-source-override filter `corpus_manifest` applies by
    # construction (its {path: digest} map) and the DOCX branch of
    # scan_format_in_sources applies explicitly: without it a path provided by
    # two sources was read TWICE -- every paragraph of the collided document
    # fed the placeholder / number-provenance / prose scans under one name, from
    # stale bytes the corpus builder never ships.
    overrides = corpus_source_overrides(sources)
    for i, (src, prefix, excluded) in enumerate(sources):
        if not src.is_dir() or mod is None:
            continue
        for p in _docx_files_under(src):
            if not p.is_file() or p.name.startswith("~$") or _is_aux_doc(p.name) \
                    or is_bookkeeping_name(p.name):
                continue
            rel = p.relative_to(src).as_posix()
            if (prefix + rel) in overrides[i]:
                continue                      # a later source provides this path
            if excluded and excluded_corpus_component(rel, excluded):
                continue
            if is_non_manuscript_rel(rel):
                # Evidence areas and feedback/response documents are never
                # submission prose: placeholder and number-provenance scans read
                # the submission documents only.
                continue
            if is_code_rel(prefix + rel):
                # `code/` is revision content, never manuscript prose (F066).
                continue
            if "work" in rel.split("/")[:-1]:
                continue
            try:
                with zipfile.ZipFile(p) as z:
                    # errors="replace", like every other reader: a legacy byte
                    # must not throw a UnicodeDecodeError straight past the
                    # unreadable-package guard and abort the whole scan.
                    raw = _docx_xml_part(z, "word/document.xml")
                if raw is None:
                    if problems is not None:
                        problems.append({"document": prefix + rel,
                                         "error": "the DOCX has no word/document.xml"})
                    continue
                xml = _decode_text_source(raw, "replace")
            except (zipfile.BadZipFile, KeyError, OSError, RuntimeError,
                    NotImplementedError, zlib.error, EOFError) as e:
                if problems is not None:
                    problems.append({"document": prefix + rel,
                                     "error": f"{type(e).__name__}: {e}"})
                continue
            rows = []
            for _p0, _p1, para in mod.paragraphs(xml):
                style = mod.elem_val(mod.ppr_of(para), "pStyle")
                rows.append((mod.text_of(para), style == "Bibliography",
                             _style_id_is_heading(style)))
            out.append((prefix + rel, rows))
        suffixes = (".tex", ".ltx", ".md", ".markdown", ".txt") \
            + ((".bib",) if include_bib else ())
        for p in _files_under_ci(src, suffixes):
            if _is_aux_doc(p.name) or is_bookkeeping_name(p.name):
                continue
            if (prefix + p.relative_to(src).as_posix()) in overrides[i]:
                continue                      # a later source provides this path
            rel = p.relative_to(src).as_posix()
            if excluded and excluded_corpus_component(rel, excluded):
                continue
            if is_non_manuscript_rel(rel):
                continue        # evidence area, not submission prose (see above)
            if is_code_rel(prefix + rel):
                # `code/` is revision content, never manuscript prose: the
                # `.txt`/`.md` branch used to omit the guard the DOCX branch
                # above already applies, so a code-source note entered the
                # number/term/outline/placeholder ledgers as submission prose
                # (F108).
                continue
            if "work" in rel.split("/")[:-1]:
                continue
            if raw_text:
                raw = read_text_bounded(p)
                if raw is None:
                    if problems is not None:
                        problems.append({"document": prefix + rel,
                                         "error": "the text source is unreadable or "
                                                  "over the package-text budget"})
                    continue
                out.append((prefix + rel, [(raw, False, False)]))
                continue
            # Read once so an unreadable/oversized source is a NAMED gap, not
            # an empty paragraph list that looks like clean prose (F091).
            raw = read_text_bounded(p)
            if raw is None:
                if problems is not None:
                    problems.append({"document": prefix + rel,
                                     "error": "the text source is unreadable or over "
                                              "the package-text budget"})
                continue
            paras = text_source_paragraphs(p, raw=raw)
            out.append((prefix + rel, [(t, False, False) for t in paras]))
    return out


def number_provenance_report(sb: Path, sources: list) -> dict:
    """Numbers in the abstract/legends that no shipped table proves (advisory)."""
    mod = _format_module()
    if mod is None:
        return {}
    proved = {}
    for rel in ("work/NUMBERS_LEDGER.md", f"{GUIDED_REVIEW_DIR}/work/NUMBERS_LEDGER.md"):
        for row in parse_markdown_table(sb / rel):
            if str(row.get("source") or "").strip():
                proved[str(row.get("number") or "").strip()] = str(row.get("source"))
    unsourced = []
    _text_gaps = []
    for name, rows in corpus_text_documents(sources, problems=_text_gaps):
        # A COVER LETTER is not the abstract/legend surface this report is about.
        # `section_kinds` types every letter body paragraph as "front", so the
        # letter was counted here (134 "unsourced" numbers on the neohet package,
        # the first example a letter sentence). A number the letter quotes is
        # the letter's to justify, not the manuscript's ledger.
        if mod.is_cover_letter_doc(Path(name).name):
            continue
        paras = [r[0] for r in rows]
        kinds = mod.section_kinds(paras, [r[2] for r in rows])
        for i, text in enumerate(paras):
            # "front" is the author/title line and supplementary .tex source,
            # not abstract/legend prose: counting it produced 760 of 765
            # "unsourced" numbers (mostly ORCID fragments) on a real package.
            if kinds[i] not in ("abstract", "legend"):
                continue
            # An ORCID is an identifier, never a result to prove; its digit
            # groups were split into 0000/0002/9684/5643.
            if re.search(r"\b\d{4}-\d{4}-\d{4}-\d{3}[\dX]\b", text):
                continue
            for m in mod.NUMBER_RE.finditer(text):
                num = m.group(0)
                if num.replace(",", "") in ("0", "1", "2", "3"):
                    continue
                if num in proved:
                    continue
                unsourced.append({"document": name, "number": num,
                                  "sentence": re.sub(r"\s+", " ", text)[:110]})
    return {"unsourced": len(unsourced), "proved": len(proved),
            "examples": unsourced[:8],
            "text_gaps": _text_gaps}

# --- moved from p06 to keep the ordered part under its 10,000-line cap ---

def _marker_stage_ok(kind, stage) -> bool:
    # A marker that names NO stage cannot prove it belongs to this stage: only
    # a ROOT marker may omit it (the run context identifies the stage there);
    # a stray candidate must name it (F023).
    if stage is None or not str(stage).strip():
        return False
    allowed = _MARKER_STAGE_ALIASES.get(str(kind or ""), {str(kind or "")})
    return str(stage) in allowed


def _signal_names_this_run(data, rec: dict, name: str) -> bool:
    """Does this candidate signal name THIS run (and stage) and nothing else?

    Deliberately strict: the stage is what makes a stray file unambiguous (a
    revise sandbox carries the auditor's `audit/` copy, so a marker that names
    `audit` must never be adopted as the reviser's own), and a `run_id` that
    names another run is another session's property. A file that does not parse
    is never adopted.
    """
    if not isinstance(data, dict):
        return False
    if name == SCORES_FILE:
        # The judge's sheet carries an OPAQUE target token while the run record
        # holds the raw version id: comparing the two id spaces rejected every
        # modern stray sheet. A sheet that names THIS run is this run's signal;
        # an ANONYMOUS sheet names nothing and is never adopted (F189).
        rid, tid = data.get("run_id"), data.get("target_id")
        if rid is not None:
            return rid == rec.get("id")
        if tid is not None:
            # The token is the value the judge was actually issued; compare it
            # FIRST. A sheet naming the raw version id is still this run's (the
            # judge-sheet validator warns about the contract but accepts it), so
            # that spelling stays accepted as the fallback.
            token = rec.get("judge_target_token")
            if token and tid == token:
                return True
            return not rec.get("target_id") or tid == rec.get("target_id")
        return False
    elif not _marker_stage_ok(rec.get("kind"), data.get("stage")):
        return False
    # A stray/anonymous marker is another run's property: requiring the exact
    # run id (with the stage test above) stops `{"status":"complete"}` from
    # being adopted as this run's completion signal (F023).
    return data.get("run_id") == rec.get("id")


def _cache_member(cache: Path, rel) -> Path:
    """`rel` as a path UNDER `cache`, or None when it escapes the cache.

    The cache manifest is agent-writable data: an absolute or `../` entry was
    used as a read/write path, copying attacker-chosen bytes outside the
    sandbox (F052).
    """
    try:
        p = Path(str(rel or ""))
    except (TypeError, ValueError):
        return None
    if not str(rel or "") or p.is_absolute():
        return None
    try:
        (cache / p).resolve().relative_to(cache.resolve())
    except (OSError, ValueError, RuntimeError):
        return None
    return p


def _input_digests(rec: dict) -> set:
    """sha256 of every read-only INPUT file of a run, whatever its path.

    Content, not path, is what identifies an inherited file: the revise stage is
    REQUIRED to copy the base's documents into revised/, so the same bytes appear
    under a different relative path, and a path-keyed index would fail to
    recognize them (a false failure of a correctly-produced package). Matching on
    the digest also covers an empty file that was inherited verbatim.
    """
    digests = set()
    _manifest = rec.get("inputs_manifest")
    if not isinstance(_manifest, dict):
        return digests
    for _area, man in _manifest.items():
        if not isinstance(man, dict):
            # A nested area value can be any JSON value (F010/F011).
            continue
        files = man.get("files")
        if not isinstance(files, dict):
            # `files` itself is schema-accepted as any JSON value; a list/string
            # raised AttributeError and an int TypeError on every structured
            # postcheck of the damaged run (F024).
            continue
        for _rel, dig in files.items():
            if isinstance(dig, str) and dig:
                digests.add(dig)
    return digests


def _input_doc_keys(rec: dict) -> set:
    """Version-token-stripped basenames of the run's read-only input files.

    Used only for EMPTY files, whose bytes carry no information (every empty file
    has the same digest): an empty file counts as inherited only when the input
    tree already carried a file of that (version-token-insensitive) name, so an
    agent's own empty/truncated output is still reported as unfinished.
    """
    keys = set()
    _manifest = rec.get("inputs_manifest")
    if not isinstance(_manifest, dict):
        return keys
    for _area, man in _manifest.items():
        if not isinstance(man, dict):
            continue
        files = man.get("files")
        if not isinstance(files, dict):
            continue
        for rel in files:
            if isinstance(rel, str) and rel:
                keys.add(_doc_key(Path(rel).name))
    return keys


def repair_regression_problems(delta: dict) -> list:
    """Mechanical regressions the bounded repair introduced (post > pre).

    The repair's span check proves WHERE the text changed; it cannot prove the
    change made the package worse. A repair that adds a parenthetical can add a
    finding-tier format row (FMT-T8b) or push a section over its length cap, and
    the panel scores exactly those rows. Rule 1C makes the code-side postcheck a
    hard gate for a repaired package, so a count that grew between
    `revised_prerepair/` and the repaired package fails the attempt: the repair
    can still reject the row (rule 1B's `rejected` outcome) instead of shipping
    the regression.

    Same deterministic detectors the panel uses (`code_side_evidence`). Only
    counts that GREW are reported; a repair that removes rows is never penalized.
    """
    problems = []
    if not isinstance(delta, dict):
        return problems

    def _pair(key, sub_before, sub_after, label):
        d = delta.get(key) or {}
        try:
            b = int(d.get(sub_before) or 0)
            a = int(d.get(sub_after) or 0)
        except (TypeError, ValueError):
            return
        if a > b:
            problems.append(f"{label} {b} -> {a}")

    _pair("format_rows", "before", "after", "finding-tier format row(s)")
    _fmt = delta.get("format_rows") or {}
    _sev_before, _sev_after = _fmt.get("severity_before"), _fmt.get("severity_after")
    if isinstance(_sev_before, dict) and isinstance(_sev_after, dict):
        # ANY tier may not grow, even when the total is unchanged.
        for _tier in sorted(set(_sev_before) | set(_sev_after)):
            try:
                _b = int(_sev_before.get(_tier) or 0)
                _a = int(_sev_after.get(_tier) or 0)
            except (TypeError, ValueError):
                continue
            if _a > _b:
                problems.append(
                    f"{_tier}-severity format row(s) {_b} -> {_a}")
    else:
        # Older recorded deltas carry only the high counter.
        _pair("format_rows", "high_before", "high_after", "high-severity format row(s)")
    _pair("over_cap_sections", "before", "after", "over-cap section(s)")
    _pair("over_cap_words", "before", "after", "words over the length cap")
    _pair("placeholders", "before", "after", "hand-off placeholder(s)")
    # Counts alone cannot see a same-severity SWAP: removing FMT-A and adding
    # a different FMT-B leaves every tier total unchanged. Compare the row
    # identities too and report any identity the repair introduced.
    _ids_before = _fmt.get("row_ids_before")
    _ids_after = _fmt.get("row_ids_after")
    if isinstance(_ids_before, list) and isinstance(_ids_after, list):
        def _identity(raw):
            if isinstance(raw, (list, tuple)):
                return tuple(str(x) for x in raw)
            return (str(raw), "", "", "")
        before_ids = {_identity(x) for x in _ids_before}
        for raw in _ids_after:
            ident = _identity(raw)
            if ident in before_ids:
                continue
            rule, document, location, severity = (list(ident) + ["", "", "", ""])[:4]
            problems.append(
                f"new {severity or 'unspecified'}-severity format row "
                f"{rule or '?'} at {document or '?'}:{location or '?'}")
    return problems


_DOC_ROLE_TOKEN_RE = re.compile(
    r"(?:-0x[0-9a-f]{12}|-[0-9a-f]{7}|[-_][vV]\d+|[-_][a-z])+$")
_DOC_ROLE_TOKEN_ONE_RE = re.compile(
    r"-0x[0-9a-f]{12}|-[0-9a-f]{7}|[-_][vV]\d+|[-_][a-z]")
_DOC_ROLE_EXTS = {".docx", ".doc", ".pdf", ".tex", ".ltx", ".md", ".txt",
                  ".rtf", ".odt", ".bib"}
_DOC_ROLE_AUX_RE = re.compile(
    r"\.(?:tracking|logging)-[A-Za-z0-9]+(?=\.|$)", re.IGNORECASE)
# A figure/panel stem: `fig-1-a`, `Figure 2b`, `supp-fig-3-c`. Its trailing
# letter is part of the DOCUMENT'S NAME, not a stale arm letter, so the token
# pass appending `-0x…` must not fold two panels into one role.
_DOC_ROLE_FIGURE_PART_RE = re.compile(
    r"^(?:fig(?:ure)?|supp(?:lementary)?(?:[-_ .]?fig(?:ure)?)?)[-_ .]?\d+[-_ .]?[a-z]$",
    re.IGNORECASE)


def document_role_key(name: str) -> str:
    """The DOCUMENT ROLE of a payload filename, with every token generation removed.

    `apply_revision_token_to_dir` APPENDS the new `-0x…` token to a name that
    already carries a legacy 7-hex one, so a package that held both generations
    before the rename holds two files with the same role afterwards
    (`coverLetter-0x26e2….docx` and `coverLetter-e831b80-0x26e2….docx`). This
    folds such a run so the two spellings name ONE role.

    A lone legacy 7-hex ending IS folded HERE, because a package that carries
    `coverLetter-0x….docx` and `coverLetter-e831b80.docx` has two copies of one
    document even before the token pass renames the second; folding only the
    current token would attribute that pre-existing duplicate to whichever stage
    applied the token. This is the duplicate rule's own role key: RT4b's
    `_repair_identity_rel` still treats `main-4f3a9c1.docx` and `main.docx` as
    DIFFERENT documents (the plan-row identity must not match a stale copy).

    A lone LETTER suffix is NOT folded: `fig-1-a.pdf` and `fig-1-b.pdf` are two
    different figure files, and the duplicate rule is a hard stage gate, so it
    takes the conservative direction (the legacy arm letter only folds inside a
    longer token run, e.g. `main-a-0x….docx`).

    Tracking/logging auxiliaries and non-document extensions keep their own
    identity (they are not payload documents).
    """
    text = str(name or "")
    if not text or _DOC_ROLE_AUX_RE.search(text):
        return ""
    suffix = Path(text).suffix.lower()
    if suffix not in _DOC_ROLE_EXTS:
        return ""
    stem = Path(text).stem
    match = _DOC_ROLE_TOKEN_RE.search(stem)
    if match:
        run = match.group(0)
        n_tokens = len(_DOC_ROLE_TOKEN_ONE_RE.findall(run))
        ends_with_current = bool(re.search(
            r"(?:-0x[0-9a-f]{12}|-[0-9a-f]{7}|[-_][vV]\d+)$", run))
        if n_tokens >= 2 or ends_with_current:
            prefix = stem[:match.start()]
            # `fig-1-a` + `-0x…`: strip only the version token, keep the panel
            # letter and the figure identity. `main-a-0x…` still folds entirely:
            # the lone arm letter there is a stale generation.
            # A lone notional arm letter is a separate token, not the first
            # character of a legacy 7-hex token (`fig-1-e831b80` is `fig-1`,
            # not panel `e`); require a token boundary after the letter (F16).
            letter = re.match(r"[-_][a-z](?=[-_]|$)", run)
            if letter and _DOC_ROLE_FIGURE_PART_RE.match(prefix + letter.group(0)):
                stem = prefix + letter.group(0)
            else:
                stem = prefix
    return stem + suffix


def format_row_document_identity(name) -> str:
    """The stable identity of the document a code-side format row belongs to.

    A format row records the file's NAME (`r["document"]`), and every stage that
    saves a package re-tokenises that name (`-0x…` appended by
    `apply_revision_token_to_dir`). Keying the repair gate on the raw name made
    an inherited row look NEW the moment a stage wrote its output under a fresh
    token, so the gate refused a package the stage had not worsened:

      * 2026-12-13 sci-reports: the same three Supplementary rows
        (`FMT-T8c`/`FMT-T9d`/`FMT-T9h`, identical evidence) were reported as new
        after `-0xbc2bce07f9ab` became `-0xf708a26d3672`, twice;
      * 2026-12-12 neohet: `FMT-R5` at the same three reference paragraphs was
        reported as new after `-0xef93a5b7abad` became `-0x732372c9355b`.

    A repair is allowed to rename its output; the row's identity must not depend
    on that rename. Return the document ROLE (`document_role_key`, which already
    folds every token generation it models), falling back to the basename with
    the same token generations stripped so a non-document attachment (or an
    auxiliary name) still has an identity of its own.
    """
    text = str(name or "").strip()
    if not text:
        return ""
    key = document_role_key(text)
    if key:
        # Case is PRESERVED: two files whose names differ only in case are two
        # documents on a case-sensitive filesystem, and folding them would hide
        # a repair that swapped one for the other.
        return key
    base = Path(text).name
    stem = Path(base).stem
    # Reuse the document-role token rules on the stem (as a `.docx` name) so
    # the fallback has the SAME token grammar as a document: a lone arm/panel
    # letter is not a revision token (`figure-1-a.png` and `figure-1-b.png` are
    # two different attachments), while a current/legacy token generation is
    # folded (`figure-1-0x….png` and `figure-1-0x….png` are one).
    _run = _DOC_ROLE_TOKEN_RE.search(stem)
    if _run and re.fullmatch(r"-[0-9a-f]{7}", _run.group(0)):
        # A lone legacy seven-hex attachment token stays part of its filename
        # identity (fig-1234567.png != fig-1234568.png, and the same holds when
        # the hex contains a-f: fig-e831b80.png != fig.png); document-role
        # names still fold through document_role_key above (F32/R02).
        return stem + Path(base).suffix
    folded = document_role_key(stem + ".docx")
    if folded:
        stem = Path(folded).stem
    else:
        stripped = _DOC_ROLE_TOKEN_RE.sub("", stem) or stem
        stem = stripped
    return stem + Path(base).suffix


def duplicate_role_problems(before_dir: Path, after_dir: Path,
                            gaps: list = None) -> tuple:
    """(regressions, carried) for payload documents shipped more than once per role.

    The repaired/revised package must not carry two payload documents for one
    role on its submission surface: the journal submission then holds two
    versions of a document, and the panel scores the duplicate as a defect (the
    0423 `M9` major: "duplicate roles; v2 ships one each"). `regressions` are
    roles whose copy count GREW between the stage's input and its output (the
    stage introduced the duplicate); `carried` are roles that were already
    duplicated before it (an inherited defect, reported but not charged to this
    stage).

    `work/` scratch, the read-only evidence/code areas, and files a submission
    declaration excludes cannot ship, so their copies are not payload roles.
    """
    def _files(root: Path) -> dict:
        out = {}
        root = Path(root)
        try:
            _decl, is_submitted = declared_submission_filter(root)
        except Exception:                                             # noqa: BLE001
            is_submitted = lambda _rel: True                          # noqa: E731
        try:
            def _walk_err(exc):
                if gaps is not None:
                    gaps.append(f"{getattr(exc, 'filename', root)}: "
                                f"{type(exc).__name__}: {exc}")
            walk = os.walk(str(root), followlinks=False, onerror=_walk_err)
            for dirpath, dirnames, filenames in walk:
                # A symlinked subdirectory is not package content (the corpus
                # walkers refuse it too), and walking it could read outside the
                # package.
                dirnames[:] = sorted(
                    d for d in dirnames if not (Path(dirpath) / d).is_symlink())
                for name in sorted(filenames):
                    # CHANGELOG.md/agent_log.md and the rest of the pipeline's
                    # bookkeeping are not payload documents: two generations of
                    # a CHANGELOG were charged as a duplicate role (F13).
                    if is_bookkeeping_name(name):
                        continue
                    p = Path(dirpath) / name
                    if p.is_symlink() or not p.is_file():
                        continue
                    rel = p.relative_to(root).as_posix()
                    if not is_submitted(rel):
                        continue
                    if _submission_not_content_area(rel):
                        continue
                    if any(part in CORPUS_EXCLUDE_TOP
                           for part in Path(rel).parts[:-1]):
                        continue
                    key = document_role_key(name)
                    if key:
                        out.setdefault(key, []).append(rel)
        except OSError:
            return out
        return out

    before, after = _files(before_dir), _files(after_dir)
    regressions, carried = [], []
    for role in sorted(after):
        now = sorted(after.get(role) or [])
        was = before.get(role) or []
        if len(now) < 2:
            continue
        if len(now) > len(was):
            regressions.append((role, was, now))
        else:
            carried.append((role, was, now))
    return regressions, carried


def stage_after_sources(rec: dict, after_sources, ctx=None, pkg_dir=None):
    """The corpus sources the stage's AFTER evidence scan must use.

    The bounded repair's postcheck runs on a COPY of the parent revise record, so
    `freshness_vid` still resolves the PARENT arm (`a{k}`): passing that vid to
    `corpus_sources` would scan the pre-repair package instead of `pkg_dir`, and
    a before/after delta would compare a package with itself (no regression can
    ever be seen). The repaired package IS `pkg_dir` (`revised/`), so its scan
    uses the plain directory view -- but it must keep the run's `code/` source
    under the `code/` prefix, because the recorded corpus digest and the judge
    target include it. Dropping code/ made the AFTER pack describe a smaller
    corpus than the pin, so a code-only regression was invisible (design F30).
    """
    if _stage_kind(rec) == "revision_repair":
        srcs = []
        try:
            sb = ctx.sandbox_of(rec) if ctx is not None else None
        except (OSError, ValueError, RuntimeError):
            sb = None
        if sb is not None:
            code_dir = Path(sb) / CODE_DIR
            try:
                refused = _symlinked_source_root_refused(code_dir, ctx.root)
            except (OSError, ValueError, RuntimeError):
                refused = True
            if code_dir.is_dir() and not refused:
                srcs.append((code_dir, CODE_DIR + "/", ()))
        if pkg_dir is not None and Path(pkg_dir).is_dir():
            srcs.append((Path(pkg_dir), "", CORPUS_EXCLUDE_TOP))
        return srcs or None
    return after_sources


def _stage_kind(rec: dict) -> str:
    """The stage kind the package checks must use.

    The bounded repair's postcheck runs `postcheck_revise` on a COPY of the
    parent revise record (`check = dict(parent)`), so its `kind` still reads
    `revise`. The repair postcheck marks that copy `chain_stage =
    "revision_repair"`; every repair-specific gate reads that marker, never the
    inherited `kind` (otherwise the gates are dead code).
    """
    return str(rec.get("chain_stage") or rec.get("kind") or "")


def stage_baseline_dir(rec: dict, sb, input_dir, warns: list, errs: list = None):
    """The directory a stage's before/after evidence delta starts from.

    The bounded repair's baseline is its OWN pre-repair package, not the round's
    `base/`: `base/` is the pristine pre-revision input, so a delta against it
    would bill the revision's work to the repair and could never isolate a
    regression the repair introduced (a plan correction that adds a
    finding-tier format row, e.g. the FMT-T8b nested parenthesis).
    `revised_prerepair/` is the snapshot the applied-change audit already uses
    for that guarantee.

    The sandbox is agent-writable, so `revised_prerepair/` can be replaced with
    a symlink after the snapshot: `is_dir()` follows it and the evidence gate
    then hashes an outside tree. A symlink -- or a directory resolving outside
    the sandbox -- is TAMPERED, never a baseline: the repair is refused instead
    of comparing it with outside content.
    """
    if _stage_kind(rec) != "revision_repair":
        rec["evidence_baseline"] = "input"
        return input_dir
    pre = sb / "revised_prerepair"
    tampered = ""
    try:
        if pre.is_symlink():
            tampered = "revised_prerepair/ is a symlink"
        elif pre.exists() and not is_within(pre, sb):
            tampered = "revised_prerepair/ resolves outside the sandbox"
        built = not tampered and pre.is_dir() and any(pre.iterdir())
    except OSError:
        built = False
    if built:
        rec["evidence_baseline"] = "prerepair"
        return pre
    rec["evidence_baseline"] = "input"
    if tampered:
        (errs if errs is not None else warns).append(
            f"REPAIR-REGRESSION: the pre-repair baseline {tampered}; the repaired "
            f"package cannot be compared with its own pre-repair baseline, so the "
            f"repair is refused")
        return input_dir
    warns.append(
        "REPAIR-REGRESSION: revised_prerepair/ is missing, so the mechanical "
        "regression gate cannot compare the repaired package with its pre-repair "
        "baseline; the gate is UNENFORCED on this package")
    return input_dir


def stage_evidence_delta(before: dict, after: dict, fixer_rules=None) -> dict:
    """The before/after count delta the stage checks read.

    Rows the pipeline's OWN format fixer gained in this pass are attributed to
    the fixer, not to the stage (`_scan_rule_delta`): the caption merge changes
    the text model, so counting them against a repair would fail it for the
    fixer's reclassification.
    """
    rules = {str(x) for x in (fixer_rules or [])}

    def _over_cap(ev):
        return len(((ev or {}).get("lengths") or {}).get("over_limit") or [])

    def _over_cap_words(ev):
        rows = ((ev or {}).get("lengths") or {}).get("rows") or []
        total = 0
        for row in rows:
            if not isinstance(row, dict):
                continue
            try:
                cap = row.get("cap")
                if cap is not None:
                    words = int(row.get("words") or 0)
                    cap_i = int(cap)
                    if words > cap_i:
                        total += words - cap_i
                    continue
                total_words = row.get("total_words")
                total_max = row.get("total_max")
                if total_words is not None and total_max is not None:
                    tw = int(total_words)
                    tm = int(total_max)
                    if tw > tm:
                        total += tw - tm
                    continue
                if row.get("over_limit"):
                    total += max(0, int(row.get("words") or 0))
            except (TypeError, ValueError, OverflowError):
                continue
        return total

    def _placeholders(ev):
        return int(((ev or {}).get("placeholders") or {}).get("count") or 0)

    def _fmt_rows(ev):
        rows = ((ev or {}).get("format") or {}).get("rows") or []
        # Advisory rows (e.g. FMT-T9c policy gaps) are recorded and disposed,
        # never finding-tier regressions: keep them out of the hard repair gate.
        return [r for r in rows
                if str(r.get("rule") or "") not in rules
                and str(r.get("tier") or "").strip().lower() != "advisory"]

    def _fmt_high(ev):
        return sum(1 for r in _fmt_rows(ev)
                   if str(r.get("severity") or "").strip().lower() == "high")

    def _fmt_severities(ev):
        # Per-tier counts, not only total+high: a count-preserving low->medium
        # upgrade left both old counters unchanged, so the hard repair gate
        # could not see it (design finding F21).
        counts = {}
        for r in _fmt_rows(ev):
            tier = str(r.get("severity") or "").strip().lower() or "unspecified"
            counts[tier] = counts.get(tier, 0) + 1
        return counts

    def _fmt_row_ids(ev):
        # Rule + DOCUMENT IDENTITY + location + severity: the per-tier counts
        # cannot distinguish a removed low row from a newly introduced low row,
        # and the raw filename cannot distinguish a row the stage INHERITED
        # under an older token from one it introduced under a new one.
        return sorted({(str(r.get("rule") or ""),
                        format_row_document_identity(r.get("document")),
                        str(r.get("location") or ""),
                        str(r.get("severity") or "").strip().lower())
                       for r in _fmt_rows(ev)})

    return {
        "over_cap_sections": {"before": _over_cap(before), "after": _over_cap(after)},
        "over_cap_words": {"before": _over_cap_words(before),
                           "after": _over_cap_words(after)},
        "placeholders": {"before": _placeholders(before), "after": _placeholders(after)},
        "format_rows": {
            "before": len(_fmt_rows(before)),
            "after": len(_fmt_rows(after)),
            "high_before": _fmt_high(before),
            "high_after": _fmt_high(after),
            "severity_before": _fmt_severities(before),
            "severity_after": _fmt_severities(after),
            "row_ids_before": _fmt_row_ids(before),
            "row_ids_after": _fmt_row_ids(after)},
    }


def repair_stage_errors(rec: dict, delta: dict) -> list:
    """The hard code-side gate for a repaired package (rule 1C).

    A repair may only reduce the deterministic counts the panel scores; a count
    that grew between `revised_prerepair/` and the repaired package refuses the
    attempt. The repair can still record the row `rejected` (rule 1B) instead of
    shipping the regression.
    """
    if _stage_kind(rec) != "revision_repair":
        return []
    # A repair with no pre-repair snapshot falls back to the round's `base/`,
    # which would bill the REVISION's own changes to the repair. The gate is
    # then unenforced (the baseline warning already says so), never wrong.
    if rec.get("evidence_baseline") != "prerepair":
        return []
    regressions = repair_regression_problems(delta)
    rec["repair_regression"] = regressions
    if not regressions:
        return []
    return ["REPAIR-REGRESSION: the bounded repair left the package worse than its "
            "pre-repair baseline (" + "; ".join(regressions) + "): refusing the "
            "repaired package, because the panel scores these rows and the repair "
            "may only reduce them. Re-apply the confirmed row without introducing a "
            "new finding-tier format or length problem, or record the row `rejected` "
            "with its reason. The before/after counts are recorded in the stage's "
            "`evidence_delta` (and in CODE_SCANS_after.json when the evidence scan "
            "runs)"]


def package_gates_without_format_fix(ctx, rec: dict, sb, input_dir, pkg_dir,
                                    warns: list, errs: list):
    """Run the package gates that do NOT depend on `--format-fix`.

    The regression/duplicate checks used to live only inside the before/after
    evidence scan, which `--format-fix off` skips entirely -- so an operator
    override of the FORMATTER silently unenforced the repair's hard gate and the
    duplicate rule (rule 1C says those gates are hard). The repair's mechanical
    delta is re-derived here against `revised_prerepair/`; the duplicate rule
    runs for every stage. Nothing is normalized and no file is written.
    """
    base = stage_baseline_dir(rec, sb, input_dir, warns, errs)
    if (_stage_kind(rec) == "revision_repair" and base.is_dir()
            and Path(pkg_dir).is_dir()):
        try:
            before = code_side_evidence(ctx, base, f"{rec['id']}:before")
            after = code_side_evidence(ctx, pkg_dir, f"{rec['id']}:after")
            delta = stage_evidence_delta(
                before, after, rec.get("format_fix_rules_introduced"))
            errs.extend(repair_stage_errors(rec, delta))
        except Exception as e:                                        # noqa: BLE001
            warns.append(f"REPAIR-REGRESSION: the regression gate could not run "
                         f"({type(e).__name__}: {e}); the gate is UNENFORCED on this "
                         f"package")
    duplicate_stage_gate(rec, base, pkg_dir, warns, errs)


def duplicate_stage_gate(rec: dict, before_dir, pkg_dir, warns: list, errs: list):
    """Charge a duplicate payload document to the stage that introduced it.

    A package that carries two documents for one role is not one submission (the
    panel scores it "duplicate roles"; the 0423 `M9` major). An inherited
    duplicate is reported, never charged to a stage that only passed it on.
    """
    try:
        # Without the stage's own input there is nothing to compare against, so a
        # duplicate cannot be ATTRIBUTED to this stage. Stay SILENT when the
        # package carries one document per role (the rule cannot fail a stage for
        # a package it did not build); name the gap only when duplicates exist.
        _wrong_baseline = (_stage_kind(rec) == "revision_repair"
                           and rec.get("evidence_baseline") != "prerepair")
        if _wrong_baseline or not Path(before_dir).is_dir():
            rec["duplicate_documents"] = {"introduced": [], "carried": []}
            _dup_gaps = []
            _r, _c = duplicate_role_problems(pkg_dir, pkg_dir, gaps=_dup_gaps)
            if _dup_gaps:
                warns.append("DUPLICATE-DOCUMENTS: unreadable director(ies) hid payload "
                             "files from the duplicate-role check: "
                             + "; ".join(_dup_gaps[:4]))
            if _c:
                _why = ("the repair's pre-repair snapshot is missing"
                        if _wrong_baseline
                        else "the stage's input directory is missing")
                warns.append(
                    f"DUPLICATE-DOCUMENTS: {_why}, so a duplicate payload document "
                    f"cannot be attributed to this stage; the rule is UNCHECKED on "
                    f"this package")
            return
        _dup_gaps = []
        regressions, carried = duplicate_role_problems(before_dir, pkg_dir,
                                                       gaps=_dup_gaps)
        if _dup_gaps:
            warns.append("DUPLICATE-DOCUMENTS: unreadable director(ies) hid payload "
                         "files from the duplicate-role check: "
                         + "; ".join(_dup_gaps[:4]))
    except Exception as e:                                            # noqa: BLE001
        regressions, carried = [], []
        warns.append(f"DUPLICATE-DOCUMENTS: the duplicate-role check could not run "
                     f"({type(e).__name__}: {e}); the package is UNCHECKED on that rule")
        return
    rec["duplicate_documents"] = {
        "introduced": [{"role": r, "before": b, "after": a} for r, b, a in regressions],
        "carried": [{"role": r, "before": b, "after": a} for r, b, a in carried],
    }
    for role, before_names, after_names in regressions:
        errs.append(
            f"DUPLICATE-DOCUMENTS: this stage ships {len(after_names)} payload "
            f"document(s) for one role ({role}: {', '.join(after_names)}) where its "
            f"input carried {len(before_names) or 0} ({', '.join(before_names) or 'none'}). "
            f"Keep exactly ONE copy per role and remove the stale generation(s): "
            f"the journal submission cannot carry two versions of the "
            f"same document, and the panel scores the duplicate as a defect")
    if carried:
        warns.append(
            "DUPLICATE-DOCUMENTS: the package already carried more than one payload "
            "document for role(s) " + ", ".join(r for r, _b, _a in carried)
            + " before this stage; it is reported (not charged to this stage), and the "
            "author must keep one copy per role")


# ======================================================================================
# Seeded decision-table IDENTITY gate (split out of p06 to keep every part under
# 10,000 lines). `_ev_seeded_pins` builds the pins from the code-side evidence pack,
# `review_seeded_row_pins` (p06) adds the seeds that need the corpus, and
# `seeded_identity_problems` is the ONE comparison the postcheck and the session's own
# pre-flight both run, so their verdicts agree by construction.
# ======================================================================================
_SEED_DOC_TOKEN_RE = re.compile(
    r"(?:-0x[0-9a-fA-F]{12}|[-_][vV]\d+)(?=\.[A-Za-z0-9]+$)")
# A legacy seven-hex token is folded only for DOCUMENT-role names, matching
# format_row_document_identity; an attachment such as fig-1234567.png keeps its
# distinct identity (F32 + the earlier attachment rule).
_SEED_LEGACY_DOC_TOKEN_RE = re.compile(
    r"-[0-9a-fA-F]{7}(?=\.[A-Za-z0-9]+$)")


def _seed_document_identity(value) -> str:
    """A seed-pin identity cell with any revision token folded out of a file name.

    The revision-token pass renames every document (`main-0xold.docx` ->
    `main-0xnew.docx`), including a legitimate re-tokenization between the
    seeded base and the delivered package. The seeded rows cannot be edited
    ("never edit seeded cells"), so pinning the raw token made every seeded row
    look dropped after a token change (F03). Only a cell that actually carries a
    document token is folded, through the SAME document-role identity the format
    checks use; a sentence or value cell is left untouched.
    """
    cell = _seed_cell(value)
    if not cell:
        return cell
    _fold = bool(_SEED_DOC_TOKEN_RE.search(cell))
    if not _fold and Path(cell).suffix.lower() in _DOC_ROLE_EXTS:
        _fold = bool(_SEED_LEGACY_DOC_TOKEN_RE.search(cell))
    if not _fold:
        return cell
    head, sep, name = cell.rpartition("/")
    folded = format_row_document_identity(name)
    if not folded or folded == name:
        return cell
    return _seed_cell(f"{head}{sep}{folded}")


def _seed_pin(rel: str, columns: list, rows, label: str, identity=None) -> dict:
    """One seeded table's pin: the header shape, the count and each row identity."""
    rows = list(rows or [])
    identities = []
    for row in rows:
        if not isinstance(row, dict):
            identities = []
            break
        vals = list(identity(row) if identity else _seed_row_identity(row, columns))
        identities.append([_seed_document_identity(v) for v in vals])
    return {"columns": list(columns), "count": len(rows), "label": label,
            "rows": identities}


def _ev_seeded_pins(ev: dict) -> dict:
    """The seed pins that follow from the code-side evidence pack ALONE.

    Split out of `review_seeded_row_pins` so the sandbox materializer -- which
    already holds the same `ev` -- can capture the pins beside the seed for the
    in-session pre-flight, without a second corpus scan. The postcheck keeps
    re-deriving them from the read-only `base/`, so the captured copy is a
    PREVIEW input only and tampering with it cannot weaken the gate.
    """
    pins = {}

    def add(rel: str, columns: list, rows, label: str, identity=None) -> None:
        pins.setdefault(rel, []).append(
            _seed_pin(rel, columns, rows, label, identity))

    add("artifacts/M18_caption_words.md",
        ["document", "caption", "words"],
        (ev.get("captions") or {}).get("captions") or [], "M18")
    add("artifacts/M19_length.md", ["document", "section", "words"],
        (ev.get("lengths") or {}).get("rows") or [], "M19")
    add("artifacts/M8_terms.md", ["document", "term", "count"],
        (ev.get("terms") or {}).get("rows") or [], "M8")
    # M20 was the one seeded table without an identity pin: the gate counted
    # rule ids, so deleting the code-seeded row and emitting an invented row
    # with the same rule id passed (F045). The three identity cells are the
    # rendered seed's stable columns.
    add("artifacts/M20_formatting.md", ["rule", "location", "evidence"],
        (ev.get("format") or {}).get("rows") or [], "M20")
    add("artifacts/OUTLINE.md", ["document", "heading", "paragraph"],
        (ev.get("outline") or {}).get("rows") or [], "OUTLINE")
    add("artifacts/PLACEHOLDERS.md", ["document", "paragraph", "class", "payload"],
        (ev.get("placeholder_ledger") or {}).get("rows") or [], "PLACEHOLDERS",
        # The renderer caps the payload at 100 characters (p04_utils
        # `ph_rows`); the identity must use the SAME cell.
        identity=lambda r: [_seed_cell(v) for v in (
            r.get("document"), r.get("document_paragraph"),
            r.get("class"), (r.get("payload") or "")[:100])])
    add("artifacts/CLAIM_STRENGTH.md", ["document", "paragraph", "kind", "direction"],
        (ev.get("claims") or {}).get("rows") or [], "CLAIM_STRENGTH")
    add("artifacts/M30_hierarchy_reconciliation.md",
        ["document", "kind", "number", "unit", "sentence"],
        (ev.get("hierarchy") or {}).get("rows") or [],
        "A. written values with candidate producers",
        # The renderer caps the sentence at 110 characters. `unit` is an
        # identity cell: without it a `5 mg` -> `5 g` edit kept the same
        # identity and passed the seeded-row gate.
        identity=lambda r: [_seed_cell(v) for v in (
            r.get("document"), r.get("kind"), r.get("number"), r.get("unit"),
            (r.get("sentence") or "")[:110])])
    add("artifacts/M30_hierarchy_reconciliation.md",
        ["file", "line", "symbol", "value"],
        (ev.get("code_literals") or {}).get("rows") or [],
        "B. code/config literals")
    add("artifacts/M30_hierarchy_reconciliation.md",
        ["written claim", "method token"],
        (ev.get("negative_claims") or {}).get("rows") or [],
        "C. written negative claims",
        # The seed rows carry `claim`/`token`; the artifact's own columns are
        # "written claim"/"method token".
        # The renderer caps the written claim at 110 characters.
        identity=lambda r: [_seed_cell(v) for v in
                            ((r.get("claim") or "")[:110], r.get("token"))])
    def _number_identity(r) -> list:
        return [_seed_cell(v) for v in (r.get("document"), r.get("document_paragraph"),
                                        r.get("number"), r.get("unit"))]

    num_rows = [dict(r) for r in ((ev.get("numbers") or {}).get("rows") or [])]
    add("artifacts/M4_numbers.md", ["document", "paragraph", "number", "unit"],
        num_rows, "M4", identity=_number_identity)
    add("artifacts/NUMBERS_LEDGER.md", ["document", "paragraph", "number", "unit"],
        num_rows, "NUMBERS_LEDGER", identity=_number_identity)
    # The corpus-dependent pins that used to exist ONLY in the postcheck
    # (`review_seeded_row_pins`): the in-session pre-flight missed them, so a
    # review that broke M24/GLOSSARY/IDENTIFIERS/GENE_LEDGER/M2_references got a
    # clean preview and failed at postcheck. Derive them here from the same
    # corpus so the preview and the postcheck pin the SAME tables. (F07)
    _corpus_path = str((ev or {}).get("corpus") or "").strip()
    base = Path(_corpus_path) if _corpus_path else None
    if base is not None and base.is_dir():
        try:
            mod = _format_module()
            if mod is None or not hasattr(mod, "reference_integrity_rows"):
                raise RuntimeError("the format module's reference_integrity_rows is unavailable")
            _ref_gaps = []
            refs = mod.reference_integrity_rows(
                corpus_text_documents([(base, "", CORPUS_EXCLUDE_TOP)], raw_text=True,
                                      include_bib=True, problems=_ref_gaps))
            if _ref_gaps:
                pins.setdefault("artifacts/M2_references.md", []).append({
                    "columns": ["document", "entry", "identifier"], "count": 0,
                    "label": "M2",
                    "error": ("the M2 reference seed could not read "
                              + ", ".join(f"{g['document']} ({g['error']})"
                                          for g in _ref_gaps[:5])
                              + "; the M2 table's seeded rows are UNKNOWN, not clean"),
                })
            add("artifacts/M2_references.md",
                ["document", "entry", "identifier"], refs or [], "M2",
                identity=lambda r: [_seed_cell(r.get("document")),
                                    _seed_cell(r.get("entry") or "—"),
                                    _seed_cell(r.get("identifier") or "(no DOI read)")])
        except Exception as e:                                         # noqa: BLE001
            pins.setdefault("artifacts/M2_references.md", []).append({
                "columns": ["document", "entry", "identifier"], "count": 0, "label": "M2",
                "error": (f"the M2 reference seed could not be re-derived from base/ "
                          f"({type(e).__name__}: {e}); the M2 table's seeded rows are UNKNOWN, "
                          f"not clean"),
            })
        mod = None
        docs = None
        try:
            mod = _format_module()
            if mod is None:
                raise RuntimeError("the format module is unavailable")
            _num_gaps = []
            docs = corpus_text_documents([(base, "", CORPUS_EXCLUDE_TOP)],
                                         problems=_num_gaps)
            if _num_gaps:
                docs = None
                raise RuntimeError(
                    "unreadable corpus document(s): "
                    + ", ".join(f"{g['document']} ({g['error']})" for g in _num_gaps[:5]))
            add("artifacts/IDENTIFIERS.md", ["document", "kind", "value"],
                mod.identifier_rows(docs), "IDENTIFIERS",
                identity=lambda r: [_seed_cell(v) for v in
                                    (r.get("document"), r.get("kind"), r.get("value"))])
            _gene_rows = mod.gene_symbol_rows(docs)
            _prov = (ev or {}).get("provenance")
            _gene_ids = (_prov or {}).get("gene_identities") if isinstance(_prov, dict) else None
            _gene_identity = lambda r: [_seed_cell(v) for v in
                                        (r.get("document"), r.get("symbol"))]
            if isinstance(_gene_ids, list) and all(
                    isinstance(x, (list, tuple)) and len(x) >= 2 for x in _gene_ids):
                # The seeded GENE_LEDGER lists only the HGNC-resolved rows; pin
                # that exact resolved set (the preview carries it from the
                # provenance lookup, the postcheck from the seed snapshot).
                add("artifacts/GENE_LEDGER.md", ["document", "symbol"],
                    [{"document": x[0], "symbol": x[1]} for x in _gene_ids],
                    "GENE_LEDGER", identity=_gene_identity)
            elif _gene_rows:
                # Candidate symbols exist but their resolution verdicts are not
                # reconstructable: a count-0 pin would silently disable the gate.
                pins.setdefault("artifacts/GENE_LEDGER.md", []).append({
                    "columns": ["document", "symbol"], "count": 0,
                    "label": "GENE_LEDGER",
                    "error": ("the GENE_LEDGER lookup verdicts could not be reconstructed "
                              "from the recorded seed lookup snapshot; its seeded rows are "
                              "UNKNOWN, not clean"),
                })
            else:
                add("artifacts/GENE_LEDGER.md", ["document", "symbol"], [],
                    "GENE_LEDGER", identity=_gene_identity)
        except Exception as e:                                         # noqa: BLE001
            for _rel, _label in (("artifacts/IDENTIFIERS.md", "IDENTIFIERS"),
                                 ("artifacts/GENE_LEDGER.md", "GENE_LEDGER")):
                pins.setdefault(_rel, []).append({
                    "columns": [], "count": 0, "label": _label,
                    "error": (f"the {_label} seed could not be re-derived from base/ "
                              f"({type(e).__name__}: {e}); its seeded rows are UNKNOWN, not clean"),
                })
        try:
            if mod is None or docs is None:
                raise RuntimeError("the corpus text/module was unavailable for the concept seed")
            concept_rows, glossary_rows = [], []
            for name, rows in docs:
                paras = [r[0] for r in rows]
                is_ref = [r[1] for r in rows]
                for r in mod.concept_family_rows(paras, is_ref):
                    concept_rows.append(dict(r, document=name))
                for r in mod.glossary_seed_rows(paras, is_ref):
                    glossary_rows.append(dict(r, document=name))
            add("artifacts/M24_concepts.md",
                ["document", "rule", "severity", "evidence", "detail"], concept_rows, "M24")
            add("artifacts/GLOSSARY.md",
                ["document", "concept", "family A forms", "A count", "family B forms",
                 "B count"], glossary_rows, "GLOSSARY")
        except Exception as e:                                         # noqa: BLE001
            for _rel, _label in (("artifacts/M24_concepts.md", "M24"),
                                 ("artifacts/GLOSSARY.md", "GLOSSARY")):
                pins.setdefault(_rel, []).append({
                    "columns": [], "count": 0, "label": _label,
                    "error": (f"the {_label} seed could not be re-derived from base/ "
                              f"({type(e).__name__}: {e}); its seeded rows are UNKNOWN, not clean"),
                })
    return pins


def _identity_hints(missing, cols, want_ids, have_ids, blocks) -> list:
    """Why a seeded identity is missing, in the terms the session can act on.

    Three failure modes have been observed to produce the same "deleted" verdict
    (2026-12-11): a seeded cell ANNOTATED (the delivered cell contains the seed's
    value plus a document name or a page range), the table SPLIT by blank lines
    (rows read back as one-row tables), and a row MOVED or collapsed (a shared
    document/paragraph merged into one row, or a different paragraph value). Each
    hint names the mechanism, never just "the row is gone".
    """
    hints = []
    for row in missing[:2]:
        key = tuple(row)
        seeded, delivered = want_ids.get(key, 0), have_ids.get(key, 0)
        if seeded > 1:
            hints.append(
                f"`{' | '.join(row)}` is seeded {seeded} time(s) and the delivered table "
                f"carries {delivered}: rows that share an identity are separate "
                f"occurrences, so never merge or drop one")
    seen = set()
    for row in missing[:3]:
        for block in blocks:
            for candidate in block["rows"]:
                got = tuple(_seed_document_identity(candidate.get(c, "")) for c in cols)
                if got == tuple(row) or len(got) != len(row):
                    continue
                diffs = [k for k in range(len(cols)) if got[k] != row[k]]
                if len(diffs) != 1:
                    continue
                k = diffs[0]
                # The observed annotation mode: the delivered cell CONTAINS the
                # seed's value (`p169` -> `<doc> p169`, `caption 1` ->
                # `caption 1 (S1-S22 template)`). A merely different value is
                # not a near miss worth naming.
                if not row[k] or row[k] not in got[k] or got in seen:
                    continue
                seen.add(got)
                hints.append(
                    f"the nearest delivered row is `{' | '.join(got)}` -- `{cols[k]}` "
                    f"reads `{got[k]}` where the seed has `{row[k]}`; a seeded identity cell "
                    f"is reproduced as given (an added document name, page range or page "
                    f"count belongs in `disposition`)")
                break
            if len(hints) >= 2:
                break
    split = [b for b in blocks
             if not b["rows"] and len(b["header"]) > 2
             and (any(c in b["header"] for c in cols)
                  # A data row read as the HEADER carries VALUE cells, so none
                  # of the identity COLUMN NAMES appear. Same width as the pin's
                  # columns and no name match is the wrapped-cell split, not a
                  # header-only table.
                  or (len(b["header"]) == len(cols)
                      and not any(c in b["header"] for c in cols)))]
    if split:
        hints.append(
            f"{len(split)} block(s) of this file are a single data row read as a table "
            f"HEADER (a wrapped cell ends a Markdown table): keep one row per physical line")
    elif any((b.get("blank_splits") or 0) for b in blocks):
        hints.append("the table was split by blank lines (tolerated now); one row per "
                     "physical line with no blank line between rows is the expected format")
    if not hints:
        hints.append(
            "no delivered row carries these cells: the seeded row is ABSENT or was MOVED "
            "to another identity (for example a merged document/paragraph, or a different "
            "paragraph/heading value) -- keep every seeded row as it is and dispose it")
    return hints


def seeded_identity_problems(blocks: list, pins: list,
                             empty_keyed: bool = False) -> list:
    """The seeded-row identity verdict for ONE artifact's blocks and its pins.

    Shared by the postcheck (pins re-derived from the read-only `base/`) and the
    sandbox pre-flight (the same derivation, captured beside the seed), so the
    two verdicts agree by construction instead of by a second implementation.

    A missing identity is NOT always a deletion: on 2026-12-11 two attempts
    annotated a seeded cell (`p4` -> `<doc> p4`), split the table with blank
    lines and merged duplicate identities, and every one of them read as
    "DELETED or REPLACED". The message names the failing cell and the structural
    cause, because a session that cannot see which cell is wrong spends a whole
    retry on the wrong fix.
    """
    problems = []
    for pin in pins or []:
        pin = pin or {}
        error = str(pin.get("error") or "").strip()
        if error:
            # A pin that records WHY it could not be derived (a failed M2
            # reference scan) is UNKNOWN evidence, never a clean table.
            problems.append(error)
            continue
        label = str(pin.get("label") or "").strip()
        named = f" for the `{label}` table" if label else ""
        raw_count = pin.get("count")
        if isinstance(raw_count, bool) or not isinstance(raw_count, int):
            # A malformed/missing count used to become 0, which the `want <= 0`
            # branch skipped: the preview reported no problem while the
            # postcheck re-derived the real count and rejected the table.
            problems.append(f"{label or 'the seeded table'}: the identity pin's `count` "
                            f"is malformed, so the identity preview is unavailable")
            continue
        want = raw_count
        if want <= 0:
            continue
        raw_cols = pin.get("columns") or []
        if not isinstance(raw_cols, list):
            problems.append(f"{label or 'the seeded table'}: the identity pin's `columns` "
                            f"is malformed, so the identity preview is unavailable")
            continue
        cols = [re.sub(r"\s+", " ", str(c or "").strip().lower())
                for c in raw_cols]
        cols = [c for c in cols if c]
        if not cols:
            continue
        matching = []
        for block in blocks:
            header = {re.sub(r"\s+", " ", str(h or "").strip().lower())
                      for h in block["header"]}
            if all(c in header for c in cols):
                matching.append(block)
        present = sum(len(b["rows"]) for b in matching)
        raw_rows = pin.get("rows") or []
        if not isinstance(raw_rows, list) or any(
                x and not isinstance(x, (list, tuple)) for x in raw_rows):
            # A malformed sandbox-writable pin must degrade the preview, not
            # raise `list(1)`. The postcheck still re-derives its own pins.
            problems.append(f"{label or 'the seeded table'}: the identity pin's `rows` "
                            f"are malformed, so the identity preview is unavailable")
            continue
        seed_ids = [list(x) for x in raw_rows if x]
        if seed_ids:
            # Column names + row COUNT alone accepted wholesale fabrication: a
            # session could delete the code-derived rows and emit the same number
            # of invented rows with a real disposition. Every seeded row's
            # identity cells must be PRESENT in the delivered table. MULTISETS:
            # two seeded rows may share an identity (a repeated number/caption in
            # one document), and a set collapsed them so deleting one copy was
            # invisible (F065).
            want_ids = Counter(tuple(_seed_document_identity(c) for c in row)
                               for row in seed_ids)
            have_ids = Counter()
            for block in matching:
                for row in block["rows"]:
                    have_ids[tuple(_seed_document_identity(row.get(c, ""))
                                   for c in cols)] += 1
            missing = sorted((want_ids - have_ids).elements())
            if missing:
                shown = "; ".join(" | ".join(row) for row in missing[:3])
                hints = _identity_hints(missing, cols, want_ids, have_ids, blocks)
                problems.append(
                    f"is missing {len(missing)} of the {sum(want_ids.values())} code-seeded "
                    f"row identity(ies){named} (columns: {', '.join(cols)}): the seeded rows "
                    f"were DELETED, EDITED or REPLACED, not disposed -- re-emit every seeded "
                    f"row with its own verdict in the `disposition` cell and leave the seeded "
                    f"cells as they were (missing: {shown}"
                    + (f" (+{len(missing) - 3} more)" if len(missing) > 3 else "")
                    + ")" + "".join(f". {hint}" for hint in hints[:3]))
                continue
        if present >= want:
            continue
        if present == 0 and empty_keyed:
            # The header-only branch above already names this deletion.
            continue
        problems.append(
            f"carries only {present} of the {want} code-seeded row(s){named} "
            f"(columns: {', '.join(cols)}): every seeded row must be DISPOSED, not "
            f"deleted -- re-emit it with its verdict in the `disposition` cell")
    return problems


# ===== the submission-selection rule (moved here to keep p12 under the
# 10,000-line cap; every name is shared through the loader globals) =====
# ---- the submission policy: path prefix (2026-12-01, widened 2026-12-13) -----
# BREAKING, by operator request: in the `--source` package (and therefore in
# every corpus/pin/winner derived from it) a path is submitted when its OWN
# file name or ANY directory on its PACKAGE-RELATIVE path starts with `submi`
# (case-INSENSITIVE). So `submission/`, `submit/`, `Submitting/` and
# `Submit-code/` select their whole subtree, and `submit-main.docx` /
# `SUBMISSION-supp.pdf` select themselves. The prefix is evaluated on the
# package-relative path: the source directory's own name never counts. The
# TOP-LEVEL evidence/code/scratch areas, a previous `journal_submission/`
# tree, the pipeline's bookkeeping/auxiliaries and the author's
# `README*.md`/`.txt` are never submitted. The rule replaces the package
# README's glob declaration: a README can no longer widen or narrow the
# submitted set. The operator names the intended files/directories before the
# run; the pipeline never renames a source file.
SUBMISSION_FILE_PREFIX = "submi"


def _submission_prefix_name(name: str) -> bool:
    """Is this FILE NAME in the submitted family? (case-insensitive prefix)."""
    return str(name or "").lower().startswith(SUBMISSION_FILE_PREFIX)


def _submission_component_match(rel: str) -> bool:
    """Does ANY path component (directory or file name) start with `submi`?

    The 2026-12-13 rule: a DIRECTORY named `submission/`, `submit/`, `Submit/`,
    `Submitting/`, `Submit-code/` intends its whole subtree for the submission,
    and a file named `submission-paper-main.docx` / `Submit-code/appendix.pdf`
    is submitted on the same rule. `to-submit/` and `should-submit/` do not
    start with the prefix, so they are ordinary package content.
    """
    return any(str(part).lower().startswith(SUBMISSION_FILE_PREFIX)
               for part in Path(str(rel or "")).parts)


def _submission_not_content_area(rel: str) -> bool:
    """Is this path INSIDE a machine-owned AREA or a scratch `work/` DIRECTORY?

    The evidence/code/publication rule is about the TOP-LEVEL areas only: the
    assembly strips those whole (`raw-data/`, the feedback areas, `code/`, a
    previous `journal_submission/` tree), so a selected file inside one could
    never actually ship. A nested `supp/code/...` or `submission/raw-data/...`
    is ordinary package content and is governed by the component rule instead.

    `work/` is SCRATCH at ANY depth, not a top-level area: `copy_into` (and
    `CORPUS_EXCLUDE_TOP`) remove a directory named `work` at every level from
    every version corpus and from the submission, so a selected
    `submission/work/...` could never ship either. Treating it as content here
    put it in the declared set while the assembly silently dropped it. A
    DISABLED evidence area (`raw-data.disabled/`, `.off`) is inert and is
    skipped whole by `copy_into`, so nothing under it is content either.
    """
    dirs = Path(str(rel or "")).parts[:-1]
    if not dirs:
        return False
    top = dirs[0]
    return (top in EVIDENCE_DIRNAMES or is_disabled_evidence_name(top)
            or top == CODE_DIR or top == JOURNAL_SUBMISSION_DIR
            or any(part == "work" for part in dirs))


def submission_rel_selected(rel: str) -> bool:
    """THE submission rule: any `submi*` path component, outside the machinery.

    Machinery never ships whatever it is called: the pipeline's bookkeeping and
    auxiliary files, Word owner files, and the author's own `README*.md`/`.txt`
    documentation. A top-level evidence/code/publication area is never submitted
    either (the assembly removes it wholesale), and neither is a `work/`
    directory at any depth (stage scratch, removed by `copy_into`).
    """
    parts = Path(str(rel or "")).parts
    if not parts:
        return False
    if not _submission_component_match(rel):
        return False
    if _submission_not_content_area(rel):
        return False
    name = parts[-1]
    return not (is_bookkeeping_name(name) or _is_aux_doc(name)
                or is_non_shippable_name(name)
                or is_non_submitted_readme_name(name))


def prefix_submission_set(root: Path) -> dict:
    """The submitted set: every path with a `submi*` component (any case).

    A DIRECTORY component selects its whole subtree (`submission/`,
    `submit/`, `Submit-code/`), and a FILE name selects itself
    (`submission-paper-main.docx`). Returns {"declared": bool,
    "patterns": ["submi*"], "files": [...], "carried_not_submitted": [...],
    "ignored_reason": str|None, "readme": None, "policy": "filename-prefix",
    "prefix": "submi"}. `policy` keeps its historical value.

    `declared` is True for a readable package even when `files` is empty: the
    ABSENCE of a `submi*` path means the submission is EMPTY, never that every
    carried file becomes submitted. Callers that must refuse an empty
    submission do so explicitly (`publish_journal_submission`).
    """
    root = Path(root)
    out = {"declared": True, "patterns": [f"{SUBMISSION_FILE_PREFIX}*"], "files": [],
           "carried_not_submitted": [], "ignored_reason": None, "readme": None,
           "policy": "filename-prefix", "prefix": SUBMISSION_FILE_PREFIX}
    if not root.is_dir():
        out["declared"] = False
        return out
    carried, submitted, prefix_present = [], [], False
    refused_symlinks = []
    walk_gaps, walk_symlinks = [], []
    try:
        # A gap-aware walk: `Path.rglob` silently swallows a PermissionError
        # while listing a directory, so a `submi*` file under it vanished from
        # BOTH the submitted set and `carried_not_submitted` and the
        # "no `submi*` path" diagnostic was false (F001).
        entries = sorted(_iter_tree_files(root, gaps=walk_gaps, symlinks=walk_symlinks))
    except OSError as exc:
        out["declared"] = False
        out["ignored_reason"] = f"the package could not be walked ({exc})"
        return out
    for link_rel in walk_symlinks:
        # Record the entry even though it cannot be submitted: skipping it
        # before `carried` made the package claim "no `submi*` path" while a
        # `submission-*.docx` link sat there.
        carried.append(link_rel)
        if _submission_component_match(link_rel):
            prefix_present = True
            refused_symlinks.append(link_rel)
    declared_excluded = []
    for q in entries:
        rel = q.relative_to(root).as_posix()
        carried.append(rel)
        if _submission_component_match(rel):
            prefix_present = True
        try:
            _decl = declared_document_role(rel)
        except NameError:
            _decl = ()
        _decl_sub = _decl[1] if _decl else None
        if _decl_sub is False:
            declared_excluded.append(rel)
            continue                       # explicitly not submitted (F36)
        if not submission_rel_selected(rel):
            if _decl_sub is not True:
                continue                   # a declared submitted file joins the set
        submitted.append(rel)
    if declared_excluded:
        out["declared_excluded"] = declared_excluded
    out["files"] = submitted
    out["prefix_present"] = prefix_present
    if walk_gaps:
        # A partial walk must be VISIBLE, never a silent clean result.
        out["coverage_gaps"] = list(walk_gaps)
    if refused_symlinks:
        out["refused_symlinks"] = refused_symlinks
    _submitted = set(submitted)
    out["carried_not_submitted"] = [rel for rel in carried if rel not in _submitted]
    if not submitted:
        if walk_gaps:
            out["ignored_reason"] = (
                f"the package walk was INCOMPLETE (unreadable director"
                f"{'y' if len(walk_gaps) == 1 else 'ies'}: "
                f"{', '.join(str(g) for g in walk_gaps[:4])}); the submission cannot be "
                f"declared empty from a partial scan")
        elif refused_symlinks and not [r for r in carried
                                        if _submission_component_match(r)
                                        and r not in refused_symlinks]:
            out["ignored_reason"] = (
                f"the only path(s) starting with {SUBMISSION_FILE_PREFIX!r} are "
                f"symlinks, which are refused as submission content; the submission is "
                f"EMPTY ({len(carried)} carried file(s) are all non-submitted)")
        elif prefix_present:
            out["ignored_reason"] = (
                f"the only path(s) starting with {SUBMISSION_FILE_PREFIX!r} are in a "
                f"non-submission area or are bookkeeping/auxiliary; the submission is "
                f"EMPTY ({len(carried)} carried file(s) are all non-submitted)")
        else:
            out["ignored_reason"] = (
                f"no file or directory name starts with {SUBMISSION_FILE_PREFIX!r}; the "
                f"submission is "
                f"EMPTY ({len(carried)} carried file(s) are all non-submitted)")
    return out


def declared_submission_set(root: Path) -> dict:
    """The set the scans see: the prefix set once the package uses it.

    The submission ASSEMBLY always uses `prefix_submission_set` (it must refuse
    an empty submission). This scan-facing reader activates the prefix rule as
    soon as the package carries a VALID `submi*` submission file; a package
    with none is a pre-migration corpus, so the scans keep the documented legacy
    fallback (the old README declaration, else every carried file). That keeps a
    legacy root readable while the submission itself can never silently include
    a non-`submi*` file.
    """
    prefix = prefix_submission_set(root)
    if prefix.get("files"):
        return prefix
    legacy = legacy_declared_submission_set(root)
    # A prefix-named file that is ONLY in an evidence/bookkeeping area does not
    # blind the scans: the submission is empty, and readiness reports that
    # separately (`SUB-0`). The assembly still refuses it.
    # Any explicitly declared submission:false file is excluded from the
    # legacy fallback too (F36); a declared submission:true file stays.
    def _decl_sub_flag(rel):
        try:
            d = declared_document_role(rel)
        except NameError:
            return None
        return d[1] if d else None
    if legacy.get("files"):
        legacy["files"] = [f for f in legacy.get("files") or []
                           if _decl_sub_flag(f) is not False]
    legacy["prefix_present"] = bool(prefix.get("prefix_present"))
    legacy["prefix"] = SUBMISSION_FILE_PREFIX
    legacy["policy"] = legacy.get("policy") or "legacy-readme-fallback"
    if prefix.get("coverage_gaps"):
        # An incomplete prefix walk must not be hidden by the legacy fallback:
        # the scans and the publication gate read this field (F001).
        legacy["coverage_gaps"] = list(prefix["coverage_gaps"])
    return legacy


def declared_submission_filter(root: Path):
    """(declared record, `is_submitted(rel) -> bool`) for the scans.

    When no declaration is honoured, every carried file counts as submitted
    (the pipeline's own model, unchanged). When one is, ONLY the declared files
    do -- and the scans skip the other carried files as documents, exactly like
    the author's READMEs and the `code/` area.
    """
    decl = declared_submission_set(Path(root))

    def _declared_sub(rel):
        try:
            d = declared_document_role(rel)
        except NameError:
            return None
        return d[1] if d else None

    if not decl.get("declared"):
        return decl, (lambda rel: _declared_sub(rel) is not False)
    allowed = {str(f) for f in decl.get("files") or []}
    return decl, (lambda rel: _declared_sub(rel) is not False
                  and str(rel) in allowed)


def print_journal_pkg2_remaining(rows) -> None:
    """Print the publication-side PKG-2 leftovers, separating coverage gaps."""
    gaps = [r for r in rows or [] if r.get("coverage_gap")]
    dangling = [r for r in rows or [] if not r.get("coverage_gap")]
    if dangling:
        print(f"[journal] {len(dangling)} reference(s) in the to-be-submitted files point into "
              f"an area this submission does NOT carry and could NOT be removed mechanically "
              f"(PKG-2) -- the journal cannot resolve them; the author must point at shipped "
              f"content (the analysis code and the evidence areas never ship):")
        for r in dangling[:6]:
            print(f"  - {r.get('file') or '?'} line {r.get('line') or 0}: "
                  f"`{r.get('reference') or ''}`")
        if len(dangling) > 6:
            print(f"  - … and {len(dangling) - 6} more (see reports/journal_submission_blocked.json)")
    if gaps:
        print(f"[journal] {len(gaps)} PKG-2 coverage gap(s): submitted file(s) could "
              f"not be scanned for non-submitted references -- their pointers remain "
              f"unchecked; make the file inspectable and re-run:")
        for r in gaps[:6]:
            print(f"  - {r.get('file') or '?'} line {r.get('line') or 0}: "
                  f"{str(r.get('detail') or 'the file could not be scanned')[:180]}")


def _integration_donor_tokens(cell) -> set:
    """Individual donor ids named in one `donor` cell.

    A ledger row may list several donors in one cell (`a1, a2, a2r, wstruct1`) and
    may annotate one (`a2r (rejected claim)`). Storing the raw cell string and
    testing exact set membership reported every multi-donor id as absent. Strip
    parenthetical annotations and split on commas/semicolons/slashes/whitespace;
    whole-token comparison keeps `wstruct1` distinct from `wstruct10`.
    """
    text = re.sub(r"\([^)]*\)", " ", str(cell or ""))
    return {tok for tok in re.split(r"[,;/\s]+", text) if tok}


def _fact_split_sibling_keys(base, cand_units, paired_cand_ids,
                             paired_cand=None) -> set:
    """Value keys stated by unmatched candidate sentences split from `base`.

    A rewrite may split one base sentence into two candidate sentences in the
    same paragraph (a semicolon becomes a sentence break, or vice versa). The
    one-to-one matcher pairs the base sentence with one fragment and leaves the
    other fragment unmatched, so a value that moved to the sibling looked lost
    even though a surviving sentence still states it. The sibling shares the
    PAIRED CANDIDATE's paragraph, not the base's absolute line number: an
    earlier edit that adds/removes paragraph lines shifts the paragraph index
    (F07). Only an unmatched candidate in that paragraph (renamed-document
    identity + line) whose content tokens are (almost) all drawn from this base
    sentence counts: a bare number stated in an unrelated sentence stays local,
    so the reference numbers still cannot exempt a real loss.
    """
    base_doc = _doc_rename_key(str(base.get("document") or ""))
    base_tokens = _content_tokens(base)
    keys = set()
    if not base_tokens:
        return keys
    if paired_cand is not None:
        want_doc = _doc_rename_key(str(paired_cand.get("document") or ""))
        want_line = int(paired_cand.get("line") or 0)
    else:
        want_doc, want_line = base_doc, int(base.get("line") or 0)
    for cand in cand_units or ():
        if id(cand) in paired_cand_ids:
            continue
        if _doc_rename_key(str(cand.get("document") or "")) != want_doc:
            continue
        if int(cand.get("line") or 0) != want_line:
            continue
        cand_tokens = _content_tokens(cand)
        if not cand_tokens:
            continue
        if len(cand_tokens & base_tokens) / len(cand_tokens) < 0.8:
            continue
        for values in _fact_pair_values(cand.get("text")):
            keys.update(key for key, _printed in values)
    return keys


def _fact_split_survivors(pairs, cand_units) -> dict:
    """{id(base): sibling keys} for the matched pairs of one fact-gate scan.

    Only a SPLIT sibling (an unmatched candidate fragment from the same base
    sentence) is included; a MERGE sibling's values are handled separately by
    `_fact_merge_survivors` so a correction in a merged sentence can still pair
    the replaced value with its replacement (R02).
    """
    paired = {id(c) for _b, c in pairs}
    return {id(b): _fact_split_sibling_keys(b, cand_units, paired, paired_cand=c)
            for b, c in pairs}


def _fact_merge_survivors(pairs, base_units) -> dict:
    """{id(base): merge sibling keys} for the matched pairs of one scan.

    A MERGE sibling is an unmatched base sentence whose content is carried by
    the paired candidate sentence (F06). Its own values are stated by the base
    and therefore cannot be new insertions in the paired candidate; they are
    exempted only from the `added` report, never from correction pairing.
    """
    paired_base = {id(b) for b, _c in pairs}
    out = {}
    for b, c in pairs:
        keys = set()
        cand_tokens = _content_tokens(c)
        cand_doc = _doc_rename_key(str(c.get("document") or ""))
        for other in base_units or ():
            if id(other) in paired_base:
                continue
            if _doc_rename_key(str(other.get("document") or "")) != cand_doc:
                continue
            other_tokens = _content_tokens(other)
            if not other_tokens or not cand_tokens:
                continue
            if len(other_tokens & cand_tokens) / len(other_tokens) < 0.8:
                continue
            for values in _fact_pair_values(other.get("text")):
                keys.update(key for key, _printed in values)
        out[id(b)] = keys
    return out

def _current_judge_view_keys(ctx: Ctx) -> set:
    """The state keys belonging to the CURRENT admitted (done) judge views.

    None when this root has no reconstructable judge-run records (unit
    fixtures and pre-judge publication): callers then keep the historical
    behaviour. When judge runs exist, historical view seeds, stale arms and
    arms that never entered the field must not leak into certification (F54).
    """
    state = getattr(ctx, "state", None)
    runs = state.get("runs") if isinstance(state, dict) else None
    if not isinstance(runs, dict):
        return None
    keys = set()
    found = False
    for rec in runs.values():
        if not isinstance(rec, dict):
            continue
        if rec.get("kind") not in ("judge", "post_repair_judge"):
            continue
        if rec.get("status") != "done":
            continue
        found = True
        r, tid, j = rec.get("round"), rec.get("target_id"), rec.get("judge_index")
        if r is None or tid is None or j is None:
            continue
        try:
            if rec.get("kind") == "post_repair_judge":
                _tok = str(rec.get("judge_target_token") or "")
                if not _tok:
                    _tok = judge_token_for(ctx, r, f"post_repair|{tid}")
                seed = f"{judge_salt_of(ctx)}|{_tok}|{int(j)}"
            else:
                seed = judge_view_seed_for(ctx, r, tid, j)
        except Exception:                                          # noqa: BLE001
            continue
        _lm = rec.get("label_map")
        if not isinstance(_lm, dict):
            _lm = {}
        pairs = [(str(tid), "target")] + [
            (str(vid), str(label))
            for label, vid in sorted(_lm.items())]
        for vid, suffix in pairs:
            vs = f"{seed}|{suffix}"
            keys.add("%d:%s:%s" % (
                int(r), vid, hashlib.sha256(str(vs).encode("utf-8")).hexdigest()[:12]))
    return keys if found else None


def _anonymity_gap_source(warning: str) -> str:
    """The source-relative file a judge-view warning names (R02).

    A blanked-content warning is formatted `<source> (judge view <view>):
    <note>` (F36), so the anonymous view name is not part of the source file
    key; the omission warnings keep the older `<source>: <note>` shape.
    """
    _w = str(warning)
    _src = _w.split(" (judge view ", 1)[0]
    if _src != _w:
        return _src.strip() or _w
    return _w.split(":", 1)[0].strip() or _w


def anonymity_gap_summary(gaps: dict) -> str:
    """One accurate certification note for the judge-view anonymity gaps.

    `view_transform_warnings` carries BOTH omission gaps (the file was removed
    from the judge view) and retained-metadata gaps (the file stayed in the
    view with un-sanitized metadata). The old fixed wording called every gap a
    file the view "carried", contradicting each omission record that says
    "omitted from the judge view" (F18). Count the two shapes separately and
    state which one actually happened.
    """
    omitted_files, retained_files, blanked_files = set(), set(), set()
    omitted = retained = blanked = 0
    for rows in (gaps or {}).values():
        for warning in _as_list_of_text(rows):
            _w = str(warning)
            # The same file appears in many view keys (one per round/arm/view);
            # report the number of view omissions separately from the number of
            # distinct files instead of calling 1 file "41 file(s)" (F11).
            _file = _anonymity_gap_source(_w)
            if "omitted from the judge view" in _w:
                omitted += 1
                omitted_files.add(_file)
            elif "blanked in the judge view" in _w:
                blanked += 1
                blanked_files.add(_file)
            else:
                retained += 1
                retained_files.add(_file)
    omitted_files = len(omitted_files)
    retained_files = len(retained_files)
    blanked_files = len(blanked_files)
    if omitted and retained:
        summary = (f"anonymity: judge view construction omitted {omitted_files} distinct "
                   f"file(s) ({omitted} view omission(s)) the sanitizer could not fully "
                   f"anonymize and kept {retained_files} distinct file(s) ({retained} "
                   f"retained-metadata gap(s)) whose metadata it could not fully anonymize")
    elif omitted:
        summary = (f"anonymity: judge view construction omitted {omitted_files} distinct "
                   f"file(s) ({omitted} view omission(s)) the sanitizer could not fully "
                   f"anonymize")
    elif blanked and not retained:
        summary = (f"anonymity: judge view construction blanked embedded content in "
                   f"{blanked_files} distinct file(s) ({blanked} content gap(s)); no "
                   f"retained metadata was left in the view")
    else:
        summary = (f"anonymity: judge view(s) carry {retained_files} distinct file(s) "
                   f"({retained} retained-metadata gap(s)) whose metadata "
                   f"the sanitizer could not fully anonymize")
    if (omitted or retained) and blanked:
        summary += (f"; {blanked_files} distinct file(s) had embedded content blanked "
                    f"({blanked} content gap(s))")
    return (summary + " (see `anonymity_gaps`); the panel is blinded by view "
            "construction, but this decision does not prove complete anonymity")

def marker_missing_verdict(allow_missing: bool, where: str, marker_file: str,
                           marker_present: bool = False) -> tuple:
    """(is_warning, message) for a missing/unreadable completion marker.

    Postcheck mode keeps the hard error; the pre-marker selfcheck reports it as
    a warning so a compliant sandbox can get a clean pre-flight verdict before
    the marker exists (F21). Only a genuinely ABSENT root marker is downgraded:
    a marker file that exists but is not a JSON object (or is malformed) stays
    an error (R03).
    """
    if allow_missing and not where and not marker_present:
        return True, (f"completion marker {marker_file} is not written yet (write it LAST, "
                      f"after this pre-flight passes); a non-empty output directory is NOT "
                      f"completion")
    return False, (f"completion marker {marker_file} missing (it is prompted as the very last "
                   f"step; a non-empty output directory is NOT completion)"
                   + (f" -- {where}" if where else
                      (f" -- write `{marker_file}` in the sandbox ROOT, next to PROMPT.md")))

def certification_guided_review_gap(ctx) -> str:
    """The guided-review gap text for this root's certification record.

    When both review sources are off, the cold-start review did not run and
    must not be named as the only discovery source (F03).
    """
    return (BOTH_REVIEWS_OFF_GAP if cold_start_review_of(ctx) == "off"
            else GUIDED_REVIEW_GAP)


def _final_clean_file_counts(final_clean: dict) -> tuple:
    """(judged files in the corpus digest, bookkeeping files, directory total).

    `final_clean["files"]` is the corpus_dir_manifest payload count (bookkeeping
    excluded); the published directory also carries pipeline bookkeeping files
    (directory README, config, guideline), so reporting the payload count as the
    directory's file count and calling the directory byte-identical to the pin
    was wrong (F20).
    """
    judged = int((final_clean or {}).get("files") or 0)
    total = judged
    _p = str((final_clean or {}).get("path") or "").strip()
    if _p:
        try:
            pp = Path(_p)
            if pp.is_dir():
                total = sum(1 for q in pp.rglob("*") if q.is_file())
        except OSError:
            total = judged
    return judged, max(0, total - judged), max(total, judged)


def _pdf_text_with_xfa_answers(path: Path) -> str:
    """PDF text with the live XFA datasets answers appended (PKG-16 forms)."""
    text = _pdf_text(path)
    fmt = _format_module()
    if fmt is not None and hasattr(fmt, "xfa_dataset_answers"):
        try:
            answers = fmt.xfa_dataset_answers(path, limit=None)
        except Exception:                                            # noqa: BLE001
            answers = []
        if answers:
            extra = "\n".join(f"{name}: {value}" for name, value in answers)
            text = (text + "\n" + extra) if text else extra
    return text


def handoff_todo_readiness_findings(hyg, final_clean, atc, handoff_recorded) -> list:
    """Readiness findings for a failed/stale delivered hand-off CSV (F40)."""
    out = []
    _htodo = (hyg or {}).get("handoff_todo_csv") or {}
    if _htodo.get("error"):
        out.append({
            "rule": "AUTH-3", "document": FINAL_CLEAN_TODO_CSV_NAME, "advisory": True,
            "detail": ("the delivered author TODO CSV could not be written/refreshed: "
                       f"{_htodo['error']}")})
    for _problem in _htodo.get("problems") or []:
        out.append({
            "rule": "AUTH-3", "document": FINAL_CLEAN_TODO_CSV_NAME, "advisory": True,
            "detail": ("the delivered author TODO CSV could not be refreshed: "
                       f"{_problem}")})
    if atc == "readme" and not handoff_recorded:
        _pkg_path = str((final_clean or {}).get("path") or "").strip()
        _pkg_has_atc = False
        if _pkg_path:
            try:
                _pkg_dir = Path(_pkg_path)
                if _pkg_dir.is_dir():
                    _pkg_has_atc = any(
                        p.is_file() and is_author_to_complete_readme_name(p.name)
                        for p in _pkg_dir.iterdir())
            except OSError:
                _pkg_has_atc = False
        _fc_oi = (final_clean or {}).get("open_items")
        _open_items = open_items_rows(_fc_oi, "items")
        if _pkg_has_atc or _open_items:
            out.append({
                "rule": "AUTH-3", "document": AUTHOR_TO_COMPLETE_README, "advisory": True,
                "detail": ("the publisher did not create or record the delivered author "
                           "checklist sibling although the package carries author work "
                           "(no handoff_readme in publication hygiene)")})
    return out


def _changed_repair_latex_families(dirp: Path, pre_dir: Path) -> set:
    """Identify edited TeX inputs and their masters in both package snapshots."""
    def snapshot(root):
        files, digests = [], {}
        for path in _iter_tree_files(root):
            if _is_aux_doc(path.name):
                continue
            rel = path.relative_to(root).as_posix()
            if excluded_corpus_component(rel, CORPUS_EXCLUDE_TOP) or is_evidence_rel(rel):
                continue
            files.append(rel)
            key = _repair_identity_rel(rel)
            digests.setdefault(key, []).append(sha256_file(path))
        return files, digests

    pre_files, before = snapshot(pre_dir)
    post_files, after = snapshot(dirp)
    changed = {key for key in before.keys() | after.keys()
               if sorted(before.get(key, ())) != sorted(after.get(key, ()))}
    if not changed:
        return changed
    return (_repair_tex_include_families(pre_dir, pre_files, changed, compile_inputs=True)
            | _repair_tex_include_families(dirp, post_files, changed, compile_inputs=True))


def _refresh_repair_pdf(dirp: Path, source: Path, pdf: Path) -> str:
    """Render into scratch and replace the owned PDF only on success."""
    try:
        with tempfile.TemporaryDirectory(prefix="paper_repair_pdf_") as scratch:
            rendered = Path(scratch) / source.with_suffix(".pdf").name
            if source.suffix.lower() == ".docx":
                result = convert_docx_to_pdf_persistent(source, rendered.parent)
            else:
                result = compile_latex_pdf(dirp, source.relative_to(dirp).as_posix(), rendered,
                                           link_evidence=True, compact=True)
            if not result.get("ok"):
                return str(result.get("error") or "the renderer produced no usable PDF")
            _safe_restore_copy(rendered, pdf, dirp)
    except (OSError, RuntimeError, ValueError) as exc:
        return str(exc)
    return ""


def reconcile_derived_outputs_after_token(dirp: Path, pre_dir: Path,
                                             warns: list, *,
                                             remove_stale: bool = True,
                                             rename_retained: bool = True,
                                             rebuild_pdfs: bool = False) -> dict:
    """Drop stale compiled outputs and align retained derived names with the token.

    A bounded repair that edits an editable source (`.tex`/`.bib`) but leaves a
    compiled `.pdf`/`.bbl` at its pre-repair bytes ships a derived output that
    contradicts the edited source; the token pass only renames editable
    documents, so an old-token `.bbl`/`.pdf` also survives beside the new
    documents. This compares the candidate derived file with its pre-repair
    twin: an unchanged derived file whose editable source changed is STALE and
    is removed or, for a LaTeX/DOCX PDF when requested, rebuilt from the current package.
    Any retained token-bearing derived output is renamed to its editable source's token.

    The two phases are separable because stale removal must run BEFORE the
    content token is computed, while retained derived outputs can only be
    renamed to the new token AFTER the editable documents receive it (R01).
    """
    dirp, pre_dir = Path(dirp), Path(pre_dir)
    out = {"removed": [], "renamed": {}, "rebuilt": [], "errors": []}
    if not dirp.is_dir() or dirp.is_symlink() or not pre_dir.is_dir() or pre_dir.is_symlink():
        return out
    _derived_twins = {".pdf": (".doc", ".docx", ".tex", ".ltx", ".rtf", ".md", ".txt"),
                      ".bbl": (".bib",)}

    def _stem_key(name: str) -> str:
        return DOC_TOKEN_RE.sub("", Path(name).stem).lower()

    def _token_of(name: str):
        m = DOC_TOKEN_RE.search(Path(name).stem)
        return m.group(0)[1:] if m else None

    def _index(root):
        index = {}
        for path in sorted(_iter_tree_files(root)):
            rel = path.relative_to(root)
            if is_evidence_rel(rel.as_posix()) or any(part in ("work", "code", "figures")
                                                     for part in rel.parts[:-1]):
                continue
            if not _is_aux_doc(path.name):
                index.setdefault((rel.parent, _stem_key(path.name)), []).append(path)
        return index

    def _matching_stem(paths, path):
        return [q for q in paths if q.stem == path.stem] or paths

    current = _index(dirp)
    previous = _index(pre_dir) if remove_stale else {}
    def _pdf_owners(root):
        latex_jobs, docx_jobs = _pdf_render_jobs([(root, "", CORPUS_EXCLUDE_TOP)], root)
        owners = {pdf: src / rel for src, rel, pdf in latex_jobs}
        owners.update({pdf: f["path"] for f, pdf in docx_jobs})
        return owners

    pdf_owners = _pdf_owners(dirp)
    prior_pdf_owners = _pdf_owners(pre_dir) if remove_stale else {}

    def _planned_owner(pdf, owners):
        if pdf in owners:
            return owners[pdf], pdf
        matches = []
        for target, src in owners.items():
            if target.parent != pdf.parent:
                continue
            extra = target.stem[len(src.stem):]
            if extra and not pdf.stem.endswith(extra):
                continue
            stem = pdf.stem[:-len(extra)] if extra else pdf.stem
            if _stem_key(stem + src.suffix) == _stem_key(src.name):
                matches.append((src, target))
        return matches[0] if len(matches) == 1 else (None, None)

    renamed = {}
    changed_tex = None
    for p, family in sorted((path, key) for key, paths in current.items() for path in paths
                            if path.suffix.lower() in _derived_twins):
        suffix = p.suffix.lower()
        rel = p.relative_to(dirp).as_posix()
        source, planned_target = _planned_owner(p, pdf_owners) if suffix == ".pdf" else (None, None)
        prior_family = previous.get(family, ())
        pre_derived = next(iter(_matching_stem(
            [q for q in prior_family if q.suffix.lower() == suffix], p)), None)
        prior_owner, _ = (_planned_owner(pre_derived, prior_pdf_owners)
                          if suffix == ".pdf" and pre_derived is not None else (None, None))
        candidates = _matching_stem(
            [q for q in current[family] if q.suffix.lower() in _derived_twins[suffix]], p)
        # A previously planned PDF loses its owner when the current renderer
        # has no job for it, even if a same-stem TeX fragment remains.
        if source is None and candidates and prior_owner is None:
            source = candidates[0]
        if (planned_target is None and prior_owner is None
                and len(candidates) > 1 and suffix == ".pdf"):
            # As in the normal renderer, a LaTeX root owns the shared name.
            for candidate in candidates:
                if (candidate.suffix.lower() in (".tex", ".ltx")
                        and tex_visible_has_documentclass(read_text_bounded(candidate) or "")):
                    source = candidate
                    break
        src_rel = source.relative_to(dirp).as_posix() if source is not None else ""
        if remove_stale:
            if source is None and prior_owner is None:
                continue
            source_suffix = source.suffix.lower() if source is not None else ""
            src_pre = (next(iter(_matching_stem(
                [q for q in previous.get((source.relative_to(dirp).parent, _stem_key(source.name)), ())
                 if q.suffix.lower() == source_suffix], source)), None)
                if source is not None else None)
            try:
                owner_changed = (prior_owner is not None and
                                 _repair_identity_rel(prior_owner.relative_to(pre_dir).as_posix())
                                 != _repair_identity_rel(src_rel))
                src_changed = (owner_changed or src_pre is None
                               or sha256_file(source) != sha256_file(src_pre))
                if not src_changed and suffix == ".pdf" and source_suffix in (".tex", ".ltx"):
                    if changed_tex is None:
                        changed_tex = _changed_repair_latex_families(dirp, pre_dir)
                    src_changed = _repair_identity_rel(src_rel) in changed_tex
                stale = (src_changed and pre_derived is not None and pre_derived != p
                         and sha256_file(p) == sha256_file(pre_derived))
            except OSError as exc:
                out["errors"].append(f"could not check render inputs for {rel}: {exc}")
                continue
            if stale:
                if rebuild_pdfs and suffix == ".pdf" and source_suffix in (".tex", ".ltx", ".docx"):
                    problem = _refresh_repair_pdf(dirp, source, p)
                    if problem:
                        out["errors"].append(f"could not rebuild stale PDF {rel} from "
                                             f"{src_rel}: {problem}")
                        continue
                    out["rebuilt"].append(rel)
                    warns.append(f"rebuilt stale derived PDF {rel} from {src_rel}")
                    continue
                try:
                    p.unlink()
                except OSError as exc:
                    out["errors"].append(f"STALE DERIVED OUTPUT could not be removed: {rel} "
                                         f"({type(exc).__name__}: {exc}); its source changed")
                    continue
                out["removed"].append(rel)
                reason = (f"its editable source {src_rel} was edited or reassigned" if source is not None
                          else f"its former source {prior_owner.relative_to(pre_dir).as_posix()} no longer owns the render")
                warns.append(
                    f"STALE DERIVED OUTPUT removed: {rel} (candidate) was byte-identical to "
                    f"the pre-repair derived file while {reason}; "
                    f"recompile it manually if the package needs it")
                continue
        if not rename_retained or source is None:
            continue
        src_tok = _token_of(source.name)
        p_tok = _token_of(p.name)
        if src_tok and (p_tok != src_tok or (planned_target is not None and p != planned_target)):
            new_name = (planned_target.name if planned_target is not None
                        else _tokenized_doc_name(p.name, src_tok))
            new_p = p.parent / new_name
            if new_p == p:
                continue
            if new_p.exists() or new_p.is_symlink():
                warns.append(f"STALE DERIVED OUTPUT kept under old token: {rel} "
                             f"(target {new_name} already exists)")
                continue
            try:
                p.rename(new_p)
            except OSError as exc:
                warns.append(f"STALE DERIVED OUTPUT could not be re-tokenized: {rel} "
                             f"({type(exc).__name__}: {exc})")
                continue
            new_rel = new_p.relative_to(dirp).as_posix()
            renamed[rel] = new_rel
            out["renamed"][rel] = new_rel
    if renamed:
        with contextlib.suppress(OSError, RuntimeError):
            _rewrite_token_refs(dirp, renamed)
    return out


def _refresh_repair_package_for_validation(ctx, rec, sb, pkg_dir, inp, warns, errs) -> None:
    """Refresh carried renders after mechanical edits and before acceptance checks."""
    derived = reconcile_derived_outputs_after_token(
        pkg_dir, sb / "revised_prerepair", warns,
        rename_retained=False, rebuild_pdfs=True)
    if derived["removed"] and isinstance(rec.get("backfill"), dict):
        rec["backfill"]["stale_derived_removed"] = list(derived["removed"])
    if derived["removed"] or derived["rebuilt"] or derived["errors"]:
        rec["derived_outputs_reconciled"] = derived
    errs.extend(derived["errors"])
    if not (derived["removed"] or derived["rebuilt"]):
        return
    # A second source edit after rendering would invalidate the new PDFs.
    # Preserve the removal ledger and refresh only the read-only reference scan.
    areas = submission_not_carried_areas(ctx)
    extra_roots = [inp] if inp.is_dir() and any((inp / area).is_dir() for area in areas) else []
    try:
        scan = non_submitted_reference_rows(pkg_dir, areas, extra_roots=extra_roots,
                                            shipped_surface=False)
        remaining = [row for row in scan if (row.get("rule") or "PKG-2") == "PKG-2"]
        latest = {"label": rec["id"], "areas": areas, "files": [],
                  "remaining": remaining, "ok": not remaining,
                  "advisory": [row for row in scan if row.get("rule") not in (None, "PKG-2")]}
        rec["reference_strip"] = merge_reference_strips(rec.get("reference_strip"), latest)
        if remaining:
            warns.append(f"PKG-2: {len(remaining)} remaining reference row(s) after PDF refresh")
        write_json_atomic(sb / f"PKG2_{rec['id']}.json", rec["reference_strip"])
    except Exception as exc:  # noqa: BLE001
        error = f"PKG-2: reference scan after PDF refresh failed ({type(exc).__name__}: {exc})"
        rec.setdefault("reference_strip", {}).update(ok=False, error=error)
        errs.append(error)


def move_failed_sandbox(ctx: Ctx, rec: dict) -> Path:
    """Rename a failed attempt's WHOLE sandbox to `runs/<run>_try<N>_failed/`.

    Called before a retry (and when a run fails for good): the retry then builds a
    fresh `runs/<run>/`, and the failed attempt keeps everything it produced --
    the deliverables exactly as the postcheck judged them, the seeded tables, the
    corpus copies, the transcript and a self-describing `record.json`. A rename is
    O(1) on one filesystem and costs no second copy. A cross-device or busy
    target falls back to a copy; if that also fails an OSError is raised (the
    caller refuses the retry rather than building over an attempt it could not
    archive). The attempt's diagnostics live in state.json -> attempts_log
    either way.
    """
    n = attempt_number(rec)
    sb = ctx.sandbox_of(rec)
    # `sandbox_of()` returns a RESOLVED path while `ctx.root` keeps the raw
    # `--root` spelling: a root reached through a symlink made every
    # `relative_to(ctx.root)` below raise ValueError (not an OSError, so the
    # callers' handlers missed it) before the attempt could be archived.
    root = ctx.root.resolve()
    inside = sandbox_attempts(rec) or [n]
    dest = failed_sandbox_dir(ctx, rec)
    # `attempts_log` is schema-accepted as any JSON value (F04): normalize the
    # container before `reversed`/`.append`, and skip a malformed member so a
    # failed sandbox is still archived instead of aborting the retry (F05).
    history = rec.get("attempts_log")
    if not isinstance(history, list):
        history = []
        rec["attempts_log"] = history
    entry = next((e for e in reversed(history)
                  if isinstance(e, dict) and e.get("attempt") == n), None)
    # The attempt may ALREADY have a full archive from an earlier move (a
    # stale/revalidation reset of a completed attempt, or a retry whose
    # rebuild failed and left an empty sandbox directory behind). A second
    # call must not overwrite the attempts_log pointer from the full try1
    # archive (F04), and a NON-empty later sandbox generation must get its own
    # attempt/event identity and log entry instead of rewriting the previous
    # attempt's record (F02).
    existing_archive = None
    if entry is not None:
        for _key in ("archive", "sandbox_moved_to"):
            _rel = entry.get(_key)
            if not _rel:
                continue
            _cand = Path(str(_rel))
            if not _cand.is_absolute():
                _cand = root / _cand
            try:
                _cand = _cand.resolve()
                _cand.relative_to(root)
            except (OSError, ValueError):
                continue
            if _cand.is_dir() and _cand != sb.resolve():
                existing_archive = _cand
                break
    if not sb.is_dir():
        # A missing sandbox is not something to archive: do not create an empty
        # record-only destination. If this attempt already has an archive, it
        # remains the authoritative one.
        return existing_archive if existing_archive is not None else dest
    if existing_archive is not None and not any(sb.iterdir()):
        # An empty directory left by a failed rebuild carries no evidence; keep
        # the existing full archive and its pointers untouched.
        return existing_archive
    if dest.exists():
        dest = unique_path(dest)
    new_attempt = None
    archive_entry = entry
    if existing_archive is not None:
        # This sandbox is a later generation of an attempt that already has
        # its archive. Give the new archive a distinct identity so both log
        # entries keep their own archive pointers (F02).
        _used = []
        for _e in history:
            if not isinstance(_e, dict):
                continue
            try:
                _used.append(int(_e.get("attempt") or 0))
            except (TypeError, ValueError, OverflowError):
                continue
        new_attempt = max([next_attempt_number(rec)] + ([max(_used) + 1] if _used else []))
        archive_entry = None
        _base = dict(entry or {})
        for _k in ("archive", "sandbox_moved_to", "archived", "agent_log",
                   "moved_to", "moved_at", "attempts_in_sandbox",
                   "inputs_generation", "ok", "status", "errors", "warnings",
                   "n_errors", "n_warnings", "last_error", "summary",
                   "artifact_quality", "checked_at",
                   # Per-attempt timing/session/turn-cap fields (F13): the later
                   # generation must not inherit the earlier attempt's values.
                   "started", "finished", "duration", "last_attempt_started",
                   "last_duration", "agent_session_id", "max_turns",
                   "turn_cap_hit", "turn_cap_enforced"):
            _base.pop(_k, None)
        record = _base
        record["attempt"] = new_attempt
        record.setdefault("ok", False)
        record.setdefault("errors", [])
        record.setdefault("warnings", [])
        inside = [new_attempt]
    else:
        record = dict(entry or {"attempt": n, "ok": False, "errors": [], "warnings": []})
    record.update({"attempt": record.get("attempt", n),
                   "run_id": rec.get("id"), "kind": rec.get("kind"), "round": rec.get("round"),
                   "sandbox": str(sb.relative_to(root)) if sb.is_dir() else None,
                   "attempts_in_sandbox": inside,
                   "inputs_generation": _inputs_generation(rec),
                   "moved_at": utcnow(),
                   "moved_to": str(dest.resolve().relative_to(root))})
    try:
        sb.rename(dest)
    except OSError as exc:
        # Copy the TREE, not the files its links point at: the default
        # symlinks=False materialized every link (legitimate evidence areas
        # and agent-planted links alike) as its target (F065). Remove a
        # PARTIAL destination on failure: a tree with no record.json was
        # later scored as an unknown archive (F115).
        #
        # A rename that fails (a mount point inside the tree, a filesystem
        # boundary) is NOT a licence to DELETE the attempt: nothing inside a
        # sandbox is ever removed. The tree is copied so the archive exists,
        # the original is left INTACT, and the caller refuses the retry
        # rather than building over an attempt it could not archive.
        try:
            shutil.copytree(sb, dest, symlinks=True)
        except OSError:
            rmtree_force(dest, ignore_errors=True)
            raise
        write_json_atomic(dest / "record.json", record)
        raise OSError(
            f"could not rename the sandbox to {dest} ({exc}); the attempt was COPIED "
            f"there and the original {sb} was left intact -- nothing inside a "
            f"sandbox is deleted") from exc
    write_json_atomic(dest / "record.json", record)
    # The orchestrator-owned M30 pin and lookup snapshot are keyed by the
    # MUTABLE sandbox name; copy them beside the archive under its new name so
    # later M30/lookup checks on the archive resolve the same evidence (F17).
    def _copy_sidecar(src: Path, dst: Path):
        try:
            if not src.is_file() or src.is_symlink() or dst.exists():
                return
            data = src.read_bytes()
            tmp = tmp_path_for(dst)
            _atomic_write_bytes(tmp, dst, lambda f: f.write(data), fsync=False,
                                binary=True)
        except OSError:
            pass
    _copy_sidecar(m30_seed_pin_path(sb), m30_seed_pin_path(dest))
    _seed_dir = Path(ctx.root) / "reports" / "seed_evidence"
    _copy_sidecar(_seed_dir / f"{sb.name}.json", _seed_dir / f"{dest.name}.json")
    # The sandbox was renamed: every recorded path that pointed INSIDE the old
    # sandbox (write_quality session logs, report paths, ...) now points at a
    # path that no longer exists. Remap those nested values to the archive so
    # the operator/state readers resolve the kept transcript and artifacts.
    _old_abs = {str(sb.resolve())}
    _old_rel = {str(sb.resolve().relative_to(root))}
    _declared_rel = str(rec.get("sandbox") or "").replace("\\", "/").strip("/")
    if _declared_rel:
        _old_rel.add(_declared_rel)
        _old_abs.add(str(Path(ctx.root) / _declared_rel))
    _new_abs = str(dest.resolve())
    _new_rel = str(dest.resolve().relative_to(root))

    def _remap_sandbox_path(value: str) -> str:
        for pref in _old_abs:
            if pref and value.startswith(pref + "/"):
                return _new_abs + value[len(pref):]
        for pref in _old_rel:
            if pref and value.startswith(pref + "/"):
                return _new_rel + value[len(pref):]
        return value

    def _remap_tree(obj):
        if isinstance(obj, str):
            return _remap_sandbox_path(obj)
        if isinstance(obj, list):
            for _i, _v in enumerate(obj):
                obj[_i] = _remap_tree(_v)
            return obj
        if isinstance(obj, dict):
            for _k in list(obj.keys()):
                obj[_k] = _remap_tree(obj[_k])
            return obj
        return obj

    for _key, _value in list(rec.items()):
        if _key in ("sandbox", "id"):
            continue
        rec[_key] = _remap_tree(_value)
    # The archived sandbox carries its own JSON receipts (write_quality/*.json,
    # RESULT.json, ...) written BEFORE the rename with absolute paths to the old
    # live sandbox. Rewrite those path-bearing receipts too so every pointer in
    # the archive resolves (F26).
    try:
        for _jp in sorted(dest.rglob("*.json")):
            if _jp.is_symlink() or not _jp.is_file():
                continue
            try:
                _jtxt = read_text_bounded(_jp)
                if not _jtxt:
                    continue
                _jdata = json.loads(_jtxt)
            except (OSError, ValueError):
                continue
            _jrem = _remap_tree(_jdata)
            if _jrem == _jdata:
                continue
            try:
                _mode = stat.S_IMODE(_jp.stat().st_mode)
                if not (_mode & 0o200):
                    os.chmod(_jp, _mode | 0o200)
                write_json_atomic(_jp, _jrem)
                if not (_mode & 0o200):
                    os.chmod(_jp, _mode)
            except OSError:
                continue
    except OSError:
        pass
    if new_attempt is not None:
        rec["attempts_done"] = max(_state_counter(rec, "attempts_done"), new_attempt)
    if archive_entry is not None:
        entry = archive_entry
        entry["archived"] = True
        entry["archive"] = str(dest.resolve().relative_to(root))
        entry["sandbox_moved_to"] = str(dest.resolve().relative_to(root))
        log = dest / "_agent.log"
        if log.is_file():
            entry["agent_log"] = str(log.resolve().relative_to(root))
    else:
        # Append the new archive entry (never overwrite the prior attempt's
        # pointer). Mutate the appended entry in place so state.json names the
        # archive that was actually written.
        new_entry = record
        new_entry["archived"] = True
        new_entry["archive"] = str(dest.resolve().relative_to(root))
        new_entry["sandbox_moved_to"] = str(dest.resolve().relative_to(root))
        log = dest / "_agent.log"
        if log.is_file():
            new_entry["agent_log"] = str(log.resolve().relative_to(root))
        rec.setdefault("attempts_log", []).append(new_entry)
    ctx.log("failed-sandbox-moved", rec.get("id"),
            f"attempt {new_attempt if new_attempt is not None else n}: "
            f"{dest.resolve().relative_to(root)}")
    print(f"  [keep] {rec['id']}: failed try {dest.name.rsplit('_try', 1)[-1].split('_')[0]}'s "
          f"sandbox (attempt(s) {', '.join(str(a) for a in inside)}) is kept at "
          f"{dest.resolve().relative_to(root)}/ -- deliverables, transcript and record.json")
    return dest


def _ledger_structured_row_ids(ledger) -> set:
    """Ids of the structured dict rows in a ledger, at any documented depth."""
    out = set()

    def visit(node, depth: int, keyed_id: str = ""):
        if depth > LEDGER_SCAN_DEPTH:
            return
        if isinstance(node, dict):
            rid = ledger_row_id(node) or keyed_id
            if rid:
                out.add(rid)
            for key, value in node.items():
                if isinstance(value, (dict, list, tuple)):
                    visit(value, depth + 1,
                          key.strip() if isinstance(key, str) else "")
        elif isinstance(node, (list, tuple)):
            for item in node:
                if isinstance(item, (dict, list, tuple)):
                    visit(item, depth + 1, keyed_id)

    visit(ledger, 0)
    return out

def _raw_data_has_single_letter_token(rel: str) -> bool:
    """True when a raw-data basename ends in the legacy `[-_][a-z]` suffix.

    Raw-data names are identity, not revision tokens: `cohort_a.tsv` and
    `cohort_b.tsv` are distinct inputs, so the token-stripped fallback must not
    pair them as a rename.
    """
    parts = norm_raw_data_name(rel).split("/")
    stem, dot, _ext = parts[-1].rpartition(".")
    return bool(dot and re.search(r"[-_][a-z]$", stem))

def _repair_blank_continues_table(lines: list, i: int) -> bool:
    """Does a blank line at `lines[i]` sit between rows of the CURRENT table?"""
    nxt = i + 1
    while nxt < len(lines) and not lines[nxt].strip():
        nxt += 1
    if nxt >= len(lines) or not lines[nxt].strip().startswith("|"):
        return False
    after = nxt + 1
    while after < len(lines) and not lines[after].strip():
        after += 1
    after_row = lines[after].strip() if after < len(lines) else ""
    return not _is_separator_row(_table_line_cells(after_row))

def _failed_trial_archive_dirs(ctx: Ctx, rid: str) -> list:
    """Failed-trial archives of `rid`, newest failure first.

    Matches collision-suffixed names (`..._try1_failed-2`, produced by
    unique_path when the destination exists) just like best_failed_trial.
    """
    try:
        kept = [p for p in ctx.runs_dir.glob(f"{glob.escape(str(rid))}_try*_failed*")
                if p.is_dir()]
    except OSError:
        return []

    def _key(p):
        m = re.search(r"_try(\d+)_failed(?:-\d+)?$", p.name)
        try:
            mtime = p.stat().st_mtime
        except OSError:
            mtime = 0.0
        return (int(m.group(1)) if m else 0, mtime)
    return sorted(kept, key=_key, reverse=True)

def data_table_texts(sources: list, limit: int = TABLE_INVENTORY_LIMIT,
                     coverage: dict = None) -> list:
    """[(rel, text)] for the corpus files that can PROVE a number.

    Machine-readable tables (`.tsv`/`.csv`) and tabular-looking `.tex`/`.txt`
    sources (a pipe table, an `&` table, a tab-separated header) are the only
    files whose values the reconciliation may use: a number that also appears in
    the *prose* proves nothing about where it came from.

    `limit` is the SAME producer-inventory budget as the formatter's
    `TABLE_STATS_FILE_LIMIT` (`table_column_stats` cannot examine more files than
    this inventory collects): the two are kept equal so raising one does not
    silently leave the other as the binding cap.
    """
    out = []
    omitted = []
    unreadable_dirs = []
    unreadable_files = []
    if isinstance(coverage, dict):
        coverage.update({"cap": limit, "truncated": False, "omitted": omitted,
                         "unreadable_dirs": unreadable_dirs,
                         "unreadable_files": unreadable_files})
    # Later sources override earlier ones for the same relative path (the rule
    # corpus_manifest enforces by construction): without the filter a collided
    # document's values were read twice, and a stale copy's numbers could be the
    # ones a reconciliation "proves".
    overrides = corpus_source_overrides(sources or [])
    for i, (src, prefix, excluded) in enumerate(sources or []):
        if not src.is_dir():
            continue
        _walk_gaps = []
        for p in _iter_tree_files(src, gaps=_walk_gaps):
            try:
                if is_bookkeeping_name(p.name) or _is_aux_doc(p.name):
                    continue
            except OSError:
                continue
            rel = p.relative_to(src).as_posix()
            if (prefix + rel) in overrides[i]:
                continue                      # a later source provides this path
            if excluded and excluded_corpus_component(rel, excluded):
                continue
            if "work" in rel.split("/")[:-1]:
                continue
            if evidence_area_of(rel) in (HUMAN_FEEDBACK_DIR, LLM_FEEDBACK_DIR):
                # Review feedback is an input, not evidence of a fact: its table
                # may not "prove" a manuscript number (F082).
                continue
            ext = p.suffix.lower()
            # A gzipped data table (`.tsv.gz`/`.csv.gz`) is a data table: its
            # suffix is `.gz`, so the old test skipped it silently and numbers
            # that live only there could never be proved.
            gz_table = (ext == ".gz"
                        and Path(p.stem).suffix.lower() in DATA_TABLE_EXTS)
            inner_ext = Path(p.stem).suffix.lower() if gz_table else ext
            if inner_ext not in DATA_TABLE_EXTS + (".tex", ".ltx", ".txt", ".md"):
                continue
            if gz_table:
                import gzip
                import zlib
                try:
                    with gzip.open(p, "rt", encoding="utf-8", errors="replace") as fh:
                        text = fh.read(MAX_JSON_BYTES + 1)
                except (OSError, EOFError, zlib.error):
                    # A corrupt deflate block raises zlib.error, which is not
                    # an OSError: record the table as unreadable (so coverage
                    # marks the inventory truncated) instead of silently
                    # dropping it like a complete scan.
                    unreadable_files.append(prefix + rel)
                    continue
                if len(text) > MAX_JSON_BYTES:
                    text = None
            else:
                text = read_text_bounded(p)
            if text is None:
                unreadable_files.append(prefix + rel)
                continue
            ext = inner_ext
            if ext not in DATA_TABLE_EXTS:
                # A captioned Markdown table starts with its caption and a real
                # LaTeX table starts with \documentclass/%/\begin{table}: the
                # old FIRST-LINE-only test recognised neither and the file was
                # treated as prose (F127). Inspect the first few non-empty lines,
                # and accept a LaTeX tabular environment anywhere (a manuscript
                # .tex that carries a table is a producer).
                head = [l for l in text.splitlines() if l.strip()][:3]
                looks_tabular = any(
                    l.count("|") >= 2 or l.count("&") >= 2 or l.count("\t") >= 1
                    for l in head)
                if not looks_tabular and ext in (".tex", ".ltx"):
                    looks_tabular = bool(re.search(
                        r"\\begin\{(?:tabular\*?|tabularx|longtable|tabu)\}", text))
                if not looks_tabular:
                    continue
            if len(out) >= limit:
                # The inventory cap is REAL coverage loss: enumerate the omitted
                # eligible producers so M30 can record the gap instead of looking
                # complete (F-006).
                omitted.append(prefix + rel)
                continue
            out.append((prefix + rel, text))
        for _g in _walk_gaps:
            _name = prefix + str(_g)
            if _name not in unreadable_dirs:
                unreadable_dirs.append(_name)
    if isinstance(coverage, dict) and (omitted or unreadable_dirs or unreadable_files):
        coverage["truncated"] = True
    return out

def _scope_row_is_actionable(row) -> bool:
    """Whether a revision-ledger row authorizes a concern-scoped edit.

    An explicit final-status column is authoritative (a confirmed row whose
    final status is manual-required/discarded authorizes nothing); only a row
    with no explicit final status falls back to the re-verification verdict.
    """
    for _key in ("final_status", "final status"):
        if str(row.get(_key) or "").strip():
            return _ledger_final_status(row) in _SCOPED_ACTIONABLE_VERDICTS
    # `status`/`disposition` are documented R1 verdict aliases as well as final
    # outcome columns. Only a final-status vocabulary token is authoritative;
    # `status: confirmed` (or a false-positive/not-found token) falls back to
    # the re-verification verdict below instead of being read as an unknown
    # final status (R01).
    for _key in ("status", "disposition"):
        _val = re.sub(r"\s+", " ", str(row.get(_key) or "").strip())
        if not _val:
            continue
        _m = LEDGER_FINAL_RE.match(_val)
        if _m:
            return re.sub(r"[\s_]+", "-", _m.group(1).lower()) \
                in _SCOPED_ACTIONABLE_VERDICTS
    _verdict = _ledger_row_verdict(row)
    if _verdict and _verdict not in _SCOPED_ACTIONABLE_VERDICTS:
        return False
    if not _verdict:
        _raw_verdict = ""
        for _key in ("verdict", "final_status", "status", "disposition"):
            _raw_verdict = str(row.get(_key) or "").strip()
            if _raw_verdict:
                break
        if re.match(r"(?i)^(?:reject|drop|not[\s_-]*applicable|n/?a|declin)",
                    _raw_verdict):
            return False
    return True


# Response-letter helpers split out of p07 to keep it under the 10,000-line cap.
def _markdown_outside_fences(text: str) -> str:
    """`text` with fenced code blocks removed.

    A response letter may show a code sample; a `## <id>` heading or a
    `**Comment:**` line inside it is an EXAMPLE, not a response section or a
    reviewer quotation. Splitting the raw letter counted both. Fences are the
    Markdown triple-backtick/tilde form; the closing fence must use the same
    character and be at least as long as the opening.
    """
    # HTML comments are invisible to a Markdown renderer: a letter that is
    # entirely an HTML comment used to satisfy the heading/Comment checks.
    text = re.sub(r"<!--.*?-->", "", str(text or ""), flags=re.S)
    out, fence = [], None
    for line in text.splitlines():
        m = re.match(r"[ \t]*(`{3,}|~{3,})", line)
        if fence is None:
            if m:
                fence = m.group(1)
                continue
            out.append(line)
        else:
            # Only a bare closing fence closes: a fence-like line with trailing
            # text is CONTENT, not the end of the block.
            close = re.fullmatch(r"[ \t]*(`{3,}|~{3,})[ \t]*", line)
            if (close and close.group(1)[0] == fence[0]
                    and len(close.group(1)) >= len(fence)):
                fence = None
    return "\n".join(out)


def response_comment_quotes(letter: str) -> dict:
    """{concern id: the verbatim `**Comment:**` quotation in that block}.

    The response letter is agent-written prose; one `## <id>` block per concern
    carries a `**Comment:** "..."` line (the prompt's shape). A block with no
    Comment line has no entry, so the postcheck can demand one (F60). Fenced
    examples are not blocks: a code sample must not satisfy the gate.
    """
    out = {}
    for part in re.split(r"(?m)^[ \t]{0,3}#{2,6}\s+", _markdown_outside_fences(letter))[1:]:
        m = re.match(r"([A-Za-z0-9_.\-]+)", part)
        if not m:
            continue
        comments = re.findall(r"(?m)^\s*\*\*Comment:\*\*\s*(.+)$", part)
        if len(comments) != 1:
            # Two Comment lines: the parser used to keep the first and never
            # check the second, so an invented reviewer quotation could ship.
            # Treat the block as having no valid Comment; the postcheck fails it.
            continue
        quote = comments[0].strip().strip("\"'“”‘’").strip()
        if quote:
            out[m.group(1)] = quote
    return out


def response_answers(letter: str) -> dict:
    """{concern id: the non-empty `**Response:**` answer in that block}.

    The response prompt's block has three parts: the `## <id>` heading, the
    reviewer's `**Comment:**` quotation and the authors' `**Response:**` answer.
    Only the first two were parsed, so a certified letter could carry a quote
    and a Changes line and answer nothing at all (F099). Fenced examples are not
    blocks; a block with two answers is ambiguous and therefore has none (the
    postcheck fails it). An answer may follow the marker on the next non-empty
    line, but never from another `**Field:**` line.
    """
    out = {}
    for part in re.split(r"(?m)^[ \t]{0,3}#{2,6}\s+", _markdown_outside_fences(letter))[1:]:
        m = re.match(r"([A-Za-z0-9_.\-]+)", part)
        if not m:
            continue
        answers, lines = [], part.splitlines()
        for idx, line in enumerate(lines):
            am = re.match(r"\s*\*\*Response:\*\*\s*(.*)$", line)
            if not am:
                continue
            text = am.group(1).strip()
            if not text:
                for nxt in lines[idx + 1:]:
                    nxt = nxt.strip()
                    if not nxt:
                        continue
                    if re.match(r"\*\*[^*]+\*\*\s*:?", nxt):
                        break
                    text = nxt
                    break
            if text:
                answers.append(text)
        if len(answers) == 1:
            out[m.group(1)] = answers[0]
    return out


def response_letter_change_paths(letter: str) -> dict:
    """{concern id: [file paths cited by its `**Changes:**` lines]}.

    The letter and `response_map.json` are independent outputs: the postcheck
    validates the map's paths, so a letter could claim a change the map never
    records and still pass. This parser supplies the LEFT side of the binding;
    the postcheck requires every path the letter cites to be one the same
    concern's validated map row carries (PR151-033). The parser is deliberately
    conservative: an unparseable Changes line is left to the human review rather
    than failed on a path guess, and fenced examples are not blocks.
    """
    out = {}
    for part in re.split(r"(?m)^[ \t]{0,3}#{2,6}\s+", _markdown_outside_fences(letter))[1:]:
        m = re.match(r"([A-Za-z0-9_.\-]+)", part)
        if not m:
            continue
        paths = []
        for line in re.findall(r"(?m)^\s*\*\*Changes:\*\*\s*(.+)$", part):
            payload = line.strip().strip("<>").strip()
            pm = re.match(r"([^:\s]+):", payload)
            if pm:
                candidate = pm.group(1).strip("<>`'\"")
            else:
                candidate = payload.split()[0].strip("<>`'\"") if payload.split() else ""
            if candidate and ("/" in candidate or "." in candidate) \
                    and not candidate.startswith(("http:", "https:")):
                paths.append(candidate)
        if paths:
            out[m.group(1)] = paths
    return out


def response_comment_is_verbatim(comment: str, concern_quote: str) -> bool:
    """Is `comment` a contiguous, whitespace-normalised excerpt of the verified quote?

    The letter promises a VERBATIM quotation. Containment in EITHER direction
    accepted a quote with invented reviewer words appended (the true quote stayed
    a substring); only the comment being contained in the already-verified
    concern quote proves every word came from the reviewer. A shorter excerpt is
    still allowed, but the match is CASE-SENSITIVE and must fall on word
    boundaries: `US` is not `us`, and `valid` is not a quotation of `invalid`.
    """
    c_norm = " ".join(str(comment or "").split())
    q_norm = " ".join(str(concern_quote or "").split())
    if not c_norm:
        return False
    pos = q_norm.find(c_norm)
    while pos >= 0:
        before = q_norm[pos - 1] if pos else ""
        end = pos + len(c_norm)
        after = q_norm[end] if end < len(q_norm) else ""
        if not (before.isalnum() or before == "_") \
                and not (after.isalnum() or after == "_"):
            return True
        pos = q_norm.find(c_norm, pos + 1)
    return False


def response_heading_occurrences(pid: str, blob: str) -> int:
    """How many markdown headings name `pid` (one response block per concern).

    `_finding_id_occurrences` counted every mention, so a legitimate
    cross-reference in another block ("we also address R1-2") made the referenced
    concern look duplicated and failed its block. The prompt's contract is one
    HEADING per concern, so only headings are counted here. The heading's id is
    parsed as a COMPLETE token: `R1-1-extra` is a different concern, not a
    second `R1-1` block, and fenced examples are not headings.
    """
    count = 0
    # Match the SAME block heading the response parsers split on: ATX levels
    # 2-6, indented at most three spaces. A `### <id>` block is parsed exactly
    # like a `## <id>` one, so the counter and the parsers cannot disagree (F23).
    for m in re.finditer(r"(?m)^[ \t]{0,3}#{2,6}\s+([A-Za-z0-9_.\-]+)",
                         _markdown_outside_fences(blob)):
        if m.group(1) == str(pid):
            count += 1
    return count


def response_new_data_paths(raw) -> list:
    """The `new_data` value as a list of paths (F26/F07).

    A string is ONE path, not an iterable of characters. Both the postcheck
    and the ctx-free pre-flight (`response_local_problems`) must normalize it
    the same way, or a legitimate single-path row produces one bogus
    missing-file error per character in the pre-flight.
    """
    if isinstance(raw, str):
        items = [raw]
    elif isinstance(raw, (list, tuple)):
        items = list(raw)
    else:
        items = []
    return [str(x) for x in items if str(x).strip()]



def state_dict(value) -> dict:
    """The state/report value when it is an object, else an empty object."""
    return value if isinstance(value, dict) else {}


def state_list(value) -> list:
    """The state/report value when it is a list, else an empty list."""
    return value if isinstance(value, list) else []


def format_fix_hold_internal_readme_notes(rec: dict, pkg_dir, reports_root,
                                          warns: list) -> None:
    """Hold internal README notes without erasing prior history on failure."""
    try:
        _held_raw = rec.get("held_internal_readme_notes")
        _held_before = list(state_list(_held_raw))
        _held_now = hold_internal_readme_notes(
            pkg_dir,
            Path(reports_root) / README_NOTE_HOLD_DIRNAME / rec["id"],
            warns=warns)
        _held_seen = {
            (str(h.get("file")), str(h.get("held_at"))) for h in _held_before
            if isinstance(h, dict)}
        rec["held_internal_readme_notes"] = _held_before + [
            h for h in _held_now
            if (str(h.get("file")), str(h.get("held_at"))) not in _held_seen]
    except Exception as e:                                            # noqa: BLE001
        if isinstance(rec.get("held_internal_readme_notes"), list):
            rec["held_internal_readme_notes"] = _held_before
        warns.append(f"PKG-1: the internal-note README pass could not run "
                     f"({type(e).__name__}: {e}); the package is reported")


def publish_hygiene_from_champion(ctx, open_items: dict, hygiene: dict) -> None:
    """Carry a malformed-state-safe stage hygiene record into publication."""
    _champ_rec = state_dict(ctx.run(open_items.get("run")))
    _strip_rec = state_dict(_champ_rec.get("non_shippable_strip"))
    for rel in state_list(_strip_rec.get("removed")):
        if not isinstance(rel, str):
            continue
        if is_bytecode_cache_name(Path(rel).name):
            hygiene["removed_bytecode_cache"].append(rel)
        elif is_word_owner_name(Path(rel).name):
            hygiene["removed_word_owner_files"].append(rel)
        else:
            hygiene["removed_platform_junk"].append(rel)
    hygiene["held_internal_readme_notes"] = list(
        state_list(_champ_rec.get("held_internal_readme_notes")))


# The client carries NO pipeline code. It drops a request in the sandbox's
# mailbox and prints the verdict the ORCHESTRATOR computes from its own frozen
# copy (`_serve_selfcheck`). That is what lets a sandbox run the pre-flight
# without the implementation being readable inside it: the 2026-11-13 review
# never ran the pre-flight and read `p06_postchecks.py` in 207 tool calls
# (~1 MB of context) instead, then compacted 27 times and died at the turn cap.
SELFCHECK_CLIENT_SOURCE = '''#!/usr/bin/env python3
"""Ask the orchestrator to run the stage pre-flight on this sandbox.

No pipeline code is readable here: the request goes to the orchestrator's
mailbox and the verdict comes back as text.
"""
import argparse
import json
import os
import stat
import sys
import time
import uuid


def _fail(message):
    print("SELF-CHECK error: %s" % message, file=sys.stderr)
    return 2


def _unsafe_mailbox(sandbox):
    """The first symlinked/non-directory mailbox component, or ""."""
    cur = sandbox
    for part in ("selfcheck", ".mailbox"):
        cur = os.path.join(cur, part)
        if os.path.islink(cur) or (os.path.lexists(cur) and not os.path.isdir(cur)):
            return cur
    return ""


def _read_result(path):
    """Read result.json without following a link or blocking on a FIFO."""
    flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
             | getattr(os, "O_NONBLOCK", 0))
    fd = None
    try:
        fd = os.open(path, flags)
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > (1 << 20):
            return None
        chunks, total = [], 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > (1 << 20):
                return None
            chunks.append(chunk)
        return json.loads(b"".join(chunks).decode("utf-8"))
    except (OSError, ValueError):
        return None
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sandbox", default=".")
    ap.add_argument("--stage", required=True)
    ap.add_argument("--run-id", default="")
    ap.add_argument("--round", type=int, default=0)
    # The orchestrator's own detectors can legitimately run for minutes (the
    # package validation alone is allowed 600s), so a shorter wait would report
    # a false "unavailable" while the verdict was still being computed.
    ap.add_argument("--timeout", type=float, default=900.0)
    args = ap.parse_args()
    sandbox = os.path.abspath(args.sandbox)
    box = os.path.join(sandbox, "selfcheck", ".mailbox")
    unsafe = _unsafe_mailbox(sandbox)
    if unsafe:
        return _fail("refusing symlinked/non-directory mailbox path: %s" % unsafe)
    try:
        os.makedirs(box, exist_ok=True)
    except OSError as e:
        return _fail("cannot create mailbox %s: %s" % (box, e))
    try:
        contained = (os.path.commonpath([os.path.realpath(sandbox),
                                         os.path.realpath(box)])
                     == os.path.realpath(sandbox))
    except ValueError:
        contained = False
    if not contained:
        return _fail("mailbox resolves outside the sandbox: %s" % box)
    request_id = uuid.uuid4().hex
    request = os.path.join(box, "request.json")
    if os.path.islink(request) or (os.path.lexists(request)
                                   and not os.path.isfile(request)):
        return _fail("refusing unsafe request.json destination: %s" % request)
    tmp = os.path.join(box, ".request-%s.tmp" % request_id)
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL
             | getattr(os, "O_NOFOLLOW", 0))
    try:
        fd = os.open(tmp, flags, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump({"id": request_id, "stage": args.stage}, handle)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        if os.path.islink(request):
            try:
                os.unlink(tmp)
            except OSError:
                pass
            return _fail("refusing symlinked request.json: %s" % request)
        os.replace(tmp, request)
    except OSError as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return _fail("cannot write request %s: %s" % (request, e))
    result = os.path.join(box, "result.json")
    deadline = time.time() + args.timeout
    while time.time() < deadline:
        data = _read_result(result)
        if isinstance(data, dict) and data.get("id") == request_id:
            print("SELF-CHECK  stage=%s  sandbox=%s" % (args.stage, sandbox))
            for warning in data.get("warnings") or []:
                print("  [warn] %s" % warning)
            for error in data.get("errors") or []:
                print("  [FAIL] %s" % error)
            if data.get("ok"):
                print("  [ok]   the paperwork checks passed: the postcheck's own "
                      "detectors found nothing to reject")
                return 0
            print("  %d problem(s): fix them, re-run this check, and write the "
                  "completion marker LAST (the postcheck reads the same files)"
                  % len(data.get("errors") or []))
            return 1
        remaining = deadline - time.time()
        if remaining > 0:
            time.sleep(min(0.5, remaining))
    print("SELF-CHECK unavailable: the orchestrator did not answer within %.0f "
          "seconds. Run the ROOT's frozen driver instead (see PROMPT.md): "
          'python "$PAPER_PIPELINE_SELF" selfcheck --sandbox . --stage %s '
          "--run-id %s --round %d"
          % (args.timeout, args.stage, args.run_id, args.round))
    return 2


if __name__ == "__main__":
    sys.exit(main())
'''


# ---------------------------------------------------------------------
# Corpus-composition version migration (moved from p05 to keep it under the
# 10,000-line cap) and the F07/F08 provenance/anonymity helpers.
# ---------------------------------------------------------------------
def legacy_corpus_rule_versions(recorded_version=None) -> list:
    """Rule versions that may have produced a recorded corpus digest.

    An absent version means the digests predate versioned recording (version 1
    in this tree). A record that names the current version has no legacy
    fallback: a mismatch is real content drift, not classifier drift.
    """
    try:
        cur = int(BOOKKEEPING_RULE_VERSION)
    except (TypeError, ValueError):
        cur = 2
    versions = sorted({int(v) for v in (BOOKKEEPING_RULE_VERSIONS or (cur,))})
    if recorded_version is not None:
        try:
            rv = int(recorded_version)
        except (TypeError, ValueError):
            rv = None
        if rv is not None:
            if rv >= cur:
                return []
            return [rv] + [v for v in versions if v < cur and v != rv]
    return [v for v in versions if v < cur]


def resolve_recorded_corpus_digest(ctx: Ctx, r: int, vid: str, recorded: str,
                                   recorded_version=None, current: str = None) -> str:
    """Resolve a recorded digest to the current rule when only bookkeeping
    classification changed; keep a genuine content mismatch untouched."""
    if not recorded:
        return recorded
    try:
        cur = (current if current is not None
               else recompute_corpus_digest(ctx, r, vid))
    except (OSError, RuntimeError):
        return recorded
    if not cur:
        return recorded
    if cur == recorded:
        return cur
    for version in legacy_corpus_rule_versions(recorded_version):
        try:
            if recompute_corpus_digest(
                    ctx, r, vid,
                    bookkeeping_rule_version=version) == recorded:
                return cur
        except (OSError, RuntimeError):
            continue
    return recorded


def resolve_recorded_corpus_fingerprint(ctx: Ctx, r: int, vid: str,
                                        recorded: str, recorded_version=None,
                                        current: str = None) -> str:
    """Fingerprint counterpart of resolve_recorded_corpus_digest."""
    if not recorded:
        return recorded
    try:
        cur = (current if current is not None
               else corpus_content_fingerprint(ctx, r, vid))
    except (OSError, RuntimeError):
        return recorded
    if not cur:
        return recorded
    if cur == recorded:
        return cur
    for version in legacy_corpus_rule_versions(recorded_version):
        try:
            if corpus_content_fingerprint(
                    ctx, r, vid,
                    bookkeeping_rule_version=version) == recorded:
                return cur
        except (OSError, RuntimeError):
            continue
    return recorded


def _resolved_pin_digest(ctx: Ctx, r: int, pin, current: str = None):
    """Resolve a pin's recorded corpus digest to the current corpus rule.

    Legacy pin records predate the versioned bookkeeping predicate and may lack
    `rule_version`; a recorded digest that reproduces exactly under a legacy
    rule is mapped to the current rule, while a genuine content mismatch stays
    as recorded (F45/R02).
    """
    if not isinstance(pin, dict):
        return None
    recorded = pin.get("digest")
    if not recorded:
        return recorded
    try:
        return resolve_recorded_corpus_digest(
            ctx, r, str(pin.get("id") or ""), recorded,
            pin.get("rule_version"), current=current)
    except (OSError, RuntimeError, TypeError, ValueError):
        return recorded


def _resolved_pin_fingerprint(ctx: Ctx, r: int, pin, current: str = None):
    """Fingerprint counterpart of `_resolved_pin_digest` (F45/R02)."""
    if not isinstance(pin, dict):
        return None
    recorded = pin.get("content_fingerprint")
    if not recorded:
        return recorded
    try:
        return resolve_recorded_corpus_fingerprint(
            ctx, r, str(pin.get("id") or ""), recorded,
            pin.get("rule_version"), current=current)
    except (OSError, RuntimeError, TypeError, ValueError):
        return recorded


def _regenerated_pdfs_by_file(regen: dict) -> dict:
    """Merge per-view regenerated-PDF records into ONE entry per PDF file.

    `view_regenerate_pdfs` is keyed by view key (`round:vid:seed`), so two
    views of the same version repeated the same PDF and the certification
    counted keys instead of distinct omitted files (F08).
    """
    out = {}
    for _key, val in sorted((regen or {}).items()):
        if isinstance(val, dict):
            for rel, note in val.items():
                rel_s = str(rel)
                if rel_s and rel_s not in out:
                    out[rel_s] = str(note) if note is not None else ""
        elif isinstance(val, (list, tuple)):
            for rel in val:
                if isinstance(rel, str) and rel.strip():
                    out.setdefault(rel.strip(), "")
        elif isinstance(val, str) and val.strip():
            out.setdefault(val.strip(), "")
    return out


def record_anonymity_gaps(ctx: Ctx, certification: dict) -> None:
    """Copy judge-view sanitizer gaps into the decision's certification block.

    The warnings live in root state and on the console; a certified decision a
    reader sees must carry them too, or it looks fully anonymous while some
    judge-view file kept its metadata (F-002). Per-view state keys repeat the
    same files across arms/rounds, so both notes and gap records are merged by
    file (F08) rather than growing with every historical view seed.
    """
    gaps = getattr(ctx, "state", {}).get("view_transform_warnings") or {}
    regen = getattr(ctx, "state", {}).get("view_regenerate_pdfs") or {}
    active_keys = _current_judge_view_keys(ctx)
    if active_keys is not None:
        if isinstance(gaps, dict):
            gaps = {k: rows for k, rows in gaps.items() if k in active_keys}
        if isinstance(regen, dict):
            regen = {k: val for k, val in regen.items() if k in active_keys}
    if isinstance(regen, dict) and regen:
        regen_by_file = _regenerated_pdfs_by_file(regen)
        certification["regenerated_pdfs"] = regen_by_file
        certification["notes"] = list(certification.get("notes") or []) + [
            f"judge view: {len(regen_by_file)} un-anonymizable PDF(s) were omitted "
            f"and the judge regenerates each from the editable source that remains "
            f"in the view (see `regenerated_pdfs`)"]
    if not isinstance(gaps, dict) or not gaps:
        return
    merged_gaps = {}
    for rows in gaps.values():
        for warning in _as_list_of_text(rows):
            _w = str(warning)
            _file = _anonymity_gap_source(_w)
            _items = merged_gaps.setdefault(_file, [])
            if _w not in _items:
                _items.append(_w)
    certification["anonymity_gaps"] = merged_gaps
    certification["notes"] = list(certification.get("notes") or []) + [
        anonymity_gap_summary(gaps)]


def corpus_content_fingerprint(ctx: Ctx, r: int, vid: str,
                               bookkeeping_rule_version: int = None) -> str:
    return corpus_content_set_fingerprint(
        corpus_sources(ctx, r, vid), owner_root=ctx.root,
        bookkeeping_rule_version=bookkeeping_rule_version)




def _provenance_lookup_detail(hit, limit):
    """The recorded reason for a non-answer: errors, then the skip `why`.

    A deliberate offline/network skip is NOT "no hit": presenting it as
    absence hid why the identifier was left unverified (F07).
    """
    errs = "; ".join(hit.get("errors") or [])[:limit]
    if errs:
        return errs
    why = " ".join(str(hit.get("why") or "").split())[:limit]
    return why or "no hit"


def _provenance_lookup_coverage(lookups):
    """(skipped_count, named_coverage_note) for a provenance lookup batch."""
    skipped = [r for r in lookups if r.get("verdict") == "skipped"]
    if not skipped:
        return 0, ""
    reasons = []
    for row in skipped:
        why = " ".join(str(row.get("why") or "no reason recorded").split())
        if why and why not in reasons:
            reasons.append(why)
    note = (f"lookup coverage: {len(skipped)} of {len(lookups)} public-API "
            f"lookup(s) were skipped (not checked, not 'no hit'): "
            + "; ".join(reasons[:3]))
    return len(skipped), note


def judge_view_omission_note(ctx: Ctx, r: int, target_vid, judge_index,
                             label_map: dict, seed: str = None) -> str:
    """The per-view omitted-file paragraph for THIS judge session's prompt.

    A globally rendered claim that every omitted PDF has an editable source was
    false for the Reporting Summary PDF (F05): the view plan omits a PDF with no
    source as an ordinary named gap. Name the actual omitted files and only the
    regeneration sources that exist for this view.
    """
    state = getattr(ctx, "state", None)
    if not isinstance(state, dict):
        return ""
    regen_all = state.get("view_regenerate_pdfs") or {}
    warn_all = state.get("view_transform_warnings") or {}
    try:
        if not seed:
            seed = judge_view_seed_for(ctx, r, target_vid, judge_index)
    except Exception:                                              # noqa: BLE001
        return ""
    pairs = [(str(target_vid), "target")] + [
        (str(vid), str(label)) for label, vid in sorted((label_map or {}).items())]
    regen, absent, blanked = {}, [], []
    for vid, suffix in pairs:
        vs = f"{seed}|{suffix}"
        try:
            h = hashlib.sha256(str(vs).encode("utf-8")).hexdigest()[:12]
        except Exception:                                          # noqa: BLE001
            continue
        key = "%d:%s:%s" % (int(r), vid, h)
        for rel, note in (regen_all.get(key) or {}).items():
            regen.setdefault(str(rel), str(note))
        for w in (warn_all.get(key) or ()):
            ws = str(w)
            if "blanked in the judge view" in ws:
                # The stored orchestrator warning is "<source rel> (judge view
                # <anonymous name>): <note>". A judge must never see the source
                # package path or its token-to-anonymous mapping; show only the
                # anonymous judge-view filename and the reason (F28).
                _m = re.search(r"\(judge view ([^)]+)\):\s*(.*)$", ws)
                if _m:
                    _clean = f"{_m.group(1)}: {_m.group(2)}"
                else:
                    _clean = re.sub(r"^.*?\(judge view [^)]+\):\s*", "", ws)
                    _clean = document_path_without_token(_clean)
                if _clean and _clean not in blanked:
                    blanked.append(_clean)
                continue
            if "omitted from the judge view" not in ws:
                continue
            rel = ws.split(":", 1)[0].strip()
            if rel:
                rel = document_path_without_token(rel)
            if rel and rel not in regen and rel not in absent:
                absent.append(rel)
    lines = []
    if regen:
        lines.append(
            f"For THIS judge view, {len(regen)} PDF(s) were omitted because their metadata "
            "could not be blanked; regenerate each from its editable source in the view "
            "before scoring (no source filename is listed here: the omitted files have no "
            "anonymized view name):")
    if absent:
        lines.append(
            f"For THIS judge view, {len(absent)} file(s) are ABSENT from the scored content "
            "and have NO editable source to regenerate; do not score their absence and do "
            "not assume a source exists (the blind view deliberately omits their names):")
    if blanked:
        lines.append("For THIS judge view, embedded content in these files was BLANKED by "
                     "anonymization and is not present in the scored content; do not score "
                     "its absence as author damage:")
        lines.extend(f"  - {rel}" for rel in sorted(blanked))
    if not lines:
        lines.append("For THIS judge view, no file was omitted for identifying metadata.")
    return "\n    ".join(lines)


def collect_open_review_items(ctx: Ctx, final: dict) -> dict:
    """The champion's open review items + its own hand-off list.

    Returns {"run", "kind", "statuses", "items", "discarded", "manual_steps",
    "manual_steps_text", "manual_steps_items"}. `items` are the rows the
    champion's revision left open for the author (`manual-required`,
    `fixed-with-caveat`, `unresolved`); `discarded` are the rows the reviser
    closed as `discarded` where the round's auditor did NOT support the drop --
    a drop hides the finding from every later reader, so it is reported as its
    own item (REV-2) instead of vanishing with the sandbox.
    """
    info = {"run": None, "kind": None, "statuses": {}, "items": [], "discarded": [],
            "manual_steps": None, "manual_steps_text": None, "manual_steps_items": 0,
            "manual_todo_csv": None}
    rec = champion_producing_run(ctx, final)
    rid = rec.get("id")
    if not rid:
        return info
    info["run"] = rid
    info["kind"] = rec.get("kind")
    # The run id is data from state.json, not a trusted path fragment: a `../`
    # or absolute id (or a symlinked run dir) must never read another run's
    # review items or escape the root (F231).
    if (not re.fullmatch(r"[A-Za-z0-9_.\-]+", str(rid))
            or ".." in str(rid)):
        info["error"] = (f"the producing run id {rid!r} is not a valid run id; its open "
                         f"review items cannot be read safely")
        info["sandbox_missing"] = True
        return info
    sb = ctx.runs_dir / str(rid)
    try:
        sb_resolved = sb.resolve()
        sb_resolved.relative_to(ctx.runs_dir.resolve())
    except (OSError, RuntimeError, ValueError):
        info["error"] = (f"the producing run's sandbox {sb} resolves outside this root; "
                         f"its open review items cannot be read safely")
        info["sandbox_missing"] = True
        return info
    if sb.is_symlink():
        info["error"] = (f"the producing run's sandbox {sb} is a symlink; its open "
                         f"review items cannot be read safely")
        info["sandbox_missing"] = True
        return info
    if not sb.is_dir():
        # A pruned/removed producing sandbox is NOT "no open items": the hand-off
        # list cannot be reconstructed, so readiness must fail closed and the
        # existing sibling must not be deleted (F008).
        info["error"] = (f"the producing run's sandbox {sb} is missing; its open "
                         f"review items cannot be reconstructed")
        info["sandbox_missing"] = True
        return info
    outdir = sb / output_dir_of(rec)
    report, unreadables = _scan_champion_stage_report(outdir)
    if unreadables and not report:
        # A corrupt ledger is NOT "no open items": `report = report or {}`
        # silently dropped every manual-required/fixed-with-caveat item and the
        # package was reported submission-ready (F099). Fail closed, exactly
        # like the missing-sandbox branch.
        unreadable = unreadables[0]
        info["error"] = (f"the champion's {unreadable.name} is corrupt or unreadable "
                         f"({unreadable.relative_to(ctx.root).as_posix()}); the open author "
                         f"items it records are UNKNOWN")
        info["report_unreadable"] = True
        return info
    report = report or {}
    raw_counts = ((report.get("counts_by_status") or report.get("counts") or {})
                  if isinstance(report, dict) else {})
    if not isinstance(raw_counts, dict):
        # `(report.get(...) or {})` replaces only FALSY values: a non-empty
        # list/string reached `.items()` and crashed `decide` with
        # AttributeError instead of the documented fail-closed refusal (F20).
        info["error"] = (f"the champion's counts_by_status/counts is not a JSON object "
                         f"(it is a {type(raw_counts).__name__}); the open author "
                         f"item status counts are UNKNOWN")
        info["report_unreadable"] = True
        return info
    info["statuses"] = {str(k).strip().lower(): int(v)
                        for k, v in raw_counts.items() if is_int(v)}
    coverage = {str(r.get("id")): r for r in _open_item_rows(report)}
    findings = {str(f.get("id")): f
                for f in _open_item_rows(report.get("findings") if isinstance(report, dict) else [])}
    frozen = review_finding_index(ctx, (final or {}).get("round"))
    audit = read_json(sb / "audit" / "audit.json", revive=False, lenient=True)
    if audit is None:
        audit = {}
    elif not isinstance(audit, dict):
        # `or {}` replaced only FALSY values: a non-empty list/scalar was then
        # dereferenced with `.get` and `decide` crashed with AttributeError
        # instead of reporting the corrupt evidence (F094).
        info["error"] = (f"the champion's audit/audit.json is not a JSON object "
                         f"(it is a {type(audit).__name__}); the audit dispositions are "
                         f"UNKNOWN")
        info["audit_unreadable"] = True
        return info
    _dispositions = audit.get("dispositions") if isinstance(audit.get("dispositions"), list) else []
    verdicts = {str(r.get("id")): str(r.get("verdict") or "").lower()
                for r in _dispositions if isinstance(r, dict)}
    for fid, row in sorted(coverage.items()):
        # A documented ledger row carries `verdict` (confirmed/manual-required)
        # where a coverage table carries `final_status`; read both.
        # Normalize the cell with the SAME vocabulary the revision-ledger gate
        # uses: `Manual-Required` passed that gate but never became an open
        # item because this test compared the raw cell to lowercase tokens
        # (F24).
        status = _ledger_final_status(row)
        if not status:
            # `_ledger_final_status` deliberately returns "" for a PRESENT but
            # non-vocabulary final-status cell. Falling back to the raw cell
            # made `not fixed` a status that is neither open nor `discarded`, so
            # the row silently vanished from readiness. Fail closed: it is an
            # UNKNOWN open outcome for the author, never a clean one.
            # Only a FINAL-status column (never the re-verification `verdict`)
            # can be an unrecognised outcome: `verdict: confirmed` carries no
            # final status at all and is not an open author item.
            _raw_status = str(row.get("final_status") or row.get("status")
                              or "").strip()
            if _raw_status:
                status = "unknown"
        f = findings.get(fid) or {}
        fz = frozen.get(fid) or {}
        _evidence = (row.get("evidence") or f.get("rationale")
                      or f.get("evidence") or f.get("explanation")
                      or fz.get("evidence"))
        # The revision ledger's `rationale` is where a raw-data recomputation is
        # recorded; carrying it into the author item preserves the evidence the
        # author must confirm (the item keeps its normal CONFIRM/REJECT action).
        _rationale = str(row.get("rationale") or "")
        if (_rationale and re.search(r"\braw[_ -]?data\b|\bsource[_ -]?data\b",
                                     _rationale, re.I)
                and _rationale not in str(_evidence or "")):
            _evidence = (f"{_evidence} Rationale: {_rationale}"
                         if _evidence else _rationale)
        item = {"id": fid, "status": status,
                "check": f.get("check") or row.get("check") or fz.get("check"),
                "severity": (f.get("severity") or row.get("severity")
                             or fz.get("severity")),
                "category": (f.get("category") if f.get("category") is not None
                             else fz.get("category")),
                "location": f.get("location") or row.get("location") or fz.get("location"),
                "evidence": _evidence}
        if status in OPEN_ITEM_STATUSES:
            info["items"].append(item)
        elif status == "discarded":
            verdict = verdicts.get(fid, "")
            item["audit_verdict"] = verdict or None
            if verdict not in ("drop", "dropped"):
                info["discarded"].append(item)
    # Read the policy's own hand-off target first (README-AUTHOR-TO-COMPLETE.md
    # under the default readme mode), falling back to the legacy MANUAL_STEPS.md
    # name: reading only MANUAL_STEPS.md reported 0 open items for an 80-row
    # readme-mode checklist (F11).
    try:
        _atc_mode = author_to_complete_mode_of(ctx)
    except Exception:                                             # noqa: BLE001
        _atc_mode = DEFAULT_AUTHOR_TO_COMPLETE
    _handoff_names = []
    for _name in (handoff_target(_atc_mode), "MANUAL_STEPS.md",
                  AUTHOR_TO_COMPLETE_README):
        if _name and _name not in _handoff_names:
            _handoff_names.append(_name)
    steps = None
    text = None
    # The policy's own hand-off target is authoritative: a symlinked or
    # unreadable target is an UNKNOWN inventory (fail closed), never an empty
    # checklist to be replaced by the legacy MANUAL_STEPS.md fallback (F21).
    _policy_name = _handoff_names[0] if _handoff_names else ""
    _policy = (outdir / _policy_name) if _policy_name else None
    if _policy is not None and _policy.is_symlink():
        info["error"] = (f"the hand-off checklist {_policy_name} is a symlink; its "
                         f"author work items cannot be read safely")
        info["manual_steps_unreadable"] = True
        return info
    if _policy is not None and _policy.is_file():
        steps = _policy
        text = read_text_bounded(steps)
        if text is None:
            info["error"] = (f"the hand-off checklist {_policy_name} could not be read "
                             f"(unreadable, non-regular or over the byte budget); the "
                             f"author work items it records are UNKNOWN")
            info["manual_steps_unreadable"] = True
            return info
    else:
        for _name in _handoff_names[1:] if _handoff_names else []:
            _cand = outdir / _name
            if _cand.is_symlink():
                info["error"] = (f"the hand-off checklist {_name} is a symlink; its "
                                 f"author work items cannot be read safely")
                info["manual_steps_unreadable"] = True
                return info
            if _cand.is_file():
                steps = _cand
                break
        if steps is not None:
            # Agent-written hand-off list: the shared bounded reader, like the
            # sibling count_manual_steps, so a huge file cannot OOM the report (F60).
            text = read_text_bounded(steps)
            if text is None:
                info["error"] = (f"the hand-off checklist {steps.name} could not be read "
                                 f"(unreadable, non-regular or over the byte budget); the "
                                 f"author work items it records are UNKNOWN")
                info["manual_steps_unreadable"] = True
                info["manual_steps_items"] = 0
                return info
    _tbl = []
    if text:
        info["manual_steps"] = steps.relative_to(ctx.root).as_posix()
        info["manual_steps_text"] = text
        m = MANUAL_STEPS_COUNT_RE.search(text)
        # The classified table IS the inventory: its data rows are the items,
        # and it wins over a stale header count (F31). Prose bullets (a
        # "Detail notes" section) are notes, not extra items -- counting them
        # made a 56-row checklist report 59.
        _tbl, _ = manual_todo_rows_from_text(text)
        if m and len(m.group(1)) > 18:
            # A 5000-digit hand-off count passes the regex and raised
            # ValueError out of the open-review report; treat the header as
            # malformed and fall back to the classified table.
            info["manual_steps_malformed"] = (
                f"the hand-off count has {len(m.group(1))} digits")
        if _tbl:
            info["manual_steps_items"] = len(_tbl)
            if m and len(m.group(1)) <= 18:
                _hdr = int(m.group(1))
                if _hdr != len(_tbl):
                    info["manual_steps_header_mismatch"] = (
                        f"the header says {_hdr} hand-off item(s) but the "
                        f"classified table has {len(_tbl)} row(s); the parsed "
                        f"table is authoritative")
        elif m and len(m.group(1)) <= 18:
            info["manual_steps_items"] = int(m.group(1))
        else:
            _n = count_manual_steps(steps)
            if _n is None or _n < 0:
                info["error"] = (f"the hand-off checklist {steps.name} could not be "
                                 f"counted; its author work items are UNKNOWN")
                info["manual_steps_unreadable"] = True
                info["manual_steps_items"] = 0
                return info
            else:
                info["manual_steps_items"] = int(_n)
    csvp = outdir / MANUAL_TODO_CSV_NAME
    _csv_tbl = []
    # A planted symlink must not be parsed/republished as the agent's TODO
    # inventory (F23).
    if csvp.is_file() and not csvp.is_symlink():
        try:
            info["manual_todo_csv"] = csvp.relative_to(ctx.root).as_posix()
        except ValueError:
            info["manual_todo_csv"] = str(csvp)
        if not _tbl:
            try:
                _csv_text = read_text_bounded(csvp, limit=MANUAL_TODO_MAX_BYTES)
                if _csv_text:
                    _rows = [r for r in csv.reader(_csv_text.splitlines(keepends=True)) if r]
                    if _rows and _rows[0] == list(MANUAL_TODO_COLUMNS):
                        for _r in _rows[1:]:
                            if len(_r) != len(MANUAL_TODO_COLUMNS):
                                continue
                            _rowd = dict(zip(MANUAL_TODO_COLUMNS, _r))
                            _csv_tbl.append({
                                "id": str(_rowd.get(MANUAL_TODO_COLUMNS[0]) or "").strip(),
                                "importance": str(_rowd.get("importance") or "").strip(),
                                "action": str(_rowd.get("author_action") or "").strip(),
                                "description": str(_rowd.get("description") or "").strip(),
                            })
            except (OSError, csv.Error):
                _csv_tbl = []
            if not info.get("manual_steps_items") and _csv_tbl:
                info["manual_steps_items"] = len(_csv_tbl)
    # The readme-mode stage inventory is a classified TODO table, not a
    # revision-ledger finding list: reflect its rows as the open author items
    # (and their statuses) so readiness does not report 0 for an 80-row
    # checklist (F11). Keep ledger-derived items authoritative when present.
    if not info["items"] and not info["discarded"]:
        _inv_rows = _tbl or _csv_tbl
        if _inv_rows:
            for _rowd in _inv_rows:
                _rid = str(_rowd.get("id") or "").strip()
                if not _rid:
                    continue
                info["items"].append({
                    "id": _rid,
                    "status": "manual-required",
                    "check": "author hand-off checklist",
                    "severity": str(_rowd.get("importance") or "").strip() or None,
                    "category": None,
                    "location": None,
                    "evidence": str(_rowd.get("description") or "").strip(),
                })
            _statuses = dict(info.get("statuses") or {})
            _statuses.setdefault("manual-required", len(info["items"]))
            info["statuses"] = _statuses
            if not info.get("manual_steps_items"):
                info["manual_steps_items"] = len(_inv_rows)
    # A defect the bounded repair fixed ONLY in a{k}r is still present in a{k}
    # when a{k} is the champion: put the confirmed plan row on the author's
    # list (no duplication by id).
    _champ = str((final or {}).get("champion")
                 or ((final or {}).get("stored") or {}).get("champion") or "")
    _seen_ids = {str(it.get("id")) for it in info["items"] if isinstance(it, dict)}
    for it in carried_repair_items(ctx, (final or {}).get("round"), _champ, frozen):
        if str(it.get("id")) not in _seen_ids:
            info["items"].append(it)
    # The deduplicated ledger rows are the delivered open-item inventory; the
    # stage hand-off table may carry extra non-open/resolved rows and must not
    # inflate the reported count or the sibling header (F07).
    if info.get("items") or info.get("discarded"):
        info["manual_steps_items"] = len(info.get("items") or [])
    return info


def _as_list_of_text(value) -> list:
    """Normalize a state/manifest list field without splitting a scalar string.

    Report and verification writers iterate these fields (`notes`, warnings,
    anonymity gaps, residual sub-lists). A malformed scalar string reached
    `for x in value` / `list(value)` and was emitted one character per line;
    treat a scalar as ONE entry (and a missing value as empty), preserving
    list/tuple contents. Shared by p10/p12/p29.
    """
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]

_ARCHIVE_RUN_SUFFIX_RE = re.compile(r"_try\d+_failed(?:-\d+)?$")


def archived_run_base_name(name: str) -> str:
    """The live run id an archived sandbox name belongs to ('' when not one)."""
    raw = str(name or "")
    base = _ARCHIVE_RUN_SUFFIX_RE.sub("", raw)
    return base if base and base != raw else ""


def seed_evidence_stage_names(name: str) -> list:
    """Candidate `reports/seed_evidence/<stage>.json` names for a sandbox.

    An archived failed attempt (`runs/<run>_tryN_failed/`) inherits the
    lookup snapshot captured for its live run (and a copied sidecar under its
    own name is tried first), so lookup pin checks resolve from archives too.
    """
    raw = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(name or "stage"))
    base = archived_run_base_name(raw)
    out = [raw] if raw else []
    if base and base not in out:
        out.append(base)
    return out


def _cover_letter_row(lines: list, doc: str, limits: dict = None, profile=None) -> dict:
    """One M19 row for a cover letter's PERSUADING part (a user preference).

    The configured venue profile states no official cover-letter word limit, so
    the profile's range is the master prompt's own preference and is reported as
    such. The persuading part excludes the salutation, the signature block and
    the required disclosure lines (manuscript metadata, related manuscripts,
    reviewer suggestions, ...).
    """
    limits = limits or length_limits()
    prof = _as_profile(profile)
    cover = limits["cover letter"]
    pref_min, pref_max = cover.get("min"), cover.get("max")
    start = 0
    for i, raw in enumerate(lines[:12]):
        if LENGTH_COVER_SALUTATION_RE.match((raw or "").strip()):
            start = i + 1
            break
    end = len(lines)
    for i in range(start, len(lines)):
        if LENGTH_COVER_CLOSING_RE.match((lines[i] or "").strip()):
            end = i
            break
    body = []
    _in_reviewer_block = False
    for ln in lines[start:end]:
        _stripped = (ln or "").strip()
        if not _stripped:
            _in_reviewer_block = False
            continue
        if LENGTH_COVER_REVIEWER_BLOCK_RE.match(_stripped):
            _in_reviewer_block = True
            continue
        if _in_reviewer_block and re.match(
                r"^(?:\(?\d+[.)]\]?|[-*\u2022])\s+\S", _stripped):
            continue
        _in_reviewer_block = False
        if LENGTH_COVER_DISCLOSURE_RE.match(_stripped):
            continue
        body.append(ln)
    words = count_words(" ".join(body))
    # The letter's TOTAL content is the operator's cap: every line counts
    # (salutation, body, disclosures and signature), unlike the persuading-part
    # preference above.
    total_words = count_words(" ".join(lines))
    total_max = cover.get("total_max")
    over_total = total_max is not None and total_words > total_max
    within = ((pref_min is None or words >= pref_min)
              and (pref_max is None or words <= pref_max))
    pref_text = _cover_bound_text(pref_min, pref_max)
    if pref_min is not None and pref_max is not None:
        pref_clause = (f"; the {pref_min}-{pref_max} range is the user's preference, not "
                       f"{_indefinite(prof.short)} limit")
    elif pref_text:
        pref_clause = (f"; the user's preference is {pref_text}, not "
                       f"{_indefinite(prof.short)} limit")
    else:
        pref_clause = "; this venue profile configures no cover-letter preference"
    return {"document": doc, "section": "cover letter", "words": words,
            "total_words": total_words, "total_max": total_max,
            "relaxation": None, "cap": None,
            "min": pref_min, "max": pref_max,
            "within_preference": within,
            # `over_limit` is the TOTAL-content cap only: the 300-500
            # persuading range is a preference, not a venue cap, and marking it
            # over_limit made `decide` warn about a "relaxed caps (cap None)"
            # breach for a merely long letter.
            "over_limit": over_total,
            "over_total_cap": over_total,
            "over_preference": pref_max is not None and words > pref_max,
            "under_preference": pref_min is not None and words < pref_min,
            "source": cover.get("source") or "",
            "note": (f"persuading part only (salutation, signature and required disclosures "
                     f"excluded)"
                     + pref_clause
                     + (f"; TOTAL content {total_words} words against the operator's "
                        f"{total_max}-word cap" if total_max is not None else ""))}


def scan_single_cell_citation_mismatch(root: Path, texts=None, limit: int = 8) -> list:
    """PKG-23: a single-cell claim cited to a bulk genome ASSEMBLY.

    Narrow on purpose: the sentence must say "single-cell", the citation number
    must resolve to an entry whose title is an assembly/complete-sequence paper,
    and that title must not itself be single-cell. (CopyNumBench cited Nurk et
    al., the bulk CHM13 assembly, for "single-cell telomere-to-telomere
    co-sequencing with other omics".)
    """
    root = Path(root)
    docs = _package_document_texts(root, texts)
    gap_rows = list(_document_read_gap_rows(docs, "PKG-23", limit))
    extra_gaps = []
    findings = []

    def add_gap(row):
        if len(extra_gaps) < limit:
            extra_gaps.append(row)

    def add_finding(row):
        findings.append(row)
        return len(findings) >= limit

    for rel, paras, _text in docs:
        if package_document_role(rel) != "main":
            continue
        if Path(rel).suffix.lower() != ".docx":
            add_gap({
                "rule": "PKG-23", "severity": "low", "fix": "manual",
                "advisory": True, "coverage_gap": True,
                "file": rel, "line": 1, "reference": "non-DOCX main manuscript",
                "detail": (f"{rel} is not a .docx main manuscript, so the PKG-23 "
                           f"single-cell citation-numbering check was NOT run on it; "
                           f"verify its single-cell citations by hand or ship the "
                           f"document in DOCX form")})
            continue
        refs = _numbered_reference_titles(paras)
        if not refs:
            # A references heading whose entries could not be parsed (an
            # author-year list, or an unsupported marker shape) leaves the whole
            # numbered-citation class UNCHECKED. `continue` used to hide that
            # (F075); record the gap so the run does not read as clean.
            if any(REF_HEADING_RE.match(p or "") for p in paras):
                add_gap({
                    "rule": "PKG-23", "severity": "low", "fix": "manual",
                    "advisory": True, "coverage_gap": True,
                    "file": rel, "line": 1, "reference": "reference list",
                    "detail": ("a references heading is present but no numbered "
                               "reference entry could be parsed, so the "
                               "citation-numbering class was NOT checked in this "
                               "document; verify the numbering by hand or record the "
                               "list in a supported numbered form")})
            continue
        for s in _sentences("\n".join(paras)):
            if not SINGLE_CELL_RE.search(s):
                continue
            cited = []
            for m in INLINE_CITATION_RE.finditer(s):
                if m.group(1).lower() in CITATION_LABEL_WORDS:
                    continue
                cited.append(int(m.group(2)))
            # A bracket citation is a real one whether or not the document also
            # glues numbers to words; keep both forms, each number once (F97).
            cited.extend(int(m.group(1)) for m in BRACKET_CITATION_RE.finditer(s))
            for num in dict.fromkeys(cited):
                title = refs.get(num, "")
                if not title or SINGLE_CELL_RE.search(title):
                    continue
                if not ASSEMBLY_TITLE_RE.search(title):
                    continue
                if add_finding({
                    "rule": "PKG-23", "severity": "medium", "fix": "manual",
                    "advisory": True,
                    "file": rel, "line": 1, "reference": f"ref. {num}",
                    "detail": (f"the sentence claims single-cell capability "
                               f"(\"{s[:180]}\") but its citation resolves to a bulk genome "
                               f"assembly: ref. {num} \"{title[:180]}\". That work does not "
                               f"demonstrate the single-cell (co-sequencing) claim; cite a "
                               f"single-cell method or scope the sentence"),
                }):
                    return gap_rows + extra_gaps + findings
            # The inline citation can also be a bare superscript number after a
            # word ("omics43"); INLINE_CITATION_RE covers that form.
    return gap_rows + extra_gaps + findings

