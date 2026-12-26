#!/usr/bin/env python3
"""Report-only pre/post pair panels for rewrite/integrate/conform audits."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

WS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("audit_pair_pp",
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


class AuditPairPanelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "root"
        (self.root / "runs").mkdir(parents=True)
        (self.root / "non-revised").mkdir()
        (self.root / "non-revised" / "m.md").write_text("# T\n\nBody\n")
        (self.root / "reports").mkdir()
        self.cfg = {
            "rounds": 1, "judges": 1, "rewrites": [2],
            "small_rewrites": [1], "large_rewrites": [1], "revises": [0],
            "integrators": [0], "review_scope": ["full"],
            "revision_chain": "linear", "revision_audit_chain": "on",
            "audit": "on", "review_finding_filtering": "on",
            "champion_audit": "off", "guided_review": "off",
            "cold_start_review": "off", "source": "fixture",
            "rewrite_audit": "on-with-both-judged",
        }
        (self.root / "pipeline_config.json").write_text(json.dumps(self.cfg))
        state = {"version": pp.STATE_VERSION, "runs": {},
                 "rounds": {"1": {"round": 1, "status": "pending"}},
                 "pinned": [], "log": [], "judge_salt": "test-salt",
                 "config": self.cfg}
        (self.root / "state.json").write_text(json.dumps(state))
        self.ctx = pp.Ctx(self.root)
        self.ctx.load()
        # A rewrite writer: pre-repair snapshot and the accepted (post-repair) package.
        wr = self.ctx.sandbox_of(self.ctx.register(
            "r1_wstruct1", "rewrite", 1, "runs/r1_wstruct1",
            produces="wstruct1", rewrite_level="structural"))
        (wr / "rewritten").mkdir(parents=True)
        (wr / "rewritten" / "m.md").write_text("# T\n\nRepaired body\n")
        pre = wr / "write_quality" / "prerepair"
        pre.mkdir(parents=True)
        (pre / "m.md").write_text("# T\n\nBody\n")
        post = wr / "rewritten"
        digest = pp.manifest_digest(pp.manifest_for_sources(
            [(post, "", pp.CORPUS_EXCLUDE_TOP)], owner_root=self.ctx.root))
        fp = pp.corpus_content_set_fingerprint(
            [(post, "", pp.CORPUS_EXCLUDE_TOP)], owner_root=self.ctx.root)
        rec = self.ctx.run("r1_wstruct1")
        rec.update(status="done", write_audit="on-with-both-judged",
                   corpus_digest=digest, content_fingerprint=fp,
                   corpus_rule_version=pp.BOOKKEEPING_RULE_VERSION,
                   write_quality={
                       "status": "done", "role": "rewrite",
                       "artifact_digest": pp._write_owned_digest(post),
                       "audited_digest": pp._write_digest(pre),
                       "audit_prerepair": {
                           "snapshot": "write_quality/prerepair",
                           "digest": pp._write_digest(pre),
                       }})
        self.ctx.save_state()

    def test_audit_pair_specs_and_derived_prerepair_version(self):
        specs = pp.audit_pair_specs(self.ctx, 1)
        self.assertEqual(len(specs), 1)
        self.assertEqual(specs[0]["key"], "rewrite_wstruct1")
        self.assertEqual(specs[0]["pre_vid"], "wstruct1pre")
        self.assertEqual(specs[0]["post_vid"], "wstruct1")
        pre = pp._ensure_audit_pair_prerepair(self.ctx, specs[0])
        self.assertEqual(pre["produces"], "wstruct1pre")
        self.assertEqual(pre["status"], "done")
        self.assertTrue(pp.recorded_version_digest(self.ctx, 1, "wstruct1pre"))
        self.assertNotEqual(pp.recorded_version_digest(self.ctx, 1, "wstruct1pre"),
                            pp.recorded_version_digest(self.ctx, 1, "wstruct1"))

    def test_pair_panel_is_built_report_only(self):
        spec = pp.audit_pair_specs(self.ctx, 1)[0]
        pp._ensure_audit_pair_prerepair(self.ctx, spec)
        ids = pp.materialize_post_repair_judges(
            self.ctx, 1, spec["pre_vid"], spec["post_vid"],
            pair_key=spec["key"], judges=1)
        self.assertEqual(len(ids), 2)
        for rid in ids:
            rec = self.ctx.run(rid)
            label = next(iter(rec["label_map"]))
            rec["scores"] = {"comparisons": [{
                "opponent_label": label,
                "score": 1 if rec["target_id"] == "wstruct1" else -1,
                "basis": "evidence", "reason": "repair removed the defect",
                "resolved": [], "introduced": []}]}
            rec["status"] = "done"
        self.ctx.save_state()
        panels, gaps = pp.run_audit_pair_panels(
            self.ctx, 1, cmd=["stub"], timeout=1, jobs=1, retries=0,
            manual=False, nowait=False, poll=1,
            judge_cmd=["stub"], judge_timeout=1)
        self.assertEqual(gaps, [])
        self.assertIn("rewrite_wstruct1", panels)
        panel = panels["rewrite_wstruct1"]
        self.assertEqual(panel["pre_champion"], "wstruct1pre")
        self.assertEqual(panel["post_champion"], "wstruct1")
        self.assertEqual(panel["final_champion"], "wstruct1")
        self.assertTrue(panel.get("report_only"))
        prefix = panel["artifact_prefix"]
        for suffix in ("raw_scores.csv", "issue_census.csv", "issue_matrix.csv",
                       "issue_cumulative.csv", "defects.csv",
                       "pairwise_defects.md", "pairwise_defects.csv",
                       "pairwise_defects.json"):
            self.assertTrue((self.ctx.reports_dir / f"{prefix}_{suffix}").is_file(),
                            f"{prefix}_{suffix}")
        lines = pp.audit_panel_lines(1, {"audit_panels": panels})
        text = "\n".join(lines)
        self.assertIn("Audit pair panel `rewrite_wstruct1`", text)
        self.assertIn("wstruct1pre", text)
        self.assertIn("wstruct1", text)

    def test_conform_pair_uses_the_round_base_and_its_prerepair_snapshot(self):
        tdir = self.root / "template_rewrite"
        (tdir / "out").mkdir(parents=True)
        (tdir / "out" / "m.md").write_text("# T\n\nConformed repaired body\n")
        pre = tdir / "write_quality" / "prerepair"
        pre.mkdir(parents=True)
        (pre / "m.md").write_text("# T\n\nConformed body\n")
        trec = self.ctx.register("template_rewrite", "template-rewrite", 0,
                                 "template_rewrite")
        trec.update(status="done", write_audit="on-with-both-judged",
                    write_quality={"status": "done", "role": "template-rewrite",
                                   "audit_prerepair": {
                                       "snapshot": "write_quality/prerepair",
                                       "digest": pp._write_digest(pre)}})
        a1 = self.ctx.register("r1_a1", "a1", 1, "runs/r1_a1")
        (self.root / "runs" / "r1_a1" / "base").mkdir(parents=True)
        (self.root / "runs" / "r1_a1" / "base" / "m.md").write_text(
            "# T\n\nConformed repaired body\n")
        a1.update(status="done", corpus_digest=pp.manifest_digest(
            pp.manifest_for_sources(
                [(self.root / "runs" / "r1_a1" / "base", "", pp.CORPUS_EXCLUDE_TOP)],
                owner_root=self.ctx.root)))
        self.ctx.save_state()
        specs = {s["key"]: s for s in pp.audit_pair_specs(self.ctx, 1)}
        self.assertIn("conform", specs)
        self.assertEqual(specs["conform"]["pre_vid"], "a1pre")
        self.assertEqual(specs["conform"]["post_vid"], "a1")
        rec = pp._ensure_audit_pair_prerepair(self.ctx, specs["conform"])
        self.assertEqual(rec["id"], "r1_a1pre")
        self.assertEqual(rec["status"], "done")
        self.assertEqual(rec["produces"], "a1pre")
        self.assertTrue((self.ctx.sandbox_of(rec) / "prerepair" / "m.md").is_file())
        # The conformed post-repair package is the round base `a1`, whose id
        # collides with the ranking's retired base placeholder. The pair panel
        # must still select the actual winning side.
        ids = pp.materialize_post_repair_judges(
            self.ctx, 1, specs["conform"]["pre_vid"], specs["conform"]["post_vid"],
            pair_key="conform", judges=1)
        for rid in ids:
            jrec = self.ctx.run(rid)
            label = next(iter(jrec["label_map"]))
            jrec["scores"] = {"comparisons": [{
                "opponent_label": label,
                "score": 1 if jrec["target_id"] == "a1" else -1,
                "basis": "evidence", "reason": "the conformed copy improved",
                "resolved": [], "introduced": []}]}
            jrec["status"] = "done"
        self.ctx.save_state()
        with patch.object(pp, "audit_pair_specs", return_value=[specs["conform"]]):
            panels, gaps = pp.run_audit_pair_panels(
                self.ctx, 1, cmd=["stub"], timeout=1, jobs=1, retries=0,
                manual=False, nowait=False, poll=1,
                judge_cmd=["stub"], judge_timeout=1)
        self.assertEqual(gaps, [])
        self.assertEqual(panels["conform"]["final_champion"], "a1")

    def test_write_audit_chain_snapshots_the_pre_repair_bytes(self):
        _tmp = tempfile.TemporaryDirectory(prefix="audit_pair_chain_")
        self.addCleanup(_tmp.cleanup)
        root = Path(_tmp.name) / "root"
        (root / "runs" / "r1_wstruct1" / "rewritten").mkdir(parents=True)
        (root / "non-revised").mkdir()
        (root / "reports").mkdir()
        (root / "non-revised" / "m.md").write_text("# T\n\nBody\n")
        (root / "runs" / "r1_wstruct1" / "rewritten" / "m.md").write_text(
            "# T\n\nBody\n")
        cfg = dict(self.cfg)
        (root / "pipeline_config.json").write_text(json.dumps(cfg))
        state = {"version": pp.STATE_VERSION, "runs": {},
                 "rounds": {"1": {"round": 1, "status": "pending"}},
                 "pinned": [], "log": [], "judge_salt": "test-salt",
                 "config": cfg}
        (root / "state.json").write_text(json.dumps(state))
        ctx = pp.Ctx(root)
        ctx.load()
        sb = ctx.runs_dir / "r1_wstruct1"
        rec = ctx.register("r1_wstruct1", "rewrite", 1, "runs/r1_wstruct1",
                           produces="wstruct1")
        rec["write_audit"] = "on-with-both-judged"
        rec["status"] = "running"
        rec["write_retry_policy"] = pp.write_retry_policy(0, 0, 0)
        ctx.save_state()

        def fake_writer(attempt_sb, attempt_rec, cmd, timeout, *args):
            if str(attempt_sb).endswith("/audit"):
                pp.write_json_atomic(attempt_sb / "AUDIT.json", {
                    "rows": [{"id": "W-1", "file": "m.md",
                              "location": "paragraph 2", "wrong": "Body",
                              "correct": "Repaired", "basis": "base",
                              "edit": "replace",
                              "evidence": "read base/m.md and artifact/m.md"}],
                    "blocked": []})
            elif str(attempt_sb).endswith("/repair"):
                art = attempt_sb / "artifact" / "m.md"
                os.chmod(art, 0o644)
                art.write_text("# T\n\nRepaired\n")
                pp.write_json_atomic(attempt_sb / "LEDGER.json", {"rows": [{
                    "id": "W-1", "verdict": "confirmed",
                    "reason": "read base/m.md",
                    "before": "Body", "after": "Repaired"}]})
            elif str(attempt_sb).endswith("/verification"):
                pp.write_json_atomic(attempt_sb / "AUDIT.json",
                                     {"rows": [], "blocked": []})
            return {"rc": 0, "dur": 0, "error": None}

        with patch.object(pp, "_execute_attempt_raw", side_effect=fake_writer):
            result = pp.audit_write_output(
                sb, rec, ["stub"], 5, output_rel="rewritten", ctx=ctx)
        self.assertEqual(result.get("status"), "done")
        pair = result.get("audit_prerepair") or {}
        self.assertTrue(pair.get("snapshot"), str(pair))
        pre = sb / pair["snapshot"]
        self.assertEqual((pre / "m.md").read_text(), "# T\n\nBody\n")
        self.assertEqual((sb / "rewritten" / "m.md").read_text(),
                         "# T\n\nRepaired\n")

    def test_agents_preview_lists_pair_judges_with_a_single_candidate(self):
        rrec = self.ctx.round_rec(1)
        rrec["field"] = ["a1"]
        self.ctx.save_state()
        rows = pp.agent_session_plan(self.ctx)
        pair_judges = [entry for row in rows for entry in (row.get("producing") or [])
                       if entry.get("stage") == "post_repair_judge"
                       and "rewrite_wstruct1" in str(entry.get("label") or "")]
        self.assertTrue(pair_judges, rows)

    def test_all_applicable_audits_implement_their_pair_panel(self):
        self.assertEqual(set(pp.AUDIT_BOTH_JUDGED_IMPLEMENTED),
                         set(pp.AUDIT_BOTH_JUDGED_APPLICABLE))
        gaps = pp.audit_both_judged_gaps(self.ctx)
        self.assertFalse(any("rewrite_audit" in g or "integrate_audit" in g
                             or "template_audit" in g or "champion_audit" in g
                             or "revision_audit" in g for g in gaps), str(gaps))


if __name__ == "__main__":
    unittest.main()
