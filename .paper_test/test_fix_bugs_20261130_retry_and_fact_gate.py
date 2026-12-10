#!/usr/bin/env python3
"""Regression checks for the 2026-11-29 run-decide incident (fixes 2026-11-30).

Run:  conda run -n paper-refine-test python \
          .paper_test/test_fix_bugs_20261130_retry_and_fact_gate.py

Pinned here:
  B01  every `outcome=` literal in the shipped pipeline is a member of the
       shared OUTCOMES vocabulary (`retrying` is NOT; the shared schema has
       `retried`). The old literal aborted a run inside the RETRY branch.
  B02  every recovery-code literal the parts emit is catalogued in p26, so a
       typo cannot silently become CRITICAL (the unknown-code fallback).
  B03  a display/citation label with the printed abbreviation period (`Fig. 3`,
       `Eq. 5`, `refs. 7,8`) is not a numeric fact.
  B04  an identifier the BASE package already states elsewhere is not an
       "added" identifier when a revision cites it in one more sentence; a
       genuinely new identifier is still reported.
  B05  the identifier exemption is identifiers-only: a bare NUMBER that the
       base states in another sentence is still an insertion in a new sentence.
"""
from __future__ import annotations

import ast
import importlib.util
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(WS))
sys.path.insert(0, str(WS / "agent-common"))

spec = importlib.util.spec_from_file_location("paper_fix_bugs_20261130",
                                              str(WS / "paper_refine_pipeline.py"))
pp = importlib.util.module_from_spec(spec)
sys.modules["paper_fix_bugs_20261130"] = pp
spec.loader.exec_module(pp)

from agent_common.recovery import OUTCOMES  # noqa: E402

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


def _outcome_literals(node):
    """The string literals of an outcome= value (both IfExp arms included)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.IfExp):
        return _outcome_literals(node.body) + _outcome_literals(node.orelse)
    return []


def shipped_python_files():
    files = [WS / "paper_refine_pipeline.py"]
    files += sorted((WS / "paper_pipeline_parts").glob("p*.py"))
    files += sorted(WS.glob("paper_*agent.py"))
    return [f for f in files if f.is_file()]


# ---------------------------------------------------------------- B01 / B02
def test_recovery_literals() -> None:
    print("\n== B01/B02: outcome and recovery-code literals validate ==")
    allowed = set(OUTCOMES)
    catalogue = set(pp.RECOVERY_CATEGORIES)
    bad_outcomes, bad_codes = [], []
    files = shipped_python_files()
    check("the shipped pipeline sources were found", len(files) >= 30, str(len(files)))
    for f in files:
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            for kw in node.keywords:
                if kw.arg == "outcome":
                    for value in _outcome_literals(kw.value):
                        if value not in allowed:
                            bad_outcomes.append((f.name, node.lineno, value))
            name = getattr(node.func, "id", None)
            if name in ("record_recovery", "recover_stage_incident",
                        "recovery_diagnostic") and node.args:
                first = node.args[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    if first.value not in catalogue:
                        bad_codes.append((f.name, node.lineno, first.value))
    check("every outcome= literal is in OUTCOMES", not bad_outcomes, str(bad_outcomes))
    check("every emitted recovery code is catalogued", not bad_codes, str(bad_codes))
    check("the canonical retry outcome is 'retried'",
          "retried" in allowed and "retrying" not in allowed)


# --------------------------------------------------------------------- B03
def test_abbreviated_labels_are_not_facts() -> None:
    print("\n== B03: 'Fig.' / 'Eq.' / 'refs.' are labels, not values ==")
    text = "ground truth (Mallory et al., 2020a,b; refs. 7,8)."
    nums, _idents = pp._fact_pair_values(text)
    keys = {key for key, _printed in nums}
    check("refs. 7,8 contributes no numeric facts", not nums, str(nums))
    for label in ("as shown in Fig. 3", "Supplementary Fig. 3", "Table. 2",
                  "Eq. 5", "Fig. 12"):
        match = re.search(r"\d+", label)
        check(f"{label!r} is a display marker",
              pp._fact_number_is_display_marker(label, match))
    check("a bare measurement is still a fact",
          not pp._fact_number_is_display_marker("we used 3 mice", re.search(r"\d", "we used 3 mice")))
    check("a label with a hyphenated suffix is still a label",
          pp._fact_pair_values("Fig. 3-mer") == ([], []),
          str(pp._fact_pair_values("Fig. 3-mer")))
    note = "(Supplementary Note 1)"
    check("Supplementary Note 1 is a display marker",
          pp._fact_number_is_display_marker(note, re.search(r"\d", note)))
    verb = "we note 3 limits"
    check("the verb 'note' does not exempt a real count",
          not pp._fact_number_is_display_marker(verb, re.search(r"\d", verb)))


# ---------------------------------------------------------------- B04 / B05
BASE_DOC = """# Software

Versions are recorded in the environment files at https://github.com/example/bench and https://github.com/example/bench-rna.

# Statistical tests

The complete outputs are regenerated by the deposited scripts.
"""

CAND_DOC = """# Software

Versions are recorded in the environment files at https://github.com/example/bench and https://github.com/example/bench-rna.

# Statistical tests

The complete outputs are regenerated by the deposited scripts at https://github.com/example/bench-rna.
"""


def test_identifier_stated_elsewhere_in_base() -> None:
    print("\n== B04: an identifier the base states elsewhere is not new ==")
    root = scratch("fbB04_")
    base, cand = root / "base", root / "revised"
    base.mkdir()
    cand.mkdir()
    write(base / "main.md", BASE_DOC)
    write(cand / "main.md", CAND_DOC)
    problems = pp.fact_preservation_problems(base, cand, "revise")
    check("re-citing the base's own deposited-repository URL is not an insertion",
          problems == [], str(problems))

    # A genuinely NEW identifier in the same sentence is still reported.
    cand2 = root / "revised2"
    cand2.mkdir()
    write(cand2 / "main.md", CAND_DOC.replace(
        "deposited scripts at https://github.com/example/bench-rna.",
        "deposited scripts at https://github.com/example/other-repo."))
    problems2 = pp.fact_preservation_problems(base, cand2, "revise")
    check("a new repository URL is still reported",
          len(problems2) == 1 and "other-repo" in problems2[0], str(problems2))


def test_number_stated_elsewhere_in_base_is_still_reported() -> None:
    print("\n== B05: the identifier exemption does not cover bare numbers ==")
    root = scratch("fbB05_")
    base, cand = root / "base", root / "revised"
    base.mkdir()
    cand.mkdir()
    write(base / "main.md",
          "# Cohort\n\nWe recruited 7 donors for the pilot.\n\n"
          "We compared 12 samples across the cohort.\n")
    write(cand / "main.md",
          "# Cohort\n\nWe recruited 7 donors for the pilot.\n\n"
          "We compared 12 samples across the cohort and 7 batches.\n")
    problems = pp.fact_preservation_problems(base, cand, "revise")
    check("a bare 7 stated elsewhere does not exempt a new '7 batches'",
          len(problems) == 1 and "added 7" in problems[0], str(problems))


# End-to-end regression for the two exact edits the 2026-11-29 revise made.
COVER_BASE = ("In silico data lack the characteristics of wet-lab experiments, "
              "whereas wet-lab data lack copy-number ground truth "
              "(Mallory et al., 2020a,b).")
COVER_CAND = COVER_BASE.replace("2020a,b)", "2020a,b; refs. 7,8)")


def test_incident_replay() -> None:
    print("\n== end-to-end: the two edits that failed the 2026-11-29 revise ==")
    root = scratch("fbIncident_")
    base, cand = root / "base", root / "revised"
    base.mkdir()
    cand.mkdir()
    write(base / "cover.md", "# Cover letter\n\n" + COVER_BASE + "\n\n" + BASE_DOC)
    write(cand / "cover.md", "# Cover letter\n\n" + COVER_CAND + "\n\n" + CAND_DOC)
    problems = pp.fact_preservation_problems(base, cand, "revise")
    check("citation mapping + existing-URL pointer pass the gate",
          problems == [], str(problems))


MOVE_BASE = ("# A\n\nThe code is at https://github.com/example/bench and the "
             "data are public.\n\n# B\n\nWe analysed the samples.\n")
MOVE_CAND = ("# A\n\nThe code is described in the Methods and the data are public."
             "\n\n# B\n\nWe analysed the samples; the code is at "
             "https://github.com/example/bench.\n")
DROP_CAND = ("# A\n\nThe code is described in the Methods and the data are public."
             "\n\n# B\n\nWe analysed the samples.\n")


def test_identifier_move_is_not_a_loss() -> None:
    print("\n== B06: moving an identifier is not losing it ==")
    root = scratch("fbB06_")
    base, move, drop = root / "base", root / "move", root / "drop"
    for d in (base, move, drop):
        d.mkdir()
    write(base / "main.md", MOVE_BASE)
    write(move / "main.md", MOVE_CAND)
    write(drop / "main.md", DROP_CAND)
    moved = pp.fact_preservation_problems(base, move, "revise")
    check("re-stating the URL in another sentence is not a loss", moved == [], str(moved))
    dropped = pp.fact_preservation_problems(base, drop, "revise")
    check("deleting the URL from the package is still a loss",
          len(dropped) == 1 and "example/bench" in dropped[0], str(dropped))


COMPOUND_BASE = ("# Methods\n\nD13 scores the six 9-mer frames of the 14-residue "
                 "N-terminal segment.\n\n# Table\n\nThe row names the 44-mer parent "
                 "peptide.\n")
COMPOUND_CAND = ("# Methods\n\nD13 scores the six 9-mer frames of the 14-residue "
                 "N-terminal segment.\n\n# Table\n\nThe row names the 44-mer parent "
                 "peptide, tiled across six 9-mer frames.\n")


def test_hyphenated_compound_number() -> None:
    print("\n== B07: a hyphenated compound number is compared as a token ==")
    root = scratch("fbB07_")
    base, cand, new = root / "base", root / "cand", root / "new"
    for d in (base, cand, new):
        d.mkdir()
    write(base / "main.md", COMPOUND_BASE)
    write(cand / "main.md", COMPOUND_CAND)
    check("re-stating a base 9-mer in one more sentence is not an insertion",
          pp.fact_preservation_problems(base, cand, "revise") == [])
    write(new / "main.md", COMPOUND_CAND.replace("six 9-mer frames",
                                                 "six 8-mer frames"))
    problems = pp.fact_preservation_problems(base, new, "revise")
    check("a genuinely new 8-mer is still reported",
          len(problems) == 1 and "8-mer" in problems[0], str(problems))
    # The same number written as a hyphenated UNIT must not become a different
    # token: "5 mg" == "5-mg" and "3-fold" == "3 fold" are style variants.
    ub, uc = root / "units_base", root / "units_cand"
    ub.mkdir()
    uc.mkdir()
    write(ub / "units.md", "We gave a 5 mg dose and saw a 3-fold rise.\n")
    write(uc / "units.md", "We gave a 5-mg dose and saw a 3 fold rise.\n")
    check("hyphenating a unit or a fold does not change the fact",
          pp.fact_preservation_problems(ub, uc, "revise") == [])


def test_label_only_deletion_is_not_a_loss() -> None:
    print("\n== B08: deleting a label-only sentence loses no fact ==")
    root = scratch("fbB08_")
    base, cand = root / "base", root / "revised"
    base.mkdir()
    cand.mkdir()
    write(base / "main.md",
          "As shown in Fig. 12, the effect is large.\n\n"
          "See Supplementary Note 1 for the protocol.\n\n"
          "We measured 120 cells.\n")
    write(cand / "main.md", "We measured 120 cells.\n")
    problems = pp.fact_preservation_problems(base, cand, "revise")
    check("a deleted figure/note reference is not a lost value",
          problems == [], str(problems))

    base2, cand2 = root / "b2", root / "c2"
    base2.mkdir()
    cand2.mkdir()
    write(base2 / "main.md", "We measured 120 cells and used 3 batches.\n")
    write(cand2 / "main.md", "We used the assay.\n")
    lost = pp.fact_preservation_problems(base2, cand2, "revise")
    check("deleting real values is still a loss",
          len(lost) == 1 and "120" in lost[0], str(lost))


def main() -> int:
    test_recovery_literals()
    test_abbreviated_labels_are_not_facts()
    test_identifier_stated_elsewhere_in_base()
    test_number_stated_elsewhere_in_base_is_still_reported()
    test_incident_replay()
    test_identifier_move_is_not_a_loss()
    test_hyphenated_compound_number()
    test_label_only_deletion_is_not_a_loss()
    for d in TMPDIRS:
        shutil.rmtree(d, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} CHECK(S) FAILED: {', '.join(FAILS)}")
        return 1
    print("\nALL 2026-11-30 RETRY/GATE CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
