#!/usr/bin/env python3
"""Regression tests for the 2026-12-07 fix-bugs wave 1.

One `[ok ]`/`[FAIL]` line per check; every check asserts the POST-FIX
behaviour of one confirmed candidate from
debug_runs/20261207-071815/03_fix_bugs/fix_bugs_report.md.

Run: python3 .paper_test/test_fix_bugs_20261207_wave1.py
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time
import types
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
WS = HERE.parent
SCRIPTS = WS / "paper-skills" / "paper-review" / "scripts"
REV_SCRIPTS = WS / "paper-skills" / "paper-revise" / "scripts"
sys.path.insert(0, str(WS))
sys.path.insert(0, str(SCRIPTS))

import paper_refine_pipeline as pipe
import paper_docx_format as fmt
import count_words as cw
import extract_numbers as en
import evidence_names as ev

FAILS = []


def check(name, fn):
    try:
        fn()
    except Exception as exc:                                        # noqa: BLE001
        FAILS.append(name)
        print(f"[FAIL] {name}: {type(exc).__name__}: {exc}")
    else:
        print(f"[ok ] {name}")


def eq(got, want, label=""):
    assert got == want, f"{label} got {got!r}, want {want!r}"


def run_cli(*argv, timeout=60, cwd=WS):
    return subprocess.run([sys.executable, *map(str, argv)], cwd=str(cwd),
                          capture_output=True, text=True, timeout=timeout)


def scratch(prefix):
    return Path(tempfile.mkdtemp(prefix=prefix))


# ---------------------------------------------------------------------------
# MCP servers: F02/F03/F04/F05/F06/F07
# ---------------------------------------------------------------------------
def test_mcp_node_suites():
    print("\n== MCP servers (node) ==")
    if shutil.which("node") is None:
        check("node is installed (MCP regression tests)", lambda: (_ for _ in ()).throw(
            AssertionError("node is not on PATH")))
        return
    for rel, args in (("mcp-docx-converter", ["containment.test.mjs"]),
                      ("mcp-docx-converter", ["safety.test.mjs"]),
                      ("mcp-docx-compare", ["containment.test.mjs"]),
                      ("mcp-docx-compare", ["safety.test.mjs"]),
                      ("scripts", ["install-codex-mcp.test.mjs"])):
        def _run(rel=rel, args=args):
            proc = subprocess.run(["node", *args], cwd=str(WS / rel),
                                  capture_output=True, text=True, timeout=120)
            assert proc.returncode == 0, (proc.stdout + proc.stderr)[-600:]
        check(f"node {'/'.join(args)} in {rel}", _run)


# ---------------------------------------------------------------------------
# DOCX / Markdown / TeX / number rules: F08-F14
# ---------------------------------------------------------------------------
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def test_f08_visible_nodes():
    print("\n== DOCX visibility walkers ==")
    paragraph = ET.fromstring(
        '<w:p xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:r><w:t>keep</w:t></w:r>'
        '<w:del><w:r><w:delText>deleted</w:delText></w:r></w:del></w:p>')
    texts = [n.text for n in pipe._docx_visible_nodes(paragraph)
             if n.tag in (W + "t", W + "delText")]
    check("F08 the pipeline walker does not count a tracked deletion",
          lambda: eq(texts, ["keep"]))
    run = ET.fromstring(
        '<w:r xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:rPr><w:specVanish/></w:rPr><w:t>x</w:t></w:r>')
    check("F08 the skill walker hides w:specVanish text",
          lambda: eq(cw._docx_run_hidden(run), True))


def test_f09_markdown_fence():
    print("\n== Markdown fences ==")
    text = "before\n````\ncode\n````\nafter prose\n"
    want = "before\n\n\n\nafter prose\n"
    check("F09 the pipeline keeps prose after a legal 4-backtick fence",
          lambda: eq(pipe._strip_markdown_nonprose(text), want))
    check("F09 pipeline and skill blank the same fence",
          lambda: eq(pipe._strip_markdown_nonprose(text),
                     cw.strip_markdown_nonprose(text)))


def test_f10_auc_prose():
    print("\n== AUC prose extraction ==")
    aucs = [pat for label, pat in en.LABEL_PATTERNS if label == "AUC"]

    def first(text):
        return next((m for pat in aucs if (m := pat.search(text))), None)

    check("F10 prose AUC keeps a scientific exponent",
          lambda: eq(first("AUC was 1.2e3").group(1), "1.2e3"))
    check("F10 a single-digit count noun is not an AUC",
          lambda: eq(first("AUC of 5 patients"), None))
    check("F10 a normal prose AUC still extracts",
          lambda: eq(first("an AUC of 0.72").group(1), "0.72"))


def test_f11_include_depth():
    print("\n== TeX include chain ==")
    base = scratch("f11_")
    for i in range(1200):
        (base / f"a{i}.tex").write_text(
            f"word{i} " + (f"\\input{{a{i + 1}}}" if i < 1199 else ""))

    def _go():
        out = cw._tex_expand_includes((base / "a0.tex").read_text(), base,
                                      source=base / "a0.tex")
        assert len(out) < cw.TEX_MAX_EXPANDED_CHARS
    check("F11 a 1200-file include chain is capped, not RecursionError", _go)


def test_f12_fifo():
    print("\n== FIFO in WORK/corpus ==")
    work = scratch("f12_")
    (work / "corpus").mkdir()
    (work / "corpus" / "ms.txt").write_text("The AUC was 0.9.\n")
    os.mkfifo(work / "corpus" / "pipe.txt")
    for name, args in (
            ("extract_numbers.py", []),
            ("extract_citations.py", []),
            ("extract_acronyms.py", []),
            ("extract_occurrences.py", ["--term", "AUC"])):
        def _go(name=name, args=args):
            proc = run_cli(SCRIPTS / name, "--work", work, *args, timeout=20)
            assert proc.returncode == 0, (proc.stdout + proc.stderr)[-400:]
            assert "not a regular file" in (proc.stdout + proc.stderr)
        check(f"F12 {name} skips a FIFO instead of blocking", _go)


def test_f13_math_env():
    print("\n== unclosed display math ==")
    src = "\\begin{equation}\nx = 1\n"
    check("F13 the skill blanks an unclosed environment to EOF",
          lambda: eq(cw.blank_math_environments(src),
                     pipe.blank_math_environments(src)))
    check("F13 an unclosed equation body is not prose",
          lambda: eq(cw.blank_math_environments(src).strip(), ""))


def test_f14_rtf():
    print("\n== RTF manuscript ==")
    d = scratch("f14_")
    (d / "paper.rtf").write_text("{\\rtf1\\ansi Some text.}")
    proc = run_cli(SCRIPTS / "count_words.py", d / "paper.rtf")
    check("F14 an .rtf is refused as a binary document",
          lambda: (eq(proc.returncode != 0, True),
                   eq("binary document" in proc.stderr, True),
                   eq("Traceback" in proc.stderr, False)))


# ---------------------------------------------------------------------------
# Skill extractors: F15-F18
# ---------------------------------------------------------------------------
def test_f15_flattened_name():
    print("\n== flattened evidence names ==")
    rx = re.compile(r"$^")
    check("F15 a submission file named raw-data__* is not evidence",
          lambda: eq(ev.is_evidence("raw-data__notes.md", rx, rx), False))
    check("F15 a real raw-data/ file is still evidence",
          lambda: eq(ev.is_evidence("raw-data/table1.txt", rx, rx), True))


def test_f16_variants_validation():
    print("\n== malformed variants/families ==")
    d = scratch("f16_")
    (d / "corpus").mkdir()
    (d / "corpus" / "ms.txt").write_text("The AUC was 0.9.\n")
    bad = d / "bad.json"
    bad.write_text(json.dumps({"canonical": "x", "variants": 5}))
    proc = run_cli(SCRIPTS / "extract_occurrences.py", "--work", d,
                   "--variants-file", bad)
    check("F16 a scalar variants member is a clean exit-2 refusal",
          lambda: (eq(proc.returncode, 2),
                   eq("must be a list" in (proc.stdout + proc.stderr), True),
                   eq("TypeError" in proc.stderr, False)))
    bad2 = d / "bad2.json"
    bad2.write_text(json.dumps([{"family": "x", "variants": "color"}]))
    proc2 = run_cli(SCRIPTS / "enumerate_conventions.py", "--work", d,
                    "--families", bad2)
    check("F16 a string variants member is a clean exit-2 refusal",
          lambda: (eq(proc2.returncode, 2),
                   eq("non-empty strings" in (proc2.stdout + proc2.stderr), True)))


def test_f17_occurrence_names():
    print("\n== occurrence artifact names ==")
    d = scratch("f17_")
    (d / "corpus").mkdir()
    (d / "corpus" / "ms.txt").write_text("C++ and C# and C.\n")
    for term in ("C++", "C#"):
        run_cli(SCRIPTS / "extract_occurrences.py", "--work", d, "--term", term)
    files = sorted((d).glob("occurrences_*.json"))
    check("F17 C++ and C# runs do not overwrite one another",
          lambda: eq(len(files), 2, str(files)))


def test_f18_huge_base():
    print("\n== huge base word count ==")
    d = scratch("f18_")
    (d / "ms.md").write_text("Plain prose.\n")
    proc = run_cli(SCRIPTS / "count_words.py", d / "ms.md",
                   "--base-abstract", "1" + "0" * 400)
    check("F18 a huge base is a clean exit-2 refusal, not OverflowError",
          lambda: (eq(proc.returncode, 2),
                   eq("too large" in proc.stderr, True),
                   eq("Traceback" in proc.stderr, False)))


# ---------------------------------------------------------------------------
# revision token / pipeline guards: F19-F24
# ---------------------------------------------------------------------------
def test_f19_empty_verify():
    print("\n== empty revision token ==")
    d = scratch("f19_")
    empty = d / "empty"
    empty.mkdir()
    proc = run_cli(REV_SCRIPTS / "revision_token.py", empty, "--verify", "")
    check("F19 --verify '' does not certify an empty package",
          lambda: eq(proc.returncode, 1))


def test_f20_scalar_counts():
    print("\n== non-object counts_by_status ==")
    root = scratch("f20_")
    runs = root / "runs"
    runs.mkdir()
    sb = runs / "r1_a2_revise"
    (sb / "revised").mkdir(parents=True)
    (sb / "revised" / "revision_report.json").write_text(json.dumps(
        {"counts_by_status": ["x"], "rows": []}))
    ctx = types.SimpleNamespace(runs_dir=runs, root=root, state={}, cfg={})
    old = pipe.champion_producing_run
    pipe.champion_producing_run = lambda ctx, final: {
        "id": "r1_a2_revise", "kind": "revise"}
    try:
        info = pipe.collect_open_review_items(ctx, {"round": 1})
    finally:
        pipe.champion_producing_run = old
    check("F20 a scalar counts member fails closed with info['error']",
          lambda: (eq(bool(info.get("error")), True),
                   eq(info.get("report_unreadable"), True)))


def test_f21_state_infinity():
    print("\n== non-finite state version ==")
    root = scratch("f21_")
    (root / "runs").mkdir()
    (root / "reports").mkdir()
    (root / "pipeline_config.json").write_text("{}")
    (root / "state.json").write_text(json.dumps(
        {"version": "Infinity", "runs": {}, "rounds": {}, "pinned": [], "log": []}))
    ctx = pipe.Ctx(root)

    def _go():
        with contextlib.redirect_stderr(io.StringIO()):
            ctx.load(need_cfg=False)
        eq(ctx.state.get("version"), pipe.STATE_VERSION)
    check("F21 Ctx.load falls back on int(inf) instead of OverflowError", _go)


def test_f22_nonfinite_floor():
    print("\n== non-finite defect floor ==")
    old_c = pipe.round_candidate_ids_run
    old_f = pipe.tiebreak_defect_floor_of
    pipe.round_candidate_ids_run = lambda ctx, r: []
    pipe.tiebreak_defect_floor_of = lambda ctx: 7
    try:
        sel_inf = pipe.select_champion(object(), 1, {"stats": {}, "base_rep": None},
                                       floor=float("inf"))
        sel_zero = pipe.select_champion(object(), 1, {"stats": {}, "base_rep": None},
                                        floor=0)
    finally:
        pipe.round_candidate_ids_run = old_c
        pipe.tiebreak_defect_floor_of = old_f
    # With no candidates both rankings are [] for ANY floor, so asserting the
    # ranking alone (the old check) could not observe the fallback. The
    # recorded tiebreak.floor is the observable that distinguishes them: a
    # regression that stopped falling back would record inf here (F25).
    check("F22 select_champion falls back on a non-finite floor",
          lambda: (eq(sel_inf.get("tiebreak", {}).get("floor"), 7),
                   eq(sel_zero.get("tiebreak", {}).get("floor"), 0)))


def test_f23_nonfinite_rounds():
    print("\n== non-finite rounds ==")
    check("F23 config_rounds falls back on inf",
          lambda: eq(pipe.config_rounds(cfg={"rounds": float("inf")}),
                     len(pipe.DEFAULTS["rewrites"]) or 1))


def test_f24_owner_only_marker():
    print("\n== interrupted setup marker ==")
    root = scratch("f24_")
    (root / pipe.SETUP_OWNER).write_text("a" * 32 + "\n")
    (root / "runs").mkdir()
    marker = root / pipe.SETUP_MARKER
    check("F24 a valid owner without the marker is an interrupted setup",
          lambda: eq(pipe._interrupted_setup_marker(root, marker), True))

    def _write():
        pipe._write_setup_marker(root, marker)
        eq(marker.is_file(), True)
        eq((root / pipe.SETUP_OWNER).is_file(), True)
        eq(pipe._interrupted_setup_marker(root, marker), True)
    check("F24 the marker pair is written atomically and still validates", _write)


# ---------------------------------------------------------------------------
# DOCX format / selfcheck / audit guards: F25-F31
# ---------------------------------------------------------------------------
def _corrupt_deflate_docx(dirp: Path) -> Path:
    good = dirp / "good.docx"
    with zipfile.ZipFile(good, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml",
                   "<w:document>" + ("abcdef" * 200) + "</w:document>")
    raw0 = good.read_bytes()
    with zipfile.ZipFile(good) as z:
        zi = z.getinfo("word/document.xml")
        off = zi.header_offset
        nlen = struct.unpack_from("<H", raw0, off + 26)[0]
        elen = struct.unpack_from("<H", raw0, off + 28)[0]
        data_off = off + 30 + nlen + elen
    raw = bytearray(raw0)
    raw[data_off] ^= 0xFF                       # zlib.error, not a CRC failure
    bad = dirp / "bad.docx"
    bad.write_bytes(bytes(raw))
    return bad


def test_f25_corrupt_deflate():
    print("\n== corrupt DEFLATE member ==")
    d = scratch("f25_")
    bad = _corrupt_deflate_docx(d)

    def _analyse():
        row = fmt.analyse_package(bad, {})
        eq(row.get("by_rule", {}).get("FMT-X1"), 1)
    check("F25 analyse_package reports FMT-X1 instead of raising zlib.error",
          _analyse)
    check("F25 fix_package refuses instead of raising zlib.error",
          lambda: eq(fmt.fix_package(bad, d / "out.docx", {}).get("ok"), False))
    check("F25 validate_docx_parts reports instead of raising zlib.error",
          lambda: eq(fmt.validate_docx_parts(bad).get("ok"), False))


def test_f26_unreadable_field():
    print("\n== unreadable selfcheck directory ==")
    d = scratch("f26_")
    sb = d / "judge_tok9_j1"
    (sb / "judge_review").mkdir(parents=True)
    (sb / "scores.json").write_text(json.dumps(
        {"run_id": "judge_tok9_j1", "target_id": "tok9",
         "comparisons": [{"opponent_label": "v1", "score": 0}]}))
    (sb / "judge_review" / "inventory.md").write_text("# inventory\n")
    (sb / pipe.MARKER_FILE).write_text(json.dumps(
        {"stage": "judge", "run_id": "judge_tok9_j1", "status": "complete"}))
    field = sb / "field"
    field.mkdir()
    (field / "lbl").mkdir()
    os.chmod(field, 0)
    try:
        ok, errs, _warns = pipe.sandbox_selfcheck(sb, "judge", "judge_tok9_j1", 0)
    finally:
        os.chmod(field, 0o700)
    check("F26 an unreadable field/ is a named error, not PermissionError",
          lambda: (eq(ok, False),
                   eq(any("field/ cannot be listed" in e for e in errs), True)))


def test_f27_f28_f29():
    print("\n== repair-ledger validators ==")
    d = scratch("f27_")
    # F28: the row validator strips, so the count must strip too.
    rows = [{"id": "C1", "action": "corrected ", "verdict": "confirmed"}]
    doc = {"counts": {"input": 1, "kept": 0, "corrected": 1, "rejected": 0}}
    check("F28 a whitespace-padded action counts as 'corrected'",
          lambda: eq(pipe._repair_counts_problems(
              doc, rows, "ledger.json",
              ("input", "kept", "corrected", "rejected")), []))

    # F27/F29: scalar members must not raise out of the validators.
    sb = d / "sb"
    (sb / "concern_repair").mkdir(parents=True)
    (sb / "response_repair").mkdir(parents=True)
    audit = {"rows": [{"id": "C1", "verdict": "defective", "defects": 5}]}
    ledger = {"counts": {"input": 1, "kept": 0, "corrected": 1, "merged": 0,
                         "dropped": 0, "rejected": 0},
              "rows": [{"id": "C1", "verdict": "confirmed", "action": "corrected",
                        "reason": "checked the source", "evidence": "x"}]}
    (sb / pipe.CONCERN_REPAIR_LEDGER_REL).write_text(json.dumps(ledger))
    check("F27 a scalar audit defects member does not raise",
          lambda: isinstance(pipe.concern_repair_ledger_problems(
              sb, audit, [{"id": "C1"}], [{"id": "C1"}]), list))
    resp_ledger = {"counts": {"input": 1, "kept": 0, "corrected": 1,
                              "rejected": 0},
                   "rows": [{"id": "C1", "verdict": "confirmed",
                             "action": "corrected",
                             "reason": "checked the letter", "evidence": "x"}]}
    (sb / pipe.RESPONSE_REPAIR_LEDGER_REL).write_text(json.dumps(resp_ledger))
    check("F27 a scalar response defects member does not raise",
          lambda: isinstance(pipe.response_repair_ledger_problems(
              sb, audit, ["C1"]), list))
    check("F29 _rows_by_id tolerates a scalar member",
          lambda: eq(pipe._rows_by_id(5), {}))
    check("F29 _list_member tolerates a scalar member",
          lambda: eq(pipe._list_member({"rows": 5}, "rows", "x")[0], []))

    # The F29 repair-postcheck summary read must go through the same guard: a
    # scalar response-audit `rows` member used to raise TypeError out of a
    # validator that is supposed to REPORT the malformed artifact.
    sb2 = d / "sb2"
    (sb2 / "response_audit").mkdir(parents=True)
    (sb2 / "response_repair").mkdir(parents=True)
    (sb2 / pipe.RESPONSE_AUDIT_JSON_REL).write_text(json.dumps({"rows": 5}))
    (sb2 / pipe.RESPONSE_REPAIR_LEDGER_REL).write_text(
        json.dumps({"rows": [], "residual": None}))
    _rec = {"id": "A2_r1", "kind": "response", "round": 1,
            "sandbox": str(sb2)}
    _aud_rec = {"id": "audit", "kind": "response_audit", "round": 1,
                "sandbox": str(sb2)}

    class _Ctx:
        def sandbox_of(self, r):
            return Path(r["sandbox"])

        def run(self, rid):
            return _aud_rec if rid == pipe.rid_response_audit(1) else None

    _stubs = {
        "marker_json": lambda sandbox, kind: {},
        "_marker_checks": lambda *a, **k: None,
        "structured_output_problems": lambda ctx, rec: [],
        "inherited_structured_output_notes": lambda ctx, rec: [],
        "journal_concern_ledger": lambda p: {},
        "_journal_concern_source": lambda ctx, r: d / "journal.json",
        "response_repair_ledger_problems": lambda sb, audit, ids: [],
        "response_repair_scope_problems": lambda sb, rows: [],
        "input_mismatches": lambda ctx, rec: [],
    }
    _saved = {}
    try:
        for _name, _fn in _stubs.items():
            _saved[_name] = getattr(pipe, _name)
            setattr(pipe, _name, _fn)
        _ok, _errs, _warns, _ = pipe.postcheck_response_repair(_Ctx(), _rec)
    finally:
        for _name, _fn in _saved.items():
            setattr(pipe, _name, _fn)
    check("F29 a scalar response-audit rows member does not raise",
          lambda: (eq(_ok, False),
                   eq(any("must be a list" in e for e in _errs), True)))


def test_f30_brace_junk():
    print("\n== MCP brace-leading junk ==")
    d = scratch("f30_")
    server = d / "fake_mcp.py"
    server.write_text(
        "import sys, json\n"
        "def send(o):\n"
        "    sys.stdout.write(json.dumps(o)+'\\n'); sys.stdout.flush()\n"
        "for line in sys.stdin:\n"
        "    try: msg=json.loads(line)\n"
        "    except Exception: continue\n"
        "    if msg.get('method')=='initialize':\n"
        "        send({'jsonrpc':'2.0','id':msg['id'],'result':"
        "{'protocolVersion':'2025-06-18','capabilities':{},"
        "'serverInfo':{'name':'fake','version':'1'}}})\n"
        "    elif msg.get('method')=='tools/call':\n"
        "        for i in range(200000):\n"
        "            sys.stdout.write('{\"unterminated junk %d\\n' % i)\n"
        "        sys.stdout.flush(); break\n")
    started = time.monotonic()
    res = pipe.mcp_stdio_tool_call(
        {"command": sys.executable, "args": [str(server)]}, "x", {}, timeout=4)
    elapsed = time.monotonic() - started
    check("F30 brace-leading malformed lines charge the junk budget",
          lambda: (eq(res.get("ok"), False),
                   eq("flooded" in str(res.get("error")), True),
                   eq(elapsed < 3.5, True, f"elapsed={elapsed:.2f}s")))


def test_f31_guideline_symlink():
    print("\n== symlinked guideline ==")
    root = scratch("f31_")
    pristine = root / "pristine"
    pristine.mkdir()
    target = root / "target.md"
    target.write_text("x")
    (pristine / pipe.README_REVISION_GUIDELINE_NAME).symlink_to(target)
    ctx = types.SimpleNamespace(root=root, pristine=pristine, cfg={}, state={})
    gl = pipe.load_paper_refine_guideline(ctx)
    check("F31 a symlinked guideline is found-but-unread with a problem",
          lambda: (eq(gl.get("found"), True), eq(gl.get("path"), None),
                   eq(bool(gl.get("problems")), True)))
    setup_src = (WS / "paper_pipeline_parts" / "p09_setup.py").read_text()
    check("F31 setup never builds Path(None) for that guideline",
          lambda: (eq("if _gl_path:" in setup_src, True),
                   eq("the guideline was not read" in setup_src, True)))


# ---------------------------------------------------------------------------
# Redline / conflict / token rewrite: F33-F36
# ---------------------------------------------------------------------------
def test_f33_utf16_namespaces():
    print("\n== UTF-16 document.xml namespaces ==")
    d = scratch("f33_")
    xml = ('<?xml version="1.0" encoding="UTF-16" standalone="yes"?>'
           '<w:document '
           'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
           'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
           'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
           'mc:Ignorable="w14"><w:body><w:p><w:r><w:t>x</w:t></w:r></w:p>'
           '</w:body></w:document>')
    path = d / "u16.docx"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", xml.encode("utf-16"))
    raw, root = pipe._docx_root(path)
    out = pipe._serialize_document(root, raw)
    check("F33 a UTF-16 root keeps the namespace mc:Ignorable names",
          lambda: (eq(b"xmlns:w14" in out, True),
                   eq(b"Ignorable" in out, True)))
    # A prefix may be named ONLY by mc:Choice/@Requires (no Ignorable, and no
    # element/attribute uses it); ElementTree drops that declaration too.
    xml2 = ('<?xml version="1.0" encoding="UTF-16" standalone="yes"?>'
            '<w:document '
            'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
            'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
            'xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml">'
            '<w:body><w:p><w:r><w:t>x</w:t></w:r></w:p>'
            '<mc:AlternateContent><mc:Choice Requires="w15"/>'
            '</mc:AlternateContent></w:body></w:document>')
    path2 = d / "u16_requires.docx"
    with zipfile.ZipFile(path2, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", xml2.encode("utf-16"))
    raw2, root2 = pipe._docx_root(path2)
    out2 = pipe._serialize_document(root2, raw2)
    check("F33 a UTF-16 root keeps a namespace only mc:Choice/@Requires names",
          lambda: (eq(b"xmlns:w15" in out2, True),
                   eq(b'Requires="w15"' in out2, True)))


def test_f34_redline_cmd():
    print("\n== --redline-cmd argv validation ==")
    check("F34 a non-string argv element cannot raise out of _argv_from_template",
          lambda: eq(pipe._argv_from_template([1, "{base}"], Path("/b"),
                                              Path("/r"), Path("/o")),
                     ["1", "/b"]))
    for rel in ("p13_redlines.py", "p14_tracking.py"):
        text = (WS / "paper_pipeline_parts" / rel).read_text()
        check(f"F34 {rel} rejects a non-string argv element with exit 2",
              lambda text=text: eq(
                  "all(isinstance(tok, str) and tok for tok in cmd_template)" in text,
                  True))


def test_f35_judge_merge():
    print("\n== judge-conflict pair canonicalization ==")
    mech = [{"kind": "numbers", "member": "v1", "opponent": "v2",
             "subject": "numbers:1+2", "summary": "mechanical", "judges": ["j1"]}]
    llm = [{"kind": "numbers", "member": "v2", "opponent": "v1",
            "subject": "numbers:1+2", "summary": "a longer summary",
            "judges": ["j2"]}]
    merged = pipe._merge_judge_conflicts(mech, llm)
    check("F35 a swapped member/opponent echo merges into ONE row",
          lambda: (eq(len(merged), 1),
                   eq(sorted(merged[0].get("judges") or []), ["j1", "j2"])))


def test_f36_token_refs():
    print("\n== token reference rewrite ==")
    d = scratch("f36_")
    (d / "main.tex").write_text(
        "\\addbibresource[location={local}]{refs}\n"
        "\\lstinputlisting[language={[LaTeX]TeX}]{main}\n")
    (d / "refs.bib").write_text("@x{}\n")
    pipe._rewrite_token_refs(d, {
        "refs.bib": "refs-0xabcdef012345.bib",
        "main.tex": "main-0xabcdef012345.tex"})
    got = (d / "main.tex").read_text()
    check("F36 a braced optional argument does not hide the real filename group",
          lambda: (eq("{refs-0xabcdef012345}" in got, True),
                   eq("{main-0xabcdef012345}" in got, True)))


# ---------------------------------------------------------------------------
# Documentation / CLI text: F38-F45
# ---------------------------------------------------------------------------
def test_docs():
    print("\n== documentation and help text ==")
    p17 = (WS / "paper_pipeline_parts" / "p17_cli.py").read_text()
    check("F38 retry --run advertises the real revise run id",
          lambda: (eq("r2_a2_review" in p17, False),
                   eq("r2_a2_revise" in p17, True)))
    readme = (WS / "README.md").read_text()
    check("F39 --stop-after-no-progress documents a no-gain challenger",
          lambda: eq("no measurable improvement over the round's own base" in readme,
                     True))
    pipe_src = (WS / "paper_refine_pipeline.py").read_text()
    check("F40 the round-1 field doc includes the accepted repair",
          lambda: (eq("R_r accepted repairs" in pipe_src, True),
                   # The exact sentence, not a bare '32': paper_refine_pipeline.py
                   # also carries '32-bit mask', so the old check stayed green
                   # after the documented repair was reverted to 28.
                   eq("2*2*(9-1) = 32" in pipe_src, True)))
    changelog = (WS / "paper-skills" / "CHANGELOG.md").read_text()
    check("F41 the CHANGELOG still names the legacy version tokens",
          lambda: eq("legacy letter/`_v2` VERSION tokens" in changelog, True))
    qwen = (WS / "paper_qwen_agent.py").read_text()
    dots = (WS / "paper_dots_agent.py").read_text()
    check("F42 the adapter headers name --agent-model",
          lambda: (eq("--agent-model qwen38-27b" in qwen, True),
                   eq("--agent-model dots3-note-preview" in dots, True),
                   eq("`--agent qwen`" in qwen, False),
                   eq("`--agent dots`" in dots, False)))
    todo = (WS / "TODO-ITEMS-TO-BE-MANUALLY-COMPLETED-BY-AUTHORS.md").read_text()
    check("F43 the TODO doc names the delivered hyphenated CSV",
          # Later rows may quote HISTORICAL run filenames with the old spelling;
          # the author-facing "delivered ..." statement must be the real one.
          lambda: eq(re.search(r"The delivered `([^`]+)`", todo).group(1),
                     "final-clean-version.manual_todo.csv"))
    skills_readme = (WS / "paper-skills" / "README.md").read_text()
    check("F44 the skill package advertises 0.37",
          lambda: eq("**Package version:** 0.37" in skills_readme, True))
    parts_readme = (WS / "paper_pipeline_parts" / "README.md").read_text()
    check("F45 the implementation map lists p09's public commands",
          lambda: (eq("run-decide" in parts_readme, True),
                   eq("add-venue" in parts_readme, True)))


def main() -> int:
    test_mcp_node_suites()
    test_f08_visible_nodes()
    test_f09_markdown_fence()
    test_f10_auc_prose()
    test_f11_include_depth()
    test_f12_fifo()
    test_f13_math_env()
    test_f14_rtf()
    test_f15_flattened_name()
    test_f16_variants_validation()
    test_f17_occurrence_names()
    test_f18_huge_base()
    test_f19_empty_verify()
    test_f20_scalar_counts()
    test_f21_state_infinity()
    test_f22_nonfinite_floor()
    test_f23_nonfinite_rounds()
    test_f24_owner_only_marker()
    test_f25_corrupt_deflate()
    test_f26_unreadable_field()
    test_f27_f28_f29()
    test_f30_brace_junk()
    test_f31_guideline_symlink()
    test_f33_utf16_namespaces()
    test_f34_redline_cmd()
    test_f35_judge_merge()
    test_f36_token_refs()
    test_docs()
    print()
    if FAILS:
        print(f"{len(FAILS)} CHECK(S) FAILED: {', '.join(FAILS)}")
        return 1
    print("ALL 2026-12-07 FIX-BUGS WAVE-1 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
