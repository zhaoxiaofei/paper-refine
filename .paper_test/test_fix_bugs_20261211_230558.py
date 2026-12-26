#!/usr/bin/env python3
"""Fix-bugs regressions for run 20261211-230558 (wave 1).

Run:  python3 .paper_test/test_fix_bugs_20261211_230558.py

Every check pins one candidate re-validated on this tree. The setup checks use
the real CLI; the helper checks import the real loader and use hermetic fixtures
under this suite's TMPDIR.
"""
from __future__ import annotations

import collections
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import types
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("fix_20261211_230558",
                                              WS / "paper_refine_pipeline.py")
pp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pp
spec.loader.exec_module(pp)

FAILS: list[str] = []
TMPDIRS: list[Path] = []


def check(name: str, cond, detail="") -> None:
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


def write(root: Path, rel: str, text: str = "x") -> Path:
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def cli(*args, timeout=300):
    return subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), *args],
                          capture_output=True, text=True, timeout=timeout)


def _cache_meta(where="review", corpus="c" * 64):
    return {"version": pp.EVIDENCE_CACHE_VERSION, "where": where,
            "corpus": corpus, "built_at": pp.utcnow(), "lookup": "off"}


# ------------------------------------------------------------------ F02
def test_cli_starts() -> None:
    print("\n== F02: the bundle starts after the missing pausetime import is removed ==")
    r = cli("--help")
    check("F02 the CLI starts (a missing agent_common.pausetime no longer aborts every command)",
          r.returncode == 0 and "usage:" in (r.stdout + r.stderr).lower(),
          (r.stdout + r.stderr)[-200:])


# ------------------------------------------------------------------ F04
def test_cache_publish_clean_build() -> None:
    print("\n== F04: a reused sandbox's disposed tables are never published ==")
    tmp = scratch("fb_f04_")
    ctx = types.SimpleNamespace(cfg={}, state={}, root=tmp)
    work, art = tmp / "work", tmp / "art"
    work.mkdir()
    art.mkdir()
    write(art, "M18_caption_words.md",
          "| document | caption | words | disposition |\n|---|---|---|---|\n"
          "| d | FIG | 1 | OK - agent verdict |\n")
    check("F04 a sandbox carrying a seeded table is detected as REUSED",
          pp._evidence_cache_sandbox_clean(work, art) is False)
    sb = tmp / "sb"
    sb.mkdir()
    write(sb, "EVIDENCE_PACK.md", "# pack\n")
    target = tmp / "_cache" / "evidence" / "reused"
    pp._evidence_cache_publish(ctx, target, sb, work, art, "review", "d" * 64,
                               clean_build=False)
    check("F04 a cache MISS on a reused sandbox publishes NOTHING",
          not target.exists(),
          sorted(str(p.relative_to(target)) for p in target.rglob("*"))
          if target.exists() else "")

    # A fresh sandbox is still publishable. `_evidence_cache_sandbox_clean` is
    # sampled BEFORE seeding, so the detector sees empty dirs; the publish call
    # below simulates the post-seed bytes with clean_build=True.
    work_fresh, art_fresh = tmp / "work_fresh", tmp / "art_fresh"
    work_fresh.mkdir()
    art_fresh.mkdir()
    check("F04 an unseeded sandbox is detected as CLEAN",
          pp._evidence_cache_sandbox_clean(work_fresh, art_fresh) is True)
    work2, art2 = tmp / "work2", tmp / "art2"
    work2.mkdir()
    art2.mkdir()
    write(work2, "CODE_SCANS.json", "{}")
    write(art2, "M18_caption_words.md", "row")
    target2 = tmp / "_cache" / "evidence" / "fresh"
    write(sb, "EVIDENCE_PACK.md", "# pack\n")
    pp._evidence_cache_publish(ctx, target2, sb, work2, art2, "review", "d" * 64,
                               clean_build=True)
    check("F04 a clean build still publishes",
          (target2 / "artifacts" / "M18_caption_words.md").is_file())


# ------------------------------------------------------------------ F05
def test_cache_requires_members() -> None:
    print("\n== F05: an empty artifacts/ cache entry is not a hit ==")
    tmp = scratch("fb_f05_")
    corpus = tmp / "corpus"
    write(corpus, "main.md", "x")
    ctx = types.SimpleNamespace(cfg={}, state={}, root=tmp)
    cache = tmp / "_cache" / "evidence" / "empty"
    write(cache, "CACHE.json", json.dumps(_cache_meta()))
    write(cache, "work/CODE_SCANS.json", json.dumps({"format": {}}))
    write(cache, "work/FORMAT_SCAN.json", "{}")
    write(cache, "work/EVIDENCE_PACK.md", "# pack\n")
    write(cache, "EVIDENCE_PACK.md", "# pack\n")
    (cache / "artifacts").mkdir(parents=True)
    work = tmp / "work"
    art = tmp / "art"
    art.mkdir()
    restored = pp._evidence_cache_restore(ctx, cache, tmp / "sb", work, art, corpus,
                                          "review", "c" * 64)
    check("F05 a review entry with an empty artifacts/ is rejected",
          restored is None, str(restored)[:120])

    # A complete entry is still a hit (no over-rejection).
    complete = tmp / "_cache" / "evidence" / "complete"
    write(complete, "CACHE.json", json.dumps(_cache_meta()))
    write(complete, "work/CODE_SCANS.json",
          json.dumps({"format": {}, "corpus": str(corpus), "label": "old:review"}))
    write(complete, "work/FORMAT_SCAN.json", "{}")
    write(complete, "work/EVIDENCE_PACK.md", "# pack\n")
    write(complete, "work/SEED_PINS.json", "{}")
    write(complete, "EVIDENCE_PACK.md", "# Code-side evidence pack (old)\n\n"
                                        f"Corpus: `{corpus}`  |  old\n")
    for name in pp.EVIDENCE_CACHE_REQUIRED_ARTIFACTS:
        write(complete, f"artifacts/{name}", "seed\n")
    got = pp._evidence_cache_restore(ctx, complete, tmp / "sb2", tmp / "work2",
                                     tmp / "art2", corpus, "review", "c" * 64)
    check("F05 a complete cache entry is still restored",
          isinstance(got, dict), str(got)[:120])


# ------------------------------------------------------------------ F06
def test_seed_pins_malformed() -> None:
    print("\n== F06: a malformed SEED_PINS.json degrades the preview, never crashes ==")
    tmp = scratch("fb_f06_")
    sb = tmp / "sb"
    pins = sb / pp.GUIDED_REVIEW_DIR / "work" / pp.SEED_PINS_FILE
    pins.parent.mkdir(parents=True)
    pins.write_text(json.dumps({"a.md": [{"count": 1e999, "columns": ["a"],
                                          "rows": [["x"]]}]}), encoding="utf-8")
    try:
        got_pins, counts = pp._sandbox_seed_pins(sb)
        crash = None
    except Exception as exc:                                        # noqa: BLE001
        got_pins, counts, crash = None, None, f"{type(exc).__name__}: {exc}"
    check("F06 an infinite count does not crash the pre-flight",
          crash is None, crash)

    pins.write_text(json.dumps({"a.md": [{"count": 1, "columns": ["a"],
                                          "rows": [1]}]}), encoding="utf-8")
    try:
        got_pins, counts = pp._sandbox_seed_pins(sb)
        problems = pp.seeded_identity_problems([], (got_pins or {}).get("a.md") or [])
        crash = None
    except Exception as exc:                                        # noqa: BLE001
        got_pins, problems, crash = None, None, f"{type(exc).__name__}: {exc}"
    check("F06 a scalar row is reported as a degraded preview, not a TypeError",
          crash is None and bool(problems), crash or str(problems)[:160])


# ------------------------------------------------------------------ F07
def test_partial_root_refused() -> None:
    print("\n== F07: a partial pipeline root is refused as --source ==")
    tmp = scratch("fb_f07_")
    src = tmp / "src"
    (src / "runs").mkdir(parents=True)
    (src / "reports").mkdir()
    write(src, "submit-main.md", "# Manuscript\n")
    write(src, "runs/x.txt", "transcript\n")
    write(src, "reports/y.txt", "report\n")
    root = tmp / "root"
    r = cli("setup", "--source", str(src), "--root", str(root),
            "--rounds", "1", "--venue", "generic")
    out = r.stdout + r.stderr
    check("F07 setup refuses a runs/+reports/ root and creates no root",
          r.returncode != 0 and "registry" in out and not root.exists(), out[-300:])


# ------------------------------------------------------------------ F09
def test_legacy_feedback_link() -> None:
    print("\n== F09: a valid legacy feedback symlink is materialized and migrated ==")
    tmp = scratch("fb_f09_")
    owner = tmp / "owner"
    write(owner, "state.json", "{}")
    write(owner, "non-revised/human_review_feedback/review.txt", "reviewer\n")
    src = tmp / "src"
    src.mkdir()
    write(src, "submit-main.md", "# Manuscript\n")
    (src / "human_review_feedback").symlink_to(
        owner / "non-revised" / "human_review_feedback", target_is_directory=True)
    root = tmp / "root"
    r = cli("setup", "--source", str(src), "--root", str(root),
            "--rounds", "1", "--venue", "generic")
    out = r.stdout + r.stderr
    found = root / "non-revised" / "human-review-feedback" / "review.txt"
    check("F09 the legacy link's evidence reaches the canonical area",
          r.returncode == 0 and found.is_file(), out[-300:])


# ------------------------------------------------------------------ F10
def test_legacy_regular_file_refused() -> None:
    print("\n== F10: a regular file at a legacy area name is refused ==")
    tmp = scratch("fb_f10_")
    for name in ("raw_data", "human_review_feedback", "llm_review_feedback"):
        src = tmp / f"src-{name}"
        src.mkdir()
        write(src, "submit-main.md", "# Manuscript\n")
        write(src, name, "ambiguous evidence\n")
        root = tmp / f"root-{name}"
        r = cli("setup", "--source", str(src), "--root", str(root),
                "--rounds", "1", "--venue", "generic")
        out = r.stdout + r.stderr
        check(f"F10 setup refuses a regular file named {name}",
              r.returncode != 0 and not root.exists(), out[-220:])


# ------------------------------------------------------------------ F11
def test_prerepair_symlink() -> None:
    print("\n== F11: a symlinked revised_prerepair/ is tampered, not a baseline ==")
    tmp = scratch("fb_f11_")
    sb = tmp / "sb"
    sb.mkdir()
    outside = tmp / "outside"
    write(outside, "outside.txt", "outside\n")
    (sb / "revised_prerepair").symlink_to(outside, target_is_directory=True)
    rec = {"kind": "revision_repair"}
    warns, errs = [], []
    got = pp.stage_baseline_dir(rec, sb, sb / "base", warns, errs)
    check("F11 the outside symlink is not used as the repair baseline",
          got == sb / "base" and rec.get("evidence_baseline") == "input",
          str(got))
    check("F11 the tampered baseline is a repair error",
          any("symlink" in e for e in errs), str(errs))


# ------------------------------------------------------------------ F13
def test_m30_unit_pin() -> None:
    print("\n== F13: the M30 identity pin covers the seeded unit cell ==")
    ev = {"hierarchy": {"rows": [{"document": "d", "kind": "K", "number": "5",
                                 "unit": "mg", "sentence": "the dose"}]}}
    pins = pp._ev_seeded_pins(ev)["artifacts/M30_hierarchy_reconciliation.md"]
    table_a = next(p for p in pins if str(p.get("label") or "").startswith("A."))
    check("F13 the M30 A pin includes the unit column",
          "unit" in table_a["columns"], table_a["columns"])
    check("F13 the M30 A identity includes the unit value",
          "mg" in table_a["rows"][0], table_a["rows"][0])
    text = ("| document | kind | number | unit | sentence |\n"
            "|---|---|---|---|---|\n"
            "| d | K | 5 | g | the dose |\n")
    blocks = pp._markdown_blocks_from_text(text)
    problems = pp.seeded_identity_problems(blocks, [table_a])
    check("F13 editing the unit is caught by the seeded-row gate",
          bool(problems), str(problems)[:160])


# ------------------------------------------------------------------ F14
def test_explicit_audit_precedence() -> None:
    print("\n== F14: a recorded explicit audit backend outranks judge heuristics ==")
    args = types.SimpleNamespace(no_defect_triage=False, defect_triage_cmd=None,
                                 defect_triage=None)
    recorded = {"cmd": ["/tmp/audit.py"], "source": "defect-triage-cmd"}
    cmd, src = pp.resolve_defect_triage_cmd(
        args, ["dsh", "--profile", "headless", "--json", "-"], True, recorded)
    check("F14 a manual judge keeps the recorded explicit backend",
          cmd == ["/tmp/audit.py"] and src == "recorded", f"{cmd} / {src}")
    cmd, src = pp.resolve_defect_triage_cmd(args, ["my-custom"], False, recorded)
    check("F14 a custom judge keeps the recorded explicit backend",
          cmd == ["/tmp/audit.py"] and src == "recorded", f"{cmd} / {src}")


# ------------------------------------------------------------------ F16
def test_decide_records_audit() -> None:
    print("\n== F16: decide persists the resolved audit backend ==")
    saved = []
    ctx = types.SimpleNamespace(state={}, save_state=lambda: saved.append(True))
    rec = pp.record_defect_triage_choice(ctx, ["/tmp/audit.py"], "defect-triage-cmd")
    check("F16 the helper records cmd/source and saves state",
          ctx.state.get("defect_triage", {}).get("cmd") == ["/tmp/audit.py"]
          and ctx.state["defect_triage"].get("source") == "defect-triage-cmd"
          and rec is ctx.state["defect_triage"] and saved == [True],
          str(ctx.state.get("defect_triage")))
    p12 = (WS / "paper_pipeline_parts" / "p12_conflicts_decide.py").read_text(
        encoding="utf-8")
    check("F16 decide calls the recorder next to resolve_defect_triage_cmd",
          "record_defect_triage_choice(ctx, _dcmd, _dsrc)" in p12)
    # R01: the backend must survive a SECOND decide.  resolve reports the
    # read-back label "recorded"; persisting that label would erase the
    # operator's explicit source and the next decide would re-derive it.
    args = types.SimpleNamespace(no_defect_triage=False, defect_triage_cmd=None,
                                 defect_triage=None)
    ctx = types.SimpleNamespace(
        state={"defect_triage": {"cmd": ["/tmp/audit.py"],
                                "source": "defect-triage-cmd",
                                "recorded": "t0"}},
        save_state=lambda: None)
    cmd, src = pp.resolve_defect_triage_cmd(args, ["my-custom"], False,
                                           ctx.state["defect_triage"])
    check("R01 decide#1 reuses the run-recorded explicit backend",
          cmd == ["/tmp/audit.py"] and src == "recorded", f"{cmd} / {src}")
    pp.record_defect_triage_choice(ctx, cmd, src)
    check("R01 decide#1 keeps the explicit source in state",
          ctx.state["defect_triage"].get("source") == "defect-triage-cmd",
          str(ctx.state.get("defect_triage")))
    cmd, src = pp.resolve_defect_triage_cmd(args, ["my-custom"], False,
                                           ctx.state.get("defect_triage") or {})
    check("R01 decide#2 still returns the explicit backend",
          cmd == ["/tmp/audit.py"] and src == "recorded", f"{cmd} / {src}")
    setup = (WS / "paper_pipeline_parts" / "p09_setup.py").read_text(
        encoding="utf-8")
    check("R01 run records through the same canonicalizer",
          "defect_triage_record(" in setup)


# ------------------------------------------------------------------ F17
def test_lone_judge_binary() -> None:
    print("\n== F17: a lone judge binary is not a replayable backend ==")
    check("F17 same_backend_cmd rejects a bare `dsh`",
          pp.same_backend_cmd(["dsh"]) is None)
    args = types.SimpleNamespace(no_defect_triage=False, defect_triage_cmd=None,
                                 defect_triage=None)
    cmd, src = pp.resolve_defect_triage_cmd(args, ["dsh"], False, {})
    check("F17 resolve_defect_triage_cmd does not return the lone binary",
          cmd != ["dsh"] and src != "same-as-judge", f"{cmd} / {src}")


# ------------------------------------------------------------------ F18
def test_adapter_login_probe() -> None:
    print("\n== F18: the codex login probe sees the paper_model_agent route ==")
    calls = []

    def fake_run(argv, **kwargs):
        calls.append([str(x) for x in argv])
        return types.SimpleNamespace(returncode=1, stdout="Not logged in\n", stderr="")

    real = pp.subprocess.run
    pp.subprocess.run = fake_run
    try:
        problem = pp._agent_backend_problem(
            [str(WS / "paper_model_agent.py"), "--harness", "gpt-codex",
             "--model", "deepseek-flash"], timeout=5)
    finally:
        pp.subprocess.run = real
    check("F18 a gpt-codex adapter is probed through `codex login status`",
          calls and calls[0][:2] == ["codex", "login"], str(calls)[:120])
    check("F18 a logged-out codex behind the adapter is refused",
          "NOT logged in" in problem, problem)
    calls.clear()
    pp.subprocess.run = fake_run
    try:
        quiet = pp._agent_backend_problem(
            [str(WS / "paper_model_agent.py"), "--harness", "dsh"], timeout=5)
    finally:
        pp.subprocess.run = real
    check("F18 a non-codex adapter is not probed", quiet == "" and not calls, quiet)


# ------------------------------------------------------------------ F19
def test_parser_docstring() -> None:
    print("\n== F19: the markdown parser documents the tolerated blank line ==")
    doc = (pp.parse_markdown_blocks.__doc__ or "").lower()
    check("F19 the docstring names the blank-line rule and blank_splits",
          "blank" in doc and "blank_splits" in doc, doc[:120])


# ------------------------------------------------------------------ F21
def test_split_table_hint() -> None:
    print("\n== F21: a data row read as a HEADER emits the split-table hint ==")
    cols = ["document", "kind", "number"]
    blocks = [{"header": ["fmt-b", "p2", "e2"], "rows": [], "widths": [],
               "appended": 0, "ragged": 0, "blank_splits": 0}]
    hints = pp._identity_hints([("fmt-b", "p2", "e2")], cols,
                               collections.Counter({("fmt-b", "p2", "e2"): 1}),
                               collections.Counter(), blocks)
    check("F21 the hint names the single-data-row-as-HEADER mechanism",
          any("HEADER" in h for h in hints), str(hints)[:200])


# ------------------------------------------------------------------ F22 / F23
def test_readme() -> None:
    print("\n== F22/F23: README matches the CLI default and the pristine spelling ==")
    text = (WS / "README.md").read_text(encoding="utf-8")
    check("F22 README says --agent defaults to dsh",
          "default name `dsh`" in text and "one dsh session" in text)
    check("F22 README no longer calls the default a codex session",
          "default name `codex`" not in text and "one codex session" not in text)
    check("F23 README no longer says canonical non-revised/ is refused",
          "`non-revised/` and `raw_figs/` are refused" not in text)
    check("F23 README names the legacy non_revised/ spelling as resolved",
          "`non_revised/` is still RESOLVED" in text)


# ------------------------------------------------------------------ F27
def test_failed_rollback_fails_closed() -> None:
    print("\n== F27: a failed rollback of the feedback rename refuses the command ==")
    tmp = scratch("fb_f27_")
    pristine = tmp / "root" / "non-revised"
    write(pristine, "human-review-feedback/x", "canonical\n")
    write(pristine, "human_review_feedback/y", "legacy\n")

    class Ctx:
        def __init__(self):
            self.pristine = pristine
            self.state = {"original_digest": "old", "original_content_fingerprint": "old",
                          "runs": {}, "template_stage": None}

        def save_state(self):
            raise OSError("disk full")

    ctx = Ctx()
    info = {"migrated": [("human_review_feedback", "human-review-feedback")],
            "bases": ["non-revised"],
            "renamed": [(pristine, "human_review_feedback", "human-review-feedback")],
            "inputs_before": {}}
    real = pp.migrate_legacy_feedback_areas
    pp.migrate_legacy_feedback_areas = lambda *_a, **_k: info
    try:
        raised = None
        try:
            pp.ensure_root_layout_for_command(ctx, "run")
        except SystemExit as exc:
            raised = exc
    finally:
        pp.migrate_legacy_feedback_areas = real
    check("F27 a half-migrated root raises instead of continuing",
          raised is not None, "returned normally")


def main() -> int:
    test_cli_starts()
    test_cache_publish_clean_build()
    test_cache_requires_members()
    test_seed_pins_malformed()
    test_partial_root_refused()
    test_legacy_feedback_link()
    test_legacy_regular_file_refused()
    test_prerepair_symlink()
    test_m30_unit_pin()
    test_explicit_audit_precedence()
    test_decide_records_audit()
    test_lone_judge_binary()
    test_adapter_login_probe()
    test_parser_docstring()
    test_split_table_hint()
    test_readme()
    test_failed_rollback_fails_closed()
    print(f"\n{'FAILED: ' + str(len(FAILS)) if FAILS else 'OK: all checks passed'}")
    for name in FAILS:
        print(f"  - {name}")
    for tmp in TMPDIRS:
        try:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)
        except OSError:
            pass
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
