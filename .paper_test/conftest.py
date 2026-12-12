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
# `logs/` is gitignored run output, and `run_one.sh` copies whole test trees
# under it (including an agent-common/ checkout with its own test_*.py files).
# pytest recursed into those leftovers and aborted collection with 96 import
# errors, making the documented directory check red after any run.  Ignore the
# directory explicitly; the wrapper below cannot see it because it is not a
# top-level file.
collect_ignore = sorted(_SCRIPT_STYLE) + ["logs"]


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
