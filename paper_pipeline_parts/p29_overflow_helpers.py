# -*- coding: utf-8 -*-
# Part 29/30 of the pipeline -- executed by the loader, in order, in the
# loader's own module globals (later parts may call names defined here at run
# time). Helpers split out of p04/p06/p12 to keep every part under the
# repository's 10,000-line limit; behaviour is unchanged.
from __future__ import annotations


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
    r"(?im)^(#{1,6})\s*(?:\d+[.)]\s*)?summary(?:\s+note)?\s*$")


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
    findings = (fj.get("findings") if isinstance(fj, dict) else None) or []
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
    `final-clean-version_*` on disk. Returning 0 without touching them let
    `status` print the old CERTIFIED verdict beside the new revision mode.
    Nothing is deleted: the artifacts move under `_superseded/`.
    """
    paths = []
    for name in ("decision.json", "DECISION_REPORT.md", "raw_scores.csv"):
        p = ctx.reports_dir / name
        if p.exists() or p.is_symlink():
            paths.append(p)
    paths.extend(sorted(ctx.root.glob(FINAL_CLEAN_DIRNAME + "*")))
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
    return ("per-version (see `scores_per_version_by_version`)"
            if count is None else str(count))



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
    return (rec.get("last_error") or "; ".join(warnings))[:60]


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


