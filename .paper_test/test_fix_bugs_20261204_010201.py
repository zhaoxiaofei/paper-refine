#!/usr/bin/env python3
"""Regression suite for the 2026-12-04 fix-bugs wave 1.

Each check pins one confirmed candidate from
debug_runs/20261204-010201/02_verify_findings/verified_findings. Run:

    python3 .paper_test/test_fix_bugs_20261204_010201.py
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path
from urllib.parse import unquote

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
PY = sys.executable

spec = importlib.util.spec_from_file_location("paper_fix1204", str(WS / "paper_refine_pipeline.py"))
pp = importlib.util.module_from_spec(spec)
sys.modules["paper_fix1204"] = pp
spec.loader.exec_module(pp)

_fmt_spec = importlib.util.spec_from_file_location(
    "paper_fix1204_fmt", str(WS / "paper_docx_format.py"))
fmt = importlib.util.module_from_spec(_fmt_spec)
sys.modules["paper_fix1204_fmt"] = fmt
_fmt_spec.loader.exec_module(fmt)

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


def write(p: Path, data: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(data, encoding="utf-8")


def setup_root(tmp: Path, extra=()) -> Path:
    src = tmp / "src"
    src.mkdir()
    (src / "main.md").write_text("# Title\n\nSome manuscript text here.\n", encoding="utf-8")
    root = tmp / "root"
    r = subprocess.run([PY, str(WS / "paper_refine_pipeline.py"), "setup", "--source", str(src),
                        "--root", str(root), "--rounds", "1", "--rewrites", "0",
                        "--revises", "1", "--judges", "1", "--venue", "generic", *extra],
                       capture_output=True, text=True, timeout=240)
    if r.returncode != 0:
        raise RuntimeError(r.stdout[-2000:] + r.stderr[-2000:])
    return root


def cleanup() -> None:
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# F01 -- evidence-link exemption must stay inside the owner root
# ---------------------------------------------------------------------------
def test_f01() -> None:
    base = scratch("fix1204_f01_")
    root = base / "root"; root.mkdir(); (root / "state.json").write_text("{}")
    (root / "non-revised").mkdir()
    outside = base / "outside" / "raw-data"; outside.mkdir(parents=True)
    (outside / "secret.txt").write_text("TOP SECRET")
    (root / "non-revised" / "raw-data").symlink_to(outside, target_is_directory=True)
    pkg = root / "pkg"; pkg.mkdir()
    (pkg / "raw-data").symlink_to(root / "non-revised" / "raw-data", target_is_directory=True)
    check("F01 a non-revised/raw-data link that resolves outside the root is not exempt",
          pp._canonical_evidence_entry(pkg / "raw-data", root) is False)
    check("F01 ... and the package symlink check reports it",
          pp._package_symlink_problems(pkg) == ["raw-data"],
          str(pp._package_symlink_problems(pkg)))


# ---------------------------------------------------------------------------
# F02/F03 -- built-in redline OPC package integrity
# ---------------------------------------------------------------------------
def _redline_pkg(path, body, rels, parts, ct):
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    A = "http://schemas.openxmlformats.org/drawingml/2006/main"
    PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("word/document.xml",
                   f'<w:document xmlns:w="{W}" xmlns:r="{R}" xmlns:a="{A}">'
                   f'<w:body>{body}</w:body></w:document>')
        z.writestr("word/_rels/document.xml.rels",
                   f'<Relationships xmlns="{PKG}">{rels}</Relationships>')
        for n, d in parts.items():
            z.writestr(n, d)


def test_f02() -> None:
    d = scratch("fix1204_f02_")
    para = "<w:p><w:r><w:t>Keep this paragraph.</w:t></w:r></w:p>"
    draw = '<w:p><w:r><w:drawing><a:blip r:embed="rId5"/></w:drawing></w:r></w:p>'
    rels = ('<Relationship Id="rId1" Type="x/styles" Target="styles.xml"/>'
            '<Relationship Id="rId5" Type="x/image" Target="media/image%201.png"/>')
    ct = ('<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Default Extension="png" ContentType="image/png"/></Types>')
    base = d / "base.docx"; rev = d / "rev.docx"; out = d / "out.docx"
    _redline_pkg(base, para + draw, rels,
                 {"word/media/image 1.png": b"IMG", "word/styles.xml": "<w:styles/>"}, ct)
    _redline_pkg(rev, para,
                 '<Relationship Id="rId1" Type="x/styles" Target="styles.xml"/>',
                 {"word/styles.xml": "<w:styles/>"}, ct)
    pp.builtin_tracked_changes(base, rev, out)
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
        docx = z.read("word/document.xml").decode()
        relx = z.read("word/_rels/document.xml.rels").decode()
    ids = set(re.findall(r'r:embed="([^"]+)"', docx))
    target = None
    for rid in ids:
        m = re.search(r'Id="%s"[^>]*Target="([^"]+)"' % re.escape(rid), relx)
        if m:
            target = m.group(1)
    check("F02 a retained base-only media part with a percent-encoded Target is kept",
          bool(ids) and target is not None
          and ("word/" + unquote(target)) in names,
          f"ids={ids} target={target} names={sorted(n for n in names if 'media' in n)}")


def test_f03() -> None:
    d = scratch("fix1204_f03_")
    para = "<w:p><w:r><w:t>Keep.</w:t></w:r></w:p>"
    draw = '<w:p><w:r><w:drawing><a:blip r:embed="rId5"/></w:drawing></w:r></w:p>'
    rels = '<Relationship Id="rId5" Type="x/image" Target="media/image1.png"/>'
    base_ct = ('<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
               '<Default Extension="xml" ContentType="application/xml"></Default>'
               '<Default Extension="png" ContentType="image/png"></Default></Types>')
    rev_ct = ('<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
              '<Default Extension="xml" ContentType="application/xml"/></Types>')
    b = d / "b.docx"; r = d / "r.docx"; o = d / "o.docx"
    _redline_pkg(b, para + draw, rels, {"word/media/image1.png": b"IMG"}, base_ct)
    _redline_pkg(r, para, "", {}, rev_ct)
    pp.builtin_tracked_changes(b, r, o)
    with zipfile.ZipFile(o) as z:
        ct = z.read("[Content_Types].xml").decode()
    check("F03 a non-self-closing base content-type entry is still merged",
          'Extension="png"' in ct)

    # R01: a legal content-types part may namespace-prefix its entries.
    ns = 'xmlns:ct="http://schemas.openxmlformats.org/package/2006/content-types"'
    for spelling, (open_tag, close_tag) in {
            "self-closing": ("<ct:Default Extension=\"{}\" ContentType=\"{}\"/>", ""),
            "paired": ("<ct:Default Extension=\"{}\" ContentType=\"{}\">",
                       "</ct:Default>"),
    }.items():
        base_ct_p = (f"<ct:Types {ns}>"
                     + open_tag.format("xml", "application/xml") + close_tag
                     + open_tag.format("png", "image/png") + close_tag
                     + "</ct:Types>")
        rev_ct_p = (f"<ct:Types {ns}>"
                    + open_tag.format("xml", "application/xml") + close_tag
                    + "</ct:Types>")
        pb = d / f"pb_{spelling}.docx"; pr = d / f"pr_{spelling}.docx"
        po = d / f"po_{spelling}.docx"
        _redline_pkg(pb, para + draw, rels, {"word/media/image1.png": b"IMG"}, base_ct_p)
        _redline_pkg(pr, para, "", {}, rev_ct_p)
        pp.builtin_tracked_changes(pb, pr, po)
        with zipfile.ZipFile(po) as z:
            pct = z.read("[Content_Types].xml").decode()
        check(f"R01 a namespace-prefixed ({spelling}) base-only content-type entry is merged",
              "Extension=\"png\"" in pct and pct.count("Extension=\"xml\"") == 1, pct)


# ---------------------------------------------------------------------------
# F04 -- a page-specific caveat is not a global one
# ---------------------------------------------------------------------------
def test_f04() -> None:
    check("F04 'all other pages' does not make a page caveat global",
          pp._visual_caveat_is_global(
              "The manuscript page 4 was not visually verified; all other pages "
              "passed inspection.") is False)
    check("F04 'checked by hand' does not make a page caveat global",
          pp._visual_caveat_is_global(
              "Page 4 was not visually verified; the layout was checked by hand on "
              "the left side.") is False)
    check("F04 an explicit all-pages caveat stays global",
          pp._visual_caveat_is_global("All pages were not visually verified.") is True
          and pp._visual_caveat_is_global(
              "Pages were not visually verified; the rendering is handed to the "
              "author.") is True)


# ---------------------------------------------------------------------------
# F05 -- pre-flight inherits the postcheck's digest exemption
# ---------------------------------------------------------------------------
def test_f05() -> None:
    sb = scratch("fix1204_f05_")
    (sb / "guided_review" / "artifacts").mkdir(parents=True)
    bad = sb / "guided_review" / "artifacts" / "X.json"
    bad.write_text("{not json", encoding="utf-8")
    (sb / "prior_round" / "artifacts").mkdir(parents=True)
    (sb / "prior_round" / "artifacts" / "X.json").write_bytes(bad.read_bytes())
    (sb / "base").mkdir()
    _ok, errs, warns = pp.sandbox_selfcheck(sb, "guided_review", "r1_guided_review", 1)
    check("F05 an inherited malformed file under prior_round/ is not a pre-flight error",
          not [e for e in errs if "X.json" in e],
          str([e for e in errs if "X.json" in e]))
    check("F05 ... and it is reported as an inherited note (warning)",
          bool([w for w in warns if "X.json" in w]),
          str([w for w in warns if "X.json" in w]))


# ---------------------------------------------------------------------------
# F07 -- string new_data is ONE path in the pre-flight too
# ---------------------------------------------------------------------------
def test_f07() -> None:
    sb = scratch("fix1204_f07_")
    (sb / "response").mkdir(); (sb / "target").mkdir()
    (sb / pp.JOURNAL_RESPONSE_MD_REL).write_text(
        "## R1-1\n**Comment:** x\n**Response:** y\n**Changes:** none\n", encoding="utf-8")
    (sb / pp.JOURNAL_RESPONSE_MAP_REL).write_text(json.dumps(
        {"rows": [{"id": "R1-1", "status": "addressed", "response": "y",
                   "new_data": "extra.txt"}]}), encoding="utf-8")
    errs = pp.response_local_problems(sb)
    missing = [e for e in errs if "new-data file" in e]
    check("F07 a string new_data yields ONE missing-path error, not one per character",
          len(missing) == 1 and "extra.txt" in missing[0], str(missing[:4]))


# ---------------------------------------------------------------------------
# F08 -- malformed freshness members return named problems
# ---------------------------------------------------------------------------
def test_f08() -> None:
    class C:
        cfg = {}
        source_manifest = {"files": {"a": "b"}}

        def run(self, rid):
            return None

        def sandbox_of(self, rec):
            return scratch("fix1204_f08_sb_")

        def runs(self, **k):
            return []

    orig = pp._journal_concern_source
    try:
        pp._journal_concern_source = lambda ctx, r: (_ for _ in ()).throw(RuntimeError("x"))
        rec = {"id": "r1_concern_audit", "kind": "concern_audit", "round": 1,
               "status": "done", "inputs_manifest": ["not-a-dict"]}
        try:
            probs = pp._input_freshness_problems(C(), rec)
            raised = ""
        except Exception as exc:                                   # noqa: BLE001
            probs, raised = [], f"{type(exc).__name__}: {exc}"
        check("F08 a non-dict inputs_manifest is a named problem, not a traceback",
              not raised and any("malformed" in p for p in probs), raised or str(probs))

        con = scratch("fix1204_f08_con_")
        (con / "concerns").mkdir()
        (con / "guided_review").mkdir()
        pp._journal_concern_source = lambda ctx, r: con
        rec = {"id": "r1_concern_repair", "kind": "concern_repair", "round": 1,
               "status": "done", "concern_repair_source": ["not-a-dict"]}
        try:
            probs = pp._input_freshness_problems(C(), rec)
            raised = ""
        except Exception as exc:                                   # noqa: BLE001
            probs, raised = [], f"{type(exc).__name__}: {exc}"
        check("F08 a non-dict concern_repair_source is a named problem, not a traceback",
              not raised and any("concern_repair_source" in p for p in probs),
              raised or str(probs))
    finally:
        pp._journal_concern_source = orig


# ---------------------------------------------------------------------------
# F09 -- a known 0-page render is not rescued by a stale PNG
# ---------------------------------------------------------------------------
def test_f09() -> None:
    d = scratch("fix1204_f09_")
    exe = d / "fake-render.sh"
    exe.write_text('#!/bin/sh\nout=""; last="";\nwhile [ $# -gt 0 ]; do\n'
                   ' case "$1" in --outdir) out="$2"; shift 2;; *) last="$1"; shift;; esac\ndone\n'
                   'base=$(basename "$last" .docx)\n'
                   'printf "%%PDF-1.4\\n1 0 obj\\n<<>>\\nendobj\\n%%%%EOF\\n" > "$out/$base.pdf"\n',
                   encoding="utf-8")
    os.chmod(exe, 0o755)
    docx = d / "paper.docx"; docx.write_bytes(b"PK\x03\x04dummy")
    out = d / "r2"; out.mkdir(); (out / "paper-1.png").write_bytes(b"STALE")
    orig_pages, orig_which = pp._pdf_page_count, pp.shutil.which
    pp._pdf_page_count = lambda p: 0
    pp.shutil.which = lambda n: "/bin/false" if n == "pdftoppm" else orig_which(n)
    try:
        res = pp.render_docx_visual(docx, out, renderer=("lo", str(exe)), page_images=True)
    finally:
        pp._pdf_page_count, pp.shutil.which = orig_pages, orig_which
    check("F09 a known 0-page render reports ok=False despite a stale page PNG",
          res.get("ok") is False and "0 pages" in str(res.get("error")), str(res))


# ---------------------------------------------------------------------------
# F10/F12/F14/F16 -- read-only status/agents tolerate damaged records
# ---------------------------------------------------------------------------
def _run_status(root: Path):
    return subprocess.run([PY, str(WS / "paper_refine_pipeline.py"), "status", "--root", str(root)],
                          capture_output=True, text=True, timeout=180)


def test_f10_f12_f16() -> None:
    tmp = scratch("fix1204_f10_")
    root = setup_root(tmp)
    p = root / "reports" / "decision.json"
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps({"config": "not-an-object",
                             "certification": {"ok": True}}), encoding="utf-8")
    r = _run_status(root)
    check("F10 status does not crash on a non-object decision config",
          r.returncode == 0 and "AttributeError" not in (r.stdout + r.stderr),
          (r.stdout + r.stderr)[-300:])

    st = json.loads((root / "state.json").read_text(encoding="utf-8"))
    st["rounds"] = {"1": {"status": "done", "field": 5}}
    (root / "state.json").write_text(json.dumps(st), encoding="utf-8")
    r = _run_status(root)
    check("F12 status does not crash on a non-list round.field",
          r.returncode == 0 and "TypeError" not in (r.stdout + r.stderr),
          (r.stdout + r.stderr)[-300:])
    r = subprocess.run([PY, str(WS / "paper_refine_pipeline.py"), "agents", "--root", str(root)],
                       capture_output=True, text=True, timeout=180)
    check("F14 agents does not crash on a non-iterable round.field",
          "TypeError" not in (r.stdout + r.stderr), (r.stdout + r.stderr)[-300:])

    st = json.loads((root / "state.json").read_text(encoding="utf-8"))
    st["rounds"] = {}
    st["runs"] = {"r1_a1": {"id": "r1_a1", "kind": "a1", "round": 1, "status": "done",
                            "postcheck": "oops", "last_error": "",
                            "sandbox": "runs/r1_a1"}}
    (root / "runs" / "r1_a1").mkdir(parents=True, exist_ok=True)
    (root / "state.json").write_text(json.dumps(st), encoding="utf-8")
    r = _run_status(root)
    check("F12 status does not crash on a string run.postcheck",
          r.returncode == 0 and "AttributeError" not in (r.stdout + r.stderr),
          (r.stdout + r.stderr)[-300:])

    cfg = json.loads((root / "pipeline_config.json").read_text(encoding="utf-8"))
    cfg["venue"] = {"a": 1}
    (root / "pipeline_config.json").write_text(json.dumps(cfg), encoding="utf-8")
    r = _run_status(root)
    check("F16 status names a damaged venue config instead of raising",
          r.returncode == 0 and "DAMAGED config" in r.stdout
          and "VenueProfileError" not in (r.stdout + r.stderr),
          (r.stdout + r.stderr)[-400:])


# ---------------------------------------------------------------------------
# F13 -- trend tolerates malformed decision records
# ---------------------------------------------------------------------------
def test_f13() -> None:
    root = scratch("fix1204_f13_") / "root"
    (root / "reports").mkdir(parents=True)
    (root / "pipeline_config.json").write_text('{"rounds":1}', encoding="utf-8")
    (root / "state.json").write_text('{"version":3,"runs":{},"rounds":{}}', encoding="utf-8")
    ok = True
    for payload in ({"config": "x"}, {"rounds": ["x"]}):
        (root / "reports" / "decision.json").write_text(json.dumps(payload), encoding="utf-8")
        r = subprocess.run([PY, str(WS / "paper_refine_pipeline.py"), "trend", "--roots", str(root)],
                           capture_output=True, text=True, timeout=120)
        if "AttributeError" in (r.stdout + r.stderr):
            ok = False
    check("F13 trend tolerates a malformed config and a non-object last round", ok)


# ---------------------------------------------------------------------------
# F15 -- the run-audit note cell guards a non-dict postcheck
# ---------------------------------------------------------------------------
def test_f15() -> None:
    try:
        note = pp._run_audit_note_cell({"id": "r1", "kind": "a1", "round": 1,
                                        "status": "done", "postcheck": "oops",
                                        "last_error": ""})
        cell = pp._run_audit_postcheck_cell({"status": "done", "postcheck": "oops"})
        ok = True
    except Exception as exc:                                       # noqa: BLE001
        note, cell, ok = "", "", f"{type(exc).__name__}: {exc}"
    check("F15 the run-audit note cell renders a damaged postcheck without raising",
          ok is True and note == "" and cell == "-", f"{ok} {note!r} {cell!r}")


# ---------------------------------------------------------------------------
# F17 -- the in-flight key resolves a missing destination's parent
# ---------------------------------------------------------------------------
def test_f17() -> None:
    if not shutil.which("node"):
        print("[skip] F17 node is not installed")
        return
    d = scratch("fix1204_f17_")
    (d / "real").mkdir()
    (d / "link").symlink_to(d / "real", target_is_directory=True)
    code = ("import {pdfKey} from './mcp-docx-converter/in-flight.mjs';"
            f"console.log(pdfKey('{d}/link/new.pdf'));"
            f"console.log(pdfKey('{d}/real/new.pdf'));")
    r = subprocess.run(["node", "--input-type=module", "-e", code], cwd=str(WS),
                       capture_output=True, text=True, timeout=60)
    lines = [ln for ln in r.stdout.strip().splitlines() if ln]
    check("F17 a not-yet-existing PDF through a symlinked parent shares one key",
          r.returncode == 0 and len(lines) == 2 and lines[0] == lines[1],
          f"rc={r.returncode} {lines} {r.stderr[-200:]}")


# ---------------------------------------------------------------------------
# F19 -- one bookkeeping-name rule shared by pipeline, converter, token
# ---------------------------------------------------------------------------
def test_f19() -> None:
    d = scratch("fix1204_f19_")
    sub = d / "sub"; sub.mkdir(); work = d / "work"; work.mkdir()
    (sub / "main.md").write_text("# Manuscript\n\nReal text.\n", encoding="utf-8")
    (sub / "code_scans.md").write_text("report\n", encoding="utf-8")
    r = subprocess.run([PY, str(WS / "paper-skills/paper-review/scripts/convert_corpus.py"),
                        "--submission", str(sub), "--work", str(work)],
                       capture_output=True, text=True, timeout=120)
    corpus = sorted(p.name for p in (work / "corpus").iterdir()) if (work / "corpus").is_dir() else []
    check("F19 the review converter no longer sweeps code_scans.md into the corpus",
          r.returncode == 0 and corpus == ["main.md.txt"], str(corpus))

    tspec = importlib.util.spec_from_file_location(
        "revision_token_1204", str(WS / "paper-skills/paper-revise/scripts/revision_token.py"))
    tok = importlib.util.module_from_spec(tspec)
    sys.modules["revision_token_1204"] = tok
    tspec.loader.exec_module(tok)
    cspec = importlib.util.spec_from_file_location(
        "convert_corpus_1204", str(WS / "paper-skills/paper-review/scripts/convert_corpus.py"))
    conv = importlib.util.module_from_spec(cspec)
    sys.modules["convert_corpus_1204"] = conv
    cspec.loader.exec_module(conv)
    names = ["code_scans.md", "format_scan.json", "format_fix.md", "pkg2.json",
             "diff_ledger_v2.md", "revision_report_draft.json", "manual_todo.csv",
             "author_to_complete.md", "paper-refine-guideline.md", "scores.json",
             "_pipeline_done.json", "main.md", "change-history.md",
             "figure.png", "changelog.txt"]
    mismatches = [n for n in names
                  if bool(pp.BOOKKEEPING_NAME_RE.match(n))
                  != bool(conv.BOOKKEEPING_NAME_RE.match(n))
                  or bool(pp.BOOKKEEPING_NAME_RE.match(n))
                  != bool(tok.BOOKKEEPING_NAME_RE.match(n))]
    check("F19 pipeline, converter and token use one bookkeeping rule", not mismatches,
          str(mismatches))


# ---------------------------------------------------------------------------
# F20 -- the migration contract documents the refusal it implements
# ---------------------------------------------------------------------------
def test_f20() -> None:
    src = (WS / "paper_pipeline_parts/p09_setup.py").read_text(encoding="utf-8")
    check("F20 the migration docstring/dead branch no longer document a warning",
          "canonical_blocked" not in src
          and "refused" in pp.migrate_legacy_raw_data_area.__doc__.lower())
    d = scratch("fix1204_f20_")
    pr = d / "non-revised"
    (pr / "raw_data").mkdir(parents=True)
    (pr / "raw_data" / "f.txt").write_text("d\n", encoding="utf-8")
    (pr / "raw-data").write_text("ordinary file\n", encoding="utf-8")
    try:
        pp.migrate_legacy_raw_data_area(type("C", (), {"pristine": str(pr)})())
        refused = False
    except SystemExit:
        refused = True
    check("F20 a non-directory raw-data blocks the legacy migration", refused)


# ---------------------------------------------------------------------------
# F21 -- docs/prompt message match the decide parser
# ---------------------------------------------------------------------------
def test_f21() -> None:
    readme = (WS / "README.md").read_text(encoding="utf-8")
    p02 = (WS / "paper_pipeline_parts/p02_journal_modes.py").read_text(encoding="utf-8")
    p09 = (WS / "paper_pipeline_parts/p09_setup.py").read_text(encoding="utf-8")
    check("F21 README no longer says decide accepts --champion-select",
          "run` / `run-decide` / `decide`" not in readme)
    check("F21 the helper docstring/message no longer name decide",
          "run/decide --champion-select" not in p02
          and "setup/run/decide --champion-select" not in p02
          and "run/decide --champion-select" not in p09)
    reject = subprocess.run([PY, str(WS / "paper_refine_pipeline.py"), "decide", "--root", "/tmp/x",
                             "--champion-select", "judge"],
                            capture_output=True, text=True, timeout=60)
    help_run = subprocess.run([PY, str(WS / "paper_refine_pipeline.py"), "run", "--help"],
                              capture_output=True, text=True, timeout=60)
    check("F21 decide rejects the flag while run still documents it",
          reject.returncode == 2 and "unrecognized arguments" in reject.stderr
          and "--champion-select" in help_run.stdout)


# ---------------------------------------------------------------------------
# F22/F23 -- name and template-placeholder rules
# ---------------------------------------------------------------------------
def test_f22_f23() -> None:
    check("F22 dot-separated science compounds are feedback, not authored replies",
          pp.journal_authored_reply_name("dose.response.pdf") is False
          and pp.journal_authored_reply_name("response.time.reviewer_comments.pdf") is False
          and pp.is_journal_feedback_name("response.time.reviewer_comments.pdf") is True)
    check("F22 a real reply stays an authored reply",
          pp.journal_authored_reply_name("response_to_reviewers.docx") is True)
    check("F23 the ordinary heading 'Affiliations' is not a template placeholder",
          pp._template_placeholder_like("Affiliations") is False
          and pp._template_placeholder_like("Insert affiliations") is True)


# ---------------------------------------------------------------------------
# F24/F25 -- profile data is literal prompt data
# ---------------------------------------------------------------------------
def test_f24_f25() -> None:
    raw = {"id": "x", "label": "X Journal", "article_type": "Article",
           "accepts_any_journal": True,
           "captions": {"published_limit": 250, "default_cap": 250,
                        "source": "@@CAPTION_LIMIT@@ is literal profile data"},
           "length_limits": {"abstract": {"base": 250, "relaxation": 1.0},
                             "main_text": {"base": 1000, "relaxation": 1.0}}}
    prof = pp.VenueProfile(raw)
    text = pp.restore_venue_literals(pp.caption_rule_text(250, prof))
    check("F24 a captions.source containing @@CAPTION_LIMIT@@ stays literal",
          "@@CAPTION_LIMIT@@ is literal profile data" in text
          and "250 is literal profile data" not in text, text[:300])

    prof2 = pp.VenueProfile({
        "id": "x", "label": "X", "article_type": "Article", "accepts_any_journal": True,
        "prompt": {"subject": "\x00PIPELINE_VENUE_LITERAL_1\x00", "editor": "EVIL EDITOR"},
        "length_limits": {"abstract": {"base": 250, "relaxation": 1.0},
                          "main_text": {"base": 1000, "relaxation": 1.0}}})
    rendered = pp.render_venue_tokens("Subject: @@VENUE_SUBJECT@@", prof2)
    check("F25 a profile field cannot inject another field's deterministic holder",
          "EVIL EDITOR" not in rendered
          and rendered == "Subject: \x00PIPELINE_VENUE_LITERAL_1\x00", repr(rendered))


# ---------------------------------------------------------------------------
# F26 -- blank lines inside a JSON fence are formatting
# ---------------------------------------------------------------------------
def test_f26() -> None:
    variants = ["```json\n{\"a\": 1}\n```\nDone.\n",
                "```json\n\n{\"a\": 1}\n```\nDone.\n",
                "```json\n{\"a\": 1}\n\n```\nDone.\n"]
    check("F26 a blank line inside the fence does not reject a complete document",
          all(pp._json_from_text(v, True) == {"a": 1} for v in variants))


# ---------------------------------------------------------------------------
# F27 -- an unwritable --json destination is a diagnosed error
# ---------------------------------------------------------------------------
def test_f27() -> None:
    d = scratch("fix1204_f27_")
    tex = d / "a.tex"
    tex.write_text("\\documentclass{article}\n\\begin{document}\nHi\n\\end{document}\n",
                   encoding="utf-8")
    (d / "blocker").write_text("x", encoding="utf-8")
    r = subprocess.run([PY, str(WS / "paper_docx_format.py"), "validate", str(tex),
                        "--json", str(d / "blocker" / "out.json")],
                       capture_output=True, text=True, timeout=120)
    check("F27 validate --json reports a blocked parent with exit 2, not a traceback",
          r.returncode == 2 and "refusing to write --json" in (r.stdout + r.stderr)
          and "Traceback" not in (r.stdout + r.stderr),
          (r.stdout + r.stderr)[-400:])


# ---------------------------------------------------------------------------
# F28 -- attachments inside Flate-compressed object streams are found
# ---------------------------------------------------------------------------
def test_f28() -> None:
    payload = b"<< /Type /Catalog /EmbeddedFiles 5 0 R >> << /Type /Filespec /UF (secret) >>"
    comp = zlib.compress(payload)
    pdf = (b"%PDF-1.5\n1 0 obj\n<< /Author (Alice) /Title (T) >>\nendobj\n"
           b"2 0 obj\n<< /Type /ObjStm /N 2 /First 0 /Length " + str(len(comp)).encode()
           + b" /Filter /FlateDecode >>\nstream\n" + comp + b"\nendstream\nendobj\n"
           b"trailer\n<< /Root 2 0 R /Info 1 0 R >>\n%%EOF")
    p = scratch("fix1204_f28_") / "x.pdf"
    p.write_bytes(pdf)
    data, notes = pp._sanitize_pdf_bytes(pdf)
    vdata, vnotes = pp._transform_view_file("x.pdf", p, {"x.pdf": "x.pdf"}, set())
    check("F28 a Flate-compressed object-stream attachment is sanitized, not leaked",
          data is not None and vdata is not None
          and b"secret" not in data and pp._pdf_attachment_problem(data) == ""
          and not pp._judge_view_omission(notes), f"{notes} {vnotes}")

    # R02: a legal ObjStm dictionary may nest /DecodeParms.
    nested = (b"%PDF-1.5\n1 0 obj\n<< /Author (Alice) /Title (T) >>\nendobj\n"
              b"2 0 obj\n<< /Type /ObjStm /N 2 /First 0 /Length "
              + str(len(comp)).encode()
              + b" /DecodeParms << /Predictor 12 /Columns 4 >> /Filter /FlateDecode >>\n"
              b"stream\n" + comp + b"\nendstream\nendobj\n"
              b"trailer\n<< /Root 2 0 R /Info 1 0 R >>\n%%EOF")
    ndata, nnotes = pp._sanitize_pdf_bytes(nested)
    check("R02 a nested /DecodeParms dictionary does not hide a Flate object stream",
          ndata is not None and b"secret" not in ndata
          and pp._pdf_attachment_problem(ndata) == ""
          and not pp._judge_view_omission(nnotes), f"{nnotes}")


# ---------------------------------------------------------------------------
# R03 -- the new unconditional runtime module is in the bundle preflight
# ---------------------------------------------------------------------------
def test_r03() -> None:
    tmp = scratch("fix1204_r03_")
    for name in pp.PIPELINE_ASSET_DIRS:
        (tmp / name).mkdir(parents=True, exist_ok=True)
    for name in (list(pp.PIPELINE_MODULE_FILES)
                 + list(pp.PIPELINE_REQUIRED_ASSET_FILES)
                 + list(pp.PIPELINE_REQUIRED_PARTS)):
        dest = tmp / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("x", encoding="utf-8")
    path = "paper_pipeline_parts/bookkeeping_names.py"
    check("R03 the new unconditional runtime module is a required preflight asset",
          path in pp.PIPELINE_REQUIRED_ASSET_FILES)
    target = tmp / path
    if target.exists():
        target.unlink()
    missing = pp._missing_bundle_assets(tmp)
    check("R03 a bundle missing the module is refused by the named preflight check",
          path in missing, repr(missing[:4]))


# ---------------------------------------------------------------------------
# F29 -- a blocking _superseded entry is a named refusal
# ---------------------------------------------------------------------------
def test_f29() -> None:
    tmp = scratch("fix1204_f29_")
    root = setup_root(tmp)
    subprocess.run([PY, str(WS / "paper_refine_pipeline.py"), "set-revision-mode", "--root",
                    str(root), "major", "--force"], capture_output=True, text=True, timeout=120)
    (root / "reports" / "decision.json").write_text("{}", encoding="utf-8")
    (root / "_superseded").write_text("x", encoding="utf-8")
    r = subprocess.run([PY, str(WS / "paper_refine_pipeline.py"), "decide", "--root", str(root)],
                       capture_output=True, text=True, timeout=180)
    err = r.stdout + r.stderr
    check("F29 a regular file named _superseded produces a named refusal, not a traceback",
          r.returncode == 1 and "cannot archive the superseded decision artifacts" in err
          and "NotADirectoryError" not in err, err[-500:])


def main() -> int:
    try:
        test_f01()
        test_f02()
        test_f03()
        test_f04()
        test_f05()
        test_f07()
        test_f08()
        test_f09()
        test_f10_f12_f16()
        test_f13()
        test_f15()
        test_f17()
        test_f19()
        test_f20()
        test_f21()
        test_f22_f23()
        test_f24_f25()
        test_f26()
        test_f27()
        test_f28()
        test_f29()
        test_r03()
    finally:
        cleanup()
    if FAILS:
        print(f"\n{len(FAILS)} check(s) failed: {FAILS}")
        return 1
    print("\nall checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
