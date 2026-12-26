#!/usr/bin/env python3
"""Regression checks for the 2026-12-21 final-debug fix-bugs wave 1.

Covers the 33 verified candidates F001, F005, F006, F008, F009, F010, F011,
F012, F013, F014, F016, F017, F019, F020, F022, F028, F029, F030, F031, F033,
F034, F038, F039, F040, F041, F042, F044, F045, F047, F048, F049, F050, F052.

Run:  python3 .paper_test/test_fix_bugs_20261221_debug_wave1.py
"""
from __future__ import annotations

import contextlib
import http.server
import importlib.util
import inspect
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

WS = Path(__file__).resolve().parent.parent
PIPELINE = WS / "paper_refine_pipeline.py"
sys.path.insert(0, str(WS / "agent-common"))
sys.path.insert(0, str(WS))
spec = importlib.util.spec_from_file_location("fb1221dbg", PIPELINE)
pp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pp
spec.loader.exec_module(pp)

FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix="fb1221d_"):
    p = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(p)
    return p


def write(path: Path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


def load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def run_py(code, timeout=15, env=None):
    e = dict(os.environ)
    if env:
        e.update(env)
    return subprocess.run([sys.executable, "-B", "-c", code],
                          capture_output=True, text=True, timeout=timeout, env=e)


def make_fake_latexmk(bin_dir: Path, body: str) -> None:
    exe = bin_dir / "latexmk"
    exe.write_text("#!/bin/sh\nfor a in \"$@\"; do last=\"$a\"; done\n"
                   "out=\"${last%.tex}.pdf\"\n" + body, encoding="utf-8")
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


# ------------------------------------------------------------------ F001
def t_f001():
    print("\n== F001: write-audit companion allowlist ==")
    d = scratch("f001_")
    (d / "work").mkdir()
    write(d / "doc.md", "Old.\n")
    write(d / "README-AUTHOR-TO-COMPLETE.md", "handoff\n")
    write(d / "work" / "R6_language.md", "scratch\n")
    write(d / "CHANGELOG.md", "log\n")
    write(d / "other.md", "prose\n")
    row = {"id": "AUD-1", "file": "doc.md", "location": "line 1",
           "wrong": "Old.", "correct": "New.", "basis": "doc.md:1",
           "edit": "x", "evidence": "doc.md:1 quotes Old."}
    for comp in ("README-AUTHOR-TO-COMPLETE.md", "work/R6_language.md", "CHANGELOG.md"):
        aud = write(d / ("A-" + comp.replace("/", "_") + ".json"),
                    json.dumps({"rows": [dict(row, companion_files=[comp])]}))
        try:
            plan = pp._write_plan(aud, d)
            ok, err = len(plan) == 1, ""
        except Exception as exc:                                  # noqa: BLE001
            ok, err = False, f"{type(exc).__name__}: {exc}"
        check(f"F001 companion {comp!r} is accepted", ok, err)
    bad = write(d / "A-bad.json", json.dumps({"rows": [dict(row, companion_files=["other.md"])]}))
    try:
        pp._write_plan(bad, d)
        rejected = False
    except ValueError:
        rejected = True
    check("F001 a non-bookkeeping companion is still rejected", rejected)


# ------------------------------------------------------------------ F005
def t_f005():
    print("\n== F005: page locators fail closed ==")
    check("F005 a page-only locator returns None (unresolvable), not []",
          pp._repair_location_regions("alpha beta gamma", "p. 3") is None)
    check("F005 an unresolvable page locator does not prove an addition already present",
          pp._repair_addition_at_location("x.md", "alpha beta gamma", "beta", "p. 3") is False)
    check("F005 a no-locator addition still keeps the global no-op check",
          pp._repair_addition_at_location("x.md", "alpha beta gamma", "beta", "") is True)


# ------------------------------------------------------------------ F006
def t_f006():
    print("\n== F006: invented token rename is not authorized ==")
    d = scratch("f006_")
    pre = d / "pre"; after = d / "after"
    write(pre / "main-0x40084534e999.tex", "Hello\n")
    write(after / "main-0xdeadbeef1234.tex", "Hello\n")
    ledger = write(d / "LEDGER.json", json.dumps({"rows": []}))
    try:
        pp._write_repair_check(pre, after, [], ledger)
        rejected = False
        detail = "accepted"
    except ValueError as exc:
        rejected = True
        detail = str(exc)
    check("F006 a rename to an invented 0x token is rejected", rejected, detail)


# ------------------------------------------------------------------ F008/F052
def t_f008_f052():
    print("\n== F008/F052: rescue cannot move into a directory or adopt a symlink ==")
    root = scratch("f008_")
    sb = root / "runs" / "r1_a2_revise"
    write(sb / "revision_report.json", '{"ok": true}\n')
    (sb / "revised" / "revision_report.json").mkdir(parents=True)
    ctx = SimpleNamespace(sandbox_of=lambda rec: sb)
    notes = pp.rescue_misplaced_deliverable(ctx, {"id": "r1_a2_revise", "kind": "revise", "round": 1})
    target = sb / "revised" / "revision_report.json"
    check("F008 an existing directory at the canonical path is NOT adopted",
          any("NOT adopted" in n for n in notes) and not any("ADOPTED (moved into place)" in n for n in notes),
          str(notes))
    check("F008 the stray file is left alone and nothing was moved inside the directory",
          (sb / "revision_report.json").is_file() and target.is_dir()
          and not (target / "revision_report.json").exists())
    # F052: a symlink stray is not an adoptable deliverable.
    root2 = scratch("f052_")
    sb2 = root2 / "runs" / "r1_a2_revise"
    (sb2 / "revised").mkdir(parents=True)
    victim = root2 / "outside.json"
    write(victim, '{"outside": true}\n')
    os.symlink(victim, sb2 / "revision_report.json")
    check("F052 _usable_deliverable refuses a symlink",
          pp._usable_deliverable(sb2 / "revision_report.json") is False)
    notes2 = pp.rescue_misplaced_deliverable(
        SimpleNamespace(sandbox_of=lambda rec: sb2),
        {"id": "r1_a2_revise", "kind": "revise", "round": 1})
    check("F052 a stray symlink is not adopted", not (sb2 / "revised" / "revision_report.json").exists()
          and (sb2 / "revision_report.json").is_symlink(), str(notes2))


# ------------------------------------------------------------------ F009/F010
def t_f009_f010():
    print("\n== F009/F010: PDF render refuses symlink/non-regular destinations ==")
    d = scratch("f009_")
    pkg = d / "pkg"; pkg.mkdir()
    write(pkg / "main.tex", "\\documentclass{article}\\begin{document}x\\end{document}\n")
    bin_dir = d / "bin"; bin_dir.mkdir()
    make_fake_latexmk(bin_dir, "printf '%%PDF-1.4\\n1 0 obj\\n<<>>\\nendobj\\n%%%%EOF\\n' > \"$out\"\nexit 0\n")
    out_dir = d / "pdfs" / "main.pdf"
    out_dir.mkdir(parents=True)
    old_path = os.environ.get("PATH", "")
    os.environ["PATH"] = str(bin_dir) + os.pathsep + old_path
    try:
        res = pp.compile_latex_pdf(pkg, "main.tex", out_dir)
    finally:
        os.environ["PATH"] = old_path
    check("F009 a directory render destination is refused",
          res.get("ok") is False and "refusing" in str(res.get("error")),
          str(res)[:200])
    check("F009 no PDF was written inside the directory", not (out_dir / "main.pdf").exists())

    # F010: distinct-name DOCX collision branch.
    d2 = scratch("f010_")
    root = d2 / "root"; root.mkdir()
    src = root / "pkg"; src.mkdir()
    write(src / "main.tex", "\\documentclass{article}\\begin{document}x\\end{document}\n")
    write(src / "main.docx", b"PK\x03\x04fake")
    out_root = root / "pdfs" / "r1"; out_root.mkdir(parents=True)
    blocked = out_root / "main-docx.pdf"
    blocked.mkdir()
    ctx = SimpleNamespace(root=root)
    orig_compile = pp.compile_latex_pdf
    orig_conv = pp.convert_docx_to_pdf_persistent

    def fake_conv(docx, outdir):
        outdir = Path(outdir)
        outdir.mkdir(parents=True, exist_ok=True)
        (outdir / (Path(docx).stem + ".pdf")).write_bytes(
            b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n")
        return {"ok": True, "tool": "fake", "pages": 1}

    pp.compile_latex_pdf = lambda *a, **k: {"ok": False, "error": "fixture"}
    pp.convert_docx_to_pdf_persistent = fake_conv
    try:
        docs = pp.render_pdf_set(ctx, "r1", [(src, "", ())], out_root)
    finally:
        pp.compile_latex_pdf = orig_compile
        pp.convert_docx_to_pdf_persistent = orig_conv
    docx_rows = [r for r in docs if r.get("kind") == "docx"]
    check("F010 the collision destination directory is refused",
          len(docx_rows) == 1 and docx_rows[0].get("ok") is False
          and "refusing" in str(docx_rows[0].get("error")),
          str(docx_rows)[:300])
    check("F010 no PDF was moved inside the directory",
          blocked.is_dir() and not (blocked / "main.pdf").exists())


# ------------------------------------------------------------------ F011
def t_f011():
    print("\n== F011: review_finding_index tolerates malformed archives ==")
    d = scratch("f011_")
    rep = d / "reports"; (rep / "round1_review").mkdir(parents=True)
    write(rep / "round1_review" / "findings.json", json.dumps({"findings": 5}))
    ctx = SimpleNamespace(reports_dir=rep)
    try:
        out = pp.review_finding_index(ctx, 1)
        ok, err = out == {}, str(out)
    except Exception as exc:                                      # noqa: BLE001
        ok, err = False, f"{type(exc).__name__}: {exc}"
    check("F011 a non-list archived findings member does not crash", ok, err)
    write(rep / "round1_review" / "findings.json",
          json.dumps({"findings": [{"id": "F-001", "severity": "Major"}]}))
    check("F011 a valid archive is still indexed",
          (pp.review_finding_index(ctx, 1).get("F-001") or {}).get("severity") == "Major")


# ------------------------------------------------------------------ F012
def t_f012():
    print("\n== F012: prior_audit_disposition_problems reports malformed findings ==")
    sb = scratch("f012_")
    write(sb / "prior_audit" / "UNRESOLVED.md", "- base/main.md:12 — mismatch\n")
    try:
        probs = pp.prior_audit_disposition_problems(sb, {"findings": 5})
        ok = any("malformed" in p and "not a list" in p for p in probs)
        err = str(probs)
    except Exception as exc:                                      # noqa: BLE001
        ok, err = False, f"{type(exc).__name__}: {exc}"
    check("F012 malformed findings value is a named problem, not a crash", ok, err)


# ------------------------------------------------------------------ F013
def t_f013():
    print("\n== F013: prior-round reconciliation rejects a non-list prior findings member ==")
    d = scratch("f013_")
    write(d / "prior_round" / "findings.json", json.dumps({"findings": 5}))
    errs, warns = [], []
    try:
        pp.check_review_contract(None, d, {"findings": []}, errs, warns)
        ok = any("prior_round/findings.json" in e and "not a list" in e for e in errs)
        err = str([e for e in errs if "prior_round" in e])
    except Exception as exc:                                      # noqa: BLE001
        ok, err = False, f"{type(exc).__name__}: {exc}"
    check("F013 malformed prior findings is a recorded gate error, not a crash", ok, err)


# ------------------------------------------------------------------ F014
def t_f014():
    print("\n== F014: concern-repair postcheck tolerates malformed findings.json ==")
    d = scratch("f014_")
    sb = d / "repair"; sb.mkdir()
    con_sb = d / "concerns"; (con_sb / "concerns").mkdir(parents=True)
    (con_sb / "guided_review").mkdir(parents=True)
    aud_sb = d / "concern_audit"; aud_sb.mkdir()
    write(aud_sb / pp.CONCERN_AUDIT_JSON_REL,
          json.dumps({"rows": [{"id": "C1", "verdict": "dropped"}]}))
    write(sb / pp.CONCERN_REPAIR_LEDGER_REL,
          json.dumps({"rows": [{"id": "C1", "verdict": "confirmed"}]}))
    write(sb / pp.FINDINGS_REL, json.dumps({"findings": 5}))

    class Ctx:
        def run(self, rid):
            if rid == pp.rid_concerns(1):
                return {"id": rid, "sandbox": str(con_sb)}
            if rid == pp.rid_concern_audit(1):
                return {"id": rid, "sandbox": str(aud_sb)}
            return None

        def sandbox_of(self, rec):
            if str(rec.get("id") or "") == "r1_concern_repair":
                return sb
            return Path(rec["sandbox"])

    rec = {"id": "r1_concern_repair", "kind": "concern_repair", "round": 1,
           "status": "done", "concern_repair_source": {}}
    patches = [
        ("_marker_checks", lambda *a, **k: None),
        ("structured_output_problems", lambda *a, **k: []),
        ("inherited_structured_output_notes", lambda *a, **k: []),
        ("original_submission_staging_problems", lambda *a, **k: []),
        ("journal_ledger_problems", lambda *a, **k: {"concerns": []}),
        ("_concern_location_problems", lambda *a, **k: []),
        ("concerns_finding_list_problems", lambda *a, **k: ([], [], None)),
        ("journal_concern_rows", lambda *a, **k: []),
        ("concern_repair_ledger_problems", lambda *a, **k: []),
        ("input_mismatches", lambda *a, **k: []),
    ]
    saved = {}
    try:
        for name, fn in patches:
            saved[name] = getattr(pp, name)
            setattr(pp, name, fn)
        ok, errs, warns, _ = pp.postcheck_concern_repair(Ctx(), rec)
        ok_msg = any("non-list" in e and "findings" in e for e in errs)
        detail = str(errs)[:300]
    except Exception as exc:                                      # noqa: BLE001
        ok_msg, detail = False, f"{type(exc).__name__}: {exc}"
    finally:
        for name, fn in saved.items():
            setattr(pp, name, fn)
    check("F014 malformed findings list is reported, not iterated/crashed", ok_msg, detail)


# ------------------------------------------------------------------ F016/F017
def t_f016_f017():
    print("\n== F016/F017: cold-start helpers tolerate malformed findings members ==")
    orig = pp.cold_start_findings_rows
    pp.cold_start_findings_rows = lambda ctx, r: [{"id": "X-901", "location": "l"}]
    try:
        try:
            merged, added, _remap = pp.cold_start_merged_review_doc(
                SimpleNamespace(), 1, {"findings": 5})
            ids = [f.get("id") for f in (merged or {}).get("findings") or []]
            ok, err = "X-901" in ids, str(ids)
        except Exception as exc:                                  # noqa: BLE001
            ok, err = False, f"{type(exc).__name__}: {exc}"
    finally:
        pp.cold_start_findings_rows = orig
    check("F016 a non-list base findings member does not crash the merge", ok, err)

    d = scratch("f017_")
    ctx = SimpleNamespace(run=lambda rid: None, reports_dir=d / "reports")
    write(ctx.reports_dir / "round1_review" / "findings_cold_start_review.json",
          json.dumps({"findings": 5}))
    try:
        rows = pp.cold_start_findings_rows(ctx, 1)
        ok, err = rows == [], str(rows)
    except Exception as exc:                                      # noqa: BLE001
        ok, err = False, f"{type(exc).__name__}: {exc}"
    check("F017 a malformed archived cold-start document returns [] without crashing", ok, err)
    write(ctx.reports_dir / "round1_review" / "findings_cold_start_review.json",
          json.dumps({"findings": [{"id": "X-902"}]}))
    check("F017 a valid archived cold-start document still loads",
          [r.get("id") for r in pp.cold_start_findings_rows(ctx, 1)] == ["X-902"])


# ------------------------------------------------------------------ F019/F020
def t_f019_f020():
    print("\n== F019/F020: MCP config FIFO reads do not block ==")
    d = scratch("f019_")
    cfg_home = d / "codex"; cfg_home.mkdir()
    os.mkfifo(cfg_home / "config.toml")
    env = {"CODEX_HOME": str(cfg_home)}
    code1 = (
        "import sys\n"
        f"sys.path[:0] = [{str(WS / 'agent-common')!r}, {str(WS)!r}]\n"
        "import paper_refine_pipeline as p\n"
        "print(repr(p.mcp_server_unusable_reason('x')))\n"
    )
    for label, code in (("F019 mcp_server_unusable_reason", code1),
                        ("F020 mcp_server_spec",
                         code1.replace("mcp_server_unusable_reason('x')", "mcp_server_spec('x')"))):
        try:
            proc = run_py(code, timeout=8, env=env)
            ok = proc.returncode == 0 and "Traceback" not in proc.stderr
            err = (proc.stdout + proc.stderr).strip()[-160:]
        except subprocess.TimeoutExpired:
            ok, err = False, "blocked on FIFO (timeout)"
        check(f"{label} does not block on a config FIFO", ok, err)


# ------------------------------------------------------------------ F022
def t_f022():
    print("\n== F022: shipped default venue profile uses the bounded reader ==")
    src = inspect.getsource(pp._shipped_default_venue_profile)
    helper = inspect.getsource(pp._read_shipped_venue_json)
    check("F022 _shipped_default_venue_profile uses the bounded no-follow reader",
          "_read_shipped_venue_json(p)" in src and "p.read_text" not in src
          and "O_NOFOLLOW" in helper and "read_json" in helper)


# ------------------------------------------------------------------ F028
def t_f028():
    print("\n== F028: selfcheck reads state.json with the state cap ==")
    d = scratch("f028_")
    root = d / "root"
    sb = root / "runs" / "r1_x"
    sb.mkdir(parents=True)
    write(root / "state.json", json.dumps({"runs": {"r1_x": {"id": "r1_x", "kind": "revise"}}}))
    old_json, old_state = pp.MAX_JSON_BYTES, pp.MAX_STATE_BYTES
    pp.MAX_JSON_BYTES = 16
    pp.MAX_STATE_BYTES = 10000
    try:
        rec = pp._sandbox_run_record(sb, "r1_x")
    finally:
        pp.MAX_JSON_BYTES, pp.MAX_STATE_BYTES = old_json, old_state
    check("F028 a valid state.json over the agent JSON cap is still read",
          isinstance(rec, dict) and rec.get("id") == "r1_x", str(rec))


# ------------------------------------------------------------------ F029
def t_f029():
    print("\n== F029: canonical guideline outranks root legacy alias ==")
    d = scratch("f029_")
    write(d / "README-REVISION-GUIDELINE.md", "venue: old-root-alias\n")
    write(d / "raw-data" / "README-AUTHOR-PROVIDED-INSTRUCTION.xml",
          '<paper-refine-author-instruction version="1"><venue>canonical-raw</venue></paper-refine-author-instruction>\n')
    settings = pp.read_guideline_settings_from_source(d)
    check("F029 the raw-data canonical guideline wins over a root legacy alias",
          settings.get("venue") == "canonical-raw", str(settings))
    cands = [p.relative_to(d).as_posix()
             for p in pp._guideline_candidate_paths(SimpleNamespace(pristine=d))]
    check("F029 candidate order lists both canonical XML names before legacy aliases",
          cands[0] == "README-AUTHOR-PROVIDED-INSTRUCTION.xml"
          and cands[1] == "raw-data/README-AUTHOR-PROVIDED-INSTRUCTION.xml"
          and cands[2] == "README-AUTHOR-PROVIDED-INSTRUCTION.md",
          str(cands))


# ------------------------------------------------------------------ F030
def t_f030():
    print("\n== F030: convert_corpus standalone fallback regex parity ==")
    d = scratch("f030_")
    dst = d / "a" / "paper-skills" / "paper-review" / "scripts" / "convert_corpus.py"
    dst.parent.mkdir(parents=True)
    shutil.copyfile(WS / "paper-skills" / "paper-review" / "scripts" / "convert_corpus.py", dst)
    cc = load_mod("fb1221dbg_cc", dst)
    names = ["README-AUTHOR-PROVIDED-INSTRUCTION.xml",
             "README-AUTHOR-PROVIDED-INSTRUCTION.md",
             "README-AUTHOR-COMPLETED-REVISION-GUIDELINE.md",
             "README-REVISION-GUIDELINE.md",
             "README-DIRECTORY-STRUCTURE.md",
             "README-DIRECTORY-STRUCURE.md",
             "paper-refine.config.json", "paper_refine.config.json"]
    missing = [n for n in names if not cc.BOOKKEEPING_NAME_RE.match(n)]
    check("F030 the standalone fallback regex matches every shared bookkeeping name",
          not missing, str(missing))


# ------------------------------------------------------------------ F031
def t_f031():
    print("\n== F031: standalone submission predicate strips the basename ==")
    rt = load_mod("fb1221dbg_rt",
                  WS / "paper-skills" / "paper-revise" / "scripts" / "revision_token.py")
    rel = "submission/ ~$doc.docx"
    check("F031 a leading-space Word owner file is not submitted",
          rt._is_submitted_rel(rel) is False and pp.submission_rel_selected(rel) is False,
          f"standalone={rt._is_submitted_rel(rel)} pipeline={pp.submission_rel_selected(rel)}")


# ------------------------------------------------------------------ F033/F034
def t_f033_f034():
    print("\n== F033/F034: trailing backslash before a tight closing pipe ==")
    for val in ("path C:\\", "a\\\\", "tail\\"):
        row = "|" + pp.md_table_cell(val) + "|"
        cells1 = pp._manual_md_cells(row)
        cells2 = pp._table_line_cells(row)
        check(f"F033 _manual_md_cells round-trips {val!r}", cells1 == [val], str(cells1))
        check(f"F034 _table_line_cells round-trips {val!r}", cells2 == [val], str(cells2))
    esc = "|" + pp.md_table_cell("a|b") + "|"
    check("F033 an escaped pipe inside a cell is still preserved",
          pp._manual_md_cells(esc) == ["a|b"], str(pp._manual_md_cells(esc)))


# ------------------------------------------------------------------ R01
def t_r01():
    print("\n== R01: _m1b_cells trailing backslash before a tight closing pipe ==")
    for val in ("path C:\\", "a\\\\", "tail\\", "a|b", "a\\|b"):
        row = "|" + pp.md_table_cell(val) + "|"
        cells = pp._m1b_cells(row)
        check(f"R01 _m1b_cells round-trips {val!r}", cells == [val], str(cells))


# ------------------------------------------------------------------ F038
def t_f038():
    print("\n== F038: model-agent endpoint context requires exact ints ==")
    router = load_mod("fb1221dbg_ma", WS / "paper_model_agent.py")
    cat = [{"id": "m", "context_length": True}]
    check("F038 bool is not coerced to 1", router._endpoint_context(cat, "m") is None)
    cat = [{"id": "m", "context_length": 10.9}]
    check("F038 float is not truncated", router._endpoint_context(cat, "m") is None)
    cat = [{"id": "m", "context_length": "1000"}]
    check("F038 string is not coerced", router._endpoint_context(cat, "m") is None)
    cat = [{"id": "m", "context_length": float("1e400")}]
    try:
        got = router._endpoint_context(cat, "m")
        ok, err = got is None, str(got)
    except Exception as exc:                                      # noqa: BLE001
        ok, err = False, f"{type(exc).__name__}: {exc}"
    check("F038 non-finite float does not raise OverflowError", ok, err)
    cat = [{"id": "m", "context_length": 4096}]
    check("F038 a valid int context length still works",
          router._endpoint_context(cat, "m") == 4096)


# ------------------------------------------------------------------ F039
def t_f039():
    print("\n== F039: add-venue honours the root's recorded audit policy ==")
    d = scratch("f039_")
    root = d / "root"; root.mkdir()
    (root / "non-revised").mkdir()
    write(root / "pipeline_config.json", json.dumps({"add_venue_audit": "on"}))
    store = d / "profiles"; store.mkdir()
    sb = d / "sb"; (sb / "store").mkdir(parents=True)
    generic = json.loads((WS / "venue_profiles" / "generic.json").read_text(encoding="utf-8"))
    profile = dict(generic, id="testven", label="Test Venue")
    write(sb / "store" / "testven.json", json.dumps(profile))
    write(sb / "_pipeline_done.json",
          json.dumps({"stage": "add-venue", "status": "complete", "error": None}))
    args = SimpleNamespace(
        venue="testven", profiles_dir=str(store), publish_only=True,
        from_sandbox=str(sb), journal=None, article_type=None, no_download=True,
        agent="manual", agent_cmd=None, timeout=10, root=str(root), retries=0,
        retry_backoff=0, retry_backoff_max=0, add_venue_audit=None,
        force_rebuild_profile=False)
    called = []
    orig = pp.write_quality_problem
    orig_argv = sys.argv
    pp.write_quality_problem = lambda *a, **k: called.append(a) or "needs-audit"
    sys.argv = [sys.argv[0], "--root", str(root)]
    out = io.StringIO()
    code = 0
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            pp.cmd_add_venue(args)
    except SystemExit as exc:
        code = int(exc.code or 0)
    finally:
        pp.write_quality_problem = orig
        sys.argv = orig_argv
    check("F039 the recorded add_venue_audit=on routes into the audit/repair gate",
          bool(called) and code != 0 and "requires --agent" in out.getvalue(),
          f"called={len(called)} code={code} out={out.getvalue()[-200:]}")


# ------------------------------------------------------------------ F040
def t_f040():
    print("\n== F040: scoped modes clear/restore review_split and never pick B ==")
    ctx = SimpleNamespace(cfg={"revision_mode": "major", "review_split": "phases",
                               "review_scope": ["full"], "guided_review": "on"})
    rid = pp.review_producer_rid(ctx, 1)
    check("F040 a scoped root never resolves the unplanned split session B",
          rid != pp.rid_guided_review_b(1), str(rid))

    d = scratch("f040_")
    src = d / "src"; src.mkdir()
    write(src / "ms.md", "Abstract\n\nText.\n\nResults\n\nMore.\n")
    root = d / "root"
    p = subprocess.run(
        [sys.executable, str(PIPELINE), "setup", "--source", str(src),
         "--root", str(root), "--venue", "generic", "--rounds", "1",
         "--rewrites", "0", "--revises", "1", "--revision-mode", "major",
         "--review-split", "phases", "--format-fix", "off", "--zotero", "off"],
        capture_output=True, text=True, timeout=120)
    out = p.stdout + p.stderr
    cfg_path = root / "pipeline_config.json"
    ok_setup = False
    detail = out[-250:]
    if cfg_path.is_file():
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        ok_setup = (p.returncode == 0 and cfg.get("review_split") == "off"
                    and (cfg.get("scoped_mode_restore") or {}).get("review_split") == "phases"
                    and "review_split=off" in out)
        detail = str({k: cfg.get(k) for k in ("review_split", "scoped_mode_restore")})[:300]
    check("F040 setup forces review_split off in a scoped mode and records the restore",
          ok_setup, detail)
    if cfg_path.is_file():
        q = subprocess.run(
            [sys.executable, str(PIPELINE), "set-revision-mode", "continue",
             "--root", str(root), "--skip-hash"],
            capture_output=True, text=True, timeout=120)
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        check("F040 leaving the scoped mode restores review_split",
              q.returncode == 0 and cfg.get("review_split") == "phases",
              str(cfg.get("review_split")) + " " + (q.stdout + q.stderr)[-160:])


# ------------------------------------------------------------------ F041/F042
def t_f041_f042():
    print("\n== F041/F042: response-draft planned-change and completed-work parsers ==")
    got = pp.response_planned_change_paths(
        "## R1-1\n**Planned changes:**\n- a.md:1 — edit\n- b.md:2 — edit\n")
    check("F041 a bulleted planned-change block parses each path",
          got == {"R1-1": ["a.md", "b.md"]}, str(got))
    got2 = pp.response_planned_change_paths(
        "## R1-1\n**Planned changes:** a.md:1 — edit\n- b.md:2 — edit\n## R1-2\n"
        "**Planned changes:** none\n")
    check("F041 an inline change plus following bullets parses both and stops at the heading",
          got2 == {"R1-1": ["a.md", "b.md"], "R1-2": [None]}, str(got2))
    for phrase in ("We used the public dataset described in Methods.",
                   "We tested three thresholds in the submitted analysis.",
                   "The authors included all replicates in Figure 2."):
        check(f"F042 neutral past-tense description is not a completed claim: {phrase[:24]!r}",
              pp.response_completed_claim(phrase) is None, str(pp.response_completed_claim(phrase)))
    for phrase in ("We have added a new figure and changed the text.",
                   "We also added a sensitivity analysis.",
                   "We further revised the Methods section.",
                   "We conducted a new experiment.",
                   "The figure has been revised."):
        check(f"F042 a real completed-work claim is still detected: {phrase[:24]!r}",
              pp.response_completed_claim(phrase) is not None)
    check("F042 a future plan is not a completed claim",
          pp.response_completed_claim("We will add a new figure.") is None)


# ------------------------------------------------------------------ F044
def t_f044():
    print("\n== F044: unknown review_split config value dies ==")
    bad = SimpleNamespace(cfg={"review_split": "phase"})
    try:
        pp.review_split_of(bad)
        died = False
    except SystemExit:
        died = True
    check("F044 an unknown review_split value is refused, not silently off", died)
    check("F044 a valid review_split value is returned",
          pp.review_split_of(SimpleNamespace(cfg={"review_split": "aspects"})) == "aspects")


# ------------------------------------------------------------------ F045
def t_f045():
    print("\n== F045: write_open_items_sibling does not block on a CSV FIFO ==")
    d = scratch("f045_")
    (d / "runs").mkdir()
    os.mkfifo(d / "runs" / "MANUAL_TODO.csv")
    code = (
        "import sys\n"
        "from types import SimpleNamespace\n"
        f"sys.path[:0] = [{str(WS / 'agent-common')!r}, {str(WS)!r}]\n"
        "import paper_refine_pipeline as p\n"
        f"ctx = SimpleNamespace(root=__import__('pathlib').Path({str(d)!r}))\n"
        "out = p.write_open_items_sibling(ctx, {'manual_todo_csv': "
        "'runs/MANUAL_TODO.csv', 'manual_steps_text': '# Open items\\n\\ntext\\n', "
        "'items': [], 'discarded': []})\n"
        "print('ok', out.get('path'))\n"
    )
    try:
        proc = run_py(code, timeout=8)
        ok = proc.returncode == 0 and "Traceback" not in proc.stderr
        err = (proc.stdout + proc.stderr).strip()[-160:]
    except subprocess.TimeoutExpired:
        ok, err = False, "blocked on CSV FIFO (timeout)"
    check("F045 a FIFO at manual_todo_csv does not block", ok, err)


# ------------------------------------------------------------------ F047
def t_f047():
    print("\n== F047: tracking copies use the atomic no-follow writer ==")
    d = scratch("f047_")
    root = d / "root"; root.mkdir()
    base = root / "base.tex"; write(base, "same\n")
    cand = root / "main.tex"; write(cand, "same\n")
    suffix = pp.tracking_aux_suffix("a1", ".tex")
    persist = root / "tracking" / "r1_wstruct1" / "a1" / ("main" + suffix)
    persist.mkdir(parents=True)
    pair = {"base_path": base, "cand_path": cand, "base_rel": "base.tex",
            "cand_rel": "main.tex", "basis": "identity",
            "base_digest": pp.sha256_file(base), "cand_digest": pp.sha256_file(cand)}
    ctx = SimpleNamespace(root=root)
    rec = pp.track_one_pair(ctx, 1, "wstruct1", "a1", ".tex", pair, "builtin",
                            None, {}, in_package=False)
    check("F047 a directory tracking destination is a recorded failure, not success",
          rec.get("ok") is False and persist.is_dir()
          and not any(persist.iterdir()),
          str(rec)[:220])
    for fn in (pp.compile_tracking_pdfs, pp.track_one_pair):
        src = inspect.getsource(fn)
        check(f"F047 {fn.__name__} no longer uses raw shutil.copy2",
              "shutil.copy2" not in src)


# ------------------------------------------------------------------ F048/F049
def t_f048_f049():
    print("\n== F048/F049: adapter probe rejects a malformed /models data member ==")
    qwen = load_mod("fb1221dbg_qwen", WS / "paper_qwen_agent.py")
    dots = load_mod("fb1221dbg_dots", WS / "paper_dots_agent.py")
    for name, mod in (("F048 qwen", qwen), ("F049 dots", dots)):
        orig = mod._request
        try:
            mod._request = lambda *a, **k: (200, {"data": "not-a-list"}, "")
            ok, ids, err = mod.probe_endpoint({"base_url": "http://127.0.0.1:9/v1",
                                               "api_key": "", "model": "m"}, timeout=0.1)
            check(f"{name} a non-list data member is a failed probe",
                  ok is False and "data list" in err, f"ok={ok} ids={ids} err={err}")
            mod._request = lambda *a, **k: (200, {"data": [{"id": "m"}]}, "")
            ok2, ids2, err2 = mod.probe_endpoint({"base_url": "http://127.0.0.1:9/v1",
                                                  "api_key": "", "model": "m"}, timeout=0.1)
            check(f"{name} a valid listing still probes ok",
                  ok2 is True and ids2 == ["m"] and err2 == "", f"{ok2} {ids2} {err2}")
        finally:
            mod._request = orig


# ------------------------------------------------------------------ F050
def t_f050():
    print("\n== F050: --probe prints the diagnostic before the reachability gate ==")

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = b'{"error": "boom"}'
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}/v1"
        proc = subprocess.run(
            [sys.executable, str(WS / "paper_model_agent.py"), "--probe",
             "--harness", "dsh", "--endpoint", url],
            capture_output=True, text=True, timeout=40)
    finally:
        srv.shutdown()
        srv.server_close()
    out = proc.stdout
    check("F050 --probe prints harness/endpoint/base/model/binary/problem on failure",
          proc.returncode == 1 and all(k in out for k in
                                       ("harness:", "endpoint:", "base:", "model:",
                                        "binary:", "problem:"))
          and "listing failed" in out,
          f"rc={proc.returncode} stdout={out[-220:]!r} stderr={proc.stderr[-120:]!r}")


TESTS = [t_f001, t_f005, t_f006, t_f008_f052, t_f009_f010, t_f011, t_f012,
         t_f013, t_f014, t_f016_f017, t_f019_f020, t_f022, t_f028, t_f029,
         t_f030, t_f031, t_f033_f034, t_r01, t_f038, t_f039, t_f040, t_f041_f042,
         t_f044, t_f045, t_f047, t_f048_f049, t_f050]


def main():
    for fn in TESTS:
        try:
            fn()
        except Exception as exc:                                  # noqa: BLE001
            check(f"{fn.__name__} runs", False, f"{type(exc).__name__}: {exc}")
    for d in TMPDIRS:
        shutil.rmtree(d, ignore_errors=True)
    print(f"\n{len(FAILS)} failure(s)")
    if FAILS:
        for f in FAILS:
            print("  -", f)
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
