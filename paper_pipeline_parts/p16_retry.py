# -*- coding: utf-8 -*-
# Part 16/33 of the pipeline -- executed by the
# loader, in order, in the loader's own module globals. Imports and names
# defined by earlier parts are therefore in scope exactly as they were in
# the single-file source.
from __future__ import annotations

import glob

# =====================================================================
# RETRY COMMAND
# =====================================================================

def dir_size(path: Path) -> int:
    """Bytes used by a directory tree's own regular files (0 when absent).

    A symlink is skipped: `Path.is_file()`/`Path.stat()` FOLLOW it, so a link to
    a huge outside file was counted here while `rmtree_force` unlinks only the
    link, and prune's dry-run/`reclaimed` total reported bytes it never frees
    (F084).
    """
    total = 0
    if path.is_symlink() or not path.is_dir():
        # A symlinked ROOT was followed by is_dir()/rglob, so prune reported
        # outside bytes as reclaimed while rmtree_force only unlinked the link
        # (F118).
        return 0
    for p in path.rglob("*"):
        try:
            if p.is_symlink():
                continue
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            continue
    return total


def cmd_prune(args) -> None:
    """Delete a completed round's SANDBOXES (pins, winners, reports and state stay).

    Every judge session copies the whole field plus the original into its sandbox;
    a three-round run is easily >10 GB. `decide` re-derives a decision from
    state.json (the judge sheets are stored there), so the sandboxes are scratch
    once their round is complete. The per-attempt archives of those rounds
    (`runs/<run>_try<N>_failed/`) go with them -- their RECORDS stay in state.json, so the
    attempt history remains readable -- and this command is dry-run unless
    `--yes` is given.
    """
    ctx = Ctx(Path(args.root).resolve(),
              strict_venue=bool(getattr(args, "strict_venue", False)))
    ctx.load()
    with ctx.lock("prune"):
        _cmd_prune_locked(ctx, args)


def _cmd_prune_locked(ctx: Ctx, args) -> None:
    R = ctx.rounds_count()
    try:
        keep_latest = int(args.keep_latest)
    except (TypeError, ValueError):
        die(f"prune: --keep-latest must be an integer, got {args.keep_latest!r}", code=2)
    if keep_latest < 0:
        # A negative value used to be clamped to 0, which means "keep no
        # completed round". A typo (`-1`) therefore deleted EVERY round's
        # sandboxes and attempt archives without warning.
        die(f"prune: --keep-latest must be 0 or greater, got {keep_latest}", code=2)
    # Count COMPLETED rounds, not configured ones: a root whose later rounds
    # never ran has R > the number of finished rounds, and the old
    # `R - keep_latest + 1` window then named an empty range and pruned the
    # only completed round's sandbox.
    completed = [r for r in range(1, R + 1) if round_is_done(ctx, r)]
    if keep_latest <= 0:
        keep_from, kept_rounds = R + 1, []
    elif len(completed) <= keep_latest:
        keep_from, kept_rounds = 1, completed
    else:
        keep_from, kept_rounds = completed[-keep_latest], completed[-keep_latest:]
    # The journal-facing runs (the feedback/concerns ledger, the response
    # letter, and the scoped revision whose published winner they describe) are
    # what a later `run` re-reads to rebuild `journal_submission/`; they are
    # also small. Deleting them left a completed transfer/resubmit/scoped root
    # that `run` could never finalize again. `decide` needs only state.json.
    keep_ids = set()
    for r in range(1, R + 1):
        rrec = ctx.round_get(r) or {}
        if str(rrec.get("status")) != "done":
            continue
        for rid in (rid_feedback(r), rid_concerns(r), rid_concern_audit(r),
                    rid_concern_repair(r), rid_response_draft(r), rid_response(r),
                    rid_response_audit(r), rid_response_repair(r)):
            if ctx.run(rid) is not None:
                keep_ids.add(rid)
        if rrec.get("scoped") and rrec.get("journal_mode"):
            keep_ids.add(rid_for_fresh(r, revise_vid(1)))
    # A pin names the run that produced its champion (`produced_by_run`).
    # `decide` re-reads that run's sandbox for the revision ledger, the audit
    # verdict, MANUAL_STEPS.md and the repair plan; deleting it made the open
    # author items UNKNOWN and blocked a previously ready package (F099). Keep
    # every pinned producing run, so `--keep-latest 0` is disk reclamation, not
    # evidence loss.
    keep_champion_ids = set()
    for r in range(1, R + 1):
        rrec = ctx.round_get(r) or {}
        if str(rrec.get("status")) != "done":
            continue
        pin = (find_pin(ctx, rrec.get("pin_id"))
               if getattr(ctx, "state", None) else None) or rrec.get("pin") or {}
        rid = pin.get("produced_by_run") if isinstance(pin, dict) else None
        if rid and ctx.run(rid) is not None:
            keep_champion_ids.add(rid)

    evidence_walk_gaps = []

    def has_protected_evidence(sandbox):
        # Only the sandbox's OWN top-level evidence areas are the designated
        # protected copies. Nested copies inside write-audit inputs or a
        # candidate artifact are derived scratch: the canonical copy still
        # lives at the root, so protecting them would make prune retain every
        # write-audited sandbox (and the new champion-audit container).
        # An unreadable subtree can hide such a copy: fail closed and keep it
        # rather than deleting evidence the walk could not see (F17).
        errors = []
        for dirpath, dirnames, _filenames in os.walk(
                str(sandbox), onerror=errors.append):
            for name in dirnames:
                p = Path(dirpath) / name
                if p.is_symlink():
                    continue
                rel = p.relative_to(sandbox)
                if rel == Path(PRISTINE_DIR) / p.name and p.name in EVIDENCE_DIRNAMES:
                    return True
                if rel == Path("feedback") / ORIGINAL_SUBMISSION_DIRNAME:
                    return True
        if errors:
            evidence_walk_gaps.append((str(sandbox), str(
                getattr(errors[0], "filename", None) or errors[0])))
            return True
        return False

    # The accepted template-first stage (`state.template_stage.dir`, normally
    # `template_rewrite/out`) is round 1's working original and is referenced
    # directly by state.json. Pruning its sandbox at `--keep-latest 0` deleted
    # the accepted package and left `template_stage` dangling, so later
    # commands silently fell back to another base (F10). Pin the sandbox that
    # contains the recorded stage directory.
    _template_stage_dir = None
    _template_stage = (getattr(ctx, "state", None) or {}).get("template_stage")
    if isinstance(_template_stage, dict) and _template_stage.get("ok") \
            and str(_template_stage.get("dir") or "").strip():
        _template_stage_dir = contained_under_or_none(
            ctx.root, _template_stage.get("dir"))

    def pins_template_stage(sandbox):
        if _template_stage_dir is None:
            return False
        try:
            sb_resolved = Path(sandbox).resolve()
        except (OSError, RuntimeError):
            sb_resolved = Path(sandbox)
        return (_template_stage_dir == sb_resolved
                or sb_resolved in _template_stage_dir.parents)

    protected = []
    template_protected = []
    missing_archive = []
    targets, skipped_open, archives = [], [], []
    for rec in ctx.runs():
        r = int(rec.get("round") or 0)
        if r == 0:
            # The template-first `conform` stage is registered at round 0
            # (p09_setup): it belongs to setup, not to any completed round.
            # `--keep-latest 0` reclaims it too, while keeping any round keeps
            # it. It used to fail `round_is_done(0)` and be reported as a run
            # of an incomplete round forever (F122).
            if keep_latest > 0:
                continue
            if rec.get("kind") != "template-rewrite" or rec.get("status") != "done":
                skipped_open.append(rec["id"])
                continue
        elif r >= keep_from:
            continue
        elif not round_is_done(ctx, r):
            skipped_open.append(rec["id"])
            continue
        if rec["id"] in keep_ids or rec["id"] in keep_champion_ids:
            continue
        sb = ctx.sandbox_of(rec)
        if ((ctx.round_get(r) or {}).get("review_archive_error")
                and rec.get("kind") in ("guided_review", "cold_start_review", "audit", "concerns")):
            missing_archive.append(sb)
            continue
        if sb.is_dir():
            if pins_template_stage(sb):
                template_protected.append(sb)
            elif has_protected_evidence(sb):
                protected.append(sb)
            else:
                targets.append((rec["id"], r, sb, dir_size(sb)))
        # The renamed failed sandboxes of the same rounds are scratch too -- the
        # attempt RECORDS stay in state.json, so `status` keeps the history.
        # Escape the run id: it is a filename component from state.json, and a
        # metacharacter in it (`*`, `?`, `[...]`) used to make this glob match
        # OTHER runs' attempt archives and delete them as this run's.
        _arch_glob = glob.escape(str(rec["id"]))
        _archives = set(ctx.runs_dir.glob(f"{_arch_glob}_try*_failed"))
        # `move_failed_sandbox` uses unique_path on collision, producing
        # `..._failed-2`; the plain `_failed` glob never matched those, so they
        # survived while state marked the run's attempts pruned.
        _archives |= set(ctx.runs_dir.glob(f"{_arch_glob}_try*_failed-[0-9]*"))
        for arch in sorted(_archives):
            if arch.is_dir() and not arch.is_symlink():
                if pins_template_stage(arch):
                    template_protected.append(arch)
                elif has_protected_evidence(arch):
                    protected.append(arch)
                else:
                    archives.append((rec["id"], r, arch, dir_size(arch)))
    # `<root>/_cache/evidence/` is a persistent, content-addressed cache. It is
    # never referenced by a run, so prune used to leave every corpus/config
    # variation's full work/+artifacts/ tree behind forever (F30). A cache is
    # disposable by contract: `--yes` clears it (the next seed rebuilds), and a
    # dry run reports it like any other target.
    cache_entries = []
    try:
        _cache_root = Path(ctx.root) / EVIDENCE_CACHE_REL
        if _cache_root.is_dir() and not _cache_root.is_symlink():
            for _entry in sorted(_cache_root.iterdir()):
                if _entry.is_dir() and not _entry.is_symlink():
                    cache_entries.append((_entry, dir_size(_entry)))
    except OSError:
        cache_entries = []
    total = (sum(t[3] for t in targets) + sum(t[3] for t in archives)
             + sum(size for _p, size in cache_entries))
    print(f"[prune] root: {ctx.root}")
    if not kept_rounds:
        # `--keep-latest 0` is legal ("keep no completed round").
        _keep = (f"keeping NO completed round's sandbox (--keep-latest {args.keep_latest})")
    else:
        _keep = (f"keeping sandboxes of the last {len(kept_rounds)} completed round(s) "
                 f"(round(s) {', '.join(str(r) for r in kept_rounds)})")
    print(f"[prune] {_keep}; pins, published winners, reports, state.json, the "
          f"redlines/ and tracking/ copies and the persistent pdfs/ tree are never touched")
    if keep_ids:
        print(f"[prune] {len(keep_ids)} journal-stage sandbox(es) are kept: a completed root "
              f"re-reads them to rebuild journal_submission/")
    if keep_champion_ids:
        print(f"[prune] {len(keep_champion_ids)} champion-producing sandbox(es) are kept: "
              f"`decide` re-reads their revision ledger/audit/MANUAL_STEPS to reconstruct "
              f"the author's open items")
    if skipped_open:
        print(f"[prune] {len(skipped_open)} run(s) belong to rounds that are not complete and "
              f"are never pruned: {', '.join(skipped_open[:6])}"
              + ("..." if len(skipped_open) > 6 else ""))
    for path in protected:
        print(f"[prune] kept {path}: contains a protected evidence copy")
    for path in template_protected:
        print(f"[prune] kept {path}: contains the recorded template-first stage")
    for path, why in evidence_walk_gaps:
        print(f"[prune] kept {path}: protected-evidence walk could not read {why}")
    for path in missing_archive:
        print(f"[prune] kept {path}: review evidence was not fully archived")
    if cache_entries:
        print(f"[prune] evidence cache:         {len(cache_entries)} entries, "
              f"{sum(size for _p, size in cache_entries) / 1e9:.2f} GB (always disposable)")
    if not targets and not archives and not cache_entries:
        print("[prune] nothing to prune.")
        return
    print(f"[prune] {len(targets)} sandbox(es) + {len(archives)} attempt archive(s)"
          + (f" + {len(cache_entries)} evidence-cache entr(y/ies)" if cache_entries else "")
          + f", {total / 1e9:.2f} GB:")
    for rid, r, sb, size in sorted(targets, key=lambda t: nat_key(t[0]))[:40]:
        print(f"  round {r}  {rid:<26} {size / 1e6:8.1f} MB  {sb}")
    if len(targets) > 40:
        print(f"  ... and {len(targets) - 40} more")
    for rid, r, arch, size in sorted(archives, key=lambda t: nat_key(t[0]))[:20]:
        print(f"  round {r}  {rid:<26} {size / 1e6:8.1f} MB  {arch}  (failed attempts)")
    if len(archives) > 20:
        print(f"  ... and {len(archives) - 20} more attempt archives")
    if not args.yes:
        print("[prune] DRY RUN: nothing was deleted. Re-run with --yes to reclaim the space "
              "above. (`decide` keeps working: judge sheets live in state.json, the attempt "
              "history stays readable from state.json's attempts_log, and the pinned "
              "champion-producing sandboxes above are never pruned. The evidence cache is "
              "always disposable: a cleared entry is rebuilt by the next seed.)")
        return
    freed = 0
    failed = []
    removed_sandboxes = 0
    archive_seen, archive_failed = set(), set()
    try:
        freed = 0
        failed = []
        removed_sandboxes = 0
        for rid, _r, sb, size in targets:
            rec = ctx.run(rid)
            # `Ctx.load` does not validate run members: a string/list here is a
            # malformed record, not a reason to crash AFTER the sandbox has been
            # removed and before state is saved (F02).
            quality = (rec or {}).get("write_quality")
            if not isinstance(quality, dict):
                quality = {}
            if rec and rec.get("kind") == "revise" and quality.get("status") == "done":
                quality_error = required_writer_problem(ctx, rec)
                if quality_error:
                    failed.append(str(sb))
                    print(f"[prune] kept {sb}: {quality_error}")
                    continue
                # Preserve the orchestrator's accepted audit record before deleting
                # scratch. A later decide can replay it without accepting an
                # unaudited/missing artifact or invalidating legitimate pruning.
                archived = ctx.reports_dir / "write_quality" / f"{rid}.json"
                write_json_atomic(archived, quality)
                rec["write_quality_pruned"] = quality.get("artifact_digest")
            elif rec and rec.get("kind") in WRITE_ARTIFACTS:
                # Every audited writer's accepted receipt is archived before its
                # sandbox is reclaimed, not only a revise arm's (F16). Validate
                # the exact receipt first; a non-done or stale audit keeps the
                # sandbox so the evidence is never destroyed.
                _key = WRITE_AUDIT_CONFIG_KEYS.get(rec.get("kind"))
                _needs_audit = (
                    not write_audit_off_value(rec.get("write_audit"))
                    if rec.get("write_audit") is not None
                    else write_audit_policy(ctx, None, _key) != "off")
                if quality or _needs_audit:
                    if quality.get("status") != "done":
                        failed.append(str(sb))
                        print(f"[prune] kept {sb}: no done write_quality receipt to archive")
                        continue
                    quality_error = required_writer_problem(ctx, rec)
                    if quality_error:
                        failed.append(str(sb))
                        print(f"[prune] kept {sb}: {quality_error}")
                        continue
                    archived = ctx.reports_dir / "write_quality" / f"{rid}.json"
                    write_json_atomic(archived, quality)
                    rec["write_quality_pruned"] = quality.get("artifact_digest")
            elif rec and rec.get("kind") == "revise":
                # The linear arm has no generic write_quality record: its independent
                # check is the chain's verification run. Archive that verdict so a
                # later decide can replay the pruning without a missing artifact.
                rnd = int(rec.get("round") or 0)
                _m, _n = round_counts(ctx, rnd)
                # `repair_verify` lives on the verify run, not on the repair run:
                # reading it from `rid_for_fresh(..., v)` always archived null and
                # dropped the verifier's rows/warnings from the replay.
                chain = {}
                for v in round_repaired_ids(_m, _n):
                    _match = re.match(r"a(\d+)r\b", str(v))
                    _j = int(_match.group(1)) - 1 if _match else 0
                    chain[v] = {
                        "repair": (ctx.run(rid_for_fresh(rnd, v)) or {}).get("repair_verify"),
                        "verify": (ctx.run(rid_repair_verify(rnd, _j)) or {}).get(
                            "repair_verify"),
                    }
                # The linear branch of `required_writer_problem` is empty for ANY
                # existing sandbox, so prune used to archive a synthetic "done"
                # record for an arm whose mandatory audit never completed. Require
                # the terminal audit here before the archive can stand in for the
                # removed bytes -- unless the chain is DISABLED at setup, where no
                # audit run exists and the arm's own done record is the evidence.
                _audits_ok = True
                if revision_chain_enabled(ctx):
                    for v in round_repaired_ids(_m, _n):
                        _match = re.match(r"a(\d+)r\b", str(v))
                        _j = int(_match.group(1)) - 1 if _match else 0
                        if (ctx.run(rid_revision_audit(rnd, _j)) or {}).get(
                                "status") != "done":
                            _audits_ok = False
                            break
                if _audits_ok and not required_writer_problem(ctx, rec):
                    archived = ctx.reports_dir / "write_quality" / f"{rid}.json"
                    write_json_atomic(archived, {
                        "status": "done", "role": "revise", "linear_chain": chain,
                        "audit_status": "done",
                        "artifact_digest": rec.get("corpus_digest")})
                    rec["write_quality_pruned"] = rec.get("corpus_digest")
            if rmtree_force(sb, ignore_errors=True):
                freed += size
                removed_sandboxes += 1
                quality_index = ctx.runs_dir / ".write-quality"
                if quality_index.is_dir() and not quality_index.is_symlink():
                    for qfile in quality_index.glob(
                            f"{glob.escape(str(rid))}_write-*.json"):
                        qfile.unlink(missing_ok=True)
                print(f"[prune] removed {sb} ({rid})")
            else:
                if rec:
                    rec.pop("write_quality_pruned", None)
                failed.append(str(sb))
                print(f"[prune] FAILED to remove {sb} ({rid}); it still exists")
        quality_index = ctx.runs_dir / ".write-quality"
        if quality_index.is_dir() and not quality_index.is_symlink():
            try:
                quality_index.rmdir()          # only succeeds when empty
            except OSError:
                pass
        for rid, _r, arch, size in archives:
            archive_seen.add(rid)
            if rmtree_force(arch, ignore_errors=True):
                freed += size
                print(f"[prune] removed {arch} ({rid}, attempt archives)")
            else:
                archive_failed.add(rid)
                failed.append(str(arch))
                print(f"[prune] FAILED to remove {arch} ({rid}, attempt archives); it still exists")
        for _entry, _size in cache_entries:
            if rmtree_force(_entry, ignore_errors=True):
                freed += _size
                print(f"[prune] removed {_entry} (evidence cache)")
            else:
                failed.append(str(_entry))
                print(f"[prune] FAILED to remove {_entry} (evidence cache); it still exists")
        # Only a run whose archives are ALL gone may claim its attempts were pruned.
        pruned_runs = archive_seen - archive_failed
        for rec in ctx.runs():
            if rec.get("id") not in pruned_runs:
                continue
            # `attempts_log` is schema-accepted as ANY JSON value: a scalar
            # raised TypeError here, AFTER the archives were deleted and before
            # the state was saved, so the deleted bytes were lost from
            # state.json. Normalize the container and skip non-dict members.
            history = rec.get("attempts_log")
            history = history if isinstance(history, list) else []
            for entry in history:
                if not isinstance(entry, dict):
                    continue        # malformed member: no archive claim to update
                if entry.get("archived"):
                    entry["archive_pruned"] = True
    finally:
        # Persist the deletion even if a later record cannot be updated: the
        # bytes are gone, so the state must not keep claiming they exist.
        try:
            ctx.log("pruned", detail=f"{removed_sandboxes} sandbox(es), {freed / 1e9:.2f} GB")
        finally:
            ctx.save_state()
    print(f"[prune] reclaimed ~{freed / 1e9:.2f} GB")
    if failed:
        print(f"[prune] {len(failed)} target(s) could NOT be removed; the reclaimed total "
              f"counts only successful deletions", file=sys.stderr)
        sys.exit(1)


# `retry --runs`: the SAME selection grammar as `run --only`.
#
def _order_retry_targets(ctx: Ctx, targets: list) -> list:
    """Reset selected upstream runs before their dependents."""
    by_id = {str(rec["id"]): rec for rec in targets}
    plans = {
        r: ({} if int(r) <= 0 else
            {entry["id"]: entry["deps"] for entry in round_run_plan(ctx, int(r))})
        for r in {int(rec["round"]) for rec in targets}
    }
    ordered = []
    visiting, visited = set(), set()

    def visit(rid):
        if rid in visited:
            return
        if rid in visiting:
            die(f"retry: selected runs have a dependency cycle at {rid!r}", code=2)
        visiting.add(rid)
        rec = by_id[rid]
        planned = plans[int(rec["round"])].get(rid, ())
        for dep in dict.fromkeys([*planned, *upstream_deps(rec, ctx)]):
            if dep in by_id:
                visit(dep)
        visiting.remove(rid)
        visited.add(rid)
        ordered.append(rec)

    # Visit in the selection's own (round-plan) order, not an id sort: the
    # selected targets already come base-first/plan-order and the judge wave
    # last, so a stable visit keeps the documented dependency order while still
    # pulling every dependency in before its dependent. Sorting by id put the
    # optional post-revise chain runs (recorded after the judge wave by
    # `retry_targets_for_selection`) at the end of a whole-round reset.
    for rid in by_id:
        visit(rid)
    return ordered


def _judge_selection_for_retry(ctx: Ctx, r: int, spec: str):
    """{(version, judge index)} a judge selector names in round `r`; None = every.

    `spec` is an `--only` judge selector (`wsent1_j1`, `1_judge_i1_j1`, ...) as
    `OnlySpec.judge_spec_for()` renders it. Unlike the run loop's tolerant
    `judge_selection`, a selector that names NO session of this round is a hard
    error here ("" -- no selector at all -- is the only way to say "every
    session"): `retry` must never reset MORE sessions than the operator named,
    and an empty set would otherwise read as "the whole panel".
    """
    spec = str(spec or "").strip()
    if not spec:
        return None
    try:
        triples = parse_judges_enabled(spec, config_rounds(ctx),
                                       lambda rr: judgeable_ids(ctx, rr),
                                       lambda rr: round_judges(ctx, rr))
    except ValueError as e:
        die(f"--runs: {e}", code=2)
    picked = {(str(v), int(k)) for rr, v, k in triples if int(rr) == int(r)}
    if not picked:
        where = (f"`agents --root {shlex.quote(str(ctx.root))}`"
                 if getattr(ctx, "root", None) else "`agents`")
        die(f"--runs: the judge selection {spec!r} names no judge session of round {r} "
            f"(that round judges {', '.join(judgeable_ids(ctx, r)) or 'no version'}); run {where} "
            f"to see the judge sessions that exist", code=2)
    return picked


def retry_targets_for_selection(ctx: Ctx, only) -> tuple:
    """(run records, notes) the `--only`-grammar selection names for `retry`.

    One selection, evaluated per round with the SAME predicates the run loop
    uses (`OnlySpec.entry_selected`, `stage_selected`, `judge_spec_for`):

      * a bare round (`1`, `1-2`) or `all` selects every planned session of the
        round, its a1 base and its judge wave;
      * a stage class (`review`, `1:feedback`) selects that stage's sessions;
      * a session token (`r1_wsent1`, `wstruct1`) selects that one session;
      * a judge item (`1:judge`, `1:judge_wsent1_j1`, `judge_<token>_j<k>`) selects
        the judge records it names (`resolve_judge_run_ids` has already turned a
        judge RUN ID into its selector when this runs).

    Records that do not exist yet are reported in `notes` -- never invented:
    `retry` resets what exists, it does not start what has not run.
    """
    targets, notes, seen = [], [], set()

    def add(rec) -> None:
        if rec is None or rec.get("id") in seen:
            return
        seen.add(rec.get("id"))
        targets.append(rec)

    # `conform` is the template-first stage registered at round 0 (see
    # `_template_stage_attempts`), not a stage of a round plan. `run --only
    # conform` drives it, so `retry --runs conform` must reset it too instead of
    # claiming the round plans no such stage (F083).
    def _names_conform() -> bool:
        if getattr(only, "all_stages", False):
            return True
        if "conform" in getattr(only, "stages", set()):
            return True
        return any("conform" in (set(v) if v else set())
                   for v in getattr(only, "pairs", {}).values())

    if _names_conform():
        template_rec = ctx.run(TEMPLATE_REWRITE_DIRNAME)
        if template_rec is None:
            notes.append(f"{TEMPLATE_REWRITE_DIRNAME}: the conform stage has no run "
                         f"record yet (nothing to reset)")
        else:
            add(template_rec)

    # The journal response/audit/repair runs are FINALIZATION stages, not plan
    # entries. `run --only response` drives them, so `retry --runs response`
    # must reset them instead of reporting "this round plans no response stage"
    # (F044). Only an EXPLICIT naming selects them, exactly like `run`.
    _final_r = journal_finalization_round(ctx)
    for _stage, _rid in ((("response", rid_response(_final_r)),
                          ("response_audit", rid_response_audit(_final_r)),
                          ("response_repair", rid_response_repair(_final_r)))
                         if journal_needs_response(ctx) else ()):
        if not (getattr(only, "all_stages", False)
                or only_names_explicit_stage(only, _stage)):
            continue
        rec = ctx.run(_rid)
        if rec is None:
            notes.append(f"{_rid}: the {_stage} stage has no run record yet "
                         f"(nothing to reset)")
        else:
            add(rec)

    for r in range(1, ctx.rounds_count() + 1):
        if not only.covers_round(r):
            continue
        planned = round_run_plan(ctx, r)
        whole_round = (only.all_stages or int(r) in getattr(only, "rounds_in_full", set())
                       or (int(r) in getattr(only, "pairs", {}) and not only.pairs[int(r)]))
        if whole_round:
            # A round in full (`1`, `1-2`, `all`, `2:all`) includes its base, like
            # `run --only 1` materializes it.
            add(ctx.run(rid_a1(r)))
        planned_stages = {plan_stage_of(e) for e in planned}
        _champ_stages = {"champion_audit", "champion_repair", "post_repair_judge"}
        for _cstage in sorted(_champ_stages - planned_stages):
            if not only.stage_selected(r, _cstage):
                continue
            _found = [rec for rec in ctx.runs(round_no=r)
                      if rec.get("kind") == _cstage]
            if not _found:
                notes.append(f"r{r}: {_cstage} has no run record yet (nothing to reset)")
        for stage in sorted(only.classes_for(r) - planned_stages - {"judge", "conform"}
                            - _champ_stages):
            # A stage the ROOT's plan does not have (a journal-mode stage on a
            # `continue` root, a stage the round's counts switch off): name it,
            # so an empty selection is never a silent no-op.
            notes.append(f"r{r}: this round plans no {stage!r} stage (nothing to reset for it)")
        for entry in planned:
            if not only.entry_selected(r, entry):
                continue
            rec = ctx.run(entry["id"])
            if rec is None:
                notes.append(f"r{r}: {entry['id']} is selected but has no run record yet "
                             f"(nothing to reset)")
            else:
                add(rec)
        # Champion audit/repair records are driven after the round plan; reset
        # them after their upstream plan entries and before the judge wave.
        for _crec in ctx.runs(round_no=r):
            if _crec.get("kind") not in _champ_stages:
                continue
            if not (whole_round or only.entry_selected(
                    r, {"id": _crec.get("id"), "stage": _crec.get("kind")})):
                continue
            add(_crec)
        # The judge wave is not a plan entry: it is materialized per session.
        if not only.stage_selected(r, "judge"):
            continue
        spec = only.judge_spec_for(r)
        picked = _judge_selection_for_retry(ctx, r, spec)
        found = 0
        for rec in ctx.runs(kind="judge", round_no=r):
            if picked and (str(rec.get("target_id")),
                           int(rec.get("judge_index") or 0)) not in picked:
                continue
            add(rec)
            found += 1
        if not found:
            notes.append(f"r{r}: the judge selection {spec or '(the whole configured panel)'} "
                         f"matches no judge run of this root (nothing to reset)")
    return _order_retry_targets(ctx, targets), notes


def cmd_retry(args) -> None:
    ctx = Ctx(Path(args.root).resolve(),
              strict_venue=bool(getattr(args, "strict_venue", False)))
    ctx.load(allow_legacy_pristine=True)
    # `retry` re-runs a stage's postcheck, and every postcheck measures the
    # package: the declared document roles must be installed here too, or a
    # retried stage measures the documents the name heuristics picked instead of
    # the ones the operator declared.
    install_document_roles(ctx)
    refuse_broken_document_roles(ctx, "retry")
    with ctx.lock("retry"):
        _cmd_retry_locked(ctx, args)


def _cmd_retry_locked(ctx: Ctx, args) -> None:
    # A pre-rename root is migrated once here too: `retry` re-enters stages that
    # read the evidence areas, so the layout must be settled before them.
    ensure_root_layout_for_command(ctx, "retry")
    # The author-provided instruction is READ-ONLY: the writing commands verify its
    # recorded digest and refuse a changed copy. `run`/`decide` already call
    # this; `retry` re-enters stages that read the same overrides, so it does too.
    ensure_guideline_for_command(ctx, "retry")
    given = [name for name, on in (("--run", getattr(args, "run", None) is not None),
                                   ("--runs", getattr(args, "runs", None) is not None),
                                   ("--all-failed", bool(getattr(args, "all_failed", False))))
             if on]
    if len(given) > 1:
        die(f"specify ONE of --run <ID>, --runs <SELECTION> or --all-failed (got "
            f"{', '.join(given)})", code=2)
    if args.run:
        try:
            quality_selection = _find_quality_selection(ctx, args.run)
        except (OSError, ValueError, TypeError) as exc:
            die(str(exc), code=2)
        if quality_selection is not None:
            sb, _chain, stage = quality_selection
            _reset_quality_selection(sb / WRITE_QUALITY_DIR, stage)
            # The bare `run --only` targeted DEFAULTS["root"], not the root this
            # retry just reset (F45).
            print(f"[retry] reset {args.run}. Next: python {Path(sys.argv[0]).name} "
                  f"run --root {shlex.quote(str(ctx.root))} --only {args.run}")
            return
        rec = ctx.run(args.run)
        if rec is None:
            die(f"unknown run id: {args.run}", code=2)
        targets = [rec]
    elif getattr(args, "runs", None) is not None:
        # `--runs` takes the SAME selection grammar as `run --only` (rounds,
        # stages, ROUND:STAGE, single sessions, judge selectors and judge run
        # ids), so the operator can reset exactly the part of the pipeline an
        # equivalent `run --only` invocation would have driven.
        only = parse_only_spec(args.runs, flag="--runs")
        if only is None or not only:
            die("--runs: the selection names nothing; pass rounds, stages or sessions "
                "(e.g. `--runs 1:review,1:feedback`; the grammar is the one documented for "
                "`run --only`)", code=2)
        only.validate(ctx.rounds_count(), flag="--runs")
        resolve_judge_run_ids(ctx, only, label="[retry]", flag="--runs")
        validate_only_selectors(ctx, only, flag="--runs")
        targets, notes = retry_targets_for_selection(ctx, only)
        print(f"[retry] selection: {only.label()} -- {only.describe()}")
        _ids = [str(rec["id"]) for rec in targets]
        # A completed round now carries the three linear post-revise chain runs
        # per revise arm, so a whole-round selection can exceed the old 12-id
        # display cap and hide the judge tail (`retry --runs 1` must still show
        # the base first and the judges last). Keep a cap, but one that fits a
        # normal round.
        print(f"[retry] runs ({len(_ids)}): " + ", ".join(_ids[:24])
              + (f" ... (+{len(_ids) - 24} more)" if len(_ids) > 24 else ""))
        for note in notes:
            print(f"[retry] note: {note}")
        if not targets:
            print(f"[retry] --runs {only.label()!r} selects no existing run of this root "
                  f"(nothing was reset).")
            return
    elif args.all_failed:
        targets = [r for r in ctx.runs() if r["status"] in ("failed", "stale")]
        if not targets:
            print("No failed or stale runs to reset.")
            return
        targets = _order_retry_targets(ctx, targets)
    else:
        die("specify --run <ID>, --runs <SELECTION> or --all-failed", code=2)

    # 1. Invalidate first and PERSIST it, before anything can fail. Invalidating
    #    a completed round archives its published winner and drops its pins; if
    #    the process died before save_state() the on-disk filesystem and
    #    state.json would disagree, which `run` then reports as a broken chain.
    seen_rounds = set()
    for rec in targets:
        if int(rec["round"]) > 0 and round_is_done(ctx, rec["round"]) \
                and rec["round"] not in seen_rounds:
            seen_rounds.add(rec["round"])
            touched = invalidate_from_round(ctx, rec["round"],
                                            f"operator reset {rec['id']}")
            print(f"[retry] round {rec['round']} and every later round were invalidated "
                  f"({len(touched)} run(s) marked stale); pinned directories stay on disk but are "
                  f"dropped from state so the chain is rebuilt.")
    ctx.save_state()

    # 2. Reset the bookkeeping of every target. A target whose sandbox needs its
    #    upstream output (revise/integrate/judge) is only REMATERIALIZED here when
    #    that upstream is still done; otherwise it stays stale and the staging
    #    loop rebuilds it, in dependency order, as soon as its upstream re-runs.
    rebuild_failures = []
    for rec in targets:
        reset_run_record(rec)
        # Persist the reset BEFORE the sandbox is rebuilt/moved: a
        # KeyboardInterrupt or SIGKILL during materialization used to leave
        # state.json with the old status while the live sandbox was already
        # moved to the failed archive (F107).
        ctx.save_state()
        blocked = unmet_deps(ctx, rec)
        if blocked:
            rec["status"] = "stale"
            rec["stale_reason"] = f"operator reset {rec['id']}"
            ctx.log("retry-reset-pending", rec["id"])
            # PERSIST the reset before claiming it: an in-memory mutation that
            # is never saved leaves state.json reporting the old failed attempt.
            ctx.save_state()
            print(f"[retry] {rec['id']}: reset; sandbox left for the staging loop "
                  f"(upstream not done yet: {', '.join(blocked)})")
            continue
        try:
            rebuild_sandbox(ctx, rec)
        except DepsNotMet as e:            # defensive: same condition, race-free
            rec["status"] = "stale"
            rec["stale_reason"] = f"operator reset {rec['id']}"
            print(f"[retry] {rec['id']}: reset; sandbox left for the staging loop ({e})")
            ctx.save_state()
            continue
        except Exception as e:             # noqa: BLE001 -- materializers can fail any way
            # `rebuild_sandbox` may already have MOVED the old sandbox to
            # runs/<id>_try<N>_failed/. Letting the exception propagate as a raw
            # traceback left state.json pointing at the now-missing live sandbox
            # and the archive unreported. Persist a coherent stale record and
            # surface a clean error instead.
            rec["status"] = "stale"
            rec["stale_reason"] = f"operator reset {rec['id']}: rebuild failed: {e}"
            rec["last_error"] = f"{type(e).__name__}: {e}"
            ctx.log("retry-rebuild-failed", rec["id"], str(e)[:200])
            ctx.save_state()
            _history = rec.get("attempts_log")
            _history = _history if isinstance(_history, list) else []
            archive = next((entry.get("archive") for entry in reversed(_history)
                            if isinstance(entry, dict) and entry.get("archive")), None)
            print(f"[retry] {rec['id']}: reset, but its sandbox could not be rebuilt "
                  f"({type(e).__name__}: {e}); state saved"
                  + (f"; the previous attempt is kept at {archive}/" if archive else "")
                  + ". The staging loop will rebuild it when its inputs are available.",
                  file=sys.stderr)
            rebuild_failures.append(rec["id"])
            continue
        if rec.get("kind") != "a1":
            rec["status"] = "pending"       # a1 is done by materialization itself
        ctx.log("retry-reset", rec["id"])
        print(f"[retry] reset {rec['id']} (sandbox rebuilt from current upstream content)")
        ctx.save_state()
    if rebuild_failures:
        die(f"retry: {len(rebuild_failures)} reset run(s) could not be rebuilt yet: "
            f"{', '.join(rebuild_failures)}; state.json records them as stale (see last_error)")
    print(f"[retry] next: python {Path(sys.argv[0]).name} run --root "
          f"{shlex.quote(str(ctx.root))}")
