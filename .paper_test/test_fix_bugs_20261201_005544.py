#!/usr/bin/env python3
"""Regression checks for the 2026-12-01 00:55:44 fix-bugs wave (F01-F63).

Run:  python3 .paper_test/test_fix_bugs_20261201_005544.py

Every check names the verified candidate it pins. The candidates came from
`debug_runs/20261201-005544/02_verify_findings/verified_findings/`; each was
re-validated on this tree before its patch, and the check below is the minimal
runtime proof that the defect is gone (a static check is used where the fixed
surface is a call-site contract or a prompt/CLI invariant).
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
FAILS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = load("fix_bugs_pipeline_1201", WS / "paper_refine_pipeline.py")
fmt = load("fix_bugs_docx_1201", WS / "paper_docx_format.py")


TMPDIRS = []


def scratch(prefix):
    # Track every tree so main() can remove it: an untracked mkdtemp left ~200
    # scratch directories behind after a full run (F141).
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


class Cfg:
    def __init__(self, cfg):
        self.cfg = cfg


def test_coverage_and_audit():
    print("\n== F01/F03/F07/F08/F09/F10/F11/F21/F55: audit + coverage gates ==")
    sb = scratch("fb_f01_")
    (sb / "concerns").mkdir()
    (sb / "concerns" / "JF_concerns.json").write_text(json.dumps({"concerns": [
        {"id": "C1", "quote": "x", "source": "human-review-feedback/a.txt",
         "severity": "Major", "category": 0, "disposition": "must_fix"}]}))
    ok, errs, _w = pp.sandbox_selfcheck(sb, "concerns", "", 1)
    check("F01 concerns pre-flight requires CONCERN_SEED.json",
          any("CONCERN_SEED" in e for e in errs), str(errs)[:160])

    check("F02 recorded submit_code off is off", pp.submit_code_value("off") is False)
    check("F02 recorded submit_code on is on", pp.submit_code_value("on") is True)

    sbf = scratch("fb_f03_")
    (sbf / "guided_review/artifacts").mkdir(parents=True)
    (sbf / "guided_review/findings.json").write_text(json.dumps({"findings": [{
        "id": "JF-1", "check": "JF", "concern": "C1", "evidence": "quote",
        "location": "base/x", "severity": "Major", "category": False,
        "status": "resolvable"}]}))
    (sbf / "guided_review/artifacts/JF_concerns.md").write_text("x")
    ferrs, _fw, _cnt = pp.concerns_finding_list_problems(
        sbf, {"concerns": [{"id": "C1", "disposition": "to-fix", "quote": "quote"}]})
    check("F03 category:false is rejected, not read as 0",
          any("category" in e for e in ferrs), str(ferrs)[:160])

    p09 = (WS / "paper_pipeline_parts/p09_setup.py").read_text()
    check("F05 the banner renders no-timeout without a trailing s",
          '_timeout_shown = f"{timeout}s" if timeout else "none"' in p09)

    check("F14 a non-list concerns_reconciled `rows` is a named error",
          "`rows` is not a list" in
          (WS / "paper_pipeline_parts/p07_stage_quality_journal.py").read_text())

    sbm = scratch("fb_f16_")
    mp = sbm / pp.JOURNAL_RESPONSE_MAP_REL
    mp.parent.mkdir(parents=True, exist_ok=True)
    mp.write_text('{"rows": 5}')
    merrs = pp.response_local_problems(sbm)
    check("F16 a non-list response map `rows` is a named error",
          any("not a list" in e for e in merrs), str(merrs)[:160])

    p25 = (WS / "paper_pipeline_parts/p25_write_quality.py").read_text()
    check("F19 the selected-quality reader validates round/verify_only/repair",
          '("id", "kind", "output", "round", "verify_only", "repair")' in p25)
    p05 = (WS / "paper_pipeline_parts/p05_state_corpus.py").read_text()
    check("F20 the revision-token warning gates on doc_hex_tokens",
          'info.get("doc_hex_tokens") and not info.get("consistent")' in p05)

    docx2pdf = (WS / "docx2pdf.sh").read_text()
    docxcompare = (WS / "docxcompare.sh").read_text()
    check("F40 the PDF cleanup trap is installed before the path conversion",
          docx2pdf.index("trap _cleanup_partial EXIT")
          < docx2pdf.index('wslpath -w "$PDF_TMP"'))
    check("F40 the compare cleanup trap is installed before win_path",
          docxcompare.index("trap _cleanup_partial EXIT")
          < docxcompare.index('win_path "$OUTPUT_TMP"'))

    check("F42 a middle initial is not a sentence boundary",
          fmt.split_sentences("This is J. Smith. He works here.")
          == ["This is J. Smith.", "He works here."])
    check("F42 a label before a one-letter token still ends the sentence",
          fmt.split_sentences("See Group A. The next result follows.")
          == ["See Group A.", "The next result follows."])
    check("F46 a subject+verb is not hyphenated",
          fmt.hyphen_attributive_re("copy number").search(
              "the copy number increases") is None)
    check("F46 an attributive noun is still hyphenated",
          fmt.hyphen_attributive_re("copy number").search(
              "the copy number analysis") is not None)

    base = scratch("fb_f07_")
    (base / "main.md").write_text("a\nb\n")
    check("F07 a HH:MM quote is not a file:line locator",
          pp._audit_drop_locator_problem("F1", "12:30", base) == "")
    check("F07 a real missing locator is still rejected",
          bool(pp._audit_drop_locator_problem("F1", "nope.md:1", base)))

    check("F08 none-of-the-checks-were-deferred is clean",
          pp._coverage_reason_named("none of the checks were deferred") is True)
    check("F08 not-a-single-row-was-skipped is clean",
          pp._coverage_reason_named("not a single row was skipped") is True)
    check("F09 the count form accepts the same clean wording",
          pp._coverage_disposition_ok("0 findings -- no rows skipped") is True)

    row = {"id": "F-1", "status": "confirmed",
           "rationale": "reopened base/main.md:12 and confirmed",
           "evidence": "base/main.md:12 quotes the claim"}
    check("F10 a status spelling of the verdict is not also an invalid final status",
          pp._ledger_rows_with_bad_final({"rows": [row]}, ["F-1"]) == {})
    check("F10 the same row counts as a re-verification",
          pp._ledger_rows_without_reverification({"rows": [row]}, ["F-1"]) == set())
    dropped = {"id": "F-2", "status": "dropped-by-audit", "final_status": "fixed"}
    check("F21 a dropped-by-audit row under `status` must still be discarded",
          bool(pp._ledger_rows_with_bad_final({"rows": [dropped]}, ["F-2"])))
    two_col = {"id": "F-3", "status": "confirmed", "final_status": "fixed",
               "rationale": "reopened base/main.md:12 and confirmed the claim",
               "evidence": "base/main.md:12 quotes the claim"}
    check("F10 a two-column status/final_status row is a re-verification",
          pp._ledger_rows_without_reverification({"rows": [two_col]}, ["F-3"]) == set())
    check("F10 the same two-column row has a valid final status",
          pp._ledger_rows_with_bad_final({"rows": [two_col]}, ["F-3"]) == {})
    dropped_ok = {"id": "F-4", "status": "dropped-by-audit",
                  "final_status": "discarded",
                  "rationale": "the audit removed the finding; evidence is in audit/",
                  "evidence": "audit/audit.json: the finding was dropped by the audit"}
    check("F21 a dropped-by-audit row under `status` with discarded passes",
          pp._ledger_rows_with_bad_final({"rows": [dropped_ok]}, ["F-4"]) == {})
    check("F21 the same dropped-by-audit row keeps its R1 verdict",
          pp._ledger_rows_without_reverification({"rows": [dropped_ok]}, ["F-4"]) == set())
    ledger_sb = scratch("fb_f10_ledger_")
    (ledger_sb / "revision_report.json").write_text(json.dumps(
        {"rows": [two_col, dropped_ok]}), encoding="utf-8")
    _errs, _warns = pp.revision_ledger_problems(
        ledger_sb, ["F-3", "F-4"], 2, rel="revision_report.json")
    check("F10/F21 the two-column rows pass the whole ledger gate",
          _errs == [], str(_errs)[:240])

    check("F11 the marker is writable at the sandbox root",
          pp._repair_path_writable(Path("_pipeline_done.json"), "revise") is True)
    check("F11 the marker is NOT writable under base/",
          pp._repair_path_writable(Path("base/_pipeline_done.json"), "revise") is False)
    check("F11 the transcript is NOT writable under non-revised/",
          pp._repair_path_writable(Path("non-revised/_agent.log"), "revise") is False)
    guard_sb = scratch("fb_f11_nested_")
    (guard_sb / "guided_review").mkdir()
    (guard_sb / "guided_review" / "findings.json").write_text("{}")
    nested_log = guard_sb / "guided_review" / "_agent.log"
    nested_log.write_text("before\n")
    guard = {"kind": "revise",
             "files": pp._repair_guard_files(guard_sb, "revise")}
    nested_log.write_text("after -- the repair rewrote a file outside its scope\n")
    check("F11 a nested _agent.log is guarded, not exempt",
          "guided_review/_agent.log" in guard["files"]
          and any("guided_review/_agent.log" in p
                  for p in pp.repair_guard_problems(guard_sb, guard,
                                                    {"kind": "revise"})),
          str(pp.repair_guard_problems(guard_sb, guard, {"kind": "revise"}))[:200])

    abd = scratch("fb_f55_")
    (abd / "base").mkdir()
    (abd / "base" / "main.md").write_text("a\nb\n")
    audit = {"dispositions": [{"id": "F-1", "verdict": "confirm",
                               "reason": "reopened base/main.md:2 and verified the claim",
                               "evidence": "n=3"}]}
    check("F55 a short verbatim confirm evidence (n=3) is accepted",
          pp.audit_artifact_problems(audit, ["F-1"], base_dir=abd / "base") == [])
    check("F55 a one-character placeholder is still rejected",
          pp._audit_text_is_thin("x", allow_short=True) is True)


def test_json_readers_and_cells():
    print("\n== F12/F13/F14/F15/F16/F17/F18/F22/F23/F24/F52: malformed JSON and cells ==")
    sb = scratch("fb_f12_")
    (sb / "guided_review/round2").mkdir(parents=True)
    (sb / "guided_review/round2/findings_extra.json").write_text('{"findings": 5}')
    check("F12 a non-list findings_extra `findings` does not crash",
          pp.cross_namespace_duplicate_notes(sb, {}) == [])
    (sb / "guided_review/findings.json").write_text('{"findings": 5}')
    check("F13 a non-list frozen `findings` does not crash",
          pp._frozen_review_findings(sb) == [])

    d = scratch("fb_f15_")
    (d / "DIFF_LEDGER.md").write_text(
        "| donor | size | artifact | finding effect | revalidated | verdict |\n"
        "|---|---|---|---|---|---|\n"
        "| w2 | small (from w2) | a | none | confirmed | keep-self |\n"
        "| w3 | large (outline) | b | none | confirmed | keep-self |\n")
    rep = pp.integration_ledger_report(d, ["w2", "w3"], True)
    check("F15 prefixed size cells still prove both levels",
          rep["both_levels"] is True and rep["sizes"] == {"small": 1, "large": 1},
          str(rep["sizes"]))

    check("F17 bare `the letter says` is not a defect basis",
          pp._defect_basis_ok("the letter says") is False)
    check("F17 bare `the map says` is not a defect basis",
          pp._defect_basis_ok("the map says") is False)
    check("F18 a traversal planned path is not stripped",
          pp.response_planned_change_paths(
              "## C1\n**Planned changes:** ../../outside/secret.md:3\n")
          == {"C1": ["../../outside/secret.md"]})
    check("F18 an absolute planned path is not stripped",
          pp.response_planned_change_paths(
              "## C1\n**Planned changes:** /etc/passwd:1\n")
          == {"C1": ["/etc/passwd"]})

    check("F22 a Unicode-minus exponent is read as the whole number",
          pp.p_cell_upper_bound("$p < 1.2\\times10^{\u22124}$") == 1.2e-4)
    check("F23 p \\geq 0.05 is not significant",
          pp._p_reports_significant("$p \\geq 0.05$") is False)
    check("F23 p \\geq 0.01 is not significant",
          pp._p_reports_significant("$p \\geq 0.01$") is False)

    ok, note = pp.caption_gate({"rule_enabled": True, "checked": True, "count": 5,
                                "limit": 10, "unparsed": ["a.docx", "b.docx"]})
    check("F24 a partial caption scan names the unparsed files",
          "could not be parsed" in note and "2 file(s)" in note, note[:120])

    d = scratch("fb_f52_")
    (d / "reports").mkdir()
    (d / "reports" / "decision.json").write_text(json.dumps({"rounds": 5}))
    try:
        pp.trend_rows([d])
        check("F52 a non-list decision `rounds` does not crash", True)
    except Exception as exc:                                        # noqa: BLE001
        check("F52 a non-list decision `rounds` does not crash", False, type(exc).__name__)


def test_modes_and_prompts():
    print("\n== F25/F26/F27/F28/F29/F30/F31/F48/F49/F50: modes, gaps, prompts ==")
    doc = pp._frozen_review_doc(1, pp.BOTH_REVIEWS_OFF_GAP)
    check("F25 a both-reviews-off view carries BOTH_REVIEWS_OFF_GAP",
          doc["named_gap"] == pp.BOTH_REVIEWS_OFF_GAP
          and pp.BOTH_REVIEWS_OFF_GAP in doc["coverage"][0]["disposition"])

    check("F26 deletions: of stays off",
          pp.deletions_enabled(Cfg({"deletions": "of"})) is False)
    check("F26 deletions: on is on",
          pp.deletions_enabled(Cfg({"deletions": "on"})) is True)
    try:
        pp.vs_original_rule_of(Cfg({"vs_original_rule": "sing"}))
        check("F27 an unknown vs_original_rule dies with a config error", False)
    except SystemExit as exc:
        check("F27 an unknown vs_original_rule dies with a config error", exc.code == 2)

    d = scratch("fb_f28_")
    (d / "human-review-feedback").mkdir()
    (d / "human-review-feedback" / "README.md").write_text("author notes")
    (d / "human-review-feedback" / "decision.txt").write_text("reviewer text")
    got = [label for _p, label in pp.review_feedback_files_in(d, "human-review-feedback")]
    check("F28 an author README is not human reviewer feedback",
          got == ["human-review-feedback/decision.txt"], str(got))

    src = (WS / "paper_pipeline_parts/p07_stage_quality_journal.py").read_text()
    check("F29 the repair postcheck no longer fabricates a completion marker",
          "linear-chain-repair" not in src)
    check("F30 the judge directives derive the contract version",
          "@@JUDGE_CONTRACT_VERSION@@" in pp.JUDGE_DIRECTIVES
          and "judge contract v4" not in pp.JUDGE_DIRECTIVES
          and pp.JUDGE_CONTRACT_VERSION == 5)
    check("F31 the revise acceptance contract does not expect DIFF_LEDGER.md",
          "revised/DIFF_LEDGER.md" not in pp.STAGE_DELIVERABLES["revise"]["expected"])

    d = scratch("fb_f48_")
    marker = d / "_setup_in_progress"
    marker.write_text("something else\n")
    check("F48 a foreign _setup_in_progress does not authorise deletion",
          pp._interrupted_setup_marker(d, marker) is False)
    # A bare marker (even with the old public payload) is not enough now: a
    # random owner record must match it (F48).
    marker.write_text("setup started 2026-12-01T00:00:00Z\n")
    (d / "pipeline_config.json").write_text("{}")
    check("F48 a marker without its owner record does not authorise deletion",
          pp._interrupted_setup_marker(d, marker) is False)
    pp._write_setup_marker(d, marker)
    check("F48 the real interrupted-setup shape is recognised",
          pp._interrupted_setup_marker(d, marker) is True)
    d2 = scratch("fb_f48b_")
    m2 = d2 / "_setup_in_progress"
    pp._write_setup_marker(d2, m2)
    (d2 / "reports").mkdir()
    check("F48 an interruption before the config write is still recognised",
          pp._interrupted_setup_marker(d2, m2) is True)

    root = scratch("fb_f49_") / "root"
    root.mkdir()
    (root / "pipeline_config.json").write_text(json.dumps(
        {"venue": "generic", "guided_review": "off", "cold_start_review": "off"}))
    from types import SimpleNamespace
    try:
        pp.cmd_set_cold_start_review(SimpleNamespace(root=str(root), mode="off", force=False))
        check("F49 re-applying off on an already both-off root succeeds", True)
    except SystemExit as exc:
        check("F49 re-applying off on an already both-off root succeeds", False, str(exc.code))

    p17 = (WS / "paper_pipeline_parts/p17_cli.py").read_text()
    check("F50 the agents listing does not gate conform on a .docx",
          "_tpl_has_docx" not in p17)


def test_pdf_and_tracking():
    print("\n== F32/F33/F36/F37/F38/F39/F41: PDF and tracking ==")
    root = scratch("fb_f32_")
    (root / "pdfs").mkdir()
    outside = scratch("fb_f32_out_")
    (root / "pdfs" / "v1").symlink_to(outside, target_is_directory=True)
    res = pp.compile_latex_pdf(root, "v1/main.tex", root / "pdfs/v1/main.pdf")
    check("F32 a symlinked pdfs/<label> is refused",
          res.get("ok") is False and "refusing" in str(res.get("error")), str(res)[:140])
    check("F32 nothing was written through the link", list(outside.iterdir()) == [])

    d = scratch("fb_f33_")
    stub = d / "out.pdf"
    stub.write_bytes(b"%PDF-1.4\n%%EOF\n")
    digest = hashlib.sha256(b"x").hexdigest()
    outh = hashlib.sha256(stub.read_bytes()).hexdigest()
    prev = {("v1", "main.tex"): {"ok": True, "sha256": digest, "kind": "latex",
                                 "out_sha256": outh}}
    check("F33 the persistent cache rejects a signature-only PDF",
          pp._reuse_pdf_record(prev, "v1", "main.tex", digest, stub, "latex") is None)

    class Ctx:
        def __init__(self, root):
            self.root = root
            self.cfg = {}
            self.state = {}
            self.pristine = root / "missing_pristine"
    c = Ctx(scratch("fb_f36_"))
    orig = pp.tracking_previous_baseline
    pp.tracking_previous_baseline = lambda ctx, r, vid: (
        "w1", [(c.root / "missing_base", "", ())], "derived")
    try:
        bl = pp.tracking_baselines(c, 1, "a2")
    finally:
        pp.tracking_previous_baseline = orig
    check("F36 a missing derived-from corpus is an explicit baseline, not dropped",
          [t for t, _s, _n in bl] == ["original", "w1"], str([t for t, _s, _n in bl]))

    p13 = (WS / "paper_pipeline_parts/p13_redlines.py").read_text()
    check("F37 the redline counters are limited to the selected rounds",
          "if _selected(v)" in p13 and "selected_rounds is None or v.get" in p13)

    try:
        pp.tracking_readme({"generated": "x", "tool": "auto", "notes": [],
                            "versions": [{"round": 1, "version": "w1",
                                          "comparisons": [],
                                          "skipped": [{"baseline": "original"}]}]})
        check("F38 tracking_readme tolerates a stored row missing `reason`", True)
    except Exception as exc:                                        # noqa: BLE001
        check("F38 tracking_readme tolerates a stored row missing `reason`",
              False, type(exc).__name__)
    try:
        pp.redline_readme({"generated": "x", "tool": "auto", "notes": [],
                           "versions": [{"round": 1, "version": "w1",
                                         "comparisons": [{"ok": True, "source": "x"}],
                                         "skipped": [{"reason": "r"}]}]})
        check("F38 redline_readme tolerates a stored row missing fields", True)
    except Exception as exc:                                        # noqa: BLE001
        check("F38 redline_readme tolerates a stored row missing fields",
              False, type(exc).__name__)

    real = tempfile.mkdtemp
    d = scratch("fb_f39_")
    (d / "main.tex").write_text("x")

    def boom(*_a, **_k):
        raise OSError("no tmp")
    tempfile.mkdtemp = boom
    try:
        res = pp.compile_latex_pdf(d, "main.tex", d / "main.pdf")
        check("F39 a TMPDIR failure is a recorded warning, not a raise",
              res.get("ok") is False)
    finally:
        tempfile.mkdtemp = real

    d = scratch("fb_f41_")
    (d / "a.tex").write_text("\\iffalse\n\\documentclass{article}\n\\fi\n")
    check("F41 a documentclass inside \\iffalse is not a compile root",
          pp.latex_root_documents(d) == [])
    (d / "b.tex").write_text("\\documentclass{article}\n\\begin{document}x\\end{document}\n")
    check("F41 a real documentclass is still a compile root",
          pp.latex_root_documents(d) == ["b.tex"])


def docx_fixture(path, runs):
    from docx import Document
    doc = Document()
    p = doc.add_paragraph()
    for text, bold in runs:
        r = p.add_run(text)
        r.bold = bold
    doc.save(path)
    return path


def test_redlines():
    print("\n== F34/F35/F61: redline fidelity and reject-all contract ==")
    d = scratch("fb_f34_")
    base = docx_fixture(d / "base.docx", [("Hello ", False), ("world", True)])
    rev = docx_fixture(d / "rev.docx", [("Hello ", True), ("different", False)])
    empty = d / "empty.docx"
    with zipfile.ZipFile(empty, "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body/></w:document>')
    fake = d / "fake.py"
    fake.write_text("import shutil,sys\nshutil.copyfile(%r, sys.argv[3])\n" % str(empty))
    cmd = [sys.executable, str(fake), "{base}", "{revised}", "{out}"]
    res = pp.redline_one_pair("redline-cmd", cmd, base, rev, d / "redlines/out.docx")
    check("F34 an empty-body zero-markup output is not announced as tracked",
          res.get("ok") is False)
    block = d / "blocked"
    block.write_text("x")
    try:
        res2 = pp.redline_one_pair("builtin", [], base, rev, d / "blocked/sub/out.docx")
        check("F35 a file-blocked output parent returns an attempt log, never raises",
              res2.get("ok") is False)
    except Exception as exc:                                        # noqa: BLE001
        check("F35 a file-blocked output parent returns an attempt log, never raises",
              False, type(exc).__name__)

    out = d / "builtin.docx"
    pp.builtin_tracked_changes(base, rev, out)
    xml = zipfile.ZipFile(out).read("word/document.xml").decode()
    check("F61 an equal run with different formatting is part of the rejectable change",
          "<w:del" in xml and "<w:ins" in xml and "Hello" in xml)


def test_setup_venue_cli():
    print("\n== F43/F44/F45/F47/F51/F53/F54/F56/F57/F59/F62: CLI guards ==")
    from types import SimpleNamespace
    from docx import Document
    d = scratch("fb_f43_")
    doc = Document()
    doc.add_paragraph("Hello world.")
    src = d / "in.docx"
    doc.save(src)
    policy = d / "policy.json"
    policy.write_text("{}")

    rc = fmt.cmd_fix(SimpleNamespace(file=str(src), out=str(d / "out.docx"),
                                     json=str(policy), policy=str(policy),
                                     unlink_zotero_fields=False))
    check("F44 --json may not overwrite the command's own --policy file",
          rc == 2 and policy.read_text() == "{}", str(rc))

    real = d / "real"
    real.mkdir()
    link = d / "link"
    link.symlink_to(real, target_is_directory=True)
    rc2 = fmt.cmd_fix(SimpleNamespace(file=str(src), out=str(link / "out.docx"),
                                      json=None, policy=str(policy),
                                      unlink_zotero_fields=False))
    check("F43 --out through a symlinked parent is refused",
          rc2 == 2 and list(real.iterdir()) == [], str(rc2))

    p03 = (WS / "paper_docx_format_parts/p03_report_cli.py").read_text()
    check("F45 the caption style splice escapes its XML attribute",
          "_xml_attr_value(majority)" in p03)
    check("F47 the fldSimple splice is quote-aware",
          '_XML_ATTRIBUTES + r"/>"' in p03)
    check("F62 the drawing scan accepts whitespace before the close tag",
          r"</w:(?:drawing|pict)\s*>" in
          (WS / "paper_docx_format_parts/p02_layout_edit.py").read_text())

    r = subprocess.run(
        [sys.executable, str(WS / "paper_refine_pipeline.py"), "build-venue-templates",
         "--venue", "../x", "--root", str(d / "vroot")],
        capture_output=True, text=True, cwd=str(WS),
        env={**os.environ, "PYTHONPATH": str(WS), "PYTHONDONTWRITEBYTECODE": "1"})
    check("F51 an invalid build-venue-templates id exits 2", r.returncode == 2,
          f"exit {r.returncode}")

    root = d / "venue_root"
    root.mkdir()
    (root / "pipeline_config.json").write_text(json.dumps({"venue": "generic"}))
    realp = d / "real.json"
    realp.write_text(json.dumps({"id": "generic"}))
    linkp = d / "link.json"
    linkp.symlink_to(realp)
    try:
        pp.cmd_set_venue(SimpleNamespace(root=str(root), profile=str(linkp), venue=None,
                                         article_type=None, journal=None, show=False,
                                         list=False, force=False, strict_venue=False,
                                         json=False))
        check("F53 set-venue refuses a symlinked --profile", False)
    except SystemExit as exc:
        check("F53 set-venue refuses a symlinked --profile", exc.code == 2)

    ro = scratch("fb_f54_")
    ro.chmod(0o500)
    try:
        msg = fmt._write_report(ro / "x.json", {"a": 1})
    finally:
        ro.chmod(0o700)
    check("F54 an unwritable --json directory is a controlled error", bool(msg), str(msg)[:80])

    p09 = (WS / "paper_pipeline_parts/p09_setup.py").read_text()
    check("F56 adopt-sweep reads its inputs with the bounded reader",
          "read_text_bounded(src)" in p09 and "if src.is_symlink()" in p09)
    check("F57 build-venue-templates refuses a symlinked profiles dir",
          "build-venue-templates: refusing symlinked --profiles-dir" in p09)
    check("F59 commit_stage unlinks its staged temp on a failed replace",
          "os.unlink(stage)" in (WS / "paper_redlines_adapter.py").read_text())


def test_revision_token():
    print("\n== F63: two-phase token rename restores on a late failure ==")
    d = scratch("fb_f63_")
    (d / "main.md").write_text("# A manuscript\n\nSome content for the token.\n")
    info = pp.revision_token_for_dir(d)
    token = str(info.get("token") or "")
    real_replace = pp.os.replace

    def flaky(src, dst):
        name = Path(str(dst)).name
        if token and token in name and ".token-tmp-" not in name:
            raise OSError("simulated late move failure")
        return real_replace(src, dst)
    pp.os.replace = flaky
    try:
        res = pp.apply_revision_token_to_dir(d)
    finally:
        pp.os.replace = real_replace
    check("F63 a failed late rename reports nothing applied AND restores the file",
          res.get("ok") is False and (d / "main.md").is_file()
          and sorted(p.name for p in d.iterdir()) == ["main.md"],
          str(sorted(p.name for p in d.iterdir())))


def main():
    tests = [
        test_coverage_and_audit,
        test_json_readers_and_cells,
        test_modes_and_prompts,
        test_pdf_and_tracking,
        test_redlines,
        test_setup_venue_cli,
        test_revision_token,
    ]
    for fn in tests:
        try:
            fn()
        except Exception as exc:                                    # noqa: BLE001
            import traceback
            traceback.print_exc()
            FAILS.append(f"{fn.__name__} raised {type(exc).__name__}: {exc}")
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)
    print()
    if FAILS:
        print(f"FAIL: {len(FAILS)} check(s) failed")
        for name in FAILS:
            print(f"  - {name}")
        return 1
    print("OK: all fix-bugs regression checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
