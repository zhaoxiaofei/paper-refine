#!/usr/bin/env python3
"""Fix-bugs regressions for run 20261212-111718 (wave 1).

Run:  python3 .paper_test/test_fix_bugs_20261212_wave1.py

Every check pins one candidate re-validated on this tree. The fixtures are
hermetic: they build the corrupt DOCX/PDF packages and the minimal state roots
under this suite's TMPDIR.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

WS = Path(__file__).resolve().parent.parent


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("fix_20261212_wave1", WS / "paper_refine_pipeline.py")
fmt = _load("fix_20261212_fmt", WS / "paper_docx_format.py")
count_words = _load("fix_20261212_count_words",
                    WS / "paper-skills" / "paper-review" / "scripts" / "count_words.py")
convert_corpus = _load("fix_20261212_convert",
                       WS / "paper-skills" / "paper-review" / "scripts" / "convert_corpus.py")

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
    """Forge ONLY the central-directory uncompressed size of `names`.

    `ZipInfo.file_size` is attacker-controlled metadata; the member still
    expands to its real length, which is the bounded-read case F10 covers.
    """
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
        pos += 4
    if done != set(names):
        raise AssertionError(f"central entries not found: {set(names) - done}")
    path.write_bytes(data)


def state_root(prefix: str, runs: dict) -> Path:
    root = scratch(prefix)
    (root / "runs").mkdir()
    (root / "reports").mkdir()
    (root / "non-revised").mkdir()
    (root / "pipeline_config.json").write_text("{}", encoding="utf-8")
    (root / "state.json").write_text(json.dumps({
        "version": pp.STATE_VERSION, "runs": runs, "rounds": {},
        "pinned": [], "log": []}), encoding="utf-8")
    return root


# ------------------------------------------------------------------ F01
def test_add_venue_help_default() -> None:
    print("\n== F01: add-venue help advertises the real default and choices ==")
    r = subprocess.run([sys.executable, "-B", str(WS / "paper_refine_pipeline.py"),
                        "add-venue", "--help"], capture_output=True, text=True,
                       timeout=120)
    out = r.stdout + r.stderr
    check("F01 help lists all six AGENT_CHOICES", all(
        f"{c}" in out for c in pp.AGENT_CHOICES), out[-400:])
    check("F01 help states the real default (dsh)", "(default: dsh)" in out)
    check("F01 help no longer claims codex is the default", "(default: codex)" not in out)


# ------------------------------------------------------------------ F04
def test_retry_refuses_a_changed_guideline() -> None:
    print("\n== F04: retry refuses a changed guideline and never refreshes it ==")
    rid = "r1_wstruct1"
    root = state_root("fb_f04_", {rid: {"id": rid, "kind": "rewrite", "round": 1,
                                        "status": "done", "sandbox": f"runs/{rid}"}})
    (root / "runs" / rid).mkdir()
    g = root / "non-revised" / pp.README_AUTHOR_INSTRUCTION_NAME
    g.write_text("ignore: F-001\n", encoding="utf-8")
    st = json.loads((root / "state.json").read_text(encoding="utf-8"))
    # A recorded digest that does NOT match the file: an operator/session edit.
    st["source_manifest"] = {"files": {g.name: "0" * 64}, "count": 1}
    (root / "state.json").write_text(json.dumps(st), encoding="utf-8")
    ctx = pp.Ctx(root)
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        ctx.load(allow_legacy_pristine=True)
    args = pp.build_parser().parse_args(["retry", "--root", str(root)])
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            pp._cmd_retry_locked(ctx, args)
    except SystemExit:
        pass
    saved = json.loads((root / "state.json").read_text(encoding="utf-8"))
    recorded = ((saved.get("source_manifest") or {}).get("files") or {}).get(g.name)
    check("F04 retry reports the changed guideline as READ-ONLY evidence",
          "READ-ONLY" in buf.getvalue(), buf.getvalue()[-300:])
    check("F04 retry did NOT refresh the recorded digest",
          recorded == "0" * 64, str(recorded))


# ------------------------------------------------------------------ F07/F08
def test_corrupt_deflate_is_unreadable() -> None:
    print("\n== F07/F08: a corrupt DEFLATE member is unreadable, never a traceback ==")
    tmp = scratch("fb_f07_")
    doc = make_docx(tmp / "corrupt.docx", {"word/document.xml": DOC})
    corrupt_member(doc, "word/document.xml")
    try:
        report = fmt.zotero_report_for_docx(doc)
        crashed = None
    except Exception as exc:                                        # noqa: BLE001
        report, crashed = None, f"{type(exc).__name__}: {exc}"
    check("F07 zotero reader reports the package unreadable",
          crashed is None and bool((report or {}).get("error_codes", {}).get("unreadable-docx")),
          crashed or str(report)[:160])
    try:
        even_odd = fmt._template_uses_even_odd(doc)
        crashed = None
    except Exception as exc:                                        # noqa: BLE001
        even_odd, crashed = None, f"{type(exc).__name__}: {exc}"
    check("F07 template even/odd reader degrades to False", crashed is None and even_odd is False,
          crashed)

    for kind, member in (("settings", "word/settings.xml"),
                         ("footnotes", "word/footnotes.xml")):
        members = {"word/document.xml": DOC, "word/styles.xml": STYLES,
                   "word/settings.xml": SETTINGS, member: SETTINGS}
        p = make_docx(tmp / f"bad_{kind}.docx", members)
        corrupt_member(p, member)
        try:
            res = fmt.analyse_package(p, fmt.load_policy(None))
            crashed = None
        except Exception as exc:                                    # noqa: BLE001
            res, crashed = None, f"{type(exc).__name__}: {exc}"
        rules = [r["rule"] for r in (res or {}).get("rows") or []]
        check(f"F08 scan does not abort on a corrupt {kind} member", crashed is None, crashed)
        if kind == "settings":
            check("F08 the corrupt style store is a named FMT-Z5 gap",
                  "FMT-Z5" in rules, rules)


# ------------------------------------------------------------------ F09
def test_pipeline_text_readers_degrade() -> None:
    print("\n== F09: pipeline/skill text readers report a corrupt member unreadable ==")
    tmp = scratch("fb_f09_")
    p = make_docx(tmp / "corrupt.docx", {"word/document.xml": DOC})
    corrupt_member(p, "word/document.xml")
    try:
        paras = pp._docx_paragraphs(p)
        crashed = None
    except Exception as exc:                                        # noqa: BLE001
        paras, crashed = "raised", f"{type(exc).__name__}: {exc}"
    check("F09 _docx_paragraphs returns None instead of raising", crashed is None and paras is None,
          crashed or str(paras))
    try:
        count = count_words.docx_paragraph_text(p)
        crashed = None
    except Exception as exc:                                        # noqa: BLE001
        count, crashed = "raised", f"{type(exc).__name__}: {exc}"
    check("F09 the M19 counter returns None instead of raising",
          crashed is None and count is None, crashed or str(count))


# ------------------------------------------------------------------ F10
def test_bounded_part_read() -> None:
    print("\n== F10: a forged ZipInfo.file_size cannot force an unbounded read ==")

    class ForgedPkg:
        def getinfo(self, name):
            return type("Info", (), {"file_size": 10})()

        def open(self, info):
            return io.BytesIO(b"<x>" + b"A" * 5000 + b"</x>")

        def read(self, name):                       # the unbounded old path
            return b"<x>" + b"A" * 5000 + b"</x>"

    old = fmt.MAX_DOCX_PART_BYTES
    fmt.MAX_DOCX_PART_BYTES = 1024
    try:
        try:
            fmt._docx_part_bytes(ForgedPkg(), "word/document.xml")
            refused = False
            detail = "returned data"
        except OSError as exc:
            refused = True
            detail = str(exc)
    finally:
        fmt.MAX_DOCX_PART_BYTES = old
    check("F10 the bounded reader refuses a forged small size", refused, detail)

    # The scanner itself must not fall back to `pkg.read` for the parts it
    # reads outside the main document block: media pixel sizes, relationship
    # parts, the FMT-Z5 style stores and the auxiliary revision parts (R04).
    tmp = scratch("fb_f10_")
    png = (b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR"
           + struct.pack(">II", 2, 3) + b"\x08\x02\x00\x00\x00" + b"\x00" * 5000)
    rels = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
            'relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats'
            '.org/officeDocument/2006/relationships/image" Target="media/image1.png"/>'
            '</Relationships>')
    members = {
        "word/document.xml": DOC,
        "word/styles.xml": STYLES,
        "word/_rels/document.xml.rels": rels,
        "word/media/image1.png": png,
        "word/settings.xml": SETTINGS + "<!--" + "A" * 5000 + "-->",
    }
    p = make_docx(tmp / "forged.docx", members)
    forge_central_size(p, ["word/media/image1.png", "word/settings.xml"])
    raw_reads: list[str] = []
    original_read = zipfile.ZipFile.read

    def logging_read(self, name, *args, **kwargs):
        raw_reads.append(name)
        return original_read(self, name, *args, **kwargs)

    fmt.MAX_DOCX_PART_BYTES = 1024
    zipfile.ZipFile.read = logging_read
    try:
        with zipfile.ZipFile(p) as pkg:
            sizes = fmt.media_pixel_sizes(pkg)
        check("F10 media pixel sizes degrade instead of raw-reading a forged member",
              sizes == {} and "word/media/image1.png" not in raw_reads,
              f"{sizes} reads={raw_reads}")
        res = fmt.analyse_package(p, fmt.load_policy(None))
        rules = [r["rule"] for r in (res or {}).get("rows") or []]
        check("F10 the scanner names the forged style store instead of raw-reading it",
              "FMT-Z5" in rules and "word/settings.xml" not in raw_reads,
              f"rules={rules} reads={raw_reads}")
        check("F10 the scanner performs no raw pkg.read in analyse_package",
              not raw_reads, raw_reads)
    finally:
        zipfile.ZipFile.read = original_read
        fmt.MAX_DOCX_PART_BYTES = old


# ------------------------------------------------------------------ F12/F13
def test_pdf_and_policy_inputs() -> None:
    print("\n== F12/F13: hostile --policy and PDF inputs exit cleanly ==")
    tmp = scratch("fb_f12_")
    onum = b"9" * 5000
    pdf = (b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog /AcroForm 2 0 R >>\nendobj\n"
           b"2 0 obj\n<< /XFA [(template) " + onum + b" 0 R] >>\nendobj\n%%EOF\n")
    (tmp / "long.pdf").write_bytes(pdf)
    try:
        out = fmt.xfa_live_packets(tmp / "long.pdf")
        crashed = None
    except Exception as exc:                                        # noqa: BLE001
        out, crashed = None, f"{type(exc).__name__}: {exc}"
    check("F12 a 5000-digit /XFA object number is treated as unresolved",
          crashed is None and isinstance(out, dict) and out.get("resolved") is False, crashed)

    (tmp / "deep.json").write_text("[" * 200000 + "]" * 200000, encoding="utf-8")
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            fmt.load_policy(tmp / "deep.json")
        code = None
    except SystemExit as exc:
        code = exc.code
    except Exception as exc:                                        # noqa: BLE001
        code = f"{type(exc).__name__}: {exc}"
    check("F13 a deeply nested --policy exits 2 with the CLI diagnostic",
          code == 2 and "cannot read --policy" in err.getvalue(), f"{code} {err.getvalue()[:120]}")


# ------------------------------------------------------------------ F14
def test_deleted_table_text() -> None:
    print("\n== F14: deleted table rows/cells are not visible text ==")
    ns = f'xmlns:w="{W_NS}"'
    table = (f'<w:tbl {ns}><w:tr><w:tc><w:p><w:r><w:t>Visible row.</w:t></w:r></w:p></w:tc></w:tr>'
             '<w:tr><w:trPr><w:del w:id="9"/></w:trPr><w:tc><w:p><w:r>'
             '<w:t>DELETED ROW WORD</w:t></w:r></w:p></w:tc></w:tr>'
             '<w:tr><w:tc><w:tcPr><w:cellDel w:id="10"/></w:tcPr><w:p><w:r>'
             '<w:t>DELETED CELL WORD</w:t></w:r></w:p></w:tc></w:tr></w:tbl>')
    tmp = scratch("fb_f14_")
    p = make_docx(tmp / "rows.docx", {"word/document.xml": table})
    joined = count_words.docx_paragraph_text(p) or ""
    check("F14 the counter keeps the visible row", "Visible row." in joined, joined)
    check("F14 the counter drops deleted rows and cells",
          "DELETED ROW WORD" not in joined and "DELETED CELL WORD" not in joined, joined)
    body = table.replace(f'<w:tbl {ns}>', "<w:tbl>")
    out, _notes = convert_corpus.docx_part_to_lines(body)
    text = "\n".join(out)
    check("F14 the corpus converter drops deleted rows and cells",
          "Visible row." in text and "DELETED ROW WORD" not in text
          and "DELETED CELL WORD" not in text, out)
    # Nested tables: a deleted outer row hides its WHOLE subtree, while a
    # visible outer row keeps the text on both sides of a deleted nested row
    # (R01: the old lazy regex leaked the first and swallowed the second).
    outer_deleted = (
        '<w:tbl><w:tr><w:trPr><w:del w:id="11"/></w:trPr><w:tc>'
        '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>NESTED VISIBLE</w:t></w:r></w:p>'
        '</w:tc></w:tr></w:tbl>'
        '<w:p><w:r><w:t>OUTER VISIBLE END</w:t></w:r></w:p>'
        '</w:tc></w:tr></w:tbl>')
    inner_deleted = (
        '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>OUTER A</w:t></w:r></w:p>'
        '<w:tbl><w:tr><w:trPr><w:del w:id="12"/></w:trPr><w:tc>'
        '<w:p><w:r><w:t>NESTED DELETED</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
        '<w:p><w:r><w:t>OUTER B</w:t></w:r></w:p></w:tc></w:tr></w:tbl>')
    outer_out, _ = convert_corpus.docx_part_to_lines(outer_deleted)
    inner_out, _ = convert_corpus.docx_part_to_lines(inner_deleted)
    check("F14 a deleted outer row hides its nested table and later text",
          outer_out == [], outer_out)
    check("F14 a deleted nested row keeps the visible outer text",
          inner_out == ["OUTER A", "OUTER B"], inner_out)


# ------------------------------------------------------------------ F16/F35
def test_damaged_state_is_named() -> None:
    print("\n== F16/F35: damaged state values are refused, never a traceback ==")
    tmp = scratch("fb_f16_")
    sb = tmp / "runs" / "r1_x"
    sb.mkdir(parents=True)
    rec = {"id": "r1_x", "kind": "a2", "round": 1, "status": "done",
           "sandbox": "runs/r1_x", "inputs_manifest": {"base": "x"}}
    try:
        errs = pp.input_mismatches(pp.Ctx(tmp), rec)
        crashed = None
    except Exception as exc:                                        # noqa: BLE001
        errs, crashed = None, f"{type(exc).__name__}: {exc}"
    check("F16 input_mismatches names the damaged area manifest",
          crashed is None and bool(errs) and "damaged" in " ".join(errs), crashed or errs)

    root = state_root("fb_f16b_", {"r1_x": dict(rec, sandbox="runs/r1_x")})
    (root / "runs" / "r1_x").mkdir()
    ctx = pp.Ctx(root)
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            ctx.load(need_cfg=False, allow_legacy_pristine=True)
        raised = None
    except SystemExit as exc:
        raised = exc.code
    check("F16 Ctx.load refuses a non-object area manifest",
          raised is not None and "damaged" in err.getvalue(), err.getvalue()[:160])

    root = state_root("fb_f35_", {"r1_x": {"id": "r1_x", "kind": "a2", "round": 1.5,
                                           "status": "done", "sandbox": "runs/r1_x"}})
    (root / "runs" / "r1_x").mkdir()
    ctx = pp.Ctx(root)
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            ctx.load(need_cfg=False, allow_legacy_pristine=True)
        raised = None
    except SystemExit as exc:
        raised = exc.code
    check("F35 Ctx.load refuses a non-integral round",
          raised is not None and "non-integral" in err.getvalue(), err.getvalue()[:160])


# ------------------------------------------------------------------ F18
def test_selfcheck_digest_fallback() -> None:
    print("\n== F18: a null inputs_manifest still uses the content-keyed fallback ==")
    import hashlib
    root = scratch("fb_f18_")
    sb = root / "runs" / "r1_wstruct1"
    (sb / "base").mkdir(parents=True)
    f = sb / "base" / "manuscript.md"
    f.write_text("inherited bytes\n", encoding="utf-8")
    (root / "state.json").write_text(json.dumps({
        "version": pp.STATE_VERSION,
        "runs": {"r1_wstruct1": {"id": "r1_wstruct1", "kind": "rewrite", "round": 1,
                           "status": "done", "sandbox": "runs/r1_wstruct1",
                           "inputs_manifest": None}},
        "rounds": {}, "pinned": [], "log": []}), encoding="utf-8")
    digests, keys = pp._sandbox_input_digests(sb, "r1_wstruct1")
    check("F18 the sandbox input file is exempted by digest",
          hashlib.sha256(f.read_bytes()).hexdigest() in digests and "manuscript.md" in keys,
          (len(digests), keys))


# ------------------------------------------------------------------ F20/F32/F33
def test_deletion_disposition_vocabulary() -> None:
    print("\n== F20/F32/F33: valid reasons pass; explicit loss is still refused ==")
    ok = [
        "OK — no values were removed from the duplicate",
        "OK — nothing was removed from the duplicate",
        "OK — the information appears in the Discussion",
        "OK — the value is in Results paragraph 3",
        "OK — the same data are shown in Fig. 3",
        "OK — covered by the new paragraph in the Discussion",
        "OK — the value was replaced in the Discussion",
        "OK — included in Results paragraph 3",
        "OK — not moved to Methods but merged into Results",
    ]
    bad = [
        "OK — duplicate; the value was lost, so it couldn't be retained",
        "OK — duplicate paragraph; its data were erased",
        "OK — same fact; the number was omitted",
        "OK — not a duplicate",
        # R02: the negated form of a presence/preservation claim.
        "OK — the information does not appear in the Discussion",
        "OK — the data were not shown in Fig. 3",
        "OK — the value appears in no table",
        "OK — the value is not covered by the new paragraph in the Discussion",
        "OK — the value was not replaced in the Discussion",
        # R03: a separated failure of an identity basis.
        "OK — failed to duplicate the value",
        "OK — unable to be identical to the original",
    ]
    for reason in ok:
        check(f"F32/F33 accepted: {reason}",
              pp._deletion_disposition_ok(reason, allow_nothing_removed=False))
    for reason in bad:
        check(f"F20 refused: {reason}",
              not pp._deletion_disposition_ok(reason, allow_nothing_removed=False))


# ------------------------------------------------------------------ F21
def test_repair_severity_gate() -> None:
    print("\n== F21: a count-preserving low->medium upgrade is a regression ==")
    before = {"format": {"rows": [{"rule": "FMT-A", "severity": "low"}]}}
    after = {"format": {"rows": [{"rule": "FMT-A", "severity": "medium"}]}}
    delta = pp.stage_evidence_delta(before, after)
    problems = pp.repair_regression_problems(delta)
    check("F21 the delta records per-tier counts",
          delta["format_rows"].get("severity_before") == {"low": 1}
          and delta["format_rows"].get("severity_after") == {"medium": 1}, delta)
    check("F21 the hard gate reports the medium-severity gain",
          any("medium" in p for p in problems), problems)


# ------------------------------------------------------------------ F22
def test_seed_pin_without_count() -> None:
    print("\n== F22: a SEED_PINS entry without `count` is not silently clean ==")
    pins = [{"columns": ["document", "caption", "words"],
             "rows": [["d", "FIG", 10]], "label": "M18"}]
    problems = pp.seeded_identity_problems([], pins)
    check("F22 the missing count becomes an identity-preview problem",
          bool(problems) and "count" in " ".join(problems), problems)


# ------------------------------------------------------------------ F30
def test_repair_after_sources_keep_code() -> None:
    print("\n== F30: the repair AFTER scan keeps the run's code/ source ==")
    root = scratch("fb_f30_")
    sb = root / "runs" / "r1_wstruct1"
    (sb / "code").mkdir(parents=True)
    (sb / "code" / "analysis.py").write_text("print(1)\n", encoding="utf-8")
    pkg = sb / "revised"
    pkg.mkdir()
    (pkg / "main.md").write_text("# main\n", encoding="utf-8")

    class FakeCtx:
        def sandbox_of(self, rec):
            return sb

    FakeCtx.root = root
    srcs = pp.stage_after_sources(
        {"id": "r1_wstruct1", "kind": "revise", "chain_stage": "revision_repair"},
        None, ctx=FakeCtx(), pkg_dir=pkg)
    check("F30 code/ is scanned with the code/ prefix",
          isinstance(srcs, list) and any(str(s[0]) == str(sb / "code") and s[1] == "code/"
                                         for s in srcs), srcs)
    check("F30 the repaired package remains the payload source",
          isinstance(srcs, list) and any(str(s[0]) == str(pkg) and s[1] == ""
                                         for s in srcs), srcs)


# ------------------------------------------------------------------ F34
def test_pkg4_oversize_gap() -> None:
    print("\n== F34: an unscanned oversized submitted text is a named gap ==")
    root = scratch("fb_f34_")
    (root / "main.md").write_text("The result is shown in Figure 9. " + "x " * 20,
                                  encoding="utf-8")
    (root / "Figure1.png").write_text("img", encoding="utf-8")
    old = pp.PACKAGE_TEXT_BYTES_LIMIT
    pp.PACKAGE_TEXT_BYTES_LIMIT = 10
    try:
        rows = pp.package_display_item_rows(root, areas=[])
    finally:
        pp.PACKAGE_TEXT_BYTES_LIMIT = old
    check("F34 the skipped file produces an advisory PKG-4 gap",
          bool(rows) and any(r.get("rule") == "PKG-4" and r.get("gap")
                             and r.get("file") == "main.md" for r in rows), rows)


# ------------------------------------------------------------------ F37
def test_supplementary_caption_regex() -> None:
    print("\n== F37: the documented Supplementary caption form is a caption ==")
    cases = {"Supplementary Figure 1 | x": True,
             "Supplementary Fig. 4: x": True,
             "Suppl. Fig. 2 — x": True,
             "Figure 1 | x": True,
             "Table S2 | x": True,
             "Table 3 shows the result.": False}
    for text, want in cases.items():
        got = bool(pp._TEMPLATE_CAPTION_RE.match(text))
        check(f"F37 {text!r} -> {want}", got is want)


# ------------------------------------------------------------------ F38
def test_coverage_examined_digit_bound() -> None:
    print("\n== F38: a 5000-digit examined value is a malformed row, not a crash ==")
    rows = [{"file": "reviewer.txt", "examined": "9" * 5000, "note": "checked the letter"}]
    try:
        errs = pp._coverage_problems(rows, ["reviewer.txt"], "feedback.json")
        crashed = None
    except Exception as exc:                                        # noqa: BLE001
        errs, crashed = None, f"{type(exc).__name__}: {exc}"
    check("F38 the postcheck reports the malformed examined value",
          crashed is None and any("examined" in e for e in errs or []), crashed or errs)


# ------------------------------------------------------------------ F41
def test_corrupt_media_member() -> None:
    print("\n== F41: a corrupt OOXML media member is recorded as truncated ==")
    tmp = scratch("fb_f41_")
    p = make_docx(tmp / "media.docx", {
        "word/document.xml": DOC,
        "word/media/image1.png": b"\x89PNG" + b"A" * 5000})
    corrupt_member(p, "word/media/image1.png")
    try:
        out = pp.embedded_media_digests(tmp, ["media.docx"])
        crashed = None
    except Exception as exc:                                        # noqa: BLE001
        out, crashed = None, f"{type(exc).__name__}: {exc}"
    check("F41 the corrupt media part is listed under .truncated",
          crashed is None and any("word/media/image1.png" in t for t in out.truncated),
          crashed or (dict(out), getattr(out, "truncated", None)))


def main() -> int:
    test_add_venue_help_default()
    test_retry_refuses_a_changed_guideline()
    test_corrupt_deflate_is_unreadable()
    test_pipeline_text_readers_degrade()
    test_bounded_part_read()
    test_pdf_and_policy_inputs()
    test_deleted_table_text()
    test_damaged_state_is_named()
    test_selfcheck_digest_fallback()
    test_deletion_disposition_vocabulary()
    test_repair_severity_gate()
    test_seed_pin_without_count()
    test_repair_after_sources_keep_code()
    test_pkg4_oversize_gap()
    test_supplementary_caption_regex()
    test_coverage_examined_digit_bound()
    test_corrupt_media_member()
    print(f"\n{'FAILED: ' + str(len(FAILS)) if FAILS else 'OK: all checks passed'}")
    for name in FAILS:
        print(f"  - {name}")
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
