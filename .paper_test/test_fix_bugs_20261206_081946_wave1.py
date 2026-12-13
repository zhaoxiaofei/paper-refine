#!/usr/bin/env python3
"""Regression tests for the 2026-12-06 08:19:46 fix-bugs wave 1.

One check group per confirmed candidate from
debug_runs/20261206-081946/02_verify_findings/verified_findings:

  F01  FIFO readers refuse a special file instead of blocking forever
  F03  count_words refuses schema-invalid NESTED venue-profile fields cleanly
  F04  review/analysis scripts refuse an uncreatable --out with exit 2
  F05  enumerate_conventions refuses an unreadable --families with exit 2
  F06  a trailing all-decimal 7-digit name is a document identity, not a token
  F07  the formatter docstring states the recorded hygiene text edits
  F09  a missing --root is a usage error (exit 2), like every sibling refusal
  F10  setup accepts the formatter's own extra policy keys

Each check asserts the POST-FIX behaviour on the real CLI or function.

Run: python3 .paper_test/test_fix_bugs_20261206_081946_wave1.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
WS = HERE.parent
PY = sys.executable
sys.path.insert(0, str(WS))

import paper_refine_pipeline as pipe
import paper_docx_format as fmt

FAILS: list[str] = []
RAN: list[str] = []
TMPDIRS: list[Path] = []


def check(name: str, fn) -> None:
    RAN.append(name)
    try:
        fn()
    except Exception as exc:                                        # noqa: BLE001
        FAILS.append(name)
        print(f"[FAIL] {name}: {type(exc).__name__}: {exc}")
    else:
        print(f"[ok ] {name}")


def eq(got, want, label=""):
    assert got == want, f"{label} got {got!r}, want {want!r}"


def truthy(value, label=""):
    assert value, f"{label} got {value!r}"


def scratch(prefix: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


def cleanup() -> None:
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


def run_cli(*argv, timeout=120) -> subprocess.CompletedProcess:
    return subprocess.run([PY, *map(str, argv)], capture_output=True,
                          text=True, timeout=timeout)


def make_work(tmp: Path) -> Path:
    work = tmp / "work"
    (work / "corpus").mkdir(parents=True)
    (work / "corpus" / "manuscript.txt").write_text(
        "Abstract\n\nword word word\n\nIntroduction\n\ntext text text\n",
        encoding="utf-8")
    return work


def make_source(tmp: Path) -> Path:
    src = tmp / "src"
    src.mkdir()
    (src / "manuscript.md").write_text(
        "Abstract\n\n" + ("word " * 100).strip() + "\n\nIntroduction\n\n"
        + ("text " * 200).strip() + "\n", encoding="utf-8")
    return src


def fifo(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.mkfifo(path)
    return path


def no_traceback(proc: subprocess.CompletedProcess) -> str:
    out = (proc.stdout or "") + (proc.stderr or "")
    truthy("Traceback" not in out, out[-500:])
    return out


# ---------------------------------------------------------------- F01
def f01() -> None:
    tmp = scratch("fix1206_f01_")
    work = make_work(tmp)
    count_fifo = fifo(tmp / "count.fifo")

    def count_input():
        proc = run_cli(WS / "paper-skills/paper-review/scripts/count_words.py",
                       count_fifo, timeout=20)
        out = no_traceback(proc)
        # An unreadable input file already returns 1 (a count failure); the bug
        # was the hang, so either named refusal is acceptable but a traceback or
        # a timeout is not.
        truthy(proc.returncode in (1, 2), f"rc={proc.returncode}")
        truthy("not a regular file" in out or "cannot read" in out, out[-300:])
    check("F01 count_words refuses a FIFO manuscript", count_input)

    def count_docx_fifo():
        proc = run_cli(WS / "paper-skills/paper-review/scripts/count_words.py",
                       fifo(tmp / "count.docx"), timeout=20)
        out = no_traceback(proc)
        truthy(proc.returncode in (1, 2), f"rc={proc.returncode}")
        truthy("not a regular file" in out or "cannot read" in out, out[-300:])
    check("F01 count_words refuses a FIFO named .docx", count_docx_fifo)

    def count_profile():
        proc = run_cli(WS / "paper-skills/paper-review/scripts/count_words.py",
                       work / "corpus/manuscript.txt",
                       "--venue-profile", count_fifo, timeout=20)
        out = no_traceback(proc)
        eq(proc.returncode, 2, "rc")
        truthy("cannot read" in out, out[-300:])
    check("F01 count_words refuses a FIFO venue profile", count_profile)

    def enumerate_fifo():
        corpus = tmp / "enum-corpus"
        corpus.mkdir()
        fifo(corpus / "b.md")
        proc = run_cli(WS / "paper-skills/paper-review/scripts/enumerate_conventions.py",
                       "--work", tmp / "enum-work", "--corpus", corpus,
                       "--out", tmp / "enum-out", timeout=20)
        out = no_traceback(proc)
        eq(proc.returncode, 2, "rc")
        truthy("no text files" in out or "file-unreadable" in out, out[-300:])
    check("F01 enumerate_conventions skips a FIFO corpus file", enumerate_fifo)

    def formatter_policy():
        pkg = tmp / "pkg"
        pkg.mkdir()
        proc = run_cli(WS / "paper_docx_format.py", "scan", pkg,
                       "--policy", count_fifo, timeout=20)
        out = no_traceback(proc)
        eq(proc.returncode, 2, "rc")
        truthy("cannot read --policy" in out, out[-300:])
    check("F01 formatter refuses a FIFO --policy", formatter_policy)

    def setup_policy():
        src = make_source(tmp)
        proc = run_cli(WS / "paper_refine_pipeline.py", "setup", "--source", src,
                       "--root", tmp / "root-fifo", "--rounds", "1",
                       "--judges", "1", "--format-policy", count_fifo,
                       timeout=30)
        out = no_traceback(proc)
        eq(proc.returncode, 2, "rc")
        truthy("not readable JSON" in out, out[-300:])
    check("F01 setup refuses a FIFO --format-policy", setup_policy)

    def sandbox_record():
        sandbox = tmp / "sc"
        (sandbox / "runs").mkdir(parents=True)
        fifo(sandbox / "state.json")
        script = (
            "import importlib.util,sys,pathlib\n"
            "spec=importlib.util.spec_from_file_location('pp','paper_refine_pipeline.py')\n"
            "pp=importlib.util.module_from_spec(spec); sys.modules['pp']=pp\n"
            "spec.loader.exec_module(pp)\n"
            "print(repr(pp._sandbox_run_record(pathlib.Path(sys.argv[1])/'runs'/'r1_a1','r1_a1')))\n")
        proc = subprocess.run([PY, "-c", script, str(sandbox)], capture_output=True,
                              text=True, timeout=30, cwd=str(WS))
        eq(proc.returncode, 0, proc.stderr[-400:])
        eq(proc.stdout.strip(), "None")
    check("F01 selfcheck run-record reader refuses a FIFO state.json", sandbox_record)


# ---------------------------------------------------------------- F03
def f03() -> None:
    tmp = scratch("fix1206_f03_")
    manuscript = tmp / "manuscript.md"
    manuscript.write_text("Abstract\n\nword word word\n\nIntroduction\n\ntext text text\n",
                          encoding="utf-8")
    base = json.loads((WS / "venue_profiles" / "nature-biotechnology.json")
                      .read_text(encoding="utf-8"))
    for label, mutate, field in (
        ("article_types", lambda p: p.__setitem__("article_types", 5), "article_types"),
        ("counting.main_text", lambda p: p["counting"].__setitem__("main_text", "x"),
         "counting.main_text"),
        ("article_types[1].counting.main_text",
         lambda p: p["article_types"][1]["counting"].__setitem__("main_text", "x"),
         "article_types[1].counting.main_text"),
    ):
        prof = json.loads(json.dumps(base))
        mutate(prof)
        path = tmp / f"bad-{field.replace('.', '-')}.json"
        path.write_text(json.dumps(prof), encoding="utf-8")
        proc = run_cli(WS / "paper-skills/paper-review/scripts/count_words.py",
                       manuscript, "--json", "--venue-profile", path, timeout=30)
        out = no_traceback(proc)
        eq(proc.returncode, 2, "rc")
        truthy("error:" in out and field in out, out[-400:])
    check("F03 count_words refuses nested schema-invalid venue-profile fields", lambda: None)


# ---------------------------------------------------------------- F04
def f04() -> None:
    tmp = scratch("fix1206_f04_")
    work = make_work(tmp)
    bad_out = Path("/nonexistent/fix-bugs-081946")

    cases = [
        ("extract_numbers.py", ["--work", work, "--out", bad_out]),
        ("extract_acronyms.py", ["--work", work, "--out", bad_out]),
        ("extract_citations.py", ["--work", work, "--out", bad_out]),
        ("extract_occurrences.py", ["--work", work, "--term", "alpha",
                                    "--out", bad_out]),
        ("enumerate_conventions.py", ["--work", work, "--out", bad_out]),
    ]
    for script, args in cases:
        proc = run_cli(WS / "paper-skills/paper-review/scripts" / script,
                       *args, timeout=40)
        out = no_traceback(proc)
        eq(proc.returncode, 2, f"{script} rc")
        truthy("ERROR" in out or "error:" in out, out[-400:])

    sub = tmp / "submission"
    sub.mkdir()
    (sub / "manuscript.md").write_text("x\n", encoding="utf-8")
    proc = run_cli(WS / "paper-skills/paper-review/scripts/convert_corpus.py",
                   "--submission", sub, "--work", "/nonexistent/fix-bugs-081946-w",
                   timeout=40)
    out = no_traceback(proc)
    eq(proc.returncode, 2, "convert_corpus rc")
    truthy("ERROR" in out or "error:" in out, out[-400:])

    # R03: a FINAL artifact write must also be a named exit-2 refusal, not a
    # traceback. A writable --work whose inventory.md is already a directory
    # reaches the final save after the corpus was converted.
    final_work = tmp / "work-final"
    (final_work / "inventory.md").mkdir(parents=True)
    proc = run_cli(WS / "paper-skills/paper-review/scripts/convert_corpus.py",
                   "--submission", sub, "--work", final_work, timeout=40)
    out = no_traceback(proc)
    eq(proc.returncode, 2, "convert_corpus final-save rc")
    truthy("ERROR: cannot write the inventory" in out, out[-400:])

    run1 = tmp / "run1"
    run1.mkdir()
    (run1 / "round1_scores.csv").write_text(
        "member,opponent_id,credited,direction,round\n"
        "a2,a1,1,own,1\n", encoding="utf-8")
    proc = run_cli(WS / "pairwise_scores.py", run1, "-o",
                   "/nonexistent/fix-bugs-081946.xlsx", timeout=60)
    out = no_traceback(proc)
    eq(proc.returncode, 2, "pairwise_scores rc")
    truthy("error:" in out, out[-400:])
    check("F04/R03 scripts refuse an uncreatable --out/-o or final save with exit 2",
          lambda: None)


# ---------------------------------------------------------------- F05
def f05() -> None:
    tmp = scratch("fix1206_f05_")
    work = make_work(tmp)
    bad = tmp / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    for label, arg in (("missing", tmp / "nope.json"),
                       ("malformed", bad),
                       ("directory", tmp)):
        proc = run_cli(WS / "paper-skills/paper-review/scripts/enumerate_conventions.py",
                       "--work", work, "--out", tmp / f"out-{label}",
                       "--families", arg, timeout=30)
        out = no_traceback(proc)
        eq(proc.returncode, 2, f"{label} rc")
        truthy("ERROR" in out and "--families" in out, out[-400:])
    check("F05 enumerate_conventions refuses an unreadable --families", lambda: None)


# ---------------------------------------------------------------- F06
def f06() -> None:
    tmp = scratch("fix1206_f06_")
    pkg = tmp / "pkg"
    pkg.mkdir()
    (pkg / "manuscript.md").write_text("body\n", encoding="utf-8")
    (pkg / "SI-Table-1234567.xlsx").write_text("a,b\n", encoding="utf-8")

    spec = importlib.util.spec_from_file_location(
        "revision_token_fix1206",
        WS / "paper-skills/paper-revise/scripts/revision_token.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    for label, fn in (("script", mod.revision_token),
                      ("pipeline", pipe.revision_token_for_dir)):
        info = fn(pkg)
        truthy("1234567" not in info.get("tokens_seen", []),
               f"{label} tokens_seen={info.get('tokens_seen')!r}")
        truthy("1234567" not in info.get("hex_tokens", []),
               f"{label} hex_tokens={info.get('hex_tokens')!r}")
        truthy(not any("1234567" in n for n in info.get("notes", [])),
               f"{label} notes={info.get('notes')!r}")

    good = tmp / "good"
    good.mkdir()
    (good / "manuscript-0x123456789ab0.md").write_text("body\n", encoding="utf-8")
    info = mod.revision_token(good)
    truthy("0x123456789ab0" in info.get("tokens_seen", []), info)

    # An old seven-character hex ending is ordinary filename text, not a token.
    old7 = tmp / "old7"
    old7.mkdir()
    (old7 / "manuscript-a1b2c3d.md").write_text("body\n", encoding="utf-8")
    info = mod.revision_token(old7)
    truthy("a1b2c3d" not in info.get("tokens_seen", []), info)

    # The token is '0x' + the FIRST 12 lowercase hex digits, with no a-f rule:
    # leading zeros and an all-digit prefix are valid.
    digest = "12345678901234567890abcdef"
    for label, fn in (("script", mod.content_token_from_digest),
                      ("pipeline", pipe._content_token_from_digest)):
        token = fn(digest)
        eq(len(token), 14, f"{label} len")
        eq(token, "0x123456789012", f"{label} token")
        eq(fn("000123456789abcdef"), "0x000123456789", f"{label} leading zero")
    eq(mod.content_token_from_digest(digest),
       pipe._content_token_from_digest(digest), "the two generators agree")

    # The content hash must not erase a numeric identity, and it does not strip
    # an old seven-character ending; it does strip the 0x+12 token.
    for label, fn in (("script", mod.content_token_free),
                      ("pipeline", pipe._normalize_version_refs)):
        eq(fn(b"SI-Table-1234567.xlsx", []), b"SI-Table-1234567.xlsx",
           f"{label} identity kept")
        eq(fn(b"SI-Table-a1b2c3d.xlsx", []), b"SI-Table-a1b2c3d.xlsx",
           f"{label} old 7-hex kept")
        eq(fn(b"SI-Table-0x123456789abc.xlsx", []), b"SI-Table.xlsx",
           f"{label} real token stripped")

    # R02: the two sibling version-suffix regexes apply the same grammar, so a
    # numeric document identity is never merged with a different document.
    eq(pipe._doc_stem_key("main-1234567.docx"), "main-1234567", "numeric stem")
    eq(pipe._doc_stem_key("main-a1b2c3d.docx"), "main-a1b2c3d", "old 7-hex stem")
    eq(pipe._doc_stem_key("main-0x123456789abc.docx"), "main", "real token stem")
    eq(pipe._duplicate_role_key("main-1234567.docx"), "main-1234567",
       "numeric duplicate role")
    truthy(pipe._duplicate_role_key("main-1234567.docx")
           != pipe._duplicate_role_key("main.docx"), "numeric identity merged")
    eq(pipe._duplicate_role_key("main-0x123456789abc.docx"), "main",
       "real token role")
    truthy(not pipe._is_view_excluded_file("main.pdf", ["main-1234567.docx"]),
           "numeric identity PDF wrongly excluded")
    truthy(not pipe._is_view_excluded_file("main.pdf", ["main-a1b2c3d.docx"]),
           "old 7-hex PDF wrongly excluded")
    truthy(pipe._is_view_excluded_file("main.pdf", ["main-0x123456789abc.docx"]),
           "real token PDF source not excluded")

    # R01: every shipped statement of the algorithm must describe the actual
    # 0x+12 derivation, and the documented derivation must match both tools.
    for rel in (
        "paper-skills/paper-revise/scripts/revision_token.py",
        "paper-skills/paper-revise/SKILL.md",
        "paper-skills/prompts/address_issues.prompt.md",
        "paper-skills/README.md",
        "paper_refine_pipeline.py",
        "paper_pipeline_parts/p03_prompts.py",
        "paper_pipeline_parts/p05_state_corpus.py",
    ):
        text = (WS / rel).read_text(encoding="utf-8")
        truthy("first 7 hex" not in text.lower(), f"{rel} still documents first-7")
        flat = " ".join(text.split())
        truthy("0x" in flat and "12 lowercase hex" in flat,
               f"{rel} does not document the 0x+12 rule")
        truthy("7-character block" not in text,
               f"{rel} still documents the 7-character block")
    outer = "842833373bc5f8b1484f9c454048449c9443bb85278a92f318d58c38f893cae7"
    eq(mod.content_token_from_digest(outer), "0x842833373bc5", "documented rule")
    eq(pipe._content_token_from_digest(outer), "0x842833373bc5", "pipeline rule")
    check("F06/R01/R02 numeric identity, sibling regexes and token docs", lambda: None)


# ---------------------------------------------------------------- F07
def f07() -> None:
    text = (WS / "paper_docx_format.py").read_text(encoding="utf-8")
    truthy("text_diff_only_recorded_edits" in text, "docstring names the accepted path")
    truthy("hygiene" in text.lower(), "docstring names the mechanical hygiene edits")
    start = text.index("`fix` verifies itself")
    para = " ".join(text[start:text.index("\n*", start)].split())
    truthy("punctuation normalization" in para, para)
    truthy("recorded" in para, para)
    check("F07 formatter docstring names the recorded hygiene text edits", lambda: None)


# ---------------------------------------------------------------- F09
def f09() -> None:
    tmp = scratch("fix1206_f09_")
    missing = run_cli(WS / "paper_refine_pipeline.py", "status", "--root",
                      tmp / "does-not-exist", "--skip-hash", timeout=30)
    out = no_traceback(missing)
    eq(missing.returncode, 2, "missing root rc")
    truthy("pipeline root not found" in out, out[-400:])

    root = tmp / "root"
    root.mkdir()
    (root / "pipeline_config.json").write_text("{}", encoding="utf-8")
    (root / "state.json").write_text(json.dumps(
        {"version": pipe.STATE_VERSION, "runs": {}, "rounds": {},
         "pinned": [], "log": []}), encoding="utf-8")
    ok = run_cli(WS / "paper_refine_pipeline.py", "status", "--root", root,
                 "--skip-hash", timeout=30)
    eq(ok.returncode, 0, (ok.stdout + ok.stderr)[-400:])
    check("F09 a missing --root exits 2 like every other usage refusal", lambda: None)


# ---------------------------------------------------------------- F10
def f10() -> None:
    tmp = scratch("fix1206_f10_")
    src = make_source(tmp)
    policy = tmp / "policy.json"
    policy.write_text(json.dumps({
        "image_dpi": {"min_dpi": 300},
        "figure_text": {"min_pt": 7},
        "cover_letter": {},
        "page_budget": {},
        "venue_derivation_gaps": [],
        "unlink_zotero_fields_at_publish": False,
    }), encoding="utf-8")
    proc = run_cli(WS / "paper_refine_pipeline.py", "setup", "--source", src,
                   "--root", tmp / "root", "--rounds", "1", "--judges", "1",
                   "--format-policy", policy, timeout=120)
    out = no_traceback(proc)
    eq(proc.returncode, 0, out[-600:])
    truthy((tmp / "root" / "pipeline_config.json").is_file(), out[-300:])

    # A typo and a wrong-typed value are still refused at setup, through the
    # formatter's own schema.
    for bad in ({"url_stlye": "plain"}, {"image_dpi": {"min_dpi": "x"}}):
        path = tmp / "bad.json"
        path.write_text(json.dumps(bad), encoding="utf-8")
        refused = run_cli(WS / "paper_refine_pipeline.py", "setup", "--source", src,
                          "--root", tmp / "root-bad", "--format-policy", path,
                          timeout=30)
        bout = no_traceback(refused)
        eq(refused.returncode, 2, f"{bad!r} rc")
        truthy("invalid override(s)" in bout, bout[-400:])
    truthy(fmt._policy_problems({"image_dpi": {"min_dpi": 300}}) == [])
    check("F10 setup accepts the formatter's extra policy keys", lambda: None)


CHECKS = [
    ("F01 blocking special-file readers", f01),
    ("F03 count_words nested profile schema", f03),
    ("F04 uncreatable --out/-o", f04),
    ("F05 unreadable --families", f05),
    ("F06 numeric identity vs version token", f06),
    ("F07 formatter docstring", f07),
    ("F09 missing --root exit code", f09),
    ("F10 setup/formatter policy schema", f10),
]


def main() -> None:
    for name, fn in CHECKS:
        check(name, fn)


if __name__ == "__main__":
    try:
        main()
    finally:
        cleanup()
    print()
    if FAILS:
        print(f"FAIL {len(FAILS)} check(s) FAILED: " + ", ".join(FAILS))
        sys.exit(1)
    print(f"OK {len(RAN)} checks passed")
