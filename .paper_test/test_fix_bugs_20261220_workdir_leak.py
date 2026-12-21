#!/usr/bin/env python3
"""Regression checks for the 2026-12-20 run_all work-directory leak.

`work_dir_for()` returns `<rundir>/work` when `--logs` is already on tmpfs, and
`main()` used to register its exit cleanup only when `work_dir_for()` had
allocated a fresh `paper-tests-work-*` directory.  Every test-gate run whose
logs lived in `/dev/shm/gdp` therefore left its work tree behind (95 run
directories, ~42 GB of /dev/shm by 2026-12-20).

These checks drive a throwaway copy of `run_all.py` (with `is_tmpfs` forced
true) so they do not depend on the host having a writable tmpfs:

1. an auto work base beside the logs is removed on exit; logs/status survive;
2. an explicit `--work-dir` is left alone;
3. `PAPER_TEST_KEEP_WORK=1` leaves the auto work base for inspection.

Run:  python3 .paper_test/test_fix_bugs_20261220_workdir_leak.py
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix):
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


WRAPPER = '''\
import importlib.util
import sys
from pathlib import Path

harness, logs, *extra = sys.argv[1:]
target = Path(harness) / ".paper_test" / "run_all.py"
spec = importlib.util.spec_from_file_location("paper_run_all_under_test", target)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
# Simulate the gate's `--logs` on /dev/shm: work_dir_for() then returns
# <rundir>/work without allocating a fresh paper-tests-work-* directory.
mod.is_tmpfs = lambda path: True
mod.dispatch_plan = lambda todo: (list(todo), None, False)
sys.argv = ["run_all.py", "--engine", "python", "-j", "1",
            "--only", "test_pass", *extra, "--logs", logs]
raise SystemExit(mod.main())
'''


def _run_harness(work_mode, keep_work=False):
    root = scratch("fb1220_runall_")
    harness = root / "harness"
    hdir = harness / ".paper_test"
    hdir.mkdir(parents=True)
    shutil.copy2(WS / ".paper_test" / "run_all.py", hdir / "run_all.py")
    shutil.copy2(WS / ".paper_test" / "run_one.sh", hdir / "run_one.sh")
    (hdir / "test_pass.py").write_text(
        "from __future__ import annotations\n"
        "import sys\n"
        "print('[ok ] fake suite check')\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    logs = root / "logs"
    logs.mkdir()
    wrapper = root / "run_wrapper.py"
    wrapper.write_text(WRAPPER, encoding="utf-8")
    extra = []
    if work_mode == "explicit":
        explicit = root / "explicit-work"
        extra = ["--work-dir", str(explicit)]
    env = dict(os.environ)
    env.pop("PAPER_TEST_KEEP_WORK", None)
    if keep_work:
        env["PAPER_TEST_KEEP_WORK"] = "1"
    proc = subprocess.run(
        [sys.executable, str(wrapper), str(harness), str(logs), *extra],
        capture_output=True, text=True, timeout=120, env=env,
    )
    return proc, logs, (root / "explicit-work" if work_mode == "explicit" else logs / "work")


def test_auto_work_tree_is_removed():
    proc, logs, work = _run_harness("auto")
    check("auto run exits 0", proc.returncode == 0,
          (proc.stdout + proc.stderr)[-400:])
    check("auto work tree is removed on exit", not work.exists(), str(work))
    check("logs and status evidence survive",
          (logs / "test_pass.py.log").is_file()
          and (logs / "status" / "test_pass.py.rc").is_file(),
          f"logs={sorted(p.name for p in logs.iterdir()) if logs.is_dir() else 'missing'}")


def test_explicit_work_dir_is_kept():
    proc, _logs, work = _run_harness("explicit")
    check("explicit --work-dir run exits 0", proc.returncode == 0,
          (proc.stdout + proc.stderr)[-400:])
    check("explicit --work-dir is not removed", work.is_dir(), str(work))


def test_keep_work_env_preserves_auto_tree():
    proc, logs, work = _run_harness("auto", keep_work=True)
    check("PAPER_TEST_KEEP_WORK run exits 0", proc.returncode == 0,
          (proc.stdout + proc.stderr)[-400:])
    check("PAPER_TEST_KEEP_WORK=1 keeps the auto work tree", work.is_dir(), str(work))
    check("kept work tree holds the suite scratch",
          (work / "test_pass.py").is_dir(), str(work / "test_pass.py"))


def main():
    try:
        for fn in (test_auto_work_tree_is_removed,
                   test_explicit_work_dir_is_kept,
                   test_keep_work_env_preserves_auto_tree):
            try:
                fn()
            except Exception as exc:                                # noqa: BLE001
                check(f"{fn.__name__} raised", False, f"{type(exc).__name__}: {exc}")
    finally:
        for d in TMPDIRS:
            shutil.rmtree(d, ignore_errors=True)
    print()
    if FAILS:
        print(f"{len(FAILS)} CHECK(S) FAILED: {', '.join(FAILS)}")
        return 1
    print("ALL 2026-12-20 WORKDIR-LEAK CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
