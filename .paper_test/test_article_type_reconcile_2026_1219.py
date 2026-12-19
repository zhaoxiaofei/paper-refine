#!/usr/bin/env python3
"""Auto-journal article-type reconciliation (2026-12-19).

When --auto-journal authors an unknown journal's profile, the first inference
answer was forced into the `generic` vocabulary (`article`). Setup must
re-resolve that provisional value against the authored profile's real article
types instead of refusing it. Operator-supplied values stay strict.

Run:  python3 .paper_test/test_article_type_reconcile_2026_1219.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
PIPELINE = WS / "paper_refine_pipeline.py"
BMC_STUB = WS / ".paper_test" / "profile_build_bmc_stub.py"
GENERIC = WS / "venue_profiles" / "generic.json"
BMC_JOURNAL = "BMC Sports Science, Medicine and Rehabilitation"
BMC_VENUE = "bmc-sports-science-medicine-and-rehabilitation"
FAILS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def _env(infer: str, **extra) -> dict:
    env = {k: v for k, v in os.environ.items()
           if k not in ("PAPER_VENUE", "PAPER_DEFAULT_VENUE", "PAPER_JOURNAL",
                        "PAPER_ARTICLE_TYPE", "PAPER_INFER_AGENT_CMD",
                        "PAPER_PROFILE_AGENT_CMD")}
    env["PAPER_INFER_AGENT_CMD"] = infer
    env.update(extra)
    return env


def _source(root: Path) -> Path:
    src = root / "src"
    src.mkdir(parents=True)
    (src / "main.md").write_text(
        "# Assessing knee kinematics and regional plantar pressure after squat "
        "training: a critical narrative review and measurement framework for youth "
        "and young-adult research\n\n## Abstract\n\nThis critical narrative review "
        "is explicitly selective, not systematic or exhaustive. Target journal: "
        f"{BMC_JOURNAL}.\n",
        encoding="utf-8")
    return src


def _setup(src: Path, root: Path, env: dict, extra=()) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(PIPELINE), "setup", "--source", str(src),
         "--root", str(root), "--rounds", "1", "--judges", "1", *extra],
        capture_output=True, text=True, env=env, timeout=300)


def _cfg(root: Path) -> dict:
    try:
        return json.loads((root / "pipeline_config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_infer_stub(path: Path, journal: str, first_article: str = "article") -> None:
    """First answer uses `generic`+`article`; the follow-up uses the fixed venue."""
    path.write_text(
        "import json, os, pathlib, re, sys\n"
        "sb = pathlib.Path.cwd()\n"
        "prompt = (sb / 'PROMPT.md').read_text() if (sb / 'PROMPT.md').is_file() else ''\n"
        "if os.environ.get('PROMPT_LOG'):\n"
        "    with open(os.environ['PROMPT_LOG'], 'a', encoding='utf-8') as _fh:\n"
        "        _fh.write(prompt + '\\n===END===\\n')\n"
        "if 'AUDITOR' in prompt:\n"
        "    venue = json.loads((sb / 'artifact' / 'venue.json').read_text())\n"
        "    venue = venue.get('venue')\n"
        "    catalogue = (sb / 'inputs' / 'VENUE_CATALOGUE.md').read_text()\n"
        "    ids = re.findall(r'^- id: ([^ ]+)', catalogue, re.M)\n"
        "    blocked = [] if venue in ids else [{'id': 'B1', 'file': 'venue.json',\n"
        "        'location': 'venue', 'issue': 'venue id not in the installed catalogue'}]\n"
        "    (sb / 'AUDIT.json').write_text(json.dumps({'rows': [], 'blocked': blocked}))\n"
        "    raise SystemExit(0)\n"
        "if 'The venue is ALREADY decided:' in prompt:\n"
        "    if os.environ.get('FAIL_FOLLOW') == 'no-answer':\n"
        "        raise SystemExit(0)\n"
        "    m = re.search(r'The venue is ALREADY decided: `([^`]+)`', prompt)\n"
        "    venue = m.group(1) if m else 'generic'\n"
        "    article = os.environ.get('FOLLOW_ARTICLE') or 'review'\n"
        "else:\n"
        "    venue = 'generic'\n"
        f"    article = {first_article!r}\n"
        f"journal = {journal!r}\n"
        "(sb / 'config').mkdir(exist_ok=True)\n"
        "(sb / 'config' / 'venue.json').write_text(json.dumps({\n"
        "  'venue': venue, 'journal': journal, 'article_type': article,\n"
        "  'confidence': 'high', 'reason': 'stub answer',\n"
        "  'documents': [], 'markers': []}))\n",
        encoding="utf-8")


def _profile_agent() -> str:
    return json.dumps([sys.executable, str(BMC_STUB), str(GENERIC)])


def test_reinference_succeeds(td: Path) -> None:
    print("\n== provisional generic type is re-resolved against the authored profile ==")
    stub = td / "infer_range.py"
    _write_infer_stub(stub, BMC_JOURNAL)
    src = _source(td / "range")
    root = td / "range" / "root"
    proc = _setup(src, root, _env(json.dumps([sys.executable, str(stub)])),
                  extra=("--profile-agent-cmd", _profile_agent()))
    cfg = _cfg(root)
    out = proc.stdout + proc.stderr
    check("setup succeeds without COMMAND_REFUSED",
          proc.returncode == 0 and "COMMAND_REFUSED" not in out, out[-500:])
    check("the authored profile is installed",
          cfg.get("venue") == BMC_VENUE
          and cfg.get("venue_source") == "setup-build"
          and (root / "venue_profiles" / f"{BMC_VENUE}.json").is_file(), cfg)
    check("re-inference chose a valid authored type (review), not the generic placeholder",
          cfg.get("article_type") == "review"
          and cfg.get("article_type_source") == "auto-infer",
          (cfg.get("article_type"), cfg.get("article_type_source")))
    try:
        profile = json.loads(
            (root / "venue_profiles" / f"{BMC_VENUE}.json").read_text(encoding="utf-8"))
        ids = [t["id"] for t in profile.get("article_types") or []]
    except (OSError, ValueError):
        ids = []
    check("the recorded article type is a valid id of the authored profile",
          cfg.get("article_type") in ids and "article" not in ids, ids)


def test_failed_article_fill_refuses(td: Path) -> None:
    print("\n== a failed/invalid article-type fill refuses instead of using an "
          "unaudited profile default ==")
    for label, env_extra in (("invalid", {"FOLLOW_ARTICLE": "nonsense"}),
                             ("no-answer", {"FAIL_FOLLOW": "no-answer"})):
        stub = td / f"infer_fallback_{label}.py"
        _write_infer_stub(stub, BMC_JOURNAL)
        src = _source(td / f"fallback-{label}")
        root = td / f"fallback-{label}" / "root"
        proc = _setup(src, root,
                      _env(json.dumps([sys.executable, str(stub)]), **env_extra),
                      extra=("--profile-agent-cmd", _profile_agent()))
        cfg = _cfg(root)
        out = proc.stdout + proc.stderr
        check(f"setup refuses on {label} article-type fill",
              proc.returncode != 0
              and "article-type decision for venue" in out
              and "No unaudited profile default is used" in out, out[-700:])
        check(f"{label} refusal never records research-article",
              cfg.get("article_type") != "research-article"
              and not (root / "pipeline_config.json").is_file(), cfg)


def test_operator_stays_strict(td: Path) -> None:
    print("\n== an operator-supplied generic type is still refused ==")
    stub = td / "infer_operator.py"
    _write_infer_stub(stub, BMC_JOURNAL)
    src = _source(td / "operator")
    root = td / "operator" / "root"
    proc = _setup(src, root, _env(json.dumps([sys.executable, str(stub)])),
                  extra=("--profile-agent-cmd", _profile_agent(),
                         "--article-type", "article"))
    out = proc.stdout + proc.stderr
    cfg = _cfg(root)
    check("operator article type is refused, not reconciled",
          proc.returncode != 0
          and "unknown article type 'article'" in out
          and cfg.get("article_type_source") != "profile-default", out[-500:])


def test_shipped_profile_remap_unchanged(td: Path) -> None:
    print("\n== an inferred generic journal matching a shipped profile still remaps ==")
    stub = td / "infer_shipped.py"
    _write_infer_stub(stub, "Frontiers in Immunology", first_article="review")
    src = _source(td / "shipped")
    root = td / "shipped" / "root"
    proc = _setup(src, root, _env(json.dumps([sys.executable, str(stub)])),
                  extra=("--profile-agent-cmd", json.dumps(["/bin/false"])))
    cfg = _cfg(root)
    out = proc.stdout + proc.stderr
    check("setup succeeds using the shipped profile",
          proc.returncode == 0
          and cfg.get("venue") == "frontiers-in-immunology"
          and cfg.get("venue_source") == "shipped-profile-match", out[-400:])
    check("the inferred article type is validated against the shipped profile",
          cfg.get("article_type") == "review"
          and cfg.get("article_type_source") == "auto-infer", cfg)


def test_document_roles_configured_skip_document_fill(td: Path) -> None:
    print("\n== configured document roles skip the document-role fill stage ==")
    stub = td / "infer_roles.py"
    _write_infer_stub(stub, "Journal of Nowhere")
    src = _source(td / "roles")
    (src / "paper-refine.config.json").write_text(json.dumps({
        "documents": [{"path": "main.md", "role": "main_manuscript",
                       "submission": True}]}), encoding="utf-8")
    root = td / "roles" / "root"
    log = td / "roles" / "prompts.log"
    proc = _setup(src, root,
                  _env(json.dumps([sys.executable, str(stub)]),
                       PROMPT_LOG=str(log), FOLLOW_ARTICLE="article"),
                  extra=("--auto-journal", "off"))
    cfg = _cfg(root)
    prompts = log.read_text(encoding="utf-8") if log.is_file() else ""
    check("setup succeeds with configured roles",
          proc.returncode == 0, (proc.stdout + proc.stderr)[-400:])
    check("the configured roles are kept and no role-fill session ran",
          cfg.get("documents_source") == "corpus-config"
          and "Package documents and their roles" not in prompts,
          (cfg.get("documents_source"), prompts.count("===END===")))


def main() -> int:
    td = Path(tempfile.mkdtemp(prefix="paper-article-reconcile-"))
    try:
        test_reinference_succeeds(td)
        test_failed_article_fill_refuses(td)
        test_operator_stays_strict(td)
        test_shipped_profile_remap_unchanged(td)
        test_document_roles_configured_skip_document_fill(td)
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("\n" + ("PASS" if not FAILS else "FAILED: " + ", ".join(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    raise SystemExit(main())
