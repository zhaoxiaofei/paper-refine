#!/usr/bin/env python3
"""Champion audit -> bounded repair -> pre/post champion judge chain."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

WS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("champion_post_repair_pp",
                                              WS / "paper_refine_pipeline.py")
pp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pp
spec.loader.exec_module(pp)


def _run_dict(rid, kind, round_no=1, **extra):
    rec = {"id": rid, "kind": kind, "round": round_no, "sandbox": f"runs/{rid}",
           "status": "done", "attempts": 0, "stage_attempts": 0,
           "created": "x", "started": "x", "finished": "x", "last_error": None,
           "last_duration": None, "postcheck": None, "inputs_manifest": None,
           "upstream_run_id": None, "source_id": None, "self_id": None,
           "other_id": None, "target_id": None, "judge_index": None,
           "label_map": None, "field_ids": None, "corpus_digest": None,
           "summary": None, "scores": None}
    rec.update(extra)
    return rec


class ChampionAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "root"
        (self.root / "runs").mkdir(parents=True)
        (self.root / "non-revised").mkdir()
        (self.root / "non-revised" / "m.md").write_text("# T\n\nBody\n")
        (self.root / "reports").mkdir()
        self.cfg = {
            "rounds": 1, "judges": 1, "post_repair_judges": 1,
            "rewrites": 0, "small_rewrites": 0, "large_rewrites": 0,
            "revises": 1, "integrators": 0, "review_scope": ["full"],
            "revision_chain": "linear", "revision_audit_chain": "on",
            "audit": "on", "review_finding_filtering": "on",
            "champion_audit": "on", "guided_review": "on",
            "cold_start_review": "on", "source": "fixture",
        }
        (self.root / "pipeline_config.json").write_text(json.dumps(self.cfg))
        state = {"version": pp.STATE_VERSION, "runs": {},
                 "rounds": {"1": {"round": 1, "status": "pending"}},
                 "pinned": [], "log": [], "judge_salt": "test-salt",
                 "config": self.cfg}
        for rid, kind, directory in (("r1_a1", "a1", "base"),
                                     ("r1_a2_revise", "revise", "revised")):
            sb = self.root / "runs" / rid
            (sb / directory).mkdir(parents=True)
            (sb / directory / "m.md").write_text("# T\n\nBody\n")
            state["runs"][rid] = _run_dict(rid, kind)
        (self.root / "state.json").write_text(json.dumps(state))
        self.ctx = pp.Ctx(self.root)
        self.ctx.load()
        for rid, src in (("r1_a1", "base"), ("r1_a2_revise", "revised")):
            rec = self.ctx.run(rid)
            pkg = self.ctx.sandbox_of(rec) / src
            rec["corpus_digest"] = pp.manifest_digest(pp.manifest_for_sources(
                [(pkg, "", pp.CORPUS_EXCLUDE_TOP)], owner_root=self.ctx.root))
            rec["content_fingerprint"] = pp.corpus_content_set_fingerprint(
                [(pkg, "", pp.CORPUS_EXCLUDE_TOP)], owner_root=self.ctx.root)
        self.ctx.state["runs"]["r1_a2_revise"]["produces"] = "a2"
        self.ctx.state["runs"]["r1_a1"]["produces"] = "a1"
        self.ctx.save_state()

    def _fake_writer(self, sb, rec, cmd, timeout, *args):
        if str(sb).endswith("/audit"):
            pp.write_json_atomic(sb / "AUDIT.json", {
                "rows": [{"id": "CP-1", "file": "m.md", "location": "paragraph 2",
                          "wrong": "Body", "correct": "Repaired body", "basis": "base",
                          "edit": "replace", "evidence": "read base/m.md and artifact/m.md"}],
                "blocked": []})
        elif str(sb).endswith("/repair"):
            art = sb / "artifact" / "m.md"
            os.chmod(art, 0o644)
            art.write_text("# T\n\nRepaired body\n")
            pp.write_json_atomic(sb / "LEDGER.json", {"rows": [{
                "id": "CP-1", "verdict": "confirmed",
                "reason": "read base/m.md and artifact/m.md",
                "before": "Body", "after": "Repaired body"}]})
        elif str(sb).endswith("/verification"):
            pp.write_json_atomic(sb / "AUDIT.json", {"rows": [], "blocked": []})
        return {"rc": 0, "dur": 0, "error": None}

    def test_champion_audit_repairs_and_registers_new_version(self):
        with patch.object(pp, "_execute_attempt_raw", side_effect=self._fake_writer):
            result = pp.champion_audit_chain(
                self.ctx, 1, "a2", cmd=["stub"], timeout=1, retries=0,
                retry_backoff=0, retry_backoff_max=0)
        self.assertEqual(result["post_champion"], "cr")
        post = self.ctx.run("r1_champion_repair")
        self.assertEqual(post["status"], "done")
        self.assertEqual(post["produces"], "cr")
        self.assertEqual(
            (self.ctx.sandbox_of(post) / "champion_postrepair" / "m.md").read_text(),
            "# T\n\nRepaired body\n")
        self.assertIsNotNone(pp.recorded_version_digest(self.ctx, 1, "cr"))

    def test_empty_audit_plan_says_no_bounded_repair_triggered(self):
        def fake_empty(sb, rec, cmd, timeout, *args):
            if str(sb).endswith("/audit"):
                pp.write_json_atomic(sb / "AUDIT.json", {"rows": [], "blocked": []})
            return {"rc": 0, "dur": 0, "error": None}

        out = io.StringIO()
        with patch.object(pp, "_execute_attempt_raw", side_effect=fake_empty):
            with contextlib.redirect_stdout(out):
                result = pp.champion_audit_chain(
                    self.ctx, 1, "a2", cmd=["stub"], timeout=1, retries=0,
                    retry_backoff=0, retry_backoff_max=0)
        self.assertIsNone(result["post_champion"])
        self.assertIn("no bounded repair triggered", out.getvalue())
        self.assertIn("r1_champion_audit", out.getvalue())
        self.assertIn("audit plan is empty", out.getvalue())

    def test_pre_post_judges_and_head_to_head_selection(self):
        with patch.object(pp, "_execute_attempt_raw", side_effect=self._fake_writer):
            pp.champion_audit_chain(self.ctx, 1, "a2", cmd=["stub"], timeout=1,
                                    retries=0, retry_backoff=0, retry_backoff_max=0)
        ids = pp.materialize_post_repair_judges(self.ctx, 1, "a2", "cr")
        self.assertEqual(len(ids), 2)
        for rid in ids:
            rec = self.ctx.run(rid)
            label = next(iter(rec["label_map"]))
            # Both sides' judges say the repaired champion is better.
            rec["scores"] = {"comparisons": [{
                "opponent_label": label,
                "score": 1 if rec["target_id"] == "cr" else -1,
                "basis": "evidence", "reason": "repair removed the defect",
                "resolved": [], "introduced": []}]}
            rec["status"] = "done"
        self.ctx.save_state()
        agg = pp.aggregate_round(self.ctx, 1, ["a2", "cr"],
                                 judge_kind="post_repair_judge",
                                 judges_override=1, base_rep_override="a2")
        self.assertEqual(agg["stats"]["a2"]["median"], -1.0)
        self.assertEqual(agg["stats"]["cr"]["median"], 1.0)
        _sel, final = pp._select_post_repair_champion(
            self.ctx, 1, agg, "a2", "cr")
        self.assertEqual(final, "cr")

    def test_chain_runs_the_pre_post_judge_wave(self):
        with patch.object(pp, "_execute_attempt_raw", side_effect=self._fake_writer):
            pp.champion_audit_chain(self.ctx, 1, "a2", cmd=["stub"], timeout=1,
                                    retries=0, retry_backoff=0, retry_backoff_max=0)
        pre_sel = {"champion": "a2", "champion_rep": "a2", "tiebreak": {}}
        ok, final_sel, block = pp.run_champion_post_repair_chain(
            self.ctx, 1, pre_sel, [], {"stats": {}}, cmd=["stub"], timeout=5,
            retries=0, retry_backoff=0, retry_backoff_max=0,
            judge_cmd=[sys.executable, str(WS / ".paper_test" / "stub_judge.py")],
            judge_timeout=20, judge_manual=False, manual=False,
            nowait=False, poll=1, jobs=1)
        self.assertTrue(ok)
        self.assertTrue(block["applied"])
        self.assertEqual(block["post_champion"], "cr")
        self.assertEqual(len(block["judge_run_ids"]), 2)
        # The deterministic stub judge finds no content-ordering difference and
        # therefore keeps the incumbent; the selected ids are still both valid.
        self.assertIn(final_sel["champion"], ("a2", "cr"))

    def test_revision_pair_panels_and_audit_panel_report(self):
        self.ctx.cfg["revision_audit_chain"] = "on-with-both-judged"
        field = [{"id": "a2"}, {"id": "a2r"}]
        pair_agg = {
            "field": ["a2", "a2r"], "field_size": 2,
            "stats": {"a2": {"complete": True, "n": 2, "median": -1.0,
                             "mean": -1.0, "iqr": 0.0, "digest": "d" * 64},
                      "a2r": {"complete": True, "n": 2, "median": 1.0,
                              "mean": 1.0, "iqr": 0.0, "digest": "e" * 64}},
            "issue_census": {}, "issue_rows": [], "score_rows": []}
        with patch.object(pp, "aggregate_round", return_value=pair_agg):
            panels = pp.materialize_revision_pair_panels(self.ctx, 1, pair_agg, field)
        self.assertIn("revision_a2", panels)
        panel = panels["revision_a2"]
        self.assertEqual(panel["pre_champion"], "a2")
        self.assertEqual(panel["post_champion"], "a2r")
        self.assertEqual(panel["artifact_prefix"], "round1_revision_pair_a2")
        self.assertTrue(panel.get("report_only"))
        for suffix in ("raw_scores.csv", "issue_census.csv", "issue_matrix.csv",
                       "issue_cumulative.csv", "defects.csv",
                       "pairwise_defects.md", "pairwise_defects.csv",
                       "pairwise_defects.json"):
            path = self.ctx.reports_dir / f"round1_revision_pair_a2_{suffix}"
            self.assertTrue(path.is_file(), str(path))
        lines = pp.audit_panel_lines(1, {"audit_panels": panels})
        text = "\n".join(lines)
        self.assertIn("Audit pair panel `revision_a2`", text)
        self.assertIn("a2", text)
        self.assertIn("a2r", text)
        self.assertIn("Pairwise defects", text)

    def test_champion_attempt_accounting_and_terminal_recovery(self):
        with patch.object(pp, "_execute_attempt_raw", side_effect=self._fake_writer):
            pp.champion_audit_chain(self.ctx, 1, "a2", cmd=["stub"], timeout=1,
                                    retries=0, retry_backoff=0, retry_backoff_max=0)
        rec = self.ctx.run("r1_champion_audit")
        self.assertGreaterEqual(rec.get("attempts") or 0, 1)
        self.assertGreaterEqual(rec.get("stage_attempts") or 0, 1)
        self.assertTrue(rec.get("started"))
        self.assertIsNotNone(rec.get("last_duration"))
        self.assertTrue(rec.get("attempts_log"))
        self.assertEqual(rec["attempts_log"][-1].get("source"), "champion-audit")
        post = self.ctx.run("r1_champion_repair")
        self.assertGreaterEqual(post.get("attempts") or 0, 1)
        self.assertTrue(post.get("started"))
        self.assertTrue(post.get("attempts_log"))
        self.assertEqual(post["attempts_log"][-1].get("source"), "champion-repair")

        # A legacy repair-introduced residual (V-001) is NOT a terminal author
        # block: the next chain re-audits, withholds the repaired candidate
        # when verification still reports a residual, and decides on the
        # intact pre-repair champion with an author advisory (new contract).
        rec = self.ctx.run("r1_champion_audit")
        rec.update(status="failed", blocked_author_work=[{"id": "V-001"}],
                   champion_pre="a2",
                   champion_pre_digest=pp.recorded_version_digest(self.ctx, 1, "a2"),
                   last_error="post-repair verification found unresolved defects; "
                              "author action required")
        rec.pop("blocked_author_kind", None)
        attempts_before = rec.get("attempts")
        self.ctx.save_state()
        calls, recoveries = [], []

        def residual_writer(sb, rec_, cmd, timeout, *args):
            calls.append(1)
            if str(sb).endswith("/audit"):
                pp.write_json_atomic(sb / "AUDIT.json", {
                    "rows": [{"id": "CP-1", "file": "m.md", "location": "paragraph 2",
                              "wrong": "Body", "correct": "Repaired body", "basis": "base",
                              "edit": "replace",
                              "evidence": "read base/m.md and artifact/m.md"}],
                    "blocked": []})
            elif str(sb).endswith("/repair"):
                art = sb / "artifact" / "m.md"
                os.chmod(art, 0o644)
                art.write_text("# T\n\nRepaired body\n")
                pp.write_json_atomic(sb / "LEDGER.json", {"rows": [{
                    "id": "CP-1", "verdict": "confirmed",
                    "reason": "read base/m.md and artifact/m.md",
                    "before": "Body", "after": "Repaired body"}]})
            elif str(sb).endswith("/verification"):
                pp.write_json_atomic(sb / "AUDIT.json", {
                    "rows": [{"id": "V-001", "file": "m.md",
                              "location": "paragraph 2", "wrong": "Repaired body",
                              "correct": "Body", "basis": "over cap",
                              "edit": "trim", "evidence": "counted words"}],
                    "blocked": []})
            return {"rc": 0, "dur": 0, "error": None}

        def fake_recover(code, operation, detail, **kw):
            recoveries.append((code, operation, str(detail)))

        with patch.object(pp, "_execute_attempt_raw", side_effect=residual_writer), \
                patch.object(pp, "recover_stage_incident", side_effect=fake_recover):
            ok, _sel, block = pp.run_champion_post_repair_chain(
                self.ctx, 1, {"champion": "a2", "champion_rep": "a2"}, [],
                {"stats": {}}, cmd=["stub"], timeout=1, retries=0,
                retry_backoff=0, retry_backoff_max=0)
        self.assertTrue(ok)
        self.assertFalse(block.get("blocked"))
        self.assertEqual(block.get("final_champion"), "a2")
        self.assertEqual(block.get("post_champion"), None)
        self.assertGreater(len(calls), 0)
        rec = self.ctx.run("r1_champion_audit")
        self.assertGreater(rec.get("attempts"), attempts_before or 0)
        self.assertTrue(rec.get("author_work_advisory"))
        self.assertNotIn("blocked_author_work", rec)

    def test_champion_audit_failure_attempt_log_and_retry_exhausted(self):
        recoveries = []

        def fake_recover(code, operation, detail, **kw):
            recoveries.append((code, operation, str(detail)))

        def boom(*args, **kwargs):
            raise RuntimeError("champion audit exploded")

        with patch.object(pp, "_execute_attempt_raw", side_effect=boom), \
                patch.object(pp, "recover_stage_incident", side_effect=fake_recover):
            ok, _sel, _block = pp.run_champion_post_repair_chain(
                self.ctx, 1, {"champion": "a2", "champion_rep": "a2"}, [],
                {"stats": {}}, cmd=["stub"], timeout=1, retries=0,
                retry_backoff=0, retry_backoff_max=0)
        self.assertFalse(ok)
        rec = self.ctx.run("r1_champion_audit")
        self.assertEqual(rec.get("status"), "failed")
        self.assertGreaterEqual(rec.get("attempts") or 0, 1)
        self.assertTrue(rec.get("attempts_log"))
        self.assertFalse(rec["attempts_log"][-1].get("ok"))
        self.assertEqual(rec["attempts_log"][-1].get("source"), "champion-audit")
        self.assertTrue(any(c == "RETRY_EXHAUSTED" for c, _o, _d in recoveries))

    def test_deliverable_audit_gaps_on_with_both_judged_and_explicit_off(self):
        self.ctx.cfg.update({
            "champion_audit": "on-with-both-judged",
            "revision_audit_chain": "on-with-both-judged",
            "review_finding_filtering": "on", "concern_audit": "on",
            "response_audit": "on", "template_audit": "on-with-both-judged",
            "rewrite_audit": "on-with-both-judged",
            "integrate_audit": "on-with-both-judged",
            "config_audit": "on-with-both-judged",
            "add_venue_audit": "on-with-both-judged",
            "response_draft_audit": "on-with-both-judged",
            "feedback_audit": "on-with-both-judged"})
        gaps = pp.deliverable_audit_gaps(self.ctx)
        self.assertFalse(any("disabled at setup" in g for g in gaps), str(gaps))
        self.ctx.cfg["champion_audit"] = "off"
        self.ctx.cfg["review_finding_filtering"] = "off"
        off_gaps = pp.deliverable_audit_gaps(self.ctx)
        self.assertTrue(any("champion audit" in g and "off" in g for g in off_gaps),
                        str(off_gaps))
        self.assertTrue(any("review-finding filtering" in g for g in off_gaps),
                        str(off_gaps))

    def test_all_audit_switch(self):
        parser = pp.build_parser()
        off = parser.parse_args(["setup", "--source", "x", "--all-audit", "off"])
        for dest in ("champion_audit", "revision_audit_chain", "concern_audit",
                     "response_audit", "config_audit", "add_venue_audit",
                     "template_audit", "response_draft_audit", "feedback_audit",
                     "rewrite_audit", "integrate_audit"):
            self.assertEqual(getattr(off, dest), "off", dest)
        # Review-finding filtering is a filter, not an audit.
        self.assertEqual(off.audit, "on")
        on = parser.parse_args(["setup", "--source", "x", "--all-audit", "on"])
        for dest in ("champion_audit", "revision_audit_chain", "concern_audit",
                     "response_audit", "config_audit", "add_venue_audit",
                     "template_audit", "response_draft_audit", "feedback_audit",
                     "rewrite_audit", "integrate_audit"):
            self.assertEqual(getattr(on, dest), "on", dest)
        both = parser.parse_args(["setup", "--source", "x", "--all-audit",
                                   "on-with-both-judged"])
        self.assertEqual(both.champion_audit, "on-with-both-judged")
        self.assertEqual(both.revision_audit_chain, "on-with-both-judged")
        self.assertEqual(both.template_audit, "on-with-both-judged")
        both_upper = parser.parse_args(["setup", "--source", "x", "--all-audit", "off",
                                        "--revision-audit", "ON-WITH-BOTH-JUDGED"])
        self.assertEqual(both_upper.revision_audit_chain, "on-with-both-judged")
        self.assertEqual(both_upper.champion_audit, "off")
        # Uppercase wins over a lowercase conflict, including across --all-audit.
        example = parser.parse_args(["setup", "--source", "x", "--all-audit", "off",
                                      "--revision-audit", "ON"])
        self.assertEqual(example.revision_audit_chain, "on")
        self.assertEqual(example.champion_audit, "off")
        self.assertEqual(example.template_audit, "off")
        global_upper = parser.parse_args(["setup", "--source", "x", "--all-audit", "OFF",
                                          "--revision-audit", "on"])
        self.assertEqual(global_upper.revision_audit_chain, "off")
        self.assertEqual(global_upper.champion_audit, "off")
        specific_upper = parser.parse_args(["setup", "--source", "x", "--all-audit", "on",
                                            "--conform-audit", "OFF"])
        self.assertEqual(specific_upper.template_audit, "off")
        self.assertEqual(specific_upper.champion_audit, "on")
        auto = parser.parse_args(["setup", "--source", "x", "--all-audit", "auto"])
        self.assertEqual(auto.all_audit, "auto")
        self.assertEqual(auto.champion_audit, "on-with-both-judged")
        self.assertEqual(auto.revision_audit_chain, "on-with-both-judged")
        self.assertEqual(auto.template_audit, "off")
        auto_reset = parser.parse_args(["setup", "--source", "x", "--all-audit", "off",
                                        "--revision-audit", "ON", "--all-audit", "auto"])
        self.assertEqual(auto_reset.revision_audit_chain, "on")
        self.assertEqual(auto_reset.champion_audit, "on-with-both-judged")
        self.assertEqual(auto_reset.template_audit, "off")
        with self.assertRaises(SystemExit):
            parser.parse_args(["setup", "--source", "x", "--all-audit", "none"])

    def test_decide_reconciles_the_post_repair_winner(self):
        sel = {"champion": "a2", "champion_rep": "a2", "ranking": []}
        rrec = {"pre_repair_champion": "a2", "champion": "cr",
                "post_repair": {"final_champion": "cr", "post_champion": "cr",
                                "pre_champion": "a2", "selection": {"champion": "cr"}}}
        fixed, mismatch = pp.decision_champion_selection(
            self.ctx, 1, {}, sel, rrec)
        self.assertIsNone(mismatch)
        self.assertEqual(fixed["champion"], "cr")
        self.assertEqual(fixed["champion_rep"], "cr")

    def test_chain_prints_pre_post_member_table(self):
        with patch.object(pp, "_execute_attempt_raw", side_effect=self._fake_writer):
            pp.champion_audit_chain(self.ctx, 1, "a2", cmd=["stub"], timeout=1,
                                    retries=0, retry_backoff=0, retry_backoff_max=0)
        pre_sel = {"champion": "a2", "champion_rep": "a2", "tiebreak": {}}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ok, _sel, block = pp.run_champion_post_repair_chain(
                self.ctx, 1, pre_sel, [], {"stats": {}}, cmd=["stub"], timeout=5,
                retries=0, retry_backoff=0, retry_backoff_max=0,
                judge_cmd=[sys.executable,
                           str(WS / ".paper_test" / "stub_judge.py")],
                judge_timeout=20, judge_manual=False, manual=False,
                nowait=False, poll=1, jobs=1)
        self.assertTrue(ok)
        self.assertTrue(block["applied"])
        text = out.getvalue()
        self.assertIn("champion audit pre/post member table", text)
        self.assertIn("member | burden | median | mean", text)
        self.assertIn("pre-repair champion", text)
        self.assertIn("post-repair champion", text)
        self.assertIn("a2", text)
        self.assertIn("cr", text)

    def test_withheld_repair_prints_pre_member_row(self):
        audit = _run_dict(
            "r1_champion_audit", "champion_audit",
            champion_pre="a2",
            champion_pre_digest=pp.recorded_version_digest(self.ctx, 1, "a2"),
            pipeline_code_digest=pp.champion_code_digest(),
            champion_post_champion=None,
            champion_post_changed=False,
            champion_withheld={
                "reason": "the bounded repair introduced a mechanical regression",
                "candidate_kept": "a2"},
            champion_audit_result={"status": "done", "repairs": 1})
        self.ctx.state["runs"]["r1_champion_audit"] = audit
        self.ctx.save_state()
        pre_agg = {
            "stats": {"a2": {
                "median": 1.0, "mean": 1.0, "iqr": 0.0, "digest": "d" * 64,
                "n": 2, "expected_n": 2, "vs_original": 2.0, "vs_base": 2.0,
                "author_placeholders": 0}},
            "issue_census": {}}
        pre_sel = {"champion": "a2", "champion_rep": "a2",
                   "ranking": [{"id": "a2", "is_base": False,
                                "writing_remaining": 0}]}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ok, _sel, block = pp.run_champion_post_repair_chain(
                self.ctx, 1, pre_sel, [], pre_agg, cmd=["stub"], timeout=1,
                retries=0, retry_backoff=0, retry_backoff_max=0)
        self.assertTrue(ok)
        self.assertIsNone(block.get("post_champion"))
        text = out.getvalue()
        self.assertIn("no accepted post-repair candidate", text)
        self.assertIn("pre-repair member row", text)
        self.assertIn("post-repair candidate withheld", text)
        self.assertIn("CHAMPION (pre-repair)", text)

    def test_stage_finding_count_log_suffix(self):
        ctx = self.ctx
        guided = {"kind": "guided_review",
                  "summary": {"findings_total": 20, "critical_found": 0,
                              "major_found": 10, "minor_found": 10},
                  "sandbox": "runs/r_log_counts"}
        note = pp._stage_finding_counts(ctx, guided)
        self.assertIn("findings: 20", note)
        self.assertIn("major 10", note)
        discovery = self.root / "runs" / "r_log_counts" / "guided_review" / "round2"
        discovery.mkdir(parents=True, exist_ok=True)
        (discovery / "findings_extra.json").write_text(json.dumps(
            {"findings": [{"id": "X-001"}, {"id": "X-002"}]}))
        note = pp._stage_finding_counts(ctx, guided)
        self.assertIn("discovery findings 2", note)
        cold = {"kind": "cold_start_review",
                "summary": {"findings": 14, "verified": 13, "areas": 14}}
        self.assertIn("findings: 14 (verified 13, areas 14)",
                      pp._stage_finding_counts(ctx, cold))
        repair = {"kind": "revision_repair",
                  "summary": {"rows_total": 6, "confirmed": 5, "rejected": 1}}
        self.assertIn("repair rows 6 (confirmed 5, rejected 1)",
                      pp._stage_finding_counts(ctx, repair))
        audit = {"kind": "revision_audit", "revision_audit": {"rows": 6}}
        self.assertIn("repair rows 6", pp._stage_finding_counts(ctx, audit))

    def test_apply_results_prints_finding_counts(self):
        rec = _run_dict("r1_a2r_repair", "revision_repair")
        rec.update(status="pending", attempts_log=[], tolerated_fail=None,
                   summary={"rows_total": 6, "confirmed": 5, "rejected": 1})

        class _Ctx:
            def __init__(self, record):
                self.rec = record
                self.saved = 0

            def run(self, rid):
                return self.rec

            def save_state(self):
                self.saved += 1

        def _done_postcheck(c, r):
            r["status"] = "done"
            r["postcheck"] = {"errors": [], "warnings": []}

        out = io.StringIO()
        with patch.object(pp, "postcheck", _done_postcheck):
            with contextlib.redirect_stdout(out):
                pp.apply_results(_Ctx(rec), {"r1_a2r_repair": {
                    "rc": 0, "error": None, "dur": 1.0}})
        self.assertIn("repair rows 6 (confirmed 5, rejected 1)", out.getvalue())

    def test_defaults_requested(self):
        parser = pp.build_parser()
        a = parser.parse_args(["setup", "--source", "x", "--judges", "2"])
        self.assertEqual(a.audit, "on")                    # review finding filter
        self.assertEqual(a.revision_audit_chain, "on-with-both-judged")  # revision audit
        self.assertEqual(a.champion_audit, "on-with-both-judged")  # champion audit
        for name in pp.WRITE_AUDIT_CONFIG_KEYS:
            expected = ("on-with-both-judged"
                        if name in ("champion", "champion_audit") else "off")
            self.assertEqual(pp.write_audit_policy(None, a,
                                                   pp.WRITE_AUDIT_CONFIG_KEYS[name]),
                             expected, name)
        self.assertEqual(pp.write_audit_policy(None, {}, "champion_audit"),
                         "on-with-both-judged")
        self.assertEqual(pp.write_audit_policy(None, {}, "revision_audit_chain"),
                         "on-with-both-judged")
        self.assertEqual(pp.round_post_repair_judges(self.ctx, 1), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
