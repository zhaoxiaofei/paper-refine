#!/usr/bin/env python3
"""Fix-bugs regressions for the auxiliary-audit backend (2026-12-11).

Run:  python3 .paper_test/test_fix_bugs_20261211_defect_triage_backend.py

The LLM defect triage is ON by default.  On 2026-12-11 it resolved the unrelated
`codex-lite` preset, whose CLI was installed but LOGGED OUT: `codex exec` then
blocked for the whole 14400 s stage budget (twice, on two roots) before the round
could continue -- and even a logged-in codex could not have answered, because
its exec sandbox was read-only and the audit's only output is a file.

This suite pins the fix:

  * the audit runs on the RUN'S OWN backend (the judge panel's harness/model),
    so one run has one harness and one model; an explicit operator choice still
    wins and is remembered across commands, an automatic one is re-derived;
  * an installed-but-unauthenticated codex is refused AT LAUNCH, in the first
    second, instead of spending the stage budget;
  * the audit announces its backend, row count and timeout before the session
    and keeps printing a heartbeat while it runs;
  * the codex fallback asks for a writable sandbox, so it can write `triage.json`.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import shutil
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("fix_20261211_audit_backend",
                                              WS / "paper_refine_pipeline.py")
pd = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pd
spec.loader.exec_module(pd)

FAILS: list[str] = []
TMPDIRS: list[Path] = []


def check(name: str, cond, detail="") -> None:
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


def fake_codex(state: str) -> str:
    """A `codex` executable whose `login status` reports `state`."""
    path = scratch("codex-") / "codex"
    if state == "logged-in":
        path.write_text("#!/bin/sh\necho 'Logged in as ci@example.test'\nexit 0\n",
                        encoding="utf-8")
    else:
        path.write_text("#!/bin/sh\necho 'WARNING: path aliases unavailable' >&2\n"
                        "echo 'Not logged in' >&2\nexit 1\n", encoding="utf-8")
    path.chmod(0o755)
    return str(path)


def make_ctx(root: Path):
    ctx = types.SimpleNamespace(
        root=root,
        reports_dir=root / "reports",
        state={},
        runs=lambda kind=None, round_no=None: [],
        round_rec=lambda r: {"field": ["a", "b"]},
        save_state=lambda: None,
    )
    ctx.reports_dir.mkdir(parents=True, exist_ok=True)
    return ctx


def synthetic_agg():
    """Two versions, three sessions, three defect rows (the audit's input)."""
    obs = [
        ("judge_j1", "a", "b", {
            "score": 2, "basis": "correctness", "resolved": [],
            "introduced": [{"check": "J3", "tier": "writing", "severity": "minor",
                            "evidence": "alpha wording row"}]}),
        ("judge_j2", "b", "a", {
            "score": -2, "basis": "correctness",
            "resolved": [{"check": "M4", "tier": "correctness", "severity": "minor",
                          "evidence": "beta boundary row"}],
            "introduced": []}),
        ("judge_j3", "a", "b", {
            "score": 0, "basis": "none", "resolved": [],
            "introduced": [{"check": "M10", "tier": "consistency", "severity": "minor",
                            "evidence": "alpha reference-dash row"}]}),
    ]
    return {"field": ["a", "b"],
            "issue_census": pd.build_issue_census(obs, ["a", "b"], sessions_expected=3),
            "issue_rows": pd.build_issue_ledger_rows(obs, ["a", "b"]),
            "score_rows": [], "stats": {}}


def stub_auditor() -> str:
    """A tiny auditor: the first row FP, every other row TP."""
    return (
        "import json;"
        "d=json.load(open('defects.json'));"
        "v=[{'defect_id':x['defect_id'],'label':('FP' if i==0 else 'TP'),"
        "'reason':'the cited text is absent at main.md:4'} for i,x in enumerate(d['defects'])];"
        "json.dump({'verdicts':v},open('triage.json','w'))"
    )


def main() -> int:
    # ---- 1. the login probe ------------------------------------------------
    logged_out = fake_codex("logged-out")
    problem = pd._agent_backend_problem([logged_out, "exec", "-"])
    check("a logged-out codex is reported unusable",
          "NOT logged in" in problem, problem)
    check("a logged-in codex passes the probe",
          pd._agent_backend_problem([fake_codex("logged-in"), "exec", "-"]) == "")
    check("a non-codex CLI is never probed",
          pd._agent_backend_problem([sys.executable, "-c", "pass"]) == "")
    check("an empty argv is not a backend problem",
          pd._agent_backend_problem([]) == "")

    # ---- 2. the audit refuses it AT LAUNCH, in the first second -------------
    ctx = make_ctx(scratch("root-"))
    started = time.time()
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        refused = pd.write_round_defect_triage(
            ctx, 1, agg=synthetic_agg(),
            agent_cmd=[logged_out, "exec", "-"], timeout=14400)
    elapsed = time.time() - started
    text = buf.getvalue()
    check("a logged-out backend fails the audit instead of running it",
          refused.get("ok") is False, refused.get("ok"))
    check("... the login reason is recorded",
          "NOT logged in" in str(refused.get("reason")), refused.get("reason"))
    check("... the 14400 s stage budget is never spent",
          elapsed < 10, f"{elapsed:.1f}s")
    check("... no triage.json is written",
          not (ctx.reports_dir / "defect_triage_round1" / "triage.json").exists())
    check("... and the operator is told which CLI was refused",
          "[defect-triage]" in text and "NOT logged in" in text, text[-400:])

    # ---- 3. one run, one harness and model --------------------------------
    saved = os.environ.pop("PAPER_DEFECT_TRIAGE_CMD", None)
    try:
        routed = [str(WS / "paper_model_agent.py"), "--harness", "dsh",
                  "--model", "deepseek-flash"]
        check("same_backend_cmd returns the judge's own argv",
              pd.same_backend_cmd(routed) == routed, pd.same_backend_cmd(routed))
        check("a custom/stub judge backend is not reused",
              pd.same_backend_cmd([sys.executable, "stub_judge.py"]) is None)
        check("a continuation flag is stripped: the audit is a FRESH session",
              pd.same_backend_cmd([*routed, "--session-id", "s1"]) == routed)
        check("default_defect_triage_cmd prefers the run's own backend",
              pd.default_defect_triage_cmd(routed) == routed,
              pd.default_defect_triage_cmd(routed))
        plain = types.SimpleNamespace(no_defect_triage=False, defect_triage=None,
                                      defect_triage_cmd=None)
        check("the round's default source is off",
              pd.resolve_defect_triage_cmd(plain, routed, False, {})
              == (None, "disabled"),
              pd.resolve_defect_triage_cmd(plain, routed, False, {}))
    finally:
        if saved is not None:
            os.environ["PAPER_DEFECT_TRIAGE_CMD"] = saved

    # ---- 4. the audit says what it is doing --------------------------------
    ctx2 = make_ctx(scratch("root2-"))
    with contextlib.redirect_stdout(io.StringIO()) as buf2:
        ok = pd.write_round_defect_triage(
            ctx2, 1, agg=synthetic_agg(),
            agent_cmd=[sys.executable, "-c", stub_auditor()], timeout=60)
    said = buf2.getvalue()
    check("the stub audit still succeeds", ok.get("ok") is True, ok.get("reason"))
    check("the backend, the row count and the timeout precede the session",
          "[defect-triage] round 1:" in said and "defect row(s) ->" in said
          and "timeout 60s" in said, said[:400])
    stop = threading.Event()
    with contextlib.redirect_stdout(io.StringIO()) as hb:
        worker = threading.Thread(target=pd._triage_heartbeat,
                                  args=("[defect-triage] round 1:", stop, 0.05))
        worker.start()
        time.sleep(0.3)
        stop.set()
        worker.join(3)
    check("the heartbeat reports a session that is still alive",
          "still running" in hb.getvalue(), hb.getvalue().strip())

    # ---- 5. the codex fallback can actually write its answer --------------
    preset = list(pd.AGENT_PRESETS.get("codex-lite") or [])
    check("the codex fallback asks for a WRITABLE sandbox (it must write triage.json)",
          "-s" in preset and preset[preset.index("-s") + 1] == "workspace-write",
          str(preset))
    check("... and still runs at the cheapest reasoning effort",
          any("model_reasoning_effort" in str(x) for x in preset), str(preset))

    for tmp in TMPDIRS:
        for p in sorted(tmp.rglob("*"), reverse=True):
            try:
                os.chmod(p, 0o755)
            except OSError:
                pass
        shutil.rmtree(tmp, ignore_errors=True)
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} check(s): {', '.join(FAILS)}")
        return 1
    print("ALL fix_bugs_20261211_defect_triage_backend REGRESSION CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
