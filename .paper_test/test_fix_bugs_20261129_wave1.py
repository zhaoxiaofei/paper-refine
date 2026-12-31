#!/usr/bin/env python3
"""Regression checks for the 2026-11-29 fix-bugs wave 1 (verified findings F01-F52).

Each check names the verified finding it guards and calls the function under
test on a tiny hermetic root under tempfile.mkdtemp(). The chain/selector
checks exercise the linear post-revise chain (review_audit -> revision_audit ->
revision_repair -> repair_verify) and the policies whose matchers/patterns were
over-accepting.

Run:  python3 .paper_test/test_fix_bugs_20261129_wave1.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("pp_wave1129", ROOT / "paper_refine_pipeline.py")
pp = importlib.util.module_from_spec(spec)
sys.modules["pp_wave1129"] = pp
spec.loader.exec_module(pp)

FAILS = []
TMPDIRS = []
IS_ROOT = hasattr(os, "geteuid") and os.geteuid() == 0


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix):
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def cli(*args):
    return subprocess.run([sys.executable, str(ROOT / "paper_refine_pipeline.py"), *map(str, args)],
                          capture_output=True, text=True, timeout=300)


# ---------------------------------------------------------------------------
# F01/F02 -- `--only` selects the renamed review audit and the chain run ids
# ---------------------------------------------------------------------------
def test_only_selection():
    print("\n== F01/F02 `--only` selects the renamed audit and the chain run ids ==")
    check("F01 the audit alias resolves to the renamed stage",
          pp.parse_only_spec("audit").stages == {"review_finding_filtering"})
    audit = {"id": "r1_review_finding_filtering", "kind": "review_finding_filtering",
             "stage": "review_finding_filtering",
             "vid": None}
    check("F01 `--only audit` selects the plan's review_audit entry",
          pp.parse_only_spec("audit").entry_selected(1, audit))
    check("F01 a legacy `audit` plan stage is still selected",
          pp.parse_only_spec("audit").entry_selected(
              1, {"id": "r1_audit", "kind": "audit", "stage": "audit", "vid": None}))
    check("F02 the canonical run id is accepted",
          pp.parse_only_spec("r1_review_finding_filtering").entry_selected(1, audit))
    chain = {
        "audit": {"id": "r1_a2_audit", "kind": "revision_audit",
                  "stage": "revision_audit 1/1", "vid": None},
        "repair": {"id": "r1_a2r_repair", "kind": "revision_repair",
                   "stage": "revision_repair 1/1", "vid": "a2r"},
        "verify": {"id": "r1_a2r_verify", "kind": "repair_verify",
                   "stage": "repair_verify 1/1", "vid": None},
    }
    for rid, entry in (("r1_a2_audit", chain["audit"]),
                       ("r1_a2r_repair", chain["repair"]),
                       ("r1_a2r_verify", chain["verify"])):
        spec = pp.parse_only_spec(rid)
        check(f"F02 `--only {rid}` selects exactly that run", spec.entry_selected(1, entry))
        other = dict(entry, id=entry["id"].replace("_a2", "_a3"))
        check(f"F02 `--only {rid}` does not select another arm's step",
              not spec.entry_selected(1, other), str(other["id"]))


# ---------------------------------------------------------------------------
# F03/F04 -- the completion-marker aliases the prompts actually write
# ---------------------------------------------------------------------------
def test_marker_aliases():
    print("\n== F03/F04 the prompted completion markers are recognised ==")
    check("F03 a review_audit run accepts its prompt's `audit` marker",
          pp._marker_stage_ok("review_audit", "audit"))
    check("F04 a revision_repair run accepts the revise marker",
          pp._marker_stage_ok("revision_repair", "revise"))
    check("F04 the repair still accepts its own kind",
          pp._marker_stage_ok("revision_repair", "revision_repair"))


# ---------------------------------------------------------------------------
# F05 -- a chain sandbox must not inherit the parent's completion marker
# ---------------------------------------------------------------------------
def test_chain_sandbox_marker():
    print("\n== F05 a fresh chain sandbox has no copied completion marker ==")
    root = scratch("w1_chain_sb_")
    src = root / "runs" / "r1_a2_revise"
    (src / "base").mkdir(parents=True)
    (src / "base" / "ms.md").write_text("# A\n\nHello.\n", encoding="utf-8")
    (src / "_pipeline_done.json").write_text(
        '{"status": "complete"}', encoding="utf-8")
    ctx = pp.Ctx(root)
    ctx.register("r1_a2_revise", "revise", 1, "runs/r1_a2_revise",
                 status="done", produces="a2")
    old_pristine = pp.ensure_pristine_input
    pp.ensure_pristine_input = lambda ctx, dst: dst.mkdir(parents=True, exist_ok=True)
    try:
        pp._chain_sandbox(ctx, "r1_a2_revise", "r1_a2_audit", "test")
    finally:
        pp.ensure_pristine_input = old_pristine
    dst = root / "runs" / "r1_a2_audit"
    check("F05 the parent marker is not copied", not (dst / "_pipeline_done.json").exists())
    check("F05 the parent package is copied", (dst / "base" / "ms.md").is_file())


# ---------------------------------------------------------------------------
# F06/F22 -- the independent verifier fails a missing/malformed AUDIT.json
# ---------------------------------------------------------------------------
def test_repair_verify_gate():
    print("\n== F06/F22 a missing or malformed AUDIT.json fails the verifier ==")
    root = scratch("w1_verify_")
    (root / "runs").mkdir()
    ctx = pp.Ctx(root)
    for name, content, want_ok in (("none", None, False), ("bad", "{", False),
                                   ("ok", '{"rows": [], "blocked": []}', True)):
        sb = root / "runs" / name
        sb.mkdir()
        if content is not None:
            (sb / "AUDIT.json").write_text(content, encoding="utf-8")
        areas = (pp.REPAIR_POST_DIR, "base", "revision_audit")
        for area in areas:
            (sb / area).mkdir()
        rec = {"id": "r1_a2r_verify", "kind": "repair_verify", "round": 1,
               "sandbox": f"runs/{name}",
               "inputs_manifest": {area: pp.hash_manifest(sb / area) for area in areas}}
        ctx.state["runs"][rec["id"]] = rec
        ok, errs, _warns, _ = pp.postcheck_repair_verify(ctx, rec)
        check(f"F06 AUDIT.json={name!r} -> ok={want_ok}", ok is want_ok,
              str(errs)[:120])


# ---------------------------------------------------------------------------
# F08 -- the repair's postcheck evidence lands on the repaired candidate
# ---------------------------------------------------------------------------
def test_repair_evidence():
    print("\n== F08 the repaired candidate keeps the postcheck evidence ==")
    root = scratch("w1_repev_")
    (root / "runs" / "r1_a2r_repair" / "revised").mkdir(parents=True)
    ctx = pp.Ctx(root)
    parent = {"id": "r1_a2_revise", "kind": "revise", "round": 1,
              "sandbox": "runs/r1_a2_revise"}
    rep = {"id": "r1_a2r_repair", "kind": "revision_repair", "round": 1,
           "sandbox": "runs/r1_a2r_repair", "revision_prerepair_digest": "d"}
    ctx.state["runs"] = {parent["id"]: parent, rep["id"]: rep}
    old_result, old_post = pp.revision_repair_result, pp.postcheck_revise
    old_apply, old_retarget = pp.apply_revision_token_to_dir, pp._retarget_repair_plan
    old_token_fn = pp.revision_token_for_dir
    pp.revision_repair_result = lambda rec, sb, rows, res: {"status": "done"}
    pp.apply_revision_token_to_dir = lambda p: {"ok": True, "token": "t", "renames": {}}
    pp.revision_token_for_dir = lambda p: {"token": "t", "files": 1,
                                                "tokens_seen": ["t"], "hex_tokens": ["t"],
                                                "doc_hex_tokens": ["t"], "consistent": True}
    pp._retarget_repair_plan = lambda sb, token: ""
    pp.postcheck_revise = lambda c, check, **kwargs: (
        check.update({"residual": {"handoff_markers": 2},
                      "document_set": {"missing": []}}), (True, [], [], None))[1]
    try:
        ok, errs, _warns, _ = pp.postcheck_revision_repair(ctx, rep)
    finally:
        (pp.revision_repair_result, pp.postcheck_revise,
         pp.apply_revision_token_to_dir, pp._retarget_repair_plan,
         pp.revision_token_for_dir) = (
            old_result, old_post, old_apply, old_retarget, old_token_fn)
    check("F08 the repair postcheck passes", ok, str(errs)[:120])
    check("F08 residual evidence is recorded on a{k}r",
          rep.get("residual") == {"handoff_markers": 2}, str(rep.get("residual")))
    check("F08 document-set evidence is recorded on a{k}r",
          rep.get("document_set") == {"missing": []}, str(rep.get("document_set")))
    check("F08 collect_residuals scans the repaired candidate",
          pp.collect_residuals(ctx).get("items") is not None)


# ---------------------------------------------------------------------------
# F09 -- resetting a revise arm resets its audit/repair/verify chain
# ---------------------------------------------------------------------------
def test_revalidate_chain():
    print("\n== F09 a reset revise arm resets its chain ==")
    root = scratch("w1_reval_")
    ctx = pp.Ctx(root)
    ctx.cfg = {"rounds": 1, "rewrites": [0], "revises": [1], "integrators": [0],
               "guided_review": "on", "cold_start_review": "off", "audit": "on",
               "review_split": "off", "revision_chain": "linear",
               "revision_audit_chain": "on"}
    ids = ("r1_a2_revise", "r1_a2_audit", "r1_a2r_repair", "r1_a2r_verify")
    kinds = {"r1_a2_revise": "revise", "r1_a2_audit": "revision_audit",
             "r1_a2r_repair": "revision_repair", "r1_a2r_verify": "repair_verify"}
    for rid in ids:
        (root / "runs" / rid).mkdir(parents=True)
        (root / "runs" / rid / "f.txt").write_text("x", encoding="utf-8")
        ctx.register(rid, kinds[rid], 1, f"runs/{rid}", status="done")
    old = pp._input_freshness_problems
    pp._input_freshness_problems = lambda c, rec: (
        ["drift"] if rec["id"] == "r1_a2_revise" else [])
    try:
        reset = pp.revalidate_round_inputs(ctx, 1)
    finally:
        pp._input_freshness_problems = old
    check("F09 the drifted revise arm is reset", "r1_a2_revise" in reset, str(reset))
    check("F09 its audit/repair/verify runs are reset too",
          all(rid in reset for rid in ids[1:]), str(reset))
    check("F09 every reset run is stale",
          all((ctx.run(rid) or {}).get("status") == "stale" for rid in ids),
          str({rid: (ctx.run(rid) or {}).get("status") for rid in ids}))


# ---------------------------------------------------------------------------
# F10 -- upstream_deps names the chain's predecessor
# ---------------------------------------------------------------------------
def test_upstream_deps():
    print("\n== F10 the chain's upstream dependencies are declared ==")
    root = scratch("w1_deps_")
    ctx = pp.Ctx(root)
    for rid, kind in (("r1_a2_revise", "revise"), ("r1_a2_audit", "revision_audit"),
                      ("r1_a2r_repair", "revision_repair"),
                      ("r1_a2r_verify", "repair_verify")):
        ctx.register(rid, kind, 1, f"runs/{rid}", status="done")
    check("F10 the audit's dependency is the revise arm",
          pp.upstream_deps(ctx.run("r1_a2_audit"), ctx) == ["r1_a2_revise"],
          str(pp.upstream_deps(ctx.run("r1_a2_audit"), ctx)))
    check("F10 the repair's dependency is the audit",
          pp.upstream_deps(ctx.run("r1_a2r_repair"), ctx) == ["r1_a2_audit"],
          str(pp.upstream_deps(ctx.run("r1_a2r_repair"), ctx)))
    check("F10 the verify's dependency is the repair",
          pp.upstream_deps(ctx.run("r1_a2r_verify"), ctx) == ["r1_a2r_repair"],
          str(pp.upstream_deps(ctx.run("r1_a2r_verify"), ctx)))


# ---------------------------------------------------------------------------
# F12/F13 -- the legacy r<r>_audit id is read and rebuilt in place
# ---------------------------------------------------------------------------
def test_legacy_audit():
    print("\n== F12/F13 a legacy r<r>_audit record is used, not ignored ==")
    root = scratch("w1_legacy_")
    (root / "runs" / "r1_audit" / "audit").mkdir(parents=True)
    (root / "runs" / "r1_audit" / "audit" / "audit.json").write_text(
        '{"dispositions": []}', encoding="utf-8")
    (root / "runs" / "r1_a2_revise" / "audit").mkdir(parents=True)
    (root / "runs" / "r1_a2_revise" / "audit" / "audit.json").write_text(
        '{"dispositions": []}', encoding="utf-8")
    ctx = pp.Ctx(root)
    ctx.cfg = {"rounds": 1, "audit": "on", "guided_review": "on",
               "cold_start_review": "off", "review_split": "off"}
    ctx.register("r1_audit", "audit", 1, "runs/r1_audit", status="done")
    rev = ctx.register("r1_a2_revise", "revise", 1, "runs/r1_a2_revise",
                       status="done", produces="a2")
    rev["inputs_manifest"] = {"audit": {"files": {"audit.json": "old"}}}
    probs = pp._input_freshness_problems(ctx, rev)
    check("F12 the legacy audit is found (no 'not done' for the audit)",
          not any("upstream audit run is not done" in p for p in probs), str(probs))

    # F13: rebuilding the legacy run keeps its id instead of creating the
    # canonical one. The materializer's side effects are stubbed; the RUN-ID
    # choice is what this check pins.
    old = (pp.ensure_copy, pp.ensure_pristine_input, pp._frozen_review_copy_problem,
           pp.synthesize_frozen_review, pp.merge_cold_start_into_review_copy,
           pp.stage_venue_template, pp.seed_template_visuals, pp.seed_evidence_pack,
           pp.prior_failure_block, pp._copy_session_tools, pp.audit_prompt)
    (root / "runs" / "r1_a1" / "base").mkdir(parents=True)
    (root / "runs" / "r1_a1" / "base" / "ms.md").write_text("x\n", encoding="utf-8")
    (root / "runs" / "r1_guided_review" / "guided_review").mkdir(parents=True)
    (root / "runs" / "r1_guided_review" / "guided_review" / "findings.json").write_text(
        '{"findings": []}', encoding="utf-8")
    ctx.register("r1_a1", "a1", 1, "runs/r1_a1", status="done")
    ctx.register("r1_guided_review", "guided_review", 1, "runs/r1_guided_review",
                 status="done")
    pp.ensure_copy = lambda *a, **k: None
    pp.ensure_pristine_input = lambda c, dst: dst.mkdir(parents=True, exist_ok=True)
    pp._frozen_review_copy_problem = lambda p: ""
    pp.synthesize_frozen_review = lambda *a, **k: None
    pp.merge_cold_start_into_review_copy = lambda *a, **k: {}
    pp.stage_venue_template = lambda *a, **k: None
    pp.seed_template_visuals = lambda *a, **k: None
    pp.seed_evidence_pack = lambda *a, **k: None
    pp.prior_failure_block = lambda *a, **k: ""
    pp._copy_session_tools = lambda *a, **k: None
    pp.audit_prompt = lambda *a, **k: "AUDIT PROMPT"
    try:
        rec = pp.materialize_audit(ctx, 1, "r1_audit")
    finally:
        (pp.ensure_copy, pp.ensure_pristine_input, pp._frozen_review_copy_problem,
         pp.synthesize_frozen_review, pp.merge_cold_start_into_review_copy,
         pp.stage_venue_template, pp.seed_template_visuals, pp.seed_evidence_pack,
         pp.prior_failure_block, pp._copy_session_tools, pp.audit_prompt) = old
    check("F13 the legacy rebuild keeps the requested run id",
          rec.get("id") == "r1_audit" and (root / "runs" / "r1_audit" / "audit").is_dir(),
          str(rec.get("id")))
    check("F13 no second canonical audit run is created",
          not (root / "runs" / "r1_review_finding_filtering").exists())


# ---------------------------------------------------------------------------
# F14 -- the scoped setup records the chain key it prints
# ---------------------------------------------------------------------------
def test_scoped_setup_chain_key():
    print("\n== F14 the scoped mode records the chain key it reports ==")
    tmp = scratch("w1_scoped_")
    src = tmp / "src"
    src.mkdir()
    (src / "ms.md").write_text("# T\n\nBody.\n", encoding="utf-8")
    on = cli("setup", "--source", src, "--root", tmp / "on", "--rounds", 1,
             "--judges", 1, "--integrators", 0, "--revision-mode", "major")
    cfg_on = json.loads((tmp / "on" / "pipeline_config.json").read_text(encoding="utf-8"))
    check("F14 the default scoped setup records the chain on-with-both-judged",
          on.returncode == 0
          and cfg_on.get("revision_audit_chain") == "on-with-both-judged",
          (on.stdout + on.stderr)[-200:])
    check("F14 the scoped setup does not report the enabled chain as OFF",
          "revision audit OFF" not in (on.stdout + on.stderr),
          (on.stdout + on.stderr)[-240:])
    off = cli("setup", "--source", src, "--root", tmp / "off", "--rounds", 1,
              "--judges", 1, "--integrators", 0, "--revision-mode", "major",
              "--no-revision-audit")
    cfg_off = json.loads((tmp / "off" / "pipeline_config.json").read_text(encoding="utf-8"))
    check("F14 an explicit opt-out is recorded as OFF",
          off.returncode == 0 and cfg_off.get("revision_audit_chain") == "off",
          (off.stdout + off.stderr)[-200:])
    check("F14 the opt-out is not reported as 'audit on'",
          "revision audit OFF" in (off.stdout + off.stderr),
          (off.stdout + off.stderr)[-240:])


# ---------------------------------------------------------------------------
# F16/F17/F18 -- the retention matcher rejects a changed claim/value
# ---------------------------------------------------------------------------
def _unit(text, doc="m.md", line=1):
    import re as _re
    return {"document": doc, "line": line, "text": text,
            "norm": _re.sub(r"\s+", " ", text.lower().strip()),
            "tokens": set(_re.findall(r"[^\W_]+", text.lower()))}


def test_retention_matcher():
    print("\n== F16/F17/F18 the retention matcher keeps the claim ==")
    base = _unit("The procedure reduced the measured signal in every treated sample.")
    reversal = _unit("In each treated sample, the measured signal rose after the procedure.")
    check("F16 a direction reversal does not pair",
          pp._retention_rewrite_pairs([base], [reversal], set()) == [])
    closed = _unit("The canopy was opened for fourteen hours.")
    shut = _unit("The canopy was closed for fourteen hours.")
    check("F16 opened -> closed does not pair",
          pp._retention_rewrite_pairs([closed], [shut], set()) == [])
    factual = _unit("The procedure reduced the measured signal in every treated sample.")
    added = _unit("In each treated sample, the measured signal fell by 40% after "
                  "the procedure.")
    check("F17 an ADDED number does not pair",
          pp._retention_rewrite_pairs([factual], [added], set()) == [])
    negation = _unit("The treatment was effective in the cohort.")
    negated = _unit("The treatment was not effective in the cohort.")
    check("F16 an added negation does not pair",
          pp._retention_rewrite_pairs([negation], [negated], set()) == [])
    faithful = _unit("The thinned plots averaged 32 cm against 26 cm in the controls.")
    paraphrase = _unit("In the thinned plots the mean height was 32 cm, compared with "
                       "26 cm in the control plots.")
    check("F16 a faithful paraphrase still pairs",
          bool(pp._retention_rewrite_pairs([faithful], [paraphrase], set())))

    # F18: the flag's documented scope includes --disable-deletions.
    tmp = scratch("w1_scope_")
    b, c = tmp / "b", tmp / "c"
    b.mkdir()
    c.mkdir()
    (b / "m.md").write_text("# T\n\nThe stand held 418 seedlings after thinning. "
                            "The soil was sampled twice.\n", encoding="utf-8")
    (c / "m.md").write_text("# T\n\nThe soil was sampled twice.\n", encoding="utf-8")
    calls = []
    old = pp._retention_rewrite_pairs
    pp._retention_rewrite_pairs = lambda *a, **k: (calls.append(1), [])[1]
    try:
        pp.content_edit_problems(pp.Ctx(tmp), b, c, "revise",
                                 insertions_allowed=True, deletions_allowed=False,
                                 prefer_rewrite=False, soft_deletions=False,
                                 content_retention_flag=True)
    finally:
        pp._retention_rewrite_pairs = old
    check("F18 retention pairing runs under --disable-deletions", calls == [1], str(calls))


# ---------------------------------------------------------------------------
# F20/F21/F23 -- the chain stages are self-checkable and recovery-aware
# ---------------------------------------------------------------------------
def test_chain_selfcheck():
    print("\n== F20/F21/F23 the chain stages are first-class stages ==")
    check("F20 the self-check knows the three chain kinds",
          {"revision_audit", "revision_repair", "repair_verify"}
          <= set(pp.SELFCHECK_STAGES))
    check("F21 the chain deliverables are registered",
          pp.STAGE_DELIVERABLES.get("revision_audit", {}).get("required")
          == ("revision_audit/REPAIR_PLAN.json",)
          and pp.STAGE_DELIVERABLES.get("repair_verify", {}).get("required")
          == ("AUDIT.json",))
    root = scratch("w1_selfcheck_")
    audit_sb = root / "rev"
    (audit_sb / "revision_audit").mkdir(parents=True)
    (audit_sb / "revision_audit" / "REPAIR_PLAN.json").write_text(
        '{"rows": []}', encoding="utf-8")
    # The orchestrator seeds DELETED_PARAGRAPHS.md before the audit session, and
    # the postcheck's deletion-audit detector requires it: the pre-flight now
    # runs that same detector (F08), so a "compliant" fixture must carry the
    # seed (the empty-table row is its documented disposition).
    (audit_sb / "revision_audit" / "DELETED_PARAGRAPHS.md").write_text(
        "| # | document | line | paragraph | disposition |\n"
        "|---|---|---|---|---|\n"
        "| - | — | — | no base prose paragraph was removed | "
        "OK — nothing removed |\n", encoding="utf-8")
    (audit_sb / "_pipeline_done.json").write_text(
        '{"stage": "revision_audit", "status": "complete"}', encoding="utf-8")
    ok, errs, _w = pp.sandbox_selfcheck(audit_sb, "revision_audit", "r1_a2_audit", 1)
    check("F20 a compliant revision_audit sandbox passes its pre-flight", ok, str(errs)[:140])
    repair_sb = root / "rep"
    (repair_sb / "revision_audit").mkdir(parents=True)
    (repair_sb / "revision_audit" / "REPAIR_PLAN.json").write_text(
        '{"rows": []}', encoding="utf-8")
    (repair_sb / "revised_prerepair").mkdir(parents=True)
    (repair_sb / "revised").mkdir(parents=True)
    (repair_sb / "revised" / "REPAIR_LEDGER.json").write_text(
        '{"rows": []}', encoding="utf-8")
    (repair_sb / "_pipeline_done.json").write_text(
        '{"stage": "revise", "status": "complete"}', encoding="utf-8")
    ok, errs, _w = pp.sandbox_selfcheck(repair_sb, "revision_repair", "r1_a2r_repair", 1)
    check("F20 a compliant revision_repair sandbox passes its pre-flight", ok, str(errs)[:140])
    ver_sb = root / "ver"
    ver_sb.mkdir()
    (ver_sb / "AUDIT.json").write_text('{"rows": [], "blocked": []}', encoding="utf-8")
    (ver_sb / "_pipeline_done.json").write_text(
        '{"stage": "repair_verify", "status": "complete"}', encoding="utf-8")
    ok, errs, _w = pp.sandbox_selfcheck(ver_sb, "repair_verify", "r1_a2r_verify", 1)
    check("F20 a compliant repair_verify sandbox passes its pre-flight", ok, str(errs)[:140])
    ctx = pp.Ctx(root)
    for kind, rel in (("revision_audit", "revision_audit/REPAIR_PLAN.json"),
                      ("revision_repair", "revised/REPAIR_LEDGER.json"),
                      ("repair_verify", "AUDIT.json")):
        sb = root / kind
        sb.mkdir(exist_ok=True)
        (sb / rel).parent.mkdir(parents=True, exist_ok=True)
        (sb / rel).write_text("{}", encoding="utf-8")
        rec = {"id": f"r1_{kind}", "kind": kind, "round": 1, "sandbox": kind}
        ctx.state["runs"][rec["id"]] = rec
        check(f"F23 {kind}: complete work is re-verified, not re-run",
              pp.likely_complete_artifacts(ctx, rec))


# ---------------------------------------------------------------------------
# F26/F27 -- a skipped/failed repair is reported, an empty plan is not
# ---------------------------------------------------------------------------
def test_repair_reporting():
    print("\n== F26/F27 the decision reports an unrepaired/skipped chain ==")
    root = scratch("w1_repair_rep_")
    ctx = pp.Ctx(root)
    ctx.state["runs"] = {
        "r1_a2_revise": {"id": "r1_a2_revise", "kind": "revise", "round": 1,
                         "status": "done"},
        "r1_a2_audit": {"id": "r1_a2_audit", "kind": "revision_audit", "round": 1,
                        "status": "done", "revision_audit": {"status": "done", "rows": 2}},
        "r1_a2r_repair": {"id": "r1_a2r_repair", "kind": "revision_repair", "round": 1,
                          "status": "skipped",
                          "last_error": "an upstream revision-chain step did not finish"},
    }
    rd = {"round": 1, "pin": {"produced_by_run": "r1_a2_revise"}}
    rec = pp.revision_repair_record(ctx, rd)
    check("F26 the un-repaired champion's chain repair is resolved",
          rec.get("status") == "skipped", str(rec))
    failures = pp.revision_repair_failures([rd], ctx)
    check("F27 a skipped mandatory repair is reportable", len(failures) == 1, str(failures))
    ctx.state["runs"]["r1_a2r_repair"]["last_error"] = (
        "the audit plan is empty; there is nothing to repair")
    check("F27 a legitimate empty-plan skip is NOT a failure",
          pp.revision_repair_failures([rd], ctx) == [])


# ---------------------------------------------------------------------------
# F28/F29 -- named gaps reach the verdict; the review predicates agree
# ---------------------------------------------------------------------------
def test_named_gaps():
    print("\n== F28/F29 named gaps reach the certification ==")
    root = scratch("w1_gaps_")
    ctx = pp.Ctx(root)
    ctx.cfg = {"guided_review": "off"}          # no cold_start_review key
    gaps = pp.named_gaps(ctx)
    check("F29 a legacy root with both review sources off records the gap",
          any("no review source" in g for g in gaps), str(gaps))
    cert = pp.decide_certification([], [], True, {}, "", False, False, 1, 1,
                                   {"files": 1}, "", named_gaps=["gap-x"])
    check("F28 the gap is part of the certification",
          cert.get("named_gaps") == ["gap-x"], str(cert.get("named_gaps")))
    check("F28 the gap is in the verdict notes",
          any("gap-x" in n for n in cert.get("notes") or []), str(cert.get("notes")))


# ---------------------------------------------------------------------------
# F31 -- a missing baseline digest fails closed
# ---------------------------------------------------------------------------
def test_repair_baseline_digest():
    print("\n== F31 a missing pre-repair baseline digest fails closed ==")
    root = scratch("w1_digest_")
    sb = root / "runs" / "r1_a2r_repair"
    (sb / "revised").mkdir(parents=True)
    (sb / "revised_prerepair").mkdir()
    (sb / "revised" / "m.md").write_text("B tampered\n", encoding="utf-8")
    (sb / "revised_prerepair" / "m.md").write_text("B tampered\n", encoding="utf-8")
    (sb / "revised" / "REPAIR_LEDGER.json").write_text('{"rows": []}', encoding="utf-8")
    rec = {"id": "r1_a2r_repair", "kind": "revision_repair", "round": 1,
           "sandbox": "runs/r1_a2r_repair"}
    out = pp.revision_repair_result(rec, sb, [], {"rc": 0, "dur": 0, "error": ""})
    check("F31 a record without the baseline digest is failed, not accepted",
          out.get("status") == "failed" and "baseline" in str(out.get("error")), str(out))


# ---------------------------------------------------------------------------
# F43/F45/F52 -- PKG-1/PKG-15 precision and a crashed audit's leftovers
# ---------------------------------------------------------------------------
def test_pkg_and_leftovers():
    print("\n== F43/F45/F52 package-scan precision and pending-work detection ==")
    pkg = scratch("w1_pkg_")
    (pkg / "manuscript.md").write_text(
        "The F-12 antibody labelled X-12 cells; CHANGELOG.md was not part of the study.\n",
        encoding="utf-8")
    check("F43 ordinary scientific identifiers are not internal material",
          pp.internal_artifact_rows(pkg) == [], str(pp.internal_artifact_rows(pkg)))
    (pkg / "notes.md").write_text(
        "The frozen finding F-012 was confirmed by the audit.\n", encoding="utf-8")
    check("F43 a real finding ledger line is still flagged",
          bool(pp.internal_artifact_rows(pkg)))
    (pkg / "notes.md").write_text(
        "The pipeline's revised/CHANGELOG.md records every change.\n", encoding="utf-8")
    check("F43 a pipeline changelog reference is still flagged",
          bool(pp.internal_artifact_rows(pkg)))

    table = scratch("w1_pool_") / "pooled_mcb.tsv"
    table.write_text("method\tn_units\tmean\nM\t5\t10\nM\t9\t20\n", encoding="utf-8")
    gaps = []
    out = pp._pooled_units_by_method(table, gaps)
    check("F45 duplicate rows with different n_units are not silently averaged",
          out == {} and any("different n_units" in g for g in gaps), f"{out} {gaps}")

    root = scratch("w1_leftovers_")
    sb = root / "runs" / "r1_a2_audit"
    (sb / "revision_audit").mkdir(parents=True)
    (sb / "revision_audit" / "DELETED_PARAGRAPHS.md").write_text("# seed\n", encoding="utf-8")
    rec = {"id": "r1_a2_audit", "kind": "revision_audit", "round": 1,
           "sandbox": "runs/r1_a2_audit"}
    ctx = pp.Ctx(root)
    ctx.state["runs"][rec["id"]] = rec
    check("F52 the seeded deletion audit alone is not agent work",
          not pp.leftovers_present(ctx, rec))
    (sb / "revision_audit" / "NEEDS_EVIDENCE.md").write_text("missing basis\n",
                                                            encoding="utf-8")
    check("F52 a written NEEDS_EVIDENCE.md reads as agent work",
          pp.leftovers_present(ctx, rec))


# ---------------------------------------------------------------------------
# R01/R02/R03/R05 -- repair-round regressions the first wave left open
# ---------------------------------------------------------------------------
def test_repair_round_findings():
    print("\n== R01/R02/R03/R05 selection, legacy audit, PKG-1 and completion ==")
    # R01: an exact chain run id is a whitelist, but a bare round in the same
    # UNION still names the whole round.
    audit = {"id": "r1_a2_audit", "kind": "revision_audit",
             "stage": "revision_audit 1/1", "vid": None}
    check("R01 an exact chain run id does not select the judge wave",
          not pp.parse_only_spec("r1_a2_audit").stage_selected(1, "judge"))
    union = pp.parse_only_spec("1,r1_a2_audit")
    check("R01 a bare round in the same union still selects every stage",
          all(union.entry_selected(1, entry)
              for entry in (audit,
                            {"id": "r1_guided_review", "stage": "guided_review"},
                            {"id": "r1_a2_revise", "stage": "revise"},
                            {"id": "r1_i1", "stage": "integrate"})))
    # R01: an id the round plan cannot produce is refused, not silently kept.
    entries = [audit,
               {"id": "r1_a2r_repair", "kind": "revision_repair",
                "stage": "revision_repair 1/1", "vid": "a2r"},
               {"id": "r1_a2r_verify", "kind": "repair_verify",
                "stage": "repair_verify 1/1", "vid": None}]
    original_plan = pp.round_run_plan
    pp.round_run_plan = lambda ctx, rr: [dict(e) for e in entries]
    try:
        ctx = pp.Ctx(scratch("w1_runid_"))
        ctx.cfg = {"rounds": 1}
        pp.validate_only_selectors(ctx, pp.parse_only_spec("r1_a2_audit"))
        refused = False
        try:
            pp.validate_only_selectors(ctx, pp.parse_only_spec("r1_a9_audit"))
        except SystemExit as exc:
            refused = int(exc.code or 0) == 2
    finally:
        pp.round_run_plan = original_plan
    check("R01 an unknown chain run id is refused before anything starts", refused)

    # R02: the legacy token still names a pre-rename plan entry.
    legacy = pp.parse_only_spec("r1_audit")
    check("R02 the legacy r1_audit token selects the legacy plan entry",
          legacy.entry_selected(1, {"id": "r1_audit", "stage": "audit"}))
    check("R02 the legacy token also selects the canonical rename",
          legacy.entry_selected(1, {"id": "r1_review_finding_filtering", "stage": "review_audit"}))

    # R03: ordinary code-paper prose is not the pipeline's bookkeeping.
    pkg = scratch("w1_pkg_repair_")
    for i, line in enumerate((
            "The software revision history is in CHANGELOG.md.",
            "The F-012 antibody was used to confirm the finding.",
            "The X-012 cell line was validated in a separate finding.")):
        (pkg / f"m{i}.md").write_text(line + "\n", encoding="utf-8")
    rows = pp.internal_artifact_rows(pkg)
    check("R03 ordinary changelog/reagent prose is not internal material",
          rows == [], str(rows)[:300])
    (pkg / "ledger.md").write_text(
        "The frozen finding F-012 was confirmed by the audit.\n", encoding="utf-8")
    check("R03 a genuine frozen-finding line is still flagged",
          bool(pp.internal_artifact_rows(pkg)))

    # R05: the revision audit's plan is its completion signal; no marker is owed.
    root = scratch("w1_revaudit_done_")
    ctx = pp.Ctx(root)
    sb = root / "runs" / "r1_a2_audit"
    (sb / "revision_audit").mkdir(parents=True)
    (sb / "revision_audit" / "REPAIR_PLAN.json").write_text('{"rows": []}',
                                                           encoding="utf-8")
    rec = ctx.register("r1_a2_audit", "revision_audit", 1, "runs/r1_a2_audit")
    check("R05 a plan-only revision audit is a completion signal",
          pp.completion_signal_exists(ctx, rec))
    check("R05 the plan-only audit is also adoptable as complete artifacts",
          pp.likely_complete_artifacts(ctx, rec))


def test_chain_sandbox_reentry():
    """F53 -- a retry must not re-copy into the read-only tree it just built.

    The scheduler's `prepare()` re-runs the materializer on the sandbox
    `rebuild_sandbox()` has just created. `_chain_sandbox` copied with
    `copy_into`, and the predecessor's `base/raw-data` is 0444/0555, so the
    second pass raised a collected `shutil.Error` (`cannot materialize
    r1_a2_audit`, 2026-11-29) and `die()` aborted the run.
    """
    print("\n== F53 the chain sandbox survives a second materialization ==")
    root = scratch("w1_chain_reentry_")
    src = root / "runs" / "r1_a2_revise"
    (src / "base" / "raw-data").mkdir(parents=True)
    (src / "base" / "raw-data" / "x.tsv").write_text("1\t2\n", encoding="utf-8")
    (src / "base" / "ms.md").write_text("# A\n\nHello.\n", encoding="utf-8")
    if not IS_ROOT:
        os.chmod(src / "base" / "raw-data" / "x.tsv", 0o444)
        os.chmod(src / "base" / "raw-data", 0o555)
    ctx = pp.Ctx(root)
    ctx.register("r1_a2_revise", "revise", 1, "runs/r1_a2_revise",
                 status="done", produces="a2")
    calls = {"n": 0}
    real_copy, real_pristine = pp.copy_into, pp.ensure_pristine_input

    def counting(*a, **kw):
        calls["n"] += 1
        return real_copy(*a, **kw)

    pp.copy_into = counting
    pp.ensure_pristine_input = lambda c, d: d.mkdir(parents=True, exist_ok=True)
    try:
        pp._chain_sandbox(ctx, "r1_a2_revise", "r1_a2_audit", "test")
        first = calls["n"]
        try:
            pp._chain_sandbox(ctx, "r1_a2_revise", "r1_a2_audit", "test")
            second_ok, err = True, ""
        except Exception as exc:                                    # noqa: BLE001
            second_ok, err = False, f"{type(exc).__name__}: {exc}"
        second = calls["n"]
        victim = root / "runs" / "r1_a2_audit" / "base" / "raw-data" / "x.tsv"
        if not IS_ROOT:
            os.chmod(victim.parent, 0o755)
        victim.unlink()
        try:
            pp._chain_sandbox(ctx, "r1_a2_revise", "r1_a2_audit", "test")
            healed = victim.is_file()
        except Exception as exc:                                    # noqa: BLE001
            healed, err = False, f"{type(exc).__name__}: {exc}"
    finally:
        pp.copy_into, pp.ensure_pristine_input = real_copy, real_pristine
    dst = root / "runs" / "r1_a2_audit"
    check("F53 the first materialization copies", first == 1, str(first))
    check("F53 the second materialization does not raise", second_ok, err)
    check("F53 the second materialization does not re-copy", second == first,
          f"{first} -> {second}")
    check("F53 the parent marker is still not inherited",
          not (dst / pp.MARKER_FILE).exists())
    check("F53 a damaged chain sandbox is self-healed", healed, err)
    if not IS_ROOT:
        check("F53 the evidence modes survive the rebuild",
              not stat.S_IMODE(os.lstat(dst / "base" / "raw-data").st_mode) & 0o200)
    else:
        print("[skip] F53 the evidence-mode assertion needs a non-root user")


def test_copy_into_readonly_destination():
    """F54 -- `copy_into` overwrites a read-only destination without EACCES."""
    print("\n== F54 copy_into overwrites a read-only destination ==")
    root = scratch("w1_copy_ro_")
    srcp, dst = root / "src", root / "dst"
    (srcp / "sub").mkdir(parents=True)
    (srcp / "sub" / "a.txt").write_text("new\n", encoding="utf-8")
    (srcp / "b.txt").write_text("top\n", encoding="utf-8")
    (dst / "sub").mkdir(parents=True)
    (dst / "sub" / "a.txt").write_text("old\n", encoding="utf-8")
    (dst / "b.txt").write_text("old\n", encoding="utf-8")
    if not IS_ROOT:
        for f in (srcp / "sub" / "a.txt", srcp / "b.txt"):
            os.chmod(f, 0o444)
        os.chmod(srcp / "sub", 0o555)
        for f in (dst / "sub" / "a.txt", dst / "b.txt"):
            os.chmod(f, 0o444)
        os.chmod(dst / "sub", 0o555)
    try:
        pp.copy_into(srcp, dst)
        ok, err = True, ""
    except Exception as exc:                                        # noqa: BLE001
        ok, err = False, f"{type(exc).__name__}: {str(exc)[:160]}"
    check("F54 the copy into a read-only tree succeeds", ok, err)
    check("F54 the payload is overwritten",
          (dst / "sub" / "a.txt").read_text(encoding="utf-8") == "new\n"
          and (dst / "b.txt").read_text(encoding="utf-8") == "top\n")
    if not IS_ROOT:
        check("F54 the destination keeps the read-only evidence modes",
              not stat.S_IMODE(os.lstat(dst / "sub" / "a.txt").st_mode) & 0o200
              and not stat.S_IMODE(os.lstat(dst / "b.txt").st_mode) & 0o200
              and not stat.S_IMODE(os.lstat(dst / "sub").st_mode) & 0o200)
    else:
        print("[skip] F54 the mode assertion needs a non-root user")


def test_unchanged_is_not_a_no_work_closure():
    """F55 -- `unchanged` inside a per-row reason is not a bare closure."""
    print("\n== F55 `unchanged` only closes a row when it IS the reason ==")
    good = ("OK — running header, not prose; 'CopyNumBench' is unchanged in the "
            "revised document header and no fact is carried by it.")
    check("F55 a row-specific reason containing `unchanged` is accepted",
          not pp._disposition_filler_closure(good))
    check("F55 a padded no-work closure is still filler",
          pp._disposition_filler_closure("OK — unchanged, as expected"))
    for terse in ("OK — present", "OK — same"):
        check(f"F55 the terse reason {terse!r} without a no-work token stays accepted",
              not pp._disposition_filler_closure(terse))
    for bare in ("OK — unchanged", "unchanged", "OK — no change", "pending",
                 "OK — not attempted", "OK — unable to check",
                 "OK — unchanged, as expected", "OK — unchanged as before"):
        check(f"F55 the bare closure {bare!r} is still filler",
              pp._disposition_filler_closure(bare))
    rows = [{"#": f"D{i}", "document": "d.docx", "line": str(i),
             "paragraph": f"para {i}",
             "disposition": (f"ok — paragraph unchanged at revised main-text "
                             f"paragraph {i} ('{i}'); every fact survives.")}
            for i in range(30)]
    check("F55 a templated group is still boilerplate",
          any("TEMPLATE" in p for p in pp.disposition_artifact_problems(rows)))


def test_stamp_tree_skips_evidence_links():
    """F56 -- stamping a sandbox must not rewrite the store's mtime."""
    print("\n== F56 stamp_tree never follows an evidence link ==")
    root = scratch("w1_stamp_")
    store = root / "store" / "raw-data"
    store.mkdir(parents=True)
    (store / "x.tsv").write_text("x\n", encoding="utf-8")
    sb = root / "sb"
    sb.mkdir()
    (sb / "a.md").write_text("a\n", encoding="utf-8")
    os.symlink(os.path.relpath(store, sb), sb / "raw-data", target_is_directory=True)
    before = os.lstat(store).st_mtime_ns
    pp.stamp_tree(sb, 1000000000.0)
    check("F56 the linked store keeps its mtime", os.lstat(store).st_mtime_ns == before)
    check("F56 the sandbox's own entries are stamped",
          int(os.lstat(sb / "a.md").st_mtime) == 1000000000)
    stamp = root / "link_to_store"
    os.symlink(store, stamp, target_is_directory=True)
    pp.stamp_tree(stamp, 1000000000.0)
    check("F56 a symlinked root is not stamped through",
          os.lstat(store).st_mtime_ns == before)


def test_unreadable_copy_source_is_refused():
    """F57 -- a gapped source walk must not certify a truncated copy."""
    print("\n== F57 an unreadable source subtree is refused, not skipped ==")
    if IS_ROOT:
        print("[skip] the mode-based gap needs a non-root user")
        return
    root = scratch("w1_gap_")
    src, dst = root / "src", root / "dst"
    (src / "visible").mkdir(parents=True)
    (src / "visible" / "a.txt").write_text("a\n", encoding="utf-8")
    (src / "hidden").mkdir()
    (src / "hidden" / "b.txt").write_text("b\n", encoding="utf-8")
    (dst / "visible").mkdir(parents=True)
    (dst / "visible" / "a.txt").write_text("a\n", encoding="utf-8")
    os.chmod(src / "hidden", 0o000)
    try:
        try:
            pp.ensure_copy(src, dst)
            refused = False
        except RuntimeError:
            refused = True
        try:
            pp._chain_tree_is_built(src, dst, ())
            built = True
        except RuntimeError:
            built = False
    finally:
        os.chmod(src / "hidden", 0o755)
    check("F57 ensure_copy refuses the gapped source", refused)
    check("F57 the chain guard refuses the gapped source", not built)
    check("F57 no truncated copy was certified",
          sorted(p.name for p in dst.rglob("*.txt")) == ["a.txt"])


def test_rebuild_never_deletes_a_sandbox():
    """F58 -- an unarchivable sandbox is left intact, never deleted."""
    print("\n== F58 a sandbox that cannot be archived is kept, not deleted ==")
    root = scratch("w1_keep_sb_")
    sb = root / "runs" / "r1_a2_audit"
    sb.mkdir(parents=True)
    (sb / "deliverable.md").write_text("agent work\n", encoding="utf-8")
    ctx = pp.Ctx(root)
    ctx.register("r1_a2_revise", "revise", 1, "runs/r1_a2_revise", status="done",
                 produces="a2")
    ctx.register("r1_a2_audit", "revision_audit", 1, "runs/r1_a2_audit",
                 status="failed", upstream_run_id="r1_a2_revise")
    real = pp.move_failed_sandbox

    def refuse(*_a, **_k):
        raise OSError("simulated rename failure")

    pp.move_failed_sandbox = refuse
    try:
        try:
            pp.rebuild_sandbox(ctx, ctx.run("r1_a2_audit"))
            raised, err = False, ""
        except RuntimeError as e:
            raised, err = True, str(e)
    finally:
        pp.move_failed_sandbox = real
    check("F58 the rebuild refuses instead of deleting", raised, err[:140])
    check("F58 the sandbox and its deliverable are still on disk",
          (sb / "deliverable.md").read_text(encoding="utf-8") == "agent work\n")


def test_move_failed_sandbox_keeps_the_original():
    """F59 -- a failed rename copies the attempt and keeps the original."""
    print("\n== F59 an unrenameable sandbox is copied, never removed ==")
    root = scratch("w1_move_keep_")
    sb = root / "runs" / "r1_a2_audit"
    sb.mkdir(parents=True)
    (sb / "deliverable.md").write_text("agent work\n", encoding="utf-8")
    ctx = pp.Ctx(root)
    rec = ctx.register("r1_a2_audit", "revision_audit", 1, "runs/r1_a2_audit",
                       status="failed")
    real_rename = pp.Path.rename

    def boom(self, target):
        raise OSError("simulated EXDEV")

    pp.Path.rename = boom
    try:
        try:
            pp.move_failed_sandbox(ctx, rec)
            raised = False
        except OSError:
            raised = True
    finally:
        pp.Path.rename = real_rename
    check("F59 the move refuses instead of deleting", raised)
    check("F59 the original sandbox is intact",
          (sb / "deliverable.md").is_file())
    arch = sorted((root / "runs").glob("r1_a2_audit_try*_failed"))
    check("F59 the attempt is also kept in an archive",
          len(arch) == 1 and (arch[0] / "deliverable.md").is_file(),
          str([p.name for p in arch]))


def test_p05_never_deletes_a_sandbox():
    """F60 -- the run-sandbox module never rmtree's a whole sandbox.

    The only sanctioned deletions are the operator's `prune` (p16) and the
    explicit `conform --force` rebuild of the template staging tree (p09).
    """
    print("\n== F60 the run-sandbox module never deletes a sandbox ==")
    offenders = []
    for f in sorted((ROOT / "paper_pipeline_parts").glob("p05_*.py")):
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if "rmtree_force(" in line and ("(sb," in line or "(sb)" in line):
                offenders.append(f"{f.name}:{i}")
    check("F60 no rmtree_force(sb) survives in the run-sandbox module",
          not offenders, str(offenders))


def _docx_para_package(root: Path, name: str, paras) -> None:
    """A minimal real DOCX carrying `paras` as body paragraphs."""
    root.mkdir(parents=True, exist_ok=True)
    body = "".join(
        "<w:p><w:r><w:t xml:space=\"preserve\">" + str(t) + "</w:t></w:r></w:p>"
        for t in paras)
    xml = ("<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
           "<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\">"
           "<w:body>" + body + "</w:body></w:document>")
    with zipfile.ZipFile(root / name, "w") as z:
        z.writestr("[Content_Types].xml",
                   "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
                   "<Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\">"
                   "<Default Extension=\"xml\" ContentType=\"application/xml\"/>"
                   "<Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-"
                   "package.relationships+xml\"/>"
                   "<Override PartName=\"/word/document.xml\" ContentType=\"application/"
                   "vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml\"/>"
                   "</Types>")
        z.writestr("_rels/.rels",
                   "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
                   "<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/"
                   "relationships\"><Relationship Id=\"rId1\" Type=\"http://schemas."
                   "openxmlformats.org/officeDocument/2006/relationships/officeDocument\" "
                   "Target=\"word/document.xml\"/></Relationships>")
        z.writestr("word/document.xml", xml)


def test_deletion_audit_survives_a_token_rename():
    """F61 -- the revision renames every document to its own content token.

    `mainText-0xfe8409b12345.docx` -> `mainText-0x6902c1babcde.docx` is the SAME document, so
    an unchanged paragraph must not be seeded as a deleted one. Keying the
    survival test on the exact relative path seeded the WHOLE manuscript (161
    rows on a real 90-paragraph corpus, 1,023 on another), and the auditor --
    asked to re-dispose unchanged paragraphs -- answered with one templated
    sentence per row, which the boilerplate gate then failed on four
    consecutive attempts.
    """
    print("\n== F61 a renamed document is still the same document ==")
    root = scratch("w1_delrename_")
    base, revised = root / "base", root / "revised"
    paras = ["The cohort comprised 137 patients in total this year.",
             "Dose was 55 mg in total and was well tolerated."]
    _docx_para_package(base, "mainText-0xfe8409b12345.docx", paras)
    _docx_para_package(revised, "mainText-0x6902c1babcde.docx", paras)
    rows = pp.deletion_audit_rows(base, revised)
    check("F61 an unchanged paragraph in a renamed document seeds no row",
          rows == [], str([r["paragraph"][:60] for r in rows])[:200])
    # One genuinely edited paragraph must still seed exactly one row.
    _docx_para_package(revised, "mainText-0x6902c1babcde.docx",
                       [paras[0], "Dose was 65 mg in total and was well tolerated."])
    rows = pp.deletion_audit_rows(base, revised)
    check("F61 an edited paragraph still seeds its row",
          len(rows) == 1 and "55 mg" in rows[0]["paragraph"], str(rows)[:200])


def test_deletion_audit_is_still_document_scoped():
    """F62 -- F-061 survives: a paragraph that moved DOCUMENTS is a row.

    The identity is token-insensitive, never package-wide: a copy in another
    document is not proof that the local one survived.
    """
    print("\n== F62 a cross-document move is still a deletion row ==")
    root = scratch("w1_deldocscope_")
    base, revised = root / "base", root / "revised"
    para = "The assay was repeated three times on independent days."
    _docx_para_package(base, "mainText-0xfe8409b12345.docx", [para])
    _docx_para_package(base, "supplement-0xfe8409b12345.docx",
                       ["Supplementary note one is unrelated to the rest."])
    _docx_para_package(revised, "mainText-0x6902c1babcde.docx", [])
    _docx_para_package(revised, "supplement-0x6902c1babcde.docx",
                       [para, "Supplementary note one is unrelated to the rest."])
    rows = pp.deletion_audit_rows(base, revised)
    check("F62 the paragraph that left its own document is seeded",
          any(para[:40] in r["paragraph"] for r in rows), str(rows)[:200])
    check("F62 the paragraph that stayed in its document is not",
          not any("Supplementary note one" in r["paragraph"] for r in rows),
          str(rows)[:200])


def test_positional_pairing_survives_a_token_rename():
    """F65 -- the F05 in-place-rewrite rescue was dead on every real package.

    `_match_content_unit_pairs` step 2 rescues a sentence rewritten IN FULL at
    its own slot (F05): token Jaccard alone called a legitimate rewrite a
    deletion plus an insertion. It compared the exact document path, and the
    revision renames every document to its new content token, so the slot never
    matched and the rescue never ran -- a rewritten sentence was reported as
    `lost N` + `added M` and failed the revise attempt.
    """
    print("\n== F65 an in-place rewrite pairs across a token rename ==")
    base_txt = "We compared twelve copy-number callers on single-cell data from sixteen tumour samples."
    # 0.408 similarity with five shared content tokens: above the positional
    # floor (0.35) and BELOW the fuzzy-match floor (0.55), so only the
    # positional pass can pair it.
    cand_txt = "Sixteen tumour biopsies supplied the single-cell data behind this comparison."

    def package(tag, name, text):
        d = scratch(f"w1_slot_{tag}_")
        (d / name).write_text("# Bench\n\n" + text + "\n", encoding="utf-8")
        return d

    base = package("base", "mainText-0xfe8409b12345.md", base_txt)
    renamed = package("renamed", "mainText-0x6902c1babcde.md", cand_txt)
    moved = package("moved", "appendix-0x6902c1babcde.md", cand_txt)

    bu = pp._content_unit_sentences(base)
    cu = pp._content_unit_sentences(renamed)
    check("F65 the fixture is in the positional-only window",
          len(pp._content_tokens(bu[0]) & pp._content_tokens(cu[0])) >= 2
          and 0.35 <= pp._content_unit_similarity(bu[0], cu[0]) < pp._CONTENT_UNIT_MATCH,
          str(round(pp._content_unit_similarity(bu[0], cu[0]), 3)))
    _miss, _add, pairs = pp._match_content_unit_pairs(bu, cu)
    check("F65 a renamed document still pairs the rewritten sentence",
          len(pairs) == 1 and _miss == [], f"pairs={len(pairs)} miss={len(_miss)}")
    check("F65 the fact gate does not report it as lost + added",
          pp.fact_preservation_problems(base, renamed, "revise") == [],
          str(pp.fact_preservation_problems(base, renamed, "revise"))[:200])
    # Same text, same line, DIFFERENT document: the rescue must not fire.
    cu2 = pp._content_unit_sentences(moved)
    _miss2, _add2, pairs2 = pp._match_content_unit_pairs(bu, cu2)
    check("F65 a sentence that moved to another document is NOT rescued",
          len(pairs2) == 0, f"pairs={len(pairs2)}")


def test_retried_chain_stages_are_told_what_failed():
    """F63 -- the audit/repair prompts carry the previous-attempt block.

    Every other retried stage prompt receives `prior_failure`; the two chain
    stages did not, so a rejected attempt was re-run blind and reproduced the
    same defect until the retry budget was spent.
    """
    print("\n== F63 a retried audit/repair is told what failed ==")
    sb = scratch("w1_priorfail_") / "r1_a2_audit"
    sb.mkdir(parents=True)
    note = pp.PRIOR_FAILURE_NOTE.replace(
        "@@PRIOR_FAILURE@@",
        "the deletion audit is incomplete: 58 of 161 dispositions repeat one TEMPLATE sentence")
    for label, text in (
            ("revision_audit", pp.revision_audit_prompt(sb, "r1_a2_audit", 1,
                                                        prior_failure=note)),
            ("revision_repair", pp.revision_repair_prompt(sb, "r1_a2_audit", 1, 2,
                                                          prior_failure=note))):
        check(f"F63 {label}: the previous failure is inlined",
              "PREVIOUS ATTEMPT FAILED" in text
              and "58 of 161 dispositions" in text,
              "note present" if "PREVIOUS ATTEMPT FAILED" in text else text[:120])
        check(f"F63 {label}: no unresolved placeholder survives",
              "@@PRIOR_FAILURE@@" not in text)
        first = (pp.revision_audit_prompt(sb, "r1_a2_audit", 1)
                 if label == "revision_audit"
                 else pp.revision_repair_prompt(sb, "r1_a2_audit", 1, 2))
        check(f"F63 {label}: a first attempt says so instead",
              "=== FIRST ATTEMPT ===" in first
              and "PREVIOUS ATTEMPT FAILED" not in first)


def main() -> int:
    try:
        test_only_selection()
        test_marker_aliases()
        test_chain_sandbox_marker()
        test_chain_sandbox_reentry()
        test_copy_into_readonly_destination()
        test_unchanged_is_not_a_no_work_closure()
        test_stamp_tree_skips_evidence_links()
        test_unreadable_copy_source_is_refused()
        test_rebuild_never_deletes_a_sandbox()
        test_move_failed_sandbox_keeps_the_original()
        test_p05_never_deletes_a_sandbox()
        test_deletion_audit_survives_a_token_rename()
        test_deletion_audit_is_still_document_scoped()
        test_positional_pairing_survives_a_token_rename()
        test_retried_chain_stages_are_told_what_failed()
        test_repair_verify_gate()
        test_repair_evidence()
        test_revalidate_chain()
        test_upstream_deps()
        test_legacy_audit()
        test_scoped_setup_chain_key()
        test_retention_matcher()
        test_chain_selfcheck()
        test_repair_reporting()
        test_named_gaps()
        test_repair_baseline_digest()
        test_pkg_and_leftovers()
        test_repair_round_findings()
    finally:
        import shutil
        for d in TMPDIRS:
            pp.rmtree_force(d, ignore_errors=True)
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
        return 1
    print("ALL WAVE-1 REGRESSION CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
