#!/usr/bin/env python3
"""Regression checks for the 2026-12-22 iteration-03 fix-bugs wave 1.

Covers the 22 verified candidates F01 F03 F04 F05 F08 F09 F11 F16 F17 F18
F36 F38 F41 F47 F50 F51 F52 F55 F56 F59 F60 F62 (local ids C01..C22).

Run:  python3 .paper_test/test_fix_bugs_20261222_iteration03_wave1.py
"""
from __future__ import annotations

import contextlib
import importlib.util
import inspect
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

WS = Path(__file__).resolve().parent.parent
PIPELINE = WS / "paper_refine_pipeline.py"
SCRIPTS = WS / "paper-skills" / "paper-review" / "scripts"
FAILS = []
TMPDIRS = []


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("fixbugs1222i3_pp", PIPELINE)
fmt = _load("fixbugs1222i3_fmt", WS / "paper_docx_format.py")
cc = _load("fixbugs1222i3_cc", SCRIPTS / "convert_corpus.py")
cw = _load("fixbugs1222i3_cw", SCRIPTS / "count_words.py")


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}"
          + (f"  -- {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix="fb1222_"):
    p = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(p)
    return p


def write(p, text):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        p.write_bytes(text)
    else:
        p.write_text(text, encoding="utf-8")
    return p


def cleanup():
    for tmp in TMPDIRS:
        for root, dirs, files in os.walk(tmp):
            with contextlib.suppress(OSError):
                os.chmod(root, 0o755)
            for name in files:
                with contextlib.suppress(OSError):
                    os.chmod(Path(root) / name, 0o644)
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ C01 (F01)
def _plan_row(file, wrong, correct, rid="RP-1"):
    return {"id": rid, "file": file, "location": "line 1", "wrong": wrong,
            "correct": correct, "basis": "source", "edit": "replace",
            "evidence": "source records the value"}


class _WQFixture:
    def __init__(self, kind="champion_audit", output="champion"):
        self.root = scratch("fb1222_wq_")
        self.sb = self.root / "writer"
        (self.sb / output).mkdir(parents=True)
        write(self.sb / "PROMPT.md", "mandate")
        self.kind = kind
        self.output = output
        self.rec = {"id": "author", "kind": kind, "round": 1,
                    "write_retry_policy": {"retries": 0, "retry_backoff": 0,
                                           "retry_backoff_max": 0}}
        self.calls = []
        self.plan = []
        self.initial_blocked = []
        self.repairs = {}
        self.verification_rows = []
        self.verification_blocked = []

    def write_artifact(self, name, text):
        write(self.sb / self.output / name, text)

    def fake(self, sb, rec, cmd, timeout, *a, **k):
        self.calls.append(rec["kind"])
        if rec["kind"] == "write-audit":
            pp.write_json_atomic(sb / "AUDIT.json",
                                 {"rows": self.plan, "blocked": self.initial_blocked})
        elif rec["kind"] == "write-repair":
            for rel, (old, new) in self.repairs.items():
                p = sb / "artifact" / rel
                p.write_text(p.read_text(encoding="utf-8").replace(old, new),
                             encoding="utf-8")
            pp.write_json_atomic(sb / "LEDGER.json", {"rows": [
                {"id": r["id"], "verdict": "confirmed",
                 "reason": "checked source line 1", "before": r["wrong"],
                 "after": r["correct"]} for r in self.plan]})
        elif rec["kind"] == "write-verification":
            pp.write_json_atomic(sb / "AUDIT.json",
                                 {"rows": self.verification_rows,
                                  "blocked": self.verification_blocked})
        return {"rc": 0, "dur": 0, "error": None}

    def run_audit(self):
        with mock.patch.object(pp, "_execute_attempt_raw", side_effect=self.fake):
            return pp.audit_write_output(self.sb, self.rec, ["stub"], 10, repair=True)


def test_c01_champion_carried_author_notes():
    print("\n== C01 (F01): champion-audit author-work blockers are advisory ==")
    note = {"id": "B-01", "type": "carried_author_note", "file": "ms.md",
            "issue": "carried pre-existing author note"}
    fx = _WQFixture()
    fx.write_artifact("ms.md", "n = 10\n")
    fx.plan = [_plan_row("ms.md", "n = 10", "n = 20")]
    fx.repairs = {"ms.md": ("n = 10", "n = 20")}
    fx.initial_blocked = [note]
    fx.verification_blocked = [note]
    result = fx.run_audit()
    adv = [r.get("id") for r in result.get("author_work_advisory") or []
           if isinstance(r, dict)]
    check("C01 a champion audit with only carried author notes completes",
          result.get("status") == "done" and "B-01" in adv
          and not result.get("blocked_author_work")
          and (fx.sb / "champion" / "ms.md").read_text(encoding="utf-8") == "n = 20\n",
          f"status={result.get('status')} adv={adv} err={result.get('error')}")

    fx2 = _WQFixture()
    fx2.write_artifact("ms.md", "n = 10\n")
    fx2.initial_blocked = [{"id": "B-REAL", "type": "unverifiable_defect",
                            "issue": "a real unresolved champion defect"}]
    result2 = fx2.run_audit()
    adv2 = [r.get("id") for r in result2.get("author_work_advisory") or []
            if isinstance(r, dict)]
    check("C01 a champion audit author-work blocker is advisory, not a failed audit",
          result2.get("status") == "done"
          and not result2.get("withheld_candidate")
          and not result2.get("blocked_author_work")
          and "B-REAL" in adv2,
          f"status={result2.get('status')} adv={adv2} "
          f"blocked={result2.get('blocked_author_work')}")


# ------------------------------------------------------------------ C02 (F03)
def test_c02_champion_audit_failure_recorded():
    print("\n== C02 (F03): champion audit failure records a recovery event and round cause ==")
    ctx = SimpleNamespace(cfg={"champion_audit": "on"}, state={"rounds": {}},
                          round_rec=lambda r: {"status": "pending"},
                          round_get=lambda r: {"status": "pending"},
                          runs=lambda: [])
    recoveries = []

    def fake_recover(code, operation, detail, **kw):
        recoveries.append((code, operation, str(detail), kw))

    old_audit = pp.champion_audit_chain
    old_rpj = pp.round_post_repair_judges
    old_rec = pp.recover_stage_incident
    try:
        pp.champion_audit_chain = lambda *a, **k: (_ for _ in ()).throw(
            RuntimeError("champion audit exploded"))
        pp.round_post_repair_judges = lambda c, r: 1
        pp.recover_stage_incident = fake_recover
        ok, sel, block = pp.run_champion_post_repair_chain(
            ctx, 1, {"champion": "a2"}, [], {}, cmd=["stub"], timeout=1,
            retries=0, retry_backoff=0, retry_backoff_max=0)
    finally:
        pp.champion_audit_chain = old_audit
        pp.round_post_repair_judges = old_rpj
        pp.recover_stage_incident = old_rec
    check("C02 a failed champion audit emits a recovery event with its cause",
          ok is False and bool(recoveries)
          and any("champion" in op.lower() and "champion audit exploded" in detail
                  for _code, op, detail, _kw in recoveries),
          f"ok={ok} recoveries={recoveries}")
    detail_fn = getattr(pp, "_round_incomplete_detail", None)
    detail = (detail_fn(SimpleNamespace(round_rec=lambda r: {
        "incomplete_detail": "r1 champion audit: champion audit exploded"}),
        1, "round 1 did not finish after its bounded retries") if detail_fn else "")
    check("C02 the round-exhaustion detail carries the recorded stage cause",
          bool(detail_fn) and "champion audit exploded" in detail, str(detail))
    src = inspect.getsource(pp.drive_round)
    check("C02 the failed champion-audit round records its cause",
          "incomplete_detail" in src)


# ------------------------------------------------------------------ C03 (F04)
def test_c03_repair_pair_span_inside_context():
    print("\n== C03 (F04): a change starting inside a quoted wrong span is recognized ==")
    pre_n, cur_n = "AAA old BBB", "AAA old NEW BBB"
    ops = pp._repair_diff_opcodes(pre_n, cur_n)
    spans = pp._repair_plan_pair_spans(pre_n, cur_n, ops, pre_n, "old NEW BBB")
    check("C03 _repair_plan_pair_spans maps the quoted occurrence to the correction",
          bool(spans), str(spans))
    root = scratch("fb1222_c03_")
    pre, cur = root / "pre", root / "cur"
    pre.mkdir(); cur.mkdir()
    write(pre / "a.md", pre_n + "\n")
    write(cur / "a.md", cur_n + "\n")
    problem = pp._repair_plan_pairs_cover(
        pre, cur, "a.md", [(pre_n, "old NEW BBB", "line 1")])
    check("C03 _repair_plan_pairs_cover accepts the valid plan row",
          problem is None, str(problem))
    # R01: an unrelated insert inside/at the end of the quoted `wrong` span
    # must not satisfy a plan row whose `correct` is only an unchanged
    # substring of `wrong`.
    for pre_bad, cur_bad, wrong_bad, correct_bad in [
            ("the old value", "the old value NEW", "the old value", "old value"),
            ("A B", "A X B", "A B", "B")]:
        ops_bad = pp._repair_diff_opcodes(pre_bad, cur_bad)
        spans_bad = pp._repair_plan_pair_spans(
            pre_bad, cur_bad, ops_bad, wrong_bad, correct_bad)
        check("C03 an unrealized insertion plan row yields no span",
              not spans_bad, f"{pre_bad!r} -> {cur_bad!r}: {spans_bad}")
        bad_root = scratch("fb1222_c03_bad_")
        bpre, bcur = bad_root / "pre", bad_root / "cur"
        bpre.mkdir()
        bcur.mkdir()
        write(bpre / "a.md", pre_bad + "\n")
        write(bcur / "a.md", cur_bad + "\n")
        bad_problem = pp._repair_plan_pairs_cover(
            bpre, bcur, "a.md", [(wrong_bad, correct_bad, "line 1")])
        check("C03 _repair_plan_pairs_cover rejects the unrealized row",
              bad_problem is True, str(bad_problem))


# ------------------------------------------------------------------ C04 (F05)
def test_c04_chained_insertions_cover():
    print("\n== C04 (F05): chained insertions anchor to the post-repair text ==")
    root = scratch("fb1222_c04_")
    pre, cur = root / "pre", root / "cur"
    pre.mkdir(); cur.mkdir()
    write(pre / "a.md", "A\nB\n")
    write(cur / "a.md", "A\nX\nY\nB\n")
    reason = pp._repair_spans_cover(pre, cur, "a.md", [("A", "A\nX"), ("X", "X\nY")])
    check("C04 two chained insertion rows cover the change", reason is None, str(reason))
    write(cur / "a.md", "A\nX\nY\nZ\nB\n")
    reason2 = pp._repair_spans_cover(pre, cur, "a.md", [("A", "A\nX"), ("X", "X\nY")])
    check("C04 an unquoted extra insertion is still refused", bool(reason2), str(reason2))


# ------------------------------------------------------------------ C05 (F08)
def _mini_docx_bytes(emf=b"\x01\x00\x00\x00" + b"EMFDATA" * 10):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="emf" ContentType="image/x-emf"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                   '</Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
                   '</Relationships>')
        z.writestr("word/document.xml",
                   '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                   '<w:body><w:p><w:r><w:t>Hello figure</w:t></w:r></w:p></w:body></w:document>')
        z.writestr("word/media/image1.emf", emf)
    return buf.getvalue(), emf


def test_c05_embedded_emf_preserved_and_warned():
    print("\n== C05 (F08/F06): embedded EMF metadata is blanked and its gap reaches state ==")
    data, emf = _mini_docx_bytes()
    out, notes = pp._sanitize_ooxml_bytes(data)
    with zipfile.ZipFile(io.BytesIO(out)) as z:
        kept = z.read("word/media/image1.emf")
    check("C05 an unsanitizable embedded EMF is blanked, not copied with metadata",
          kept == b"", f"size={len(kept)}")
    check("C05 the sanitizer names the blanked embedded-part gap",
          any("image1.emf" in n and "blanked in the judge view" in n for n in notes),
          str(notes))

    root = scratch("fb1222_c05_")
    write(root / "non-revised" / "ms.docx", data)
    ctx = pp.Ctx(root)
    ctx.state = {"judge_salt": "s" * 32, "runs": {}}
    view = root / "view"
    pp.build_judge_view(ctx, 1, pp.ORIGINAL_ID, view, time.time(), "c05-seed")
    gaps = [g for rows in (ctx.state.get("view_transform_warnings") or {}).values()
            for g in rows]
    docx = next(p for p in view.rglob("*") if p.suffix.lower() == ".docx")
    with zipfile.ZipFile(docx) as z:
        view_emf = z.read("word/media/image1.emf")
    check("C05 the judge-view EMF is blanked and the gap is recorded",
          view_emf == b"" and any("image1.emf" in g for g in gaps),
          f"size={len(view_emf)} gaps={gaps}")


# ------------------------------------------------------------------ C06 (F09)
def test_c06_bookkeeping_backup_suffix():
    print("\n== C06 (F09): backup copies of pipeline bookkeeping are bookkeeping ==")
    for name in ("paper-refine.config.json.bak", "paper_refine.config.json.old",
                 "CHANGELOG.md.bak", "paper-refine.config.json"):
        check(f"C06 {name} is bookkeeping", pp.is_bookkeeping_name(name))
    check("C06 a manuscript backup is still manuscript content",
          not pp.is_bookkeeping_name("manuscript.md.bak"))


# ------------------------------------------------------------------ C07 (F11)
def test_c07_readonly_latex_package_compiles():
    print("\n== C07 (F11): a read-only TeX package compiles in a writable scratch copy ==")
    root = scratch("fb1222_c07_")
    pkg = root / "pkg"
    pkg.mkdir()
    write(pkg / "main.tex",
          "\\documentclass{article}\n\\begin{document}\nHi.\n\\end{document}\n")
    os.chmod(pkg, 0o555)
    try:
        v = fmt.validate_latex(pkg / "main.tex", timeout=90)
        check("C07 validate_latex succeeds on a read-only source directory",
              bool(v.get("ok")), str(v))
        out_pdf = root / "out.pdf"
        try:
            c = pp.compile_latex_pdf(pkg, "main.tex", out_pdf, timeout=90)
        except Exception as e:                                      # noqa: BLE001
            c = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        check("C07 compile_latex_pdf succeeds on a read-only source package",
              bool(c.get("ok")) and out_pdf.is_file(), str(c))
    finally:
        os.chmod(pkg, 0o755)


# ------------------------------------------------------------------ C08 (F16)
def test_c08_ooxml_utf16be_codec():
    print("\n== C08 (F16): UTF-16BE OOXML parts keep their byte order ==")
    xml = ('<?xml version="1.0" encoding="UTF-16BE"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>')
    raw = b"\xfe\xff" + xml.encode("utf-16-be")
    text, enc = fmt._ooxml_part_codec(raw)
    out = enc(text)
    parsed = True
    try:
        ET.fromstring(out)
    except ET.ParseError as e:
        parsed = False
    check("C08 a UTF-16BE part is re-encoded with a BE BOM and stays valid XML",
          out[:2] == b"\xfe\xff" and parsed, f"bom={out[:2]!r} parsed={parsed}")
    le_xml = ('<?xml version="1.0" encoding="UTF-16"?>'
              '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>')
    le_raw = b"\xff\xfe" + le_xml.encode("utf-16-le")
    le_text, le_enc = fmt._ooxml_part_codec(le_raw)
    le_out = le_enc(le_text)
    ok_le = True
    try:
        ET.fromstring(le_out)
    except ET.ParseError:
        ok_le = False
    check("C08 a UTF-16LE part stays valid XML", le_out[:2] == b"\xff\xfe" and ok_le,
          f"bom={le_out[:2]!r}")



# ------------------------------------------------------------------ C09 (F17)
def test_c09_bounded_tool_pipe_close():
    print("\n== C09 (F17): _run_bounded_tool does not deadlock closing a live pipe ==")
    code = (
        "import importlib.util, sys\n"
        "from pathlib import Path\n"
        f"p = {str(SCRIPTS / 'convert_corpus.py')!r}\n"
        "spec = importlib.util.spec_from_file_location('cc_probe', p)\n"
        "m = importlib.util.module_from_spec(spec); sys.modules['cc_probe'] = m\n"
        "spec.loader.exec_module(m)\n"
        "rc, out, err = m._run_bounded_tool(['/bin/sh', '-c', "
        "'sleep 30 & echo hi; exit 0'], 1)\n"
        "print('RESULT', rc, out.decode().strip())\n"
    )
    try:
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True,
                              text=True, timeout=18)
        ok = proc.returncode == 0 and "RESULT 0 hi" in proc.stdout
        detail = f"rc={proc.returncode} out={proc.stdout[-120:]} err={proc.stderr[-200:]}"
    except subprocess.TimeoutExpired:
        ok = False
        detail = "subprocess timed out (deadlock)"
    check("C09 _run_bounded_tool returns promptly with a lingering descendant", ok, detail)


# ------------------------------------------------------------------ C10 (F18)
def _xml_dtd_bytes(text, encoding):
    if encoding == "utf-16-le-nobom":
        return ('<?xml version="1.0" encoding="UTF-16"?>' + text).encode("utf-16-le")
    if encoding == "utf-16-be-nobom":
        return ('<?xml version="1.0" encoding="UTF-16"?>' + text).encode("utf-16-be")
    return text.encode("utf-8")


def test_c10_xml_dtd_guard():
    print("\n== C10 (F18): BOM-less UTF-16 DOCX/XLSX DTD is refused ==")
    dtd = ('<!DOCTYPE w:document [<!ENTITY x "SEC RET">]>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           '<w:body><w:p><w:r><w:t>&x;</w:t></w:r></w:p></w:body></w:document>')
    root = scratch("fb1222_c10_")
    for encoding in ("utf-16-le-nobom", "utf-16-be-nobom"):
        docx = root / f"dtd-{encoding}.docx"
        with zipfile.ZipFile(docx, "w") as z:
            z.writestr("word/document.xml", _xml_dtd_bytes(dtd, encoding))
        check(f"C10 count_words refuses a {encoding} DTD part",
              cw.docx_paragraph_text(docx) is None)
        with zipfile.ZipFile(docx) as z:
            check(f"C10 convert_corpus refuses a {encoding} DOCX DTD part",
                  cc._docx_part(z, "word/document.xml") is None)
    xlsx = root / "dtd.xlsx"
    with zipfile.ZipFile(xlsx, "w") as z:
        z.writestr("xl/sharedStrings.xml",
                   _xml_dtd_bytes('<!DOCTYPE x [<!ENTITY x "SEC RET">]>'
                                  '<sst xmlns="x"><si><t>&x;</t></si></sst>',
                                  "utf-16-le-nobom"))
    with zipfile.ZipFile(xlsx) as z:
        check("C10 convert_corpus refuses a BOM-less UTF-16 XLSX DTD part",
              cc._xlsx_part(z, "xl/sharedStrings.xml") is None)
    clean = root / "clean.docx"
    clean_xml = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                 '<w:body><w:p><w:r><w:t>Visible text</w:t></w:r></w:p></w:body></w:document>')
    with zipfile.ZipFile(clean, "w") as z:
        z.writestr("word/document.xml", _xml_dtd_bytes(clean_xml, "utf-16-le-nobom"))
    check("C10 a clean BOM-less UTF-16 DOCX still parses",
          cw.docx_paragraph_text(clean) == "Visible text")


# ------------------------------------------------------------------ C11 (F36)
def test_c11_guideline_fenced_comment():
    print("\n== C11 (F36): an unclosed comment inside a fence does not swallow directives ==")
    text = ("ignore: F-001\n```\n<!-- example comment\n```\n"
            "tolerate: F-002\n")
    directives = pp.parse_paper_refine_guideline(text)["directives"]
    targets = [(d["action"], d["target"]) for d in directives]
    check("C11 directives after a fenced unclosed comment are still parsed",
          ("ignore", "F-001") in targets and ("tolerate", "F-002") in targets,
          str(targets))
    text2 = ("<!-- ignore: F-003 -->\ntolerate: F-004\n")
    targets2 = [(d["action"], d["target"]) for d in
                pp.parse_paper_refine_guideline(text2)["directives"]]
    check("C11 comments outside a fence are still stripped",
          ("ignore", "F-003") not in targets2 and ("tolerate", "F-004") in targets2,
          str(targets2))


# ------------------------------------------------------------------ C12 (F38)
def test_c12_finding_id_parsers():
    print("\n== C12 (F38): finding-id parsers accept X-9xxx and FA-/FB- ids ==")
    check("C12 row_finding_id recognizes X-9001",
          pp.row_finding_id("note (X-9001)") == "X-9001",
          pp.row_finding_id("note (X-9001)"))
    check("C12 row_finding_id recognizes FA-001",
          pp.row_finding_id("note (FA-001)") == "FA-001",
          pp.row_finding_id("note (FA-001)"))
    check("C12 row_finding_ids returns all id families",
          pp.row_finding_ids("fix F-001 and X-9001 and FA-001")
          == ["F-001", "X-9001", "FA-001"],
          str(pp.row_finding_ids("fix F-001 and X-9001 and FA-001")))

    class _RCtx:
        pass
    root = scratch("fb1222_c12_")
    (root / "runs" / "r1_a2_audit" / "revision_audit").mkdir(parents=True)
    (root / "runs" / "r1_a2r_repair" / "revised_postrepair").mkdir(parents=True)
    write(root / "runs" / "r1_a2_audit" / "revision_audit" / "REPAIR_PLAN.json",
          json.dumps({"rows": [{"id": "RP-009", "finding": "X-9001",
                                "file": "supp.tex", "wrong": "the dataset",
                                "correct": "the datasets"}]}))
    write(root / "runs" / "r1_a2r_repair" / "revised_postrepair" / "REPAIR_LEDGER.json",
          json.dumps({"rows": [{"id": "RP-009", "verdict": "confirmed"}]}))
    ctx = _RCtx()
    ctx.runs_dir = root / "runs"
    ctx.root = root
    items = pp.carried_repair_items(ctx, 1, "a2", {"X-9001": {"severity": "Major"}})
    check("C12 carried_repair_items resolves an X-9xxx finding id",
          len(items) == 1 and items[0]["severity"] == "Major"
          and "X-9001" in items[0]["evidence"], str(items))


# ------------------------------------------------------------------ C13 (F41)
_DISC_HEAD = ("| id | candidate | disposition | location | category | severity | "
              "evidence | explanation |\n|---|---|---|---|---|---|---|---|\n")


def _disc_file(path, finding_row=None):
    clean = "".join(
        f"| C{i} | class {i} | clean -- checked: main.md | | | | | |\n"
        for i in range(4))
    body = _DISC_HEAD + clean + (finding_row or "")
    write(path, body)


def test_c13_discovery_validation_shape():
    print("\n== C13 (F41): discovery finding rows require location, quote and explanation ==")
    root = scratch("fb1222_c13_")
    dd = root / "judge_review" / "discovery"
    dd.mkdir(parents=True)
    good = ("| X-001 | class 4 | finding | target/main.md line 2 | 2 | Major | "
            "\"a quoted span\" | wrong statement here |\n")
    _disc_file(dd / "target.md", good)
    errs, warns = pp.judge_discovery_problems(root, {"label_map": {}})
    check("C13 a complete finding row passes",
          not any("without the required" in e for e in errs), str(errs))
    no_quote = ("| X-001 | class 4 | finding | target/main.md line 2 | 2 | Major | | "
                "explanation here |\n")
    _disc_file(dd / "target.md", no_quote)
    errs, _w = pp.judge_discovery_problems(root, {"label_map": {}})
    check("C13 a finding row without a verbatim quote is refused",
          any("without the required" in e for e in errs), str(errs))
    no_loc = ("| X-001 | class 4 | finding | | 2 | Major | \"a quoted span\" | "
              "explanation here |\n")
    _disc_file(dd / "target.md", no_loc)
    errs, _w = pp.judge_discovery_problems(root, {"label_map": {}})
    check("C13 a finding row without a location is refused",
          any("without the required" in e for e in errs), str(errs))
    no_expl = ("| X-001 | class 4 | finding | target/main.md line 2 | 2 | Major | "
               "\"a quoted span\" | |\n")
    _disc_file(dd / "target.md", no_expl)
    errs, _w = pp.judge_discovery_problems(root, {"label_map": {}})
    check("C13 a finding row without an explanation is refused",
          any("without the required" in e for e in errs), str(errs))


# ------------------------------------------------------------------ C14 (F47)
def _report_ctx(root):
    (root / "reports").mkdir(parents=True, exist_ok=True)
    (root / "runs").mkdir(exist_ok=True)
    ctx = pp.Ctx(root)
    ctx.cfg = {"rounds": 1, "judges": 2, "rewrites": 1, "revises": 0,
               "source": "c14"}
    ctx.state = {"version": pp.STATE_VERSION, "runs": {}, "rounds": {},
                 "pinned": [], "log": [], "original_digest": "d",
                 "config": ctx.cfg}
    return ctx


def test_c14_decision_report_census_claim():
    print("\n== C14 (F47): the decision report no longer invents a census defects@K column ==")
    root = scratch("fb1222_c14_")
    ctx = _report_ctx(root)

    def stat():
        return {"n": 2, "expected_n": 2, "complete": True, "median": 0.0, "mean": 0.0,
                "iqr": 0.0, "vs_original": 0.0, "vs_base": 0.0,
                "anti_regression_ok": True, "judges_seen": 1, "judges_expected": 1,
                "author_placeholders": 0, "own_counts": {}, "received_counts": {}}
    agg = {"round": 1, "field": ["orig", "wstruct1"], "field_size": 2,
           "scores_per_version": None,
           "scores_per_version_by_version": {"orig": 1, "wstruct1": 1},
           "stats": {"orig": stat(), "wstruct1": stat()},
           "diagnostics": {"sheets_used": 3, "sheets_expected": 4},
           "issue_census": {}, "score_rows": [], "issue_rows": [],
           "dedup_mode": None, "anti_regression_rule": None,
           "base_id": "A1", "base_rep": "orig", "generated": "now"}
    stored = {"champion": "wstruct1", "pin_path": "pinned/r1_wstruct1", "pin_digest": "d" * 64,
              "winner_dir": "round1_winner", "plan": {}}
    final = {"round": 1, "stored": stored, "pin": {"digest": "d" * 64}}
    try:
        text = pp.build_decision_report(
            ctx, [{"round": 1, "agg": agg, "sel": {}, "stored": stored}],
            {"pristine_ok": True, "pristine_detail": "ok", "pinned_errors": [],
             "recovery": []}, [], final)
    except Exception as e:                                          # noqa: BLE001
        text = f"{type(e).__name__}: {e}"
    check("C14 the report does not claim a defects@K column in the census table",
          "The `defects@K` column in the census table" not in text
          and "member table" in text,
          [ln for ln in text.splitlines() if "defects@K" in ln][:3])


# ------------------------------------------------------------------ C15 (F50)
def test_c15_collect_residuals_malformed_runs():
    print("\n== C15 (F50): collect_residuals ignores non-dict state.runs members ==")
    ctx = SimpleNamespace(
        root=scratch("fb1222_c15_"), cfg={"author_to_complete": "off"},
        state={"runs": {"r1_wstruct1": {"id": "r1_wstruct1", "kind": "rewrite",
                                  "status": "done", "round": 1},
                        "bad": "scalar", "none": None}})
    try:
        out = pp.collect_residuals(ctx)
        ok = isinstance(out, dict) and "items" in out and "gating" in out
        detail = str(out)[:200]
    except Exception as e:                                          # noqa: BLE001
        ok = False
        detail = f"{type(e).__name__}: {e}"
    check("C15 collect_residuals tolerates malformed run members", ok, detail)


# ------------------------------------------------------------------ C16 (F51)
def test_c16_conflict_checks_searchable():
    print("\n== C16 (F51): check_disposition quotes match the judge's checks map ==")
    opinions = [{"judge_run": "r1_judge_a_j1", "target": "x", "opponent": "y",
                 "reason": "r", "basis": "b", "resolved": [], "introduced": [],
                 "checks": {"M1": "findings"}}]
    conflicts = [{"kind": "check_disposition", "member": "x", "opponent": "y",
                  "judges": ["r1_judge_a_j1"],
                  "evidence": [{"judge_run": "r1_judge_a_j1", "side": "checks",
                                "text": "M1: findings"}],
                  "summary": "check differs"}]
    kept, rejected = pp._validate_llm_conflicts(conflicts, opinions)
    check("C16 a quoted checks disposition validates against the opinion",
          len(kept) == 1 and not rejected, f"kept={len(kept)} rejected={rejected}")


# ------------------------------------------------------------------ C17 (F52)
def test_c17_judge_view_regen_state_persisted():
    print("\n== C17 (F52): view_regenerate_pdfs changes alone are persisted ==")
    root = scratch("fb1222_c17_")
    write(root / "src" / "ms.tex", "hello\n")
    ctx = SimpleNamespace(root=root, state={"view_regenerate_pdfs": {}}, cfg={},
                          pristine=root / "non-revised")
    saves = []
    ctx.save_state = lambda: saves.append(1)
    old_cf = pp.corpus_files_for_view
    old_plan = pp._view_plan
    old_regen = pp._pdf_regeneration_sources

    def plan(files, r, vid, seed, memo=None):
        fm = {"ms.tex": "f0001.tex"}
        return fm, [("ms.tex", root / "src" / "ms.tex")], {}

    try:
        pp.corpus_files_for_view = lambda c, r, v: []
        pp._view_plan = plan
        pp._pdf_regeneration_sources = lambda files, omitted: {"ms.pdf": "ms.tex"}
        pp.build_judge_view(ctx, 1, "a1", root / "view1", time.time(), "seed1")
        regen = ctx.state.get("view_regenerate_pdfs") or {}
        first_saved = len(saves)
        check("C17 adding regeneration state saves it even with no warnings",
              bool(regen) and first_saved >= 1,
              f"regen={regen} saves={saves}")
        files = [("ms.pdf", root / "src" / "ms.pdf"),
                 ("ms.tex", root / "src" / "ms.tex")]
        pp.corpus_files_for_view = lambda c, r, v: files
        pp._pdf_regeneration_sources = lambda files, omitted: {}
        pp.build_judge_view(ctx, 1, "a1", root / "view2", time.time(), "seed1")
        check("C17 clearing regeneration state is persisted too",
              not (ctx.state.get("view_regenerate_pdfs") or {})
              and len(saves) > first_saved,
              f"regen={ctx.state.get('view_regenerate_pdfs')} saves={saves}")
    finally:
        pp.corpus_files_for_view = old_cf
        pp._view_plan = old_plan
        pp._pdf_regeneration_sources = old_regen


# ------------------------------------------------------------------ C18 (F55)
def test_c18_prune_state_saved_after_partial_delete():
    print("\n== C18 (F55): prune persists state when target deletion raises midway ==")
    root = scratch("fb1222_c18_")
    runs = []
    for rid, kind in (("r1_wstruct1", "guided_review"), ("r1_wsent1", "revise")):
        sb = root / "runs" / rid
        sb.mkdir(parents=True)
        write(sb / "x.txt", "x")
        runs.append({"id": rid, "round": 1, "kind": kind, "status": "done",
                     "write_quality": {"status": "done", "artifact_digest": "d"}})

    class _Ctx:
        def __init__(self):
            self.root = root
            self.runs_dir = root / "runs"
            self._runs = runs
            self.saved = 0
            self.reports_dir = root / "reports"
            (root / "reports").mkdir(exist_ok=True)

        def rounds_count(self):
            return 1

        def round_rec(self, r):
            return {"status": "done"}

        def round_get(self, r):
            return {"status": "done"}

        def runs(self):
            return list(self._runs)

        def run(self, rid):
            return next((r for r in self._runs if r["id"] == rid), None)

        def sandbox_of(self, rec):
            return root / "runs" / rec["id"]

        def log(self, *a, **k):
            pass

        def save_state(self):
            self.saved += 1

    ctx = _Ctx()
    old_req = pp.required_writer_problem
    try:
        pp.required_writer_problem = lambda c, rec: (_ for _ in ()).throw(
            RuntimeError("boom during target deletion"))
        raised = False
        try:
            pp._cmd_prune_locked(ctx, SimpleNamespace(keep_latest="0", yes=True))
        except RuntimeError:
            raised = True
    finally:
        pp.required_writer_problem = old_req
    check("C18 a deletion exception still persists state",
          raised and not (root / "runs" / "r1_wstruct1").exists() and ctx.saved >= 1,
          f"raised={raised} saved={ctx.saved} sb1={(root / 'runs' / 'r1_wstruct1').exists()}")


# ------------------------------------------------------------------ C19 (F56)
def test_c19_evidence_cache_symlink_parent():
    print("\n== C19 (F56): evidence-cache publish refuses a symlinked _cache/evidence ==")
    root = scratch("fb1222_c19_")
    outside = scratch("fb1222_c19_out_")
    (root / "_cache").mkdir()
    os.symlink(outside, root / "_cache" / "evidence", target_is_directory=True)
    work = scratch("fb1222_c19_work_")
    ctx = SimpleNamespace(root=root, cfg={"placeholder_lookup": "off"})
    cache_dir = root / "_cache" / "evidence" / "entry1"
    try:
        pp._evidence_cache_publish(ctx, cache_dir, root / "sb", work, None,
                                   "review", "digest", clean_build=True)
        published = (outside / "entry1").exists()
        leftovers = list(outside.iterdir())
    except BaseException as e:                                      # noqa: BLE001
        published = True
        leftovers = [f"raised {type(e).__name__}: {e}"]
    check("C19 publish through the symlinked cache parent is refused",
          not published and not leftovers, f"leftovers={leftovers}")


# ------------------------------------------------------------------ C20 (F59)
def test_c20_informational_commands_no_session():
    print("\n== C20 (F59): informational set-* commands create no recovery session ==")
    root = scratch("fb1222_c20_")
    combos = [
        ("set-venue", {"list": True}),
        ("set-venue", {"show": True}),
        ("set-journal", {"show": True}),
        ("set-article-type", {"list": True}),
        ("set-article-type", {"show": True}),
    ]
    results = []
    for cmd, flags in combos:
        args = SimpleNamespace(cmd=cmd, root=str(root), fail_tier=4,
                               skip_hash=False, list=False, show=False, json=False,
                               venue=None, journal=None, article_type=None,
                               profile=None)
        for k, v in flags.items():
            setattr(args, k, v)
        try:
            sess = pp.begin_recovery(args, bind=False)
            results.append((cmd, flags, sess is None))
            if sess is not None:
                with contextlib.suppress(Exception):
                    sess.persist = False
        except Exception as e:                                      # noqa: BLE001
            results.append((cmd, flags, False))
        finally:
            pp._RECOVERY_SESSION = None
    check("C20 all informational set-* forms return no recovery session",
          all(ok for _cmd, _flags, ok in results), str(results))


# ------------------------------------------------------------------ C21 (F60)
def test_c21_selfcheck_state_reader_cap():
    print("\n== C21 (F60): selfcheck reads state with the pipeline registry loader ==")
    root = scratch("fb1222_c21_")
    sb = root / "runs" / "r1_wstruct1"
    sb.mkdir(parents=True)
    state = {"version": pp.STATE_VERSION,
             "runs": {"r1_wstruct1": {"id": "r1_wstruct1", "round": 1, "status": "done",
                                "sandbox": "runs/r1_wstruct1"}},
             "pad": "x" * 3000}
    write(root / "state.json", json.dumps(state))
    write(root / "pipeline_config.json", json.dumps({"rounds": 1}))
    old_json, old_state = pp.MAX_JSON_BYTES, pp.MAX_STATE_BYTES
    old_rcf = pp.round_consumed_findings
    try:
        pp.MAX_JSON_BYTES = 1000
        pp.MAX_STATE_BYTES = 100000
        pp.round_consumed_findings = lambda c, r: [{"id": "F-001"}]
        got = pp._selfcheck_consumed_findings(sb, {"round": 1}, "r1_wstruct1")
    except Exception as e:                                          # noqa: BLE001
        got = [f"{type(e).__name__}: {e}"]
    finally:
        pp.MAX_JSON_BYTES, pp.MAX_STATE_BYTES = old_json, old_state
        pp.round_consumed_findings = old_rcf
    check("C21 a state above the agent JSON cap is still read for selfcheck",
          got == [{"id": "F-001"}], str(got))


# ------------------------------------------------------------------ C22 (F62)
def test_c22_render_mkdtemp_oserror():
    print("\n== C22 (F62): render_docx_visual returns a failure dict on mkdtemp OSError ==")
    root = scratch("fb1222_c22_")
    docx = write(root / "doc.docx", b"PK\x03\x04stub")
    out_dir = root / "out"
    old_mkdtemp = pp.tempfile.mkdtemp
    try:
        pp.tempfile.mkdtemp = lambda *a, **k: (_ for _ in ()).throw(
            OSError("no space left on device"))
        try:
            res = pp.render_docx_visual(docx, out_dir,
                                        renderer=("libreoffice", "/usr/bin/true"))
            raised = None
        except Exception as e:                                      # noqa: BLE001
            raised = e
            res = None
    finally:
        pp.tempfile.mkdtemp = old_mkdtemp
    check("C22 an mkdtemp OSError becomes {'ok': False} instead of escaping",
          raised is None and isinstance(res, dict) and res.get("ok") is False
          and "no space" in str(res.get("error") or ""),
          f"raised={type(raised).__name__ if raised else None} res={res}")


def main() -> int:
    tests = [
        test_c01_champion_carried_author_notes,
        test_c02_champion_audit_failure_recorded,
        test_c03_repair_pair_span_inside_context,
        test_c04_chained_insertions_cover,
        test_c05_embedded_emf_preserved_and_warned,
        test_c06_bookkeeping_backup_suffix,
        test_c07_readonly_latex_package_compiles,
        test_c08_ooxml_utf16be_codec,
        test_c09_bounded_tool_pipe_close,
        test_c10_xml_dtd_guard,
        test_c11_guideline_fenced_comment,
        test_c12_finding_id_parsers,
        test_c13_discovery_validation_shape,
        test_c14_decision_report_census_claim,
        test_c15_collect_residuals_malformed_runs,
        test_c16_conflict_checks_searchable,
        test_c17_judge_view_regen_state_persisted,
        test_c18_prune_state_saved_after_partial_delete,
        test_c19_evidence_cache_symlink_parent,
        test_c20_informational_commands_no_session,
        test_c21_selfcheck_state_reader_cap,
        test_c22_render_mkdtemp_oserror,
    ]
    try:
        for test in tests:
            test()
    finally:
        cleanup()
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILURE(S): {', '.join(FAILS)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
