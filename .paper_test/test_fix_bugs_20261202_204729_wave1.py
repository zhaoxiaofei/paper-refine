#!/usr/bin/env python3
"""Regression suite for the 2026-12-02 fix-bugs wave 1.

Each check pins one confirmed candidate from
debug_runs/20261202-204729/02_verify_findings/verified_findings. Run:

    python3 .paper_test/test_fix_bugs_20261202_204729_wave1.py
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
spec = importlib.util.spec_from_file_location("paper_fix1202", str(WS / "paper_refine_pipeline.py"))
pp = importlib.util.module_from_spec(spec)
sys.modules["paper_fix1202"] = pp
spec.loader.exec_module(pp)

_fmt_spec = importlib.util.spec_from_file_location(
    "paper_fix1202_fmt", str(WS / "paper_docx_format.py"))
fmt = importlib.util.module_from_spec(_fmt_spec)
sys.modules["paper_fix1202_fmt"] = fmt
_fmt_spec.loader.exec_module(fmt)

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


def write(p: Path, data: str, mode: int = None) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(data, encoding="utf-8")
    if mode is not None:
        os.chmod(p, mode)


def cleanup() -> None:
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# F10/F11/F12/F13/F39 -- publication serves the pinned bytes
# ---------------------------------------------------------------------------
def test_publication_is_the_pin() -> None:
    print("\n== F10/F11/F13/F39: publication preserves the judged names and digest ==")
    root = scratch("fix1202_pub_")
    write(root / "pipeline_config.json",
          json.dumps({"rounds": 1, "judges": [1], "source": "/tmp/src",
                      "venue": "generic"}))
    winner = root / "round1_winner"
    write(winner / "cnb-11-main-b.md", "Abstract\n\nMethods\n")
    write(winner / "Fig-1.png", "not-a-real-png")
    write(winner / "data-2024-05.tsv", "a\tb\n")
    pin_digest = pp.manifest_digest(pp.corpus_dir_manifest(winner))
    ctx = pp.Ctx(root)
    ctx.load(need_cfg=False)
    final = {"stored": {"winner_dir": "round1_winner", "champion": "a2", "round": 1},
             "pin": {"id": "r1_a2", "digest": pin_digest}}
    result = pp.publish_final_clean(ctx, final, True, "")
    published = Path(str(result.get("path") or ""))
    # The published directory also carries the pipeline's BOOKKEEPING files
    # (the directory README, the inherited config, the author guideline): they
    # are outside the corpus identity, so the pinned-name comparison excludes
    # them.
    names = sorted(p.name for p in published.rglob("*")
                   if p.is_file() and not pp.is_bookkeeping_name(p.name)) \
        if published.is_dir() else []
    check("F11 publication returns the next-generation names and the pin source digest",
          result.get("digest") != pin_digest
          and result.get("pin_digest") == pin_digest
          and result.get("source_digest") == pin_digest
          and names == ["Fig-1.png", "cnb-12-main-b.md", "data-2024-05.tsv"],
          f"digest={result.get('digest')} pin={result.get('pin_digest')} names={names}")
    check("F10/J11 no ordinary figure/table/date name is renamed",
          result.get("renamed", -1) == 1
          and "Fig-1.png" in names and "data-2024-05.tsv" in names
          and "cnb-12-main-b.md" in names, str(names))
    check("F39 the publication gate refuses a digest that differs from the pin",
          bool(pp.final_clean_publication_problems(
              {"digest": "a", "pin_digest": "b", "files": 1})))
    check("F39 ... and accepts the published pin",
          pp.final_clean_publication_problems(result) == [], str(result.get("digest")))
    doc = (WS / "paper_pipeline_parts/p12_conflicts_decide.py").read_text(encoding="utf-8")
    check("F13 the publish path uses the generation counter",
          "_increment_final_clean_counters(tmp)" in doc)
    fcv = (WS / ".paper_test/test_final_clean_version.py").read_text(encoding="utf-8")
    check("F12 the FCV suite encodes the next-generation contract",
          "cnb-12-2-mainText-b.md" in fcv
          and 'info.get("pin_digest") != info.get("digest")' in fcv)


# ---------------------------------------------------------------------------
# F14/F15/F18/F45 -- raw_data migration
# ---------------------------------------------------------------------------
def _migration(files):
    base = scratch("fix1202_mig_")
    pristine = base / "non-revised"
    (pristine / "raw_data").mkdir(parents=True)
    (pristine / "raw_data" / "fig.png").write_bytes(b"x")
    for rel, data in files.items():
        p = pristine / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            p.write_bytes(data)
        else:
            p.write_text(data, encoding="utf-8")
    info = pp.migrate_legacy_raw_data_area(SimpleNamespace(pristine=str(pristine)))
    return pristine, info


def _deflate_docx(xml: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", xml)
    return buf.getvalue()


def test_raw_data_migration() -> None:
    print("\n== F14/F15/F45/F18: raw_data migration and existing roots ==")
    real_docx = _deflate_docx("<w:t>See raw_data/fig.png</w:t>")
    assert b"raw_data" not in real_docx       # a real DEFLATE container hides it
    pristine, info = _migration({
        "main.md": 'A raw_data/fig.png\nB Path("raw_data")\nC load_raw_data()\n',
        "data.csv": "path\nraw_data/fig.png\n",
        "notes.html": "<a href='raw_data/fig.png'>x</a>\n",
        "main.docx": b"PK\x03\x04 raw_data/fig.png",
        "real.docx": real_docx,
        "clean.docx": _deflate_docx("<w:t>No raw-data reference</w:t>"),
        "paper.pdf": b"%PDF-1.4 token absent from the container bytes",
    })
    check("F14 a quoted bare token and the common text formats are repointed",
          'Path("raw-data")' in (pristine / "main.md").read_text(encoding="utf-8")
          and "raw-data/fig.png" in (pristine / "data.csv").read_text(encoding="utf-8")
          and "raw-data/fig.png" in (pristine / "notes.html").read_text(encoding="utf-8"),
          (pristine / "main.md").read_text(encoding="utf-8"))
    check("F14 an identifier mention is not rewritten",
          "load_raw_data()" in (pristine / "main.md").read_text(encoding="utf-8"))
    check("F14/R02 a raw blob and a real DEFLATE docx are both reported",
          sorted(info.get("binary_refs") or []) == ["main.docx", "real.docx"],
          str(info.get("binary_refs")))
    check("F14/R02 an un-inspected PDF is a named coverage gap, not a clean success",
          "paper.pdf" in (info.get("unreadable") or [])
          and "clean.docx" not in (info.get("unreadable") or [])
          and "clean.docx" not in (info.get("binary_refs") or []), str(info))
    check("F14 the migration reports success and the repointed count",
          info.get("migrated") is True and info.get("repointed_refs", 0) >= 4,
          str(info.get("repointed_refs")))

    pristine, info = _migration({
        "links.md": ("A https://example.org/api?file=raw_data/fig.png\n"
                     "B https://example.org/raw_data/fig.png\n"
                     "C raw_data/fig.png\n"
                     "D supp/raw_data/fig.png\n"),
    })
    text = (pristine / "links.md").read_text(encoding="utf-8")
    check("F15 a URL query value is not rewritten",
          "?file=raw_data/fig.png" in text and "?file=raw-data/fig.png" not in text, text)
    check("F15 the direct host path stays external",
          "https://example.org/raw_data/fig.png" in text, text)
    check("F15 the local reference is repointed and the nested one is not",
          "\nC raw-data/fig.png" in text and "supp/raw_data/fig.png" in text, text)

    base = scratch("fix1202_f45_")
    pristine = base / "non-revised"
    (pristine / "raw_data").mkdir(parents=True)
    (pristine / "raw_data" / "fig.png").write_bytes(b"x")
    (pristine / "raw-data").write_text("ordinary submission file\n", encoding="utf-8")
    try:
        pp.migrate_legacy_raw_data_area(SimpleNamespace(pristine=str(pristine)))
        refused = False
    except SystemExit as exc:
        refused = exc.code == 2
    # F13 (2026-12-03) supersedes the old F45 warning contract: leaving the
    # legacy area unmigrated made raw_data/submit* submission content, so the
    # migration now refuses a blocking non-directory instead.
    check("F13/F45 a plain FILE named raw-data refuses the migration and is untouched",
          refused
          and (pristine / "raw-data").read_text(encoding="utf-8")
          == "ordinary submission file\n")

    # F10 (2026-12-03) supersedes R03: the rename is SETUP-ONLY. A later
    # run/retry/decide must REFUSE a root that still carries
    # non-revised/raw_data/ instead of repeating the migration on the pristine
    # copy (which used to rewrite/chmod 0444 evidence and refresh the digest).
    for cmd_file, verb in (("p09_setup.py", "run"),
                           ("p12_conflicts_decide.py", "decide"),
                           ("p16_retry.py", "retry")):
        src = (WS / "paper_pipeline_parts" / cmd_file).read_text(encoding="utf-8")
        check(f"F10 {verb} no longer calls the existing-root migration",
              "migrate_legacy_area_in_existing_root" not in src)
    root = scratch("fix1203_f10root_")
    (root / "pipeline_config.json").write_text(
        json.dumps({"rounds": 1, "judges": [1], "source": "/tmp/src",
                    "venue": "generic"}), encoding="utf-8")
    old = root / "non-revised" / "raw_data"
    old.mkdir(parents=True)
    (old / "fig.png").write_bytes(b"x")
    ctx = pp.Ctx(root)
    try:
        ctx.load(need_cfg=False)
        refused = False
    except SystemExit as exc:
        refused = exc.code == 1
    check("F10 loading a root with non-revised/raw_data/ refuses and leaves it untouched",
          refused and old.is_dir() and (old / "fig.png").is_file()
          and not (root / "non-revised" / "raw-data").exists())
    check("F10 the canonical predicates keep no raw_data read fallback",
          pp.is_evidence_rel("raw_data/x") is False
          and pp.is_raw_data_rel("raw_data/x") is False)


# ---------------------------------------------------------------------------
# F01/F02 -- benchmark disclosure surfaces
# ---------------------------------------------------------------------------
def test_benchmark_disclosure() -> None:
    print("\n== F01/F02: seeded-benchmark values are not shipped ==")
    sweeps = (WS / "paper-skills/paper-review/references/sweeps.md").read_text(encoding="utf-8")
    prompt = (WS / "paper-skills/prompts/identify_issues.prompt.md").read_text(encoding="utf-8")
    for token in ("F-027", "71,402", "E. coli spike-in", "p = 0.021",
                  "Validation: iteration-1"):
        check(f"F01 neither shipped reference carries {token!r}",
              token not in sweeps and token not in prompt)
    lines = prompt.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("## APPENDIX: Sweeps"))
    stop = next(i for i, ln in enumerate(lines) if ln.startswith("## APPENDIX: Discovery"))
    appendix = "\n".join(lines[start + 1:stop]).strip()
    check("F01 the prompt appendix still equals sweeps.md", appendix == sweeps.strip())

    base = scratch("fix1202_freeze_")
    skills = base / "paper-skills"
    write(skills / "paper-review" / "SKILL.md", "skill\n")
    write(skills / "README.md", "seeded-defect benchmark 12/12\n")
    write(skills / "CHANGELOG.md", "changes\n")
    write(skills / "tests" / "probe_hardcases.py", "x = 1\n")
    out = scratch("fix1202_frozen_")
    pp.copy_asset_dirs(base, out)
    frozen = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    check("F02 the frozen skills tree carries no README/CHANGELOG/tests",
          frozen == ["paper-skills/paper-review/SKILL.md"], str(frozen))
    check("F02 the frozen manifest matches its source (same exclusion)",
          pp.asset_dir_digest(base, "paper-skills")
          == pp.asset_dir_digest(out, "paper-skills"))


# ---------------------------------------------------------------------------
# F09 -- skill evidence predicates are top-level only
# ---------------------------------------------------------------------------
def test_skill_evidence_predicates() -> None:
    print("\n== F09: nested supp/raw-data is submission content in the skill too ==")
    scripts = WS / "paper-skills/paper-review/scripts"
    en_spec = importlib.util.spec_from_file_location(
        "fix1202_evidence_names", str(scripts / "evidence_names.py"))
    evidence_names = importlib.util.module_from_spec(en_spec)
    en_spec.loader.exec_module(evidence_names)
    cc_spec = importlib.util.spec_from_file_location(
        "fix1202_convert_corpus", str(scripts / "convert_corpus.py"))
    convert_corpus = importlib.util.module_from_spec(cc_spec)
    cc_spec.loader.exec_module(convert_corpus)
    _never = re.compile(r"(?!x)x")
    check("F09 the skill keeps the top-level area as evidence",
          evidence_names.is_evidence("raw-data/x.tsv", _never, _never) is True
          and convert_corpus.is_raw_data_rel("raw-data/x.tsv") is True)
    check("F09 a nested supp/raw-data/ is ordinary submission content",
          evidence_names.is_evidence("supp/raw-data/submit-table.csv", _never, _never) is False
          and convert_corpus.is_raw_data_rel("supp/raw-data/submit-table.csv") is False
          and convert_corpus.evidence_area_of("supp/raw-data/submit-table.csv") == "")

    # R01: the standalone scripts accept absolute paths, and the review prompts
    # run from the package/sandbox root with a documented SUBMISSION_DIR.
    cw_spec = importlib.util.spec_from_file_location(
        "fix1202_count_words", str(scripts / "count_words.py"))
    count_words = importlib.util.module_from_spec(cw_spec)
    cw_spec.loader.exec_module(count_words)
    check("R01 an absolute raw-data path is still evidence",
          evidence_names.is_evidence("/abs/pkg/raw-data/x.tsv", _never, _never) is True)
    check("R01 a documented SUBMISSION_DIR-prefixed path is still evidence",
          evidence_names.is_evidence("base/raw-data/x.tsv", _never, _never) is True
          and evidence_names.is_evidence("non-revised/raw-data/x.tsv", _never, _never) is True)
    check("R01 count_words keeps the evidence guard for those forms",
          count_words.is_evidence_path("/abs/pkg/raw-data/x.tsv") is True
          and count_words.is_evidence_path("base/raw-data/x.tsv") is True
          and count_words.is_evidence_path("supp/raw-data/x.tsv") is False)


# ---------------------------------------------------------------------------
# F26/F27/F38/F42/F48/F50/F53/F54 -- bounded local defects
# ---------------------------------------------------------------------------
def test_single_defects() -> None:
    print("\n== F26/F27/F38/F42/F48/F50/F53/F54 ==")
    rows = [{"disposition": f"OK — reference entry beginning 'Smith {i}' is unchanged (para {i})"}
            for i in range(1, 47)]
    check("F26 46 per-row reference dispositions are not one template",
          pp.disposition_artifact_problems(rows) == [],
          str(pp.disposition_artifact_problems(rows))[:200])
    generic = [{"disposition": f"OK — see section {i} for the reason"} for i in range(1, 30)]
    check("F26 a genuine templated closure is still reported",
          bool(pp.disposition_artifact_problems(generic)))

    # F27: a symlinked parent must refuse the --json write before it happens.
    base = scratch("fix1202_lookup_")
    outside = scratch("fix1202_outside_")
    (base / "pkg").mkdir()
    (base / "link").symlink_to(outside, target_is_directory=True)
    target = str(base / "link" / "report.json")
    original = fmt.__dict__.get("lookup_kind")

    def _fake_lookup(kind, query, timeout=None):
        return {"kind": kind or "preprint", "query": query, "verdict": "absent",
                "hits": [], "errors": []}

    fmt.lookup_kind = _fake_lookup
    try:
        rc = fmt.cmd_lookup(SimpleNamespace(json=target, query="q", q=[],
                                            kind="preprint", timeout=1))
    finally:
        if original is not None:
            fmt.lookup_kind = original
    check("F27 lookup --json refuses a symlinked parent (exit 2, no file)",
          rc == 2 and not (outside / "report.json").exists(), f"rc={rc}")

    empty = scratch("fix1202_ready_")
    check("F38 the public readiness default is the filename-prefix policy",
          pp.package_readiness({"path": str(empty), "hygiene": {}})["submission_ready"]
          is False
          and pp.package_readiness({"path": str(empty), "hygiene": {}},
                                   submission_policy="filename-prefix")["submission_ready"]
          is False)
    comment = (WS / "paper_pipeline_parts/p12_conflicts_decide.py").read_text(encoding="utf-8")
    check("F42 the operator comment names the root-suffixed directory",
          "corpus_<root name>`" in comment
          and "setup --source <root>/corpus`" not in comment)

    check("F48 concern rows: a non-list member is a schema error, not a TypeError",
          any("must be a list" in e for e in
              pp.concern_audit_artifact_problems({"rows": 5, "coverage": []},
                                                 ["R1"], WS)))
    check("F48 response rows: a non-list member is a schema error, not a TypeError",
          any("must be a list" in e for e in
              pp.response_audit_artifact_problems({"rows": 5}, ["R1"], WS)))
    check("F48 coverage: a non-list member is a schema error, not a TypeError",
          any("must be a list" in e for e in
              pp.concern_audit_artifact_problems(
                  {"rows": [{"id": "R1", "verdict": "confirmed"}], "coverage": 7},
                  ["R1"], WS)))

    note = ["an SVG metadata element could not be stripped; inspect the judge view "
            "for author metadata"]
    check("F50 the residual-SVG note is an omission", pp._judge_view_omission(note))
    svg = scratch("fix1202_svg_") / "fig.svg"
    # A self-closing <metadata/> survives the element remover: the sanitizer
    # knows it could not strip it and must return the omission sentinel.
    svg.write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg"><metadata/></svg>')
    _data, _notes = pp._transform_view_file("fig.svg", svg, {"fig.svg": "f0001.svg"})
    _fm, survivors, omitted = pp._view_plan([("fig.svg", svg)], 1, "v1", "seed")
    check("F50 an SVG with residual metadata is omitted from the judge view",
          _data is None and pp._judge_view_omission(_notes)
          and "fig.svg" in omitted and not survivors,
          f"data={_data} notes={_notes} omitted={omitted}")

    src = scratch("fix1202_mode_src_")
    dst = scratch("fix1202_mode_dst_")
    write(src / "raw" / "a.txt", "new\n")
    write(dst / "raw" / "a.txt", "old\n", mode=0o444)
    os.chmod(dst / "raw", 0o555)
    pp.copy_into(src, dst)
    check("F53 copy_into restores a pre-existing read-only destination directory",
          stat.S_IMODE((dst / "raw").stat().st_mode) == 0o555,
          oct(stat.S_IMODE((dst / "raw").stat().st_mode)))

    check("F54 generic filler is not a re-runnable basis",
          pp._defect_basis_ok("trust me") is False
          and pp._defect_basis_ok("some words here") is False)
    check("F54 real locators/quotes remain accepted",
          pp._defect_basis_ok("base/main.md:4") is True
          and pp._defect_basis_ok("paragraph 4 quotes 'the value is 3'") is True)


# ---------------------------------------------------------------------------
# F18/F22/F23/F49 -- static contract checks for CLI/policy paths
# ---------------------------------------------------------------------------
def test_static_contracts() -> None:
    print("\n== F22/F23/F49: CLI and recorded-contract checks ==")
    doc = (WS / "paper_pipeline_parts/p12_conflicts_decide.py").read_text(encoding="utf-8")
    check("F22 both sync-code asset copies are wrapped in the named refusal",
          doc.count("sync-code: cannot freeze the maintained") == 2)
    check("F22 copy_asset_dirs still refuses a symlinked asset tree",
          "refusing to freeze asset directory" in
          (WS / "paper_pipeline_parts/p04_utils.py").read_text(encoding="utf-8"))
    journal = (WS / "paper_pipeline_parts/p07_stage_quality_journal.py").read_text(encoding="utf-8")
    check("F23 the publish docstring never promises the analysis code ships",
          "never part of the submission" in journal)
    scheduler = (WS / "paper_pipeline_parts/p08_selection_driver.py").read_text(encoding="utf-8")
    decision = (WS / "paper_pipeline_parts/p12_conflicts_decide.py").read_text(encoding="utf-8")
    check("F49 the round plan's edges are persisted on the state record",
          'ctx.state.setdefault("round_run_plans"' in scheduler)
    check("F49 decision.json carries the recorded DAG",
          '"run_dag": dict(ctx.state.get("round_run_plans") or {})' in decision)


def main() -> int:
    print()
    test_publication_is_the_pin()
    test_raw_data_migration()
    test_benchmark_disclosure()
    test_skill_evidence_predicates()
    test_single_defects()
    test_static_contracts()
    cleanup()
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
        return 1
    print("ALL FIX-BUGS-20261202-WAVE1 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
