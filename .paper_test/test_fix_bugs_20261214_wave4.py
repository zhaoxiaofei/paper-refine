#!/usr/bin/env python3
"""2026-12-14 revision wave 4: one hand-off marker spelling.

Run:  python3 .paper_test/test_fix_bugs_20261214_wave4.py

The pipeline wrote and recognized `[AUTHOR TO COMPLETE: ...]` (spaces). A
package authoring the same idea as `AUTHOR_TO_COMPLETE` was invisible to every
placeholder scan -- the 2026-12-13 sci-reports package carried 23 of them and
`setup` reported 0.

The CANONICAL spelling is now `AUTHOR_TO_COMPLETE`. The legacy space form is
rewritten to the canonical one on read, so a package authored under the old
convention is migrated rather than silently losing every marker.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
spec = importlib.util.spec_from_file_location("paper_rev1214w4", str(WS / "paper_refine_pipeline.py"))
nb = importlib.util.module_from_spec(spec)
sys.modules["paper_rev1214w4"] = nb
spec.loader.exec_module(nb)

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print(f"[ok ] {name}")
    else:
        FAILS.append(name)
        print(f"[FAIL] {name}  {detail}")


def test_canonical_constant():
    print("\n== the canonical token ==")
    check("the token is AUTHOR_TO_COMPLETE",
          nb.AUTHOR_TO_COMPLETE_TOKEN == "AUTHOR_TO_COMPLETE")
    check("the canonical spelling is what the marker regex takes",
          nb._HANDOFF_MARKER_RE.search("[AUTHOR_TO_COMPLETE: x]") is not None)
    check("the legacy spelling alone is NOT recognized",
          nb._HANDOFF_MARKER_RE.search("[AUTHOR TO COMPLETE: x]") is None)


def test_normalization_is_lossless():
    print("\n== every legacy spelling normalizes to the canonical one ==")
    n = nb.normalize_handoff_markers
    check("bracket + payload",
          n("[AUTHOR TO COMPLETE: supply the ethics statement]")
          == "[AUTHOR_TO_COMPLETE: supply the ethics statement]", n("[AUTHOR TO COMPLETE: x]"))
    check("bare bracket",
          n("[AUTHOR TO COMPLETE]") == "[AUTHOR_TO_COMPLETE]", n("[AUTHOR TO COMPLETE]"))
    check("lower case",
          n("[author to complete: x]") == "[AUTHOR_TO_COMPLETE: x]",
          n("[author to complete: x]"))
    check("multi-line payload is collapsed to one line",
          n("[AUTHOR TO COMPLETE: one\n   two]") == "[AUTHOR_TO_COMPLETE: one two]",
          n("[AUTHOR TO COMPLETE: one\n   two]"))
    check("the canonical form is left alone",
          n("[AUTHOR_TO_COMPLETE: keep]") == "[AUTHOR_TO_COMPLETE: keep]")
    check("text with no marker is unchanged", n("plain text") == "plain text")
    check("empty input", n("") == "" and n(None) == "")


def test_readers_normalize_before_matching():
    print("\n== the readers migrate a legacy marker instead of losing it ==")
    items = nb._handoff_items_from_manual_steps("- [AUTHOR TO COMPLETE: supply X]\n")
    check("a legacy marker yields its item", items == ["supply X"], items)
    clean = nb._clean_handoff_row("[AUTHOR TO COMPLETE: supply X]")
    check("the row body is the payload", clean == "supply X", clean)
    check("the canonical marker is recognized as a marker",
          nb._is_handoff_marker("[AUTHOR_TO_COMPLETE: x]") is True)
    check("the legacy marker is migrated and recognized",
          nb._is_handoff_marker("[AUTHOR TO COMPLETE: x]") is True)
    check("ordinary content is not a marker",
          nb._is_handoff_marker("A normal sentence.") is False)


def test_the_publish_time_token_is_canonical():
    print("\n== the marker the publish step strips is the canonical one ==")
    check("PLACEHOLDER_TOKEN is the canonical marker",
          nb.PLACEHOLDER_TOKEN == "[AUTHOR_TO_COMPLETE", nb.PLACEHOLDER_TOKEN)
    check("the legacy spelling is migrated before it is stripped",
          nb.normalize_handoff_marker_bytes(b"[AUTHOR TO COMPLETE: x]")
          == b"[AUTHOR_TO_COMPLETE: x]")


def main():
    test_canonical_constant()
    test_normalization_is_lossless()
    test_the_publish_time_token_is_canonical()
    test_readers_normalize_before_matching()
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} check(s): {FAILS}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
