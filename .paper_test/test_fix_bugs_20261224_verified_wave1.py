#!/usr/bin/env python3
"""Regression checks for the 2026-12-24 verified-findings fix-bugs wave 1.

Covers the 29 true positives kept by both verify-findings passes:
F02 F05 F06 F08 F09 F11 F12 F13 F14 F16 F17 F18 F19 F20 F21 F23 F26
F28 F29 F30 F31 F32 F33 F35 F38 F39 F42 F46 F47, plus the focused
suite additions for F02-F10 F18-F23 F36-F38 F49/F50 and F42-F47/F51.

Run:  python3 .paper_test/test_fix_bugs_20261224_verified_wave1.py
"""
from __future__ import annotations

import contextlib
import gc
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
import warnings
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(WS / "agent-common"))
sys.path.insert(0, str(WS))
sys.path.insert(0, str(WS / "paper-skills" / "paper-review" / "scripts"))

import manuscript_words  # noqa: E402
import count_words as cw  # noqa: E402


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("fixbugs_20261224_pp", WS / "paper_refine_pipeline.py")

FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix="fb1224_"):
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


def table(rows):
    return ("| TODO item ID | importance | author action | description |\n"
            "|---|---|---|---|\n" + rows)


def write_min_docx(path: Path, paragraphs):
    path.parent.mkdir(parents=True, exist_ok=True)
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    body = "".join(
        '<w:p><w:r><w:t xml:space="preserve">' +
        p.replace("&", "&amp;").replace("<", "&lt;") + "</w:t></w:r></w:p>"
        for p in paragraphs)
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
          'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.'
          'openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
            'relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            '</Relationships>')
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           f'<w:document {ns}><w:body>' + body + '</w:body></w:document>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", doc)


def cleanup():
    for d in TMPDIRS:
        for p in sorted(d.rglob("*"), reverse=True):
            try:
                if p.is_file() or p.is_symlink():
                    os.chmod(p, 0o600)
                elif p.is_dir():
                    os.chmod(p, 0o700)
            except OSError:
                pass
        try:
            os.chmod(d, 0o700)
        except OSError:
            pass
        shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------- F02
def test_f02_unwritable_state_dir_uses_writable_key_location():
    print("\n== F02: a read-only state dir does not make the receipt key process-local ==")
    tmp = scratch("fb_f02_")
    root = tmp / "root"
    write(root / "state.json", "{}")
    (root / "non-revised").mkdir(parents=True)
    anchor = root / "runs" / "w"
    anchor.mkdir(parents=True)
    state_dir = tmp / "xdg" / "paper-refine" / "write-receipt-keys"
    state_dir.mkdir(parents=True)
    os.chmod(state_dir, 0o500)
    home = tmp / "home"
    home.mkdir()
    os.chmod(home, 0o500)
    tdir = tmp / "tmp"
    tdir.mkdir()
    env = dict(os.environ)
    env.update({"XDG_STATE_HOME": str(tmp / "xdg"), "HOME": str(home),
                "TMPDIR": str(tdir), "PYTHONDONTWRITEBYTECODE": "1"})
    code = (
        "import importlib.util,sys\n"
        "sys.path.insert(0, %r)\n"
        "sys.path.insert(0, %r)\n"
        "spec=importlib.util.spec_from_file_location('pp', %r)\n"
        "pp=importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(pp)\n"
        "a=pp.Path(%r)\n"
        "p=pp._write_receipt_key_path(a)\n"
        "k=pp._write_receipt_key(a)\n"
        "print(str(p) if p else '')\n"
        "print(k.hex())\n"
        "print(k == pp._WRITE_RECEIPT_KEY)\n"
    ) % (str(WS / "agent-common"), str(WS), str(WS / "paper_refine_pipeline.py"),
         str(anchor))
    runs = []
    for _ in range(2):
        proc = subprocess.run([sys.executable, "-c", code], env=env,
                              capture_output=True, text=True, timeout=120)
        runs.append(proc.stdout.strip().splitlines() if proc.returncode == 0 else [])
    try:
        ok = (len(runs[0]) == 3 and len(runs[1]) == 3
              and runs[0][0] == runs[1][0] and runs[0][0] != ""
              and runs[0][1] == runs[1][1]
              and runs[0][2] == "False" and runs[1][2] == "False")
        check("F02 cross-process receipt key is persistent in the writable fallback", ok,
              str(runs))
    finally:
        os.chmod(state_dir, 0o700)
        os.chmod(home, 0o700)


# ---------------------------------------------------------------- F05
def test_f05_tex_parsers_agree_on_comment_verbatim_endinput():
    print("\n== F05: count_words / pipeline M19 / shared parser agree on TeX source ==")
    cases = {
        "comment env": ("\\section{Results}\nreal words here.\n"
                        "\\begin{comment}\nthis comment body must not count\n"
                        "\\end{comment}\nafter text.\n"),
        "endinput": ("\\section{Results}\nreal words here.\n"
                     "\\endinput\nafter endinput must not count.\n"),
        "inline verb percent": ("\\section{Results}\nBefore \\verb|50%| after text.\n"),
    }
    for label, text in cases.items():
        clines = cw.tex_lines(text)[0]
        plines = pp._tex_length_scan(text)[0]
        shared = manuscript_words.latex_source_text(text)
        cflat = " ".join(clines)
        pflat = " ".join(plines)
        check(f"F05 {label}: count_words excludes non-source text",
              "must not count" not in cflat and "|50" not in cflat, cflat)
        check(f"F05 {label}: pipeline M19 excludes non-source text",
              "must not count" not in pflat and "|50" not in pflat, pflat)
        check(f"F05 {label}: both TeX surfaces agree",
              clines == plines, f"count_words={clines} pipeline={plines}")
        if label == "endinput":
            check("F05 shared parser blanks \\endinput trailing text",
                  "must not count" not in shared, shared)


# ---------------------------------------------------------------- F06
def test_f06_revision_token_standalone_fallback_has_readme_to_complete():
    print("\n== F06: standalone revision_token fallback recognises README-AUTHOR-TO-COMPLETE ==")
    tmp = scratch("fb_f06_")
    src = WS / "paper-skills/paper-revise/scripts/revision_token.py"
    # Copy to a 4-level-deep place with no shared paper_pipeline_parts sibling.
    standalone = tmp / "a" / "b" / "c" / "revision_token.py"
    standalone.parent.mkdir(parents=True)
    shutil.copyfile(src, standalone)
    mod = _load("fb_f06_revision_token", standalone)
    for name in ("README-AUTHOR-TO-COMPLETE.md", "README-AUTHOR-TO-COMPLETE-v2.md"):
        check(f"F06 fallback classifies {name} as bookkeeping",
              bool(mod.BOOKKEEPING_NAME_RE.match(name)),
              repr(mod.BOOKKEEPING_NAME_RE.pattern[:120]))


# ---------------------------------------------------------------- F08
def test_f08_seven_hex_attachment_names_keep_identity():
    print("\n== F08: seven-hex attachment names are ordinary filename text ==")
    check("F08 fig-1234567.png identity is not folded",
          pp._seed_document_identity("fig-1234567.png") == "fig-1234567.png",
          pp._seed_document_identity("fig-1234567.png"))
    check("F08 a current content token is still folded",
          pp._seed_document_identity("fig-0x1234567890ab.png") == "fig.png",
          pp._seed_document_identity("fig-0x1234567890ab.png"))
    pin = pp._seed_pin("artifacts/M20.md", ["document", "evidence"],
                       [{"document": "fig-1234567.png", "evidence": "ok"}], "M20")
    blocks = [{"header": ["document", "evidence"],
               "rows": [{"document": "fig-1234568.png", "evidence": "ok"}]}]
    probs = pp.seeded_identity_problems(blocks, [pin])
    check("F08 a swapped seven-hex attachment is reported as missing", bool(probs), probs)


# ---------------------------------------------------------------- F09
def test_f09_replace_manual_todo_table_uses_validated_rows():
    print("\n== F09: _replace_manual_todo_table cannot copy rejected README rows ==")
    A3 = pp.MANUAL_ACTIONS[2]
    readme = ("# Author checklist\n\n" + table(
        f"| T-001 | minor | {A3} | valid item |\n"
        f"| BAD-ID | minor | {A3} | malformed row |\n"))
    rows, problems = pp.manual_todo_rows_from_text(readme)
    check("F09 parser accepts T-001 and reports BAD-ID",
          [r["id"] for r in rows] == ["T-001"] and bool(problems), (rows, problems))
    source = pp._manual_todo_table_lines(readme)
    steps = ("# steps\n\n" + table(f"| T-001 | minor | {A3} | old |\n"))
    out = pp._replace_manual_todo_table(steps, rows, source_table_lines=source)
    check("F09 the sibling table carries no rejected row", "BAD-ID" not in out, out)
    check("F09 the accepted row survives", "valid item" in out and "T-001" in out, out)


# ---------------------------------------------------------------- F11
def test_f11_non_dict_open_items_does_not_crash():
    print("\n== F11: malformed open_items is reported, not an AttributeError ==")
    root = scratch("fb_f11_")
    ctx = SimpleNamespace(root=root, cfg={"venue": "x", "journal": "x",
                                          "article_type": "x"}, state={})
    fc = {"open_items": ["bad"], "path": str(root), "lengths": {"rows": []},
          "hygiene": {}}
    cert = {"notes": [], "blockers": [], "named_gaps": [], "package_findings": [],
            "certified": True, "submission_ready": True}
    try:
        doc = pp.final_clean_manifest(ctx, {}, fc, cert)
        err = None
    except Exception as exc:                                      # noqa: BLE001
        doc, err = None, exc
    check("F11 final_clean_manifest survives a list open_items",
          err is None and isinstance(doc, dict), err)
    check("F11 it records a named manifest problem about open_items",
          bool(doc) and any("open_items" in p for p in doc.get("problems") or []),
          str((doc or {}).get("problems")))
    try:
        ready = pp.package_readiness({"open_items": ["bad"]}, residuals={})
        err2 = None
    except Exception as exc:                                      # noqa: BLE001
        ready, err2 = None, exc
    check("F11 package_readiness survives a list open_items and fails closed",
          err2 is None and ready is not None and ready.get("submission_ready") is False
          and any(f.get("rule") == "REV-0" for f in ready.get("findings") or []),
          f"{err2} {ready.get('findings') if ready else None}")


# ---------------------------------------------------------------- F12
def test_f12_string_valued_list_fields_not_split_per_character():
    print("\n== F12: scalar string list fields are treated as one value ==")
    root = scratch("fb_f12_")
    ctx = SimpleNamespace(root=root, cfg={"venue": "x", "journal": "x",
                                          "article_type": "x"}, state={})
    fc = {"open_items": {}, "path": str(root), "lengths": {"rows": []},
          "hygiene": {}}
    cert = {"notes": "one note", "blockers": [], "named_gaps": [],
            "package_findings": [], "certified": True, "submission_ready": True}
    doc = pp.final_clean_manifest(ctx, {}, fc, cert)
    check("F12 certification.notes is ['one note'], not characters",
          doc["certification"]["notes"] == ["one note"],
          str(doc["certification"]["notes"]))
    summary = pp.anonymity_gap_summary(
        {"k": "a.pdf: omitted from the judge view"})
    check("F12 anonymity_gap_summary treats a string as one warning",
          "1 view omission" in summary and "distinct" in summary, summary)
    ctx2 = SimpleNamespace(root=root, cfg={}, state={
        "view_transform_warnings": {"k": "a.pdf: omitted from the judge view"}})
    cert2 = {"notes": []}
    pp.record_anonymity_gaps(ctx2, cert2)
    check("F12 record_anonymity_gaps merges a string warning as one file",
          list(cert2.get("anonymity_gaps") or {}) == ["a.pdf"], str(cert2))


# ---------------------------------------------------------------- F13
def test_f13_selfcheck_validates_response_draft_and_repairs():
    print("\n== F13: selfcheck runs stage-specific journal repair/draft detectors ==")
    root = scratch("fb_f13_")
    ledger = {"concerns": [{
        "id": "R1-1", "source": "editor.txt", "author": "Reviewer 1",
        "action": "text", "disposition": "to-fix", "quote": "fix the claim",
        "summary": "fix the claim", "manuscript_location": "base/ms.md:1",
        "evidence_needed": ""}]}

    # response_draft with no block and an empty map
    sb = root / "r1_response_draft"
    write(sb / "concerns" / "JF_concerns.json", ledger)
    write(sb / "response" / "RESPONSE_TO_REVIEWERS.md",
          "No concern block; we added everything.\n")
    write(sb / "response" / "response_map.json", {"rows": []})
    write(sb / "_pipeline_done.json", {
        "stage": "response_draft", "run_id": "r1_response_draft", "round": 1,
        "status": "complete"})
    ok, errs, _w = pp.sandbox_selfcheck(sb, "response_draft", "r1_response_draft", 1)
    check("F13 response_draft selfcheck rejects the invalid plan",
          not ok and any("response" in e for e in errs), str(errs)[:500])

    # concern_repair with an empty repair ledger
    sb2 = root / "r1_concern_repair"
    write(sb2 / "concerns" / "JF_concerns.json", ledger)
    write(sb2 / "concern_audit" / "CONCERN_AUDIT.json", {
        "round": 1, "rows": [{"id": "R1-1", "verdict": "confirmed", "defects": [],
                              "reason": "checked the ledger row", "evidence": "row+quote"}]})
    write(sb2 / "concern_repair" / "REPAIR_LEDGER.json", {
        "round": 1, "rows": [], "counts": {"input": 0, "kept": 0, "corrected": 0,
                                           "merged": 0, "dropped": 0, "rejected": 0}})
    write(sb2 / "_pipeline_done.json", {
        "stage": "concerns", "run_id": "r1_concern_repair", "round": 1,
        "status": "complete"})
    ok2, errs2, _wsent1 = pp.sandbox_selfcheck(sb2, "concern_repair", "r1_concern_repair", 1)
    check("F13 concern_repair selfcheck rejects the empty/invalid ledger",
          not ok2 and any("REPAIR_LEDGER" in e or "account" in e for e in errs2),
          str(errs2)[:500])

    # response_repair with an empty repair ledger
    sb3 = root / "r1_response_repair"
    write(sb3 / "concerns" / "JF_concerns.json", ledger)
    write(sb3 / "response_audit" / "RESPONSE_AUDIT.json", {
        "round": 1, "rows": [{"id": "R1-1", "verdict": "confirmed", "defects": [],
                              "reason": "checked response", "evidence": "block+package"}]})
    write(sb3 / "response_repair" / "REPAIR_LEDGER.json", {
        "round": 1, "rows": [], "counts": {"input": 0, "kept": 0, "corrected": 0,
                                           "rejected": 0}})
    write(sb3 / "_pipeline_done.json", {
        "stage": "response", "run_id": "r1_response_repair", "round": 1,
        "status": "complete"})
    ok3, errs3, _wstruct2 = pp.sandbox_selfcheck(sb3, "response_repair", "r1_response_repair", 1)
    check("F13 response_repair selfcheck rejects the empty/invalid ledger",
          not ok3 and any("REPAIR_LEDGER" in e or "account" in e for e in errs3),
          str(errs3)[:500])


# ---------------------------------------------------------------- F14
def test_f14_selfcheck_validates_tex_and_all_package_kinds():
    print("\n== F14: selfcheck validates TeX/derived artifacts for rewrite/revise/integrate ==")
    root = scratch("fb_f14_")
    bad_tex = ("\\documentclass{article}\n\\begin{document}\n"
               "\\undefinedcommand\n\\end{document}\n")
    for kind, rid, pkg in (
            ("revise", "r1_a2_revise", "revised"),
            ("rewrite", "r1_wstruct1", "rewritten"),
            ("integrate", "r1_i1", "integrated")):
        sb = root / rid
        write(sb / pkg / "main.tex", bad_tex)
        if kind == "revise":
            write(sb / pkg / "revision_report.json",
                  {"round": 1, "rows": [], "findings": []})
        if kind == "integrate":
            (sb / "self").mkdir(parents=True, exist_ok=True)
        write(sb / "_pipeline_done.json", {
            "stage": kind, "run_id": rid, "round": 1, "status": "complete"})
        try:
            ok, errs, _w = pp.sandbox_selfcheck(sb, kind, rid, 1)
            crashed = None
        except Exception as exc:                                  # noqa: BLE001
            ok, errs, crashed = False, [], exc
        check(f"F14 {kind} selfcheck reports the broken TeX validation",
              crashed is None and any(
                  "VALIDATION" in e and "compile" in e.lower() for e in errs),
              f"crash={crashed!r} errs={str(errs)[:600]}")


# ---------------------------------------------------------------- F16
def test_f16_removed_files_cannot_exempt_mandatory_or_evidence():
    print("\n== F16: removed_files validation rejects evidence/mandatory/unvalidated entries ==")
    root = scratch("fb_f16_")
    sb = root / "sb"
    base, rev = sb / "base", sb / "revised"
    write(base / "submit" / "mainText.docx", b"main")
    write(base / "raw-data" / "data.tsv", b"data\n")
    write(base / "submit" / "Figure1.jpg", b"jpg")
    write(rev / "submit" / "mainText.docx", b"main")
    write(rev / "raw-data" / "data.tsv", b"data\n")
    write(rev / "submit" / "Figure1.jpg", b"jpg")
    write(rev / "revision_report.json", {
        "rows": [],
        "removed_files": [
            {"file": "raw-data/data.tsv", "finding": "F-001",
             "reason": "read-only evidence removal"},
            {"file": "submit/mainText.docx", "finding": "F-001",
             "reason": "mandatory document removal"},
            {"file": "submit/Figure1.jpg", "finding": "F-001",
             "reason": "duplicate format removed under the finding"},
            "submit/mainText.docx",
        ]})
    ctx = SimpleNamespace(sandbox_of=lambda rec: sb)
    rec = {"id": "r1_a2_revise", "kind": "revise", "round": 1}
    info = pp.backfill_missing_files(ctx, rec, [(base, "", ())], [])
    check("F16 mandatory/evidence removals are restored, not exempt",
          (rev / "submit" / "mainText.docx").is_file()
          and (rev / "raw-data" / "data.tsv").is_file()
          and "submit/mainText.docx" not in (info.get("deliberately_removed") or [])
          and "raw-data/data.tsv" not in (info.get("deliberately_removed") or []),
          str(info)[:400])
    check("F16 a valid duplicate-figure removal stays exempt",
          "submit/Figure1.jpg" in (info.get("deliberately_removed") or []),
          str(info.get("deliberately_removed")))
    # Bare-string entry without finding/reason is not exempt.
    root2 = scratch("fb_f16b_")
    sb2 = root2 / "sb"
    b2, r2 = sb2 / "base", sb2 / "revised"
    write(b2 / "submit" / "Figure2.jpg", b"jpg2")
    write(r2 / "submit" / "x.txt", "x")
    write(r2 / "revision_report.json", {"removed_files": ["submit/Figure2.jpg"]})
    pp.backfill_missing_files(SimpleNamespace(sandbox_of=lambda rec: sb2),
                              {"id": "r1_a2_revise", "kind": "revise", "round": 1},
                              [(b2, "", ())], [])
    check("F16 a bare-string removed_files entry is not exempt",
          (r2 / "submit" / "Figure2.jpg").is_file(), str(list(r2.rglob("*"))))


# ---------------------------------------------------------------- F17
def test_f17_failed_archive_preserves_and_resolves_sidecars():
    print("\n== F17: failed archive keeps M30 pin and lookup snapshot, old archive resolves base ==")
    root = scratch("fb_f17_")
    runs = root / "runs"
    sb = runs / "r1_i3"
    write(sb / "base" / "a.md", "a\n")
    write(sb / "PROMPT.md", "prompt\n")
    write(runs / "r1_i3.m30_seed.json", {"hierarchy": {"rows": [
        {"document": "main.md", "kind": "number", "number": "1",
         "unit": "", "sentence": "s", "candidate producer": "table"}]}})
    snap = root / "reports" / "seed_evidence" / "r1_i3.json"
    write(snap, {"version": 1, "tables": {"IDENTIFIERS.md": ["found: real"]},
                 "identities": {}, "m2_evidence": []})

    class Ctx:
        def __init__(self):
            self.root, self.runs_dir = root, runs
            self.state, self.cfg = {}, {}

        def sandbox_of(self, rec):
            return runs / rec["id"]

        def log(self, *a):
            pass

    ctx = Ctx()
    rec = {"id": "r1_i3", "kind": "integrate", "round": 1, "status": "failed",
           "attempts_done": 1, "attempts_log": [], "sandbox": "runs/r1_i3"}
    ctx.state["runs"] = {"r1_i3": rec}
    pp.record_attempt(ctx, rec, False, ["err"], [], source="postcheck")
    dest = pp.move_failed_sandbox(ctx, rec)
    check("F17 the archive gets its own M30 pin and lookup snapshot",
          (runs / f"{dest.name}.m30_seed.json").is_file()
          and (root / "reports" / "seed_evidence" / f"{dest.name}.json").is_file(),
          str(list(runs.iterdir())))
    # Simulate an old archive with no sidecar under its own name.
    (runs / f"{dest.name}.m30_seed.json").unlink()
    (root / "reports" / "seed_evidence" / f"{dest.name}.json").unlink()
    rows, available, label = pp._m30_seed_reference_state(dest)
    check("F17 an old archive resolves the base run's M30 pin",
          available and len(rows) == 1 and label.endswith("r1_i3.m30_seed.json"),
          f"{available} {rows} {label}")
    write(dest / "guided_review" / "artifacts" / "IDENTIFIERS.md",
          "| # | document | kind | value | verification | disposition |\n"
          "|---|---|---|---|---|---|\n"
          "| 1 | D | doi | 10.1/a | found: fabricated | OK |\n")
    probs = pp.lookup_evidence_problems(dest, root=root)
    check("F17 an old archive resolves the base run's lookup snapshot",
          any("orchestrator-owned verification cell was changed" in p for p in probs),
          str(probs)[:400])


# ---------------------------------------------------------------- F18
def test_f18_pointer_appends_use_no_follow_helper():
    print("\n== F18: pointer/log appends use the no-follow append helper ==")
    for rel, site in (
            ("paper_pipeline_parts/p10_reports.py", "append_text_no_follow(readme_path, pointer)"),
            ("paper_pipeline_parts/p12_conflicts_decide.py", "append_text_no_follow("),
            ("paper_pipeline_parts/p09_setup.py", "append_text_no_follow(_log,")):
        src = (WS / rel).read_text(encoding="utf-8")
        check(f"F18 {rel} uses append_text_no_follow at the pointer/log site",
              site in src, site)
    p10 = (WS / "paper_pipeline_parts/p10_reports.py").read_text(encoding="utf-8")
    p12 = (WS / "paper_pipeline_parts/p12_conflicts_decide.py").read_text(encoding="utf-8")
    p09 = (WS / "paper_pipeline_parts/p09_setup.py").read_text(encoding="utf-8")
    check("F18 no plain open(...,'a') remains at the cited pointer/log appends",
          'with open(readme_path, "a"' not in p10
          and 'with open(p, "a"' not in p12
          and 'with open(_log, "a"' not in p09,
          "one of the plain appends is still present")


# ---------------------------------------------------------------- F19
def test_f19_unreadable_stage_checklist_is_an_error():
    print("\n== F19: an unreadable/symlinked stage checklist is not treated as empty ==")
    root = scratch("fb_f19_")
    outside = scratch("fb_f19_out_")
    real = write(outside / "real.md", table(
        f"| T-001 | major | {pp.MANUAL_ACTIONS[2]} | author item |\n"))
    stage = root / "pkg" / "README-AUTHOR-TO-COMPLETE.md"
    stage.parent.mkdir(parents=True)
    os.symlink(str(real), str(stage))
    target = root / "corpus.author_to_complete.md"
    res = pp.write_published_handoff_readme(
        root, {"items": []}, {"items": []}, target_path=target,
        existing_from=stage)
    check("F19 a symlinked stage checklist returns an error and publishes nothing",
          isinstance(res, dict) and bool(res.get("error"))
          and not target.exists(), str(res))


# ---------------------------------------------------------------- F20
def test_f20_checklist_inventory_not_suppressed_by_status_counts():
    print("\n== F20: non-empty counts_by_status does not suppress the checklist inventory ==")
    root = scratch("fb_f20_")
    sb = root / "runs" / "r1_i2"
    write(sb / "integrated" / "revision_report.json",
          {"counts_by_status": {"fixed": 1}})
    write(sb / "integrated" / "README-AUTHOR-TO-COMPLETE.md", table(
        f"| T-001 | major | {pp.MANUAL_ACTIONS[2]} | one |\n"
        f"| T-002 | minor | {pp.MANUAL_ACTIONS[0]} | two |\n"))
    ctx = SimpleNamespace(root=root, runs_dir=root / "runs", cfg={}, state={"runs": {}})
    olds = (pp.champion_producing_run, pp.review_finding_index, pp.author_to_complete_mode_of)
    pp.champion_producing_run = lambda c, f: {
        "id": "r1_i2", "kind": "integrate", "round": 1, "sandbox": "runs/r1_i2"}
    pp.review_finding_index = lambda c, r: {}
    pp.author_to_complete_mode_of = lambda c: "readme"
    try:
        info = pp.collect_open_review_items(ctx, {"champion": "i2", "round": 1})
    finally:
        pp.champion_producing_run, pp.review_finding_index, pp.author_to_complete_mode_of = olds
    check("F20 the checklist rows become items beside fixed=1",
          info.get("manual_steps_items") == 2 and len(info.get("items") or []) == 2
          and (info.get("statuses") or {}).get("fixed") == 1
          and (info.get("statuses") or {}).get("manual-required") == 2,
          str({k: info.get(k) for k in ("items", "statuses", "manual_steps_items")})[:400])


# ---------------------------------------------------------------- F21
def test_f21_symlinked_or_unreadable_policy_checklist_fails_closed():
    print("\n== F21: symlinked/unreadable hand-off checklist fails closed, no legacy fallback ==")
    root = scratch("fb_f21_")
    sb = root / "runs" / "r1_i2"
    write(sb / "integrated" / "revision_report.json", {})
    write(sb / "integrated" / "MANUAL_STEPS.md", table(
        f"| T-009 | minor | {pp.MANUAL_ACTIONS[2]} | stale legacy item |\n"))
    outside = scratch("fb_f21_out_")
    real = write(outside / "real.md", table(
        f"| T-001 | major | {pp.MANUAL_ACTIONS[2]} | real item |\n"))
    os.symlink(str(real), str(sb / "integrated" / "README-AUTHOR-TO-COMPLETE.md"))
    ctx = SimpleNamespace(root=root, runs_dir=root / "runs", cfg={}, state={"runs": {}})
    olds = (pp.champion_producing_run, pp.review_finding_index, pp.author_to_complete_mode_of)
    pp.champion_producing_run = lambda c, f: {
        "id": "r1_i2", "kind": "integrate", "round": 1, "sandbox": "runs/r1_i2"}
    pp.review_finding_index = lambda c, r: {}
    pp.author_to_complete_mode_of = lambda c: "readme"
    try:
        info = pp.collect_open_review_items(ctx, {"champion": "i2", "round": 1})
    finally:
        pp.champion_producing_run, pp.review_finding_index, pp.author_to_complete_mode_of = olds
    check("F21 a symlinked policy checklist records an error and does not consume MANUAL_STEPS",
          bool(info.get("error")) and info.get("manual_steps_unreadable") is True
          and info.get("manual_steps") is None
          and not any(i.get("id") == "T-009" for i in info.get("items") or []),
          str({k: info.get(k) for k in ("error", "manual_steps", "items")})[:400])
    # Unreadable (mode 000) policy checklist also fails closed.
    sb2 = root / "runs" / "r1_i3"
    write(sb2 / "integrated" / "revision_report.json", {})
    p2 = write(sb2 / "integrated" / "README-AUTHOR-TO-COMPLETE.md", table(
        f"| T-001 | major | {pp.MANUAL_ACTIONS[2]} | real item |\n"))
    os.chmod(p2, 0)
    pp.champion_producing_run = lambda c, f: {
        "id": "r1_i3", "kind": "integrate", "round": 1, "sandbox": "runs/r1_i3"}
    pp.review_finding_index = lambda c, r: {}
    pp.author_to_complete_mode_of = lambda c: "readme"
    try:
        info2 = pp.collect_open_review_items(ctx, {"champion": "i3", "round": 1})
    finally:
        pp.champion_producing_run, pp.review_finding_index, pp.author_to_complete_mode_of = olds
        os.chmod(p2, 0o600)
    check("F21 an unreadable policy checklist fails closed",
          bool(info2.get("error")) and info2.get("manual_steps_unreadable") is True,
          str(info2.get("error")))


# ---------------------------------------------------------------- F23
def test_f23_prompt_visual_template_caveat_is_accepted():
    print("\n== F23: the prompt-prescribed visual-template caveat is recognized ==")
    for text in ("The visual template render was unavailable.",
                 "Pages were not visually verified; the visual template render was unavailable.",
                 "Pages were not visually verified; the visual template render was unavailable; "
                 "compared against venue_template/word/main.docx."):
        check(f"F23 accepted: {text[:55]!r}",
              pp._visual_caveat_is_global(text) is True)
    _rule = " ".join(pp.VISUAL_INSPECTION_RULE.split())
    check("F23 the prompt still prescribes the wording",
          "visual template render was unavailable" in _rule)


# ---------------------------------------------------------------- F26
def test_f26_later_archive_record_does_not_inherit_prior_outcome():
    print("\n== F26: a later-generation archive record describes its own attempt ==")
    root = scratch("fb_f26_")
    runs = root / "runs"
    sb = runs / "r1_wstruct1"
    write(sb / "a.txt", "a\n")
    logs = []

    class Ctx:
        def __init__(self):
            self.root, self.runs_dir = root, runs
            self.state, self.cfg = {}, {}

        def sandbox_of(self, rec):
            return runs / rec["id"]

        def log(self, *a):
            logs.append(a)

    ctx = Ctx()
    rec = {"id": "r1_wstruct1", "kind": "rewrite", "round": 1, "status": "failed",
           "attempts_done": 1, "attempts_log": [], "sandbox": "runs/r1_wstruct1"}
    ctx.state["runs"] = {"r1_wstruct1": rec}
    entry = pp.record_attempt(ctx, rec, False, ["old error"], ["old warning"],
                              source="postcheck")
    entry["summary"] = {"old": True}
    first = pp.move_failed_sandbox(ctx, rec)
    # Later non-empty generation of the same attempt.
    write(runs / "r1_wstruct1" / "a.txt", "new generation\n")
    logs.clear()
    second = pp.move_failed_sandbox(ctx, rec)
    recj = json.loads((second / "record.json").read_text(encoding="utf-8"))
    check("F26 the second archive record does not inherit ok/errors/warnings/summary",
          second != first and recj.get("ok") is False
          and recj.get("errors") == [] and recj.get("warnings") == []
          and recj.get("summary") is None,
          str({k: recj.get(k) for k in ("attempt", "ok", "errors", "warnings", "summary")}))
    check("F26 the move log names the NEW attempt id",
          any("attempt 2:" in str(a[-1]) for a in logs) and
          not any("attempt 1:" in str(a[-1]) for a in logs),
          str(logs)[:300])


# ---------------------------------------------------------------- F28
def test_f28_judge_metadata_validated_for_both_kinds_and_guarded():
    print("\n== F28: judge metadata validation covers post_repair_judge and missing keys ==")

    def _load(rec):
        root = scratch("fb_f28_")
        (root / "runs" / "r1_x").mkdir(parents=True)
        write(root / "pipeline_config.json", "{}")
        write(root / "state.json", {
            "version": pp.STATE_VERSION, "runs": {"r1_x": rec}, "rounds": {},
            "pinned": [], "log": []})
        import contextlib, io
        buf = io.StringIO()
        try:
            with contextlib.redirect_stderr(buf):
                pp.Ctx(root).load()
            return "loaded"
        except SystemExit:
            return buf.getvalue()

    base_rec = {"id": "r1_x", "kind": "judge", "round": 1,
                "sandbox": "runs/r1_x", "status": "done"}
    check("F28 a judge record missing label_map is damaged state",
          "missing or malformed 'label_map'" in _load(dict(base_rec)))
    check("F28 a judge record missing judge_index is damaged state",
          "missing or non-integer 'judge_index'" in _load(
              dict(base_rec, target_id="a1", label_map={})))
    check("F28 a post_repair_judge record with malformed target_id is damaged state",
          "post_repair_judge" in _load(
              dict(base_rec, kind="post_repair_judge", judge_index=1,
                   label_map={}, target_id=5)))
    check("F28 a complete judge/post_repair_judge record still loads",
          _load(dict(base_rec, target_id="a1", judge_index=1, label_map={})) == "loaded")
    # validate_judge_sheet tolerates legacy records missing metadata.
    try:
        errs, warns = pp.validate_judge_sheet(
            {"run_id": "r1_x", "target_id": "a1", "comparisons": []},
            {"id": "r1_x", "round": 1})
        crash = None
    except Exception as exc:                                      # noqa: BLE001
        errs, warns, crash = [], [], exc
    check("F28 validate_judge_sheet does not KeyError on missing metadata",
          crash is None and isinstance(errs, list), repr(crash))
    # _current_judge_view_keys tolerates a non-dict label_map.
    ctx = SimpleNamespace(cfg={}, state={"judge_salt": "s" * 32, "runs": {"j1": {
        "id": "j1", "kind": "judge", "round": 1, "status": "done",
        "target_id": "a1", "judge_index": 1, "label_map": ["bad"]}}})
    try:
        keys = pp._current_judge_view_keys(ctx)
        crash2 = None
    except Exception as exc:                                      # noqa: BLE001
        keys, crash2 = None, exc
    check("F28 _current_judge_view_keys tolerates a list label_map",
          crash2 is None and isinstance(keys, set), repr(crash2))


# ---------------------------------------------------------------- F29
def test_f29_agent_stages_repair_verify_is_withholding():
    print("\n== F29: docs/agent-stages.html describes repair_verify as a withholding gate ==")
    html = (WS / "docs/agent-stages.html").read_text(encoding="utf-8")
    check("F29 the Revision repair row no longer calls repair_verify optional/advisory",
          "optional/advisory" not in html
          and "adverse verification withholds a{k}r" in html,
          "old wording still present")


# ---------------------------------------------------------------- F30
def test_f30_reconcile_donor_collisions_does_not_overwrite_unreadable_target():
    print("\n== F30: an unreadable target checklist is not replaced with generated rows ==")
    A1, A3 = pp.MANUAL_ACTIONS[0], pp.MANUAL_ACTIONS[2]
    root = scratch("fb_f30_")
    pkg, d1, d2 = root / "pkg", root / "d1", root / "d2"
    target = write(pkg / "README-AUTHOR-TO-COMPLETE.md",
                   "# Author checklist\n\n" + table(
                       f"| T-001 | minor | {A3} | original author work |\n"))
    write(d1 / "README-AUTHOR-TO-COMPLETE.md", table(
        f"| T-052 | minor | {A3} | Desc one |\n"))
    write(d2 / "README-AUTHOR-TO-COMPLETE.md", table(
        f"| T-052 | minor | {A3} | Desc two |\n"))
    original = target.read_text(encoding="utf-8")
    os.chmod(target, 0)
    try:
        rep = pp.reconcile_donor_manual_collisions(
            pkg, {"a": d1, "b": d2}, [], mode="readme")
    finally:
        os.chmod(target, 0o600)
    after = target.read_text(encoding="utf-8")
    check("F30 unreadable target is refused without data loss",
          bool(rep.get("errors")) and after == original
          and "original author work" in after,
          f"errors={rep.get('errors')} after={after[:120]!r}")


# ---------------------------------------------------------------- F31
def test_f31_pkg23_non_docx_main_records_coverage_gap():
    print("\n== F31: PKG-23 records a coverage gap for non-DOCX main manuscripts ==")
    root = scratch("fb_f31_")
    write(root / "main.tex",
          "\\documentclass{article}\\begin{document}Single-cell claim [43].\n"
          "\\begin{thebibliography}{9}\\bibitem{a} Nurk S. et al. "
          "The complete sequence of a human genome. Science 2022.\\end{thebibliography}"
          "\\end{document}\n")
    rows = pp.scan_single_cell_citation_mismatch(root)
    check("F31 a .tex main manuscript yields a named PKG-23 coverage gap",
          len(rows) == 1 and rows[0].get("rule") == "PKG-23"
          and rows[0].get("coverage_gap") is True
          and rows[0].get("file") == "main.tex", str(rows))


# ---------------------------------------------------------------- F32
def test_f32_pkg14_image_only_letter_pdf_records_gap():
    print("\n== F32: PKG-14 records a gap for an image-only cover-letter PDF ==")
    root = scratch("fb_f32_")
    pkg = root / "pkg"
    base = "enzyme phosphorylation kinetics in tumour cells"
    write(pkg / "raw-data" / "decision.md",
          f"NBT-A-26-12345 {base}. Decision: rejected on 2026-01-05.\n")
    write(pkg / "cover_letter.pdf", b"%PDF-1.4\n%%EOF\n")
    old = pp._pdf_text_info
    pp._pdf_text_info = lambda p: ("", "")
    try:
        rows = pp.scan_prior_submission_disclosure(pkg,
                                                   submitted_docs=["cover_letter.pdf"])
    finally:
        pp._pdf_text_info = old
    gaps = [r for r in rows if r.get("rule") == "PKG-14" and r.get("gap")]
    check("F32 the image-only letter PDF is a named PKG-14 coverage gap",
          len(gaps) == 1 and "cover_letter.pdf" in str(gaps[0].get("detail"))
          and "image-only" in str(gaps[0].get("detail")), str(rows)[:400])


# ---------------------------------------------------------------- F33
def test_f33_pkg12_unparseable_cell_is_a_gap_not_clean():
    print("\n== F33: PKG-12 records a coverage gap for unparseable data cells ==")
    root = scratch("fb_f33_")
    write(root / "table.tex",
          "\\documentclass{article}\n\\begin{document}\n"
          "\\captionof{table}{Hsu's MCB: small $P$ = significantly inferior; an "
          "interval entirely below 0 is significantly inferior.}\n"
          "\\begin{tabular}{llrrrr}\n"
          "Method & CN cap & $n$ & $p$ & $r$ & CI \\\\\n"
          "G1 & 10 & NA & 1 & [-0.2, 0.5] \\\\\n"
          "\\end{tabular}\n\\end{document}\n")
    rows = pp.scan_mcb_rule_conflicts(root)
    gaps = [r for r in rows if r.get("rule") == "PKG-12" and r.get("gap")]
    check("F33 the unparseable p/CI data row is reported as a coverage gap",
          len(gaps) == 1 and "unparsable" in str(gaps[0].get("detail")).lower(),
          str(rows)[:400])
    check("F33 the table heading is not reported as an unparseable data row",
          len(rows) == 1, str(rows)[:400])


# ---------------------------------------------------------------- F35
def test_f35_pkg12_reads_markdown_pipe_tables():
    print("\n== F35: PKG-12 parses Markdown pipe tables instead of skipping them ==")
    root = scratch("fb_f35_")
    write(root / "stats.md",
          "# Statistics\n\n"
          "Small p and an interval entirely below 0 mark a significant difference.\n\n"
          "| Method | n | p | r | CI |\n"
          "|---|---|---|---|---|\n"
          "| G1 | 10 | 0.01 | 1 | [-0.2, 0.5] |\n")
    rows = pp.scan_mcb_rule_conflicts(root)
    check("F35 a contradictory Markdown MCB row is reported",
          len(rows) == 1 and rows[0].get("rule") == "PKG-12"
          and not rows[0].get("gap") and rows[0].get("file") == "stats.md",
          str(rows)[:400])


# ---------------------------------------------------------------- F38
def test_f38_reviewer_directed_scan_bounded_with_gap():
    print("\n== F38: scan_reviewer_directed_text bounds reads and records gaps ==")
    root = scratch("fb_f38_")
    write(root / "README.md",
          "LLM-judge scoring is based on only submitted files.\n" + ("x\n" * 1_100_000))
    rows = pp.scan_reviewer_directed_text(root)
    check("F38 an over-budget file is a named coverage-gap row",
          len(rows) == 1 and rows[0].get("coverage_gap") is True
          and rows[0].get("file") == "README.md"
          and "2 MiB" in str(rows[0].get("why")), str(rows)[:300])
    small = scratch("fb_f38s_")
    write(small / "README.md", "LLM-judge scoring is based on only submitted files.\n")
    rows2 = pp.scan_reviewer_directed_text(small)
    check("F38 a normal reviewer-directed file is still reported as a finding",
          len(rows2) == 1 and not rows2[0].get("coverage_gap")
          and rows2[0].get("file") == "README.md", str(rows2)[:300])


# ---------------------------------------------------------------- F39
def test_f39_manual_reconcile_warns_when_no_inventory_source_exists():
    print("\n== F39: reported manual_items counts warn even without a TODO table source ==")
    root = scratch("fb_f39_")
    write(root / "revision_report.json", {"manual_items": 3})
    warns = pp.manual_items_reconcile_warnings(root, {"manual_items": 2})
    check("F39 nonzero counts with no inventory source produce mismatch warnings",
          len(warns) == 2
          and any("summary.manual_items=2" in w for w in warns)
          and any("revision_report.json manual_items=3" in w for w in warns)
          and any("no classified TODO table source" in w for w in warns),
          str(warns))
    write(root / "revision_report.json", {"manual_items": 0})
    check("F39 matching zero counts without a source stay quiet",
          pp.manual_items_reconcile_warnings(root, {"manual_items": 0}) == [])


# ---------------------------------------------------------------- F42
def test_f42_unreadable_readme_is_reported_as_unreadable():
    print("\n== F42: an unreadable existing README is not reported as an empty checklist ==")
    root = scratch("fb_f42_")
    readme = write(root / "corpus.author_to_complete.md", table(
        f"| T-001 | minor | {pp.MANUAL_ACTIONS[2]} | item |\n"))
    csvp = write(root / pp.FINAL_CLEAN_TODO_CSV_NAME,
                 "TODO item ID,severity,scope,author_action,description\n")
    os.chmod(readme, 0)
    try:
        res = pp.write_final_manual_csv(SimpleNamespace(root=root), readme, {})
    finally:
        os.chmod(readme, 0o600)
    check("F42 an unreadable README yields a read-failure problem, not 'no table'",
          any("could not be read" in p for p in res.get("problems") or [])
          and not any("carries no classified TODO table" in p
                      for p in res.get("problems") or [])
          and csvp.is_file(), str(res))


# ---------------------------------------------------------------- F46
def test_f46_manifest_record_problems_handles_non_object_decision():
    print("\n== F46: manifest_record_problems reports a non-object decision member ==")
    try:
        probs = pp.manifest_record_problems({"schema": 1, "decision": ["bad"]})
        crash = None
    except Exception as exc:                                      # noqa: BLE001
        probs, crash = None, exc
    check("F46 a list decision returns a named problem instead of AttributeError",
          crash is None and any("decision is not an object" in p for p in probs or []),
          f"crash={crash!r} probs={probs}")


# ---------------------------------------------------------------- F47
def test_f47_pkg18_reads_capitalized_tsv_headers():
    print("\n== F47: PKG-18 accepts capitalized TSV headers ==")
    root = scratch("fb_f47_")
    lines = ["Dataset\tMethod\tMetric\tMean"]
    for i in range(1, 10):
        lines.append(f"d{i}\tother\tTumor_normal_ROC_AUC\t0.60")
    lines.append("d10\tother\tTumor_normal_ROC_AUC\t0.90")
    lines.append("d10\teasy\tTumor_normal_ROC_AUC\t0.85")
    write(root / "raw-data" / "fig5_grid.tsv", "\n".join(lines) + "\n")
    write(root / "ms.md",
          "Easy gave the highest average ROC-AUC on the tumor/normal classification.\n")
    rows = pp.scan_ranking_claim_conflicts(root)
    check("F47 a capitalized grid still reports the ranking contradiction",
          len(rows) == 1 and rows[0].get("rule") == "PKG-18", str(rows)[:400])


# ---------------------------------------------------------------- repair wave (R01-R05)
def test_repair_r01_selfcheck_still_validates_markers_for_journal_kinds():
    print("\n== R01: selfcheck still validates markers for response_draft/concern_repair/response_repair ==")
    root = scratch("repair_r01_")
    ledger = {"concerns": [{
        "id": "R1-1", "source": "e.txt", "author": "Reviewer 1",
        "action": "text", "disposition": "to-fix", "quote": "fix the claim",
        "summary": "fix the claim", "manuscript_location": "base/ms.md:1",
        "evidence_needed": ""}]}
    bad_marker = {"stage": "WRONG", "run_id": "WRONG", "round": 99,
                  "status": "failed", "error": "boom"}

    sb = root / "r1_response_draft"
    write(sb / "concerns" / "JF_concerns.json", ledger)
    write(sb / "response" / "RESPONSE_TO_REVIEWERS.md",
          "No concern block; we added everything.\n")
    write(sb / "response" / "response_map.json", {"rows": []})
    write(sb / "_pipeline_done.json", bad_marker)
    _ok, errs, _w = pp.sandbox_selfcheck(sb, "response_draft", "r1_response_draft", 1)
    check("R01 response_draft reports the wrong/failed marker",
          any("marker stage mismatch" in e for e in errs)
          and any("marker run_id mismatch" in e for e in errs)
          and any("agent reported failure: boom" in e for e in errs),
          str(errs)[:500])

    sb2 = root / "r1_concern_repair"
    write(sb2 / "concerns" / "JF_concerns.json", ledger)
    write(sb2 / "concern_audit" / "CONCERN_AUDIT.json", {
        "round": 1, "rows": [{"id": "R1-1", "verdict": "confirmed", "defects": [],
                              "reason": "checked", "evidence": "row+quote"}]})
    write(sb2 / "concern_repair" / "REPAIR_LEDGER.json", {
        "round": 1, "rows": [], "counts": {"input": 0, "kept": 0, "corrected": 0,
                                           "merged": 0, "dropped": 0, "rejected": 0}})
    write(sb2 / "_pipeline_done.json", bad_marker)
    _ok2, errs2, _wsent1 = pp.sandbox_selfcheck(
        sb2, "concern_repair", "r1_concern_repair", 1)
    check("R01 concern_repair reports the wrong/failed marker",
          any("marker stage mismatch" in e for e in errs2)
          and any("agent reported failure: boom" in e for e in errs2),
          str(errs2)[:500])

    sb3 = root / "r1_response_repair"
    write(sb3 / "concerns" / "JF_concerns.json", ledger)
    write(sb3 / "response_audit" / "RESPONSE_AUDIT.json", {
        "round": 1, "rows": [{"id": "R1-1", "verdict": "confirmed", "defects": [],
                              "reason": "checked", "evidence": "block+package"}]})
    write(sb3 / "response_repair" / "REPAIR_LEDGER.json", {
        "round": 1, "rows": [], "counts": {"input": 0, "kept": 0, "corrected": 0,
                                           "rejected": 0}})
    write(sb3 / "_pipeline_done.json", bad_marker)
    _ok3, errs3, _wstruct2 = pp.sandbox_selfcheck(
        sb3, "response_repair", "r1_response_repair", 1)
    check("R01 response_repair reports the wrong/failed marker",
          any("marker stage mismatch" in e for e in errs3)
          and any("agent reported failure: boom" in e for e in errs3),
          str(errs3)[:500])


def test_repair_r02_final_clean_readme_survives_non_dict_open_items():
    print("\n== R02: final_clean_readme_text / write_final_clean_readme survive non-dict open_items ==")
    root = scratch("repair_r02_")
    ctx = SimpleNamespace(root=root, cfg={"venue": "x", "journal": "x",
                                          "article_type": "x"}, state={})
    fc = {"open_items": ["bad"], "files": 1, "digest": "x"}
    try:
        text = pp.final_clean_readme_text(
            ctx, {"exit_code": 0, "notes": []},
            {"pin": {}, "stored": {}}, fc)
        err = None
    except Exception as exc:                                      # noqa: BLE001
        text, err = "", exc
    check("R02 final_clean_readme_text does not crash on a list open_items",
          err is None and isinstance(text, str) and bool(text), repr(err))
    try:
        pp.write_final_clean_readme(ctx, {"exit_code": 0, "notes": []},
                                    {"pin": {}, "stored": {}}, fc)
        man = json.loads((root / pp.FINAL_CLEAN_MANIFEST_NAME).read_text(encoding="utf-8"))
        err2 = None
    except Exception as exc:                                      # noqa: BLE001
        man, err2 = {}, exc
    check("R02 write_final_clean_readme reaches the manifest problem report",
          err2 is None
          and any("open_items" in p for p in man.get("problems") or []),
          f"{err2} {man.get('problems')}")


def test_repair_r03_pkg12_ignores_prose_pipes_outside_tables():
    print("\n== R03: PKG-12 only parses Markdown pipe-table rows, not prose pipes ==")
    root = scratch("repair_r03_")
    write(root / "stats.md",
          "Small p and an interval entirely below 0 mark a significant difference.\n\n"
          "Note: p < 0.05 | interval below 0 means significant.\n")
    rows = pp.scan_mcb_rule_conflicts(root)
    check("R03 a prose line containing a pipe yields no PKG-12 gap",
          rows == [], str(rows)[:400])
    root2 = scratch("repair_r03b_")
    write(root2 / "stats.md",
          "# Statistics\n\n"
          "Small p and an interval entirely below 0 mark a significant difference.\n\n"
          "| Method | n | p | r | CI |\n"
          "|---|---|---|---|---|\n"
          "| G1 | 10 | 0.01 | 1 | [-0.2, 0.5] |\n\n"
          "Note: p < 0.05 | interval below 0 means significant.\n")
    rows2 = pp.scan_mcb_rule_conflicts(root2)
    check("R03 a real Markdown table row is still checked and no prose gap appears",
          len(rows2) == 1 and rows2[0].get("rule") == "PKG-12"
          and not rows2[0].get("gap") and rows2[0].get("reference") == "G1",
          str(rows2)[:400])


def test_repair_r04_reviewer_scan_records_symlink_gap():
    print("\n== R04: a symlinked candidate file is a named BLIND-1 scan coverage gap ==")
    root = scratch("repair_r04_")
    outside = write(root / "outside.md",
                    "LLM-judge scoring is based on only submitted files.\n")
    pkg = root / "pkg"
    pkg.mkdir()
    os.symlink(str(outside), str(pkg / "README.md"))
    rows = pp.scan_reviewer_directed_text(pkg)
    check("R04 a symlinked candidate yields a coverage-gap row",
          len(rows) == 1 and rows[0].get("coverage_gap") is True
          and rows[0].get("file") == "README.md"
          and "symlinked" in str(rows[0].get("why")), str(rows)[:400])


def test_repair_r05_donor_collision_error_is_surfaced_as_warning():
    print("\n== R05: integrate_manual_donor_collisions warns when the target checklist is unreadable ==")
    A3 = pp.MANUAL_ACTIONS[2]
    root = scratch("repair_r05_")
    pkg = root / "runs" / "r1_i1" / "integrated"
    base = root / "runs" / "r1_a1" / "base"
    donor = root / "runs" / "r1_i1" / "others" / "a1"
    write(base / "README-AUTHOR-TO-COMPLETE.md",
          table(f"| T-001 | minor | {A3} | base work |\n"))
    target = write(pkg / "README-AUTHOR-TO-COMPLETE.md",
                   table(f"| T-001 | minor | {A3} | existing work |\n"))
    write(donor / "README-AUTHOR-TO-COMPLETE.md",
          table(f"| T-052 | minor | {A3} | new donor work |\n"))
    original = target.read_text(encoding="utf-8")
    ctx = SimpleNamespace(
        root=root, cfg={}, state={},
        run=lambda rid: rid,
        sandbox_of=lambda rid, _r=root: _r / "runs" / rid)
    warns = []
    os.chmod(target, 0)
    try:
        res = pp.integrate_manual_donor_collisions(
            ctx, {"round": 1, "other_ids": ["a1"]},
            root / "runs" / "r1_i1", pkg, warns)
    finally:
        os.chmod(target, 0o600)
    check("R05 the unreadable-checklist error is propagated into warns",
          bool(res.get("errors"))
          and any("could not read the existing checklist" in w for w in warns),
          f"res={res.get('errors')} warns={warns}")
    check("R05 the unreadable target is left untouched",
          target.read_text(encoding="utf-8") == original)

# --------------------------------------------------------------- F06
def test_f06_setup_warning():
    print("\n== F06: the 1-judge warning describes the current resolution path ==")
    gap = pp.single_judge_resolution_gap([1], True)
    check("F06 the warning no longer points at retired dedup_mode",
          "dedup_mode" not in gap
          and "revision pre/post pair reuses the `--judges` sessions" in gap
          and "`--post-repair-judge` controls the champion repair panel" in gap
          and "cannot resolve the repaired candidate" in gap, gap)


# --------------------------------------------------------------- F07
class _MoveCtx:
    def __init__(self, root):
        self.root = root
        self.runs_dir = root / "runs"
        self.state = {"runs": {}}
        self.logs = []

    def sandbox_of(self, rec):
        return self.runs_dir / rec["id"]

    def log(self, *args, **kwargs):
        self.logs.append(args)

    def save_state(self):
        pass


def test_f07_move_failed_sandbox_paths():
    print("\n== F07: archiving a failed sandbox remaps nested recorded paths ==")
    root = scratch("fb_f07_")
    sb = root / "runs" / "r1_wstruct1"
    log = sb / "write_quality" / "audit" / "_agent.log"
    write(log, "transcript\n")
    rel_log = "runs/r1_wstruct1/write_quality/audit/_agent.log"
    rec = {"id": "r1_wstruct1", "kind": "rewrite", "round": 1, "sandbox": "runs/r1_wstruct1",
           "status": "failed", "attempts": 1, "attempts_done": 1, "attempts_log": [],
           "write_quality": {"sessions": [{
               "id": "r1_wstruct1_write-audit", "log": str(log),
               "attempts": [{"attempt": 1, "log": str(log)}]}]},
           "postcheck": {"artifact": rel_log}}
    ctx = _MoveCtx(root)
    ctx.state["runs"][rec["id"]] = rec
    dest = pp.move_failed_sandbox(ctx, rec)
    new_abs = rec["write_quality"]["sessions"][0]["log"]
    new_rel = rec["postcheck"]["artifact"]
    check("F07 nested absolute and relative log paths point at the archive",
          str(dest) in new_abs and Path(new_abs).is_file()
          and new_rel.startswith(str(dest.relative_to(root)))
          and rec["write_quality"]["sessions"][0]["attempts"][0]["log"] == new_abs,
          str((new_abs, new_rel)))
    check("F07 the run's live sandbox field is left untouched",
          rec["sandbox"] == "runs/r1_wstruct1", str(rec.get("sandbox")))


# --------------------------------------------------------------- F08
def test_f08_remap_retokenized_records():
    print("\n== F08: re-tokenization and directory rename remap path-bearing records ==")
    root = scratch("fb_f08_")
    dirp = root / "revised_postrepair"
    dirp.mkdir()
    old = "submit-0x111111111111.docx"
    new = "submit-0x222222222222.docx"
    rec = {
        "id": "r1_a2r_repair",
        "captions": {"captions": [{"document": old}]},
        "residual": {"unsourced_examples": [{"document": old}]},
        "backfill": {"stale_compiled_pdf_left_out": [old]},
        "document_set": {"missing": [old]},
        "handoff_readme": {"path": old},
        "format_fix": {"label": "r1_a2r_repair",
                       "directory": "/tmp/pkg/revised",
                       "documents": [{"file": old}]},
    }
    pp._remap_retokenized_paths(
        rec, dirp, {old: new},
        extra_path_map={"/tmp/pkg/revised": "/tmp/pkg/revised_postrepair"})
    check("F08 every path/document-bearing field is remapped",
          rec["captions"]["captions"][0]["document"] == new
          and rec["residual"]["unsourced_examples"][0]["document"] == new
          and rec["backfill"]["stale_compiled_pdf_left_out"] == [new]
          and rec["document_set"]["missing"] == [new]
          and rec["handoff_readme"]["path"] == new
          and rec["format_fix"]["documents"][0]["file"] == new,
          str(rec))
    check("F08 the renamed package directory prefix is remapped",
          rec["format_fix"]["directory"] == "/tmp/pkg/revised_postrepair",
          str(rec["format_fix"].get("directory")))
    src = inspect.getsource(pp.postcheck_revision_repair)
    check("F08 repair artifacts are labelled with the repair run id",
          'check["id"] = rec.get("id")' in src, "")


# --------------------------------------------------------------- F09
def test_f09_stale_derived_outputs():
    print("\n== F09: stale candidate PDF is removed and retained BBL follows the token ==")
    root = scratch("fb_f09_")
    pre, post = root / "prerepair", root / "postrepair"
    pre.mkdir(); post.mkdir()
    old = "0xbbbbbbbbbbbb"
    new = "0xaaaaaaaaaaaa"
    write(pre / f"paper-{old}.tex", "old source\n")
    write(post / f"paper-{new}.tex", "new source\n")
    write(pre / f"paper-{old}.bib", "@article{x}\n")
    write(post / f"paper-{new}.bib", "@article{x}\n")
    write(pre / f"paper-{old}.bbl", "BIB\n")
    write(post / f"paper-{old}.bbl", "BIB\n")
    write(pre / f"paper-{old}.pdf", b"%PDF-STALE")
    write(post / f"paper-{old}.pdf", b"%PDF-STALE")
    warns = []
    out = pp.reconcile_derived_outputs_after_token(post, pre, warns)
    names = sorted(p.name for p in post.iterdir())
    check("F09 the stale pre-repair PDF is not shipped",
          not (post / f"paper-{old}.pdf").exists()
          and f"paper-{old}.pdf" in out.get("removed", [])
          and any(f"paper-{old}.pdf" in w and "STALE DERIVED OUTPUT" in w for w in warns),
          str((names, warns)))
    check("F09 the unchanged BBL is re-tokenized with the editable source",
          not (post / f"paper-{old}.bbl").exists()
          and (post / f"paper-{new}.bbl").is_file()
          and out.get("renamed", {}).get(f"paper-{old}.bbl") == f"paper-{new}.bbl",
          str((names, out)))
    check("F09 no pre-repair-token derived output remains",
          not any(old in n for n in names), str(names))


# --------------------------------------------------------------- F10
def test_f10_stdin_feed_closes_on_error():
    print("\n== F10: the prompt feeder always closes the agent stdin pipe ==")
    src = inspect.getsource(pp._execute_attempt_raw)
    feed = src[src.index("def _feed"):src.index("feeder.start")]
    fin = feed[feed.index("finally:"):]
    check("F10 the feeder closes proc.stdin in a finally block",
          "finally:" in feed and "proc.stdin.close()" in fin, feed[:400])


# --------------------------------------------------------------- F11
def test_f11_prefixed_counter_protection():
    print("\n== F11: prefixed figure/table/data names keep their own numbers ==")
    protected = ["Supplementary-Table-1.tex", "Supp-Table-1.tex",
                 "manuscript-Table-1.tex", "source-data-1.tsv",
                 "Extended-Data-2.csv"]
    check("F11 prefixed identity names are not incremented",
          all(pp._increment_counter_name(n) is None for n in protected),
          str([(n, pp._increment_counter_name(n)) for n in protected]))
    check("F11 ordinary manuscript/package counter names still advance",
          pp._increment_counter_name("cnb-11-2-mainText.tex") == "cnb-12-2-mainText.tex"
          and pp._increment_counter_name("submit-cnb-11-2-x.pdf") == "submit-cnb-12-2-x.pdf"
          and pp._increment_counter_name("cnb-11-2-data.tex") == "cnb-12-2-data.tex")


# --------------------------------------------------------------- F13
def test_f13_published_document_roles():
    print("\n== F13: publication remaps carried document role paths and rebuilds the registry ==")
    old = "submit-cnb-60-2-mainText-0x1b21b209af2b.md"
    new = "submit-cnb-61-2-mainText-0x1b21b209af2b.md"
    ctx = SimpleNamespace(
        cfg={"documents": {"manifest_version": 1, "items": [
            {"path": "submit-cnb-60-2-mainText.md", "role": "main_manuscript",
             "submission": True}]}},
        state={})
    try:
        report = pp._remap_published_document_roles(
            ctx, {"file_map": {old: new}})
        item = ctx.cfg["documents"]["items"][0]
        check("F13 the carried path advances and the in-memory registry follows",
              item["path"] == "submit-cnb-61-2-mainText.md"
              and report.get("changed") is True
              and pp.declared_document_role(new) == ("main_manuscript", True),
              str((item, report, pp.declared_document_role(new))))
    finally:
        pp.configure_document_roles({})


# --------------------------------------------------------------- F18/F19/F51
def test_f18_f19_audit_gaps():
    print("\n== F18/F19: on-with-both-judged is enabled; explicit off states are named ==")
    cfg = {
        "champion_audit": "on-with-both-judged",
        "revision_audit_chain": "on-with-both-judged",
        "review_finding_filtering": "on", "concern_audit": "on",
        "response_audit": "on", "template_audit": "on-with-both-judged",
        "rewrite_audit": "on-with-both-judged",
        "integrate_audit": "on-with-both-judged",
        "config_audit": "on-with-both-judged",
        "add_venue_audit": "on-with-both-judged",
        "response_draft_audit": "on-with-both-judged",
        "feedback_audit": "on-with-both-judged"}
    ctx = SimpleNamespace(cfg=dict(cfg), state={})
    gaps = pp.deliverable_audit_gaps(ctx)
    check("F18 an on-with-both-judged audit is not reported as disabled",
          not any("disabled at setup" in g for g in gaps), str(gaps))
    ctx.cfg["champion_audit"] = "off"
    ctx.cfg["review_finding_filtering"] = "off"
    off_gaps = pp.deliverable_audit_gaps(ctx)
    check("F19/F51 explicit off champion/review-filtering states are named gaps",
          any("champion audit" in g and "off" in g for g in off_gaps)
          and any("review-finding filtering" in g for g in off_gaps),
          str(off_gaps))


# --------------------------------------------------------------- F20
def test_f20_cr_winning_decision_row():
    print("\n== F20: a cr-winning decision resolves the repaired champion stats ==")
    stored = {
        "champion": "cr", "champion_rep": "cr",
        "post_repair": {
            "applied": True, "final_champion": "cr", "pre_champion": "a2",
            "post_champion": "cr",
            "aggregate": {"stats": {
                "a2": {"n": 2, "median": -1.0, "mean": -1.0, "iqr": 0.0},
                "cr": {"n": 2, "median": 1.0, "mean": 1.0, "iqr": 0.0}}}}}
    agg = {"field": ["orig", "a1", "a2"],
           "stats": {"orig": {}, "a1": {}, "a2": {"median": -1.0}}}
    row = pp.decision_champion_row(agg, stored)
    check("F20 the decision champion row merges cr's post-repair stats",
          row.get("median") == 1.0 and row.get("mean") == 1.0, str(row))
    src = (WS / "paper_pipeline_parts" / "p12_conflicts_decide.py").read_text(
        encoding="utf-8")
    check("F20 the dedicated champion_post_repair record carries aggregate/selection",
          '"reason", "judge_run_ids", "aggregate", "selection"' in src, "")


# --------------------------------------------------------------- F21/F22
def test_f21_f22_champion_stage_selection_and_postchecks():
    print("\n== F21/F22: champion stages are selectable and have real postcheck/rebuild ==")
    for token in ("r1_champion_audit", "r1_champion_repair", "r1_post_repair_judge",
                  "champion_audit", "champion_repair", "post_repair_judge"):
        try:
            sp = pp.parse_only_spec(token)
            ok = sp is not None and sp.label() == token
            err = "" if ok else str(sp)
        except SystemExit as exc:
            ok, err = False, f"SystemExit {exc}"
        check(f"F21 --only accepts {token}", ok, err)
    # The solo champion-audit path derives the field and calls the chain.
    # build_field always includes the pristine original and may include pinned
    # ids from earlier rounds; those are not round-local fresh ids (R01).
    calls = []
    ctx = SimpleNamespace(
        cfg={"champion_audit": "on"}, state={}, save_state=lambda: None,
        round_rec=lambda r: {"status": "pending"},
        run=lambda rid: {"status": "done"} if rid in
        (pp.rid_for_fresh(1, "a2"), pp.rid_for_fresh(1, "a2r"),
         pp.rid_for_fresh(2, "a1")) else None)
    with mock.patch.object(pp, "round_produced_ids",
                           return_value=["a2", "a2r"]), \
            mock.patch.object(pp, "build_field",
                              return_value=([{"id": "orig"}, {"id": "a2"},
                                             {"id": "a2r"}], [])), \
            mock.patch.object(pp, "aggregate_round",
                              return_value={"stats": {
                                  "orig": {"complete": True},
                                  "a2": {"complete": True},
                                  "a2r": {"complete": True}}}), \
            mock.patch.object(pp, "select_champion",
                              return_value={"champion": "a2"}), \
            mock.patch.object(pp, "champion_audit_chain",
                              side_effect=lambda *a, **k: calls.append(a) or
                              {"post_champion": None}):
        ok = pp.run_selected_champion_stages(
            ctx, 1, ["champion_audit"], cmd=["stub"], timeout=1, retries=0,
            retry_backoff=0, retry_backoff_max=0)
    check("F21 run_selected_champion_stages drives the selected audit stage on a real field (orig included)",
          ok is True and len(calls) == 1, str(calls))
    # Round > 1: an earlier round's pin is not a round-local fresh id either.
    with mock.patch.object(pp, "round_produced_ids", return_value=["a1"]), \
            mock.patch.object(pp, "build_field",
                              return_value=([{"id": "orig"}, {"id": "a2"},
                                             {"id": "a1"}], [])), \
            mock.patch.object(pp, "aggregate_round",
                              return_value={"stats": {
                                  "orig": {"complete": True},
                                  "a2": {"complete": True},
                                  "a1": {"complete": True}}}), \
            mock.patch.object(pp, "select_champion",
                              return_value={"champion": "a1"}), \
            mock.patch.object(pp, "champion_audit_chain",
                              side_effect=lambda *a, **k: calls.append(a) or
                              {"post_champion": None}):
        ok2 = pp.run_selected_champion_stages(
            ctx, 2, ["champion_audit"], cmd=["stub"], timeout=1, retries=0,
            retry_backoff=0, retry_backoff_max=0)
    check("F21 a pinned field member in round 2 is not treated as a fresh run",
          ok2 is True and len(calls) == 2, str(calls))
    # F22: the handlers are real functions and reject a missing deliverable.
    root = scratch("fb_f22_")
    sb = root / "runs" / "r1_champion_audit"
    sb.mkdir(parents=True)
    class FakeCtx:
        def __init__(self):
            self.root = root
            self.cfg = {}
            self.state = {"runs": {}}
        def sandbox_of(self, rec):
            return self.root / "runs" / rec["id"]
        def run(self, rid):
            return self.state["runs"].get(rid)
    fctx = FakeCtx()
    rec_a = {"id": "r1_champion_audit", "kind": "champion_audit", "round": 1,
             "sandbox": "runs/r1_champion_audit"}
    ok_a, errs_a, _w, _ = pp.POSTCHECK_HANDLERS["champion_audit"](fctx, rec_a)
    check("F22 champion_audit postcheck fails when its deliverable/prompt is missing",
          ok_a is False and any("missing" in e for e in errs_a), str(errs_a))
    write(sb / "CHAMPION_AUDIT_PROMPT.md", "audit\n")
    write(sb / "champion" / "m.md", "body\n")
    write(sb / "_pipeline_done.json", json.dumps({
        "stage": "champion_audit", "run_id": "r1_champion_audit",
        "status": "complete"}))
    ok_missing, errs_missing, _w, _ = pp.POSTCHECK_HANDLERS["champion_audit"](fctx, rec_a)
    check("F13 champion_audit postcheck requires a non-empty write_quality receipt",
          ok_missing is False and any("write_quality" in e for e in errs_missing),
          str(errs_missing))
    _wq_a = {"status": "done", "role": "champion_audit",
             "artifact_digest": pp._write_owned_digest(sb / "champion"),
             "audited_digest": pp._write_owned_digest(sb / "champion")}
    _wq_a["_pipeline_receipt_mac"] = pp._write_receipt_mac(_wq_a, sb)
    rec_a["write_quality"] = _wq_a
    ok_a, errs_a, _w, _ = pp.POSTCHECK_HANDLERS["champion_audit"](fctx, rec_a)
    check("F22 champion_audit postcheck accepts a complete deliverable with its receipt",
          ok_a is True and not errs_a, str(errs_a))
    rec_r = {"id": "r1_champion_repair", "kind": "champion_repair", "round": 1,
             "sandbox": "runs/r1_champion_repair",
             "champion_audit_run": "r1_champion_audit"}
    ok_r, errs_r, _w, _ = pp.POSTCHECK_HANDLERS["champion_repair"](fctx, rec_r)
    check("F22 champion_repair postcheck fails when its deliverable is missing",
          ok_r is False and any("missing" in e for e in errs_r), str(errs_r))
    check("F22 champion rebuild handlers are real callables, not no-ops",
          callable(pp.REBUILD_HANDLERS["champion_audit"])
          and callable(pp.REBUILD_HANDLERS["champion_repair"])
          and "lambda" not in str(pp.REBUILD_HANDLERS["champion_audit"]))


# --------------------------------------------------------------- F23
def test_f23_prompt_arithmetic():
    print("\n== F23: the repair judge prompt matches derived_comparison_score ==")
    src = (WS / "paper_pipeline_parts" / "p06_postchecks.py").read_text(encoding="utf-8")
    check("F23 the prompt no longer claims one CRITICAL row reaches +-4",
          "a CRITICAL row +-4" not in src and "CRITICAL row contributes 3" in src
          and "two CRITICAL rows" in src, "")


# --------------------------------------------------------------- F24-F31, F49/F50
def test_docs_and_prompts():
    print("\n== F24-F31/F49/F50: ranking/doc/prompt contracts match the code ==")
    ranking = (WS / "paper_pipeline_parts" / "ranking.py").read_text(encoding="utf-8")
    readme = (WS / "README.md").read_text(encoding="utf-8")
    evid = (WS / "docs/agent-policy/evidence-and-selection.md").read_text(encoding="utf-8")
    agents = (WS / "AGENTS.md").read_text(encoding="utf-8")
    hist = (WS / "revision_history/REV_HISTORY.md").read_text(encoding="utf-8")
    p03 = (WS / "paper_pipeline_parts" / "p03_prompts.py").read_text(encoding="utf-8")
    p07 = (WS / "paper_pipeline_parts" / "p07_stage_quality_journal.py").read_text(encoding="utf-8")
    p10 = (WS / "paper_pipeline_parts" / "p10_reports.py").read_text(encoding="utf-8")
    check("F24 the ranking docstring says IQR ascending",
          "IQR ascending" in ranking and "IQR desc" not in ranking)
    low = pp.champion_sort_key({"median": 1, "mean": 1, "burden": 0, "iqr": 0,
                                "digest": "a"})
    high = pp.champion_sort_key({"median": 1, "mean": 1, "burden": 0, "iqr": 1,
                                 "digest": "a"})
    check("F24 champion_sort_key sorts IQR ascending", low < high, (low, high))
    check("F25 README's selection paragraph describes the median-first key",
          "ordered defect census" not in readme
          and "median** descending → **mean** descending" in readme
          and "raw severity **burden** ascending" in readme)
    check("F26 policy states the champion default and three-valued switch",
          "`on-with-both-judged`" in evid
          and "`--<stage>-audit on|off|on-with-both-judged`" in evid)
    check("F27 AGENTS states the champion default and three-valued switch",
          "`--champion-audit` defaults to `on-with-both-judged`" in agents
          and "`--<stage>-audit on|off|on-with-both-judged`" in agents)
    check("F28 REV_HISTORY drops removed CLI commands and retired ranking text",
          "set-tiebreak-defect-floor" not in hist and "set-dedup-mode" not in hist
          and "median-first" in hist)
    check("F29 active prompts name the median-first key, not the issue census",
          "leading comparator is the panel's own issue census" not in p03
          and p03.count("median desc -> mean desc -> raw") >= 3, "")
    check("F30 retired location-dedup rule and comments are gone",
          not hasattr(pp, "DEDUP_LOCATION_JUDGE_RULE")
          and "DEDUP_LOCATION_JUDGE_RULE" not in p03
          and "ISSUE-LOCATION RULE" not in p07)
    check("F31 report docstrings no longer claim the census leads or dedup is active",
          "The selection's LEADING comparator" not in p10
          and "OPT-IN `dedup_mode`" not in p10
          and "compatibility columns" in p10)
    p49 = (WS / ".paper_test" / "test_debug_2026_1010.py").read_text(encoding="utf-8")
    check("F49 the stale census_prefix_total test is rewritten and run",
          "pp.census_prefix_total" not in p49
          and '("census_prefix_total"' in p49)
    p50 = (WS / ".paper_test" / "test_fix_bugs_20261219_wave1.py").read_text(
        encoding="utf-8")
    check("F50 the F24 test label describes the retired dedup mode",
          "default dedup_mode=location" not in p50
          and "retired location dedup mode" in p50)


# --------------------------------------------------------------- F37
def test_f37_mcp_closes_pipes():
    print("\n== F37: an MCP stdio call closes the server stdout/stderr pipes ==")
    root = scratch("fb_f37_")
    server = root / "srv.py"
    write(server,
          "import json, sys\n"
          "for line in sys.stdin:\n"
          "    line=line.strip()\n"
          "    if not line.startswith('{'): continue\n"
          "    msg=json.loads(line)\n"
          "    m=msg.get('method')\n"
          "    if m=='initialize':\n"
          "        print(json.dumps({'jsonrpc':'2.0','id':msg.get('id'),"
          "'result':{'protocolVersion':'2025-06-18','capabilities':{},"
          "'serverInfo':{'name':'stub','version':'1'}}}),flush=True)\n"
          "    elif m=='tools/call':\n"
          "        print(json.dumps({'jsonrpc':'2.0','id':msg.get('id'),"
          "'result':{'content':[]}}),flush=True)\n")
    rep = {}
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always", ResourceWarning)
        rep = pp.mcp_stdio_tool_call(
            {"command": sys.executable, "args": [str(server)]}, "t", {}, timeout=20)
        gc.collect()
    unclosed = [str(w.message) for w in seen
                if issubclass(w.category, ResourceWarning)
                and "unclosed file" in str(w.message)]
    check("F37 the MCP call succeeds and leaks no unclosed pipe",
          rep.get("ok") is True and not unclosed, str((rep, unclosed)))


# --------------------------------------------------------------- F38
def test_f38_staging_dir_cleanup():
    print("\n== F38: a staging-setup failure leaves no template temp directory behind ==")
    root = scratch("fb_f38_")
    store = root / "profiles"
    store.mkdir()
    profile = SimpleNamespace(
        data={"sources": {"word_templates": "https://example.invalid/t.zip"}})
    real_safe_mkdir = pp.safe_mkdir

    def boom_off(path):
        if str(path).endswith(".official"):
            raise OSError("simulated staging mkdir failure")
        return real_safe_mkdir(path)

    raised = False
    try:
        with mock.patch.object(pp, "safe_mkdir", side_effect=boom_off):
            pp.fetch_official_templates("frontiers-in-immunology", store, profile)
    except OSError:
        raised = True
    leftovers = [p.name for p in store.iterdir()]
    check("F38 the failure propagates and no mkdtemp staging directory remains",
          raised and not any(n.startswith(".frontiers-in-immunology.official")
                             for n in leftovers), str(leftovers))


# --------------------------------------------------------------- R02
def test_r02_anonymity_gaps_group_by_source():
    print("\n== R02: one source seen in two judge views counts as one distinct file ==")
    ctx = SimpleNamespace(
        root=scratch("fb_r02_"), cfg={},
        state={"judge_salt": "s" * 32, "runs": {},
               "view_transform_warnings": {
                   "1:orig:aaaa": ["submit-supp.docx (judge view f0005.docx): embedded part "
                                   "'word/media/image1.emf' could not be made anonymous; "
                                   "it was blanked in the judge view"],
                   "1:wstruct1:bbbb": ["submit-supp.docx (judge view f0003.docx): embedded part "
                                 "'word/media/image1.emf' could not be made anonymous; "
                                 "it was blanked in the judge view"]}})
    cert = {"notes": []}
    pp.record_anonymity_gaps(ctx, cert)
    gaps = cert.get("anonymity_gaps") or {}
    note = str((cert.get("notes") or [""])[-1])
    check("R02 anonymity_gaps keys group by source file, not judge view",
          list(gaps) == ["submit-supp.docx"]
          and len(gaps.get("submit-supp.docx") or []) == 2,
          str(gaps))
    check("R02 anonymity summary reports one distinct source file with two content gaps",
          "1 distinct file(s)" in note and "2 content gap(s)" in note, note)


# --------------------------------------------------------------- R03
def test_r03_filtered_census_docstring_matches_no_dedup():
    print("\n== R03: census_from_filtered_rows docstring describes the raw no-dedup contract ==")
    doc = pp.census_from_filtered_rows.__doc__ or ""
    check("R03 the docstring no longer claims a per-(session, version) dedup key",
          "per-(session, version) key" not in doc
          and "raw no-dedup counts" in doc
          and "every filed row counts" in doc, doc)


def main():
    tests = [
        test_f02_unwritable_state_dir_uses_writable_key_location,
        test_f05_tex_parsers_agree_on_comment_verbatim_endinput,
        test_f06_revision_token_standalone_fallback_has_readme_to_complete,
        test_f08_seven_hex_attachment_names_keep_identity,
        test_f09_replace_manual_todo_table_uses_validated_rows,
        test_f11_non_dict_open_items_does_not_crash,
        test_f12_string_valued_list_fields_not_split_per_character,
        test_f13_selfcheck_validates_response_draft_and_repairs,
        test_f14_selfcheck_validates_tex_and_all_package_kinds,
        test_f16_removed_files_cannot_exempt_mandatory_or_evidence,
        test_f17_failed_archive_preserves_and_resolves_sidecars,
        test_f18_pointer_appends_use_no_follow_helper,
        test_f19_unreadable_stage_checklist_is_an_error,
        test_f20_checklist_inventory_not_suppressed_by_status_counts,
        test_f21_symlinked_or_unreadable_policy_checklist_fails_closed,
        test_f23_prompt_visual_template_caveat_is_accepted,
        test_f26_later_archive_record_does_not_inherit_prior_outcome,
        test_f28_judge_metadata_validated_for_both_kinds_and_guarded,
        test_f29_agent_stages_repair_verify_is_withholding,
        test_f30_reconcile_donor_collisions_does_not_overwrite_unreadable_target,
        test_f31_pkg23_non_docx_main_records_coverage_gap,
        test_f32_pkg14_image_only_letter_pdf_records_gap,
        test_f33_pkg12_unparseable_cell_is_a_gap_not_clean,
        test_f35_pkg12_reads_markdown_pipe_tables,
        test_f38_reviewer_directed_scan_bounded_with_gap,
        test_f39_manual_reconcile_warns_when_no_inventory_source_exists,
        test_f42_unreadable_readme_is_reported_as_unreadable,
        test_f46_manifest_record_problems_handles_non_object_decision,
        test_f47_pkg18_reads_capitalized_tsv_headers,
        test_repair_r01_selfcheck_still_validates_markers_for_journal_kinds,
        test_repair_r02_final_clean_readme_survives_non_dict_open_items,
        test_repair_r03_pkg12_ignores_prose_pipes_outside_tables,
        test_repair_r04_reviewer_scan_records_symlink_gap,
        test_repair_r05_donor_collision_error_is_surfaced_as_warning,
        test_f06_setup_warning,
        test_f07_move_failed_sandbox_paths,
        test_f08_remap_retokenized_records,
        test_f09_stale_derived_outputs,
        test_f10_stdin_feed_closes_on_error,
        test_f11_prefixed_counter_protection,
        test_f13_published_document_roles,
        test_f18_f19_audit_gaps,
        test_f20_cr_winning_decision_row,
        test_f21_f22_champion_stage_selection_and_postchecks,
        test_f23_prompt_arithmetic,
        test_docs_and_prompts,
        test_f37_mcp_closes_pipes,
        test_f38_staging_dir_cleanup,
        test_r02_anonymity_gaps_group_by_source,
        test_r03_filtered_census_docstring_matches_no_dedup,
    ]
    try:
        for fn in tests:
            try:
                fn()
            except Exception as exc:                               # noqa: BLE001
                check(f"{fn.__name__} raised", False,
                      f"{type(exc).__name__}: {exc}")
    finally:
        cleanup()
    if FAILS:
        print(f"\n{len(FAILS)} CHECK(S) FAILED: {', '.join(FAILS)}")
        return 1
    print("\nALL 2026-12-24 VERIFIED WAVE 1 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
