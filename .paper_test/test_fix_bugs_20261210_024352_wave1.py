#!/usr/bin/env python3
"""Regression checks for the 2026-12-10 fix-bugs wave 1 candidates.

Covers the ten TRUE_POSITIVE findings kept by the verify-findings stage:
  F01  a pristine M30 seed must not fail on its own pre-filled `unable` rows
  F02  a `work/` scratch symlink is not an unscannable submitted file
  F03  a pure deletion has ONE source of truth for the deleted span (`wrong`)
  F04  a row-relative "same revised paragraph" is a valid location
  F05  a `but`-contrast survival claim overrides the loss clause
  F06  "same document" closes only the seed's own empty-table row
  F07  the M30 mandate disposals table C too
  F08  the revision-audit/repair pre-flights run their postchecks' detectors
  F10  reporting verbs are not survival evidence for a lost value
  F11  the M30 disposition shape is checked in every seeded block

Run:  python3 .paper_test/test_fix_bugs_20261210_024352_wave1.py
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
_spec = importlib.util.spec_from_file_location("pp_wave1220", ROOT / "paper_refine_pipeline.py")
pp = importlib.util.module_from_spec(_spec)
sys.modules["pp_wave1220"] = pp
_spec.loader.exec_module(pp)

FAILS = []
TMPDIRS = []
BOM = "\u2014"


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix):
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def _table(header, rows):
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(out)


# ---------------------------------------------------------------------------
# F01/F07/F11 -- the M30 seed
# ---------------------------------------------------------------------------
def test_f01_seed_prefill_is_not_boilerplate():
    print("\n== F01: the seed's own pre-filled `unable` rows are not agent boilerplate ==")
    prefill = pp.m30_seed_disposition({})
    check("the seed still pre-fills a no-producer row", bool(prefill), repr(prefill)[:80])
    header = ["#", "document", "kind", "number", "unit", "sentence",
              "candidate producer", "producer summary", "seed check", "disposition"]
    rows = [[i, "main.docx", "count", "7", "rows", "the cohort has 7 rows",
             "", "", "table row count", prefill] for i in range(1, 41)]
    sb = scratch("f01_m30_") / "r1_a2_revise"
    (sb / "work").mkdir(parents=True)
    (sb / "work" / "M30_hierarchy_reconciliation.md").write_text(
        "# M30\n\n## A. written values\n\n" + _table(header, rows) + "\n",
        encoding="utf-8")
    state = pp._m30_ledger_state(sb / "work" / "M30_hierarchy_reconciliation.md")
    check("a pristine 40-row seed has no disposition problem",
          state["block_problems"] == [], str(state["block_problems"])[:200])
    check("pre-filled rows are not counted as actionable",
          state["actionable"] == 0 and state["bad_dispositions"] == [],
          f"actionable={state['actionable']} bad={state['bad_dispositions']}")
    errs, _warns = pp.m30_hierarchy_problems(
        sb, [{"id": "M30-1", "check": "M30", "title": "hierarchy"}])
    check("the whole M30 gate passes a pristine seed", errs == [], str(errs)[:260])

    # The exemption is identity-based: 40 agent-written identical reasons still
    # trip the repeated-sentence rule.
    rows_bad = [[i, "main.docx", "count", "7", "rows", "the cohort has 7 rows",
                 "", "", "table row count", "OK " + BOM + " the row is inside its bar"]
                for i in range(1, 41)]
    p_bad = scratch("f01_m30_bad_") / "M30.md"
    p_bad.write_text("# A\n\n" + _table(header, rows_bad) + "\n", encoding="utf-8")
    bad_state = pp._m30_ledger_state(p_bad)
    check("agent-written repeated reasons are still boilerplate",
          bool(bad_state["block_problems"]), str(bad_state["block_problems"])[:120])


def test_f07_mandate_names_table_c():
    print("\n== F07: the M30 mandate disposes every seeded table ==")
    mandate = pp.DISPOSITION_MANDATE
    check("the mandate names table C", "table C" in mandate)
    check("the mandate says to dispose Tables A, B and C",
          "Dispose Tables A, B and C" in mandate)
    check("the old 'Dispose both tables' wording is gone",
          "Dispose both tables" not in mandate)


def test_f11_shape_checked_in_every_block():
    print("\n== F11: the documented shape is checked on Tables B/C too ==")
    header_b = ["#", "file", "line", "symbol", "value", "context", "disposition"]
    p = scratch("f11_m30_") / "M30.md"
    p.write_text(
        "# B\n\n" + _table(header_b, [[1, "scan.py", 10, "N", "7", "constant",
                                      "arbitrary words here"]]) + "\n",
        encoding="utf-8")
    state = pp._m30_ledger_state(p)
    check("arbitrary prose in a non-actionable seeded block is rejected",
          state["bad_dispositions"] == ["arbitrary words here"],
          str(state["bad_dispositions"]))

    header_c = ["#", "written claim", "method token", "shipped table says", "detail",
                "disposition"]
    p2 = scratch("f11_m30_c_") / "M30.md"
    p2.write_text(
        "# C\n\n" + _table(header_c, [[1, "not run", "X", "table has rows", "detail",
                                      "arbitrary words here"]]) + "\n",
        encoding="utf-8")
    check("Table C is checked by the same shape rule",
          pp._m30_ledger_state(p2)["bad_dispositions"] == ["arbitrary words here"])

    # A documented shape passes, and the untreated seed pre-fill stays exempt.
    prefill = pp.m30_seed_disposition({})
    p3 = scratch("f11_m30_ok_") / "M30.md"
    p3.write_text(
        "# A\n\n" + _table(
            ["#", "document", "kind", "number", "unit", "sentence",
             "candidate producer", "producer summary", "seed check", "disposition"],
            [[1, "main.docx", "count", "7", "rows", "the cohort has 7 rows", "", "", "",
              prefill]]) + "\n\n# B\n\n" + _table(
            header_b, [[1, "scan.py", 10, "N", "7", "constant",
                        "unable " + BOM + " no shipped producer"]]) + "\n",
        encoding="utf-8")
    st3 = pp._m30_ledger_state(p3)
    check("a documented shape and the seed pre-fill pass",
          st3["bad_dispositions"] == [] and st3["block_problems"] == [],
          f"bad={st3['bad_dispositions']} block={st3['block_problems']}")

    # The renderer's empty-table note row is not a seeded instance.
    p4 = scratch("f11_m30_empty_") / "M30.md"
    p4.write_text(
        "# A\n\n" + pp._evidence_artifact_table(
            [], ["document", "kind"],
            "no claim-surface number the shipped tables fail to prove") + "\n",
        encoding="utf-8")
    st4 = pp._m30_ledger_state(p4)
    check("an empty table's note row is not a disposition",
          st4["bad_dispositions"] == [] and st4["block_problems"] == [],
          f"bad={st4['bad_dispositions']} block={st4['block_problems']}")


# ---------------------------------------------------------------------------
# F02 -- scratch symlinks are not submitted files
# ---------------------------------------------------------------------------
def test_f02_work_symlink_is_not_submitted():
    print("\n== F02: a `work/` scratch symlink is not an unscannable submission ==")
    root = scratch("f02_symlink_") / "revised"
    (root / "work" / "compile").mkdir(parents=True)
    (root / "main.md").write_text(
        "This is a submitted paragraph with enough characters to be scanned.\n",
        encoding="utf-8")
    target = root / "work" / "compile" / "target"
    target.mkdir()
    (root / "work" / "compile" / "link").symlink_to(target, target_is_directory=True)

    skipped = []
    rows = pp.deletion_audit_paragraphs(root, skipped=skipped)
    check("the deletion audit does not collect the work/ link",
          skipped == [], str(skipped))
    check("the deletion audit still reads the submitted paragraph",
          any(r[0] == "main.md" for r in rows), str(rows[:2]))

    skipped2 = []
    rows2 = pp._content_unit_paragraphs_meta(root, skipped=skipped2)
    check("the content scan does not collect the work/ link",
          skipped2 == [], str(skipped2))
    check("the content scan still reads the submitted paragraph",
          any(r[0] == "main.md" for r in rows2), str(rows2[:2]))


# ---------------------------------------------------------------------------
# F03 -- one source of truth for a pure deletion
# ---------------------------------------------------------------------------
def test_f03_pure_deletion_prompt_has_one_span():
    print("\n== F03: the pure-deletion plan names the exact deleted span ==")
    sb = scratch("f03_prompt_") / "sb"
    sb.mkdir()
    prompt = pp.revision_audit_prompt(sb, "r1_a2_audit", 1)
    check("the audit prompt asks for the WHOLE deleted span",
          "put the WHOLE deleted span in `wrong`" in prompt)
    check("the audit prompt says `edit` cannot describe a wider deletion",
          "must not describe a wider deletion" in prompt)
    check("the shortest-fragment rule is scoped to REPLACEMENTs",
          "for a REPLACEMENT, `wrong` quotes the shortest" in prompt,
          "the old sentence applied 'shortest fragment' to every row")


# ---------------------------------------------------------------------------
# F04/F05/F06/F10 -- deletion-disposition vocabulary
# ---------------------------------------------------------------------------
def _one_row_gate(paragraph, disposition):
    """Run the FULL deletion gate on one real deleted paragraph row."""
    sb = scratch("del_gate_") / "sb"
    (sb / "revision_review").mkdir(parents=True)
    occ = [{"document": "main.md", "line": 7, "paragraph": paragraph}]
    text = pp.deletion_audit_markdown(occ).replace("|  |", f"| {disposition} |")
    (sb / "revision_review" / "DELETED_PARAGRAPHS.md").write_text(text, encoding="utf-8")
    return pp.deletion_audit_problems(
        sb, expected_rows=1, expected_paragraphs=[paragraph],
        expected_occurrences=occ)


def test_f04_row_relative_location():
    print("\n== F04: 'in the same revised paragraph' is a row-relative location ==")
    text = ("OK " + BOM + " \u201cconfirmed\u201d was narrowed to \u201ccorroborated\u201d; "
            "the nine-caller ranking and every number survive in the same revised "
            "paragraph.")
    check("the reported disposition is accepted",
          pp._deletion_disposition_ok(text, allow_nothing_removed=False))
    check("the full deletion gate accepts it",
          _one_row_gate("The nine-caller ranking used confirmed calls. " * 3, text) == [],
          str(_one_row_gate("The nine-caller ranking used confirmed calls. " * 3, text))[:200])
    check("a bare 'in the document' is still not a checkable location",
          not pp._deletion_disposition_ok(
              "OK " + BOM + " the fact survives in the document",
              allow_nothing_removed=False))
    # The operator's other rejected rows named checkable locators the old
    # vocabulary did not know (the preserved r1_a2_audit_try1_failed sheet).
    for text in (
        "OK " + BOM + " reference 10 survives; only the page-range hyphen became an en dash.",
        "OK " + BOM + " the Fig. 1 legend is unchanged except for the added pointer.",
        "OK " + BOM + " the five-reviewer sentence survives; only the disclosure clause was appended.",
        "OK " + BOM + " the biblatex preamble block survives; only the path changed.",
        "OK " + BOM + " every other claim and the S1-S22 pointer survive.",
        "OK " + BOM + " \u201cExcluded reviewers: none\u201d survives; the added clause "
        "reports the disclosures.",
        "OK " + BOM + " both datasets and the nine-caller list survive in Step 3.",
    ):
        check(f"accepted locator form: {text[:58]!r}",
              pp._deletion_disposition_ok(text, allow_nothing_removed=False))
    check("a bare 'reference to the revision' is still not a location",
          not pp._deletion_disposition_ok(
              "OK " + BOM + " no fact is lost with reference to the revision",
              allow_nothing_removed=False))


def test_f05_but_contrast_survival():
    print("\n== F05: a survival claim after `but` overrides the loss clause ==")
    text = ("OK " + BOM + " the old value was dropped from the 2021 table, but the "
            "same number survives in Results paragraph 3.")
    check("the relocation row is accepted",
          pp._deletion_disposition_ok(text, allow_nothing_removed=False))
    check("it is no longer read as a denial", pp._reason_denies_survival(text) is False)
    check("the full deletion gate accepts it",
          _one_row_gate("The old value was measured in 2021. " * 3, text) == [])
    check("R02 still refuses a later, unnegated loss",
          not pp._deletion_disposition_ok(
              "OK " + BOM + " duplicate; no facts were lost but one value was dropped",
              allow_nothing_removed=False))


def test_f06_same_document_is_seed_only():
    print("\n== F06: 'same document' closes only the seed's empty row ==")
    check("the seed's empty row still accepts it",
          pp._deletion_disposition_ok("OK " + BOM + " same document",
                                      allow_nothing_removed=True))
    check("a real deleted row refuses it",
          not pp._deletion_disposition_ok("OK " + BOM + " same document",
                                          allow_nothing_removed=False))
    check("a real deleted row refuses the count identity too",
          not pp._deletion_disposition_ok(
              "OK " + BOM + " same 173 docx paragraphs", allow_nothing_removed=False))
    probs = _one_row_gate("The number 0.018 was measured in three samples. " * 2,
                          "OK " + BOM + " same document")
    check("the full deletion gate reports the real row", bool(probs), str(probs)[:160])
    # R02: the generic referent+claim branch must not re-admit the identity.
    check("a real deleted row refuses the count identity WITH a survival verb",
          not pp._deletion_disposition_ok(
              "OK " + BOM + " same 173 docx paragraphs survive",
              allow_nothing_removed=False))
    probs = _one_row_gate(
        "The number 0.018 was measured in three samples. " * 2,
        "OK " + BOM + " same 173 docx paragraphs survive")
    check("the full deletion gate reports the count identity with `survive`",
          bool(probs), str(probs)[:200])


def test_f10_reporting_verb_is_not_survival():
    print("\n== F10: a reporting verb does not prove the lost value survived ==")
    for text in (
        "OK " + BOM + " one value was lost, as reported in Table 1",
        "OK " + BOM + " one value was lost and the sentence remains in Results paragraph 3",
    ):
        check(f"refused: {text[:60]!r}",
              not pp._deletion_disposition_ok(text, allow_nothing_removed=False))
    for good in (
        "OK " + BOM + " the data were removed from Table 1 and now appear in Table 2",
        "OK " + BOM + " the fact was removed from the abstract and restated in the Results section",
        "OK " + BOM + " every fact survives in Results",
    ):
        check(f"still accepted: {good[:60]!r}",
              pp._deletion_disposition_ok(good, allow_nothing_removed=False))


# ---------------------------------------------------------------------------
# R01/R02/R04/R05 -- the deletion-disposition vocabulary after repair
# ---------------------------------------------------------------------------
def test_r01_other_fact_survival_does_not_hide_a_loss():
    print("\n== R01: a different surviving fact does not restore a lost value ==")
    for text in (
        "OK " + BOM + " one value was lost, but the data survive in Table 2",
        "OK " + BOM + " one value was lost; all other facts survive in Results",
        "OK " + BOM + " one value was lost and the data remain in Table 2",
    ):
        check(f"refused: {text[:64]!r}",
              not pp._deletion_disposition_ok(text, allow_nothing_removed=False))
        check(f"read as a denial: {text[:48]!r}",
              pp._reason_denies_survival(text))
    probs = _one_row_gate(
        "The number 0.018 was measured in three samples. " * 2,
        "OK " + BOM + " one value was lost, but the data survive in Table 2")
    check("the full deletion gate reports the lost value", bool(probs), str(probs)[:200])
    # F05's survival shapes still close a row when they are ABOUT the lost fact.
    check("a `the same <fact>` cross-clause claim still overrides the loss",
          pp._deletion_disposition_ok(
              "OK " + BOM + " the old value was dropped from the 2021 table, but the same "
              "number survives in Results paragraph 3.", allow_nothing_removed=False))
    check("a pronoun-bound cross-clause claim still overrides the loss",
          pp._deletion_disposition_ok(
              "OK " + BOM + " the value was dropped from the 2021 table, but it survives "
              "in Results paragraph 3", allow_nothing_removed=False))
    check("a same-clause claim about the lost fact still overrides the loss",
          pp._deletion_disposition_ok(
              "OK " + BOM + " the data were removed from Table 1 and now appear in Table 2",
              allow_nothing_removed=False))


def test_r03_revision_audit_plan_parity():
    print("\n== R03: the audit pre-flight runs the postcheck's plan checks ==")
    sheet = ("| # | document | line | paragraph | disposition |\n"
             "|---|---|---|---|---|\n"
             "| D1 | main.md | 3 | The number 0.018 was measured in three samples. | "
             "OK " + BOM + " duplicate; no fact lost |\n")
    row = {"id": "RP-001", "finding": "none", "file": "main.md",
           "location": "paragraph 1", "wrong": "text that is absent", "correct": "",
           "basis": "the source table", "edit": "delete the number", "evidence": "table row"}
    cases = {
        "invalid-schema": {"rows": [{"id": "RP-001", "file": "main.md"}]},
        "non-literal": {"rows": [dict(row)]},
    }
    for label, plan in cases.items():
        sb = scratch(f"r03_{label}_") / "r1_a2_audit"
        (sb / "revision_review").mkdir(parents=True)
        (sb / "revised").mkdir(parents=True)
        (sb / "revised" / "main.md").write_text(
            "The value 0.018 was measured in three samples. See Table 2.\n",
            encoding="utf-8")
        (sb / "revision_review" / "DELETED_PARAGRAPHS.md").write_text(
            sheet, encoding="utf-8")
        (sb / "revision_review" / "REPAIR_PLAN.json").write_text(
            json.dumps(plan), encoding="utf-8")
        ok, errs, _warns = pp.sandbox_selfcheck(sb, "revision_review", "r1_a2_audit", 1)
        rec = pp.revision_audit_result({}, sb, {"rc": 0, "dur": 1.0}, {}, [])
        check(f"the pre-flight fails the {label} plan", not ok and bool(errs),
              str(errs)[:200])
        check(f"the postcheck also fails the {label} plan",
              rec["status"] == "failed", str(rec)[:160])


def test_r04_quoted_negation_is_not_a_denial():
    print("\n== R04: a `not` inside a quotation is not a movement denial ==")
    text = ("OK " + BOM + " the Fig. 5 legend keeps the 16/41, 13, 10 and 20 "
            "complete-block counts and every panel fact; the removed "
            "\u201cnot one of the six plotted panels\u201d gloss was replaced by an "
            "identification of the same seventh quantity, so no fact is lost.")
    reason = text.split(BOM, 1)[1].strip()
    check("the quoted `not` is not read as a negation",
          pp._reason_denies_movement(reason) is False)
    check("the preserved operator row is accepted",
          pp._deletion_disposition_ok(text, allow_nothing_removed=False))
    check("an unquoted identity denial is still a denial",
          not pp._deletion_disposition_ok(
              "OK " + BOM + " duplicate; the values are not the same",
              allow_nothing_removed=False))


def test_r05_same_definition_is_a_retention_claim():
    print("\n== R05: `the same definition` is a retention claim ==")
    text = ("OK " + BOM + " Abbreviations entry at revised paragraph 140; "
            "'IFN-gamma, interferon-gamma.' became 'IFN-\u03b3, interferon-\u03b3.' "
            "(F-032), the same definition.")
    check("the preserved operator row is accepted",
          pp._deletion_disposition_ok(text, allow_nothing_removed=False))
    check("the claim still needs a checkable location",
          not pp._deletion_disposition_ok(
              "OK " + BOM + " the same definition", allow_nothing_removed=False))


# ---------------------------------------------------------------------------
# F08 -- pre-flights run the postchecks' detectors
# ---------------------------------------------------------------------------
def test_f08_revision_audit_preflight():
    print("\n== F08: the revision-audit pre-flight runs deletion_audit_problems ==")
    sb = scratch("f08_audit_") / "r1_a2_audit"
    (sb / "revision_review").mkdir(parents=True)
    (sb / "revision_review" / "REPAIR_PLAN.json").write_text(
        json.dumps({"rows": []}), encoding="utf-8")
    (sb / "revision_review" / "DELETED_PARAGRAPHS.md").write_text(
        "| # | document | line | paragraph | disposition |\n"
        "|---|---|---|---|---|\n"
        "| D1 | main.md | 3 | The number 0.018 was measured in three samples. | "
        "OK " + BOM + " x |\n", encoding="utf-8")
    ok, errs, _warns = pp.sandbox_selfcheck(sb, "revision_review", "r1_a2_audit", 1)
    check("the pre-flight fails a rejected disposition before the marker",
          not ok and any("deletion audit" in e for e in errs), str(errs)[:240])


def test_f08_revision_repair_preflight():
    print("\n== F08: the bounded-repair pre-flight runs the applied-change audit ==")
    sb = scratch("f08_repair_") / "r1_a2r_repair"
    (sb / "revision_review").mkdir(parents=True)
    (sb / "revised_prerepair").mkdir(parents=True)
    (sb / "revised").mkdir(parents=True)
    row = {"id": "RP-001", "finding": "none", "file": "main.md",
           "location": "paragraph 1", "wrong": "0.018", "correct": "",
           "basis": "the source table", "edit": "delete the number",
           "evidence": "table row"}
    (sb / "revision_review" / "REPAIR_PLAN.json").write_text(
        json.dumps({"rows": [row]}), encoding="utf-8")
    (sb / "revised_prerepair" / "main.md").write_text(
        "The value 0.018 was measured.\n", encoding="utf-8")
    (sb / "revised" / "main.md").write_text(
        "The sentence was measured.\n", encoding="utf-8")
    (sb / "revised" / "REPAIR_LEDGER.json").write_text(
        json.dumps({"rows": [{"id": "RP-001", "verdict": "confirmed",
                              "reason": "applied", "before": "0.018", "after": ""}]}),
        encoding="utf-8")
    (sb / pp.MARKER_FILE).write_text(
        json.dumps({"stage": "revise", "run_id": "r1_a2r_repair", "round": 1,
                    "status": "complete"}), encoding="utf-8")
    ok, errs, _warns = pp.sandbox_selfcheck(sb, "revision_repair", "r1_a2r_repair", 1)
    check("the pre-flight reports the unplanned text before the marker",
          not ok and any("outside what its CONFIRMED plan rows cover" in e
                         for e in errs), str(errs)[:240])


def main():
    try:
        test_f01_seed_prefill_is_not_boilerplate()
        test_f02_work_symlink_is_not_submitted()
        test_f03_pure_deletion_prompt_has_one_span()
        test_f04_row_relative_location()
        test_f05_but_contrast_survival()
        test_f06_same_document_is_seed_only()
        test_f07_mandate_names_table_c()
        test_f08_revision_audit_preflight()
        test_f08_revision_repair_preflight()
        test_f10_reporting_verb_is_not_survival()
        test_f11_shape_checked_in_every_block()
        test_r01_other_fact_survival_does_not_hide_a_loss()
        test_r03_revision_audit_plan_parity()
        test_r04_quoted_negation_is_not_a_denial()
        test_r05_same_definition_is_a_retention_claim()
    finally:
        import shutil
        for d in TMPDIRS:
            shutil.rmtree(d, ignore_errors=True)
    print()
    if FAILS:
        print(f"FAILED {len(FAILS)} check(s): " + ", ".join(FAILS))
        return 1
    print("OK: all candidate checks pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
