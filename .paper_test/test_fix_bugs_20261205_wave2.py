#!/usr/bin/env python3
"""Regression tests for the 2026-12-05 fix-bugs wave 2.

One `[ok ]`/`[FAIL]` line per check; every check asserts the POST-FIX
behaviour of one confirmed candidate from
debug_runs/20261205-110120/03_fix_bugs/fix_bugs_report.md.

Run: python3 .paper_test/test_fix_bugs_20261205_wave2.py
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
WS = HERE.parent
sys.path.insert(0, str(WS))

import paper_refine_pipeline as pp

FAILS = []
TMP = []


def check(name, cond, detail=""):
    if cond:
        print(f"[ok ] {name}")
    else:
        FAILS.append(name)
        print(f"[FAIL] {name}" + (f"  -- {detail}" if detail else ""))


def scratch(tag):
    p = Path(tempfile.mkdtemp(prefix=f"fb1205w2_{tag}_"))
    TMP.append(p)
    return p


def pdf(objs, trailer):
    out = b"%PDF-1.4\n"
    for n, body in objs:
        out += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    return out + b"trailer\n" + trailer + b"\n%%EOF\n"


# ---------------------------------------------------------------------------
# C031/F043 -- Rule 9 names the filename-prefix contract the code implements
# ---------------------------------------------------------------------------
def c031():
    policy = (WS / "docs/agent-policy/coverage-and-delivery.md").read_text()
    check("C031 Rule 9 says the analysis code is never part of the assembled submission",
          "never part of the assembled submission" in policy
          and "submitted only when the operator asks" not in policy)


# ---------------------------------------------------------------------------
# C044/F058 -- standalone revise prompt carries V0 and honours A8
# ---------------------------------------------------------------------------
def c044():
    prompt = (WS / "paper-skills/prompts/address_issues.prompt.md").read_text()
    flat_prompt = " ".join(prompt.split())
    v_at = flat_prompt.find("- **V — Validate.**")
    v_end = flat_prompt.find("Artifacts A1–A9", v_at)
    v_step = (flat_prompt[v_at:v_end if v_end != -1 else v_at + 2000]
              if v_at != -1 else "")
    check("C044 the standalone V step carries V0 final content token",
          "V0 final content token" in v_step)
    check("C044 V3 runs only user-VALIDATED sweep definitions",
          "that the user has VALIDATED" in v_step
          and "PLUS any sweep definitions" not in v_step)


# ---------------------------------------------------------------------------
# C070/F091 -- an unreadable corpus document is a named gap
# ---------------------------------------------------------------------------
def c070():
    root = scratch("c070")
    (root / "main.docx").write_bytes(b"not a zip")
    (root / "good.docx").write_bytes(_minimal_docx(b"Hello there."))
    problems, docs = [], []
    docs = pp.corpus_text_documents([(root, "", ())], problems=problems)
    check("C070 the readable document is still returned",
          any(name == "good.docx" for name, _rows in docs), str([d[0] for d in docs]))
    check("C070 the unreadable document is a named gap",
          any(p.get("document") == "main.docx" and "BadZipFile" in str(p.get("error"))
              for p in problems), str(problems))


# ---------------------------------------------------------------------------
# C076/F099 -- prune keeps the champion-producing run's sandbox
# ---------------------------------------------------------------------------
class _PruneCtx:
    def __init__(self, root, runs, done, pinned):
        self.root = root
        self.runs_dir = root / "runs"
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self._runs = runs
        self._done = set(done)
        self.state = {"pinned": pinned}
        self.reports_dir = root / "reports"
        self.saved = 0

    def rounds_count(self):
        return 1

    def round_rec(self, r):
        return {"status": "done", "pin_id": "p1"}

    def round_get(self, r):
        return self.round_rec(r)

    def runs(self):
        return list(self._runs)

    def run(self, rid):
        return next((r for r in self._runs if r.get("id") == rid), None)

    def sandbox_of(self, rec):
        return self.root / "runs" / str(rec["id"])

    def log(self, *a, **k):
        pass

    def save_state(self):
        self.saved += 1


def c076():
    root = scratch("c076")
    rec = {"id": "r1_a2_revise", "round": 1, "status": "done", "kind": "revise"}
    ctx = _PruneCtx(root, [rec], {1},
                    [{"id": "p1", "produced_by_run": "r1_a2_revise"}])
    sb = root / "runs" / "r1_a2_revise"
    sb.mkdir(parents=True)
    (sb / "revision_report.json").write_text("{}")
    pp._cmd_prune_locked(ctx, SimpleNamespace(keep_latest="0", yes=True))
    check("C076 --keep-latest 0 keeps the champion-producing sandbox", sb.is_dir())


# ---------------------------------------------------------------------------
# C083/F110 -- a forged RESULT.json is not an authenticated audit
# ---------------------------------------------------------------------------
def c083():
    sb = scratch("c083")
    (sb / "out").mkdir()
    (sb / "out" / "submit-main.md").write_text("conformed")
    (sb / "write_quality").mkdir()
    forged = {"status": "done", "role": "template-rewrite",
              "artifact_digest": pp._write_owned_digest(sb / "out"),
              "input_digests": {}}
    (sb / "write_quality" / "RESULT.json").write_text(json.dumps(forged))
    problem = pp.write_quality_problem(sb, "template-rewrite")
    check("C083 a hand-written RESULT.json is refused without the audit receipt",
          "not an authenticated audit receipt" in problem, problem)


# ---------------------------------------------------------------------------
# C090/F118 -- PDF name escapes cannot hide the author or an attachment
# ---------------------------------------------------------------------------
def c090():
    data = pdf(
        [(1, b"<< /Type /Catalog /Pages 2 0 R >>"),
         (2, b"<< /Type /Pages /Kids [5 0 R] /Count 1 >>"),
         (3, b"<< /Auth#6Fr (Alice Smith) /Titl#65 (Secret Title) >>")],
        b"<< /Root 1 0 R /Info 3 0 R /ID [<0A1B2C3D4E5F6071><0A1B2C3D4E5F6071>] >>")
    out, notes = pp._sanitize_pdf_bytes(data)
    check("C090 an escaped /Author key is blanked",
          out is not None and b"Alice Smith" not in out, str(notes))
    check("C090 an escaped /Title key is blanked", out is not None and b"Secret Title" not in out)
    att = pdf(
        [(1, b"<< /Type /Catalog /Pages 2 0 R /Names << /Embedd#65dFiles 7 0 R >> >>"),
         (2, b"<< /Type /Pages /Kids [] /Count 0 >>"),
         (3, b"<< /Author (Alice) >>"),
         (7, b"<< /Typ#65 /EmbeddedFile /UF (manuscript.docx) >>")],
        b"<< /Root 1 0 R /Info 3 0 R /ID [<AA><AA>] >>")
    out2, notes2 = pp._sanitize_pdf_bytes(att)
    check("C090 an escaped /EmbeddedFiles attachment is detected and sanitized",
          out2 is not None and b"manuscript.docx" not in out2
          and pp._pdf_attachment_problem(out2) == ""
          and not pp._judge_view_omission(notes2), str(notes2))


# ---------------------------------------------------------------------------
# C091/F119 -- XMP attribute-form author/publisher are blanked
# ---------------------------------------------------------------------------
def c091():
    xmp = (b'<rdf:Description dc:creator="Alice Smith" '
           b'dc:publisher="Secret Lab" xmp:CreatorTool="Tool"/>')
    out = pp._blank_xmp_fields(xmp)
    check("C091 dc:creator attribute is blanked", b"Alice Smith" not in out, out.decode())
    check("C091 dc:publisher attribute is blanked", b"Secret Lab" not in out)


# ---------------------------------------------------------------------------
# C092/F120 -- every /Metadata object is sanitized, not just the first
# ---------------------------------------------------------------------------
def c092():
    xmp1 = b"<x:xmpmeta><dc:title>Title</dc:title></x:xmpmeta>"
    xmp2 = (b"<x:xmpmeta><dc:creator><rdf:Seq><rdf:li>Alice Smith</rdf:li>"
            b"</rdf:Seq></dc:creator></x:xmpmeta>")
    data = pdf(
        [(1, b"<< /Type /Catalog /Pages 2 0 R /Metadata 4 0 R >>"),
         (2, b"<< /Type /Pages /Kids [5 0 R] /Count 1 >>"),
         (3, b"<< /Author (Alice) >>"),
         (4, b"<< /Type /Metadata /Subtype /XML >>\nstream\n" + xmp1 + b"\nendstream"),
         (5, b"<< /Type /Page /Parent 2 0 R /Metadata 6 0 R >>"),
         (6, b"<< /Type /Metadata /Subtype /XML >>\nstream\n" + xmp2 + b"\nendstream")],
        b"<< /Root 1 0 R /Info 3 0 R /ID [<AA><AA>] >>")
    out, notes = pp._sanitize_pdf_bytes(data)
    check("C092 a page-level XMP creator is blanked too",
          out is not None and b"Alice Smith" not in out, str(notes))


# ---------------------------------------------------------------------------
# C093/F121 -- namespace-prefixed Relationship/Override pointers are pruned
# ---------------------------------------------------------------------------
def c093():
    ct = (b'<ct:Types xmlns:ct="urn:x"><ct:Override PartName="/word/document.xml" '
          b'ContentType="a"/><ct:Override PartName="/docProps/thumbnail.jpeg" '
          b'ContentType="image/jpeg"/></ct:Types>')
    notes = []
    out = pp._prune_dropped_part_references(ct, "[Content_Types].xml",
                                            {"docprops/thumbnail.jpeg"}, notes)
    check("C093 a prefixed content-type Override is removed",
          b"thumbnail" not in out and bool(notes), (out, notes))
    rels = (b'<r:Relationships xmlns:r="urn:r"><r:Relationship Id="rId1" '
            b'Target="word/document.xml"/><r:Relationship Id="rId2" '
            b'Target="docProps/thumbnail.jpeg"/></r:Relationships>')
    notes2 = []
    out2 = pp._prune_dropped_part_references(rels, "_rels/.rels",
                                             {"docprops/thumbnail.jpeg"}, notes2)
    check("C093 a prefixed Relationship is removed",
          b"thumbnail" not in out2 and bool(notes2), (out2, notes2))


# ---------------------------------------------------------------------------
# DOCX fixture helpers (redline + OOXML candidates)
# ---------------------------------------------------------------------------
_NS = (b'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
       b'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
       b'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
       b'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
       b'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"')
_MIN_CT = (b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
           b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
           b'<Default Extension="xml" ContentType="application/xml"/>'
           b'<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
           b'</Types>')
_MIN_RELS = (b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
             b'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
             b'</Relationships>')


def _minimal_docx(text: bytes, extra=None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _MIN_CT)
        z.writestr("_rels/.rels", _MIN_RELS)
        z.writestr("word/document.xml",
                   b'<w:document ' + _NS + b'><w:body><w:p><w:r><w:t>'
                   + text + b'</w:t></w:r></w:p></w:body></w:document>')
        for name, payload in (extra or {}).items():
            z.writestr(name, payload)
    return buf.getvalue()


def _redline_pkg(path, body, media=False, thumb=False):
    ct = _MIN_CT.replace(b"</Types>",
                         (b'<Default Extension="png" ContentType="image/png"/>'
                          b'<Override PartName="/docProps/thumbnail.jpeg" ContentType="image/jpeg"/>'
                          b'</Types>') if thumb
                         else b'<Default Extension="png" ContentType="image/png"/></Types>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", _MIN_RELS)
        z.writestr("word/document.xml",
                   b'<w:document ' + _NS + b'><w:body>' + body + b'</w:body></w:document>')
        if media:
            z.writestr("word/_rels/document.xml.rels",
                       b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       b'<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/IMAGE1.PNG"/>'
                       b'</Relationships>')
            z.writestr("word/media/image1.png", b"\x89PNG\r\n\x1a\nDATA")
        if thumb:
            z.writestr("docProps/thumbnail.jpeg", b"\xff\xd8\xff\xe0thumb")


_KEEP = b'<w:p><w:r><w:t>Keep this paragraph.</w:t></w:r></w:p>'
_IMAGE_PARA = (
    b'<w:p><w:r><w:t>Deleted image paragraph </w:t></w:r><w:r><w:drawing><wp:inline>'
    b'<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
    b'<pic:pic><pic:nvPicPr><pic:cNvPr id="1" name="x"/><pic:cNvPicPr/></pic:nvPicPr>'
    b'<pic:blipFill><a:blip r:embed="rId9"/></pic:blipFill><pic:spPr/></pic:pic>'
    b'</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>')


# ---------------------------------------------------------------------------
# C094/F122 -- a case-variant media target keeps its part and relationship
# ---------------------------------------------------------------------------
def c094():
    tmp = scratch("c094")
    base, rev, out = tmp / "base.docx", tmp / "rev.docx", tmp / "out.docx"
    _redline_pkg(base, _KEEP + _IMAGE_PARA, media=True)
    _redline_pkg(rev, _KEEP)
    res = pp.redline_one_pair("builtin", [], base, rev, out)
    names, rels = [], b""
    if out.is_file():
        with zipfile.ZipFile(out) as z:
            names = z.namelist()
            rels = z.read("word/_rels/document.xml.rels") if "word/_rels/document.xml.rels" in names else b""
    check("C094 the build succeeds", res.get("ok") is True, str(res)[:200])
    check("C094 the case-variant base-only media is retained",
          "word/media/image1.png" in names, str(names))
    check("C094 its rId9 relationship is retained", b"rId9" in rels, rels.decode("latin-1"))


# ---------------------------------------------------------------------------
# C095/F123 -- an embedded SVG is anonymized, not blanked
# ---------------------------------------------------------------------------
def c095():
    svg = (b'<svg xmlns="http://www.w3.org/2000/svg"><metadata>'
           b'<dc:creator xmlns:dc="http://purl.org/dc/elements/1.1/">Alice</dc:creator>'
           b'</metadata><rect width="1" height="1"/></svg>')
    data = _minimal_docx(b"Hi", {"word/media/image1.svg": svg})
    out, notes = pp._sanitize_ooxml_bytes(data, old_rel="m.docx")
    got = b""
    if out is not None:
        with zipfile.ZipFile(io.BytesIO(out)) as z:
            got = z.read("word/media/image1.svg")
    check("C095 the embedded SVG is kept", bool(got), str(notes))
    check("C095 its author metadata is removed", b"Alice" not in got)


# ---------------------------------------------------------------------------
# C096/F124 -- a crafted stream-dict lookback is bounded
# ---------------------------------------------------------------------------
def c096():
    data = (b"%PDF-1.4\n" + b"<<" * 100 + b"(" + b">>stream\n" + b")"
            + b"y" * 400000 + b"\nendstream")
    started = time.monotonic()
    pp._sanitize_pdf_bytes(data)
    elapsed = time.monotonic() - started
    check("C096 a crafted 400 KB stream dict is rejected quickly",
          elapsed < 2.0, f"{elapsed:.2f}s")


# ---------------------------------------------------------------------------
# C097/F125 -- a kept revised thumbnail keeps its content-type Override
# ---------------------------------------------------------------------------
def c097():
    tmp = scratch("c097")
    base, rev, out = tmp / "base.docx", tmp / "rev.docx", tmp / "out.docx"
    _redline_pkg(base, _KEEP, thumb=True)
    _redline_pkg(rev, _KEEP.replace(b"Keep", b"Keep changed"), thumb=True)
    res = pp.redline_one_pair("builtin", [], base, rev, out)
    names, ct = [], b""
    if out.is_file():
        with zipfile.ZipFile(out) as z:
            names = z.namelist()
            ct = z.read("[Content_Types].xml")
    check("C097 the build succeeds", res.get("ok") is True, str(res)[:200])
    check("C097 the revised thumbnail is written",
          "docProps/thumbnail.jpeg" in names, str(names))
    check("C097 its only content-type Override survives", b"thumbnail.jpeg" in ct,
          ct.decode("latin-1"))


# ---------------------------------------------------------------------------
# C098/F126 -- a newly unmatched document makes a stored entry stale
# ---------------------------------------------------------------------------
def c098():
    import hashlib
    root = scratch("c098")
    base, rev, out = root / "non-revised", root / "revised", root / "REVISED"
    for d in (base, rev, out):
        d.mkdir()
    (base / "manuscript.tex").write_text("same")
    (rev / "manuscript.tex").write_text("same")
    (out / "manuscript.tracking-original.tex").write_text("x")

    def dg(p):
        return hashlib.sha256(p.read_bytes()).hexdigest()

    entry = {"comparisons": [{
        "ok": True, "baseline": "original", "ext": ".tex",
        "base_rel": "manuscript.tex", "revised_rel": "manuscript.tex",
        "base_digest": dg(base / "manuscript.tex"),
        "cand_digest": dg(rev / "manuscript.tex"),
        # F069: the freshness gate binds the copy's own bytes, so a hand-built
        # row must carry the digest like a real one.
        "out_sha256": dg(out / "manuscript.tracking-original.tex"),
        "out": "REVISED/manuscript.tracking-original.tex"}], "skipped": []}
    ctx = SimpleNamespace(root=root)
    baselines = [("original", [(base, "", ())], "")]
    srcs = [(rev, "", ())]
    check("C098 the unchanged entry is fresh",
          pp.tracking_entry_is_fresh(ctx, entry, baselines, srcs) is True)
    (rev / "new-supplement.tex").write_text("new")
    check("C098 a newly added document makes the entry stale",
          pp.tracking_entry_is_fresh(ctx, entry, baselines, srcs) is False)
    entry["skipped"] = [{"baseline": "original", "revised_rel": "new-supplement.tex"}]
    check("C098 a recorded skip row keeps the entry reusable",
          pp.tracking_entry_is_fresh(ctx, entry, baselines, srcs) is True)


# ---------------------------------------------------------------------------
# C099/F127 -- an arbitrary zip under a .docx name is a named omission
# ---------------------------------------------------------------------------
def c099():
    tmp = scratch("c099")
    src = tmp / "broken.docx"
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("notes.txt", b"not a document")
    data, notes = pp._transform_view_file("broken.docx", src,
                                          {"broken.docx": "f1.docx"})
    check("C099 an arbitrary zip is omitted from the judge view with a named gap",
          data is None and pp._judge_view_omission(notes), str(notes))
    src2 = tmp / "empty.docx"
    with zipfile.ZipFile(src2, "w"):
        pass
    data2, notes2 = pp._transform_view_file("empty.docx", src2,
                                            {"empty.docx": "f2.docx"})
    check("C099 an empty zip is omitted with a named gap",
          data2 is None and pp._judge_view_omission(notes2), str(notes2))


# ---------------------------------------------------------------------------
# C102/F130 -- an unnumbered reference region is UNRESOLVED, not all-orphans
# ---------------------------------------------------------------------------
def c102():
    tmp = scratch("c102")
    work = tmp / "work"
    (work / "corpus").mkdir(parents=True)
    (work / "corpus" / "main.md.txt").write_text(
        "We showed p53 stabilization [1] and MDM2 binding [2], with a third "
        "study [3] agreeing.\n\nReferences\n\n"
        "Smith J. p53 stabilization. Nature. 2019;570:1-9.\n\n"
        "Doe A. MDM2 binding. Cell. 2020;12:2-3.\n\n"
        "Roe B. Third study. Science. 2021;33:4-5.\n")
    proc = subprocess.run(
        [sys.executable, str(WS / "paper-skills/paper-review/scripts/extract_citations.py"),
         "--work", str(work), "--out", str(tmp / "out")],
        capture_output=True, text=True, timeout=120,
        env=dict(os.environ, TMPDIR=str(tmp)))
    art = tmp / "out" / "artifacts" / "M2_citations.json"
    data = json.loads(art.read_text()) if art.is_file() else {}
    check("C102 the M2 scan runs", proc.returncode == 0, proc.stderr[-300:])
    check("C102 an unnumbered reference region is marked UNRESOLVED",
          bool(data.get("m2_unresolved_by_file")), str(data.get("m2_unresolved_by_file")))
    check("C102 no false orphan is reported for that region",
          data.get("orphan_callouts") == [], str(data.get("orphan_callouts")))


CHECKS = [
    ("C031 Rule 9 filename-prefix contract", c031),
    ("C044 standalone revise prompt V0/A8", c044),
    ("C070 corpus text gap", c070),
    ("C076 prune keeps champion sandbox", c076),
    ("C083 forged conform RESULT.json", c083),
    ("C090 PDF name escapes", c090),
    ("C091 XMP attribute identity", c091),
    ("C092 every XMP object", c092),
    ("C093 prefixed pointers", c093),
    ("C094 case-variant redline media", c094),
    ("C095 embedded SVG", c095),
    ("C096 bounded PDF dict scan", c096),
    ("C097 revised thumbnail override", c097),
    ("C098 tracking freshness", c098),
    ("C099 malformed DOCX gate", c099),
    ("C102 unnumbered reference region", c102),
]

try:
    for name, fn in CHECKS:
        fn()
finally:
    for p in TMP:
        shutil.rmtree(p, ignore_errors=True)

print()
if FAILS:
    print(f"FAIL {len(FAILS)} check(s) FAILED: " + ", ".join(FAILS))
    sys.exit(1)
print(f"OK {len(CHECKS)} checks passed")
