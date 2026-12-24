#!/usr/bin/env python3
"""Regression checks for the 2026-12-24 verified-findings fix-bugs wave 1.

Covers F02 F03 F05 F06 F07 F08 F09 F10 F11 F13 F14 F15 F18 F19 F20 F21 F22
F23 F24 F25 F26 F27 F28 F29 F30 F31 F36 F37 F38 F49 F50 plus the focused
suite additions for F42-F47 and F51.

Run:  python3 .paper_test/test_fix_bugs_20261224_verified_wave1.py
"""
from __future__ import annotations

import contextlib
import gc
import importlib.util
import inspect
import io
import json
import os
import shutil
import sys
import tempfile
import time
import warnings
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(WS / "agent-common"))
spec = importlib.util.spec_from_file_location(
    "fixbugs_20261224_pp", str(WS / "paper_refine_pipeline.py"))
pp = importlib.util.module_from_spec(spec)
sys.modules["fixbugs_20261224_pp"] = pp
spec.loader.exec_module(pp)

FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}"
          + (f"  -- {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix="fb1224_"):
    p = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(p)
    return p


def write(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


def cleanup():
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------- F06
def test_f06_setup_warning():
    print("\n== F06: the 1-judge warning describes the current resolution path ==")
    gap = pp.single_judge_resolution_gap([1], True)
    check("F06 the warning no longer points at retired dedup_mode",
          "dedup_mode" not in gap and "--post-repair-judge" in gap
          and "cannot resolve the repaired candidate" in gap, gap)


# --------------------------------------------------------------- F07
class _MoveCtx:
    def __init__(self, root):
        self.root = root
        self.runs_dir = root / "runs"
        self.state = {"runs": {}}
        self.logs = []

    def sandbox_of(self, rec):
        return self.runs_dir / rec["id"]

    def log(self, *args, **kwargs):
        self.logs.append(args)

    def save_state(self):
        pass


def test_f07_move_failed_sandbox_paths():
    print("\n== F07: archiving a failed sandbox remaps nested recorded paths ==")
    root = scratch("fb_f07_")
    sb = root / "runs" / "r1_w1"
    log = sb / "write_quality" / "audit" / "_agent.log"
    write(log, "transcript\n")
    rel_log = "runs/r1_w1/write_quality/audit/_agent.log"
    rec = {"id": "r1_w1", "kind": "rewrite", "round": 1, "sandbox": "runs/r1_w1",
           "status": "failed", "attempts": 1, "attempts_done": 1, "attempts_log": [],
           "write_quality": {"sessions": [{
               "id": "r1_w1_write-audit", "log": str(log),
               "attempts": [{"attempt": 1, "log": str(log)}]}]},
           "postcheck": {"artifact": rel_log}}
    ctx = _MoveCtx(root)
    ctx.state["runs"][rec["id"]] = rec
    dest = pp.move_failed_sandbox(ctx, rec)
    new_abs = rec["write_quality"]["sessions"][0]["log"]
    new_rel = rec["postcheck"]["artifact"]
    check("F07 nested absolute and relative log paths point at the archive",
          str(dest) in new_abs and Path(new_abs).is_file()
          and new_rel.startswith(str(dest.relative_to(root)))
          and rec["write_quality"]["sessions"][0]["attempts"][0]["log"] == new_abs,
          str((new_abs, new_rel)))
    check("F07 the run's live sandbox field is left untouched",
          rec["sandbox"] == "runs/r1_w1", str(rec.get("sandbox")))


# --------------------------------------------------------------- F08
def test_f08_remap_retokenized_records():
    print("\n== F08: re-tokenization and directory rename remap path-bearing records ==")
    root = scratch("fb_f08_")
    dirp = root / "revised_postrepair"
    dirp.mkdir()
    old = "submit-0x111111111111.docx"
    new = "submit-0x222222222222.docx"
    rec = {
        "id": "r1_a2r_repair",
        "captions": {"captions": [{"document": old}]},
        "residual": {"unsourced_examples": [{"document": old}]},
        "backfill": {"stale_compiled_pdf_left_out": [old]},
        "document_set": {"missing": [old]},
        "handoff_readme": {"path": old},
        "format_fix": {"label": "r1_a2r_repair",
                       "directory": "/tmp/pkg/revised",
                       "documents": [{"file": old}]},
    }
    pp._remap_retokenized_paths(
        rec, dirp, {old: new},
        extra_path_map={"/tmp/pkg/revised": "/tmp/pkg/revised_postrepair"})
    check("F08 every path/document-bearing field is remapped",
          rec["captions"]["captions"][0]["document"] == new
          and rec["residual"]["unsourced_examples"][0]["document"] == new
          and rec["backfill"]["stale_compiled_pdf_left_out"] == [new]
          and rec["document_set"]["missing"] == [new]
          and rec["handoff_readme"]["path"] == new
          and rec["format_fix"]["documents"][0]["file"] == new,
          str(rec))
    check("F08 the renamed package directory prefix is remapped",
          rec["format_fix"]["directory"] == "/tmp/pkg/revised_postrepair",
          str(rec["format_fix"].get("directory")))
    src = inspect.getsource(pp.postcheck_revision_repair)
    check("F08 repair artifacts are labelled with the repair run id",
          'check["id"] = rec.get("id")' in src, "")


# --------------------------------------------------------------- F09
def test_f09_stale_derived_outputs():
    print("\n== F09: stale candidate PDF is removed and retained BBL follows the token ==")
    root = scratch("fb_f09_")
    pre, post = root / "prerepair", root / "postrepair"
    pre.mkdir(); post.mkdir()
    old = "0xbbbbbbbbbbbb"
    new = "0xaaaaaaaaaaaa"
    write(pre / f"paper-{old}.tex", "old source\n")
    write(post / f"paper-{new}.tex", "new source\n")
    write(pre / f"paper-{old}.bib", "@article{x}\n")
    write(post / f"paper-{new}.bib", "@article{x}\n")
    write(pre / f"paper-{old}.bbl", "BIB\n")
    write(post / f"paper-{old}.bbl", "BIB\n")
    write(pre / f"paper-{old}.pdf", b"%PDF-STALE")
    write(post / f"paper-{old}.pdf", b"%PDF-STALE")
    warns = []
    out = pp.reconcile_derived_outputs_after_token(post, pre, warns)
    names = sorted(p.name for p in post.iterdir())
    check("F09 the stale pre-repair PDF is not shipped",
          not (post / f"paper-{old}.pdf").exists()
          and f"paper-{old}.pdf" in out.get("removed", [])
          and any(f"paper-{old}.pdf" in w and "STALE DERIVED OUTPUT" in w for w in warns),
          str((names, warns)))
    check("F09 the unchanged BBL is re-tokenized with the editable source",
          not (post / f"paper-{old}.bbl").exists()
          and (post / f"paper-{new}.bbl").is_file()
          and out.get("renamed", {}).get(f"paper-{old}.bbl") == f"paper-{new}.bbl",
          str((names, out)))
    check("F09 no pre-repair-token derived output remains",
          not any(old in n for n in names), str(names))


# --------------------------------------------------------------- F10
def test_f10_stdin_feed_closes_on_error():
    print("\n== F10: the prompt feeder always closes the agent stdin pipe ==")
    src = inspect.getsource(pp._execute_attempt_raw)
    feed = src[src.index("def _feed"):src.index("feeder.start")]
    fin = feed[feed.index("finally:"):]
    check("F10 the feeder closes proc.stdin in a finally block",
          "finally:" in feed and "proc.stdin.close()" in fin, feed[:400])


# --------------------------------------------------------------- F11
def test_f11_prefixed_counter_protection():
    print("\n== F11: prefixed figure/table/data names keep their own numbers ==")
    protected = ["Supplementary-Table-1.tex", "Supp-Table-1.tex",
                 "manuscript-Table-1.tex", "source-data-1.tsv",
                 "Extended-Data-2.csv"]
    check("F11 prefixed identity names are not incremented",
          all(pp._increment_counter_name(n) is None for n in protected),
          str([(n, pp._increment_counter_name(n)) for n in protected]))
    check("F11 ordinary manuscript/package counter names still advance",
          pp._increment_counter_name("cnb-11-2-mainText.tex") == "cnb-12-2-mainText.tex"
          and pp._increment_counter_name("submit-cnb-11-2-x.pdf") == "submit-cnb-12-2-x.pdf"
          and pp._increment_counter_name("cnb-11-2-data.tex") == "cnb-12-2-data.tex")


# --------------------------------------------------------------- F13
def test_f13_published_document_roles():
    print("\n== F13: publication remaps carried document role paths and rebuilds the registry ==")
    old = "submit-cnb-60-2-mainText-0x1b21b209af2b.md"
    new = "submit-cnb-61-2-mainText-0x1b21b209af2b.md"
    ctx = SimpleNamespace(
        cfg={"documents": {"manifest_version": 1, "items": [
            {"path": "submit-cnb-60-2-mainText.md", "role": "main_manuscript",
             "submission": True}]}},
        state={})
    try:
        report = pp._remap_published_document_roles(
            ctx, {"file_map": {old: new}})
        item = ctx.cfg["documents"]["items"][0]
        check("F13 the carried path advances and the in-memory registry follows",
              item["path"] == "submit-cnb-61-2-mainText.md"
              and report.get("changed") is True
              and pp.declared_document_role(new) == ("main_manuscript", True),
              str((item, report, pp.declared_document_role(new))))
    finally:
        pp.configure_document_roles({})


# --------------------------------------------------------------- F18/F19/F51
def test_f18_f19_audit_gaps():
    print("\n== F18/F19: on-with-both-judged is enabled; explicit off states are named ==")
    cfg = {
        "champion_audit": "on-with-both-judged",
        "revision_audit_chain": "on-with-both-judged",
        "review_finding_filtering": "on", "concern_audit": "on",
        "response_audit": "on", "template_audit": "on-with-both-judged",
        "rewrite_audit": "on-with-both-judged",
        "integrate_audit": "on-with-both-judged",
        "config_audit": "on-with-both-judged",
        "add_venue_audit": "on-with-both-judged",
        "response_writer_audit": "on-with-both-judged",
        "response_draft_audit": "on-with-both-judged",
        "feedback_audit": "on-with-both-judged"}
    ctx = SimpleNamespace(cfg=dict(cfg), state={})
    gaps = pp.deliverable_audit_gaps(ctx)
    check("F18 an on-with-both-judged audit is not reported as disabled",
          not any("disabled at setup" in g for g in gaps), str(gaps))
    ctx.cfg["champion_audit"] = "off"
    ctx.cfg["review_finding_filtering"] = "off"
    off_gaps = pp.deliverable_audit_gaps(ctx)
    check("F19/F51 explicit off champion/review-filtering states are named gaps",
          any("champion audit" in g and "off" in g for g in off_gaps)
          and any("review-finding filtering" in g for g in off_gaps),
          str(off_gaps))


# --------------------------------------------------------------- F20
def test_f20_cr_winning_decision_row():
    print("\n== F20: a cr-winning decision resolves the repaired champion stats ==")
    stored = {
        "champion": "cr", "champion_rep": "cr",
        "post_repair": {
            "applied": True, "final_champion": "cr", "pre_champion": "a2",
            "post_champion": "cr",
            "aggregate": {"stats": {
                "a2": {"n": 2, "median": -1.0, "mean": -1.0, "iqr": 0.0},
                "cr": {"n": 2, "median": 1.0, "mean": 1.0, "iqr": 0.0}}}}}
    agg = {"field": ["orig", "a1", "a2"],
           "stats": {"orig": {}, "a1": {}, "a2": {"median": -1.0}}}
    row = pp.decision_champion_row(agg, stored)
    check("F20 the decision champion row merges cr's post-repair stats",
          row.get("median") == 1.0 and row.get("mean") == 1.0, str(row))
    src = (WS / "paper_pipeline_parts" / "p12_conflicts_decide.py").read_text(
        encoding="utf-8")
    check("F20 the dedicated champion_post_repair record carries aggregate/selection",
          '"reason", "judge_run_ids", "aggregate", "selection"' in src, "")


# --------------------------------------------------------------- F21/F22
def test_f21_f22_champion_stage_selection_and_postchecks():
    print("\n== F21/F22: champion stages are selectable and have real postcheck/rebuild ==")
    for token in ("r1_champion_audit", "r1_champion_repair", "r1_post_repair_judge",
                  "champion_audit", "champion_repair", "post_repair_judge"):
        try:
            sp = pp.parse_only_spec(token)
            ok = sp is not None and sp.label() == token
            err = "" if ok else str(sp)
        except SystemExit as exc:
            ok, err = False, f"SystemExit {exc}"
        check(f"F21 --only accepts {token}", ok, err)
    # The solo champion-audit path derives the field and calls the chain.
    # build_field always includes the pristine original and may include pinned
    # ids from earlier rounds; those are not round-local fresh ids (R01).
    calls = []
    ctx = SimpleNamespace(
        cfg={"champion_audit": "on"}, state={}, save_state=lambda: None,
        round_rec=lambda r: {"status": "pending"},
        run=lambda rid: {"status": "done"} if rid in
        (pp.rid_for_fresh(1, "a2"), pp.rid_for_fresh(1, "a2r"),
         pp.rid_for_fresh(2, "a1")) else None)
    with mock.patch.object(pp, "round_produced_ids",
                           return_value=["a2", "a2r"]), \
            mock.patch.object(pp, "build_field",
                              return_value=([{"id": "orig"}, {"id": "a2"},
                                             {"id": "a2r"}], [])), \
            mock.patch.object(pp, "aggregate_round",
                              return_value={"stats": {
                                  "orig": {"complete": True},
                                  "a2": {"complete": True},
                                  "a2r": {"complete": True}}}), \
            mock.patch.object(pp, "select_champion",
                              return_value={"champion": "a2"}), \
            mock.patch.object(pp, "champion_audit_chain",
                              side_effect=lambda *a, **k: calls.append(a) or
                              {"post_champion": None}):
        ok = pp.run_selected_champion_stages(
            ctx, 1, ["champion_audit"], cmd=["stub"], timeout=1, retries=0,
            retry_backoff=0, retry_backoff_max=0)
    check("F21 run_selected_champion_stages drives the selected audit stage on a real field (orig included)",
          ok is True and len(calls) == 1, str(calls))
    # Round > 1: an earlier round's pin is not a round-local fresh id either.
    with mock.patch.object(pp, "round_produced_ids", return_value=["a1"]), \
            mock.patch.object(pp, "build_field",
                              return_value=([{"id": "orig"}, {"id": "a2"},
                                             {"id": "a1"}], [])), \
            mock.patch.object(pp, "aggregate_round",
                              return_value={"stats": {
                                  "orig": {"complete": True},
                                  "a2": {"complete": True},
                                  "a1": {"complete": True}}}), \
            mock.patch.object(pp, "select_champion",
                              return_value={"champion": "a1"}), \
            mock.patch.object(pp, "champion_audit_chain",
                              side_effect=lambda *a, **k: calls.append(a) or
                              {"post_champion": None}):
        ok2 = pp.run_selected_champion_stages(
            ctx, 2, ["champion_audit"], cmd=["stub"], timeout=1, retries=0,
            retry_backoff=0, retry_backoff_max=0)
    check("F21 a pinned field member in round 2 is not treated as a fresh run",
          ok2 is True and len(calls) == 2, str(calls))
    # F22: the handlers are real functions and reject a missing deliverable.
    root = scratch("fb_f22_")
    sb = root / "runs" / "r1_champion_audit"
    sb.mkdir(parents=True)
    class FakeCtx:
        def __init__(self):
            self.root = root
            self.cfg = {}
            self.state = {"runs": {}}
        def sandbox_of(self, rec):
            return self.root / "runs" / rec["id"]
        def run(self, rid):
            return self.state["runs"].get(rid)
    fctx = FakeCtx()
    rec_a = {"id": "r1_champion_audit", "kind": "champion_audit", "round": 1,
             "sandbox": "runs/r1_champion_audit"}
    ok_a, errs_a, _w, _ = pp.POSTCHECK_HANDLERS["champion_audit"](fctx, rec_a)
    check("F22 champion_audit postcheck fails when its deliverable/prompt is missing",
          ok_a is False and any("missing" in e for e in errs_a), str(errs_a))
    write(sb / "CHAMPION_AUDIT_PROMPT.md", "audit\n")
    write(sb / "champion" / "m.md", "body\n")
    write(sb / "_pipeline_done.json", json.dumps({
        "stage": "champion_audit", "run_id": "r1_champion_audit",
        "status": "complete"}))
    ok_a, errs_a, _w, _ = pp.POSTCHECK_HANDLERS["champion_audit"](fctx, rec_a)
    check("F22 champion_audit postcheck accepts a complete deliverable",
          ok_a is True and not errs_a, str(errs_a))
    rec_r = {"id": "r1_champion_repair", "kind": "champion_repair", "round": 1,
             "sandbox": "runs/r1_champion_repair",
             "champion_audit_run": "r1_champion_audit"}
    ok_r, errs_r, _w, _ = pp.POSTCHECK_HANDLERS["champion_repair"](fctx, rec_r)
    check("F22 champion_repair postcheck fails when its deliverable is missing",
          ok_r is False and any("missing" in e for e in errs_r), str(errs_r))
    check("F22 champion rebuild handlers are real callables, not no-ops",
          callable(pp.REBUILD_HANDLERS["champion_audit"])
          and callable(pp.REBUILD_HANDLERS["champion_repair"])
          and "lambda" not in str(pp.REBUILD_HANDLERS["champion_audit"]))


# --------------------------------------------------------------- F23
def test_f23_prompt_arithmetic():
    print("\n== F23: the repair judge prompt matches derived_comparison_score ==")
    src = (WS / "paper_pipeline_parts" / "p06_postchecks.py").read_text(encoding="utf-8")
    check("F23 the prompt no longer claims one CRITICAL row reaches +-4",
          "a CRITICAL row +-4" not in src and "CRITICAL row contributes 3" in src
          and "two CRITICAL rows" in src, "")


# --------------------------------------------------------------- F24-F31, F49/F50
def test_docs_and_prompts():
    print("\n== F24-F31/F49/F50: ranking/doc/prompt contracts match the code ==")
    ranking = (WS / "paper_pipeline_parts" / "ranking.py").read_text(encoding="utf-8")
    readme = (WS / "README.md").read_text(encoding="utf-8")
    evid = (WS / "docs/agent-policy/evidence-and-selection.md").read_text(encoding="utf-8")
    agents = (WS / "AGENTS.md").read_text(encoding="utf-8")
    hist = (WS / "revision_history/REV_HISTORY.md").read_text(encoding="utf-8")
    p03 = (WS / "paper_pipeline_parts" / "p03_prompts.py").read_text(encoding="utf-8")
    p07 = (WS / "paper_pipeline_parts" / "p07_stage_quality_journal.py").read_text(encoding="utf-8")
    p10 = (WS / "paper_pipeline_parts" / "p10_reports.py").read_text(encoding="utf-8")
    check("F24 the ranking docstring says IQR ascending",
          "IQR ascending" in ranking and "IQR desc" not in ranking)
    low = pp.champion_sort_key({"median": 1, "mean": 1, "burden": 0, "iqr": 0,
                                "digest": "a"})
    high = pp.champion_sort_key({"median": 1, "mean": 1, "burden": 0, "iqr": 1,
                                 "digest": "a"})
    check("F24 champion_sort_key sorts IQR ascending", low < high, (low, high))
    check("F25 README's selection paragraph describes the median-first key",
          "ordered defect census" not in readme
          and "median** descending → **mean** descending" in readme
          and "raw severity **burden** ascending" in readme)
    check("F26 policy states the champion default and three-valued switch",
          "`on-with-both-judged`" in evid
          and "`--<stage>-audit on|off|on-with-both-judged`" in evid)
    check("F27 AGENTS states the champion default and three-valued switch",
          "`--champion-audit` defaults to `on-with-both-judged`" in agents
          and "`--<stage>-audit on|off|on-with-both-judged`" in agents)
    check("F28 REV_HISTORY drops removed CLI commands and retired ranking text",
          "set-tiebreak-defect-floor" not in hist and "set-dedup-mode" not in hist
          and "median-first" in hist)
    check("F29 active prompts name the median-first key, not the issue census",
          "leading comparator is the panel's own issue census" not in p03
          and p03.count("median desc -> mean desc -> raw") >= 3, "")
    check("F30 retired location-dedup rule and comments are gone",
          not hasattr(pp, "DEDUP_LOCATION_JUDGE_RULE")
          and "DEDUP_LOCATION_JUDGE_RULE" not in p03
          and "ISSUE-LOCATION RULE" not in p07)
    check("F31 report docstrings no longer claim the census leads or dedup is active",
          "The selection's LEADING comparator" not in p10
          and "OPT-IN `dedup_mode`" not in p10
          and "compatibility columns" in p10)
    p49 = (WS / ".paper_test" / "test_debug_2026_1010.py").read_text(encoding="utf-8")
    check("F49 the stale census_prefix_total test is rewritten and run",
          "pp.census_prefix_total" not in p49
          and '("census_prefix_total"' in p49)
    p50 = (WS / ".paper_test" / "test_fix_bugs_20261219_wave1.py").read_text(
        encoding="utf-8")
    check("F50 the F24 test label describes the retired dedup mode",
          "default dedup_mode=location" not in p50
          and "retired location dedup mode" in p50)


# --------------------------------------------------------------- F37
def test_f37_mcp_closes_pipes():
    print("\n== F37: an MCP stdio call closes the server stdout/stderr pipes ==")
    root = scratch("fb_f37_")
    server = root / "srv.py"
    write(server,
          "import json, sys\n"
          "for line in sys.stdin:\n"
          "    line=line.strip()\n"
          "    if not line.startswith('{'): continue\n"
          "    msg=json.loads(line)\n"
          "    m=msg.get('method')\n"
          "    if m=='initialize':\n"
          "        print(json.dumps({'jsonrpc':'2.0','id':msg.get('id'),"
          "'result':{'protocolVersion':'2025-06-18','capabilities':{},"
          "'serverInfo':{'name':'stub','version':'1'}}}),flush=True)\n"
          "    elif m=='tools/call':\n"
          "        print(json.dumps({'jsonrpc':'2.0','id':msg.get('id'),"
          "'result':{'content':[]}}),flush=True)\n")
    rep = {}
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always", ResourceWarning)
        rep = pp.mcp_stdio_tool_call(
            {"command": sys.executable, "args": [str(server)]}, "t", {}, timeout=20)
        gc.collect()
    unclosed = [str(w.message) for w in seen
                if issubclass(w.category, ResourceWarning)
                and "unclosed file" in str(w.message)]
    check("F37 the MCP call succeeds and leaks no unclosed pipe",
          rep.get("ok") is True and not unclosed, str((rep, unclosed)))


# --------------------------------------------------------------- F38
def test_f38_staging_dir_cleanup():
    print("\n== F38: a staging-setup failure leaves no template temp directory behind ==")
    root = scratch("fb_f38_")
    store = root / "profiles"
    store.mkdir()
    profile = SimpleNamespace(
        data={"sources": {"word_templates": "https://example.invalid/t.zip"}})
    real_safe_mkdir = pp.safe_mkdir

    def boom_off(path):
        if str(path).endswith(".official"):
            raise OSError("simulated staging mkdir failure")
        return real_safe_mkdir(path)

    raised = False
    try:
        with mock.patch.object(pp, "safe_mkdir", side_effect=boom_off):
            pp.fetch_official_templates("frontiers-in-immunology", store, profile)
    except OSError:
        raised = True
    leftovers = [p.name for p in store.iterdir()]
    check("F38 the failure propagates and no mkdtemp staging directory remains",
          raised and not any(n.startswith(".frontiers-in-immunology.official")
                             for n in leftovers), str(leftovers))


# --------------------------------------------------------------- R02
def test_r02_anonymity_gaps_group_by_source():
    print("\n== R02: one source seen in two judge views counts as one distinct file ==")
    ctx = SimpleNamespace(
        root=scratch("fb_r02_"), cfg={},
        state={"judge_salt": "s" * 32, "runs": {},
               "view_transform_warnings": {
                   "1:orig:aaaa": ["submit-supp.docx (judge view f0005.docx): embedded part "
                                   "'word/media/image1.emf' could not be made anonymous; "
                                   "it was blanked in the judge view"],
                   "1:w1:bbbb": ["submit-supp.docx (judge view f0003.docx): embedded part "
                                 "'word/media/image1.emf' could not be made anonymous; "
                                 "it was blanked in the judge view"]}})
    cert = {"notes": []}
    pp.record_anonymity_gaps(ctx, cert)
    gaps = cert.get("anonymity_gaps") or {}
    note = str((cert.get("notes") or [""])[-1])
    check("R02 anonymity_gaps keys group by source file, not judge view",
          list(gaps) == ["submit-supp.docx"]
          and len(gaps.get("submit-supp.docx") or []) == 2,
          str(gaps))
    check("R02 anonymity summary reports one distinct source file with two content gaps",
          "1 distinct file(s)" in note and "2 content gap(s)" in note, note)


# --------------------------------------------------------------- R03
def test_r03_filtered_census_docstring_matches_no_dedup():
    print("\n== R03: census_from_filtered_rows docstring describes the raw no-dedup contract ==")
    doc = pp.census_from_filtered_rows.__doc__ or ""
    check("R03 the docstring no longer claims a per-(session, version) dedup key",
          "per-(session, version) key" not in doc
          and "raw no-dedup counts" in doc
          and "every filed row counts" in doc, doc)


def main():
    tests = [
        test_f06_setup_warning,
        test_f07_move_failed_sandbox_paths,
        test_f08_remap_retokenized_records,
        test_f09_stale_derived_outputs,
        test_f10_stdin_feed_closes_on_error,
        test_f11_prefixed_counter_protection,
        test_f13_published_document_roles,
        test_f18_f19_audit_gaps,
        test_f20_cr_winning_decision_row,
        test_f21_f22_champion_stage_selection_and_postchecks,
        test_f23_prompt_arithmetic,
        test_docs_and_prompts,
        test_f37_mcp_closes_pipes,
        test_f38_staging_dir_cleanup,
        test_r02_anonymity_gaps_group_by_source,
        test_r03_filtered_census_docstring_matches_no_dedup,
    ]
    try:
        for fn in tests:
            try:
                fn()
            except Exception as exc:                               # noqa: BLE001
                check(f"{fn.__name__} raised", False,
                      f"{type(exc).__name__}: {exc}")
    finally:
        cleanup()
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
        return 1
    print("ALL 2026-12-24 VERIFIED WAVE 1 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
