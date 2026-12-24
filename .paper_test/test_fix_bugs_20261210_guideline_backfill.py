#!/usr/bin/env python3
"""The author-provided instruction is READ-ONLY evidence (contract 2026-12-13).

`setup` may create the default template ONCE when no guideline exists. No
command ever rewrites, adopts or replaces an existing file:

  B01 absent            -> setup creates it 0444 and records it; run/decide
                           report the absence and do NOT create it
  B02 edited            -> refused, the changed bytes stay, the digest is NOT
                           refreshed and pristine_integrity fails
  B03 present + 0666    -> accepted and its write bits are cleared (0444)
  B04 symlink           -> refused, the link is not replaced
  B05 legacy-only       -> the legacy alias is read and no primary is shadowed
  B06 oversized         -> refused before reading
  B07 free-form parser  -> prose/headings/fences/comments are documentation
  B08 unrelated drift   -> still reported

Run:  python3 .paper_test/test_fix_bugs_20261210_guideline_backfill.py
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import types
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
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


spec = importlib.util.spec_from_file_location("paper_gl", WS / "paper_refine_pipeline.py")
pp = importlib.util.module_from_spec(spec)
sys.modules["paper_gl"] = pp
spec.loader.exec_module(pp)

NEW = pp.README_AUTHOR_INSTRUCTION_NAME
OLD = pp.PAPER_REFINE_GUIDELINE_LEGACY_NAMES[0]


def write(root: Path, rel: str, text: str = "x") -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def make_root(tmp: Path, legacy_guideline: str = None,
              guideline: str = None) -> Path:
    """A real setup root, built by the same CLI the operator uses."""
    src = tmp / "source"
    write(src, "submit-main.md", "# Title\n\nBody.\n")
    write(src, "raw-data/data.tsv", "a\n1\n")
    if guideline is not None:
        write(src, NEW, guideline)
    if legacy_guideline is not None:
        write(src, f"raw-data/{OLD}", legacy_guideline)
    root = tmp / "root"
    r = subprocess.run(
        [sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
         "--source", str(src), "--root", str(root), "--rounds", "1",
         "--venue", "generic"],
        capture_output=True, text=True, timeout=300)
    check("B00 setup builds a root", r.returncode == 0, (r.stdout + r.stderr)[-300:])
    return root


def guideline_of(root: Path) -> Path:
    return root / "non-revised" / NEW


def drop_from_manifest(root: Path, rel: str = NEW) -> None:
    path = root / "state.json"
    st = json.loads(path.read_text(encoding="utf-8"))
    files = st["source_manifest"]["files"]
    files.pop(rel, None)
    st["source_manifest"]["count"] = len(files)
    path.write_text(json.dumps(st), encoding="utf-8")


def remove_guideline(root: Path) -> None:
    p = guideline_of(root)
    if p.exists():
        os.chmod(p, 0o644)
        p.unlink()


def integrity(root: Path) -> tuple:
    ctx = pp.Ctx(root)
    ctx.load()
    return pp.pristine_integrity(ctx)


def test_absent_is_never_created_by_run() -> None:
    print("\n== B01 absent -> setup creates once; run/decide never create ==")
    root = make_root(scratch("gl_absent_"))
    check("setup wrote the default template", guideline_of(root).is_file())
    check("the template is read-only",
          (guideline_of(root).stat().st_mode & 0o777) == 0o444,
          oct(guideline_of(root).stat().st_mode & 0o777))
    check("the template is XML with documentation comments",
          guideline_of(root).read_text(encoding="utf-8").lstrip().startswith("<?xml")
          and "<!--" in guideline_of(root).read_text(encoding="utf-8"))
    remove_guideline(root)
    drop_from_manifest(root)
    ok, detail = integrity(root)
    check("a pre-feature root is consistent (no file, no entry)", ok, detail)
    ctx = pp.Ctx(root)
    ctx.load()
    info = pp.ensure_guideline_for_command(ctx, "run")
    check("run reports the absence instead of creating a file",
          info.get("action") == "absent" and not guideline_of(root).exists(), str(info))
    info2 = pp.ensure_paper_refine_guideline(ctx, create=True)
    check("setup's create=True writes and records the template",
          info2.get("action") == "created" and guideline_of(root).is_file(), str(info2))


def test_edited_file_is_refused_not_adopted() -> None:
    print("\n== B02 edited -> refused, bytes kept, digest NOT refreshed ==")
    root = make_root(scratch("gl_edit_"))
    p = guideline_of(root)
    os.chmod(p, 0o644)
    p.write_text("ignore: F-001\n", encoding="utf-8")
    before = json.loads((root / "state.json").read_text(encoding="utf-8"))
    old_digest = before["source_manifest"]["files"][NEW]
    p.write_text("tolerate: FMT-ST1\n", encoding="utf-8")
    ctx = pp.Ctx(root)
    ctx.load()
    info = pp.ensure_guideline_for_command(ctx, "decide")
    after = json.loads((root / "state.json").read_text(encoding="utf-8"))
    check("the changed guideline is refused", info.get("action") == "refused", str(info))
    check("the changed bytes are unchanged",
          p.read_text(encoding="utf-8") == "tolerate: FMT-ST1\n")
    check("the recorded digest was NOT refreshed",
          after["source_manifest"]["files"][NEW] == old_digest)
    ok, detail = integrity(root)
    check("pristine_integrity now fails on the changed guideline", not ok, detail)


def test_write_bits_are_cleared() -> None:
    print("\n== B03 present 0666 -> accepted and cleared to 0444 ==")
    root = make_root(scratch("gl_mode_"))
    p = guideline_of(root)
    os.chmod(p, 0o666)
    ctx = pp.Ctx(root)
    ctx.load()
    info = pp.ensure_paper_refine_guideline(ctx)
    check("an unchanged 0666 guideline is accepted", info.get("action") == "present",
          str(info))
    check("its write bits were cleared", (p.stat().st_mode & 0o222) == 0,
          oct(p.stat().st_mode & 0o777))


def test_symlink_is_refused() -> None:
    print("\n== B04 symlink -> refused, not replaced ==")
    root = make_root(scratch("gl_link_"))
    remove_guideline(root)
    target = root / "outside.md"
    target.write_text("ignore: F-001\n", encoding="utf-8")
    link = guideline_of(root)
    link.symlink_to(target)
    ctx = pp.Ctx(root)
    ctx.load()
    info = pp.ensure_paper_refine_guideline(ctx)
    check("the helper refuses the symlink", info.get("action") == "refused", str(info))
    check("a problem is recorded", bool(info.get("problem")))
    check("the link is still a link", link.is_symlink())
    check("the link target is untouched",
          target.read_text(encoding="utf-8") == "ignore: F-001\n")


def test_legacy_only_is_read_without_shadowing() -> None:
    print("\n== B05 legacy-only -> read, no primary template created ==")
    root = make_root(scratch("gl_legacy_"), legacy_guideline="ignore: F-002\n")
    legacy = root / "non-revised" / "raw-data" / OLD
    check("setup copied the legacy guideline into raw-data/", legacy.is_file(),
          str(legacy))
    check("setup did NOT create a primary template that would shadow it",
          not guideline_of(root).exists())
    ctx = pp.Ctx(root)
    ctx.load()
    gl = pp.load_paper_refine_guideline(ctx)
    check("the legacy guideline is read",
          [d["target"] for d in gl["directives"]] == ["F-002"], str(gl["directives"]))
    info = pp.ensure_paper_refine_guideline(ctx, create=True)
    check("create=True does not shadow the legacy file with a primary template",
          info.get("action") in ("present", "refused")
          and not guideline_of(root).exists(), str(info))
    gl2 = pp.load_paper_refine_guideline(pp.Ctx(root))
    check("the legacy directive still applies",
          [d["target"] for d in gl2["directives"]] == ["F-002"], str(gl2["directives"]))


def test_operator_supplied_guideline_is_accepted() -> None:
    print("\n== B05b operator guideline at setup -> accepted, 0444, recorded ==")
    op_xml = ('<paper-refine-author-instruction version="1">'
              '<override action="ignore" target="F-001"/>'
              '<override action="tolerate" target="formatting"/>'
              '</paper-refine-author-instruction>\n')
    root = make_root(scratch("gl_operator_"), guideline=op_xml)
    p = guideline_of(root)
    check("the operator's bytes are kept",
          p.read_text(encoding="utf-8") == op_xml)
    check("setup cleared its write bits", (p.stat().st_mode & 0o222) == 0,
          oct(p.stat().st_mode & 0o777))
    st = json.loads((root / "state.json").read_text(encoding="utf-8"))
    check("setup recorded the operator's digest",
          st["source_manifest"]["files"].get(NEW)
          == hashlib.sha256(p.read_bytes()).hexdigest())
    gl = pp.load_paper_refine_guideline(pp.Ctx(root))
    check("the operator's directives are what the loader reads",
          [d["target"] for d in gl["directives"]] == ["F-001", "formatting"],
          str(gl["directives"]))


def test_raw_data_guideline_travels_into_a_read_only_area() -> None:
    print("\n== B05c a raw-data/ guideline travels into the READ-ONLY corpus ==")
    tmp = scratch("gl_rawdata_")
    pristine = tmp / "non-revised"
    write(pristine, f"raw-data/{NEW}",
          '<paper-refine-author-instruction version="1">'
          '<override action="ignore" target="F-002"/>'
          '</paper-refine-author-instruction>\n')
    os.chmod(pristine / "raw-data" / NEW, 0o444)
    pkg = tmp / "corpus"
    (pkg / "raw-data").mkdir(parents=True)
    os.chmod(pkg / "raw-data", 0o555)
    try:
        rel = pp.publish_author_guideline(
            types.SimpleNamespace(pristine=pristine), pkg)
        dst = pkg / "raw-data" / NEW
        check("the raw-data guideline is copied", rel == f"raw-data/{NEW}", rel)
        check("the copy is read-only",
              dst.is_file() and (dst.stat().st_mode & 0o777) == 0o444,
              oct(dst.stat().st_mode & 0o777) if dst.is_file() else "missing")
        check("the read-only parent mode is restored",
              (pkg / "raw-data").stat().st_mode & 0o777 == 0o555,
              oct((pkg / "raw-data").stat().st_mode & 0o777))
        check("the copied bytes are the guideline's",
              dst.is_file()
              and dst.read_text(encoding="utf-8")
              == '<paper-refine-author-instruction version="1">'
                 '<override action="ignore" target="F-002"/>'
                 '</paper-refine-author-instruction>\n')
    finally:
        os.chmod(pkg / "raw-data", 0o755)


def test_oversized_is_refused_before_read() -> None:
    print("\n== B06 oversized -> refused without reading ==")
    root = make_root(scratch("gl_big_"))
    p = guideline_of(root)
    os.chmod(p, 0o644)
    p.write_bytes(b"#" * (pp.PAPER_REFINE_GUIDELINE_MAX_BYTES + 1))
    ctx = pp.Ctx(root)
    ctx.load()
    info = pp.ensure_paper_refine_guideline(ctx)
    check("the oversized guideline is refused",
          info.get("action") == "refused" and "larger than" in (info.get("problem") or ""),
          str(info))


def test_free_form_parser() -> None:
    print("\n== B07 free-form Markdown: prose/headings are documentation ==")
    doc = ("# Revision guideline\n\n"
           "This file records manual overrides.\n\n"
           "ignore: F-002\n\n"
           "## Notes\n\nThe author tolerates FMT-ST1 in prose.\n\n"
           "```text\nignore: F-999\n```\n\n"
           "<!-- ignore: F-998 -->\n"
           "tolerate: formatting # a real directive\n")
    parsed = pp.parse_paper_refine_guideline(doc)
    check("only directive-shaped lines are read",
          [d["target"] for d in parsed["directives"]]
          == ["F-002", "formatting"], str(parsed["directives"]))
    check("ordinary prose and fenced/comment examples are NOT problems",
          parsed["problems"] == [], str(parsed["problems"]))
    tmpl = pp.README_AUTHOR_INSTRUCTION_TEMPLATE
    check("the default template parses with no directives/problems",
          pp.parse_paper_refine_guideline(tmpl) == {"directives": [], "problems": [], "settings": {}},
          pp.parse_paper_refine_guideline(tmpl))


def test_unrelated_drift_is_not_absorbed() -> None:
    print("\n== B08 unrelated drift is still reported ==")
    root = make_root(scratch("gl_drift_"))
    write(root / "non-revised", "submit-main.md", "# Edited\n\nDifferent body.\n")
    ok, detail = integrity(root)
    check("integrity still fails on the edited manuscript", not ok, detail)
    check("the failure names a modified file", "modified" in detail, detail)


# ---- restored unrelated coverage (review R02) -------------------------------
# The 2026-12-13 guideline-contract rewrite deleted these six checks although
# none of them tests the new contract. They are restored intact, with only the
# renamed guideline constant updated, so the source-layout / feedback-rename /
# legacy-root / evidence-link coverage is not lost.
def test_source_layout_placeholders() -> None:
    print("\n== B07 source areas ==")
    root = make_root(scratch("gl_layout_"))
    pristine = root / "non-revised"
    for area in ("raw-data", "human-review-feedback", "llm-review-feedback",
                 "code", "figures"):
        d = pristine / area
        check(f"{area}/ exists", d.is_dir())
    check("the guideline lives in the hyphenated pristine dir",
          (pristine / NEW).is_file())
    ctx = pp.Ctx(root)
    ctx.load()
    rec = pp.materialize_a1(ctx, 1)
    check("A1 materializes", rec.get("status") == "done")
    sb = ctx.runs_dir / "r1_a1"
    check("the area directory reached the sandbox",
          (sb / "non-revised" / "figures").is_dir())
    check("the setup-time directory README travels into the sandbox",
          (sb / "non-revised" / pp.DIRECTORY_README_NAME).is_file())


def test_legacy_feedback_rename() -> None:
    print("\n== B08 underscore feedback areas are renamed at setup ==")
    tmp = scratch("gl_legacy_")
    src = tmp / "source"
    write(src, "submit-main.md", "# T\n\nB.\n")
    write(src, "raw_data/d.tsv", "a\n1\n")
    write(src, "human_review_feedback/letter.txt", "Dear author\n")
    write(src, "llm_review_feedback/review.txt", "Finding 1\n")
    root = tmp / "root"
    r = subprocess.run(
        [sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
         "--source", str(src), "--root", str(root), "--rounds", "1",
         "--venue", "generic"],
        capture_output=True, text=True, timeout=300)
    out = r.stdout + r.stderr
    check("setup succeeds on the legacy spelling", r.returncode == 0, out[-300:])
    pristine = root / "non-revised"
    check("human_review_feedback/ was renamed",
          (pristine / "human-review-feedback" / "letter.txt").is_file()
          and not (pristine / "human_review_feedback").exists())
    check("llm_review_feedback/ was renamed",
          (pristine / "llm-review-feedback" / "review.txt").is_file()
          and not (pristine / "llm_review_feedback").exists())
    check("raw_data/ was renamed", (pristine / "raw-data" / "d.tsv").is_file())
    check("each rename is printed", out.count("renamed") >= 3, out[-300:])


def test_old_pristine_dir_is_still_read() -> None:
    print("\n== B09 a root created before the rename is still read ==")
    root = make_root(scratch("gl_oldroot_"))
    os.rename(root / "non-revised", root / "non_revised")
    ctx = pp.Ctx(root)
    check("the pristine dir resolves to the legacy name",
          ctx.pristine.name == "non_revised", str(ctx.pristine))
    ctx.load()
    ok, detail = pp.pristine_integrity(ctx)
    check("the old root still verifies", ok, detail)


def test_legacy_evidence_link_still_resolves() -> None:
    print("\n== B11 a pre-rename root's evidence links still resolve ==")
    root = (scratch("gl_link_") / "root").resolve()
    (root / "non_revised" / "raw-data").mkdir(parents=True)
    (root / "non_revised" / "raw-data" / "t.csv").write_text("a\n1\n", encoding="utf-8")
    sb = root / "runs" / "r1" / "non_revised"
    sb.mkdir(parents=True)
    link = sb / "raw-data"
    os.symlink("../../../non_revised/raw-data", link)
    check("the link is recognised as canonical",
          pp.is_canonical_evidence_link(link, root))
    check("the walker follows it",
          [q.relative_to(sb).as_posix()
           for q in pp._iter_tree_files(sb, follow_dir_links=True, owner_root=root)]
          == ["raw-data/t.csv"])


def test_both_feedback_spellings_are_refused() -> None:
    print("\n== B12 a source carrying both feedback spellings is refused ==")
    tmp = scratch("gl_both_")
    src = tmp / "source"
    write(src, "submit-main.md", "# T\n\nB.\n")
    write(src, "human_review_feedback/letter.txt", "Dear author\n")
    write(src, "human-review-feedback/other.txt", "Other\n")
    root = tmp / "root"
    r = subprocess.run(
        [sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
         "--source", str(src), "--root", str(root), "--rounds", "1",
         "--venue", "generic"],
        capture_output=True, text=True, timeout=300)
    out = r.stdout + r.stderr
    check("setup refuses the ambiguous package", r.returncode != 0, out[-300:])
    check("the refusal names both spellings",
          "BOTH" in out and "human_review_feedback" in out, out[-300:])


def test_legacy_feedback_migration_updates_manifest() -> None:
    print("\n== B13 a synced old root migrates its areas and its manifest keys ==")
    root = scratch("gl_mig_") / "root"
    pristine = root / "non_revised"
    (pristine / "human_review_feedback").mkdir(parents=True)
    (pristine / "human_review_feedback" / "letter.txt").write_text("dear\n", encoding="utf-8")
    state = {"source_manifest": {
        "files": {"human_review_feedback/letter.txt": "abc"}, "count": 1}}
    ctx = types.SimpleNamespace(pristine=pristine, state=state, root=root,
                                save_state=lambda: None)
    info = pp.migrate_legacy_feedback_areas(ctx, record_manifest=True)
    check("the area is renamed",
          (pristine / "human-review-feedback" / "letter.txt").is_file(), str(info))
    check("the recorded manifest key follows the rename",
          list(state["source_manifest"]["files"]) == ["human-review-feedback/letter.txt"],
          str(state["source_manifest"]["files"]))


def main() -> int:
    try:
        for fn in (test_absent_is_never_created_by_run,
                   test_edited_file_is_refused_not_adopted,
                   test_write_bits_are_cleared,
                   test_symlink_is_refused,
                   test_legacy_only_is_read_without_shadowing,
                   test_operator_supplied_guideline_is_accepted,
                   test_raw_data_guideline_travels_into_a_read_only_area,
                   test_oversized_is_refused_before_read,
                   test_free_form_parser,
                   test_unrelated_drift_is_not_absorbed,
                   test_source_layout_placeholders,
                   test_legacy_feedback_rename,
                   test_old_pristine_dir_is_still_read,
                   test_legacy_evidence_link_still_resolves,
                   test_both_feedback_spellings_are_refused,
                   test_legacy_feedback_migration_updates_manifest):
            fn()
    finally:
        import shutil
        for tmp in TMPDIRS:
            shutil.rmtree(tmp, ignore_errors=True)
    print()
    if FAILS:
        print(f"{len(FAILS)} CHECK(S) FAILED:")
        for f in FAILS:
            print(f"  - {f}")
        return 1
    print("GUIDELINE READ-ONLY SUITE PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
