# -*- coding: utf-8 -*-
# Part 31/32 of the pipeline -- executed by the loader, in order, in the
# loader's own module globals. Imports and names defined by earlier parts are
# therefore in scope exactly as they were in the single-file source.
from __future__ import annotations

import copy as _copy

# =====================================================================
# CHAMPION AUDIT -> BOUNDED REPAIR -> PRE/POST JUDGE
# =====================================================================
# The selected round champion is the only candidate that can become the next
# round's base. It gets one independent audit and one bounded repair pass, then
# the pre-repaired and post-repaired packages are compared by the requested
# post-repair judges. The champion audit uses the ordinary write-audit chain so
# its identity, bounded repair and verification receipts are the same exact-byte
# contract as every other writer audit.
CHAMPION_AUDIT_KIND = "champion_audit"
CHAMPION_REPAIR_KIND = "champion_repair"
POST_REPAIR_JUDGE_KIND = "post_repair_judge"
CHAMPION_DIR = "champion"


def rid_champion_audit(r: int) -> str:
    return f"r{int(r)}_champion_audit"


def rid_champion_repair(r: int) -> str:
    return f"r{int(r)}_champion_repair"


def rid_post_repair_judge(r: int, token: str, j: int) -> str:
    return f"judge_{token}_j{int(j)}"


def champion_audit_of(ctx) -> str:
    cfg = getattr(ctx, "cfg", None)
    raw = cfg.get("champion_audit", "on-with-both-judged") if isinstance(cfg, dict) \
        else "on-with-both-judged"
    if write_audit_off_value(raw):
        return "off"
    return "on-with-both-judged" if str(raw).strip().lower() in _WRITE_AUDIT_BOTH else "on"


def _champion_package_dir(ctx: Ctx, r: int, vid: str) -> Path:
    """The package directory a version id denotes (no bookkeeping stripping)."""
    if vid == ORIGINAL_ID:
        return working_original_dir(ctx)
    if is_fresh_vid(vid):
        rec = ctx.run(rid_for_fresh(int(r), vid)) or {}
        if not rec:
            raise RuntimeError(f"champion package {vid!r} has no run record")
        return ctx.sandbox_of(rec) / output_dir_for_vid(vid)
    pin = find_pin(ctx, vid)
    if pin is None:
        raise RuntimeError(f"champion package {vid!r} has no pin record")
    return pinned_docs_dir(ctx, pin)


def _stage_champion_inputs(ctx: Ctx, r: int, sid: str, sb: Path) -> None:
    """Stage the read-only evidence the champion audit is allowed to inspect."""
    safe_mkdir(sb)
    build_corpus_dir(ctx, r, sid, sb / CHAMPION_DIR)
    try:
        build_corpus_dir(ctx, r, A1_ID, sb / "base")
    except Exception:
        # A legacy root may have no materializable base; the champion itself is
        # still auditable. The missing baseline remains visible in the prompt.
        pass
    ensure_pristine_input(ctx, sb / PRISTINE_DIR)
    review_rid = review_producer_rid(ctx, r)
    review_rec = ctx.run(review_rid) if review_rid else None
    if review_rec and review_rec.get("status") == "done":
        rsrc = ctx.sandbox_of(review_rec)
        for name in ("guided_review", "cold_start_review", "audit"):
            src = rsrc / name
            if src.is_dir() and not (sb / name).exists():
                shutil.copytree(src, sb / name, symlinks=True)
    # The review-finding filter's dispositions are the authoritative input to
    # the champion when it ran under the new name.
    aud = review_audit_run(ctx, r) if "review_audit_run" in globals() else {}
    if not aud:
        aud = ctx.run(rid_audit(r)) or {} if "rid_audit" in globals() else {}
    if aud and aud.get("status") == "done":
        src = ctx.sandbox_of(aud) / "audit"
        if src.is_dir() and not (sb / "audit").exists():
            shutil.copytree(src, sb / "audit", symlinks=True)


def _champion_repair_record(ctx: Ctx, r: int):
    return ctx.run(rid_champion_repair(r))


def _publish_champion_repair(ctx: Ctx, r: int, audit_sb: Path,
                             audit_rec: dict) -> dict:
    """Record the accepted repaired package as a new pre/post-repair version."""
    rid = rid_champion_repair(r)
    sb = ctx.runs_dir / rid
    pkg = sb / CHAMPION_POST_DIR
    if sb.exists() and not (pkg.is_dir() and (sb / "_pipeline_done.json").is_file()):
        rmtree_force(sb, ignore_errors=True)
    pkg.parent.mkdir(parents=True, exist_ok=True)
    if pkg.exists():
        rmtree_force(pkg, ignore_errors=True)
    shutil.copytree(audit_sb / CHAMPION_DIR, pkg, symlinks=True)
    sources = [(pkg, "", CORPUS_EXCLUDE_TOP)]
    digest = manifest_digest(manifest_for_sources(sources, owner_root=ctx.root))
    fp = corpus_content_set_fingerprint(sources, owner_root=ctx.root)
    rec = ctx.register(rid, CHAMPION_REPAIR_KIND, r, f"runs/{rid}",
                       produces=CHAMPION_REPAIRED_ID,
                       upstream_run_id=rid_champion_audit(r))
    rec.update(status="done", finished=utcnow(), corpus_digest=digest,
               content_fingerprint=fp, corpus_rule_version=BOOKKEEPING_RULE_VERSION,
               source_id=CHAMPION_REPAIRED_ID,
               repair_package=f"runs/{rid}/{CHAMPION_POST_DIR}",
               champion_audit_run=rid_champion_audit(r))
    write_text_atomic(sb / "_pipeline_done.json",
                      json.dumps({"stage": CHAMPION_REPAIR_KIND, "run_id": rid,
                                  "round": int(r), "status": "complete",
                                  "error": None}, indent=2) + "\n")
    return rec


def champion_audit_chain(ctx: Ctx, r: int, pre_champion: str, *,
                         cmd: list, timeout: int, retries: int = None,
                         retry_backoff: int = None,
                         retry_backoff_max: int = None) -> dict:
    """Audit + bounded-repair the selected champion; return the new version.

    A completed audit with no edits returns ``post_champion = None``. The
    accepted post-repair package is registered as ``cr`` and is then compared
    with the pre-repair champion by the post-repair judges.
    """
    rid = rid_champion_audit(r)
    sb = ctx.runs_dir / rid
    rec = ctx.run(rid)
    current_pre_digest = recorded_version_digest(ctx, r, pre_champion)
    if (rec and rec.get("status") == "failed"
            and rec.get("blocked_author_work")
            and rec.get("champion_pre") == pre_champion
            and rec.get("champion_pre_digest") == current_pre_digest):
        # A completed champion audit that left only author work is terminal:
        # the scheduler must not relaunch the same audit against the same
        # champion on the next invocation.
        raise ValueError(str(rec.get("last_error") or "blocked author work"))
    if (rec and rec.get("status") == "done"
            and rec.get("champion_pre") == pre_champion
            and rec.get("champion_pre_digest") == current_pre_digest):
        post = _champion_repair_record(ctx, r)
        post_ok = bool(post and post.get("status") == "done")
        if rec.get("champion_post_champion") is None and post is None:
            return {"rid": rid, "used": True, "post_champion": None,
                    "reused": True, "sandbox": f"runs/{rid}"}
        if rec.get("champion_post_champion") == CHAMPION_REPAIRED_ID and post_ok:
            return {"rid": rid, "used": True,
                    "post_champion": CHAMPION_REPAIRED_ID,
                    "reused": True, "sandbox": f"runs/{rid}"}
        # The saved audit and its post-repair record disagree (or the repair
        # record is not done): re-audit the current pre-repair champion.
        rec = None
    if rec is None:
        rec = ctx.register(rid, CHAMPION_AUDIT_KIND, r, f"runs/{rid}",
                           champion_pre=pre_champion)
    if sb.exists():
        # A partial/previous attempt is not a valid input tree. Archive it the
        # same way the ordinary retry path does; the new audit starts fresh.
        try:
            move_failed_sandbox(ctx, rec) if rec.get("status") == "failed" else None
        except Exception:
            pass
        if sb.exists():
            rmtree_force(sb, ignore_errors=True)
    rec["status"] = "pending"
    rec["last_error"] = None
    rec["postcheck"] = None
    rec["champion_pre"] = pre_champion
    rec["champion_pre_digest"] = current_pre_digest
    rec["write_retry_policy"] = write_retry_policy(
        DEFAULTS["retries"] if retries is None else retries,
        DEFAULTS["retry_backoff"] if retry_backoff is None else retry_backoff,
        DEFAULTS["retry_backoff_max"] if retry_backoff_max is None else retry_backoff_max)
    try:
        _stage_champion_inputs(ctx, r, pre_champion, sb)
        write_text_atomic(sb / "CHAMPION_AUDIT_PROMPT.md",
                          "CHAMPION AUDIT\n\nAudit the selected champion package and "
                          "report a bounded repair plan.\n")
        pre_artifact_digest = _write_owned_digest(sb / CHAMPION_DIR)
        result = audit_write_output(sb, rec, cmd, timeout,
                                    output_rel=CHAMPION_DIR, repair=True)
        rec["write_quality"] = result
        if isinstance(result, dict) and result.get("author_work_advisory"):
            rec["author_work_advisory"] = list(result["author_work_advisory"])
        if isinstance(result, dict) and result.get("status") == "blocked":
            _blocked = result.get("blocked_author_work")
            if isinstance(_blocked, list) and _blocked:
                rec["blocked_author_work"] = list(_blocked)
            raise ValueError(str(result.get("error") or "blocked author work"))
        rec["champion_audit_result"] = {
            "status": result.get("status"), "repairs": result.get("repairs", 0),
            "artifact_digest": result.get("artifact_digest"),
            "audited_digest": result.get("audited_digest"),
            "sessions": [s.get("id") for s in (result.get("sessions") or [])
                         if isinstance(s, dict)],
        }
        post_rec = None
        changed = (pre_artifact_digest != _write_owned_digest(sb / CHAMPION_DIR))
        if changed:
            post_rec = _publish_champion_repair(ctx, r, sb, rec)
        rec.update(
            status="done", finished=utcnow(),
            champion_post_champion=(CHAMPION_REPAIRED_ID if changed else None),
            champion_post_changed=bool(changed),
            champion_post_run=(rid_champion_repair(r) if changed else None),
            champion_post_digest=(post_rec.get("corpus_digest") if post_rec else None),
        )
        write_text_atomic(sb / "_pipeline_done.json",
                          json.dumps({"stage": CHAMPION_AUDIT_KIND, "run_id": rid,
                                      "round": int(r), "status": "complete",
                                      "error": None}, indent=2) + "\n")
        ctx.save_state()
        return {"rid": rid, "used": True,
                "post_champion": (CHAMPION_REPAIRED_ID if changed else None),
                "reused": False, "sandbox": f"runs/{rid}"}
    except Exception as exc:
        rec.update(status="failed", finished=utcnow(),
                   last_error=str(exc),
                   postcheck={"ok": False, "errors": [str(exc)], "warnings": []})
        ctx.save_state()
        raise


def materialize_post_repair_judges(ctx: Ctx, r: int,
                                   pre_vid: str,
                                   post_vid: str = CHAMPION_REPAIRED_ID) -> list:
    """Create the blinded pre/post champion judge sessions."""
    judges = round_post_repair_judges(ctx, r)
    field = [pre_vid, post_vid]
    out = []
    for vid in field:
        other = post_vid if vid == pre_vid else pre_vid
        token = judge_token_for(ctx, r, f"post_repair|{vid}")
        view_stamp = time.time()
        for j in range(1, judges + 1):
            rid = rid_post_repair_judge(r, token, j)
            sb = ctx.runs_dir / rid
            existing = ctx.run(rid)
            if existing is not None and sb.is_dir() and (sb / "PROMPT.md").is_file():
                saved_field = ((existing.get("field_digests") or [{}])[0]
                               .get("digest") if existing.get("field_digests") else None)
                same_view = (
                    existing.get("target_digest") == recorded_version_digest(ctx, r, vid)
                    and saved_field == recorded_version_digest(ctx, r, other))
                if same_view:
                    out.append(rid)
                    continue
                # The pre/post champion bytes changed: never let a done sheet
                # from the old bytes survive as this pair's judgment.
                rmtree_force(sb, ignore_errors=True)
                existing["status"] = "pending"
                existing["finished"] = None
                existing["postcheck"] = None
                existing["scores"] = None
                existing.pop("inputs_manifest", None)
            sb.mkdir(parents=True, exist_ok=True)
            seed = f"{judge_salt_of(ctx)}|{token}|{j}"
            ensure_judge_view(ctx, r, vid, sb / "target", view_stamp, f"{seed}|target")
            label = sample_labels(r, f"post_repair|{vid}", j, 1,
                                  salt=judge_salt_of(ctx))[0]
            ensure_judge_view(ctx, r, other, sb / "field" / label, view_stamp,
                              f"{seed}|{label}")
            stamp_tree(sb / "target", view_stamp)
            stamp_tree(sb / "field", view_stamp)
            seed_template_visuals(ctx, sb)
            seed_format_policy_file(ctx, sb)
            _copy_session_tools(sb, stamp=view_stamp, include_driver=False)
            write_text_atomic(sb / "PROMPT.md", judge_prompt(
                sb, rid, r, token, j, judges, [label],
                field_first=False,
                caption_limit=caption_limit_of(ctx),
                zotero=zotero_mode_of(ctx),
                venue=venue_profile_of(ctx),
                dedup_mode=dedup_mode_of(ctx),
                author_to_complete=author_to_complete_mode_of(ctx),
                venue_norm=venue_norm_for(ctx),
                execution_profile=execution_profile_of(ctx),
                judge_view_note=judge_view_omission_note(
                    ctx, r, vid, j, {label: other}, seed=seed)))
            stamp_tree(sb, view_stamp)
            make_tree_readonly(sb / "target")
            make_tree_readonly(sb / "field")
            rec = ctx.register(rid, POST_REPAIR_JUDGE_KIND, r, f"runs/{rid}",
                               target_id=vid, judge_index=j,
                               judge_order="target-first", label_map={label: other},
                               field_ids=[other], post_repair=True,
                               post_repair_pair=[pre_vid, post_vid],
                               judge_target_token=token,
                               contract=JUDGE_CONTRACT_VERSION)
            rec["target_digest"] = recorded_version_digest(ctx, r, vid)
            rec["field_digests"] = [{"id": other,
                                     "digest": recorded_version_digest(ctx, r, other)}]
            rec["corpus_rule_version"] = BOOKKEEPING_RULE_VERSION
            rec["inputs_manifest"] = {"target": hash_manifest(sb / "target"),
                                      "field": hash_manifest(sb / "field")}
            out.append(rid)
    return out


def _select_post_repair_champion(ctx: Ctx, r: int, agg: dict,
                                 pre_vid: str, post_vid: str) -> tuple:
    """Put the pre-repair incumbent and the repaired candidate head-to-head."""
    stats = _copy.deepcopy(agg.get("stats") or {})
    # The pre-repair champion already cleared the round's gates. The pair
    # panel asks only whether the bounded repair improved on it, not whether
    # the round's old winner still clears a pristine-original gate.
    if post_vid in stats:
        stats[post_vid]["vs_original_complete"] = True
        stats[post_vid]["anti_regression_ok"] = True
    sel = derive_ranking(stats, [post_vid], pre_vid,
                         agg.get("issue_census") or {}, r)
    final = post_vid if sel.get("champion") == post_vid else pre_vid
    # `derive_ranking` names the incumbent row A1; resolve it back to the
    # actual pre-repair champion id for the rest of the pipeline.
    sel = dict(sel)
    sel["champion"] = final
    sel["champion_rep"] = (post_vid if final == post_vid
                           else (sel.get("champion_rep") or pre_vid))
    sel["post_repair_selection"] = True
    return sel, final


def merge_post_repair_agg(agg: dict, rrec: dict) -> dict:
    """`agg` augmented with the post-repair champion's recorded stats/row.

    A `cr` champion is judged by the post-repair pool, not the regular judge
    field, so its stats live in `rrec["post_repair"]["aggregate"]`; the round
    report must include that row (and its CHAMPION marker) when `cr` won.
    """
    agg = dict(agg or {})
    post = rrec.get("post_repair") if isinstance(rrec, dict) else None
    if not isinstance(post, dict):
        return agg
    if str(post.get("final_champion") or "") != CHAMPION_REPAIRED_ID:
        return agg
    post_agg = post.get("aggregate") if isinstance(post.get("aggregate"), dict) else {}
    stats_in = post_agg.get("stats") if isinstance(post_agg.get("stats"), dict) else {}
    cr_stats = stats_in.get(CHAMPION_REPAIRED_ID)
    if not isinstance(cr_stats, dict):
        return agg
    field = list(agg.get("field") or [])
    if CHAMPION_REPAIRED_ID not in field:
        field.append(CHAMPION_REPAIRED_ID)
    stats = dict(agg.get("stats") or {})
    stats[CHAMPION_REPAIRED_ID] = cr_stats
    agg["field"] = field
    agg["stats"] = stats
    try:
        agg["field_size"] = max(int(agg.get("field_size") or 0), len(field))
    except (TypeError, ValueError):
        agg["field_size"] = len(field)
    return agg


def run_champion_post_repair_chain(ctx: Ctx, r: int, pre_sel: dict,
                                   pre_field: list, pre_agg: dict, *,
                                   cmd: list, timeout: int, retries: int,
                                   retry_backoff: int, retry_backoff_max: int,
                                   judge_cmd: list = None, judge_timeout: int = None,
                                   judge_manual: bool = False, manual: bool = False,
                                   nowait: bool = False, poll: int = 5,
                                   jobs: int = 1) -> tuple:
    """Run champion audit/repair and the optional pre/post panel.

    Returns (ok, final_selection, post_repair_record). A failed audit leaves
    the round undecided; it never silently accepts unaudited bytes.
    """
    pre = str(pre_sel.get("champion"))
    base_block = {"used": False, "applied": False,
                  "pre_champion": pre, "post_champion": None,
                  "final_champion": pre,
                  "audit_mode": champion_audit_of(ctx),
                  "judges_per_side": int(round_post_repair_judges(ctx, r)),
                  "reason": "champion audit off"}
    if champion_audit_of(ctx) == "off":
        return True, dict(pre_sel), base_block
    if manual:
        # The generic write-audit chain has no manual staging mode. Never launch
        # an agent the operator asked to stage; keep the pre-repair champion and
        # record the skipped check instead of hanging or failing the round.
        block = dict(base_block, used=False,
                     reason="champion audit skipped in manual mode")
        return True, dict(pre_sel), block
    try:
        chain = champion_audit_chain(
            ctx, r, pre, cmd=cmd, timeout=timeout, retries=retries,
            retry_backoff=retry_backoff, retry_backoff_max=retry_backoff_max)
    except Exception as exc:                                      # noqa: BLE001
        try:
            recover_stage_incident(
                "RETRY_EXHAUSTED", f"r{r} champion audit", str(exc),
                action="preserve the failed champion audit attempt and leave the "
                       "round pending for an explicit retry",
                effect="the champion package is not audited or pinned; the round "
                       "is not decided",
                outcome="exhausted")
        except Exception:                                         # noqa: BLE001
            pass
        print(f"[run] r{r} champion audit FAILED: {exc}")
        # A failed on-by-default audit is NOT "audit off": record it as an
        # attempted audit with a failure reason so the round/decision record
        # distinguishes the two states (F01).
        return False, dict(pre_sel), dict(
            base_block, used=True,
            reason=f"champion audit failed: {exc}"[:400], error=str(exc))
    post = chain.get("post_champion")
    block = dict(base_block, used=True, post_champion=post,
                 audit_mode=champion_audit_of(ctx),
                 audit_run=rid_champion_audit(r),
                 repair_run=rid_champion_repair(r) if post else None,
                 reason=("no repairable champion defect" if not post
                         else "champion audited and bounded-repaired"))
    if not post:
        block["final_champion"] = pre
        return True, dict(pre_sel), block
    judges = round_post_repair_judges(ctx, r)
    ids = materialize_post_repair_judges(ctx, r, pre, post)
    ctx.save_state()
    print(f"[run] r{r} post-repair judge: {pre} vs {post}, "
          f"{judges} judge(s) per side ({len(ids)} session(s))")
    j_cmd = cmd if judge_cmd is None else judge_cmd
    j_timeout = timeout if judge_timeout is None else judge_timeout
    ok, paused = run_phase(
        ctx, ids, cmd=j_cmd, timeout=j_timeout, jobs=jobs, retries=retries,
        manual=(manual or judge_manual), nowait=nowait, poll=poll,
        label=f"r{r} post-repair judge", retry_backoff=retry_backoff,
        retry_backoff_max=retry_backoff_max)
    if not ok:
        return False, dict(pre_sel), dict(block, error="post-repair judge not complete")
    agg = aggregate_round(ctx, r, [pre, post],
                          judge_kind=POST_REPAIR_JUDGE_KIND,
                          judges_override=judges, base_rep_override=pre)
    # Dedicated pre/post artifacts: the pair-relative rows are a separate table
    # and are never merged into the main round's tables. The final `cr` champion
    # is recorded in the separate post_repair record and the pin/winner.
    try:
        write_round_raw_scores(ctx, r, agg, name=f"round{r}_post_repair_raw_scores.csv")
        write_round_issue_census(ctx, r, agg, name=f"round{r}_post_repair_issue_census.csv")
        write_round_issue_matrix(ctx, r, agg, name=f"round{r}_post_repair_issue_matrix.csv")
        write_round_issue_cumulative(ctx, r, agg,
                                     name=f"round{r}_post_repair_issue_cumulative.csv")
        write_round_defects(ctx, r, agg, name=f"round{r}_post_repair_defects.csv")
        write_round_pairwise_defects(ctx, r, agg,
                                     name_prefix=f"round{r}_post_repair")
    except Exception as e:                                       # noqa: BLE001
        print(f"[run] r{r} WARNING: could not write the post-repair panel artifacts: {e}")
    complete = all((agg.get("stats", {}).get(v) or {}).get("complete")
                   for v in (pre, post))
    if not complete:
        print(f"[run] r{r}: the post-repair panel is incomplete; keeping the "
              f"pre-repair champion and recording a named gap")
        block.update(applied=True, aggregate=agg, final_champion=pre,
                     reason="post-repair panel incomplete")
        return True, dict(pre_sel), block
    sel2, final = _select_post_repair_champion(ctx, r, agg, pre, post)
    block.update(applied=True, aggregate=agg, selection=sel2,
                 final_champion=final, judge_run_ids=list(ids))
    final_sel = dict(pre_sel)
    final_sel["champion"] = final
    final_sel["champion_rep"] = (post if final == post
                                 else (pre_sel.get("champion_rep") or pre))
    final_sel["post_repair_selection"] = sel2
    final_sel["post_repair"] = block
    _census = agg.get("issue_census") or {}
    print(f"[run] r{r} post-repair panel (separate from the main field; pair-relative):")
    for _vid in (pre, post):
        _st = (agg.get("stats") or {}).get(_vid) or {}
        _counts = severity_counts_from_census(_vid, _census) or {}
        print(f"  {_vid}: median={_st.get('median')} mean={_st.get('mean')} "
              f"iqr={_st.get('iqr')} #critical={_counts.get('critical')} "
              f"#major={_counts.get('major')} #minor={_counts.get('minor')} "
              f"burden={burden_int_from_counts(_counts)}")
    print(f"[run] r{r} pre-repair champion {pre} vs post-repair {post}: "
          f"post-repair judge chose {final}")
    return True, final_sel, block


# New run kinds are registered here so retry/selfcheck/signals can handle them.
POSTCHECK_HANDLERS["champion_audit"] = lambda ctx, rec: (True, [], [], None)
POSTCHECK_HANDLERS["champion_repair"] = lambda ctx, rec: (True, [], [], None)
POSTCHECK_HANDLERS[POST_REPAIR_JUDGE_KIND] = postcheck_judge
REBUILD_HANDLERS["champion_audit"] = lambda ctx, rec: None
REBUILD_HANDLERS["champion_repair"] = lambda ctx, rec: None
REBUILD_HANDLERS[POST_REPAIR_JUDGE_KIND] = (
    lambda ctx, rec: materialize_post_repair_judges(
        ctx, int(rec["round"]), str(rec.get("target_id")),
        str((rec.get("post_repair_pair") or [None, CHAMPION_REPAIRED_ID])[1])))
SIGNAL_ALT_DIRS[POST_REPAIR_JUDGE_KIND] = ("judge_review",)
SIGNAL_ALT_DIRS[CHAMPION_AUDIT_KIND] = (CHAMPION_DIR,)
SIGNAL_ALT_DIRS[CHAMPION_REPAIR_KIND] = (CHAMPION_POST_DIR,)
_MARKER_STAGE_ALIASES[POST_REPAIR_JUDGE_KIND] = {
    POST_REPAIR_JUDGE_KIND, "judge"}
_MARKER_STAGE_ALIASES[CHAMPION_AUDIT_KIND] = {CHAMPION_AUDIT_KIND}


# Post-repair judge aliases and canonical review-filtering registration.
SIGNAL_ALT_DIRS["post_repair_judge"] = ("judge_review",)
SIGNAL_ALT_DIRS["review_finding_filtering"] = ("audit",)
_MARKER_STAGE_ALIASES["post_repair_judge"] = {"post_repair_judge", "judge"}
_MARKER_STAGE_ALIASES["review_finding_filtering"] = {
    "review_finding_filtering", "review_audit", "audit"}
STRUCTURED_OUTPUT_JSON["review_finding_filtering"] = (
    "_pipeline_done.json", "audit/audit.json")
STRUCTURED_OUTPUT_JSON["post_repair_judge"] = ("_pipeline_done.json", "scores.json")
REPAIR_PROFILES["review_finding_filtering"] = {
    "errors": (REPAIR_MARKER_PATTERNS + REPAIR_STRUCTURED_PATTERNS
               + (r"^audit/audit\.json ",
                  r"^\d+ frozen finding id\(s\) are neither confirmed nor dropped ",
                  r"^\S+ appears twice in dispositions$",
                  r"^dispositions\[\d+\] ",
                  r"^dispositions name \d+ id\(s\) that are not in the frozen review: ")),
    "scope": "audit/audit.json and audit/AUDIT.md",
    "guard": "every disposition already in the sheet, and the `adds` rows",
}
POSTCHECK_HANDLERS["review_finding_filtering"] = postcheck_audit
STAGE_DELIVERABLES["review_finding_filtering"] = {
    "required": ("audit/audit.json",),
    "expected": ("audit/AUDIT.md", "audit/DISPOSITION_AUDIT.md",
                 "audit/PROBE_AUDIT.md")}


def decision_champion_selection(ctx, r, agg, sel, rrec):
    """Reconcile a stored post-repair champion with the re-derived field winner.

    Returns (selection_for_report, mismatch_or_None). Kept in this part so the
    decider stays below its source-size ceiling.
    """
    pre_champion = str(sel["champion"])
    stored_pre = rrec.get("pre_repair_champion") or rrec.get("champion")
    post_block = rrec.get("post_repair") if isinstance(
        rrec.get("post_repair"), dict) else {}
    final_champion = str(post_block.get("final_champion") or stored_pre or "")
    mismatch = None
    if pre_champion != stored_pre:
        mismatch = (f"recomputed champion {pre_champion!r} != stored champion "
                    f"{stored_pre!r}")
    elif final_champion and rrec.get("champion") != final_champion:
        mismatch = (f"stored post-repair champion {final_champion!r} != stored "
                    f"champion {rrec.get('champion')!r}")
    if mismatch:
        decided_by = rrec.get("pipeline_version")
        if decided_by and decided_by != VERSION:
            mismatch += (f" [the round was decided by pipeline v{decided_by}; this is "
                         f"v{VERSION}, whose eligibility/ranking rules may differ -- "
                         f"re-deciding requires re-running the round, because a later "
                         f"round's inputs were produced from the stored champion]")
    sel = dict(sel)
    sel["pre_repair_champion"] = pre_champion
    if post_block:
        sel["post_repair"] = post_block
        sel["post_repair_selection"] = post_block.get("selection")
    if final_champion:
        sel["champion"] = final_champion
        if post_block.get("final_champion") == post_block.get("post_champion"):
            sel["champion_rep"] = post_block.get("post_champion")
        elif post_block.get("final_champion") == post_block.get("pre_champion"):
            sel["champion_rep"] = (sel.get("champion_rep")
                                   or post_block.get("pre_champion"))
    return sel, mismatch
