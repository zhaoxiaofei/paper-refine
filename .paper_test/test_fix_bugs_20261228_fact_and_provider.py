#!/usr/bin/env python3
"""The 2026-12-28 revise incident: new-fact contract and provider limits.

Run:  conda run -n paper-refine-test python \
          .paper_test/test_fix_bugs_20261228_fact_and_provider.py

Pinned here:
  * the prompt's manual-required rule and the shared D8 block tell every
    editing stage that a value absent from the base submitted sentence is a
    NEW FACT even when the evidence areas carry it; the manual hand-off is the
    route, never an appended manuscript fact;
  * `max_output_tokens` is classified as a response-length limit (not an input
    context overflow); a five-hour usage window is a resettable pause, a bare
    HTTP 429 is a transient rate limit, and billing/quota exhaustion is
    permanent;
  * the failure recap names the provider's actual line, not the Codex banner;
  * a usage-window refusal pauses the attempt without spending retry budget;
  * a response-limit or quota failure is not offered a continuation;
  * the fact-survival gate lists every offending item (the six-item message
    no longer stops at five); and
  * the sandbox selfcheck previews an appended value before the marker.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(WS))
sys.path.insert(0, str(WS / "agent-common"))

spec = importlib.util.spec_from_file_location(
    "paper_20261228_fact_provider", str(WS / "paper_refine_pipeline.py"))
pp = importlib.util.module_from_spec(spec)
sys.modules["paper_20261228_fact_provider"] = pp
spec.loader.exec_module(pp)

FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix):
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_prompt_contract():
    print("\n== the prompt states the new-fact rule and the manual route ==")
    block = pp.content_edit_policy_block(prefer_repair=True)
    check("the shared repair block names the new fact",
          "corresponding base submitted sentence does not state" in block
          and "It is a NEW" in block and "FACT, not a correction" in block,
          block[:400])
    check("it reserves the manual hand-off for evidence-area facts",
          "base submitted documents do not state" in block
          and "record it in the manual hand-off" in block,
          block[:400])
    check("the shared D8 block carries the same rule",
          "base submitted sentence did not state" in pp.SHARED_DECISION_BLOCK
          and "Do not append it to the manuscript" in pp.SHARED_DECISION_BLOCK,
          pp.SHARED_DECISION_BLOCK[-800:])


def test_provider_classification():
    print("\n== provider output caps, usage windows, rate limits and quota ==")
    for text in (
            "ERROR: Incomplete response returned, reason: max_output_tokens",
            "ERROR: incomplete response returned, reason: max_output_tokens",
            "the chat completion was truncated (finish_reason='length', max_tokens=4096)"):
        check(f"output cap: {text[:48]!r}",
              pp.agent_failure_kind("", text) == "response_limit", text)
        detail = pp.agent_failure_detail("", text, "response_limit")
        check("the recap names the output-cap line",
              ("incomplete response" in detail.lower() and "max_output_tokens" in detail)
              or "truncated" in detail.lower() or "finish_reason" in detail.lower(),
              detail)
    for text in (
            "ERROR: You’ve hit your usage limit. Upgrade to Pro ... "
            "or try again at 6:42 PM.",
            "ERROR: You've hit your usage limit. ...",
            "ERROR: usage limit reached",
            "ERROR: quota exceeded"):
        check(f"usage window: {text[:48]!r}",
              pp.agent_failure_kind("", text) == "quota_wait", text)
        check("the recap names the usage-window line",
              bool(pp.agent_failure_detail("", text, "quota_wait")), text)
    for text in (
            "Error: insufficient_quota",
            "ERROR: billing hard limit reached"):
        check(f"permanent quota: {text[:48]!r}",
              pp.agent_failure_kind("", text) == "quota", text)
        check("the recap names the billing/quota line",
              bool(pp.agent_failure_detail("", text, "quota")), text)
    for text in (
            "HTTP 429 Too Many Requests",
            "ERROR: rate limit exceeded",
            "ERROR: rate_limit_error"):
        check(f"transient rate limit: {text[:48]!r}",
              pp.agent_failure_kind("", text) == "rate_limit", text)
        check("the recap names the rate-limit line",
              bool(pp.agent_failure_detail("", text, "rate_limit")), text)
    check("ordinary prose is not a usage-window refusal",
          pp.agent_failure_kind("", "The manuscript reports a usage limit of 5.") == "")
    check("ordinary prose is not an output cap",
          pp.agent_failure_kind("", "The manuscript describes the response format.") == "")
    quota_line = ("ERROR: You've hit your usage limit. Upgrade to Pro ... "
                  "or try again at 6:42 PM.")
    check("a usage-window failure is NOT terminal",
          pp.agent_error_terminal_kind(quota_line) == "")
    check("an old record labelled quota still uses the usage-window text",
          pp.agent_error_terminal_kind(quota_line, "quota") == "")
    check("a bare 429 is NOT terminal",
          pp.agent_error_terminal_kind("HTTP 429 Too Many Requests") == "")
    check("the raw permanent quota line is terminal by itself",
          pp.agent_error_terminal_kind("ERROR: insufficient_quota") == "quota")
    check("a missing credential is terminal",
          pp.agent_error_terminal_kind("ERROR: MISSING_CREDENTIAL") == "credential")
    check("a permanent quota recap without a provider detail is terminal",
          pp.agent_error_terminal_kind(
              "the provider refused the session for a permanent billing/quota reason")
          == "quota")
    for kind in ("response_limit", "quota_wait", "quota", "rate_limit"):
        check(f"{kind} retry prompt is a process failure, not a rejected artifact",
              kind in pp.PROCESS_FAILURE_KINDS, str(pp.PROCESS_FAILURE_KINDS))
    local = timezone(timedelta(hours=8))
    now = datetime(2026, 12, 28, 16, 2, tzinfo=local)
    check("a clock reset time is parsed",
          9600 <= pp.provider_quota_wait_seconds("try again at 6:42 PM", now=now) <= 9660,
          str(pp.provider_quota_wait_seconds("try again at 6:42 PM", now=now)))
    check("a relative reset time is parsed",
          14400 <= pp.provider_quota_wait_seconds("try again in 4 hours", now=now) <= 14500,
          str(pp.provider_quota_wait_seconds("try again in 4 hours", now=now)))
    check("a 24-hour reset time is parsed",
          9600 <= pp.provider_quota_wait_seconds("reset at 18:42", now=now) <= 9660,
          str(pp.provider_quota_wait_seconds("reset at 18:42", now=now)))
    old = os.environ.pop("PAPER_PROVIDER_QUOTA_WAIT_SECONDS", None)
    try:
        check("a message with no reset uses the four-hour fallback",
              pp.provider_quota_wait_seconds("usage window exceeded", now=now) == 4 * 3600,
              str(pp.provider_quota_wait_seconds("usage window exceeded", now=now)))
    finally:
        if old is not None:
            os.environ["PAPER_PROVIDER_QUOTA_WAIT_SECONDS"] = old


def test_attempt_recap_and_no_continuation():
    print("\n== the attempt recap, no-continuation and wait loop ==")
    sb = scratch("fb1228_")
    (sb / "PROMPT.md").write_text("noop\n", encoding="utf-8")
    rec = {"id": "r1_a2_revise", "kind": "revise", "round": 1,
           "sandbox": str(sb)}
    cases = (
        ("quota_wait", "ERROR: You’ve hit your usage limit. ... try again at 6:42 PM."),
        ("quota", "ERROR: insufficient_quota"),
        ("response_limit", "ERROR: Incomplete response returned, reason: max_output_tokens"),
        ("rate_limit", "ERROR: HTTP 429 Too Many Requests"),
    )
    for kind, line in cases:
        cmd = [sys.executable, "-c",
               f"import sys; print({line!r}, file=sys.stderr); sys.exit(1)"]
        res = pp._execute_attempt_raw(sb, rec, cmd, 30)
        check(f"{kind}: the process classifies as {kind}",
              res.get("failure_kind") == kind, str(res.get("failure_kind")))
        check(f"{kind}: the recap shows the provider line",
              (line.split(".")[0].strip() in str(res.get("error") or ""))
              or ("usage limit" in str(res.get("error") or ""))
              or ("max_output_tokens" in str(res.get("error") or ""))
              or ("429" in str(res.get("error") or "")),
              str(res.get("error")))
        if kind in ("quota_wait", "quota", "response_limit", "rate_limit"):
            check(f"{kind}: no continuation is offered",
                  pp.resume_unfinished_reason(
                      type("C", (), {})(),
                      {"status": "failed", "kind": "revise",
                       "last_error": str(res.get("error") or ""),
                       "last_failure_kind": kind}) == "")
    # A CLI that echoes a long prompt must not hide the terminal credential
    # line from the scheduler.
    sb2 = scratch("fb1228_cred_")
    (sb2 / "PROMPT.md").write_text("noop\n", encoding="utf-8")
    rec_cred = {"id": "cred", "kind": "revise", "round": 1,
                "sandbox": str(sb2)}
    credential = "ERROR: MISSING_CREDENTIAL: no API key for provider route"
    cmd = [sys.executable, "-c",
           "import sys; print('P' * 20000); "
           f"print({credential!r}, file=sys.stderr); sys.exit(1)"]
    res_cred = pp._execute_attempt_raw(sb2, rec_cred, cmd, 30)
    check("a long prompt echo does not hide the terminal credential line",
          "MISSING_CREDENTIAL" in str(res_cred.get("error") or "")
          and pp.agent_error_is_non_retryable(res_cred.get("error") or ""),
          str(res_cred.get("error") or "")[:300])

    pp._PROVIDER_WAIT_UNTIL.clear()
    rec2 = {"id": "wait", "agent_model": {"harness": "gpt-codex"}}
    calls = []

    def run_once():
        calls.append(1)
        if len(calls) == 1:
            return {"failure_kind": "quota_wait", "provider_wait_seconds": 10,
                    "error": "provider usage window exhausted"}
        return {"rc": 0, "failure_kind": ""}

    clock_now = [0.0]

    def clock():
        return clock_now[0]

    def sleeper(seconds):
        clock_now[0] += seconds

    got = pp.run_with_provider_wait(run_once, rec2, clock=clock, sleeper=sleeper)
    check("a usage-window result is rerun after the wait",
          got.get("rc") == 0 and len(calls) == 2, str((got, len(calls))))
    check("the wait is recorded on the run record",
          bool(rec2.get("provider_waits")), str(rec2.get("provider_waits")))
    check("the wait did not return a failed attempt to the scheduler",
          got.get("failure_kind") == "", str(got))


def test_fact_gate_lists_all_six():
    print("\n== the fact gate lists every added item ==")
    root = scratch("fb1228_facts_")
    base, cand = root / "base", root / "revised"
    base.mkdir()
    cand.mkdir()
    write(base / "main.md",
          "\n\n".join(f"We measured {n} cells." for n in range(10, 20)) + "\n")
    write(cand / "main.md",
          "\n\n".join(
              f"We measured {n} cells" + (f" plus {n + 90} batches." if n < 16 else ".")
              for n in range(10, 20)) + "\n")
    problems = pp.fact_preservation_problems(base, cand, "revise")
    check("six added values are reported", bool(problems), str(problems)[:200])
    text = " ".join(problems)
    missing = [str(n + 90) for n in range(10, 16) if f"added {n + 90}" not in text]
    check("every added value is named (no five-item truncation)",
          not missing, f"missing={missing} text={text[:800]}")


def _write_root_state(root, rec):
    write(root / "state.json", json.dumps({"runs": {rec["id"]: rec}}) + "\n")
    write(root / "pipeline_config.json", "{}\n")


def test_selfcheck_preview():
    print("\n== the sandbox selfcheck previews the postcheck's own gates ==")
    root = scratch("fb1228_selfcheck_")
    sb = root / "runs" / "r1"
    write(sb / "base" / "main.md", "We measured 10 cells.\n")
    write(sb / "revised" / "main.md", "We measured 10 cells and 99 batches.\n")
    write(sb / "_pipeline_done.json",
          '{"stage":"revise","run_id":"r1","round":1,"status":"complete"}\n')
    _ok, errs, warns = pp.sandbox_selfcheck(sb, "revise", "r1", 1)
    blob = "\n".join(errs + warns)
    check("without a run record the preview is advisory",
          any("gained a value or identifier" in e and "99" in e for e in warns)
          and not any("gained a value or identifier" in e for e in errs), blob[:800])
    _write_root_state(root, {"id": "r1", "kind": "revise", "round": 1,
                             "sandbox": str(sb)})
    _ok, errs, warns = pp.sandbox_selfcheck(sb, "revise", "r1", 1)
    blob = "\n".join(errs + warns)
    check("with the run record an appended value is an error",
          any("gained a value or identifier" in e and "99" in e for e in errs),
          blob[:800])
    check("the preview says the root postcheck remains authoritative",
          "fact-survival preview" in blob, blob[:800])

    # The root's own removal exemption must clear the preview too.
    root2 = scratch("fb1228_exempt_")
    sb2 = root2 / "runs" / "r1"
    write(sb2 / "base" / "main.md",
          "We measured 10 cells.\n\nWe measured 20 cells.\n")
    write(sb2 / "revised" / "main.md",
          "We measured 10 cells and 99 batches.\n\nWe measured 20 cells.\n")
    write(sb2 / "_pipeline_done.json",
          '{"stage":"revise","run_id":"r1","round":1,"status":"complete"}\n')
    _write_root_state(root2, {
        "id": "r1", "kind": "revise", "round": 1, "sandbox": str(sb2),
        "reference_strip": {"files": [{"file": "main.md",
                                      "removed": ["We measured 10 cells."]}]}})
    _ok, errs, warns = pp.sandbox_selfcheck(sb2, "revise", "r1", 1)
    blob = "\n".join(errs + warns)
    check("the root's pipeline-removal exemption clears the preview",
          not any("gained a value or identifier" in e and "99" in e for e in errs),
          blob[:800])

    # Identity typos are candidate-local and must be visible in selfcheck.
    root3 = scratch("fb1228_identity_")
    sb3 = root3 / "runs" / "r1"
    both = "Contact j.smith@univ.edu for data, or jsmith@univ.edu for code.\n"
    write(sb3 / "base" / "main.md", both)
    write(sb3 / "revised" / "main.md", both)
    write(sb3 / "_pipeline_done.json",
          '{"stage":"revise","run_id":"r1","round":1,"status":"complete"}\n')
    _write_root_state(root3, {"id": "r1", "kind": "revise", "round": 1,
                              "sandbox": str(sb3)})
    _ok, errs, warns = pp.sandbox_selfcheck(sb3, "revise", "r1", 1)
    blob = "\n".join(errs + warns)
    check("the identity-typo postcheck gate is previewed",
          any("identity-typo preview" in e for e in errs), blob[:800])

    # A strict content-edit run must see the insertion before the marker.
    root4 = scratch("fb1228_content_")
    sb4 = root4 / "runs" / "r1"
    write(sb4 / "base" / "main.md", "We measured 10 cells.\n")
    write(sb4 / "revised" / "main.md",
          "We measured 10 cells.\n\nAn additional prose unit.\n")
    write(sb4 / "_pipeline_done.json",
          '{"stage":"revise","run_id":"r1","round":1,"status":"complete"}\n')
    _write_root_state(root4, {
        "id": "r1", "kind": "revise", "round": 1, "sandbox": str(sb4),
        "content_edit_policy": {"insertions": False, "deletions": True}})
    _ok, errs, warns = pp.sandbox_selfcheck(sb4, "revise", "r1", 1)
    blob = "\n".join(errs + warns)
    check("a strict content-edit insertion is previewed",
          any("content-edit preview" in e for e in errs), blob[:800])


def test_dsh_failure_propagation():
    print("\n== a dsh stdout turn_end failure is visible to the pipeline ==")
    import contextlib
    import io
    import paper_dsh_runtime

    cases = (
        ("usage", "You've hit your usage limit. try again at 6:42 PM.",
         "unknown", "quota_wait"),
        ("quota", "quota exceeded", "rate_limit", "quota_wait"),
        ("rate", "429 Too Many Requests", "rate_limit", "rate_limit"),
        ("context", "maximum context length is 8192 tokens",
         "context_window", "context_overflow"),
    )
    for label, message, want, want_kind in cases:
        line = json.dumps({"type": "turn_end", "reason": {
            "kind": "error", "code": "", "error": {"message": message}}})
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            failed = paper_dsh_runtime._dsh_failure_line(
                line.encode("utf-8"), "model")
        captured = buf.getvalue()
        check(f"dsh {label}: turn_end is a failed turn", failed is True, captured)
        check(f"dsh {label}: the failure kind is on stderr",
              f"dsh failure kind={want}" in captured, captured)
        check(f"dsh {label}: the pipeline classifies it as {want_kind}",
              pp.agent_failure_kind("", captured) == want_kind,
              f"{pp.agent_failure_kind('', captured)!r}: {captured}")
    buf = io.StringIO()
    line = json.dumps({"type": "turn_end", "reason": {
        "kind": "error", "code": "TRANSPORT",
        "error": {"message": "DeepSeek Messages transport failed"}}})
    with contextlib.redirect_stderr(buf):
        paper_dsh_runtime._dsh_failure_line(line.encode("utf-8"), "model")
    check("a dsh transport failure stays on the harness budget",
          pp.agent_error_is_harness(buf.getvalue()), buf.getvalue())
    buf = io.StringIO()
    line = json.dumps({"type": "turn_end", "reason": {
        "kind": "error", "code": "AUTH",
        "error": {"message": "401 invalid api key"}}})
    with contextlib.redirect_stderr(buf):
        paper_dsh_runtime._dsh_failure_line(line.encode("utf-8"), "model")
    check("a dsh auth failure is credential-terminal",
          pp.agent_error_is_non_retryable(buf.getvalue()), buf.getvalue())


def test_gate_messages_list_all_items():
    print("\n== sibling fact/content-edit messages list every item ==")
    loss = [({"document": "main.md", "line": i,
              "text": f"Deleted sentence {i}."}, [str(100 + i)]) for i in range(6)]
    text = pp._fact_loss_message(loss, "revise")
    missing = [str(100 + i) for i in range(6) if str(100 + i) not in text]
    check("the fact-loss message names every lost value", not missing,
          f"missing={missing} text={text[:500]}")
    unit = [({"document": "main.md", "line": i, "text": f"Unit sentence {i}."},
             f"{i + 10} mg", ["g"]) for i in range(6)]
    text = pp._fact_unit_change_message(unit, "revise")
    missing = [str(i + 10) for i in range(6) if str(i + 10) not in text]
    check("the fact-unit message names every changed number", not missing,
          f"missing={missing} text={text[:500]}")
    root = scratch("fb1228_contentlist_")
    base, cand = root / "base", root / "cand"
    base.mkdir()
    cand.mkdir()
    (base / "main.md").write_text("We measured cells.\n", encoding="utf-8")
    (cand / "main.md").write_text(
        "We measured cells.\n\n" + "\n\n".join(
            f"Extra observation {i}." for i in range(6)) + "\n", encoding="utf-8")
    problems = pp.content_edit_problems(
        None, base, cand, "revise", insertions_allowed=False,
        deletions_allowed=True, prefer_rewrite=False, soft_deletions=False,
        content_retention_flag=False)
    blob = " ".join(problems)
    missing = [str(i) for i in range(6) if f"Extra observation {i}" not in blob]
    check("the content-edit insertion message names every added unit",
          not missing, f"missing={missing} text={blob[:600]}")


def main():
    test_prompt_contract()
    test_provider_classification()
    test_attempt_recap_and_no_continuation()
    test_fact_gate_lists_all_six()
    test_gate_messages_list_all_items()
    test_selfcheck_preview()
    test_dsh_failure_propagation()
    for d in TMPDIRS:
        shutil.rmtree(d, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} CHECK(S) FAILED: {', '.join(FAILS)}")
        return 1
    print("\nALL 2026-12-28 FACT/PROVIDER CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
