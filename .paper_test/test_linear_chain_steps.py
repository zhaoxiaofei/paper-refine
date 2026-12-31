#!/usr/bin/env python3
"""Linear chain, stage 2: the three step sandboxes are materialized correctly.

Each step is a run with its own sandbox: a copy of its predecessor's package,
its own prompt and (for the repair) a frozen pre-repair baseline. Prompt
builders and policy getters are stubbed so the test targets the copy/seed/
register/snapshot logic, not the prompt prose.
"""
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("linear_steps", WS / "paper_refine_pipeline.py")
nb = importlib.util.module_from_spec(spec)
sys.modules["linear_steps"] = nb
spec.loader.exec_module(nb)

FAILS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def build_root() -> Path:
    root = Path(tempfile.mkdtemp(prefix="linear_steps_"))
    (root / "non-revised" / "raw-data").mkdir(parents=True)
    (root / "non-revised" / "raw-data" / "x.txt").write_text("x\n")
    (root / "pipeline_config.json").write_text("{}")
    sb = root / "runs" / "r1_a2_revise"
    (sb / "base").mkdir(parents=True)
    (sb / "base" / "m.md").write_text("# A\n\nHello.\n")
    (sb / "revised").mkdir()
    (sb / "revised" / "m.md").write_text("# A\n\nHello there.\n")
    (sb / "guided_review").mkdir()
    (sb / "guided_review" / "findings.json").write_text('{"findings": []}')
    (sb / "_pipeline_done.json").write_text('{"status": "done"}')
    os.symlink(root / "non-revised", sb / "non-revised")
    ctx = nb.Ctx(root)
    ctx.register("r1_a2_revise", "revise", 1, "runs/r1_a2_revise",
                 status="done", produces="a2")
    ctx.save_state()
    return root, ctx


def stub_helpers():
    nb.revision_audit_prompt = lambda *a, **k: "AUDIT PROMPT"
    nb.revision_repair_prompt = lambda *a, **k: "REPAIR PROMPT"
    nb.revision_verify_prompt = lambda *a, **k: "VERIFY PROMPT"
    nb.content_edit_policy_allowed = lambda ctx, rec: (True, True)
    nb.prefer_rewrite_allowed = lambda ctx, rec: False
    nb.soft_deletions_allowed = lambda ctx, rec: False
    nb.execution_profile_of = lambda ctx: "high"
    nb.author_to_complete_mode_of = lambda ctx: "readme"
    nb.journal_is_scoped = lambda ctx: False
    nb.pipeline_removed_sentences = lambda *a, **k: []
    nb.deletion_audit_rows = lambda *a, **k: [{"paragraph": "Hello.", "occurrences": 0}]
    nb.deletion_audit_markdown = lambda rows: "# deleted seed\n"
    nb.revision_audit_readonly_snapshot = lambda sb: {"base": "digest", "revised": "digest"}
    nb.ensure_pristine_input = lambda ctx, dst: dst.mkdir(parents=True, exist_ok=True)


def main() -> int:
    root, ctx = build_root()
    stub_helpers()
    try:
        # --- audit step ---------------------------------------------------
        nb.materialize_revision_audit(ctx, 1, 1)
        audit = root / "runs" / "r1_a2_audit"
        check("the audit step has its own sandbox", (audit / "revised" / "m.md").is_file())
        check("the audit step carries the package copy",
              (audit / "base" / "m.md").is_file())
        check("the deletion seed is written",
              (audit / "revision_audit" / "DELETED_PARAGRAPHS.md").read_text()
              == "# deleted seed\n")
        check("the audit prompt is the run's PROMPT.md",
              (audit / "PROMPT.md").read_text() == "AUDIT PROMPT")
        rec = ctx.run("r1_a2_audit")
        check("the read-only snapshot is recorded on the run",
              rec.get("revision_audit_readonly") == {"base": "digest", "revised": "digest"})
        check("the derived sandbox does NOT carry the parent completion marker",
              not (audit / "_pipeline_done.json").exists())
        check("the arm's own package was NOT touched",
              (root / "runs" / "r1_a2_revise" / "revised" / "m.md").read_text()
              == "# A\n\nHello there.\n")

        # the audit must be done before the repair consumes its plan
        rec["status"] = "done"
        (audit / "revision_audit" / "REPAIR_PLAN.json").write_text(json.dumps(
            {"rows": [{"id": "R-1", "file": "m.md", "location": "p1",
                       "wrong": "Hello", "correct": "Hello there", "basis": "b",
                       "edit": "e", "evidence": "v"}]}))
        ctx.save_state()

        # --- repair step --------------------------------------------------
        nb.materialize_revision_repair(ctx, 1, 1)
        repair = root / "runs" / "r1_a2r_repair"
        check("the repair step has the audited package",
              (repair / "revised" / "m.md").read_text() == "# A\n\nHello there.\n")
        check("the repair step carries the plan",
              (repair / "revision_audit" / "REPAIR_PLAN.json").is_file())
        check("the pre-repair baseline is frozen",
              (repair / "revised_prerepair" / "m.md").read_text() == "# A\n\nHello there.\n")
        check("the repair prompt is the run's PROMPT.md",
              (repair / "PROMPT.md").read_text() == "REPAIR PROMPT")
        rrec = ctx.run("r1_a2r_repair")
        check("the repair run produces the repaired candidate",
              rrec.get("produces") == "a2r")
        check("the pre-repair digest is recorded", bool(rrec.get("revision_prerepair_digest")))

        rrec["status"] = "done"
        # The accepted-repair postcheck renames `revised/` to
        # `revised_postrepair/` and records it as the package the verifier
        # consumes. The old test skipped that step and materialized verify from
        # the pre-postcheck tree, a shape the real flow never produces.
        (repair / "revised").rename(repair / "revised_postrepair")
        rrec["repair_package"] = "runs/r1_a2r_repair/revised_postrepair"
        ctx.save_state()

        # --- verify step --------------------------------------------------
        nb.materialize_repair_verify(ctx, 1, 1)
        verify = root / "runs" / "r1_a2r_verify"
        check("the verify step has the repaired package",
              (verify / "revised_postrepair" / "m.md").read_text()
              == "# A\n\nHello there.\n")
        check("the verify step does NOT carry the pre-postcheck revised/ tree",
              not (verify / "revised").exists())
        check("the verify prompt is plan-scoped",
              (verify / "PROMPT.md").read_text() == "VERIFY PROMPT")
        check("the arm's package is STILL the un-repaired candidate",
              (root / "runs" / "r1_a2_revise" / "revised" / "m.md").read_text()
              == "# A\n\nHello there.\n")
        # --- verification warnings (no loopback) --------------------------
        vrec = ctx.run("r1_a2r_verify")
        vrec["status"] = "done"
        (verify / "AUDIT.json").write_text(json.dumps(
            {"rows": [{"id": "R-1", "file": "m.md", "location": "p1",
                       "wrong": "old", "correct": "new", "basis": "plan",
                       "evidence": "still present"}], "blocked": []}))
        ctx.save_state()
        ok, verrs, vwarns, _ = nb.postcheck_repair_verify(ctx, vrec)
        check("a failed verification WARNS instead of failing the attempt", ok and not verrs)
        check("the verification reasons reach the author",
              any("still has 1 unresolved defect" in w for w in vwarns), str(vwarns)[:200])
        (verify / "AUDIT.json").write_text(json.dumps({"rows": [], "blocked": []}))
        ok2, verrs2, vwarns2, _ = nb.postcheck_repair_verify(ctx, vrec)
        check("a clean verification is clean", ok2 and not verrs2 and not vwarns2)
        (verify / "revised_postrepair" / "m.md").write_text("# Changed by the verifier\n")
        nb.materialize_repair_verify(ctx, 1, 1)
        ok3, verrs3, _, _ = nb.postcheck_repair_verify(ctx, vrec)
        check("a rerendered verifier prompt does not hide changes to its staged package",
              not ok3 and any("revised_postrepair/ was modified" in e for e in verrs3))
    finally:
        import shutil
        shutil.rmtree(root, ignore_errors=True)
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
        return 1
    print("ALL LINEAR-CHAIN STEP CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
