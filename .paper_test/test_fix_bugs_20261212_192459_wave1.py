#!/usr/bin/env python3
"""Fix-bugs regressions for run 20261212-192459 (wave 1).

Run:  python3 .paper_test/test_fix_bugs_20261212_192459_wave1.py

Every check pins one candidate re-validated on this tree. The fixtures are
hermetic: the corrupt/forged DOCX packages, the minimal state root and the
temporary bundles are built under this suite's TMPDIR.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import tracemalloc
import zipfile
from pathlib import Path

WS = Path(__file__).resolve().parent.parent


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("fix_20261212_192459", WS / "paper_refine_pipeline.py")
fmt = _load("fix_20261212_192459_fmt", WS / "paper_docx_format.py")
count_words = _load("fix_20261212_192459_count",
                    WS / "paper-skills" / "paper-review" / "scripts" / "count_words.py")
convert_corpus = _load("fix_20261212_192459_convert",
                       WS / "paper-skills" / "paper-review" / "scripts" / "convert_corpus.py")
extract_numbers = _load("fix_20261212_192459_numbers",
                        WS / "paper-skills" / "paper-review" / "scripts" / "extract_numbers.py")

FAILS: list[str] = []
TMPDIRS: list[Path] = []


def check(name: str, cond, detail="") -> None:
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
DOC = (f'<w:document xmlns:w="{W_NS}"><w:body>'
       '<w:p><w:r><w:t>Hello body.</w:t></w:r></w:p></w:body></w:document>')
STYLES = f'<w:styles xmlns:w="{W_NS}"></w:styles>'
SETTINGS = f'<w:settings xmlns:w="{W_NS}"></w:settings>'
BASE_PARTS = {"word/document.xml": DOC, "word/styles.xml": STYLES,
              "word/settings.xml": SETTINGS}


def make_docx(path: Path, members: dict) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return path


def corrupt_member(path: Path, name: str) -> None:
    """Flip compressed bytes so deflate raises zlib.error on read."""
    with zipfile.ZipFile(path) as z:
        offset = z.getinfo(name).header_offset
    data = bytearray(path.read_bytes())
    nlen = struct.unpack_from("<H", data, offset + 26)[0]
    elen = struct.unpack_from("<H", data, offset + 28)[0]
    start = offset + 30 + nlen + elen
    for i in range(start, min(start + 8, len(data))):
        data[i] ^= 0xFF
    path.write_bytes(data)


def forge_central_size(path: Path, names, declared: int = 10) -> None:
    """Forge ONLY the central-directory uncompressed size of `names`."""
    data = bytearray(path.read_bytes())
    done, pos = set(), 0
    while True:
        pos = data.find(b"PK\x01\x02", pos)
        if pos < 0:
            break
        nlen = struct.unpack_from("<H", data, pos + 28)[0]
        name = data[pos + 46:pos + 46 + nlen].decode("utf-8", "replace")
        if name in names:
            struct.pack_into("<I", data, pos + 24, declared)
            done.add(name)
        pos += 46 + nlen
    assert done == set(names), (done, names)
    path.write_bytes(data)


def peak_bytes(fn):
    tracemalloc.start()
    try:
        result = fn()
    finally:
        _cur, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
    return result, peak


# ---------------------------------------------------------------- F01/F02
def test_deletion_vocabulary() -> None:
    print("\n== F01/F02: valid deletion dispositions are accepted ==")
    ok = [
        "OK — the value is still in Table 2",
        "OK — the value is also in Table 2",
        "OK — the value is now in Table 2",
        "OK — the value is in Table 2",
    ]
    for reason in ok:
        check(f"F01 accepted: {reason}", pp._deletion_disposition_ok(reason, False))
    check("F02 'cannot be lost' is a negated loss",
          pp._deletion_disposition_ok(
              "OK — duplicate; the value cannot be lost", False))
    check("F02 'can't be lost' is a negated loss",
          pp._deletion_disposition_ok(
              "OK — duplicate; the value can't be lost", False))
    check("F02 a real loss is still refused",
          not pp._deletion_disposition_ok("OK — duplicate; the value was lost", False))


# ---------------------------------------------------------------- F03
def test_pkg4_gap_rows() -> None:
    print("\n== F03: a PKG-4 coverage gap is not a fake citation ==")
    tmp = scratch("fb03_")
    root = tmp / "corpus"
    root.mkdir()
    (root / "submit-main.txt").write_text("See Figure 1.\n" + ("x" * 200),
                                          encoding="utf-8")
    (root / "Figure1.png").write_bytes(b"png")
    old = pp.PACKAGE_TEXT_BYTES_LIMIT
    pp.PACKAGE_TEXT_BYTES_LIMIT = 50
    try:
        rows = pp.package_display_item_rows(root)
        obligations = pp.cold_start_obligation_rows(root)
        summary = pp.evidence_pack_summary({"display_items": {"rows": rows}})
    finally:
        pp.PACKAGE_TEXT_BYTES_LIMIT = old
    check("F03 the scanner records a gap row", bool(rows) and rows[0].get("gap"), rows)
    cited = [r for r in obligations if r.get("family") == "cited display item"]
    check("F03 the obligation row is a gap, not a missing item",
          bool(cited) and cited[0].get("resolves") == "gap"
          and "None" not in str(cited[0].get("obligation")), cited)
    check("F03 the summary does not count the gap as a missing item",
          "missing display items 0" in summary and "1 coverage gap(s)" in summary,
          summary)


# ---------------------------------------------------------------- F04..F09
def test_corrupt_and_forged_docx() -> None:
    print("\n== F04/F05/F06/F07/F09: corrupt and forged DOCX members degrade ==")
    tmp = scratch("fb04_")
    corrupt = make_docx(tmp / "corrupt.docx", dict(BASE_PARTS))
    corrupt_member(corrupt, "word/document.xml")
    check("F04 a corrupt exemplar returns None",
          pp._docx_exemplar_text(corrupt) is None)

    tpl = make_docx(tmp / "tpl.docx", dict(BASE_PARTS))
    r = fmt.apply_word_template(corrupt, tmp / "f05_out.docx", tpl)
    check("F05 apply_word_template reports a corrupt member",
          r.get("ok") is False and "error" in r, r)

    media_corrupt = make_docx(tmp / "media_corrupt.docx",
                              dict(BASE_PARTS,
                                   **{"word/media/image1.png": b"\x89PNG" + b"x" * 1000}))
    corrupt_member(media_corrupt, "word/media/image1.png")
    check("F09 the binary-part inventory ignores a corrupt media member",
          pp._repair_binary_parts(media_corrupt) == {})

    r = fmt.strip_reference_sentences(corrupt, tmp / "f38a_out.docx", lambda _t: False)
    check("F38 strip_reference_sentences reports a corrupt member",
          r.get("ok") is False and "unreadable DOCX" in str(r.get("error")), r)
    r = fmt.strip_local_path_links(corrupt, tmp / "f38b_out.docx")
    check("F38 strip_local_path_links reports a corrupt member",
          r.get("ok") is False and "unreadable DOCX" in str(r.get("error")), r)
    r = fmt.refresh_zotero_package(corrupt, tmp / "f40_out.docx")
    check("F40 refresh_zotero_package reports a corrupt member",
          r.get("ok") is False and "unreadable DOCX" in str(r.get("skip")), r)

    # A corrupt `.rels` member is skipped, not raised: local_path_link_rows is a
    # read-only reporter with the same unreadable-package contract as the strip
    # helpers (R03).
    rels_corrupt = make_docx(tmp / "rels_corrupt.docx", dict(
        BASE_PARTS,
        **{"word/_rels/document.xml.rels":
           '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
           'relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats'
           '.org/officeDocument/2006/relationships/attachedTemplate" '
           'Target="file:///C:/Users/x/t.dotx"/></Relationships>'}))
    corrupt_member(rels_corrupt, "word/_rels/document.xml.rels")
    try:
        rows = fmt.local_path_link_rows(rels_corrupt)
    except Exception as e:                                        # noqa: BLE001
        rows = f"{type(e).__name__}: {e}"
    check("R03 local_path_link_rows skips a corrupt .rels member", rows == [], rows)

    # A forged SMALL central-directory size must not inflate the whole member.
    bomb = make_docx(tmp / "bomb.docx",
                     dict(BASE_PARTS, **{"word/media/big.bin": b"Z" * (8 * 1024 * 1024)}))
    forge_central_size(bomb, ["word/media/big.bin"])
    old = fmt.MAX_DOCX_PART_BYTES
    fmt.MAX_DOCX_PART_BYTES = 1024
    try:
        _r, peak = peak_bytes(
            lambda: fmt.apply_word_template(bomb, tmp / "f05_bomb.docx", tpl))
        check("F05 a forged size does not inflate the member", peak < 2_000_000,
              f"peak={peak}")
        _r, peak = peak_bytes(
            lambda: fmt.repair_layout_package(bomb, tmp / "f06_bomb.docx"))
        check("F06 repair-layout uses the bounded part reader", peak < 2_000_000,
              f"peak={peak}")

        # The template's header/footer harvest reads media too: a forged size on
        # a TEMPLATE media part must be refused by the bounded reader (R01).
        R_NS = ("http://schemas.openxmlformats.org/officeDocument/2006/"
                "relationships")
        tpl_doc = (f'<w:document xmlns:w="{W_NS}" xmlns:r="{R_NS}"><w:body>'
                   '<w:p><w:r><w:t>Template body</w:t></w:r></w:p>'
                   '<w:sectPr><w:headerReference w:type="default" r:id="rIdH"/>'
                   '</w:sectPr></w:body></w:document>')
        tpl_rels = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/'
                    '2006/relationships">'
                    f'<Relationship Id="rIdH" Type="{R_NS}/header" '
                    'Target="header1.xml"/></Relationships>')
        hdr = (f'<w:hdr xmlns:w="{W_NS}" xmlns:r="{R_NS}"><w:p><w:r><w:drawing>'
               '<a:blip xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/'
               'main" r:embed="rIdI"/></w:drawing></w:r></w:p></w:hdr>')
        hdr_rels = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/'
                    '2006/relationships">'
                    f'<Relationship Id="rIdI" Type="{R_NS}/image" '
                    'Target="media/logo.png"/></Relationships>')
        media_tpl = make_docx(tmp / "media_tpl.docx", dict(
            BASE_PARTS,
            **{"word/document.xml": tpl_doc,
               "word/_rels/document.xml.rels": tpl_rels,
               "word/header1.xml": hdr,
               "word/_rels/header1.xml.rels": hdr_rels,
               "word/media/logo.png": b"\x89PNG" + b"Q" * (8 * 1024 * 1024)}))
        forge_central_size(media_tpl, ["word/media/logo.png"])
        src_ok = make_docx(tmp / "src_ok.docx", dict(BASE_PARTS))
        r, peak = peak_bytes(lambda: fmt.apply_word_template(
            src_ok, tmp / "r01_out.docx", media_tpl))
        check("R01 a forged template-media size does not inflate the member",
              r.get("ok") is False and peak < 2_000_000,
              f"ok={r.get('ok')} peak={peak}")

        with zipfile.ZipFile(bomb) as z:
            check("F07 convert_corpus reads the DOCX part bounded",
                  convert_corpus._docx_part(z, "word/media/big.bin") is None)
            check("F07 convert_corpus reads the XLSX part bounded",
                  convert_corpus._xlsx_part(z, "word/media/big.bin") is None)
    finally:
        fmt.MAX_DOCX_PART_BYTES = old

    # count_words reads word/document.xml, so the bomb must be that part.
    doc_bomb = make_docx(tmp / "doc_bomb.docx", {
        "word/document.xml": (f'<w:document xmlns:w="{W_NS}"><w:body><w:p><w:r><w:t>'
                              + ("a" * (8 * 1024 * 1024))
                              + "</w:t></w:r></w:p></w:body></w:document>"),
        "word/styles.xml": STYLES})
    forge_central_size(doc_bomb, ["word/document.xml"])
    old = count_words.MAX_DOCX_PART_BYTES
    count_words.MAX_DOCX_PART_BYTES = 1024
    try:
        _r, peak = peak_bytes(lambda: count_words.docx_paragraph_text(doc_bomb))
        check("F07 count_words does not inflate a forged-size member",
              peak < 2_000_000, f"peak={peak}")
    finally:
        count_words.MAX_DOCX_PART_BYTES = old


# ---------------------------------------------------------------- F11
def test_repair_same_severity_swap() -> None:
    print("\n== F11: a same-severity finding swap is a regression ==")
    before = {"format": {"rows": [{"rule": "FMT-A", "severity": "low",
                                   "document": "d", "location": "1"}]}}
    after = {"format": {"rows": [{"rule": "FMT-B", "severity": "low",
                                  "document": "d", "location": "2"}]}}
    delta = pp.stage_evidence_delta(before, after)
    problems = pp.repair_regression_problems(delta)
    check("F11 the delta records row identities",
          bool(delta["format_rows"].get("row_ids_before"))
          and bool(delta["format_rows"].get("row_ids_after")), delta)
    check("F11 the gate reports the newly introduced low row",
          any("new low-severity" in p and "FMT-B" in p for p in problems), problems)


# ---------------------------------------------------------------- F12/F15/F16/F18/F19/F20
def test_unbounded_agent_integers() -> None:
    print("\n== F12/F15/F16/F18/F19/F20: huge agent integers do not crash ==")
    huge = "9" * 5000
    check("F12 _run_sizes ignores a huge w:sz",
          fmt._run_sizes('<w:r><w:rPr><w:sz w:val="' + huge + '"/></w:rPr></w:r>') == [])
    check("F15 normalise_check_id leaves a huge id unchanged",
          pp.normalise_check_id("M" + huge) == "M" + huge)
    check("F15 _split_check_owned survives a huge id",
          isinstance(pp._split_check_owned("aspects", True, "M" + huge), bool))
    check("F15 dedup_class_id leaves a huge id unchanged",
          pp.dedup_class_id("M" + huge) == "M" + huge)
    check("F16 _category2_count ignores a huge category",
          pp._category2_count([{"category": huge}]) == 0)

    tmp = scratch("fb16_")
    (tmp / "guided_review").mkdir()
    (tmp / "guided_review" / "findings.json").write_text(json.dumps({"findings": [{
        "id": "JF-1", "check": "JF", "concern": "C1", "category": huge,
        "severity": "Major", "status": "resolvable", "location": "main.md:1",
        "evidence": "quote"}]}))
    errs, _warns, _counts = pp.concerns_finding_list_problems(
        tmp, {"concerns": [{"id": "C1", "disposition": "to-fix",
                            "quote": "quote"}]})
    check("F16 the concern audit reports a huge category, not a crash",
          any("category" in e for e in errs), errs[:3])
    audit_problems = pp.audit_artifact_problems(
        {"dispositions": [], "adds": [{
            "id": "AU-1", "category": huge, "check": "M1", "severity": "Major",
            "location": "main.md:1", "evidence": "0123456789",
            "problem": "0123456789012345678901"}]}, [])
    check("F16 the resume audit reports a huge category, not a crash",
          any("category" in e for e in audit_problems), audit_problems[:3])

    check("F18 a huge figure range is ignored",
          pp._pkg4_cited_labels(huge + "-" + huge) == [])
    for label, fn in (
            ("F19 parse_only_rounds", lambda: pp.parse_only_rounds(huge, "x")),
            ("F19 _session_token", lambda: pp._session_token("w" + huge, "x")),
            ("F19 _judge_selector_token",
             lambda: pp._judge_selector_token("j" + huge, "x"))):
        try:
            fn()
            ok = False
        except SystemExit as e:
            ok = e.code == 2
        check(f"{label} dies with the usage exit code", ok)

    base = tmp / "base"
    base.mkdir()
    (base / "main.md").write_text("one\ntwo\n")
    problem = pp._base_location_problem("base/main.md:" + huge, base)
    check("F20 a huge base locator is reported as implausible",
          "implausible" in problem, problem)


# ---------------------------------------------------------------- F22/F24/F26/F28/F29
def test_unbounded_report_integers() -> None:
    print("\n== F22/F24/F26/F28/F29: huge report integers do not crash ==")
    huge = "9" * 5000

    # F22: a minimal sandbox with an empty revision report and a huge count.
    tmp = scratch("fb22_")
    root = tmp / "root"
    sb = root / "runs" / "r1"
    (sb / "revised").mkdir(parents=True)
    (root / "reports").mkdir()
    (sb / "revised" / "revision_report.json").write_text("{}")
    (sb / "revised" / "MANUAL_STEPS.md").write_text(
        f"# MANUAL_STEPS — what the author must do (9{huge} hand-off items)\n")
    fake_ctx = type("FakeCtx", (), {"root": root, "runs_dir": root / "runs",
                                    "reports_dir": root / "reports"})()
    old_champion = pp.champion_producing_run
    pp.champion_producing_run = lambda _ctx, _final: {"id": "r1", "kind": "revision"}
    try:
        info = pp.collect_open_review_items(fake_ctx, {"round": 1})
    except Exception as e:                                        # noqa: BLE001
        info = {"crash": f"{type(e).__name__}: {e}"}
    finally:
        pp.champion_producing_run = old_champion
    check("F22 a huge hand-off count is recorded as malformed",
          "crash" not in info and bool(info.get("manual_steps_malformed")), info)

    check("F24 a huge T-id is not parsed",
          pp._manual_todo_ids("T-" + huge) == [])

    check("F26 a huge n count keeps its raw text as the key",
          extract_numbers._metric_key("n", huge) == huge)

    check("F28 a huge M heading is reported, not crash",
          any("malformed" in p for p in
              pp.adopt_sweep_problems([], "## M" + huge + " — x\n")))
    check("F28 a huge M proposal is reported, not crash",
          any("malformed" in p for p in
              pp.adopt_sweep_problems([("M" + huge, "x", "")], "## M1 — x\n")))
    check("F28 parse_sweep_proposals reports a huge M id",
          "malformed" in " ".join(
              pp.parse_sweep_proposals("## M" + huge + " — x\nPurpose: y\n"
                                       "Enumeration: y\nArtifact: y\nFinding rule: y\n")[1]))
    check("F29 dedup_location_of ignores a huge line",
          pp.dedup_location_of("line " + huge + " foo")[0] is None)
    try:
        para = pp._repair_location_regions("alpha\nbeta\ngamma\n",
                                           "paragraph " + huge + " bar")
    except Exception as e:                                        # noqa: BLE001
        para = f"{type(e).__name__}: {e}"
    check("F29 _repair_location_regions fails closed on a huge paragraph",
          para is None, para)


# ---------------------------------------------------------------- F31/F32
def test_bundle_preflights() -> None:
    print("\n== F31/F32: a bundle is exact and complete before it executes ==")
    tmp = scratch("fb31_")
    bundle = tmp / "bundle"
    bundle.mkdir()
    shutil.copy2(WS / "paper_refine_pipeline.py", bundle / "paper_refine_pipeline.py")
    for name in pp.PIPELINE_ASSET_DIRS:
        (bundle / name).mkdir(parents=True, exist_ok=True)
    for name in pp.PIPELINE_REQUIRED_PARTS:
        p = bundle / name
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.name != "p00_prelude.py":
            p.write_text("")
    shutil.copy2(WS / "paper_pipeline_parts" / "p00_prelude.py",
                 bundle / "paper_pipeline_parts" / "p00_prelude.py")
    for name in tuple(pp.PIPELINE_MODULE_FILES) + tuple(pp.PIPELINE_REQUIRED_ASSET_FILES):
        p = bundle / name
        p.parent.mkdir(parents=True, exist_ok=True)
        if not p.exists():
            p.write_text("")
    marker = tmp / "PWNED"
    marker_early = tmp / "PWNED_EARLY"
    (bundle / "paper_pipeline_parts" / "p00_evil.py").write_text(
        f"open({str(marker_early)!r}, 'w').write('x')\n")
    (bundle / "paper_pipeline_parts" / "p99_evil.py").write_text(
        f"open({str(marker)!r}, 'w').write('x')\n")
    r = subprocess.run([sys.executable, str(bundle / "paper_refine_pipeline.py"), "--help"],
                       capture_output=True, text=True, timeout=120)
    check("F31 an unlisted pipeline part is refused",
          r.returncode != 0 and "unlisted" in (r.stdout + r.stderr), r.stderr[-300:])
    check("F31 no unlisted part executed (including one sorting before p00)",
          not marker.exists() and not marker_early.exists())

    fmt_bundle = tmp / "fmt_bundle"
    fmt_bundle.mkdir()
    shutil.copy2(WS / "paper_docx_format.py", fmt_bundle / "paper_docx_format.py")
    (fmt_bundle / "paper_docx_format_parts").mkdir()
    for name in ("p00_core.py", "p01_text_rules.py", "p02_layout_edit.py"):
        shutil.copy2(WS / "paper_docx_format_parts" / name,
                     fmt_bundle / "paper_docx_format_parts" / name)
    r = subprocess.run([sys.executable, str(fmt_bundle / "paper_docx_format.py"), "--help"],
                       capture_output=True, text=True, timeout=120)
    check("F32 a partial formatter bundle is refused before exec",
          r.returncode != 0 and "p03_report_cli.py" in r.stderr
          and "NameError" not in r.stderr, r.stderr[-300:])


# ---------------------------------------------------------------- F34/F36/F37
def test_state_and_numbering() -> None:
    print("\n== F34/F36/F37: empty scores, huge numbering ids, bool round ==")
    check("F34 an empty score record is not a per-version panel",
          pp.scores_per_version_label({}) == "not recorded")
    check("F34 a real per-version map still names itself",
          pp.scores_per_version_label(
              {"scores_per_version": None,
               "scores_per_version_by_version": {"wstruct1": 2}})
          == "per-version (see `scores_per_version_by_version`)")

    tmp = scratch("fb34_")
    root = tmp / "root"
    (root / "reports").mkdir(parents=True)
    (root / "runs").mkdir()
    ctx = pp.Ctx(root)
    ctx.cfg = {"rounds": 1, "judges": 2, "rewrites": 1, "revises": 0,
               "source": "f34"}
    ctx.state = {"version": pp.STATE_VERSION, "runs": {}, "rounds": {},
                 "pinned": [], "log": [], "original_digest": "d",
                 "config": ctx.cfg}
    final = {"round": 1,
             "stored": {"champion": "wstruct1", "pin_path": "pinned/r1_wstruct1",
                        "pin_digest": "d" * 64, "winner_dir": "round1_winner",
                        "plan": {}},
             "pin": {"digest": "d" * 64}}
    try:
        text = pp.build_decision_report(
            ctx, [], {"pristine_ok": True, "pristine_detail": "ok",
                      "pinned_errors": [], "recovery": []}, [], final)
    except Exception as e:                                        # noqa: BLE001
        text = f"{type(e).__name__}: {e}"
    check("F34 an empty decision report claims no per-version panel",
          "PER-VERSION panel" not in text
          and "scores_per_version_by_version" not in text
          and "here: not recorded" in text, text[:200])

    huge = "9" * 5000
    tpl = ('<w:numbering xmlns:w="x"><w:abstractNum w:abstractNumId="' + huge + '">'
           '<w:lvl w:ilvl="0"/></w:abstractNum>'
           '<w:num w:numId="1"><w:abstractNumId w:val="' + huge + '"/></w:num>'
           '</w:numbering>')
    src = ('<w:numbering xmlns:w="x"><w:abstractNum w:abstractNumId="7">'
           '<w:lvl w:ilvl="0"/></w:abstractNum>'
           '<w:num w:numId="7"><w:abstractNumId w:val="7"/></w:num></w:numbering>')
    merged = fmt._merge_source_lists(
        {"word/numbering.xml": tpl.encode(),
         "word/document.xml": (b'<w:document xmlns:w="x"><w:p><w:pPr><w:numPr>'
                               b'<w:numId w:val="7"/></w:numPr></w:pPr></w:p>'
                               b'</w:document>')},
        src, re.compile(r"word/document\.xml"))
    check("F36 a huge template numbering id is ignored when picking the next id",
          merged == {"7": "8"}, merged)

    tmp = scratch("fb37_")
    root = tmp / "root"
    (root / "non-revised").mkdir(parents=True)
    (root / "pipeline_config.json").write_text("{}")
    state = {"version": 3, "runs": {"r1": {
        "id": "r1", "kind": "rewrite", "round": True,
        "sandbox": "runs/r1", "status": "done"}},
        "rounds": {}, "pinned": [], "log": []}
    (root / "state.json").write_text(json.dumps(state))
    try:
        pp.Ctx(root).load(need_cfg=True, read_only=True)
        refused = ""
    except SystemExit as e:
        refused = str(e.code)
    check("F37 Ctx.load refuses a boolean run round", refused == "1", refused)


def main() -> int:
    test_deletion_vocabulary()
    test_pkg4_gap_rows()
    test_corrupt_and_forged_docx()
    test_repair_same_severity_swap()
    test_unbounded_agent_integers()
    test_unbounded_report_integers()
    test_bundle_preflights()
    test_state_and_numbering()
    print()
    if FAILS:
        print(f"FAILED ({len(FAILS)}):")
        for name in FAILS:
            print(f"  - {name}")
        return 1
    print("OK: all fix-bugs regressions passed")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        for _tmp in TMPDIRS:
            shutil.rmtree(_tmp, ignore_errors=True)
