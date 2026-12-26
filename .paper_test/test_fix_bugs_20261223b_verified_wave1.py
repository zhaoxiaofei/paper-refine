#!/usr/bin/env python3
"""Regression checks for the 2026-12-23 verified-findings fix-bugs wave 1 (b).

Covers F02-F13, F15-F20, F22-F26, F28-F33, F35, F36, F53, F54 from the
intersection of the two verify-findings passes.

Run:  python3 .paper_test/test_fix_bugs_20261223b_verified_wave1.py
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(WS / "agent-common"))
sys.path.insert(0, str(WS))

import importlib.util
spec = importlib.util.spec_from_file_location(
    "fixbugs_20261223b_pp", str(WS / "paper_refine_pipeline.py"))
pp = importlib.util.module_from_spec(spec)
sys.modules["fixbugs_20261223b_pp"] = pp
spec.loader.exec_module(pp)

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


# ---------------------------------------------------------------- F02
def test_f02_second_archive_gets_distinct_entry():
    print("\n== F02: a second non-empty archive does not overwrite the prior pointer ==")
    root = scratch("fb_f02_")
    sb = root / "runs" / "r1_j1"
    (sb / "base").mkdir(parents=True)
    (sb / "base" / "a.txt").write_text("a", encoding="utf-8")

    class Ctx:
        def __init__(self):
            self.root, self.runs_dir = root, root / "runs"
            self.state, self.cfg = {}, {}

        def sandbox_of(self, rec):
            return self.runs_dir / rec["id"]

        def log(self, *a):
            pass

        def save_state(self):
            pass

    ctx = Ctx()
    rec = {"id": "r1_j1", "kind": "judge", "round": 1, "status": "done",
           "attempts_done": 1, "attempts": 1, "attempts_log": [], "sandbox": "runs/r1_j1"}
    ctx.state["runs"] = {"r1_j1": rec}
    pp.record_attempt(ctx, rec, True, [], [])
    first = pp.move_failed_sandbox(ctx, rec)
    (sb / "base").mkdir(parents=True)
    (sb / "base" / "b.txt").write_text("b", encoding="utf-8")
    second = pp.move_failed_sandbox(ctx, rec)
    entries = [e for e in rec["attempts_log"] if isinstance(e, dict)]
    check("F02 both archives are referenced by distinct log entries",
          len(entries) == 2 and entries[0].get("archive") == f"runs/{first.name}"
          and entries[-1].get("archive") == f"runs/{second.name}"
          and entries[0].get("attempt") != entries[-1].get("attempt"),
          str([(e.get("attempt"), e.get("archive")) for e in entries]))
    recj = json.loads((second / "record.json").read_text(encoding="utf-8"))
    check("F02 the second record.json carries its distinct attempt identity",
          recj.get("attempt") == entries[-1].get("attempt")
          and rec["attempts_done"] == entries[-1].get("attempt"),
          str((recj.get("attempt"), rec.get("attempts_done"))))


# ---------------------------------------------------------------- F03
def test_f03_m30_duplicate_seed_row_deletion_visible():
    print("\n== F03: M30 compares seeded row identities as a multiset ==")
    root = scratch("fb_f03_")
    sb = root / "sb"
    (sb / "work").mkdir(parents=True)
    (sb / "revised" / "work").mkdir(parents=True)
    hdr = ("# M30 — source-hierarchy reconciliation\n\n"
           "| # | document | kind | number | unit | sentence | candidate producer | "
           "producer summary | seed check | disposition |\n"
           "|---|---|---|---|---|---|---|---|---|---|\n")

    def row(n, disp):
        return (f"| {n} | paper.md | body | 1 | cm | the height is 1 | "
                f"raw-data/plot.csv:height | 3 values | read the column | {disp} |\n")

    (sb / "work" / "M30_hierarchy_reconciliation.md").write_text(
        hdr + row(1, "") + row(2, ""), encoding="utf-8")
    (sb / "revised" / "work" / "M30_hierarchy_reconciliation.md").write_text(
        hdr + row(1, "OK -- matches"), encoding="utf-8")
    errs, _w = pp.m30_hierarchy_problems(
        sb, [{"id": "F-900", "check": "M30"}], pkg="revised")
    check("F03 deleting one of two identical seeded rows is an error",
          any("missing 1 of the 2 seeded" in e for e in errs), str(errs)[:260])


# ---------------------------------------------------------------- F04
def test_f04_pkg17_settings_is_not_selection():
    print("\n== F04: PKG-17 does not match the word 'settings' ==")
    root = scratch("fb_f04_")
    (root / "ms-4-reporting-summary-abcdef0.md").write_text(
        "There was no overlap between parameter selection and evaluation; thresholds were "
        "fixed before the final performance metrics were inspected.\n", encoding="utf-8")
    (root / "ms-2-mainText-abcdef0.md").write_text(
        "scAbsolute was evaluated under both settings on the simulated datasets, where the "
        "two settings coincide, and only with CapAt10 on the ACT dataset.\n", encoding="utf-8")
    check("F04 the settings sentence produces no PKG-17 row",
          pp.scan_form_method_conflicts(root) == [])
    (root / "ms-2-mainText-abcdef0.md").write_text(
        "The 85% threshold was selected empirically to match manual karyotyping on the "
        "cell-line datasets and held fixed.\n", encoding="utf-8")
    check("F04 a real empirical selection still flags",
          len(pp.scan_form_method_conflicts(root)) == 1)


# ---------------------------------------------------------------- F05
def test_f05_judge_view_omission_note_is_per_view():
    print("\n== F05: judge omission prompt names actual omitted files/sources ==")
    ctx = SimpleNamespace(root=scratch("fb_f05_"),
                          state={"judge_salt": "s" * 32, "runs": {}},
                          cfg={})
    seed = pp.judge_view_seed_for(ctx, 1, "orig", 1)
    kh = lambda vs: hashlib.sha256(str(vs).encode("utf-8")).hexdigest()[:12]
    kt = f"1:orig:{kh(seed + '|target')}"
    kf = f"1:wstruct1:{kh(seed + '|v1')}"
    ctx.state["view_transform_warnings"] = {
        kt: ["reporting.pdf: PDF metadata could not be safely anonymized; omitted from the judge view",
             "submit-supp.docx (judge view f0005.docx): embedded part 'word/media/image1.emf' "
             "could not be made anonymous; it was blanked in the judge view"]}
    ctx.state["view_regenerate_pdfs"] = {
        kf: {"draft.pdf": "draft.pdf: metadata could not be blanked; omitted from the judge view -- the judge regenerates it from the editable source draft.tex"}}
    note = pp.judge_view_omission_note(ctx, 1, "orig", 1, {"v1": "wstruct1"})
    check("F11 the omission note reports counts without leaking source filenames",
          "1 PDF(s)" in note and "1 file(s) are ABSENT" in note
          and "NO editable source" in note
          and "draft.tex" not in note and "reporting.pdf" not in note,
          note[:400])
    check("F05/F11/F45 the note discloses blanked embedded content without leaking the source path",
          "BLANKED" in note and "f0005.docx" in note
          and "submit-supp.docx" not in note and "submit-supp" not in note, note[-400:])
    rule = pp.derived_outputs_rule(judge_view_note=note)
    _norm = " ".join(rule.split())
    check("F05/F11 the rule is conditional on a named source and carries the redacted view note",
          "if the prompt names its editable source" in _norm
          and "1 PDF(s)" in rule and "never assume it can be regenerated" in _norm
          and "reporting.pdf" not in rule, rule[:800])


# ---------------------------------------------------------------- F06
def _emf_docx():
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="emf" ContentType="image/x-emf"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml",
                   f'<w:document xmlns:w="{ns}"><w:body><w:p><w:r><w:t>Hello figure</w:t></w:r></w:p></w:body></w:document>')
        z.writestr("word/media/image1.emf", b"\x01\x00\x00\x00" + b"EMFDATA" * 10)
    return buf.getvalue()


def test_f06_embedded_emf_metadata_is_not_copied():
    print("\n== F06: embedded EMF/WMF metadata is not copied into the judge view ==")
    data = _emf_docx()
    out, notes = pp._sanitize_ooxml_bytes(data)
    with zipfile.ZipFile(io.BytesIO(out)) as z:
        kept = z.read("word/media/image1.emf")
    check("F06 the embedded EMF is blanked and the gap named",
          kept == b"" and any("image1.emf" in n and "blanked" in n for n in notes),
          str((len(kept), notes)))
    root = scratch("fb_f06_")
    (root / "non-revised").mkdir(parents=True)
    (root / "non-revised" / "ms.docx").write_bytes(data)

    class Ctx:
        def __init__(self):
            self.root = root
            self.state = {"judge_salt": "s" * 32, "runs": {}}
            self.cfg = {}
            self.pristine = root / "non-revised"
            self.runs_dir = root / "runs"

        def save_state(self):
            pass

    ctx = Ctx()
    view = root / "view"
    pp.build_judge_view(ctx, 1, pp.ORIGINAL_ID, view, time.time(), "seed|target")
    docx = next(p for p in view.rglob("*.docx"))
    with zipfile.ZipFile(docx) as z:
        view_emf = z.read("word/media/image1.emf")
    cert = {"notes": []}
    pp.record_anonymity_gaps(ctx, cert)
    check("F06 the judge-view EMF bytes carry no metadata and certification does not call it retained",
          view_emf == b"" and "retained-metadata" not in " ".join(cert["notes"]),
          str(cert["notes"])[:300])
    _warns = [w for rows in (ctx.state.get("view_transform_warnings") or {}).values()
              for w in (rows or [])]
    check("F36 the blanked-content warning names both the source path and the judge view",
          any("ms.docx" in w and "judge view" in w and "blanked" in w for w in _warns),
          str(_warns)[:300])


# ---------------------------------------------------------------- F07/F08
def test_f07_f08_pkg12_six_columns_and_full_gap_list():
    print("\n== F07/F08: PKG-12 6-column MCB schema and complete gap list ==")
    root = scratch("fb_f07_")
    cap = ("\\captionof{table}{Hsu's MCB: small $P$ = significantly inferior; an interval "
           "entirely below 0 is significantly inferior.}")
    tex = ("% LaTeX\n\\begin{landscape}\n" + cap + "\n"
           "\\begin{longtable}{llrrrr}\n"
           "Method & CN cap & $n$ & $p$ & $r$ & \\qty{95}{\\percent} CI \\\\\n"
           "G1 & 10 & 9 & 0.01 & 1 & [-0.2, 0.5] \\\\\n"
           "\\end{longtable}\n\\end{landscape}\n")
    (root / "t.tex").write_text(tex, encoding="utf-8")
    rows = pp.scan_mcb_rule_conflicts(root)
    check("F07 the 6-column ploidy row is checked and its contradiction reported",
          len(rows) == 1 and rows[0].get("rule") == "PKG-12"
          and not rows[0].get("gap") and "G1" in str(rows[0].get("reference")),
          str(rows)[:300])
    gaps = [f"f{i}.tex: line 8 has 6 cells" for i in range(99)]
    out = pp._with_table_gaps([], gaps, "PKG-12", 24)
    check("F08 the complete gap list survives on the row",
          len(out[0].get("gaps") or []) == 99
          and "was NOT evaluated on 99 input(s)" in out[0]["detail"],
          str(len(out[0].get("gaps") or [])))


# ---------------------------------------------------------------- F09
def test_f09_pkg19_negated_recovery_not_claim():
    print("\n== F09: PKG-19 ignores a hypothetical failed-to-recover sentence ==")
    root = scratch("fb_f09_")
    (root / "ms-2-mainText-abcdef0.md").write_text(
        "A caller that failed to recover the subpopulation structure would still return "
        "clusters; HMMcopy's k = 3 cut yielded only one non-empty cluster. For each caller "
        "the dendrogram was cut at k = 3. We did not compute a cluster-to-karyotype "
        "concordance statistic.\n", encoding="utf-8")
    check("F09 the failed-to-recover sentence produces no PKG-19 row",
          pp.scan_recovered_structure_claims(root) == [])
    (root / "ms-2-mainText-abcdef0.md").write_text(
        "Ginkgo recovered the three karyotype-defined subpopulations. "
        "For each caller the dendrogram was cut at k = 3. "
        "We did not compute a cluster-to-karyotype concordance statistic.\n",
        encoding="utf-8")
    rows = pp.scan_recovered_structure_claims(root)
    check("F09 a real recovered-structure claim still flags",
          len(rows) == 1 and "k = 3" in rows[0]["detail"], str(rows)[:200])


# ---------------------------------------------------------------- F10
def test_f10_pkg22_compatible_caveat_not_contradiction():
    print("\n== F10: PKG-22 does not pair a compatible caveat with a decline claim ==")
    root = scratch("fb_f10_")
    (root / "ms-2-mainText-abcdef0.md").write_text(
        "The same benchmark also exposed a purity-dependent decline on low-purity primary "
        "tumors: metrics tended to approach chance levels across the datasets "
        "(per-dataset results in Supplementary Note 1).\n", encoding="utf-8")
    (root / "ms-9-suppNote.md").write_text(
        "Metrics also tended to approach chance levels in several datasets with low inferred "
        "tumor purity. They should therefore not be interpreted as evidence of an intrinsic "
        "failure of a particular caller in low-purity samples.\n", encoding="utf-8")
    check("F10 the compatible decline-and-caveat pair produces no row",
          pp.scan_cited_note_negations(root) == [])
    (root / "ms-2-mainText-abcdef0.md").write_text(
        "The benchmark demonstrated an intrinsic failure of callers in low-purity samples "
        "with metrics at chance levels (Supplementary Note 1).\n", encoding="utf-8")
    check("F10 a real contradiction is still reported",
          len(pp.scan_cited_note_negations(root)) == 1)


# ---------------------------------------------------------------- F11
def test_f11_readme_mode_open_items():
    print("\n== F11: readme-mode checklist populates open items/status/count ==")
    root = scratch("fb_f11_")
    sb = root / "runs" / "r1_i2"
    (sb / "integrated").mkdir(parents=True)
    (sb / "integrated" / "revision_report.json").write_text("{}", encoding="utf-8")
    tbl = ("| TODO item ID | importance | author action | description |\n|---|---|---|---|\n"
           "| T-001 | major | MANUALLY DO/DO_NOT correct without any LLMs-recommended corrections | Current F-001 -- one |\n"
           "| T-002 | minor | CONFIRM/REJECT correction made by LLMs | F-002 -- two |\n")
    (sb / "integrated" / "README-AUTHOR-TO-COMPLETE.md").write_text(tbl, encoding="utf-8")
    (sb / "integrated" / "MANUAL_TODO.csv").write_text(
        "TODO item ID,importance,author_action,description\n"
        "T-001,major,MANUALLY DO/DO_NOT correct without any LLMs-recommended corrections,Current F-001 -- one\n"
        "T-002,minor,CONFIRM/REJECT correction made by LLMs,F-002 -- two\n", encoding="utf-8")
    ctx = SimpleNamespace(root=root, runs_dir=root / "runs", cfg={}, state={"runs": {}})
    olds = (pp.champion_producing_run, pp.review_finding_index, pp.author_to_complete_mode_of)
    pp.champion_producing_run = lambda c, f: {
        "id": "r1_i2", "kind": "integrate", "round": 1, "sandbox": "runs/r1_i2"}
    pp.review_finding_index = lambda c, r: {}
    pp.author_to_complete_mode_of = lambda c: "readme"
    try:
        info = pp.collect_open_review_items(ctx, {"champion": "i2", "round": 1})
    finally:
        pp.champion_producing_run, pp.review_finding_index, pp.author_to_complete_mode_of = olds
    check("F11 the readme checklist becomes items/status/manual_steps_items",
          info.get("manual_steps_items") == 2 and len(info.get("items") or []) == 2
          and info.get("statuses") == {"manual-required": 2},
          str({k: info.get(k) for k in ("manual_steps", "manual_steps_items", "statuses")}))
    ready = pp.package_readiness({"open_items": info}, residuals={})
    check("F11 readiness reports 2 open items rather than 0",
          (ready.get("open_items") or {}).get("items") == 2
          and (ready.get("open_items") or {}).get("manual_steps_items") == 2,
          str(ready.get("open_items")))
    target = root / "corpus.author_to_complete.md"
    rec = pp.write_published_handoff_readme(
        root, info, {"items": []}, target_path=target,
        existing_from=sb / "integrated" / "README-AUTHOR-TO-COMPLETE.md")
    rows, _problems = pp.manual_todo_rows_from_text(target.read_text(encoding="utf-8"))
    check("F11 the publisher carries the checklist rows once (no duplicate T-ids)",
          len(rows) == 2 and [r["id"] for r in rows] == ["T-001", "T-002"]
          and rec.get("items") == 2, str(([r.get("id") for r in rows], rec)))


# ---------------------------------------------------------------- F12/F13
def test_f12_f13_row_ids_and_collision_fallback():
    print("\n== F12/F13: Current F-... ids parse, cross-root collisions fall back ==")
    check("F12 row_finding_id reads the Current F-... shape",
          pp.row_finding_id("Current F-002 — X-930 — F-001 — Reporting Summary PDF") == "F-002")
    findings = {
        "F-002": {"severity": "Minor", "location": "mainText.docx/Fig. 4 (p32)/image4.png"},
        "F-005": {"severity": "Major", "location": "reporting-summary.pdf/Randomization and Blinding"},
    }
    rows = [
        {"TODO item ID": "T-001", "importance": "major", "author_action": "X",
         "description": "Current F-002 — X-930 — F-001 — Reporting Summary PDF, p.3, "
                        "Data analysis - Randomization."},
        {"TODO item ID": "T-024", "importance": "minor", "author_action": "X",
         "description": "F-005 — Main text Code availability paragraph. Applied: both "
                        "repository URLs carry the same commit pins. Check: Reporting Summary."},
        {"TODO item ID": "T-030", "importance": "minor", "author_action": "X",
         "description": "F-005 — Reporting Summary p.3 Randomization and Blinding answer."},
    ]
    out = pp.manual_todo_csv_rows(rows, findings)
    t1 = next(r for r in out if r["TODO item ID"] == "T-001")
    t24 = next(r for r in out if r["TODO item ID"] == "T-024")
    t30 = next(r for r in out if r["TODO item ID"] == "T-030")
    check("F12/F13 a mismatched id falls back to row importance + description surface",
          t1["severity"] == "major" and t1["scope"] == "reporting-summary-field"
          and t24["severity"] == "minor" and t24["scope"] == "manuscript-wording",
          str((t1["severity"], t1["scope"], t24["severity"], t24["scope"])))
    check("F13 a matching finding still supplies its authoritative severity/scope",
          t30["severity"] == "major" and t30["scope"] == "reporting-summary-field",
          str((t30["severity"], t30["scope"])))


# ---------------------------------------------------------------- F15-F18
def test_f15_f16_f17_f18_manifest_fields():
    print("\n== F15-F18: delivery manifest reflects readiness, preferences and metadata ==")
    root = scratch("fb_f15_")
    pkg = root / "corpus_x"
    pkg.mkdir()
    (pkg / "submit-main.docx").write_bytes(b"x")
    fc = {
        "path": str(pkg), "files": 1, "digest": "a", "pin_digest": "a",
        "lengths": {"rows": [
            {"document": "c.docx", "section": "cover letter", "words": 498,
             "total_words": 580, "min": 300, "max": 500, "within_preference": True,
             "over_preference": False, "source": "pref"},
            {"section": "main text", "words": 3595, "base": 3000, "cap": 3750}]},
        "hygiene": {"submission_declaration": {"files": ["submit-main.docx"]}},
        "open_items": {"items": [], "discarded": [], "manual_steps_items": 80,
                       "sibling": {"path": "corpus.author_to_complete.md", "items": 80}},
    }
    cert = {
        "integrity": "verified", "certified": True, "exit_code": 0, "blockers": [],
        "package_findings": ([{"rule": "X", "advisory": False}] * 5
                             + [{"rule": "Y", "advisory": True}] * 56),
        "submission_ready": False, "notes": ["note"],
        "anonymity_gaps": {"a.docx": ["gap"]},
    }
    token = {"token": "0xa", "files": 88, "tokens_seen": ["0xb"],
             "consistent": False, "notes": ["mismatch"]}
    ctx = SimpleNamespace(root=root, cfg={"venue": "x", "journal": "x",
                                          "article_type": "x"}, state={})
    doc = pp.final_clean_manifest(ctx, {}, fc, cert, revision_token=token,
                                  named_gaps_list=["gap1"])
    check("F15 decision.blockers and readiness agree with the 5 blocking findings",
          doc["decision"]["blockers"] == 5
          and doc["decision"]["readiness_blocking_findings"] == 5
          and doc["decision"]["advisory"] == 56
          and doc["decision"]["submission_ready"] is False
          and doc.get("problems") == [], json.dumps(doc["decision"]))
    check("F16 open_items.count uses the sibling checklist count",
          doc["open_items"]["count"] == 80
          and doc["open_items"]["sibling"]["items"] == 80,
          str(doc["open_items"]))
    cover = next(s for s in doc["sections"] if s["section"] == "cover letter")
    check("F17 the preference count and range are preserved separately",
          cover["words"] == 498 and cover["total_words"] == 580
          and cover["min"] == 300 and cover["max"] == 500
          and cover["within_preference"] is True
          and cover["status"] == "within_preference", str(cover))
    check("F18 the manifest carries revision token, readiness, gaps and certification",
          doc.get("revision_token", {}).get("token") == "0xa"
          and doc.get("submission_ready") is False
          and doc.get("readiness", {}).get("blocking_findings") == 5
          and "anonymity_gaps" in (doc.get("certification") or {})
          and doc.get("named_gaps") == ["gap1"],
          str(list(doc)))


# ---------------------------------------------------------------- F19
def test_f19_handoff_readme_source_and_count():
    print("\n== F19: a stage checklist is reported as such and counted ==")
    root = scratch("fb_f19_")
    stage = root / "pkg" / "README-AUTHOR-TO-COMPLETE.md"
    stage.parent.mkdir(parents=True)
    stage.write_text(
        "| TODO item ID | importance | author action | description |\n"
        "|---|---|---|---|\n"
        "| T-001 | major | MANUALLY DO/DO_NOT correct without any LLMs-recommended "
        "corrections | Current F-001 -- x |\n", encoding="utf-8")
    res = pp.write_published_handoff_readme(
        root, {"items": []}, {"items": []},
        target_path=root / "corpus.author_to_complete.md", existing_from=stage)
    check("F19 the record names the stage checklist and counts its rows",
          res.get("items") == 1
          and res.get("generated_from") == "stage README-AUTHOR-TO-COMPLETE.md",
          str(res))

    # R01: on re-publication a stage row upgraded by a ledger item is emitted
    # once (in upgrade_rows) and must not also be counted via _carried_classified.
    rroot = scratch("fb_f19_repub_")
    rstage = rroot / "pkg" / "README-AUTHOR-TO-COMPLETE.md"
    rstage.parent.mkdir(parents=True)
    rstage.write_text(
        "| TODO item ID | importance | author action | description |\n"
        "|---|---|---|---|\n"
        "| T-001 | minor | MANUALLY DO/DO_NOT correct without any LLMs-recommended "
        "corrections | one item |\n", encoding="utf-8")
    rtarget = rroot / "corpus.author_to_complete.md"
    first = pp.write_published_handoff_readme(
        rroot, {"items": []}, {"items": []},
        target_path=rtarget, existing_from=rstage)
    second = pp.write_published_handoff_readme(
        rroot,
        {"items": [{"id": "F-001", "status": "fixed-with-caveat", "check": "C",
                    "severity": "major", "location": "loc",
                    "evidence": "one item"}]},
        {"items": []}, target_path=rtarget, existing_from=rstage)
    rrows, _ = pp.manual_todo_rows_from_text(
        rtarget.read_text(encoding="utf-8"))
    check("R01 re-publication with an upgraded stage row counts the row once",
          first.get("items") == 1 and second.get("items") == 1
          and len(rrows) == 1 and rrows[0].get("id") == "T-001",
          f"first={first} second={second} rows={rrows}")


# ---------------------------------------------------------------- F20
def test_f20_handoff_names_readme_under_readme_mode():
    print("\n== F20: hand-off source text follows the readme policy ==")
    root = scratch("fb_f20_")
    ctx = SimpleNamespace(root=root, cfg={"author_to_complete": "readme"}, state={})
    oi = {
        "run": "r1_i2", "kind": "integrate", "items": [], "discarded": [],
        "manual_steps": "runs/r1_i2/integrated/README-AUTHOR-TO-COMPLETE.md",
        "manual_steps_items": 1,
        "manual_steps_text": (
            "# Author checklist\n\n| TODO item ID | importance | author action | description |\n"
            "|---|---|---|---|\n"
            "| T-001 | major | MANUALLY DO/DO_NOT correct without any LLMs-recommended "
            "corrections | one |\n"),
    }
    res = pp.write_open_items_sibling(ctx, oi)
    text = (root / pp.FINAL_CLEAN_STEPS_NAME).read_text(encoding="utf-8")
    check("F20 the sibling source line names README-AUTHOR-TO-COMPLETE.md",
          "README-AUTHOR-TO-COMPLETE.md" in text
          and "its `MANUAL_STEPS.md`" not in text, text[:500])
    p12 = (WS / "paper_pipeline_parts/p12_conflicts_decide.py").read_text(encoding="utf-8")
    check("F20 decision report/report text renders handoff_target(mode), not MANUAL_STEPS.md",
          "handoff_target(author_to_complete_mode_of(ctx))" in p12
          and "The producing run's own `MANUAL_STEPS.md` lives" not in p12)


# ---------------------------------------------------------------- F22
def test_f22_sibling_tables_same_escaping():
    print("\n== F22: the two delivered sibling tables use the same cell escaping ==")
    root = scratch("fb_f22_")
    readme = root / "README-AUTHOR-TO-COMPLETE.md"
    readme.write_text(
        "| TODO item ID | importance | author action | description |\n"
        "|---|---|---|---|\n"
        "| T-025 | major | CONFIRM/REJECT correction made by LLMs | caption \\small to \\footnotesize |\n",
        encoding="utf-8")
    steps = root / "corpus.manual_steps.md"
    steps.write_text(
        "# steps\nOpen item(s): 1\nClassified TODO row(s): 1\n\n"
        "| TODO item ID | importance | author action | description |\n"
        "|---|---|---|---|\n"
        "| T-025 | major | CONFIRM/REJECT correction made by LLMs | caption \\\\small to \\\\footnotesize |\n",
        encoding="utf-8")
    pp.write_final_manual_csv(SimpleNamespace(root=root), readme, {})
    a = next(l for l in readme.read_text(encoding="utf-8").splitlines()
             if l.startswith("| T-025"))
    b = next(l for l in steps.read_text(encoding="utf-8").splitlines()
             if l.startswith("| T-025"))
    check("F22 both sibling tables render the same row bytes", a == b, f"{a!r} vs {b!r}")


# ---------------------------------------------------------------- F23
def test_f23_readme_checklist_is_bookkeeping():
    print("\n== F23: README-AUTHOR-TO-COMPLETE.md is bookkeeping in manifest/fingerprint ==")
    check("F23 the bookkeeping classifier includes the readme checklist",
          pp.is_bookkeeping_name("README-AUTHOR-TO-COMPLETE.md") is True)
    check("F23 rule version 2 keeps its old classification for migration",
          pp.BOOKKEEPING_RULE_VERSION >= 3
          and pp.is_bookkeeping_name_version("README-AUTHOR-TO-COMPLETE.md", 2) is False)
    d = scratch("fb_f23_")
    (d / "main.docx").write_bytes(b"main")
    (d / "README-AUTHOR-TO-COMPLETE.md").write_text("checklist\n", encoding="utf-8")
    man = pp.manifest_for_sources([(d, "", ())])
    tok = pp.revision_token_for_dir(d)
    check("F23 manifest and revision token exclude the checklist consistently",
          "README-AUTHOR-TO-COMPLETE.md" not in (man.get("files") or {})
          and "main.docx" in (man.get("files") or {})
          and tok.get("files") == 1, str((man.get("files"), tok.get("files"))))


# ---------------------------------------------------------------- F24/F25
def test_f24_f25_verification_gate_docs_and_warning_label():
    print("\n== F24/F25: adverse verification withholds a{k}r and the report says so ==")
    roles = (WS / "docs/agent-policy/roles-and-audits.md").read_text(encoding="utf-8")
    evid = (WS / "docs/agent-policy/evidence-and-selection.md").read_text(encoding="utf-8")
    lc = (WS / "docs/linear-chain.md").read_text(encoding="utf-8")
    readme = (WS / "README.md").read_text(encoding="utf-8")
    check("F24 policy/README describe the withholding gate, not the old contract",
          "withholds the repaired candidate" in roles
          and "never withholds the candidate" not in roles
          and "withholds the repaired candidate" in evid
          and "A verification failure leaves the repaired candidate on the panel" not in evid
          and "withholds the repaired candidate" in lc
          and "withhold `a<k>r` from the judge field" in readme
          and "clean independent verification" in pp.score_model_doc()["note_on_gates"],
          "docs mismatch")

    class Ctx:
        def __init__(self):
            self.cfg = {"rewrites": [0], "revises": [1], "rounds": 1,
                        "integrators": [0], "judges": [1]}
            self.state = {"pinned": []}
            self._runs = [
                {"id": "r1_a2r_verify", "kind": "repair_verify", "round": 1,
                 "status": "done", "repair_verify": {
                     "status": "done", "rows": 4, "blocked": 0,
                     "warnings": ["the repaired package still has 4 unresolved defect(s): RP-010"]}},
                {"id": "r1_a2r_repair", "kind": "revision_repair", "round": 1,
                 "status": "done", "produces": "a2r"}]

        def runs(self):
            return list(self._runs)

        def run(self, rid):
            return next((r for r in self._runs if r["id"] == rid), None)

        def round_get(self, r):
            return {"plan": {"rewrites": 0, "revises": 1, "integrators": 0}}

        def round_rec(self, r):
            return {"plan": {"rewrites": 0, "revises": 1, "integrators": 0}}

    warns = pp.revision_verify_warnings(Ctx(), 1)
    check("F25 a withheld candidate is labelled WITHHELD in the author warnings",
          len(warns) == 1 and "WITHHELD from the judge field" in warns[0]
          and "r1_a2r_verify" in warns[0], str(warns))
    p12 = (WS / "paper_pipeline_parts/p12_conflicts_decide.py").read_text(encoding="utf-8")
    check("F25 the warning report no longer says the candidate 'was still judged'",
          "The candidate was still judged" not in p12
          and "is WITHHELD from the judge field" in p12)


# ---------------------------------------------------------------- F26
def test_f26_one_judge_zero_conflict_wording():
    print("\n== F26: a zero-conflict one-judge round reports zero conflicts, not NOT APPLICABLE ==")
    data = {"round": 1, "generated": "now", "conflicts": [],
            "judges_per_version": 1,
            "counts": {"total": 0, "blocker": 0, "major": 0, "minor": 0}}
    md = pp.judge_conflicts_markdown(data)
    check("F26 markdown states zero conflicts and directed-pair independence",
          "NOT APPLICABLE" not in md and "zero conflicts detected" in md.lower()
          and "directed comparison pairs" in md and "not a clean bill" in md.lower(),
          md[:400])


# ---------------------------------------------------------------- F28
def test_f28_revision_token_mismatch_label():
    print("\n== F28: a filename/content token mismatch is labelled MISMATCH ==")
    mism = {"token": "0xa", "files": 88, "tokens_seen": ["0xb"], "consistent": False}
    check("F28 mismatch is not 'legacy/not applied'",
          "MISMATCH" in pp.revision_token_status_label(mism)
          and "0xb" in pp.revision_token_status_label(mism)
          and "legacy/not applied" not in pp.revision_token_status_label(mism))
    check("F28 absent filename token keeps the legacy label",
          pp.revision_token_status_label(
              {"token": "0xa", "tokens_seen": [], "consistent": False})
          == "legacy/not applied")
    check("F28 consistent token stays consistent",
          pp.revision_token_status_label(
              {"token": "0xa", "tokens_seen": ["a"], "consistent": True}) == "consistent")


# ---------------------------------------------------------------- F29/F30/F31
def test_f29_f30_f31_docs_contracts():
    print("\n== F29/F30/F31: deliverable validation, repair path and dropped verdict docs ==")
    readme = (WS / "README.md").read_text(encoding="utf-8")
    stages = (WS / "docs/agent-stages.html").read_text(encoding="utf-8")
    check("F29 README documents derived-PDF validation details",
          "DOCX XML + standalone .tex + derived PDFs" in readme
          and "Deliverable validation (DOCX XML + LaTeX + derived PDFs)" in readme
          and "%%EOF" in readme and "stale" in readme
          and "unresolved `??` reference markers" in readme)
    check("F30 README and agent-stages document revised_postrepair/REPAIR_LEDGER",
          "revised_postrepair/REPAIR_LEDGER.json" in readme
          and "revised/REPAIR_LEDGER.json" not in readme
          and "revised_postrepair/REPAIR_LEDGER.json|md" in stages
          and "revised/REPAIR_LEDGER.json|md" not in stages)
    check("F31 prompt and README list the dropped -- not in force verdict",
          "dropped -- not in force" in pp.DIFF_LEDGER_RULE
          and "dropped -- not in force" in readme)


# ---------------------------------------------------------------- F32
def test_f32_setup_prompt_writers_atomic_and_refuse_symlinked_sandbox():
    print("\n== F32: setup prompt writers are atomic and refuse a symlinked sandbox ==")
    root = scratch("fb_f32_")
    outside = scratch("fb_f32_outside_")
    (root / "template_rewrite").symlink_to(outside)

    class Ctx:
        def __init__(self):
            self.root, self.cfg, self.state = root, {}, {}

        def save_state(self):
            pass

    refused = False
    try:
        pp._stage_template_rewrite_sandbox(Ctx(), root / "src", {})
    except BaseException:                                          # noqa: BLE001
        refused = True
    check("F32 a symlinked template_rewrite sandbox is refused before any write",
          refused and list(outside.iterdir()) == [], str(list(outside.iterdir())))
    p09 = (WS / "paper_pipeline_parts/p09_setup.py").read_text(encoding="utf-8")
    check("F32 the three setup prompt writes use write_text_atomic",
          "(sb / PROMPT_FILE).write_text" not in p09
          and p09.count("write_text_atomic(") >= 3, str(p09.count("write_text_atomic(")))


# ---------------------------------------------------------------- F33
def test_f33_tracking_rewrite_refuses_symlinked_parent():
    print("\n== F33: tracking rewrite refuses a symlinked parent and writes atomically ==")
    root = scratch("fb_f33_")
    pkg = root / "pkg"
    pkg.mkdir()
    src = pkg / "main.tracking-original.tex"
    src.write_text("\\documentclass{article}\\begin{document}old\\end{document}\n",
                   encoding="utf-8")
    outside = scratch("fb_f33_outside_")
    outfile = outside / "main.tracking-original.tex"
    outfile.write_text("OUTSIDE-ORIGINAL\n", encoding="utf-8")
    (root / "tracking").mkdir()
    (root / "tracking" / "sub").symlink_to(outside)
    row = {"ok": True, "ext": ".tex", "tool": "latexdiff",
           "in_package": "pkg/main.tracking-original.tex",
           "out": "tracking/sub/main.tracking-original.tex",
           "baseline": "original", "revised_rel": "main.tex"}
    ctx = SimpleNamespace(root=root, cfg={}, state={})
    saved = (pp.read_text_bounded, pp.tex_visible_has_documentclass,
             pp.rewire_tracking_tex)
    pp.read_text_bounded = lambda p, limit=None: (
        "\\documentclass{article}\\begin{document}old\\end{document}\n")
    pp.tex_visible_has_documentclass = lambda t: True
    pp.rewire_tracking_tex = lambda text, src, refs, pkg_root=None: (
        "\\documentclass{article}\\begin{document}new\\end{document}\n",
        [("old", "new")])
    try:
        pp.compile_tracking_pdfs(ctx, {"comparisons": [row]}, quiet=True)
    finally:
        pp.read_text_bounded, pp.tex_visible_has_documentclass, pp.rewire_tracking_tex = saved
    check("F33 the rewrite refuses a symlinked parent and leaves the outside file intact",
          outfile.read_text(encoding="utf-8") == "OUTSIDE-ORIGINAL\n"
          and row.get("pdf_ok") is False
          and "symlinked directory" in str(row.get("pdf_error") or ""),
          f"outside={outfile.read_text(encoding='utf-8')!r} row={row}")


# ---------------------------------------------------------------- F35
def test_f35_eps_is_omitted_not_copied():
    print("\n== F35: EPS is omitted from the judge view, not copied as-is ==")
    root = scratch("fb_f35_")
    (root / "non-revised").mkdir(parents=True)
    (root / "non-revised" / "fig.eps").write_bytes(b"%!PS-Adobe-3.0\n%%Creator: Alice\n")

    class Ctx:
        def __init__(self):
            self.root = root
            self.state = {"judge_salt": "s" * 32, "runs": {}}
            self.cfg = {}
            self.pristine = root / "non-revised"
            self.runs_dir = root / "runs"

        def save_state(self):
            pass

    ctx = Ctx()
    view = root / "view"
    pp.build_judge_view(ctx, 1, pp.ORIGINAL_ID, view, time.time(), "seed|target")
    warnings = [w for rows in (ctx.state.get("view_transform_warnings") or {}).values()
                for w in rows]
    check("F35 the EPS is not copied and its omission is a named gap",
          list(view.rglob("*.eps")) == []
          and any("fig.eps" in w and "omitted from the judge view" in w for w in warnings),
          str(warnings))


# ---------------------------------------------------------------- F36
def test_f36_raw_data_figure_names_are_source_data():
    print("\n== F36: raw-data figure-named files classify as source-data-regeneration ==")
    check("F36 raw-data Figure_1.tsv and Fig. 2.png are source data",
          pp.manual_scope_of({"location": "raw-data/source_data/Figure_1.tsv"})
          == "source-data-regeneration"
          and pp.manual_scope_of({"location": "raw-data/source_data/Fig. 2.png"})
          == "source-data-regeneration"
          and pp.manual_scope_of({"location": "src/figures/Fig1.png"}) == "figure-redraw")


# ---------------------------------------------------------------- F53
def test_f53_residual_summary_marks_more():
    print("\n== F53: a residual list longer than six marks the remainder ==")
    root = scratch("fb_f53_")
    ctx = SimpleNamespace(
        root=root, cfg={},
        state={"runs": {"r1_cold_start_review": {
            "id": "r1_cold_start_review", "kind": "cold_start_review",
            "round": 1, "status": "done",
            "cold_start_review": {"findings": [f"X-{900 + i}" for i in range(34)],
                                  "mismatches": []}}}})
    items = pp.collect_residuals(ctx)["items"]
    check("F53 the 34-finding residual names six ids and '+28 more'",
          len(items) == 1 and "and 28 more" in items[0], str(items))


# ---------------------------------------------------------------- F54
def test_f54_anonymity_gaps_only_current_admitted_views():
    print("\n== F54: certification drops stale/historical judge-view warnings ==")
    ctx = SimpleNamespace(
        root=scratch("fb_f54_"),
        state={"judge_salt": "s" * 32,
               "runs": {"judge_t1_j1": {
                   "id": "judge_t1_j1", "kind": "judge", "round": 1,
                   "status": "done", "target_id": "orig",
                   "judge_index": 1, "label_map": {}}}},
        cfg={})
    seed = pp.judge_view_seed_for(ctx, 1, "orig", 1)
    active = "1:orig:" + hashlib.sha256((seed + "|target").encode()).hexdigest()[:12]
    ctx.state["view_transform_warnings"] = {
        "1:orig:stalehist": ["paper-refine.config.json.bak: .bak payload has no anonymizing "
                             "transform; omitted from the judge view"],
        active: ["submit.pdf: metadata could not be blanked; omitted from the judge view"],
    }
    cert = {"notes": []}
    pp.record_anonymity_gaps(ctx, cert)
    check("F54 stale config.bak history is excluded from certification",
          list(cert.get("anonymity_gaps") or {}) == ["submit.pdf"]
          and not any("config.json.bak" in n for n in cert["notes"]),
          str(cert))


def main():
    tests = [
        test_f02_second_archive_gets_distinct_entry,
        test_f03_m30_duplicate_seed_row_deletion_visible,
        test_f04_pkg17_settings_is_not_selection,
        test_f05_judge_view_omission_note_is_per_view,
        test_f06_embedded_emf_metadata_is_not_copied,
        test_f07_f08_pkg12_six_columns_and_full_gap_list,
        test_f09_pkg19_negated_recovery_not_claim,
        test_f10_pkg22_compatible_caveat_not_contradiction,
        test_f11_readme_mode_open_items,
        test_f12_f13_row_ids_and_collision_fallback,
        test_f15_f16_f17_f18_manifest_fields,
        test_f19_handoff_readme_source_and_count,
        test_f20_handoff_names_readme_under_readme_mode,
        test_f22_sibling_tables_same_escaping,
        test_f23_readme_checklist_is_bookkeeping,
        test_f24_f25_verification_gate_docs_and_warning_label,
        test_f26_one_judge_zero_conflict_wording,
        test_f28_revision_token_mismatch_label,
        test_f29_f30_f31_docs_contracts,
        test_f32_setup_prompt_writers_atomic_and_refuse_symlinked_sandbox,
        test_f33_tracking_rewrite_refuses_symlinked_parent,
        test_f35_eps_is_omitted_not_copied,
        test_f36_raw_data_figure_names_are_source_data,
        test_f53_residual_summary_marks_more,
        test_f54_anonymity_gaps_only_current_admitted_views,
    ]
    try:
        for fn in tests:
            try:
                fn()
            except Exception as exc:                               # noqa: BLE001
                check(f"{fn.__name__} raised", False,
                      f"{type(exc).__name__}: {exc}")
    finally:
        for d in TMPDIRS:
            shutil.rmtree(d, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} CHECK(S) FAILED: {', '.join(FAILS)}")
        return 1
    print("\nALL 2026-12-23b VERIFIED WAVE 1 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
