#!/usr/bin/env python3
"""Regression suite for the 2026-12-03 fix-bugs wave 2.

Covers the candidates wave 1 left without a verdict:
F06, F10, F11, F12, F14, F16, F18, F25, F27, F29, F46, F50, F60, F126, F127.

Run:

    python3 .paper_test/test_fix_bugs_20261203_024827_wave2.py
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

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
spec = importlib.util.spec_from_file_location("paper_fix1203w2", str(WS / "paper_refine_pipeline.py"))
pp = importlib.util.module_from_spec(spec)
sys.modules["paper_fix1203w2"] = pp
spec.loader.exec_module(pp)

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"

FAILS: list = []
TMPDIRS: list = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


def write(p: Path, data: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(data, encoding="utf-8")


def cleanup() -> None:
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


def make_docx(path: Path, *texts: str, extra: dict = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in texts)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml",
                   f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>')
        z.writestr("word/styles.xml", f'<w:styles xmlns:w="{W}"/>')
        for name, data in (extra or {}).items():
            z.writestr(name, data)


def run_cli(*args, cwd=None):
    return subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), *args],
                          capture_output=True, text=True, cwd=str(cwd or WS))


def setup_root(prefix: str, source_files: dict):
    d = scratch(prefix)
    src = d / "src"
    for rel, data in source_files.items():
        p = src / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            p.write_bytes(data)
        else:
            p.write_text(data, encoding="utf-8")
    root = d / "root"
    r = run_cli("setup", "--source", str(src), "--root", str(root),
                "--rounds", "1", "--rewrites", "0", "--revises", "1",
                "--judges", "1", "--venue", "generic")
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    return d, src, root


# ---------------------------------------------------------------- F06
def test_f06_short_template_placeholder():
    print("\n== F06: a short template placeholder is leftover prose ==")
    d = scratch("f06_")
    src, sb = d / "src", d / "sb"
    (sb / "out").mkdir(parents=True)
    body_para = "The source manuscript has one normal paragraph of content."
    make_docx(src / "main.docx", body_para)
    make_docx(d / "tpl.docx", "Insert title here")
    make_docx(sb / "out" / "main.docx", body_para, "Insert title here")
    write(sb / "out" / "REPLACEMENT_LEDGER.md", '```json\n{"exceptions": []}\n```\n')
    rep = pp.template_rewrite_postcheck(sb, src, {"main": d / "tpl.docx"})
    check("F06 a surviving short placeholder is an ERROR (not only a warning)",
          rep.get("ok") is False
          and any("template guide sentence" in e for e in rep.get("errors") or [])
          and any("Insert title here" in str(x) for x in rep.get("template_prose_left") or []),
          str(rep)[:400])
    check("F06 ordinary short headings are not treated as placeholders",
          not pp._template_placeholder_like("Abstract")
          and not pp._template_placeholder_like("Figure 1")
          and pp._template_placeholder_like("Author Name"))


# ---------------------------------------------------------------- F10/F11
def test_f10_f11_raw_data_setup_only():
    print("\n== F10/F11: the raw-data rename is setup-only and the source manifest is pre-migration ==")
    d = scratch("f10_")
    src = d / "src"
    (src / "raw_data").mkdir(parents=True)
    (src / "raw_data" / "fig1.png").write_bytes(b"x")
    (src / "submit-main.md").write_text("see raw_data/fig1.png for the data\n",
                                        encoding="utf-8")
    root = d / "root"
    r = run_cli("setup", "--source", str(src), "--root", str(root),
                "--rounds", "1", "--rewrites", "0", "--revises", "1",
                "--judges", "1", "--venue", "generic")
    check("F11 setup succeeds for a legacy raw_data/ source", r.returncode == 0,
          r.stderr[-500:])
    state = json.loads((root / "state.json").read_text(encoding="utf-8"))
    raw_files = sorted((state.get("source_manifest_raw") or {}).get("files") or {})
    pristine_files = sorted((state.get("source_manifest") or {}).get("files") or {})
    check("F11 source_manifest_raw describes the OPERATOR's source (raw_data/ kept)",
          "raw_data/fig1.png" in raw_files and "raw-data/fig1.png" not in raw_files,
          str(raw_files))
    check("F11 the pristine manifest describes the migrated copy",
          "raw-data/fig1.png" in pristine_files, str(pristine_files))
    check("F11 the pristine submission text is repointed by setup",
          "raw-data/fig1.png" in (root / "non-revised" / "submit-main.md")
          .read_text(encoding="utf-8"))

    # Put the setup-only spelling back and prove no later command repeats it.
    (root / "non-revised" / "raw-data").rename(root / "non-revised" / "raw_data")
    r = run_cli("status", "--root", str(root))
    check("F10 a root with non-revised/raw_data/ is refused, not migrated again",
          r.returncode != 0 and "setup-only spelling" in (r.stderr + r.stdout)
          and (root / "non-revised" / "raw_data" / "fig1.png").is_file()
          and not (root / "non-revised" / "raw-data").exists(),
          (r.returncode, (r.stderr + r.stdout)[-400:]))
    for name in ("p09_setup.py", "p12_conflicts_decide.py", "p16_retry.py"):
        text = (WS / "paper_pipeline_parts" / name).read_text(encoding="utf-8")
        check(f"F10 {name} has no existing-root migration call",
              "migrate_legacy_area_in_existing_root" not in text)


# ---------------------------------------------------------------- F12/F16/F18
def _pty_chunk(kind: bytes, data: bytes) -> bytes:
    return (len(data).to_bytes(4, "big") + kind + data
            + b"\x00\x00\x00\x00")


def test_f12_f16_f18_judge_view_metadata():
    print("\n== F12/F16/F18: un-anonymizable payloads never enter the blinded view ==")
    d = scratch("p05w2_")
    bad = d / "bad.docx"
    bad.write_bytes(b"not a zip at all with Author Alice")
    file_map, survivors, omitted = pp._view_plan([("bad.docx", bad)], 1, "a1", "seed")
    check("F12 a malformed OOXML payload is OMITTED, not copied with a warning",
          "bad.docx" in omitted and all(rel != "bad.docx" for rel, _ in survivors)
          and "bad.docx" not in file_map, str(omitted))

    clean_png = (b"\x89PNG\r\n\x1a\n"
                 + _pty_chunk(b"IHDR", b"\x00" * 13)
                 + _pty_chunk(b"IEND", b""))
    exif_jpg = b"\xff\xd8\xff\xe1EXIF-AUTHOR-ALICE\xff\xd9"
    pdf_info = (b"%PDF-1.4\n1 0 obj\n<< /Author (Alice) >>\nendobj\n"
                b"trailer\n<< /Info 1 0 R >>\n%%EOF")
    doc = d / "embed.docx"
    with zipfile.ZipFile(doc, "w") as z:
        z.writestr("word/document.xml",
                   f'<w:document xmlns:w="{W}"><w:body><w:p><w:r><w:t>hi</w:t>'
                   f'</w:r></w:p></w:body></w:document>')
        z.writestr("word/media/photo.jpg", exif_jpg)
        z.writestr("word/media/clean.png", clean_png)
        z.writestr("word/embeddings/embedded.pdf", pdf_info)
    out, notes = pp._sanitize_ooxml_bytes(doc.read_bytes())
    with zipfile.ZipFile(io.BytesIO(out)) as z:
        media = z.read("word/media/photo.jpg")
        clean = z.read("word/media/clean.png")
        embedded = z.read("word/embeddings/embedded.pdf")
    check("F16 an EXIF-bearing embedded image is sanitized in place, not zeroed",
          b"EXIF-AUTHOR-ALICE" not in media and media.startswith(b"\xff\xd8")
          and len(media) > 2, repr(media[:60]))
    check("F16 an embedded PDF's author metadata is blanked",
          b"Alice" not in embedded, repr(embedded[:120]))
    check("F16 a metadata-free embedded image is preserved",
          clean.startswith(b"\x89PNG") and b"IHDR" in clean, repr(clean[:20]))
    check("F16/F09 no embedded image is blanked to zero bytes",
          media != b"" and embedded != b"" and clean != b"" and not any(
              "blanked in the judge view" in n for n in notes), str(notes))

    attachment = (b"%PDF-1.4\n/EmbeddedFiles 1 0 R\n1 0 obj\n"
                  b"<< /Type /Filespec /UF (secret.docx) /Desc (Alice private) >>\n"
                  b"endobj\n%%EOF")
    safe, safe_notes = pp._sanitize_pdf_bytes(attachment)
    check("F18 a PDF /EmbeddedFiles attachment is sanitized in place",
          safe is not None and not pp._judge_view_omission(safe_notes)
          and b"secret.docx" not in safe and b"Alice private" not in safe
          and pp._pdf_attachment_problem(safe) == "", str(safe_notes))
    att_file = d / "attachment.pdf"
    att_file.write_bytes(attachment)
    _fm, survivors, omitted = pp._view_plan([("attachment.pdf", att_file)], 1, "a1", "seed")
    check("F18/F10 the sanitized attachment PDF survives into the view",
          "attachment.pdf" not in omitted and any(rel == "attachment.pdf"
                                                   for rel, _ in survivors))


# ---------------------------------------------------------------- F14
def test_f14_revalidate_journal_derived_runs():
    print("\n== F14: retrying concerns/feedback/response resets the derived runs ==")
    d = scratch("f14_")
    runs: dict = {}

    def rec(rid, kind, status="done"):
        r = {"id": rid, "kind": kind, "round": 1, "status": status,
             "attempts_done": 1}
        runs[rid] = r
        (d / "runs" / rid).mkdir(parents=True, exist_ok=True)
        (d / "runs" / rid / "marker").write_text("x", encoding="utf-8")
        return r

    class Ctx:
        def __init__(self):
            self.root = d
            self.runs_dir = d / "runs"
            self.reports_dir = d / "reports"
            self.cfg = {"rounds": 1, "rewrites": 0, "revises": 1, "judges": [1],
                        "revision_mode": "major"}
            self.state = {}
            self.source_manifest = {}
            self.saved = 0

        def run(self, rid):
            return runs.get(rid)

        def runs(self, kind=None, round_no=None):
            return [r for r in runs.values()
                    if (kind is None or r.get("kind") == kind)
                    and (round_no is None or r.get("round") == round_no)]

        def sandbox_of(self, r):
            return self.runs_dir / str((r or {}).get("id") or "")

        def save_state(self):
            self.saved += 1

        def log(self, *a, **k):
            pass

    # 1. Direct freshness detection for a derived journal run.
    ctx = Ctx()
    rec("r1_concerns", "concerns")
    rec("r1_concern_audit", "concern_audit")
    prod = ctx.sandbox_of(runs["r1_concerns"])
    (prod / "concerns").mkdir(parents=True)
    (prod / "concerns" / "ledger.json").write_text("new", encoding="utf-8")
    (prod / "guided_review").mkdir()
    (prod / "guided_review" / "findings.json").write_text("new", encoding="utf-8")
    sb = ctx.sandbox_of(runs["r1_concern_audit"])
    (sb / "concerns").mkdir(parents=True)
    (sb / "concerns" / "ledger.json").write_text("STALE", encoding="utf-8")
    (sb / "guided_review").mkdir()
    (sb / "guided_review" / "findings.json").write_text("STALE", encoding="utf-8")
    probs = pp._input_freshness_problems(ctx, runs["r1_concern_audit"])
    check("F14 a done concern_audit whose concerns/ changed is stale",
          any("concerns/ no longer matches" in p for p in probs), str(probs))
    check("F14 a done concern_audit whose guided_review/ changed is stale",
          any("guided_review/ no longer matches" in p for p in probs), str(probs))

    # 2. The revalidation DAG resets the whole derived chain from concerns.
    rec("r1_concern_repair", "concern_repair")
    rec("r1_a2_revise", "revise")
    orig_fresh = pp._input_freshness_problems
    orig_move = pp.move_failed_sandbox
    orig_logs = pp.stash_logs
    pp._input_freshness_problems = (
        lambda c, r: ["forced drift"] if r.get("kind") == "concerns" else [])
    pp.move_failed_sandbox = lambda *a, **k: None
    pp.stash_logs = lambda *a, **k: None
    try:
        reset = pp.revalidate_round_inputs(ctx, 1)
    finally:
        pp._input_freshness_problems = orig_fresh
        pp.move_failed_sandbox = orig_move
        pp.stash_logs = orig_logs
    check("F14 concerns -> concern_audit -> concern_repair -> revise all reset",
          {"r1_concerns", "r1_concern_audit", "r1_concern_repair",
           "r1_a2_revise"} <= set(reset), str(reset))


# ---------------------------------------------------------------- F25/F27
COVERAGE = [{"check": c, "disposition": "clean -- basis: stub"}
            for c in list(pp.REQUIRED_REVIEW_CHECKS)]


def _review_contract_errors(sb: Path, blob: str) -> list:
    (sb / "base").mkdir(parents=True, exist_ok=True)
    (sb / "guided_review").mkdir(parents=True, exist_ok=True)
    (sb / "prior_round").mkdir(parents=True, exist_ok=True)
    (sb / "prior_round" / "findings.json").write_text(
        json.dumps({"findings": [{"id": "F-001"}]}), encoding="utf-8")
    cur = {"submission_dir": "./base", "findings": [{"id": "F-100"}],
           "coverage": COVERAGE}
    (sb / "guided_review" / "findings.json").write_text(json.dumps(cur), encoding="utf-8")
    (sb / "guided_review" / "findings.md").write_text(blob, encoding="utf-8")
    errs, warns = [], []
    pp.check_review_contract(None, sb, cur, errs, warns, scope="full")
    return [e for e in errs if "reconciled NOWHERE" in e]


def test_f25_f27_summary_note_only():
    print("\n== F25/F27: prior reconciliation markers must be in the summary note ==")
    d = scratch("f2527_")
    outside = ("# Findings\n\n## Summary note\nnothing recorded here.\n\n"
               "## Quoted evidence\n> \"prior F-001: not reproducible in base/\"\n")
    inside = ("# Findings\n\n## Summary note\n"
              "prior F-001: not reproducible in base/\n\n"
              "## Quoted evidence\n\"quoted text\"\n")
    check("F25 a marker in a quoted evidence cell does not reconcile the prior finding",
          len(_review_contract_errors(d / "outside", outside)) == 1)
    check("F25 a marker in the summary note still reconciles it",
          _review_contract_errors(d / "inside", inside) == [])

    sb = d / "audit"
    (sb / "prior_audit").mkdir(parents=True)
    (sb / "prior_audit" / "UNRESOLVED.md").write_text(
        "- base/main.md:12 — mismatch\n", encoding="utf-8")
    (sb / "guided_review").mkdir()
    (sb / "guided_review" / "findings.md").write_text(outside, encoding="utf-8")
    probs = pp.prior_audit_disposition_problems(sb, {"findings": []})
    check("F27 a prior-audit marker in a quoted cell is not a disposition",
          len(probs) == 1 and "AU-OBS-001" in probs[0], str(probs))
    audit_inside = ("# Findings\n\n## Summary note\n"
                    "prior AU-OBS-001: not reproducible in base/\n")
    (sb / "guided_review" / "findings.md").write_text(audit_inside, encoding="utf-8")
    check("F27 a prior-audit marker in the summary note is a disposition",
          pp.prior_audit_disposition_problems(sb, {"findings": []}) == [])


# ---------------------------------------------------------------- F29
def test_f29_original_representative():
    print("\n== F29: the pristine original can compete as its own baseline ==")
    def row(vs=True, digest="abc"):
        return {"n": 4, "complete": True, "vs_original_complete": vs,
                "vs_original": 0.5, "vs_original_n": 4, "vs_original_expected": 4,
                "anti_regression_ok": True, "median": 1.0, "mean": 1.0, "iqr": 0.0,
                "digest": digest, "vs_base": None, "caption_gate_ok": None}
    res = pp.derive_ranking({"orig": row(vs=False, digest="orig"),
                             "a1": row(digest="a1")},
                            ["a2"], "a1", {}, 1,
                            representatives={"a2": "orig"})
    check("F29 a representative that is `orig` is eligible, not rejected by a "
          "self-comparison it cannot have",
          "orig" in res["eligible"]
          and any("pristine original itself" in t for t in res["trace"]),
          str(res["eligible"]) + " " + str(res["trace"])[:300])


# ---------------------------------------------------------------- F46
def test_f46_scoped_decide_archives_old_decision():
    print("\n== F46: a concern-scoped decide archives the previous decision ==")
    d, _src, root = setup_root("f46_", {"main.md": "# Title\n\nSome manuscript text.\n"})
    r = run_cli("set-revision-mode", "--root", str(root), "major", "--force")
    check("F46 set-revision-mode succeeds", r.returncode == 0, r.stderr[-400:])
    (root / "reports").mkdir(exist_ok=True)
    (root / "reports" / "decision.json").write_text(json.dumps(
        {"certification": {"certified": True, "blockers": []},
         "config": {"revision_mode": "continue"}}), encoding="utf-8")
    (root / "reports" / "DECISION_REPORT.md").write_text("old decision\n",
                                                        encoding="utf-8")
    fc = root / f"corpus_{root.name}"
    fc.mkdir()
    (fc / "old.txt").write_text("old\n", encoding="utf-8")
    status = run_cli("status", "--root", str(root))
    check("F46 status does not present a continue-mode decision as this mode's answer",
          "no decision for the current revision mode" in (status.stdout + status.stderr),
          status.stdout[-600:])
    r = run_cli("decide", "--root", str(root))
    check("F46 the scoped decide still exits 0", r.returncode == 0, r.stderr[-500:])
    check("F46 decision.json / DECISION_REPORT.md / corpus are archived",
          not (root / "reports" / "decision.json").exists()
          and not (root / "reports" / "DECISION_REPORT.md").exists()
          and not fc.exists()
          and (root / "_superseded").is_dir(), r.stdout[-500:])


# ---------------------------------------------------------------- F50
def _redline_pkg(path: Path, docxml: str, rels: str, parts: dict) -> None:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml",
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
                   'content-types"><Default Extension="xml" ContentType="application/xml"/>'
                   '<Default Extension="png" ContentType="image/png"/></Types>')
        z.writestr("word/document.xml", docxml)
        z.writestr("word/_rels/document.xml.rels", rels)
        for name, data in parts.items():
            z.writestr(name, data)


def test_f50_redline_relationship_graph():
    print("\n== F50: the redline keeps base relationships/media it still references ==")
    d = scratch("f50_")
    A = "http://schemas.openxmlformats.org/drawingml/2006/main"
    doc = (lambda body: f'<w:document xmlns:w="{W}" xmlns:r="{R}" xmlns:a="{A}">'
                        f'<w:body>{body}</w:body></w:document>')
    para = "<w:p><w:r><w:t>Keep this paragraph.</w:t></w:r></w:p>"
    draw_base = ('<w:p><w:r><w:drawing><a:blip r:embed="rId5"/></w:drawing>'
                 '</w:r></w:p>')
    draw_rev = ('<w:p><w:r><w:t>new image</w:t></w:r><w:r><w:drawing>'
                '<a:blip r:embed="rId5"/></w:drawing></w:r></w:p>')
    base = d / "base.docx"
    revised = d / "revised.docx"
    out = d / "out.docx"
    _redline_pkg(base, doc(para + draw_base),
                 f'<Relationships xmlns="{PKG}">'
                 f'<Relationship Id="rId1" Type=".../styles" Target="styles.xml"/>'
                 f'<Relationship Id="rId5" Type=".../image" Target="media/image1.png"/>'
                 f'</Relationships>',
                 {"word/media/image1.png": b"BASE-IMAGE",
                  "word/styles.xml": f'<w:styles xmlns:w="{W}"/>'})
    _redline_pkg(revised, doc(para + draw_rev),
                 f'<Relationships xmlns="{PKG}">'
                 f'<Relationship Id="rId1" Type=".../styles" Target="styles.xml"/>'
                 f'<Relationship Id="rId5" Type=".../image" Target="media/image2.png"/>'
                 f'</Relationships>',
                 {"word/media/image2.png": b"REVISED-IMAGE",
                  "word/styles.xml": f'<w:styles xmlns:w="{W}"/>'})
    pp.builtin_tracked_changes(base, revised, out)
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
        doc_xml = z.read("word/document.xml")
        rel_xml = z.read("word/_rels/document.xml.rels").decode("utf-8")
    ids = {m.decode() for m in re.findall(rb'r:embed="([^"]+)"', doc_xml)}
    check("F50 base and revised relationship ids are kept distinct", len(ids) == 2, str(ids))
    ok = True
    targets = {}
    for rid in ids:
        m = re.search(r'Id="%s"[^>]*Target="([^"]+)"' % re.escape(rid), rel_xml)
        if not m:
            ok = False
            continue
        targets[rid] = m.group(1)
        if ("word/" + m.group(1)) not in names:
            ok = False
    check("F50 every retained r:embed resolves to a relationship and a package part",
          ok and set(targets.values()) == {"media/image1.png", "media/image2.png"},
          str(targets) + " parts=" + str(sorted(n for n in names if "media" in n)))


# ---------------------------------------------------------------- F60
def test_f60_applied_guideline_identity():
    print("\n== F60: applied-guideline records keep per-document entries ==")
    class C:
        state: dict = {}
    c = C()
    c.state = {}
    applied = [{"rule": "FMT-ST1", "document": "main.docx", "action": "tolerate",
                "target": "FMT-ST1", "line": "1"},
               {"rule": "FMT-ST1", "document": "supp.docx", "action": "tolerate",
                "target": "FMT-ST1", "line": "1"}]
    pp._record_applied_guideline(c, applied)
    docs = {a.get("document") for a in c.state["guideline_gate_overrides"]}
    check("F60 both documents' suppressed entries are recorded",
          docs == {"main.docx", "supp.docx"}, str(c.state))


# ---------------------------------------------------------------- F126
def test_f126_non_string_profile_fields():
    print("\n== F126: non-string profile fields are schema errors, not str() ==")
    bad = {"id": "x", "article_type": {"label": "Research Article"},
           "default_journal": {"name": "Journal X"},
           "prompt": {"subject": {"text": "a submission"}}}
    try:
        pp.normalize_venue_profile(bad)
        raised = ""
    except pp.VenueProfileError as exc:
        raised = str(exc)
    check("F126 article_type/default_journal/prompt.* objects are all reported",
          "article_type" in raised and "default_journal" in raised
          and "prompt.subject" in raised, raised[:400])
    good = pp.normalize_venue_profile(
        {"id": "x", "label": "X", "article_type": "Research Article",
         "default_journal": "Journal X",
         "prompt": {"subject": "a submission"}})
    check("F126 string values still normalize",
          good["article_type"] == "Research Article"
          and good["default_journal"] == "Journal X"
          and good["prompt"]["subject"] == "a submission", str(good.get("prompt")))


# ---------------------------------------------------------------- F127
def test_f127_profile_tokens_are_data():
    print("\n== F127: `@@...@@` in profile notes is literal data ==")
    prof = pp.VenueProfile({
        "id": "x", "label": "X",
        "length_limits": {"source": "Guidelines @@SELFCHECK@@ p.4",
                          "abstract": 10, "main_text": 20},
        "captions": {"source": "legends @@M19_REVIEW_SWEEP@@ here"},
    })
    length = pp.length_rule_text(prof)
    standing = pp.standing_exemptions_text(prof)
    check("F127 profile tokens are held out of the later template passes",
          "@@SELFCHECK@@" not in length
          and "@@M19_REVIEW_SWEEP@@" not in standing
          and "\x00PIPELINE_VENUE_LITERAL_AT_AT\x00" in standing,
          repr(length[-200:]))
    assembled = pp.apply_m19(standing, prof)
    restored = pp.restore_venue_literals(assembled)
    check("F127 M19 does not inject a rule block inside the quoted venue source",
          "@@M19_REVIEW_SWEEP@@" in restored
          and restored.count("FIGURES AND TABLE CAPTIONS") == 0,
          restored[-300:])


def main() -> int:
    try:
        test_f06_short_template_placeholder()
        test_f10_f11_raw_data_setup_only()
        test_f12_f16_f18_judge_view_metadata()
        test_f14_revalidate_journal_derived_runs()
        test_f25_f27_summary_note_only()
        test_f29_original_representative()
        test_f46_scoped_decide_archives_old_decision()
        test_f50_redline_relationship_graph()
        test_f60_applied_guideline_identity()
        test_f126_non_string_profile_fields()
        test_f127_profile_tokens_are_data()
    finally:
        cleanup()
    if FAILS:
        print(f"\n{len(FAILS)} check(s) failed: {FAILS}")
        return 1
    print("\nall wave-2 checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
