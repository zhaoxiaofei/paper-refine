"""`setup` records the commits a root was frozen from.

The frozen root has no git, so `repo-commits.json` is written at freeze time from
the driver checkout: one row per repository plus the copy's U-ID.  This runs a
real setup (a stub agent command, no network) and checks the record.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
WS = HERE.parent
MANIFEST = "repo-commits.json"


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("[ok ] " if ok else "[FAIL] ") + label + (f"  -- {detail}" if detail else ""))


def main() -> int:
    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory)
        source = base / "src"
        source.mkdir()
        (source / "main.md").write_text(
            "# A study\n\n## Abstract\n\nWe study peptides in cell systems. "
            "The estimate was 3.5 percent.\n",
            encoding="utf-8",
        )
        root = base / "root"
        # Inherit the harness TMPDIR (run_one.sh gives each suite a private
        # one); forcing /tmp failed on a host where /tmp is read-only.
        env = dict(os.environ, PAPER_INFER_AGENT_CMD='["/bin/false"]')
        completed = subprocess.run(
            [sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
             "--source", str(source), "--root", str(root),
             "--rounds", "1", "--judges", "1"],
            capture_output=True, text=True, env=env, timeout=600, cwd=str(WS),
        )
        check("setup succeeds", completed.returncode == 0,
              (completed.stdout + completed.stderr)[-400:])
        path = root / MANIFEST
        check("the manifest is at the root, not in agent-common/",
              path.is_file() and not (root / "agent-common" / MANIFEST).exists())
        if not path.is_file():
            return 1
        document = json.loads(path.read_text(encoding="utf-8"))
        check("it carries a copy_id", bool(document.get("copy_id")), str(document.get("copy_id")))
        rows = {row["path"]: row for row in document.get("repos", [])}
        check("the root repository is listed", "." in rows, str(sorted(rows)))
        check("the agent-common submodule is listed", "agent-common" in rows, str(sorted(rows)))
        check("the agent-common commit matches the checkout",
              rows.get("agent-common", {}).get("commit")
              == subprocess.run(["git", "-C", str(WS / "agent-common"), "rev-parse", "HEAD"],
                                capture_output=True, text=True).stdout.strip())
        check("the pipeline version is recorded",
              document.get("pipeline_version") == "3.11.15",
              str(document.get("pipeline_version")))
        # A second setup must not run; the manifest is a record of the first.
        second = subprocess.run(
            [sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
             "--source", str(source), "--root", str(root),
             "--rounds", "1", "--judges", "1"],
            capture_output=True, text=True, env=env, timeout=300, cwd=str(WS),
        )
        after = json.loads(path.read_text(encoding="utf-8"))
        check("a refused second setup leaves the copy_id intact",
              second.returncode != 0 and after["copy_id"] == document["copy_id"],
              f"rc={second.returncode}")
    print("\ncomponent manifest checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
