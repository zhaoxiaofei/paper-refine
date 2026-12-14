#!/usr/bin/env python3
"""2026-12-14 revision wave 1: token-stable format-row identity and the
retry-preamble failure class.

Run:  python3 .paper_test/test_fix_bugs_20261214_wave1.py

Two defects found in the 2026-12-13 `zhou-topic3-english-sci-reports-final` run:

F3  A format row's document was its FILE NAME, and every stage re-tokenises
    that name (`-0x…`).  A repair that saved its output under a fresh token
    therefore re-keyed every inherited row as "new" and the bounded-repair gate
    refused a package the stage had not worsened.  Observed three times:
    sci-reports `Supplementary_Information-0xbc2b… -> -0xf708…` (twice) and
    neohet `-0xef93… -> -0x7323…` (`FMT-R5`).

F5  The independent write chain records its retries in a synthetic record with
    no `attempts_log` and no postcheck, so `prior_failure_block` could not see
    the failure class and described EVERY retry -- including a write AUDIT that
    rejected the artifact -- as "a process failure (a timeout or a crash), not
    necessarily a rejection of the output".  The sci-reports write-audit then
    re-ran and passed the very blocker it had just raised.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
spec = importlib.util.spec_from_file_location("paper_rev1214w1", str(WS / "paper_refine_pipeline.py"))
nb = importlib.util.module_from_spec(spec)
sys.modules["paper_rev1214w1"] = nb
spec.loader.exec_module(nb)

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print(f"[ok ] {name}")
    else:
        FAILS.append(name)
        print(f"[FAIL] {name}  {detail}")


def _row(rule, document, location="document", severity="medium"):
    return {"rule": rule, "document": document, "location": location,
            "severity": severity, "evidence": "unchanged evidence"}


def _ev(rows):
    return {"format": {"rows": rows}, "lengths": {"over_limit": []},
            "placeholders": {"count": 0}}


def test_identity_folds_every_token_generation():
    print("\n== F3: a row's document identity survives the token pass ==")
    ident = nb.format_row_document_identity
    check("sci-reports SI tokens fold",
          ident("Supplementary_Information-0xbc2bce07f9ab.docx")
          == ident("Supplementary_Information-0xf708a26d3672.docx"),
          f"{ident('Supplementary_Information-0xbc2bce07f9ab.docx')!r}")
    check("neohet mainText tokens fold",
          ident("submit-neohet-19-2-mainText-FrontiersTemplate-zotero-d4793fa-0xef93a5b7abad.docx")
          == ident("submit-neohet-19-2-mainText-FrontiersTemplate-zotero-d4793fa-0x732372c9355b.docx"))
    check("a legacy 7-hex token before the new one folds",
          ident("submit-cnb-37-3-suppAll-e831b80-0xb304f329f601.tex")
          == ident("submit-cnb-37-3-suppAll-e831b80-0x79b1540906cd.tex"))
    check("a non-document attachment keeps its own identity",
          ident("figure-1-0xabcdef123456.png") == ident("figure-1-0x111111111111.png")
          and ident("figure-1-0xabcdef123456.png") != ident("figure-2-0xabcdef123456.png"))
    check("different documents stay different",
          ident("Cover_Letter_Scientific_Reports-0x1.docx")
          != ident("Supplementary_Information-0x1.docx"))
    check("an empty document field has an empty identity", ident("") == "")


def test_delta_ignores_a_token_change():
    print("\n== F3: the repair gate no longer reports an inherited row as new ==")
    old = "Supplementary_Information-0xbc2bce07f9ab.docx"
    new = "Supplementary_Information-0xf708a26d3672.docx"
    rows = [("FMT-T8c", "medium"), ("FMT-T9d", "medium"), ("FMT-T9h", "low")]
    before = _ev([_row(r, old, severity=s) for r, s in rows])
    after = _ev([_row(r, new, severity=s) for r, s in rows])
    delta = nb.stage_evidence_delta(before, after, None)
    check("the recorded row ids are token-free",
          all(old not in str(x) and new not in str(x)
              for x in delta["format_rows"]["row_ids_after"]),
          delta["format_rows"]["row_ids_after"])
    check("the counts are unchanged", delta["format_rows"]["before"] == 3
          and delta["format_rows"]["after"] == 3)
    problems = nb.repair_regression_problems(delta)
    check("no regression is reported for an identical row set", not problems, problems)


def test_delta_still_sees_a_new_identity():
    print("\n== F3: a genuinely new row is still refused, at equal counts ==")
    doc = "Supplementary_Information-0xbc2bce07f9ab.docx"
    before = _ev([_row("FMT-T8c", doc), _row("FMT-T9d", doc),
                  _row("FMT-T9h", doc, severity="low")])
    # Same rules, same severities, same total -> ONLY the identity check can see it.
    after = _ev([_row("FMT-T8c", doc, location="paragraph 41"), _row("FMT-T9d", doc),
                 _row("FMT-T9h", doc, severity="low")])
    delta = nb.stage_evidence_delta(before, after, None)
    check("the counts alone are unchanged", delta["format_rows"]["before"] == 3
          and delta["format_rows"]["after"] == 3
          and delta["format_rows"]["severity_before"] == delta["format_rows"]["severity_after"])
    problems = nb.repair_regression_problems(delta)
    check("the new identity is reported", any("FMT-T8c" in p for p in problems), problems)


def test_removed_rows_are_not_regressions():
    print("\n== F3: a repair that REMOVES a row is still accepted ==")
    doc = "Supplementary_Information-0xbc2bce07f9ab.docx"
    before = _ev([_row("FMT-T8c", doc), _row("FMT-T9d", doc),
                  _row("FMT-T9h", doc, severity="low")])
    after = _ev([_row("FMT-T8c", doc)])
    delta = nb.stage_evidence_delta(before, after, None)
    check("removal produces no regression",
          not nb.repair_regression_problems(delta),
          nb.repair_regression_problems(delta))


def test_preamble_follows_the_failure_class():
    print("\n== F5: the retry preamble follows the recorded failure class ==")
    rejected = "audit requires manual work: [{'id': 'B01-ARTICLE-AUTHOR-BLOCK'}]"
    rec = {"id": "x_write-audit", "attempts": 1, "last_error": rejected}

    content = dict(rec, last_failure_kind="content")
    block = nb.prior_failure_block(content, None)
    check("a refused artifact is called a rejection",
          "not necessarily a rejection" not in block, block[:200])
    check("the specific-failure wording is used",
          "failed the orchestrator's checks" in block, block[:200])

    harness = dict(rec, last_failure_kind="harness")
    block = nb.prior_failure_block(harness, None)
    check("a session that never ran keeps the process wording",
          "not necessarily a rejection" in block, block[:200])

    unknown = dict(rec, last_failure_kind="something-new")
    block = nb.prior_failure_block(unknown, None)
    check("an unknown class defaults to the rejection wording (fail closed)",
          "not necessarily a rejection" not in block, block[:200])


def test_preamble_backward_compatible():
    print("\n== F5: records that carry no kind behave exactly as before ==")
    process_log = {"id": "y", "attempts_log": [
        {"attempt": 1, "ok": False, "errors": ["boom"], "source": "process"}]}
    check("an explicit process source keeps the process wording",
          "not necessarily a rejection" in nb.prior_failure_block(process_log, None))
    checked_log = {"id": "z", "attempts_log": [
        {"attempt": 1, "ok": False, "errors": ["bad artifact"]}]}
    check("a source-less error keeps the rejection wording",
          "not necessarily a rejection" not in nb.prior_failure_block(checked_log, None))


def main():
    test_identity_folds_every_token_generation()
    test_delta_ignores_a_token_change()
    test_delta_still_sees_a_new_identity()
    test_removed_rows_are_not_regressions()
    test_preamble_follows_the_failure_class()
    test_preamble_backward_compatible()
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} check(s): {FAILS}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
