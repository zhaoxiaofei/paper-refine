#!/usr/bin/env python3
"""Champion audit -> bounded repair -> pre/post champion judge chain."""
from __future__ import annotations

import importlib.util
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

    def test_all_audit_switch(self):
        parser = pp.build_parser()
        off = parser.parse_args(["setup", "--source", "x", "--all-audit", "off"])
        for dest in ("champion_audit", "revision_audit_chain", "concern_audit",
                     "response_audit", "config_audit", "add_venue_audit",
                     "template_audit", "response_writer_audit",
                     "response_draft_audit", "feedback_audit", "rewrite_audit",
                     "integrate_audit"):
            self.assertEqual(getattr(off, dest), "off", dest)
        # Review-finding filtering is a filter, not an audit.
        self.assertEqual(off.audit, "on")
        on = parser.parse_args(["setup", "--source", "x", "--all-audit", "on"])
        for dest in ("champion_audit", "revision_audit_chain", "concern_audit",
                     "response_audit", "config_audit", "add_venue_audit",
                     "template_audit", "response_writer_audit",
                     "response_draft_audit", "feedback_audit", "rewrite_audit",
                     "integrate_audit"):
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

    def test_defaults_requested(self):
        parser = pp.build_parser()
        a = parser.parse_args(["setup", "--source", "x", "--judges", "2"])
        self.assertEqual(a.audit, "on")                    # review finding filter
        self.assertEqual(a.revision_audit_chain, "on")     # revision audit
        self.assertEqual(a.champion_audit, "on-with-both-judged")  # champion audit
        for name in pp.WRITE_AUDIT_CONFIG_KEYS:
            expected = ("on-with-both-judged"
                        if name in ("champion", "champion_audit") else "off")
            self.assertEqual(pp.write_audit_policy(None, a,
                                                   pp.WRITE_AUDIT_CONFIG_KEYS[name]),
                             expected, name)
        self.assertEqual(pp.write_audit_policy(None, {}, "champion_audit"),
                         "on-with-both-judged")
        self.assertEqual(pp.round_post_repair_judges(self.ctx, 1), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
