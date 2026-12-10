#!/usr/bin/env python3
"""Regression suite for the 2026-11-30 revision-plan changes.

Run:  python3 .paper_test/test_revision_plan_20261130.py

Pins four fixes made after auditing the `cnb-to36`/`neohet-to19`
(`-99edea9-try01`) runs:

1. PKG-12 reads a statistics table's `\\times10^{-n}` spelling. Reading only
   the mantissa turned `p = 2.00e-4` into `p = 2.00` and `p < 2.2e-16` into
   `p < 2.2`, so 17 consistent rows were reported as p/CI conflicts.
2. A readiness finding that names a file in a read-only EVIDENCE area is
   reported as advisory: `raw-data/` is not in the submitted set, and 41 of 80
   blockers on that run pointed into it while naming nothing the journal sees.
3. A credential/auth refusal is NOT retried: it is deterministic, and every
   retry only rebuilds the sandbox (three verify attempts died in 3.8 s).
4. A persistent LaTeX render is distilled like a tracking render (four 391 MB
   `pdfs/` entries for one manuscript), and a distilled file whose extractable
   text changed is refused.
"""
from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
FAILS: list[str] = []
TMPDIRS: list[Path] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def load_pipeline():
    spec = importlib.util.spec_from_file_location("pp_revplan", str(WS / "paper_refine_pipeline.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["pp_revplan"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_parse_p(mod) -> None:
    cases = [
        (r"$2.00\times10^{-4}$", 2e-4),
        (r"<2.2\times10^{-16}", 2.2e-16),
        (r"$5.7 \times 10^{-3}$", 5.7e-3),
        (r"\textbf{0.019}", 0.019),
        ("2.2e-16", 2.2e-16),
        ("p = 0.05", 0.05),
    ]
    for cell, want in cases:
        got = mod._parse_p(cell)
        check(f"_parse_p({cell!r}) == {want:g}",
              got is not None and abs(got - want) <= abs(want) * 1e-9 + 1e-18,
              f"got {got!r}")
    check("2.2e-16 counts as significant",
          mod._p_reports_significant(r"$<2.2\times10^{-16}$") is True)
    check("p < 0.10 does NOT count as significant under a 0.05 rule",
          mod._p_reports_significant(r"$p<0.10$") is False)


def test_pkg12(mod) -> None:
    root = scratch("revplan-pkg12-")
    tex = root / "table.tex"
    tex.write_text(
        "\\begin{table}\n"
        "\\caption{Small $p$ and an interval entirely below 0 both mark a "
        "significant difference.}\n"
        "\\begin{tabular}{lrrrr}\n"
        "A & 9 & \\textbf{$2.00\\times10^{-4}$} & -0.90 & [-0.80, -0.20] \\\\\n"
        "B & 9 & 0.500 & 0.00 & [-0.80, -0.20] \\\\\n"
        "\\end{tabular}\n"
        "\\end{table}\n", encoding="utf-8")
    rows = mod.scan_mcb_rule_conflicts(root, limit=24)
    real = [r for r in rows if r.get("file")]
    check("the consistent scientific-notation row is NOT flagged", len(real) == 1,
          f"flagged {[r.get('line') for r in real]}")
    if real:
        check("the genuinely inconsistent row IS flagged",
              int(real[0].get("line") or 0) >= 5,
              f"line {real[0].get('line')}")


def test_readiness_split(mod) -> None:
    pkg = scratch("revplan-ready-")
    fc = {"path": str(pkg), "lengths": {}, "hygiene": {"package_consistency": {
        "mcb_rule_conflicts": [
            {"rule": "PKG-12", "file": "raw-data/mcb.tex", "line": 41,
             "reference": "x", "detail": "evidence table conflict"},
            {"rule": "PKG-12", "file": "mainText.docx", "line": 3,
             "reference": "y", "detail": "submitted document conflict"},
        ]}}}
    r = mod.package_readiness(fc, residuals={}, author_to_complete="readme", lengths={})
    by_doc = {str(f.get("document")): f for f in r["findings"]}
    raw = by_doc.get("raw-data/mcb.tex") or {}
    sub = by_doc.get("mainText.docx") or {}
    check("an evidence-area finding is advisory", bool(raw.get("advisory")) is True)
    check("it is counted as evidence_only", r.get("evidence_only_findings") == 1,
          str(r.get("evidence_only_findings")))
    check("its detail says it is outside the submission set",
          "evidence-only" in str(raw.get("detail") or ""))
    check("a finding on a submitted document stays BLOCKING",
          bool(sub) and not sub.get("advisory"))
    check("the package is still not ready", r["submission_ready"] is False)
    # A row from another family only POINTS at a finding's location; it is not
    # an evidence-area defect and must keep gating.
    rev = [{"rule": "REV-2", "document": "raw-data/source_data/Fig3.tsv",
            "detail": "a confirmed finding was discarded"}]
    check("a REV-* row naming raw-data is NOT downgraded",
          mod.mark_evidence_only_advisory(rev) == 0 and not rev[0].get("advisory"))


def test_non_retryable(mod) -> None:
    for text in ("llm-deepseek: MISSING_CREDENTIAL: no API key for provider route",
                 "Failed to refresh token: 403 Forbidden",
                 "invalid_api_key"):
        check(f"not retried: {text[:40]!r}",
              mod.agent_error_is_non_retryable(text) is True)
    for text in ("timeout after 900s", "HTTP 502 Bad Gateway", "",
                 "tool crashed with rc=1"):
        check(f"still retried: {text!r}",
              mod.agent_error_is_non_retryable(text) is False)


def test_distill_gate(mod) -> None:
    d = scratch("revplan-pdf-")
    pdf = d / "tiny.pdf"
    pdf.write_bytes(b"%PDF-1.5\n%%EOF\n")
    before = pdf.stat().st_size
    res = mod.distill_pdf(pdf, min_bytes=10 ** 9)
    check("a pdf below the distill threshold is left alone",
          res.get("ok") is True and res.get("skipped") == "below-threshold"
          and pdf.stat().st_size == before, str(res))


def test_distill_text_change(mod) -> None:
    """A distilled PDF whose extractable text changed is refused (item 4)."""
    d = scratch("revplan-distill-")
    pdf = d / "big.pdf"
    pdf.write_bytes(b"%PDF-1.5\n" + b"x" * 200 + b"\n%%EOF\n")
    before = pdf.stat().st_size
    saved = {name: getattr(mod, name) for name in (
        "run_bounded", "pdf_signature_problem", "_render_output_body_problem",
        "_pdf_page_count", "_pdf_text_digest")}
    _real_which = mod.shutil.which
    def fake_run(argv, **kw):
        out = Path(next(a.split("=", 1)[1] for a in argv if a.startswith("-sOutputFile=")))
        out.write_bytes(b"%PDF-1.5\n" + b"y" * 40 + b"\n%%EOF\n")
        return 0, b"", b""
    try:
        mod.shutil.which = lambda name: "/bin/true" if name in ("gs", "gswin64c") else None
        mod.run_bounded = fake_run
        mod.pdf_signature_problem = lambda p: ""
        mod._render_output_body_problem = lambda p: ""
        mod._pdf_page_count = lambda p: 1
        mod._pdf_text_digest = lambda p: ("AA" if "big.pdf" in str(p) else "BB")
        res = mod.distill_pdf(pdf, min_bytes=1)
    finally:
        mod.shutil.which = _real_which
        for name, value in saved.items():
            setattr(mod, name, value)
    check("a distill that changes the extractable text is refused",
          res.get("ok") is False and "changed the extractable text" in str(res.get("error")),
          str(res))
    check("the refused PDF keeps its original bytes",
          pdf.stat().st_size == before)


def test_render_forwards_compact(mod) -> None:
    """A persistent render asks compile_latex_pdf for the compact/distilled build."""
    root = scratch("revplan-render-")
    src = root / "pkg"; src.mkdir()
    (src / "main.tex").write_text("\\documentclass{article}\\begin{document}x\\end{document}")
    out = root / "pdfs"; out.mkdir()
    seen = {}
    saved = {name: getattr(mod, name) for name in (
        "latex_root_documents", "list_track_files", "_reuse_pdf_record",
        "compile_latex_pdf", "hash_manifest", "manifest_digest")}
    try:
        mod.latex_root_documents = lambda src, gaps=None: ["main.tex"]
        mod.list_track_files = lambda sources, exts=None: []
        mod._reuse_pdf_record = lambda *a, **k: None
        mod.hash_manifest = lambda *a, **k: {"files": {}}
        mod.manifest_digest = lambda *a, **k: "digest"
        def fake_compile(srcp, rel, out_pdf, **kw):
            seen.update(kw)
            Path(out_pdf).parent.mkdir(parents=True, exist_ok=True)
            Path(out_pdf).write_bytes(b"%PDF-1.5\n%%EOF\n")
            return {"ok": True, "tool": "latex", "pages": 1,
                    "pdf_distill": {"ratio": 0.25}}
        mod.compile_latex_pdf = fake_compile
        ctx = type("C", (), {"root": root})()
        docs = mod.render_pdf_set(ctx, "round1", [(src, "", ())], out)
    finally:
        for name, value in saved.items():
            setattr(mod, name, value)
    check("a persistent render passes compact=True", seen.get("compact") is True, str(seen))
    check("the render record carries the pdf_distill result",
          any((d.get("pdf_distill") or {}).get("ratio") == 0.25 for d in docs), str(docs))


def main() -> int:
    mod = load_pipeline()
    test_parse_p(mod)
    test_pkg12(mod)
    test_readiness_split(mod)
    test_non_retryable(mod)
    test_distill_gate(mod)
    test_distill_text_change(mod)
    test_render_forwards_compact(mod)
    import shutil
    for d in TMPDIRS:
        shutil.rmtree(d, ignore_errors=True)
    print()
    if FAILS:
        print(f"FAILED ({len(FAILS)}): " + ", ".join(FAILS))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
