#!/usr/bin/env python3
"""Official venue templates are filled automatically, in BOTH stores.

Covers the 2026-12-15 request: a missing declared official template must be
downloaded during `setup` into the repository's `venue_profiles/` and then
travel into `--root` with the normal frozen store copy (the root side is a
COPY, not a second download).  A fetch fills only the missing format and keeps
the other format, a pinned `requirements.json` and hand-added official files.

Run:  python3 .paper_test/test_venue_template_autofill_2026_1215.py
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WS / ".paper_test"))
from bundle_source_lib import copy_bundle  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "paper_autofill", WS / "paper_refine_pipeline.py")
pp = importlib.util.module_from_spec(spec)
sys.modules["paper_autofill"] = pp
spec.loader.exec_module(pp)

FAILS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def zip_bytes(member: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(member, "\\documentclass{article}\n\\begin{document}\n"
                           "\\section{Introduction}\nText.\n\\end{document}\n")
    return buf.getvalue()


def fake_download(url, *args, **kwargs):
    label = "Word" if "Word" in url else "LaTeX"
    return zip_bytes(f"template/{label}.tex")


def run_quiet(fn, *args, **kwargs):
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            fn(*args, **kwargs)
        return 0, out.getvalue()
    except SystemExit as e:
        return int(e.code or 0), out.getvalue()


def test_fill_only_missing_format():
    print()
    print("== only the missing format is fetched; pins and the other format stay ==")
    tmp = Path(tempfile.mkdtemp(prefix="tpl_fill_"))
    store = tmp / "venue_profiles"
    store.mkdir()
    src = WS / "venue_profiles" / "frontiers-in-immunology.json"
    profile_path = store / src.name
    shutil.copy2(src, profile_path)
    profile = pp.VenueProfile(json.loads(src.read_text(encoding="utf-8")),
                              origin="test", path=profile_path)
    calls = []

    def counting_download(url, *args, **kwargs):
        calls.append(url)
        return fake_download(url, *args, **kwargs)

    old = pp._official_download
    pp._official_download = counting_download
    try:
        first = pp.fetch_official_templates("frontiers-in-immunology", store, profile)
        off = store / "frontiers-in-immunology.official"
        word_zip = off / "word" / "Frontiers_Word_Templates.zip"
        latex_zip = off / "latex" / "Frontiers_LaTeX_Templates.zip"
        check("both declared archives are kept beside their extracted files",
              first.get("status") == "fetched" and word_zip.is_file()
              and latex_zip.is_file(), repr(first))
        word_digest = pp.sha256_file(word_zip)
        (off / "requirements.json").write_text(
            json.dumps({"mandatory_sections": ["Introduction"]}), encoding="utf-8")
        (off / "hand-added.tex").write_text("% pinned by the operator\n", encoding="utf-8")
        # The extracted format stays complete except for its archive: the
        # missing ZIP is a missing declared file and MUST be re-fetched.
        latex_zip.unlink()
        missing = pp.official_template_missing(
            "frontiers-in-immunology", store, profile)
        check("a lost archive makes that format missing even with its members",
              missing == ["latex"], repr(missing))
        calls.clear()
        second = pp.fetch_official_templates("frontiers-in-immunology", store, profile)
        check("the repair downloads only the missing format",
              second.get("status") == "fetched"
              and len(calls) == 1 and "LaTeX" in calls[0], repr(calls))
        check("the untouched format and operator pins survive the repair",
              pp.sha256_file(word_zip) == word_digest
              and (off / "requirements.json").is_file()
              and (off / "hand-added.tex").is_file()
              and latex_zip.is_file(), repr(second))
        calls.clear()
        third = pp.fetch_official_templates("frontiers-in-immunology", store, profile)
        check("a complete store needs no download at all",
              third.get("status") == "existing" and calls == [], repr(calls))
    finally:
        pp._official_download = old


def test_setup_fills_repo_and_copies_to_root():
    print()
    print("== setup fills the repository store, then copies it into --root ==")
    tmp = Path(tempfile.mkdtemp(prefix="tpl_setup_"))
    repo = tmp / "repo"
    copy_bundle(WS, repo)
    store = repo / "venue_profiles"
    store.mkdir()
    for name in ("README.md", "generic.json", "example-journal.json",
                 "nature-biotechnology.json"):
        shutil.copy2(WS / "venue_profiles" / name, store / name)
    # A local venue profile with two declared archives (no real network).
    data = json.loads((WS / "venue_profiles" / "generic.json").read_text(encoding="utf-8"))
    data["id"] = "test-venue"
    data["label"] = "Test Venue"
    data["short"] = "Test"
    data["default_journal"] = "Test Journal"
    data["journals"] = ["Test Journal"]
    data["sources"] = {
        "word_templates": "https://templates.example/Word_Templates.zip",
        "latex_templates": "https://templates.example/LaTeX_Templates.zip",
    }
    (store / "test-venue.json").write_text(json.dumps(data, indent=1), encoding="utf-8")

    script = repo / "paper_refine_pipeline.py"
    spec2 = importlib.util.spec_from_file_location("paper_autofill_setup", script)
    mod = importlib.util.module_from_spec(spec2)
    sys.modules["paper_autofill_setup"] = mod
    spec2.loader.exec_module(mod)
    calls = []

    def counting_download(url, *args, **kwargs):
        calls.append(url)
        return fake_download(url, *args, **kwargs)

    old = mod._official_download
    mod._official_download = counting_download
    source = tmp / "source"
    source.mkdir()
    (source / "manuscript.md").write_text(
        "Abstract\n\nBody text.\n", encoding="utf-8")
    root = tmp / "root"
    args = mod.build_parser().parse_args([
        "setup", "--source", str(source), "--root", str(root),
        "--venue", "test-venue", "--rounds", "1", "--judges", "1",
        "--rewrites", "1", "--revises", "0", "--format-fix", "off",
        "--zotero", "off"])
    old_auto = os.environ.get("PAPER_TEMPLATE_AUTOFETCH")
    os.environ["PAPER_TEMPLATE_AUTOFETCH"] = "1"
    try:
        code, out = run_quiet(mod.cmd_setup, args)
    finally:
        mod._official_download = old
        if old_auto is None:
            os.environ.pop("PAPER_TEMPLATE_AUTOFETCH", None)
        else:
            os.environ["PAPER_TEMPLATE_AUTOFETCH"] = old_auto
    repo_off = store / "test-venue.official"
    root_off = root / "venue_profiles" / "test-venue.official"
    check("setup exits 0 and auto-fetches the missing templates",
          code == 0 and len(calls) == 2
          and (repo_off / "word" / "Word_Templates.zip").is_file()
          and (repo_off / "latex" / "LaTeX_Templates.zip").is_file(),
          f"code={code} calls={calls} out={out[-500:]}")
    check("the frozen root holds a COPY of the completed repository store",
          (root_off / "word" / "Word_Templates.zip").is_file()
          and (root_off / "latex" / "LaTeX_Templates.zip").is_file()
          and (root / "venue_profiles" / "test-venue.templates").is_dir(),
          out[-300:])
    check("setup reports the template fill and the temporary cache-free path",
          "venue templates:" in out and "test-venue" in out, out[-300:])
    # The harness disables the automatic download for offline suites; the
    # opt-out must leave the store untouched and still let setup succeed.
    shutil.rmtree(repo_off)
    root_off2 = tmp / "root2"
    args2 = mod.build_parser().parse_args([
        "setup", "--source", str(source), "--root", str(root_off2),
        "--venue", "test-venue", "--rounds", "1", "--judges", "1",
        "--rewrites", "1", "--revises", "0", "--format-fix", "off",
        "--zotero", "off"])
    calls.clear()
    os.environ["PAPER_TEMPLATE_AUTOFETCH"] = "0"
    mod._official_download = counting_download
    try:
        code2, out2 = run_quiet(mod.cmd_setup, args2)
    finally:
        mod._official_download = old
        if old_auto is None:
            os.environ.pop("PAPER_TEMPLATE_AUTOFETCH", None)
        else:
            os.environ["PAPER_TEMPLATE_AUTOFETCH"] = old_auto
    check("PAPER_TEMPLATE_AUTOFETCH=0 keeps setup offline",
          code2 == 0 and calls == []
          and not (repo_off / "word" / "Word_Templates.zip").exists()
          and not (root_off2 / "venue_profiles" / "test-venue.official").exists(),
          f"code={code2} calls={calls} out={out2[-300:]}")


def main() -> int:
    test_fill_only_missing_format()
    test_setup_fills_repo_and_copies_to_root()
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
        return 1
    print("ALL VENUE TEMPLATE AUTO-FILL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
