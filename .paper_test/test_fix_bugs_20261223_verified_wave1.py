#!/usr/bin/env python3
"""Regression checks for the 2026-12-23 verified-findings fix-bugs wave 1.

Covers the re-validated candidates F01 F02 F03 F04 F05 F06 F10 F11 F12 F13
F14 F15 F16 F17 F18 F22 F23 F26 F27 F28 F29 F30 D01 D02 D04. F04's
insertion-before-anchor repair-plan case was re-confirmed by verify-fixes R01.

Run:  python3 .paper_test/test_fix_bugs_20261223_verified_wave1.py
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
TMPDIRS = []
FAILS = []


def scratch(prefix: str) -> Path:
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def load(name: str, path: Path):
    sys.path.insert(0, str(Path(path).resolve().parent))
    try:
        spec = importlib.util.spec_from_file_location(name, str(path))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.pop(0)


PP = load("fb1223_pp", WS / "paper_refine_pipeline.py")
FMT = load("fb1223_fmt", WS / "paper_docx_format.py")
SCRIPTS = WS / "paper-skills" / "paper-review" / "scripts"
EC = load("fb1223_ec", SCRIPTS / "extract_citations.py")
EN = load("fb1223_en", SCRIPTS / "extract_numbers.py")
EA = load("fb1223_ea", SCRIPTS / "extract_acronyms.py")
EO = load("fb1223_eo", SCRIPTS / "extract_occurrences.py")
EV = load("fb1223_ev", SCRIPTS / "enumerate_conventions.py")


# ---------------------------------------------------------------- F01/F02
def test_ledger_vocabulary():
    print("\n== F01/F02: integration ledger and discovery reconciliation vocabulary ==")
    tmp = scratch("fb1223_f01_")
    (tmp / "DIFF_LEDGER.md").write_text(
        "| donor | artifact | size | finding effect | verdict | revalidated |\n"
        "|---|---|---|---|---|---|\n"
        "| X-901 | integrated/main.docx | small | none | dropped -- not in force | "
        "confirmed |\n", encoding="utf-8")
    rep = PP.integration_ledger_report(tmp, [], False)
    check("F01 the prompt's `dropped -- not in force` verdict is accepted",
          not rep["invalid_verdict"] and not rep["missing_verdict"], str(rep))
    (tmp / "DIFF_LEDGER.md").write_text(
        "| donor | artifact | size | finding effect | verdict | revalidated |\n"
        "|---|---|---|---|---|---|\n"
        "| a2 | integrated/main.docx | small | none | delete | confirmed |\n",
        encoding="utf-8")
    rep = PP.integration_ledger_report(tmp, [], False)
    check("F01 an unknown verdict is still invalid",
          rep["invalid_verdict"] == ["a2: verdict=delete"], str(rep["invalid_verdict"]))

    real_ledger = (
        "| file | donor | location | size | donor says | self says | verdict | revalidated "
        "| why | effect | artifact | finding effect |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|---|\n"
        "| f | a2 | x | small | a | b | port | confirmed | y | none | "
        "integrated/work/diffs/small_X-001.txt | preserves X-001 |\n")
    check("F02 a real integration row with verdict=port / preserves X-001 reconciles the id",
          PP.discovery_ledger_missing(real_ledger, ["X-001"]) == [],
          str(PP.discovery_ledger_missing(real_ledger, ["X-001"])))
    with_summary = real_ledger + "\n| id | disposition | evidence |\n|---|---|---|\n| X-002 | ported | overview |\n"
    check("F02 a disconnected summary table row does not reconcile an id",
          PP.discovery_ledger_missing(with_summary, ["X-002"]) == ["X-002"],
          str(PP.discovery_ledger_missing(with_summary, ["X-002"])))
    check("F02 the lowercase keep-self/ignore-cosmetic/synthesize tokens reconcile",
          PP.discovery_ledger_missing(
              "| X-001 | keep-self | note |\n| X-002 | synthesize | note |\n"
              "| X-003 | ignore-cosmetic | note |\n", ["X-001", "X-002", "X-003"]) == [])


# ---------------------------------------------------------------- F03/F26
def test_seed_identity():
    print("\n== F03/F26: seeded identities tolerate token rename and row renumbering ==")
    pin = {"columns": ["document", "caption", "words"], "count": 1, "label": "M18",
           "rows": [[PP._seed_cell("main-0xaaaaaaaaaaaa.docx"), "cap", "5"]]}
    blocks = [{"header": ["document", "caption", "words"],
               "rows": [{"document": "main-0xbbbbbbbbbbbb.docx", "caption": "cap",
                         "words": "5"}]}]
    check("F03 a legitimate token rename does not report seeded rows missing",
          PP.seeded_identity_problems(blocks, [pin]) == [],
          str(PP.seeded_identity_problems(blocks, [pin])))
    check("F03 a different document base is still missing",
          bool(PP.seeded_identity_problems(
              [{"header": ["document", "caption", "words"],
                "rows": [{"document": "other-0xbbbbbbbbbbbb.docx", "caption": "cap",
                          "words": "5"}]}], [pin])))
    built = PP._seed_pin("artifacts/M18_caption_words.md", ["document", "caption", "words"],
                          [{"document": "main-0xaaaaaaaaaaaa.docx", "caption": "cap",
                            "words": 5}], "M18")
    check("F03 the pin itself stores the token-stripped document identity",
          "0xaaaaaaaaaaaa" not in str(built["rows"]).lower(), str(built["rows"]))

    row = {"#": "1", "document": "main-0xbbbbbbbbbbbb.docx", "kind": "number",
           "number": "5", "unit": "mg", "sentence": "s", "candidate producer": "table"}
    renum = dict(row, **{"#": "2"})
    prod = dict(row, **{"candidate producer": "other"})
    token = dict(row, document="main-0xcccccccccccc.docx")
    check("F26 the presentation `#` is not part of the M30 row identity",
          PP._m30_row_key(row) == PP._m30_row_key(renum))
    check("F26 the candidate producer is not part of the M30 row identity",
          PP._m30_row_key(row) == PP._m30_row_key(prod))
    check("F26 the M30 row identity folds a document token",
          PP._m30_row_key(row) == PP._m30_row_key(token))
    evpins = PP._ev_seeded_pins({"hierarchy": {"rows": [row]}})
    m30 = (evpins.get("artifacts/M30_hierarchy_reconciliation.md") or [])
    pin_rows = [r for p in m30 if p.get("label") == "A. written values with candidate producers"
                for r in p.get("rows") or []]
    check("F26 the M30 seed pin and live row key agree",
          bool(pin_rows) and tuple(pin_rows[0]) == PP._m30_row_key(row),
          f"{pin_rows[:1]} vs {PP._m30_row_key(row)}")


# ---------------------------------------------------------------- F05
def test_sync_code_frozen_at():
    print("\n== F05: sync-code records a freeze timestamp ==")
    tmp = scratch("fb1223_f05_")
    src, root = tmp / "src", tmp / "root"
    src.mkdir(); root.mkdir()
    (root / "state.json").write_text("{}", encoding="utf-8")
    for name in PP.PIPELINE_MODULE_FILES:
        (src / name).write_text("x\n", encoding="utf-8")
    for name in (PP.PIPELINE_ASSET_DIRS + PP.PIPELINE_VENUE_ASSET_DIRS
                 + PP.PIPELINE_SKILL_ASSET_DIRS):
        (src / name).mkdir(parents=True, exist_ok=True)
        (src / name / "main.txt").write_text(name + "\n", encoding="utf-8")
    instances = []

    class FakeCtx:
        def __init__(self, root, **kw):
            self.root = Path(root)
            self.state = {"pipeline": {"frozen_at": "2020-01-01T00:00:00Z"}}
            self.cfg = {}
            instances.append(self)

        def load(self, **kw):
            pass

        def save_state(self):
            pass

        @contextlib.contextmanager
        def lock(self, what):
            yield

    def fake_copy(srcbase, rootbase, names=()):
        for name in names:
            shutil.copytree(Path(srcbase) / name, Path(rootbase) / name,
                            dirs_exist_ok=True)
        return list(names)

    saved = {k: getattr(PP, k) for k in
             ("__file__", "Ctx", "_missing_bundle_assets", "copy_asset_dirs",
              "_root_lock_holder")}
    PP.__file__ = str(src / "paper_refine_pipeline.py")
    PP.Ctx = FakeCtx
    PP._missing_bundle_assets = lambda s: []
    PP.copy_asset_dirs = fake_copy
    PP._root_lock_holder = lambda r: None
    try:
        PP.cmd_sync_code(__import__("types").SimpleNamespace(root=str(root), strict_venue=False))
    finally:
        for k, v in saved.items():
            setattr(PP, k, v)
    st = instances[-1].state.get("pipeline") or {}
    check("F05 sync-code records frozen_at and keeps synced_at",
          bool(st.get("frozen_at")) and st.get("frozen_at") != "2020-01-01T00:00:00Z"
          and bool(st.get("synced_at")), str({k: st.get(k) for k in ("frozen_at", "synced_at")}))


# ---------------------------------------------------------------- F06
def test_venue_fallback_parity():
    print("\n== F06: embedded Nature Biotechnology fallback mirrors the shipped JSON ==")
    shipped = json.loads((WS / "venue_profiles" / "nature-biotechnology.json")
                         .read_text(encoding="utf-8"))
    check("F06 the embedded default profile equals the shipped JSON field-for-field",
          PP._DEFAULT_VENUE_PROFILE == shipped,
          str(sorted(set(shipped) - set(PP._DEFAULT_VENUE_PROFILE))))
    check("F06 the embedded fallback carries counting, limits, captions, tables, sources",
          all(k in PP._DEFAULT_VENUE_PROFILE for k in
              ("counting", "length_limits", "captions", "tables", "sources"))
          and len(PP._DEFAULT_VENUE_PROFILE.get("article_types") or []) ==
          len(shipped["article_types"]),
          str(len(PP._DEFAULT_VENUE_PROFILE.get("article_types") or [])))
    check("F06 the fallback counting convention excludes abstract/Methods/references/legends",
          set(["abstract", "methods", "references", "figure-legends"])
          <= set((PP._DEFAULT_VENUE_PROFILE.get("counting") or {})
                 .get("main_text", {}).get("excludes") or []))


# ---------------------------------------------------------------- F10
def _make_pdf(path: Path, text: str) -> None:
    content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content
        + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offs = []
    for i, obj in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offs:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    path.write_bytes(bytes(out))


def test_pdf_validation():
    print("\n== F10: a shipped derived PDF with unresolved references fails validation ==")
    if not shutil.which("pdftotext"):
        print("[skip] pdftotext is not available")
        return
    tmp = scratch("fb1223_f10_")
    pkg = tmp / "pkg"
    pkg.mkdir()
    (pkg / "main.tex").write_text(
        "\\documentclass{article}\\begin{document}\\ref{s}\\end{document}\n",
        encoding="utf-8")
    _make_pdf(pkg / "main.pdf", "See Section ??")
    rep = FMT.validate_paths([pkg])
    pdf_rows = [r for r in rep["results"] if r["kind"] == "pdf"]
    check("F10 validate_paths now includes the derived PDF",
          len(pdf_rows) == 1, str([r["kind"] for r in rep["results"]]))
    check("F10 the unresolved `??` reference markers fail validation",
          rep["ok"] is False and any("unresolved reference" in str(e)
                                     for r in pdf_rows for e in r.get("errors") or []),
          str(pdf_rows)[:300])
    _make_pdf(pkg / "main.pdf", "See Section 1")
    rep2 = FMT.validate_paths([pkg])
    check("F10 a clean derived PDF passes",
          rep2["ok"] is True and rep2["failed"] == 0, str(rep2)[:300])
    # Stage package validation surfaces the same failure.
    _make_pdf(pkg / "main.pdf", "See Section ??")
    empty = tmp / "empty"
    empty.mkdir()
    errs, warns = [], []
    PP._validate_stage_package(None, {}, pkg, empty, errs, warns)
    check("F10 stage package validation fails a broken shipped PDF",
          any("PDF is broken" in e for e in errs), str(errs)[:300])


# ---------------------------------------------------------------- F11
def test_tracking_revision_repair():
    print("\n== F11: repaired candidates are tracked and stale inherited copies are dropped ==")
    check("F11 revision_repair is a tracking stage kind",
          "revision_repair" in PP.TRACKING_STAGE_KINDS,
          str(PP.TRACKING_STAGE_KINDS))
    tmp = scratch("fb1223_f11_")
    pkg = tmp / "revised"
    (pkg / "sub").mkdir(parents=True)
    (pkg / "main.docx").write_text("doc", encoding="utf-8")
    (pkg / "main.tracking-a1.docx").write_text("stale", encoding="utf-8")
    (pkg / "main.logging-original.tex").write_text("stale", encoding="utf-8")
    (pkg / "sub" / "supp.tracking-original.pdf").write_text("stale", encoding="utf-8")
    removed = PP.drop_inherited_tracking_copies(pkg)
    check("F11 inherited tracking auxiliaries are removed before retokenizing",
          len(removed) == 3 and (pkg / "main.docx").is_file()
          and not list(pkg.rglob("*.tracking-*"))
          and not list(pkg.rglob("*.logging-*")), str(removed))

    from types import SimpleNamespace
    seen = []

    def fake_track(ctx, **kw):
        seen.extend(kw.get("versions") or [])
        return {"versions": [{"round": 1, "version": "a2r", "comparisons": [],
                              "skipped": [], "status": "no trackable document pairs"}]}
    orig = PP.run_difference_tracking
    PP.run_difference_tracking = fake_track
    try:
        ctx = SimpleNamespace(root=tmp, stage_tracking=True)
        rec = {"id": "r1_a2r_repair", "kind": "revision_repair", "round": 1,
               "produces": "a2r"}
        note = PP.track_after_stage(ctx, rec, quiet=True)
    finally:
        PP.run_difference_tracking = orig
    check("F11 track_after_stage tracks the repaired version a2r",
          seen == ["a2r"] and note == "", f"seen={seen} note={note!r}")


# ---------------------------------------------------------------- F12/F13/F29
def test_review_extractor_parity():
    print("\n== F12/F13/F29: review extractor reference/LaTeX/section parity ==")
    lines = ["References",
             "de la Cruz, A. (2019). Something important in the study. bioRxiv.",
             "Smith, J. (2020). A title. Nature."]
    for label, mod in (("citations", EC), ("numbers", EN), ("acronyms", EA),
                       ("occurrences", EO)):
        reg = mod.find_reference_region(lines)
        check(f"F12 {label}: a lowercase nobiliary entry does not end the reference list",
              reg is not None and reg[0] == 1 and reg[1] == 3, str(reg))
        check(f"F12 {label}: looks_like_reference_entry recognises the nobiliary entry",
              bool(mod.looks_like_reference_entry(
                  "van der Waals, J. (2020). Title. Nature.")))
    s1 = "a \\verb|%notcomment| b %comment"
    s2 = "\\begin{verbatim}\nA 12 mg sample.\n"
    folded = "% \\begin{verbatim}\n\\cite{real}\n"
    one_line = r"before \begin{verbatim}secret\end{verbatim}\cite{after}"
    expected = {
        "inline": ("a  b ", "\n\n"),
    }
    for label, mod in (("citations", EC), ("numbers", EN), ("acronyms", EA),
                       ("occurrences", EO), ("conventions", EV)):
        fn = getattr(mod, "latex_source_text", None) or getattr(mod, "blank_tex_verbatim")
        check(f"F13 {label}: inline \\verb and comment stripping match",
              fn(s1) == expected["inline"][0], repr(fn(s1)))
        check(f"F13 {label}: unclosed verbatim body is blanked like citations",
              fn(s2) == expected["inline"][1], repr(fn(s2)))
        check(f"F13 {label}: a commented-out verbatim fence does not hide real text",
              "\\cite{real}" in fn(folded) and "%" not in fn(folded), repr(fn(folded)))
        check(f"F13 {label}: one-line verbatim closes on the same line",
              "\\cite{after}" in fn(one_line), repr(fn(one_line)))
    for heading in ("Acknowledgements", "Author contributions", "Competing interests",
                    "Data availability", "Funding", "Ethics statement"):
        check(f"F29 numbers.section_label({heading!r}) matches acronyms",
              EN.section_label(heading) == EA.section_label(heading)
              and EN.section_label(heading) is not None,
              f"{EN.section_label(heading)!r} vs {EA.section_label(heading)!r}")


# ---------------------------------------------------------------- F14
def test_latexmkrc_refused():
    print("\n== F14: package latexmkrc is never executed ==")
    if not shutil.which("latexmk"):
        print("[skip] latexmk is not on PATH")
        return
    tmp = scratch("fb1223_f14_")
    pkg = tmp / "pkg"
    pkg.mkdir()
    marker = tmp / "marker.txt"
    (pkg / "main.tex").write_text(
        "\\documentclass{article}\\begin{document}Hi\\end{document}\n",
        encoding="utf-8")
    (pkg / "latexmkrc").write_text(
        f'open(my $fh, ">", "{marker}"); print $fh "executed"; close $fh;\n',
        encoding="utf-8")
    res = FMT.validate_latex(pkg / "main.tex", timeout=90)
    check("F14 validate_latex compiles but does not run latexmkrc",
          res.get("ok") is True and not marker.exists(), str(res))
    out = tmp / "out.pdf"
    res2 = PP.compile_latex_pdf(pkg, "main.tex", out, timeout=90)
    check("F14 compile_latex_pdf does not run latexmkrc",
          res2.get("ok") is True and not marker.exists(), str(res2)[:200])


# ---------------------------------------------------------------- F15
def test_backslash_replacement():
    print("\n== F15: dynamic replacement text keeps backslashes literal ==")
    tmpl = "<w:r><w:t>1. Smith</w:t></w:r>"
    for text in ("Smith \\alpha 2020", "C:\\Users\\x", "A \\1 B"):
        out = FMT._zotero_result_run(tmpl, text)
        escaped = text.replace("\\", "\\\\") if False else None
        check(f"F15 backslashes survive in {text!r}",
              ("\\alpha" in out if "alpha" in text else
               ("C:\\Users\\x" in out if "Users" in text else "A \\1 B" in out)),
              repr(out))


# ---------------------------------------------------------------- F16/F17/F18
def test_reset_stale_resume():
    print("\n== F16/F17/F18: attempt lifetime, stale clearing and session display ==")
    rec = {"attempts_done": 3, "attempts": 3, "stage_attempts": 1, "scoped_repairs": 1}
    PP.reset_run_record(rec)
    check("F16 reset keeps the lifetime stage_attempts and clears attempts",
          rec.get("stage_attempts") == 1 and rec.get("attempts") == 0,
          str({k: rec.get(k) for k in ("attempts", "stage_attempts", "scoped_repairs")}))
    # F17: rebuild_sandbox clears stale_reason.
    tmp = scratch("fb1223_f17_")
    from types import SimpleNamespace
    ctx = SimpleNamespace(root=tmp, sandbox_of=lambda rec: tmp / "runs" / rec["id"])
    old_unmet = PP.unmet_deps
    old_handlers = dict(PP.REBUILD_HANDLERS)
    PP.unmet_deps = lambda c, r: []
    PP.REBUILD_HANDLERS["fb1223_dummy"] = lambda c, r: None
    r2 = {"id": "r1_dummy", "kind": "fb1223_dummy", "round": 1,
          "status": "pending", "stale_reason": "upstream changed", "last_error": "stale"}
    try:
        PP.rebuild_sandbox(ctx, r2)
    finally:
        PP.unmet_deps = old_unmet
        PP.REBUILD_HANDLERS.clear()
        PP.REBUILD_HANDLERS.update(old_handlers)
    check("F17 rebuilding a sandbox clears the obsolete stale_reason",
          "stale_reason" not in r2 and r2.get("last_error") is None, str(r2))
    key = "session-1b99c7b5-dc75-4a63-a965-70a8c46c7cfd"
    line = PP._resume_mode_line({"reason": "why", "mode": "cli"}, key)
    check("F18 the resume console line shows the unique id, not `session-`",
          "session- —" not in line and "1b99c7b5" in line, line)
    check("F18 _short_session_id strips the constant prefix",
          PP._short_session_id(key) == "1b99c7b5"
          and PP._short_session_id("01a0c963-79ce") == "01a0c963")


# ---------------------------------------------------------------- F22
def test_repaired_candidate_gate():
    print("\n== F22: unresolved verification rows keep the repaired candidate out of the field ==")

    class FakeCtx:
        def __init__(self, verify):
            self.cfg = {"rewrites": [0], "revises": [1], "rounds": 1,
                        "integrators": [0], "judges": [1]}
            self.state = {"pinned": []}
            self.runs = {
                PP.rid_revision_repair(1, 1): {"id": PP.rid_revision_repair(1, 1),
                                               "status": "done"},
                PP.rid_repair_verify(1, 1): verify,
            }

        def round_get(self, r):
            return {"plan": {"rewrites": 0, "revises": 1, "integrators": 0}}

        def round_rec(self, r):
            return {"plan": {"rewrites": 0, "revises": 1, "integrators": 0}}

        def run(self, rid):
            return self.runs.get(rid)

    bad = FakeCtx({"id": PP.rid_repair_verify(1, 1), "status": "done",
                   "repair_verify": {"status": "done", "rows": 4, "blocked": 0,
                                     "warnings": ["RP-010 unresolved"]}})
    check("F22 a repaired candidate with unresolved verification rows is not admitted",
          PP.round_repaired_ids_run(bad, 1) == [], str(PP.round_repaired_ids_run(bad, 1)))
    good = FakeCtx({"id": PP.rid_repair_verify(1, 1), "status": "done",
                    "repair_verify": {"status": "done", "rows": 0, "blocked": 0,
                                      "warnings": []}})
    check("F22 a verified repaired candidate is admitted",
          PP.round_repaired_ids_run(good, 1) == ["a2r"],
          str(PP.round_repaired_ids_run(good, 1)))
    legacy = FakeCtx({"status": "done"})
    check("F22 a legacy verify record without the block still admits",
          PP.round_repaired_ids_run(legacy, 1) == ["a2r"],
          str(PP.round_repaired_ids_run(legacy, 1)))


# ---------------------------------------------------------------- F23
def test_manual_items_reconcile():
    print("\n== F23: reported manual_items is checked against the classified table ==")
    tmp = scratch("fb1223_f23_")
    table = ("| TODO item ID | importance | author action | description |\n"
             "|---|---|---|---|\n"
             "| T-001 | minor | MANUALLY DO/DO_NOT correct with LLMs-recommended "
             "corrections provided | one |\n"
             "| T-002 | major | MANUALLY DO/DO_NOT correct without any LLMs-recommended "
             "corrections | two |\n")
    (tmp / "README-AUTHOR-TO-COMPLETE.md").write_text(table, encoding="utf-8")
    (tmp / "revision_report.json").write_text(json.dumps({"manual_items": 3}),
                                              encoding="utf-8")
    warns = PP.manual_items_reconcile_warnings(tmp, {"manual_items": 1})
    check("F23 marker and revision_report mismatches are both reported",
          len(warns) == 2 and any("summary.manual_items=1" in w for w in warns)
          and any("revision_report.json manual_items=3" in w for w in warns), str(warns))
    (tmp / "revision_report.json").write_text(json.dumps({"manual_items": 2}),
                                              encoding="utf-8")
    check("F23 matching counts produce no warning",
          PP.manual_items_reconcile_warnings(tmp, {"manual_items": 2}) == [])


# ---------------------------------------------------------------- F27
def test_merge_artifacts_shape():
    print("\n== F27: merge_review_parts reports a malformed artifacts member ==")
    root = scratch("fb1223_f27_")
    for rid, art in (("r1_guided_review", ["oops"]), ("r1_guided_review_b", {})):
        sb = root / "runs" / rid / "guided_review"
        sb.mkdir(parents=True)
        (sb / "findings.json").write_text(
            json.dumps({"findings": [], "coverage": [], "artifacts": art}),
            encoding="utf-8")

    class Ctx:
        def sandbox_of(self, rec):
            return root / rec["sandbox"]

        def run(self, rid):
            return {"sandbox": "runs/" + rid}

    try:
        PP.merge_review_parts(Ctx(), {"id": "r1_guided_review_b", "round": 1,
                                      "sandbox": "runs/r1_guided_review_b"})
        msg = ""
    except Exception as e:                                        # noqa: BLE001
        msg = f"{type(e).__name__}: {e}"
    check("F27 malformed artifacts raises the named ValueError",
          msg.startswith("ValueError:") and "non-object `artifacts`" in msg, msg)


# ---------------------------------------------------------------- F28
def test_setup_feedback_detection():
    print("\n== F28: setup preflight does not classify an author's response as feedback ==")
    src = scratch("fb1223_f28_")
    (src / "raw-data").mkdir()
    (src / "raw-data" / "response-to-reviewers.docx").write_text("x", encoding="utf-8")
    (src / "raw-data" / "reviewer_comments.pdf").write_text("x", encoding="utf-8")
    (src / "human-review-feedback" / "original_submission").mkdir(parents=True)
    (src / "human-review-feedback" / "original_submission" /
     "decision_letter.docx").write_text("x", encoding="utf-8")
    (src / "llm-review-feedback").mkdir()
    (src / "llm-review-feedback" / "reviewer_report.md").write_text("x", encoding="utf-8")
    files = [p for p in src.rglob("*") if p.is_file()]
    hits = sorted(p.name for p in files
                  if PP.setup_feedback_candidate(p, src))
    check("F28 only the journal's reviewer report is auto-detected",
          hits == ["reviewer_comments.pdf"], str(hits))


# ---------------------------------------------------------------- F30
def test_table_row_detection():
    print("\n== F30: unoutered GFM rows with escaped pipes stay table rows ==")
    sample = ["col a | col b", "--- | ---",
              "alpha one \\| two | beta value",
              "gamma one \\| two | delta value"]
    ctx = [FMT._table_row_context(sample, i) for i in range(len(sample))]
    check("F30 every row of the unoutered table is recognized, including beyond the delimiter",
          ctx == [True, True, True, True], str(ctx))
    check("F30 a single-word unoutered row with an escaped pipe is table-like",
          FMT._table_row_like("alpha\\|beta | gamma") is True)


# ---------------------------------------------------------------- F04 (R01)
def test_repair_plan_insert_before_anchor():
    print("\n== F04 (R01): insertion-before-anchor plan row binds the inserted prefix ==")
    wrong = '{ "id": "X-917",'
    correct = ('{ "id": "X-916", "status": "carried (manual)", '
               '"verdict": "keep-self", "revalidated": "confirmed", '
               '"evidence": "DIFF_LEDGER row X-916; artifact work/diffs/X_916.md", '
               '"finding_effect": "none" }, { "id": "X-917",')
    pre_n = ('a "finding_effect": "none" }, { "id": "X-917", '
             '"status": "carried (manual)" }')
    cur_n = pre_n.replace(wrong, correct)
    ops = PP._repair_diff_opcodes(pre_n, cur_n)
    spans = PP._repair_plan_pair_spans(pre_n, cur_n, ops, wrong, correct)
    check("F04 inserted X-916 before the X-917 anchor yields a changed span",
          bool(spans), str(spans))
    tmp = scratch("fb1223_f04_")
    pre, cur = tmp / "pre", tmp / "cur"
    pre.mkdir()
    cur.mkdir()
    (pre / "a.txt").write_text(pre_n + "\n", encoding="utf-8")
    (cur / "a.txt").write_text(cur_n + "\n", encoding="utf-8")
    problem = PP._repair_plan_pairs_cover(pre, cur, "a.txt",
                                          [(wrong, correct, "")])
    check("F04 _repair_plan_pairs_cover accepts the insertion-before-anchor row",
          problem is None, str(problem))
    # R01 guard: an unrelated insert must still not discharge a row whose
    # `correct` is only an unchanged substring of `wrong`.
    for pre_bad, cur_bad, wrong_bad, correct_bad in [
            ("the old value", "the old value NEW", "the old value", "old value"),
            ("A B", "A X B", "A B", "B")]:
        ops_bad = PP._repair_diff_opcodes(pre_bad, cur_bad)
        spans_bad = PP._repair_plan_pair_spans(
            pre_bad, cur_bad, ops_bad, wrong_bad, correct_bad)
        check("F04/R01 an unrealized insertion plan row still yields no span",
              not spans_bad, f"{pre_bad!r} -> {cur_bad!r}: {spans_bad}")


# ---------------------------------------------------------------- D01/D02/D04
def test_policy_docs():
    print("\n== D01/D02/D04: documentation states one contract ==")
    skill = (WS / "paper-skills" / "paper-review" / "SKILL.md").read_text(encoding="utf-8")
    prompt = (WS / "paper-skills" / "prompts" / "identify_issues.prompt.md").read_text(
        encoding="utf-8")
    check("D01 the skill/prompt minimum Python matches the 3.9+ READMEs",
          "Python 3.8+" not in skill and "Python 3.8+" not in prompt
          and "Python 3.9+" in skill and "Python 3.9+" in prompt)
    vreadme = (WS / "venue_profiles" / "README.md").read_text(encoding="utf-8")
    check("D02 the venue profile README no longer claims a default exclude list",
          "the default leaves the abstract, Methods, references and figure legends out"
          not in vreadme and "counts every section" in vreadme)
    roles = (WS / "docs" / "agent-policy" / "roles-and-audits.md").read_text(
        encoding="utf-8")
    flat = " ".join(roles.split())
    check("D04 the policy says the response-audit/repair chain is opt-in/off by default",
          "The mandatory response-audit/response-repair chain" not in flat
          and "owns the mandatory response repair" not in flat
          and "opt-in response-audit/response-repair chain" in flat
          and "OFF by default" in flat)


def main() -> int:
    try:
        test_ledger_vocabulary()
        test_seed_identity()
        test_sync_code_frozen_at()
        test_venue_fallback_parity()
        test_pdf_validation()
        test_tracking_revision_repair()
        test_review_extractor_parity()
        test_latexmkrc_refused()
        test_backslash_replacement()
        test_reset_stale_resume()
        test_repaired_candidate_gate()
        test_manual_items_reconcile()
        test_merge_artifacts_shape()
        test_setup_feedback_detection()
        test_table_row_detection()
        test_repair_plan_insert_before_anchor()
        test_policy_docs()
    finally:
        for d in TMPDIRS:
            shutil.rmtree(d, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} CHECK(S) FAILED: " + ", ".join(FAILS))
        return 1
    print("\nALL FIX-BUGS 2026-12-23 VERIFIED WAVE 1 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
