#!/usr/bin/env python3
"""auto-infer venue/journal/article type (2026-12-13).

The pipeline has NO built-in venue default: a setup with no --venue reads the
source corpus' `paper-refine.config.json`, else asks an LLM, else falls back to
`generic` (which declares no journal) or an explicit PAPER_DEFAULT_VENUE.

Run:  python3 .paper_test/test_auto_infer_2026_1213.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
PIPELINE = WS / "paper_refine_pipeline.py"
FAILS = []


def check(name, cond, detail=""):
    if cond:
        print(f"[ok ] {name}")
    else:
        FAILS.append(name)
        print(f"[FAIL] {name}  {detail}")


def _env(venue: str = None, infer: str = None) -> dict:
    env = {k: v for k, v in os.environ.items()
           if k not in ("PAPER_DEFAULT_VENUE", "PAPER_INFER_AGENT_CMD")}
    if venue:
        env["PAPER_DEFAULT_VENUE"] = venue
    env["PAPER_INFER_AGENT_CMD"] = infer or '["/bin/false"]'
    return env


def _source(root: Path, config: dict = None) -> Path:
    src = root / "src"
    src.mkdir(parents=True)
    (src / "main.md").write_text(
        "# A study of T-cell immunology\n\n## Abstract\n\nWe study neoheteroclitic "
        "peptides in cell systems.\n")
    if config is not None:
        (src / "paper-refine.config.json").write_text(json.dumps(config))
    return src


def _setup(src: Path, root: Path, env: dict, extra=()) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(PIPELINE), "setup", "--source", str(src), "--root", str(root),
         "--rounds", "1", "--judges", "1", *extra],
        capture_output=True, text=True, env=env, timeout=300)


def run_case(name, src, env, extra=(), expect=None):
    root = src.parent / ("root_" + name)
    proc = _setup(src, root, env, extra)
    cfg = {}
    try:
        cfg = json.loads((root / "pipeline_config.json").read_text())
    except (OSError, ValueError):
        pass
    out = proc.stdout + proc.stderr
    if expect:
        for key, value in expect.items():
            check(f"{name}: {key} == {value!r}", cfg.get(key) == value, cfg.get(key))
    return proc, cfg, out


def main() -> int:
    td = Path(tempfile.mkdtemp(prefix="paper-autoinfer-"))
    try:
        # 1. the source corpus carries the config -> it wins
        src = _source(td / "a", {"venue": "generic", "journal": "Frontiers in Immunology",
                                 "article_type": "article"})
        proc, cfg, out = run_case("carried", src, _env())
        check("carried config: setup succeeds", proc.returncode == 0, out[-300:])
        check("carried config: venue", cfg.get("venue") == "generic", cfg.get("venue"))
        check("carried config: journal",
              cfg.get("journal") == "Frontiers in Immunology", cfg.get("journal"))
        check("carried config: source recorded",
              cfg.get("venue_source") == "corpus-config", cfg.get("venue_source"))

        # 2. nothing carried, no agent, no explicit env default -> generic
        src = _source(td / "b")
        proc, cfg, out = run_case("fallback", src, _env())
        check("no default: setup still succeeds", proc.returncode == 0, out[-300:])
        check("no default: generic, never Nature Biotechnology",
              cfg.get("venue") == "generic", cfg.get("venue"))
        check("no default: no journal is invented", not cfg.get("journal"), cfg.get("journal"))
        check("no default: the fallback is named",
              cfg.get("venue_source") == "generic-fallback", cfg.get("venue_source"))
        check("no default: the warning is printed", "generic" in out and "WARNING" in out,
              out[-200:])

        # 3. an explicit operator default (environment) is honoured as such
        src = _source(td / "c")
        proc, cfg, out = run_case("env", src, _env(venue="generic"))
        check("env default: venue", cfg.get("venue") == "generic", cfg.get("venue"))
        check("env default: source recorded",
              cfg.get("venue_source") == "operator-env", cfg.get("venue_source"))

        # 4. --venue auto-infer ignores the carried config and asks the agent
        stub = td / "stub.py"
        stub.write_text(
            "import json, pathlib\n"
            "pathlib.Path('venue.json').write_text(json.dumps({"
            "'venue': 'generic', 'journal': 'Frontiers in Immunology', "
            "'article_type': 'article', 'confidence': 'high', "
            "'reason': 'immunology manuscript'}))\n")
        src = _source(td / "d", {"venue": "generic", "journal": "WRONG JOURNAL",
                                 "article_type": "article"})
        proc, cfg, out = run_case(
            "inferred", src, _env(infer=json.dumps([sys.executable, str(stub)])),
            extra=("--venue", "auto-infer"))
        check("inferred: setup succeeds", proc.returncode == 0, out[-300:])
        check("inferred: the agent's journal wins",
              cfg.get("journal") == "Frontiers in Immunology", cfg.get("journal"))
        check("inferred: the source is recorded",
              cfg.get("venue_source") == "auto-infer", cfg.get("venue_source"))
        check("inferred: the journal source is recorded",
              cfg.get("journal_source") == "auto-infer", cfg.get("journal_source"))

        # 5. --strict-venue refuses instead of falling back
        src = _source(td / "e")
        proc, cfg, out = run_case("strict", src, _env(), extra=("--strict-venue",))
        check("strict: setup refuses", proc.returncode != 0, proc.returncode)
        check("strict: no root was configured", not cfg, cfg)
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print(f"\n{len(FAILS)} failure(s)" + (": " + ", ".join(FAILS) if FAILS else ""))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
