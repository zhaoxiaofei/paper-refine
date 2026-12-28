#!/usr/bin/env python3
"""Regression checks for the 2026-12-24 iteration-02 verified wave (F01-F60)."""
from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

WS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "fb20261224i2_pp", WS / "paper_refine_pipeline.py")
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


def write(p: Path, text: str):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _plan_row(f="letter.md", wrong="n = 10", correct="n = 20", rid="RP-1"):
    return {"id": rid, "file": f, "location": "line 1", "wrong": wrong,
            "correct": correct, "basis": "source/ev.txt",
            "evidence": "source records " + correct, "edit": "replace"}


class _WQ:
    def __init__(self, tmp, kind="rewrite", output="rewritten"):
        self.sb = tmp / "writer"
        self.out = self.sb / output
        self.out.mkdir(parents=True)
        (self.sb / "PROMPT.md").write_text("mandate", encoding="utf-8")
        (self.sb / "source").mkdir()
        (self.sb / "source" / "ev.txt").write_text("n = 20", encoding="utf-8")
        (self.out / "letter.md").write_text("n = 10\n", encoding="utf-8")
        self.rec = {"id": "r1_wstruct1", "kind": kind, "round": 1,
                    "write_retry_policy": {"retries": 0, "retry_backoff": 0,
                                           "retry_backoff_max": 0}}
        self.calls = []
        self.plan = [_plan_row()]
        self.initial_blocked = []
        self.repairs = {"letter.md": ("n = 10", "n = 20")}
        self.verify_rows = []
        self.verify_blocked = []

    def fake(self, sb, rec, cmd, timeout, *a, **k):
        self.calls.append(rec["kind"])
        if rec["kind"] == "write-audit":
            pp.write_json_atomic(sb / "AUDIT.json", {
                "rows": self.plan, "blocked": self.initial_blocked})
        elif rec["kind"] == "write-repair":
            for rel, (old, new) in self.repairs.items():
                fp = sb / "artifact" / rel
                os.chmod(fp, 0o644)
                fp.write_text(fp.read_text(encoding="utf-8").replace(old, new),
                              encoding="utf-8")
            pp.write_json_atomic(sb / "LEDGER.json", {"rows": [
                {"id": r["id"], "verdict": "confirmed",
                 "reason": "checked the cited source line",
                 "before": r["wrong"], "after": r["correct"]}
                for r in self.plan]})
        elif rec["kind"] == "write-verification":
            pp.write_json_atomic(sb / "AUDIT.json", {
                "rows": self.verify_rows, "blocked": self.verify_blocked})
        return {"rc": 0, "dur": 0, "error": None}


# --------------------------------------------------------------- F01/F02/F43/F44/F52
def test_identity_snapshot_and_conflict_refusal():
    print("\n== F01/F02: one process-wide module identity snapshot ==")
    old = pp._PROCESS_PIPELINE_IDENTITY
    try:
        pp._PROCESS_PIPELINE_IDENTITY = None
        calls = []
        real_manifest = pp.module_manifest

        def counting_manifest(d):
            calls.append(str(d))
            return {"paper_pipeline_parts": "a" * 64}

        with mock.patch.object(pp, "module_manifest", side_effect=counting_manifest):
            one = pp.pipeline_identity()
            two = pp.pipeline_identity()
        check("F02 pipeline_identity hashes the maintained modules once per process",
              len(calls) == 1 and one == two, f"calls={len(calls)}")
        two["modules"]["paper_pipeline_parts"] = "changed-by-caller"
        check("F02 callers cannot mutate the process identity snapshot",
              pp.pipeline_identity()["modules"]["paper_pipeline_parts"] == "a" * 64)

        # F01: refuse_foreign_pipeline compares the pinned snapshot, not a
        # fresh re-read after the maintained tree changed mid-invocation.
        fake_ident = {"path": str(WS / "paper_refine_pipeline.py"),
                      "sha256": "s" * 64, "version": pp.VERSION,
                      "modules": {"paper_pipeline_parts": "a" * 64}}
        pp._PROCESS_PIPELINE_IDENTITY = fake_ident
        try:
            with mock.patch.object(pp, "root_pipeline_staleness", return_value={
                    "recorded_modules": {"paper_pipeline_parts": "a" * 64},
                    "recorded_module_diffs": []}), \
                    mock.patch.object(pp, "running_pipeline_mismatch", return_value={
                        "mismatch": False, "unverifiable": False,
                        "frozen_differs": False}), \
                    mock.patch.object(pp, "module_manifest",
                                      side_effect=AssertionError("live re-read")):
                refused = None
                try:
                    pp.refuse_foreign_pipeline(SimpleNamespace(root=Path("/tmp/otherroot")),
                                               "decide")
                except SystemExit as exc:
                    refused = exc.code
            check("F01 decide-phase refusal uses the start-of-process manifest",
                  refused is None, refused)
        finally:
            pp._PROCESS_PIPELINE_IDENTITY = old
    finally:
        pp._PROCESS_PIPELINE_IDENTITY = old


def test_champion_audit_code_digest_reuse_and_reset_matrix():
    print("\n== F03/F44/F52: done champion-audit reuse requires the same code digest ==")
    tmp = scratch("i2_f03_")
    ctx = _build_judge_root(tmp)
    pre_digest = pp.recorded_version_digest(ctx, 1, "a1")
    rec = {
        "id": "r1_champion_audit", "kind": "champion_audit", "round": 1,
        "sandbox": "runs/r1_champion_audit", "status": "done",
        "champion_pre": "a1", "champion_pre_digest": pre_digest,
        "pipeline_code_digest": "old-code", "champion_post_champion": None,
        "attempts": 0, "stage_attempts": 0, "attempts_log": [],
    }
    ctx.state["runs"]["r1_champion_audit"] = rec
    ctx.save_state()
    audit_calls = []

    def fake_audit(sb, rec_, cmd, timeout, *a, **k):
        audit_calls.append(1)
        sb.mkdir(parents=True, exist_ok=True)
        (sb / pp.CHAMPION_DIR).mkdir(exist_ok=True)
        return {"status": "done", "sessions": [], "repairs": 0,
                "artifact_digest": "a", "audited_digest": "a"}

    def stage(c, r, pre, sb):
        sb.mkdir(parents=True, exist_ok=True)
        (sb / pp.CHAMPION_DIR).mkdir(exist_ok=True)
        (sb / pp.CHAMPION_DIR / "m.md").write_text("body\n", encoding="utf-8")

    with mock.patch.object(pp, "champion_code_digest", return_value="new-code"), \
            mock.patch.object(pp, "_stage_champion_inputs", side_effect=stage), \
            mock.patch.object(pp, "audit_write_output", side_effect=fake_audit), \
            mock.patch.object(pp, "recorded_version_digest", return_value=pre_digest):
        chan = pp.champion_audit_chain(ctx, 1, "a1", cmd=["stub"], timeout=1,
                                       retries=0, retry_backoff=0, retry_backoff_max=0)
        chan2 = pp.champion_audit_chain(ctx, 1, "a1", cmd=["stub"], timeout=1,
                                        retries=0, retry_backoff=0, retry_backoff_max=0)
    check("F44 an old-code done champion audit is re-audited once",
          len(audit_calls) == 1 and chan.get("reused") is False,
          f"calls={len(audit_calls)} chan={chan}")
    check("F03 a current-code done champion audit is reused on the next call",
          chan2.get("reused") is True and len(audit_calls) == 1, str(chan2))

    # F52: current-code terminal block stays; an old-code block resets.
    cur_code = pp.champion_code_digest()
    runs = {
        "cur": {"id": "cur", "kind": "champion_audit", "round": 1,
                "status": "failed", "blocked_author_work": [{"id": "A-1"}],
                "blocked_author_kind": "author_only",
                "pipeline_code_digest": cur_code, "last_error": "author work"},
        "old": {"id": "old", "kind": "champion_audit", "round": 1,
                "status": "failed", "blocked_author_work": [{"id": "V-1"}],
                "blocked_author_kind": "author_only",
                "pipeline_code_digest": "old-code", "last_error": "old block"},
    }
    rctx = SimpleNamespace(state={"runs": runs}, logs=[], save_state=lambda: None,
                           log=lambda *a, **k: None)
    reopened = pp.reset_stale_blocked_champion_audits(rctx, "2026-12-24T18:00:00Z")
    check("F52 current-code terminal block is preserved; old-code block resets",
          reopened == ["old"] and runs["cur"].get("blocked_author_work")
          and not runs["old"].get("blocked_author_work"), str(reopened))


# --------------------------------------------------------------- F05/F07/F08/F32/F33/F34/F55/F57
def test_champion_reason_receipt_and_panel_renderers():
    print("\n== F05/F07/F08/F32/F33/F34/F55/F57: reason, receipt, renderers, types ==")
    audit_rec = {"id": "r1_champion_audit", "kind": "champion_audit", "round": 1,
                 "status": "done",
                 "champion_withheld": {"reason": "post-repair residual withheld",
                                       "candidate_kept": "a2"},
                 "author_work_advisory": [{"id": "V-001"}]}
    cctx = SimpleNamespace(cfg={"champion_audit": "on"},
                           run=lambda rid: audit_rec if rid == "r1_champion_audit" else None)
    with mock.patch.object(pp, "champion_audit_chain",
                           return_value={"post_champion": None}):
        ok, _sel, block = pp.run_champion_post_repair_chain(
            cctx, 1, {"champion": "a2", "champion_rep": "a2"}, [], {"stats": {}},
            cmd=["stub"], timeout=1, retries=0, retry_backoff=0, retry_backoff_max=0)
    check("F05 a withheld champion repair records the withholding reason",
          ok and block.get("reason") == "post-repair residual withheld"
          and block.get("reason") != "no repairable champion defect", str(block))

    tmp = scratch("i2_f07_")
    root = tmp / "root"
    sb = root / "runs" / "r1_champion_audit"
    (sb / pp.CHAMPION_DIR).mkdir(parents=True)
    (sb / pp.CHAMPION_DIR / "m.md").write_text("body\n", encoding="utf-8")
    (sb / "CHAMPION_AUDIT_PROMPT.md").write_text("prompt\n", encoding="utf-8")
    (sb / pp.MARKER_FILE).write_text(json.dumps({
        "stage": "champion_audit", "run_id": "r1_champion_audit",
        "status": "complete"}), encoding="utf-8")
    rec = {"id": "r1_champion_audit", "kind": "champion_audit", "round": 1,
           "sandbox": "runs/r1_champion_audit"}
    pctx = SimpleNamespace(sandbox_of=lambda r: sb, run=lambda rid: None,
                           runs_dir=root / "runs", root=root)
    rec["write_quality"] = {"role": "champion_audit"}
    ok1, errs1, _w, _ = pp.postcheck_champion_audit(pctx, rec)
    ok2, errs2, _w, _ = pp.postcheck_champion_audit(
        pctx, dict(rec, write_quality={"status": "done", "role": "other"}))
    ok_dig, errs_dig, _w, _ = pp.postcheck_champion_audit(
        pctx, dict(rec, write_quality={"status": "done", "role": "champion_audit"}))
    _good_wq = {"status": "done", "role": "champion_audit",
                "artifact_digest": pp._write_owned_digest(sb / pp.CHAMPION_DIR),
                "audited_digest": pp._write_owned_digest(sb / pp.CHAMPION_DIR)}
    _good_wq["_pipeline_receipt_mac"] = pp._write_receipt_mac(_good_wq, sb)
    ok3, errs3, _w, _ = pp.postcheck_champion_audit(
        pctx, dict(rec, write_quality=_good_wq))
    check("F07/F55 status-less, wrong-role or digest-less receipts are rejected",
          not ok1 and any("status" in e for e in errs1)
          and not ok2 and any("role" in e for e in errs2)
          and not ok_dig and any("digest" in e for e in errs_dig) and ok3,
          f"{errs1} / {errs2} / {errs_dig} / {errs3}")

    withheld = {"post_repair": {
        "used": True, "applied": False, "pre_champion": "a2",
        "post_champion": None, "final_champion": "a2", "audit_mode": "on",
        "judges_per_side": 1, "reason": "post-repair residual withheld",
        "withheld": {"reason": "post-repair residual withheld",
                     "candidate_kept": "a2"},
        "author_work_advisory": [{"id": "V-001", "issue": "over cap"}]}}
    lines = "\n".join(pp.post_repair_panel_lines(1, withheld))
    check("F08 withheld-only post-repair renders no blank member or dead link",
          "post-repair residual withheld" in lines
          and "V-001" in lines
          and "vs ``" not in lines and "Pairwise defects for this panel" not in lines,
          lines[:400])
    for bad in ("bad", ["bad"]):
        try:
            t1 = "\n".join(pp.post_repair_panel_lines(
                1, {"post_repair": {"used": True, "pre_champion": "a2",
                                    "post_champion": "cr", "aggregate": bad}}))
            ok = "malformed" in t1
        except Exception as exc:                                  # noqa: BLE001
            t1, ok = f"{type(exc).__name__}: {exc}", False
        check(f"F32/F57 malformed post_repair aggregate {type(bad).__name__} degrades",
              ok, t1[:200])
        try:
            t2 = "\n".join(pp.audit_panel_lines(
                1, {"audit_panels": {"x": {"aggregate": bad}}}))
            ok2 = "malformed" in t2
        except Exception as exc:                                  # noqa: BLE001
            t2, ok2 = f"{type(exc).__name__}: {exc}", False
        check(f"F32/F57 malformed audit_panel aggregate {type(bad).__name__} degrades",
              ok2, t2[:200])
    try:
        t3 = "\n".join(pp.audit_panel_lines(
            1, {"audit_panels": {"x": {"aggregate": {"stats": "bad"}}}}))
        ok3 = "malformed" in t3
    except Exception as exc:                                      # noqa: BLE001
        t3, ok3 = f"{type(exc).__name__}: {exc}", False
    check("F32/F57 malformed audit_panel stats degrade without raising", ok3, t3[:200])

    root2 = scratch("i2_f33_")
    ctx = SimpleNamespace(root=root2, cfg={"venue": "x", "journal": "x",
                                           "article_type": "x"}, state={})
    fc = {"open_items": {}, "path": str(root2), "hygiene": {},
          "lengths": {"rows": [
              {"section": "main text", "words": True, "base": 10, "cap": 12},
              {"section": "cover letter", "words": 50, "total_words": True,
               "min": 10, "max": 60}]}}
    cert = {"notes": [], "blockers": [], "named_gaps": [],
            "package_findings": [], "certified": True, "submission_ready": True}
    doc = pp.final_clean_manifest(ctx, {}, fc, cert)
    _secs = doc.get("sections") or []
    check("F33 boolean word/total counts are rejected, not written as words",
          len(_secs) == 1 and _secs[0].get("section") == "cover letter"
          and _secs[0].get("words") == 50
          and "total_words" not in _secs[0]
          and all(not isinstance(r.get("words"), bool) for r in _secs),
          str(_secs))
    check("F34 boolean schema is not accepted as schema 1",
          bool(pp.manifest_record_problems({"schema": True, "sections": [],
                                            "submitted_set": []})))


# --------------------------------------------------------------- F09/F10/F11/F12/F13/F45/F46/F47/F59
def test_write_quality_fail_closed_advisory_and_selected_verification():
    print("\n== F09-F13/F45-F47/F59: repair gate and residual semantics ==")
    tmp = scratch("i2_f09_")
    fx = _WQ(tmp, kind="rewrite")
    with mock.patch.object(pp, "_execute_attempt_raw", side_effect=fx.fake), \
            mock.patch.object(pp, "code_side_evidence",
                              side_effect=RuntimeError("scan exploded")):
        res = pp.audit_write_output(fx.sb, fx.rec, ["stub"], 10, ctx=object())
    adv_ids = [x.get("id") for x in (res.get("author_work_advisory") or [])
               if isinstance(x, dict)]
    check("F09/F45 a gate-execution exception fails closed and withholds",
          res.get("status") == "done" and res.get("withheld_candidate") is True
          and "REPAIR-REGRESSION" in adv_ids
          and (fx.out / "letter.md").read_text() == "n = 10\n"
          and fx.calls == ["write-audit", "write-repair"],
          f"status={res.get('status')} ids={adv_ids} calls={fx.calls}")

    tmp2 = scratch("i2_f10_")
    fx2 = _WQ(tmp2, kind="rewrite")
    before_ev = {"lengths": {"rows": [
        {"document": "letter.md", "section": "main text", "words": 3750,
         "cap": 3750, "over_limit": False}], "over_limit": []}}
    after_ev = {"lengths": {"rows": [
        {"document": "letter.md", "section": "main text", "words": 3760,
         "cap": 3750, "over_limit": True}], "over_limit": [
        {"document": "letter.md", "section": "main text", "words": 3760,
         "cap": 3750, "over_limit": True}]}}
    with mock.patch.object(pp, "_execute_attempt_raw", side_effect=fx2.fake), \
            mock.patch.object(pp, "write_quality_ctx", return_value=None), \
            mock.patch.object(pp, "code_side_evidence",
                              side_effect=[before_ev, after_ev]):
        res2 = pp.audit_write_output(fx2.sb, fx2.rec, ["stub"], 10)
    check("F10/F45 unresolved ctx still runs the mechanical gate and withholds",
          res2.get("status") == "done" and res2.get("withheld_candidate") is True
          and (fx2.out / "letter.md").read_text() == "n = 10\n"
          and fx2.calls == ["write-audit", "write-repair"], str(res2.get("status")))

    tmp3 = scratch("i2_f11_")
    fx3 = _WQ(tmp3, kind="champion_audit", output="champion")
    fx3.initial_blocked = [{"id": "B-CARRY", "issue": "pre-existing author note",
                            "type": "carried_author_note"}]
    fx3.verify_rows = [_plan_row(wrong="n = 20", correct="n = 30", rid="RES-1")]
    with mock.patch.object(pp, "_execute_attempt_raw", side_effect=fx3.fake):
        res3 = pp.audit_write_output(fx3.sb, fx3.rec, ["stub"], 10, ctx=object())
    ids3 = [x.get("id") for x in (res3.get("author_work_advisory") or [])
            if isinstance(x, dict)]
    check("F11/F46 carried author notes survive alongside a residual advisory",
          res3.get("status") == "done" and "B-CARRY" in ids3 and "RES-1" in ids3
          and (fx3.out / "letter.md").read_text() == "n = 10\n", str(ids3))

    # R01: a repair-regression withholding must keep REPAIR-REGRESSION plus any
    # blocked/carried advisories and the mechanical-regression reason for every
    # writer kind (gate exception and over-cap delta paths).
    for _kind, _out in (("champion_audit", "champion"), ("rewrite", "rewritten")):
        _tmp = scratch(f"i2_r01_exc_{_kind}_")
        _fx = _WQ(_tmp, kind=_kind, output=_out)
        _fx.initial_blocked = [
            {"id": "B-CARRY", "issue": "pre-existing author note",
             "type": "carried_author_note"},
            {"id": "B-1", "issue": "blocked author item"}]
        with mock.patch.object(pp, "_execute_attempt_raw", side_effect=_fx.fake), \
                mock.patch.object(pp, "code_side_evidence",
                                  side_effect=RuntimeError("scan exploded")):
            _res = pp.audit_write_output(_fx.sb, _fx.rec, ["stub"], 10, ctx=object())
        _ids = [x.get("id") for x in (_res.get("author_work_advisory") or [])
                if isinstance(x, dict)]
        _reason = str(_res.get("withheld_reason") or "")
        check(f"R01 {_kind} gate exception preserves regression advisory and reason",
              _res.get("status") == "done" and _res.get("withheld_candidate") is True
              and "REPAIR-REGRESSION" in _ids and "B-CARRY" in _ids and "B-1" in _ids
              and "mechanical regression" in _reason
              and (_fx.out / "letter.md").read_text() == "n = 10\n",
              f"ids={_ids} reason={_reason!r}")

        _tmp2 = scratch(f"i2_r01_cap_{_kind}_")
        _fx2 = _WQ(_tmp2, kind=_kind, output=_out)
        _fx2.initial_blocked = [
            {"id": "B-CARRY", "issue": "pre-existing author note",
             "type": "carried_author_note"},
            {"id": "B-1", "issue": "blocked author item"}]
        _before = {"lengths": {"rows": [
            {"document": "letter.md", "section": "main text", "words": 3750,
             "cap": 3750, "over_limit": False}], "over_limit": []}}
        _after = {"lengths": {"rows": [
            {"document": "letter.md", "section": "main text", "words": 3760,
             "cap": 3750, "over_limit": True}], "over_limit": [
            {"document": "letter.md", "section": "main text", "words": 3760,
             "cap": 3750, "over_limit": True}]}}
        with mock.patch.object(pp, "_execute_attempt_raw", side_effect=_fx2.fake), \
                mock.patch.object(pp, "code_side_evidence",
                                  side_effect=[_before, _after]):
            _res2 = pp.audit_write_output(_fx2.sb, _fx2.rec, ["stub"], 10,
                                          ctx=object())
        _ids2 = [x.get("id") for x in (_res2.get("author_work_advisory") or [])
                 if isinstance(x, dict)]
        _reason2 = str(_res2.get("withheld_reason") or "")
        check(f"R01 {_kind} over-cap delta preserves regression advisory and reason",
              _res2.get("status") == "done"
              and _res2.get("withheld_candidate") is True
              and "REPAIR-REGRESSION" in _ids2 and "B-CARRY" in _ids2
              and "B-1" in _ids2 and "mechanical regression" in _reason2
              and (_fx2.out / "letter.md").read_text() == "n = 10\n",
              f"ids={_ids2} reason={_reason2!r}")

    tmp4 = scratch("i2_f12_")
    fx4 = _WQ(tmp4, kind="rewrite")
    write(fx4.out / "CHANGELOG.md", "old\n")
    fx4.plan = [_plan_row("CHANGELOG.md", "old", "new", "RP-BK")]
    with mock.patch.object(pp, "_execute_attempt_raw", side_effect=fx4.fake):
        res4 = pp.audit_write_output(fx4.sb, fx4.rec, ["stub"], 10,
                                     verify_only=True, ctx=object())
    check("F12/F47 verify_only ignores writer-bookkeeping rows instead of withholding",
          res4.get("status") == "done"
          and not res4.get("withheld_candidate")
          and res4.get("verification_report_rows_ignored") == 1,
          f"status={res4.get('status')} ignored={res4.get('verification_report_rows_ignored')}")

    tmp5 = scratch("i2_f13_")
    fx5 = _WQ(tmp5, kind="rewrite")
    with mock.patch.object(pp, "_execute_attempt_raw", side_effect=fx5.fake):
        first = pp.audit_write_output(fx5.sb, fx5.rec, ["stub"], 10, ctx=object())
    receipt = pp._quality_stage_receipt(fx5.sb / "write_quality" / "verification")
    _r = pp.read_json(receipt, revive=False, lenient=True) or {}
    _r["status"] = "pending"
    pp.write_json_atomic(receipt, _r)
    fx5.verify_rows = [_plan_row("letter.md", "n = 20", "n = 30", "AUD-1")]
    try:
        with mock.patch.object(pp, "_execute_attempt_raw", side_effect=fx5.fake):
            sel = pp.audit_write_output(fx5.sb, fx5.rec, ["stub"], 10,
                                        selected="verification", ctx=object())
        sel_err = None
    except Exception as exc:                                      # noqa: BLE001
        sel, sel_err = None, exc
    check("F13 selected='verification' withholds a residual instead of blocking",
          sel_err is None and first.get("status") == "done"
          and isinstance(sel, dict) and sel.get("status") == "done"
          and sel.get("withheld_candidate") is True
          and not sel.get("blocked_author_work")
          and any(isinstance(x, dict) and x.get("id") == "AUD-1"
                  for x in (sel.get("author_work_advisory") or []))
          and (fx5.out / "letter.md").read_text() == "n = 20\n",
          f"err={sel_err} sel={str(sel)[:240]}")

    tmp6 = scratch("i2_f59_")
    fx6 = _WQ(tmp6, kind="response", output="response")
    fx6.verify_rows = [_plan_row("letter.md", "n = 20", "n = 30", "AUD-R")]
    with mock.patch.object(pp, "_execute_attempt_raw", side_effect=fx6.fake):
        res6 = pp._execute_attempt_in(fx6.sb, fx6.rec, ["stub"], 10)
    adv6 = fx6.rec.get("write_audit_advisory") or {}
    check("F59 response self-audit reports withheld, not clean-or-repaired",
          res6.get("write_audit_advisory", {}).get("status") == "withheld"
          and adv6.get("status") == "withheld"
          and adv6.get("withheld_reason")
          and adv6.get("author_work_advisory")
          and (fx6.out / "letter.md").read_text() == "n = 10\n",
          str(res6.get("write_audit_advisory"))[:240])

    reg_rec = {"repair_regression": ["old marker"], "status": "pending"}
    pp.reset_run_record(reg_rec)
    ch_rec = {"repair_regression": ["old marker"], "status": "pending"}
    pp._clear_champion_attempt_fields(ch_rec)
    tmp7 = scratch("i2_f23_")
    fx7 = _WQ(tmp7, kind="rewrite")
    fx7.plan = []
    fx7.rec["repair_regression"] = ["stale marker"]
    with mock.patch.object(pp, "_execute_attempt_raw", side_effect=fx7.fake):
        res7 = pp.audit_write_output(fx7.sb, fx7.rec, ["stub"], 10, ctx=object())
    check("F23 retry/reset/champion-clear/success clear stale repair_regression markers",
          "repair_regression" not in reg_rec
          and "repair_regression" not in ch_rec
          and "repair_regression" not in fx7.rec and res7.get("status") == "done",
          f"{reg_rec} {ch_rec} {fx7.rec.get('repair_regression')}")


# --------------------------------------------------------------- F14/F15/F16/F17/F48/F49/F53
def test_required_writer_problem_and_prune_archive():
    print("\n== F14/F15/F16/F17/F48/F49/F53: decision-time gate and prune archive ==")
    tmp = scratch("i2_f14_")
    root = tmp / "root"
    (root / "reports" / "write_quality").mkdir(parents=True)
    (root / "runs").mkdir()
    ctx = SimpleNamespace(root=root, cfg={"rewrite_audit": "off",
                                          "champion_audit": "on-with-both-judged"},
                          state={}, reports_dir=root / "reports",
                          sandbox_of=lambda rec: root / rec.get("sandbox", ""))
    sb = root / "runs" / "r1_wstruct1"
    (sb / "rewritten").mkdir(parents=True)
    write(sb / "rewritten" / "m.md", "body\n")
    rec = {"id": "r1_wstruct1", "kind": "rewrite", "round": 1, "sandbox": "runs/r1_wstruct1",
           "write_audit": "on"}
    prob = pp.required_writer_problem(ctx, rec)
    check("F14/F48 explicit per-run write_audit='on' overrides an off config default",
          bool(prob), prob)
    rec_missing = {"id": "r1_far", "kind": "champion_audit", "round": 1,
                   "sandbox": "runs/r1_far"}
    check("F15/F48 a missing writer sandbox without archived receipt is a problem",
          bool(pp.required_writer_problem(ctx, rec_missing)),
          pp.required_writer_problem(ctx, rec_missing))
    pp.write_json_atomic(root / "reports" / "write_quality" / "r1_far.json", {
        "status": "done", "role": "champion_audit", "artifact_digest": "abc"})
    check("F15/F48 a shape-only archived receipt is NOT replayed",
          pp.required_writer_problem(ctx, rec_missing) != "")
    _bound_rec = dict(rec_missing, write_quality_pruned="abc")
    check("F15/F48 an archived receipt bound to the recorded pruned digest replays",
          pp.required_writer_problem(ctx, _bound_rec) == "")
    pp.write_json_atomic(root / "reports" / "write_quality" / "r1_far.json", {
        "status": "failed", "role": "champion_audit", "artifact_digest": "abc"})
    check("F15 a non-done archived receipt is rejected",
          bool(pp.required_writer_problem(ctx, rec_missing)))

    # End-to-end prune of a done rewrite (archived) and a sandbox whose
    # protected evidence is hidden under an unreadable subtree (kept).
    proot = scratch("i2_prune_") / "root"
    src = scratch("i2_prune_src_") / "source"
    write(src / "submit-manuscript.md", "# T\n\nAbstract\nBody.\n")
    setup = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"),
                            "setup", "--source", str(src), "--root", str(proot),
                            "--venue", "generic", "--rounds", "1"],
                           capture_output=True, text=True, timeout=120)
    check("prune fixture setup succeeds", setup.returncode == 0,
          (setup.stdout + setup.stderr)[-240:])
    state_path = proot / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["rounds"]["1"] = {"round": 1, "status": "done"}
    wsb = proot / "runs" / "r1_wstruct1"
    (wsb / "rewritten").mkdir(parents=True)
    write(wsb / "rewritten" / "m.md", "body\n")
    write(wsb / "PROMPT.md", "mandate\n")
    wq = {"status": "done", "role": "rewrite",
          "artifact_digest": pp._write_owned_digest(wsb / "rewritten"),
          "input_digests": {"PROMPT.md": pp._write_input_digest(wsb / "PROMPT.md")}}
    state["runs"]["r1_wstruct1"] = {
        "id": "r1_wstruct1", "kind": "rewrite", "round": 1, "status": "done",
        "sandbox": "runs/r1_wstruct1", "write_audit": "on", "write_quality": wq,
        "attempts": 1, "stage_attempts": 1}
    psb = proot / "runs" / "r1_keep"
    write(psb / "non-revised" / "raw-data" / "secret.tsv", "x\n")
    state["runs"]["r1_keep"] = {
        "id": "r1_keep", "kind": "guided_review", "round": 1, "status": "done",
        "sandbox": "runs/r1_keep", "attempts": 1, "stage_attempts": 1}
    state_path.write_text(json.dumps(state), encoding="utf-8")
    hidden = psb / "non-revised"
    os.chmod(hidden, 0)
    try:
        pr = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"),
                             "prune", "--root", str(proot), "--yes",
                             "--keep-latest", "0"],
                            capture_output=True, text=True, timeout=120)
    finally:
        os.chmod(hidden, 0o755)
    archived = proot / "reports" / "write_quality" / "r1_wstruct1.json"
    check("F16/F49 prune archives a done non-revise writer receipt before deletion",
          pr.returncode == 0 and not wsb.exists() and archived.is_file()
          and json.loads(archived.read_text(encoding="utf-8")).get("role") == "rewrite",
          f"rc={pr.returncode} exists={archived.is_file()} out={pr.stdout[-300:]}")
    check("F17/F53 an unreadable protected-evidence subtree keeps the sandbox",
          psb.is_dir() and "protected-evidence walk could not read" in pr.stdout,
          pr.stdout[-400:])
    ctx2 = pp.Ctx(proot)
    ctx2.load()
    rec_after = ctx2.run("r1_wstruct1")
    check("F49 after prune, decide's replay accepts the archived writer receipt",
          pp.required_writer_problem(ctx2, rec_after) == "",
          pp.required_writer_problem(ctx2, rec_after))


# --------------------------------------------------------------- F18/F20/F21/F22/F28/F29/F31/F35/F36
def test_unreadable_gaps_cache_and_template_rollback():
    print("\n== F18/F20-F22/F28/F29/F31/F35/F36: unreadable gaps, cache, rollback ==")
    tmp = scratch("i2_scope_")
    base = tmp / "pair"
    write(base / "a.md", "a\n")
    write(base / "sub" / "b.md", "b\n")
    os.chmod(base / "sub", 0)
    unreadable = []
    try:
        files = pp._scope_tree_files(base, unreadable)
    finally:
        os.chmod(base / "sub", 0o755)
    check("F18/F53 _scope_tree_files reports an unreadable subdirectory gap",
          set(files) == {"a.md"} and any("sub" in str(u) for u in unreadable),
          f"files={list(files)} unreadable={unreadable}")

    raw = tmp / "rawpristine"
    write(raw / "raw_data" / "x.md", "see raw_data/x.md\n")
    write(raw / "sub" / "y.md", "see raw_data/y.md\n")
    os.chmod(raw / "sub", 0)
    try:
        info = pp.migrate_legacy_raw_data_area(SimpleNamespace(pristine=str(raw)))
    finally:
        os.chmod(raw / "sub", 0o755)
    check("F28 raw-data migration reports unreadable directory gaps",
          info.get("migrated") and any("sub" in str(u) for u in info.get("unreadable") or []),
          str(info.get("unreadable")))

    dc = tmp / "docroot"
    write(dc / "a.md", "doc\n")
    write(dc / "hidden" / "b.md", "doc\n")
    os.chmod(dc / "hidden", 0)
    dc_gaps = []
    try:
        rows = pp.document_candidates(dc, gaps=dc_gaps)
    finally:
        os.chmod(dc / "hidden", 0o755)
    check("F29 document_candidates reports unreadable directory gaps",
          [r[0] for r in rows] == ["a.md"]
          and any("hidden" in str(g) for g in dc_gaps), str(dc_gaps))

    # F31: PKG-2 repair reports an unreadable subtree as a coverage gap.
    pkg = tmp / "pkg"
    write(pkg / "submit-main.md", "See raw-data/source.tsv for the data.\n")
    write(pkg / "hidden" / "submit-extra.md", "x\n")
    os.chmod(pkg / "hidden", 0)
    try:
        rep = pp.strip_dangling_references_in_dir(pkg, ["raw-data"], "test")
    finally:
        os.chmod(pkg / "hidden", 0o755)
    check("F31 PKG-2 repair blocks on unreadable-subtree coverage gaps",
          rep.get("ok") is False
          and any(r.get("coverage_gap") for r in rep.get("remaining") or []),
          str(rep.get("remaining"))[:240])

    # F35/F36: unreadable review table and response letter are explicit gaps.
    rsb = tmp / "review_sb"
    rel = pp.REVIEW_REPAIR_TABLES[0]
    write(rsb / pp.GUIDED_REVIEW_DIR / rel, "| a |\n|---|\n| b |\n")
    (rsb / "audit").mkdir()
    (rsb / "judge_review").mkdir()
    table_path = rsb / pp.GUIDED_REVIEW_DIR / rel
    os.chmod(table_path, 0)
    try:
        guard = pp.snapshot_repair_guard(
            rsb, {"kind": "guided_review", "id": "r1_g", "round": 1})
    finally:
        os.chmod(table_path, 0o644)
    probs = pp.repair_guard_problems(
        rsb, guard, {"kind": "guided_review", "id": "r1_g", "round": 1})
    check("F35 an unreadable review table is recorded as a guard gap, not empty",
          rel in (guard.get("unreadable_tables") or [])
          and any("could not be read" in p for p in probs), str(probs)[:240])

    rsb2 = tmp / "response_sb"
    (rsb2 / "response_prerepair").mkdir(parents=True)
    (rsb2 / "response").mkdir()
    p_missing = pp.response_repair_scope_problems(rsb2, [])
    write(rsb2 / "response_prerepair" / "RESPONSE_TO_REVIEWERS.md", "old\n")
    write(rsb2 / "response" / "RESPONSE_TO_REVIEWERS.md", "old\n")
    t1 = rsb2 / "response_prerepair" / "RESPONSE_TO_REVIEWERS.md"
    t2 = rsb2 / "response" / "RESPONSE_TO_REVIEWERS.md"
    os.chmod(t1, 0)
    os.chmod(t2, 0)
    try:
        p_unreadable = pp.response_repair_scope_problems(rsb2, [])
    finally:
        os.chmod(t1, 0o644)
        os.chmod(t2, 0o644)
    check("F36 missing or unreadable response letters fail the scope check",
          any("unreadable" in p or "missing" in p for p in p_missing)
          and any("unreadable" in p or "missing" in p for p in p_unreadable),
          f"{p_missing} / {p_unreadable}")

    # F20/F21/F54: evidence cache boundary replacement and unreadable tree.
    ctmp = scratch("i2_cache_")
    corpus = ctmp / "corpus"
    write(corpus / "main.md", "x\n")
    new_corpus = ctmp / "corpus-new"
    write(new_corpus / "main.md", "x\n")
    cache = ctmp / "cache" / "entry"
    write(cache / "CACHE.json", json.dumps({
        "version": pp.EVIDENCE_CACHE_VERSION, "where": "stage",
        "corpus": "d" * 64, "built_at": pp.utcnow(), "lookup": "off"}))
    write(cache / "work" / "CODE_SCANS.json", json.dumps({
        "format": {}, "corpus": str(corpus), "label": "old:stage"}))
    write(cache / "work" / "FORMAT_SCAN.json", "{}")
    write(cache / "work" / "OFFICIAL_TEMPLATE.json", "{}")
    _pack = (f"# Code-side evidence pack (old)\n\nCorpus: `{corpus}`  |  old\n\n"
             f"Mention {corpus}-extra/path and old:stagesuffix\n")
    write(cache / "work" / "EVIDENCE_PACK.md", _pack)
    write(cache / "EVIDENCE_PACK.md", _pack)
    cctx = SimpleNamespace(cfg={"placeholder_lookup": "off"}, state={}, root=ctmp)
    work_new = ctmp / "work_new"
    sb_new = ctmp / "sb_new"
    art_new = ctmp / "art_new"
    work_new.mkdir(); sb_new.mkdir(); art_new.mkdir()
    got = pp._evidence_cache_restore(cctx, cache, sb_new, work_new, None,
                                     new_corpus, "stage", "d" * 64)
    pack = (work_new / "EVIDENCE_PACK.md").read_text(encoding="utf-8") \
        if (work_new / "EVIDENCE_PACK.md").is_file() else ""
    check("F20/F54 restore rewrites only the header, not prefix-colliding paths/labels",
          isinstance(got, dict)
          and f"Corpus: `{new_corpus}`" in pack
          and f"{corpus}-extra/path" in pack
          and "old:stagesuffix" in pack,
          pack[:300])
    bad_cache = ctmp / "badcache"
    write(bad_cache / "EVIDENCE_PACK.md", "# pack\n")
    write(bad_cache / "sub" / "hidden.txt", "x\n")
    os.chmod(bad_cache / "sub", 0)
    try:
        prob = pp._cache_tree_problem(bad_cache)
        restored = pp._restore_cached_tree(bad_cache, ctmp / "bad_dst")
    finally:
        os.chmod(bad_cache / "sub", 0o755)
    check("F21 unreadable cache trees are rejected by trust and restore",
          bool(prob) and restored is False, f"{prob!r} restored={restored}")

    # F22: a failed template replacement restores the previous good tree.
    store = scratch("i2_tmpl_") / "profiles"
    final = store / "demo.official"
    write(final / "old.docx", "old template\n")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("template.docx", "new template\n")
    zip_bytes = buf.getvalue()
    profile = SimpleNamespace(data={"sources": {
        "word_templates": "https://example.invalid/word.zip"}})
    real_replace = os.replace

    def failing_replace(src, dst):
        if Path(dst) == final and str(Path(src).name).endswith(pp.VENUE_OFFICIAL_SUFFIX):
            raise OSError("disk full during template swap")
        return real_replace(src, dst)

    failed = False
    with mock.patch.object(pp, "_official_download", lambda *a, **k: zip_bytes), \
            mock.patch.object(pp, "build_venue_templates",
                              lambda *a, **k: {"pack": None}), \
            mock.patch.object(pp.os, "replace", side_effect=failing_replace):
        try:
            pp.fetch_official_templates("demo", store, profile)
        except OSError:
            failed = True
    check("F22 a failed template swap restores the previous good official tree",
          failed and (final / "old.docx").is_file()
          and not list(store.glob("demo.official.previous-*")),
          str(sorted(p.name for p in store.iterdir())))


# --------------------------------------------------------------- F19/F26/F37/F38/F54/F56/F58/F60
def test_promotion_boundary_author_prompts_and_migration_digests():
    print("\n== F19/F26/F37/F38/F54/F56/F58/F60: remaps, prompts, migration ==")
    # F19/F54: promoted-trial path remapping respects path boundaries.
    tmp = scratch("i2_f19_")
    root = tmp / "root"
    rid = "r1_guided_review"
    active = root / "runs" / rid
    arch = root / "runs" / f"{rid}_try1_failed"
    write(arch / "note.md", "x\n")
    write(arch / "_pipeline_done.json", json.dumps({
        "stage": "guided_review", "run_id": rid, "status": "complete"}))
    write(arch / "guided_review" / "findings.json",
          json.dumps({"findings": []}))
    write(arch / "record.json", json.dumps({"run_id": rid, "errors": []}))
    real_archive_abs = str(arch.resolve())
    active_abs = str(active.resolve())
    rec = {"id": rid, "kind": "guided_review", "status": "failed", "round": 1,
           "sandbox": f"runs/{rid}",
           "attempts_log": [{"attempt": 1, "ok": False,
                             "archive": f"runs/{rid}_try1_failed"}],
           "notes": f"kept {real_archive_abs}-2/file and {real_archive_abs}/sub/a"}
    state = {"runs": {rid: rec}, "config": {"tolerate_fail": "on"}}
    ctx = pp.Ctx(root)
    ctx.cfg = {"tolerate_fail": "on"}
    ctx.state = state
    ctx.save_state = lambda: None
    ctx.log = lambda *a, **k: None
    used = pp.use_best_failed_trial(ctx, rec)
    notes = str(rec.get("notes") or "")
    check("F19/F54 promotion remaps real archive paths but not a longer colliding path",
          used and f"{real_archive_abs}-2/file" in notes
          and f"{active_abs}/sub/a" in notes
          and f"{real_archive_abs}/sub/a" not in notes,
          notes)

    # F26/F56: generic write audit/repair prompts carry the author instruction block.
    ai = scratch("i2_f26_")
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<paper-refine-author-instruction version="1">\n'
           '  <instructions>\n'
           '    <instruction id="AI-001" scope="all">\n'
           '      <text>Do not disclose the artifact.</text>\n'
           '    </instruction>\n'
           '  </instructions>\n'
           '</paper-refine-author-instruction>\n')
    write(ai / pp.README_AUTHOR_INSTRUCTION_NAME, xml)
    fx = _WQ(ai, kind="rewrite")
    (fx.sb / pp.README_AUTHOR_INSTRUCTION_NAME).write_text(xml, encoding="utf-8")
    prompts = []
    orig_fake = fx.fake

    def capture(sb, rec_, cmd, timeout, *a, **k):
        p = sb / "PROMPT.md"
        if p.is_file():
            prompts.append(p.read_text(encoding="utf-8"))
        return orig_fake(sb, rec_, cmd, timeout, *a, **k)

    with mock.patch.object(pp, "_execute_attempt_raw", side_effect=capture):
        pp.audit_write_output(fx.sb, fx.rec, ["stub"], 10, ctx=object())
    check("F26/F56 audit and repair prompts carry the binding author instructions",
          len(prompts) >= 2
          and all("=== AUTHOR INSTRUCTIONS (BINDING) ===" in p
                  and "AI-001" in p for p in prompts[:2]),
          f"prompts={len(prompts)}")

    # F37/F58: legacy feedback migration refreshes round/winner digests and
    # reports/round<r>_winner.json together with the pin/meta.
    mt = scratch("i2_f37_")
    write(mt / "non_revised" / "human_review_feedback" / "a.txt", "a\n")
    write(mt / "working_original" / "human_review_feedback" / "b.txt", "b\n")
    write(mt / "pinned" / "r1_a2" / "documents" / "human_review_feedback" / "c.txt", "c\n")
    write(mt / "round1_winner" / "human_review_feedback" / "d.txt", "d\n")
    old_pin = pp.corpus_tree_digest(mt / "pinned" / "r1_a2" / "documents")
    old_win = pp.corpus_tree_digest(mt / "round1_winner")
    write(mt / "pinned" / "r1_a2" / "meta.json", json.dumps({
        "id": "r1_a2", "round": 1, "digest": old_pin}))
    write(mt / "reports" / "round1_winner.json", json.dumps({
        "round": 1, "winner_id": "a2", "directory": "round1_winner",
        "digest": old_win, "pin": "r1_a2"}))
    mstate = {
        "working_original": "working_original",
        "pins_dir": "pinned", "runs_dir": "runs",
        "pinned": [{"id": "r1_a2", "round": 1, "digest": old_pin}],
        "rounds": {"1": {"round": 1, "status": "done", "pin_id": "r1_a2",
                         "pin_digest": old_pin, "winner_dir": "round1_winner",
                         "winner_digest": old_win}},
        "runs": {},
        "source_manifest": {"files": {"human_review_feedback/a.txt": "x"},
                            "count": 1},
    }
    mctx = SimpleNamespace(root=mt, pristine=mt / "non_revised",
                           pins_dir=mt / "pinned", runs_dir=mt / "runs",
                           reports_dir=mt / "reports", state=mstate,
                           save_state=lambda: None,
                           sandbox_of=lambda rec: mt / rec.get("sandbox", ""))
    pp.migrate_legacy_feedback_areas(mctx, record_manifest=True)
    new_pin = pp.corpus_tree_digest(mt / "pinned" / "r1_a2" / "documents")
    new_win = pp.corpus_tree_digest(mt / "round1_winner")
    meta2 = json.loads((mt / "pinned" / "r1_a2" / "meta.json").read_text(encoding="utf-8"))
    wj2 = json.loads((mt / "reports" / "round1_winner.json").read_text(encoding="utf-8"))
    rrec = mstate["rounds"]["1"]
    check("F37/F58 migration refreshes pin, round and winner digests together",
          new_pin != old_pin and new_win != old_win
          and (mt / "round1_winner" / "human-review-feedback" / "d.txt").is_file()
          and meta2.get("digest") == new_pin
          and rrec.get("pin_digest") == new_pin
          and rrec.get("winner_digest") == new_win
          and wj2.get("digest") == new_win,
          f"pin={new_pin[:8]} roundPin={str(rrec.get('pin_digest'))[:8]} "
          f"win={new_win[:8]} roundWin={str(rrec.get('winner_digest'))[:8]}")

    # F38: an ambiguous basename declaration is left unchanged, not guessed.
    cctx = SimpleNamespace(cfg={"documents": [{"role": "main", "path": "main.docx"}]})
    counter = {"file_map": {"dirA/main.docx": "dirA/main-0x1.docx",
                            "dirB/main.docx": "dirB/main-0x1.docx"}}
    pp._remap_published_document_roles(cctx, counter)
    check("F38 ambiguous same-basename declarations are not silently remapped",
          cctx.cfg["documents"][0]["path"] == "main.docx",
          str(cctx.cfg["documents"]))
    cctx2 = SimpleNamespace(cfg={"documents": [{"role": "main", "path": "main.docx"}]})
    pp._remap_published_document_roles(cctx2, {"file_map": {
        "dirA/main.docx": "dirA/main-0x1.docx"}})
    check("F38 a unique same-basename declaration still maps",
          cctx2.cfg["documents"][0]["path"] == "dirA/main-0x1.docx",
          str(cctx2.cfg["documents"]))

    # F60: a prompt-builder exception marks the existing judge session stale.
    jt = scratch("i2_f60_")
    jctx = _build_judge_root(jt)
    field, _ = pp.build_field(jctx, 1)
    ids = pp.materialize_judges(jctx, 1, field)
    with mock.patch.object(pp, "judge_prompt", side_effect=RuntimeError("builder broke")):
        pp.materialize_judges(jctx, 1, field)
    jrec = jctx.run(ids[0])
    check("F60 a prompt-builder failure invalidates the stale judge session",
          jrec.get("status") == "stale"
          and "prompt/config" in str(jrec.get("stale_reason") or ""),
          f"status={jrec.get('status')} reason={jrec.get('stale_reason')}")



def _build_judge_root(tmp: Path):
    src = tmp / "source"
    (src / "raw-data").mkdir(parents=True)
    (src / "manuscript-b.md").write_text("# Title\n\nBody.\n", encoding="utf-8")
    (src / "refs-b.bib").write_text("@article{x}\n", encoding="utf-8")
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
    (out / "manuscript-b.md").write_text("# Title\n\nAlt body.\n", encoding="utf-8")
    r2 = ctx.register(rid, "rewrite", 1, f"runs/{rid}", produces="wstruct1",
                      source_id="a1")
    r2["status"] = "done"
    r2["corpus_digest"] = pp.recompute_corpus_digest(ctx, 1, "wstruct1")
    r2["content_fingerprint"] = pp.corpus_content_fingerprint(ctx, 1, "wstruct1")
    ctx.save_state()
    return ctx


# --------------------------------------------------------------- F24/F25/F50/F51
def test_response_advisory_and_finalize_round():
    print("\n== F24/F25/F50/F51: response advisory surfacing and stale detail clearing ==")
    tmp = scratch("i2_f24_")
    root = tmp / "root"
    (root / "reports").mkdir(parents=True)
    (root / "runs").mkdir()
    ctx = pp.Ctx(root)
    ctx.cfg = {"rounds": 1, "judges": 1, "rewrites": 1, "revises": 0, "source": "x"}
    ctx.state = {"version": pp.STATE_VERSION, "runs": {}, "rounds": {}, "pinned": [],
                 "log": [], "original_digest": "d", "config": ctx.cfg,
                 "journal": {"response_advisory": {
                     "reason": "post-repair residual", "recorded": "now",
                     "items": [{"id": "B-RESP", "issue": "letter claim unsupported"}]}}}
    final = {"round": 1,
             "stored": {"champion": "wstruct1", "pin_path": "pinned/r1_wstruct1",
                        "pin_digest": "d" * 64, "winner_dir": "round1_winner",
                        "plan": {}},
             "pin": {"digest": "d" * 64}}
    text = pp.build_decision_report(
        ctx, [], {"pristine_ok": True, "pristine_detail": "ok",
                  "pinned_errors": [], "recovery": []}, [], final)
    check("F24/F50 the decision report renders the withheld response advisory",
          "Journal response advisory" in text and "post-repair residual" in text
          and "B-RESP" in text, text[:300])

    # F25: drive_journal_finalize marks the response_repair record withheld and
    # ships the pre-repair response, recording the advisory in state/journal.
    dt = scratch("i2_f25_")
    droot = dt / "root"
    target = droot / "target"
    target.mkdir(parents=True)
    pre_sb = droot / "runs" / "r1_response"
    write(pre_sb / "response" / "RESPONSE_TO_REVIEWERS.md", "old letter\n")
    rep_sb = droot / "runs" / "r1_response_repair"
    write(rep_sb / "response" / "RESPONSE_TO_REVIEWERS.md", "new letter\n")
    recs = {
        "r1_response": {"id": "r1_response", "kind": "response", "round": 1,
                        "status": "done", "sandbox": "runs/r1_response"},
        "r1_response_repair": {"id": "r1_response_repair", "kind": "response_repair",
                               "round": 1, "status": "done",
                               "sandbox": "runs/r1_response_repair"},
    }
    dctx = SimpleNamespace(
        root=droot, cfg={}, runs_dir=droot / "runs",
        reports_dir=droot / "reports",
        state={"journal": {}},
        run=lambda rid: recs.get(rid),
        sandbox_of=lambda rec: droot / rec["sandbox"],
        save_state=lambda: None, log=lambda *a, **k: None,
        round_rec=lambda r: {"status": "done"})
    published = {}

    def fake_publish(c, tgt, label, response_dir=None):
        published["response_dir"] = response_dir
        dst = droot / "journal_submission"
        dst.mkdir(exist_ok=True)
        write(dst / "submit-main.md", "body\n")
        return dst

    with mock.patch.object(pp, "ensure_decision_write_quality", lambda c: None), \
            mock.patch.object(pp, "journal_finalization_round", lambda c: 1), \
            mock.patch.object(pp, "journal_final_target",
                              lambda c: (target, "label")), \
            mock.patch.object(pp, "journal_needs_response", lambda c: True), \
            mock.patch.object(pp, "stale_response_inputs", lambda *a, **k: False), \
            mock.patch.object(pp, "_resume_writer_quality", lambda *a, **k: False), \
            mock.patch.object(pp, "required_writer_problem", lambda *a, **k: ""), \
            mock.patch.object(pp, "response_audit_of", lambda c: "on"), \
            mock.patch.object(pp, "run_response_deliverable_chain",
                              lambda *a, **k: (rep_sb, True, False)), \
            mock.patch.object(pp, "audit_write_output", lambda *a, **k: {
                "status": "done", "withheld_candidate": True,
                "withheld_reason": "response verification residual",
                "author_work_advisory": [{"id": "B-RESP",
                                          "issue": "letter claim unsupported"}]}), \
            mock.patch.object(pp, "publish_journal_submission", side_effect=fake_publish):
        ok, _paused = pp.drive_journal_finalize(
            dctx, cmd=["stub"], timeout=1, jobs=1, retries=0, manual=False,
            nowait=False, poll=1, retry_backoff=0, retry_backoff_max=0)
    adv = dctx.state.get("journal", {}).get("response_advisory") or {}
    rr = recs["r1_response_repair"]
    check("F25 final response withholding marks the repair record and ships pre-repair bytes",
          ok and published.get("response_dir") == pre_sb
          and adv.get("reason") == "response verification residual"
          and adv.get("items") and adv["items"][0].get("id") == "B-RESP"
          and rr.get("withheld_candidate") is True
          and rr.get("withheld_reason") == "response verification residual"
          and rr.get("shipped_response") == pre_sb.name
          and rr.get("withheld_receipt_sandbox") == rep_sb.name,
          f"adv={adv} rec={ {k: rr.get(k) for k in ('withheld_candidate', 'shipped_response')} }")

    # F51: finalize_round clears a stale incomplete_detail on success.
    ft = scratch("i2_f51_")
    fctx = _build_judge_root(ft)
    fctx.round_rec(1).update(status="pending", incomplete_detail="old champion block")
    fctx.state["rounds"]["1"] = fctx.round_rec(1)
    field = [{"id": "orig"}, {"id": "wstruct1"}]
    agg = {"field": ["orig", "wstruct1"], "field_size": 2, "scores_per_version": 1,
           "stats": {"orig": {"median": 0.0, "mean": 0.0, "iqr": 0.0},
                     "wstruct1": {"median": 0.0, "mean": 0.0, "iqr": 0.0}},
           "diagnostics": {}, "anti_regression_rule": None,
           "base_id": "A1", "base_rep": "orig"}
    sel = {"champion": "wstruct1", "champion_rep": "wstruct1", "ranking": [], "trace": []}
    pin = {"id": "r1_wstruct1", "digest": "d" * 64}
    with mock.patch.object(pp, "round_counts", lambda c, r: (1, 0)), \
            mock.patch.object(pp, "round_rewrite_split", lambda c, r: (1, 0)), \
            mock.patch.object(pp, "round_integrators", lambda c, r: 0), \
            mock.patch.object(pp, "round_integrated_run_ids", lambda *a, **k: []), \
            mock.patch.object(pp, "round_champion_select", lambda c, r: "judge"), \
            mock.patch.object(pp, "round_judges", lambda c, r: 1), \
            mock.patch.object(pp, "round_post_repair_judges", lambda c, r: 1), \
            mock.patch.object(pp, "round_review_scope", lambda c, r: ""), \
            mock.patch.object(pp, "judges_enabled_spec", lambda c, r: "all"), \
            mock.patch.object(pp, "vs_original_rule_of", lambda c: None), \
            mock.patch.object(pp, "find_winner",
                              lambda c, r: {"directory": "round1_winner", "digest": "d" * 64}), \
            mock.patch.object(pp, "archive_review_outputs", lambda c, r: None), \
            mock.patch.object(pp, "audit_both_judged_gaps", lambda c: []):
        rrec = pp.finalize_round(fctx, 1, field, [], agg, sel, pin)
    check("F51 finalize_round clears stale incomplete_detail on a completed round",
          rrec.get("status") == "done" and "incomplete_detail" not in rrec,
          str(rrec.get("incomplete_detail")))


def test_structured_recovery_code_and_docs_contracts():
    print("\n== F27/F39-F42: structured recovery code and documentation contracts ==")
    blocked = SimpleNamespace(runs=lambda round_no=None: [
        {"id": "r1_champion_audit", "blocked_author_work": [{"id": "V-001"}]}])
    plain = SimpleNamespace(runs=lambda round_no=None: [
        {"id": "r1_wstruct1", "last_error": "post-repair verification found unresolved "
                                      "defects; author action required"}])
    check("F27 recovery code comes from the structured blocked record, not the message",
          pp._round_incomplete_recovery_code(blocked, 1) == "BLOCKED_AUTHOR_WORK"
          and pp._round_incomplete_recovery_code(plain, 1) == "RETRY_EXHAUSTED",
          f"{pp._round_incomplete_recovery_code(blocked, 1)} / "
          f"{pp._round_incomplete_recovery_code(plain, 1)}")
    parts_readme = (WS / "paper_pipeline_parts" / "README.md").read_text(encoding="utf-8")
    check("F39 the implementation map lists p32_extension_helpers.py",
          "`p32_extension_helpers.py`" in parts_readme)
    check("F40 the p25 row names default-on review-finding filtering",
          "review-finding filtering" in parts_readme)
    pol = (WS / "docs" / "agent-policy" / "roles-and-audits.md").read_text(encoding="utf-8")
    check("F41 the policy regression-gate list includes numeric over-cap word growth",
          "numeric over-cap word growth" in pol)
    hist = (WS / "revision_history" / "REV_HISTORY.md").read_text(encoding="utf-8")
    check("F42 REV_HISTORY marks dedup_audit.json cleanup-only legacy residue",
          "cleanup-only residue, never written" in hist
          and "raw_scores.csv,dedup_audit.json" not in hist)
    p12src = (WS / "paper_pipeline_parts" / "p12_conflicts_decide.py").read_text(
        encoding="utf-8")
    check("F30 publication hygiene walks with _iter_tree_files gaps and reports them",
          "_iter_tree_files(src, gaps=_hygiene_gaps)" in p12src
          and 'hygiene["unreadable_gaps"]' in p12src and "PKG-HYG" in p12src)


# --------------------------------------------------------------- F43 (acceptance path)
def test_run_decide_acceptance_after_sync_code_reaudits_stale_block():
    print("\n== F43: run-decide on a stale blocked champion after sync-code decides ==")
    tmp = scratch("i2_f43_")
    src = tmp / "source"
    (src / "raw-data").mkdir(parents=True)
    write(src / "manuscript-b.md", "# Title\n\nAbstract\n\nBody.\n")
    write(src / "raw-data" / "data.tsv", "a\tb\n1\t2\n")
    root = tmp / "root"
    setup = subprocess.run([
        sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
        "--source", str(src), "--root", str(root), "--venue", "generic",
        "--rounds", "1", "--judges", "1", "--rewrites", "1", "--revises", "1"],
        capture_output=True, text=True, timeout=180)
    check("F43 fixture setup succeeds", setup.returncode == 0,
          (setup.stdout + setup.stderr)[-300:])
    stub = WS / ".paper_test" / "stub_agent.py"
    zero = WS / ".paper_test" / "test_redesign_v3.py"
    common = [sys.executable, str(WS / "paper_refine_pipeline.py")]
    agent_args = ["--agent-cmd", json.dumps([sys.executable, str(stub)]),
                  "--judge-agent-cmd", json.dumps(
                      [sys.executable, str(zero), "--as-zero-judge"]),
                  "--retries", "0", "--retry-backoff", "0", "--jobs", "4"]
    first = subprocess.run(common + ["run-decide", "--root", str(root)] + agent_args,
                           capture_output=True, text=True, timeout=900)
    decision_path = root / "reports" / "decision.json"
    check("F43 initial run-decide completes the fixture round",
          first.returncode == 0 and decision_path.is_file(),
          f"rc={first.returncode} out={(first.stdout + first.stderr)[-400:]}")
    state_path = root / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    rec = state["runs"].get("r1_champion_audit")
    check("F43 fixture has a champion audit record to make stale",
          isinstance(rec, dict), list(state["runs"])[:8])
    # R02: an already-done round carrying stale incomplete_detail loses it on
    # sync-code in both state.json and reports/round1.json.
    _stale_detail = "r1 champion audit: stale terminal detail"
    state["rounds"]["1"]["incomplete_detail"] = _stale_detail
    state_path.write_text(json.dumps(state), encoding="utf-8")
    round_report = root / "reports" / "round1.json"
    rd = json.loads(round_report.read_text(encoding="utf-8"))
    rd["round_record"]["incomplete_detail"] = _stale_detail
    round_report.write_text(json.dumps(rd), encoding="utf-8")
    cleanup_sync = subprocess.run(common + ["sync-code", "--root", str(root)],
                                  capture_output=True, text=True, timeout=180)
    state_clean = json.loads(state_path.read_text(encoding="utf-8"))
    rd_clean = json.loads(round_report.read_text(encoding="utf-8"))
    check("R02 sync-code clears stale incomplete_detail on an already-done round",
          cleanup_sync.returncode == 0
          and "incomplete_detail" not in state_clean["rounds"]["1"]
          and "incomplete_detail" not in (rd_clean.get("round_record") or {})
          and "cleared stale incomplete_detail" in cleanup_sync.stdout,
          f"rc={cleanup_sync.returncode} "
          f"state={state_clean['rounds']['1'].get('incomplete_detail')!r} "
          f"report={(rd_clean.get('round_record') or {}).get('incomplete_detail')!r}")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    rec = state["runs"].get("r1_champion_audit")
    if isinstance(rec, dict):
        rec.update(status="failed",
                   blocked_author_work=[{"id": "V-001", "issue": "over cap"}],
                   blocked_author_kind="author_only",
                   last_error="post-repair verification found unresolved defects; "
                              "author action required",
                   pipeline_code_digest="old-code")
        for k in ("champion_withheld", "champion_post_champion",
                  "champion_post_run", "champion_post_digest",
                  "champion_audit_result"):
            rec.pop(k, None)
        state["rounds"]["1"]["status"] = "pending"
        state["journal"] = {"response_advisory": {
            "reason": "kept for decision record",
            "items": [{"id": "B-J", "issue": "response advisory"}],
            "recorded": "now"}}
        state_path.write_text(json.dumps(state), encoding="utf-8")
        old_attempts = rec.get("attempts") or 0
    else:
        old_attempts = 0
    sync = subprocess.run(common + ["sync-code", "--root", str(root)],
                          capture_output=True, text=True, timeout=180)
    check("F43 sync-code resets the stale terminal champion record",
          sync.returncode == 0 and "reset stale terminal champion audit" in sync.stdout,
          sync.stdout[-300:])
    decision_path.unlink(missing_ok=True)
    second = subprocess.run(common + ["run-decide", "--root", str(root)] + agent_args,
                            capture_output=True, text=True, timeout=900)
    state2 = json.loads(state_path.read_text(encoding="utf-8"))
    rec2 = state2["runs"].get("r1_champion_audit") or {}
    dj = json.loads(decision_path.read_text(encoding="utf-8")) \
        if decision_path.is_file() else {}
    check("F43 after sync-code run-decide re-audits and writes decision.json (exit 0)",
          second.returncode == 0 and decision_path.is_file()
          and (rec2.get("attempts") or 0) > old_attempts
          and rec2.get("status") == "done"
          and not rec2.get("blocked_author_work"),
          f"rc={second.returncode} attempts={old_attempts}->{rec2.get('attempts')} "
          f"status={rec2.get('status')} out={(second.stdout + second.stderr)[-400:]}")
    check("F24 the decision JSON and report surface the journal response advisory",
          isinstance(dj.get("journal"), dict)
          and (dj["journal"].get("response_advisory") or {}).get("reason")
          == "kept for decision record"
          and (dj.get("response_advisory") or {}).get("reason")
          == "kept for decision record"
          and "Journal response advisory" in
          (root / "reports" / "DECISION_REPORT.md").read_text(encoding="utf-8"),
          str(dj.get("journal"))[:200])


def main() -> int:
    tests = [test_identity_snapshot_and_conflict_refusal,
             test_champion_audit_code_digest_reuse_and_reset_matrix,
             test_champion_reason_receipt_and_panel_renderers,
             test_write_quality_fail_closed_advisory_and_selected_verification,
             test_required_writer_problem_and_prune_archive,
             test_unreadable_gaps_cache_and_template_rollback,
             test_promotion_boundary_author_prompts_and_migration_digests,
             test_response_advisory_and_finalize_round,
             test_structured_recovery_code_and_docs_contracts,
             test_run_decide_acceptance_after_sync_code_reaudits_stale_block]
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
    print("ALL 2026-12-24 ITERATION-02 WAVE CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
