#!/usr/bin/env python3
"""Regression checks for the 2026-12-27T21:58:26 verified-findings fix-bugs wave 1.

Covers the 31 candidates in 02_verify_findings/verified_findings:
F01 F02 F04 F05 F06 F07 F09 F10 F12 F13 F14 F16 F19 F20 F22 F26 F30 F33 F34
F35 F37 F38 F39 F40 F44 F46 F47 F48 F49 F50 F51.

Run:  python3 .paper_test/test_fix_bugs_20261227_215826_wave1.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(WS))
sys.path.insert(0, str(WS / "agent-common"))

FAILS, TMPDIRS = [], []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix="fb1227_"):
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = load("pp_1227", WS / "paper_refine_pipeline.py")
fmt = load("fmt_1227", WS / "paper_docx_format.py")
mw = load("mw_1227", WS / "paper-skills/paper-review/scripts/manuscript_words.py")
cc = load("cc_1227", WS / "paper-skills/paper-review/scripts/convert_corpus.py")


def test_f01():
    xm = load("xfa_edit_1227", WS / "paper-skills/paper-revise/scripts/xfa_edit.py")
    parms = {"/Predictor": 15, "/Colors": 3, "/BitsPerComponent": 8, "/Columns": 2}
    got = list(xm._apply_predictor(bytes([1, 10, 20, 30, 30, 30, 30]), parms))
    check("F01 multi-channel PNG predictor uses bpp",
          got == [10, 20, 30, 40, 50, 60], str(got))


def test_f02():
    d = scratch()
    os.mkfifo(d / "fifo.pdf")
    code = (
        "import sys; sys.path.insert(0, %r); import paper_docx_format as f; "
        "print(f._read_pdf_bounded(%r))" % (str(WS), str(d / "fifo.pdf")))
    try:
        r = subprocess.run([sys.executable, "-B", "-c", code],
                           capture_output=True, text=True, timeout=10)
        check("F02 FIFO is refused without blocking",
              r.returncode == 0 and r.stdout.strip() == "None", r.stderr[-200:])
    except subprocess.TimeoutExpired:
        check("F02 FIFO is refused without blocking", False, "blocked")


def _pdf(objects):
    out = bytearray(b"%PDF-1.5\n")
    for o in objects:
        out += (o if isinstance(o, bytes) else o.encode()) + b"\n"
    out += b"%%EOF\n"
    return bytes(out)


def _stream_obj(num, gen, data, indirect=None):
    if indirect is None:
        d = b"<< /Length " + str(len(data)).encode() + b" >>"
    else:
        d = b"<< /Length " + indirect + b" >>"
    return (f"{num} {gen} obj\n".encode() + d + b"\nstream\n" + data
            + b"\nendstream\nendobj")


def test_pdf_scanner():
    d = scratch()
    ds = b"<xfa:datasets><field>answer</field></xfa:datasets>"
    cat = b"1 0 obj\n<< /Type /Catalog /AcroForm 2 0 R >>\nendobj"
    for label, xfa in (("hex", b"[<6461746173657473> 3 0 R]"),
                       ("name", b"[/datasets 3 0 R]")):
        p = d / f"xfa-{label}.pdf"
        p.write_bytes(_pdf([
            cat,
            b"2 0 obj\n<< /AcroForm /XFA " + xfa + b" >>\nendobj",
            _stream_obj(3, 0, ds)]))
        live = fmt.xfa_live_packets(p)
        check(f"F04 XFA array accepts {label} packet name",
              live.get("resolved") and "datasets" in live.get("packets", {}),
              str(live))
    p = d / "gen1.pdf"
    p.write_bytes(_pdf([
        cat,
        b"2 0 obj\n<< /AcroForm /XFA [(datasets) 3 1 R] >>\nendobj",
        _stream_obj(3, 1, ds)]))
    live = fmt.xfa_live_packets(p)
    check("F05 generation-1 XFA object resolves",
          live.get("resolved") and live.get("live_datasets") == ["datasets"],
          str(live))
    ds6 = b"<xfa:datasets><field>before endstream\nendobj after</field></xfa:datasets>"
    p = d / "indirect-len.pdf"
    p.write_bytes(_pdf([
        cat,
        b"2 0 obj\n<< /AcroForm /XFA [(datasets) 3 0 R] >>\nendobj",
        _stream_obj(3, 0, ds6, indirect=b"4 0 R"),
        f"4 0 obj\n{len(ds6)}\nendobj"]))
    spans = fmt._pdf_object_body_spans(p.read_bytes())
    span3 = [(s, e) for n, s, e in spans if n == 3][0]
    summary = fmt._xfa_packet_summary(p)
    check("F06 indirect /Length keeps the full stream span",
          b"</xfa:datasets>" in p.read_bytes()[span3[0]:span3[1]]
          and summary.get("live_answers") == 1
          and summary.get("stale_answers") == 0, str(summary))
    first = b"2 0 "
    comp = zlib.compress(first + b"<< /XFA [(datasets) 4 0 R] >>")
    objstm = (b"<< /Padding (" + b"A" * 450 + b") /Type /ObjStm /N 1 /First 4 "
              b"/Length " + str(len(comp)).encode()
              + b" /Filter /FlateDecode >>")
    p = d / "objstm-padded.pdf"
    p.write_bytes(_pdf([
        cat,
        b"3 0 obj\n" + objstm + b"\nstream\n" + comp + b"\nendstream\nendobj",
        _stream_obj(4, 0, ds)]))
    summary = fmt._xfa_packet_summary(p)
    check("F44 padded ObjStm dictionary expands the compressed AcroForm",
          summary.get("is_xfa") and summary.get("resolved")
          and summary.get("live_answers") == 1, str(summary))


def test_tex_rules():
    src = r"Before \verb1code here1 after"
    check("F07 digit-delimited \\verb is stripped by both helpers",
          mw.latex_source_text(src) == "Before  after"
          and mw.strip_latex(src) == "Before after",
          (mw.latex_source_text(src), mw.strip_latex(src)))
    src = r"Before \mintinline{python}|x % y| after"
    check("F09 mintinline percent does not truncate prose",
          mw.latex_source_text(src) == "Before  after",
          repr(mw.latex_source_text(src)))
    cases = {
        "lstlisting*": r"\begin{lstlisting*}\documentclass{article}\end{lstlisting*}",
        "minted*": r"\begin{minted*}\documentclass{article}\end{minted*}",
        "Verbatim*": r"\begin{Verbatim*}\documentclass{article}\end{Verbatim*}",
        "spaced": r"\begin {verbatim}\documentclass{article}\end{verbatim}",
        "mintinline": r"\mintinline{tex}{\documentclass}",
    }
    check("F10/F46 p15 uses the shared TeX parser for non-compiled regions",
          not any(pp.tex_visible_has_documentclass(v) for v in cases.values())
          and pp.tex_visible_has_documentclass(r"\documentclass{article}"),
          str({k: pp.tex_visible_has_documentclass(v) for k, v in cases.items()}))


def test_prefix_and_role():
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    xml = (f'<a:document xmlns:a="{W}"><a:body><a:p><a:r>'
           '<a:t>see a: test</a:t></a:r></a:p></a:body></a:document>')
    check("F12 convert_corpus preserves literal prose beginning with a:",
          "see a: test" in cc._word_prefix_xml(xml))
    wb = W.encode()
    payload = (b'<a:document xmlns:a="' + wb + b'"><a:body><a:p><a:r>'
               b'<a:t>see a: test</a:t></a:r></a:p></a:body></a:document>')
    check("F13 pipeline preserves literal prose beginning with a:",
          b"see a: test" in pp._normalize_word_prefix(payload))
    payload = (b'<document xmlns="' + wb + b'"><body><p><r>'
               b'<t>the author=Smith</t></r></p></body></document>')
    check("F14 pipeline qualifies attributes only in tags, not prose",
          b"the author=Smith" in pp._normalize_word_prefix(payload))
    owned = (b'<document xmlns="' + wb + b'"><body><p><r><rPr>'
             b'<ins author="Alice" initials="A" date="2020"/></rPr></r></p></body></document>')
    out = pp._normalize_word_prefix(owned)
    check("F47 shared canonicalizer still qualifies provenance attributes",
          b'w:author="Alice"' in out and b'w:date="2020"' in out, repr(out[:200]))
    check("F16 legacy 7-hex figure token folds without keeping fake panel letter",
          pp.document_role_key("fig-1-e831b80.docx") == "fig-1.docx"
          and pp.document_role_key("fig-1-a.docx") == "fig-1-a.docx",
          pp.document_role_key("fig-1-e831b80.docx"))


def test_xlsx_and_sentence():
    d = scratch()
    def make(path, prefix, q):
        x = prefix
        a = lambda n, v: f"{n}={q}{v}{q}"
        files = {
            "xl/workbook.xml":
                f'<{x}workbook xmlns:x="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                f'<{x}sheets><{x}sheet {a("name","Sheet1")} sheetId="1" '
                f'{a("r:id","rId1")}/></{x}sheets></{x}workbook>',
            "xl/_rels/workbook.xml.rels":
                f'<{x}Relationships xmlns:x="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<{x}Relationship {a("Id","rId1")} '
                f'{a("Type","http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet")} '
                f'{a("Target","worksheets/sheet1.xml")}/></{x}Relationships>',
            "xl/sharedStrings.xml":
                f'<{x}sst xmlns:x="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f'<{x}si><{x}t>hello</{x}t></{x}si></{x}sst>',
            "xl/worksheets/sheet1.xml":
                f'<{x}worksheet xmlns:x="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f'<{x}sheetData><{x}row r="1"><{x}c {a("r","B1")} {a("t","s")}>'
                f'<{x}v>0</{x}v></{x}c></{x}row></{x}sheetData></{x}worksheet>',
        }
        with zipfile.ZipFile(path, "w") as z:
            for n, v in files.items():
                z.writestr(n, v)
    for label, pref, q in (("prefixed", "x:", '"'), ("quoted", "", "'"),
                           ("prefquoted", "x:", "'")):
        p = d / f"{label}.xlsx"
        make(p, pref, q)
        text, notes = cc.xlsx_to_text(str(p))
        check(f"F19/F50 XLSX {label} keeps cell text and sheet name",
              "hello" in text and "Sheet1" in text and not notes,
              (text, notes))
    text = 'He said "No." Data are in raw-data/table.csv. Final sentence here.'
    a = text.index("Data"); b = text.index(".", a)
    win = fmt.sentence_windows(text, [(a, b)])
    check("F20/F49 sentence split keeps closing quote and narrows deletion",
          len(fmt.sentence_spans(text)) == 3
          and win == [(14, 46)], str(win))


def test_masks():
    forms = [r"Use \lstinline|colour| here",
             r"Use \lstinline[style=x]{colour} here",
             r"Use \mintinline{tex}{colour} here",
             r"Use \verb|colour| here", r"Use \code{colour} here"]
    check("F33/F48 all inline-code forms are masked for spelling",
          all("colour" not in fmt.spelling_nonprose_mask(f) for f in forms)
          and fmt.spelling_minority_targets(
              [r"Use \lstinline|colour| here and color color"]) == {})
    hy = r"Use \verb|single cell analysis| here"
    check("F34 hyphenation mask ignores verbatim inline code",
          not list(fmt.hyphen_attributive_re("single cell").finditer(
              fmt.spelling_nonprose_mask(hy))))
    for form in (r"Value \lstinline|5 mg| here",
                 r"Value \lstinline[style=x]{5 mg} here",
                 r"Value \mintinline{tex}{5 mg} here",
                 r"Value \verb|5 mg| here"):
        check("F35 latex_number_rows masks " + form[:20],
              fmt.latex_number_rows(form) == [])
    check("F35 real quantity still reported",
          bool(fmt.latex_number_rows("Value 5 mg here")))


def test_visible_vanish():
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    xml = (f'<w:document xmlns:w="{W}"><w:body><w:p><w:r><w:t>Visible </w:t>'
           '</w:r><w:r><w:rPr><w:vanish w:val="no"/></w:rPr>'
           '<w:t>kept</w:t></w:r></w:p></w:body></w:document>')
    p = (f'<w:p xmlns:w="{W}"><w:r><w:t>Visible </w:t></w:r>'
         '<w:r><w:rPr><w:vanish w:val="no"/></w:rPr><w:t>kept</w:t></w:r></w:p>')
    check("F37 vanish val=no is visible in both readers",
          cc.docx_part_to_lines(xml)[0] == ["Visible kept"]
          and fmt.text_of(p) == "Visible kept",
          (cc.docx_part_to_lines(xml)[0], fmt.text_of(p)))


def test_pipeline_robustness_and_change_history():
    root = scratch()
    ctx = SimpleNamespace(root=root, cfg={}, reports_dir=root / "reports")
    oi = {"run": "r1_a2_revise", "kind": "revise", "items": [],
          "discarded": [], "manual_steps_text": "# Manual steps\n\n* one item\n",
          "manual_steps_items": "many"}
    try:
        res = pp.write_open_items_sibling(ctx, oi)
        ok = isinstance(res, dict)
    except Exception as e:                                            # noqa: BLE001
        ok, res = False, repr(e)
    check("F22 malformed manual_steps_items does not crash", ok, str(res))
    runs = {
        "r1_a2_revise": {"id": "r1_a2_revise"},
        "r1_a2_audit": {"id": "r1_a2_audit", "status": "failed",
                        "last_error": "x", "revision_audit": {"rows": "many"}},
        "r1_a2r_repair": None, "r1_a2r_verify": None}
    class Ctx2:
        state = {"runs": runs}
        def run(self, rid):
            return runs.get(rid)
    try:
        rec = pp.revision_repair_record(Ctx2(), {"pin": {"produced_by_run": "r1_a2_revise"}})
        ok = rec.get("status") == "audit_failed" and rec.get("rows") == 0
    except Exception as e:                                            # noqa: BLE001
        ok, rec = False, repr(e)
    check("F38 malformed revision_audit rows does not crash", ok, str(rec))

    args = pp.build_parser().parse_args(
        ["decide", "--root", "/tmp/x", "--change-history-timeout", "0"])
    cfg = pp.change_history_config_from_args(args, SimpleNamespace(state={}))
    check("F26 explicit timeout 0 is honored", cfg.get("timeout") == 0, str(cfg))
    args = pp.build_parser().parse_args(
        ["decide", "--root", "/tmp/x", "--change-history-timeout", "-1"])
    try:
        pp.change_history_config_from_args(args, SimpleNamespace(state={}))
        rejected = False
    except SystemExit as e:
        rejected = e.code == 2
    check("F26 negative timeout is a usage error", rejected)
    seen = []
    old_exec = pp._execute_attempt_in
    try:
        pp._execute_attempt_in = lambda *a, **k: (
            seen.append(a[3]) or {"rc": 0, "dur": 0.0, "error": None})
        ch_ctx = SimpleNamespace(reports_dir=root / "reports",
                                 log=lambda *a, **k: None)
        try:
            pp._change_history_agent(ch_ctx, "# h\n", "m", {}, {
                "enabled": True, "cmd": [sys.executable, "-c", "pass"],
                "source": "test", "timeout": 0, "error": None},
                root / "dst.md")
        except Exception:                                             # noqa: BLE001
            pass
    finally:
        pp._execute_attempt_in = old_exec
    check("F26 execution path passes an explicit 0 timeout through",
          seen == [0], str(seen))

    data = {"orig_files": ["submit-demo-1-main.md"],
            "final_files": ["submit-demo-2-main.md"],
            "changes": [{"kind": "modified", "base_rel": "submit-demo-1-main.md",
                         "final_rel": "submit-demo-2-main.md"}]}
    check("F39 invented general file names are detected",
          pp._change_history_unknown_paths("changed main.tex", data) == ["main.tex"]
          and pp._change_history_unknown_paths("changed Figure_9.png", data)
          == ["Figure_9.png"]
          and pp._change_history_unknown_paths("v1.2 and e.g. prose", data) == [])
    o = root / "o"; f = root / "f"; o.mkdir(); f.mkdir()
    (o / "a.md").write_text(""); (f / "c.md").write_text("")
    rows = pp._change_history_changes(o, f)[0]
    check("F40 added/removed empty files are not reported unchanged",
          all(r["text_state"] != "unchanged" for r in rows), str(rows))


def test_f30_manifest():
    d = scratch()
    root = d / "root"; pkg = root / "corpus_x-0xabc"; pkg.mkdir(parents=True)
    (root / "pdfs" / "final_clean").mkdir(parents=True)
    (pkg / "a.tex").write_text(
        "\\documentclass{article}\\begin{document}x\\end{document}\n")
    (pkg / "a.pdf").write_bytes(b"%PDF-1.5\n%%EOF\n")
    (root / "pdfs" / "final_clean" / "a.pdf").write_bytes((pkg / "a.pdf").read_bytes())
    digest = pp.sha256_file(pkg / "a.tex")
    outdig = pp.sha256_file(pkg / "a.pdf")
    record = {"rel": "a.tex", "kind": "latex", "out": "pdfs/final_clean/a.pdf",
              "sha256": digest, "out_sha256": outdig, "ok": True,
              "tool": "fake", "pages": 1, "error": None}
    stored = {"generated": "old", "pipeline_root": str(root), "notes": [],
              "sets": [{"label": "final_clean", "round": None, "version": None,
                        "note": "x", "documents": [record]}]}
    (root / "pdfs" / "manifest.json").write_text(json.dumps(stored))
    res = pp.ensure_published_pdfs(SimpleNamespace(root=root), pkg)
    new = json.loads((root / "pdfs" / "manifest.json").read_text())
    docs = [s for s in new["sets"] if s["label"] == "final_clean"][0]["documents"]
    check("F30 repeat decide keeps the persistent final_clean record",
          len(docs) == 1 and docs[0]["rel"] == "a.tex"
          and any(x.get("source") == "a.tex"
                  for x in res.get("skipped_already_present") or []),
          (docs, res))
    check("F30 unchanged document set keeps the generated timestamp",
          new.get("generated") == "old", str(new.get("generated")))


def test_f51_safe_reads():
    d = scratch()
    (d / "ok.txt").write_text("ok")
    fifo = d / "fifo.txt"
    os.mkfifo(fifo)
    nums = load("nums_1227", WS / "paper-skills/paper-review/scripts/extract_numbers.py")
    check("F51 convert_corpus plain_copy refuses a FIFO without blocking",
          cc.plain_copy(str(fifo))[0] == "")
    try:
        nums._read_regular_text(str(fifo))
        fifo_refused = False
    except OSError as e:
        fifo_refused = "not a regular file" in str(e)
    check("F51 extractors refuse a FIFO without blocking", fifo_refused)
    check("F51 regular text still reads",
          nums._read_regular_text(str(d / "ok.txt")) == "ok")


def test_r01_fallback_prefix_xml():
    import xml.etree.ElementTree as ET
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    shared = cc._OOXML_PREFIX_RULES.canonicalize_ooxml_prefixes
    cases = [
        ("default-ns whitespace around =",
         f'<document xmlns = "{W}"><body><p><r><t>hi</t></r></p></body></document>'),
        ("attribute whitespace around =",
         f'<document xmlns="{W}"><body><p name = "a b"><r><t>hi</t></r></p></body></document>'),
        ("nested default namespace",
         f'<main xmlns="urn:x"><section xmlns="{W}"><p><r><t>hi</t></r></p></section></main>'),
        ("alias whitespace around =",
         f'<a:document xmlns:a = "{W}"><a:body><a:p><a:r><a:t>hi</a:t></a:r></a:p></a:body></a:document>'),
    ]
    for label, xml in cases:
        expected = shared(xml)
        got = cc._fallback_word_prefix_xml(xml)
        well_formed = True
        try:
            ET.fromstring(got)
        except ET.ParseError:
            well_formed = False
        check(f"R01 fallback {label} matches shared canonicalizer",
              got == expected and well_formed,
              f"got={got!r} expected={expected!r}")
    saved = cc._OOXML_PREFIX_RULES
    try:
        cc._OOXML_PREFIX_RULES = None
        got = cc._word_prefix_xml(cases[0][1])
        check("R01 fallback path used when shared module unavailable",
              got == shared(cases[0][1]), repr(got))
    finally:
        cc._OOXML_PREFIX_RULES = saved


def main():
    try:
        test_f01()
        test_f02()
        test_pdf_scanner()
        test_tex_rules()
        test_prefix_and_role()
        test_r01_fallback_prefix_xml()
        test_xlsx_and_sentence()
        test_masks()
        test_visible_vanish()
        test_pipeline_robustness_and_change_history()
        test_f30_manifest()
        test_f51_safe_reads()
    finally:
        for d in TMPDIRS:
            shutil.rmtree(d, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} CHECK(S) FAILED: " + ", ".join(FAILS))
        return 1
    print("\nALL FIX-BUGS 2026-12-27 21:58:26 WAVE 1 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
