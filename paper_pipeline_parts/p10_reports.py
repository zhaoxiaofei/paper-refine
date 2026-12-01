# -*- coding: utf-8 -*-
# Part 10/29 of the pipeline -- executed by the
# loader, in order, in the loader's own module globals. Imports and names
# defined by earlier parts are therefore in scope exactly as they were in
# the single-file source.
from __future__ import annotations

import csv
import io
import re
import statistics

# =====================================================================
# REPORTS / STATUS
# =====================================================================

# `write_text_atomic` is defined ONCE, in p04_utils. The parts are executed in
# order into one module namespace, so a second definition here (the old
# `write_text_atomic(path, text)` with no `encoding=` argument and no Path
# conversion) silently shadowed the tested p04 implementation for every caller
# (F16). Do not add a duplicate in this part.

def _tbl(rows: list, header: list) -> str:
    rows = [[str(c) for c in r] for r in rows]
    header = [str(h) for h in header]
    widths = [max(len(r[i]) for r in [header] + rows) for i in range(len(header))]
    sep = "-+-".join("-" * w for w in widths)
    lines = [" | ".join(h.ljust(w) for h, w in zip(header, widths)), sep]
    lines += [" | ".join(r[i].ljust(w) for i, w in enumerate(widths)) for r in rows]
    return "\n".join(lines)


def _ledger_cell(items) -> str:
    """One CSV cell for a comparison's ledger side ('tier/severity: evidence')."""
    if not isinstance(items, list):
        return ""
    parts = []
    for it in items:
        if not isinstance(it, dict):
            continue
        tier = str(it.get("tier") or "?").strip()
        sev = str(it.get("severity") or "?").strip()
        ev = " ".join(str(it.get("evidence") or "").split())
        parts.append(f"{tier}/{sev}: {ev[:120]}")
    return " | ".join(parts)


def write_raw_scores(ctx: Ctx, rounds_data: list) -> Path:
    """Every directed score, exactly as collected (audit trail)."""
    p = ctx.reports_dir / "raw_scores.csv"
    rows = []
    for rd in rounds_data:
        for rec in ctx.runs(kind="judge", round_no=rd["round"]):
            sj = rec.get("scores") or {}
            lm = rec.get("label_map") or {}
            for comp in sj.get("comparisons") or []:
                if not isinstance(comp, dict):
                    continue
                label = comp.get("opponent_label")
                rows.append({"round": rd["round"], "judge_run": rec["id"],
                             "judge_index": rec.get("judge_index"),
                             "target_id": rec.get("target_id"),
                             "opponent_label": label,
                             "opponent_id": lm.get(_norm_opponent_label(label)),
                             "score": comp.get("score"),
                             # Judge contract v2: the graded basis and the ledger
                             # behind the integer, kept in the audit trail so the
                             # calibration of every score is inspectable.
                             "basis": comp.get("basis"),
                             "resolved": _ledger_cell(comp.get("resolved")),
                             "introduced": _ledger_cell(comp.get("introduced")),
                             # str() on purpose: agent-written JSON is revived by
                             # read_json, so a literal "Infinity" note would come
                             # back as a float and break slicing.
                             "reason": (str(comp.get("reason")) if comp.get("reason")
                                        else "")[:200]})
    fields = ["round", "judge_run", "judge_index", "target_id", "opponent_label",
              "opponent_id", "score", "basis", "resolved", "introduced", "reason"]
    return write_csv_atomic(p, fields, rows)


# The columns of a round's own raw-score file. The first block is the FLAT LIST
# every statistic is computed from (`member` + `credited`), the second the sheet
# the entry came from (the same provenance the whole-pipeline raw_scores.csv
# keeps), so a reader can recompute the median/mean AND see which session moved
# them.
ROUND_RAW_SCORE_FIELDS = ("round", "member", "credited", "direction", "opponent_id",
                          "opponent_label", "source_judge_run", "source_judge_index",
                          "sheet_target", "score_as_written", "basis", "resolved",
                          "introduced", "reason", "member_n", "member_median",
                          "member_mean")


def write_round_raw_scores(ctx: Ctx, r: int, agg: dict = None, name: str = None) -> Path:
    """`reports/round<r>_raw_scores.csv`: the exact flat lists behind median/mean.

    ONE row per directed score in the member's own frame:

      * `direction = own`      the member's own judge session scored it against
                               `opponent_id`; `credited` is that integer;
      * `direction = received` another member's session scored THAT member against
                               this one; the entry in this member's list is the
                               negation, so `credited = -score_as_written`. Here
                               `opponent_id` is the SOURCE sheet's target, so
                               `opponent_label` names that target
                               (`sheet_target`), never the label the source sheet
                               used for this member: copying the latter made the
                               (opponent_id, opponent_label) pair identify a
                               different version (F166).

    `member_n` / `member_median` / `member_mean` repeat the RECORDED statistic for
    the member on every one of its rows, so the file answers "why do the median
    and the mean disagree?" without a join: the two statistics are computed from
    exactly the `credited` column of the rows below them. `run` writes this as soon
    as a round is aggregated (decided or not -- an incomplete panel's scores are
    just as inspectable) and `decide` back-fills any round that predates the file.
    """
    r = int(r)
    if agg is None:
        field = [str(v) for v in (ctx.round_rec(r).get("field") or [])]
        agg = aggregate_round(ctx, r, field) if field else {"score_rows": [], "stats": {},
                                                            "field": []}
    stats = agg.get("stats") or {}
    order = {str(v): i for i, v in enumerate(agg.get("field") or [])}
    rows = []
    for row in agg.get("score_rows") or []:
        st = stats.get(row["member"]) or {}
        out = dict(row)
        if str(out.get("direction") or "") == "received":
            # The row's opponent is the SOURCE sheet's target; in that sheet the
            # target is identified by its version id, not by an issued label.
            # Copying the sheet's `opponent_label` here named this row's MEMBER,
            # so (opponent_id, opponent_label) pointed at a different version
            # (F166). Only relabel when the two columns really are the same
            # version, so a hand-built row is never rewritten on a guess.
            _target = str(out.get("sheet_target") or "")
            if _target and _target == str(out.get("opponent_id") or ""):
                out["opponent_label"] = _target
        out["member_n"] = st.get("n")
        out["member_median"] = st.get("median")
        # The docstring promises the RECORDED statistic, and the ranking
        # compared aggregate_round's unrounded fmean; rounding to 6 dp made the
        # file unable to reproduce that value (F137).
        out["member_mean"] = (st["mean"]
                              if isinstance(st.get("mean"), (int, float)) else None)
        rows.append(out)
    rows.sort(key=lambda x: (order.get(str(x["member"]), 10 ** 6), str(x["member"]),
                             str(x["direction"]) != "own", str(x["source_judge_run"] or ""),
                             str(x["opponent_id"] or "")))
    # `name` lets the diagnostic LLM defect audit write its TP-only counterpart
    # (`round<r>_auditedTP_raw_scores.csv`) with the same writer; the default
    # keeps every existing caller byte-identical.
    p = ctx.reports_dir / (name or f"round{r}_raw_scores.csv")
    return write_csv_atomic(p, ROUND_RAW_SCORE_FIELDS, rows)


# The columns of a round's issue-census file: ONE row per (version, tier,
# severity), so a chain of runs concatenates into a trend table without parsing
# the report. `own`/`peer` keep the two ledger sources apart (see
# build_issue_census), `per_session` is the field-size-stable rate, and `run` is
# the pipeline root's name so rows from several runs can be told apart.
ISSUE_CENSUS_FIELDS = ("run", "round", "version", "tier", "severity", "own", "peer",
                       "total", "per_session",
                       # The counts are per-session mentions; the rates divide them
                       # by the opportunities (no cross-session matching).
                       "own_rate", "peer_rate",
                       # `own`/`peer` are the EFFECTIVE counts. With the opt-in
                       # `dedup_mode` "location" the *_raw columns are what the
                       # sheets filed and *_merged how many rows were merged
                       # away; both equal their effective counterparts when off.
                       "raw_own", "raw_peer", "merged_own", "merged_peer",
                       "dedup_mode",
                       "own_sessions", "peer_sessions", "own_opps", "peer_opps",
                       "sessions_expected")


def issue_census_rows(ctx: Ctx, r: int, agg: dict) -> list:
    """The flat (version, tier, severity) rows of one round's issue census."""
    rows = []
    run = ctx.root.name
    order = {str(v): i for i, v in enumerate(agg.get("field") or [])}
    for vid, c in (agg.get("issue_census") or {}).items():
        for tier in BASIS_TIERS:
            t = (c.get("tiers") or {}).get(tier) or {}
            for sev in SEVERITIES:
                s = (t.get("severities") or {}).get(sev) or {}
                rows.append({"run": run, "round": int(r), "version": vid, "tier": tier,
                             "severity": sev, "own": int(s.get("own") or 0),
                             "peer": int(s.get("peer") or 0),
                             "total": int(s.get("total") or 0),
                             "per_session": s.get("per_session"),
                             "own_rate": s.get("own_rate"),
                             "peer_rate": s.get("peer_rate"),
                             "raw_own": int(s.get("raw_own") or 0),
                             "raw_peer": int(s.get("raw_peer") or 0),
                             "merged_own": int(s.get("merged_own") or 0),
                             "merged_peer": int(s.get("merged_peer") or 0),
                             "dedup_mode": c.get("dedup_mode") or "off",
                             "own_sessions": c.get("own_sessions"),
                             "peer_sessions": c.get("peer_sessions"),
                             "own_opps": c.get("own_opps"),
                             "peer_opps": c.get("peer_opps"),
                             "sessions_expected": c.get("sessions_expected")})
    rows.sort(key=lambda x: (order.get(str(x["version"]), 10 ** 6), str(x["version"]),
                             BASIS_TIERS.index(x["tier"]), SEVERITIES.index(x["severity"])))
    return rows


def write_round_issue_census(ctx: Ctx, r: int, agg: dict = None,
                             name: str = None) -> Path:
    """`reports/round<r>_issue_census.csv`: issues per version, tier and severity.

    It answers "how many issues of each tier does each version carry, and who
    found them (own sweep vs peer comparison)" -- the number a chain of runs
    compares across rounds. The selection's LEADING comparator reads the reported
    per-source counts through the two sibling files this module also writes:
    `round<r>_issue_matrix.csv` (each severity_tier_category cell) and
    `round<r>_issue_cumulative.csv` (their prefix sums).
    ONE row per (version, tier, severity), zeros included, so the file's shape
    is stable across rounds and runs even when a round's sheets carry no ledger
    rows.
    """
    r, agg = _issue_file_agg(ctx, r, agg)
    p = ctx.reports_dir / (name or f"round{r}_issue_census.csv")
    return write_csv_atomic(p, ISSUE_CENSUS_FIELDS, issue_census_rows(ctx, r, agg))


def _issue_file_agg(ctx: Ctx, r: int, agg: dict = None) -> tuple:
    """(round, aggregation) for the census/matrix/cumulative writers."""
    r = int(r)
    if agg is None:
        rec = ctx.round_rec(r)
        field = [str(v) for v in (rec.get("field") or [])]
        # Re-aggregate with the mode the round was DECIDED with, not today's
        # config: a `--dedup-mode location` round back-filled here must produce
        # the same census/dedup audit its decision read (F166). A legacy round
        # that predates the record was decided with the historical default
        # (`off`); passing None made `aggregate_round` read the LIVE config, so
        # changing today's mode re-aggregated a past round under it (F035).
        agg = (aggregate_round(ctx, r, field, dedup=rec.get("dedup_mode") or "off")
               if field else {"issue_census": {}, "field": []})
    return r, agg


# The columns of the round's DEFECT LIST (the census's long form): one row per
# defect mention the panel filed, carrying the meta an operator asks about
# per defect -- the version it belongs to, who found it (own sweep vs peer
# comparison), the sheet it came from and the target/opponent of that
# comparison, the frozen check id, the defect class (`tier`), the severity rung,
# and the sheet's own evidence sentence as the verbal description. `counted`
# separates the mentions the census counted (`yes`) from the ones the OPT-IN
# `dedup_mode` "location" merged into an earlier row (`no`, with `merged_into`
# naming the kept row's session), so the two files stay consistent.
DEFECT_LIST_FIELDS = ("run", "round", "defect_id", "version", "source", "side",
                      "target_version", "peer_version", "session", "judge_index",
                      "check", "tier", "severity", "evidence",
                      "dedup_mode", "counted", "merged_into",
                      "comparison_score", "comparison_basis")


def defect_list_rows(ctx: Ctx, r: int, agg: dict) -> list:
    """The flat rows of one round's defect list (see DEFECT_LIST_FIELDS)."""
    rows = agg.get("issue_rows")
    if rows is None:
        # A round aggregated by a pipeline OLDER than this report carries no
        # row list; re-deriving it from the round's judge sheets (the same
        # observations the census uses) keeps the file available for it.
        rows = _defect_rows_by_reaggregation(ctx, r)
    field_order = {str(v): i for i, v in enumerate(agg.get("field") or [])}
    session_index = {}
    for rec in ctx.runs(kind="judge", round_no=int(r)):
        session_index[str(rec.get("id"))] = rec.get("judge_index")
    out = []
    for i, row in enumerate(rows, 1):
        out.append({
            "run": ctx.root.name, "round": int(r),
            "defect_id": f"r{int(r)}-D{i:04d}",
            "version": row.get("version"), "source": row.get("source"),
            "side": row.get("side"), "target_version": row.get("target_version"),
            "peer_version": row.get("peer_version"),
            "session": row.get("session"),
            "judge_index": session_index.get(str(row.get("session"))),
            "check": row.get("check"), "tier": row.get("tier"),
            "severity": row.get("severity"), "evidence": row.get("evidence"),
            "dedup_mode": row.get("dedup_mode"),
            "counted": row.get("counted"), "merged_into": row.get("merged_into"),
            "comparison_score": row.get("comparison_score"),
            "comparison_basis": row.get("comparison_basis")})
    out.sort(key=lambda x: (field_order.get(str(x["version"]), 10 ** 6),
                            str(x["version"]),
                            -SEVERITIES.index(str(x["severity"]))
                            if str(x["severity"]) in SEVERITIES else 0,
                            BASIS_TIERS.index(str(x["tier"]))
                            if str(x["tier"]) in BASIS_TIERS else len(BASIS_TIERS),
                            str(x["target_version"]), str(x["peer_version"]),
                            str(x["session"])))
    for i, row in enumerate(out, 1):
        row["defect_id"] = f"r{int(r)}-D{i:04d}"
    return out


def _defect_rows_by_reaggregation(ctx: Ctx, r: int) -> list:
    """Re-derive one round's defect rows from its judge sheets (never invents)."""
    rec = ctx.round_rec(int(r))
    field = [str(v) for v in (rec.get("field") or [])]
    if not field:
        return []
    # The defect list is the census's long form, so it must re-aggregate under
    # the SAME historical mode: a legacy round (no recorded dedup_mode) was
    # decided with the documented default "off", never today's live config
    # (F035).
    return list(aggregate_round(ctx, int(r), field,
                                dedup=rec.get("dedup_mode") or "off").get("issue_rows") or [])


def write_round_defects(ctx: Ctx, r: int, agg: dict = None, name: str = None) -> Path:
    """`reports/round<r>_defects.csv`: EVERY defect the round's panel filed.

    The issue census answers "how many issues of each class does each version
    still carry"; this file answers "WHICH ones, on which version, found against
    which comparison, and what does the sheet say about it" -- one row per
    defect mention, with the version it is attributed to, its source (own/peer),
    the comparison's target and opponent, the frozen check id, the defect class
    (`tier`), the severity rung, and the sheet's own evidence sentence as the
    verbal description. `counted`/`merged_into` keep the file consistent with
    the census under the OPT-IN `dedup_mode` "location". Rows are ordered by the
    version (field order), then severity (fatal first), then defect class in the
    scoring priority order.
    """
    r, agg = _issue_file_agg(ctx, r, agg)
    rows = defect_list_rows(ctx, r, agg)
    p = ctx.reports_dir / (name or f"round{r}_defects.csv")
    return write_csv_atomic(p, DEFECT_LIST_FIELDS, rows)


def archive_review_outputs(ctx: Ctx, r: int) -> Path:
    """Copy a round's review deliverables into reports/round<r>_review/.

    The next round's reviewer gets them as its carry-over reference, and the
    operator keeps the frozen finding list even after the sandbox is pruned.
    Archive independent outputs even when one copy fails. Surface any loss to
    the round record so a later review can identify missing prerequisites.

    Under a `--review-split` round the MERGED finding list and the whole
    discovery round live in part B (`merge_review_parts` writes them there), so
    B is the archive source when it exists: reading only part A dropped every
    `X-*` finding and every `M37+` proposal from the next round's
    `prior_round/`, which made the convergence gate vacuous.
    """
    dst = ctx.reports_dir / f"round{int(r)}_review"
    failures = []
    audit = review_audit_run(ctx, r)
    if audit is not None and audit.get("status") == "done":
        observations = ctx.sandbox_of(audit) / "audit" / "UNRESOLVED.md"
        if observations.is_file() and not observations.is_symlink():
            try:
                dst.mkdir(parents=True, exist_ok=True)
                write_text_atomic(dst / "audit_observations.md",
                                  observations.read_text(encoding="utf-8"))
            except (OSError, UnicodeError) as exc:
                failures.append(f"audit observations: {exc}")
    rec = ctx.run(rid_guided_review(r)) if guided_review_enabled(ctx) else None
    sb = ctx.sandbox_of(rec) if rec is not None else None
    b_sb = None
    if rec is not None:
        try:
            if review_split_of(ctx) != "off":
                rec_b = ctx.run(rid_guided_review_b(r))
                b_sb = ctx.sandbox_of(rec_b) if rec_b is not None else None
        except Exception:                                        # noqa: BLE001
            b_sb = None

        def _src(rel: str) -> Path:
            if b_sb is not None and (b_sb / rel).is_file():
                return b_sb / rel
            return sb / rel

        mapping = ((FINDINGS_REL, "findings.json"),
                   (FINDINGS_MD_REL, "findings.md"),
                   ("guided_review/round2/findings_extra.json", "findings_extra.json"),
                   ("guided_review/round2/findings_extra.md", "findings_extra.md"),
                   ("guided_review/round2/new_sweeps.md", "new_sweeps.md"),
                   ("guided_review/round2/round2_summary.md", "round2_summary.md"))
        for rel, name in mapping:
            p = _src(rel)
            # A FILE symlink is not a review deliverable: `copy2` would archive
            # the link target's bytes (outside content) as the round's frozen
            # finding list (F50/F51).
            if not p.is_file() or p.is_symlink():
                continue
            try:
                dst.mkdir(parents=True, exist_ok=True)
                if name == "findings_extra.json":
                    # Archive the MERGED list (the review's X-* rows plus the probe
                    # session's X-9xx rows), exactly as every downstream copy holds
                    # it. The next round's prior_round/ copy and its reconciliation
                    # gate then cover probe findings with no extra machinery -- a
                    # defect the probe found cannot vanish between rounds.
                    base = read_json(p, revive=False, lenient=True)
                    if isinstance(base, list):
                        # A list-form source is still the review's rows: normalize
                        # it so the merge KEEPS them instead of replacing the
                        # file with a probe-only document.
                        base = {"findings": [x for x in base if isinstance(x, dict)]}
                    elif not isinstance(base, dict):
                        base = None
                    merged, _rows, _remap = (
                        cold_start_merged_review_doc(ctx, r, base)
                        if base is not None else (None, [], {}))
                    if merged is not None:
                        write_json_atomic(dst / name, merged)
                        continue
                shutil.copy2(p, dst / name)
            except OSError as exc:
                failures.append(f"{p}: {exc}")
    # `--no-guided-review`: there is no guided-review sandbox, but the round's
    # frozen list is still the synthesized view the auditor/revisers read. Write
    # it where `review_findings_rows()` looks, or the archive (and the
    # decision report's finding list) silently loses every X-9xx row (F03).
    if frozen_review_is_synthesized(ctx):
        try:
            dst.mkdir(parents=True, exist_ok=True)
            _gap = (BOTH_REVIEWS_OFF_GAP if cold_start_review_of(ctx) == "off"
                    else GUIDED_REVIEW_GAP)
            write_json_atomic(dst / "findings.json", _frozen_review_doc(r, _gap))
            write_json_atomic(dst / "findings_extra.json",
                              {"findings": list(cold_start_findings_rows(ctx, r) or []),
                               "source": "cold_start_review", "guided_review": "off",
                               "named_gap": _gap})
        except OSError as exc:
            failures.append(f"synthesized review: {exc}")
    # The COLD-START REVIEW session's deliverables are archived beside the review's, so a
    # pruned root can still re-seed the same frozen list (`findings_cold_start_review.json`)
    # and the operator keeps the reproduction record with the round's review.
    cold_start_rec = ctx.run(rid_cold_start_review(r))
    if cold_start_rec is not None and str(cold_start_rec.get("status") or "") == "done":
        psb = ctx.sandbox_of(cold_start_rec)
        for rel, name in ((COLD_START_FINDINGS_REL, "findings_cold_start_review.json"),
                          (COLD_START_FINDINGS_MD_REL, "findings_cold_start_review.md"),
                          (COLD_START_COVERAGE_REL, "cold_start_coverage.md"),
                          (COLD_START_REPRO_REL, "cold_start_reproduction.md")):
            p = psb / rel
            if not p.is_file() or p.is_symlink():
                continue
            try:
                dst.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dst / name)
            except OSError as exc:
                failures.append(f"{p}: {exc}")
    # A concern-scoped round's producer is the CONCERNS run: archive the ledger
    # and its coverage beside the review deliverables, so a pruned root keeps
    # the round's finding source (F03).
    if journal_is_scoped(ctx):
        con = ctx.run(rid_concerns(r))
        if con is not None and str(con.get("status") or "") == "done":
            csrc = ctx.sandbox_of(con) / "concerns"
            if csrc.is_dir():
                for p in sorted(csrc.iterdir()):
                    if not p.is_file() or p.is_symlink():
                        continue
                    try:
                        dst.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(p, dst / p.name)
                    except OSError as exc:
                        failures.append(f"{p}: {exc}")
    # The CSV export of the same findings rides beside the archive (one row per
    # finding, with the review's own evidence/explanation as the verbal
    # description), so an operator gets the round's defect list without parsing
    # JSON. Best-effort, like the archive itself.
    try:
        if any((dst / name).is_file() for name, _src in REVIEW_FINDINGS_SOURCES):
            write_round_review_findings(ctx, r)
    except OSError as exc:
        failures.append(f"review findings export: {exc}")
    if failures:
        raise OSError("review archive incomplete: " + "; ".join(failures))
    return dst


def named_gaps(ctx: Ctx) -> list:
    """Operator-chosen gaps that must travel with the decision (Rule 10).

    `--no-revision-audit` and the both-review-off plan are explicit opt-outs,
    not silent zeroes: the decision records them and never claims the round is
    clean.
    """
    gaps = []
    if not revision_chain_enabled(ctx):
        gaps.append("post-revise chain disabled at setup (--no-revision-audit): revision "
                    "arms were accepted without the independent audit/repair/verification")
    # The PLAN's scope, not the raw config list: a recorded round's contract wins
    # over a later config edit (see round_review_scope).
    if (not journal_is_scoped(ctx) and cold_start_review_of(ctx) == "off"
            and any(round_review_scope(ctx, _r) == "formatting-writing"
                    for _r in range(1, int(ctx.rounds_count()) + 1))):
        # The polish scope narrows the round's only review to M1/M3/M6-M12/M17-M20/
        # M24/M26/J3/J5, and its postcheck requires the rest to be disposed "out of
        # scope". With no cold-start review, NOTHING examines the content/scientific
        # classes that round: rule 8 forbids that being a silent zero.
        gaps.append("review scope formatting-writing with the cold-start review off: the "
                    "content/scientific classes (M2, M4, M5, M13-M16, M21-M23, M25, M27-M36, "
                    "J1, J2, J4) and the discovery round were out of scope and no other "
                    "review source examined them")
    if (not journal_is_scoped(ctx)
            # The PLANNER's own predicates: a legacy root with no
            # `cold_start_review` key plans NO probe, so reading `cfg.get(...,
            # "on")` here recorded no gap exactly when both sources were off.
            and not guided_review_enabled(ctx)
            and cold_start_review_of(ctx) == "off"):
        gaps.append("no review source was staged (--no-guided-review --no-cold-start-review): "
                    "the round ran rewrite/integration candidates only, with no revision pipeline")
    gaps.extend(deliverable_audit_gaps(ctx))
    return gaps


def revision_verify_warnings(ctx: Ctx, round_no=None) -> list:
    """Unresolved post-repair verification reasons, for the AUTHOR to fix.

    The linear chain never loops back: these are warnings, not a failed
    attempt, and they must reach the person who can act on them. `round_no`
    restricts the report to the DECIDED round: a superseded round's warning is
    not a warning on the final package (F130).
    """
    out = []
    for rec in ctx.runs():
        if rec.get("kind") != "repair_verify":
            continue
        if round_no is not None and int(rec.get("round") or 0) != int(round_no):
            continue
        for w in (rec.get("repair_verify") or {}).get("warnings") or []:
            out.append(f"{rec.get('id')}: {w}")
    return out


# ---------------------------------------------------------------------
# Readiness / hand-off helpers
# Moved out of p12 (2026-12-01) so no maintained part exceeds the
# 10,000-line cap; they are part of the same loaded module.
# ---------------------------------------------------------------------

def submitted_filename_tokens(root: Path) -> dict:
    """{7-hex token: [submitted rel paths]} for the package's submitted set.

    The submitted set is the filename-prefix rule (`submit*` files); a legacy
    package may still declare its set with a README glob. When one is
    honoured; `.docx`/`.doc`/`.pdf` names are the files the journal receives. A
    rebuilt derived PDF must carry the package token, but a read-only PDF the
    revision did not regenerate keeps its source token -- the readiness row
    names both instead of pretending the set is uniformly named.
    """
    # `Path("")` is `.`: an empty/absent package path must return nothing, or
    # the scan walks the operator's whole CWD (the 2026-12-01 handoff test hung
    # on exactly that).
    if not str(root or "").strip():
        return {}
    root = Path(root)
    if not root.is_dir():
        return {}
    decl, is_submitted = declared_submission_filter(root)
    if not decl.get("declared"):
        # Without a declared submitted set "every carried file" is a scan
        # convention, not the journal package: a raw_data/figure PDF's old
        # token would be reported as a mixed submission that does not exist.
        return {}
    out = {}
    for p in sorted(_iter_tree_files(root)):
        if not p.is_file() or p.suffix.lower() not in (".doc", ".docx", ".pdf"):
            continue
        try:
            rel = p.relative_to(root).as_posix()
        except ValueError:
            continue
        if not is_submitted(rel):
            continue
        m = DOC_TOKEN_RE.search(p.stem)
        if m and DOCHASH_HEX7_RE.match(m.group(0)[1:]):
            tok = m.group(0)[1:]
            out.setdefault(tok, []).append(rel)
    return out


def defect_audit_failure_note(r, res) -> str:
    """The decision problem for a defect audit that produced no verdict.

    The audit never feeds the ranking, so this is a REPORTED skipped check (the
    issue census is unconfirmed), not a certification blocker.
    """
    res = res if isinstance(res, dict) else {}
    rows = res.get("rows") or res.get("unverified") or 0
    return (f"round {r}: the LLM defect audit produced no verdict "
            f"({res.get('reason') or 'no reason recorded'}); {rows} defect row(s) were "
            f"NOT independently verified (TP/FP), so the issue census is unconfirmed")


def review_finding_index(ctx: Ctx, r) -> dict:
    """{finding id: frozen finding} from the round's archived review.

    The revision ledger records the verdict and the evidence, but not the
    finding's own severity/category/location. Those are frozen in
    `reports/round<r>_review/findings.json` (+ the cold-start `findings_extra`),
    so the delivered open items must join them here instead of reporting
    `severity: None` for every author item (the 2026-12-01 run did exactly
    that).
    """
    out = {}
    try:
        rn = int(r)
    except (TypeError, ValueError):
        return out
    d = ctx.reports_dir / f"round{rn}_review"
    for name in ("findings.json", "findings_extra.json"):
        doc = read_json(d / name, revive=False, lenient=True)
        rows = (doc.get("findings") if isinstance(doc, dict) else doc) or []
        for f in rows:
            if isinstance(f, dict) and f.get("id"):
                out.setdefault(str(f["id"]), f)
    return out


def carried_repair_items(ctx: Ctx, r, champion: str, frozen: dict = None) -> list:
    """Bounded-repair plan rows the pre-repair CHAMPION still carries.

    When `a{k}` wins and `a{k}r` is the repaired arm, a row the revision audit
    confirmed (and the repair applied only to `a{k}r`) is a defect the delivered
    package still has. `collect_open_review_items` reads only the champion's own
    ledger, so that row vanished from the author list -- the 2026-12-01 champion
    shipped the confirmed `dataset` singular with no RP-002 row anywhere. The
    plan/ledger are the repair chain's own records; a missing one is skipped
    (the repair may not have run), never invented.
    """
    if not champion or is_repaired_vid(champion):
        return []
    repaired = f"{champion}r"
    if not is_repaired_vid(repaired):
        return []
    try:
        # `rid_revision_audit` is 1-based over revise arms: a2 -> j=1.
        j = int(str(champion)[1:]) - 1
    except (TypeError, ValueError):
        return []
    if j < 1:
        return []
    try:
        rn = int(r)
    except (TypeError, ValueError):
        return []
    audit_sb = ctx.runs_dir / rid_revision_audit(rn, j)
    repair_sb = ctx.runs_dir / rid_revision_repair(rn, j)
    plan = read_json(audit_sb / "revision_audit" / "REPAIR_PLAN.json",
                     revive=False, lenient=True)
    ledger = None
    for rel in (REPAIR_POST_DIR, REVISED_DIR):
        ledger = read_json(repair_sb / rel / "REPAIR_LEDGER.json",
                           revive=False, lenient=True)
        if isinstance(ledger, dict):
            break
    plan_rows = (plan.get("rows") if isinstance(plan, dict) else None) or []
    ledger_rows = (ledger.get("rows") if isinstance(ledger, dict) else None) or []
    confirmed = {str(x.get("id")) for x in ledger_rows
                 if isinstance(x, dict) and str(x.get("verdict") or "").lower() == "confirmed"}
    out = []
    for row in plan_rows:
        if not isinstance(row, dict) or str(row.get("id")) not in confirmed:
            continue
        rel = str(row.get("file") or "")
        if not rel or _repair_bookkeeping_rel(rel):
            continue
        # A repair row that edits the package's own hand-off/declaration file
        # is bookkeeping, not a manuscript fix: the author's checklist already
        # describes that work, and re-adding it as a defect would be circular.
        if rel.rsplit("/", 1)[-1].lower() in (AUTHOR_TO_COMPLETE_README.lower(),
                                             "readme.md"):
            continue
        fids = [x for x in re.split(r"[|,\s]+", str(row.get("finding") or ""))
                if re.match(r"^[FX]-\d{3}$", x or "")]
        sev = next((str((frozen or {}).get(fid, {}).get("severity") or "").strip()
                    for fid in fids if (frozen or {}).get(fid, {}).get("severity")), "")
        out.append({
            "id": str(row["id"]), "status": "manual-required",
            "check": f"confirmed repair row ({', '.join(fids) or 'no finding id'})",
            "severity": sev or None,
            "category": None, "location": rel,
            "evidence": (f"the revision audit confirmed this row and the bounded repair "
                         f"applied it only in `{repaired}`; the champion `{champion}` "
                         f"still carries the pre-repair text: "
                         f"{str(row.get('wrong') or '')!r} -> "
                         f"{str(row.get('correct') or '')!r}"
                         + (f" ({fids[0]})" if fids else "")),
        })
    return out


def write_final_manual_csv(ctx: Ctx, readme_path: Path, findings: dict = None) -> dict:
    """Write the DELIVERED CSV beside the author checklist (same rows, +2 columns).

    The checklist is the ONE classified inventory: `final_clean_version.
    author_to_complete.md` after the publisher merged the stage rows and the
    revision-ledger items (de-duplicated by finding id). This reads THAT table
    and writes the sibling CSV with the authoritative severity and the scope of
    each item, so the two files cannot describe different work. The package's
    own four-column `MANUAL_TODO.csv` stays the in-package record; this sibling
    is the delivered index and is never submitted.
    """
    readme_path = Path(readme_path)
    csv_path = ctx.root / FINAL_CLEAN_TODO_CSV_NAME
    rows = []
    problems = []
    text = read_text_bounded(readme_path) if readme_path.is_file() else None
    if text:
        rows, problems = manual_todo_rows_from_text(text)
    if not rows:
        if csv_path.is_file():
            csv_path.unlink()
        return {"path": None, "rows": 0, "problems": problems}
    out = manual_todo_csv_rows(rows, findings or {})
    write_csv_atomic(csv_path, list(MANUAL_TODO_CSV_COLUMNS), out)
    # The README must name its machine-readable twin, or an author reading the
    # checklist never learns the CSV exists.
    try:
        pointer = (f"\nThe machine-readable index of this checklist is the sibling "
                   f"`{FINAL_CLEAN_TODO_CSV_NAME}` (same `T-` ids; adds the authoritative "
                   f"`severity` and the `scope` of each item).\n")
        current = read_text_bounded(readme_path) or ""
        if FINAL_CLEAN_TODO_CSV_NAME not in current:
            with open(readme_path, "a", encoding="utf-8") as f:
                f.write(pointer)
    except OSError:
        pass
    return {"path": str(csv_path), "rows": len(out), "problems": problems}


def open_items_text(open_items: dict, limit: int = None) -> str:
    """The hand-off list as one text block (the MANUAL_STEPS file, else the rows).

    The sibling file is a STATUS document, not a console excerpt: it carries
    EVERY open item. A fixed 40-item cap silently dropped the tail while the
    header still reported the full count.
    """
    oi = open_items or {}
    if oi.get("manual_steps_text"):
        return oi["manual_steps_text"].rstrip() + "\n"
    L = []
    for it in ((oi.get("items") or [])[:limit] if limit else (oi.get("items") or [])):
        L.append(f"* {it.get('id')} [{it.get('status')}] "
                 f"{it.get('check') or ''} {it.get('severity') or ''}".rstrip())
        if it.get("location"):
            L.append(f"  *Where*: {it['location']}")
        if it.get("evidence"):
            L.append(f"  *Evidence*: {it['evidence']}")
    for it in ((oi.get("discarded") or [])[:limit] if limit else
               (oi.get("discarded") or [])):
        L.append(f"* {it.get('id')} [DISCARDED, not supported by the round's auditor] "
                 f"{it.get('check') or ''} {it.get('severity') or ''}".rstrip())
        if it.get("location"):
            L.append(f"  *Where*: {it['location']}")
        if it.get("evidence"):
            L.append(f"  *Evidence*: {it['evidence']}")
    return "\n".join(L) + ("\n" if L else "")


# ---------------------------------------------------------------------
# RAW-DATA STATISTICS RECONCILIATION (2026-12-01)
#
# `raw_data/` is authoritative, but a table STORED there can still be stale or
# computed with a different family/test. For a table whose caption states a
# two-sided Wilcoxon signed-rank test and a single pooled Holm family, the
# pipeline re-derives the p-values from the per-unit source table and reports
# any row whose stored p disagrees. The result is an AUTHOR TODO item, never an
# edit of the read-only table: the authors must verify the analysis code.
# ---------------------------------------------------------------------
STATS_RECONCILIATION_ID = "STAT-1"


def _stats_number(token):
    """A p-value cell as a float (`\\textbf{0.030}`, `$1.81\\times10^{-5}$`)."""
    text = str(token or "").strip()
    text = re.sub(r"\\textbf\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}", r"\1", text)
    text = text.replace("$", "").replace("\\!", "").strip()
    value = scientific_cell_value(text)
    if value is not None:
        return value
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _stats_midranks(values):
    order = sorted(range(len(values)), key=lambda i: abs(values[i]))
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and abs(values[order[j + 1]]) == abs(values[order[i]]):
            j += 1
        avg = (i + 1 + j + 1) / 2.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def _stats_wilcoxon_p(diffs):
    """Exact two-sided Wilcoxon signed-rank p (mid-ranks, sign-flip null)."""
    diffs = [float(x) for x in diffs if x != 0]
    n = len(diffs)
    if n < 5 or n > 24:
        # A tiny sample is not testable; a huge one is beyond the exact DP and
        # is skipped rather than approximated (a false precision claim).
        return None
    ranks = _stats_midranks(diffs)
    doubled = [int(round(r * 2)) for r in ranks]
    # DP over the doubled rank sum: counts of sign assignments.
    dp = {0: 1}
    for r in doubled:
        nxt = dict(dp)
        for total, count in dp.items():
            nxt[total + r] = nxt.get(total + r, 0) + count
        dp = nxt
    observed = sum(r for r, d in zip(doubled, diffs) if d > 0)
    denom = 2 ** n
    ge = sum(count for total, count in dp.items() if total >= observed)
    le = sum(count for total, count in dp.items() if total <= observed)
    return min(1.0, 2.0 * min(ge, le) / denom)


def _stats_holm(pvalues):
    """Holm-adjusted p-values in the input order (capped at 1)."""
    order = sorted((p, i) for i, p in enumerate(pvalues))
    m = len(order)
    out = [0.0] * m
    previous = 0.0
    for rank, (p, i) in enumerate(order):
        adjusted = min(1.0, (m - rank) * p)
        previous = max(previous, adjusted)
        out[i] = previous
    return out


def _stats_method_key(label):
    """The caller token: `CHISEL 2021` / `chisel|10` -> `chisel`."""
    text = re.sub(r"\b(?:19|20)\d{2}\b", "", str(label or "")).strip().lower()
    return (re.split(r"[\s|/]+", text) or [""])[0]


def _stats_cap(value):
    """Canonical cap spelling: `10.0` -> `10`, `none`/empty/`inf` -> `inf`."""
    cap = str(value or "").strip().lower()
    if cap in ("", "inf", "none", "uncapped"):
        return "inf"
    try:
        return str(int(float(cap)))
    except (TypeError, ValueError):
        return cap


def _stats_caption_reference(caption: str):
    """(tool, cap) from `reference method (Ginkgo ... capped at 10)`, or None."""
    m = re.search(r"reference\s+method\s*\(([^)]*)\)", caption or "", re.I)
    if not m:
        return None
    phrase = m.group(1).lower()
    tool = _stats_method_key(phrase)
    if not tool:
        return None
    cap = "10" if re.search(r"\bcapped\s+at\s+10\b", phrase) else "inf"
    return tool, cap


def _stats_tex_rows(text: str) -> list:
    """Rows `(tool, cap, n, stored_p)` of a pairwise Wilcoxon/Holm .tex table."""
    rows = []
    for line in str(text or "").splitlines():
        if "&" not in line:
            continue
        cells = [c.strip() for c in line.strip().rstrip("\\").split("&")]
        if len(cells) < 4:
            continue
        capability = cells[1].strip().lower()
        if capability not in ("10", "none"):
            continue
        try:
            n = int(re.sub(r"[^0-9]", "", cells[2]) or 0)
        except ValueError:
            continue
        p = _stats_number(cells[3])
        if p is None or n < 5:
            continue
        tool = _stats_method_key(cells[0])
        if not tool:
            continue
        rows.append((tool, "inf" if capability == "none" else "10", n, p))
    return rows


def _stats_source_table(raw_root: Path, stats_rows: list):
    """(path, unit_column, metric_column, values) for a matching per-unit TSV."""
    wanted = {f"{tool}|{cap}" for tool, cap, _n, _p in stats_rows}
    best = None
    for path in sorted(raw_root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in (".tsv", ".csv"):
            continue
        try:
            text = read_text_bounded(path, limit=16 * 1024 * 1024)
        except OSError:
            continue
        if not text or "\t" not in text.splitlines()[0] and "," not in text.splitlines()[0]:
            continue
        reader = csv.DictReader(io.StringIO(text),
                                delimiter="\t" if "\t" in text.splitlines()[0] else ",")
        fields = [str(f) for f in (reader.fieldnames or [])]
        low = {f.lower(): f for f in fields}
        method_field = next((low[k] for k in ("method", "tool", "caller") if k in low), None)
        unit_field = next((low[k] for k in ("dataset", "sample", "donor", "unit",
                                            "patient", "cell_line", "material")
                           if k in low), None)
        if not method_field or not unit_field:
            continue
        data_rows = list(reader)
        numeric = []
        for field in fields:
            if field in (method_field, unit_field):
                continue
            vals = []
            ok = True
            for row in data_rows:
                raw = str(row.get(field) or "").strip()
                if not raw:
                    continue
                try:
                    vals.append(float(raw))
                except ValueError:
                    ok = False
                    break
            if ok and len(vals) >= 5:
                numeric.append(field)
        if not numeric:
            continue
        metric_field = next((f for f in numeric
                             if re.search(r"pct|percent|accuracy|score|median", f, re.I)),
                            None)
        if metric_field is None:
            continue
        # The table's method labels must resolve in this source, or it is not
        # the producer of that stats table.
        available = set()
        for row in data_rows:
            tool = _stats_method_key(row.get(method_field))
            cap = _stats_cap(row.get("max_cn") or row.get("cn_cap"))
            if tool:
                available.add(f"{tool}|{cap}")
        score = len(wanted & available)
        if "pooled" in path.name.lower():
            # The caption says "all panels pooled": prefer the pooled per-unit
            # table over a per-panel sibling with the same method labels.
            score += 5
        if score < 2:
            continue
        if best is None or score > best[0]:
            best = (score, path, unit_field, metric_field)
    if best is None:
        return None
    _, path, unit_field, metric_field = best
    return path, unit_field, metric_field


def stats_reconciliation_items(ctx, package_root=None) -> list:
    """AUTHOR TODO rows for stored stats tables that disagree with raw data.

    Conservative: it only runs for a table whose caption says a two-sided
    Wilcoxon signed-rank test with a single pooled Holm family, and only when a
    per-unit source table with the same method labels is carried beside it. A
    mismatch is a WARNING to the authors, never an edit: `raw_data/` stays
    byte-identical, and the champion/manuscript is not changed.
    """
    root = Path(package_root) if package_root is not None else getattr(ctx, "pristine", None)
    if root is None:
        return []
    raw_root = root / "raw_data" if (root / "raw_data").is_dir() else root
    if not raw_root.is_dir():
        return []
    items = []
    index = 0
    for stats_path in sorted(raw_root.rglob("*.tex")):
        try:
            text = read_text_bounded(stats_path, limit=4 * 1024 * 1024) or ""
        except OSError:
            continue
        low = text.lower()
        if not ("wilcoxon" in low and "holm" in low and "single pooled family" in low):
            continue
        caption_match = re.search(r"\\caption(?:of\{[^}]*\})?\{?(.*?)\n", text, re.S)
        caption = caption_match.group(1) if caption_match else text
        reference = _stats_caption_reference(caption)
        if reference is None:
            continue
        rows = _stats_tex_rows(text)
        if len(rows) < 5:
            continue
        source = _stats_source_table(raw_root, rows)
        if source is None:
            continue
        source_path, unit_field, metric_field = source
        try:
            source_text = read_text_bounded(source_path, limit=32 * 1024 * 1024) or ""
            reader = csv.DictReader(
                io.StringIO(source_text),
                delimiter="\t" if "\t" in source_text.splitlines()[0] else ",")
            grouped = {}
            for row in reader:
                if str(row.get("failed") or "").strip().lower() in ("true", "1", "yes"):
                    continue
                try:
                    value = float(str(row.get(metric_field) or "").strip())
                except (TypeError, ValueError):
                    continue
                unit = str(row.get(unit_field) or "").strip()
                method = _stats_method_key(row.get("method") or row.get("tool")
                                           or row.get("caller"))
                cap = _stats_cap(row.get("max_cn") or row.get("cn_cap"))
                if unit and method:
                    grouped.setdefault((method, cap), {}).setdefault(unit, []).append(value)
        except (OSError, UnicodeError):
            continue
        ref_key = reference
        ref_units = grouped.get(ref_key) or {}
        if not ref_units:
            continue
        units = sorted({u for _k, vals in grouped.items() for u in vals})
        recomputed = []
        for tool, cap, n, stored in rows:
            method_units = grouped.get((tool, cap)) or {}
            diffs = []
            for unit in units:
                if unit in ref_units and unit in method_units:
                    diffs.append(statistics.median(ref_units[unit])
                                 - statistics.median(method_units[unit]))
            p = _stats_wilcoxon_p(diffs) if len(diffs) >= 5 else None
            recomputed.append((tool, cap, len(diffs), stored, p))
        raw_ps = [x[4] for x in recomputed if x[4] is not None]
        if len(raw_ps) < 5:
            continue
        adjusted_iter = iter(_stats_holm(raw_ps))
        mismatches = []
        for tool, cap, n, stored, raw_p in recomputed:
            if raw_p is None:
                continue
            adjusted = next(adjusted_iter)
            tolerance = max(0.0005, abs(stored) * 0.02)
            if abs(stored - adjusted) > tolerance:
                mismatches.append((f"{tool}|{cap}", n, stored, adjusted))
        if not mismatches:
            continue
        index += 1
        first = mismatches[0]
        items.append({
            "id": f"{STATS_RECONCILIATION_ID}-{index}",
            "status": "manual-required",
            "check": "statistics recomputation",
            "severity": "Major",
            "location": stats_path.relative_to(raw_root).as_posix(),
            "evidence": (
                f"{len(mismatches)} of {len(rows)} stored p-value(s) disagree with a "
                f"recomputation from `{source_path.relative_to(raw_root).as_posix()}` "
                f"using the caption's two-sided Wilcoxon signed-rank test and a single "
                f"pooled Holm family of {len(rows)}. First: {first[0]} (n={first[1]}) "
                f"stored p={first[2]:g}, recomputed p={first[3]:g}. The stored table "
                f"may use a different multiplicity family or tie handling; the authors "
                f"must verify the statistics code before citing these p-values. "
                f"`raw_data/` was not edited."),
        })
    return items
