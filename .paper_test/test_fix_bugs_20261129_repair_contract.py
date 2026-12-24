#!/usr/bin/env python3
"""The 2026-11-29 bounded-repair contract fixes.

Run:  python3 .paper_test/test_fix_bugs_20261129_repair_contract.py

1. A TOKEN-ONLY RENAME IS PACKAGE BOOKKEEPING. `neohet-to18` applied both
   confirmed repairs, recomputed the content token `0x0123456789ab` -> `0xfedcba987654`,
   and renamed the payload and its `.tracking-*` auxiliaries. The
   applied-change audit compared literal paths, so every old name looked
   deleted and every new name looked unplanned; the repair failed even though
   the only byte changes were inside its two confirmed rows. The audit now
   pairs the pre/post names by the token-less document identity and still
   binds every byte change to a confirmed row.

2. THE REPAIR'S MARKER NAMES THE REPAIR RUN. The package postcheck reuses the
   parent revise record, so it validated the marker against
   `r1_a2_revise` while the pre-flight expected `r1_a2r_repair`; no single
   marker could satisfy both. The package check now takes the marker from the
   repair record and skips the parent's already-checked self-report counts.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
spec = importlib.util.spec_from_file_location("paper_repair_contract",
                                              str(WS / "paper_refine_pipeline.py"))
nb = importlib.util.module_from_spec(spec)
sys.modules["paper_repair_contract"] = nb
spec.loader.exec_module(nb)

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


def cleanup():
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


def _row(rel: str, wrong: str = "alpha", correct: str = "gamma") -> dict:
    return {
        "id": "RP-001", "finding": "F-1", "file": rel,
        "location": "paragraph 1", "wrong": wrong, "correct": correct,
        "basis": "fixture", "edit": "replace the value", "evidence": "fixture",
    }


def _ledger(cur: Path, before: str = "alpha beta", after: str = "gamma beta") -> None:
    (cur / "REPAIR_LEDGER.json").write_text(json.dumps({"rows": [{
        "id": "RP-001", "verdict": "confirmed", "reason": "fixture",
        "before": before, "after": after,
    }]}), encoding="utf-8")


# ---------------------------------------------------------------------------
# 1. token-only renames are bookkeeping; content changes are still bounded
# ---------------------------------------------------------------------------
def _violations(pre, cur, rows, confirmed, **kwargs):
    """Run `_revised_repair_violations` with the fixture package token.

    The 2026-11-30 wave-1 fix binds a token rename to the CONTENT-derived
    package token; these synthetic fixtures name their token `0xfedcba987654`, so the
    package-level token is pinned here instead of recomputing it from the
    fixture bytes.
    """
    old = nb.revision_token_for_dir
    nb.revision_token_for_dir = lambda p: {"token": "0xfedcba987654", "consistent": True}
    try:
        return nb._revised_repair_violations(pre, cur, rows, confirmed, **kwargs)
    finally:
        nb.revision_token_for_dir = old


def test_token_rename_scope() -> None:
    print()
    print("== a token-only rename is the same document for the applied-change audit ==")
    for raw, want in (
        ("main-0x0123456789ab.docx", "main.docx"),
        ("main-0x0123456789ab.tracking-a1.docx", "main.tracking-a1.docx"),
        ("main.v2-0x0123456789ab.tracking-a1.docx", "main.v2.tracking-a1.docx"),
        ("main-0x0123456789ab.logging-original.docx", "main.logging-original.docx"),
        ("main-FrontiersTemplate-zotero-0x0123456789ab.docx",
         "main-FrontiersTemplate-zotero.docx"),
        ("main-a.docx", "main.docx"),
        ("main_v2.docx", "main.docx"),
        ("Figure-A.docx", "Figure-A.docx"),
        ("data-2024-abc.docx", "data-2024-abc.docx"),
        # A data table is not a version-token document: an old 7-hex ending is
        # ordinary text and part of the table's identity, not the package id.
        ("measurements-1234abc.csv", "measurements-1234abc.csv"),
    ):
        check(f"{raw!r} -> {want!r}", nb._repair_identity_rel(raw) == want,
              nb._repair_identity_rel(raw))

    tmp = scratch("repair_contract_")
    pre, cur = tmp / "pre", tmp / "cur"
    pre.mkdir()
    cur.mkdir()
    (pre / "main-0x0123456789ab.md").write_text("preamble alpha beta postamble\n", encoding="utf-8")
    (cur / "main-0xfedcba987654.md").write_text("preamble gamma beta postamble\n", encoding="utf-8")
    (pre / "cover-0x0123456789ab.md").write_text("same cover\n", encoding="utf-8")
    (cur / "cover-0xfedcba987654.md").write_text("same cover\n", encoding="utf-8")
    _ledger(cur)
    rows = [_row("main-0x0123456789ab.md")]
    check("the confirmed edit passes after the token rename",
          _violations(pre, cur, rows, {"RP-001"}) == [],
          _violations(pre, cur, rows, {"RP-001"}))
    check("a pure token rename of an unmodified document is not an edit",
          "cover-0xfedcba987654.md" not in _violations(
              pre, cur, rows, {"RP-001"}),
          _violations(pre, cur, rows, {"RP-001"}))

    # A content change under a new token is not made legitimate by the rename.
    (pre / "other-0x0123456789ab.md").write_text("old\n", encoding="utf-8")
    (cur / "other-0xfedcba987654.md").write_text("new\n", encoding="utf-8")
    bad = _violations(pre, cur, rows, {"RP-001"}, with_reasons=True)
    check("an unplanned content change under a new token is still reported",
          "other-0xfedcba987654.md" in bad
          and "renamed from other-0x0123456789ab.md" in bad.get("other-0xfedcba987654.md", ""),
          bad)

    # Two copies of one document identity are ambiguous: fail closed.
    (pre / "dup-0x0123456789ab.md").write_text("one\n", encoding="utf-8")
    (cur / "dup-0x0123456789ab.md").write_text("one\n", encoding="utf-8")
    (cur / "dup-0xfedcba987654.md").write_text("one\n", encoding="utf-8")
    bad = _violations(pre, cur, rows, {"RP-001"}, with_reasons=True)
    check("a stale duplicate token copy is rejected, not paired",
          "dup-0xfedcba987654.md" in bad
          and "more than one file" in bad.get("dup-0xfedcba987654.md", ""),
          bad)


def test_token_move_guard() -> None:
    print()
    print("== only the content-token replacement is a token rename ==")
    for src, dst, want in (
        ("main-0x0123456789ab.md", "main-0xfedcba987654.md", True),
        ("main-a.md", "main-0xfedcba987654.md", True),
        ("main-a.md", "main-b.md", False),
        ("main_v2.md", "main_v3.md", False),
        ("main-0x0123456789ab.md", "main.md", False),
    ):
        check(f"{src!r} -> {dst!r} is token move={want}",
              nb._repair_token_move_ok(src, dst) is want,
              nb._repair_token_move_ok(src, dst))

    tmp = scratch("repair_token_move_")
    pre, cur = tmp / "pre", tmp / "cur"
    pre.mkdir()
    cur.mkdir()
    (pre / "legacy-a.md").write_text("same\n", encoding="utf-8")
    (cur / "legacy-b.md").write_text("same\n", encoding="utf-8")
    bad = _violations(pre, cur, [], set(), with_reasons=True)
    check("a legacy a->b increment is not a token rename",
          "legacy-b.md" in bad and "legacy-a.md" in bad, bad)

    # A legacy name replaced by the new 0x+12 content token is legitimate.
    (cur / "legacy-b.md").unlink()
    (cur / "legacy-0xfedcba987654.md").write_text("same\n", encoding="utf-8")
    bad = _violations(pre, cur, [], set(), with_reasons=True)
    check("a legacy name replaced by the 0x+12 content token is bookkeeping",
          bad == {}, bad)

    # Two unchanged legacy copies are not silently paired, but they are also
    # not a new failure: the token cross-check reports the multi-token package.
    pre2, cur2 = tmp / "pre2", tmp / "cur2"
    pre2.mkdir()
    cur2.mkdir()
    for name in ("copy-a.md", "copy-b.md"):
        (pre2 / name).write_text("same\n", encoding="utf-8")
        (cur2 / name).write_text("same\n", encoding="utf-8")
    bad = _violations(pre2, cur2, [], set(), with_reasons=True)
    check("two unchanged legacy copies are not an audit failure", bad == {}, bad)


def test_bookkeeping_identity_ignored() -> None:
    print()
    print("== scratch/bookkeeping copies do not collide with a payload identity ==")
    tmp = scratch("repair_bookkeeping_identity_")
    pre, cur = tmp / "pre", tmp / "cur"
    (pre / "work").mkdir(parents=True)
    (cur / "work").mkdir(parents=True)
    (pre / "main-0x0123456789ab.md").write_text("preamble alpha beta postamble\n", encoding="utf-8")
    (cur / "main-0xfedcba987654.md").write_text("preamble gamma beta postamble\n", encoding="utf-8")
    # A derived scratch copy of the same document must not create an ambiguity
    # with the payload document.
    (pre / "work" / "main-0x0123456789ab.md").write_text(
        "preamble alpha beta postamble\n", encoding="utf-8")
    (cur / "work" / "main-0xfedcba987654.md").write_text(
        "preamble gamma beta postamble\n", encoding="utf-8")
    _ledger(cur)
    bad = _violations(pre, cur, [_row("main-0x0123456789ab.md")],
                                        {"RP-001"}, with_reasons=True)
    check("the scratch copy is ignored by the identity audit", bad == {}, bad)


# ---------------------------------------------------------------------------
# 2. the repair's marker is validated against the repair run
# ---------------------------------------------------------------------------
def test_marker_identity() -> None:
    print()
    print("== the repair marker names the repair run (rule 13) ==")
    rec = {"id": "r1_a2r_repair", "kind": "revision_repair", "round": 1}
    marker = {"stage": "revision_repair", "run_id": "r1_a2r_repair", "round": 1,
              "status": "complete", "summary": {}}
    errs, warns = [], []
    nb._marker_checks(rec, marker, "revise", errs, warns)
    check("the run-kind stage alias is accepted for a repair marker",
          not errs, errs)
    marker_revise = dict(marker, stage="revise")
    errs, warns = [], []
    nb._marker_checks(rec, marker_revise, "revise", errs, warns)
    check("the deliverable stage spelling is still accepted", not errs, errs)
    errs, warns = [], []
    nb._marker_checks(rec, dict(marker, stage="audit"), "revise", errs, warns)
    check("a genuinely wrong stage is still rejected", bool(errs), errs)
    errs, warns = [], []
    nb._marker_checks({"id": "r1_a2_revise", "kind": "revise", "round": 1},
                      marker, "revise", errs, warns)
    check("a normal revise run does not inherit the repair alias",
          bool(errs), errs)

    tmp = scratch("repair_marker_")
    sb = tmp / "runs" / "r1_a2r_repair"
    (sb / "revised").mkdir(parents=True)
    (tmp / "runs" / "r1_a2_revise").mkdir(parents=True)
    (sb / nb.MARKER_FILE).write_text(json.dumps(marker), encoding="utf-8")
    ctx = nb.Ctx(tmp)
    parent = {"id": "r1_a2_revise", "kind": "revise", "round": 1,
              "sandbox": "runs/r1_a2_revise"}
    rep = {"id": "r1_a2r_repair", "kind": "revision_repair", "round": 1,
           "sandbox": "runs/r1_a2r_repair", "revision_prerepair_digest": "d"}
    ctx.state["runs"] = {parent["id"]: parent, rep["id"]: rep}
    captured = {}
    old_result, old_post = nb.revision_repair_result, nb.postcheck_revise
    old_apply, old_retarget = nb.apply_revision_token_to_dir, nb._retarget_repair_plan
    old_token_fn = nb.revision_token_for_dir
    nb.revision_repair_result = lambda rec, sb, rows, res: {"status": "done"}
    nb.apply_revision_token_to_dir = lambda p: {"ok": True, "token": "t", "renames": {}}
    nb.revision_token_for_dir = lambda p: {"token": "t", "files": 1,
                                                "tokens_seen": ["t"], "hex_tokens": ["t"],
                                                "doc_hex_tokens": ["t"], "consistent": True}
    nb._retarget_repair_plan = lambda sb, token: ""

    def fake_post(c, check, **kwargs):
        captured.update(kwargs)
        captured["check_id"] = check.get("id")
        return True, [], [], None

    nb.postcheck_revise = fake_post
    try:
        ok, errs, _warns, _ = nb.postcheck_revision_repair(ctx, rep)
    finally:
        (nb.revision_repair_result, nb.postcheck_revise,
         nb.apply_revision_token_to_dir, nb._retarget_repair_plan,
         nb.revision_token_for_dir) = (
            old_result, old_post, old_apply, old_retarget, old_token_fn)
    check("the repair postcheck passes the repair record as the marker owner and artifact label",
          ok and captured.get("marker_rec") is rep
          and captured.get("check_id") == "r1_a2r_repair",
          (ok, captured.get("marker_rec"), captured.get("check_id")))
    check("the nested package check skips the parent's self-report counts",
          captured.get("check_selfreport") is False, captured)


# ---------------------------------------------------------------------------
# 3. the prompt states the exact marker ownership and the rename rule
# ---------------------------------------------------------------------------
def test_prompt_contract() -> None:
    print()
    print("== the repair prompt states the exact marker and rename contract ==")
    prompt = nb.revision_repair_prompt(Path("/tmp/x"), "r1_a2r_repair", 1, 2)
    check("the prompt names the repair run id",
          '"run_id": "r1_a2r_repair"' in prompt, "marker block")
    check("the prompt names the deliverable stage",
          '"stage": "revise"' in prompt, "marker block")
    check("the prompt explains token renames are bookkeeping",
          "TOKEN RENAMES ARE BOOKKEEPING" in prompt, "rename block")
    check("the old ambiguous marker sentence is gone",
          "exactly as the revise stage does" not in prompt, "marker block")


def test_token_reapplication_and_postdir() -> None:
    print()
    print("== the accepted repair is re-tokenized and kept as revised_postrepair ==")
    tmp = scratch("repair_postdir_")
    pkg = tmp / "pkg"
    pkg.mkdir()
    (pkg / "main-0x0123456789ab.md").write_text("preamble alpha beta postamble\n", encoding="utf-8")
    (pkg / "cover-0x0123456789ab.md").write_text("same cover\n", encoding="utf-8")
    (pkg / "main-0x0123456789ab.tracking-original.tex").write_text("tracked\n", encoding="utf-8")
    (pkg / "README.md").write_text("package readme\n", encoding="utf-8")
    (pkg / "code").mkdir()
    (pkg / "code" / "README_RERUN.md").write_text("code readme\n", encoding="utf-8")
    (pkg / "code" / "helper-0x0123456789ab.md").write_text("code doc\n", encoding="utf-8")
    before = nb.revision_token_for_dir(pkg)
    res = nb.apply_revision_token_to_dir(pkg)
    check("the post-repair token application succeeds", res.get("ok"), res)
    new_token = res.get("token") or ""
    check("the content token is the new one",
          new_token and new_token != "0x0123456789ab", new_token)
    check("the editable document names now carry the new token",
          (pkg / f"main-{new_token}.md").is_file()
          and (pkg / f"cover-{new_token}.md").is_file()
          and not (pkg / "main-0x0123456789ab.md").exists(), sorted(p.name for p in pkg.iterdir()))
    check("the tracking auxiliary stem is retokenized",
          (pkg / f"main-{new_token}.tracking-original.tex").is_file(),
          sorted(p.name for p in pkg.iterdir()))
    check("the package README and code-area documents keep their names",
          (pkg / "README.md").is_file()
          and (pkg / "code" / "README_RERUN.md").is_file()
          and (pkg / "code" / "helper-0x0123456789ab.md").is_file(),
          sorted(p.relative_to(pkg).as_posix() for p in pkg.rglob("*")))
    after = nb.revision_token_for_dir(pkg)
    check("the renamed package is internally consistent",
          after.get("consistent") and after.get("doc_hex_tokens") == [new_token], after)

    # The verifier's plan must name the post-repair files.
    (pkg / "revision_audit").mkdir()
    (pkg / "revision_audit" / "REPAIR_PLAN.json").write_text(json.dumps({"rows": [{
        "id": "RP-001", "file": "revised/main-0x0123456789ab.md",
        "location": "p1", "wrong": "alpha", "correct": "gamma",
        "basis": "fixture", "edit": "replace", "evidence": "fixture",
    }]}), encoding="utf-8")
    # The retarget consumes the renames the token pass actually made (its scope can be the
    # submitted payload only), not a recomputed token.
    err = nb._retarget_repair_plan(pkg, dict(res.get("renames") or {}))
    plan = json.loads((pkg / "revision_audit" / "REPAIR_PLAN.json").read_text())
    check("the repair plan is retargeted to the post-repair name",
          not err and plan["rows"][0]["file"] == f"main-{new_token}.md",
          (err, plan["rows"][0]["file"]))

    # End-to-end: the accepted package moves to revised_postrepair/ and the
    # repair record points the rest of the pipeline at it.
    root = tmp / "root"
    sb = root / "runs" / "r1_a2r_repair"
    (sb / "revised").mkdir(parents=True)
    (sb / "revised" / "main-0x0123456789ab.md").write_text(
        "preamble alpha beta postamble\n", encoding="utf-8")
    (sb / "revised" / "REPAIR_LEDGER.json").write_text(json.dumps({"rows": []}),
                                                       encoding="utf-8")
    shutil.copytree(sb / "revised", sb / "revised_prerepair")
    (sb / "revision_audit").mkdir()
    (sb / "revision_audit" / "REPAIR_PLAN.json").write_text(json.dumps({"rows": [{
        "id": "RP-001", "file": "revised/main-0x0123456789ab.md",
        "location": "p1", "wrong": "alpha", "correct": "gamma",
        "basis": "fixture", "edit": "replace", "evidence": "fixture",
    }]}), encoding="utf-8")
    (sb / nb.MARKER_FILE).write_text(json.dumps({
        "stage": "revise", "run_id": "r1_a2r_repair", "round": 1,
        "status": "complete", "summary": {}}), encoding="utf-8")
    ctx = nb.Ctx(root)
    parent = {"id": "r1_a2_revise", "kind": "revise", "round": 1,
              "sandbox": "runs/r1_a2_revise"}
    rep = {"id": "r1_a2r_repair", "kind": "revision_repair", "round": 1,
           "sandbox": "runs/r1_a2r_repair", "revision_prerepair_digest": "d"}
    ctx.state["runs"] = {parent["id"]: parent, rep["id"]: rep}
    old_result, old_post = nb.revision_repair_result, nb.postcheck_revise
    nb.revision_repair_result = lambda rec, sb, rows, res: {"status": "done"}
    nb.postcheck_revise = lambda c, check, **kwargs: (True, [], [], None)
    try:
        ok, errs, _warns, _ = nb.postcheck_revision_repair(ctx, rep)
    finally:
        nb.revision_repair_result, nb.postcheck_revise = old_result, old_post
    post = sb / nb.REPAIR_POST_DIR
    check("the accepted package is moved to revised_postrepair/",
          ok and post.is_dir() and not (sb / "revised").exists(), errs)
    check("the pre- and post-repair packages carry different filename tokens",
          all("-0x0123456789ab" in p.name for p in (sb / "revised_prerepair").iterdir()
              if p.suffix == ".md")
          and all("-0x0123456789ab" not in p.name for p in post.iterdir() if p.suffix == ".md"),
          sorted(p.name for p in post.iterdir()))
    check("the repair record points downstream at the post package",
          rep.get("repair_package") == "runs/r1_a2r_repair/revised_postrepair"
          and nb.output_dir_of(rep) == nb.REPAIR_POST_DIR
          and nb.output_dir_for_vid("a2r") == nb.REPAIR_POST_DIR,
          (rep.get("repair_package"), nb.output_dir_of(rep)))
    retargeted = json.loads((sb / "revision_audit" / "REPAIR_PLAN.json").read_text())
    check("the verifier plan names the post-repair token",
          "-0x0123456789ab" not in retargeted["rows"][0]["file"],
          retargeted["rows"][0]["file"])


def main() -> int:
    try:
        test_token_rename_scope()
        test_token_move_guard()
        test_bookkeeping_identity_ignored()
        test_token_reapplication_and_postdir()
        test_marker_identity()
        test_prompt_contract()
    finally:
        cleanup()
    print()
    if FAILS:
        print(f"{len(FAILS)} FIX CHECK(S) FAILED")
        for f in FAILS:
            print(f"  - {f}")
        return 1
    print("ALL FIX CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
