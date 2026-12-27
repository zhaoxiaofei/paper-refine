#!/usr/bin/env python3
"""`decide` publishes <root>/corpus_<root name>/ (plus a sibling zip) after
verifying the judged champion against the pin and advancing its generation
counters.

Run:  python3 .paper_test/test_final_clean_version.py

AGENTS.md rule 5 makes the pin the scored identity: the judged bytes are
verified first, then the generation counter in the user's file names
(cnb-11-2-mainText-b.docx -> cnb-12-2-mainText-b.docx) advances by one and the
references are repointed. The publication must stay byte-stable across a
second `decide` and be usable directly as the next run's --source.

`PAPER_WS` retargets the suite at another copy of the tree.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
spec = importlib.util.spec_from_file_location("paper_fcv", str(WS / "paper_refine_pipeline.py"))
nb = importlib.util.module_from_spec(spec)
sys.modules["paper_fcv"] = nb
spec.loader.exec_module(nb)

STUB = Path(__file__).resolve().parent / "stub_agent.py"
STUB_JUDGE = Path(__file__).resolve().parent / "stub_judge.py"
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


def write(p: Path, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(data, encoding="utf-8")


def cleanup():
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


def test_prefixed_names_and_carried_document_roles():
    print()
    print("== FCV/F11/F13/F47: prefixed figure/table/data names and carried document roles ==")
    tmp = scratch("paper_fcv_roles_")
    d = tmp / "pkg"
    d.mkdir()
    for name in ("Supplementary-Table-1.tex", "Supp-Table-1.tex",
                 "manuscript-Table-1.tex", "source-data-1.tsv",
                 "cnb-11-2-mainText-0x1b21b209af2b.md"):
        (d / name).write_text("content\n", encoding="utf-8")
    counter = nb._increment_final_clean_counters(d)
    names = sorted(p.name for p in d.iterdir())
    check("FCV prefixed table/data names keep their own numbers",
          all(n in names for n in ("Supplementary-Table-1.tex", "Supp-Table-1.tex",
                                   "manuscript-Table-1.tex", "source-data-1.tsv")),
          str(names))
    check("FCV the generation counter still advances a manuscript name",
          "cnb-12-2-mainText-0x1b21b209af2b.md" in names, str(names))
    ctx = SimpleNamespace(
        cfg={"documents": {"manifest_version": 1, "items": [
            {"path": "cnb-11-2-mainText.md", "role": "main_manuscript",
             "submission": True}]}},
        state={})
    try:
        report = nb._remap_published_document_roles(ctx, counter)
        new_path = (ctx.cfg["documents"]["items"][0]["path"])
        check("FCV the carried document-role path advances through the counter map",
              new_path == "cnb-12-2-mainText.md"
              and report.get("changed") is True,
              str((new_path, report)))
        check("FCV the rebuilt in-memory role registry matches the renamed file",
              nb.declared_document_role("cnb-12-2-mainText-0x1b21b209af2b.md")
              == ("main_manuscript", True),
              str(nb.declared_document_role("cnb-12-2-mainText-0x1b21b209af2b.md")))
    finally:
        nb.configure_document_roles({})


def main() -> int:
    print()
    print("== FCV: corpus advances the generation counter ==")
    tmp = scratch("paper_fcv_")
    source = tmp / "source"
    write(source / "cnb-11-2-mainText-b.md", "Abstract\n\n" + ("word " * 100).strip()
          + "\n\nIntroduction\n\n" + ("text " * 200).strip() + "\n\nMethods\n\nx\n")
    write(source / "cnb-11-3-supp-b.tex",
          "\\documentclass{article}\n"
          "\\usepackage{biblatex}\n"
          "\\addbibresource{cnb-11-3-supp-b.bib}\n"
          "\\begin{document}\nsupplementary\n\\end{document}\n")
    write(source / "cnb-11-3-supp-b.bib", "@article{x}\n")
    write(source / "cnb-11-nr-reporting-summary-b.md", "reporting summary\n")
    write(source / "refs.bib", "@article{y}\n")
    write(source / "notes-final.md", "notes\n")
    root = tmp / "root"

    def run(argv):
        return subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py")] + argv,
                              capture_output=True, text=True, timeout=900)

    proc = run(["setup", "--source", str(source), "--root", str(root), "--rounds", "1",
                "--rewrites", "0", "--revises", "1", "--judges", "1"])
    check("FCV setup succeeds", proc.returncode == 0, (proc.stdout + proc.stderr)[-200:])
    proc = run(["run-decide", "--root", str(root),
                "--agent-cmd", json.dumps([sys.executable, str(STUB)]),
                "--judge-agent-cmd", json.dumps([sys.executable, str(STUB_JUDGE)]),
                "--retries", "0"])
    out = proc.stdout + proc.stderr
    check("FCV run-decide succeeds", proc.returncode == 0, out[-300:])
    final = root / nb.final_clean_dirname(root)
    names = sorted(p.name for p in final.rglob("*") if p.is_file()) if final.is_dir() else []
    check("FCV corpus exists and carries files", bool(names), str(names))
    _gl = final / nb.README_AUTHOR_INSTRUCTION_NAME
    _gl_src = root / "non-revised" / nb.README_AUTHOR_INSTRUCTION_NAME
    check("FCV the author's guideline travels with the corpus",
          _gl.is_file() and _gl_src.is_file()
          and _gl.read_bytes() == _gl_src.read_bytes(), str(_gl))
    _mf_path = root / "corpus.manifest.json"
    _mf = json.loads(_mf_path.read_text(encoding="utf-8")) \
        if _mf_path.is_file() else {}
    check("FCV the manifest records the travelled guideline",
          (_mf.get("package") or {}).get("author_guideline")
          == nb.README_AUTHOR_INSTRUCTION_NAME,
          json.dumps((_mf.get("package") or {}).get("author_guideline")))
    check("FCV the travelled guideline stays read-only",
          _gl.is_file() and (_gl.stat().st_mode & 0o777) == 0o444,
          oct(_gl.stat().st_mode & 0o777) if _gl.is_file() else "missing")
    _dread = final / "README-DIRECTORY-STRUCTURE.md"
    check("FCV the corpus documents the human-only guideline in the directory README",
          _dread.is_file() and "HUMAN-ONLY" in _dread.read_text(encoding="utf-8")
          and "The author-provided instruction" in _dread.read_text(encoding="utf-8"))
    check("FCV the published directory README warns that it is auto-generated",
          _dread.is_file() and "DO NOT MODIFY" in _dread.read_text(encoding="utf-8")
          and "AUTO-GENERATED" in _dread.read_text(encoding="utf-8"))
    _dt = _dread.read_text(encoding="utf-8") if _dread.is_file() else ""
    check("FCV the directory README reports the travelled guideline and config as present",
          "| `README-AUTHOR-PROVIDED-INSTRUCTION.xml` | present |" in _dt
          and "| `paper-refine.config.json` | present |" in _dt,
          [l for l in _dt.splitlines() if "GUIDELINE.md` |" in l or "config.json` |" in l])
    _cfg = final / "paper-refine.config.json"
    check("FCV the corpus carries the config the next run inherits", _cfg.is_file(),
          str(names)[:300])
    check("FCV the inherited config is READ-ONLY (the README table says so)",
          _cfg.is_file() and (_cfg.stat().st_mode & 0o777) == 0o444,
          oct(_cfg.stat().st_mode & 0o777) if _cfg.is_file() else "missing")
    if _cfg.is_file():
        _cj = json.loads(_cfg.read_text())
        check("FCV the carried config names the resolved venue",
              bool(_cj.get("venue")) and _cj.get("schema") == 1, _cj)
    check("FCV publication advances the cnb-11-* generation names",
          any(n.startswith("cnb-12-") for n in names)
          and not any(n.startswith("cnb-11-") for n in names), str(names))
    check("FCV the reporting-summary generation advances too",
          any(n.startswith("cnb-12-nr-reporting-summary") for n in names), str(names))
    check("FCV a name whose second dash-field is not an integer is untouched",
          "refs.bib" in names and "notes-final.md" in names)
    tex = next((p for p in final.rglob("*.tex")), None)
    tex_text = tex.read_text(encoding="utf-8") if tex else ""
    check("FCV the LaTeX references are repointed to the incremented bib",
          "cnb-12-3-supp" in tex_text and "cnb-11-" not in tex_text, tex_text[:120])
    _supp_pdf = final / "cnb-12-3-supp-b.pdf"
    check("FCV a missing supplement PDF is compiled into the final package",
          _supp_pdf.is_file() and _supp_pdf.read_bytes().startswith(b"%PDF"),
          str(names))
    decision = json.loads((root / "reports" / "decision.json").read_text(encoding="utf-8"))
    info = decision["final"]["final_clean_version"]
    check("FCV decision.json records the next-generation publication",
          info.get("renamed", 0) == 4
          and bool(info.get("pin_digest"))
          and info.get("pin_digest") == info.get("source_digest")
          and info.get("pin_digest") != info.get("digest"),
          json.dumps(info)[:200])
    cert = decision.get("certification") or {}
    check("FCV the decision records itself as CERTIFIED and the clean copy as published",
          cert.get("certified") is True and cert.get("blockers") == []
          and (cert.get("clean_version") or {}).get("published") is True
          and (cert.get("clean_version") or {}).get("status") == "certified",
          json.dumps(cert)[:200])
    fcv_readme = root / "corpus.readme.md"
    fcv_text = fcv_readme.read_text(encoding="utf-8") if fcv_readme.is_file() else ""
    check("FCV the sibling readme states CERTIFIED and how to reuse the package",
          fcv_readme.is_file() and fcv_text.startswith("# corpus")
          and "Decision: VERIFIED" in fcv_text
          and "setup --source" in fcv_text,
          fcv_text[:200])
    # the same tree is also zipped beside the directory, which is KEPT in place
    zpath = root / (final.name + ".zip")
    znames, zdoc = [], b""
    if zpath.is_file():
        with zipfile.ZipFile(zpath) as zf:
            znames = sorted(zf.namelist())
            zdoc = zf.read(f"{final.name}/cnb-12-2-mainText-b.md") \
                if f"{final.name}/cnb-12-2-mainText-b.md" in znames else b""
    check("FCV the package is compressed into a sibling zip (directory KEPT)",
          zpath.is_file() and final.is_dir()
          and znames and all(n.startswith(f"{final.name}/")
                             for n in znames)
          and any(n.endswith("cnb-12-2-mainText-b.md") for n in znames)
          and zdoc == (final / "cnb-12-2-mainText-b.md").read_bytes(),
          str(znames))
    check("FCV decision.json and the readme record the zip",
          (info.get("zip") or {}).get("path") == str(zpath)
          and (info.get("zip") or {}).get("files") == len(names)
          and str(zpath) in fcv_text, json.dumps(info.get("zip"))[:200])
    # The record validates itself (REV-19): a contradiction is reported by the
    # run that wrote it.
    _dec = json.loads((root / "reports" / "decision.json").read_text())
    check("FCV decision.json passes its own invariants",
          nb.decision_record_problems(_dec) == [], nb.decision_record_problems(_dec))
    _man = json.loads((root / ((nb.FINAL_CLEAN_DIRNAME) + ".manifest.json")).read_text())
    check("FCV the manifest passes its own invariants",
          _man.get("problems") == [] and nb.manifest_record_problems(_man) == [],
          _man.get("problems"))
    _cert_before = _dec.get("certification")
    _ready_before = _dec.get("readiness")
    # idempotence: a second decide leaves the tree byte-identical (no churn)
    before = sorted(nb.sha256_file(p) for p in final.rglob("*") if p.is_file())
    zip_before = nb.sha256_file(zpath)
    proc = run(["decide", "--root", str(root)])
    after = sorted(nb.sha256_file(p) for p in final.rglob("*") if p.is_file())
    check("FCV a second decide leaves corpus unchanged",
          before == after and "unchanged" in (proc.stdout + proc.stderr), out[-120:])
    check("FCV the repeat decide leaves the zip byte-identical (no churn)",
          nb.sha256_file(zpath) == zip_before and zpath.is_file())
    _dec2 = json.loads((root / "reports" / "decision.json").read_text())
    # `clean_version.published`/`action` describe THIS invocation (p20): a
    # second decide reports `unchanged`, not `created`. Everything else in the
    # decision must be byte-stable across two decides.
    def _decision_cert(cert):
        cert = dict(cert or {})
        cv = dict(cert.get("clean_version") or {})
        cv.pop("published", None)
        cv.pop("action", None)
        cert["clean_version"] = cv
        return cert
    check("FCV the decision record is idempotent across two decides",
          _decision_cert(_dec2.get("certification"))
          == _decision_cert(_cert_before)
          and _dec2.get("readiness") == _ready_before,
          "certification/readiness changed on the repeat decide")
    # The published name carries the digest token, so a `.<stamp>` glob would
    # never match it (the test passed vacuously before this fix).
    superseded = list((root / "_superseded").glob(
        f"{nb.FINAL_CLEAN_DIRNAME}_{root.name}*")) \
        if (root / "_superseded").is_dir() else []
    check("FCV no superseded copy was archived on the repeat run", not superseded,
          str(superseded))
    # the published package is a usable --source for the next run
    proc = run(["setup", "--source", str(final), "--root", str(tmp / "next_root"),
                "--rounds", "1"])
    check("FCV the published package seeds the next pipeline run",
          proc.returncode == 0, (proc.stdout + proc.stderr)[-200:])
    check("FCV the next run inherits the author's guideline",
          (tmp / "next_root" / "non-revised" / nb.README_AUTHOR_INSTRUCTION_NAME).is_file())
    check("FCV the published corpus reads its guideline settings",
          isinstance(nb.read_guideline_settings_from_source(final), dict))
    test_prefixed_names_and_carried_document_roles()
    cleanup()
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
        return 1
    print("ALL FINAL-CLEAN-VERSION CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
