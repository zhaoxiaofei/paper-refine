#!/usr/bin/env python3
"""Regression checks for the 2026-12-09 fix-bugs wave 1 candidates.

Covers F01/F02 (deletion-disposition vocabulary: count identity accepted,
explicit fact loss refused), F03 (corrupt DEFLATE readers fall back),
F04 (dangling winner staging symlink), F05 (\\detokenize LaTeX inputs),
F06 (missing p00 bundle refusal), F07 (quoted --root hints),
F08 (judge target/field read-only) and F10 (absolute evidence-area paths).

Run:  python3 .paper_test/test_fix_bugs_20261209_wave1.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from write_quality_fixture_lib import audit_fixture  # noqa: E402
spec = importlib.util.spec_from_file_location("pp_wave1209", ROOT / "paper_refine_pipeline.py")
pp = importlib.util.module_from_spec(spec)
sys.modules["pp_wave1209"] = pp
spec.loader.exec_module(pp)

FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix):
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


# ---------------------------------------------------------------------------
# F01/F02 -- _deletion_disposition_ok
# ---------------------------------------------------------------------------
ARCHIVED_F01 = (
    "OK — the base and revised payload documents have the same 173 docx "
    "paragraphs; the three reworded paragraphs (F-002, F-011, F-026) and the "
    "F-009/F-012/X-906 edits keep every base fact and number, and the "
    "supplement's split only adds a paragraph break before \"The workflow "
    "proceeds in seven stages.\""
)


def test_f01_count_identity():
    print("\n== F01: a document/count identity claim disposes the seed's empty row ==")
    check("archived row accepted (empty seed row)",
          pp._deletion_disposition_ok(ARCHIVED_F01, allow_nothing_removed=True))
    check("same N docx paragraphs accepted",
          pp._deletion_disposition_ok(
              "OK — the base and revised payload documents have the same 173 docx paragraphs",
              allow_nothing_removed=True))
    check("same document accepted",
          pp._deletion_disposition_ok("OK — same document", allow_nothing_removed=True))
    check("same content control accepted",
          pp._deletion_disposition_ok(
              "OK — the base and revised payload documents have the same content",
              allow_nothing_removed=True))
    sb = scratch("f01_seed_") / "sb"
    (sb / "revision_audit").mkdir(parents=True)
    (sb / "revision_audit" / "DELETED_PARAGRAPHS.md").write_text(
        "| # | document | line | paragraph | disposition |\n"
        "|---|---|---|---|---|\n"
        f"| - | — | — | no base prose paragraph was removed | {ARCHIVED_F01} |\n",
        encoding="utf-8")
    probs = pp.deletion_audit_problems(
        sb, expected_rows=0, expected_paragraphs=[], expected_occurrences=[])
    check("the full deletion-audit gate accepts the archived seed row",
          probs == [], str(probs))


def test_f02_fact_loss_refused():
    print("\n== F02: an un-negated loss of a fact/value/number is refused ==")
    bad = (
        "OK — duplicate sentence; every fact was lost",
        "OK — identical paragraph, but its value was lost",
        "OK — the paragraph is a duplicate and the number was dropped",
        "OK — same fact, now deleted",
        # the widened count identity of F01 must not hide a loss clause
        "OK — same 173 docx paragraphs; every fact was lost",
        "OK — the duplicate was removed and the value was discarded",
        # R02: a negation of an earlier noun must not suppress a later loss
        "OK — duplicate; no facts were lost but one value was dropped",
        "OK — duplicate sentence; no fact lost, although the number was deleted",
        "OK — duplicate; the value was not lost but the data were dropped",
    )
    for text in bad:
        check(f"refused: {text[:64]!r}",
              not pp._deletion_disposition_ok(text, allow_nothing_removed=False))
    good = (
        "OK — duplicate; no fact lost",
        "OK — the duplicate sentence was removed",
        "OK — the duplicate is removed",
        "OK — every fact survives in Results",
        # R01: a positive relocation/survival claim is not a loss
        "OK — the deleted paragraph's facts moved to Results",
        "OK — the data were removed from Table 1 and now appear in Table 2",
        "OK — the fact was removed from the abstract and restated in the Results section",
    )
    for text in good:
        check(f"accepted: {text[:64]!r}",
              pp._deletion_disposition_ok(text, allow_nothing_removed=False))


def test_f03_corrupt_deflate_fallback():
    print("\n== F03: corrupt DEFLATE members take the documented empty fallback ==")
    import struct
    import zipfile

    path = scratch("f03_deflate_") / "corrupt.docx"
    doc = ('<?xml version="1.0" encoding="UTF-8"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           '<w:body><w:p><w:r><w:t>Hello</w:t></w:r></w:p></w:body></w:document>')
    styles = ('<?xml version="1.0" encoding="UTF-8"?>'
              '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
              '<w:style w:type="paragraph" w:styleId="Heading1">'
              '<w:name w:val="heading 1"/></w:style></w:styles>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/'
                   'package/2006/content-types"/>')
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml", styles)
    with zipfile.ZipFile(path) as z:
        infos = {i.filename: i for i in z.infolist()}
    raw = bytearray(path.read_bytes())
    for name in ("word/document.xml", "word/styles.xml"):
        info = infos[name]
        nlen, xlen = struct.unpack_from("<HH", raw, info.header_offset + 26)
        start = info.header_offset + 30 + nlen + xlen
        raw[start:start + info.compress_size] = b"\xff" * info.compress_size
    path.write_bytes(raw)

    fspec = importlib.util.spec_from_file_location("pdfmt_wave1209", ROOT / "paper_docx_format.py")
    fmt = importlib.util.module_from_spec(fspec)
    sys.modules["pdfmt_wave1209"] = fmt
    fspec.loader.exec_module(fmt)
    for name, fallback in (("template_style_roles", {}),
                           ("empty_paragraph_slots_from_template", [])):
        try:
            got = getattr(fmt, name)(path)
            check(f"{name} falls back to {fallback!r}", got == fallback, repr(got))
        except Exception as e:  # noqa: BLE001 - the bug is the escaping exception
            check(f"{name} falls back to {fallback!r}", False,
                  f"raised {type(e).__name__}: {e}")


def test_f04_dangling_winner_tmp():
    print("\n== F04: a dangling round<N>_winner.tmp is cleared, not left to mkdir ==")
    src = (ROOT / "paper_pipeline_parts/p08_selection_driver.py").read_text(encoding="utf-8")
    check("concern-scoped staging guards is_symlink() or exists()",
          "if win_tmp.is_symlink() or win_tmp.exists():" in src)
    d = scratch("f04_winner_")
    tmp = d / "round1_winner.tmp"
    tmp.symlink_to(d / "missing-target")
    raised = None
    try:
        tmp.mkdir(parents=True, exist_ok=True)
    except FileExistsError as e:
        raised = e
    check("primitive: dangling symlink is invisible to exists() but mkdir raises",
          not tmp.exists() and tmp.is_symlink() and raised is not None)



def test_f05_detokenize_tex_inputs():
    print("\n== F05: \\detokenize{...} LaTeX paths join the input closure ==")
    root = scratch("f05_detok_") / "pkg"
    (root / "raw-data").mkdir(parents=True)
    (root / "raw-data" / "x.tsv").write_text("a\tb\n", encoding="utf-8")
    tex = (r"\pgfplotstableread[col sep=tab]{\detokenize{raw-data/x.tsv}}"
           r"{\loadedtable}")
    (root / "main.tex").write_text(tex, encoding="utf-8")
    check("the wrapped target is extracted",
          bool(pp.tex_input_targets(tex)), repr(pp.tex_input_targets(tex)))
    check("the wrapper resolves to the real path",
          "raw-data/x.tsv" in pp._tex_target_candidates(r"\detokenize{raw-data/x.tsv}"))
    closure, sources = pp.tex_input_closure(root, ["raw-data"])
    check("the closure carries the wrapped input",
          "raw-data/x.tsv" in closure, sorted(closure))
    check("PKG-10 exempts the carried target",
          pp.pkg10_reference_exempt(root, "raw-data/x.tsv", {"closure": closure}, ())
          == (True, "a .tex file in the area's parent directory inputs it"))
    check("a bare (unwrapped) input control still resolves",
          pp.tex_input_targets(r"\includegraphics{raw-data/x.tsv}")
          == ["raw-data/x.tsv"])


def test_f06_missing_p00_refusal():
    print("\n== F06: a bundle missing p00_prelude.py refuses cleanly ==")
    bundle = scratch("f06_bundle_")
    shutil.copy2(ROOT / "paper_refine_pipeline.py", bundle / "paper_refine_pipeline.py")
    shutil.copytree(ROOT / "paper_pipeline_parts", bundle / "paper_pipeline_parts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (bundle / "paper_pipeline_parts" / "p00_prelude.py").unlink()
    proc = subprocess.run([sys.executable, "paper_refine_pipeline.py", "--help"],
                          cwd=str(bundle), capture_output=True, text=True, timeout=120)
    out = proc.stdout + proc.stderr
    check("the loader refuses instead of raising a part NameError",
          proc.returncode != 0 and "NameError" not in out, out[-300:])
    check("the refusal names the missing part and the loader",
          "p00_prelude.py" in out and "refusing to start" in out, out[-300:])


def test_f07_quoted_root_hint():
    print("\n== F07: status quotes a --root that contains spaces ==")
    root = scratch("f07_root_") / "root with space"
    root.mkdir(parents=True)
    (root / "pipeline_config.json").write_text("{}", encoding="utf-8")
    (root / "state.json").write_text(json.dumps(
        {"version": 3, "runs": {}, "rounds": {}, "pinned": [], "log": [],
         "pipeline": {}, "config": {}}), encoding="utf-8")
    proc = subprocess.run([sys.executable, "paper_refine_pipeline.py", "status",
                           "--root", str(root)],
                          cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    out = proc.stdout + proc.stderr
    check("status succeeds", proc.returncode == 0, out[-300:])
    check("the next-command hint quotes the root",
          f"--root '{root}'" in out, out[-300:])
    check("the hint never carries the raw unquoted root",
          f"--root {root}" not in out, out[-300:])


# F08 -- judge materialization helpers (the anonymized-judging fixture pattern)
def _f08_source(tmp: Path) -> Path:
    src = tmp / "source"
    (src / "raw-data").mkdir(parents=True)
    (src / "manuscript-b.md").write_text("# Title\n\nBody text.\n", encoding="utf-8")
    (src / "refs-b.bib").write_text("@article{x}\n", encoding="utf-8")
    (src / "raw-data" / "data.tsv").write_text("a\tb\n", encoding="utf-8")
    return src


def _f08_root(tmp: Path):
    src = _f08_source(tmp)
    root = tmp / "root"
    (root / "runs").mkdir(parents=True)
    (root / "reports").mkdir()
    shutil.copytree(src, root / "non-revised")
    pristine = root / "non-revised"
    ctx = pp.Ctx(root)
    ctx.cfg = {"rounds": 1, "judges": 1, "rewrites": [1], "revises": [1],
               "source": str(src)}
    ctx.state = {"version": pp.STATE_VERSION, "runs": {}, "rounds": {}, "pinned": [],
                 "log": [], "source_manifest": pp.hash_manifest(pristine),
                 "original_digest": pp.corpus_tree_digest(pristine),
                 "original_content_fingerprint":
                     pp.corpus_content_set_fingerprint([(pristine, "", ())]),
                 "judge_salt": "readonlysalt", "config": ctx.cfg, "source": str(src)}
    a1 = pp.rid_a1(1)
    shutil.copytree(pristine, root / "runs" / a1 / "base")
    rec = ctx.register(a1, "a1", 1, f"runs/{a1}", source_id=pp.ORIGINAL_ID)
    rec["status"] = "done"
    audit_fixture(pp, ctx, rec)
    rec["corpus_digest"] = pp.recompute_corpus_digest(ctx, 1, "a1")
    rec["content_fingerprint"] = pp.corpus_content_fingerprint(ctx, 1, "a1")
    return ctx


def _f08_arm(ctx, vid: str, text: str):
    rid = pp.rid_for_fresh(1, vid)
    out = ctx.root / "runs" / rid / pp.output_dir_for_vid(vid)
    out.mkdir(parents=True, exist_ok=True)
    (out / "manuscript-p.md").write_text(text, encoding="utf-8")
    rec = ctx.register(rid, pp.arm_of_vid(vid), 1, f"runs/{rid}",
                       produces=vid, source_id="a1")
    rec["status"] = "done"
    audit_fixture(pp, ctx, rec)
    rec["corpus_digest"] = pp.recompute_corpus_digest(ctx, 1, vid)
    rec["content_fingerprint"] = pp.corpus_content_fingerprint(ctx, 1, vid)
    return rec


def test_f08_judge_views_readonly():
    print("\n== F08: a materialized judge target/ and field/ are read-only ==")
    tmp = scratch("f08_judge_")
    ctx = _f08_root(tmp)
    for vid in ("wstruct1", "a2", "i1", "i2", "i3"):
        _f08_arm(ctx, vid, f"# {vid}\n\nbody {vid}\n")
    field, _dropped = pp.build_field(ctx, 1)
    ids = pp.materialize_judges(ctx, 1, field)
    check("the judge wave materialized", bool(ids), str(ids))
    rec = ctx.run(ids[0])
    sb = ctx.sandbox_of(rec)
    check("the read-only chmod keeps the input postcheck green",
          pp.input_mismatches(ctx, rec) == [], str(pp.input_mismatches(ctx, rec)))
    for area in ("target", "field"):
        d = sb / area
        check(f"{area}/ is a 0555 directory",
              stat.S_IMODE(d.stat().st_mode) == 0o555, oct(stat.S_IMODE(d.stat().st_mode)))
        files = [p for p in d.rglob("*") if p.is_file()]
        check(f"every {area}/ file is 0444",
              files and all(stat.S_IMODE(p.stat().st_mode) == 0o444 for p in files))
        blocked = None
        try:
            (d / "judge-write-probe.txt").write_text("x", encoding="utf-8")
        except PermissionError as exc:
            blocked = exc
        check(f"a write under {area}/ raises PermissionError", blocked is not None)


def test_f10_absolute_evidence_paths():
    print("\n== F10: an unrelated work/data ancestor does not hide an evidence area ==")
    es = importlib.util.spec_from_file_location(
        "evidence_names_wave1209",
        ROOT / "paper-skills/paper-review/scripts/evidence_names.py")
    en = importlib.util.module_from_spec(es)
    es.loader.exec_module(en)
    never = re.compile(r"(?!x)x")
    cases = (
        ("/home/user/work/pkg/llm-review-feedback/review-0x4f3a9c1dead.txt", True),
        ("/home/user/work/pkg/raw-data/x.tsv", True),
        ("/home/user/data/pkg/base/raw-data/x.tsv", True),
        ("supp/raw-data/x.tsv", False),
        ("/abs/pkg/supp/raw-data/x.tsv", False),
        ("/abs/pkg/supp/base/raw-data/x.tsv", False),
    )
    for path, want in cases:
        got = en.is_evidence(path, never, never)
        check(f"{path} -> {want}", got is want, f"got {got}")

    work_pkg = scratch("f10_work_") / "work" / "pkg"
    (work_pkg / "llm-review-feedback").mkdir(parents=True)
    feedback = work_pkg / "llm-review-feedback" / "review-0x4f3a9c1dead.txt"
    feedback.write_text("the LLM review: figure 2's legend is wrong\n", encoding="utf-8")
    proc = subprocess.run([sys.executable, str(ROOT / "paper-skills/paper-review/scripts/"
                                                 "count_words.py"), str(feedback)],
                          capture_output=True, text=True, timeout=120)
    check("count_words.py refuses the feedback file under a work/ ancestor",
          proc.returncode == 1 and "evidence" in (proc.stdout + proc.stderr).lower(),
          (proc.stdout + proc.stderr)[-300:])


def main() -> int:
    test_f01_count_identity()
    test_f02_fact_loss_refused()
    test_f03_corrupt_deflate_fallback()
    test_f04_dangling_winner_tmp()
    test_f05_detokenize_tex_inputs()
    test_f06_missing_p00_refusal()
    test_f07_quoted_root_hint()
    test_f08_judge_views_readonly()
    test_f10_absolute_evidence_paths()
    for d in TMPDIRS:
        try:
            pp.make_tree_writable(d)
        except Exception:  # noqa: BLE001 - cleanup must not mask the test result
            pass
        shutil.rmtree(d, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} FAILED")
        return 1
    print("\nall checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
