#!/usr/bin/env python3
"""Regression checks for the 2026-12-29 01:38 fix-bugs wave 1 (29 findings).

Every check names the verified candidate it pins (F01..F46). The candidates
came from `debug_runs/20261229-013800/02_verify_findings/verified_findings/`;
each was re-validated on this tree before its patch.

Run:  python3 -B .paper_test/test_fix_bugs_20261229_013800_wave1.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest import mock
import xml.etree.ElementTree as ET
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
FAILS, TMPDIRS = [], []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix="fb1229_"):
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = load("fb1229_pp", WS / "paper_refine_pipeline.py")
fmt = load("fb1229_fmt", WS / "paper_docx_format.py")
cc = load("fb1229_cc", WS / "paper-skills/paper-review/scripts/convert_corpus.py")
prefix = load("fb1229_prefix", WS / "paper_docx_format_parts/ooxml_prefix.py")
xe = load("fb1229_xe", WS / "paper-skills/paper-revise/scripts/xfa_edit.py")
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def test_f01_f02_f03_ooxml():
    print("\n== F01/F02/F03: OOXML canonicalizer scopes, CDATA and fallback ==")
    nested = (f'<p:document xmlns:p="{W}"><q:body xmlns:q="{W}" '
              f'xmlns:p="urn:other"><q:p q:a="1"/></q:body></p:document>')
    out = prefix.canonicalize_ooxml_prefixes(nested)
    before = [(e.tag, sorted(e.attrib.items())) for e in ET.fromstring(nested).iter()]
    after = [(e.tag, sorted(e.attrib.items())) for e in ET.fromstring(out).iter()]
    check("F01 nested prefix rebinding preserves every element/attribute namespace",
          before == after, f"{out} / {after}")
    cdata = (f'<a:document xmlns:a="{W}"><a:body><a:p><a:r><a:t>'
             f'<![CDATA[<a:literal> and a:x]]></a:t></a:r></a:p></a:body></a:document>')
    out = prefix.canonicalize_ooxml_prefixes(cdata)
    check("F02 CDATA tag-like text is preserved byte-for-byte",
          "<![CDATA[<a:literal> and a:x]]>" in out, out)
    canon = f'<w:document xmlns:w="{W}"><w:body><w:p author="X" initials="Y" date="2020"/></w:body></w:document>'
    fb = cc._fallback_word_prefix_xml(canon, qualify_word_attrs=True)
    check("F03 fallback qualifies unqualified Word attributes on canonical w: parts",
          'w:author="X"' in fb and 'w:initials="Y"' in fb and 'w:date="2020"' in fb,
          fb)
    check("F03 fallback matches the shared canonicalizer on a scoped case",
          cc._fallback_word_prefix_xml(nested)
          == prefix.canonicalize_ooxml_prefixes(nested))


def test_f04_f05_xfa():
    print("\n== F04/F05: XFA packet summary and parser depth ==")
    def pdf(objects):
        out = bytearray(b"%PDF-1.4\n"); offs = {}
        for num, body in objects:
            offs.setdefault(num, len(out))
            out += f"{num} 0 obj\n".encode() + body + b"\nendobj\n"
        xref = len(out); mx = max(n for n, _ in objects)
        out += f"xref\n0 {mx+1}\n".encode() + b"0000000000 65535 f \n"
        for n in range(1, mx + 1):
            out += f"{offs.get(n, 0):010d} 00000 n \n".encode()
        out += (f"trailer\n<< /Size {mx+1} /Root 1 0 R >>\nstartxref\n{xref}\n"
                f"%%EOF\n").encode()
        return bytes(out)
    def ds(a):
        x = (f'<xfa:datasets xmlns:xfa="http://www.xfa.org/schema/xfa-data/1.0/">'
             f'<xfa:data><form><author>{a}</author></form></xfa:data>'
             f'</xfa:datasets>').encode()
        return b"<< /Length " + str(len(x)).encode() + b" >>\nstream\n" + x + b"\nendstream"
    p = scratch("xfa_") / "inc.pdf"
    p.write_bytes(pdf([
        (1, b"<< /Type /Catalog /Pages 2 0 R /AcroForm 4 0 R >>"),
        (4, b"<< /Fields [] /XFA [(datasets) 5 0 R] >>"),
        (5, ds("OLD")), (5, ds("NEW")), (6, ds("STALE"))]))
    summary = fmt._xfa_packet_summary(p)
    check("F04 shadowed old definition of the live object is not stale",
          summary.get("stale_objects") == [6]
          and 5 not in (summary.get("stale_objects") or []), str(summary))
    p2 = scratch("xfa2_") / "only.pdf"
    p2.write_bytes(pdf([
        (1, b"<< /Type /Catalog /Pages 2 0 R /AcroForm 4 0 R >>"),
        (4, b"<< /Fields [] /XFA [(datasets) 5 0 R] >>"),
        (5, ds("OLD")), (5, ds("NEW"))]))
    summary2 = fmt._xfa_packet_summary(p2)
    check("F04 no stale answer is invented when only live object versions exist",
          summary2.get("stale_objects") == [] and summary2.get("stale_answers") == 0,
          str(summary2))
    try:
        xe._Parser(b"[" * 3000 + b"]" * 3000).parse_value()
        depth_ok = False
    except xe.PdfError:
        depth_ok = True
    except RecursionError:
        depth_ok = False
    check("F05 deeply nested PDF array raises PdfError, not RecursionError", depth_ok)
    check("F05 ordinary nesting still parses",
          xe._Parser(b"[1 [2 3] << /a 4 >>]").parse_value() == [1, [2, 3], {"/a": 4}])


def test_f07_f08_publication_and_figure_policy():
    print("\n== F07/F08: published revision token and figure_text floor ==")
    d = scratch("tok_")
    (d / "submit-demo-65-main.tex").write_text(
        "\\documentclass{article}\\begin{document}\\input{submit-demo-65-sec}\\end{document}\n")
    (d / "submit-demo-65-sec.tex").write_text("Section text.\n")
    t1 = pp.revision_token_for_dir(d)
    (d / "submit-demo-65-main.tex").rename(d / "submit-demo-66-main.tex")
    (d / "submit-demo-65-sec.tex").rename(d / "submit-demo-66-sec.tex")
    q = d / "submit-demo-66-main.tex"
    q.write_text(q.read_text().replace("-65-", "-66-"))
    t2 = pp.revision_token_for_dir(d)
    check("F07 publication counter+reference repoint changes the content token",
          t1.get("token") != t2.get("token"), f"{t1.get('token')} vs {t2.get('token')}")
    src = (WS / "paper_pipeline_parts/p12_conflicts_decide.py").read_text(encoding="utf-8")
    i_pub = src.index("final_clean = publish_final_clean(ctx, final, True")
    i_tok = src.index("_published_token = revision_token_for_dir")
    check("F07 decision recomputes the published-package token after publication",
          i_pub < i_tok, f"publish={i_pub} token={i_tok}")
    prof = pp.load_venue_profile("frontiers-in-immunology")
    root = scratch("pol_") / "root"
    root.mkdir()
    (root / "pipeline_config.json").write_text(json.dumps(
        {"venue": prof.id, "venue_profile": prof.data}))
    ctx = pp.Ctx(root); ctx.load()
    pol = pp.format_policy_of(ctx)
    check("F08 venue figure_text.min_pt is derived into min_figure_text_pt",
          float(pol.get("min_figure_text_pt") or 0) == float(prof.data.get("figure_text", {}).get("min_pt")),
          f"{pol.get('min_figure_text_pt')} vs {prof.data.get('figure_text')}")
    class C:
        cfg = {"format_policy": {"min_figure_text_pt": 0,
                                 "figure_text": {"min_pt": 8.0}}}
    check("F08 an explicit scalar 0 still disables the rule",
          pp.format_policy_of(C()).get("min_figure_text_pt") == 0)


def test_f11_f12_roles_and_pkg23():
    print("\n== F11/F12: document roles and PKG-23 finding cap ==")
    check("F11 an artwork PDF is not a main manuscript",
          pp.package_document_role(
              "swarmHeatmap_CopyNumber_gain_ROC_AUC_tumor_only.pdf") == "other")
    check("F11 concatenated supp1sc* tex is supplementary",
          pp.package_document_role(
              "submit-cnb-65-9-supp1scRNAbench-analysis-May-2024.tex") == "supp")
    check("F11 main.pdf and the old plain DOCX names stay main",
          pp.package_document_role("main.pdf") == "main"
          and pp.package_document_role("support.docx") == "main"
          and pp.package_document_role("Dietary_supplementation.docx") == "main")
    paras = ["We performed single-cell telomere-to-telomere co-sequencing using this method [1].",
             "References",
             "1. Nurk S, et al. The complete sequence of a human genome. Science. 2022."]
    texts = [(f"fig{i}.pdf", [f"Figure {i}"], f"Figure {i}") for i in range(8)]
    texts.append(("submit-main.docx", paras, "\n".join(paras)))
    rows = pp.scan_single_cell_citation_mismatch(scratch("pkg23_"), texts=texts, limit=8)
    check("F12 eight non-DOCX gaps no longer suppress the real PKG-23 finding",
          any(r.get("rule") == "PKG-23" and not r.get("coverage_gap")
              and r.get("reference") == "ref. 1" for r in rows), str(rows)[:300])


def test_f14_f16_f17_f19_f20_f22_f32_rules():
    print("\n== F14/F16/F17/F19/F20/F22/F32: formatting/text rules ==")
    rows = fmt.display_order_rows(
        ["We cite Supplementary Figs. S1 and S2.",
         "Then Supplementary Figs. S12 and S15.",
         "Later Supplementary Figs. S1–S22."], order_policy=True)
    evid = [r["evidence"] for r in rows]
    check("F14 already-cited S2/S12 are not reported again from a range expansion",
          not any(e.startswith("2 first") or e.startswith("12 first") for e in evid), evid[:4])
    check("F14 expanded supplementary labels keep the S prefix",
          all(e.split()[0].startswith("S") for e in evid), evid[:4])
    check("F16 decimal fraction and ORCID zero groups are not quantities",
          fmt.number_format_rows(["The value was 0.106 and 11,105 cells."]) == []
          and fmt.number_format_rows(["ORCID: 0000-0002-9684-5643 and 12,345 cells."]) == [])
    check("F16 a comma-grouped decimal still participates",
          any("1,234.5" in r.get("evidence", "") for r in
              fmt.number_format_rows(["The value was 1,234.5 and 1000 cells."])))
    check("F17 body prose starting Figure N is not caption-like",
          not fmt.CAPTION_LIKE_RE.match(
              "Figure 5 shows 16 datasets, including both DNTR-seq datasets."))
    check("F17 a real caption still matches",
          bool(fmt.CAPTION_LIKE_RE.match("Figure 1 | A legend here.")))
    bib = ("@article{a, title={A tumour catalogue}, journal={Cell}, year={2020}}\n"
           "@article{b, title={A tumor catalogue}, journal={Cell Systems}, year={2021}}")
    check("F19 .bib reference fields are not scanned as manuscript prose",
          not [r for r in fmt.text_style_rows(fmt.bib_prose_paragraphs(bib))
               if r.get("rule") == "FMT-T8d"])
    check("F20 Supplementary references is a bibliography heading",
          bool(fmt.BIBLIO_HEADING_RE.match("Supplementary references"))
          and fmt._bibliography_entry_start(
              ["Supplementary references", "1. A title. Nature 2020."]) == 1)
    text = ("Prior context words " * 6
            + "The procedure is described above. Later we used the procedures described above in analysis.")
    check("F22 singular antecedent satisfies the plural generic reference",
          not [r for r in fmt.logic_rows([text]) if r["rule"] == "FMT-T9A"])
    check("F22 evidence slices on a word boundary",
          all(not str(r.get("evidence") or "").startswith("ntext")
              for r in fmt.logic_rows(["Sentence has no xyzzy described above here."])
              if r["rule"] == "FMT-T9A"))
    ledger = fmt.number_ledger(
        ["ORCID: Xuegong Zhang, 0000-0002-9684-5643; Zhen Xie, 0000-0001-8798-9592."])
    check("F32 ORCID iDs produce no numeric ledger rows", ledger == [], str(ledger))
    mixed = fmt.number_ledger(["We found 12,345 cells and 1000 reads in GSE12345."])
    check("F32 real numbers remain, accession digits are masked",
          [r.get("number") for r in mixed] == ["12,345", "1000"], str(mixed))


def test_f21_f23_tex_and_pkg3():
    print("\n== F21/F23: TeX captions and PKG-3 escaped filenames ==")
    tex = (r"\newcommand{\suppfactpage}[1]{\captionof{figure}{#1}}" "\n"
           r"\newcommand{\suppheatmappage}[1]{\captionof{figure}{Heatmap #1}}" "\n"
           r"\begin{document}" "\n"
           r"\suppfactpage{Panel}" "\n"
           r"\suppheatmappage{one}" "\n"
           r"\suppheatmappage{two}" "\n"
           r"\end{document}")
    check("F21 macro definitions are not captions; invocations are",
          pp._tex_caption_units(tex)
          == [("figure", "Panel"), ("figure", "Heatmap one"), ("figure", "Heatmap two")],
          str(pp._tex_caption_units(tex)))
    check("F23 LaTeX-escaped underscores resolve to the shipped filename",
          pp._pkg2_name_resolution(
              r"identify\_normal\_cell\_subset.R",
              (set(), {"identify_normal_cell_subset.r"}, {}, {}))
          == ("shipped", []))


def test_f26_f27_m30_and_repair_gate():
    print("\n== F26/F27: M30 coverage row and repair-regression gate ==")
    header = ["#", "document", "kind", "number", "unit", "sentence",
              "candidate producer", "producer summary", "seed check", "disposition"]
    row = [1, "main.docx", "count", "7", "rows", "the cohort has 7 rows",
           "(truncated - producer-file inventory cap reached)", "",
           "the M30 scan truncated", "OK — written claim value is design count"]
    txt = ("# M30\n\n## A\n\n| " + " | ".join(header) + " |\n|"
           + "---|" * len(header) + "\n| " + " | ".join(map(str, row)) + " |\n")
    p = scratch("m30_") / "M30.md"
    p.write_text(txt)
    st = pp._m30_ledger_state(p)
    check("F26 truncated gap row is not actionable and cannot be closed with OK",
          st.get("actionable") == 0
          and any("OK" in str(d) for d in (st.get("bad_dispositions") or [])),
          str({k: st[k] for k in ("actionable", "bad_dispositions", "block_problems")}))
    before = {"format": {"rows": []}, "lengths": {"rows": [], "over_limit": []},
              "placeholders": {"count": 0}}
    after = {"format": {"rows": [{
        "rule": "FMT-T9c", "severity": "low", "tier": "advisory",
        "document": "main.tex", "location": "document",
        "evidence": "policy gap", "detail": "not a finding"}]},
        "lengths": {"rows": [], "over_limit": []}, "placeholders": {"count": 0}}
    check("F27 advisory format rows do not fail the hard repair gate",
          pp.repair_regression_problems(pp.stage_evidence_delta(before, after)) == [])


def test_f30_f31_f38_f45_f46():
    print("\n== F30/F31/F38/F45/F46: fact, cover-letter, identifier and bool rules ==")
    nums, _idents = pp._fact_pair_values(r"$3.24\times10^{-5}$")
    check("F30 LaTeX exponent is not a standalone added fact -5",
          len(nums) == 1 and nums[0][0] == pp._fact_survival_key("3.24e-5"),
          str((nums, _idents)))
    check("F31 Preprints and prose reviewer-suggestion lines are disclosures",
          bool(pp.LENGTH_COVER_DISCLOSURE_RE.match("Preprints: none."))
          and bool(pp.LENGTH_COVER_DISCLOSURE_RE.match("We suggest the following reviewers:")))
    row = pp._cover_letter_row(
        ["Dear Editor,", "We submit our manuscript.",
         "The combined Supplementary Information is enclosed.", "Preprints: none.",
         "We suggest the following reviewers:", "1. Jane Doe", "2. John Smith"],
        "coverLetter.docx")
    check("F31 persuading word count excludes disclosures and reviewer block",
          row.get("words") == 4, str(row.get("words")))
    h = "0b105331aa1fbbd91304832ae308a84e133831fa"
    rows = pp.truncated_identifier_rows([
        ("supp.pdf", f"https://github.com/x/y/tree/{h[:16]} 130 {h[16:]}"),
        ("main.tex", f"https://github.com/x/y/tree/{h}")])
    check("F38 a line/page-wrapped commit URL is not a truncated identifier",
          rows == [], str(rows))
    check("F38 a genuine truncated prefix is still reported",
          bool(pp.truncated_identifier_rows([
              ("a.md", "id abc123456789 here"),
              ("b.md", "full abc123456789deadbeef value")])))
    audit = {"round": 1, "notes": "x", "counts": {"confirmed": 0, "dropped": 0, "added": 1},
             "dispositions": [{"id": "F1", "verdict": "confirm",
                               "reason": "ok evidence text"}],
             "adds": [{"id": "AU-1", "location": "file:1",
                       "evidence": "some evidence here",
                       "problem": "a problem long enough",
                       "severity": "Major", "category": True, "check": "M1"}]}
    probs = pp.audit_artifact_problems(audit, ["F1"], expected_round=1)
    check("F45 boolean category is rejected as not an integer 0-5",
          any("category must be an integer" in p for p in probs), str(probs))
    check("F46 boolean cover_letter_max_pages states no page rule",
          pp._page_budget_rules({"cover_letter_max_pages": True}) == []
          and pp._page_budget_rules({"cover_letter_max_pages": 2}))


def test_f39_readme_count():
    print("\n== F39: README suite count matches the tree ==")
    import re
    readme = (WS / "README.md").read_text(encoding="utf-8")
    suites = len(list((WS / ".paper_test").glob("test_*.py")))
    m = re.search(r"(\d+)\s+suites", readme)
    check("F39 README states the enumerated suite count",
          bool(m) and int(m.group(1)) == suites, f"README={m and m.group(1)} tree={suites}")


def test_f40_f41_f42_security():
    print("\n== F40/F41/F42: PDF stream bounds and receipt provenance ==")
    data = (b"%PDF-1.5\n1 0 obj\n<< /Type /Filespec /F (secret-name.txt) "
            b"/UF (secret-name.txt) /EF << /F 2 0 R >> >>\nendobj\n"
            b"2 0 obj\n<< /Type /EmbeddedFile /Length 64 >>\nstream\n"
            b"SECRET-ATTACHMENT-CONTENT endstream MORE-SECRET-ATTACHMENT-DATA\n"
            b"endstream\nendobj\n"
            b"trailer\n<< /Root 1 0 R >>\n%%EOF\n")
    out, notes = pp._sanitize_pdf_bytes(data)
    check("F40 attachment payload after a literal endstream is sanitized",
          out is not None
          and b"MORE-SECRET-ATTACHMENT-DATA" not in out
          and b"SECRET-ATTACHMENT-CONTENT" not in out, str(notes))
    bad = data.replace(b"/Length 64", b"/Length 60")
    out_bad, _ = pp._sanitize_pdf_bytes(bad)
    check("F40 a wrong /Length still bounds the payload at the object's endstream",
          out_bad is not None
          and b"MORE-SECRET-ATTACHMENT-DATA" not in out_bad)
    root = scratch("champ_") / "root"
    sb = root / "runs" / "r1_champion_audit"
    (sb / "champion").mkdir(parents=True)
    (sb / "champion" / "m.md").write_text("actual bytes")
    (sb / "CHAMPION_AUDIT_PROMPT.md").write_text("p")
    (sb / "_pipeline_done.json").write_text(json.dumps({
        "stage": "champion_audit", "run_id": "r1_champion_audit",
        "round": 1, "status": "complete"}))
    class C:
        def sandbox_of(self, rec):
            return sb
        def run(self, rid):
            return {"status": "done"}
    rec = {"id": "r1_champion_audit", "kind": "champion_audit", "round": 1,
           "sandbox": "runs/r1_champion_audit",
           "write_quality": {"status": "done", "role": "champion_audit",
                             "artifact_digest": "fake", "audited_digest": "fake"}}
    ok, errs, _w, _ = pp.postcheck_champion_audit(C(), rec)
    check("F41 reconciled champion-audit postcheck rejects forged digests/MAC",
          not ok and any("digest" in e for e in errs)
          and any("authenticated" in e for e in errs), str(errs))
    wq = {"status": "done", "role": "champion_audit",
          "artifact_digest": pp._write_owned_digest(sb / "champion"),
          "audited_digest": pp._write_owned_digest(sb / "champion")}
    wq["_pipeline_receipt_mac"] = pp._write_receipt_mac(wq, sb)
    rec2 = dict(rec, write_quality=wq)
    ok2, errs2, _w, _ = pp.postcheck_champion_audit(C(), rec2)
    check("F41 an authentic receipt with the champion's real digest still passes",
          ok2 and not errs2, str(errs2))
    root2 = scratch("arch_")
    (root2 / "reports" / "write_quality").mkdir(parents=True)
    (root2 / "reports" / "write_quality" / "r1_w1.json").write_text(
        json.dumps({"status": "done", "role": "rewrite",
                    "artifact_digest": "fake-digest"}))
    (root2 / "pipeline_config.json").write_text("{}")
    class C2:
        reports_dir = root2 / "reports"
        cfg = {"rewrite_audit": "on"}
        def sandbox_of(self, rec):
            return root2 / "runs" / rec["id"]
    rec_arch = {"id": "r1_w1", "kind": "rewrite", "round": 1,
                "sandbox": "runs/r1_w1", "write_audit": "on"}
    check("F42 shape-only archived write-quality record is rejected",
          pp.required_writer_problem(C2(), rec_arch) != "")
    rec_bound = dict(rec_arch, write_quality_pruned="fake-digest")
    check("F42 an archived record matching the recorded pruned digest is accepted",
          pp.required_writer_problem(C2(), rec_bound) == "")


def test_repair_r01_r05():
    print("\n== R01-R05: repair_fixes review findings ==")
    r01_data = (b"%PDF-1.5\n1 0 obj\n<< /Type /Filespec /F (secret-name.txt) "
                b"/UF (secret-name.txt) /EF << /F 2 0 R >> >>\nendobj\n"
                b"2 0 obj\n")
    r01_payload = (b"SECRET-ATTACHMENT-CONTENT endstream\nendobj\n"
                   b"MORE-SECRET-ATTACHMENT-DATA\nendstream\nendobj\n")
    for hdr in (b"<< /Type /EmbeddedFile >>",
                b"<< /Type /EmbeddedFile /Length 60 >>"):
        data = (r01_data + hdr + b"\nstream\n" + r01_payload
                + b"trailer\n<< /Root 1 0 R >>\n%%EOF\n")
        out, notes = pp._sanitize_pdf_bytes(data)
        check(f"R01 ambiguous stream boundary with {hdr!r} fails closed",
              out is None, str(notes))
    sci_text = r"The value was $3.24\times10^{-5}$ M."
    sci_keys = pp._fact_survival_keys([{"text": sci_text}])
    check("R02 a surviving LaTeX scientific value is not reported as lost mantissa",
          pp._fact_survival_lost_tokens(sci_text, sci_keys) == [],
          str(pp._fact_survival_lost_tokens(sci_text, sci_keys)))
    check("R02 a missing LaTeX scientific value emits the combined key",
          pp._fact_survival_lost_tokens(sci_text, set()) == ["3.24e-05"],
          str(pp._fact_survival_lost_tokens(sci_text, set())))
    check("R03 Supplementary references is an M19 section boundary and references kind",
          bool(pp.LENGTH_SECTION_BOUND_RE.match("Supplementary references"))
          and pp._length_section_kind("Supplementary references") == "references")
    for tag, rel, attr in (
            ("acronyms", "paper-skills/paper-review/scripts/extract_acronyms.py",
             "REF_HEADING_RE"),
            ("citations", "paper-skills/paper-review/scripts/extract_citations.py",
             "REF_HEAD_RE"),
            ("numbers", "paper-skills/paper-review/scripts/extract_numbers.py",
             "REF_HEAD_RE"),
            ("occurrences", "paper-skills/paper-review/scripts/extract_occurrences.py",
             "REF_HEAD_RE")):
        rx = getattr(load(f"repair_r03_{tag}", WS / rel), attr)
        check(f"R03 {tag} accepts Markdown and TeX Supplementary references",
              bool(rx.search("## Supplementary references"))
              and bool(rx.search(r"\section{Supplementary references}")))
    check("R04 \\def caption macros are not definitions and invocations expand",
          pp._tex_caption_units(
              r"\def\mycap#1{\captionof{figure}{#1}}\mycap{Panel}")
          == [("figure", "Panel")]
          and pp._tex_caption_units(
              r"\gdef\mycap#1{\captionof{figure}{#1}}" + "\n" + r"\mycap{Panel}")
          == [("figure", "Panel")]
          and pp._tex_caption_units(
              r"\def\mycap#1{\captionof{figure}{#1}}") == [])
    persuasive = ("We suggest this manuscript fits the journal scope and "
                  "we recommend it for publication.")
    row = pp._cover_letter_row(
        ["Dear Editor,", persuasive, "Preprints: none."], "cover.docx")
    check("R05 persuasive We suggest/We recommend lines stay in the count",
          row.get("words") == pp.count_words(persuasive),
          f"{row.get('words')} vs {pp.count_words(persuasive)}")
    check("R05 only disclosure-context lines are excluded",
          bool(pp.LENGTH_COVER_DISCLOSURE_RE.match("Preprints: none."))
          and bool(pp.LENGTH_COVER_DISCLOSURE_RE.match(
              "We suggest the following reviewers:"))
          and not pp.LENGTH_COVER_DISCLOSURE_RE.match(persuasive)
          and not pp.LENGTH_COVER_DISCLOSURE_RE.match(
              "We recommend publication after minor revision.")
          and not pp.LENGTH_COVER_REVIEWER_BLOCK_RE.match(
              "We recommend publication after minor revision."))


def test_judge_view_and_pdf_scalability():
    print("\n== large PDF judge views: cache, indexed /Length and one transform per view ==")
    root = scratch("fb1229_pdf_")
    big = root / "big.pdf"
    big.write_bytes(b"%PDF-1.5\n" + b"0" * (17 * 1024 * 1024))
    pp._VIEW_SANITIZE_CACHE.clear()
    pp._VIEW_SANITIZE_TOTAL["bytes"] = 0
    calls = []
    saved_sanitize = pp._sanitize_pdf_bytes

    def fake_sanitize(raw):
        calls.append(len(raw))
        return raw, []

    pp._sanitize_pdf_bytes = fake_sanitize
    try:
        fm = {"big.pdf": "f0001.pdf"}
        pp._transform_view_file("big.pdf", big, fm)
        pp._transform_view_file("big.pdf", big, fm)
    finally:
        pp._sanitize_pdf_bytes = saved_sanitize
    check("a PDF above the old 16 MiB cache limit is sanitized once",
          len(calls) == 1, f"calls={len(calls)}")

    # An indirect /Length resolves from ONE file-wide object index, however
    # many streams reference it.
    parts = [b"%PDF-1.5\n2 0 obj\n5\nendobj\n"]
    for i in range(8):
        parts.append(b"%d 0 obj\n<< /Length 2 0 R >>\nstream\nHELLO\nendstream\n"
                     b"endobj\n" % (i + 3))
    data = b"".join(parts)
    index = pp._pdf_object_offsets(data)
    check("FIX1 an indirect /Length resolves from the object index",
          pp._pdf_stream_declared_length(
              data, b"<< /Length 2 0 R >>", index) == 5)
    check("FIX1 the direct-scan fallback still resolves the same length",
          pp._pdf_stream_declared_length(
              data, b"<< /Length 2 0 R >>") == 5)
    scan_calls = []
    saved_index = pp._pdf_object_offsets

    def counted_index(raw):
        scan_calls.append(len(raw))
        return saved_index(raw)

    pp._pdf_object_offsets = counted_index
    try:
        streams = list(pp._pdf_stream_objects(data))
    finally:
        pp._pdf_object_offsets = saved_index
    check("FIX2 all streams share one object-index scan",
          len(scan_calls) == 1 and sum(p == b"HELLO" for _h, p in streams) == 8,
          f"scans={len(scan_calls)} streams={len(streams)}")

    # expected_view_digest + build_judge_view must reuse transformed bytes.
    lay = scratch("fb1229_memo_")
    (lay / "main.tex").write_text(r"\input{data.csv}")
    (lay / "data.csv").write_text("x")
    ctx = type("C", (), {"root": lay})()
    saved_files = pp.corpus_files_for_view
    saved_transform = pp._transform_view_file
    xform_calls = []

    def counted_transform(*args, **kwargs):
        xform_calls.append(1)
        return saved_transform(*args, **kwargs)

    pp.corpus_files_for_view = lambda *_a: [
        ("main.tex", lay / "main.tex"), ("data.csv", lay / "data.csv")]
    pp._transform_view_file = counted_transform
    pp._VIEW_EXPECT_CACHE.clear()
    pp._VIEW_SANITIZE_CACHE.clear()
    verified = False
    try:
        pp.ensure_judge_view(ctx, 1, "v1", lay / "view", time.time(), "seed")
        verified = (pp.judge_view_digest(lay / "view")
                    == pp.expected_view_digest(ctx, 1, "v1", "seed"))
    finally:
        pp.corpus_files_for_view = saved_files
        pp._transform_view_file = saved_transform
    check("FIX3 a view transforms each file once across plan, digest and write",
          len(xform_calls) == 2, f"transforms={len(xform_calls)}")
    check("FIX3 the memoized view still verifies against the expected digest", verified)

    # The integration prompt and postcheck message both tell the integrator
    # that a donor-stated value the self sentence lacks is still a new fact.
    sandbox = scratch("fb1229_int_")
    text = pp.integrate_prompt(sandbox, "r1_i1", 1, "a1", ["a2"])
    check("FIX4 the integration prompt states the donor fact-survival rule",
          "new fact even when a donor states it" in text
          and "new fact, even when a donor states it" in pp._fact_pair_added_message(
              [({"document": "m.md", "line": 1, "text": "x"}, ["21"])], "integrate: "))


def test_judge_text_scalability():
    print("\n== large judge-view text and gzip ==")
    file_map = {"main.tex": "f0001.tex", "figures/plot.png": "d01/f0001.png",
                "raw-data/table.tsv": "evidence/raw-data/f0001.tsv"}
    references = ("figures/plot.png raw-data/other.tsv https://example.org/figures/plot.png\n"
                  "\\includegraphics{figures/plot} \\input{omitted}\n")
    expected = pp._rewrite_view_references(references, "main.tex", "f0001.tex", file_map,
                                           {"omitted.tex"})
    padding = "sample\t0.1234\n" * 8192
    output = pp._rewrite_view_references(padding + references, "main.tex", "f0001.tex",
                                        file_map, {"omitted.tex"})
    check("large text preserves path, URL, and omitted-reference handling",
          output == padding + expected and expected == (
              "d01/f0001.png evidence/raw-data/other.tsv "
              "https://example.org/figures/plot.png\n"
              "\\includegraphics{d01/f0001} \n"))

    probes = []

    class CountingText(str):
        def __contains__(self, literal):
            probes.append(literal)
            return super().__contains__(literal)

    paths = {f"evidence_{i:04d}": f"f{i:04d}" for i in range(128)}
    paths["late.tsv"] = "f0200.tsv"
    keys = pp._view_reference_keys(CountingText(padding + "late.tsv"), paths)
    check("large key sets have bounded prefilter work and keep unchecked paths",
          len(probes) <= 32 and "evidence_0000" not in keys and "late.tsv" in keys)

    root = scratch("fb1229_gzip_")
    path = root / "report.txt.gz"
    first = {"report.txt.gz": "f0001.txt.gz", "table.tsv": "f0002.tsv"}
    second = {"report.txt.gz": "f0002.txt.gz", "table.tsv": "f0001.tsv"}
    encode = pp._gzip_bytes
    path.write_bytes(encode(b"no package paths here\n"))
    with mock.patch.multiple(pp, _VIEW_GZIP_CACHE={}, _VIEW_GZIP_CACHE_BYTES=0), \
            mock.patch.object(pp, "_gzip_bytes", wraps=encode) as compress:
        unchanged = [pp._transform_view_file(path.name, path, layout)[0]
                     for layout in (first, second)]
        check("identical rewritten text is compressed once across layouts",
              compress.call_count == 1 and unchanged[0] == unchanged[1]
              == encode(b"no package paths here\n"))
        path.write_bytes(encode(b"table.tsv\n"))
        rewritten = [pp._transform_view_file(path.name, path, layout)[0]
                     for layout in (first, second)]
        check("a different rewritten reference produces its own gzip bytes",
              compress.call_count == 3
              and rewritten == [encode(b"f0002.tsv\n"), encode(b"f0001.tsv\n")])

    pdf = root / "document.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    with mock.patch.multiple(pp, _VIEW_GZIP_CACHE={}, _VIEW_GZIP_CACHE_BYTES=0,
                             _VIEW_SANITIZE_CACHE={}, _VIEW_SANITIZE_TOTAL={"bytes": 0},
                             _VIEW_SANITIZE_MAX_ENTRIES=1), \
            mock.patch.object(pp, "_sanitize_pdf_bytes", side_effect=lambda data: (data, [])) as sanitize:
        pp._transform_view_file(path.name, path, first)
        for _ in range(2):
            pp._transform_view_file(pdf.name, pdf, {pdf.name: "f0001.pdf"})
        check("compressed text does not take the last document cache slot",
              len(pp._VIEW_GZIP_CACHE) == 1 and sanitize.call_count == 1)


def test_recovery_before_deliverable_validation():
    print("\n== base artwork is recovered BEFORE the deliverable compile validation ==")
    root = scratch("fb1229_recover_")
    sb = root / "sb"
    (sb / "base").mkdir(parents=True)
    (sb / "revised").mkdir()
    (sb / "base" / "artwork.pdf").write_bytes(b"%PDF-1.4\nartwork\n")
    (sb / "revised" / "main.tex").write_text(
        "\\documentclass{article}\\begin{document}\\includegraphics{artwork.pdf}\\end{document}\n")
    ctx = SimpleNamespace(cfg={"format_fix": "on"},
                          sandbox_of=lambda rec: sb)
    rec = {"id": "r1_a2_revise", "kind": "revise", "round": 1}
    seen = {}

    def fake_validate(_ctx, _rec, pkg, _inp, _errs, _warns):
        seen["artwork"] = (pkg / "artwork.pdf").is_file()
        seen["backfill"] = bool((_rec.get("backfill") or {}).get("restored"))

    patches = {
        "ensure_handoff_readme": lambda *a, **k: {},
        "strip_stage_non_shippable": lambda *a, **k: {"removed": []},
        "submission_not_carried_areas": lambda *a, **k: [],
        "strip_dangling_references_in_dir": lambda *a, **k: {},
        "merge_reference_strips": lambda *a, **k: {},
        "zotero_field_continuity_check": lambda *a, **k: {},
        "normalize_formatting_in_dir": lambda *a, **k: {},
        "_scan_rule_delta": lambda *a, **k: [],
        "pre_judge_format_policy": lambda *a, **k: {},
        "venue_word_templates": lambda *a, **k: [],
        "venue_containers": lambda *a, **k: [],
        "restrip_after_backfill": lambda *a, **k: None,
        "_validate_package_for_format_fix": fake_validate,
        "_after_evidence_gate_for_format_fix": lambda *a, **k: None,
    }
    with mock.patch.multiple(pp, **patches):
        pp._format_fix_stage_package(ctx, rec, sb / "revised", [], [])
    check("the missing base artwork exists before deliverable validation",
          seen.get("artwork") is True and seen.get("backfill") is True,
          str(seen))
    r2 = " ".join(pp.REVISE_DIRECTIVES.split())
    check("R2 tells the reviser to carry unchanged base artwork",
          "non-derived submission file" in r2
          and "figure/artwork PDFs" in r2
          and "self-contained" in r2)


def test_reference_and_pdf_fallback_scans():
    text = "A" * 100_000 + " 123+ftp://host/data.txt local/data.txt"
    rewritten = pp._rewrite_view_references(
        text, "main.tex", "f1.tex", {"local/data.txt": "d1/f2.txt"})
    check("a long scheme-like token leaves the real URL protected",
          rewritten == text.replace(" local/data.txt", " d1/f2.txt"))
    data = (b"%PDF-1.4\n1 0 obj\n<<>>\nstream\nhello\nendstream\nendobj\n"
            b"\n \r\n2 0 obj\n<<>>\nstream\nbye\nendstream\nendobj\n"
            b"trailer\n")
    check("the fallback finds consecutive streams without a declared /Length",
          [payload for _, payload in pp._pdf_stream_objects(data)] == [b"hello", b"bye"])
    ambiguous = b"1 0 obj\n<<>>\nstream\nx\nendstream\ny\nendstream\nx\nendobj\n"
    check("the fallback still rejects an ambiguous stream", list(
        pp._pdf_stream_objects(ambiguous)) == [(None, b"")])


def main() -> int:
    try:
        test_f01_f02_f03_ooxml()
        test_f04_f05_xfa()
        test_f07_f08_publication_and_figure_policy()
        test_f11_f12_roles_and_pkg23()
        test_f14_f16_f17_f19_f20_f22_f32_rules()
        test_f21_f23_tex_and_pkg3()
        test_f26_f27_m30_and_repair_gate()
        test_f30_f31_f38_f45_f46()
        test_f39_readme_count()
        test_f40_f41_f42_security()
        test_repair_r01_r05()
        test_judge_view_and_pdf_scalability()
        test_judge_text_scalability()
        test_reference_and_pdf_fallback_scans()
        test_recovery_before_deliverable_validation()
    finally:
        for d in TMPDIRS:
            shutil.rmtree(d, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} CHECK(S) FAILED: " + ", ".join(FAILS))
        return 1
    print("\nALL FIX-BUGS 2026-12-29 01:38 WAVE 1 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
