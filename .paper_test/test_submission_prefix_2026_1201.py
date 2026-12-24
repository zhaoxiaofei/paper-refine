#!/usr/bin/env python3
"""The path-prefix submission policy (2026-12-01, widened 2026-12-13).

A path is submitted when its OWN file name or ANY directory on its path starts with `submi`
(case-insensitively): a `submission/` directory selects its whole subtree. A file without the
prefix (a plain `main.docx`, a `.tex` source, a figure asset, a README) is
carried but NOT submitted. The assembly refuses an empty submission; the
internal scans keep their documented all-files fallback only for a legacy
package that carries no `submit*` file at all.

Run:  python3 .paper_test/test_submission_prefix_2026_1201.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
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


spec = importlib.util.spec_from_file_location("paper_prefix", WS / "paper_refine_pipeline.py")
pp = importlib.util.module_from_spec(spec)
sys.modules["paper_prefix"] = pp
spec.loader.exec_module(pp)


def write(root: Path, rel: str, text: str = "x") -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def test_prefix_set() -> None:
    pkg = scratch("prefix_set_")
    for rel in ("submit-main.docx", "submit-supp.pdf", "submit-notes.md",
                "main.docx", "cover.md", "README.md",
                "raw-data/submit-data.tsv", "code/submit-code.py",
                "work/submit-scratch.md"):
        write(pkg, rel)
    write(pkg, "README.md",
          "# Submission\n\nOnly files matching `main.*` will be submitted.\n")
    decl = pp.prefix_submission_set(pkg)
    check("the submission set is exactly the top-level `submit*` content",
          decl["declared"] is True
          and decl["files"] == ["submit-main.docx", "submit-notes.md", "submit-supp.pdf"],
          json.dumps(decl)[:400])
    check("a `submit*` file inside raw-data/, code/ or work/ is NOT submitted",
          not any(f.startswith(("raw-data/", "code/", "work/")) for f in decl["files"]),
          str(decl["files"]))
    check("the old README glob is ignored",
          decl.get("readme") is None and decl.get("patterns") == ["submi*"], str(decl.get("patterns")))
    check("every other carried file is listed as not submitted",
          set(decl["carried_not_submitted"]) >=
          {"README.md", "main.docx", "cover.md", "raw-data/submit-data.tsv",
           "code/submit-code.py", "work/submit-scratch.md"},
          str(sorted(decl["carried_not_submitted"])))
    _decl, is_sub = pp.declared_submission_filter(pkg)
    check("the filter admits only the prefix files",
          is_sub("submit-main.docx") is True and is_sub("main.docx") is False
          and is_sub("raw-data/submit-data.tsv") is False)


def test_prefix_is_case_insensitive_submi() -> None:
    print()
    print("== the prefix is the case-insensitive `submi` ==")
    pkg = scratch("prefix_submi_")
    for rel in ("submit-main.docx", "SUBMIT-supp.pdf", "Submi-cover.md",
                "submission-notes.md", "main.docx"):
        write(pkg, rel)
    decl = pp.prefix_submission_set(pkg)
    check("`submi` is the configured prefix", decl.get("prefix") == "submi", str(decl))
    check("the recorded glob is `submi*`", decl.get("patterns") == ["submi*"], str(decl))
    check("submit/SUBMIT/Submi/submission all match, case-insensitively",
          set(decl.get("files") or []) ==
          {"submit-main.docx", "SUBMIT-supp.pdf", "Submi-cover.md",
           "submission-notes.md"}, str(decl.get("files")))
    check("a plain main.docx is still not submitted",
          "main.docx" in (decl.get("carried_not_submitted") or []),
          str(decl.get("carried_not_submitted")))


def test_empty_submission_is_not_a_fallback() -> None:
    pkg = scratch("prefix_empty_")
    write(pkg, "main.docx")
    write(pkg, "README.md", "Only `main.*` will be submitted.\n")
    prefix = pp.prefix_submission_set(pkg)
    check("the assembly reader reports an EMPTY submission, with a reason",
          prefix["declared"] is True and prefix["files"] == []
          and "EMPTY" in (prefix.get("ignored_reason") or ""), json.dumps(prefix)[:300])
    legacy = pp.declared_submission_set(pkg)
    check("a pre-migration package with no submit* file keeps the legacy README fallback",
          legacy["declared"] is True and legacy["files"] == ["main.docx"]
          and legacy.get("prefix_present") is False, legacy)
    ready = pp.package_readiness(
        {"path": str(pkg), "hygiene": {}}, submission_policy="filename-prefix")
    check("an empty prefix submission is NOT submission-ready (SUB-0)",
          ready.get("submission_ready") is False
          and any(f.get("rule") == "SUB-0" for f in ready.get("findings") or []),
          str(ready.get("findings"))[:300])
    # Once any submit* file exists, the scans switch to the prefix set.
    write(pkg, "submit-main.docx")
    switched = pp.declared_submission_set(pkg)
    check("the first `submit*` file activates the prefix rule for the scans",
          switched["declared"] is True and switched["files"] == ["submit-main.docx"],
          json.dumps(switched)[:300])


def test_assembly_ships_only_prefix() -> None:
    root = scratch("prefix_asm_")
    (root / "reports").mkdir()
    (root / "journal_submission").mkdir()
    write(root, "journal_submission/previous.txt", "previous\n")
    candidate = root / "candidate"
    write(candidate, "submit-main.md", "# Title\n\nSubmitted body.\n")
    write(candidate, "main.docx", "not submitted\n")
    write(candidate, "README.md", "Only `main.docx` will be submitted.\n")
    ctx = pp.Ctx(root)
    ctx.cfg = {"revision_mode": "continue"}
    ctx.state = {"runs": {}, "rounds": {}, "pinned": []}
    out = pp.publish_journal_submission(ctx, candidate, "prefix-test")
    shipped = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    rec = json.loads((root / "journal_submission.json").read_text(encoding="utf-8"))
    check("the assembled submission carries the `submi*` file plus the directory README",
          shipped == ["README-DIRECTORY-STRUCTURE.md", "submit-main.md"], str(shipped))
    dir_readme = out / "README-DIRECTORY-STRUCTURE.md"
    check("the directory README is read-only and documents the submi regex",
          dir_readme.is_file()
          and (dir_readme.stat().st_mode & 0o222) == 0
          and "submi" in dir_readme.read_text(encoding="utf-8")
          and "raw-data/" in dir_readme.read_text(encoding="utf-8"), str(dir_readme))
    check("the manifest records the prefix rule and the dropped file",
          rec.get("declared_submission_patterns") == ["submi*"]
          and set(rec.get("not_submitted_by_declaration") or []) ==
          {"README.md", "main.docx"}, json.dumps(rec)[:300])


def test_empty_assembly_refuses() -> None:
    root = scratch("prefix_asm_empty_")
    (root / "reports").mkdir()
    candidate = root / "candidate"
    write(candidate, "main.docx", "not submitted\n")
    ctx = pp.Ctx(root)
    ctx.cfg = {"revision_mode": "continue"}
    ctx.state = {"runs": {}, "rounds": {}, "pinned": []}
    try:
        pp.publish_journal_submission(ctx, candidate, "empty-test")
        raised = ""
    except SystemExit as exc:
        raised = str(exc.code)
    check("the assembly refuses an empty prefix submission", bool(raised), raised)


def test_setup_creates_the_template() -> None:
    tmp = scratch("prefix_setup_")
    src = tmp / "source"
    write(src, "submit-main.md", "# Title\n\nBody.\n")
    write(src, "raw-data/data.tsv", "a\n1\n")
    root = tmp / "root"
    r = subprocess.run(
        [sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
         "--source", str(src), "--root", str(root), "--rounds", "1",
         "--venue", "generic"],
        capture_output=True, text=True, timeout=300)
    check("setup succeeds on a source with a submit* document",
          r.returncode == 0, (r.stdout + r.stderr)[-300:])
    if r.returncode == 0:
        template = root / "non-revised" / pp.README_AUTHOR_INSTRUCTION_NAME
        check("setup creates the XML guideline template in non-revised/",
              template.is_file()
              and "<paper-refine-author-instruction" in template.read_text(encoding="utf-8")
              and "<instructions>" in template.read_text(encoding="utf-8"),
              str(template))
        dreadme = root / "non-revised" / pp.DIRECTORY_README_NAME
        _dt = dreadme.read_text(encoding="utf-8") if dreadme.is_file() else ""
        check("setup generates README-DIRECTORY-STRUCTURE.md in non-revised/",
              dreadme.is_file()
              and (dreadme.stat().st_mode & 0o222) == 0
              and "submi" in _dt, str(dreadme))
        check("the generated README warns that it is auto-generated and read-only",
              "DO NOT MODIFY" in _dt and "AUTO-GENERATED" in _dt
              and "ANY human edit is OVERRIDDEN" in _dt, _dt[:160])
        st = json.loads((root / "state.json").read_text(encoding="utf-8"))
        check("the generated README is part of the pristine manifest",
              pp.DIRECTORY_README_NAME in (st.get("source_manifest") or {}).get("files", {})
              and pp.DIRECTORY_README_NAME not in
              (st.get("source_manifest_raw") or {}).get("files", {}))
        ctx = pp.Ctx(root)
        gl = pp.load_paper_refine_guideline(ctx)
        check("the created template is read from non-revised/",
              gl.get("found") and str(gl.get("path", "")).endswith(
                  "non-revised/" + pp.README_AUTHOR_INSTRUCTION_NAME),
              str(gl.get("path")))
        cfg = json.loads((root / "pipeline_config.json").read_text(encoding="utf-8"))
        check("setup records the filename-prefix submission policy",
              cfg.get("submission_policy") == "filename-prefix"
              and cfg.get("submission_prefix") == "submi", json.dumps(cfg)[:300])


def cleanup() -> None:
    for tmp in TMPDIRS:
        for p in sorted(tmp.rglob("*"), reverse=True):
            try:
                os.chmod(p, 0o755)
            except OSError:
                pass
        try:
            os.chmod(tmp, 0o755)
        except OSError:
            pass
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)



def test_directory_component_prefix() -> None:
    print()
    print("== a `submi*` DIRECTORY selects its whole subtree ==")
    pkg = scratch("prefix_dirs_")
    selected = (
        "submission/main-text.docx", "submission/figs/fig1.png",
        "submission/docs/supp.pdf", "submission/raw-data/extra.tsv",
        "submit/subsi.pdf", "Submit/extra.docx", "Submitting/videos.mp4",
        "Submit-code/analysis.py", "Submit-code/appendix.docx",
        "submission-paper-main.docx", "submit-paper-supp.pdf",
        "Submitting-videos.zip", "Submi-cover.md", "SUBMIT-supp.pdf",
    )
    not_selected = (
        "to-submit/x.docx", "should-submit/y.docx", "main-text.docx",
        "main-paper.md", "main-docs.tex", "cover-letter.pdf",
        "submission/README.md", "submission/MANUAL_STEPS.md",
        "raw-data/submission/x.tsv", "work/submission/x.md",
        "journal_submission/submission/x.docx",
        # Any-depth stage scratch and a renamed (inert) evidence area are never
        # content, even under a `submi*` directory.
        "submission/work/notes.md", "raw-data.disabled/submission/x.tsv",
    )
    for rel in selected + not_selected:
        write(pkg, rel)
    decl = pp.prefix_submission_set(pkg)
    files = set(decl["files"])
    check("every path under a `submi*` directory is submitted",
          files == set(selected), json.dumps(sorted(files))[:600])
    check("a `submission/` directory carries its nested subtree",
          {"submission/figs/fig1.png", "submission/docs/supp.pdf",
           "submission/raw-data/extra.tsv"} <= files, str(sorted(files))[:400])
    check("`Submit-code/` is submitted (the name, not the `code` area, decides)",
          {"Submit-code/analysis.py", "Submit-code/appendix.docx"} <= files)
    check("`to-submit/`, `should-submit/` and plain names are NOT submitted",
          not any(f in files for f in ("to-submit/x.docx", "should-submit/y.docx",
                                       "main-text.docx", "main-paper.md",
                                       "main-docs.tex", "cover-letter.pdf")))
    check("machinery inside `submission/` never ships",
          "submission/README.md" not in files
          and "submission/MANUAL_STEPS.md" not in files, str(sorted(files))[:400])
    check("a `submission` dir inside a top-level area is still not content",
          "raw-data/submission/x.tsv" not in files
          and "work/submission/x.md" not in files
          and "journal_submission/submission/x.docx" not in files)
    check("nested `work/` scratch and a disabled area are NOT submitted",
          "submission/work/notes.md" not in files
          and "raw-data.disabled/submission/x.tsv" not in files,
          str(sorted(files))[:400])
    _decl, is_sub = pp.declared_submission_filter(pkg)
    check("the scans' filter follows the directory rule",
          is_sub("submission/main-text.docx") is True
          and is_sub("to-submit/x.docx") is False
          and is_sub("submission/README.md") is False)


def test_assembly_ships_a_submission_directory() -> None:
    root = scratch("prefix_asm_dir_")
    (root / "reports").mkdir()
    candidate = root / "candidate"
    write(candidate, "submission/main.md", "# Title\n\nBody.\n")
    write(candidate, "submission/figs/fig1.png", "png\n")
    write(candidate, "submission/README.md", "author readme\n")
    write(candidate, "to-submit/extra.md", "not submitted\n")
    write(candidate, "main.docx", "not submitted\n")
    ctx = pp.Ctx(root)
    ctx.cfg = {"revision_mode": "continue"}
    ctx.state = {"runs": {}, "rounds": {}, "pinned": []}
    out = pp.publish_journal_submission(ctx, candidate, "dir-test")
    shipped = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    rec = json.loads((root / "journal_submission.json").read_text(encoding="utf-8"))
    check("the assembly ships the submission/ subtree at its relative paths",
          shipped == ["README-DIRECTORY-STRUCTURE.md", "submission/figs/fig1.png",
                      "submission/main.md"], str(shipped))
    check("the non-submitted tree is named in the manifest",
          {"to-submit/extra.md", "main.docx"} <=
          set(rec.get("not_submitted_by_declaration") or []), json.dumps(rec)[:400])



def test_prefix_is_package_relative() -> None:
    print()
    print("== the prefix is relative to the package root, not an ancestor ==")
    base = scratch("prefix_relative_")
    pkg = base / "submission-data-source"
    pkg.mkdir()
    # The folder that carries the directory README is the working directory for
    # the prefix: paths above it never count, paths below it do.
    write(pkg, "README-DIRECTORY-STRUCTURE.md", "# Directory structure\n")
    write(pkg, "main.docx")
    write(pkg, "code/submit-paper.docx")
    write(pkg, "raw-data/submitted-data.tsv")
    decl = pp.prefix_submission_set(pkg)
    check("the source directory's own `submi*` name submits NOTHING",
          decl["files"] == [], str(decl["files"]))
    check("a `submit*` file inside code/ or raw-data/ is not submitted",
          not any(f.startswith(("code/", "raw-data/")) for f in decl["files"]))
    check("the carried files are still listed", set(decl["carried_not_submitted"])
          == {"README-DIRECTORY-STRUCTURE.md", "main.docx",
              "code/submit-paper.docx", "raw-data/submitted-data.tsv"})
    # Relative to the README's directory, `submission/` is exactly one level
    # below it and therefore selects its whole subtree.
    write(pkg, "submission/main.docx")
    decl = pp.prefix_submission_set(pkg)
    check("the prefix is read relative to the directory holding the README",
          decl["files"] == ["submission/main.docx"], str(decl["files"]))


def main() -> int:
    try:
        test_prefix_set()
        test_prefix_is_case_insensitive_submi()
        test_directory_component_prefix()
        test_assembly_ships_a_submission_directory()
        test_prefix_is_package_relative()
        test_empty_submission_is_not_a_fallback()
        test_assembly_ships_only_prefix()
        test_empty_assembly_refuses()
        test_setup_creates_the_template()
    finally:
        cleanup()
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} check(s): {FAILS}")
        return 1
    print("ALL SUBMISSION-PREFIX CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
