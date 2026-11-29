#!/usr/bin/env python3
"""The evidence areas (raw_data/, *_review_feedback/) are ALWAYS READ-ONLY.

Their modes are the contract, and they are copied into every sandbox and every
candidate package, so the same modes travel with every copy. This suite pins
the invariant at the helper level, on a tiny store, so a regression names the
helper instead of aborting a 2-hour run:

  * a sandbox links the areas and never copies or mutates them;
  * mode helpers and `stamp_tree` never reach THROUGH an evidence link
    (`os.chmod`/`os.utime`/`copymode` follow links; `rmtree` must not);
  * deleting a sandbox removes the link, never the store;
  * the restore layer puts a tampered CANDIDATE copy back to the pristine
    bytes, drops an added file, and leaves content+mode read-only again --
    while the store itself is byte-, mode- and mtime-identical;
  * `copy_into` re-entry over a read-only tree succeeds and keeps its modes;
  * the recovery restore (`_safe_restore_copy`) works on a file INSIDE a
    read-only area -- the atomic replace needs the PARENT's write bit, never a
    chmod of the evidence file itself -- and leaves the area read-only;
  * the PDF evidence fallback (`_copy_evidence_no_follow`) overwrites a reused
    read-only build tree and re-applies the source's modes;
  * the staged `feedback/original_submission/` copy is read-only on the success
    path AND when the restage dies halfway.

Run:  python3 .paper_test/test_evidence_readonly_invariant.py
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import stat
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("pp_ro_inv", ROOT / "paper_pipeline.py")
pp = importlib.util.module_from_spec(spec)
sys.modules["pp_ro_inv"] = pp
spec.loader.exec_module(pp)

FAILS = []
TMPDIRS = []
IS_ROOT = hasattr(os, "geteuid") and os.geteuid() == 0


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix):
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def snap(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        st = p.lstat()
        if p.is_symlink():
            out[rel] = ("->" + os.readlink(p), stat.S_IMODE(st.st_mode), st.st_mtime_ns)
        elif p.is_dir():
            out[rel] = (None, stat.S_IMODE(st.st_mode), st.st_mtime_ns)
        else:
            out[rel] = (sha(p), stat.S_IMODE(st.st_mode), st.st_mtime_ns)
    return out


def build_store(root: Path) -> Path:
    """A tiny root whose two evidence areas are read-only, exactly like setup."""
    (root / "runs").mkdir(parents=True)
    store = root / "non_revised"
    (store / "raw_data" / "sub").mkdir(parents=True)
    (store / "raw_data" / "data.tsv").write_text("a\tb\n", encoding="utf-8")
    (store / "raw_data" / "sub" / "more.tsv").write_text("c\td\n", encoding="utf-8")
    (store / "human_review_feedback" / "original_submission").mkdir(parents=True)
    (store / "human_review_feedback" / "letter.txt").write_text("review\n", encoding="utf-8")
    (store / "human_review_feedback" / "original_submission" / "ms.txt").write_text(
        "manuscript\n", encoding="utf-8")
    (store / "paper.md").write_text("# paper\n", encoding="utf-8")
    pp.make_tree_readonly(store / "raw_data")
    pp.make_tree_readonly(store / "human_review_feedback")
    return store


def tamper(area: Path, rel: str, extra_name: str):
    """An agent's edit: chmod, rewrite, chmod back, and add a file."""
    victim = area / rel
    for d in (area, victim.parent):
        os.chmod(d, stat.S_IMODE(os.lstat(d).st_mode) | 0o700)
    os.chmod(victim, 0o644)
    victim.write_text("TAMPERED\n", encoding="utf-8")
    os.chmod(victim, 0o444)
    (area / extra_name).write_text("added\n", encoding="utf-8")
    for d in (victim.parent, area):
        os.chmod(d, 0o555)
    os.chmod(area, 0o555)
    return victim


def test_link_and_store(root: Path, ctx):
    print("\n== the sandbox links the areas; the store is never copied or touched ==")
    store = root / "non_revised"
    before = snap(store)
    sb = root / "runs" / "s1"
    pp.ensure_pristine_input(ctx, sb / "non_revised")
    pp.ensure_pristine_input(ctx, sb / "non_revised")          # idempotent re-entry
    check("the area is a LINK, not a copy",
          (sb / "non_revised" / "raw_data").is_symlink()
          and (sb / "non_revised" / "raw_data").resolve() == (store / "raw_data").resolve())
    check("repeated materialization leaves the store identical", snap(store) == before)

    # mode helpers and the mtime stamper must not follow the link
    pp.make_tree_writable(sb)
    check("make_tree_writable does not chmod through the link", snap(store) == before)
    pp.make_tree_readonly(sb)
    check("make_tree_readonly does not chmod through the link", snap(store) == before)
    pp.stamp_tree(sb, 1000000000.0)
    check("stamp_tree does not rewrite the store's mtimes", snap(store) == before)

    # pruning a sandbox removes the LINK, never the store
    pp.rmtree_force(sb, ignore_errors=True)
    check("deleting the sandbox leaves the store intact", snap(store) == before)
    check("the sandbox is gone", not sb.exists())


def test_restore_layers(root: Path, ctx):
    print("\n== the restore layer repairs a READ-ONLY candidate copy, not the store ==")
    store = root / "non_revised"
    before = snap(store)
    for area_name, rel, extra, fn_name in (
            (pp.RAW_DATA_DIR, "data.tsv", "agent-added.tsv", "enforce_readonly_raw_data"),
            (pp.HUMAN_FEEDBACK_DIR, "letter.txt", "agent-added.txt",
             "enforce_readonly_human_feedback")):
        cand = scratch("ro_cand_")
        cand = cand / "pkg"
        import shutil
        shutil.copytree(store, cand, symlinks=True)
        pp.make_tree_readonly(cand / area_name)
        area = cand / area_name
        victim = tamper(area, rel, extra)
        pristine = store / area_name / rel
        warns = []
        try:
            info = getattr(pp, fn_name)(ctx, cand, warns)
            err = ""
        except Exception as exc:                                # noqa: BLE001
            info, err = None, f"{type(exc).__name__}: {str(exc)[:140]}"
        check(f"{area_name}: the restore does not raise", not err, err)
        check(f"{area_name}: the tampered file is back to the pristine bytes",
              sha(victim) == sha(pristine))
        check(f"{area_name}: the added file is dropped", not (area / extra).exists())
        check(f"{area_name}: the candidate copy is read-only again",
              not stat.S_IMODE(os.lstat(victim).st_mode) & 0o200
              and not stat.S_IMODE(os.lstat(area).st_mode) & 0o200,
              oct(stat.S_IMODE(os.lstat(victim).st_mode)))
        if not IS_ROOT:
            check(f"{area_name}: the restore reports no failure",
                  not (info or {}).get("failures"), str((info or {}).get("failures"))[:160])
        check(f"{area_name}: the STORE is still byte/mode/mtime identical",
              snap(store) == before)


def test_copy_into_readonly_tree(root: Path):
    print("\n== copy_into overwrites a read-only tree and keeps its modes ==")
    src = scratch("ro_src_") / "src"
    dst = scratch("ro_dst_") / "dst"
    (src / "area").mkdir(parents=True)
    (src / "area" / "f.tsv").write_text("new\n", encoding="utf-8")
    (dst / "area").mkdir(parents=True)
    (dst / "area" / "f.tsv").write_text("old\n", encoding="utf-8")
    if not IS_ROOT:
        os.chmod(src / "area" / "f.tsv", 0o444)
        os.chmod(src / "area", 0o555)
        os.chmod(dst / "area" / "f.tsv", 0o444)
        os.chmod(dst / "area", 0o555)
    try:
        pp.copy_into(src, dst)
        ok, err = True, ""
    except Exception as exc:                                    # noqa: BLE001
        ok, err = False, f"{type(exc).__name__}: {str(exc)[:140]}"
    check("the re-copy into a read-only tree succeeds", ok, err)
    check("the payload is overwritten",
          (dst / "area" / "f.tsv").read_text(encoding="utf-8") == "new\n")
    if not IS_ROOT:
        check("the destination keeps the source's read-only mode",
              not stat.S_IMODE(os.lstat(dst / "area" / "f.tsv").st_mode) & 0o200
              and not stat.S_IMODE(os.lstat(dst / "area").st_mode) & 0o200)
    else:
        print("[skip] the mode assertion needs a non-root user")


def test_restore_into_readonly_area(root: Path, ctx):
    print("\n== the recovery restore works INSIDE a read-only evidence area ==")
    import shutil
    store = root / "non_revised"
    before = snap(store)
    cand = scratch("ro_restore_") / "pkg"
    shutil.copytree(store, cand, symlinks=True)
    pp.make_tree_readonly(cand / "raw_data")
    area = cand / "raw_data"
    dest = area / "data.tsv"
    base = store / "raw_data" / "data.tsv"
    # a broken candidate: the file truncated to 0 bytes, the area read-only
    os.chmod(area, 0o755)
    os.chmod(dest, 0o644)
    dest.write_bytes(b"")
    os.chmod(dest, 0o444)
    os.chmod(area, 0o555)
    names = {p.name for p in area.iterdir()}
    try:
        pp._safe_restore_copy(base, dest, cand)
        ok, err = True, ""
    except Exception as exc:                                    # noqa: BLE001
        ok, err = False, f"{type(exc).__name__}: {str(exc)[:140]}"
    check("the restore into a read-only area succeeds", ok, err)
    check("the truncated file is back to the base bytes", sha(dest) == sha(base))
    check("the restored file keeps the base's READ-ONLY mode",
          not stat.S_IMODE(os.lstat(dest).st_mode) & 0o200,
          oct(stat.S_IMODE(os.lstat(dest).st_mode)))
    check("the area is read-only again",
          not stat.S_IMODE(os.lstat(area).st_mode) & 0o200,
          oct(stat.S_IMODE(os.lstat(area).st_mode)))
    check("no temporary file is left in the area", {p.name for p in area.iterdir()} == names)
    check("the store is unchanged", snap(store) == before)


def test_evidence_copy_over_readonly_build_tree():
    print("\n== the PDF evidence fallback overwrites a read-only build tree ==")
    src = scratch("ro_ev_src_") / "area"
    dst = scratch("ro_ev_dst_") / "area"
    (src / "sub").mkdir(parents=True)
    (src / "sub" / "a.tsv").write_text("new\n", encoding="utf-8")
    (dst / "sub").mkdir(parents=True)
    (dst / "sub" / "a.tsv").write_text("old\n", encoding="utf-8")
    if not IS_ROOT:
        for base in (src, dst):
            os.chmod(base / "sub" / "a.tsv", 0o444)
            os.chmod(base / "sub", 0o555)
            os.chmod(base, 0o555)
    try:
        pp._copy_evidence_no_follow(src, dst)
        ok, err = True, ""
    except Exception as exc:                                    # noqa: BLE001
        ok, err = False, f"{type(exc).__name__}: {str(exc)[:140]}"
    check("copying into the read-only build tree succeeds", ok, err)
    check("the payload is updated",
          (dst / "sub" / "a.tsv").read_text(encoding="utf-8") == "new\n")
    if not IS_ROOT:
        check("the copy carries the source's read-only modes",
              not stat.S_IMODE(os.lstat(dst / "sub" / "a.tsv").st_mode) & 0o200
              and not stat.S_IMODE(os.lstat(dst / "sub").st_mode) & 0o200)
    else:
        print("[skip] the mode assertion needs a non-root user")


def test_staged_evidence_stays_readonly(root: Path, ctx):
    print("\n== a staged original_submission copy is read-only, even on failure ==")
    store = root / "non_revised"
    before = snap(store)
    sb = scratch("ro_stage_") / "sb"
    (sb / "feedback").mkdir(parents=True)
    pp._stage_original_submission(ctx, sb)
    staged = sb / "feedback" / pp.ORIGINAL_SUBMISSION_DIRNAME
    check("the original submission is staged",
          (staged / "ms.txt").is_file(), str(sorted(staged.rglob("*"))[:3]))
    check("the staged copy is READ-ONLY",
          not stat.S_IMODE(os.lstat(staged / "ms.txt").st_mode) & 0o200
          and not stat.S_IMODE(os.lstat(staged).st_mode) & 0o200,
          oct(stat.S_IMODE(os.lstat(staged / "ms.txt").st_mode)))
    # A retry whose delete fails AND whose copy dies halfway: the `finally`
    # must still leave the evidence copy read-only.
    real_rmtree, real_copy2 = pp.rmtree_force, pp.shutil.copy2

    def no_rmtree(*_a, **_k):
        return False

    def boom(*_a, **_k):
        raise OSError("simulated copy failure")

    pp.rmtree_force = no_rmtree
    pp.shutil.copy2 = boom
    try:
        try:
            pp._stage_original_submission(ctx, sb)
            raised = False
        except OSError:
            raised = True
    finally:
        pp.rmtree_force, pp.shutil.copy2 = real_rmtree, real_copy2
    check("the failed restage raises (the copy did fail)", raised)
    check("the staged copy is STILL read-only after the failure",
          not stat.S_IMODE(os.lstat(staged).st_mode) & 0o200,
          oct(stat.S_IMODE(os.lstat(staged).st_mode)))
    # and a successful re-entry (delete forced to fail again) still hardens
    pp.rmtree_force = no_rmtree
    try:
        pp._stage_original_submission(ctx, sb)
    finally:
        pp.rmtree_force = real_rmtree
    check("a re-entry restages and stays read-only",
          (staged / "ms.txt").is_file()
          and not stat.S_IMODE(os.lstat(staged / "ms.txt").st_mode) & 0o200)
    check("the store is unchanged", snap(store) == before)


def main() -> int:
    try:
        root = scratch("ro_inv_")
        store = build_store(root)
        ctx = pp.Ctx(root)
        # `enforce_readonly_*` resolves the pristine copy from ctx.pristine.
        test_link_and_store(root, ctx)
        test_restore_layers(root, ctx)
        test_copy_into_readonly_tree(root)
        test_restore_into_readonly_area(root, ctx)
        test_evidence_copy_over_readonly_build_tree()
        test_staged_evidence_stays_readonly(root, ctx)
        check("the store survived the whole suite",
              (store / "raw_data" / "data.tsv").read_text(encoding="utf-8") == "a\tb\n")
    finally:
        for d in TMPDIRS:
            for p in sorted(d.rglob("*"), key=lambda x: -len(x.parts)):
                try:
                    if p.is_dir() and not p.is_symlink():
                        os.chmod(p, 0o755)
                except OSError:
                    pass
            pp.rmtree_force(d, ignore_errors=True)
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
        return 1
    print("ALL READ-ONLY-EVIDENCE INVARIANT CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
