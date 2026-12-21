#!/usr/bin/env python3
"""Regression checks for the retry-priority contract (2026-12-21).

After a failure, preventing another failure is the TOP PRIORITY of the retried
run. When the retry fails too (two or more consecutive failed full attempts),
the next retry's prompt escalates: it must do WHATEVER IS NECESSARY TO PREVENT
FURTHER FAILURE IN THE NEXT RETRY, while still carrying the complete failure
list of the last attempt.

Run: python3 .paper_test/test_fix_bugs_20261221_retry_priority.py
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WS = HERE.parent
sys.path.insert(0, str(WS))

import paper_refine_pipeline as pipe  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def _fail(attempt, message, source="postcheck"):
    return {"attempt": attempt, "ok": False, "source": source,
            "n_errors": 1, "n_warnings": 0, "errors": [message], "warnings": []}


def test_first_retry_makes_failure_prevention_the_top_priority():
    rec = {"attempts": 1, "last_error": "bad output",
           "postcheck": {"errors": ["bad output"]},
           "attempts_log": [_fail(1, "bad output")]}
    block = pipe.prior_failure_block(rec)
    check("a retry states that preventing another failure is the top priority",
          "PREVENTING ANOTHER FAILURE IS THE TOP PRIORITY OF THIS RETRY" in block,
          block[:160])
    check("the top-priority statement precedes the failure text",
          block.index("TOP PRIORITY") < block.index("bad output"))
    check("the specific failure is still carried",
          "bad output" in block)
    check("the first retry does not carry the repeated-failure escalation",
          "THE PREVIOUS RETRY ALSO FAILED" not in block)
    check("the content-failure wording is unchanged",
          "failed the orchestrator's checks" in block)


def test_a_failed_retry_escalates_the_next_prompt():
    rec = {"attempts": 2, "last_error": "second bad output",
           "postcheck": {"errors": ["second bad output"]},
           "attempts_log": [_fail(1, "first bad output"),
                            _fail(2, "second bad output")]}
    block = pipe.prior_failure_block(rec)
    check("a retry after a failed retry says the previous retry also failed",
          "THE PREVIOUS RETRY ALSO FAILED" in block)
    check("the escalated prompt demands whatever is necessary",
          "WHATEVER IS NECESSARY TO PREVENT FURTHER FAILURE IN THE NEXT RETRY"
          in block.upper(),
          block[:300])
    check("the escalated prompt still carries the latest failure list",
          "second bad output" in block)
    check("the escalated prompt is placed before the ordinary retry block",
          block.index("THE PREVIOUS RETRY ALSO FAILED")
          < block.index("PREVIOUS ATTEMPT FAILED -- READ THIS FIRST"))
    check("the retry depth is reported as 2", pipe.prior_failure_depth(rec) == 2,
          str(pipe.prior_failure_depth(rec)))


def test_process_failures_keep_their_conditional_wording():
    rec = {"attempts": 2, "last_error": "TIMEOUT after 60s",
           "attempts_log": [_fail(1, "TIMEOUT after 60s", source="process"),
                            _fail(2, "TIMEOUT after 60s", source="process")]}
    block = pipe.prior_failure_block(rec)
    check("a repeated timeout is not called a non-transient rejection",
          "NOT a transient crash" not in block, block[:300])
    check("a repeated timeout still escalates",
          "DO WHATEVER IS NECESSARY" in block and "may still work" in block)


def test_success_breaks_the_consecutive_failed_attempt_chain():
    rec = {"attempts_log": [
        _fail(1, "old failure"),
        _fail(2, "old retry failure"),
        {"attempt": 3, "ok": True, "source": "postcheck"},
        _fail(4, "fresh failure"),
    ], "last_error": "fresh failure", "postcheck": {"errors": ["fresh failure"]}}
    check("a success resets the retry depth to one",
          pipe.prior_failure_depth(rec) == 1,
          str(pipe.prior_failure_depth(rec)))
    check("a fresh failure after a success does not escalate",
          "DO WHATEVER IS NECESSARY" not in pipe.prior_failure_block(rec))


def test_auxiliary_sessions_do_not_count_as_a_retry():
    rec = {"attempts_log": [
        _fail(1, "stage failure"),
        _fail(2, "scoped repair failure", source="artifact-repair (process failed)"),
    ], "last_error": "scoped repair failure", "postcheck": {"errors": ["stage failure"]}}
    check("a failed scoped repair does not make the next attempt a retry of a retry",
          pipe.prior_failure_depth(rec) == 1,
          str(pipe.prior_failure_depth(rec)))
    rec["attempts_log"].append(
        _fail(3, "continuation failure", source="continuation (process failed)"))
    check("a failed continuation does not count either",
          pipe.prior_failure_depth(rec) == 1,
          str(pipe.prior_failure_depth(rec)))


def test_synthetic_write_chain_record_uses_the_explicit_depth():
    synthetic = {"id": "x_write-audit", "attempts": 1,
                 "last_error": "audit refused", "last_failure_kind": "content"}
    check("a synthetic record with one failure does not escalate",
          "DO WHATEVER IS NECESSARY" not in pipe.prior_failure_block(synthetic))
    first = pipe.prior_failure_block(dict(synthetic, retry_failures=1))
    repeated = pipe.prior_failure_block(dict(synthetic, retry_failures=2))
    check("retry_failures=1 is the ordinary retry block",
          "DO WHATEVER IS NECESSARY" not in first
          and "TOP PRIORITY" in first)
    check("retry_failures=2 escalates the synthetic write chain",
          "DO WHATEVER IS NECESSARY" in repeated
          and "audit refused" in repeated)


def test_retry_block_is_placed_before_the_stage_prompt():
    prompt = "STAGE CONTRACT"
    first = pipe.with_prior_failure(prompt, pipe.PRIOR_FAILURE_NONE)
    check("the FIRST-ATTEMPT label keeps its golden placement (after the prompt)",
          first.startswith(prompt) and "=== FIRST ATTEMPT ===" in first
          and first.index(prompt) < first.index("=== FIRST ATTEMPT ==="),
          first[:80])
    retry = pipe.with_prior_failure(prompt, "=== PREVIOUS ATTEMPT FAILED -- READ THIS FIRST ===")
    check("a retry block is placed before the stage contract",
          retry.startswith("=== PREVIOUS ATTEMPT FAILED")
          and retry.endswith(prompt),
          retry[:80])


def test_first_attempt_is_unchanged():
    block = pipe.prior_failure_block({})
    check("a first attempt still gets the FIRST-ATTEMPT block",
          block.startswith("=== FIRST ATTEMPT ===")
          and "TOP PRIORITY" not in block
          and "DO WHATEVER IS NECESSARY" not in block)


def main() -> int:
    test_first_retry_makes_failure_prevention_the_top_priority()
    test_a_failed_retry_escalates_the_next_prompt()
    test_process_failures_keep_their_conditional_wording()
    test_success_breaks_the_consecutive_failed_attempt_chain()
    test_auxiliary_sessions_do_not_count_as_a_retry()
    test_synthetic_write_chain_record_uses_the_explicit_depth()
    test_retry_block_is_placed_before_the_stage_prompt()
    test_first_attempt_is_unchanged()
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} check(s): {FAILS}")
        return 1
    print("OK: retry priority contract")
    return 0


if __name__ == "__main__":
    sys.exit(main())
