#!/usr/bin/env python3
"""Regression checks for the 2026-12-26 verified-findings wave 1.

Covers the 30 true positives kept by both verify-findings passes:
F01 F02 F03 F04 F05 F06 F07 F09 F10 F11 F12 F15 F16 F18 F19 F20 F22
F24 F26 F28 F29 F31 F32 F33 F34 F35 F36 F37 F38 F40.

Run:
  conda run -n paper-refine-test python .paper_test/test_fix_bugs_20261226_004051_wave1.py
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(WS))
sys.path.insert(0, str(WS / "agent-common"))
sys.path.insert(0, str(WS / "paper-skills" / "paper-review" / "scripts"))

FAILS, TMPDIRS = [], []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix="fb1226v_"):
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        path.write_bytes(data)
    elif isinstance(data, (dict, list)):
        path.write_text(json.dumps(data), encoding="utf-8")
    else:
        path.write_text(data, encoding="utf-8")
    return path


def cleanup():
    for d in TMPDIRS:
        shutil.rmtree(d, ignore_errors=True)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


PP = load("fb1226v_pp", WS / "paper_refine_pipeline.py")
FMT = load("fb1226v_fmt", WS / "paper_docx_format.py")
EC = load("fb1226v_ec", WS / "paper-skills/paper-review/scripts/extract_citations.py")
CW = load("fb1226v_cw", WS / "paper-skills/paper-review/scripts/count_words.py")
EO = load("fb1226v_eo", WS / "paper-skills/paper-review/scripts/extract_occurrences.py")
EN = load("fb1226v_en", WS / "paper-skills/paper-review/scripts/enumerate_conventions.py")
CC = load("fb1226v_cc", WS / "paper-skills/paper-review/scripts/convert_corpus.py")
EV = load("fb1226v_ev", WS / "paper-skills/paper-review/scripts/evidence_names.py")

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
CT = ('<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/'
      '2006/content-types"/>')
RELS = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
        'relationships"/>')


def make_docx(path, doc_xml='', styles_xml=None, extra=None):
    styles_xml = styles_xml or (
        f'<w:styles {W}><w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        '<w:name w:val="Normal"/></w:style></w:styles>')
    doc_xml = doc_xml or (f'<w:document {W}><w:body><w:p><w:r><w:t>Hello world.</w:t>'
                          '</w:r></w:p></w:body></w:document>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("_rels/.rels", RELS)
        z.writestr("word/document.xml", doc_xml)
        z.writestr("word/styles.xml", styles_xml)
        z.writestr("word/_rels/document.xml.rels", RELS)
        for name, data in (extra or {}).items():
            z.writestr(name, data)


# ------------------------------------------------------------------- F01/F02
def test_f01_f02():
    print("\n== F01/F02: sealed writer digest ignores postcheck bookkeeping/bytecode ==")
    d = scratch("f01_")
    write(d / "a.md", "authored bytes")
    write(d / "MANUAL_TODO.csv", "old table")
    write(d / "work" / "__pycache__" / "x.cpython-312.pyc", b"pyc")
    h0 = PP._write_owned_digest(d)
    write(d / "MANUAL_TODO.csv", "regenerated table")
    (d / "work" / "__pycache__" / "x.cpython-312.pyc").unlink()
    h1 = PP._write_owned_digest(d)
    check("F01 MANUAL_TODO.csv regeneration does not change the sealed owned digest",
          h0 == h1)
    check("F02 deleting postcheck-swept work/__pycache__/*.pyc does not change it",
          h0 == h1)
    write(d / "a.md", "edited authored bytes")
    check("F01/F02 authored byte changes still change the owned digest",
          PP._write_owned_digest(d) != h1)


# ---------------------------------------------------------------------- F03
def test_f03():
    print("\n== F03: repair-plan line locator naming another document is ignored ==")
    d = scratch("f03_")
    pre, cur = d / "pre", d / "cur"
    pre.mkdir(); cur.mkdir()
    lines = ["intro old phrase here"] + ["| row |"] * 4 + [
        "| A-005 | donor says old phrase x cell |"]
    new = list(lines)
    new[5] = "| A-005 | donor says new phrase x cell |"
    orig = "\n".join(lines) + "\n"
    write(pre / "DIFF_LEDGER.md", orig)
    write(cur / "DIFF_LEDGER.md", "\n".join(new) + "\n")
    foreign = ('DIFF_LEDGER.md row for submit-cnb-62-9-supp1scRNAbench.tex line 114, '
               '"donor says" cell')
    check("F03 a foreign source-document line mention does not reject the applied row",
          PP._repair_plan_pairs_cover(pre, cur, "DIFF_LEDGER.md",
                                      [("old phrase", "new phrase", foreign)]) is None)
    check("F03 a target-file line locator still binds the applied occurrence",
          PP._repair_plan_pairs_cover(pre, cur, "DIFF_LEDGER.md",
                                      [("old phrase", "new phrase", "DIFF_LEDGER.md line 6")])
          is None)
    check("F03 a target-file line locator naming the wrong occurrence still rejects",
          bool(PP._repair_plan_pairs_cover(
              pre, cur, "DIFF_LEDGER.md",
              [("old phrase", "new phrase", "DIFF_LEDGER.md line 1")])))


# ------------------------------------------------------------------- F04/F05
def test_f04_f05():
    print("\n== F04/F05: evidence/<area>/ view paths are evidence in pipeline and skill ==")
    cases = ["evidence/raw-data/x.tsv", "evidence/llm-review-feedback/a.md",
             "evidence/human-review-feedback/original_submission/x.docx"]
    check("F04 pipeline evidence_area_of recognises evidence/<area>/",
          PP.evidence_area_of(cases[0]) == "raw-data"
          and PP.evidence_area_of(cases[1]) == "llm-review-feedback"
          and PP.evidence_area_of(cases[2]) == "human-review-feedback",
          [PP.evidence_area_of(c) for c in cases])
    check("F04 pipeline evidence predicates exclude relocated evidence from prose scans",
          all(PP.is_evidence_rel(c) and PP.is_non_manuscript_rel(c) for c in cases))
    check("F04 a genuinely nested supp/evidence/raw-data stays submission content",
          PP.evidence_area_of("supp/evidence/raw-data/x.tsv") == ""
          and not PP.is_evidence_rel("supp/evidence/raw-data/x.tsv"))
    dummy_re = re.compile(r"x^")
    check("F05 skill evidence_area_of/is_evidence recognise evidence/<area>/",
          CC.evidence_area_of(cases[0]) == "raw-data"
          and CC.evidence_area_of(cases[1]) == "llm-review-feedback"
          and all(EV.is_evidence(c, dummy_re, dummy_re) for c in cases)
          and CC.is_original_submission_rel(cases[2]))
    check("F05 skill predicates reject genuinely nested supp/evidence/raw-data",
          CC.evidence_area_of("supp/evidence/raw-data/x.tsv") == ""
          and not EV.is_evidence("supp/evidence/raw-data/x.tsv", dummy_re, dummy_re))


# --------------------------------------------------------------- F06/F07/F37
def test_f06_f07_f37():
    print("\n== F06/F07/F37: judge evidence scans the role-bearing source corpus ==")
    root = scratch("f06_")
    sb = root / "runs" / "r1_wstruct1"
    pkg = sb / "rewritten"
    write(pkg / "submit-cnb-62-3-suppAll.tex",
          "% Supplementary Note 1\n\\section*{Abstract}\n" + "word " * 8
          + "\n\\section{Main}\n" + "body " * 100)
    write(pkg / "main.md", "# Main\n\nSee Figure 1.\n")
    write(pkg / "figures" / "Figure1.jpg", b"\xff\xd8\xff\xd9")
    write(pkg / "code" / "README.md", "Run `python3 code/a.py`.\n")
    rec = {"id": "r1_wstruct1", "kind": "rewrite", "round": 1, "sandbox": "runs/r1_wstruct1"}

    class Ctx:
        def run(self, rid):
            return rec if rid == "r1_wstruct1" else None

        def sandbox_of(self, r):
            return root / r["sandbox"]

    Ctx.root = root
    view = sb / "target"
    write(view / "f0001.md", "# Main\n\nSee Figure 1.\n")
    write(view / "d01" / "f0002.tex", "% Supplementary Note 1\n")
    write(view / "d02" / "f0003.jpg", b"\xff\xd8\xff\xd9")
    captured = {}

    def fake_code_side(ctx, corpus_dir, label, sources=None):
        corpus_dir = Path(corpus_dir)
        captured["corpus"] = corpus_dir
        captured["files"] = sorted(
            p.relative_to(corpus_dir).as_posix()
            for p in corpus_dir.rglob("*") if p.is_file())
        # judge_target_code_evidence cleans its temporary corpus before returning,
        # so the role-dependent checks must run while the corpus still exists.
        captured["display_gaps"] = PP.package_display_item_rows(
            corpus_dir, PP.submission_not_carried_areas_plain())
        captured["submission_references"] = PP.non_submitted_reference_rows(
            corpus_dir, PP.submission_not_carried_areas_plain())
        captured["code_readme"] = PP.is_code_rel("code/README.md")
        return {"format": {"rows": []}, "label": label}

    old = PP.code_side_evidence
    PP.code_side_evidence = fake_code_side
    try:
        PP.judge_target_code_evidence(Ctx(), {"id": "r1_judge_wstruct1_j1", "kind": "judge",
                                              "round": 1, "target_id": "wstruct1"},
                                      view)
    finally:
        PP.code_side_evidence = old
    check("F06 judge evidence materializes the original-name corpus, not fNNNN view",
          "submit-cnb-62-3-suppAll.tex" in captured.get("files", [])
          and "figures/Figure1.jpg" in captured.get("files", [])
          and "code/README.md" in captured.get("files", [])
          and not any(n.startswith(("f0", "d0")) for n in captured.get("files", [])),
          captured.get("files"))
    gaps = captured.get("display_gaps") or []
    check("F07 PKG-4 sees the original figure-name label (no coverage gap)",
          not any(r.get("gap") for r in gaps), gaps[:2])
    subrefs = captured.get("submission_references") or []
    check("F37 the code README is recognised as code/ (not submission prose)",
          captured.get("code_readme") is True
          and not any(str(r.get("file") or "").startswith("code/")
                      for r in subrefs),
          (captured.get("code_readme"), subrefs[:2]))


# ------------------------------------------------------------------ F09/F10
def test_f09_f10():
    print("\n== F09/F10: judge view preserves sanitized images and submitted PDFs ==")
    def chunk(kind, data):
        import zlib
        return (len(data).to_bytes(4, "big") + kind + data
                + zlib.crc32(kind + data).to_bytes(4, "big"))

    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", b"\x00" * 13)
           + chunk(b"tEXt", b"Author\x00Alice") + chunk(b"eXIf", b"II*\x00")
           + chunk(b"IDAT", b"PIXELS") + chunk(b"IEND", b""))
    p_out, p_notes = PP._judge_image_bytes(png, ".png")
    check("F09 PNG metadata chunks are stripped while pixels survive",
          p_out is not None and b"Alice" not in p_out and b"PIXELS" in p_out
          and b"eXIf" not in p_out, p_notes)

    def seg(marker, payload):
        return bytes([0xFF, marker]) + (len(payload) + 2).to_bytes(2, "big") + payload
    jpeg = b"\xff\xd8" + seg(0xE0, b"JFIF") + seg(0xE1, b"EXIF-ALICE") + seg(0xDA, b"SCAN") + b"\xff\xd9"
    j_out, j_notes = PP._judge_image_bytes(jpeg, ".jpg")
    check("F09 JPEG APP1/EXIF metadata is stripped while scan data survives",
          j_out is not None and b"ALICE" not in j_out and b"SCAN" in j_out, j_notes)

    # Minimal valid EMF header with a description string.
    desc = "Alice Author".encode("utf-16-le")
    hdr = bytearray(88)
    hdr[0:4] = (1).to_bytes(4, "little")
    hdr[4:8] = (88).to_bytes(4, "little")
    hdr[40:44] = b" EMF"
    hdr[60:64] = (len("Alice Author")).to_bytes(4, "little")
    hdr[64:68] = (88).to_bytes(4, "little")
    eof = (14).to_bytes(4, "little") + (20).to_bytes(4, "little") + b"\x00" * 12
    emf = bytes(hdr) + desc + eof
    e_out, e_notes = PP._judge_image_bytes(emf, ".emf")
    check("F09 a valid EMF is sanitized in place (description stripped, non-empty)",
          e_out is not None and len(e_out) == len(emf)
          and b"Alice" not in e_out and b"Alice".decode().encode("utf-16-le") not in e_out,
          e_notes)
    # Embedded docx media with EXIF is not zeroed.
    doc = io.BytesIO()
    with zipfile.ZipFile(doc, "w") as z:
        z.writestr("word/document.xml", f'<w:document {W}><w:body><w:p/></w:body></w:document>')
        z.writestr("word/media/photo.jpg", jpeg)
    out, notes = PP._sanitize_ooxml_bytes(doc.getvalue())
    with zipfile.ZipFile(io.BytesIO(out)) as z:
        media = z.read("word/media/photo.jpg")
    check("F09 embedded EXIF JPEG is sanitized, not blanked to zero bytes",
          media.startswith(b"\xff\xd8") and b"ALICE" not in media and len(media) > 2
          and not any("blanked in the judge view" in n for n in notes),
          (len(media), notes))

    attachment = (b"%PDF-1.4\n1 0 obj\n<< /EmbeddedFiles 1 0 R >>\nendobj\n"
                  b"2 0 obj\n<< /Type /Filespec /UF (secret.docx) /Desc (Alice private) >>\n"
                  b"endobj\n3 0 obj\n<< /Type /EmbeddedFile /Length 6 >>\nstream\nSECRET\n"
                  b"endstream\nendobj\n%%EOF")
    safe, safe_notes = PP._sanitize_pdf_bytes(attachment)
    check("F10 an attachment PDF is sanitized in place instead of omitted",
          safe is not None and b"secret.docx" not in safe and b"Alice private" not in safe
          and b"SECRET" not in safe and PP._pdf_attachment_problem(safe) == ""
          and not PP._judge_view_omission(safe_notes), safe_notes)
    p = scratch("f10_") / "attachment.pdf"
    p.write_bytes(attachment)
    _fm, survivors, omitted = PP._view_plan([("attachment.pdf", p)], 1, "a1", "seed")
    check("F10 the sanitized attachment PDF survives into the judge view",
          "attachment.pdf" not in omitted
          and any(rel == "attachment.pdf" for rel, _ in survivors))

    # XFA's standalone /Type/EmbeddedFile streams are content, not attachments.
    xfa = (b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog /XFA [(template) 2 0 R] >>\nendobj\n"
           b"2 0 obj\n<< /Type /EmbeddedFile /Filter /FlateDecode /Length 4 >>\nstream\n"
           b"DATA\nendstream\nendobj\n%%EOF")
    xout, xnotes = PP._sanitize_pdf_bytes(xfa)
    check("F10 an XFA form PDF is not omitted as an attachment",
          xout is not None and b"DATA" in xout, xnotes)


# --------------------------------------------------------------------- F11
def test_f11():
    print("\n== F11: judge omission note never reveals source-relative filenames ==")
    import hashlib
    ctx = SimpleNamespace(root=scratch("f11_"), cfg={},
                          state={"judge_salt": "s" * 32, "runs": {}})
    seed = PP.judge_view_seed_for(ctx, 1, "orig", 1)
    kh = lambda vs: hashlib.sha256(str(vs).encode("utf-8")).hexdigest()[:12]
    kt = f"1:orig:{kh(seed + '|target')}"
    kf = f"1:wstruct1:{kh(seed + '|v1')}"
    ctx.state["view_transform_warnings"] = {
        kt: ["submit-cnb-62-nr-reporting-summary-filled.pdf: PDF carries an embedded "
             "file attachment; metadata left as is; omitted from the judge view",
             "submit-secret.docx (judge view f0005.docx): embedded part "
             "'word/media/image1.emf' could not be made anonymous; it was blanked in "
             "the judge view"],
        f"1:wstruct1:{kh(seed + '|v1')}": ["raw-data/hpep-v07.zip: over budget; "
                                     "omitted from the judge view"]}
    ctx.state["view_regenerate_pdfs"] = {
        kf: {"draft.pdf": "draft.pdf: metadata could not be blanked; omitted from the "
                          "judge view -- the judge regenerates it from the editable "
                          "source draft.tex"}}
    note = PP.judge_view_omission_note(ctx, 1, "orig", 1, {"v1": "wstruct1"})
    forbidden = ["reporting-summary-filled.pdf", "submit-secret.docx",
                 "hpep-v07.zip", "draft.pdf", "draft.tex", "raw-data/"]
    check("F11 no original source-relative filename appears in the judge omission note",
          not any(x in note for x in forbidden), note[:500])
    check("F11 the note still reports counts and the anonymous blanked view filename",
          "BLANKED" in note and "f0005.docx" in note
          and "PDF(s)" in note and "file(s)" in note, note[:500])


# --------------------------------------------------------------------- F12
def test_f12():
    print("\n== F12: judge-view text references rewrite source directory prefixes ==")
    fm = {
        "code/README_RERUN.md": "d01/f0001.md",
        "code/a.py": "d01/f0003.py",
        "raw-data/hpep-v07.zip": "evidence/raw-data/s01/f0001.zip",
        "raw-data/source_data/t.csv": "evidence/raw-data/s01/s01/f0002.csv",
        "figures/FigureS3.png": "d02/f0001.png",
        "main.tex": "f0001.tex",
    }
    txt = ("Run from root with `code/` and `raw-data/`: "
           "python3 code/a.py --zip raw-data/hpep-v07.zip --out code/auprc_out; "
           "data in raw-data/source_data/ and figures/; "
           "see https://example.org/code/a.py")
    out = PP._rewrite_view_references(txt, "code/README_RERUN.md", "d01/f0001.md", fm)
    check("F12 code/ and raw-data/ prefixes are rewritten to view paths",
          "d01/f0003.py" in out and "evidence/raw-data/s01/f0001.zip" in out
          and "d01/auprc_out" in out and "evidence/raw-data/s01/s01/" in out
          and "d02/" in out, out)
    check("F12 no dangling source directory prefix remains (URL untouched)",
          "python3 code/" not in out and "raw-data/hpep" not in out
          and "https://example.org/code/a.py" in out, out)


# --------------------------------------------------------------------- F15
def test_f15():
    print("\n== F15: apply_results keeps the launch timestamp, not the completion time ==")
    rec = {"id": "r1_wstruct1", "kind": "rewrite", "round": 1, "sandbox": "runs/r1_wstruct1",
           "last_attempt_started": "2026-01-01T00:00:00+00:00"}
    ctx = SimpleNamespace(run=lambda rid: rec, save_state=lambda: None,
                          sandbox_of=lambda r: Path("/nonexistent"))
    old = (PP.postcheck, PP.record_attempt, PP.print_failure,
           PP.capture_agent_session_id)
    PP.postcheck = lambda c, r: None
    PP.record_attempt = lambda *a, **k: None
    PP.print_failure = lambda *a, **k: None
    PP.capture_agent_session_id = lambda c, r: ""
    try:
        PP.apply_results(ctx, {"r1_wstruct1": {"rc": 1, "dur": 1.0, "error": "boom"}})
    finally:
        (PP.postcheck, PP.record_attempt, PP.print_failure,
         PP.capture_agent_session_id) = old
    check("F15 started equals the recorded agent launch time",
          rec.get("started") == "2026-01-01T00:00:00+00:00", rec.get("started"))


# --------------------------------------------------------------------- F16
def test_f16():
    print("\n== F16: bracketed date shapes are not numeric citations ==")
    check("F16 parse_nums rejects [2026-10], [2026-1], [2026-10-13]",
          EC.parse_nums("2026-10") == [] and EC.parse_nums("2026-1") == []
          and EC.parse_nums("2026-10-13") == []
          and EC.parse_nums("12-14") == [12, 13, 14])


# ------------------------------------------------------------- F18/F19/F20
def test_f18_f19_f20():
    print("\n== F18/F19/F20: MCP TOML entry parsing agrees and decodes escapes ==")
    d = scratch("f18_")
    cfg = d / "config.toml"
    node = d / "node"
    write(node, "#!/bin/sh\n")
    node.chmod(0o755)
    srv = d / "server.js"
    write(srv, "// server\n")
    old = PP.codex_config_path
    PP.codex_config_path = lambda: cfg
    try:
        write(cfg, f'[mcp_servers."srv"]\ncommand = "{node}"\nargs = ["{srv}"]\n'
                   f'[mcp_servers."srv".env]\nKEY = "value"\n')
        spec = PP.mcp_server_spec("srv")
        check("F18 quoted TOML MCP server header and env subtable are discovered",
              spec.get("command") == str(node) and spec.get("args") == [str(srv)]
              and spec.get("env") == {"KEY": "value"}, spec)
        check("F18 the usability probe agrees the quoted server is usable",
              PP.mcp_server_unusable_reason("srv") == ""
              and PP.mcp_server_configured("srv") is True,
              PP.mcp_server_unusable_reason("srv"))

        escaped = "".join(f"\\u{ord(c):04x}" for c in str(node))
        write(cfg, f'[mcp_servers.srv]\ncommand = "{escaped}"\nargs = ["{srv}"]\n')
        check("F19 TOML command escapes are decoded before the usability check",
              PP.mcp_server_spec("srv").get("command") == str(node)
              and PP.mcp_server_unusable_reason("srv") == "",
              (PP.mcp_server_spec("srv"), PP.mcp_server_unusable_reason("srv")))

        write(cfg, f'[mcp_servers.srv]\nargs = ["{srv}"]\n')
        reason = PP.mcp_server_unusable_reason("srv")
        check("F20 a command-less entry with a quoted path is reported unconfigured",
              PP.mcp_server_spec("srv") == {} and bool(reason)
              and PP.mcp_server_configured("srv") is False, reason)
        write(cfg, f'[mcp_servers.srv]\n# command = "{node}"\nargs = ["{srv}"]\n')
        check("F20 a commented quoted path does not satisfy the probe",
              bool(PP.mcp_server_unusable_reason("srv"))
              and PP.mcp_server_configured("srv") is False,
              PP.mcp_server_unusable_reason("srv"))
    finally:
        PP.codex_config_path = old


# --------------------------------------------------------------------- F22
def test_f22():
    print("\n== F22: count_words masks nested JSON FIELD markers completely ==")
    probe = ('[[FIELD: ADDIN ZOTERO_ITEM CSL_CITATION '
             '{"properties":{"note":"should not count words here"},'
             '"date-parts":[[2024,3,4]],"citationID":"abc"}]] real text')
    masked = CW._mask_field_markers(probe)
    check("F22 nested CSL JSON tail is masked, not counted as prose",
          "citationID" not in masked and "should not count" not in masked
          and masked.strip() == "real text", repr(masked))


# ------------------------------------------------------------ F24/F26/F28
def test_f24_f26_f28():
    print("\n== F24/F26/F28: occurrences/conventions mask fields and read boundedly ==")
    d = scratch("f24_")
    work = d / "work"
    corpus = work / "corpus"
    corpus.mkdir(parents=True)
    text = ('Prose [Term] here and Term used here.\n'
            '[[FIELD: ADDIN ZOTERO_ITEM CSL_CITATION '
            '{"citationID":"abc","title":"Term in citation JSON"}]] real text\n'
            '[[FIELD: ADDIN ZOTERO_BIBL {"uncited":[],"omitted":[]}]] '
            '1. Author. Term in bibliography title. 2020.\n')
    write(corpus / "main.md.txt", text)
    proc = subprocess.run(
        [sys.executable, str(WS / "paper-skills/paper-review/scripts/extract_occurrences.py"),
         "--work", str(work), "--term", "Term"],
        capture_output=True, text=True)
    rows = json.loads((work / "occurrences_Term.json").read_text(encoding="utf-8"))
    occ = rows[0]["occurrences"] if isinstance(rows, list) else rows["occurrences"]
    check("F24 FIELD JSON and unheaded Zotero bibliography occurrences are excluded",
          proc.returncode == 0 and len(occ) == 2
          and all(r["line"] == 1 for r in occ), occ)
    docs = EN.read_text_files(str(corpus))
    enum_rows = EN.collect_family_rows(docs, [("project family", ["Term"])])
    check("F26 enumerate_conventions excludes FIELD JSON and Zotero bibliography",
          len(enum_rows) == 2 and all(r["line"] == 1 for r in enum_rows), enum_rows)
    masked_lines = EO.mask_field_markers(text).split("\n")
    check("F24 find_reference_region recognises the Zotero bibliography marker",
          EO.find_reference_region(masked_lines,
                                   zotero_bibl_lines=EO.field_marker_lines(text))
          is not None)

    # F28: a symlinked corpus file is refused by the bounded no-follow reader.
    outside = d / "outside.txt"
    write(outside, "Term outside the corpus\n")
    (corpus / "link.md.txt").symlink_to(outside)
    work2 = d / "work2"
    (work2 / "corpus").mkdir(parents=True)
    (work2 / "corpus" / "link.md.txt").symlink_to(outside)
    proc2 = subprocess.run(
        [sys.executable, str(WS / "paper-skills/paper-review/scripts/extract_occurrences.py"),
         "--work", str(work2), "--term", "Term"],
        capture_output=True, text=True)
    rows2 = json.loads((work2 / "occurrences_Term.json").read_text(encoding="utf-8"))
    occ2 = rows2[0]["occurrences"] if isinstance(rows2, list) else rows2["occurrences"]
    check("F28 a symlinked corpus file is not read through open()",
          proc2.returncode == 0 and occ2 == []
          and "file-unreadable" in proc2.stderr, (occ2, proc2.stderr[-200:]))


# --------------------------------------------------------------------- F29
def test_f29():
    print("\n== F29: guideline conform prompt does not leak its temporary sandbox ==")
    src = scratch("f29src_")
    write(src / "main.docx", b"x")
    before = {p.name for p in Path(tempfile.gettempdir()).glob("paper-conform-prompt-*")}
    ctx = SimpleNamespace(cfg={}, root=scratch("f29root_"),
                          state={"judge_salt": "s" * 32, "runs": {}})
    PP.apply_guideline_conform_prompt(ctx, src, sandbox=None,
                                     execution_profile="medium")
    after = {p.name for p in Path(tempfile.gettempdir()).glob("paper-conform-prompt-*")}
    check("F29 no paper-conform-prompt-* temp directory remains after rendering",
          after == before, sorted(after - before))


# --------------------------------------------------------------------- F31
def test_f31():
    print("\n== F31: XML guideline with a leading comment is parsed as XML ==")
    xml = ('<!-- policy note -->\n'
           '<paper-refine-author-instruction version="1">'
           '<override action="ignore" target="F-001"/>'
           '</paper-refine-author-instruction>')
    parsed = PP.parse_paper_refine_guideline(xml)
    check("F31 a leading XML comment still selects the XML parser",
          PP.looks_like_xml_guideline(xml) is True
          and not parsed["problems"]
          and any(d.get("action") == "ignore" and d.get("target") == "F-001"
                  for d in parsed["directives"]), parsed)
    check("F31 a leading processing instruction is also accepted",
          PP.looks_like_xml_guideline(
              '<?pi x?>\n<paper-refine-author-instruction version="1"/>') is True)


# ------------------------------------------------------------- F32/F33/F38
def test_f32_f33_f38():
    print("\n== F32/F33/F38: docx comment masking and author-line predicate ==")
    frag = ('<!-- <w:instrText> ADDIN ZOTERO_ITEM </w:instrText> -->'
            '<w:r><w:t>See raw-data/x.tsv</w:t></w:r>')
    check("F38 parts_has_field ignores a commented-out field",
          FMT.parts_has_field(frag) is False
          and FMT.parts_has_field('<w:r><w:instrText> X </w:instrText></w:r>') is True)
    para = '<!-- <w:ins/> --><w:p><w:r><w:br w:type="page"/></w:r></w:p>'
    check("F32 a live break with only a commented revision mark is break-only",
          FMT._break_only_paragraph(para) is True)
    check("F32 a live tracked deletion beside a break still protects the paragraph",
          FMT._break_only_paragraph(
              '<w:p><w:del><w:r><w:delText>x</w:delText></w:r></w:del>'
              '<w:r><w:br w:type="page"/></w:r></w:p>') is False)
    doc = (f'<w:document {W}><w:body><w:p><w:r><w:t>Heading</w:t></w:r></w:p>'
           '<w:p><!-- <w:br w:type="page"/> --></w:p>'
           '<w:p><!-- <w:ins/> --></w:p><w:p><w:r><w:t>After</w:t></w:r></w:p>'
           '</w:body></w:document>')
    groups, _prescribed = FMT.stray_empty_paragraph_groups(
        FMT.paragraphs(doc), {"max_empty_paragraph_run": 0})
    check("F32 commented break/revision markup does not make an empty paragraph content",
          bool(groups), groups)
    check("F33 the umbrella heading is not an author line",
          FMT._looks_like_author_line("Author Contributions and Funding") is False
          and FMT._looks_like_author_line("Author Contributions") is False
          and FMT._looks_like_author_line("Ann Author, Bob Author") is True)


# ------------------------------------------------------------ F34/F35/F36
def test_f34_f35_f36():
    print("\n== F34/F35/F36: declared document roles and submission flags are honoured ==")
    try:
        PP.configure_document_roles({"items": [
            {"path": "supplement.docx", "role": "main_manuscript", "submission": True}]})
        check("F34 a declared main manuscript named supplement.docx gets the main template",
              Path(PP.template_for_package_file(
                  Path("supplement.docx"),
                  {"main": "M.docx", "supplementary": "S.docx"})).name == "M.docx")
        PP.configure_document_roles({"items": [
            {"path": "SI.tex", "role": "supplementary_information", "submission": True}]})
        check("F34 a declared supplementary SI.tex gets the supplementary template",
              Path(PP.template_for_package_file(
                  Path("SI.tex"),
                  {"main": "M.docx", "supplementary": "S.docx"})).name == "S.docx")
        d = scratch("f35_")
        write(d / "SI.tex", "\\section*{Abstract}\n" + "word " * 8
              + "\n\\section{Intro}\n" + "body " * 100)
        ctx = SimpleNamespace(cfg={}, root=d)
        res = PP.scan_lengths_in_sources(
            [(d, "", ())], profile=PP.venue_profile_of(ctx, required=False))
        check("F35 a declared supplementary document is skipped by the article caps",
              (res.get("rows") or []) == [] and "SI.tex" in (res.get("skipped") or []),
              res.get("rows"))
        root = scratch("f36_")
        write(root / "submi_note.txt", "unsubmitted note\n")
        write(root / "pipeline_config.json", "{}")
        PP.configure_document_roles({"items": [
            {"path": "submi_note.txt", "role": "main_manuscript", "submission": False}]})
        _decl, is_sub = PP.declared_submission_filter(root)
        check("F36 submission:false excludes the document from prose scans and the set",
              PP.is_non_manuscript_rel("submi_note.txt") is True
              and is_sub("submi_note.txt") is False, _decl)
        PP.configure_document_roles({"items": [
            {"path": "extra.docx", "role": "main_manuscript", "submission": True}]})
        _decl2, is_sub2 = PP.declared_submission_filter(scratch("f36b_"))
        check("F36 a declared submission:true file is included by the submission filter",
              is_sub2("extra.docx") is True)
        # A legacy root (no submi* path) must keep the legacy fallback when one
        # document is declared submission:false; only that document is excluded.
        legacy = scratch("f36_legacy_")
        write(legacy / "main.md", "# Main\n\nBody.\n")
        write(legacy / "note.txt", "unsubmitted note\n")
        write(legacy / "README.md", "Only `main.*` will be submitted.\n")
        PP.configure_document_roles({"items": [
            {"path": "note.txt", "role": "main_manuscript", "submission": False}]})
        _decl3, is_sub3 = PP.declared_submission_filter(legacy)
        check("F36 a legacy root keeps its README fallback beside a submission:false document",
              _decl3.get("policy") == "legacy-readme-fallback"
              and "main.md" in (_decl3.get("files") or [])
              and is_sub3("main.md") is True and is_sub3("note.txt") is False,
              _decl3)
        legacy_no_readme = scratch("f36_legacy2_")
        write(legacy_no_readme / "main.md", "# Main\n\nBody.\n")
        write(legacy_no_readme / "note.txt", "unsubmitted note\n")
        _decl4, is_sub4 = PP.declared_submission_filter(legacy_no_readme)
        check("F36 a legacy root without a README keeps non-declared files submitted",
              is_sub4("main.md") is True and is_sub4("note.txt") is False,
              _decl4)
    finally:
        PP.configure_document_roles(None)


def test_f34_declared_role_consumers():
    print("\n== F34: declared roles outrank filenames in template conformance and PKG scans ==")
    try:
        d = scratch("f34_consumers_")
        write(d / "supplement.tex",
              "\\documentclass{article}\n\\section{Introduction}\nBody.\n")
        PP.configure_document_roles({"items": [
            {"path": "supplement.tex", "role": "main_manuscript", "submission": True}]})
        res = PP.scan_template_conformance(
            [(d, "", ())], {"mandatory_sections": ["Introduction"],
                            "documentclass": "article"})
        check("F34 a declared main supplement.tex satisfies main template conformance",
              not (res.get("missing_sections") or [])
              and res.get("class_ok") is True,
              {"missing_sections": res.get("missing_sections"),
               "class_ok": res.get("class_ok")})
        p = scratch("f34_consumers_pkg_")
        write(p / "reporting-summary.txt",
              "There was no overlap between parameter tuning and evaluation.\n")
        write(p / "supplement.md",
              "# Methods\nWe selected the threshold on the evaluation datasets.\n")
        PP.configure_document_roles({"items": [
            {"path": "supplement.md", "role": "main_manuscript", "submission": True},
            {"path": "reporting-summary.txt", "role": "supplementary_information",
             "submission": True}]})
        rows = PP.scan_form_method_conflicts(p)
        check("F34 a declared main supplement.md is read by the PKG-17 main-text scan",
              any(r.get("rule") == "PKG-17" for r in rows), rows[:1])
    finally:
        PP.configure_document_roles(None)


# ------------------------------------------------ N01/N02 remaining role consumers
def test_remaining_declared_role_consumers():
    print("\n== N01/N02: declared roles reach the remaining legacy-readme/removal checks ==")
    try:
        d = scratch("n01_")
        write(d / "supplement.docx", b"placeholder main manuscript")
        write(d / "README.md", "Only `supplement.*` will be submitted.\n")
        PP.configure_document_roles({"items": [
            {"path": "supplement.docx", "role": "main_manuscript", "submission": True}]})
        out = PP.legacy_declared_submission_set(d)
        check("N01 a declared main manuscript named supplement.docx satisfies the legacy declaration",
              out.get("declared") is True
              and "supplement.docx" in (out.get("files") or []), out)

        p = scratch("n02_")
        write(p / "SI_data.docx", b"placeholder supplementary")
        write(p / "notes_data.docx", b"placeholder auxiliary")
        write(p / "revision_report.json", {"removed_files": [
            {"file": "SI_data.docx", "finding": "none",
             "reason": "declared removal"},
            {"file": "notes_data.docx", "finding": "none",
             "reason": "auxiliary data drop"}]})
        PP.configure_document_roles({"items": [
            {"path": "SI_data.docx", "role": "supplementary_information",
             "submission": True}]})
        removed = PP.declared_removed_files(p)
        check("N02 a declared supplementary *_data.docx is not a removable submission document",
              "SI_data.docx" not in removed, removed)
        check("N02 an undeclared auxiliary *_data.docx stays eligible",
              "notes_data.docx" in removed, removed)

        # A submission:false declaration excludes the document from the
        # submitted set (F36): it cannot make a README declaration plausible,
        # and it is not a mandatory submission document for removal accounting.
        d_false = scratch("n01_false_")
        write(d_false / "supplement.docx", b"placeholder unsubmitted")
        write(d_false / "README.md", "Only `supplement.*` will be submitted.\n")
        PP.configure_document_roles({"items": [
            {"path": "supplement.docx", "role": "main_manuscript",
             "submission": False}]})
        out_false = PP.legacy_declared_submission_set(d_false)
        check("N01 a submission:false document cannot make the legacy declaration plausible",
              out_false.get("declared") is False, out_false)

        p_false = scratch("n02_false_")
        write(p_false / "SI_data.docx", b"placeholder unsubmitted supplementary")
        write(p_false / "revision_report.json", {"removed_files": [
            {"file": "SI_data.docx", "finding": "none",
             "reason": "declared removal"}]})
        PP.configure_document_roles({"items": [
            {"path": "SI_data.docx", "role": "supplementary_information",
             "submission": False}]})
        removed_false = PP.declared_removed_files(p_false)
        check("N02 a declared submission:false supplementary stays removable",
              "SI_data.docx" in removed_false, removed_false)
    finally:
        PP.configure_document_roles(None)


# --------------------------------------------------------------------- F40
def test_f40():
    print("\n== F40: status merges the repaired champion's post-repair stats ==")
    rrec = {"champion": "cr", "champion_rep": "cr",
            "stats": {"orig": {"median": 0.5}, "wstruct1": {"median": 0.5}},
            "post_repair": {"final_champion": "cr",
                            "aggregate": {"stats": {
                                "cr": {"n": 2, "median": 1.0, "mean": 1.0}}}}}
    agg = PP.merge_post_repair_agg({"field": list(rrec["stats"]),
                                    "stats": dict(rrec["stats"])}, rrec)
    check("F40 merge_post_repair_agg exposes the cr median/mean",
          agg["stats"]["cr"]["median"] == 1.0 and agg["stats"]["cr"]["mean"] == 1.0)
    import inspect
    src = inspect.getsource(PP.cmd_status)
    check("F40 cmd_status uses merge_post_repair_agg for the round table",
          "merge_post_repair_agg" in src)


def main():
    tests = [
        test_f01_f02, test_f03, test_f04_f05, test_f06_f07_f37, test_f09_f10,
        test_f11, test_f12, test_f15, test_f16, test_f18_f19_f20, test_f22,
        test_f24_f26_f28, test_f29, test_f31, test_f32_f33_f38,
        test_f34_f35_f36, test_f34_declared_role_consumers,
        test_remaining_declared_role_consumers, test_f40,
    ]
    try:
        for t in tests:
            t()
    finally:
        cleanup()
    if FAILS:
        print(f"\nFAILED: {len(FAILS)} check(s): {FAILS}")
        return 1
    print("\nOK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
