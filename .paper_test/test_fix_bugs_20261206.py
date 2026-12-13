#!/usr/bin/env python3
"""Regression tests for the 2026-12-06 fix-bugs wave 1.

One `[ok ]`/`[FAIL]` line per check; each asserts the POST-FIX behaviour of a
confirmed candidate from
debug_runs/20261206-190519/03_fix_bugs/fix_bugs_report.md.

Run: python3 .paper_test/test_fix_bugs_20261206.py
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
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
    p = Path(tempfile.mkdtemp(prefix=f"fb1206_{tag}_"))
    TMP.append(p)
    return p


def write_docx(path, document, content_types=True, rels=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        if content_types:
            z.writestr("[Content_Types].xml",
                       '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/'
                       'package/2006/content-types"/>')
        if rels:
            z.writestr("_rels/.rels",
                       '<?xml version="1.0"?><Relationships xmlns="http://schemas.'
                       'openxmlformats.org/package/2006/relationships"/>')
        z.writestr("word/document.xml", document)


# ---------------------------------------------------------------------------
# F001 -- a partial submission walk is visible
# ---------------------------------------------------------------------------
def f001():
    d = scratch("f001")
    (d / "private").mkdir()
    (d / "private" / "submit-supp.docx").write_bytes(b"x")
    (d / "submit-main.docx").write_bytes(b"x")
    (d / "private").chmod(0)
    try:
        out = pp.prefix_submission_set(d)
    finally:
        (d / "private").chmod(stat.S_IRWXU)
    check("F001 an unreadable subtree is reported as a coverage gap",
          out.get("coverage_gaps"), str(out)[:200])
    check("F001 the submission is not called empty from a partial walk",
          out.get("files") == ["submit-main.docx"] and out.get("coverage_gaps"),
          str(out)[:200])

    e = scratch("f001b")
    (e / "private").mkdir()
    (e / "private" / "submit-supp.docx").write_bytes(b"x")
    (e / "private").chmod(0)
    try:
        out2 = pp.prefix_submission_set(e)
    finally:
        (e / "private").chmod(stat.S_IRWXU)
    check("F001 an incomplete EMPTY walk never says 'no file name starts with submit'",
          "INCOMPLETE" in str(out2.get("ignored_reason") or ""), str(out2)[:200])

    # F001/R05: the gap must reach the publication assembly, which refuses to
    # publish a set that may omit a submit* file.
    f = scratch("f001c")
    (f / "private").mkdir()
    (f / "private" / "submit-supp.docx").write_bytes(b"x")
    (f / "submit-main.docx").write_bytes(b"x")
    (f / "private").chmod(0)
    try:
        decl = pp.declared_submission_set(f)
        ctx = SimpleNamespace(root=f, cfg={})
        try:
            pp.publish_journal_submission(ctx, f, "test")
            refused = False
        except SystemExit:
            refused = True
    finally:
        (f / "private").chmod(stat.S_IRWXU)
    check("F001 declared_submission_set carries the coverage gap",
          decl.get("coverage_gaps"), str(decl)[:200])
    check("F001 publication refuses a partial submission walk", refused)


# ---------------------------------------------------------------------------
# F002 -- a dangling destination symlink does not block the rebuild
# ---------------------------------------------------------------------------
def f002():
    d = scratch("f002")
    pristine = d / "pristine"
    pristine.mkdir()
    (pristine / "main.md").write_text("x")
    dst = d / "runs" / "a1" / "non-revised"
    dst.parent.mkdir(parents=True)
    dst.symlink_to(d / "does-not-exist")
    ctx = SimpleNamespace(root=d, pristine=pristine)
    try:
        info = pp.ensure_pristine_input(ctx, dst)
        ok = info.get("rebuilt") is True and dst.is_dir() and (dst / "main.md").is_file()
    except Exception as e:                                        # noqa: BLE001
        ok, info = False, f"{type(e).__name__}: {e}"
    check("F002 a dangling destination symlink is replaced, not left to FileExistsError",
          ok, str(info)[:200])


# ---------------------------------------------------------------------------
# F003 -- response/feedback documents are not invented submission content
# ---------------------------------------------------------------------------
def f003():
    d = scratch("f003")
    (d / "main.docx").write_bytes(b"x")
    (d / "response_to_reviewers.pdf").write_bytes(b"x")
    src = [(d, "", ())]
    check("F003 _non_editable_entries applies the non-manuscript filter",
          list(pp._non_editable_entries(src)) == [], str(pp._non_editable_entries(src)))
    check("F003 collect_documents and the non-editable half agree",
          list(pp.collect_documents(src)) == ["main.docx"])


# ---------------------------------------------------------------------------
# F004 -- one-element non-finite panels are UNCOMPUTABLE
# ---------------------------------------------------------------------------
def f004():
    check("F004 a one-element NaN panel is +inf, not the best 0.0",
          pp.iqr_of([float("nan")]) == float("inf"))
    check("F004 a one-element Infinity panel is +inf",
          pp.iqr_of([float("inf")]) == float("inf") == pp.iqr_of([-float("inf")]))
    check("F004 an empty/finite one-element panel stays 0.0",
          pp.iqr_of([1.0]) == 0.0 and pp.iqr_of([]) == 0.0)


# ---------------------------------------------------------------------------
# F005 -- the token pass does not double-tokenise or rewrite URLs
# ---------------------------------------------------------------------------
def f005():
    d = scratch("f005")
    (d / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n\\input{main.tex}\n"
        "\\url{https://example.org/pkg/main.tex}\n\\end{document}\n")
    res = pp.apply_revision_token_to_dir(d)
    text = next(p.read_text() for p in d.iterdir() if p.suffix == ".tex")
    tok = res.get("token")
    check("F005 the naming pass succeeds", res.get("ok") is True, str(res)[:200])
    check("F005 a LaTeX reference is tokenised exactly once",
          f"\\input{{main-{tok}.tex}}" in text, text)
    check("F005 an external URL identifier is not rewritten",
          "https://example.org/pkg/main.tex" in text, text)


# ---------------------------------------------------------------------------
# F006/F053/F054/F055 -- damaged attempt history is tolerated
# ---------------------------------------------------------------------------
def f006():
    C = type("C", (), {"runs": lambda s: [{"attempts_log": ["x", {"ok": False}]}]})
    check("F006 failed_attempt_total skips non-dict members",
          pp.failed_attempt_total(C()) == 1)
    C_int = type("C", (), {"runs": lambda s: [{"attempts_log": 5}]})
    try:
        got = pp.failed_attempt_total(C_int())
    except Exception as e:                                        # noqa: BLE001
        got = f"{type(e).__name__}: {e}"
    check("F006 a non-list attempts_log counts as an empty history",
          got == 0, str(got))
    check("F053 sandbox_attempts skips a non-numeric attempt",
          pp.sandbox_attempts({"attempts_log": [{"attempt": "x"}, {"attempt": 2}]}) == [2])
    C2 = type("C", (), {"runs": lambda s: [{
        "id": "x", "kind": "revise", "round": 1,
        "attempts_log": [{"ok": False, "attempt": 1, "errors": [123]}]}]})
    try:
        lines = pp.attempt_history_lines(C2())
        ok = any("123" in ln for ln in lines)
    except Exception as e:                                        # noqa: BLE001
        ok, lines = False, f"{type(e).__name__}: {e}"
    check("F054 attempt_history_lines formats non-string errors", ok, str(lines)[:200])
    check("F055 bump_attempt resets a non-numeric counter",
          pp.bump_attempt({"attempts": "two"}) == 1)


# ---------------------------------------------------------------------------
# F007/F008/F009 -- blinded-view metadata
# ---------------------------------------------------------------------------
def f007():
    samples = [
        br"{\rtf1{\info\author Jane Smith\company Acme}text}",
        br"{\rtf1{\*\userprops {\propname Author}{\staticval Jane Smith}}text}",
        br"{\rtf1{\*\template C:\Users\alice\Normal.dotm}text}",
    ]
    ok = True
    for raw in samples:
        out, _notes = pp._sanitize_rtf_bytes(raw)
        ok = ok and b"Jane" not in out and b"Acme" not in out and b"alice" not in out
    check("F007 RTF info/userprops/template identity values are blanked", ok)


def f008():
    for raw, secret in (
            (b'<svg xmlns="http://www.w3.org/2000/svg" '
             b'xmlns:dcterms="http://purl.org/dc/terms/">'
             b'<dcterms:creator>Alice Smith</dcterms:creator></svg>', b"Alice Smith"),
            (b'<svg xmlns="http://www.w3.org/2000/svg" '
             b'xmlns:Iptc4xmpCore="http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/">'
             b'<Iptc4xmpCore:CreatorContactInfo>alice@example.org'
             b'</Iptc4xmpCore:CreatorContactInfo></svg>', b"alice@example.org")):
        out, _notes = pp._sanitize_svg_bytes(raw)
        check("F008 SVG Dublin-Core-Terms/IPTC metadata is stripped",
              out is not None and secret not in out, str(out)[:120])


def f009():
    xmp = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/'
           b'1999/02/22-rdf-syntax-ns#"><rdf:Description xmlns:xmp="http://ns.adobe.com/'
           b'xap/1.0/" xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/" '
           b'xmlns:Iptc4xmpCore="http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/">'
           b'<xmp:CreatorTool>Word</xmp:CreatorTool><photoshop:City>Boston</photoshop:City>'
           b'<Iptc4xmpCore:CreatorContactInfo>alice@example.org</Iptc4xmpCore:CreatorContactInfo>'
           b'</rdf:Description></rdf:RDF></x:xmpmeta>')
    pdf = (b"%PDF-1.4\n1 0 obj\n<< /Author (Jane Doe) /Producer (Word) >>\nendobj\n"
           b"2 0 obj\n<< /Type /Metadata /Subtype /XML /Length " + str(len(xmp)).encode()
           + b" >>\nstream\n" + xmp + b"\nendstream\nendobj\ntrailer\n<< /Root 3 0 R >>\n%%EOF\n")
    out, _notes = pp._sanitize_pdf_bytes(pdf)
    check("F009 PDF XMP photoshop/IPTC identity elements are blanked",
          b"Boston" not in out and b"alice@example.org" not in out)


# ---------------------------------------------------------------------------
# F010 -- a timed-out render returns instead of hanging on the pipe
# ---------------------------------------------------------------------------
def f010():
    t0 = time.monotonic()
    try:
        pp._run_render_subprocess(["bash", "-c", "setsid sleep 60 & echo hi"], timeout=2)
        elapsed = time.monotonic() - t0
    except subprocess.TimeoutExpired:
        elapsed = time.monotonic() - t0
    check("F010 a timed-out render returns within its bounded drain window",
          elapsed < 15, f"elapsed={elapsed:.1f}s")


# ---------------------------------------------------------------------------
# F013/F067/F068 -- redline robustness
# ---------------------------------------------------------------------------
def f013():
    d = scratch("f013")
    bad = d / "bad.docx"
    write_docx(bad, '<?xml version="1.0" encoding="UTF-32"?><w:document '
                    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>')
    good = d / "good.docx"
    write_docx(good, '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
                     '2006/main"><w:body/></w:document>')
    try:
        res = pp.redline_minimal_weight(bad, good)
        ok = isinstance(res, dict)
    except Exception as e:                                        # noqa: BLE001
        ok, res = False, f"{type(e).__name__}: {e}"
    check("F013 a multi-byte-encoded DOCX does not escape the weight helper", ok, str(res))


def f067():
    import xml.etree.ElementTree as ET
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    ppr = ET.Element(W + "pPr")
    rpr = ET.SubElement(ppr, W + "rPr")
    ET.SubElement(rpr, W + "ins")
    pp._mark_paragraph(ppr, "del", [0], "2026-12-06T00:00:00Z")
    order = [el.tag.rsplit("}", 1)[-1] for el in rpr]
    check("F067 a paragraph-mark deletion is inserted after w:ins",
          order == ["ins", "del"], str(order))


def f068():
    base = ('<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/'
            '2006/content-types"><Default Extension="png" ContentType="image/png"/></Types>')
    rev = ('<?xml version="1.0" encoding="UTF-16"?><Types xmlns="http://schemas.'
           'openxmlformats.org/package/2006/content-types"></Types>')
    out = pp._merge_content_types(base.encode(), b"\xff\xfe" + rev.encode("utf-16-le"))
    ok = out.startswith(b"\xff\xfe")
    text = out[2:].decode("utf-16-le")
    check("F068 a legal UTF-16 [Content_Types].xml stays UTF-16 and keeps base entries",
          ok and "Extension=\"png\"" in text, text[:160])
    import xml.etree.ElementTree as ET
    try:
        ET.fromstring(out)
        parsed = True
    except Exception:                                             # noqa: BLE001
        parsed = False
    check("F068 the merged content-types part is parseable XML", parsed)


# ---------------------------------------------------------------------------
# F012 -- the .docx logging fallback is readable OOXML
# ---------------------------------------------------------------------------
def f012():
    d = scratch("f012")
    base = d / "base.docx"
    write_docx(base, '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
                     '2006/main"><w:body/></w:document>')
    cand = d / "cand.docx"
    with zipfile.ZipFile(cand, "w") as z:                          # deliberately NOT OPC
        z.writestr("word/document.xml",
                   '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
                   '2006/main"><w:body/></w:document>')
    out = d / "out.logging-original.docx"
    res = pp.write_docx_logging_fallback(base, cand, out, "original", "test reason")
    ok, _why = pp.docx_is_readable(out)
    check("F012 the fallback is never reported ok while not readable OOXML",
          res.get("ok") is True and ok is True, f"{res} readable={ok}")


# ---------------------------------------------------------------------------
# F014 -- a literal \iffalse in verbatim does not hide the root
# ---------------------------------------------------------------------------
def f014():
    d = scratch("f014")
    (d / "main.tex").write_text(
        "\\begin{verbatim}\n\\iffalse\n\\end{verbatim}\n"
        "\\documentclass{article}\n\\begin{document}x\\end{document}\n")
    check("F014 a verbatim \\iffalse does not truncate the root scan",
          pp.latex_root_documents(d) == ["main.tex"], str(pp.latex_root_documents(d)))


# ---------------------------------------------------------------------------
# F018/F019 -- the repair bound
# ---------------------------------------------------------------------------
def f018():
    d = scratch("f018")
    pre, cur = d / "pre", d / "cur"
    pre.mkdir(); cur.mkdir()
    (pre / "scan.pdf").write_bytes(b"%PDF-1.4 old")
    (cur / "scan.pdf").write_bytes(b"%PDF-1.4 new")
    res = pp._repair_spans_cover(pre, cur, "scan.pdf", [], pre_rel="scan.pdf")
    check("F018 an opaque file keeps the documented file-level bound", res is None, str(res))


def f019():
    text = "id,value\n1,10\n2,10\n"
    regions = pp._repair_location_regions(text, "line 99")
    check("F019 a newline-free file with an unresolvable line locator fails closed",
          regions is None, str(regions))


# ---------------------------------------------------------------------------
# F020 -- an overflowing floor does not abort selection
# ---------------------------------------------------------------------------
def f020():
    got = pp.tiebreak_defect_floor_of(SimpleNamespace(
        cfg={"tiebreak_defect_floor": float("inf")}))
    check("F020 an overflowing tiebreak floor falls back instead of raising",
          got == pp.DEFAULT_TIEBREAK_DEFECT_FLOOR, str(got))


# ---------------------------------------------------------------------------
# F023 -- a stray completion marker must name this run and stage
# ---------------------------------------------------------------------------
def f023():
    C = {"id": "r1_a2_revise", "kind": "revise"}
    check("F023 a stage-less marker is not this stage's",
          pp._marker_stage_ok("revise", None) is False)
    check("F023 an anonymous marker is not adoptable",
          pp._signal_names_this_run({"status": "complete", "summary": {}}, C,
                                    "_pipeline_done.json") is False)
    check("F023 a marker naming this run/stage is adoptable",
          pp._signal_names_this_run({"status": "complete", "stage": "revise",
                                     "run_id": "r1_a2_revise"}, C,
                                    "_pipeline_done.json") is True)


# ---------------------------------------------------------------------------
# F024 -- malformed nested input manifests are tolerated
# ---------------------------------------------------------------------------
def f024():
    check("F024 _input_digests ignores a non-dict files member",
          pp._input_digests({"inputs_manifest": {"base": {"files": ["a.md"]}}}) == set())
    check("F024 _input_doc_keys ignores a non-dict files member",
          pp._input_doc_keys({"inputs_manifest": {"base": {"files": 5}}}) == set())


# ---------------------------------------------------------------------------
# F025 -- a page-specific caveat is not global
# ---------------------------------------------------------------------------
def f025():
    check("F025 a previous sentence's 'All pages' does not make the caveat global",
          pp._visual_caveat_is_global(
              "All pages were checked against the template. The cover letter was not "
              "visually verified.") is False)
    check("F025 a global no-renderer caveat is still global",
          pp._visual_caveat_is_global("No renderer was available; pages NOT visually "
                                      "verified; hand it to the author") is True)


# ---------------------------------------------------------------------------
# F026/F027/F060 -- fenced examples and cross-id rows
# ---------------------------------------------------------------------------
def f026():
    text = "# DIFF LEDGER\n\n```markdown\n| id | decision |\n| X-001 | PORTED |\n```\n"
    check("F026 a fenced example row does not reconcile an X id",
          pp.discovery_ledger_missing(text, ["X-001"]) == ["X-001"])


def f060():
    line = "| F-001 is PORTED into X-001 | PORTED |"
    check("F060 another id's row does not credit a mentioned X id",
          pp.discovery_ledger_missing(line, ["X-001"]) == ["X-001"])
    check("F060 a narrative first cell is not a valid id column for any id",
          pp.discovery_ledger_missing(line, ["F-001"]) == ["F-001"])


# ---------------------------------------------------------------------------
# F028 -- a symlinked empty evidence area is still restored as a directory
# ---------------------------------------------------------------------------
def f028():
    d = scratch("f028")
    pristine = d / "pristine"
    (pristine / "raw-data").mkdir(parents=True)
    cand = d / "cand"
    cand.mkdir()
    other = d / "other"
    other.mkdir()
    (other / "leak.txt").write_text("x")
    (cand / "raw-data").symlink_to(other)
    ctx = SimpleNamespace(pristine=pristine, root=d)
    warns = []
    pp.enforce_readonly_raw_data(ctx, cand, warns)
    area = cand / "raw-data"
    check("F028 a symlinked empty raw-data area becomes an empty real directory",
          not area.is_symlink() and area.is_dir() and not list(area.iterdir()),
          f"symlink={area.is_symlink()} is_dir={area.is_dir()}")
    check("F028 the deviation is recorded", bool(warns), str(warns))


# ---------------------------------------------------------------------------
# F029/F032 -- profile validation cannot overflow the renderers
# ---------------------------------------------------------------------------
def f029():
    try:
        pp.VenueProfile({"id": "x", "article_types": [{
            "id": "article", "label": "A",
            "length_limits": {"abstract": {"base": 1, "relaxation": 1e308},
                              "main_text": {"base": 1, "relaxation": 1.0}}}]})
        ok = False
    except pp.VenueProfileError as e:
        ok = "percentage margin" in str(e) or "relaxation" in str(e)
    check("F029 1e308 relaxation is rejected at load, not crashed at render", ok)


def f032():
    for pat in ("(" * 5000 + "a" + ")" * 5000, "a{999999999999999999999}"):
        try:
            pp.VenueProfile({"id": "x", "tables": {"special": [{"match": pat}]}})
            ok = False
        except pp.VenueProfileError:
            ok = True
        except (RecursionError, OverflowError):
            ok = False
        check("F032 a hostile profile regex becomes a profile problem", ok)


# ---------------------------------------------------------------------------
# F030/F031/F033 -- profile/pack data is never prompt syntax
# ---------------------------------------------------------------------------
def f030():
    d = scratch("f030")
    prof = pp.VenueProfile({"id": "x", "label": "X",
                            "submission": {"pdf_note": "ZZMARK @@SELFCHECK@@ ZZEND."}})
    text = pp.review_prompt(d, "r1", 1, venue=prof)
    i = text.find("ZZMARK")
    check("F030 submission.pdf_note is escaped as data",
          i >= 0 and "ZZMARK @@SELFCHECK@@ ZZEND." in text, text[i:i + 80])


def f031():
    d = scratch("f031")
    prof = pp.VenueProfile({"id": "x", "label": "X", "page_budget": {
        "front_page_keywords": True, "source": "ZZMARK @@SELFCHECK@@ ZZEND"}})
    text = pp.review_prompt(d, "r1", 1, venue=prof)
    i = text.find("ZZMARK")
    check("F031 page_budget.source is escaped as data",
          i >= 0 and "ZZMARK @@SELFCHECK@@ ZZEND" in text, text[i:i + 80])


def f033():
    d = scratch("f033")
    pack = d / "venue_profiles" / "x.templates"
    pack.mkdir(parents=True)
    (pack / pp.VENUE_NORM_FILE).write_text("intro @@TRANSFER@@ outro @@SELFCHECK@@")
    text = pp.venue_norm_block("x", root=d)
    check("F033 venue-pack text keeps its literal @@ tokens",
          "@@TRANSFER@@" in text and "@@SELFCHECK@@" in text, text[:160])


# ---------------------------------------------------------------------------
# F034 -- the default prefer-repair prompt matches its own policy
# ---------------------------------------------------------------------------
def f034():
    d = scratch("f034")
    pp.set_prefer_repair_active(True)
    text = pp.revise_prompt(d, "a2", 1, venue=pp.default_venue_profile())
    prompt = d / "PROMPT.md"
    prompt.write_text(text)
    check("F034 a default prefer-repair PROMPT.md is not treated as stale",
          pp.prompt_content_edit_policy_matches(prompt) is True)


# ---------------------------------------------------------------------------
# F036 -- declared placeholder globs never cross a directory
# ---------------------------------------------------------------------------
def f036():
    def match(rel, pat):
        rx = pp._placeholder_glob_regex(pat)
        return bool(rx and rx.match(rel))
    check("F036 '*' does not cross '/' in a placeholder glob",
          match("raw-data/top.tsv", "raw-data/*.tsv") is True
          and match("raw-data/sub/real.tsv", "raw-data/*.tsv") is False)
    check("F036 '**' still crosses directories",
          match("raw-data/a/b/ACT-1-hap.tsv", "raw-data/**/ACT*hap*") is True)


# ---------------------------------------------------------------------------
# F041 -- the review archive refuses a symlinked destination
# ---------------------------------------------------------------------------
def f041():
    d = scratch("f041")
    reports = d / "reports"
    outside = d / "outside"
    reports.mkdir(); outside.mkdir()
    (reports / "round1_review").symlink_to(outside)
    ctx = SimpleNamespace(reports_dir=reports)
    try:
        pp.archive_review_outputs(ctx, 1)
        ok = False
    except OSError as e:
        ok = "symlink" in str(e)
    check("F041 a symlinked review-archive directory is refused", ok)


# ---------------------------------------------------------------------------
# F047 -- the documented --show spelling is accepted
# ---------------------------------------------------------------------------
def f047():
    args = pp.build_parser().parse_args(
        ["set-placeholder-file", "--root", "/tmp/none", "--show"])
    check("F047 set-placeholder-file --show is accepted by argparse",
          args.show is True)


# ---------------------------------------------------------------------------
# F051 -- an incomplete final-clean zip is not 'ok'
# ---------------------------------------------------------------------------
def f051():
    d = scratch("f051")
    pkg = d / "pkg"
    (pkg / "private").mkdir(parents=True)
    (pkg / "top.txt").write_text("a")
    (pkg / "private" / "hidden.txt").write_text("b")
    out = d / "out.zip"
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("pkg/OLD.txt", "complete archive from an earlier run")
    old_bytes = out.read_bytes()
    (pkg / "private").chmod(0)
    try:
        res = pp.write_final_clean_zip(pkg, out)
    finally:
        (pkg / "private").chmod(stat.S_IRWXU)
    check("F051 an unreadable package subtree makes the archive not ok",
          res.get("ok") is False and res.get("coverage_gaps"), str(res)[:200])
    check("F051 an incomplete walk does not displace the previous archive",
          out.is_file() and out.read_bytes() == old_bytes, str(res)[:200])


# ---------------------------------------------------------------------------
# F052 -- a poisoned visual-cache manifest cannot escape the cache
# ---------------------------------------------------------------------------
def f052():
    d = scratch("f052")
    cache = d / ".visual_cache" / "aa" / "digest"
    cache.mkdir(parents=True)
    check("F052 an absolute cache path is refused",
          pp._cache_member(cache, "/etc/passwd") is None)
    check("F052 a ../ cache path is refused",
          pp._cache_member(cache, "../../../../evil.pdf") is None)
    check("F052 a normal cache member is accepted",
          pp._cache_member(cache, "page-1.png") == Path("page-1.png"))


# ---------------------------------------------------------------------------
# F057 -- a bare-list frozen findings document keeps its rows
# ---------------------------------------------------------------------------
def f057():
    row = {"id": "X-001", "location": "base/a.md:1", "severity": "Minor"}
    orig = pp.cold_start_findings_rows
    pp.cold_start_findings_rows = lambda ctx, r: [dict(row, id="X-901")]
    try:
        merged, added, _remap = pp.cold_start_merged_review_doc(
            SimpleNamespace(), 1, [dict(row)])
    finally:
        pp.cold_start_findings_rows = orig
    ids = [f.get("id") for f in (merged or {}).get("findings") or []]
    check("F057 a bare-list frozen findings file is normalized, not replaced",
          "X-001" in ids and "X-901" in ids, str(ids))


# ---------------------------------------------------------------------------
# F058 -- an all-unreadable prior round must not keep a stale prior_round/
# ---------------------------------------------------------------------------
def _review_root(tmp):
    """A minimal real root able to materialize a r2 guided review."""
    cfg = {"rounds": 2, "judges": 1, "rewrites": [1], "revises": [1], "audit": "on",
           "review_split": "off", "placeholder_lookup": "off", "caption_limit": 0,
           "format_policy": {}, "zotero": "off", "vs_original_rule": "median",
           "cold_start_review": "on", "guided_review": "on"}
    source = tmp / "source"
    source.mkdir()
    (source / "manuscript-b.md").write_text("title\n")
    (source / "refs-b.bib").write_text("refs\n")
    root = tmp / "root"
    (root / "runs").mkdir(parents=True)
    (root / "reports").mkdir()
    pristine = root / "non-revised"
    shutil.copytree(source, pristine)
    ctx = pp.Ctx(root)
    ctx.cfg = dict(cfg)
    ctx.state = {"version": pp.STATE_VERSION, "runs": {}, "rounds": {}, "pinned": [],
                 "log": [], "source_manifest": pp.hash_manifest(pristine),
                 "original_digest": pp.corpus_tree_digest(pristine),
                 "original_content_fingerprint":
                     pp.corpus_content_set_fingerprint([(pristine, "", ())]),
                 "judge_salt": "jsalt", "config": ctx.cfg, "source": str(source)}
    for r in (1, 2):
        rid = pp.rid_a1(r)
        shutil.copytree(pristine, root / "runs" / rid / "base")
        rec = ctx.register(rid, "a1", r, f"runs/{rid}", source_id=pp.ORIGINAL_ID)
        rec["status"] = "done"
    pp.write_json_atomic(ctx.cfg_path, ctx.cfg)
    ctx.save_state()
    return ctx


def f058():
    ctx = _review_root(scratch("f058"))
    # The prior-round directory carries files, but every source is unreadable.
    prior = ctx.reports_dir / "round1_review"
    prior.mkdir(parents=True)
    for name in ("findings.json", "findings_extra.json"):
        (prior / name).write_text("{}", encoding="utf-8")
        (prior / name).chmod(0)
    # A stale prior_round/ left by an earlier materialization.
    sb = ctx.runs_dir / pp.rid_guided_review(2)
    (sb / "prior_round").mkdir(parents=True)
    (sb / "prior_round" / "stale.json").write_text('{"findings": []}', encoding="utf-8")
    try:
        rev = pp.materialize_review(ctx, 2)
    finally:
        for name in ("findings.json", "findings_extra.json"):
            (prior / name).chmod(0o600)
    check("F058 an all-unreadable prior round records the gap",
          rev.get("prior_round_gaps"), str(rev.get("prior_round_gaps"))[:200])
    check("F058 an all-unreadable prior round removes the stale prior_round/",
          not (sb / "prior_round").exists()
          and not (sb / "prior_round" / "stale.json").exists())
    check("F058 the stale tree is not recorded as this round's carry-over",
          "prior_round" not in (rev.get("inputs_manifest") or {}))


# ---------------------------------------------------------------------------
# F059 -- every repeated disposition group is examined
# ---------------------------------------------------------------------------
def f059():
    def group(text, n, base):
        return [{"id": f"{base}{i}", "disposition": text} for i in range(n)]
    rows = (group("OK - the checked item is inside its own recorded bar (alpha)", 30, "a")
            + group("OK - the checked item is inside its own recorded bar (beta)", 29, "b")
            + group("OK - the checked item is inside its own recorded bar (gamma)", 28, "c"))
    probs = pp.disposition_artifact_problems(rows)
    check("F059 a third boilerplate group is not skipped", len(probs) >= 3, str(probs)[:300])


# ---------------------------------------------------------------------------
# F062 -- a non-object postcheck record does not crash repair
# ---------------------------------------------------------------------------
def f062():
    ctx = SimpleNamespace(cfg={"artifact_policy": "fix"})
    rec = {"kind": "guided_review", "postcheck": ["x"], "repair_attempts": []}
    try:
        res = pp.repairable_artifact_failure(ctx, rec)
        ok = res == []
    except Exception as e:                                        # noqa: BLE001
        ok, res = False, f"{type(e).__name__}: {e}"
    check("F062 a non-object postcheck record is treated as absent", ok, str(res))


# ---------------------------------------------------------------------------
# F064 -- a one-byte PDF body is not a render
# ---------------------------------------------------------------------------
def f064():
    d = scratch("f064")
    f = d / "fake.pdf"
    f.write_bytes(b"%PDF-1.4\nx\n%%EOF\n")
    check("F064 a one-byte PDF body is rejected",
          pp._render_output_body_problem(f) != "" and
          pp._render_evidence_is_real(f) is False)
    good = d / "good.pdf"
    good.write_bytes(b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n")
    check("F064 a minimal structured PDF is still accepted",
          pp._render_output_body_problem(good) == ""
          and pp._render_evidence_is_real(good) is True)
    # A multi-megabyte run of digits must not make the object probe backtrack:
    # the earlier `\d+\s+\d+\s+obj` stalled this very fixture for 1800s.
    bulky = d / "bulky.pdf"
    bulky.write_bytes(b"%PDF-1.4\n" + b"0" * (5 * 1024 * 1024) + b"\n%%EOF\n")
    _t0 = time.monotonic()
    _got = pp._render_output_body_problem(bulky)
    _elapsed = time.monotonic() - _t0
    check("F064 a 5 MiB numeric body is classified without backtracking",
          _got == "" and _elapsed < 10, f"{_got!r} in {_elapsed:.2f}s")


# ---------------------------------------------------------------------------
# F070/F071 -- page-image matching and MCP byte budgets
# ---------------------------------------------------------------------------
def f070():
    d = scratch("f070")
    for name in ("Main-1.png", "Main-2.png", "main-1.png", "main-2.png", "main-3.png"):
        (d / name).write_bytes(b"x")
    got = pp._page_png_names(d, "Main")
    check("F070 page matching is case-sensitive and keeps only the named stem",
          got == ["Main-1.png", "Main-2.png"], str(got))


def f071():
    d = scratch("f071")
    server = d / "big.py"
    server.write_text(
        "import json, sys\n"
        "sys.stdin.readline()\n"
        "line = json.dumps({'jsonrpc':'2.0','id':1,'result':{}})\n"
        "print(line + ' ' + '\\u00e9' * 3000000)\n"
        "sys.stdout.flush()\n")
    rep = pp.mcp_stdio_tool_call({"command": sys.executable, "args": [str(server)]},
                                 "t", {}, timeout=20)
    check("F071 a multibyte MCP line over the byte budget is refused",
          rep.get("ok") is False and "exceeded" in str(rep.get("error")), str(rep)[:200])
    # The QUEUE cap is a byte budget too (F71/R01): a multi-line multibyte
    # payload could otherwise queue ~4x the documented 8 MiB. The pump is a
    # closure inside mcp_stdio_tool_call, so pin the byte accounting statically.
    src = (WS / "paper_pipeline_parts" / "p23_postchecks_mcp.py").read_text(encoding="utf-8")
    check("F071 the MCP queue budget is charged in BYTES",
          "queued_bytes[0] + len(raw)" in src
          and "queued_bytes[0] += len(raw)" in src
          and "queued_bytes[0] + len(line)" not in src,
          "queue accounting still uses characters")


# ---------------------------------------------------------------------------
# F069 -- freshness binds the copy's bytes
# ---------------------------------------------------------------------------
def f069():
    root = scratch("f069")
    base, rev, out = root / "non-revised", root / "revised", root / "REVISED"
    for x in (base, rev, out):
        x.mkdir()
    (base / "manuscript.tex").write_text("same")
    (rev / "manuscript.tex").write_text("same")
    recorded = out / "manuscript.tracking-original.tex"
    recorded.write_text("x")

    def dg(p):
        return hashlib.sha256(p.read_bytes()).hexdigest()

    entry = {"comparisons": [{
        "ok": True, "baseline": "original", "ext": ".tex",
        "base_rel": "manuscript.tex", "revised_rel": "manuscript.tex",
        "base_digest": dg(base / "manuscript.tex"),
        "cand_digest": dg(rev / "manuscript.tex"),
        "out": "REVISED/manuscript.tracking-original.tex",
        "out_sha256": dg(recorded)}], "skipped": []}
    ctx = SimpleNamespace(root=root)
    baselines = [("original", [(base, "", ())], "")]
    srcs = [(rev, "", ())]
    fresh = pp.tracking_entry_is_fresh(ctx, entry, baselines, srcs)
    recorded.write_bytes(b"")
    stale = pp.tracking_entry_is_fresh(ctx, entry, baselines, srcs)
    check("F069 a byte-identical tracked copy is fresh", fresh is True)
    check("F069 a zero-byte/truncated tracked copy is stale", stale is False)
    # F069/R07: the in-package logging fallback is a produced copy too; a
    # zero-byte sibling must invalidate the row.
    fb_persist = root / "tracking" / "r1_v1" / "original" / "manuscript.logging-original.tex"
    fb_persist.parent.mkdir(parents=True)
    fb_persist.write_text("fallback")
    in_pkg = rev / "manuscript.logging-original.tex"
    in_pkg.write_text("fresh fallback")
    fb_entry = {"comparisons": [{
        "ok": True, "baseline": "original", "ext": ".tex",
        "base_rel": "manuscript.tex", "revised_rel": "manuscript.tex",
        "base_digest": dg(base / "manuscript.tex"),
        "cand_digest": dg(rev / "manuscript.tex"),
        "fallback": "manuscript.logging-original.tex",
        "fallback_out": fb_persist.relative_to(root).as_posix(),
        "fallback_sha256": dg(fb_persist),
        "in_package": "revised/manuscript.tracking-original.tex",
        "in_package_fallback_sha256": dg(in_pkg)}], "skipped": []}
    check("F069 a matching in-package fallback stays fresh",
          pp.tracking_entry_is_fresh(ctx, fb_entry, baselines, srcs) is True)
    in_pkg.write_bytes(b"")
    check("F069 a zero-byte in-package fallback is stale",
          pp.tracking_entry_is_fresh(ctx, fb_entry, baselines, srcs) is False)


# ---------------------------------------------------------------------------
# F072/F073/F074 -- documentation paths
# ---------------------------------------------------------------------------
def f072():
    text = (WS / "README.md").read_text(encoding="utf-8")
    check("F072 README names p01_venues.py for the built-in fallback",
          "p01_venues.py" in text
          and "built-in fallback inside `paper_refine_pipeline.py`" not in text)


def f073():
    text = (WS / "venue_profiles" / "README.md").read_text(encoding="utf-8")
    check("F073 venue_profiles README names the real count_words.py path",
          "paper-skills/paper-review/scripts/count_words.py" in text)


def f074():
    text = (WS / ".paper_test" / "README.md").read_text(encoding="utf-8")
    check("F074 the test README names both REPAIR_PLAN deliverables",
          "revision_review/REPAIR_PLAN.json` and a readable "
          "`revision_review/REPAIR_PLAN.md" in text)


TESTS = [
    ("F001", f001), ("F002", f002), ("F003", f003), ("F004", f004), ("F005", f005),
    ("F006", f006), ("F007", f007), ("F008", f008), ("F009", f009), ("F010", f010),
    ("F012", f012), ("F013", f013), ("F014", f014), ("F018", f018), ("F019", f019),
    ("F020", f020), ("F023", f023), ("F024", f024), ("F025", f025), ("F026", f026),
    ("F028", f028), ("F029", f029), ("F030", f030), ("F031", f031), ("F032", f032), ("F033", f033),
    ("F034", f034), ("F036", f036), ("F041", f041), ("F047", f047), ("F051", f051),
    ("F052", f052), ("F057", f057), ("F058", f058), ("F059", f059), ("F060", f060),
    ("F062", f062),
    ("F064", f064), ("F067", f067), ("F068", f068), ("F069", f069), ("F070", f070),
    ("F071", f071), ("F072", f072), ("F073", f073), ("F074", f074),
]


def main() -> int:
    try:
        for _name, fn in TESTS:
            fn()
    finally:
        for p in TMP:
            shutil.rmtree(p, ignore_errors=True)
    if FAILS:
        print(f"\nFAIL {len(FAILS)} check(s) FAILED: " + ", ".join(FAILS))
        return 1
    print(f"\nOK {len(TESTS)} test group(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
