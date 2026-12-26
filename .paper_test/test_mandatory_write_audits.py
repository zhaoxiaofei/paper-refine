#!/usr/bin/env python3
"""Independent sessions, bounded edits, exact-byte gates and scoped revisions."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

WS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("mandatory_write_pipeline", WS / "paper_refine_pipeline.py")
pp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pp
spec.loader.exec_module(pp)


class WriteAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.sb = Path(self.tmp.name) / "writer"
        self.sb.mkdir()
        (self.sb / "PROMPT.md").write_text("original author mandate")
        (self.sb / "source").mkdir()
        (self.sb / "source" / "evidence.txt").write_text("n = 20")
        self.rec = {"id": "author", "kind": "response", "prompt_sha256": "writer-hash"}
        self.calls = []
        self.plan = [{"id": "RP-1", "file": "letter.md", "location": "line 1",
                      "wrong": "n = 10", "correct": "n = 20", "basis": "source/evidence.txt",
                      "evidence": "source records n = 20", "edit": "replace the incorrect value"}]
        self.output = self.sb / "response"
        self.output.mkdir()
        (self.output / "letter.md").write_text("n = 10\nUnrelated sentence.\n")
        self.before = (self.output / "letter.md").read_bytes()

    def fake(self, sb, rec, cmd, timeout, *args):
        self.calls.append((sb, rec["kind"], list(cmd)))
        if rec["kind"] in ("write-audit", "write-verification"):
            rows = self.plan if self.with_repair and rec["kind"] == "write-audit" else []
            pp.write_json_atomic(sb / "AUDIT.json", {"rows": rows, "blocked": []})
        elif rec["kind"] == "write-repair":
            p = sb / "artifact" / "letter.md"
            p.write_text(p.read_text().replace("n = 10", "n = 20"))
            pp.write_json_atomic(sb / "LEDGER.json", {"rows": [
                {"id": "RP-1", "verdict": "confirmed", "reason": "reread source/evidence.txt",
                 "before": "n = 10", "after": "n = 20"}]})
        return {"rc": 0, "dur": 0, "error": None}

    def audit(self, repair=False, fake=None):
        self.with_repair = repair
        self.rec.setdefault("write_retry_policy", {"retries": 0})
        with patch.object(pp, "_execute_attempt_raw", side_effect=fake or self.fake):
            return pp.audit_write_output(self.sb, self.rec, ["stub"], 10)

    def test_read_only_artifact_subtree_does_not_block_the_next_audit(self):
        # Regression (2026-11-28, r1_a2_revise): the audit copies the artifact's
        # modes, so a read-only evidence subtree (raw-data/, 0555) lands inside
        # write_quality/. A second pass used a bare shutil.rmtree, died with
        # EACCES on it and left the tree half-deleted.
        evidence = self.output / "raw-data"
        evidence.mkdir()
        (evidence / "table.tsv").write_text("x\n")
        os.chmod(evidence / "table.tsv", 0o444)
        os.chmod(evidence, 0o555)
        self.addCleanup(lambda: pp.rmtree_force(Path(self.tmp.name), ignore_errors=True))
        self.audit()
        self.assertEqual(self.audit()["status"], "done")
        self.assertEqual(pp.write_quality_problem(self.sb, "response", self.rec), "")

    def test_auditor_retries_on_fresh_inputs_without_rerunning_the_author(self):
        self.rec["write_retry_policy"] = {"retries": 1, "retry_backoff": 0}
        def fail_once(sb, rec, cmd, timeout, *args):
            if not (sb / "PREVIOUS_ATTEMPT_ERRORS.md").exists():
                return {"rc": 1, "error": "transient independent audit failure"}
            self.assertIn("transient independent audit failure",
                          (sb / "PREVIOUS_ATTEMPT_ERRORS.md").read_text())
            self.assertEqual((sb / "artifact" / "letter.md").read_bytes(), self.before)
            return self.fake(sb, rec, cmd, timeout, *args)

        result = self.audit(fake=fail_once)
        self.assertEqual(result["status"], "done")
        self.assertEqual(len(result["sessions"][0]["attempts"]), 2)
        self.assertTrue((self.sb / "write_quality" / "audit_try1_failed" / "attempt.json").is_file())

    def test_quality_retry_selects_only_the_requested_role(self):
        root = self.sb.parent
        (root / "non-revised").mkdir()
        (root / "pipeline_config.json").write_text("{}")
        self.addCleanup(lambda: pp.rmtree_force(root, ignore_errors=True))
        self.audit(repair=True)
        ctx = pp.Ctx(root)
        rid = "author_write-repair"
        pp._cmd_retry_locked(ctx, pp.build_parser().parse_args(["retry", "--run", rid]))
        selected = pp._find_quality_selection(ctx, rid)
        args = pp.build_parser().parse_args(
            ["run", "--only", rid, "--agent-cmd", '["stub"]', "--retries", "0"])
        self.calls.clear()
        with patch.object(pp, "_execute_attempt_raw", side_effect=self.fake):
            pp._run_selected_quality(ctx, args, selected)
            self.assertEqual([role for _, role, _ in self.calls], ["write-repair"])
            self.assertIn("pending check", pp.write_quality_problem(self.sb, "response", self.rec))
            self.audit(repair=True)
        self.assertEqual([role for _, role, _ in self.calls],
                         ["write-repair", "write-verification"])
        self.assertEqual(pp.write_quality_problem(self.sb, "response", self.rec), "")

    def test_empty_plan_is_audited_without_repair(self):
        result = self.audit()
        self.assertEqual(result["status"], "done")
        self.assertEqual([c[1] for c in self.calls], ["write-audit"])
        self.assertEqual((self.output / "letter.md").read_bytes(), self.before)
        self.assertEqual(self.rec["prompt_sha256"], "writer-hash")

    def test_one_bounded_repair_and_independent_verification(self):
        self.audit(repair=True)
        self.assertEqual([c[1] for c in self.calls],
                         ["write-audit", "write-repair", "write-verification"])
        self.assertEqual(len({c[0] for c in self.calls}), 3)
        self.assertNotIn(self.sb, [c[0] for c in self.calls])
        self.assertEqual((self.output / "letter.md").read_text(), "n = 20\nUnrelated sentence.\n")
        self.assertEqual(pp.write_quality_problem(self.sb, "response", self.rec), "")

    def test_changed_output_invalidates_acceptance(self):
        self.audit()
        (self.output / "letter.md").write_text("different output")
        self.assertIn("stale", pp.write_quality_problem(self.sb, "response", self.rec))

    def test_changed_mandate_or_evidence_invalidates_acceptance(self):
        for relative in ("PROMPT.md", "source/evidence.txt"):
            with self.subTest(relative=relative):
                self.audit()
                path = self.sb / relative
                path.write_text(path.read_text() + " changed")
                self.assertIn("stale", pp.write_quality_problem(self.sb, "response", self.rec))

    def test_all_other_authoring_roles_use_owned_artifacts(self):
        for kind, output in pp.WRITE_ARTIFACTS.items():
            with self.subTest(kind=kind):
                self.rec["kind"] = kind
                if output != "response":
                    (self.sb / output).mkdir(exist_ok=True)
                    (self.sb / output / "owned.txt").write_text("owned")
                self.audit()
                self.assertEqual(pp.write_quality_problem(self.sb, kind, self.rec), "")

    def test_auditor_may_not_edit_input_or_artifact(self):
        for where in ("inputs", "artifact"):
            def malicious(sb, rec, cmd, timeout, *args):
                result = self.fake(sb, rec, cmd, timeout, *args)
                next(p for p in (sb / where).rglob("*") if p.is_file()).write_text("tampered")
                return result
            with self.subTest(where=where), self.assertRaisesRegex(ValueError, "read-only"):
                self.audit(fake=malicious)
            self.assertEqual((self.output / "letter.md").read_bytes(), self.before)

    def test_missing_malformed_unsafe_or_duplicate_plans_fail(self):
        for payload in (None, {"rows": "not a list"}, {"rows": [{"id": "RP-1"}]},
                        {"rows": [dict(self.plan[0], file="../escape")]},
                        {"rows": self.plan * 2}, {"rows": [], "blocked": [5]}):
            def broken(sb, rec, cmd, timeout, *args):
                self.calls.append((sb, rec["kind"], cmd))
                if payload is not None:
                    pp.write_json_atomic(sb / "AUDIT.json", payload)
                return {"rc": 0, "error": None}
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.audit(fake=broken)

    def test_unplanned_rejected_noop_and_missing_ledger_repairs_fail(self):
        for mode in ("unplanned", "rejected", "noop", "missing", "tamper-plan", "tamper-input"):
            def broken(sb, rec, cmd, timeout, *args):
                result = self.fake(sb, rec, cmd, timeout, *args)
                if rec["kind"] == "write-repair":
                    if mode == "unplanned":
                        p = sb / "artifact" / "letter.md"
                        p.write_text(p.read_text().replace("Unrelated sentence.", "Unauthorized change."))
                    elif mode == "rejected":
                        pp.write_json_atomic(sb / "LEDGER.json", {"rows": [
                            {"id": "RP-1", "verdict": "rejected", "reason": "cannot confirm"}]})
                    elif mode == "noop":
                        (sb / "artifact" / "letter.md").write_bytes(self.before)
                    elif mode == "missing":
                        (sb / "LEDGER.json").unlink()
                    elif mode == "tamper-plan":
                        (sb / "PLAN.json").write_text("{}")
                    else:
                        (sb / "inputs" / "PROMPT.md").write_text("different mandate")
                return result
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self.audit(repair=True, fake=broken)
            self.assertEqual((self.output / "letter.md").read_bytes(), self.before)

    def test_residual_verification_blocks_publication_without_second_repair(self):
        def residual(sb, rec, cmd, timeout, *args):
            result = self.fake(sb, rec, cmd, timeout, *args)
            if rec["kind"] == "write-verification":
                current = dict(self.plan[0], wrong="n = 20", correct="n = 30")
                pp.write_json_atomic(sb / "AUDIT.json", {"rows": [current], "blocked": []})
            return result
        result = self.audit(repair=True, fake=residual)
        self.assertEqual(result["status"], "done")
        self.assertTrue(result.get("withheld_candidate"))
        self.assertNotIn("blocked_author_work", result)
        self.assertTrue(any(isinstance(r, dict) and r.get("id") == "RP-1"
                            for r in (result.get("author_work_advisory") or [])))
        self.assertEqual(sum(c[1] == "write-repair" for c in self.calls), 1)
        self.assertEqual((self.output / "letter.md").read_bytes(), self.before)
        self.assertEqual(pp.write_quality_problem(self.sb, "response", self.rec), "")

    def test_audit_failure_cannot_be_masked_by_valid_output(self):
        def failing(sb, rec, cmd, timeout, *args):
            return {"rc": 1, "error": "auditor crashed"}
        with self.assertRaisesRegex(ValueError, "auditor crashed"):
            self.audit(fake=failing)
        self.assertNotEqual(pp.write_quality_problem(self.sb, "response", self.rec), "")

    def test_author_cannot_supply_its_own_acceptance_receipt(self):
        # A failed author may have left valid-looking artifacts, including an
        # invented RESULT.json. Automatic acceptance requires the independent
        # orchestrator-owned receipt in the run record too.
        pp.write_json_atomic(self.sb / "write_quality" / "RESULT.json", {
            "status": "done", "role": "response",
            "artifact_digest": pp._write_owned_digest(self.output)})
        self.assertNotEqual(pp.write_quality_problem(self.sb, "response", self.rec), "")

    def test_fresh_commands_do_not_resume_the_author(self):
        for source, expected in [(["codex", "exec", "resume", "author-id", "-"], ["codex", "exec", "-"]),
                                 (["claude", "--print", "--resume", "author-id"], ["claude", "--print"]),
                                 (["dsh", "--session-id", "author-id", "-"], ["dsh", "-"])]:
            self.assertEqual(pp._write_fresh_command(source), expected)

    def test_pure_insertion_and_deletion_repairs_are_supported(self):
        for wrong, correct in (("", "Added statement."), ("Unrelated sentence.", "")):
            with self.subTest(wrong=wrong):
                pre = self.sb / "pre"
                post = self.sb / "post"
                pre.mkdir(exist_ok=True)
                post.mkdir(exist_ok=True)
                before = "n = 10\nUnrelated sentence.\n"
                after = before + correct if not wrong else before.replace(wrong, correct)
                (pre / "letter.md").write_text(before)
                (post / "letter.md").write_text(after)
                plan = [dict(self.plan[0], wrong=wrong, correct=correct)]
                ledger = self.sb / "LEDGER.json"
                pp.write_json_atomic(ledger, {"rows": [{"id": "RP-1", "verdict": "confirmed",
                    "reason": "checked letter.md against the plan",
                    "before": "Unrelated sentence." if not wrong else "n = 10 Unrelated sentence.",
                    "after": "Unrelated sentence. Added statement." if not wrong else "n = 10"}]})
                pp._write_repair_check(pre, post, plan, ledger)

    def test_repair_span_accepts_an_insertion_anchored_after_the_before_quote(self):
        # Regression: a replacement row whose `after` appends a sentence made
        # the token diff anchor the insertion one past the `before` span (the
        # whitespace separator belongs to the preceding token). The primary
        # check rejected it even though the added text was inside `after`; the
        # whitespace-edge fallback used to run only for pure insert/delete rows.
        pre = self.sb / "pre"
        post = self.sb / "post"
        pre.mkdir()
        post.mkdir()
        before = (
            "and no MANUAL_STEPS.md is shipped in this package. Check: confirm the "
            "package root has no dangling MANUAL_STEPS pointer and no MANUAL_STEPS.md "
            "file; accept, or restore the sentence only together with a real prose-only "
            "MANUAL_STEPS.md that has no second table and no reused T- ids.")
        after = (
            "and the prose-only MANUAL_STEPS.md shipped beside it carries no second "
            "table and no reused T- ids. Check: confirm MANUAL_STEPS.md contains "
            "long-form prose only (no classified table and no T- ids); accept the "
            "shipped file.")
        (pre / "README.md").write_text("Start. " + before + " | NEXT")
        (post / "README.md").write_text("Start. " + after + " | NEXT")
        plan = [dict(self.plan[0], file="README.md", wrong=before, correct=after)]
        ledger = self.sb / "SPAN_LEDGER.json"
        pp.write_json_atomic(ledger, {"rows": [{
            "id": "RP-1", "verdict": "confirmed",
            "reason": "re-read README.md and confirmed the replacement text",
            "before": before, "after": after}]})
        pp._write_repair_check(pre, post, plan, ledger)

    def test_diversity_candidate_author_work_is_advisory(self):
        for kind, output in (("rewrite", "rewritten"), ("integrate", "integrated")):
            with self.subTest(kind=kind):
                out = self.sb / output
                out.mkdir(exist_ok=True)
                (out / "letter.md").write_text("n = 10\n")
                self.rec.update(kind=kind, id=f"w1_{kind}")
                blocked = [{"id": "B-01", "file": "letter.md",
                            "issue": "author must decide the scientific wording",
                            "action": "author decides", "prerequisite": "author"}]
                calls = []

                def fake(sb, rec, cmd, timeout, *args):
                    calls.append(rec["kind"])
                    pp.write_json_atomic(sb / "AUDIT.json",
                                         {"rows": [], "blocked": blocked})
                    return {"rc": 0, "dur": 0, "error": None}

                result = self.audit(fake=fake)
                self.assertEqual(result["status"], "done")
                self.assertEqual(result.get("author_work_advisory"), blocked)
                self.assertNotIn("blocked_author_work", result)
                self.assertEqual(calls, ["write-audit"])
                self.assertEqual(pp.write_quality_problem(self.sb, kind, self.rec), "")

    def test_diversity_candidate_advisory_does_not_mask_unresolved_rows(self):
        out = self.sb / "rewritten"
        out.mkdir()
        (out / "letter.md").write_text("n = 10\n")
        self.rec.update(kind="rewrite", id="wstruct1")
        blocked = [{"id": "B-01", "file": "letter.md",
                    "issue": "author must decide the scientific wording",
                    "action": "author decides", "prerequisite": "author"}]

        def fake(sb, rec, cmd, timeout, *args):
            if rec["kind"] == "write-audit":
                pp.write_json_atomic(sb / "AUDIT.json",
                                     {"rows": self.plan, "blocked": blocked})
            elif rec["kind"] == "write-repair":
                p = sb / "artifact" / "letter.md"
                p.write_text(p.read_text().replace("n = 10", "n = 20"))
                pp.write_json_atomic(sb / "LEDGER.json", {"rows": [{
                    "id": "RP-1", "verdict": "confirmed",
                    "reason": "re-read source/evidence.txt",
                    "before": "n = 10", "after": "n = 20"}]})
            elif rec["kind"] == "write-verification":
                current = dict(self.plan[0], wrong="n = 20", correct="n = 30")
                pp.write_json_atomic(sb / "AUDIT.json",
                                     {"rows": [current], "blocked": blocked})
            return {"rc": 0, "dur": 0, "error": None}

        result = self.audit(repair=True, fake=fake)
        self.assertEqual(result["status"], "done")
        self.assertTrue(result.get("withheld_candidate"))
        self.assertNotIn("blocked_author_work", result)
        advisory = result.get("author_work_advisory") or []
        self.assertTrue(any(isinstance(r, dict) and r.get("id") == "B-01"
                            for r in advisory))
        self.assertTrue(any(isinstance(r, dict) and r.get("id") == "RP-1"
                            for r in advisory))
        self.assertEqual((out / "letter.md").read_text(), "n = 10\n")

    def test_champion_audit_blocked_only_is_advisory(self):
        out = self.sb / "champion"
        out.mkdir()
        (out / "letter.md").write_text("n = 10\n")
        self.rec.update(kind="champion_audit", id="r1_champion_audit")
        blocked = [
            {"id": "B-CARRY", "type": "carried_author_note", "file": "letter.md",
             "issue": "carried pre-existing author note"},
            {"id": "B-01", "file": "letter.md",
             "issue": "author must supply the raw-data table",
             "action": "author provides it", "prerequisite": "author"}]

        def fake(sb, rec, cmd, timeout, *args):
            pp.write_json_atomic(sb / "AUDIT.json",
                                 {"rows": [], "blocked": blocked})
            return {"rc": 0, "dur": 0, "error": None}

        result = self.audit(fake=fake)
        advisory = [r.get("id") for r in result.get("author_work_advisory") or []
                    if isinstance(r, dict)]
        self.assertEqual(result.get("status"), "done")
        self.assertFalse(result.get("withheld_candidate"))
        self.assertNotIn("blocked_author_work", result)
        self.assertIn("B-CARRY", advisory)
        self.assertIn("B-01", advisory)
        self.assertEqual((out / "letter.md").read_text(), "n = 10\n")
        self.assertEqual(pp.write_quality_problem(self.sb, "champion_audit",
                                                  self.rec), "")

    def test_champion_audit_author_work_does_not_withhold_verified_repair(self):
        out = self.sb / "champion"
        out.mkdir()
        (out / "letter.md").write_text("n = 10\n")
        self.rec.update(kind="champion_audit", id="r1_champion_audit")
        blocked = [{"id": "B-01", "file": "letter.md",
                    "issue": "author must supply the raw-data table",
                    "action": "author provides it", "prerequisite": "author"}]

        def fake(sb, rec, cmd, timeout, *args):
            if rec["kind"] == "write-audit":
                pp.write_json_atomic(sb / "AUDIT.json",
                                     {"rows": self.plan, "blocked": blocked})
            elif rec["kind"] == "write-repair":
                p = sb / "artifact" / "letter.md"
                p.write_text(p.read_text().replace("n = 10", "n = 20"))
                pp.write_json_atomic(sb / "LEDGER.json", {"rows": [{
                    "id": "RP-1", "verdict": "confirmed",
                    "reason": "reread source/evidence.txt",
                    "before": "n = 10", "after": "n = 20"}]})
            elif rec["kind"] == "write-verification":
                pp.write_json_atomic(sb / "AUDIT.json",
                                     {"rows": [], "blocked": blocked})
            return {"rc": 0, "dur": 0, "error": None}

        result = self.audit(repair=True, fake=fake)
        advisory = [r.get("id") for r in result.get("author_work_advisory") or []
                    if isinstance(r, dict)]
        self.assertEqual(result.get("status"), "done")
        self.assertFalse(result.get("withheld_candidate"))
        self.assertNotIn("blocked_author_work", result)
        self.assertIn("B-01", advisory)
        self.assertEqual((out / "letter.md").read_text(), "n = 20\n")
        self.assertEqual(pp.write_quality_problem(self.sb, "champion_audit",
                                                  self.rec), "")

    def test_diversity_audit_prompt_keeps_author_work_outside_the_candidate_mandate(self):
        out = self.sb / "rewritten"
        out.mkdir()
        (out / "letter.md").write_text("n = 10\n")
        self.rec.update(kind="rewrite", id="wstruct1")
        prompts = []

        def fake(sb, rec, cmd, timeout, *args):
            prompts.append((sb / "PROMPT.md").read_text())
            pp.write_json_atomic(sb / "AUDIT.json", {"rows": [], "blocked": []})
            return {"rc": 0, "dur": 0, "error": None}

        self.audit(fake=fake)
        self.assertTrue(prompts)
        self.assertIn("not a defect of this writer's artifact", prompts[0])
        self.assertIn("carried_author_note", prompts[0])

    def test_diversity_candidate_advisory_author_work_is_reported_as_a_warning(self):
        warns = pp._candidate_author_work_warnings({"write_quality": {
            "author_work_advisory": [{"id": "B-01"}, {"id": "B-02"}]}})
        self.assertEqual(len(warns), 1)
        self.assertIn("B-01", warns[0])
        self.assertIn("B-02", warns[0])

    def test_tracking_auxiliaries_do_not_invalidate_the_owned_artifact(self):
        self.audit()
        (self.output / "manuscript.tracking-original.docx").write_bytes(b"derived copy")
        self.assertEqual(pp.write_quality_problem(self.sb, "response", self.rec), "")

    def test_postcheck_bookkeeping_reports_are_not_writer_inputs(self):
        self.audit()
        for name in ("FORMAT_FIX_author.json", "CODE_SCANS_before.json",
                     "CODE_SCANS_after.json", "PKG2_author.json"):
            pp.write_json_atomic(self.sb / name, {"ok": True})
        self.assertEqual(pp.write_quality_problem(self.sb, "response", self.rec), "")

    def test_postcheck_reseal_seals_final_bytes_without_hiding_input_changes(self):
        (self.output / "submit-a-0xAAAAAAAAAAAA.docx").write_text("old token bytes")
        self.audit()
        old = self.rec["write_quality"]["artifact_digest"]
        # Deterministic postcheck: generation-token rename + changed bytes,
        # evidence backfill, bookkeeping table and a root report.
        (self.output / "submit-a-0xAAAAAAAAAAAA.docx").unlink()
        (self.output / "submit-a-0xBBBBBBBBBBBB.docx").write_text("new token bytes")
        (self.output / "raw-data").mkdir()
        (self.output / "raw-data" / "x.tsv").write_text("x\n")
        (self.output / "MANUAL_TODO.csv").write_text("new table")
        pp.write_json_atomic(self.sb / "FORMAT_FIX_author.json", {"changes": 1})
        self.assertIn("stale", pp.write_quality_problem(self.sb, "response", self.rec))

        sb = self.sb

        class Ctx:
            def sandbox_of(self, rec):
                return sb

        problem = pp.reseal_write_quality_after_postcheck(Ctx(), self.rec)
        self.assertEqual(problem, "")
        self.assertEqual(pp.write_quality_problem(self.sb, "response", self.rec), "")
        wq = self.rec["write_quality"]
        self.assertEqual(wq["audit_artifact_digest"], old)
        self.assertNotEqual(wq["artifact_digest"], old)
        self.assertTrue(wq.get("postcheck_reseal"))
        result = json.loads((self.sb / "write_quality" / "RESULT.json").read_text())
        self.assertTrue(pp._write_receipt_authentic(result, self.sb))

        # A real writer-input change must never be hidden by the re-seal.
        (self.sb / "PROMPT.md").write_text("changed mandate")
        problem = pp.reseal_write_quality_after_postcheck(Ctx(), self.rec)
        self.assertIn("changed writer inputs", problem)
        self.assertIn("stale", pp.write_quality_problem(self.sb, "response", self.rec))

    def test_postcheck_wires_the_reseal_after_a_writer_handler(self):
        self.audit()
        sb = self.sb

        class Ctx:
            def sandbox_of(self, rec):
                return sb

            def log(self, *args, **kwargs):
                pass

        def handler(ctx, rec):
            (self.output / "letter.md").write_text("changed by the postcheck")
            return True, [], [], None

        rec = {"id": "author", "kind": "response", "round": 1,
               "status": "running", "write_quality": self.rec["write_quality"]}
        with patch.object(pp, "rescue_misplaced_deliverable", return_value=[]), \
             patch.object(pp, "relocate_stray_signal", return_value=[]), \
             patch.dict(pp.POSTCHECK_HANDLERS, {"response": handler}), \
             patch.object(pp, "capture_agent_session_id", return_value=None), \
             patch.object(pp, "record_attempt"), \
             patch.object(pp, "freshness_vid", return_value=None):
            ok = pp.postcheck(Ctx(), rec)
        self.assertTrue(ok, rec.get("postcheck"))
        self.assertTrue(rec["write_quality"].get("postcheck_reseal"))
        self.assertEqual(pp.write_quality_problem(sb, "response", rec), "")

    def test_postcheck_reseal_requires_an_authenticated_receipt(self):
        self.audit()
        sb = self.sb

        class Ctx:
            def sandbox_of(self, rec):
                return sb

        (self.output / "letter.md").write_text("changed after audit")
        wq = self.rec["write_quality"]
        wq.pop(pp._WRITE_RECEIPT_MAC, None)
        problem = pp.reseal_write_quality_after_postcheck(Ctx(), self.rec)
        self.assertIn("not authentic", problem)
        self.assertIsNone(wq.get(pp._WRITE_RECEIPT_MAC))
        self.assertIn("stale", pp.write_quality_problem(self.sb, "response", self.rec))

    def test_postcheck_refuses_to_reseal_an_artifact_changed_before_it(self):
        self.audit()
        sb = self.sb

        class Ctx:
            def sandbox_of(self, rec):
                return sb

            def log(self, *args, **kwargs):
                pass

        def handler(ctx, rec):
            return True, [], [], None

        (self.output / "letter.md").write_text("changed outside the pipeline postcheck")
        rec = {"id": "author", "kind": "response", "round": 1,
               "status": "running", "write_quality": self.rec["write_quality"]}
        with patch.object(pp, "rescue_misplaced_deliverable", return_value=[]), \
             patch.object(pp, "relocate_stray_signal", return_value=[]), \
             patch.dict(pp.POSTCHECK_HANDLERS, {"response": handler}), \
             patch.object(pp, "capture_agent_session_id", return_value=None), \
             patch.object(pp, "record_attempt"), \
             patch.object(pp, "freshness_vid", return_value=None):
            ok = pp.postcheck(Ctx(), rec)
        self.assertTrue(ok, rec.get("postcheck"))
        self.assertTrue(any("changed before the postcheck" in w
                            for w in (rec.get("postcheck") or {}).get("warnings") or []),
                        rec.get("postcheck"))
        self.assertIn("stale", pp.write_quality_problem(self.sb, "response", rec))

    def test_failed_postcheck_still_reseals_its_deterministic_transformation(self):
        self.audit()
        sb = self.sb

        class Ctx:
            def sandbox_of(self, rec):
                return sb

            def log(self, *args, **kwargs):
                pass

        def handler(ctx, rec):
            (self.output / "letter.md").write_text("deterministic postcheck change")
            return False, ["the postcheck rejected the attempt"], [], None

        rec = {"id": "author", "kind": "response", "round": 1,
               "status": "running", "write_quality": self.rec["write_quality"]}
        with patch.object(pp, "rescue_misplaced_deliverable", return_value=[]), \
             patch.object(pp, "relocate_stray_signal", return_value=[]), \
             patch.dict(pp.POSTCHECK_HANDLERS, {"response": handler}), \
             patch.object(pp, "capture_agent_session_id", return_value=None), \
             patch.object(pp, "record_attempt"), \
             patch.object(pp, "freshness_vid", return_value=None):
            ok = pp.postcheck(Ctx(), rec)
        self.assertFalse(ok)
        self.assertTrue(rec["write_quality"].get("postcheck_reseal"))
        self.assertEqual(pp.write_quality_problem(sb, "response", rec), "")

    def test_guideline_conform_preserves_source_content_and_evidence(self):
        source = self.sb / "source"
        (source / "submit-manuscript.md").write_text("Original scientific claim.\n")
        (source / "raw-data").mkdir()
        (source / "raw-data" / "data.csv").write_text("n\n20\n")
        out = self.sb / "out"
        import shutil
        shutil.copytree(source, out)
        (out / "REPLACEMENT_LEDGER.md").write_text('```json\n{"exceptions": []}\n```')
        self.assertTrue(pp.guideline_conform_postcheck(self.sb, source)["ok"])
        (out / "submit-manuscript.md").write_text("Invented scientific claim.\n")
        self.assertFalse(pp.guideline_conform_postcheck(self.sb, source)["ok"])
        (out / "submit-manuscript.md").write_text("Original scientific claim.\n")
        (out / "raw-data" / "data.csv").write_text("n\n99\n")
        self.assertFalse(pp.guideline_conform_postcheck(self.sb, source)["ok"])

    def test_response_internal_audit_flags_without_failing_the_writer(self):
        rec = {"id": "rid_response", "kind": "response", "round": 1}
        with patch.object(pp, "_execute_attempt_raw",
                          return_value={"rc": 0, "error": None}), \
             patch.object(pp, "audit_write_output",
                          side_effect=ValueError("write audit reports blocked author work")):
            result = pp._execute_attempt_in(self.sb, rec, ["stub"], 10)
        self.assertEqual(result.get("rc"), 0, result)
        self.assertIsNone(result.get("error"), result)
        self.assertEqual(rec.get("write_audit_advisory", {}).get("status"), "flagged", rec)

    def test_response_internal_audit_failure_is_advisory_in_the_postcheck(self):
        sb = self.sb

        class Ctx:
            def sandbox_of(self, rec):
                return sb

            def log(self, *args, **kwargs):
                pass

        rec = {"id": "rid_response", "kind": "response", "round": 1,
               "status": "running"}
        with patch.object(pp, "rescue_misplaced_deliverable", return_value=[]), \
             patch.object(pp, "relocate_stray_signal", return_value=[]), \
             patch.dict(pp.POSTCHECK_HANDLERS,
                        {"response": lambda ctx, rec: (True, [], [], None)}), \
             patch.object(pp, "write_quality_problem",
                          return_value="mandatory independent write audit is incomplete"), \
             patch.object(pp, "capture_agent_session_id", return_value=None), \
             patch.object(pp, "record_attempt"), \
             patch.object(pp, "freshness_vid", return_value=None):
            ok = pp.postcheck(Ctx(), rec)
        self.assertTrue(ok, rec.get("postcheck"))
        self.assertTrue(any("advisory" in w for w in
                            rec.get("postcheck", {}).get("warnings") or []))

    def test_run_reset_clears_the_advisory_audit_flag(self):
        rec = {"write_audit_advisory": {"status": "flagged"}}
        pp.reset_run_record(rec)
        self.assertNotIn("write_audit_advisory", rec)

    def test_every_write_stage_has_an_on_off_audit_option(self):
        parser = pp.build_parser()
        setup_flags = (
            ("config_audit", "--config-fill-audit"),
            ("add_venue_audit", "--add-venue-audit"),
            ("template_audit", "--conform-audit"),
            ("response_draft_audit", "--response-draft-audit"),
            ("feedback_audit", "--feedback-audit"),
            ("rewrite_audit", "--rewrite-audit"),
            ("integrate_audit", "--integrate-audit"),
        )
        for attr, flag in setup_flags:
            with self.subTest(flag=flag):
                default = parser.parse_args(["setup", "--source", "x"])
                on = parser.parse_args(["setup", "--source", "x", flag, "on"])
                off = parser.parse_args(["setup", "--source", "x", flag, "off"])
                self.assertEqual(getattr(default, attr), "off")
                self.assertEqual(getattr(on, attr), "on")
                self.assertEqual(getattr(off, attr), "off")
                self.assertEqual(pp.write_audit_policy(None, off, attr), "off")
                self.assertEqual(pp.write_audit_policy(None, on, attr), "on")
        # Every configurable write artifact has a policy key. The response
        # writer's internal self-audit is mandatory, so it has no switch.
        for kind in pp.WRITE_ARTIFACTS:
            if kind == "response":
                continue
            self.assertIn(kind, pp.WRITE_AUDIT_CONFIG_KEYS, kind)
        # The response writer's internal write-audit chain is always on, not a
        # configurable/off-by-default writer gate.
        self.assertEqual(pp.write_audit_policy_for_kind(None, None, "response"), "on")
        self.assertEqual(pp.write_audit_policy(None, None, "response_writer_audit"), "on")

    def test_non_writer_and_bounded_repair_do_not_start_audit_chain(self):
        for kind in ("bounded-repair", "write-repair", "guided_review",
                     "cold_start_review", "review_audit", "judge"):
            rec = {"id": "exempt", "kind": kind}
            with patch.object(pp, "_execute_attempt_raw", return_value={"rc": 0, "error": None}) as raw:
                pp._execute_attempt_in(self.sb, rec, ["stub"], 10)
                self.assertEqual(raw.call_count, 1)
                self.assertNotIn("write_quality", rec)

    def test_optouts_and_legacy_skip_records_do_not_disable_revision_audits(self):
        with patch.dict(os.environ, {"PAPER_REVISION_AUDIT": "off"}):
            self.assertEqual(pp.revision_audit_of(type("Ctx", (), {"cfg": {"revision_audit": "off"}})()), "on")
        self.assertTrue(pp.revision_chain_pending({"kind": "revise", "status": "done",
                                                  "revision_audit": {"status": "skipped", "reason": "audit off"}}))


class ScopedWorkflowTests(unittest.TestCase):
    def test_pruning_preserves_audited_decision_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, root = Path(tmp) / "source", Path(tmp) / "root"
            source.mkdir()
            (source / "submit-manuscript.md").write_text("Abstract\nAn unchanged scientific claim.\n")
            def cli(*args):
                result = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"),
                                         *map(str, args)], capture_output=True, text=True, timeout=90)
                self.assertEqual(result.returncode, 0, result.stdout[-4000:] + result.stderr[-1000:])
                return result
            cli("setup", "--source", source, "--root", root, "--venue", "generic",
                "--rounds", "1", "--rewrites", "0", "--integrators", "0", "--judges", "1")
            cli("run", "--root", root, "--agent-cmd",
                json.dumps([sys.executable, str(WS / ".paper_test" / "stub_agent.py")]), "--retries", "0")
            cli("prune", "--root", root, "--keep-latest", "0", "--yes")
            self.assertFalse((root / "runs" / "r1_a2_revise").exists())
            self.assertTrue((root / "reports" / "write_quality" / "r1_a2_revise.json").is_file())
            cli("decide", "--root", root)

    def test_init_and_transfer_conform_without_word_templates_before_round_one(self):
        for mode in ("init", "transfer"):
            for suffix in (".md", ".tex"):
                with self.subTest(mode=mode, suffix=suffix), tempfile.TemporaryDirectory() as tmp:
                    source, root = Path(tmp) / "source", Path(tmp) / "root"
                    (source / "human-review-feedback").mkdir(parents=True)
                    (source / ("submit-manuscript" + suffix)).write_text("Original scientific claim.\n")
                    (source / "human-review-feedback" / "review.txt").write_text(
                        "Reviewer 1:\n1. Clarify the methods.\n")
                    command = [sys.executable, str(WS / "paper_refine_pipeline.py")]
                    setup = subprocess.run(command + ["setup", "--source", str(source), "--root", str(root),
                        "--revision-mode", mode, "--venue", "generic", "--rounds", "1",
                        "--conform-audit", "on"],
                        capture_output=True, text=True, timeout=60)
                    self.assertEqual(setup.returncode, 0, setup.stdout + setup.stderr)
                    result = subprocess.run(command + ["run", "--root", str(root), "--only", "conform",
                        "--agent-cmd", json.dumps([sys.executable, str(WS / ".paper_test" / "stub_agent.py")])],
                        capture_output=True, text=True, timeout=60)
                    self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
                    state = json.loads((root / "state.json").read_text())
                    self.assertTrue(state["template_stage"]["ok"])
                    quality = json.loads((root / "template_rewrite" / "write_quality" / "RESULT.json").read_text())
                    self.assertEqual(quality["status"], "done")
                    self.assertEqual((root / "template_rewrite" / "out" / ("submit-manuscript" + suffix)).read_text(),
                                     "Original scientific claim.\n")
                    self.assertNotIn("r1_guided_review", state["runs"])

    def make_root(self, tmp, mode="init", extra=()):
        source, root = Path(tmp) / "source", Path(tmp) / "root"
        for area in ("human-review-feedback", "llm-review-feedback"):
            (source / area).mkdir(parents=True, exist_ok=True)
            (source / area / "review.txt").write_text("Reviewer 1:\n1. Clarify the methods.\n")
        (source / "submit-manuscript.md").write_text("Original scientific claim.\n")
        result = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
            "--source", str(source), "--root", str(root), "--revision-mode", mode,
            "--venue", "generic", "--rounds", "1", "--rewrites", "0", "--integrators", "0", *extra],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        ctx = pp.Ctx(root)
        ctx.load()
        return ctx

    def test_required_stages_in_all_seven_modes(self):
        for mode in pp.JOURNAL_MODES:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                ctx = self.make_root(tmp, mode)
                kinds = {entry["kind"] for entry in pp.round_run_plan(ctx, 1)}
                self.assertIn("revise", kinds)
                self.assertEqual("response" in kinds, mode in ("major", "minor"))
                self.assertEqual(pp.journal_needs_response(ctx), mode in ("major", "minor", "resubmit"))
                self.assertEqual("concerns" in kinds, mode in ("major", "minor"))
                self.assertEqual("guided_review" in kinds, mode not in ("major", "minor"))
                self.assertEqual("feedback" in kinds, mode in ("transfer", "resubmit", "llm"))

    def test_conform_and_its_auditor_use_selected_producer_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = self.make_root(tmp)
            stub = [sys.executable, str(WS / ".paper_test" / "stub_agent.py")]
            args = pp.build_parser().parse_args(["run", "--root", str(ctx.root),
                    "--only", "conform", "--agent-harness", "gpt-codex", "--agent-model", "gpt-sol"])
            with patch.object(pp, "resolve_agent_model_cmd", return_value=stub), \
                 patch.object(pp, "resolve_agent_cmd", side_effect=AssertionError("legacy backend selected")):
                with self.assertRaises(SystemExit) as stopped:
                    pp._cmd_run_locked(ctx, args)
            self.assertEqual(stopped.exception.code, 3)
            self.assertTrue(ctx.state["template_stage"]["ok"])

    def test_changed_destination_blocks_conform_reuse_without_losing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = self.make_root(tmp)
            stub = [sys.executable, str(WS / ".paper_test" / "stub_agent.py")]
            args = pp.build_parser().parse_args(["run", "--root", str(ctx.root), "--only", "conform",
                                                "--agent-cmd", json.dumps(stub)])
            with self.assertRaises(SystemExit) as stopped:
                pp._cmd_run_locked(ctx, args)
            self.assertEqual(stopped.exception.code, 3)
            output = ctx.root / "template_rewrite" / "out" / "submit-manuscript.md"
            before = output.read_bytes()
            ctx.cfg["journal"] = "A different destination journal"
            with self.assertRaises(SystemExit) as stopped:
                pp._cmd_run_locked(ctx, args)
            self.assertEqual(stopped.exception.code, 1)
            self.assertEqual(output.read_bytes(), before)

    def test_review_only_needs_no_judge_or_panel_auditor_executables(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = self.make_root(tmp, "continue")
            result = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), "run",
                "--root", str(ctx.root), "--only", "review", "--agent-cmd",
                json.dumps([sys.executable, str(WS / ".paper_test" / "stub_agent.py")]),
                "--judge-agent-cmd", '["nonexistent-judge"]',
                "--conflict-agent-cmd", '["nonexistent-conflict-auditor"]',
                "--defect-triage-cmd", '["nonexistent-panel-auditor"]'],
                capture_output=True, text=True, timeout=90)
            self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
            state = json.loads((ctx.root / "state.json").read_text())
            self.assertEqual(state["runs"]["r1_guided_review"]["status"], "done")
            self.assertFalse(any(rec["kind"] == "judge" for rec in state["runs"].values()))

    def test_registered_early_stop_still_runs_journal_finalization(self):
        for mode in ("transfer", "resubmit"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                ctx = self.make_root(tmp, mode, ("--rounds", "2", "--stop-after-no-progress", "1"))
                result = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), "run",
                    "--root", str(ctx.root), "--agent-cmd",
                    json.dumps([sys.executable, str(WS / ".paper_test" / "stub_agent.py")]),
                    "--judge-agent-cmd", json.dumps([sys.executable,
                        str(WS / ".paper_test" / "test_redesign_v3.py"), "--as-zero-judge"]),
                    "--retries", "0", "--no-track"], capture_output=True, text=True, timeout=120,
                    env=dict(os.environ, PAPER_STUB_RESPONSE_ADDRESSED="1"))
                self.assertEqual(result.returncode, 0, result.stdout[-6000:] + result.stderr[-2000:])
                state = json.loads((ctx.root / "state.json").read_text())
                self.assertEqual(state["stopped_early"]["after_round"], 1)
                self.assertTrue((ctx.root / "journal_submission").is_dir())
                if mode == "resubmit":
                    self.assertEqual(state["runs"]["r1_response"]["status"], "done")
                self.assertNotIn("r2_response", state["runs"])

    def test_major_and_minor_revisers_and_responses_are_independently_audited(self):
        for mode in ("major", "minor"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "root"
                src = Path(tmp) / "source"
                (src / "human-review-feedback").mkdir(parents=True)
                (src / "submit-manuscript.md").write_text("Abstract\nThe manuscript describes a study.\n")
                (src / "human-review-feedback" / "review.txt").write_text(
                    "Reviewer 1:\n1. Clarify the methods in the manuscript.\n")
                def cli(*args):
                    r = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), *map(str, args)],
                                       capture_output=True, text=True, timeout=180)
                    self.assertEqual(r.returncode, 0, r.stdout[-5000:] + r.stderr[-3000:])
                    return r
                cli("setup", "--source", src, "--root", root, "--revision-mode", mode,
                    "--venue", "generic", "--rounds", "1", "--rewrites", "0",
                    "--integrators", "0", "--response-audit", "on")
                cli("run", "--root", root, "--agent-cmd",
                    json.dumps([sys.executable, str(WS / ".paper_test" / "stub_agent.py")]), "--retries", "0",
                    "--champion-select", "judge", "--judge-agent-cmd", '["nonexistent-judge"]',
                    "--conflict-agent-cmd", '["nonexistent-conflict-auditor"]')
                state = json.loads((root / "state.json").read_text())
                for rid in ("r1_a2_revise", "r1_response"):
                    rec = state["runs"][rid]
                    if rid == "r1_a2_revise":
                        # The linear chain's independent checks are separate runs;
                        # the arm itself carries no generic write-quality record.
                        self.assertEqual(
                            state["runs"]["r1_a2_audit"]["revision_audit"]["status"], "done")
                        # This fixture's audit plan is empty, so the repair and
                        # its verification are skipped, not failed.
                        self.assertEqual(state["runs"]["r1_a2r_repair"]["status"], "skipped")
                        self.assertEqual(state["runs"]["r1_a2r_verify"]["status"], "skipped")
                    else:
                        self.assertEqual(rec["write_quality"]["status"], "done")
                    self.assertEqual(rec["status"], "done")
                self.assertTrue((root / "journal_submission").is_dir())


if __name__ == "__main__":
    unittest.main(verbosity=2)
