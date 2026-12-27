#!/usr/bin/env python3
"""Final-package publication compiles the corresponding PDFs it was missing.

Run:  python3 .paper_test/test_published_compiled_pdfs.py

The judged pin may legitimately omit a stale compiled PDF after its editable
source was revised. Publication must leave the reviewed source bytes alone,
compile every missing PDF under the delivered generation names, use the same
collision-adjusted names as the ordinary renderer, and neither overwrite an
existing PDF nor fail the package when a renderer is unavailable.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
spec = importlib.util.spec_from_file_location("paper_pubpdfs",
                                              str(WS / "paper_refine_pipeline.py"))
pp = importlib.util.module_from_spec(spec)
sys.modules["paper_pubpdfs"] = pp
spec.loader.exec_module(pp)

FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix="pubpdf_"):
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        path.write_bytes(data)
    else:
        path.write_text(data, encoding="utf-8")


def test_render_skips_existing_with_collision_names() -> None:
    root = scratch()
    pkg = root / "pkg"
    pkg.mkdir()
    write(pkg / "a.tex", "\\documentclass{article}\\begin{document}a\\end{document}\n")
    write(pkg / "a.docx", b"PK\x03\x04a")
    write(pkg / "a.pdf", b"existing-a")
    write(pkg / "b.tex", "\\documentclass{article}\\begin{document}b\\end{document}\n")
    write(pkg / "b.pdf", b"existing-b")
    write(pkg / "c.docx", b"PK\x03\x04c")
    write(pkg / "c.pdf", b"existing-c")
    write(pkg / "d.tex", "\\documentclass{article}\\begin{document}d\\end{document}\n")
    write(pkg / "code" / "analysis.tex",
          "\\documentclass{article}\\begin{document}code\\end{document}\n")
    seen_latex, seen_docx = [], []
    saved_compile = pp.compile_latex_pdf
    saved_convert = pp.convert_docx_to_pdf_persistent

    def fake_compile(src, rel, out_pdf, **kwargs):
        seen_latex.append(rel)
        out_pdf = Path(out_pdf)
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        out_pdf.write_bytes(b"%PDF-1.5\n%%EOF\n")
        return {"ok": True, "tool": "fake", "pages": 1, "error": None}

    def fake_convert(docx, out_dir, **kwargs):
        seen_docx.append(Path(docx).name)
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / (Path(docx).stem + ".pdf")).write_bytes(b"%PDF-1.5\n%%EOF\n")
        return {"ok": True, "tool": "fake", "pages": 1, "error": None}

    try:
        pp.compile_latex_pdf = fake_compile
        pp.convert_docx_to_pdf_persistent = fake_convert
        docs = pp.render_pdf_set(SimpleNamespace(root=root), "filtered",
                                 [(pkg, "", ())], root / "pdfs" / "filtered",
                                 skip_existing_in=pkg)
    finally:
        pp.compile_latex_pdf = saved_compile
        pp.convert_docx_to_pdf_persistent = saved_convert
    check("existing PDFs are skipped using collision-resolved names",
          seen_latex == ["d.tex"] and seen_docx == ["a.docx"]
          and sorted(d.get("rel") for d in docs) == ["a.docx", "d.tex"],
          f"latex={seen_latex!r} docx={seen_docx!r} docs={docs!r}")
    check("LaTeX roots under the non-submitted code area are not rendered",
          "analysis.tex" not in seen_latex
          and not (pkg / "code" / "analysis.pdf").exists(),
          str(seen_latex))


def main() -> int:
    test_render_skips_existing_with_collision_names()
    root = scratch()
    pkg = root / "pkg"
    pkg.mkdir()
    write(pkg / "submit-test-1-coverLetter-0x111111111111.docx", b"PK\x03\x04cover")
    write(pkg / "submit-test-2-mainText-0x222222222222.docx", b"PK\x03\x04main")
    write(pkg / "submit-test-3-suppAll-0x333333333333.tex",
          "\\documentclass{article}\n\\begin{document}x\\end{document}\n")
    write(pkg / "submit-test-4-appendix-0x444444444444.docx", b"PK\x03\x04appendix")
    write(pkg / "submit-test-4-appendix-0x444444444444.pdf", b"existing-pdf")

    state = {"generation": 0, "compiled": [], "skip_args": []}

    def fake_render(ctx, label, sources, out_root, previous=None,
                    skip_existing_in=None):
        state["generation"] += 1
        state["skip_args"].append(str(skip_existing_in))
        docs = []
        for rel in ("submit-test-1-coverLetter-0x111111111111.docx",
                    "submit-test-2-mainText-0x222222222222.docx",
                    "submit-test-3-suppAll-0x333333333333.tex",
                    "submit-test-4-appendix-0x444444444444.docx"):
            if skip_existing_in is not None:
                target = Path(skip_existing_in) / Path(rel).with_suffix(".pdf")
                if target.exists():
                    continue
            state["compiled"].append(rel)
            out = Path(out_root) / Path(rel).with_suffix(".pdf")
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"%PDF-1.5\n" + rel.encode() + b"\n"
                            + str(state["generation"]).encode() + b"\n%%EOF\n")
            docs.append({"rel": rel, "kind": "fake",
                         "out": out.relative_to(ctx.root).as_posix(),
                         "ok": True, "tool": "fake", "pages": 1, "error": None})
        return docs

    ctx = SimpleNamespace(root=root)
    saved = pp.render_pdf_set
    pp.render_pdf_set = fake_render
    try:
        first = pp.ensure_published_pdfs(ctx, pkg)
        check("the helper records which PDFs it compiled",
              len(first.get("written") or []) == 3 and not first.get("failed")
              and len(state["compiled"]) == 3,
              json.dumps(first)[:500])
        cover = pkg / "submit-test-1-coverLetter-0x111111111111.pdf"
        main_pdf = pkg / "submit-test-2-mainText-0x222222222222.pdf"
        supp = pkg / "submit-test-3-suppAll-0x333333333333.pdf"
        check("cover letter, main text and supplement PDFs are created",
              all(p.is_file() and p.read_bytes().startswith(b"%PDF")
                  for p in (cover, main_pdf, supp)),
              str(sorted(p.name for p in pkg.iterdir())))
        check("an existing PDF beside an editable source is not overwritten",
              (pkg / "submit-test-4-appendix-0x444444444444.pdf").read_bytes()
              == b"existing-pdf"
              and "submit-test-4-appendix-0x444444444444.docx"
              not in state["compiled"])
        check("the helper asks the renderer to skip every existing PDF",
              state["skip_args"] == [str(pkg)], str(state["skip_args"]))
        manifest = json.loads((root / "pdfs" / "manifest.json").read_text(encoding="utf-8"))
        rows = [s for s in (manifest.get("sets") or [])
                if s.get("label") == pp.PUBLISHED_PDF_LABEL]
        check("the persistent PDF manifest records the final package set",
              len(rows) == 1 and len(rows[0].get("documents") or []) == 3,
              json.dumps(rows)[:400])
        before = {p.name: p.read_bytes() for p in pkg.glob("*.pdf")}
        second = pp.ensure_published_pdfs(ctx, pkg)
        after = {p.name: p.read_bytes() for p in pkg.glob("*.pdf")}
        check("a repeat publication does not churn an already-compiled PDF",
              before == after and len(second.get("written") or []) == 0
              and len(second.get("documents") or []) == 0,
              json.dumps(second)[:400])
        check("documents that already have a PDF are skipped on the repeat pass",
              len(state["compiled"]) == 3,
              str(state["compiled"]))
    finally:
        pp.render_pdf_set = saved
        for d in TMPDIRS:
            shutil.rmtree(d, ignore_errors=True)

    fail_root = scratch()
    fail_pkg = fail_root / "pkg"
    fail_pkg.mkdir()
    write(fail_pkg / "missing.tex",
          "\\documentclass{article}\\begin{document}x\\end{document}\n")

    def fail_render(ctx, label, sources, out_root, previous=None,
                    skip_existing_in=None):
        return [{"rel": "missing.tex", "kind": "latex", "out": "", "ok": False,
                 "tool": None, "pages": 0, "error": "no renderer available"}]

    out = io.StringIO()
    saved = pp.render_pdf_set
    pp.render_pdf_set = fail_render
    try:
        with contextlib.redirect_stdout(out):
            failed = pp.ensure_published_pdfs(SimpleNamespace(root=fail_root), fail_pkg)
    finally:
        pp.render_pdf_set = saved
        for d in TMPDIRS:
            shutil.rmtree(d, ignore_errors=True)
    check("a failed final-package PDF is recorded and visibly warned",
          failed.get("failed") and "WARNING" in out.getvalue()
          and "missing.tex" in out.getvalue(),
          out.getvalue())

    print()
    if FAILS:
        print(f"FAILED ({len(FAILS)}): " + ", ".join(FAILS))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
