#!/usr/bin/env python3
"""Regression checks for the 2026-12-17 fix-bugs wave 1 candidates.

Covers the true-positive candidates F01, F03, F06, F07, F11, F14, F16,
F18, F20, F21 and F22.

Run:  conda run -n paper-refine-test python \
          .paper_test/test_fix_bugs_20261217_wave1.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(WS))
sys.path.insert(0, str(WS / "agent-common"))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("fixbugs_20261217_pp", WS / "paper_refine_pipeline.py")
fmt = _load("fixbugs_20261217_fmt", WS / "paper_docx_format.py")

FAILS = []
TMPDIRS = []
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix):
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def write(p, content):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, (dict, list)):
        p.write_text(json.dumps(content), encoding="utf-8")
    elif isinstance(content, bytes):
        p.write_bytes(content)
    else:
        p.write_text(str(content), encoding="utf-8")
    return p


def make_docx(path, paragraphs):
    """paragraphs: list of (text, style_or_None)."""
    body = []
    for text, style in paragraphs:
        ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
        body.append(f"<w:p>{ppr}<w:r><w:t>{text}</w:t></w:r></w:p>")
    xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           f'<w:document xmlns:w="{W_NS}"><w:body>{"".join(body)}'
           '</w:body></w:document>')
    write(Path(path), b"")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)
    return Path(path)


def para_styles(xml):
    out = []
    for m in re.finditer(r"<w:p\b[\s\S]*?</w:p>", xml):
        block = m.group(0)
        st = re.search(r'<w:pStyle w:val="([^"]+)"', block)
        text = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", block))
        out.append((text, st.group(1) if st else None))
    return out


# ---------------------------------------------------------------- F01
def test_f01_front_matter_gate():
    print("\n== F01: front-matter pass does not stamp body prose ==")
    xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           f'<w:document xmlns:w="{W_NS}"><w:body>'
           "<w:p><w:r><w:t>Extended scope statement</w:t></w:r></w:p>"
           "<w:p><w:r><w:t>We implement the approach as NeoHeteroclitic, a publicly "
           "available extension of our pipeline that ranks peptides for presentation.</w:t>"
           "</w:r></w:p>"
           "</w:body></w:document>")
    roles = {"title": "Title", "author": "AuthorList",
             "headings": {1: "Heading1"}, "max_heading_level": 2}
    out, info = fmt._front_matter_styles(xml, roles, "")
    styles = dict(para_styles(out))
    body = ("We implement the approach as NeoHeteroclitic, a publicly available "
            "extension of our pipeline that ranks peptides for presentation.")
    check("F01 a body-prose paragraph is not restyled as AuthorList",
          styles.get(body) != "AuthorList", str(styles))
    check("F01 a body-only enclosure's heading is not styled Title",
          styles.get("Extended scope statement") != "Title"
          and info.get("title") is False, f"{styles} info={info}")
    # A genuine manuscript front matter still receives the template styles.
    man = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           f'<w:document xmlns:w="{W_NS}"><w:body>'
           "<w:p><w:r><w:t>A manuscript title</w:t></w:r></w:p>"
           "<w:p><w:r><w:t>Ann Author, Bob Author</w:t></w:r></w:p>"
           "</w:body></w:document>")
    out2, info2 = fmt._front_matter_styles(man, roles, "")
    st2 = dict(para_styles(out2))
    check("F01 a real title/author block is still styled",
          st2.get("A manuscript title") == "Title"
          and st2.get("Ann Author, Bob Author") == "AuthorList",
          f"{st2} info={info2}")


# ---------------------------------------------------------------- F03
def test_f03_intentional_removal():
    print("\n== F03: recorded intentional removal is not backfilled ==")
    root = scratch("fb_f03_")
    sb = root / "sb"
    base, rev = sb / "base", sb / "revised"
    write(base / "submit" / "Figure1.png", b"png-bytes")
    write(base / "submit" / "Figure1.jpg", b"jpg-duplicate")
    write(base / "submit" / "main.md", "# main\n")
    write(rev / "submit" / "Figure1.png", b"png-bytes")
    write(rev / "submit" / "main.md", "# main\n")
    write(rev / "revision_report.json", {
        "rows": [],
        "removed_files": [{"file": "submit/Figure1.jpg", "finding": "F-023",
                           "reason": "duplicate format removed under the finding"}]})
    ctx = SimpleNamespace(sandbox_of=lambda rec: sb)
    rec = {"id": "r1_a2_revise", "kind": "revise", "round": 1}
    warns = []
    info = pp.backfill_missing_files(ctx, rec, [(base, "", ())], warns)
    check("F03 the declared removed file is NOT restored",
          not (rev / "submit" / "Figure1.jpg").exists(),
          str((rev / "submit").glob("*")))
    check("F03 the backfill records the deliberate removal",
          "submit/Figure1.jpg" in (info.get("deliberately_removed") or []),
          str(info))
    # Without a declaration the recovery layer still restores a dropped file.
    write(base / "submit" / "Figure2.png", b"png-2")
    info2 = pp.backfill_missing_files(ctx, rec, [(base, "", ())], [])
    check("F03 an unrecorded dropped base file is still restored",
          (rev / "submit" / "Figure2.png").is_file(), str(info2))


# ---------------------------------------------------------------- F06
def test_f06_merge_not_added():
    print("\n== F06: a merged sentence's values are not reported as added ==")
    root = scratch("fb_f06_")
    b, c = root / "b", root / "c"
    write(b / "main.md",
          "Alpha pathway measure was 10 units in batch one. "
          "Beta pathway measure was 20 units in batch two.\n")
    write(c / "main.md",
          "Alpha pathway measure was 10 units in batch one and beta pathway measure "
          "was 20 units in batch two.\n")
    probs = pp.fact_preservation_problems(b, c, "rewrite")
    check("F06 merging two base sentences does not claim the second value was added",
          not any("added 20" in p for p in probs), str(probs)[:300])
    # R02: merging while correcting 10 -> 20 (the merged sibling's value) is
    # still an in-place correction, not a lost fact.
    b2, c2 = root / "b2", root / "c2"
    write(b2 / "main.md",
          "Alpha pathway measure was 10 units in batch one. "
          "Beta pathway measure was 20 units in batch two.\n")
    write(c2 / "main.md",
          "Alpha pathway measure was 20 units in batch one and beta pathway measure "
          "was 20 units in batch two.\n")
    probs2 = pp.fact_preservation_problems(b2, c2, "rewrite")
    check("R02 a merged-sentence value correction is not reported as a lost fact",
          probs2 == [], str(probs2)[:400])


# ---------------------------------------------------------------- F07
def test_f07_split_line_drift():
    print("\n== F07: a split sentence survives line-number drift ==")
    root = scratch("fb_f07_")
    b, c = root / "b", root / "c"
    base = (
        "Earlier paragraph was edited and grew here.\n\n"
        "For real cancer data, we used the ACT dataset from eight tumor samples "
        "(TN1-TN8) and four breast cancer cell-line samples (six sequencing libraries) "
        "generated by ACT scWGS (labeled in Fig. 3d by their library identifiers "
        "MDAMB231c28, MDAMB231c8, MDAMB231_popp31, mb157, BT20, and mb453), with "
        "1,024 to 2,400 evaluable cells per sample (counting each sample's runs together).\n")
    cand = (
        "Earlier paragraph was edited and grew here.\n\n"
        "Extra inserted paragraph that shifts the line number down.\n\n"
        "For real cancer data, we used the ACT dataset from eight tumor samples "
        "(TN1-TN8) and four breast cancer cell-line samples (six sequencing libraries) "
        "generated by ACT scWGS (labeled in Fig. 3d by their library identifiers "
        "MDAMB231c28, MDAMB231c8, MDAMB231_popp31, mb157, BT20, and mb453). "
        "Each sample had 1,024 to 2,400 evaluable cells (counting each sample's runs together).\n")
    write(b / "main.md", base)
    write(c / "main.md", cand)
    probs = pp.fact_preservation_problems(b, c, "rewrite")
    check("F07 the split sibling is rescued after the paragraph shifts lines",
          not any("lost 1,024" in p or "lost 2,400" in p for p in probs),
          str(probs)[:300])


# ---------------------------------------------------------------- F11
M30_HEADER = ("| # | document | kind | number | unit | sentence | candidate producer | "
              "producer summary | seed check | disposition |\n|---|---|---|---|---|---|---|---|---|---|\n")


def _m30_row(n, disposition=""):
    return (f"| {n} | main.md | body | {n} | cm | the height is {n} | raw-data/plot.csv | "
            f"3 values | read the column | {disposition} |\n")


def test_f11_selfcheck_parity():
    print("\n== F11: selfcheck covers M30 and integrate ledger error families ==")
    root = scratch("fb_f11_")
    runs = root / "runs"
    review = runs / "r1_guided_review"
    write(review / "guided_review" / "findings.json", {"findings": [
        {"id": "F-013", "check": "M30", "location": "Results",
         "severity": "Major", "evidence": "written value vs producer"}]})
    write(root / "pipeline_config.json",
          {"rounds": 1, "judges": 1, "venue": "generic", "guided_review": "on"})
    runs_state = {
        "r1_guided_review": {"id": "r1_guided_review", "kind": "guided_review",
                             "round": 1, "status": "done",
                             "sandbox": "runs/r1_guided_review"},
        "r1_i1": {"id": "r1_i1", "kind": "integrate", "round": 1,
                  "status": "pending", "sandbox": "runs/r1_i1",
                  "other_ids": ["d1"]},
        "r1_wstruct1": {"id": "r1_wstruct1", "kind": "rewrite", "round": 1,
                  "status": "pending", "sandbox": "runs/r1_wstruct1"},
    }
    write(root / "state.json", {"version": 3, "runs": runs_state, "rounds": {},
                                "pinned": [], "log": [], "config": {}})
    lang = ("# language pass\n\n| step | rows changed | note |\n|---|---|---|\n"
            + "".join(f"| L{i} | 0 | none |\n" for i in range(1, 12)))
    # integrate sandbox with an undisposed M30 ledger and ledger errors.
    sb = runs / "r1_i1"
    pkg = sb / "integrated"
    write(pkg / "manuscript.md", "# main\n")
    write(pkg / "work" / "R6_language.md", lang)
    write(sb / "work" / "M30_hierarchy_reconciliation.md",
          "# M30\n\n" + M30_HEADER + _m30_row(1))
    write(sb / "others" / "d1" / "manuscript.md", "# donor\n")
    write(pkg / "DIFF_LEDGER.md",
          "| donor | artifact | size | finding effect | verdict | revalidated |\n"
          "|---|---|---|---|---|---|\n"
          "| wsent1 | before/after | small |  | keep-self | confirmed |\n")
    write(sb / "_pipeline_done.json",
          {"stage": "integrate", "run_id": "r1_i1", "round": 1, "status": "complete"})
    ok, errs, _w = pp.sandbox_selfcheck(sb, "integrate", "r1_i1", 1)
    check("F11 integrate selfcheck runs the M30 ledger gate",
          any("M30_hierarchy_reconciliation.md" in e and
              ("EMPTY" in e or "disposition" in e.lower()) for e in errs),
          str(errs)[:500])
    check("F11 integrate selfcheck reports absent donors",
          any("does not name donor" in e and "d1" in e for e in errs), str(errs)[:500])
    check("F11 integrate selfcheck reports missing finding-effect cells",
          any("finding effect" in e for e in errs), str(errs)[:500])
    # rewrite sandbox with an undisposed M30 ledger
    sbw = runs / "r1_wstruct1"
    write(sbw / "rewritten" / "manuscript.md", "# main\n")
    write(sbw / "rewritten" / "REWRITE_REPORT.md", "Level: sentence\n\nReport.\n")
    write(sbw / "rewritten" / "work" / "R6_language.md", lang)
    write(sbw / "work" / "M30_hierarchy_reconciliation.md",
          "# M30\n\n" + M30_HEADER + _m30_row(1))
    write(sbw / "_pipeline_done.json",
          {"stage": "rewrite", "run_id": "r1_wstruct1", "round": 1, "status": "complete"})
    _okw, errsw, _ww = pp.sandbox_selfcheck(sbw, "rewrite", "r1_wstruct1", 1)
    check("F11 rewrite selfcheck runs the M30 ledger gate",
          any("M30_hierarchy_reconciliation.md" in e for e in errsw),
          str(errsw)[:400])


# ---------------------------------------------------------------- F14
def test_f14_prompt_names_seeded_m30_file():
    print("\n== F14: the M30 prompt names the exact seeded ledger file ==")
    block = pp.evidence_pack_block("stage")
    check("F14 the evidence-pack prompt no longer says 'in your own artifact'",
          "in your own artifact" not in block, block[:200])
    check("F14 the prompt names the seeded M30 file to edit in place",
          "work/M30_hierarchy_reconciliation.md" in block
          and ("seeded file" in block.lower() or "in place" in block.lower()),
          block[-500:])


# ---------------------------------------------------------------- F16
def test_f16_word_owner_files_skipped():
    print("\n== F16: Word owner/lock files are not documents ==")
    root = scratch("fb_f16_")
    make_docx(root / "main.docx", [("Body text.", None)])
    write(root / "~$main.docx", b"\x05lock-bytes")
    write(root / "notes.md", "Body text.\n")
    got = [r["rel"] for r in pp.list_track_files([(root, "", ())], exts=(".docx",))]
    check("F16 list_track_files skips the ~$ Word lock file",
          got == ["main.docx"], str(got))
    info = pp.scan_lengths_in_sources([(root, "", ())])
    check("F16 the length scan does not list the ~$ lock file as unparsed",
          "~$" not in json.dumps(info), str(info.get("unparsed"))[:200])


# ---------------------------------------------------------------- F18
def test_f18_anonymity_summary_wording():
    print("\n== F18: anonymity summary says omitted files were omitted ==")
    ctx = SimpleNamespace(state={"view_transform_warnings": {
        "1:a1:seed": ["raw-data/hpep-v07.zip: metadata could not be blanked; "
                      "omitted from the judge view"]}})
    cert = {"notes": []}
    pp.record_anonymity_gaps(ctx, cert)
    note = cert["notes"][-1]
    check("F18 an omission gap is not described as a file a view carries",
          "omit" in note and "carry file(s)" not in note, note)
    ctx2 = SimpleNamespace(state={"view_transform_warnings": {
        "1:a1:seed": ["main.docx: metadata left as is"]}})
    cert2 = {"notes": []}
    pp.record_anonymity_gaps(ctx2, cert2)
    note2 = cert2["notes"][-1]
    check("F18 a retained-metadata gap is reported distinctly",
          "metadata" in note2 and ("keep" in note2 or "retain" in note2 or "carry" in note2),
          note2)


# ---------------------------------------------------------------- F20
def test_f20_style_only_route():
    print("\n== F20: an explicit style-only plan row is representable and applied ==")
    root = scratch("fb_f20_")
    rel = "main.docx"
    text = "We implement the approach as NeoHeteroclitic, a publicly available extension."
    sb = root / "audit_sb"
    make_docx(sb / "revised" / rel, [(text, "AuthorList")])
    row = {"id": "RP-001", "finding": "F-008", "file": rel,
           "location": "paragraph 1", "wrong": text, "correct": text,
           "basis": "guided_review/findings.json F-008", "operation": "style",
           "edit": "Set the paragraph style of paragraph 1 to Normal, leaving the text byte-identical",
           "evidence": "read word/document.xml paragraph 1 pStyle AuthorList"}
    rep = pp.audit_revision_plan_rows(sb, [row])
    check("F20 an explicit style-only row is confirmed, not dropped",
          rep["rows"][0]["verdict"] == "confirmed", str(rep))
    plain = dict(row)
    plain.pop("operation")
    plain["id"] = "RP-002"
    rep2 = pp.audit_revision_plan_rows(sb, [plain])
    check("F20 an unmarked wrong==correct row is still dropped",
          rep2["rows"][0]["verdict"] == "dropped", str(rep2))
    # Bounded-repair acceptance: visible text identical, style XML changed.
    pre, post = root / "pre", root / "post"
    make_docx(pre / rel, [(text, "AuthorList")])
    make_docx(post / rel, [(text, "Normal")])
    ledger = root / "LEDGER.json"
    write(ledger, {"rows": [{
        "id": "RP-001", "verdict": "confirmed",
        "reason": "re-opened main.docx and verified the paragraph style is now Normal",
        "before": text, "after": text}]})
    try:
        pp._write_repair_check(pre, post, [row], ledger)
        accepted, detail = True, ""
    except Exception as exc:                                    # noqa: BLE001
        accepted, detail = False, str(exc)
    check("F20 the bounded repair accepts the declared style-only change",
          accepted, detail[:300])
    write(post / "REPAIR_LEDGER.json", {"rows": [{
        "id": "RP-001", "verdict": "confirmed",
        "reason": "re-opened main.docx and verified the paragraph style is now Normal",
        "before": text, "after": text}]})
    bad_linear = pp._revised_repair_violations(pre, post, [row], {"RP-001"},
                                               with_reasons=True)
    check("F20 the linear repair audit accepts the declared style-only change",
          bad_linear == {}, str(bad_linear)[:300])
    # R04: a style-only row only authorizes restyling the paragraph it quotes.
    wrong_pre, wrong_post = root / "wrong_pre", root / "wrong_post"
    make_docx(wrong_pre / rel, [("Heading one", "Title"),
                                ("Quoted paragraph two", "AuthorList")])
    make_docx(wrong_post / rel, [("Heading one", "Heading1"),
                                 ("Quoted paragraph two", "AuthorList")])
    wrong_row = dict(row, location="paragraph 2", edit="set paragraph 2 style to Normal",
                     wrong="Quoted paragraph two", correct="Quoted paragraph two")
    wrong_ledger = root / "wrong_ledger.json"
    write(wrong_ledger, {"rows": [{
        "id": "RP-001", "verdict": "confirmed", "reason": "re-opened main.docx and verified",
        "before": "Quoted paragraph two", "after": "Quoted paragraph two"}]})
    bad_wrong = pp._revised_repair_violations(
        wrong_pre, wrong_post, [wrong_row], {"RP-001"}, with_reasons=True)
    check("R04 a style-only row rejects a restyle of an unquoted paragraph",
          bool(bad_wrong) and "quoted paragraph" in str(bad_wrong).lower(),
          str(bad_wrong)[:300])
    try:
        pp._write_repair_check(wrong_pre, wrong_post, [wrong_row], wrong_ledger)
        rejected, detail2 = False, ""
    except Exception as exc:                                    # noqa: BLE001
        rejected, detail2 = True, str(exc)
    check("R04 bounded repair rejects a restyle of an unquoted paragraph",
          rejected and "quoted paragraph" in detail2.lower(), detail2[:300])
    missing_audit = pp.audit_revision_plan_rows(
        root / "empty_sb", [dict(row, file="missing.docx")])
    check("R04 a style-only row naming a missing DOCX is dropped",
          missing_audit["rows"][0]["verdict"] == "dropped", str(missing_audit))
    audit_prompt = pp.REVISION_AUDIT_DIRECTIVES
    repair_prompt = pp.REVISION_REPAIR_DIRECTIVES
    check("F20 the audit prompt documents the style-only row route",
          '"operation": "style"' in audit_prompt or "operation: style" in audit_prompt,
          audit_prompt[-500:])
    check("F20 the repair prompt documents applying style-only rows",
          "style-only" in repair_prompt.lower(), repair_prompt[-500:])


# ---------------------------------------------------------------- F21
def test_f21_premarker_selfcheck():
    print("\n== F21: pre-marker selfcheck can report OK before the marker exists ==")
    root = scratch("fb_f21_")
    sb = root / "runs" / "r1_wstruct1"
    lang = ("# language pass\n\n| step | rows changed | note |\n|---|---|---|\n"
            + "".join(f"| L{i} | 0 | none |\n" for i in range(1, 12)))
    write(sb / "rewritten" / "manuscript.md", "# main\n")
    write(sb / "rewritten" / "REWRITE_REPORT.md", "Level: sentence\n\nReport.\n")
    write(sb / "rewritten" / "work" / "R6_language.md", lang)
    write(sb / "PROMPT.md", "=== THIS ARM'S LEVEL: SENTENCE (sentence-level) ===\n")
    ok, errs, warns = pp.sandbox_selfcheck(sb, "rewrite", "r1_wstruct1", 1)
    check("F21 a complete pre-marker sandbox has no missing-marker ERROR",
          not any("completion marker" in e for e in errs), str(errs)[:300])
    check("F21 the pre-marker selfcheck passes before the marker is written",
          ok, f"errs={errs[:3]} warns={warns[:3]}")
    check("F21 the missing marker is still noted as a warning",
          any("not written yet" in w or "completion marker" in w for w in warns),
          str(warns)[:300])
    # R03: a present marker that is not a JSON object must stay an error, not
    # be downgraded to "not written yet".
    write(sb / "_pipeline_done.json", [])
    ok2, errs2, warns2 = pp.sandbox_selfcheck(sb, "rewrite", "r1_wstruct1", 1)
    check("R03 a present non-object completion marker stays an error",
          not ok2 and any("completion marker" in e for e in errs2),
          f"ok={ok2} errs={errs2[:3]} warns={warns2[:2]}")
    (sb / "_pipeline_done.json").write_text("{bad", encoding="utf-8")
    ok3, errs3, warns3 = pp.sandbox_selfcheck(sb, "rewrite", "r1_wstruct1", 1)
    check("R03 a malformed completion marker is not downgraded to not-written-yet",
          not ok3 and not any("not written yet" in w for w in warns3),
          f"ok={ok3} errs={errs3[:3]} warns={warns3[:2]}")


# ---------------------------------------------------------------- F22
def test_f22_reverify_timing():
    print("\n== F22: a re-verify attempt has its own start time and duration ==")
    old_start = "2026-12-16T20:26:49+00:00"
    rec = {"id": "r1_wstruct1", "kind": "revise", "status": "failed",
           "attempts": 1, "attempts_done": 1,
           "started": old_start, "last_attempt_started": old_start,
           "last_duration": 619.7, "attempts_log": []}
    before = pp.utcnow()
    pp.begin_reverification_attempt(rec)
    pp.record_attempt(None, rec, False, ["postcheck failed"], [],
                      source="re-verify (process failed, artifacts complete)")
    entry = rec["attempts_log"][-1]
    check("F22 the re-verify attempt is numbered as the next attempt",
          entry["attempt"] == 2, str(entry.get("attempt")))
    check("F22 the re-verify attempt does not reuse the prior start time",
          entry["started"] != old_start and entry["started"] >= before,
          f"{entry['started']} vs {before}")
    check("F22 the re-verify attempt does not reuse the prior duration",
          entry["duration"] != 619.7 and 0 <= (entry["duration"] or 0) < 10,
          str(entry["duration"]))


def main() -> int:
    for fn in (test_f01_front_matter_gate, test_f03_intentional_removal,
               test_f06_merge_not_added, test_f07_split_line_drift,
               test_f11_selfcheck_parity, test_f14_prompt_names_seeded_m30_file,
               test_f16_word_owner_files_skipped, test_f18_anonymity_summary_wording,
               test_f20_style_only_route, test_f21_premarker_selfcheck,
               test_f22_reverify_timing):
        try:
            fn()
        except Exception as exc:                                # noqa: BLE001
            check(f"{fn.__name__} raised", False, f"{type(exc).__name__}: {exc}")
    for d in TMPDIRS:
        shutil.rmtree(d, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} CHECK(S) FAILED: {', '.join(FAILS)}")
        return 1
    print("\nALL 2026-12-17 WAVE 1 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
