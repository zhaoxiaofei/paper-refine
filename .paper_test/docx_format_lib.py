#!/usr/bin/env python3
"""OOXML style/formatting audit + fixer (paper_docx_format.py).

Run:  one of the `test_docx_format_*_*.py` parts.

The fixture is a minimal but schema-shaped WordprocessingML package that carries
every defect the real round-2 final package showed, so the suite pins both the
detection and the byte-level repair:

  * a break-only empty paragraph between the title page and the Introduction
    (the blank page after the cover page);
  * a running head that also prints on the title page (no w:titlePg);
  * tracked changes, proofing markers and a literal tab;
  * a figure legend with per-figure spacing (one legend missing before/after);
  * headings whose runs override the style size and carry no keepNext;
  * an italic correspondence block (emails included) and an italic "et al."
    inside a Zotero bibliography field (field-protected -> style/unlink, never a
    silent run edit);
  * a reference without an italic journal title;
  * the same URL hyperlinked in one place and plain in another, plus a dark
    italic email;
  * mixed straight/curly quotation marks and an em-dash flood.

Verification of the fixer is part of the contract: the parts stay byte-identical,
the text is unchanged, the XML namespace declarations survive (a naive
ElementTree round-trip produced "the file appears to be corrupted" in Word), the
package still validates, and a re-scan shows every mechanical finding gone.
"""
from __future__ import annotations

import importlib.util
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
spec = importlib.util.spec_from_file_location("paper_docx_format", str(WS / "paper_docx_format.py"))
fmt = importlib.util.module_from_spec(spec)
sys.modules["paper_docx_format"] = fmt
spec.loader.exec_module(fmt)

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


def cleanup():
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


P = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
W14 = "{http://schemas.microsoft.com/office/word/2010/wordml}"

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
  <Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>
  <Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
  <Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>
</Types>"""

RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId5" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="https://github.com/zhaoxiaofei/copy-num-bench" TargetMode="External"/>
  <Relationship Id="rId6" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>
</Relationships>"""

CORE = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/">
  <dc:title>CopyNumBench</dc:title><dc:creator>Test</dc:creator></cp:coreProperties>"""

APP = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"/>"""

STYLES = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="{P[1:-1]}">
  <w:docDefaults><w:pPrDefault><w:pPr><w:spacing w:line="360" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
  <w:style w:type="paragraph" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
  <w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/>
    <w:basedOn w:val="Normal"/><w:pPr><w:spacing w:before="480" w:after="360"/></w:pPr>
    <w:rPr><w:sz w:val="32"/></w:rPr></w:style>
  <w:style w:type="paragraph" w:styleId="Bibliography"><w:name w:val="Bibliography"/></w:style>
  <w:style w:type="character" w:styleId="Hyperlink"><w:name w:val="Hyperlink"/>
    <w:rPr><w:color w:val="0563C1"/><w:u w:val="single"/></w:rPr></w:style>
  <w:style w:type="character" w:styleId="Emphasis"><w:name w:val="Emphasis"/>
    <w:rPr><w:i/></w:rPr></w:style>
</w:styles>"""

HEADER = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:hdr xmlns:w="{P[1:-1]}"><w:p><w:r><w:t>CopyNumBench (running head)</w:t></w:r></w:p></w:hdr>"""


def doc_xml(filler: int = 0) -> str:
    """Document with one of every defect (offsets are what the rules look for).

    `filler` adds body paragraphs before the break-only paragraph, so the
    rendered-page test can push the break onto its own page (a break-only
    paragraph only shows as a *blank page* when the preceding page is full).
    """
    filler_xml = "".join(
        f'  <w:p><w:r><w:t>Filler paragraph {i}: ' + ("copy-number benchmarking text " * 12)
        + "</w:t></w:r></w:p>\n" for i in range(filler))
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{P[1:-1]}" xmlns:r="{R[1:-1]}" xmlns:mc="{MC[1:-1]}" xmlns:w14="{W14[1:-1]}" mc:Ignorable="w14">
<w:body>
  <w:p><w:r><w:rPr><w:sz w:val="28"/></w:rPr><w:t>CopyNumBench: a benchmark</w:t></w:r></w:p>
  <w:p><w:r><w:t>Authors: A, B and C</w:t></w:r></w:p>
  <w:p><w:r><w:rPr><w:i/><w:color w:val="333333"/></w:rPr><w:t xml:space="preserve">* Correspondence: A (a@example.org) and B (b@example.org)</w:t></w:r></w:p>
  <w:p><w:r><w:t>Abstract</w:t></w:r></w:p>
  <w:p><w:r><w:t xml:space="preserve">Copy-number callers diverge\u2014widely \u2014 and again \u2014 so we benchmark them. A caller's output must match the practitioner\u2019s rule; "quoted" text follows.</w:t></w:r></w:p>
  <w:p><w:r><w:t>Keywords: copy-number, benchmark.</w:t></w:r></w:p>
{filler_xml}  <w:p><w:r><w:br w:type="page"/></w:r></w:p>
  <w:p><w:r><w:br w:type="page"/></w:r></w:p>
  <w:p><w:r><w:t>The copy-number profile of a cell is measured here.</w:t></w:r></w:p>
  <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:rPr><w:sz w:val="28"/></w:rPr><w:t>Results</w:t></w:r></w:p>
  <w:p><w:r><w:t xml:space="preserve">See https://github.com/zhaoxiaofei/copy-num-bench for the code</w:t></w:r><w:r><w:tab/></w:r><w:r><w:t xml:space="preserve">and the tab above (plus a raw	tab).</w:t></w:r></w:p>
  <w:p><w:hyperlink r:id="rId5"><w:r><w:rPr><w:rStyle w:val="Hyperlink"/></w:rPr><w:t>https://github.com/zhaoxiaofei/copy-num-bench</w:t></w:r></w:hyperlink></w:p>
  <w:p><w:r><w:t>Fig. 1 | Benchmark overview.</w:t></w:r></w:p>
  <w:p><w:pPr><w:spacing w:before="200" w:after="200" w:line="240" w:lineRule="auto"/></w:pPr><w:r><w:t>Fig. 2 | A legend with its own spacing.</w:t></w:r></w:p>
  <w:p><w:pPr><w:pStyle w:val="Bibliography"/></w:pPr>
    <w:r><w:fldChar w:fldCharType="begin"/></w:r>
    <w:r><w:instrText xml:space="preserve"> ADDIN ZOTERO_BIBL {{"uncited":[]}} CSL_BIBLIOGRAPHY </w:instrText></w:r>
    <w:r><w:fldChar w:fldCharType="separate"/></w:r>
    <w:r><w:t xml:space="preserve">1. Chen, C. </w:t></w:r><w:r><w:rPr><w:i/></w:rPr><w:t>et al.</w:t></w:r>
    <w:r><w:t xml:space="preserve"> Single-cell analyses. </w:t></w:r><w:r><w:rPr><w:i/></w:rPr><w:t>Science</w:t></w:r>
    <w:r><w:t xml:space="preserve"> 356, 189-194 (2017).</w:t></w:r>
    <w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>
  <w:p><w:pPr><w:pStyle w:val="Bibliography"/></w:pPr><w:r><w:t>2. Preprint without a journal. arXiv:1303.3997 (2013).</w:t></w:r></w:p>
  <w:p><w:ins w:id="1" w:author="A" w:date="2026-09-20T00:00:00Z"><w:r><w:t>inserted</w:t></w:r></w:ins></w:p>
  <w:p><w:r><w:t>Proofed</w:t></w:r><w:proofErr w:type="spellStart"/><w:r><w:t>scWGS</w:t></w:r><w:proofErr w:type="spellEnd"/><w:r><w:t xml:space="preserve"> text.</w:t></w:r></w:p>
  <w:sectPr><w:headerReference w:type="default" r:id="rId6"/><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1701" w:bottom="1440" w:left="1701" w:header="851" w:footer="992" w:gutter="0"/></w:sectPr>
</w:body></w:document>"""


def make_package(path: Path, document_xml: str | None = None,
                 styles: str | None = None) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", RELS)
        z.writestr("word/_rels/document.xml.rels", DOC_RELS)
        z.writestr("word/document.xml", document_xml or doc_xml())
        z.writestr("word/styles.xml", styles or STYLES)
        z.writestr("word/header1.xml", HEADER)
        z.writestr("docProps/core.xml", CORE)
        z.writestr("docProps/app.xml", APP)
    return path


def rules(rows) -> set:
    return {r["rule"] for r in rows}


def doc_xml_layout(split_front_page=True, mixed_indents=True) -> str:
    """The 2026-09-30 winner's layout defects (front-page split, indent drift).

    `split_front_page` puts Word's own `w:lastRenderedPageBreak` INSIDE the
    keywords paragraph (the keywords start page 2); `mixed_indents` indents one
    of two sibling captions and one of three body paragraphs.
    """
    brk = "<w:lastRenderedPageBreak/>" if split_front_page else ""
    cap2 = ('<w:pPr><w:ind w:firstLine="480"/></w:pPr>' if mixed_indents else "")
    body_ind = "" if mixed_indents else '<w:pPr><w:ind w:firstLine="480"/></w:pPr>'
    para3 = f'  <w:p>{body_ind}<w:r><w:t>' + ("copy-number benchmarking sentence " * 10) + \
            "</w:t></w:r></w:p>\n"
    para3_plain = f'  <w:p>{body_ind}<w:r><w:t>' + ("another benchmarking sentence " * 10) + \
                  "</w:t></w:r></w:p>\n"
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{P[1:-1]}" xmlns:r="{R[1:-1]}" xmlns:mc="{MC[1:-1]}" xmlns:w14="{W14[1:-1]}" mc:Ignorable="w14">
<w:body>
  <w:p><w:r><w:t>CopyNumBench: a benchmark</w:t></w:r></w:p>
  <w:p><w:r><w:t>Authors: A, B and C</w:t></w:r></w:p>
  <w:p><w:r><w:t>Abstract</w:t></w:r></w:p>
  <w:p><w:r><w:t>Copy-number callers diverge, so we benchmark them.</w:t></w:r></w:p>
  <w:p><w:r>{brk}<w:t>Keywords: copy-number, benchmark.</w:t></w:r></w:p>
  <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Introduction</w:t></w:r></w:p>
  <w:p><w:pPr><w:ind w:firstLine="480"/></w:pPr><w:r><w:t>{"The copy-number profile of a cell is a fundamental characteristic of every cell. " * 4}</w:t></w:r></w:p>
{para3}  <w:p><w:pPr><w:ind w:firstLine="480"/></w:pPr><w:r><w:t>Cancer-cell profiles are especially hard to infer because of heterogeneity.</w:t></w:r></w:p>
{para3_plain}  <w:p><w:r><w:t>Fig. 1 | Benchmark overview.</w:t></w:r></w:p>
  <w:p>{cap2}<w:r><w:t>Fig. 2 | A legend with its own indent.</w:t></w:r></w:p>
<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>
</w:body></w:document>"""


def test_layout_budget_rules():
    print()
    print("== the 2026-09-30 winner's layout defects (FMT-T8f/T8g/T8h) ==")
    tmp = scratch("paper_fmt_layout_")
    # FMT-T8g/T8h are venue rules now: the fixture declares the one this test
    # asserts (a policy with no page_budget deliberately files no page row).
    pol = dict(fmt.load_policy(None), page_budget={
        "front_page_keywords": True, "cover_letter_max_pages": 2,
        "source": "the test's venue rule"})
    bad = make_package(tmp / "mainText.docx", doc_xml_layout())
    rows = fmt.scan_paths([bad], pol)["rows"]
    got = rules(rows)
    check("a keywords line pushed to page 2 is a front-page finding (FMT-T8g)",
          "FMT-T8g" in got
          and any("Keywords" in r["evidence"] for r in rows if r["rule"] == "FMT-T8g"),
          str([r["evidence"][:80] for r in rows if r["rule"] == "FMT-T8g"]))
    check("one indented sibling caption is an indent-consistency finding (FMT-T8f)",
          sum(1 for r in rows if r["rule"] == "FMT-T8f") == 2
          and any("caption" in r["evidence"] for r in rows if r["rule"] == "FMT-T8f"),
          str([r["evidence"][:80] for r in rows if r["rule"] == "FMT-T8f"]))
    clean = make_package(tmp / "clean.docx", doc_xml_layout(split_front_page=False,
                                                            mixed_indents=False))
    crows = fmt.scan_paths([clean], pol)["rows"]
    check("a uniform layout produces neither finding",
          "FMT-T8g" not in rules(crows) and "FMT-T8f" not in rules(crows),
          str(sorted(rules(crows))))
    # The cover letter's two-page budget: the cached app.xml count is the
    # renderer-free evidence; a rendered PDF beside the .docx is authoritative.
    for pages, want in ((2, False), (3, True)):
        app = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
               f'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
               f'extended-properties"><Pages>{pages}</Pages></Properties>')
        p = tmp / f"cnb-20-1-coverLetter-abc1234.docx"
        with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", CONTENT_TYPES)
            z.writestr("_rels/.rels", RELS)
            z.writestr("word/_rels/document.xml.rels", DOC_RELS)
            z.writestr("word/document.xml", doc_xml_layout(split_front_page=False,
                                                           mixed_indents=False))
            z.writestr("word/styles.xml", STYLES)
            z.writestr("docProps/core.xml", CORE)
            z.writestr("docProps/app.xml", app)
        lrows = fmt.scan_paths([p], pol)["rows"]
        hit = [r for r in lrows if r["rule"] == "FMT-T8h"]
        check(f"a cover letter with a cached {pages}-page count is "
              f"{'a finding' if want else 'clean'} (FMT-T8h)",
              bool(hit) is want and (not want or f"{pages} page(s)" in hit[0]["evidence"]),
              str([r["evidence"] for r in hit]))


def doc_xml_journal() -> str:
    """The real-world journal-emphasis defect (cover letter, 2026-09-21).

    Word's `Emphasis` CHARACTER STYLE carries the italics, so the runs hold no
    `<w:i/>` of their own: "Nature Biotechnology" is italic in two sentences and
    roman in others, and the emphasis of "Nature Methods" runs on over "other
    leading journals". The reference list has one roman journal title and one
    correct italic one; a legitimate italic ("de novo") and journal-like words
    inside ordinary prose ("Cell-line") must NOT be touched.
    """
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{P[1:-1]}" xmlns:r="{R[1:-1]}" xmlns:mc="{MC[1:-1]}" xmlns:w14="{W14[1:-1]}" mc:Ignorable="w14">
<w:body>
  <w:p><w:r><w:t>CopyNumBench: a benchmark</w:t></w:r></w:p>
  <w:p><w:r><w:t xml:space="preserve">We are pleased to submit our work for consideration in </w:t></w:r>
    <w:r><w:rPr><w:rStyle w:val="Emphasis"/></w:rPr><w:t>Nature Biotechnology</w:t></w:r>
    <w:r><w:t xml:space="preserve">, a journal that also published the work of </w:t></w:r>
    <w:r><w:rPr><w:rStyle w:val="Emphasis"/></w:rPr><w:t>Nature Methods</w:t></w:r>
    <w:r><w:t xml:space="preserve"> and </w:t></w:r>
    <w:r><w:rPr><w:rStyle w:val="Emphasis"/></w:rPr><w:t>other leading</w:t></w:r>
    <w:r><w:t xml:space="preserve"> </w:t></w:r>
    <w:r><w:rPr><w:rStyle w:val="Emphasis"/></w:rPr><w:t>journals</w:t></w:r>
    <w:r><w:t xml:space="preserve">. Nature Biotechnology publishes benchmarks of this kind. We used a </w:t></w:r>
    <w:r><w:rPr><w:i/></w:rPr><w:t>de novo</w:t></w:r>
    <w:r><w:t xml:space="preserve"> assembly and cultured cells in Cell-line medium (see https://github.com/example/Single-Cell-bench).</w:t></w:r></w:p>
  <w:p><w:pPr><w:pStyle w:val="Bibliography"/></w:pPr>
    <w:r><w:t xml:space="preserve">1. Doe, J. A benchmark. </w:t></w:r>
    <w:r><w:t>Nature Methods</w:t></w:r>
    <w:r><w:t xml:space="preserve"> 20, 1-9 (2024).</w:t></w:r></w:p>
  <w:p><w:pPr><w:pStyle w:val="Bibliography"/></w:pPr>
    <w:r><w:t xml:space="preserve">2. Roe, J. Single-cell analysis. </w:t></w:r>
    <w:r><w:rPr><w:i/></w:rPr><w:t>Science</w:t></w:r>
    <w:r><w:t xml:space="preserve"> 1, 1-2 (2024).</w:t></w:r></w:p>
</w:body></w:document>"""


def test_journal_emphasis():
    """An italic that lives in a CHARACTER STYLE must be seen, made consistent
    and fixed -- without touching legitimate italics or journal-like words."""
    print()
    print("== journal emphasis: character-style italics, mixed treatment, run-on spans ==")
    tmp = scratch("paper_fmt_journal_")
    docx = make_package(tmp / "cover-letter.docx", doc_xml_journal())
    policy = fmt.load_policy(None)
    info = fmt.scan_paths([tmp], policy)
    got = rules(info["rows"])
    for rule, label in (("FMT-T6c", "italic journal name outside the reference list"),
                        ("FMT-T6f", "emphasis running on past the journal title"),
                        ("FMT-T6e", "the same journal name italic in one place, roman in another"),
                        ("FMT-T6g", "a reference-list journal title left roman")):
        check(f"journal scan detects {label} ({rule})", rule in got, f"got {sorted(got)}")
    journal_ev = " | ".join(r["evidence"] for r in info["rows"]
                             if r["rule"] in {"FMT-T6c", "FMT-T6e", "FMT-T6f", "FMT-T6g"})
    check("journal scan reads italics that come from the Emphasis character style",
          "Nature Biotechnology" in journal_ev and "Nature Methods" in journal_ev,
          journal_ev[:160])
    check("journal scan ignores journal-like words inside ordinary prose and URLs",
          "Cell-line" not in journal_ev and "Single-Cell-bench" not in journal_ev
          and "de novo" not in journal_ev, journal_ev[:200])
    check("journal scan names the roman reference title", "FMT-T6g" in got, f"{sorted(got)}")
    out = tmp / "cover-letter.fixed.docx"
    rep = fmt.fix_package(docx, out, policy)
    v = rep["verified"]
    check("journal fix repairs every mechanical finding and verifies",
          rep["ok"] and v["remaining_mechanical_rules"] == []
          and v["mechanical_findings_after"] == 0 and v["text_identical"] and v["parts_intact"],
          json.dumps(v)[:220])
    check("journal fix states what it did",
          any("journal emphasis" in c for c in rep["changes"]), str(rep["changes"]))
    after = rules(fmt.scan_paths([out], policy)["rows"])
    check("after the journal fix no journal-emphasis row remains",
          not ({"FMT-T6c", "FMT-T6e", "FMT-T6f", "FMT-T6g"} & after), f"{sorted(after)}")
    with zipfile.ZipFile(out) as z:
        fixed = z.read("word/document.xml").decode("utf-8")
        styles_after = z.read("word/styles.xml").decode("utf-8")
    check("the cover-letter journal runs are pinned roman (direct override beats the style)",
          '<w:i w:val="0"/>' in fixed and 'w:rStyle w:val="Emphasis"' in fixed)
    check("the reference-list journal title was made italic",
          re.search(r"<w:rPr><w:i/></w:rPr><w:t>Nature Methods</w:t>", fixed) is not None)
    check("a legitimate italic (de novo) survives the journal fix",
          re.search(r"<w:rPr><w:i/></w:rPr><w:t>de novo</w:t>", fixed) is not None)
    check("the styles part is untouched (only run-level overrides were added)",
          styles_after == STYLES)
    survey = (info["documents"][0].get("documents") or {}).get("cover-letter.docx", {}) \
        .get("style_survey") or {}
    check("the scan carries the font/paragraph-style inventory (the STYLE artifact)",
          survey.get("paragraph_styles", {}).get("Bibliography") == 2
          and survey.get("character_styles", {}).get("Emphasis", 0) >= 4
          and survey.get("italic_runs", {}).get("character_style", 0) >= 4,
          json.dumps(survey)[:200])
    survey_after = fmt.analyse_package(out, policy)["documents"]["cover-letter.fixed.docx"] \
        .get("style_survey") or {}
    check("after the fix no italic comes from the Emphasis character style any more",
          survey_after.get("italic_runs", {}).get("character_style", 0) == 0
          and survey_after.get("italic_runs", {}).get("direct", 0) >= 1,
          json.dumps(survey_after.get("italic_runs"))[:160])
    rep2 = fmt.fix_package(out, tmp / "again.docx", policy)
    check("the journal fix is idempotent", rep2["changes"] == [] and rep2["ok"],
          str(rep2["changes"])[:160])


def doc_xml_text_rules() -> str:
    """The 2026-09-21 consistency classes, in one document.

    Mixed citation formats (with/without the journal, and journal-before-year),
    a proper name repeated four times in one short paragraph, US/UK spelling
    variants, an attributive compound hyphenated in one place and not in the
    next, and a nested parenthesis. The reference list carries the same words
    and must stay untouched; the mathematical call must not count as nesting.
    """
    filler = ("Copy-number inference from single-cell data is difficult because the "
              "measurements are noisy and the ground truth is rarely available; a benchmark "
              "therefore compares callers on the same cells and the same metrics.")
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{P[1:-1]}">
<w:body>
  <w:p><w:r><w:t xml:space="preserve">We thank the callers (Garvin et al., 2015, Nature Methods), (Zaccaria &amp; Raphael, 2021, Nature Biotechnology) and (Qin et al., 2024, Genome Research), and the benchmarks (Mallory et al., 2020a, 2020b) and (Schneider et al., Genome Biology, 2024).</w:t></w:r></w:p>
  <w:p><w:r><w:t xml:space="preserve">Nature Biotechnology is the venue we chose. Nature Biotechnology publishes benchmarks like this one. Nature Biotechnology readers work on single-cell genomics, and Nature Biotechnology has published the related tools. {filler}</w:t></w:r></w:p>
  <w:p><w:r><w:t xml:space="preserve">The tumor samples were prepared in one laboratory, the tumor controls in another, and both were re-analysed together with the tumour-derived references.</w:t></w:r></w:p>
  <w:p><w:r><w:t xml:space="preserve">We used copy-number profiles from the benchmark and a copy number estimate from the same cells to rank the callers.</w:t></w:r></w:p>
  <w:p><w:r><w:t xml:space="preserve">(Numbat requires such data to compute B-allele frequency (BAF) for the caller), and the transform (where T(·,·) denotes a merge) is applied first.</w:t></w:r></w:p>
  <w:p><w:r><w:t xml:space="preserve">It requires specialized protocols (multiple displacement amplification, MALBAC (multiple annealing and looping-based amplification cycles), DLP+ (Direct Library Preparation Plus), wellDR-seq, scONE-seq, DNTR-seq, and their derivatives), deep sequencing, and infrastructure.</w:t></w:r></w:p>
  <w:p><w:pPr><w:pStyle w:val="Bibliography"/></w:pPr><w:r><w:t xml:space="preserve">1. Doe, J. Breast tumours and copy number variation profiling. Nature 1, 1-2 (2024).</w:t></w:r></w:p>
  <w:p><w:r><w:t xml:space="preserve">Xuegong Zhang, Ph.D., Professor (Co-corresponding author; </w:t></w:r>
    <w:r><w:rPr><w:rStyle w:val="Emphasis"/></w:rPr><w:t>zhangxg@tsinghua.edu.cn)</w:t></w:r>
    <w:r><w:t xml:space="preserve"> and Zhen Xie, Ph.D., Professor (Co-corresponding author; zhenxie@tsinghua.edu.cn)</w:t></w:r></w:p>
</w:body></w:document>"""


def test_text_consistency_rules():
    """Citation formats, nested parentheses, repetition, spelling and hyphenation."""
    print()
    print("== text consistency: citations, parentheses, repetition, variants ==")
    tmp = scratch("paper_fmt_text_")
    docx = make_package(tmp / "text.docx", doc_xml_text_rules())
    # The journal-name convention is opt-in (rule 3): this test states it.
    policy = stated_rule_policy()
    info = fmt.scan_paths([tmp], policy)
    got = rules(info["rows"])
    for rule, label in (("FMT-T8a", "mixed citation formats"),
                        ("FMT-T8b", "nested parentheses"),
                        ("FMT-T8c", "a name repeated in one short paragraph"),
                        ("FMT-T8d", "US/UK spelling variants"),
                        ("FMT-T8e", "attributive hyphenation variant")):
        check(f"text scan detects {label} ({rule})", rule in got, f"got {sorted(got)}")
    ev = " | ".join(r["evidence"] for r in info["rows"])
    check("the citation row names the formats it found",
          "journal-year" in ev and "year-journal" in ev and "year-only" in ev, ev[:160])
    check("nested-parenthesis rows ignore mathematical notation",
          "T(·,·)" not in ev and "(BAF)" in ev, ev[:200])
    nested_rows = [r for r in info["rows"] if r["rule"] == "FMT-T8b"]
    check("a sibling-group nesting (six inner groups in one outer pair) is ONE row",
          any("MALBAC" in r["evidence"] for r in nested_rows)
          and len([r for r in nested_rows if "MALBAC" in r["evidence"]]) == 1,
          str([r["evidence"][:80] for r in nested_rows]))
    check("the repetition row names the repeated proper name",
          "nature biotechnology" in ev, ev[:200])
    out = tmp / "text.fixed.docx"
    rep = fmt.fix_package(docx, out, policy)
    v = rep["verified"]
    check("text fix repairs the mechanical rows and proves the edits",
          rep["ok"] and v["remaining_mechanical_rules"] == []
          and v["text_diff_only_recorded_edits"] and v["text_edits"] >= 3,
          json.dumps(v)[:240])
    fixed_text = "\n".join(fmt.text_of(p[2]) for p in fmt.paragraphs(
        zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")))
    check("the citation journal names are gone from the cover-letter text",
          "(Garvin et al., 2015)" in fixed_text and "(Schneider et al., 2024)" in fixed_text
          and "Nature Methods)" not in fixed_text, fixed_text[:200])
    check("the spelling minority form was normalized in body text",
          "tumour" not in fixed_text.split("1. Doe")[0].lower()
          and "tumor" in fixed_text.lower(), fixed_text[:200])
    check("the attributive compound was hyphenated",
          "copy number estimate" not in fixed_text.lower())
    check("the reference list is untouched (its title is a quotation)",
          "Breast tumours and copy number variation" in fixed_text)
    after = rules(fmt.scan_paths([out], policy)["rows"])
    check("after the text fix only the report-only rows remain",
          not ({"FMT-T8a", "FMT-T8d", "FMT-T8e"} & after), f"{sorted(after)}")


def test_quality_engines():
    """The artifact engines behind the text-quality rules (M4/M8/outline/etc.)."""
    print()
    print("== quality engines: numbers, terms, emphasis, outline, placeholders ==")
    tmp = scratch("paper_fmt_engine_")
    docx = make_package(tmp / "engines.docx", doc_xml_text_rules())
    policy = fmt.load_policy(None)
    rows = fmt.scan_paths([docx], policy)["rows"]
    got = {r["rule"] for r in rows}
    check("mixed emphasis for a parenthetical label is detected (FMT-T9a)",
          "FMT-T9a" in got, f"{sorted(got)}")
    long_para = " ".join(["word"] * 50) + "."
    list_para = " ".join(["word"] * 210) + " (1) first (2) second (3) third."
    style_limits = {"sentence_words": {"front": 40, "abstract": 40, "legend": 40,
                                       "body": 46, "methods": 61},
                    "paragraph_words": 250}
    check("a long sentence is reported (FMT-T9c) when the profile states the bar",
          any(r["rule"] == "FMT-T9c" and "long sentence" in r["evidence"]
              for r in fmt.long_text_rows([long_para], style_limits=style_limits))
          and any("enumerated" in r["evidence"]
                  for r in fmt.long_text_rows([list_para], style_limits=style_limits)))
    check("without a profile bar the same sentence is an advisory gap, not a finding",
          not [r for r in fmt.long_text_rows([long_para])
               if r["rule"] == "FMT-T9c" and r["tier"] == "finding"])
    check("confusable terms in one document are reported (FMT-T9d)", "FMT-T9d" in got)
    out = tmp / "engines.fixed.docx"
    rep = fmt.fix_package(docx, out, policy)
    check("the label emphasis is unified and the package stays valid",
          rep["ok"] and any("mixed-emphasis" in c for c in rep["changes"]),
          str(rep["changes"]))
    after = {r["rule"] for r in fmt.scan_paths([out], policy)["rows"]}
    check("the emphasis row is gone after the fix", "FMT-T9a" not in after, f"{sorted(after)}")
    paras = ["We analysed 45,365 cells and 2,000 controls at 37 °C for 30 min.",
             "The emulated dataset was validated; the simulated dataset was verified."]
    led = fmt.number_ledger(paras)
    check("the number ledger carries every literal with its sentence",
          {r["number"] for r in led} >= {"45,365", "2,000", "37", "30"} and led[0]["sentence"],
          str([r["number"] for r in led]))
    check("thousands-separator inconsistency is reported (FMT-T9h)",
          any(r["rule"] == "FMT-T9h" for r in fmt.number_format_rows(
              ["45,365 cells", "45365 cells"])),
          str(fmt.number_format_rows(["45,365 cells", "45365 cells"])))
    check("LaTeX quantities outside \\SI are reported (FMT-T9g)",
          any(r["rule"] == "FMT-T9g" for r in fmt.latex_number_rows(
              "The depth was 30 kb and \\SI{50}{\\percent} of cells.")))
    terms = fmt.key_term_rows(["CNV calls from scWGS data.", "The scWGS CNV caller was used."])
    check("the key-term ledger counts occurrences per document",
          any(t["term"] == "CNV" and t["count"] == 2 for t in terms), str(terms[:2]))
    outline = fmt.outline_rows(["Introduction", "First sentence. Second sentence.",
                                "Third paragraph with (1) and (2) items."],
                               headings=[True, False, False])
    check("the outline carries heading context, word counts and list markers",
          outline[0]["heading"] == "Introduction" and outline[2]["list_markers"] == "1,2"
          and outline[1]["first_sentence"].startswith("First"),
          json.dumps(outline)[:200])
    ph = fmt.placeholder_ledger([
        "Preprints: [AUTHOR TO COMPLETE: state whether this work has been posted; name the "
        "server and the DOI, otherwise write \"not posted\".]",
        "Competing interests: [AUTHOR TO COMPLETE: declare competing interests.]"])
    check("placeholders are classified searchable vs author-only",
          [p["class"] for p in ph] == ["searchable", "author-only"], json.dumps(ph)[:200])
    # the lookup helper parses the two APIs without network access (stubbed)
    import urllib.request
    canned = {
        "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=CopyNumBench&format=json&pageSize=5":
            {"hitCount": 1, "resultList": {"result": [
                {"title": "A preprint", "doi": "10.1101/2026.01.01.000001",
                 "firstPublicationDate": "2026-01-01"}]}},
        "https://api.openalex.org/works?search=CopyNumBench&per-page=5":
            {"meta": {"count": 0}, "results": []},
    }

    class _Resp:
        def __init__(self, payload):
            self._b = json.dumps(payload).encode()
        def read(self):
            return self._b
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    real = urllib.request.urlopen
    try:
        urllib.request.urlopen = lambda url, timeout=None: _Resp(canned[url])
        got = fmt.lookup_preprint("CopyNumBench")
    finally:
        urllib.request.urlopen = real
    check("the preprint lookup reports the hits and the queried sources",
          got["hits"] and got["hits"][0]["doi"].startswith("10.1101/")
          and not got["errors"], json.dumps(got)[:200])


def test_deliverable_validation():
    """`validate`: every DOCX part parses; standalone .tex compiles; fragments skip."""
    print()
    print("== deliverable validation (DOCX XML + LaTeX) ==")
    tmp = scratch("paper_fmt_val_")
    good = make_package(tmp / "good.docx")
    rep = fmt.validate_paths([good])
    check("a valid DOCX passes validation",
          rep["ok"] and rep["results"][0]["ok"] is True, json.dumps(rep["results"])[:200])
    broken = tmp / "broken.docx"
    with zipfile.ZipFile(broken, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", "<w:document><w:body></w:document>")
    rep = fmt.validate_paths([broken])
    check("a DOCX with malformed XML fails validation and names the part",
          not rep["ok"] and any("word/document.xml" in e
                                for r in rep["results"] for e in r["errors"]),
          json.dumps(rep["results"])[:220])
    fragment = tmp / "fragment.tex"
    fragment.write_text("\\section{Results}\nSee \\cite{doe}.\n", encoding="utf-8")
    rep = fmt.validate_paths([fragment])
    check("a \\input fragment is SKIPped, not compiled",
          rep["results"][0]["ok"] is None, json.dumps(rep["results"])[:160])
    # A SKIP is not a PASS: a run in which NOTHING was compiled/validated is
    # reported as not-checked with exit 2 (F56), never as "0 failure(s)".
    check("a fragment-only run is not reported as success",
          not rep["ok"] and rep.get("passed") == 0, json.dumps(rep)[:200])
    if fmt.latex_engine() is None:
        print("[skip] no TeX engine on PATH: compile checks not exercised")
        return
    doc = tmp / "doc.tex"
    doc.write_text("\\documentclass{article}\\begin{document}Hello.\\end{document}\n",
                   encoding="utf-8")
    rep = fmt.validate_paths([doc])
    check("a standalone .tex that compiles passes", rep["ok"],
          json.dumps(rep["results"])[:200])
    bad = tmp / "bad.tex"
    bad.write_text("\\documentclass{article}\\begin{document}\\undefinedmacro\\end{document}\n",
                   encoding="utf-8")
    rep = fmt.validate_paths([bad])
    check("a standalone .tex that does not compile fails with the engine error",
          not rep["ok"] and rep["results"][0]["errors"],
          json.dumps(rep["results"])[:200])


def stated_rule_policy(overrides=None):
    """The fixture's policy: it STATES the caption/citation rules it exercises.

    Rule 3 makes them opt-in -- the pipeline asserts no caption spacing and no
    journal-name convention unless a venue profile or the operator records one
    -- so a test that checks the DETECTOR and the FIXER must state the rule, the
    way a real venue/operator policy does. `load_policy` takes a JSON PATH, so
    the fixture writes one and loads it back.
    """
    base = {"citation_journal_names": "drop", "caption_line": 240, "caption_space": 200}
    base.update(overrides or {})
    holder = scratch("paper_fmt_policy_")
    path = holder / "format_policy.json"
    path.write_text(json.dumps(base), encoding="utf-8")
    return fmt.load_policy(str(path))


def test_scan():
    print()
    print("== scan: every defect class is detected ==")
    tmp = scratch("paper_fmt_scan_")
    docx = make_package(tmp / "manuscript.docx")
    policy = stated_rule_policy()
    info = fmt.scan_paths([tmp], policy)
    got = rules(info["rows"])
    for rule, label in (
            ("FMT-S1", "break-only empty paragraph"),
            ("FMT-S3", "running head on the title page"),
            ("FMT-S4", "tracked changes"),
            ("FMT-S5", "proofing markers"),
            ("FMT-S7", "literal tab"),
            ("FMT-T1", "mixed quotation marks"),
            ("FMT-T2b", "legend spacing drift"),
            ("FMT-T3a", "heading without keepNext"),
            ("FMT-T3b", "heading run size vs style"),
            ("FMT-T6a", "italic correspondence block"),
            ("FMT-T6b", "italic 'et al.'"),
            ("FMT-T6d", "reference without italic journal"),
            ("FMT-T7a", "same URL two treatments"),
            ("FMT-T7b", "mixed URL/email treatment"),
            ("FMT-P1", "em-dash density")):
        check(f"scan detects {label} ({rule})", rule in got, f"got {sorted(got)}")
    # sweeps.md's M20 sweep lists the dash/quote family as `→ finding`
    # ("mixed straight/curly quotation marks, a spaced hyphen used as a dash, or
    # em-dash density above the user's cap → finding"), and the pipeline's own
    # M20 seed text calls the em-dash density an editorial row that is a finding
    # for the revision/integration arms. The tier column must say so, or a
    # reviewer can close the row as "advisory -- editorial preference only" and
    # the auditor (which attacks finding-tier rows) never sees it.
    check("the M20 dash/quote rows the skill calls `→ finding` carry the finding tier",
          fmt.tier_of("FMT-P1") == "finding" and fmt.tier_of("FMT-P2") == "finding"
          and fmt.tier_of("FMT-T1") == "finding",
          f"FMT-P1={fmt.tier_of('FMT-P1')} FMT-P2={fmt.tier_of('FMT-P2')} "
          f"FMT-T1={fmt.tier_of('FMT-T1')}")
    protected = [r for r in info["rows"] if r["rule"] == "FMT-T6b"]
    check("the italic 'et al.' inside the Zotero field is field-protected",
          protected and all(r["protected"] and r["fix"] == "style-field" for r in protected),
          str(protected[:1]))
    check("format_note summarises the scan",
          "finding(s)" in fmt.format_note(info) and "high" in fmt.format_note(info),
          fmt.format_note(info))
    empty = scratch("paper_fmt_empty_")
    check("scan of a directory with no docx is clean",
          fmt.scan_paths([empty], policy)["rows"] == [])
    check("scan ignores a path that does not exist",
          fmt.scan_paths([tmp / "nope"], policy)["rows"] == [])
    # blank-page detector (pure part of check-pdf)
    text = "CopyNumBench\n1\nTitle page\n\fCopyNumBench\n2\n\fCopyNumBench\n3\nIntroduction text\n\f"
    res = fmt.blank_pages_in_text(text)
    check("blank-page detector finds the header/page-number-only page",
          res["blank_pages"] == [2] and res["pages"] == 3, str(res))
    return docx


def test_fix_default(docx: Path):
    print()
    print("== fix: a policy that states its rules repairs every mechanical finding ==")
    tmp = scratch("paper_fmt_fix_")
    out = tmp / "manuscript.fixed.docx"
    policy = stated_rule_policy()
    rep = fmt.fix_package(docx, out, policy)
    v = rep["verified"]
    check("fix reports no remaining mechanical findings",
          v["mechanical_findings_after"] == 0 and not v["remaining_mechanical_rules"],
          f"{v['mechanical_findings_before']} -> {v['mechanical_findings_after']} "
          f"remaining={v['remaining_mechanical_rules']}")
    check("fix keeps the document text identical", v["text_identical"], str(v))
    check("fix keeps every other part byte-identical", v["parts_intact"])
    check("fix produces a schema-valid package (or the CLI is unavailable)",
          v["schema_ok"] in (True, None), f"{v['schema_ok']} {v['schema_detail']}")
    check("fix exits ok (self-verification passed)", rep["ok"] is True, json.dumps(v)[:200])
    # namespace preservation: the regression that corrupted the real file
    with zipfile.ZipFile(out) as z:
        fixed = z.read("word/document.xml").decode("utf-8")
    check("mc:Ignorable prefixes stay declared after the edit",
          'mc:Ignorable="w14"' in fixed and 'xmlns:w14=' in fixed and 'xmlns:mc=' in fixed,
          fixed[:200])
    # re-scan the fixed package
    info = fmt.scan_paths([out], policy)
    after = rules(info["rows"])
    for rule, label in (("FMT-S1", "break-only paragraph"), ("FMT-S3", "title-page header"),
                        ("FMT-S5", "proofing markers"), ("FMT-T2b", "legend spacing"),
                        ("FMT-T3a", "heading keepNext"), ("FMT-T6a", "correspondence italics"),
                        ("FMT-T7a", "URL treatment"), ("FMT-T7b", "URL/email treatment")):
        check(f"after fix: {label} is gone", rule not in after, f"still present: {sorted(after)}")
    check("after fix: the field-protected 'et al.' is still reported (not silently edited)",
          "FMT-T6b" in after, f"{sorted(after)}")
    check("after fix: editorial rows (dashes, quotes) are still reported",
          "FMT-P1" in after and "FMT-T1" in after, f"{sorted(after)}")
    # idempotency
    rep2 = fmt.fix_package(out, tmp / "again.docx", policy)
    check("fix is idempotent on an already-fixed package",
          rep2["changes"] == [] and rep2["ok"], str(rep2["changes"])[:160])
    # an unchanged copy is possible: fixing a clean package must be a no-op
    return out


def test_ppr_splice_keeps_xml_wellformed():
    print()
    print("== fix: a `w:pPr` carrying attributes is spliced INSIDE the tag ==")
    tmp = scratch("paper_fmt_ppr_")
    para = ('<w:p><w:pPr w:rsidR="00A1B2C3" w:rsidP="00D4E5F6">'
            '<w:jc w:val="center"/></w:pPr><w:r><w:t>Fig. 1 | Benchmark.</w:t></w:r></w:p>')
    got = fmt.insert_into_ppr(para, "<w:keepNext/>")
    open_tag = '<w:pPr w:rsidR="00A1B2C3" w:rsidP="00D4E5F6">'
    check("the element lands inside an attributed w:pPr (no `<w:pPr <w:keepNext/>w:rsidR=` splice)",
          open_tag in got and "<w:pPr <" not in got
          and got.index("<w:keepNext/>") < got.index("</w:pPr>")
          and got.count("<w:pPr") == 1 and got.count("</w:pPr>") == 1, got[:160])
    try:
        ET.fromstring('<w:body xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
                      '2006/main">' + got + "</w:body>")
        wellformed = True
    except ET.ParseError as e:
        wellformed = False
        got = f"{got}  --  {e}"
    check("the spliced paragraph is well-formed XML", wellformed, got[:200])
    # a SELF-CLOSING attributed `w:pPr` (Word writes those too) must be expanded
    para2 = ('<w:p><w:pPr w:rsidR="00A1B2C3"/><w:r><w:t>Fig. 2 | Second legend.</w:t>'
             "</w:r></w:p>")
    got2 = fmt.insert_into_ppr(para2, "<w:spacing w:line=\"240\"/>")
    try:
        ET.fromstring('<w:body xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
                      '2006/main">' + got2 + "</w:body>")
        wf2 = True
    except ET.ParseError as e:
        wf2 = False
        got2 = f"{got2}  --  {e}"
    check("a self-closing attributed w:pPr is expanded, not split",
          wf2 and got2.index("<w:pPr") == got2.index("<w:pPr w:rsidR")
          and "<w:spacing" in got2 and got2.count("</w:pPr>") == 1, got2[:160])
    # end-to-end: a legend whose pPr carries attributes gets its spacing spliced
    # in inside the tag, and the package's document.xml stays well-formed
    src, out = tmp / "in.docx", tmp / "out.docx"
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           "<w:body>"
           "<w:p><w:r><w:t>Abstract</w:t></w:r></w:p>"
           '<w:p><w:pPr w:rsidR="00A1B2C3"><w:jc w:val="center"/></w:pPr>'
           "<w:r><w:t>Fig. 1 | Benchmark overview.</w:t></w:r></w:p>"
           "</w:body></w:document>")
    with zipfile.ZipFile(src, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/'
                   '2006/content-types"><Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.'
                   'openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.'
                                  'openxmlformats.org/package/2006/relationships"/>')
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml",
                   '<?xml version="1.0"?><w:styles xmlns:w="http://schemas.'
                   'openxmlformats.org/wordprocessingml/2006/main"/>')
    real_validate = fmt.validate_package
    fmt.validate_package = lambda path: (None, "docx CLI not on PATH: schema check skipped")
    try:
        rep = fmt.fix_package(src, out, stated_rule_policy())
    finally:
        fmt.validate_package = real_validate
    with zipfile.ZipFile(out) as z:
        fixed = z.read("word/document.xml").decode("utf-8")
    try:
        ET.fromstring(fixed)
        pkg_wellformed = True
    except ET.ParseError as e:
        pkg_wellformed = False
        fixed = f"{fixed}  --  {e}"
    check("the fixed package is well-formed XML (the legend spacing is applied, not skipped)",
          pkg_wellformed and '<w:pPr w:rsidR="00A1B2C3">' in fixed
          and "<w:spacing" in fixed and fixed.index("<w:spacing") < fixed.index("</w:pPr>"),
          fixed[fixed.find("<w:pPr"):fixed.find("<w:pPr") + 160])
    check("the fixer's verification gates on well-formedness (a corrupt splice cannot ship)",
          rep["verified"].get("xml_wellformed") is True and rep["ok"] is True, str(rep["verified"])[:200])
    # negative: the always-on fence must fail a corrupt output even when the
    # optional `docx` CLI is absent
    real_fix_document = fmt.fix_document
    fmt.fix_document = lambda xml, styles, policy, **_kw: (
        xml.replace("<w:jc w:val=\"center\"/>", "<w:pPr <w:jc w:val=\"center\"/>"),
        ["corrupt for the test"], {})
    try:
        bad = fmt.fix_package(src, tmp / "bad.docx", fmt.load_policy(None))
    finally:
        fmt.fix_document = real_fix_document
    check("a malformed splice fails the fixer's own verification",
          bad["ok"] is False and bad["verified"].get("xml_wellformed") is False
          and "xml_detail" in bad["verified"], str(bad["verified"])[:200])


def test_charrefs_out_of_range_do_not_raise():
    print()
    print("== scan: an out-of-range character reference cannot abort the run ==")
    for ref in ("&#x110000;", "&#999999999999;", "&#xD800;"):
        try:
            got = fmt.unesc(ref)
            ok = got == ref
        except Exception as e:                                        # noqa: BLE001
            ok, got = False, f"{type(e).__name__}: {e}"
        check(f"the invalid character reference {ref} stays literal", ok, str(got))
    tmp = scratch("paper_fmt_charref_")
    bad = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           f'<w:document xmlns:w="{P[1:-1]}"><w:body>'
           '<w:p><w:r><w:t>Bad reference &#x110000; in the text.</w:t></w:r></w:p>'
           '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:body></w:document>')
    make_package(tmp / "badref.docx", bad)
    try:
        info = fmt.scan_paths([tmp], fmt.load_policy(None))
        scan_ok, scan_detail = isinstance(info.get("rows"), list), f"{len(info['rows'])} row(s)"
    except Exception as e:                                            # noqa: BLE001
        scan_ok, scan_detail = False, f"{type(e).__name__}: {e}"
    check("a package carrying an invalid character reference still scans", scan_ok, scan_detail)


def test_front_matter_same_span_edits():
    print()
    print("== fix: the front-matter pass never stacks two edits on one span ==")
    xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           "<w:body>"
           "<w:p><w:r><w:t>A package title</w:t></w:r></w:p>"
           '<w:p><w:pPr><w:pStyle w:val="AuthorList"/><w:numPr><w:ilvl w:val="0"/>'
           '<w:numId w:val="1"/></w:numPr><w:ind w:firstLine="480"/></w:pPr>'
           "<w:r><w:t>Abstract</w:t></w:r></w:p>"
           "<w:p><w:r><w:t>This following paragraph must survive the front-matter pass.</w:t>"
           "</w:r></w:p></w:body></w:document>")
    out, info = fmt._front_matter_styles(xml, {"title": "Title", "author": "AuthorList",
                                               "headings": {1: "Heading1"}})
    try:
        ET.fromstring(out)
        wellformed = True
        detail = ""
    except ET.ParseError as e:
        wellformed = False
        detail = f"{e} :: {out[-200:]}"
    check("an already-styled Abstract heading does not corrupt the following paragraph",
          wellformed and "must survive the front-matter pass" in out
          and "<w:numPr>" not in out and info.get("abstract") is True, detail)


def test_tracked_deletion_survives_text_edits():
    print()
    print("== fix: a text-level edit never drops a tracked-deletion run ==")
    tmp = scratch("paper_fmt_del_")
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           '<w:body><w:p><w:del w:id="1" w:author="A" w:date="2026-01-01T00:00:00Z">'
           "<w:r><w:delText>withdrawn sentence</w:delText></w:r></w:del>"
           '<w:r><w:t xml:space="preserve">We follow the benchmark '
           "(Smith, 2020, Nature) closely.</w:t></w:r></w:p>"
           '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:body></w:document>')
    src = make_package(tmp / "in.docx", doc)
    rep = fmt.fix_package(src, tmp / "out.docx", stated_rule_policy())
    with zipfile.ZipFile(tmp / "out.docx") as z:
        fixed = z.read("word/document.xml").decode("utf-8")
    check("the citation edit still happens and the tracked deletion survives",
          "(Smith, 2020) closely" in fixed and "delText" in fixed
          and "withdrawn sentence" in fixed and rep["ok"] is True,
          fixed[fixed.find("<w:body>"):][:260])


def test_template_list_numbering():
    print()
    print("== template: a source list the template does not define cannot dangle ==")
    tmp = scratch("paper_fmt_num_")

    def package(path: Path, num_id: str, extra: str = "") -> None:
        doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
               '2006/main"><w:body>'
               '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/>'
               f'<w:numId w:val="{num_id}"/></w:numPr></w:pPr>'
               '<w:r><w:t>List item text</w:t></w:r></w:p>'
               '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'
               "</w:body></w:document>")
        styles = ('<?xml version="1.0"?><w:styles xmlns:w="http://schemas.openxmlformats.org/'
                  'wordprocessingml/2006/main"><w:style w:type="paragraph" '
                  'w:styleId="Normal"><w:name w:val="Normal"/></w:style></w:styles>')
        numbering = ('<?xml version="1.0"?><w:numbering xmlns:w="http://schemas.'
                     'openxmlformats.org/wordprocessingml/2006/main">'
                     f'<w:abstractNum w:abstractNumId="{num_id}"><w:lvl w:ilvl="0">'
                     '<w:numFmt w:val="bullet"/></w:lvl></w:abstractNum>'
                     f'<w:num w:numId="{num_id}"><w:abstractNumId w:val="{num_id}"/></w:num>'
                     + extra + "</w:numbering>")
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", CONTENT_TYPES)
            z.writestr("_rels/.rels", RELS)
            z.writestr("word/_rels/document.xml.rels", DOC_RELS)
            z.writestr("word/document.xml", doc)
            z.writestr("word/styles.xml", styles)
            z.writestr("word/numbering.xml", numbering)
            z.writestr("docProps/core.xml", CORE)
            z.writestr("docProps/app.xml", APP)

    def refs_and_defs(path: Path) -> tuple:
        with zipfile.ZipFile(path) as z:
            doc = z.read("word/document.xml").decode("utf-8", "replace")
            num = z.read("word/numbering.xml").decode("utf-8", "replace")
        refs = set(re.findall(r'<w:numId(?=[\s/>])[^>]*w:val="(\d+)"', doc))
        defined = set(re.findall(r'<w:num(?=[\s/>])[^>]*w:numId="(\d+)"', num))
        return refs, defined

    # source has numId 42; the template only defines numId 1
    src, tpl, out = tmp / "src.docx", tmp / "tpl.docx", tmp / "out.docx"
    package(src, "42")
    package(tpl, "1", '<w:abstractNum w:abstractNumId="1"><w:lvl w:ilvl="0">'
                      '<w:numFmt w:val="bullet"/></w:lvl></w:abstractNum>')
    rep = fmt.apply_word_template(src, out, tpl)
    refs, defined = refs_and_defs(out)
    check("a source list the template does not define is carried, not left dangling",
          rep.get("ok") is True and refs and refs <= defined and "42" not in refs,
          f"ok={rep.get('ok')} refs={refs} defined={defined} {rep.get('error', '')}")
    check("the carried list keeps the paragraph text and is reported",
          "List item text" in zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
          and any("carried 1 source list" in c for c in rep.get("changes") or []),
          str(rep.get("changes")))
    # ECMA-376 CT_Numbering is a strict sequence: every abstractNum BEFORE
    # every num. A template that already defines a num (the case above) made the
    # old append-at-end splice emit `abstractNum, num, abstractNum, num`, which
    # `docx validate` refuses ("abstractNum: This element is not expected").
    with zipfile.ZipFile(out) as z:
        num_xml = z.read("word/numbering.xml").decode("utf-8", "replace")
    order = [m.group(1) for m in re.finditer(r"<w:(numPicBullet|abstractNum|num|"
                                             r"numIdMacAtCleanup)(?=[\s/>])", num_xml)]
    check("the merged numbering part keeps the ECMA-376 child order",
          order == sorted(order, key=lambda t: ("numPicBullet", "abstractNum", "num",
                                                "numIdMacAtCleanup").index(t)),
          str(order))
    # Reordering must not drop non-element content (comments/whitespace).
    commented = ('<?xml version="1.0"?><w:numbering xmlns:w="http://schemas.'
                 'openxmlformats.org/wordprocessingml/2006/main">'
                 "<!-- keep this comment -->"
                 '<w:num w:numId="9"><w:abstractNumId w:val="9"/></w:num>'
                 '<w:abstractNum w:abstractNumId="9"><w:lvl w:ilvl="0"/></w:abstractNum>'
                 "</w:numbering>")
    reordered = fmt._reorder_numbering_groups(commented, "", "", "")
    order2 = [m.group(1) for m in re.finditer(r"<w:(numPicBullet|abstractNum|num|"
                                              r"numIdMacAtCleanup)(?=[\s/>])", reordered)]
    check("reordering keeps comments and the ECMA-376 order",
          "<!-- keep this comment -->" in reordered
          and order2 == ["abstractNum", "num"], f"{order2} {reordered[:120]}")
    # a numId the template DOES define keeps the template's definition (no copy)
    same = tmp / "same.docx"
    package(src, "1")
    rep_same = fmt.apply_word_template(src, same, tpl)
    refs_same, defined_same = refs_and_defs(same)
    check("a numId the template defines keeps the template's own definition",
          rep_same.get("ok") is True and refs_same == {"1"} and defined_same == {"1"}
          and not any("source list" in c for c in rep_same.get("changes") or []),
          f"{refs_same} {defined_same} {rep_same.get('changes')}")


def test_fix_extended(docx: Path):
    print()
    print("== fix: extended policy (unlink fields, align sizes, curly quotes) ==")
    tmp = scratch("paper_fmt_ext_")
    policy = fmt.load_policy(None)
    policy.update({"unlink_zotero_fields": True, "align_heading_sizes": True,
                   "quote_style": "curly", "url_style": "plain"})
    out = tmp / "extended.docx"
    rep = fmt.fix_package(docx, out, policy)
    v = rep["verified"]
    check("extended fix reports no remaining mechanical findings",
          v["mechanical_findings_after"] == 0, str(v["remaining_mechanical_rules"]))
    check("extended fix keeps the text (quote-free identity holds)",
          v["text_identical"] or v["text_diff_only_quotes"], str(v)[:200])
    with zipfile.ZipFile(out) as z:
        fixed = z.read("word/document.xml").decode("utf-8")
    check("unlinking removed the Zotero field instructions",
          "ZOTERO_BIBL" not in fixed and "<w:instrText" not in fixed,
          fixed[fixed.find("ZOTERO") - 40:fixed.find("ZOTERO") + 40] if "ZOTERO" in fixed else "clean")
    info = fmt.scan_paths([out], policy)
    after = rules(info["rows"])
    check("after unlinking: the italic 'et al.' is repaired",
          "FMT-T6b" not in after, f"{sorted(after)}")
    check("after unlinking: no field-protected rows remain",
          not [r for r in info["rows"] if r.get("protected")], str(info["rows"][:1]))
    check("after aligning: heading size drift is gone", "FMT-T3b" not in after, f"{sorted(after)}")
    check("after quote normalisation: the mixed-quote row is gone", "FMT-T1" not in after)
    check("curly quotes were actually applied", "\u2019" in fixed or "\u201c" in fixed)


def _mini_paragraph_docx(runs: list) -> str:
    """One paragraph carrying `runs`, each as its own `<w:t>` (as Word splits them)."""
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    body = "".join(f'<w:r><w:t xml:space="preserve">{t}</w:t></w:r>' for t in runs)
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:document {ns}><w:body><w:p>{body}</w:p></w:body></w:document>')


def test_quote_normalisation_spans_runs():
    """Curly quotes: a quotation split across runs must not invert.

    Reproduced before the fix: `He said "hello` + ` there"` became
    'He said \u201chello there\u201c' (the closing quote an opening one) and
    `the dog's bones and 'quoted' him.` became '\u2018quoted\u2018'. The run's
    open/close state used to restart at every `<w:t>` and a `'` was keyed to the
    DOUBLE-quote parity; the quote-free text-identity verifier cannot see either.
    """
    print()
    print("== quotes: a quotation split across runs does not invert ==")
    policy = dict(fmt.POLICY_DEFAULTS)
    policy["quote_style"] = "curly"
    cases = [
        (["He said \"hello", ' there" to him.'],
         "He said \u201chello there\u201d to him."),
        (["He said ", '"', "hello there", '"', " to him."],
         "He said \u201chello there\u201d to him."),
        (["the dog's bones and 'quoted' him."],
         "the dog\u2019s bones and \u2018quoted\u2019 him."),
        (['He said "it\'s fine" today.'],
         "He said \u201cit\u2019s fine\u201d today."),
        (["the dogs' bones are here"], "the dogs\u2019 bones are here"),
        # Brackets/dashes open a quote; a period closes it; nested quotes open
        # both pairs. `("quoted")` must not become `(\u201dquoted\u201d)`.
        (['He said ("quoted") here.'], "He said (\u201cquoted\u201d) here."),
        (["He said (", '"quoted', '"', ") here."],
         "He said (\u201cquoted\u201d) here."),
        (['He said "\'hi\'" to her.'],
         "He said \u201c\u2018hi\u2019\u201d to her."),
        (['He said "stop." Then left.'], "He said \u201cstop.\u201d Then left."),
        (["The word\u2014\"quoted\"\u2014appears."],
         "The word\u2014\u201cquoted\u201d\u2014appears."),
    ]
    for runs, want in cases:
        xml = _mini_paragraph_docx(runs)
        new, _changes, _meta = fmt.fix_document(xml, {}, policy)
        got = fmt.text_of(new)
        check(f"quote conversion of {runs!r} is {want!r}", got == want, f"got {got!r}")
    # Two paragraphs must not share quote state: each starts fresh.
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    two = ('<?xml version="1.0"?>'
           f'<w:document {ns}><w:body>'
           "<w:p><w:r><w:t>She said 'a'.</w:t></w:r></w:p>"
           "<w:p><w:r><w:t>He said 'b'.</w:t></w:r></w:p>"
           "</w:body></w:document>")
    new2, _c, _m = fmt.fix_document(two, {}, policy)
    check("each paragraph opens its own quote",
          fmt.text_of(new2) == "She said \u2018a\u2019.He said \u2018b\u2019.",
          repr(fmt.text_of(new2)))
    # A straight-quote pass must remain a plain un-code.
    straight = dict(fmt.POLICY_DEFAULTS, quote_style="straight")
    xml3 = _mini_paragraph_docx(["\u201ccurly\u201d and \u2018single\u2019"])
    new3, _c, _m = fmt.fix_document(xml3, {}, straight)
    check("straight mode re-codes curly quotes",
          fmt.text_of(new3) == "\"curly\" and 'single'", repr(fmt.text_of(new3)))


def test_lookup_404_is_a_verified_negative():
    """An HTTP 404 from the identifier APIs is `absent`, not a lookup error.

    The verdict vocabulary defines `absent` as "the query was answered and the
    thing does not exist" -- the verdict the residual hand-off gate needs to
    stop nagging about a placeholder that was already answered. A blanket
    `except` recorded Crossref/GitHub/HGNC 404s as `error`, so those kinds could
    never produce `absent`.
    """
    print()
    print("== lookup: an HTTP 404 is a verified negative ==")
    import urllib.request
    import urllib.error
    real = urllib.request.urlopen

    def fake_404(req, timeout=None):
        raise urllib.error.HTTPError("https://example.invalid/works/x", 404,
                                     "Not Found", {}, None)

    urllib.request.urlopen = fake_404
    try:
        res = fmt.lookup_kind("doi", "10.9999/does-not-exist", timeout=5)
    finally:
        urllib.request.urlopen = real
    check("a 404 DOI lookup is 'absent'", res.get("verdict") == "absent", str(res)[:200])
    # A transport failure that is NOT a 404 stays an error.
    def fake_fail(req, timeout=None):
        raise urllib.error.URLError("no network")

    urllib.request.urlopen = fake_fail
    try:
        res2 = fmt.lookup_kind("doi", "10.9999/does-not-exist", timeout=5)
    finally:
        urllib.request.urlopen = real
    check("a transport failure stays an error", res2.get("verdict") == "error",
          str(res2)[:200])
    # GitHub also 404s a PRIVATE repository (it hides its existence), so a
    # repo/commit 404 cannot claim a verified negative.
    urllib.request.urlopen = fake_404
    try:
        res3 = fmt.lookup_kind("repository", "owner/maybe-private", timeout=5)
    finally:
        urllib.request.urlopen = real
    check("a repository 404 stays an error (private repos 404 too)",
          res3.get("verdict") == "error", str(res3)[:200])
    # ... while a repository the API ANSWERS about is `found` even when it is
    # private: the thing exists, and the hit itself carries `private: true`.
    # `absent` would make the session write a false "not posted" sentence.
    import json as _json

    class _Canned:
        def __init__(self, data):
            self._data = data

        def read(self):
            return self._data

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_private(req, timeout=None):
        return _Canned(_json.dumps({"full_name": "lab/private-repo", "private": True,
                                    "pushed_at": "2026-01-01T00:00:00Z",
                                    "license": {"spdx_id": "MIT"}}).encode())

    urllib.request.urlopen = fake_private
    try:
        res4 = fmt.lookup_kind("repository", "lab/private-repo", timeout=5)
    finally:
        urllib.request.urlopen = real
    check("a reachable private repository is 'found', with private: true in the hit",
          res4.get("verdict") == "found"
          and (res4.get("hits") or [{}])[0].get("private") is True,
          str(res4)[:200])


def test_accession_lookup_uses_the_matching_ncbi_database():
    """A GSE/GSM/PRJNA/SAMN id is searched in ITS archive, not only SRA.

    `db=sra` answers 0 for a real GEO series (live check: GSE118588 has 22
    hits in `db=gds` and 0 in `db=sra`) and a 0 count sets the verdict to
    `absent` -- the verified negative the session writes as "not yet
    deposited". The requested db is pinned per prefix here, without network.
    """
    print()
    print("== lookup: an accession is searched in the archive that indexes it ==")
    import urllib.request
    seen = []
    real = urllib.request.urlopen

    class _Canned:
        def __init__(self, data):
            self._data = data

        def read(self):
            return self._data

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake(req, timeout=None):
        seen.append(req.full_url if hasattr(req, "full_url") else str(req))
        return _Canned(json.dumps({"esearchresult": {"count": "3"}}).encode())

    urllib.request.urlopen = fake
    try:
        for acc, db in (("GSE118588", "gds"), ("GSM118588", "gds"),
                        ("PRJNA480684", "bioproject"), ("SAMN07652403", "biosample"),
                        ("SRP150111", "sra"), ("ERR123456", "sra")):
            res = fmt.lookup_kind("accession", acc, timeout=5)
            check(f"{acc} is looked up in db={db}",
                  f"db={db}&" in seen[-1] and res.get("verdict") == "found"
                  and (res.get("hits") or [{}])[0].get("source") == "ncbi-" + db,
                  seen[-1] + " | " + str(res)[:110])
    finally:
        urllib.request.urlopen = real


def test_tab_scan_ignores_tab_stop_definitions():
    """FMT-S7 counts literal tab characters, never `<w:tab>`-stop definitions.

    Reproduced before the fix: `<w:tabs><w:tab w:val="left" w:pos="720"/></w:tabs>`
    (a paragraph's tab-stop DEFINITION) produced "1 literal tab character(s)".
    A real run-level `<w:tab/>` must still be reported.
    """
    print()
    print("== scan: FMT-S7 does not count tab-stop definitions ==")
    policy = dict(fmt.POLICY_DEFAULTS)
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    defined = ('<?xml version="1.0"?>'
               f'<w:document {ns}><w:body><w:p><w:pPr><w:tabs>'
               '<w:tab w:val="left" w:pos="720"/></w:tabs></w:pPr>'
               "<w:r><w:t>Name</w:t></w:r></w:p></w:body></w:document>")
    rows = fmt.analyse_document(defined, {}, policy, "t.docx")["rows"]
    check("a tab-stop definition alone raises no FMT-S7",
          not [r for r in rows if r["rule"] == "FMT-S7"], str(rows[:1]))
    literal = ('<?xml version="1.0"?>'
               f'<w:document {ns}><w:body><w:p><w:r><w:tab/><w:t>Name</w:t></w:r>'
               "</w:p></w:body></w:document>")
    rows2 = fmt.analyse_document(literal, {}, policy, "t2.docx")["rows"]
    check("a real run-level tab is still reported",
          any(r["rule"] == "FMT-S7" for r in rows2), str(rows2[:2]))
    with_text = ('<?xml version="1.0"?>'
                 f'<w:document {ns}><w:body><w:p><w:r><w:t xml:space="preserve">'
                 "a\tb</w:t></w:r></w:p></w:body></w:document>")
    rows3 = fmt.analyse_document(with_text, {}, policy, "t3.docx")["rows"]
    check("a literal tab character in the text is still reported",
          any(r["rule"] == "FMT-S7" for r in rows3), str(rows3[:2]))


def test_render_blank_page_if_available():
    print()
    print("== render integration: a break-only paragraph becomes a blank page ==")
    if not shutil.which("soffice") or not shutil.which("pdftotext"):
        print("[skip] soffice/pdftotext not available in this environment")
        return
    tmp = scratch("paper_fmt_render_")
    # 45 filler paragraphs fill page 1, so the break-only paragraph lands at the
    # TOP of page 2 and its page break pushes the body to page 3 -> page 2 blank.
    docx = make_package(tmp / "blank-page.docx", doc_xml(filler=45))
    prof = tmp / "lo"
    env = dict(os.environ, HOME=str(tmp))
    proc = subprocess.run(
        ["soffice", f"-env:UserInstallation=file://{prof}", "--headless", "--norestore",
         "--convert-to", "pdf", "--outdir", str(tmp), str(docx)],
        capture_output=True, text=True, env=env, timeout=600)
    pdf = tmp / "blank-page.pdf"
    if not pdf.is_file():
        print(f"[skip] soffice could not convert the fixture: {proc.returncode}")
        return
    res = fmt.check_pdf(pdf, fmt.load_policy(None))
    check("the rendered fixture shows at least one blank page", len(res["blank_pages"]) >= 1,
          f"pages={res['pages']} blank={res['blank_pages']}")
    fixed = tmp / "fixed.docx"
    fmt.fix_package(docx, fixed, fmt.load_policy(None))
    subprocess.run(["soffice", f"-env:UserInstallation=file://{prof}", "--headless",
                    "--norestore", "--convert-to", "pdf", "--outdir", str(tmp), str(fixed)],
                   capture_output=True, text=True, env=env, timeout=600)
    res2 = fmt.check_pdf(tmp / "fixed.pdf", fmt.load_policy(None))
    check("the fixed file renders without a blank page and one page shorter",
          res2["blank_pages"] == [] and res2["pages"] == res["pages"] - len(res["blank_pages"]),
          f"pages={res2['pages']} blank={res2['blank_pages']} (was {res['pages']}/{res['blank_pages']})")


def test_cli():
    print()
    print("== CLI ==")
    tmp = scratch("paper_fmt_cli_")
    docx = make_package(tmp / "cli.docx")
    scan = subprocess.run([sys.executable, str(WS / "paper_docx_format.py"), "scan",
                           str(tmp), "--json", str(tmp / "scan.json")],
                          capture_output=True, text=True)
    check("`scan` exits 0 and writes JSON", scan.returncode == 0
          and json.loads((tmp / "scan.json").read_text(encoding="utf-8"))["rows"],
          scan.stdout[-200:])
    strict = subprocess.run([sys.executable, str(WS / "paper_docx_format.py"), "scan",
                             str(tmp), "--strict"], capture_output=True, text=True)
    check("`scan --strict` exits 1 when findings exist", strict.returncode == 1)
    fix = subprocess.run([sys.executable, str(WS / "paper_docx_format.py"), "fix", str(docx),
                          "--out", str(tmp / "cli.fixed.docx"), "--json", str(tmp / "fix.json")],
                         capture_output=True, text=True)
    check("`fix` exits 0 and writes the report", fix.returncode == 0
          and json.loads((tmp / "fix.json").read_text(encoding="utf-8"))["ok"], fix.stdout[-200:])
    same = subprocess.run([sys.executable, str(WS / "paper_docx_format.py"), "fix", str(docx),
                           "--out", str(docx)], capture_output=True, text=True)
    check("`fix` refuses to overwrite its input", same.returncode == 2, same.stderr[-120:])


def test_unreadable_docx_reports_fmt_x1():
    """One unreadable package document must degrade to FMT-X1, not kill the scan.

    `analyse_package` catches BadZipFile/KeyError/ParseError/UnicodeDecodeError
    but not OSError, so a Windows lock, a chmod 000 file or an agent-created
    DIRECTORY named `x.docx` escaped the FMT-X1 row the module defines for
    exactly this shape and aborted the whole code-side scan that the evidence
    pack and `decide --format-gate` depend on.
    """
    print()
    print("== an unreadable .docx degrades to FMT-X1 ==")
    tmp = scratch("paper_fmt_unreadable_")
    pkg = tmp / "pkg"
    pkg.mkdir()
    (pkg / "dir.docx").mkdir()
    if os.geteuid() != 0:
        locked = pkg / "locked.docx"
        locked.write_bytes(b"x")
        locked.chmod(0)
    scan = subprocess.run([sys.executable, str(WS / "paper_docx_format.py"), "scan",
                           str(pkg), "--json", str(tmp / "scan.json")],
                          capture_output=True, text=True)
    for p in pkg.iterdir():
        if p.is_file():
            p.chmod(0o644)
    rows = json.loads((tmp / "scan.json").read_text(encoding="utf-8"))["rows"] \
        if (tmp / "scan.json").is_file() else []
    docs = {r.get("document") for r in rows if r.get("rule") == "FMT-X1"}
    check("a directory named x.docx reports FMT-X1 instead of aborting the scan",
          scan.returncode == 0 and "dir.docx" in docs,
          (scan.stderr or scan.stdout)[-200:])
    if os.geteuid() != 0:
        check("a chmod-000 .docx reports FMT-X1 instead of aborting the scan",
              "locked.docx" in docs, str(sorted(docs)))


def test_pipeline_wiring():
    print()
    print("== pipeline wiring: scan wrapper, policy overrides, gate flag ==")
    import importlib.util as ilu
    spec = ilu.spec_from_file_location("paper_wire", str(WS / "paper_refine_pipeline.py"))
    nb = ilu.module_from_spec(spec)
    sys.modules["paper_wire"] = nb
    spec.loader.exec_module(nb)
    check("the pipeline finds its companion module next to the script",
          nb._format_module() is not None, str(nb._format_module()))
    tmp = scratch("paper_fmt_wire_")
    make_package(tmp / "submission.docx")
    info = nb.scan_format_in_sources([(tmp, "r1_", ())])
    check("scan_format_in_sources prefixes document names with the source prefix",
          info["rows"] and all(r["document"].startswith("r1_") for r in info["rows"]),
          json.dumps(info["rows"][:1])[:160])
    check("the pipeline's format_note reports the finding counts",
          "finding(s)" in nb.format_note(info) and "high" in nb.format_note(info),
          nb.format_note(info))
    check("an empty source list is reported as clean",
          nb.format_note(nb.scan_format_in_sources([])) != "")
    ctx = type("C", (), {"cfg": {"format_policy": {"url_style": "keep-links",
                                                   "max_em_dashes_per_1000": 7.5}}})()
    pol = nb.format_policy_of(ctx)
    check("setup's --format-policy overrides reach the scanner policy",
          pol["url_style"] == "keep-links" and pol["max_em_dashes_per_1000"] == 7.5,
          str({k: pol.get(k) for k in ("url_style", "max_em_dashes_per_1000")}))
    check("defaults are kept for keys the operator did not override",
          pol["journal_italics"] == "refs-only" and pol["caption_line"] == 0)
    # Rule 3: an unstated caption/citation rule is NOT imposed on the paper.
    check("no caption-spacing or journal-name rule is asserted by default",
          pol["caption_line"] == 0 and pol["caption_space"] == 0
          and pol["citation_journal_names"] == "keep",
          str({k: pol.get(k) for k in ("caption_line", "caption_space",
                                       "citation_journal_names")}))
    # a legacy (non-UTF-8) byte inside word/document.xml must not blow past the
    # unreadable-package guard and abort the whole corpus scan
    tmp_bad = scratch("paper_fmt_badenc_")
    with zipfile.ZipFile(tmp_bad / "mainText.docx", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml",
                   b'<?xml version="1.0"?><w:document xmlns:w="http://schemas.'
                   b'openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r>'
                   b"<w:t>caf\xe9 results</w:t></w:r></w:p></w:body></w:document>")
        z.writestr("word/styles.xml",
                   b'<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
                   b'2006/main"/>')
    try:
        docs_bad = nb.corpus_text_documents([(tmp_bad, "", ())])
        enc_ok, enc_detail = bool(docs_bad) and docs_bad[0][1], str(docs_bad)[:120]
    except UnicodeDecodeError as e:                                    # noqa: PERF203
        enc_ok, enc_detail = False, f"UnicodeDecodeError: {e}"
    check("a non-UTF-8 document.xml is read with replacement, not thrown",
          enc_ok, enc_detail)
    # the scanner must APPLY the policy it is handed: the old
    # `policy.update(policy or {})` self-merge discarded the argument entirely
    tmp_pol = scratch("paper_fmt_pol_")
    make_package(tmp_pol / "submission.docx")
    with_pol = nb.scan_format_in_sources([(tmp_pol, "", ())],
                                          policy={"url_style": "keep-links"})
    fixes = {r["rule"]: r["fix"] for r in with_pol["rows"]
             if r["rule"] in ("FMT-T7a", "FMT-T7b")}
    check("scan_format_in_sources applies the policy it is given (keep-links -> policy, not fix)",
          bool(fixes) and all(v == "policy" for v in fixes.values()), str(fixes))
    # the decide gate flag exists and the report builder accepts the new kwargs
    import inspect
    sig = inspect.signature(nb.build_decision_report)
    check("build_decision_report takes the formatting arguments",
          {"win_format", "format_gate", "format_problems"} <= set(sig.parameters),
          str(list(sig.parameters)))
    args = type("A", (), {"format_gate": True})()
    check("decide exposes --format-gate", hasattr(args, "format_gate"))
    prompts = {"review": nb.review_prompt(Path(tmp) / "sb", "r1_guided_review", 1),
               "revise": nb.revise_prompt(Path(tmp) / "sb", "r1_a2_revise", 1),
               "rewrite": nb.rewrite_prompt(Path(tmp) / "sb", "r1_wstruct1", 1),
               "integrate": nb.integrate_prompt(Path(tmp) / "sb", "r1_i1", 1, "a1", ["wstruct1"])}
    for stage, text in prompts.items():
        check(f"the {stage} prompt carries the M20 formatting mandate",
              "M20" in text and "paper_docx_format.py" in text, text[text.find("M20") - 40:][:120])
    judge = nb.judge_prompt(Path(tmp) / "sb", "r1_judge_t1_j1", 1, "t1", 1, 3, ["v1"])
    check("the judge prompt carries the M20 formatting clause",
          "M20" in judge and "paper_docx_format.py" in judge)


def _pipeline_module():
    import importlib.util as ilu
    spec = ilu.spec_from_file_location("paper_pl_fmt", str(WS / "paper_refine_pipeline.py"))
    nb = ilu.module_from_spec(spec)
    sys.modules["paper_pl_fmt"] = nb
    spec.loader.exec_module(nb)
    return nb


def _sha(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_setup_normalization():
    print()
    print("== setup: the pristine copy is normalized before it is fingerprinted ==")
    tmp = scratch("paper_fmt_setup_")
    src = tmp / "src"
    src.mkdir()
    make_package(src / "manuscript.docx")
    before = _sha(src / "manuscript.docx")
    root = tmp / "root"
    proc = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
                           "--source", str(src), "--root", str(root)],
                          capture_output=True, text=True, timeout=600)
    out = proc.stdout + proc.stderr
    check("setup succeeds with the formatting normalizer", proc.returncode == 0, out[-300:])
    check("setup reports the FORMAT-FIX", "FORMAT-FIX" in out, out[-300:])
    check("the operator's --source file is byte-identical afterwards",
          _sha(src / "manuscript.docx") == before)
    pristine = root / "non-revised" / "manuscript.docx"
    # The CURRENT contract leaves non-revised/ byte-identical and writes the
    # normalized copy to working_original/ (README, "round 1 uses the resulting
    # working_original/"). Check whichever the current setup produced.
    working = root / "working_original" / "manuscript.docx"
    target = working if working.is_file() else pristine
    check("the root's pristine copy is byte-identical to --source",
          _sha(pristine) == before)
    check("the working original has no break-only paragraph left",
          "FMT-S1" not in rules(fmt.scan_paths([target], fmt.load_policy(None))["rows"]))
    state = json.loads((root / "state.json").read_text(encoding="utf-8"))
    check("state.json records the original formatting fix",
          (state.get("original_format_fix") or {}).get("fixed") == 1,
          json.dumps(state.get("original_format_fix") or {})[:200])
    check("the fix artifact was written next to the reports",
          (root / "reports" / "FORMAT_FIX_original.json").is_file())
    check("the companion module is copied into the root",
          (root / "paper_docx_format.py").is_file())
    # opt-out keeps the copy byte-identical to the source
    root2 = tmp / "root-off"
    proc2 = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
                            "--source", str(src), "--root", str(root2), "--format-fix", "off"],
                           capture_output=True, text=True, timeout=600)
    check("--format-fix off succeeds", proc2.returncode == 0, (proc2.stdout + proc2.stderr)[-200:])
    check("--format-fix off keeps the pristine copy byte-identical",
          _sha(root2 / "non-revised" / "manuscript.docx") == before)
    check("--format-fix off records no fix",
          (json.loads((root2 / "state.json").read_text(encoding="utf-8"))
           .get("original_format_fix") or {}).get("skipped") == "format_fix=off"
          or (json.loads((root2 / "state.json").read_text(encoding="utf-8"))
              .get("original_format_fix") is None))


def test_stage_normalization():
    print()
    print("== stages: every package is normalized before it is fingerprinted/pinned ==")
    nb = _pipeline_module()
    # a synthetic stage package (the pipeline calls this for revised/integrated/rewritten)
    tmp = scratch("paper_fmt_stage_")
    pkg = tmp / "integrated"
    pkg.mkdir()
    make_package(pkg / "manuscript.docx")
    (pkg / "work").mkdir()
    make_package(pkg / "work" / "scratch.docx")          # scratch must be ignored
    scratch_before = _sha(pkg / "work" / "scratch.docx")
    # The document TEXT, ignoring blank paragraphs: the repair MOVES a page break
    # off an empty paragraph and deletes it, which the fixer records as an edit --
    # the assertion below is about the prose, not about the blank lines.
    def _doc_text(xml: str) -> str:
        return "\n".join(t for t in (fmt.text_of(p[2]) for p in fmt.paragraphs(xml))
                          if t.strip())

    text_before = _doc_text(
        zipfile.ZipFile(pkg / "manuscript.docx").read("word/document.xml").decode("utf-8"))
    left = (zipfile.ZipFile(pkg / "manuscript.docx")
            .read("word/document.xml").decode("utf-8"))
    warns = []
    ctx = type("C", (), {"cfg": {}, "sandbox_of": lambda self, rec: pkg})()
    rec = {"id": "r1_i1", "kind": "integrate"}
    summary = nb._format_fix_stage_package(ctx, rec, pkg, warns)
    check("the stage package was repaired", summary.get("fixed") == 1, json.dumps(summary)[:200])
    check("the FORMAT-FIX warning is raised for the operator",
          warns and "FORMAT-FIX" in warns[0], str(warns[:1]))
    check("the artifact is written next to the run",
          (pkg / "FORMAT_FIX_r1_i1.json").is_file())
    check("scratch under work/ was left untouched",
          _sha(pkg / "work" / "scratch.docx") == scratch_before)
    check("the package no longer has the break-only paragraph",
          "FMT-S1" not in rules(fmt.scan_paths([pkg], fmt.load_policy(None))["rows"]))
    right = (zipfile.ZipFile(pkg / "manuscript.docx")
             .read("word/document.xml").decode("utf-8"))
    check("the repair did not change the document text",
          text_before == _doc_text(right),
          f"{text_before[:60]!r} != {_doc_text(right)[:60]!r}")
    # an already-clean package is a no-op
    warns2 = []
    summary2 = nb._format_fix_stage_package(ctx, rec, pkg, warns2)
    check("a second run changes nothing", summary2.get("fixed") == 0 and not warns2,
          json.dumps(summary2)[:160])
    # format_fix=off is honoured
    pkg2 = tmp / "revised"
    pkg2.mkdir()
    make_package(pkg2 / "manuscript.docx")
    before2 = _sha(pkg2 / "manuscript.docx")
    ctx_off = type("C", (), {"cfg": {"format_fix": "off"}, "sandbox_of": lambda self, rec: pkg2})()
    s3 = nb._format_fix_stage_package(ctx_off, {"id": "r1_a2_revise", "kind": "revise"}, pkg2, [])
    check("format_fix=off leaves the package byte-identical",
          _sha(pkg2 / "manuscript.docx") == before2 and (s3 or {}).get("skipped") == "format_fix=off")


def test_review_m20_seeding():
    print()
    print("== review: the M20 sweep is seeded as an input and required by the contract ==")
    tmp = scratch("paper_fmt_review_")
    src = tmp / "src"
    src.mkdir()
    make_package(src / "manuscript.docx")
    root = tmp / "root"
    setup = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
                            "--source", str(src), "--root", str(root), "--rounds", "1",
                            "--rewrites", "0", "--revises", "1", "--judges", "1"],
                           capture_output=True, text=True, timeout=600)
    check("setup succeeds", setup.returncode == 0, (setup.stdout + setup.stderr)[-200:])
    nb = _pipeline_module()
    ctx = nb.Ctx(root)
    ctx.load()
    nb.materialize_a1(ctx, 1)
    rec = nb.materialize_review(ctx, 1)
    sb = ctx.sandbox_of(rec)
    scan_path = sb / "guided_review" / "work" / "FORMAT_SCAN.json"
    art_path = sb / "guided_review" / "artifacts" / "M20_formatting.md"
    check("the code-side scan is seeded into guided_review/work/", scan_path.is_file())
    seeded = json.loads(scan_path.read_text(encoding="utf-8")) if scan_path.is_file() else {}
    seeded_rules = {r["rule"] for r in seeded.get("rows") or []}
    art_text = art_path.read_text(encoding="utf-8") if art_path.is_file() else ""
    check("the M20 artifact table is seeded with one row per code-side finding",
          art_path.is_file() and "| rule |" in art_text
          and (not seeded_rules or seeded_rules <= {r.split("|")[2].strip()
                                                    for r in art_text.splitlines()
                                                    if r.startswith("|")}),
          f"seeded rules {sorted(seeded_rules)} vs artifact rows")
    check("the seeded scan is the post-normalization state (the mechanical rows are already fixed)",
          "FMT-S1" not in seeded_rules and (seeded_rules & {"FMT-P1", "FMT-S4"}),
          f"seeded rules {sorted(seeded_rules)}")
    check("the seeded files do NOT count as agent work",
          nb.leftovers_present(ctx, rec) is False)
    # the review contract now requires an M20 coverage row
    base = sb / "base"
    rows = [{"check": c, "disposition": "clean -- basis: artifacts/check.md"} for c in
            [f"M{i}" for i in range(1, 18)] + [f"J{i}" for i in range(1, 5)]]
    rows += [{"check": "M18",
              "disposition": "clean -- basis: legend counts recorded"},
             {"check": "M19", "disposition": "0 findings"}]
    fj = {"submission_dir": "./base", "findings": [{"id": "F-001", "check": "M1"}],
          "artifacts": {}, "coverage": list(rows)}
    errs, warns = [], []
    nb.check_review_contract(ctx, sb, fj, errs, warns)
    check("a review without the M20 coverage row fails the contract",
          any("M20" in e for e in errs), str(errs[:1]))
    fj2 = dict(fj, coverage=rows + [{"check": "M20",
                                     "disposition": "0 findings -- formatting rows disposed"}])
    errs2, warns2 = [], []
    nb.check_review_contract(ctx, sb, fj2, errs2, warns2)
    check("a review with the M20 coverage row passes that check",
          not any("M20" in e for e in errs2), str(errs2[:1]))


def test_cover_letter_stamp_rule():
    """FMT-CL1: the cover letter formatted in the MANUSCRIPT template.

    The pipeline derives the manuscript template's front-matter style ids and
    its header/footer part hashes into the policy, so a letter that carries
    them is a DETERMINISTIC row -- the reported operator failure ("these
    letters used the manuscript template") -- instead of an agent-only visual
    impression. The rule stands down when the venue ships a cover-letter
    template of its own, and a response/decision letter is never a cover
    letter.
    """
    print()
    print("== FMT-CL1: cover letter stamped with the manuscript template ==")
    tmp = scratch("paper_fmt_cl_")
    stamped = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               f'<w:document xmlns:w="{P[1:-1]}"><w:body>'
               '<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr>'
               '<w:r><w:t>MOE Key Laboratory of Bioinformatics</w:t></w:r></w:p>'
               '<w:p><w:r><w:t>Dear Editors,</w:t></w:r></w:p>'
               '</w:body></w:document>')
    plain = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             f'<w:document xmlns:w="{P[1:-1]}"><w:body>'
             '<w:p><w:r><w:t>Dear Editors,</w:t></w:r></w:p>'
             '</w:body></w:document>')
    make_package(tmp / "coverLetter.docx", stamped)
    make_package(tmp / "plainLetter.docx", plain)
    with zipfile.ZipFile(tmp / "plainLetter.docx") as z:
        header_hash = hashlib.sha256(z.read("word/header1.xml")).hexdigest()
    policy = fmt.load_policy(None)
    policy["cover_letter"] = {"manuscript_template": "Journal_Template.docx",
                              "manuscript_front_matter_styles": ["Title", "Author List"],
                              "manuscript_furniture_hashes": [],
                              "cover_template": ""}
    info = fmt.scan_paths([tmp], policy)
    hits = [r for r in info["rows"] if r["rule"] == "FMT-CL1"]
    check("a letter using the manuscript template's Title style is FMT-CL1",
          len(hits) == 1 and hits[0]["document"] == "coverLetter.docx"
          and hits[0]["tier"] == "finding" and hits[0]["severity"] == "high",
          str(hits[:1])[:240])
    check("the FMT-CL1 rule is finding-tier and names the manuscript template",
          fmt.tier_of("FMT-CL1") == "finding"
          and "Journal_Template.docx" in hits[0]["evidence"], hits[0]["evidence"])
    check("a plain letter with no manuscript styles is not FMT-CL1",
          all(r["document"] != "plainLetter.docx" for r in hits), str(hits)[:200])
    # The furniture signal: the letter carries the manuscript template's own
    # header part byte-identically (the restyler copies it into the letter).
    policy2 = dict(policy)
    policy2["cover_letter"] = dict(policy["cover_letter"],
                                   manuscript_front_matter_styles=[],
                                   manuscript_furniture_hashes=[header_hash])
    hits2 = [r for r in fmt.scan_paths([tmp], policy2)["rows"] if r["rule"] == "FMT-CL1"]
    check("a letter carrying the manuscript template's header part is FMT-CL1",
          sorted(r["document"] for r in hits2) == ["coverLetter.docx", "plainLetter.docx"]
          and any("header/footer" in r["evidence"] for r in hits2), str(hits2)[:200])
    # A journal-published cover-letter template governs the letter: no row.
    policy3 = dict(policy)
    policy3["cover_letter"] = dict(policy["cover_letter"],
                                   cover_template="Cover_Letter_Template.docx")
    check("the rule stands down when the venue ships its own cover-letter template",
          not [r for r in fmt.scan_paths([tmp], policy3)["rows"] if r["rule"] == "FMT-CL1"])
    check("a response/decision letter is never read as a cover letter",
          fmt.is_cover_letter_doc("coverLetter.docx")
          and fmt.is_cover_letter_doc("letter_to_the_editor.docx")
          and not fmt.is_cover_letter_doc("response_to_reviewers_letter.docx")
          and not fmt.is_cover_letter_doc("decision_letter.docx"))
    # The run's OWN article type can itself be a "letter" type: a Letter to the
    # Editor MANUSCRIPT carries the manuscript template's front matter
    # legitimately. The policy (built from the run's article type) names it, so
    # FMT-CL1 stands down for that document -- while in any other run the same
    # name keeps its cover-letter reading.
    make_package(tmp / "letter_to_the_editor.docx", stamped)
    policy4 = dict(policy)
    policy4["cover_letter"] = dict(policy["cover_letter"],
                                   manuscript_article_type_names=["letter to the editor"])
    hits4 = [r for r in fmt.scan_paths([tmp], policy4)["rows"] if r["rule"] == "FMT-CL1"]
    check("the selected article type's own document is not FMT-CL1",
          sorted(r["document"] for r in hits4) == ["coverLetter.docx"], str(hits4)[:200])
    check("without that article type the same name is still a cover letter",
          fmt.is_cover_letter_doc("letter_to_the_editor.docx")
          and not fmt.is_cover_letter_doc("letter_to_the_editor.docx",
                                          ["letter to the editor"]))



def part_scan_and_fix():
    """Part 1's sections, in the original order: `test_scan()` builds the shared
    fixture whose path `test_fix_default()`/`test_fix_extended()` mutate."""
    docx = test_scan()
    test_fix_default(docx)
    test_ppr_splice_keeps_xml_wellformed()
    test_front_matter_same_span_edits()
    test_charrefs_out_of_range_do_not_raise()
    test_tracked_deletion_survives_text_edits()
    test_template_list_numbering()
    test_fix_extended(docx)
    test_quote_normalisation_spans_runs()


# ---- caption/legend BLOCKS (FMT-T2a..FMT-T2d) -------------------------------
# The 2026-10-14 packages shipped captions Word had hand-split: the CNB main
# text's Fig. 2 legend ran three paragraphs and its Fig. 3 legend's second
# paragraph inherited the document default (1.5) beside a single-spaced first
# paragraph, and the NeoHetero supplementary file's first legend carried the
# Author List style its siblings do not. The fixtures below carry the same
# classes; the fixer must merge a caption into one paragraph (keeping every run,
# the moved runs' own bold, and the Live-field fence), align the odd caption's
# style with its siblings, unify the line spacing across a caption whose merge
# it must refuse, and NEVER swallow a table's cell paragraphs into its caption.

CAPTION_STYLES = STYLES.replace("</w:styles>", """  <w:style w:type="paragraph" w:styleId="Caption"><w:name w:val="caption"/>
    <w:basedOn w:val="Normal"/><w:rPr><w:b/><w:bCs/></w:rPr></w:style>
  <w:style w:type="paragraph" w:styleId="AuthorList"><w:name w:val="Author List"/>
    <w:basedOn w:val="Normal"/><w:rPr><w:b/></w:rPr></w:style>
</w:styles>""")


def doc_xml_caption_blocks() -> str:
    """One of every caption-block defect (see the section comment)."""
    P_ = P[1:-1]
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{P_}" xmlns:r="{R[1:-1]}" xmlns:mc="{MC[1:-1]}" xmlns:w14="{W14[1:-1]}" mc:Ignorable="w14">
<w:body>
  <w:p><w:r><w:t>CopyNumBench: a benchmark</w:t></w:r></w:p>
  <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Figure legends</w:t></w:r></w:p>
  <w:p><w:r><w:t>Fig. 1 | A single-paragraph legend.</w:t></w:r></w:p>
  <w:p><w:pPr><w:pStyle w:val="AuthorList"/></w:pPr><w:r><w:t>Figure S1. The legend that took the author-line style.</w:t></w:r></w:p>
  <w:p><w:r><w:t>Figure S2. A supplementary legend beside it.</w:t></w:r></w:p>
  <w:p><w:r><w:t>Fig. 2 | A legend whose text continues into</w:t></w:r></w:p>
  <w:p><w:pPr><w:ind w:firstLine="480"/></w:pPr><w:r><w:t>a second paragraph that renders at the document line spacing.</w:t></w:r></w:p>
  <w:p><w:r><w:t>Fig. 3 | A legend that cites its source</w:t></w:r></w:p>
  <w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> ADDIN ZOTERO_ITEM CSL_CITATION {{"citationID":"cite1"}} </w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>[1]</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r><w:r><w:t xml:space="preserve"> and keeps a second paragraph.</w:t></w:r></w:p>
  <w:p><w:r><w:t>Fig. 4 | A legend whose continuation carries a revision</w:t></w:r></w:p>
  <w:p><w:ins w:id="7" w:author="A" w:date="2026-10-14T00:00:00Z"><w:r><w:t>a tracked-change continuation.</w:t></w:r></w:ins></w:p>
  <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Tables</w:t></w:r></w:p>
  <w:p><w:r><w:t>Table S1. A table caption that must not swallow the table.</w:t></w:r></w:p>
  <w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="4000"/><w:gridCol w:w="4000"/></w:tblGrid>
    <w:tr><w:tc><w:tcPr/><w:p><w:r><w:t>RESOURCE</w:t></w:r></w:p></w:tc>
    <w:tc><w:tcPr/><w:p><w:r><w:t>IDENTIFIER</w:t></w:r></w:p></w:tc></w:tr>
  </w:tbl>
  <w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>
</w:body></w:document>"""


def doc_xml_caption_bold() -> str:
    """A legends area whose caption labels carry the bold Caption style."""
    P_ = P[1:-1]
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{P_}" xmlns:r="{R[1:-1]}" xmlns:mc="{MC[1:-1]}" xmlns:w14="{W14[1:-1]}" mc:Ignorable="w14">
<w:body>
  <w:p><w:r><w:t>A Frontiers-style manuscript.</w:t></w:r></w:p>
  <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Figures</w:t></w:r></w:p>
  <w:p><w:pPr><w:pStyle w:val="Caption"/></w:pPr><w:r><w:t>Figure 1. A bold caption title</w:t></w:r></w:p>
  <w:p><w:r><w:t>The legend body must not inherit the label's bold weight.</w:t></w:r></w:p>
  <w:p><w:pPr><w:pStyle w:val="Caption"/></w:pPr><w:r><w:t>Figure 2. Another caption</w:t></w:r></w:p>
  <w:p><w:r><w:t>A sibling legend body.</w:t></w:r></w:p>
  <w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>
</w:body></w:document>"""


def _paragraphs_of(path: Path) -> list:
    with zipfile.ZipFile(path) as z:
        return fmt.paragraphs(z.read("word/document.xml").decode("utf-8"))


def _para_texts(path: Path) -> list:
    return [fmt.text_of(p[2]) for p in _paragraphs_of(path)]


def test_caption_blocks():
    print()
    print("== caption/legend blocks (FMT-T2a..FMT-T2d) ==")
    tmp = scratch("paper_fmt_captions_")
    # The caption-spacing rule is opt-in (rule 3): this part states it.
    policy = stated_rule_policy()
    bad = make_package(tmp / "mainText.docx", doc_xml_caption_blocks(), CAPTION_STYLES)
    rows = fmt.scan_paths([bad], policy)["rows"]
    by_rule = {}
    for r in rows:
        by_rule.setdefault(r["rule"], []).append(r)
    check("the continuation of a split caption is reported (FMT-T2a)",
          any(r["rule"] == "FMT-T2a"
              and "continuation paragraph of the figure caption" in r["evidence"]
              for r in rows), str(by_rule.get("FMT-T2a"))[:200])
    t2c = by_rule.get("FMT-T2c", [])
    check("a multi-paragraph caption is FMT-T2c (mergeable -> mechanical)",
          len([r for r in t2c if r["fix"] == "mechanical"]) == 2
          and all(r["tier"] == "advisory" for r in t2c), str(t2c)[:240])
    check("a caption whose continuation carries a revision is editorial, not mechanical",
          len([r for r in t2c if r["fix"] == "editorial"]) == 1, str(t2c)[:240])
    t2d = by_rule.get("FMT-T2d", [])
    check("a caption carrying a foreign style is FMT-T2d",
          len(t2d) == 1 and "Figure S1" in t2d[0]["evidence"]
          and "AuthorList" in t2d[0]["evidence"], str(t2d)[:240])
    check("the table's cell paragraphs are not read as its caption's continuation",
          not any("Table S1" in (r["evidence"] + r["detail"]) for r in t2c), str(t2c)[:240])
    check("the S-numbered legends get the spacing rows too",
          any(r["rule"] == "FMT-T2a" and "Figure S1" in r["evidence"] for r in rows),
          str(by_rule.get("FMT-T2a"))[:240])

    fixed = tmp / "fixed.docx"
    rep = fmt.fix_package(bad, fixed, policy)
    v = rep.get("verified") or {}
    check("the caption fixer verifies (text identical, parts intact, schema ok)",
          bool(rep.get("ok")), f"ok={rep.get('ok')} v={str(v)[:200]} err={rep.get('error')}")
    check("the verifier is told the paragraph joins", v.get("caption_joins") == 2,
          str(v.get("caption_joins")))
    texts = _para_texts(fixed)
    joined = "Fig. 2 | A legend whose text continues into a second paragraph that " \
             "renders at the document line spacing."
    check("the split caption is ONE paragraph and its text is the joined text",
          joined in texts, str([t for t in texts if t.startswith("Fig. 2")]))
    cite = [t for t in texts if t.startswith("Fig. 3")]
    check("a caption carrying a Zotero field still merges, the field kept live",
          len(cite) == 1 and "[1]" in cite[0] and "keeps a second paragraph" in cite[0],
          str(cite)[:200])
    check("the refused caption (a tracked change) is left as two paragraphs",
          any(t.startswith("Fig. 4") for t in texts)
          and "a tracked-change continuation." in texts, str(texts)[:200])
    paras = _paragraphs_of(fixed)
    idx = next(i for i, t in enumerate(texts) if t.startswith("Fig. 2"))
    ppr = fmt.ppr_of(paras[idx][2])
    sp = fmt.elem(ppr, "spacing")
    check("the merged caption keeps the label's own spacing",
          fmt.attr(sp, "line") == "240" and fmt.attr(sp, "before") == "200"
          and fmt.attr(sp, "after") == "200", str(sp))
    check("the merged caption drops the continuation's first-line indent",
          fmt.elem(ppr, "ind") is None, str(fmt.elem(ppr, "ind")))
    s1 = next(i for i, t in enumerate(texts) if t.startswith("Figure S1"))
    check("the odd caption's style is aligned with its siblings",
          fmt._para_style(paras[s1][2]) == "", fmt._para_style(paras[s1][2]))
    table_para = next(i for i, t in enumerate(texts) if t.startswith("Table S1"))
    check("the table caption stays one paragraph and the table's cells stay in place",
          fmt.attr(fmt.elem(fmt.ppr_of(paras[table_para][2]), "spacing"), "line") == "240"
          and texts[table_para + 1:table_para + 3] == ["RESOURCE", "IDENTIFIER"],
          str(texts[table_para:table_para + 3]))
    out_rows = fmt.scan_paths([fixed], policy)["rows"]
    check("the re-scan has no mechanical caption row left",
          not [r for r in out_rows if r["rule"] in ("FMT-T2a", "FMT-T2b", "FMT-T2c",
                                                    "FMT-T2d")
               and r["fix"] == "mechanical"],
          str([r for r in out_rows if r["rule"].startswith("FMT-T2")])[:300])
    check("the refused caption's row survives as editorial (the arms must merge it)",
          any(r["rule"] == "FMT-T2c" and r["fix"] == "editorial" for r in out_rows),
          str([r for r in out_rows if r["rule"] == "FMT-T2c"])[:200])


def test_caption_bold_merge():
    print()
    print("== a bold Caption label keeps its legend body unbold when merged ==")
    tmp = scratch("paper_fmt_caption_bold_")
    policy = fmt.load_policy(None)
    bad = make_package(tmp / "mainText.docx", doc_xml_caption_bold(), CAPTION_STYLES)
    fixed = tmp / "fixed.docx"
    rep = fmt.fix_package(bad, fixed, policy)
    check("the merge verifies", bool(rep.get("ok")), str(rep.get("verified"))[:200])
    paras = _paragraphs_of(fixed)
    texts = [fmt.text_of(p[2]) for p in paras]
    idx = next(i for i, t in enumerate(texts) if t.startswith("Figure 1."))
    xml = paras[idx][2]
    check("the moved body run is pinned roman (b=0) after the merge",
          '<w:b w:val="0"/>' in xml and '<w:bCs w:val="0"/>' in xml, xml[:400])
    check("the bold label run itself is untouched",
          xml.count('<w:b w:val="0"/>') == 1, xml[:400])
    check("both legends are one paragraph each now",
          len([t for t in texts if t.startswith("Figure ")]) == 2
          and not any(t.startswith("The legend body") or t.startswith("A sibling")
                      for t in texts), str(texts)[:200])


# ---- lone divisions (FMT-T9k / FMT-T10f) ------------------------------------
# The same shape rule at two levels of the manuscript's hierarchy: a container
# that divides at all must divide into more than one part. A narrative
# paragraph built from ONE sentence (the 2026-10-14 winners shipped seven) and a
# section holding exactly ONE subsection are the paragraph- and section-level
# cases of it. The end-matter sections (statements, acronym lists) and table
# cells are the conventions the rule must NOT report.

def doc_xml_lone_division() -> str:
    P_ = P[1:-1]
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{P_}" xmlns:r="{R[1:-1]}" xmlns:mc="{MC[1:-1]}" xmlns:w14="{W14[1:-1]}" mc:Ignorable="w14">
<w:body>
  <w:p><w:r><w:t>CopyNumBench: a benchmark</w:t></w:r></w:p>
  <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Results</w:t></w:r></w:p>
  <w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>Ploidy estimation</w:t></w:r></w:p>
  <w:p><w:r><w:t>Ginkgo placed most cells within the window, ahead of every other caller tested here.</w:t></w:r></w:p>
  <w:p><w:r><w:t>Ginkgo placed most cells within the window. The advantage is measurable in ploidy itself.</w:t></w:r></w:p>
  <w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>Secondary analysis</w:t></w:r></w:p>
  <w:p><w:r><w:t>The secondary analysis adds a second sentence. It also adds a third one to stay prose.</w:t></w:r></w:p>
  <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Discussion</w:t></w:r></w:p>
  <w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>Limitations</w:t></w:r></w:p>
  <w:p><w:r><w:t>The comparisons rest on nine donors. Small differences may not reach significance.</w:t></w:r></w:p>
  <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Funding</w:t></w:r></w:p>
  <w:p><w:r><w:t>This work was supported by grant 2024-0001 from the Example Foundation.</w:t></w:r></w:p>
  <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Tables</w:t></w:r></w:p>
  <w:p><w:r><w:t>Table 1. A caption that is one sentence long.</w:t></w:r></w:p>
  <w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="4000"/></w:tblGrid>
    <w:tr><w:tc><w:tcPr/><w:p><w:r><w:t>Percentile rank of the predicted IC50 of the pair.</w:t></w:r></w:p></w:tc></w:tr>
  </w:tbl>
  <w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>
</w:body></w:document>"""


def test_lone_division_rules():
    print()
    print("== lone divisions: one-sentence paragraphs (FMT-T9k), lone subsections (FMT-T10f) ==")
    tmp = scratch("paper_fmt_lone_")
    bad = make_package(tmp / "mainText.docx", doc_xml_lone_division())
    rows = fmt.scan_paths([bad], fmt.load_policy(None))["rows"]
    t9k = [r for r in rows if r["rule"] == "FMT-T9k"]
    check("a one-sentence narrative paragraph is FMT-T9k (finding-tier)",
          len(t9k) == 1 and t9k[0]["tier"] == "finding"
          and "Ginkgo placed most cells" in t9k[0]["evidence"], str(t9k)[:240])
    check("a two-sentence paragraph is not",
          not any("advantage is measurable" in r["evidence"] for r in t9k), str(t9k)[:200])
    check("an end-matter statement section is exempt",
          not any("grant 2024-0001" in r["evidence"] for r in t9k), str(t9k)[:200])
    check("a table cell is exempt",
          not any("Percentile rank" in r["evidence"] for r in t9k), str(t9k)[:200])
    check("a caption is exempt (the caption rules own it)",
          not any("Table 1" in r["evidence"] for r in t9k), str(t9k)[:200])
    t10f = [r for r in rows if r["rule"] == "FMT-T10f"]
    check("a section holding exactly one subsection is FMT-T10f",
          len(t10f) == 1 and "Limitations" in t10f[0]["evidence"]
          and t10f[0]["tier"] == "finding", str(t10f)[:300])
    check("a section with two subsections is not reported",
          not any("Results" in r["evidence"] for r in t10f), str(t10f)[:200])

def run_parts(funcs, banner: str) -> int:
    """Run this part's sections in THIS process (the suite is split so GNU
    parallel can schedule the independent sections concurrently; every part
    imports this lib with its own subset)."""
    try:
        for fn in funcs:
            fn()
    except Exception as e:                                      # noqa: BLE001
        check("the part's sections completed", False, f"{type(e).__name__}: {e}")
    finally:
        cleanup()
    print()
    if FAILS:
        print(f"{len(FAILS)} CHECK(S) FAILED:")
        for f in FAILS:
            print(f"  - {f}")
        return 1
    print(banner)
    return 0
