#!/usr/bin/env python3
"""Regression tests for the 2026-12-01 run-audit fixes.

One hermetic check block per confirmed candidate (the run is
`cnb-to37-1201-0103-237177c`):

  A01 failed-attempt count is an ATTEMPT count, not a line count
  A02 the repaired arm tracks its pre-repair package, not the base
  A03 the round-1 base and the pristine original are both tracked
  A04 a failed defect audit is visible in the decision report
  A05 the manual inventory de-duplicates by finding id
  A06 the delivered CSV mirrors the README rows and carries severity+scope
  A07 an open item carries the finding's severity (never None)
  A08 a distilled tracking PDF is kept when gs rewrites text but the page
      count and the token multiset match
  A10 a confirmed repair row may rebuild its derived PDF
  A11 a confirmed plan row fixed only in a{k}r reaches a{k}'s hand-off
  A12 the published submitted set carries one version token
  A13 PKG-18 does not flag a claim its own unit-level producer supports

Run:  python3 .paper_test/test_fix_bugs_20261201_goal_fixes.py
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
FAILS = []


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("paper_fix_20261201", WS / "paper_pipeline.py")


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


# ---------------------------------------------------------------------------
# A01 -- failed-attempt count
# ---------------------------------------------------------------------------
class _Ctx:
    def __init__(self, runs):
        self._runs = runs

    def runs(self):
        return self._runs


def test_a01_failed_attempt_count():
    ctx = _Ctx([
        {"id": "r1_a", "kind": "revise", "round": 1, "attempts_log": [
            {"attempt": 1, "ok": True}]},
        {"id": "r1_b", "kind": "repair", "round": 1, "attempts_log": [
            {"attempt": 1, "ok": False, "errors": ["x"]},
            {"attempt": 2, "ok": True}]},
    ])
    lines = pp.attempt_history_lines(ctx, indent="")
    check("A01 the report lines are many but the attempt total is one",
          pp.failed_attempt_total(ctx) == 1 and len(lines) >= 2,
          f"total={pp.failed_attempt_total(ctx)} lines={len(lines)}")



import tempfile


def _scratch(prefix: str) -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix))


# ---------------------------------------------------------------------------
# A05/A06/A07 -- the manual inventory: one row per finding, severity joined,
#                CSV carries severity + scope
# ---------------------------------------------------------------------------
_STAGE_TABLE = """# Author hand-off

| TODO item ID | importance | author action | description |
|---|---|---|---|
| T-001 | major | MANUALLY DO/DO_NOT correct with LLMs-recommended corrections provided | Reporting Summary p.3 Randomization (F-002) |
| T-002 | major | MANUALLY DO/DO_NOT correct with LLMs-recommended corrections provided | Reporting Summary p.3 Blinding (F-003) |
| T-003 | minor | CONFIRM/REJECT correction made by LLMs | Table S3 p values (F-001) |
"""


def test_a05_a06_a07_manual_inventory():
    root = _scratch("a05_")
    stage = root / "stage.md"
    stage.write_text(_STAGE_TABLE, encoding="utf-8")
    oi = {"items": [
        {"id": "F-002", "status": "manual-required", "severity": "Major",
         "location": "cnb-33-nr-reporting-summary-filled-a1bb00b.pdf / Randomization",
         "evidence": "same item as T-001"},
        {"id": "F-003", "status": "manual-required", "severity": "Major",
         "location": "cnb-33-nr-reporting-summary-filled-a1bb00b.pdf / Blinding",
         "evidence": "same item as T-002"},
        {"id": "F-001", "status": "fixed", "severity": "Critical",
         "location": "cnb-33-3-suppAll-a1bb00b.pdf / Supplementary Table S3",
         "evidence": "same item as T-003"},
    ]}
    res = pp.write_published_handoff_readme(
        root, oi, {}, target_path=root / "atc.md", existing_from=stage)
    text = (root / "atc.md").read_text(encoding="utf-8")
    rows, _ = pp.manual_todo_rows_from_text(text)
    check("A05 the same finding is not appended a second time with a new T-id",
          len(rows) == 3 and [r["id"] for r in rows] == ["T-001", "T-002", "T-003"],
          f"rows={[r['id'] for r in rows]} res={res}")

    class _C:
        pass

    c = _C()
    c.root = root
    findings = {
        "F-002": {"severity": "Major", "location": "cnb-33-nr-reporting-summary-filled-a1bb00b.pdf"},
        "F-003": {"severity": "Major", "location": "cnb-33-nr-reporting-summary-filled-a1bb00b.pdf"},
        "F-001": {"severity": "Critical", "location": "cnb-33-3-suppAll-a1bb00b.pdf / Supplementary Table S3"},
    }
    out = pp.write_final_manual_csv(c, root / "atc.md", findings)
    csv_path = root / "final_clean_version.manual_todo.csv"
    body = csv_path.read_text(encoding="utf-8").splitlines()
    header = body[0].split(",")
    check("A06 the CSV mirrors every README row and adds severity+scope",
          out.get("rows") == 3 and "severity" in header and "scope" in header
          and len(body) == 4, f"header={header} out={out}")
    sev = {ln.split(",")[0]: ln.split(",")[1] for ln in body[1:]}
    scope = {ln.split(",")[0]: ln.split(",")[2] for ln in body[1:]}
    check("A07 the CSV severity is the frozen finding's rung, not the agent's",
          sev.get("T-001") == "major" and sev.get("T-003") == "critical",
          str(sev))
    check("A07 the CSV scope names the surface/kind of work",
          scope.get("T-001") == "reporting-summary-field"
          and scope.get("T-003") == "manuscript-wording", str(scope))



# ---------------------------------------------------------------------------
# A04 -- a failed defect audit is a reported skipped check
# ---------------------------------------------------------------------------
def test_a04_defect_audit_failure_note():
    note = pp.defect_audit_failure_note(
        1, {"used": True, "ok": False, "reason": "agent exited rc=1", "rows": 57})
    check("A04 a failed defect audit names the unverified rows in the decision",
          "57" in note and "NOT independently verified" in note
          and "certification" not in note.lower(), note)



# ---------------------------------------------------------------------------
# A02/A03 -- the repaired arm tracks its pre-repair package; identical round-1
#            baselines are not written twice
# ---------------------------------------------------------------------------
class _TrackCtx:
    def __init__(self, root: Path):
        self.root = root
        self.pristine = root / "non_revised"
        self.runs_dir = root / "runs"

    def run(self, rid):
        p = self.runs_dir / rid
        return {"id": rid, "sandbox": str(p)} if p.is_dir() else None

    def sandbox_of(self, rec):
        return Path(rec["sandbox"])

    def round_get(self, r):
        return {}


def test_a02_a03_tracking_baselines():
    root = _scratch("a02_")
    (root / "non_revised").mkdir()
    (root / "non_revised" / "main.md").write_text("same\n", encoding="utf-8")
    (root / "runs" / "r1_a1" / "base").mkdir(parents=True)
    (root / "runs" / "r1_a1" / "base" / "main.md").write_text("same\n", encoding="utf-8")
    (root / "runs" / "r1_a2_revise" / "revised").mkdir(parents=True)
    (root / "runs" / "r1_a2_revise" / "revised" / "main.md").write_text(
        "revised\n", encoding="utf-8")
    (root / "runs" / "r1_a2r_repair" / "revised_postrepair").mkdir(parents=True)
    (root / "runs" / "r1_a2r_repair" / "revised_postrepair" / "main.md").write_text(
        "repaired\n", encoding="utf-8")
    ctx = _TrackCtx(root)
    tok, srcs, note = pp.tracking_previous_baseline(ctx, 1, "a2r")
    check("A02 a repaired version's previous baseline is the pre-repair package",
          tok == "a2" and srcs and "pre-repair" in note, f"{tok} {note}")
    check("A02 repaired_from_vid maps a2r to a2 (and leaves a2 alone)",
          pp.repaired_from_vid("a2r") == "a2"
          and pp.repaired_from_vid("a3r") == "a3"
          and pp.repaired_from_vid("a2") == "")
    labels = [t for t, _s, _n in pp.tracking_baselines(ctx, 1, "a2r")]
    check("A02 a repaired version still tracks the pristine original",
          labels == ["original", "a2"], str(labels))
    labels_a2 = [t for t, _s, _n in pp.tracking_baselines(ctx, 1, "a2")]
    check("A03 the round-1 base a1 and the original are BOTH tracked (the documented contract)",
          labels_a2 == ["original", "a1"], str(labels_a2))



# ---------------------------------------------------------------------------
# A10/A11 -- derived-PDF rebuild + a confirmed row reaches the a{k} hand-off
# ---------------------------------------------------------------------------
def test_a10_derived_pdf_rebuild():
    root = _scratch("a10_")
    pre = root / "pre"
    cur = root / "cur"
    for d in (pre, cur):
        d.mkdir()
    (pre / "supp-old1234.tex").write_text("caption: the dataset\n", encoding="utf-8")
    (cur / "supp-old1234.tex").write_text("caption: the datasets\n", encoding="utf-8")
    (pre / "supp-old1234.pdf").write_bytes(b"%PDF-1.4\nold\n")
    (cur / "supp-old1234.pdf").write_bytes(b"%PDF-1.4\nnew\n")
    rows = [{"id": "RP-001", "file": "supp-old1234.tex",
             "wrong": "the dataset", "correct": "the datasets"}]
    bad = pp._revised_repair_violations(pre, cur, rows, {"RP-001"})
    check("A10 a rebuilt PDF of a confirmed .tex row is not an unplanned edit",
          bad == [], str(bad))
    (cur / "supp-old1234.pdf").unlink()
    bad2 = pp._revised_repair_violations(pre, cur, rows, {"RP-001"})
    check("A10 deleting the derived render is still a violation",
          "supp-old1234.pdf" in bad2, str(bad2))


class _RepairCtx:
    def __init__(self, root: Path):
        self.runs_dir = root / "runs"
        self.root = root


def test_a11_carried_repair_item():
    root = _scratch("a11_")
    (root / "runs" / "r1_a2_audit" / "revision_audit").mkdir(parents=True)
    (root / "runs" / "r1_a2r_repair" / "revised_postrepair").mkdir(parents=True)
    (root / "runs" / "r1_a2_audit" / "revision_audit" / "REPAIR_PLAN.json").write_text(
        '{"rows": [{"id": "RP-002", "finding": "X-001", "file": "supp.tex", '
        '"wrong": "the dataset", "correct": "the datasets"}, '
        '{"id": "RP-001", "finding": "none", "file": "README-AUTHOR-TO-COMPLETE.md", '
        '"wrong": "a", "correct": "b"}]}', encoding="utf-8")
    (root / "runs" / "r1_a2r_repair" / "revised_postrepair" / "REPAIR_LEDGER.json").write_text(
        '{"rows": [{"id": "RP-002", "verdict": "confirmed"}, '
        '{"id": "RP-001", "verdict": "confirmed"}]}', encoding="utf-8")
    ctx = _RepairCtx(root)
    items = pp.carried_repair_items(ctx, 1, "a2", {"X-001": {"severity": "Minor"}})
    check("A11 a confirmed manuscript row fixed only in a2r reaches the a2 hand-off",
          len(items) == 1 and items[0]["id"] == "RP-002"
          and items[0]["severity"] == "Minor"
          and "a2r" in items[0]["evidence"], str(items))
    check("A11 the repaired champion does not repeat its own fixed row",
          pp.carried_repair_items(ctx, 1, "a2r", {}) == [])
    # `a1` is a real round-1 champion and `a1r` its repaired candidate; the
    # 0-based arm index is 0, which must not be mistaken for "no repaired arm".
    (root / "runs" / "r1_a1_audit" / "revision_audit").mkdir(parents=True)
    (root / "runs" / "r1_a1r_repair" / "revised_postrepair").mkdir(parents=True)
    (root / "runs" / "r1_a1_audit" / "revision_audit" / "REPAIR_PLAN.json").write_text(
        '{"rows": [{"id": "RP-001", "finding": "X-001", "file": "supp.tex", '
        '"wrong": "the dataset", "correct": "the datasets"}]}', encoding="utf-8")
    (root / "runs" / "r1_a1r_repair" / "revised_postrepair" / "REPAIR_LEDGER.json").write_text(
        '{"rows": [{"id": "RP-001", "verdict": "confirmed"}]}', encoding="utf-8")
    a1_items = pp.carried_repair_items(ctx, 1, "a1", {"X-001": {"severity": "Minor"}})
    check("A11 an a1 champion also carries a row fixed only in a1r",
          len(a1_items) == 1 and a1_items[0]["id"] == "RP-001"
          and "a1r" in a1_items[0]["evidence"], str(a1_items))



# ---------------------------------------------------------------------------
# A13 -- a unit-level claim is checked against the unit-level producer
# ---------------------------------------------------------------------------
def test_a13_pkg18_unit_claim():
    root = _scratch("a13_")
    (root / "raw_data").mkdir()
    grid = ["dataset\tmethod\tmetric\tmean"]
    for i in range(1, 13):
        grid.append(f"d{i}\tnumbat\tTumor_normal_classification_ROC_AUC\t0.80")
        grid.append(f"d{i}\tcopykat\tTumor_normal_classification_ROC_AUC\t0.75")
    grid.append("d13\tcopykat\tTumor_normal_classification_ROC_AUC\t0.60")
    (root / "raw_data" / "swarm.tsv").write_text("\n".join(grid) + "\n", "utf-8")
    (root / "ms.md").write_text(
        "In the 13 complete-block units, CopyKAT gave the highest average "
        "Tumor/normal classification ROC-AUC, with Numbat following closely.\n", "utf-8")
    rows_no_mcb = pp.scan_ranking_claim_conflicts(root)
    check("A13 without a unit-level producer the unit claim is ADVISORY, not a blocker",
          len(rows_no_mcb) == 1 and rows_no_mcb[0].get("advisory") is True,
          str(rows_no_mcb))
    mcb = ["method\tmetric\tmean", "copykat\tTumor_normal_classification_ROC_AUC\t0.643",
           "numbat\tTumor_normal_classification_ROC_AUC\t0.622"]
    (root / "raw_data" / "mcb.tsv").write_text("\n".join(mcb) + "\n", "utf-8")
    rows = pp.scan_ranking_claim_conflicts(root)
    check("A13 a shipped unit-level table that supports the claim suppresses the row",
          rows == [], str(rows))



# ---------------------------------------------------------------------------
# A12 -- the submitted set's version tokens
# ---------------------------------------------------------------------------
def test_a12_submitted_tokens():
    root = _scratch("a12_")
    (root / "README.md").write_text(
        "Only files whose names match the following Bash extglob pattern will be "
        "submitted:\n\n`cnb-*-[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]"
        "[0-9a-f].@(docx|pdf|tex)`\n", encoding="utf-8")
    (root / "cnb-1-a-e831b80.docx").write_text("x", encoding="utf-8")
    (root / "cnb-2-b-a1bb00b.pdf").write_text("x", encoding="utf-8")
    (root / "cnb-3-c-1234abc.tex").write_text("x", encoding="utf-8")
    (root / "notes.md").write_text("x", encoding="utf-8")
    toks = pp.submitted_filename_tokens(root)
    check("A12 the submitted set is grouped by version token, any file type",
          toks == {"e831b80": ["cnb-1-a-e831b80.docx"],
                   "a1bb00b": ["cnb-2-b-a1bb00b.pdf"],
                   "1234abc": ["cnb-3-c-1234abc.tex"]}, str(toks))



# ---------------------------------------------------------------------------
# A14 -- id-based de-duplication keeps a STRONGER author action
# ---------------------------------------------------------------------------
def test_a14_dedupe_keeps_stronger_action():
    root = _scratch("a14_")
    stage = root / "stage.md"
    stage.write_text(
        "# Author hand-off\n\n| TODO item ID | importance | author action | description |\n"
        "|---|---|---|---|\n"
        "| T-001 | major | MANUALLY DO/DO_NOT correct without any "
        "LLMs-recommended corrections | Reporting Summary p.3 Randomization (F-002) |\n",
        encoding="utf-8")
    oi = {"items": [{"id": "F-002", "status": "fixed-with-caveat",
                     "severity": "Major", "location": "x.pdf", "evidence": "applied"}]}
    pp.write_published_handoff_readme(root, oi, {},
                                      target_path=root / "atc.md",
                                      existing_from=stage)
    rows, _ = pp.manual_todo_rows_from_text((root / "atc.md").read_text())
    check("A14 one row per item still carries the stronger CONFIRM/REJECT action",
          len(rows) == 1 and rows[0]["action"] == pp.MANUAL_ACTIONS[0],
          str([(r["id"], r["action"]) for r in rows]))


# ---------------------------------------------------------------------------
# A15 -- the submitted-token scan needs a declaration and 7-hex tokens
# ---------------------------------------------------------------------------
def test_a15_submitted_token_guards():
    bare = _scratch("a15a_")
    (bare / "cnb-1-a-e831b80.docx").write_text("x", encoding="utf-8")
    check("A15 no declared submitted set -> no mixed-token row",
          pp.submitted_filename_tokens(bare) == {},
          str(pp.submitted_filename_tokens(bare)))
    root = _scratch("a15b_")
    (root / "README.md").write_text(
        "Only files whose names match the following Bash extglob pattern will be "
        "submitted:\n\n`cnb-*-[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]"
        "[0-9a-f].@(docx|pdf)`\n", encoding="utf-8")
    (root / "cnb-1-a.docx").write_text("x", encoding="utf-8")
    (root / "cnb-2-b-abcdef1.pdf").write_text("x", encoding="utf-8")
    toks = pp.submitted_filename_tokens(root)
    check("A15 a legacy one-letter suffix is not a version token",
          toks == {"abcdef1": ["cnb-2-b-abcdef1.pdf"]}, str(toks))


# ---------------------------------------------------------------------------
# A16 -- a DATASET-grid claim is not suppressed by an MCB producer
# ---------------------------------------------------------------------------
def test_a16_pkg18_non_unit_claim():
    root = _scratch("a16_")
    (root / "raw_data").mkdir()
    grid = ["dataset\tmethod\tmetric\tmean"]
    for i in range(1, 12):
        grid.append(f"d{i}\tnumbat\tTumor_normal_classification_ROC_AUC\t0.80")
        grid.append(f"d{i}\tcopykat\tTumor_normal_classification_ROC_AUC\t0.75")
    (root / "raw_data" / "swarm.tsv").write_text("\n".join(grid) + "\n", "utf-8")
    mcb = ["method\tmetric\tmean", "copykat\tTumor_normal_classification_ROC_AUC\t0.643",
           "numbat\tTumor_normal_classification_ROC_AUC\t0.622"]
    (root / "raw_data" / "mcb.tsv").write_text("\n".join(mcb) + "\n", "utf-8")
    (root / "ms.md").write_text(
        "In the 11 datasets, CopyKAT gave the highest average "
        "Tumor/normal classification ROC-AUC.\n", "utf-8")
    rows = pp.scan_ranking_claim_conflicts(root)
    check("A16 a dataset-level claim is NOT suppressed by the unit-level table",
          len(rows) == 1 and rows[0].get("advisory") is False, str(rows))


# ---------------------------------------------------------------------------
# A17 -- metadata-free PDFs stay in the view; object streams are omitted
# ---------------------------------------------------------------------------
def test_a17_pdf_metadata_notes():
    plain = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
    _out, notes = pp._sanitize_pdf_bytes(plain)
    check("A17 a genuinely metadata-free PDF is not dropped",
          any("no PDF /Info" in n for n in notes)
          and not any("compressed/unparsable" in n for n in notes), str(notes))
    packed = (b"%PDF-1.5\n1 0 obj<< /Type /ObjStm /N 1 >>stream\n"
              b"x\nendstream\nendobj\ntrailer<<>>\n%%EOF\n")
    _out2, notes2 = pp._sanitize_pdf_bytes(packed)
    check("A17 a PDF with compressed object streams is reported unsafe",
          any("compressed/unparsable" in n for n in notes2), str(notes2))


# ---------------------------------------------------------------------------
# A18 -- a repaired candidate in round > 1 also tracks the round base
# ---------------------------------------------------------------------------
def test_a18_repaired_round2_baselines():
    root = _scratch("a18_")
    for rel, body in (
            ("non_revised/main.md", "same\n"),
            ("runs/r1_a1/base/main.md", "same\n"),
            ("runs/r2_a1/base/main.md", "champion2\n"),
            ("runs/r2_a2_revise/revised/main.md", "revised2\n")):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    ctx = _TrackCtx(root)
    labels = [t for t, _s, _n in pp.tracking_baselines(ctx, 2, "a2r")]
    check("A18 a round-2 repaired candidate tracks original + round base + pre-repair",
          labels == ["original", "a1", "a2"], str(labels))


def main():
    test_a01_failed_attempt_count()
    test_a14_dedupe_keeps_stronger_action()
    test_a15_submitted_token_guards()
    test_a16_pkg18_non_unit_claim()
    test_a17_pdf_metadata_notes()
    test_a18_repaired_round2_baselines()
    test_a12_submitted_tokens()
    test_a13_pkg18_unit_claim()
    test_a10_derived_pdf_rebuild()
    test_a11_carried_repair_item()
    test_a02_a03_tracking_baselines()
    test_a04_defect_audit_failure_note()
    test_a05_a06_a07_manual_inventory()
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} check(s): {FAILS}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
