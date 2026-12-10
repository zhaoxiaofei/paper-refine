#!/usr/bin/env python3
"""The manual-override file is backfilled by every WRITING command (2026-12-10).

`setup` already wrote `non-revised/PAPER-REFINE-GUIDELINE.md`; a root created
before that block existed (or one whose setup-time write failed) had no way to
gain it later, and a hand-placed copy made `pristine_integrity` report
"1 added" and refuse the run. `run`, `decide` and `run-decide` now call
`ensure_guideline_for_command` before their integrity check:

  B01 absent            -> the commented template is created, chmod 0444 and
                           recorded in source_manifest; integrity then passes
  B02 present+unrecorded-> the operator's bytes are ADOPTED, never rewritten
  B03 present+recorded  -> no write, no re-hash, action "present"
  B04 symlink           -> refused with a problem, the link is not replaced
  B05 unrelated drift   -> still reported: only the guideline entry is added
  B06 CLI wiring        -> `run`/`decide` reach the helper before failing

Run:  python3 .paper_test/test_fix_bugs_20261210_guideline_backfill.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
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


def write(root: Path, rel: str, text: str = "x") -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def make_root(tmp: Path) -> Path:
    """A real setup root, built by the same CLI the operator uses."""
    src = tmp / "source"
    write(src, "submit-main.md", "# Title\n\nBody.\n")
    write(src, "raw-data/data.tsv", "a\n1\n")
    root = tmp / "root"
    r = subprocess.run(
        [sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
         "--source", str(src), "--root", str(root), "--rounds", "1",
         "--venue", "generic"],
        capture_output=True, text=True, timeout=300)
    check("B00 setup builds a root", r.returncode == 0, (r.stdout + r.stderr)[-300:])
    return root


def guideline_of(root: Path) -> Path:
    return root / "non-revised" / pp.PAPER_REFINE_GUIDELINE_NAME


def drop_from_manifest(root: Path) -> None:
    """Simulate a root created before the setup-time block: no file, no entry."""
    path = root / "state.json"
    st = json.loads(path.read_text(encoding="utf-8"))
    files = st["source_manifest"]["files"]
    files.pop(pp.PAPER_REFINE_GUIDELINE_NAME, None)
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


def test_absent_is_created_and_recorded() -> None:
    print("\n== B01 absent -> created + recorded ==")
    root = make_root(scratch("gl_absent_"))
    check("setup already wrote the template", guideline_of(root).is_file())
    remove_guideline(root)
    drop_from_manifest(root)
    ok, detail = integrity(root)
    check("a pre-feature root is consistent (no file, no entry)", ok, detail)
    ctx = pp.Ctx(root)
    ctx.load()
    info = pp.ensure_guideline_for_command(ctx, "run")
    check("the helper reports a creation", info.get("action") == "created", str(info))
    p = guideline_of(root)
    check("the template exists", p.is_file())
    check("the template is read-only", (p.stat().st_mode & 0o777) == 0o444,
          oct(p.stat().st_mode & 0o777))
    check("the template names the directives",
          "tolerate:" in p.read_text(encoding="utf-8"))
    check("the created file is recorded in source_manifest",
          pp.PAPER_REFINE_GUIDELINE_NAME in
          json.loads((root / "state.json").read_text(encoding="utf-8"))
          ["source_manifest"]["files"])
    ok, detail = integrity(root)
    check("integrity passes after the backfill", ok, detail)
    ctx2 = pp.Ctx(root)
    ctx2.load()
    again = pp.ensure_paper_refine_guideline(ctx2)
    check("a second call is a no-op", again.get("action") == "present", str(again))


def test_unrecorded_operator_file_is_adopted() -> None:
    print("\n== B02 present but unrecorded -> adopted, bytes kept ==")
    root = make_root(scratch("gl_adopt_"))
    p = guideline_of(root)
    os.chmod(p, 0o644)
    p.write_text("tolerate: FMT-ST1\n", encoding="utf-8")
    drop_from_manifest(root)
    ctx = pp.Ctx(root)
    ctx.load()
    ok, _ = integrity(root)
    check("the operator file is DATA, so integrity does not call it drift", ok)
    info = pp.ensure_guideline_for_command(ctx, "decide")
    check("the helper reports an adoption", info.get("action") == "adopted", str(info))
    check("the operator's bytes are unchanged",
          p.read_text(encoding="utf-8") == "tolerate: FMT-ST1\n")
    ok, detail = integrity(root)
    check("integrity passes after adoption", ok, detail)
    gl = pp.load_paper_refine_guideline(pp.Ctx(root))
    check("the adopted directive is what the loader reads",
          [d["target"] for d in gl["directives"]] == ["FMT-ST1"], str(gl["directives"]))


def test_symlink_is_refused() -> None:
    print("\n== B04 symlink -> refused, not replaced ==")
    root = make_root(scratch("gl_link_"))
    remove_guideline(root)
    drop_from_manifest(root)
    target = root / "outside.md"
    target.write_text("ignore: F-001\n", encoding="utf-8")
    link = guideline_of(root)
    link.symlink_to(target)
    ctx = pp.Ctx(root)
    ctx.load()
    info = pp.ensure_guideline_for_command(ctx, "run")
    check("the helper refuses the symlink", info.get("action") == "refused", str(info))
    check("a problem is recorded", bool(info.get("problem")))
    check("the link is still a link", link.is_symlink())
    check("the link target is untouched",
          target.read_text(encoding="utf-8") == "ignore: F-001\n")


def test_unrelated_drift_is_not_absorbed() -> None:
    print("\n== B05 unrelated drift is still reported ==")
    root = make_root(scratch("gl_drift_"))
    remove_guideline(root)
    drop_from_manifest(root)
    write(root / "non-revised", "submit-main.md", "# Edited\n\nDifferent body.\n")
    ctx = pp.Ctx(root)
    ctx.load()
    pp.ensure_guideline_for_command(ctx, "run")
    ok, detail = integrity(root)
    check("integrity still fails on the edited manuscript", not ok, detail)
    check("the failure names a modified file", "modified" in detail, detail)


def test_cli_wiring() -> None:
    print("\n== B06 run/decide reach the helper ==")
    for cmd, argv in (("run", ["run", "--only", "9:judge"]),
                      ("decide", ["decide"])):
        root = make_root(scratch(f"gl_cli_{cmd}_"))
        remove_guideline(root)
        drop_from_manifest(root)
        r = subprocess.run(
            [sys.executable, str(WS / "paper_refine_pipeline.py"), *argv, "--root", str(root)],
            capture_output=True, text=True, timeout=300)
        out = r.stdout + r.stderr
        check(f"{cmd} creates the template before its own failure",
              guideline_of(root).is_file(), out[-300:])
        check(f"{cmd} says so on the console", "manual overrides" in out, out[-300:])


def test_source_layout_placeholders() -> None:
    print("\n== B07 source areas + empty markers ==")
    root = make_root(scratch("gl_layout_"))
    pristine = root / "non-revised"
    for area in ("raw-data", "human-review-feedback", "llm-review-feedback",
                 "code", "figures"):
        d = pristine / area
        check(f"{area}/ exists", d.is_dir())
        marker = pristine / f"{area}.placeholder.md"
        check(f"{area}.placeholder.md exists", marker.is_file())
        check(f"{area}.placeholder.md is empty", marker.stat().st_size == 0)
    check("the guideline lives in the hyphenated pristine dir",
          (pristine / pp.PAPER_REFINE_GUIDELINE_NAME).is_file())
    ctx = pp.Ctx(root)
    ctx.load()
    rec = pp.materialize_a1(ctx, 1)
    check("A1 materializes", rec.get("status") == "done")
    sb = ctx.runs_dir / "r1_a1"
    check("a placeholder propagates into the sandbox non-revised/ copy",
          (sb / "non-revised" / "raw-data.placeholder.md").is_file())
    check("a placeholder travels with the version base/ like a regular file",
          (sb / "base" / "raw-data.placeholder.md").is_file())
    ident = pp.manifest_for_sources([(sb / "base", "", ())]).get("files") or {}
    check("the marker stays out of the corpus identity",
          not any(k.endswith(".placeholder.md") for k in ident), str(list(ident)[:5]))
    check("the area directory reached the sandbox",
          (sb / "non-revised" / "figures").is_dir())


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


def test_edited_guideline_is_not_pristine_drift() -> None:
    print("\n== B10 editing the guideline is operator DATA, not corruption ==")
    root = make_root(scratch("gl_edit_"))
    p = guideline_of(root)
    os.chmod(p, 0o644)
    p.write_text("# edited\ntolerate: FMT-ST1\n", encoding="utf-8")
    ok, detail = integrity(root)
    check("an edited guideline does not fail pristine integrity", ok, detail)
    ctx = pp.Ctx(root)
    ctx.load()
    info = pp.ensure_guideline_for_command(ctx, "run")
    check("the changed digest is recorded, not refused", info.get("action") == "updated",
          str(info))
    check("the edit survives", "tolerate: FMT-ST1" in p.read_text(encoding="utf-8"))
    stored = json.loads((root / "state.json").read_text(encoding="utf-8"))
    check("state.json carries the new digest",
          stored["source_manifest"]["files"][pp.PAPER_REFINE_GUIDELINE_NAME]
          == __import__("hashlib").sha256(p.read_bytes()).hexdigest())
    ctx2 = pp.Ctx(root)
    ctx2.load()
    check("a second run is a no-op",
          pp.ensure_paper_refine_guideline(ctx2).get("action") == "present")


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


def cleanup() -> None:
    for tmp in TMPDIRS:
        for p in sorted(tmp.rglob("*"), reverse=True):
            try:
                os.chmod(p, 0o755)
            except OSError:
                pass
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    try:
        test_absent_is_created_and_recorded()
        test_unrecorded_operator_file_is_adopted()
        test_symlink_is_refused()
        test_unrelated_drift_is_not_absorbed()
        test_cli_wiring()
        test_source_layout_placeholders()
        test_legacy_feedback_rename()
        test_old_pristine_dir_is_still_read()
        test_edited_guideline_is_not_pristine_drift()
        test_legacy_evidence_link_still_resolves()
        test_both_feedback_spellings_are_refused()
        test_legacy_feedback_migration_updates_manifest()
    finally:
        cleanup()
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} check(s): {FAILS}")
        return 1
    print("ALL GUIDELINE-BACKFILL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
