#!/usr/bin/env python3
"""Regression checks for the 2026-12-14 repair-validator boundary failures.

Run:  conda run -n paper-refine-test python \
          .paper_test/test_fix_bugs_20261214_repair_boundary.py

Pinned here:
  D01  A pure insertion after a sentence-ending period is not rejected just
       because SequenceMatcher aligns the original period with the inserted
       sentence's final period.
  D02  The same alignment for a pure deletion.
  D03  A left-extension replacement (`significant` -> `statistically
       significant`) is realized by a token-aligned diff.
  D04  The ledger-quote check accepts the minimal quotes for those insertions,
       deletions and replacements.
  D05  A pure addition is dropped only when the added text is already present
       at the plan's location, not because it appears elsewhere in the file.
  D06  The token alignment does not hide whitespace content changes.
  D07  The full write-repair check accepts the boundary insertion.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(WS))
sys.path.insert(0, str(WS / "agent-common"))

import paper_refine_pipeline as pp  # noqa: E402

FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def write_pair(root: Path, pre: str, post: str,
               rel: str = "doc.txt") -> tuple[Path, Path]:
    pre_dir, cur_dir = root / "pre", root / "cur"
    pre_dir.mkdir(parents=True, exist_ok=True)
    cur_dir.mkdir(parents=True, exist_ok=True)
    write(pre_dir / rel, pre)
    write(cur_dir / rel, post)
    return pre_dir, cur_dir


# The strings that reproduce the boundary alignment; short fixtures often align
# cleanly by luck, so keep the surrounding words.
INSERT_PRE = (
    "analysis delta word gamma count beta. value keywords word figure data table "
    "count table analysis model method result method gamma count model introduction "
    "keywords")
INSERT_CORRECT = "result data sigma keywords figure."
INSERT_POST = INSERT_PRE.replace(". value", ". " + INSERT_CORRECT + " value", 1)

DELETE_PRE = (
    "value analysis value. sample sample. method figure delta significant method "
    "significant sample")
DELETE_WRONG = "sample sample."
DELETE_POST = (
    "value analysis value. method figure delta significant method significant sample")

REPLACE_PRE = "This is significant."
REPLACE_WRONG = "significant"
REPLACE_CORRECT = "statistically significant"
REPLACE_POST = "This is statistically significant."


def test_pure_insertion_boundary() -> None:
    print("\n== D01: pure insertion at a sentence boundary ==")
    root = scratch("rbD01_")
    pre, cur = write_pair(root, INSERT_PRE, INSERT_POST)
    problem = pp._repair_pure_rows_cover(pre, cur, "doc.txt",
                                        [("", INSERT_CORRECT, "")])
    check("the period-aligned insertion is authorized", problem is None, str(problem))

    extra = INSERT_PRE.replace(
        ". value", ". " + INSERT_CORRECT + " EXTRA value", 1)
    pre2, cur2 = write_pair(scratch("rbD01x_"), INSERT_PRE, extra)
    problem2 = pp._repair_pure_rows_cover(pre2, cur2, "doc.txt",
                                         [("", INSERT_CORRECT, "")])
    check("extra inserted prose is still refused", bool(problem2), str(problem2))


def test_pure_deletion_boundary() -> None:
    print("\n== D02: pure deletion at a sentence boundary ==")
    root = scratch("rbD02_")
    pre, cur = write_pair(root, DELETE_PRE, DELETE_POST)
    problem = pp._repair_pure_rows_cover(pre, cur, "doc.txt",
                                        [(DELETE_WRONG, "", "")])
    check("the period-aligned deletion is authorized", problem is None, str(problem))

    pre2, cur2 = write_pair(
        scratch("rbD02x_"), "alpha beta gamma delta", "alpha delta")
    problem2 = pp._repair_pure_rows_cover(pre2, cur2, "doc.txt",
                                         [("beta", "", "")])
    check("deleting beyond the planned wrong text is still refused",
          bool(problem2), str(problem2))


def test_left_extension_replacement() -> None:
    print("\n== D03: a left-extension replacement ==")
    root = scratch("rbD03_")
    pre, cur = write_pair(root, REPLACE_PRE, REPLACE_POST)
    problem = pp._repair_plan_pairs_cover(
        pre, cur, "doc.txt", [(REPLACE_WRONG, REPLACE_CORRECT, None)])
    check("significant -> statistically significant is realized",
          problem is None, str(problem))

    problem2 = pp._repair_plan_pairs_cover(
        pre, cur, "doc.txt", [(REPLACE_WRONG, "highly significant", None)])
    check("a different replacement does not realize the plan",
          problem2 is True, str(problem2))


def test_minimal_ledger_quotes() -> None:
    print("\n== D04: minimal ledger quotes for boundary-aligned edits ==")
    root = scratch("rbD04_")
    pre, cur = write_pair(root, INSERT_PRE, INSERT_POST)
    check("a minimal pure-insertion quote covers the change",
          pp._repair_spans_cover(pre, cur, "doc.txt",
                                 [("", INSERT_CORRECT)]) is None)
    pre2, cur2 = write_pair(scratch("rbD04d_"), DELETE_PRE, DELETE_POST)
    check("a minimal pure-deletion quote covers the change",
          pp._repair_spans_cover(pre2, cur2, "doc.txt",
                                 [(DELETE_WRONG, "")]) is None)
    pre3, cur3 = write_pair(scratch("rbD04r_"), REPLACE_PRE, REPLACE_POST)
    check("a minimal replacement quote covers the change",
          pp._repair_spans_cover(pre3, cur3, "doc.txt",
                                 [(REPLACE_WRONG, REPLACE_CORRECT)]) is None)


def test_location_aware_pure_addition() -> None:
    print("\n== D05: a pure addition already present elsewhere ==")
    root = scratch("rbD05_")
    sb = root / "sb"
    write(sb / "revised" / "doc.md",
          "Section A: The authors declare no competing interests.\n"
          "Section B: Result.\n")
    same = "The authors declare no competing interests."

    def audit(location: str) -> dict:
        row = {"id": "R1", "file": "doc.md", "location": location,
               "wrong": "", "correct": same, "basis": "x", "edit": "x",
               "evidence": "x"}
        return pp.audit_revision_plan_rows(sb, [row])

    elsewhere = audit("Section B, after Result.")
    check("the same text elsewhere does not drop a new location",
          elsewhere["rows"][0]["verdict"] == "confirmed", str(elsewhere))
    at_location = audit("Section A")
    check("the text already at the planned location is a no-op",
          at_location["rows"][0]["verdict"] == "dropped", str(at_location))
    unresolvable = audit("p7")
    check("an unresolvable location keeps the old fail-closed check",
          unresolvable["rows"][0]["verdict"] == "dropped", str(unresolvable))


def test_whitespace_content_is_not_hidden() -> None:
    print("\n== D06: a whitespace content change is still checked ==")
    root = scratch("rbD06_")
    pre, cur = write_pair(root, "alpha wordword", "alpha word word")
    problem = pp._repair_spans_cover(
        pre, cur, "doc.txt", [("alpha", "alpha")])
    check("an unquoted word split is refused", bool(problem), str(problem))

    py_root = scratch("rbD06py_")
    py_pre, py_cur = write_pair(
        py_root, "n=10\nsecret=1\n", "n=20\nsecret=999\n", rel="doc.py")
    py_problem = pp._repair_spans_cover(
        py_pre, py_cur, "doc.py", [("n=10", "n=20")])
    check("an unplanned .py change is still refused",
          bool(py_problem), str(py_problem))


def test_write_repair_end_to_end() -> None:
    print("\n== D07: the full write-repair check accepts the insertion ==")
    root = scratch("rbD07_")
    pre, cur = write_pair(root, INSERT_PRE, INSERT_POST)
    rows = [{"id": "R1", "file": "doc.txt", "location": "after beta.",
             "wrong": "", "correct": INSERT_CORRECT, "basis": "x", "edit": "x",
             "evidence": "x"}]
    ledger = root / "LEDGER.json"
    write(ledger, json.dumps({"rows": [{
        "id": "R1", "verdict": "confirmed",
        "reason": "reopened doc.txt and verified the inserted sentence",
        "before": "", "after": INSERT_CORRECT}]}))
    try:
        pp._write_repair_check(pre, cur, rows, ledger)
        ok, detail = True, ""
    except Exception as exc:                                    # noqa: BLE001
        ok, detail = False, str(exc)
    check("the full write-repair check passes", ok, detail)


def main() -> int:
    test_pure_insertion_boundary()
    test_pure_deletion_boundary()
    test_left_extension_replacement()
    test_minimal_ledger_quotes()
    test_location_aware_pure_addition()
    test_whitespace_content_is_not_hidden()
    test_write_repair_end_to_end()
    for d in TMPDIRS:
        shutil.rmtree(d, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} CHECK(S) FAILED: {', '.join(FAILS)}")
        return 1
    print("\nALL 2026-12-14 REPAIR-BOUNDARY CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
