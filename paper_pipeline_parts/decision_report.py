"""Formatting for the decision report's run metadata and integrity summary."""


def header_lines(*, generated, root, version, config_line, venue_lines, certification,
                 verdict, clean_readme_name, clean_dirname, integrity, pin_count, problems,
                 decision=None, submission=None):
    """Render the report heading and integrity section from prepared data."""
    L = []
    L.append("# Round Pipeline — Decision Report")
    L.append("")
    L.append(f"Generated: {generated}  |  pipeline root: `{root}`  |  orchestrator v{version}")
    L.append(config_line)
    for line in venue_lines:
        L.append(f"- {line}")
    if certification:
        _cert = certification
        _verdict = verdict
        _why = []
        for _key in ("blockers", "notes"):
            _part = _cert.get(_key)
            if isinstance(_part, str):
                # A hand-built/legacy record may carry ONE note as a bare
                # string; iterating it would join its characters.
                _part = [_part]
            if _part:
                _why.extend(_part)
        # Blockers and notes are independent: a non-empty blocker list must not
        # hide the recorded notes (named gaps, anonymity warnings).

        if not _why:
            # "every gate passed" is a CERTIFIED verdict, never a fallback for a
            # provisional/not-certified one with no recorded reason.
            if _cert.get("certified"):
                _why = ["every gate passed"]
            elif _cert.get("provisional") or _cert.get("auto_promoted"):
                _why = ["no blockers were recorded, but the answer is provisional, not a "
                        "certified panel result"]
            else:
                _why = ["no blockers were recorded, but the decision is not certified"]
        L.append("")
        # Two axes, two lines (2026-12-13): `Decision` is the verdict on the
        # process (panel complete, champion re-derived, evidence unchanged);
        # `Submission` is the verdict on the package. `CERTIFIED` is retired.
        _decision = decision if decision is not None else _verdict
        L.append(f"**Decision: {_decision}.** " + "; ".join(str(x) for x in _why))
        if submission:
            L.append(f"**Submission: {submission}.**")
        _cv_raw = _cert.get("clean_version")
        _cv = _cv_raw if isinstance(_cv_raw, dict) else {}
        if _cv.get("published"):
            L.append(f"- `{clean_dirname}/`: published by this decision "
                     f"({_cv.get('status') or _verdict.lower()}); status in "
                     f"`{_cv.get('readme') or clean_readme_name}`")
        elif _cv.get("action") == "unchanged":
            # The copy was already there and byte-identical: this invocation
            # built nothing, so the line must not claim it did (F44).
            L.append(f"- `{clean_dirname}/`: left unchanged from an earlier decision "
                     f"({_cv.get('status') or _verdict.lower()}); status in "
                     f"`{_cv.get('readme') or clean_readme_name}`")
        else:
            L.append(f"- `{clean_dirname}/`: NOT (re)built by this decision"
                     + (f" -- {_cv['skipped_reason']}" if _cv.get("skipped_reason") else "")
                     + f" (status still recorded in `{clean_readme_name}`)")
    L.append("")
    L.append("## 0. Integrity")
    L.append("")
    if integrity.get("hash_checks") == "skipped":
        # The same line said 'not verified (--skip-hash)' in its detail while the
        # status word claimed 'ok'. A skipped check is neither ok nor CHANGED.
        L.append(f"- pristine original: not verified (--skip-hash) "
                 f"({integrity.get('pristine_detail') or 'digest recorded, not checked'})")
        L.append(f"- pinned champion chain: not verified (--skip-hash) "
                 f"({pin_count} pinned version(s))")
    else:
        L.append(f"- pristine original: {'ok' if integrity['pristine_ok'] else 'CHANGED'} "
                 f"({integrity['pristine_detail']})")
        L.append(f"- pinned champion chain: "
                 f"{'ok' if not integrity['pinned_errors'] else 'CHANGED'} "
                 f"({pin_count} pinned version(s))")
    for e in integrity["pinned_errors"]:
        L.append(f"  - {e}")
    if integrity.get("evidence_not_verifiable"):
        L.append(f"- evidence NOT verifiable for {len(integrity['evidence_not_verifiable'])} "
                 f"run(s): their sandboxes are missing (pruned or removed by hand), so the "
                 f"decision rests on the recorded manifests alone")
        for e in integrity["evidence_not_verifiable"][:8]:
            L.append(f"  - {e}")
    if integrity.get("recovery"):
        L.append(f"- orchestrator RECOVERY: {len(integrity['recovery'])} run(s) dropped base "
                 f"file(s) that were restored mechanically (advisory; the judged package is "
                 f"complete, and this never changes a score)")
        for rec in integrity["recovery"][:8]:
            L.append(f"  - {rec['run']} ({rec['version']}): {rec['count']} restored file(s)"
                     + (f", e.g. {', '.join(rec['files'][:3])}" if rec.get("files") else ""))
    if integrity.get("visual_not_verified"):
        L.append(f"- visual verification INCOMPLETE in {len(integrity['visual_not_verified'])} "
                 f"run(s) (a renderer was unavailable or the agent recorded 'not visually "
                 f"verified'); the author must complete those pages: "
                 + ", ".join(integrity["visual_not_verified"][:8]))
    if problems:
        L.append("")
        L.append("**Problems found while recomputing the decision (the stored chain is NOT "
                 "re-derived silently):**")
        L.append("")
        for p in problems:
            L.append(f"- {p}")
    L.append("")
    return L
