#!/usr/bin/env python3
"""2026-12-14 review wave: published-copy identity, open-item counts, explicit pruning.

Run:  python3 .paper_test/test_review_2026_1214.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
spec = importlib.util.spec_from_file_location("paper_review1214", str(WS / "paper_refine_pipeline.py"))
nb = importlib.util.module_from_spec(spec)
sys.modules["paper_review1214"] = nb
spec.loader.exec_module(nb)

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print(f"[ok ] {name}")
    else:
        FAILS.append(name)
        print(f"[FAIL] {name}  {detail}")


class _Ctx:
    def __init__(self, root):
        self.root = root
        self.cfg = {"venue": "nature-biotechnology", "journal": "Nature Biotechnology",
                    "article_type": "article"}


def test_open_items_count():
    print("\n== REV-14: the manifest counts the champion's open items ==")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        pkg = root / ("corpus_" + root.name)
        pkg.mkdir()
        (pkg / "submit-main.docx").write_bytes(b"docx")
        # The shape `collect_open_review_items` really returns (`items`/`discarded`);
        # `list` belongs to `package_readiness`, and reading it here always said 0.
        fc = {"path": str(pkg), "files": 1, "digest": "abc", "pin_digest": "abc",
              "zip": str(root / "pkg.zip"),
              "lengths": {"rows": []},
              "hygiene": {"submission_declaration": {"files": ["submit-main.docx"]}},
              "open_items": {"items": [{"id": "F-001"}, {"id": "F-002"}],
                             "discarded": [{"id": "F-901"}]}}
        cert = {"integrity": "verified", "certified": True, "exit_code": 0,
                "blockers": [], "package_findings": []}
        doc = nb.final_clean_manifest(_Ctx(root), {}, fc, cert)
        check("the manifest counts the open-item rows (discarded is reported separately)",
              doc["open_items"]["count"] == 2
              and doc["open_items"]["items"] == 2
              and doc["open_items"]["discarded"] == 1, doc.get("open_items"))


def test_compact_pruning_is_explicit():
    print("\n== REV-21: compaction prunes only when asked ==")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        runs = root / "runs"
        (runs / "r1_a2_revise" / "base").mkdir(parents=True)
        (runs / "r1_a2_revise" / "base" / "a").write_text("a")
        (runs / "r1_a2r_repair" / "base").mkdir(parents=True)
        (runs / "r1_a2r_repair" / "base" / "a").write_text("a")
        failed = runs / "r1_a2_audit_try1_failed"
        failed.mkdir()
        # A default `auto`/relink compaction is a storage operation, not a delete.
        rep = nb.compact_runs(root, mode="hardlink")
        check("auto compaction keeps the failed sandbox",
              failed.is_dir() and rep["pruned"] == [], rep["pruned"])
        rep = nb.compact_runs(root, mode="hardlink", keep_latest=0)
        check("an explicit keep_latest prunes",
              not failed.exists() and "r1_a2_audit_try1_failed" in rep["pruned"])
        collided = runs / "r9_x_try2_failed-2"
        collided.mkdir()
        rep = nb.compact_runs(root, mode="prune-only")
        check("prune-only also removes collision-suffixed archives",
              not collided.exists(), rep["pruned"])
        try:
            nb.compact_runs(root, mode="prune-only", keep_latest=-1)
            negative_ok = False
        except ValueError:
            negative_ok = True
        check("a negative keep_latest is refused", negative_ok)


def test_retarget_plan_uses_actual_renames():
    print("\n== REV-06: the repair plan names the files the token pass wrote ==")
    with tempfile.TemporaryDirectory() as td:
        sb = Path(td)
        review = nb.revision_audit_dir(sb)
        review.mkdir(parents=True)
        plan = {
            "rows": [
                {"id": "R01", "file": "submission/submit-main.md"},
                {"id": "R02", "file": "appendix.md"},
            ]
        }
        (review / "REPAIR_PLAN.json").write_text(json.dumps(plan), encoding="utf-8")
        renames = {"submission/submit-main.md":
                   "submission/submit-main-0x84fa4d1e2d1a.md"}
        error = nb._retarget_repair_plan(sb, renames)
        written = json.loads((review / "REPAIR_PLAN.json").read_text(encoding="utf-8"))
        check("the retarget succeeds", error == "", error)
        check("a renamed submitted row is repointed",
              written["rows"][0]["file"] ==
              "submission/submit-main-0x84fa4d1e2d1a.md", written["rows"][0])
        check("a row the token pass left alone keeps its name",
              written["rows"][1]["file"] == "appendix.md", written["rows"][1])


def test_submission_archive_omissions_are_a_problem():
    print("\n== REV-14: an archive that omits a declared file is a problem ==")
    problems = nb.final_clean_publication_problems(
        {"submission_zip": {"ok": True, "files": 1, "missing": ["submit-x.docx"]}})
    check("a missing declared file is a publication problem",
          any("OMITS" in problem for problem in problems), problems)
    problems = nb.final_clean_publication_problems(
        {"submission_zip": {"ok": False, "error": "disk full"}})
    check("an unwritten submission archive is a problem",
          any("submission archive" in problem for problem in problems), problems)


def test_superseded_corpora_are_archived():
    print("\n== REV-07: an older tokenized copy is archived, not left ambiguous ==")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        name = root.resolve().name
        keep = root / ("corpus_%s-0x000000000001" % name)
        keep.mkdir()
        (keep / "a.md").write_text("new")
        old = root / ("corpus_%s-0xffffffffffff" % name)
        old.mkdir()
        (old / "a.md").write_text("old")
        (root / (old.name + ".zip")).write_bytes(b"zip")
        (root / ("submission_%s-0xffffffffffff.zip" % name)).write_bytes(b"sub")
        nb._archive_superseded_corpora(_Ctx(root), keep.name)
        check("the current copy stays", keep.is_dir())
        check("the older copy is archived", not old.exists())
        check("the superseded directory carries the older copy",
              any((root / "_superseded").glob(old.name + ".*")))
        check("the older corpus archive is archived too",
              not (root / (old.name + ".zip")).exists()
              and any((root / "_superseded").glob(old.name + ".zip.*")))
        check("the older submission archive is archived too",
              not (root / ("submission_%s-0xffffffffffff.zip" % name)).exists())
        # With one copy left, the reader that resolves by name is unambiguous even
        # when the token sorts ABOVE the kept one.
        check("the reader resolves the kept copy",
              nb.final_clean_dirname(root) == keep.name,
              nb.final_clean_dirname(root))


if __name__ == "__main__":
    test_open_items_count()
    test_compact_pruning_is_explicit()
    test_retarget_plan_uses_actual_renames()
    test_submission_archive_omissions_are_a_problem()
    test_superseded_corpora_are_archived()
    print()
    if FAILS:
        print("%d failure(s): %s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("0 failure(s)")
