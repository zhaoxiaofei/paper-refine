#!/usr/bin/env python3
"""Regression checks for the 2026-12-19 CNB caption-body bold regression.

A sentence rewrite rebuilt Fig. 1 and Fig. 2 captions from text and gave every
replacement run the caption label's bold `w:rPr`. The whole legend body became
bold. This check pins the detector (FMT-T2e), the baseline-aware repair (which
preserves deliberate bold panel labels and live Zotero fields), and the stage
postcheck's pairing of a candidate DOCX with its version-token-free input.

Run:  python3 .paper_test/test_fix_bugs_20261222_caption_weight.py
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import docx_format_lib as lib  # noqa: E402

fmt = lib.fmt
FAILS = []
TMPDIRS = []


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("fb1222_caption_pp", WS / "paper_refine_pipeline.py")


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix):
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


FIELD_RUNS = (
    '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
    '<w:r><w:instrText xml:space="preserve"> ADDIN ZOTERO_ITEM CSL_CITATION '
    '{"citationID":"caption1","plainCitation":"20"} </w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
    '<w:r><w:t>20</w:t></w:r>'
    '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
)


def _doc(body: str) -> str:
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<w:document xmlns:w="{lib.P[1:-1]}" xmlns:r="{lib.R[1:-1]}" '
            f'xmlns:mc="{lib.MC[1:-1]}" xmlns:w14="{lib.W14[1:-1]}" '
            f'mc:Ignorable="w14">\n<w:body>\n{body}\n'
            f'<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>\n'
            f'</w:body></w:document>')


def _bold(text: str) -> str:
    return f'<w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">{text}</w:t></w:r>'


def _roman(text: str) -> str:
    return f'<w:r><w:t xml:space="preserve">{text}</w:t></w:r>'


def _base_xml() -> str:
    body = (
        '<w:p><w:r><w:t>CopyNumBench: a benchmark</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        '<w:r><w:t>Figure legends</w:t></w:r></w:p>'
        # Fig. 1: bold label + bold panel label, roman body, a live field.
        '<w:p>' + _bold("Fig. 1") + _roman(" | Strategies to benchmark CNV callers. ")
        + _bold("a") + _roman(", Commutativity between CNV calling and introduction ") +
        FIELD_RUNS + _roman(" with permission. The legend body is roman.") + '</w:p>'
        # Fig. 2: bold label, roman body.
        '<w:p>' + _bold("Fig. 2") +
        _roman(" | Ginkgo gives the best overall balance across metrics. The legend "
               "body is roman.") + '</w:p>'
        # Fig. 3: another roman-body sibling, so the majority convention is clear.
        '<w:p>' + _bold("Fig. 3") +
        _roman(" | Third legend whose body is roman like the majority.") + '</w:p>'
        '<w:p>' + _bold("Fig. 4") +
        _roman(" | Fourth legend whose body is roman like the majority.") + '</w:p>'
        '<w:p>' + _bold("Fig. 5") +
        _roman(" | Fifth legend whose body is roman like the majority.") + '</w:p>'
    )
    return _doc(body)


def _candidate_xml() -> str:
    body = (
        '<w:p><w:r><w:t>CopyNumBench: a benchmark</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        '<w:r><w:t>Figure legends</w:t></w:r></w:p>'
        # The flattened caption: every text run inherited the label's bold rPr.
        '<w:p>' + _bold("Fig. 1 | Strategies to benchmark CNV callers. a, "
                        "Commutativity between CNV calling and introduction ") +
        FIELD_RUNS + _bold(" with permission. The legend body is roman.") + '</w:p>'
        '<w:p>' + _bold("Fig. 2 | Ginkgo gives the best overall balance across metrics. "
                        "The legend body is roman.") + '</w:p>'
        '<w:p>' + _bold("Fig. 3") +
        _roman(" | Third legend whose body is roman like the majority.") + '</w:p>'
        '<w:p>' + _bold("Fig. 4") +
        _roman(" | Fourth legend whose body is roman like the majority.") + '</w:p>'
        '<w:p>' + _bold("Fig. 5") +
        _roman(" | Fifth legend whose body is roman like the majority.") + '</w:p>'
    )
    return _doc(body)


def _make(tmp: Path, name: str, xml: str) -> Path:
    return lib.make_package(tmp / name, xml, lib.STYLES)


def _paragraphs(path: Path):
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8")
        styles = fmt.parse_styles(z)
    return [p for p in fmt.paragraphs(xml) if fmt.text_of(p[2]).strip()], styles


def _caption(path: Path, label: str):
    paras, styles = _paragraphs(path)
    for p in paras:
        if fmt.text_of(p[2]).strip().startswith(label + " |"):
            return p, styles
    return None, styles


def _italic(text: str) -> str:
    return f'<w:r><w:rPr><w:i/></w:rPr><w:t xml:space="preserve">{text}</w:t></w:r>'


def _superscript(text: str) -> str:
    return (f'<w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr>'
            f'<w:t xml:space="preserve">{text}</w:t></w:r>')


def _inline_base_xml() -> str:
    body = (
        '<w:p><w:r><w:t>CopyNumBench: a benchmark</w:t></w:r></w:p>'
        '<w:p>' + _roman("A body paragraph with an ") + _italic("italic term")
        + _roman(" and normal text that must keep its formatting.") + '</w:p>'
        '<w:p>' + _bold("Lead:") + _roman(" a normal body that follows the bold lead-in.")
        + '</w:p>'
        '<w:p>' + _roman("A quantity x") + _superscript("2") +
        _roman(" and more normal prose around it.") + '</w:p>'
    )
    return _doc(body)


def _inline_candidate_xml() -> str:
    body = (
        '<w:p><w:r><w:t>CopyNumBench: a benchmark</w:t></w:r></w:p>'
        '<w:p>' + _roman("A body paragraph with an italic term and normal text that "
                         "must keep its formatting.") + '</w:p>'
        '<w:p>' + _bold("Lead: a normal body that follows the bold lead-in.") + '</w:p>'
        '<w:p>' + _roman("A quantity x2 and more normal prose around it.") + '</w:p>'
    )
    return _doc(body)


def _uniform_base_xml() -> str:
    body = ('<w:p><w:r><w:t>CopyNumBench: a benchmark</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>A uniform paragraph whose direct formatting must '
            'stay unchanged by a rewrite.</w:t></w:r></w:p>')
    return _doc(body)


def _uniform_candidate_xml() -> str:
    body = ('<w:p><w:r><w:t>CopyNumBench: a benchmark</w:t></w:r></w:p>'
            '<w:p><w:r><w:rPr><w:i/></w:rPr><w:t>A uniform paragraph whose direct '
            'formatting must stay unchanged by a rewrite.</w:t></w:r></w:p>')
    return _doc(body)


def _bookmark_base_xml() -> str:
    body = ('<w:p><w:r><w:t>CopyNumBench: a benchmark</w:t></w:r></w:p>'
            '<w:p><w:bookmarkStart w:id="0" w:name="anchor"/>'
            '<w:r><w:t>A paragraph with a bookmark that must survive the rewrite.</w:t></w:r>'
            '<w:bookmarkEnd w:id="0"/></w:p>')
    return _doc(body)


def _bookmark_candidate_xml() -> str:
    body = ('<w:p><w:r><w:t>CopyNumBench: a benchmark</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>A paragraph with a bookmark that must survive the '
            'rewrite.</w:t></w:r></w:p>')
    return _doc(body)


def _reorder_base_xml() -> str:
    body = ('<w:p><w:r><w:t>CopyNumBench: a benchmark</w:t></w:r></w:p>'
            '<w:p><w:bookmarkStart w:id="0" w:name="moved"/>'
            '<w:r><w:t>Paragraph A that will be moved later in the rewrite.</w:t></w:r>'
            '<w:bookmarkEnd w:id="0"/></w:p>'
            '<w:p><w:r><w:t>Paragraph B that stays plain and is reordered.</w:t></w:r></w:p>')
    return _doc(body)


def _reorder_candidate_xml() -> str:
    body = ('<w:p><w:r><w:t>CopyNumBench: a benchmark</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>Paragraph B that stays plain and is reordered.</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>Paragraph A that will be moved later in the rewrite.</w:t></w:r></w:p>')
    return _doc(body)


def _run_with_text(path: Path, text: str):
    paras, styles = _paragraphs(path)
    for p in paras:
        for _r0, _r1, run in fmt.runs(p[2]):
            if fmt.text_of(run) == text:
                return run, styles
    return None, styles


def test_large_changed_paragraph_map_is_not_quadratic():
    import time
    n = 120

    def paras(suffix):
        out = []
        for i in range(n):
            text = (f"Paragraph {i} has a moderately long sentence for "
                    f"benchmarking {suffix} and enough text to make sequence "
                    "matching nontrivial. " * 2)
            out.append((0, 0, f'<w:p><w:r><w:t>{text}</w:t></w:r></w:p>'))
        return out

    start = time.monotonic()
    mapping = fmt._map_paragraph_indices(paras("base"), paras("candidate"))
    elapsed = time.monotonic() - start
    check("a large all-changed paragraph block maps in linear time",
          len(mapping) == n and elapsed < 2.0,
          f"mapped={len(mapping)} elapsed={elapsed:.3f}s")


def test_generic_restore_catches_uniform_formatting_drift_and_structure_loss():
    tmp = scratch("fb1222_general_")
    base = _make(tmp, "ubase.docx", _uniform_base_xml())
    cand = _make(tmp, "ucand.docx", _uniform_candidate_xml())
    out = tmp / "uout.docx"
    rep = fmt.restore_paragraph_run_formatting(base, cand, out, aggressive=True)
    check("aggressive mode restores a uniform (non-flattened) formatting drift",
          rep.get("changed") is True and len(rep.get("fixed") or []) == 1,
          str(rep)[:300])
    para, _ = _run_with_text(out, "A uniform paragraph whose direct formatting "
                                  "must stay unchanged by a rewrite.")
    check("the uniform paragraph returns to the base's plain run", para is not None
          and "<w:i" not in fmt._run_rpr_signature(para),
          fmt._run_rpr_signature(para or ""))
    out2 = tmp / "uout2.docx"
    rep2 = fmt.restore_paragraph_run_formatting(base, cand, out2, aggressive=False)
    check("conservative mode leaves a uniform formatting change to the stage",
          rep2.get("changed") is False, str(rep2)[:200])

    bbase = _make(tmp, "bbase.docx", _bookmark_base_xml())
    bcand = _make(tmp, "bcand.docx", _bookmark_candidate_xml())
    brep = fmt.restore_paragraph_run_formatting(bbase, bcand, tmp / "bout.docx",
                                                aggressive=True)
    lost = {(x.get("tag"), x.get("paragraph")) for x in brep.get("structure_lost") or []}
    check("an aggressive rewrite reports a dropped bookmark",
          ("w:bookmarkStart", 1) in lost and ("w:bookmarkEnd", 1) in lost,
          str(brep.get("structure_lost"))[:300])
    check("the structure-loss report does not fabricate a text-format repair",
          brep.get("changed") is False, str(brep)[:200])
    rbase = _make(tmp, "rbase.docx", _reorder_base_xml())
    rcand = _make(tmp, "rcand.docx", _reorder_candidate_xml())
    rrep = fmt.restore_paragraph_run_formatting(rbase, rcand, tmp / "rout.docx",
                                                aggressive=True)
    rlost = [x for x in (rrep.get("structure_lost") or [])
             if x.get("tag") == "w:bookmarkStart"]
    check("a moved paragraph is paired by its own text, not by position",
          len(rlost) == 1 and rlost[0].get("paragraph") == 2,
          str(rrep.get("structure_lost"))[:300])


def test_generic_run_formatting_restores_emphasis():
    tmp = scratch("fb1222_inline_")
    base = _make(tmp, "base.docx", _inline_base_xml())
    cand = _make(tmp, "cand.docx", _inline_candidate_xml())
    out = tmp / "out.docx"
    rep = fmt.restore_paragraph_run_formatting(base, cand, out, aggressive=True)
    check("the generic repair restores all three formatted paragraphs",
          rep.get("changed") is True and len(rep.get("fixed") or []) == 3,
          str(rep)[:300])
    italic, _ = _run_with_text(out, "italic term")
    check("the inline italic term is restored", italic is not None
          and "<w:i" in fmt._run_rpr_signature(italic), fmt._run_rpr_signature(italic or ""))
    lead, _ = _run_with_text(out, "Lead:")
    rest, _ = _run_with_text(out, " a normal body that follows the bold lead-in.")
    check("the bold lead-in is restored and the body stays roman",
          lead is not None and "<w:b" in fmt._run_rpr_signature(lead)
          and rest is not None and "<w:b" not in fmt._run_rpr_signature(rest),
          str((fmt._run_rpr_signature(lead or ""), fmt._run_rpr_signature(rest or ""))))
    sup, _ = _run_with_text(out, "2")
    check("the superscript is restored",
          sup is not None and "vertAlign" in fmt._run_rpr_signature(sup),
          fmt._run_rpr_signature(sup or ""))
    # Conservative mode is for non-rewrite stages: it catches the bold lead-in
    # spread but must not revert a deliberate normalization of a first-run-
    # dominant paragraph (the italic-loss case).
    out2 = tmp / "out2.docx"
    rep2 = fmt.restore_paragraph_run_formatting(base, cand, out2, aggressive=False)
    check("the conservative mode fixes only the first-run-spread paragraph",
          rep2.get("changed") is True and len(rep2.get("fixed") or []) == 1
          and (rep2.get("fixed") or [{}])[0].get("paragraph") == 2,
          str(rep2)[:300])
    check("the conservative mode leaves the italic loss for review",
          "<w:i" not in (fmt._run_rpr_signature(_run_with_text(out2, "italic term")[0] or "")))


def _format_anomaly_xml() -> str:
    body = (
        '<w:p><w:r><w:t>CopyNumBench: a benchmark</w:t></w:r></w:p>'
        '<w:p><w:r><w:t xml:space="preserve">A body sentence with par</w:t></w:r>'
        '<w:r><w:rPr><w:b/></w:rPr><w:t>tial</w:t></w:r>'
        '<w:r><w:t xml:space="preserve"> bold letters inside one word.</w:t></w:r></w:p>'
        '<w:p><w:r><w:t xml:space="preserve">A sentence with a normal word before</w:t></w:r>'
        '<w:r><w:rPr><w:b/></w:rPr><w:t>,</w:t></w:r>'
        '<w:r><w:t xml:space="preserve"> and after the punctuation.</w:t></w:r></w:p>'
        '<w:p><w:r><w:t xml:space="preserve">A whole word </w:t></w:r>'
        '<w:r><w:rPr><w:i/></w:rPr><w:t>emphasis</w:t></w:r>'
        '<w:r><w:t xml:space="preserve"> is an advisory island.</w:t></w:r></w:p>'
        '<w:p><w:r><w:t xml:space="preserve">A sentence </w:t></w:r>'
        '<w:r><w:rPr><w:b/></w:rPr><w:t>that is fully bold as one sentence</w:t></w:r>'
        '<w:r><w:t xml:space="preserve"> inside a normal paragraph.</w:t></w:r></w:p>'
        # A bold label with a normal colon is a convention, not an accident.
        '<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>Bold label</w:t></w:r>'
        '<w:r><w:t>:</w:t></w:r></w:p>'
    )
    return _doc(body)


def _paragraph_drift_xml() -> str:
    body = (
        '<w:p><w:r><w:t>A normal body paragraph with enough words for the style group.</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>Another normal body paragraph with enough words for the group.</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>A third normal body paragraph with enough words for the group.</w:t></w:r></w:p>'
        '<w:p><w:r><w:rPr><w:i/></w:rPr><w:t>This whole body paragraph is italicized by accident '
        'or by design and has enough words.</w:t></w:r></w:p>'
    )
    return _doc(body)


def _spacing_value_xml() -> str:
    paras = []
    for i, line in enumerate((360, 360, 360, 480)):
        paras.append(
            f'<w:p><w:pPr><w:spacing w:line="{line}" w:lineRule="auto"/></w:pPr>'
            f'<w:r><w:t>Paragraph {i} has enough words to belong to this style group '
            f'and its direct line spacing is being compared.</w:t></w:r></w:p>')
    return _doc(''.join(paras))


def _font_size_xml() -> str:
    body = ('<w:p><w:r><w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial"/>'
            '<w:sz w:val="28"/></w:rPr><w:t>The whole paragraph uses a different '
            'font family and size from its style.</w:t></w:r></w:p>')
    return _doc(body)


STYLE_WITH_DEFAULTS = lib.STYLES.replace(
    '<w:docDefaults><w:pPrDefault><w:pPr><w:spacing w:line="360" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>',
    '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Times New Roman" '
    'w:hAnsi="Times New Roman"/><w:sz w:val="24"/></w:rPr></w:rPrDefault>'
    '<w:pPrDefault><w:pPr><w:spacing w:line="360" w:lineRule="auto"/></w:pPr>'
    '</w:pPrDefault></w:docDefaults>')


def _caption_spacing_xml() -> str:
    captions = []
    for i, line in enumerate((240, 240, 360)):
        captions.append(
            f'<w:p><w:pPr><w:spacing w:line="{line}" w:lineRule="auto"/></w:pPr>'
            f'<w:r><w:t>Fig. {i + 1} | Caption {i + 1} has enough words to belong '
            f'to the figure-legend family and its direct spacing is compared.</w:t>'
            '</w:r></w:p>')
    body = ('<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
            '<w:r><w:t>Figure legends</w:t></w:r></w:p>' + ''.join(captions))
    return _doc(body)


def test_scan_reports_general_formatting_anomalies():
    tmp = scratch("fb1222_rules_")
    doc = _make(tmp, "anomalies.docx", _format_anomaly_xml())
    rows = fmt.scan_paths([doc], fmt.load_policy(None))["rows"]
    g = [r for r in rows if r["rule"] == "FMT-T10g"]
    h = [r for r in rows if r["rule"] == "FMT-T10h"]
    check("a partial-word emphasis is FMT-T10g", len(g) == 2
          and any("partial-word" in r["evidence"] for r in g)
          and any("punctuation/symbol-only" in r["evidence"] for r in g),
          str([r["evidence"][:120] for r in g])[:400])
    check("whole-word and sentence emphasis are advisory FMT-T10h rows",
          len(h) >= 2 and all(r["tier"] == "advisory" for r in h),
          str([r["evidence"][:120] for r in h])[:400])
    check("a plain colon after a bold label is not a direct-formatting island",
          not any(r["location"] == "p5" for r in h),
          str([r["evidence"][:120] for r in h if r["location"] == "p5"])[:300])
    drift = _make(tmp, "drift.docx", _paragraph_drift_xml())
    drows = fmt.scan_paths([drift], fmt.load_policy(None))["rows"]
    ti = [r for r in drows if r["rule"] == "FMT-T10i"]
    check("a whole italic paragraph among normal siblings is FMT-T10i",
          len(ti) == 1 and "p3" in ti[0]["location"]
          and "italic" in ti[0]["evidence"], str(ti)[:300])
    spacing = _make(tmp, "spacing.docx", _spacing_value_xml())
    srows = fmt.scan_paths([spacing], fmt.load_policy(None))["rows"]
    tj = [r for r in srows if r["rule"] == "FMT-T10j"]
    check("different direct line-spacing values are FMT-T10j",
          len(tj) == 1 and "line/paragraph spacing" in tj[0]["evidence"],
          str(tj)[:300])
    fdoc = lib.make_package(tmp / "fontsize.docx", _font_size_xml(),
                            STYLE_WITH_DEFAULTS)
    frows = fmt.scan_paths([fdoc], fmt.load_policy(None))["rows"]
    tk = [r for r in frows if r["rule"] == "FMT-T10k"]
    check("a whole-paragraph font/size override is FMT-T10k",
          len(tk) == 1 and "Arial" in tk[0]["evidence"]
          and "Times New Roman" in tk[0]["evidence"], str(tk)[:300])
    cdoc = _make(tmp, "caption-spacing.docx", _caption_spacing_xml())
    crows = fmt.scan_paths([cdoc], fmt.load_policy(None))["rows"]
    cj = [r for r in crows if r["rule"] == "FMT-T10j"
          and "caption" in r["evidence"]]
    check("uneven direct spacing across sibling captions is FMT-T10j",
          len(cj) == 1 and "p3" in cj[0]["location"], str(cj)[:300])
    # A vertical-alignment convention must not hide a second accidental
    # property on the same span, nor downgrade a partial-word boundary that is
    # also bold.
    vsup = _make(tmp, "bold-sup.docx", _doc(
        '<w:p>' + _roman("A value ") +
        '<w:r><w:rPr><w:b/><w:vertAlign w:val="superscript"/></w:rPr>'
        '<w:t>12</w:t></w:r>' + _roman(" is stated.") + '</w:p>'))
    vrows = fmt.scan_paths([vsup], fmt.load_policy(None))["rows"]
    check("bold+superscript 12 is not suppressed as a superscript convention",
          any(r["rule"] == "FMT-T10h" and "12" in r["evidence"] for r in vrows),
          str(vrows)[:400])
    vpartial = _make(tmp, "bold-sup-partial.docx", _doc(
        '<w:p>' + _roman("A sentence with par") +
        '<w:r><w:rPr><w:b/><w:vertAlign w:val="superscript"/></w:rPr>'
        '<w:t>tial</w:t></w:r>' + _roman(" formatting.") + '</w:p>'))
    vprows = fmt.scan_paths([vpartial], fmt.load_policy(None))["rows"]
    check("a partial-word bold+superscript boundary is finding-tier FMT-T10g",
          any(r["rule"] == "FMT-T10g" and "tial" in r["evidence"] for r in vprows),
          str(vprows)[:400])
    vneighbor = _make(tmp, "bold-abut-sup.docx", _doc(
        '<w:p>' + _roman("See x") +
        '<w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr>'
        '<w:t>2</w:t></w:r>' +
        '<w:r><w:rPr><w:b/></w:rPr><w:t>abc</w:t></w:r>' +
        _roman(" and more.") + '</w:p>'))
    vnrows = fmt.scan_paths([vneighbor], fmt.load_policy(None))["rows"]
    check("a bold word abutting a superscript marker stays advisory, not FMT-T10g",
          not any(r["rule"] == "FMT-T10g" and "abc" in r["evidence"] for r in vnrows)
          and any(r["rule"] == "FMT-T10h" and "abc" in r["evidence"] for r in vnrows),
          str(vnrows)[:400])


def test_scanner_reports_caption_weight_regression():
    tmp = scratch("fb1222_scan_")
    cand = _make(tmp, "mainText.docx", _candidate_xml())
    rows = fmt.scan_paths([cand], fmt.load_policy(None))["rows"]
    hits = [r for r in rows if r["rule"] == "FMT-T2e"]
    check("the flattened caption bodies are FMT-T2e rows", len(hits) == 2, str(hits)[:300])
    check("the rule is finding-tier and names the label weight",
          hits and hits[0]["tier"] == "finding"
          and "bold label weight" in hits[0]["evidence"], str(hits[:1])[:300])
    base = _make(tmp, "clean.docx", _base_xml())
    clean = fmt.scan_paths([base], fmt.load_policy(None))["rows"]
    check("a roman caption body with a bold label is clean",
          not any(r["rule"] == "FMT-T2e" for r in clean), str(clean)[:200])


def test_restore_preserves_panel_bold_and_fields():
    tmp = scratch("fb1222_restore_")
    base = _make(tmp, "base.docx", _base_xml())
    cand = _make(tmp, "cand.docx", _candidate_xml())
    out = tmp / "out.docx"
    rep = fmt.restore_caption_body_weight(base, cand, out)
    check("the baseline repair reports the two captions", rep.get("changed") is True
          and len(rep.get("fixed") or []) == 2, str(rep)[:300])
    p1, styles = _caption(out, "Fig. 1")
    label = p1[2]
    check("the caption label stays bold", fmt.run_is_bold(styles, fmt._para_style(label),
                                                         fmt.runs(label)[0][2]) is True)
    mask = fmt._paragraph_bold_mask(label, styles)
    m = fmt.FIGURE_CAPTION_RE.match(fmt.text_of(label))
    body = fmt.text_of(label)[m.end():]
    body_mask = mask[m.end():]
    check("the legend body is roman after the repair",
          sum(1 for b in body_mask if b) / len(body_mask) < 0.1, f"{body[:80]!r}")
    panel_at = body.index(" a, ") + 1
    check("the deliberate bold panel label survives",
          body.startswith(" Strategies") and bool(body_mask[panel_at]))
    with zipfile.ZipFile(out) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    with zipfile.ZipFile(cand) as z:
        before = z.read("word/document.xml").decode("utf-8")
    check("the live field sequence is byte-identical",
          xml.count("fldChar") == before.count("fldChar")
          and xml.count("instrText") == before.count("instrText")
          and "ZOTERO_ITEM CSL_CITATION" in xml)
    again = fmt.restore_caption_body_weight(base, out, tmp / "again.docx")
    check("the repair is idempotent", again.get("changed") is False, str(again)[:200])


def test_stage_helper_pairs_by_version_token_free_name():
    tmp = scratch("fb1222_stage_")
    inp, pkg = tmp / "base", tmp / "pkg"
    inp.mkdir(); pkg.mkdir()
    # The two files carry different content tokens, as stage input/output do.
    shutil.copy2(_make(tmp, "base-mainText.docx", _base_xml()),
                 inp / "submit-cnb-50-2-mainText-0xaaaaaaaaaaaa.docx")
    shutil.copy2(_make(tmp, "cand-mainText.docx", _candidate_xml()),
                 pkg / "submit-cnb-50-2-mainText-0xbbbbbbbbbbbb.docx")
    rep = pp.restore_stage_caption_weight(inp, pkg)
    check("the stage helper finds and repairs the token-renamed pair",
          len(rep.get("fixed") or []) == 1, str(rep)[:300])
    rows = fmt.scan_paths([pkg / "submit-cnb-50-2-mainText-0xbbbbbbbbbbbb.docx"],
                          fmt.load_policy(None))["rows"]
    check("the repaired stage package no longer carries FMT-T2e",
          not any(r["rule"] == "FMT-T2e" for r in rows), str(rows)[:200])
    # The generic stage helper catches the same class without relying on the
    # caption detector, so any inline emphasis loss is restored too.
    inp2, pkg2 = tmp / "base2", tmp / "pkg2"
    inp2.mkdir(); pkg2.mkdir()
    shutil.copy2(_make(tmp, "base-inline.docx", _inline_base_xml()),
                 inp2 / "submit-cnb-50-2-mainText-0xaaaaaaaaaaaa.docx")
    shutil.copy2(_make(tmp, "cand-inline.docx", _inline_candidate_xml()),
                 pkg2 / "submit-cnb-50-2-mainText-0xbbbbbbbbbbbb.docx")
    gre = pp.restore_stage_run_formatting(inp2, pkg2, aggressive=True)
    check("the generic stage helper restores token-renamed inline formatting",
          len(gre.get("fixed") or []) == 1, str(gre)[:300])


def test_deep_segment_rewriters_and_repeated_paragraph_map():
    import time
    n = 1100
    text = "x" * n
    run = ('<w:r><w:rPr><w:b/></w:rPr><w:t>' + text + '</w:t></w:r>')
    bold_items = [(i, i + 1, i % 2 == 0) for i in range(n)]
    rpr_items = [(i, i + 1, "<w:b/>" if i % 2 == 0 else "") for i in range(n)]
    try:
        out_bold = fmt._rewrite_run_bold_segments(run, bold_items)
        out_rpr = fmt._rewrite_run_rpr_segments(run, rpr_items)
        ok = (out_bold.count("<w:t") == n and out_rpr.count("<w:t") == n)
        detail = ""
    except RecursionError as exc:
        ok, detail = False, f"RecursionError: {exc}"
    check("deep run-segment rewrites are iterative (no RecursionError)", ok, detail)
    paras = [(0, 0, '<w:p><w:r><w:t></w:t></w:r></w:p>')] * 4000
    changed = list(paras)
    changed[2000] = (0, 0, '<w:p><w:r><w:t>changed paragraph</w:t></w:r></w:p>')
    start = time.monotonic()
    mapping = fmt._map_paragraph_indices(paras, changed)
    elapsed = time.monotonic() - start
    check("repeated paragraph strings map without quadratic blow-up",
          len(mapping) == 3999 and 2000 not in mapping and elapsed < 1.0,
          f"mapped={len(mapping)} elapsed={elapsed:.3f}s")


def test_stage_formatting_evidence_is_remapped_and_unpaired_is_reported():
    import inspect
    tmp = scratch("fb1222_meta_")
    old_name = "mainText-0xaaaaaaaaaaaa.docx"
    new_name = "mainText-0xbbbbbbbbbbbb.docx"
    rec = {
        "zotero_fields": {"documents": [{"file": old_name}]},
        "format_fix": {"documents": [{"file": old_name}]},
        "run_format_fix": {"fixed": [{"file": old_name}]},
        "caption_weight_fix": {"fixed": [{"file": old_name}]},
    }
    dirp = tmp / "revised"
    dirp.mkdir()
    pp._remap_retokenized_paths(rec, dirp, {old_name: new_name})
    check("retokenization remaps run_format_fix and caption_weight_fix evidence",
          all(v["documents"][0]["file"] == new_name
              for v in (rec["zotero_fields"], rec["format_fix"]))
          and rec["run_format_fix"]["fixed"][0]["file"] == new_name
          and rec["caption_weight_fix"]["fixed"][0]["file"] == new_name,
          str(rec)[:400])
    src = inspect.getsource(pp.postcheck_revision_repair)
    check("revision-repair copy-back keeps the new formatting reports",
          "run_format_fix" in src and "caption_weight_fix" in src
          and "_remap_retokenized_paths" in src)
    inp, pkg = tmp / "inp", tmp / "pkg"
    inp.mkdir(); pkg.mkdir()
    shutil.copy2(_make(tmp, "a1.docx", _base_xml()),
                 inp / "submit-a-0xaaaaaaaaaaaa.docx")
    shutil.copy2(_make(tmp, "a2.docx", _base_xml()),
                 inp / "submit-a-0xbbbbbbbbbbbb.docx")
    shutil.copy2(_make(tmp, "c.docx", _candidate_xml()),
                 pkg / "submit-a-0xcccccccccccc.docx")
    gre = pp.restore_stage_run_formatting(inp, pkg, aggressive=True)
    cap = pp.restore_stage_caption_weight(inp, pkg)
    check("ambiguous base pairing is reported by both stage helpers",
          len(gre.get("unpaired") or []) == 1
          and len(cap.get("unpaired") or []) == 1,
          str((gre.get("unpaired"), cap.get("unpaired")))[:400])


def main():
    try:
        for fn in (test_scan_reports_general_formatting_anomalies,
                   test_large_changed_paragraph_map_is_not_quadratic,
                   test_scanner_reports_caption_weight_regression,
                   test_restore_preserves_panel_bold_and_fields,
                   test_generic_restore_catches_uniform_formatting_drift_and_structure_loss,
                   test_generic_run_formatting_restores_emphasis,
                   test_stage_helper_pairs_by_version_token_free_name,
                   test_deep_segment_rewriters_and_repeated_paragraph_map,
                   test_stage_formatting_evidence_is_remapped_and_unpaired_is_reported):
            try:
                fn()
            except Exception as exc:                                # noqa: BLE001
                check(f"{fn.__name__} raised", False, f"{type(exc).__name__}: {exc}")
    finally:
        for d in TMPDIRS:
            shutil.rmtree(d, ignore_errors=True)
    print()
    if FAILS:
        print(f"{len(FAILS)} CHECK(S) FAILED: {', '.join(FAILS)}")
        return 1
    print("ALL 2026-12-22 CAPTION-WEIGHT REGRESSION CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
