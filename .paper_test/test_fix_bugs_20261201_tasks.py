#!/usr/bin/env python3
"""Regression checks for the 2026-12-01 follow-up task set.

  T01 the non-linear (`nested`) repair chain is removed, not merely unused
  T02 `raw_data/PAPER-REFINE-GUIDELINE.md` is parsed and applied (manual
      overrides: tolerate one bug/check, ignore a class such as conflict of
      interest), with unknown lines recorded instead of swallowed
  T03 the DELIVERED manual TODO CSV is five columns in EVERY
      author_to_complete mode, not only `readme`
  T04 an un-anonymizable PDF is a REGENERATION target when its editable source
      is in the view; the judge prompt tells the judge to re-render it
  T05 Table S3's 0.027 n=9 rows are not a floor violation (the raw-data
      recomputation is the authority, not m * 2/2^n)

Run:  python3 .paper_test/test_fix_bugs_20261201_tasks.py
"""
from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
FAILS = []


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("paper_tasks_20261201", WS / "paper_pipeline.py")
fmt = _load("paper_fmt_tasks_20261201", WS / "paper_docx_format.py")


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix))


class _Ctx:
    def __init__(self, root: Path):
        self.root = root
        self.pristine = root


# ---------------------------------------------------------------------------
# T01 -- nested is gone
# ---------------------------------------------------------------------------
def test_t01_nested_removed():
    check("T01 `linear` is the only accepted revision-chain mode",
          pp.REVISION_CHAIN_MODES == ("linear",), str(pp.REVISION_CHAIN_MODES))
    check("T01 the nested executor was deleted",
          not hasattr(pp, "run_revision_chain"))
    try:
        pp.revision_chain_of(SimpleNamespace(cfg={"revision_chain": "nested"}))
        raised = False
    except SystemExit:
        raised = True
    check("T01 a config that still records `nested` is refused at startup", raised)
    check("T01 the default config is the linear chain",
          pp.revision_chain_of(SimpleNamespace(cfg={})) == "linear")


# ---------------------------------------------------------------------------
# T02 -- the manual-override file
# ---------------------------------------------------------------------------
def test_t02_guideline_overrides():
    root = scratch("t02_")
    (root / pp.PAPER_REFINE_GUIDELINE_NAME).write_text(
        "# manual overrides\n"
        "- ignore: F-002\n"
        "- tolerate: FMT-ST1 the style gate is advisory for this venue\n"
        "- ignore: conflict-of-interest\n"
        "- ignore: F-003\n"
        "this line is not a directive\n", encoding="utf-8")
    ctx = _Ctx(root)
    gl = pp.load_paper_refine_guideline(ctx)
    check("T02 the guideline at the source root is found and parsed",
          gl["found"] and gl["path"].endswith(pp.PAPER_REFINE_GUIDELINE_NAME),
          str(gl.get("path")))
    check("T02 every valid directive is kept (and only the bad line is refused)",
          [d["target"] for d in gl["directives"]]
          == ["F-002", "FMT-ST1", "conflict-of-interest", "F-003"],
          str(gl["directives"]))
    check("T02 a malformed line is a RECORDED problem, never a silent no-op",
          len(gl["problems"]) == 1 and "not a directive" in gl["problems"][0],
          str(gl["problems"]))

    residuals = {
        "gating": ["F-002 p-value mismatch", "FMT-ST1 formatting", "PKG-1 broken"],
        "advisory": ["conflict of interest among proposed reviewers"],
        "items": ["F-002 p-value mismatch", "FMT-ST1 formatting", "PKG-1 broken",
                  "conflict of interest among proposed reviewers"],
    }
    out = pp.apply_guideline_to_residuals(ctx, residuals)
    check("T02 `ignore` removes a gated residual; `tolerate` makes it advisory",
          out["gating"] == ["PKG-1 broken"]
          and "FMT-ST1 formatting" in out["advisory"], str(out))
    check("T02 the conflict-of-interest class is ignored",
          not any("conflict of interest" in x for x in out["items"]), str(out["items"]))
    check("T02 every applied override is recorded",
          {a["target"] for a in out["guideline_overrides"]}
          == {"F-002", "FMT-ST1", "conflict-of-interest"}, str(out["guideline_overrides"]))

    readiness = {"findings": [
        {"rule": "FMT-ST1", "document": "-", "detail": "p floor"},
        {"rule": "PKG-1", "document": "a.tex", "detail": "broken ref"},
    ]}
    rd = pp.apply_guideline_to_readiness(ctx, readiness)
    check("T02 `tolerate` makes a readiness finding advisory, not gone",
          len(rd["findings"]) == 2 and rd["findings"][0]["advisory"] is True
          and rd["findings"][1].get("advisory") is not True, str(rd))
    only = pp.apply_guideline_to_readiness(
        ctx, {"findings": [{"rule": "FMT-ST1", "document": "-", "detail": "p floor"}]})
    check("T02 tolerating the only blocker flips submission_ready back on",
          only["submission_ready"] is True and only["blocking_findings"] == 0, str(only))
    ctx.state = {}
    gate = pp.apply_guideline_to_gate_problems(
        ctx, ["F-002 is unaddressed", "PKG-1 is a blocker"])
    check("T02 a tolerated/ignored target stops gating (no re-gating marker)",
          gate == ["PKG-1 is a blocker"], str(gate))
    check("T02 the applied gate override is recorded, not turned into a blocker",
          ctx.state.get("guideline_gate_overrides")
          and ctx.state["guideline_gate_overrides"][0]["target"] == "F-002",
          str(ctx.state.get("guideline_gate_overrides")))


# ---------------------------------------------------------------------------
# T03 -- five-column delivered CSV in every mode
# ---------------------------------------------------------------------------
def test_t03_delivered_csv_columns_all_modes():
    root = scratch("t03_")
    ctx = _Ctx(root)
    for mode in ("document", "off", "readme"):
        oi = {
            "run": "r1_a2_revise", "kind": "revise", "items": [],
            "manual_steps_items": 1,
            "manual_steps_text": (
                "# Open items\n\n| TODO item ID | importance | author action | "
                "description |\n|---|---|---|---|\n"
                "| T-001 | major | MANUALLY DO/DO_NOT correct with LLMs-recommended "
                "corrections provided | Fix the caption (F-001) |\n"),
            "manual_todo_csv": None,
        }
        findings = {"F-001": {"severity": "Critical", "location": "main.tex / caption"}}
        res = pp.write_open_items_sibling(ctx, oi, findings=findings)
        csv_path = root / pp.FINAL_CLEAN_TODO_CSV_NAME
        header = csv_path.read_text(encoding="utf-8").splitlines()[0].split(",")
        row = csv_path.read_text(encoding="utf-8").splitlines()[1].split(",")
        check(f"T03 {mode}: the delivered CSV has the five documented columns",
              header == list(pp.MANUAL_TODO_CSV_COLUMNS)
              and "severity" in header and "scope" in header,
              str(header))
        check(f"T03 {mode}: the row carries severity+scope and the item survives",
              res.get("todo_csv") and len(row) == 5
              and row[1] == "critical" and row[2] == "manuscript-wording",
              str(row))


# ---------------------------------------------------------------------------
# T04 -- un-anonymizable PDFs: judge-side regeneration
# ---------------------------------------------------------------------------
def test_t04_pdf_regeneration():
    tmp = scratch("t04_")
    pdf = tmp / "paper.pdf"
    pdf.write_bytes(b"%PDF-1.4\n1 0 obj<<>>endobj\n")
    tex = tmp / "paper.tex"
    tex.write_text("\\documentclass{article}\n", encoding="utf-8")
    files = [("d01/paper.pdf", pdf), ("d01/paper.tex", tex)]
    omitted = {"d01/paper.pdf": ["no uncompressed PDF /Info dictionary found"]}
    regen = pp._pdf_regeneration_sources(files, omitted)
    check("T04 a PDF with its editable source is a regeneration target",
          regen == {"d01/paper.pdf": "d01/paper.tex"}, str(regen))
    check("T04 a PDF with no source stays an ordinary named gap",
          pp._pdf_regeneration_sources(
              [("d01/paper.pdf", pdf), ("d01/other.tex", tex)],
              {"d01/paper.pdf": ["metadata could not be blanked"]}) == {}, "")
    block = pp.derived_outputs_rule()
    check("T04 the judge prompt tells the judge to REGENERATE the omitted PDF",
          "REGENERATE (render)" in block and "Never score the absence" in block,
          block[:200])
    packed = (b"%PDF-1.5\n1 0 obj<< /Type /ObjStm /N 1 >>stream\nx\nendstream\n"
              b"endobj\ntrailer<<>>\n%%EOF\n")
    out, notes = pp._sanitize_pdf_bytes(packed)
    check("T04 the compressed-metadata PDF is still reported un-anonymizable",
          out is not None and any("compressed/unparsable" in n for n in notes),
          str(notes))


# ---------------------------------------------------------------------------
# T05 -- Table S3 p-values: the raw-data floor is per row, not m * 2/2^n
# ---------------------------------------------------------------------------
def test_t05_table_s3_floor():
    caption = ("p is the two-sided Wilcoxon signed-rank test, Holm-Bonferroni-adjusted "
               "within the single pooled family of 19 tests")
    rows = [caption] + [
        f"Method {i} & 10 & 9 & \\textbf{{0.027}} & 1.00 & [1.00, 1.00] \\\\"
        for i in range(6)]
    check("T05 the raw-data-correct 0.027 n=9 rows are NOT a floor violation",
          fmt.stats_floor_rows(rows) == [], str(fmt.stats_floor_rows(rows)))
    bad = [caption] + [
        f"Method {i} & 10 & 9 & \\textbf{{0.001}} & 1.00 & [1.00, 1.00] \\\\"
        for i in range(6)]
    check("T05 an impossible p below 2/2^9 is still flagged",
          len(fmt.stats_floor_rows(bad)) == 6, str(fmt.stats_floor_rows(bad))[:200])


def test_t06_stats_reconciliation():
    """A stored p-value that disagrees with a source-table recomputation is a TODO.

    `raw_data/` stays authoritative for citation, but the pipeline re-derives
    the caption's exact Wilcoxon + single-pooled-family Holm and reports a
    mismatch to the authors instead of silently trusting the stored table.
    """
    root = scratch("t06_stats_")
    raw = root / "raw_data"
    (raw / "source_data").mkdir(parents=True)
    header = "dataset\tmethod\tmax_cn\tpct_within\tfailed\n"
    lines = [header]
    for i in range(1, 10):
        lines.append(f"d{i}\tginkgo|10\t10\t95\tFalse\n")
        for tool in ("chisel", "scyn", "secnv", "flcna", "hmmcopy"):
            lines.append(f"d{i}\t{tool}|10\t10\t80\tFalse\n")
    (raw / "source_data" / "units.tsv").write_text("".join(lines), encoding="utf-8")
    rows = "\n".join(
        f"{tool.title()} 2021 & 10 & 9 & \\textbf{{0.030}} & 1.00 & [1.00, 1.00] \\\\"
        for tool in ("chisel", "scyn", "secnv", "flcna", "hmmcopy"))
    (raw / "stats.tex").write_text(
        "\\caption{Pairwise comparison against the reference method (Ginkgo with per-segment CNs capped at 10): $p$ is the two-sided Wilcoxon signed-rank test, "
        "Holm--Bonferroni-adjusted within the single pooled family.}\n"
        "\\begin{tabular}{llrrrr}\n" + rows + "\n\\end{tabular}\n",
        encoding="utf-8")
    ctx = _Ctx(root)
    items = pp.stats_reconciliation_items(ctx, root)
    check("T06 a stored p that disagrees with the source-table recomputation is a TODO item",
          len(items) == 1 and items[0]["status"] == "manual-required"
          and items[0]["severity"] == "Major" and "chisel|10" in items[0]["evidence"]
          and "stored p=0.03" in items[0]["evidence"], str(items)[:600])
    check("T06 the item names the source table and the unedited raw_data",
          "source_data/units.tsv" in items[0]["evidence"]
          and "was not edited" in items[0]["evidence"], str(items[0]))
    todo = root / "README-AUTHOR-TO-COMPLETE.md"
    pp.write_published_handoff_readme(
        root, {"items": list(items)}, target_path=todo)
    todo_text = todo.read_text(encoding="utf-8") if todo.is_file() else ""
    check("T06 the disagreement reaches the author TODO markdown",
          "statistics recomputation" in todo_text
          and "stored p=0.03" in todo_text and "T-001" in todo_text,
          todo_text[:400])

    # A stored value that MATCHES the recomputation is not a TODO item.
    ok = scratch("t06_stats_ok_")
    (ok / "raw_data" / "source_data").mkdir(parents=True)
    (ok / "raw_data" / "source_data" / "units.tsv").write_text("".join(lines), encoding="utf-8")
    ok_rows = "\n".join(
        f"{tool.title()} 2021 & 10 & 9 & \\textbf{{0.0195}} & 1.00 & [1.00, 1.00] \\\\"
        for tool in ("chisel", "scyn", "secnv", "flcna", "hmmcopy"))
    (ok / "raw_data" / "stats.tex").write_text(
        "\\caption{Pairwise comparison against the reference method (Ginkgo with per-segment CNs capped at 10): $p$ is the two-sided Wilcoxon signed-rank test, "
        "Holm--Bonferroni-adjusted within the single pooled family.}\n"
        "\\begin{tabular}{llrrrr}\n" + ok_rows + "\n\\end{tabular}\n",
        encoding="utf-8")
    check("T06 an agreeing stored p is not reported",
          pp.stats_reconciliation_items(_Ctx(ok), ok) == [], "")


def main() -> int:
    test_t01_nested_removed()
    test_t06_stats_reconciliation()
    test_t02_guideline_overrides()
    test_t03_delivered_csv_columns_all_modes()
    test_t04_pdf_regeneration()
    test_t05_table_s3_floor()
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} check(s): {FAILS}")
        return 1
    print("ALL 2026-12-01 TASK CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
