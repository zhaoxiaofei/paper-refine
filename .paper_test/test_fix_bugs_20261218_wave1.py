#!/usr/bin/env python3
"""Regression checks for the 2026-12-18 fix-bugs wave 1 candidates.

Covers the 25 verified findings from the 2026-12-18 verify-findings set:
F01 F02 F03 F04 F05 F06 F07 F09 F10 F11 F12 F15 F16 F18 F19 F20 F22 F24
F26 F28 F29 F31 F35 F36 F40.

Run:  conda run -n paper-refine-test python \
          .paper_test/test_fix_bugs_20261218_wave1.py
"""
from __future__ import annotations

import importlib.util
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(WS / "agent-common"))
sys.path.insert(0, str(WS))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("fixbugs_20261218_pp", WS / "paper_refine_pipeline.py")
fmt = _load("fixbugs_20261218_fmt", WS / "paper_docx_format.py")

FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix):
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


# ------------------------------------------------------------------ F01
def test_f01_fingerprint_deterministic():
    print("\n== F01: judge-conflict fingerprint is deterministic ==")
    vals = set()
    for seed in ("0", "1", "2"):
        env = dict(os.environ, PYTHONHASHSEED=seed, PYTHONDONTWRITEBYTECODE="1")
        r = subprocess.run(
            [sys.executable, "-c",
             "import paper_refine_pipeline as p; print(p._judge_conflict_rules_fingerprint())"],
            cwd=str(WS), env=env, capture_output=True, text=True)
        check(f"F01 fingerprint under PYTHONHASHSEED={seed}",
              r.returncode == 0 and len(r.stdout.strip()) == 64,
              (r.stdout + r.stderr)[-200:])
        vals.add(r.stdout.strip())
    check("F01 fingerprint identical across hash seeds", len(vals) == 1, str(vals))


# ------------------------------------------------------------------ F02
def test_f02_one_judge_with_conflicts():
    print("\n== F02: one-judge markdown still reports detected conflicts ==")
    data = {"round": 1, "generated": "now", "judges_per_version": 1,
            "conflicts": [{"id": "C1", "kind": "direction_conflict", "severity": "major",
                           "member": "a", "opponent": "b", "summary": "s"}],
            "counts": {"total": 1, "blocker": 0, "major": 1, "minor": 0}}
    md = pp.judge_conflicts_markdown(data)
    header = md.splitlines()[2]
    check("F02 no NOT APPLICABLE claim when a conflict exists",
          "NOT APPLICABLE" not in header and "1 conflict(s) flagged" in header, header)
    zero = dict(data, conflicts=[],
                counts={"total": 0, "blocker": 0, "major": 0, "minor": 0})
    zero_md = pp.judge_conflicts_markdown(zero)
    check("F02 zero-conflict one-judge round reports zero conflicts, not NOT APPLICABLE",
          "NOT APPLICABLE" not in zero_md
          and "zero conflicts detected" in zero_md.lower()
          and "directed comparison pairs" in zero_md,
          zero_md[:240])


# ------------------------------------------------------------------ F03
def test_f03_guided_review_gap():
    print("\n== F03: both reviews off uses the both-off gap ==")
    ctx_off = SimpleNamespace(cfg={"cold_start_review": "off"})
    ctx_on = SimpleNamespace(cfg={"cold_start_review": "on"})
    check("F03 both reviews off selects BOTH_REVIEWS_OFF_GAP",
          pp.certification_guided_review_gap(ctx_off) == pp.BOTH_REVIEWS_OFF_GAP)
    check("F03 cold-start on selects GUIDED_REVIEW_GAP",
          pp.certification_guided_review_gap(ctx_on) == pp.GUIDED_REVIEW_GAP)


# ------------------------------------------------------------------ F04/F36
def test_f04_backfill_present_code_and_f36_filters():
    print("\n== F04/F36: backfill does not duplicate present code; candidate filters ==")
    root = scratch("fb_f04_")
    sb = root / "sb"
    (sb / "base" / "code" / "out").mkdir(parents=True)
    (sb / "base" / "figures").mkdir()
    (sb / "base" / "code" / "out" / "figS3.png").write_bytes(b"DATA")
    (sb / "base" / "figures" / "FigureS3.png").write_bytes(b"DATA")
    (sb / "integrated" / "code" / "out").mkdir(parents=True)
    (sb / "integrated" / "figures").mkdir()
    (sb / "integrated" / "code" / "out" / "figS3.png").write_bytes(b"DATA")
    (sb / "integrated" / "figures" / "FigureS3.png").write_bytes(b"DATA")
    # F36 + nested work F15: bookkeeping, non-shippable and nested work are not candidates
    (sb / "integrated" / "MANUAL_TODO.csv").write_text("x", encoding="utf-8")
    (sb / "integrated" / "junk.pyc").write_bytes(b"x")
    (sb / "integrated" / "supp" / "work").mkdir(parents=True)
    (sb / "integrated" / "supp" / "work" / "scratch.docx").write_bytes(b"x")
    (sb / "integrated" / "keep.docx").write_bytes(b"y")

    class Ctx:
        def sandbox_of(self, rec):
            return sb

    warns = []
    info = pp.backfill_missing_files(
        Ctx(), {"kind": "integrate"},
        [(sb / "base", "", pp.CORPUS_EXCLUDE_TOP)], warns)
    check("F04 a present package code/ file is not restored",
          info["restored"] == [], str(info["restored"]))
    check("F04 a present package code/ file is not reported survived-under-other-name",
          info["survived_under_other_name"] == [], str(info["survived_under_other_name"]))
    check("F04 no stray sandbox code/ duplicate is written",
          not (sb / "code" / "out" / "figS3.png").exists())
    keys = [k for k, _p in pp._candidate_corpus_files(sb, "integrated")]
    check("F36 candidate scan excludes bookkeeping and non-shippable files",
          "MANUAL_TODO.csv" not in keys and "junk.pyc" not in keys, str(keys))
    check("F15 candidate scan excludes nested work/ scratch",
          "supp/work/scratch.docx" not in keys and "keep.docx" in keys, str(keys))


# ------------------------------------------------------------------ F05
def test_f05_duplicate_pkg2_readiness_row():
    print("\n== F05: duplicate PKG-2 coverage gap is deduplicated ==")
    pkg = scratch("fb_f05_")
    row = {"rule": "PKG-2", "file": "x.pdf", "detail": "d", "coverage_gap": True}
    fc = {"path": str(pkg), "files": 0, "hygiene": {
        "removed_dangling_references": {"remaining": [dict(row)]},
        "non_submitted_references": [dict(row)]}}
    r = pp.package_readiness(fc, {}, author_to_complete="off")
    rows = [f for f in r["findings"] if f.get("rule") == "PKG-2"]
    check("F05 identical PKG-2 coverage-gap row appears once", len(rows) == 1, str(rows))


# ------------------------------------------------------------------ F06
def test_f06_tool_token_stopwords():
    print("\n== F06: prose nouns are not extracted as software tools ==")
    toks = pp._tool_tokens(
        "Versions are recorded in the frozen environment files and installation "
        "scripts at https://example.org")
    check("F06 'installation' is not a tool token", "installation" not in toks, str(toks))
    toks2 = pp._tool_tokens("We used bedtools 2.31.1, samtools 1.17 and STAR 2.7.5c.")
    check("F06 real tools are still detected",
          {"bedtools", "samtools", "STAR"} <= toks2, str(toks2))


# ------------------------------------------------------------------ F07/F10
def test_f07_f10_table_parse_and_csv_dedup():
    print("\n== F07/F10: blank-line table row and distinct rows sharing a finding ==")
    d = scratch("fb_f07_")
    p = d / "README-AUTHOR-TO-COMPLETE.md"
    p.write_text(
        "| TODO item ID | importance | author action | description |\n"
        "|---|---|---|---|\n"
        "| T-001 | major | MANUALLY DO/DO_NOT correct without any LLMs-recommended "
        "corrections | Current F-001 -- first |\n"
        "\n"
        "| T-002 | minor | CONFIRM/REJECT correction made by LLMs | F-001 -- distinct "
        "applied row |\n",
        encoding="utf-8")
    rows, problems = pp.manual_todo_rows_from_text(p.read_text(encoding="utf-8"))
    check("F07 row after a blank line inside a table is parsed",
          len(rows) == 2 and any(r["id"] == "T-002" for r in rows) and not problems,
          f"{rows} {problems}")
    check("F07 count_manual_steps counts the row after a blank line",
          pp.count_manual_steps(p) == 2, str(pp.count_manual_steps(p)))
    csv_rows = pp.manual_todo_csv_rows(rows, {})
    check("F10 distinct rows sharing a finding id are both kept",
          len(csv_rows) == 2, json.dumps(csv_rows))
    dup = pp.manual_todo_csv_rows(
        [{"TODO item ID": "T-001", "author_action": "X", "description": "same desc"},
         {"TODO item ID": "T-002", "author_action": "X", "description": "same desc"}])
    check("F10 truly identical rows are deduplicated", len(dup) == 1, json.dumps(dup))


# ------------------------------------------------------------------ F09
def test_f09_manual_steps_consistency():
    print("\n== F09: delivered manual steps header/table/CSV agree ==")
    root = scratch("fb_f09_")
    rew = root / "runs" / "r1_wstruct1" / "rewritten"
    rew.mkdir(parents=True)
    csvp = rew / "MANUAL_TODO.csv"
    csvp.write_text(
        "TODO item ID,importance,author_action,description\n"
        "T-001,major,MANUALLY DO/DO_NOT correct without any LLMs-recommended corrections,Current F-001 -- first\n"
        "T-002,minor,CONFIRM/REJECT correction made by LLMs,F-001 -- distinct applied row\n"
        "T-003,minor,MANUALLY DO/DO_NOT correct without any LLMs-recommended corrections,Current F-002 -- third\n",
        encoding="utf-8")
    oi = {
        "run": "r1_wstruct1", "kind": "rewrite",
        "manual_steps_text": (
            "# Manual steps — prose detail (r1_wstruct1)\n\n"
            "This file carries longer-form context only, and deliberately has no table "
            "and no TODO item identifiers.\n"),
        "manual_steps_items": 0,
        "manual_todo_csv": "runs/r1_wstruct1/rewritten/MANUAL_TODO.csv",
        "items": [], "discarded": [],
    }
    ctx = SimpleNamespace(root=root)
    res = pp.write_open_items_sibling(ctx, oi, {})
    steps_text = (root / "corpus.manual_steps.md").read_text(encoding="utf-8")
    table_rows = sum(1 for ln in steps_text.splitlines() if ln.startswith("| T-"))
    header_m = [ln for ln in steps_text.splitlines()
                if ln.startswith("Classified TODO row(s):")]
    check("F09 header classified count equals the rendered table rows",
          header_m and f"Classified TODO row(s): {table_rows}" in header_m[0],
          f"header={header_m} table={table_rows}")
    csv_path = root / "corpus.manual_todo.csv"
    with open(csv_path, encoding="utf-8", newline="") as f:
        csv_n = max(0, len(list(csv.reader(f))) - 1)
    check("F09 table row count equals the delivered CSV rows",
          table_rows == res.get("items") == csv_n,
          f"table={table_rows} res={res} csv={csv_n}")
    check("F09 prose no longer claims the file has no table",
          "has no table" not in steps_text, steps_text[:400])


# ------------------------------------------------------------------ F11
def test_f11_anonymity_distinct_files():
    print("\n== F11: anonymity note counts distinct files, not view entries ==")
    gaps = {f"view{i}": ["file.pdf: PDF metadata could not be safely anonymized; "
                         "omitted from the judge view"] for i in range(41)}
    note = pp.anonymity_gap_summary(gaps)
    check("F11 one distinct file is reported, not 41 files",
          "1 distinct file(s)" in note and "41 view omission(s)" in note, note)


# ------------------------------------------------------------------ F12
def test_f12_handoff_readme_copied_when_ledger_empty():
    print("\n== F12: stage checklist is copied even with an empty ledger ==")
    root = scratch("fb_f12_")
    stage = root / "pkg" / "README-AUTHOR-TO-COMPLETE.md"
    stage.parent.mkdir(parents=True)
    stage.write_text(
        "| TODO item ID | importance | author action | description |\n"
        "|---|---|---|---|\n"
        "| T-001 | major | MANUALLY DO/DO_NOT correct without any LLMs-recommended "
        "corrections | Current F-001 -- x |\n", encoding="utf-8")
    target = root / "corpus.author_to_complete.md"
    res = pp.write_published_handoff_readme(
        root, {"items": []}, {"items": []}, target_path=target, existing_from=stage)
    check("F12 sibling checklist is created from existing_from",
          target.is_file() and "T-001" in target.read_text(encoding="utf-8")
          and res.get("path") == target.name, str(res))


# ------------------------------------------------------------------ F15
def test_f15_work_exclusion_any_depth():
    print("\n== F15: work/ scratch exclusion applies at any depth ==")
    check("F15 _submitted_prose_rel excludes supp/work/",
          pp._submitted_prose_rel("supp/work/scratch.md", lambda r: True) is False)
    check("F15 _submitted_prose_rel keeps a normal submitted file",
          pp._submitted_prose_rel("supp/notes.md", lambda r: True) is True)


# ------------------------------------------------------------------ F16/F18/F19/F22/F26/F28/F29/F31
def test_documentation_contracts():
    print("\n== Docs: F16 F18 F19 F22 F26 F28 F29 F31 ==")
    pol = (WS / "docs/agent-policy/evidence-and-selection.md").read_text(encoding="utf-8")
    readme = (WS / "README.md").read_text(encoding="utf-8")
    agents = (WS / "AGENTS.md").read_text(encoding="utf-8")
    roles = (WS / "docs/agent-policy/roles-and-audits.md").read_text(encoding="utf-8")
    todo = (WS / "TODO-ITEMS-TO-BE-MANUALLY-COMPLETED-BY-AUTHORS.md").read_text(
        encoding="utf-8")
    check("F16 policy Rule 6 describes the median-first raw-burden key",
          "median descending" in pol and "raw severity burden" in pol
          and "v2 pairwise `defects@k`" not in pol)
    check("F16 README describes the median-first key",
          "median descending" in readme and "raw severity burden" in readme
          and "v2 pairwise `defects@k` comparator" not in readme)
    check("F18 Rule 1C documents the operation=style exception",
          'operation: "style"' in roles and "style-bearing" in roles)
    check("F19 CLI usage no longer claims a built-in venue default",
          "default: nature-biotechnology" not in pp.USAGE_EXAMPLES
          and "no built-in default" in pp.USAGE_EXAMPLES)
    check("F22 TODO doc names the current XML guideline file and raw-data/",
          "`README-AUTHOR-PROVIDED-INSTRUCTION.xml`" in todo
          and "`raw-data/`" in todo
          and "`README-AUTHOR-COMPLETED-REVISION-GUIDELINE.md`" in todo)
    for label, text in (("README", readme), ("AGENTS", agents), ("policy", pol)):
        check(f"F31 {label} lists all three legacy guideline aliases",
              all(n in text for n in ("README-AUTHOR-COMPLETED-REVISION-GUIDELINE.md",
                                      "README-REVISION-GUIDELINE.md",
                                      "PAPER-REFINE-GUIDELINE.md")))
    root = scratch("fb_dirreadme_")
    (root / "README-AUTHOR-COMPLETED-REVISION-GUIDELINE.md").write_text("x", encoding="utf-8")
    (root / "README-AUTHOR-TO-COMPLETE.md").write_text("- item\n", encoding="utf-8")
    dr = pp.directory_structure_readme_text(root)
    check("F26 directory README calls code/ working copy revision content, not READ-ONLY",
          "READ-ONLY analysis/revision code" not in dr
          and "working copy is revision content" in dr)
    check("F28 directory README names the accepted legacy guideline alias",
          "README-AUTHOR-COMPLETED-REVISION-GUIDELINE.md" in dr)
    check("F29 directory README has a special entry for README-AUTHOR-TO-COMPLETE.md",
          "| `README-AUTHOR-TO-COMPLETE.md` | present |" in dr, dr[-800:])


# ------------------------------------------------------------------ F20
def test_f20_clean_version_counts():
    print("\n== F20: clean version counts judged payload and bookkeeping separately ==")
    pkg = scratch("fb_f20_")
    (pkg / "a.txt").write_text("a", encoding="utf-8")
    (pkg / "b.txt").write_text("b", encoding="utf-8")
    (pkg / "README-DIRECTORY-STRUCTURE.md").write_text("r", encoding="utf-8")
    judged, book, total = pp._final_clean_file_counts({"path": str(pkg), "files": 2})
    check("F20 counts judged files separately from the directory total",
          (judged, book, total) == (2, 1, 3), str((judged, book, total)))


# ------------------------------------------------------------------ F24
def test_f24_format_note_marks_truncation():
    print("\n== F24: format summary marks truncated rule breakdown ==")
    info = {"rows": [{"severity": "high"}] * 36, "high": 2, "medium": 19, "low": 15,
            "by_rule": {f"R{i}": i for i in range(1, 16)}}
    note = fmt.format_note(info)
    check("F24 truncation is marked with the remaining code count",
          "more rule code" in note and "R15 x15" in note, note)


# ------------------------------------------------------------------ F35
def test_f35_handoff_readme_items_ignores_prose_bullets():
    print("\n== F35: AUTH-2 in-package count uses the classified table ==")
    d = scratch("fb_f35_")
    (d / "README-AUTHOR-TO-COMPLETE.md").write_text(
        "| TODO item ID | importance | author action | description |\n"
        "|---|---|---|---|\n"
        "| T-001 | major | MANUALLY DO/DO_NOT correct without any LLMs-recommended "
        "corrections | Current F-001 -- x |\n\n"
        "- Detail note bullet one\n- Detail note bullet two\n", encoding="utf-8")
    items = pp._handoff_readme_items({"path": str(d)})
    check("F35 only the classified table row is counted",
          items.get("README-AUTHOR-TO-COMPLETE.md") == 1, str(items))


# ------------------------------------------------------------------ F40
def test_f40_handoff_csv_problem_surfaced():
    print("\n== F40: stale handoff CSV is surfaced in readiness ==")
    pkg = scratch("fb_f40_")
    problem = ("the author checklist carries no classified TODO table; the existing "
               "sibling CSV was kept unchanged")
    fc = {"path": str(pkg), "files": 0, "hygiene": {
        "handoff_todo_csv": {"path": None, "rows": 0, "problems": [problem]}}}
    r = pp.package_readiness(fc, {}, author_to_complete="readme")
    hits = [f for f in r["findings"]
            if f.get("rule") == "AUTH-3" and "could not be refreshed" in str(f.get("detail"))]
    check("F40 handoff_todo_csv problem reaches readiness.findings",
          len(hits) == 1 and problem in hits[0]["detail"], str(r["findings"]))
    # Missing sibling checklist while the package/open items carry author work
    (pkg / "README-AUTHOR-TO-COMPLETE.md").write_text("- item\n", encoding="utf-8")
    fc2 = {"path": str(pkg), "files": 0, "hygiene": {}}
    r2 = pp.package_readiness(fc2, {}, author_to_complete="readme")
    check("F40 missing delivered checklist sibling is a readiness finding",
          any(f.get("rule") == "AUTH-3" and "did not create" in str(f.get("detail"))
              for f in r2["findings"]), str(r2["findings"]))


def main() -> int:
    for fn in (test_f01_fingerprint_deterministic, test_f02_one_judge_with_conflicts,
               test_f03_guided_review_gap, test_f04_backfill_present_code_and_f36_filters,
               test_f05_duplicate_pkg2_readiness_row, test_f06_tool_token_stopwords,
               test_f07_f10_table_parse_and_csv_dedup, test_f09_manual_steps_consistency,
               test_f11_anonymity_distinct_files,
               test_f12_handoff_readme_copied_when_ledger_empty,
               test_f15_work_exclusion_any_depth, test_documentation_contracts,
               test_f20_clean_version_counts, test_f24_format_note_marks_truncation,
               test_f35_handoff_readme_items_ignores_prose_bullets,
               test_f40_handoff_csv_problem_surfaced):
        try:
            fn()
        except Exception as exc:                                # noqa: BLE001
            check(f"{fn.__name__} raised", False, f"{type(exc).__name__}: {exc}")
    for d in TMPDIRS:
        shutil.rmtree(d, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} CHECK(S) FAILED: {', '.join(FAILS)}")
        return 1
    print("\nALL 2026-12-18 WAVE 1 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
