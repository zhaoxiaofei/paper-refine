#!/usr/bin/env python3
"""Regression checks for the 2026-12-24 iteration-01 verified wave (F01-F79)."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

WS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "fb20261224_pp", WS / "paper_refine_pipeline.py")
pp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pp
spec.loader.exec_module(pp)

FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f" -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix):
    p = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(p)
    return p


def _write(p: Path, text: str):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def test_numeric_overcap_repair_gate():
    print("\n== F07/F21: over-cap word growth is a mechanical repair regression ==")
    before = {"lengths": {"rows": [
        {"document": "m.docx", "section": "main text", "words": 3750,
         "cap": 3750, "over_limit": False}], "over_limit": []}}
    after = {"lengths": {"rows": [
        {"document": "m.docx", "section": "main text", "words": 3758,
         "cap": 3750, "over_limit": True}], "over_limit": [
        {"document": "m.docx", "section": "main text", "words": 3758,
         "cap": 3750, "over_limit": True}]}}
    delta = pp.stage_evidence_delta(before, after)
    problems = pp.repair_regression_problems(delta)
    check("over_cap_words records 0 -> 8", delta["over_cap_words"] == {
        "before": 0, "after": 8}, str(delta["over_cap_words"]))
    check("word growth over the cap fails the mechanical gate",
          any("words over the length cap" in p for p in problems), str(problems))


def test_repair_introduced_overcap_withholds_candidate():
    print("\n== F06/F76: an over-cap repair regression withholds the candidate ==")
    sb = scratch("fb_overcap_") / "writer"
    out = sb / "rewritten"
    out.mkdir(parents=True)
    (sb / "PROMPT.md").write_text("mandate")
    (sb / "source").mkdir()
    (sb / "source" / "ev.txt").write_text("n = 20")
    (out / "letter.md").write_text("n = 10\n")
    rec = {"id": "r1_wstruct1", "kind": "rewrite", "round": 1,
           "write_retry_policy": {"retries": 0, "retry_backoff": 0,
                                  "retry_backoff_max": 0}}
    calls = []

    def fake(sb_, rec_, cmd, timeout, *args):
        calls.append(rec_["kind"])
        if rec_["kind"] == "write-audit":
            pp.write_json_atomic(sb_ / "AUDIT.json", {"rows": [{
                "id": "RP-1", "file": "letter.md", "location": "line 1",
                "wrong": "n = 10", "correct": "n = 20",
                "basis": "source/ev.txt", "evidence": "source records n = 20",
                "edit": "replace"}], "blocked": []})
        elif rec_["kind"] == "write-repair":
            p = sb_ / "artifact" / "letter.md"
            p.write_text("n = 20 plus extra words\n")
            pp.write_json_atomic(sb_ / "LEDGER.json", {"rows": [{
                "id": "RP-1", "verdict": "confirmed",
                "reason": "re-read source/ev.txt and artifact/letter.md",
                "before": "n = 10", "after": "n = 20 plus extra words"}]})
        return {"rc": 0, "dur": 0, "error": None}

    before_ev = {"lengths": {"rows": [
        {"document": "letter.md", "section": "main text", "words": 3750,
         "cap": 3750, "over_limit": False}], "over_limit": []}}
    after_ev = {"lengths": {"rows": [
        {"document": "letter.md", "section": "main text", "words": 3760,
         "cap": 3750, "over_limit": True}], "over_limit": [
        {"document": "letter.md", "section": "main text", "words": 3760,
         "cap": 3750, "over_limit": True}]}}
    with mock.patch.object(pp, "_execute_attempt_raw", side_effect=fake), \
            mock.patch.object(pp, "code_side_evidence", side_effect=[
                before_ev, after_ev]):
        result = pp.audit_write_output(sb, rec, ["stub"], 10, ctx=object())
    adv = result.get("author_work_advisory") or []
    check("the over-cap repaired candidate is withheld and kept bytes are pre-repair",
          result.get("status") == "done"
          and result.get("withheld_candidate") is True
          and any(isinstance(x, dict) and x.get("id") == "REPAIR-REGRESSION"
                  for x in adv)
          and (out / "letter.md").read_text() == "n = 10\n",
          f"status={result.get('status')} adv={adv} calls={calls}")
    check("verification is skipped after the mechanical regression",
          calls == ["write-audit", "write-repair"], str(calls))


def test_verify_prompt_closes_rejected_rows():
    print("\n== F08/F77: repair verifier treats evidenced rejections as closed ==")
    d = scratch("fb_verifyprompt_")
    prompt = pp.revision_verify_prompt(
        d, "r1_repair_verify", 1, 2, confirmed_ids=["RP-001"],
        rejected_rows=[{"id": "RP-002", "reason": "cannot confirm quote"}])
    check("prompt names one confirmed row and the rejected row as closed",
          "1 confirmed row(s)" in prompt and "RP-001" in prompt
          and "RP-002" in prompt and "CLOSED" in prompt
          and "Do not report a rejected row" in prompt,
          prompt[:600])


def test_misc_small_fixes():
    print("\n== F28/F33/F38/F41/F45/F47/F48/F49/F54/F55/F58/F60 ==")
    ctx = SimpleNamespace(state={
        "view_transform_warnings": {}},
        cfg={})
    import hashlib
    h = hashlib.sha256(b"seed|target").hexdigest()[:12]
    ctx.state["view_transform_warnings"][f"1:v:{h}"] = [
        "submit-secret-0xdeadbeef.docx (judge view f0003.docx): metadata could not be "
        "blanked; blanked in the judge view"]
    note = pp.judge_view_omission_note(ctx, 1, "v", 1, {}, seed="seed")
    check("F28 the judge prompt shows the anonymous view name, not the source path",
          "submit-secret" not in note and "f0003.docx" in note, note)

    check("F33 JSON null champion_audit keeps the on-with-both-judged default",
          pp.write_audit_policy({"champion_audit": None}, None,
                                "champion_audit") == "on-with-both-judged")
    check("F38 venue_id_of accepts a config dict",
          pp.venue_id_of({"venue": "frontiers-in-genetics"})
          == "frontiers-in-genetics")
    rows = pp.truncated_identifier_rows([
        ("a.md", "id abc123456789 here"),
        ("b.md", "full abc123456789deadbeef value")])
    check("F41 a 12-char truncated identifier prefix is reported",
          any("12 hex" in str(r.get("evidence") or "") for r in rows), str(rows)[:300])

    md = pp.judge_conflicts_markdown({
        "round": 1, "counts": {"total": 0, "blocker": 0, "major": 0, "minor": 0},
        "conflicts": [{"id": "C-1", "kind": "score", "severity": "major",
                       "member": "a2", "opponent": "wstruct1", "summary": "x",
                       "manual_check": "y"}]})
    check("F45 renderer recounts a stale zero total",
          "1 conflict(s)" in md and "0 conflict(s)" not in md, md[:300])
    probs = pp.manifest_record_problems({"schema": 1, "decision": []})
    check("F47 a non-object decision member reports an invariant problem",
          isinstance(probs, list) and any("decision is list" in p for p in probs),
          str(probs))

    tex = pp._rewrite_view_references(
        "\\bibliography{main}", "main.tex", "f0001.tex",
        {"main.tex": "f0001.tex", "main.bib": "f0002.bib"})
    check("F48 a same-stem .bib is rewritten in the judge view",
          "f0002" in tex and "{main}" not in tex, tex)

    d = scratch("fb_tokenrefs_")
    _write(d / "main-0xabc.tex", "root\n")
    _write(d / "sub" / "main.tex", "local\n")
    _write(d / "sub" / "notes.txt", "see main.tex\n")
    pp._rewrite_token_refs(d, {"main.tex": "main-0xabc.tex"})
    check("F49 a local same-named file is not rewritten across directories",
          (d / "sub" / "notes.txt").read_text() == "see main.tex\n",
          (d / "sub" / "notes.txt").read_text())

    rec = {"residual": {"path": "/r/runs/r1/revised_prerepair/main.docx"},
           "format_fix": ["bad"]}
    pp._remap_retokenized_paths(
        rec, d, {}, extra_path_map={
            "/r/runs/r1/revised": "/r/runs/r1/revised_postrepair"})
    check("F54/F55 path remap preserves revised_prerepair and malformed format_fix",
          rec["residual"]["path"].endswith("/revised_prerepair/main.docx")
          and rec["format_fix"] == ["bad"], str(rec))

    d2 = scratch("fb_modes_")
    p = d2 / "doc.md"
    _write(p, "see old.tex\n")
    os.chmod(p, 0o444)
    pp._rewrite_token_refs(d2, {"old.tex": "old-0xabc.tex"})
    check("F58 token rewrite preserves the original read-only mode",
          stat.S_IMODE(p.stat().st_mode) == 0o444
          and "old-0xabc.tex" in p.read_text(),
          oct(stat.S_IMODE(p.stat().st_mode)))
    snap = pp._snapshot_token_text_files(d2)
    os.chmod(p, 0o644)
    p.write_text("changed\n")
    pp._restore_token_text_files(d2, snap)
    check("F58 rollback restores both bytes and mode",
          p.read_text() == "see old-0xabc.tex\n"
          and stat.S_IMODE(p.stat().st_mode) == 0o444,
          oct(stat.S_IMODE(p.stat().st_mode)))

    mapping, problems = pp.validate_document_items({"items": [
        {"path": "main.docx", "role": "main_manuscript", "submission": True},
        {"path": "main.docx", "role": "main_manuscript", "submission": False}]})
    check("F60 conflicting submission flags are rejected",
          bool(problems) and "submission flags" in " ".join(problems),
          str(problems))

    a, b = scratch("fb_symlink_a_"), scratch("fb_symlink_b_")
    (a / "x").write_text("x")
    (b / "x").write_text("x")
    os.symlink("target-one", a / "link")
    os.symlink("target-two", b / "link")
    check("F37 compact tree digest includes symlink targets",
          pp._compact_tree_digest(a) != pp._compact_tree_digest(b))


def _build_judge_root(tmp: Path):
    src = tmp / "source"
    (src / "raw-data").mkdir(parents=True)
    (src / "manuscript-b.md").write_text("# Title\n\nBody.\n")
    (src / "refs-b.bib").write_text("@article{x}\n")
    root = tmp / "root"
    (root / "runs").mkdir(parents=True)
    (root / "reports").mkdir()
    shutil.copytree(src, root / "non-revised")
    pristine = root / "non-revised"
    ctx = pp.Ctx(root)
    ctx.cfg = {"rounds": 1, "judges": 1, "rewrites": [1], "revises": [0],
               "integrators": 0, "source": str(src), "champion_audit": "on"}
    ctx.state = {"version": pp.STATE_VERSION, "runs": {}, "rounds": {}, "pinned": [],
                 "log": [], "source_manifest": pp.hash_manifest(pristine),
                 "original_digest": pp.corpus_tree_digest(pristine),
                 "original_content_fingerprint":
                     pp.corpus_content_set_fingerprint([(pristine, "", ())]),
                 "judge_salt": "anonsalt", "config": ctx.cfg, "source": str(src)}
    a1 = pp.rid_a1(1)
    shutil.copytree(pristine, root / "runs" / a1 / "base")
    rec = ctx.register(a1, "a1", 1, f"runs/{a1}", source_id=pp.ORIGINAL_ID)
    rec["status"] = "done"
    rec["corpus_digest"] = pp.recompute_corpus_digest(ctx, 1, "a1")
    rec["content_fingerprint"] = pp.corpus_content_fingerprint(ctx, 1, "a1")
    rid = pp.rid_for_fresh(1, "wstruct1")
    out = root / "runs" / rid / "rewritten"
    out.mkdir(parents=True)
    (out / "manuscript-b.md").write_text("# Title\n\nAlt body.\n")
    r2 = ctx.register(rid, "rewrite", 1, f"runs/{rid}", produces="wstruct1",
                      source_id="a1")
    r2["status"] = "done"
    r2["corpus_digest"] = pp.recompute_corpus_digest(ctx, 1, "wstruct1")
    r2["content_fingerprint"] = pp.corpus_content_fingerprint(ctx, 1, "wstruct1")
    ctx.save_state()
    return ctx


def test_judge_prompt_invalidation_and_agents_plan():
    print("\n== F27/F53/F78: judge prompt invalidation and champion session plans ==")
    tmp = scratch("fb_judgeprompt_")
    ctx = _build_judge_root(tmp)
    field, _ = pp.build_field(ctx, 1)
    ids = pp.materialize_judges(ctx, 1, field)
    rec = ctx.run(ids[0])
    check("F27 judge creation records the prompt hash and code digest",
          bool(rec.get("prompt_sha256")) and bool(rec.get("pipeline_code_digest")),
          str({k: rec.get(k) for k in ("prompt_sha256", "pipeline_code_digest")}))
    old_sha = rec["prompt_sha256"]
    pp.write_json_atomic(ctx.sandbox_of(rec) / pp.SCORES_FILE,
                         {"run_id": ids[0], "comparisons": []})
    rec["prompt_sha256"] = "0" * 64
    ctx.save_state()
    pp.materialize_judges(ctx, 1, field)
    rec = ctx.run(ids[0])
    check("F78 a changed prompt hash marks the existing session stale",
          rec.get("status") == "stale"
          and "prompt/config" in str(rec.get("stale_reason") or ""),
          f"status={rec.get('status')} reason={rec.get('stale_reason')} old={old_sha[:8]}")
    only_a = pp.parse_only_spec("champion_audit")
    plan_a = pp.agent_session_plan(ctx, only_a)
    entries_a = [s for row in plan_a for s in row["producing"]]
    check("F53 agents --only champion_audit lists the champion audit session",
          any(s.get("id") == pp.rid_champion_audit(1)
              and s.get("stage") == "champion_audit" for s in entries_a),
          str([s.get("id") for s in entries_a]))
    for sel, want in (("champion_repair", pp.rid_champion_repair(1)),
                      ("post_repair_judge", None)):
        plan = pp.agent_session_plan(ctx, pp.parse_only_spec(sel))
        entries = [s for row in plan for s in row["producing"]]
        ok = any(s.get("id") == want for s in entries) if want else any(
            s.get("stage") == sel for s in entries)
        check(f"F53 agents --only {sel} lists its champion session(s)", ok,
              str([(s.get('id'), s.get('stage')) for s in entries]))


def test_sync_code_resets_blocked_champion_and_reaudits():
    print("\n== F04/F75: sync-code resets a stale blocked champion record ==")
    tmp = scratch("fb_synccode_")
    src = tmp / "source"
    src.mkdir()
    (src / "submit-manuscript.md").write_text("Abstract\nBody.\n")
    root = tmp / "root"
    proc = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"),
                           "setup", "--source", str(src), "--root", str(root),
                           "--venue", "generic", "--rounds", "1"],
                          capture_output=True, text=True, timeout=120)
    check("fixture setup succeeds", proc.returncode == 0,
          (proc.stdout + proc.stderr)[-300:])
    state_path = root / "state.json"
    state = json.loads(state_path.read_text())
    state["runs"]["r1_champion_audit"] = {
        "id": "r1_champion_audit", "kind": "champion_audit", "round": 1,
        "sandbox": "runs/r1_champion_audit", "status": "failed",
        "attempts": 0, "stage_attempts": 0, "started": None,
        "finished": "2026-12-24T04:42:27+00:00", "last_error":
        "post-repair verification found unresolved defects; author action required",
        "champion_pre": "a2", "champion_pre_digest": "d" * 64,
        "blocked_author_work": [{"id": "V-001", "issue": "over cap"}],
        "write_quality": {"status": "blocked", "author_work_advisory": [{"id": "B-1"}]},
        "attempts_log": [{"attempt": 1, "ok": False,
                          "moved_at": "2026-12-24T04:42:28+00:00"}],
        "created": "2026-12-24T04:12:19+00:00",
    }
    state_path.write_text(json.dumps(state))
    sync = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"),
                           "sync-code", "--root", str(root)],
                          capture_output=True, text=True, timeout=120)
    state2 = json.loads(state_path.read_text())
    rec = state2["runs"]["r1_champion_audit"]
    check("sync-code reports and resets the stale terminal champion record",
          sync.returncode == 0
          and "reset stale terminal champion audit" in sync.stdout
          and not rec.get("blocked_author_work")
          and rec.get("stale_terminal_reset_at"),
          f"rc={sync.returncode} out={sync.stdout[-400:]}")
    check("F16 attempt accounting is reconciled on sync-code reset",
          rec.get("attempts") == 1 and rec.get("stage_attempts") == 1
          and rec.get("attempts_done") == 1 and rec.get("started"),
          str({k: rec.get(k) for k in ("attempts", "stage_attempts",
                                       "attempts_done", "started")}))
    # Re-audit with a residual verification result falls back to the pre-repair
    # champion with an advisory instead of terminally blocking.
    ctx = pp.Ctx(root)
    ctx.load()
    rec = ctx.run("r1_champion_audit")
    rec["champion_pre_digest"] = pp.recorded_version_digest(ctx, 1, "a2")
    rec["blocked_author_work"] = [{"id": "V-001"}]
    rec["status"] = "failed"
    ctx.save_state()
    called = []

    def fake_writer(sb_, rec_, cmd, timeout, *args):
        called.append(rec_["kind"])
        sb_.mkdir(parents=True, exist_ok=True)
        if str(sb_).endswith("/audit"):
            pp.write_json_atomic(sb_ / "AUDIT.json", {
                "rows": [{"id": "CP-1", "file": "m.md", "location": "p1",
                          "wrong": "Body", "correct": "Repaired body",
                          "basis": "base", "edit": "replace",
                          "evidence": "read base/m.md"}], "blocked": []})
        elif str(sb_).endswith("/repair"):
            art = sb_ / "artifact" / "m.md"
            if art.is_file():
                os.chmod(art, 0o644)
                art.write_text("# T\n\nRepaired body\n")
            pp.write_json_atomic(sb_ / "LEDGER.json", {"rows": [{
                "id": "CP-1", "verdict": "confirmed",
                "reason": "re-read base/m.md and artifact/m.md",
                "before": "Body", "after": "Repaired body"}]})
        elif str(sb_).endswith("/verification"):
            pp.write_json_atomic(sb_ / "AUDIT.json", {
                "rows": [{"id": "V-001", "file": "m.md", "location": "p1",
                          "wrong": "Repaired body", "correct": "Body",
                          "basis": "over cap", "edit": "trim",
                          "evidence": "counted"}], "blocked": []})
        return {"rc": 0, "dur": 0, "error": None}

    def fake_stage(c, r, pre, sb):
        sb.mkdir(parents=True, exist_ok=True)
        (sb / pp.CHAMPION_DIR).mkdir(exist_ok=True)
        (sb / pp.CHAMPION_DIR / "m.md").write_text("# T\n\nBody\n")

    with mock.patch.object(pp, "_stage_champion_inputs", side_effect=fake_stage), \
            mock.patch.object(pp, "recorded_version_digest", return_value="d" * 64), \
            mock.patch.object(pp, "_execute_attempt_raw", side_effect=fake_writer):
        chain = pp.champion_audit_chain(ctx, 1, "a2", cmd=["stub"], timeout=1,
                                        retries=0, retry_backoff=0,
                                        retry_backoff_max=0)
    rec = ctx.run("r1_champion_audit")
    check("F75 the stale blocked champion is re-audited, residual withheld, pre-repair kept",
          chain.get("post_champion") is None and len(called) >= 2
          and rec.get("author_work_advisory")
          and not rec.get("blocked_author_work"),
          f"chain={chain} called={called} adv={rec.get('author_work_advisory')}")
    check("F16 re-audit appends attempt 2 instead of overwriting attempt 1",
          rec.get("attempts") == 2 and rec.get("attempts_done") == 2
          and rec.get("stage_attempts") == 2
          and [e.get("attempt") for e in (rec.get("attempts_log") or [])] == [1, 2],
          str({k: rec.get(k) for k in ("attempts", "attempts_done",
                                       "stage_attempts")})
          + f" log={[e.get('attempt') for e in (rec.get('attempts_log') or [])]}")


def test_postcheck_requires_write_quality_and_surfaces_advisory():
    print("\n== F13/F19: champion postcheck requires write_quality and warns advisory ==")
    tmp = scratch("fb_champpost_")
    root = tmp / "root"
    sb = root / "runs" / "r1_champion_audit"
    (sb / pp.CHAMPION_DIR).mkdir(parents=True)
    (sb / pp.CHAMPION_DIR / "m.md").write_text("Body\n")
    (sb / "CHAMPION_AUDIT_PROMPT.md").write_text("prompt\n")
    (sb / pp.MARKER_FILE).write_text(json.dumps({
        "stage": "champion_audit", "run_id": "r1_champion_audit",
        "status": "complete"}))
    rec = {"id": "r1_champion_audit", "kind": "champion_audit", "round": 1,
           "sandbox": "runs/r1_champion_audit"}
    ctx = SimpleNamespace(sandbox_of=lambda r: sb, run=lambda rid: None,
                          runs_dir=root / "runs", root=root)
    ok, errs, warns, _ = pp.postcheck_champion_audit(ctx, rec)
    check("F13 a missing write_quality receipt is rejected by the postcheck",
          not ok and any("write_quality" in e for e in errs), str(errs))
    _wq = {"status": "done", "role": "champion_audit",
           "artifact_digest": pp._write_owned_digest(sb / pp.CHAMPION_DIR),
           "audited_digest": pp._write_owned_digest(sb / pp.CHAMPION_DIR)}
    _wq["_pipeline_receipt_mac"] = pp._write_receipt_mac(_wq, sb)
    rec["write_quality"] = _wq
    rec["author_work_advisory"] = [{"id": "V-001", "issue": "residual"}]
    rec["champion_withheld"] = {"reason": "withheld"}
    ok, errs, warns, _ = pp.postcheck_champion_audit(ctx, rec)
    check("F19 the postcheck surfaces the author-work advisory as warnings",
          ok and any("author-work advisory" in w for w in warns)
          and any("withheld" in w for w in warns), str(warns))


def test_run_decide_with_registered_early_stop():
    print("\n== F29/F79: run-decide with --stop-after-no-progress writes decision.json ==")
    tmp = scratch("fb_rundecide_stop_")
    src = tmp / "source"
    (src / "raw-data").mkdir(parents=True)
    (src / "manuscript-b.md").write_text("title\n")
    (src / "raw-data" / "data.tsv").write_text("a\tb\n")
    root = tmp / "root"
    setup = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
                            "--source", str(src), "--root", str(root),
                            "--rounds", "2", "--judges", "1", "--rewrites", "1",
                            "--revises", "1", "--stop-after-no-progress", "1",
                            "--venue", "generic"],
                           capture_output=True, text=True, timeout=300)
    check("setup accepts the early-stop configuration", setup.returncode == 0,
          (setup.stdout + setup.stderr)[-300:])
    stub = WS / ".paper_test" / "stub_agent.py"
    zero = WS / ".paper_test" / "test_redesign_v3.py"
    proc = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"),
                           "run-decide", "--root", str(root), "--jobs", "4",
                           "--agent-cmd", json.dumps([sys.executable, str(stub)]),
                           "--judge-agent-cmd", json.dumps(
                               [sys.executable, str(zero), "--as-zero-judge"]),
                           "--retries", "0", "--retry-backoff", "0"],
                          capture_output=True, text=True, timeout=600)
    decision_path = root / "reports" / "decision.json"
    dj = {}
    if decision_path.is_file():
        dj = json.loads(decision_path.read_text())
    check("run-decide exits 0 and writes decision.json for the stopped round",
          proc.returncode == 0 and decision_path.is_file()
          and (dj.get("stopped_early") or {}).get("after_round") == 1,
          f"rc={proc.returncode} stopped={dj.get('stopped_early')} "
          f"out={(proc.stdout + proc.stderr)[-400:]}")


def test_verify_only_residual_does_not_repair():
    print("\n== R01: verify_only residual finalizes withheld result without repair ==")
    for repair in (True, False):
        root = scratch(f"rf_r01_{repair}_")
        sb = root / "runs" / "r1_wstruct1"
        out = sb / "rewritten"
        out.mkdir(parents=True)
        (sb / "PROMPT.md").write_text("mandate")
        (sb / "source").mkdir()
        (sb / "source" / "ev.txt").write_text("n = 20")
        (out / "letter.md").write_text("n = 10\n")
        rec = {"id": "r1_wstruct1", "kind": "rewrite", "round": 1,
               "write_retry_policy": {"retries": 0, "retry_backoff": 0,
                                      "retry_backoff_max": 0}}
        calls = []

        def fake(sb_, rec_, cmd, timeout, *args):
            calls.append(rec_["kind"])
            if str(sb_).endswith("/audit"):
                pp.write_json_atomic(sb_ / "AUDIT.json", {
                    "rows": [{"id": "RP-1", "file": "letter.md", "location": "line 1",
                              "wrong": "n = 10", "correct": "n = 20",
                              "basis": "source/ev.txt",
                              "evidence": "source records n = 20", "edit": "replace"}],
                    "blocked": []})
            elif str(sb_).endswith("/repair"):
                pp.write_json_atomic(sb_ / "LEDGER.json", {"rows": [{
                    "id": "RP-1", "verdict": "confirmed",
                    "reason": "re-read source/ev.txt and artifact/letter.md",
                    "before": "n = 10", "after": "n = 20"}]})
            elif str(sb_).endswith("/verification"):
                pp.write_json_atomic(sb_ / "AUDIT.json", {"rows": [], "blocked": []})
            return {"rc": 0, "dur": 0, "error": None}

        with mock.patch.object(pp, "_execute_attempt_raw", side_effect=fake):
            result = pp.audit_write_output(sb, rec, ["stub"], 10,
                                           output_rel="rewritten", verify_only=True,
                                           repair=repair, ctx=object())
        saved = pp.read_json(sb / pp.WRITE_QUALITY_DIR / "RESULT.json",
                             revive=False, lenient=True) or {}
        check(f"R01 repair={repair}: verify_only never launches repair/verification",
              calls == ["write-audit"], str(calls))
        check(f"R01 repair={repair}: withheld result is done without an error",
              result.get("status") == "done"
              and result.get("withheld_candidate") is True
              and not result.get("error")
              and bool(result.get("author_work_advisory")),
              str({k: result.get(k) for k in ("status", "withheld_candidate", "error", "author_work_advisory")}))
        check(f"R01 repair={repair}: RESULT.json matches and bytes are unchanged",
              saved.get("status") == "done"
              and not saved.get("error")
              and (out / "letter.md").read_text() == "n = 10\n",
              str({k: saved.get(k) for k in ("status", "error")}))


def test_post_repair_judge_prompt_drift_rebuilds():
    print("\n== R02: post-repair judge reuse checks prompt/config/code digests ==")
    tmp = scratch("rf_r02_")
    ctx = _build_judge_root(tmp)
    r1 = pp.rid_champion_repair(1)
    sb = ctx.runs_dir / r1
    pkg = sb / pp.CHAMPION_POST_DIR
    pkg.mkdir(parents=True)
    (pkg / "manuscript-b.md").write_text("# Title\n\nRepaired body.\n")
    rec = ctx.register(r1, "champion_repair", 1, f"runs/{r1}",
                       produces=pp.CHAMPION_REPAIRED_ID)
    rec.update(status="done",
               corpus_digest=pp.recompute_corpus_digest(
                   ctx, 1, pp.CHAMPION_REPAIRED_ID),
               content_fingerprint=pp.corpus_content_fingerprint(
                   ctx, 1, pp.CHAMPION_REPAIRED_ID),
               corpus_rule_version=pp.BOOKKEEPING_RULE_VERSION)
    ctx.save_state()
    ids = pp.materialize_post_repair_judges(ctx, 1, "a1", pp.CHAMPION_REPAIRED_ID)
    rid = ids[0]
    jrec = ctx.run(rid)
    jsb = ctx.runs_dir / rid
    old_prompt = (jsb / "PROMPT.md").read_text()
    jrec["prompt_sha256"] = "0" * 64
    jrec["pipeline_code_digest"] = "1" * 64
    jrec["contract"] = "OLD_CONTRACT"
    jrec["prompt_contract"] = "OLD_CONTRACT"
    ctx.save_state()
    (jsb / "PROMPT.md").write_text("OLD STALE PROMPT\n")
    pp.materialize_post_repair_judges(ctx, 1, "a1", pp.CHAMPION_REPAIRED_ID)
    jrec2 = ctx.run(rid)
    prompt2 = (jsb / "PROMPT.md").read_text()
    check("R02 prompt/config/code drift invalidates a reused post-repair judge",
          jrec2.get("prompt_sha256") != "0" * 64
          and jrec2.get("pipeline_code_digest") != "1" * 64
          and jrec2.get("contract") == pp.JUDGE_CONTRACT_VERSION
          and prompt2 != "OLD STALE PROMPT\n"
          and old_prompt == prompt2,
          f"prompt_sha={str(jrec2.get('prompt_sha256'))[:8]} "
          f"contract={jrec2.get('contract')}")


def test_attempts_done_backfilled_on_reset():
    print("\n== R03: stale champion reset backfills attempts_done ==")
    rec = {
        "id": "r1_champion_audit", "kind": "champion_audit", "round": 1,
        "sandbox": "runs/r1_champion_audit", "status": "failed",
        "attempts": 0, "stage_attempts": 0, "started": None,
        "blocked_author_work": [{"id": "V-001"}],
        "attempts_log": [{"attempt": 1, "ok": False,
                          "moved_at": "2026-12-24T04:42:28+00:00"},
                         {"attempt": 2, "ok": False}],
        "created": "2026-12-24T04:12:19+00:00",
    }
    ctx = SimpleNamespace(state={"runs": {"r1_champion_audit": rec}},
                          logs=[], log=lambda *a, **k: ctx.logs.append((a, k)))
    reopened = pp.reset_stale_blocked_champion_audits(ctx, "2026-12-24T16:00:00Z")
    check("R03 reset backfills attempts_done from the attempt history",
          reopened == ["r1_champion_audit"]
          and rec.get("attempts") == 2
          and rec.get("stage_attempts") == 2
          and rec.get("attempts_done") == 2,
          str({k: rec.get(k) for k in ("attempts", "stage_attempts", "attempts_done")}))
    rec["status"] = "done"
    pp.bump_attempt(rec)
    pp.bump_stage_attempt(rec)
    pp.record_attempt(ctx, rec, True, [], [], source="champion-audit")
    check("R03 re-audit numbers the new attempt 3 and appends history",
          rec.get("attempts") == 3
          and rec.get("attempts_done") == 3
          and [e.get("attempt") for e in rec.get("attempts_log") or []] == [1, 2, 3],
          f"attempts={rec.get('attempts')} done={rec.get('attempts_done')} "
          f"log={[e.get('attempt') for e in rec.get('attempts_log') or []]}")
    # An already higher attempts_done must never go backwards.
    rec2 = {"id": "r1_champion_audit", "kind": "champion_audit", "round": 1,
            "sandbox": "runs/r1_champion_audit", "status": "failed",
            "attempts": 0, "stage_attempts": 0, "attempts_done": 5,
            "blocked_author_work": [{"id": "V-001"}],
            "attempts_log": [{"attempt": 1, "ok": False}]}
    ctx2 = SimpleNamespace(state={"runs": {"r1_champion_audit": rec2}},
                           logs=[], log=lambda *a, **k: None)
    pp.reset_stale_blocked_champion_audits(ctx2, "2026-12-24T16:00:00Z")
    check("R03 reset never lowers an existing attempts_done",
          rec2.get("attempts_done") == 5, str(rec2.get("attempts_done")))


def test_template_rewrite_ctx_runs_regression_gate():
    print("\n== R04: template_rewrite sandbox resolves ctx and gates over-cap repair ==")
    tmp = scratch("rf_r04_")
    src = tmp / "source"
    src.mkdir()
    (src / "submit-manuscript.md").write_text("Abstract\nBody.\n")
    root = tmp / "root"
    proc = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"),
                           "setup", "--source", str(src), "--root", str(root),
                           "--venue", "generic", "--rounds", "1"],
                          capture_output=True, text=True, timeout=120)
    check("R04 fixture setup succeeds", proc.returncode == 0,
          (proc.stdout + proc.stderr)[-300:])
    (root / "runs" / "r1_wstruct1").mkdir(parents=True, exist_ok=True)
    tr_ctx = pp.write_quality_ctx(root / "template_rewrite")
    run_ctx = pp.write_quality_ctx(root / "runs" / "r1_wstruct1")
    check("R04 both template_rewrite and runs sandboxes resolve a Ctx",
          tr_ctx is not None and run_ctx is not None,
          f"template={tr_ctx!r} runs={type(run_ctx).__name__}")
    sb = root / "template_rewrite"
    out = sb / "out"
    out.mkdir(parents=True)
    (sb / "PROMPT.md").write_text("mandate")
    (sb / "source").mkdir()
    (sb / "source" / "ev.txt").write_text("n = 20")
    (out / "letter.md").write_text("n = 10\n")
    rec = {"id": "template_rewrite", "kind": "template-rewrite", "round": 0,
           "write_retry_policy": {"retries": 0, "retry_backoff": 0,
                                  "retry_backoff_max": 0}}
    calls = []

    def fake(sb_, rec_, cmd, timeout, *args):
        calls.append(rec_["kind"])
        if str(sb_).endswith("/audit"):
            pp.write_json_atomic(sb_ / "AUDIT.json", {
                "rows": [{"id": "RP-1", "file": "letter.md", "location": "line 1",
                          "wrong": "n = 10", "correct": "n = 20",
                          "basis": "source/ev.txt",
                          "evidence": "source records n = 20", "edit": "replace"}],
                "blocked": []})
        elif str(sb_).endswith("/repair"):
            p = sb_ / "artifact" / "letter.md"
            p.write_text("n = 20 plus extra words\n")
            pp.write_json_atomic(sb_ / "LEDGER.json", {"rows": [{
                "id": "RP-1", "verdict": "confirmed",
                "reason": "re-read source/ev.txt and artifact/letter.md",
                "before": "n = 10", "after": "n = 20 plus extra words"}]})
        return {"rc": 0, "dur": 0, "error": None}

    before_ev = {"lengths": {"rows": [
        {"document": "letter.md", "section": "main text", "words": 3750,
         "cap": 3750, "over_limit": False}], "over_limit": []}}
    after_ev = {"lengths": {"rows": [
        {"document": "letter.md", "section": "main text", "words": 3760,
         "cap": 3750, "over_limit": True}], "over_limit": [
        {"document": "letter.md", "section": "main text", "words": 3760,
         "cap": 3750, "over_limit": True}]}}
    with mock.patch.object(pp, "_execute_attempt_raw", side_effect=fake), \
            mock.patch.object(pp, "code_side_evidence", side_effect=[before_ev, after_ev]):
        result = pp.audit_write_output(sb, rec, ["stub"], 10)
    adv = result.get("author_work_advisory") or []
    check("R04 template-rewrite over-cap repair is withheld by the mechanical gate",
          result.get("status") == "done"
          and result.get("withheld_candidate") is True
          and any(isinstance(x, dict) and x.get("id") == "REPAIR-REGRESSION"
                  for x in adv)
          and calls == ["write-audit", "write-repair"]
          and (out / "letter.md").read_text() == "n = 10\n",
          f"status={result.get('status')} adv={adv} calls={calls}")


def test_cover_letter_total_cap_counts_over_cap_words():
    print("\n== R05: cover-letter total_words/total_max overage is counted ==")
    row_before = {"document": "cover.docx", "section": "cover letter", "words": 400,
                  "cap": None, "total_words": 600, "total_max": 500,
                  "over_limit": True, "over_total_cap": True}
    row_after = dict(row_before, words=410, total_words=610)
    before = {"lengths": {"rows": [row_before], "over_limit": [row_before]}}
    after = {"lengths": {"rows": [row_after], "over_limit": [row_after]}}
    delta = pp.stage_evidence_delta(before, after)
    problems = pp.repair_regression_problems(delta)
    check("R05 cover-letter total growth over total_max is recorded",
          delta.get("over_cap_words") == {"before": 100, "after": 110},
          str(delta.get("over_cap_words")))
    check("R05 cover-letter total growth fails the mechanical gate",
          any("words over the length cap" in p for p in problems), str(problems))


def test_rev_history_drops_stale_submit_code_clauses():
    print("\n== R06: REV_HISTORY states code/ never ships with no live opt-in ==")
    hist = (WS / "revision_history" / "REV_HISTORY.md").read_text(encoding="utf-8")
    check("R06 stale submit_code live-policy and code/ opt-in clauses are gone",
          "unless the recorded `submit_code` policy says so" not in hist
          and "no opt-in switch, unlike `code/`" not in hist
          and "`code/` never ships" in hist,
          "")


def main() -> int:
    tests = [test_numeric_overcap_repair_gate,
             test_repair_introduced_overcap_withholds_candidate,
             test_verify_prompt_closes_rejected_rows,
             test_misc_small_fixes,
             test_judge_prompt_invalidation_and_agents_plan,
             test_sync_code_resets_blocked_champion_and_reaudits,
             test_postcheck_requires_write_quality_and_surfaces_advisory,
             test_run_decide_with_registered_early_stop,
             test_verify_only_residual_does_not_repair,
             test_post_repair_judge_prompt_drift_rebuilds,
             test_attempts_done_backfilled_on_reset,
             test_template_rewrite_ctx_runs_regression_gate,
             test_cover_letter_total_cap_counts_over_cap_words,
             test_rev_history_drops_stale_submit_code_clauses]
    try:
        for fn in tests:
            try:
                fn()
            except Exception as exc:                              # noqa: BLE001
                check(f"{fn.__name__} completed", False,
                      f"{type(exc).__name__}: {exc}")
    finally:
        for d in TMPDIRS:
            shutil.rmtree(d, ignore_errors=True)
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
        return 1
    print("ALL 2026-12-24 ITERATION-01 WAVE CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
