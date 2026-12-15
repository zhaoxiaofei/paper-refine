#!/usr/bin/env python3
"""Gate regressions found in the 2026-12-09/10 operator runs.

Run:  python3 .paper_test/test_post_revision_gates_20261210.py

Asserts the four fixes:
  * DEDUP-DEFAULT: an unset `dedup_mode` reads `location` (the pairwise field
    merges one physical defect filed by two directions), an explicit `off`
    still reads `off`, and an unknown value dies;
  * JUDGE-RESOLUTION: a round that plans the revision-audit chain with one
    judge session per version RECORDS a panel-resolution gap (it never refuses
    or silently raises an explicit operator value);
  * REPAIR-REGRESSION: a bounded repair whose package gains a finding-tier
    format row, a high-severity row, an over-cap section or a hand-off
    placeholder is refused (post > pre), and a repair that only removes rows
    is not;
  * DUPLICATE-DOCUMENTS: a package that ships two payload documents for one
    role is charged to the stage that INTRODUCED the second copy, an inherited
    duplicate is only reported, a lone legacy 7-hex copy folds into its role
    (the pre-token-pass duplicate), and a lone letter suffix such as
    `fig-1-a.pdf` does NOT (the gate takes the conservative direction); the
    RT4b plan-row identity still keeps a lone 7-hex name apart.
"""
from __future__ import annotations

import importlib.util
import shutil
import sys
import tempfile
import types
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("post_rev_gates", WS / "paper_refine_pipeline.py")
pp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pp
spec.loader.exec_module(pp)

FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


def cleanup():
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


class Cfg:
    def __init__(self, **cfg):
        self.cfg = cfg


def test_dedup_default():
    print()
    print("== DEDUP-DEFAULT: location unless the operator recorded a mode ==")
    check("DD1 an unset dedup_mode reads location",
          pp.dedup_mode_of(Cfg()) == "location", pp.dedup_mode_of(Cfg()))
    check("DD2 a missing ctx reads location",
          pp.dedup_mode_of(None) == "location")
    check("DD3 an explicit off is honoured",
          pp.dedup_mode_of(Cfg(dedup_mode="off")) == "off")
    check("DD4 an explicit location is honoured",
          pp.dedup_mode_of(Cfg(dedup_mode="location")) == "location")
    # The setup validator owns the die(); the reader must reject a typo too.
    try:
        pp.dedup_mode_of(Cfg(dedup_mode="on"))
        died = False
    except SystemExit:
        died = True
    check("DD5 an unknown recorded mode dies (no silent default)", died)


def test_judge_resolution():
    print()
    print("== JUDGE-RESOLUTION: a repaired arm needs >= 2 judges ==")
    check("JR1 1 judge with the chain on records a gap",
          bool(pp.single_judge_resolution_gap([1], True)))
    check("JR2 2 judges with the chain on records no gap",
          pp.single_judge_resolution_gap([2], True) == "")
    check("JR3 1 judge with the chain OFF records no gap",
          pp.single_judge_resolution_gap([1], False) == "")
    check("JR4 a mixed list names only the 1-judge round",
          "round(s) 2" in pp.single_judge_resolution_gap([3, 1], True))
    check("JR5 the message is advisory (names the resolution, never a refusal)",
          "cannot resolve the repaired candidate" in
          pp.single_judge_resolution_gap([1], True))
    setup_src = (WS / "paper_pipeline_parts" / "p09_setup.py").read_text(encoding="utf-8")
    check("JR6 setup RECORDS the gap in the config",
          '"panel_resolution_gap": bool(_judge_gap)' in setup_src)


def test_repair_regression_gate():
    print()
    print("== REPAIR-REGRESSION: a repair may not make the package worse ==")
    grows = {"format_rows": {"before": 3, "after": 4,
                             "high_before": 1, "high_after": 1}}
    check("RG1 a gained format row is a regression",
          pp.repair_regression_problems(grows) != [], str(grows))
    shrinks = {"format_rows": {"before": 4, "after": 3,
                               "high_before": 2, "high_after": 1}}
    check("RG2 removing rows is not a regression",
          pp.repair_regression_problems(shrinks) == [])
    high = {"format_rows": {"before": 4, "after": 4,
                            "high_before": 1, "high_after": 2}}
    check("RG3 a gained HIGH-severity row is a regression",
          any("high" in p for p in pp.repair_regression_problems(high)))
    cap = {"over_cap_sections": {"before": 0, "after": 1}}
    check("RG4 a gained over-cap section is a regression",
          any("over-cap" in p for p in pp.repair_regression_problems(cap)))
    ph = {"placeholders": {"before": 1, "after": 2}}
    check("RG5 a gained placeholder is a regression",
          any("placeholder" in p for p in pp.repair_regression_problems(ph)))
    check("RG6 an empty/absent delta is clean",
          pp.repair_regression_problems({}) == []
          and pp.repair_regression_problems(None) == [])
    grow = {"format_rows": {"before": 1, "after": 2, "high_before": 0, "high_after": 0}}
    repair_rec = {"kind": "revise", "chain_stage": "revision_repair",
                  "evidence_baseline": "prerepair"}
    check("RG7 the repair postcheck's record shape fires the gate (chain marker)",
          bool(pp.repair_stage_errors(repair_rec, grow)))
    check("RG8 the inherited kind alone never fires it (dead-gate regression)",
          pp.repair_stage_errors({"kind": "revise"}, grow) == [])
    check("RG9 a wrong baseline is UNENFORCED, never billed to the repair",
          pp.repair_stage_errors({"kind": "revise",
                                  "chain_stage": "revision_repair",
                                  "evidence_baseline": "input"}, grow) == [])
    check("RG10 the repair's AFTER scan uses pkg_dir, not the parent arm's corpus",
          pp.stage_after_sources({"kind": "revise",
                                  "chain_stage": "revision_repair"}, ["parent"]) is None
          and pp.stage_after_sources({"kind": "revise"}, ["parent"]) == ["parent"])


def test_duplicate_documents():
    print()
    print("== DUPLICATE-DOCUMENTS: one payload document per role ==")
    check("DU1 two token generations name one role",
          pp.document_role_key("coverLetter-e831b80-0x26e2659a1930.docx")
          == pp.document_role_key("coverLetter-0x26e2659a1930.docx")
          == "coverLetter.docx")
    check("DU2 a lone legacy 7-hex ending folds into its role",
          pp.document_role_key("main-4f3a9c1.docx") == "main.docx"
          and pp.document_role_key("coverLetter-e831b80.docx")
          == pp.document_role_key("coverLetter-0x26e2659a1930.docx"))
    check("DU2b but the RT4b plan-row identity still keeps them apart",
          pp._repair_identity_rel("main-4f3a9c1.docx")
          != pp._repair_identity_rel("main.docx"))
    check("DU3 a legacy -vN token is folded",
          pp.document_role_key("main-v2.tex") == "main.tex")
    check("DU3b a lone letter suffix is NOT folded (figure parts stay distinct)",
          pp.document_role_key("fig-1-a.pdf") == "fig-1-a.pdf"
          and pp.document_role_key("fig-1-b.pdf") == "fig-1-b.pdf"
          and pp.document_role_key("main-a.tex") == "main-a.tex"
          and pp.document_role_key("main-a-0x1234567890ab.docx") == "main.docx")
    check("DU3c a TOKENIZED figure panel stays distinct from its sibling",
          pp.document_role_key("fig-1-a-0x1234567890ab.tex") == "fig-1-a.tex"
          and pp.document_role_key("fig-1-b-0x1234567890ab.tex") == "fig-1-b.tex"
          and pp.document_role_key("Figure_2b-0x1234567890ab.tex") == "Figure_2b.tex")
    check("DU4 tracking auxiliaries are not payload roles",
          pp.document_role_key("supp-0x26e2659a1930.tracking-a1.tex") == "")
    check("DU5 a data table is not a payload document",
          pp.document_role_key("Fig2_scWGS_caller_grid.tsv") == "")

    before = scratch("prg_dup_before_")
    after = scratch("prg_dup_after_")
    (before / "main-0x111111111111.docx").write_bytes(b"one")
    (after / "main-0x222222222222.docx").write_bytes(b"one")
    (after / "main-e831b80-0x222222222222.docx").write_bytes(b"stale")
    reg, carried = pp.duplicate_role_problems(before, after)
    check("DU6 an INTRODUCED duplicate is charged to the stage",
          len(reg) == 1 and reg[0][0] == "main.docx" and not carried, str((reg, carried)))
    check("DU7 the message names both copies",
          len(reg[0][2]) == 2, str(reg[0][2]))

    before2 = scratch("prg_dup_before2_")
    after2 = scratch("prg_dup_after2_")
    for d, tok in ((before2, "111111111111"), (after2, "222222222222")):
        (d / f"main-0x{tok}.docx").write_bytes(b"x")
        (d / f"main-e831b80-0x{tok}.docx").write_bytes(b"y")
    reg2, carried2 = pp.duplicate_role_problems(before2, after2)
    check("DU8 an INHERITED duplicate is reported, not charged",
          reg2 == [] and len(carried2) == 1, str((reg2, carried2)))

    # A stage with no input tree must not be failed or warned about when its own
    # package carries one document per role (unit-level format-fix fixtures).
    solo = scratch("prg_dup_solo_")
    (solo / "manuscript.docx").write_bytes(b"x")
    w, e, rec = [], [], {"kind": "integrate"}
    pp.duplicate_stage_gate(rec, solo / "missing-input", solo, w, e)
    check("DU8b a clean package with no input tree is silent",
          w == [] and e == [] and rec["duplicate_documents"]["introduced"] == [])

    clean_before = scratch("prg_dup_before3_")
    clean_after = scratch("prg_dup_after3_")
    (clean_before / "main-0x111111111111.docx").write_bytes(b"x")
    (clean_after / "main-0x222222222222.docx").write_bytes(b"x")
    reg3, carried3 = pp.duplicate_role_problems(clean_before, clean_after)
    check("DU9 one copy per role is clean", reg3 == [] and carried3 == [])

    # The gate's object is the submission payload. Stage scratch and read-only
    # evidence are never submitted, even when the package has no `submi*`
    # declaration and the legacy all-carried fallback applies.
    scratch_before = scratch("prg_dup_scratch_before_")
    scratch_after = scratch("prg_dup_scratch_after_")
    (scratch_before / "main-0x111111111111.docx").write_bytes(b"x")
    (scratch_after / "main-0x222222222222.docx").write_bytes(b"x")
    (scratch_after / "work").mkdir(parents=True)
    (scratch_after / "raw-data").mkdir(parents=True)
    (scratch_after / "work" / "main-e831b80-0x222222222222.docx").write_bytes(b"x")
    (scratch_after / "raw-data" / "main-e831b80-0x222222222222.docx").write_bytes(b"x")
    reg4, carried4 = pp.duplicate_role_problems(scratch_before, scratch_after)
    check("DU10 work/ and raw-data/ copies are not payload duplicates",
          reg4 == [] and carried4 == [], str((reg4, carried4)))

    # A real duplicate on the `submi*` surface is still charged, and only the
    # submitted paths are named; a scratch copy of the same role is invisible.
    declared_before = scratch("prg_dup_declared_before_")
    declared_after = scratch("prg_dup_declared_after_")
    (declared_before / "submission").mkdir(parents=True)
    (declared_after / "submission").mkdir(parents=True)
    (declared_after / "work").mkdir(parents=True)
    (declared_before / "submission" / "main-0x111111111111.docx").write_bytes(b"x")
    (declared_after / "submission" / "main-0x222222222222.docx").write_bytes(b"x")
    (declared_after / "submission" / "main-e831b80-0x222222222222.docx").write_bytes(b"x")
    (declared_after / "work" / "main-e831b80-0x222222222222.docx").write_bytes(b"x")
    reg5, carried5 = pp.duplicate_role_problems(declared_before, declared_after)
    check("DU11 a declared submission duplicate is still charged",
          len(reg5) == 1 and reg5[0][0] == "main.docx" and carried5 == [],
          str((reg5, carried5)))
    check("DU11b only submission paths are named",
          set(reg5[0][2]) == {"submission/main-0x222222222222.docx",
                              "submission/main-e831b80-0x222222222222.docx"},
          str(reg5))

    # An inherited payload duplicate remains reported (not charged) and its
    # warning cannot be polluted by a new scratch copy.
    inherited_before = scratch("prg_dup_inherited_before_")
    inherited_after = scratch("prg_dup_inherited_after_")
    for d in (inherited_before, inherited_after):
        (d / "submission").mkdir(parents=True)
        (d / "submission" / "main-0x111111111111.docx").write_bytes(b"x")
        (d / "submission" / "main-e831b80-0x111111111111.docx").write_bytes(b"x")
    (inherited_after / "work").mkdir(parents=True)
    (inherited_after / "work" / "main-e831b80-0x222222222222.docx").write_bytes(b"x")
    reg6, carried6 = pp.duplicate_role_problems(inherited_before, inherited_after)
    check("DU12 an inherited payload duplicate is reported without scratch paths",
          reg6 == [] and len(carried6) == 1
          and all(not p.startswith("work/") for p in carried6[0][2]),
          str((reg6, carried6)))


def test_gate_is_wired():
    print()
    print("== WIRING: the gates run in the real code paths ==")
    src = ((WS / "paper_pipeline_parts" / "p04_utils.py").read_text(encoding="utf-8")
           + (WS / "paper_pipeline_parts" / "p18_helpers.py").read_text(encoding="utf-8"))
    ovf = (WS / "paper_pipeline_parts" / "p29_overflow_helpers.py").read_text(encoding="utf-8")
    check("WR1 the repair postcheck calls the regression gate",
          "repair_stage_errors(rec, delta)" in src)
    check("WR1b the after-scan is resolved for the stage, not the parent",
          "after_sources = stage_after_sources(rec, after_sources, ctx=ctx, pkg_dir=pkg_dir)" in src)
    check("WR2 the repair baseline is revised_prerepair/",
          'sb / "revised_prerepair"' in ovf
          and "stage_baseline_dir(rec, sb, input_dir, warns, errs)" in src)
    check("WR3 every write stage runs the duplicate check",
          "duplicate_stage_gate(rec, _before_dir, pkg_dir, warns, errs)" in src)
    p07 = (WS / "paper_pipeline_parts" / "p07_stage_quality_journal.py").read_text(encoding="utf-8")
    check("WR3b the repair postcheck marks the chain stage",
          'check["chain_stage"] = "revision_repair"' in p07)
    check("WR3c the repair postcheck copies its gate evidence back",
          '"repair_regression", "duplicate_documents"' in p07)
    check("WR3d --format-fix off delegates to the after-evidence gate that owns the hard gates",
          "_validate_package_for_format_fix(ctx, rec, pkg_dir, inp, errs, warns)\n"
          "        _after_evidence_gate_for_format_fix(ctx, rec, sb, inp, pkg_dir, errs, warns)"
          in src
          and "package_gates_without_format_fix(ctx, rec, sb, inp, pkg_dir, warns, errs)"
          in src)
    setup = (WS / "paper_pipeline_parts" / "p09_setup.py").read_text(encoding="utf-8")
    check("WR4 setup consults the resolution-gap helper",
          "single_judge_resolution_gap(" in setup)
    cli = (WS / "paper_pipeline_parts" / "p17_cli.py").read_text(encoding="utf-8")
    check("WR5 the dead override flag is gone",
          "--allow-single-judge" not in cli)


def test_gate_runs_off_branch():
    """EXECUTE `_format_fix_stage_package`; source substrings are not proof.

    A wrong call site, a call in a dead branch or a gate skipped by an exception
    all still contain the same text. This fixture calls the real function with
    `format_fix=off` and the scan helpers replaced by recorders: validation, the
    after evidence scan and the duplicate gate must all have run (F35/F41).
    """
    print()
    print("== EXECUTION: --format-fix off still validates, scans and gates ==")
    root = scratch("prg_exec_")
    sb = root / "sb"
    pkg = sb / "revised"
    pkg.mkdir(parents=True)
    (pkg / "main.tex").write_text("x", encoding="utf-8")
    base = root / "base"
    base.mkdir()
    (base / "main.tex").write_text("x", encoding="utf-8")
    calls = {"validation": 0, "scan": 0, "duplicate": 0, "gates": 0}
    delta = {"over_cap_sections": {"before": 0, "after": 0},
             "placeholders": {"before": 0, "after": 0}}
    saved = {}
    overrides = {
        "zotero_field_continuity_check": lambda *a, **k: {},
        "ensure_handoff_readme": lambda *a, **k: {},
        "strip_stage_non_shippable": lambda *a, **k: {},
        "hold_internal_readme_notes": lambda *a, **k: [],
        "strip_dangling_references_in_dir": lambda *a, **k: {},
        "merge_reference_strips": lambda *a, **k: {},
        "stage_baseline_dir": lambda *a, **k: base,
        "corpus_sources": lambda *a, **k: [],
        "freshness_vid": lambda rec: "a1",
        "stage_evidence_delta": lambda *a, **k: delta,
        "_validate_stage_package": lambda *a, **k: calls.__setitem__(
            "validation", calls["validation"] + 1) or {},
        "package_gates_without_format_fix": lambda *a, **k: calls.__setitem__(
            "gates", calls["gates"] + 1),
        "duplicate_stage_gate": lambda *a, **k: calls.__setitem__(
            "duplicate", calls["duplicate"] + 1),
        "code_side_evidence": lambda *a, **k: calls.__setitem__(
            "scan", calls["scan"] + 1) or {},
    }
    for name, value in overrides.items():
        saved[name] = getattr(pp, name)
        setattr(pp, name, value)
    try:
        ctx = types.SimpleNamespace(cfg={"format_fix": "off"}, root=root,
                                    sandbox_of=lambda rec: sb,
                                    reports_dir=root / "reports")
        rec = {"id": "a1", "kind": "integrate", "round": 1}
        pp._format_fix_stage_package(ctx, rec, pkg, [], [])
        check("EX1 --format-fix off still validates the deliverable",
              calls["validation"] == 1, str(calls))
        check("EX2 --format-fix off still re-derives the after evidence",
              calls["scan"] >= 1, str(calls))
        check("EX3 --format-fix off still runs the duplicate/repair gates",
              calls["duplicate"] == 1, str(calls))
        check("EX4 the after-evidence record is written",
              (sb / "CODE_SCANS_after.json").is_file())
    finally:
        for name, value in saved.items():
            setattr(pp, name, value)


def test_gate_runs_off_branch_once():
    """The OFF branch must charge a duplicate ONCE, with the real gate helper.

    `test_gate_runs_off_branch` stubs `package_gates_without_format_fix`, so its
    `duplicate == 1` assertion could not see the real double call: the off branch
    ran the helper and then `_after_evidence_gate_for_format_fix` ran the same
    duplicate/repair gates again (F41/R01). This fixture leaves the helper real
    and counts the duplicate errors the package receives.
    """
    print()
    print("== EXECUTION: --format-fix off runs a hard gate exactly once ==")
    root = scratch("prg_exec_once_")
    sb = root / "sb"
    pkg = sb / "revised"
    pkg.mkdir(parents=True)
    base = root / "base"
    base.mkdir()
    (base / "submit-main.docx").write_bytes(b"base")
    (pkg / "submit-main.docx").write_bytes(b"one")
    (pkg / "submit-main-0x1234567890ab.docx").write_bytes(b"two")
    delta = {"over_cap_sections": {"before": 0, "after": 0},
             "placeholders": {"before": 0, "after": 0}}
    calls = {"duplicate": 0}
    real_duplicate = pp.duplicate_stage_gate

    def counting_duplicate(*a, **k):
        calls["duplicate"] += 1
        return real_duplicate(*a, **k)

    saved = {}
    overrides = {
        "zotero_field_continuity_check": lambda *a, **k: {},
        "ensure_handoff_readme": lambda *a, **k: {},
        "strip_stage_non_shippable": lambda *a, **k: {},
        "hold_internal_readme_notes": lambda *a, **k: [],
        "strip_dangling_references_in_dir": lambda *a, **k: {},
        "merge_reference_strips": lambda *a, **k: {},
        "stage_baseline_dir": lambda *a, **k: base,
        "corpus_sources": lambda *a, **k: [],
        "freshness_vid": lambda rec: "a1",
        "stage_evidence_delta": lambda *a, **k: delta,
        "_validate_stage_package": lambda *a, **k: {},
        "code_side_evidence": lambda *a, **k: {"format": {"rows": []}},
        "duplicate_stage_gate": counting_duplicate,
        # `package_gates_without_format_fix` stays REAL: it calls the counting
        # duplicate gate, so a second call would be visible.
    }
    for name, value in overrides.items():
        saved[name] = getattr(pp, name)
        setattr(pp, name, value)
    try:
        ctx = types.SimpleNamespace(cfg={"format_fix": "off"}, root=root,
                                    sandbox_of=lambda rec: sb,
                                    reports_dir=root / "reports")
        rec = {"id": "a1", "kind": "integrate", "round": 1}
        errs, warns = [], []
        pp._format_fix_stage_package(ctx, rec, pkg, warns, errs)
    finally:
        for name, value in saved.items():
            setattr(pp, name, value)
    dup_errors = [e for e in errs if str(e).startswith("DUPLICATE-DOCUMENTS")]
    check("EX5 --format-fix off charges a duplicate document exactly once",
          calls["duplicate"] == 1 and len(dup_errors) == 1,
          f"calls={calls} errors={len(dup_errors)}")


def main() -> int:
    for fn in (test_dedup_default, test_judge_resolution,
               test_repair_regression_gate, test_duplicate_documents,
               test_gate_is_wired, test_gate_runs_off_branch,
               test_gate_runs_off_branch_once):
        try:
            fn()
        except Exception as e:                                     # noqa: BLE001
            check(f"{fn.__name__} completed", False, f"{type(e).__name__}: {e}")
    cleanup()
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
        return 1
    print("ALL POST-REVISION GATE CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
