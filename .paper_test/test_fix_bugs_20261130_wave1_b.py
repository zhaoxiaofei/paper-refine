#!/usr/bin/env python3
"""Regression checks for the 2026-11-30 fix-bugs wave 1 (verified F003-F134).

One `[ok ]`/`[FAIL]` line per check, as `.paper_test/run_all.py` requires.
Run: python3 .paper_test/test_fix_bugs_20261130_wave1.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("fixbugs1130w1", str(WS / "paper_refine_pipeline.py"))
pp = importlib.util.module_from_spec(spec)
sys.modules["fixbugs1130w1"] = pp
spec.loader.exec_module(pp)

FAILS: list[str] = []
TMP: list[Path] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str = "fixbugs1130_") -> Path:
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMP.append(d)
    return d


def _mini_docx(path: Path, paragraphs=("Title", "Abstract", "Introduction")) -> Path:
    """A minimal OOXML package (the same container for .docx and .dotx)."""
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t xml:space="preserve">'
        + t.replace("&", "&amp;").replace("<", "&lt;")
        + "</w:t></w:r></w:p>" for t in paragraphs)
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
          'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.'
          'openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
            'relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            '</Relationships>')
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           f'<w:document xmlns:w="{ns}"><w:body>{body}</w:body></w:document>')
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", doc)
    return path


def test_pkg12() -> None:
    print("\n== PKG-12 statistics cells ==")
    cases = [
        (r"$2.00\times10^{-4}$", 2e-4),
        (r"<2.2\times10^{-16}", 2.2e-16),
        (r"$p < 10^{-4}$", 1e-4),
        ("$2.2 \\times 10^{\u221216}$", 2.2e-16),
        (r"$p \leq 0.5$", 0.5),
        (r"$p \le 10^{-4}$", 1e-4),
    ]
    for cell, want in cases:
        got = pp.parse_p_cell(cell)
        check(f"PKG-12 parses {cell!r}",
              got is not None and abs(got - want) <= abs(want) * 1e-9 + 1e-18, f"got {got!r}")
    check("scientific_cell_value honours its documented spelling",
          pp.scientific_cell_value(r"$2.00\times10^{-4}$") == 2e-4)
    try:
        got = pp.scientific_cell_value(r"$p<1\times10^{400}$")
        check("an overflowing exponent fails the row, not the scan", got is None, str(got))
    except OverflowError:
        check("an overflowing exponent fails the row, not the scan", False, "OverflowError")


def test_audit_gates() -> None:
    print("\n== review-audit gates ==")
    bad = {"dispositions": [{"id": "F-1", "verdict": "drop",
                             "reason": "I disagree with the finding entirely, it is wrong",
                             "evidence": "base/main.md:1"}], "adds": []}
    check("a dissent-only drop is refused", bool(pp.audit_artifact_problems(bad, ["F-1"])))
    thin = {"dispositions": [{"id": "F-1", "verdict": "confirm", "reason": "x",
                              "evidence": "y"}], "adds": []}
    check("a one-character confirm is refused", bool(pp.audit_artifact_problems(thin, ["F-1"])))
    base = scratch(); (base / "main.md").write_text("line1\nline2\n")
    fab = {"dispositions": [{"id": "F-1", "verdict": "confirm",
                             "reason": "the quoted sentence is present at the cited location",
                             "evidence": "base/does-not-exist.md:99999"}], "adds": []}
    check("a fabricated confirm locator is refused",
          bool(pp.audit_artifact_problems(fab, ["F-1"], base_dir=base)))
    drop = {"dispositions": [{"id": "F-1", "verdict": "Drop",
                              "reason": "a real refutation of the finding text here",
                              "evidence": "base/nope.md:1"}], "adds": []}
    check("a capitalised Drop still proves its locator", bool(pp.audit_drop_locator_problems(drop, base)))
    check("a JSON-list audit does not crash the locator reader",
          pp.audit_drop_locator_problems([{"id": "F-1"}], base) == [])


def test_m1b_and_ledger() -> None:
    print("\n== coverage and revision-ledger gates ==")
    for text in ("M1b rows: not a finding", "M1b rows: no finding", "M1b rows: different"):
        check(f"M1b coverage {text!r} is refused", pp._m1b_coverage_reason(text) is False)
    check("an M1b specific ground is accepted",
          pp._m1b_coverage_reason("M1b rows: all 25 are quoted article titles") is True)
    for row in ({"id": "F-1", "verdict": "confirmed", "final_status": "fixed",
                 "rationale": "x", "evidence": "x"},
                {"id": "F-1", "verdict": "confirmed", "final_status": "fixed",
                 "rationale": "ok", "evidence": "done"}):
        check(f"thin ledger cells {row['rationale']!r}/{row['evidence']!r} are missing",
              pp._ledger_rows_without_explanation([row]) != {})
    row = {"id": "F-1", "verdict": "confirmed", "final_status": "not fixed",
           "rationale": "reopened base/main.md:3", "evidence": "base/main.md:3"}
    check("a non-vocabulary final status is rejected", pp._ledger_rows_with_bad_final([row]) != {})
    row = {"id": "F-1", "verdict": "dropped-by-audit", "final_status": "fixed",
           "rationale": "reopened base/main.md:3", "evidence": "base/main.md:3"}
    check("dropped-by-audit must be discarded", pp._ledger_rows_with_bad_final([row]) != {})


def test_boilerplate() -> None:
    print("\n== disposition boilerplate ==")
    rows = [{"#": str(i), "rule": f"FMT-S{i}",
             "disposition": f"OK — see section {i} for the reason"} for i in range(25)]
    check("short templated closures are refused", bool(pp.disposition_artifact_problems(rows)))
    rows = [{"#": str(i), "rule": f"FMT-S{i}", "disposition": f"noted {i}"} for i in range(25)]
    check("a 'noted N' template is refused", bool(pp.disposition_artifact_problems(rows)))
    rows = [{"#": str(i), "rule": f"FMT-S{i}",
             "disposition": "ok — M1 macrophages were counted; the paragraph is unchanged"}
            for i in range(25)]
    check("M1 prose is not a named check", bool(pp.disposition_artifact_problems(rows)))


def test_cover_letter() -> None:
    print("\n== cover-letter gates ==")
    rows = [{"rule": "FMT-CL1", "location": "cover.docx",
             "disposition": "OK — the journal's author guidelines do NOT require this formatting"}]
    check("a negated override is refused", bool(pp.disposition_artifact_problems(rows)))
    rows = [{"rule": "FMT-CL1",
             "disposition": "OK — author guidelines (p.3): 'The cover letter must be prepared "
                            "in the journal template.'"}]
    check("a valid 'must' override is accepted", pp.disposition_artifact_problems(rows) == [])
    prof = pp.load_venue_profile("example-journal")
    check("a profile with no bound is not a venue guideline",
          pp._cover_source_is_venue_guideline(prof) is False)
    check("the judge prompt does not assert a missing cover limit",
          "cover-letter limit is the one the venue profile records"
          not in pp.m19_blocks(prof)["judge"])


def test_reader_guards() -> None:
    print("\n== malformed-input guards ==")
    sb = scratch(); (sb / "guided_review").mkdir()
    (sb / "guided_review" / "findings.json").write_text(json.dumps({"findings": 5}))
    check("a non-list findings member is tolerated",
          pp.findings_from_sandbox(sb, {}) == [])
    art = scratch() / "VISUAL_CHECK.md"
    art.write_text("I converted every document and visually inspected all pages; all look correct.")
    errs, warns = [], []
    orig = pp.visual_tools_available
    pp.visual_tools_available = lambda: False
    try:
        pp.check_visual_artifact(art, "VISUAL_CHECK.md", errs, warns, render_roots=[])
    finally:
        pp.visual_tools_available = orig
    check("a false visual claim with no renderer errors", bool(errs))


def test_atomic_and_utils() -> None:
    print("\n== atomic writer and diagnostics ==")
    d = scratch(); dst = d / "out.txt"; tmp = pp.tmp_path_for(dst)

    def writer(f):
        f.write("LEGITIMATE")
        os.unlink(tmp)
        Path(tmp).write_text("ATTACKER-CONTROLLED")
    try:
        pp._atomic_write_bytes(tmp, dst, writer)
        check("a swapped temp is refused", False, "no error")
    except OSError:
        check("a swapped temp is refused", not dst.exists() or dst.read_text() != "ATTACKER-CONTROLLED")
    led = scratch() / "REPLACEMENT_LEDGER.md"
    led.write_text("```json\n" + "[" * 20000 + "]" * 20000 + "\n```\n")
    try:
        _exc, probs = pp._template_ledger_exceptions(led)
        check("deep JSON is a recorded problem", bool(probs))
    except RecursionError:
        check("deep JSON is a recorded problem", False, "RecursionError")
    t = time.time()
    got = pp._edit_distance_at_most("a" * 6000, "a" * 5999 + "b", 2)
    elapsed = time.time() - t
    check("the edit distance is banded", got and elapsed < 1.0, f"{elapsed:.3f}s")
    _ok, note = pp.caption_gate({"error": "RuntimeError: boom"})
    check("a failed caption scan is not clean", "not verified" in note)
    root = scratch(); (root / "human-review-feedback").mkdir(); (root / "raw-data").mkdir()
    (root / "human-review-feedback" / "reviewer.csv").write_text("a,b\n1,2\n")
    (root / "raw-data" / "measured.csv").write_text("a,b\n3,4\n")
    tables = [rel for rel, _ in pp.data_table_texts([(root, "", None)])]
    check("review feedback is not a number producer",
          "human-review-feedback/reviewer.csv" not in tables and "raw-data/measured.csv" in tables)
    check("a failed format scan is not clean",
          pp.format_note({"error": "RuntimeError: boom"}).startswith("not verified"))


def test_corpus() -> None:
    print("\n== corpus identity and evidence areas ==")
    rows = [{"rule": "PKG-11", "document": "raw-data/b.tsv"}]
    check("PKG-11 is evidence-only", pp.mark_evidence_only_advisory(rows) == 1
          and rows[0].get("advisory") is True)
    rows = [{"rule": "PKG-12", "document": "raw-data/t.tex", "advisory": True, "gap": True}]
    check("an already-advisory evidence gap is counted",
          pp.mark_evidence_only_advisory(rows) == 1 and rows[0].get("evidence_only") is True)
    check("an unreadable SVG is omitted from the judge view",
          pp._judge_view_omission(["not a readable SVG document; metadata left as is"]))
    check("an EPS residual-metadata note is omitted",
          pp._judge_view_omission(["EPS vector metadata (creator/date/document data) is not "
                                   "sanitized; metadata left as is in the judge view"]))
    sb = scratch() / "runs" / "r1_a2_revise"; (sb / "revised").mkdir(parents=True)
    (sb / "revised" / pp.MARKER_FILE).write_text("{}")
    pp.archive_stale_marker(sb, "r1_a2_revise", "revise")
    check("an alt-dir stale marker is archived", not (sb / "revised" / pp.MARKER_FILE).exists())
    # R01: the helper's kind parameter is only useful when the LAUNCHER passes
    # it; the added check above passed even though no production call site did.
    sb = scratch() / "runs" / "r1_a2_revise"; (sb / "revised").mkdir(parents=True)
    (sb / "PROMPT.md").write_text("prompt")
    (sb / "revised" / pp.MARKER_FILE).write_text("{}")
    rec = {"id": "r1_a2_revise", "kind": "revise", "round": 1, "status": "pending"}
    res = pp._execute_attempt_raw(sb, rec, [sys.executable, "-c", "print('ok')"], 30)
    check("R01 the launch itself archives a stale stage-dir marker",
          res.get("rc") == 0 and not (sb / "revised" / pp.MARKER_FILE).exists(),
          f"rc={res.get('rc')!r} marker={(sb / 'revised' / pp.MARKER_FILE).exists()}")
    dotx = scratch() / "journal-template.dotx"
    _mini_docx(dotx)
    rec = pp.extract_official_template(dotx)
    check("R02 a .dotx official template is parsed, not skipped",
          not rec.get("skipped")
          and any(s.get("title") == "Abstract" for s in rec.get("sections") or []),
          str(rec)[:240])
    m = scratch(); name = pp.PIPELINE_MODULE_FILES[0]
    (m / name).write_text("print(1)\n"); os.chmod(m / name, 0o000)
    try:
        check("an unreadable module is a sentinel",
              pp.module_manifest(m).get(name) == "<unreadable>")
    finally:
        os.chmod(m / name, 0o644)


def test_ledger_claims() -> None:
    """R05: executable checks for the ledger rows that claimed this suite."""
    print("\n== ledger-claimed regression checks ==")
    # F017: a read-only evidence DOCX is carried byte-for-byte, never restyled.
    tmp = scratch()
    src = tmp / "pkg"
    evidence = src / "raw-data" / "measure.docx"
    _mini_docx(evidence)
    before = evidence.read_bytes()
    tpl = tmp / "template.docx"
    _mini_docx(tpl)
    dest = tmp / "out"
    rep = pp.rebuild_package_from_templates({"main": tpl}, src, dest)
    copied = dest / "raw-data" / "measure.docx"
    entry = next((f for f in rep.get("files") or []
                  if f.get("file") == "raw-data/measure.docx"), {})
    check("F017 an evidence DOCX is copied byte-for-byte",
          rep.get("ok") is True and copied.is_file() and copied.read_bytes() == before
          and entry.get("kind") == "copied"
          and "read-only evidence area" in str(entry.get("note")),
          f"ok={rep.get('ok')!r} entry={entry!r}")
    # F016: invalidation clears the stop record it supersedes, and keeps an
    # earlier one.
    root = scratch()
    class _StopCtx:
        pass
    _StopCtx.root = root
    _StopCtx.reports_dir = root / "reports"
    _StopCtx.reports_dir.mkdir()
    _StopCtx.state = {"stopped_early": {"after_round": 1}, "pinned": []}
    _StopCtx.rounds_count = lambda self: 1
    _StopCtx.round_rec = lambda self, r: {"status": "done"}
    _StopCtx.runs = lambda self, **kw: []
    _StopCtx.log = lambda self, *a, **k: None
    _StopCtx.save_state = lambda self: None
    pp.invalidate_from_round(_StopCtx(), 1, "test")
    cleared = "stopped_early" not in _StopCtx.state
    _StopCtx.state["stopped_early"] = {"after_round": 0}
    pp.invalidate_from_round(_StopCtx(), 1, "test")
    check("F016 invalidation clears a stale stop record and keeps an earlier one",
          cleared and (_StopCtx.state.get("stopped_early") or {}).get("after_round") == 0,
          str(_StopCtx.state))
    # F084: the documented `set-venue --profile FILE` needs no separate id.
    tmp = scratch()
    src = tmp / "src"
    src.mkdir()
    (src / "ms.md").write_text("Abstract\n\n" + "word " * 20
                               + "\n\nIntroduction\n\n" + "text " * 50 + "\n")
    root = tmp / "root"
    setup = subprocess.run(
        [sys.executable, str(WS / "paper_refine_pipeline.py"), "setup", "--source", str(src),
         "--root", str(root), "--rounds", "1", "--judges", "1", "--rewrites", "1",
         "--revises", "0", "--format-fix", "off", "--zotero", "off"],
        capture_output=True, text=True)
    profile = WS / "venue_profiles" / "example-journal.json"
    selected = subprocess.run(
        [sys.executable, str(WS / "paper_refine_pipeline.py"), "set-venue", "--root", str(root),
         "--profile", str(profile)], capture_output=True, text=True)
    cfg = json.loads((root / "pipeline_config.json").read_text())
    check("F084 set-venue --profile derives the venue id from the file",
          setup.returncode == 0 and selected.returncode == 0
          and cfg.get("venue") == "example-journal",
          f"setup={setup.returncode} selected={selected.returncode} "
          f"venue={cfg.get('venue')!r} {(selected.stdout + selected.stderr)[-200:]}")
    # F114: the bare status refusal is non-retryable; 5xx stays retryable.
    check("F114 a bare 401/403 refusal is non-retryable",
          pp.agent_error_is_non_retryable("HTTP 403 Forbidden")
          and pp.agent_error_is_non_retryable("401 Unauthorized: token expired")
          and not pp.agent_error_is_non_retryable("500 Internal Server Error")
          and not pp.agent_error_is_non_retryable("the request timed out"))
    # F125: decide's coverage is derived from every round the TODO prints.
    root = scratch()
    class _CoverageCtx:
        pass
    _CoverageCtx.reports_dir = root / "reports"
    _CoverageCtx.reports_dir.mkdir()
    (_CoverageCtx.reports_dir / "round1_judge_conflicts.json").write_text(
        json.dumps({"round": 1, "conflicts": []}))
    fails = pp.judge_conflict_coverage_failures(_CoverageCtx(), 2)
    check("F125 an absent round report is a decision-level coverage failure",
          len(fails) == 1 and fails[0].startswith("round 2:"), str(fails))


def test_pools() -> None:
    print("\n== pooled tables and PKG-14/15 ==")
    root = scratch()
    (root / "stats_pooled.tsv").write_text("method\tn_units\tmean\nAneuFinder\t9\t69.37\n")
    (root / "stats_pooled_units.tsv").write_text(
        "method\tvalue\n" + "".join("AneuFinder\t80.94\n" for _ in range(21)))
    rows = pp.scan_pooled_table_mismatches(root)
    check("a generic pooled table is checked",
          any(r.get("rule") == "PKG-15" and not r.get("gap") for r in rows), str(rows)[:200])
    root = scratch(); (root / "raw-data").mkdir()
    (root / "raw-data" / "editor_decision.txt").write_text(
        "Title: Deep learning for ploidy inference in single cells\n"
        "Editorial Decision -A-24-2026\nThank you for your submission.\n")
    (root / "cover_letter.md").write_text(
        "Deep learning for ploidy inference in single cells\n\n"
        "This work has not been submitted previously and is not under consideration elsewhere.\n")
    rows = pp.scan_prior_submission_disclosure(root)
    check("a Markdown cover letter is audited",
          any(r.get("rule") == "PKG-14" for r in rows), str(rows)[:200])


def test_judge_and_response() -> None:
    print("\n== judge discovery, basis and response gates ==")
    # R03: decide's coverage set must be the TODO's set (all rounds 1..R), and
    # a malformed report is as unaudited as an absent one.
    root = scratch()
    class _CoverageCtx:
        pass
    _CoverageCtx.reports_dir = root / "reports"
    _CoverageCtx.reports_dir.mkdir()
    (_CoverageCtx.reports_dir / "round1_judge_conflicts.json").write_text("{not json")
    (_CoverageCtx.reports_dir / "round2_judge_conflicts.json").write_text(
        json.dumps({"round": 2, "conflicts": []}))
    fails = pp.judge_conflict_coverage_failures(_CoverageCtx(), 3)
    check("R03 coverage covers incomplete and malformed rounds like the TODO",
          len(fails) == 2 and "round 1" in fails[0] and "round 3" in fails[1], str(fails))
    comp = {"score": 2, "basis": "none",
            "resolved": [{"check": "M4", "tier": "correctness", "severity": "major",
                          "evidence": "abstract says n=12 but table has 13"}], "introduced": []}
    errs, _ = pp.judge_basis_problems(comp, "c0", strict=True)
    check("strict basis:none with a ledger errors", bool(errs))
    sb = scratch(); dd = sb / "judge_review" / "discovery"; dd.mkdir(parents=True)
    rows = "\n".join(f"| seed-{i} | clean -- checked: main.md |" for i in range(5))
    (dd / "target.md").write_text("| candidate | disposition |\n|---|---|\n" + rows
                                  + "\n| seed-x | clean -- checked: main.md (X-001) |\n")
    (dd / "v1.md").write_text("| candidate | disposition |\n|---|---|\n" + rows + "\n")
    (sb / "scores.json").write_text(json.dumps({"comparisons": [{
        "opponent_label": "v1",
        "resolved": [{"check": "X-001", "tier": "completeness", "severity": "major",
                      "evidence": "missing item"}]}]}))
    _e, w = pp.judge_discovery_problems(sb, {"kind": "judge", "label_map": {"a": "v1"}})
    check("a clean-row X mention does not define a finding",
          any("never defines" in x for x in w), str(w)[:200])
    out = scratch(); (out / "DIFF_LEDGER.md").write_text(
        "| # | donor | size | artifact | finding effect | verdict | revalidated |\n"
        "|---|---|---|---|---|---|---|\n"
        "| 1 | wstruct1 |  | integrated/x.md | F-1 addressed | port | yes |\n")
    rep = pp.integration_ledger_report(out, ["wstruct1"], False)
    check("an empty integration size is invalid", bool(rep.get("invalid_size")))
    sb = scratch(); (sb / "target").mkdir(); (sb / "target" / "main.md").write_text("x")
    (sb / "response").mkdir()
    (sb / "response" / "RESPONSE_TO_REVIEWERS.md").write_text(
        "## R1-1\n\n**Comment:** \"Fix units.\"\n\n**Response:** We fixed it.\n")
    (sb / "response" / "response_map.json").write_text(json.dumps({"rows": [{
        "id": "R1-1", "status": "addressed", "response": "We fixed it."}]}))
    errs = pp.response_local_problems(sb)
    check("an addressed row with no change is refused",
          any("cites no change" in e for e in errs), str(errs)[:200])
    (sb / "response" / "response_map.json").write_text(json.dumps({"rows": [{
        "id": "R1-1", "status": "addressed", "response": "We fixed it.",
        "changes": [{"file": "code/x.py"}]}]}))
    errs = pp.response_local_problems(sb)
    check("a code/ change cite is refused", any("code/" in e for e in errs), str(errs)[:200])


def test_response_audit_and_repair() -> None:
    print("\n== response audit and bounded repair ==")
    base = scratch()
    audit = {"rows": [{"id": "R1-1", "verdict": "defective", "reason": "a real reason here",
                       "evidence": "x", "defects": [{
                           "type": "unsupported-claim", "location": "response:1",
                           "wrong": "We added a table.", "correct": "We ran a sensitivity analysis.",
                           "basis": "x"}]}]}
    check("a one-character response basis is refused",
          bool(pp.response_audit_artifact_problems(audit, ["R1-1"], base)))
    sb = scratch(); (sb / "base").mkdir(); (sb / "base" / "sub").mkdir()
    (sb / "base" / "sub" / "a.md").write_text("x"); (sb / "outside.txt").write_text("x")
    check("a planned-change path cannot escape base/",
          not pp._planned_path_in_base(sb, "sub/../../outside.txt")
          and pp._planned_path_in_base(sb, "sub/a.md"))
    sb = scratch()
    for name in ("response", "response_prerepair"):
        (sb / name).mkdir()
        (sb / name / "response_map.json").write_text(json.dumps({"rows": [{
            "id": "R1-1", "changes": "We added a table of units."}]}))
    before = ("## R1-1\n\n**Comment:** \"Please explain.\"\n\n**Response:** We added a table "
              "of units.\n\n**Planned changes:** none\n")
    after = before + "\nWe ran a sensitivity analysis.\n"
    (sb / "response" / "RESPONSE_TO_REVIEWERS.md").write_text(after)
    (sb / "response_prerepair" / "RESPONSE_TO_REVIEWERS.md").write_text(before)
    (sb / "response_repair").mkdir()
    (sb / "response_repair" / "REPAIR_LEDGER.json").write_text(json.dumps({
        "round": 1,
        "rows": [{"id": "R1-1", "audit_verdict": "defective", "verdict": "confirmed",
                  "action": "corrected", "reason": "applied the audited replacement",
                  "evidence": "response/RESPONSE_TO_REVIEWERS.md:5"}],
        "counts": {"input": 1, "kept": 0, "corrected": 1, "rejected": 0}, "residual": ""}))
    audit = {"rows": [{"id": "R1-1", "verdict": "defective", "reason": "unsupported claim",
                       "evidence": "response:1", "defects": [{
                           "type": "unsupported-claim",
                           "location": "response/RESPONSE_TO_REVIEWERS.md:5",
                           "wrong": "We added a table of units.",
                           "correct": "We ran a sensitivity analysis.",
                           "basis": "the final package has no table"}]}]}
    errs = pp.response_repair_ledger_problems(sb, audit, {"R1-1"})
    check("an appended replacement does not excuse the wrong claim",
          any("still present" in e for e in errs), str(errs)[:200])
    check("a coverage `examined` boolean is refused",
          bool(pp._coverage_problems([{"file": "f.txt", "examined": True, "note": "checked the staged file"}],
                                     [], "audit.json")))


def test_concern_ids() -> None:
    print("\n== concern ids and reconciliation ==")
    fb = scratch(); (fb / "concerns").mkdir()
    (fb / "concerns" / "JF_concerns.json").write_text(json.dumps({"concerns": [{
        "id": "R1-1", "quote": "Fix units.", "disposition": "to-fix",
        "source": "x", "author": "r"}]}))

    class _Ctx:
        def run(self, rid):
            return {"id": rid, "sandbox": str(fb)}

        def sandbox_of(self, rec):
            return fb
    sb = scratch(); (sb / "guided_review").mkdir()
    (sb / "guided_review" / "concerns_reconciled.json").write_text(json.dumps(
        [{"id": "R1-1", "status": "manual", "rationale": "needs author measurement"}]))
    errs = pp.journal_review_coverage_problems(_Ctx(), {"round": 1}, sb, {"findings": []})
    check("a bare reconciliation list is accepted",
          not any("does not parse" in e for e in errs), str(errs)[:200])
    sb2 = scratch(); (sb2 / "guided_review").mkdir()
    (sb2 / "guided_review" / "findings.json").write_text(json.dumps({"findings": [{
        "check": "JF", "concern": "R1-1", "evidence": "Fix units.",
        "location": "main.md:1", "severity": "Major", "category": 0,
        "status": "resolvable"}]}))
    data = {"concerns": [{"id": "R1-1", "quote": "Fix units.",
                          "disposition": "to-fix"}]}
    ferrs, _fw, _c = pp.concerns_finding_list_problems(sb2, data)
    check("an id-less scoped finding is refused", any("has no `id`" in e for e in ferrs))
    sb3 = scratch(); (sb3 / "feedback").mkdir()
    (sb3 / "concerns").mkdir()
    (sb3 / "concerns" / "JF_concerns.json").write_text(json.dumps({"concerns": [{
        "id": "R1:1", "source": "human.txt", "author": "r",
        "quote": "Fix units.", "concern": "units", "response_type": "manuscript"}]}))
    errs, _w = [], []
    pp.journal_ledger_problems(pp.Ctx(sb3), sb3, errs, _w)
    check("an unparseable concern id is refused", any("not representable" in e for e in errs))


def test_cli_docs_and_scripts() -> None:
    print("\n== policy readers, count_words and scripts ==")
    def dies(fn):
        try:
            fn()
            return False
        except SystemExit:
            return True
    from types import SimpleNamespace
    check("an unknown zotero mode dies",
          dies(lambda: pp.zotero_mode_of(SimpleNamespace(cfg={"zotero": "ofl"}))))
    check("an unknown execution profile dies",
          dies(lambda: pp.execution_profile_of(SimpleNamespace(cfg={"execution_profile": "mediumm"}))))
    md = scratch() / "manuscript.md"
    md.write_text("# T\n\n## Abstract\n\n" + " ".join(["word"] * 20)
                  + "\n\n## Introduction\n\n" + " ".join(["word"] * 50) + "\n")

    def run_count(profile):
        pf = scratch() / "p.json"
        pf.write_text(json.dumps(profile))
        return subprocess.run([sys.executable,
                               str(WS / "paper-skills/paper-review/scripts/count_words.py"),
                               str(md), "--venue-profile", str(pf), "--json"],
                              capture_output=True, text=True)
    r = run_count({"id": "nocount", "article_types": [{"id": "article", "label": "Article",
                   "length_limits": {"abstract": {"base": None, "relaxation": None},
                                     "main_text": {"base": None, "relaxation": None}}}]})
    data = json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip().startswith("{") else {}
    counting = (data.get("counting") or {}).get("main_text") or {}
    check("a no-counting profile counts every section",
          counting.get("excludes") == [] and "no counting convention" in str(counting.get("source")),
          str(counting)[:160])
    r = run_count({"id": "topfallback", "default_article_type": "article",
                   "article_types": [{"id": "article", "label": "Article",
                                      "length_limits": {"abstract": {"base": None, "relaxation": None},
                                                        "main_text": {"base": None, "relaxation": None}}}],
                   "length_limits": {"abstract": {"base": 100, "relaxation": 1.0},
                                     "main_text": {"base": 1000, "relaxation": 1.0}}})
    data = json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip().startswith("{") else {}
    check("the venue-level length fallback is applied",
          (data.get("caps") or {}).get("abstract") == 100
          and (data.get("caps") or {}).get("main text") == 1000, str(data.get("caps")))
    r = subprocess.run([sys.executable, str(WS / ".paper_test/run_all.py"),
                        "--engine", "python", "-j", "0", "--only",
                        "test_layout_integrity_2026_1019"],
                       capture_output=True, text=True)
    check("-j 0 is a usage error", r.returncode == 2 and "positive integer" in r.stdout + r.stderr)


def main() -> int:
    test_pkg12()
    test_audit_gates()
    test_m1b_and_ledger()
    test_boilerplate()
    test_cover_letter()
    test_reader_guards()
    test_atomic_and_utils()
    test_corpus()
    test_ledger_claims()
    test_pools()
    test_judge_and_response()
    test_response_audit_and_repair()
    test_concern_ids()
    test_cli_docs_and_scripts()
    for d in TMP:
        shutil.rmtree(d, ignore_errors=True)
    print()
    if FAILS:
        print(f"FAILED ({len(FAILS)}): " + ", ".join(FAILS))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
