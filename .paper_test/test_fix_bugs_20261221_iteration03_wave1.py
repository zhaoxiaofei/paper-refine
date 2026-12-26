#!/usr/bin/env python3
"""Regression checks for the 2026-12-21 fix-bugs iteration-03 wave 1.

Covers all 25 verified candidates F01 F03 F04 F05 F06 F07 F08 F09 F10 F11
F12 F13 F14 F16 F17 F18 F19 F20 F22 F23 F24 F25 F31 F32 F34.

Run:  python3 .paper_test/test_fix_bugs_20261221_iteration03_wave1.py
"""
from __future__ import annotations

import contextlib
import gzip
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

WS = Path(__file__).resolve().parent.parent
PIPELINE = WS / "paper_refine_pipeline.py"
sys.path.insert(0, str(WS / "agent-common"))
sys.path.insert(0, str(WS))
spec = importlib.util.spec_from_file_location("fb1221i3w1", PIPELINE)
pp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pp
spec.loader.exec_module(pp)

FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix="fb1221_"):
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


def cli(*args, timeout=180):
    return subprocess.run([sys.executable, str(PIPELINE), *args],
                          capture_output=True, text=True, timeout=timeout)


# ------------------------------------------------------------------- F01
def test_f01_snapshot_counting_authority():
    print("\n== F01: recorded snapshot's explicit null counting is authoritative ==")
    tmp = scratch("f01_")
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
    old_cache = dict(pp._DISPLAY_RULE_INHERIT_CACHE)
    try:
        pp._DISPLAY_RULE_INHERIT_CACHE.clear()
        p1 = pp._snapshot_profile({"venue": "nbt", "venue_profile": snap},
                                  "nbt", root=root)
        brief = p1.with_article_type("brief-communication")
        brief_entry = next(e for e in brief.data["article_types"]
                           if e["id"] == "brief-communication")
        check("F01 an explicit null per-type counting is not replaced from the profile file",
              brief_entry.get("counting") is None, str(brief_entry.get("counting")))
        legacy = json.loads(json.dumps(snap))
        legacy.pop("counting", None)
        for entry in legacy["article_types"]:
            entry.pop("counting", None)
        pp._DISPLAY_RULE_INHERIT_CACHE.clear()
        p2 = pp._snapshot_profile({"venue": "nbt", "venue_profile": legacy},
                                  "nbt", root=root)
        brief2 = p2.with_article_type("brief-communication")
        brief2_entry = next(e for e in brief2.data["article_types"]
                            if e["id"] == "brief-communication")
        check("F01 a legacy snapshot missing the counting key still inherits it",
              bool(brief2_entry.get("counting")), str(brief2_entry.get("counting")))
        legacy_null = json.loads(json.dumps(snap))
        legacy_null.pop("style_limits", None)
        pp._DISPLAY_RULE_INHERIT_CACHE.clear()
        p3 = pp._snapshot_profile({"venue": "nbt", "venue_profile": legacy_null},
                                  "nbt", root=root)
        brief3 = p3.with_article_type("brief-communication")
        brief3_entry = next(e for e in brief3.data["article_types"]
                            if e["id"] == "brief-communication")
        check("F01 a legacy snapshot with explicit null per-type counting still inherits it",
              bool(brief3_entry.get("counting")), str(brief3_entry.get("counting")))
    finally:
        pp._DISPLAY_RULE_INHERIT_CACHE.clear()
        pp._DISPLAY_RULE_INHERIT_CACHE.update(old_cache)


# ------------------------------------------------------------------- F03
def test_f03_conform_remediation():
    print("\n== F03: stale-conform remediation is usable and archives prior out/ ==")
    tmp = scratch("f03_")
    root = tmp / "root"
    root.mkdir()
    ctx = SimpleNamespace(root=root, state={},
                          cfg={"venue": "generic"},
                          reports_dir=root / "reports")
    sb = root / "template_rewrite"
    write(sb / "out" / "accepted.txt", "accepted package\n")
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        try:
            pp.require_conform_context(ctx, sb, tmp / "pristine")
            raised = None
        except SystemExit as exc:
            raised = exc.code
    msg = err.getvalue()
    check("F03 stale-conform message requires --agent for the template-first rebuild",
          raised == 1 and "--agent" in msg and "_superseded" in msg,
          msg[-320:])
    aside = pp._archive_template_stage_out(ctx, sb)
    archived = list((root / "_superseded").glob("*/accepted.txt"))
    check("F03 prior template-stage out/ is archived instead of deleted",
          aside is not None and (sb / "out").exists() is False
          and len(archived) == 1, str(aside))


# --------------------------------------------------------------- F04/F09
def test_f04_f09_sync_code_provenance_and_idempotence():
    print("\n== F04/F09: sync-code compares managed venue files and refreshes provenance ==")
    tmp = scratch("f04_")
    src = tmp / "src"
    root = tmp / "root"
    for name in pp.PIPELINE_MODULE_FILES:
        write(src / name, "module\n")
        write(root / name, "module\n")
    for name in (pp.PIPELINE_ASSET_DIRS + pp.PIPELINE_VENUE_ASSET_DIRS
                 + pp.PIPELINE_SKILL_ASSET_DIRS):
        write(src / name / "main.txt", name + "\n")
        write(root / name / "main.txt", name + "\n")
    write(root / "venue_profiles" / "local.bak", "root-only backup\n")
    write(root / "state.json", "{}")
    record = {"ctx": None, "copy_calls": [], "manifest_calls": []}

    class FakeCtx:
        def __init__(self, root, **kw):
            self.root = Path(root)
            self.state = {}
            self.cfg = {}
            record["ctx"] = self

        def load(self, **kw):
            pass

        def save_state(self):
            pass

        @contextlib.contextmanager
        def lock(self, what):
            yield

    def fake_copy(srcbase, rootbase, names=()):
        record["copy_calls"].append(tuple(names))
        for name in names:
            shutil.copytree(Path(srcbase) / name, Path(rootbase) / name,
                            dirs_exist_ok=True)
        return list(names)

    def fake_manifest(rootbase, prefix="setup"):
        record["manifest_calls"].append((str(rootbase), prefix))

    saved = {k: getattr(pp, k) for k in
             ("__file__", "Ctx", "_missing_bundle_assets", "copy_asset_dirs",
              "_root_lock_holder", "_write_component_manifest",
              "_agent_common_identity")}
    pp.__file__ = str(src / "paper_refine_pipeline.py")
    pp.Ctx = FakeCtx
    pp._missing_bundle_assets = lambda s: []
    pp.copy_asset_dirs = fake_copy
    pp._root_lock_holder = lambda r: None
    pp._write_component_manifest = fake_manifest
    pp._agent_common_identity = lambda: {"name": "agent-common", "commit": "new"}
    try:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            pp.cmd_sync_code(SimpleNamespace(root=str(root), strict_venue=False))
            pp.cmd_sync_code(SimpleNamespace(root=str(root), strict_venue=False))
        text = out.getvalue()
        check("F04 a root-only venue_profiles backup does not trigger a recopy",
              not record["copy_calls"] and "venue_profiles/" in text
              and "copied: (nothing changed)" in text,
              f"copy={record['copy_calls']} out={text[-240:]}")
        check("F04 managed venue digest ignores root-only files",
              pp.asset_dir_digest(src, "venue_profiles")
              == pp.asset_dir_digest(root, "venue_profiles", managed_from=src)
              and pp.asset_dir_digest(src, "venue_profiles")
              != pp.asset_dir_digest(root, "venue_profiles"))
        check("F09 sync-code rewrites repo-commits.json and refreshes state.agent_common",
              bool(record["manifest_calls"])
              and all(p == "sync-code" for _r, p in record["manifest_calls"])
              and (record["ctx"].state.get("agent_common") or {}).get("commit") == "new",
              f"manifest={record['manifest_calls']} state={record['ctx'].state}")
    finally:
        for k, v in saved.items():
            setattr(pp, k, v)


# -------------------------------------------------------------------- F05
def test_f05_companion_bookkeeping():
    print("\n== F05: repair plan models companion bookkeeping files ==")
    tmp = scratch("f05_")
    pre, after = tmp / "pre", tmp / "after"
    write(pre / "doc.md", "Old claim.\n")
    write(after / "doc.md", "New claim.\n")
    write(pre / "CHANGELOG.md", "abstract 165 -> 165\n")
    write(after / "CHANGELOG.md", "abstract 165 -> 167\n")
    row = {"id": "AUD-1", "file": "doc.md", "location": "line 1",
           "wrong": "Old claim.", "correct": "New claim.", "basis": "doc.md line 1",
           "edit": "Restore the wording and update CHANGELOG.md line 1.",
           "evidence": "doc.md:1 quotes 'Old claim.'"}
    ledger = write(tmp / "LEDGER.json", json.dumps({"rows": [{
        "id": "AUD-1", "verdict": "confirmed",
        "reason": "doc.md:1 quotes 'Old claim.' and replaces it with 'New claim.'",
        "before": "Old claim.", "after": "New claim."}]}))
    try:
        pp._write_repair_check(pre, after, [row], ledger)
        ok = True
        detail = ""
    except Exception as exc:                                      # noqa: BLE001
        ok = False
        detail = f"{type(exc).__name__}: {exc}"
    check("F05 an edit naming a bookkeeping companion is allowed", ok, detail)
    audit = write(tmp / "AUDIT.json", json.dumps({"rows": [dict(
        row, companion_files=["CHANGELOG.md"])]}))
    plan = pp._write_plan(audit, pre)
    check("F05 companion_files on a plan row is accepted",
          len(plan) == 1 and plan[0].get("companion_files") == ["CHANGELOG.md"])
    bad = write(tmp / "AUDIT-bad.json", json.dumps({"rows": [dict(
        row, companion_files=["doc.md"])]}))
    try:
        pp._write_plan(bad, pre)
        rejected = False
    except ValueError:
        rejected = True
    check("F05 companion_files cannot repeat the row's own file", rejected)


# -------------------------------------------------------------------- R02
def test_r02_companion_with_own_rows():
    print("\n== R02: companion edits are allowed when the bookkeeping file has own rows ==")
    tmp = scratch("r02_")
    pre, after = tmp / "pre", tmp / "after"
    write(pre / "doc.md", "Old claim.\n")
    write(after / "doc.md", "New claim.\n")
    write(pre / "REWRITE_REPORT.md",
          "Own line: old count 1\nAbstract 165 -> 165\nM19 10,605\n")
    write(after / "REWRITE_REPORT.md",
          "Own line: new count 2\nAbstract 165 -> 167\nM19 10,607\n")
    own_row = {"id": "AUD-10", "file": "REWRITE_REPORT.md", "location": "line 1",
               "wrong": "Own line: old count 1", "correct": "Own line: new count 2",
               "basis": "REWRITE_REPORT.md:1", "edit": "Correct the own line.",
               "evidence": "REWRITE_REPORT.md:1 quotes 'old count 1'."}
    comp_row = {"id": "AUD-11", "file": "doc.md", "location": "line 1",
                "wrong": "Old claim.", "correct": "New claim.",
                "basis": "doc.md:1", "edit": "Update the wording and REWRITE_REPORT.md counts.",
                "evidence": "doc.md:1 quotes 'Old claim.'."}
    ledger = write(tmp / "LEDGER-R02.json", json.dumps({"rows": [
        {"id": "AUD-10", "verdict": "confirmed",
         "reason": "REWRITE_REPORT.md:1 quotes 'old count 1' and replaces it with 'new count 2'.",
         "before": "Own line: old count 1", "after": "Own line: new count 2"},
        {"id": "AUD-11", "verdict": "confirmed",
         "reason": "doc.md:1 quotes 'Old claim.' and replaces it with 'New claim.'.",
         "before": "Old claim.", "after": "New claim."}]}))
    try:
        pp._write_repair_check(pre, after, [own_row, comp_row], ledger)
        ok = True
        detail = ""
    except Exception as exc:                                      # noqa: BLE001
        ok = False
        detail = f"{type(exc).__name__}: {exc}"
    check("R02 a companion edit is accepted when the bookkeeping file has own rows",
          ok, detail)
    # A companion reference still cannot create or remove a file.
    (after / "CHANGELOG.md").write_text("created by companion\n")
    create_row = dict(comp_row, edit="Update CHANGELOG.md with the count.")
    ledger_create = write(tmp / "LEDGER-R02-create.json", json.dumps({"rows": [
        {"id": "AUD-10", "verdict": "confirmed",
         "reason": "REWRITE_REPORT.md:1 quotes 'old count 1' and replaces it with 'new count 2'.",
         "before": "Own line: old count 1", "after": "Own line: new count 2"},
        {"id": "AUD-11", "verdict": "confirmed",
         "reason": "doc.md:1 quotes 'Old claim.' and replaces it with 'New claim.'.",
         "before": "Old claim.", "after": "New claim."}]}))
    try:
        pp._write_repair_check(pre, after, [own_row, create_row], ledger_create)
        rejected = False
    except ValueError:
        rejected = True
    check("R02 a companion reference cannot create a new file", rejected)


# -------------------------------------------------------------------- R05
def test_r05_archive_invalidates_stage_record():
    print("\n== R05: archiving the recorded out/ invalidates state.template_stage ==")
    tmp = scratch("r05_")
    root = tmp / "root"
    sb = root / "template_rewrite"
    write(sb / "out" / "accepted.txt", "accepted package\n")
    state = {"template_stage": {"ok": True, "dir": "template_rewrite/out",
                                "digest": "OLDDIGEST",
                                "content_fingerprint": "OLDFP"}}
    saved = []
    ctx = SimpleNamespace(root=root, state=state, cfg={"venue": "generic"},
                          reports_dir=root / "reports",
                          save_state=lambda: saved.append(dict(state["template_stage"])))
    aside = pp._archive_template_stage_out(ctx, sb)
    (sb / "out").mkdir()
    rec = pp.template_stage_record(ctx)
    check("R05 archiving the recorded stage clears the stale digest/fingerprint record",
          aside is not None and rec == {}
          and state["template_stage"].get("ok") is False
          and "digest" not in state["template_stage"]
          and bool(saved), str(state.get("template_stage")))


# -------------------------------------------------------------------- F06
def test_f06_broken_pipe():
    print("\n== F06: BrokenPipeError is a benign consumer termination ==")
    tmp = scratch("f06_")
    errfile = tmp / "err.txt"
    script = (f"set -o pipefail; {sys.executable} {PIPELINE} set-venue --list "
              f"2>{errfile} | head -0")
    p = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                       timeout=120)
    err = errfile.read_text(encoding="utf-8", errors="replace") if errfile.is_file() else ""
    check("F06 closed stdout pipe exits cleanly without traceback/UNEXPECTED_EXCEPTION",
          p.returncode == 0 and "Traceback" not in err
          and "UNEXPECTED_EXCEPTION" not in err, f"rc={p.returncode} stderr={err[-240:]}")


# -------------------------------------------------------------------- F07
def test_f07_shipped_default_warning():
    print("\n== F07: missing shipped default profile warns instead of silently downgrading ==")
    tmp = scratch("f07_")
    store = tmp / "venue_profiles"
    store.mkdir()
    write(store / "something.json", "{}")
    write(store / "nature-biotechnology.json.bak", "{}")
    real_file = pp.__file__
    err = io.StringIO()
    try:
        pp.__file__ = str(tmp / "paper_refine_pipeline.py")
        with contextlib.redirect_stderr(err):
            data = pp._shipped_default_venue_profile()
    finally:
        pp.__file__ = real_file
    check("F07 missing file in a populated store warns and the fallback mirrors the shipped profile",
          "WARNING" in err.getvalue() and "nature-biotechnology" in err.getvalue()
          and data == json.loads((WS / "venue_profiles" / "nature-biotechnology.json")
                                 .read_text(encoding="utf-8")),
          err.getvalue()[-240:])


# -------------------------------------------------------------------- F08
def test_f08_reread_documented():
    print("\n== F08: REREAD note requirement is stated in the producer prompt/docs ==")
    sb = scratch("f08_") / "sandbox"
    sb.mkdir()
    prompt = pp.revise_prompt(sb, "r1_a2_revise", 1)
    readme = (WS / "README.md").read_text(encoding="utf-8")
    skill = (WS / "paper-skills" / "paper-revise" / "SKILL.md").read_text(encoding="utf-8")
    check("F08 revise prompt and docs state the REREAD_<id>.md requirement",
          "REREAD_" in prompt and "revised/work/REREAD_" in prompt
          and "REREAD_<finding-id>.md" in readme and "REREAD_<finding-id>.md" in skill)


# ------------------------------------------------------------------- F10
def test_f10_prune_keeps_template_stage():
    print("\n== F10: prune pins the sandbox containing state.template_stage.dir ==")
    tmp = scratch("f10_")
    root = tmp / "root"
    write(root / "template_rewrite" / "out" / "important.txt", "accepted\n")
    (root / "runs").mkdir(parents=True)

    class PinnedCtx:
        def __init__(self):
            self.root = root
            self.reports_dir = root / "reports"
            self.state = {"template_stage": {"ok": True, "dir": "template_rewrite/out"}}

        def rounds_count(self):
            return 1

        def runs(self):
            return [{"id": "r0", "kind": "template-rewrite", "round": 0,
                     "status": "done"}]

        def sandbox_of(self, rec):
            return root / "template_rewrite"

        @property
        def runs_dir(self):
            return root / "runs"

        def round_get(self, r):
            return {}

        def round_rec(self, r):
            return {"status": "pending"}

        def run(self, rid):
            return {"id": rid, "kind": "template-rewrite", "round": 0,
                    "status": "done"}

        def save_state(self):
            pass

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        pp._cmd_prune_locked(PinnedCtx(), SimpleNamespace(keep_latest=0, yes=True))
    check("F10 prune --keep-latest 0 preserves the accepted template-first output",
          (root / "template_rewrite" / "out" / "important.txt").is_file()
          and "template-first stage" in out.getvalue(),
          out.getvalue()[-300:])


# --------------------------------------------------------------- F11/F34
def test_f11_f34_fetch_guards_lock_and_log():
    print("\n== F11/F34: fetch-venue-templates is guarded, logged, and locks the root ==")
    check("F11 fetch-venue-templates is in FOREIGN_GUARD_COMMANDS",
          "fetch-venue-templates" in pp.FOREIGN_GUARD_COMMANDS)
    check("F34 fetch-venue-templates is in LOGGING_COMMANDS",
          "fetch-venue-templates" in pp.LOGGING_COMMANDS)
    check("R04 build-venue-templates was not added to LOGGING_COMMANDS",
          "build-venue-templates" not in pp.LOGGING_COMMANDS)
    tmp = scratch("f34_")
    root = tmp / "root"
    root.mkdir()
    write(root / "state.json", json.dumps({"version": 3, "pipeline": {"modules": {}}}))
    write(root / "pipeline_config.json", json.dumps({"venue": "generic"}))
    lock_seen = {"value": False}

    def fake_fetch(*a, **k):
        lock_seen["value"] = pp._root_lock_holder(root) is not None
        return {"status": "ok"}

    args = SimpleNamespace(venue="generic", root=str(root), profiles_dir=None,
                           no_cache=True, refresh=False, timeout=1, offline=True,
                           strict_venue=False)
    saved_argv = list(sys.argv)
    saved_fetch = pp.fetch_official_templates
    try:
        sys.argv = ["paper_refine_pipeline.py", "fetch-venue-templates",
                    "--root", str(root), "--venue", "generic"]
        pp.fetch_official_templates = fake_fetch
        with contextlib.redirect_stdout(io.StringIO()):
            pp.cmd_fetch_venue_templates(args)
    finally:
        sys.argv = saved_argv
        pp.fetch_official_templates = saved_fetch
    check("F34 fetch-venue-templates holds the root lock across the template write",
          lock_seen["value"] and not (root / pp.LOCK_FILE).exists(),
          f"lock_seen={lock_seen['value']} lockfile={(root / pp.LOCK_FILE).exists()}")


# ------------------------------------------------------------------- F12
def test_f12_defect_triage_default_docs():
    print("\n== F12: documentation matches the OFF-by-default defect triage ==")
    readme = " ".join((WS / "README.md").read_text(encoding="utf-8").split())
    harness = " ".join((WS / "docs" / "agent-harnesses.md").read_text(encoding="utf-8").split())
    p17 = (WS / "paper_pipeline_parts" / "p17_cli.py").read_text(encoding="utf-8")
    check("F12 README no longer promises an ON-by-default defect triage",
          "OFF by default: enable it explicitly" in readme
          and "The audit is ON by default with a real agent backend" not in readme
          and "is the default LLM pass" not in readme)
    check("F12 harness docs no longer promise an ON-by-default defect triage",
          "The defect triage is ON by default" not in harness
          and "audits are OFF by default" in harness)
    check("F12 p17 comment matches the OFF-by-default help",
          "# ON by default when the judge backend is a real agent" not in p17)


# ------------------------------------------------------------------- F13
def test_f13_cover_letter_fallback():
    print("\n== F13: built-in 300-500 cover-letter preference applies without a block ==")
    prof = pp.VenueProfile({"id": "x", "label": "X",
                            "article_types": [{"id": "article", "label": "Article"}]})
    lim = prof.length_limits()["cover letter"]
    check("F13 a profile with no length_limits block gets 300-500",
          lim.get("min") == 300 and lim.get("max") == 500
          and "master-prompt" in str(lim.get("source") or ""), str(lim))
    prof2 = pp.VenueProfile({
        "id": "x", "label": "X",
        "article_types": [{"id": "article", "label": "Article",
                           "length_limits": {"cover_letter": {
                               "min": None, "max": None}}}]})
    lim2 = prof2.length_limits()["cover letter"]
    check("F13 an explicit null cover_letter block stays authoritative",
          lim2.get("min") is None and lim2.get("max") is None, str(lim2))


# ------------------------------------------------------------------- F14
def test_f14_copy_asset_root_only_symlinks_refused():
    print("\n== F14: root-only symlinks are refused by copy_asset_dirs ==")
    tmp = scratch("f14_")
    outside = tmp / "outside"
    outside.mkdir()
    write(outside / "secret.txt", "SECRET")
    write(outside / "secret_dir" / "secret2.txt", "SECRET2")
    src = tmp / "src"
    write(src / "venue_profiles" / "generic.json", "{}")

    def attempt(setup_dst):
        dst = tmp / ("dst_" + str(len(list(tmp.glob("dst_*")))))
        write(dst / "venue_profiles" / "generic.json", "{}")
        setup_dst(dst / "venue_profiles")
        try:
            pp.copy_asset_dirs(src, dst, names=("venue_profiles",))
            return False, "no error"
        except RuntimeError as exc:
            return True, str(exc)

    ok_file, _ = attempt(lambda p: os.symlink(outside / "secret.txt", p / "link.json"))
    ok_dir, _ = attempt(lambda p: os.symlink(outside, p / "linkdir"))
    check("F14 root-only file or directory symlink is refused", ok_file and ok_dir)

    def nested(p):
        d = p / "linkdir"
        d.mkdir()
        os.symlink(outside / "secret.txt", d / "nested.json")
    ok_nested, _ = attempt(nested)
    check("F14 a symlink nested in a root-only directory is refused", ok_nested)


# ------------------------------------------------------------------- F16
def test_f16_profile_symlink_refused():
    print("\n== F16: _profile_for_template_names refuses a symlinked profile ==")
    tmp = scratch("f16_")
    pd = tmp / "profiles"
    pd.mkdir()
    outside = write(tmp / "outside.json", json.dumps({"id": "ven", "label": "V"}))
    os.symlink(outside, pd / "ven.json")
    got = pp._profile_for_template_names("ven", profiles_dir=str(pd))
    check("F16 a symlinked profile is not loaded", got is None, str(got))


# ------------------------------------------------------------------- F17
def test_f17_extractors_bounded():
    print("\n== F17: template/exemplar extractors use the bounded reader ==")
    tmp = scratch("f17_")
    big = tmp / "big.md"
    write(big, "# Heading\n\n" + "word " * 100 + "\n")
    old = pp.MAX_JSON_BYTES
    try:
        pp.MAX_JSON_BYTES = 64
        a = pp.extract_official_template(big)
        b = pp.extract_manuscript_structure(big)
    finally:
        pp.MAX_JSON_BYTES = old
    check("F17 over-budget exemplar/template files are skipped as unreadable",
          a.get("skipped") == "unreadable" and b.get("skipped") == "unreadable",
          f"{a} / {b}")


# ------------------------------------------------------------------- F18
def test_f18_corrupt_gzip_coverage():
    print("\n== F18: a corrupt gzip data table is recorded as unreadable ==")
    tmp = scratch("f18_")
    write(tmp / "good.tsv", "a\tb\n1\t2\n")
    write(tmp / "bad.tsv.gz", b"not gzip")
    cov = {"truncated": False, "unreadable_files": [], "omitted": [],
           "unreadable_dirs": []}
    rows = pp.data_table_texts([(tmp, "", ())], coverage=cov)
    check("F18 corrupt gzip is in coverage and marks the scan truncated",
          [r[0] for r in rows] == ["good.tsv"]
          and "bad.tsv.gz" in cov["unreadable_files"]
          and cov["truncated"] is True, str(cov))


# ------------------------------------------------------------------- F19
def test_f19_combined_revision_suffix():
    print("\n== F19: accepted/camera-ready + revision token is an article-type manuscript ==")
    names = ["letter to the editor"]
    ok = all(pp.docx_document_role(name, names) == "main" for name in (
        "Letter_to_the_Editor_accepted_0x123456789abc.docx",
        "Letter_to_the_Editor_camera-ready_0x123456789abc.docx",
        "Letter_to_the_Editor_revision_0x123456789abc.docx"))
    check("F19 combined version-word + 0x token is classified as main", ok)


# ------------------------------------------------------------------- F20
def test_f20_evidence_cache_official_template():
    print("\n== F20: evidence cache key includes and requires official-template inputs ==")
    tmp = scratch("f20_")
    root = tmp / "root"
    pack = root / "venue_profiles" / "generic.templates"
    write(pack / "venue_architecture.md", "# pack\n")
    struct = write(pack / "structure.json", json.dumps({
        "official": {"sections": ["Intro"], "mandatory_sections": ["Intro"],
                     "statements": [], "documentclass": ""},
        "norm": {"sections": []}}))
    corpus = tmp / "corpus"
    write(corpus / "main.md", "text\n")
    ctx = SimpleNamespace(cfg={"venue": "generic"}, state={}, root=root)
    k1, digest = pp._evidence_cache_key(ctx, corpus, "stage")
    write(struct, json.dumps({
        "official": {"sections": ["Changed"], "mandatory_sections": ["Changed"],
                     "statements": [], "documentclass": ""},
        "norm": {"sections": []}}))
    k2, _ = pp._evidence_cache_key(ctx, corpus, "stage")
    check("F20 editing a venue template pack changes the cache key", k1 != k2)
    cache = root / "_cache" / "evidence" / "entry"
    write(cache / "CACHE.json", json.dumps({
        "version": pp.EVIDENCE_CACHE_VERSION, "where": "stage",
        "corpus": digest, "built_at": pp.utcnow(), "lookup": "off"}))
    write(cache / "work" / "CODE_SCANS.json", json.dumps(
        {"format": {}, "corpus": str(corpus), "label": "old:stage"}))
    write(cache / "work" / "FORMAT_SCAN.json", "{}")
    write(cache / "work" / "EVIDENCE_PACK.md", "# pack\n")
    write(cache / "EVIDENCE_PACK.md",
          f"# Code-side evidence pack (old)\n\nCorpus: `{corpus}`  |  old\n")
    got = pp._evidence_cache_restore(ctx, cache, tmp / "sb", tmp / "work_new",
                                     None, corpus, "stage", digest)
    check("F20 a cache entry for a templated venue without OFFICIAL_TEMPLATE.json is partial",
          got is None, str(got)[:120])
    write(cache / "work" / "OFFICIAL_TEMPLATE.json", "{}")
    got2 = pp._evidence_cache_restore(ctx, cache, tmp / "sb2", tmp / "work_new2",
                                      None, corpus, "stage", digest)
    check("F20 the templated entry with OFFICIAL_TEMPLATE.json restores",
          isinstance(got2, dict), str(got2)[:120])


# ------------------------------------------------------------------- F22
def test_f22_set_venue_bounded_profile_read():
    print("\n== F22: set-venue profile reads are bounded and no-follow ==")
    tmp = scratch("f22_")
    root = tmp / "root"
    src = tmp / "source"
    write(src / "submit-main.md", "# Title\n\nBody.\n")
    setup = cli("setup", "--source", str(src), "--root", str(root),
                "--rounds", "1", "--venue", "generic")
    check("F22 fixture root setup succeeds", setup.returncode == 0,
          (setup.stdout + setup.stderr)[-240:])
    oversized = write(tmp / "profile.json", json.dumps(
        {"id": "generic", "label": "Generic", "description": "x" * 300_000}))
    old_cap = pp.MAX_JSON_BYTES
    err = io.StringIO()
    try:
        pp.MAX_JSON_BYTES = 200_000
        args = SimpleNamespace(root=str(root), list=False, venue="generic",
                               profile=str(oversized), article_type=None,
                               show=False, journal=None, force=False,
                               strict_venue=False, json=False)
        with contextlib.redirect_stderr(err):
            try:
                pp.cmd_set_venue(args)
                code = None
            except SystemExit as exc:
                code = exc.code
    finally:
        pp.MAX_JSON_BYTES = old_cap
    check("F22 an over-budget --profile is refused before json.loads",
          code == 2 and "not readable JSON within the byte budget" in err.getvalue(),
          err.getvalue()[-240:])


# ------------------------------------------------------------------- F23
def test_f23_install_built_profile_refuses_symlinks():
    print("\n== F23: _install_built_venue_profile does not materialize symlinks ==")
    tmp = scratch("f23_")
    store = tmp / "store"
    write(store / "x.json", json.dumps({"id": "x", "label": "X"}))
    outside = tmp / "outside"
    write(outside / "secret.txt", "SECRET")
    os.symlink(outside, store / "x.official")
    root = tmp / "root"
    root.mkdir()
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        installed = pp._install_built_venue_profile(root, {"id": "x", "store": store})
    check("F23 symlinked built profile directory is refused",
          "x.official" not in installed
          and not (root / "venue_profiles" / "x.official" / "secret.txt").exists(),
          str(installed))
    check("R06 the skipped symlinked built entry is a named warning",
          "x.official" in err.getvalue() and "WARNING" in err.getvalue()
          and "symlink" in err.getvalue().lower(), err.getvalue()[-240:])
    write(store / "x.manuscripts" / "real.txt", "exemplar")
    os.symlink(outside / "secret.txt", store / "x.manuscripts" / "link.txt")
    err2 = io.StringIO()
    with contextlib.redirect_stderr(err2):
        installed2 = pp._install_built_venue_profile(root, {"id": "x", "store": store})
    check("R06 a directory containing a nested symlink is refused with a named warning",
          "x.manuscripts" not in installed2
          and not (root / "venue_profiles" / "x.manuscripts" / "link.txt").exists()
          and "x.manuscripts" in err2.getvalue() and "WARNING" in err2.getvalue(),
          err2.getvalue()[-240:])


# ------------------------------------------------------------------- F24
def test_f24_venue_asset_dirs_refuse_symlinks():
    print("\n== F24: venue asset discovery refuses symlinked directory roots ==")
    tmp = scratch("f24_")
    root = tmp / "root"
    (root / "venue_profiles").mkdir(parents=True)
    outside = tmp / "outside"
    write(outside / "Main_Template.docx", b"x")
    write(outside / "sample.tex", "\\section{A}\n")
    os.symlink(outside, root / "venue_profiles" / "ven.official")
    os.symlink(outside, root / "venue_profiles" / "ven.manuscripts")
    check("F24 symlinked .official/.manuscripts roots are not discovered",
          pp.venue_official_dirs("ven", root) == []
          and pp.venue_exemplar_dirs("ven", root) == []
          and pp.official_template_files("ven", root) == {}
          and pp._exemplar_files(root / "venue_profiles" / "ven.manuscripts") == [])


# ------------------------------------------------------------------- F25
def test_f25_profile_timeout_validation():
    print("\n== F25: negative --profile-timeout is refused before spawning ==")
    tmp = scratch("f25_")
    src = tmp / "source"
    write(src / "submit-main.md", "# Title\n\nBody.\n")
    p = cli("setup", "--source", str(src), "--root", str(tmp / "root"),
            "--venue", "generic", "--profile-timeout", "-200")
    out = p.stdout + p.stderr
    check("F25 CLI rejects --profile-timeout -200 with exit 2",
          p.returncode == 2
          and "--profile-timeout must be a non-negative number of seconds" in out,
          f"rc={p.returncode} out={out[-240:]}")
    args = SimpleNamespace(profile_agent_cmd='["true"]', infer_agent_cmd=None,
                           profile_timeout=-200)
    try:
        pp.build_venue_profile("x", "J", args)
        code = None
    except SystemExit as exc:
        code = exc.code
    check("F25 build_venue_profile refuses a negative timeout directly", code == 2)


# --------------------------------------------------------------- F31/F32
def test_f31_f32_docs_comments():
    print("\n== F31/F32: sync-code docstring and decision comment are accurate ==")
    doc = pp.cmd_sync_code.__doc__ or ""
    check("F31 sync-code docstring names paper_dsh_runtime.py",
          "paper_dsh_runtime.py" in doc and "PIPELINE_MODULE_FILES" in doc)
    source = (WS / "paper_pipeline_parts" / "p12_conflicts_decide.py").read_text(
        encoding="utf-8")
    check("F32 decision comment no longer claims whole-decision byte identity",
          "keeping it out of decision.json/report keeps two consecutive" not in source
          and "still embeds it and `published`: bytes are not stable" in source)


# -------------------------------------------------------------------- F06b
def test_f06_mutating_broken_pipe_recovery():
    print("\n== F06: a mutating command piped into head records no critical failure ==")
    tmp = scratch("f06b_")
    src = tmp / "source"
    write(src / "submit-main.md", "# Title\n\nBody.\n")
    root = tmp / "root"
    setup = cli("setup", "--source", str(src), "--root", str(root),
                "--rounds", "1", "--venue", "generic")
    if setup.returncode != 0:
        check("F06 fixture root setup succeeds", False,
              (setup.stdout + setup.stderr)[-240:])
        return
    errfile = tmp / "err.txt"
    script = (f"set -o pipefail; {sys.executable} {PIPELINE} set-venue generic "
              f"--root {root} --force 2>{errfile} | head -1 >/dev/null")
    p = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                       timeout=120)
    err = errfile.read_text(encoding="utf-8", errors="replace") if errfile.is_file() else ""
    rec = (root / "RECOVERY.md").read_text(encoding="utf-8", errors="replace") \
        if (root / "RECOVERY.md").is_file() else ""
    check("F06 mutating command piped to head has no traceback/human-review incident",
          p.returncode == 0 and "Traceback" not in err
          and "UNEXPECTED_EXCEPTION" not in err
          and "Human review needed" not in rec,
          f"rc={p.returncode} err={err[-200:]} rec={rec[-200:]}")


def main() -> int:
    try:
        test_f01_snapshot_counting_authority()
        test_f03_conform_remediation()
        test_f04_f09_sync_code_provenance_and_idempotence()
        test_f05_companion_bookkeeping()
        test_r02_companion_with_own_rows()
        test_r05_archive_invalidates_stage_record()
        test_f06_broken_pipe()
        test_f07_shipped_default_warning()
        test_f08_reread_documented()
        test_f10_prune_keeps_template_stage()
        test_f11_f34_fetch_guards_lock_and_log()
        test_f12_defect_triage_default_docs()
        test_f13_cover_letter_fallback()
        test_f14_copy_asset_root_only_symlinks_refused()
        test_f16_profile_symlink_refused()
        test_f17_extractors_bounded()
        test_f18_corrupt_gzip_coverage()
        test_f19_combined_revision_suffix()
        test_f20_evidence_cache_official_template()
        test_f22_set_venue_bounded_profile_read()
        test_f23_install_built_profile_refuses_symlinks()
        test_f24_venue_asset_dirs_refuse_symlinks()
        test_f25_profile_timeout_validation()
        test_f31_f32_docs_comments()
        test_f06_mutating_broken_pipe_recovery()
    finally:
        for d in TMPDIRS:
            shutil.rmtree(d, ignore_errors=True)
    print(f"\n{len(FAILS)} failed")
    for name in FAILS:
        print("  FAILED:", name)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
