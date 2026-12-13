#!/usr/bin/env python3
"""A paper-refine root names the shared runtime that produced it.

The driver and `agent-common` are two repositories.  A root that records only
the pipeline commit cannot be reproduced: the runtime picks the model route,
retries the starved chat calls and writes the recovery journal.  `setup` now
records `agent_common.describe()` in `state.json` and prints it, so this check
runs a real setup on a tiny source and reads the record back.

Run:  python3 .paper_test/test_agent_common_provenance.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
PIPELINE = WS / "paper_refine_pipeline.py"
FAILS = []


def check(name: str, cond, detail="") -> None:
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def _setup(tmp: Path) -> subprocess.CompletedProcess:
    src = tmp / "src"
    src.mkdir(parents=True)
    (src / "main.md").write_text(
        "# A study of T-cell immunology\n\n## Abstract\n\nWe study neoheteroclitic "
        "peptides in cell systems.\n")
    env = dict(os.environ)
    # No agent may run: setup only stages the root.
    env["PAPER_INFER_AGENT_CMD"] = '["/bin/false"]'
    env["TMPDIR"] = str(tmp)
    return subprocess.run(
        [sys.executable, str(PIPELINE), "setup", "--source", str(src),
         "--root", str(tmp / "root"), "--rounds", "1", "--judges", "1"],
        capture_output=True, text=True, env=env, timeout=900,
    )


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="runtime-identity-"))
    try:
        proc = _setup(tmp)
        output = proc.stdout + proc.stderr
        check("setup succeeds", proc.returncode == 0, output[-1200:])
        state = {}
        try:
            state = json.loads((tmp / "root" / "state.json").read_text())
        except (OSError, ValueError) as exc:
            check("state.json is readable", False, str(exc))
        recorded = state.get("agent_common") or {}
        check("the registry carries the runtime record", bool(recorded), recorded)
        check("the record names a version", bool(recorded.get("version")), recorded)
        check("the record names a commit", bool(recorded.get("commit")), recorded)
        check(
            "the record says where the commit came from",
            recorded.get("source") in {"env", "file", "git", "unknown", "unavailable"},
            recorded,
        )
        check("setup prints the runtime it froze",
              "shared runtime:" in output, "")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print()
    if FAILS:
        print(f"{len(FAILS)} CHECK(S) FAILED:")
        for name in FAILS:
            print(f"  - {name}")
        return 1
    print("AGENT-COMMON PROVENANCE CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
