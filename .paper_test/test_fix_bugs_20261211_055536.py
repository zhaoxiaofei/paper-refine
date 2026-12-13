#!/usr/bin/env python3
"""Fix-bugs regressions for run 20261211-055536 (wave 1).

Run:  python3 .paper_test/test_fix_bugs_20261211_055536.py

Every check pins one candidate re-validated on this tree. The setup checks use
the real CLI; the cache/gate/migration checks call the real helpers with
hermetic fixtures under this suite's TMPDIR.
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("fix_20261211_055536",
                                              WS / "paper_refine_pipeline.py")
pp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pp
spec.loader.exec_module(pp)

FAILS: list[str] = []
TMPDIRS: list[Path] = []


def check(name: str, cond, detail="") -> None:
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


def write(root: Path, rel: str, text: str = "x") -> Path:
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def cli(*args, timeout=300):
    return subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), *args],
                          capture_output=True, text=True, timeout=timeout)


def setup(src: Path, root: Path, *extra):
    return cli("setup", "--source", str(src), "--root", str(root),
               "--rounds", "1", "--venue", "generic", *extra)


def make_root(tmp: Path) -> Path:
    src = tmp / "source"
    write(src, "submit-main.md", "# Title\n\nBody.\n")
    root = tmp / "root"
    r = setup(src, root)
    check("setup builds a working fixture root", r.returncode == 0,
          (r.stdout + r.stderr)[-250:])
    return root


# ---------------------------------------------------------------- setup preflights
def test_setup_preflights() -> None:
    print("\n== F02/F03/F04/F09/F10/F12/F27: setup preflights and old roots ==")
    tmp = scratch("fb_setup_")
    # F02: a pipeline root is not a manuscript source.
    src = tmp / "srcroot"
    write(src, "submit-main.md", "# T\n")
    root_a = tmp / "rootA"
    r = setup(src, root_a)
    r2 = setup(root_a, tmp / "rootB")
    check("F02 setup refuses a pipeline root as --source", r2.returncode != 0
          and "pipeline root" in (r2.stdout + r2.stderr), (r2.stdout + r2.stderr)[-200:])
    check("F02 no root was created and no state.json was copied",
          not (tmp / "rootB" / "non-revised" / "state.json").exists())
    # R04: an interrupted root can have the config/registry but no state.json;
    # its machinery must still be refused rather than copied as manuscript.
    src_partial = tmp / "srcpartial"
    write(src_partial, "submit-main.md", "# T\n")
    write(src_partial, "pipeline_config.json", "{}")
    write(src_partial, "runs/x.txt", "transcript")
    r = setup(src_partial, tmp / "rootPartial")
    check("R04 setup refuses a partial pipeline root without state.json",
          r.returncode != 0 and "pipeline root" in (r.stdout + r.stderr)
          and not (tmp / "rootPartial" / "state.json").exists()
          and not (tmp / "rootPartial" / "non-revised" / "runs").exists(),
          (r.stdout + r.stderr)[-200:])
    # F03: a symlinked LLM feedback directory would be dropped by the copy.
    src3 = tmp / "src3"
    write(src3, "submit-main.md", "# T\n")
    ext = tmp / "extfb"
    write(ext, "review.md", "r")
    os.symlink(ext, src3 / "llm-review-feedback")
    r = setup(src3, tmp / "root3", "--revision-mode", "llm")
    check("F03 setup refuses a symlinked non-empty llm-review-feedback/",
          r.returncode != 0 and "llm-review-feedback" in (r.stdout + r.stderr),
          (r.stdout + r.stderr)[-200:])
    # F04: a read-only source must still produce the documented layout.
    src4 = tmp / "src4"
    write(src4, "submit-main.md", "# T\n")
    os.chmod(src4, 0o555)
    try:
        r = setup(src4, tmp / "root4")
    finally:
        os.chmod(src4, 0o755)
    pristine4 = tmp / "root4" / "non-revised"
    check("F04 setup succeeds from a read-only source", r.returncode == 0,
          (r.stdout + r.stderr)[-200:])
    check("F04 the copied pristine root is writable",
          bool(pristine4.stat().st_mode & stat.S_IWUSR))
    check("F04 the documented areas/guideline exist and no markers do",
          (pristine4 / "figures").is_dir()
          and not (pristine4 / "figures.placeholder.md").exists()
          and (pristine4 / pp.README_REVISION_GUIDELINE_NAME).is_file())
    # F09: an old root's non_revised/raw_data link is a valid evidence store.
    old = tmp / "oldroot"
    (old / "non_revised" / "raw_data").mkdir(parents=True)
    write(old, "non_revised/raw_data/d.tsv", "a\n")
    write(old, "state.json", "{}")
    write(old, "pipeline_config.json", "{}")
    src9 = tmp / "src9"
    write(src9, "submit-main.md", "# T\n")
    os.symlink(old / "non_revised" / "raw_data", src9 / "raw_data")
    r = setup(src9, tmp / "root9")
    check("F09 a legacy raw_data link to an old root is materialized",
          r.returncode == 0
          and (tmp / "root9" / "non-revised" / "raw-data" / "d.tsv").is_file(),
          (r.stdout + r.stderr)[-200:])
    # F10: the setup manifest and the redline comparison must agree for a
    # canonical top-level evidence link.
    src10 = tmp / "src10"
    write(src10, "submit-main.md", "# T\n")
    canon = tmp / "canon"
    write(canon, "non-revised/raw-data/data.tsv", "a\n")
    write(canon, "state.json", "{}")
    write(canon, "pipeline_config.json", "{}")
    os.symlink(canon / "non-revised" / "raw-data", src10 / "raw-data")
    r = setup(src10, tmp / "root10")
    state10 = json.loads((tmp / "root10" / "state.json").read_text(encoding="utf-8"))
    followed = pp.hash_manifest(src10, follow_dir_links=True)
    check("F10 setup records the followed evidence-link contents",
          r.returncode == 0 and "raw-data/data.tsv" in (state10.get(
              "source_manifest_raw") or {}).get("files", {}))
    check("F10 the redline comparison hashes the source the same way",
          pp.manifests_equal(followed, state10.get("source_manifest_raw") or {})
          and "hash_manifest(src_setup, follow_dir_links=True)"
          in (WS / "paper_pipeline_parts" / "p13_redlines.py").read_text(encoding="utf-8"))
    # R02: setup also accepts the pre-rename `raw_data/` link. The redline
    # comparison must follow it too, or the from-setup-source comparison is
    # always skipped for an old-root source.
    src10b = tmp / "src10b"
    write(src10b, "submit-main.md", "# T\n")
    os.symlink(old / "non_revised" / "raw_data", src10b / "raw_data")
    r = setup(src10b, tmp / "root10b")
    state10b = json.loads((tmp / "root10b" / "state.json").read_text(encoding="utf-8"))
    followed10b = pp.hash_manifest(src10b, follow_dir_links=True)
    check("R02 the redline comparison follows a legacy raw_data link like setup",
          r.returncode == 0
          and "raw_data/d.tsv" in (state10b.get("source_manifest_raw") or {}).get(
              "files", {})
          and pp.manifests_equal(followed10b,
                                 state10b.get("source_manifest_raw") or {}),
          f"setup={r.returncode} followed={sorted(followed10b.get('files', {}))}")
    # F12: set-placeholder-file resolves an old root's pristine directory.
    root12 = tmp / "root12"
    shutil.copytree(root_a, root12)
    (root12 / "non-revised").rename(root12 / "non_revised")
    write(root12, "non_revised/data.csv", "a\n1\n")
    r = cli("set-placeholder-file", "--root", str(root12), "data.csv", "--force")
    check("F12 set-placeholder-file resolves the old pristine directory",
          r.returncode == 0 and "1 file(s) resolve" in (r.stdout + r.stderr),
          (r.stdout + r.stderr)[-250:])
    # F27: a regular file at a canonical source-area name is refused.
    src27 = tmp / "src27"
    write(src27, "submit-main.md", "# T\n")
    write(src27, "figures", "not a dir")
    root27 = tmp / "root27"
    r = setup(src27, root27)
    check("F27 setup refuses a file where a source area belongs",
          r.returncode != 0 and "non-directory figures" in (r.stdout + r.stderr)
          and not (root27 / "state.json").exists(),
          (r.stdout + r.stderr)[-200:])


# ---------------------------------------------------------------- evidence cache
def _cache_meta(where="stage", corpus="c" * 64, built_at=None, lookup="off"):
    return {"version": pp.EVIDENCE_CACHE_VERSION, "where": where,
            "corpus": corpus, "built_at": built_at or pp.utcnow(),
            "lookup": lookup}


def test_evidence_cache() -> None:
    print("\n== F05/F06/F07/F08/F30/F40: evidence-cache contract ==")
    tmp = scratch("fb_cache_")
    corpus = tmp / "corpus"
    write(corpus, "main.md", "x")
    ctx = types.SimpleNamespace(cfg={}, state={}, root=tmp)
    k1, _digest = pp._evidence_cache_key(ctx, corpus, "stage")
    real_impl = pp._evidence_implementation_digest
    try:
        pp._evidence_implementation_digest = lambda: {"driver": "a", "parts": "a"}
        ka, _ = pp._evidence_cache_key(ctx, corpus, "stage")
        pp._evidence_implementation_digest = lambda: {"driver": "b", "parts": "b"}
        kb, _ = pp._evidence_cache_key(ctx, corpus, "stage")
    finally:
        pp._evidence_implementation_digest = real_impl
    check("F07 the cache key includes the implementation digest",
          k1 and ka != kb, f"{str(ka)[:12]} vs {str(kb)[:12]}")
    impl = pp._evidence_implementation_digest()
    check("F07 the implementation digest covers the parts bundle, not only the driver",
          isinstance(impl.get("parts"), str) and len(impl["parts"]) == 64
          and impl["parts"] != impl.get("driver"), impl)

    # F06: a work/-only entry is partial and must miss.
    cache = tmp / "_cache" / "evidence" / "partial"
    write(cache, "CACHE.json", json.dumps(_cache_meta("*" * 64)))
    write(cache, "work/CODE_SCANS.json", json.dumps({"format": {}}))
    work = tmp / "work1"
    art = tmp / "art1"
    art.mkdir()
    check("F06 a cache entry without artifacts/ is rejected for a review seed",
          pp._evidence_cache_restore(ctx, cache, tmp / "sb1", work, art, corpus,
                                     "stage", "*" * 64) is None)

    # F05: publishing copies only the documented evidence members.
    work2 = tmp / "work2"
    art2 = tmp / "art2"
    work2.mkdir()
    art2.mkdir()
    write(work2, "CODE_SCANS.json", "{}")
    write(work2, "agent-notes.txt", "SECRET AGENT SCRATCH")
    write(work2, "raw-binary.bin", "not evidence")
    write(art2, "M18_caption_words.md", "row")
    write(art2, "agent-artifact.txt", "SECRET")
    sb = tmp / "sbpub"
    sb.mkdir()
    write(sb, "EVIDENCE_PACK.md", "# pack\n")
    target = tmp / "_cache" / "evidence" / "published"
    pp._evidence_cache_publish(ctx, target, sb, work2, art2, "review", "d" * 64)
    names = sorted(str(p.relative_to(target)) for p in target.rglob("*") if p.is_file())
    check("F05 the cache publishes only whitelisted evidence members",
          "work/agent-notes.txt" not in names
          and "work/raw-binary.bin" not in names
          and "artifacts/agent-artifact.txt" not in names
          and "work/CODE_SCANS.json" in names
          and "artifacts/M18_caption_words.md" in names, names)

    # F08: an online-lookup pack older than the lookup TTL is a miss.
    cache8 = tmp / "_cache" / "evidence" / "stale"
    old = (datetime.now(timezone.utc)
           - timedelta(days=pp.LOOKUP_CACHE_TTL_DAYS + 1)).isoformat()
    write(cache8, "CACHE.json", json.dumps(_cache_meta(
        "stage", "e" * 64, built_at=old, lookup="online")))
    write(cache8, "work/CODE_SCANS.json", json.dumps(
        {"format": {}, "label": "old:stage", "corpus": str(corpus)}))
    write(cache8, "EVIDENCE_PACK.md", "# pack\n")
    ctx8 = types.SimpleNamespace(cfg={"placeholder_lookup": "online"}, state={}, root=tmp)
    check("F08 an expired lookup pack is not restored",
          pp._evidence_cache_restore(ctx8, cache8, tmp / "sb8", tmp / "work8",
                                     None, corpus, "stage", "e" * 64) is None)

    # F40: special cache members are rejected, and a FIFO manifest is a miss.
    tree = tmp / "fifo_tree"
    tree.mkdir()
    os.mkfifo(tree / "CODE_SCANS.json")
    check("F40 a FIFO in a cache tree is rejected",
          bool(pp._cache_tree_problem(tree)), pp._cache_tree_problem(tree))
    visual = tmp / "visual"
    visual.mkdir()
    os.mkfifo(visual / "manifest.json")
    rec, attempts = pp._cached_visual_render(visual, "mcp")
    check("F40 a FIFO visual manifest is a cache miss, not a hang",
          rec is None and attempts == 0)
    binary_tree = tmp / "binary_tree"
    binary_tree.mkdir()
    (binary_tree / "CODE_SCANS.json").write_bytes(b"\xff\xfe\x00")
    check("F40 a binary cached member is a miss",
          pp._restore_cached_tree(binary_tree, tmp / "bin_dst") is False)

    # F30: prune reclaims the disposable cache even with no run sandboxes.
    root30 = make_root(scratch("fb_prune_"))
    entry = root30 / "_cache" / "evidence" / ("a" * 24)
    entry.mkdir(parents=True)
    (entry / "x").write_text("x", encoding="utf-8")
    ctx30 = pp.Ctx(root30)
    ctx30.load()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            pp._cmd_prune_locked(ctx30, argparse.Namespace(keep_latest=0, yes=True))
        except SystemExit:
            pass
    check("F30 prune --yes removes the evidence cache and reports it",
          not entry.exists() and "evidence cache" in buf.getvalue(),
          buf.getvalue()[-300:])


# ---------------------------------------------------------------- gates / duplicate
def test_duplicate_gate() -> None:
    print("\n== F13/F14: duplicate-document role gate ==")
    tmp = scratch("fb_dup_")
    before = tmp / "before"
    after = tmp / "after"
    before.mkdir()
    after.mkdir()
    write(after, "CHANGELOG.md", "x")
    write(after, "CHANGELOG-0x1234567890ab.md", "x")
    reg, carried = pp.duplicate_role_problems(before, after)
    check("F13 bookkeeping generations are not payload duplicates",
          reg == [] and carried == [], str((reg, carried)))
    write(after, "sub/submit-main.docx", "x")
    write(after, "submit-main-0x1234567890ab.docx", "x")
    reg, carried = pp.duplicate_role_problems(before, after)
    check("F14 a nested duplicate submit file is charged to the stage",
          len(reg) == 1 and reg[0][0] == "submit-main.docx"
          and set(reg[0][2]) == {"sub/submit-main.docx",
                                 "submit-main-0x1234567890ab.docx"},
          str((reg, carried)))


# ---------------------------------------------------------------- guideline
def test_guideline() -> None:
    print("\n== F33/F39: guideline adoption docs and special files ==")
    doc = pp.ensure_paper_refine_guideline.__doc__ or ""
    check("F33 the docstring says a changed guideline is READ-ONLY (never adopted)",
          "READ-ONLY" in doc and "never rewrites" in doc
          and "ADOPTED" not in doc, doc[:240])
    tmp = scratch("fb_guideline_")
    pristine = tmp / "pristine"
    pristine.mkdir()
    os.mkfifo(pristine / pp.README_REVISION_GUIDELINE_NAME)

    class C:
        state = {"source_manifest": {"files": {}, "count": 0}}

        def __init__(self):
            self.pristine = pristine

        def log(self, *a, **k):
            pass

    info = pp.ensure_paper_refine_guideline(C())
    check("F39 a FIFO at the guideline path is refused without reading it",
          info.get("action") == "refused" and "not a regular file" in (
              info.get("problem") or ""), info)


# ---------------------------------------------------------------- old-root migration
def test_old_root_migration() -> None:
    print("\n== F20/F21/F26: old-root migration reaches frozen copies ==")
    tmp = scratch("fb_mig_")
    for rel in ("non_revised/human_review_feedback/a.txt",
                "working_original/human_review_feedback/b.txt",
                "pinned/p1/documents/human_review_feedback/c.txt",
                "runs/r1/base/human_review_feedback/d.txt",
                "runs/r1/revised/human_review_feedback/f.txt",
                "runs/r1/self/human_review_feedback/g.txt",
                "runs/r1_try1_failed/base/human_review_feedback/e.txt",
                "runs/r1_try1_failed/revised/human_review_feedback/h.txt",
                "runs/r1_try1_failed/self/human_review_feedback/i.txt"):
        write(tmp, rel)
    # The pin digest is path-sensitive: record the pre-rename digest so the
    # migration must update state and meta.json in step.
    pin_old = pp.corpus_tree_digest(tmp / "pinned/p1/documents")
    write(tmp, "pinned/p1/meta.json", json.dumps({"id": "p1", "digest": pin_old}))
    # A run's recorded inputs_manifest must follow the renames too, or
    # `input_mismatches` reports the input as modified (R03).
    run_rec = {"id": "r1", "sandbox": "runs/r1",
               "inputs_manifest": {
                   "base": pp.hash_manifest(tmp / "runs/r1/base"),
                   "self": pp.hash_manifest(tmp / "runs/r1/self")}}
    base_manifest_old = json.loads(json.dumps(run_rec["inputs_manifest"]["base"]))

    class C:
        def __init__(self):
            self.root = tmp
            self.pristine = tmp / "non_revised"
            self.pins_dir = tmp / "pinned"
            self.runs_dir = tmp / "runs"
            self.state = {"working_original": "working_original",
                          "source_manifest": {
                              "files": {"human_review_feedback/a.txt": "x"},
                              "count": 1},
                          "pinned": [{"id": "p1", "round": 1, "digest": pin_old}],
                          "runs": {"r1": run_rec}}

        def sandbox_of(self, rec):
            return self.root / rec["sandbox"]

        def save_state(self):
            pass

    ctx = C()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        info = pp.migrate_legacy_feedback_areas(ctx, record_manifest=True)
        pp.report_feedback_area_migration(info, "setup", "non_revised")
    check("F20 pins and every sandbox corpus copy are migrated too",
          (tmp / "pinned/p1/documents/human-review-feedback/c.txt").is_file()
          and (tmp / "runs/r1/base/human-review-feedback/d.txt").is_file()
          and (tmp / "runs/r1/revised/human-review-feedback/f.txt").is_file()
          and (tmp / "runs/r1/self/human-review-feedback/g.txt").is_file()
          and (tmp / "runs/r1_try1_failed/base/human-review-feedback/e.txt").is_file()
          and (tmp / "runs/r1_try1_failed/revised/human-review-feedback/h.txt").is_file()
          and (tmp / "runs/r1_try1_failed/self/human-review-feedback/i.txt").is_file()
          and len(info["migrated"]) == 9, str(info["migrated"]))
    check("R03 a renamed sandbox input refreshes its inputs_manifest",
          pp.input_mismatches(ctx, run_rec) == []
          and run_rec["inputs_manifest"]["base"] != base_manifest_old,
          f"mismatches={pp.input_mismatches(ctx, run_rec)}")
    check("F20 the recorded manifest keys follow the pristine rename",
          list(ctx.state["source_manifest"]["files"])
          == ["human-review-feedback/a.txt"],
          str(ctx.state["source_manifest"]["files"]))
    pin_new = pp.corpus_tree_digest(tmp / "pinned/p1/documents")
    meta_new = json.loads((tmp / "pinned/p1/meta.json").read_text(encoding="utf-8"))
    check("F20 the renamed pin's recorded digest is updated in step",
          ctx.state["pinned"][0]["digest"] == pin_new
          and meta_new["digest"] == pin_new and pin_new != pin_old,
          f"{pin_old[:12]} -> {pin_new[:12]}")
    text = buf.getvalue()
    check("F26 the report names the directory each rename happened in",
          "in non_revised/" in text and "in working_original/" in text, text)

    # F21: a failed state save rolls the rename back so the next invocation
    # retries it instead of keeping a stale pre-rename digest forever.
    tmp2 = scratch("fb_migroll_")
    write(tmp2, "non_revised/human_review_feedback/z.txt")
    write(tmp2, "pinned/p1/documents/human_review_feedback/p.txt")
    pin_old2 = pp.corpus_tree_digest(tmp2 / "pinned/p1/documents")
    write(tmp2, "pinned/p1/meta.json", json.dumps({"id": "p1", "digest": pin_old2}))
    state = {"working_original": "working_original", "original_digest": "OLD",
             "original_content_fingerprint": "OLDFP",
             "source_manifest": {"files": {
                 "human_review_feedback/z.txt": "x"}, "count": 1},
             "pinned": [{"id": "p1", "round": 1, "digest": pin_old2}]}

    class Bad:
        root = tmp2
        pristine = tmp2 / "non_revised"
        pins_dir = tmp2 / "pinned"
        runs_dir = tmp2 / "runs"

        def __init__(self):
            self.state = state

        def save_state(self):
            raise OSError("no space")

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        ret = pp.ensure_root_layout_for_command(Bad(), "run")
    check("F21 a failed state save rolls the rename back",
          ret == [] and (tmp2 / "non_revised/human_review_feedback/z.txt").is_file()
          and not (tmp2 / "non_revised/human-review-feedback/z.txt").exists()
          and state["original_digest"] == "OLD"
          and list(state["source_manifest"]["files"])
          == ["human_review_feedback/z.txt"], str(state))
    check("F21 the rollback is reported and says it will be retried",
          "rolled back" in buf.getvalue(), buf.getvalue())
    pin_after = pp.corpus_tree_digest(tmp2 / "pinned/p1/documents")
    meta_after = json.loads((tmp2 / "pinned/p1/meta.json").read_text(encoding="utf-8"))
    check("F21 a renamed pin's digest/meta are restored by the rollback",
          pin_after == pin_old2 and state["pinned"][0]["digest"] == pin_old2
          and meta_after["digest"] == pin_old2, f"{pin_old2[:12]} -> {pin_after[:12]}")


# ---------------------------------------------------------------- scan-failure gates
def test_scan_failure_keeps_gates() -> None:
    print("\n== F18: a failed evidence scan must not skip the hard gates ==")
    tmp = scratch("fb_scanfail_")
    sb = tmp / "sb"
    pkg = sb / "revised"
    pkg.mkdir(parents=True)
    (pkg / "main.tex").write_text("x", encoding="utf-8")
    base = tmp / "base"
    base.mkdir()
    (base / "main.tex").write_text("x", encoding="utf-8")
    calls = {"duplicate": 0, "helper": 0}

    def fake_package_gates(ctx, rec, sb, inp, pkg_dir, warns, errs):
        calls["helper"] += 1
        pp.duplicate_stage_gate(rec, inp, pkg_dir, warns, errs)

    overrides = {
        "zotero_field_continuity_check": lambda *a, **k: {},
        "ensure_handoff_readme": lambda *a, **k: {},
        "strip_stage_non_shippable": lambda *a, **k: {},
        "hold_internal_readme_notes": lambda *a, **k: [],
        "strip_dangling_references_in_dir": lambda *a, **k: {},
        "merge_reference_strips": lambda *a, **k: {},
        "stage_baseline_dir": lambda *a, **k: base,
        "corpus_sources": lambda *a, **k: [],
        "freshness_vid": lambda rec: "a1",
        "normalize_formatting_in_dir": lambda *a, **k: {},
        "_scan_rule_delta": lambda *a, **k: {},
        "_validate_stage_package": lambda *a, **k: {},
        "code_side_evidence": lambda *a, **k: (_ for _ in ()).throw(
            RuntimeError("scanner exploded")),
        "package_gates_without_format_fix": fake_package_gates,
        "duplicate_stage_gate": lambda *a, **k: calls.__setitem__(
            "duplicate", calls["duplicate"] + 1),
    }
    saved = {}
    for name, value in overrides.items():
        saved[name] = getattr(pp, name)
        setattr(pp, name, value)
    try:
        ctx = types.SimpleNamespace(cfg={"format_fix": "on"}, root=tmp,
                                    sandbox_of=lambda rec: sb,
                                    reports_dir=tmp / "reports")
        rec = {"id": "a1", "kind": "integrate", "round": 1}
        pp._format_fix_stage_package(ctx, rec, pkg, [], [])
    finally:
        for name, value in saved.items():
            setattr(pp, name, value)
    check("F18 a scanner exception still runs the independent gate helper",
          calls["helper"] == 1, str(calls))
    check("F18 the duplicate gate is not silently skipped",
          calls["duplicate"] == 1, str(calls))


# ---------------------------------------------------------------- docs
def test_docs() -> None:
    print("\n== F37: the evidence cache is documented ==")
    readme = (WS / "README.md").read_text(encoding="utf-8")
    parts = (WS / "paper_pipeline_parts" / "README.md").read_text(encoding="utf-8")
    check("F37 README names the cache, its key and prune behaviour",
          "_cache/evidence" in readme and "implementation digest" in readme
          and "prune --yes" in readme)
    check("F37 the implementation map names the cache and its part",
          "_cache/evidence" in parts and "evidence cache" in parts)
    agents = (WS / "AGENTS.md").read_text(encoding="utf-8")
    check("R06 AGENTS.md names the evidence cache, its key and prune",
          "_cache/evidence" in agents and "implementation digest" in agents
          and "prune" in agents)
    check("R06 the implementation map names the repair/regression gates",
          "repair/regression" in parts and "duplicate-document role gates" in parts)


def main() -> int:
    for fn in (test_setup_preflights, test_evidence_cache, test_duplicate_gate,
               test_guideline, test_old_root_migration,
               test_scan_failure_keeps_gates, test_docs):
        try:
            fn()
        except Exception as e:                                     # noqa: BLE001
            check(f"{fn.__name__} completed", False, f"{type(e).__name__}: {e}")
    for tmp in TMPDIRS:
        for p in sorted(tmp.rglob("*"), reverse=True):
            try:
                os.chmod(p, 0o755)
            except OSError:
                pass
        shutil.rmtree(tmp, ignore_errors=True)
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} check(s): {', '.join(FAILS)}")
        return 1
    print("ALL fix_bugs_20261211_055536 REGRESSION CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
