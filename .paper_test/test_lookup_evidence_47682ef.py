#!/usr/bin/env python3
"""Regression tests for the 2026-12-13 lookup-closure check (commit 47682ef)
and the associated template-fetch/A01 fixes.

Run: python3 .paper_test/test_lookup_evidence_47682ef.py
"""
from __future__ import annotations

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
spec = importlib.util.spec_from_file_location("paper_fix_47682ef",
                                              WS / "paper_refine_pipeline.py")
pp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pp
spec.loader.exec_module(pp)

FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


def cleanup():
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


def make_identifiers(sb: Path, rows: str) -> None:
    art = sb / "guided_review" / "artifacts"
    art.mkdir(parents=True, exist_ok=True)
    (art / "IDENTIFIERS.md").write_text(
        "| # | document | kind | value | verification | context | disposition |\n"
        "|---|---|---|---|---|---|---|\n" + rows, encoding="utf-8")


def make_m2(sb: Path, rows: str) -> None:
    art = sb / "guided_review" / "artifacts"
    art.mkdir(parents=True, exist_ok=True)
    (art / "M2_references.md").write_text(
        "| # | document | entry | year | identifier | code signal | resolver | "
        "resolved work | disposition |\n|---|---|---|---|---|---|---|---|---|\n" + rows,
        encoding="utf-8")


def test_gate_accepts_recorded_rederivation():
    sb = scratch("gate_ok_")
    make_identifiers(sb, (
        "| 1 | D | accession | PRJNA603321 | not checked | ctx | "
        "OK — verified in sandbox (NCBI eutils): PRJNA603321 returns 1 record hit(s); "
        "accession resolves. |\n"
        "| 2 | D | doi | 10.1111/x | not checked | ctx | "
        "OK — resolves via Crossref/DataCite: 2025 Test Work |\n"
        "| 3 | D | doi | 10.1111/y | skipped: no hit | ctx | "
        "OK — verified in sandbox (NCBI eutils): y resolves |\n"
        "| 4 | D | doi | 10.1111/z | not checked | ctx | "
        "unable — orchestrator lookup not checked |\n"
        "| 5 | D | doi | 10.1111/f | found: Crossref | ctx | OK — resolves |\n"))
    make_m2(sb, ("| 1 | D | e | 2020 | 10.1111/x | | skipped | | "
                 "OK - Crossref record for 10.1111/x: Test 2020; matches |\n"
                 "| 2 | D | e | 2020 | 10.1111/y | duplicate-doi | not selected | | "
                 "OK — duplicate DOI in the main reference list |\n"))
    # Legacy seeds put every lookup kind in PLACEHOLDER_LOOKUP; only marker
    # rows are decision rows, so a non-placeholder row is not this gate's job.
    art = sb / "guided_review" / "artifacts"
    (art / "PLACEHOLDER_LOOKUP.md").write_text(
        "| # | source | kind | query | verdict | hits | errors | disposition |\n"
        "|---|---|---|---|---|---|---|---|\n"
        "| 1 | identifier | doi | 10.1111/z | skipped | | | OK |\n",
        encoding="utf-8")
    problems = pp.lookup_evidence_problems(sb)
    check("47682ef: recorded sandbox re-derivation is accepted", problems == [], str(problems))


def test_gate_rejects_bare_closures():
    sb = scratch("gate_bare_")
    make_identifiers(sb, (
        "| 1 | D | doi | 10.1111/a | not checked | ctx | OK — verified in sandbox |\n"
        "| 2 | D | doi | 10.1111/b | not checked | ctx | OK |\n"))
    make_m2(sb, ("| 1 | D | e | 2020 | 10.1111/a | | skipped | | OK |\n"))
    problems = pp.lookup_evidence_problems(sb)
    check("47682ef: bare OK over a non-answer still fails", len(problems) == 3,
          str(problems))


def test_gate_absent_still_needs_finding():
    sb = scratch("gate_absent_")
    make_identifiers(sb, (
        "| 1 | D | doi | 10.1111/a | absent: not registered | ctx | "
        "OK — resolves via Crossref: 2020 Test |\n"))
    problems = pp.lookup_evidence_problems(sb)
    check("47682ef: absent + evidence-bearing OK is accepted (re-derived)",
          problems == [], str(problems))


def test_gate_pins_the_seeded_verdict():
    tmp = scratch("gate_pin_")
    sb = tmp / "runs" / "r1_guided_review"
    make_identifiers(sb, (
        "| 1 | D | doi | 10.1111/a | found: forged | ctx | OK |\n"))
    snap = tmp / "reports" / "seed_evidence" / "r1_guided_review.json"
    snap.parent.mkdir(parents=True)
    snap.write_text(json.dumps({"version": 1, "tables": {
        "IDENTIFIERS.md": ["not checked"]}}), encoding="utf-8")
    problems = pp.lookup_evidence_problems(sb, root=tmp)
    check("47682ef: a session cannot edit not-checked to found to bypass the gate",
          any("orchestrator-owned" in p for p in problems), str(problems))


def test_gate_pins_m2_seed_evidence():
    tmp = scratch("gate_m2_pin_")
    sb = tmp / "runs" / "r1_guided_review"
    make_m2(sb, "| 1 | D | e | 2020 | 10.1111/a | duplicate-doi | skipped | | OK |\n")
    snap = tmp / "reports" / "seed_evidence" / "r1_guided_review.json"
    snap.parent.mkdir(parents=True)
    snap.write_text(json.dumps({
        "version": 1, "tables": {"M2_references.md": ["skipped"]},
        "m2_evidence": [["", ""]]}), encoding="utf-8")
    problems = pp.lookup_evidence_problems(sb, root=tmp)
    check("47682ef: a session cannot invent an M2 code signal to bypass the gate",
          any("code signal/resolved work" in p for p in problems), str(problems))


def test_cache_lookup_completeness_helper():
    tmp = scratch("cache_")
    (tmp / "PROVENANCE.json").write_text(json.dumps({"lookups": [
        {"verdict": "found"}, {"verdict": "absent"}]}), encoding="utf-8")
    check("47682ef: complete lookup pack is cacheable",
          pp._evidence_lookup_incomplete(tmp) is False)
    (tmp / "PROVENANCE.json").write_text(json.dumps({"lookups": [
        {"verdict": "skipped"}, {"verdict": "found"}]}), encoding="utf-8")
    check("47682ef: skipped lookup pack is not an online cache hit",
          pp._evidence_lookup_incomplete(tmp) is True)


def test_a01_period_alignment():
    tmp = scratch("a01_")
    pre, post = tmp / "pre", tmp / "post"
    pre.mkdir(); post.mkdir()
    (pre / "a.md").write_text("ORCID: Zhen Xie, 0000-0001-8798-9592.\n", encoding="utf-8")
    (post / "a.md").write_text(
        "ORCID: Zhen Xie, 0000-0001-8798-9592.\n"
        "Word count: 10,895; Figures: 4; Tables: 4.\n", encoding="utf-8")
    rows = [("", "Word count: 10,895; Figures: 4; Tables: 4.", "after ORCID")]
    problem = pp._repair_pure_rows_cover(pre, post, "a.md", rows)
    check("47682ef: A01 sentence-final period is not stolen into the insertion",
          problem is None, repr(problem))


def test_template_fetch_and_unsafe_archive():
    tmp = scratch("fetch_")
    store = tmp / "venue_profiles"
    store.mkdir()
    src = WS / "venue_profiles" / "frontiers-in-immunology.json"
    shutil.copy2(src, store / "frontiers-in-immunology.json")
    profile = pp.VenueProfile(json.loads(src.read_text(encoding="utf-8")),
                              origin="test", path=store / src.name)
    urls = pp.official_template_urls(profile)
    check("47682ef: profile URLs are read from sources",
          urls.get("word", "").endswith("Frontiers_Word_Templates.zip")
          and urls.get("latex", "").endswith("Frontiers_LaTeX_Templates.zip"), repr(urls))
    # A valid .tex-only archive avoids a DOCX fixture while exercising the
    # extract/publish/manifest/pack path.
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("templates/sample.tex",
                   "\\documentclass{article}\n\\begin{document}\n"
                   "\\section{Introduction}\nText.\n\\end{document}\n")
    old = pp._official_download
    pp._official_download = lambda *a, **k: data.getvalue()
    try:
        result = pp.fetch_official_templates("frontiers-in-immunology", store, profile,
                                             cache_dir=None)
    finally:
        pp._official_download = old
    check("47682ef: fetch publishes the official dir and manifest",
          result.get("status") == "fetched"
          and (store / "frontiers-in-immunology.official" / "manifest.json").is_file()
          and (store / "frontiers-in-immunology.official" / "word" /
               "templates" / "sample.tex").is_file(), repr(result))
    # Path traversal must be refused before writing.
    bad = io.BytesIO()
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("../escape.tex", "x")
    try:
        pp._official_extract_archive(bad.getvalue(), tmp / "bad")
        refused = False
    except ValueError:
        refused = True
    check("47682ef: unsafe archive path is refused", refused)


def test_downloaded_templates_are_not_code_drift():
    tmp = scratch("digest_")
    base = tmp / "base"
    (base / "venue_profiles").mkdir(parents=True)
    (base / "venue_profiles" / "generic.json").write_text("{}", encoding="utf-8")
    without = pp.asset_dir_digest(base, "venue_profiles")
    (base / "venue_profiles" / "frontiers-in-immunology.official" / "word").mkdir(
        parents=True)
    (base / "venue_profiles" / "frontiers-in-immunology.official" / "word" /
     "template.docx").write_bytes(b"x")
    with_templates = pp.asset_dir_digest(base, "venue_profiles")
    check("47682ef: downloaded official templates do not change the code digest",
          without == with_templates, f"{without} != {with_templates}")


def main() -> int:
    try:
        test_gate_accepts_recorded_rederivation()
        test_gate_rejects_bare_closures()
        test_gate_absent_still_needs_finding()
        test_gate_pins_the_seeded_verdict()
        test_gate_pins_m2_seed_evidence()
        test_cache_lookup_completeness_helper()
        test_a01_period_alignment()
        test_template_fetch_and_unsafe_archive()
        test_downloaded_templates_are_not_code_drift()
    finally:
        cleanup()
    print()
    if FAILS:
        print(f"FAILED ({len(FAILS)}): " + ", ".join(FAILS))
        return 1
    print("OK all 47682ef/template-fetch regressions passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
