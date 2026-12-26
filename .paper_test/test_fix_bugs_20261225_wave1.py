#!/usr/bin/env python3
"""Regression checks for the 2026-12-25 verified-findings fix-bugs wave 1.

Covers F01 F02 F03 F04 F05 F06 F07 F09 F13 F17 F19 F20 F22 F23 F24 F26 F29
F30 F31 F32 F34 F35 F37 F38 F39 F40 F41 F42 F43 F44 F45.

Run:  python3 .paper_test/test_fix_bugs_20261225_wave1.py
"""
from __future__ import annotations

import contextlib
import hashlib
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
from types import SimpleNamespace

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(WS))
sys.path.insert(0, str(WS / "paper-skills" / "paper-review" / "scripts"))

spec = importlib.util.spec_from_file_location(
    "fixbugs_20261225_pp", str(WS / "paper_refine_pipeline.py"))
pp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pp
spec.loader.exec_module(pp)
import count_words as cw  # noqa: E402

FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix="fb1225_"):
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        path.write_bytes(data)
    elif isinstance(data, (dict, list)):
        path.write_text(json.dumps(data), encoding="utf-8")
    else:
        path.write_text(data, encoding="utf-8")
    return path


def cleanup():
    for d in TMPDIRS:
        for p in sorted(d.rglob("*"), reverse=True):
            try:
                if p.is_dir():
                    os.chmod(p, 0o700)
                elif p.is_file() or p.is_symlink():
                    os.chmod(p, 0o600)
            except OSError:
                pass
        shutil.rmtree(d, ignore_errors=True)


# ------------------------------------------------------------------ F01
def test_f01_reexec_root_frozen_driver():
    print("\n== F01: maintained run-decide dispatches a different recorded root bundle ==")
    tmp = scratch("f01_")
    src = tmp / "source"
    src.mkdir()
    write(src / "manuscript-b.md",
          "Abstract\n\n" + ("word " * 80).strip()
          + "\n\nIntroduction\n\n" + ("text " * 120).strip()
          + "\n\nMethods\n\nx\n")
    root = tmp / "root"
    stub = WS / ".paper_test" / "stub_agent.py"
    zero = WS / ".paper_test" / "test_redesign_v3.py"

    def cli(*args):
        return subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), *args],
                              capture_output=True, text=True, timeout=600)

    p = cli("setup", "--source", str(src), "--root", str(root), "--rounds", "1",
            "--judges", "1", "--rewrites", "0", "--revises", "1", "--venue", "generic")
    check("F01 fixture setup succeeds", p.returncode == 0, (p.stdout + p.stderr)[-300:])
    run_args = ["--agent-cmd", json.dumps([sys.executable, str(stub)]),
                "--judge-agent-cmd", json.dumps([sys.executable, str(zero),
                                                 "--as-zero-judge"]),
                "--retries", "0", "--retry-backoff", "0"]
    p = cli("run-decide", "--root", str(root), *run_args)
    check("F01 fixture round completes", p.returncode == 0, (p.stdout + p.stderr)[-400:])
    dp = root / "reports" / "decision.json"
    check("F01 fixture decision.json exists", dp.is_file())
    # Make the root's frozen sibling differ from the maintained tree while
    # still matching the root's own recorded state.json manifest.
    mod = "paper_docx_format.py"
    rp = root / mod
    if rp.is_file():
        rp.write_text(rp.read_text(encoding="utf-8") + "\n# root-local marker\n",
                      encoding="utf-8")
        h = hashlib.sha256(rp.read_bytes()).hexdigest()
        sp = root / "state.json"
        st = json.loads(sp.read_text(encoding="utf-8"))
        st["pipeline"]["modules"][mod] = h
        sp.write_text(json.dumps(st), encoding="utf-8")
    if dp.is_file():
        data = json.loads(dp.read_text(encoding="utf-8"))
        data["_f01_sentinel"] = "stale"
        dp.write_text(json.dumps(data), encoding="utf-8")
    p = cli("run-decide", "--root", str(root), *run_args)
    dj = json.loads(dp.read_text(encoding="utf-8")) if dp.is_file() else {}
    check("F01 maintained run-decide exits 0 on the recorded-bundle root",
          p.returncode == 0, (p.stdout + p.stderr)[-500:])
    check("F01 maintained run-decide rewrites decision.json",
          "_f01_sentinel" not in dj, str(list(dj)[:5]))


# ------------------------------------------------------------------ F02
def test_f02_date_counter():
    print("\n== F02: publication counter skips date-like filename components ==")
    for name in ("bench-results-26-07-15-updated.plots-all.pdf",
                 "results-26-07-15.pdf", "report-2024-01-01.docx"):
        check(f"F02 date-like {name} is not incremented",
              pp._increment_counter_name(name) is None,
              str(pp._increment_counter_name(name)))
    for name, want in (("cnb-11-2-mainText.docx", "cnb-12-2-mainText.docx"),
                       ("submit-cnb-11-3-suppAll-i.tex",
                        "submit-cnb-12-3-suppAll-i.tex")):
        check(f"F02 ordinary generation {name} still advances",
              pp._increment_counter_name(name) == want,
              str(pp._increment_counter_name(name)))


# ------------------------------------------------------------------ F03
def test_f03_path_remap_in_delivery():
    print("\n== F03: delivered paths are remapped through the publication rename map ==")
    fmap = {"submit-cnb-60-2-mainText-0x1b21b209af2b.docx":
            "submit-cnb-61-2-mainText-0x1b21b209af2b.docx"}
    remap_text, remap_obj = pp._publication_path_remapper(fmap)
    stale = "F-001 submit-cnb-60-2-mainText-0x40084534e999.docx / Fig. 4"
    check("F03 old token + old counter remap to the published filename",
          "submit-cnb-61-2-mainText-0x1b21b209af2b.docx" in remap_text(stale)
          and "0x40084534e999" not in remap_text(stale), remap_text(stale))
    check("F03 explicit base/ evidence and absolute paths are left intact",
          remap_text("base/submit-cnb-60-2-mainText-0x40084534e999.docx")
          == "base/submit-cnb-60-2-mainText-0x40084534e999.docx"
          and "/x/round1_winner/submit-cnb-60-2-mainText-0x1b21b209af2b.docx"
          in remap_text("/x/round1_winner/submit-cnb-60-2-mainText-0x1b21b209af2b.docx"))
    root = scratch("f03_")
    oi = remap_obj({
        "run": "r1", "kind": "revise", "statuses": {},
        "items": [{"id": "F-1", "status": "manual-required",
                   "check": "M20", "severity": "Major",
                   "location": "submit-cnb-60-2-mainText-0x40084534e999.docx / Fig. 4",
                   "evidence": "see submit-cnb-60-2-mainText-0x40084534e999.docx"}],
        "discarded": [],
        "manual_steps": "runs/r1_a2_revise/revised/README-AUTHOR-TO-COMPLETE.md",
        "manual_steps_text": "# Checklist\n\n| T-001 | major | x | F-001 submit-cnb-60-2-mainText-0x40084534e999.docx |\n",
        "manual_steps_items": 1, "manual_todo_csv": None,
    })
    pp.write_open_items_sibling(SimpleNamespace(root=root), oi, {})
    steps = (root / pp.FINAL_CLEAN_STEPS_NAME).read_text(encoding="utf-8")
    check("F03 sibling manual-steps has no pre-publication filename",
          "0x40084534e999" not in steps
          and "submit-cnb-61-2-mainText-0x1b21b209af2b.docx" in steps, steps[:300])
    stage = root / "stage_readme.md"
    write(stage, "# Checklist\n\n| TODO item ID | importance | author_action | description |\n"
                 "|---|---|---|---|\n| T-001 | major | x | F-001 submit-cnb-60-2-mainText-0x40084534e999.docx |\n")
    rec = pp.write_published_handoff_readme(
        root, oi, {}, target_path=root / "corpus.author_to_complete.md",
        existing_from=stage, remap_text=remap_text)
    authored = (root / "corpus.author_to_complete.md").read_text(encoding="utf-8")
    check("F03 published author checklist carries the remapped filename",
          "0x40084534e999" not in authored
          and "submit-cnb-61-2-mainText-0x1b21b209af2b.docx" in authored, authored[:400])


# ------------------------------------------------------------------ F04
def test_f04_withheld_reason_normalized():
    print("\n== F04: stored post-repair reason follows the withheld candidate ==")
    rrec = {
        "pre_repair_champion": "a2", "champion": "a2",
        "post_repair": {
            "used": True, "applied": False, "pre_champion": "a2",
            "post_champion": None, "final_champion": "a2",
            "reason": "no repairable champion defect",
            "withheld": {"reason": "post-repair verification reports blocked author work",
                         "candidate_kept": "a2"},
        },
    }
    sel = {"champion": "a2"}
    out, mismatch = pp.decision_champion_selection(
        SimpleNamespace(), 1, {}, sel, rrec)
    check("F04 decision selection replaces the contradictory reason",
          out["post_repair"]["reason"] == "post-repair verification reports blocked author work"
          and rrec["post_repair"]["reason"] == out["post_repair"]["reason"]
          and mismatch is None, str(out["post_repair"].get("reason")))


# ------------------------------------------------------------------ F05 / F06
def test_f05_f06_reporting_hygiene():
    print("\n== F05/F06: XFA exports are deduplicated and unparsed caption names not hidden ==")
    src12 = (WS / "paper_pipeline_parts" / "p12_conflicts_decide.py").read_text(encoding="utf-8")
    check("F05 the XFA export loop tracks seen destinations",
          "_seen_xfa = set()" in src12 and "if _xkey in _seen_xfa:" in src12)
    names = [f"unparsed-{i}.docx" for i in range(9)]
    _ok, note = pp.caption_gate({"rule_enabled": False, "count": 3,
                                 "unparsed": names, "limit": 300})
    check("F06 the caption warning names all 9 unparsed files",
          all(n in note for n in names), note[:300])
    src04 = (WS / "paper_pipeline_parts" / "p04_utils.py").read_text(encoding="utf-8")
    check("F06 the caption_gate no longer slices unparsed filenames",
          'info["unparsed"][:4]' not in src04)


# ------------------------------------------------------------------ F07
def test_f07_open_item_counts():
    print("\n== F07: sibling header and manifest use the ledger open-item count ==")
    root = scratch("f07_")
    oi = {"run": "r1", "kind": "revise", "statuses": {},
          "items": [{"id": f"F-{i}", "location": "x"} for i in range(3)],
          "discarded": [{"id": "F-9"}], "manual_steps_items": 41,
          "manual_steps_text": "# Checklist\n\n"
          "| TODO item ID | importance | author_action | description |\n"
          "|---|---|---|---|\n"
          "| T-001 | major | x | a |\n| T-002 | minor | x | b |\n| T-003 | minor | x | c |\n"}
    res = pp.write_open_items_sibling(SimpleNamespace(root=root), oi, {})
    steps = (root / pp.FINAL_CLEAN_STEPS_NAME).read_text(encoding="utf-8")
    check("F07 header says 3 open items, not the stale 41",
          "Open item(s): 3" in steps and "Open item(s): 41" not in steps,
          [l for l in steps.splitlines() if l.startswith("Open item")])
    check("F07 sibling reports the same open-item count",
          res.get("items") == 3 and oi.get("manual_steps_items") == 3, str(res))
    root2 = scratch("f07m_")
    pkg = root2 / "corpus_x"
    pkg.mkdir()
    (pkg / "submit-main.docx").write_bytes(b"x")
    fc = {"path": str(pkg), "files": 1, "digest": "a", "pin_digest": "a",
          "lengths": {"rows": []},
          "hygiene": {"submission_declaration": {"files": ["submit-main.docx"]}},
          "open_items": {"items": [{"id": "F-1"}, {"id": "F-2"}],
                         "discarded": [{"id": "F-9"}],
                         "manual_steps_items": 41,
                         "sibling": {"path": "corpus.manual_steps.md", "items": 41}}}
    cert = {"integrity": "verified", "certified": True, "exit_code": 0,
            "blockers": [], "package_findings": []}
    doc = pp.final_clean_manifest(SimpleNamespace(root=root2, cfg={}, state={}),
                                  {}, fc, cert)
    check("F07 manifest count follows the ledger rows, not the raw table",
          doc["open_items"]["count"] == 2
          and doc["open_items"]["items"] == 2
          and doc["open_items"]["discarded"] == 1
          and doc["open_items"]["manual_steps_items"] == 2,
          str(doc.get("open_items")))


# ------------------------------------------------------------------ F09
def test_f09_verify_warning_kinds():
    print("\n== F09: revision-verification warnings preserve row kinds ==")
    rows = [{"id": "RP-002", "kind": "unresolved"},
            {"id": "RP-001", "kind": "regression"},
            {"id": "RP-005", "kind": "regression"}]
    lines = pp.repair_verify_reason_lines(rows, [])
    joined = " | ".join(lines)
    check("F09 unresolved and regression rows are reported separately with kinds",
          "RP-002 (unresolved)" in joined
          and "RP-001 (regression)" in joined
          and "RP-005 (regression)" in joined
          and "2 regression" in joined,
          joined)
    root = scratch("f09_")
    sb = root / "runs" / "verify1"
    write(sb / "AUDIT.json", {"rows": rows, "blocked": []})
    rec = {"id": "verify1", "kind": "repair_verify", "round": 1,
           "sandbox": "runs/verify1",
           "repair_verify": {"rows": 3, "blocked": 0,
                             "warnings": ["old single unresolved message"]}}
    ctx = SimpleNamespace(root=root, runs=lambda: [rec],
                          sandbox_of=lambda _r: sb)
    out = pp.revision_verify_warnings(ctx, 1)
    joined_out = " | ".join(out)
    check("F09 the report renderer rebuilds kinds for a legacy stored warning",
          "RP-001 (regression)" in joined_out
          and "RP-002 (unresolved)" in joined_out
          and "old single unresolved" not in joined_out, str(out))


# ------------------------------------------------------------------ F13
def test_f13_champion_repair_digest():
    print("\n== F13: champion-repair postcheck verifies the repaired digest ==")
    root = scratch("f13_")
    rid = pp.rid_champion_repair(1)
    audit_rid = pp.rid_champion_audit(1)
    pkg = root / "runs" / rid / pp.CHAMPION_POST_DIR
    pkg.mkdir(parents=True)
    write(pkg / "m.md", "body\n")
    write(root / "runs" / rid / pp.MARKER_FILE,
          {"stage": pp.CHAMPION_REPAIR_KIND, "run_id": rid,
           "round": 1, "status": "complete"})
    digest = pp.manifest_digest(pp.manifest_for_sources(
        [(pkg, "", pp.CORPUS_EXCLUDE_TOP)], owner_root=root))
    audit_rec = {"id": audit_rid, "kind": pp.CHAMPION_AUDIT_KIND, "round": 1,
                 "status": "done", "champion_post_champion": pp.CHAMPION_REPAIRED_ID,
                 "champion_post_digest": digest,
                 "write_quality": {"status": "done", "role": pp.CHAMPION_AUDIT_KIND,
                                   "artifact_digest": "d", "audited_digest": "d"}}
    runs = {rid: {"id": rid, "kind": pp.CHAMPION_REPAIR_KIND, "round": 1,
                  "sandbox": f"runs/{rid}", "champion_audit_run": audit_rid},
            audit_rid: audit_rec}
    ctx = SimpleNamespace(root=root, runs=lambda: list(runs.values()),
                          sandbox_of=lambda rec: root / rec["sandbox"],
                          run=lambda k: runs.get(k))
    rec = runs[rid]
    ok, errs, _w, _ = pp.postcheck_champion_repair(ctx, rec)
    check("F13 an intact repaired package passes the digest check",
          ok and not errs, str(errs))
    write(pkg / "m.md", "TAMPERED\n")
    ok2, errs2, _w, _ = pp.postcheck_champion_repair(ctx, rec)
    check("F13 tampered repaired bytes are rejected",
          not ok2 and any("digest" in e or "match" in e for e in errs2), str(errs2))
    audit_rec["champion_post_digest"] = None
    ok3, errs3, _w, _ = pp.postcheck_champion_repair(ctx, rec)
    check("F13 a receipt without a repaired digest is rejected",
          not ok3 and any("digest" in e for e in errs3), str(errs3))


# ------------------------------------------------------------------ F17
def test_f17_stale_terminal_advisory_kinds():
    print("\n== F17: sync-code reset covers old blocked rewrite/integrate records ==")
    new_code = pp.champion_code_digest()
    runs = {
        "r1_wstruct1": {"id": "r1_wstruct1", "kind": "rewrite", "round": 1,
                  "status": "failed", "blocked_author_work": [{"id": "A-1"}],
                  "blocked_author_kind": "author_only", "last_error": "old"},
        "r1_i1": {"id": "r1_i1", "kind": "integrate", "round": 1,
                  "status": "failed", "blocked_author_work": [{"id": "A-2"}],
                  "blocked_author_kind": "author_only", "last_error": "old"},
        "cur": {"id": "cur", "kind": "champion_audit", "round": 1,
                "status": "failed", "blocked_author_work": [{"id": "C-1"}],
                "blocked_author_kind": "author_only",
                "pipeline_code_digest": new_code, "last_error": "cur"},
    }
    ctx = SimpleNamespace(state={"runs": runs}, logs=[],
                          save_state=lambda: None,
                          log=lambda *a, **k: None)
    reopened = pp.reset_stale_blocked_champion_audits(ctx, "2026-12-25T00:00:00Z")
    check("F17 old rewrite/integrate terminal blocks reset while current-code stays",
          set(reopened) == {"r1_wstruct1", "r1_i1"}
          and not runs["r1_wstruct1"].get("blocked_author_work")
          and not runs["r1_i1"].get("blocked_author_work")
          and runs["cur"].get("blocked_author_work"),
          str(reopened))


# ------------------------------------------------------------------ F19/F20
def test_f19_f20_author_instruction_xml():
    print("\n== F19/F20: refused primary XML does not fall through; XML line numbers ==")
    tmp = scratch("f19_")
    outside = tmp / "outside.xml"
    write(outside, '<paper-refine-author-instruction version="1"><instructions>'
                   '<instruction id="BAD" scope="all"><text>bad</text>'
                   '</instruction></instructions></paper-refine-author-instruction>')
    sb = tmp / "sandbox"
    sb.mkdir()
    (sb / pp.README_AUTHOR_INSTRUCTION_NAME).symlink_to(outside)
    write(sb / "README-AUTHOR-PROVIDED-INSTRUCTION.md",
          "<!-- paper-refine-author-instructions\n"
          + json.dumps({"version": 1, "instructions": [
              {"id": "LEG", "scope": "all", "instruction": "legacy text"}]})
          + "\n-->\n")
    info = pp.read_author_instructions_from_sandbox(sb)
    check("F19 a symlinked primary XML is refused instead of falling back to legacy",
          info.get("instructions") == [] and bool(info.get("problems"))
          and "LEG" not in str(pp.author_instructions_prompt_block(sb)),
          str(info))
    xml = ('<paper-refine-author-instruction version="1">\n'
           '  <override action="ignore" target="F-002"/>\n'
           '  <instructions>\n'
           '    <instruction id="AI-001" scope="all">\n'
           '      <text>do a thing</text>\n'
           '    </instruction>\n'
           '  </instructions>\n'
           '</paper-refine-author-instruction>\n')
    parsed = pp.parse_author_instruction_xml(xml)
    check("F20 XML override and instruction carry their real source lines",
          parsed["directives"][0]["line"] == 2
          and parsed["author_instructions"][0]["line"] == 4,
          str((parsed["directives"][0].get("line"),
               parsed["author_instructions"][0].get("line"))))


# ------------------------------------------------------------------ F22/F23
def _journal_ctx(sb: Path):
    return SimpleNamespace(cfg={"revision_mode": "resubmit"}, root=sb,
                           pristine=sb / "non-revised",
                           run=lambda rid: {"id": rid, "status": "done"},
                           sandbox_of=lambda rec: sb)


def test_f22_journal_prompts_profile_and_author_policy():
    print("\n== F22: feedback/concerns/response honor medium + author instructions ==")
    xml = ('<paper-refine-author-instruction version="1"><instructions>'
           '<instruction id="AI-777" scope="all"><text>binding rule</text>'
           '</instruction></instructions></paper-refine-author-instruction>')
    for name, fn in (
        ("feedback", lambda sb, p: pp.feedback_prompt(_journal_ctx(sb), sb, 1, [],
                                                      execution_profile=p)),
        ("concerns", lambda sb, p: pp.concerns_prompt(_journal_ctx(sb), sb, 1, [],
                                                      execution_profile=p)),
        ("response", lambda sb, p: pp.response_prompt(
            _journal_ctx(sb), sb, 1, "the final package", {"concerns": []},
            execution_profile=p)),
    ):
        sb = scratch(f"f22_{name}_")
        (sb / "base").mkdir()
        write(sb / pp.README_AUTHOR_INSTRUCTION_NAME, xml)
        high = fn(sb, "high")
        med = fn(sb, "medium")
        rules = sb / pp.PROFILE_RULES_REL
        check(f"F22 {name}: high prompt injects the binding author policy",
              "AI-777" in high and "EXECUTION PROFILE: medium" not in high)
        check(f"F22 {name}: medium prompt states the profile and pages rules",
              med.startswith(pp.MEDIUM_PROFILE_CONTRACT[:40])
              and rules.is_file() and len(med) < len(high),
              f"high={len(high)} med={len(med)} rules={rules.is_file()}")
        check(f"F22 {name}: medium prompt still carries the author policy once",
              "AI-777" in med and med.count("=== AUTHOR INSTRUCTIONS (BINDING) ===") == 1)


def test_f23_setup_prompts_profile_and_author_policy():
    print("\n== F23: config-fill/add-venue/conform honor medium + author instructions ==")
    xml = ('<paper-refine-author-instruction version="1"><instructions>'
           '<instruction id="AI-888" scope="all"><text>binding setup rule</text>'
           '</instruction></instructions></paper-refine-author-instruction>')
    sb = scratch("f23_add_")
    write(sb / pp.README_AUTHOR_INSTRUCTION_NAME, xml)
    add_med = pp.add_venue_prompt("demo", sb / "store", want_download=False,
                                  sandbox=sb, execution_profile="medium")
    check("F23 add-venue medium prompt states the profile and pages rules",
          "EXECUTION PROFILE: medium" in add_med
          and (sb / pp.PROFILE_RULES_REL).is_file(),
          str(len(add_med)))
    check("F23 add-venue injects the author instruction block",
          "AI-888" in add_med)
    root = scratch("f23_conf_")
    ctx = SimpleNamespace(cfg={"execution_profile": "medium"},
                          root=root, pristine=root / "non-revised")
    sb2 = scratch("f23_conf_sb_")
    src = sb2 / "source"
    src.mkdir()
    write(src / "manuscript.md", "# T\n\ntext\n")
    write(src / pp.README_AUTHOR_INSTRUCTION_NAME, xml)
    conf_med = pp.apply_template_prompt(ctx, sb2, src, {},
                                        execution_profile="medium")
    check("F23 conform/template prompt honors medium and author policy",
          "EXECUTION PROFILE: medium" in conf_med
          and (sb2 / pp.PROFILE_RULES_REL).is_file()
          and "AI-888" in conf_med,
          str(len(conf_med)))
    # config-fill (venue inference) captured on its temp sandbox
    captured = {}

    def fake_execute(sb_, rec, cmd, timeout, *a, **k):
        captured["prompt"] = (Path(sb_) / "PROMPT.md").read_text(encoding="utf-8")
        captured["rules"] = (Path(sb_) / pp.PROFILE_RULES_REL).is_file()
        (Path(sb_) / "config").mkdir(exist_ok=True)
        write(Path(sb_) / "config" / "venue.json",
              {"venue": "generic", "journal": "", "confidence": "medium",
               "reason": "test"})
        return {"rc": 0, "error": None}

    old = pp._execute_attempt_in
    pp._execute_attempt_in = fake_execute
    try:
        src2 = scratch("f23_cf_src_")
        write(src2 / "manuscript.md", "# T\n\ntext\n")
        write(src2 / pp.README_AUTHOR_INSTRUCTION_NAME, xml)
        pp.infer_venue_selection(src2, ["stub"], timeout=10, write_audit="off",
                                 want_article_type=False, want_documents=False,
                                 auto_journal=False, execution_profile="medium")
    finally:
        pp._execute_attempt_in = old
    check("F23 config-fill prompt honors medium, pages rules and injects author policy",
          "EXECUTION PROFILE: medium" in captured.get("prompt", "")
          and captured.get("rules") is True
          and "AI-888" in captured.get("prompt", ""),
          str((captured.get("rules"), captured.get("prompt", "")[:80])))


# ------------------------------------------------------------------ F24
def _docx_with_deleted_tables() -> bytes:
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    body = (
        '<w:p><w:r><w:t>Abstract</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>alpha beta gamma</w:t></w:r></w:p>'
        '<w:tbl><w:tr><w:trPr><w:del w:id="1" w:author="A"/></w:trPr>'
        '<w:tc><w:tcPr/><w:p><w:r><w:t>one two three four</w:t></w:r></w:p></w:tc></w:tr>'
        '<w:tr><w:tc><w:tcPr/><w:p><w:r><w:t>kept cell</w:t></w:r></w:p></w:tc></w:tr>'
        '</w:tbl>'
        '<w:p><w:r><w:t>Introduction</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>main text here</w:t></w:r></w:p>')
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           f'<w:document {ns}><w:body>{body}</w:body></w:document>')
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
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", doc)
    return bio.getvalue()


def test_f24_deleted_table_rows_parity():
    print("\n== F24: pipeline and skill DOCX counters skip deleted table rows/cells ==")
    tmp = scratch("f24_")
    p = tmp / "ms.docx"
    p.write_bytes(_docx_with_deleted_tables())
    paras = pp._docx_paragraphs(p, include_tables=True)
    texts = [t for _style, t in paras] if paras and isinstance(paras[0], tuple) else list(paras)
    skill_text = cw.docx_paragraph_text(p, include_tables=True) or ""
    skill_paras = [t for t in skill_text.splitlines() if t.strip()]
    check("F24 deleted table-row text is not in pipeline paragraphs",
          "one two three four" not in " ".join(str(t) for t in texts)
          and "one two three four" not in " ".join(skill_paras),
          str((texts, skill_paras)))
    check("F24 the two readers agree on the visible paragraphs",
          [t for t in texts if str(t).strip()] == skill_paras or
          all(str(t).strip() in skill_paras for t in texts if str(t).strip()),
          str((texts, skill_paras)))


# ------------------------------------------------------------------ F26/F29
def test_f26_f29_docs():
    print("\n== F26/F29: ranking docstring and stage map match implementation ==")
    top = (WS / "paper_refine_pipeline.py").read_text(encoding="utf-8")
    check("F26 module docstring documents the current burden weights and IQR order",
          "weighted 100/10/1" not in top
          and "#critical + (1/4+eps)*#major + (1/16+eps)*#minor" in top
          and "IQR ascending" in top
          and "IQR desc" not in top)
    html = (WS / "docs" / "agent-stages.html").read_text(encoding="utf-8")
    line_a = next((l for l in html.splitlines() if "Champion audit</strong>" in l), "")
    line_r = next((l for l in html.splitlines() if "Champion repair</strong>" in l), "")
    check("F29 champion audit is documented as the write-quality audit+repair+verification chain",
          "WRITE-ONLY" in line_a and "bounded repair" in line_a
          and "verification" in line_a and "Writes an evidenced plan only" not in line_a,
          line_a[:220])
    check("F29 champion repair is documented as a published-version record, not a writer session",
          "no LLM session" in line_r and "PUBLISHED RECORD" in line_r,
          line_r[:220])


# ------------------------------------------------------------------ F30/F31/F32
def test_f30_f31_f32_path_and_lock_safety():
    print("\n== F30/F31/F32: malformed lock and symlink writers ==")
    root = scratch("f30_")
    write(root / pp.LOCK_FILE, {"pid": True, "what": "x"})
    check("F30 a boolean pid lock is treated as stale",
          pp._root_lock_holder(root) is None)
    tmp = scratch("f31_")
    target = tmp / "outside.log"
    write(target, "ORIGINAL|")
    link = tmp / "run.log"
    link.symlink_to(target)
    stream = pp.RunLogStream(io.StringIO(), link)
    stream.write("APPENDED|")
    stream.close()
    check("F31 RunLogStream never appends through a symlink",
          target.read_text(encoding="utf-8") == "ORIGINAL|",
          target.read_text(encoding="utf-8"))
    # F32: the superseded fallback report must not be written through a symlink
    root2 = scratch("f32_")
    fallback = scratch("f32_fb_")
    outside = scratch("f32_out_") / "outside.md"
    write(outside, "Status: **in_progress**\nORIGINAL\n")
    old_env = os.environ.get("PAPER_RECOVERY_FALLBACK_DIR")
    os.environ["PAPER_RECOVERY_FALLBACK_DIR"] = str(fallback)
    try:
        rec = pp.PaperRecovery(root2, fail_tier="critical", command="run",
                               run_id="paper-f32", persist=True)
        rec.start()
        fb_report = rec.fallback_dir / pp.RECOVERY_REPORT_FILENAME
        if fb_report.exists() or fb_report.is_symlink():
            fb_report.unlink()
        fb_report.symlink_to(outside)
        write(root2 / "state.json", {"version": pp.STATE_VERSION, "runs": {}})
        rec.bind_root()
        check("F32 fallback report finalization does not follow its symlink",
              outside.read_text(encoding="utf-8")
              == "Status: **in_progress**\nORIGINAL\n",
              outside.read_text(encoding="utf-8"))
    finally:
        if old_env is None:
            os.environ.pop("PAPER_RECOVERY_FALLBACK_DIR", None)
        else:
            os.environ["PAPER_RECOVERY_FALLBACK_DIR"] = old_env


# ------------------------------------------------------------------ F34/F35/F37/F38
def test_f34_f35_f37_f38_boolean_counts():
    print("\n== F34/F35/F37/F38: boolean counters rejected ==")
    counts = pp._evidence_counts({"numbers": {"rows": True},
                                  "format": {"rows": 3}})
    check("F34 _evidence_counts rejects a boolean evidence count",
          counts.get("numbers") == 0 and counts.get("format_rows") == 3,
          str(counts))
    errs, warns = [], []
    rec = {"id": "r1_audit", "kind": "audit", "round": 1, "sandbox": "runs/r1_audit"}
    with contextlib.suppress(Exception):
        pp._marker_checks(rec, {"stage": "audit", "status": "complete",
                                "summary": None, "findings_total": True,
                                "confirmed": False}, "audit", errs, warns)
    check("F35 a marker with boolean flat counters is not accepted as a summary",
          not isinstance(rec.get("summary"), dict)
          or not any(isinstance(v, bool) for v in rec["summary"].values()),
          str(rec.get("summary")))
    decision = {
        "version": "3.12.0", "generated": "now", "pipeline_root": "/tmp/x",
        "rounds": [],
        "readiness": {"submission_ready": False, "blocking_findings": True,
                      "advisory_findings": True,
                      "findings": [{"rule": "R-1"}, {"rule": "R-2", "advisory": True}]},
        "certification": {"blockers": [], "integrity": "verified",
                          "certified": True, "exit_code": 0},
    }
    check("F37 decision_record_problems rejects boolean readiness counts",
          any("blocking_findings" in p or "advisory_findings" in p
              for p in pp.decision_record_problems(decision)),
          str(pp.decision_record_problems(decision)))
    manifest = {
        "schema": 1,
        "readiness": {"submission_ready": False, "blocking_findings": True},
        "decision": {"blockers": True, "certification_blockers": False,
                     "readiness_blocking_findings": True},
    }
    check("F38 manifest_record_problems rejects boolean blocker/readiness counts",
          bool(pp.manifest_record_problems(manifest)),
          str(pp.manifest_record_problems(manifest)))


# ------------------------------------------------------------------ F39/F40/F41
def test_f39_f40_f41_malformed_state_containers():
    print("\n== F39/F40/F41: malformed state containers are repaired, not crashed ==")
    for bad in (None, [], "x", {}):
        st = {"journal": bad}
        j = pp.state_container(st, "journal", dict)
        j["ok"] = True
        check(f"F39 journal container {type(bad).__name__} normalized",
              isinstance(st["journal"], dict) and st["journal"]["ok"] is True)
        st2 = {"round_run_plans": [] if bad == [] else bad}
        plans = pp.state_container(st2, "round_run_plans", dict)
        plans["1"] = []
        check(f"F40 round_run_plans container {type(bad).__name__} normalized",
              isinstance(st2["round_run_plans"], dict))
        st3 = {"guideline_gate_overrides": bad}
        bucket = pp.state_container(st3, "guideline_gate_overrides", list)
        bucket.append({"t": 1})
        check(f"F41 guideline overrides {type(bad).__name__} normalized",
              isinstance(st3["guideline_gate_overrides"], list))
        if not isinstance(bad, dict):
            rep = (st.get("state_container_repairs") or [{}])[-1]
            check(f"R01 journal repair records previous_type {type(bad).__name__}",
                  rep.get("previous_type") == type(bad).__name__, str(rep))
    # actual F41 recording site
    ctx = SimpleNamespace(state={"guideline_gate_overrides": None})
    pp._record_applied_guideline(ctx, [{"item": "x", "target": "F-1",
                                        "line": 2, "action": "ignore"}])
    check("F41 _record_applied_guideline records on a repaired list",
          isinstance(ctx.state.get("guideline_gate_overrides"), list)
          and len(ctx.state["guideline_gate_overrides"]) == 1,
          str(ctx.state.get("guideline_gate_overrides")))
    p07 = (WS / "paper_pipeline_parts" / "p07_stage_quality_journal.py").read_text(encoding="utf-8")
    p08 = (WS / "paper_pipeline_parts" / "p08_selection_driver.py").read_text(encoding="utf-8")
    p28 = (WS / "paper_pipeline_parts" / "p28_guideline.py").read_text(encoding="utf-8")
    check("F39 both journal publication sites use the normalizer",
          p07.count('state_container(ctx.state, "journal", dict)') == 2)
    check("F40 round plan persistence uses the normalizer",
          'state_container(ctx.state, "round_run_plans", dict)' in p08)
    check("F41 both override sites use the normalizer",
          p28.count('state_container(state, "guideline_gate_overrides", list)') == 2)


# ------------------------------------------------------------------ F42/F43/F44
def test_f42_f43_f44_unreadable_walk_gaps():
    print("\n== F42/F43/F44: unreadable directories are surfaced, not hidden ==")
    sb = scratch("f42_")
    write(sb / "rewritten" / "ok.json", {"ok": True})
    hidden = sb / "rewritten" / "hidden"
    hidden.mkdir()
    write(hidden / "bad.json", "{bad")
    os.chmod(hidden, 0o000)
    ctx = SimpleNamespace(sandbox_of=lambda rec: sb)
    sig = pp.structured_output_signature(ctx, {"id": "r1_wstruct1", "kind": "rewrite",
                                               "round": 1})
    check("F42 structured_output_signature records the unreadable-directory gap",
          any(isinstance(row[0], str) and row[0].startswith("<unreadable-dir>:")
              for row in sig), str(sig))
    write(sb / pp.MARKER_FILE, {"stage": "rewrite", "run_id": "r1_wstruct1", "round": 1,
                                "status": "complete"})
    try:
        ok, errs, _warns = pp.sandbox_selfcheck(sb, "rewrite", "r1_wstruct1", 1)
        check("F42 selfcheck reports an unreadable directory as an error",
              any("unreadable directory" in e for e in errs), str(errs))
    except Exception as exc:                                      # noqa: BLE001
        check("F42 selfcheck reports an unreadable directory as an error", False,
              f"{type(exc).__name__}: {exc}")
    tex = scratch("f43_")
    write(tex / "hidden" / "main.tex",
          "\\documentclass{article}\\begin{document}x\\end{document}\n")
    os.chmod(tex / "hidden", 0o000)
    gaps = []
    pp.latex_root_documents(tex, gaps=gaps)
    check("F43 latex_root_documents records the unreadable directory gap",
          bool(gaps), str(gaps))
    pub = scratch("f44_")
    write(pub / "sub" / "file-1.txt", "x\n")
    os.chmod(pub / "sub", 0o000)
    res = pp._increment_final_clean_counters(pub)
    check("F44 publication counter records the unreadable directory gap",
          bool(res.get("unreadable_gaps")), str(res))


# ------------------------------------------------------------------ F45
def test_f45_import_options_preserved():
    print("\n== F45: LaTeX import/subimport rewrite preserves star and options ==")
    fmap = {"sec/main.tex": "d01/f0001.tex"}
    out = pp._rewrite_view_references(r"\import*{sec/}{main}", "x.tex", "x.tex", fmap)
    check("F45 \\import* keeps the star", r"\import*{d01/}{f0001}" in out, out)
    out2 = pp._rewrite_view_references(r"\subimport[opts]{sec/}{main}", "x.tex",
                                       "x.tex", fmap)
    check("F45 \\subimport keeps its optional argument",
          r"\subimport[opts]{d01/}{f0001}" in out2, out2)


def main() -> int:
    tests = [
        test_f01_reexec_root_frozen_driver,
        test_f02_date_counter,
        test_f03_path_remap_in_delivery,
        test_f04_withheld_reason_normalized,
        test_f05_f06_reporting_hygiene,
        test_f07_open_item_counts,
        test_f09_verify_warning_kinds,
        test_f13_champion_repair_digest,
        test_f17_stale_terminal_advisory_kinds,
        test_f19_f20_author_instruction_xml,
        test_f22_journal_prompts_profile_and_author_policy,
        test_f23_setup_prompts_profile_and_author_policy,
        test_f24_deleted_table_rows_parity,
        test_f26_f29_docs,
        test_f30_f31_f32_path_and_lock_safety,
        test_f34_f35_f37_f38_boolean_counts,
        test_f39_f40_f41_malformed_state_containers,
        test_f42_f43_f44_unreadable_walk_gaps,
        test_f45_import_options_preserved,
    ]
    try:
        for fn in tests:
            try:
                fn()
            except Exception as exc:                              # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{fn.__name__} completed without exception", False,
                      f"{type(exc).__name__}: {exc}")
    finally:
        cleanup()
    print()
    if FAILS:
        print(f"{len(FAILS)} CHECK(S) FAILED:")
        for f in FAILS:
            print("  - " + f)
        return 1
    print("FIX-BUGS 20261225 WAVE1 PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
