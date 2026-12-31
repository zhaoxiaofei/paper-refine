#!/usr/bin/env python3
"""Regression checks for the 2026-12-25 12:54 verified-findings wave 1.

Covers all 45 true positives kept by both verify-findings passes:
F01 F02 F03 F04 F05 F06 F09 F12 F13 F15 F16 F17 F19 F20 F21 F22 F23
F24 F25 F27 F29 F30 F32 F33 F34 F35 F36 F37 F38 F39 F42 F43 F44 F46
F47 F48 F49 F50 F51 F52 F53 F54 F56 F57 F59.

Run:  conda run -n paper-refine-test python .paper_test/test_fix_bugs_20261225_125403_verified.py
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import stat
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


def scratch(prefix="fb1225v_"):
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
        for p in sorted(d.rglob("*"), reverse=True):
            try:
                if p.is_symlink() or p.is_file():
                    os.chmod(p, 0o700)
                elif p.is_dir():
                    os.chmod(p, 0o700)
            except OSError:
                pass
        shutil.rmtree(d, ignore_errors=True)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


PP = load("fb1225v_pp", WS / "paper_refine_pipeline.py")
FMT = load("fb1225v_fmt", WS / "paper_docx_format.py")
EC = load("fb1225v_ec", WS / "paper-skills/paper-review/scripts/extract_citations.py")
EN = load("fb1225v_en", WS / "paper-skills/paper-review/scripts/extract_numbers.py")
EA = load("fb1225v_ea", WS / "paper-skills/paper-review/scripts/extract_acronyms.py")

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
CT = ('<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/'
      '2006/content-types"/>')
RELS = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
        'relationships"/>')


def make_docx(path, doc_xml='', styles_xml=None):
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


# =====================================================================
def test_f01():
    print("\n== F01: repair token pass runs after stale-derived removal ==")
    tmp = scratch("f01_")
    pre, rev = tmp / "pre", tmp / "rev"
    pre.mkdir(); rev.mkdir()
    name = "submit-x-mainText-0x111111111111"
    write(pre / f"{name}.docx", b"old doc bytes")
    write(pre / f"{name}.pdf", b"derived pdf")
    write(rev / f"{name}.docx", b"new edited bytes")
    write(rev / f"{name}.pdf", b"derived pdf")
    warns = []
    d = PP.reconcile_derived_outputs_after_token(rev, pre, warns)
    tok = PP.apply_revision_token_to_dir(rev)
    final = PP.revision_token_for_dir(rev)
    check("F01 stale derived output is removed before tokenizing",
          any(x.endswith(".pdf") for x in d.get("removed") or []), str(d))
    check("F01 the delivered package is token-consistent",
          tok.get("ok") and final.get("consistent") is True, str(final))
    src = (WS / "paper_pipeline_parts" / "p07_stage_quality_journal.py").read_text(
        encoding="utf-8")
    body = src[src.index("def postcheck_revision_repair("):]
    body = body[:body.index("\ndef ", 10)]
    i_postcheck = body.find("postcheck_revise(")
    i_tok = body.find("apply_revision_token_to_dir(")
    shared = (WS / "paper_pipeline_parts" / "p04_utils.py").read_text(encoding="utf-8")
    shared = shared[shared.index("def _format_fix_stage_package("):]
    shared = shared[:shared.index("\ndef ", 10)]
    i_rec = shared.find("_refresh_repair_package_for_validation(")
    i_validate = shared.find("_validate_package_for_format_fix(")
    check("F01 the postcheck reconciles before package validation and token application",
          0 <= i_rec < i_validate and 0 <= i_postcheck < i_tok,
          f"reconcile={i_rec} validate={i_validate} postcheck={i_postcheck} token={i_tok}")
    # R01: retained derived outputs (changed .pdf/.bbl) must be re-tokenized
    # AFTER the token pass as well; the pre-token reconcile only drops stale
    # derived files whose editable source changed.
    tmp2 = scratch("f01_retained_")
    sb2 = tmp2 / "runs" / "r1_a2r_repair"
    rev2, pre2 = sb2 / "revised", sb2 / "revised_prerepair"
    rev2.mkdir(parents=True); pre2.mkdir(parents=True)
    old2 = "0x222222222222"
    for d2, tex2, bib2, bbl2, pdf2 in (
            (pre2, "old source\n", "@article{x}\n", "old bbl\n", b"%PDF-OLD"),
            (rev2, "new source\n", "@article{x}\n", "new bbl\n", b"%PDF-NEW")):
        write(d2 / f"submit-x-supp-{old2}.tex", tex2)
        write(d2 / f"submit-x-supp-{old2}.bib", bib2)
        write(d2 / f"submit-x-supp-{old2}.bbl", bbl2)
        write(d2 / f"submit-x-supp-{old2}.pdf", pdf2)
    rec_r01 = {"id": "r1_a2r_repair", "kind": "revision_repair", "round": 1,
               "sandbox": "runs/r1_a2r_repair", "produces": "a2r",
               "last_duration": 1.0}
    parent_r01 = {"id": "r1_a2_revise", "kind": "revise", "round": 1,
                  "sandbox": "runs/r1_a2_revise", "produces": "a2"}
    ctx_r01 = SimpleNamespace(
        root=tmp2, sandbox_of=lambda r: tmp2 / r["sandbox"],
        run=lambda rid: parent_r01)
    patch_r01 = {
        "structured_output_problems": lambda c, r: [],
        "_revision_plan_rows": lambda s, **k: [],
        "revision_repair_result": lambda r, s, rows, res: {
            "status": "done", "error": "", "rows": 0},
        "_repair_style_protected_files": lambda s, r: [],
        "_remap_retokenized_paths": lambda *a, **k: None,
        "_retarget_repair_plan": lambda *a, **k: "",
        "_chain_index": lambda r: 1,
        "postcheck_revise": lambda c, check, **kw: (True, [], [], None),
    }
    old_r01 = {nm: getattr(PP, nm) for nm in patch_r01}
    for nm, val in patch_r01.items():
        setattr(PP, nm, val)
    try:
        ok_r01, errs_r01, _warns_r01, _ = PP.postcheck_revision_repair(
            ctx_r01, rec_r01)
    finally:
        for nm, val in old_r01.items():
            setattr(PP, nm, val)
    post_r01 = sb2 / PP.REPAIR_POST_DIR
    names_r01 = sorted(p.name for p in post_r01.iterdir()) if post_r01.is_dir() else []
    check("R01 retained derived outputs are re-tokenized after the token pass",
          ok_r01 and not errs_r01
          and not any(old2 in n for n in names_r01)
          and any(n.endswith(".pdf") for n in names_r01)
          and any(n.endswith(".bbl") for n in names_r01)
          and bool((rec_r01.get("derived_outputs_reconciled") or {}).get("renamed")),
          str((names_r01, errs_r01, rec_r01.get("derived_outputs_reconciled"))))

    # A changed fragment leaves its master's bytes untouched. The repair
    # postcheck must publish the fresh render instead of re-tokenizing a2's PDF.
    for d2, body in ((pre2, "Old text"), (post_r01, "Repaired text")):
        write(d2 / "submit-master.tex",
              "\\documentclass{article}\n\\begin{document}\n"
              "\\input{parts/section}\n\\end{document}\n")
        write(d2 / "parts" / "section.tex", "\\input leaf\n")
        write(d2 / "parts" / "leaf.tex", body + "\n")
        write(d2 / "submit-master.pdf", b"%PDF-old")
        write(d2 / "submit-main.docx", body + "\n")
        write(d2 / "submit-main.pdf", b"%PDF-old-word")
        write(d2 / "submit-artwork.pdf", b"%PDF-static")
        write(d2 / "submit-parallel.tex", "\\documentclass{article}\n\\begin{document}unchanged\\end{document}\n")
        write(d2 / "submit-parallel.docx", body + "\n")
        write(d2 / "submit-parallel.pdf", b"%PDF-tex-output")
    calls = []

    def compile_stub(directory, source, output, **kwargs):
        calls.append(source)
        check("the repair compiles the master from the repaired tree",
              (directory / "parts/leaf.tex").read_text() == "Repaired text\n")
        output.write_bytes(b"%PDF-fresh")
        return {"ok": True}

    def convert_stub(source, out_dir):
        calls.append(source.name)
        check("the repair renders the repaired DOCX", source.read_text() == "Repaired text\n")
        (out_dir / "submit-main.pdf").write_bytes(b"%PDF-fresh-word")
        return {"ok": True}

    old_compile, old_convert = PP.compile_latex_pdf, PP.convert_docx_to_pdf_persistent
    try:
        PP.compile_latex_pdf = compile_stub
        PP.convert_docx_to_pdf_persistent = convert_stub
        refreshed = PP.reconcile_derived_outputs_after_token(
            post_r01, pre2, [], rename_retained=False, rebuild_pdfs=True)
        check("the stale PDF of a transitively edited LaTeX source is rebuilt",
              refreshed["rebuilt"] == ["submit-main.pdf", "submit-master.pdf"]
              and not refreshed["errors"]
              and (post_r01 / "submit-master.pdf").read_bytes() == b"%PDF-fresh"
              and (pre2 / "submit-master.pdf").read_bytes() == b"%PDF-old"
              and (post_r01 / "submit-parallel.pdf").read_bytes() == b"%PDF-tex-output"
              and (post_r01 / "submit-artwork.pdf").read_bytes() == b"%PDF-static",
              str(refreshed))
        check("the edited DOCX keeps a fresh PDF in the repaired package",
              (post_r01 / "submit-main.pdf").read_bytes() == b"%PDF-fresh-word"
              and (pre2 / "submit-main.pdf").read_bytes() == b"%PDF-old-word")
        PP.reconcile_derived_outputs_after_token(
            post_r01, pre2, [], rename_retained=False, rebuild_pdfs=True)
        check("fresh renders are reused", calls == ["submit-main.docx", "submit-master.tex"],
              str(calls))
        write(post_r01 / "submit-master.pdf", b"%PDF-old")
        PP.compile_latex_pdf = lambda *a, **kw: {"ok": False, "error": "fixture build failed"}
        failed = PP.reconcile_derived_outputs_after_token(
            post_r01, pre2, [], rename_retained=False, rebuild_pdfs=True)
        check("an unsuccessful rebuild is reported without installing partial bytes",
              any("fixture build failed" in e for e in failed["errors"])
              and (post_r01 / "submit-master.pdf").read_bytes() == b"%PDF-old", str(failed))
    finally:
        PP.compile_latex_pdf = old_compile
        PP.convert_docx_to_pdf_persistent = old_convert


def test_f02():
    print("\n== F02: repaired candidate tiebreak inputs ==")
    tmp = scratch("f02_")
    sb = tmp / "runs" / "r1_a2r_repair"
    write(sb / PP.REPAIR_POST_DIR / PP.AUTHOR_TO_COMPLETE_README,
          "# Checklist\n\n| TODO item ID | importance | author_action | description |\n"
          "|---|---|---|---|\n| T-001 | major | CONFIRM/REJECT correction made by LLMs | one |\n| T-002 | minor | CONFIRM/REJECT correction made by LLMs | two |\n")
    runs = {
        "r1_a2r_repair": {"id": "r1_a2r_repair", "kind": "revision_repair",
                          "round": 1, "produces": "a2r", "sandbox": "runs/r1_a2r_repair",
                          "summary": {"rows_total": 1, "confirmed": 1, "rejected": 0}},
        "r1_a2_revise": {"id": "r1_a2_revise", "kind": "revise", "round": 1,
                         "produces": "a2", "sandbox": "runs/r1_a2_revise",
                         "summary": {"critical_remaining": 2, "writing_remaining": 7,
                                     "manual_items": 34}},
    }

    class C:
        cfg = {"author_to_complete": "readme"}
        root = tmp

        def round_get(self, r):
            return {}

        def run(self, rid):
            return runs.get(rid)

        def sandbox_of(self, rec):
            return tmp / rec["sandbox"]

    crit, writing, manual = PP.candidate_tiebreak_inputs(C(), 1, "a2r")
    check("F02 repaired candidate inherits pre-repair critical/writing counts",
          crit == 2 and writing == 7, f"{crit},{writing},{manual}")
    check("F02 repaired candidate counts its revised_postrepair README",
          manual == 2, str(manual))


def test_f03_f04_f05():
    print("\n== F03/F04/F05: template roles and supplementary front matter ==")
    supp = (WS / "venue_profiles/frontiers-in-immunology.official/word/"
            "Frontiers_Word_Templates/Supplementary_Material.docx")
    roles = FMT.template_style_roles(supp)
    check("F03 supplementary template keeps its own Heading-2 depth",
          roles.get("max_heading_level") == 2, str(roles))
    check("F05 supplementary template uses its own first-paragraph style as title",
          roles.get("title") == "SupplementaryMaterial"
          and roles.get("custom_first_style") is True, str(roles))
    check("F04 an umbrella heading is not an author line",
          FMT._looks_like_author_line("Supplementary Figures and Tables") is False
          and FMT._looks_like_author_line("Ann Author, Bob Author") is True)
    check("F04 a real author/affiliation line is not rejected for a section word",
          FMT._looks_like_author_line(
              "Ann Author, Department of Clinical Medicine, Tsinghua University")
          is True
          and FMT._looks_like_author_line(
              "Ann Author, Data Science Institute, Peking University") is True
          and FMT._looks_like_author_line(
              "Supplementary Data and Code") is False,
          "affiliation line rejected")
    xml = (f'<w:document {W}><w:body>'
           '<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr><w:r><w:t>A title</w:t></w:r></w:p>'
           '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
           '<w:r><w:t>Supplementary Figures and Tables</w:t></w:r></w:p>'
           '<w:p><w:r><w:t>Ann Author, Bob Author</w:t></w:r></w:p>'
           '</w:body></w:document>')
    r2 = {"title": "Title", "author": "AuthorList", "headings": {1: "Heading1"},
          "max_heading_level": 2}
    out, info = FMT._front_matter_styles(xml, r2, "")
    check("F04 a heading-styled umbrella heading is not restyled AuthorList",
          "Supplementary Figures and Tables" in out
          and 'w:val="AuthorList"' in out
          and FMT.text_of([p for p in FMT.paragraphs(out)
                           if "Supplementary Figures and Tables" in FMT.text_of(p[2])][0][2])
          and FMT._para_style_id([p for p in FMT.paragraphs(out)
                                  if "Supplementary Figures and Tables" in FMT.text_of(p[2])][0][2])
          == "Heading1", str(info))
    supp_xml = (f'<w:document {W}><w:body>'
                '<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr>'
                '<w:r><w:t>Supplementary Material</w:t></w:r></w:p>'
                '</w:body></w:document>')
    out2, info2 = FMT._front_matter_styles(supp_xml, roles, "")
    p0 = FMT.paragraphs(out2)[0][2]
    check("F05 the supplementary first paragraph keeps SupplementaryMaterial",
          FMT._para_style_id(p0) == "SupplementaryMaterial" and info2.get("title") is True,
          f"style={FMT._para_style_id(p0)} info={info2}")


def test_f06():
    print("\n== F06: repair-verify prompt requires row kind ==")
    tmp = scratch("f06_")
    prompt = PP.revision_verify_prompt(tmp, "r1_a2r_verify", 1, 1)
    check("F06 prompt requires an explicit kind field",
          '"kind": "unresolved"' in prompt and '"kind": "regression"' in prompt
          and "MUST carry `kind`" in prompt, prompt[:200])


def _stat(vid, digest="d" * 40):
    return {"n": 1, "expected_n": 1, "complete": True,
            "vs_original_complete": True, "vs_original_n": 1, "vs_original_expected": 1,
            "anti_regression_ok": True, "median": 0.0, "mean": 0.0, "iqr": 0.0,
            "digest": digest, "vs_original": 0.0, "vs_base": 0.0,
            "caption_note": "", "author_placeholders": 0}


def test_f09():
    print("\n== F09: post-repair panel trace names the pre-repair champion ==")
    stats = {"a2r": _stat("a2r"), "cr": _stat("cr")}
    sel, final = PP._select_post_repair_champion(
        SimpleNamespace(), 1, {"stats": stats, "issue_census": {}}, "a2r", "cr")
    trace = "\n".join(sel.get("trace") or [])
    check("F09 the pair panel trace does not call a2r the round's base A1_1",
          "A1_1" not in trace and "pre-repair champion" in trace, trace[:300])


def test_f12():
    print("\n== F12: selection trace uses the same base writing count as the report ==")
    old_rc, old_cti, old_rwr = (
        PP.round_candidate_ids_run, PP.candidate_tiebreak_inputs,
        PP.round_writing_remaining)

    def fake_cti(ctx, r, vid):
        return (PP.MISSING_TIEBREAK, PP.MISSING_TIEBREAK, PP.MISSING_TIEBREAK)

    PP.round_candidate_ids_run = lambda ctx, r: ["orig"]
    PP.candidate_tiebreak_inputs = fake_cti
    PP.round_writing_remaining = lambda ctx, r: 10
    try:
        agg = {"stats": {"orig": _stat("orig")}, "base_rep": None, "issue_census": {}}
        sel = PP.select_champion(SimpleNamespace(), 1, agg)
    finally:
        PP.round_candidate_ids_run, PP.candidate_tiebreak_inputs, \
            PP.round_writing_remaining = old_rc, old_cti, old_rwr
    trace = "\n".join(sel.get("trace") or [])
    rows = sel.get("ranking") or []
    check("F12 the base/original selection trace reports the finite writing count",
          rows and rows[0]["writing_remaining"] == 10
          and "writing_remaining=10 " in trace, trace[:300])


def _write_corpus(work: Path):
    corpus = work / "corpus"
    corpus.mkdir(parents=True)
    write(corpus / "mainText.txt",
          'Text cites (1) and (2–3).\n\nReferences\n'
          '[[FIELD: ADDIN ZOTERO_BIBL {"uncited":[],"date-parts":[[2024,3,4]]} '
          'CSL_BIBLIOGRAPHY]]1. Chen A. 2024. Title. doi:10.1/x\n'
          '2. Doe B. 2020. Another. BMC Biol. 2020.\n3. Roe C. 2019. Third.\n')
    write(corpus / "supp.txt",
          'Prose here mentions nothing bibliographic.\n\n'
          'Supplemental references\n'
          '[[FIELD: ADDIN ZOTERO_BIBL {"uncited":[]} CSL_BIBLIOGRAPHY]]'
          '1. Foo B. Title. BMC Biol 2020.\n2. Bar C. Tap study. TAP 2021.\n')


def _run_script(mod, script, work, out):
    old = sys.argv
    sys.argv = [script, "--work", str(work), "--out", str(out)]
    try:
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            mod.main()
    finally:
        sys.argv = old


def test_f13_f15_f16():
    print("\n== F13/F15/F16: Zotero markers, parenthetical citations, unheaded bibliography ==")
    tmp = scratch("cites_")
    work = tmp / "work"
    _write_corpus(work)
    out = tmp / "out"
    _run_script(EC, "extract_citations.py", work, out)
    m2 = (out / "artifacts" / "M2_citations.json").read_text(encoding="utf-8")
    data = json.loads(m2)
    refs = data.get("references") or data.get("ref_entries") or []
    callouts = data.get("callouts") or []
    check("F13 Zotero field JSON is not scanned as citations",
          not any("[2024" in str(c.get("raw")) for c in callouts)
          and not any(2024 in [r for r in (c.get("refs") or []) if isinstance(r, int)]
                      for c in callouts), str(callouts)[:300])
    check("F15 parenthetical numeric citations (1)/(2–3) are parsed",
          any(c.get("raw") == "(1)" and c.get("refs") == [1] for c in callouts)
          and any(c.get("raw") == "(2–3)" and c.get("refs") == [2, 3] for c in callouts),
          str(callouts)[:400])
    # R03: date-shaped parentheticals must not become numeric citations.
    dtmp = scratch("cites_dates_")
    dwork = dtmp / "work"
    dcorpus = dwork / "corpus"
    dcorpus.mkdir(parents=True)
    write(dcorpus / "mainText.txt",
          'Released on (2026-10), (2026-1), and (2026-10-13), but cites (1).\n\n'
          'References\n1. One A. 2020. First.\n2. Two B. 2021. Second.\n')
    dout = dtmp / "out"
    _run_script(EC, "extract_citations.py", dwork, dout)
    ddata = json.loads((dout / "artifacts" / "M2_citations.json").read_text(
        encoding="utf-8"))
    dcallouts = ddata.get("callouts") or []
    check("F15 date-shaped parentheses are not numeric citations",
          [c.get("raw") for c in dcallouts] == ["(1)"]
          and [c.get("refs") for c in dcallouts] == [[1]]
          and not EC.PAREN_NUM_CIT_RE.search("(2026-10-13)"),
          str(dcallouts)[:400])
    check("F13 reference entry 1 is numbered after stripping the field marker",
          any(str(r.get("num")) == "1" and "Chen" in str(r.get("text"))
              for r in refs) if refs else ("| 1 | mainText.txt | 4 | Chen" in
                                            (out / "artifacts" / "M2_citations.md").read_text(
                                                encoding="utf-8")),
          str(refs)[:300])
    # Acronyms / numbers skip the unheaded Zotero supplementary bibliography.
    _run_script(EA, "extract_acronyms.py", work, out)
    _run_script(EN, "extract_numbers.py", work, out)
    m1 = (out / "artifacts" / "M1_acronyms.md").read_text(encoding="utf-8")
    m4 = (out / "artifacts" / "M4_numbers.md").read_text(encoding="utf-8")
    check("F16 the unheaded Zotero bibliography is a skipped reference region",
          "supp.txt lines 4-6" in m1 and "supp.txt lines 4-6" in m4, m1[:400])
    check("F16 bibliography-only tokens (BMC/TAP) are not swept as prose acronyms",
          "| BMC " not in m1 and "| TAP " not in m1, m1[:600])
    check("F16 bibliography numbers are not swept as M4 prose metrics",
          "2020" not in m4 and "2021" not in m4, m4[:400])


def test_f17():
    print("\n== F17: submission archive carries README-DIRECTORY-STRUCTURE.md ==")
    tmp = scratch("f17_")
    dirp = tmp / "published"
    dirp.mkdir()
    write(dirp / "submit-main.docx", b"doc")
    write(dirp / PP.DIRECTORY_README_NAME, "directory manifest\n")
    res = PP.write_submission_zip(dirp, tmp / "submission.zip", ["submit-main.docx"])
    with zipfile.ZipFile(tmp / "submission.zip") as z:
        names = set(z.namelist())
    check("F17 the journal submission archive includes the directory README",
          res.get("ok") and PP.DIRECTORY_README_NAME in names, str(sorted(names)))


def test_f19():
    print("\n== F19: confirmed style-only repair files are not re-normalized ==")
    tmp = scratch("f19_")
    sb = tmp / "sb"
    write(sb / "revision_audit" / "REPAIR_PLAN.json", {"rows": [{
        "id": "RP-1", "file": "submit-main.docx", "location": "p0",
        "wrong": "Title", "correct": "Title", "operation": "style",
        "basis": "template requires it", "edit": "set the paragraph style",
        "evidence": "paragraph 0 uses Title"}]})
    write(sb / "revised" / "REPAIR_LEDGER.json", {"rows": [{
        "id": "RP-1", "verdict": "confirmed", "reason": "x",
        "before": "Title", "after": "Title"}]})
    rows = PP._revision_plan_rows(sb) or []
    protected = PP._repair_style_protected_files(sb, rows)
    check("F19 a confirmed style-only repair row protects its file",
          protected == ["submit-main.docx"], str(protected))
    dirp = tmp / "pkg"
    dirp.mkdir()
    make_docx(dirp / "submit-main.docx")
    before = (dirp / "submit-main.docx").read_bytes()
    rep = PP.normalize_formatting_in_dir(
        dirp, FMT.load_policy(None), "f19", skip_files=["submit-main.docx"])
    docs = rep.get("documents") or []
    after = (dirp / "submit-main.docx").read_bytes()
    check("F19 the normalizer skips a protected repaired document",
          docs and docs[0].get("skipped") and before == after, str(docs)[:300])


def test_f20_f21_f22():
    print("\n== F20/F21/F22: table width refusal, row-count index, same-offset edits ==")
    xml = (f'<w:document {W}><w:body><w:tbl><w:tblGrid>'
           '<w:gridCol w:w="1000"/><w:gridCol w:w="900"/></w:tblGrid>'
           '<w:tr><w:tc><w:tcPr><w:tcW w:w="1000" w:type="dxa"/></w:tcPr>'
           '<w:p><w:r><w:t>a</w:t></w:r></w:p></w:tc>'
           '<w:tc><w:tcPr><w:tcW w:w="900" w:type="dxa"/></w:tcPr>'
           '<w:p><w:r><w:t>b</w:t></w:r></w:p></w:tc></w:tr>'
           '<w:tr><w:tc><w:tcPr><w:tcW w:w="1000" w:type="dxa"/></w:tcPr>'
           '<w:p><w:r><w:t>c</w:t></w:r></w:p></w:tc>'
           '<w:tc><w:tcPr><w:tcW w:w="900" w:type="dxa"/></w:tcPr>'
           '<w:p><w:r><w:t>d</w:t></w:r></w:p></w:tc></w:tr>'
           '</w:tbl></w:body></w:document>')
    fixes = FMT.table_layout_fixes(xml, [{"rule": "FMT-TB5", "_table": 0,
                                          "_col": 0, "_need": 1646}])
    check("F20 an infeasible table-width row performs no partial mutation",
          fixes == [], str(fixes)[:200])
    idx = FMT.table_value_index([(
        "t.txt", "sample\tmutation\nS1\tA\nS2\tB\nS3\tC\nS4\tD\n")])
    check("F21 an all-text table is indexed with its data-row count",
          "4" in idx and "number of data rows" in str(idx.get("4")), str(idx))
    idxp = FMT.table_value_index([(
        "p.txt", "sample\tpct\nS1\t50%\nS2\t60%\nS3\t70%\n")])
    check("F21 a percentage-only table is indexed with its data-row count",
          "3" in idxp and "number of data rows" in str(idxp.get("3")), str(idxp))
    para = '<w:p><w:r><w:t>Correspondence:the the</w:t></w:r></w:p>'
    out, _applied = FMT.rewrite_text_spans(para, [(15, 15, " "), (15, 22, "the")])
    check("F22 rewrite_text_spans applies the same-offset insertion before replacement",
          "Correspondence: the" in FMT.text_of(out.split("<w:p>")[1] + "</w:p>"),
          FMT.text_of(out))
    expected = FMT._apply_recorded_text_edits(
        ["Correspondence:the the"], {0: [(15, 15, " "), (15, 22, "the")]})
    check("F22 fix verification reconstructs the same expected text",
          expected == ["Correspondence: the"], str(expected))


def test_f23_f24_f25_f27_f29_f30():
    print("\n== F23/F24/F25/F27/F29/F30: OOXML reader/edit edge cases ==")
    tmp = scratch("docx_edges_")
    src, tpl, out = tmp / "s.docx", tmp / "t.docx", tmp / "o.docx"
    styles_src = (f'<w:styles {W}><w:style w:type="paragraph" w:default="1" '
                  'w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
                  '<w:style w:type="paragraph" w:styleId="A&amp;B">'
                  '<w:name w:val="Custom A and B"/></w:style></w:styles>')
    doc_src = (f'<w:document {W}><w:body><w:p><w:pPr><w:pStyle w:val="A&amp;B"/>'
               '</w:pPr><w:r><w:t>Custom paragraph.</w:t></w:r></w:p>'
               '</w:body></w:document>')
    with zipfile.ZipFile(src, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("_rels/.rels", RELS)
        z.writestr("word/document.xml", doc_src)
        z.writestr("word/styles.xml", styles_src)
        z.writestr("word/_rels/document.xml.rels", RELS)
    with zipfile.ZipFile(tpl, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("_rels/.rels", RELS)
        z.writestr("word/document.xml",
                   f'<w:document {W}><w:body><w:p><w:r><w:t>Title</w:t></w:r></w:p>'
                   '</w:body></w:document>')
        z.writestr("word/styles.xml",
                   f'<w:styles {W}><w:style w:type="paragraph" w:styleId="Normal">'
                   '<w:name w:val="Normal"/></w:style></w:styles>')
        z.writestr("word/_rels/document.xml.rels", RELS)
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            res = FMT.apply_word_template(src, out, tpl)
        with zipfile.ZipFile(out) as z:
            sty_out = z.read("word/styles.xml").decode("utf-8", "replace")
        check("F23 an XML-escaped referenced style id keeps its style definition",
              res.get("ok") and "Custom A and B" in sty_out, str(res)[:300])
    except Exception as exc:                                      # noqa: BLE001
        check("F23 an XML-escaped referenced style id keeps its style definition",
              False, f"{type(exc).__name__}: {exc}")
    tab_para = ('<w:p><w:r><w:t>abc</w:t></w:r><w:r><w:tab/></w:r>'
                '<w:r><w:t>def</w:t></w:r></w:p>')
    check("F24 a text replacement spanning w:tab is refused",
          FMT._replace_text_in_para(tab_para, "abcdef", "XYZ") is None)
    p_it = '<w:p><w:r><w:rPr><w:i/></w:rPr><w:t>(Author One)</w:t></w:r></w:p>'
    p_ro = '<w:p><w:r><w:t>Author One</w:t></w:r></w:p>'
    paras = [(0, len(p_it), p_it), (len(p_it), len(p_it) + len(p_ro), p_ro)]
    rows, fixes = FMT.emphasis_consistency({}, paras)
    ev = rows[0]["evidence"] if rows else ""
    check("F25 a parenthetical label occurrence is counted once (1:1 tie)",
          "italic in 1 place(s)" in ev and "roman in 1" in ev, ev)
    check("F25 the tie resolves to roman (italic occurrence fixed, not roman)",
          bool(fixes) and fixes[0][0] == 0 and fixes[0][3] is False, str(fixes))
    check("F27 a commented-out page break is not a break-only paragraph",
          FMT._break_only_paragraph(
              '<w:p><!-- <w:br w:type="page"/> --><w:r><w:t></w:t></w:r></w:p>') is False)
    kw_xml = (f'<w:document {W}><w:body>'
              '<w:p><!-- <w:lastRenderedPageBreak/> --><w:r><w:t>Abstract</w:t></w:r></w:p>'
              '<w:p><w:r><w:t>Keywords: one; two</w:t></w:r></w:p>'
              '</w:body></w:document>')
    check("F27 commented lastRenderedPageBreak does not trigger FMT-T8g",
          FMT.front_matter_page_break_row(
              kw_xml, FMT.paragraphs(kw_xml), "d.docx") is None)
    check("F29 Supp. Figure is recognised as supplementary",
          FMT.display_order_rows(["Supp. Figure 3 shows x.", "Figure 1 shows y."],
                                 order_policy=True) == [])
    paras2 = [(0, 10, '<w:p><w:r><w:t>References</w:t></w:r></w:p>'),
              (10, 20, '<w:p><w:r><w:t>1\tSmith A. Title. Nature 2020;1:1-2.</w:t></w:r></w:p>'),
              (20, 30, '<w:p><w:r><w:t>2\tJones B. Title2. Nature 2021;2:3-4.</w:t></w:r></w:p>')]
    check("F30 tab-numbered bibliography entries are flagged as reference paragraphs",
          FMT._reference_para_flags(paras2) == [False, True, True],
          str(FMT._reference_para_flags(paras2)))


def test_f32_f33_f34_f35_f36_f37_f38_f39():
    print("\n== F32-F39: pipeline scans, state, guards, counts and verifier ==")
    # F32
    tmp = scratch("f32_")
    pkg = tmp / "pkg"
    (pkg / "work").mkdir(parents=True)
    write(pkg / "fig.png", b"png")
    write(pkg / "work" / "scratch.png", b"png")
    seen = {}
    old_flr = FMT.figure_label_rows
    FMT.figure_label_rows = lambda paths, terms: (seen.setdefault("paths", list(paths)) and [] or [])
    try:
        args = SimpleNamespace(paths=[str(pkg)], terms="", from_docx=[],
                               json=None, strict=False)
        with contextlib.redirect_stdout(io.StringIO()):
            FMT.cmd_scan_figures(args)
    finally:
        FMT.figure_label_rows = old_flr
    check("F32 scan-figures skips work/ images under a package directory",
          [Path(p).name for p in seen.get("paths") or []] == ["fig.png"],
          str(seen.get("paths")))
    # F33
    tmp33 = scratch("f33_")
    sb = tmp33 / "runs" / "r1_wstruct1"
    sb.mkdir(parents=True)
    (sb / "_pipeline_done.json").write_text("{}", encoding="utf-8")
    ctx = SimpleNamespace(sandbox_of=lambda rec: sb, save_state=lambda: None,
                          root=tmp33)
    rec = {"id": "r1_wstruct1", "kind": "rewrite", "status": "failed", "round": 1,
           "sandbox": "runs/r1_wstruct1"}
    old_bf, old_tf, old_fv = (PP.best_failed_trial, PP.tolerate_fail_of,
                              PP.freshness_vid)
    PP.best_failed_trial = lambda c, r: {"sandbox": str(sb), "outputs": 1,
                                         "fail_messages": 0, "record": {"id": "r1_wstruct1"}}
    PP.tolerate_fail_of = lambda c: True
    PP.freshness_vid = lambda r: ""
    crashed = None
    try:
        out = PP.use_best_failed_trial(ctx, rec)
    except Exception as exc:                                      # noqa: BLE001
        crashed = exc
        out = None
    finally:
        PP.best_failed_trial, PP.tolerate_fail_of, PP.freshness_vid = old_bf, old_tf, old_fv
    check("F33 failed same-sandbox promotion returns False, never UnboundLocalError",
          crashed is None and out is False, repr(crashed))
    # F34
    check("F34 gzip omission notes are recognised as omissions",
          PP._judge_view_omission(["gzip payload is unreadable (bad); the file is omitted "
                                   "from the judge view"])
          and PP._judge_view_omission([".gz payload wraps a non-text member (.bin); it has no "
                                       "anonymizing transform and is omitted from the judge view"]))
    # F35
    tmp35 = scratch("f35_")
    rsb = tmp35 / "runs" / "r1_a2r_repair"
    (rsb / "revised").mkdir(parents=True)
    write(rsb / "revised" / "x.md", "x")
    rec35 = {"id": "r1_a2r_repair", "kind": "revision_repair", "round": 1,
             "sandbox": "runs/r1_a2r_repair", "produces": "a2r", "last_duration": 1.0}
    parent35 = {"id": "r1_a2_revise", "kind": "revise", "round": 1,
                "sandbox": "runs/r1_a2_revise", "produces": "a2",
                "captions": {"same": 1}, "document_set": {"same": 2}}
    ctx35 = SimpleNamespace(
        root=tmp35, sandbox_of=lambda r: tmp35 / r["sandbox"],
        run=lambda rid: parent35 if "revise" in str(rid) else None)
    old = {}
    for nm, val in (("structured_output_problems", lambda c, r: []),
                    ("_revision_plan_rows", lambda s, **k: [{"id": "RP-1", "file": "x.md"}]),
                    ("revision_repair_result", lambda r, s, rows, res: {"status": "done",
                                                                         "error": "", "rows": 1}),
                    ("drop_inherited_tracking_copies", lambda d: None),
                    ("apply_revision_token_to_dir", lambda d: {"ok": True, "token": "0xabc"}),
                    ("revision_token_for_dir", lambda d: {"consistent": True, "token": "0xabc"}),
                    ("_remap_retokenized_paths", lambda *a, **k: None),
                    ("_retarget_repair_plan", lambda *a, **k: ""),
                    ("_chain_index", lambda r: 1)):
        old[nm] = getattr(PP, nm)
        setattr(PP, nm, val)
    captured = {}
    old_post = PP.postcheck_revise

    def fake_post(c, check, **kw):
        captured["produces"] = check.get("produces")
        check["captions"] = parent35["captions"]
        check["document_set"] = parent35["document_set"]
        return True, [], [], None

    PP.postcheck_revise = fake_post
    try:
        ok35, errs35, warns35, _ = PP.postcheck_revision_repair(ctx35, rec35)
    finally:
        PP.postcheck_revise = old_post
        for nm, val in old.items():
            setattr(PP, nm, val)
    check("F35 the repair postcheck scans the repaired candidate (produces)",
          captured.get("produces") == "a2r", str(captured))
    check("F35 unchanged computed evidence is copied onto the repair record",
          rec35.get("captions") == {"same": 1}
          and rec35.get("document_set") == {"same": 2}, str(rec35))
    # F36
    n_mg = PP._content_unit_numbers({"norm": "55 mg"})
    n_ml = PP._content_unit_numbers({"norm": "55 ml"})
    n_one = PP._content_unit_numbers({"norm": "5 mg"})
    n_two = PP._content_unit_numbers({"norm": "5 mg and 5 mg"})
    check("F36 unit changes and duplicate-number loss are not equal multisets",
          n_mg != n_ml and n_one != n_two and n_mg[("55", "mg")] == 1,
          f"{n_mg} {n_ml} {n_one} {n_two}")
    # F37
    tmp37 = scratch("f37_")
    sb37 = tmp37 / "sb"
    (sb37 / "guided_review").mkdir(parents=True)
    write(sb37 / "guided_review" / "findings.json", {})
    guard = PP.snapshot_repair_guard(sb37, {"kind": "guided_review"})
    outside = tmp37 / "outside.txt"
    write(outside, "x")
    os.symlink(str(outside), str(sb37 / "new_link"))
    probs = PP.repair_guard_problems(sb37, guard, {"kind": "guided_review"})
    check("F37 a newly created symlink outside the repair scope is detected",
          any("CREATED the symlink new_link" in p for p in probs), str(probs)[:400])
    # F38
    src7 = (WS / "paper_pipeline_parts/p07_stage_quality_journal.py").read_text(
        encoding="utf-8")
    body7 = src7[src7.index("def postcheck_review("):]
    body7 = body7[:body7.index("\ndef ", 10)]
    check("F38 postcheck_review uses the per-round split predicate",
          "review_split_for_round(ctx, _round)" in body7
          and "review_split_of(ctx)" not in body7
          and "review_split_for_round(ctx, _round_no)" in body7,
          body7[:200])
    # F39
    check("F39 boolean state counters are rejected as malformed",
          PP._state_counter({"attempts_done": True}, "attempts_done") == 0
          and PP.attempt_number({"attempts_done": True}) == 1
          and PP.next_attempt_number({"attempts_done": True}) == 1)


def test_f42_f43():
    print("\n== F42/F43: non-list comparisons and unusable newer sheets ==")
    old_valid = {"id": "j_old", "kind": "judge", "status": "done", "target_id": "a",
                 "judge_index": 1, "finished": "2026-01-01", "label_map": {"b": "b"},
                 "scores": {"comparisons": [{"opponent_label": "b", "score": 1,
                                             "basis": "x", "resolved": [],
                                             "introduced": []}]}}
    new_bad = {"id": "j_new", "kind": "judge", "status": "done", "target_id": "a",
               "judge_index": 1, "finished": "2026-01-02", "label_map": {"b": "b"},
               "scores": {"comparisons": [{"opponent_label": "bogus", "score": 0}]}}
    new_scalar = {"id": "j_scalar", "kind": "judge", "status": "done", "target_id": "a",
                  "judge_index": 1, "finished": "2026-01-03", "label_map": {"b": "b"},
                  "scores": {"comparisons": 5}}

    class C:
        cfg = {}
        root = Path("/tmp")
        state = {}

        def __init__(self, recs):
            self._recs = recs

        def runs(self, **kw):
            return list(self._recs)

        def round_rec(self, r):
            return {"field": ["a", "b"]}

    old = {}
    for nm, val in (("vs_original_rule_of", lambda c: "off"),
                    ("round_judges", lambda c, r: 1),
                    ("judge_selection", lambda c, r: []),
                    ("recorded_version_digest", lambda c, r, v: v),
                    ("caption_info_for", lambda c, r, v: None),
                    ("placeholder_info_for", lambda c, r, v: {"count": 0, "files": []})):
        old[nm] = getattr(PP, nm)
        setattr(PP, nm, val)
    try:
        agg = PP.aggregate_round(C([old_valid, new_bad]), 1, ["a", "b"])
        check("F42 an unusable newer sheet does not supersede a valid older one",
              agg["diagnostics"]["sheets_used"] == 1
              and agg["diagnostics"].get("unusable_newer_sheets"),
              str(agg["diagnostics"])[:300])
        agg2 = PP.aggregate_round(C([old_valid, new_bad, new_scalar]), 1, ["a", "b"])
        check("F42 a scalar comparisons value does not crash or supersede",
              agg2["diagnostics"]["sheets_used"] == 1, str(agg2["diagnostics"])[:300])
        ops = PP.round_judge_opinions(C([old_valid, new_bad]), 1, field=["a", "b"])
        ops2 = PP.round_judge_opinions(C([old_valid, new_bad, new_scalar]), 1,
                                       field=["a", "b"])
        check("F43 judge-conflict opinions survive scalar comparisons and keep the valid sheet",
              len(ops) == 1 and len(ops2) == 1, f"ops={len(ops)} ops2={len(ops2)}")
    finally:
        for nm, val in old.items():
            setattr(PP, nm, val)


def test_f44():
    print("\n== F44: TOML env subtable with multi-line strings ==")
    tmp = scratch("f44_")
    cfg = tmp / "config.toml"
    write(cfg, '[mcp_servers.srv]\ncommand = "cmd"\n[mcp_servers.srv.env]\n'
               "NOTE = '''\n[not a table]\n'''\nB = \"two\"\n")
    old = PP.codex_config_path
    PP.codex_config_path = lambda: cfg
    try:
        spec = PP.mcp_server_spec("srv")
    finally:
        PP.codex_config_path = old
    check("F44 the env subtable keeps keys after a multi-line string",
          spec.get("env") == {"NOTE": "[not a table]\n", "B": "two"}, str(spec))


def test_f46():
    print("\n== F46: LaTeX include cycle files are not all skipped ==")
    tmp = scratch("f46_")
    src = tmp / "tex"
    src.mkdir()
    write(src / "a.tex",
          "\\begin{document}\n\\begin{abstract}\nAbstract words here.\n\\end{abstract}\n"
          "\\section{Introduction}\nProse words here in main.\n\\input{b}\n\\end{document}\n")
    write(src / "b.tex",
          "\\section{Introduction}\nMore prose words here in b.\n\\input{a}\n")
    res = PP.scan_lengths_in_sources([(src, "", ())], profile=None)
    check("F46 both files of an include cycle are scanned, not silently skipped",
          {"a.tex", "b.tex"} <= set(res.get("documents") or []),
          f"documents={res.get('documents')} skipped={res.get('skipped')}")


def test_f47():
    print("\n== F47: one open-item count authority and mismatch warnings ==")
    tmp = scratch("f47_")
    root = tmp / "root"
    root.mkdir()
    write(root / PP.FINAL_CLEAN_STEPS_NAME,
          "# Open items\n\nOpen item(s): 3\nClassified TODO row(s): 1\n")
    readme = root / "readme.md"
    write(readme,
          "# Checklist\n\n| TODO item ID | importance | author_action | description |\n"
          "|---|---|---|---|\n| T-001 | major | CONFIRM/REJECT correction made by LLMs | one |\n"
          "| T-002 | minor | CONFIRM/REJECT correction made by LLMs | two |\n")
    PP.write_final_manual_csv(SimpleNamespace(root=root), readme, {})
    steps = (root / PP.FINAL_CLEAN_STEPS_NAME).read_text(encoding="utf-8")
    check("F47 write_final_manual_csv does not overwrite Open item(s) with row count",
          "Open item(s): 3" in steps and "Classified TODO row(s): 2" in steps, steps[:300])
    oi = {"run": "r1", "kind": "revise", "statuses": {},
          "items": [{"id": "F-1"}], "discarded": [], "manual_steps_items": 1,
          "manual_steps_text": "# Checklist\n\n| TODO item ID | importance | author_action | description |\n"
          "|---|---|---|---|\n| T-001 | major | CONFIRM/REJECT correction made by LLMs | one |\n"
          "| T-002 | minor | CONFIRM/REJECT correction made by LLMs | two |\n"}
    root2 = tmp / "root2"
    root2.mkdir()
    PP.write_open_items_sibling(SimpleNamespace(root=root2), oi, {})
    steps2 = (root2 / PP.FINAL_CLEAN_STEPS_NAME).read_text(encoding="utf-8")
    check("F47 the header keeps 1 open item while naming the extra classified row",
          "Open item(s): 1" in steps2
          and "1 classified TODO row(s) have no matching open ledger item" in steps2,
          steps2[:400])


def test_f48():
    print("\n== F48: PKG-12 LaTeX caption rule is scoped to its own table ==")
    tmp = scratch("f48_")
    cap = ("\\caption{Small p and an interval entirely below 0 mark a significant "
           "difference.}")
    unrelated = "\\caption{Unrelated annotations.}"
    good_rows = ("Method & label & n & p & r & CI \\\\\n"
                 "G1 & L & 10 & 0.9 & 1 & [-0.2, 0.5] \\\\\n")
    bad_rows = ("Method & label & n & p & r & CI \\\\\n"
                "G1 & L & 10 & 0.03 & 1 & [-0.2, 0.5] \\\\\n")
    tex = (f"\\begin{{table}}{cap}\\begin{{tabular}}{{llrrrr}}\n{good_rows}"
           "\\end{tabular}\\end{table}\n"
           f"\\begin{{table}}{unrelated}\\begin{{tabular}}{{llrrrr}}\n{bad_rows}"
           "\\end{tabular}\\end{table}\n")
    d = tmp / "a"
    d.mkdir()
    write(d / "doc.tex", tex)
    rows = PP.scan_mcb_rule_conflicts(d)
    check("F48 a contradictory row in an unrelated table is not reported",
          rows == [], str(rows)[:400])
    tex2 = (f"\\begin{{table}}{unrelated}\\begin{{tabular}}{{llrrrr}}\n{good_rows}"
            "\\end{tabular}\\end{table}\n"
            f"\\begin{{table}}{cap}\\begin{{tabular}}{{llrrrr}}\n{bad_rows}"
            "\\end{tabular}\\end{table}\n")
    d2 = tmp / "b"
    d2.mkdir()
    write(d2 / "doc.tex", tex2)
    rows2 = [r for r in PP.scan_mcb_rule_conflicts(d2)
             if r.get("rule") == "PKG-12" and not r.get("gap")]
    check("F48 the caption's own table is still checked",
          len(rows2) == 1, str(rows2)[:400])


def test_f49():
    print("\n== F49: add_venue_prompt does not leak a temporary directory ==")
    before = set(Path(tempfile.gettempdir()).glob("paper-add-venue-prompt-*"))
    prompt = PP.add_venue_prompt("demo", Path("/tmp/demo-store"),
                                 want_download=False, execution_profile="medium")
    after = set(Path(tempfile.gettempdir()).glob("paper-add-venue-prompt-*"))
    check("F49 medium-profile prompt leaves no temp directory behind",
          after == before and "EXECUTION PROFILE: medium" in prompt,
          f"before={len(before)} after={len(after)}")


def test_f50_f51():
    print("\n== F50/F51: test-env script verification and resolved prefix guard ==")
    script = (WS / "scripts/create-test-env.sh").read_text(encoding="utf-8")
    check("F50 create-test-env verification is passed as a file, not stdin heredoc",
          "_VERIFY_SCRIPT" in script and 'env_python "${_VERIFY_SCRIPT}"' in script
          and "env_python - <<'PYVERIFY'" not in script)
    check("F51 the base/root guard resolves symlinks and .. before the basename test",
          'realpath -m -- "${ENV_PREFIX}"' in script
          and 'basename -- "${_prefix_policy_target}"' in script)
    tmp = scratch("f51_")
    base = tmp / "base"
    base.mkdir()
    link = tmp / "envs" / "base"      # name is deliberately NOT base
    link.parent.mkdir()
    os.symlink(str(base), str(link))
    fake_conda = tmp / "conda"
    log = tmp / "conda.log"
    write(fake_conda,
          "#!/usr/bin/env bash\n"
          f'echo "$@" >> "{log}"\n'
          'if [ "$1 $2" = "env list" ]; then echo \'{"envs":[]}\'; exit 0; fi\n'
          'if [ "$1 $2" = "info --base" ]; then echo "' + str(tmp) + '"; exit 0; fi\n'
          'exit 1\n')
    fake_conda.chmod(0o755)
    env = dict(os.environ, CONDA_EXE=str(fake_conda),
               PAPER_REFINE_TEST_PREFIX=str(link))
    proc = subprocess.run(["bash", str(WS / "scripts/create-test-env.sh"), "--recreate"],
                          env=env, capture_output=True, text=True, timeout=60)
    calls = log.read_text(encoding="utf-8") if log.is_file() else ""
    check("F51 a symlinked prefix resolving to base is refused before removal",
          proc.returncode == 2 and "env remove" not in calls,
          f"rc={proc.returncode} calls={calls!r}")


def _installer_repo(tmp: Path) -> Path:
    repo = tmp / "repo"
    repo.mkdir()
    shutil.copy2(WS / "install_agent_tooling.sh", repo / "install_agent_tooling.sh")
    for name in ("paper-review", "paper-revise"):
        write(repo / "paper-skills" / name / "SKILL.md",
              f"---\nname: {name}\ndescription: {name} skill\n---\n# {name}\n")
    for tool in ("mcp-docx-converter", "mcp-docx-compare"):
        write(repo / tool / "index.js", f"// {tool}\n")
        write(repo / tool / "package.json", json.dumps({"name": tool}))
    p = write(repo / "docx2pdf.sh", "#!/bin/sh\n"); p.chmod(0o755)
    p = write(repo / "docxcompare.sh", "#!/bin/sh\n"); p.chmod(0o755)
    return repo


def test_f52_f53_f54():
    print("\n== F52/F53/F54: installer migration scope, disabled codex home, restore path ==")
    tmp = scratch("installer_")
    repo = _installer_repo(tmp)
    bindir = tmp / "bin"
    p = write(bindir / "npm", "#!/bin/sh\nexit 0\n"); p.chmod(0o755)
    base_env = dict(os.environ, HOME=str(tmp / "home"),
                    MCP_TOOLS_DIR=str(tmp / "tools"),
                    DSH_HOME=str(tmp / "dsh"),
                    INSTALL_CODEX="0", INSTALL_DSH="1",
                    PATH=f"{bindir}:{os.environ.get('PATH','')}")
    # F52: legacy migration leaves operator-created prefix-sharing dirs alone.
    codex = tmp / "codex52"
    (codex / "mcp-tools" / "mcp-docx-compare").mkdir(parents=True)
    (codex / "mcp-tools" / "mcp-docx-compare-notes").mkdir(parents=True)
    (codex / "mcp-tools" / "mcp-docx-compare-2026-1122-abcdef1").mkdir(parents=True)
    env52 = dict(base_env, CODEX_HOME=str(codex))
    p52 = subprocess.run(["bash", str(repo / "install_agent_tooling.sh")],
                         env=env52, capture_output=True, text=True, timeout=180)
    kept_notes = (codex / "mcp-tools" / "mcp-docx-compare-notes").is_dir()
    moved_base = any((tmp / "tools" / ".legacy").rglob("mcp-docx-compare"))
    check("F52 installer moves its own legacy trees but not operator directories",
          p52.returncode == 0 and kept_notes and moved_base,
          f"rc={p52.returncode} notes={kept_notes} moved={moved_base} "
          f"{(p52.stdout + p52.stderr)[-200:]}")
    # F53: codex disabled with an unwritable CODEX_HOME path still succeeds.
    tmp53 = scratch("installer53_")
    repo53 = _installer_repo(tmp53)
    blocker = tmp53 / "blocker"
    write(blocker, "not a directory")
    bindir53 = tmp53 / "bin"
    p = write(bindir53 / "npm", "#!/bin/sh\nexit 0\n"); p.chmod(0o755)
    env53 = dict(os.environ, HOME=str(tmp53 / "home"),
                 MCP_TOOLS_DIR=str(tmp53 / "tools"), DSH_HOME=str(tmp53 / "dsh"),
                 CODEX_HOME=str(blocker / ".codex"),
                 INSTALL_CODEX="0", INSTALL_DSH="1",
                 PATH=f"{bindir53}:{os.environ.get('PATH','')}")
    p53 = subprocess.run(["bash", str(repo53 / "install_agent_tooling.sh")],
                         env=env53, capture_output=True, text=True, timeout=180)
    check("F53 a disabled codex half does not create/require CODEX_HOME",
          p53.returncode == 0, (p53.stdout + p53.stderr)[-300:])
    # F54: a failed codex skills switch-in restores the previous copy.
    tmp54 = scratch("installer54_")
    repo54 = _installer_repo(tmp54)
    bindir54 = tmp54 / "bin"
    p = write(bindir54 / "npm", "#!/bin/sh\nexit 0\n"); p.chmod(0o755)
    state = tmp54 / "codex-state.json"
    write(state, [])
    write(bindir54 / "codex",
          "#!/usr/bin/env python3\nimport json, os, sys\n"
          "args = sys.argv[1:]\n"
          f"p = {str(state)!r}\n"
          "try:\n    data = json.load(open(p))\nexcept Exception:\n    data = []\n"
          "if args[:2] == ['mcp', 'list']:\n    print(json.dumps(data)); sys.exit(0)\n"
          "if args[:2] == ['mcp', 'add']:\n"
          "    name, cmd, script = args[2], args[4], args[5]\n"
          "    data = [x for x in data if x.get('name') != name]\n"
          "    data.append({'name': name, 'enabled': True, 'transport': "
          "{'command': cmd, 'args': [script]}})\n"
          "    json.dump(data, open(p, 'w')); sys.exit(0)\n"
          "if args[:2] == ['mcp', 'remove']:\n"
          "    name = args[2]; data = [x for x in data if x.get('name') != name]\n"
          "    json.dump(data, open(p, 'w')); sys.exit(0)\n"
          "sys.exit(0)\n")
    (bindir54 / "codex").chmod(0o755)
    env54 = dict(os.environ, HOME=str(tmp54 / "home"),
                 MCP_TOOLS_DIR=str(tmp54 / "tools"), DSH_HOME=str(tmp54 / "dsh"),
                 CODEX_HOME=str(tmp54 / "codex"),
                 INSTALL_CODEX="1", INSTALL_DSH="0",
                 PATH=f"{bindir54}:{os.environ.get('PATH','')}")
    first = subprocess.run(["bash", str(repo54 / "install_agent_tooling.sh")],
                           env=env54, capture_output=True, text=True, timeout=180)
    check("F54 fixture install succeeds", first.returncode == 0,
          (first.stdout + first.stderr)[-300:])
    mv_wrapper = bindir54 / "mv"
    write(mv_wrapper,
          "#!/usr/bin/python3\nimport os, sys\nargs = sys.argv[1:]\n"
          "real = args[1:] if args and args[0] == '--' else args\n"
          "src, dst = (real + ['', ''])[:2]\n"
          "if '.paper-skills-stage.' in src and '/paper-skills-' in dst:\n"
          "    print('injected skill switch-in failure', file=sys.stderr); sys.exit(1)\n"
          "os.execv('/bin/mv', ['/bin/mv'] + args)\n")
    mv_wrapper.chmod(0o755)
    second = subprocess.run(["bash", str(repo54 / "install_agent_tooling.sh")],
                            env=env54, capture_output=True, text=True, timeout=180)
    skills_dir = tmp54 / "codex" / "skills"
    live = sorted(p for p in skills_dir.glob("paper-skills-*")
                  if not p.name.startswith(".paper-skills-stage"))
    check("F54 a failed skills switch-in restores the previous live copy",
          second.returncode != 0 and bool(live), 
          f"rc={second.returncode} live={[p.name for p in live]} "
          f"{(second.stdout + second.stderr)[-200:]}")


def test_f56_f57_f59():
    print("\n== F56/F57/F59: converter path, dsh profile, URL fragment ==")
    js = (WS / "mcp-docx-converter" / "index.js").read_text(encoding="utf-8")
    check("F56 converter derives finalPdf from the real input path",
          "const realInput = realOrResolved(abs);" in js
          and "let finalPdf = realInput.replace" in js)
    proc = subprocess.run(["node", "--check", str(WS / "mcp-docx-converter/index.js")],
                          capture_output=True, text=True)
    check("F56 converter index.js is syntactically valid", proc.returncode == 0,
          proc.stderr[-200:])
    import paper_dsh_runtime as DSH
    tmp = scratch("f57_")
    home = tmp / "dshhome"
    home.mkdir()
    old = os.environ.get("DSH_HOME")
    os.environ["DSH_HOME"] = str(home)
    try:
        got = DSH.prepare_dsh_home("qwen")
    finally:
        if old is None:
            os.environ.pop("DSH_HOME", None)
        else:
            os.environ["DSH_HOME"] = old
    check("F57 a writable home without profiles/headless is reported missing",
          got == (got[0], got[1], got[2]) and got[0] == ""
          and "headless profile" in str(got[1]), str(got))
    import paper_qwen_agent as QA
    import paper_dots_agent as DA
    qcfg = {"base_url": "http://h/v1#frag", "api_key": "k", "model": "m"}
    qcfg2 = {"base_url": "http://h/v1?x=1#frag", "api_key": "k", "model": "m"}
    check("F59 Qwen claude_env strips /v1 before a #fragment",
          QA.claude_env(qcfg)["ANTHROPIC_BASE_URL"] == "http://h#frag"
          and QA.claude_env(qcfg2)["ANTHROPIC_BASE_URL"] == "http://h?x=1#frag",
          QA.claude_env(qcfg)["ANTHROPIC_BASE_URL"])
    check("F59 Dots claude_env strips /v1 before a #fragment",
          DA.claude_env(qcfg)["ANTHROPIC_BASE_URL"] == "http://h#frag"
          and DA.claude_env(qcfg2)["ANTHROPIC_BASE_URL"] == "http://h?x=1#frag",
          DA.claude_env(qcfg)["ANTHROPIC_BASE_URL"])


def main():
    tests = [
        test_f01, test_f02, test_f03_f04_f05, test_f06, test_f09, test_f12,
        test_f13_f15_f16, test_f17, test_f19, test_f20_f21_f22,
        test_f23_f24_f25_f27_f29_f30, test_f32_f33_f34_f35_f36_f37_f38_f39,
        test_f42_f43, test_f44, test_f46, test_f47, test_f48, test_f49,
        test_f50_f51, test_f52_f53_f54, test_f56_f57_f59,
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
