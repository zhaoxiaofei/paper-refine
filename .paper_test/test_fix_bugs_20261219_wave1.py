#!/usr/bin/env python3
"""Regression checks for the 2026-12-19 fix-bugs wave 1 candidates.

Covers the 25 verified findings: F02 F03 F04 F05 F06 F07 F09 F10 F11 F15 F16
F18 F19 F20 F22 F24 F28 F31 F32 F33 F34 F35 F36 F37 F40.

Run:  conda run -n paper-refine-test python \
          .paper_test/test_fix_bugs_20261219_wave1.py
"""
from __future__ import annotations

import csv
import html
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(WS / "agent-common"))
sys.path.insert(0, str(WS))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("fixbugs_20261219_pp", WS / "paper_refine_pipeline.py")
fmt = _load("fixbugs_20261219_fmt", WS / "paper_docx_format.py")
ps = _load("fixbugs_20261219_ps", WS / "pairwise_scores.py")
cc = _load("fixbugs_20261219_cc", WS / "paper-skills/paper-review/scripts/convert_corpus.py")
rt = _load("fixbugs_20261219_rt", WS / "paper-skills/paper-revise/scripts/revision_token.py")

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


def table(rows):
    return ("| TODO item ID | importance | author action | description |\n"
            "|---|---|---|---|\n" + rows)


# ------------------------------------------------------------------ F02
def test_f02_compaction_is_copy_and_verifies():
    print("\n== F02: compaction keeps files verifiable by the pipeline guards ==")
    root = scratch("fb1219_f02_") / "root"
    for name in ("r1_w1", "r1_w2"):
        d = root / "runs" / name / "base"
        d.mkdir(parents=True)
        (d / "a.md").write_text("identical payload\n", encoding="utf-8")
    rep = pp.compact_runs(root, mode="hardlink")
    a = root / "runs" / "r1_w1" / "base" / "a.md"
    b = root / "runs" / "r1_w2" / "base" / "a.md"
    check("F02 compaction relinked the duplicate tree",
          rep.get("relinked") == 1 and rep.get("errors") == [], rep)
    check("F02 compacted files have independent inodes",
          a.stat().st_ino != b.stat().st_ino and a.stat().st_nlink == 1,
          (a.stat().st_ino, b.stat().st_ino, a.stat().st_nlink))
    try:
        digest = pp.sha256_file(a)
        manifest = pp.hash_manifest(root / "runs" / "r1_w1" / "base")
        ok = bool(digest) and bool(manifest)
        err = ""
    except Exception as e:  # noqa: BLE001
        ok, err = False, f"{type(e).__name__}: {e}"
    check("F02 sha256_file/hash_manifest accept the compacted tree", ok, err)


# ------------------------------------------------------------------ F03
def _f03_ctx(root):
    class C:
        def __init__(self):
            self.root = root
            self.runs_dir = root / "runs"
            self.cfg = {}
            self.state = {"runs": {
                "r1_a": {"id": "r1_a", "kind": "rewrite", "round": 1,
                         "status": "pending", "sandbox": "runs/r1_a",
                         "attempts": 0, "stage_attempts": 0, "started": None,
                         "attempts_log": []},
                "r1_b": {"id": "r1_b", "kind": "rewrite", "round": 1,
                         "status": "pending", "sandbox": "runs/r1_b",
                         "attempts": 0, "stage_attempts": 0, "started": None,
                         "attempts_log": []}}}
            self.saved = 0
            self.logs = []

        def run(self, rid):
            return self.state["runs"].get(rid)

        def sandbox_of(self, rec):
            return self.runs_dir / rec["id"]

        def save_state(self):
            self.saved += 1

        def log(self, *a):
            self.logs.append(a)
    ctx = C()
    for rid in ("r1_a", "r1_b"):
        (root / "runs" / rid).mkdir(parents=True)
    return ctx


def test_f03_fatal_materialize_does_not_wait_for_siblings():
    print("\n== F03: fatal materialize cancels and does not wait for sibling agents ==")
    root = scratch("fb1219_f03_") / "root"
    ctx = _f03_ctx(root)
    applied = []

    def slow_exec(sb, rec, cmd, timeout):
        time.sleep(1.2)
        return {"rc": 0, "dur": 1.2, "error": None, "log": None}

    plan = [
        {"id": "r1_a", "kind": "rewrite", "stage": "rewrite", "deps": [],
         "deps_settled": [], "materialize": lambda c: None},
        {"id": "r1_b", "kind": "rewrite", "stage": "rewrite", "deps": [],
         "deps_settled": [],
         "materialize": lambda c: (_ for _ in ()).throw(RuntimeError("corrupt upstream"))},
    ]
    real = (pp.round_run_plan, pp.run_kind_support_problems, pp._execute_attempt_in,
            pp.completion_signal_exists, pp.leftovers_present, pp.apply_results)
    try:
        pp.round_run_plan = lambda c, r: plan
        pp.run_kind_support_problems = lambda c: []
        pp._execute_attempt_in = slow_exec
        pp.completion_signal_exists = lambda c, rec: False
        pp.leftovers_present = lambda c, rec: False
        pp.apply_results = lambda c, results: applied.extend(results)
        t0 = time.time()
        err = ""
        code = None
        try:
            pp.run_round_runs(ctx, 1, cmd=["true"], timeout=10, jobs=2, retries=0,
                              manual=False, nowait=False, poll=1, label="test")
        except SystemExit as exc:
            code = exc.code
        elapsed = time.time() - t0
    finally:
        (pp.round_run_plan, pp.run_kind_support_problems, pp._execute_attempt_in,
         pp.completion_signal_exists, pp.leftovers_present, pp.apply_results) = real
    check("F03 fatal materialization exits with the pipeline refusal code",
          code == 1, f"code={code} elapsed={elapsed:.2f}")
    check("F03 exit does not wait for the 1.2s sibling session",
          elapsed < 0.9, f"elapsed={elapsed:.2f}")

    # A sibling that already completed is persisted before the fatal exit.
    root2 = scratch("fb1219_f03b_") / "root"
    ctx2 = _f03_ctx(root2)
    applied2 = []

    def quick_exec(sb, rec, cmd, timeout):
        time.sleep(0.05)
        return {"rc": 0, "dur": 0.05, "error": None, "log": None}

    def slow_raise(c):
        time.sleep(0.35)
        raise RuntimeError("late materialize failure")

    plan2 = [
        {"id": "r1_a", "kind": "rewrite", "stage": "rewrite", "deps": [],
         "deps_settled": [], "materialize": lambda c: None},
        {"id": "r1_b", "kind": "rewrite", "stage": "rewrite", "deps": [],
         "deps_settled": [], "materialize": slow_raise},
    ]
    real = (pp.round_run_plan, pp.run_kind_support_problems, pp._execute_attempt_in,
            pp.completion_signal_exists, pp.leftovers_present, pp.apply_results)
    try:
        pp.round_run_plan = lambda c, r: plan2
        pp.run_kind_support_problems = lambda c: []
        pp._execute_attempt_in = quick_exec
        pp.completion_signal_exists = lambda c, rec: False
        pp.leftovers_present = lambda c, rec: False

        def apply2(c, results):
            applied2.extend(results)
            for rid in results:
                c.state["runs"][rid]["status"] = "done"
        pp.apply_results = apply2
        try:
            pp.run_round_runs(ctx2, 1, cmd=["true"], timeout=10, jobs=2, retries=0,
                              manual=False, nowait=False, poll=1, label="test")
        except SystemExit:
            pass
    finally:
        (pp.round_run_plan, pp.run_kind_support_problems, pp._execute_attempt_in,
         pp.completion_signal_exists, pp.leftovers_present, pp.apply_results) = real
    check("F03 a completed sibling is recorded before the fatal exit",
          "r1_a" in applied2 and ctx2.state["runs"]["r1_a"]["status"] == "done"
          and ctx2.saved >= 1, f"applied={applied2} status={ctx2.state['runs']['r1_a']['status']}")

    # Manual mode must receive the same clean pipeline refusal, not leak the
    # internal _FatalMaterializeError to the command boundary (R02).
    root3 = scratch("fb1219_f03c_") / "root"
    ctx3 = _f03_ctx(root3)
    plan3 = [
        {"id": "r1_a", "kind": "rewrite", "stage": "rewrite", "deps": [],
         "deps_settled": [],
         "materialize": lambda c: (_ for _ in ()).throw(RuntimeError("corrupt upstream"))},
    ]
    real = (pp.round_run_plan, pp.run_kind_support_problems)
    prev_refusal = pp.LAST_REFUSAL
    try:
        pp.round_run_plan = lambda c, r: plan3
        pp.run_kind_support_problems = lambda c: []
        pp.LAST_REFUSAL = None
        err = io.StringIO()
        code = None
        exc_type = None
        try:
            with redirect_stdout(io.StringIO()), redirect_stderr(err):
                pp.run_round_runs(ctx3, 1, cmd=["true"], timeout=10, jobs=1, retries=0,
                                  manual=True, nowait=True, poll=1, label="test")
        except BaseException as exc:  # noqa: BLE001
            exc_type = type(exc).__name__
            code = getattr(exc, "code", None)
        refusal = pp.LAST_REFUSAL or {}
    finally:
        pp.round_run_plan, pp.run_kind_support_problems = real
        pp.LAST_REFUSAL = prev_refusal
    check("F03 manual mode refuses a fatal materialize through die(), not an internal exception",
          exc_type == "SystemExit" and code == 1
          and "cannot materialize r1_a" in str(refusal.get("message") or "")
          and "ERROR:" in err.getvalue(),
          f"exc={exc_type} code={code} refusal={refusal!r}")


# ------------------------------------------------------------------ F04
def test_f04_second_archive_does_not_overwrite_full_archive():
    print("\n== F04: empty sandbox rebuild cannot replace the full failed archive ==")
    root = scratch("fb1219_f04_")
    sb = root / "runs" / "r2_w1"
    (sb / "base").mkdir(parents=True)
    (sb / "base" / "a.md").write_text("x", encoding="utf-8")

    class Ctx:
        def __init__(self):
            self.root = root
            self.runs_dir = root / "runs"
            self.state = {}
            self.cfg = {}
            self.logs = []

        def sandbox_of(self, rec):
            return self.runs_dir / rec["id"]

        def log(self, *a):
            self.logs.append(a)

        def save_state(self):
            pass
    ctx = Ctx()
    rec = {"id": "r2_w1", "kind": "rewrite", "round": 2, "status": "failed",
           "attempts_done": 1, "attempts_log": [], "sandbox": "runs/r2_w1"}
    ctx.state["runs"] = {"r2_w1": rec}
    pp.record_attempt(ctx, rec, False, ["err"], [], source="postcheck")
    first = pp.move_failed_sandbox(ctx, rec)
    ptrs = dict(rec["attempts_log"][0])
    sb.mkdir(parents=True)  # failed rebuild left an empty directory
    second = pp.move_failed_sandbox(ctx, rec)
    try2 = root / "runs" / "r2_w1_try2_failed"
    check("F04 second move keeps the full try1 archive",
          second == first and (first / "base" / "a.md").is_file(),
          f"first={first.name} second={second.name}")
    check("F04 no empty try2 archive is created", not try2.exists(), str(try2))
    check("F04 attempts_log archive pointers are not overwritten",
          rec["attempts_log"][0].get("archive") == ptrs.get("archive")
          and rec["attempts_log"][0].get("sandbox_moved_to")
          == ptrs.get("sandbox_moved_to"),
          str(rec["attempts_log"][0]))


# ------------------------------------------------------------------ F05
def test_f05_both_reviews_off_has_no_cold_start_label():
    print("\n== F05: both reviews off does not claim a cold-start review ==")
    sb = scratch("fb1219_f05_")
    ctx = SimpleNamespace(cfg={"guided_review": "off", "cold_start_review": "off",
                               "journal_mode": "off"})
    saved = (pp.cold_start_findings_rows, pp.journal_is_scoped)
    pp.cold_start_findings_rows = lambda c, r: []
    pp.journal_is_scoped = lambda c: False
    try:
        pp.synthesize_frozen_review(ctx, 1, sb)
    finally:
        pp.cold_start_findings_rows, pp.journal_is_scoped = saved
    md = (sb / "guided_review" / "findings.md").read_text(encoding="utf-8")
    extra_md = (sb / "guided_review" / "round2" / "findings_extra.md").read_text(encoding="utf-8")
    extra_json = json.loads((sb / "guided_review" / "round2" /
                             "findings_extra.json").read_text(encoding="utf-8"))
    check("F05 no cold-start-only title or discovery label",
          "cold-start review only" not in md.lower()
          and "Discovery list (cold-start review)" not in extra_md,
          md[:160])
    check("F05 discovery source is not cold_start_review",
          extra_json.get("source") != "cold_start_review", str(extra_json.get("source")))


# ------------------------------------------------------------------ F06
def test_f06_retokenization_remaps_record_and_artifact_paths():
    print("\n== F06: retokenization remaps recorded paths to the new filenames ==")
    root = scratch("fb1219_f06_")
    sb = root / "runs" / "r1_w1"
    pkg = sb / "rewritten"
    pkg.mkdir(parents=True)
    doc = pkg / "submit-ms.md"
    doc.write_text("Original body text.\n", encoding="utf-8")
    old_token = pp.revision_token_for_dir(pkg)["token"]
    old_name = f"submit-ms-{old_token}.md"
    doc.rename(pkg / old_name)
    (pkg / old_name).write_text("Edited after format normalization.\n", encoding="utf-8")
    old_abs = str(pkg / old_name)
    rec = {"id": "r1_w1", "kind": "rewrite",
           "format_fix": {"changes": 1, "documents": [{"file": old_name}],
                          "scan_before": {"files": [old_abs],
                                          "documents": {old_name: {"rows": []}}},
                          "scan_after": {"files": [old_abs]}},
           "zotero_fields": {"checked": 1,
                             "documents": [{"file": old_name, "baseline": "submit-ms.docx"}],
                             "plain_text": [old_name]}}
    art = sb / "FORMAT_FIX_r1_w1.json"
    art.write_text(json.dumps(rec["format_fix"]), encoding="utf-8")
    warns, errs = [], []
    pp._retokenize_after_format_fix(rec, pkg, warns, errs)
    info = pp.revision_token_for_dir(pkg)
    new_token = info["token"]
    new_name = f"submit-ms-{new_token}.md"
    rec_blob = json.dumps({"z": rec["zotero_fields"], "f": rec["format_fix"]})
    art_blob = art.read_text(encoding="utf-8")
    check("F06 re-tokenization renamed the document",
          errs == [] and (pkg / new_name).is_file() and new_token != old_token,
          f"errs={errs} token={new_token}")
    check("F06 record no longer names the old token",
          old_token not in rec_blob and new_token in rec_blob, rec_blob[:200])
    check("F06 FORMAT_FIX artifact no longer names the old token",
          old_token not in art_blob and new_token in art_blob, art_blob[:200])


# ------------------------------------------------------------------ F07
def test_f07_setup_original_format_uses_venue_policy():
    print("\n== F07: setup original_format matches the format fixer's enriched policy ==")
    src_src = (WS / "paper_pipeline_parts" / "p09_setup.py").read_text(encoding="utf-8")
    blk = src_src[src_src.index('ctx.state["original_format"] = scan_format_in_sources('):][:500]
    check("F07 setup scans original_format with pre_judge_format_policy",
          "pre_judge_format_policy(ctx)" in blk
          and 'ctx.cfg.get("format_policy")' not in blk, blk[:240])
    tmp = scratch("fb1219_f07_")
    src = tmp / "src"
    src.mkdir()
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = ("<w:p><w:r><w:t>Title</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>References</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>1. Smith J. A preprint on bioRxiv. bioRxiv 2020.</w:t></w:r></w:p>")
    with zipfile.ZipFile(src / "submit-main.docx", "w") as z:
        z.writestr("word/document.xml",
                   f'<w:document xmlns:w="{w}"><w:body>{body}</w:body></w:document>')
    root = tmp / "root"
    env = {k: v for k, v in os.environ.items() if not k.startswith("PAPER_")}
    env["PAPER_INFER_AGENT_CMD"] = '["/bin/false"]'
    env["PAPER_TEMPLATE_AUTOFETCH"] = "0"
    proc = subprocess.run(
        [sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
         "--source", str(src), "--root", str(root), "--rounds", "1",
         "--rewrites", "0", "--revises", "1", "--judges", "2",
         "--venue", "nature-biotechnology", "--journal", "Nature Biotechnology",
         "--placeholder-lookup", "off", "--zotero", "off"],
        capture_output=True, text=True, timeout=300, env=env)
    if proc.returncode != 0:
        check("F07 setup ran on the fixture", False, (proc.stdout + proc.stderr)[-500:])
        return
    state = json.loads((root / "state.json").read_text(encoding="utf-8"))
    ff = json.loads((root / "reports" / "FORMAT_FIX_original.json").read_text(encoding="utf-8"))
    st_rules = (state.get("original_format") or {}).get("by_rule") or {}
    scan_rules = (ff.get("scan_before") or {}).get("by_rule") or {}
    check("F07 setup original_format by_rule matches FORMAT_FIX_original.scan_before",
          st_rules == scan_rules and st_rules.get("FMT-R5", 0) >= 1,
          f"state={st_rules} scan={scan_rules}")


# ------------------------------------------------------------------ F09/F10
def test_f09_f10_row_merges_never_drop_distinct_items():
    print("\n== F09/F10: distinct rows sharing a finding id or T-id both survive ==")
    existing = "# Author\n\n" + table(
        "| T-001 | minor | MANUALLY DO/DO_NOT correct without any LLMs-recommended corrections | About F-001 first action |\n")
    incoming = [{"TODO item ID": "T-002", "importance": "major",
                 "author_action": pp.MANUAL_ACTIONS[2],
                 "description": "Distinct F-001 second action"}]
    merged = pp._merge_manual_todo_rows(existing, incoming)
    check("F10 distinct rows sharing finding F-001 are both kept",
          "T-002" in merged and "second action" in merged, merged)
    same = pp._merge_manual_todo_rows(merged, [{
        "TODO item ID": "T-002", "importance": "major",
        "author_action": pp.MANUAL_ACTIONS[2],
        "description": "Distinct F-001 second action"}])
    check("F10 truly identical rows are deduplicated",
          same.count("Distinct F-001 second action") == 1, same)

    # F09: same T-id, different descriptions -> renumber, keep both.
    coll = pp._merge_manual_todo_rows(existing, [{
        "TODO item ID": "T-001", "importance": "minor",
        "author_action": pp.MANUAL_ACTIONS[2],
        "description": "Word count stale"}])
    ids = [ln.split("|")[1].strip() for ln in coll.splitlines() if ln.startswith("| T-")]
    check("F09 a colliding T-id is renumbered and both rows survive",
          "About F-001 first action" in coll and "Word count stale" in coll
          and len(ids) == len(set(ids)) == 2, f"ids={ids}")
    kept = pp._drop_manual_todo_rows(coll, {"T-001"}, rows=[{
        "id": "T-001", "description": "Word count stale"}])
    check("F09 _drop_manual_todo_rows does not drop a different item on the same T-id",
          "About F-001 first action" in kept and "Word count stale" in kept, kept)

    # F09 integration reconciliation restores colliding donor rows under distinct ids.
    pkg = scratch("fb1219_f09_") / "integrated"
    pkg.mkdir()
    base_rows = [{"id": "T-001", "importance": "minor",
                  "action": pp.MANUAL_ACTIONS[2], "description": "Base item"}]
    (pkg / pp.AUTHOR_TO_COMPLETE_README).write_text(
        "# Author\n\n" + table(
            "| T-001 | minor | MANUALLY DO/DO_NOT correct without any LLMs-recommended corrections | Base item |\n"),
        encoding="utf-8")
    donors = {}
    for vid, desc in (("w1", "Table 1 layout confirmation"),
                      ("w2", "Printed word count correction")):
        d = pkg.parent / vid
        d.mkdir()
        (d / pp.AUTHOR_TO_COMPLETE_README).write_text(
            "# Author\n\n" + table(
                "| T-001 | minor | MANUALLY DO/DO_NOT correct without any LLMs-recommended corrections | Base item |\n"
                f"| T-052 | minor | MANUALLY DO/DO_NOT correct without any LLMs-recommended corrections | {desc} |\n"),
            encoding="utf-8")
        donors[vid] = d
    rep = pp.reconcile_donor_manual_collisions(
        pkg, donors, base_rows, mode="readme")
    final_text = (pkg / pp.AUTHOR_TO_COMPLETE_README).read_text(encoding="utf-8")
    final_rows = pp.manual_todo_rows_from_text(final_text)[0]
    descs = {r["description"] for r in final_rows}
    ids = [r["id"] for r in final_rows]
    check("F09 integration keeps both colliding donor rows under distinct ids",
          rep.get("collisions") and "Table 1 layout confirmation" in descs
          and "Printed word count correction" in descs and len(ids) == len(set(ids)),
          f"collisions={rep.get('collisions')} ids={ids}")


# ------------------------------------------------------------------ F11
def test_f11_blank_line_table_continuation_in_sibling_helpers():
    print("\n== F11: blank-line table continuation works in all manual-table helpers ==")
    md = ("# MANUAL_STEPS\n\n" + table(
        "| T-001 | minor | MANUALLY DO/DO_NOT correct without any LLMs-recommended corrections | first |\n"
        "\n"
        "| T-002 | minor | MANUALLY DO/DO_NOT correct without any LLMs-recommended corrections | second |\n"))
    descs = pp._manual_todo_all_descriptions(md)
    dropped = pp._drop_manual_todo_rows(md, {"T-002"})
    merged = pp._merge_manual_todo_rows(md, [{
        "TODO item ID": "T-003", "importance": "minor",
        "author_action": pp.MANUAL_ACTIONS[2], "description": "third"}])
    check("F11 _manual_todo_all_descriptions includes the row after the blank",
          "first" in descs and "second" in descs, descs)
    check("F11 _drop_manual_todo_rows drops the row after the blank",
          "T-002" not in dropped and "T-001" in dropped, dropped)
    check("F11 _merge_manual_todo_rows appends after the row after the blank",
          "T-003" in merged and merged.index("T-002") < merged.index("T-003"), merged)


# ------------------------------------------------------------------ F15
def test_f15_tiebreak_counts_readme_checklist():
    print("\n== F15: candidate_tiebreak_inputs finds the readme handoff checklist ==")
    root = scratch("fb1219_f15_") / "root"
    sb = root / "runs" / "r1_a1"
    (sb / "base").mkdir(parents=True)
    (sb / "base" / pp.AUTHOR_TO_COMPLETE_README).write_text(
        "# Author\n\n" + table(
            "| T-001 | minor | MANUALLY DO/DO_NOT correct without any LLMs-recommended corrections | one |\n"
            "| T-002 | minor | MANUALLY DO/DO_NOT correct without any LLMs-recommended corrections | two |\n"),
        encoding="utf-8")
    ctx = SimpleNamespace(
        cfg={"author_to_complete": "readme"},
        state={"runs": {"r1_a1": {"id": "r1_a1", "kind": "a1", "round": 1,
                                  "status": "done", "sandbox": "runs/r1_a1",
                                  "summary": {"critical_remaining": 0,
                                              "writing_remaining": 0}}}},
        round_get=lambda r: {},
        run=lambda rid: ctx.state["runs"].get(rid),
        sandbox_of=lambda rec: root / "runs" / rec["id"],
    )
    crit, writing, manual = pp.candidate_tiebreak_inputs(ctx, 1, "a1")
    check("F15 a1's readme checklist is counted instead of Infinity",
          manual == 2, f"crit={crit} writing={writing} manual={manual}")


# ------------------------------------------------------------------ F16
def test_f16_duplicate_coverage_gap_warnings_deduped():
    print("\n== F16: identical coverage-gap warnings are emitted once ==")
    root = scratch("fb1219_f16_")
    src = root / "src"
    src.mkdir()
    gap = "a.tsv: larger than 8 MB; not scanned for e-mail addresses"
    import types
    mod = types.SimpleNamespace(
        _email_addresses_in_sources=lambda sources, evidence=False: ({}, [gap]),
        _email_verification_rows=lambda pkg: ([], []),
    )
    real = pp._email_addresses_in_sources
    pp._email_addresses_in_sources = lambda sources, evidence=False: ({}, [gap])
    pp._email_verification_rows = lambda pkg: ([], [])
    try:
        errs, warns = pp.email_address_change_problems([(src, "", ())], [(src, "", ())],
                                                       root, "test")
    finally:
        pp._email_addresses_in_sources = real
    check("F16 the same e-mail coverage gap is not emitted twice",
          len(warns) == 1 and warns[0].count(gap) == 1, warns)
    fact_gap = "x.tsv: larger than 8 MB; not scanned for identifiers"
    real_f = pp._fact_tokens_in_sources
    real_fr = pp._fact_verification_rows
    pp._fact_tokens_in_sources = lambda sources, evidence=False: ({}, [fact_gap])
    pp._fact_verification_rows = lambda pkg: ([], [])
    try:
        errs2, warns2 = pp.fact_token_change_problems([(src, "", ())], [(src, "", ())],
                                                      root, "test")
    finally:
        pp._fact_tokens_in_sources = real_f
        pp._fact_verification_rows = real_fr
    check("F16 the same identifier coverage gap is not emitted twice",
          len(warns2) == 1 and warns2[0].count(fact_gap) == 1, warns2)


# ------------------------------------------------------------------ F18
def test_f18_single_judge_gap_respects_revise_plan():
    print("\n== F18: single-judge warning is omitted when no revise arm exists ==")
    check("F18 revises=[0,0] produces no repaired-candidate warning",
          pp.single_judge_resolution_gap([1, 1], True, revise_counts=[0, 0]) == "",
          pp.single_judge_resolution_gap([1, 1], True, revise_counts=[0, 0]))
    msg = pp.single_judge_resolution_gap([1, 1], True, revise_counts=[1, 0])
    check("F18 only the round that plans a revise arm warns",
          "round(s) 1" in msg and "round(s) 1, 2" not in msg, msg)
    setup_src = (WS / "paper_pipeline_parts" / "p09_setup.py").read_text(encoding="utf-8")
    check("F18 setup passes the revise plan into the gap check",
          "single_judge_resolution_gap(judges_list, _chain_on, revise_counts=revises)"
          in setup_src)


# ------------------------------------------------------------------ F19
def test_f19_recover_stage_incident_records_audit_fields():
    print("\n== F19: degraded recovery records carry audit fields and human_review ==")
    from agent_common import recovery as shared
    captured = {}
    real = pp.record_recovery

    def fake_record(code, operation, message, **fields):
        captured.update(fields)
        return fields
    pp.record_recovery = fake_record
    try:
        pp.recover_stage_incident(
            "ARTIFACT_INCOMPLETE", "judge-conflict TODO list", "boom",
            action="fallback action", effect="output missing")
    finally:
        pp.record_recovery = real
    rec = shared.RecoveryRecord(
        run_id="r", event_id="e", timestamp="2026-12-19T00:00:00Z", sequence=1,
        code="ARTIFACT_INCOMPLETE", tier=shared.TIER_ERROR,
        operation="judge-conflict TODO list", failure="boom",
        recovery_action=captured.get("recovery_action", ""),
        outcome=captured.get("outcome", "degraded"),
        attempt=captured.get("attempt", 1), max_attempts=captured.get("max_attempts", 1),
        omissions=captured.get("omissions", []),
        affected_outputs=captured.get("affected_outputs", []),
        validation=captured.get("validation", ""),
        remaining_uncertainty=captured.get("remaining_uncertainty", ""),
        human_review=captured.get("human_review", False),
        output_effects=captured.get("output_effects", ""))
    gaps = shared.audit_gaps(rec)
    check("F19 a degraded incident record has no audit gaps",
          gaps == [] and captured.get("human_review") is True, gaps)


# ------------------------------------------------------------------ F20
def test_f20_revision_token_strips_leading_space_readme():
    print("\n== F20: standalone submission check agrees on a leading-space README ==")
    for rel in ("submit-x/ README.md", "submit-x/\tREADME.txt"):
        check(f"F20 {rel!r} is not submitted in either implementation",
              rt._is_submitted_rel(rel) is False
              and pp.submission_rel_selected(rel) is False,
              (rt._is_submitted_rel(rel), pp.submission_rel_selected(rel)))


# ------------------------------------------------------------------ F22
def test_f22_long_round_labels_do_not_crash():
    print("\n== F22: over-long numeric round labels are opaque text ==")
    label = "9" * 5000
    try:
        k1 = ps._round_sort_key(label)
        k2 = ps.sheet_tab("stem", label, set())
        ok, err = k1[0] == 1 and len(k2) <= 31, ""
    except Exception as e:  # noqa: BLE001
        ok, err = False, f"{type(e).__name__}: {e}"
    check("F22 _round_sort_key and sheet_tab handle a 5000-digit label", ok, err)


# ------------------------------------------------------------------ F24
def test_f24_docs_describe_default_location_dedup():
    print("\n== F24: docs state the default dedup_mode=location ==")
    p07 = (WS / "paper_pipeline_parts" / "p07_stage_quality_journal.py").read_text(encoding="utf-8")
    p10 = (WS / "paper_pipeline_parts" / "p10_reports.py").read_text(encoding="utf-8")
    p12 = (WS / "paper_pipeline_parts" / "p12_conflicts_decide.py").read_text(encoding="utf-8")
    ranking = (WS / "paper_pipeline_parts" / "ranking.py").read_text(encoding="utf-8")
    check("F24 p07 header no longer says default OFF",
          "OPT-IN structured-location dedup (default OFF)" not in p07
          and "default `location`" in p07)
    check("F24 p12 decision report names the default location dedup",
          "no cross-session matching" not in p12
          and "DEFAULT `dedup_mode`" in p12 and "location" in p12)
    check("F24 ranking.py names location as default",
          "never matched across sheets by default" not in ranking
          and 'DEFAULT' in ranking and 'dedup_mode' in ranking)
    check("F24 p10 issue census comment no longer claims no cross-session matching",
          "no cross-session matching" not in p10)
    check("F24 DEFAULT_DEDUP_MODE is still location", pp.DEFAULT_DEDUP_MODE == "location")


# ------------------------------------------------------------------ F28
def test_f28_denial_regex_handles_bare_probe():
    print("\n== F28: 'we did not probe M37' is not a valid re-probe ==")
    check("F28 bare probe negation is refused",
          pp.prior_proposal_dispositioned("M37", "we did not probe M37", "") is False)
    check("F28 a real re-probe still counts",
          pp.prior_proposal_dispositioned("M37", "M37: re-probe found 0 instances", "") is True)


# ------------------------------------------------------------------ F31
def test_f31_collect_open_review_prefers_classified_table():
    print("\n== F31: collect_open_review_items trusts the parsed table over a stale header ==")
    root = scratch("fb1219_f31_")
    sb = root / "runs" / "r1_a2_revise"
    (sb / "revised").mkdir(parents=True)
    (sb / "revised" / "revision_report.json").write_text("{}", encoding="utf-8")
    (sb / "revised" / "MANUAL_STEPS.md").write_text(
        "# MANUAL_STEPS — what the author must do (0 hand-off items, grouped)\n\n"
        + table(
            "| T-001 | minor | MANUALLY DO/DO_NOT correct without any LLMs-recommended corrections | one |\n"
            "| T-002 | minor | MANUALLY DO/DO_NOT correct without any LLMs-recommended corrections | two |\n"),
        encoding="utf-8")
    ctx = SimpleNamespace(root=root, runs_dir=root / "runs", cfg={})
    real_champ, real_rfi = pp.champion_producing_run, pp.review_finding_index
    pp.champion_producing_run = lambda c, final: {
        "id": "r1_a2_revise", "kind": "revise", "round": 1,
        "sandbox": "runs/r1_a2_revise"}
    pp.review_finding_index = lambda c, r: {}
    try:
        info = pp.collect_open_review_items(ctx, {"champion": "a2", "round": 1})
    finally:
        pp.champion_producing_run, pp.review_finding_index = real_champ, real_rfi
    check("F31 a stale (0 hand-off items) header does not hide two table rows",
          info.get("manual_steps_items") == 2
          and info.get("manual_steps_header_mismatch"),
          f"items={info.get('manual_steps_items')} info={info.get('manual_steps_header_mismatch')}")


# ------------------------------------------------------------------ F32
def test_f32_cell_paragraphs_are_not_glued():
    print("\n== F32: multiple paragraphs in one table cell keep a separator ==")
    tbl = ("<w:tbl><w:tr><w:tc>"
           "<w:p><w:r><w:t>Outer</w:t></w:r></w:p>"
           "<w:p><w:r><w:t>Line2</w:t></w:r></w:p>"
           "</w:tc></w:tr></w:tbl>")
    cells = fmt.table_first_row_cells(tbl)
    check("F32 two paragraphs in one cell are joined with a space",
          cells == ["Outer Line2"], str(cells))


# ------------------------------------------------------------------ F33
def test_f33_adopted_m37_documented():
    print("\n== F33: review skill and prompts mention adopted M37+ sweep IDs ==")
    sweeps = (WS / "paper-skills/paper-review/references/sweeps.md").read_text(encoding="utf-8")
    skill = (WS / "paper-skills/paper-review/SKILL.md").read_text(encoding="utf-8")
    prompt = (WS / "paper-skills/prompts/identify_issues.prompt.md").read_text(encoding="utf-8")
    p03 = (WS / "paper_pipeline_parts/p03_prompts.py").read_text(encoding="utf-8")
    check("F33 sweeps FINDING FORMAT and coverage mention M37+",
          "check: <M1–M36|J1–J5>" in sweeps and "M37+" in sweeps
          and "adopted sweep IDs" in sweeps)
    check("F33 SKILL.md finding format and coverage mention M37+",
          "M37+" in skill and "adopted sweep IDs" in skill)
    check("F33 identify prompt and revision prompt mention adopted M37+",
          "M37+" in prompt and "M37+" in p03)


# ------------------------------------------------------------------ F34
def test_f34_prompt_manual_items_matches_readme_policy():
    print("\n== F34: rewrite/integrate prompt manual_items definition follows policy ==")
    sb = Path("/tmp/fb1219_f34_sb")
    rw_readme = pp.rewrite_prompt(sb, "r1_w1", 1, author_to_complete="readme")
    ig_readme = pp.integrate_prompt(sb, "r1_i1", 1, "a1", ["a2"],
                                    author_to_complete="readme")
    rw_doc = pp.rewrite_prompt(sb, "r1_w1", 1, author_to_complete="document")
    ig_doc = pp.integrate_prompt(sb, "r1_i1", 1, "a1", ["a2"],
                                 author_to_complete="document")
    check("F34 rewrite readme prompt defines manual_items from the README table",
          "entries in rewritten/MANUAL_STEPS.md" not in rw_readme
          and "rewritten/README-AUTHOR-TO-COMPLETE.md" in rw_readme)
    check("F34 integrate readme prompt defines manual_items from the README table",
          "entries you left in integrated/MANUAL_STEPS.md" not in ig_readme
          and "integrated/README-AUTHOR-TO-COMPLETE.md" in ig_readme)
    check("F34 document mode still names MANUAL_STEPS.md",
          "entries in rewritten/MANUAL_STEPS.md" in rw_doc
          and "entries you left in integrated/MANUAL_STEPS.md" in ig_doc)


# ------------------------------------------------------------------ F35
def test_f35_nested_alternate_content_visible_branch_only():
    print("\n== F35: nested mc:AlternateContent yields only the visible branch ==")
    xml = (
        '<w:p><w:r><w:t>Before </w:t></w:r>'
        '<mc:AlternateContent><mc:Choice Requires="wps"><w:txbxContent>'
        '<w:p><w:r><w:t>OUTERCHOICE</w:t></w:r></w:p>'
        '<mc:AlternateContent><mc:Choice Requires="wps"><w:txbxContent>'
        '<w:p><w:r><w:t>INNERCHOICE</w:t></w:r></w:p>'
        '</w:txbxContent></mc:Choice><mc:Fallback><w:txbxContent>'
        '<w:p><w:r><w:t>INNERFALLBACK</w:t></w:r></w:p>'
        '</w:txbxContent></mc:Fallback></mc:AlternateContent>'
        '</w:txbxContent></mc:Choice><mc:Fallback><w:txbxContent>'
        '<w:p><w:r><w:t>OUTERFALLBACK</w:t></w:r></w:p>'
        '</w:txbxContent></mc:Fallback></mc:AlternateContent></w:p>')
    lines, _notes = cc.docx_part_to_lines(xml)
    joined = "\n".join(lines)
    check("F35 visible outer/inner choice text is present",
          "OUTERCHOICE" in joined and "INNERCHOICE" in joined, lines)
    check("F35 unrendered fallback text is absent",
          "OUTERFALLBACK" not in joined and "INNERFALLBACK" not in joined, lines)


# ------------------------------------------------------------------ F36
def _f36_field(cid, key, marker, visible):
    payload = {
        "citationID": cid,
        "properties": {"formattedCitation": marker, "plainCitation": visible,
                       "noteIndex": 0},
        "citationItems": [{
            "id": key + "/1",
            "uris": [f"http://zotero.org/users/local/AAA/items/{key}"],
            "itemData": {"type": "article-journal", "title": "Alpha work",
                         "author": [{"family": "Alvarez", "given": "A"}],
                         "issued": {"date-parts": [[2020]]}}}],
        "schema": "https://github.com/citation-style-language/schema/raw/master/csl-citation.json",
    }
    instr = html.escape("ADDIN ZOTERO_ITEM CSL_CITATION "
                        + json.dumps(payload, ensure_ascii=False), quote=False)
    return ('<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            f'<w:r><w:instrText xml:space="preserve" w:custom="a>b">{instr}</w:instrText></w:r>'
            '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
            f'<w:r><w:t>{visible}</w:t></w:r>'
            '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>')


def test_f36_instrtext_attribute_with_gt_is_not_truncated():
    print("\n== F36: w:instrText attribute containing > is preserved intact ==")
    key = "AAAA1111"
    # A marker pointing at rank 1 but rendered as 2 triggers the rewrite.
    xml = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           '<w:body>' + _f36_field("c1", key, r"\super 2\nosupersub{}", "2")
           + '</w:body></w:document>')
    res = fmt.zotero_refresh_document(xml, None, None)
    new_xml = res.get("xml") or ""
    ok = ('w:custom="a>b"' in new_xml
          and new_xml.count("<w:instrText") == new_xml.count("</w:instrText>"))
    check("F36 the rebuilt open tag keeps the full quoted attribute", ok, new_xml[:300])


# ------------------------------------------------------------------ F37
def test_f37_final_manual_csv_rebuilds_steps_table():
    print("\n== F37: corpus.manual_steps.md table matches the final README/CSV ==")
    root = scratch("fb1219_f37_")
    readme = root / "corpus.author_to_complete.md"
    readme.write_text("# Author\n\n" + table(
        "| T-001 | minor | MANUALLY DO/DO_NOT correct without any LLMs-recommended corrections | first |\n"
        "| T-002 | minor | MANUALLY DO/DO_NOT correct without any LLMs-recommended corrections | second |\n"),
        encoding="utf-8")
    steps = root / pp.FINAL_CLEAN_STEPS_NAME
    steps.write_text(
        "# Open items handed to the author\n"
        "Open item(s): 1\n"
        "Classified TODO row(s): 1\n\n" + table(
            "| T-001 | minor | MANUALLY DO/DO_NOT correct without any LLMs-recommended corrections | first |\n"),
        encoding="utf-8")
    ctx = SimpleNamespace(root=root)
    rep = pp.write_final_manual_csv(ctx, readme, {})
    text = steps.read_text(encoding="utf-8")
    rows = pp.manual_todo_rows_from_text(text)[0]
    ids = [r["id"] for r in rows]
    check("F37 write_final_manual_csv reports both rows", rep.get("rows") == 2, rep)
    check("F37 corpus.manual_steps.md table now carries the merged T-002 row",
          ids == ["T-001", "T-002"] and "Classified TODO row(s): 2" in text,
          f"ids={ids}")
    csv_path = root / pp.FINAL_CLEAN_TODO_CSV_NAME
    with open(csv_path, newline="", encoding="utf-8") as f:
        csv_ids = [r["TODO item ID"] for r in csv.DictReader(f)]
    check("F37 sibling CSV carries the same two ids", csv_ids == ids, csv_ids)


# ------------------------------------------------------------------ F40
def test_f40_install_preflight_leaves_no_directories():
    print("\n== F40: install_dependencies preflight failure creates no directories ==")
    tmp = scratch("fb1219_f40_")
    repo = tmp / "repo"
    repo.mkdir()
    script = repo / "install_dependencies.sh"
    shutil.copy2(WS / "install_dependencies.sh", script)
    fakebin = tmp / "bin"
    fakebin.mkdir()
    node = fakebin / "node"
    node.write_text("#!/bin/sh\n"
                    "if [ \"$1\" = \"-p\" ]; then echo 18; else echo v18.0.0; fi\n",
                    encoding="utf-8")
    node.chmod(0o755)
    deps = tmp / "external"
    mcp = tmp / "mcp"
    env = dict(os.environ)
    env["PATH"] = str(fakebin) + os.pathsep + env.get("PATH", "")
    env["PAPER_REFINE_DEPS"] = str(deps)
    env["MCP_TOOLS_DIR"] = str(mcp)
    proc = subprocess.run(
        ["bash", str(script), "--no-conda"], capture_output=True, text=True,
        timeout=60, env=env, cwd=str(repo))
    check("F40 node<20 preflight rejects the run with exit 2",
          proc.returncode == 2, (proc.stdout + proc.stderr)[-300:])
    check("F40 no external/ or MCP directory is created before the gate",
          not deps.exists() and not mcp.exists(),
          f"external={deps.exists()} mcp={mcp.exists()}")


def main() -> int:
    tests = (
        test_f02_compaction_is_copy_and_verifies,
        test_f03_fatal_materialize_does_not_wait_for_siblings,
        test_f04_second_archive_does_not_overwrite_full_archive,
        test_f05_both_reviews_off_has_no_cold_start_label,
        test_f06_retokenization_remaps_record_and_artifact_paths,
        test_f07_setup_original_format_uses_venue_policy,
        test_f09_f10_row_merges_never_drop_distinct_items,
        test_f11_blank_line_table_continuation_in_sibling_helpers,
        test_f15_tiebreak_counts_readme_checklist,
        test_f16_duplicate_coverage_gap_warnings_deduped,
        test_f18_single_judge_gap_respects_revise_plan,
        test_f19_recover_stage_incident_records_audit_fields,
        test_f20_revision_token_strips_leading_space_readme,
        test_f22_long_round_labels_do_not_crash,
        test_f24_docs_describe_default_location_dedup,
        test_f28_denial_regex_handles_bare_probe,
        test_f31_collect_open_review_prefers_classified_table,
        test_f32_cell_paragraphs_are_not_glued,
        test_f33_adopted_m37_documented,
        test_f34_prompt_manual_items_matches_readme_policy,
        test_f35_nested_alternate_content_visible_branch_only,
        test_f36_instrtext_attribute_with_gt_is_not_truncated,
        test_f37_final_manual_csv_rebuilds_steps_table,
        test_f40_install_preflight_leaves_no_directories,
    )
    try:
        for fn in tests:
            fn()
    finally:
        for d in TMPDIRS:
            shutil.rmtree(d, ignore_errors=True)
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILURE(S): {FAILS}")
        return 1
    print("ALL 2026-12-19 FIX-BUG WAVE 1 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
