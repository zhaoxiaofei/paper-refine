# -*- coding: utf-8 -*-
# Part 08/33 of the pipeline -- executed by the
# loader, in order, in the loader's own module globals. Imports and names
# defined by earlier parts are therefore in scope exactly as they were in
# the single-file source.
from __future__ import annotations

import zlib

# The turn cap counts the harness's own turn-end events. `agent_common` is
# importable from part 1 onward; the default agent (dsh, --json) is the one
# that emits them.
from agent_common import pausetime
from agent_common.dsh_events import (
    is_turn_end as _is_turn_end,
    parse_event as _parse_event,
)

# =====================================================================
# AGGREGATION (Section D -- pure deterministic code, no LLM arithmetic)
# =====================================================================

def aggregate_round(ctx: Ctx, r: int, field_ids: list, dedup: str = None,
                    rule: str = None, judge_kind: str = "judge",
                    judges_override: int = None,
                    base_rep_override: str = None,
                    pair_key: str = None, projection_of=None) -> dict:
    """Collect the round's directed scores into each version's own frame.

    D1  V's own judges contribute score(V vs W) to V["own"][W]; W's judges
        contribute score(W vs V), negated, to V["received"][W]. Opponent labels
        resolve through each judge run's stored label_map; comparisons whose
        opponent cannot be resolved are skipped and reported.
    D2  the ranking statistic is the median of the FLAT score list
        (own + received), with n, the arithmetic MEAN and the IQR reported over
        the same list. V-vs-W and W-vs-V are independent judgments from
        independent sessions, so flattening is correct; a two-level median would
        throw away that independence. The median is a coarse statistic on a
        -4..+4 integer scale and ties are common, so the arithmetic mean of the
        SAME score list is the panel-statistic fallback when a median ties
        (never a different statistic, never a re-judgement). The champion key
        is median -> mean -> raw weighted severity burden -> IQR -> digest.
    D3  vs_original = median over the directed scores involving the pristine
        original (own + negated received); anti_regression_ok = vs_original
        >= VS_ORIGINAL_TOLERANCE (0 here; see the constant's comment).
    D4  vs_base = the same statistic computed against the member whose content
        IS the round's base A1_r (the base itself is content-deduplicated into
        that member, so its row is the row the judges produced for it). It is
        reported for every member, and the base's own row competes in the
        selection so a round can never crown a version the panel ranks below the
        version it started from.
    """
    field_ids = list(field_ids)
    excluded = set(projection_of or ()) - set(field_ids)
    k0 = len(field_ids)
    slot_problems = set()          # versions whose panel has a dup/missing opponent
    sheet_slots = {}               # (target, judge index) -> set(opponents seen)
    # No deduplication: every judge-authored ledger row counts as filed.
    dedup = "off"
    # The anti-regression RULE is frozen with the round exactly like `dedup`:
    # replaying a past decision under a rule the operator changed afterwards
    # re-ranked it (F-027). A caller that has the round record passes it in.
    if rule is None:
        rule = vs_original_rule_of(ctx)
    judges = (int(judges_override) if judges_override is not None
              else round_judges(ctx, r))
    selection = ([] if base_rep_override is not None and judge_kind != "judge"
                 else judge_selection(ctx, r))          # empty = every session runs
    # Which judges run for each version (`--only` may select only some).
    per_judges = {vid: (judges if not selection
                        else len({k for v, k in selection if v == str(vid)}))
                  for vid in field_ids}
    # A selected session whose TARGET was deduplicated out of the field has no
    # row in `per_judges`; the old expectation then became 0 for every version
    # and a zero-score panel read as complete (F21). It is an unresolved gap.
    selection_unresolved = sorted({str(v) for v, _k in selection}
                                  - {str(v) for v in field_ids} - excluded) if selection else []
    diags = {"sheets_used": 0, "sheets_expected": sum(per_judges.values()),
             "scores_collected": 0, "unresolved": [], "incomplete_sheets": [],
             "superseded_sheets": [], "out_of_range_sheets": [],
             "abstained_comparisons": []}
    # Provenance of every FLAT-LIST entry, so reports/round<r>_raw_scores.csv can
    # show the exact numbers the median and the mean were computed from (one row
    # per frame entry: the target's own score, and the SAME integer negated into
    # the opponent's received list).
    score_rows = []
    # Every resolvable comparison, kept for the issue census (which counts the
    # ledger rows per version, tier and severity -- see build_issue_census).
    census_obs = []
    if selection:
        diags["judges_enabled"] = judges_enabled_spec(ctx, r)
        diags["judges_per_version"] = dict(per_judges)
    per = {vid: {"judges": 0, "own": {}, "received": {}} for vid in field_ids}
    # ---- one sheet per (target, judge index) -------------------------------
    # A judge session is identified by its target AND its judge index, not by
    # its run id: a re-materialized judge (state repair regenerating the salt, a
    # re-registered session after a prune) can produce a SECOND done record for
    # the same (target, judge index). Counting both would push every version's
    # directed-score count ABOVE the expected panel size, which the completeness
    # test reads as "incomplete" -- a full panel would be reported as a gap and
    # the round would stay undecidable with a diagnosis pointing the operator at
    # missing judges they cannot add. Keep the newest valid sheet per slot and
    # report the superseded ones. Sheets whose judge index is outside the
    # configured 1..judges range (a stale `--judges` value) are recorded and
    # skipped for exactly the same reason.
    sheets = []
    for rec in ctx.runs(kind=judge_kind, round_no=r):
        if rec.get("status") != "done" or rec.get("target_id") in excluded:
            continue
        if pair_key is not None:
            # A pair panel owns only the sheets materialized for ITS pair; the
            # champion, rewrite, integrate and conform pairs can share a round
            # (and even one pre-repair target id) without sharing a sheet.
            _rec_key = str(rec.get("audit_pair_key")
                           or ("champion" if rec.get("post_repair") else ""))
            if _rec_key != str(pair_key):
                continue
        if judge_kind == "judge" and bool(rec.get("post_repair")):
            continue
        j = rec.get("judge_index")
        if selection and (str(rec.get("target_id") or ""), int(j) if is_int(j) else 0) \
                not in selection:
            # A sheet for a session this round does not run (a leftover from an
            # earlier selector, or a stale sandbox): counting it would look like an
            # over-full panel and make every version "incomplete".
            diags.setdefault("disabled_sheets", []).append(
                f"{rec.get('id')}: judge {(rec.get('target_id'), j)} is not enabled by "
                f"--only {judges_enabled_spec(ctx, r)} (the sheet is ignored)")
            continue
        if not is_int(j) or not (1 <= j <= judges):
            diags["out_of_range_sheets"].append(
                f"{rec.get('id')}: judge_index={j!r} for {rec.get('target_id')!r} is outside "
                f"the configured 1..{judges} (the sheet is ignored; a stale --judges value "
                f"cannot poison the panel)")
            continue
        sheets.append(rec)
    def _sheet_usable(rec) -> bool:
        """A score sheet that can contribute at least one resolvable score."""
        sj = rec.get("scores")
        if not isinstance(sj, dict):
            return False
        comps = sj.get("comparisons")
        if not isinstance(comps, list) or not comps:
            return False
        lm = rec.get("label_map")
        lm = lm if isinstance(lm, dict) else {}
        target = rec.get("target_id")
        for comp in comps:
            if not isinstance(comp, dict):
                continue
            label, score = comp.get("opponent_label"), comp.get("score")
            opp = lm.get(_norm_opponent_label(label))
            if opp is None or opp not in per or opp == target:
                continue
            if not is_int(score) or not (SCORE_MIN <= score <= SCORE_MAX):
                continue
            if judge_comparison_abstained(comp):
                continue
            return True
        return False

    newest = {}
    for rec in sorted(sheets, key=lambda x: (str(x.get("finished") or x.get("created") or ""),
                                             str(x.get("id")))):
        slot = (rec.get("target_id"), rec.get("judge_index"))
        # A newer DONE record with no usable score sheet must not SUPERSEDE an
        # earlier valid one: only a sheet that can contribute scores is a
        # candidate for its slot (F055/F42). A scalar comparisons value is
        # unusable, never iterated.
        if not _sheet_usable(rec):
            # Only claim an earlier sheet "stays in force" when one exists:
            # the first/only sheet of a slot was reported as covered (F047).
            if slot in newest:
                _msg = (f"{rec.get('id')}: no usable score sheet; an earlier sheet for "
                        f"{slot[0]} judge j{slot[1]} stays in force")
            else:
                _msg = (f"{rec.get('id')}: no usable score sheet, and no earlier usable "
                        f"sheet exists for {slot[0]} judge j{slot[1]}")
            diags.setdefault("unusable_newer_sheets", []).append(_msg)
            continue
        if slot in newest:
            old = newest[slot]
            diags["superseded_sheets"].append(
                f"{old.get('id')} superseded by {rec.get('id')} for {slot[0]} judge "
                f"j{slot[1]} (the newest sheet is used)")
        newest[slot] = rec
    accepted_recs = []
    for rec in sheets:
        if newest.get((rec.get("target_id"), rec.get("judge_index"))) is not rec:
            continue
        vid = rec.get("target_id")
        if vid not in per:
            diags["unresolved"].append(f"{rec['id']}: target {vid!r} is not a field member")
            continue
        sj = rec.get("scores")
        if not isinstance(sj, dict):
            continue
        _comps = sj.get("comparisons")
        if not isinstance(_comps, list):
            continue
        accepted_recs.append(rec)
        lm = rec.get("label_map") or {}
        if not isinstance(lm, dict):
            lm = {}
        per[vid]["judges"] += 1
        diags["sheets_used"] += 1
        for comp in _comps:
            if not isinstance(comp, dict):
                continue
            label, score = comp.get("opponent_label"), comp.get("score")
            # Case/whitespace-normalised: a judge typing 'V1' means the label
            # 'v1' it was issued, and the panel must not lose the comparison.
            opp = lm.get(_norm_opponent_label(label))
            if opp in excluded:
                continue
            if opp is None or opp not in per or opp == vid or not is_int(score):
                diags["unresolved"].append(
                    f"{rec['id']}: comparison for label {label!r} could not be resolved")
                continue
            if not (SCORE_MIN <= score <= SCORE_MAX):
                diags["unresolved"].append(
                    f"{rec['id']}: score {score!r} for label {label!r} is out of range")
                continue
            if judge_comparison_abstained(comp):
                # A sheet that says it examined nothing is not a vote: its zero
                # does not enter the panel, and the missing directed scores make
                # the version's panel incomplete (F-034).
                diags["abstained_comparisons"].append(
                    f"{rec['id']} vs {label}: every frozen check is `unable`; the "
                    f"comparison is an abstention, not a judgment")
                continue
            # A duplicated opponent + an omitted one keeps `len(flat)` at the
            # expected count: cardinality alone cannot see the missing
            # comparison. Track the (target, judge, opponent) slot instead.
            skey = (vid, rec.get("judge_index"))
            seen_opps = sheet_slots.setdefault(skey, set())
            if opp in seen_opps:
                diags.setdefault("duplicate_comparisons", []).append(
                    f"{rec['id']}: {vid} vs {opp} is reported twice; the duplicate "
                    f"is ignored and the panel is incomplete")
                # Only the SHEET's target is incomplete: the duplicate is this
                # target's sheet defect and adds no score to either side, so the
                # opponent's own directed counts stay exactly as expected (F095).
                slot_problems.add(vid)
                continue
            seen_opps.add(opp)
            census_obs.append((rec.get("id"), vid, opp, comp))
            per[vid]["own"].setdefault(opp, []).append(int(score))
            per[opp]["received"].setdefault(vid, []).append(-int(score))
            for member, direction, credited, other in ((vid, "own", int(score), opp),
                                                       (opp, "received", -int(score), vid)):
                score_rows.append({
                    "round": int(r), "member": member, "direction": direction,
                    "credited": credited, "opponent_id": other,
                    "opponent_label": label, "sheet_target": vid,
                    "source_judge_run": rec.get("id"),
                    "source_judge_index": rec.get("judge_index"),
                    "score_as_written": int(score),
                    "basis": comp.get("basis"),
                    "resolved": _ledger_cell(comp.get("resolved")),
                    "introduced": _ledger_cell(comp.get("introduced")),
                    "reason": (str(comp.get("reason")) if comp.get("reason") else "")[:200],
                })
            diags["scores_collected"] += 1
        # After the WHOLE sheet, not after each comparison: an opponent is
        # missing only when no comparison in this sheet named it.
        missing = ({o for o in field_ids if o != vid}
                   - sheet_slots.get((vid, rec.get("judge_index")), set()))
        if missing:
            diags["incomplete_sheets"].append(
                f"{rec['id']}: no comparison against {', '.join(sorted(missing))} "
                f"for {vid}")
            slot_problems.add(vid)
    k = len(field_ids)
    # Directed scores per version = judges * (|field|-1) own scores plus
    # (|field|-1) * judges negated received scores = 2 * judges * (|field|-1).
    # At the default 2 judges that is the documented 4*(|field|-1) (24 at
    # |field| = 7); the formula is written generically so a setup with a
    # different --judges value is not reported as an incomplete panel.
    # A `run --only r1_judge_wsent1_j1` selection gives each version its own panel, so the
    # expectation is built from the ENABLED sessions: own J(V)*(k-1) plus one
    # negated received score for every other version's enabled sessions.
    enabled_total = sum(per_judges.values())
    expected_for = {vid: per_judges.get(vid, 0) * (k - 1)
                    + (enabled_total - per_judges.get(vid, 0))
                    for vid in field_ids}
    expected = 2 * judges * (k - 1)
    # With a `run --only r1_judge_*` selector the enabled sessions define a
    # SMALLER panel; recording the full configured expectation made the frozen
    # record claim a panel that did not run (F169). Keep the scalar only when
    # every version really has that many scores; otherwise record None and let
    # the per-version map carry the truth.
    selection_active = any(per_judges.get(vid, 0) != judges for vid in field_ids)
    if selection_active:
        expected = None
    # The round's base A1_r is content-identical to one of the field members
    # (the pristine original in round 1, the previous round's pin later on) and is
    # therefore deduplicated out of the field. That member's row IS the base's
    # row: it is what lets the selection compare a candidate with the version the
    # round started from.
    #
    # IDENTITY IS THE DIGEST (rules 5/6): the incumbent is the member whose
    # recorded corpus digest equals the base's. The document FINGERPRINT (which
    # ignores file names) is deliberately NOT consulted here -- matching on it
    # decided "which digest is the incumbent base" with something that is not a
    # digest, so retention could protect a member that is not the base's bytes.
    # A root with no recorded digest for either side keeps no base row (the
    # selection then competes the fresh arms only, with the trace below saying
    # why), exactly as `derive_ranking` documents.
    base_rep = base_rep_override
    base_digest = (None if base_rep_override is not None
                   else recorded_version_digest(ctx, r, A1_ID))
    if base_rep is None and base_digest:
        for vid in field_ids:
            if recorded_version_digest(ctx, r, vid) == base_digest:
                base_rep = vid
                break
    if base_rep is None and base_digest is None and base_rep_override is None:
        # No digest recorded AT ALL (a legacy/pruned root): fall back to the
        # fingerprint to keep such a root decidable, and say so in the console so
        # the substitution is never silent.
        base_fp = effective_content_fingerprint(ctx, r, A1_ID)
        if base_fp:
            for vid in field_ids:
                if effective_content_fingerprint(ctx, r, vid) == base_fp:
                    base_rep = vid
                    print(f"[run] r{r}: no recorded corpus digest for the base; its "
                          f"field member {vid!r} was matched by document fingerprint "
                          f"(legacy root: identity is the digest where one is recorded)")
                    break
    elif base_rep is None and base_digest:
        # The base's digest IS recorded but no field member carries it. The base
        # then cannot compete, so the round can crown a version that regresses
        # against the version it started from -- say so on the console, not only
        # in the ranking trace.
        print(f"[run] r{r}: WARNING: the base's corpus digest {str(base_digest)[:12]} matches "
              f"no field member; the round's base cannot compete in the ranking")
    stats = {}
    for vid in field_ids:
        st = per[vid]
        own_flat = [s for opp in sorted(st["own"]) for s in st["own"][opp]]
        recv_flat = [s for opp in sorted(st["received"]) for s in st["received"][opp]]
        flat = own_flat + recv_flat
        vs_vals = list(st["own"].get(ORIGINAL_ID, [])) + \
            list(st["received"].get(ORIGINAL_ID, []))
        vs = float(statistics.median(vs_vals)) if vs_vals else None
        # Scores of this member against the round's base (own, plus the base
        # member's own judges negated into this member's frame).
        base_vals = ([] if base_rep in (None, vid) else
                     list(st["own"].get(base_rep, [])) +
                     list(st["received"].get(base_rep, [])))
        vs_base = float(statistics.median(base_vals)) if base_vals else None
        cap_info = caption_info_for(ctx, r, vid)
        cap_ok, cap_note = caption_gate(cap_info)
        ph_info = placeholder_info_for(ctx, r, vid) or \
            scan_placeholders_in_sources(
                corpus_sources(ctx, r, vid),
                author_tokens=(getattr(ctx, "cfg", None) or {}).get("author_tokens"))
        stats[vid] = {
            "id": vid,
            # Content digest of the version (provenance-free identity): used as
            # the final tie-break so an exact statistical tie is never decided
            # by the arm's NAME (a2 < i1 < wstruct1 would silently favour the revise
            # arm on every perfect tie).
            "digest": recorded_version_digest(ctx, r, vid),
            "n": len(flat),
            "expected_n": expected_for.get(vid, expected),
            "complete": (len(flat) == expected_for.get(vid, expected)
                         and vid not in slot_problems
                         and not selection_unresolved),
            "median": float(statistics.median(flat)) if flat else None,
            "mean": float(statistics.fmean(flat)) if flat else None,
            "iqr": iqr_of(flat) if flat else None,
            "vs_original": vs,
            "vs_original_n": len(vs_vals),
            # vs_original mixes this version's own judges (V vs the pristine
            # original) with the original's own judges (negated into this frame),
            # so its expectation is J(V) + J(orig) -- 2*judges when every judge runs.
            "vs_original_expected": (per_judges.get(vid, judges)
                                     + per_judges.get(ORIGINAL_ID, judges)),
            "vs_original_complete": len(vs_vals) == (per_judges.get(vid, judges)
                                                     + per_judges.get(ORIGINAL_ID, judges)),
            # The pair's own sign evidence (wins = scores above the tolerance,
            # losses = below it) and the exact one-sided p: reported with every
            # row, and the rule that consumes them is explicit.
            "vs_original_wins": sum(1 for x in vs_vals if x > 0),
            "vs_original_losses": sum(1 for x in vs_vals if x < 0),
            "vs_original_ties": sum(1 for x in vs_vals if x == 0),
            "vs_original_sign_p": _binomial_tail_p(sum(1 for x in vs_vals if x < 0),
                                                   sum(1 for x in vs_vals if x != 0)),
            "anti_regression_rule": rule,
            "anti_regression_ok": anti_regression_verdict(ctx, vid, vs, vs_vals, rule),
            "vs_base": vs_base,
            "vs_base_n": len(base_vals),
            # The raw directed scores of the incumbent pair: REPORTED (the margin
            # a human reads, and the sign count), never a ranking input -- the
            # pair is too small for one outlier session not to flip it.
            "vs_base_vals": sorted(int(x) for x in base_vals),
            # J(V) + J(base): the same ENABLED per-version judge counts
            # `vs_original_expected` uses, so a `--only` selection that skipped a
            # judge session does not report a pair expectation the panel could
            # never reach (a full panel is 2*judges).
            "vs_base_expected": (0 if base_rep in (None, vid) else
                                 per_judges.get(vid, judges)
                                 + per_judges.get(base_rep, judges)),
            "is_base": vid == base_rep,
            "own_counts": {opp: len(v) for opp, v in sorted(st["own"].items())},
            "received_counts": {opp: len(v) for opp, v in sorted(st["received"].items())},
            "judges_seen": st["judges"],
            "judges_expected": per_judges.get(vid, judges),
            # Advisory information only (see caption_gate): the orchestrator
            # reports caption lengths and hand-off placeholders, it never gates
            # or ranks anything on them.
            "caption_gate_ok": cap_ok,
            "caption_note": cap_note,
            "captions": cap_info,
            "author_placeholders": int(ph_info.get("count") or 0),
            "placeholder_documents": list(ph_info.get("files") or []),
        }
        if not stats[vid]["complete"]:
            diags["incomplete_sheets"].append(
                f"{vid}: {len(flat)} of {expected_for.get(vid, expected)} directed "
                f"scores collected")
    for _vid in selection_unresolved:
        diags["incomplete_sheets"].append(
            f"{_vid}: a selected judge session targets a version that is not a field "
            f"member, so its panel can never be complete")
    # Missing-sheet diagnostics, driven by the RECORDED sessions (a recomputed
    # token would miss legacy/unsalted ids and misreport whole panels as absent).
    for vid in field_ids:
        recs = [rec for rec in ctx.runs(kind=judge_kind, round_no=r)
                if rec.get("target_id") == vid
                and (pair_key is None
                     or str(rec.get("audit_pair_key")
                            or ("champion" if rec.get("post_repair") else ""))
                     == str(pair_key))
                and not (judge_kind == "judge" and rec.get("post_repair"))]
        done = {rec.get("judge_index") for rec in recs if rec.get("status") == "done"}
        enabled = (sorted(k for v, k in selection if str(v) == str(vid))
                   if selection else list(range(1, judges + 1)))
        for j in enabled:
            if j not in done:
                diags["incomplete_sheets"].append(
                    f"{vid}: judge session j{j} has no completed sheet")
    # ---- panel-quality diagnostics (reported only; never used for eligibility)
    # The prompt tells judges that 0 is the expected answer for near-identical
    # packages. Nothing measured whether that held in practice, so a panel that
    # scores noise looked exactly like a panel that measured real differences.
    pq = {"scores": 0, "zero_share": None, "mean_abs": None,
          "within_direction_range_max": 0, "direction_flips": [], "judge_means": {},
          "score_histogram": {}, "max_abs_score": 0, "calibrated_sheets": 0,
          "uncalibrated_sheets": 0, "basis_counts": {}, "ledger_sign_conflicts": []}
    own_scores = [s for vid in field_ids
                  for vals in (per[vid].get("own") or {}).values() for s in vals]
    if own_scores:
        pq["scores"] = len(own_scores)
        pq["zero_share"] = round(sum(1 for s in own_scores if s == 0) / len(own_scores), 3)
        pq["mean_abs"] = round(sum(abs(s) for s in own_scores) / len(own_scores), 3)
        pq["max_abs_score"] = max(abs(s) for s in own_scores)
        hist = {}
        for s in own_scores:
            hist[str(s)] = hist.get(str(s), 0) + 1
        pq["score_histogram"] = dict(sorted(hist.items(), key=lambda kv: int(kv[0])))
    ranges = [max(vals) - min(vals) for vid in field_ids
              for vals in (per[vid].get("own") or {}).values() if len(vals) >= 2]
    pq["within_direction_range_max"] = max(ranges) if ranges else 0
    # F211: the panel-quality statistics use the SAME accepted comparisons the
    # scoring loop used (`census_obs`), not a fresh scan of every comparison in
    # an accepted sheet. An unissued label, an out-of-range score, an abstention
    # or a duplicate opponent was rejected for scoring and must not shift the
    # diagnostics either.
    accepted_by_rec = {}
    for _rid, _vid, _opp, _comp in census_obs:
        accepted_by_rec.setdefault(_rid, []).append(_comp)
    for rec in accepted_recs:
        comps = accepted_by_rec.get(rec.get("id")) or []
        vals = [int(c["score"]) for c in comps if is_int(c.get("score"))]
        if vals:
            pq["judge_means"][rec["id"]] = round(sum(vals) / len(vals), 3)
        # ---- graded-basis calibration (judge contract v2+) -----------------
        n_comps = len(comps)
        n_with_basis = 0
        for c in comps:
            basis = str(c.get("basis") or "").strip().lower()
            if basis in BASIS_VALUES:
                n_with_basis += 1
                pq["basis_counts"][basis] = pq["basis_counts"].get(basis, 0) + 1
            if not is_int(c.get("score")):
                continue
            side_res = [i for i in (c.get("resolved") or []) if isinstance(i, dict)]
            side_int = [i for i in (c.get("introduced") or []) if isinstance(i, dict)]
            s = int(c["score"])
            if (s > 0 and not side_res) or (s < 0 and not side_int):
                pq["ledger_sign_conflicts"].append(
                    f"{rec['id']} vs {c.get('opponent_label')}: score {s:+d} with "
                    f"resolved={len(side_res)} introduced={len(side_int)}")
        if n_comps and n_with_basis == n_comps:
            pq["calibrated_sheets"] += 1
        else:
            pq["uncalibrated_sheets"] += 1
    for i, v in enumerate(field_ids):
        for w in field_ids[i + 1:]:
            own_v = per[v].get("own", {}).get(w) or []
            own_w = per[w].get("own", {}).get(v) or []
            if own_v and own_w:
                mv, mw = statistics.median(own_v), statistics.median(own_w)
                # A FLIP is the two sides claiming the SAME side is better (both own
                # medians positive, or both negative): negated into one frame they
                # would not cancel. Opposite signs are the consistent reading (V's
                # judges say V is better, W's judges say W is worse). The comparison
                # used to be inverted here, so the report listed every AGREEING pair
                # as a disagreement and hid the real ones.
                if (mv > 0 and mw > 0) or (mv < 0 and mw < 0):
                    pq["direction_flips"].append(f"{v} vs {w}: {mv:g} vs {mw:g}")
    diags["panel_quality"] = pq
    # The issue census: how many issues of each tier and severity the panel
    # attributed to each version. Every judge-authored row counts as filed.
    census = build_issue_census(census_obs, field_ids,
                                sessions_expected=sum(per_judges.values()),
                                dedup=dedup,
                                dedup_threshold=DEDUP_FUZZY_THRESHOLD)
    # The census's LONG FORM: the very rows it counted, with their meta and the
    # sheet's own evidence sentence (reports/round<r>_defects.csv). Same
    # observations, same attribution and the same dedup rules -- the two readers
    # of one dataset.
    issue_rows = build_issue_ledger_rows(census_obs, field_ids,
                                         dedup=dedup,
                                         dedup_threshold=DEDUP_FUZZY_THRESHOLD)
    return {"round": int(r), "field": field_ids, "field_size": k,
            "scores_per_version": expected,
            "scores_per_version_by_version": dict(expected_for),
            "stats": stats, "diagnostics": diags,
            "score_rows": score_rows, "issue_census": census,
            "issue_rows": issue_rows,
            "anti_regression_rule": rule,
            "base_id": A1_ID, "base_rep": base_rep,
            "generated": utcnow()}


def stats_row_for(agg: dict, vid: str) -> dict:
    """The stats row that belongs to a version (the base points at its rep)."""
    stats = (agg or {}).get("stats") or {}
    if vid in stats:
        return stats[vid]
    if vid == A1_ID:
        rep = (agg or {}).get("base_rep")
        if rep:
            return stats.get(rep) or {}
    return {}


def candidate_tiebreak_inputs(ctx: Ctx, r: int, vid: str) -> tuple:
    """(critical_remaining, writing_remaining, manual_steps) for the REPORT.

    Priority: the values the round recorded when it was decided (so `decide`
    re-derives the same ranking even after old sandboxes are pruned for disk
    space), then the producing run's marker summary -- every fresh arm (rewrite,
    revise and integration) reports critical_remaining/writing_remaining/
    manual_items, so nothing here is structurally biased towards the revise arm --
    then, as a last resort, a count of the package's MANUAL_STEPS.md. A missing
    value is +inf (MISSING_TIEBREAK): absence never wins a tie, and the count is
    never taken from an inherited file when the producing run reported its own
    number.

    Neither count ranks any more: the ranking key is median desc -> mean desc ->
    raw severity burden -> IQR -> digest (`champion_sort_key`); the issue census
    feeds the burden rung, not the leading comparator, and these two remain as
    reported, cross-checked signals. `writing_remaining` is the number of the
    frozen review's CATEGORY-2 findings (writing quality, logic, repetition) still
    open in the package -- self-reported by the producing session exactly like
    `critical_remaining`, and never a score, a gate or a reason to make a version
    ineligible. The frozen-review cross-check exists only for the arms that
    consume a `guided_review/` directory (the revise arm) and only in the reported-zero
    direction; a rewrite or integration self-report is unverified, exactly as the
    decision record's `tiebreak_notes` say. `manual_steps` is
    REPORTED, never ranked on: it measures how much work the pipeline hands to the
    author (Zotero live fields, numbers visible only inside figures, subjective
    calls), so a package must not lose a tie for reporting more of them -- that
    would reward under-reporting exactly like scoring a hand-off placeholder as a
    defect.
    """
    # The round's `tiebreak_inputs` is schema-accepted as any JSON value; `.get`
    # on a truthy scalar aborted champion selection/re-derivation.
    _stored_tiebreak = ctx.round_get(r).get("tiebreak_inputs")
    stored = _stored_tiebreak.get(vid) if isinstance(_stored_tiebreak, dict) else None
    if isinstance(stored, dict):
        crit = stored.get("critical_remaining", MISSING_TIEBREAK)
        writing = stored.get("writing_remaining", MISSING_TIEBREAK)
        manual = stored.get("manual_steps", MISSING_TIEBREAK)
        return (_valid_count(crit), _valid_count(writing), _valid_count(manual))
    if not is_fresh_vid(vid):
        # A deduplicated candidate's representative may be a prior pin or the
        # pristine `orig`; those have no round-local run id, and rid_for_fresh
        # raised KeyError before the round could be pinned (F28). Their counts
        # are not recorded here, so the documented MISSING value is correct.
        return (MISSING_TIEBREAK, MISSING_TIEBREAK, MISSING_TIEBREAK)
    rec = ctx.run(rid_for_fresh(r, vid)) or {}
    summ = rec.get("summary") if isinstance(rec.get("summary"), dict) else {}
    # A revision_repair run's summary is its ledger counts (rows_total/
    # confirmed/rejected), not a writer summary; the repaired candidate keeps
    # the pre-repair arm's reported critical/writing counts (F02).
    _writer_summ = summ
    if str(rec.get("kind") or "") == "revision_repair" or is_repaired_vid(vid):
        _pre_vid = repaired_from_vid(vid)
        _pre_rec = (ctx.run(rid_for_fresh(r, _pre_vid)) or {}) if _pre_vid else {}
        _pre_summ = (_pre_rec.get("summary")
                     if isinstance(_pre_rec.get("summary"), dict) else {})
        if _pre_summ:
            _writer_summ = _pre_summ
    crit = _valid_count(_writer_summ.get("critical_remaining"))
    writing = _valid_count(_writer_summ.get("writing_remaining"))
    manual = MISSING_TIEBREAK
    if is_int(summ.get("manual_items")):
        manual = _valid_count(summ["manual_items"])
    elif rec and rec.get("sandbox"):
        sb = ctx.sandbox_of(rec)
        # Under the default `readme` policy the classified inventory is
        # README-AUTHOR-TO-COMPLETE.md (a1 keeps it under base/), not
        # MANUAL_STEPS.md; ignoring it reported Infinity for a1 with 49 rows
        # (F15). Parse the classified table first, as the publisher does, and
        # fall back to the bullet/table heuristic for a legacy MANUAL_STEPS.
        _mode = author_to_complete_mode_of(ctx)
        _target = handoff_target(_mode)
        _rels = []
        if _mode == "readme":
            _rels += [f"{REPAIR_POST_DIR}/{_target}",
                      f"revised/{_target}", f"rewritten/{_target}",
                      f"integrated/{_target}", f"base/{_target}", _target]
        _rels += [f"{REPAIR_POST_DIR}/MANUAL_STEPS.md"] + list(MANUAL_STEPS_RELS)
        for rel in _rels:
            cand = sb / rel
            if not cand.is_file() or cand.is_symlink():
                continue
            text = read_text_bounded(cand)
            if text:
                _rows, _ = manual_todo_rows_from_text(text)
                if _rows:
                    manual = _valid_count(len(_rows))
                    break
            n = count_manual_steps(cand)
            if n is not None:
                manual = _valid_count(n)
                break
    return crit, writing, manual


def _valid_count(v):
    """A reported count, or MISSING_TIEBREAK when it is absent or impossible.

    `critical_remaining`/`writing_remaining` are REPORTED (cross-checked against
    the frozen review) but never rank -- the issue census feeds the raw severity
    burden rung of the median-first ranking key, not the leading comparator. The guard survives from when they did rank: a
    NEGATIVE number must never be rewarded, so an agent (or a corrupted marker)
    reporting -99 sorted ahead of an honest 0. A count of findings cannot be
    negative, so a nonsensical value is treated exactly like an absent one
    (sentinel +inf, which never wins a tie).
    """
    if not is_int(v):
        return MISSING_TIEBREAK
    return int(v) if int(v) >= 0 else MISSING_TIEBREAK


def champion_issue_summary(vid, agg) -> dict:
    """Per severity: counts and rates (for the report/trace)."""
    return _issue_summary_from_census(vid, (agg or {}).get("issue_census") or {})


def auto_round_payload(ctx: Ctx, r: int, vid: str = None, mode: str = None,
                       fallback: bool = False) -> tuple:
    """(aggregation, selection) for a round promoted WITHOUT a judge panel.

    The shapes are the ones `pin_champion` / `publish_winner` / `finalize_round`
    and the decision report already read. Every statistical cell is None (not 0)
    -- an unjudged round has no panel score, and a fabricated zero would read as
    a perfect score. The selection is marked `auto_promoted` / `judged=False`, and
    the decision layer turns that into a PROVISIONAL (not certified) verdict.

    `vid` is normally the target `auto_champion_vid` computed from the round's
    plan; `decide` passes the STORED champion so a corrupt record is reported
    rather than silently replaced.
    """
    mode = str(mode or round_champion_select(ctx, r)).strip().lower()
    target = str(vid or auto_champion_vid(ctx, r, mode))
    digest = recorded_version_digest(ctx, r, target)
    stats_row = {
        "n": 0, "expected_n": 0, "complete": True,
        "judges_seen": 0, "judges_expected": 0,
        "median": None, "mean": None, "iqr": None,
        "vs_original": None, "vs_original_n": 0, "vs_original_expected": 0,
        "vs_original_complete": None, "anti_regression_ok": None,
        "vs_base": None, "vs_base_vals": [],
        "digest": digest,
        "caption_gate_ok": None,
        "caption_note": "not judged (auto-promoted submission)",
        "author_placeholders": 0, "placeholder_documents": [], "captions": {},
    }
    agg = {"round": int(r), "field": [target], "field_size": 1,
           "scores_per_version": 0, "stats": {target: stats_row},
           "diagnostics": {"auto_promoted": True, "champion_select": mode,
                           "judge_panel": "skipped",
                           "sheets_used": 0, "sheets_expected": 0,
                           "note": ("the round was auto-promoted without a judge panel; "
                                    "this is not a scored comparison")},
           "score_rows": [], "issue_census": {}, "issue_rows": [],
           "base_id": A1_ID, "base_rep": None, "generated": utcnow()}
    label = {"revise": f"the review-audit-revised candidate {target}",
             "integrate": f"the integrated revised candidate {target}"}.get(
                 mode, f"candidate {target}")
    if fallback:
        label = (f"the round's base {target} (TOLERATED_FAIL fallback: the promised "
                 f"auto-promoted candidate never finished)")
    trace = [f"auto-promoted by --champion-select {mode}: {label} was promoted directly; "
             f"NO judge panel scored the field, so no ranking key was consulted.",
             "the result is marked auto_promoted and the decision verdict is PROVISIONAL "
             "(not certified): an unjudged winner is an operator choice, not a panel result."]
    if fallback:
        trace.append("tolerate-fail was on and the promised candidate failed after its "
                     "retry budget without a usable trial, so the round closed with its base "
                     "instead of staying incomplete; this is a fallback result, not an "
                     "improvement.")
    ranking_row = {"id": target, "rep": target, "is_base": target == A1_ID,
                   "n": 0, "median": None, "mean": None, "iqr": None,
                   "vs_original": None, "vs_base": None, "vs_base_vals": [],
                   # An unjudged round has NO defect census: 0 would read as a
                   # perfect score. None renders '-' and champion_sort_key maps
                   # missing evidence, never zero (F208).
                   "digest": digest, "severity_counts": None, "burden": None,
                   "critical_remaining": MISSING_TIEBREAK,
                   "writing_remaining": MISSING_TIEBREAK,
                   "manual_steps": MISSING_TIEBREAK,
                   "author_placeholders": 0, "issues": {}, "captions": None}
    sel = {"champion": target, "champion_rep": target, "base_rep": None,
           "eligible": [target], "ranking": [ranking_row], "trace": trace,
           "auto_promoted": True, "judged": False, "champion_select": mode,
           "ranking_key": "median_mean_weighted_burden_v1"}
    return agg, sel


def selection_with_tolerated(sel: dict, rrec: dict) -> dict:
    """`sel` carrying the round's recorded tolerated run list, when it has one.

    `select_champion` derives a winner from the field and cannot know that a
    stage exhausted its retries; the round record is the only source. Used by
    `decide`'s re-derivation so decision.json keeps the tolerated run names
    (F112).
    """
    tolerated = (rrec or {}).get("tolerated_fail") if isinstance(rrec, dict) else None
    if not tolerated:
        return sel
    out = dict(sel)
    out["tolerated_fail"] = dict(tolerated)
    return out


def record_audit_pair_panel(ctx: Ctx, r: int, key: str, pre: str, post: str,
                            pair_agg: dict, *, label: str, prefix: str,
                            report_only: bool = True, extra: dict = None) -> dict:
    """Write the derived reports for ONE pre/post pair panel and return its record.

    The pair-relative rows are deliberately kept out of the main field's tables.
    Both a revision pair (whose two versions are main-field members) and a
    report-only rewrite/integrate/conform pair use this one recorder.
    """
    stats = {k: dict(v) for k, v in (pair_agg.get("stats") or {}).items()}
    if post in stats:
        stats[post]["vs_original_complete"] = True
        stats[post]["anti_regression_ok"] = True
    pair_sel = derive_ranking(stats, [post], pre,
                              pair_agg.get("issue_census") or {}, r)
    pair_sel = dict(pair_sel)
    _rep = str(pair_sel.get("champion_rep") or "")
    _final = _rep if _rep in (pre, post) else (
        pre if pair_sel.get("champion") == A1_ID
        else str(pair_sel.get("champion") or pre))
    pair_sel["champion"] = _final
    pair_sel["champion_rep"] = _final
    pair_sel["trace"] = pair_relative_base_trace(pair_sel.get("trace"), r)
    write_round_raw_scores(ctx, r, pair_agg, name=f"{prefix}_raw_scores.csv")
    write_round_issue_census(ctx, r, pair_agg, name=f"{prefix}_issue_census.csv")
    write_round_issue_matrix(ctx, r, pair_agg, name=f"{prefix}_issue_matrix.csv")
    write_round_issue_cumulative(ctx, r, pair_agg,
                                 name=f"{prefix}_issue_cumulative.csv")
    write_round_defects(ctx, r, pair_agg, name=f"{prefix}_defects.csv")
    write_round_pairwise_defects(ctx, r, pair_agg, name_prefix=prefix)
    panel = {
        "label": label,
        "pre_champion": pre, "post_champion": post,
        "final_champion": _final,
        "aggregate": pair_agg, "selection": pair_sel,
        "report_only": bool(report_only), "artifact_prefix": prefix,
    }
    if extra:
        panel.update(extra)
    return panel


def materialize_revision_pair_panels(ctx: Ctx, r: int, agg: dict, field: list) -> dict:
    """Separate a{k}-vs-a{k}r pair panels when the revision audit is
    `on-with-both-judged`.

    These panels reuse the main judge sessions restricted to the two versions;
    they are diagnostic and never change the round's champion.
    """
    try:
        policy = write_audit_policy(ctx, None, "revision_audit_chain")
    except Exception:                                            # noqa: BLE001
        return {}
    if policy != "on-with-both-judged":
        return {}
    field_ids = {str(e.get("id")) for e in (field or []) if isinstance(e, dict)}
    try:
        _m, n = round_counts(ctx, r)
    except Exception:                                            # noqa: BLE001
        return {}
    panels = {}
    for j in range(1, int(n or 0) + 1):
        pre, post = revise_vid(j), repaired_vid(j)
        if pre not in field_ids or post not in field_ids:
            continue
        try:
            pair_agg = aggregate_round(ctx, r, [pre, post], base_rep_override=pre,
                                       projection_of=field_ids)
            panels[f"revision_a{j + 1}"] = record_audit_pair_panel(
                ctx, r, f"revision_a{j + 1}", pre, post, pair_agg,
                label=f"revision audit: {pre} vs {post}",
                prefix=f"round{r}_revision_pair_a{j + 1}")
        except Exception as e:                                    # noqa: BLE001
            print(f"[run] r{r} WARNING: could not build the {pre}/{post} pair panel: {e}")
    return panels


def _audit_pair_policy_value(ctx, rec: dict, kind: str) -> str:
    """The resolved audit policy for a writer record (record first, config next)."""
    raw = rec.get("write_audit")
    if raw is None:
        key = WRITE_AUDIT_CONFIG_KEYS.get(kind)
        if key:
            try:
                raw = write_audit_policy(ctx, None, key)
            except Exception:                                    # noqa: BLE001
                raw = None
    return str(raw or "").strip().lower()


def audit_pair_specs(ctx: Ctx, r: int) -> list:
    """The rewrite/integrate/conform pre/post pairs that earned a pair panel.

    A pair exists only when the writer audit ran with `on-with-both-judged` AND
    the accepted bounded repair changed the bytes AND verification did not
    withhold the repaired candidate. The pre-repair snapshot rides in the
    writer's `write_quality` result.
    """
    out = []
    _runs = getattr(ctx, "runs", None)
    if not callable(_runs):
        return out
    for rec in _runs(round_no=r):
        kind = str(rec.get("kind") or "")
        if kind not in ("rewrite", "integrate"):
            continue
        if rec.get("status") != "done":
            continue
        if _audit_pair_policy_value(ctx, rec, kind) != "on-with-both-judged":
            continue
        wq = rec.get("write_quality") if isinstance(rec.get("write_quality"), dict) else {}
        snap = wq.get("audit_prerepair") if isinstance(wq.get("audit_prerepair"), dict) else {}
        if not snap.get("snapshot"):
            continue
        post = str(rec.get("produces") or "")
        if not post:
            continue
        out.append({
            "key": f"{kind}_{post}",
            "stage": kind,
            "round": int(r),
            "pre_vid": audit_prerepair_vid(post),
            "post_vid": post,
            "writer_run": str(rec.get("id") or ""),
            "snapshot": str(snap.get("snapshot") or ""),
            "snapshot_digest": str(snap.get("digest") or ""),
        })
    if int(r) == 1 and callable(getattr(ctx, "run", None)):
        trec = ctx.run(TEMPLATE_REWRITE_DIRNAME)
        if isinstance(trec, dict) and trec.get("status") == "done" \
                and _audit_pair_policy_value(ctx, trec, "template-rewrite") \
                == "on-with-both-judged":
            wq = trec.get("write_quality") \
                if isinstance(trec.get("write_quality"), dict) else {}
            snap = wq.get("audit_prerepair") \
                if isinstance(wq.get("audit_prerepair"), dict) else {}
            if snap.get("snapshot"):
                out.append({
                    "key": "conform",
                    "stage": "conform",
                    "round": 1,
                    "pre_vid": audit_prerepair_vid(A1_ID),
                    "post_vid": A1_ID,
                    "writer_run": TEMPLATE_REWRITE_DIRNAME,
                    "snapshot": str(snap.get("snapshot") or ""),
                    "snapshot_digest": str(snap.get("digest") or ""),
                })
    return out


def _ensure_audit_pair_prerepair(ctx: Ctx, spec: dict) -> dict:
    """Publish (or reuse) the pre-repair derived version for one pair."""
    writer = ctx.run(spec["writer_run"])
    if not isinstance(writer, dict):
        raise RuntimeError(f"pair writer run {spec['writer_run']!r} has no record")
    rid = rid_for_fresh(int(spec["round"]), spec["pre_vid"])
    existing = ctx.run(rid)
    if isinstance(existing, dict) and existing.get("status") == "done" \
            and existing.get("produces") == spec["pre_vid"] \
            and existing.get("corpus_digest"):
        meta = existing.get("audit_prerepair") \
            if isinstance(existing.get("audit_prerepair"), dict) else {}
        if (meta.get("writer_run") == spec["writer_run"]
                and (not spec.get("snapshot_digest")
                     or meta.get("snapshot_digest") == spec.get("snapshot_digest"))):
            return existing
    snap = ctx.sandbox_of(writer) / str(spec.get("snapshot") or "")
    return publish_audit_prerepair(ctx, writer, snap,
                                   snapshot_digest=spec.get("snapshot_digest"))


def run_audit_pair_panels(ctx: Ctx, r: int, *,
                          cmd, timeout: int, jobs: int, retries: int,
                          manual: bool, nowait: bool, poll: int,
                          judge_cmd=None, judge_timeout=None,
                          judge_manual: bool = None,
                          retry_backoff: int = 0,
                          retry_backoff_max: int = 0) -> tuple:
    """Judge the rewrite/integrate/conform pre/post pairs in their own panel.

    The panel is report-only: its rows never enter the main field or change the
    champion. Returns (panels, gaps); a pair whose judges did not complete is a
    named gap, not a failed round.
    """
    specs = audit_pair_specs(ctx, r)
    panels, gaps = {}, []
    if not specs:
        return panels, gaps
    judges = round_judges(ctx, r)
    for spec in list(specs):
        try:
            _ensure_audit_pair_prerepair(ctx, spec)
        except Exception as exc:                                 # noqa: BLE001
            gaps.append({"pair": spec.get("key"),
                         "reason": f"pre-repair version could not be published: "
                                   f"{type(exc).__name__}: {exc}"})
            spec["_error"] = True
    specs = [s for s in specs if not s.get("_error")]
    ids = []
    for spec in list(specs):
        try:
            _ids = materialize_post_repair_judges(
                ctx, r, spec["pre_vid"], spec["post_vid"],
                pair_key=spec["key"], judges=judges)
            spec["judge_run_ids"] = list(_ids)
            ids.extend(_ids)
        except Exception as exc:                                 # noqa: BLE001
            gaps.append({"pair": spec.get("key"),
                         "reason": f"pair judge could not be materialized: "
                                   f"{type(exc).__name__}: {exc}"})
            spec["_error"] = True
    specs = [s for s in specs if not s.get("_error")]
    if not specs:
        return panels, gaps
    if callable(getattr(ctx, "save_state", None)):
        ctx.save_state()
    if ids:
        print(f"[run] r{r} audit pair panels: {len(specs)} pair(s) "
              f"({', '.join(s['key'] for s in specs)}), {len(ids)} judge session(s)")
        _ok, _paused = run_phase(
            ctx, ids,
            cmd=(cmd if judge_cmd is None else judge_cmd),
            timeout=(timeout if judge_timeout is None else judge_timeout),
            jobs=jobs, retries=retries,
            manual=(manual or bool(judge_manual)), nowait=nowait, poll=poll,
            label=f"r{r} audit pair judge",
            retry_backoff=retry_backoff,
            retry_backoff_max=retry_backoff_max)
    for spec in specs:
        try:
            pair_agg = aggregate_round(
                ctx, r, [spec["pre_vid"], spec["post_vid"]],
                judge_kind=POST_REPAIR_JUDGE_KIND, judges_override=judges,
                base_rep_override=spec["pre_vid"], pair_key=spec["key"])
            stats = pair_agg.get("stats") or {}
            if not all((stats.get(v) or {}).get("complete")
                       for v in (spec["pre_vid"], spec["post_vid"])):
                gaps.append({"pair": spec.get("key"),
                             "reason": "pair panel incomplete"})
                continue
            panels[spec["key"]] = record_audit_pair_panel(
                ctx, r, spec["key"], spec["pre_vid"], spec["post_vid"], pair_agg,
                label=(f"{spec['stage']} audit: {spec['pre_vid']} (pre-repair) vs "
                       f"{spec['post_vid']} (post-repair)"),
                prefix=f"round{r}_{spec['key']}_pair",
                extra={"source_stage": spec["stage"],
                       "writer_run": spec.get("writer_run"),
                       "judge_run_ids": list(spec.get("judge_run_ids") or [])})
            print(f"[run] r{r} pair panel {spec['key']}: "
                  f"{spec['pre_vid']} vs {spec['post_vid']} -> "
                  f"{panels[spec['key']].get('final_champion')}")
        except Exception as exc:                                 # noqa: BLE001
            gaps.append({"pair": spec.get("key"),
                         "reason": f"pair panel could not be aggregated: "
                                   f"{type(exc).__name__}: {exc}"})
    return panels, gaps


def select_champion(ctx: Ctx, r: int, agg: dict) -> dict:
    """D5: rank the round's fresh candidates AND its own base.

    The ranking itself is `derive_ranking`, a pure function of the round's
    recorded inputs (Rule 6's purity requirement). This adapter only resolves
    the ROUND'S structural inputs from `ctx` -- which fresh arms exist -- and
    attaches the REPORTED-only tiebreak inputs; it never decides the order.

    The fresh arms are this round's pool (M rewritten candidates wstruct1..wstructM/wsent1..wsentM and N
    reviewed-and-revised candidates a2..a{1+N}) plus the K integrated candidates
    i1..iK. The round's base A1_r is content-identical to one field member
    (the pristine original in round 1, the previous round's pinned champion
    later on), whose judges produced a full row for it; that row enters the
    ranking as the base. Two consequences, both intended:

      * a version the panel ranks BELOW the version the round started from can
        no longer be crowned (the round would otherwise take a step backwards
        even though the field still holds the incumbent), and
      * when the base wins, the round honestly reports "no demonstrable,
        non-regressing progress" and keeps the incumbent's content, exactly as
        the no-eligible-candidate fallback always did.

    Caption length and hand-off placeholders are ADVISORY: they are reported in
    the trace and the report and can never make a row ineligible.
    """
    stats = agg["stats"]
    base_rep = agg.get("base_rep")
    candidates = round_candidate_ids_run(ctx, r)
    # Resolve a fresh arm that deduplicated into a field member so that member
    # can compete in the arm's place (F005): `build_field`'s dropped map carries
    # the representative. Only pay for the walk when a candidate has no stats
    # row of its own; the ordinary full-panel round needs no resolution.
    _representatives = {}
    if any(c not in stats for c in candidates):
        _field, _dropped = build_field(ctx, r)
        _representatives = {str(d.get("id")): str(d.get("representative"))
                            for d in (_dropped or [])
                            if d.get("representative") and d.get("id") is not None}
    _census = (agg or {}).get("issue_census") or {}
    if _representatives:
        sel = derive_ranking(stats, candidates, base_rep, _census, r,
                             representatives=_representatives)
    else:
        sel = derive_ranking(stats, candidates, base_rep, _census, r)
    for t in sel["ranking"]:
        crit, writing, manual = candidate_tiebreak_inputs(ctx, r, t["id"])
        # Keep the selection trace on the SAME definition as the member table:
        # the base/original has no producing run, so its writing count comes
        # from the round's review (F12).
        if _missing_count(writing):
            if t.get("is_base") or t["id"] == A1_ID:
                _w = round_writing_remaining(ctx, r)
                if _w is not None and not _missing_count(_w):
                    writing = _w
            elif t["id"] == ORIGINAL_ID:
                _w = original_writing_remaining(ctx, r, agg)
                if _w is not None and not _missing_count(_w):
                    writing = _w
        t["critical_remaining"] = crit
        t["writing_remaining"] = writing
        t["manual_steps"] = manual
    # The per-row trace is built AFTER the enrichment: these three values are
    # reported there, and none of them ranks.
    if sel["ranking"]:
        for i, t in enumerate(sel["ranking"], 1):
            # A complete row can still carry a missing panel statistic (a legacy
            # or partial stats provider); format through guards so the report
            # adapter cannot abort after the champion was already derived.
            _med, _iqr = t.get("median"), t.get("iqr")
            _mean = (f"{t['mean']:.3f}" if isinstance(t.get("mean"), (int, float))
                     else "n/a")
            sel["trace"].append(
                f"  {i}. {t['id']}: median={_g(_med)} mean={_mean} "
                f"vs_original={_g(t['vs_original'])} vs_base={_g(t['vs_base'])} "
                f"burden={t.get('burden') if t.get('burden') is not None else 'n/a'} "
                + ("(crit/maj/min=-) " if not t.get("issues") else
                   "(crit/maj/min own/peer="
                   + "/".join(f"{t['issues'][g]['own']}/{t['issues'][g]['peer']}"
                              for g in ("critical", "major", "minor"))
                   + ") ")
                + f"iqr={_g(_iqr)} critical_remaining={t['critical_remaining']} "
                f"writing_remaining={t['writing_remaining']} "
                f"manual_steps={t['manual_steps']} "
                f"placeholders={t['author_placeholders'] or 0} "
                f"n={t['n']} digest={str(t.get('digest') or 'n/a')[:12]} "
                f"[{t.get('captions')}]")
    return sel


def _g(v) -> str:
    """Format a float-or-None stat for a trace line."""
    return f"{v:g}" if isinstance(v, (int, float)) else "n/a"


def _count_cell(v) -> str:
    """Format a tie-break count for the decision report ('-' when unknown).

    A missing count is the MISSING_TIEBREAK sentinel (+inf, "absence never wins
    a tie"), which must not be printed as a number -- in memory or in its strict-
    JSON spelling ("Infinity", which a reader that does not revive the sentinel
    hands back as a string).
    """
    if _missing_count(v) or not isinstance(v, (int, float)):
        return "-"
    return f"{v:g}"


def _missing_count(v) -> bool:
    """True when a reported count is absent (None, the +inf sentinel, or its JSON spelling)."""
    if v is None or isinstance(v, bool):
        return True
    if isinstance(v, float):
        return not math.isfinite(v)
    if isinstance(v, str):
        return v.strip().lower() in ("", "infinity", "+infinity", "-infinity", "inf", "nan")
    return False


def round_member_table_rows(ctx: Ctx, r: int, field: list, agg: dict, sel: dict,
                            champ_rep: str, single_candidate: bool = False) -> list:
    """The run's per-member summary table (header row, then one row per member).

    Every member gets its three evidence columns filled from the round's own
    records: `burden` is the exact weighted severity burden and the severity
    totals are the WHOLE raw issue census. `writing*` falls back to the round's frozen
    review for the rows that have no producing session to self-report it (the
    pristine original, the round's base), then to the producing run's own marker
    for an arm the ranking did not admit. A '-' therefore means "this root
    genuinely has no record", not "this member was not ranked". With
    ``single_candidate`` (a content-deduplicated one-member field), the judging
    cells are rendered ``N/A`` and the note states that the sole candidate was
    not judged.
    """
    st = agg["stats"]
    ranking_by_id = {row["id"]: row for row in (sel.get("ranking") or [])}
    for row in (sel.get("ranking") or []):
        if row.get("rep"):
            # the base row carries the stats of the content-identical member it
            # stands for (a1 -> orig in round 1, a1 -> the previous champion later)
            ranking_by_id.setdefault(str(row["rep"]), row)
    # Column order = the reporting order. The `member` column is the row
    # label; every column after the digest is REPORTED only and never ranked.
    rows = [["member", "burden", "median", "mean", "IQR", "digest", "n/expected",
             "vs_orig", "vs_base", "severity totals crit/maj/min", "writing*", "hand-off",
             "note"]]
    census = (agg or {}).get("issue_census") or {}
    for e in field:
        # A legacy/stale field list can name a member the aggregation has no
        # stats row for; render the row as "no record" ('-') instead of
        # aborting the report AFTER the round was pinned.
        s = st.get(e["id"]) or {}
        note = ""
        if e["id"] == champ_rep:
            note = "CHAMPION" if sel.get("champion") == e["id"] else \
                f"CHAMPION (=base {sel.get('champion')})"
        elif s.get("anti_regression_ok") is False:
            note = "ineligible (regressed vs original)"
        rank_row = ranking_by_id.get(e["id"]) or {}
        in_census = _census_row_measured(_census_row(str(e["id"]), census))
        rank_issues = rank_row.get("issues") or {}
        rank_nonzero = any(
            (int((rank_issues.get(sev) or {}).get("own") or 0)
             + int((rank_issues.get(sev) or {}).get("peer") or 0))
            for sev in ("critical", "major", "minor"))
        if rank_issues and (in_census or rank_nonzero):
            iss = rank_issues
        elif in_census:
            iss = champion_issue_summary(e["id"], agg)
        else:
            # An all-zero default dict is not a census: render '-' so "no
            # defects recorded" and "no census exists" stay distinguishable.
            iss = {}
        if iss:
            def _iss(sev):
                d = iss.get(sev) or {}
                return int(d.get("own") or 0) + int(d.get("peer") or 0)
            severity_cell = "/".join(str(_iss(sev))
                                     for sev in ("critical", "major", "minor"))
        else:
            severity_cell = "-"
        burden = rank_row.get("burden")
        if burden is None and in_census:
            burden = burden_int_from_counts(
                severity_counts_from_census(e["id"], census))
        writing = rank_row.get("writing_remaining")
        if _missing_count(writing):
            if rank_row.get("is_base") or e["id"] == A1_ID:
                # the round's review inspected exactly this package (the base)
                writing = round_writing_remaining(ctx, r)
            elif e["id"] == ORIGINAL_ID:
                writing = original_writing_remaining(ctx, r, agg)
            elif is_fresh_vid(e["id"]):
                writing = candidate_tiebreak_inputs(ctx, r, e["id"])[1]
        rows.append([e["id"],
                     f"{burden}" if burden is not None else "-",
                     f"{s['median']:g}" if s.get("median") is not None else "-",
                     f"{s['mean']:.2f}" if s.get("mean") is not None else "-",
                     f"{s['iqr']:g}" if s.get("iqr") is not None else "-",
                     (str(s.get("digest") or "")[:12] or "-"),
                     (f"{s['n']}/{s['expected_n']}"
                      if s.get("n") is not None and s.get("expected_n") is not None
                      else "-"),
                     f"{s['vs_original']:g}" if s.get("vs_original") is not None else "-",
                     f"{s['vs_base']:g}" if s.get("vs_base") is not None else "-",
                     severity_cell, _count_cell(writing),
                     f"{s.get('author_placeholders') or 0}", note])
    if single_candidate:
        # A content-deduplicated one-member field has NO judged scores: the
        # member table still names the candidate and its package evidence, but
        # every judging cell is explicitly N/A rather than a misleading 0 or '-'.
        for row in rows[1:]:
            row[1] = row[2] = row[3] = row[4] = "N/A"
            row[6] = row[7] = row[8] = row[9] = "N/A"
            row[12] = "CHAMPION — ONLY CANDIDATE, NOT JUDGED"
    return rows


def pin_champion(ctx: Ctx, r: int, champ_id: str, agg: dict, sel: dict = None) -> dict:
    """Copy the round's champion into pinned/<r>_<champion_id>/ and register it.

    The pinned set grows monotonically with ONE pin record per round -- the id
    is `r<round>_<champion>`, so the chain names the round that produced each
    champion, and a round that re-crowns its base keeps the same bytes under the
    new round's id. Content deduplication happens in the FIELD (`build_field`
    drops a later member whose documents are identical to an earlier one), which
    is what Rule 5's "content-identical candidates are one candidate" needs: a
    second pin is a round record, not a second candidate.
    The documents/ directory is swapped in atomically so a retried round can
    never leave a mix of old and new pinned content on disk.
    """
    pid = pin_id_for(r, champ_id)
    if not _safe_state_segment(pid):
        # The champion id is state-derived data, not a trusted path component:
        # `..`/a slash escaped pins/ and created directories outside the root.
        die(f"refusing to pin '{champ_id}': its pin id {pid!r} is not one safe "
            f"path component under {ctx.pins_dir}")
    dst = ctx.pins_dir / pid
    docs = dst / "documents"
    tmp = dst / "documents.tmp"
    if tmp.is_symlink() or tmp.exists():
        rmtree_force(tmp)
    build_corpus_dir(ctx, r, champ_id, tmp)
    tmp.mkdir(parents=True, exist_ok=True)
    manifest = corpus_dir_manifest(tmp)  # the run digest's rule
    if not manifest["count"]:
        die(f"refusing to pin '{champ_id}': its corpus is empty (no documents were found in "
            f"{', '.join(str(s) for s, _p, _e in corpus_sources(ctx, r, champ_id)) or 'no source'})")
    digest = manifest_digest(manifest)
    recorded = recorded_version_digest(ctx, r, champ_id)
    if not recorded and champ_id == A1_ID:
        # A round base is materialized from its source pin (or the original)
        # and the a1 run records that source digest; a root created before
        # corpus_digest existed still carries it. Use it rather than skipping
        # the identity comparison entirely.
        recorded = ((ctx.run(rid_for_fresh(r, A1_ID)) or {}).get("base_source_digest"))
    if not recorded:
        die(f"refusing to pin '{champ_id}': the version has no recorded corpus digest; "
            f"re-run the round or repair the record")
    if digest != recorded:
        die(f"internal inconsistency: the pinned copy of '{champ_id}' hashes to {digest[:12]} "
            f"but its run recorded {str(recorded)[:12]}")
    # Rule 5, belt and braces: the bytes pinned MUST be the bytes the panel
    # scored. `derive_ranking` refuses to crown a candidate with no panel row of
    # its own, so this normally cannot fire; if a future path ever hands this
    # function a champion whose judged row carries a different digest, refuse to
    # publish it rather than pinning a never-judged corpus.
    _judged = (((agg or {}).get("stats") or {}).get(
        ((sel or {}).get("champion_rep") or champ_id)))
    _judged_digest = str((_judged or {}).get("digest") or "")
    if _judged_digest and _judged_digest != digest:
        die(f"refusing to pin '{champ_id}': its pinned corpus hashes to {digest[:12]} but the "
            f"panel scored {_judged_digest[:12]}; a version that was not judged cannot win "
            f"(rule 5)")
    if docs.is_dir() and manifest_digest(corpus_dir_manifest(docs)) == digest:
        rmtree_force(tmp)          # idempotent resume: identical already
    else:
        if docs.exists():
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            superseded = unique_path(ctx.pins_dir / "_superseded" / f"{pid}.{stamp}")
            superseded.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(docs), str(superseded))
        os.replace(tmp, docs)
    st = stats_row_for(agg, champ_id)
    cap_info = caption_info_for(ctx, r, champ_id) or scan_captions_in_sources(
        [(docs, "", ())], limit=caption_limit_of(ctx))
    meta = {"id": pid, "round": int(r), "source_id": champ_id, "digest": digest,
            "content_fingerprint": effective_content_fingerprint(ctx, r, champ_id),
            "rule_version": BOOKKEEPING_RULE_VERSION,
            "produced_by_run": rid_for_fresh(r, champ_id) if is_fresh_vid(champ_id) else None,
            "created": utcnow(),
            "champion_stats": {k: st.get(k) for k in ("n", "median", "mean", "iqr",
                                                      "vs_original", "vs_base",
                                                      "anti_regression_ok",
                                                      "author_placeholders")},
            "captions": cap_info,
            "placeholders": placeholder_info_for(ctx, r, champ_id)}
    write_json_atomic(dst / "meta.json", meta)
    # A round has ONE pin (the docstring's contract). Re-deciding the round with
    # a DIFFERENT champion used to append a second pin for the same round while
    # `build_field` adds every pin with round < r, so the superseded version
    # re-entered later fields and could win again (F096). Drop every other pin
    # for this round from the registry and archive its directory under
    # pins/_superseded/ (evidence is kept, never deleted).
    superseded_pins = [p for p in (ctx.state.get("pinned") or [])
                       if p.get("id") != pid and int(p.get("round") or 0) == int(r)]
    if superseded_pins:
        for old in superseded_pins:
            old_id = str(old.get("id") or "")
            if _safe_state_segment(old_id):
                old_dir = ctx.pins_dir / old_id
                if old_dir.is_dir():
                    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                    superseded = unique_path(
                        ctx.pins_dir / "_superseded" / f"{old_id}.{stamp}")
                    superseded.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(old_dir), str(superseded))
        superseded_ids = {str(p.get("id") or "") for p in superseded_pins}
        ctx.state["pinned"] = [p for p in (ctx.state.get("pinned") or [])
                               if str(p.get("id") or "") not in superseded_ids]
    cur = find_pin(ctx, pid)
    if cur is None:
        ctx.state["pinned"].append(meta)
        ctx.log("pinned", pid, digest)
    else:
        for i, p in enumerate(ctx.state["pinned"]):
            if p.get("id") == pid:
                ctx.state["pinned"][i] = meta
    return meta


def find_winner(ctx: Ctx, r: int) -> dict:
    """The published-winner record for a round (reports/round<r>_winner.json)."""
    rec = read_json(ctx.reports_dir / f"round{int(r)}_winner.json")
    return rec if isinstance(rec, dict) else {}


def publish_winner(ctx: Ctx, r: int, champ_id: str, pin: dict, agg: dict) -> dict:
    """Publish the round's winner as <root>/round<r>_winner/ (documents at its
    top level), in addition to the content-addressed pin.

    This is the copy a human opens, so it must never drift from what the judges
    scored and what the next round's base was built from: the digest is
    verified against the pin's, the swap is atomic, and a displaced copy is
    archived under <root>/_superseded/ rather than deleted.
    """
    dst = winner_dir_of(ctx, r)
    tmp = ctx.root / (WINNER_DIR_FMT.format(r=int(r)) + ".tmp")
    if tmp.is_symlink() or tmp.exists():
        rmtree_force(tmp)
    build_corpus_dir(ctx, r, champ_id, tmp)
    tmp.mkdir(parents=True, exist_ok=True)
    manifest = corpus_dir_manifest(tmp)  # the run digest's rule
    if not manifest["count"]:
        die(f"refusing to publish a round {r} winner: the champion '{champ_id}' has an empty "
            f"corpus")
    digest = manifest_digest(manifest)
    if not pin.get("digest"):
        die(f"refusing to publish a round {r} winner: the pin records no corpus digest; "
            f"re-run the round or repair the record")
    pin_digest = _resolved_pin_digest(ctx, r, pin, current=digest)
    if digest != pin_digest:
        die(f"internal inconsistency: the round {r} winner copy hashes to {digest[:12]} but its "
            f"pin recorded {str(pin_digest)[:12]}")
    if dst.is_dir() and manifest_digest(corpus_dir_manifest(dst)) == digest:
        rmtree_force(tmp)                      # idempotent resume: identical already
    else:
        if dst.exists():
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            aside = unique_path(superseded_dir_of(ctx) / f"{dst.name}.{stamp}")
            aside.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(dst), str(aside))
        os.replace(tmp, dst)
    st = stats_row_for(agg, champ_id)
    rec = {"round": int(r), "winner_id": champ_id, "directory": dst.name, "digest": digest,
           "pin": pin.get("id"), "created": utcnow(),
           "stats": {k: st.get(k) for k in ("n", "median", "mean", "iqr", "vs_original",
                                            "vs_base", "anti_regression_ok",
                                            "author_placeholders")},
           "note": "this is the same content as the round's pin; both are verified by "
                   "`run`/`decide`, and any mismatch is refused"}
    write_json_atomic(ctx.reports_dir / f"round{int(r)}_winner.json", rec)
    ctx.log("winner-published", dst.name, f"winner={champ_id} digest={digest[:12]}")
    return rec


def finalize_round(ctx: Ctx, r: int, field: list, dropped: list, agg: dict,
                   sel: dict, pin: dict) -> dict:
    rrec = ctx.round_rec(r)
    winner = find_winner(ctx, r) or {}
    # A stop record exempts the rounds AFTER it from certification. Once a
    # later round is actually decided, the record is stale: keeping it made
    # `decide` sign a run that had resumed past the stop with configured
    # rounds still incomplete.
    _stop_raw = ctx.state.get("stopped_early")
    _stop = _stop_raw if isinstance(_stop_raw, dict) else {}
    if _stop and int(_stop.get("after_round") or 0) < int(r):
        ctx.state.pop("stopped_early", None)
        print(f"[run] round {r} was decided after the recorded early stop at round "
              f"{_stop.get('after_round')}; the stale stop record is cleared")
    # Freeze the ranking inputs that produced this decision. `decide` re-derives
    # the ranking from them, so pruning old sandboxes cannot flip a champion.
    tiebreak_inputs = {}
    for row in (sel.get("ranking") or []):
        _val = {"critical_remaining": row.get("critical_remaining"),
                "writing_remaining": row.get("writing_remaining"),
                "manual_steps": row.get("manual_steps")}
        if row.get("id") is not None:
            tiebreak_inputs[str(row.get("id"))] = _val
        # The decision report looks the frozen inputs up by the version id
        # (`rep`), while the ranking row's `id` is the field id (base row
        # id='a1', rep='orig'). Store both keys so the base column is not lost
        # (F44).
        if row.get("rep") is not None and str(row.get("rep")) not in tiebreak_inputs:
            tiebreak_inputs[str(row.get("rep"))] = _val
    # A round that is decided now is no longer pending for a previous cause:
    # stale panel_gaps/incomplete_detail would otherwise make `status` and the
    # decision report claim the round was never decided (F06).
    rrec.pop("panel_gaps", None)
    rrec.pop("incomplete_detail", None)
    m, n = round_counts(ctx, r)
    small_m, large_m = round_rewrite_split(ctx, r)
    # Freeze the WHOLE plan, not only the rewrite/revise counts: the integrator
    # mask decides which integration arms exist, and the judge count decides the
    # panel every row must complete. `decide` recomputes both, so a later config
    # edit must not look like a missing arm / a stale panel.
    mask = round_integrators(ctx, r)
    integrated = round_integrated_run_ids(ctx, r, m, n)
    csel = str(sel.get("champion_select") or round_champion_select(ctx, r))
    auto_promoted = bool(sel.get("auto_promoted"))
    # Keep this round's review deliverables (finding list, discovery output) so the
    # next round can carry them forward and the operator keeps them after a prune.
    # Done BEFORE the record is frozen: the archive is best-effort (it must never
    # fail the round), but a failure is a real loss of the next review's required
    # prior-round input, so it is recorded on the round record instead of being a
    # console line only.
    review_archive_error = None
    try:
        archive_review_outputs(ctx, r)
    except Exception as e:                                      # noqa: BLE001
        review_archive_error = str(e)
        print(f"[run] round {r} WARNING: could not archive the review outputs: {e}")
        recover_stage_incident(
            "ARTIFACT_INCOMPLETE", f"round {r} review archive", e,
            action="preserve the live review and retry archiving from it",
            effect="the next review may need the live sandbox or restored archive",
        )
    # Scan EVERY run of this round, not only the round_run_plan: the judge
    # wave (and the journal response on the last round) runs outside the plan
    # and can itself be tolerated. Missing it here would let a panel certify a
    # round whose judge used a failed trial. A stale record whose run has since
    # been retried successfully is removed.
    _tol_runs = [rec["id"] for rec in ctx.runs(round_no=r)
                 if rec.get("tolerated_fail") and rec.get("status") == "done"]
    if _tol_runs:
        rrec["tolerated_fail"] = {
            "mode": "on", "failed_runs": _tol_runs,
            "note": ("stage(s) exhausted their retries; the best failed trial (most "
                     "required output files, then fewest FAIL messages) was used -- "
                     "PROVISIONAL, never certified"),
        }
    else:
        rrec.pop("tolerated_fail", None)
    if rrec.get("tolerated_fail"):
        # The decision must carry the tolerated stages (a best failed trial was
        # used) so `decide` can refuse certification and the round JSON/report
        # name what was salvaged instead of presenting a clean round.
        sel = dict(sel)
        sel["tolerated_fail"] = dict(rrec["tolerated_fail"])
    _audit_both_gaps = audit_both_judged_gaps(ctx)
    rrec.update({
        "status": "done", "completed": utcnow(),
        "audit_both_judged_gaps": list(_audit_both_gaps),
        "audit_panels": sel.get("audit_panels") or {},
        "plan": {"rewrites": m, "small_rewrites": small_m,
                 "large_rewrites": large_m, "revises": n,
                 "pool": round_pool_ids(m, n, small_m, large_m),
                 "integrated": integrated, "integrators": mask,
                 "review_scope": round_review_scope(ctx, r),
                 "judges": round_judges(ctx, r),
                 "post_repair_judges": round_post_repair_judges(ctx, r),
                 "champion_select": csel,
                 "judges_enabled": judges_enabled_spec(ctx, r) or JUDGES_ENABLED_ALL},
        "field": [e["id"] for e in field],
        "field_entries": field, "field_dropped": dropped,
        "field_size": agg["field_size"], "scores_per_version": agg["scores_per_version"],
        "stats": agg["stats"], "diagnostics": agg["diagnostics"], "selection": sel,
        "base_id": agg.get("base_id"), "base_rep": agg.get("base_rep"),
        "auto_promoted": auto_promoted, "judged": not auto_promoted,
        "certified": (False if auto_promoted or rrec.get("tolerated_fail")
                      else rrec.get("certified")),
        "champion": sel["champion"],
        "champion_rep": sel.get("champion_rep") or sel["champion"],
        "champion_run": (rid_for_fresh(r, sel["champion"]) if is_fresh_vid(sel["champion"])
                         else None),
        "pin_id": pin["id"], "pin_path": f"{PIN_DIRNAME}/{pin['id']}",
        "pin_digest": pin["digest"],
        "winner_dir": winner.get("directory"),
        "winner_digest": winner.get("digest"),
        "tiebreak_inputs": tiebreak_inputs,
        "anti_regression_rule": agg.get("anti_regression_rule")
        or vs_original_rule_of(ctx),
        "pipeline_version": VERSION,
        # None when the review deliverables were archived; otherwise the reason
        # they were NOT, so the loss is visible in the record `status`/`decide`
        # read (the archive itself stays best-effort).
        "review_archive_error": review_archive_error,
    })
    write_json_atomic(ctx.reports_dir / f"round{r}.json",
                      {"round_record": rrec, "aggregation": agg, "selection": sel})
    ctx.log("round-done", f"round{r}", f"champion={sel['champion']} pin={pin['id']}")
    return rrec


# =====================================================================
# STALENESS / INVALIDATION
# =====================================================================

def round_is_done(ctx: Ctx, r: int) -> bool:
    return ctx.round_rec(r).get("status") == "done"


def sweep_artifacts(ctx: Ctx, cmd: list = None, timeout: int = 0) -> list:
    """Adopt runs left pending whose completion signal already exists (manual-mode
    completions, or a previous crashed orchestrator).

    The signal is the agent-written marker (rewrite/guided-review/revise/integrate) or a parseable
    scores.json (judge) -- never a bare non-empty output directory.

    An adopted run whose postcheck fails on REPAIRABLE bookkeeping gets the same one
    scoped repair session any other attempt gets (`cmd` is the round's agent
    command): a finished 45-minute review must not be discarded because two seeded
    tables were left undisposed, which is exactly what the 2026-09-22 roots did.
    """
    adopted = []
    for rec in ctx.runs():
        if rec["status"] != "pending" or rec["kind"] == "a1":
            continue
        if not completion_signal_exists(ctx, rec):
            continue
        bump_attempt(rec)
        bump_stage_attempt(rec)
        postcheck(ctx, rec, source="adopted (completion signal already on disk)")
        if rec["status"] != "done" and cmd:
            problems = repairable_artifact_failure(ctx, rec)
            if problems:
                run_repair_session_now(ctx, rec, problems, cmd, timeout)
        adopted.append(rec["id"])
        print(f"[sweep] {rec['id']}: {'done' if rec['status'] == 'done' else 'FAILED'} "
              f"({'; '.join((rec.get('postcheck') or {}).get('errors', []))[:160] or 'ok'})")
    if adopted:
        ctx.log("sweep-adopted", detail=", ".join(adopted))
        ctx.save_state()
    return adopted


def invalidate_from_round(ctx: Ctx, r: int, reason: str) -> list:
    """Reset round r and every later round; their pins are dropped from state.

    Pinned DIRECTORIES stay on disk as archives (nothing is deleted), but they
    no longer participate in any field: the content-addressed chain is rebuilt
    from round r onwards. Downstream runs are marked stale so the next `run`
    rebuilds their sandboxes from the new content.
    """
    R = ctx.rounds_count()
    touched = []
    # F137: a certified decision and its published corpus are the
    # answer for the OLD chain. Once a round is invalidated their pins/rounds no
    # longer exist, so archive them instead of leaving certified bytes on disk
    # until a later `decide` happens to overwrite them.
    _stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    # Every decision-derived report must move with decision.json: leaving a
    # STALE certified DECISION_REPORT.md beside the rebuilt chain made `status`
    # advertise a superseded answer (F098).
    _decision_names = ("decision.json", "DECISION_REPORT.md", "raw_scores.csv",
                       "NAMED_GAPS.md", "REVISION_VERIFY_WARNINGS.md")
    _decision = ctx.reports_dir / "decision.json"
    _decision_reports = [ctx.reports_dir / name for name in _decision_names]
    _clean_artifacts = sorted(
        p for p in ctx.root.iterdir()
        if decision_artifact_name_matches(ctx, p.name))
    if any(p.exists() for p in _decision_reports) or _clean_artifacts:
        _aside = unique_path(superseded_dir_of(ctx) / f"decision_artifacts.{_stamp}")
        _aside.mkdir(parents=True, exist_ok=True)
        for _p0 in _decision_reports:
            if _p0.exists():
                with contextlib.suppress(OSError):
                    shutil.move(str(_p0), str(_aside / _p0.name))
        for _p in _clean_artifacts:
            with contextlib.suppress(OSError):
                shutil.move(str(_p), str(_aside / _p.name))
    for rr in range(int(r), int(R) + 1):
        rec = ctx.round_rec(rr)
        # A round that is being rebuilt must not leave a stale "winner" sitting
        # under --root: archive the published copy (and its record) instead.
        published = contained_under(
            ctx.root, rec.get("winner_dir") or WINNER_DIR_FMT.format(r=int(rr)))
        wjson = ctx.reports_dir / f"round{int(rr)}_winner.json"
        if published.is_dir() or wjson.exists():
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            aside = unique_path(superseded_dir_of(ctx) / f"round{int(rr)}_winner.{stamp}")
            aside.mkdir(parents=True, exist_ok=True)
            if published.is_dir():
                shutil.move(str(published), str(aside / published.name))
            if wjson.exists():
                shutil.move(str(wjson), str(aside / wjson.name))
        rec["status"] = "pending"
        for k in ("champion", "champion_rep", "champion_run", "pin_id", "pin_path", "pin_digest",
                  "field", "field_entries", "field_dropped", "stats", "selection", "diagnostics",
                  "completed", "winner_dir", "winner_digest", "tiebreak_inputs", "panel_gaps",
                  "base_id", "base_rep", "plan", "pipeline_version",
                  "judges_enabled", "auto_promoted", "judged", "certified",
                  "review_archive_error"):
            rec.pop(k, None)
        for run_rec in ctx.runs(round_no=rr):
            touched.append(run_rec["id"])
            if run_rec["status"] == "done":
                run_rec["status"] = "stale"
                run_rec["last_error"] = f"stale: {reason}"
                run_rec["stale_reason"] = reason
                # The accepted package may be rebuilt; its post-revise chain
                # record describes the old bytes and must not suppress the
                # chain on the next acceptance.
                run_rec.pop("revision_audit", None)
                run_rec.pop("revision_repair", None)
                run_rec.pop("revision_chain", None)
    # A stop record describes the OLD chain: after this round is re-run with a
    # better champion, `decide` must not certify the superseded no-progress
    # observation as a final answer (F016).
    _stop = ctx.state.get("stopped_early")
    if isinstance(_stop, dict):
        try:
            _after = int(_stop.get("after_round") or 0)
        except (TypeError, ValueError):
            _after = int(r)
        if _after >= int(r):
            ctx.state.pop("stopped_early", None)
            ctx.log("stop-cleared", detail=f"round {r} invalidated the recorded stop")
    ctx.state["pinned"] = [p for p in (ctx.state.get("pinned") or [])
                           if int(p.get("round") or 0) < int(r)]
    ctx.log("invalidated-from-round", detail=f"round {r}: {reason}")
    return touched


def _migrate_run_corpus_provenance(ctx: Ctx, rec: dict) -> bool:
    """Migrate one run's recorded digest/fingerprint to the current corpus
    rule when only the bookkeeping classification changed (F45).

    A genuine byte/path change still fails the later comparison; only a legacy
    recorded value that exactly reproduces under a recorded predicate version is
    mapped to the current rule. Returns True when the record was updated.
    """
    changed = False
    r = int(rec.get("round") or 0)
    rv = rec.get("corpus_rule_version")
    try:
        vid = freshness_vid(rec)
    except Exception:                                               # noqa: BLE001
        vid = None
    if vid and rec.get("corpus_digest"):
        resolved = resolve_recorded_corpus_digest(
            ctx, r, vid, rec["corpus_digest"], rv)
        if resolved and resolved != rec["corpus_digest"]:
            rec["corpus_digest"] = resolved
            rec["corpus_rule_version"] = BOOKKEEPING_RULE_VERSION
            changed = True
    if vid and rec.get("content_fingerprint"):
        resolved_fp = resolve_recorded_corpus_fingerprint(
            ctx, r, vid, rec["content_fingerprint"], rv)
        if resolved_fp and resolved_fp != rec["content_fingerprint"]:
            rec["content_fingerprint"] = resolved_fp
            rec["corpus_rule_version"] = BOOKKEEPING_RULE_VERSION
            changed = True
    if rec.get("kind") == "a1" and rec.get("base_source_digest"):
        base_resolved = resolve_recorded_corpus_digest(
            ctx, r, A1_ID, rec["base_source_digest"], rv)
        if base_resolved and base_resolved != rec["base_source_digest"]:
            rec["base_source_digest"] = base_resolved
            rec["corpus_rule_version"] = BOOKKEEPING_RULE_VERSION
            changed = True
    if rec.get("kind") == "judge":
        tid = rec.get("target_id")
        if rec.get("target_digest") and tid:
            resolved = resolve_recorded_corpus_digest(
                ctx, r, str(tid), rec["target_digest"], rv)
            if resolved and resolved != rec["target_digest"]:
                rec["target_digest"] = resolved
                rec["corpus_rule_version"] = BOOKKEEPING_RULE_VERSION
                changed = True
        for fd in rec.get("field_digests") or []:
            if not isinstance(fd, dict) or not fd.get("digest") or not fd.get("id"):
                continue
            fd_rv = fd.get("rule_version", rv)
            resolved = resolve_recorded_corpus_digest(
                ctx, r, str(fd["id"]), fd["digest"], fd_rv)
            if resolved and resolved != fd["digest"]:
                fd["digest"] = resolved
                rec["corpus_rule_version"] = BOOKKEEPING_RULE_VERSION
                changed = True
    return changed


def _migrate_root_corpus_provenance(ctx: Ctx) -> bool:
    """Migrate the root-level original/template digests to the current rule."""
    st = getattr(ctx, "state", None)
    if not isinstance(st, dict):
        return False
    changed = False
    try:
        tpl = st.get("template_stage")
        tpl_ok = isinstance(tpl, dict) and bool(tpl.get("ok"))
        orig_digest = st.get("original_digest")
        orig_fp = st.get("original_content_fingerprint")
        t_digest = tpl.get("digest") if tpl_ok else None
        t_fp = tpl.get("content_fingerprint") if tpl_ok else None
        # Resolve every recorded value under the versions recorded BEFORE this
        # migration updates any shared version field. Resolving the fingerprint
        # after writing `rule_version=current` for the digest made the legacy
        # fingerprint look like genuine drift and left it unmigrated.
        live_orig_digest = working_original_digest(ctx) if orig_digest else None
        live_orig_fp = working_original_fingerprint(ctx) if orig_fp else None
        live_t_digest = working_original_digest(ctx) if t_digest else None
        live_t_fp = working_original_fingerprint(ctx) if t_fp else None

        orig_changed = False
        if orig_digest and live_orig_digest and live_orig_digest != orig_digest:
            st["original_digest"] = live_orig_digest
            orig_changed = True
        if orig_fp and live_orig_fp and live_orig_fp != orig_fp:
            st["original_content_fingerprint"] = live_orig_fp
            orig_changed = True
        if orig_changed:
            changed = True
            # Claim the current rule only when every recorded root-level field
            # now matches its current-rule value; a genuine content drift stays
            # legacy so the other field can still resolve on a later pass.
            if ((not orig_digest
                 or st.get("original_digest") == live_orig_digest)
                    and (not orig_fp
                         or st.get("original_content_fingerprint") == live_orig_fp)):
                st["original_rule_version"] = BOOKKEEPING_RULE_VERSION

        if tpl_ok:
            tpl_changed = False
            if t_digest and live_t_digest and live_t_digest != t_digest:
                tpl["digest"] = live_t_digest
                tpl_changed = True
            if t_fp and live_t_fp and live_t_fp != t_fp:
                tpl["content_fingerprint"] = live_t_fp
                tpl_changed = True
            if tpl_changed:
                changed = True
                if ((not t_digest or tpl.get("digest") == live_t_digest)
                        and (not t_fp or tpl.get("content_fingerprint") == live_t_fp)):
                    tpl["rule_version"] = BOOKKEEPING_RULE_VERSION
    except Exception:                                               # noqa: BLE001
        pass
    return changed


def reconcile_inputs(ctx: Ctx) -> tuple:
    """Content-addressed staleness check.

    Every completed run's read-only inputs (and, for content-producing runs,
    its deliverable corpus) are re-hashed against what was recorded when the
    sandbox was built. A mismatch in an INCOMPLETE round marks the run stale so
    the next `run` rebuilds it; a mismatch inside a COMPLETED round is a
    blocking error, because that round's champion (and every pin chained onto
    it) would otherwise be silently mixed with content that changed.

    Recorded content digests are first migrated across a bookkeeping-classifier
    change when they reproduce exactly under the recorded predicate version, and
    a run previously marked stale only by that legacy mismatch is restored
    (F45). The caller persists state only after all prerequisite checks pass.
    """
    stale, blocking = [], []
    migrated = _migrate_root_corpus_provenance(ctx)
    for rec in ctx.runs():
        status = rec.get("status")
        if rec.get("kind") == "a1":
            if _migrate_run_corpus_provenance(ctx, rec):
                migrated = True
            continue
        if status == "done":
            if _migrate_run_corpus_provenance(ctx, rec):
                migrated = True
        elif status == "stale":
            reason = str(rec.get("stale_reason") or "")
            if ("changed after the run" in reason
                    or "changed after this judge ran" in reason):
                if _migrate_run_corpus_provenance(ctx, rec) and \
                        not run_input_problems(ctx, rec):
                    rec["status"] = "done"
                    rec.pop("stale_reason", None)
                    rec.pop("last_error", None)
                    migrated = True
    for rec in ctx.runs():
        if rec["kind"] == "a1" or rec["status"] != "done":
            continue
        probs = run_input_problems(ctx, rec)
        if not probs:
            continue
        detail = "; ".join(probs)[:500]
        if round_is_done(ctx, rec["round"]):
            blocking.append(f"{rec['id']} (round {rec['round']}): {detail}")
        else:
            rec["status"] = "stale"
            rec["last_error"] = f"stale: {detail}"
            rec["stale_reason"] = detail
            rec.pop("revision_audit", None)
            rec.pop("revision_repair", None)
            rec.pop("revision_chain", None)
            stale.append(rec["id"])
    if stale:
        ctx.log("stale-marked", detail=", ".join(stale))
    if migrated:
        try:
            ctx._corpus_provenance_migrated = True
        except Exception:                                           # noqa: BLE001
            pass
    return stale, blocking


def run_input_problems(ctx: Ctx, rec: dict) -> list:
    """Read-only integrity problems for one completed run's frozen inputs.

    Shared by `reconcile_inputs` (which marks incomplete rounds stale) and
    `evidence_integrity` (which lets `decide` audit the on-disk evidence
    without mutating anything).

    A sandbox that is no longer on disk (pruned with `prune`, or removed by
    hand) yields NO problem: its inputs cannot be verified any more, which is
    not the same statement as "they changed". `evidence_integrity` reports that
    situation as `missing` for the same reason, and calling it a content change
    here made `prune` permanently block every later `run` (the affected runs are
    already `done`, so there was no failing run for `retry` to reset either).
    """
    if hash_checks_skipped():
        # `--skip-hash`: neither `reconcile_inputs` nor `evidence_integrity` can
        # see drift; both report the skip through hash_skip_note().
        return []
    if not ctx.sandbox_of(rec).is_dir():
        return []
    probs = input_mismatches(ctx, rec)
    _rv = rec.get("corpus_rule_version")
    if rec["kind"] in ("rewrite", "revise", "integrate") and rec.get("corpus_digest"):
        vid = freshness_vid(rec)
        cur = recompute_corpus_digest(ctx, rec["round"], vid)
        wanted = resolve_recorded_corpus_digest(
            ctx, rec["round"], vid, rec["corpus_digest"], _rv, current=cur)
        if cur != wanted:
            probs.append(f"deliverable corpus changed after the run "
                         f"({cur[:12]} != {str(rec['corpus_digest'])[:12]})")
    if rec["kind"] == "judge":
        tid = rec.get("target_id")
        if rec.get("target_digest") and tid:
            cur = recompute_corpus_digest(ctx, rec["round"], tid)
            wanted = resolve_recorded_corpus_digest(
                ctx, rec["round"], tid, rec["target_digest"], _rv, current=cur)
            if cur != wanted:
                probs.append(f"target version '{tid}' changed after this judge ran "
                             f"({cur[:12]} != {str(rec['target_digest'])[:12]})")
        for fd in rec.get("field_digests") or []:
            if not fd.get("digest"):
                continue
            cur = recompute_corpus_digest(ctx, rec["round"], fd["id"])
            wanted = resolve_recorded_corpus_digest(
                ctx, rec["round"], str(fd["id"]), fd["digest"],
                fd.get("rule_version", _rv), current=cur)
            if cur != wanted:
                probs.append(f"field member '{fd['id']}' changed after this judge ran "
                             f"({cur[:12]} != {str(fd['digest'])[:12]})")
    return probs


def evidence_integrity(ctx: Ctx) -> tuple:
    """Non-mutating audit of every completed run's frozen inputs and outputs.

    Returns (changed, missing). `decide` treats `changed` as a hard problem
    (exit 5) because a sandbox edited after a round -- which `run` would already
    refuse to continue from -- must not be presented as the decision's evidence.
    A sandbox that was deleted (e.g. to reclaim disk) is reported as `missing`
    instead: the audit cannot verify it, but pruning old sandboxes is a normal
    operation, so it does not fail the decision.
    """
    changed, missing = [], []
    for rec in ctx.runs():
        if rec["kind"] == "a1" or rec["status"] != "done":
            continue
        if not ctx.sandbox_of(rec).is_dir():
            missing.append(f"{rec['id']}: sandbox is missing (evidence not verifiable)")
            continue
        for prob in run_input_problems(ctx, rec):
            changed.append(f"{rec['id']}: {prob}")
    return changed, missing


def decide_advisories(ctx: Ctx) -> dict:
    """Advisory roll-ups for the decision report (never scoring inputs).

    Two facts about a version are worth seeing next to the decision even though
    neither may change a score: files an agent DROPPED and the orchestrator
    restored (`backfill`), and runs that ended without a completed visual
    verification. Reporting them here is what keeps "the invariant was restored
    mechanically" from quietly erasing how it was broken.
    """
    recovery, visual = [], []
    for rec in ctx.runs():
        _backfill = rec.get("backfill")
        restored = ((_backfill.get("restored") if isinstance(_backfill, dict) else None) or [])
        if restored:
            recovery.append({"run": rec.get("id"),
                             "version": rec.get("produces") or rec.get("id"),
                             "count": len(restored), "files": sorted(restored)[:8]})
        # `postcheck` is schema-accepted as any JSON value; `.get` on a scalar
        # aborted the advisory roll-up before the decision report existed.
        _post = rec.get("postcheck")
        warns = ((_post.get("warnings") if isinstance(_post, dict) else None) or [])
        if not isinstance(warns, (list, tuple)):
            warns = []
        if any(("not visually verified" in str(w).lower()
                or "no pdf renderer" in str(w).lower()) for w in warns):
            visual.append(rec.get("id"))
    return {"recovery": recovery, "visual_not_verified": sorted(visual)}


# =====================================================================
# EXECUTION ENGINE
# =====================================================================

def _agent_cmd_override(agent_cmd_arg: str, use_env: bool = True):
    """The explicitly supplied command ('' -> None), validated as a JSON argv."""
    if agent_cmd_arg:
        try:
            cmd = json.loads(agent_cmd_arg)
            if isinstance(cmd, list) and cmd:
                return [str(x) for x in cmd]
        except ValueError:
            pass
        die("--agent-cmd must be a JSON argv list, e.g. '[\"myagent\",\"--flag\"]'", code=2)
    env = os.environ.get("PAPER_AGENT_CMD") if use_env else None
    if env:
        try:
            cmd = json.loads(env)
            if isinstance(cmd, list) and cmd:
                return [str(x) for x in cmd]
        except ValueError:
            pass
        die("PAPER_AGENT_CMD is set but is not a valid JSON argv list")
    return None


def _adapter_missing(argv: list, label: str) -> None:
    """Die when a provider adapter expected beside the driver is absent."""
    if not argv or Path(argv[0]).is_file():
        return
    # A frozen root's own driver cannot run sync-code (it refuses by design),
    # so name the maintained checkout when we can identify it.
    _snap = frozen_snapshot_root()
    _origin = str((_snap or {}).get("origin_path") or "")
    _where = (f"python3 {shlex.quote(_origin)} sync-code --root <root>"
              if _origin and Path(_origin).is_file()
              and not frozen_snapshot_root(_origin)
              else "run `sync-code` from the maintained checkout -- not from this "
                   "root's frozen paper_refine_pipeline.py")
    die(f"the {label} adapter is missing next to the driver: {argv[0]}\n"
        f"       A root created before the adapter existed must be synced first:\n"
        f"       {_where}\n"
        f"       (or recreate the root from the maintained tree).")


def resolve_agent_cmd(agent_name: str, agent_cmd_arg: str, use_env: bool = True):
    """Resolve a LEGACY `--agent` name to its command (unchanged behaviour)."""
    override = _agent_cmd_override(agent_cmd_arg, use_env=use_env)
    if override:
        return override
    if agent_name in AGENT_PRESETS:
        # Not AGENT_PRESETS directly: a codex session also needs the MCP
        # approval overrides, or its tools are denied before the model can use
        # them (see MCP_APPROVALS). The preset's CLI is then read for the one
        # capability a preset cannot express as a flag: the DeepSeek Harness's
        # one-shot form (see dsh_harness_problem).
        argv = agent_argv(agent_name)
        if agent_name in ("qwen", "dots"):
            _adapter_missing(argv, agent_name)
        harness_problem = dsh_harness_problem(argv)
        if harness_problem:
            die(harness_problem)
        return argv
    die(f"unknown agent '{agent_name}'; use {'|'.join(AGENT_CHOICES)}, PAPER_AGENT_CMD, "
        f"or --agent-cmd")


def resolve_agent_model_cmd(harness: str, model: str, agent_cmd_arg: str,
                            use_env: bool = True, api_key_env: str = None,
                            model_name: str = None, prep_json: str = None):
    """Resolve an explicit `--agent-harness`/`--agent-model` pair to a command.

    A custom `--agent-cmd`/`PAPER_AGENT_CMD` wins, exactly as it does for the
    legacy names; the pair then only labels the run. Otherwise the pair is
    validated against the wire-protocol support matrix before a session starts
    (so an unsupported combination fails once, not once per stage).
    """
    override = _agent_cmd_override(agent_cmd_arg, use_env=use_env)
    if override:
        return override
    argv = agent_argv_for(harness, model, api_key_env=api_key_env,
                          model_name=model_name, prep_json=prep_json)
    if (AGENT_MODELS.get(model) or {}).get("family") in ("qwen", "dots"):
        _adapter_missing(argv, model)
    else:
        _adapter_missing(argv, f"{harness}/{model}")
    harness_problem = dsh_harness_problem(argv)
    if harness_problem:
        die(harness_problem)
    return argv


# How long the `dsh --help` capability probe may boot before its process tree is
# killed (F139). A module constant (not a literal) so the probe's timeout path
# is testable without a 180 s wait.
DSH_PROBE_TIMEOUT_SECONDS = 180


def _probe_dsh_headless(exe: str) -> str:
    """Read the installed harness's own headless help ('' = it declares the contract).

    `dsh --profile headless --help` boots the profile and prints the one-shot
    app's own flags, which is exactly the property being checked; the boot also
    initializes a fresh $DSH_HOME once, serially, before the parallel wave (the
    harness does that on its first session anyway). Every failure mode of the
    probe itself -- the binary vanished, it hangs, it prints something we cannot
    read -- reports '' (see dsh_harness_problem).
    """
    try:
        # The probe is a TOOL run: give it its own process group and kill that
        # group on the timeout, exactly like every other tool call. Without it
        # `subprocess.run` killed only the direct `dsh` process and the Node
        # worker/MCP children it spawned survived the 180 s timeout, holding
        # $DSH_HOME locks/logs (F139). The timeout is recorded instead of
        # silently reading as "the build declares no contract".
        proc = subprocess.Popen([exe, "--profile", "headless", "--help"],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace",
                                **_tool_popen_kwargs())
        try:
            out, _ = proc.communicate(timeout=DSH_PROBE_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            # killpg reaches the children that stayed in the probe's group; a
            # helper that called setsid escaped it, so the subtree is collected
            # first (same walk the agent sessions use) and killed before the
            # group is signalled.
            for pid_ in reversed(_descendant_pids(proc.pid)):
                with contextlib.suppress(OSError):
                    os.kill(pid_, signal.SIGKILL)
            _kill_process_group(proc)
            with contextlib.suppress(Exception):
                proc.communicate(timeout=5)
            print(f"  [warn] the `dsh` headless capability probe timed out after "
                  f"{DSH_PROBE_TIMEOUT_SECONDS} s; its process tree was killed and the "
                  f"capability check is skipped (the sessions will speak for themselves)",
                  flush=True)
            return ""
        text = out or ""
    except Exception:                                                # noqa: BLE001
        return ""
    # The harness is a Node >= 22 application (`node:util` parseEnv): under an
    # older `node` on PATH it dies at import, and the box's own node may well be
    # the older one while the harness was installed by a newer one. That crash
    # names its own version, so it is read and reported -- otherwise every
    # session would fail with the same stack trace inside its own log.
    node = re.search(r"Node\.js v(\d+)\.", text)
    # Bound the digit run before int(): CPython refuses a >4300-digit string,
    # and a version that long is not a version. An implausible run is ignored
    # (the probe reports no refusal) instead of aborting the run probe (F41).
    _node_major = bounded_int(node.group(1), max_digits=3) if node else None
    if node and _node_major is not None and _node_major < 22:
        return ("the DeepSeek Harness cannot start under the `node` on PATH: `dsh` ran on "
                f"Node.js v{_node_major}, and the harness needs node >= 22 (its first "
                "import uses `node:util` parseEnv).\n"
                "       Install AND run it under the same newer node (`nvm use 22` && "
                "`npm i -g @deepseek-ai/dsh@alpha`, then run the pipeline with node 22 first "
                "on PATH), or run the stages on another backend (--manual, "
                "or --agent-cmd)")
    # The other half of the same mistake: the harness IS started by a newer node
    # than the one it was installed for, so its native binding does not match
    # (`npm i -g` under node 18, then a node-22 PATH). The package's own error
    # names it; the fix is a reinstall under the node that will run it.
    if "no usable native binding" in text.lower():
        return ("the DeepSeek Harness on PATH was installed for a different Node.js ABI than "
                "the `node` running it (`dsh: host preparation failed: No usable native "
                "binding found ...`), so it cannot boot.\n"
                "       Reinstall it under the node the pipeline will use (`nvm use 22` && "
                "`npm i -g @deepseek-ai/dsh@alpha`), or run the stages on another backend "
                "(--manual, or --agent-cmd)")
    if "headless" not in text.lower():
        return ""                        # not the app this preset speaks to: say nothing
    if "--json" in text and "stdin" in text:
        return ""
    # Name the half that is MISSING: the predicate refuses a build that lacks
    # either one, and reporting "declares neither" for a build that does carry
    # `--json` sent the operator looking for a flag it already answers.
    if "--json" not in text and "stdin" not in text:
        missing = "neither `--json` nor the stdin task form (`-`)"
    elif "--json" not in text:
        missing = "no `--json` flag (the event stream that carries the session id)"
    else:
        missing = "no stdin task form (`-`)"
    return ("the installed DeepSeek Harness cannot run this pipeline's sessions: "
            f"`dsh --profile headless` declares {missing} in its own help, so every "
            "session of this backend would fail with a usage error.\n"
            "       Upgrade it (`npm i -g @deepseek-ai/dsh@alpha`; the contract is "
            "verified against dsh 0.2.1-alpha.4 and 0.2.0-rc.2), run the stages on another "
            "backend (--manual), or point --agent-cmd at your own CLI")


_HARNESS_PROBE_CACHE = {}


def dsh_harness_problem(cmd) -> str:
    """Why the PRESET's harness argv cannot run a session ('' = no problem found).

    A preset can pin flags, not capabilities: `dsh` drives the harness's
    one-shot driver (the task on stdin, the `--json` event stream that carries
    the session id a continuation adopts), and only the BUILDS whose headless
    app declares that contract can honor it. A `dsh` that predates it would
    fail every session of a wave with the same usage error, so the argv is
    probed once per invocation and the gap is named before any session starts.
    Only a positive finding stops the run; a probe that cannot read the help
    (a custom --agent-cmd, a wrapper, a hang, a missing binary) reports '' and
    lets the sessions speak for themselves.

    The answer is cached per RESOLVED BINARY (what `dsh` resolves to on PATH,
    plus the argv), not per name: a process that changes PATH between calls gets
    the verdict for the binary it is about to run, never another one's.
    """
    argv = [str(x) for x in (cmd or [])]
    exe = argv[0] if argv else ""
    key = (shutil.which(exe) or exe, tuple(argv))
    if key not in _HARNESS_PROBE_CACHE:
        if argv and os.path.basename(argv[0]).lower() == str(AGENT_PRESETS["dsh"][0]):
            _HARNESS_PROBE_CACHE[key] = _probe_dsh_headless(argv[0])
        else:
            _HARNESS_PROBE_CACHE[key] = ""
    return _HARNESS_PROBE_CACHE[key]


def agent_install_hint(cmd) -> str:
    """The extra guidance line for a preset whose CLI is not installed ('' if none).

    The Codex/Claude CLIs an operator already runs need no explanation; the
    DeepSeek Harness is a separate install (`dsh`), and its one-shot form is a
    property of the installed build -- so the "executable not found" errors name
    both the package and the npx form that needs no global install. Only a
    preset's own binary is answered for: a custom --agent-cmd points wherever
    the operator meant it to.
    """
    name = os.path.basename(str(cmd[0])).lower() if cmd else ""
    if name == str(AGENT_PRESETS["dsh"][0]):
        return ("\n       the DeepSeek Harness CLI (`dsh`, node >= 22) is not installed: "
                "`npm i -g @deepseek-ai/dsh@alpha`. Its own home ($DSH_HOME, default ~/.dsh) "
                "holds the model, the MCP servers and the DeepSeek credential "
                "(DEEPSEEK_API_KEY)")
    return ""


# One source of truth: the CLI/documented default. The attempt runner reads the
# environment first (`run --max-turns` writes it); this is only the fallback.
DEFAULT_MAX_TURNS = DEFAULTS["max_turns"]


def pipeline_max_turns() -> int:
    """The per-session model-turn cap (PAPER_PIPELINE_MAX_TURNS, default 3000).

    `run --max-turns` writes the value into the environment before any session
    starts, so the attempt runner reads one source of truth. A long-horizon
    stage legitimately runs hundreds or thousands of turns; the cap exists to
    stop a LOOP, not to shorten a healthy session. 0 disables it.
    """
    raw = (os.environ.get("PAPER_PIPELINE_MAX_TURNS") or "").strip()
    try:
        value = int(raw) if raw else DEFAULT_MAX_TURNS
    except (TypeError, ValueError):
        value = DEFAULT_MAX_TURNS
    return value if value > 0 else 0


class _TurnCounter:
    """Count the harness's turn-end events and stop the session at the cap.

    A harness that streams NDJSON (`dsh --json`, the default agent) emits one
    `turn_end`/`status: turn_end` event per model turn. The counter parses those
    events from stdout and kills the whole process tree once the session has
    used more than `cap` turns: a varied loop is otherwise bounded only by the
    stage timeout. A harness without a per-turn signal leaves `count` at 0, and
    the attempt record states the cap was not enforced for that stream.
    """

    def __init__(self, cap: int, kill) -> None:
        self.cap = cap
        self.kill = kill
        self.count = 0
        self.hit = False
        self._buf = ""

    def feed(self, chunk: str) -> None:
        if self.hit or self.cap <= 0 or not chunk:
            return
        self._buf += chunk
        # A line that never ends must not grow the buffer without bound.
        if len(self._buf) > 1_000_000:
            self._buf = self._buf[-65536:]
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            event = _parse_event(line)
            if event is None:
                continue
            if not _is_turn_end(event):
                continue
            self.count += 1
            if self.count > self.cap:
                self.hit = True
                self.kill()
                return


class _StreamCapture:
    """A live view of one pipe reader's captured output (F30).

    A timed-out descendant that left the agent's process group can keep the
    stdout/stderr pipe open, so its reader thread stays blocked and the attempt
    record ended up EMPTY with no truncation marker -- the failure evidence was
    lost. The reader publishes its growing buffer as it reads, so the caller can
    snapshot what arrived even when the reader never returns.
    """

    def __init__(self):
        self.chunks: list = []
        self.size = 0
        self.tail_chunks: list = []
        self.tail_cap = 0
        self.done = None

    def snapshot(self) -> tuple:
        """(kept text, total characters read, tail text) of what has arrived."""
        if self.done is not None:
            return self.done
        tail = ("".join(list(self.tail_chunks))[-self.tail_cap:]
                if self.tail_cap > 0 else "")
        return ("".join(list(self.chunks)), self.size, tail)


def _stream_result(capture) -> tuple:
    """The (kept, total, tail) triple of one captured pipe, live or finished."""
    if capture is None:
        return ("", 0, "")
    if isinstance(capture, _StreamCapture):
        return capture.snapshot()
    return capture


def _read_stream_capped(stream, cap: int, on_chunk=None, tail_cap: int = 0,
                        capture=None) -> tuple:
    """(kept text, total characters read, tail text) for one agent pipe.

    The overflow is DISCARDED as it arrives (the child is not blocked on a full
    pipe) and the caller is told the total so it can record the truncation. The
    agent's stdout/stderr used to be buffered whole by `communicate()`, so a
    verbose or looping agent could OOM the orchestrator or fill the root's disk
    with its transcript (F39).

    `tail_cap` additionally keeps the LAST `tail_cap` characters. The head is
    what the transcript log gets (the CLI banner and the session id live
    there); the TAIL is what the failure classifier gets, because a provider
    error, a guard sentence and the CLI's dying words are at the END. Reading
    only the head made the diagnosis depend on where in a >16 MiB transcript a
    phrase happened to land: two identical failures of a 39 MB and a 9 MB
    session were classified differently.
    """
    kept, size = [], 0
    tail: list = []
    tail_len = 0
    if capture is not None:
        # Share the live lists: the reader appends to them, so a snapshot taken
        # from another thread sees every chunk read so far.
        capture.chunks = kept
        capture.tail_chunks = tail
        capture.tail_cap = tail_cap
    try:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            if on_chunk is not None:
                # A counter must never break the transcript read itself.
                with contextlib.suppress(Exception):
                    on_chunk(chunk)
            if size < cap:
                kept.append(chunk[:cap - size])
            if tail_cap > 0:
                tail.append(chunk)
                tail_len += len(chunk)
                while len(tail) > 1 and tail_len - len(tail[0]) >= tail_cap:
                    tail_len -= len(tail.pop(0))
            size += len(chunk)
            if capture is not None:
                capture.size = size
    except (OSError, ValueError):
        pass
    finally:
        with contextlib.suppress(OSError, ValueError):
            stream.close()
    result = ("".join(kept), size, ("".join(tail)[-tail_cap:] if tail_cap > 0 else ""))
    if capture is not None:
        capture.done = result
    return result


def _proc_children(pid: int) -> list:
    """Best-effort live child PIDs of `pid` (POSIX /proc; [] where unavailable)."""
    kids = []
    try:
        entries = os.listdir("/proc")
    except OSError:
        return kids
    for ent in entries:
        if not ent.isdigit():
            continue
        try:
            with open(f"/proc/{ent}/stat", "rb") as fh:
                data = fh.read(4096).decode("utf-8", "replace")
        except OSError:
            continue
        # The `comm` field may contain spaces and parentheses, so parse the
        # fields AFTER its closing parenthesis: state, ppid, ...
        rest = data.rsplit(")", 1)[-1].split()
        if len(rest) >= 2 and rest[1].isdigit() and int(rest[1]) == pid:
            kids.append(int(ent))
    return kids


def _descendant_pids(root_pid: int) -> list:
    """Live descendants of `root_pid`, parents before children (F30).

    A descendant that calls setsid leaves the session's process GROUP, so the
    group kill below cannot reach it, and it can keep the agent's stdout/stderr
    pipe open for as long as it lives. The PPID chain still names it until its
    parent dies, so the whole subtree is collected BEFORE any signal is sent and
    SIGKILLed first. Best effort: no /proc, no walk (the group kill still runs).
    """
    out, queue, seen = [], [int(root_pid)], {int(root_pid)}
    while queue:
        cur = queue.pop(0)
        for kid in _proc_children(cur):
            if kid in seen:
                continue
            seen.add(kid)
            out.append(kid)
            queue.append(kid)
    return out


def _terminate_agent_tree(proc: subprocess.Popen, grace: float = 5.0) -> None:
    """Kill an agent session's WHOLE process group (see _execute_attempt_in).

    A timeout used to kill only the direct child: a codex/claude helper, a
    shell wrapping a build or a PowerShell/Word COM helper kept running, kept
    consuming CPU/quota and could keep writing into the sandbox after it had
    been renamed aside and a fresh attempt started. The session is started with
    `start_new_session=True`, so SIGTERM (then SIGKILL) to its process group
    reaches every descendant that did not deliberately leave the group.

    `grace` is the SIGTERM-to-SIGKILL window. The timeout path uses the
    five-second default; the Ctrl-C/SIGTERM handler uses a short window because
    the operator asked to stop now.
    """
    # os.getpgid/os.killpg are POSIX-only: on native Windows the attribute is
    # MISSING (AttributeError, not OSError), so a timed-out agent raised out of
    # the timeout handler and its tree kept running. The group kill happens only
    # where both calls exist; elsewhere proc.terminate()/proc.kill() is the
    # portable fallback.
    pgid = None
    if hasattr(os, "getpgid") and hasattr(os, "killpg"):
        try:
            pgid = os.getpgid(proc.pid)
        except OSError:
            # The leader may already have exited. With `start_new_session=True`
            # its PID is also the group id, so this still names the surviving
            # descendants (F11).
            pgid = proc.pid
    # A descendant that called setsid left the group: collect it first, while
    # its PPID chain still names it, and SIGKILL it before the group is
    # signalled (F30). Killing the children first also keeps them from being
    # reparented before the group signal lands.
    escaped = _descendant_pids(proc.pid) if pgid else []
    for pid_ in reversed(escaped):
        with contextlib.suppress(OSError):
            os.kill(pid_, signal.SIGKILL)
    try:
        if pgid:
            os.killpg(pgid, signal.SIGTERM)
        else:
            proc.terminate()
    except OSError:
        pass
    try:
        proc.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        pass
    # The LEADER exiting does not mean the group is gone: a child may ignore
    # SIGTERM and keep running. Always send SIGKILL to the whole group, even
    # when the leader already exited (F11).
    try:
        if pgid:
            os.killpg(pgid, signal.SIGKILL)
        else:
            proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


# Every agent process currently in flight. A terminal Ctrl-C sends SIGINT to
# the orchestrator's foreground process group, but each session is deliberately
# started in its OWN session (`start_new_session=True`) so a timeout can kill
# its descendants. That isolation also means a Ctrl-C does NOT reach the agent:
# without this registry the orchestrator exits and the agent keeps writing into
# a sandbox the next `run` will rebuild. The signal handler below terminates
# the registered trees and then re-raises, so cancellation is actually a stop.
_ACTIVE_AGENT_PROCS = set()
_ACTIVE_AGENT_LOCK = threading.RLock()
_AGENT_INTERRUPT_INSTALLED = False


def _register_active_agent(proc: subprocess.Popen, cpu_hit: threading.Event = None) -> bool:
    with _ACTIVE_AGENT_LOCK:
        if _ABORT_AGENT_LAUNCHES.is_set():
            return False
        _ACTIVE_AGENT_PROCS.add(proc)
        if cpu_hit is not None:
            _watch_agent_cpu_locked(proc, cpu_hit)
        return True


def _unregister_active_agent(proc: subprocess.Popen) -> None:
    with _ACTIVE_AGENT_LOCK:
        _ACTIVE_AGENT_PROCS.discard(proc)
        _CPU_WATCH.pop(proc, None)


def _active_agents_snapshot() -> list:
    with _ACTIVE_AGENT_LOCK:
        return list(_ACTIVE_AGENT_PROCS)


def terminate_active_agents(grace: float = 0.5) -> int:
    """Terminate every in-flight agent process tree; return how many were found.

    Idempotent: a process that the timeout path already killed is still in the
    registry until its worker's `finally` removes it, and a second kill is a
    no-op (the Popen pid is gone).
    """
    procs = _active_agents_snapshot()
    for proc in procs:
        _terminate_agent_tree(proc, grace=grace)
    return len(procs)


def install_agent_interrupt_handlers() -> bool:
    """Make Ctrl-C/SIGTERM terminate in-flight agent trees before exiting.

    Both signals raise KeyboardInterrupt so every existing interrupt path
    (run_phase/drive_round, p17.main) saves state; a SIGTERM used to raise
    SystemExit(143), which none of those handlers caught, so the in-flight
    attempt was lost and the run record was left inconsistent.

    Only the main thread may install signal handlers. The previous handlers are
    restored before the exception is raised, so a second Ctrl-C keeps its normal
    meaning (the first one has already stopped the agents). Returns True when
    this call installed them, False when they were already installed or the
    platform/thread cannot install them.
    """
    global _AGENT_INTERRUPT_INSTALLED
    if _AGENT_INTERRUPT_INSTALLED:
        return False
    if threading.current_thread() is not threading.main_thread():
        return False
    previous = {}
    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            previous[signum] = signal.getsignal(signum)
        except (OSError, ValueError):
            previous[signum] = signal.SIG_DFL

    def _handler(signum, _frame):
        terminate_active_agents()
        try:
            prev = previous.get(signum, signal.SIG_DFL)
            signal.signal(signum, prev if (callable(prev) or prev == signal.SIG_IGN)
                          else signal.SIG_DFL)
        except (OSError, ValueError):
            pass
        # SIGTERM deliberately raises the same exception as SIGINT: the only
        # state-saving paths in this process catch KeyboardInterrupt. The shell
        # still sees a non-zero status (p17 exits 130).
        raise KeyboardInterrupt

    installed = False
    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(signum, _handler)
            installed = True
        except (OSError, ValueError):
            continue
    _AGENT_INTERRUPT_INSTALLED = installed
    return installed


def effective_agent_model(cmd) -> dict:
    """A best-effort, secret-free label for the model a session will use.

    The legacy Codex/Claude/DSH presets own their model in the operator's CLI
    config; the pipeline cannot read it reliably and must not invent it. The
    native-model router and the Qwen/Dots adapters receive the model on their
    command line (or via their own environment variables), so those are
    recorded exactly. The returned dict is stored on the run record; `source`
    says whether the value is the effective model or a declaration that the CLI
    owns it.
    """
    argv = [str(x) for x in (cmd or [])]
    exe = os.path.basename(argv[0]).lower() if argv else ""

    def _arg(name: str, default: str = "") -> str:
        try:
            i = argv.index(name)
        except ValueError:
            return default
        return argv[i + 1] if i + 1 < len(argv) else default

    def _public_harness(name: str) -> str:
        return {"codex": "gpt-codex", "dsh": "dsh", "claude": "claude-code"}.get(
            name, name)

    if exe == "paper_model_agent.py" or "paper_model_agent" in exe:
        endpoint = _arg("--endpoint")
        if endpoint:
            prep = _arg("--prep-json", "")
            try:
                prep_keys = sorted(json.loads(prep)) if prep else []
            except (TypeError, ValueError):
                prep_keys = []
            return {"name": _arg("--model-name") or "default",
                    "endpoint": _model_runtime.redact_endpoint_url(endpoint),
                    "harness": _arg("--harness", "dsh"),
                    "api_key_env": _arg("--api-key-env", "PAPER_AGENT_MODEL_API_KEY"),
                    "prep_keys": prep_keys,
                    "source": "--agent-model(custom endpoint)/--agent-model-api-key"}
        model = _arg("--model", os.environ.get("PAPER_AGENT_MODEL") or "deepseek-flash")
        info = AGENT_MODELS.get(model) or {}
        return {"name": model, "id": info.get("id") or model,
                "harness": _arg("--harness", "dsh"),
                "source": "--agent-model/--agent-harness"}
    if exe == "paper_qwen_agent.py" or "paper_qwen_agent" in exe:
        harness = _arg("--harness") or os.environ.get("PAPER_QWEN_HARNESS") or "codex"
        return {"name": _arg("--model") or os.environ.get("PAPER_QWEN_MODEL") or "qwen3.8-27b",
                "harness": _public_harness(harness),
                "source": "PAPER_QWEN_MODEL/PAPER_QWEN_HARNESS or --agent-model/--agent-harness"}
    if exe == "paper_dots_agent.py" or "paper_dots_agent" in exe:
        harness = _arg("--harness") or os.environ.get("PAPER_DOTS_HARNESS") or "codex"
        return {"name": _arg("--model") or os.environ.get("PAPER_DOTS_MODEL") or "dots3-note-prev",
                "harness": _public_harness(harness),
                "source": "PAPER_DOTS_MODEL/PAPER_DOTS_HARNESS or --agent-model/--agent-harness"}
    return {"name": None, "harness": None,
            "source": "external CLI config (not recorded; the CLI owns the model)"}


def agent_session_env(sb: Path) -> dict:
    """Environment for one agent session, with MCP containment made explicit.

    The two DOCX MCP servers read `DOCX_MCP_ALLOWED_ROOTS`; unset means no
    containment (their README says so). The pipeline is the process that drives
    those servers, so it adds the session's own sandbox to whatever roots the
    operator configured (or sets the list to the sandbox when there is none).
    This cannot be a full OS sandbox: the agent CLI still needs its provider
    credential, and the pipeline must not guess which backend-specific
    variables are required. It does close the file-access hole the MCP tools
    otherwise leave open by default.
    """
    env = dict(os.environ)
    # An explicit --reasoning-effort reaches Claude Code through this variable
    # for every preset (the legacy preset and the adapters' claude route); the
    # other harnesses read the same variable from the shared runtime instead.
    _effort = _model_runtime.reasoning_effort_override()
    if _effort:
        env["CLAUDE_CODE_EFFORT_LEVEL"] = _effort
    sandbox = str(Path(sb).resolve())
    roots = [p for p in (env.get("DOCX_MCP_ALLOWED_ROOTS") or "").split(os.pathsep) if p]
    if sandbox not in roots:
        roots.append(sandbox)
    env["DOCX_MCP_ALLOWED_ROOTS"] = os.pathsep.join(roots)
    # The prompt's self-check fallbacks name environment variables, never a
    # machine path, and every one of them is INSIDE the root (rule 11): the
    # ROOT's frozen driver and the harness's read-only mount of the same bundle.
    # The setup-time origin used to be exported here; it is a maintained-checkout
    # path, so offering it made a session's behaviour depend on a tree the root
    # does not own.
    env["PAPER_PIPELINE_SELF"] = str(pipeline_self_path())
    env["PAPER_PIPELINE_MOUNT"] = HARNESS_PIPELINE_MOUNT
    return env


def _serve_selfcheck(sb: Path, rec: dict, stop: threading.Event) -> None:
    """Answer the sandbox's pre-flight requests from the ORCHESTRATOR.

    The sandbox holds a client only (`SELFCHECK_CLIENT_REL`), never the driver:
    the verdict is computed here, by the same in-process postcheck code the
    orchestrator already runs. The client's own fields are ignored -- the stage
    and run id come from `rec`, so a crafted request cannot probe another run.
    The request/result files are ordinary sandbox files, so this works inside a
    jail with no root mount, and standalone with no extra setup.
    """
    box = sb / SELFCHECK_TOOL_DIR / ".mailbox"
    request = box / "request.json"
    result = box / "result.json"
    seen = ""
    while not stop.wait(0.4):
        try:
            # Open ONCE with O_NOFOLLOW and fstat/read that same descriptor: the
            # old is_file/is_symlink/stat then read_text() let an agent swap the
            # path for a symlink or a huge file between the check and the read.
            with _open_regular_no_follow(request) as fh:
                if os.fstat(fh.fileno()).st_size > 8192:
                    # Rename the oversized request aside: `continue` re-opened
                    # the same file forever and never answered (F099).
                    with contextlib.suppress(OSError):
                        os.replace(request, box / f"request.oversized-{time.time_ns()}")
                    continue
                raw = fh.read(8193).decode("utf-8", "replace")
        except OSError:
            continue
        try:
            payload = json.loads(raw)
        except ValueError:
            continue
        request_id = str((payload or {}).get("id") or "") if isinstance(payload, dict) else ""
        if not request_id or request_id == seen:
            continue
        seen = request_id
        try:
            ok, errs, warns = sandbox_selfcheck(
                sb, str(rec.get("kind") or ""), str(rec.get("id") or ""),
                int(rec.get("round") or 0))
        except Exception as e:                                   # noqa: BLE001
            ok, errs, warns = False, [f"the pre-flight raised {type(e).__name__}: {e}"], []
        body = {"id": request_id, "ok": bool(ok),
                "errors": [str(e) for e in errs][:200],
                "warnings": [str(w) for w in warns][:200]}
        try:
            write_text_atomic(result, json.dumps(body, ensure_ascii=False))
        except OSError:
            pass


# A provider usage WINDOW (the five-hour plan window) is a pause, not a
# failure: the message carries a reset time. A permanent billing/quota refusal
# has no reset and may need operator action. A generic 429/rate limit is
# transient and stays on the harness retry budget. Keeping these classes apart
# is required: a bare 429 is not an account failure, and "You've hit your
# usage limit" is not a permanent billing refusal.
AGENT_USAGE_WINDOW_RE = re.compile(
    r"(?im)(?:"
    r"\byou[’']ve hit your usage limit\b"
    r"|^\s*(?:error|fatal)[:\s][^\n]*\busage\s+limit\b"
    r"|\bquota (?:has been )?(?:exceeded|exhausted)\b"
    r"|\b(?:usage|quota|plan)\b[^\n]{0,80}\b(?:try again|resets?|reset)\b"
    r"|\b(?:try again|resets?|reset)\b[^\n]{0,80}\b(?:usage|quota|plan)\b"
    r")")
AGENT_QUOTA_RE = re.compile(
    r"(?im)(?:"
    r"\binsufficient_quota\b"
    r"|\bcredit balance is too low\b"
    r"|\bpayment\s+required\b"
    r"|\bbilling[^\n]{0,60}\b(?:limit|exhausted|required|inactive)\b"
    r")")
AGENT_RATE_LIMIT_RE = re.compile(
    r"(?im)(?:"
    r"\b(?:http|status(?:\s+code)?)[:\s]+429\b"
    r"|\b429\b[^\n]{0,40}\btoo many requests\b"
    r"|\btoo many requests\b"
    r"|\brate[ _-]?limit(?:ed|ing|_error)?\b"
    r")")
AGENT_RESPONSE_LIMIT_RE = re.compile(
    r"(?im)(?:"
    r"\bincomplete response returned\b[^\n]*\bmax_output_tokens\b"
    r"|\bmax_output_tokens\b[^\n]{0,80}\b(?:incomplete|truncat(?:ed|ion)|reason)\b"
    r"|\bfinish_reason\s*=?\s*['\"]?length\b"
    r"|\bchat completion was truncated\b"
    r"|\btruncated\s*\(finish_reason\s*=?\s*['\"]?length"
    r")")


def agent_failure_detail(stdout: str = "", stderr: str = "", kind: str = "",
                         exclude=()) -> str:
    """The provider line that produced a `quota`/`response_limit` class.

    Bounded to one whitespace-normalised line so the run record names the
    actual refusal sentence instead of the Codex banner and prompt that precede
    it in stderr. Lives beside the attempt runner (not in p06) so every part
    stays under the 10,000-line bundle limit.
    """
    kind = str(kind or "")
    if kind == "quota_wait":
        pattern = AGENT_USAGE_WINDOW_RE
    elif kind == "quota":
        pattern = AGENT_QUOTA_RE
    elif kind == "rate_limit":
        pattern = AGENT_RATE_LIMIT_RE
    elif kind == "response_limit":
        pattern = AGENT_RESPONSE_LIMIT_RE
    else:
        return ""
    text = _agent_error_text(stdout, stderr, exclude)
    matches = [line.strip() for line in text.splitlines() if pattern.search(line)]
    if not matches:
        return ""
    line = " ".join(matches[-1].split())
    return line[:400] + (" [...]" if len(line) > 400 else "")


# Provider-scoped usage-window waits. A five-hour plan window is not a failed
# attempt: the thread pauses, keeps the sandbox, and runs the same session
# again after the reset. The registry is process-local; a restarted pipeline
# re-reads the provider message and waits again rather than spending a retry.
PROVIDER_QUOTA_WAIT_DEFAULT_SECONDS = 4 * 3600
_PROVIDER_WAIT_UNTIL = {}


def provider_quota_wait_default_seconds() -> float:
    """Fallback wait when the provider message names no reset time.

    The observed five-hour window was consumed in about one hour, so four
    hours is the default. `PAPER_PROVIDER_QUOTA_WAIT_SECONDS=0` disables the
    wait for a diagnostic/test invocation; it does not make the refusal a
    failure.
    """
    raw = os.environ.get("PAPER_PROVIDER_QUOTA_WAIT_SECONDS", "")
    if raw:
        try:
            value = float(raw)
        except (TypeError, ValueError):
            value = -1.0
        if value >= 0:
            return value
    return float(PROVIDER_QUOTA_WAIT_DEFAULT_SECONDS)


def provider_quota_wait_seconds(text: str, now=None) -> float:
    """Seconds to wait for a provider usage window, or the configured fallback.

    A reset time in the provider's message wins (`try again at 6:42 PM`,
    `reset at 18:42`, `retry after 4 hours`). Otherwise the 4-hour default is
    used. A clock time more than six hours away is treated as a stale/misread
    message, not as tomorrow's wait.
    """
    if isinstance(now, datetime):
        now_dt = now if now.tzinfo else now.astimezone()
    else:
        now_dt = datetime.fromtimestamp(time.time() if now is None else float(now)).astimezone()
    raw = " ".join(str(text or "").split())
    max_window = 6 * 3600
    if raw:
        rel = re.search(
            r"(?i)\b(?:try again|retry(?:-|\s)?after|resets?|reset)\b"
            r"[^\n]{0,40}?\b(\d+(?:\.\d+)?)\s*"
            r"(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h)\b", raw)
        if rel:
            value = float(rel.group(1))
            unit = rel.group(2).lower()
            if unit.startswith("h"):
                value *= 3600.0
            elif unit.startswith("m"):
                value *= 60.0
            return max(0.0, value + 30.0)
        clock = re.search(
            r"(?i)\b(?:try again|resets?|reset)\s+at\s+"
            r"(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)?\b", raw)
        if clock:
            hour = int(clock.group(1))
            minute = int(clock.group(2) or 0)
            suffix = (clock.group(3) or "").lower().replace(".", "")
            if suffix:
                if hour < 1 or hour > 12:
                    return max(0.0, provider_quota_wait_default_seconds())
                if suffix == "pm" and hour < 12:
                    hour += 12
                if suffix == "am" and hour == 12:
                    hour = 0
            if hour > 23 or minute > 59:
                return max(0.0, provider_quota_wait_default_seconds())
            candidate = now_dt.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if candidate <= now_dt:
                candidate += timedelta(days=1)
            wait = (candidate - now_dt).total_seconds()
            if 0 < wait <= max_window:
                return wait + 30.0
    return max(0.0, provider_quota_wait_default_seconds())


def provider_wait_key(rec: dict) -> tuple:
    """A provider/account-scoped key; sessions on the same account share a wait."""
    info = rec.get("agent_model") if isinstance(rec, dict) else None
    info = info if isinstance(info, dict) else {}
    return (str(info.get("harness") or rec.get("agent_harness") or "provider"),
            str(info.get("endpoint") or ""))


def provider_wait_remaining(rec: dict, now=None) -> float:
    key = provider_wait_key(rec)
    until = float(_PROVIDER_WAIT_UNTIL.get(key) or 0.0)
    return max(0.0, until - (time.time() if now is None else float(now)))


def set_provider_wait(rec: dict, until: float) -> tuple:
    key = provider_wait_key(rec)
    _PROVIDER_WAIT_UNTIL[key] = max(float(_PROVIDER_WAIT_UNTIL.get(key) or 0.0),
                                    float(until))
    return key


def _record_provider_wait(rec: dict, until: float, detail: str = "") -> None:
    """Record the pause on the run record and print one operator line."""
    waits = rec.get("provider_waits")
    if not isinstance(waits, list):
        waits = []
        rec["provider_waits"] = waits
    waits.append({
        "until": datetime.fromtimestamp(float(until), tz=timezone.utc).astimezone()
        .isoformat(timespec="seconds"),
        "seconds": round(max(0.0, float(until) - time.time()), 1),
        "detail": clip_error_line(str(detail or ""), 240),
    })
    if len(waits) > 20:
        del waits[:-20]
    when = datetime.fromtimestamp(float(until), tz=timezone.utc).astimezone()
    print(f"  [wait] {rec.get('id') or 'agent'}: provider usage window exhausted; "
          f"waiting until {when.isoformat(timespec='seconds')} -- working files are "
          f"preserved and this is not a failed attempt", flush=True)


def _sleep_provider_wait(key: tuple, until: float, clock=None, sleeper=None,
                         chunk: float = 60.0) -> None:
    clock = time.time if clock is None else clock
    sleeper = time.sleep if sleeper is None else sleeper
    while True:
        target = max(float(until), float(_PROVIDER_WAIT_UNTIL.get(key) or 0.0))
        remaining = target - clock()
        if remaining <= 0:
            return
        sleeper(min(chunk, remaining))


def run_with_provider_wait(run_once, rec: dict, clock=None, sleeper=None) -> dict:
    """Run `run_once`; a usage-window refusal pauses and reruns, never fails.

    The retry budget is untouched. A provider-scoped wait set by another
    session in the same process is honored before this session starts. The
    returned result is the first non-usage-window result, so the normal
    scheduler sees one attempt and one success/failure.
    """
    clock = time.time if clock is None else clock
    sleeper = time.sleep if sleeper is None else sleeper
    while True:
        key = provider_wait_key(rec)
        global_until = float(_PROVIDER_WAIT_UNTIL.get(key) or 0.0)
        if global_until > clock():
            _record_provider_wait(rec, global_until,
                                  "another session in this process is waiting for "
                                  "the same provider window")
            _sleep_provider_wait(key, global_until, clock, sleeper)
            continue
        result = run_once()
        if str((result or {}).get("failure_kind") or "") != "quota_wait":
            return result
        seconds = result.get("provider_wait_seconds")
        if not isinstance(seconds, (int, float)) or seconds < 0:
            seconds = provider_quota_wait_default_seconds()
        if seconds <= 0:
            return result
        until = clock() + float(seconds)
        set_provider_wait(rec, until)
        _record_provider_wait(rec, until, str((result or {}).get("error") or ""))
        _sleep_provider_wait(key, until, clock, sleeper)


def _execute_attempt_raw(sb: Path, rec: dict, cmd: list, timeout: int,
                        prompt_name: str = PROMPT_FILE, log_name: str = "_agent.log",
                        archive_marker: bool = True, attempt: int = None,
                        early_stop=None) -> dict:
    """Run one agent session in `sb` and return {rc, dur, error, log}.

    `prompt_name`/`log_name` let the scoped ARTIFACT-REPAIR session use its own
    prompt and its own transcript, and `archive_marker=False` keeps it from
    moving the stage attempt's completion marker aside: the repair edits the
    deliverables the postcheck reads, and that marker is one of them.
    """
    # The prompt lives in the AGENT-WRITABLE sandbox and is read at attempt
    # start: an unbounded `read_text()` on a planted huge file OOMed the
    # orchestrator and a FIFO blocked it before the agent launched (F38).
    logf = sb / log_name
    # What the model actually received and which command produced it: a run
    # record used to name only the agent PRESET, so a prompt edit or a different
    # model configuration left no trace on the attempt. The digest is over the
    # bytes read here (the same bytes piped to the CLI), not over PROMPT.md as
    # it may look later -- the sandbox is agent-writable.
    rec["agent_command"] = redact_argv(cmd)
    rec["prompt_file"] = prompt_name
    rec["agent_model"] = effective_agent_model(cmd)
    prompt = read_text_bounded(sb / prompt_name)
    if prompt is None:
        return {"rc": None, "dur": 0.0, "log": str(logf), "failure_kind": "",
                "error": (f"{prompt_name} could not be read (a symlink/non-regular file, "
                          f"unreadable, or over the byte budget); the attempt was not launched")}
    rec["prompt_sha256"] = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    # Snapshot the orchestrator's own previous-attempt record BEFORE the agent
    # launches. The sandbox is agent-writable, so reading it after the child
    # returns let an agent append its own error text and make the classifier
    # exclude the genuine failure line (F106).
    previous_errors = read_text_bounded(sb / "PREVIOUS_ATTEMPT_ERRORS.md")
    max_turns = pipeline_max_turns()
    rec["max_turns"] = max_turns
    turn_counter = None
    turn_cap_hit = False
    if archive_marker:
        # A previous attempt's marker must never be mistaken for this attempt's
        # result. When it could not be archived or removed, refuse to launch:
        # the stale marker would be read as THIS attempt's completion (F057).
        stale_failures = archive_stale_marker(sb, rec["id"], str(rec.get("kind") or ""))
        if stale_failures:
            return {"rc": None, "dur": 0.0, "log": str(logf),
                    "failure_kind": "stale_marker",
                    "error": ("the previous attempt's completion marker could not be "
                              "archived or removed (" + "; ".join(stale_failures)
                              + "); refusing to launch an attempt that could be scored "
                                "on stale evidence")}
    t0 = time.time()
    # The header is WRITTEN after the agent returns (the log is appended once), so
    # it must carry the time the attempt actually started -- it used to print
    # `utcnow()` at the end and call it "start", which made a 20-minute attempt
    # look like it began when it finished.
    started_at = utcnow()
    rec["last_attempt_started"] = started_at
    rc, out, err, exc = None, "", "", None
    out_tail = err_tail = ""
    truncation = ""
    try:
        # Popen + a process GROUP, not subprocess.run: a timeout must kill the
        # agent's descendants too (see _terminate_agent_tree).
        proc = subprocess.Popen(_cpu_limited_agent_command(cmd),
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, cwd=str(sb), text=True,
                                encoding="utf-8", errors="replace",
                                env=agent_session_env(sb),
                                start_new_session=True)
    except FileNotFoundError as e:
        proc = None
        # The same install hint the run banner's "not on PATH" errors carry: a
        # command that stages ONE session (conform, add-venue, the template-first
        # stage, the audits) reports the gap on this attempt's record instead, and
        # a missing DeepSeek Harness is not self-explanatory the way a missing
        # `codex` is.
        rc, exc = None, f"agent executable not found: {e}" + agent_install_hint(cmd)
    except Exception as e:  # noqa: BLE001
        proc = None
        rc, exc = None, f"execution error: {e}"
    service_stop = threading.Event()
    early_stopped = threading.Event()
    cpu_hit = threading.Event()
    if proc is not None:
        if not _register_active_agent(proc, cpu_hit):
            _terminate_agent_tree(proc, grace=0)
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                stream.close()
            return {"rc": None, "dur": 0.0, "log": str(logf),
                    "error": "agent launch interrupted by the orchestrator's CPU budget"}
        if max_turns:
            turn_counter = _TurnCounter(max_turns, lambda: _terminate_agent_tree(proc))
        if early_stop is not None:
            # Some auxiliary sessions (the venue inference) have a deliverable
            # that is complete before the agent chooses to exit. Poll it and
            # stop the tree once the predicate confirms the output on disk; a
            # false positive is still checked by the caller's postcheck/audit.
            def _watch_early_stop():
                while not service_stop.wait(1.0):
                    try:
                        if early_stop():
                            early_stopped.set()
                            _terminate_agent_tree(proc)
                            return
                    except Exception:                            # noqa: BLE001
                        continue

            threading.Thread(target=_watch_early_stop, daemon=True,
                             name="agent-early-stop").start()
        # The sandbox's pre-flight client is answered from here, out of process:
        # no pipeline code has to be readable inside the sandbox.
        threading.Thread(target=_serve_selfcheck, args=(sb, rec, service_stop),
                         daemon=True, name="selfcheck-service").start()
        # Stream both pipes through capped readers instead of `communicate()`:
        # the whole transcript used to be held in memory before it was appended
        # to _agent.log (F39).
        captured = {}
        readers = []

        def _feed():
            try:
                if prompt:
                    proc.stdin.write(prompt)
            except (BrokenPipeError, OSError, ValueError):
                pass
            finally:
                try:
                    proc.stdin.close()
                except (BrokenPipeError, OSError, ValueError):
                    pass

        feeder = threading.Thread(target=_feed, daemon=True)
        feeder.start()
        readers.append(feeder)
        pipe_readers = []
        for key, stream in (("out", proc.stdout), ("err", proc.stderr)):
            pipe_capture = _StreamCapture()
            captured[key] = pipe_capture

            def _pump(stream=stream, key=key, pipe_capture=pipe_capture):
                pipe_capture.done = _read_stream_capped(
                    stream, MAX_TOOL_OUTPUT_BYTES,
                    turn_counter.feed if (key == "out" and turn_counter is not None) else None,
                    tail_cap=EVIDENCE_TAIL_BYTES, capture=pipe_capture)
            reader = threading.Thread(target=_pump, daemon=True)
            reader.start()
            readers.append(reader)
            pipe_readers.append(reader)
        try:
            try:
                rc, exc = pausetime.wait(proc, timeout), None
            except subprocess.TimeoutExpired:
                _terminate_agent_tree(proc)
                rc, exc = None, f"TIMEOUT after {timeout}s"
            except Exception as e:  # noqa: BLE001
                _terminate_agent_tree(proc)
                rc, exc = None, f"execution error: {e}"
            cpu_signal = getattr(signal, "SIGXCPU", None)
            if cpu_signal is not None and rc in (-cpu_signal, 128 + cpu_signal):
                cpu_hit.set()
                _terminate_agent_tree(proc, grace=0)
            if early_stopped.is_set() and not cpu_hit.is_set():
                # The watcher terminated a session whose deliverable was
                # already complete; that is an orderly finish, not a failure.
                rc, exc = 0, None
                rec["early_stopped"] = True
            # ONE shared wait budget, not a full join per reader: a descendant
            # that escaped the process group can hold the pipe open, and two
            # 15 s joins turned a 1 s timeout into a 31 s stall (F30). The
            # readers publish what they read, so the transcript survives even
            # when a reader cannot return.
            deadline = time.monotonic() + 5.0
            for reader in readers:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                reader.join(remaining)
        finally:
            service_stop.set()
            _unregister_active_agent(proc)
        if cpu_hit.is_set():
            exc = f"agent session reached the {_SESSION_CPU_SECONDS}s local CPU budget"
        out, out_total, out_tail = _stream_result(captured.get("out"))
        err, err_total, err_tail = _stream_result(captured.get("err"))
        if rc in (126, 127) and err.startswith("paper-agent-exec: "):
            detail = err.removeprefix("paper-agent-exec: ").strip()
            if rc == 127:
                exc = f"agent executable not found: {detail}" + agent_install_hint(cmd)
            else:
                exc = f"execution error: {detail}"
            rc = None
        if any(reader.is_alive() for reader in pipe_readers):
            truncation += ("\n[TRANSCRIPT INCOMPLETE: the agent's stdout/stderr pipe was "
                           "still held open after the timeout (a descendant escaped the "
                           "process group); the transcript below is what had arrived when "
                           "the wait budget expired]\n")
        dropped = []
        if out_total > len(out):
            dropped.append(f"stdout {out_total} chars -> {len(out)}")
        if err_total > len(err):
            dropped.append(f"stderr {err_total} chars -> {len(err)}")
        if dropped:
            # APPEND, never assign: an attempt can both overflow the output cap
            # and have its pipe held open by an escaped descendant, and
            # overwriting the note above dropped the incomplete-pipe diagnosis
            # (F010) -- the transcript then looked like an ordinary cap.
            truncation += ("\n[OUTPUT TRUNCATED at " + f"{MAX_TOOL_OUTPUT_BYTES} chars per "
                           f"stream: " + ", ".join(dropped) + "]\n")
    turn_cap_hit = bool(turn_counter is not None and turn_counter.hit)
    rec["turn_cap_hit"] = turn_cap_hit
    # Whether this stream carried a per-turn signal at all: a silent or
    # single-shot harness has no turn_end event, so the cap cannot be counted
    # here (the attempt record says so instead of claiming enforcement).
    rec["turn_cap_enforced"] = bool(turn_counter is not None
                                    and turn_counter.count > 0)
    if turn_cap_hit and exc is None:
        exc = (f"the agent session hit the {max_turns}-turn cap "
               f"(PAPER_PIPELINE_MAX_TURNS={max_turns}); it is looping instead of "
               f"finishing the stage")
    dur = time.time() - t0
    # The transcript is the audit trail the operator reads after a failure, and
    # an agent can print anything (including a provider key) before it is
    # stopped. Redact known secret-shaped environment values, never the prompt or
    # the package text. The state record's argv is redacted at the same time.
    safe_cmd = " ".join(redact_argv(cmd))
    safe_out = redact_secrets(out)
    safe_err = redact_secrets(err)
    safe_exc = exc if exc is None else redact_secrets(exc)
    try:
        append_text_no_follow(logf,
                              f"\n===== attempt {attempt or next_attempt_number(rec)} "
                              f"start {started_at} =====\n"
                              f"cmd: {safe_cmd}{truncation}\n"
                              f"max_turns: {max_turns}\n--- stdout ---\n{safe_out}\n"
                              f"--- stderr ---\n{safe_err}\n"
                              f"===== rc={rc} dur={dur:.1f}s error={safe_exc} =====\n")
    except OSError:
        pass
    failure_kind = ""
    provider_wait_seconds = None
    # The prompt and the previous-attempt record are the ORCHESTRATOR's own
    # words, not provider evidence: a retry prompt quotes the prior failure
    # verbatim, and the record it points the agent at repeats it. An agent that
    # echoes or quotes either one used to make every retry look like a fresh
    # overflow, and to report the PREVIOUS attempt's guard sentence as the one
    # that stopped this one (see `agent_failure_kind`, `agent_runaway_reason`).
    agent_exclude = (prompt, previous_errors)
    if cpu_hit.is_set():
        failure_kind = "cpu_budget"
        record_recovery("CPU_BUDGET_EXCEEDED", str(rec.get("id") or sb.name), exc,
                        recovery_action="stop the session and apply the stage's retry policy",
                        outcome="failed", failure=exc,
                        affected_outputs=[str(logf)],
                        validation="the interrupted attempt did not complete normally",
                        output_effects="the attempt transcript was retained",
                        remaining_uncertainty="whether a fresh attempt will finish",
                        omissions=["completion of this session"], human_review=True)
    elif rc not in (0, None):
        # BOTH streams, unconditionally: a CLI that puts the provider's 413 on
        # stdout and an unrelated warning on stderr used to be classified as ""
        # because the stdout scan ran only when stderr was empty, and the retry
        # then resumed the same oversized session. The patterns are anchored to
        # error-shaped lines, so scanning stdout does not flag a manuscript that
        # merely mentions "payload too large".
        failure_kind = agent_failure_kind(out_tail, err_tail, exclude=agent_exclude)
    if failure_kind == "context_overflow":
        exc = ("the agent request exceeded the provider's payload/context limit "
               "(HTTP 413 / request too large); a continuation would resend the same "
               "oversized context, so a fresh attempt is required")
    elif failure_kind == "response_limit":
        _detail = agent_failure_detail(out_tail, err_tail, "response_limit",
                                       exclude=agent_exclude)
        exc = ("the provider truncated the model's response at its output-token "
               "limit (max_output_tokens) before the stage could finish; keep the "
               "final response short and write the completion marker before any "
               "closing summary"
               + (f": {_detail}" if _detail else ""))
    elif failure_kind == "quota_wait":
        _detail = agent_failure_detail(out_tail, err_tail, "quota_wait",
                                       exclude=agent_exclude)
        provider_wait_seconds = provider_quota_wait_seconds(
            _detail or err_tail or out_tail)
        exc = ("the provider's usage window is exhausted; the pipeline will wait "
               "for the recorded reset and resume this stage without spending a retry"
               + (f": {_detail}" if _detail else ""))
    elif failure_kind == "quota":
        _detail = agent_failure_detail(out_tail, err_tail, "quota",
                                       exclude=agent_exclude)
        exc = ("the provider refused the session for a permanent billing/quota "
               "reason; fix the account/billing or switch provider"
               + (f": {_detail}" if _detail else ""))
    elif failure_kind == "rate_limit":
        _detail = agent_failure_detail(out_tail, err_tail, "rate_limit",
                                       exclude=agent_exclude)
        exc = ("the provider rate limited the request (transient); the harness "
               "retry budget will back off and retry"
               + (f": {_detail}" if _detail else ""))
    elif failure_kind == "runaway":
        # The proxy stopped the session itself; keep its sentence, because it
        # names which cap tripped (turns, compactions, a repeated call).
        exc = agent_runaway_reason(err_tail, exclude=agent_exclude) or (
            "the agent session was stopped for looping instead of finishing the "
            "stage; a fresh attempt is required")
    if turn_cap_hit and not cpu_hit.is_set():
        # The ORCHESTRATOR stopped this session: the harness may have printed no
        # guard line, so the verdict is set from the counter, not from stderr.
        failure_kind = "runaway"
        exc = (f"the agent session hit the {max_turns}-turn cap "
               f"(PAPER_PIPELINE_MAX_TURNS={max_turns}); it is looping instead of "
               f"finishing the stage")
    if rc not in (0, None) and exc is None:
        # Carry the child's terminal error text into the record. A bare
        # `agent exited rc=7` hid a provider's `MISSING_CREDENTIAL` line, so the
        # run scheduler could not classify a deterministic auth refusal and
        # retried it (F006). Taking the head of a long prompt echo hid it again;
        # select the last credential/harness evidence line instead.
        _tail = agent_failure_evidence(out_tail, err_tail, agent_exclude)
        exc = (f"agent exited rc={rc}"
               + (": " + _tail if _tail else ""))
    # The same redaction applies to the error the run record and the console
    # keep: a process failure can quote a command line or a provider response.
    if exc is not None:
        exc = redact_secrets(exc)
    return {"rc": rc, "dur": dur, "error": exc, "log": str(logf),
            "failure_kind": failure_kind,
            "provider_wait_seconds": provider_wait_seconds}


def execute_wave(ctx: Ctx, ids: list, cmd: list, timeout: int, jobs: int,
                 write_retry_policy: dict = None) -> dict:
    results = {}
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
        futs = {}
        for rid in ids:
            rec = ctx.run(rid)
            if rec.get("kind") in WRITE_ARTIFACTS:
                rec["write_retry_policy"] = dict(write_retry_policy or {})
            futs[ex.submit(_execute_attempt_in, ctx.sandbox_of(rec), rec, cmd, timeout,
                           ctx=ctx)] = rid
        for fut in as_completed(futs):
            rid = futs[fut]
            try:
                results[rid] = fut.result()
            except _shared.ThresholdExceeded:
                raise
            except Exception as e:  # noqa: BLE001
                results[rid] = {"rc": None, "dur": 0.0, "error": f"executor error: {e}",
                                "log": None}
    return results


def _log_count(value):
    """A non-negative integer for the run log, or None (never invented)."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _guided_discovery_finding_count(ctx, rec) -> int:
    """X-* rows in the guided review's discovery round, or None when unreadable."""
    try:
        sb = ctx.sandbox_of(rec)
        doc = read_json(sb / GUIDED_REVIEW_DIR / "round2" / "findings_extra.json",
                        revive=False, lenient=True)
    except Exception:                                             # noqa: BLE001
        return None
    rows = doc.get("findings") if isinstance(doc, dict) else None
    if not isinstance(rows, list):
        return None
    return sum(1 for row in rows if isinstance(row, dict))


def _stage_finding_counts(ctx, rec) -> str:
    """A report-only `  findings: ...` suffix for a stage-completion log line.

    Reads the run's own marker summary / audit counters. It never feeds
    selection, ranking, gates or the decision; a missing count is omitted,
    not invented.
    """
    kind = str(rec.get("kind") or "")
    summ = rec.get("summary") if isinstance(rec.get("summary"), dict) else {}

    def n(key):
        return _log_count(summ.get(key))

    parts = []
    if kind == "guided_review":
        total = n("findings_total")
        if total is not None:
            sev = []
            for key, label in (("critical_found", "critical"),
                               ("major_found", "major"),
                               ("minor_found", "minor")):
                val = n(key)
                if val is not None:
                    sev.append(f"{label} {val}")
            parts.append(f"{total}"
                         + (f" ({', '.join(sev)})" if sev else ""))
            discovery = _guided_discovery_finding_count(ctx, rec)
            if discovery is not None:
                parts.append(f"discovery findings {discovery}")
    elif kind == "cold_start_review":
        total = n("findings")
        if total is not None:
            extra = []
            for key, label in (("verified", "verified"), ("areas", "areas")):
                val = n(key)
                if val is not None:
                    extra.append(f"{label} {val}")
            parts.append(f"{total}"
                         + (f" ({', '.join(extra)})" if extra else ""))
    elif kind in ("review_finding_filtering", "audit"):
        total = n("findings_total")
        if total is not None:
            extra = []
            for key, label in (("confirmed", "confirmed"),
                               ("dropped", "dropped"), ("added", "added")):
                val = n(key)
                if val is not None:
                    extra.append(f"{label} {val}")
            parts.append(f"{total}"
                         + (f" ({', '.join(extra)})" if extra else ""))
    elif kind == "revision_audit":
        ra = (rec.get("revision_audit")
              if isinstance(rec.get("revision_audit"), dict) else {})
        rows = _log_count(ra.get("rows"))
        if rows is not None:
            parts.append(f"repair rows {rows}")
    elif kind == "revision_repair":
        total = n("rows_total")
        if total is not None:
            extra = []
            for key, label in (("confirmed", "confirmed"),
                               ("rejected", "rejected")):
                val = n(key)
                if val is not None:
                    extra.append(f"{label} {val}")
            parts.append(f"repair rows {total}"
                         + (f" ({', '.join(extra)})" if extra else ""))
    elif kind == "repair_verify":
        verdict = rec.get("repair_verify") or {}
        rows, blocked = _log_count(verdict.get("rows")), _log_count(verdict.get("blocked"))
        if rows is not None and blocked is not None:
            parts.append(f"residual rows {rows}, blocked {blocked}")
    elif kind == "revise":
        total = n("findings_total")
        if total is not None:
            fixed = n("fixed")
            parts.append(f"{total}"
                         + (f" (fixed {fixed})" if fixed is not None else ""))
    elif kind == "integrate":
        vals = []
        for key, label in (("ported", "ported"), ("kept_base", "kept-base"),
                           ("shared_defects_left", "shared-left")):
            val = n(key)
            if val is not None:
                vals.append(f"{label} {val}")
        if vals:
            parts.append(", ".join(vals))
    elif kind == "champion_audit":
        ca = (rec.get("champion_audit_result")
              if isinstance(rec.get("champion_audit_result"), dict) else {})
        repairs = _log_count(ca.get("repairs"))
        if repairs is not None:
            parts.append(f"repairs {repairs}")
    return ("  findings: " + "; ".join(parts)) if parts else ""


def apply_results(ctx: Ctx, results: dict) -> None:
    for rid in sorted(results, key=nat_key):
        res = results[rid]
        rec = ctx.run(rid)
        bump_attempt(rec)
        bump_stage_attempt(rec)
        # `started` is the agent launch time recorded by _execute_attempt_raw,
        # NOT the moment apply_results runs after the agent, audit and postchecks
        # have already finished (F15).
        rec["started"] = (rec.get("started") or res.get("started")
                          or rec.get("last_attempt_started") or utcnow())
        rec["last_duration"] = round(res.get("dur") or 0.0, 1)
        if res.get("error") or res.get("rc") not in (0,):
            # A fresh failed attempt supersedes an earlier tolerated result:
            # the run is no longer "done with a promoted trial", so a later
            # tolerance decision must be made from this invocation's trials.
            if rec.get("tolerated_fail"):
                rec.pop("tolerated_fail", None)
                _raw_post = rec.get("postcheck")
                _post = dict(_raw_post) if isinstance(_raw_post, dict) else {}
                _post.pop("tolerated", None)
                rec["postcheck"] = _post
            rec["status"] = "failed"
            rec["last_error"] = (res.get("error") or f"agent exited rc={res.get('rc')}")[:600]
            rec["last_failure_kind"] = str(res.get("failure_kind") or "")
            rec.pop("blocked_author_work", None)
            if isinstance(res.get("blocked_author_work"), list) \
                    and res["blocked_author_work"]:
                # Keep the completed audit's full blocked/manual list as DATA.
                # The retry classifier must never infer this outcome from the
                # bounded `last_error` summary.
                rec["blocked_author_work"] = list(res["blocked_author_work"])
            # A process-level failure never reached a postcheck: the previous
            # attempt's postcheck errors are stale and made
            # resume_unfinished_reason misclassify this as a content rejection
            # (no continuation offered).
            rec.pop("postcheck", None)
            # The process died mid-session: its CLI session id is still in the
            # transcript, and a continuation may finish the work it started.
            sid = capture_agent_session_id(ctx, rec)
            if sid:
                rec["agent_session_id"] = sid
            # A PROCESS-level failure never reaches a postcheck, but it is an
            # attempt exactly like a failed one: record it, so the operator can
            # still see why it ended and where its artifacts/transcript went.
            _errors = [rec["last_error"]]
            if rec.get("blocked_author_work"):
                # The full JSON list is the operator's actionable record; the
                # bounded line above is only the recap.
                _errors = [res.get("error") or rec["last_error"]]
            record_attempt(ctx, rec, False, _errors, [], source="process")
            print_failure(rid, _errors, note="the agent process failed", ctx=ctx)
        else:
            rec.pop("blocked_author_work", None)
            rec["last_failure_kind"] = ""
            postcheck(ctx, rec)
            if rec["status"] == "done":
                # A run that was tolerated in an earlier invocation and has now
                # passed a fresh attempt is no longer a tolerated result: drop
                # the marker so the round is not left provisional forever.
                if rec.get("tolerated_fail"):
                    rec.pop("tolerated_fail", None)
                    _raw_post = rec.get("postcheck")
                    _post = dict(_raw_post) if isinstance(_raw_post, dict) else {}
                    _post.pop("tolerated", None)
                    rec["postcheck"] = _post
                print(f"  [ok]   {rid} done ({fmt_dur(res.get('dur'))})"
                       + _stage_finding_counts(ctx, rec)
                       + (f"  warnings: {_warning_preview('; '.join(rec['postcheck']['warnings']), 120)}"
                          if rec["postcheck"]["warnings"] else ""))
            else:
                print_failure(rid, rec["postcheck"]["errors"], ctx=ctx)
        ctx.save_state()


def attempt_start_suffix(rec: dict, budget: int, used: int) -> str:
    """The launch line's ` [attempt 2/3; 1 re-verification]` tag (empty for the first).

    `used` is how many retry attempts THIS INVOCATION has already spent on the
    run -- the caller reads it from the live budget (`budget - attempts_left`);
    the ordinal is `used + 1`. The budget is granted per invocation (a fresh
    `run` re-grants it), so the tag must not use the run's cumulative counters:
    a resumed run with four lifetime sessions is still on attempt 1 of its new
    budget. A scoped repair, a CONTINUATION or a re-verify is part of the
    attempt it serves, so it is named after the semicolon instead of adding a
    number (before the split, 2026-11-12 r1_a2_revise printed "[attempt 5/3]"
    for its third launch).
    """
    full_no = int(used) + 1
    if full_no <= 1:
        return ""
    aux = auxiliary_session_summary(rec)
    return f" [attempt {full_no}/{budget}" + (f"; {aux}" if aux else "") + "]"


def failed_run_cell(rid: str, rec: dict, budget: int, spent: int) -> str:
    """One run's entry in the end-of-invocation FAILED summary.

    `spent` is the retry budget this invocation has actually consumed
    (`budget - attempts_left`), never the run's cumulative session count: the
    budget is granted per invocation, so a resumed run starts again at 0. A
    failed scoped repair/continuation spends the slot of the attempt it serves
    (it does not add one), and every auxiliary session is named beside it
    instead of being counted as a retry (which used to print "attempt 5/3").
    """
    rec = rec or {}
    bits = [f"{int(spent)} of {budget} attempt(s) spent"]
    # The run's lifetime full launches are the same number in the ordinary case;
    # name them only when a resumed invocation or an out-of-budget stop makes
    # them differ, so the line never hides an attempt that actually ran.
    full = stage_attempt_count(rec)
    if full and full != int(spent):
        bits.append(f"{full} full launch(es)")
    aux = auxiliary_session_summary(rec)
    if aux:
        bits.append(aux)
    return f"{rid} (" + "; ".join(bits) + ")"


def print_failure(rid: str, errors, note: str = "", ctx=None) -> None:
    """EVERY problem of one failed attempt, one per line, in full.

    The old line joined the postcheck's messages and cut the result at 140
    characters, so an attempt that failed on three artifacts reported one of them
    and half a sentence of it -- the other two were only in state.json. Nothing
    is cut now: the console (and therefore the run log under reports/) carries the
    complete list, which is also what state.json `attempts_log` and the attempt's
    archive hold.
    """
    msgs = [str(e) for e in (errors or [])]
    print(f"  [FAIL] {rid}: {len(msgs)} problem(s)"
          + (f" -- {note}" if note else ""))
    for m in msgs:
        print(f"        - {m}")


def clip_error_line(text, limit: int = 300) -> str:
    """One recap line for a stored error: whitespace-normalised, cut on a WORD.

    The round summary sliced `last_error` at 200 characters, so the operator's
    log ended mid-sentence and mid-word: the 2026-11-01 revise verdict printed
    "... an M30 finding's fix must record the producer" and never showed the
    requirement (`(rule E12)`) or the follow-up. The full text is printed at
    failure time and kept in state.json `attempts_log`; this line is the recap,
    so it says plainly that it was cut instead of trailing off.
    """
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    space = cut.rfind(" ")
    if space > limit // 3:
        cut = cut[:space]
    return cut.rstrip(" ,;:(") + " [...]"


# Agent failures that NO retry can fix: the credential is missing, expired or
# rejected, so the next attempt fails in the same second and only pays for
# another full sandbox. On the cnb-to36 2026-11-30 run three verify attempts
# died in 3.8 s on `MISSING_CREDENTIAL` (and the defect triage on a 403), each
# after materialising its corpus, and the operator saw "retry exhausted"
# instead of an auth problem. Only a SHORT, explicit set is classified here:
# a generic 5xx or timeout stays retryable.
_NON_RETRYABLE_AGENT_TOKENS = (
    "missing_credential",
    "no api key",
    "invalid_api_key",
    "authentication_error",
    "failed to refresh token",     # codex: `Failed to refresh token ... 403`
    "please log in again",
)


def agent_error_is_non_retryable(text) -> bool:
    """True when a failed attempt's error is a credential/auth refusal.

    Deliberately narrow: the caller must NOT retry these, because every retry
    reproduces the failure. Anything else (timeout, 5xx, a crashed tool) keeps
    the existing bounded-retry behaviour. A usage-window refusal is a pause
    (`quota_wait`); permanent billing/quota refusal is classified separately by
    `agent_error_is_quota` and is terminal.
    """
    low = " ".join(str(text or "").split()).lower()
    if not low:
        return False
    if any(tok in low for tok in _NON_RETRYABLE_AGENT_TOKENS):
        return True
    # A bare status refusal (`HTTP 403 Forbidden`, `401 Unauthorized: token
    # expired`) is the class the HEAD commit added this classifier for; the
    # phrase list missed it (F114). 5xx/timeouts stay retryable.
    # A bare 401/403 must be AUTH evidence, in the same clause: a content
    # failure such as `line 401: invalid citation key` is retryable (F106).
    if re.search(
            r"(?i)(?:\b(?:http|status|code|error)\b[^.\n]{0,20}\b(?:401|403)\b"
            r"|\b(?:401|403)\b[^.\n]{0,20}\b(?:unauthori[sz]ed|forbidden)\b)",
            low) and re.search(
                r"(?i)\b(?:unauthori[sz]ed|forbidden|credential|api[ _-]?key|"
                r"token\s+(?:expired|invalid|rejected|missing)|"
                r"access\s+(?:denied|token))\b", low):
        return True
    return False


def agent_error_is_usage_window(text) -> bool:
    """True for a provider usage window that resets (paused, not failed)."""
    low = " ".join(str(text or "").split()).lower()
    return bool(low) and bool(AGENT_USAGE_WINDOW_RE.search(low))


def agent_error_is_quota(text) -> bool:
    """True for a permanent billing/quota refusal (no window reset).

    Distinct from credential/auth and from the five-hour usage window: the key
    is valid but the account/billing state needs operator action. The window
    message is `agent_error_is_usage_window`, which pauses and resumes.
    """
    low = " ".join(str(text or "").split()).lower()
    if not low:
        return False
    if "permanent billing/quota" in low or "permanent quota/billing" in low:
        return True
    return bool(AGENT_QUOTA_RE.search(low))


def agent_error_terminal_kind(text, last_failure_kind: str = "") -> str:
    """'quota', 'credential' or '' for a failure no retry now can fix.

    A usage-window or transient-throttle refusal is deliberately NOT
    terminal: the attempt runner pauses for the usage window, and the harness
    retry budget backs off for transient throttling. The `last_failure_kind`
    check also rescues a pre-existing state record that used the old `quota`
    label for a usage-window message.
    """
    kind = str(last_failure_kind or "")
    if kind in ("quota_wait", "rate_limit"):
        return ""
    if agent_error_is_usage_window(text):
        return ""
    if agent_error_is_non_retryable(text):
        return "credential"
    if kind == "quota" or agent_error_is_quota(text):
        return "quota"
    return ""


# Harness/LLM-endpoint failures are not content failures: the model never
# produced output, so a retry costs no tokens of author work. They get a
# separate, larger default budget while the prompt, the backoff base/cap and
# the per-invocation scope stay identical (operator requirement; F08).
HARNESS_RETRY_DEFAULT = DEFAULTS["harness_retries"]
_HARNESS_ERROR_TOKENS = (
    "transport failed",
    "dsh: transport",
    "deepseek messages transport",
    "connection reset",
    "connection refused",
    "connection aborted",
    "econnreset",
    "econnrefused",
    "etimedout",
    "socket hang up",
    "network error",
    "temporary failure in name resolution",
    "name or service not known",
    "llm endpoint",
    "rate limit",
    "rate_limit",
    "too many requests",
    "http 429",
    "dsh failure kind=transport",
    "dsh failure kind=timeout",
    "dsh failure kind=capacity",
)


def agent_error_is_harness(text) -> bool:
    """True when the attempt failed in the harness/LLM transport, not content.

    Deliberately narrow and evidence-based: the observed `dsh` TRANSPORT line
    and the endpoint connection errors that make every retry fail before a
    model turn. A credential refusal is classified separately (no retry at all);
    a postcheck/content failure never matches these tokens.
    """
    low = " ".join(str(text or "").split()).lower()
    return bool(low) and any(tok in low for tok in _HARNESS_ERROR_TOKENS)


def agent_failure_evidence(stdout: str = "", stderr: str = "", exclude=()) -> str:
    """The terminal provider line for the run record, not the prompt head.

    The Codex CLI echoes its whole prompt before a provider refusal. Taking the
    first 500 characters of the tail showed the banner/prompt and hid the
    `MISSING_CREDENTIAL`/transport line the scheduler needed. Prefer the last
    credential/harness-shaped line; otherwise use the last non-empty evidence
    line. The caller redacts it.
    """
    text = _agent_error_text(stdout, stderr, exclude)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in reversed(lines):
        if agent_error_is_non_retryable(line) or agent_error_is_harness(line):
            return line[:500]
    if lines:
        return clip_error_line(lines[-1], 500)
    return ""


def retry_limits(retries):
    """(content_retries, harness_retries) for the one `--retries` flag.

    The default (2) leaves content at two retries and grants harness failures
    six. An explicit non-default `--retries N` deliberately overrides BOTH
    budgets for that invocation (AGENTS.md: an explicit supported value
    overrides the corresponding default).
    """
    content = max(0, int(retries))
    harness = HARNESS_RETRY_DEFAULT if content == DEFAULTS["retries"] else content
    return content, harness


def retry_attempt_budget(counts: dict, last_error, content_limit: int,
                         harness_limit: int) -> tuple:
    """(kind, ordinal, limit) for the NEXT attempt, counted PER failure kind.

    A cumulative attempt counter compared with a limit chosen from the LAST
    failure kind let a mixed sequence stop early: one content failure followed
    by harness failures spent only six of the seven harness attempts (R03).
    Each kind now has its own counter, so a content failure cannot consume a
    harness retry and vice versa. `counts` is mutated in place and is scoped to
    one invocation, exactly like the existing budgets.
    """
    kind = "harness" if agent_error_is_harness(last_error) else "content"
    counts[kind] = int(counts.get(kind, 0)) + 1
    return kind, counts[kind], (harness_limit if kind == "harness" else content_limit)


def manual_run_one(ctx: Ctx, rec: dict, poll: int, timeout: int) -> None:
    sb = ctx.sandbox_of(rec)
    print()
    print("=" * 72)
    print(f"MANUAL RUN: {rec['id']}   (round {rec['round']}, kind: {rec['kind']})")
    print(f"  sandbox : {sb.resolve()}")
    print(f"  prompt  : {(sb / 'PROMPT.md').resolve()}")
    print("  action  : open PROMPT.md, paste its FULL text into your agent, with the")
    print("            agent's working directory set to the sandbox above.")
    if leftovers_present(ctx, rec):
        print("  NOTE    : this sandbox already contains work. If you already started an")
        print("            agent here, do NOT start another one -- just wait for it to finish.")
        print("            If it died, Ctrl-C and reset this run with `retry --run "
              f"{rec['id']}`.")
    print("  expected: " + ("a parseable scores.json (the judge completion signal)"
                           if rec["kind"] == "judge"
                           else ("revision_audit/REPAIR_PLAN.json (the audit's acceptance "
                                 "contract; no completion marker is owed)"
                                 if rec["kind"] == "revision_audit"
                                 else f"{MARKER_FILE} written LAST (a non-empty output directory is "
                                      f"NOT treated as completion)")))
    print("=" * 72)
    t0 = time.time()
    last_note = 0.0
    malformed_sig = None
    try:
        while not completion_signal_exists(ctx, rec):
            if timeout and (time.time() - t0) > timeout:
                bump_attempt(rec)
                bump_stage_attempt(rec)
                rec["status"] = "failed"
                rec["last_error"] = f"manual wait exceeded {timeout}s"
                record_attempt(ctx, rec, False, [rec["last_error"]], [], source="manual-timeout")
                ctx.save_state()
                print(f"  [FAIL] {rec['id']}: manual timeout")
                return
            if time.time() - last_note > 30:
                print(f"  ... waiting for {rec['id']} completion signal "
                      f"({fmt_dur(time.time() - t0)} elapsed)")
                last_note = time.time()
            bad = structured_output_problems(ctx, rec)
            if bad:
                # A malformed/empty structured output that stops changing means the
                # agent finished with garbage: fail this attempt so the retry loop
                # re-issues the prompt (with backoff) instead of waiting forever.
                sig = structured_output_signature(ctx, rec)
                if malformed_sig == sig:
                    rec["status"] = "failed"
                    rec["last_error"] = "malformed structured output: " + "; ".join(bad)[:400]
                    rec["postcheck"] = {"ok": False, "errors": bad, "warnings": [],
                                        "checked_at": utcnow()}
                    # Count this failure BEFORE recording it: record_attempt
                    # replaces the last entry when the attempt number is
                    # unchanged, so the old order overwrote the previous
                    # attempt's history and left the retry budget unmoved.
                    bump_attempt(rec)
                    bump_stage_attempt(rec)
                    record_attempt(ctx, rec, False, bad, [], source="malformed-output")
                    ctx.log("malformed-output", rec["id"], "; ".join(bad)[:300])
                    ctx.save_state()
                    print(f"  [FAIL] {rec['id']}: malformed structured output "
                          f"(unchanged for one poll interval): {bad[0][:120]}")
                    print("         The prompt is re-issued by the retry loop; nothing was adopted "
                          "from this attempt.")
                    return
                malformed_sig = sig
            else:
                malformed_sig = None
            time.sleep(max(2, poll))
    except KeyboardInterrupt:
        ctx.save_state()
        print("\n[manual] interrupted; state saved. Re-run `run --manual` to continue "
              "(staging is respected: prompts are only printed once their dependencies exist).")
        sys.exit(130)
    bump_attempt(rec)
    bump_stage_attempt(rec)
    postcheck(ctx, rec, source="manual (operator-supplied completion signal)")
    ctx.save_state()
    print(f"  [{'ok' if rec['status'] == 'done' else 'FAIL'}] {rec['id']}: "
          f"{'; '.join((rec.get('postcheck') or {}).get('errors', []))[:160] or 'postcheck ok'}")


def begin_reverification_attempt(rec: dict) -> int:
    """Start a re-verify postcheck with its OWN timing window (F22).

    A re-verify runs no agent session, so it must not inherit the previous
    attempt's `last_attempt_started`/`last_duration`. Setting a fresh start and
    clearing the duration lets `record_attempt` compute this re-verify pass's
    real elapsed time instead of replaying the failed agent attempt's numbers.
    """
    bump_attempt(rec)
    bump_reverification(rec)
    rec["last_attempt_started"] = utcnow()
    rec["last_duration"] = None
    return attempt_number(rec)


def _attempt_history_timing(rec: dict) -> dict:
    """started/finished/duration for one attempts_log entry.

    The normal path keeps the executor-recorded values; a re-verify pass that
    cleared `last_duration` gets the elapsed seconds from its own fresh start.
    """
    started = rec.get("last_attempt_started") or rec.get("started")
    finished = utcnow()
    duration = rec.get("last_duration")
    if duration is None and started:
        try:
            t0 = datetime.fromisoformat(str(started))
            if t0.tzinfo is None:
                t0 = t0.replace(tzinfo=timezone.utc)
            t1 = datetime.fromisoformat(finished)
            if t1.tzinfo is None:
                t1 = t1.replace(tzinfo=timezone.utc)
            duration = round((t1 - t0).total_seconds(), 1)
        except (TypeError, ValueError):
            duration = None
    return {"started": started, "finished": finished, "duration": duration}


class _FatalMaterializeError(Exception):
    """A non-dependency materialization failure that aborts the scheduler."""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.message = message
        self.code = int(code)


def run_phase(ctx: Ctx, ids: list, *, cmd, timeout: int, jobs: int, retries: int,
              manual: bool, nowait: bool, poll: int, label: str,
              retry_backoff: int = 0, retry_backoff_max: int = 0) -> tuple:
    """Drive one dependency level to completion.

    Returns (all_done, paused_for_manual). A run is only ever (re)executed when
    it has no completion signal; a sandbox that contains partial work without a
    signal is never entered by a second agent automatically.

    A failed run is retried up to `retries` times (default 2 -> three attempts)
    with exponential backoff, because a lost judge session shrinks the panel and
    an incomplete panel must never decide a round.

    The retry budget is PER INVOCATION: a fresh `run` grants every failed run
    another retries+1 attempts (the loop bound below enforces it), while
    rec["stage_attempts"] keeps the cumulative full-launch history the status
    table shows and rec["attempts"] the lifetime total of every recorded
    session for the audit (scoped repairs, CONTINUATIONS and re-verifies
    included; they are reported beside the budget, never as extra retries).
    Rationale:
    an operator who re-runs `run` after inspecting a failure is explicitly
    asking to try again; using the lifetime counter as the gate made the second
    `run` a no-op that exited immediately with the old error, which reads like a
    hang. `retry --run <ID>` remains the explicit single-run reset.
    """
    ids = [i for i in ids if ctx.run(i) is not None]
    if not ids:
        return True, False
    content_retries, harness_retries = retry_limits(retries)
    max_rounds = max(1, content_retries + 1)
    harness_rounds = max(1, harness_retries + 1)
    # Failures observed in THIS invocation, per run and PER KIND. The lifetime
    # rec["attempts"] counter also covers earlier invocations (and a freshly
    # rebuilt sandbox inherits it), so using it for the backoff would make a
    # rebuilt run wait before its FIRST attempt. A harness failure spends only
    # the harness budget; a content failure spends only the content budget.
    failures_in_phase = {}
    harness_failures_in_phase = {}

    def _failure_kind(rec):
        # A postcheck rejection is content, even when the manuscript's error
        # text happens to quote a credential/harness spelling. Provider
        # classification applies to a process failure (its postcheck is absent).
        if rec.get("postcheck"):
            return "content"
        return "harness" if agent_error_is_harness(rec.get("last_error")) else "content"

    def _retry_used(rid, kind):
        bucket = harness_failures_in_phase if kind == "harness" else failures_in_phase
        return bucket.get(rid, 0)

    def _retry_limit(kind):
        return harness_retries if kind == "harness" else content_retries

    # Runs whose last failure was a deterministic credential/auth refusal:
    # they are reported as failed WITHOUT spending the retry budget, so the
    # summary must not claim the budget was consumed.
    non_retryable = set()
    # Each run may spend up to its content budget AND its harness budget, so
    # the phase needs at most the SUM of the two attempt counts. The old
    # max() bound cut a mixed sequence short (R03).
    for round_no in range(1, max_rounds + harness_rounds + 1):
        eligible = []
        for rid in ids:
            rec = ctx.run(rid)
            if rec["status"] == "done":
                continue
            if rec["status"] == "stale":
                print(f"  [info] {rid}: inputs changed -> rebuilding sandbox")
                try:
                    rebuild_sandbox(ctx, rec)
                except DepsNotMet as e:
                    print(f"  [info] {rid}: {e}")
                    print(f"         It will be rebuilt by the stage that produces its "
                          f"dependency; no agent is launched into it now.")
                    continue
                except Exception as e:                      # noqa: BLE001
                    die(f"cannot rebuild the sandbox for {rid}: {e}. No agent was launched "
                        f"for it; repair the upstream output the message names and re-run.")
                # An a1 base is materialization-only: materialize_a1 marks it done
                # and no agent may ever be launched into it (there is no PROMPT.md).
                rec["status"] = "done" if rec["kind"] == "a1" else "pending"
            elif rec["status"] == "failed":
                # The terminal marker must survive a new invocation too: a
                # completed audit that left author work is not relaunched just
                # because the retry budget was reset by a later `run`.
                if rec.get("blocked_author_work"):
                    if rid not in non_retryable:
                        non_retryable.add(rid)
                        print(f"  [{label}] {rid}: blocked author work -- not retrying "
                              f"(the audit completed; resolve the recorded author items, "
                              f"then `retry --run {rid}` if needed)")
                        ctx.save_state()
                    continue
                _pc = rec.get("postcheck")
                pc_failed = bool(_pc.get("errors") if isinstance(_pc, dict) else None)
                _kind = _failure_kind(rec)
                _used = _retry_used(rid, _kind)
                _limit = _retry_limit(_kind)
                if not pc_failed and not rec.get("blocked_author_work") \
                        and likely_complete_artifacts(ctx, rec):
                    print(f"  [info] {rid}: process-level failure but artifacts exist -> "
                          f"re-verifying")
                    begin_reverification_attempt(rec)
                    postcheck(ctx, rec, source="re-verify (process failed, artifacts complete)")
                    ctx.save_state()
                    if rec.get("status") != "done" and not manual \
                            and _used <= _limit:
                        # The re-verification FAILED and the budget is unspent:
                        # rebuild and launch a fresh attempt instead of leaving
                        # the failed record ineligible and breaking the phase
                        # (F022).
                        try:
                            rebuild_sandbox(ctx, rec)
                        except DepsNotMet as e:
                            print(f"  [info] {rid}: {e}")
                            continue
                        except Exception as e:              # noqa: BLE001
                            die(f"cannot rebuild the sandbox for {rid}: {e}. No agent was "
                                f"launched for it; repair the upstream output it names and "
                                f"re-run.")
                        rec["status"] = "pending"
                elif rid in non_retryable:
                    # Already terminal in this invocation (credential refusal).
                    # No rebuild, no `use_best_failed_trial`: the run stays
                    # failed with the auth cause on its last_error.
                    continue
                elif manual:
                    # In manual mode the operator owns the sandbox: never delete
                    # their work product automatically. The attempt stays on disk,
                    # the failure is reported, and the operator decides whether to
                    # reset it (`retry --run <ID>`), repair it, or abandon it.
                    print(f"  [manual] {rid}: attempt FAILED and is preserved (nothing was "
                          f"deleted). `run` does NOT re-verify a failed attempt, so inspect "
                          f"the sandbox and reset it with `retry --run {rid}` to re-run the "
                          f"postcheck, or abandon the attempt.")
                    ctx.save_state()
                    continue
                elif _used > _limit:
                    # Every retry is spent. The collection policy uses the best
                    # failed trial instead of terminating; without a usable
                    # trial (or with the policy off) the run stays failed.
                    if manual or not use_best_failed_trial(ctx, rec):
                        continue
                else:
                    try:
                        rebuild_sandbox(ctx, rec)
                    except DepsNotMet as e:
                        print(f"  [info] {rid}: {e}")
                        continue
                    except Exception as e:                  # noqa: BLE001
                        die(f"cannot rebuild the sandbox for {rid}: {e}. No agent was "
                            f"launched for it; repair the upstream output it names and re-run.")
                    rec["status"] = "pending"
            if rec["status"] == "pending":
                eligible.append(rid)
        if not eligible:
            break
        to_execute, dirty = [], []
        for rid in eligible:
            rec = ctx.run(rid)
            if leftovers_present(ctx, rec) and not completion_signal_exists(ctx, rec):
                bad = structured_output_problems(ctx, rec)
                if bad:
                    # The agent already produced structured output and it does not
                    # parse (truncated/empty JSON or XML): a failed attempt, not a
                    # live agent. Retry instead of waiting forever.
                    print(f"  [{label}] {rid}: MALFORMED structured output:")
                    for m in bad[:3]:
                        print(f"        - {m}")
                    ctx.log("malformed-output", rid, "; ".join(bad)[:300])
                    if manual:
                        # The operator's agent may still be mid-write; manual_run_one
                        # waits for the files to settle and then re-issues the prompt.
                        to_execute.append(rid)
                        continue
                    rec["last_error"] = "malformed structured output: " + "; ".join(bad)[:400]
                    rec["postcheck"] = {"ok": False, "errors": bad, "warnings": [],
                                        "checked_at": utcnow()}
                    if failures_in_phase.get(rid, 0) > content_retries:
                        rec["status"] = "failed"
                        if use_best_failed_trial(ctx, rec):
                            ctx.save_state()
                            continue
                        aux = auxiliary_session_summary(rec)
                        print(f"        no attempts left in this invocation "
                              f"({failures_in_phase.get(rid, 0)} attempt(s) spent, "
                              f"budget {max_rounds}"
                              + (f"; {aux}" if aux else "") + "); leaving it failed")
                        ctx.save_state()
                        continue
                    print("        treating it as a failed attempt: rebuilding the sandbox and "
                          "running the agent again")
                    rebuild_sandbox(ctx, rec)
                    rec["status"] = "pending"
                    to_execute.append(rid)
                    ctx.save_state()
                    continue
                if not manual:
                    dirty.append(rid)
                else:
                    to_execute.append(rid)
            else:
                to_execute.append(rid)
        if dirty:
            print(f"  [warn] {len(dirty)} pending run(s) already contain work but have no "
                  f"completion marker: {', '.join(dirty)}")
            print("         Not launching a second agent into them. If an agent is still running, "
                  "leave it and re-run later; if it died, reset with `retry --run <ID>`.")
            for rid in dirty:
                ctx.run(rid)["last_error"] = ("dirty sandbox without completion marker; waiting "
                                              "for the agent or `retry --run`")
            ctx.save_state()
        if not to_execute:
            break
        if manual:
            if nowait:
                for rid in to_execute:
                    rec = ctx.run(rid)
                    sb = ctx.sandbox_of(rec)
                    print(f"[manual] {rid}: paste {sb / 'PROMPT.md'} (cwd = {sb.resolve()}); "
                          f"then re-run `run --manual`")
                return False, True
            for rid in to_execute:
                manual_run_one(ctx, ctx.run(rid), poll, timeout)
                ctx.save_state()
        else:
            if round_no > 1:
                print(f"  [{label}] retry round {round_no} for: {to_execute}")
            failures = max(failures_in_phase.get(rid, 0)
                           + harness_failures_in_phase.get(rid, 0)
                           for rid in to_execute)
            delay = backoff_delay(retry_backoff, failures, retry_backoff_max)
            if delay:
                wait_backoff(delay, retry_backoff_max, label, to_execute, ctx)
            try:
                results = execute_wave(ctx, to_execute, cmd, timeout, jobs, {
                    "retries": content_retries,
                    "harness_retries": harness_retries,
                    "retry_backoff": retry_backoff,
                    "retry_backoff_max": retry_backoff_max,
                })
            except KeyboardInterrupt:
                ctx.save_state()
                print("\n[run] interrupted: active agent sessions were terminated; "
                      "state saved. Resume with `run` (or reset one run with `retry`).")
                raise
            apply_results(ctx, results)
            for rid in to_execute:
                rec = ctx.run(rid)
                if rec["status"] == "done":
                    continue
                # A completed audit whose only defects need the author is not a
                # failed authoring session: preserve its full blocked list and
                # stop instead of spending retries that no agent can discharge.
                if rec.get("blocked_author_work"):
                    non_retryable.add(rid)
                    print(f"  [{label}] {rid}: blocked author work -- not retrying "
                          f"(the audit completed; resolve the recorded author items, "
                          f"then `retry --run {rid}` if needed)")
                    ctx.save_state()
                    continue
                # 0) A credential/auth refusal or a permanent billing/quota
                # refusal is deterministic for this invocation: retrying rebuilds
                # the sandbox and burns an attempt on the same refusal. A
                # resettable usage window is paused in the attempt runner and is
                # not this branch. Stop and name the cause instead of ending with
                # "retry exhausted" (the 2026-11-30 verify attempts; the 2026-12-28
                # usage-limit attempt).
                _terminal = agent_error_terminal_kind(
                    rec.get("last_error"), str(rec.get("last_failure_kind") or ""))
                if _terminal and not rec.get("postcheck"):
                    _what = ("permanent quota/billing" if _terminal == "quota"
                             else "credential/auth")
                    rec["last_error"] = (f"non-retryable {_what} error -- no retry can "
                                         f"change it, so the retry budget was not "
                                         f"spent: "
                                         + clip_error_line(rec.get("last_error") or ""))
                    rec["last_failure_kind"] = _terminal
                    non_retryable.add(rid)
                    if _terminal == "quota":
                        print(f"  [{label}] {rid}: permanent quota/billing failure -- "
                              f"not retrying (fix billing/account or switch provider; "
                              f"the retry budget was not spent)")
                    else:
                        print(f"  [{label}] {rid}: credential/auth failure -- not retrying "
                              f"(the retry budget was not spent; fix the agent's "
                              f"credentials, then `retry --run {rid}`)")
                    ctx.save_state()
                    continue
                # 1) A STOPPED session (a stalled turn, a CLI timeout) is CONTINUED
                # with its own context -- real work, not paperwork -- before
                # anything else is tried.
                argv, key, why, mode = resume_gate(ctx, rec, cmd)
                if argv and run_resume_session_now(ctx, rec, argv, key, why, timeout,
                                                   mode=mode):
                    if ctx.run(rid)["status"] == "done":
                        continue
                # 2) Before spending the next retry (and rebuilding the sandbox the
                # repair needs), give a repairable bookkeeping failure its ONE
                # scoped repair session -- the judge wave and the other
                # round-driven stages come through here, not through the
                # dependency scheduler.
                problems = repairable_artifact_failure(ctx, rec)
                if problems and run_repair_session_now(ctx, rec, problems, cmd, timeout):
                    if ctx.run(rid)["status"] == "done":
                        continue
                _kind = _failure_kind(rec)
                _bucket = (harness_failures_in_phase if _kind == "harness"
                           else failures_in_phase)
                _bucket[rid] = _bucket.get(rid, 0) + 1
                spent = _bucket[rid]
                _budget = harness_rounds if _kind == "harness" else max_rounds
                if spent < _budget:
                    recover_stage_incident(
                        "RETRY_ATTEMPT", rid,
                        f"[{rec.get('kind') or 'stage'}] {rid}: "
                        f"{rec.get('last_error') or 'stage attempt failed'}",
                        action="archive this attempt and retry the phase",
                        effect="the stage must pass a fresh attempt before it is complete",
                        attempt=spent, max_attempts=_budget, outcome="retried",
                    )
    if not manual:
        for rid in ids:
            _rec = ctx.run(rid)
            _kind = _failure_kind(_rec)
            _spent_now = _retry_used(rid, _kind)
            _limit_now = _retry_limit(_kind)
            if (_rec["status"] == "failed"
                    and not _rec.get("blocked_author_work")
                    and (_spent_now >= _limit_now + 1
                         or rid in non_retryable)):
                # Only after the whole retry budget is spent -- or when the
                # attempt failed on a credential that no retry can fix: a
                # failed re-verification or a rebuild that could not run yet
                # must not be turned into a tolerated result prematurely, while
                # an earlier attempt's usable trial stays adoptable. A blocked
                # audit is terminal manual work and is never promoted.
                use_best_failed_trial(ctx, _rec)
    remaining = [rid for rid in ids if ctx.run(rid)["status"] != "done"]
    if remaining:
        paused = [rid for rid in remaining if ctx.run(rid)["status"] == "pending"
                  and leftovers_present(ctx, ctx.run(rid))]
        hard = [rid for rid in remaining if rid not in paused]
        if paused:
            print(f"  [{label}] PAUSED (not failed): {paused} already contain agent output but "
                  f"no completion marker.")
        if hard:
            # Same rule as the round scheduler: name the budget THIS invocation
            # actually spent, because a run can stop for a reason outside its
            # retry budget. A failed repair/continuation spends the slot of the
            # attempt it serves (never an extra one) and its count is named
            # beside the budget, not folded into it.
            print(f"  [{label}] FAIL: " + ", ".join(
                failed_run_cell(
                    rid, ctx.run(rid),
                    harness_rounds if _failure_kind(ctx.run(rid)) == "harness"
                    else max_rounds,
                    _retry_used(rid, _failure_kind(ctx.run(rid)))) for rid in hard))
            for rid in hard[:6]:
                err = clip_error_line(ctx.run(rid).get("last_error") or "")
                if err:
                    print(f"        {rid}: {err}")
        ctx.save_state()
        return False, False
    return True, False


# =====================================================================
# ROUND DRIVER / RUN COMMAND
# =====================================================================

def round_run_plan(ctx: Ctx, r: int) -> list:
    """Every agent run this round needs, with its dependencies and materializer.

    The plan is a DAG, not a pipeline of barriers:

        a1 (copy, no agent)
        +-- wstruct1..wstructM/wsent1..wsentM      rewrites        (depend on a1)          \
        +-- review      one $paper-review (depends on a1)          > wave 1
        review
        +-- a2..a{1+N}  revisions       (depend on a1 + review) -> as soon as the
                                                                  review is done
        pool = {a1, wstruct1..wstructM/wsent1..wsentM, a2..a{1+N}}
        +-- i<k>        integrations    (depend on the WHOLE pool); only the arms
                        selected by the round's per-round `--integrators` mask run
        the judge wave is materialized separately once the field is deduplicated.
    """
    m, n = round_counts(ctx, r)
    _small, _large = round_rewrite_split(ctx, r)
    pool = round_pool_ids(m, n, _small, _large)
    entries = []
    jmode = journal_mode_of(ctx)
    scoped = journal_is_scoped(ctx)
    if scoped and n != 1:
        die(f"revision mode {jmode!r} needs exactly ONE revision arm, but round {r} plans "
            f"N={n} (and M={m}). The mode is concern-scoped by definition; run "
            f"`set-revision-mode {jmode}` (it normalises rewrites/revises/integrators/rounds) "
            f"or start a fresh root.")
    feedback_rid = rid_feedback(r) if journal_has_feedback(ctx) and not scoped else None
    if feedback_rid:
        entries.append({"id": feedback_rid, "kind": "feedback", "vid": None,
                        "deps": [rid_a1(r)], "stage": "feedback",
                        "materialize": (lambda c: materialize_feedback(c, r))})
    rewrite_deps = [rid_a1(r)] + ([feedback_rid] if feedback_rid else [])
    for k in range(1, m + 1):
        vid = round_rewrite_vid(ctx, r, k)
        entries.append({"id": rid_for_fresh(r, vid), "kind": "rewrite", "vid": vid,
                        "deps": list(rewrite_deps), "stage": f"rewrite {k}/{m}",
                        "materialize": (lambda c, k=k: materialize_rewrite(c, r, k))})
    if n:
        if scoped:
            # A major/minor revision runs NO general review: the concerns run
            # produces the ledger AND the only finding list the single revise
            # session sees. That one session is checked by an INDEPENDENT
            # concern audit, and its dispositions are applied by ONE repair
            # pass before any reviser sees the list.
            entries.append({"id": rid_concerns(r), "kind": "concerns", "vid": None,
                            "deps": [rid_a1(r)], "stage": "concerns",
                            "materialize": (lambda c: materialize_concerns(c, r))})
            review_deps = [rid_concerns(r)]
            if concern_audit_of(ctx) == "on":
                entries.append({"id": rid_concern_audit(r), "kind": "concern_audit",
                                "vid": None, "deps": [rid_concerns(r)],
                                "stage": "concern_audit",
                                "materialize": (lambda c: materialize_concern_audit(c, r))})
                entries.append({"id": rid_concern_repair(r), "kind": "concern_repair",
                                "vid": None,
                                "deps": [rid_concerns(r), rid_concern_audit(r)],
                                "stage": "concern_repair",
                                "materialize": (lambda c: materialize_concern_repair(c, r))})
                review_deps = [rid_concern_repair(r)]
            if journal_needs_response(ctx):
                # The point-by-point response is written FIRST: it fixes the
                # reviewer's verbatim quotation and the authors' intended answer
                # before the manuscript changes. The reviser implements that
                # plan; the final `response` stage reconciles it with the
                # package after the revision.
                entries.append({"id": rid_response_draft(r), "kind": "response_draft",
                                "vid": None, "deps": list(review_deps),
                                "stage": "response_draft",
                                "materialize": (lambda c: materialize_response_draft(c, r))})
                review_deps = [rid_response_draft(r)]
        else:
            # THE GUIDED REVIEW (the round's general checklist pass). With
            # `--no-guided-review` this stage is not planned at all: the probe
            # review below is then the round's ONLY finding source, and the
            # classes the guided review owns are recorded as a named gap by
            # `synthesize_frozen_review` (see p19_profiles.py) -- in the frozen
            # `guided_review/findings.json` coverage table every downstream session
            # reads, in the audit/revise prompts and in `pipeline_config.json`.
            review_deps = []
            if guided_review_enabled(ctx):
                entries.append({"id": rid_guided_review(r), "kind": "guided_review", "vid": None,
                                "deps": [rid_a1(r)] + ([feedback_rid] if feedback_rid else []),
                                "stage": "guided_review",
                                "materialize": (lambda c: materialize_review(c, r, "a"))})
                review_deps = [rid_guided_review(r)]
        if (review_split_of(ctx) != "off" and not scoped and guided_review_enabled(ctx)
                and round_review_scope(ctx, r) == "full"):
            entries.append({"id": rid_guided_review_b(r), "kind": "guided_review", "vid": None,
                            # Session B reads the corpus COLD: A's output is never
                            # staged into B's sandbox. The dependency exists only so
                            # the code-side merge in B's postcheck can read A's
                            # finished findings.json after both sessions ran.
                            "deps": [rid_a1(r), rid_guided_review(r)], "stage": "guided_review",
                            "materialize": (lambda c: materialize_review(c, r, "b"))})
            review_deps.append(rid_guided_review_b(r))
        if (cold_start_review_of(ctx) == "on" and not scoped
                and round_review_scope(ctx, r) == "full"):
            # The COLD-START REVIEW: an independent, cold-context DISCOVERY session
            # that runs IN PARALLEL with the GUIDED review (same base, no
            # dependency on it). It hunts any defect class and, where a
            # computation can show one, declares a re-runnable verifier the
            # orchestrator re-runs. Its findings feed the frozen list (X-9xx),
            # so the auditor and the revisers wait for it exactly like the
            # review. Skipped in a "formatting-writing" polish round: that round
            # may not touch content, and the cold-start review is a content-level pass.
            entries.append({"id": rid_cold_start_review(r), "kind": "cold_start_review", "vid": None,
                            "deps": [rid_a1(r)], "stage": "cold_start_review",
                            "materialize": (lambda c: materialize_cold_start_review(c, r))})
            review_deps.append(rid_cold_start_review(r))
        if audit_enabled(ctx) and not scoped:
            # review -> AUDIT -> revise. The auditor disposes the frozen review
            # before any reviser sees it, so a boilerplate closure or a
            # mis-located finding is caught while it is still one finding, not
            # after N revisers have acted on it.
            entries.append({"id": rid_audit(r), "kind": "review_finding_filtering",
                            "vid": None,
                            "deps": [rid_a1(r)] + list(review_deps),
                            "stage": "review_finding_filtering",
                            "materialize": (lambda c: materialize_audit(c, r))})
            review_deps.append(rid_audit(r))
        if (not scoped and n and journal_has_feedback(ctx) and journal_needs_response(ctx)):
            # resubmit: the point-by-point response is written FIRST, after the
            # review/audit and before the revise arms, then reconciled with the
            # package after the round.
            entries.append({"id": rid_response_draft(r), "kind": "response_draft",
                            "vid": None,
                            "deps": [rid_a1(r), rid_feedback(r)] + list(review_deps),
                            "stage": "response_draft",
                            "materialize": (lambda c: materialize_response_draft(c, r))})
            review_deps.append(rid_response_draft(r))
        for j in range(1, n + 1):
            vid = revise_vid(j)
            entries.append({"id": rid_for_fresh(r, vid), "kind": "revise", "vid": vid,
                            "deps": [rid_a1(r)] + review_deps,
                            "stage": f"revise {j}/{n}",
                            "materialize": (lambda c, v=vid: materialize_revise(c, r, v))})
            if revision_chain_of(ctx) == "linear" and revision_chain_enabled(ctx):
                # The post-revise chain as three RUNS: each has its own sandbox,
                # its own retry and its own postcheck. A rejected repair can
                # retry its frozen plan without rerunning the author (a{k}).
                audit_rid = rid_revision_audit(r, j)
                repair_rid = rid_revision_repair(r, j)
                verify_rid = rid_repair_verify(r, j)
                entries.append({"id": audit_rid, "kind": "revision_audit", "vid": None,
                                # NOT optional: rule 13 names exactly ONE stage
                                # that may settle as skipped on exhaustion -- the
                                # independent verification. A mandatory audit that
                                # never ran must fail the round, never leave a
                                # decision that looks audited (rule 1/1C/10).
                                "deps": [rid_for_fresh(r, vid)],
                                "stage": f"revision_audit {j}/{n}",
                                "materialize": (lambda c, j=j: materialize_revision_audit(c, r, j))})
                entries.append({"id": repair_rid, "kind": "revision_repair",
                                "vid": repaired_vid(j),
                                # NOT optional either: an exhausted repair is a
                                # failure (rule 13). The legitimate skip is
                                # `skip_if` below (a completed audit whose plan is
                                # empty), which is a different thing.
                                "deps": [audit_rid],
                                "skip_if": (lambda j=j: not (
                                    _revision_plan_rows(
                                        ctx.runs_dir / rid_revision_audit(r, j)) or [])),
                                "skip_reason": ("the audit plan is empty; there is nothing "
                                                "to repair"),
                                "stage": f"revision_repair {j}/{n}",
                                "materialize": (lambda c, j=j: materialize_revision_repair(c, r, j))})
                entries.append({"id": verify_rid, "kind": "repair_verify", "vid": None,
                                "optional": True,
                                "deps": [repair_rid],
                                "skip_if": (lambda j=j: not (
                                    _revision_plan_rows(
                                        ctx.runs_dir / rid_revision_audit(r, j)) or [])),
                                "skip_reason": ("the audit plan is empty; the repaired "
                                                "candidate would be identical to the arm"),
                                "stage": f"repair_verify {j}/{n}",
                                "materialize": (lambda c, j=j: materialize_repair_verify(c, r, j))})
    if scoped and journal_needs_response(ctx):
        entries.append({"id": rid_response(r), "kind": "response", "vid": None,
                        "deps": [rid_for_fresh(r, revise_vid(1)), rid_response_draft(r)],
                        "stage": "response",
                        "materialize": (lambda c: materialize_response(c, r))})
        if response_audit_of(ctx) == "on":
            entries.append({"id": rid_response_audit(r), "kind": "response_audit",
                            "vid": None, "deps": [rid_response(r)],
                            "stage": "response_audit",
                            "materialize": (lambda c: materialize_response_audit(c, r))})
            entries.append({"id": rid_response_repair(r), "kind": "response_repair",
                            "vid": None,
                            "deps": [rid_response(r), rid_response_audit(r)],
                            "stage": "response_repair",
                            "materialize": (lambda c: materialize_response_repair(c, r))})
    mask = 0 if scoped else round_integrators(ctx, r)
    chain_deps = ([rid_repair_verify(r, j) for j in range(1, n + 1)]
                  if n and revision_chain_of(ctx) == "linear"
                  and revision_chain_enabled(ctx) else [])
    arms = integrator_arms(m, n, mask)
    for k in arms:
        vid = integrate_vid(k)
        entries.append({"id": rid_for_fresh(r, vid), "kind": "integrate", "vid": vid,
                        "deps": [rid_for_fresh(r, v) for v in pool],
                        "deps_settled": list(chain_deps),
                        "stage": f"integrate {k}/{len(pool)}",
                        "materialize": (lambda c, k=k: materialize_integrate(c, r, k))})
    return entries


REVISION_AUDIT_DIRNAME = "revision_audit"
REVISION_AUDIT_PROMPT_FILE = "REVISION_AUDIT_PROMPT.md"


def revision_audit_of(ctx) -> str:
    """Post-write auditing is mandatory; legacy opt-outs cannot bypass it."""
    return "on"


def _revision_plan_rows(sb: Path, package_dir: str = REVISED_DIR):
    """The audit's repair rows, or None when no valid plan was written.

    `package_dir` is the package the plan's `file` paths are resolved against:
    `revised/` before the linear repair renames its accepted output, and
    `revised_postrepair/` for the independent verifier that consumes it.

    Every row must be an object the repair session can locate and account for.
    A malformed row is NOT an empty plan: filtering it out would report "0
    rows" and silently drop a defect the auditor found (and make `id`/`file`
    collisions invisible to the repair ledger).
    """
    path = revision_audit_dir(sb) / "REPAIR_PLAN.json"
    text = read_text_bounded(path)
    if text is None:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    rows = data.get("rows") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        return None
    out, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            return None
        rid = str(row.get("id") or "").strip()
        rel = _package_rel_under_revised(str(row.get("file") or ""))
        if not rid or rid in seen or not rel:
            return None
        # A row must DESCRIBE the repair it authorizes. The prompt's contract is
        # one row per confirmed defect with its location, the wrong text/value,
        # the correct value, the deciding basis and the exact proposed repair
        # (plus its evidence). Accepting {"id","file"} let a bounded repair
        # rewrite the whole file: nothing in the plan named the span, so the
        # application audit (file hashes only) could not tell a described fix
        # from an arbitrary replacement. An incomplete row invalidates the plan
        # rather than being filtered out, so a defect the auditor found is never
        # silently dropped. `wrong` is required as a KEY but may be empty for a
        # pure addition, where there is no wrong text to quote; symmetrically
        # `correct` may be empty for a pure DELETION, where the repair removes
        # text and there is no postimage to quote (the bounded repair's ledger
        # and span audit already support an empty `after`). At least one of the
        # two must quote the span, or the row authorizes nothing locatable.
        _required = ("location", "wrong", "correct", "basis", "edit", "evidence")
        if any(key not in row for key in _required):
            return None
        if not (str(row.get("wrong") or "").strip()
                or str(row.get("correct") or "").strip()):
            return None
        if any(not str(row.get(key) or "").strip()
               for key in ("location", "basis", "edit", "evidence")):
            return None
        if _unsafe_package_rel(rel):
            return None
        # A row names ONE FILE. A directory row ("figures") used to authorize
        # every file under it at the application audit; even a row that names an
        # existing directory is not a locatable file and invalidates the plan.
        # The path may be absent from the snapshot (the plan is written before
        # the repair), so only an entry that IS a symlink (dangling included) or
        # EXISTS as a non-regular file is refused here; the audit below also
        # matches exact file names only.
        target = sb / package_dir / rel
        try:
            if target.is_symlink() or (target.exists() and not target.is_file()):
                return None
        except OSError:
            return None
        seen.add(rid)
        out.append(dict(row, id=rid, file=rel))
    return out


def _retarget_repair_plan(sb: Path, renames: dict) -> str:
    """Point the audit's repair rows at the names the token pass actually wrote.

    The plan was written against `revised/` before the repair and its filenames
    carry the PRE-repair token. The verifier consumes the plan against
    `revised_postrepair/`, so the orchestrator (not the read-only repairer)
    repoints every row's `file`.  The rename map comes from
    `apply_revision_token_to_dir`, which scopes naming to the submitted payload
    when the package carries one; recomputing the tokenized name here renamed
    rows the pass deliberately left alone (`appendix.md` in a package whose only
    submitted file is `submission/submit-main.md`), pointing the mandatory
    verifier at a file that does not exist.  A row whose document was not
    renamed keeps its name. Returns an error string or "".
    """
    renames = {
        str(key): str(value) for key, value in (renames or {}).items() if value
    }
    path = revision_audit_dir(sb) / "REPAIR_PLAN.json"
    text = read_text_bounded(path)
    if text is None:
        return "the repair plan is missing or unreadable"
    try:
        data = json.loads(text)
    except ValueError as e:
        return f"the repair plan is not valid JSON ({e})"
    rows = data.get("rows") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        return "the repair plan carries no rows list"
    changed = 0
    for row in rows:
        if not isinstance(row, dict):
            return "a repair plan row is not an object"
        rel = _package_rel_under_revised(str(row.get("file") or ""))
        if not rel or is_evidence_rel(rel):
            continue
        if any(part == "work" for part in Path(rel).parts[:-1]):
            continue
        new_rel = renames.get(rel)
        if not new_rel or new_rel == rel:
            continue
        row["file"] = new_rel
        changed += 1
    if changed:
        try:
            with contextlib.suppress(OSError):
                path.chmod(path.stat().st_mode | 0o200)
            write_json_atomic(path, data if isinstance(data, dict) else rows)
        except OSError as e:
            return f"the retargeted repair plan could not be written: {e}"
    return ""


def _unsafe_package_rel(rel: str) -> bool:
    """True when a plan row's `file` is not a path inside the revised package."""
    return bool(rel.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", rel)
                or ".." in Path(rel).parts)


def _package_rel_under_revised(value: str) -> str:
    """A repair plan row's `file` as a path RELATIVE to `revised/`.

    The auditor describes the package it audited, so it naturally writes
    `revised/manuscript.md`; the repair session and the application audit both
    name the same file `manuscript.md`. The audit compares the plan's rows with
    the manifests of `revised/`, so an un-normalized `revised/` prefix made
    every such row fail the coverage check with "changed without a confirmed
    plan row naming it" even though the row named exactly that file. Both
    spellings are accepted here; the stored row is always package-relative.
    """
    text = strip_leading_dot_slash(str(value or "").replace("\\", "/").strip())
    for _dirname in (REVISED_DIR, REPAIR_POST_DIR):
        prefix = (_dirname + "/").lower()
        while text.lower().startswith(prefix):
            text = text[len(_dirname) + 1:].lstrip("/")
    return text


_REPAIR_VERSION_TOKEN_RE = re.compile(
    r"(?:-0x[0-9a-f]{12}|[-_][vV]\d+|[-_][a-z])$")
_REPAIR_HEX_TOKEN_RE = re.compile(
    r"-0x[0-9a-f]{12}(?=\.|$)")
# The token naming rule is about manuscript DOCUMENTS, not data files. A CSV
# row id or a hash-suffixed measurement table may legitimately carry a
# token-looking run too; folding those names would invent a document-identity
# collision. An old seven-character hex ending is ordinary filename text.
_REPAIR_TOKEN_NAME_EXTS = {".docx", ".doc", ".pdf", ".tex", ".ltx", ".md",
                           ".txt", ".rtf", ".odt", ".bib", ".xlsx"}
_REPAIR_TRACKING_AUX_RE = re.compile(
    r"^(?P<stem>.*?)(?P<aux>\.(?:tracking|logging)-[A-Za-z0-9]+)(?P<ext>\.[^.]+)$",
    re.IGNORECASE)


def _repair_identity_stem(rel: str) -> str:
    """`rel` with a trailing documented version token removed from the stem."""
    p = Path(str(rel or ""))
    if p.suffix and p.suffix.lower() not in _REPAIR_TOKEN_NAME_EXTS:
        return str(rel or "")
    stem = _REPAIR_VERSION_TOKEN_RE.sub("", p.stem)
    parent = p.parent.as_posix()
    prefix = "" if parent in (".", "") else parent + "/"
    return prefix + stem + p.suffix


def _repair_identity_rel(rel: str) -> str:
    """The DOCUMENT a package-relative path names, with its token removed.

    The revision token is a content-derived package id: applying it renames
    every payload document (`main-0x0123456789ab.docx` ->
    `main-0xfedcba987654.docx`, and the same token before a
    `.tracking-*`/`.logging-*` auxiliary suffix). The
    applied-change audit must compare document identity, not literal spelling,
    or a legitimate token application is reported as an unplanned
    delete+add of every document (the `neohet-to18` 2026-11-29 failure).

    Only the documented version token is removed: a trailing
    `-0x<12hex>`, a legacy `-<vN>` or a lowercase arm letter `-a` (the grammar
    the revision token tool replaces). A provenance suffix
    (`-FrontiersTemplate-zotero`), a numbered identity (`Figure-3`) and every
    other character stay significant, so `main-a.docx` and `main-b.docx` are
    the same document under the legacy token grammar but
    `other-0xfedcba987654.docx` never matches a plan row for
    `main-0x0123456789ab.docx`.
    """
    text = str(rel or "")
    m = _REPAIR_TRACKING_AUX_RE.match(text)
    if m and m.group("ext").lower() in _REPAIR_TOKEN_NAME_EXTS:
        # The auxiliary's stem may itself contain dots (`main.v2-<token>`); the
        # token is still the trailing name component before `.tracking-*`.
        return (_REPAIR_VERSION_TOKEN_RE.sub("", m.group("stem"))
                + m.group("aux") + m.group("ext"))
    return _repair_identity_stem(text)


def _repair_stem_family(rel: str) -> str:
    """Token-less DOCUMENT FAMILY of a path (extension dropped): suppAll.tex == suppAll.pdf.

    A derived render (a compiled PDF) shares its editable source's token-less
    stem family, which is what lets a confirmed `.tex` row authorize the PDF the
    repair rebuilds from it.
    """
    p = Path(_repair_identity_rel(rel))
    return (p.with_suffix("") if p.suffix else p).as_posix()


_TEX_INCLUDE_CMD_RE = re.compile(
    r'\\(?:input|include)\s*\{([^{}]+)\}|\\input\s+(?:"([^"\n]+)"|([^\s{}\\]+))')


_TEX_COMPILE_INPUT_RE = re.compile(
    r"\\(addbibresource|bibliography|bibliographystyle|usepackage|RequirePackage|"
    r"documentclass|LoadClass|includegraphics|includesvg|includepdf)\*?\s*"
    r"(?:\[[^\[\]]*\]\s*)*\{([^{}]+)\}")
_TEX_COMPILE_INPUT_EXTS = {
    "addbibresource": (".bib",), "bibliography": (".bib",),
    "bibliographystyle": (".bst",), "usepackage": (".sty",),
    "RequirePackage": (".sty",), "documentclass": (".cls",), "LoadClass": (".cls",),
    "includegraphics": (".pdf", ".png", ".jpg", ".jpeg", ".eps"),
    "includesvg": (".svg",), "includepdf": (".pdf",),
}


def _repair_tex_include_families(pkg: Path, files, seeds: set, *, compile_inputs=False) -> set:
    """Stem families of TeX masters that (transitively) \\input a confirmed source.

    A combined PDF such as the SI (suppAll.pdf) compiles a master .tex whose
    \\input/@include files are the confirmed fragments; the PDF's stem family
    matches the master, not the fragment, so the derived-render allowlist needs
    the include closure to admit the rebuilt PDF.
    """
    files = list(files)
    tex_files = [rel for rel in sorted(files)
                 if Path(str(rel)).suffix.lower() in (".tex", ".ltx")]
    available = {}
    for rel in (files if compile_inputs else tex_files):
        available.setdefault(_repair_identity_rel(rel), []).append(rel)
    dependents = {}
    # Executable inputs can themselves refer to other compile inputs. Follow
    # those references without interpreting bibliography or graphics data as TeX.
    pending_sources = deque(tex_files)
    seen_sources = set(tex_files)
    while pending_sources:
        rel = pending_sources.popleft()
        identity = _repair_identity_rel(rel)
        try:
            raw = read_text_bounded(Path(pkg) / rel) or ""
        except Exception:                                           # noqa: BLE001
            raw = ""
        # The renderer and dependency scanner agree on executed source.
        clean = _strip_tex_if_false(_word_rules.latex_source_text(raw))
        refs = [(next(value for value in m.groups() if value is not None),
                 (".tex", ".ltx"), True)
                for m in _TEX_INCLUDE_CMD_RE.finditer(clean)]
        if compile_inputs:
            for m in _TEX_COMPILE_INPUT_RE.finditer(clean):
                extensions = _TEX_COMPILE_INPUT_EXTS[m.group(1)]
                executable = extensions in ((".sty",), (".cls",))
                refs.extend((arg, extensions, executable) for arg in m.group(2).split(","))
        for arg, extensions, executable in refs:
            arg = arg.strip().strip("\"'")
            if not arg or arg.startswith("/"):
                continue
            # The renderer searches both the package root and the source
            # directory. Track both matches when the reference is ambiguous.
            for rel_cand in (arg, posixpath.join(posixpath.dirname(rel), arg)):
                rel_cand = posixpath.normpath(rel_cand)
                candidates = [_repair_identity_rel(rel_cand)]
                if Path(arg).suffix.lower() not in extensions:
                    candidates.extend(_repair_identity_rel(rel_cand + ext) for ext in extensions)
                for candidate in candidates:
                    if candidate in available:
                        dependents.setdefault(candidate, set()).add(identity)
                        if compile_inputs and executable:
                            for source in available[candidate]:
                                if source not in seen_sources:
                                    seen_sources.add(source)
                                    pending_sources.append(source)
    affected = (set(seeds) if compile_inputs else
                {rel for rel in available if _repair_stem_family(rel) in seeds})
    pending = deque(affected)
    while pending:
        for family in dependents.get(pending.popleft(), ()):
            if family not in affected:
                affected.add(family)
                pending.append(family)
    if compile_inputs:
        return affected
    return set(seeds) | {_repair_stem_family(rel) for rel in affected}


def _repair_token_move_ok(src: str, dst: str, package_token: str = "") -> bool:
    """May a bounded repair move `src` to `dst` as a token-only rename?

    The naming rule writes the content-derived 0x+12-hex token. Replacing a
    legacy `-a`/`-v2` with that token is legitimate; incrementing `-a` to `-b`
    or `-v2` to `-v3` is explicitly forbidden. A move whose destination has no
    revision token is therefore not a token rename, even when the token-less
    document identity matches.
    """
    if str(src or "") == str(dst or ""):
        return True
    match = _REPAIR_HEX_TOKEN_RE.search(str(dst or ""))
    if not match:
        return False
    if package_token:
        # The rename must carry the package's CONTENT-DERIVED token, not any
        # token-looking spelling: a stale or invented token used to pass while
        # the package token differed, escaping the unplanned-change gate.
        return match.group(0).lstrip("-_").lower() == str(package_token).lower()
    return True


def _repair_verify_baseline_problems(rec: dict) -> list:
    errs = []
    if not hash_checks_skipped():
        manifest = rec.get("inputs_manifest")
        for area in (REPAIR_POST_DIR, "base", "revision_audit"):
            baseline = manifest.get(area) if isinstance(manifest, dict) else None
            if not isinstance(baseline, dict) or not isinstance(baseline.get("files"), dict):
                errs.append(f"repair verification is missing its recorded {area}/ input baseline")
    return errs


def _repair_verify_schema_problems(rows: list, blocked: list) -> list:
    errs = []
    required = ("id", "file", "location", "wrong", "correct", "basis", "evidence")
    for i, row in enumerate(rows, 1):
        if (not isinstance(row, dict)
                or any(not isinstance(row.get(key), str) for key in required)
                or any(not row[key].strip() for key in ("id", "file", "location", "basis", "evidence"))
                or not (row["wrong"].strip() or row["correct"].strip())
                or row.get("kind", "unresolved") not in ("unresolved", "regression")):
            errs.append(f"AUDIT.json rows[{i - 1}] is missing structured verification evidence")
    for i, item in enumerate(blocked):
        try:
            # The verifier prompt explicitly allows a blocked prerequisite.
            if isinstance(item, dict) and not item.get("issue") and isinstance(item.get("prerequisite"), str):
                item = dict(item, issue=item["prerequisite"])
            _normalize_blocked_item(item)
        except ValueError as exc:
            errs.append(f"AUDIT.json blocked[{i}] is malformed: {exc}")
    return errs


def repair_verify_reason_lines(rows, blocked) -> list:
    """Author-facing reason lines that preserve each verification row's kind."""
    reasons = []
    if rows:
        _unresolved, _regressions = [], []
        for x in rows:
            if not isinstance(x, dict):
                continue
            _kind = str(x.get("kind") or "unresolved").strip().lower() or "unresolved"
            _rid = str(x.get("id") or x.get("location") or "?")[:80]
            _entry = f"{_rid} ({_kind})"
            if "regress" in _kind:
                _regressions.append(_entry)
            else:
                _unresolved.append(_entry)
        if _unresolved:
            reasons.append(f"the repaired package still has {len(_unresolved)} "
                           f"unresolved defect(s) against the plan: "
                           + "; ".join(_unresolved[:6]))
        if _regressions:
            reasons.append(f"the repair introduced {len(_regressions)} regression(s): "
                           + "; ".join(_regressions[:6]))
    if blocked:
        reasons.append("verification requires manual work: " + str(blocked)[:400])
    return reasons


def _repair_verify_retry_errors(ctx: Ctx, verify: dict, repair: dict) -> list:
    """Only evidenced failures against the repair's confirmed plan can retry it."""
    verdict = verify.get("repair_verify")
    inputs = verify.get("inputs_manifest")
    if (not isinstance(verdict, dict) or not verdict.get("rows")
            or not isinstance(inputs, dict) or not inputs.get(REPAIR_POST_DIR)):
        return []
    sb = ctx.sandbox_of(verify)
    completed = read_json(sb / "AUDIT.json", revive=False, lenient=True)
    if not isinstance(completed, dict) or not isinstance(completed.get("rows"), list):
        return []
    # A retry consumes the verified plan, so both its pin and the repaired
    # package must still match the staged inputs.
    if not inputs.get("revision_audit") or input_mismatches(ctx, verify):
        return []
    plan = {row["id"]: row for row in (_revision_plan_rows(sb, REPAIR_POST_DIR) or [])}
    pkg = ctx.sandbox_of(repair) / REPAIR_POST_DIR
    checked = sb / REPAIR_POST_DIR
    ledger = _repair_ledger_entries(pkg)
    files = {path.relative_to(checked).as_posix() for path in _iter_tree_files(checked)
             if not path.is_symlink() and not is_evidence_rel(path.relative_to(checked).as_posix())}
    pdf_owners = None
    errors = []
    for row in completed["rows"]:
        if not isinstance(row, dict) or row.get("kind") not in ("unresolved", "regression"):
            continue
        fields = ("id", "file", "location", "wrong", "correct", "basis", "evidence")
        if not all(isinstance(row.get(key), str) for key in fields):
            continue
        rid, file, location, wrong, correct, basis, evidence = (row[key].strip() for key in fields)
        disposition = str(ledger.get(rid, {}).get("verdict") or "").strip().lower()
        if (disposition != "confirmed"
                or not all((file, location, basis, evidence)) or wrong == correct):
            continue
        rel = _package_rel_under_revised(file)
        if rid not in plan or _unsafe_package_rel(rel):
            continue
        if rel not in files:
            # The plan/verification may cite the stable pre-token document name.
            # Resolve only when exactly one staged file has that identity.
            matches = [path for path in files if _repair_identity_rel(path) == _repair_identity_rel(rel)]
            if len(matches) != 1:
                continue
            rel = matches[0]
        plan_file = _repair_identity_rel(plan[rid]["file"])
        if _repair_identity_rel(rel) != plan_file:
            if Path(rel).suffix.lower() != ".pdf":
                continue
            if pdf_owners is None:
                latex_jobs, docx_jobs = _pdf_render_jobs([(checked, "", CORPUS_EXCLUDE_TOP)], checked)
                pdf_owners = {pdf.relative_to(checked).as_posix(): _repair_identity_rel(src_rel)
                              for _, src_rel, pdf in latex_jobs}
                pdf_owners.update({pdf.relative_to(checked).as_posix(): _repair_identity_rel(f["rel"])
                                   for f, pdf in docx_jobs})
            owner = pdf_owners.get(rel)
            if owner is None or owner not in _repair_tex_include_families(
                    checked, files, {plan_file}, compile_inputs=True):
                continue
        errors.append(redact_secrets(
            f"{verify['id']} reported {row['kind']} for {rid} in {file} ({location}). "
            f"Found {wrong!r}; expected {correct!r}. Basis: {basis}. Evidence: {evidence}"))
    return errors


def _repair_style_protected_files(sb: Path, rows: list) -> list:
    """Files whose confirmed plan row is an explicit style-only edit (F19)."""
    out = set()
    try:
        plan_by_id = {str(r.get("id") or ""): r
                      for r in rows if isinstance(r, dict)}
        ledger = _repair_ledger_entries(sb / REVISED_DIR)
        for rid, entry in (ledger or {}).items():
            if not isinstance(entry, dict):
                continue
            if str(entry.get("verdict") or "").strip().lower() != "confirmed":
                continue
            prow = plan_by_id.get(str(rid)) or {}
            if not _repair_style_only_row(prow):
                continue
            rel = str(prow.get("file") or "").strip().replace("\\", "/")
            while rel.startswith("./"):
                rel = rel[2:]
            if rel:
                out.add(rel)
    except Exception:                                             # noqa: BLE001
        return []
    return sorted(out)


def _revision_repair_ledger(sb: Path, rows: list, with_ids: bool = False,
                           package_dir: str = REVISED_DIR):
    """(problem, counts[, confirmed_ids]) for the bounded repair's ledger.

    `with_ids=True` additionally returns the ids the session confirmed (the
    application audit needs them); the historical two-tuple stays the default so
    existing callers and the guard tests are unchanged.

    The repair session's product is the verdict it reached for EVERY planned
    row; a missing, malformed or incomplete ledger leaves the plan unaccounted
    for, so it is recorded as a failed repair (the stage postcheck still decides
    whether the final package itself is valid).
    """
    def _done(problem: str, counts: dict, ids: set):
        return (problem, counts, ids) if with_ids else (problem, counts)

    path = sb / package_dir / "REPAIR_LEDGER.json"
    text = read_text_bounded(path)
    if text is None:
        return _done("no readable revised/REPAIR_LEDGER.json (missing, not a regular "
                     "file, or over the agent-output size cap)", {}, set())
    try:
        data = json.loads(text)
    except ValueError as e:
        return _done(f"revised/REPAIR_LEDGER.json is not valid JSON ({e})", {}, set())
    ledger = data.get("rows") if isinstance(data, dict) else data
    if not isinstance(ledger, list):
        return _done("revised/REPAIR_LEDGER.json carries no rows list", {}, set())
    plan_ids = [row["id"] for row in rows]
    plan_by_id = {row["id"]: row for row in rows}
    seen = set()
    counts = {"confirmed": 0, "rejected": 0}
    confirmed_ids = set()
    for row in ledger:
        if not isinstance(row, dict):
            return _done("a REPAIR_LEDGER row is not an object", {}, set())
        rid = str(row.get("id") or "").strip()
        verdict = str(row.get("verdict") or "").strip().lower()
        if not rid or rid in seen or rid not in plan_ids:
            return _done(f"REPAIR_LEDGER row id {rid!r} is missing, duplicated or not in the "
                         f"audit's plan", {}, set())
        if verdict not in counts:
            return _done(f"REPAIR_LEDGER row {rid} has verdict {verdict!r} "
                         f"(expected confirmed|rejected)", {}, set())
        if not str(row.get("reason") or "").strip():
            return _done(f"REPAIR_LEDGER row {rid} carries no reason", {}, set())
        seen.add(rid)
        counts[verdict] += 1
        if verdict == "confirmed":
            confirmed_ids.add(rid)
            plan_row = plan_by_id[rid]
            # The bounded-repair prompt requires the ledger row to quote the
            # applied text (`before`/`after`); accepting only id/verdict/reason
            # let a confirmed row stand for an arbitrary whole-file rewrite
            # (F14). A pure addition has an empty `before` but still needs the
            # quoted `after` text; a pure deletion is the mirror image and keeps
            # its quoted `before` (the span check pairs it with the empty
            # remainder, exactly as it pairs an insertion), so only a row with
            # NEITHER quote is rejected.
            if all(key in plan_row for key in _REPAIR_DESCRIBED_KEYS):
                if "before" not in row or "after" not in row:
                    return _done(f"REPAIR_LEDGER row {rid} carries no applied text "
                                 f"(expected `before` and `after` quotes)", {}, set())
                if not str(row.get("before") or "").strip() \
                        and not str(row.get("after") or "").strip():
                    return _done(f"REPAIR_LEDGER row {rid} carries neither a `before` nor "
                                 f"an `after` quote for a confirmed repair", {}, set())
    missing = [rid for rid in plan_ids if rid not in seen]
    if missing:
        return _done(f"REPAIR_LEDGER does not re-validate planned row(s) "
                     f"{', '.join(missing[:6])}", {}, set())
    return _done("", counts, confirmed_ids)


# The plan-row keys that describe a repair, and the text-bearing source
# extensions whose pre/post content the application audit can compare against
# the ledger's `before`/`after` quotes. A binary package (DOCX) is compared by
# its paragraph text; an extension outside these sets keeps the documented
# file-level bound because there is no text to diff.
_REPAIR_DESCRIBED_KEYS = ("location", "wrong", "correct", "basis", "edit", "evidence")
_REPAIR_TEXT_EXTS = {".md", ".txt", ".tex", ".ltx", ".json", ".csv", ".tsv",
                     ".bib", ".yaml", ".yml", ".rst",
                     # Analysis code is text too: a `.py`/`.R`/notebook repair
                     # must be span-checked like a manuscript paragraph, not
                     # accepted at file level (F05).
                     ".py", ".r", ".jl", ".m", ".sh", ".bash", ".c", ".cc",
                     ".cpp", ".h", ".hpp", ".java", ".scala", ".ipynb"}


def _repair_ledger_entries(root: Path) -> dict:
    """{id: ledger row} for the bounded repair's re-validation ledger."""
    text = read_text_bounded(root / "REPAIR_LEDGER.json")
    if text is None:
        return {}
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    rows = data.get("rows") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        return {}
    out = {}
    for row in rows:
        if isinstance(row, dict):
            rid = str(row.get("id") or "").strip()
            if rid:
                out[rid] = row
    return out


def _repair_file_text(path: Path):
    """The text a ledger quote is compared with, or None for an opaque file."""
    try:
        if path.suffix.lower() == ".docx":
            paras = _docx_paragraphs(path)
            if paras is not None:
                return "\n".join(paras)
            # An unparseable package may still be a text fixture (the unit
            # tests build one), so fall through to the UTF-8 decode; a real
            # binary package raises UnicodeDecodeError and stays opaque.
        if path.suffix.lower() not in _REPAIR_TEXT_EXTS \
                and path.suffix.lower() != ".docx":
            return None
        # Agent-written package content: read it through the bounded reader so
        # an oversized file, a planted FIFO or a symlink swap cannot exhaust
        # memory or read outside the sandbox (F44). `errors="strict"` keeps the
        # old contract that a binary package is opaque (None), not mojibake.
        return read_text_bounded(path, errors="strict",
                                 limit=PACKAGE_TEXT_BYTES_LIMIT)
    except (OSError, UnicodeDecodeError, RuntimeError, NotImplementedError):
        return None


def _repair_norm(text) -> str:
    return " ".join(str(text or "").split())


def _repair_text_norm(rel: str, text) -> str:
    """Comparison form for a repair span.

    `.py` indentation is syntax: collapsing all whitespace would hide an
    indentation-only control-flow change. Compare source-code files line by
    line (trailing whitespace still tolerated), and keep the collapsing form
    for prose.
    """
    if str(rel or "").lower().endswith(".py"):
        return "\n".join(line.rstrip() for line in str(text or "").splitlines())
    return _repair_norm(text)


def _repair_norm_position(raw: str, pos: int) -> int:
    """Index in `_repair_norm(raw)` of the text that starts at raw offset `pos`."""
    prefix = str(raw or "")[:max(0, pos)]
    norm = " ".join(prefix.split())
    if not norm:
        return 0
    return len(norm) + (1 if prefix and prefix[-1].isspace() else 0)


_REPAIR_TOKEN_RE = re.compile(r"\S+\s*")


def _repair_tokens(text):
    """Whitespace-delimited tokens with trailing whitespace attached.

    A character-level SequenceMatcher may align the period of an inserted
    sentence with the period before it, then report the original period as
    part of the insertion.  Aligning on tokens keeps punctuation with its word
    so the boundary cannot move across a word.  Each token owns the whitespace
    after it (the separator before the next token); a leading whitespace run
    belongs to the first token so the spans still cover the whole text.
    """
    text = str(text or "")
    if not text:
        return []
    tokens = [[m.start(), m.end(), m.group()]
              for m in _REPAIR_TOKEN_RE.finditer(text)]
    if not tokens:
        return [(0, len(text), text)]
    if tokens[0][0] > 0:
        tokens[0][0] = 0
        tokens[0][2] = text[:tokens[0][1]]
    return [tuple(t) for t in tokens]


def _repair_collapses_whitespace(rel: str) -> bool:
    """True when `_repair_text_norm` collapses whitespace for this file."""
    return not str(rel or "").lower().endswith(".py")


def _repair_diff_opcodes(pre_n: str, cur_n: str,
                         trim_separators: bool = False):
    """Character opcodes aligned on whitespace-delimited tokens.

    The token alignment prevents SequenceMatcher from stealing a shared
    boundary character into a change (the 2026-12-14 A01 word-count insertion).
    A changed token block is refined at character level so a quote inside one
    token still binds to its exact fragment.  For prose the
    trailing separator of an inserted/deleted token is not part of the quoted
    text and is omitted; whitespace-only content changes inside a replacement
    block remain visible and must still be authorized.
    """
    pre_tokens = _repair_tokens(pre_n)
    cur_tokens = _repair_tokens(cur_n)
    if not pre_tokens and not cur_tokens:
        return []
    pre_words = [t[2] for t in pre_tokens]
    cur_words = [t[2] for t in cur_tokens]
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(
            None, pre_words, cur_words, autojunk=False).get_opcodes():
        ps = pre_tokens[i1][0] if i1 < len(pre_tokens) else len(pre_n)
        pe = pre_tokens[i2 - 1][1] if i2 > i1 else ps
        cs = cur_tokens[j1][0] if j1 < len(cur_tokens) else len(cur_n)
        ce = cur_tokens[j2 - 1][1] if j2 > j1 else cs
        if tag == "equal":
            out.append((tag, ps, pe, cs, ce))
            continue
        if tag in ("insert", "delete"):
            if trim_separators:
                if tag == "insert":
                    while ce > cs and cur_n[ce - 1].isspace():
                        ce -= 1
                else:
                    while pe > ps and pre_n[pe - 1].isspace():
                        pe -= 1
                if (tag == "insert" and cs == ce) or (tag == "delete" and ps == pe):
                    continue
            out.append((tag, ps, pe, cs, ce))
            continue
        a, b = pre_n[ps:pe], cur_n[cs:ce]
        for op, a1, a2, b1, b2 in difflib.SequenceMatcher(
                None, a, b, autojunk=False).get_opcodes():
            out.append((op, ps + a1, ps + a2, cs + b1, cs + b2))
    merged = []
    for op in out:
        if (merged and op[0] == "equal" and merged[-1][0] == "equal"
                and merged[-1][2] == op[1] and merged[-1][4] == op[3]):
            prev = merged[-1]
            merged[-1] = ("equal", prev[1], op[2], prev[3], op[4])
        else:
            merged.append(op)
    return merged


def _repair_quote_diff_opcodes(pre_n: str, cur_n: str, quotes) -> list:
    """Character opcodes that treat quoted literals as atomic tokens.

    SequenceMatcher can align a repeated token at the far end of the text and
    attribute an insertion inside the earlier copy to the wrong span, so a
    legitimate pure-insertion quote is rejected although its literal text
    appears exactly at the change location (F10). For the fallback check only,
    split both strings on the confirmed quotes so an extra occurrence of a
    quote is an insert/delete opcode on its own span.
    """
    qs = sorted({str(q) for q in quotes if str(q)}, key=len, reverse=True)

    def _atoms(text):
        out, i, n = [], 0, len(text)
        while i < n:
            hit = None
            for q in qs:
                if text.startswith(q, i):
                    hit = q
                    break
            if hit:
                out.append(((1, hit), i, i + len(hit)))
                i += len(hit)
            else:
                out.append(((0, text[i]), i, i + 1))
                i += 1
        return out

    pa, ca = _atoms(pre_n), _atoms(cur_n)
    if not pa and not ca:
        return []
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(
            None, [a[0] for a in pa], [a[0] for a in ca],
            autojunk=False).get_opcodes():
        ps = pa[i1][1] if i1 < len(pa) else len(pre_n)
        pe = pa[i2 - 1][2] if i2 > i1 else ps
        cs = ca[j1][1] if j1 < len(ca) else len(cur_n)
        ce = ca[j2 - 1][2] if j2 > j1 else cs
        out.append((tag, ps, pe, cs, ce))
    merged = []
    for op in out:
        if (merged and op[0] == "equal" and merged[-1][0] == "equal"
                and merged[-1][2] == op[1] and merged[-1][4] == op[3]):
            prev = merged[-1]
            merged[-1] = ("equal", prev[1], op[2], prev[3], op[4])
        else:
            merged.append(op)
    return merged


def _repair_occurrences(hay: str, needle: str) -> list:
    """Every `(start, end)` occurrence of `needle` in `hay`."""
    if not needle:
        return []
    out, start = [], 0
    while True:
        i = hay.find(needle, start)
        if i < 0:
            return out
        out.append((i, i + len(needle)))
        start = i + 1


def _repair_plan_core(wrong: str, correct: str) -> tuple:
    """The MINIMAL changed parts of a plan's `wrong`/`correct` pair.

    A plan row quotes enough context to locate the edit; the contract binds the
    CHANGE, not the common sentence around it. A ledger quote that covers the
    edited fragment (the shortest verbatim span, as the repair prompt asks)
    must not be rejected because it omits the plan's surrounding words. Returns
    the common-prefix/suffix-trimmed middles; either may be empty (a pure
    insertion or deletion).
    """
    w = str(wrong or "")
    c = str(correct or "")
    if w == c:
        return "", ""
    lo = 0
    n = min(len(w), len(c))
    while lo < n and w[lo] == c[lo]:
        lo += 1
    # Do not cut a word in half: the cores are matched as whole words. An
    # insertion/deletion has consumed one side, so its boundary is already the
    # insertion point and must not back up over the anchor.
    if lo < len(w) and lo < len(c):
        while lo > 0 and (w[lo - 1].isalnum() or c[lo - 1].isalnum()):
            lo -= 1
    hi = 0
    max_hi = n - lo
    while hi < max_hi and w[len(w) - 1 - hi] == c[len(c) - 1 - hi]:
        hi += 1
    if hi and hi < len(w) and hi < len(c):
        while hi > 0 and (w[len(w) - hi].isalnum()
                          or c[len(c) - hi].isalnum()):
            hi -= 1
    return w[lo:len(w) - hi], c[lo:len(c) - hi]


def _repair_word_key(text: str) -> list:
    return re.findall(r"[a-z0-9]+", str(text or "").lower())


def _repair_words_contain(haystack: str, needle: str) -> bool:
    """Is `needle`'s word sequence present in `haystack`, punctuation-blind?

    A format-clean paraphrase of a plan's correction changes commas and
    parentheses, not the payload words: the plan's `(not one of ...)` becomes
    `, a metric that is not one of ...` when applying it literally would nest
    parentheses (FMT-T8b). Binding the words keeps every value the plan names
    while allowing the repair to satisfy the format ruler.
    """
    hw = _repair_word_key(haystack)
    nw = _repair_word_key(needle)
    if not nw:
        return True
    if not hw:
        return False
    for i in range(len(hw) - len(nw) + 1):
        if hw[i:i + len(nw)] == nw:
            return True
    return False


def _repair_word_span_bounds(text: str, needle: str, start: int, end: int):
    """(start, end) of `needle`'s word sequence in `text[start:end]`, or None."""
    words = _repair_word_key(needle)
    if not words:
        return (start, start)
    pat = re.compile(r"(?<![A-Za-z0-9])" + r"[^A-Za-z0-9]+".join(
        re.escape(word) for word in words) + r"(?![A-Za-z0-9])", re.I)
    match = pat.search(text, max(0, start), min(len(text), end))
    return (match.start(), match.end()) if match else None


def _repair_word_span_index(text: str, needle: str, start: int, end: int):
    """Index in `text[start:end]` of `needle`'s word sequence, or None."""
    hit = _repair_word_span_bounds(text, needle, start, end)
    return hit[0] if hit else None


def _repair_plan_quote_problem(before_q: str, after_q: str, wrong: str,
                               correct: str):
    """Which side of the ledger fails to cover the plan's CHANGE, or None.

    `before_q`/`after_q` are the ledger's quotes (normalized); `wrong`/
    `correct` are the plan's values. Only the changed middle is required: the
    ledger is documented to quote the applied text, which is normally shorter
    than the plan's locating sentence. Punctuation is ignored so a format-clean
    paraphrase still records the plan's words.
    """
    w_core, c_core = _repair_plan_core(wrong, correct)
    # The literal test keeps case/punctuation-only corrections (a value is a
    # value), and the word test accepts the format-clean paraphrase.
    if w_core and w_core not in before_q \
            and not _repair_words_contain(before_q, w_core):
        return "before"
    if c_core and c_core not in after_q \
            and not _repair_words_contain(after_q, c_core):
        return "after"
    return None


def _repair_binary_parts(path: Path) -> dict:
    """Digest of a DOCX package's non-text parts (media/embedded/opaque).

    A textual `before`/`after` quote can never authorize replacing a binary
    part, so the inventory is compared independently of the visible-text diff
    (F020). Text-bearing XML is excluded because a legitimate text repair
    rewrites it; media/embedded payloads are not.
    """
    if path.suffix.lower() != ".docx" or not path.is_file():
        return {}
    try:
        with zipfile.ZipFile(path) as zf:
            digests = {}
            for name in zf.namelist():
                if name.endswith("/") or name.endswith((".xml", ".rels")):
                    continue
                # A raw `zf.read(name)` inflated the whole member even when
                # the central directory declared a small size, and a corrupt
                # DEFLATE stream raised zlib.error/EOFError out of the repair
                # span validation. Use the shared bounded part read.
                info = zf.getinfo(name)
                if info.file_size > MAX_DOCX_PART_BYTES:
                    return {}
                with zf.open(info) as fh:
                    payload = fh.read(MAX_DOCX_PART_BYTES + 1)
                if len(payload) > MAX_DOCX_PART_BYTES:
                    return {}
                digests[name] = hashlib.sha256(payload).hexdigest()
            return digests
    except (OSError, KeyError, RuntimeError, zipfile.BadZipFile,
            zlib.error, EOFError):
        return {}


def _repair_spans_cover(pre: Path, cur: Path, rel: str, quotes: list,
                        pre_rel: str = None):
    """Why `rel`'s actual text change is outside the confirmed rows' spans, or None.

    `rel` is the POST-repair path. `pre_rel` is its pre-repair twin when the
    package's version token was re-applied (the audit pairs them by document
    identity); it defaults to `rel`, so the exact-path case is unchanged.

    The plan describes a span, and the ledger must quote the text it applied.
    Comparing the quoted text with the real pre/post content is what keeps a
    confirmed row from authorizing a whole-file replacement: every removed text
    run must sit inside a confirmed row's quoted `before`, and every added run
    inside its `after`. Checking each row against the WHOLE file instead made a
    valid repair with two confirmed rows in two paragraphs of one file fail each
    other's diff (the 2026-10-28 audit's F17).

    A row authorizes ONE occurrence of its quote, not every occurrence: its
    `before` and `after` occurrences are paired by ordinal. Without that binding
    a quote of a bare value (`10 -> 20`) matched the first occurrence and every
    later one, so a second unplanned `10 -> 20` elsewhere in the file passed the
    F03 guard. A row may cover several diff runs inside its one occurrence (a
    rewritten sentence is several opcodes, one edit).
    """
    pre_rel = pre_rel or rel
    # A CREATED file has no preimage: compare its full text against the empty
    # preimage so the confirmed `after` quote must cover all of it (F015).
    pre_text = ("" if not (pre / pre_rel).exists() and (cur / rel).is_file()
                else _repair_file_text(pre / pre_rel))
    cur_text = _repair_file_text(cur / rel)
    if pre_text is None or cur_text is None:
        # A binary/opaque file (an embedded object, a scanned PDF) has no text
        # to quote: the documented FILE-LEVEL bound applies, so the confirmed
        # row authorizes the file's change (F018). A text extension or a DOCX
        # that cannot be read still fails closed.
        _suf = Path(str(rel)).suffix.lower()
        if _suf not in _REPAIR_TEXT_EXTS and _suf != ".docx":
            return None
        return ("the changed file is binary/opaque, so its change is not covered by a "
                "confirmed textual quote")
    if str(rel).lower().endswith(".docx") \
            and _repair_binary_parts(pre / pre_rel) != _repair_binary_parts(cur / rel):
        # A text change does NOT authorize swapping an image/embedded part in
        # the same DOCX: compare the non-text inventory independently (F020).
        return ("the DOCX binary/embedded part inventory changed, so the change is not "
                "covered by a confirmed textual quote")
    if pre_text == cur_text:
        try:
            raw_changed = sha256_file(pre / pre_rel) != sha256_file(cur / rel)
        except OSError:
            raw_changed = True
        if raw_changed:
            # The visible text did not change, but bytes did (media/formatting):
            # no `before`/`after` text span authorizes that either (F020).
            return ("the file changed outside its visible text, so the change is not "
                    "covered by a confirmed textual quote")
        return None                     # no textual change
    # Compare NORMALIZED text and anchor every changed span to a concrete
    # occurrence of the quoted text.
    pre_n = _repair_text_norm(rel, pre_text)
    cur_n = _repair_text_norm(rel, cur_text)
    if pre_n == cur_n:
        return None
    quote_ns = [(_repair_text_norm(rel, b), _repair_text_norm(rel, a))
                for b, a in quotes]

    # Per row, every occurrence of the quote. A `before`/`after` pair is bound
    # through the REAL diff, not by occurrence ordinal: when the replacement
    # text already occurs earlier in the file, ordinal pairing bound an edit at
    # the later occurrence to the earlier unchanged one and rejected a valid
    # quote. A pure insertion/deletion has a span on only one side. (F03)
    _map_opcodes = _repair_diff_opcodes(
        pre_n, cur_n, trim_separators=_repair_collapses_whitespace(rel))

    def _map_pre_span(span):
        s, e = span
        lo, hi = None, None
        for tag, i1, i2, j1, j2 in _map_opcodes:
            if tag == "equal":
                a, b = max(s, i1), min(e, i2)
                if a < b:
                    c0, c1 = j1 + (a - i1), j1 + (b - i1)
                    lo = c0 if lo is None else min(lo, c0)
                    hi = c1 if hi is None else max(hi, c1)
            elif tag in ("replace", "delete"):
                if max(s, i1) < min(e, i2):
                    lo = j1 if lo is None else min(lo, j1)
                    hi = j2 if hi is None else max(hi, j2)
            else:                                  # insert
                if s <= i1 <= e:
                    lo = j1 if lo is None else min(lo, j1)
                    hi = j2 if hi is None else max(hi, j2)
        return None if lo is None else (lo, hi)

    row_pairs = []
    for before, after in quote_ns:
        pre_occs = _repair_occurrences(pre_n, before) if before else []
        cur_occs = _repair_occurrences(cur_n, after) if after else []
        if before and after:
            pairs = []
            for pspan in pre_occs:
                mapped = _map_pre_span(pspan)
                if mapped is None:
                    continue
                m0, m1 = mapped
                hits = [cspan for cspan in cur_occs
                        if m0 <= cspan[0] and cspan[1] <= m1]
                if not hits:
                    hits = [cspan for cspan in cur_occs
                            if cspan[0] < m1 and cspan[1] > m0]
                for cspan in hits:
                    if (pspan, cspan) not in pairs:
                        pairs.append((pspan, cspan))
            if not pre_occs:
                # A chained insertion row's `before` anchor can be text an
                # earlier row inserted, so it does not occur in the preimage.
                # Bind that row to its post-repair `after` occurrence (F05).
                pairs = [(None, cspan) for cspan in cur_occs]
        elif before:
            pairs = [(span, None) for span in pre_occs]
        elif after:
            pairs = [(None, span) for span in cur_occs]
        else:
            pairs = []
        row_pairs.append(pairs)

    def _trim(text: str, a: int, b: int):
        while a < b and text[a].isspace():
            a += 1
        while b > a and text[b - 1].isspace():
            b -= 1
        return a, b

    def _check(opcodes, allow_ws_edges: bool = False):
        assigned = {}   # row index -> the ONE occurrence index it authorizes
        for tag, i1, i2, j1, j2 in opcodes:
            if tag == "equal":
                continue
            candidates = []
            for row, pairs in enumerate(row_pairs):
                for occ, (pre_span, cur_span) in enumerate(pairs):
                    if pre_span is None and i1 == i2:
                        pre_ok = True
                    elif pre_span is not None:
                        ii1, ii2 = ((_trim(pre_n, i1, i2)
                                     if allow_ws_edges and cur_span is None and j1 == j2
                                     else (i1, i2)))
                        pre_ok = ((ii1 < ii2 or not allow_ws_edges)
                                  and pre_span[0] <= ii1 and ii2 <= pre_span[1])
                    else:
                        pre_ok = False
                    if cur_span is None and j1 == j2:
                        cur_ok = True
                    elif cur_span is not None:
                        jj1, jj2 = ((_trim(cur_n, j1, j2)
                                     if allow_ws_edges and pre_span is None and i1 == i2
                                     else (j1, j2)))
                        cur_ok = ((jj1 < jj2 or not allow_ws_edges)
                                  and cur_span[0] <= jj1 and jj2 <= cur_span[1])
                    else:
                        cur_ok = False
                    if pre_ok and cur_ok:
                        candidates.append((row, occ))
            if not candidates:
                return ("removed text is outside the confirmed rows' quoted `before`"
                        if tag in ("replace", "delete")
                        else "added text is outside the confirmed rows' quoted `after`")
            # Prefer a row already bound to this occurrence (several runs of one
            # edit), then the row with the fewest alternatives, so a row that can
            # authorize only one occurrence is not consumed by another edit.
            candidates.sort(key=lambda c: (0 if assigned.get(c[0]) == c[1] else 1,
                                           c[0] in assigned,
                                           len(row_pairs[c[0]]), c[0], c[1]))
            chosen = next((c for c in candidates
                           if c[0] not in assigned or assigned[c[0]] == c[1]), None)
            if chosen is None:
                return ("a confirmed row's quote matches more than one occurrence; "
                        "the edit is not bound to the quoted location")
            assigned[chosen[0]] = chosen[1]
        return None

    _err = _check(_repair_diff_opcodes(
        pre_n, cur_n, trim_separators=_repair_collapses_whitespace(rel)))
    if _err is None:
        return None
    # The token diff can anchor a pure insertion at the token AFTER a quoted
    # `before` span (the whitespace separator belongs to the preceding token),
    # so a legitimate appended sentence reads as outside the quote. The
    # quote-atomized pass tolerates that whitespace edge and still requires
    # every changed run to lie inside a confirmed row's quote. It used to run
    # only when some row was a pure insertion/deletion, which a replacement
    # row that appends a sentence is not (2026-12-20 A-001).
    _quotes = [q for pair in quote_ns for q in pair if q]
    if _quotes:
        _alt = _repair_quote_diff_opcodes(pre_n, cur_n, _quotes)
        if _check(_alt, allow_ws_edges=True) is None:
            return None
    return _err

def _repair_plan_span_end(p_end: int, pre_n: str, cur_n: str, opcodes) -> int:
    """End (exclusive) in `cur_n` of the text that replaces `pre_n[:p_end]`'s tail.

    Used only for an occurrence whose START is inside a changed span. The last
    character of `wrong` may fall in the following equal run (the `10` in
    `10 -> increased to 20` keeps its trailing `0`), so the window must extend
    to the mapped occurrence END, not stop at the replaced character.
    """
    if p_end <= 0:
        return None
    pos = p_end - 1
    for tag, i1, i2, j1, j2 in opcodes:
        if tag == "equal" and i1 <= pos < i2:
            return j1 + (p_end - i1)
        if tag in ("replace", "delete") and i1 <= pos < i2:
            return j2
    if p_end == len(pre_n):
        return len(cur_n)
    return None


def _repair_plan_pair_spans(pre_n: str, cur_n: str, opcodes, wrong: str,
                            correct: str) -> list:
    """Pre spans of `wrong` that the ACTUAL diff replaces with `correct`.

    The old plan-pair check reused `_repair_spans_cover`'s ordinal pairing,
    which pairs the FIRST `wrong` occurrence with the FIRST `correct`
    occurrence. When the correct value already occurs earlier in the document,
    a legitimate edit at the planned occurrence was paired with the earlier
    occurrence and rejected. Mapping each `wrong` occurrence through the real
    diff is independent of occurrence order; the occurrence must also have
    changed (unless `correct` extends `wrong`, e.g. HSP -> HSPs).

    A replacement may be WIDER than the planned value: `10` can become
    `increased to 20` because the surrounding wording changed too. The plan is
    still realized when `correct` occurs anywhere in the replaced window, so
    the window runs from the first changed position to the mapped END of the
    occurrence (`10`'s trailing `0` can sit in the following equal run).
    """
    _w_core, c_core = _repair_plan_core(wrong, correct)
    pre_occs = _repair_occurrences(pre_n, wrong)
    spans = []
    for p, p_end in pre_occs:
        q = None
        changed = None
        for tag, i1, i2, j1, j2 in opcodes:
            if tag == "equal" and i1 <= p < i2:
                q = j1 + (p - i1)
                break
            if tag in ("replace", "delete") and i1 <= p < i2:
                q = j1
                changed = (tag, i1, i2, j1, j2)
                break
            if tag == "insert" and p == i1:
                q = j1
                changed = (tag, i1, i2, j1, j2)
                break
        if q is None and p == len(pre_n):
            q = len(cur_n)
        if q is None:
            continue
        if changed is None:
            # The quoted `wrong` span can begin in unchanged leading context
            # while the actual edit sits later inside [p, p_end). Inspect every
            # opcode intersecting the occurrence, not only the one containing
            # its first character (F04).
            for tag, i1, i2, j1, j2 in opcodes:
                if tag == "equal":
                    continue
                if tag == "insert":
                    if p <= i1 < p_end:
                        changed = (tag, i1, i2, j1, j2)
                        break
                elif max(p, i1) < min(p_end, i2):
                    changed = (tag, i1, i2, j1, j2)
                    break
            if changed is None and correct.endswith(wrong) \
                    and len(correct) > len(wrong):
                # Token alignment can anchor an insertion opcode BEFORE the
                # quoted `wrong` occurrence when the inserted tail duplicates
                # nearby context, so the mapped `q` lands on the unchanged
                # anchor inside `correct` while the inserted prefix precedes it
                # (F04: insert X-916 before the X-917 anchor). Bind `correct`
                # when its unchanged suffix is the mapped occurrence and an
                # inserted run overlaps the new prefix.
                q_end_pre = _repair_plan_span_end(p_end, pre_n, cur_n, opcodes)
                if q_end_pre is not None:
                    scan = cur_n.find(correct,
                                      max(0, q_end_pre - len(correct)),
                                      q_end_pre + 1)
                    while scan >= 0:
                        if (scan + len(correct) == q_end_pre and scan < q
                                and any(tag == "insert"
                                        and max(scan, j1) < min(q, j2)
                                        for tag, _i1, _i2, j1, j2 in opcodes)):
                            spans.append((p, p_end, scan))
                            break
                        scan = cur_n.find(correct, scan + 1, q_end_pre + 1)
                    else:
                        scan = -1
                    if scan >= 0:
                        continue
        if changed is not None:
            q_end = _repair_plan_span_end(p_end, pre_n, cur_n, opcodes)
            if q_end is None or q_end < q:
                continue
            idx = cur_n.find(correct, q, q_end)
            corr_end = idx + len(correct) if idx >= 0 else None
            if idx < 0 and c_core:
                # The plan's correction may be realized as a punctuation-only
                # paraphrase (the literal form would introduce FMT-T8b). Bind
                # the changed words, not the parentheses around them.
                idx = cur_n.find(c_core, q, q_end)
                if idx >= 0:
                    corr_end = idx + len(c_core)
            if idx < 0 and c_core:
                hit = _repair_word_span_bounds(cur_n, c_core, q, q_end)
                idx, corr_end = hit if hit else (None, None)
            if idx is None or idx < 0:
                if changed[0] == "insert" and cur_n.startswith(correct, q):
                    idx, corr_end = q, q + len(correct)
                elif c_core:
                    hit = _repair_word_span_bounds(
                        cur_n, c_core, q, min(len(cur_n), q_end + 400))
                    idx, corr_end = hit if hit else (None, None)
                if idx is None or idx < 0:
                    continue
            if changed[0] == "insert":
                # The located correction must cover the inserted run; an
                # unrelated insert must not discharge a row whose `correct`
                # is only an unchanged substring of `wrong` (R01). A row the
                # pre-existing start-anchored path already accepted (the
                # correction starts at the mapped occurrence and the quoted
                # text around it changed) stays accepted.
                j1, j2 = changed[3], changed[4]
                covered = idx <= j1 and j2 <= (corr_end if corr_end is not None
                                               else idx)
                if not covered:
                    unchanged = cur_n[q:q + len(wrong)] == wrong
                    baseline_ok = (cur_n.startswith(correct, q)
                                   and not (unchanged and not (
                                       correct.startswith(wrong)
                                       and len(correct) > len(wrong))))
                    if not baseline_ok:
                        continue
            spans.append((p, p_end, idx))
            continue
        if not cur_n.startswith(correct, q):
            # A pure insertion whose extension was paraphrased to satisfy the
            # format ruler: the plan's inserted words must occur right after
            # the anchor, in the same sentence, not somewhere else in the file.
            ins = correct[len(wrong):] if correct.startswith(wrong) else ""
            if ins and c_core:
                w_start = q + len(wrong)
                w_end = min(len(cur_n), w_start + 400)
                if _repair_word_span_index(cur_n, c_core, w_start, w_end) is None:
                    continue
                spans.append((p, p_end, q))
                continue
            continue
        unchanged = cur_n[q:q + len(wrong)] == wrong
        if unchanged and not (correct.startswith(wrong) and len(correct) > len(wrong)):
            continue
        spans.append((p, p_end, q))
    return spans


_LOCATION_FILE_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_.\-])(?:[A-Za-z0-9_.\-]+/)*[A-Za-z0-9_][A-Za-z0-9_.\-]*"
    r"\.(?:tex|md|docx|doc|pdf|py|json|csv|txt|bib|rtf|html|htm|xml|yaml|yml|"
    r"js|ts|png|jpg|jpeg|svg|xlsx|zip|gz|tgz|tar|bbl|aux|log|swp|sh|ipynb|"
    r"r|c|h|cpp|hpp|java|sql|toml|ini|cfg|conf)(?![A-Za-z0-9])", re.I)


def _foreign_line_locator(loc: str, line_start: int, rel=None, pre_rel=None) -> bool:
    """Whether a `line N` mention belongs to a DIFFERENT file than the target.

    A repair row's `location` is free prose, and bookkeeping rows often name a
    line in the document they describe ("DIFF_LEDGER.md row for main.tex line
    114, cell ..."). Treating that number as a line of the target file either
    fails to resolve (valid row rejected) or authorizes an unrelated line.
    The nearest file-like token before the number decides: if it names another
    document (or another path), the line mention is not a target-file locator.
    """
    if rel is None:
        return False
    chunk = re.split(r"[,;\n]", loc[:line_start])[-1]
    tokens = _LOCATION_FILE_TOKEN_RE.findall(chunk)
    if not tokens:
        return False
    nearest = tokens[-1].replace("\\", "/")
    targets = {str(rel or "").replace("\\", "/"), str(pre_rel or "").replace("\\", "/")}
    targets = {t for t in targets if t}
    names = {Path(t).name.lower() for t in targets}
    if "/" in nearest:
        return not any(nearest == t or nearest.endswith("/" + t)
                       or t.endswith("/" + nearest) for t in targets)
    return nearest.lower() not in names


def _repair_location_regions(text: str, location, norm_text: str = None,
                             rel: str = None, pre_rel: str = None):
    """Text regions a plan row's free-text `location` names, best effort.

    The plan contract spells `location` as prose ("Results, paragraph 3") or a
    page/line locator. `text` is the pre-edit text BEFORE whitespace collapsing;
    the returned regions are offsets into `norm_text` (the comparison form the
    plan spans use). An explicit `line N` maps to that line and an explicit
    `paragraph N`/`para N` maps to the Nth non-empty line of the named section,
    so a plan at "Results, paragraph 2" is not discharged by editing paragraph 1.
    A line mention attached to ANOTHER file name in the location prose is
    ignored (it is not a locator for the target file; the wrong/correct quote
    binds the row).

    Returns `[]` when the location carries no usable locator, and `None` when an
    explicit line/paragraph qualifier cannot be resolved. The caller fails
    closed on `None` when `wrong` repeats rather than keeping the diff-anchored
    binding alone.
    """
    loc = " ".join(str(location or "").split()).strip()
    if not loc:
        return []
    norm_text = text if norm_text is None else norm_text

    def _region(raw_start, raw_end):
        if "\n" in norm_text:
            # A line-preserving comparison form (`.py`): locate the exact text.
            snippet = _repair_norm(text[raw_start:raw_end])
            if not snippet:
                return None
            i = norm_text.find(snippet)
            if i < 0:
                return None
            return (i, i + len(snippet))
        # The prose comparison form collapses whitespace: map the raw offsets
        # directly, so two identical paragraphs do not both resolve to the
        # first occurrence.
        start = _repair_norm_position(text, raw_start)
        end = _repair_norm_position(text, raw_end)
        if end <= start:
            return None
        return (start, end)

    m = None
    for candidate in re.finditer(
            r"(?i)(?<![A-Za-z0-9])(?:line|ln|l)\.?\s*(\d+)\b", loc):
        if not _foreign_line_locator(loc, candidate.start(), rel, pre_rel):
            m = candidate
            break
    if m is None:
        tail = re.search(r":(\d+)$", loc)
        if tail is not None and not _foreign_line_locator(loc, tail.start(), rel, pre_rel):
            m = tail
    if m is not None:
        if "\n" not in text:
            # An explicit line locator cannot be resolved in a newline-free
            # file; returning [] made the caller read it as "no usable
            # locator" and accept ANY occurrence of the repeated value. Fail
            # closed as the docstring promises (F019).
            return None
        if len(m.group(1)) > 18:
            # A 5000-digit line is not a locator; int() would raise and abort
            # the repair revalidation.
            return None
        n = int(m.group(1))
        lines = text.splitlines(keepends=True)
        if 1 <= n <= len(lines):
            if "\n" in norm_text:
                # A line-preserving comparison form (`.py`): the same line
                # number addresses the same normalized line.
                norm_lines = norm_text.splitlines(keepends=True)
                if 1 <= n <= len(norm_lines):
                    start = sum(len(line) for line in norm_lines[:n - 1])
                    return [(start, start + len(norm_lines[n - 1]))]
                return None
            start = sum(len(line) for line in lines[:n - 1])
            region = _region(start, start + len(lines[n - 1]))
            return [region] if region else None
        return None
    pm = re.search(r"(?i)(?:paragraph|para)\.?\s*(\d+)\b", loc)
    if pm is not None and len(pm.group(1)) > 18:
        # A 5000-digit paragraph is not a locator either: int() would raise and
        # abort the repair revalidation (the line branch above fails closed for
        # the same reason).
        return None
    paragraph = int(pm.group(1)) if pm else None
    page_m = re.search(
        r"(?i)(?<![A-Za-z0-9])(?:p\.\s*|pp\.\s*|p\s+|pp\s+|pages?\s*)\d+", loc)
    anchors = []
    for chunk in re.split(r"[,;:—–]|\s+-\s+", loc):
        chunk = re.sub(r"(?i)\s+(?:p|pp|page|line|paragraph|para)\.?\s*\d+.*$",
                       "", chunk).strip()
        chunk = re.sub(r"(?i)^(?:p|pp|page|line|paragraph|para)\.?\s*\d+\b\s*",
                       "", chunk).strip()
        if chunk and chunk not in anchors:
            anchors.append(chunk)
    regions = []
    for anchor in anchors:
        pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(anchor)
                         + r"(?![A-Za-z0-9])", re.I)
        for match in pat.finditer(text):
            s = match.start()
            prefix = text[max(0, s - 80):s]
            line_start = text.rfind("\n", 0, s) + 1
            line_end = text.find("\n", s)
            same_line = text[line_start:
                             len(text) if line_end < 0 else line_end].strip()
            is_heading = (bool(re.search(r"(?:^|\s)#{1,6}\s+$", prefix))
                          or bool(re.search(r"\\(?:sub)*section\*?\{\s*$", prefix))
                          or same_line.lower() == anchor.lower())
            if is_heading:
                nxt = re.search(r"(?:\s#|\s\\(?:sub)*section\*?\{)", text[s:])
                section_end = s + nxt.start() if nxt else len(text)
                if paragraph is not None:
                    nl = text.find("\n", s)
                    body_start = len(text) if nl < 0 else nl + 1
                    paras, off = [], body_start
                    for line in text[body_start:section_end].splitlines(keepends=True):
                        if line.strip():
                            lstripped = line.lstrip()
                            paras.append((off + len(line) - len(lstripped),
                                          off + len(line.rstrip("\r\n"))))
                        off += len(line)
                    if 1 <= paragraph <= len(paras):
                        region = _region(*paras[paragraph - 1])
                        if region:
                            regions.append(region)
                    continue
                region = _region(s, section_end)
                if region:
                    regions.append(region)
                continue
            if paragraph is not None:
                continue
            # A non-heading anchor names the sentence around it, not the whole
            # line: `B` in "A 10. B 10." must not authorize the edit at A.
            seps = (". ", "! ", "? ", ".\n", "!\n", "?\n")
            prev = max(text.rfind(sep, 0, s) for sep in seps)
            line_start = text.rfind("\n", 0, s) + 1
            ends = [x for sep in seps for x in (text.find(sep, s),) if x >= 0]
            if ends:
                raw_end = min(ends) + 1
            else:
                nl = text.find("\n", s)
                raw_end = len(text) if nl < 0 else nl
            region = _region(prev + 2 if prev >= 0 else line_start, raw_end)
            if region:
                regions.append(region)
    if paragraph is not None:
        return regions or None
    if not anchors and page_m is not None:
        # An explicit page locator is documented, but a raw text file carries no
        # pagination to resolve it against. Fail closed (None) instead of
        # returning [] and letting callers treat it as "no locator" (F005).
        return None
    if not regions and page_m is not None:
        return None
    return regions


def _repair_plan_pairs_cover(pre: Path, cur: Path, rel: str, rows: list,
                             pre_rel: str = None):
    """Why a plan's `wrong`/`correct` pair is not realized by the real diff, or None.

    `rel` is the POST-repair path; `pre_rel` is its pre-repair twin when a
    document was renamed by the version-token pass (default: `rel`). `rows` are
    `(wrong, correct, location)` triples. Each literal pair must be realized by
    a diff replacement at one of its occurrences. When `wrong` occurs more than
    once, the plan's `location` must name the region of the occurrence that was
    actually replaced, so a plan at location B is not discharged by editing the
    same value at A. An explicit `line N` or `paragraph N` qualifier that cannot
    be resolved fails closed; an unqualified/unresolvable prose anchor keeps the
    diff-anchored binding.
    """
    pre_rel = pre_rel or rel
    pre_text = _repair_file_text(pre / pre_rel)
    cur_text = _repair_file_text(cur / rel)
    if pre_text is None or cur_text is None or pre_text == cur_text:
        return None
    pre_n = _repair_text_norm(rel, pre_text)
    cur_n = _repair_text_norm(rel, cur_text)
    if pre_n == cur_n:
        return None
    opcodes = _repair_diff_opcodes(pre_n, cur_n)
    for wrong, correct, location in rows:
        if not wrong or wrong == correct:
            # A formatting-only row (italic/bold) has no text pair to bind.
            # A pure insertion with an empty `wrong` has no anchor either; the
            # ledger insertion check owns it. A pure DELETION (`correct == ""`)
            # still has a `wrong` occurrence to anchor, so it stays checked:
            # skipping it would drop the repeated-occurrence location guard.
            continue
        spans = _repair_plan_pair_spans(pre_n, cur_n, opcodes, wrong, correct)
        if not spans:
            return True
        if len(_repair_occurrences(pre_n, wrong)) > 1:
            regions = _repair_location_regions(pre_text, location, norm_text=pre_n,
                                               rel=rel, pre_rel=pre_rel)
            if regions is None or (regions and not any(
                    r0 <= p < r1 for p, _p_end, _q in spans for r0, r1 in regions)):
                return True
    return None


def _repair_pure_rows_cover(pre: Path, cur: Path, rel: str, rows: list,
                            pre_rel: str = None):
    """Why a pure insertion/deletion row authorizes text beyond its plan, or None.

    A pure row has only one side (`wrong=""` for an insertion, `correct=""` for
    a deletion), so the ledger-quote span check alone let one planned change
    authorize any extra bytes the repair's own self-written quote happened to
    contain (F07).  Require every changed character on that side to lie inside
    an occurrence of the plan's literal text; whitespace may accompany it.
    """
    pre_rel = pre_rel or rel
    pre_text = ("" if not (pre / pre_rel).exists() and (cur / rel).is_file()
                else _repair_file_text(pre / pre_rel))
    cur_text = _repair_file_text(cur / rel)
    if pre_text is None or cur_text is None:
        return None
    pre_n = _repair_text_norm(rel, pre_text)
    cur_n = _repair_text_norm(rel, cur_text)
    if pre_n == cur_n:
        return None
    def covered(pos: int, texts: list, hay: str) -> bool:
        return any(a <= pos < b for text in texts if text
                   for a, b in _repair_occurrences(hay, text))

    pure_ins = [_repair_text_norm(rel, c) for w, c, _loc in rows
                if not _repair_text_norm(rel, w) and _repair_text_norm(rel, c)]
    pure_del = [_repair_text_norm(rel, w) for w, c, _loc in rows
                if _repair_text_norm(rel, w) and not _repair_text_norm(rel, c)]
    mixed_ins = [_repair_text_norm(rel, c) for w, c, _loc in rows
                 if _repair_text_norm(rel, w) and _repair_text_norm(rel, c)]
    mixed_del = [_repair_text_norm(rel, w) for w, c, _loc in rows
                 if _repair_text_norm(rel, w) and _repair_text_norm(rel, c)]
    mixed = bool(mixed_ins)

    def _check(opcodes):
        if pure_ins:
            for tag, _i1, _i2, j1, j2 in opcodes:
                if tag != "insert":
                    continue
                for pos in range(j1, j2):
                    # A replacement row's own insert opcode is authorized by its
                    # planned `correct` text; only a pure-insertion row may not
                    # add text outside its own plan. (F04)
                    if not cur_n[pos].isspace() and not covered(
                            pos, pure_ins + mixed_ins, cur_n):
                        return ("a pure-insertion row added text outside its plan's "
                                "`correct`")
            if not pure_del and not mixed:
                for tag, i1, i2, _j1, _j2 in opcodes:
                    if tag in ("delete", "replace") and pre_n[i1:i2].strip():
                        return "a pure-insertion row deleted text its plan does not authorize"
        if pure_del:
            for tag, i1, i2, _j1, _j2 in opcodes:
                if tag != "delete":
                    continue
                for pos in range(i1, i2):
                    if not pre_n[pos].isspace() and not covered(
                            pos, pure_del + mixed_del, pre_n):
                        return ("a pure-deletion row removed text outside its plan's "
                                "`wrong`")
            if not pure_ins and not mixed:
                for tag, _i1, _i2, j1, j2 in opcodes:
                    if tag in ("insert", "replace") and cur_n[j1:j2].strip():
                        return "a pure-deletion row added text its plan does not authorize"
        return None

    _err = _check(_repair_diff_opcodes(pre_n, cur_n))
    if _err is None:
        return None
    if pure_ins or pure_del:
        _alt = _repair_quote_diff_opcodes(pre_n, cur_n, pure_ins + pure_del)
        if _check(_alt) is None:
            return None
    return _err


# The bounded repair is documented to update its own ledger/report/changelog as
# it applies the plan; those files are bookkeeping, not unplanned manuscript
# edits, so the application audit below allows them. The hand-off report is
# MANUAL_STEPS.md, or AUTHOR_TO_COMPLETE_README under the readme policy. The
# classified TODO CSV is DERIVED from that report by the orchestrator
# (`manual_todo_gate`), so a repair that mirrors the new row into it (as several
# sessions do) is updating the same bookkeeping, not an unplanned manuscript
# edit; the postcheck regenerates it from the markdown either way.
REPAIR_BOOKKEEPING = {"REPAIR_LEDGER.json", "REPAIR_LEDGER.md", "CHANGELOG.md",
                      "REVISION_REPORT.md", "revision_report.json", "MANUAL_STEPS.md",
                      "MANUAL_TODO.csv", AUTHOR_TO_COMPLETE_README}


def _repair_bookkeeping_rel(rel: str) -> bool:
    """True for a package-relative path the bounded repair may change freely.

    The application audit exists to bound MANUSCRIPT edits ("applies only the
    confirmed rows"). Three classes of path are not manuscript edits:

      * the repair's own bookkeeping -- its ledger/changelog/report/hand-off
        report and the derived TODO CSV. This is the SAME class the corpus walk
        already excludes (`is_bookkeeping_name`), so an audit cannot disagree
        with the corpus about what is content. A hand-off report is prose, so a
        ledger `before`/`after` quote of it is a summary in practice; the
        file-level bound is the documented bound for bookkeeping.
      * stage scratch under `work/` at ANY depth (`CORPUS_EXCLUDE_TOP`): it
        never enters the corpus, the version token, the pin or the judged
        package. A repair that re-renders the manuscript it just edited
        (`work/render/*.md`, `.html`, `.pdf`) is updating a derived view, and
        that re-render is not an unplanned manuscript edit.
    """
    parts = [p for p in str(rel or "").split("/") if p and p != "."]
    if not parts:
        return False
    if any(part in CORPUS_EXCLUDE_TOP for part in parts[:-1]):
        return True
    name = parts[-1]
    return (name in REPAIR_BOOKKEEPING
            or is_bookkeeping_name(name)
            or is_author_to_complete_readme_name(name))


def repair_plan_literal_problems(sb: Path, rows: list, base_dir: Path = None,
                                 label: str = None) -> list:
    """Plan rows whose `wrong` is not literal text of the file they name.

    The bounded repair re-reads `wrong` as literal text: a descriptive value (a
    line number, a parenthetical, several separated quotes) cannot be found in
    the file, so the repair fails AFTER editing the package -- and the failure
    used to blame the applied edits instead of the plan. Catching it at the
    audit keeps the failure where the operator can fix it, and keeps a
    descriptive row from being "verified" only because the check could not find
    its text.

    The comparison MUST be the repair's own reader and normaliser
    (`_repair_file_text` / `_repair_text_norm`): a real DOCX is a deflated zip
    whose paragraph text is not in its raw bytes, `.py` indentation is syntax
    (not collapsible whitespace), and an opaque file has no text at all. Reading
    the raw bytes here rejected every valid DOCX/`.py` row and every opaque
    file before the repair could even try them.
    """
    problems = []
    base = Path(base_dir) if base_dir is not None else Path(sb) / REVISED_DIR
    where = label or (REVISED_DIR if base_dir is None else base.name)
    for row in rows or ():
        rel = strip_leading_dot_slash(str(row.get("file") or ""))
        wrong = str(row.get("wrong") or "")
        if not rel or not wrong.strip():
            continue
        path = base / rel
        text = _repair_file_text(path)
        if text is None:
            if not path.exists():
                # A row that quotes `wrong` in a file that is absent cannot be
                # repaired: the plan is invalid, not "opaque" (F207).
                problems.append(
                    f"{row.get('id') or '?'} names {rel}, which does not exist in "
                    f"{where}/; a replacement/deletion row must name a file the "
                    f"pre-repair package carries.")
            continue                   # opaque: the repair's span audit decides
        if _repair_text_norm(rel, wrong) in _repair_text_norm(rel, text):
            continue
        problems.append(
            f"{row.get('id') or '?'} `wrong` is not literal text of {rel}: {wrong[:100]!r}. "
            f"Quote the shortest VERBATIM fragment of the file (the location and the "
            f"reasoning belong in `location`/`basis`/`edit`); a description cannot be found "
            f"or applied by the bounded repair.")
    return problems


def _repair_addition_at_location(rel: str, text, correct: str, location) -> bool:
    """Whether a pure addition is already present where the row says to add it.

    A global `correct in text` check dropped a legitimate new copy when the
    same sentence or statement already appeared elsewhere in the file. The plan
    names a location; only that region proves a no-op. When the location carries
    no usable locator, keep the old global check so an unresolvable no-op row
    still fails closed.
    """
    norm_text = _repair_text_norm(rel, text)
    norm_correct = _repair_text_norm(rel, correct)
    if norm_correct not in norm_text:
        return False
    regions = _repair_location_regions(text, location, norm_text=norm_text, rel=rel)
    if regions is None:
        # An explicit line/paragraph/page qualifier that cannot be resolved is
        # not proof that the addition is already present; do not drop the row.
        return False
    if not regions:
        return True
    return any(norm_correct in norm_text[r0:r1] for r0, r1 in regions)


def _repair_style_only_row(row) -> bool:
    """True for an explicit style-only repair-plan row (`operation: style`)."""
    if not isinstance(row, dict):
        return False
    return (str(row.get("operation") or "").strip().lower() == "style"
            or bool(row.get("style_only")))


def _repair_docx_style_parts(path: Path) -> dict:
    """Digest the style-bearing DOCX parts (document.xml + styles.xml)."""
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            return {name: hashlib.sha256(zf.read(name)).hexdigest()
                    for name in ("word/document.xml", "word/styles.xml")
                    if name in names}
    except (OSError, KeyError, RuntimeError, zipfile.BadZipFile, zlib.error,
            EOFError):
        return {}


def _repair_docx_paragraph_styles(path: Path):
    """[(visible text, live paragraph style id)] of a DOCX, or None."""
    try:
        pairs = _docx_paragraphs_with_styles(path)
    except Exception:                                              # noqa: BLE001
        return None
    if pairs is None:
        return None
    return [(text, style or "") for text, style in pairs]


def _repair_style_only_problem(pre: Path, cur: Path, rel: str,
                               pre_rel: str = None, rows=None):
    """Why a declared style-only DOCX row is not satisfied, or None.

    The row authorizes ONLY a paragraph-style change to the paragraph its
    `wrong`/`correct` quote names, leaving the visible text byte-identical and
    the binary/embedded parts unchanged. A style change on a different
    paragraph (or no style change on the quoted one) is rejected (R04). This is
    the explicit route for a correction such as F-008 (F20); an unmarked
    formatting-only change is still refused.
    """
    pre_rel = pre_rel or rel
    if Path(str(rel)).suffix.lower() != ".docx":
        return "a style-only row must name a .docx file"
    p0, p1 = pre / pre_rel, cur / rel
    if not p0.is_file() or not p1.is_file():
        return "the style-only row's pre- or post-repair DOCX is missing"
    pre_text, cur_text = _repair_file_text(p0), _repair_file_text(p1)
    if pre_text is None or cur_text is None:
        return "the style-only row's DOCX cannot be read for the visible-text check"
    if _repair_norm(pre_text) != _repair_norm(cur_text):
        return "a style-only row changed the visible text; use a text row for text edits"
    if _repair_binary_parts(p0) != _repair_binary_parts(p1):
        return "a style-only row changed a binary/embedded DOCX part"
    try:
        unchanged = sha256_file(p0) == sha256_file(p1)
    except OSError:
        unchanged = False
    if unchanged:
        return "the style-only row is a no-op: the file is byte-identical to the pre-repair copy"
    pre_paras = _repair_docx_paragraph_styles(p0)
    cur_paras = _repair_docx_paragraph_styles(p1)
    if pre_paras is None or cur_paras is None:
        return "the style-only row's DOCX paragraphs cannot be read"
    if len(pre_paras) != len(cur_paras):
        return "a style-only row changed the document's paragraph structure"
    row_list = [r for r in (rows or ()) if isinstance(r, dict)]
    if not row_list:
        return "a style-only row must quote the paragraph it restyles"
    changed = {i for i in range(len(pre_paras))
               if pre_paras[i][1] != cur_paras[i][1]}
    quoted = set()
    for row in row_list:
        quote = _repair_norm(row.get("wrong") or row.get("correct") or "")
        if not quote:
            return "a style-only row must quote the paragraph it restyles"
        matched = {i for i, (text, _style) in enumerate(pre_paras)
                   if quote in _repair_norm(text)}
        if not matched:
            return ("the style-only row's quoted paragraph text is not in the "
                    "pre-repair DOCX")
        quoted |= matched
        if not (matched & changed):
            return ("a style-only row restyled a paragraph other than the quoted "
                    "paragraph (the quoted paragraph's style is unchanged)")
    if changed - quoted:
        return ("a style-only row changed the style of a paragraph it does not "
                "quote")
    if _repair_docx_style_parts(p0) == _repair_docx_style_parts(p1):
        return ("the style-only row changed no DOCX style-bearing part "
                "(word/document.xml / word/styles.xml)")
    return None


def audit_revision_plan_rows(sb: Path, rows: list) -> dict:
    """The AUDITOR's per-row disposition for one revision repair plan (2026-12-13).

    The reviewing session PROPOSES rows; this deterministic pass adjudicates each
    one against the bytes it names and records `confirmed` / `dropped` with the
    reason. It is deliberately mechanical: the observed failure mode of an
    LLM auditor was a closure with no probe behind it, and a row is either
    re-derivable from the package or it is not.

    A dropped row is never handed to the bounded repair (the stage fails with
    the reasons, exactly as the literal-text check already did); the record
    exists so the operator can see WHICH row was rejected and why, instead of
    one opaque stage error.
    """
    seen_ids, seen_pairs = set(), set()
    dispo = []
    for row in rows or ():
        if not isinstance(row, dict):
            dispo.append({"id": "", "verdict": "dropped", "reason": "row is not an object"})
            continue
        rid = str(row.get("id") or "").strip()
        rel = strip_leading_dot_slash(str(row.get("file") or ""))
        wrong = str(row.get("wrong") or "").strip()
        correct = str(row.get("correct") or "").strip()
        location = str(row.get("location") or "").strip()
        pair = (rel, location, wrong, correct)
        reason = ""
        if not rid:
            reason = "row has no id"
        elif rid in seen_ids:
            reason = "duplicate row id"
        elif not rel:
            reason = "row names no file"
        elif not str(row.get("location") or "").strip():
            reason = "row carries no location"
        elif not wrong and not correct:
            reason = "row quotes neither side of the edit"
        elif wrong and correct and wrong == correct:
            if _repair_style_only_row(row):
                if Path(rel).suffix.lower() != ".docx":
                    reason = "a style-only row must name a .docx file"
                else:
                    path = Path(sb) / REVISED_DIR / rel
                    if not path.exists():
                        reason = f"{rel} does not exist in {REVISED_DIR}/"
                    else:
                        text = _repair_file_text(path)
                        if text is None:
                            reason = ("the style-only row's DOCX cannot be read for "
                                      "the quoted-paragraph check")
                        elif _repair_text_norm(rel, wrong) not in \
                                _repair_text_norm(rel, text):
                            reason = ("the style-only row's quoted paragraph text is "
                                      "not literal visible text of the file")
            else:
                reason = "`correct` is identical to `wrong`"
        elif _repair_style_only_row(row):
            reason = ("a style-only row must quote identical visible text in "
                      "`wrong` and `correct`")
        elif pair in seen_pairs:
            reason = "the same file+location+text plan is planned twice"
        else:
            path = Path(sb) / REVISED_DIR / rel
            if not path.exists():
                reason = f"{rel} does not exist in {REVISED_DIR}/"
            text = _repair_file_text(path) if path.exists() else None
            if not reason and text is not None:
                # A pure ADDITION quotes no `wrong` text; its check is that the
                # correction is not already there. A pure DELETION quotes no
                # `correct`; it must find its span. A replacement must find
                # `wrong`. (The parser already requires the keys; this pass
                # decides whether the row can be re-derived.)
                if wrong:
                    if _repair_text_norm(rel, wrong) not in _repair_text_norm(rel, text):
                        reason = "`wrong` is not literal text of the file"
                elif _repair_addition_at_location(
                        rel, text, correct, row.get("location")):
                    reason = "the proposed addition is already present"
        seen_ids.add(rid)
        if not reason:
            seen_pairs.add(pair)
        dispo.append({"id": rid, "file": rel,
                      "verdict": "dropped" if reason else "confirmed",
                      "reason": reason})
    return {"rows": dispo,
            "confirmed": sum(1 for d in dispo if d["verdict"] == "confirmed"),
            "dropped": sum(1 for d in dispo if d["verdict"] == "dropped")}


def repair_plan_nesting_problems(sb: Path, rows: list, base_dir: Path = None) -> list:
    """Plan rows whose correction introduces nested parentheses (FMT-T8b).

    A correction that wraps a new parenthetical inside an existing one is
    textually valid but introduces the finding-tier defect, so the repair
    postcheck rejects the whole package AFTER the edit (and a paraphrase around
    the check then fails the ledger binding). A document that ALREADY contains
    a nested pair is not made worse by editing inside it: the postcheck fails a
    NEW family, not another occurrence. Catch the new family in the plan, where
    the auditor can re-plan a comma appositive or a separate sentence.
    """
    problems = []
    base = Path(base_dir) if base_dir is not None else Path(sb) / REVISED_DIR
    for row in rows or ():
        rel = strip_leading_dot_slash(str(row.get("file") or ""))
        wrong = _repair_norm(row.get("wrong") or "")
        correct = _repair_norm(row.get("correct") or "")
        if not rel or not wrong or wrong == correct or _repair_bookkeeping_rel(rel):
            continue
        text = _repair_file_text(base / rel)
        if text is None:
            continue
        norm = _repair_text_norm(rel, text)
        start = norm.find(wrong)
        if start < 0:
            continue
        # The postcheck fails a NEW finding-tier FAMILY, and FMT-T8b is
        # "nested parentheses" (an opening parenthesis inside another pair).
        # Compare the file-wide pattern, not a local depth: a document that
        # already contains a nested pair may be edited inside it (the family is
        # already reported), while a new top-level pair is not nested at all.
        post_norm = norm[:start] + correct + norm[start + len(wrong):]
        nested = re.compile(r"\([^()]*\(")
        if not nested.search(norm) and nested.search(post_norm):
            problems.append(
                f"{row.get('id') or '?'} would introduce nested parentheses in {rel} "
                f"(FMT-T8b); rewrite the correction without nesting "
                f"(a comma appositive or a separate sentence)")
    return problems


def _snapshot_revised_prerepair(sb: Path) -> str:
    """Snapshot revised/ to revised_prerepair/ WITHOUT following nested links.

    `shutil.copytree(..., symlinks=False)` followed a nested `revised/sub ->
    /outside` link and copied outside content into the audited baseline, and a
    planted `revised_prerepair` symlink was accepted by the old `pre.exists()`
    guard (copytree then copied the outside tree back into revised/ on a
    rollback). The snapshot must be a REAL directory, and nested links must stay
    links: copy_into still refuses them, so outside bytes never become package
    content (F12). Returns "" on success or a failure reason.
    """
    sb = Path(sb)
    pre = sb / "revised_prerepair"
    if pre.is_symlink() or (pre.exists() and not pre.is_dir()):
        rmtree_force(pre)
    if pre.is_symlink() or (pre.exists() and not pre.is_dir()):
        return "revised_prerepair/ is a symlink or not a directory"
    if not pre.exists():
        rev = sb / REVISED_DIR
        # is_dir() FOLLOWS a symlink: a `revised -> /outside` root made copytree
        # copy the outside tree into the audited baseline, which a later restore
        # then made package content (F43). The root must be a real directory
        # inside this sandbox, whatever it points at.
        if rev.is_symlink() or not rev.is_dir():
            return f"{REVISED_DIR}/ is a symlink, missing or not a directory"
        try:
            rev.resolve().relative_to(sb.resolve())
        except (OSError, ValueError):
            return f"{REVISED_DIR}/ resolves outside the sandbox"
        shutil.copytree(rev, pre, symlinks=True)
    return ""


def _restore_revised_from_prerepair(sb: Path) -> str:
    """Put the audited pre-repair package back; return "" or a failure reason.

    A bounded repair that violated its own contract ("applies only the
    confirmed rows") is not the role's product (rule 1), so its bytes must not
    become the arm's candidate (rule 5). The pre-repair package was already
    audited and accepted, so restoring it is the safe outcome; the stage
    postcheck then decides the restored bytes exactly as it decides any other
    package. The run record (`rec["revision_repair"]`) still carries the
    failure; the rejected repair's own `revised/REPAIR_LEDGER.json` is replaced
    by the snapshot together with the rest of the rejected bytes.

    The swap never deletes the only copy: the current package is renamed aside
    first, the staged snapshot is renamed into place, and the old package is
    removed only after the new one exists (a failed rename puts it back).
    """
    pre = Path(sb) / "revised_prerepair"
    cur = Path(sb) / REVISED_DIR
    if pre.is_symlink() or not pre.is_dir():
        return "the pre-repair snapshot revised_prerepair/ is a symlink or not a directory"
    stage = Path(sb) / (REVISED_DIR + ".restore-tmp")
    parked = Path(sb) / (REVISED_DIR + ".restore-old")
    try:
        rmtree_force(stage)
        rmtree_force(parked)
        shutil.copytree(pre, stage, symlinks=True)
    except OSError as exc:
        rmtree_force(stage)
        return f"the snapshot could not be staged ({type(exc).__name__}: {exc})"
    try:
        if cur.exists() or cur.is_symlink():
            cur.rename(parked)
        stage.rename(cur)
    except OSError as exc:
        # Put the package we moved aside back: the arm must never be left with
        # no package because the swap failed.
        try:
            if parked.exists() and not cur.exists():
                parked.rename(cur)
        except OSError:
            pass
        try:
            rmtree_force(stage)
        except OSError:
            pass
        return f"the staged restore could not be put in place ({type(exc).__name__}: {exc})"
    try:
        rmtree_force(parked)
    except OSError:
        pass                              # the restored package is in place; cleanup only
    return ""


def _revised_repair_violations(pre: Path, cur: Path, rows: list, confirmed_ids: set,
                               with_reasons: bool = False):
    """Files changed by the bounded repair that no CONFIRMED plan row covers.

    `revised_prerepair` is snapshotted just before the repair session, so the
    run can prove the documented guarantee ("applies only the confirmed rows").
    Before this check, a repair could rewrite any file under revised/ (or reject
    every row) and the postcheck re-hashed and accepted the result.

    With `with_reasons=True` the result is `{package-relative path: why}` in
    sorted key order; the default is the plain sorted path list every caller
    and test compares. The reasons exist because a span violation happens
    INSIDE a file a confirmed row names: reporting that as "no CONFIRMED plan
    row covers it" sent the operator looking for a missing plan row that was
    there all along.
    """
    before = (hash_manifest(pre, on_error="<unreadable>") or {}).get("files") or {}
    after = (hash_manifest(cur, on_error="<unreadable>") or {}).get("files") or {}
    try:
        _token_doc = revision_token_for_dir(cur)
        _pkg_token = (str(_token_doc.get("token") or "")
                      if isinstance(_token_doc, dict) else "")
    except Exception:                                             # noqa: BLE001
        _pkg_token = ""
    ledger = _repair_ledger_entries(cur)
    plan_by_id = {row["id"]: row for row in rows}
    bad = {}
    # A token-only rename is package bookkeeping, not a manuscript edit. The
    # revision token is a CONTENT-DERIVED package id: applying it renames every
    # payload document. The audit pairs a post-repair path with its pre-repair
    # twin by the token-less identity (`main-0x8b75803a1b2c.docx` ==
    # `main-0x34f7a5d9c8e1.docx`), so a legitimate re-tokenize is not reported as an
    # unplanned delete+add of every document. Every BYTE change is still bound
    # to a confirmed row below. An identity that gained or lost a path while
    # carrying more than one path is ambiguous (a stale token copy survived)
    # and fails closed; two unchanged legacy copies are not a repair failure.
    before_by_identity, after_by_identity = {}, {}
    for rel in before:
        if _repair_bookkeeping_rel(rel):
            continue
        before_by_identity.setdefault(_repair_identity_rel(rel), []).append(rel)
    for rel in after:
        if _repair_bookkeeping_rel(rel):
            continue
        after_by_identity.setdefault(_repair_identity_rel(rel), []).append(rel)
    ambiguous = set()
    for key in set(before_by_identity) | set(after_by_identity):
        olds = set(before_by_identity.get(key) or [])
        news = set(after_by_identity.get(key) or [])
        # Only a package whose identity gained or lost a path can be a stale
        # token copy. Two unchanged legacy copies (`main-a`/`main-b`) are not
        # turned into a failure by this audit; the token cross-check reports
        # the multi-token package separately.
        if olds != news and (len(olds) > 1 or len(news) > 1):
            ambiguous.add(key)
    for rel in sorted(after):
        if _repair_bookkeeping_rel(rel):
            continue
        if _repair_identity_rel(rel) in ambiguous:
            bad.setdefault(rel, "more than one file in the package names the same "
                                "document after the revision token is removed; "
                                "keep exactly one copy")
    pre_for_post = {}
    for rel in after:
        key = _repair_identity_rel(rel)
        olds = before_by_identity.get(key) or []
        news = after_by_identity.get(key) or []
        if (len(olds) == 1 and len(news) == 1
                and _repair_token_move_ok(olds[0], rel, _pkg_token)):
            pre_for_post[rel] = olds[0]
    used_pre = set(pre_for_post.values())
    # The pre-repair side keyed by the POST-repair path, so a renamed plan file
    # is compared with its own preimage rather than looking newly created.
    before_view = {}
    for rel in after:
        pre_rel = pre_for_post.get(rel)
        before_view[rel] = before.get(pre_rel) if pre_rel else before.get(rel)
    for rel, digest in before.items():
        if rel not in used_pre and rel not in before_view:
            before_view[rel] = digest

    def _post_rel(plan_rel: str) -> str:
        """The post-repair path of a plan row's document, when unambiguous."""
        if plan_rel in after:
            return plan_rel
        candidates = after_by_identity.get(_repair_identity_rel(plan_rel)) or []
        if (len(candidates) == 1
                and _repair_token_move_ok(plan_rel, candidates[0], _pkg_token)):
            return candidates[0]
        return plan_rel

    allowed = set()
    for row in rows:
        if row["id"] in confirmed_ids:
            rel = strip_leading_dot_slash(str(row.get("file") or ""))
            if rel:
                allowed.add(_post_rel(rel))
    # A DERIVED RENDER OF A CONFIRMED SOURCE is bookkeeping, not an unplanned
    # edit: a repair that fixes a `.tex` caption legitimately rebuilds the
    # compiled PDF, but the plan row names the `.tex`, so the rebuilt PDF used
    # to fail this audit -- and the retry then skipped the rebuild, leaving a
    # stale PDF that contradicted its source (the 2026-12-01 RP-002 repair).
    # Only a PDF whose token-less stem family names a CONFIRMED editable row is
    # admitted; it may be rebuilt, never deleted.
    _derived_render_ok = set()
    _render_families, _confirmed_tex_families = set(), set()
    for row in rows:
        if row["id"] not in confirmed_ids:
            continue
        _src = _post_rel(strip_leading_dot_slash(str(row.get("file") or "")))
        if Path(_src).suffix.lower() not in (".tex", ".ltx", ".docx", ".doc"):
            continue
        _fam = _repair_stem_family(_src)
        if not _fam:
            continue
        _render_families.add(_fam)
        if Path(_src).suffix.lower() in (".tex", ".ltx"):
            _confirmed_tex_families.add(_fam)
    if _confirmed_tex_families:
        _render_families |= _repair_tex_include_families(
            cur, after, _confirmed_tex_families)
    for rel in after:
        if rel in allowed or _repair_bookkeeping_rel(rel):
            continue
        if Path(rel).suffix.lower() not in (".pdf",):
            continue
        if _repair_stem_family(rel) in _render_families:
            _derived_render_ok.add(rel)
    # The ledger quotes must describe THIS plan row: a plan for `n = 10 -> 20`
    # cannot be discharged by quoting an unrelated `7 -> 9` edit in the same
    # document (F-069/F-16). The binding applies to a CHANGED file too; it used
    # to sit after the equality skip, so it only ever ran for a no-op.
    #
    # A CONFIRMED repair whose file is byte-identical to the pre-repair copy
    # was accepted without being applied. Equality used to short-circuit every
    # postcondition check (F06): if the promised `after` is absent while the
    # `before` is still present, the file is a no-op, not a repair.
    _style_only = {rid for rid in confirmed_ids
                   if _repair_style_only_row(plan_by_id.get(rid) or {})}

    def _style_only_rows_for(post_rel: str) -> list:
        out = []
        for rid2 in sorted(_style_only):
            row2 = plan_by_id.get(rid2) or {}
            plan_rel2 = strip_leading_dot_slash(str(row2.get("file") or ""))
            if plan_rel2 and _post_rel(plan_rel2) == post_rel:
                out.append(row2)
        return out
    for rid in sorted(confirmed_ids):
        row = plan_by_id.get(rid) or {}
        plan_rel = strip_leading_dot_slash(str(row.get("file") or ""))
        if not plan_rel:
            continue
        rel = _post_rel(plan_rel)
        if _repair_bookkeeping_rel(rel):
            continue
        entry = ledger.get(rid) or {}
        _before_q = _repair_norm(entry.get("before") or row.get("wrong") or "")
        _after_q = _repair_norm(entry.get("after") or row.get("correct") or "")
        _plan_wrong = _repair_norm(row.get("wrong") or "")
        _plan_correct = _repair_norm(row.get("correct") or "")
        _quote_problem = _repair_plan_quote_problem(
            _before_q, _after_q, _plan_wrong, _plan_correct)
        if _quote_problem == "before":
            bad.setdefault(rel, "the confirmed row's `before` quote does not contain the "
                                "plan's `wrong` change")
            continue
        if _quote_problem == "after":
            bad.setdefault(rel, "the confirmed row's `after` quote does not contain the "
                                "plan's `correct` change")
            continue
        if rid in _style_only:
            _sp = _repair_style_only_problem(
                pre, cur, rel, pre_for_post.get(rel, rel),
                rows=_style_only_rows_for(rel))
            if _sp:
                bad.setdefault(rel, _sp)
            continue
        if (_plan_wrong and _plan_wrong == _plan_correct
                and before_view.get(rel) == after.get(rel)):
            # A formatting-only row has no text pair; require at least the byte
            # change the formatting edit must produce. Otherwise a repair can
            # mark an italic/bold row `confirmed` and never touch the file.
            bad.setdefault(rel, "the formatting-only row is a no-op: the file is "
                                "byte-identical to the pre-repair copy")
            continue
        if before_view.get(rel) != after.get(rel):
            continue
        _text = _repair_file_text(cur / rel)
        if _text is None:
            if not _before_q and _after_q and not (cur / rel).exists():
                # A pure insertion into a NEW file must have created it; the
                # old code skipped a missing file as "opaque" and accepted the
                # row as a no-op (F207).
                bad.setdefault(rel, "the confirmed insertion was not applied: the file "
                                    "was never created")
            continue
        _tn = _repair_norm(_text)
        if not _before_q and _after_q:
            # A pure INSERTION: the promised text must now be present, even
            # though the file-level digest is unchanged because the edit was
            # never applied (F-070).
            if _after_q not in _tn:
                bad.setdefault(rel, "the confirmed insertion is a no-op: its `after` "
                                    "text is absent from the unchanged file")
            continue
        if _before_q and not _after_q:
            # A pure DELETION: the quoted text must be gone.
            if _before_q in _tn:
                bad.setdefault(rel, "the confirmed deletion is a no-op: its `before` "
                                    "text is still present in the unchanged file")
            continue
        if not _before_q or not _after_q or _before_q == _after_q:
            continue
        if _before_q in _tn and _after_q not in _tn:
            bad.setdefault(rel, "the confirmed row is a no-op: its promised `after` "
                                "text is absent and its `before` text is still present")
    for rel in sorted(set(before_view) | set(after)):
        if before_view.get(rel) == after.get(rel):
            continue
        if _repair_bookkeeping_rel(rel):
            continue
        # A replacement row authorizes an EDIT of its file, not its removal.
        # `_repair_spans_cover` treats a missing postimage as opaque, and the
        # file-level check used to accept it because the path was in `allowed`;
        # a whole document could therefore disappear inside a described plan.
        if (rel in allowed and before_view.get(rel) is not None
                and after.get(rel) is None):
            bad.setdefault(rel, "the confirmed row's file was deleted; a replacement "
                                "row does not authorize removing the file")
            continue
        # EXACT document match after removing the revision token: a confirmed row
        # names a document, never a directory, and the token may be re-applied.
        # The old prefix match let one row ("figures") legitimize arbitrary
        # edits across the whole subtree.
        if rel in allowed:
            continue
        if rel in _derived_render_ok:
            # A derived render may be rebuilt, never removed.
            if before_view.get(rel) is not None and after.get(rel) is None:
                bad.setdefault(rel, "the derived render of a confirmed row was "
                                    "deleted; a rebuild is an edit, not a removal")
            continue
        src = pre_for_post.get(rel)
        if src and src != rel:
            bad.setdefault(rel, f"renamed from {src} without a confirmed plan row "
                                "naming the new path")
        elif before_view.get(rel) is None:
            bad.setdefault(rel, "a new file without a confirmed plan row naming it")
        elif after.get(rel) is None:
            bad.setdefault(rel, "removed without a confirmed plan row naming it")
        else:
            bad.setdefault(rel, "changed without a confirmed plan row naming it")
    # A confirmed row whose path is now a symlink is a write-through, not an
    # edit: hash_manifest skips symlinks, so the pre/post manifests cannot see
    # it. A plan row that was absent at audit time can be turned into a link
    # during the repair; the bytes then land outside revised/. Never a covered
    # change.
    for rel in sorted(allowed):
        if (cur / rel).is_symlink():
            bad.setdefault(rel, "the confirmed row's path is a symlink "
                                "(a write-through, not an edit)")
    # A NEW symlink is invisible to both manifests (`hash_manifest` skips
    # links), and the loop above only inspects the confirmed plan's paths. A
    # repair could therefore create `revised/evil.md -> /etc/hostname` and the
    # application audit still reported "only the planned files changed" (the
    # 2026-10-30 F53). Walk the revised tree itself: every link must have been
    # a link before the repair, to the same target. A link that replaced a
    # regular file is already an allowed-path check above; this adds the
    # unplanned link and the retargeted link.
    try:
        entries = sorted(cur.rglob("*"))
    except OSError:
        entries = []
    for p in entries:
        try:
            if not p.is_symlink():
                continue
            rel = p.relative_to(cur).as_posix()
        except (OSError, ValueError):
            continue
        pre_p = pre / rel
        if pre_p.is_symlink():
            try:
                if os.readlink(pre_p) == os.readlink(p):
                    continue
            except OSError:
                pass
        bad.setdefault(rel, "a new or retargeted symlink under revised/")
    # The file-level bound is not enough for a DESCRIBED plan row: the ledger's
    # quoted `before`/`after` text must cover the actual text change, or a
    # confirmed row still authorizes a whole-file rewrite (F14). Opaque/binary
    # files keep the documented file-level bound because there is no text diff.
    # Rows are grouped by FILE: two confirmed rows may legitimately change two
    # different paragraphs of one file (F17). Bookkeeping/scratch is excluded
    # for the same reason as above: its prose (a hand-off report entry, a
    # regenerated render) is not bound by a manuscript span quote.
    quotes_by_file = {}
    for rid in sorted(confirmed_ids):
        row = plan_by_id.get(rid) or {}
        if not all(key in row for key in _REPAIR_DESCRIBED_KEYS):
            continue
        plan_rel = strip_leading_dot_slash(str(row.get("file") or ""))
        rel = _post_rel(plan_rel)
        if not plan_rel or rel in bad or _repair_bookkeeping_rel(rel):
            continue
        if _repair_style_only_row(row):
            continue
        entry = ledger.get(rid) or {}
        quotes_by_file.setdefault(rel, []).append(
            (row,
             (_repair_text_norm(rel, entry.get("before", "")),
              _repair_text_norm(rel, entry.get("after", "")))))
    for rel, entries in sorted(quotes_by_file.items()):
        quotes = [entry for _row, entry in entries]
        pre_rel = pre_for_post.get(rel, rel)
        if _repair_spans_cover(pre, cur, rel, quotes, pre_rel=pre_rel):
            bad.setdefault(rel, "the applied text is outside the confirmed row's "
                                "quoted `before`/`after`")
            continue
        # A described plan row names a LOCALIZED wrong/correct value. Quotes that
        # are the whole pre- and post-file authorize any change in the file (the
        # diff is trivially "inside" them); bind a non-empty plan change to
        # something narrower than the entire document.
        pre_text = _repair_file_text(pre / pre_rel)
        cur_text = _repair_file_text(cur / rel)
        if pre_text is None or cur_text is None:
            continue
        pre_n = _repair_text_norm(rel, pre_text)
        cur_n = _repair_text_norm(rel, cur_text)
        if any(_repair_text_norm(rel, row.get("wrong") or "")
               and len(_repair_text_norm(rel, row.get("wrong") or "")) < len(pre_n)
               and entry[0] == pre_n and entry[1] == cur_n
               for row, entry in entries):
            bad.setdefault(rel, "the confirmed row's quotes cover the whole file, not "
                                "the plan's localized wrong/correct change")
    # The ledger quotes are AGENT-WRITTEN: covering the actual edit is not proof
    # that the edit changed the PLAN's wrong value into its correct value. A
    # plan `10 -> 20` was discharged by a `30 -> 40` edit plus an unrelated
    # `Target 20.` insertion, because the ledger quoted both whole sentences.
    # Bind the plan's own pair to the real pre/post diff too. Only literal
    # (anchored) plan values are span-checked: a descriptive `wrong`/`correct`
    # ("the duplicated sentence") has no occurrence to anchor, and the plan
    # schema allows prose there. Grouped per file, exactly like the ledger
    # quotes, so two confirmed rows in two paragraphs authorize each other.
    plan_pairs_by_file = {}
    pure_rows_by_file = {}
    for rid in sorted(confirmed_ids):
        row = plan_by_id.get(rid) or {}
        plan_rel = strip_leading_dot_slash(str(row.get("file") or ""))
        rel = _post_rel(plan_rel)
        if not plan_rel or rel in bad or _repair_bookkeeping_rel(rel):
            continue
        if not all(key in row for key in _REPAIR_DESCRIBED_KEYS):
            continue
        if _repair_style_only_row(row):
            continue
        pre_rel = pre_for_post.get(rel, rel)
        pre_text = _repair_file_text(pre / pre_rel)
        cur_text = _repair_file_text(cur / rel)
        if pre_text is None or cur_text is None:
            continue
        _w = _repair_text_norm(rel, row.get("wrong") or "")
        _c = _repair_text_norm(rel, row.get("correct") or "")
        # The bug this closes is a REPLACEMENT discharged by a different edit.
        # A pure insertion/deletion has no wrong->correct pair to bind, but it
        # must still cover exactly the bytes it authorizes (F07); that check
        # runs below on the same pre/post pair.
        if not (_w and _c):
            pure_rows_by_file.setdefault(rel, []).append(
                (str(row.get("wrong") or ""), str(row.get("correct") or ""),
                 str(row.get("location") or "")))
            continue
        pre_n = _repair_text_norm(rel, pre_text)
        cur_n = _repair_text_norm(rel, cur_text)
        if _w in pre_n and _c in cur_n:
            plan_pairs_by_file.setdefault(rel, []).append(
                (_w, _c, str(row.get("location") or "")))
    for rel, pairs in sorted(plan_pairs_by_file.items()):
        if _repair_plan_pairs_cover(pre, cur, rel, pairs,
                                    pre_rel=pre_for_post.get(rel, rel)):
            bad.setdefault(rel, "the applied text is outside the plan's described "
                                "`wrong`/`correct` change")
    for rel, rows in sorted(pure_rows_by_file.items()):
        if _repair_pure_rows_cover(pre, cur, rel, rows,
                                   pre_rel=pre_for_post.get(rel, rel)):
            bad.setdefault(rel, "a pure insertion/deletion changed text outside its "
                                "plan's quoted `wrong`/`correct` value")
    if with_reasons:
        return dict(sorted(bad.items()))
    return sorted(bad)


def record_revision_chain_skip(ctx, rec: dict, reason: str) -> None:
    """Record that the post-revise chain did not run, and why (never silent)."""
    if rec.get("kind") != "revise" or rec.get("revision_audit"):
        return
    rec.pop("revision_chain", None)
    rec["revision_audit"] = {"status": "skipped", "rows": 0, "reason": reason}
    ctx.save_state()
    print(f"  [revision-audit] {rec['id']}: skipped ({reason})")


def revision_chain_pending(rec: dict) -> bool:
    """True when a `done` revise still owes a post-revise chain step.

    The scheduler used to re-enter the chain only when `revision_audit` was
    absent, so a crash AFTER the audit record was stored left a non-empty plan
    unapplied forever: the next run saw a done revise and skipped the chain.
    This predicate resumes exactly the unfinished states:

      * no audit record yet (the chain never ran);
      * a failed audit (a retry may succeed);
      * a manual-mode skip (its own message says to re-run with an agent);
      * a non-empty plan whose bounded repair has not finished, or whose
        post-repair postcheck never ran (`revision_chain == "complete"` is the
        marker written after that postcheck).

    Legacy skips owe the mandatory audit. A completed, independently verified
    chain does not re-enter.
    """
    if rec.get("kind") != "revise" or rec.get("status") != "done":
        return False
    _audit_raw = rec.get("revision_audit")
    audit = _audit_raw if isinstance(_audit_raw, dict) else {}
    if not audit:
        return True
    status = str(audit.get("status") or "")
    if status == "skipped":
        return True
    if status == "failed":
        return True
    if status == "done":
        return (rec.get("revision_chain") != "complete"
                or not rec.get("write_quality"))
    return True


def pending_revision_chain_runs(ctx, r: int) -> list:
    """The `done` revise runs of round `r` that still owe their chain steps.

    `run --only judge` filters the plan to judge entries, so the scheduler never
    sees the post-revise chain; the judge wave must refuse to decide/certify the
    round while a planned chain run is missing or failed (F101).  The chain runs
    themselves are the evidence -- the arms' `revision_chain` bookkeeping is not
    written by every successful chain, so it cannot be the gate.  The explicit
    `--no-revision-audit` opt-out keeps its documented meaning.
    """
    if not revision_chain_enabled(ctx):
        return []
    runs = (getattr(ctx, "state", None) or {}).get("runs", {}) or {}
    _m, n = round_counts(ctx, r)
    out = []
    for j in range(1, max(0, int(n)) + 1):
        arm = rid_for_fresh(r, revise_vid(j))
        rec = runs.get(arm) or {}
        if rec.get("status") != "done":
            continue
        problems = []
        for rid in (rid_revision_audit(r, j), rid_revision_repair(r, j),
                    rid_repair_verify(r, j)):
            chain = runs.get(rid) or {}
            if chain.get("status") not in ("done", "skipped"):
                problems.append(rid)
        if problems:
            out.append(arm)
    return sorted(out)

# The attempt-identity fields `_execute_attempt_in` writes onto the run record.
# An auxiliary session runs through the same executor, so all of them are
# snapshotted and restored around it (F122).
_AUX_SESSION_IDENTITY_FIELDS = ("agent_command", "prompt_file", "prompt_sha256",
                                "agent_model", "max_turns", "turn_cap_hit",
                                "turn_cap_enforced", "last_attempt_started")


def _run_aux_session(sb: Path, rec: dict, cmd: list, timeout: int,
                     prompt_file: str, log_name: str) -> dict:
    """Run one audit/repair session WITHOUT changing the stage attempt's clock.

    `_execute_attempt_in` records `last_attempt_started`; the auxiliary sessions
    are part of the accepted revise attempt, so the attempt's start (and the
    history row `postcheck` later writes) must keep the revise session's own
    values, and the audit/repair durations live in their own records.

    The SAME rule covers the rest of the attempt's identity (F122):
    `_execute_attempt_in` also writes `agent_command`, `prompt_file`,
    `prompt_sha256`, `agent_model`, `max_turns` and the turn flags, so after a
    revision audit the done revise record claimed it had received
    `REVISION_AUDIT_PROMPT.md` with the audit's digest, command and model. The
    accepted attempt's identity is snapshotted before the auxiliary session and
    restored after it, so the run record still identifies the bytes that
    produced `revised/`.

    The PARENT's completion marker is restored after the aux session. The
    sandbox root has one `_pipeline_done.json` (`MARKER_FILE`) and the aux
    prompts tell their session to write it too, with its OWN stage
    (`revision_audit`) or, at times, with the run id instead of the stage. The
    revise postcheck re-run after the chain reads that file and validated the
    AUX stage against `revise`, so a successful audit/repair turned the
    already-done revise into a failure ("marker stage mismatch: expected
    'revise', got 'revision_audit'") -- whose retry burned the revise attempt
    and masked the audit's real result. Restoring the bytes the revise attempt
    earned keeps the completion signal the parent stage's own; the aux
    session's acceptance comes from its deliverable (`REPAIR_PLAN.json`, the
    disposed deletion table, the repair ledger), not from re-labelling the
    parent's marker.
    """
    # The fields `_execute_attempt_in` writes onto `rec`: the attempt's identity
    # (F122). Snapshot presence AND value so a field the stage never set is
    # removed again instead of inheriting the aux session's value.
    saved_identity = {k: rec[k] for k in _AUX_SESSION_IDENTITY_FIELDS if k in rec}
    marker = sb / MARKER_FILE
    saved_marker = None
    if marker.is_file() and not marker.is_symlink():
        try:
            # No-follow, bounded read: a planted symlink must not republish an
            # outside file as this sandbox's completion marker.
            saved_marker = read_regular_file(marker, MAX_PAYLOAD_BYTES)
        except OSError:
            saved_marker = None
    result = None
    try:
        result = _execute_attempt_in(sb, rec, _write_fresh_command(cmd), timeout,
                                     prompt_file, log_name, False)
        return result
    finally:
        for _field in _AUX_SESSION_IDENTITY_FIELDS:
            if _field in saved_identity:
                rec[_field] = saved_identity[_field]
            else:
                rec.pop(_field, None)
        restore_error = ""
        try:
            if saved_marker is not None:
                write_bytes_atomic(marker, saved_marker)
            elif marker.exists() or marker.is_symlink():
                # No parent marker existed to keep: the aux session's marker is
                # not this stage's completion signal, so it must not linger as
                # one for a later postcheck.
                if marker.is_dir() and not marker.is_symlink():
                    shutil.rmtree(marker)
                else:
                    marker.unlink(missing_ok=True)
        except OSError as exc:
            # A session can leave a DIRECTORY at the marker path (or otherwise
            # make os.replace fail). The old bare `pass` returned success with
            # the parent marker gone. Remove the obstacle, retry once, and if it
            # still cannot be restored, fail the auxiliary result instead of
            # silently losing the accepted stage's completion signal.
            try:
                if marker.is_dir() and not marker.is_symlink():
                    shutil.rmtree(marker)
                elif marker.exists() or marker.is_symlink():
                    marker.unlink()
                if saved_marker is not None:
                    write_bytes_atomic(marker, saved_marker)
            except OSError:
                restore_error = (f"could not restore the parent completion marker after the "
                                 f"auxiliary session: {exc}")
        if restore_error and isinstance(result, dict):
            result["rc"] = result.get("rc") or 1
            prior = str(result.get("error") or "")
            result["error"] = (prior + "; " if prior else "") + restore_error


REVISION_AUDIT_GUARDED_DIRS = ("base", GUIDED_REVIEW_DIR, "audit", *RAW_DATA_DIRNAMES,
                              "code", "concerns", "feedback", REVISED_DIR)


def revision_audit_readonly_snapshot(sb: Path) -> dict:
    """Digest every area the revision audit is documented to leave untouched.

    An unreadable file is a sentinel digest, not a PermissionError out of the
    postcheck/publication path: the before/after comparison then still detects
    a file that became unreadable during the session (F16).
    """
    return {name: (manifest_digest(hash_manifest(sb / name, follow_dir_links=True,
                                                 on_error="<unreadable>"))
                   if (sb / name).exists() else None)
            for name in REVISION_AUDIT_GUARDED_DIRS}


def revision_audit_result(rec: dict, sb: Path, res: dict, readonly_before: dict,
                          deleted_rows: list) -> dict:
    """Validate one revision-audit session's plan; the shared audit disposition.

    Used by the linear `revision_audit` run's postcheck, so the plan/literal/deletion/read-only checks.
    """
    rows = _revision_plan_rows(sb)
    # THE AUDITOR'S DISPOSITION (2026-12-13): every proposed row is adjudicated
    # against the bytes it names and the verdict is recorded beside the plan.
    # The reviewing session proposes; this pass confirms or drops, with a
    # reason a human can re-run.
    _plan_audit = audit_revision_plan_rows(sb, rows or [])
    try:
        _stage_dir = revision_audit_dir(sb)
        _stage_dir.mkdir(parents=True, exist_ok=True)
        write_json_atomic(_stage_dir / "audit.json", _plan_audit)
    except OSError:
        pass
    _plan_literal = repair_plan_literal_problems(sb, rows or [])
    _plan_nesting = repair_plan_nesting_problems(sb, rows or [])
    _plan_ids = [str(r.get("id") or "") for r in (rows or []) if isinstance(r, dict)]
    deletion_problems = deletion_audit_problems(
        sb, expected_rows=len(deleted_rows),
        expected_paragraphs=[r.get("paragraph") for r in deleted_rows],
        plan_ids=_plan_ids, expected_occurrences=deleted_rows)
    audit_rec = {"status": "failed", "rows": 0,
                 "duration": round(res.get("dur") or 0.0, 1),
                 "deleted_paragraphs": len(deleted_rows),
                 "error": str(res.get("error") or "")}
    if res.get("error") or res.get("rc") not in (0,):
        audit_rec["error"] = audit_rec["error"] or f"audit session exited rc={res.get('rc')}"
    elif rows is None:
        audit_rec["error"] = ("no valid revision_audit/REPAIR_PLAN.json (every row needs a "
                              "unique id and a package-relative file)")
    elif _plan_literal:
        audit_rec["error"] = ("the repair plan quotes text the file does not carry: "
                              + _plan_literal[0][:400])
    elif _plan_audit.get("dropped"):
        _drops = [d for d in _plan_audit["rows"] if d["verdict"] == "dropped"]
        audit_rec["error"] = (
            f"the auditor dropped {len(_drops)} of {len(_plan_audit['rows'])} plan row(s) "
            "(see revision_audit/audit.json): "
            + " | ".join(f"{d.get('id') or '?'}: {d.get('reason')}" for d in _drops[:4]))
        audit_rec["audit"] = _plan_audit
    elif _plan_nesting:
        audit_rec["error"] = ("the repair plan's correction would nest parentheses: "
                              + _plan_nesting[0][:400])
    elif deletion_problems:
        # Surface every problem (bounded): the old first-row-only message made
        # each retry discover a new bad row, so a sheet with several defects
        # could never clear within the retry budget.
        _shown = [str(x)[:300] for x in deletion_problems[:8]]
        _more = ("" if len(deletion_problems) <= len(_shown)
                 else f" (+{len(deletion_problems) - len(_shown)} more)")
        audit_rec["error"] = ("the deletion audit is incomplete: "
                              + " || ".join(_shown) + _more)
        audit_rec["deletion_problem_count"] = len(deletion_problems)
    else:
        audit_rec["status"] = "done"
        audit_rec["rows"] = len(rows)
        audit_rec["audit"] = _plan_audit
    readonly_after = revision_audit_readonly_snapshot(sb) if audit_rec["status"] == "done" else {}
    changed = ([name for name in REVISION_AUDIT_GUARDED_DIRS
                if readonly_after.get(name) != readonly_before.get(name)]
               if audit_rec["status"] == "done" else [])
    if changed:
        audit_rec["status"] = "failed"
        audit_rec["error"] = ("the revision audit modified read-only area(s) "
                              + ", ".join(changed)
                              + "/ although it may write only revision_audit/REPAIR_PLAN.json")
    return audit_rec


def revision_repair_result(rec: dict, sb: Path, rows: list, res: dict) -> dict:
    """Validate one bounded repair session against its audited plan.

    Used by the linear `revision_repair` run's postcheck: the ledger, the
    confirmed-row scope and the pre-repair baseline are checked on the repaired
    candidate's own bytes.
    """
    repair_rec = {"status": "failed", "rows": len(rows),
                  "duration": round(res.get("dur") or 0.0, 1),
                  "error": str(res.get("error") or "")}
    if res.get("error") or res.get("rc") not in (0,):
        repair_rec["error"] = repair_rec["error"] or f"repair session exited rc={res.get('rc')}"
        return repair_rec
    repair_rec["status"] = "done"
    _pkg_dir = output_dir_of(rec)
    problem, counts, confirmed_ids = _revision_repair_ledger(
        sb, rows, with_ids=True, package_dir=_pkg_dir)
    if problem:
        repair_rec["status"] = "failed"
        repair_rec["error"] = problem
        return repair_rec
    # The documented guarantee is "applies only the confirmed rows".
    pre = sb / "revised_prerepair"
    if not pre.is_dir():
        repair_rec["status"] = "failed"
        repair_rec["error"] = ("the pre-repair snapshot revised_prerepair/ is missing; "
                               "the repair cannot be proven to touch only its plan")
        return repair_rec
    _expected_pre = rec.get("revision_prerepair_digest")
    _actual_pre = manifest_digest(
        hash_manifest(pre, on_error="<unreadable>", follow_dir_links=True))
    if not _expected_pre or not _actual_pre or _expected_pre != _actual_pre:
        # FAIL CLOSED: a missing recorded digest (a legacy or hand-edited
        # record) is not evidence that the baseline is the audited one. The
        # documented guarantee is "only the confirmed rows were applied", and a
        # record without the baseline digest cannot prove it.
        repair_rec["status"] = "failed"
        repair_rec["error"] = (
            ("the pre-repair baseline digest was not recorded, so the applied-change "
             "audit cannot be trusted; the rejected edits cannot be rolled back and "
             "must not be published")
            if not _expected_pre else
            ("the pre-repair baseline revised_prerepair/ was modified during "
             "the repair; the applied-change audit is untrustworthy, so the "
             "rejected edits cannot be rolled back and must not be published"))
        # Restoring from a tampered baseline would ship the tamper.
        repair_rec["rollback_unsafe"] = True
        return repair_rec
    unplanned = _revised_repair_violations(pre, sb / _pkg_dir, rows,
                                           confirmed_ids, with_reasons=True)
    if unplanned:
        repair_rec["status"] = "failed"
        _items = list(unplanned.items())
        _shown = _items[:12]
        _more = len(_items) - len(_shown)
        repair_rec["error"] = (
            "the bounded repair changed file(s) outside what its CONFIRMED "
            "plan rows cover: "
            + "; ".join(f"{_rel} ({_why})" if _why else _rel
                        for _rel, _why in _shown)
            + (f"; and {_more} more path(s)" if _more > 0 else ""))
        # The baseline digest above proved the snapshot is the audited package;
        # the documented rollback must actually run, or the rejected edits
        # become the arm's candidate (F39).
        _rollback = _restore_revised_from_prerepair(sb)
        if _rollback:
            repair_rec["rollback_error"] = _rollback
            repair_rec["rollback_unsafe"] = True
        else:
            repair_rec["rolled_back"] = True
    elif repair_rec["status"] == "done":
        repair_rec["ledger"] = counts
    return repair_rec


def run_round_runs(ctx: Ctx, r: int, *, cmd, timeout: int, jobs: int, retries: int,
                   manual: bool, nowait: bool, poll: int, label: str,
                   retry_backoff: int = 0, retry_backoff_max: int = 0,
                   only=None) -> tuple:
    """Drive every run of one round AS SOON AS ITS INPUTS EXIST.

    Two consequences that matter for wall-clock time:

      * the M rewrites and the round's review both depend only on the base, so
        they start TOGETHER (they used to be two sequential stages), and
      * a revise session starts the moment the review marker exists, without
        waiting for the rewrites to finish; the integrations start the moment
        the WHOLE pool is done, and the judge wave follows the field.

    A run's sandbox is materialized only when its dependencies are satisfied,
    and each run keeps the per-invocation retry budget and the exponential
    backoff of `run_phase` (so a lost session still cannot shrink the panel).
    Returns (all_done, paused_for_manual) exactly like `run_phase`.

    A run whose retries are exhausted is handled by `use_best_failed_trial`
    when --tolerate-fail is on: its best failed trial becomes the run's result
    and the scheduler continues (PROVISIONAL, never certified). With the policy
    off, or no usable trial, a still-failed run leaves the round incomplete.
    """
    plan = round_run_plan(ctx, r)
    # Rule 13 says the stages relate by a RECORDED DAG. `round_run_plan` built
    # the edges in memory and only `upstream_run_id` survived, so a completed
    # root could not answer what depended on what and a replay had to
    # reconstruct the plan from code (F49). Persist the plan's edges on the
    # round record; `decision.json` also carries this map.
    state_container(ctx.state, "round_run_plans", dict)
    ctx.state.setdefault("round_run_plans", {})[str(int(r))] = [
        {"id": str(e.get("id")), "kind": str(e.get("kind") or ""),
         "stage": str(e.get("stage") or ""),
         "deps": [str(d) for d in (e.get("deps") or [])],
         "deps_settled": [str(d) for d in (e.get("deps_settled") or [])]}
        for e in plan]
    ctx.save_state()
    # FAIL FAST on a plan this build cannot finish. A run kind with no
    # postcheck handler or no sandbox rebuilder only shows itself when a run
    # fails -- and then it blocks the round (the 2026-09-23 audit stage: no
    # rebuilder, so the first retry of a 20-minute session gave up after one of
    # three attempts and took `a2` and i1-i4 with it). Nothing is launched yet,
    # so this is the cheapest possible place to refuse.
    support = run_kind_support_problems(ctx)
    if support:
        die(f"this pipeline build cannot drive the round {r} plan: " + "; ".join(support)
            + ". Every kind the plan can produce needs a postcheck handler AND a sandbox "
              "rebuilder (POSTCHECK_HANDLERS / REBUILD_HANDLERS); nothing was launched, so no "
              "state was changed.")
    if only:
        full = list(plan)
        keep = [only.entry_selected(r, e) for e in full]
        plan = [e for e, k in zip(full, keep) if k]
        skipped = sorted({plan_stage_of(e) for e, k in zip(full, keep) if not k})
        print(f"  [{label}] --only {only.label()}: {len(plan)} run(s) selected"
              + (f"; not starting {', '.join(skipped)} run(s) in this invocation -- the round "
                 f"stays incomplete until they run" if skipped else ""))
    if not plan:
        return True, False
    # The entries this invocation actually selected. `deps_settled` may name a
    # chain step that this `--only` selection excluded; such a step has no run
    # record and will not get one in this invocation, so it cannot be what the
    # selected integration waits for (N02/R04).
    plan_ids = {str(e.get("id")) for e in plan}

    def deps_ok(e) -> bool:
        if not all((ctx.run(d) or {}).get("status") == "done" for d in e["deps"]):
            # An OPTIONAL step whose upstream chain step was SKIPPED never runs;
            # prepare() settles it as skipped instead of blocked. A FAILED
            # upstream is different: it is retryable, so prepare() leaves the
            # dependent blocked and the post-repair path open (see below).
            return bool(e.get("optional")) and all(
                (ctx.run(d) or {}).get("status") in ("done", "skipped", "failed")
                for d in e["deps"])
        # `deps_settled` waits for a chain step to reach a terminal state
        # (done/skipped/failed) without requiring it to succeed: the integrator
        # runs on the pool even when the repaired candidate was never produced.
        # A step outside this invocation's selection is settled by construction.
        def settled(d) -> bool:
            # A step outside this invocation's selection is settled BY
            # CONSTRUCTION: a pending record from an earlier invocation must not
            # block a later `--only integrate` forever.
            if str(d) not in plan_ids:
                return True
            rec = ctx.run(d)
            if rec is None:
                return False
            return rec.get("status") in ("done", "skipped", "failed")
        return all(settled(d) for d in e.get("deps_settled") or [])

    def is_done(rid) -> bool:
        return (ctx.run(rid) or {}).get("status") == "done"

    def finished(rid) -> bool:
        return (ctx.run(rid) or {}).get("status") in ("done", "skipped")

    dirty_seen = set()

    def prepare(e) -> str:
        """Materialize one planned run if it is ready. Returns a state word.

        'done'    -> already finished
        'ready'   -> sandbox exists and no agent has touched it yet
        'dirty'   -> partial agent output without a completion marker
        'blocked' -> dependencies are not done yet
        """
        rid = e["id"]
        if finished(rid):
            return "done"
        if not deps_ok(e):
            return "blocked"
        if e.get("skip_if") and e["skip_if"]():
            rec = ctx.run(rid) or ctx.register(rid, e["kind"], r, f"runs/{rid}",
                                               produces=e.get("vid"))
            rec["status"] = "skipped"
            rec["optional"] = True
            rec["last_error"] = str(e.get("skip_reason") or "the step is not needed")
            ctx.save_state()
            print(f"  [skip] {rid}: {rec['last_error']}")
            return "skipped"
        if e.get("optional") and not all(
                (ctx.run(d) or {}).get("status") == "done" for d in e["deps"]):
            if any((ctx.run(d) or {}).get("status") == "failed" for d in e["deps"]):
                # A failed upstream is retryable, not a final "no product".
                # Keep the optional step OPEN: the mandatory upstream failure
                # already leaves the round incomplete, and a later retry that
                # succeeds must still be able to produce and verify the
                # candidate. Settling this step as skipped here permanently
                # hides the post-repair candidate (2026-11-30: a repair that
                # failed on attempt 3 and succeeded on the next invocation's
                # attempt 4 left its a{k}r out of the judge field).
                return "blocked"
            # An upstream chain step was SKIPPED: no product can appear, so
            # this step is skipped too and the round proceeds on the
            # un-repaired arm.
            rec = ctx.run(rid) or ctx.register(rid, e["kind"], r, f"runs/{rid}",
                                               produces=e.get("vid"))
            rec["status"] = "skipped"
            rec["optional"] = True
            rec["last_error"] = ("an upstream revision-chain step did not finish; "
                                 "the repaired candidate was not produced")
            ctx.save_state()
            print(f"  [skip] {rid}: skipped (an upstream chain step did not finish)")
            return "skipped"
        rec = ctx.run(rid)
        if rid in dirty_seen:
            # A dirty run is never re-prepared: the materializer runs a full
            # corpus scan (seed_evidence_pack) and re-copies inputs, and the
            # automated loop calls prepare() on every 0.5 s tick. The state can
            # change only when the agent writes its completion signal or an
            # operator resets the sandbox with `retry` (F19).
            if rec is not None and completion_signal_exists(ctx, rec):
                return "signal"
            return "dirty"
        try:
            print(f"  [prepare] {rid}: building the stage sandbox and evidence pack "
                  f"...", flush=True)
            with _stage_cpu_budget(f"{rid} preparation"):
                if rec and rec.get("verification_superseded"):
                    # Keep the old verdict until a replacement repair is ready.
                    move_failed_sandbox(ctx, rec)
                    reset_run_record(rec)
                    rec.pop("repair_verify", None)
                    rec.pop("verification_superseded", None)
                    ctx.save_state()
                if (rec and rec.get("status") == "failed"
                        and rec.get("independently_rejected_attempt") == attempt_number(rec)
                        and (ctx.sandbox_of(rec) / REPAIR_POST_DIR).is_dir()):
                    # A restart during retry must not postcheck rejected bytes again.
                    rebuild_sandbox(ctx, rec)
                    rec["status"] = "pending"
                else:
                    e["materialize"](ctx)
        except DepsNotMet as exc:
            print(f"  [info] {rid}: {exc}")
            return "blocked"
        except Exception as exc:                            # noqa: BLE001
            # A non-dependency materialization error (a missing pin, a corrupt
            # upstream tree) is a root-integrity failure. Raise it to the
            # scheduler so it shuts down without waiting for in-flight sibling
            # agents and persists the siblings that already finished (F03).
            raise _FatalMaterializeError(
                f"cannot materialize {rid}: {exc}. No agent was launched for it; repair the "
                f"upstream output the message names and re-run.") from exc
        rec = ctx.run(rid)
        if rec is None:
            return "blocked"
        if rec.get("status") == "done":
            return "done"
        if completion_signal_exists(ctx, rec):
            return "signal"
        if leftovers_present(ctx, rec):
            dirty_seen.add(rid)
            return "dirty"
        return "ready"

    # ---- manual mode: dependency order, operator-paced ---------------------
    if manual:
        for e in plan:
            try:
                state = prepare(e)
            except _FatalMaterializeError as exc:
                die(exc.message, code=exc.code)
            if state == "done":
                # The linear chain runs as its own planned entries in manual
                # mode too; recording `revision_audit: skipped` on the revise was
                # false and could block the later audit's own record.
                continue
            if state == "blocked":
                continue
            if state == "signal":
                signal_rec = ctx.run(e["id"])
                bump_attempt(signal_rec)
                bump_stage_attempt(signal_rec)
                postcheck(ctx, signal_rec, source="recheck (marker already on disk)")
                ctx.save_state()
                continue
            if state == "dirty":
                print(f"  [manual] {e['id']}: this sandbox already contains work without a "
                      f"completion marker; inspect it, or reset it with `retry --run {e['id']}`")
                continue
            sb = ctx.sandbox_of(ctx.run(e["id"]))
            if nowait:
                print(f"[manual] {e['id']} (round {r}, {e['stage']}): paste "
                      f"{sb / 'PROMPT.md'} (cwd = {sb.resolve()}); then re-run "
                      f"`run --manual`")
                continue
            print(f"[manual] {e['id']} (round {r}, {e['stage']}): waiting for the completion "
                  f"signal; paste {sb / 'PROMPT.md'} with cwd = {sb.resolve()}")
            manual_run_one(ctx, ctx.run(e["id"]), poll, timeout)
            ctx.save_state()
            rec = ctx.run(e["id"])
        if nowait and any(not is_done(e["id"]) for e in plan):
            return False, True
        remaining = [e["id"] for e in plan if not finished(e["id"])]
        if remaining:
            print(f"  [{label}] manual round incomplete: {', '.join(remaining[:6])}")
            return False, False
        return True, False

    # ---- automated mode: rolling dependency-driven scheduler ---------------
    content_retries, harness_retries = retry_limits(retries)
    max_attempts = max(1, content_retries + 1)
    harness_attempts = max(1, harness_retries + 1)
    attempts_left = {e["id"]: max_attempts for e in plan}
    harness_left = {e["id"]: harness_attempts for e in plan}
    failures = {e["id"]: 0 for e in plan}
    harness_failures = {e["id"]: 0 for e in plan}
    # Kind of the LAST failure of this invocation. `rebuild_sandbox` may clear
    # the run's last_error before the next launch, so the launch label cannot
    # re-derive the kind from the record (R05).
    last_retry_kind = {e["id"]: "" for e in plan}
    not_before = {e["id"]: 0.0 for e in plan}
    running = {}                      # future -> run id
    repair_flight = {}                # future -> the repair session it belongs to
    resume_flight = {}                # future -> the CONTINUATION it belongs to
    blocked_dirty, failed_hard = [], []
    checked_repair_verdicts = set()

    def register_failure(rid: str, rec: dict) -> None:
        """Spend one attempt, then either re-queue the run or fail it for good.

        Used for BOTH failure kinds so the signal path cannot spin: a run whose
        completion marker exists but whose postcheck fails (a wrong-typed
        marker, a missing deliverable) is a failed attempt exactly like a
        non-zero exit, and it must be rebuilt and retried rather than
        re-postchecked forever in a tight loop.
        """
        if rec.get("blocked_author_work"):
            # The independent audit completed and left only author work. A
            # fresh writer session cannot discharge that; keep the full list in
            # the run record and fail the stage without spending retries.
            failed_hard.append(rid)
            ctx.save_state()
            print(f"  [FAIL] {rid}: blocked author work -- not retrying (the audit "
                  f"completed; resolve the recorded author items, then `retry --run {rid}`)")
            return
        _terminal = agent_error_terminal_kind(
            rec.get("last_error"), str(rec.get("last_failure_kind") or ""))
        if _terminal and not rec.get("postcheck"):
            # A deterministic credential/auth refusal or permanent billing/quota
            # refusal: no retry now can change it, so do NOT decrement the
            # budget. A resettable usage window is paused in the attempt runner,
            # not here.
            _what = ("permanent quota/billing" if _terminal == "quota"
                     else "credential/auth")
            rec["last_error"] = (f"non-retryable {_what} error -- no retry can "
                                 f"change it, so the retry budget was not spent: "
                                 + clip_error_line(rec.get("last_error") or ""))
            rec["last_failure_kind"] = _terminal
            failed_hard.append(rid)
            ctx.save_state()
            if _terminal == "quota":
                print(f"  [FAIL] {rid}: permanent quota/billing failure -- not "
                      f"retrying (fix billing/account or switch provider; the retry "
                      f"budget was not spent)")
            else:
                print(f"  [FAIL] {rid}: credential/auth failure -- not retrying (the retry "
                      f"budget was not spent; fix the agent's credentials, then "
                      f"`retry --run {rid}`)")
            return
        is_harness = (not rec.get("postcheck")
                      and agent_error_is_harness(rec.get("last_error")))
        last_retry_kind[rid] = "harness" if is_harness else "content"
        if is_harness:
            harness_failures[rid] += 1
            harness_left[rid] -= 1
            spent = harness_attempts - harness_left[rid]
            left = harness_left[rid]
            limit = harness_attempts
        else:
            failures[rid] += 1
            attempts_left[rid] -= 1
            spent = max_attempts - attempts_left[rid]
            left = attempts_left[rid]
            limit = max_attempts
        if left <= 0 and rid in {e["id"] for e in plan if e.get("optional")}:
            # An optional chain step is not a candidate: exhausting its budget
            # records the failure and settles the step as skipped, so the round
            # can still decide on the un-repaired arm.
            rec["status"] = "skipped"
            rec["optional"] = True
            ctx.save_state()
            recover_stage_incident(
                "RETRY_EXHAUSTED", rid, rec.get("last_error") or "optional chain step failed",
                action="settle the optional step and continue on eligible candidates",
                effect="the original revision remains eligible and its repaired candidate is unavailable",
                attempt=spent, max_attempts=limit, outcome="exhausted",
            )
            print(f"  [skip] {rid}: optional revision-chain step failed; the repaired "
                  f"candidate was not produced (the revised arm remains a candidate)")
            return
        if left <= 0:
            # All retries are spent. With --tolerate-fail the best failed
            # trial (most required output files, then fewest FAIL messages)
            # becomes this stage's result and the pipeline continues on it;
            # without a usable trial, or with the policy off, the run is a
            # hard FAIL exactly as before.
            if use_best_failed_trial(ctx, rec):
                return
            failed_hard.append(rid)
            return
        delay = backoff_delay(retry_backoff, failures[rid] + harness_failures[rid],
                              retry_backoff_max)
        recover_stage_incident(
            "RETRY_ATTEMPT", rid,
            f"[{rec['kind']}] {rid}: {rec.get('last_error') or 'stage attempt failed'}",
            action="archive the failed attempt and retry after the recorded backoff",
            effect="the stage remains pending until a fresh attempt passes",
            attempt=spent, max_attempts=limit, outcome="retried",
        )
        print(f"  [retry] {rid}: attempt failed; "
              + (f"waiting {delay:.0f}s before the next one" if delay else
                 "retrying immediately"))
        if delay:
            not_before[rid] = time.time() + delay
        kept = failed_sandbox_dir(ctx, rec)
        # Read the sandbox's attempt(s) BEFORE the rebuild renames it away, and
        # name the RETRY ordinal from THIS invocation's budget (not the run's
        # lifetime sessions): the kept sandbox may hold a full attempt plus the
        # continuation/re-verify that ran in it, and none of those is a retry.
        inside = sandbox_attempts(rec) or [attempt_number(rec)]
        try:
            rebuild_sandbox(ctx, rec)
            rec["status"] = "pending"
            if kept.is_dir():
                print(f"  [retry] {rid}: attempt {spent}/{limit} kept in "
                      f"{kept.relative_to(ctx.root)} (record session(s) "
                      f"{', '.join(str(a) for a in inside)}; its transcript is under "
                      f"{Path(LOGS_DIRNAME)}/)")
        except DepsNotMet as exc:
            print(f"  [info] {rid}: {exc}")
        except Exception as exc:                            # noqa: BLE001
            print(f"  [warn] {rid}: sandbox rebuild failed ({exc}); leaving it failed")
            recover_stage_incident("ARTIFACT_INCOMPLETE", f"{rid} sandbox rebuild", exc,
                                   action="preserve the failed stage and require a usable sandbox before relaunch",
                                   effect="no validated replacement sandbox was produced")
            # The reason must survive the invocation: the console line is the
            # only other place it appears, and this is an OPERATOR-level blocker
            # (nothing about the next attempt can fix it) while the run record
            # still said only what the postcheck had found.
            rec["last_error"] = (str(rec.get("last_error") or "")
                                 + f" | sandbox rebuild failed: {exc}")[:600].lstrip(" |")
            ctx.log("rebuild-failed", rid, str(exc)[:300])
            if use_best_failed_trial(ctx, rec):
                return
            failed_hard.append(rid)

    def retry_rejected_repair(verify: dict) -> bool:
        if verify.get("kind") != "repair_verify" or verify.get("status") != "done":
            return False
        verdict_attempt = (verify["id"], attempt_number(verify))
        if verdict_attempt in checked_repair_verdicts:
            return False
        checked_repair_verdicts.add(verdict_attempt)
        repair_id = verify.get("upstream_run_id")
        repair = ctx.run(repair_id) if repair_id in plan_ids else None
        if (repair is None or repair.get("status") != "done"
                or repair.get("kind") != "revision_repair"):
            return False
        errors = _repair_verify_retry_errors(ctx, verify, repair)
        if not errors:
            return False
        # A resumed round can already have consumers of a previously settled
        # field. Do not replace a donor under those sessions.
        if any(run.get("attempts") or run["id"] in running.values()
               for kind in ("integrate", "judge") for run in ctx.runs(kind=kind, round_no=r)):
            return False
        verify.update(status="pending", verification_superseded=True)
        dirty_seen.discard(verify["id"])
        if verify["id"] in blocked_dirty:
            blocked_dirty.remove(verify["id"])
        # This is a rejection of the same repair attempt, not a failure of
        # the verifier or a new attempt. Preserve the verdict and retry the
        # repair from the original audit plan on its ordinary content budget.
        repair.update(status="failed", last_error=errors[0][:600],
                      independently_rejected_attempt=attempt_number(repair),
                      postcheck={"ok": False, "errors": errors, "warnings": [],
                                 "checked_at": utcnow()})
        if isinstance(repair.get("revision_repair"), dict):
            repair["revision_repair"].update(status="failed", error=errors[0])
        record_attempt(ctx, repair, False, errors, source="repair verification rejected")
        ctx.save_state()
        print_failure(repair_id, errors, note=f"independent verification by {verify['id']}", ctx=ctx)
        register_failure(repair_id, repair)
        return repair.get("status") == "pending"

    ex = ThreadPoolExecutor(max_workers=max(1, int(jobs)))
    _fatal_prepare = None
    try:
        while True:
            now = time.time()
            queued_repair = False
            # 1. materialize whatever became ready, then submit up to `jobs`
            for e in plan:
                rid = e["id"]
                if rid in running.values() or rid in failed_hard:
                    continue
                if is_done(rid):
                    # An interrupted invocation may have saved a verifier's
                    # verdict before applying it to the repair attempt.
                    queued_repair |= retry_rejected_repair(ctx.run(rid))
                    continue
                if now < not_before[rid]:
                    continue
                # Capacity is checked BEFORE prepare(): prepare() runs the
                # run's materializer and seed_evidence_pack (a full corpus scan
                # and the identifier lookups), and the old after-prepare check
                # re-ran that work on every 0.5 s tick while the single job
                # slot was held (the 2026-10-30 F02 static loop-order finding:
                # one wasted materialization per tick for as long as the queue
                # stayed full). A full queue means no launch is possible this
                # tick, so nothing may be prepared.
                if len(running) >= max(1, int(jobs)):
                    break
                state = prepare(e)
                if state in ("done", "skipped"):
                    continue
                if state == "signal":
                    rec = ctx.run(rid)
                    bump_attempt(rec)
                    bump_stage_attempt(rec)
                    postcheck(ctx, rec, source="recheck (marker already on disk)")
                    ctx.save_state()
                    if rec["status"] == "done":
                        queued_repair |= retry_rejected_repair(rec)
                    else:
                        if rec.get("blocked_author_work"):
                            register_failure(rid, rec)
                            continue
                        problems = repairable_artifact_failure(ctx, rec)
                        if problems and len(running) < max(1, int(jobs)) \
                                and start_repair_session(ctx, ex, running, repair_flight, rec,
                                                         problems, cmd, timeout):
                            continue
                        print_failure(rid, (rec.get("postcheck") or {}).get("errors", []),
                                      note="the completion signal was already on disk", ctx=ctx)
                        register_failure(rid, rec)
                    continue
                if state == "dirty":
                    _dirty_rec = ctx.run(rid)
                    _bad = (structured_output_problems(ctx, _dirty_rec)
                            if _dirty_rec is not None and not manual else [])
                    if _bad and attempts_left.get(rid, 0) > 0:
                        # A truncated/malformed JSON deliverable is a FAILED
                        # attempt, not a live agent: run_phase retries it, and
                        # the round scheduler must too (F073).
                        print(f"  [retry] {rid}: MALFORMED structured output; treating it as "
                              f"a failed attempt: rebuilding the sandbox and running the "
                              f"agent again")
                        ctx.log("malformed-output", rid, "; ".join(_bad)[:300])
                        _dirty_rec["last_error"] = ("malformed structured output: "
                                                    + "; ".join(_bad)[:400])
                        _dirty_rec["postcheck"] = {"ok": False, "errors": _bad,
                                                   "warnings": [], "checked_at": utcnow()}
                        register_failure(rid, _dirty_rec)
                        continue
                    if rid not in blocked_dirty:
                        blocked_dirty.append(rid)
                        print(f"  [warn] {rid}: pending run already contains work but has no "
                              f"completion marker; not launching a second agent into it. If an "
                              f"agent is still running, leave it and re-run later; if it died, "
                              f"reset with `retry --run {rid}`.")
                        ctx.run(rid)["last_error"] = ("dirty sandbox without completion marker; "
                                                      "waiting for the agent or `retry --run`")
                        ctx.save_state()
                    continue
                if state != "ready":
                    continue
                rec = ctx.run(rid)
                # The tag names the budget of the failure kind this launch is
                # retrying, never the larger of the two (R05). A content-only
                # retry used to print "[attempt 2/7]" although its budget is 3.
                _launch_harness = last_retry_kind.get(rid) == "harness"
                print(f"  [{label}] starting {rid} ({e['stage']})"
                      + attempt_start_suffix(
                          rec,
                          harness_attempts if _launch_harness else max_attempts,
                          harness_failures[rid] if _launch_harness else failures[rid]))
                if rec.get("kind") in WRITE_ARTIFACTS:
                    rec["write_retry_policy"] = {
                        "retries": content_retries,
                        "harness_retries": harness_retries,
                        "retry_backoff": retry_backoff,
                        "retry_backoff_max": retry_backoff_max,
                    }
                fut = ex.submit(_execute_attempt_in, ctx.sandbox_of(rec), rec, cmd, timeout,
                                ctx=ctx)
                running[fut] = rid
            # 2. wait for a completion (or a short tick to re-check backoff timers)
            if not running:
                if queued_repair:
                    continue
                if any(not finished(e["id"]) and e["id"] not in failed_hard
                       and e["id"] not in blocked_dirty for e in plan):
                    # nothing runnable and nothing running: either a run is waiting
                    # for its backoff, or its dependencies failed.
                    waits = [not_before[e["id"]] - time.time() for e in plan
                             if not finished(e["id"]) and e["id"] not in failed_hard
                             and e["id"] not in blocked_dirty
                             and not_before[e["id"]] > time.time()]
                    if waits and max(waits) > 0:
                        time.sleep(min(2.0, max(waits)))
                        continue
                    break
                break
            done_futs, _pending = wait_futures(running, timeout=0.5)
            for fut in done_futs:
                rid = running.pop(fut)
                repair = repair_flight.pop(fut, None)
                resume = resume_flight.pop(fut, None)
                try:
                    res = fut.result()
                except _shared.ThresholdExceeded:
                    raise
                except Exception as exc:                        # noqa: BLE001
                    res = {"rc": None, "dur": 0.0, "error": f"executor error: {exc}",
                           "log": None}
                if repair is not None:
                    # A repair session is judged by the guard and then by the SAME
                    # postcheck; a repair that does not clear the table is a failed
                    # attempt, exactly like one the agent produced itself.
                    finish_repair_session(ctx, ctx.run(rid), repair, res)
                    rec = ctx.run(rid)
                    if rec["status"] != "done":
                        register_failure(rid, rec)
                    else:
                        retry_rejected_repair(rec)
                    continue
                if resume is not None:
                    # A CONTINUATION is judged by the identical postcheck: a
                    # continuation that does not finish the stage is a failed
                    # attempt like any other, and the retry policy decides next.
                    finish_resume_session(ctx, ctx.run(rid), resume, res)
                    rec = ctx.run(rid)
                    if rec["status"] != "done":
                        register_failure(rid, rec)
                    else:
                        retry_rejected_repair(rec)
                    continue
                apply_results(ctx, {rid: res})
                rec = ctx.run(rid)
                if rec["status"] == "done":
                    retry_rejected_repair(rec)
                    continue
                # A completed write audit that left only author work must not
                # trigger a continuation or a fresh writer attempt. Record the
                # terminal failure with its structured blocked list.
                if rec.get("blocked_author_work"):
                    register_failure(rid, rec)
                    continue
                # A deterministic credential/auth refusal or exhausted quota must
                # not get a continuation or a re-verification either: both launch
                # another full session on the same refusal (F006; the 2026-12-28
                # usage-limit run).
                if (not rec.get("postcheck")
                        and agent_error_terminal_kind(
                            rec.get("last_error"),
                            str(rec.get("last_failure_kind") or ""))):
                    register_failure(rid, rec)
                    continue
                # a process-level failure with VALID artifacts is re-verified first
                if rec["status"] == "failed" and not (rec.get("postcheck") or {}).get("errors") \
                        and str(rec.get("last_failure_kind") or "") not in NOT_AN_UNFINISHED_SESSION \
                        and likely_complete_artifacts(ctx, rec):
                    begin_reverification_attempt(rec)
                    postcheck(ctx, rec, source="re-verify (process failed, artifacts complete)")
                    ctx.save_state()
                    if rec["status"] == "done":
                        print(f"  [ok]   {rid} re-verified after a process-level failure")
                        if tolerate_fail_of(ctx):
                            # The bytes are accepted, but the PROCESS failed: on a
                            # tolerate-fail root that is a tolerated trial, not a
                            # clean success -- the round stays provisional and is
                            # never certified (the policy's own rule).
                            rec["tolerated_fail"] = {
                                "mode": "on", "reverified": True,
                                "reason": ("the agent process failed after producing "
                                           "complete artifacts; the re-verified trial "
                                           "was used")}
                            ctx.save_state()
                            print(f"  [{TOLERATED_FAIL_STATUS}] {rid}: re-verified after a "
                                  f"process-level failure; the trial is used "
                                  f"(PROVISIONAL, never certified)")
                        if rec["status"] == "done":
                            retry_rejected_repair(rec)
                            continue
                # ... then a repairable artifact-quality failure before the retry
                # burns the attempt and rebuilds the sandbox it would repair.
                argv, key, why, mode = resume_gate(ctx, rec, cmd)
                if argv and len(running) < max(1, int(jobs)) \
                        and start_resume_session(ctx, ex, running, resume_flight, rec,
                                                 argv, key, why, timeout, mode=mode):
                    continue
                problems = repairable_artifact_failure(ctx, rec)
                if problems and len(running) < max(1, int(jobs)) \
                        and start_repair_session(ctx, ex, running, repair_flight, rec, problems,
                                                 cmd, timeout):
                    continue
                register_failure(rid, rec)
    except _FatalMaterializeError as exc:
        _fatal_prepare = exc
        # Persist every sibling that already completed before the fatal error
        # (the old context-manager exit waited for RUNNING siblings instead and
        # never recorded a completed one; F03).
        for fut in list(running):
            if not fut.done():
                continue
            rid = running.pop(fut)
            repair = repair_flight.pop(fut, None)
            resume = resume_flight.pop(fut, None)
            try:
                res = fut.result()
            except Exception as exc2:                        # noqa: BLE001
                res = {"rc": None, "dur": 0.0,
                       "error": f"executor error: {exc2}", "log": None}
            try:
                if u_rec := ctx.run(rid):
                    if repair is not None:
                        finish_repair_session(ctx, u_rec, repair, res)
                    elif resume is not None:
                        finish_resume_session(ctx, u_rec, resume, res)
                    else:
                        apply_results(ctx, {rid: res})
            except Exception:                                # noqa: BLE001
                pass
        try:
            ctx.save_state()
        except Exception:                                    # noqa: BLE001
            pass
    finally:
        if _fatal_prepare is not None:
            # Cancel queued work and terminate in-flight agent process trees so
            # interpreter exit does not block on unrelated sibling sessions.
            try:
                terminate_active_agents(grace=0.5)
            except Exception:                                # noqa: BLE001
                pass
            ex.shutdown(wait=False, cancel_futures=True)
        else:
            ex.shutdown(wait=True)
    if _fatal_prepare is not None:
        die(_fatal_prepare.message, code=_fatal_prepare.code)
    remaining = [e["id"] for e in plan if not finished(e["id"])]
    if remaining:
        paused = [rid for rid in remaining if rid in blocked_dirty]
        hard = [rid for rid in remaining if rid not in paused]
        if paused:
            print(f"  [{label}] PAUSED (not failed): {paused} already contain agent output but "
                  f"no completion marker.")
        if hard:
            never_started = [rid for rid in hard if not (ctx.run(rid) or {}).get("attempts")]
            tried = [rid for rid in hard if rid not in never_started]
            if tried:
                # The budget THIS invocation spent, never the run's lifetime
                # count and never the whole budget: a run that failed for a
                # reason OUTSIDE its retry budget (a sandbox that could not be
                # rebuilt, an internal error) may have spent only one slot, and
                # reporting "FAILED after 3 attempt(s)" for a run with one sends
                # the operator hunting for attempts that never happened
                # (2026-09-23: r1_audit). The budget is per invocation, so a
                # resumed run starts again at 0; scoped repairs, CONTINUATIONS
                # and re-verifies are named beside it, not added to it.
                print(f"  [{label}] FAIL: " + ", ".join(
                    failed_run_cell(rid, ctx.run(rid), max_attempts,
                                    max_attempts - attempts_left[rid])
                    for rid in tried))
            if never_started:
                print(f"  [{label}] never started (an upstream run is not done): "
                      + ", ".join(never_started))
            for rid in hard[:6]:
                # a run whose dependencies never completed was never even
                # materialized, so it has no record to report
                err = clip_error_line((ctx.run(rid) or {}).get("last_error") or "")
                if err:
                    print(f"        {rid}: {err}")
        ctx.save_state()
        return False, False
    return True, False


def wait_futures(running: dict, timeout: float = 0.5):
    """concurrent.futures.wait() wrapper (kept separate so tests can patch it)."""
    return wait(running, timeout=timeout, return_when=FIRST_COMPLETED)


def round_redlines(ctx: Ctx, r: int, enabled: bool) -> dict:
    """Tracked-changes copies for one round (an audit aid; never fails the round).

    Shared by the standard round close and by the concern-scoped (major/minor)
    close: a real journal revision needs the marked-up copy as much as the
    standard flow does.

    Returns the manifest (None when the pass is disabled or failed) so the
    difference-tracking pass that follows can REUSE the .docx redlines it
    produced instead of driving Word/COM a second time.
    """
    if not enabled:
        return None
    try:
        mf = run_redlines(ctx, rounds=[r], versions=None, tool="auto",
                          redline_cmd=None, quiet=True)
        ok_n = sum(1 for v in mf["versions"] for c in v["comparisons"] if c["ok"])
        bad_n = sum(1 for v in mf["versions"] for c in v["comparisons"] if not c["ok"])
        warn_n = sum(1 for v in mf["versions"] for c in v["comparisons"] if c.get("warning"))
        tools = sorted({c["tool"] for v in mf["versions"] for c in v["comparisons"]
                        if c["ok"] and c["tool"]})
        print(f"[run] round {r} tracked changes: {ok_n} docx pair(s) written"
              + (f" with {', '.join(tools)}" if tools else "")
              + (f", {bad_n} failed (see {REDLINE_DIRNAME}/manifest.json)" if bad_n else "")
              + (f", {warn_n} with caveats -- READ {REDLINE_DIRNAME}/README.md before "
                 f"trusting them" if warn_n else "")
              + f" -> {REDLINE_DIRNAME}/")
        return mf
    except Exception as e:                                  # noqa: BLE001
        print(f"[run] round {r} WARNING: tracked-changes generation failed: {e}")
        recover_stage_incident("OPTIONAL_CAPABILITY_DISABLED", f"round {r} tracked changes", e,
                               action="continue the round without regenerating tracked changes",
                               effect="the current tracked-changes report is unavailable")
        return None


def round_tracking(ctx: Ctx, r: int, enabled: bool,
                   redlines_manifest: dict = None) -> None:
    """Difference-tracking copies + persistent PDFs for one round.

    The stage-time hooks already wrote each version's copies: this pass FILLS IN
    what is missing (a version whose hook failed or was skipped, and the
    round's published winner directory) and leaves a fresh entry alone --
    `skip_fresh=True` -- instead of driving Word/latexdiff a second time over
    unchanged content. Both passes are audit aids: they are pure code (no agent
    session), they never enter a corpus/pin/judge view (see
    TRACKING_AUX_NAME_RE and the <root>/pdfs/ tree), and a failure here is a
    WARNING -- never a failed round.
    """
    if not enabled:
        return
    try:
        mf = run_difference_tracking(ctx, rounds=[r], versions=None, tool="auto",
                                     redline_cmd=None, quiet=True,
                                     redlines_manifest=redlines_manifest,
                                     skip_fresh=True)
        versions = [v for v in mf["versions"] if int(v.get("round") or 0) == r]
        ok_n = sum(1 for v in versions for c in v["comparisons"]
                   if c.get("ok") and c.get("tool"))
        fb_n = sum(1 for v in versions for c in v["comparisons"]
                   if c.get("ok") and not c.get("tool"))
        bad_n = sum(1 for v in versions for c in v["comparisons"]
                    if not c.get("ok") and not c.get("skipped"))
        tools = sorted({c["tool"] for v in versions for c in v["comparisons"]
                        if c.get("ok") and c.get("tool")})
        print(f"[run] round {r} difference tracking: {ok_n} tracked copy(ies)"
              + (f" with {', '.join(tools)}" if tools else "")
              + (f", {fb_n} logging fallback(s)" if fb_n else "")
              + (f", {bad_n} pair(s) with NO file (see {TRACKING_DIRNAME}/README.md)"
                 if bad_n else "")
              + f" -> {TRACKING_DIRNAME}/")
    except Exception as e:                                  # noqa: BLE001
        print(f"[run] round {r} WARNING: difference tracking failed: {e}")
        recover_stage_incident("OPTIONAL_CAPABILITY_DISABLED", f"round {r} difference tracking", e,
                               action="continue with the independent PDF conversion",
                               effect="difference-tracking copies may be incomplete")
    try:
        pm = run_pdf_conversion(ctx, rounds=[r], versions=None, quiet=True)
        docs = [d for s in pm["sets"] if int(s.get("round") or 0) == r
                for d in s["documents"]]
        ok_n = sum(1 for d in docs if d.get("ok"))
        bad_n = len(docs) - ok_n
        print(f"[run] round {r} PDF renders: {ok_n} PDF(s) written"
              + (f", {bad_n} WARNING(S) (non-fatal; see {PDF_DIRNAME}/README.md)"
                 if bad_n else "")
              + f" -> {PDF_DIRNAME}/")
    except Exception as e:                                  # noqa: BLE001
        print(f"[run] round {r} WARNING: PDF rendering failed: {e}")
        recover_stage_incident("OPTIONAL_CAPABILITY_DISABLED", f"round {r} PDF rendering", e,
                               action="continue the round and preserve earlier render artifacts",
                               effect="the current PDF render set is incomplete")


def _apply_judge_selection(rrec: dict, only, judge_step: bool, r: int, ctx: Ctx) -> None:
    """Drop or record the round's remembered judge-session selection.

    Asking for the WHOLE judge step (a bare `judge`, a round in full, `all`,
    or a plain `run` -- `only is None`) must drop a selection remembered from
    an earlier invocation. The pop used to live inside `if only is not None`,
    so a plain `run` kept the stale list and decided the round on a shrunken
    (or empty) panel.
    """
    if judge_step:
        if rrec.pop("judges_enabled", None) is not None:
            print(f"[run] r{r}: this invocation asks for the WHOLE judge step; dropping the "
                  f"judge-session selection remembered from an earlier invocation (the "
                  f"round's panel is the configured {round_judges(ctx, r)} per version)")
    elif only is not None:
        _sel = only.judge_spec_for(r)
        if _sel:
            rrec["judges_enabled"] = _sel



def drive_round(ctx: Ctx, r: int, *, cmd, timeout: int, jobs: int, retries: int,
                manual: bool, nowait: bool, poll: int,
                judge_cmd=None, judge_manual: bool = None, judge_timeout=None,
                conflict_cmd=None, conflict_agent: bool = True,
                defect_cmd=None,
                retry_backoff: int = 0, retry_backoff_max: int = 0,
                redline: bool = True, track: bool = True, only=None) -> tuple:
    """Drive ONE round.

    `only` is an OnlySpec (or None): the round's stage filter is the union of
    the bare stage items and the `ROUND:STAGE` items that name this round, so
    `--only 1:review,2:judge` gives round 1 the review and round 2 the judge.
    A session item (`r1_wsent1`, `wstruct1`, `r1_judge_wsent1_j1`) narrows the round's
    run schedule to those sessions (see OnlySpec.entry_selected).
    """
    R = ctx.rounds_count()
    # The judge WAVE runs when the judge step or a judge session was selected; the
    # round DECISION (and therefore the next round) runs only when the whole judge
    # STEP was asked for (see OnlySpec.judge_step_in_full).
    judge_step = only is None or only.judge_step_in_full(r)
    judge_selected = only is None or only.stage_selected(r, "judge")
    csel = champion_select_of(ctx)
    scoped = journal_is_scoped(ctx)
    if scoped and csel == "integrate":
        die(f"--champion-select integrate has no meaning in revision mode "
            f"{journal_mode_of(ctx)!r}: a concern-scoped revision has no integration arm. "
            f"Use --champion-select revise (the scoped revision is already the answer).")
    auto_target = None
    if csel != "judge" and not scoped:
        # The advertised version is cheap to name; validate the whole plan only
        # when this invocation may actually decide the round. `--only review` on
        # an auto-mode root must still be able to run the review without being
        # blocked by a decision it did not ask for.
        _m0, _n0 = round_counts(ctx, r)
        auto_target = (integrate_vid(_m0 + 2) if csel == "integrate"
                       else revise_vid(1))
        if judge_step:
            auto_champion_vid(ctx, r, csel)
    print()
    print(f"[run] ==================== ROUND {r}/{R} ====================")
    rrec = ctx.round_rec(r)
    # A re-drive recomputes the tolerated record from the runs it actually
    # drives; a stale record/verdict from an earlier invocation must not keep
    # the round provisional after the failed run was retried successfully.
    rrec.pop("tolerated_fail", None)
    # The legacy spelling of the same record: decide reads either one, so a
    # re-drive that cleared only the new key left an old round PROVISIONAL
    # after its failed stage had been retried successfully (F104).
    rrec.pop("almost_fail", None)
    rrec.pop("certified", None)
    rrec["status"] = "active"
    rrec["started"] = rrec.get("started") or utcnow()
    # `run --only r1_judge_wsent1_j1` (and its roundless form `wsent1_j1`) selects WHICH
    # judge sessions this invocation RUNS. Asking for the whole judge step (a bare
    # `judge`, a round in full, `all`, or a plain `run`) drops any such selection
    # remembered from an earlier invocation, because then the round's panel is the
    # CONFIGURED panel -- a session list never redefines it, it only says what to
    # start now.
    _apply_judge_selection(rrec, only, judge_step, r, ctx)
    ctx.save_state()
    ph = {"cmd": cmd, "timeout": timeout, "jobs": jobs, "retries": retries,
          "manual": manual, "nowait": nowait, "poll": poll,
          "retry_backoff": retry_backoff, "retry_backoff_max": retry_backoff_max}
    # Judge sessions may run on a different backend/model than the production
    # stages (the judge panel is ~4x the session count and each session is a full
    # frozen-sweep review, so this is the main cost lever).
    ph_judge = dict(ph,
                    cmd=cmd if judge_cmd is None else judge_cmd,
                    timeout=timeout if judge_timeout is None else judge_timeout,
                    manual=manual if judge_manual is None else judge_manual)

    # (i) the round's base, then the whole dependency-driven run schedule. The
    # rewrites and the review start TOGETHER (both only need the base), each
    # revise starts as soon as the review marker exists, the integrations start
    # as soon as the WHOLE pool is done, and the judge wave follows the field --
    # no stage waits for an unrelated stage any more.
    m, n = round_counts(ctx, r)
    _small, _large = round_rewrite_split(ctx, r)
    pool = round_pool_ids(m, n, _small, _large)
    mask = round_integrators(ctx, r)
    arms = integrator_arms(m, n, mask)
    try:
        materialize_a1(ctx, r)
    except DepsNotMet as exc:
        print(f"[run] round {r} base is not ready yet: {exc}")
        return False, False
    except Exception as exc:                                # noqa: BLE001
        die(f"cannot materialize the round {r} base: {exc}. The root is inconsistent; repair "
            f"the upstream output the message names and re-run (nothing was launched).")
    # Content-freshness pass: an upstream retry inside this (still incomplete)
    # round leaves downstream sandboxes holding superseded input bytes, and
    # re-materializing them would just re-hash the stale copies. Reset them
    # BEFORE anything is executed, so no agent runs on content the round no
    # longer contains (see revalidate_round_inputs).
    revalidate_round_inputs(ctx, r)
    ctx.save_state()
    _int_note = (f"{len(arms)} integration run(s) over the whole pool "
                 f"[integrators 0x{mask:X}]"
                 if arms else
                 f"NO integration run (integrators 0x{mask:X}: every applicable bit is clear)")
    if auto_target:
        _decision_note = (f"then NO judge panel: --champion-select {csel} auto-promotes "
                          f"{auto_target}"
                          + ("" if judge_step else " (decision NOT selected by --only)")
                          + " (the result is PROVISIONAL, not certified)")
    else:
        _decision_note = f"then the judge panel ({round_judges(ctx, r)} judge(s) per version)"
    print(f"[run] r{r} plan: M={m} rewrite(s) + {'1 review + ' if n else ''}"
          f"N={n} revise(s) -> pool {{{', '.join(pool)}}}; then "
          f"{_int_note}, {_decision_note}. "
          f"Sessions start as soon as their inputs exist (jobs={jobs}).")
    if n:
        for k, src in enumerate(pool, 1):
            mark = "" if k in arms else "  [SKIPPED: integrators bit clear]"
            print(f"[run] r{r}   {integrate_vid(k)} = {src} <- "
                  f"({', '.join(v for v in pool if v != src)}){mark}")
    try:
        ok, paused = run_round_runs(ctx, r, label=f"r{r}", only=only, **ph)
    except KeyboardInterrupt:
        ctx.save_state()
        print("\n[run] interrupted: active agent sessions were terminated; state saved. "
              "Resume with `run` (or reset one run with `retry`).")
        raise
    if not ok:
        # A paused round (manual --no-wait, or an agent still writing) is NOT a
        # failure, and a run whose retries were exhausted without a usable trial
        # is a hard FAIL: the round stays incomplete.
        return False, paused
    # With --tolerate-fail an exhausted stage was replaced by its best failed
    # trial (the run is `done` and carries the record); the round must say so,
    # because its decision is PROVISIONAL and must never be certified.
    _tf_failed = [e["id"] for e in round_run_plan(ctx, r)
                  if (ctx.run(e["id"]) or {}).get("tolerated_fail")
                  and (ctx.run(e["id"]) or {}).get("status") == "done"]
    _tolerated_fail = ({"mode": "on", "failed_runs": _tf_failed,
                        "note": ("stage(s) exhausted their retries; the best failed trial "
                                 "(most required output files, then fewest FAIL messages) "
                                 "was used -- PROVISIONAL, never certified")}
                       if _tf_failed else None)
    if _tolerated_fail:
        rrec["tolerated_fail"] = dict(_tolerated_fail)
        rrec["certified"] = False
        print(f"[run] r{r} {TOLERATED_FAIL_STATUS}: {', '.join(_tf_failed)} exhausted its "
              f"retries; the best failed trial was used and the round continues "
              f"(PROVISIONAL, never certified).")

    if journal_is_scoped(ctx):
        # A major/minor revision has no judge panel and no champion choice: the
        # single concern-scoped revision IS the answer, and the response letter
        # (mode 2-4) was produced by the same plan. The round is closed here --
        # but ONLY when every run the plan names is done: `run_round_runs` filters
        # by `--only` and returns ok as soon as the selected subset is done, so
        # checking a2 alone closed a round that still owed its response session
        # (and concerns run).
        a2 = revise_vid(1)
        plan_missing = [e["id"] for e in round_run_plan(ctx, r)
                        if (ctx.run(e["id"]) or {}).get("status") not in ("done", "skipped")]
        if plan_missing:
            print(f"[run] r{r}: {len(plan_missing)} planned run(s) are not done "
                  f"({', '.join(plan_missing[:4])}{' ...' if len(plan_missing) > 4 else ''}); "
                  f"the round stays incomplete until they run")
            return False, False
        for entry in round_run_plan(ctx, r):
            record = ctx.run(entry["id"]) or {}
            problem = required_writer_problem(ctx, record)
            if problem:
                print(f"[run] r{r}: publication blocked: {entry['id']}: {problem}")
                return False, False
        rec2 = ctx.run(rid_for_fresh(r, a2)) or {}
        if rec2.get("status") != "done":
            print(f"[run] r{r}: the scoped revision run is not done "
                  f"({rec2.get('status', 'missing')}); the round stays incomplete")
            return False, False
        rrec = ctx.round_rec(r)
        # Rule 5's one labelled exception is the operator's auto-promotion; this
        # path is a different one -- a concern-scoped round has NO panel by rule
        # 1 -- so the record must say the champion was not judged instead of
        # reusing `champion` bare and letting a reader take it for a panel result.
        rrec["judged"] = False
        rrec["champion_basis"] = (
            "concern-scoped revision: rule 1 plans no judge panel in this mode; the "
            f"deliverable is the {journal_mode_of(ctx)} revision and the journal, not a "
            "quality panel, is its judge")
        rrec["champion"] = a2
        # Publish the winner UNDER --root like every other round (prune deletes
        # sandboxes and the contract it prints is "published winners are never
        # touched"). The old record pointed INSIDE the run's sandbox
        # (runs/r1_a2_revise/revised), so `prune --yes` destroyed it and the
        # next `run` died in pinned_integrity ("... is missing"), bricking the
        # root with no way back except restoring state.json.
        win_dst = winner_dir_of(ctx, r)
        # Atomic, like publish_winner(): a crash between `mkdir` and the copy
        # used to leave a PARTIALLY updated `round<r>_winner/` that the next run
        # copied the new corpus ON TOP OF (build_corpus_dir copies into the
        # directory, it does not clear it), and the digest then described -- and
        # publication carried -- a mixture of two revisions. The tmp build makes
        # the swap all-or-nothing; a displaced copy is archived, never deleted.
        win_tmp = ctx.root / (win_dst.name + ".tmp")
        # A dangling symlink is not `exists()` but `mkdir` still raises
        # FileExistsError; the sibling staging sites already guard both.
        if win_tmp.is_symlink() or win_tmp.exists():
            rmtree_force(win_tmp)
        win_tmp.mkdir(parents=True, exist_ok=True)
        build_corpus_dir(ctx, r, a2, win_tmp)
        # The copy must be the bytes the revision recorded, not merely whatever
        # build_corpus_dir happened to copy: the normal path verifies the pin
        # digest and this path used to record the digest of its own copy (F209).
        win_manifest = corpus_dir_manifest(win_tmp)
        win_digest = manifest_digest(win_manifest)
        _recorded = recorded_version_digest(ctx, r, a2)
        if not _recorded:
            # The normal pin path refuses a candidate with no recorded digest;
            # this branch used to publish its own copy's digest unverified, so a
            # pruned/legacy record certified bytes nobody recorded (F31).
            die(f"internal inconsistency: the round {r} revision '{a2}' has no recorded "
                f"corpus digest, so its winner copy cannot be verified before publication")
        if win_digest != _recorded:
            die(f"internal inconsistency: the round {r} winner copy of '{a2}' hashes to "
                f"{win_digest[:12]} but its run recorded {str(_recorded)[:12]}")
        if win_dst.exists():
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            aside = unique_path(superseded_dir_of(ctx) / f"{win_dst.name}.{stamp}")
            aside.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(win_dst), str(aside))
        os.replace(win_tmp, win_dst)
        rrec["winner_dir"] = win_dst.name
        rrec["winner_digest"] = win_digest
        rrec["journal_mode"] = journal_mode_of(ctx)
        rrec["scoped"] = True
        rrec["field"] = [A1_ID, a2]
        rrec["scores_per_version"] = 0
        rrec["status"] = "done"
        rrec["finished"] = utcnow()
        ctx.save_state()
        # A concern-scoped round has no guided review, but its concerns ledger is
        # still the round's finding source: archive it before this early return,
        # exactly like `finalize_round` does for a general round (F03).
        try:
            archive_review_outputs(ctx, r)
        except OSError as e:
            rrec["review_archive_error"] = str(e)
            ctx.save_state()
            recover_stage_incident(
                "ARTIFACT_INCOMPLETE", f"round {r} review archive", e,
                action="preserve the live concern ledger and retry archiving from it",
                effect="the archived concern ledger may be incomplete",
            )
        print(f"[run] r{r} {journal_mode_of(ctx)} revision complete: {a2} is the revised "
              f"manuscript (no judge panel: a concern-scoped revision is judged by the journal, "
              f"not by a quality panel)")
        round_tracking(ctx, r, track, round_redlines(ctx, r, redline))
        return True, False

    # A `done` revise still owes its mandatory post-revise audit/repair/verify.
    # `run --only judge` filters the plan to the judge entries only, so the
    # scheduler above never sees those chain runs; without this guard the judge
    # wave pinned a champion and marked the round done with the chain absent,
    # and `decide` then certified it (F101).  The explicit
    # `--no-revision-audit` opt-out keeps its documented meaning.
    if judge_selected:
        pending_chain = pending_revision_chain_runs(ctx, r)
        if pending_chain:
            print(f"[run] r{r}: the judge wave/round decision is blocked: revise run(s) "
                  f"{', '.join(sorted(pending_chain))} still owe the mandatory post-revise "
                  f"audit/repair/verify chain. Run the whole round (a plain `run`, or "
                  f"`--only <round-number>` to select every stage) before judging; nothing "
                  f"was pinned or certified.")
            ctx.save_state()
            return False, False

    if auto_target and not judge_step:
        print(f"[run] r{r} --only {only.label()}: this selection does not ask for the "
              f"round DECISION, so nothing was pinned and round {r + 1} is not entered. "
              f"Run `--only judge` (or a plain `run`) to promote {auto_target}.")
        ctx.save_state()
        return False, False
    if auto_target:
        # NO JUDGE PANEL: the operator chose the winner up front. The round's
        # stages already ran (and, in `revise` mode, round_integrators() planned
        # no integration arm); promote the promised version, pin and publish it
        # exactly like a panel winner so the content-addressed chain and every
        # downstream consumer keep working.
        rec = ctx.run(rid_for_fresh(r, auto_target)) or {}
        if rec.get("status") != "done":
            print(f"[run] r{r} --champion-select {csel}: the promoted version "
                  f"{auto_target} is not done ({rec.get('status', 'missing')}); the round "
                  f"stays incomplete. Fix that run (`retry --run "
                  f"{rid_for_fresh(r, auto_target)}`) and re-run.")
            return False, False
        agg, sel = auto_round_payload(ctx, r, auto_target, csel, fallback=False)
        if _tolerated_fail:
            sel["tolerated_fail"] = dict(_tolerated_fail)
        rrec = ctx.round_rec(r)
        rrec["auto_promoted"] = True
        rrec["judged"] = False
        rrec["certified"] = False
        pin = pin_champion(ctx, r, auto_target, agg)
        winner = publish_winner(ctx, r, auto_target, pin, agg)
        finalize_round(ctx, r, [{"id": auto_target, "kind": "auto", "vid": auto_target}],
                       [], agg, sel, pin)
        ctx.save_state()
        print()
        print(f"[run] r{r} champion: {auto_target} "
              f"(--champion-select {csel}; NO judge panel, NOT CERTIFIED -- provisional)"
              + (" [TOLERATED_FAIL stage used]" if _tolerated_fail else ""))
        print(f"[run] round {r} champion: {auto_target} "
              f"(pinned at {PIN_DIRNAME}/{pin['id']}, digest {pin['digest'][:12]})")
        print(f"[run] round {r} winner published at {winner['directory']}/ "
              f"(same content as the pin; verified)")
        round_tracking(ctx, r, track, round_redlines(ctx, r, redline))
        return True, False

    # (viii) field + judge panel.
    field, dropped = build_field(ctx, r)
    for d in dropped:
        print(f"[run] r{r} field dedup: {d['id']} dropped — {d['reason']}")
    print(f"[run] r{r} field: {len(field)} member(s) "
          f"({', '.join(e['id'] for e in field)}) -> "
          f"{2 * round_judges(ctx, r) * (len(field) - 1)} directed scores per version")
    _champion_only = ([k for k in (CHAMPION_AUDIT_KIND, CHAMPION_REPAIR_KIND,
                                   POST_REPAIR_JUDGE_KIND)
                       if only is not None and not judge_step
                       and only.stage_selected(r, k)]
                      if only is not None else [])
    if _champion_only:
        run_selected_champion_stages(
            ctx, r, _champion_only, cmd=cmd, timeout=timeout, jobs=jobs,
            retries=retries, manual=manual, nowait=nowait, poll=poll,
            judge_cmd=judge_cmd, judge_timeout=judge_timeout,
            judge_manual=judge_manual,
            retry_backoff=retry_backoff, retry_backoff_max=retry_backoff_max)
        ctx.save_state()
        return False, False
    if only is not None and not judge_selected:
        print(f"[run] r{r} --only {only.label()}: the judge wave and the round decision are "
              f"NOT started in this invocation; run `--only judge` (or a plain `run`) to score "
              f"the field and pin the champion")
        ctx.save_state()
        return False, False
    if len(field) >= 2:
        # A selection can name a JUDGE session of a round whose own arms have not
        # run yet (`--only judge_t497f106d_j1`, or `--only r2_judge_wstruct1_j1`): the
        # panel needs the WHOLE field, so say exactly what is missing instead of
        # raising from inside the materializer.
        missing = [rid_for_fresh(r, v) for v in round_produced_ids(ctx, r)
                   if (ctx.run(rid_for_fresh(r, v)) or {}).get("status") != "done"]
        if missing:
            print(f"[run] r{r}: the judge wave needs the WHOLE field of round {r} (the base, "
                  f"every rewrite, every revise arm and every integration run its mask "
                  f"selected); still missing: {', '.join(missing[:6])}"
                  + (" ..." if len(missing) > 6 else ""))
            print(f"[run] r{r}: nothing was judged in this invocation. Start the round's stages "
                  f"first -- a plain `run`, or `--only "
                  f"{','.join(sorted({plan_stage_of(e) for e in round_run_plan(ctx, r)}))}` -- "
                  f"then re-run this selection (`--only judge` or the same judge run id).")
            ctx.save_state()
            return False, False
        judge_ids = materialize_judges(ctx, r, field)
    else:
        # Every fresh arm produced documents content-identical to the round's
        # base, so the whole field deduplicated into a single member: there is
        # nothing to judge, and materialize_judges raises "no opponents to
        # judge", which used to kill `run` with a traceback. The rest of the
        # machinery already handles a 1-member field (expected = 0 -> panel
        # complete; the champion falls back to the base, which is the documented
        # "no demonstrable progress" outcome).
        judge_ids = []
        if len(field) == 1:
            print(f"[run] r{r}: ONLY ONE CANDIDATE is left for judging after content "
                  f"deduplication ({field[0].get('id')}); the judge wave is skipped (no "
                  f"opponents). The member table below reports N/A for the judging cells.")
        else:
            print(f"[run] r{r}: no candidate is left for judging; the judge wave is skipped")
    ctx.save_state()
    _enabled_note = judges_enabled_spec(ctx, r)
    print(f"[run] r{r} final stage: {len(judge_ids)} judge session(s) "
          + (f"[--only judge sessions: {judges_enabled_note(ctx, r)}]"
             if _enabled_note else f"({round_judges(ctx, r)} per version)")
          + ", run in parallel")
    ok, paused = run_phase(ctx, judge_ids, label=f"r{r} judge", **ph_judge)
    if not ok:
        return False, paused

    if not judge_step:
        # A judge SESSION selection ran its sessions; the round DECISION (select +
        # pin the champion) and, through the pin, the NEXT ROUND are steps the
        # operator did not ask for. `--only` never continues into them: the round
        # stays pending and the invocation exits non-zero.
        print(f"[run] r{r} --only {only.label()}: the selected judge session(s) ran, but the "
              f"ROUND DECISION is NOT started -- this selection does not ask for the judge STEP, "
              f"so no winner is selected, nothing is pinned and round {r + 1} is not entered.")
        print(f"[run] r{r}: finish the judge step when you want the round decided: "
              f"`run --only judge` runs the remaining panel (the sessions already done are kept) "
              f"and pins the champion, or use a plain `run`.")
        ctx.save_state()
        return False, False

    agg = aggregate_round(ctx, r, [e["id"] for e in field])
    # The exact numbers behind the ranking (and behind the median/mean the table
    # below prints): ONE row per directed score in the member's own frame. Written
    # BEFORE the panel-gap check, so an undecided round's scores are just as
    # inspectable -- "why do the median and the mean disagree?" is answered by the
    # `credited` column, not by re-deriving the frame by hand.
    try:
        _rs = write_round_raw_scores(ctx, r, agg)
        print(f"[run] r{r} raw scores: {_rs.relative_to(ctx.root).as_posix()} "
              f"({len(agg.get('score_rows') or [])} directed score row(s); the member's "
              f"median/mean are computed from its `credited` column)")
    except OSError as e:
        print(f"[run] r{r} WARNING: could not write the round's raw scores: {e}")
        recover_stage_incident("ARTIFACT_INCOMPLETE", f"round {r} raw scores", e,
                               action="keep the judge sheets for regenerating the raw scores",
                               effect="the current raw score export may be missing or stale")
    # The reported issue census (issues per version, tier and severity) rides
    # beside the raw scores: same sheets, same aggregation, one extra file the
    # operator can concatenate across runs.
    try:
        artifact = "issue census"
        _ic = write_round_issue_census(ctx, r, agg)
        artifact = "issue matrix"
        _im = write_round_issue_matrix(ctx, r, agg)
        artifact = "cumulative issue counts"
        _icm = write_round_issue_cumulative(ctx, r, agg)
        artifact = "defect list"
        _df = write_round_defects(ctx, r, agg)
        artifact = "pairwise defect matrix"
        _pw = write_round_pairwise_defects(ctx, r, agg)
        print(f"[run] r{r} issue census: {_ic.relative_to(ctx.root).as_posix()} "
              f"({sum((v.get('total') or 0) for v in (agg.get('issue_census') or {}).values())} "
              f"issue row(s) attributed across {len(agg.get('issue_census') or {})} version(s)); "
              f"severity_tier_category matrix + prefix sums -> "
              f"{_im.name}, {_icm.name}; "
              f"defect list -> {_df.relative_to(ctx.root).as_posix()} "
              f"({len(agg.get('issue_rows') or [])} defect row(s)); "
              f"pairwise defect matrix -> "
              + (str(_pw['markdown']) if _pw.get('markdown') is not None else "(not written)"))
    except OSError as e:
        print(f"[run] r{r} WARNING: could not write the round's issue census: {e}")
        recover_stage_incident("ARTIFACT_INCOMPLETE", f"round {r} {artifact}", e,
                               action="preserve the judge sheets and any exports already written",
                               effect="the census export set may be incomplete or stale")
    # The LLM defect triage (diagnostic): labels every defect row TP/FP and writes
    # the triaged TP-only report family.  It NEVER feeds the ranking below -- the
    # champion is selected from `agg` exactly as before, and `sel`/the pin read
    # the untriaged census only.
    defect_triage = {"used": False, "reason": "not started"}
    try:
        defect_triage = write_round_defect_triage(
            ctx, r, agg=agg, agent_cmd=defect_cmd,
            timeout=(judge_timeout or timeout))
        if defect_triage.get("used"):
            if defect_triage.get("ok"):
                _dst = " (reused)" if defect_triage.get("reused") else ""
                _extra = (f"; {defect_triage['incomplete']} unlabelled"
                          if defect_triage.get("incomplete") else "")
                print(f"[run] r{r} LLM defect triage{_dst}: "
                      f"{defect_triage.get('tp', 0)} TP / {defect_triage.get('fp', 0)} FP "
                      f"of {defect_triage.get('rows', 0)} defect row(s){_extra} -> "
                      f"reports/round{r}_triageTP_defects.csv "
                      f"(+ triaged census/matrix/cumulative/raw scores)")
            else:
                # Which backend was asked, and how long it took, is the one
                # thing an operator needs to act on a failed audit: "no verdict"
                # alone left a four-hour codex timeout looking like a hang.
                # Both fields are optional on the record (a refused launch has a
                # command but no duration), so neither may be indexed blindly.
                _aa = defect_triage.get("agent") or {}
                _bits = []
                if _aa.get("duration") is not None:
                    _bits.append(f"after {_aa['duration']}s")
                if _aa.get("command"):
                    _bits.append(f"with {_backend_label(_aa.get('command'))}")
                _where = (" " + " ".join(_bits)) if _bits else ""
                print(f"[run] r{r} WARNING: the LLM defect triage produced no verdict "
                      f"({defect_triage.get('reason')}){_where}; no triaged files were "
                      f"written")
        else:
            print(f"[run] r{r} note: the LLM defect triage is off "
                  f"({defect_triage.get('reason')})")
    except Exception as e:                                           # noqa: BLE001
        # An exception anywhere in the audit path left the PREVIOUS successful
        # triageTP family and its ok:true meta on disk while this invocation
        # reported failure (F102). Record the failure and remove the stale
        # diagnostic family; ranking never reads it.
        _remove_triage_defect_reports(ctx, r)
        try:
            write_json_atomic(ctx.reports_dir / f"round{int(r)}_defect_triage.json",
                              {"run": ctx.root.name, "round": int(r),
                               "generated": utcnow(), "used": True, "ok": False,
                               "rows": 0, "error": f"{type(e).__name__}: {e}"})
        except OSError:
            pass
        print(f"[run] r{r} WARNING: the LLM defect triage failed: {e}")
    # Cross-judge conflicts: two independent sessions can contradict each other
    # about the same comparison or the same claim.  The aggregation keeps both
    # judgments on purpose, so the disagreements are written here as REQUIRED
    # MANUAL CHECKS (never silently averaged away).  This runs ONCE PER ROUND,
    # right after the judge wave: the deterministic pass always runs, while the
    # LLM pass is OFF by default (the LLM defect triage above covers that ground)
    # and runs only for an explicit --conflict-agent[-cmd] or
    # PAPER_CONFLICT_AGENT_CMD this invocation.
    try:
        _audit_cmd, _audit_src = resolve_round_audit_cmd(
            conflict_cmd, conflict_agent, judge_cmd, judge_manual,
            ctx.state.get("conflict_agent") or {})
        # Record the backend the audit actually uses so a later `decide` reuses
        # the SAME one by default (a real run records codex-lite, a stub run
        # records the stub) instead of resolving an unrelated default.
        ctx.state["conflict_agent"] = {
            "cmd": ([str(x) for x in _audit_cmd]
                    if (conflict_agent and _audit_cmd) else None),
            "source": _audit_src,
            "recorded": utcnow(),
        }
        ctx.save_state()
        _cf = write_round_judge_conflicts(
            ctx, r, agg=agg,
            agent_cmd=(_audit_cmd if conflict_agent else None),
            timeout=(judge_timeout or timeout))
        _cc = _cf.get("counts") or {}
        print(f"[run] r{r} judge conflicts: {_cc.get('total', 0)} flagged for manual review "
              f"({_cc.get('blocker', 0)} blocker, {_cc.get('major', 0)} major, "
              f"{_cc.get('minor', 0)} minor) -> reports/round{r}_judge_conflicts.md")
        if _cc.get("total"):
            print(f"[run] r{r} NOTE: the judge panel contradicts itself on "
                  f"{_cc.get('total')} item(s); resolve the manual checks in "
                  f"reports/round{r}_judge_conflicts.md (and the cumulative "
                  f"reports/JUDGE_CONFLICTS_TODO.md) before citing this round's numbers.")
        write_judge_conflicts_todo(ctx)
    except Exception as e:                                           # noqa: BLE001
        print(f"[run] r{r} WARNING: the judge-conflict audit failed: {e}")
    # A shrunk panel must never produce a champion: if any field member is
    # missing directed scores (a judge sheet that silently dropped a comparison,
    # a stale judge run, a whole version's sheets), stop BEFORE selecting and
    # pinning, so the retries above (or an operator `retry`) can restore it.
    gaps = [vid for vid in agg["field"]
            if not (agg["stats"].get(vid) or {}).get("complete")]
    if gaps:
        diags = agg.get("diagnostics") or {}
        print()
        print(f"[run] r{r}: JUDGE PANEL INCOMPLETE for {', '.join(gaps)} -- refusing to decide "
              f"the round on a shrunk panel.")
        for line in (diags.get("incomplete_sheets") or [])[:8]:
            print(f"       - {line}")
        for line in (diags.get("superseded_sheets") or [])[:4]:
            print(f"       - superseded sheet: {line}")
        for line in (diags.get("out_of_range_sheets") or [])[:4]:
            print(f"       - ignored sheet: {line}")
        print("       Fix the failing/partial judge session(s) with `retry --run <ID>` (or re-run "
              "`run`) and the round is re-decided with the full panel; nothing was pinned.")
        rrec = ctx.round_rec(r)
        rrec["status"] = "pending"
        rrec["panel_gaps"] = {"round": int(r), "gaps": gaps, "diagnostics": diags,
                              "checked": utcnow()}
        write_json_atomic(ctx.reports_dir / f"round{int(r)}_panel_gaps.json", rrec["panel_gaps"])
        ctx.log("panel-incomplete", detail=f"round {r}: {', '.join(gaps)}")
        ctx.save_state()
        return False, False

    sel = select_champion(ctx, r, agg)
    _audit_panels = materialize_revision_pair_panels(ctx, r, agg, field)
    _pair_panels, _pair_gaps = run_audit_pair_panels(
        ctx, r, cmd=cmd, timeout=timeout, jobs=jobs, retries=retries,
        manual=manual, nowait=nowait, poll=poll,
        judge_cmd=judge_cmd, judge_timeout=judge_timeout,
        judge_manual=judge_manual,
        retry_backoff=retry_backoff, retry_backoff_max=retry_backoff_max)
    if _pair_panels:
        _audit_panels = dict(_audit_panels or {}, **_pair_panels)
    if _pair_gaps:
        rrec = ctx.round_rec(r)
        rrec["audit_pair_gaps"] = list(_pair_gaps)
        print(f"[run] r{r} audit pair panel gap(s): "
              + "; ".join(str(g.get("pair") or "?") + ": " + str(g.get("reason") or "")
                          for g in _pair_gaps[:6]))
    else:
        rrec.pop("audit_pair_gaps", None)
    if _audit_panels:
        sel = dict(sel)
        sel["audit_panels"] = _audit_panels
    _pre_sel = dict(sel)
    _pre_champion = str(sel.get("champion"))
    post_repair = {"used": False, "pre_champion": _pre_champion,
                   "post_champion": None, "final_champion": _pre_champion}
    if champion_audit_of(ctx) != "off" and len(field) >= 2:
        _ok, sel, post_repair = run_champion_post_repair_chain(
            ctx, r, sel, field, agg, cmd=cmd, timeout=timeout,
            retries=retries, retry_backoff=retry_backoff,
            retry_backoff_max=retry_backoff_max, judge_cmd=judge_cmd,
            judge_timeout=judge_timeout, judge_manual=judge_manual,
            manual=manual, nowait=nowait, poll=poll, jobs=jobs)
        if not _ok:
            rrec = ctx.round_rec(r)
            rrec["post_repair"] = post_repair
            rrec["pre_repair_champion"] = _pre_champion
            rrec["status"] = "pending"
            _cause = str(post_repair.get("error")
                         or post_repair.get("reason")
                         or "champion audit did not complete")
            rrec["incomplete_detail"] = f"r{r} champion audit: {_cause}"[:600]
            ctx.save_state()
            print(f"[run] r{r}: the champion audit chain did not complete; nothing was "
                  f"pinned and the round is not decided")
            return False, False
    else:
        post_repair["reason"] = ("champion audit off" if champion_audit_of(ctx) == "off"
                                 else "no judged champion field")
    rrec = ctx.round_rec(r)
    rrec["pre_repair_champion"] = _pre_champion
    rrec["post_repair"] = post_repair
    rrec.pop("incomplete_detail", None)
    ctx.save_state()
    if sel.get("champion") == CHAMPION_REPAIRED_ID:
        _pd = ((post_repair.get("aggregate") or {}).get("stats") or {}).get(
            CHAMPION_REPAIRED_ID, {}).get("digest")
        if _pd and recorded_version_digest(ctx, r, CHAMPION_REPAIRED_ID) != _pd:
            die("champion repair: the post-repair package digest does not match the "
                "bytes the pre/post panel scored; refusing to pin a different artifact")
    _pin_agg = agg
    if (sel.get("champion") == CHAMPION_REPAIRED_ID
            and isinstance((post_repair.get("aggregate") or {}).get("stats"), dict)):
        _pin_agg = dict(agg, stats={**(agg.get("stats") or {}),
                                    CHAMPION_REPAIRED_ID:
                                    post_repair["aggregate"]["stats"][CHAMPION_REPAIRED_ID]})
    pin = pin_champion(ctx, r, sel["champion"], _pin_agg, sel)
    winner = publish_winner(ctx, r, sel["champion"], pin, _pin_agg)
    # The post-repair champion `cr` is recorded in its own `post_repair`
    # block and in the pin/winner. It is NOT added to the main field's
    # member table or main-field matrices: those stay the pre-repair panel.
    finalize_round(ctx, r, field, dropped, agg, sel, pin)
    ctx.save_state()
    champ_rep = sel.get("champion_rep") or sel["champion"]
    if len(field) == 1:
        rows = round_member_table_rows(ctx, r, field, agg, sel, champ_rep,
                                       single_candidate=True)
    else:
        rows = round_member_table_rows(ctx, r, field, agg, sel, champ_rep)
    print()
    print(_tbl(rows[1:], rows[0]))
    # The triaged member table is a DIAGNOSTIC view: the same score columns and
    # the same champion note, but the defect counts re-counted over the LLM
    # auditor's TP rows.  The champion selection above never reads it.
    if defect_triage.get("ok") and defect_triage.get("triaged"):
        try:
            if len(field) == 1:
                arows = round_member_table_rows(ctx, r, field, defect_triage["triaged"],
                                                triage_table_sel(sel), champ_rep,
                                                single_candidate=True)
            else:
                arows = round_member_table_rows(ctx, r, field, defect_triage["triaged"],
                                                triage_table_sel(sel), champ_rep)
            print()
            print(f"[run] r{r} member table -- LLM-triaged defects (TP-only; "
                  f"diagnostic; the champion row above is unchanged)")
            print(_tbl(arows[1:], arows[0]))
        except Exception as e:                                       # noqa: BLE001
            print(f"[run] r{r} WARNING: could not print the triaged member table: {e}")
    print(f"[run] ranking key: median desc -> mean desc -> raw severity burden "
          f"(#critical + (1/4+eps)*#major + (1/16+eps)*#minor) -> IQR -> digest; "
          f"counts are non-deduped and every column after the digest is reported only.")
    if sel["champion"] == A1_ID and champ_rep != A1_ID:
        print(f"[run] round {r}: no fresh arm outranked the round's base -- the champion is the "
              f"incumbent base A1 (scored here as the content-identical member '{champ_rep}'), "
              f"so this round records no demonstrable progress instead of a step backwards.")
    print(f"[run] round {r} champion: {sel['champion']} "
          f"(pinned at {PIN_DIRNAME}/{pin['id']}, digest {pin['digest'][:12]})")
    print(f"[run] round {r} winner published at {winner['directory']}/ "
          f"(same content as the pin; verified)")
    # Tracked-changes copies are an audit aid: a failure here must never fail
    # the round, but it is always reported and recorded in the manifest.
    round_tracking(ctx, r, track, round_redlines(ctx, r, redline))
    return True, False
