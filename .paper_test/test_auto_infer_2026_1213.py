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
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("paper_autoinfer_pp", str(PIPELINE))
nb = _ilu.module_from_spec(_spec)
sys.modules["paper_autoinfer_pp"] = nb
_spec.loader.exec_module(nb)
FAILS = []


def check(name, cond, detail=""):
    if cond:
        print(f"[ok ] {name}")
    else:
        FAILS.append(name)
        print(f"[FAIL] {name}  {detail}")


def _env(venue: str = None, infer: str = None) -> dict:
    env = {k: v for k, v in os.environ.items()
           if k not in ("PAPER_VENUE", "PAPER_DEFAULT_VENUE", "PAPER_JOURNAL",
                        "PAPER_ARTICLE_TYPE", "PAPER_INFER_AGENT_CMD")}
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
    trace = root / "reports" / "resolution.log"
    if trace.is_file():
        out += "\n" + trace.read_text()
    if expect:
        for key, value in expect.items():
            check(f"{name}: {key} == {value!r}", cfg.get(key) == value, cfg.get(key))
    return proc, cfg, out


def main() -> int:
    td = Path(tempfile.mkdtemp(prefix="paper-autoinfer-"))
    try:
        # 1. no flag, no env -> the source corpus config wins
        src = _source(td / "a", {"venue": "generic", "journal": "Frontiers in Immunology",
                                 "article_type": "article"})
        proc, cfg, out = run_case("carried", src, _env())
        check("carried config: setup succeeds", proc.returncode == 0, out[-300:])
        check("carried config: venue", cfg.get("venue") == "generic", cfg.get("venue"))
        check("carried config: journal",
              cfg.get("journal") == "Frontiers in Immunology", cfg.get("journal"))
        check("carried config: source recorded",
              cfg.get("venue_source") == "corpus-config", cfg.get("venue_source"))
        check("carried config: the trace names every level",
              "[resolve] journal: --journal is unset" in out
              and "PAPER_JOURNAL is unset" in out
              and 'paper-refine.config.json["journal"] = \'Frontiers in Immunology\' -> '
                  'using it' in out, out[-600:])
        check("carried config: the trace file exists",
              (src.parent / "root_carried" / "reports" / "resolution.log").is_file())

        # 2. the environment OUTRANKS the config
        src = _source(td / "b", {"venue": "generic", "journal": "From Config",
                                 "article_type": "article"})
        env = _env(venue="nature-biotechnology")
        env["PAPER_JOURNAL"] = "From Env"
        proc, cfg, out = run_case("envwins", src, env,
                                  extra=("--journal", "auto-infer",
                                         "--article-type", "auto-infer"))
        check("env > config: venue", cfg.get("venue") == "nature-biotechnology",
              cfg.get("venue"))
        check("env > config: journal", cfg.get("journal") == "From Env", cfg.get("journal"))
        check("env > config: venue source", cfg.get("venue_source") == "env",
              cfg.get("venue_source"))
        check("env > config: the trace shows the env winning",
              "PAPER_JOURNAL = 'From Env' -> using it" in out, out[-500:])

        # 3. the flag OUTRANKS the environment
        src = _source(td / "c", None)
        proc, cfg, out = run_case("cliwins", src, _env(venue="generic"),
                                  extra=("--venue", "nature-biotechnology"))
        check("cli > env: venue", cfg.get("venue") == "nature-biotechnology",
              cfg.get("venue"))
        check("cli > env: source", cfg.get("venue_source") == "operator",
              cfg.get("venue_source"))

        # 4. `auto-infer` at a level pushes the decision to the NEXT level
        src = _source(td / "d", {"venue": "generic", "journal": "From Config",
                                 "article_type": "article"})
        proc, cfg, out = run_case("cliauto", src, _env(venue="auto-infer"),
                                  extra=("--venue", "auto-infer"))
        check("auto-infer skips cli and env, uses the config",
              cfg.get("journal") == "From Config" and cfg.get("venue_source") == "corpus-config",
              (cfg.get("venue_source"), cfg.get("journal")))

        # 5. nothing at any level -> the LLM decides
        stub = td / "stub.py"
        stub.write_text(
            "import json, pathlib\n"
            "sb = pathlib.Path.cwd()\n"
            "prompt = (sb / 'PROMPT.md').read_text() if (sb / 'PROMPT.md').is_file() else ''\n"
            "if 'AUDITOR' in prompt:\n"
            "    (sb / 'AUDIT.json').write_text(json.dumps({'rows': [], 'blocked': []}))\n"
            "    raise SystemExit(0)\n"
            "(sb / 'config').mkdir(exist_ok=True)\n"
            "(sb / 'config' / 'venue.json').write_text(json.dumps({"
            "'venue': 'generic', 'journal': 'Frontiers in Immunology', "
            "'article_type': 'article', 'confidence': 'high', "
            "'reason': 'immunology manuscript'}))\n")
        src = _source(td / "e")
        proc, cfg, out = run_case(
            "inferred", src, _env(infer=json.dumps([sys.executable, str(stub)])),
            extra=("--auto-journal", "off"))
        check("inferred: setup succeeds", proc.returncode == 0, out[-300:])
        check("inferred: the agent's journal wins",
              cfg.get("journal") == "Frontiers in Immunology", cfg.get("journal"))
        check("inferred: the source is recorded",
              cfg.get("venue_source") == "auto-infer", cfg.get("venue_source"))
        check("inferred: the journal source is recorded",
              cfg.get("journal_source") == "auto-infer", cfg.get("journal_source"))

        # 6. inference falls back to `generic`, never Nature Biotechnology
        src = _source(td / "f")
        proc, cfg, out = run_case("fallback", src, _env())
        check("no decision anywhere: generic, never Nature Biotechnology",
              cfg.get("venue") == "generic", cfg.get("venue"))
        check("no decision anywhere: no journal invented", not cfg.get("journal"),
              cfg.get("journal"))
        check("no decision anywhere: the fallback is named",
              cfg.get("venue_source") == "generic-fallback", cfg.get("venue_source"))
        check("no decision anywhere: the trace records the LLM failure",
              "inference failed" in out and "generic-fallback" in (out + str(cfg)), out[-500:])

        # 7. the author guideline outranks the LLM
        stub2 = td / "stub2.py"
        stub2.write_text(
            "import json, pathlib\n"
            "sb = pathlib.Path.cwd()\n"
            "prompt = (sb / 'PROMPT.md').read_text() if (sb / 'PROMPT.md').is_file() else ''\n"
            "if 'AUDITOR' in prompt:\n"
            "    (sb / 'AUDIT.json').write_text(json.dumps({'rows': [], 'blocked': []}))\n"
            "    raise SystemExit(0)\n"
            "(sb / 'config').mkdir(exist_ok=True)\n"
            "(sb / 'config' / 'venue.json').write_text(json.dumps({"
            "'venue': 'generic', 'journal': 'From Stub', "
            "'article_type': 'article', 'confidence': 'high', 'reason': 'stub'}))\n")
        src = _source(td / "h")
        (src / "README-AUTHOR-PROVIDED-INSTRUCTION.md").write_text(
            "# Author decision\n\nvenue: generic\njournal: From Guideline\n"
            "article-type: article\n")
        proc, cfg, out = run_case(
            "guideline", src,
            _env(infer=json.dumps([sys.executable, str(stub2)])))
        check("guideline: setup succeeds", proc.returncode == 0, out[-300:])
        check("guideline: beats the LLM on the journal",
              cfg.get("journal") == "From Guideline", cfg.get("journal"))
        check("guideline: the source is recorded",
              cfg.get("venue_source") == "guideline", cfg.get("venue_source"))
        check("guideline: the trace names the file",
              'README-AUTHOR-PROVIDED-INSTRUCTION.md["journal"] = '
              "'From Guideline' -> using it" in out, out[-700:])

        # 8. --venue-profile alone decides: no inference, no generic fallback
        src = _source(td / "i")
        proc, cfg, out = run_case(
            "profile", src, _env(),
            extra=("--venue-profile", str(WS / "venue_profiles" / "generic.json")))
        check("profile file: setup succeeds", proc.returncode == 0, out[-300:])
        check("profile file: the venue is the file's",
              cfg.get("venue") == "generic", cfg.get("venue"))
        check("profile file: the trace names it",
              "--venue-profile = 'generic' -> using it" in out, out[-500:])

        # 9. an explicit --venue that disagrees with --venue-profile is refused
        src = _source(td / "j")
        proc, cfg, out = run_case(
            "mismatch", src, _env(),
            extra=("--venue", "nature-biotechnology",
                   "--venue-profile", str(WS / "venue_profiles" / "generic.json")))
        check("flag/file mismatch: setup refuses", proc.returncode != 0, proc.returncode)
        check("flag/file mismatch: the reason names both",
              "does not match" in out, out[-400:])

        # 10b. a FIXED venue keeps its profile's own journal/article type: the
        # profile default is a level above the LLM, which cannot validate a
        # journal against the profile.
        stub3 = td / "stub3.py"
        stub3.write_text(
            "import json, pathlib\n"
            "sb = pathlib.Path.cwd()\n"
            "prompt = (sb / 'PROMPT.md').read_text() if (sb / 'PROMPT.md').is_file() else ''\n"
            "if 'AUDITOR' in prompt:\n"
            "    (sb / 'AUDIT.json').write_text(json.dumps({'rows': [], 'blocked': []}))\n"
            "    raise SystemExit(0)\n"
            "(sb / 'config').mkdir(exist_ok=True)\n"
            "(sb / 'config' / 'venue.json').write_text(json.dumps({"
            "'venue': 'nature-biotechnology', 'journal': 'LLM CHOSE THIS JOURNAL', "
            "'article_type': 'article', 'confidence': 'high', 'reason': 'stub'}))\n")
        src = _source(td / "k")
        proc, cfg, out = run_case(
            "fixedvenue", src,
            _env(infer=json.dumps([sys.executable, str(stub3)])),
            extra=("--venue", "nature-biotechnology"))
        check("fixed venue: setup succeeds", proc.returncode == 0, out[-300:])
        check("fixed venue: the profile default journal wins",
              cfg.get("journal") == "Nature Biotechnology", cfg.get("journal"))
        check("fixed venue: the journal source is the profile",
              cfg.get("journal_source") == "profile-default",
              cfg.get("journal_source"))
        check("fixed venue: the LLM journal is not used",
              "LLM CHOSE THIS JOURNAL" not in json.dumps(cfg), cfg.get("journal"))

        # 10c. A declared main manuscript whose NAME matches the journal-feedback
        # heuristic still reaches the inference excerpt: the role override is
        # installed before the excerpt is read, not after the inference call.
        capture = td / "declared-role-prompt.txt"
        stub4 = td / "stub4.py"
        stub4.write_text(
            "import json, os, pathlib\n"
            "sb = pathlib.Path.cwd()\n"
            "prompt = (sb / 'PROMPT.md').read_text() if (sb / 'PROMPT.md').is_file() else ''\n"
            "if 'AUDITOR' in prompt:\n"
            "    (sb / 'AUDIT.json').write_text(json.dumps({'rows': [], 'blocked': []}))\n"
            "    raise SystemExit(0)\n"
            "out = os.environ.get('PAPER_TEST_PROMPT_OUT')\n"
            "if out:\n"
            "    pathlib.Path(out).write_text(prompt)\n"
            "(sb / 'config').mkdir(exist_ok=True)\n"
            "(sb / 'config' / 'venue.json').write_text(json.dumps({"
            "'venue': 'generic', 'journal': 'Journal of Nowhere', 'article_type': 'article', "
            "'confidence': 'high', 'reason': 'declared-role test'}))\n")
        src = td / "l" / "src"
        src.mkdir(parents=True)
        (src / "Manuscript-Feedback.md").write_text(
            "# A study\n\n## Abstract\n\nWe study a journal-targeted manuscript.\n")
        env = _env(infer=json.dumps([sys.executable, str(stub4)]))
        env["PAPER_TEST_PROMPT_OUT"] = str(capture)
        proc, cfg, out = run_case(
            "declaredrole", src, env,
            extra=("--document", "main_manuscript=Manuscript-Feedback.md",
                   "--auto-journal", "off"))
        prompt = capture.read_text() if capture.is_file() else ""
        check("declared role: setup succeeds", proc.returncode == 0, out[-300:])
        check("declared role: the inference prompt includes the named main manuscript",
              "Manuscript-Feedback.md" in prompt, prompt[:300])

        # 10. --strict-venue refuses instead of falling back
        src = _source(td / "g")
        proc, cfg, out = run_case("strict", src, _env(), extra=("--strict-venue",))
        check("strict: setup refuses", proc.returncode != 0, proc.returncode)
        check("strict: no root was configured", not cfg, cfg)
    finally:
        shutil.rmtree(td, ignore_errors=True)
    test_guideline_prompt()
    print(f"\n{len(FAILS)} failure(s)" + (": " + ", ".join(FAILS) if FAILS else ""))
    return 1 if FAILS else 0


def test_guideline_prompt():
    print("\n== the inference agent reads the guideline FIRST ==")
    sec = nb.guideline_prompt_section("journal: Frontiers in Immunology\n")
    check("the section is titled read-first", "READ THIS FIRST" in sec, sec[:120])
    check("it carries the author's answer", "journal: Frontiers in Immunology" in sec)
    check("it says an unanswered field is the model's to decide",
          "decide that field" in sec and "VERBATIM" in sec)
    check("no guideline -> no section", nb.guideline_prompt_section("") == "")


if __name__ == "__main__":
    sys.exit(main())
