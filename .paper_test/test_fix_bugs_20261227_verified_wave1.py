#!/usr/bin/env python3
"""Regression checks for the 2026-12-27 verified-findings fix-bugs wave 1.

Covers the 25 true positives kept by both verify-findings passes:
F01 F02 F03 F04 F05 F08 F09 F10 F11 F13 F14 F16 F17 F18 F19 F21
F26 F27 F28 F29 F31 F34 F37 F40 F41.

Run:  conda run -n paper-refine-test python .paper_test/test_fix_bugs_20261227_verified_wave1.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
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


PP = load("fb1227_pp", WS / "paper_refine_pipeline.py")
FMT = load("fb1227_fmt", WS / "paper_docx_format.py")
XFA_EDIT = WS / "paper-skills/paper-revise/scripts/xfa_edit.py"
XE = load("fb1227_xe", XFA_EDIT)


# --------------------------------------------------------------- fixtures
def _pdf_stream(data: bytes, extra: bytes = b"") -> bytes:
    return (b"<< /Length " + str(len(data)).encode() + extra
            + b" >>\nstream\n" + data + b"\nendstream")


def _def_pdf(path: Path, objects: dict, *, trailer_extra: bytes = b"") -> Path:
    out = bytearray(b"%PDF-1.7\n")
    offsets = {}
    for num in sorted(objects):
        offsets[num] = len(out)
        out += f"{num} 0 obj\n".encode() + objects[num] + b"\nendobj\n"
    xref_at = len(out)
    size = max(objects) + 1
    out += f"xref\n0 {size}\n".encode() + b"0000000000 65535 f \n"
    for num in range(1, size):
        if num in offsets:
            out += f"{offsets[num]:010d} 00000 n \n".encode()
        else:
            out += b"0000000000 00000 f \n"
    out += (b"trailer\n<< /Size " + str(size).encode() + b" /Root 1 0 R"
            + trailer_extra + b" >>\nstartxref\n" + str(xref_at).encode()
            + b"\n%%EOF\n")
    path.write_bytes(bytes(out))
    return path


def _datasets_xml(author: str = "A", lastupdate: str = "2026-01-01",
                  declaration: bool = False, comment: bool = False) -> bytes:
    head = '<?xml version="1.0" encoding="UTF-8"?>\n' if declaration else ""
    note = '<!-- keep this comment -->\n' if comment else ""
    return (head + note
            + '<xfa:datasets xmlns:xfa="http://www.xfa.org/schema/xfa-data/1.0/">'
            '<xfa:data><form><Maincontent><Header>'
            f'<author>{author}</author><lastupdate>{lastupdate}</lastupdate>'
            '</Header></Maincontent></form></xfa:data></xfa:datasets>').encode()


def _xfa_pdf(path: Path, dataset: bytes, *, author: str = "A") -> Path:
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R /AcroForm 4 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
        4: b"<< /Fields [] /XFA [(config) 5 0 R (datasets) 6 0 R (form) 7 0 R] >>",
        5: _pdf_stream(b"<xfa:config/>"),
        6: _pdf_stream(dataset),
        7: _pdf_stream(b"<form/>"),
    }
    return _def_pdf(path, objects)


def _run_cli(*args):
    return subprocess.run([sys.executable, str(XFA_EDIT), *map(str, args)],
                          cwd=WS, text=True, capture_output=True)


# --------------------------------------------------------------- F13..F26
def test_xfa_edit_wave():
    print("\n== F13/F14/F16/F17/F18/F19/F21/F26: xfa_edit contract ==")
    tmp = scratch("fb1227_xfa_")
    old_limit = XE.MAX_PART_BYTES
    XE.MAX_PART_BYTES = 1024
    try:
        raised = False
        try:
            XE._decode_stream_data(bytes([129, 0x41]) * 1000,
                                   {"/Filter": XE.PdfName("/RunLengthDecode")})
        except XE.PdfError:
            raised = True
        check("F13 RunLengthDecode output is bounded by MAX_PART_BYTES", raised)
    finally:
        XE.MAX_PART_BYTES = old_limit

    try:
        XE._Parser(b"<4142").parse_hex_string()
        unterminated = False
    except XE.PdfError:
        unterminated = True
    check("F18 an unterminated hex string raises PdfError", unterminated)

    raw = bytes([0x00, 0xFF, 0x00, 0x02])
    decoded = XE._decode_stream_data(
        zlib.compress(raw),
        {"/Filter": "/FlateDecode",
         "/DecodeParms": {"/Predictor": 2, "/Colors": 1,
                          "/BitsPerComponent": 16, "/Columns": 2}})
    check("F21 16-bit TIFF predictor keeps the sample carry",
          decoded == bytes.fromhex("00ff0101"), decoded.hex())

    src = _xfa_pdf(tmp / "form.pdf",
                   _datasets_xml(declaration=True, comment=True))
    out = tmp / "form-out.pdf"
    res = _run_cli("set", src, out, "--set", "Maincontent/Header/author=NEW")
    check("F14 set succeeds", res.returncode == 0, res.stderr)
    data = out.read_bytes()
    doc = XE.PdfDocument(data)
    packets, _refs = doc.xfa_packets()
    new_xml = packets["datasets"].data()
    check("F14 the XML declaration and comment survive the edit",
          new_xml.startswith(b'<?xml version="1.0" encoding="UTF-8"?>')
          and b"<!-- keep this comment -->" in new_xml and b"NEW" in new_xml,
          new_xml[:120])

    edits = tmp / "edits.json"
    edits.write_text(json.dumps([{"path": "Maincontent/Header/author"}]), encoding="utf-8")
    missing_out = tmp / "missing-value.pdf"
    res = _run_cli("set", src, missing_out, "--edits", edits)
    check("F16 a list edit without value is refused and writes nothing",
          res.returncode == 2 and not missing_out.exists(), res.stderr)

    hybrid = tmp / "hybrid.pdf"
    _def_pdf(hybrid, {
        1: b"<< /Type /Catalog /Pages 2 0 R /AcroForm 4 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
        4: b"<< /Fields [9 0 R] /XFA [(datasets) 6 0 R] >>",
        6: _pdf_stream(_datasets_xml()),
        9: b"<< /T (author) /V (OLD-ACROFORM-VALUE) >>",
    })
    hybrid_out = tmp / "hybrid-out.pdf"
    res = _run_cli("set", hybrid, hybrid_out,
                   "--set", "Maincontent/Header/author=NEW")
    check("F19 a hybrid AcroForm/XFA form with field entries is refused",
          res.returncode == 2 and not hybrid_out.exists(), res.stderr)

    # F17: an incremental xref section freeing object 6 (datasets) overrides the
    # older live entry instead of leaving the stale object resolvable.
    freed = tmp / "freed.pdf"
    base = _xfa_pdf(tmp / "base-free.pdf", _datasets_xml())
    raw_base = base.read_bytes()
    old_xref = int(list(__import__("re").finditer(
        rb"startxref\s+(\d+)", raw_base))[-1].group(1))
    add = (b"\nxref\n6 1\n0000000000 00001 f \n"
           + f"trailer\n<< /Size 8 /Root 1 0 R /Prev {old_xref} >>\n".encode()
           + b"startxref\n" + str(len(raw_base) + 1).encode() + b"\n%%EOF\n")
    freed.write_bytes(raw_base + add)
    refused = False
    try:
        XE.PdfDocument(freed.read_bytes()).xfa_packets()
    except XE.PdfError:
        refused = True
    check("F17 an object freed by a newer xref section is refused", refused)

    # F26: PDF/A metadata + output intent refuse even a valid XFA form.
    xmp = (b'<?xpacket begin=""?><x:xmpmeta xmlns:x="adobe:ns:meta/">'
           b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
           b'<rdf:Description xmlns:pdfaid="http://www.aiim.org/pdfa/ns/id/" '
           b'pdfaid:part="2" pdfaid:conformance="B"/></rdf:RDF></x:xmpmeta>')
    pdfa = tmp / "pdfa.pdf"
    _def_pdf(pdfa, {
        1: b"<< /Type /Catalog /Pages 2 0 R /AcroForm 4 0 R /Metadata 6 0 R "
           b"/OutputIntents [7 0 R] >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
        4: b"<< /Fields [] /XFA [(datasets) 5 0 R] >>",
        5: _pdf_stream(_datasets_xml()),
        6: _pdf_stream(xmp),
        7: b"<< /Type /OutputIntent /S /GTS_PDFA1 "
           b"/OutputConditionIdentifier (PDF/A) >>",
    })
    res = _run_cli("list", pdfa)
    check("F26 a PDF/A-identified XFA form is refused",
          res.returncode == 2 and "PDF/A" in res.stderr, res.stderr)


# --------------------------------------------------------------- F27..F40
def test_formatter_xfa_wave():
    print("\n== F27/F28/F29/F31/F34/F40: paper_docx_format XFA scanner ==")
    tmp = scratch("fb1227_fmt_")
    check("F27 namespace-prefixed and attribute-bearing leaves match",
          FMT.XFA_LEAF_RE.findall("<xfa:author>X</xfa:author>")
          == [("author", "X")]
          and FMT.XFA_LEAF_RE.findall('<author attr="x">X</author>')
          == [("author", "X")])
    check("F28 XML entities are decoded before storage/export",
          list(FMT._xfa_leaf_values("<author>A&amp;B&#13;C</author>"))
          == [("author", "A&B\rC")])

    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R /AcroForm 4 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
        4: b"<< /Fields [] /XFA [(datasets) 5 0 R] >>",
    }
    ds = ('<xfa:datasets xmlns:xfa="http://www.xfa.org/schema/xfa-data/1.0/">'
          '<xfa:data><form><author attr="x">A&amp;B&#13;C</author>'
          '<lastupdate>X</lastupdate></form></xfa:data></xfa:datasets>').encode()
    p = _def_pdf(tmp / "attrs.pdf", {**objects, 5: _pdf_stream(ds)})
    check("F27/F28 a namespaced/attribute leaf is counted",
          FMT._xfa_dataset_report(p)[1] == 2, str(FMT._xfa_dataset_report(p)))
    check("F27/F28 exported answers decode entities",
          FMT.xfa_dataset_answers(p, limit=None)[0] == ("author", "A&B\rC"),
          str(FMT.xfa_dataset_answers(p, limit=None)))

    ds2 = ('<xfa:datasets xmlns:xfa="http://www.xfa.org/schema/xfa-data/1.0/">'
           '<xfa:data><form><author>endstream</author>'
           '<lastupdate>X</lastupdate></form></xfa:data></xfa:datasets>').encode()
    p2 = _def_pdf(tmp / "endstream.pdf", {**objects, 5: _pdf_stream(ds2)})
    check("F29 a stream whose payload contains 'endstream' is not truncated",
          ("lastupdate", "X") in FMT.xfa_dataset_answers(p2, limit=None),
          str(FMT.xfa_dataset_answers(p2, limit=None)))

    enc = ds.hex().encode() + b">"
    p3 = _def_pdf(tmp / "hex.pdf", {
        **objects, 5: _pdf_stream(enc, b" /Filter /ASCIIHexDecode")})
    check("F40 an ASCIIHex-encoded datasets stream is decoded",
          FMT._xfa_dataset_report(p3)[1] == 2
          and len(FMT.xfa_dataset_answers(p3, limit=None)) == 2,
          str(FMT._xfa_dataset_report(p3)))
    # Predictor-2 Flate stream (one row, 8-bit samples).
    pred_raw = bytes([ds[0]]) + bytes(
        (ds[i] - ds[i - 1]) & 0xFF for i in range(1, len(ds)))
    compressed = zlib.compress(pred_raw)
    parms_dict = (b"<< /Predictor 2 /Colors 1 /BitsPerComponent 8 /Columns "
                  + str(len(ds)).encode() + b" >>")
    parms = b" /Filter /FlateDecode /DecodeParms " + parms_dict
    p4 = _def_pdf(tmp / "pred.pdf", {**objects, 5: _pdf_stream(compressed, parms)})
    check("F40 a TIFF-predicted Flate datasets stream is decoded",
          FMT._xfa_dataset_report(p4)[1] == 2, str(FMT._xfa_dataset_report(p4)))

    # R04: stream dictionary values may be indirect PDF references.
    p_ind_len = _def_pdf(tmp / "ind-len.pdf", {
        **objects,
        5: (b"<< /Length 8 0 R >>\nstream\n" + ds2 + b"\nendstream"),
        8: str(len(ds2)).encode()})
    check("R04 an indirect /Length stream is sliced by the resolved length",
          ("lastupdate", "X") in FMT.xfa_dataset_answers(p_ind_len, limit=None),
          str(FMT.xfa_dataset_answers(p_ind_len, limit=None)))
    p_ind_filt = _def_pdf(tmp / "ind-filt.pdf", {
        **objects,
        5: (b"<< /Length " + str(len(enc)).encode()
            + b" /Filter 9 0 R >>\nstream\n" + enc + b"\nendstream"),
        9: b"/ASCIIHexDecode"})
    check("R04 an indirect /Filter stream is decoded",
          FMT._xfa_dataset_report(p_ind_filt)[1] == 2
          and len(FMT.xfa_dataset_answers(p_ind_filt, limit=None)) == 2,
          str(FMT._xfa_dataset_report(p_ind_filt)))
    p_ind_parms = _def_pdf(tmp / "ind-parms.pdf", {
        **objects,
        5: (b"<< /Length " + str(len(compressed)).encode()
            + b" /Filter /FlateDecode /DecodeParms 9 0 R >>\nstream\n"
            + compressed + b"\nendstream"),
        9: parms_dict})
    check("R04 an indirect /DecodeParms stream is decoded",
          FMT._xfa_dataset_report(p_ind_parms)[1] == 2,
          str(FMT._xfa_dataset_report(p_ind_parms)))

    def mini(live_author: str, stale_author: str):
        def dso(a):
            return ('<xfa:datasets xmlns:xfa="http://www.xfa.org/schema/xfa-data/1.0/">'
                    f'<xfa:data><form><author>{a}</author></form>'
                    '</xfa:data></xfa:datasets>').encode()
        return _def_pdf(tmp / f"mini-{live_author}-{stale_author}.pdf", {
            1: b"<< /Type /Catalog /Pages 2 0 R /AcroForm 4 0 R >>",
            2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
            4: b"<< /Fields [] /XFA [(datasets) 5 0 R] >>",
            5: _pdf_stream(dso(live_author)),
            12: b"<< /Fields [] /XFA [(datasets) 13 0 R] >>",
            13: _pdf_stream(dso(stale_author)),
        })
    p5 = mini("LIVE-NEW", "STALE-OLD")
    check("F31 the catalog's AcroForm wins over a higher-numbered unreferenced one",
          FMT.xfa_live_packets(p5)["packets"].get("datasets", (None, 0, None))[2]
          is not None
          and FMT.xfa_dataset_answers(p5, limit=None) == [("author", "LIVE-NEW")],
          str(FMT.xfa_dataset_answers(p5, limit=None)))
    p6 = mini("", "STALE-OLD")
    summary = FMT._xfa_packet_summary(p6)
    check("F34 stale_objects names the unreferenced packet's object",
          summary.get("stale_answers") == 1 and 13 in (summary.get("stale_objects") or []),
          str(summary))


# --------------------------------------------------------------- pipeline
def test_pipeline_wave1():
    print("\n== F01/F02/F04/F05/F08/F09/F10/F11/F37: pipeline fixes ==")
    tmp = scratch("fb1227_pipe_")
    check("F01 an HLA allele token is not a generation counter",
          PP._increment_counter_name(
              "hpep-v07.a2.CALR_MUT.H-4-Kb.RMMRTKMRM_position-5.tsv.Dist_bit.csv")
          is None)
    check("F01 ordinary generation names still advance",
          PP._increment_counter_name("cnb-11-2-mainText.tex") == "cnb-12-2-mainText.tex"
          and PP._increment_counter_name("submit-cnb-11-2-x.pdf") == "submit-cnb-12-2-x.pdf")
    pub = tmp / "pub"
    (pub / "code").mkdir(parents=True)
    (pub / "code" / "H-4-Kb.tsv").write_text("x\n", encoding="utf-8")
    (pub / "submit-cnb-11-2-main.tex").write_text("see code/H-4-Kb.tsv\n", encoding="utf-8")
    info = PP._increment_final_clean_counters(pub)
    check("F01 code/ files and their references are never counter-renamed",
          (pub / "code" / "H-4-Kb.tsv").is_file()
          and not (pub / "code" / "H-5-Kb.tsv").exists()
          and "code/H-4-Kb.tsv" in (pub / "submit-cnb-12-2-main.tex").read_text(),
          str(info))

    # F02 declared roles outrank name/salutation heuristics.
    d2 = tmp / "roles"
    d2.mkdir()
    (d2 / "note.txt").write_text(" ".join(["word"] * 7), encoding="utf-8")
    try:
        PP.configure_document_roles({"items": [
            {"path": "note.txt", "role": "cover_letter", "submission": True}]})
        rows = PP.scan_lengths_in_sources([(d2, "", ())])["rows"]
        check("F02 a declared cover letter is counted as a cover letter",
              [(r["document"], r["section"]) for r in rows] == [("note.txt", "cover letter")],
              str(rows))
        PP.configure_document_roles({"items": [
            {"path": "cover_letter.txt", "role": "main_manuscript",
             "submission": True}]})
        (d2 / "cover_letter.txt").write_text(" ".join(["word"] * 12), encoding="utf-8")
        rows = PP.scan_lengths_in_sources([(d2, "", ())])["rows"]
        check("F02 a declared main manuscript named cover_letter.txt is main text",
              [(r["document"], r["section"]) for r in rows]
              == [("cover_letter.txt", "main text")], str(rows))
        # F10: scope statement and declared role other are not main.
        check("F10 an extended scope statement is not classified as main",
              PP.package_document_role(
                  "submit-neohet-53-1b-extendedScopeStatement-0xbf75d146655a.docx")
              == "other")
        PP.configure_document_roles({"items": [
            {"path": "scope.txt", "role": "other", "submission": False}]})
        check("F10 a declared role other outranks the main name fallback",
              PP.package_document_role("scope.txt") == "other",
              PP.package_document_role("scope.txt"))
    finally:
        PP.configure_document_roles(None)

    # F05/F04: the published sibling is generated from open items when the
    # stage checklist is absent (bookkeeping is not in the published corpus).
    root = tmp / "deliver"
    root.mkdir()
    oi = {"items": [
        {"id": f"T-{i:03d}", "status": "manual-required",
         "check": "author hand-off checklist", "severity": "major",
         "location": None, "evidence": f"item {i}"} for i in range(1, 4)]}
    target = root / "corpus.author_to_complete.md"
    rec = PP.write_published_handoff_readme(
        root, oi, {"items": []}, target_path=target,
        existing_from=root / "absent-README.md")
    rows, _problems = PP.manual_todo_rows_from_text(target.read_text(encoding="utf-8"))
    check("F05 checklist open items still produce the delivered sibling checklist",
          bool(rec) and rec.get("items") == 3 and len(rows) == 3,
          str((rec, len(rows))))
    # R01: a second publish over the same open_items must stay idempotent and
    # must not treat its own previous sibling as an external stage checklist.
    rec2 = PP.write_published_handoff_readme(
        root, oi, {"items": []}, target_path=target,
        existing_from=root / "absent-README.md")
    rows2 = (PP.manual_todo_rows_from_text(target.read_text(encoding="utf-8"))[0]
             if target.is_file() else [])
    check("R01 re-publishing keeps the generated checklist rows and the target",
          bool(rec2) and rec2.get("items") == 3 and len(rows2) == 3
          and target.is_file(), str((rec2, len(rows2), target.is_file())))
    p04src = (WS / "paper_pipeline_parts/p04_utils.py").read_text(encoding="utf-8")
    check("F04 the hand-off README contract names the delivered sibling",
          "delivered author checklist SIBLING" in p04src
          and "must survive into the published package." not in p04src)

    # R02/R03: supplementary falls back to the main template; role 'other'
    # (extended scope statement) is carried as authored, not a failed rebuild.
    from docx import Document as _Document
    tpl_dir = tmp / "tpl"
    tpl_dir.mkdir()
    main_tpl = tpl_dir / "main_tpl.docx"
    _d = _Document()
    _d.add_paragraph("template")
    _d.save(main_tpl)
    rpkg = tmp / "tpl_pkg"
    rpkg.mkdir()
    main_doc = rpkg / "submit-cnb-1-mainText.docx"
    supp_doc = rpkg / "suppInfo.docx"
    scope_doc = rpkg / "submit-cnb-1-extendedScopeStatement-abc.docx"
    for _p, _t in ((main_doc, "main"), (supp_doc, "supp"), (scope_doc, "scope")):
        _d = _Document()
        _d.add_paragraph(_t)
        _d.save(_p)
    check("R02 a supplementary document falls back to the main template",
          PP.template_for_package_file(supp_doc, {"main": main_tpl}) == main_tpl
          and PP.template_for_package_file(scope_doc, {"main": main_tpl}) is None,
          str(PP.template_for_package_file(supp_doc, {"main": main_tpl})))
    rep_r03 = PP.rebuild_package_from_templates(
        {"main": main_tpl}, rpkg, tmp / "tpl_out")
    by_name = {f["file"]: f for f in rep_r03.get("files") or []}
    check("R03 role other is carried as authored, supplementary rebuilt from main",
          rep_r03.get("ok") is True
          and by_name.get("suppInfo.docx", {}).get("kind") == "docx-rebuilt"
          and by_name.get("submit-cnb-1-extendedScopeStatement-abc.docx", {}).get(
              "kind") == "copied"
          and by_name.get("submit-cnb-1-extendedScopeStatement-abc.docx", {}).get(
              "ok") is True,
          str((rep_r03.get("ok"), rep_r03.get("failed"), by_name)))
    try:
        _norm = PP.normalize_formatting_in_dir(
            rpkg, dict(FMT.POLICY_DEFAULTS), "r02_probe", warns=[],
            artifacts_dir=tmp, template={"main": main_tpl})
        _per = {d["file"]: d for d in _norm.get("documents") or []}
        check("R02 normalize_formatting_in_dir uses the main template for supp",
              (_per.get("suppInfo.docx", {}).get("template") or {}).get("ok") is True
              and "template" not in _per.get(
                  "submit-cnb-1-extendedScopeStatement-abc.docx", {}),
              str({k: d.get("template") for k, d in _per.items()}))
    except Exception as _e:                                          # noqa: BLE001
        check("R02 normalize_formatting_in_dir uses the main template for supp",
              False, f"{type(_e).__name__}: {_e}")

    # F08 annotated finding id is accepted.
    sb = tmp / "sb"
    sb.mkdir()
    (sb / "revision_report.json").write_text(json.dumps({
        "removed_files": [{
            "file": "figures/Figure1.jpg",
            "finding": "X-908 (dropped; duplicate F-005) / SUB-001",
            "reason": "duplicate format removed"}]}), encoding="utf-8")
    check("F08 an annotated finding id still declares a deliberate removal",
          PP.declared_removed_files(sb) == {"figures/Figure1.jpg"},
          str(PP.declared_removed_files(sb)))

    # F09 panel suffix citation matches the carried base figure; S4 still flags.
    pkg = tmp / "pkg"
    (pkg / "submit-figures").mkdir(parents=True)
    (pkg / "submit-figures" / "FigureS3.png").write_bytes(b"png")
    try:
        from docx import Document
    except Exception:                                                # noqa: BLE001
        Document = None
    if Document is not None:
        doc = Document()
        doc.add_paragraph("See Fig. S3B and Fig. S4.")
        doc.save(pkg / "submit-main.docx")
        rows = PP.package_display_item_rows(pkg, areas=())
        refs = [r.get("reference") for r in rows if r.get("rule") == "PKG-4"]
        check("F09 a panel citation matches its carried base figure, S4 stays missing",
              "Fig. S3B" not in refs and "Fig. S4" in refs, str(refs))

    # F11 submission zip count separates submitted paths from the manifest.
    (pkg / "README-DIRECTORY-STRUCTURE.md").write_text("manifest\n", encoding="utf-8")
    zpath = tmp / "submission.zip"
    res = PP.write_submission_zip(pkg, zpath, ["submit-main.docx"])
    check("F11 the manifest is reported separately from the submitted file count",
          res.get("ok") and res.get("files") == 2
          and res.get("submitted_files") == 1
          and res.get("extra_files") == ["README-DIRECTORY-STRUCTURE.md"], str(res))
    p29 = (WS / "paper_pipeline_parts/p29_overflow_helpers.py").read_text(encoding="utf-8")
    check("F11 the status readme no longer labels the manifest a submi* file",
          "`submi*` file(s)" not in p29 and "submitted file(s)" in p29)

    # F37 every executed part carries the future import.
    missing = [p.name for p in sorted((WS / "paper_pipeline_parts").glob("p*.py"))
               if "from __future__ import annotations" not in p.read_text(encoding="utf-8")]
    check("F37 every pipeline part carries the future import", missing == [], str(missing))


def test_form_coverage_wave():
    print("\n== F03/F41: PKG-16 reads live XFA answers and ignores evidence areas ==")
    tmp = scratch("fb1227_form_")
    try:
        from docx import Document
    except Exception:                                                # noqa: BLE001
        check("python-docx available for F03/F41", False)
        return
    ds = ('<xfa:datasets xmlns:xfa="http://www.xfa.org/schema/xfa-data/1.0/">'
          '<xfa:data><form><analysisinfo>The study used BWA-MEM 0.7.18 and '
          'SAMtools 1.21. Software and code are listed here.</analysisinfo>'
          '</form></xfa:data></xfa:datasets>').encode()
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R /AcroForm 4 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
        4: b"<< /Fields [] /XFA [(datasets) 5 0 R] >>",
        5: _pdf_stream(ds),
    }
    root = tmp / "pkg"
    root.mkdir()
    form = _def_pdf(root / "submit-reporting-summary-filled.pdf", objects)
    doc = Document()
    doc.add_paragraph("Software")
    doc.add_paragraph("We used BWA-MEM 0.7.18 and SAMtools 1.21.")
    doc.save(root / "submit-main.docx")
    check("F03 _form_text includes the live XFA dataset answers",
          "BWA-MEM" in PP._form_text(form))
    rows = PP.scan_form_software_coverage(root)
    check("F03 a filled dynamic-XFA Reporting Summary is not called empty",
          not any("no software inventory" in str(r.get("detail", "")) for r in rows),
          str(rows))

    root2 = tmp / "pkg_evidence"
    (root2 / "raw-data").mkdir(parents=True)
    (root2 / "raw-data" / "Reporting-Summary.pdf").write_bytes(form.read_bytes())
    doc2 = Document()
    doc2.add_paragraph("Software")
    doc2.add_paragraph("We used BWA-MEM 0.7.18 and SAMtools 1.21.")
    doc2.save(root2 / "submit-main.docx")
    rows2 = PP.scan_form_software_coverage(root2)
    check("F41 PKG-16 ignores a Reporting Summary inside an evidence area",
          rows2 == [], str(rows2))


def main():
    try:
        test_xfa_edit_wave()
        test_formatter_xfa_wave()
        test_pipeline_wave1()
        test_form_coverage_wave()
    finally:
        for d in TMPDIRS:
            shutil.rmtree(d, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} CHECK(S) FAILED: " + ", ".join(FAILS))
        return 1
    print("\nALL 2026-12-27 FIX-BUGS CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
