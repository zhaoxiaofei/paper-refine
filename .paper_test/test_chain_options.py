#!/usr/bin/env python3
"""The review-audit rename and the two chain opt-outs.

  * the review-disposition stage is `review_finding_filtering` in the plan;
    legacy `review_audit`/`audit` spellings remain aliases;
  * `--no-revision-audit` plans NO chain run and records the named gap;
  * `--no-guided-review --no-cold-start-review` stages NO review, NO review
    audit and NO revision arm; rewrites/integrations still compete.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
FAILS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def cli(*args):
    return subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), *map(str, args)],
                          capture_output=True, text=True, timeout=180)


def plan(root: Path) -> list:
    spec = importlib.util.spec_from_file_location("chain_opts_pp", WS / "paper_refine_pipeline.py")
    pp = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = pp
    spec.loader.exec_module(pp)
    ctx = pp.Ctx(root); ctx.load()
    return pp.round_run_plan(ctx, 1)


def setup(tmp: Path, *extra) -> tuple:
    src = tmp / "source"; src.mkdir(parents=True)
    (src / "manuscript-o.md").write_text("# Title\n\nBody.\n", encoding="utf-8")
    root = tmp / "root"
    r = cli("setup", "--source", src, "--root", root, "--rounds", "1", "--judges", "1",
            "--integrators", "0", *extra)
    return root, r


def main() -> int:
    try:
        # 1. the rename
        tmp = Path(tempfile.mkdtemp(prefix="chain_opts_rename_"))
        root, r = setup(tmp, "--rewrites", "0", "--revises", "1")
        check("setup succeeds", r.returncode == 0, r.stderr[-300:])
        entries = {e["id"]: e for e in plan(root)}
        check("review finding filtering is planned under its new id",
              "r1_review_finding_filtering" in entries, str(sorted(entries)))
        check("its kind is review_finding_filtering",
              entries.get("r1_review_finding_filtering", {}).get("kind")
              == "review_finding_filtering")
        check("its stage is review_finding_filtering",
              entries.get("r1_review_finding_filtering", {}).get("stage")
              == "review_finding_filtering")
        shutil.rmtree(tmp, ignore_errors=True)

        # 2. --no-revision-audit
        tmp = Path(tempfile.mkdtemp(prefix="chain_opts_noaudit_"))
        root, r = setup(tmp, "--rewrites", "0", "--revises", "1", "--no-revision-audit")
        check("--no-revision-audit setup succeeds", r.returncode == 0, r.stderr[-300:])
        check("setup records the named gap", "NAMED GAP" in (r.stdout + r.stderr))
        ids = [e["id"] for e in plan(root)]
        check("no revision-audit run is planned", "r1_a2_audit" not in ids, str(ids))
        check("no repair/verify run is planned",
              not any("a2r" in i for i in ids), str(ids))
        cfg = json.loads((root / "pipeline_config.json").read_text())
        check("the config records the opt-out", cfg.get("revision_audit_chain") == "off")
        shutil.rmtree(tmp, ignore_errors=True)

        # 2b. integrations must not wait for a chain that was never planned
        tmp = Path(tempfile.mkdtemp(prefix="chain_opts_int_"))
        root, r = setup(tmp, "--rewrites", "0", "--revises", "1",
                        "--integrators", "4294967295", "--no-revision-audit")
        check("the integration root is created", r.returncode == 0, r.stderr[-300:])
        integ = [e for e in plan(root) if e["kind"] == "integrate"]
        check("the integrations are planned", len(integ) == 2,
              str([e["id"] for e in integ]))
        check("integrations do not wait for a chain that was never planned",
              all(not e.get("deps_settled") for e in integ),
              str([e.get("deps_settled") for e in integ]))
        shutil.rmtree(tmp, ignore_errors=True)

        # 3. both review sources off
        tmp = Path(tempfile.mkdtemp(prefix="chain_opts_bothoff_"))
        root, r = setup(tmp, "--rewrites", "1", "--revises", "1",
                        "--no-guided-review", "--no-cold-start-review")
        check("both-off setup succeeds", r.returncode == 0, r.stderr[-300:])
        check("setup records the missing revision pipeline",
              "NO revision pipeline" in (r.stdout + r.stderr))
        kinds = [e["kind"] for e in plan(root)]
        check("only rewrites are planned", kinds == ["rewrite"], str(kinds))
        cfg = json.loads((root / "pipeline_config.json").read_text())
        check("the config stages no revision arm", cfg.get("revises") == [0])
        shutil.rmtree(tmp, ignore_errors=True)

        # both off with no rewrite is refused
        tmp = Path(tempfile.mkdtemp(prefix="chain_opts_bothoff0_"))
        root, r = setup(tmp, "--rewrites", "0", "--revises", "1",
                        "--no-guided-review", "--no-cold-start-review")
        check("both off with no rewrite is refused", r.returncode == 2,
              (r.stdout + r.stderr)[-300:])
        check("the refusal names the rewrite requirement",
              "at least one rewrite arm" in (r.stdout + r.stderr))
        shutil.rmtree(tmp, ignore_errors=True)
    finally:
        pass
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
        return 1
    print("ALL CHAIN-OPTION CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
