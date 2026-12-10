#!/usr/bin/env python3
"""End-to-end: a repaired candidate in round > 1 gets BOTH redlines.

The tracking baselines are unit-tested (`test_fix_bugs_20261201_goal_fixes.py`
A18), but the redline COMBINATION for a repaired candidate in round 2+ had no
end-to-end test. This builds a two-round root with an `a2r` repaired package and
runs the real `run_redlines` over it (built-in OOXML backend, no Word needed):

  * `a2r vs a2`       -- `from-prerepair`, the bytes the bounded repair edited
  * `a2r vs r2_a1`    -- `from-base`, the round's own base (the round-1 winner)
  * `a2r vs non-revised` -- `from-original`, the pristine original

A repaired candidate's `from-prerepair` comparison was silently SKIPPED before
2026-12-01: the descriptive baseline text was passed in the slot the loop treats
as a failure note. The test pins the three comparisons and their base digests.

Run:  python3 .paper_test/test_redline_round2_e2e.py
"""
from __future__ import annotations

import importlib.util
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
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


def _load_lib():
    spec = importlib.util.spec_from_file_location(
        "difference_tracking_lib", HERE / "difference_tracking_lib.py")
    lib = importlib.util.module_from_spec(spec)
    sys.modules["difference_tracking_lib"] = lib
    spec.loader.exec_module(lib)
    return lib


def test_repaired_candidate_round2_redlines() -> None:
    print("\n== a round-2 repaired candidate gets from-prerepair + from-base + from-original ==")
    lib = _load_lib()
    nb = lib.nb
    tmp = scratch("paper_r2_redline_")
    root = tmp / "root"
    root.mkdir()
    source = lib.build_source(tmp)
    ctx = lib.build_root(root, source, rounds=2)

    # The accepted repaired package: its own run, its own post-repair directory.
    repair_sb = root / "runs" / "r2_a2r_repair"
    post = repair_sb / "revised_postrepair"
    shutil.copytree(root / "runs" / "r2_a2_revise" / "revised", post)
    lib.make_docx(post / "manuscript-a.docx",
                  ["Title", "The repaired second-round abstract text.", "Methods.",
                   "A repaired paragraph."])
    ctx.state["runs"]["r2_a2r_repair"] = {
        "id": "r2_a2r_repair", "kind": "revision_repair", "round": 2,
        "status": "done", "sandbox": "runs/r2_a2r_repair", "corpus_digest": "d",
        "attempts": 1, "produces": "a2r", "repair_package": "revised_postrepair"}

    red = nb.run_redlines(ctx, rounds=[2], versions=["a2r"], tool="builtin",
                          quiet=True)
    entry = next(v for v in red["versions"]
                 if v.get("round") == 2 and v.get("version") == "a2r")
    comps = {c["source"]: c for c in entry.get("comparisons") or []}
    check("the repaired candidate is redlined against all three baselines",
          set(comps) == {"from-prerepair", "from-base", "from-original"},
          str(sorted(comps)) + " skipped=" + str(entry.get("skipped")))
    check("no baseline is silently reported as skipped",
          not [s for s in entry.get("skipped") or [] if s.get("source") != "from-setup-source"],
          str(entry.get("skipped")))

    # The base digest on each comparison is the corpus actually named by its
    # label: pre-repair a2, the round's a1 (the round-1 winner) and the original.
    def docx_digest(path):
        return nb.sha256_file(path)

    expected = {
        "from-prerepair": docx_digest(root / "runs/r2_a2_revise/revised/manuscript-a.docx"),
        "from-base": docx_digest(root / "runs/r2_a1/base/manuscript-a.docx"),
        "from-original": docx_digest(root / "non-revised/manuscript-a.docx"),
    }
    for source, want in expected.items():
        c = comps.get(source) or {}
        check(f"{source} is diffed against the expected base bytes",
              c.get("base_digest") == want
              and c.get("cand_digest") == docx_digest(post / "manuscript-a.docx"),
              f"{c.get('base_digest')} != {want}")
        out = root / str(c.get("out") or "")
        check(f"{source} wrote a readable OOXML redline",
              c.get("ok") is True and out.is_file()
              and zipfile.ZipFile(out).testzip() is None, str(c.get("out")))
    # The pre-repair redline must actually carry the repair's delta, not a
    # no-op copy of one input.
    pre = comps.get("from-prerepair") or {}
    pre_fid = ((pre.get("attempts") or [{}])[0].get("fidelity") or {})
    check("the from-prerepair redline carries the repair's own change",
          pre_fid.get("minimal_words", 0) > 0
          and pre_fid.get("unmarked_input_copy") is None,
          str(pre_fid))
    manifest = nb.read_json(root / "redlines" / "manifest.json") or {}
    check("the manifest records the round-2 repaired comparison",
          any(v.get("version") == "a2r"
              and {c.get("source") for c in v.get("comparisons") or []}
              >= {"from-prerepair", "from-base", "from-original"}
              for v in manifest.get("versions") or []),
          str([(v.get("version"), [c.get("source") for c in v.get("comparisons") or []])
               for v in manifest.get("versions") or []]))
    readme = root / "redlines" / "README.md"
    check("the redline README documents the pre-repair baseline",
          readme.is_file() and "from-prerepair" in readme.read_text(encoding="utf-8"),
          str(readme))


def cleanup() -> None:
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    try:
        test_repaired_candidate_round2_redlines()
    finally:
        cleanup()
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} check(s): {FAILS}")
        return 1
    print("ALL ROUND-2 REDLINE E2E CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
