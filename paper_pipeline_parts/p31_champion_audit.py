# -*- coding: utf-8 -*-
# Part 31/33 of the pipeline -- executed by the loader, in order, in the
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


class ChampionAuditBlocked(ValueError):
    """A champion audit completed and left only author work (terminal)."""


def champion_code_digest() -> str:
    """Digest of the pipeline bundle running this champion audit attempt.

    A terminal blocked record is only authoritative for the code that produced
    it: after `sync-code` replaces the frozen bundle the record is stale and
    the champion must be re-audited rather than short-circuiting on the old
    terminal verdict (F04).
    """
    try:
        ident = pipeline_identity()
        modules = ident.get("modules") or {}
        payload = json.dumps({
            "version": ident.get("version"),
            "sha256": ident.get("sha256"),
            "modules": modules,
        }, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
    except Exception:                                             # noqa: BLE001
        return ""


def _clear_champion_attempt_fields(rec: dict) -> None:
    """Drop per-attempt champion fields before a fresh attempt (F12/F52)."""
    for key in ("blocked_author_work", "blocked_author_kind",
                "author_work_advisory", "repair_regression",
                "champion_audit_result", "champion_post_champion",
                "champion_post_changed", "champion_post_run",
                "champion_post_digest", "champion_withheld",
                "write_quality"):
        rec.pop(key, None)
    rec["status"] = "pending"
    rec["last_error"] = None
    rec["postcheck"] = None
    rec["finished"] = None
    rec["last_duration"] = None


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
    bump_attempt(rec)
    bump_stage_attempt(rec)
    _started = utcnow()
    rec.update(status="done", started=rec.get("started") or _started,
               finished=utcnow(), last_duration=0.0, corpus_digest=digest,
               content_fingerprint=fp, corpus_rule_version=BOOKKEEPING_RULE_VERSION,
               source_id=CHAMPION_REPAIRED_ID,
               repair_package=f"runs/{rid}/{CHAMPION_POST_DIR}",
               champion_audit_run=rid_champion_audit(r),
               last_error=None)
    write_text_atomic(sb / "_pipeline_done.json",
                      json.dumps({"stage": CHAMPION_REPAIR_KIND, "run_id": rid,
                                  "round": int(r), "status": "complete",
                                  "error": None}, indent=2) + "\n")
    rec["postcheck"] = {"ok": True, "errors": [], "warnings": [],
                        "checked_at": utcnow()}
    record_attempt(ctx, rec, True, [], [], source="champion-repair")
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
    current_code = champion_code_digest()
    if (rec and rec.get("status") == "failed"
            and rec.get("blocked_author_work")
            and rec.get("blocked_author_kind") == "author_only"
            and rec.get("champion_pre") == pre_champion
            and rec.get("champion_pre_digest") == current_pre_digest
            and rec.get("pipeline_code_digest") == current_code):
        # A completed champion audit that left only author work is terminal for
        # the code that produced it: the scheduler must not relaunch the same
        # audit against the same champion on the next invocation. A record made
        # by an older bundle is stale after sync-code and gets a fresh audit.
        raise ChampionAuditBlocked(str(rec.get("last_error") or
                                       "blocked author work"))
    if (rec and rec.get("status") == "failed"
            and rec.get("blocked_author_work")
            and (rec.get("pipeline_code_digest") != current_code
                 or rec.get("blocked_author_kind") != "author_only")):
        print(f"[run] r{r} champion audit: the recorded terminal block is stale or "
              f"not a true author-only block; re-auditing the champion")
        rec.pop("blocked_author_work", None)
        rec.pop("author_work_advisory", None)
        rec.pop("blocked_author_kind", None)
    if (rec and rec.get("status") == "done"
            and rec.get("champion_pre") == pre_champion
            and rec.get("champion_pre_digest") == current_pre_digest
            and rec.get("pipeline_code_digest") == current_code):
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
    # Reconcile lifetime attempt accounting from the archived history before
    # spending a fresh attempt (F16), so a migrated/older record does not
    # restart at attempt 1 or report null timings.
    _history = rec.get("attempts_log") if isinstance(rec.get("attempts_log"), list) else []
    if not rec.get("attempts") and _history:
        rec["attempts"] = len(_history)
    if not rec.get("stage_attempts") and _history:
        rec["stage_attempts"] = len(_history)
    _done = 0
    try:
        _done = int(rec.get("attempts_done") or 0)
    except (TypeError, ValueError, OverflowError):
        _done = 0
    _seen = len(_history)
    for _entry in _history:
        if not isinstance(_entry, dict):
            continue
        try:
            _n = int(_entry.get("attempt") or 0)
        except (TypeError, ValueError, OverflowError):
            continue
        if _n > _seen:
            _seen = _n
    if _seen > _done:
        rec["attempts_done"] = _seen
    if not rec.get("started") and (rec.get("created") or _history):
        _moved = next((str(e.get("moved_at") or "") for e in _history
                       if isinstance(e, dict) and e.get("moved_at")), "")
        rec["started"] = rec.get("created") or _moved or None
    if rec.get("last_duration") is None:
        _wq = rec.get("write_quality") if isinstance(rec.get("write_quality"), dict) else {}
        _durs = [float(s.get("duration") or 0.0)
                 for s in (_wq.get("sessions") or []) if isinstance(s, dict)]
        if _durs:
            rec["last_duration"] = round(sum(_durs), 1)
    if sb.exists():
        # A partial/previous attempt is not a valid input tree. Archive it the
        # same way the ordinary retry path does; the new audit starts fresh.
        try:
            move_failed_sandbox(ctx, rec) if rec.get("status") == "failed" else None
        except Exception:
            pass
        if sb.exists():
            rmtree_force(sb, ignore_errors=True)
    _clear_champion_attempt_fields(rec)
    rec["champion_pre"] = pre_champion
    rec["champion_pre_digest"] = current_pre_digest
    rec["pipeline_code_digest"] = current_code
    rec["write_retry_policy"] = write_retry_policy(
        DEFAULTS["retries"] if retries is None else retries,
        DEFAULTS["retry_backoff"] if retry_backoff is None else retry_backoff,
        DEFAULTS["retry_backoff_max"] if retry_backoff_max is None else retry_backoff_max)
    _attempt_started = utcnow()
    rec["started"] = rec.get("started") or _attempt_started
    rec["last_attempt_started"] = _attempt_started
    bump_attempt(rec)
    bump_stage_attempt(rec)
    _t0 = time.time()
    try:
        _stage_champion_inputs(ctx, r, pre_champion, sb)
        write_text_atomic(sb / "CHAMPION_AUDIT_PROMPT.md",
                          "CHAMPION AUDIT\n\nAudit the selected champion package and "
                          "report a bounded repair plan.\n")
        pre_artifact_digest = _write_owned_digest(sb / CHAMPION_DIR)
        result = audit_write_output(sb, rec, cmd, timeout,
                                    output_rel=CHAMPION_DIR, repair=True, ctx=ctx)
        rec["write_quality"] = result
        if isinstance(result, dict) and result.get("author_work_advisory"):
            rec["author_work_advisory"] = list(result["author_work_advisory"])
        if isinstance(result, dict) and result.get("withheld_candidate"):
            rec["champion_withheld"] = {
                "reason": str(result.get("withheld_reason") or
                              "repaired candidate withheld")[:600],
                "candidate_kept": pre_champion,
                "advisory_ids": [str(item.get("id") or item.get("issue") or "?")
                                 for item in
                                 (result.get("author_work_advisory") or [])
                                 if isinstance(item, dict)][:40],
            }
        if isinstance(result, dict) and result.get("status") == "blocked":
            _blocked = result.get("blocked_author_work")
            if isinstance(_blocked, list) and _blocked:
                rec["blocked_author_work"] = list(_blocked)
                rec["blocked_author_kind"] = "author_only"
            raise ChampionAuditBlocked(str(result.get("error") or "blocked author work"))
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
            status="done", finished=utcnow(), last_error=None,
            pipeline_code_digest=current_code,
            last_duration=round(time.time() - _t0, 1),
            postcheck={"ok": True, "errors": [], "warnings": [],
                       "checked_at": utcnow()},
            champion_post_champion=(CHAMPION_REPAIRED_ID if changed else None),
            champion_post_changed=bool(changed),
            champion_post_run=(rid_champion_repair(r) if changed else None),
            champion_post_digest=(post_rec.get("corpus_digest") if post_rec else None),
        )
        write_text_atomic(sb / "_pipeline_done.json",
                          json.dumps({"stage": CHAMPION_AUDIT_KIND, "run_id": rid,
                                      "round": int(r), "status": "complete",
                                      "error": None}, indent=2) + "\n")
        record_attempt(ctx, rec, True, [], [], source="champion-audit")
        ctx.save_state()
        return {"rid": rid, "used": True,
                "post_champion": (CHAMPION_REPAIRED_ID if changed else None),
                "reused": False, "sandbox": f"runs/{rid}"}
    except Exception as exc:
        rec.update(status="failed", finished=utcnow(),
                   pipeline_code_digest=current_code,
                   last_duration=round(time.time() - _t0, 1),
                   last_error=str(exc),
                   postcheck={"ok": False, "errors": [str(exc)], "warnings": [],
                              "checked_at": utcnow()})
        record_attempt(ctx, rec, False, [str(exc)], [], source="champion-audit")
        ctx.save_state()
        raise


def materialize_post_repair_judges(ctx: Ctx, r: int,
                                   pre_vid: str,
                                   post_vid: str = CHAMPION_REPAIRED_ID, *,
                                   pair_key: str = None,
                                   judges: int = None,
                                   token_namespace: str = None) -> list:
    """Create the blinded pre/post pair judge sessions.

    The champion audit uses pair_key "champion" (the historical default). The
    rewrite, integrate and conform audits pass their own stable key and get
    report-only pair panels; every session is bound to the pair by
    `audit_pair_key`, so several pairs in one round never share a sheet.
    """
    pair_key = str(pair_key or "champion")
    if judges is None:
        judges = (round_post_repair_judges(ctx, r) if pair_key == "champion"
                  else round_judges(ctx, r))
    if token_namespace is None:
        token_namespace = ("post_repair" if pair_key == "champion"
                           else f"audit_pair|{pair_key}")
    field = [pre_vid, post_vid]
    out = []
    for vid in field:
        other = post_vid if vid == pre_vid else pre_vid
        token = judge_token_for(ctx, r, f"{token_namespace}|{vid}")
        view_stamp = time.time()
        for j in range(1, judges + 1):
            rid = rid_post_repair_judge(r, token, j)
            sb = ctx.runs_dir / rid
            existing = ctx.run(rid)
            if existing is not None and sb.is_dir() and (sb / "PROMPT.md").is_file():
                saved_field = ((existing.get("field_digests") or [{}])[0]
                               .get("digest") if existing.get("field_digests") else None)
                _existing_key = str(existing.get("audit_pair_key") or
                                    ("champion" if existing.get("post_repair") else ""))
                same_view = (
                    existing.get("target_digest") == recorded_version_digest(ctx, r, vid)
                    and saved_field == recorded_version_digest(ctx, r, other)
                    and _existing_key == pair_key)
                if same_view and not hash_checks_skipped():
                    _seed = f"{judge_salt_of(ctx)}|{token}|{j}"
                    try:
                        if judge_view_digest(sb / "target") != expected_view_digest(
                                ctx, r, vid, f"{_seed}|target"):
                            same_view = False
                        else:
                            for _label, _other in (
                                    existing.get("label_map") or {}).items():
                                if judge_view_digest(sb / "field" / _label) != \
                                        expected_view_digest(
                                            ctx, r, _other,
                                            f"{_seed}|{_label}"):
                                    same_view = False
                                    break
                    except Exception:                         # noqa: BLE001
                        same_view = False
                # A post-repair judge session is bound to the prompt/config/code
                # that produced it, exactly like the main judge panel: after
                # sync-code (or a prompt-builder change) an old session must not
                # keep judging with its stale prompt (F27/R02).
                try:
                    _lm_existing = existing.get("label_map") or {}
                    _labels_existing = list(_lm_existing) or [
                        sample_labels(r, f"{token_namespace}|{vid}", j, 1,
                                      salt=judge_salt_of(ctx))[0]]
                    _seed_existing = f"{judge_salt_of(ctx)}|{token}|{j}"
                    _expected_prompt = judge_prompt(
                        sb, rid, r, token, j, judges, _labels_existing,
                        field_first=False,
                        caption_limit=caption_limit_of(ctx),
                        zotero=zotero_mode_of(ctx),
                        venue=venue_profile_of(ctx),
                        dedup_mode=dedup_mode_of(ctx),
                        author_to_complete=author_to_complete_mode_of(ctx),
                        venue_norm=venue_norm_for(ctx),
                        execution_profile=execution_profile_of(ctx),
                        judge_view_note=judge_view_omission_note(
                            ctx, r, vid, j,
                            {_labels_existing[0]: other},
                            seed=_seed_existing))
                    _expected_prompt_sha = hashlib.sha256(
                        _expected_prompt.encode("utf-8")).hexdigest()
                except Exception:                             # noqa: BLE001
                    _expected_prompt_sha = ""
                _cur_code = (champion_code_digest()
                             if "champion_code_digest" in globals() else "")
                _prompt_changed = bool(
                    existing.get("contract") != JUDGE_CONTRACT_VERSION
                    or existing.get("prompt_contract") != JUDGE_CONTRACT_VERSION
                    or not existing.get("prompt_sha256")
                    or (_expected_prompt_sha
                        and existing.get("prompt_sha256") != _expected_prompt_sha)
                    or (_cur_code
                        and existing.get("pipeline_code_digest") != _cur_code))
                if _prompt_changed:
                    same_view = False
                if same_view:
                    out.append(rid)
                    continue
                # The pre/post champion bytes or prompt/config/code changed:
                # never let a done sheet from the old bytes survive as this
                # pair's judgment.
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
            label = sample_labels(r, f"{token_namespace}|{vid}", j, 1,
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
                               field_ids=[other],
                               post_repair=(pair_key == "champion"),
                               audit_pair_key=pair_key,
                               post_repair_pair=[pre_vid, post_vid],
                               judge_target_token=token,
                               contract=JUDGE_CONTRACT_VERSION)
            rec["target_digest"] = recorded_version_digest(ctx, r, vid)
            rec["field_digests"] = [{"id": other,
                                     "digest": recorded_version_digest(ctx, r, other)}]
            rec["corpus_rule_version"] = BOOKKEEPING_RULE_VERSION
            try:
                rec["prompt_sha256"] = hashlib.sha256(
                    (sb / "PROMPT.md").read_bytes()).hexdigest()
                rec["prompt_contract"] = JUDGE_CONTRACT_VERSION
                rec["pipeline_code_digest"] = champion_code_digest()
            except OSError:
                pass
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
    sel = dict(sel)
    sel["trace"] = pair_relative_base_trace(sel.get("trace"), r)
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


_CHAMPION_AUDIT_MEMBER_HEADER = [
    "member", "burden", "median", "mean", "IQR", "digest", "n/expected",
    "vs_orig", "vs_base", "severity totals crit/maj/min", "writing*",
    "hand-off", "note",
]


def _champion_audit_member_row(ctx: Ctx, r: int, vid: str, st: dict,
                               census: dict, rank_row: dict, note: str, *,
                               stat_id: str = None) -> list:
    """One row of the champion-audit pre/post member table (report-only)."""
    st = st if isinstance(st, dict) else {}
    rank_row = rank_row if isinstance(rank_row, dict) else {}
    stat_id = stat_id or vid
    counts = severity_counts_from_census(stat_id, census) or {}
    if counts:
        severity = "/".join(str(int(counts.get(sev) or 0))
                            for sev in ("critical", "major", "minor"))
        burden = burden_int_from_counts(counts)
    else:
        severity = "-"
        burden = None
    # The pair's base is the pre-repair champion; that must not redirect a
    # version's own writing count to the round's base review. Resolve the
    # reported count from the version's producing run, then the round's base
    # review only for the actual A1 row.
    writing = rank_row.get("writing_remaining")
    if _missing_count(writing):
        if is_fresh_vid(vid):
            writing = candidate_tiebreak_inputs(ctx, r, vid)[1]
        if _missing_count(writing) and vid == A1_ID:
            writing = round_writing_remaining(ctx, r)
    return [
        vid,
        f"{burden}" if burden is not None else "-",
        f"{st['median']:g}" if st.get("median") is not None else "-",
        f"{st['mean']:.2f}" if st.get("mean") is not None else "-",
        f"{st['iqr']:g}" if st.get("iqr") is not None else "-",
        (str(st.get("digest") or "")[:12] or "-"),
        (f"{st['n']}/{st['expected_n']}"
         if st.get("n") is not None and st.get("expected_n") is not None else "-"),
        f"{st['vs_original']:g}" if st.get("vs_original") is not None else "-",
        f"{st['vs_base']:g}" if st.get("vs_base") is not None else "-",
        severity,
        _count_cell(writing),
        f"{st.get('author_placeholders') or 0}",
        note,
    ]


def _champion_audit_member_table(ctx: Ctx, r: int, pre: str, post: str,
                                 agg: dict, selection: dict, final: str, *,
                                 pre_agg: dict = None,
                                 pre_sel: dict = None) -> list:
    """Rows for the champion-audit pre/post member table (never ranked).

    An accepted repair yields the two pair-relative rows (pre-repair champion
    and post-repair champion). When a repaired candidate is withheld, the
    pre-repair champion is shown alone from the main field aggregate so the log
    states what the audit kept. This is diagnostic output only: it is never
    read by selection, pinning, ranking or the decision.
    """
    rows = [list(_CHAMPION_AUDIT_MEMBER_HEADER)]
    if post and isinstance(agg, dict):
        stats = agg.get("stats") if isinstance(agg.get("stats"), dict) else {}
        census = (agg.get("issue_census")
                  if isinstance(agg.get("issue_census"), dict) else {})
        ranking = (selection or {}).get("ranking") if isinstance(selection, dict) else []
        rank_by_id = {str(row.get("id")): row for row in (ranking or [])
                      if isinstance(row, dict)}
        for vid, label in ((pre, "pre-repair"), (post, "post-repair")):
            note = f"{label} champion"
            if vid == final:
                note = f"CHAMPION ({label})"
            rows.append(_champion_audit_member_row(
                ctx, r, vid, stats.get(vid) or {}, census,
                rank_by_id.get(vid) or {}, note))
        return rows
    if pre and isinstance(pre_agg, dict):
        stats = (pre_agg.get("stats")
                 if isinstance(pre_agg.get("stats"), dict) else {})
        census = (pre_agg.get("issue_census")
                  if isinstance(pre_agg.get("issue_census"), dict) else {})
        ranking = (pre_sel or {}).get("ranking") if isinstance(pre_sel, dict) else []
        rank_by_id = {str(row.get("id")): row for row in (ranking or [])
                      if isinstance(row, dict)}
        rank_row = rank_by_id.get(pre) or {}
        stat_id = pre
        rep = str(rank_row.get("rep") or "")
        if pre not in stats and rep and rep in stats:
            stat_id = rep
        rows.append(_champion_audit_member_row(
            ctx, r, pre, stats.get(stat_id) or {}, census,
            rank_row, "CHAMPION (pre-repair)", stat_id=stat_id))
    return rows


def _print_champion_audit_member_table(r: int, rows: list, *,
                                       withheld: bool = False) -> None:
    """Print the member table; reporting failures must never fail the chain."""
    if not rows or len(rows) <= 1:
        return
    try:
        if withheld:
            print(f"[run] r{r} champion audit pre-repair member row "
                  f"(post-repair candidate withheld):")
        else:
            print(f"[run] r{r} champion audit pre/post member table "
                  f"(pair-relative; separate from the main field; "
                  f"vs_base = vs pre-repair champion):")
        print(_tbl(rows[1:], rows[0]))
    except Exception as exc:                                      # noqa: BLE001
        print(f"[run] r{r} WARNING: could not render the champion audit "
              f"member table: {exc}")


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
    except ChampionAuditBlocked as exc:
        _blocked_ids = [str(item.get("id") or item.get("issue") or "?")
                        for item in ((ctx.run(rid_champion_audit(r)) or {})
                                     .get("blocked_author_work") or [])
                        if isinstance(item, dict)]
        _detail = str(exc) + (" [blocked ids: " + ", ".join(_blocked_ids[:20]) + "]"
                              if _blocked_ids else "")
        try:
            recover_stage_incident(
                "BLOCKED_AUTHOR_WORK", f"r{r} champion audit", _detail,
                action="preserve the completed champion audit and leave its author-work "
                       "blocked state for the author; do not relaunch the same audit",
                effect="the champion package is not audited or pinned; the round "
                       "stays pending for author work",
                outcome="degraded")
        except Exception:                                         # noqa: BLE001
            pass
        print(f"[run] r{r} champion audit BLOCKED: author work required: {exc}")
        return False, dict(pre_sel), dict(
            base_block, used=True, blocked=True,
            reason=f"champion audit blocked: {exc}"[:400], error=str(exc))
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
    _audit_rec = ctx.run(rid_champion_audit(r)) or {}
    _block_adv = (_audit_rec.get("author_work_advisory")
                  if isinstance(_audit_rec.get("author_work_advisory"), list) else [])
    _block_withheld = _audit_rec.get("champion_withheld")
    block = dict(base_block, used=True, post_champion=post,
                 audit_mode=champion_audit_of(ctx),
                 audit_run=rid_champion_audit(r),
                 repair_run=rid_champion_repair(r) if post else None,
                 reason=("no repairable champion defect" if not post
                         else "champion audited and bounded-repaired"))
    if _block_withheld:
        block["withheld"] = _block_withheld
        block["reason"] = str(_block_withheld.get("reason")
                              or "repaired champion candidate withheld")[:400]
    if _block_adv:
        block["author_work_advisory"] = list(_block_adv)
    _ca = _audit_rec.get("champion_audit_result")
    _repairs = _ca.get("repairs") if isinstance(_ca, dict) else None
    _repair_note = (f"repairs {_repairs}; "
                    if is_int(_repairs) and _repairs >= 0 else "")
    if not post:
        print(f"[run] r{r} champion audit: {_repair_note}"
              f"no accepted post-repair candidate ({block.get('reason')}); "
              f"pre-repair champion {pre} remains")
        if _block_withheld:
            try:
                _rows = _champion_audit_member_table(
                    ctx, r, pre, None, None, None, pre,
                    pre_agg=pre_agg, pre_sel=pre_sel)
            except Exception as exc:                              # noqa: BLE001
                _rows = []
                print(f"[run] r{r} WARNING: could not build the champion audit "
                      f"member table: {exc}")
            _print_champion_audit_member_table(r, _rows, withheld=True)
        block["final_champion"] = pre
        return True, dict(pre_sel), block
    print(f"[run] r{r} champion audit: {_repair_note}"
          f"post-repair candidate {post}")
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
                          judges_override=judges, base_rep_override=pre,
                          pair_key="champion")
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
    try:
        _rows = _champion_audit_member_table(
            ctx, r, pre, post, agg, sel2, final)
    except Exception as exc:                                      # noqa: BLE001
        _rows = []
        print(f"[run] r{r} WARNING: could not build the champion audit "
              f"member table: {exc}")
    _print_champion_audit_member_table(r, _rows)
    print(f"[run] r{r} pre-repair champion {pre} vs post-repair {post}: "
          f"post-repair judge chose {final}")
    return True, final_sel, block


def _champion_marker_problem(sb: Path, rec: dict, stage: str) -> str:
    """Describe why the stage's completion marker is missing/invalid, or ''."""
    path = sb / MARKER_FILE
    if not path.is_file() or path.is_symlink():
        return f"{MARKER_FILE} is missing"
    try:
        data = read_json(path, revive=False, lenient=True)
    except (OSError, ValueError) as exc:
        return f"{MARKER_FILE} does not parse ({exc})"
    if not isinstance(data, dict) or not data:
        return f"{MARKER_FILE} is not a JSON object"
    if data.get("stage") not in (None, stage):
        return f"{MARKER_FILE} names stage {data.get('stage')!r}, expected {stage!r}"
    if data.get("run_id") not in (None, rec.get("id")):
        return f"{MARKER_FILE} names run_id {data.get('run_id')!r}, expected {rec.get('id')!r}"
    if str(data.get("status") or "").lower() not in ("complete", "done"):
        return f"{MARKER_FILE} status is {data.get('status')!r}, not complete"
    return ""


def postcheck_champion_audit(ctx: Ctx, rec: dict):
    """Validate the champion audit's owned deliverable and chain receipts."""
    sb = ctx.sandbox_of(rec)
    errs, warns = [], []
    if not (sb / "CHAMPION_AUDIT_PROMPT.md").is_file():
        errs.append("CHAMPION_AUDIT_PROMPT.md is missing")
    pkg = sb / CHAMPION_DIR
    if not pkg.is_dir() or pkg.is_symlink() or not any(
            p.is_file() for p in pkg.rglob("*") if not p.is_symlink()):
        errs.append(f"{CHAMPION_DIR}/ is missing or carries no deliverable file")
    marker_problem = _champion_marker_problem(sb, rec, CHAMPION_AUDIT_KIND)
    if marker_problem:
        errs.append(marker_problem)
    result = rec.get("write_quality") if isinstance(rec.get("write_quality"), dict) else {}
    if not result:
        errs.append("write_quality receipt is missing or empty")
    elif result.get("status") != "done":
        errs.append(f"write_quality status is {result.get('status')!r}, not done")
    elif result.get("role") != CHAMPION_AUDIT_KIND:
        errs.append(f"write_quality role is {result.get('role')!r}, "
                    f"expected {CHAMPION_AUDIT_KIND!r}")
    elif not str(result.get("artifact_digest") or "") \
            or not str(result.get("audited_digest") or ""):
        errs.append("write_quality receipt carries no artifact/audited digest")
    else:
        if not _write_receipt_authentic(result, sb):
            errs.append("write_quality receipt is not an authenticated audit receipt "
                        "(missing or invalid MAC)")
        _actual_digest = ""
        try:
            if pkg.is_dir() and not pkg.is_symlink():
                _actual_digest = _write_owned_digest(pkg)
        except (OSError, ValueError, TypeError):
            _actual_digest = ""
        if not _actual_digest or str(result.get("artifact_digest") or "") != _actual_digest:
            errs.append("write_quality receipt artifact digest does not match the "
                        "champion bytes")
    _adv = rec.get("author_work_advisory")
    if isinstance(_adv, list) and _adv:
        _ids = ", ".join(str(item.get("id") or item.get("issue") or "?")
                         for item in _adv[:8] if isinstance(item, dict))
        warns.append(f"the champion audit carried {len(_adv)} author-work "
                     f"advisory item(s) (full list in the run record / "
                     f"write_quality/RESULT.json): {_ids}"
                     + (f", +{len(_adv) - 8} more" if len(_adv) > 8 else ""))
    _wh = rec.get("champion_withheld")
    if isinstance(_wh, dict) and _wh:
        warns.append("the repaired champion candidate was withheld and the pre-repair "
                     "champion is kept: "
                     + str(_wh.get("reason") or "author advisory")[:400])
    if rec.get("champion_post_champion") == CHAMPION_REPAIRED_ID:
        post = _champion_repair_record(ctx, int(rec.get("round") or 0))
        if not post or post.get("status") != "done":
            errs.append(f"champion repair receipt {rid_champion_repair(int(rec.get('round') or 0))!r} "
                        "is missing or not done")
    return (not errs), errs, warns, None


def postcheck_champion_repair(ctx: Ctx, rec: dict):
    """Validate the baked champion repair package and its audit receipt."""
    sb = ctx.sandbox_of(rec)
    errs, warns = [], []
    pkg = sb / CHAMPION_POST_DIR
    if not pkg.is_dir() or pkg.is_symlink() or not any(
            p.is_file() for p in pkg.rglob("*") if not p.is_symlink()):
        errs.append(f"{CHAMPION_POST_DIR}/ is missing or carries no deliverable file")
    marker_problem = _champion_marker_problem(sb, rec, CHAMPION_REPAIR_KIND)
    if marker_problem:
        errs.append(marker_problem)
    audit_rid = rec.get("champion_audit_run") or rid_champion_audit(
        int(rec.get("round") or 0))
    audit_rec = ctx.run(audit_rid) if hasattr(ctx, "run") else None
    if not audit_rec or audit_rec.get("status") != "done":
        errs.append(f"champion audit receipt {audit_rid!r} is missing or not done")
    elif audit_rec.get("champion_post_champion") != CHAMPION_REPAIRED_ID:
        errs.append(f"champion audit receipt {audit_rid!r} does not record a repaired package")
    else:
        _wq = audit_rec.get("write_quality")
        if not isinstance(_wq, dict) or _wq.get("status") != "done" \
                or _wq.get("role") != CHAMPION_AUDIT_KIND:
            errs.append(f"champion audit receipt {audit_rid!r} carries no accepted "
                        f"write_quality receipt (status done, role {CHAMPION_AUDIT_KIND})")
        if pkg.is_dir() and not pkg.is_symlink():
            try:
                _pkg_digest = manifest_digest(manifest_for_sources(
                    [(pkg, "", CORPUS_EXCLUDE_TOP)], owner_root=ctx.root))
            except Exception as _exc:                              # noqa: BLE001
                _pkg_digest = None
                errs.append(f"{CHAMPION_POST_DIR}/ could not be hashed: "
                            f"{type(_exc).__name__}: {_exc}")
            _want = str(audit_rec.get("champion_post_digest") or "")
            if not _want:
                errs.append(f"champion audit receipt {audit_rid!r} records no "
                            f"repaired-package digest (champion_post_digest)")
            elif _pkg_digest and _pkg_digest != _want:
                errs.append(f"{CHAMPION_POST_DIR}/ bytes do NOT match the champion audit "
                            f"receipt's repaired-package digest ({_pkg_digest[:12]} != "
                            f"{_want[:12]}); the published package was modified after the "
                            f"audit accepted it")
            _recd_as = str(rec.get("corpus_digest") or "")
            if _recd_as and _pkg_digest and _recd_as != _pkg_digest:
                errs.append(f"repair record corpus_digest ({_recd_as[:12]}) does not match "
                            f"{CHAMPION_POST_DIR}/ ({_pkg_digest[:12]})")
    return (not errs), errs, warns, None


def rebuild_champion_audit(ctx: Ctx, rec: dict):
    """Re-stage a champion audit sandbox from its recorded pre-repair champion."""
    r = int(rec.get("round") or 0)
    pre = str(rec.get("champion_pre") or "")
    if not pre:
        rrec = ctx.round_rec(r) if hasattr(ctx, "round_rec") else {}
        pre = str((rrec or {}).get("pre_repair_champion")
                  or (rrec or {}).get("champion") or "")
    if not pre:
        raise RuntimeError("the champion audit record names no pre-repair champion "
                           "to re-stage")
    sb = ctx.sandbox_of(rec)
    _stage_champion_inputs(ctx, r, pre, sb)
    write_text_atomic(sb / "CHAMPION_AUDIT_PROMPT.md",
                      "CHAMPION AUDIT\n\nAudit the selected champion package and "
                      "report a bounded repair plan.\n")


def rebuild_champion_repair(ctx: Ctx, rec: dict):
    """Re-stage a champion repair sandbox from the accepted audit package."""
    r = int(rec.get("round") or 0)
    audit_rid = rec.get("champion_audit_run") or rid_champion_audit(r)
    audit_rec = ctx.run(audit_rid) if hasattr(ctx, "run") else None
    if not audit_rec or audit_rec.get("status") != "done":
        raise DepsNotMet(f"champion repair needs {audit_rid!r} done "
                         f"(it is {(audit_rec or {}).get('status', 'missing')})")
    src = ctx.sandbox_of(audit_rec) / CHAMPION_DIR
    if not src.is_dir():
        raise RuntimeError(f"the audited champion package {src} is missing")
    sb = ctx.sandbox_of(rec)
    pkg = sb / CHAMPION_POST_DIR
    if pkg.exists() or pkg.is_symlink():
        rmtree_force(pkg)
    safe_mkdir(pkg.parent)
    shutil.copytree(src, pkg, symlinks=True)


def run_selected_champion_stages(ctx: Ctx, r: int, selected: list, *,
                                 cmd: list, timeout: int, jobs: int = 1,
                                 retries: int = None, manual: bool = False,
                                 nowait: bool = False, poll: int = 5,
                                 judge_cmd: list = None,
                                 judge_timeout: int = None,
                                 judge_manual: bool = None,
                                 retry_backoff: int = None,
                                 retry_backoff_max: int = None) -> bool:
    """Run explicitly selected champion stages for one round (Rule 13).

    The champion stages are downstream of the judged field and are normally
    driven inline by the round decision. `run --only champion_audit` (or the
    repair / post-repair judge stage) must also run each one on its own, so
    this adapter derives the field, reuses the recorded pre-repair champion,
    and drives just the selected stage(s) without deciding/pinning the round.
    """
    if manual:
        print(f"[run] r{r}: champion stages need an agent command; manual staging "
              f"is not supported for {', '.join(selected)}")
        return False
    selected = [str(s) for s in selected if str(s)]
    if not selected:
        return False
    rrec = ctx.round_rec(r) or {}
    field, _dropped = build_field(ctx, r)
    field_ids = [str(e.get("id")) for e in field]
    if not field_ids:
        print(f"[run] r{r}: the champion stages need a judged field; none exists yet")
        return False
    # The field includes the pristine original and earlier rounds' pins; they
    # are not round-local fresh ids and rid_for_fresh cannot map them. Check
    # only this round's produced runs, exactly like the judge-wave gate does.
    missing = [rid_for_fresh(r, v) for v in round_produced_ids(ctx, r)
               if (ctx.run(rid_for_fresh(r, v)) or {}).get("status") != "done"]
    if missing:
        print(f"[run] r{r}: the champion stages need the whole field done; still missing: "
              + ", ".join(missing[:6]))
        return False
    agg = aggregate_round(ctx, r, field_ids)
    gaps = [vid for vid in field_ids
            if not (agg.get("stats", {}).get(vid) or {}).get("complete")]
    if gaps:
        print(f"[run] r{r}: the champion stages need a complete judge panel; incomplete: "
              + ", ".join(gaps[:6]))
        return False
    pre_sel = select_champion(ctx, r, agg)
    pre = str(rrec.get("pre_repair_champion") or pre_sel.get("champion") or "")
    if not pre:
        print(f"[run] r{r}: the champion stages have no pre-repair champion to start from")
        return False
    # Keep the round's own pre-repair champion when a single stage is re-run.
    if "champion_audit" in selected:
        try:
            chain = champion_audit_chain(
                ctx, r, pre, cmd=cmd, timeout=timeout,
                retries=DEFAULTS["retries"] if retries is None else retries,
                retry_backoff=(DEFAULTS["retry_backoff"]
                               if retry_backoff is None else retry_backoff),
                retry_backoff_max=(DEFAULTS["retry_backoff_max"]
                                   if retry_backoff_max is None else retry_backoff_max))
        except ChampionAuditBlocked as exc:
            try:
                recover_stage_incident(
                    "BLOCKED_AUTHOR_WORK", f"r{r} champion audit", str(exc),
                    action="preserve the completed champion audit and leave its "
                           "author-work blocked state for the author",
                    effect="the champion package is not audited or pinned; the "
                           "round stays pending for author work",
                    outcome="degraded")
            except Exception:                                     # noqa: BLE001
                pass
            print(f"[run] r{r} champion audit BLOCKED: author work required: {exc}")
            ctx.save_state()
            return False
        except Exception as exc:                                  # noqa: BLE001
            try:
                recover_stage_incident(
                    "RETRY_EXHAUSTED", f"r{r} champion audit", str(exc),
                    action="preserve the failed champion audit attempt and leave "
                           "the round pending for an explicit retry",
                    effect="the champion package is not audited or pinned; the "
                           "round is not decided",
                    outcome="exhausted")
            except Exception:                                     # noqa: BLE001
                pass
            print(f"[run] r{r} champion audit FAILED: {exc}")
            ctx.save_state()
            return False
        print(f"[run] r{r} champion audit complete: post_champion="
              f"{chain.get('post_champion') or 'none'}")
    if "champion_repair" in selected:
        audit_rec = ctx.run(rid_champion_audit(r)) or {}
        if audit_rec.get("status") != "done":
            print(f"[run] r{r}: champion repair needs the champion audit done "
                  f"({rid_champion_audit(r)} is {audit_rec.get('status', 'missing')})")
            return False
        if audit_rec.get("champion_post_champion") == CHAMPION_REPAIRED_ID:
            post = ctx.run(rid_champion_repair(r))
            if not post or post.get("status") != "done":
                audit_sb = ctx.runs_dir / rid_champion_audit(r)
                _publish_champion_repair(ctx, r, audit_sb, audit_rec)
                print(f"[run] r{r} champion repair re-published from the accepted audit")
        else:
            print(f"[run] r{r}: the champion audit recorded no repaired package; "
                  f"nothing to repair")
    if "post_repair_judge" in selected:
        # The report-only rewrite/integrate/conform pairs use the same judge
        # stage; when the operator asks for `--only post_repair_judge`, drive
        # them too (the champion pair is not the only pair in the round).
        try:
            _panels, _gaps = run_audit_pair_panels(
                ctx, r, cmd=cmd, timeout=timeout, jobs=jobs,
                retries=DEFAULTS["retries"] if retries is None else retries,
                manual=manual, nowait=nowait, poll=poll,
                judge_cmd=judge_cmd, judge_timeout=judge_timeout,
                judge_manual=judge_manual,
                retry_backoff=(DEFAULTS["retry_backoff"]
                               if retry_backoff is None else retry_backoff),
                retry_backoff_max=(DEFAULTS["retry_backoff_max"]
                                   if retry_backoff_max is None else retry_backoff_max))
            if _panels:
                rrec = ctx.round_rec(r)
                _existing_panels = rrec.get("audit_panels")
                _merged = (dict(_existing_panels)
                           if isinstance(_existing_panels, dict) else {})
                _merged.update(_panels)
                rrec["audit_panels"] = _merged
                print(f"[run] r{r} audit pair panels: "
                      + ", ".join(sorted(_panels)))
            if _gaps:
                rrec = ctx.round_rec(r)
                rrec["audit_pair_gaps"] = list(_gaps)
                print(f"[run] r{r} audit pair panel gap(s): "
                      + "; ".join(str(g.get("pair") or "?") + ": "
                                  + str(g.get("reason") or "") for g in _gaps[:6]))
            else:
                rrec = ctx.round_rec(r)
                rrec.pop("audit_pair_gaps", None)
        except Exception as exc:                                  # noqa: BLE001
            print(f"[run] r{r} WARNING: audit pair panels could not run: {exc}")
    if "post_repair_judge" in selected:
        audit_rec = ctx.run(rid_champion_audit(r)) or {}
        if audit_rec.get("champion_post_champion") != CHAMPION_REPAIRED_ID:
            print(f"[run] r{r}: post-repair judge needs an accepted repaired champion")
            return False
        post = ctx.run(rid_champion_repair(r)) or {}
        if post.get("status") != "done":
            print(f"[run] r{r}: post-repair judge needs the champion repair done "
                  f"({rid_champion_repair(r)} is {post.get('status', 'missing')})")
            return False
        ids = materialize_post_repair_judges(ctx, r, pre, CHAMPION_REPAIRED_ID)
        j_cmd = cmd if judge_cmd is None else judge_cmd
        j_timeout = timeout if judge_timeout is None else judge_timeout
        ok, paused = run_phase(
            ctx, ids, cmd=j_cmd, timeout=j_timeout, jobs=jobs,
            retries=DEFAULTS["retries"] if retries is None else retries,
            manual=(manual or bool(judge_manual)), nowait=nowait, poll=poll,
            label=f"r{r} post-repair judge",
            retry_backoff=(DEFAULTS["retry_backoff"]
                           if retry_backoff is None else retry_backoff),
            retry_backoff_max=(DEFAULTS["retry_backoff_max"]
                               if retry_backoff_max is None else retry_backoff_max))
        print(f"[run] r{r} post-repair judge wave: "
              f"{'complete' if ok else 'incomplete'}"
              + (" (paused for manual work)" if paused else ""))
    ctx.save_state()
    return True


# New run kinds are registered here so retry/selfcheck/signals can handle them.
POSTCHECK_HANDLERS["champion_audit"] = postcheck_champion_audit
POSTCHECK_HANDLERS["champion_repair"] = postcheck_champion_repair
POSTCHECK_HANDLERS[POST_REPAIR_JUDGE_KIND] = postcheck_judge
REBUILD_HANDLERS["champion_audit"] = rebuild_champion_audit
REBUILD_HANDLERS["champion_repair"] = rebuild_champion_repair
REBUILD_HANDLERS[POST_REPAIR_JUDGE_KIND] = (
    lambda ctx, rec: materialize_post_repair_judges(
        ctx, int(rec["round"]),
        str((rec.get("post_repair_pair") or [rec.get("target_id"), CHAMPION_REPAIRED_ID])[0]),
        str((rec.get("post_repair_pair") or [rec.get("target_id"), CHAMPION_REPAIRED_ID])[1]),
        pair_key=str(rec.get("audit_pair_key") or "champion")))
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
    if post_block:
        _wh = post_block.get("withheld")
        if isinstance(_wh, dict) and _wh:
            post_block = dict(post_block)
            _wh_reason = str(_wh.get("reason") or "").strip()
            _reason = _wh_reason or "repaired champion candidate withheld"
            # A stored legacy record can carry the no-defect reason beside a
            # withheld candidate (contradictory). Normalize it in the decision
            # view and in the stored round record.
            if not post_block.get("reason") or post_block.get("reason") != _reason:
                post_block["reason"] = _reason[:400]
            if isinstance(rrec, dict):
                rrec["post_repair"] = post_block
    final_champion = str(post_block.get("final_champion") or stored_pre or "")
    mismatch = None
    if pre_champion != stored_pre:
        mismatch = (f"recomputed champion {pre_champion!r} != stored champion "
                    f"{stored_pre!r}")
    elif final_champion and rrec.get("champion") != final_champion:
        mismatch = (f"stored post-repair champion {final_champion!r} != stored "
                    f"champion {rrec.get('champion')!r}")
    if mismatch is None and post_block.get("applied"):
        _agg = post_block.get("aggregate")
        _pre_id = str(post_block.get("pre_champion") or stored_pre or "")
        _post_id = str(post_block.get("post_champion") or CHAMPION_REPAIRED_ID)
        if (isinstance(_agg, dict) and _agg.get("stats")
                and _pre_id and _post_id):
            try:
                _sel_re, _final_re = _select_post_repair_champion(
                    ctx, r, _agg, _pre_id, _post_id)
                _stored_sel_final = str(
                    (post_block.get("selection") or {}).get("champion") or "")
                if _final_re != final_champion:
                    mismatch = (
                        f"re-derived post-repair champion {_final_re!r} != stored "
                        f"final_champion {final_champion!r}")
                elif (_stored_sel_final
                      and _stored_sel_final != _final_re):
                    mismatch = (
                        f"re-derived post-repair champion {_final_re!r} != stored "
                        f"selection champion {_stored_sel_final!r}")
            except Exception as _exc:                              # noqa: BLE001
                mismatch = (f"post-repair champion could not be re-derived: "
                            f"{type(_exc).__name__}: {_exc}")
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
