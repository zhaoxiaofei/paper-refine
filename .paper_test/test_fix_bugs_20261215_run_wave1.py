#!/usr/bin/env python3
"""Fix-bugs wave 1 regressions for run 20261215-235059.

Each check covers one re-validated verified finding (F01-F11).
Run:  python3 .paper_test/test_fix_bugs_20261215_run_wave1.py
"""
from __future__ import annotations

import importlib.util
import inspect
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch

WS = Path(__file__).resolve().parent.parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("fb1215run_pp", WS / "paper_refine_pipeline.py")
FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix="fb1215r_"):
    p = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(p)
    return p


def make_docx(path: Path, text: str) -> None:
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    xml = (f'<?xml version="1.0" encoding="UTF-8"?>'
           f'<w:document xmlns:w="{w}"><w:body><w:p><w:r><w:t>{text}</w:t>'
           f'</w:r></w:p></w:body></w:document>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)


# ------------------------------------------------------------------ F01
def test_f01_blocked_only_audit():
    print("\n== F01 blocked-only audit is a completed outcome, not a retry ==")
    tmp = scratch("fb_f01_")
    sb = tmp / "writer"
    sb.mkdir()
    (sb / "PROMPT.md").write_text("mandate")
    out = sb / "store"
    out.mkdir()
    (out / "letter.md").write_text("n = 10\n")
    rec = {"id": "author", "kind": "add-venue", "write_retry_policy": {
        "retries": 1, "retry_backoff": 0, "retry_backoff_max": 0}}
    blocked = [{"id": f"B-{i:02d}", "file": "letter.md",
                "issue": "author must confirm scientific wording " + "x" * 80}
               for i in range(1, 24)]
    calls = []

    def fake(sb_, rec_, cmd, timeout, *args):
        calls.append(rec_.get("kind"))
        pp.write_json_atomic(sb_ / "AUDIT.json", {"rows": [], "blocked": blocked})
        return {"rc": 0, "dur": 0, "error": None}

    result = {"error": "write audit did not return a blocked result"}
    try:
        with patch.object(pp, "_execute_attempt_raw", side_effect=fake):
            result = pp.audit_write_output(sb, rec, ["stub"], 10)
    except Exception as exc:                                          # noqa: BLE001
        result = {"error": str(exc)}
    err = str(result.get("error") or "")
    check("F01 blocked-only audit is reported as blocked author work",
          result.get("status") == "blocked" and "blocked author work" in err,
          str(result.get("status")) + " " + err[:160])
    check("F01 the full blocked list is surfaced, not cut at 400 chars",
          "B-23" in err and len(err) > 1000
          and result.get("blocked_author_work") == blocked,
          f"len={len(err)} tail={err[-160:]}")
    check("F01 the blocked-only audit is not retried", calls == ["write-audit"], calls)


def test_f01_blocked_stage_does_not_retry():
    print("\n== F01 the scheduler keeps the blocked list and stops the writer ==")
    tmp = scratch("fb_f01_outer_")
    blocked = [{"id": f"B-{i:02d}", "file": "letter.md",
                "issue": "author must confirm scientific wording " + "x" * 80}
               for i in range(1, 24)]

    def fake_raw(sb_, rec_, cmd, timeout, *args, **kwargs):
        pp.write_json_atomic(sb_ / "AUDIT.json", {"rows": [], "blocked": blocked})
        return {"rc": 0, "dur": 0, "error": None}

    sb = tmp / "writer"
    (sb / "store").mkdir(parents=True)
    (sb / "PROMPT.md").write_text("mandate")
    (sb / "store" / "letter.md").write_text("n = 10\n")
    rec = {"id": "author", "kind": "add-venue", "status": "pending",
           "round": 1, "attempts": 0, "stage_attempts": 0,
           "started": None, "attempts_log": []}
    with patch.object(pp, "_execute_attempt_raw", side_effect=fake_raw):
        result = pp._execute_attempt_in(sb, rec, ["stub"], 10)
    check("F01 the execution result carries the structured blocked list",
          result.get("blocked_author_work") == blocked
          and result.get("failure_kind") == "write_quality",
          str(result.keys()))

    # Feed the real result through the real phase scheduler. With the fix,
    # apply_results keeps the list and run_phase launches exactly one attempt.
    sb2 = tmp / "scheduler"
    sb2.mkdir()
    (sb2 / "PROMPT.md").write_text("mandate")
    rec2 = {"id": "author2", "kind": "add-venue", "status": "pending",
            "round": 1, "attempts": 0, "stage_attempts": 0,
            "started": None, "attempts_log": []}

    class SCtx:
        root = tmp
        cfg = {}
        state = {}
        _tolerate_fail_override = False

        def run(self, rid):
            return rec2 if rid == "author2" else None

        def sandbox_of(self, rec_):
            return sb2

        def save_state(self):
            pass

        def log(self, *args, **kwargs):
            pass

    launches, rebuilds = [], []

    def fake_execute(c, ids, cmd, timeout, jobs, write_retry_policy=None):
        launches.append(list(ids))
        return {rid: dict(result) for rid in ids}

    def fake_rebuild(c, r):
        rebuilds.append(r["id"])
        r["status"] = "pending"

    with patch.object(pp, "execute_wave", side_effect=fake_execute), \
            patch.object(pp, "rebuild_sandbox", side_effect=fake_rebuild):
        ok, paused = pp.run_phase(
            SCtx(), ["author2"], cmd=["stub"], timeout=10, jobs=1, retries=2,
            manual=False, nowait=False, poll=1, label="test",
            retry_backoff=0, retry_backoff_max=0)
        ok_again, paused_again = pp.run_phase(
            SCtx(), ["author2"], cmd=["stub"], timeout=10, jobs=1, retries=2,
            manual=False, nowait=False, poll=1, label="test",
            retry_backoff=0, retry_backoff_max=0)
    check("F01 a blocked audit is not retried by the phase scheduler",
          not ok and not paused and not ok_again and not paused_again
          and launches == [["author2"]] and not rebuilds,
          f"ok={ok}/{ok_again} paused={paused}/{paused_again} "
          f"launches={launches} rebuilds={rebuilds}")
    check("F01 the run record keeps the complete blocked list",
          rec2.get("blocked_author_work") == blocked
          and "B-23" in str((rec2.get("attempts_log") or [{}])[-1].get("errors")),
          str(rec2.get("blocked_author_work"))[:120])


# ------------------------------------------------------------------ F02
def test_f02_work_scratch_excluded():
    print("\n== F02 work/ scratch never reaches the original judge view or document set ==")
    tmp = scratch("fb_f02_")
    root = tmp / "root"
    pristine = root / "non-revised"
    (pristine / "work").mkdir(parents=True)
    (pristine / "ms.md").write_text("Body.\n", encoding="utf-8")
    (pristine / "work" / "build.py").write_text("secret\n", encoding="utf-8")
    (pristine / "work" / "cover.docx").write_bytes(b"scratch docx")

    class FakeCtx:
        pass

    ctx = FakeCtx()
    ctx.root, ctx.pristine, ctx.state = root, pristine, {}
    man = set(pp.corpus_manifest(ctx, 1, pp.ORIGINAL_ID).get("files") or {})
    view = {rel for rel, _p in pp.corpus_files_for_view(ctx, 1, pp.ORIGINAL_ID)}
    check("F02 original manifest excludes work/",
          not any(r.startswith("work/") for r in man), sorted(man))
    check("F02 original judge view excludes work/",
          not any(r.startswith("work/") for r in view), sorted(view))
    check("F02 original manifest and view carry the same files", man == view,
          f"man={sorted(man)} view={sorted(view)}")

    base = tmp / "base"
    cand = tmp / "cand"
    for d in (base, cand):
        (d / "work").mkdir(parents=True)
        (d / "ms.md").write_text("Body.\n", encoding="utf-8")
        (d / "work" / "cover.docx").write_bytes(b"scratch docx")
    dset = pp.document_set_check([(base, "", pp.CORPUS_EXCLUDE_TOP)],
                                 [(cand, "", pp.CORPUS_EXCLUDE_TOP)])
    check("F02 work/ scratch is not a missing submission document",
          dset.get("missing") == [], str(dset.get("missing")))

    # The template-first stage records its digest under the same excluded rule.
    troot = tmp / "troot"
    out = troot / "template_rewrite" / "out"
    (out / "work").mkdir(parents=True)
    (out / "ms.md").write_text("Body.\n", encoding="utf-8")
    (out / "work" / "build.py").write_text("scratch\n", encoding="utf-8")

    class TCtx:
        def __init__(self):
            self.root = troot
            self.state = {}
            self.cfg = {}
            self.pristine = troot / "non-revised"

        def save_state(self):
            pass

    rec_stage = pp._record_template_stage(TCtx(), troot / "template_rewrite", "manual")
    want = pp.manifest_digest(pp.manifest_for_sources([(out, "", pp.CORPUS_EXCLUDE_TOP)]))
    check("F02 template stage digest excludes work/", rec_stage["digest"] == want,
          f"{rec_stage['digest'][:12]} vs {want[:12]}")

    # Setup's recorded original-state scans use the same corpus rule.
    setup_src = inspect.getsource(pp.cmd_setup)
    _start = setup_src.index('ctx.state["original_captions"]')
    _block = setup_src[_start:_start + 700]
    check("F02 setup original scans exclude work/",
          _block.count("CORPUS_EXCLUDE_TOP") >= 4
          and '(ctx.pristine, "", ())' not in _block, _block[:240])

    # The evidence-source tuples in the stage quality journal exclude work/ too.
    qsb = tmp / "quality_sb"
    (qsb / "base").mkdir(parents=True)
    (qsb / "non-revised").mkdir()
    captured = {}

    class QCtx:
        cfg = {}

        def sandbox_of(self, rec_):
            return qsb

    def capture_email(before, after, pkg_, label, evidence_sources=None):
        captured["email"] = list(evidence_sources or [])
        return [], []

    def capture_fact(before, after, pkg_, label, evidence_sources=None):
        captured["fact"] = list(evidence_sources or [])
        return [], []

    with patch.object(pp, "check_language_pass", lambda *a, **k: None), \
            patch.object(pp, "scan_regression_problems",
                         lambda *a, **k: ([], [])), \
            patch.object(pp, "email_address_change_problems", side_effect=capture_email), \
            patch.object(pp, "fact_token_change_problems", side_effect=capture_fact), \
            patch.object(pp, "manual_todo_gate", lambda *a, **k: ([], [])), \
            patch.object(pp, "author_to_complete_mode_of", lambda *a, **k: "off"):
        pp.add_stage_quality_checks(
            QCtx(), {"kind": "revise"}, [], [], qsb, "test", [], [])
    _sources = captured.get("email") or []
    check("F02 stage-quality evidence sources exclude work/",
          len(_sources) >= 2
          and all(s[2] == pp.CORPUS_EXCLUDE_TOP for s in _sources),
          str(_sources))

    # The review's M20 seed scans base/ under the same rule.
    m20sb = tmp / "m20"
    (m20sb / "base").mkdir(parents=True)
    m20_sources = []

    def capture_format(sources, policy=None):
        m20_sources.append(list(sources))
        return {"rows": [], "by_rule": {}, "high": 0, "medium": 0, "low": 0}

    class MCtx:
        cfg = {}

    with patch.object(pp, "format_policy_of", lambda *a, **k: {}), \
            patch.object(pp, "scan_format_in_sources", side_effect=capture_format):
        pp._seed_review_format_artifact(MCtx(), m20sb)
    check("F02 M20 review seed excludes work/",
          bool(m20_sources)
          and all(s[2] == pp.CORPUS_EXCLUDE_TOP for s in m20_sources[0]),
          str(m20_sources))


# ------------------------------------------------------------------ F03
def test_f03_software_version_kind():
    print("\n== F03 FACT_VERIFICATION accepts short/dotted software versions ==")
    tmp = scratch("fb_f03_")
    pkg = tmp / "pkg"
    (pkg / "work").mkdir(parents=True)
    base_row = {
        "query": "pinned env manifest version at commit abc1234",
        "source_url": "https://github.com/zhaoxiaofei/repo/blob/abc1234/env.yml",
        "checked_at": "2026-12-16",
    }
    rows = [
        dict(base_row, kind="software_version", before="Seurat", after="5.5.0",
             evidence="  - r-seurat=5.5.0=r44h"),
        dict(base_row, kind="software_version", before="UCSC liftOver", after="482",
             evidence="  - ucsc-liftover=482=h0b57e2e_0"),
        dict(base_row, kind="version", before="samtools", after="1.2.3",
             evidence="samtools 1.2.3 was reported"),
    ]
    (pkg / "work" / "FACT_VERIFICATION.json").write_text(
        json.dumps({"verifications": rows}), encoding="utf-8")
    records, problems = pp._fact_verification_rows(pkg)
    check("F03 software_version/version rows validate without problems",
          problems == [] and len(records) == 3, str(problems))
    check("F03 recorded short and dotted versions are accepted",
          {r["after"] for r in records} == {"5.5.0", "482", "1.2.3"},
          str([r.get("after") for r in records]))

    bad_unknown = dict(base_row, kind="not_a_kind", before="", after="10.1000/abc",
                       evidence="10.1000/abc")
    (pkg / "work" / "FACT_VERIFICATION.json").write_text(
        json.dumps({"verifications": [bad_unknown]}), encoding="utf-8")
    _r, probs = pp._fact_verification_rows(pkg)
    check("F03 an explicitly unknown kind is refused, not coerced to uid",
          any("unknown `kind`" in p for p in probs), str(probs))

    bad_uid = dict(base_row, kind="uid", before="", after="482",
                   evidence="value 482")
    (pkg / "work" / "FACT_VERIFICATION.json").write_text(
        json.dumps({"verifications": [bad_uid]}), encoding="utf-8")
    _r, probs2 = pp._fact_verification_rows(pkg)
    check("F03 a real UID still keeps the four-character minimum",
          any("does not look like a uid" in p for p in probs2), str(probs2))


# ------------------------------------------------------------------ F04
def test_f04_combined_pdf_derived_render():
    print("\n== F04 combined-document PDF rebuilt from a confirmed TeX fragment ==")
    tmp = scratch("fb_f04_")
    pre, cur = tmp / "pre", tmp / "cur"
    for d in (pre, cur):
        d.mkdir()
    master = "\\documentclass{article}\n\\begin{document}\n\\input{frag.tex}\n\\end{document}\n"
    (pre / "master.tex").write_text(master, encoding="utf-8")
    (cur / "master.tex").write_text(master, encoding="utf-8")
    (pre / "frag.tex").write_text("caption: the dataset\n", encoding="utf-8")
    (cur / "frag.tex").write_text("caption: the datasets\n", encoding="utf-8")
    (pre / "master.pdf").write_bytes(b"%PDF-1.4\nold\n")
    (cur / "master.pdf").write_bytes(b"%PDF-1.4\nnew rebuilt\n")
    rows = [{"id": "RP-006", "file": "frag.tex",
             "wrong": "the dataset", "correct": "the datasets"}]
    bad = pp._revised_repair_violations(pre, cur, rows, {"RP-006"})
    check("F04 a PDF whose master \\input's the confirmed TeX is admitted",
          bad == [], str(bad))
    (cur / "other.pdf").write_bytes(b"%PDF-1.4\ninvented\n")
    bad2 = pp._revised_repair_violations(pre, cur, rows, {"RP-006"})
    check("F04 an unrelated PDF is still reported as unplanned",
          bad2 == ["other.pdf"], str(bad2))


# ------------------------------------------------------------------ F05
def test_f05_lookup_rederivation_results():
    print("\n== F05 concrete lookup results are accepted as re-derivation evidence ==")
    dispositions = [
        "OK — re-derived via NCBI E-utilities esearch db=bioproject (2026-12-15): "
        "PRJNA603321 returns count 1",
        "OK — re-derived via NCBI E-utilities esummary db=gds (2026-12-15): "
        "id 200144296 is GSE144296 'A highly scalable method ...'",
        "OK — re-derived via NCBI E-utilities esearch db=bioproject (2026-12-15): "
        "PRJNA768428 returns count 1",
        "OK — re-derived via NCBI E-utilities esummary db=gds (2026-12-15): "
        "id 200185269 is GSE185269 'scONE-seq ...'",
        "OK — re-derived via NCBI E-utilities esearch db=bioproject (2026-12-15): "
        "PRJNA1088478 returns count 1",
    ]
    check("F05 all recorded concrete-result dispositions are accepted",
          all(pp._lookup_has_rederivation_evidence(d) for d in dispositions),
          str([pp._lookup_has_rederivation_evidence(d) for d in dispositions]))
    check("F05 a bare verified-in-sandbox closure is still rejected",
          not pp._lookup_has_rederivation_evidence("OK — verified in sandbox"))
    check("F05 a bare OK is still rejected",
          not pp._lookup_has_rederivation_evidence("OK"))


# ------------------------------------------------------------------ F06
def test_f06_m2_duplicate_closure_and_seed():
    print("\n== F06 M2 duplicate-occurrence closure with blank code signal ==")
    tmp = scratch("fb_f06_")
    sb = tmp / "sb"
    art = sb / "guided_review" / "artifacts"
    art.mkdir(parents=True)
    (art / "M2_references.md").write_text(
        "| # | document | entry | year | identifier | code signal | resolver | "
        "resolved work | disposition |\n|---|---|---|---|---|---|---|---|---|\n"
        "| 75 | submit-neohet-50-2-mainText-0x3ae2a69527e7.docx | 56 | 2021 | "
        "10.1038/s41592-019-0686-2 |  | not selected |  | OK — duplicate occurrence "
        "of DOI 10.1038/s41592-019-0686-2 in the SciPy (Table 1) row, not a second "
        "reference entry; the seed's 'entry 56 / year 2021' is a Table-1 parse "
        "artifact and the resolved work year matches the cited resource |\n",
        encoding="utf-8")
    problems = pp.lookup_evidence_problems(sb)
    check("F06 a truthfully documented duplicate/Table-1 parse artifact passes",
          problems == [], str(problems))
    check("F06 a failing duplicate disposition is not a positive closure",
          not pp._lookup_disposition_documents_duplicate(
              "FAIL — duplicate of DOI 10.1038/s41592-019-0686-2; "
              "not a second reference entry; unresolved"),
          "FAIL disposition was treated as a positive duplicate closure")

    fmt = pp._format_module()
    rows = [
        ("References", False, True),
        ("1. Berg JK. Forest dynamics. Ecology 2016. doi:10.1890/15-0001.1", False, False),
        ("Figures", False, True),
        ("SciPy (Table 1) row mentions 10.1038/s41592-019-0686-2", False, False),
    ]
    refs = fmt.reference_integrity_rows([("ms.docx", rows)])
    check("F06 rows after a DOCX heading are not parsed as reference entries",
          len(refs) == 1 and refs[0]["identifier"] == "10.1890/15-0001.1",
          str([r["identifier"] for r in refs]))


# ------------------------------------------------------------------ F07
def test_f07_token_renamed_non_editable():
    print("\n== F07 token-renamed edited non-editable file is not invented ==")
    tmp = scratch("fb_f07_")
    base, cand = tmp / "base", tmp / "cand"
    for d in (base, cand):
        d.mkdir()
    (base / "main.md").write_text("Body\n", encoding="utf-8")
    (cand / "main.md").write_text("Body revised\n", encoding="utf-8")
    (base / "submit-X-0x111111111111.pdf").write_bytes(b"%PDF-1.4 old bytes\n")
    (cand / "submit-X-0x222222222222.pdf").write_bytes(b"%PDF-1.4 edited bytes\n")
    got = pp.document_set_check([(base, "", ())], [(cand, "", ())])
    check("F07 token-renamed edited non-editable file is not reported added",
          got.get("added_non_editable") == [], str(got.get("added_non_editable")))
    (cand / "extra.pdf").write_bytes(b"%PDF-1.4 truly new\n")
    got2 = pp.document_set_check([(base, "", ())], [(cand, "", ())])
    check("F07 a genuinely new non-editable file is still reported",
          got2.get("added_non_editable") == ["extra.pdf"],
          str(got2.get("added_non_editable")))


# ------------------------------------------------------------------ F08
def test_f08_readme_prose_detail():
    print("\n== F08 MANUAL_STEPS prose detail does not trigger the readme warning ==")
    tmp = scratch("fb_f08_")
    pkg = tmp / "pkg"
    pkg.mkdir()
    (pkg / "MANUAL_STEPS.md").write_text(
        "# MANUAL STEPS\n\nThis file carries prose detail only.\n\n"
        "1. Check the corrected wording.\n2. Confirm the accession number.\n"
        "3. Verify the reporting summary.\n", encoding="utf-8")
    (pkg / "README-AUTHOR-TO-COMPLETE.md").write_text(
        "# Author to complete\n\n"
        "| TODO item ID | importance | author action | description |\n"
        "|---|---|---|---|\n"
        "| T-001 | major | CONFIRM/REJECT correction made by LLMs | Check wording. |\n"
        "| T-002 | minor | CONFIRM/REJECT correction made by LLMs | Confirm accession. |\n"
        "| T-003 | minor | CONFIRM/REJECT correction made by LLMs | Verify summary. |\n",
        encoding="utf-8")
    errs, warns = pp.manual_todo_gate(pkg, write=False, mode="readme")
    check("F08 readme mode does not warn about MANUAL_STEPS prose detail",
          not any("only prose/legacy" in w for w in warns), str(warns))
    check("F08 the valid table itself has no errors", errs == [], str(errs))

    # The target file's own uncovered bullets still warn.
    (pkg / "README-AUTHOR-TO-COMPLETE.md").write_text(
        "# Author to complete\n\n"
        "| TODO item ID | importance | author action | description |\n"
        "|---|---|---|---|\n"
        "| T-001 | major | CONFIRM/REJECT correction made by LLMs | Check wording. |\n"
        "- An extra checklist item not in the table.\n", encoding="utf-8")
    _e2, wsent1 = pp.manual_todo_gate(pkg, write=False, mode="readme")
    check("F08 an uncovered bullet in the policy target file still warns",
          any("only prose/legacy" in w for w in wsent1), str(wsent1))


# ------------------------------------------------------------------ F09
def test_f09_retokenize_after_format_fix():
    print("\n== F09 format-fixed tokenized package is re-tokenized ==")
    tmp = scratch("fb_f09_")
    pkg = tmp / "pkg"
    pkg.mkdir()
    doc = pkg / "submit-test.docx"
    make_docx(doc, "Original text for token.")
    old_token = pp.revision_token_for_dir(pkg)["token"]
    tokenized = pkg / f"submit-test-{old_token}.docx"
    doc.rename(tokenized)
    check("F09 fixture starts with a consistent token",
          pp.revision_token_for_dir(pkg).get("consistent") is True,
          str(pp.revision_token_for_dir(pkg))[:200])
    # Format normalization changes the bytes after the token was applied.
    make_docx(tokenized, "Normalized text changes the content token.")
    rec = {"id": "r1_a2_revise", "kind": "revise",
           "format_fix": {"changes": True}}
    warns, errs = [], []
    pp._retokenize_after_format_fix(rec, pkg, warns, errs)
    info = pp.revision_token_for_dir(pkg)
    new_token = info["token"]
    check("F09 re-tokenization succeeds without errors",
          errs == [] and new_token and new_token != old_token,
          f"errs={errs} old={old_token} new={new_token}")
    check("F09 filenames carry the new content-derived token and are consistent",
          (pkg / f"submit-test-{new_token}.docx").is_file()
          and not tokenized.exists() and info.get("consistent") is True,
          str(sorted(p.name for p in pkg.iterdir())))
    pp._record_revision_token(rec, pkg, warns, errs, pipeline_changed=True)
    check("F09 no stale-token warning remains", warns == [], str(warns))


def test_f09_pkg2_retokenize_without_format_changes():
    print("\n== F09 PKG-2 byte edit with zero formatting changes is re-tokenized ==")
    tmp = scratch("fb_f09_pkg2_")
    sb = tmp / "runs"
    pkg = sb / "revised"
    (pkg / "code").mkdir(parents=True)
    (pkg / "code" / "analysis.py").write_text("print('x')\n", encoding="utf-8")
    (pkg / "ms.md").write_text(
        "Results\n\nThe values were produced by analysis.py.\n", encoding="utf-8")
    old_token = pp.revision_token_for_dir(pkg)["token"]
    tok = pkg / f"ms-{old_token}.md"
    (pkg / "ms.md").rename(tok)
    check("R01 fixture starts with a consistent token",
          pp.revision_token_for_dir(pkg).get("consistent") is True,
          str(pp.revision_token_for_dir(pkg))[:160])
    root = tmp / "root"
    ctx = type("C", (), {
        "cfg": {"format_fix": "off"},
        "root": root,
        "reports_dir": root / "reports",
        "sandbox_of": lambda self, rec: sb,
    })()
    rec = {"id": "r1_a2_revise", "kind": "revise"}
    warns, errs = [], []
    noop = lambda *a, **k: None                                      # noqa: E731
    with patch.object(pp, "_validate_package_for_format_fix", noop), \
         patch.object(pp, "_after_evidence_gate_for_format_fix", noop), \
         patch.object(pp, "package_gates_without_format_fix", noop), \
         patch.object(pp, "zotero_field_continuity_check", lambda *a, **k: {}), \
         patch.object(pp, "strip_stage_non_shippable",
                      lambda *a, **k: {"removed": []}), \
         patch.object(pp, "ensure_handoff_readme", lambda *a, **k: {}), \
         patch.object(pp, "hold_internal_readme_notes", lambda *a, **k: []):
        pp._format_fix_stage_package(ctx, rec, pkg, warns, errs)
    strip = rec.get("reference_strip") or {}
    check("R01 PKG-2 removes the dangling sentence under format_fix=off",
          strip.get("removed") == 1
          and rec["format_fix"].get("skipped") == "format_fix=off",
          str(strip)[:200])
    check("R01 the stage records the orchestrator byte change",
          rec["format_fix"].get("package_bytes_changed") is True,
          str(rec["format_fix"])[:200])
    after = pp.revision_token_for_dir(pkg)
    check("R01 the PKG-2 edit leaves the pre-edit filename token stale",
          after.get("consistent") is False and after.get("token") != old_token,
          f"consistent={after.get('consistent')} old={old_token} new={after.get('token')}")
    pp._retokenize_after_format_fix(rec, pkg, warns, errs)
    new_token = after["token"]
    info = pp.revision_token_for_dir(pkg)
    check("R01 the helper re-tokenizes the PKG-2-edited package",
          errs == [] and (pkg / f"ms-{new_token}.md").is_file()
          and not tok.exists() and info.get("consistent") is True,
          f"errs={errs} files={sorted(p.name for p in pkg.iterdir())}")
    warn2 = []
    pp._record_revision_token(rec, pkg, warn2, errs, pipeline_changed=False)
    check("R01 no unexplained agent-edit mismatch warning is recorded",
          warn2 == [], str(warn2))

    # A genuine agent-caused mismatch with no orchestrator byte-change signal
    # must still be reported, not silently re-tokenized.
    pkg2 = tmp / "agent_pkg"
    pkg2.mkdir()
    make_docx(pkg2 / "submit-test.docx", "Original agent text.")
    t_old = pp.revision_token_for_dir(pkg2)["token"]
    t_tok = pkg2 / f"submit-test-{t_old}.docx"
    (pkg2 / "submit-test.docx").rename(t_tok)
    make_docx(t_tok, "Agent edited the bytes without applying the token.")
    rec2 = {"id": "r1_a2_revise", "kind": "revise", "format_fix": {"changes": 0}}
    wstruct2, e3 = [], []
    pp._retokenize_after_format_fix(rec2, pkg2, wstruct2, e3)
    check("R01 an agent-caused mismatch without an orchestrator edit is not masked",
          t_tok.exists()
          and pp.revision_token_for_dir(pkg2).get("consistent") is False,
          str(sorted(p.name for p in pkg2.iterdir())))


# ------------------------------------------------------------------ F10
def test_f10_role_map_with_evidence_twin():
    print("\n== F10 evidence-area mirror copy does not refuse the whole role map ==")
    pp.configure_document_roles(None)
    rep = pp.configure_document_roles([
        {"path": "raw-data/bench-results.pdf", "role": "evidence"},
        {"path": "submit-supp/bench-results.pdf",
         "role": "supplementary_information"},
    ])
    check("F10 submission declaration is installed beside the evidence copy",
          rep.get("installed") and rep.get("count") == 1 and not rep.get("problems"),
          str(rep))
    check("F10 the submission copy resolves to the declared role",
          pp.declared_document_role("submit-supp/bench-results.pdf")
          == ("supplementary_information", True),
          str(pp.declared_document_role("submit-supp/bench-results.pdf")))
    # Two non-evidence submission paths folding to one key are still refused.
    rep2 = pp.configure_document_roles([
        {"path": "upload/a/main.docx", "role": "main_manuscript"},
        {"path": "upload/b/main.docx", "role": "main_manuscript"},
    ])
    check("F10 two submission paths folding to one key are still refused",
          not rep2.get("installed") and bool(rep2.get("problems")), str(rep2))
    pp.configure_document_roles(None)


# ------------------------------------------------------------------ F11
def test_f11_warning_lists_and_preview():
    print("\n== F11 warning id lists keep whole ids and mark truncation ==")
    ids = [f"F-{i:03d}" for i in range(1, 10)]
    summary = pp._summary_ids(ids, 5)
    check("F11 summary lists whole ids with an explicit remainder marker",
          summary == "F-001, F-002, F-003, F-004, F-005, ... (+4 more)",
          summary)
    long_text = ("this is a long warning " * 12).strip()
    preview = pp._warning_preview(long_text, 120)
    check("F11 console preview is bounded, ends with an ellipsis and keeps words",
          len(preview) <= 120 and preview.endswith("...")
          and not preview[:-3].endswith(" "),
          preview)
    p07 = (WS / "paper_pipeline_parts/p07_stage_quality_journal.py").read_text(encoding="utf-8")
    p08 = (WS / "paper_pipeline_parts/p08_selection_driver.py").read_text(encoding="utf-8")
    check("F11 the dropped/fixed/REREAD warning builders use the summary helper",
          "dropped_ids[:5]" not in p07 and "_missing[:6]" not in p07
          and "'dropped_ids') or [])[:80]" not in p07)
    check("F11 the console warning preview uses the bounded helper",
          "_warning_preview('; '.join(rec['postcheck']['warnings']), 120)" in p08)


def main():
    for fn in (test_f01_blocked_only_audit, test_f01_blocked_stage_does_not_retry,
               test_f02_work_scratch_excluded,
               test_f03_software_version_kind, test_f04_combined_pdf_derived_render,
               test_f05_lookup_rederivation_results,
               test_f06_m2_duplicate_closure_and_seed,
               test_f07_token_renamed_non_editable, test_f08_readme_prose_detail,
               test_f09_retokenize_after_format_fix,
               test_f09_pkg2_retokenize_without_format_changes,
               test_f10_role_map_with_evidence_twin,
               test_f11_warning_lists_and_preview):
        fn()
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} check(s): {FAILS}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
