#!/usr/bin/env python3
"""Fix-bugs regressions for the 2026-12-11 wave.

Run:  python3 .paper_test/test_fix_bugs_20261211_024656.py

Covers the confirmed candidates of run 20261211-024656:
  F01/F02/F04  old-root evidence links (pipeline walkers, LaTeX, skills)
  F06/F14      setup preflights legacy / both feedback spellings
  F08/F09      old-root migration recomputes the digest and fixes
               working_original/, so materialize_a1 accepts the base
  F10          tokenized figure panels keep distinct duplicate-gate roles
  F11          the operator-facing dedup default is location
  F12/F13      read-only commands and the nested raw_data check see a
               pre-rename `non_revised/`
  F17          the driver is named `paper_refine_pipeline.py`, and a root
               that only froze the legacy name is still runnable
  F18          the evidence pack is cached by corpus+config
  F20          the evidence build and uncached lookup loop print progress
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "paper_fix_20261211", WS / "paper_refine_pipeline.py")
pp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pp
spec.loader.exec_module(pp)

FAILS = []
TMPDIRS = []
LEGACY_DRIVER = "paper_pipeline" + ".py"


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


def write(root: Path, rel: str, text: str = "x") -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def cli(*args, timeout=300):
    return subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), *args],
                          capture_output=True, text=True, timeout=timeout)


def make_root(tmp: Path) -> Path:
    src = tmp / "source"
    write(src, "submit-main.md", "# Title\n\nBody.\n")
    write(src, "raw-data/data.tsv", "a\n1\n")
    root = tmp / "root"
    r = cli("setup", "--source", str(src), "--root", str(root),
            "--rounds", "1", "--venue", "generic")
    check("setup builds a root", r.returncode == 0, (r.stdout + r.stderr)[-300:])
    return root


def old_root(tmp: Path) -> Path:
    """A root-shaped tree with the pre-2026-12-10 pristine spelling."""
    root = tmp / "oldroot"
    (root / "runs" / "sb").mkdir(parents=True)
    (root / "state.json").write_text("{}", encoding="utf-8")
    (root / "pipeline_config.json").write_text("{}", encoding="utf-8")
    write(root, "non_revised/raw-data/x.csv", "a\n1\n")
    return root


def test_old_root_links():
    print("\n== F01/F02/F04: old-root evidence links ==")
    root = old_root(scratch("fb_old_links_"))
    sb = root / "runs" / "sb"
    os.symlink("../../non_revised", sb / "non_revised")
    check("F01 the no-owner walker finds an old root",
          pp._enclosing_run_root(sb / "non_revised") == root)
    pkg = root / "runs" / "pkg"
    pkg.mkdir()
    write(pkg, "main.tex", "\\documentclass{article}")
    os.symlink("../../non_revised/raw-data", pkg / "raw-data")
    check("F02 the LaTeX canonical proof accepts the old link",
          pp._canonical_evidence_entry(pkg / "raw-data", root)
          and pp._package_symlink_problems(pkg) == [])
    spec_cc = importlib.util.spec_from_file_location(
        "fb_convert", WS / "paper-skills/paper-review/scripts/convert_corpus.py")
    cc = importlib.util.module_from_spec(spec_cc)
    sys.modules[spec_cc.name] = cc
    spec_cc.loader.exec_module(cc)
    check("F04 the review corpus follows the old link",
          cc.is_canonical_evidence_link(str(pkg / "raw-data"), str(root)))
    spec_rt = importlib.util.spec_from_file_location(
        "fb_token", WS / "paper-skills/paper-revise/scripts/revision_token.py")
    rt = importlib.util.module_from_spec(spec_rt)
    sys.modules[spec_rt.name] = rt
    spec_rt.loader.exec_module(rt)
    files = [p.relative_to(pkg).as_posix()
             for p in rt.tree_files(pkg, owner_root=root)]
    check("F04 the revise token twin hashes the same evidence",
          "raw-data/x.csv" in files, str(files))


def test_setup_preflights():
    print("\n== F06/F14: feedback-spelling preflights ==")
    tmp = scratch("fb_llm_")
    src = tmp / "source"
    write(src, "main.md", "# T\n")
    write(src, "llm_review_feedback/review.txt", "finding\n")
    root = tmp / "root"
    r = cli("setup", "--source", str(src), "--root", str(root),
            "--venue", "generic", "--revision-mode", "llm")
    check("F06 a legacy llm_review_feedback/ source sets up",
          r.returncode == 0 and (root / "non-revised/llm-review-feedback/review.txt").is_file(),
          (r.stdout + r.stderr)[-300:])
    tmp2 = scratch("fb_both_")
    src2 = tmp2 / "source"
    write(src2, "main.md", "# T\n")
    write(src2, "human_review_feedback/a.txt", "a\n")
    write(src2, "human-review-feedback/b.txt", "b\n")
    root2 = tmp2 / "root"
    r = cli("setup", "--source", str(src2), "--root", str(root2), "--venue", "generic")
    check("F14 both spellings are refused before root creation",
          r.returncode == 2 and "BOTH" in (r.stdout + r.stderr) and not root2.exists(),
          (r.stdout + r.stderr)[-300:])


def _make_synced_old_root(tmp: Path) -> Path:
    """A real root converted to the old layout with a legacy working_original."""
    root = make_root(tmp)
    pristine = root / "non-revised"
    os.rename(pristine, root / "non_revised")
    os.rename(root / "non_revised" / "human-review-feedback",
              root / "non_revised" / "human_review_feedback")
    work = root / "working_original"
    if work.exists():
        shutil.rmtree(work)
    shutil.copytree(root / "non_revised", work)
    if (work / "human-review-feedback").exists():
        os.rename(work / "human-review-feedback", work / "human_review_feedback")
    state = json.loads((root / "state.json").read_text(encoding="utf-8"))
    state["working_original"] = "working_original"
    state["source_manifest"]["files"] = {
        k.replace("human-review-feedback", "human_review_feedback"): v
        for k, v in state["source_manifest"]["files"].items()}
    state["original_digest"] = pp.manifest_digest(
        pp.manifest_for_sources([(root / "non_revised", "", ())]))
    (root / "state.json").write_text(json.dumps(state), encoding="utf-8")
    return root


def test_old_root_migration_and_read_only():
    print("\n== F08/F09/F12/F13: migration, materialization, read-only refusal ==")
    root = _make_synced_old_root(scratch("fb_migrate_"))
    ctx = pp.Ctx(root)
    ctx.load(allow_legacy_pristine=True)
    info = pp.ensure_root_layout_for_command(ctx, "run")
    work = root / "working_original"
    check("F09 working_original/ loses the legacy feedback spelling",
          info and not (work / "human_review_feedback").exists()
          and (work / "human-review-feedback").is_dir(), str(info))
    want = pp.manifest_digest(pp.manifest_for_sources([(work, "", ())]))
    check("F08 the recorded original digest follows the rename",
          ctx.state.get("original_digest") == want,
          f"{ctx.state.get('original_digest')} != {want}")
    try:
        pp.materialize_a1(ctx, 1)
        materialized = True
    except Exception as exc:                                          # noqa: BLE001
        materialized = False
        detail = f"{type(exc).__name__}: {exc}"
    else:
        detail = ""
    check("F08 A1 materialization accepts the migrated base", materialized, detail)
    check("F09 the round base carries only the canonical spelling",
          materialized
          and (root / "runs" / "r1_a1" / "base" / "human-review-feedback").is_dir()
          and not (root / "runs" / "r1_a1" / "base" / "human_review_feedback").exists())
    # A read-only command on a fresh un-migrated old root must refuse the
    # documented stale spelling instead of scanning it as manuscript.
    root2 = old_root(scratch("fb_readonly_"))
    (root2 / "non_revised" / "llm_review_feedback").mkdir()
    write(root2, "non_revised/llm_review_feedback/review.txt", "x\n")
    r = cli("status", "--root", str(root2))
    check("F12 status refuses an un-migrated legacy feedback area",
          r.returncode != 0 and "legacy spelling" in (r.stdout + r.stderr),
          (r.stdout + r.stderr)[-300:])
    # F13: the nested raw_data spelling of an old root is refused too.
    root3 = old_root(scratch("fb_rawdata_"))
    (root3 / "non_revised" / "raw_data").mkdir()
    problems = pp.legacy_input_area_problems(root3, include_feedback=True)
    check("F13 non_revised/raw_data/ is a reported legacy spelling",
          any("non_revised/raw_data/" in p for p in problems), str(problems))


def test_role_key_and_dedup_default():
    print("\n== F10/F11: duplicate roles and the dedup default ==")
    check("F10 tokenized figure panels keep distinct roles",
          pp.document_role_key("fig-1-a-0x1234567890ab.tex") == "fig-1-a.tex"
          and pp.document_role_key("fig-1-b-0x1234567890ab.tex") == "fig-1-b.tex")
    check("F10 a legacy arm letter still folds",
          pp.document_role_key("main-a-0x1234567890ab.docx") == "main.docx")
    root = make_root(scratch("fb_dedup_"))
    r = cli("set-dedup-mode", "--show", "--root", str(root))
    out = r.stdout + r.stderr
    check("F11 --show names location as the default",
          r.returncode == 0 and "mode: location" in out
          and "(default location;" in out and "default off" not in out, out[-300:])


def test_driver_rename():
    print("\n== F17: renamed driver + legacy frozen-root compatibility ==")
    check("F17 the renamed driver is tracked on disk",
          (WS / "paper_refine_pipeline.py").is_file()
          and not (WS / LEGACY_DRIVER).exists())
    r = cli("--version")
    check("F17 --version prints the new program name",
          r.returncode == 0 and "paper_refine_pipeline.py" in (r.stdout + r.stderr),
          (r.stdout + r.stderr)[-160:])
    root = make_root(scratch("fb_driver_"))
    check("F17 setup freezes the new driver name",
          (root / "paper_refine_pipeline.py").is_file()
          and not (root / LEGACY_DRIVER).exists())
    # An existing root froze the old name; it must still be runnable.
    old = root / LEGACY_DRIVER
    os.rename(root / "paper_refine_pipeline.py", old)
    r = subprocess.run([sys.executable, str(old), "status", "--root", str(root)],
                       capture_output=True, text=True, timeout=300)
    check("F17 a root that froze only the legacy driver still runs",
          r.returncode == 0 and "pipeline root:" in r.stdout,
          (r.stdout + r.stderr)[-300:])


def test_evidence_cache_and_heartbeats():
    print("\n== F18/F20: evidence-pack cache and progress lines ==")
    root = make_root(scratch("fb_cache_"))
    ctx = pp.Ctx(root)
    ctx.load()
    sb1 = root / "runs" / "cache_sb1"
    sb1.mkdir(parents=True)
    calls = {"n": 0}
    real = pp.code_side_evidence

    def counted(*args, **kwargs):
        calls["n"] += 1
        return real(*args, **kwargs)

    pp.code_side_evidence = counted
    out1 = io.StringIO()
    with contextlib.redirect_stdout(out1):
        ev1 = pp.seed_evidence_pack(ctx, sb1, ctx.pristine, "stage")
    pp.code_side_evidence = real
    check("F20 the build prints the 1/4..4/4 boundaries",
          all(f"{n}/4" in out1.getvalue() for n in (1, 2, 3, 4)), out1.getvalue()[-400:])
    sb2 = root / "runs" / "cache_sb2"
    sb2.mkdir(parents=True)
    out2 = io.StringIO()
    with contextlib.redirect_stdout(out2):
        ev2 = pp.seed_evidence_pack(ctx, sb2, ctx.pristine, "stage")
    check("F18 a second sandbox hits the corpus-digest cache",
          calls["n"] == 1 and "cache hit" in out2.getvalue(), out2.getvalue()[-300:])
    code2 = json.loads((sb2 / "work" / "CODE_SCANS.json").read_text(encoding="utf-8"))
    check("F18 the hit rewrites the per-sandbox label/corpus",
          ev1["label"] == "cache_sb1:stage" and code2["label"] == "cache_sb2:stage"
          and code2["corpus"] == str(ctx.pristine))
    check("F18 the hit writes the M30 pin beside the sandbox",
          (root / "runs" / "cache_sb2.m30_seed.json").is_file())
    # A corrupt entry falls back to a rebuild, never to a failed stage.
    cache_root = root / "_cache" / "evidence"
    entry = next(p for p in cache_root.iterdir() if p.is_dir())
    (entry / "work" / "CODE_SCANS.json").write_text("{not json", encoding="utf-8")
    sb3 = root / "runs" / "cache_sb3"
    sb3.mkdir(parents=True)
    pp.code_side_evidence = counted
    with contextlib.redirect_stdout(io.StringIO()):
        pp.seed_evidence_pack(ctx, sb3, ctx.pristine, "stage")
    pp.code_side_evidence = real
    code3 = json.loads((entry / "work" / "CODE_SCANS.json").read_text(encoding="utf-8"))
    check("F18 a corrupt entry rebuilds and is replaced",
          calls["n"] == 2 and code3.get("label") == "cache_sb3:stage")

    # F20: the uncached lookup loop emits a heartbeat every 8 queries.
    class FakeMod:
        def lookup_kind(self, kind, query, timeout=None):
            return {"verdict": "absent", "hits": [], "errors": [],
                    "checked_at": pp.utcnow()}

    class CtxLike:
        root = Path(tempfile.mkdtemp(prefix="fb_lookup_"))

    old_mod, old_online, old_cache, old_store = (
        pp._format_module, pp.lookup_network_available,
        pp._lookup_cache, pp._lookup_cache_store)
    pp._format_module = lambda: FakeMod()
    pp.lookup_network_available = lambda *a, **k: True
    pp._lookup_cache = lambda ctx: {}
    pp._lookup_cache_store = lambda ctx, cache: None
    targets = [{"kind": "doi", "query": f"10.1/{i}", "source": "reference"}
               for i in range(9)]
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rows = pp._lookup_batch(CtxLike(), targets, "review")
    finally:
        pp._format_module, pp.lookup_network_available = old_mod, old_online
        pp._lookup_cache, pp._lookup_cache_store = old_cache, old_store
    text = buf.getvalue()
    check("F20 the lookup loop prints every 8 uncached queries",
          len(rows) == 9 and "lookup 1:" in text and "lookup 8:" in text,
          text[-300:])


def test_evidence_cache_restore_guards():
    print("\n== R01/R02: cache-restore guards and legacy driver cleanup ==")
    root = make_root(scratch("fb_cache_restore_"))
    ctx = pp.Ctx(root)
    ctx.load()
    sb = root / "runs" / "guarded"
    sb.mkdir(parents=True)
    pp.seed_evidence_pack(ctx, sb, ctx.pristine, "stage")      # miss -> publish
    table = sb / "work" / "NUMBERS_LEDGER.md"
    table.write_text("AGENT DISPOSITION KEPT\n", encoding="utf-8")
    pp.seed_evidence_pack(ctx, sb, ctx.pristine, "stage")      # hit
    check("R01 a cache hit preserves a session-disposed seed table",
          table.read_text(encoding="utf-8") == "AGENT DISPOSITION KEPT\n",
          table.read_text(encoding="utf-8")[:80])
    # A symlink planted at a seeded table name must never receive cached bytes.
    outside = root / "outside_target.txt"
    outside.write_text("ORIGINAL OUTSIDE BYTES\n", encoding="utf-8")
    link = sb / "work" / "IDENTIFIERS.md"
    link.unlink(missing_ok=True)
    os.symlink(outside, link)
    pp.seed_evidence_pack(ctx, sb, ctx.pristine, "stage")      # hit
    check("R01 a cache hit never writes through a planted symlink",
          os.readlink(link) == str(outside)
          and outside.read_text(encoding="utf-8") == "ORIGINAL OUTSIDE BYTES\n",
          outside.read_text(encoding="utf-8")[:80])
    # A symlinked CACHE ENTRY is rejected (rebuild), not followed: a valid JSON
    # target would satisfy the old blind reader.
    outside.write_text("ORIGINAL OUTSIDE BYTES\n", encoding="utf-8")
    cache_root = root / "_cache" / "evidence"
    entry = next(p for p in cache_root.iterdir() if p.is_dir())
    outside_scans = root / "outside_scans.json"
    outside_scans.write_text(json.dumps({
        "format": {}, "label": "planted:stage", "corpus": str(ctx.pristine),
        "generated_at": "planted"}), encoding="utf-8")
    (entry / "work" / "CODE_SCANS.json").unlink()
    os.symlink(outside_scans, entry / "work" / "CODE_SCANS.json")
    calls = {"n": 0}
    real = pp.code_side_evidence

    def counted(*args, **kwargs):
        calls["n"] += 1
        return real(*args, **kwargs)

    pp.code_side_evidence = counted
    try:
        sb2 = root / "runs" / "after_bad_entry"
        sb2.mkdir(parents=True)
        pp.seed_evidence_pack(ctx, sb2, ctx.pristine, "stage")
    finally:
        pp.code_side_evidence = real
    check("R01 a symlinked cache entry is rejected and rebuilt",
          calls["n"] == 1
          and outside.read_text(encoding="utf-8") == "ORIGINAL OUTSIDE BYTES\n",
          str(calls["n"]))
    # A cache entry whose recorded corpus digest does not match is rejected.
    entry = next(p for p in cache_root.iterdir() if p.is_dir())
    meta = json.loads((entry / "CACHE.json").read_text(encoding="utf-8"))
    meta["corpus"] = "0" * 64
    (entry / "CACHE.json").write_text(json.dumps(meta), encoding="utf-8")
    calls["n"] = 0
    pp.code_side_evidence = counted
    try:
        sb4 = root / "runs" / "stale_digest"
        sb4.mkdir(parents=True)
        pp.seed_evidence_pack(ctx, sb4, ctx.pristine, "stage")
    finally:
        pp.code_side_evidence = real
    check("R01 a mismatched cached corpus digest is rejected",
          calls["n"] == 1, str(calls["n"]))
    # The review layout must preserve its disposed artifact tables too.
    sb5 = root / "runs" / "review_sb"
    sb5.mkdir(parents=True)
    pp.seed_evidence_pack(ctx, sb5, ctx.pristine, "review")    # miss -> publish
    art_table = sb5 / "guided_review" / "artifacts" / "M18_caption_words.md"
    art_table.write_text("AGENT DISPOSITION KEPT\n", encoding="utf-8")
    pp.seed_evidence_pack(ctx, sb5, ctx.pristine, "review")    # hit
    check("R01 a review cache hit preserves a disposed artifact table",
          art_table.read_text(encoding="utf-8") == "AGENT DISPOSITION KEPT\n",
          art_table.read_text(encoding="utf-8")[:80])
    # R02: a reused sandbox must lose BOTH driver spellings.
    sb3 = root / "runs" / "legacy_bundle"
    tool = sb3 / "selfcheck"
    tool.mkdir(parents=True)
    (tool / "client.py").write_text("client\n", encoding="utf-8")
    (tool / "paper_refine_pipeline.py").write_text("new\n", encoding="utf-8")
    (tool / LEGACY_DRIVER).write_text("old\n", encoding="utf-8")
    pp._drop_staged_driver_bundle(sb3, keep_client=True)
    names = sorted(p.name for p in tool.iterdir())
    check("R02 reusing a sandbox drops both driver spellings",
          names == ["client.py"], str(names))


def cleanup():
    for tmp in TMPDIRS:
        for p in sorted(tmp.rglob("*"), reverse=True):
            try:
                os.chmod(p, 0o755)
            except OSError:
                pass
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    try:
        test_old_root_links()
        test_setup_preflights()
        test_old_root_migration_and_read_only()
        test_role_key_and_dedup_default()
        test_driver_rename()
        test_evidence_cache_and_heartbeats()
        test_evidence_cache_restore_guards()
    finally:
        cleanup()
    print()
    if FAILS:
        print(f"FAILED ({len(FAILS)}): " + ", ".join(FAILS))
        return 1
    print("OK all fix-bug regressions passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
