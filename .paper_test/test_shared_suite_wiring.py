"""The gate runs the shared runtime's suite before paper-refine's own.

`agent-common` is the submodule both repositories import at run time; a red
shared suite makes a green paper-refine result meaningless.  These cases pin the
three behaviours that matter: run it on a full gate, skip it for `--only`, and
say *why* when the submodule is absent or its pin is too old.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
RUNNER = HERE / "run_all.py"
REDLINE = HERE.parent


def load_runner():
    spec = importlib.util.spec_from_file_location("paper_run_all", RUNNER)
    module = importlib.util.module_from_spec(spec)
    sys.modules["paper_run_all"] = module
    spec.loader.exec_module(module)
    return module


class SharedSuiteWiringTests(unittest.TestCase):
    def setUp(self):
        self.runner = load_runner()

    def run_shared(self, agent_common, *, keep_skip=False):
        out = io.StringIO()
        with mock.patch.object(self.runner, "AGENT_COMMON", Path(agent_common)):
            with contextlib.redirect_stdout(out):
                # The operator's documented escape hatch must not turn the
                # WIRING tests red: clear it for every case except the one that
                # explicitly exercises the hatch.
                with mock.patch.dict(os.environ, {}, clear=False):
                    if not keep_skip:
                        os.environ.pop("PAPER_SKIP_SHARED_TESTS", None)
                    ok = self.runner.run_shared_suite()
        return ok, out.getvalue()

    def test_a_missing_submodule_is_skipped_not_failed(self):
        with tempfile.TemporaryDirectory() as directory:
            ok, output = self.run_shared(directory)
        self.assertTrue(ok)
        self.assertIn("not initialized", output)

    def test_the_env_escape_hatch_skips_it(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "agent_common").mkdir()
            (Path(directory) / "agent_common" / "__init__.py").write_text("")
            with mock.patch.dict(os.environ, {"PAPER_SKIP_SHARED_TESTS": "1"}):
                ok, output = self.run_shared(directory, keep_skip=True)
        self.assertTrue(ok)
        self.assertIn("PAPER_SKIP_SHARED_TESTS", output)

    def test_a_pin_without_the_tests_directory_fails_with_the_reason(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "agent_common").mkdir()
            ok, output = self.run_shared(directory)
        self.assertFalse(ok)
        self.assertIn("no tests/ at this pin", output)

    def test_a_green_shared_suite_passes(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "agent_common").mkdir()
            (Path(directory) / "tests").mkdir()
            completed = mock.Mock(returncode=0, stdout="OK", stderr="")
            with mock.patch.object(self.runner.subprocess, "run", return_value=completed):
                ok, output = self.run_shared(directory)
        self.assertTrue(ok)
        self.assertIn("PASS", output)

    def test_a_red_shared_suite_fails_the_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "agent_common").mkdir()
            (Path(directory) / "tests").mkdir()
            completed = mock.Mock(returncode=1, stdout="FAIL: x", stderr="boom")
            with mock.patch.object(self.runner.subprocess, "run", return_value=completed):
                ok, output = self.run_shared(directory)
        self.assertFalse(ok)
        self.assertIn("FAILED", output)

    def test_the_listing_does_not_run_the_shared_suite(self):
        sentinel = mock.Mock(side_effect=AssertionError("must not run for --list"))
        argv = sys.argv
        sys.argv = ["run_all.py", "--list"]
        try:
            with mock.patch.object(self.runner, "run_shared_suite", sentinel):
                with mock.patch.object(self.runner, "suites", return_value=["a.py"]):
                    with contextlib.redirect_stdout(io.StringIO()):
                        code = self.runner.main()
        finally:
            sys.argv = argv
        self.assertEqual(code, 0)
        sentinel.assert_not_called()


    def test_a_red_shared_suite_stops_the_gate_before_dispatch(self):
        argv = sys.argv
        sys.argv = ["run_all.py"]
        try:
            with mock.patch.object(self.runner, "suites", return_value=["a.py"]):
                with mock.patch.object(
                    self.runner, "run_shared_suite", return_value=False
                ):
                    with contextlib.redirect_stdout(io.StringIO()):
                        code = self.runner.main()
        finally:
            sys.argv = argv
        self.assertEqual(code, 1)

if __name__ == "__main__":
    unittest.main(verbosity=2)
