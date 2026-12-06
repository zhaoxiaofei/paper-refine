# -*- coding: utf-8 -*-
# Part 29/30 of the pipeline -- executed by the loader, in order, in the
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


def final_clean_readme_text(ctx: Ctx, certification: dict, final: dict,
                            final_clean: dict) -> str:
    """The SIBLING status document that always accompanies final-clean-version_<root>/.

    The verdict, the blockers, the champion identity and the package digests --
    written next to the directory, never inside it (anything inside would become
    manuscript content in the next run).
    """
    cert = certification or {}
    fc = final_clean or {}
    verdict = certification_label(cert)
    pin = final.get("pin") or {}
    stored = final.get("stored") or {}
    _pub = final_clean_dirname(ctx.root)
    L = [f"# {_pub} — status", ""]
    L.append(f"Generated: {utcnow()}  |  pipeline root: `{ctx.root}`  |  "
             f"orchestrator v{VERSION}")
    L.append("")
    L.append(f"**Certification: {verdict}.**")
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
        L.append("- blockers (why the decision is not certified):")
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
        _zip = fc.get("zip") or {}
        if _zip.get("ok") and _zip.get("path"):
            L.append(f"- the same package is compressed at `{_zip['path']}` "
                     f"({_zip.get('files', '?')} file(s), {_zip.get('bytes', '?')} bytes); "
                     f"the directory is kept in place.")
        elif _zip.get("path") and not _zip.get("ok"):
            L.append(f"- NO package archive was written ({_zip.get('error') or 'unknown error'})"
                     f"; the directory is kept in place.")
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
        _pub_rule = "publication preserves the scored digest"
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
        L.append(f"- the SUBMITTED SET is the filename-prefix set: file names starting "
                 f"with `{decl.get('prefix') or SUBMISSION_FILE_PREFIX}` "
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
    if ref_strip.get("remaining"):
        L.append("")
        L.append(f"**{len(ref_strip['remaining'])} dangling reference(s) could NOT be removed "
                 f"mechanically (PKG-2) -- a structural file or a sentence carrying a live "
                 f"citation field; the author must repair them:**")
        for r in ref_strip["remaining"][:12]:
            L.append(f"  - `{r.get('file')}` line {r.get('line')}: `{r.get('reference')}`")
    # REV-1/REV-2: the champion's OWN open items (2026-10-15). This block is the
    # reason the readme exists: a CERTIFIED verdict answers "did the process
    # hold?", never "is anything left for the author". Without it the readme said
    # "submission-ready" while the revision had handed the author 7-9 items --
    # and the only pointer to them was a path inside the run's sandbox.
    oi = (fc.get("open_items") or {})
    oi_items = list(oi.get("items") or [])
    oi_dropped = list(oi.get("discarded") or [])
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
        L.append("")
        L.append(f"**Submission readiness: NOT READY -- {len(_blocking)} package-level "
                 f"finding(s) above (including every open review item the champion's own "
                 f"revision handed to the author) must be resolved (or explicitly waived) "
                 f"before this package "
                 f"is uploaded.** The pipeline fixed everything it can fix offline (Zotero "
                 f"numbering/bibliography, reference-entry facts, formatting); the remaining "
                 f"items are listed here and in `reports/decision.json` "
                 f"(`readiness.findings`). `decide --require-ready` turns them into blockers.")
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
    try:
        return {p.name for p in Path(path).iterdir() if p.is_file()}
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
