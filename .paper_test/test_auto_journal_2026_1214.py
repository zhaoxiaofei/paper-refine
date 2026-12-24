#!/usr/bin/env python3
"""--auto-journal (default on), inference timeout default, early inference stop.

The inference timeout keeps the same default as the other agent sessions, and
the session ends as soon as a complete config/venue.json is on disk.  With
--auto-journal on (the default) an inferred journal that no shipped profile
covers is authored through the existing audited profile-build flow; `--auto-journal
off` records the journal and leaves the venue at `generic`.

Run:  python3 .paper_test/test_auto_journal_2026_1214.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

WS = Path(__file__).resolve().parent.parent
PIPELINE = WS / "paper_refine_pipeline.py"
PROFILE_STUB = WS / ".paper_test" / "profile_build_stub.py"
GENERIC = WS / "venue_profiles" / "generic.json"
FAILS = []

_spec = importlib.util.spec_from_file_location("paper_autojournal_pp", str(PIPELINE))
pp = importlib.util.module_from_spec(_spec)
sys.modules["paper_autojournal_pp"] = pp
_spec.loader.exec_module(pp)


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def _env(infer: str) -> dict:
    env = {k: v for k, v in os.environ.items()
           if k not in ("PAPER_VENUE", "PAPER_DEFAULT_VENUE", "PAPER_JOURNAL",
                        "PAPER_ARTICLE_TYPE", "PAPER_INFER_AGENT_CMD",
                        "PAPER_PROFILE_AGENT_CMD")}
    env["PAPER_INFER_AGENT_CMD"] = infer
    return env


def _source(root: Path) -> Path:
    src = root / "src"
    src.mkdir(parents=True)
    (src / "main.md").write_text(
        "# A study\n\n## Abstract\n\nWe study a journal-targeted manuscript.\n",
        encoding="utf-8")
    return src


def _setup(src: Path, root: Path, env: dict, extra=()) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(PIPELINE), "setup", "--source", str(src),
         "--root", str(root), "--rounds", "1", "--judges", "1", *extra],
        capture_output=True, text=True, env=env, timeout=180)


def _cfg(root: Path) -> dict:
    try:
        return json.loads((root / "pipeline_config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_infer_stub(path: Path, journal: str, sleep: bool = False,
                      article_type: str = "article") -> None:
    path.write_text(
        "import json, pathlib, sys, time\n"
        "sb = pathlib.Path.cwd()\n"
        "prompt = (sb / 'PROMPT.md').read_text() if (sb / 'PROMPT.md').is_file() else ''\n"
        "if 'AUDITOR' in prompt:\n"
        "    (sb / 'AUDIT.json').write_text(json.dumps({'rows': [], 'blocked': []}))\n"
        "    raise SystemExit(0)\n"
        "(sb / 'config').mkdir(exist_ok=True)\n"
        f"(sb / 'config' / 'venue.json').write_text(json.dumps({{"
        f"'venue': 'generic', 'journal': {journal!r}, "
        f"'article_type': {article_type!r}, 'confidence': 'high', "
        "'reason': 'the manuscript names the journal', "
        "'documents': [], 'markers': []}))\n"
        + ("time.sleep(120)\n" if sleep else ""),
        encoding="utf-8")


def test_cli_defaults() -> None:
    print("\n== CLI defaults ==")
    parser = pp.build_parser()
    ns = parser.parse_args(["setup", "--source", "x"])
    check("--infer-timeout defaults to the run timeout",
          ns.infer_timeout == pp.DEFAULTS["timeout"],
          (ns.infer_timeout, pp.DEFAULTS["timeout"]))
    check("--auto-journal defaults to 'on'", ns.auto_journal == "on", ns.auto_journal)
    ns = parser.parse_args(["setup", "--source", "x", "--auto-journal", "off"])
    check("--auto-journal off is accepted", ns.auto_journal == "off", ns.auto_journal)
    ns = parser.parse_args(["setup", "--source", "x", "--auto-journal"])
    check("a bare --auto-journal means on", ns.auto_journal == "on", ns.auto_journal)


def test_default_on_authors_profile(td: Path) -> None:
    print("\n== --auto-journal default on authors the inferred journal profile ==")
    stub = td / "infer_on.py"
    _write_infer_stub(stub, "Journal of Nowhere")
    profile_agent = json.dumps([sys.executable, str(PROFILE_STUB), str(GENERIC)])
    src = _source(td / "on")
    root = td / "on" / "root"
    proc = _setup(src, root, _env(json.dumps([sys.executable, str(stub)])),
                  extra=("--profile-agent-cmd", profile_agent))
    cfg = _cfg(root)
    out = proc.stdout + proc.stderr
    check("setup succeeds", proc.returncode == 0, out[-400:])
    check("the inferred journal was authored and installed",
          cfg.get("venue") == "journal-of-nowhere"
          and cfg.get("venue_source") == "setup-build"
          and (root / "venue_profiles" / "journal-of-nowhere.json").is_file(), cfg)
    check("the inferred journal name is recorded",
          cfg.get("journal") == "Journal of Nowhere", cfg.get("journal"))


def test_reuses_shipped_profile_for_inferred_journal(td: Path) -> None:
    print("\n== auto-journal reuses a shipped profile matching the inferred journal ==")
    stub = td / "infer_shipped.py"
    # The inferred article type is validated against the shipped profile the
    # auto-journal remap selects; a Frontiers type is valid there (F05/F31).
    _write_infer_stub(stub, "Frontiers in Immunology", article_type="review")
    src = _source(td / "shipped")
    root = td / "shipped" / "root"
    proc = _setup(src, root, _env(json.dumps([sys.executable, str(stub)])),
                  extra=("--profile-agent-cmd", json.dumps(["/bin/false"])))
    cfg = _cfg(root)
    out = proc.stdout + proc.stderr
    check("setup succeeds without authoring a new profile",
          proc.returncode == 0, out[-400:])
    check("the shipped profile is selected",
          cfg.get("venue") == "frontiers-in-immunology"
          and cfg.get("venue_source") == "shipped-profile-match"
          and cfg.get("journal") == "Frontiers in Immunology", cfg)


def test_deferred_auto_journal_keeps_provenance(td: Path) -> None:
    print("\n== deferred auto-journal build keeps the inferred article-type source ==")
    stub = td / "infer_defer.py"
    _write_infer_stub(stub, "Journal of Nowhere")
    profile_agent = json.dumps([sys.executable, str(PROFILE_STUB), str(GENERIC)])
    src = _source(td / "defer")
    root = td / "defer" / "root"
    proc = _setup(src, root, _env(json.dumps([sys.executable, str(stub)])),
                  extra=("--no-build-profile", "--profile-agent-cmd", profile_agent))
    cfg = _cfg(root)
    out = proc.stdout + proc.stderr
    check("setup succeeds", proc.returncode == 0, out[-400:])
    pending = cfg.get("venue_pending") or {}
    check("the deferred article-type fill is recorded as pending",
          pending.get("id") == "journal-of-nowhere"
          and pending.get("article_type") == ""
          and pending.get("article_type_source") == "auto-infer", pending)
    ctx = pp.Ctx(root)
    ctx.load(allow_legacy_pristine=True)
    pp._ensure_pending_venue_built(ctx, SimpleNamespace(
        profile_agent_cmd=profile_agent, profile_timeout=60,
        infer_agent_cmd=json.dumps([sys.executable, str(stub)]), infer_timeout=60))
    check("the run-time build runs the separate article-type fill stage",
          ctx.cfg.get("venue") == "journal-of-nowhere"
          and ctx.cfg.get("article_type") == "article"
          and ctx.cfg.get("article_type_source") == "auto-infer", ctx.cfg)

    # A failed article-type fill at run-time selects the sole type of a
    # single-type profile deterministically (F39), mirroring setup; no
    # unaudited multi-type default is ever accepted.
    bad_stub = td / "infer_defer_bad.py"
    bad_stub.write_text(
        "import json, pathlib\n"
        "sb = pathlib.Path.cwd()\n"
        "prompt = (sb / 'PROMPT.md').read_text() if (sb / 'PROMPT.md').is_file() else ''\n"
        "if 'AUDITOR' in prompt:\n"
        "    (sb / 'AUDIT.json').write_text(json.dumps({'rows': [], 'blocked': []}))\n"
        "    raise SystemExit(0)\n"
        "(sb / 'config').mkdir(exist_ok=True)\n"
        "(sb / 'config' / 'venue.json').write_text(json.dumps({\n"
        "  'venue': 'generic', 'journal': 'Journal of Nowhere',\n"
        "  'article_type': 'made-up', 'confidence': 'high',\n"
        "  'reason': 'stub', 'documents': [], 'markers': []}))\n",
        encoding="utf-8")
    bad_src = _source(td / "defer_bad")
    bad_root = td / "defer_bad" / "root"
    bad_setup = _setup(bad_src, bad_root,
                       _env(json.dumps([sys.executable, str(bad_stub)])),
                       extra=("--no-build-profile", "--profile-agent-cmd", profile_agent))
    bad_ctx = pp.Ctx(bad_root)
    bad_ctx.load(allow_legacy_pristine=True)
    bad_code = None
    try:
        pp._ensure_pending_venue_built(bad_ctx, SimpleNamespace(
            profile_agent_cmd=profile_agent, profile_timeout=60,
            infer_agent_cmd=json.dumps([sys.executable, str(bad_stub)]),
            infer_timeout=60))
    except SystemExit as exc:
        bad_code = exc.code
    check("a failed deferred article-type fill selects the sole type of a single-type profile",
          bad_setup.returncode == 0 and bad_code is None
          and bad_ctx.cfg.get("article_type") == "article"
          and bad_ctx.cfg.get("article_type_source") == "profile-default"
          and not bad_ctx.cfg.get("venue_pending"),
          (bad_code, bad_ctx.cfg.get("article_type"),
           bad_ctx.cfg.get("article_type_source"),
           bool(bad_ctx.cfg.get("venue_pending"))))


def test_off_skips_profile_build(td: Path) -> None:
    print("\n== --auto-journal off leaves the profile at generic ==")
    stub = td / "infer_off.py"
    _write_infer_stub(stub, "Journal of Nowhere")
    src = _source(td / "off")
    root = td / "off" / "root"
    proc = _setup(src, root, _env(json.dumps([sys.executable, str(stub)])),
                  extra=("--auto-journal", "off"))
    cfg = _cfg(root)
    out = proc.stdout + proc.stderr
    check("setup succeeds", proc.returncode == 0, out[-400:])
    check("the journal is still recorded", cfg.get("journal") == "Journal of Nowhere",
          cfg.get("journal"))
    check("no profile was authored", cfg.get("venue") == "generic"
          and cfg.get("venue_source") == "auto-infer"
          and not (root / "venue_profiles" / "journal-of-nowhere.json").exists(), cfg)


def test_early_termination(td: Path) -> None:
    print("\n== the inference session ends once config/venue.json is complete ==")
    stub = td / "infer_sleep.py"
    _write_infer_stub(stub, "Journal of Nowhere", sleep=True)
    src = _source(td / "early")
    root = td / "early" / "root"
    started = time.monotonic()
    proc = _setup(src, root, _env(json.dumps([sys.executable, str(stub)])),
                  extra=("--auto-journal", "off", "--infer-timeout", "60"))
    elapsed = time.monotonic() - started
    cfg = _cfg(root)
    out = proc.stdout + proc.stderr
    check("setup succeeds", proc.returncode == 0, out[-400:])
    check("the answer was accepted from the early stop",
          cfg.get("venue") == "generic" and cfg.get("venue_source") == "auto-infer"
          and cfg.get("journal") == "Journal of Nowhere", cfg)
    check("the session did not wait out the agent's sleep or the 60s cap",
          elapsed < 45, f"{elapsed:.1f}s")


def main() -> int:
    td = Path(tempfile.mkdtemp(prefix="paper-autojournal-"))
    try:
        test_cli_defaults()
        test_default_on_authors_profile(td)
        test_reuses_shipped_profile_for_inferred_journal(td)
        test_deferred_auto_journal_keeps_provenance(td)
        test_off_skips_profile_build(td)
        test_early_termination(td)
    finally:
        import shutil
        shutil.rmtree(td, ignore_errors=True)
    print("\n" + ("PASS" if not FAILS else "FAILED: " + ", ".join(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    raise SystemExit(main())
