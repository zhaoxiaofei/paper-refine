#!/usr/bin/env python3
"""Regression checks for the 2026-12-22 verified-findings fix-bugs wave 1.

Covers the verified candidates F01 F02 F03 F04 F06 F07 F08 F14 F40 F44 F45
F48 F50. F47 lives in the read-only agent-common submodule and is reported
out of scope by this stage's ledger.

Run:  python3 .paper_test/test_fix_bugs_20261222_verified_wave1.py
"""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import contextlib
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

WS = Path(__file__).resolve().parent.parent
PIPELINE = WS / "paper_refine_pipeline.py"
spec = importlib.util.spec_from_file_location("fb1222verified_pp", str(PIPELINE))
pp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pp
spec.loader.exec_module(pp)

FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix="fbv1222_"):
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


def cli(*args, timeout=120):
    return subprocess.run([sys.executable, str(PIPELINE), *map(str, args)],
                          capture_output=True, text=True, timeout=timeout)


# ---------------------------------------------------------------- F01
def test_f01_failed_champion_triage_reason():
    print("\n== F01: failed champion audit is not recorded as 'off' ==")
    ctx = SimpleNamespace(cfg={"champion_audit": "on"}, state={"rounds": {}},
                          round_rec=lambda r: {"status": "pending"},
                          round_get=lambda r: {"status": "pending"},
                          runs=lambda: [], save_state=lambda: None)
    old_chain = pp.champion_audit_chain
    old_judges = pp.round_post_repair_judges
    old_recover = pp.recover_stage_incident
    try:
        pp.champion_audit_chain = lambda *a, **k: (_ for _ in ()).throw(
            RuntimeError("audit exploded"))
        pp.round_post_repair_judges = lambda c, r: 1
        pp.recover_stage_incident = lambda *a, **k: None
        ok, sel, block = pp.run_champion_post_repair_chain(
            ctx, 1, {"champion": "a2"}, [], {}, cmd=["stub"], timeout=1,
            retries=0, retry_backoff=0, retry_backoff_max=0)
    finally:
        pp.champion_audit_chain = old_chain
        pp.round_post_repair_judges = old_judges
        pp.recover_stage_incident = old_recover
    check("F01 failed audit reports used=True with a failure reason and keeps the error",
          ok is False and block.get("used") is True
          and str(block.get("reason", "")).startswith("champion audit failed:")
          and "audit exploded" in str(block.get("reason", ""))
          and "audit exploded" in str(block.get("error", "")), str(block))


# ---------------------------------------------------------------- F02
def test_f02_bookkeeping_own_rows_file_level_bound():
    print("\n== F02: own-row bookkeeping files use the file-level bound ==")
    tmp = scratch("fbv_f02_")
    pre, after = tmp / "pre", tmp / "after"
    name = "README-AUTHOR-TO-COMPLETE.md"
    write(pre / name, "line1\nline2\n")
    write(after / name, "LINE1 changed\nline2\nextra bookkeeping row\n")
    row = {"id": "R1", "file": name, "location": "line1",
           "wrong": "line1", "correct": "LINE1 changed", "basis": name + ":1",
           "edit": "Update line1.", "evidence": "line1"}
    ledger = write(tmp / "LEDGER.json", json.dumps({"rows": [{
        "id": "R1", "verdict": "confirmed",
        "reason": name + ":1 quotes line1", "before": "line1",
        "after": "LINE1 changed"}]}))
    try:
        pp._write_repair_check(pre, after, [row], ledger)
        ok, detail = True, ""
    except Exception as exc:                                      # noqa: BLE001
        ok, detail = False, f"{type(exc).__name__}: {exc}"
    check("F02 a bounded edit to an own-row report bookkeeping file is accepted",
          ok, detail)
    # The manuscript still has the strict quote bound: an unquoted extra change
    # must not be accepted.
    write(pre / "main.md", "Alpha.\n")
    write(after / "main.md", "Beta.\nExtra.\n")
    mrow = dict(row, file="main.md", wrong="Alpha.", correct="Beta.",
                basis="main.md:1", evidence="Alpha.")
    mled = write(tmp / "LEDGER2.json", json.dumps({"rows": [{
        "id": "R1", "verdict": "confirmed", "reason": "main.md:1 quotes Alpha.",
        "before": "Alpha.", "after": "Beta."}]}))
    try:
        pp._write_repair_check(pre, after, [mrow], mled)
        rejected = False
    except ValueError:
        rejected = True
    check("F02 an unquoted extra manuscript change is still rejected", rejected)


# ---------------------------------------------------------------- F03
def test_f03_derived_pdf_companion_in_plan():
    print("\n== F03: _write_plan accepts derived compiled-PDF companions ==")
    tmp = scratch("fbv_f03_")
    art = tmp / "artifact"
    write(art / "frag.tex", "Old caption\n")
    write(art / "master.tex", "\\input{frag}\n")
    write(art / "master.pdf", b"%PDF-1.4")
    row = {"id": "R1", "file": "frag.tex", "location": "line 1",
           "wrong": "Old caption", "correct": "New caption",
           "basis": "frag.tex:1", "edit": "Fix the caption.",
           "evidence": "Old caption", "companion_files": ["master.pdf"]}
    audit = write(tmp / "AUDIT.json", json.dumps({"rows": [row]}))
    try:
        rows = pp._write_plan(audit, art)
        ok, detail = len(rows) == 1, ""
    except Exception as exc:                                      # noqa: BLE001
        ok, detail = False, f"{type(exc).__name__}: {exc}"
    check("F03 a derived master PDF companion of a TeX fragment is accepted",
          ok, detail)
    write(art / "other.md", "not a render\n")
    bad = write(tmp / "AUDIT-bad.json", json.dumps(
        {"rows": [dict(row, companion_files=["other.md"])]}))
    try:
        pp._write_plan(bad, art)
        rejected = False
    except ValueError:
        rejected = True
    check("F03 a non-bookkeeping non-render companion is still rejected", rejected)


# ---------------------------------------------------------------- F04
def test_f04_direction_conflict_vs_margin_asymmetry():
    print("\n== F04: same-sign margin asymmetry is not a direction_conflict ==")

    def opinion(run, target, opp, score):
        return {"judge_run": run, "judge_index": 1, "target": target,
                "opponent": opp, "score": score, "basis": "correctness",
                "reason": "x", "resolved": [], "introduced": [], "checks": {}}

    conflicts = pp.detect_round_judge_conflicts(
        [opinion("j1", "a2", "orig", 3), opinion("j2", "orig", "a2", -1)])
    kinds = [(c["kind"], c["severity"]) for c in conflicts]
    check("F04 same-sign medians (+3 vs +1) become minor margin_asymmetry",
          kinds == [("margin_asymmetry", "minor")], str(kinds))
    check("F04 margin_asymmetry advice does not ask for a frame re-check",
          all("frame is wrong" not in c["manual_check"]
              and "disagree after negating" not in c["manual_check"]
              for c in conflicts),
          str([c.get("manual_check") for c in conflicts])[:240])
    opposite = pp.detect_round_judge_conflicts(
        [opinion("j1", "a2", "orig", 3), opinion("j2", "orig", "a2", 1)])
    check("F04 genuinely opposite signs stay direction_conflict",
          any(c["kind"] == "direction_conflict" for c in opposite),
          str([c["kind"] for c in opposite]))
    check("F04 margin_asymmetry is a registered conflict kind",
          "margin_asymmetry" in pp.JUDGE_CONFLICT_KINDS
          and "margin_asymmetry" in pp._judge_conflict_agent_prompt(1))


# ---------------------------------------------------------------- F06
def test_f06_blocked_item_schema():
    print("\n== F06: blocked/author-work dict items are normalized and validated ==")
    norm = pp._normalize_blocked_item(
        {"id": "X1", "note": "only a note", "where": "p1",
         "kind": "carried_author_note", "extra": "keep"})
    check("F06 legacy note/where/kind aliases normalize to canonical keys",
          norm.get("id") == "X1" and norm.get("issue") == "only a note"
          and norm.get("location") == "p1"
          and norm.get("type") == "carried_author_note"
          and norm.get("extra") == "keep", str(norm))
    filled = pp._normalize_blocked_item({"issue": "missing id"})
    check("F06 a missing id is filled deterministically",
          bool(filled.get("id")) and filled["id"].startswith("B-"))
    try:
        pp._normalize_blocked_item({"id": "X1"})
        rejected = False
    except ValueError:
        rejected = True
    check("F06 a dict with no content field is rejected", rejected)
    row = pp._normalize_blocked_item({
        "id": "AUD-1", "file": "a.md", "location": "l", "wrong": "w",
        "correct": "c", "basis": "b", "edit": "e", "evidence": "ev"})
    check("F06 a verification plan-row dict keeps its content via fallback",
          bool(row.get("issue")) and row.get("id") == "AUD-1", str(row))
    check("F06 a bare string still gets a deterministic id and issue",
          pp._normalize_blocked_list(["a note"])[0].get("issue") == "a note")


# ---------------------------------------------------------------- F07
def test_f07_skipped_provenance_reason():
    print("\n== F07: skipped lookups show their recorded reason, not 'no hit' ==")
    tmp = scratch("fbv_f07_")
    src = tmp / "src"
    src.mkdir()
    write(src / "ms.md",
          "Contact ORCID 0000-0002-9684-5643. DOI 10.1038/s41587-023-00000-0.\n")
    work, art, root = tmp / "work", tmp / "art", tmp / "root"
    work.mkdir(); art.mkdir(); root.mkdir()
    ctx = SimpleNamespace(root=root, cfg={"venue": "generic",
                                          "placeholder_lookup": "off"},
                          state={}, reports_dir=root / "reports")
    ev = {"placeholder_ledger": {"rows": []}, "corpus_identity": {}}
    prov = pp.seed_provenance_pack(
        ctx, root / "sb", [(src, "", ())], ev, work, art=None,
        where="stage", clean_build=False)
    ids = json.loads((work / "PROVENANCE.json").read_text()).get("identifiers") or []
    check("F07 skipped identifiers carry their why reason",
          bool(ids) and all("skipped: lookup disabled" in str(i.get("verification"))
                            for i in ids), str([i.get("verification") for i in ids]))
    ident_md = (work / "IDENTIFIERS.md").read_text(encoding="utf-8")
    check("F07 the rendered identifier table retains the skip reason",
          "lookup disabled" in ident_md)
    check("F07 skipped lookup coverage is named in the result",
          prov.get("lookups_skipped", 0) > 0
          and "skipped" in str(prov.get("lookup_coverage_note") or ""),
          str(prov.get("lookup_coverage_note")))


# ---------------------------------------------------------------- F08
def test_f08_anonymity_gaps_deduplicated():
    print("\n== F08: anonymity certification counts distinct files, not view keys ==")
    ctx = SimpleNamespace(state={
        "view_regenerate_pdfs": {
            "1:v1:aaa": {"submit.pdf": "note"},
            "1:v2:bbb": {"submit.pdf": "note"}},
        "view_transform_warnings": {
            "1:v1:aaa": ["submit.pdf: omitted from the judge view"],
            "1:v2:bbb": ["submit.pdf: omitted from the judge view"]}})
    cert = {"notes": []}
    pp.record_anonymity_gaps(ctx, cert)
    check("F08 the regenerated-PDF note counts distinct files",
          any("1 un-anonymizable PDF" in n for n in cert["notes"]),
          str(cert["notes"]))
    check("F08 regenerated_pdfs is merged by file",
          list(cert.get("regenerated_pdfs") or {}) == ["submit.pdf"],
          str(cert.get("regenerated_pdfs")))
    check("F08 anonymity_gaps is merged by file",
          list(cert.get("anonymity_gaps") or {}) == ["submit.pdf"],
          str(cert.get("anonymity_gaps")))


# ---------------------------------------------------------------- F14
def test_f14_legacy_snapshot_page_budget_trigger():
    print("\n== F14: missing page_budget does not make an explicit-null snapshot legacy ==")
    tmp = scratch("fbv_f14_")
    root = tmp / "root"
    prof = {
        "id": "nbt", "label": "NBT",
        "article_types": [
            {"id": "article", "label": "Article",
             "length_limits": {"abstract": {"base": 100, "relaxation": 1.1},
                                "main_text": {"base": 1000, "relaxation": 1.2}},
             "counting": {"main_text": {"excludes": ["methods"]}}},
            {"id": "brief-communication", "label": "Brief",
             "length_limits": {"abstract": {"base": 70, "relaxation": 1.1},
                                "main_text": {"base": 1500, "relaxation": 1.2}},
             "counting": {"main_text": {"excludes": ["abstract", "references"]}}},
        ],
    }
    write(root / "venue_profiles" / "nbt.json", json.dumps(prof))
    snap = pp.normalize_venue_profile(prof)
    snap["counting"] = None
    for entry in snap["article_types"]:
        entry["counting"] = None
    snap.pop("page_budget", None)
    old_cache = dict(pp._DISPLAY_RULE_INHERIT_CACHE)
    try:
        pp._DISPLAY_RULE_INHERIT_CACHE.clear()
        prof_obj = pp._snapshot_profile({"venue": "nbt", "venue_profile": snap},
                                        "nbt", root=root)
        brief = next(e for e in prof_obj.with_article_type(
            "brief-communication").data["article_types"]
            if e["id"] == "brief-communication")
        check("F14 explicit null per-type counting survives missing page_budget",
              brief.get("counting") is None, str(brief.get("counting")))
    finally:
        pp._DISPLAY_RULE_INHERIT_CACHE.clear()
        pp._DISPLAY_RULE_INHERIT_CACHE.update(old_cache)


# ---------------------------------------------------------------- F40
def test_f40_malformed_documents_object():
    print("\n== F40: malformed documents object is refused, absent/empty is allowed ==")
    check("F40 None documents is still empty without a problem",
          pp.validate_document_items(None) == ({}, []))
    check("F40 empty documents object (the setup default) is still empty",
          pp.validate_document_items({}) == ({}, []))
    for bad in ({"manifest_version": 1}, {"items": None}, {"items": "bad"}):
        _mapping, problems = pp.validate_document_items(bad)
        check(f"F40 malformed documents object {bad!r} is reported", bool(problems))
    report = pp.configure_document_roles({"manifest_version": 1})
    check("F40 configure_document_roles refuses the malformed map",
          report.get("installed") is False and bool(report.get("problems")),
          str(report))
    good = {"items": [{"path": "main.docx", "role": "main_manuscript"}]}
    mapping, problems = pp.validate_document_items(good)
    check("F40 a valid documents object still installs its roles",
          not problems and bool(mapping), str((mapping, problems)))


# ---------------------------------------------------------------- F44
def test_f44_conform_context_bookkeeping_migration():
    print("\n== F44: conform context migrates an excluded-bookkeeping difference ==")
    tmp = scratch("fbv_f44_")
    src, root = tmp / "src", tmp / "root"
    write(src / "main.md", "body\n")
    bak = write(src / "paper-refine.config.json.bak", "old config\n")
    root.mkdir()
    sb = root / "template_rewrite"
    write(sb / "out" / "main.md", "body\n")
    ctx = SimpleNamespace(root=root, state={}, cfg={"venue": "generic"},
                          reports_dir=root / "reports")
    current = pp.conform_context(ctx, src)
    accepted = dict(current)
    accepted["source"] = dict(current["source"])
    accepted["source"]["paper-refine.config.json.bak"] = pp.sha256_file(bak)
    accepted.pop("bookkeeping_rule_version", None)
    write(sb / "CONFORM_CONTEXT.json", json.dumps(accepted))
    try:
        pp.require_conform_context(ctx, sb, src)
        ok = True
    except SystemExit:
        ok = False
    migrated = json.loads((sb / "CONFORM_CONTEXT.json").read_text())
    check("F44 a context differing only by excluded bookkeeping is migrated and accepted",
          ok and "paper-refine.config.json.bak" not in migrated.get("source", {})
          and migrated.get("bookkeeping_rule_version") == pp.BOOKKEEPING_RULE_VERSION,
          str(migrated)[:200])
    # R01: an identical older context that only lacks the new version field is
    # current (no source difference) and must be migrated, not marked stale.
    old_only = dict(current)
    old_only.pop("bookkeeping_rule_version", None)
    write(sb / "CONFORM_CONTEXT.json", json.dumps(old_only))
    try:
        pp.require_conform_context(ctx, sb, src)
        ok = True
    except SystemExit:
        ok = False
    migrated = json.loads((sb / "CONFORM_CONTEXT.json").read_text())
    check("R01 an identical legacy context lacking only bookkeeping_rule_version is accepted and migrated",
          ok and migrated.get("bookkeeping_rule_version") == pp.BOOKKEEPING_RULE_VERSION
          and migrated.get("source") == current.get("source"),
          str(migrated)[:200])
    # A changed substantive source still refuses.
    changed = dict(accepted)
    changed["source"] = dict(accepted["source"])
    changed["source"]["main.md"] = "0" * 64
    write(sb / "CONFORM_CONTEXT.json", json.dumps(changed))
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        try:
            pp.require_conform_context(ctx, sb, src)
            refused = False
        except SystemExit:
            refused = True
    check("F44 a changed substantive source is still stale/refused",
          refused and "conform stage is stale" in err.getvalue(),
          err.getvalue()[-200:])


# ---------------------------------------------------------------- F45
def test_f45_digest_migration_and_save_order():
    print("\n== F45: legacy digest migration, stale restore and refusal save ordering ==")
    tmp = scratch("fbv_f45_")
    root = tmp / "root"
    write(root / "non-revised" / "main.md", "body\n")
    write(root / "non-revised" / "paper-refine.config.json.bak", "cfg\n")
    sb = root / "runs" / "r1_wstruct1"
    write(sb / "rewritten" / "main.md", "body2\n")
    write(sb / "rewritten" / "paper-refine.config.json.bak", "cfg\n")
    old_digest = pp.manifest_digest(pp.manifest_for_sources(
        [(sb / "rewritten", "", pp.CORPUS_EXCLUDE_TOP)],
        bookkeeping_rule_version=1))
    old_fp = pp.corpus_content_set_fingerprint(
        [(sb / "rewritten", "", pp.CORPUS_EXCLUDE_TOP)],
        bookkeeping_rule_version=1)
    new_digest = pp.manifest_digest(pp.manifest_for_sources(
        [(sb / "rewritten", "", pp.CORPUS_EXCLUDE_TOP)]))
    old_orig = pp.manifest_digest(pp.manifest_for_sources(
        [(root / "non-revised", "", pp.CORPUS_EXCLUDE_TOP)],
        bookkeeping_rule_version=1))
    new_orig = pp.manifest_digest(pp.manifest_for_sources(
        [(root / "non-revised", "", pp.CORPUS_EXCLUDE_TOP)]))
    new_orig_fp = pp.corpus_content_set_fingerprint(
        [(root / "non-revised", "", pp.CORPUS_EXCLUDE_TOP)])
    state = {
        "version": 3,
        "runs": {
            "r1_wstruct1": {"id": "r1_wstruct1", "kind": "rewrite", "round": 1,
                      "status": "stale", "sandbox": "runs/r1_wstruct1",
                      "produces": "wstruct1", "corpus_digest": old_digest,
                      "content_fingerprint": old_fp,
                      "stale_reason": f"deliverable corpus changed after the run "
                                      f"({new_digest[:12]} != {old_digest[:12]})",
                      "last_error": "stale: x", "inputs_manifest": {}},
        },
        "rounds": {"1": {"round": 1, "status": "pending"}},
        "pinned": [], "log": [],
        "original_digest": old_orig,
        "original_content_fingerprint": pp.corpus_content_set_fingerprint(
            [(root / "non-revised", "", pp.CORPUS_EXCLUDE_TOP)],
            bookkeeping_rule_version=1),
    }
    write(root / "state.json", json.dumps(state))
    ctx = pp.Ctx(root)
    ctx.load(need_cfg=False, read_only=True)
    stale, blocking = pp.reconcile_inputs(ctx)
    rec = ctx.state["runs"]["r1_wstruct1"]
    check("F45 a legacy classifier mismatch migrates instead of marking stale",
          stale == [] and blocking == [] and rec["status"] == "done"
          and rec["corpus_digest"] == new_digest
          and rec["corpus_rule_version"] == pp.BOOKKEEPING_RULE_VERSION
          and rec["content_fingerprint"] == pp.corpus_content_set_fingerprint(
              [(sb / "rewritten", "", pp.CORPUS_EXCLUDE_TOP)]),
          str((stale, blocking, rec.get("status"))))
    check("F45 the already-stale run was restored and original migrated",
          ctx.state["original_digest"] == new_orig
          and ctx.state["original_content_fingerprint"] == new_orig_fp
          and ctx.state["original_rule_version"] == pp.BOOKKEEPING_RULE_VERSION
          and getattr(ctx, "_corpus_provenance_migrated", False) is True)
    # A genuine content change is still stale.
    write(sb / "rewritten" / "main.md", "changed!\n")
    rec2 = {"id": "r1_wsent1", "kind": "rewrite", "round": 1, "status": "done",
            "sandbox": "runs/r1_wstruct1", "produces": "wsent1",
            "corpus_digest": new_digest, "inputs_manifest": {}}
    ctx.state["runs"]["r1_wsent1"] = rec2
    stale2, blocking2 = pp.reconcile_inputs(ctx)
    check("F45 genuine content drift still marks the run stale",
          "r1_wsent1" in stale2 and rec2["status"] == "stale",
          str((stale2, blocking2)))

    # A refused invocation (stale conform context) must not persist a stale
    # status mutation. Build a tiny real root with a recorded conform stage.
    ctmp = scratch("fbv_f45_cli_")
    source, croot = ctmp / "source", ctmp / "root"
    write(source / "submit-manuscript.md", "Original scientific claim.\n")
    setup = cli("setup", "--source", source, "--root", croot,
                "--revision-mode", "init", "--venue", "generic",
                "--rounds", "1", "--conform-audit", "on")
    stub = json.dumps([sys.executable, str(WS / ".paper_test" / "stub_agent.py")])
    conform = cli("run", "--root", croot, "--only", "conform",
                  "--agent-cmd", stub, timeout=180)
    ok_setup = (setup.returncode == 0 and conform.returncode == 3
                and (croot / "state.json").is_file()
                and bool(json.loads((croot / "state.json").read_text())
                         .get("template_stage", {}).get("ok")))
    if ok_setup:
        st = json.loads((croot / "state.json").read_text())
        # A completed run that the content check would mark stale.
        sb2 = croot / "runs" / "r1_wstruct1"
        write(sb2 / "rewritten" / "submit-manuscript.md", "different bytes\n")
        st["runs"]["r1_wstruct1"] = {
            "id": "r1_wstruct1", "kind": "rewrite", "round": 1, "status": "done",
            "sandbox": "runs/r1_wstruct1", "produces": "wstruct1",
            "corpus_digest": "0" * 64, "inputs_manifest": {}}
        (croot / "state.json").write_text(json.dumps(st))
        # Make the recorded conform context stale.
        cc_path = croot / "template_rewrite" / "CONFORM_CONTEXT.json"
        cc = json.loads(cc_path.read_text())
        cc["source"]["submit-manuscript.md"] = "f" * 64
        cc_path.write_text(json.dumps(cc))
        refused_run = cli("run", "--root", croot, "--agent-cmd", stub,
                          "--retries", "0", timeout=180)
        after = json.loads((croot / "state.json").read_text())
        check("F45 a refused stale-conform command does not persist stale statuses",
              refused_run.returncode == 1
              and "conform stage is stale" in (refused_run.stdout + refused_run.stderr)
              and after["runs"]["r1_wstruct1"]["status"] == "done"
              and "stale_reason" not in after["runs"]["r1_wstruct1"],
              (refused_run.stdout + refused_run.stderr)[-400:])
    else:
        check("F45 CLI refusal fixture setup succeeded", False,
              (setup.stdout + setup.stderr + conform.stdout + conform.stderr)[-400:])


# ---------------------------------------------------------------- F45b
def test_legacy_unversioned_template_stage_provenance():
    print("\n== F45b: unversioned template-stage record is legacy, not original_rule_version ==")
    tmp = scratch("fbv_f45b_")
    root = tmp / "root"
    out = root / "template_rewrite" / "out"
    write(out / "main.md", "body\n")
    write(out / "paper-refine.config.json.bak", "cfg\n")
    old_digest = pp.manifest_digest(pp.manifest_for_sources(
        [(out, "", pp.CORPUS_EXCLUDE_TOP)], bookkeeping_rule_version=1))
    old_fp = pp.corpus_content_set_fingerprint(
        [(out, "", pp.CORPUS_EXCLUDE_TOP)], bookkeeping_rule_version=1)
    new_digest = pp.manifest_digest(pp.manifest_for_sources(
        [(out, "", pp.CORPUS_EXCLUDE_TOP)]))
    new_fp = pp.corpus_content_set_fingerprint(
        [(out, "", pp.CORPUS_EXCLUDE_TOP)])
    check("F45b fixture has distinct legacy/current template-stage digests",
          old_digest != new_digest and old_fp != new_fp)
    state = {
        "version": 3, "runs": {}, "rounds": {"1": {
            "round": 1, "status": "pending"}}, "pinned": [], "log": [],
        "original_digest": new_digest,
        "original_content_fingerprint": new_fp,
        "original_rule_version": pp.BOOKKEEPING_RULE_VERSION,
        "template_stage": {
            "ok": True, "dir": "template_rewrite/out",
            "digest": old_digest, "content_fingerprint": old_fp,
        },
    }
    write(root / "state.json", json.dumps(state))
    ctx = pp.Ctx(root)
    ctx.load(need_cfg=False, read_only=True)
    check("F45b an unversioned template-stage digest resolves via the legacy rule",
          pp.working_original_digest(ctx) == new_digest,
          str(pp.working_original_digest(ctx))[:12])
    check("F45b an unversioned template-stage fingerprint resolves via the legacy rule",
          pp.working_original_fingerprint(ctx) == new_fp,
          str(pp.working_original_fingerprint(ctx))[:12])
    stale, blocking = pp.reconcile_inputs(ctx)
    tpl = ctx.state.get("template_stage", {})
    check("F45b reconcile migrates the template-stage record to current provenance",
          stale == [] and blocking == []
          and tpl.get("digest") == new_digest
          and tpl.get("content_fingerprint") == new_fp
          and tpl.get("rule_version") == pp.BOOKKEEPING_RULE_VERSION
          and ctx.state.get("original_digest") == new_digest,
          str((stale, blocking, tpl.get("digest", "")[:12])))


# ---------------------------------------------------------------- R02
def test_r02_legacy_pin_digest_resolution():
    print("\n== R02: legacy pin digest/fingerprint resolution and publishability ==")
    tmp = scratch("fbv_r02_")
    root = tmp / "root"
    docs = root / "pinned" / "r1_wstruct1" / "documents"
    write(docs / "main.md", "body\n")
    write(docs / "paper-refine.config.json.bak", "cfg\n")
    (root / "non-revised").mkdir(parents=True)
    old_digest = pp.manifest_digest(pp.manifest_for_sources(
        [(docs, "", ())], bookkeeping_rule_version=1))
    new_digest = pp.manifest_digest(pp.manifest_for_sources([(docs, "", ())]))
    old_fp = pp.corpus_content_set_fingerprint(
        [(docs, "", ())], bookkeeping_rule_version=1)
    new_fp = pp.corpus_content_set_fingerprint([(docs, "", ())])
    pin = {"id": "r1_wstruct1", "round": 1, "source_id": "wstruct1", "digest": old_digest,
           "content_fingerprint": old_fp, "created": "2026-01-01T00:00:00Z"}
    state = {"version": 3, "pinned": [pin], "runs": {}, "rounds": {"1": {
        "round": 1, "status": "pending"}}, "log": []}
    write(root / "state.json", json.dumps(state))
    ctx = pp.Ctx(root)
    ctx.load(need_cfg=False, read_only=True)
    check("R02 legacy pin digest resolves to the current corpus rule",
          pp.recorded_version_digest(ctx, 1, "r1_wstruct1") == new_digest,
          f"{pp.recorded_version_digest(ctx, 1, 'r1_wstruct1')[:12]} != {new_digest[:12]}")
    check("R02 legacy pin fingerprint resolves to the current corpus rule",
          pp.recorded_content_fingerprint(ctx, 1, "r1_wstruct1") == new_fp)
    check("R02 pinned_integrity still verifies the legacy pinned bytes",
          pp.pinned_integrity(ctx) == [])
    err = io.StringIO()
    published = None
    try:
        with contextlib.redirect_stderr(err):
            published = pp.publish_winner(ctx, 1, "r1_wstruct1", pin, {"stats": {}})
    except SystemExit:
        published = None
    check("R02 a legacy pin is publishable without a rebuild",
          isinstance(published, dict) and published.get("digest") == new_digest
          and pp.corpus_tree_digest(root / "round1_winner") == new_digest,
          err.getvalue()[-200:])
    # A judge record materialized with the resolved digest and current rule
    # version agrees with run_input_problems (no false target-changed error).
    sb = root / "runs" / "judge_t1"
    sb.mkdir(parents=True)
    rec = {"id": "judge_t1", "kind": "judge", "round": 1, "status": "done",
           "sandbox": "runs/judge_t1", "target_id": "r1_wstruct1",
           "target_digest": pp.recorded_version_digest(ctx, 1, "r1_wstruct1"),
           "field_digests": [],
           "corpus_rule_version": pp.BOOKKEEPING_RULE_VERSION,
           "inputs_manifest": {}}
    check("R02 a judge target recorded from the migrated pin digest is accepted",
          pp.run_input_problems(ctx, rec) == [],
          str(pp.run_input_problems(ctx, rec)))
    # Genuine content drift is still refused, not resolved away.
    write(docs / "main.md", "changed bytes\n")
    erred = False
    with contextlib.redirect_stderr(io.StringIO()):
        try:
            pp.publish_winner(ctx, 1, "r1_wstruct1", pin, {"stats": {}})
        except SystemExit:
            erred = True
    check("R02 genuine pinned-content drift is still refused", erred)


# ---------------------------------------------------------------- F48
def test_f48_atomic_no_follow_writes():
    print("\n== F48: setup/judge-view/conflict-view writes use the atomic writer ==")
    p09 = (WS / "paper_pipeline_parts" / "p09_setup.py").read_text(encoding="utf-8")
    p05 = (WS / "paper_pipeline_parts" / "p05_state_corpus.py").read_text(encoding="utf-8")
    p20 = (WS / "paper_pipeline_parts" / "p20_judge_conflicts.py").read_text(encoding="utf-8")
    check("F48 template_rewrite.md uses write_text_atomic",
          '(ctx.reports_dir / "template_rewrite.md").write_text(' not in p09
          and "write_text_atomic(\n        ctx.reports_dir / \"template_rewrite.md\""
          in p09)
    check("F48 judge-view payload uses write_bytes_atomic",
          "out.write_bytes(data)" not in p05
          and "write_bytes_atomic(out, data)" in p05)
    check("F48 conflict-view text rewrite uses write_bytes_atomic",
          "p.write_bytes(text.encode(" not in p20
          and "write_bytes_atomic(p, _encoded)" in p20)


# ---------------------------------------------------------------- F50
def test_f50_receipt_key_safe_open():
    print("\n== F50/R04: receipt key is outside the root and rejects unsafe key files ==")
    tmp = scratch("fbv_f50_")
    root = tmp / "root"
    write(root / "state.json", "{}")
    (root / "non-revised").mkdir(parents=True)
    anchor = root / "runs" / "w"
    anchor.mkdir(parents=True)
    known = b"K" * 32
    known_path = write(tmp / "known.bin", known)

    def forged_receipt(secret):
        forged = {"status": "done"}
        body = {k: v for k, v in forged.items() if k != pp._WRITE_RECEIPT_MAC}
        forged[pp._WRITE_RECEIPT_MAC] = hmac.new(
            secret, json.dumps(body, sort_keys=True, ensure_ascii=True,
                               separators=(",", ":")).encode(),
            hashlib.sha256).hexdigest()
        return forged

    with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(tmp / "state")}):
        # R04: a regular 32-byte file planted at the old root key path must not
        # become the HMAC key or authenticate a forged done receipt.
        legacy_path = root / ".write_quality_receipt_key"
        legacy_path.write_bytes(known)
        key = pp._write_receipt_key(anchor)
        check("R04 a regular 32-byte file planted at the root key path is ignored",
              key != known and pp._write_receipt_authentic(
                  forged_receipt(known), anchor) is False)
        key_path = pp._write_receipt_key_path(anchor)
        check("R04 the receipt key is stored outside the run root",
              key_path is not None and not pp.is_within(key_path, root),
              str(key_path))
        # Symlink at the real key path is refused.
        key_path.unlink(missing_ok=True)
        os.symlink(str(known_path), str(key_path))
        key = pp._write_receipt_key(anchor)
        check("F50 a symlinked key file is refused (process-local fallback)",
              key != known and key == pp._WRITE_RECEIPT_KEY)
        check("F50 a receipt signed with symlink-target bytes is not authentic",
              pp._write_receipt_authentic(forged_receipt(known), anchor) is False)
        # A pre-existing permissive regular 32-byte file is not trusted either.
        key_path.unlink()
        key_path.write_bytes(known)
        os.chmod(key_path, 0o644)
        check("R04 a permissive pre-existing regular key file is refused",
              pp._write_receipt_key(anchor) == pp._WRITE_RECEIPT_KEY
              and pp._write_receipt_authentic(
                  forged_receipt(known), anchor) is False)
        key_path.unlink()
        key_path.write_bytes(b"x" * 64)
        os.chmod(key_path, 0o600)
        check("F50 an oversized key file is refused",
              pp._write_receipt_key(anchor) == pp._WRITE_RECEIPT_KEY)
        key_path.unlink()
        os.mkfifo(str(key_path))
        start = time.monotonic()
        fifo_key = pp._write_receipt_key(anchor)
        check("F50 a FIFO key path fails closed without blocking",
              fifo_key == pp._WRITE_RECEIPT_KEY
              and time.monotonic() - start < 1.0)
        key_path.unlink()
        first = pp._write_receipt_key(anchor)
        second = pp._write_receipt_key(anchor)
        _st = key_path.stat()
        check("F50 a missing key is created as a persistent owner-only 32-byte regular file",
              len(first) == 32 and first == second
              and key_path.is_file() and _st.st_size == 32
              and not (stat.S_IMODE(_st.st_mode) & 0o077))


TESTS = (test_f01_failed_champion_triage_reason,
         test_f02_bookkeeping_own_rows_file_level_bound,
         test_f03_derived_pdf_companion_in_plan,
         test_f04_direction_conflict_vs_margin_asymmetry,
         test_f06_blocked_item_schema,
         test_f07_skipped_provenance_reason,
         test_f08_anonymity_gaps_deduplicated,
         test_f14_legacy_snapshot_page_budget_trigger,
         test_f40_malformed_documents_object,
         test_f44_conform_context_bookkeeping_migration,
         test_f45_digest_migration_and_save_order,
         test_legacy_unversioned_template_stage_provenance,
         test_r02_legacy_pin_digest_resolution,
         test_f48_atomic_no_follow_writes,
         test_f50_receipt_key_safe_open)

if __name__ == "__main__":
    try:
        for fn in TESTS:
            fn()
    finally:
        cleanup()
    print(f"\n{len(TESTS)} test(s), {len(FAILS)} failure(s)")
    if FAILS:
        print("FAILED:", ", ".join(FAILS))
        sys.exit(1)
    print("OK")
