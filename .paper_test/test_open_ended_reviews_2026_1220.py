#!/usr/bin/env python3
"""The guided review and the cold-start review are OPEN-ENDED (2026-12-20).

Run:  python3 .paper_test/test_open_ended_reviews_2026_1220.py

The guided review's checklist is a floor, not a ceiling: it must surface every
problem (prose quality and every rewrite-fixable issue included), and its
discovery round is an open-ended second sweep that reads the review's own
artifacts. The cold-start review is given no checklist, class list, seed
inventory or scope restriction, and the review-finding audit judges each finding
against the producing role's mandate rather than a recorded-rule fence.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("paper_open_ended",
                                              str(WS / "paper_refine_pipeline.py"))
nb = importlib.util.module_from_spec(spec)
sys.modules["paper_open_ended"] = nb
spec.loader.exec_module(nb)

FAILS: list[str] = []


def check(name: str, cond, detail="") -> None:
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def main() -> int:
    review = nb.review_prompt(Path("/tmp/sb"), "r1_guided_review", 1)
    audit = nb.audit_prompt(Path("/tmp/sb"), "r1_audit", 1)
    cold = nb.cold_start_review_prompt(Path("/tmp/sb"), "r1_cold_start_review", 1)
    revise = nb.revise_prompt(Path("/tmp/sb"), "r1_a2_revise", 1)
    revision_audit = nb.revision_audit_prompt(Path("/tmp/sb"), "r1_revision_review", 1)
    integrate_x = nb.discovery_parity_integrate_block(["X-001"])
    champion_mandate = nb._write_mandate("champion")
    rewrite_mandate = nb._write_mandate("rewrite")

    check("guided review carries the open-ended mandate",
          "OPEN-ENDED MANDATE" in review
          and "every issue a rewrite of the text could fix" in review
          and "do not treat the lists below as a fence" in review)
    check("guided review's discovery/second sweep is open-ended",
          "OPEN-ENDED second sweep" in review
          and "any problem the first pass missed" in review
          and "free-form class label" in review
          and "reads your artifacts" in review)
    check("guided review keeps the recorded checks",
          "M1-M36/J1-J5" in review and "The discovery round D0-D5" in review)
    check("audit aligns with the producer mandate",
          "THE PRODUCER'S MANDATE IS THE AUDIT'S BAR" in audit
          and "NOT dropped because it names no recorded rule" in audit
          and "free-form class label" in audit
          and "open-ended" in audit)
    check("audit still disposes every frozen finding and adds none",
          "THIS AUDIT ADDS NO FINDINGS" in audit
          and "DISPOSE EVERY FROZEN FINDING" in audit)
    check("cold-start review is open-ended and scope-free",
          "OPEN-ENDED" in cold
          and "NO checklist" in cold
          and "NO scope restriction" in cold
          and "There are still remaining issues in this manuscript submission" in cold)
    check("cold-start review receives no seeded candidate inventories",
          "CLAIM_SURFACES.md" not in cold and "PRODUCERS.md" not in cold
          and "OBLIGATIONS.md" not in cold)
    check("cold-start review still states the schema and verifier contract",
          "findings_cold_start_review.json" in cold and "X-901" in cold
          and "re-runs" in cold and "coverage.md" in cold)
    check("the revise arm treats open-ended X findings as first-class",
          "OPEN-ENDED findings" in revise
          and "free-form `check` label is valid" in revise
          and "never skipped because it matches no" in revise
          and "or the free-form class label of an open-ended X-* finding" in revise)
    check("the integration arm treats free-form X findings as first-class",
          "OPEN-ENDED findings" in integrate_x
          and "free-form class label is a" in integrate_x
          and "first-class finding" in integrate_x)
    check("the revision audit treats open-ended frozen findings as first-class",
          "OPEN-ENDED findings" in revision_audit
          and "free-form label is never a reason to skip" in revision_audit)
    check("the champion audit accepts open-ended X findings with free-form labels",
          "open-ended X-* findings with free-form class labels" in champion_mandate)
    check("the rewrite audit stays aligned with the rewrite producer (no findings consumed)",
          "consumes no finding list" in rewrite_mandate
          and "own rewrite mandate" in rewrite_mandate)

    print()
    if FAILS:
        print(f"{len(FAILS)} CHECK(S) FAILED:")
        for name in FAILS:
            print("  -", name)
        return 1
    print("ALL OPEN-ENDED REVIEW CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
