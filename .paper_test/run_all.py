#!/usr/bin/env python3
"""Run every `.paper_test/test_*.py` suite, in parallel.

Sequential, the full set takes tens of minutes (measured: the slowest suites
alone run for 3-4 minutes, waiting on stub agents, LibreOffice, pdflatex and
sleeps); with the default parallelism it finishes in a few minutes. They are
independent (each builds its own root under `tempfile.mkdtemp`, and the fixed
paths they use are per-suite), so they can run at once:

    python3 .paper_test/run_all.py                 # built-in pool, 32 jobs by default
    python3 .paper_test/run_all.py -j 4            # cap the parallelism
    python3 .paper_test/run_all.py -j 1            # exactly the old sequential loop
    python3 .paper_test/run_all.py --only test_pipeline.py test_docx_format_1_scan_fix.py
    python3 .paper_test/run_all.py --engine parallel # GNU parallel, if you want it

Each suite's line is printed the moment its status files appear, so a running
gate shows progress instead of one header line. GNU parallel is NOT the default
(2026-12-13): its `--load` default is 100% -- one runnable per CPU -- and a
suite spawns several interpreters, so load sits above the core count and
parallel silently stops launching. A `-j 32` gate then ran ~8 suites wide and
took 30+ minutes for work that fits in five. The built-in pool has no such
governor; `--engine parallel` still works and passes `--load` explicitly.

Dispatch is LONGEST-FIRST from a per-machine cache of measured suite times
(`$XDG_CACHE_HOME/paper-test-durations/paper-refine.json`; `PAPER_TEST_DURATIONS`
overrides the path). Starting alphabetically leaves the slow suites to start
last and finish alone: `agent_common.testperf` records this repository's own
measurement, 346 s alphabetically against 295 s longest-first on the 359-suite
gate where sum(jobs)/20 was 273 s. A cold cache is the plain alphabetical order
and fills in at the end, so the very first run on a machine is unchanged and
nothing about a suite's result depends on the cache.

Every suite runs through `run_one.sh`, which gives it a private TMPDIR
(`<work>/<suite>`) and captures its output to `$rundir/<suite>.log` plus its
status/timing in `$rundir/status/`. `<work>` defaults to a tmpfs directory when
the box has room for one (`--work-dir` overrides it): the suites are I/O-bound --
each builds a root with `mkdtemp`, copies a runtime bundle into it and writes
thousands of small files -- and on 2026-12-12 the same three suites took 291 s
with those roots on the 90%-full ext4 against 68 s on tmpfs, and the full
359-suite gate 1,943 s against 310 s. The logs/status evidence still goes
wherever `--logs` says. The runner prints one line per suite and a
total; a suite that fails is RE-RUN in a quiet pass once (`--no-rerun` disables
that), so a timing-sensitive suite that only failed because the other suites
were competing is reported as `flaky` instead of a false alarm -- and a suite
that fails again too is a real failure, with its `[FAIL]`/`FAIL` lines quoted.
The quiet pass runs `-j//4` at a time (never the full width) so it stays quiet
without paying the old one-suite-at-a-time cost: ten load-sensitive suites used
to add ten full serial runs to the gate.

A zero EXIT is not a pass by itself: a suite that exits 0 without printing a
single check line (`[ok ]`/`[FAIL]`, `OK ...`, or `  ok  ...`) is reported
`NOCHK` and counted as a failure. A pytest module with no `__main__` entry point
used to exit 0 after its imports and be reported as `PASS` with zero checks run.

Exit status: 0 when every suite passed (a flaky suite that passed alone counts as
passed, but is named); 1 when a suite failed both in the parallel pass and alone,
or exited 0 without printing a single check line (NOCHK) even when run alone;
2 on a usage error.
"""
from __future__ import annotations

import argparse
import atexit
import concurrent.futures as futures
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WS = HERE.parent
RUN_ONE = HERE / "run_one.sh"
# A suite that exits 0 after printing NO check line did not pass: it ran
# nothing (a pytest module with no `__main__` used to be counted as PASS 0.0s).
# Suites report their checks in one of three shapes used in this tree --
# `[ok ]`/`[FAIL]`, `OK ...`, and `  ok  ...` -- so all three count as evidence;
# an EMPTY log (or imports-only module) still does not.
NO_CHECK_RC = 97
CHECK_LINE_RE = re.compile(r"(?im)^\s*(?:\[(?:ok |fail|skip)\]|ok\b|fail\b)")
# A line that actually EXERCISED something. `[skip]` is a coverage statement,
# not a check: a suite that prints only skip lines used to satisfy the zero-
# check guard and was reported PASS with its behaviour untested (F90).
CHECK_REAL_RE = re.compile(r"(?im)^\s*(?:\[(?:ok |fail )\]|ok\b|fail\b)")
SKIP_LINE_RE = re.compile(r"(?im)^\s*\[skip\]")
# unittest prints `Ran N tests` and `OK (skipped=N)`; when N skips cover every
# test the aggregate OK is NOT coverage. A PARTIAL skip still ran the rest, so
# the aggregate OK remains check evidence (the old CHECK_LINE_RE matched it).
_UNITTEST_RAN_RE = re.compile(r"(?im)^Ran (\d+) tests? in ")
_UNITTEST_OK_SKIPPED_RE = re.compile(r"(?im)^OK \(skipped=(\d+)\)")


def _unittest_all_skipped(text: str) -> bool:
    ran = _UNITTEST_RAN_RE.search(text)
    skipped = _UNITTEST_OK_SKIPPED_RE.search(text)
    return bool(ran and skipped and int(skipped.group(1)) >= int(ran.group(1)))
# A FAILure MARKER must start its check line at COLUMN 0: a passing check's
# detail can quote `[FAIL]` (attempt-history does), and a child process the
# suite runs can print its own `[FAIL]` line as ordinary output
# (test_document_recovery prints the pipeline's indented stage verdicts while
# all its own checks pass). Both made a genuinely passing zero-exit suite look
# failed. Every suite's own check line starts at column 0 (`[FAIL]` / `FAIL ...`,
# the `[ok ]` / `OK` conventions of the tree), so the runner accepts only that
# shape; a suite that prints `FAIL ...` and forgets `sys.exit(1)` is still not
# reported PASS.
FAIL_CHECK_RE = re.compile(r"(?im)^(?:\[fail\]|fail\b)")
# The operator's standing request for this box: use 32 parallel sessions by
# default (`-j 32`). The effective default is capped only by the number of
# suites to run; `-j N` caps it on a smaller box, `-j 1` is the old sequential
# loop. The suites mostly WAIT (stub agents, LibreOffice, pdflatex, sleeps), so
# more sessions than cores is the point -- and a suite that only trips over the
# contention is re-run alone and reported as `flaky`, never as a false failure.
DEFAULT_JOBS = 32
# The per-suite TMPDIR trees go to tmpfs when the box has one with room for a
# whole run: the suites are I/O-bound (a `mkdtemp` root, a copied runtime
# bundle, thousands of small files), and on 2026-12-12 the same three suites
# took 291 s with those roots on the 90%-full ext4 against 68 s on tmpfs at the
# same -j, the full 359-suite gate 1,943 s against 310 s.  `--logs` keeps
# deciding where the small, durable evidence goes, so reviewable logs survive a
# run whose scratch space lived in RAM.
TMPFS_CANDIDATES = ("/dev/shm", "/run/shm", "/tmp")
TMPFS_MIN_FREE = 4 << 30        # 4 GiB; a 359-suite run peaks well below this
#: Namespace + env override for the per-machine duration cache that makes
#: dispatch longest-first (see `dispatch_plan`).
DURATION_NAMESPACE = "paper-refine"
DURATION_ENV = "PAPER_TEST_DURATIONS"

#: `agent-common/agent_common/testperf.py`, the speed helpers shared with the
#: sibling harnesses (generic-debug-pipeline, paper-refine-eval). Imported
#: LAZILY and optionally: `run_all.py` must still gate a checkout before the
#: `agent-common` submodule is initialized, and probe harnesses (the F01/F03/
#: F56 self-tests copy this file into a throwaway tree) have no submodule at
#: all -- there the local fallbacks below are the whole implementation.
_TESTPERF = "unset"


def shared_testperf():
    """The agent_common.testperf module, or None when it cannot be imported."""
    global _TESTPERF
    if _TESTPERF == "unset":
        try:
            root = str(WS / "agent-common")
            if root not in sys.path:
                sys.path.insert(0, root)
            from agent_common import testperf
            _TESTPERF = testperf
        except Exception:                                          # noqa: BLE001
            _TESTPERF = None
    return _TESTPERF


def is_inside(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def is_tmpfs(path: Path) -> bool:
    """True when `path` lives on a tmpfs (Linux; same device as a /proc/mounts entry).

    The shared `agent_common.testperf.is_tmpfs` is the implementation when the
    submodule is present, so a change to the mount parsing reaches all three
    repositories; the copy below is only the before-submodule fallback.
    """
    tp = shared_testperf()
    if tp is not None:
        return bool(tp.is_tmpfs(Path(path)))
    try:
        dev = os.stat(path).st_dev
        mounts = Path("/proc/mounts").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    for line in mounts.splitlines():
        parts = line.split()
        if len(parts) < 3 or parts[2] != "tmpfs":
            continue
        # /proc/mounts octal-escapes space, tab, newline and backslash.
        point = (parts[1].replace("\\040", " ").replace("\\011", "\t")
                 .replace("\\012", "\n").replace("\\134", "\\"))
        try:
            if os.stat(point).st_dev == dev:
                return True
        except OSError:
            continue
    return False


def tmpfs_root() -> Path:
    """The writable tmpfs with the MOST free room, or None.

    Choosing the first candidate by name was a trap: on 2026-12-13 `/dev/shm`
    already held ~39 GB of other work, so a gate that "used tmpfs" started on a
    nearly-full mount, the kernel swapped the pages back to the 90%-full ext4
    and the run behaved like the slow ext4 case its own docstring warns about.
    Free space decides, not mount order.

    Deliberately NOT `testperf.scratch_root`: that helper takes the FIRST
    candidate and knows only /dev/shm and /run/shm, so it gives up where /tmp
    is the usable tmpfs (a 64 MB shm in a container, or the nearly-full shm
    this repo hit on 2026-12-13). The mount PARSING below is shared
    (`is_tmpfs`); only this free-space policy is local.
    """
    best = None
    best_free = 0
    for name in TMPFS_CANDIDATES:
        cand = Path(name)
        try:
            if not cand.is_dir() or not os.access(cand, os.W_OK | os.X_OK):
                continue
            if not is_tmpfs(cand):
                continue        # not a tmpfs at all
            free = shutil.disk_usage(cand).free
            if free < TMPFS_MIN_FREE:
                continue
        except OSError:
            continue
        if free > best_free:
            best, best_free = cand, free
    return best


def work_dir_for(rundir: Path) -> tuple:
    """(per-suite TMPDIR base, whether this run created it).

    A run directory already on tmpfs (the gate passes `--logs /dev/shm/...`)
    keeps its work trees beside it; otherwise a fresh directory on the best
    tmpfs; otherwise the historical `<rundir>/tmp` of a box without one.
    """
    if is_tmpfs(rundir):
        return rundir / "work", False
    root = tmpfs_root()
    if root is not None:
        try:
            return Path(tempfile.mkdtemp(prefix="paper-tests-work-", dir=str(root))), True
        except OSError:
            pass
    return rundir / "tmp", False


def dispatch_plan(todo: list) -> tuple:
    """(dispatch order, duration-cache path or None, whether the cache had data).

    Longest-first, from a per-machine cache of measured suite times. An
    alphabetical start leaves an idle tail -- the alphabetically-last suites
    start last and finish alone -- and `agent_common.testperf` records this
    repository's own measurement: the 359-suite gate took 346 s alphabetically
    against 295 s longest-first, where sum(jobs)/20 was 273 s.

    A cold cache is the plain alphabetical order, so the first run on a machine
    behaves exactly as before and the cache fills in at the end (`save_durations`,
    best effort: an unwritable cache is not a run failure). Only the DISPATCH
    order changes; results, the table and every status file stay name-keyed.
    """
    tp = shared_testperf()
    if tp is None:
        return list(todo), None, False
    try:
        cache = tp.durations_path(DURATION_NAMESPACE, DURATION_ENV)
        estimates = tp.load_durations(cache)
        order = tp.dispatch_order(list(todo), estimates)
    except Exception:                                              # noqa: BLE001
        return list(todo), None, False
    if sorted(order) != sorted(todo):
        # A helper that dropped or invented a suite would silently skip work.
        return list(todo), cache, False
    return order, cache, bool(estimates)


def record_durations(cache: Path, results: dict) -> None:
    """Fold this run's times into the cache (never fatal, never blocking)."""
    tp = shared_testperf()
    if tp is None or cache is None:
        return
    measured = {}
    for suite, (rc, secs) in results.items():
        # 124 is the per-suite timeout: a capped suite keeps its old estimate
        # instead of teaching the scheduler that the suite takes the cap.
        measured[suite] = None if rc == 124 else secs
    try:
        tp.save_durations(cache, measured)
    except Exception:                                              # noqa: BLE001
        pass


def refuse_inside_harness(raw: str, flag: str) -> Path:
    """Reject a run/work directory inside `.paper_test/`.

    `run_one.sh` puts every suite's TMPDIR under the work directory, and a
    suite's temp root carries a copy of the runtime bundle -- including the
    agent-common submodule's own `test_*.py` files.  A run directory here
    therefore drops copies of pytest modules under the directory `pytest
    --collect-only .paper_test` walks, and test_fix_bugs_20261130_wave2 F34
    fails whenever the run happens under an interpreter that has pytest
    (2026-12-12: 96 collection errors, rc=2).  Refuse the location instead of
    documenting it.
    """
    p = Path(raw).resolve()
    if is_inside(p, HERE):
        usage_error(f"{flag} {p} is inside {HERE}, the directory pytest collects: each "
                    f"suite's TMPDIR would copy the runtime bundle (and the agent-common "
                    f"test_*.py files) under it and turn test_fix_bugs_20261130_wave2 "
                    f"F34 red. Use /tmp or /dev/shm.")
    return p


AGENT_COMMON = HERE.parent / "agent-common"


def run_shared_suite() -> bool:
    """Run the shared runtime's own gate first; it is the precondition.

    ``agent-common`` is the submodule this repository imports at run time, so a
    red shared suite makes the pipeline's results meaningless.  Failing here
    says "the shared runtime is broken", not "a paper-refine suite failed".

    Skipped when the submodule is not initialized (a trimmed checkout) or when
    ``PAPER_SKIP_SHARED_TESTS=1``; a checkout whose pin predates the ``tests/``
    layout fails with a message that says so, because unittest would otherwise
    exit 5 with "no tests" and the cause would not be obvious.

    Example: a full gate (no ``--only``) runs it once, before dispatching.

    Counterexample: ``--only`` skips it: a focused iteration re-runs one suite
    and should not pay for the 70-second shared gate on every invocation.
    """
    if os.environ.get("PAPER_SKIP_SHARED_TESTS"):
        print("[tests] agent-common: skipped (PAPER_SKIP_SHARED_TESTS)", flush=True)
        return True
    if not (AGENT_COMMON / "agent_common").is_dir():
        print("[tests] agent-common: skipped (submodule not initialized)", flush=True)
        return True
    if not (AGENT_COMMON / "tests").is_dir():
        print(
            "[tests] agent-common: FAILED -- no tests/ at this pin; advance the "
            "submodule (git -C agent-common checkout v0.9.8-3-g1bc5577 or later)",
            flush=True,
        )
        return False
    print("[tests] agent-common: running the shared runtime's gate", flush=True)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    completed = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".",
         "-p", "test_*.py"],
        cwd=str(AGENT_COMMON),
        capture_output=True,
        text=True,
        env=env,
        timeout=1800,
    )
    if completed.returncode == 0:
        print("[tests] agent-common: PASS", flush=True)
        return True
    print("[tests] agent-common: FAILED -- the shared runtime's suite is red", flush=True)
    sys.stderr.write(completed.stdout)
    sys.stderr.write(completed.stderr)
    return False


def suites() -> list:
    return sorted(p.name for p in HERE.glob("test_*.py"))


def usage_error(message: str) -> None:
    """A command-line misuse, exit 2 (the documented contract)."""
    print(message, file=sys.stderr)
    raise SystemExit(2)


def run_dir_under(path: str = None) -> Path:
    """A fresh directory for logs/status/tmp (or the one the operator named)."""
    if path:
        p = Path(path).resolve()
        if p.exists() and not p.is_dir():
            usage_error(f"--logs {p} is not a directory; choose a fresh directory")
        if p.exists():
            try:
                not_empty = any(p.iterdir())
            except OSError as e:
                usage_error(f"--logs {p} cannot be read ({e}); choose a fresh directory")
            if not_empty:
                # A reusable log location (`--logs /tmp/paper-logs`): keep the
                # existing tree untouched and start a fresh, printed run under it.
                try:
                    p.mkdir(parents=True, exist_ok=True)
                    return Path(tempfile.mkdtemp(prefix="run-", dir=p))
                except OSError as e:
                    usage_error(f"--logs {p} cannot be written ({e}); "
                                f"choose another directory")
        try:
            p.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            usage_error(f"--logs {p} cannot be written ({e}); choose another directory")
        return p
    return Path(tempfile.mkdtemp(prefix="paper-tests-"))


def run_one(suite: str, rundir: Path, python: str, workdir: Path) -> None:
    env = dict(os.environ,
               PAPER_TEST_RUNDIR=str(rundir), PAPER_TEST_WS=str(WS),
               PAPER_TEST_PYTHON=python, PAPER_TEST_WORKDIR=str(workdir))
    # The pipeline has NO built-in venue default any more (2026-12-13): a setup
    # with no --venue reads the source corpus' config, then infers, then (only
    # with an EXPLICIT operator default) falls back. The suites predate that and
    # assert Nature Biotechnology's numbers, so the harness supplies the two
    # explicit knobs: a default venue and an inference command that never
    # answers. Both are ordinary environment overrides, not code paths.
    for _k in ("PAPER_VENUE", "PAPER_JOURNAL", "PAPER_ARTICLE_TYPE"):
        env.pop(_k, None)          # the host must not steer a suite's venue
    env.setdefault("PAPER_DEFAULT_VENUE", "nature-biotechnology")
    env.setdefault("PAPER_INFER_AGENT_CMD", '["/bin/false"]')
    subprocess.run(["/bin/sh", str(RUN_ONE), suite], env=env, check=False)


def result_of(suite: str, rundir: Path) -> tuple:
    """(exit status, wall seconds) as `run_one.sh` recorded them."""
    rc_file = rundir / "status" / f"{suite}.rc"
    time_file = rundir / "status" / f"{suite}.time"
    rc = int(rc_file.read_text().strip()) if rc_file.is_file() else 1
    start = end = None
    if time_file.is_file():
        parts = time_file.read_text().split()
        if len(parts) == 2:
            start, end = float(parts[0]), float(parts[1])
    return rc, (end - start) if start is not None else None


def parallel_available() -> bool:
    return shutil.which("parallel") is not None


def engine_parallel(todo: list, jobs: int, rundir: Path, python: str,
                    workdir: Path = None, progress: "Progress" = None) -> None:
    """GNU parallel drives `run_one.sh`; `{}` is the suite name.

    `--load` is passed EXPLICITLY and generously. GNU parallel's default is
    100% -- one runnable process per CPU -- and every suite spawns interpreters,
    so load passes the cap on its own and parallel stops launching jobs. On
    2026-12-13 a `-j 32` gate on a 20-core box therefore ran ~8 suites wide and
    took 30+ minutes for work that fits in five (measured: 8 x `sleep 2` took
    10.5 s under a 20-core load of 35). This engine is now opt-in; the built-in
    pool is the default.
    """
    # `workdir` is optional so a caller that drives the engine directly (F56/F57)
    # keeps the historical <rundir>/tmp contract.
    workdir = workdir or (rundir / "tmp")
    env = dict(os.environ,
               PAPER_TEST_RUNDIR=str(rundir), PAPER_TEST_WS=str(WS),
               PAPER_TEST_PYTHON=python, PAPER_TEST_WORKDIR=str(workdir),
               # Keep parallel's state dir writable even when $HOME is not.
               PARALLEL_HOME=str(rundir / "parallel-home"))
    Path(env["PARALLEL_HOME"]).mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(["parallel", "--jobs", str(jobs), "--no-notice",
                           "--load", f"{max(100, jobs * 100)}%",
                           "--joblog", str(rundir / "joblog"),
                           f"{shlex.quote(str(RUN_ONE))} {{}}"],
                          input="\n".join(todo) + "\n", text=True, env=env, check=False)
    if progress is not None:
        progress.poll()         # this engine reports at the end; the pool is live
    if proc.returncode not in (0,) and not any(
            (rundir / "status" / f"{s}.rc").is_file() for s in todo):
        sys.exit("GNU parallel failed before running any suite (see its output above)")


def engine_python(todo: list, jobs: int, rundir: Path, python: str,
                  workdir: Path = None, progress: "Progress" = None) -> None:
    """The default engine: `run_one.sh` in a bounded thread pool.

    No external `parallel`, no load governor, and `as_completed` gives live
    feedback: each suite's line lands the moment it finishes instead of after
    the whole batch.
    """
    workdir = workdir or (rundir / "tmp")
    with futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
        pending = {ex.submit(run_one, s, rundir, python, workdir): s for s in todo}
        for fut in futures.as_completed(pending):
            suite = pending[fut]
            try:
                fut.result()
            except Exception:                                          # noqa: BLE001
                pass                    # run_one records the truth in status/
            if progress is not None:
                progress.mark(suite)


class Progress:
    """Print one line per suite the moment its status files land.

    `run_one.sh` writes `status/<suite>.rc` and then `status/<suite>.time`; the
    line is printed only when BOTH exist, so a half-written pair never yields a
    bogus duration. This is what makes a 5-minute gate look alive instead of
    printing a single header line for the whole run.
    """

    def __init__(self, todo: list, rundir: Path, width: int):
        self.todo = list(todo)
        self.rundir = rundir
        self.width = width
        self.done = set()

    def _status(self, suite: str):
        d = self.rundir / "status"
        if not (d / f"{suite}.time").is_file():
            return None
        if not (d / f"{suite}.rc").is_file():
            return None
        return result_of(suite, self.rundir)

    def mark(self, suite: str) -> None:
        if suite in self.done:
            return
        res = self._status(suite)
        if res is None:
            return
        self.done.add(suite)
        rc, secs = res
        tag = "ok" if rc == 0 else "FAIL"
        print(summary_line(suite, rc, secs, self.width, tag=tag), flush=True)

    def poll(self) -> None:
        for suite in self.todo:
            if suite not in self.done:
                self.mark(suite)


def tail_failures(suite: str, rundir: Path, limit: int = 6) -> list:
    """The suite's own `[FAIL]`/`FAIL ...` CHECK lines (not one quoted in a detail).

    A passing check may print `[ok ] ... -- [FAIL] ...` as its evidence (the
    attempt-history suite does), and a child process may print an indented
    `[FAIL]` line of its own (test_document_recovery prints the pipeline's stage
    verdicts). Matching the marker anywhere in the line made those look like
    failures to the zero-exit guard, so the marker must start the check line at
    column 0.
    """
    log = rundir / f"{suite}.log"
    if not log.is_file():
        return []
    lines = [ln.rstrip() for ln in log.read_text(encoding="utf-8", errors="replace").splitlines()
             if FAIL_CHECK_RE.search(ln)]
    return lines[:limit]


def log_text(suite: str, rundir: Path) -> str:
    log = rundir / f"{suite}.log"
    if not log.is_file():
        return ""
    try:
        return log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def skip_only(suite: str, rundir: Path) -> bool:
    """True when a suite printed only skips (no real check line)."""
    text = log_text(suite, rundir)
    # A unittest suite whose every test was skipped has no per-test evidence:
    # its aggregate `OK (skipped=N)` must be SKIP, never PASS.
    if _unittest_all_skipped(text):
        return True
    return bool(SKIP_LINE_RE.search(text)) and not CHECK_REAL_RE.search(text)


def ran_checks(suite: str, rundir: Path) -> bool:
    """True when the suite's log carries the documented per-check evidence."""
    text = log_text(suite, rundir)
    if not text:
        return False
    return bool(CHECK_LINE_RE.search(text)) and not skip_only(suite, rundir)


def summary_line(suite: str, rc: int, secs: float, width: int,
                 tag: str = None) -> str:
    tag = tag or ("PASS" if rc == 0 else "FAIL")
    dur = f"{secs:.1f}s" if secs is not None else "-"
    return f"  {tag:<5} {suite:<{width}} {dur:>8}"


def main() -> int:
    ap = argparse.ArgumentParser(description="Run the .paper_test suites in parallel.")
    ap.add_argument("-j", "--jobs", type=int, default=DEFAULT_JOBS,
                    help=f"parallel sessions (default: {DEFAULT_JOBS}, capped only by the "
                         f"number of suites; `-j 1` is the old sequential loop)")
    ap.add_argument("--only", nargs="+", metavar="SUITE",
                    help="run these suites only (names with or without .py)")
    ap.add_argument("--engine", choices=("auto", "parallel", "python"), default="auto",
                    help="built-in thread pool (default), or GNU parallel (passes an "
                         "explicit --load; its 100%% default throttles the gate)")
    ap.add_argument("--logs", metavar="DIR",
                    help="keep logs/status/timing here (default: a fresh temp directory)")
    ap.add_argument("--work-dir", metavar="DIR",
                    help="per-suite TMPDIR base (default: tmpfs when available, else "
                         "<logs>/tmp; PAPER_TEST_KEEP_WORK=1 keeps an auto-created one)")
    ap.add_argument("--no-rerun", action="store_true",
                    help="do not re-run a failed suite alone (see the docstring)")
    ap.add_argument("-v", "--verbose", action="store_true",
                    help="stream each suite's log to the terminal as it finishes")
    ap.add_argument("--list", action="store_true", help="list the suites and exit")
    args = ap.parse_args()

    # The suites are offline by construction. Setup now fills missing official
    # templates by default, so the harness turns that automatic download off;
    # a suite that exercises the fill opts back in itself. The explicit
    # `setup --fetch-templates` / `fetch-venue-templates` paths still work.
    os.environ.setdefault("PAPER_TEMPLATE_AUTOFETCH", "0")
    all_suites = suites()
    if args.list:
        print("\n".join(all_suites))
        return 0
    if not all_suites:
        usage_error(f"no test_*.py suites under {HERE}")
    # The shared runtime's own gate runs before any paper-refine suite (see
    # run_shared_suite).  A filtered run skips it: the point of `--only` is a
    # fast iteration.
    if not args.only and not run_shared_suite():
        return 1
    todo = all_suites
    if args.only:
        wanted = {n if n.endswith(".py") else f"{n}.py" for n in args.only}
        unknown = sorted(wanted - set(all_suites))
        if unknown:
            usage_error(f"unknown suite(s): {', '.join(unknown)} (see --list)")
        todo = [s for s in all_suites if s in wanted]

    # Longest-first dispatch from the per-machine cache; a cold cache leaves
    # the alphabetical order untouched (see `dispatch_plan`).
    ordered, duration_cache, have_estimates = dispatch_plan(todo)

    engine = args.engine
    if engine == "auto":
        # The built-in pool is the default: it has no load governor, no
        # external binary and no writable-$HOME requirement (2026-12-13).
        engine = "python"
    if engine == "parallel" and not parallel_available():
        usage_error("--engine parallel was asked for, but `parallel` is not on PATH")
    # The operator asked for 32 parallel sessions by default (`-j 32`); the
    # default is capped only by the number of suites, so the box is never
    # oversubscribed beyond what there is to run. `-j N` caps it on a smaller
    # box, `-j 1` is the old sequential loop.
    if args.jobs <= 0:
        # `-j 0`/`-j -3` used to become the 32-job default even though the help
        # says `-j N` caps it; an explicit non-positive value is a usage error,
        # not a request for maximum parallelism (F123).
        usage_error(f"-j/--jobs must be a positive integer (got {args.jobs}); "
                    f"use `-j 1` for the sequential loop")
    jobs = max(1, min(args.jobs, len(todo)))
    if args.logs:
        refuse_inside_harness(args.logs, "--logs")
    work_arg = (refuse_inside_harness(args.work_dir, "--work-dir")
                if args.work_dir else None)
    rundir = run_dir_under(args.logs)
    if work_arg is not None:
        workdir, owned = work_arg, False
    else:
        workdir, owned = work_dir_for(rundir)
    work_existed = workdir.exists()
    try:
        workdir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        usage_error(f"--work-dir {workdir} cannot be written ({e}); choose another directory")
    if work_arg is None and not os.environ.get("PAPER_TEST_KEEP_WORK"):
        # Any auto-selected work tree is this run's disposables: `owned` covers a
        # fresh tmpfs base that work_dir_for already created with mkdtemp (so its
        # existence check is true), and `not work_existed` covers an auto path
        # beside the logs that this run created. Only an explicit --work-dir and
        # a pre-existing auto path survive, plus PAPER_TEST_KEEP_WORK for
        # inspection. The logs/status evidence an operator reviews is on disk.
        if owned or not work_existed:
            atexit.register(shutil.rmtree, workdir, True)
    python = os.environ.get("PAPER_TEST_PYTHON") or sys.executable

    # flush: a redirected stdout is block-buffered, so without this the header
    # and every live line sat in the buffer until the process exited -- exactly
    # the "no output for 30 minutes" symptom the live progress is meant to fix.
    print(f"[tests] {len(todo)} suite(s), jobs={jobs}, engine={engine}, "
          f"logs={rundir} work={workdir}", flush=True)
    if duration_cache is not None and not have_estimates:
        print(f"[tests] cold duration cache -- dispatch is alphabetical this once; "
              f"it fills in at the end ({duration_cache})", flush=True)
    started = time.time()
    width = max(len(s) for s in todo)
    progress = Progress(todo, rundir, width)
    results = {}
    if engine == "parallel":
        engine_parallel(ordered, jobs, rundir, python, workdir, progress)
    else:
        engine_python(ordered, jobs, rundir, python, workdir, progress)
    progress.poll()             # pick up anything the engine did not report
    for suite in todo:
        results[suite] = result_of(suite, rundir)
    # A FAIL line is evidence that the suite ran, but it is also evidence that a
    # check failed: a suite that prints `[FAIL] ...` and forgets `sys.exit(1)`
    # must not be reported PASS just because its exit status is zero.
    for suite in todo:
        if results[suite][0] == 0 and tail_failures(suite, rundir):
            results[suite] = (1, results[suite][1])
    # A zero exit is not enough: the suite must have RUN something. A pytest
    # module without a `__main__` entry point exits 0 after its imports and used
    # to be reported as PASS with zero checks.
    skip_checks = {s for s in todo
                   if results[s][0] == 0 and skip_only(s, rundir)}
    no_checks = {s for s in todo
                 if results[s][0] == 0 and s not in skip_checks
                 and not ran_checks(s, rundir)}
    for suite in no_checks:
        results[suite] = (NO_CHECK_RC, results[suite][1])
    phase_wall = time.time() - started
    record_durations(duration_cache, results)

    # Every suite already printed its line, live, with its own duration. Reprint
    # only what a reader must act on: failures, NOCHK and SKIP (plus every line
    # under --verbose, which is the old full table with the log paths).
    for suite in todo:
        rc, secs = results[suite]
        clean = rc == 0 and suite not in no_checks and suite not in skip_checks
        if clean and not args.verbose:
            continue
        tag = ("NOCHK" if suite in no_checks else
               "SKIP" if suite in skip_checks else
               "PASS" if rc == 0 else None)
        line = summary_line(suite, rc, secs, width, tag=tag)
        if rc == 0 and args.verbose:
            line += f"   {rundir / f'{suite}.log'}"
        print(line)

    for suite in sorted(no_checks):
        print(f"[tests] {suite}: NO CHECKS -- exited 0 without printing a single "
              f"check line ([ok ]/FAIL/OK); a suite that runs nothing is not a pass "
              f"(full log: {rundir / f'{suite}.log'})")

    failed = [s for s in todo if results[s][0] != 0]
    flaky = []
    if failed and not args.no_rerun:
        # A separate `alone/` base: the quiet re-run must not inherit the
        # parallel pass's scratch (a NOCHK suite signals "I am the quiet
        # second run" by its TMPDIR, F03), and it stays on the fast work
        # root instead of falling back to the run directory's filesystem.
        quiet = rundir / "alone"
        quiet.mkdir(exist_ok=True)
        # Quiet, not serial: a quarter of the width (at least 2), so a
        # load-sensitive suite is re-checked without the full 32-way contention
        # while ten failures no longer cost ten full sequential runs.
        rjobs = max(1, min(len(failed), max(2, jobs // 4)))
        print(f"\n[tests] {len(failed)} suite(s) did not pass in the parallel pass; "
              f"re-running each in a quiet pass ({rjobs} at a time; "
              f"--no-rerun disables this)", flush=True)
        with futures.ThreadPoolExecutor(max_workers=rjobs) as ex:
            list(ex.map(lambda s: run_one(s, quiet, python, workdir / "alone"), failed))
        for suite in failed:
            rc, secs = result_of(suite, quiet)
            if rc == 0 and tail_failures(suite, quiet):
                # Same guard as the parallel pass: a zero exit with a printed
                # FAIL is a failure, not a load-sensitive pass.
                rc = 1
            where = f"{secs:.0f}s" if secs is not None else "no timing recorded"
            if rc == 0 and not ran_checks(suite, quiet):
                # Also covers a NOCHK suite: it gets the same quiet second
                # chance, and only a still-checkless quiet run is a real failure.
                print(f"[tests] {suite}: NO CHECKS alone either -- real failure")
            elif rc == 0:
                flaky.append(suite)
                print(f"[tests] {suite}: FLKY -- passed alone in {where} "
                      f"(load-sensitive, not a real failure); full log: "
                      f"{quiet / f'{suite}.log'}")
            else:
                print(f"[tests] {suite}: FAILS ALONE TOO ({where}) -- real failure")
        failed = [s for s in failed if s not in flaky]

    for suite in failed:
        print(f"\n[tests] {suite}: first failing checks (full log: {rundir / f'{suite}.log'})")
        for line in tail_failures(suite, rundir):
            print(f"    {line}")

    # The docstring promises that a flaky suite which passed alone counts as
    # PASSED (it is named separately): excluding it printed "0 passed, 1 flaky"
    # for a fully green run (F132).
    passed = len(todo) - len(failed) - len(skip_checks)
    wall = time.time() - started
    phase = "" if abs(wall - phase_wall) < 1 else f" (wall {wall:.0f}s incl. the alone re-runs)"
    if skip_checks:
        print(f"\n[tests] {len(skip_checks)} suite(s) ran only skip lines (no coverage): "
              + ", ".join(sorted(skip_checks)))
    print(f"\n[tests] {len(todo)} suite(s) in {phase_wall:.0f}s{phase}: {passed} passed"
          + (f", {len(flaky)} flaky{flaky}" if flaky else "")
          + (f", {len(skip_checks)} skipped" if skip_checks else "")
          + (f", {len(failed)} FAILED {failed}" if failed else "")
          + f"  (logs: {rundir})")
    # A skip-only suite verified nothing.  It is reported (SKIP + the count)
    # but it must not make the run green: CI with zero coverage is not a pass
    # (F90/TEST-02).  NOCHK suites are already in `failed`.
    return 1 if (failed or skip_checks) else 0


if __name__ == "__main__":
    sys.exit(main())
