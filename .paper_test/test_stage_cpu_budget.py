#!/usr/bin/env python3
"""Exercise the CPU limits without waiting for the production budget."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import paper_refine_pipeline as pipeline


class StageCpuBudgetTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix", "requires POSIX resource limits")
    def test_agent_and_child_inherit_kernel_budget(self):
        code = (
            "import resource, subprocess, sys\n"
            "assert resource.getrlimit(resource.RLIMIT_CPU)[1] == 2\n"
            "subprocess.run([sys.executable, '-c', 'import resource; "
            "assert resource.getrlimit(resource.RLIMIT_CPU)[1] == 2'], check=True)\n"
        )
        with mock.patch.object(pipeline, "_SESSION_CPU_SECONDS", 2):
            cmd = pipeline._cpu_limited_agent_command([sys.executable, "-c", code])
            subprocess.run(cmd, check=True, timeout=20)

    @unittest.skipUnless(sys.platform.startswith("linux"), "requires Linux proc accounting")
    def test_attempt_stops_busy_child_and_records_diagnostic(self):
        # Exercise the group guard independently of the per-process kernel guard.
        code = (
            "import subprocess, sys\n"
            "child = subprocess.Popen([sys.executable, '-c', 'while True: pass'])\n"
            "child.wait()\n"
        )
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(pipeline, "_SESSION_CPU_SECONDS", 0.10), \
                mock.patch.object(pipeline, "_cpu_limited_agent_command", side_effect=list), \
                mock.patch.object(pipeline, "record_recovery") as recovery:
            sandbox = Path(directory)
            (sandbox / "PROMPT.md").write_text("Test prompt.", encoding="utf-8")
            result = pipeline._execute_attempt_raw(
                sandbox, {"id": "cpu-test", "kind": "judge"},
                [sys.executable, "-c", code], 20, archive_marker=False,
            )
            self.assertEqual(result["failure_kind"], "cpu_budget", result)
            self.assertIn("local CPU budget", Path(result["log"]).read_text())
            self.assertEqual(recovery.call_args.args[:2], ("CPU_BUDGET_EXCEEDED", "cpu-test"))

    @unittest.skipUnless(hasattr(signal, "ITIMER_PROF"), "requires a profiling timer")
    def test_local_guard_ignores_sleep_and_preserves_outer_deadline(self):
        previous = signal.getsignal(signal.SIGPROF)
        with mock.patch.object(pipeline, "_SESSION_CPU_SECONDS", 0.15):
            with pipeline._stage_cpu_budget("sleeping"):
                time.sleep(0.20)
            with self.assertRaisesRegex(pipeline._StageCpuBudgetExceeded, "outer stage"):
                with pipeline._stage_cpu_budget("outer stage"):
                    with pipeline._stage_cpu_budget("inner phase"):
                        while True:
                            pass
        self.assertEqual(signal.getitimer(signal.ITIMER_PROF), (0, 0))
        self.assertEqual(signal.getsignal(signal.SIGPROF), previous)


if __name__ == "__main__":
    unittest.main()
