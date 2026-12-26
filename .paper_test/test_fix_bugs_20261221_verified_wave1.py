#!/usr/bin/env python3
"""Regression checks for the 2026-12-21 verified-findings fix-bugs wave 1.

Covers the 39 candidates kept by both verification passes:
F01 F02 F03 F04 F05 F06 F07 F08 F09 F10 F11 F12 F13 F14 F16 F17 F18 F19 F20
F22 F23 F24 F25 F26 F27 F28 F29 F31 F32 F33 F35 F36 F38 F39 F41 F42 F43 F44 F50.

Run:  python3 .paper_test/test_fix_bugs_20261221_verified_wave1.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
SCRIPTS = WS / "paper-skills" / "paper-review" / "scripts"
FAILS = []
TMPDIRS = []


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("fixbugs1221v_pp", WS / "paper_refine_pipeline.py")
stub_agent = _load("fixbugs1221v_stub", WS / ".paper_test" / "stub_agent.py")


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix="fb1221v_"):
    p = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(p)
    return p


def write(p, text):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def run_cli(script, *args, timeout=20, cwd=None):
    return subprocess.run([sys.executable, str(SCRIPTS / script), *map(str, args)],
                          capture_output=True, text=True, timeout=timeout,
                          cwd=str(cwd or WS))


def cleanup():
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


def _plan_row(file, wrong, correct, rid="RP-1"):
    return {"id": rid, "file": file, "location": "line 1", "wrong": wrong,
            "correct": correct, "basis": "source", "edit": "replace",
            "evidence": "source records the value"}


class _WriteFixture:
    def __init__(self, kind="rewrite", output="rewritten"):
        self.root = scratch("fb1221v_wq_")
        self.sb = self.root / "writer"
        (self.sb / output).mkdir(parents=True)
        write(self.sb / "PROMPT.md", "mandate")
        self.kind = kind
        self.output = output
        self.rec = {"id": "author", "kind": kind, "round": 1,
                    "write_retry_policy": {"retries": 0, "retry_backoff": 0,
                                           "retry_backoff_max": 0}}
        self.calls = []
        self.plan = []
        self.repairs = {}
        self.verification_rows = []
        self.verification_blocked = []

    def write_artifact(self, name, text):
        write(self.sb / self.output / name, text)

    def fake(self, sb, rec, cmd, timeout, *a, **k):
        self.calls.append(rec["kind"])
        if rec["kind"] == "write-audit":
            pp.write_json_atomic(sb / "AUDIT.json",
                                 {"rows": self.plan, "blocked": []})
        elif rec["kind"] == "write-repair":
            for rel, (old, new) in self.repairs.items():
                p = sb / "artifact" / rel
                p.write_text(p.read_text(encoding="utf-8").replace(old, new),
                             encoding="utf-8")
            pp.write_json_atomic(sb / "LEDGER.json", {"rows": [
                {"id": r["id"], "verdict": "confirmed",
                 "reason": "checked source line 1", "before": r["wrong"],
                 "after": r["correct"]} for r in self.plan]})
        elif rec["kind"] == "write-verification":
            pp.write_json_atomic(sb / "AUDIT.json",
                                 {"rows": self.verification_rows,
                                  "blocked": self.verification_blocked})
        return {"rc": 0, "dur": 0, "error": None}

    def run_audit(self):
        with mock.patch.object(pp, "_execute_attempt_raw", side_effect=self.fake):
            return pp.audit_write_output(self.sb, self.rec, ["stub"], 10, repair=True)


# ------------------------------------------------------------------ F01/F02
def t_f01():
    print("\n== F01: unresolved verification rows are a terminal blocked outcome ==")
    fx = _WriteFixture()
    fx.write_artifact("letter.md", "n = 10\n")
    fx.plan = [_plan_row("letter.md", "n = 10", "n = 20")]
    fx.repairs = {"letter.md": ("n = 10", "n = 20")}
    fx.verification_rows = [_plan_row("letter.md", "n = 20", "n = 30", "AUD-1")]
    result = fx.run_audit()
    check("F01 residual verification withholds the repaired candidate with an advisory",
          result.get("status") == "done"
          and result.get("withheld_candidate") is True
          and isinstance(result.get("author_work_advisory"), list)
          and any(r.get("id") == "AUD-1"
                  for r in result["author_work_advisory"]
                  if isinstance(r, dict))
          and not result.get("blocked_author_work"),
          f"status={result.get('status')} adv={result.get('author_work_advisory')!r}")
    check("F01 no second repair pass is spawned",
          fx.calls == ["write-audit", "write-repair", "write-verification"], str(fx.calls))
    check("F01 the withheld outcome is persisted in RESULT.json",
          (fx.sb / "write_quality" / "RESULT.json").is_file()
          and json.loads((fx.sb / "write_quality" / "RESULT.json")
                         .read_text(encoding="utf-8")).get("status") == "done"
          and json.loads((fx.sb / "write_quality" / "RESULT.json")
                         .read_text(encoding="utf-8")).get("withheld_candidate") is True)
    check("F01 the unrepaired artifact bytes stay unchanged",
          (fx.sb / "rewritten" / "letter.md").read_text(encoding="utf-8") == "n = 10\n")

    # Through the real writer boundary the advisory reaches the execution result
    # and the pre-repair bytes stay installed.
    sb2 = scratch("fb1221v_f01_exec_") / "writer"
    (sb2 / "rewritten").mkdir(parents=True)
    write(sb2 / "PROMPT.md", "mandate")
    write(sb2 / "rewritten" / "letter.md", "n = 10\n")
    rec = {"id": "r1_wstruct1", "kind": "rewrite", "status": "pending", "round": 1,
           "attempts": 0, "stage_attempts": 0, "started": None, "attempts_log": [],
           "write_retry_policy": {"retries": 0, "retry_backoff": 0,
                                  "retry_backoff_max": 0}}
    fx2 = _WriteFixture()
    fx2.sb = sb2
    fx2.plan = [_plan_row("letter.md", "n = 10", "n = 20")]
    fx2.repairs = {"letter.md": ("n = 10", "n = 20")}
    fx2.verification_rows = [_plan_row("letter.md", "n = 20", "n = 30", "AUD-1")]
    with mock.patch.object(pp, "_execute_attempt_raw", side_effect=fx2.fake):
        res = pp._execute_attempt_in(sb2, rec, ["stub"], 10)
    check("F01 the execution result carries the advisory and succeeds",
          res.get("rc") == 0
          and any(r.get("id") == "AUD-1"
                  for r in (res.get("author_work_advisory") or [])
                  if isinstance(r, dict))
          and (sb2 / "rewritten" / "letter.md").read_text(encoding="utf-8") == "n = 10\n",
          str(res)[:300])


def t_f02():
    print("\n== F02: report-bookkeeping rows do not make verification non-convergent ==")
    fx = _WriteFixture()
    fx.write_artifact("letter.md", "n = 10\n")
    fx.write_artifact("REWRITE_REPORT.md", "old report\n")
    fx.plan = [_plan_row("letter.md", "n = 10", "n = 20", "RP-1"),
               _plan_row("REWRITE_REPORT.md", "old report", "new report", "RP-2")]
    fx.repairs = {"letter.md": ("n = 10", "n = 20"),
                  "REWRITE_REPORT.md": ("old report", "new report")}
    fx.verification_rows = [_plan_row("REWRITE_REPORT.md", "new report",
                                      "newer report", "AUD-1")]
    result = fx.run_audit()
    check("F02 a fresh report-only verification row does not block the writer chain",
          result.get("status") == "done"
          and not result.get("blocked_author_work")
          and result.get("verification_report_rows_ignored") == 1,
          f"status={result.get('status')} ignored={result.get('verification_report_rows_ignored')}")
    check("F02 the independently verified repair is installed",
          (fx.sb / "rewritten" / "letter.md").read_text(encoding="utf-8") == "n = 20\n"
          and (fx.sb / "rewritten" / "REWRITE_REPORT.md")
          .read_text(encoding="utf-8") == "new report\n")
    prompts = []
    # The verification prompt declares the report/bookkeeping scope gap.
    src = (WS / "paper_pipeline_parts" / "p25_write_quality.py").read_text(encoding="utf-8")
    check("F02 the verification prompt scopes out writer-generated reports",
          "VERIFICATION SCOPE" in src and "NOT re-audited here" in src
          and "never file a row against them" in src)


# ------------------------------------------------------------------ F03
def t_f03():
    print("\n== F03: README's suite count matches the tree ==")
    suites = len(list((WS / ".paper_test").glob("test_*.py")))
    readme = (WS / "README.md").read_text(encoding="utf-8", errors="replace")
    m = re.search(r"run them in parallel \u2014 (\d+) suites", readme)
    check("F03 README's suite count matches the tree",
          bool(m) and int(m.group(1)) == suites, f"README={m and m.group(1)} tree={suites}")


# ------------------------------------------------------------------ F04
def t_f04():
    print("\n== F04: maintained parts stay within the 10,000-line cap ==")
    over = []
    for p in sorted((WS / "paper_pipeline_parts").glob("p[0-9][0-9]_*.py")):
        n = len(p.read_text(encoding="utf-8").splitlines())
        if n > 10000:
            over.append(f"{p.name}: {n}")
    check("F04 no pipeline part exceeds 10,000 lines", not over, str(over))
    p07 = len((WS / "paper_pipeline_parts" / "p07_stage_quality_journal.py")
              .read_text(encoding="utf-8").splitlines())
    check("F04 p07 itself is within the cap", p07 <= 10000, str(p07))


# ------------------------------------------------------------------ F05-F08
def t_f05_f08():
    print("\n== F05-F08: escaped pipes and trailing backslashes in tables ==")
    row = "|" + pp.md_table_cell("a\\") + "|"
    check("F05 stub table_cells keeps a trailing-backslash cell as ONE cell",
          stub_agent.table_cells(row) == ["a\\\\"]
          and pp._manual_md_cells(row) == ["a\\"],
          f"stub={stub_agent.table_cells(row)!r} shared={pp._manual_md_cells(row)!r}")
    raw = ("| Metric | Fig. 1 \\| Strategies |\n|---|---|\n"
           "| A | Fig. 1 \\| Strategies |\n")
    rows = pp._markdown_table_data_rows(raw, 1)
    check("F06 markdown table rows keep an escaped pipe inside one cell",
          len(rows) == 1 and pp._table_line_cells("|" + rows[0][1] + "|")
          == ["A", "Fig. 1 | Strategies"],
          str(rows))
    tmp = scratch("fb1221v_f07_")
    write(tmp / "main.md",
          "| Metric | Fig. 1 \\| Strategies |\n|---|---|\n"
          "| A | Fig. 1 \\| Strategies | 9 |\n")
    units = [u for u in pp._content_unit_sentences(tmp) if u.get("cells")]
    check("F07 content-unit table cells use the escaped-pipe parser",
          bool(units) and units[0]["cells"] == ("A", "Fig. 1 | Strategies", "9"),
          str([(u["text"], u.get("cells")) for u in units]))
    code = pp._md_code("a\\|b")
    check("F08 a code span escapes backslash before pipe reversibly",
          pp._manual_md_cells("| " + code + " | next |")
          == ["`a\\|b`", "next"], f"{code!r} -> {pp._manual_md_cells('| ' + code + ' | next |')!r}")


# ------------------------------------------------------------------ F09-F14
def t_f09_f14():
    print("\n== F09-F14: paper-skill Markdown tables escape backslash and pipe ==")
    # F09 extract_acronyms
    tmp = scratch("fb1221v_f09_")
    work = tmp / "work"
    write(work / "corpus" / "main.md.txt",
          "The alpha\\|beta method (ABC) was used. ABC again.\n")
    proc = run_cli("extract_acronyms.py", "--work", work, "--out", tmp)
    lines = (tmp / "artifacts" / "M1_acronyms.md").read_text(encoding="utf-8").splitlines()
    row = next((ln for ln in lines if ln.startswith("| ABC")), "")
    cells = pp._table_line_cells(row) if row else []
    check("F09 M1 expansion/excerpt cells round-trip a backslash-pipe",
          proc.returncode == 0 and len(cells) == 9
          and cells[2] == "alpha\\|beta method", str(cells))

    # F10 extract_citations
    tmp = scratch("fb1221v_f10_")
    work = tmp / "work"
    write(work / "corpus" / "main.md.txt",
          "Text [1].\n\nReferences\n\n1. Title with a\\|b in it.\n")
    proc = run_cli("extract_citations.py", "--work", work, "--out", tmp)
    lines = (tmp / "artifacts" / "M2_citations.md").read_text(encoding="utf-8").splitlines()
    row = next((ln for ln in lines if ln.startswith("| 1 |")), "")
    cells = pp._table_line_cells(row) if row else []
    check("F10 M2 reference entry round-trips a backslash-pipe",
          proc.returncode == 0 and len(cells) == 4
          and cells[3] == "Title with a\\|b in it.", str(cells))

    # F11 extract_numbers
    tmp = scratch("fb1221v_f11_")
    work = tmp / "work"
    write(work / "corpus" / "x\\|y.md.txt", "The n = 5 in this context.\n")
    proc = run_cli("extract_numbers.py", "--work", work, "--out", tmp)
    lines = (tmp / "artifacts" / "M4_numbers.md").read_text(encoding="utf-8").splitlines()
    row = next((ln for ln in lines if ln.startswith("| n ")), "")
    cells = pp._table_line_cells(row) if row else []
    check("F11 M4 labeled metric location round-trips a backslash-pipe",
          proc.returncode == 0 and len(cells) == 3
          and cells[2] == "x\\|y.md.txt:1 (main text)", str(cells))

    # F12 extract_occurrences
    tmp = scratch("fb1221v_f12_")
    work = tmp / "work"
    write(work / "corpus" / "main.md.txt", "The x\\|y value.\n")
    proc = run_cli("extract_occurrences.py", "--work", work, "--out", tmp,
                   "--term", "x\\|y")
    md = next(tmp.glob("occurrences_*.md"))
    row = next((ln for ln in md.read_text(encoding="utf-8").splitlines()
                if ln.startswith("| main")), "")
    cells = pp._table_line_cells(row) if row else []
    check("F12 occurrence match/excerpt round-trips a backslash-pipe",
          proc.returncode == 0 and len(cells) == 5
          and cells[2] == "x\\|y" and cells[4] == "The x\\|y value.", str(cells))

    # F13 enumerate_conventions
    tmp = scratch("fb1221v_f13_")
    work = tmp / "work"
    write(work / "corpus" / "main.md.txt", "We analyze x\\|y data.\n")
    proc = run_cli("enumerate_conventions.py", "--work", work, "--out", tmp)
    lines = (tmp / "STYLE_VARIANTS.md").read_text(encoding="utf-8").splitlines()
    row = next((ln for ln in lines if "analyze" in ln and ln.startswith("|")), "")
    cells = pp._table_line_cells(row) if row else []
    check("F13 convention excerpt round-trips a backslash-pipe",
          proc.returncode == 0 and len(cells) == 7
          and cells[5] == "We analyze x\\|y data.", str(cells))

    # F14 convert_corpus inventory (pipe filename and backslash-pipe filename)
    tmp = scratch("fb1221v_f14_")
    src = tmp / "src"
    write(src / "a|b.txt", "hello\n")
    write(src / "c\\|d.txt", "hello\n")
    work = tmp / "work"
    proc = run_cli("convert_corpus.py", "--submission", src, "--work", work)
    lines = (work / "inventory.md").read_text(encoding="utf-8").splitlines()
    rows = [pp._table_line_cells(ln) for ln in lines if ln.startswith("| a") or ln.startswith("| c")]
    paths = [r[0] for r in rows if r]
    check("F14 inventory path/notes cells escape pipes reversibly",
          proc.returncode == 0 and all(len(r) == 8 for r in rows)
          and "a|b.txt" in paths and "c\\|d.txt" in paths,
          f"paths={paths!r} widths={[len(r) for r in rows]}")


# ------------------------------------------------------------------ F16-F20
def t_f16_f20():
    print("\n== F16-F20: malformed audit dispositions members do not crash readers ==")
    check("F16 discovery_dropped_ids tolerates scalar dispositions",
          pp.discovery_dropped_ids({"dispositions": 5}, ["X-001"]) == [])

    sb = scratch("fb1221v_f17_")
    (sb / "guided_review").mkdir(parents=True)
    write(sb / "guided_review" / "findings.json", json.dumps({"findings": []}))

    class _C17:
        cfg = {"review_split": "off"}

        def run(self, rid):
            return {"id": rid, "status": "done"}

        def sandbox_of(self, rec):
            return sb

    with mock.patch.object(pp, "cold_start_findings_rows", lambda c, r: []), \
            mock.patch.object(pp, "frozen_review_is_synthesized", lambda c: False), \
            mock.patch.object(pp, "audit_record_of",
                              lambda c, r: {"dispositions": 5, "adds": 5}), \
            mock.patch.object(pp, "findings_from_sandbox", lambda s, a: []), \
            mock.patch.object(pp, "cold_start_findings_for_merge",
                              lambda ids, rows: ([], {})):
        ok17 = pp.round_consumed_findings(_C17(), 1) == []
    check("F17 round_consumed_findings tolerates scalar dispositions/adds", ok17)

    probs = pp.audit_coverage_problems(
        {"coverage": [{"check": "M1", "disposition": "clean -- basis: x.md"}],
         "dispositions": 5}, frozen_findings=[{"id": "F-1", "check": "M1"}])
    check("F18 audit_coverage_problems tolerates scalar dispositions",
          isinstance(probs, list) and all(isinstance(x, str) for x in probs))

    root = scratch("fb1221v_f19_")
    rid = "r1_a2_revise"
    run_sb = root / "runs" / rid
    (run_sb / "revised").mkdir(parents=True)
    write(run_sb / "revised" / "revision_report.json", "{}")
    (run_sb / "audit").mkdir(parents=True)
    write(run_sb / "audit" / "audit.json", json.dumps({"dispositions": 5}))
    ctx = type("Ctx19", (), {})()
    ctx.root, ctx.runs_dir, ctx.cfg, ctx.state = root, root / "runs", {}, {"runs": {}}
    with mock.patch.object(pp, "champion_producing_run",
                           lambda c, final: {"id": rid, "kind": "revise",
                                             "round": 1, "sandbox": f"runs/{rid}"}), \
            mock.patch.object(pp, "review_finding_index", lambda c, r: {}):
        info = pp.collect_open_review_items(ctx, {"champion": "a2", "round": 1})
    check("F19 collect_open_review_items tolerates scalar dispositions",
          isinstance(info, dict) and info.get("run") == rid, str(info)[:200])

    base = scratch("fb1221v_f20_")
    write(base / "main.md", "line1\nline2\n")
    check("F20 audit_drop_locator_problems tolerates scalar dispositions",
          pp.audit_drop_locator_problems({"dispositions": 5}, base) == [])


# ------------------------------------------------------------------ F22-F25
def t_f22_f25():
    print("\n== F22-F25: malformed review/ledger members do not crash ==")
    sb = scratch("fb1221v_f22_")
    write(sb / "guided_review" / "findings.json", json.dumps({"findings": 5}))
    out = pp.concerns_finding_list_problems(sb, {"concerns": 5})
    check("F22 concerns_finding_list_problems tolerates scalar concerns/findings",
          isinstance(out, tuple) and len(out) == 3, str(out)[:160])

    for fault in ("findings", "coverage", "extra_findings"):
        root = scratch("fb1221v_f23_")
        a, b = root / "a", root / "b"
        (a / "guided_review" / "round2").mkdir(parents=True)
        (b / "guided_review" / "round2").mkdir(parents=True)
        doc_a = {"findings": []}
        doc_b = {"findings": []}
        if fault == "findings":
            doc_a = {"findings": 5}
        elif fault == "coverage":
            doc_b = {"findings": [], "coverage": 5}
        write(a / "guided_review" / "findings.json", json.dumps(doc_a))
        write(b / "guided_review" / "findings.json", json.dumps(doc_b))
        if fault == "extra_findings":
            write(a / "guided_review" / "round2" / "findings_extra.json",
                  json.dumps({"findings": 5}))

        class _C23:
            cfg = {"review_split": "phases"}

            def sandbox_of(self, rec):
                return a if rec.get("id", "").endswith("_review") else b

            def run(self, rid):
                return {"id": rid, "sandbox": str(a if rid.endswith("_review") else b)}

        try:
            pp.merge_review_parts(_C23(), {"round": 1, "id": "b", "sandbox": str(b)})
            err = None
        except Exception as exc:                                # noqa: BLE001
            err = exc
        check(f"F23 merge_review_parts names the malformed {fault} member",
              isinstance(err, ValueError) and "non-list" in str(err), repr(err))

    fb = scratch("fb1221v_f24_")
    write(fb / "concerns" / "JF_concerns.json", json.dumps({"concerns": [
        {"id": "R1-1", "quote": "Fix units.", "disposition": "to-fix",
         "source": "x", "author": "r"}]}))
    sb2 = scratch("fb1221v_f24_sb_")
    write(sb2 / "guided_review" / "concerns_reconciled.json", json.dumps(
        [{"id": "R1-1", "status": "finding", "finding": "F-1"}]))

    class _C24:
        def run(self, rid):
            return {"id": rid, "sandbox": str(fb)}

        def sandbox_of(self, rec):
            return fb

    errs = pp.journal_review_coverage_problems(
        _C24(), {"round": 1}, sb2, {"findings": 5})
    check("F24 journal_review_coverage_problems tolerates scalar findings",
          isinstance(errs, list), str(errs)[:160])

    # F25 write_round_defect_triage tolerates scalar stored verdicts
    root = scratch("fb1221v_f25_")
    ctx = type("Ctx25", (), {})()
    ctx.root, ctx.reports_dir, ctx.state = root, root / "reports", {}
    ctx.runs = lambda kind=None, round_no=None: []
    ctx.round_rec = lambda r: {"field": ["a", "b"]}
    ctx.save_state = lambda: None
    ctx.reports_dir.mkdir(parents=True, exist_ok=True)
    agg = {"issue_rows": [{"issue_id": "r1-D0001", "defect_id": "r1-D0001",
                           "check": "M4", "tier": "correctness",
                           "severity": "minor", "evidence": "alpha claim",
                           "version": "a"}],
           "field": ["a", "b"], "versions": {}}
    stub = ("import json;"
            "d=json.load(open('defects.json'));"
            "v=[{'defect_id':x['defect_id'],'label':'TP',"
            "'reason':'`alpha` present at main.md:4'} for x in d['defects']];"
            "json.dump({'verdicts':v},open('triage.json','w'))")
    cmd = [sys.executable, "-c", stub]
    first = pp.write_round_defect_triage(ctx, 1, agg=agg, agent_cmd=cmd, timeout=30)
    meta = ctx.reports_dir / "round1_defect_triage.json"
    stored = json.loads(meta.read_text(encoding="utf-8"))
    stored["verdicts"] = 5
    meta.write_text(json.dumps(stored), encoding="utf-8")
    try:
        second = pp.write_round_defect_triage(ctx, 1, agg=agg, agent_cmd=cmd, timeout=30)
        err25 = None
    except Exception as exc:                                    # noqa: BLE001
        second, err25 = None, exc
    check("F25 write_round_defect_triage treats scalar stored verdicts as no rows",
          first.get("ok") is True and err25 is None
          and isinstance(second, dict) and second.get("reused") is True
          and second.get("ok") is False, f"err={err25!r} second={second!r}"[:240])


# ------------------------------------------------------------------ F26-F29
def t_f26_f29():
    print("\n== F26-F29: malformed attempt history / repair ledger do not crash ==")
    check("F26 sandbox_attempts tolerates scalar attempts_log",
          pp.sandbox_attempts({"attempts_log": 5}) == [])

    root = scratch("fb1221v_f27_")
    runs = root / "runs"
    active = runs / "r1"
    active.mkdir(parents=True)
    write(active / "out.txt", "x")

    class _C27:
        runs_dir = runs

        def sandbox_of(self, rec):
            return active

    best = pp.best_failed_trial(_C27(), {"id": "r1", "kind": "response",
                                         "attempts_log": 5})
    check("F27 best_failed_trial tolerates scalar attempts_log",
          isinstance(best, dict) or best is None)

    d = scratch("fb1221v_f28_")
    (d / "pre").mkdir()
    (d / "after").mkdir()
    write(d / "pre" / "a.txt", "x")
    write(d / "after" / "a.txt", "y")
    led = d / "LEDGER.json"
    write(led, json.dumps({"rows": [
        {"id": ["bad"], "verdict": "confirmed",
         "reason": "checked x line 1", "before": "x", "after": "y"}]}))
    rows = [{"id": "R1", "file": "a.txt", "location": "line 1", "wrong": "x",
             "correct": "y", "basis": "b", "edit": "e", "evidence": "ev"}]
    try:
        pp._write_repair_check(d / "pre", d / "after", rows, led)
        err28 = None
    except Exception as exc:                                    # noqa: BLE001
        err28 = exc
    check("F28 an unhashable repair-ledger id is the named ledger error",
          isinstance(err28, ValueError)
          and "unknown, duplicate or malformed repair ledger row" in str(err28),
          repr(err28))

    root = scratch("fb1221v_f29_")
    runs = root / "runs"
    runs.mkdir()

    class _C29:
        cfg = {}
        _tolerate_fail_override = True

        def __init__(self):
            self.root = root
            self.runs_dir = runs

        def sandbox_of(self, rec):
            return runs / rec["id"]

        def save_state(self):
            pass

    rec = {"id": "r1", "kind": "response", "status": "failed",
           "tolerated_fail": {"x": 1}, "postcheck": "oops",
           "attempts_log": 5}
    with mock.patch.object(pp, "best_failed_trial", lambda c, r: None):
        used = pp.use_best_failed_trial(_C29(), rec)
    check("F29 stale tolerated marker with scalar postcheck/attempts_log is safe",
          used is False and rec.get("postcheck") == {}, repr(rec.get("postcheck")))
    chosen = runs / "archive"
    chosen.mkdir()
    write(chosen / "out.txt", "x")
    rec2 = {"id": "r2", "kind": "response", "status": "failed",
            "postcheck": "oops", "attempts_log": 5}
    with mock.patch.object(pp, "best_failed_trial", lambda c, r: {
            "sandbox": chosen, "record": {}, "outputs": 1,
            "fail_messages": 0, "ordinal": 1}):
        promoted = pp.use_best_failed_trial(_C29(), rec2)
    check("F29 promotion with scalar postcheck/attempts_log records tolerated state",
          promoted is True and rec2.get("status") == "done"
          and (rec2.get("postcheck") or {}).get("tolerated") is True,
          f"promoted={promoted} post={rec2.get('postcheck')!r}")


# ------------------------------------------------------------------ F31-F33, F35-F39
def t_f31_f39():
    print("\n== F31-F39: scalar state members in prompt/report/scheduler readers ==")
    block = pp.prior_failure_block(
        {"attempts_log": [{"ok": False, "source": "", "errors": []}],
         "postcheck": "oops", "last_error": "boom", "kind": "rewrite",
         "id": "r", "round": 1})
    check("F31 prior_failure_block tolerates a scalar postcheck", isinstance(block, str)
          and "boom" in block)

    # F32 apply_results (failed and succeeded branches)
    rec = {"id": "r1_x", "kind": "rewrite", "status": "pending", "attempts": 0,
           "stage_attempts": 0, "started": None, "attempts_log": [],
           "tolerated_fail": {"x": 1}, "postcheck": "oops"}

    class _C32:
        def __init__(self, record):
            self.rec = record
            self.saved = 0

        def run(self, rid):
            return self.rec

        def save_state(self):
            self.saved += 1

    with mock.patch.object(pp, "capture_agent_session_id", lambda c, r: None), \
            mock.patch.object(pp, "record_attempt", lambda *a, **k: None), \
            mock.patch.object(pp, "print_failure", lambda *a, **k: None):
        pp.apply_results(_C32(rec), {"r1_x": {"rc": 1, "error": "boom", "dur": 0}})
    check("F32 apply_results failure branch tolerates scalar postcheck",
          rec.get("status") == "failed" and rec.get("postcheck") is None)
    rec2 = {"id": "r2_x", "kind": "rewrite", "status": "pending", "attempts": 0,
            "stage_attempts": 0, "started": None, "attempts_log": [],
            "tolerated_fail": {"x": 1}, "postcheck": "oops"}

    def _done_postcheck(c, r):
        r["status"] = "done"
        r["postcheck"] = {"errors": [], "warnings": []}

    with mock.patch.object(pp, "postcheck", _done_postcheck):
        pp.apply_results(_C32(rec2), {"r2_x": {"rc": 0, "error": None, "dur": 0}})
    check("F32 apply_results success branch tolerates scalar postcheck",
          rec2.get("status") == "done" and rec2.get("tolerated_fail") is None)

    # F33 run_phase with scalar postcheck
    root = scratch("fb1221v_f33_")
    rec3 = {"id": "r3_x", "kind": "rewrite", "status": "failed", "attempts": 0,
            "stage_attempts": 0, "started": None, "attempts_log": [],
            "postcheck": "oops", "last_error": "boom", "round": 1}

    class _C33:
        cfg = {}
        state = {}

        def __init__(self):
            self.root = root

        def run(self, rid):
            return rec3 if rid == "r3_x" else None

        def sandbox_of(self, rec):
            return root

        def save_state(self):
            pass

        def log(self, *a, **k):
            pass

    with mock.patch.object(pp, "likely_complete_artifacts", lambda c, r: False):
        ok, paused = pp.run_phase(
            _C33(), ["r3_x"], cmd=["true"], timeout=1, jobs=1, retries=2,
            manual=True, nowait=False, poll=1, label="test",
            retry_backoff=0, retry_backoff_max=0)
    check("F33 run_phase tolerates a scalar postcheck state", ok is False
          and paused is False and rec3.get("status") == "failed")

    # F35 revision_repair_record scalar revision_audit
    ctx35 = type("Ctx35", (), {})()
    ctx35.state = {"runs": {"r1_a2_revise": {"id": "r1_a2_revise"}}}
    ctx35.run = lambda rid: ({"id": rid, "status": "done",
                              "revision_audit": "oops"}
                             if rid == "r1_a2_audit" else None)
    out35 = pp.revision_repair_record(ctx35, {"pin": {"produced_by_run": "r1_a2_revise"}})
    check("F35 revision_repair_record tolerates scalar revision_audit",
          out35 == {}, repr(out35))

    check("F36 _candidate_author_work_warnings tolerates scalar write_quality",
          pp._candidate_author_work_warnings({"write_quality": "oops"}) == [])

    tmp38 = scratch("fb1221v_f38_")
    try:
        pp._retokenize_after_format_fix({"format_fix": "oops"}, tmp38, [], [])
        pp._retokenize_after_format_fix({"reference_strip": 5}, tmp38, [], [])
        ok38 = True
    except Exception as exc:                                    # noqa: BLE001
        ok38 = False
    check("F38 _retokenize_after_format_fix tolerates scalar format_fix/reference_strip",
          ok38)
    class _C39:
        def runs(self):
            return [{"id": "r1_x", "backfill": "oops"}]

    out39 = pp.decide_advisories(_C39())
    check("F39 decide_advisories tolerates scalar backfill",
          out39.get("recovery") == [] and out39.get("visual_not_verified") == [])


# ------------------------------------------------------------------ F41-F44
def t_f41_f44():
    print("\n== F41-F44: skill inputs do not block and concern/response docs point to dirs ==")
    tmp = scratch("fb1221v_f41_")
    work = tmp / "work"
    write(work / "corpus" / "main.md.txt", "Text [1].\n\nReferences\n\n1. Ref.\n")

    vf = tmp / "variants.fifo"
    os.mkfifo(vf)
    try:
        proc = run_cli("extract_occurrences.py", "--work", work,
                       "--out", tmp / "out1", "--variants-file", vf, timeout=8)
        f41 = (proc.returncode, proc.stdout + proc.stderr)
    except subprocess.TimeoutExpired:
        f41 = (None, "timeout")
    check("F41 --variants-file FIFO is refused without blocking",
          f41[0] == 2 and "cannot read variants file" in f41[1]
          and "not a regular file" in f41[1], repr(f41[1][-160:]))

    fifo = work / "extra_acronyms.txt"
    os.mkfifo(fifo)
    try:
        proc = run_cli("extract_acronyms.py", "--work", work,
                       "--out", tmp / "out2", timeout=8)
        f42 = (proc.returncode, proc.stdout + proc.stderr)
    except subprocess.TimeoutExpired:
        f42 = (None, "timeout")
    finally:
        fifo.unlink()
    check("F42 extra_acronyms.txt FIFO is reported and skipped without blocking",
          f42[0] == 0 and "file-unreadable" in f42[1]
          and "not a regular file" in f42[1], repr(f42[1][-180:]))

    inv = work / "inventory.json"
    os.mkfifo(inv)
    try:
        proc = run_cli("extract_citations.py", "--work", work,
                       "--out", tmp / "out3", timeout=8)
        f43 = (proc.returncode, proc.stdout + proc.stderr)
    except subprocess.TimeoutExpired:
        f43 = (None, "timeout")
    finally:
        inv.unlink()
    check("F43 inventory.json FIFO is treated as absent inventory without blocking",
          f43[0] == 0 and "Traceback" not in f43[1], repr(f43[1][-160:]))

    big = scratch("fb1221v_f41_big_") / "big.txt"
    with open(big, "wb") as fh:
        fh.truncate(64 * 1024 * 1024 + 1)
    for label, script in (("occurrences", "extract_occurrences.py"),
                          ("acronyms", "extract_acronyms.py"),
                          ("citations", "extract_citations.py")):
        mod = _load(f"fixbugs1221v_{label}", SCRIPTS / script)
        try:
            mod._read_regular_text(big)
            budget_ok = False
        except OSError as exc:
            budget_ok = "read budget" in str(exc)
        check(f"F41-F43 {label} bounded reader refuses an over-budget file", budget_ok)

    html = (WS / "docs" / "agent-stages.html").read_text(encoding="utf-8")
    concern_line = next((ln for ln in html.splitlines()
                         if "<strong>Concern audit</strong>" in ln), "")
    response_line = next((ln for ln in html.splitlines()
                          if "<strong>Response audit</strong>" in ln), "")
    check("F44 concern/response audit UNRESOLVED.md deliverables name their dirs",
          "`concern_audit/UNRESOLVED.md`" in concern_line
          and "`response_audit/UNRESOLVED.md`" in response_line
          and "`, `UNRESOLVED.md`" not in concern_line
          and "`, `UNRESOLVED.md`" not in response_line)


# ------------------------------------------------------------------ F50
def t_f50():
    print("\n== F50: scalar response_audit summary does not abort the response chain ==")
    root = scratch("fb1221v_f50_")
    resp = root / "resp"
    resp.mkdir()
    aud_sb = root / "aud"
    (aud_sb / "response_audit").mkdir(parents=True)
    rep_sb = root / "rep"
    (rep_sb / "response").mkdir(parents=True)
    audit_id, repair_id = pp.rid_response_audit(1), pp.rid_response_repair(1)
    recs = {
        audit_id: {"id": audit_id, "kind": "response_audit", "status": "done",
                   "response_audit": 5,
                   "response_chain_inputs": {"admitted_ledger": {}},
                   "response_chain_output": {}},
        repair_id: {"id": repair_id, "kind": "response_repair", "status": "done",
                    "response_chain_inputs": {"admitted_ledger": {}, "audit": {}},
                    "response_chain_output": {}},
    }

    class _C50:
        def __init__(self):
            self.root = root
            self.runs_dir = root / "runs"
            self.state = {}

        def run(self, rid):
            return recs.get(rid)

        def sandbox_of(self, rec):
            return aud_sb if rec.get("id") == audit_id else rep_sb

        def save_state(self):
            pass

    empty = root / "empty"
    empty.mkdir()
    with mock.patch.object(pp, "_journal_concern_source", lambda c, r: empty), \
            mock.patch.object(pp, "input_mismatches", lambda c, r: []), \
            mock.patch.object(pp, "hash_manifest", lambda p, **k: {}), \
            mock.patch.object(pp, "run_phase", lambda *a, **k: (True, False)), \
            mock.patch.object(pp, "rebuild_sandbox", lambda c, r: None):
        try:
            out, ok, paused = pp.run_response_deliverable_chain(_C50(), 1, resp, {})
            f50 = (out == rep_sb and ok is True and paused is False)
        except Exception as exc:                                # noqa: BLE001
            f50 = exc
    check("F50 run_response_deliverable_chain tolerates a scalar response_audit",
          f50 is True, repr(f50))


def main() -> int:
    try:
        t_f01()
        t_f02()
        t_f03()
        t_f04()
        t_f05_f08()
        t_f09_f14()
        t_f16_f20()
        t_f22_f25()
        t_f26_f29()
        t_f31_f39()
        t_f41_f44()
        t_f50()
    finally:
        cleanup()
    if FAILS:
        print(f"\n{len(FAILS)} CHECK(S) FAILED")
        for f in FAILS:
            print("  -", f)
        return 1
    print("\nALL 2026-12-21 VERIFIED-FINDINGS REGRESSION CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
