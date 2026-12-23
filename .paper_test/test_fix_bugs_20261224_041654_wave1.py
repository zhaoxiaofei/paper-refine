#!/usr/bin/env python3
"""Regression checks for the 2026-12-24 041654 verified-findings fix-bugs wave 1."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
TMPDIRS = []
FAILS = []


def scratch(prefix: str) -> Path:
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def load(name: str, path: Path):
    sys.path.insert(0, str(Path(path).resolve().parent))
    try:
        spec = importlib.util.spec_from_file_location(name, str(path))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.pop(0)


PP = load("fb1224_pp", WS / "paper_refine_pipeline.py")
SCRIPTS = WS / "paper-skills" / "paper-review" / "scripts"
MW = load("fb1224_mw", SCRIPTS / "manuscript_words.py")


# ---------------------------------------------------------------- F01/F03/F04/F06/F07
def test_latex_parser():
    print("\n== F01/F03/F04/F06/F07: shared LaTeX source parsing ==")
    t = MW.latex_source_text("\\begin{verbatim}\ncode\n\\end {verbatim}\nREAL PROSE")
    check("F01 spaced \\end {verbatim} does not blank following prose",
          "REAL PROSE" in t, repr(t))
    t = MW.latex_source_text("\\begin {verbatim}\ncode\n\\end {verbatim}\nREAL PROSE")
    check("F01 spaced \\begin {verbatim} is still verbatim",
          "code" not in t and "REAL PROSE" in t, repr(t))
    t = MW.latex_source_text(
        "\\begin{verbatim}a\\end{verbatim}\\begin{verbatim}b\\end{verbatim} TAIL")
    check("F01 multiple verbatim pairs on one line all blanked",
          "verbatim" not in t and "a" not in t and "b" not in t and "TAIL" in t,
          repr(t))
    t = MW.latex_source_text("\\begin{verbatim*}\ncode\n\\end{verbatim*}\nPROSE")
    check("F03 starred verbatim environment is blanked",
          "code" not in t and "PROSE" in t, repr(t))
    t = MW.latex_source_text("\\begin{Verbatim*}\ncode\n\\end{Verbatim*}\nPROSE")
    check("F03 starred Verbatim environment is blanked",
          "code" not in t and "PROSE" in t, repr(t))
    t = MW.latex_source_text("\\lstinline[language=Python]|print(\"x % y\")| TAIL")
    check("F04 lstinline optional argument with % sample is blanked, tail kept",
          "print" not in t and "TAIL" in t and "%" not in t, repr(t))
    t = MW.latex_source_text("\\lstinline{print(\"x % y\")} TAIL")
    check("F04 braced lstinline with % sample is blanked, tail kept",
          "print" not in t and "TAIL" in t and "%" not in t, repr(t))
    t = MW.latex_source_text("\\verb1foo1 TAIL")
    check("R04 a digit-delimited inline verb is still blanked",
          "foo" not in t and "TAIL" in t, repr(t))
    t = MW.latex_source_text("\\verb*1foo%bar1 TAIL")
    check("R04 a starred digit-delimited inline verb is blanked before comments",
          "foo" not in t and "%" not in t and "TAIL" in t, repr(t))

    tmp = scratch("fb1224_f06_")
    tex = tmp / "main.tex"
    tex.write_text("First \\verb|50%| real trailing prose.\n", encoding="utf-8")
    paras = PP.text_source_paragraphs(tex)
    joined = " ".join(paras)
    check("F06 text_source_paragraphs keeps prose after an inline \\verb with %",
          "real trailing prose" in joined and "50%" not in joined, repr(paras))

    src = tmp / "src"
    src.mkdir()
    doc = ("\\documentclass{article}\n\\begin{document}\n"
           "\\begin{abstract}\nAbstract words here.\n\\end{abstract}\n"
           "\\section{Introduction}\nProse words here in main.\n")
    (src / "main.tex").write_text(
        doc + "\\begin{verbatim}\n\\input{child}\n\\end{verbatim}\n"
        "\\end{document}\n", encoding="utf-8")
    (src / "child.tex").write_text(
        doc + "Child prose words here.\n\\end{document}\n", encoding="utf-8")
    res = PP.scan_lengths_in_sources([(src, "", set())], profile=None)
    check("F07 child referenced only inside verbatim is counted as its own document",
          any(d.endswith("child.tex") for d in res.get("documents") or []),
          repr(res.get("documents")))


# ---------------------------------------------------------------- F15/F17/F21
def test_f15_f17_f21_manual_todo_and_caveat():
    print("\n== F15/F17/F21: concise location match, validated ranking, page-scoped caveat ==")
    finding = {"id": "F-001", "severity": "critical", "check": "M23",
               "location": "submit/mainText.docx:10"}
    desc = "F-001 — correct the abstract wording in the main text"
    rows = [{"TODO item ID": "T-001", "importance": "minor", "author_action": "X",
             "description": desc}]
    out = PP.manual_todo_csv_rows(rows, {"F-001": finding})
    check("F15 a finding located only on generic main-manuscript words keeps its severity",
          out and out[0]["severity"] == "critical", str(out))
    text = "| TODO item ID | importance | author_action | description |\n|---|---|---|---|\n"
    src = (text + "| T-001 | bogus | X | wording |\n| T-001 | major | X | wording |\n")
    valid = [{"id": "T-001", "importance": "major", "action": "X",
              "description": "wording"}]
    rendered = PP._replace_manual_todo_table(text, valid,
                                             source_table_lines=src.splitlines())
    check("F17 a malformed duplicate source row does not replace the validated row",
          "| T-001 | major | X | wording |" in rendered
          and "bogus" not in rendered, rendered)
    check("F21 a page-scoped template-unavailable caveat is not global",
          PP._visual_caveat_is_global(
              "Page 4 visual template render was unavailable; all other pages were checked.")
          is False)
    check("F21 a whole-artifact template-unavailable caveat stays global",
          PP._visual_caveat_is_global("The visual template render was unavailable.") is True)


# ---------------------------------------------------------------- F08/F19/F20
def test_f08_f18_f19_f20_pkg_scans_and_open_items():
    print("\n== F08/F18/F19/F20: PKG-12 corpus names/tables, open_items, textless PDF ==")
    tmp = scratch("fb1224_f08_")
    latex = ("\\begin{table}\\caption{Means with p < 0.05 and 95\\% CI excluding 0}"
             "\\begin{tabular}{llllll}\n"
             "method & label & n & p & r & CI\\\\\n"
             "A & 5 & 10 & 0.05 & 0.2 & 0.1-0.3\\\\\n"
             "\\end{tabular}\\end{table}\n")
    got = {}
    for name in ("main.tex", "main.tex.txt", "main.ltx.txt"):
        d = tmp / name
        d.mkdir()
        (d / name).write_text(latex, encoding="utf-8")
        got[name] = [(r.get("rule"), r.get("gap"), r.get("line"))
                     for r in PP.scan_mcb_rule_conflicts(d)]
    check("F08 converted .tex.txt/.ltx.txt names parse like the LaTeX original",
          got["main.tex"] and got["main.tex.txt"] == got["main.tex"]
          and got["main.ltx.txt"] == got["main.tex"], str(got))

    md = ("Methods: we used p < 0.05 and 95% CI excluding 0 throughout.\n\n"
          "Table 1. Descriptive means (p <= 0.05, 95% CI excluding 0).\n\n"
          "| method | label | n | p | r | CI |\n|---|---|---|---|---|---|\n"
          "| A | 5 | 10 | 0.05 | 0.2 | 0.1-0.3 |\n")
    d = tmp / "md"
    d.mkdir()
    (d / "doc.md").write_text(md, encoding="utf-8")
    check("F19 an unrelated methods sentence does not flip a Markdown table caption",
          PP.scan_mcb_rule_conflicts(d) == [])

    for _label, _md in (
        ("below",
         "| method | label | n | p | r | CI |\n|---|---|---|---|---|---|\n"
         "| A | 5 | 10 | 0.05 | 0.2 | 0.1-0.3 |\n\n"
         "Table 1. Means (p < 0.05, 95% CI excluding 0).\n"),
        ("above_prose_between",
         "Table 1. Means (p < 0.05, 95% CI excluding 0).\n\n"
         "Methods prose here.\n\n"
         "| method | label | n | p | r | CI |\n|---|---|---|---|---|---|\n"
         "| A | 5 | 10 | 0.05 | 0.2 | 0.1-0.3 |\n"),
    ):
        _d = tmp / f"md_cap_{_label}"
        _d.mkdir()
        (_d / "doc.md").write_text(_md, encoding="utf-8")
        _rows = PP.scan_mcb_rule_conflicts(_d)
        check(f"R03 a table caption {_label} the table still binds its MCB rule",
              any(r.get("rule") == "PKG-12" and not r.get("gap") for r in _rows),
              str(_rows)[:300])
    _d = tmp / "md_cap_below_nonstrict"
    _d.mkdir()
    (_d / "doc.md").write_text(
        "| method | label | n | p | r | CI |\n|---|---|---|---|---|---|\n"
        "| A | 5 | 10 | 0.05 | 0.2 | 0.1-0.3 |\n\n"
        "Table 1. Means (p <= 0.05, 95% CI excluding 0).\n", encoding="utf-8")
    check("R03 a below-table non-strict caption is not misread as strict",
          PP.scan_mcb_rule_conflicts(_d) == [])

    # F18: malformed non-list open_items members
    oi = {"items": "abc", "discarded": {"x": 1}}
    check("F18 open_items_text does not iterate a scalar member",
          PP.open_items_text(oi) == "")
    ready = PP.package_readiness({"open_items": oi}, {})
    check("F18 package_readiness fails closed with a named member problem",
          ready.get("submission_ready") is False
          and any("not a list" in str(f.get("detail")) for f in ready.get("findings") or []),
          str(ready.get("findings"))[:300])
    ctx = type("C", (), {"root": tmp})()
    try:
        readme = PP.final_clean_readme_text(ctx, {}, {},
                                            {"open_items": oi})
        crash = None
    except Exception as exc:                                    # noqa: BLE001
        readme, crash = "", exc
    check("F18 final_clean_readme_text survives a scalar items member",
          crash is None, repr(crash))
    check("F18 final_clean_manifest names malformed items/discarded members",
          len(PP.open_items_member_problems(oi)) == 2
          and all("not a list" in p for p in PP.open_items_member_problems(oi)),
          str(PP.open_items_member_problems(oi)))

    # F20: textless PDF main manuscript
    d = tmp / "pdf"
    d.mkdir()
    pdf = (b"%PDF-1.4\n1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n"
           b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n"
           b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>endobj\n"
           b"trailer<< /Root 1 0 R >>\n%%EOF\n")
    (d / "main.pdf").write_bytes(pdf)
    docs = PP._package_document_texts(d)
    check("F20 a textless PDF is recorded as a named read gap",
          docs.gaps and "main.pdf" in docs.gaps[0] and "no extractable text" in docs.gaps[0],
          str(docs.gaps))
    rows = PP.scan_single_cell_citation_mismatch(d)
    check("F20 PKG-23 returns a named coverage gap for a textless main PDF",
          len(rows) == 1 and rows[0].get("rule") == "PKG-23"
          and rows[0].get("gap") is True and "main.pdf" in str(rows[0].get("detail")),
          str(rows)[:300])


# ---------------------------------------------------------------- F09/F10
def test_f09_f10_selfcheck_parity():
    print("\n== F09/F10: repair selfcheck enforces location/author/comment/span ==")
    tmp = scratch("fb1224_f09_")
    sb = tmp / "r1_concern_repair"
    (sb / "feedback" / "files").mkdir(parents=True)
    (sb / "feedback" / "text").mkdir(parents=True)
    (sb / "feedback" / "files" / "human-review-feedback__a.txt").write_text("raw")
    (sb / "feedback" / "text" / "human-review-feedback__a.txt.txt").write_text(
        "Reviewer 1: The sample is too small for the main claim.")
    (sb / "feedback" / "CONCERN_SEED.json").write_text(json.dumps(
        {"files": ["human-review-feedback/a.txt"], "llm_files": []}))
    concern = {"id": "C1", "source": "human-review-feedback/a.txt",
               "author": "Reviewer 99",
               "quote": "The sample is too small for the main claim.",
               "summary": "sample too small", "action": "text",
               "manuscript_location": "base/missing.md:1",
               "disposition": "to-fix", "evidence_needed": ""}
    (sb / "concerns").mkdir()
    (sb / "concerns" / "JF_concerns.json").write_text(json.dumps(
        {"concerns": [concern]}))
    (sb / "base").mkdir()
    (sb / "base" / "present.md").write_text("x")
    (sb / "concern_audit").mkdir()
    (sb / "concern_audit" / "CONCERN_AUDIT.json").write_text(json.dumps(
        {"round": 1, "rows": [{"id": "C1", "verdict": "confirmed", "defects": [],
                               "reason": "checked the generated ledger row",
                               "evidence": "ledger row C1 and quote"}]}))
    (sb / "concern_repair").mkdir()
    (sb / "concern_repair" / "REPAIR_LEDGER.json").write_text(json.dumps(
        {"round": 1, "rows": [{"id": "C1", "audit_verdict": "confirmed",
                               "verdict": "confirmed", "action": "kept",
                               "reason": "re-read the generated ledger row and quote",
                               "evidence": "concern C1 quote matches a.txt"}],
         "counts": {"input": 1, "kept": 1, "corrected": 0, "merged": 0,
                    "dropped": 0, "rejected": 0}}))
    (sb / "_pipeline_done.json").write_text(json.dumps(
        {"stage": "concerns", "run_id": "r1_concern_repair", "round": 1,
         "status": "complete"}))
    _ok, errs, _w = PP.sandbox_selfcheck(sb, "concern_repair",
                                         "r1_concern_repair", 1)
    check("F09 concern_repair selfcheck reports the unresolvable location",
          any("does not resolve to a regular file" in e for e in errs),
          str(errs)[:400])
    check("F09 concern_repair selfcheck reports the unsupported author",
          any("author the cited source does not support" in e for e in errs),
          str(errs)[:400])

    sb2 = tmp / "r1_response_repair"
    (sb2 / "feedback" / "files").mkdir(parents=True)
    (sb2 / "feedback" / "text").mkdir(parents=True)
    (sb2 / "feedback" / "files" / "editor.txt").write_text("raw")
    (sb2 / "feedback" / "text" / "editor.txt.txt").write_text(
        "Reviewer 1: fix the claim")
    (sb2 / "feedback" / "CONCERN_SEED.json").write_text(json.dumps(
        {"files": ["editor.txt"], "llm_files": []}))
    (sb2 / "concerns").mkdir()
    (sb2 / "concerns" / "JF_concerns.json").write_text(json.dumps({"concerns": [{
        "id": "R1-1", "source": "editor.txt", "author": "Reviewer 1",
        "quote": "fix the claim", "summary": "fix the claim", "action": "text",
        "manuscript_location": "target/ms.md:1", "disposition": "to-fix",
        "evidence_needed": ""}]}))
    (sb2 / "target").mkdir()
    (sb2 / "target" / "ms.md").write_text("old wording new wording\n")
    letter = ("## R1-1\n\n**Comment:** \"we invented these reviewer words\"\n\n"
              "**Response:** We fixed it.\n\n**Changes:** ms.md:1\n")
    rmap = {"rows": [{"id": "R1-1", "status": "addressed",
                      "response": "We fixed it.",
                      "changes": [{"file": "ms.md", "location": "line 1",
                                   "before": "old wording", "after": "new wording"}]}]}
    for d in ("response", "response_prerepair"):
        (sb2 / d).mkdir()
        (sb2 / d / "RESPONSE_TO_REVIEWERS.md").write_text(letter)
        (sb2 / d / "response_map.json").write_text(json.dumps(rmap))
    (sb2 / "response_audit").mkdir()
    (sb2 / "response_audit" / "RESPONSE_AUDIT.json").write_text(json.dumps(
        {"round": 1, "rows": [{"id": "R1-1", "verdict": "confirmed", "defects": [],
                               "reason": "checked response letter block",
                               "evidence": "letter block R1-1 and map row"}]}))
    (sb2 / "response_repair").mkdir()
    (sb2 / "response_repair" / "REPAIR_LEDGER.json").write_text(json.dumps(
        {"round": 1, "rows": [{"id": "R1-1", "audit_verdict": "confirmed",
                               "verdict": "confirmed", "action": "kept",
                               "reason": "re-read the response block and map row",
                               "evidence": "block R1-1 and package target"}],
         "counts": {"input": 1, "kept": 1, "corrected": 0, "rejected": 0}}))
    (sb2 / "_pipeline_done.json").write_text(json.dumps(
        {"stage": "response", "run_id": "r1_response_repair", "round": 1,
         "status": "complete"}))
    _ok2, errs2, _w2 = PP.sandbox_selfcheck(sb2, "response_repair",
                                            "r1_response_repair", 1)
    check("F10 response_repair selfcheck rejects a non-verbatim Comment quotation",
          any("Comment quotation is not verbatim" in e for e in errs2),
          str(errs2)[:400])
    # Unsupported change span (after text not in target) is also reported.
    rmap_bad = {"rows": [dict(rmap["rows"][0], changes=[{
        "file": "ms.md", "location": "line 1", "before": "old wording",
        "after": "text never written"}])]}
    for d in ("response", "response_prerepair"):
        (sb2 / d / "response_map.json").write_text(json.dumps(rmap_bad))
    _ok3, errs3, _w3 = PP.sandbox_selfcheck(sb2, "response_repair",
                                            "r1_response_repair", 1)
    check("F10 response_repair selfcheck rejects an unsupported change span",
          any("after" in e and "not present" in e or "revised text" in e
              for e in errs3), str(errs3)[:400])


# ---------------------------------------------------------------- F13/F23/F32
def test_f13_f23_f32_archive_fallback_identity():
    print("\n== F13/F23/F32: later archive record, legacy hand-off fail-closed, 7-hex ==")
    tmp = scratch("fb1224_f13_")
    root = tmp / "r"
    runs = root / "runs"
    sb = runs / "r1_w1"
    sb.mkdir(parents=True)
    (sb / "a.txt").write_text("a")

    class Ctx:
        def __init__(self):
            self.root, self.runs_dir = root, runs
            self.state, self.cfg = {}, {}

        def sandbox_of(self, rec):
            return runs / rec["id"]

        def log(self, *a):
            pass

    ctx = Ctx()
    rec = {"id": "r1_w1", "kind": "rewrite", "round": 1, "status": "failed",
           "attempts_done": 1, "attempts_log": [], "sandbox": "runs/r1_w1",
           "max_turns": 5, "turn_cap_hit": True, "turn_cap_enforced": True,
           "agent_session_id": "old-session"}
    ctx.state["runs"] = {"r1_w1": rec}
    entry = PP.record_attempt(ctx, rec, False, ["old error"], ["old warning"])
    entry.update({"started": "2020-01-01T00:00:00Z",
                  "finished": "2020-01-01T00:02:03Z", "duration": 123.4})
    first = PP.move_failed_sandbox(ctx, rec)
    sb.mkdir(parents=True)
    (sb / "a.txt").write_text("new generation")
    second = PP.move_failed_sandbox(ctx, rec)
    recj = json.loads((second / "record.json").read_text(encoding="utf-8"))
    check("F13 a later-generation archive inherits no stale timing/session/cap fields",
          second != first
          and all(recj.get(k) is None for k in
                  ("started", "finished", "duration", "agent_session_id",
                   "max_turns", "turn_cap_hit", "turn_cap_enforced")),
          str({k: recj.get(k) for k in ("attempt", "started", "finished",
                                        "duration", "agent_session_id", "max_turns",
                                        "turn_cap_hit", "turn_cap_enforced")}))

    # F23: symlinked legacy MANUAL_STEPS.md fails closed and readiness sees it.
    root2 = tmp / "r23"
    runs2 = root2 / "runs"
    rev = runs2 / "r1" / "revised"
    rev.mkdir(parents=True)
    (root2 / "state.json").write_text("{}")
    target = tmp / "hostname"
    target.write_text("secret\n")
    os.symlink(target, rev / "MANUAL_STEPS.md")

    class Ctx2:
        def __init__(self):
            self.root, self.runs_dir = root2, runs2
            self.state = {"runs": {"r1": {"id": "r1", "kind": "revise",
                                          "sandbox": "runs/r1"}}}
            self.cfg = {}

    old_cpr = PP.champion_producing_run
    PP.champion_producing_run = lambda c, f: {"id": "r1", "kind": "revise"}
    try:
        info = PP.collect_open_review_items(Ctx2(), {})
    finally:
        PP.champion_producing_run = old_cpr
    check("F23 a symlinked legacy hand-off checklist fails closed with an error",
          bool(info.get("error")) and info.get("manual_steps_unreadable") is True
          and "symlink" in str(info.get("error")), str(info)[:300])
    ready = PP.package_readiness({"open_items": info}, {})
    check("F23 readiness consumes the unreadable hand-off flag",
          ready.get("submission_ready") is False,
          str(ready.get("findings"))[:300])

    check("F32 a legacy 7-hex document token folds to the format identity",
          PP._seed_document_identity("main-e831b80.docx") == "main.docx"
          and PP.format_row_document_identity("main-e831b80.docx") == "main.docx")
    check("F32 a legacy 7-hex attachment name stays distinct",
          PP._seed_document_identity("fig-1234567.png") == "fig-1234567.png"
          and PP._seed_document_identity("fig-1234568.png") == "fig-1234568.png"
          and PP.format_row_document_identity("fig-1234567.png") == "fig-1234567.png",
          str((PP._seed_document_identity("fig-1234567.png"),
               PP.format_row_document_identity("fig-1234567.png"))))
    for _att in ("fig-e831b80.png", "fig-abcdef0.png", "fig-deadbee.png"):
        _seed = PP._seed_document_identity(_att)
        _fmt = PP.format_row_document_identity(_att)
        check(f"R02 legacy 7-hex attachment {_att} keeps its identity in both helpers",
              _seed == _att and _fmt == _att, f"seed={_seed!r} fmt={_fmt!r}")


# ---------------------------------------------------------------- F12/F16/F25/F26/F29/F30/F33/F35/F38
def test_f12_f16_f25_f26_f29_f30_f33_f35_f38():
    print("\n== F12/F16/F25/F26/F29/F30/F33/F35/F38: guards, sanitizer, manifest ==")
    for bad in ([], "", 0, False):
        check(f"F12 falsy non-object decision {bad!r} is reported",
              any("decision is not an object" in p
                  for p in PP.manifest_record_problems({"schema": 1, "decision": bad})))
    check("F16 the stale Ctx.load acceptance comment is corrected",
          "Ctx.load accepts a judge record without judge_index"
          not in (WS / "paper_pipeline_parts" / "p05_state_corpus.py").read_text(
              encoding="utf-8"))
    tmp = scratch("fb1224_f25_")
    (tmp / "revision_report.json").write_text(json.dumps({"removed_files": [
        {"file": "submit/manuscript.pdf", "finding": "F-001", "reason": "r"},
        {"file": "submit/Figure1.pdf", "finding": "F-001", "reason": "r"},
        {"file": "submit/notes.md", "finding": "F-001", "reason": "r"},
        {"file": "submit/main.tex", "finding": "F-001", "reason": "r"}]}))
    removed = PP.declared_removed_files(tmp)
    check("F25 a mandatory main PDF is blocked while auxiliary notes.md is exempt",
          "submit/manuscript.pdf" not in removed
          and "submit/main.tex" not in removed
          and "submit/notes.md" in removed
          and "submit/Figure1.pdf" in removed, str(removed))

    pkg = tmp / "docx"
    pkg.mkdir()
    xml = ('<?xml version="1.0" encoding="UTF-16"?><w:document xmlns:w="http://'
           'schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
           '<!DOCTYPE x [<!ENTITY a "SECRET">]><w:p><w:r><w:t>&a;</w:t></w:r>'
           '</w:p></w:body></w:document>').encode("utf-16-le")
    with zipfile.ZipFile(pkg / "bad.docx", "w") as z:
        z.writestr("word/document.xml", xml)
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0"?><Types xmlns="http://schemas.'
                   'openxmlformats.org/package/2006/content-types"/>')
    with zipfile.ZipFile(pkg / "bad.docx") as z:
        part = PP._docx_xml_part(z, "word/document.xml")
    check("F26 a BOM-less UTF-16 DOCTYPE/ENTITY part is refused",
          part is None and PP._docx_paragraphs(pkg / "bad.docx") is None,
          repr(part))

    sb = tmp / "judge"
    dd = sb / "judge_review" / "discovery"
    dd.mkdir(parents=True)
    (dd / "target.md").write_text(
        "| candidate | category | severity | location | evidence | notes | explanation | disposition |\n"
        "|---|---|---|---|---|---|---|---|\n"
        "| c1 | 2 | major | main.docx:12 | `some quoted text` | | A reader cannot verify the sample size | finding |\n")
    (dd / "L1.md").write_text(
        "| candidate | category | severity | location | evidence | explanation | disposition |\n"
        "|---|---|---|---|---|---|---|\n"
        "| c1 | 2 | major | a.docx:1 | `quote one` | explained one | finding |\n"
        "| c2 | - | - | b.docx:1 | - | checked clean | clean -- checked: b.docx |\n"
        "| c3 | - | - | c.docx:1 | - | checked clean | clean -- checked: c.docx |\n"
        "| c4 | - | - | d.docx:1 | - | checked clean | clean -- checked: d.docx |\n"
        "| c5 | - | - | e.docx:1 | - | checked clean | clean -- checked: e.docx |\n")
    errs, _w = PP.judge_discovery_problems(sb, {"label_map": {"L1": "v"}})
    check("F29 a finding row with empty notes and filled explanation passes",
          not any("finding` row without" in e for e in errs), str(errs)[:300])

    # F30 existing valid key in a read-only state dir
    import hashlib
    root = tmp / "f30root"
    (root / "non-revised").mkdir(parents=True)
    (root / "state.json").write_text("{}")
    xdg = tmp / "xdg"
    keydir = xdg / "paper-refine" / "write-receipt-keys"
    keydir.mkdir(parents=True)
    token = hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()
    key = keydir / (token + ".key")
    key.write_bytes(b"K" * 32)
    os.chmod(key, 0o600)
    keydir.chmod(0o500)
    old_xdg = os.environ.get("XDG_STATE_HOME")
    os.environ["XDG_STATE_HOME"] = str(xdg)
    try:
        sel = PP._write_receipt_key_path(root / "non-revised")
        key_bytes = PP._write_receipt_key(root / "non-revised")
    finally:
        keydir.chmod(0o700)
        if old_xdg is None:
            os.environ.pop("XDG_STATE_HOME", None)
        else:
            os.environ["XDG_STATE_HOME"] = old_xdg
    check("F30 an existing valid key in a read-only state dir is selected",
          sel == key and key_bytes == b"K" * 32, f"{sel} vs {key}")

    # F35 XMP namespace in SVG
    svg = (b'<svg xmlns="http://www.w3.org/2000/svg" '
           b'xmlns:xmp="http://ns.adobe.com/xap/1.0/"><rect/>'
           b'<xmp:CreatorTool>SECRET_AUTHOR</xmp:CreatorTool>'
           b'<g xmp:CreatorTool="SECRET_AUTHOR"/></svg>')
    out, notes = PP._sanitize_svg_bytes(svg)
    check("F35 XMP creator element/attribute is stripped or gap-noted",
          (out is None and notes) or b"SECRET_AUTHOR" not in out,
          f"out={out!r} notes={notes}")

    # F38 malformed identities member in the seed snapshot
    root38 = tmp / "f38"
    (root38 / "reports" / "seed_evidence").mkdir(parents=True)
    (root38 / "reports" / "seed_evidence" / "r1_guided_review.json").write_text(
        json.dumps({"version": 1, "identities": ["bad"]}))
    base = root38 / "runs" / "r1_guided_review" / "base"
    base.mkdir(parents=True)
    (base / "main.md").write_text("We studied BRCA1 expression.\n")
    ctx38 = type("C", (), {
        "root": root38, "cfg": {"placeholder_lookup": "off", "venue": "generic"},
        "state": {}, "reports_dir": root38 / "reports"})()
    try:
        gene_ids = PP._review_gene_identities(ctx38, base)
        pins = PP.review_seeded_row_pins(ctx38, base)
        crash = None
    except Exception as exc:                                    # noqa: BLE001
        gene_ids, pins, crash = None, {}, exc
    gene_pin = (pins.get("artifacts/GENE_LEDGER.md") or [{}])[0]
    check("F38 a malformed identities member does not crash and records a pin gap",
          crash is None and gene_ids is None and bool(gene_pin.get("error")),
          f"crash={crash!r} pin={gene_pin}")

    # F33 copy-back includes zotero_fields and remaps it after re-tokenization
    root33 = tmp / "f33"
    sb33 = root33 / "runs" / "r1_a2r"
    (sb33 / "revised").mkdir(parents=True)
    class Ctx33:
        def __init__(self):
            self.root = root33
            self.cfg = {}
            self.state = {}

        def sandbox_of(self, rec):
            return sb33

        def run(self, rid):
            return {}

    rec33 = {"id": "r1_a2r", "kind": "revision_repair", "round": 1,
             "revision_repair_source": {}, "last_duration": 0}
    olds = {k: getattr(PP, k) for k in (
        "structured_output_problems", "_revision_plan_rows",
        "revision_repair_result", "_chain_index", "revise_vid", "rid_for_fresh",
        "postcheck_revise", "drop_inherited_tracking_copies",
        "apply_revision_token_to_dir", "revision_token_for_dir",
        "_retarget_repair_plan")}
    PP.structured_output_problems = lambda ctx, rec: []
    PP._revision_plan_rows = lambda sb: []
    PP.revision_repair_result = lambda rec, sb, rows, res: {"status": "done"}
    PP._chain_index = lambda rec: 1
    PP.revise_vid = lambda i: "a2"
    PP.rid_for_fresh = lambda r, v: "r1_a2"
    def _fake_postcheck_revise(ctx, check, marker_rec=None, check_selfreport=True):
        check["zotero_fields"] = {"files": ["revised/main-0xold.docx"],
                                  "checked": 1}
        return True, [], [], None
    PP.postcheck_revise = _fake_postcheck_revise
    PP.drop_inherited_tracking_copies = lambda d: []
    PP.apply_revision_token_to_dir = lambda d: {
        "ok": True, "token": "0xabcdef123456",
        "renames": {"revised/main-0xold.docx": "revised/main-0xabcdef123456.docx"}}
    PP.revision_token_for_dir = lambda d: {"consistent": True,
                                           "token": "0xabcdef123456"}
    PP._retarget_repair_plan = lambda sb, renames: None
    try:
        ok33, errs33, _w33, _ = PP.postcheck_revision_repair(Ctx33(), rec33)
    finally:
        for k, v in olds.items():
            setattr(PP, k, v)
    zf = rec33.get("zotero_fields") or {}
    check("F33 zotero_fields is copied back and remapped after tokenization",
          ok33 is True and "0xabcdef123456" in str(zf)
          and "0xold" not in str(zf), f"ok={ok33} errs={errs33} zf={zf}")


# ---------------------------------------------------------------- F28/F36/F37
def test_f28_f36_f37_display_forms_and_review_scripts():
    print("\n== F28/F36/F37: set-* display forms read-only; --out symlink guards; table escaping ==")
    tmp = scratch("fb1224_f28_")
    src = tmp / "source"
    src.mkdir()
    (src / "submit-main.md").write_text("# Title\n\nBody.\n")
    (src / "raw-data").mkdir()
    (src / "raw-data" / "data.tsv").write_text("a\n1\n")
    root = tmp / "root"
    setup = subprocess.run(
        [sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
         "--source", str(src), "--root", str(root), "--rounds", "1",
         "--venue", "generic"], capture_output=True, text=True, timeout=300)
    check("F28 setup builds the test root", setup.returncode == 0,
          (setup.stdout + setup.stderr)[-200:])
    for args in (["set-dedup-mode", "--show"], ["set-revision-mode"],
                 ["set-author-to-complete", "--show"], ["set-placeholder-file"],
                 ["set-tiebreak-defect-floor", "--show"],
                 ["set-champion-select", "--show"],
                 ["set-cold-start-review", "--show"]):
        for f in list(root.glob(".recovery")) + list(root.glob("RECOVERY.md*")):
            shutil.rmtree(f) if f.is_dir() else f.unlink()
        r = subprocess.run(
            [sys.executable, str(WS / "paper_refine_pipeline.py"), *args,
             "--root", str(root)], capture_output=True, text=True, timeout=300)
        check(f"F28 {args[0]} display form leaves the root untouched",
              r.returncode == 0 and not (root / ".recovery").exists()
              and not (root / "RECOVERY.md").exists(),
              f"rc={r.returncode} {(r.stdout + r.stderr)[-120:]}")

    # F36 all five review-report scripts refuse a symlinked --out root
    root36 = tmp / "f36"
    work = root36 / "work"
    (work / "corpus").mkdir(parents=True)
    (work / "corpus" / "main.txt").write_text(
        "The NASA mission used MRI and DNA in 2020 (Smith et al., 2020). "
        "We measured 12.5 mg at 0.05.\n")
    victim = root36 / "victim"
    victim.mkdir()
    outlink = root36 / "outlink"
    os.symlink(victim, outlink)
    scripts = WS / "paper-skills" / "paper-review" / "scripts"
    cases = [
        ("extract_acronyms.py", ["--work", str(work), "--out", str(outlink)]),
        ("extract_citations.py", ["--work", str(work), "--out", str(outlink)]),
        ("extract_numbers.py", ["--work", str(work), "--out", str(outlink)]),
        ("extract_occurrences.py", ["--work", str(work), "--term", "NASA",
                                    "--out", str(outlink)]),
        ("enumerate_conventions.py", ["--work", str(work), "--out", str(outlink)]),
    ]
    for script, args in cases:
        r = subprocess.run([sys.executable, str(scripts / script), *args],
                           capture_output=True, text=True, timeout=120)
        written = [p.relative_to(victim).as_posix()
                   for p in victim.rglob("*") if p.is_file()]
        check(f"F36 {script} refuses a symlinked --out directory",
              r.returncode != 0 and not written,
              f"rc={r.returncode} written={written} {(r.stdout + r.stderr)[-120:]}")

    # R01: a symlinked ANCESTOR of --out (and --work) must be refused too.
    victim_nested = root36 / "victim_nested"
    victim_nested.mkdir()
    ancestor_link = root36 / "ancestor_link"
    os.symlink(victim_nested, ancestor_link)
    for _i, (script, _args) in enumerate(cases):
        _out = ancestor_link / f"sub{_i}"
        if script == "extract_occurrences.py":
            _run_args = ["--work", str(work), "--term", "NASA", "--out", str(_out)]
        else:
            _run_args = ["--work", str(work), "--out", str(_out)]
        r = subprocess.run([sys.executable, str(scripts / script), *_run_args],
                           capture_output=True, text=True, timeout=120)
        written = [p.relative_to(victim_nested).as_posix()
                   for p in victim_nested.rglob("*") if p.is_file()]
        check(f"R01 {script} refuses a symlinked ancestor of --out",
              r.returncode != 0 and not written,
              f"rc={r.returncode} written={written} {(r.stdout + r.stderr)[-120:]}")

    victim_work = root36 / "victim_work"
    (victim_work / "actualwork" / "corpus").mkdir(parents=True)
    (victim_work / "actualwork" / "corpus" / "main.txt").write_text(
        "The NASA mission used MRI and DNA in 2020 (Smith et al., 2020). "
        "We measured 12.5 mg at 0.05.\n")
    work_link = root36 / "work_link"
    os.symlink(victim_work, work_link)
    for _i, (script, _args) in enumerate(cases):
        _work = work_link / "actualwork"
        _out = root36 / f"out_work_{_i}"
        if script == "extract_occurrences.py":
            _run_args = ["--work", str(_work), "--term", "NASA", "--out", str(_out)]
        else:
            _run_args = ["--work", str(_work), "--out", str(_out)]
        r = subprocess.run([sys.executable, str(scripts / script), *_run_args],
                           capture_output=True, text=True, timeout=120)
        check(f"R01 {script} refuses a symlinked ancestor of --work",
              r.returncode != 0 and not _out.exists(),
              f"rc={r.returncode} out_exists={_out.exists()} "
              f"{(r.stdout + r.stderr)[-120:]}")

    # R01 also applies to a symlinked ancestor of an explicit --corpus root.
    _corpus_via_link = work_link / "actualwork" / "corpus"
    _out_c = root36 / "out_corpus"
    r = subprocess.run(
        [sys.executable, str(scripts / "enumerate_conventions.py"),
         "--work", str(work), "--corpus", str(_corpus_via_link),
         "--out", str(_out_c)],
        capture_output=True, text=True, timeout=120)
    check("R01 enumerate_conventions.py refuses a symlinked ancestor of --corpus",
          r.returncode != 0 and not _out_c.exists(),
          f"rc={r.returncode} out_exists={_out_c.exists()} "
          f"{(r.stdout + r.stderr)[-120:]}")

    # F37 decision table escapes pipe-containing family/variant cells
    ec = load("fb1224_ec", scripts / "enumerate_conventions.py")
    outd = root36 / "conv"
    outd.mkdir()
    rows = [{"family": "A|B", "variant": "alpha|beta", "document": "main.txt",
             "line": 1, "excerpt": "x"}]
    candidates = [{"key": "a|b", "forms": ["a|b"], "counts": {"a|b": 1},
                   "examples": {"a|b": [("main.txt", 1, "x")]},
                   "occurrences": {"a|b": [("main.txt", 1, "x")]}}]
    ec.write_outputs(rows, candidates, [], str(outd))
    dec_lines = (outd / "STYLE_CONVENTIONS.md").read_text(encoding="utf-8").splitlines()
    data_lines = [ln for ln in dec_lines if ln.startswith("|")]
    six = all(len(PP._manual_md_cells(ln)) == 6 for ln in data_lines)
    check("F37 every decision-table row keeps six Markdown cells",
          len(data_lines) >= 3 and six, "\n".join(data_lines[:5]))

if __name__ == "__main__":
    test_latex_parser()
    test_f15_f17_f21_manual_todo_and_caveat()
    test_f08_f18_f19_f20_pkg_scans_and_open_items()
    test_f09_f10_selfcheck_parity()
    test_f13_f23_f32_archive_fallback_identity()
    test_f12_f16_f25_f26_f29_f30_f33_f35_f38()
    test_f28_f36_f37_display_forms_and_review_scripts()
    for d in TMPDIRS:
        shutil.rmtree(d, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} FAILURE(S): {FAILS}")
        sys.exit(1)
    print("\nALL OK")
