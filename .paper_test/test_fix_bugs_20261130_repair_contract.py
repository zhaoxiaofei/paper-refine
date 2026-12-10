#!/usr/bin/env python3
"""Regression checks for the 2026-11-30 bounded-repair failures.

Run:  conda run -n paper-refine-test python \
          .paper_test/test_fix_bugs_20261130_repair_contract.py

Pinned here:
  C01  a formatting-only plan row (italic/bold, `wrong == correct`) does not
       poison the whole file's text-pair check; a pure deletion keeps the
       repeated-occurrence location guard, and a formatting-only row must at
       least change the bytes.
  C02  a plan correction realized as a format-clean paraphrase (the literal
       form would introduce FMT-T8b) is still bound by its changed WORDS; a
       different insertion does not satisfy it.
  C03  the ledger quotes bind the MINIMAL changed span: the shortest verbatim
       quote is enough, but a quote that omits the change fails.
  C04  a plan that would INTRODUCE nested parentheses is rejected at audit
       time, before the package is edited; editing inside existing nesting, or
       adding a top-level pair, is not.
  C05  a repair chain step gets its own M30 identity pin from its ancestor;
       an existing pin is never overwritten and a missing source stays missing.
  C06  a hyphenated `no-...` compound is not a negation; a genuine denial is.
  C07  the repair prompt makes token application filename-only.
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
    # mkdtemp honours TMPDIR (run_one.sh gives every suite its own writable
    # sandbox); hardcoding .paper_test/tmp made the suite die on a read-only
    # checkout.
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


CALR = ("The CALR long-peptide datasets (D11 and D13) derive from the CALR "
        "parent sequence")
W1 = ("10 for the fraction of the scWGS genome that is diploid in "
      "scRNA-normal cells")
C1 = W1 + " (not one of the six plotted panels)"
W3 = ("One mismatch from RRMMRTKMRMRRMRRTRRKMRRKMSPARPRTSCREACLQGWTEA at "
      "position 6, tiled across six 9-mer frames")
C3 = ("One mismatch from RRMMRTKMRMRRMRRTRRKMRRKMSPARPRTSCREACLQGWTEA at "
      "position 6, tiled across the six 9-mer frames of its 14-residue "
      "N-terminal segment RRMMRTKMRMRRMR")


def test_formatting_only_row() -> None:
    print("\n== C01: a formatting-only row does not poison the text pair ==")
    root = scratch("rcC01_")
    pre, cur = root / "pre", root / "cur"
    pre.mkdir()
    cur.mkdir()
    write(pre / "doc.md", CALR + ". The value is 10.\n")
    write(cur / "doc.md", CALR + ". The value is 20.\n")
    problem = pp._repair_plan_pairs_cover(
        pre, cur, "doc.md", [(CALR, CALR, ""), ("10", "20", "")])
    check("italic-only row + a real text row passes", problem is None, str(problem))

    write(pre / "other.md", "The value is 30.\n")
    write(cur / "other.md", "The value is 40.\n")
    problem2 = pp._repair_plan_pairs_cover(pre, cur, "other.md", [("10", "20", "")])
    check("a text row the diff does not realize still fails", problem2 is True,
          str(problem2))

    # A pure DELETION keeps the repeated-occurrence location guard; only an
    # empty `wrong` (pure insertion) or a formatting-only pair is skipped.
    write(pre / "del.md", "First alpha here. Second alpha there.\n")
    write(cur / "del.md", "First alpha here. Second there.\n")
    deleted = pp._repair_plan_pairs_cover(
        pre, cur, "del.md", [("alpha", "", "First")])
    check("a deletion plan at the wrong repeated occurrence still fails",
          deleted is True, str(deleted))

    # A formatting-only row must change the bytes; otherwise "confirmed"
    # without applying the italics would pass the text audit.
    fpre, fcur = root / "fpre", root / "fcur"
    fpre.mkdir()
    fcur.mkdir()
    write(fpre / "fmt.md", CALR + ".\n")
    write(fcur / "fmt.md", CALR + ".\n")
    write(fcur / "REPAIR_LEDGER.json", json.dumps({"rows": [{
        "id": "RP-009", "verdict": "confirmed", "before": CALR, "after": CALR,
        "files": ["revised/fmt.md"]}]}))
    row = {"id": "RP-009", "file": "fmt.md", "wrong": CALR, "correct": CALR}
    bad = pp._revised_repair_violations(fpre, fcur, [row], {"RP-009"},
                                        with_reasons=True)
    check("a formatting-only row with byte-identical files is a no-op",
          "formatting-only row is a no-op" in str(bad), str(bad))


def test_paraphrased_plan_correction() -> None:
    print("\n== C02: a format-clean paraphrase still binds the plan's words ==")
    root = scratch("rcC02_")
    pre, cur, bad = root / "pre", root / "cur", root / "bad"
    for d in (pre, cur, bad):
        d.mkdir()
    before = ("Across-dataset comparisons use only the complete-block units in "
              "which every configuration returned a value (13 for tumor/normal "
              "classification ROC-AUC, " + W1 + ", and 20 for the other metrics).\n")
    after = before.replace(W1, W1 + ", a metric that is not one of the six plotted panels")
    write(pre / "p.md", before)
    write(cur / "p.md", after)
    problem = pp._repair_plan_pairs_cover(pre, cur, "p.md", [(W1, C1, "")])
    check("the comma appositive realizes the plan", problem is None, str(problem))

    bad_after = before.replace(W1, W1 + ", a metric that is unrelated")
    write(bad / "p.md", bad_after)
    problem2 = pp._repair_plan_pairs_cover(pre, bad, "p.md", [(W1, C1, "")])
    check("a different insertion does not realize the plan", problem2 is True,
          str(problem2))


def test_minimal_span_binding() -> None:
    print("\n== C03: the ledger binds the minimal changed span ==")
    before_q = "tiled across six 9-mer frames"
    after_q = ("tiled across the six 9-mer frames of its 14-residue N-terminal "
               "segment RRMMRTKMRMRRMR")
    check("the shortest verbatim quote covers the change",
          pp._repair_plan_quote_problem(before_q, after_q, W3, C3) is None)
    check("a quote that omits the changed value fails",
          pp._repair_plan_quote_problem("tiled across six 8-mer frames",
                                        after_q, W3, C3) == "before")
    check("an after quote without the inserted words fails",
          pp._repair_plan_quote_problem(
              W1, W1 + ", and 20 for the other metrics", W1, C1) == "after")
    check("the core is whole words, not a shared suffix",
          pp._repair_plan_core("alpha", "gamma") == ("alpha", "gamma"),
          str(pp._repair_plan_core("alpha", "gamma")))
    check("a unit replacement keeps whole words",
          pp._repair_plan_core("55 mg", "55 ml") == ("mg", "ml"),
          str(pp._repair_plan_core("55 mg", "55 ml")))
    check("a case-only core is bound literally",
          pp._repair_plan_quote_problem("Alpha beta", "alpha beta",
                                        "Alpha", "alpha") is None)


def test_nested_parentheses_plan() -> None:
    print("\n== C04: an audit plan that would nest parentheses is rejected ==")
    root = scratch("rcC04_")
    sb = root / "sb"
    (sb / "revised").mkdir(parents=True)
    write(sb / "revised" / "main.md",
          "Across-dataset comparisons use only the complete-block units in which "
          "every configuration returned a value (13 for tumor/normal "
          "classification ROC-AUC, " + W1 + ", and 20 for the other metrics).\n")
    row = {"id": "RP-001", "file": "main.md", "wrong": W1, "correct": C1}
    problems = pp.repair_plan_nesting_problems(sb, [row])
    check("the nested correction is reported", len(problems) == 1
          and "FMT-T8b" in problems[0], str(problems))
    clean = dict(row, correct=W1 + ", a metric that is not one of the six plotted panels")
    check("the comma appositive passes", pp.repair_plan_nesting_problems(sb, [clean]) == [])

    # A package that already nests parentheses may edit inside them without
    # deepening the nesting; only a DEEPER correction is FMT-T8b.
    write(sb / "revised" / "nested.md", "A (x (y) z) b.\n")
    same = {"id": "RP-002", "file": "nested.md", "wrong": "(y)", "correct": "(w)"}
    check("editing inside an existing nested pair is not a new family",
          pp.repair_plan_nesting_problems(sb, [same]) == [],
          str(pp.repair_plan_nesting_problems(sb, [same])))
    write(sb / "revised" / "flat.md", "A (y) b.\n")
    deeper = {"id": "RP-003", "file": "flat.md", "wrong": "(y)", "correct": "((w))"}
    check("introducing nesting into a flat file is reported",
          len(pp.repair_plan_nesting_problems(sb, [deeper])) == 1)
    top = {"id": "RP-004", "file": "flat.md", "wrong": "(y)", "correct": "(w)"}
    check("replacing a top-level pair is not nesting",
          pp.repair_plan_nesting_problems(sb, [top]) == [])


def test_m30_pin_clone() -> None:
    print("\n== C05: a chain step gets its own M30 pin ==")
    root = scratch("rcC05_")
    src, dst = root / "r1_a2_revise", root / "r1_a2r_repair"
    src.mkdir()
    dst.mkdir()
    write(root / "r1_a2_revise.m30_seed.json", '{"hierarchy":{"rows":[1,2]}}')
    cloned = pp.clone_m30_seed_pin(src, dst)
    target = root / "r1_a2r_repair.m30_seed.json"
    check("the ancestor pin is cloned under the step's own name",
          cloned == target and target.read_text(encoding="utf-8") == '{"hierarchy":{"rows":[1,2]}}',
          str(cloned))
    write(target, '{"hierarchy":{"rows":[9]}}')
    pp.clone_m30_seed_pin(src, dst)
    check("an existing pin is never overwritten",
          target.read_text(encoding="utf-8") == '{"hierarchy":{"rows":[9]}}')
    missing = root / "no_src"
    missing.mkdir()
    check("a missing source and no destination stays missing",
          pp.clone_m30_seed_pin(missing, missing / "dst") is None)


def test_hyphenated_no_is_not_a_negation() -> None:
    print("\n== C06: a hyphenated no-compound is not a negation ==")
    text = ("OK — reworded in revised cover letter P10; the NeoHeteroclitic "
            "description, the ranking-dependence caveat and the "
            "no-prospective-validation limitation all survive, with "
            "'open-source' corrected to 'publicly available'.")
    check("the no-prospective-validation disposition passes",
          pp._deletion_disposition_ok(text) is True)
    check("it does not read as a denial",
          pp._reason_denies_movement(text) is False)
    check("'not moved to Methods' is still a denial",
          pp._reason_denies_movement("not moved to Methods") is True)
    check("'no values were listed in Methods' is still a denial",
          pp._reason_denies_movement("no values were listed in Methods") is True)


def test_token_prompt_is_filename_only() -> None:
    print("\n== C07: the repair prompt makes token application filename-only ==")
    src = (WS / "paper_pipeline_parts" / "p03_prompts.py").read_text(encoding="utf-8")
    check("the prompt says the token is FILENAME-ONLY",
          "Applying the token is FILENAME-ONLY" in src)
    check("the prompt says an in-file reference rewrite is content",
          "are CONTENT, and a content change outside a confirmed row fails" in src)
    check("the repair prompt allows a format-clean paraphrase",
          "apply a format-clean paraphrase" in src)
    check("the audit prompt asks for a format-clean correction",
          "FORMAT-CLEAN in its sentence" in src)
    prompt = pp.REVISION_REPAIR_DIRECTIVES
    check("the runtime prompt carries the literal TeX reference, not an escape",
          r"\addbibresource{}" in prompt and "\x07" not in prompt,
          repr(prompt[prompt.find("Applying the token is FILENAME-ONLY"):][:180]))


def test_wiring() -> None:
    print("\n== C08: the new checks are wired into the audit/repair paths ==")
    p08 = (WS / "paper_pipeline_parts" / "p08_selection_driver.py").read_text(encoding="utf-8")
    p05 = (WS / "paper_pipeline_parts" / "p05_state_corpus.py").read_text(encoding="utf-8")
    check("the audit validates plan nesting",
          "repair_plan_nesting_problems(sb, rows or [])" in p08)
    check("the repair materializer clones the M30 pin",
          "clone_m30_seed_pin(_parent_sb, sb)" in p05)
    check("the verify materializer clones the M30 pin too",
          "clone_m30_seed_pin(_repair_sb, sb)" in p05)


def main() -> int:
    test_formatting_only_row()
    test_paraphrased_plan_correction()
    test_minimal_span_binding()
    test_nested_parentheses_plan()
    test_m30_pin_clone()
    test_hyphenated_no_is_not_a_negation()
    test_token_prompt_is_filename_only()
    test_wiring()
    for d in TMPDIRS:
        shutil.rmtree(d, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} CHECK(S) FAILED: {', '.join(FAILS)}")
        return 1
    print("\nALL 2026-11-30 REPAIR-CONTRACT CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
