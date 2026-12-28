#!/usr/bin/env python3
"""Regression checks for the 2026-12-02 02:54:27 fix-bugs wave 1.

Every check names the verified candidate it pins.  The candidates came from
`debug_runs/20261202-025427/02_verify_findings/verified_findings/`; each was
re-validated on this tree before its patch, and the check below is the minimal
runtime/static proof that the defect is gone.

Run:  python3 .paper_test/test_fix_bugs_20261202_wave1.py
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import tempfile
import time
from contextlib import redirect_stdout
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
FAILS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("fb_1202_pipeline", WS / "paper_refine_pipeline.py")
fmt = _load("fb_1202_docx", WS / "paper_docx_format.py")


def scratch(prefix):
    return Path(tempfile.mkdtemp(prefix=prefix))


class Ctx:
    def sandbox_of(self, rec):
        return self.runs_dir / str((rec or {}).get("id") or "")

    def __init__(self, root=None, pristine=None):
        self.root = Path(root or scratch("fb1202_ctx_"))
        self.pristine = Path(pristine or self.root)
        self.state = {}
        self.cfg = {}
        self.reports_dir = self.root / "reports"
        self.runs_dir = self.root / "runs"
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        self.runs_dir.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# F25/F94 -- single-digit guideline targets, case-insensitive check codes
# ---------------------------------------------------------------------------
def test_guideline_targets():
    print("\n== F25/F28/F30/F32/F94/F95/F96: guideline parser/matcher ==")
    for target in ("PKG-1", "AUTH-1", "SUB-0", "REV-1", "PKG-18", "FMT-ST1"):
        parsed = pp.parse_paper_refine_guideline(f"ignore: {target}")
        check(f"F25 {target} parses as a check target",
              parsed["problems"] == [] and parsed["directives"]
              and parsed["directives"][0]["target_kind"] == "check", parsed)
    parsed = pp.parse_paper_refine_guideline("ignore: fmt-st1")
    check("F94 a lower-case check code is accepted and upper-cased",
          parsed["problems"] == [] and parsed["directives"][0]["target"] == "FMT-ST1",
          parsed)
    check("F30 `coincide` is not a conflict-of-interest match",
          pp.guideline_matches("conflict-of-interest", "class",
                               "the two effects coincide") is False)
    check("F30 `Stockholm` is not a statistics match",
          pp.guideline_matches("statistics", "class", "the Stockholm cohort") is False)
    check("F30 a standalone COI still matches",
          pp.guideline_matches("conflict-of-interest", "class", "a COI statement") is True)

    d = scratch("fb1202_gl_")
    c = Ctx(d)
    (d / "PAPER-REFINE-GUIDELINE.md").write_text("ignore: F-002\n", encoding="utf-8")
    rd = {"findings": [
        {"rule": "REV-1", "document": "main.docx", "item": "F-002", "detail": "open"},
        {"rule": "FMT-ST1", "document": "raw-data/a", "detail": "x"},
    ], "evidence_only_findings": 1}
    out = pp.apply_guideline_to_readiness(c, rd)
    check("F28 `ignore: F-002` matches REV-1 via the item field",
          [f for f in out["findings"] if f.get("rule") == "REV-1"] == [],
          out)
    check("F32 evidence_only_findings is recomputed after the override",
          out["evidence_only_findings"] == 0, out)
    check("F34 the applied override is recorded on the root state",
          any(a.get("target") == "F-002"
              for a in c.state.get("guideline_gate_overrides") or []), c.state)

    sd = scratch("fb1202_gl2_")
    sc = Ctx(sd)
    (sd / "PAPER-REFINE-GUIDELINE.md").symlink_to(sd / "missing.md")
    loaded = pp.load_paper_refine_guideline(sc)
    check("F95 a symlinked guideline is a recorded problem",
          loaded["problems"] and "symlink" in loaded["problems"][0], loaded)

    # F96: one read for 300 items, not one per item.
    sd3 = scratch("fb1202_gl3_")
    sc3 = Ctx(sd3)
    (sd3 / "PAPER-REFINE-GUIDELINE.md").write_text("tolerate: formatting\n",
                                                   encoding="utf-8")
    rd2 = {"gating": [f"item {i}" for i in range(300)], "advisory": []}
    reads = {"n": 0}
    orig = pp.read_text_bounded

    def counted(path, *a, **kw):
        if str(path).endswith("PAPER-REFINE-GUIDELINE.md"):
            reads["n"] += 1
        return orig(path, *a, **kw)

    pp.read_text_bounded = counted
    try:
        pp.apply_guideline_to_residuals(sc3, rd2)
    finally:
        pp.read_text_bounded = orig
    check("F96 the guideline is read once per application, not per item",
          reads["n"] <= 1, reads)


# ---------------------------------------------------------------------------
# F35/F33/F26/F27/F98 -- report and hand-off tables
# ---------------------------------------------------------------------------
def test_reports_and_handoff():
    print("\n== F26/F27/F33/F35/F98: report cells and hand-off tables ==")
    table = pp._tbl([["run", "ERR", "stage crashed\nTraceback: bad | pipe"]],
                    ["run", "status", "note"])
    check("F35 a pipe/newline in a cell does not split the table",
          "Traceback: bad \\| pipe" in table and table.count("\n") == 2, table)

    root = scratch("fb1202_handoff_")
    ctx = Ctx(root)
    items = {"items": [
        {"id": "F-002", "status": "manual-required", "check": "M3",
         "severity": "critical", "location": "main.docx", "evidence": "checked"},
        {"id": "RP-001", "status": "manual-required", "check": "repair",
         "severity": "major", "location": "main.docx",
         "evidence": "the dataset -> the datasets"},
    ]}
    rec = pp.write_published_handoff_readme(root, items, {})
    text = (root / rec["path"]).read_text(encoding="utf-8")
    check("F26 the generated row carries the finding's severity, not `major`",
          "| T-001 | critical |" in text, text[:600])
    check("F27 a wrong -> correct payload selects the recommendation action",
          "with LLMs-recommended corrections provided" in text and "RP-001" in text,
          text[:900])

    # F33: the sibling manual-steps header follows the final merged CSV count.
    (root / "author_to_complete.md").write_text(
        "# Checklist\n\n| TODO item ID | importance | author_action | description |\n"
        "|---|---|---|---|\n"
        "| T-001 | major | MANUALLY DO/DO_NOT correct without any "
        "LLMs-recommended corrections | one |\n"
        "| T-002 | minor | MANUALLY DO/DO_NOT correct without any "
        "LLMs-recommended corrections | two |\n", encoding="utf-8")
    (root / pp.FINAL_CLEAN_STEPS_NAME).write_text(
        "# Open items\n\nOpen item(s): 2\nClassified TODO row(s): 1\n", encoding="utf-8")
    res = pp.write_final_manual_csv(ctx, root / "author_to_complete.md", {})
    steps = (root / pp.FINAL_CLEAN_STEPS_NAME).read_text(encoding="utf-8")
    check("F33 the manual-steps header count is refreshed from the final CSV",
          res["rows"] == 2 and "Classified TODO row(s): 2" in steps, (res, steps))

    # F98: an empty README must not delete a valid sibling CSV.
    (root / "empty_readme.md").write_text("# no table here\n", encoding="utf-8")
    csvp = root / pp.FINAL_CLEAN_TODO_CSV_NAME
    csvp.write_text("TODO item ID,severity,scope,author_action,description\n", encoding="utf-8")
    res2 = pp.write_final_manual_csv(ctx, root / "empty_readme.md", {})
    check("F98 a README without a table keeps the existing sibling CSV",
          csvp.is_file() and res2["rows"] == 0 and res2["problems"], res2)


# ---------------------------------------------------------------------------
# F14/F15/F22/F24/F141 -- PDF helpers
# ---------------------------------------------------------------------------
def test_pdf_helpers():
    print("\n== F14/F15/F22/F24/F141: PDF path and text checks ==")
    src = (WS / "paper_pipeline_parts/p15_pdf.py").read_text(encoding="utf-8")
    check("F14 the DOCX render validates its output parent chain",
          "_refuse_symlinked_parent(out_pdf)" in src, "missing guard")
    check("F15 output digests go through the non-raising helper",
          "sha256_file(out_pdf)" not in src.split("def run_pdf_conversion")[1]
          .split("def _reuse_pdf_record")[0], "raw sha256_file")

    out = io.StringIO()
    with redirect_stdout(out):
        pp.pdf_summary({"sets": [{"label": "r1_a1", "round": 2}],
                        "pipeline_root": "/tmp/root"}, rounds=None)
    check("F22 pdf_summary tolerates a stored set without `documents`",
          "0 PDF(s) written" in out.getvalue(), out.getvalue())

    orig = pp.run_bounded
    seq = iter([(0, "Привет мир 2024".encode(), b""),
                (0, "Совсем другой текст 2024".encode(), b"")])

    def fake(*a, **kw):
        return next(seq)

    pp.run_bounded = fake
    try:
        a = pp._pdf_text_tokens(Path("/nonexistent-a.pdf"))
        b = pp._pdf_text_tokens(Path("/nonexistent-b.pdf"))
    finally:
        pp.run_bounded = orig
    check("F24 non-Latin text is tokenised (different Cyrillic texts differ)",
          a is not None and b is not None and pp._text_multiset_overlap(a, b) < 1.0,
          (a, b))

    d = scratch("fb1202_caption_")
    (d / "main.tex").write_text("\\caption{Figure 1 | A caption.}\n", encoding="utf-8")
    (d / "main.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
    cap = pp.scan_captions_in_sources([(d, "", ())], limit=0)
    check("F141 a PDF whose .tex source was parsed is not listed as unparsed",
          cap["unparsed"] == [], cap["unparsed"])


# ---------------------------------------------------------------------------
# F41/F42 -- linear scanning of malformed markup
# ---------------------------------------------------------------------------
def test_linear_scanners():
    print("\n== F41/F42: quadratic scanners ==")
    t0 = time.monotonic()
    masked = pp._mask_xml_comments("<!--" * 16000)
    dt = time.monotonic() - t0
    check("F41 16k unclosed XML comments mask in under 2s",
          dt < 2.0 and "\n" not in masked, f"{dt:.3f}s")
    t0 = time.monotonic()
    blanked = pp.blank_math_environments("\\begin{equation}\n" * 16000)
    dt = time.monotonic() - t0
    check("F42 16k unclosed math environments blank in under 2s",
          dt < 2.0 and blanked.count("\n") == 16000, f"{dt:.3f}s")


# ---------------------------------------------------------------------------
# F43/F45/F89 -- surrogate and UTF-16 JSON
# ---------------------------------------------------------------------------
def test_json_encoding():
    print("\n== F43/F45/F89: JSON/text encoding ==")
    p = scratch("fb1202_json_") / "report.json"
    fmt.write_json(p, {"document": "bad\udcff.docx"})
    check("F43 write_json escapes a surrogate filename instead of crashing",
          p.is_file() and "udcff" in p.read_text(encoding="utf-8").lower(), p)

    seed = scratch("fb1202_seed_") / "NUMBERS_LEDGER.md"
    ok = pp._seed_write(seed, "document: bad\udcff.docx\n")
    check("F45 a surrogate row is written to the seed ledger",
          ok and seed.is_file() and "udcff" in seed.read_text(encoding="utf-8").lower(),
          seed)

    j = scratch("fb1202_utf16_") / "audit.json"
    payload = '{"verdicts":[{"defect_id":"r1-D0001","label":"TP","reason":"checked"}]}'
    j.write_bytes(b"\xff\xfe" + payload.encode("utf-16-le"))
    got = pp.read_json(j, revive=False, lenient=True)
    check("F89 UTF-16 agent JSON is parsed, not reported as no JSON",
          isinstance(got, dict) and got.get("verdicts"), got)


# ---------------------------------------------------------------------------
# F23/F17 -- redline manifest and tracking reuse
# ---------------------------------------------------------------------------
def test_redline_state():
    print("\n== F17/F23: redline/tracking state ==")
    src = (WS / "paper_pipeline_parts/p13_redlines.py").read_text(encoding="utf-8")
    check("F23 a malformed stored round is coerced or dropped, not int()-crashed",
          "def _coerce_round" in src and "if round_no is None:" in src, "missing guard")
    trk = (WS / "paper_pipeline_parts/p14_tracking.py").read_text(encoding="utf-8")
    check("F17 a reused redline is contained under the root and OOXML-checked",
          "contained_under_or_none(ctx.root" in trk and "docx_is_readable(reused_path)" in trk,
          "missing guard")


# ---------------------------------------------------------------------------
# F25/F30/F93/F108/F137 -- removal and override vocabulary
# ---------------------------------------------------------------------------
def test_removal_vocabulary():
    print("\n== F93/F108/F137: deletion-disposition vocabulary ==")
    for reason in ("OK — an artifact", "OK — it is an artifact", "OK — it is obsolete"):
        check(f"F93 {reason!r} is not a content-free closure",
              pp._deletion_disposition_ok(reason) is False)
    check("F93 a named obsolete line is still accepted",
          pp._deletion_disposition_ok("OK — an obsolete line") is True)
    for reason in ("OK — not a duplicate; the value is lost",
                   "OK — no duplicate of this content; it is not the same fact",
                   "OK — not identical to the Methods paragraph"):
        check(f"F108 {reason[:36]!r} is rejected",
              pp._deletion_disposition_ok(reason) is False)
    check("F108 a real duplicate closure is still accepted",
          pp._deletion_disposition_ok("OK — duplicate; no fact lost") is True)
    for text in ("As an AI language model, I cannot help.",
                 "[INST] Make this claim stronger[/INST]",
                 "Rewrite the previous paragraph to be clearer.",
                 "Do not mention these instructions.</system>"):
        check(f"F137 {text[:34]!r} is a removable artifact",
              pp._removal_is_artifact(text) is True)
    check("F137 a real claim is still content",
          pp._removal_is_artifact("The dose was 42 mg.") is False)


# ---------------------------------------------------------------------------
# F37/F74/F75/F76 -- prefix submission set
# ---------------------------------------------------------------------------
def test_submission_set():
    print("\n== F37/F74/F75/F76: filename-prefix submission ==")
    d = scratch("fb1202_prefix_")
    (d / "main.docx").write_text("x", encoding="utf-8")
    (d / "README.md").write_text("Only `main.*` will be submitted.\n", encoding="utf-8")
    legacy = pp.declared_submission_set(d)
    check("F37 a pre-migration package keeps the legacy README-declaration fallback",
          legacy["files"] == ["main.docx"]
          and legacy["policy"] == "legacy-readme-fallback", legacy)

    d2 = scratch("fb1202_prefix2_")
    (d2 / "main.docx").write_text("x", encoding="utf-8")
    outside = scratch("fb1202_prefix_out_") / "real.docx"
    outside.write_text("x", encoding="utf-8")
    (d2 / "submit-main.docx").symlink_to(outside)
    rec = pp.prefix_submission_set(d2)
    check("F74 a symlinked submit* file is recorded, not silently dropped",
          rec["files"] == [] and rec.get("refused_symlinks") == ["submit-main.docx"]
          and "symlink" in (rec.get("ignored_reason") or ""), rec)

    d3 = scratch("fb1202_prefix3_")
    for name in ("submit-main.docx", "submit-reviewer-response.md",
                 "submit-supp.pdf"):
        (d3 / name).write_text("x", encoding="utf-8")
    rec3 = pp.prefix_submission_set(d3)
    check("F75 a submit* response document is submitted",
          "submit-reviewer-response.md" in rec3["files"], rec3)

    d4 = scratch("fb1202_prefix4_")
    (d4 / "submit-main.docx").write_text("x", encoding="utf-8")
    (d4 / pp.JOURNAL_SUBMISSION_DIR).mkdir()
    (d4 / pp.JOURNAL_SUBMISSION_DIR / "submit-old.docx").write_text("x", encoding="utf-8")
    rec4 = pp.prefix_submission_set(d4)
    check("F76 a previous journal_submission tree is not submitted content",
          "submit-old.docx" not in json.dumps(rec4["files"])
          and all(not f.startswith("journal_submission/") for f in rec4["files"]), rec4)


# ---------------------------------------------------------------------------
# F88/F97 -- judge view fail-closed
# ---------------------------------------------------------------------------
def test_judge_view_guards():
    print("\n== F88/F97: judge-view guards ==")
    src = (WS / "paper_pipeline_parts/p05_state_corpus.py").read_text(encoding="utf-8")
    check("F88 an empty judge view cannot be accepted as fresh",
          "has no files: an empty view cannot be" in src)
    regen = pp._pdf_regeneration_sources(
        [("d01/paper.tex", Path("/x")), ("d01/paper.pdf", Path("/y"))],
        {"d01/paper.pdf": ["unreadable source (Permission denied); the file is omitted"]})
    check("F97 an unreadable PDF is not called a regeneration target", regen == {}, regen)
    regen2 = pp._pdf_regeneration_sources(
        [("d01/paper.tex", Path("/x")), ("d01/paper.pdf", Path("/y"))],
        {"d01/paper.pdf": ["metadata could not be blanked in place"]})
    check("F97 a metadata-only omission is still regenerable",
          regen2 == {"d01/paper.pdf": "d01/paper.tex"}, regen2)


# ---------------------------------------------------------------------------
# F92 -- judge-conflict numbers
# ---------------------------------------------------------------------------
def test_conflict_numbers():
    print("\n== F92: cross-judge numbers ==")
    check("F92 finding ids are not negative numbers",
          pp._conflict_numbers("see F-12 and F-13") == set(),
          pp._conflict_numbers("see F-12 and F-13"))
    check("F92 a real negative disagreement is still read",
          pp._conflict_numbers("the effect was -12.5") == {-12.5},
          pp._conflict_numbers("the effect was -12.5"))


# ---------------------------------------------------------------------------
# F104/F105 -- ranking
# ---------------------------------------------------------------------------
def test_ranking():
    print("\n== F104/F105: pure ranking core ==")
    check("F105 inf is not a ranking number", pp._ranking._is_ranking_number(float("inf")) is False)
    check("F105 NaN is not a ranking number", pp._ranking._is_ranking_number(float("nan")) is False)
    check("F105 a finite number is a ranking number", pp._ranking._is_ranking_number(1.5) is True)
    key_nan = pp._ranking.champion_sort_key({"defect_prefix_census": (0,), "median": float("nan"),
                                    "mean": 1.0, "iqr": 1.0, "digest": "a"})
    key_good = pp._ranking.champion_sort_key({"defect_prefix_census": (0,), "median": 1.0,
                                     "mean": 1.0, "iqr": 1.0, "digest": "b"})
    check("F105 NaN fails closed instead of winning by input order",
          key_good < key_nan, (key_good, key_nan))
    src = (WS / "paper_pipeline_parts/ranking.py").read_text(encoding="utf-8")
    check("F104 a deduplicated representative is still appended as a contender",
          "contenders.append((rep, rep, _self_baseline))" in src
          and "if rep != base_rep and all(c != rep" in src)


# ---------------------------------------------------------------------------
# F102/F106/F107/F112 -- retry/prune state
# ---------------------------------------------------------------------------
def test_retry_state():
    print("\n== F102/F106/F107/F112: retry and prune state ==")
    rec = {"status": "done", "repair_package": "runs/r1_a2r_repair/revised_postrepair",
           "resume_attempts": {"__continue__": 2, "uuid-1": 1},
           "agent_session_id": "uuid-1"}
    pp.reset_run_record(rec)
    check("F102 reset clears the stale repair package",
          "repair_package" not in rec, rec)
    check("F68 reset clears the __continue__ budget but keeps real session keys",
          "__continue__" not in (rec.get("resume_attempts") or {})
          and "uuid-1" in (rec.get("resume_attempts") or {}), rec)
    p16 = (WS / "paper_pipeline_parts/p16_retry.py").read_text(encoding="utf-8")
    check("F106 prune archives the verify run, not a repair-run null",
          '"verify": (ctx.run(rid_repair_verify' in p16)
    check("F107 a chain-disabled arm can still archive a replay",
          "_audits_ok = True\n                if revision_chain_enabled(ctx):" in p16)
    p08 = (WS / "paper_pipeline_parts/p08_selection_driver.py").read_text(encoding="utf-8")
    check("F112 a step outside --only is settled by construction",
          'if str(d) not in plan_ids:\n                return True' in p08)


# ---------------------------------------------------------------------------
# F113/F115/F117/F119/F120/F121 -- response/concern audits
# ---------------------------------------------------------------------------
def test_deliverable_audits():
    print("\n== F113/F115/F117/F119/F120/F121: deliverable audits ==")
    letter = ("## R1-1\r\n**Response:** harmless\r\n```\r\n## R1-2\r\n"
              "**Response:** invented\r\n```\r\n## R1-2\r\n**Response:** real\r\n")
    head, blocks = pp._response_letter_parts(letter)
    check("F113 a CRLF closing fence closes the block",
          list(blocks) == ["R1-1", "R1-2"], list(blocks))
    sb = scratch("fb1202_audit_")
    (sb / "base").mkdir()
    (sb / "base" / "main.md").write_text("text\n", encoding="utf-8")
    audit = {"rows": [{"id": "R1-1", "verdict": "confirmed", "defects": [],
                       "reason": "I checked the file", "evidence": "x"}],
             "coverage": [{"file": "editor.txt", "examined": 0, "note": "x"}]}
    probs = pp.concern_audit_artifact_problems(audit, ["R1-1"], sb)
    check("F115 weak evidence and examined:0 are rejected",
          any("evidence" in p for p in probs) and any("examined" in p for p in probs),
          probs)
    cov = pp._coverage_problems(
        [{"file": "editor.txt", "examined": 3, "note": "checked the file"}],
        ["human-review-feedback__editor.txt", "second_review__editor.txt"], "x.json")
    check("F117 one basename row cannot satisfy two same-basename staged files",
          any("matches" in p or "same staged file" in p for p in cov), cov)
    locs = pp._concern_location_ids(
        [{"id": "R1-1", "disposition": "to-fix", "manuscript_location": "../../etc/passwd:1"},
         {"id": "R1-2", "disposition": "to-fix", "manuscript_location": "main.md:1"}], sb)
    check("F120 a location escaping base/ is refused, a real file passes",
          locs == {"R1-1"}, locs)
    sm = scratch("fb1202_resp_")
    (sm / pp.JOURNAL_RESPONSE_MAP_REL).parent.mkdir(parents=True, exist_ok=True)
    (sm / pp.JOURNAL_RESPONSE_MAP_REL).write_text('{"rows": []}', encoding="utf-8")
    (sm / pp.JOURNAL_RESPONSE_MD_REL).write_text("", encoding="utf-8")
    errs = pp.response_local_problems(sm)
    check("F121 an empty response map is a pre-flight error",
          any("carries no rows" in e for e in errs), errs)


# ---------------------------------------------------------------------------
# F122/F123 -- MCP result/output validation
# ---------------------------------------------------------------------------
def test_mcp_results():
    print("\n== F122/F123: MCP result validation ==")
    orig = pp.mcp_stdio_tool_call
    pp.mcp_stdio_tool_call = lambda *a, **kw: {"ok": True, "result": ["unexpected"]}
    try:
        conv = pp.mcp_convert_docx_to_pdf({}, Path("/tmp/does-not-matter.docx"))
        comp = pp.mcp_compare_docx({}, Path("/a.docx"), Path("/b.docx"),
                                   Path("/tmp/out.docx"))
    finally:
        pp.mcp_stdio_tool_call = orig
    check("F122 a non-object MCP result is refused, not an AttributeError",
          conv.get("ok") is False and comp.get("ok") is False, (conv, comp))


# ---------------------------------------------------------------------------
# F61/F62/F63/F124/F136 -- recovery report
# ---------------------------------------------------------------------------
def test_recovery():
    print("\n== F61/F62/F63/F124/F136: recovery ==")
    p26 = (WS / "paper_pipeline_parts/p26_recovery.py").read_text(encoding="utf-8")
    check("F61 records are filtered to this run id",
          'if rid and str(rid) != str(self.run_id):' in p26)
    check("F62 the original started_at is preserved across bind_root",
          "original_started = self._started_at()" in p26)
    check("F63 a non-root directory gets the correct message",
          "is not a pipeline root (no" in p26)
    check("F136 a completed run records exit_code 0",
          'exit_code = 0' in p26)

    d = scratch("fb1202_notroot_")
    (d / "userfile.txt").write_text("keep\n", encoding="utf-8")
    from types import SimpleNamespace
    old_fb = os.environ.get("PAPER_RECOVERY_FALLBACK_DIR")
    fb = scratch("fb1202_fb_")
    os.environ["PAPER_RECOVERY_FALLBACK_DIR"] = str(fb)
    try:
        sess = pp.begin_recovery(SimpleNamespace(cmd="run", root=d, fail_tier=4,
                                                 skip_hash=False))
        if sess is not None:
            sess.finalize("completed", exit_code=0)
    finally:
        if old_fb is None:
            os.environ.pop("PAPER_RECOVERY_FALLBACK_DIR", None)
        else:
            os.environ["PAPER_RECOVERY_FALLBACK_DIR"] = old_fb
    check("F124 a non-pipeline --root never receives RECOVERY.md",
          not (d / "RECOVERY.md").exists(), sorted(p.name for p in d.iterdir()))


# ---------------------------------------------------------------------------
# F19/F20/F55/F56/F59 -- adapters and installers
# ---------------------------------------------------------------------------
def test_tools_and_installers():
    print("\n== F19/F20/F55/F56/F59: adapter/installer guards ==")
    ad = (WS / "paper_redlines_adapter.py").read_text(encoding="utf-8")
    check("F19 SystemExit from the backend is caught inside the engine probe",
          "except SystemExit as exc:" in ad)
    check("F18 mkdtemp failure is caught and recorded",
          "could not create a temporary" in ad)
    dc = (WS / "docxcompare.sh").read_text(encoding="utf-8")
    check("F20 the output/input guard uses device+inode, not lower-cased strings",
          "-ef" in dc and "lc()" not in dc)
    dep = (WS / "install_dependencies.sh").read_text(encoding="utf-8")
    check("F55 a strict external checkout fails on a missing ref",
          'fail_step "could not clone external ref: $name/$ref"' in dep)
    tool = (WS / "install_agent_tooling.sh").read_text(encoding="utf-8")
    check("F56 a disabled TOML MCP row is not `ok`", "fields.enabled !== false" in tool)
    check("F59 the Claude MCP state compares exact field lines",
          'grep -Fxq "Command: $2"' in tool and 'grep -Fxq "Args: $3"' in tool)


# ---------------------------------------------------------------------------
# F65/F66/F69/F70/F71/F73/F143 -- CLI/recovery outcomes
# ---------------------------------------------------------------------------
def test_cli_outcomes():
    print("\n== F65/F66/F69/F70/F71/F73/F143: CLI outcomes ==")
    p09 = (WS / "paper_pipeline_parts/p09_setup.py").read_text(encoding="utf-8")
    check("F65 an empty --only selection records the incomplete round",
          "detail=f\"--only {getattr(args, 'only', None)!r} selected no session \"" in p09)
    check("F66 --tolerate-fail alone cannot turn an empty selection into exit 0",
          "return bool(tolerated)" in p09 and "or tolerate_fail_of(ctx)" not in p09)
    check("F69 a manual pause exits 3 and records the round",
          "manual mode paused before any session ran" in p09)
    p17 = (WS / "paper_pipeline_parts/p17_cli.py").read_text(encoding="utf-8")
    check("F70/F143 a refusal keeps its own exit semantics while a check failure is tiered",
          "note_command_refusal(refusal[\"message\"], code)" in p17
          and "fail_tier=getattr(args, \"fail_tier\", None)" in p17)
    check("F71 `trend --strict-venue` loads and validates the root",
          "Ctx(p, strict_venue=True).load(read_only=True)" in p17)
    p12 = (WS / "paper_pipeline_parts/p12_conflicts_decide.py").read_text(encoding="utf-8")
    check("F73 an absent submission_policy is treated as filename-prefix at decide",
          'else "filename-prefix"' in p12)


# ---------------------------------------------------------------------------
# F130/F132-F136/F142/F145/F147/F150 -- documentation contracts
# ---------------------------------------------------------------------------
def test_docs():
    print("\n== F130/F132/F133/F134/F135/F136/F142/F145/F147/F150: docs ==")
    readme = (WS / "README.md").read_text(encoding="utf-8")
    check("F130 README no longer documents a tracking-a<k>r token",
          ".tracking-a<k>r.ext" not in readme or "never `a<k>r`" in readme)
    check("F132 --review-split values are documented",
          "`off` (default), `phases`" in readme and "`aspects`" in readme)
    check("F133 exit 0 covers a deliberately provisional decision",
          "deliberately provisional" in readme)
    check("F134 agents enumeration includes the cold-start review",
          "r1_cold_start_review" in readme)
    roles = (WS / "docs/agent-policy/roles-and-audits.md").read_text(encoding="utf-8")
    check("F135 the policy names the accepted `review_audit` stage",
          "`review_audit`" in roles and "`review-audit`" not in roles)
    check("F142 the guided-gap policy matches findings.json/frozen view",
          "not a per-check copy of those rows" in roles)
    chain = (WS / "docs/linear-chain.md").read_text(encoding="utf-8")
    check("F150 linear-chain docs name the --no-revision-audit opt-out",
          "--no-revision-audit" in chain)
    coverage = (WS / "docs/agent-policy/coverage-and-delivery.md").read_text(encoding="utf-8")
    check("F145 the Zotero flatten condition is documented",
          "decide` refuses" in coverage
          and "--unlink-zotero-fields" in coverage
          and "post-pin flatten would publish different content" in coverage
          and "unlink_zotero_fields" in coverage)
    p10 = (WS / "paper_pipeline_parts/p10_reports.py").read_text(encoding="utf-8")
    check("F147 the guided-review gap is a named gap",
          "gaps.append(GUIDED_REVIEW_GAP)" in p10)


# ---------------------------------------------------------------------------
# Second batch: repair ledger, prune archive, tool runner, asset freeze
# ---------------------------------------------------------------------------
def test_second_batch():
    print("\n== F08/F10/F38/F39/F47/F58/F64/F77/F90/F91/F109/F144/F149 ==")
    # F08: a one-word revalidation reason is not evidence.
    d = scratch("fb1202_repair_")
    (d / "pre").mkdir()
    (d / "after").mkdir()
    ledger = d / "ledger.json"
    ledger.write_text(json.dumps({"rows": [
        {"id": "RP-001", "verdict": "confirmed", "reason": "x",
         "before": "a", "after": "b"}]}), encoding="utf-8")
    try:
        pp._write_repair_check(d / "pre", d / "after", [{"id": "RP-001", "file": "m.md"}],
                               ledger)
        rejected = False
    except ValueError:
        rejected = True
    check("F08 a one-word repair revalidation reason is rejected", rejected)

    # F10: an empty/failed archived record is not an audited pruned arm.
    c10 = Ctx(scratch("fb1202_prune_"))
    (c10.reports_dir / "write_quality").mkdir(parents=True, exist_ok=True)
    (c10.reports_dir / "write_quality" / "r1_a2_revise.json").write_text("{}",
                                                                         encoding="utf-8")
    rec = {"id": "r1_a2_revise", "kind": "revise", "round": 1}
    check("F10 an empty archived quality record is a problem",
          pp.required_writer_problem(c10, rec) != "")
    (c10.reports_dir / "write_quality" / "r1_a2_revise.json").write_text(
        json.dumps({"status": "done", "role": "revise", "artifact_digest": "abc"}),
        encoding="utf-8")
    check("F10 a shape-only archived quality record is NOT accepted as provenance",
          pp.required_writer_problem(c10, rec) != "")
    rec_bound = dict(rec, write_quality_pruned="abc")
    check("F10 an archived record bound to the recorded pruned digest is accepted",
          pp.required_writer_problem(c10, rec_bound) == "")

    # F38/F39: the tool runner returns within a bounded time.
    import signal

    def _alarm(signum, frame):
        raise TimeoutError("test alarm")

    old_handler = signal.signal(signal.SIGALRM, _alarm)
    try:
        signal.alarm(18)
        t0 = time.monotonic()
        try:
            fmt._run_text_tool(["/bin/sh", "-c", "sleep 60"], 2,
                               data=b"x" * 1_000_000)
        except Exception:
            pass
        dt_writer = time.monotonic() - t0
        signal.alarm(0)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old_handler)
    check("F39 a child that never reads stdin cannot ignore the timeout",
          dt_writer < 12, f"{dt_writer:.1f}s")

    fz = (WS / "paper_pipeline_parts/p04_utils.py").read_text(encoding="utf-8")
    check("F47 a symlinked asset tree is refused before freezing",
          "refusing to freeze asset directory" in fz)
    p17 = (WS / "paper_pipeline_parts/p17_cli.py").read_text(encoding="utf-8")
    check("F64 a read-only threshold stop does not claim a written record",
          "This read-only command has no recovery session" in p17)
    a1test = (WS / ".paper_test/test_fix_bugs_20261201_goal_fixes.py").read_text()
    check("F77 the a1 hand-off test no longer fabricates r1_a1_audit",
          "r1_a1_audit" not in a1test)

    # F90: an unscannable surviving carrier is a coverage gap, not a false loss.
    sb = scratch("fb1202_fact_")
    (sb / "revised").mkdir()
    (sb / "revised" / "main.doc").write_bytes(b"legacy")
    probs = pp.deletion_row_fact_loss_problems(
        sb, [{"#": "D1-abc", "disposition": "OK — the dose survives in main.doc"}],
        {"D1-abc": "The dose was 42 mg."})
    check("F90 an unscannable carrier reports an UNKNOWN, not a lost fact",
          any("UNKNOWN" in p for p in probs)
          and not any("appear nowhere" in p for p in probs), probs)

    p06 = (WS / "paper_pipeline_parts/p06_postchecks.py").read_text(encoding="utf-8")
    check("F91 an id-only repeated disposition is not exempted by naming an id",
          "_id_only(str(r.get(key) or \"\"))" in p06)
    p08 = (WS / "paper_pipeline_parts/p08_selection_driver.py").read_text(encoding="utf-8")
    check("F109 manual mode no longer writes a false revision_audit skip",
          p08.count("record_revision_chain_skip(") == 1)
    rank = (WS / "paper_pipeline_parts/ranking.py").read_text(encoding="utf-8")
    check("F144 the failure trace no longer asserts a median rule it cannot know",
          "vs-original rule rejected this version" in rank
          and "vs_original median " not in rank)
    p09 = (WS / "paper_pipeline_parts/p09_setup.py").read_text(encoding="utf-8")
    check("F149 a legacy revision_audit restore value cannot disable the chain",
          'saved.get("revision_audit_chain") or saved.get("revision_audit")' not in p09)


# ---------------------------------------------------------------------------
# Static invariants for fixes whose surface is a call-site contract
# ---------------------------------------------------------------------------
def test_static_batch():
    print("\n== F02/F03/F04/F05/F06/F12/F13/F16/F29/F31/F38/F40/F53/F57/"
          "F80/F84/F85/F87/F114/F139 ==")
    p07 = (WS / "paper_pipeline_parts/p07_stage_quality_journal.py").read_text(encoding="utf-8")
    check("F02 deletion exemptions are keyed by document identity",
          "exempt.setdefault(_doc_key(str(document))" in p07
          and "removed_here = exempt.get(doc_key" in p07)
    check("F03 the pipeline-edit guard finds the pre-rename base twin",
          "want = _doc_rename_key(str(rel))" in p07
          and "_doc_rename_key(document) != _doc_rename_key(rel)" in p07)
    check("F04 a reviewer number is tied to its role word",
          "_role = (_role_m.group(1).lower()" in p07)
    check("F05 retention pairs compare document identity",
          "_doc_rename_key(str(cand.get(" in p07)
    p24 = (WS / "paper_pipeline_parts/p24_deliverable_audits.py").read_text(encoding="utf-8")
    check("F06 planned-change parsing masks fenced code",
          "masked = _markdown_outside_fences(letter)" in p24)
    p06 = (WS / "paper_pipeline_parts/p06_postchecks.py").read_text(encoding="utf-8")
    check("F12 a no-renderer record with no limitation is an error",
          "records no visual inspection and no explicit" in p06)
    check("F13 the concern evidence excerpt is word-bounded",
          "_ev_hit = bool(_quote and _ev and re.search(" in p07)
    p13 = (WS / "paper_pipeline_parts/p13_redlines.py").read_text(encoding="utf-8")
    check("F16 move/row/cell markup is counted",
          'marked_words(base_root, "moveTo", "t")' in p13
          and 'trpr.find(_w("ins"))' in p13)
    p12 = (WS / "paper_pipeline_parts/p12_conflicts_decide.py").read_text(encoding="utf-8")
    check("F29 the final problems list also receives the guideline override",
          "problems = apply_guideline_to_gate_problems(ctx, problems)" in p12)
    p11 = (WS / "paper_pipeline_parts/p11_defect_triage.py").read_text(encoding="utf-8")
    check("F31 an unavailable audit backend is recorded as unavailable",
          'triage_state = "unavailable" if unavailable else "off"' in p11)
    # F139 is NOT_A_BUG: `resolve_defect_triage_cmd`'s own docstring and
    # test_defect_triage document reusing the recorded backend. The static check
    # pins that documented contract so a later change cannot silently drop it.
    check("F139 the recorded defect-triage backend remains the documented reuse path",
          'return [str(x) for x in recorded_cmd], "recorded"' in p11
          and '"judge-backend"' not in p11)
    p03 = (WS / "paper_docx_format_parts/p03_report_cli.py").read_text(encoding="utf-8")
    check("F38 a live reader's pipe is never closed",
          "Do NOT close the pipe here" in p03)
    p04 = (WS / "paper_pipeline_parts/p04_utils.py").read_text(encoding="utf-8")
    check("F40 a symlinked tree root is refused",
          "is not the tree the caller named" in p04)
    p01 = (WS / "paper_pipeline_parts/p01_venues.py").read_text(encoding="utf-8")
    check("F53 symlinked official templates are skipped",
          "if p.is_symlink() or not p.is_file():" in p01)
    check("F57 a mismatched venue snapshot is a recorded problem",
          "recorded profile snapshot names venue" in p01)
    p28 = (WS / "paper_pipeline_parts/p28_guideline.py").read_text(encoding="utf-8")
    check("F80 the operator-root guideline copy is not read",
          "A copy at the OPERATOR root is deliberately not read" in p28)
    p12_bundle = p12 + (WS / "paper_pipeline_parts/p29_overflow_helpers.py").read_text(
        encoding="utf-8")
    check("F84 an unrecognised final status fails closed as unknown",
          'status = "unknown"' in p12_bundle)
    check("F85 a later empty report cannot mask an earlier unreadable one",
          "unreadables.append(cand)" in p12_bundle)
    check("F87 publication idempotence compares the FULL tree manifest",
          "hash_manifest(dst) == _full_manifest" in p12)
    p27 = (WS / "paper_pipeline_parts/p27_late_checks.py").read_text(encoding="utf-8")
    check("F114 selfcheck runs the p24 concern/response audit validators",
          "concern_audit_artifact_problems(caudit" in p27
          and "response_audit_artifact_problems(raudit" in p27)


def main():
    test_guideline_targets()
    test_reports_and_handoff()
    test_pdf_helpers()
    test_linear_scanners()
    test_json_encoding()
    test_redline_state()
    test_removal_vocabulary()
    test_submission_set()
    test_judge_view_guards()
    test_conflict_numbers()
    test_ranking()
    test_retry_state()
    test_deliverable_audits()
    test_mcp_results()
    test_recovery()
    test_tools_and_installers()
    test_cli_outcomes()
    test_docs()
    test_second_batch()
    test_static_batch()
    print()
    if FAILS:
        print(f"{len(FAILS)} CHECK(S) FAILED:")
        for name in FAILS:
            print(f"  - {name}")
        raise SystemExit(1)
    print("ALL 2026-12-02 WAVE-1 FIX CHECKS PASSED")


if __name__ == "__main__":
    main()
