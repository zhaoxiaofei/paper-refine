"""Keep pytest collection out of the script-style suites.

Every ``.paper_test/test_*.py`` is a standalone script: it runs its checks at
module scope and prints the ``[ok ]``/``[FAIL]`` contract that
``run_all.py``/``run_one.sh`` enforces.  Importing one during pytest
collection therefore EXECUTES the whole suite -- ``pytest --collect-only`` on
``test_artifact_repair.py`` hung instead of collecting (F34).  Many of the
ignored suites do define ``test_*`` functions, but their module scope still has
side effects, so importing them is unsafe; they are exercised through
``run_all.py`` instead.  Only the two suites listed in ``_PYTEST_STYLE`` are
import-safe pytest modules.

``collect_ignore`` alone only covers a DIRECTORY walk: pytest still collects a
file named explicitly on the command line, so the wrapper below also drops the
python collectors for a script-style module before it is imported.
"""
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
# The two suites in .paper_test/README.md that are also real pytest suites.
_PYTEST_STYLE = {
    "test_layout_integrity_2026_1019.py",
    "test_debug_2026_1019b.py",
}
_SCRIPT_STYLE = {
    p.name for p in _HERE.glob("test_*.py") if p.name not in _PYTEST_STYLE
}
# A RUN directory can be left inside this harness directory (`--logs
# .paper_test/logs`): run_one.sh puts every suite's TMPDIR under the run
# directory, and a suite's temp root carries a copy of the runtime bundle --
# including the agent-common submodule's own test_*.py files.  pytest then walks
# that copy and collects those modules (96 collection errors, rc=2), which is
# how the 2026-12-12 gate failed F34 in test_fix_bugs_20261130_wave2 -- and it
# is why the gitignored `logs/` run output turned the documented directory
# check red after any run.  No subdirectory of .paper_test/ is ever a suite, so
# ignore them all rather than naming the current run directories one by one;
# the wrapper below cannot see them because they are not top-level files.
_SUBDIRS = {p.name for p in _HERE.iterdir() if p.is_dir()}
collect_ignore = sorted(_SCRIPT_STYLE | _SUBDIRS)


class _EmptyScriptFile(pytest.File):
    """A collector that yields no items and never imports the module."""

    def collect(self):
        return []


@pytest.hookimpl(hookwrapper=True)
def pytest_collect_file(file_path, parent):
    outcome = yield
    if file_path.suffix == ".py" and file_path.name in _SCRIPT_STYLE:
        # Replace the python Module collector with an empty file collector so
        # the script is never imported (directly named files bypass
        # collect_ignore). Collection still succeeds with "no tests".
        outcome.force_result([_EmptyScriptFile.from_parent(parent, path=file_path)])
