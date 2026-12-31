#!/usr/bin/env python3
"""Revision audit and bounded repair: the post-revise chain.

Run:  python3 .paper_test/test_revision_audit_2026_1026.py

The general round is:
  review → findings → audit (no new findings; the review auditor only disposes)
  → revise (re-validating every finding) → revised version
  → revision audit (no new revisions; it writes a bounded-repair plan only)
  → bounded repair (only when the plan is non-empty; re-validating every row)
  → each arm's pre-integration revised version → integration / judge / decision.

The review audit is optional; the post-write revision audit is mandatory.
Legacy opt-outs cannot suppress it. The suite pins the prompts, the mandatory
audit, the empty-plan path and the
one-row repair path against the repo's stub agent.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
STUB = WS / ".paper_test" / "stub_agent.py"
FAILS: list[str] = []
TMPDIRS: list[Path] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def run(args, *, env=None, **kw):
    merged = os.environ.copy()
    merged.pop("PAPER_REVISION_AUDIT", None)
    merged.pop("PAPER_STUB_REVISION_AUDIT_ROWS", None)
    merged.update(env or {})
    return subprocess.run(
        [sys.executable, str(WS / "paper_refine_pipeline.py"), *args],
        capture_output=True, text=True, timeout=1200, env=merged, **kw)


def make_source(tmp: Path) -> Path:
    src = tmp / "source"
    src.mkdir(parents=True)
    (src / "manuscript-o.md").write_text(
        "# Title\n\nA stub manuscript for the revision-audit test.\n", encoding="utf-8")
    return src


def setup_and_run(prefix: str, *, env=None, agent=STUB, retries=0, only=None):
    tmp = scratch(prefix)
    src = make_source(tmp)
    root = tmp / "root"
    r = run(["setup", "--source", str(src), "--root", str(root), "--rounds", "1",
             "--judges", "1", "--rewrites", "0", "--revises", "1", "--integrators", "0"], env=env)
    if r.returncode != 0:
        return tmp, root, r
    args = ["run", "--root", str(root), "--agent-cmd",
            json.dumps([sys.executable, str(agent)]), "--retries", str(retries),
            "--retry-backoff", "0"]
    r = run(args + (["--only", only] if only else []), env=env)
    return tmp, root, r


def revive(sb: Path) -> dict:
    state = json.loads((sb.parent.parent / "state.json").read_text(encoding="utf-8"))
    return state["runs"].get("r1_a2_revise") or {}


def test_prompts():
    print("\n== the prompts state the strategy ==")
    pp = load("rev_audit_pipeline", WS / "paper_refine_pipeline.py")
    tmp = scratch("rev_audit_prompt_")
    sb = tmp / "sandbox"
    sb.mkdir()
    audit = pp.audit_prompt(sb, "r1_audit", 1)
    check("the review audit adds no findings", "THIS AUDIT ADDS NO FINDINGS" in audit)
    check("the review audit requires adds=[]", "`adds` MUST be `[]`" in audit)
    check("unresolved observations have their own file", "audit/UNRESOLVED.md" in audit)
    revise = pp.revise_prompt(sb, "r1_a2_revise", 1)
    check("the reviser re-validates every finding", "RE-VALIDATE IT" in revise)
    check("a rejected finding is recorded, not applied",
          "revalidated: rejected" in revise and "unable — <reason>" in revise)
    ra = pp.revision_audit_prompt(sb, "r1_a2_revise", 1)
    check("the revision audit writes only the plan", "write only the BOUNDED-REPAIR PLAN" in ra.lower() or
          "BOUNDED-REPAIR PLAN" in ra)
    check("the revision audit never edits", "you do NOT edit the manuscript" in ra)
    check("the plan schema is named", "RP-001" in ra and "REPAIR_PLAN.json" in ra)
    check("the revision audit reads the merged probe list, not a missing directory",
          "cold_start_review/" not in ra and "guided_review/round2/findings_extra.json" in ra)
    rr = pp.revision_repair_prompt(sb, "r1_a2_revise", 1, 2)
    check("the repair re-validates every row", "RE-VALIDATE EVERY PLANNED REPAIR" in rr)
    check("the repair applies only confirmed rows", "Apply only `confirmed` rows" in rr)
    check("the repair is one pass", "ONE pass" in rr)
    check("the repair names the readme-mode hand-off destination",
          "README-AUTHOR-TO-COMPLETE.md" in rr)


def test_chain_guards():
    print("\n== the chain's guards (plan shape, ledger, bookkeeping) ==")
    pp = load("rev_audit_guards", WS / "paper_refine_pipeline.py")
    sb = scratch("rev_audit_guards_") / "sb"
    (sb / "revised").mkdir(parents=True)
    plan_dir = sb / "revision_audit"
    plan_dir.mkdir()

    def write_plan(rows):
        (plan_dir / "REPAIR_PLAN.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")

    def full_row(**over):
        row = {"id": "RP-001", "file": "manuscript.md",
               "location": "Results, paragraph 3", "wrong": "n = 12",
               "correct": "n = 13", "basis": "raw-data/table1.csv row 2",
               "edit": "replace n = 12 with n = 13",
               "evidence": "guided_review/findings.json F-001"}
        row.update(over)
        return row

    write_plan([{"id": "RP-001", "file": "manuscript.md"}])
    check("a plan row with no described repair invalidates the plan",
          pp._revision_plan_rows(sb) is None)
    write_plan([full_row()])
    rows = pp._revision_plan_rows(sb)
    check("a well-formed plan is accepted", rows and rows[0]["id"] == "RP-001", str(rows))
    write_plan([full_row(),
                full_row(id="RP-001", file="other.md")])
    check("a duplicate plan id invalidates the plan", pp._revision_plan_rows(sb) is None)
    write_plan([full_row(file="../base/manuscript.md")])
    check("a plan row outside the package invalidates the plan",
          pp._revision_plan_rows(sb) is None)
    write_plan([full_row(file="")])
    check("a plan row without a file invalidates the plan",
          pp._revision_plan_rows(sb) is None)
    write_plan([full_row(basis="")])
    check("a plan row without a deciding basis invalidates the plan",
          pp._revision_plan_rows(sb) is None)
    write_plan([full_row(edit="")])
    check("a plan row without the proposed repair invalidates the plan",
          pp._revision_plan_rows(sb) is None)
    write_plan(["not-an-object"])
    check("a non-object plan row invalidates the plan (never '0 rows')",
          pp._revision_plan_rows(sb) is None)

    plan_rows = [{"id": "RP-001", "file": "manuscript.md"},
                 {"id": "RP-002", "file": "manuscript.md"}]
    (sb / "revised" / "REPAIR_LEDGER.json").write_text(json.dumps({"rows": [
        {"id": "RP-001", "verdict": "confirmed", "reason": "stub"},
        {"id": "RP-002", "verdict": "rejected", "reason": "the base agrees with the revision"},
    ]}), encoding="utf-8")
    problem, counts = pp._revision_repair_ledger(sb, plan_rows)
    check("a complete re-validation ledger is accepted",
          not problem and counts == {"confirmed": 1, "rejected": 1},
          f"{problem!r} {counts!r}")
    (sb / "revised" / "REPAIR_LEDGER.json").write_text(json.dumps({"rows": [
        {"id": "RP-001", "verdict": "confirmed", "reason": "stub"},
    ]}), encoding="utf-8")
    problem, _counts = pp._revision_repair_ledger(sb, plan_rows)
    check("a ledger that omits a planned row is detected", bool(problem), problem)
    (sb / "revised" / "REPAIR_LEDGER.json").write_text(json.dumps({"rows": [
        {"id": "RP-001", "verdict": "maybe", "reason": "stub"},
    ]}), encoding="utf-8")
    problem, _counts = pp._revision_repair_ledger(sb, plan_rows)
    check("a ledger verdict outside confirmed|rejected is detected", bool(problem), problem)
    check("the repair ledger is pipeline bookkeeping (never judged/pinned/shipped)",
          pp.is_bookkeeping_name("REPAIR_LEDGER.json")
          and pp.is_bookkeeping_name("REPAIR_LEDGER.md"))
    # F07: a crash AFTER the audit record was stored must not suppress the
    # unfinished repair/post-repair postcheck. The scheduler used to re-enter the
    # chain only when `revision_audit` was absent, which made the guard inside
    # run_revision_chain unreachable in exactly this state.
    rec = {"kind": "revise", "status": "done"}
    check("F07 no audit record yet is pending", pp.revision_chain_pending(rec))
    rec["revision_audit"] = {"status": "failed", "error": "bad plan"}
    check("F07 a failed audit is retried", pp.revision_chain_pending(rec))
    rec["revision_audit"] = {"status": "skipped", "reason": "revision audit off"}
    check("F07 a legacy skip still owes its mandatory audit", pp.revision_chain_pending(rec))
    rec["revision_audit"] = {"status": "skipped", "reason": "manual mode: re-run that round"}
    check("F07 a manual-mode skip resumes on an automated run",
          pp.revision_chain_pending(rec))
    rec["revision_audit"] = {"status": "done", "rows": 0}
    check("F07 an empty plan still owes independent final verification", pp.revision_chain_pending(rec))
    rec["revision_audit"] = {"status": "done", "rows": 2}
    check("F07 a non-empty plan with no repair record is pending",
          pp.revision_chain_pending(rec))
    rec["revision_repair"] = {"status": "done"}
    check("F07 a finished repair whose postcheck never ran is pending",
          pp.revision_chain_pending(rec))
    rec["revision_chain"] = "complete"
    rec["write_quality"] = {"status": "done"}
    check("F07 a completed chain is not re-entered", not pp.revision_chain_pending(rec))


def _run_rec(root: Path, rid: str) -> dict:
    return (json.loads((root / "state.json").read_text(encoding="utf-8"))
            ["runs"].get(rid) or {})


def test_skip():
    print("\n== legacy opt-outs do not skip the mandatory revision audit ==")
    _, root, r = setup_and_run("rev_audit_skip_", env={"PAPER_REVISION_AUDIT": "off"})
    check("the round completes", r.returncode == 0, (r.stdout or r.stderr)[-300:])
    audit = _run_rec(root, "r1_a2_audit")
    check("the mandatory audit ran in its own run",
          (audit.get("revision_audit") or {}).get("status") == "done")
    sb = root / "runs" / "r1_a2_audit"
    check("an audit plan is written", (sb / "revision_audit" / "REPAIR_PLAN.json").exists())
    check("the arm's sandbox is untouched by the audit",
          not (root / "runs" / "r1_a2_revise" / "revised_prerepair").exists())


def test_empty_plan():
    print("\n== an empty plan ends at the revised version ==")
    _, root, r = setup_and_run("rev_audit_empty_")
    check("the round completes", r.returncode == 0, (r.stdout or r.stderr)[-300:])
    audit = _run_rec(root, "r1_a2_audit").get("revision_audit") or {}
    check("the audit ran", audit.get("status") == "done", str(audit))
    check("the plan is empty", audit.get("rows") == 0, str(audit))
    check("the empty audit plan announces no bounded repair",
          "no bounded repair triggered" in (r.stdout or ""),
          (r.stdout or "")[-400:])
    check("the repair step is skipped",
          _run_rec(root, "r1_a2r_repair").get("status") == "skipped")
    check("the verification step is skipped",
          _run_rec(root, "r1_a2r_verify").get("status") == "skipped")
    check("the plan file is present and empty",
          json.loads((root / "runs" / "r1_a2_audit" / "revision_audit" /
                      "REPAIR_PLAN.json").read_text())["rows"] == [])


def test_one_row_repair():
    print("\n== a non-empty plan runs one bounded repair and re-verifies ==")
    _, root, r = setup_and_run("rev_audit_rows_",
                               env={"PAPER_STUB_REVISION_AUDIT_ROWS": "1"})
    check("the round completes", r.returncode == 0, (r.stdout or r.stderr)[-400:])
    audit = (_run_rec(root, "r1_a2_audit").get("revision_audit") or {})
    repair = (_run_rec(root, "r1_a2r_repair").get("revision_repair") or {})
    verify = (_run_rec(root, "r1_a2r_verify").get("repair_verify") or {})
    check("the audit found one row", audit.get("rows") == 1, str(audit))
    check("the repair ran", repair.get("status") == "done", str(repair))
    check("the repaired candidate was verified", verify.get("status") == "done", str(verify))
    runs = json.loads((root / "state.json").read_text(encoding="utf-8"))["runs"]
    check("a distinct, clean repair is judged in the main field",
          any(rec.get("kind") == "judge" and rec.get("target_id") == "a2r"
              and rec.get("status") == "done" for rec in runs.values()))
    rsb = root / "runs" / "r1_a2r_repair"
    check("the audited bytes are preserved", (rsb / "revised_prerepair").is_dir())
    ledger = rsb / "revised_postrepair" / "REPAIR_LEDGER.json"
    check("the accepted repair is in revised_postrepair/",
          (rsb / "revised_postrepair").is_dir() and not (rsb / "revised").exists())
    check("the repair recorded its re-validation", ledger.is_file())
    if ledger.is_file():
        rows = json.loads(ledger.read_text(encoding="utf-8")).get("rows") or []
        check("the row was confirmed", rows and rows[0].get("verdict") == "confirmed",
              str(rows[:1]))
    check("the arm stayed done", _run_rec(root, "r1_a2_revise").get("status") == "done")


def test_verify_warns_without_looping():
    print("\n== a failed verification WARNS for the author and never loops back ==")
    # A legacy row without an explicit kind is reported as unresolved but
    # cannot trigger a retry. It still carries all required evidence fields.
    warn_row = json.dumps([{"id": "RP-001", "file": "manuscript.md",
                            "location": "stub", "wrong": "stale", "correct": "fixed",
                            "basis": "stub plan", "evidence": "still broken"}])
    _, root, r = setup_and_run(
        "rev_audit_warn_",
        env={"PAPER_STUB_REVISION_AUDIT_ROWS": "1",
             "PAPER_STUB_VERIFY_ROWS": warn_row})
    check("the round completes (no loopback)", r.returncode == 0,
          (r.stdout or r.stderr)[-400:])
    verify = _run_rec(root, "r1_a2r_verify")
    vr = verify.get("repair_verify") or {}
    check("verification stays done", vr.get("status") == "done", str(vr))
    check("the reasons are recorded as warnings", bool(vr.get("warnings")), str(vr))
    check("verification was not retried as a failure",
          [a.get("source") for a in (verify.get("attempts_log") or [])] == ["postcheck"],
          str([a.get("source") for a in (verify.get("attempts_log") or [])]))
    check("the repair ran exactly once",
          _run_rec(root, "r1_a2r_repair").get("status") == "done")
    d = run(["decide", "--root", str(root)])
    check("a successful repair is not reported as FAILED",
          "the bounded repair FAILED" not in ((d.stdout or "") + (d.stderr or "")),
          (d.stdout or d.stderr)[-400:])
    report = root / "reports" / "REVISION_VERIFY_WARNINGS.md"
    check("decide writes the author warning report", report.is_file(),
          (d.stdout or d.stderr)[-300:])
    if report.is_file():
        text = report.read_text(encoding="utf-8")
        check("the warning names the run and the reason",
              "r1_a2r_verify" in text and "RP-001" in text)


def test_verify_retries_confirmed_failure():
    print("\n== a confirmed repair failure retries the repair and verifies fresh bytes ==")
    tmp = scratch("repair_verify_retry_")
    wrapper = tmp / "agent.py"
    first_verification = tmp / "first-verification"
    rejected = [{"id": "RP-001", "kind": "unresolved", "file": "manuscript.md",
                 "location": "opening paragraph", "wrong": "stale submitted text",
                 "correct": "corrected submitted text", "basis": "The planned correction is absent.",
                 "evidence": "Read the opening paragraph of the submitted document."}]
    wrapper.write_text(
        "import os, sys\nfrom pathlib import Path\n"
        f"sys.path.insert(0, {str(STUB.parent)!r})\n"
        "import stub_agent\n"
        "prompt = sys.stdin.read()\n"
        f"flag = Path({str(first_verification)!r})\n"
        "if 'INDEPENDENT REPAIR VERIFIER' in prompt and not flag.exists():\n"
        "    flag.touch()\n"
        f"    os.environ['PAPER_STUB_VERIFY_ROWS'] = {json.dumps(rejected)!r}\n"
        "sys.exit(stub_agent.main(prompt))\n", encoding="utf-8")
    env = {"PAPER_STUB_REVISION_AUDIT_ROWS": "1", "PAPER_STUB_VERIFY_ROWS": ""}
    _, root, _ = setup_and_run(
        "rev_audit_retry_", agent=wrapper, env=env,
        only="review,review_finding_filtering,revise,r1_a2_audit,r1_a2r_repair")
    args = ["run", "--root", str(root), "--agent-cmd", json.dumps([sys.executable, str(wrapper)]),
            "--retries", "1", "--retry-backoff", "0"]
    run(args + ["--only", "r1_a2r_verify"], env=env)
    check("a verifier-only invocation records the verdict without launching a repair",
          _run_rec(root, "r1_a2r_verify").get("status") == "done"
          and _run_rec(root, "r1_a2r_repair").get("stage_attempts") == 1)
    result = run(args, env=env)
    check("the round finishes after the repair retry", result.returncode == 0,
          (result.stdout or result.stderr)[-600:])
    repair = _run_rec(root, "r1_a2r_repair")
    verify = _run_rec(root, "r1_a2r_verify")
    check("the repair and verifier each ran twice",
          repair.get("stage_attempts") == verify.get("stage_attempts") == 2)
    check("the repair owns the rejection in attempt history",
          [item.get("ok") for item in repair.get("attempts_log", [])] == [False, True])
    check("the earlier verifier output remains archived",
          any((p / "AUDIT.json").is_file() for p in (root / "runs").glob("r1_a2r_verify_try*_failed")))
    check("the original audit and revision ran once",
          _run_rec(root, "r1_a2_audit").get("stage_attempts") ==
          _run_rec(root, "r1_a2_revise").get("stage_attempts") == 1)
    prompt = root / "runs" / "r1_a2r_repair" / "PROMPT.md"
    check("the retry transcript names the previous verifier failure",
          prompt.is_file() and "stale submitted text" in prompt.read_text(encoding="utf-8"))
    check("retry diagnostics name the repair stage and run",
          "TIER-WARNING-RETRY_ATTEMPT: [revision_repair] r1_a2r_repair:" in
          ((result.stdout or "") + (result.stderr or "")))


def test_failed_audit_is_skipped():
    print("\n== a failed mandatory audit FAILS the round (rule 13) ==")
    tmp = scratch("rev_audit_fail_")
    src = make_source(tmp)
    root = tmp / "root"
    wrapper = tmp / "stub_fail_audit.py"
    wrapper.write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(WS / '.paper_test')!r})\n"
        "import stub_agent\n"
        "prompt = sys.stdin.read()\n"
        # A TRUE failure: exit BEFORE writing the plan. A process that wrote a
        # complete plan is re-verified instead of failed (the recovery
        # contract), so it would not exercise this path.
        "if 'REVISION AUDITOR' in prompt:\n"
        "    sys.exit(1)\n"
        "sys.exit(stub_agent.main(prompt))\n", encoding="utf-8")
    r = run(["setup", "--source", str(src), "--root", str(root), "--rounds", "1",
             "--rewrites", "0", "--revises", "1", "--integrators", "0", "--judges", "1"])
    check("the root is created", r.returncode == 0, (r.stderr or r.stdout)[-300:])
    r = run(["run", "--root", str(root), "--retries", "0",
             "--agent-cmd", json.dumps([sys.executable, str(wrapper)])])
    # Rule 13 names exactly ONE stage that may settle as skipped on exhaustion:
    # the independent verification. The audit is mandatory, so an exhausted audit
    # fails the round (exit 3) instead of publishing an unaudited arm.
    check("the round stays incomplete when the mandatory audit failed",
          r.returncode == 3, (r.stdout or r.stderr)[-400:])
    check("the audit step is recorded as failed",
          _run_rec(root, "r1_a2_audit").get("status") == "failed")
    check("the failed attempt is archived, not deleted",
          (root / "runs" / "r1_a2_audit_try1_failed").is_dir())
    _rep = _run_rec(root, "r1_a2r_repair") or {}
    check("the repair never ran", _rep.get("status") != "done" and not _rep.get("attempts"),
          str({k: _rep.get(k) for k in ("status", "attempts", "stage_attempts")}))
    check("the revise arm was never re-run", _run_rec(root, "r1_a2_revise").get("status") == "done")


def test_failed_repair_keeps_verification_open():
    print("\n== a failed repair keeps the post-repair path open (rule 13) ==")
    tmp = scratch("rev_audit_repair_fail_")
    src = make_source(tmp)
    root = tmp / "root"
    sentinel = tmp / "repair_failed_once"
    wrapper = tmp / "stub_fail_repair_once.py"
    wrapper.write_text(
        "import sys, pathlib\n"
        f"sys.path.insert(0, {str(WS / '.paper_test')!r})\n"
        "import stub_agent\n"
        "prompt = sys.stdin.read()\n"
        f"sentinel = pathlib.Path({str(sentinel)!r})\n"
        # A TRUE failure: exit BEFORE writing the ledger/edits (a complete
        # ledger is re-verified, not failed). Fail only ONCE, so the next
        # invocation's retry can produce the repaired candidate.
        "if 'BOUNDED REPAIR' in prompt and not sentinel.exists():\n"
        "    sentinel.write_text('1')\n"
        "    sys.exit(1)\n"
        "sys.exit(stub_agent.main(prompt))\n", encoding="utf-8")
    r = run(["setup", "--source", str(src), "--root", str(root), "--rounds", "1",
             "--rewrites", "0", "--revises", "1", "--integrators", "0", "--judges", "1"])
    check("the root is created", r.returncode == 0, (r.stderr or r.stdout)[-300:])
    r = run(["run", "--root", str(root), "--retries", "0",
             "--agent-cmd", json.dumps([sys.executable, str(wrapper)])],
            env={"PAPER_STUB_REVISION_AUDIT_ROWS": "1"})
    check("the round stays incomplete when the mandatory repair failed",
          r.returncode == 3, (r.stdout or r.stderr)[-400:])
    repair = _run_rec(root, "r1_a2r_repair")
    check("the repair failure is recorded", repair.get("status") == "failed",
          str(repair.get("status")))
    check("the repair's error is kept", bool(repair.get("last_error")),
          str(repair.get("last_error")))
    verify = _run_rec(root, "r1_a2r_verify")
    check("the verification is NOT settled as skipped",
          verify.get("status") not in ("skipped", "done"), str(verify.get("status")))
    check("the verification was not started", not verify.get("attempts"))
    check("the revise arm was never re-run", _run_rec(root, "r1_a2_revise").get("status") == "done")

    # The next invocation retries the failed repair (the wrapper now succeeds),
    # and the still-open verification must run and put a2r on the panel.
    r = run(["run", "--root", str(root), "--retries", "0",
             "--agent-cmd", json.dumps([sys.executable, str(wrapper)])],
            env={"PAPER_STUB_REVISION_AUDIT_ROWS": "1"})
    check("the retry finishes the round", r.returncode == 0,
          (r.stdout or r.stderr)[-400:])
    verify = _run_rec(root, "r1_a2r_verify")
    check("the verification ran after the repair succeeded",
          verify.get("status") == "done", str(verify.get("status")))
    field = (json.loads((root / "state.json").read_text(encoding="utf-8"))
             ["rounds"]["1"].get("field") or [])
    check("the repaired candidate entered the judge field", "a2r" in field, str(field))


def cleanup():
    for d in TMPDIRS:
        shutil.rmtree(d, ignore_errors=True)


def main() -> int:
    try:
        test_prompts()
        test_chain_guards()
        test_skip()
        test_empty_plan()
        test_one_row_repair()
        test_verify_warns_without_looping()
        test_verify_retries_confirmed_failure()
        test_failed_audit_is_skipped()
        test_failed_repair_keeps_verification_open()
    finally:
        cleanup()
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
        return 1
    print("ALL REVISION-AUDIT CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
