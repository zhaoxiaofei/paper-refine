#!/usr/bin/env python3
"""Linear chain, stage 1: repaired-candidate ids and eligibility.

The repaired candidate `a{k}r` is a candidate (judged, integratable) but NOT a
pool member: the pool keeps its M+N shape, so the integrator mask and the
integration-arm count do not change. It becomes a candidate only when its
repair run AND its independent verification are `done`.
"""
import importlib.util
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

WS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("linear_chain_ids", WS / "paper_refine_pipeline.py")
pp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pp
spec.loader.exec_module(pp)


class Runs:
    """Minimal Ctx: only what the id helpers read."""

    def __init__(self, runs):
        self.runs = runs

    def run(self, rid):
        return self.runs.get(rid)


class RepairedIds(unittest.TestCase):
    def test_vid_forms(self):
        self.assertEqual(pp.repaired_vid(1), "a2r")
        self.assertEqual(pp.repaired_vid(2), "a3r")
        self.assertTrue(pp.is_repaired_vid("a2r"))
        self.assertFalse(pp.is_repaired_vid("a2"))
        self.assertTrue(pp.is_fresh_vid("a2r"))
        self.assertEqual(pp.arm_of_vid("a2r"), "revise")

    def test_run_ids(self):
        self.assertEqual(pp.rid_for_fresh(1, "a2r"), "r1_a2r_repair")
        self.assertEqual(pp.rid_revision_audit(1, 1), "r1_a2_audit")
        self.assertEqual(pp.rid_repair_verify(1, 1), "r1_a2r_verify")

    def test_pool_shape_is_unchanged(self):
        # The repaired candidate must not become a pool member: the mask and the
        # integration-arm count depend on the pool's M+N shape.
        self.assertEqual(pp.round_pool_ids(0, 1), ["a1", "a2"])
        self.assertEqual(pp.round_pool_ids(1, 2), ["a1", "wstruct1", "a2", "a3"])

    def test_candidate_needs_repair_and_verification(self):
        runs = {"r1_a2r_repair": {"status": "done"}}
        with patch.object(pp, "round_counts", lambda ctx, r: (0, 1)):
            self.assertEqual(pp.round_repaired_ids_run(Runs(runs), 1), [])
        runs["r1_a2r_verify"] = {"status": "done"}
        with patch.object(pp, "round_counts", lambda ctx, r: (0, 1)):
            self.assertEqual(pp.round_repaired_ids_run(Runs(runs), 1), ["a2r"])
        runs["r1_a2r_verify"] = {"status": "failed"}
        with patch.object(pp, "round_counts", lambda ctx, r: (0, 1)):
            self.assertEqual(pp.round_repaired_ids_run(Runs(runs), 1), [])

    def test_candidate_lists_include_repaired_only_when_produced(self):
        self.assertEqual(pp.round_repaired_ids(0, 2), ["a2r", "a3r"])
        # The static list describes the pool-derived field only: a repaired
        # candidate cannot appear before its runs exist.
        self.assertEqual(pp.round_candidate_ids(0, 1), ["a2", "i1", "i2"])
        with patch.object(pp, "round_counts", lambda ctx, r: (0, 1)):
            self.assertEqual(pp.round_candidate_ids_run(Runs({}), 1),
                             ["a2", "i1", "i2"])
        runs = {"r1_a2r_repair": {"status": "done"},
                "r1_a2r_verify": {"status": "done"}}
        with patch.object(pp, "round_counts", lambda ctx, r: (0, 1)):
            self.assertEqual(pp.round_candidate_ids_run(Runs(runs), 1),
                             ["a2", "a2r", "i1", "i2"])


if __name__ == "__main__":
    unittest.main()
