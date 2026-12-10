#!/usr/bin/env python3
"""Regression checks for the 2026-11-30 fix-bugs wave 1.

Run:  conda run -n paper-refine-test python \
          .paper_test/test_fix_bugs_20261130_wave1.py

Each check pins one CONFIRMED candidate from the verified set. The suite uses
tempfile.mkdtemp() (honours TMPDIR) so it also runs on a read-only checkout.
"""
from __future__ import annotations

import gzip
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import warnings
import zipfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(WS))
sys.path.insert(0, str(WS / "agent-common"))

import paper_refine_pipeline as pp  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix))


def test_nonexistent_id(prefix="fbw1_"):
    return Path(tempfile.mkdtemp(prefix=prefix))


def test_copy_into_restores_readonly_parent():
    print("\n== C05: copy_into does not widen a read-only destination ==")
    tmp = scratch("c05_")
    src = tmp / "src"
    src.mkdir()
    (src / "a.txt").write_text("x", encoding="utf-8")
    dst = tmp / "dst"
    dst.mkdir()
    os.chmod(dst, 0o555)
    pp.copy_into(src, dst)
    check("the destination directory keeps its mode",
          stat.S_IMODE(dst.lstat().st_mode) == 0o555,
          oct(stat.S_IMODE(dst.lstat().st_mode)))
    check("the file was copied", (dst / "a.txt").read_text(encoding="utf-8") == "x")
    # A refusal raised inside the copy loop must restore the recorded mode too:
    # the widened 0755 used to survive the symlinked-destination refusal.
    tmp2 = scratch("c05refuse_")
    src2 = tmp2 / "src"
    src2.mkdir()
    (src2 / "a.txt").write_text("a", encoding="utf-8")
    (src2 / "b.txt").write_text("b", encoding="utf-8")
    dst2 = tmp2 / "dst"
    dst2.mkdir()
    outside = tmp2 / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    (dst2 / "b.txt").symlink_to(outside)
    os.chmod(dst2, 0o555)
    raised = False
    try:
        pp.copy_into(src2, dst2)
    except OSError:
        raised = True
    check("the symlinked destination entry is refused", raised)
    check("the refusal path restores the read-only mode",
          stat.S_IMODE(dst2.lstat().st_mode) == 0o555,
          oct(stat.S_IMODE(dst2.lstat().st_mode)))
    check("the symlink target was not overwritten",
          outside.read_text(encoding="utf-8") == "outside",
          outside.read_text(encoding="utf-8"))


def test_malformed_lock_is_reclaimed():
    print("\n== C08: a non-object lock does not crash every command ==")
    tmp = scratch("c08_")
    lock = tmp / "_pipeline.lock"
    lock.write_text("[1, 2, 3]", encoding="utf-8")
    # The reclaim path refuses a lock younger than its 30 s initializing grace;
    # this is a pre-existing malformed lock, so age it.
    old = time.time() - 60
    os.utime(lock, (old, old))
    ok = True
    try:
        with pp.Ctx(tmp).lock("wave1"):
            pass
    except AttributeError as e:
        ok = False
        detail = repr(e)
    else:
        detail = "no AttributeError"
    check("a JSON-list lock is reclaimed, not fatal", ok, detail)


def test_docstring_has_no_syntax_warning():
    print("\n== C23: p05 imports without an invalid-escape SyntaxWarning ==")
    proc = subprocess.run(
        [sys.executable, "-W", "error::SyntaxWarning", "-c",
         "import ast; ast.parse(open(%r).read())"
         % str(WS / "paper_pipeline_parts" / "p05_state_corpus.py")],
        capture_output=True, text=True)
    check("no SyntaxWarning is raised", proc.returncode == 0,
          (proc.stdout + proc.stderr)[-240:])


def test_latex_support_files_survive_the_judge_view():
    print("\n== C48/F62: a custom LaTeX class/package/style survives the view ==")
    tmp = scratch("c48view_")
    (tmp / "manuscript.tex").write_text(
        "\\documentclass{customcls}\n\\usepackage{mystyle}\n"
        "\\bibliographystyle{custombst}\n\\begin{document}\nHi\n\\end{document}\n",
        encoding="utf-8")
    (tmp / "mystyle.sty").write_text("\\ProvidesPackage{mystyle}\n", encoding="utf-8")
    (tmp / "customcls.cls").write_text("\\ProvidesClass{customcls}\n", encoding="utf-8")
    (tmp / "custombst.bst").write_text("ENTRY {}{}{}\n", encoding="utf-8")
    files = [(p.name, p) for p in sorted(tmp.iterdir())]
    file_map, survivors, omitted = pp._view_plan(files, 1, "a1", "seed")
    carry = {rel for rel, _p in survivors}
    check("the LaTeX support files are carried into the view",
          not omitted and {"mystyle.sty", "customcls.cls", "custombst.bst"} <= carry,
          f"omitted={sorted(omitted)} survivors={sorted(carry)}")
    tex = (tmp / "manuscript.tex").read_text(encoding="utf-8")
    new_tex = pp._rewrite_view_references(
        tex, "manuscript.tex", file_map["manuscript.tex"], file_map, omitted)
    check("the commands that reference them survive",
          "\\documentclass" in new_tex and "\\usepackage" in new_tex
          and "\\bibliographystyle" in new_tex, repr(new_tex))


def test_defect_basis_is_not_a_rubber_stamp():
    print("\n== C38: one-character / filler defect bases are refused ==")
    bad = [{"type": "missing-answer", "wrong": "a", "correct": "b", "basis": "x"}]
    check("a one-character basis is refused",
          bool(pp._defect_problems(bad, ("missing-answer",), "audit.json", "C1", True)),
          str(pp._defect_problems(bad, ("missing-answer",), "audit.json", "C1", True)))
    for basis in ("ok", "see above", "the text says so"):
        row = [{"type": "missing-answer", "wrong": "a", "correct": "b", "basis": basis}]
        check(f"{basis!r} is refused",
              bool(pp._defect_problems(row, ("missing-answer",), "audit.json", "C1", True)))
    good = [{"type": "missing-answer", "wrong": "no answer",
             "correct": "answer it", "basis": "target/x"}]
    check("a bare path basis stays accepted",
          pp._defect_problems(good, ("missing-answer",), "audit.json", "C1", True) == [])


def test_display_label_lists_are_not_facts():
    print("\n== C42: a figure label's number LIST is not a fact ==")
    check("`Figs. 3 and 4` invents no fact", pp._fact_pair_values("Figs. 3 and 4")[0] == [],
          str(pp._fact_pair_values("Figs. 3 and 4")))
    check("`Figures 3-5` invents no fact", pp._fact_pair_values("Figures 3-5")[0] == [],
          str(pp._fact_pair_values("Figures 3-5")))
    check("a real value after a label is still a fact",
          any(v == "5 mg" for _k, v in pp._fact_pair_values("Table 2, 5 mg")[0]),
          str(pp._fact_pair_values("Table 2, 5 mg")))
    # The mandatory unit guard: a label LIST followed by a unit value must keep
    # the value as a fact (the connector branch used to bypass the guard).
    check("a unit fact after a label list survives",
          pp._fact_pair_values(
              "As shown in Figs. 3 and 4, 5 mg of the drug was injected.")[0]
          == [("5.0", "5 mg")],
          str(pp._fact_pair_values(
              "As shown in Figs. 3 and 4, 5 mg of the drug was injected.")[0]))
    check("`Figures 3-5` before prose invents no fact",
          pp._fact_pair_values("See Figures 3-5 for details.")[0] == [],
          str(pp._fact_pair_values("See Figures 3-5 for details.")[0]))


def test_l_locator_is_accepted():
    print("\n== C44: `L3` is a valid deletion-audit locator ==")
    reason = ('OK — author list survives verbatim at revised L3 '
              '("Ada Lind^1^, Mart Kask^2^")')
    check("L3 closes the row", pp._deletion_disposition_ok(reason) is True, reason)


def test_writability_probe_does_not_follow_a_symlink():
    print("\n== C45: the recovery probe refuses a planted symlink ==")
    tmp = scratch("c45_")
    victim = tmp / "victim.txt"
    victim.write_text("ORIGINAL", encoding="utf-8")
    planted = tmp / f".write-probe-{os.getpid()}"
    os.symlink(victim, planted)
    ok = pp._probe_writable(tmp)
    check("the probe still reports writable", ok is True)
    check("the planted target was not overwritten",
          victim.read_text(encoding="utf-8") == "ORIGINAL",
          victim.read_text(encoding="utf-8"))


def test_review_audit_alias():
    print("\n== C54: `review-audit` resolves to the renamed stage ==")
    check("the hyphen spelling is accepted",
          pp.parse_only_stages_for("review-audit", "review-audit") == ("review_audit",))


def test_feedback_path_stays_in_root():
    print("\n== C60: a configured feedback path never falls back to CWD ==")
    tmp = scratch("c60_")
    root = tmp / "root"
    root.mkdir()
    cwd = tmp / "cwd"
    (cwd / "non-revised").mkdir(parents=True)
    (cwd / "non-revised" / "d.txt").write_text("outside", encoding="utf-8")
    old = os.getcwd()
    os.chdir(cwd)
    try:
        ctx = pp.Ctx(root)
        ctx.cfg = {"journal_feedback": ["non-revised/d.txt"]}
        paths = pp.journal_feedback_paths(ctx)
    finally:
        os.chdir(old)
    check("the resolved path is under the root",
          paths and paths[0] == root / "non-revised" / "d.txt", str(paths))


def test_content_edit_switch_fails_closed():
    print("\n== C62: an unrecognised content-edit switch is OFF ==")
    check("a typo for off is off", pp.content_edit_flag("of") is False)
    check("an explicit on is on", pp.content_edit_flag("on") is True)


def test_submit_code_typo_is_an_error():
    print("\n== C63: an unknown submit_code value is refused ==")
    ctx = pp.Ctx(scratch("c63_"))
    ctx.cfg = {"submit_code": "enabled"}
    raised = False
    try:
        pp.submit_code_of(ctx)
    except SystemExit:
        raised = True
    check("a typo no longer silently strips code/", raised)


def test_decimal_mask_with_leading_zero():
    print("\n== C65: `08` is the decimal mask 8 ==")
    check("08 parses as 8", pp.parse_round_masks(["08"], 1, "--integrators") == [8])


def test_code_text_is_scanned_by_pkg1():
    print("\n== C73: PKG-1 scans shipped code text ==")
    tmp = scratch("c73_")
    (tmp / "code").mkdir()
    (tmp / "code" / "analysis.py").write_text(
        "# See REVISION_REPORT.md and DIFF_LEDGER.md for this round\n", encoding="utf-8")
    rows = pp.internal_artifact_rows(tmp)
    check("a .py comment naming pipeline artifacts is a row",
          [r for r in rows if r.get("file") == "code/analysis.py"], str(rows)[:300])


def test_counting_provenance_and_default():
    print("\n== C74/C75: counting default and shipped provenance ==")
    prof = pp.load_venue_profile("generic")
    src = ((prof.data.get("counting") or {}).get("main_text") or {}).get("source")
    check("the shipped top-level counting.source is carried through", bool(src), repr(src))
    check("a profile with no counting block counts every section",
          pp._clean_counting(None, "counting", []) is None)


def test_cover_total_max_against_min():
    print("\n== C76: total_max below a min-only cover-letter range is refused ==")
    problems = []
    pp._clean_length_limits(
        {"cover_letter": {"min": 300, "max": None, "total_max": 200}},
        "length_limits", problems)
    check("the impossible range is reported",
          any("total_max" in p and "min" in p for p in problems), str(problems))


def test_count_cell_is_a_finite_integer():
    print("\n== C78/C85: PKG-15 counts are finite positive integers ==")
    check("9.9 is refused", _raises_value(pp._pkg15_count_cell, "9.9"))
    check("1e999 is refused", _raises_value(pp._pkg15_count_cell, "1e999"))
    check("9 is accepted", pp._pkg15_count_cell("9") == 9)


def _raises_value(fn, value):
    try:
        fn(value)
    except ValueError:
        return True
    return False


def test_pkg14_scan_is_not_truncated():
    print("\n== C80: the prior-decision scan reads past 200,000 chars ==")
    src = (WS / "paper_pipeline_parts" / "p12_conflicts_decide.py").read_text(encoding="utf-8")
    check("the 200,000-character truncation is gone",
          "PRIOR_DECISION_ID_RE.finditer(text[:200000])" not in src)


def test_replicate_headers_are_not_near_misses():
    print("\n== C81: sample1/sample2 are replicates, not a typo ==")
    check("replicate labels are exempt", pp._replicate_label_pair("sample1", "sample2") is True)
    check("a real one-character typo is not exempt",
          pp._replicate_label_pair("concentration", "concentraton") is False)


def test_work_scratch_is_not_a_duplicate_document():
    print("\n== C82: `work/` scratch is not a submitted duplicate ==")
    tmp = scratch("c82_")
    (tmp / "mainText.docx").write_bytes(b"PK")
    (tmp / "work").mkdir()
    (tmp / "work" / "mainText.docx").write_bytes(b"PK")
    rows = pp.duplicate_submission_role_rows(tmp)
    check("no PKG-26 row for work/ scratch", rows == [], str(rows)[:240])


def test_judge_conflict_counts_guard():
    print("\n== C86: a malformed counts value renders instead of crashing ==")
    text = pp.judge_conflicts_markdown({"round": 1, "conflicts": [], "counts": ["x"]})
    check("the report renders", "Judge-conflict" in text, text[:120])


def test_docx_is_readable_requires_opc_parts():
    print("\n== C06: a bare word/document.xml zip is not a DOCX ==")
    tmp = scratch("c06_")
    f = tmp / "fake.docx"
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("word/document.xml", '<w:document xmlns:w="x"/>')
    ok, detail = pp.docx_is_readable(f)
    check("the one-entry zip is refused", ok is False, detail)


def test_gzipped_table_is_read():
    print("\n== C13: .tsv.gz data tables are scanned ==")
    tmp = scratch("c13_")
    with gzip.open(tmp / "data.tsv.gz", "wt", encoding="utf-8") as fh:
        fh.write("value\tunit\n12\tmg\n")
    texts = pp.data_table_texts([(tmp, "", ())])
    check("the gz table is read", any("12" in t for _n, t in texts), str(texts)[:200])
    # A corrupt deflate block raises zlib.error, which the original gzip branch
    # did not catch; the scan must skip the bad table and keep the good one.
    (tmp / "corrupt.tsv.gz").write_bytes(
        bytes.fromhex("1f8b08000000000000ff") + b"\x07" + b"\x00" * 64)
    texts = pp.data_table_texts([(tmp, "", ())])
    check("a corrupt gz table is skipped, not fatal",
          any("12" in t for _n, t in texts), str(texts)[:200])
    check("the readable gz table is still returned",
          any("12" in t for _n, t in texts), str(texts)[:200])


def test_unicode_minus_identity():
    print("\n== C14: U+2212 and ASCII minus are the same seed identity ==")
    check("both spellings normalise alike",
          pp._seed_cell("\u22120.07") == pp._seed_cell("-0.07"),
          f"{pp._seed_cell(chr(0x2212) + '0.07')!r} vs {pp._seed_cell('-0.07')!r}")


def test_resume_timeout_honours_the_caller():
    print("\n== C47: a caller-provided continuation timeout is not capped ==")
    check("172800 stays 172800", pp.resume_timeout(172800) == 172800)
    check("no timeout uses the documented fallback",
          pp.resume_timeout(None) == pp.RESUME_TIMEOUT_MAX)


def test_concern_repair_rejects_corrected_rejection():
    print("\n== C72: a rejected row cannot be recorded as corrected ==")
    sb = scratch("c72_")
    (sb / "concern_repair").mkdir()
    orig = [{"id": "R1-1", "source": "a", "text": "t"}]
    audit = {"rows": [{"id": "R1-1", "verdict": "defective", "defects": [
        {"type": "wrong", "wrong": "a", "correct": "b"}]}]}
    ledger = {"rows": [{"id": "R1-1", "audit_verdict": "defective",
                        "verdict": "rejected", "action": "corrected",
                        "reason": "checked the source and rejected it",
                        "evidence": "e"}],
              "counts": {"input": 1, "kept": 0, "corrected": 1, "merged": 0,
                         "dropped": 0, "rejected": 1}}
    (sb / "concern_repair" / "REPAIR_LEDGER.json").write_text(
        json.dumps(ledger), encoding="utf-8")
    errs = pp.concern_repair_ledger_problems(sb, audit, orig, orig)
    check("the contradiction is reported",
          any("rejected audit row cannot also be corrected" in e for e in errs), str(errs))


def test_concern_merge_keeps_the_dropped_source():
    print("\n== C67: a merge carries the duplicate's source into the survivor ==")
    sb = scratch("c67_")
    (sb / "concern_repair").mkdir()
    orig = [{"id": "R1-1", "source": "reviewer1.txt"},
            {"id": "R1-2", "source": "reviewer2.txt"}]
    new = [{"id": "R1-2", "source": "reviewer2.txt"}]
    audit = {"rows": [
        {"id": "R1-1", "verdict": "defective",
         "defects": [{"type": "duplicate", "wrong": "x", "correct": "R1-2"}]},
        {"id": "R1-2", "verdict": "confirmed", "defects": []}]}
    ledger = {"rows": [
        {"id": "R1-1", "audit_verdict": "defective", "verdict": "confirmed",
         "action": "merged", "reason": "duplicate of R1-2 and removed",
         "evidence": "e"},
        {"id": "R1-2", "audit_verdict": "confirmed", "verdict": "confirmed",
         "action": "kept", "reason": "no defect remains here at all",
         "evidence": "e"}],
        "counts": {"input": 2, "kept": 1, "corrected": 0, "merged": 1,
                   "dropped": 0, "rejected": 0}}
    (sb / "concern_repair" / "REPAIR_LEDGER.json").write_text(
        json.dumps(ledger), encoding="utf-8")
    errs = pp.concern_repair_ledger_problems(sb, audit, orig, new)
    check("the lost reviewer source is reported",
          any("does not carry the duplicate's source" in e for e in errs), str(errs))


def test_response_correction_binds_the_audited_span():
    print("\n== C66: a `corrected` row must apply the audit's replacement ==")
    sb = scratch("c66_")
    for d in ("response", "response_prerepair", "response_repair"):
        (sb / d).mkdir()
    (sb / "response" / "RESPONSE_TO_REVIEWERS.md").write_text(
        "# R\n## R1-1\n**Response:** unrelated\n", encoding="utf-8")
    (sb / "response_prerepair" / "RESPONSE_TO_REVIEWERS.md").write_text(
        "# R\n## R1-1\n**Response:** old\n", encoding="utf-8")
    (sb / "response" / "response_map.json").write_text(
        json.dumps({"rows": [{"id": "R1-1", "response": "unrelated"}]}), encoding="utf-8")
    (sb / "response_prerepair" / "response_map.json").write_text(
        json.dumps({"rows": [{"id": "R1-1", "response": "old"}]}), encoding="utf-8")
    audit = {"rows": [{"id": "R1-1", "verdict": "defective", "defects": [
        {"type": "unsupported-claim", "wrong": "old",
         "correct": "brand new sentence"}]}]}
    ledger = {"rows": [{"id": "R1-1", "audit_verdict": "defective",
                        "verdict": "confirmed", "action": "corrected",
                        "reason": "the corrected sentence is in the letter",
                        "evidence": "e"}],
              "counts": {"input": 1, "kept": 0, "corrected": 1, "rejected": 0}}
    (sb / "response_repair" / "REPAIR_LEDGER.json").write_text(
        json.dumps(ledger), encoding="utf-8")
    errs = pp.response_repair_ledger_problems(sb, audit, {"R1-1"})
    check("the unapplied replacement is reported",
          any("is not present in the repaired response" in e for e in errs), str(errs))
    # A byte-identical "correction" is a no-op.
    (sb / "response" / "RESPONSE_TO_REVIEWERS.md").write_text(
        "# R\n## R1-1\n**Response:** old\n", encoding="utf-8")
    (sb / "response" / "response_map.json").write_text(
        json.dumps({"rows": [{"id": "R1-1", "response": "old"}]}), encoding="utf-8")
    problems = pp.response_repair_scope_problems(sb, ledger["rows"])
    check("a no-op correction is reported",
          any("byte-identical" in p for p in problems), str(problems))


def test_pkg15_count_cell():
    print("\n== C78/C85: the PKG-15 count parser (again, direct) ==")
    check("'9.9' is refused", _raises_value(pp._pkg15_count_cell, "9.9"))
    check("'1e999' is refused", _raises_value(pp._pkg15_count_cell, "1e999"))


def main() -> int:
    test_copy_into_restores_readonly_parent()
    test_malformed_lock_is_reclaimed()
    test_docstring_has_no_syntax_warning()
    test_latex_support_files_survive_the_judge_view()
    test_defect_basis_is_not_a_rubber_stamp()
    test_display_label_lists_are_not_facts()
    test_l_locator_is_accepted()
    test_writability_probe_does_not_follow_a_symlink()
    test_review_audit_alias()
    test_feedback_path_stays_in_root()
    test_content_edit_switch_fails_closed()
    test_submit_code_typo_is_an_error()
    test_decimal_mask_with_leading_zero()
    test_code_text_is_scanned_by_pkg1()
    test_counting_provenance_and_default()
    test_cover_total_max_against_min()
    test_count_cell_is_a_finite_integer()
    test_pkg14_scan_is_not_truncated()
    test_replicate_headers_are_not_near_misses()
    test_work_scratch_is_not_a_duplicate_document()
    test_judge_conflict_counts_guard()
    test_docx_is_readable_requires_opc_parts()
    test_gzipped_table_is_read()
    test_unicode_minus_identity()
    test_resume_timeout_honours_the_caller()
    test_concern_repair_rejects_corrected_rejection()
    test_concern_merge_keeps_the_dropped_source()
    test_response_correction_binds_the_audited_span()
    test_pkg15_count_cell()
    print()
    if FAILS:
        print(f"{len(FAILS)} CHECK(S) FAILED: {', '.join(FAILS)}")
        return 1
    print("ALL FIX-BUGS WAVE-1 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
