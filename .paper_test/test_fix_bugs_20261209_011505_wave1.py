#!/usr/bin/env python3
"""Regression tests for the 2026-12-09 fix-bugs wave 1.

One `[ok ]`/`[FAIL]` line per check; every check asserts the POST-FIX
behaviour of one confirmed candidate from
debug_runs/20261209-011505/03_fix_bugs/fix_bugs_report.md.

Run: python3 .paper_test/test_fix_bugs_20261209_011505_wave1.py
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
WS = HERE.parent
SCRIPTS = WS / "paper-skills" / "paper-review" / "scripts"
sys.path.insert(0, str(WS))
sys.path.insert(0, str(SCRIPTS))

import paper_docx_format as fmt                                    # noqa: E402
import paper_refine_pipeline as pipe                                      # noqa: E402

FAILS = []


def check(name, fn):
    try:
        fn()
    except Exception as exc:                                        # noqa: BLE001
        FAILS.append(name)
        print(f"[FAIL] {name}: {type(exc).__name__}: {exc}")
    else:
        print(f"[ok ] {name}")


def run_cli(*argv, timeout=120, cwd=WS):
    return subprocess.run([sys.executable, *map(str, argv)], cwd=str(cwd),
                          capture_output=True, text=True, timeout=timeout)


def scratch(prefix):
    return Path(tempfile.mkdtemp(prefix=prefix))


def tree_cleanup(path):
    shutil.rmtree(path, ignore_errors=True)


# ---------------------------------------------------------------------------
# Helpers: minimal OOXML package + one corrupt DEFLATE member
# ---------------------------------------------------------------------------
DOC = ('<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
       'wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Hello world sample text.'
       '</w:t></w:r></w:p></w:body></w:document>')
STYLES = ('<?xml version="1.0"?><w:styles xmlns:w="http://schemas.openxmlformats.org/'
          'wordprocessingml/2006/main"><w:style w:type="paragraph" w:styleId="Normal">'
          '<w:name w:val="Normal"/></w:style></w:styles>')
HEADER = ('<?xml version="1.0"?><w:hdr xmlns:w="http://schemas.openxmlformats.org/'
          'wordprocessingml/2006/main"><w:p><w:r><w:t>H</w:t></w:r></w:p></w:hdr>')
CT = ('<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/'
      '2006/content-types"><Default Extension="xml" ContentType="application/xml"/>'
      '<Override PartName="/word/document.xml" ContentType="application/vnd.'
      'openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
RELS = ('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/'
        'package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.'
        'openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/></Relationships>')


def docx_members(extra=None):
    members = {"[Content_Types].xml": CT.encode(), "_rels/.rels": RELS.encode(),
               "word/document.xml": DOC.encode(), "word/styles.xml": STYLES.encode()}
    members.update(extra or {})
    return members


def write_docx(path, members):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return Path(path)


def corrupt_member(path, name):
    """Flip bytes in the middle of one member's DEFLATE stream."""
    data = bytearray(Path(path).read_bytes())
    idx = data.find(name.encode())
    assert idx > 0, f"local header for {name} not found"
    hdr = idx - 30
    assert data[hdr:hdr + 4] == b"PK\x03\x04"
    nlen = struct.unpack_from("<H", data, hdr + 26)[0]
    elen = struct.unpack_from("<H", data, hdr + 28)[0]
    start = hdr + 30 + nlen + elen
    for off in range(start + 1, start + 5):
        data[off] ^= 0xFF
    Path(path).write_bytes(bytes(data))
    return Path(path)


# ---------------------------------------------------------------------------
# F01-F07: review scripts
# ---------------------------------------------------------------------------
def test_f01_even_backslash_comment():
    work = scratch("f01-")
    try:
        corpus = work / "corpus"
        corpus.mkdir()
        (corpus / "main.tex.txt").write_text(
            "The real value is 0.021 here. \\\\% the retired value was 0.031 somewhere.\n")
        proc = run_cli(SCRIPTS / "extract_occurrences.py", "--work", work,
                       "--value", "0.031")
        assert proc.returncode == 0, proc.stderr
        assert "0 occurrences" in proc.stdout, proc.stdout
        # Positive control: the live prose value is still found.
        proc = run_cli(SCRIPTS / "extract_occurrences.py", "--work", work,
                       "--value", "0.021")
        assert "1 occurrences" in proc.stdout, proc.stdout
    finally:
        tree_cleanup(work)


def test_f02_even_backslash_comment_conventions():
    work = scratch("f02-")
    try:
        corpus = work / "corpus"
        corpus.mkdir()
        (corpus / "main.tex.txt").write_text(
            "We analysed samples. \\\\% an unlicensed colour analysis was retired\n")
        proc = run_cli(SCRIPTS / "enumerate_conventions.py", "--work", work,
                       "--corpus", corpus, "--min-count", "1")
        assert proc.returncode == 0, proc.stderr
        ledger = (work / "STYLE_VARIANTS.md").read_text()
        assert "unlicensed" not in ledger, "a commented-out variant entered the ledger"
        assert "analysed" in ledger, "the live occurrence was lost"
    finally:
        tree_cleanup(work)


def test_f03_reference_list_heading():
    work = scratch("f03-")
    try:
        corpus = work / "corpus"
        corpus.mkdir()
        (corpus / "main.md.txt").write_text(
            "# Reference list\n\n1. Smith J. Colour naming in tumours. Nature 2019.\n")
        proc = run_cli(SCRIPTS / "enumerate_conventions.py", "--work", work,
                       "--corpus", corpus, "--min-count", "1")
        assert proc.returncode == 0, proc.stderr
        ledger = (work / "STYLE_VARIANTS.md").read_text()
        assert "Smith J." not in ledger, "the cited title was enumerated as prose"
    finally:
        tree_cleanup(work)


def test_f04_plain_heading_after_bibliography():
    work = scratch("f04-")
    try:
        corpus = work / "corpus"
        corpus.mkdir()
        (corpus / "main.md.txt").write_text(
            "Title\n\nOur colour analysis.\n\nReferences\n\n"
            "1. Smith J. Color naming. Nature 2019.\n\nDiscussion\n\n"
            "Our colour analysis confirms the color result.\n")
        proc = run_cli(SCRIPTS / "enumerate_conventions.py", "--work", work,
                       "--corpus", corpus, "--min-count", "1")
        assert proc.returncode == 0, proc.stderr
        ledger = (work / "STYLE_VARIANTS.md").read_text()
        assert "main.md.txt | 11" in ledger, \
            "the plain Discussion section after the bibliography was blanked"
    finally:
        tree_cleanup(work)


def test_f05_non_utf8_collision():
    work = scratch("f05-")
    try:
        sub = work / "sub"
        (sub / "a").mkdir(parents=True)
        base = os.fsencode(sub)
        open(base + b"/a/x\xff.md", "wb").write(b"# One\n\ntext one\n")
        open(base + b"/a__x\xff.md", "wb").write(b"# Two\n\ntext two\n")
        proc = run_cli(SCRIPTS / "convert_corpus.py", "--submission", sub,
                       "--work", work / "out")
        assert proc.returncode == 0, proc.stderr
        assert (work / "out" / "inventory.json").is_file()
        assert (work / "out" / "inventory.md").is_file()
        assert "UnicodeEncodeError" not in proc.stderr
    finally:
        tree_cleanup(work)


def test_f06_d15_names_all_extractors():
    src = (WS / "paper-skills" / "tests" / "validate_skill.py").read_text()
    d15 = src[src.index("D15 all extractors"):]
    d15 = d15[:700]
    for name in ("enumerate_conventions.py", "manuscript_words.py",
                 "extract_acronyms.py", "extract_citations.py", "extract_numbers.py"):
        assert name in d15, f"D15 omits {name}"
    for name in ("enumerate_conventions.py", "manuscript_words.py"):
        body = (SCRIPTS / name).read_text()
        assert "reference\\s+list" in body, f"{name} lacks the Reference list heading"
    run = scratch("f06-")
    try:
        proc = run_cli(WS / "paper-skills" / "tests" / "validate_skill.py",
                       "--skill-root", WS / "paper-skills", "--run-dir", run)
        assert proc.returncode == 0, (proc.stdout + proc.stderr)[-1000:]
        assert "PASS D15 all extractors" in proc.stdout, proc.stdout[-1000:]
    finally:
        tree_cleanup(run)


def test_f07_reference_list_word_count():
    work = scratch("f07-")
    try:
        text = ("# Title\n\nAbstract\n\nWe report a short result.\n\n"
                "# Reference list\n\n1. Smith J. A long cited title with many words "
                "that must not count here at all. Nature 2019.\n")
        reflist = work / "reflist.md"
        reflist.write_text(text)
        refs = work / "references.md"
        refs.write_text(text.replace("# Reference list", "# References"))
        for path in (reflist, refs):
            proc = run_cli(SCRIPTS / "count_words.py", path,
                           "--section", "main-text", "--json")
            assert proc.returncode == 0, proc.stderr
            row = json.loads(proc.stdout)["rows"][0]
            assert row["words"] == 0, f"{path.name}: {row}"
    finally:
        tree_cleanup(work)


# ---------------------------------------------------------------------------
# F08/F11/F14: MCP packages
# ---------------------------------------------------------------------------
def _node_dir(rel):
    return WS / rel


def test_f08_retained_pid_file():
    for rel in ("mcp-docx-converter", "mcp-docx-compare"):
        index = (_node_dir(rel) / "index.js").read_text()
        assert "if (!(keepWindowsPidFile && windowsPidFile)) _removeStaging(stagingRoot);" \
            in index, f"{rel} still removes the stage holding the retained pid file"
        safety = (_node_dir(rel) / "safety.test.mjs").read_text()
        assert "retained Windows pid file survives" in safety


def test_f11_untraversable_parent():
    proc = subprocess.run(
        ["node", "--input-type=module", "-e",
         "import {finalComponentSymlink} from './containment.mjs';"
         "console.log(finalComponentSymlink('/etc/hostname/x.docx'))"],
        cwd=str(_node_dir("mcp-docx-compare")), capture_output=True, text=True,
        timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "false", proc.stdout


def test_f14_package_test_runs_safety():
    for rel in ("mcp-docx-converter", "mcp-docx-compare"):
        pkg = json.loads((_node_dir(rel) / "package.json").read_text())
        assert "safety.test.mjs" in pkg["scripts"]["test"], rel
        assert (Path(_node_dir(rel)) / "safety.test.mjs").is_file()


# ---------------------------------------------------------------------------
# F19/F25: pipeline staging and certification
# ---------------------------------------------------------------------------
def _f19_partial_root(work):
    """A 2-round root whose round 1 ran and whose round 2 is pending (partial run).

    The root freezes a copy of the pipeline at `setup` time, so `decide` below
    exercises the tree under test.  The stub agent plus the zero judge make the
    run deterministic and offline.
    """
    source = work / "source"
    (source / "raw-data").mkdir(parents=True)
    (source / "manuscript-b.md").write_text("title\n", encoding="utf-8")
    (source / "raw-data" / "data.tsv").write_text("a\tb\n", encoding="utf-8")
    root = work / "root"
    setup = run_cli(WS / "paper_refine_pipeline.py", "setup", "--source", source,
                    "--root", root, "--rounds", "2", "--judges", "1",
                    "--rewrites", "1", "--revises", "1", timeout=600)
    assert setup.returncode == 0, (setup.returncode, (setup.stdout + setup.stderr)[-600:])
    agent = json.dumps([sys.executable, str(HERE / "stub_agent.py")])
    judge = json.dumps([sys.executable, str(HERE / "test_redesign_v3.py"),
                        "--as-zero-judge"])
    run = run_cli(WS / "paper_refine_pipeline.py", "run", "--root", root,
                  "--only", "1", "--jobs", "4", "--agent-cmd", agent,
                  "--judge-agent-cmd", judge, "--retries", "0",
                  "--retry-backoff", "0", timeout=1800)
    assert run.returncode == 0, (run.returncode, (run.stdout + run.stderr)[-600:])
    return root


def test_f19_coverage_before_certification():
    # The scoped coverage list must be derived BEFORE certification (F19).
    src = (WS / "paper_pipeline_parts" / "p12_conflicts_decide.py").read_text()
    cov = src.index('_coverage_failures = judge_conflict_coverage_failures('
                    'ctx, int(final["round"]))')
    cert = src.index("certification = decide_certification(")
    assert cov < cert, "coverage failures are still derived after certification"
    between = src[cov:cert]
    assert "if not provisional:" in between, \
        "a provisional/auto-promoted answer is blocked by an expected missing report"
    # R01: a PARTIAL run records the TODO's full 1..R audit scope, not only the
    # last decided round; a pre-registered STOP keeps the scoped record.
    work = scratch("f19-")
    try:
        root = _f19_partial_root(work)
        dec = run_cli(WS / "paper_refine_pipeline.py", "decide", "--root", root, timeout=900)
        decision = json.loads((root / "reports" / "decision.json").read_text())
        todo = (root / "reports" / "JUDGE_CONFLICTS_TODO.md").read_text()
        assert "## Round 2 — NOT AUDITED" in todo, todo[-500:]
        assert dec.returncode == 5, (dec.returncode, (dec.stdout + dec.stderr)[-500:])
        assert decision["certification"]["certified"] is False, decision["certification"]
        assert decision["judge_conflicts"]["ok"] is False, decision["judge_conflicts"]
        assert any("round 2" in str(f) for f in decision["judge_conflicts"]["failures"]), \
            decision["judge_conflicts"]
        # The same root with a pre-registered stop at round 1 is a deliberate
        # FINAL answer: the unrun round is out of scope, so the record is ok and
        # certification must not contradict it (F19's original split).
        stop_root = work / "root-stop"
        shutil.copytree(root, stop_root, symlinks=True)
        state_path = stop_root / "state.json"
        state = json.loads(state_path.read_text())
        state["stopped_early"] = {
            "after_round": 1, "planned_rounds": 2, "no_progress_streak": 1,
            "rule": "--stop-after-no-progress 1",
            "reason": "pre-registered stop for the F19 record check",
            "at": "2026-12-08T19:31:00+00:00"}
        state_path.write_text(json.dumps(state))
        dec_stop = run_cli(WS / "paper_refine_pipeline.py", "decide", "--root", stop_root,
                           timeout=900)
        decision = json.loads((stop_root / "reports" / "decision.json").read_text())
        assert dec_stop.returncode == 0, (
            dec_stop.returncode, (dec_stop.stdout + dec_stop.stderr)[-500:])
        assert decision["certification"]["certified"] is True, decision["certification"]
        assert decision["judge_conflicts"]["ok"] is True, decision["judge_conflicts"]
        assert (decision.get("stopped_early") or {}).get("after_round") == 1, \
            decision.get("stopped_early")
    finally:
        tree_cleanup(work)


def test_f25_staging_symlink_guards():
    p08 = (WS / "paper_pipeline_parts" / "p08_selection_driver.py").read_text()
    p12 = (WS / "paper_pipeline_parts" / "p12_conflicts_decide.py").read_text()
    assert p08.count("if tmp.is_symlink() or tmp.exists():") == 2, p08.count(
        "if tmp.is_symlink() or tmp.exists():")
    assert p12.count("if tmp.is_symlink() or tmp.exists():") >= 2, p12.count(
        "if tmp.is_symlink() or tmp.exists():")


# ---------------------------------------------------------------------------
# F26/F28/F30/F31/F34: DOCX formatter
# ---------------------------------------------------------------------------
def test_f26_corrupt_deflate_commands():
    work = scratch("f26-")
    try:
        ok = write_docx(work / "ok.docx", docx_members())
        bad = corrupt_member(write_docx(work / "bad.docx", docx_members()),
                             "word/document.xml")
        cases = [
            (("zotero-check", bad), 1, "unreadable DOCX"),
            (("scan-figures", ok, "--from-docx", bad), 2, "cannot read"),
            (("zotero-refresh", bad, "--out", work / "out.docx"), 1, "unreadable DOCX"),
            (("repair-layout", bad, "--out", work / "fixed.docx"), 1, "unreadable DOCX"),
        ]
        for argv, rc, needle in cases:
            proc = run_cli(WS / "paper_docx_format.py", *argv)
            out = proc.stdout + proc.stderr
            assert proc.returncode == rc, (argv, proc.returncode, out[-500:])
            assert needle in out, (argv, out[-500:])
            assert "Traceback" not in out, (argv, out[-500:])
    finally:
        tree_cleanup(work)


def test_f28_readers_survive_corrupt_deflate():
    work = scratch("f28-")
    try:
        cases = [
            ("docx_style_ids", "word/styles.xml"),
            ("docx_style_name_map", "word/styles.xml"),
            ("docx_front_matter_report", "word/document.xml"),
        ]
        for fn, part in cases:
            path = corrupt_member(
                write_docx(work / f"{fn}.docx", docx_members()), part)
            result = getattr(fmt, fn)(path)
            assert result in ([], {}), (fn, result)
        path = corrupt_member(
            write_docx(work / "cover_letter.docx",
                       docx_members({"word/header1.xml": HEADER.encode()})),
            "word/header1.xml")
        assert fmt.cover_letter_stamp_rows(
            path, {"cover_letter": {"manuscript_furniture_hashes": ["deadbeef"]}}) == []
    finally:
        tree_cleanup(work)


def test_f30_quoted_gt_in_wt_tag():
    para = ('<w:p><w:r><w:t w:rsidR="a>b" xml:space="preserve">old text</w:t>'
            '</w:r></w:p>')
    start, end, _ = list(fmt._iter_wt_elements(para))[0]
    out = fmt._set_wt_text(para, start, end, "new text")
    assert out.startswith('<w:t w:rsidR="a>b"'), out
    ET.fromstring('<root xmlns:w="http://schemas.openxmlformats.org/'
                  'wordprocessingml/2006/main">' + out + "</root>")


def test_f31_non_finite_style_limit_exits_2():
    work = scratch("f31-")
    try:
        ok = write_docx(work / "ok.docx", docx_members())
        policy = work / "policy.json"
        policy.write_text(json.dumps(
            {"style_limits": {"paragraph_words": 1e400,
                              "sentence_words": {"body": float("inf")}}}))
        proc = run_cli(WS / "paper_docx_format.py", "scan", ok, "--policy", policy)
        out = proc.stdout + proc.stderr
        assert proc.returncode == 2, (proc.returncode, out[-500:])
        assert "style_limits.paragraph_words" in out, out[-500:]
        assert "Traceback" not in out, out[-500:]
    finally:
        tree_cleanup(work)


def test_f34_hyphenated_furniture_part():
    work = scratch("f34-")
    try:
        header = HEADER.encode()
        want = hashlib.sha256(header).hexdigest()
        for part in ("word/header-venue-default.xml",
                     "word/header_venue_default.xml"):
            out = work / part.split("/")[1] / "cover_letter.docx"
            out.parent.mkdir(parents=True, exist_ok=True)
            path = write_docx(out, docx_members({part: header}))
            rows = fmt.cover_letter_stamp_rows(
                path, {"cover_letter": {"manuscript_furniture_hashes": [want]}})
            assert [r["rule"] for r in rows] == ["FMT-CL1"], (part, rows)
    finally:
        tree_cleanup(work)


# ---------------------------------------------------------------------------
# F36/F37/F39: CLI error paths
# ---------------------------------------------------------------------------
def test_f36_env_closure_bad_parent():
    proc = run_cli(WS / "scripts" / "env_test_closure.py",
                   "/proc/nonexistent-dir/x.txt")
    out = proc.stdout + proc.stderr
    assert proc.returncode == 1, (proc.returncode, out[-400:])
    assert "error: could not write" in out, out[-400:]
    assert "Traceback" not in out, out[-400:]


def test_f37_broken_redline_import():
    work = scratch("f37-")
    try:
        mods = work / "mods"
        mods.mkdir()
        (mods / "python_redlines.py").write_text('raise RuntimeError("broken install")\n')
        code = (
            "import sys; sys.path.insert(0, %r)\n"
            "import paper_refine_pipeline as p\n"
            "r = p._redlines_inproc(p.Path('/tmp/a.docx'), p.Path('/tmp/b.docx'),"
            " p.Path('/tmp/o.docx'))\n"
            "print(r.get('ok'), r.get('backend'))\n" % str(WS))
        env = dict(os.environ, PYTHONPATH=str(mods))
        proc = subprocess.run([sys.executable, "-c", code], cwd=str(WS),
                              capture_output=True, text=True, timeout=120, env=env)
        out = proc.stdout + proc.stderr
        assert proc.returncode == 0, out[-600:]
        assert "False python-redlines" in proc.stdout, proc.stdout
        assert "RuntimeError" not in proc.stderr, proc.stderr
    finally:
        tree_cleanup(work)


def test_f39_run_all_bad_logs():
    proc = run_cli(WS / ".paper_test" / "run_all.py", "--only",
                   "test_pairwise_scores.py", "--logs",
                   "/proc/nonexistent-dir/logs", "--engine", "python", "-j", "1")
    out = proc.stdout + proc.stderr
    assert proc.returncode == 2, (proc.returncode, out[-400:])
    assert "cannot be written" in out, out[-400:]
    assert "Traceback" not in out, out[-400:]


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            check(name, fn)
    if FAILS:
        print(f"\n{len(FAILS)} check(s) FAILED: {', '.join(sorted(FAILS))}")
        return 1
    print("\nAll fix-bugs 20261209 wave-1 checks PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
